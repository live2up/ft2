"""
utils/gp/v51/stagnation.py — 停滞检测 + 算子自适应
=============================================================================
[新增] 2026-08-10 从 v5 engine._adapt_operators 提取。
"""

from typing import Dict, Optional
import numpy as np


class StagnationDetector:
    """停滞检测器

    连续 threshold 代无改善 → 自适应调整变异/交叉概率。
    """

    def __init__(self, threshold: int = 3,
                 mut_boost: float = 0.15,
                 cross_decay: float = 0.10,
                 max_mut_prob: float = 0.7,
                 min_cross_prob: float = 0.2):
        self.threshold = threshold
        self.mut_boost = mut_boost       # 每代停滞增加变异率
        self.cross_decay = cross_decay   # 每代停滞减少交叉率
        self.max_mut_prob = max_mut_prob
        self.min_cross_prob = min_cross_prob

        self._stagnant_gens: int = 0
        self._best_fitness: float = -999.0
        self._current_mut: float = 0.3   # 当前动态变异率
        self._current_cross: float = 0.5 # 当前动态交叉率

    def update(self, gen_best_fitness: float) -> Dict[str, float]:
        """返回 {'mutation_prob': ..., 'crossover_prob': ...} 动态调整后概率。"""
        if gen_best_fitness > self._best_fitness:
            self._best_fitness = gen_best_fitness
            self._stagnant_gens = 0
            # 恢复基线
            self._current_mut = 0.3
            self._current_cross = 0.5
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
        self._current_mut = 0.3
        self._current_cross = 0.5
