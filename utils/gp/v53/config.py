# -*- coding: utf-8 -*-
"""
utils/gp/v53/config.py — 进化配置 + Individual + 树生成配置（ast v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/config.py` 为蓝本重建，**树表示换
  v4 frozen IR**、**范围解析接 v4 事实源**。三处结构性差异：

  ① `Individual.tree` 是 **v4 IR `Node`**（v52b 是 `ast.Expression`，带 `.body`
     外壳）⇒ 派生字段（表达式/深度/节点数/签名）一律取 v4 口径，不再拆壳。
  ② `TreeGenConfig` **抛开 legacy**：范围声明只有 `weights`（统一组语法）与
     `scope`（ScopeSpec）两个入口 —— 删掉 v52b 的 `ts_weights` / `math_weights`
     / `func_allowlist` 三个 legacy 字段与其归一化路径（历史包袱）。
     默认范围 = `scope_adapter.default_scope_spec()`（全部可搜索分类等权，
     **每函数等权**，口径变更登记见该模块）。
  ③ 新增 `facts` / `space` 两个只读出口（`ScopeFacts` / `SampleSpace`）——
     引擎的生成侧与验证侧共用同一份事实，**验证不再走 `constraints.ConstraintManager`**
     （那族约束器绑 Python `ast`，喂 IR 会静默判非法；v53 改用 v4 `ScopeFacts.violations`，
     IR 原生、明确报错）。

[纪律] 事实源一律经 **v4 顶层契约面**（`ScopeFacts`）与**版本中立资产**
  （`utils/ast/core` 的 `VALID_FUNC_CATEGORIES`）取得；不 import v4 子模块内部件。
"""

from dataclasses import dataclass, field
from typing import Callable, Dict, Optional
import random
import logging

# [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名一律直取原名（v53 是 v4 原生
#   断代引擎，只有一个 AST 后端 ⇒ 版本前缀失去指代对象；实测无本地同名撞车，
#   纯重命名、行为零变化）
from utils.ast.v4 import (
    Node, ScopeFacts, SampleSpace, parse_expression, expr_str, depth,
    node_count, canonical_key,
)

from .scope_adapter import default_scope_spec, to_flat_pool

logger = logging.getLogger(__name__)

__all__ = ['EvolutionConfig', 'Individual', 'TreeGenConfig']


# ============================================================
# GP 默认变量/常数池
# ============================================================

GP_VARIABLES = ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']
GP_CONSTANTS = [0.0, 0.5, 1.0, -1.0, 2.0, 0.01, 0.02, 0.05, 1.5, 3.0]

# 形状层默认权重（**节点类型**分布；函数类合计 45%）：
#   形状层只管"函数节点 vs 形状节点"，**类间（趋势/动量/…）比例一律由范围
#   声明（weights / scope）决定** —— 两级正交，不做双重控制（v52b 2026-09-14
#   的重构结论，v53 沿用）。
_DEFAULT_GROUP_WEIGHTS: Dict[str, float] = {
    'func': 45, 'comparison': 15,
    'logic': 13, 'binary_op': 13, 'unary_op': 9, 'ternary': 5,
}

# 形状层合法的组键（启动期校验：未知键**报错**，不静默落进 else 分支）
_VALID_SHAPE_GROUPS = frozenset(_DEFAULT_GROUP_WEIGHTS)


# ============================================================
# 范围解析事实源（版本中立资产 + v4 事实面；进程内缓存一次）
# ============================================================

_SOURCES_CACHE = None


def _registry_sources():
    """→ (func_registry, func_categories, valid_categories)，供 `resolve_scope` 注入。

    [设计] `utils/ast/constraints.py` 是跨版本共用件，其默认事实源锚在 v2（用户
    2026-10-07 拍板不为某一代引擎改锚）⇒ 引擎侧必须走它的**注入缝**按自己的
    事实源解析。这里的事实源 = v4 `ScopeFacts`（读 core 声明数据）+ core 的
    合法分类集。**不 import v4 的 registry 子模块**（内部件）。
    """
    global _SOURCES_CACHE
    if _SOURCES_CACHE is None:
        from utils.ast.core import VALID_FUNC_CATEGORIES
        facts = ScopeFacts(allow_diagnostics=True)
        registry = dict(facts.functions)
        buckets: Dict[str, list] = {}
        for name, spec in registry.items():
            buckets.setdefault(spec.category, []).append(name)
        categories = {c: tuple(sorted(v)) for c, v in buckets.items()}
        _SOURCES_CACHE = (registry, categories, VALID_FUNC_CATEGORIES)
    return _SOURCES_CACHE


# ============================================================
# TreeGenConfig — 树生成概率配置（= 搜索空间声明）
# ============================================================

