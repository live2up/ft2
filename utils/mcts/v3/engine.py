# -*- coding: utf-8 -*-
"""
utils/mcts/v3/engine.py — MCTSEngineV3 薄编排器（ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3：以 v2 engine.py 为蓝本，主循环语义（出度感知
  选树 → select → expand → 逐 child 评估/回传/入池/监控/归档 → 统计/早停 →
  池验证）逐项保留；评估编排抽给 EvaluationPipeline，引擎只做调度。

注入槽一览（构造参数分类规范见 utils/search/engine_spec.py）：
  ① 评估管道（契约3，必须）：evaluator / fitness
  ② 搜索空间（必须）：action_config
  ③ 可替换策略（None=默认）：
     selection / action_space / validator / scope_facts（v2 constraint_manager
     同位换代）/ subtree_monitor / cache / failure_counter / diversity /
     signature_fn（BestTracker 去重口径）
  ④ 状态管理器（None=默认）：best_tracker / archive（契约6）
  ⑤ 运行参数：config / seeds（契约1）/ metric（契约2）/ random_seed

论文对照三挂点（方案 §4.3；默认 None ⇒ 行为与 v2 对齐）：
  · `prior_fn`       —— 选择策略**构造参数**（非引擎槽）：PUCT/BayesianUCB
    消费外部先验（AlphaCFG 价值网络 / AlphaPROBE 贝叶斯先验）；
  · `partial_scorer` —— 引擎可选槽：含洞树（部分表达式）先验分，
    AlphaCFG 部分推导态接线位（默认 None ⇒ 跳过含洞树）；
  · `forest_policy`  —— 树间选树可替换点（默认 v2 出度感知加权）。
"""

import dataclasses
import random
import time
from typing import Callable, List, Optional, Protocol, Tuple, runtime_checkable

# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.ast.v4 import (node_count,
                          # [新增] 2026-10-10 M3-01 配套：种子超深告警用
                          #   （别名以区别于 MCTSNode.depth 动作层数）
                          depth as _expr_depth)
from utils.search.keys import canonical_key

from utils.search import SearchReport, SeedSpec, ExpressionRecord

from .node import MCTSNode
from .tree import MCTSTree
from .config import EngineConfig, ActionConfig
from .actions import DefaultActionSpace, ActionSpace
from .cache import SimpleFitnessCache, FitnessCache
from .tracking import BestTracker, structural_signature
from .selection import SelectionStrategy, StandardUCB, BayesianUCB, PUCT
from .evaluator import EvaluationPipeline
from .monitor import FrequentSubtreeMonitor, SubtreeMonitor


@runtime_checkable
class ValidationStrategy(Protocol):
    """池验证策略协议：对最优池成员逐个验证（如 AlphaCFG L_sem 语义约束）。

    [修复] 2026-10-09 真接线：此前 v2/v3 的 `validator` 槽只被当开关
    （`validator is not None` ⇒ 改调 `fitness.verify`），validator 对象本身
    从不被调用——映射表声称的"L_sem → validator 槽"实际不存在。
    现 `_verify_pool` 直接调 `validator.verify(tree)`。
    """

    def verify(self, tree) -> None:
        """验证单棵树（实现自定：切分 IC / 语义约束 / 拒绝记录…）。"""
        ...


def outdegree_weighted_forest(trees: List[MCTSTree], rng: random.Random) -> MCTSTree:
    """默认树间选树（v2 出度感知）：被探索多的树退避（AlphaPROBE 出度惩罚）。

    weights = max_od − od + 1（低出度 → 高权重）——公式逐行同 v2。
    """
    outdegrees = [t.root.outdegree for t in trees]
    max_od = max(outdegrees) if outdegrees else 1
    weights = [max_od - od + 1 for od in outdegrees]
    return rng.choices(trees, weights=weights, k=1)[0]


