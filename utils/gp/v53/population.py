# -*- coding: utf-8 -*-
"""
utils/gp/v53/population.py — 种群管理器 + 协议（ast v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/population.py` 为蓝本重建。

三处关键改造：
  1. **验证侧换代**：v52b 用 `constraints.ConstraintManager.check(tree)`（那族约束器
     **绑 Python `ast`**，喂 IR 会静默判非法 —— `gp/v52b/population.py:308` 就记录过
     同族事故：`ast.walk(str)` 抛 TypeError 被 try/except 吞 ⇒ 全体个体 fitness=-999）。
     v53 改用 **v4 `ScopeFacts.violations(tree)`**：IR 原生、返回明确违约清单，
     撞不了红线 2。注入槽位随之从 `constraint_manager` 变为 `scope_facts`。
  2. **零深拷贝**：精英/克隆/追踪池一律 `dataclasses.replace(ind, ...)`（共享
     frozen IR 树），不再 `copy.deepcopy(ind)`。
  3. **遍历换 v4 `walk`**（`_record_scope_outside`），不再 `ast.walk`。
"""

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable
import dataclasses
import logging

import numpy as np

from utils.search import FailureCounter
# [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名直取原名
# [调整] 2026-10-22 C 方案：const_data_sites 类型闸接线（见 _constraint_check）。
from utils.ast.v4 import Call, walk, const_data_sites

from .config import Individual, TreeGenConfig
from .evaluator import evaluate_individual
from .ops import is_operator_call

logger = logging.getLogger(__name__)


# ============================================================
# PopulationStrategy Protocol —— 种群管理插件协议
# 替换场景：稳态→代际→精英→多目标排序
# ============================================================

