"""
utils/mcts/v1/config.py — MCTS 动作空间配置

MCTS 不需要 GP 的"树生成权重"，只需要定义:
  1. 允许哪些变量/函数（搜索空间边界）
  2. 允许哪些动作（动作空间）
  3. 参数的可选值（窗口/阈值）

函数池从 AST v2 FUNC_REGISTRY 动态读取——注册新函数后 MCTS 自动可用。
探索级函数集可通过 get_functions_by_category() 按分类组合。
"""

import random
from dataclasses import dataclass, field
from typing import Set, List, FrozenSet, Optional


# ============================================================
# 函数池 — 从 AST v2 注册表动态读取
# ============================================================

# 可搜索场景分类（2026-09-14 分类换代：8 个场景词；diagnostic 为隔离标记不在此列）
_SEARCHABLE_CATEGORIES: tuple = (
    'trend', 'momentum', 'volatility', 'location',
    'relation', 'stats', 'math', 'cross_section',
)


def get_functions_by_category(*categories: str) -> Set[str]:
    """按场景分类获取函数集，用于探索级原语配比。

    例:
      get_functions_by_category('trend', 'math')          → {ema, ts_slope, abs, log, ...}
      get_functions_by_category('cross_section')          → {cs_rank, cs_zscore, ...}

    [历史包袱] 2026-09-14 前分类为"技术来源"（ts_function/ta_function/...），
      类名全部作废，迁移对照见 utils/ast/v2/registry.py 顶部注释。
    """
    try:
        from utils.ast.v2.registry import FUNC_CATEGORIES, FUNC_REGISTRY
        funcs = set()
        for cat in categories:
            funcs.update(FUNC_CATEGORIES.get(cat, []))
        return {f for f in funcs
                if f in FUNC_REGISTRY
                and FUNC_REGISTRY[f].data_args > 0
                and not FUNC_REGISTRY[f].macro_body}
    except ImportError:
        return set()


def get_functions_except(*exclude_categories: str) -> Set[str]:
    """获取排除指定分类后的函数集（**手工工具**，产出裸集合）。

    [定位] 2026-09-14 契约7 落地后，声明式入口已覆盖本函数的典型用途——
      新代码优先用 `ActionConfig(category_weights=..., func_weights=...,
      var_allowlist=...)`：
        · "单变量探索排除多变量指标" → `var_allowlist={'HIGH'}` 自动收窄
          （`narrow_by_variables`：含注册校验 + 剔除可见性）；
        · "排除某分类" → 声明分类白名单（未列分类 = 0）。
      本函数保留为公开工具，但**产出不经范围解析**（无注册校验 / 无变量适配 /
      无剔除记录），仅在临时探查时使用；注意其排除结果不写 `dropped`。

    例（单变量探索排除波动类指标）:
      get_functions_except('volatility')  → 所有非波动类的场景函数
    """
    try:
        from utils.ast.v2.registry import FUNC_CATEGORIES
        exclude = set()
        for cat in exclude_categories:
            exclude.update(FUNC_CATEGORIES.get(cat, []))
        return _get_default_functions() - exclude
    except ImportError:
        return set()


def _get_default_functions() -> Set[str]:
    """按场景分类获取构建块函数集（排除 diagnostic 诊断隔离类）。

    [历史包袱] 原实现为 `('ts_function', 'cs_function', 'ta_function',
      'feature_function', 'math_function')`（技术来源分类，已作废）。
    """
    return get_functions_by_category(*_SEARCHABLE_CATEGORIES)


# [删除] 2026-09-14 `_filter_funcs_by_vars`：变量闭集过滤统一由
#   `utils.ast.constraints.narrow_by_variables` 承担（契约7 §8.5 原则 V 的唯一实现）。
#   原实现是"同一纪律多处实现"的典型（GP v51 `_filter_funcs_by_var_scope`、
#   MCTS v1 本函数），各写过一遍、各有过同构缺陷。现 ActionConfig.__post_init__
#   直接调用公共层，删掉本地副本。


# ============================================================
# 回退默认值（FUNC_REGISTRY 不可用时）
# ============================================================

_DEFAULT_FUNCTIONS_FALLBACK: FrozenSet[str] = frozenset({
    'ts_rank', 'ts_mean', 'ts_std', 'ts_roc', 'ts_delta',
    'ts_sum', 'ts_max', 'ts_min', 'ts_skew', 'ts_kurt',
    'ts_mad', 'ts_ema', 'ts_wma', 'ts_delay',
    'cs_rank', 'cs_zscore', 'cs_scale',
    'abs', 'log', 'sign', 'sqrt', 'square', 'cube', 'neg',
})

# ── 默认变量池 ──
DEFAULT_VARIABLES: FrozenSet[str] = frozenset({
    'CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT',
})

# ── 默认动作池 ──
DEFAULT_ACTIONS: FrozenSet[str] = frozenset({
    'change_param',
    'change_variable',
    'change_function',
    'wrap_function',
    'unwrap_function',
    'add_condition',
    # graft 需要最优池，由 engine 单独控制
})

# ── 默认窗口参数可选值（全局回退，按函数粒度的参数优先查 registry.param_pool）──
DEFAULT_PARAM_WINDOWS: List[int] = [5, 10, 20, 40, 60]

