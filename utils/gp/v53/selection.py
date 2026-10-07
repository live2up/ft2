"""
utils/gp/v53/selection.py — 亲本选择策略
=============================================================================
[新增] 2026-08-10 对齐 MCTS v2 的 SelectionStrategy 协议模式。
[搬移] 2026-10-08 gpv53 波二：自 `gp/v52b` **原样搬入**（版本号仅作出处标注）。
  为什么零改动：本模块不碰树 —— 既不 import v3 `node_ops`/`SearchSpace`，
  也不 import v4 IR，只读 `Individual.fitness` / `.age`。逐个体的树是 v4
  frozen IR 还是 v3 `ast.Expression`，对本模块无差别。
"""

from typing import Protocol, List, Tuple, runtime_checkable
import numpy as np

from .config import Individual


# [新增] 2026-10-07 Phase A / S1-3：补 @runtime_checkable。
#   为什么补：`isinstance(comp, XxxProtocol)` 对**未标注**的 Protocol 会抛
#   TypeError（"Instance and class checks can only be used with
#   @runtime_checkable protocols"）—— 即 S1-4 的构造期断言段在本文件上
#   根本跑不起来。gp升级方案 §3.3 实测：12 个 Protocol 里只有 6 处标了。
#   边界：runtime_checkable **只校验方法名存在**，不校验属性语义/不校验
#   协议未声明的成员 —— 故 S1-4 另配手写属性断言。
@runtime_checkable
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
            # [修复] 2026-08-31 加 score > -999.0 守卫对齐 v5（v5 L306
            # `if self._age_enabled and raw_fitness > -999.0`）：-999 无效个体
            # 不参与年龄惩罚，否则 -999 会被惩罚为 ≈-951，污染锦标赛排序
            # （无效个体反而可能与低分有效个体竞争）。age_enabled 时生效。
            if self.age_enabled and hasattr(ind, 'age') and score > -999.0:
                # [修复] 2026-08-31 年龄惩罚对齐 v5 乘法语义（AI.md §7:
                # fitness *= 1/(1+lr*age)）。原 v51 迁移时误写为减法
                # `score -= age * lr`，对高分个体的惩罚力度失真。
                score = score / (1.0 + self.age_penalty_lr * ind.age)
            if score > best_score:
                best_score = score
                best_idx = idx

        return best_idx, population[best_idx]


class LexicaseSelection:
    """ε-Lexicase 选择（v5 _lexicase_select 独立化）

    [重构] 2026-08-31 删除 max_per_sig 参数与 _filter_by_sig 死锁块：
    elite_max_per_sig 的 v5 语义是「精英方向配额」（_next_generation 精英段）
    +「每方向代表抽样」（_lexicase_select 内），不是逐 case 过滤。v51 迁移时
    误把第三个新机制塞进本类（sig_seen 初值恒空 dict → 条件 `sig_seen and`
    死锁；key 用 _sig 但 v51 无人设置 → 退化为唯一 idx 不去重）。配额语义
    已回迁 population.next_generation 精英段，本类回归纯 ε-Lexicase。
    """

    name: str = 'lexicase'

    def __init__(self, epsilon: float = 0.05):
        self.epsilon = epsilon

    def select(self, population: List[Individual],
               fitnesses: np.ndarray, rng: np.random.Generator) -> Tuple[int, Individual]:
        N = len(population)
        alive = list(range(N))

        # 随机案例顺序（按 column 维度洗牌）
        n_cases = fitnesses.shape[1] if fitnesses.ndim > 1 else 1
        cases = list(range(n_cases))
        rng.shuffle(cases)

        for case in cases:
            if len(alive) <= 1:
                break

            # [修复] 2026-08-31 1D fitnesses 兼容：PopulationManager._fitness_array
            # 传入的是 1D 标量数组，原代码 `fitnesses[a, case]` 对 1D 数组双索引
            # 直接 IndexError（config.lexicase=True 时引擎必崩）。1D 视为单 case。
            if fitnesses.ndim > 1:
                col_values = fitnesses[alive, case]
            else:
                col_values = fitnesses[alive]
            best_val = np.max(col_values)
            threshold = best_val - self.epsilon

            if fitnesses.ndim > 1:
                new_alive = [a for a in alive if fitnesses[a, case] >= threshold]
            else:
                new_alive = [a for a in alive if fitnesses[a] >= threshold]

            if new_alive:
                alive = new_alive

        winner_idx = int(rng.choice(alive)) if alive else int(rng.integers(0, N))
        return winner_idx, population[winner_idx]


# ── 工厂函数 ──

def selection_for_config(config: 'EvolutionConfig') -> SelectionStrategy:
    """根据配置创建选择策略。

    [修复] 2026-08-31 不再向 LexicaseSelection 传 max_per_sig：该参数已随
    _filter_by_sig 死锁块一并删除，elite_max_per_sig 配额语义由
    population.next_generation 精英段消费。
    """
    if config.lexicase:
        return LexicaseSelection(epsilon=config.epsilon)
    return TournamentSelection(tournament_size=config.tournament_size,
                                age_enabled=config.age_enabled,
                                age_penalty_lr=config.age_penalty_lr)
