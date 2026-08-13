"""
utils/gp/v51/selection.py — 亲本选择策略
=============================================================================
[新增] 2026-08-10 对齐 MCTS v2 的 SelectionStrategy 协议模式。
"""

from typing import Protocol, List, Optional, Tuple
import numpy as np

from utils.gp.v5.config import Individual


class SelectionStrategy(Protocol):
    """亲本选择策略协议（对标 MCTS v2 SelectionStrategy）。"""

    def select(self, population: List[Individual],
               fitnesses: np.ndarray, rng: np.random.Generator) -> Tuple[int, Individual]:
        """返回 (index, Individual)。index 用于交叉时替换 population[idx]"""
        ...

    @property
    def name(self) -> str:
        ...


class TournamentSelection:
    """锦标赛选择（v5 _tournament_select 独立化）

    支持可选的年龄惩罚（age_enabled）。
    """

    name: str = 'tournament'

    def __init__(self, tournament_size: int = 7,
                 age_enabled: bool = False, age_penalty_lr: float = 0.05):
        self.tournament_size = tournament_size
        self.age_enabled = age_enabled
        self.age_penalty_lr = age_penalty_lr

    def select(self, population: List[Individual],
               fitnesses: np.ndarray, rng: np.random.Generator) -> Tuple[int, Individual]:
        k = min(self.tournament_size, len(population))
        candidates = rng.choice(len(population), k, replace=False)
        best_idx = candidates[0]
        best_score = -np.inf

        for idx in candidates:
            ind = population[idx]
            score = ind.fitness if ind.fitness is not None else -999.0
            if self.age_enabled and hasattr(ind, 'age'):
                score -= ind.age * self.age_penalty_lr
            if score > best_score:
                best_score = score
                best_idx = idx

        return best_idx, population[best_idx]


class LexicaseSelection:
    """ε-Lexicase 选择（v5 _lexicase_select 独立化）"""

    name: str = 'lexicase'

    def __init__(self, epsilon: float = 0.05, max_per_sig: Optional[int] = 1):
        self.epsilon = epsilon
        self.max_per_sig = max_per_sig

    def select(self, population: List[Individual],
               fitnesses: np.ndarray, rng: np.random.Generator) -> Tuple[int, Individual]:
        N = len(population)
        alive = list(range(N))

        # 随机案例顺序（按 column 维度洗牌）
        n_cases = fitnesses.shape[1] if fitnesses.ndim > 1 else 1
        cases = list(range(n_cases))
        rng.shuffle(cases)

        sig_seen: dict = {} if self.max_per_sig else {}

        for case in cases:
            if len(alive) <= 1:
                break

            col_values = fitnesses[alive, case] if fitnesses.ndim > 1 else fitnesses[alive]
            best_val = np.max(col_values)
            threshold = best_val - self.epsilon

            new_alive = [a for a in alive if fitnesses[a, case] >= threshold]

            # 签名去重
            if sig_seen and new_alive:
                new_alive = self._filter_by_sig(new_alive, population, sig_seen)

            if new_alive:
                alive = new_alive

        winner_idx = int(rng.choice(alive)) if alive else int(rng.integers(0, N))
        return winner_idx, population[winner_idx]

    def _filter_by_sig(self, indices, population, seen):
        result = []
        for idx in indices:
            keystr = str(getattr(population[idx], '_sig', idx))
            if keystr not in seen:
                seen[keystr] = 0
            if seen[keystr] < self.max_per_sig:
                seen[keystr] += 1
                result.append(idx)
        return result if result else indices  # fallback: 不去重


# ── 工厂函数 ──

def selection_for_config(config: 'EvolutionConfig') -> SelectionStrategy:
    """根据配置创建选择策略。"""
    if config.lexicase:
        return LexicaseSelection(epsilon=config.epsilon,
                                  max_per_sig=config.elite_max_per_sig)
    return TournamentSelection(tournament_size=config.tournament_size,
                                age_enabled=config.age_enabled,
                                age_penalty_lr=config.age_penalty_lr)