@runtime_checkable
class PopulationStrategy(Protocol):
    """种群管理协议：初始化 + 代际更替。

    引擎通过 `fill_population()` 初始化，通过 `next_generation()` 进化。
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
                        gen: int = 0,
                        op_probs: Optional[Dict[str, float]] = None,
                        target_size: Optional[int] = None) -> List[Individual]:
        """生成下一代。

        `op_probs` / `target_size` 是**显式通道**：逐代动态概率与逐岛目标规模
        不借 `EvolutionConfig` 夹带（v52b 2026-10-07 S1-6 的结论，v53 沿用）。
        """
        ...


# ============================================================
# 默认实现
# ============================================================

class PopulationManager:
    """种群初始化 + 代际管理（不持有引擎引用，组件全注入）。"""

    def __init__(self, tree_config: TreeGenConfig, rng: np.random.Generator,
                 evaluator: Any, fitness: Any, quick_filter: Any,
                 scope_facts=None, parsimony_penalty: float = 0.001,
                 max_depth: int = 6,
                 failure_counter: Optional['FailureCounter'] = None):
        self.tree_config = tree_config
        self.rng = rng
        self.evaluator = evaluator
        self.fitness = fitness
        self.quick_filter = quick_filter
        # [调整] 2026-10-08 波二：`constraint_manager` → `scope_facts`（见模块 docstring）
        self.scope_facts = (scope_facts if scope_facts is not None
                            else getattr(tree_config, 'facts', None))
        self.parsimony_penalty = parsimony_penalty
        self.max_depth = max_depth
        # 评估计数，供 SearchReport.evaluations 读取
        self.evaluation_count = 0
        # 评估失败计数器（可选；None = 零开销零行为变更）
        self.failure_counter = failure_counter

    # ── 初始化 ──

    def fill_population(self, target_size: int, seed_ratio: float = 0.1,
                        seeds: List = None,
                        motif_seeds: List[str] = None) -> List[Individual]:
        """初始化种群（对标 v52b `_fill_one_population`）。

        种子（契约1 `SeedSpec` 列表 + motif 表达式串）占 `seed_ratio` 配额，
        其余用**探索通道**（用户范围内等权）随机生成 + 快速过滤 + 评估。
        """
        from .tree_gen import _random_tree_explore

        population: List[Individual] = []
        seed_count = max(1, int(target_size * seed_ratio))

        seed_specs = list(seeds) if seeds else []
        motif_exprs = list(motif_seeds) if motif_seeds else []
        for spec in seed_specs[:seed_count]:
            ind = Individual.from_expr(str(spec.expression))
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = getattr(spec, 'source', '')      # 契约1 溯源保留
            self._record_scope_outside(ind)                     # 豁免但可见
            ind._seed_parent_sigs = tuple(
                (spec.meta or {}).get('lineage', {}).get('parent_sigs', []))
            population.append(ind)
        for expr in motif_exprs[:max(0, seed_count - len(seed_specs))]:
            ind = Individual.from_expr(expr)
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = 'motif'
            self._record_scope_outside(ind)
            population.append(ind)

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

    # ── 代际更替 ──

    def next_generation(self, population: List[Individual],
                        config, selection, crossover, mutation,
                        explore_ratio: float = 0.15,
                        elite_ratio: float = 0.1,
                        random_inject_ratio: float = 0.03,
                        gen: int = 0,
                        op_probs: Optional[Dict[str, float]] = None,
                        target_size: Optional[int] = None) -> List[Individual]:
        """生成下一代：elite → crossover → mutation → random inject → evaluate。

        三分支语义与 v52b/v5 一致：`r < cp` 交叉、`r < cp+mp` 变异、否则克隆亲本
        （v51 曾只有两分支，导致 `mutation_prob` 被静默忽略、停滞检测的变异增强
        半边失效 —— v53 从第一天就用三分支）。
        """
        from .tree_gen import _random_tree_explore

        pop_size = target_size if target_size else config.population_size
        _cp = config.crossover_prob if op_probs is None else op_probs.get(
            'crossover_prob', config.crossover_prob)
        _mp = config.mutation_prob if op_probs is None else op_probs.get(
            'mutation_prob', config.mutation_prob)
        # [修复] 2026-11-16 本文件排序/比较只把 None 映射失败哨兵，0 分不再误判失败。
        sorted_pop = sorted(
            population,
            key=lambda x: (x.fitness if x.fitness is not None else -999.0),
            reverse=True)
        elite_count = max(1, int(pop_size * elite_ratio))

        # ── 精英（含方向配额）──
        if getattr(config, 'elite_max_per_sig', None) is not None and \
                (getattr(config, 'num_islands', 1) > 1
                 or getattr(config, 'lexicase', False)):
            sig_top: dict = {}
            no_sig: list = []
            for ind in sorted_pop:
                sig = ind.signature
                # [删除] 2026-10-08 清 v5 残留死兜底：原为 `if not sig: sig =
                #   getattr(ind, '_sig', '')`。判据——`Individual` 是本包 dataclass
                #   且**无 `_sig` 字段**、全库无人赋值 ⇒ getattr 恒返回 ''
                #   ⇒ 该分支永不改变结果。tracking.py 的同源兜底已先行去掉
                #   （见其模块头 §2），此处是漏掉的**第二处**。纯死码清理，
                #   行为零变化（回归 35 项覆盖）。
                if sig:
                    lst = sig_top.setdefault(sig, [])
                    if len(lst) < config.elite_max_per_sig:
                        lst.append(ind)
                else:
                    no_sig.append(ind)
            elite_candidates: List[Individual] = []
            for lst in sig_top.values():
                elite_candidates.extend(lst)
            elite_candidates.sort(key=lambda x: x.fitness, reverse=True)
            elite_candidates.extend(no_sig)
            elites = elite_candidates[:min(elite_count, len(elite_candidates))]
        else:
            elites = sorted_pop[:min(elite_count, len(sorted_pop))]

        # [调整] 2026-10-08 波二：精英用 `dataclasses.replace` 造**新个体对象**
        #   （age+1），与父代共享同一棵 frozen IR 树 —— 不再 `deepcopy`。
        new_pop: List[Individual] = [
            dataclasses.replace(ind, age=ind.age + 1) for ind in elites]
        rng = self.rng

        while len(new_pop) < pop_size:
            r = rng.random()
            if r < _cp and len(new_pop) + 1 < pop_size:
                _, p1 = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                _, p2 = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                c1, c2 = crossover.crossover(p1, p2, self.tree_config, rng, gen)
                for child in (c1, c2):
                    if not child:
                        continue
                    if self._constraint_check(child) and \
                            (self.quick_filter is None
                             or self.quick_filter.accept(child)):
                        child.fitness = self._evaluate(child)
                    else:
                        child.fitness = -999.0
                    new_pop.append(child)
                    if len(new_pop) >= pop_size:
                        break
            elif r < _cp + _mp:
                _, parent = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                child = mutation.mutate(parent, self.tree_config, rng, gen)
                if self._constraint_check(child) and \
                        (self.quick_filter is None or self.quick_filter.accept(child)):
                    child.fitness = self._evaluate(child)
                else:
                    child.fitness = -999.0
                new_pop.append(child)
            else:
                # 克隆分支：与亲本同树（IR 不可变 ⇒ 共享安全），必须显式评估补分
                _, parent = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                child = Individual(tree=parent.tree,
                                   generation=parent.generation + 1)
                child.fitness = self._evaluate(child)
                new_pop.append(child)

        # ── 随机注入（替换最差非精英）──
        inject_count = max(1, int(pop_size * random_inject_ratio))
        for _ in range(inject_count):
            tree = _random_tree_explore(self.tree_config, self.max_depth)
            ind = Individual(tree=tree)
            if self._constraint_check(ind) and \
                    (self.quick_filter is None or self.quick_filter.accept(ind)):
                ind.fitness = self._evaluate(ind)
                if len(new_pop) > elite_count:
                    tail = new_pop[elite_count:]
                    worst_idx = int(np.argmin([
                        x.fitness if x.fitness is not None else -999.0
                        for x in tail
                    ]))
                    new_pop[elite_count + worst_idx] = ind

        # 年龄语义（与 v52b 同）：精英 age+1；交叉/变异/克隆/注入子代默认 age=1
        return new_pop[:pop_size]

    # ── 内部 ──

    @staticmethod
    def _fitness_array(population):
        return np.array([ind.fitness if ind.fitness is not None else -999.0
                         for ind in population])

    def _record_scope_outside(self, ind) -> None:
        """记录种子/motif 的范围越界（契约7 §8.8：豁免必须可见）。

        种子因接力（relay）场景需要**豁免**验证侧硬拒绝，但越界必须可追溯，
        否则"实验结论只能归因于声明范围"这一可解释性前提失守。
        """
        facts = self.scope_facts
        if facts is None or getattr(ind, 'tree', None) is None:
            return
        # [调整] 2026-10-28 双向契约：原 `set(facts.functions)` 直取内部字典，
        #   改经事实面集合出口 names()（同一份数据，容器不可变 + 有序）。
        allowed = set(facts.names())
        # [调整] 2026-10-08 波二：v4 遍历 + 跳过归约算子（`__op_*` 不是原语，
        #   否则任何含运算符的种子都会被误报越界）。
        used = {n.name for n in walk(ind.tree)
                if isinstance(n, Call) and not is_operator_call(n)}
        outside = tuple(sorted(used - allowed))
        if outside:
            ind._scope_outside = outside
            logger.info("[GP] 种子越界（已豁免，仅记录）: %s", list(outside))

    def _constraint_check(self, individual) -> bool:
        """范围校验 + 类型闸（v4 事实面，IR 原生）。

        [调整] 2026-10-08 波二：换源 —— v52b 的 `ConstraintManager.check(tree)`
        绑 Python `ast`，喂 IR 会**静默判非法**（其 `SyntaxConstraint` 内部
        `ast.walk(str)` 抛 TypeError 被 try/except 吞 ⇒ 全体个体 -999）。
        v4 `ScopeFacts.violations` 直接吃 IR，返回明确违约清单。

        [新增] 2026-10-22 C 方案清债：补 `const_data_sites` 类型闸——已注册
        原语/宏的**数据位**不得为裸 Const（求值必炸的废子，如
        `reg_predict(0.0, CLOSE, 60)`；造树通道 `_random_terminal` 15% 概率
        产常量可能漏入）。mcts/v3 已在 expand 验证链挂同谓词（M3-02/03），
        本闸是 GP 侧同族欠债的接线清偿；挂统一验证点（渠道无关），且与
        范围闸独立（`scope_facts=None` 显式关范围闸时类型闸仍生效，
        与 mcts/v3 口径一致）。
        """
        if self.scope_facts is not None \
                and self.scope_facts.violations(individual.tree):
            return False
        return not const_data_sites(individual.tree)

    def _evaluate(self, individual):
        """两段式评估编排（evaluator(tree)→面板 + fitness.compute(面板)→分数）。"""
        self.evaluation_count += 1
        return evaluate_individual(self.evaluator, self.fitness, individual,
                                   self.parsimony_penalty,
                                   failure_counter=self.failure_counter)
