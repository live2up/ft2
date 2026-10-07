"""
utils/gp/v53/stagnation.py — 停滞检测 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine._adapt_operators 提取。
[新增] 2026-08-25 提取 StagnationStrategy Protocol，使停滞检测可替换。
[搬移] 2026-10-08 gpv53 波二：自 `gp/v52b` **原样搬入**（纯标量逻辑，
  与树表示无关 ⇒ 零改动）。
"""

from typing import Dict, Optional, Protocol, runtime_checkable
import numpy as np


# ============================================================
# [新增] 2026-08-25 StagnationStrategy Protocol — 停滞检测插件协议
# 替换场景：固定阈值→自适应→贝叶斯优化→early stopping
# ============================================================

@runtime_checkable
class StagnationStrategy(Protocol):
    """停滞检测协议：监控搜索进展，动态调整算子概率。

    引擎每代调用 update()，获取动态调整后的交叉/变异概率。
    """

    def update(self, gen_best_fitness: float) -> Dict[str, float]:
        """输入当前代最优 fitness，返回动态调整后的算子概率。

        Returns:
            {'mutation_prob': float, 'crossover_prob': float}
        """
        ...

    @property
    def stagnant_gens(self) -> int:
        """当前连续停滞代数。"""
        ...

    def reset(self) -> None:
        """重置状态。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class StagnationDetector:
    """停滞检测器

    连续 threshold 代无改善 → 自适应调整变异/交叉概率。
    """

    def __init__(self, threshold: int = 3,
                 mut_boost: float = 0.15,
                 cross_decay: float = 0.10,
                 max_mut_prob: float = 0.7,
                 min_cross_prob: float = 0.2,
                 base_mut_prob: float = 0.3,
                 base_cross_prob: float = 0.5):
        self.threshold = threshold
        self.mut_boost = mut_boost       # 每代停滞增加变异率
        self.cross_decay = cross_decay   # 每代停滞减少交叉率
        self.max_mut_prob = max_mut_prob
        self.min_cross_prob = min_cross_prob
        # [修复] 2026-08-31 停滞恢复基线由调用方注入（引擎从 EvolutionConfig 传入）。
        # 原硬编码 0.3/0.5 会在用户设 crossover_prob=0.7 时静默覆盖用户配置。
        self.base_mut_prob = base_mut_prob
        self.base_cross_prob = base_cross_prob

        self._stagnant_gens: int = 0
        self._best_fitness: float = -999.0
        self._current_mut: float = base_mut_prob    # 当前动态变异率
        self._current_cross: float = base_cross_prob  # 当前动态交叉率

    def update(self, gen_best_fitness: float) -> Dict[str, float]:
        """返回 {'mutation_prob': ..., 'crossover_prob': ...} 动态调整后概率。"""
        if gen_best_fitness > self._best_fitness:
            self._best_fitness = gen_best_fitness
            self._stagnant_gens = 0
            # 恢复基线
            self._current_mut = self.base_mut_prob
            self._current_cross = self.base_cross_prob
        else:
            self._stagnant_gens += 1

        if self._stagnant_gens >= self.threshold:
            self._current_mut = min(self.max_mut_prob,
                                    self._current_mut + self.mut_boost)
            self._current_cross = max(self.min_cross_prob,
                                       self._current_cross - self.cross_decay)

        return {
            'mutation_prob': self._current_mut,
            'crossover_prob': self._current_cross,
        }

    @property
    def stagnant_gens(self) -> int:
        return self._stagnant_gens

    def reset(self):
        self._stagnant_gens = 0
        self._best_fitness = -999.0
        self._current_mut = self.base_mut_prob
        self._current_cross = self.base_cross_prob
