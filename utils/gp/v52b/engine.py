"""
utils/gp/v52b/engine.py — GP v52b 主引擎（薄编排器，约 300 行，vs v5 的 1152 行）
=============================================================================
[新增] 2026-08-10 基于 MCTS v2 的模块化模式重构 GP v5：
  - DI 构造：所有组件注入，不 hardcode
  - 策略模式：selection / crossover / mutation / evaluator / quick_filter
  - 可选组件：island / motif / stagnation / constraints（不传 = 关闭）
  - 单次 run() 编排：init → loop(generate,evaluate,track,migrate) → report
"""

from typing import List, Dict, Any, Optional, Tuple
import dataclasses
import random
import time
import numpy as np

from .config import Individual, TreeGenConfig
from utils.ast.v3 import canonical_key, expr_str
from utils.search import SearchReport, SeedSpec, ExpressionRecord
# [新增] 2026-08-25 契约5/6 消费
from utils.search.diversity import StructuralDiversity

from .config import EvolutionConfig


def _build_scope_constraint(tree_config):
    """由范围声明构造验证侧白名单约束（契约7 §8.8 双道闸）。

    无范围声明（tree_config 为空或未解析）→ 返回 None（等价于不启用验证侧）。
    """
    if tree_config is None or getattr(tree_config, 'resolved_scope', None) is None:
        return None
    from utils.ast.constraints import ConstraintLevel, ConstraintManager
    cm = ConstraintManager(ConstraintLevel.SYNTAX)
    cm.add(tree_config.to_syntax_constraint())
    return cm
from .selection import SelectionStrategy, selection_for_config
from .evaluator import QuickFilter, RegexQuickFilter, Evaluator, Fitness
from .operators import CrossoverOperator, MutationOperator, DefaultCrossoverOperator, MutationPipeline
# [新增] 2026-10-07 Phase A / S1-4：断言段需要 12 个槽位的**协议类**本身
#   （原先只 import 了具体实现类，协议无法用于 isinstance 校验）。
from .population import PopulationManager, PopulationStrategy
from .tracking import (BestTracker, DirectionTracker,
                       BestTrackerProtocol, DirectionTrackerProtocol)
from .motif import MotifLibrary, MotifStrategy
from .island import IslandManager, IslandStrategy
from .stagnation import StagnationDetector, StagnationStrategy


