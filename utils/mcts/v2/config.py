"""
core/config.py — 引擎参数 + 动作配置（v2 独立模块）
=============================================================================

EngineConfig  : v2 新增，引擎主循环参数（v1 散落在 MCTSConfig 中的字段）
ActionConfig  : v1 搬运，7 种 AST 动作的空间边界

[重构] 2026-08-06 EngineConfig 与 ActionConfig 分离：引擎参数与动作空间边界不再耦合。
"""

import logging
import random
from dataclasses import dataclass, field
from typing import List, Set, Optional

logger = logging.getLogger(__name__)


# ============================================================
# 引擎参数
# ============================================================

@dataclass
class EngineConfig:
    """MCTS 搜索引擎参数（v2 新增，无默认值 = 调用方必须显式指定）

    所有参数均为领域无关的搜索控制参数，不含动作/变量/函数等业务配置。
    """

    # ── 迭代控制 ──
    n_iterations: int = 500          # 总迭代次数
    n_trees: int = 1                 # 并行树数（多树=多线程评估，默认单树串行）
    early_stop_rounds: int = 0       # 早停轮数（0=不停）
    max_depth: int = 6               # 最大 AST 深度

    # ── 选择策略参数 ──
    selection_mode: str = 'bayesian_ucb'  # standard_ucb | bayesian_ucb | puct
    ucb_constant: float = 1.414     # UCB 探索常数
    gamma: float = 0.05             # 贝叶斯深度折扣
    beta: float = 0.01              # 贝叶斯出度折扣

    # ── 扩展参数 ──
    n_branches: int = 3             # 每次扩展生成的子节点数
    enable_graft: bool = False      # 允许嫁接动作

    # ── 最优池参数 ──
    best_pool_size: int = 20        # 全局最优池容量（v1 默认 20）
    enable_diverse_pool: bool = True # 结构签名去重

    # ── 相似度折扣 ──
    enable_similarity_discount: bool = False  # AlphaCFG 相似度折扣（默认关）
    similarity_threshold: float = 0.3
    top_k_similar: int = 1

    # ── 日志 ──
    verbose: bool = True            # 打印进度
    log_every: int = 50             # 每 N 轮打印

    # ── 随机种子 ──
    seed: Optional[int] = None

    def __post_init__(self):
        if self.n_iterations < 1:
            raise ValueError("n_iterations 必须 >= 1")
        if self.max_depth < 1:
            raise ValueError("max_depth 必须 >= 1")
        if self.n_trees < 1:
            raise ValueError("n_trees 必须 >= 1")


# ============================================================
# 动作空间配置（v1 搬运）
# ============================================================

