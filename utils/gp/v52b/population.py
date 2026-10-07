"""
utils/gp/v52b/population.py — 种群管理器 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine._fill_one_population / _next_generation 等提取。
[新增] 2026-08-25 提取 PopulationStrategy Protocol，使种群管理可替换。
[新增] 2026-10-02 P2-35/E′：持有可选 FailureCounter，把评估失败变成可测量量。
"""

from typing import List, Optional, Callable, Any, Dict, Protocol, runtime_checkable
import ast as _ast
import copy
import logging
import numpy as np

from utils.search import FailureCounter

from .config import Individual, TreeGenConfig
from .evaluator import evaluate_individual

logger = logging.getLogger(__name__)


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
                        gen: int = 0,
                        op_probs: Optional[Dict[str, float]] = None,
                        target_size: Optional[int] = None) -> List[Individual]:
        """生成下一代。

        [新增] 2026-10-07 Phase A / S1-6（提案 D）：`op_probs` / `target_size`
          显式通道 —— 逐代动态概率与逐岛目标规模不再借 `EvolutionConfig` 夹带。
        """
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
                 max_depth: int = 6,
                 failure_counter: Optional['FailureCounter'] = None):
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
        # [新增] 2026-10-02 P2-35/E′ 评估失败计数器（可选；None = 零开销零行为变更）
        self.failure_counter = failure_counter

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
            self._record_scope_outside(ind)                 # [契约7 §8.8] 豁免但可见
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
            self._record_scope_outside(ind)                 # [契约7 §8.8] 豁免但可见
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
                        gen: int = 0,
                        op_probs: Optional[Dict[str, float]] = None,
                        target_size: Optional[int] = None) -> List[Individual]:
        """生成下一代（对标 v5 _next_generation）。

        Pipeline: elite → crossover → mutation → random inject → evaluate。
        [收敛] 2026-08-17 去掉 data 透传：evaluator 已闭包 data。

        [调整] 2026-10-07 Phase A / S1-6（提案 D）——「逐代动态状态」不再借
          `EvolutionConfig` 夹带：
            · 动态概率: 引擎原用 `dataclasses.replace(s_cfg, crossover_prob=…,
              mutation_prob=…)` 把 StagnationDetector 的每代输出塞进**只读静态
              配置对象**再传进来；现改由 `op_probs` 显式通道传，`config` 回归
              "只读静态配置"这一单一生命周期。
            · 逐岛规模: 引擎原同样借 replace 覆盖 `population_size=len(island)`；
              现由 `target_size` 显式传。
          为什么用"新增尾参 + None 回落"而不是直接改读 len(population)：
            任何既有调用方（不传新参）必须逐位保持原行为 —— None 时分别回落
            `config.population_size` / `config.crossover_prob` / `config.mutation_prob`，
            即**与改前完全等价**；只有引擎这一处显式传值。
        """
        from .tree_gen import _random_tree_explore

        pop_size = target_size if target_size else config.population_size
        # [新增] S1-6：动态算子概率的显式来源（None = 用 config 静态值）
        _cp = config.crossover_prob if op_probs is None else op_probs.get(
            'crossover_prob', config.crossover_prob)
        _mp = config.mutation_prob if op_probs is None else op_probs.get(
            'mutation_prob', config.mutation_prob)
        sorted_pop = sorted(population, key=lambda x: x.fitness or -999.0, reverse=True)
        elite_count = max(1, int(pop_size * elite_ratio))

        # [修复] 2026-08-31 C1：精英方向配额回迁 v5 语义（v5 L816-850）。
        # v5 原逻辑：num_islands>1 或 lexicase 时按 signature 分组，每方向
        # 最多 elite_max_per_sig 个代表进精英席（防冠军及其常数微调变体
        # 全数占据精英、压制多样性）；None = 不限制；单模式保持纯 fitness
        # 排序。v51 迁移时该机制被误搬成 LexicaseSelection 内的死锁过滤器
        # （已删），此处补回正确位置。
        if getattr(config, 'elite_max_per_sig', None) is not None and \
                (getattr(config, 'num_islands', 1) > 1 or getattr(config, 'lexicase', False)):
            sig_top: dict = {}
            no_sig: list = []
            for ind in sorted_pop:
                sig = ind.signature
                if not sig and ind.expression_str:
                    # [对齐 v5] signature 空但表达式存在时现场算
                    try:
                        from utils.ast.v3 import canonical_key
                        sig = canonical_key(ind.tree.body)
                    except Exception:
                        sig = ''
                if sig:
                    lst = sig_top.setdefault(sig, [])
                    if len(lst) < config.elite_max_per_sig:
                        lst.append(ind)
                else:
                    no_sig.append(ind)
            elite_candidates = []
            for lst in sig_top.values():
                elite_candidates.extend(lst)
            elite_candidates.sort(key=lambda x: x.fitness, reverse=True)
            elite_candidates.extend(no_sig)
            elites = elite_candidates[:min(elite_count, len(elite_candidates))]
        else:
            elites = sorted_pop[:min(elite_count, len(sorted_pop))]

        # [修复] 2026-08-31 精英年龄显式 +1（v5 L840 age=elite.age+1 语义）：
        # 原全局 age+=1 循环已删（见文件尾注释），deepcopy 会保留旧 age，
        # 这里必须显式递增，否则精英年龄冻结为 1。
        new_pop = []
        for ind in elites:
            elite_copy = copy.deepcopy(ind)
            if hasattr(elite_copy, 'age'):
                elite_copy.age += 1
            new_pop.append(elite_copy)
        rng = self.rng

        # 交叉 + 变异 + 克隆（v5 三分支）
        while len(new_pop) < pop_size:
            r = rng.random()
            # [修复] 2026-08-31 恢复 v5 三分支（v5 engine L855-862 语义）：
            # 原 v51 只有交叉 else 变异两分支，实际变异率 = 1-crossover_prob
            # （默认 0.5），config.mutation_prob 被静默忽略，停滞检测的变异
            # 增强半边失效。v5 语义：r<cp 交叉、r<cp+mp 变异、否则克隆亲本。
            # v51 即产即评，克隆分支必须显式评估（v5 是延迟统一评估）。
            if r < _cp and len(new_pop) + 1 < pop_size:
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
            elif r < _cp + _mp:
                # 变异
                _, parent = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                child = mutation.mutate(parent, self.tree_config, rng, gen)
                # [修复] 2026-08-25 quick_filter=None 时跳过过滤
                if self._constraint_check(child) and (self.quick_filter is None or self.quick_filter.accept(child)):
                    child.fitness = self._evaluate(child)
                else:
                    child.fitness = -999.0
                new_pop.append(child)
            else:
                # 克隆（保留亲本基因，v5 第三分支）
                _, parent = selection.select(sorted_pop, self._fitness_array(sorted_pop), rng)
                child = Individual(tree=copy.deepcopy(parent.tree),
                                   generation=parent.generation + 1)
                # [修复] 2026-08-31 v51 即产即评：克隆树与父代同构（父代入种群
                # 时已过约束/快速过滤），无需重复过滤，但必须显式评估补 fitness
                # （v5 是延迟评估，此处不能照抄只构造不评估）。
                child.fitness = self._evaluate(child)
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

        # [修复] 2026-08-31 删除原全局 `for ind in new_pop: ind.age += 1`
        # 循环（off-by-one 根因）：该循环叠加 Individual 默认 age=1，导致
        # 新子代实际年龄从 2 起步。现改回 v5 显式设龄语义：
        #   - 精英：deepcopy 后显式 age+1（见 elite_copy 处理）
        #   - 交叉/变异/克隆子代：默认 age=1（v5 L856 `child.age = 1`）
        #   - 随机注入：默认 age=1
        # 失败克隆（operators.py）按精英语义 age=parent.age+1（同树孪生体）。
        return new_pop[:pop_size]

    @staticmethod
    def _fitness_array(population):
        return np.array([ind.fitness or -999.0 for ind in population])

    def _record_scope_outside(self, ind) -> None:
        """记录种子/motif 的范围越界（契约7 §8.8：豁免必须可见）。

        种子/motif 因接力（relay）场景需要**豁免**验证侧硬拒绝，但越界必须可追溯，
        否则"实验结论只能归因于声明范围"这一可解释性前提失守。
        """
        rs = getattr(self.tree_config, 'resolved_scope', None)
        if rs is None or getattr(ind, 'tree', None) is None:
            return
        allowed = set(rs.flatten_functions())
        used = {n.func.id for n in _ast.walk(ind.tree)
                if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Name)}
        outside = tuple(sorted(used - allowed))
        if outside:
            ind._scope_outside = outside
            logger.info(f"[GP] 种子越界（已豁免，仅记录）: {list(outside)}")

    def _constraint_check(self, individual) -> bool:
        # [修复] 2026-09-14 原实现传 individual.expression_str（**字符串**），而
        #   ConstraintManager.check 期望 **AST 树**：SyntaxConstraint 内部
        #   ast.walk(str) 抛 TypeError 被其 try/except 吞掉 ⇒ 启用约束时全体个体
        #   被判非法（fitness=-999）。此前 constraint_manager 默认 None 掩盖了该缺陷；
        #   契约7 接入验证侧（双道闸）后必须修正，否则注入约束即杀死种群。
        if self.constraint_manager is None:
            return True
        return self.constraint_manager.check(individual.tree)

    def _evaluate(self, individual):
        # [重构] 2026-08-17 单段式 evaluator.evaluate(data, ind, engine) 改为
        # 两段式 evaluate_individual：evaluator(tree)→面板 + fitness.compute(面板)→分数
        # [收敛] 2026-08-17 去掉 data 透传：evaluator 已闭包 data。
        # [新增] 2026-10-02 P2-35/E′：把失败计数器透传给 evaluate_individual，
        #   使「评估失败」可度量。计数器为 None 时行为与改前逐位一致。
        self.evaluation_count += 1
        return evaluate_individual(self.evaluator, self.fitness, individual,
                                   self.parsimony_penalty,
                                   failure_counter=self.failure_counter)
