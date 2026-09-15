"""
utils/gp/v51/config.py — 进化配置 + Individual + 树生成配置
=============================================================================
[新增] 2026-08-10 从 v5 engine.py 的散落参数 + dict config 提取为 dataclass。
[独立] 2026-08-13 内嵌 Individual/TreeGenConfig/权重管理，不再依赖 v5。

设计原则（对齐 MCTS v2 的"复制独立文件"）:
  - EvolutionConfig: 进化算法控制参数（"搜索怎么跑"）—— v51 专属
  - TreeGenConfig: AST 生成参数（"树怎么长"）—— 从 v5/config.py 内嵌
  - Individual: 数据结构 —— 从 v5/config.py 内嵌
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict
import ast
import random
import logging

from utils.ast.v2.dsl import parse_expression, ast_depth, ast_node_count
from utils.ast.surgery import _canonicalize_key, _expr_str

logger = logging.getLogger(__name__)

__all__ = ['EvolutionConfig', 'Individual', 'TreeGenConfig']

# ============================================================
# GP 默认变量/常数池（从 v5/config.py 内嵌）
# ============================================================

GP_VARIABLES = ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']
GP_CONSTANTS = [0.0, 0.5, 1.0, -1.0, 2.0, 0.01, 0.02, 0.05, 1.5, 3.0]

# 形状层默认权重（节点类型分布；函数类合计 45%）
# [重构] 2026-09-14：'ts_function'/'math_function' 两键合并为 'func'。
#   旧实现是"双重控制 + 同名歧义"：形状层按 ts:math=30:15 选分类，范围层
#   category_weights 又能再控一次类间比例，且 `group_weights['ts_function']`
#   与 `category_weights['ts_function']` 同名不同义。
#   现在：形状层只管"函数类节点 vs 形状节点"的占比（func=45%），
#   **类间比例一律由范围声明（weights/category_weights）决定**——两级正交。
_DEFAULT_GROUP_WEIGHTS: Dict[str, float] = {
    'func': 45, 'comparison': 15,
    'logic': 13, 'binary_op': 13, 'unary_op': 9, 'ternary': 5,
}

# 形状层合法的组键（启动期校验；旧分类键会**报错**而非静默落进 else 分支）
_VALID_SHAPE_GROUPS: frozenset = frozenset(
    {'func', 'comparison', 'logic', 'binary_op', 'unary_op', 'ternary'})

# 安全默认池的遍历范围：只含"可搜索分类"（排除诊断隔离类 diagnostic）
# [新增] 2026-09-14 契约7 §8.6 ③：诊断类永不进池；与 utils/ast/constraints.py 的
#   _NON_SEARCHABLE_CATEGORIES 对齐（那边负责范围解析时的硬黑名单）。
# [重构] 2026-09-14 分类体系换代为 8 个场景分类（旧技术分类名作废，迁移对照
#   见 utils/ast/v2/registry.py 顶部注释）。
_SEARCHABLE_GROUPS: tuple = (
    'trend', 'momentum', 'volatility', 'location',
    'relation', 'stats', 'math', 'cross_section',
)


def _get_funcs_by_group(group_name: str) -> list:
    """从 FUNC_CATEGORIES 获取指定分类下的函数名列表。"""
    from utils.ast.v2.registry import FUNC_CATEGORIES
    return sorted(set(FUNC_CATEGORIES.get(group_name, [])))


def get_full_default_weights() -> dict:
    """完整默认权重（安全池）：遍历可搜索分类，全部函数等权 1.0。

    [修复] 2026-09-14 不再以 DEFAULT_TREE_GEN_CONFIG 的空字典为起点。
      原实现有两处问题：
        ① "默认池"与"配置模板"互相引用（模板空 ⇒ 池必先空，再由分类填充）；
        ② TreeGenConfig 默认 ts_weights/math_weights 为 None/{} ⇒ `_random_call`
           落到 else 分支扫 FUNC_REGISTRY 全池（含诊断类 `granger_f`）。
      现在默认池 = 8 个可搜索分类的并集（不含 diagnostic），与契约7 对齐。

    [重构] 2026-09-14 分类换代后不再分"ts/math 两池"，返回值：
      · ts_weights   : 全部可搜索函数（89）——legacy 池 1（兼容旧消费点与默认填充）；
      · math_weights : **恒为 {}**（legacy 池 2 已并入池 1；键保留仅兼容旧读者）；
      · func_weights : 全部可搜索函数（**新统一池**，供探索通道/新代码使用）；
      · group_weights / var_weights：形状层与变量池。
    """
    all_funcs: Dict[str, float] = {}
    for group in _SEARCHABLE_GROUPS:
        for name in _get_funcs_by_group(group):
            all_funcs.setdefault(name, 1.0)
    var_w: Dict[str, float] = {v: 1.0 for v in GP_VARIABLES}
    return {
        'group_weights': dict(_DEFAULT_GROUP_WEIGHTS),
        'ts_weights': dict(all_funcs),
        'math_weights': {},
        'func_weights': dict(all_funcs),
        'var_weights': var_w,
    }


# 默认池缓存：构建一次，按需深拷贝下发（避免多实例共享可变对象被就地修改）
_DEFAULT_POOL_CACHE: Optional[dict] = None


def default_pool(which: str) -> Dict[str, float]:
    """取安全默认池的深拷贝（which ∈ {'ts_weights','math_weights','var_weights'}）。"""
    global _DEFAULT_POOL_CACHE
    if _DEFAULT_POOL_CACHE is None:
        _DEFAULT_POOL_CACHE = get_full_default_weights()
    return dict(_DEFAULT_POOL_CACHE[which])


# ============================================================
# TreeGenConfig — 树生成概率配置（从 v5/config.py 内嵌）
# ============================================================

@dataclass
class TreeGenConfig:
    """树生成概率配置（= 搜索空间声明）

    控制 GP 随机生树时变量/函数的选择偏置，引导搜索往特定方向聚焦。

    ── 声明入口规范（三层，2026-09-14 定稿；契约7 §8.3）──
    【推荐】平铺字段（日常实验）：category_weights / func_weights / var_allowlist
    【工具链】scope=ScopeSpec(...)（程序化构造，完整无糖）
    【legacy】ts_weights / math_weights / func_allowlist（冻结：能用，"勿用于新代码"）
    【引擎私有，不进契约7】group_weights / mode / var_weights / rng

    ── 声明入口规范（2026-09-14 定稿，契约7 §8.3；四入口互斥）──
      【首推】统一组语法 weights：预置组（8 场景分类）+ 自定义组 + 单函数份额
      【分字段】category_weights / func_weights（同一份声明的两种写法）
      【工具链】scope=ScopeSpec(...)（程序化构造，完整无糖）
      【legacy】ts_weights / math_weights / func_allowlist（冻结：能用，"勿用于新代码"）

    ── legacy → 推荐 迁移对照（机械可换）──
      ts_weights={'ts_mean': 3, 'ts_std': 1}    → weights={'ts_mean': 3, 'ts_std': 1}
      ts_weights={'atr': 1}                      → weights={'volatility': ({'atr': 1}, 1)}
      func_allowlist={'a', 'b'}                 → weights={'a', 'b'}（集合档）
      func_allowlist + ts_weights（两处写）      → 一个 weights={'a': 3, 'b': 1}
      var_allowlist={'HIGH'}                    → weights={'HIGH' 外的函数…}, var_allowlist 不变
    显式使用 legacy 字段时打迁移提示（logger.warning，仅一次）；默认填池不提示。

    [修复] 2026-09-14 默认值安全化（契约7 §8.7 / 不变量2）：
      · 未指定的搜索空间字段（None 或空字典）⇒ 填**安全默认池**（6 个可搜索分类的
        并集，不含 stat_function），故裸 `TreeGenConfig()` 可直接运行且行为可预期；
      · 语义约定：**空 = 未指定**（"我要空池"请用平铺字段的集合档/闭集表达，
        而不是传空字典）；
      · 启动期校验：权重池含未注册函数名 ⇒ 报错（不再静默忽略）；变量池不可为空。
    """
    mode: Optional[str] = None
    group_weights: Dict[str, float] = field(
        default_factory=lambda: dict(_DEFAULT_GROUP_WEIGHTS))
    # ── [新增] 2026-09-14 最优方案：统一组语法（**首推入口**）──
    #   一份声明覆盖四种粒度（组 = 预算单位；预置分类只是"成员自动填充"的组）：
    #     weights={
    #         'trend': 30,                                      # 预置组（8 场景分类）
    #         'volatility': ({'natr': 3, 'atr': 1}, 20),         # 预置组 + 组内精调（3:1）
    #         'reversal_pack': (['rsi', 'cci', 'ts_rank'], 15),  # 自定义组（可跨分类、可重叠）
    #         'natr': 5,                                         # 单函数份额（自动归属分类）
    #     }
    #   编译 = utils.ast.constraints.weights_to_scope_spec（形态判别规则见其文档）；
    #   与 MCTS 侧 ActionConfig 同源：**同一份声明，两个引擎各取所需**
    #   （GP 取概率档 / MCTS 取集合档），relay 接力时两边合法集合必然一致。
    weights: Optional[object] = None
    # ── 平铺字段声明（分字段写法；与 weights 二选一）──
    #   "按分类给权重、按细分给权重"，显式声明才使用（闭集）：
    #     category_weights : 分类间比例     {'volatility': 20} / {'volatility'}（集合档）
    #     func_weights     : 分类内细分比例 {'volatility': {'natr': 3, 'atr': 1}}  分层
    #                                      {'natr': 3, 'atr': 1}                  扁平
    #                                      {'natr', 'atr'}                        集合档
    #   归一化（含校验 / 变量适配 / 黑名单剔除）由
    #   utils.ast.constraints.fields_to_scope_spec + resolve_scope 完成。
    category_weights: Optional[object] = None
    func_weights: Optional[object] = None
    # ── legacy 字段（保留兼容；新代码请用上面的平铺字段）──
    # [说明] 默认 factory 给**空字典**（= "用户未指定"），真正的默认池填充在
    #   __post_init__ 完成——否则无法区分"用户显式给出池"与"引擎默认池"，
    #   而两者在范围语义上不同（前者=点名 ⇒ 变量冲突报错；后者=默认范围 ⇒ 静默剔除）。
    ts_weights: Dict[str, float] = field(default_factory=dict)
    math_weights: Dict[str, float] = field(default_factory=dict)
    var_weights: Dict[str, float] = field(
        default_factory=lambda: default_pool('var_weights'))
    var_allowlist: Optional[set] = None
    func_allowlist: Optional[set] = None
    # [新增] 2026-09-14 契约7：范围声明（utils.ast.constraints.ScopeSpec）。
    #   给定 → 优先于 legacy 字段；None → 由 ts/math_weights + func_allowlist +
    #   var_allowlist 归一化构造（legacy 等价路径，契约7 §8.3 扁平式）。
    scope: Optional[object] = None
    # [删除] 2026-09-14 adaptive / adaptive_lr / adaptive_every：v51 从未消费这三个
    #   字段（v5→v51 迁移时 EMA 方向权重闭环未实现，DirectionTracker 只做日志/报告），
    #   属死代码——"设了不生效"比"没有"更危险。若未来要做方向聚焦，应作为正式
    #   特性立项（且只调结构偏好，绝不进评价函数——见 P1 Goodhart 教训），
    #   不要复活这三个空转字段。
    rng: random.Random = field(default_factory=random.Random)

    def __post_init__(self):
        """[新增] 2026-09-14 默认值填充 + 白名单归一化 + 启动校验。

        语义约定（契约7 不变量2：冲突不静默）：
          · **空 = 未指定**：None/空字典的搜索空间字段一律填安全默认池；
            要表达"空范围"请用 `func_allowlist`（其成员被解释为**全局白名单**）。
          · 未注册函数名 / 白名单无可用项 / 未注册变量名 ⇒ 启动期报错。
        """
        if not self.group_weights:
            self.group_weights = dict(_DEFAULT_GROUP_WEIGHTS)
        # [新增] 2026-09-14 形状层键校验：未知键**报错**（不静默）——
        #   否则旧分类键（ts_function/math_function）会落进形状层 else 分支被当
        #   ternary 处理（静默语义漂移）。旧键迁移 = 合并进 'func'。
        _bad_groups = sorted(set(self.group_weights) - _VALID_SHAPE_GROUPS)
        if _bad_groups:
            raise ValueError(
                f"group_weights 含未知形状组: {_bad_groups}\n"
                f"  合法形状组: {sorted(_VALID_SHAPE_GROUPS)}\n"
                f"  [迁移] 2026-09-14 旧分类键 'ts_function'/'math_function' 已合并为 "
                f"'func'（函数类节点占比）；类间比例请用 weights / category_weights "
                f"表达（契约7 §8.3）")
        # [新增] 2026-09-14 记录"用户是否显式给出权重池"——决定范围声明的形态：
        #   显式给出 → 扁平式（点名，变量冲突报错）；未给出（默认池）→ 分层式（静默剔除）。
        #   必须在下方"空 ⇒ 填默认池"之前判定。
        _explicit_pool = bool(self.ts_weights) or bool(self.math_weights)
        # [新增] 2026-09-14 legacy 迁移提示（契约7 §8.3 声明入口规范）：
        #   仅当用户**显式**使用 legacy 字段、且未同时使用平铺字段时提示一次；
        #   默认填池不提示（否则所有裸构造都会刷屏）。
        _legacy_used = []
        if _explicit_pool:
            _legacy_used.append('ts_weights/math_weights')
        if self.func_allowlist:
            _legacy_used.append('func_allowlist')
        if _legacy_used and not (self.category_weights or self.func_weights):
            logger.warning(
                "检测到 legacy 范围字段 %s，建议迁移到平铺字段"
                "（契约7 §8.3；更规范且 GP/MCTS 同源）：\n"
                "  ts_weights/math_weights → func_weights（集合+概率一体，"
                "分类由注册表自动归属）\n"
                "  func_allowlist         → func_weights 的集合档 {'a', 'b'}\n"
                "  白名单+权重两处写       → 一个 func_weights={'a': 3, 'b': 1}",
                _legacy_used)
        if not self.ts_weights:
            self.ts_weights = default_pool('ts_weights')
        if not self.math_weights:
            self.math_weights = default_pool('math_weights')
        if not self.var_weights:
            self.var_weights = default_pool('var_weights')

        from utils.ast.v2.registry import FUNC_REGISTRY, is_valid_variable

        unknown = sorted((set(self.ts_weights) | set(self.math_weights))
                         - set(FUNC_REGISTRY))
        if unknown:
            raise ValueError(
                f"权重池含未注册函数名: {unknown}（契约7 不变量2：冲突不静默；"
                f"请检查拼写，或先用 register_function 注册）")

        # [说明] func_allowlist 的池过滤**不在此处做**——统一由范围解析（resolve_scope）
        #   裁决，避免"两处各过滤一次"造成语义漂移。历史缺陷：ts/math 两池**各自**
        #   过滤 allowlist ⇒ 与白名单无交集的那个池静默保持全池（实测
        #   allowlist={'ts_mean','ts_std'} 仍采出 22 个函数，math 池 19 个不受约束）。
        #   现由 scope_adapter 走"扁平式（点名）"路径：池外函数按契约7 §8.3 引入、
        #   诊断类由黑名单报错（§8.6 ③）、变量冲突报错（§8.5 规则3）；
        #   最终候选 = 解析产物 flat_pool（生成侧唯一来源，一级平铺采样）。
        if self.var_allowlist:
            bad = sorted(str(v) for v in self.var_allowlist
                         if not is_valid_variable(str(v)))
            if bad:
                raise ValueError(f"var_allowlist 含未注册变量: {bad}")

        # ── [新增] 2026-09-14 契约7：解析范围 → 组池 + 组权重（生成侧唯一来源）──
        #   入口优先级（**四入口互斥**，多给即报错，不静默裁决）：
        #     ① weights（统一组语法，**首推**：预置组 / 自定义组 / 单函数）
        #     ② category_weights / func_weights（分字段写法）
        #     ③ scope=ScopeSpec（工具链/程序化）
        #     ④ ts_weights / math_weights / func_allowlist（legacy，冻结）
        #   解析链（变量适配 / 黑名单 / 空集校验 / 两级归一化）见 utils/ast/constraints.py。
        from utils.ast.constraints import (fields_to_scope_spec, resolve_scope,
                                           weights_to_scope_spec)
        from .scope_adapter import legacy_to_scope_spec, to_flat_pool

        _has_weights = bool(self.weights)
        _has_fields = bool(self.category_weights) or bool(self.func_weights)
        _entries = [name for name, used in (
            ('weights', _has_weights),
            ('category_weights/func_weights', _has_fields),
            ('scope', self.scope is not None),
            ('ts_weights/math_weights', _explicit_pool)) if used]
        if len(_entries) > 1:
            raise ValueError(
                f"范围声明入口冲突: {_entries}——四个入口互斥，请只用一个"
                f"（推荐 weights；category_weights/func_weights 是同一份声明的"
                f"分字段写法，见契约7 §8.3）")
        if _has_weights:
            _spec = weights_to_scope_spec(self.weights,
                                          variables=self.var_allowlist)
        elif _has_fields:
            _spec = fields_to_scope_spec(
                category_weights=self.category_weights,
                func_weights=self.func_weights,
                variables=self.var_allowlist)
        elif self.scope is not None:
            # [防呆] 2026-09-14：scope= 只接受 ScopeSpec 对象。误传 dict 时给出
            #   明确指引（而不是让 resolve_scope 抛 AttributeError）。
            if isinstance(self.scope, dict):
                raise ValueError(
                    "scope= 收到 dict：请改用统一组语法 TreeGenConfig(weights={...})，"
                    "或分字段 TreeGenConfig(category_weights=..., func_weights=..., "
                    "var_allowlist=...)；需要完整声明对象时请构造 "
                    "utils.ast.constraints.ScopeSpec")
            if not hasattr(self.scope, 'categories'):
                raise ValueError(
                    f"scope= 类型不支持: {type(self.scope).__name__}"
                    "（要求 utils.ast.constraints.ScopeSpec，或改用统一组语法 weights）")
            _spec = self.scope
        else:
            _spec = legacy_to_scope_spec(
                ts_weights=self.ts_weights, math_weights=self.math_weights,
                func_allowlist=self.func_allowlist, var_allowlist=self.var_allowlist,
                explicit_pool=_explicit_pool)
        self._resolved = resolve_scope(_spec)
        self._flat_pool, self._category_weights = to_flat_pool(self._resolved)
        # 生效变量集：闭集声明（var_allowlist）→ 解析产物；否则 var_weights 的键
        self._allowed_variables = (set(self._resolved.variables)
                                   if self._resolved.variables
                                   else {str(v).upper() for v in self.var_weights})

    # ── 范围消费出口（契约7 §8.7）──

    @property
    def resolved_scope(self):
        """解析产物（ResolvedScope）：分类池 + 权重 + 剔除原因 + 警告。"""
        return self._resolved

    @property
    def flat_pool(self) -> Dict[str, float]:
        """平铺函数池（一级采样）：{函数名: raw_weight}。

        [新增] 2026-09-15：替代 category_pools 做一级采样。
        每个函数的权重 = 其分类权重 × 组内显式比例（无显式时 = 分类权重本身，不除以 n）。
        """
        return self._flat_pool

    @property
    def category_pools(self) -> Dict[str, Dict[str, float]]:
        """[已弃用] 分类 → {原语: 分类内归一化权重}（两级采样，已改一级）。

        仅供报告/调试使用。生成侧请用 flat_pool。
        """
        pools: Dict[str, Dict[str, float]] = {}
        for cat, funcs in self._resolved.by_category.items():
            wmap = self._resolved.primitive_weights.get(cat, {})
            n = max(len(funcs), 1)
            pools[cat] = {f: float(wmap.get(f, 1.0 / n)) for f in funcs}
        return pools

    @property
    def resolved_category_weights(self) -> Dict[str, float]:
        """分类 → 归一化权重（**解析产物**，只读）。

        [命名] 2026-09-14：与输入字段 `category_weights`（用户声明）区分——
          声明字段 = "我要什么"；本属性 = 解析归一化后的结果，供报告/核对。
        """
        return self._category_weights

    @property
    def allowed_variables(self) -> set:
        """生效变量集（闭集声明时为解析产物，否则为 var_weights 的键）。"""
        return set(self._allowed_variables)

    def pool_of(self, category: str) -> Dict[str, float]:
        """某分类的候选池（不存在 → 空字典）。"""
        return dict(self._category_pools.get(category, {}))

    def sample_category(self, rng):
        """按分类权重抽一个分类；无候选 → None。"""
        cats = list(self._category_weights)
        if not cats:
            return None
        weights = [self._category_weights[c] for c in cats]
        return rng.choices(cats, weights=weights, k=1)[0]

    def to_syntax_constraint(self):
        """验证侧出口（契约7 §8.8 双道闸）：白名单约束，注入 constraint_manager。"""
        return self._resolved.to_syntax_constraint()

    def describe(self) -> str:
        """一行范围摘要（供实验日志）。"""
        return self._resolved.summary()


# 默认配置 = 全部走 default_factory（安全默认池）；保留符号供下游引用
DEFAULT_TREE_GEN_CONFIG = TreeGenConfig()

_FILL_GROUP_KEYS = list(DEFAULT_TREE_GEN_CONFIG.group_weights.keys())


# [删除] 2026-09-14 `_filter_funcs_by_var_scope`：变量闭集过滤统一由
#   `utils.ast.constraints.narrow_by_variables` / resolve_scope 的解析链承担
#   （契约7 §8.5 原则 V 的唯一实现）。原实现是"同一纪律多处实现"的典型
#   （v5/v6 各自副本 + 本副本），各写过一遍、各有过同构缺陷（"只减不增"、
#   静默剔除无记录）。v51 内的两处调用（探索通道 / 子树替换变异）已在
#   tree_gen._unbiased_cfg 中改为"复用解析产物"，本函数无调用者。
#   注：v5/v6 为冻结副本，其同名副本保留不动（见各自文件注释）。


# [搬移] 2026-09-14 _get_funcs_by_group / get_full_default_weights 已上移至文件头部
#   ——TreeGenConfig 的 default_factory 需要它们在"类实例化"之前就绪（模块加载期即调用）。


# ============================================================
# Individual（从 v5/config.py 内嵌）
# ============================================================

@dataclass
class Individual:
    """GP 个体

    [新增] 2026-08-25 expression property：满足 IndividualLike 协议
    （orchestrator/archive 只依赖 expression/fitness/depth 三个字段）。
    内部仍用 expression_str 字段，expression 是只读别名。
    """
    tree: ast.Expression
    fitness: float = -999.0
    expression_str: str = ''
    depth: int = 0
    node_count: int = 0
    generation: int = 0
    is_seed: bool = False
    age: int = 1
    signature: str = ''

    @property
    def expression(self) -> str:
        """表达式字符串（IndividualLike 协议字段，别名 expression_str）"""
        return self.expression_str

    def __post_init__(self):
        """[修复] 2026-08-25 自动填充派生字段。

        Individual(tree=...) 直接构造时 expression_str 保持默认空串，
        导致 quick_filter 读空串永远拒绝 → fill_population 随机填充死循环
        （CPU 100% 不退出）。from_expr 路径已填全，此处只补缺省。
        """
        if self.tree is not None:
            if not self.expression_str:
                self.expression_str = _expr_str(self.tree) or ''
            if self.depth <= 0:
                self.depth = ast_depth(self.tree)
            if self.node_count <= 0:
                self.node_count = ast_node_count(self.tree)
            if not self.signature:
                try:
                    self.signature = _canonicalize_key(self.tree)
                except Exception:
                    self.signature = ''

    @staticmethod
    def from_expr(expr_str: str, generation: int = 0, is_seed: bool = False) -> 'Individual':
        """从表达式字符串创建个体

        [修复] 2026-08-25 填 signature（canonicalize key）：统一 GP 签名体系，
        BestTracker 去重 / to_search_report meta / archive 注册三方对齐。
        """
        tree = parse_expression(expr_str)
        try:
            sig = _canonicalize_key(tree)
        except Exception:
            sig = expr_str  # 非法树兜底
        return Individual(
            tree=tree, expression_str=expr_str,
            depth=ast_depth(tree), node_count=ast_node_count(tree),
            generation=generation, is_seed=is_seed,
            signature=sig,
        )


# ============================================================
# EvolutionConfig（v51 专属）
# ============================================================

@dataclass
class EvolutionConfig:
    """进化算法控制参数（替代 v5 中散落的 dict config + 属性）

    与 TreeGenConfig 分离：这管"搜索怎么跑"，TreeGenConfig 管"树怎么长"。
    """

    # 种群
    population_size: int = 500
    generations: int = 30
    max_depth: int = 6

    # 选择
    tournament_size: int = 7
    elite_ratio: float = 0.1          # → elite_count = pop * ratio

    # 遗传算子概率
    crossover_prob: float = 0.5
    mutation_prob: float = 0.3

    # 初始化
    seed_ratio: float = 0.1            # 种子占初始种群比例
    random_inject_ratio: float = 0.03  # 每代随机注入比例
    explore_ratio: float = 0.15        # 探索树占随机注入比例

    # 评估
    parsimony_penalty: float = 0.001
    parallel_workers: int = 4

    # ε-greedy 探索（变异权重无约束的个体比例）
    explore_ratio_mutation: float = 0.15

    # ε-Lexicase
    lexicase: bool = False
    epsilon: float = 0.05
    elite_max_per_sig: Optional[int] = 1

    # 年龄机制
    age_enabled: bool = False
    age_penalty_lr: float = 0.05

    # 停滞检测
    stagnation_threshold: int = 3

    # Motif 库（可选，None = 关闭）
    motif_enabled: bool = True
    motif_update_every: int = 3
    motif_min_fitness: float = 0.0
    motif_max_depth_ratio: float = 0.5
    motif_inject_count: int = 5

    # 岛屿模型（num_islands=1 = 关闭）
    num_islands: int = 1
    migrate_every: int = 5
    migrate_count: int = 2

    # 变异算子权重（4 个算子）
    mutate_subtree_weight: float = 0.4
    mutate_param_weight: float = 0.3
    mutate_logic_weight: float = 0.15
    mutate_insert_cond_weight: float = 0.15


DEFAULT_EVO_CONFIG = EvolutionConfig()