@dataclass
class ActionConfig:
    """7 种 AST 局部变换的动作空间边界

    定义哪些变量/函数/参数可用，以及哪些动作允许。
    这个配置在各场景（因子/择时）中通常不同。
    """

    # 变量列表
    allowed_variables: List[str] = field(default_factory=list)
    # 函数允许集
    allowed_functions: Set[str] = field(default_factory=set)
    # 可用动作
    allowed_actions: List[str] = field(default_factory=lambda: [
        'change_param', 'change_variable', 'change_function',
        'wrap_function', 'unwrap_function', 'add_condition', 'graft',
    ])
    # 窗口参数候选
    param_windows: List[int] = field(default_factory=lambda: [5, 10, 20, 60, 120])
    # 阈值候选
    param_thresholds: List[float] = field(default_factory=lambda: [0.05, 0.1, 0.2])
    # 随机种子
    seed: Optional[int] = None

    # ── [新增] 2026-09-14 契约7 §8.3：范围声明（与 GP TreeGenConfig 同源）──
    #   "同一份声明，两个引擎各取所需"：MCTS 只消费**集合档**——
    #   展平为 allowed_functions，权重信息忽略（方向由 UCB 决定）。
    #   统一组语法（首推，2026-09-14 最优方案：组 = 预算单位，成员自动展平）：
    #     weights={'trend': 30, 'my_pack': (['rsi', 'cci'], 15), 'natr': 5}
    #   分字段写法（等价）：
    #     category_weights={'trend': 20} / {'trend'}（集合档）
    #     func_weights={'volatility': {'natr': 3, 'atr': 1}} / {'natr', 'atr'}
    #   var_allowlist：变量闭集（触发多变量原语自动剔除 + allowed_variables 收敛）。
    weights: Optional[object] = None
    category_weights: Optional[object] = None
    func_weights: Optional[object] = None
    var_allowlist: Optional[Set[str]] = None

    @classmethod
    def from_scope(cls, resolved, *, variables=None,
                   allowed_actions: Optional[List[str]] = None,
                   param_windows: Optional[List[int]] = None,
                   param_thresholds: Optional[List[float]] = None,
                   seed: Optional[int] = None) -> 'ActionConfig':
        """契约7 §8.7 **集合档**：从范围解析产物（ResolvedScope）构造动作空间。

        MCTS 是"集合 + UCB"引擎，**不消费概率档**：
          · 只取候选集（`flatten_functions()`）与变量集（`ResolvedScope.variables`）；
          · 权重信息一律忽略（MCTS 的方向选择由 UCB 负责，不由配置权重决定）；
          · 需要"概率先验"的场景属 MCTS 内部机制演进（见契约7 §8.7 注：
            `node.prior_quality` 已由 BayesianUCB/PUCT 消费），不在本入口范围内。

        与 GP 的一致性：同一份范围声明，GP 走"分类 → 原语两级按权重采样"，
        MCTS 走"展平集合 + UCB"——两引擎的范围**语义相同、机制不同**（契约7 §8.1）。

        Args:
            resolved: `utils.ast.constraints.resolve_scope` 的产物
            variables: 变量集覆盖（缺省用 resolved.variables；两者皆空 → 报错）
            allowed_actions / param_windows / param_thresholds / seed: 透传（None = 用默认）
        """
        funcs = set(resolved.flatten_functions())
        if not funcs:
            raise ValueError("范围为空：无可用函数（契约7 不变量2：搜索空间不能为空）")
        vars_ = list(variables) if variables else list(resolved.variables)
        if not vars_:
            raise ValueError(
                "变量集为空：请在范围声明中用变量闭集声明，或显式传入 variables=")

        # 契约7 §8.7：未被本引擎消费的信息必须可见（不静默）
        cw = dict(getattr(resolved, 'category_weights', {}) or {})
        if len({round(v, 9) for v in cw.values()}) > 1:
            logger.info(
                "[MCTS] 范围声明含分类权重，但 MCTS 只消费集合档"
                "（方向由 UCB 决定，权重已忽略）——如需概率聚焦请用 GP 或后续扩展点")

        kw = {'allowed_functions': funcs, 'allowed_variables': vars_}
        if allowed_actions is not None:
            kw['allowed_actions'] = list(allowed_actions)
        if param_windows is not None:
            kw['param_windows'] = list(param_windows)
        if param_thresholds is not None:
            kw['param_thresholds'] = list(param_thresholds)
        if seed is not None:
            kw['seed'] = seed
        return cls(**kw)

    def __post_init__(self):
        # ── [新增] 2026-09-14 契约7：范围声明 → 集合（MCTS 只消费集合档）──
        #   显式之间冲突不静默：allowed_functions 与声明字段同时给 → 报错；
        #   weights 与 category_weights/func_weights = 同一份声明的两种写法 → 互斥。
        has_weights = bool(self.weights)
        has_fields = bool(self.category_weights) or bool(self.func_weights)
        if has_weights and has_fields:
            raise ValueError(
                "同时声明了 weights 与 category_weights/func_weights——同一份声明的"
                "两种写法互斥，请只用一个（推荐 weights，见契约7 §8.3）")
        has_decl = has_weights or has_fields
        if has_decl and self.allowed_functions:
            raise ValueError(
                "同时声明了 allowed_functions 与范围声明（weights / "
                "category_weights / func_weights）——两套显式声明冲突，请二选一"
                "（声明式写法会自动展平为集合）")
        if has_decl:
            from utils.ast.constraints import (fields_to_scope_spec, resolve_scope,
                                               weights_to_scope_spec)
            resolved = resolve_scope(
                weights_to_scope_spec(self.weights, variables=self.var_allowlist)
                if has_weights else
                fields_to_scope_spec(category_weights=self.category_weights,
                                     func_weights=self.func_weights,
                                     variables=self.var_allowlist))
            self.allowed_functions = set(resolved.flatten_functions())
            if resolved.variables:
                self.allowed_variables = sorted(resolved.variables)
            self._resolved = resolved          # 供报告/一致性核对（只读产物）
        elif self.var_allowlist:
            # 变量闭集自动收窄（与 GP/v1 同一实现：公共层 narrow_by_variables）
            from utils.ast.constraints import narrow_by_variables
            keep, _dropped = narrow_by_variables(self.allowed_functions,
                                                 self.var_allowlist)
            self.allowed_functions = set(keep)
            self.allowed_variables = sorted({str(v).upper()
                                             for v in self.var_allowlist})

        if not self.allowed_variables:
            raise ValueError("allowed_variables 不能为空（请显式指定，或用范围声明/"
                             "var_allowlist）")
        if not self.allowed_functions:
            raise ValueError("allowed_functions 不能为空（请显式指定，或用 "
                             "category_weights/func_weights 声明）")
        # [修复] 2026-08-26 源头有序化：allowed_functions 原为 set（无序），
        # 遍历顺序依赖 PYTHONHASHSEED 导致同样 seed 结果不可复现。
        # 统一转 sorted list，从源头根治（下游 actions.py 遍历即为确定顺序）。
        self.allowed_functions = sorted(self.allowed_functions)