# ── 默认阈值参数可选值 ──
DEFAULT_PARAM_THRESHOLDS: List[float] = [0.0, 0.01, 0.02, 0.05, 0.1]


# ============================================================
# ActionConfig
# ============================================================

@dataclass
class ActionConfig:
    """MCTS 动作空间配置

    只定义"能做什么"，不定义"怎么做"的权重。
    MCTS 的方向选择由 UCB 负责，不由配置权重决定。

    参数:
      allowed_functions: None=从 FUNC_REGISTRY 自动获取全部; set=限定函数集
      var_allowlist: 变量白名单, 设为非空时 auto_filter_funcs 自动排除不兼容函数
      auto_filter_funcs: True=自动根据 var_allowlist 排除 data_vars 超限的函数
    """

    # ── 随机数 ──
    rng: random.Random = field(default_factory=random.Random)

    # ── 搜索空间边界 ──
    allowed_variables: Set[str] = field(default_factory=lambda: set(DEFAULT_VARIABLES))
    # [调整] 2026-09-14：factory 改空集 + __post_init__ 填充默认池——这样能区分
    #   "用户显式给的 allowed_functions"与"引擎默认"，供声明式入口裁决
    #   （显式集合与范围声明同时给 = 冲突报错；两者都未给 = 默认池）。
    allowed_functions: Set[str] = field(default_factory=set)

    # ── 动作空间 ──
    allowed_actions: Set[str] = field(default_factory=lambda: set(DEFAULT_ACTIONS))

    # ── 参数可选值（全局回退）──
    param_windows: List[int] = field(default_factory=lambda: list(DEFAULT_PARAM_WINDOWS))
    param_thresholds: List[float] = field(default_factory=lambda: list(DEFAULT_PARAM_THRESHOLDS))

    # ── 变量作用域过滤 ──
    var_allowlist: Optional[Set[str]] = None
    auto_filter_funcs: bool = True

    # ── [新增] 2026-09-14 契约7 §8.3：范围声明（与 GP TreeGenConfig 同源）──
    #   "同一份声明，两个引擎各取所需"：MCTS 只消费**集合档**——展平为
    #   allowed_functions；权重被忽略（方向由 UCB 决定，不由配置权重决定）。
    #   统一组语法（首推，2026-09-14 最优方案：组 = 预算单位，成员自动展平）：
    #     weights={'trend': 30, 'my_pack': (['rsi', 'cci'], 15), 'natr': 5}
    #   分字段写法（等价）：
    #     category_weights={'trend': 20} / {'trend'}（集合档）
    #     func_weights={'volatility': {'natr': 3, 'atr': 1}} / {'natr', 'atr'}
    weights: Optional[object] = None
    category_weights: Optional[object] = None
    func_weights: Optional[object] = None

    def __post_init__(self):
        """[重构] 2026-09-14 契约7：范围声明 → 集合；变量闭集自动收窄。

        入口优先级（显式之间冲突不静默）：
          ① 统一组语法 weights（首推）/ 平铺字段（category_weights/func_weights）
             → resolve_scope → 集合（同一份声明的两种写法，互斥）
          ② allowed_functions 显式集合 → 原样使用
          ③ 都未给 → 默认池（8 个场景分类，排除 diagnostic）
        var_allowlist 非空 = 变量闭集：自动剔除 data_vars 越界的原语，
        并把 allowed_variables 收敛为该闭集（唯一实现在公共层）。
        """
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
                self.allowed_variables = set(resolved.variables)
            self._resolved = resolved          # 供报告/一致性核对（只读产物）
            return
        if not self.allowed_functions:
            self.allowed_functions = _get_default_functions()
        if self.var_allowlist and self.auto_filter_funcs:
            # 变量闭集自动收窄（原 `_filter_funcs_by_vars` 职责，公共层唯一实现）
            import logging
            from utils.ast.constraints import narrow_by_variables
            keep, dropped = narrow_by_variables(self.allowed_functions,
                                                self.var_allowlist)
            self.allowed_functions = set(keep)
            self.allowed_variables = {str(v).upper() for v in self.var_allowlist}
            if dropped:
                logging.getLogger(__name__).info(
                    "[MCTS v1] 变量闭集 %s → 自动剔除 %d 个不兼容原语: %s",
                    sorted(self.var_allowlist), len(dropped), sorted(dropped))

    @classmethod
    def from_scope(cls, resolved) -> 'ActionConfig':
        """契约7 §8.7 集合档：从范围解析产物构造（程序化入口）。

        MCTS 不消费概率档（方向由 UCB 决定）；权重信息如需可见，
        请查阅 `resolved.category_weights` 或用 describe_scope 报告。
        """
        funcs = set(resolved.flatten_functions())
        if not funcs:
            raise ValueError("范围为空：无可用函数（契约7 不变量2）")
        cfg = cls(allowed_functions=funcs)
        if getattr(resolved, 'variables', None):
            cfg.allowed_variables = set(resolved.variables)
        cfg._resolved = resolved
        return cfg

    def with_seed(self, seed: int) -> 'ActionConfig':
        """创建使用指定种子的配置副本"""
        import copy
        new_cfg = copy.deepcopy(self)
        new_cfg.rng = random.Random(seed)
        return new_cfg