@dataclass
class TreeGenConfig:
    """树生成概率配置（= 搜索空间声明）。

    ── 声明入口（两个，互斥）──
      【首推】统一组语法 `weights`：预置组（8 场景分类）+ 自定义组 + 单函数份额；
      【工具链】`scope=ScopeSpec(...)`（程序化构造，完整无糖）。
      两者皆空 → **默认范围**（全部可搜索分类、每函数等权）。

    ── 引擎私有（不进契约7）──
      `group_weights` / `mode` / `var_weights` / `var_allowlist` / `rng`。

    [删除] 2026-10-08 波二：**不搬 legacy 字段** `ts_weights` / `math_weights` /
      `func_allowlist` —— 它们是 v52b 的兼容入口（把旧两池归一化为 weights）。
      v53 是断代新引擎，只留 `weights` 与 `scope`；需要旧写法请直接用 v52b。
      迁移对照：`ts_weights={'a':3,'b':1}` → `weights={'a':3,'b':1}`；
      `func_allowlist={'a','b'}` → `weights={'a','b'}`（集合档）。
    """

    mode: Optional[str] = None
    group_weights: Dict[str, float] = field(
        default_factory=lambda: dict(_DEFAULT_GROUP_WEIGHTS))
    # ── 范围声明（二选一）──
    weights: Optional[object] = None
    scope: Optional[object] = None
    # ── 变量声明 ──
    var_weights: Dict[str, float] = field(
        default_factory=lambda: {v: 1.0 for v in GP_VARIABLES})
    var_allowlist: Optional[set] = None
    # ── 随机源（None = 引擎托管，run() 按 random_seed 重种）──
    rng: Optional[random.Random] = None
    _rng_managed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self):
        # ① rng 归一化（类型错误启动期报错，不静默）
        if self.rng is None:
            self.rng = random.Random()
            self._rng_managed = True
        elif not isinstance(self.rng, random.Random):
            raise TypeError(
                f"TreeGenConfig.rng 必须是 random.Random 实例（生成侧消费 choices/"
                f"choice/gauss 等接口），收到 {type(self.rng).__name__}。"
                f"numpy 随机流由引擎的 random_seed 单独管理，勿传入此处。")
        else:
            self._rng_managed = False

        # ② 形状层键校验（未知键报错）
        if not self.group_weights:
            self.group_weights = dict(_DEFAULT_GROUP_WEIGHTS)
        bad_groups = sorted(set(self.group_weights) - _VALID_SHAPE_GROUPS)
        if bad_groups:
            raise ValueError(
                f"group_weights 含未知形状组: {bad_groups}\n"
                f"  合法形状组: {sorted(_VALID_SHAPE_GROUPS)}\n"
                f"  [说明] 类间比例请用 weights / scope 表达（形状层只管节点类型）")

        # ③ 声明入口互斥
        if self.weights is not None and self.scope is not None:
            raise ValueError(
                "范围声明入口冲突：同时给出了 weights 和 scope，请只用一个"
                "（推荐 weights；scope=ScopeSpec 为程序化构造）")
        if self.scope is not None:
            if isinstance(self.scope, dict):
                raise ValueError(
                    "scope= 收到 dict：请改用统一组语法 TreeGenConfig(weights={...})，"
                    "或构造 utils.ast.constraints.ScopeSpec")
            if not hasattr(self.scope, 'categories'):
                raise ValueError(
                    f"scope= 类型不支持: {type(self.scope).__name__}"
                    "（要求 utils.ast.constraints.ScopeSpec，或改用 weights）")

        # ④ 变量声明校验
        if self.var_allowlist:
            from utils.ast.v4 import is_valid_variable
            bad = sorted(str(v) for v in self.var_allowlist
                         if not is_valid_variable(str(v)))
            if bad:
                raise ValueError(f"var_allowlist 含未注册变量: {bad}")

        # ⑤ 范围解析（事实源走注入缝，见 _registry_sources）
        from utils.ast.constraints import resolve_scope, weights_to_scope_spec
        if self.weights is not None:
            spec = weights_to_scope_spec(self.weights,
                                         variables=self.var_allowlist)
        elif self.scope is not None:
            spec = self.scope
        else:
            spec = default_scope_spec()
        registry, categories, valid_cats = _registry_sources()
        self._resolved = resolve_scope(
            spec, func_registry=registry, func_categories=categories,
            valid_categories=valid_cats)
        self._flat_pool, self._category_weights = to_flat_pool(self._resolved)

        # ⑥ 生效变量集：闭集声明 → 解析产物；否则 var_weights 的键
        self._allowed_variables = (
            {str(v).upper() for v in self._resolved.variables}
            if self._resolved.variables
            else {str(v).upper() for v in self.var_weights})

        # ⑦ 事实面 + 采样空间（生成侧与验证侧共用同一份事实，构建一次后缓存）
        self._facts = ScopeFacts(functions=set(self._flat_pool),
                                 variables=self._allowed_variables or None)
        self._space = SampleSpace(self._flat_pool, facts=self._facts)

    # ── 范围消费出口 ──

    @property
    def resolved_scope(self):
        """解析产物（ResolvedScope）：分类池 + 权重 + 剔除原因 + 警告。"""
        return self._resolved

    @property
    def flat_pool(self) -> Dict[str, float]:
        """平铺函数池（一级采样）：{函数名: raw_weight}（生成侧唯一采样源）。"""
        return self._flat_pool

    @property
    def resolved_category_weights(self) -> Dict[str, float]:
        """分类 → 归一化权重（**解析产物**，只读；仅供报告/核对）。"""
        return self._category_weights

    @property
    def allowed_variables(self) -> set:
        """生效变量集（闭集声明时为解析产物，否则为 var_weights 的键）。"""
        return set(self._allowed_variables)

    @property
    def facts(self) -> ScopeFacts:
        """范围事实面（arity / slots / data_args / siblings / violations / check）。

        [新增] 2026-10-08 波二：验证侧的正典 —— **不再需要
        `constraints.ConstraintManager`**（那族约束器绑 Python ast，喂 IR 会
        静默判非法）。引擎一律用 `facts.violations(tree)` 做范围校验。
        """
        return self._facts

    @property
    def space(self) -> SampleSpace:
        """采样空间（v4 `SampleSpace`，产出 IR；见 `utils/ast/v4/AI.md` §6）。"""
        return self._space

    @space.setter
    def space(self, v: SampleSpace) -> None:
        """[新增] 2026-10-08 v9：**分布层可换、事实层不可换**。

        `facts` 保持只读（property 无 setter）＝验证闸的候选范围结构性刚性；
        只有 `space`（采样分布）可被引擎的自适应聚焦（`weight_provider`）每代
        重建。二者分离正是"灵活性加在分布层，刚性留在边界层"的 API 化。
        """
        if not isinstance(v, SampleSpace):
            raise TypeError(
                f'space 只接受 SampleSpace 实例，收到 {type(v).__name__}')
        self._space = v

    def describe(self) -> str:
        """一行范围摘要（供实验日志）。"""
        return self._resolved.summary()