class MCTSEngineV3:
    """MCTS 搜索引擎 v3 — 显式注入、编排纯化、组件可替换

    v2 → v3 变化（表示层/验证层，语义不变）：
      - 树 = v4 IR `Node`；手术/采样/验证走 v4 契约面；
      - 验证闸 = `ScopeFacts.violations`（不再用 ConstraintManager）；
      - 查重/缓存/谱系键 = v4 `canonical_key`（键形断代）；
      - 结构签名/相似度度量 = v3 内 IR 组件（signature_fn / diversity 可替换）；
      - 评估编排抽给 EvaluationPipeline（含洞树分派在此）。
    默认装配（全默认组件、prior_fn/partial_scorer/forest_policy 均 None）
    = v2 搜索语义；同 seed 可复现（v3 回归 D 组锁定）。
    """

    def __init__(self,
                 # ── 1. 评估管道（契约3，必须）──
                 evaluator,              # evaluator(tree: IR Node) → evaluated
                 fitness,                # fitness.compute(evaluated) → score
                 action_config: ActionConfig,        # 搜索空间边界

                 # ── 2. 可替换策略（Protocol，可选，None=默认）──
                 selection: Optional[SelectionStrategy] = None,  # 默认 BayesianUCB
                 prior_fn: Optional[Callable[[MCTSNode], float]] = None,
                                          # [新增] v3 先验挂点：注入则传入默认
                                          # 选择策略的构造（PUCT/BayesianUCB 消费）
                 action_space=None,       # ActionSpace（默认 DefaultActionSpace）
                 validator=None,          # ValidationStrategy（可选）
                 scope_facts=None,        # v2 constraint_manager 同位换代：
                                          #   None=action_config.facts / False=关闭
                 subtree_monitor: Optional[FrequentSubtreeMonitor] = None,
                 cache=None,              # FitnessCache（None=SimpleFitnessCache）
                 failure_counter=True,    # True=自动创建 / None|False=关闭 / 实例=共享
                 signature_fn: Optional[Callable[[MCTSNode], str]] = None,
                                          # BestTracker 去重口径（默认结构签名）

                 # ── 3. 状态管理器（Protocol，可选，None=默认）──
                 best_tracker: Optional[BestTracker] = None,
                 archive=None,            # 契约6 ExpressionArchive
                 diversity=None,          # 契约5 DiversitySpec（相似度折扣用）

                 # ── 4. 运行参数（值类型，可选）──
                 config: Optional[EngineConfig] = None,
                 seeds: Optional[List[SeedSpec]] = None,   # 契约1 List[SeedSpec]
                 metric: str = '',                          # 契约2 评分标签
                 random_seed: Optional[int] = None,         # 优先级 > config.seed
                 ):
        # 必需
        self.evaluator = evaluator
        self.fitness = fitness
        self.action_config = action_config

        # 策略（显式注入，无隐藏默认值）
        # [新增] 2026-10-08 v3：prior_fn 挂点——未显式给 selection 时，prior_fn
        #   接线给默认选择策略（run() 起始处统一构造 BayesianUCB(prior_fn=…)）；
        #   显式传 selection 的调用方自行在构造策略时携带 prior_fn
        #   （"槽位 vs 参数"边界，见包 __init__.py 头注释）。
        self._pending_prior_fn = None
        if selection is None:
            self.selection = None           # run() 起始落位（统一接线先验）
            self._pending_prior_fn = prior_fn
        else:
            self.selection = selection
        self.validator = validator
        self.monitor = subtree_monitor
        # [新增] 2026-10-08 v3：动作空间可整体替换（默认 7 动作注册表）
        self.action_space = action_space if action_space is not None \
            else DefaultActionSpace()

        # 验证闸（v2 constraint_manager 同位换代）：
        #   None → action_config.facts（默认闸，白名单/闭集/arity）；
        #   False → 显式关闭（不推荐，自担越界风险）；实例 → 注入事实面。
        if scope_facts is None:
            self.scope_facts = action_config.facts
        elif scope_facts is False:
            self.scope_facts = None
        else:
            self.scope_facts = scope_facts

        # 参数
        self.config = config or EngineConfig()

        # 评估失败可观测性（v2 P2-35/E′ 同设施）
        if failure_counter is True:
            from utils.search import FailureCounter
            self.failure_counter = FailureCounter()
        elif failure_counter in (None, False):
            self.failure_counter = None
        else:
            self.failure_counter = failure_counter

        # 契约6 因子归档 / 契约5 多样性（可选）
        self.archive = archive
        self._diversity = diversity

        # 状态管理器可外部注入（None=默认实例）
        # [修复] 2026-10-08 不用 `or` 短路：FitnessCache 协议带 __len__，
        #   空缓存实例 bool()=False 会被静默换掉（v2 同源陷阱，v3 根治）。
        self.best_tracker = best_tracker if best_tracker is not None else BestTracker(
            best_pool_size=self.config.best_pool_size,
            enable_diverse_pool=self.config.enable_diverse_pool,
            signature_fn=signature_fn if signature_fn is not None
            else structural_signature,
        )
        self.trees: List[MCTSTree] = []

        # 缓存可外部注入（None=SimpleFitnessCache；同上不用 or 短路）
        self._cache = cache if cache is not None else SimpleFitnessCache()

        # 评估编排件（两段式 + 缓存 + 折扣 + 含洞树分派）
        self._pipeline = EvaluationPipeline(
            evaluator, fitness, self._cache,
            enable_similarity_discount=self.config.enable_similarity_discount,
            diversity=self._diversity,
            failure_counter=self.failure_counter,
        )
        self.partial_scorer = None            # partial_scorer 槽（见 set_partial_scorer）

        # 统一随机种子: random_seed 优先，回退 config.seed
        self._rng = random.Random(random_seed if random_seed is not None
                                  else self.config.seed)

        # 种子（契约1 直接用 SeedSpec，缺省 'CLOSE' 兜底）
        self.metric = metric or ''
        self.seeds: List[SeedSpec] = list(seeds) if seeds else [SeedSpec(expression='CLOSE')]
        # 种子父签名映射（lineage 透传，relay 已规范化 parent_sigs）
        self._seed_parent_sigs = {
            str(s.expression): tuple((s.meta or {}).get('lineage', {}).get('parent_sigs', []))
            for s in self.seeds
        }

        # 统计
        self.stats = {
            'best_fitness': [],
            'avg_fitness': [],
            'evaluations': [],
        }
        self.iteration: int = 0

        # 计时
        self.start_time: float = 0
        self.end_time: float = 0

        # [新增] 2026-10-09 构造期协议闸（补齐计划 §五.3 的验收项，
        #   照 gp/v53 `_assert_protocols` 形制；此前 v3 漏装）
        self._assert_protocols()

    # ================================================================
    # 构造期协议闸（照 gp/v53 形制）
    # ================================================================

    #: 注入槽位 → 期望协议。None 槽位（可关闭的可选件）跳过校验；
    #: selection 构造期可 None（run() 起始落位），同样在闸的豁免口径内。
    _PROTOCOL_SLOTS: Tuple[Tuple[str, type], ...] = (
        ('selection', SelectionStrategy),
        ('action_space', ActionSpace),
        ('monitor', SubtreeMonitor),
        ('_cache', FitnessCache),
        ('validator', ValidationStrategy),
    )

    def _assert_protocols(self) -> None:
        """注入组件的**构造期**协议校验（失败提前到构造完成那一刻）。

        实现约束照 v53 实测：只用 `isinstance`；失败形态 = 显式 TypeError
        （绝不静默回退到默认实现——红线 2）。
        best_tracker / diversity / archive 不入闸：BestTracker 是具体类
        （v3 未设协议层）、diversity 协议在 search 层（绑 ast 挂账中）、
        archive 走契约6——三者的误装会在各自调用点显式失败。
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

    # ================================================================
    # 论文对照挂点（方案 §4.3；属性化以便装配后仍可替换）
    # ================================================================

    @property
    def partial_scorer(self):
        """含洞树（部分表达式）先验分槽：Callable[[IR Node], float]。

        默认 None ⇒ 含洞子节点跳过（不评估不回传）；
        注入 ⇒ 打先验分并回传（AlphaCFG 部分推导态），但不进池/缓存/归档。
        """
        return self._pipeline.partial_scorer

    @partial_scorer.setter
    def partial_scorer(self, fn) -> None:
        self._pipeline.partial_scorer = fn

    @property
    def forest_policy(self) -> Callable:
        """树间选树策略（默认 v2 出度感知加权）。"""
        return getattr(self, '_forest_policy', outdegree_weighted_forest)

    @forest_policy.setter
    def forest_policy(self, policy: Callable) -> None:
        """policy(trees, rng) → tree（AlphaPROBE 检索器可整体替换此点）。"""
        if not callable(policy):
            raise TypeError('forest_policy 须为 callable(trees, rng) -> tree')
        self._forest_policy = policy

    def set_prior_fn(self, prior_fn: Optional[Callable]) -> None:
        """[新增] v3：给默认 UCB 族选择策略接线先验源（构造后可换）。

        仅当 selection 为本引擎默认构造（BayesianUCB/PUCT/StandardUCB）
        且策略带 prior_fn 属性时生效；自定义策略由调用方在构造时自接。
        """
        if self.selection is None:
            return
        if hasattr(self.selection, 'prior_fn'):
            self.selection.prior_fn = prior_fn
        else:
            raise TypeError(
                f"当前选择策略 {type(self.selection).__name__} 无 prior_fn 挂点"
                "（自定义策略请在构造时自行携带先验）")

    def _build_default_selection(self) -> SelectionStrategy:
        """按 `EngineConfig` 构造默认选择策略。

        [接线] 2026-10-09：`selection_mode` / `ucb_constant` / `gamma` / `beta`
        此前是 v2 遗产**死字段**（v2/v3 引擎都不消费，配置后静默不生效）。
        现接线到此处。默认值与 `BayesianUCB` 形参默认逐位相同
        （bayesian_ucb / 1.414 / 0.05 / 0.01）⇒ 默认装配行为零变化。
        未知 mode 显式报错（红线 2：不静默回退）。
        """
        mode = self.config.selection_mode
        if mode == 'puct':
            return PUCT(prior_fn=self._pending_prior_fn)
        if mode == 'standard_ucb':
            return StandardUCB(C=self.config.ucb_constant)
        if mode != 'bayesian_ucb':
            raise ValueError(
                f"未知 selection_mode: {mode!r}，"
                f"可用: ['standard_ucb', 'bayesian_ucb', 'puct']")
        return BayesianUCB(C=self.config.ucb_constant, gamma=self.config.gamma,
                           beta=self.config.beta, prior_fn=self._pending_prior_fn)

    # ================================================================
    # 主循环（对齐 v2）
    # ================================================================

    def run(self):
        """执行 MCTS 搜索（主入口）"""
        self.start_time = time.time()

        # 0. 默认选择策略（含 prior_fn 挂点；构造期 selection=None 时在此落位）
        if self.selection is None:
            self.selection = self._build_default_selection()
        # 1. 初始化树（每种子一棵树）
        self.trees = [MCTSTree(str(s.expression)) for s in self.seeds]
        # [新增] 2026-10-10（M3-01 配套）：种子超深告警。种子是用户显式输入，
        #   不过 expand 深度闸（不拒）；但超深种子的所有子代都会被闸死、
        #   该树沦为死树——必须让调用方可见（不静默浪费迭代预算）。
        _md = self.config.max_depth
        if _md is not None:
            for _t in self.trees:
                _d = _expr_depth(_t.root.tree)
                if _d > _md:
                    print(f"[MCTS v3] 警告: 种子表达式深度 {_d} > "
                          f"max_depth={_md}，其扩展子代将全被深度闸拒绝: "
                          f"{_t.root.expression[:60]}")
        self._evaluate_seeds()

        # 2. 主迭代（v2 对齐）
        for i in range(self.config.n_iterations):
            self.iteration = i

            # 树间选树（forest_policy 槽，默认 v2 出度感知）
            tree = self.forest_policy(self.trees, self._rng)

            # Step 1: Selection
            leaf = tree.select(self.selection)

            # Step 2: Expansion（select 后直接 expand，不评估 leaf）
            children = tree.expand(
                leaf,
                action_config=self.action_config,
                n_branches=self.config.n_branches,
                max_depth=self.config.max_depth,
                scope_facts=self.scope_facts,
                subtree_monitor=self.monitor,
                best_pool=self.best_tracker.top(),
                enable_graft=self.config.enable_graft,
                rng=self._rng,
                action_space=self.action_space,
            )

            # Step 3: Evaluation + Backprop（逐 child，v2 对齐 + 含洞树分派）
            for child in children:
                score = self._pipeline.evaluate(child, self.best_tracker.top())
                if score is None:
                    continue                    # 含洞树且未注入 partial_scorer
                tree.backpropagate(child, score,
                                   child.train_fitness, child.valid_fitness)
                if child.is_partial:
                    continue                    # 部分表达式：回传到此为止
                self.best_tracker.update(child, trees=self.trees)
                if self.monitor is not None:
                    self.monitor.register(child.tree)
                if self.archive is not None:
                    self._register_to_archive(child)

            # 统计 + 日志 + 早停（v2 对齐）
            self._record_stats()
            if self.config.verbose and (i + 1) % self.config.log_every == 0:
                self._log_progress(i + 1)
            if self._should_early_stop():
                if self.config.verbose:
                    print(f"[MCTS v3] 早停触发 (iter={i + 1})")
                break

        # 最终池验证（如果 validator 注入）
        self._verify_pool()

        self.end_time = time.time()

    # ================================================================
    # 内部方法
    # ================================================================

    def _evaluate_seeds(self):
        """评估所有种子节点，建立初始最优池（v2 对齐：含 backprop + pool + monitor）"""
        for tree in self.trees:
            root = tree.root
            if not root.is_evaluated:
                score = self._pipeline.evaluate(root, self.best_tracker.top())
                if score is None:
                    continue
                tree.backpropagate(root, score,
                                   root.train_fitness, root.valid_fitness)
                self.best_tracker.update(root, trees=self.trees)
                if self.monitor is not None:
                    self.monitor.register(root.tree)
                if self.archive is not None:
                    self._register_to_archive(root)

    # ── 契约6 因子归档注册 ──

    def _register_to_archive(self, node: MCTSNode):
        """将节点注册到 ExpressionArchive（契约6）。

        [对齐 v2] archive 是辅助记录不是搜索核心——自定义 register() 抛异常
        不应中断主循环（try/except 防御）；fitness < -900 不注册。
        [换代] 键 = v4 canonical_key（断代）；node_count = v4 口径
        （无辅助节点，约为 v2 ast 计数一半——跨引擎比较时注意口径）。
        """
        if node.fitness is None or node.fitness < -900:
            return
        try:
            sig = node.signature or canonical_key(node.tree)
            parent_sigs = ()
            if node.parent is not None:
                parent_sig = node.parent.signature or canonical_key(node.parent.tree)
                parent_sigs = (parent_sig,)
            elif node.is_seed:
                # 种子节点保留接力谱系（lineage 透传）
                parent_sigs = self._seed_parent_sigs.get(node.expression, ())
            record = ExpressionRecord(
                signature=sig,
                expression=node.expression,
                parent_sigs=parent_sigs,
                edge='mcts_expand',
                depth=node.depth,
                node_count=node_count(node.tree),
                fitness=node.fitness,
                metric=self.metric,
                source='mcts/v3',
                meta={'visits': node.visit_count, 'is_seed': node.is_seed,
                      'outdegree': node.outdegree, 'generation': node.generation},
            )
            self.archive.register(record)
        except Exception:
            pass

    # ── 统计 / 日志 / 早停（v2 对齐）──

    def _record_stats(self):
        all_fitness = [n.fitness for tree in self.trees
                       for n in tree.all_nodes.values()
                       if n.is_evaluated]
        self.stats['best_fitness'].append(
            max(all_fitness) if all_fitness else -999.0)
        self.stats['avg_fitness'].append(
            sum(all_fitness) / len(all_fitness) if all_fitness else -999.0)
        self.stats['evaluations'].append(
            sum(tree.total_evaluations for tree in self.trees))

    def _should_early_stop(self) -> bool:
        if self.config.early_stop_rounds <= 0:
            return False
        best_series = self.stats['best_fitness']
        if len(best_series) <= self.config.early_stop_rounds:
            return False
        recent_best = best_series[-self.config.early_stop_rounds:]
        historical_best = max(best_series[:-self.config.early_stop_rounds])
        if max(recent_best) <= historical_best:
            return True
        return False

    def _log_progress(self, iteration: int):
        elapsed = time.time() - self.start_time
        best_f = self.stats['best_fitness'][-1] if self.stats['best_fitness'] else -999
        total_nodes = sum(t.node_count() for t in self.trees)
        total_evals = sum(t.total_evaluations for t in self.trees)
        best_expr = self.best_tracker.best_expr()[:50] if self.best_tracker.best_expr() else ''
        print(f"[MCTS v3] iter={iteration:4d}/{self.config.n_iterations} "
              f"| best={best_f:.4f} | evals={total_evals} "
              f"| nodes={total_nodes} | elapsed={elapsed:.1f}s")
        if best_expr:
            print(f"           best_expr: {best_expr}")

    # ── 池验证 ──

    def _verify_pool(self):
        """候选池验证（validator 真接线）。

        [修复] 2026-10-09：v2/v3 原先只把 validator 当开关
        （`is not None` ⇒ 改调 `fitness.verify`），validator 对象从不被调用
        ——AlphaCFG L_sem 的映射表接线位实际不存在。现直接调
        `validator.verify(tree)`；构造期协议闸已保证 validator 带 verify。
        try/except 防御保留（v2 口径：验证器异常不中断搜索结论）。
        """
        if self.validator is None:
            return
        for node in self.best_tracker.top():
            try:
                self.validator.verify(node.tree)
            except Exception:
                pass

    # ================================================================
    # 查询接口（对齐 v2 API，方便迁移）
    # ================================================================

    def best(self) -> Optional[MCTSNode]:
        """返回全局最优节点"""
        return self.best_tracker.global_best

    def best_pool(self) -> List[MCTSNode]:
        """返回全局最优池"""
        return self.best_tracker.top()

    def top(self, k: int = 5) -> List[MCTSNode]:
        """SearchEngine 协议出口：前 k 个体"""
        return self.best_tracker.top(k)

    def report(self) -> dict:
        """搜索报告"""
        elapsed = self.end_time - self.start_time if self.end_time > 0 else 0
        return {
            **self.best_tracker.report(),
            'elapsed_sec': round(elapsed, 1),
            'trees': len(self.trees),
            'total_nodes': sum(t.node_count() for t in self.trees),
            'cache_size': len(self._cache),
        }

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 SearchReport（统一输出，供 GP/LLM 接力）"""
        metric = metric or self.metric
        best_pool = [
            SeedSpec(expression=node.expression,
                     score=node.fitness,
                     metric=metric,
                     source='mcts/v3',
                     meta={'depth': node.depth,
                           'visits': node.visit_count,
                           'is_seed': node.is_seed,
                           'signature': node.signature,
                           # 契约1 §2.9 谱系快照：跨引擎接力时携带父→子关系
                           'lineage': {
                               'parent': node.parent.expression if node.parent else None,
                               'depth': node.depth,
                               'out_degree': node.outdegree,
                               'generation': node.generation,
                           }})
            for node in self.best_tracker.top()
        ]
        elapsed = self.end_time - self.start_time if self.end_time > 0 else 0
        return SearchReport(
            best_pool=best_pool,
            evaluations=sum(t.total_evaluations for t in self.trees),
            elapsed_sec=elapsed,
            # 失败统计随报告出去（纯附加字段，SearchReport 既有字段语义不变）
            config=dict(dataclasses.asdict(self.config),
                        **({'failure_stats': self.failure_counter.as_dict()}
                           if self.failure_counter is not None else {})),
            engine='mcts/v3',
            metric=metric,
        )
