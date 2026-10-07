# -*- coding: utf-8 -*-
"""
utils/gp/v52b/config.py — 进化配置 + Individual + 树生成配置
=============================================================================
[新增] 2026-08-10 从 v5 engine.py 的散落参数 + dict config 提取为 dataclass。
[独立] 2026-08-13 内嵌 Individual/TreeGenConfig/权重管理，不再依赖 v5。
[清理] 2026-10-08（用户拍板"减少 v52b 历史包袱"）—— **行为零变化**：
  · 删 legacy 三字段 `ts_weights` / `math_weights` / `func_allowlist` 与其
    __post_init__ 归一化 / 迁移提示日志 —— **零外部消费者**（全库 grep：v52b 的
    直接消费脚本只有 AI_tez/exp14/01-a、03-a，均用 `weights=`；其余用 legacy 字段
    的项目脚本走的是 v5/v51 另一套 TreeGenConfig）。
  · 删 `scope_adapter.legacy_to_scope_spec`（转换器）、`scope_to_category_pools`
    （已弃用零调用）。
  · 删 `category_pools` 属性（已弃用零调用）与 `pool_of()`（**坏的死代码**：
    引用从不存在的 `self._category_pools`，一调用即 AttributeError）与
    `sample_category()`（零调用，一级平铺后已被 `flat_pool` 取代）。
  · 默认池等价改写：`TreeGenConfig()` 裸构造仍产出**逐位相同**的 `flat_pool`
    —— 由 `scope_adapter.default_scope_spec()` 直接构造原 legacy 分层式声明
    （`CategoryScope(weight=n_cat)`，事实源仍是 v3）。验收：快照逐位对拍
    `tmp/v52b_scope_snapshot.py`。
  清理边界：v52/v51/v5/v6 一律不动；`weights` / `scope` 两入口语义不变。

设计原则（对齐 MCTS v2 的"复制独立文件"）:
  - EvolutionConfig: 进化算法控制参数（"搜索怎么跑"）—— v52b 专属
  - TreeGenConfig: AST 生成参数（"树怎么长"）
  - Individual: 数据结构
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict
import ast
import random
import logging

from utils.ast.v3 import parse_expression, tree_depth, tree_node_count
from utils.ast.v3 import canonical_key, expr_str

logger = logging.getLogger(__name__)

__all__ = ['EvolutionConfig', 'Individual', 'TreeGenConfig']


# ============================================================
# GP 默认变量/常数池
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


# ============================================================
# TreeGenConfig — 树生成概率配置（= 搜索空间声明）
# ============================================================

@dataclass
class TreeGenConfig:
    """树生成概率配置（= 搜索空间声明）

    控制 GP 随机生树时变量/函数的选择偏置，引导搜索往特定方向聚焦。

    ── 声明入口（两个，互斥；2026-10-08 起**仅剩这两个**）──
      【首推】统一组语法 `weights`：预置组（8 场景分类）+ 自定义组 + 单函数份额；
      【工具链】`scope=ScopeSpec(...)`（程序化构造，完整无糖）。
      两者皆空 → **默认范围**（分层式、按分类规模加权 —— 与被删 legacy 默认路径
      逐位一致，见 scope_adapter.default_scope_spec 的等价性说明）。

    ── 引擎私有（不进契约7）──
      `group_weights` / `mode` / `var_weights` / `var_allowlist` / `rng`。

    [删除] 2026-10-08 legacy 字段：原 `ts_weights` / `math_weights` / `func_allowlist`
      在 2026-09-14 起已是"冻结自动归一化"入口，本轮直接删除（零外部消费者）。
      迁移对照（机械可换）：
        ts_weights={'ts_mean': 3, 'ts_std': 1}  → weights={'ts_mean': 3, 'ts_std': 1}
        ts_weights={'atr': 1}                   → weights={'volatility': ({'atr': 1}, 1)}
        func_allowlist={'a', 'b'}               → weights={'a', 'b'}（集合档）
    """

    mode: Optional[str] = None
    group_weights: Dict[str, float] = field(
        default_factory=lambda: dict(_DEFAULT_GROUP_WEIGHTS))
    # ── 范围声明（二选一，互斥）──
    weights: Optional[object] = None
    scope: Optional[object] = None
    # ── 变量声明 ──
    var_weights: Dict[str, float] = field(
        default_factory=lambda: {v: 1.0 for v in GP_VARIABLES})
    var_allowlist: Optional[set] = None
    # [修复] 2026-10-04 P1-18: rng 默认 None（= 引擎托管）。
    #   None / 不显式给 → __post_init__ 造熵种子 rng 并标 _rng_managed=True，
    #     裸用 TreeGenConfig 行为与改前一致（每次随机）；经引擎时由引擎按
    #     random_seed 重种（run 开头，每次 run 重种，同 seed 的两次 run 逐位一致）。
    #   显式传入 random.Random 实例 → _rng_managed=False，引擎**绝不替换**。
    rng: Optional[random.Random] = None
    # 非构造字段：rng 是否由引擎托管（True ⇒ run() 开头按 random_seed 重种）
    _rng_managed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self):
        """默认值填充 + 声明入口校验 + 范围解析（生成侧唯一来源）。

        语义约定（契约7 不变量2：冲突不静默）：
          · **空 = 未指定**：weights/scope 皆空 → 默认范围（`default_scope_spec`）。
            要表达"空范围"请用 `weights={'a', 'b'}`（集合档）显式点名。
          · 未注册函数名 / 未注册变量名 / 入口冲突 ⇒ 启动期报错。
        """
        # rng 来源归一化（类型错误**启动期报错**，不静默）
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

        if not self.group_weights:
            self.group_weights = dict(_DEFAULT_GROUP_WEIGHTS)
        # 形状层键校验：未知键**报错**（不静默）——否则旧分类键
        # （ts_function/math_function）会落进形状层 else 分支被当 ternary 处理。
        _bad_groups = sorted(set(self.group_weights) - _VALID_SHAPE_GROUPS)
        if _bad_groups:
            raise ValueError(
                f"group_weights 含未知形状组: {_bad_groups}\n"
                f"  合法形状组: {sorted(_VALID_SHAPE_GROUPS)}\n"
                f"  [迁移] 2026-09-14 旧分类键 'ts_function'/'math_function' 已合并为 "
                f"'func'（函数类节点占比）；类间比例请用 weights 表达"
                f"（契约7 §8.3）")

        # ── 声明入口互斥 + 类型校验 ──
        _active = sum(1 for x in [self.weights, self.scope] if x is not None)
        if _active > 1:
            raise ValueError(
                "范围声明入口冲突: 同时给出了 weights 和 scope，请只用一个"
                "（推荐 weights；scope=ScopeSpec 为程序化构造）")
        if self.scope is not None:
            if isinstance(self.scope, dict):
                raise ValueError(
                    "scope= 收到 dict：请改用统一组语法 TreeGenConfig(weights={...})，"
                    "或构造 utils.ast.constraints.ScopeSpec")
            if not hasattr(self.scope, 'categories'):
                raise ValueError(
                    f"scope= 类型不支持: {type(self.scope).__name__}"
                    "（要求 utils.ast.constraints.ScopeSpec，或改用统一组语法 weights）")

        # 变量闭集校验
        from utils.ast.v3 import is_valid_variable
        if self.var_allowlist:
            bad = sorted(str(v) for v in self.var_allowlist
                         if not is_valid_variable(str(v)))
            if bad:
                raise ValueError(f"var_allowlist 含未注册变量: {bad}")

        # ── 契约7：解析范围 → 组池 + 组权重（生成侧唯一来源）──
        #   `utils/ast/constraints.py` 是**跨版本共用件**（默认锚在 v2），
        #   v52b 按 v3 的事实源解析，走它的**注入缝**（2026-09-14 起预留）。
        from utils.ast.constraints import (resolve_scope,
                                           weights_to_scope_spec)
        from utils.ast.v3 import FUNC_CATEGORIES as _V3_CATS
        from utils.ast.v3 import FUNC_REGISTRY as _V3_REGS
        from utils.ast.core import VALID_FUNC_CATEGORIES as _VALID_CATS
        from .scope_adapter import default_scope_spec, to_flat_pool

        if self.weights:
            _spec = weights_to_scope_spec(self.weights,
                                          variables=self.var_allowlist)
        elif self.scope is not None:
            _spec = self.scope
        else:
            # 默认范围：等价于被删的 legacy 分层式路径（flat_pool 逐位不变）
            _spec = default_scope_spec(var_allowlist=self.var_allowlist)
        self._resolved = resolve_scope(
            _spec,
            func_registry=_V3_REGS,
            func_categories=_V3_CATS,
            valid_categories=_VALID_CATS)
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

        每个函数的权重 = 其分类权重 × 组内显式比例（无显式时 = 分类权重本身，不除以 n）。
        """
        return self._flat_pool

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

    def to_syntax_constraint(self):
        """验证侧出口（契约7 §8.8 双道闸）：白名单约束，注入 constraint_manager。"""
        return self._resolved.to_syntax_constraint()

    def describe(self) -> str:
        """一行范围摘要（供实验日志）。"""
        return self._resolved.summary()


# 默认配置 = 全部走 default_factory；保留符号供下游引用
DEFAULT_TREE_GEN_CONFIG = TreeGenConfig()

_FILL_GROUP_KEYS = list(DEFAULT_TREE_GEN_CONFIG.group_weights.keys())


# ============================================================
# Individual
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
                self.expression_str = expr_str(self.tree) or ''
            if self.depth <= 0:
                self.depth = tree_depth(self.tree.body)
            if self.node_count <= 0:
                self.node_count = tree_node_count(self.tree.body)
            if not self.signature:
                try:
                    self.signature = canonical_key(self.tree.body)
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
            sig = canonical_key(tree.body)
        except Exception:
            sig = expr_str  # 非法树兜底
        return Individual(
            tree=tree, expression_str=expr_str,
            depth=tree_depth(tree.body), node_count=tree_node_count(tree.body),
            generation=generation, is_seed=is_seed,
            signature=sig,
        )


# ============================================================
# EvolutionConfig（v52b 专属）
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
