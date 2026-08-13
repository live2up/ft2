"""
utils/gp/v51/config.py — 进化配置 + Individual 数据结构
=============================================================================
[新增] 2026-08-10 从 v5 engine.py 的散落参数 + dict config 提取为 dataclass。
设计原则（对齐 MCTS v2）:
  - EvolutionConfig: 进化算法控制参数（"搜索怎么跑"）
  - TreeGenConfig: AST 生成参数（"树怎么长"）—— 复用 v5 不变
  - Individual: 数据结构（从 v5/config.py 搬运，不变）
"""

from dataclasses import dataclass, field
from typing import Optional, List
import ast as ast_module

from utils.gp.v5.config import TreeGenConfig, Individual  # 复用 v5 不变

# ── 重导出 v5 的 Individual 和 TreeGenConfig ──
__all__ = ['EvolutionConfig', 'Individual', 'TreeGenConfig']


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


# [兼容] 2026-08-10 从 v5 的 DEFAULT_GP_CONFIG dict 转换
DEFAULT_EVO_CONFIG = EvolutionConfig()