DEFAULT_TREE_GEN_CONFIG = TreeGenConfig()


# ============================================================
# Individual
# ============================================================

@dataclass
class Individual:
    """GP 个体。

    与 v52b 的唯一结构差异：`tree` 是 **v4 IR `Node`**（无 `ast.Expression` 外壳），
    故派生字段一律取 v4 口径（`expr_str` / `depth` / `node_count` / `canonical_key`）。

    `expression` 是只读别名（`IndividualLike` 协议要求 `expression` / `fitness` /
    `depth` 三个字段，供 orchestrator / archive 使用）。
    """
    tree: Optional[Node]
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
        """表达式字符串（IndividualLike 协议字段，别名 expression_str）。"""
        return self.expression_str

    def __post_init__(self):
        """自动填充派生字段（`Individual(tree=...)` 直造时也成立）。

        为什么必须补：`QuickFilter` 读空串会**永远拒绝** ⇒ `fill_population`
        随机填充死循环（CPU 100% 不退出）—— v52b 2026-08-25 的实测事故，v53 沿用防护。
        """
        if self.tree is not None:
            if not self.expression_str:
                self.expression_str = expr_str(self.tree) or ''
            if self.depth <= 0:
                self.depth = depth(self.tree)
            if self.node_count <= 0:
                self.node_count = node_count(self.tree)
            if not self.signature:
                try:
                    self.signature = canonical_key(self.tree)
                except Exception:
                    self.signature = ''

    @staticmethod
    def from_expr(expr_text: str, generation: int = 0,
                  is_seed: bool = False) -> 'Individual':
        """从表达式字符串创建个体（v4 parse，返回 IR 树）。"""
        tree = parse_expression(expr_text)
        try:
            sig = canonical_key(tree)
        except Exception:
            sig = expr_text                      # 非法树兜底
        return Individual(
            tree=tree, expression_str=expr_text,
            depth=depth(tree), node_count=node_count(tree),
            generation=generation, is_seed=is_seed, signature=sig)


# ============================================================
# EvolutionConfig（搜索怎么跑）
# ============================================================

@dataclass
class EvolutionConfig:
    """进化算法控制参数（与 TreeGenConfig 分离：这管"搜索怎么跑"）。

    字段与 v52b 一致（除去 v52b 从未消费的死字段）—— 数值默认沿用 v52b，
    便于 v53 vs v52b 同题对照时把差异归因于"实现"而非"配置"。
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
    parallel_workers: int = 4          # 预留（当前引擎串行评估）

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

    # ── 自适应聚焦（分布层）[新增] 2026-10-08 v9 ──
    # 签名 `(gen, island_idx, direction_report) -> Optional[Mapping[str, float]]`；
    # 返回 None = 本代本岛沿用静态声明权重。约束（"分布可动、边界不可动"）：
    #   · 引擎只重建 `SampleSpace`（分布），`facts` 不换 ⇒ 验证闸候选范围刚性；
    #   · 键越出声明范围 ⇒ `ScopeError`（SampleSpace 构造闸，不静默裁剪——红线 2）；
    #   · 初始种群恒用静态声明权重（初始多样性跟随声明，自适应自第 1 代起基于证据）；
    #   · None（默认）= 关闭，行为与无此字段逐位一致。
    weight_provider: Optional[Callable[[int, int, Dict],
                                       Optional[Dict[str, float]]]] = None


DEFAULT_EVO_CONFIG = EvolutionConfig()
