# -*- coding: utf-8 -*-
"""
utils/gp/v53/engine.py — GP v53 主引擎（薄编排器 · ast v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/engine.py` 为蓝本重建。

与 v52b 的三处实质差异：
  1. 树/签名的 v4 口径（`canonical_key` / `expr_str` 直接吃 IR 树，不拆 `.body`）。
  2. **验证侧注入槽换代**：`constraint_manager`（绑 Python ast，喂 IR 会静默判非法）
     → `scope_facts`（v4 `ScopeFacts`，IR 原生、明确报错）。
  3. 报告标识改为 `gp/v53`。

架构（与 v52b 同构，刻意保持以便同题对照）：薄编排器 + 全 DI（12 注入槽位）+
构造期协议闸 + 可选组件（岛屿 / Motif / 停滞 / 方向追踪）。引擎只负责循环编排。
"""

from typing import Any, Dict, List, Optional, Tuple
import dataclasses
import random
import time

import numpy as np

# [调整] 2026-10-22 C 方案：SampleSpace / canonical_key 迁 search 适配层。
from utils.ast.v4 import expr_str
from utils.search.sampling import SampleSpace
from utils.search.keys import canonical_key
from utils.search import SearchReport, SeedSpec, ExpressionRecord
from utils.search.diversity import StructuralDiversity

from .config import Individual, TreeGenConfig, EvolutionConfig
from .selection import SelectionStrategy, selection_for_config
from .evaluator import QuickFilter, RegexQuickFilter, Evaluator, Fitness
from .operators import (CrossoverOperator, MutationOperator,
                        DefaultCrossoverOperator, MutationPipeline)
from .population import PopulationManager, PopulationStrategy
from .tracking import (BestTracker, DirectionTracker,
                       BestTrackerProtocol, DirectionTrackerProtocol)
from .motif import MotifLibrary, MotifStrategy
from .island import IslandManager, IslandStrategy
from .stagnation import StagnationDetector, StagnationStrategy


