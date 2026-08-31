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

# ============================================================
# TreeGenConfig — 树生成概率配置（从 v5/config.py 内嵌）
# ============================================================

@dataclass
class TreeGenConfig:
    """树生成概率配置

    控制 GP 随机生树时变量/函数的选择偏置，引导搜索往特定方向聚焦。
    默认 None = 等概率 (完全兼容现有行为)。
    """
    mode: Optional[str] = None
    group_weights: Optional[Dict[str, float]] = None
    ts_weights: Optional[Dict[str, float]] = None
    math_weights: Optional[Dict[str, float]] = None
    var_weights: Optional[Dict[str, float]] = None
    var_allowlist: Optional[set] = None
    func_allowlist: Optional[set] = None
    # [已知缺口] 2026-08-31 v51 尚未消费（v5→v51 迁移时 EMA 方向权重闭环
    # 未实现，DirectionTracker 只做日志/报告）：设 adaptive=True 目前静默
    # 无效果。字段保留以兼容 v5 调用方；实现路径=DirectionTracker 补 EMA
    # 回写 TreeGenConfig 权重，或确认不需要后删除该三字段。
    adaptive: bool = False
    adaptive_lr: float = 0.3
    adaptive_every: int = 3
    rng: random.Random = field(default_factory=random.Random)


DEFAULT_TREE_GEN_CONFIG = TreeGenConfig(
    group_weights={'ts_function': 30, 'math_function': 15,
                   'comparison': 15, 'logic': 13, 'binary_op': 13,
                   'unary_op': 9, 'ternary': 5},
    ts_weights={},
    math_weights={},
)

_FILL_GROUP_KEYS = list(DEFAULT_TREE_GEN_CONFIG.group_weights.keys())


def _filter_funcs_by_var_scope(ts_weights: dict, math_weights: dict,
                                var_allowlist: set) -> tuple:
    """自动排除 data_vars 超限的函数（从 v5/config.py 内嵌）。"""
    if not var_allowlist:
        return ts_weights, math_weights

    from utils.ast.v2.registry import FUNC_REGISTRY

    def _in_scope(func_name: str) -> bool:
        spec = FUNC_REGISTRY.get(func_name)
        if spec and spec.data_vars:
            return all(v in var_allowlist for v in spec.data_vars)
        return True

    filtered_ts = {}
    excluded_ts = []
    for f, w in (ts_weights or {}).items():
        if w > 0 and not _in_scope(f):
            excluded_ts.append(f)
        else:
            filtered_ts[f] = w

    filtered_math = {}
    excluded_math = []
    for f, w in (math_weights or {}).items():
        if w > 0 and not _in_scope(f):
            excluded_math.append(f)
        else:
            filtered_math[f] = w

    if excluded_ts or excluded_math:
        logger.info(
            f"[GP] var_allowlist={var_allowlist} → "
            f"自动排除函数: {sorted(excluded_ts + excluded_math)}"
        )

    return filtered_ts, filtered_math


def _get_funcs_by_group(group_name: str) -> list:
    """从 FUNC_CATEGORIES 获取指定 group_weights 大类下的函数名列表。"""
    from utils.ast.v2.registry import FUNC_CATEGORIES
    return sorted(set(FUNC_CATEGORIES.get(group_name, [])))


def get_full_default_weights() -> dict:
    """获取包含自定义注册函数的完整默认权重配置（从 v5/config.py 内嵌）。"""
    ts_w = dict(DEFAULT_TREE_GEN_CONFIG.ts_weights)
    math_w = dict(DEFAULT_TREE_GEN_CONFIG.math_weights)
    var_w = dict(DEFAULT_TREE_GEN_CONFIG.var_weights) if DEFAULT_TREE_GEN_CONFIG.var_weights else {}

    for name in _get_funcs_by_group('ts_function'):
        ts_w.setdefault(name, 1.0)
    for name in _get_funcs_by_group('cs_function'):
        ts_w.setdefault(name, 1.0)
    for name in _get_funcs_by_group('ta_function'):
        ts_w.setdefault(name, 1.0)
    for name in _get_funcs_by_group('feature_function'):
        ts_w.setdefault(name, 1.0)
    for name in _get_funcs_by_group('signal_function'):
        ts_w.setdefault(name, 1.0)
    for name in _get_funcs_by_group('math_function'):
        math_w.setdefault(name, 1.0)
    for name in GP_VARIABLES:
        var_w.setdefault(name, 1.0)

    return {
        'group_weights': DEFAULT_TREE_GEN_CONFIG.group_weights,
        'ts_weights': ts_w,
        'math_weights': math_w,
        'var_weights': var_w,
    }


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
