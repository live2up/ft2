"""
utils/gp/v51/population.py — 种群管理器 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine._fill_one_population / _next_generation 等提取。
[新增] 2026-08-25 提取 PopulationStrategy Protocol，使种群管理可替换。
"""

from typing import List, Optional, Callable, Any, Protocol, runtime_checkable
import copy
import numpy as np

from .config import Individual, TreeGenConfig
from .evaluator import evaluate_individual


# ============================================================
# [新增] 2026-08-25 PopulationStrategy Protocol — 种群管理插件协议
# 替换场景：稳态→代际→精英→多目标排序
# ============================================================

@runtime_checkable
class PopulationStrategy(Protocol):
    """种群管理协议：初始化 + 代际更替。

    引擎通过 fill_population() 初始化，通过 next_generation() 进化。
    """

    def fill_population(self, target_size: int, seed_ratio: float = 0.1,
                        seeds: List = None,
                        motif_seeds: List[str] = None) -> List[Individual]:
        """初始化种群。"""
        ...

    def next_generation(self, population: List[Individual],
                        config, selection, crossover, mutation,
                        explore_ratio: float = 0.15,
                        elite_ratio: float = 0.1,
                        random_inject_ratio: float = 0.03,
                        gen: int = 0) -> List[Individual]:
        """生成下一代。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class PopulationManager:
    """种群初始化 + 代际管理

    从引擎中抽出，接收 component 注入，不持有引擎引用。
    """

    def __init__(self, tree_config: TreeGenConfig, rng: np.random.Generator,
                 evaluator: Any, fitness: Any, quick_filter: Any,
                 constraint_manager=None, parsimony_penalty: float = 0.001,
                 max_depth: int = 6):
        self.tree_config = tree_config
        self.rng = rng
        self.evaluator = evaluator
        self.fitness = fitness
        self.quick_filter = quick_filter
        self.constraint_manager = constraint_manager
        self.parsimony_penalty = parsimony_penalty
        self.max_depth = max_depth
        # [新增] 2026-08-17 评估计数，供 SearchReport.evaluations 读取
        self.evaluation_count = 0

    def fill_population(self, target_size: int, seed_ratio: float = 0.1,
                        seeds: List = None,
                        motif_seeds: List[str] = None) -> List[Individual]:
        """初始化种群（对标 v5 _fill_one_population）。

        [适配] 2026-08-13 契约1：seeds 参数改为 List[SeedSpec]（不再用 str）。
        种子比例 seed_ratio 来自 config，其余随机生成 + 快速过滤。
        [收敛] 2026-08-17 去掉 data 透传：evaluator 已闭包 data，评估只需 tree。
        """
        from .tree_gen import _random_tree_explore
        from utils.search import SeedSpec

        population = []
        seed_count = max(1, int(target_size * seed_ratio))

        # 第一步：种子个体（契约1 SeedSpec + motif str，共用 seed_count 配额）
        #   SeedSpec → Individual，source 溯源保留在 individual 元数据
        seed_specs = list(seeds) if seeds else []
        motif_exprs = list(motif_seeds) if motif_seeds else []
        for spec in seed_specs[:seed_count]:
            ind = Individual.from_expr(str(spec.expression))
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = getattr(spec, 'source', '')  # [契约1] 保留溯源
            # [新增] 2026-08-25 P0-C: 保留种子父签名（lineage 透传，relay 已规范化 parent_sigs）
            ind._seed_parent_sigs = tuple((spec.meta or {}).get('lineage', {}).get('parent_sigs', []))
            population.append(ind)
        # motif 种子补足配额（str，来源 motif 库，source 标 'motif'）
        for expr in motif_exprs[:max(0, seed_count - len(seed_specs))]:
            ind = Individual.from_expr(expr)
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = 'motif'
            population.append(ind)

        # 第二步：随机填充剩余
        while len(population) < target_size:
            tree = _random_tree_explore(self.tree_config, self.max_depth)
            ind = Individual(tree=tree)
            if not self._constraint_check(ind):
                continue
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            population.append(ind)

        return population[:target_size]

    def next_generation(self, population: List[Individual],
                        config, selection, crossover, mutation,
                        explore_ratio: float = 0.15,
                        elite_ratio: float = 0.1,
                        random_inject_ratio: float = 0.03,
                        gen: int = 0) -> List[Individual]:
        """生成下一代（对标 v5 _next_generation）。

        Pipeline: elite → crossover → mutation → random inject → evaluate。
        [收敛] 2026-08-17 去掉 data 透传：evaluator 已闭包 data。
        """
        from .tree_gen import _random_tree_explore

        pop_size = config.population_size
        sorted_pop = sorted(population, key=lambda x: x.fitness or -999.0, reverse=True)
        elite_count = max(1, int(pop_size * elite_ratio))

        new_pop = [copy.deepcopy(ind) for ind in sorted_pop[:elite_count]]
        rng = self.rng

        # 交叉 + 变异
        while len(new_pop) < pop_size:
            if rng.random() < config.crossover_prob and len(new_pop) + 1 < pop_size:
                # 选择两个亲本
                _, p1 = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                _, p2 = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)

                c1, c2 = crossover.crossover(p1, p2, self.tree_config, rng, gen)
                for child in (c1, c2):
                    # [修复] 2026-08-25 quick_filter=None 时跳过过滤（与 fill_population 一致）
                    if child and self._constraint_check(child) and (self.quick_filter is None or self.quick_filter.accept(child)):
                        child.fitness = self._evaluate(child)
                        new_pop.append(child)
                        if len(new_pop) >= pop_size:
                            break
                    elif child:
                        child.fitness = -999.0
                        new_pop.append(child)
            else:
                # 变异
                _, parent = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                child = mutation.mutate(parent, self.tree_config, rng, gen)
                # [修复] 2026-08-25 quick_filter=None 时跳过过滤
                if self._constraint_check(child) and (self.quick_filter is None or self.quick_filter.accept(child)):
                    child.fitness = self._evaluate(child)
                else:
                    child.fitness = -999.0
                new_pop.append(child)

        # 随机注入
        inject_count = max(1, int(pop_size * random_inject_ratio))
        explore_count = max(1, int(inject_count * explore_ratio))

        for i in range(inject_count):
            tree = _random_tree_explore(self.tree_config, self.max_depth)
            ind = Individual(tree=tree)
            # [修复] 2026-08-25 quick_filter=None 时跳过过滤
            if self._constraint_check(ind) and (self.quick_filter is None or self.quick_filter.accept(ind)):
                ind.fitness = self._evaluate(ind)
                # 替换最差的非精英
                worst_idx = np.argmin([x.fitness or -999.0 for x in new_pop[elite_count:]])
                new_pop[elite_count + int(worst_idx)] = ind

        # 年龄更新
        for ind in new_pop:
            if hasattr(ind, 'age'):
                ind.age += 1

        return new_pop[:pop_size]

    @staticmethod
    def _fitness_array(population):
        return np.array([ind.fitness or -999.0 for ind in population])

    def _constraint_check(self, individual) -> bool:
        if self.constraint_manager is None:
            return True
        return self.constraint_manager.check(individual.expression_str)

    def _evaluate(self, individual):
        # [重构] 2026-08-17 单段式 evaluator.evaluate(data, ind, engine) 改为
        # 两段式 evaluate_individual：evaluator(tree)→面板 + fitness.compute(面板)→分数
        # [收敛] 2026-08-17 去掉 data 透传：evaluator 已闭包 data。
        self.evaluation_count += 1
        return evaluate_individual(self.evaluator, self.fitness, individual,
                                   self.parsimony_penalty)