class GPEngineV53:
    """GP v53 主引擎 —— 薄编排器（ast v4 原生）。

    所有算法组件通过 DI 注入，可选功能通过传参启用；引擎只负责循环编排。

    使用示例:
        from factor.v61 import make_evaluator, IndustryFitness
        evaluator = make_evaluator(data_dict)          # evaluator(tree: v4 IR Node) → 面板
        fitness = IndustryFitness(future_ret, returns, top_n=3)
        engine = GPEngineV53(
            evo_config=EvolutionConfig(population_size=500, generations=30),
            tree_config=TreeGenConfig(weights={'trend': 30, 'ts_rank': 5}),
            evaluator=evaluator, fitness=fitness,
        )
        results = engine.run()
        print(engine.best_tracker.top(5))
    """

    def __init__(self,
                 # ── 1. 评估管道（契约3，必须）──
                 evaluator: Evaluator = None,
                 fitness: Fitness = None,
                 # ── 2. 搜索空间（引擎专属，必须）──
                 tree_config: TreeGenConfig = None,
                 # ── 3. 可替换策略（Protocol，可选，None=默认）──
                 quick_filter: QuickFilter = None,
                 selection: SelectionStrategy = None,
                 crossover: CrossoverOperator = None,
                 mutation: MutationOperator = None,
                 scope_facts=None,
                 # ── 可选组件（Protocol，可选，None=关闭）──
                 direction_tracker: DirectionTracker = None,
                 motif_library: MotifLibrary = None,
                 island_manager: IslandManager = None,
                 stagnation_detector: StagnationDetector = None,
                 # ── 4. 状态管理器（Protocol，可选，None=默认）──
                 best_tracker: BestTracker = None,
                 population_manager: PopulationManager = None,
                 diversity=None,     # 契约5 DiversitySpec（注入 best_tracker 时生效）
                 archive=None,       # 契约6 ExpressionArchive
                 # 评估失败可观测性：None/True = 自动创建（推荐）；False = 关闭
                 failure_counter=True,
                 # ── 5. 运行参数（值类型，可选）──
                 evo_config: EvolutionConfig = None,
                 seeds: List[SeedSpec] = None,   # 契约1 List[SeedSpec]
                 metric: str = '',                # 契约2 评分标签
                 random_seed: int = None):        # 统一随机种子
        """全部 DI，无隐式依赖。data 由调用方闭包进 evaluator（契约3 收敛）。"""
        self.evo_config = evo_config or EvolutionConfig()
        self.tree_config = tree_config or TreeGenConfig()
        self.seeds = list(seeds) if seeds else []
        self.metric = metric
        # random_seed 统一管两条随机流（numpy 选择/交叉/变异 + random.Random 造树），
        # run() 开头一并重种（见 _reset_rng_streams）
        self.random_seed = random_seed
        self.rng = np.random.default_rng(random_seed)

        # ── 评估失败可观测性（失败率是后续一切搜索侧改进的度量口径）──
        if failure_counter is True:
            from utils.search import FailureCounter
            self.failure_counter = FailureCounter()
        elif failure_counter in (None, False):
            self.failure_counter = None
        else:
            self.failure_counter = failure_counter      # 调用方自带实例

        # ── 策略注入 ──
        s_cfg = self.evo_config
        self.evaluator = evaluator
        self.fitness = fitness
        self.quick_filter = quick_filter or RegexQuickFilter()
        self.selection = selection or selection_for_config(s_cfg)
        self.crossover = crossover or DefaultCrossoverOperator(
            max_depth=s_cfg.max_depth)
        # 注入算子时**显式给出 max_depth**，与引擎自建路径语义一致：
        # 注入的组件不受引擎 override（调用方自治），`MutationPipeline()`
        # （max_depth=None）会**关掉**深度硬边界。
        self.mutation = mutation or MutationPipeline(
            subtree_weight=s_cfg.mutate_subtree_weight,
            param_weight=s_cfg.mutate_param_weight,
            logic_weight=s_cfg.mutate_logic_weight,
            insert_cond_weight=s_cfg.mutate_insert_cond_weight,
            max_depth=s_cfg.max_depth)

        # ── 可选组件 ──
        self.direction_tracker = direction_tracker or DirectionTracker()
        self.motif_library = motif_library or (
            MotifLibrary(min_fitness=s_cfg.motif_min_fitness,
                         max_depth_ratio=s_cfg.motif_max_depth_ratio,
                         update_every=s_cfg.motif_update_every)
            if s_cfg.motif_enabled else None)
        # 记录随机流归属：run() 重种只重指引擎**自建**组件；调用方注入的组件
        # 携带其自己的随机源，不替它决定。
        self._owns_island = island_manager is None
        self.island_manager = island_manager or (
            IslandManager(num_islands=s_cfg.num_islands,
                          migrate_every=s_cfg.migrate_every,
                          migrate_count=s_cfg.migrate_count,
                          rng=self.rng)
            if s_cfg.num_islands > 1 else IslandManager(num_islands=1))
        self.stagnation_detector = stagnation_detector or StagnationDetector(
            threshold=s_cfg.stagnation_threshold,
            base_mut_prob=s_cfg.mutation_prob,
            base_cross_prob=s_cfg.crossover_prob)
        # [调整] 2026-10-08 波二：验证侧由 v4 `ScopeFacts` 承担（默认取 tree_config
        #   的事实面）。显式传入时以调用方为准。
        self.scope_facts = (scope_facts if scope_facts is not None
                            else getattr(self.tree_config, 'facts', None))

        self.archive = archive

        # ── 状态管理器（可外部注入）──
        self.best_tracker = best_tracker or BestTracker(
            max_pool_size=s_cfg.population_size,
            diversity=diversity)
        self._owns_population = population_manager is None
        self.population = population_manager or PopulationManager(
            tree_config=self.tree_config, rng=self.rng,
            evaluator=self.evaluator, fitness=self.fitness,
            quick_filter=self.quick_filter,
            scope_facts=self.scope_facts,
            parsimony_penalty=s_cfg.parsimony_penalty,
            max_depth=s_cfg.max_depth,
            failure_counter=self.failure_counter)
        if getattr(self.population, 'failure_counter', None) is None:
            self.population.failure_counter = self.failure_counter
        # 外部注入的 population 若未带事实面，继承引擎级（验证侧是共同底线）
        if getattr(self.population, 'scope_facts', None) is None:
            self.population.scope_facts = self.scope_facts

        # ── 运行时状态 ──
        self._gen: int = 0
        self._pop: List[Individual] = []

        # ── 构造期协议契约闸 ──
        self._assert_protocols()

    # ════════════════════════════════════════════════════════════════════════
    # 协议契约闸
    # ════════════════════════════════════════════════════════════════════════

    #: 12 个注入槽位 → 期望协议。None 槽位（可关闭的可选件）跳过校验。
    _PROTOCOL_SLOTS: Tuple[Tuple[str, type], ...] = (
        ('evaluator', Evaluator),
        ('fitness', Fitness),
        ('quick_filter', QuickFilter),
        ('selection', SelectionStrategy),
        ('crossover', CrossoverOperator),
        ('mutation', MutationOperator),
        ('island_manager', IslandStrategy),
        ('motif_library', MotifStrategy),
        ('stagnation_detector', StagnationStrategy),
        ('direction_tracker', DirectionTrackerProtocol),
        ('best_tracker', BestTrackerProtocol),
        ('population', PopulationStrategy),
    )

    def _assert_protocols(self) -> None:
        """注入组件的**构造期**协议校验（把失败提前到构造完成那一刻）。

        实现约束（两条均为实测结论）：只能用 `isinstance`（含非方法成员的
        协议上 `issubclass` 直接抛 TypeError）；`runtime_checkable` 的 isinstance
        **会**检查已声明的数据成员（property 与注解两种形态都查）。

        失败形态：显式 `TypeError`（绝不静默回退到默认实现）。
        """
        for attr, proto in self._PROTOCOL_SLOTS:
            comp = getattr(self, attr, None)
            if comp is None:
                continue                      # 可选槽位关闭 → 不校验
            if isinstance(comp, proto):
                continue
            required = getattr(proto, '__protocol_attrs__', None) or ()
            missing = sorted(n for n in required if not hasattr(comp, n))
            detail = (f"缺少成员 {missing}" if missing
                      else "成员齐全但 isinstance 未通过（检查协议声明形态）")
            raise TypeError(
                f'[契约闸] 注入组件 `{attr}` 不满足协议 {proto.__name__}'
                f'（实参类型 {type(comp).__name__}）：{detail}')

    # ════════════════════════════════════════════════════════════════════════
    # 公开 API
    # ════════════════════════════════════════════════════════════════════════

    def _reset_rng_streams(self) -> None:
        """`run()` 开头按 `random_seed` 重种两条随机流。

        为何放在 run() 而非 __init__：同一引擎实例连续两次 `run(seed=X)` 也必须
        逐位一致（v53 的验收口径），故每次 run 都从同一颗种子出发。

        两条流：
          · numpy Generator（选择/交叉/变异/岛屿）—— 重指引擎**自建**的
            population / island；调用方注入的组件不替它重指。
          · `random.Random`（tree_gen / SampleSpace 全部抽样）—— 仅当
            `tree_config.rng` 由引擎托管时替换；显式 rng 是调用方的控制面，绝不覆盖。
        """
        self.rng = np.random.default_rng(self.random_seed)
        if self._owns_population and getattr(self.population, 'rng', None) is not None:
            self.population.rng = self.rng
        if self._owns_island and getattr(self.island_manager, 'rng', None) is not None:
            self.island_manager.rng = self.rng
        if getattr(self.tree_config, '_rng_managed', False):
            self.tree_config.rng = random.Random(self.random_seed)

    def _apply_focus(self, gen: int, island_idx: int, static_space) -> None:
        """每代每岛：按 `weight_provider` 重建**分布层**（space），边界层不动。

        [新增] 2026-10-08 v9（对应设计原则"灵活性加在分布层，刚性留在边界层"）：
          · 只换 `tree_config.space`（SampleSpace 承载采样分布），**`facts` 不换**
            ⇒ 验证闸（`ScopeFacts.violations`）的候选范围刚性保持；
          · SampleSpace 构造器自带"键 ⊄ 事实面 ⇒ ScopeError"闸（v4/space.py）
            ⇒ provider 产出越界键**不静默裁剪**（红线 2）；
          · plan 为 None（或未配 provider）⇒ 还原静态声明权重；
          · 只影响引擎自建 population 的生成路径（注入 population 时其
            tree_config 由调用方管理，本方法不触碰）。
        """
        provider = self.evo_config.weight_provider
        plan = None
        if provider is not None:
            plan = provider(gen, island_idx,
                            self.direction_tracker.direction_report())
        if plan is None:
            self.tree_config.space = static_space
        else:
            self.tree_config.space = SampleSpace(plan,
                                                 facts=self.tree_config.facts)

    def run(self, verbose: bool = True, callback=None) -> Dict[str, Any]:
        """主进化循环。返回结果字典。

        [新增] 2026-10-08 波二：可选 `callback(gen, best_individual, stats)` —— 每代
        `best_tracker` 更新后回调一次，供**收敛曲线 / 早停 / 外部日志**使用
        （v5 曾有同名能力，v52b 迁移时丢失）。`None` = 零开销、行为不变。
        stats 键：`best_fitness` / `avg_fitness` / `valid_count` / `pop_size`。
        """
        self._reset_rng_streams()
        start_time = time.time()
        s_cfg = self.evo_config

        if verbose:
            print(f'[v53] 初始化种群 (size={s_cfg.population_size})...')

        motif_seeds = self._get_motif_seeds()
        self._pop = self.population.fill_population(
            target_size=s_cfg.population_size,
            seed_ratio=s_cfg.seed_ratio,
            seeds=self.seeds,
            motif_seeds=motif_seeds)
        self.best_tracker.update(self._pop)

        islands = self.island_manager.split(self._pop)

        for gen in range(s_cfg.generations):
            self._gen = gen
            gen_start = time.time()

            # 停滞检测 → 动态算子概率（**每代一次**；放进岛循环会按岛数倍增计数）
            op_probs = self.stagnation_detector.update(
                self.best_tracker.best_fitness)

            static_space = self.tree_config.space
            for i, island_pop in enumerate(islands):
                # [新增] 2026-10-08 v9：自适应聚焦（分布层）——provider 每代每岛
                #   重建 SampleSpace；边界层（facts）不换。详见 `_apply_focus`。
                self._apply_focus(gen, i, static_space)
                islands[i] = self.population.next_generation(
                    population=island_pop, config=s_cfg,
                    selection=self.selection, crossover=self.crossover,
                    mutation=self.mutation,
                    explore_ratio=s_cfg.explore_ratio,
                    elite_ratio=s_cfg.elite_ratio,
                    random_inject_ratio=s_cfg.random_inject_ratio,
                    gen=gen,
                    op_probs=op_probs,
                    target_size=len(island_pop))
                # 用后即还原：下一岛重新按 provider 应用；未配 provider 时
                # `_apply_focus` 本身就会还原为 static_space（零行为变化）。
                self.tree_config.space = static_space

            islands = self.island_manager.migrate(gen, islands)

            flat_pop = [ind for island in islands for ind in island]
            self.direction_tracker.update_generation(gen, flat_pop)
            if self.motif_library:
                self.motif_library.update(flat_pop, gen)
            self.best_tracker.update(flat_pop)
            if self.archive is not None:
                self._register_to_archive(flat_pop)

            gen_et = time.time() - gen_start
            if callback is not None:
                fits = [i.fitness for i in flat_pop
                        if i.fitness is not None and i.fitness > -900]
                callback(gen, self.best_tracker.global_best,
                         {'best_fitness': self.best_tracker.best_fitness,
                          'avg_fitness': (float(np.mean(fits)) if fits else -999.0),
                          'valid_count': len(fits),
                          'pop_size': len(flat_pop)})
            if verbose and gen % 5 == 0:
                print(f'  Gen {gen:3d} | best={self.best_tracker.best_fitness:.4f}'
                      f' | pop={len(flat_pop)}'
                      f' | stagnant={self.stagnation_detector.stagnant_gens}'
                      f' | {gen_et:.1f}s')

        if verbose and self.failure_counter is not None \
                and self.failure_counter.attempts:
            print('  ' + self.failure_counter.summary())

        total_et = time.time() - start_time
        self._elapsed = total_et
        report = self._build_report(total_et)
        if verbose:
            self._print_summary(report)
        return report

    def best(self) -> Optional[Individual]:
        """返回全局最优个体（SearchEngine Protocol）。"""
        return self.best_tracker.global_best

    def top(self, k: int = 5) -> List[Individual]:
        return self.best_tracker.top(k)

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 `SearchReport`（统一输出，供 GP→MCTS/LLM 接力）。"""
        metric = metric or self.metric
        best_pool = [
            SeedSpec(expression=expr_str(ind.tree)
                     or getattr(ind, 'expression_str', ''),
                     score=ind.fitness if ind.fitness is not None else None,
                     metric=metric,
                     source='gp/v53',
                     meta={'depth': ind.depth,
                           'generation': ind.generation,
                           'is_seed': ind.is_seed,
                           'signature': getattr(ind, 'signature', ''),
                           'lineage': {
                               'depth': ind.depth,
                               'generation': ind.generation,
                           }})
            for ind in self.best_tracker.top(self.evo_config.population_size)
        ]
        return SearchReport(
            best_pool=best_pool,
            evaluations=getattr(self.population, 'evaluation_count',
                                self._gen + 1),
            elapsed_sec=getattr(self, '_elapsed', 0.0),
            config=dict(dataclasses.asdict(self.evo_config),
                        **({'failure_stats': self.failure_counter.as_dict()}
                           if self.failure_counter is not None else {})),
            engine='gp/v53',
            metric=metric,
        )

    def summary(self) -> str:
        """生成引擎配置摘要。"""
        s = self.evo_config
        base = (
            f"GPEngineV53(pop={s.population_size}, gen={s.generations}, "
            f"depth={s.max_depth}, select={self.selection.name}, "
            f"crossover={self.crossover.name}, mutation={self.mutation.name}, "
            f"eval={getattr(self.evaluator, 'name', 'injected')}, "
            f"fitness={getattr(self.fitness, 'name', 'injected')}, "
            f"quick_filter={self.quick_filter.name}, "
            f"islands={s.num_islands}, motif={'on' if self.motif_library else 'off'}, "
            f"stagnation={s.stagnation_threshold}gen)")
        return base + ' | ' + (self.failure_counter.summary() if self.failure_counter
                               else '[失败计数] 未启用')

    # ════════════════════════════════════════════════════════════════════════
    # 内部方法
    # ════════════════════════════════════════════════════════════════════════

    def _register_to_archive(self, population: List[Individual]):
        """把有效个体注册到 `ExpressionArchive`（契约6），建立实时 DAG 谱系。"""
        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            sig = getattr(ind, 'signature', '') or canonical_key(ind.tree)
            record = ExpressionRecord(
                signature=sig,
                expression=expr_str(ind.tree),
                parent_sigs=getattr(ind, '_seed_parent_sigs', ()) or (),
                edge='gp_evolve',
                depth=ind.depth,
                node_count=ind.node_count,
                fitness=ind.fitness,
                metric=self.metric,
                source='gp/v53',
                meta={'generation': ind.generation, 'is_seed': ind.is_seed,
                      'scope_outside': list(getattr(ind, '_scope_outside', ()) or ())},
            )
            self.archive.register(record)

    def _get_motif_seeds(self) -> List[str]:
        if self.motif_library is None:
            return []
        return self.motif_library.get_seeds(
            count=self.evo_config.motif_inject_count,
            max_depth=self.evo_config.max_depth)

    def _build_report(self, elapsed: float) -> Dict[str, Any]:
        best = self.best_tracker.global_best
        report = {
            'best_fitness': best.fitness if best else -999.0,
            'best_expression': expr_str(best.tree) if best else 'N/A',
            'best_pool_size': len(self.best_tracker.best_pool),
            'generations_run': self._gen + 1,
            'elapsed_seconds': elapsed,
            'direction_report': self.direction_tracker.direction_report(),
            'stagnant_gens': self.stagnation_detector.stagnant_gens,
            'engine_version': 'v53',
        }
        if self.failure_counter is not None:
            report['failure_stats'] = self.failure_counter.as_dict()
        return report

    def _print_summary(self, report: Dict[str, Any]):
        print(f"\n{'='*60}")
        print("  GP v53 进化完成（ast v4 原生）")
        print(f"  Best Fitness: {report['best_fitness']:.4f}")
        print(f"  Best Expression: {report['best_expression'][:80]}")
        print(f"  Generations: {report['generations_run']}")
        print(f"  Elapsed: {report['elapsed_seconds']:.0f}s")
        print(f"  Pool Size: {report['best_pool_size']}")
        print(f"{'='*60}")