class GPEngineV52B:
    """GP v52b 主引擎 — 薄编排器

    所有算法组件通过 DI 注入，可选功能通过传参启用。引擎只负责循环编排。

    使用示例:
        from factor.v6 import make_evaluator, IndustryFitness
        evaluator = make_evaluator(data_dict)          # evaluator(tree) → 面板
        fitness = IndustryFitness(future_ret, returns, top_n=3)
        engine = GPEngineV52B(
            evo_config=EvolutionConfig(population_size=500, generations=30),
            tree_config=TreeGenConfig(...),
            evaluator=evaluator,
            fitness=fitness,
            quick_filter=RegexQuickFilter(),
            selection=TournamentSelection(tournament_size=7),
            crossover=DefaultCrossoverOperator(max_depth=6),
            # [调整] 2026-10-07：注入算子时**显式给出 max_depth**，与
            #   DefaultCrossoverOperator / evo_config.max_depth 保持一致。
            #   陷阱：注入的组件不受引擎 override（调用方自治），故
            #   `MutationPipeline()`（max_depth=None）会**关掉**深度硬边界 ——
            #   原示例正是这种写法，已按引擎自建路径的语义补齐。
            mutation=MutationPipeline(max_depth=6),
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
                 constraint_manager = None,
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
                 # [新增] 2026-10-02 P2-35/E′：评估失败可观测性。
                 #   None = 自动创建（**推荐**：失败率是后续一切搜索侧改进的
                 #   度量口径，不装就没法判断改进是否有效）。
                 #   传 False 可**关闭**（零计数开销，回到改前行为）。
                 failure_counter=True,
                 # ── 5. 运行参数（值类型，可选）──
                 evo_config: EvolutionConfig = None,
                 seeds: List[SeedSpec] = None,   # 契约1 List[SeedSpec]
                 metric: str = '',                # 契约2 评分标签
                 random_seed: int = None):        # 统一随机种子
        """全部 DI，无隐式依赖。data 由调用方闭包进 evaluator（契约3 收敛）。

        [重构] 2026-08-25 构造参数顺序对齐基础协议 5 类分组（评估管道→搜索空间
        →可替换策略→状态管理器→运行参数）。全部关键字调用，顺序调整零影响。
        """

        self.evo_config = evo_config or EvolutionConfig()
        self.tree_config = tree_config or TreeGenConfig()
        self.seeds = list(seeds) if seeds else []
        self.metric = metric
        # [修复] 2026-10-04 P1-18: random_seed 同时管两条随机流，run() 开头统一
        #   重种（见 _reset_rng_streams）。旧缺陷：只种了 numpy 主流，
        #   tree_config.rng（生成侧全部抽样）在 TreeGenConfig 构造时用系统熵，
        #   同 seed 两次 run 的 best_fitness 不同（实测 0.0459/0.0430）。
        self.random_seed = random_seed
        self.rng = np.random.default_rng(random_seed)

        # ── [新增] 2026-10-02 P2-35/E′ 评估失败可观测性 ──
        # failure_counter=True（默认）→ 自动创建；None/False → 关闭（零开销）
        if failure_counter is True:
            from utils.search import FailureCounter
            self.failure_counter = FailureCounter()
        elif failure_counter in (None, False):
            self.failure_counter = None
        else:
            self.failure_counter = failure_counter      # 调用方自带实例（可跨代共享）

        # ── 策略注入 ──
        s_cfg = self.evo_config
        self.evaluator = evaluator
        self.fitness = fitness
        self.quick_filter = quick_filter or RegexQuickFilter()
        self.selection = selection or selection_for_config(s_cfg)
        self.crossover = crossover or DefaultCrossoverOperator(max_depth=s_cfg.max_depth)
        self.mutation = mutation or MutationPipeline(
            subtree_weight=s_cfg.mutate_subtree_weight,
            param_weight=s_cfg.mutate_param_weight,
            logic_weight=s_cfg.mutate_logic_weight,
            insert_cond_weight=s_cfg.mutate_insert_cond_weight,
            # [新增] 2026-10-07 修复 v5→v51 迁移回归（R1+R2）：把 max_depth
            #   传给变异器，恢复"变异产物不得超 max_depth"的硬约束。
            #   原实现不传 ⇒ MutationPipeline 的子算子预算硬编码 4/4/4/3、
            #   且产物无后置校验，max_depth 形同虚设（实测冠军 depth=6 vs 配置 4）。
            #   crossover 侧本就传了（见上一行 DefaultCrossoverOperator），
            #   故此改动让两条遗传路径的深度口径一致。
            max_depth=s_cfg.max_depth)

        # ── 可选组件 ──
        self.direction_tracker = direction_tracker or DirectionTracker()
        self.motif_library = motif_library or (
            MotifLibrary(min_fitness=s_cfg.motif_min_fitness,
                         max_depth_ratio=s_cfg.motif_max_depth_ratio,
                         update_every=s_cfg.motif_update_every)
            if s_cfg.motif_enabled else None)
        # [新增] 2026-10-04 P1-18: 记录随机流归属——run() 重种只重指引擎自建
        #   组件的 rng；调用方注入的组件携带其自己的随机源，不替它决定。
        self._owns_island = island_manager is None
        self.island_manager = island_manager or (
            IslandManager(num_islands=s_cfg.num_islands,
                          migrate_every=s_cfg.migrate_every,
                          migrate_count=s_cfg.migrate_count,
                          rng=self.rng)
            if s_cfg.num_islands > 1 else IslandManager(num_islands=1))
        self.stagnation_detector = stagnation_detector or (
            # [修复] 2026-08-31 停滞恢复基线从 EvolutionConfig 注入。
            # 原硬编码 0.3/0.5：用户设 crossover_prob=0.7 时，停滞恢复/调整
            # 仍从 0.5 出发，静默覆盖用户配置。
            StagnationDetector(threshold=s_cfg.stagnation_threshold,
                               base_mut_prob=s_cfg.mutation_prob,
                               base_cross_prob=s_cfg.crossover_prob))
        # [新增] 2026-09-14 契约7 §8.8 双道闸：范围声明的**验证侧**兜底。
        #   生成侧（分类路由）已保证随机生成/变异来自声明范围，但种子注入与
        #   兜底路径仍可能越界 ⇒ 用同一范围产出的 SyntaxConstraint 硬拒绝。
        #   显式传入 constraint_manager 时以调用方为准（不清空、不覆盖）。
        if constraint_manager is not None:
            self.constraint_manager = constraint_manager
        else:
            self.constraint_manager = _build_scope_constraint(self.tree_config)

        # ── [新增] 2026-08-25 P2: 契约6 因子归档（可选）──
        self.archive = archive

        # ── 状态管理器（P1: 可外部注入）──
        # [新增] 2026-08-25 best_tracker 支持契约5 diversity 注入做多样性去重
        self.best_tracker = best_tracker or BestTracker(
            max_pool_size=s_cfg.population_size,
            diversity=diversity,
        )
        self._owns_population = population_manager is None
        self.population = population_manager or PopulationManager(
            tree_config=self.tree_config, rng=self.rng,
            evaluator=self.evaluator, fitness=self.fitness,
            quick_filter=self.quick_filter,
            constraint_manager=self.constraint_manager,
            parsimony_penalty=s_cfg.parsimony_penalty,
            max_depth=s_cfg.max_depth,
            # [新增] 2026-10-02 P2-35/E′ 透传计数器
            failure_counter=self.failure_counter)
        # 外部注入的 population 若自带计数器，以它为准（调用方可能跨代复用同一个）
        if getattr(self.population, 'failure_counter', None) is None:
            self.population.failure_counter = self.failure_counter
        # [新增] 2026-09-14 双道闸同步：外部注入的 population_manager 若未带约束，
        #   继承引擎级 constraint_manager（契约7 §8.8：验证侧是共同底线）
        if getattr(self.population, 'constraint_manager', None) is None:
            self.population.constraint_manager = self.constraint_manager

        # ── 运行时状态 ──
        self._gen: int = 0
        self._pop: List[Individual] = []

        # ── [新增] 2026-10-07 Phase A / S1-4：构造期协议契约闸 ──
        self._assert_protocols()

    # ════════════════════════════════════════════════════════════════════════
    # 协议契约闸（S1-4）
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
        """[新增] 2026-10-07 Phase A / S1-4：注入组件的构造期协议校验。

        为什么需要：Protocol 在本项目里长期只是"注释"—— 不符协议的组件
        要到**首次调用**时才炸，且错误信息只有孤零零的 AttributeError。
        实测（《gp升级方案.md》§3.2）：`stagnation` / `best_tracker` 两槽
        按协议字面实现后**注入即崩**，崩点却在 `engine.py` 的 210/264 行，
        而非构造处。断言段把这类失败提前到**构造完成那一刻**，并指明缺什么。

        实现约束（两条均为**实测**结论，探针 tmp/probe_runtime_checkable.py）：
          · 只能用 `isinstance`。含非方法成员的协议上调用 `issubclass`
            直接抛 `TypeError: Protocols with non-method members don't
            support issubclass()`。
          · `runtime_checkable` 的 isinstance **会**检查**已声明**的数据成员
            （property 与注解两种形态都查；实测"有属性→True / 无属性→False"）。
            故 S1-1 补上 `global_best` / `best_pool` 声明后，本断言**自动**覆盖
            它们 —— 无需另写手写属性断言。
            〔更正〕《gp升级方案.md》§6-B 第 3 条称"runtime_checkable 不校验
            属性存在（global_best/best_pool 它都查不出）"——该表述不准确：
            查不出只因为当时**协议里根本没声明**，与 runtime_checkable 无关。

        故意不校验的成员（属"可选能力"而非"契约要求"，引擎以 getattr 兜底）：
          · `population.constraint_manager` / `population.failure_counter`
            —— 引擎在 __init__ 内主动注入（见 194-199 行）；
          · `population.evaluation_count` —— 报告取值处有默认回落。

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
        """[新增] 2026-10-04 P1-18: run() 开头按 random_seed 重种两条随机流。

        为何放在 run() 而非 __init__：同一引擎实例连续两次 run(seed=X) 也必须
        逐位一致（验收口径），故每次 run 都从同一颗种子出发，而非接续上一轮
        消耗过的流。random_seed=None 时两条流各自回退系统熵（旧默认行为）。

        两条流：
          · numpy Generator（选择/交叉/变异/岛屿）——重指引擎**自建**的
            population / island；调用方注入的组件不替它重指。
          · random.Random（tree_gen 全部抽样）——仅当 tree_config.rng 为引擎
            托管（构造时未显式给出）时替换；显式 rng 是调用方的控制面，绝不覆盖。
        """
        self.rng = np.random.default_rng(self.random_seed)
        if self._owns_population and getattr(self.population, 'rng', None) is not None:
            self.population.rng = self.rng
        if self._owns_island and getattr(self.island_manager, 'rng', None) is not None:
            self.island_manager.rng = self.rng
        if getattr(self.tree_config, '_rng_managed', False):
            self.tree_config.rng = random.Random(self.random_seed)

    def run(self, verbose: bool = True, callback=None) -> Dict[str, Any]:
        """主进化循环。返回结果字典。

        [新增] 2026-10-08：可选尾参 `callback(gen, best_individual, stats)` —— 每代
        `best_tracker` 更新后回调一次，供**收敛曲线 / 早停 / 外部日志**使用
        （v5 曾有该能力，组件化迁移时丢失；gp/v53 对齐同名同形）。
        尾参 + 默认 None ⇒ 既有调用方逐位不变（兼容性闸门：能加尾部可选参数
        就不动位置）。
        """
        # [新增] 2026-10-04 P1-18: 一切随机抽样之前先重种（见方法 docstring）
        self._reset_rng_streams()
        start_time = time.time()
        s_cfg = self.evo_config

        # 1. 初始化种群
        if verbose:
            print(f'[v52b] 初始化种群 (size={s_cfg.population_size})...')

        motif_seeds = self._get_motif_seeds()
        self._pop = self.population.fill_population(
            target_size=s_cfg.population_size,
            seed_ratio=s_cfg.seed_ratio,
            seeds=self.seeds,
            motif_seeds=motif_seeds)
        self.best_tracker.update(self._pop)

        # 岛屿分割
        islands = self.island_manager.split(self._pop)

        # 2. 代际循环
        for gen in range(s_cfg.generations):
            self._gen = gen
            gen_start = time.time()

            # 2a. 停滞检测 → 动态调整概率（每代一次）
            # [修复] 2026-08-31 移出岛循环：原代码在 `for i, island_pop` 内调用
            # update()，num_islands>1 时每代被调用 N 次、传入同一个全局最优值，
            # 停滞计数每代 +N（4 岛时 gen0 即触顶 threshold=3），AW-MEP 语义
            # 完全失真。现改为每代仅调用一次，各岛共享同一组动态概率。
            op_probs = self.stagnation_detector.update(
                self.best_tracker.best_fitness)

            # 2b. 每岛独立进化
            for i, island_pop in enumerate(islands):
                # 生成下一代（使用动态概率覆盖 config 中的静态概率）
                # [修复] 2026-08-31 dynamic_cfg 删除死字段：elite_ratio/
                # explore_ratio/random_inject_ratio 已由 next_generation 的
                # 显式参数接收，填充进 config 徒增混淆。
                # [修复] 2026-08-31 I2 接线完成：population.next_generation 已
                # 恢复 v5 三分支（r<cp 交叉 / r<cp+mp 变异 / 否则克隆），
                # mutation_prob 现被实际消费，StagnationDetector.mut_boost
                # 的变异增强半边重新生效。
                # [修复] 2026-08-31 改用 dataclasses.replace 在 s_cfg 基础上
                # 覆盖动态概率：原 EvolutionConfig(population_size=..., ...)
                # 裸构造会让 lexicase/num_islands/max_depth 等未被显式传入的
                # 字段回落 dataclass 默认值，静默丢失用户配置（C1 精英配额
                # 判定需要读真实 lexicase/num_islands）。
                # [调整] 2026-10-07 Phase A / S1-6（提案 D）：上述 replace 已**撤除**。
                #   它当时解决的是"不丢用户配置"，代价却是把两种生命周期的数据
                #   混进同一个对象 —— 逐代动态概率（StagnationDetector 输出）与
                #   逐岛目标规模（len(island_pop)）被写进**只读静态配置**。
                #   现改走 next_generation 的显式通道 `op_probs=` / `target_size=`，
                #   `EvolutionConfig` 回归单一语义（只读静态配置），且不再每岛
                #   每代构造一个新 dataclass 对象。
                #   parity：显式值与旧 dynamic_cfg 的覆盖值逐项相同
                #   （population_size↔target_size、crossover_prob/mutation_prob
                #   ↔ op_probs 两键），其余字段本就直接取自 s_cfg。
                new_island = self.population.next_generation(
                    population=island_pop, config=s_cfg,
                    selection=self.selection, crossover=self.crossover,
                    mutation=self.mutation,
                    explore_ratio=s_cfg.explore_ratio,
                    elite_ratio=s_cfg.elite_ratio,
                    random_inject_ratio=s_cfg.random_inject_ratio,
                    gen=gen,
                    op_probs=op_probs,
                    target_size=len(island_pop))
                islands[i] = new_island

            # 2c. 岛屿迁移
            islands = self.island_manager.migrate(gen, islands)

            # 2d. 方向追踪
            flat_pop = [ind for island in islands for ind in island]
            self.direction_tracker.update_generation(gen, flat_pop)

            # 2e. Motif 库更新
            if self.motif_library:
                self.motif_library.update(flat_pop, gen)

            # 2f. 记录最优
            self.best_tracker.update(flat_pop)
            # [新增] 2026-08-25 P2: 契约6 评估后注册 ExpressionRecord
            if self.archive is not None:
                self._register_to_archive(flat_pop)

            gen_et = time.time() - gen_start
            # [新增] 2026-10-08 代际回调（可选；见 run() docstring）
            if callback is not None:
                fits = [i.fitness for i in flat_pop
                        if i.fitness is not None and i.fitness > -900]
                callback(gen, self.best_tracker.global_best,
                         {'best_fitness': self.best_tracker.best_fitness,
                          'avg_fitness': (float(np.mean(fits)) if fits else -999.0),
                          'valid_count': len(fits),
                          'pop_size': len(flat_pop)})
            if verbose and gen % 5 == 0:
                best_f = self.best_tracker.best_fitness
                # [修复] 2026-10-07 Phase A / S1-2：改读协议**已声明**的公共属性
                #   `stagnant_gens`。原读私有名 `_stagnant_gens` —— 协议声明了
                #   `stagnant_gens` 却从未被使用，反而按私有名实现的自定义
                #   detector 才能跑通（《gp升级方案.md》§3.3 P-3② 实测）。
                stagnant = self.stagnation_detector.stagnant_gens
                print(f'  Gen {gen:3d} | best={best_f:.4f} | '
                      f'pop={len(flat_pop)} | stagnant={stagnant} | {gen_et:.1f}s')

        # [新增] 2026-10-02 P2-35/E′：收尾时把失败率打出来。失败率过高 ⇒
        # 「best 上不去」多半不是搜索质量差，而是大量表达式根本没跑起来 ——
        # 这正是改前无法区分的那两件事。
        if verbose and self.failure_counter is not None and self.failure_counter.attempts:
            print('  ' + self.failure_counter.summary())

        # 3. 收尾
        total_et = time.time() - start_time
        self._elapsed = total_et  # [修复] 2026-08-17 to_search_report 需要真实耗时
        report = self._build_report(total_et)

        if verbose:
            self._print_summary(report)

        return report

    def best(self) -> Optional[Individual]:
        """返回全局最优个体（SearchEngine Protocol）。

        [新增] 2026-08-25 补齐 SearchEngine 协议形状（原只有 top()）。
        """
        return self.best_tracker.global_best

    def top(self, k: int = 5) -> List[Individual]:
        return self.best_tracker.top(k)

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 SearchReport（统一输出，供 GP→MCTS/LLM 接力）

        [新增] 2026-08-13 遵守契约2：best_pool 转 SeedSpec 列表，可直接
        to_seed_spec_file() 落盘。metric 缺省用构造时的 self.metric。
        评估分数直接取 individual.fitness（v51 评估器是单段式，不做拆分）。
        """
        metric = metric or self.metric
        best_pool = [
            SeedSpec(expression=expr_str(ind.tree) or getattr(ind, 'expression_str', ''),
                     score=ind.fitness if ind.fitness is not None else None,
                     metric=metric,
                     source='gp/v52b',
                     meta={'depth': ind.depth,
                           # [删除] 2026-10-08（包袱清理）：`'sig'` 键 —— 它读
                           #   `Individual._sig`，而该属性从不被赋值（astv4方案 §2.2
                           #   Y5 点名的死兜底），恒为空串。下方 `'signature'` 键才是
                           #   有效签名。
                           'generation': ind.generation,
                           'is_seed': ind.is_seed,
                           'signature': getattr(ind, 'signature', ''),
                           # [契约1 §2.9] 谱系快照：GP 种群进化无显式父节点/出度记录，
                           # 只填 depth/generation，parent/out_degree 留给有谱系的引擎（MCTS）
                           'lineage': {
                               'depth': ind.depth,
                               'generation': ind.generation,
                           }})
            for ind in self.best_tracker.top(self.evo_config.population_size)
        ]
        return SearchReport(
            best_pool=best_pool,
            # [修复] 2026-08-17 原填 self._gen+1（代数）语义错误，改为真实评估次数；
            # elapsed_sec 原硬编码 0，改为 run() 里记录的 self._elapsed。
            evaluations=getattr(self.population, 'evaluation_count', self._gen + 1),
            elapsed_sec=getattr(self, '_elapsed', 0.0),
            # [新增] 2026-10-02 P2-35/E′ 失败统计并入 config 快照（纯附加键，
            #   EvolutionConfig 的既有字段语义不变）
            config=dict(dataclasses.asdict(self.evo_config),
                        **({'failure_stats': self.failure_counter.as_dict()}
                           if self.failure_counter is not None else {})),
            engine='gp/v52b',
            metric=metric,
        )

    def summary(self) -> str:
        """生成引擎配置摘要（对标 v5 summary）"""
        s = self.evo_config
        base = (
            f"GPEngineV52B(pop={s.population_size}, gen={s.generations}, "
            f"depth={s.max_depth}, select={self.selection.name}, "
            f"crossover={self.crossover.name}, mutation={self.mutation.name}, "
            f"eval={getattr(self.evaluator, 'name', 'injected')}, "
            f"fitness={getattr(self.fitness, 'name', 'injected')}, "
            f"quick_filter={self.quick_filter.name}, "
            f"islands={s.num_islands}, motif={'on' if self.motif_library else 'off'}, "
            f"stagnation={s.stagnation_threshold}gen)")
        # [新增] 2026-10-02 P2-35/E′：失败率与配置并列，一眼看出「跑不动」是
        # 配置问题还是质量问题。
        return base + ' | ' + (self.failure_counter.summary() if self.failure_counter
                                else '[失败计数] 未启用')

    # ════════════════════════════════════════════════════════════════════════
    # 内部方法
    # ════════════════════════════════════════════════════════════════════════

    # ── [新增] 2026-08-25 P2: 契约6 因子归档注册 ──

    def _register_to_archive(self, population: List[Individual]):
        """将种群中有效个体注册到 ExpressionArchive（契约6）。

        [新增] 2026-08-25 引擎消费契约6：每次评估后自动注册，
        建立实时 DAG 谱系。archive 为 None 时无操作。
        """
        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            # [清理] 2026-10-08（包袱清理）：`_sig` 死兜底 → `signature`。
            #   `Individual._sig` 从不被赋值 ⇒ `getattr(ind,'_sig','')` 恒为 ''，
            #   删掉它后语义不变（个体在 from_expr/生成路径上必带 `signature`）。
            sig = getattr(ind, 'signature', '') or canonical_key(ind.tree.body)
            record = ExpressionRecord(
                signature=sig,
                expression=expr_str(ind.tree),
                # [新增] 2026-08-25 P0-C: 种子个体保留接力谱系（lineage 透传）
                parent_sigs=getattr(ind, '_seed_parent_sigs', ()) or (),
                edge='gp_evolve',
                depth=ind.depth,
                node_count=ind.node_count,
                fitness=ind.fitness,
                metric=self.metric,
                source='gp/v52b',
                meta={'generation': ind.generation, 'is_seed': ind.is_seed,
                      # [新增] 2026-09-14 契约7 §8.8：种子/motif 豁免的越界必须可见
                      'scope_outside': list(getattr(ind, '_scope_outside', ()) or ())},
            )
            self.archive.register(record)

    def _get_motif_seeds(self) -> List[str]:
        """获取 Motif 种子（v5 _get_motif_seeds 简化版）"""
        if self.motif_library is None:
            return []
        return self.motif_library.get_seeds(
            count=self.evo_config.motif_inject_count,
            max_depth=self.evo_config.max_depth)

    def _build_report(self, elapsed: float) -> Dict[str, Any]:
        """构建运行报告"""
        best = self.best_tracker.global_best
        report = {
            'best_fitness': best.fitness if best else -999.0,
            'best_expression': expr_str(best.tree) if best else 'N/A',
            'best_pool_size': len(self.best_tracker.best_pool),
            'generations_run': self._gen + 1,
            'elapsed_seconds': elapsed,
            'direction_report': self.direction_tracker.direction_report(),
            # [修复] 2026-10-07 Phase A / S1-2：同 2a 处，改读协议公共属性
            'stagnant_gens': self.stagnation_detector.stagnant_gens,
            'engine_version': 'v52b',
        }
        # [新增] 2026-10-02 P2-35/E′ 失败可观测性随报告一并出去
        if self.failure_counter is not None:
            report['failure_stats'] = self.failure_counter.as_dict()
        return report

    def _print_summary(self, report: Dict[str, Any]):
        print(f"\n{'='*60}")
        print(f"  GP v52b 进化完成")
        print(f"  Best Fitness: {report['best_fitness']:.4f}")
        print(f"  Best Expression: {report['best_expression'][:80]}")
        print(f"  Generations: {report['generations_run']}")
        print(f"  Elapsed: {report['elapsed_seconds']:.0f}s")
        print(f"  Pool Size: {report['best_pool_size']}")
        print(f"{'='*60}")
