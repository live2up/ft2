"""
engine.py — MCTS 搜索引擎 v2（主循环编排）
=============================================================================

命名规范（统一数据流，[契约3] 已符合 utils/search/evaluator.py 的
  EvaluatorSpec/FitnessSpec 协议）:
  evaluator(tree) → evaluated → fitness.compute(evaluated) → score

设计原则（v2 根治 v1 事故）:
  - 引擎只编排 select→expand→evaluate→backprop，0 业务判断
  - 所有策略显式注入（无默认值），适配因子/择时/任意场景
  - 最优状态收敛到 BestTracker 单一维护点
  - 树操作委派给 MCTSTree，选择委派给 SelectionStrategy

[重构] 2026-08-06 基于 v1 事故教训完全重构。
[修复] 2026-08-07 主循环对齐 v1 行为：出度感知选树、select 后直接 expand、
  逐 child 评估/回传/更新池/注册子树、similarity discount 在评估内、early stop 用 stats 序列。
"""

import dataclasses
import random
import time
from typing import List, Optional

from .node import MCTSNode
from .tree import MCTSTree
from .best_tracker import BestTracker
from .config import EngineConfig, ActionConfig
# [下沉] 2026-08-25 SubtreeHasher/FrequentSubtreeMonitor 下沉到 utils/ast/signature.py
from utils.ast.signature import SubtreeHasher, FrequentSubtreeMonitor
from .cache import SimpleFitnessCache
from utils.ast.surgery import _canonicalize_key, _expr_str
from utils.ast.v2 import ast_node_count
from utils.ast.constraints import ConstraintManager
from utils.search import SearchReport, SeedSpec, ExpressionRecord
from .selection import SelectionStrategy, BayesianUCB


class MCTSEngine:
    """MCTS 搜索引擎 v2 — 显式注入、编排纯化

    v1 → v2 变化:
      - 所有策略外部注入（selection / fitness），构造时传入
      - BestTracker 替代 v1 的三处分散 best 状态
      - 主循环行为与 v1 完全一致（保证结果可复现）
    """

    def __init__(self,
                 # ── 1. 评估管道（契约3，必须）──
                 evaluator,              # evaluator(tree) → evaluated
                 fitness,                # fitness.compute(evaluated) → score
                 action_config: ActionConfig,            # 搜索空间边界

                 # ── 2. 可替换策略（Protocol，可选，None=默认）──
                 selection: Optional[SelectionStrategy] = None,  # 默认 BayesianUCB
                 validator=None,                         # ValidationStrategy（可选）
                 constraint_manager: Optional[ConstraintManager] = None,
                 subtree_monitor: Optional[FrequentSubtreeMonitor] = None,
                 cache=None,  # FitnessCache Protocol 实现，None=SimpleFitnessCache
        # [新增] 2026-10-02 P2-35/E′：评估失败可观测性。True=自动创建（默认）/
        #   None|False=关闭 / 传实例=跨调用共享。纯观测，不改 score。
        failure_counter=True,

                 # ── 3. 状态管理器（Protocol，可选，None=默认）──
                 best_tracker: Optional[BestTracker] = None,
                 archive=None,           # 契约6 ExpressionArchive
                 diversity=None,         # 契约5 DiversitySpec（相似度折扣用，None=内部创建 StructuralDiversity）

                 # ── 4. 运行参数（值类型，可选）──
                 config: Optional[EngineConfig] = None,
                 seeds: Optional[List[SeedSpec]] = None,   # 契约1 List[SeedSpec]
                 metric: str = '',                          # 契约2 评分标签
                 random_seed: Optional[int] = None,         # 统一随机种子，优先级 > config.seed
                 ):
        # 必需
        self.evaluator = evaluator
        self.fitness = fitness
        self.action_config = action_config

        # 策略（显式注入，无隐藏默认值）
        self.selection = selection or BayesianUCB()
        self.validator = validator
        self.monitor = subtree_monitor

        # 约束管理器直接注入（统一走 ConstraintManager，不再包装旧参数）
        # [修复] 2026-10-03 P1-14: None 不再等于零验证 —— 自动从 action_config
        #   构建函数白名单闸（契约7 双道闸的验证侧）。原默认下生成侧软过滤
        #   是唯一防线, add_condition 硬编码 / graft 供体子树可把范围外函数
        #   写进表达式（复评实测 57.6% 越界节点）。显式传 ConstraintManager
        #   实例者不受影响; 传 False 显式关闭（不推荐, 需自担越界风险）。
        if constraint_manager is None:
            from utils.ast.constraints import default_manager
            self.cm = default_manager(
                allowed_functions=set(self.action_config.allowed_functions))
        elif constraint_manager is False:
            self.cm = None
        else:
            self.cm = constraint_manager

        # 参数
        self.config = config or EngineConfig()

        # [新增] 2026-10-02 P2-35/E′ 评估失败可观测性（与 GP v51 同一设施）
        if failure_counter is True:
            from utils.search import FailureCounter
            self.failure_counter = FailureCounter()
        elif failure_counter in (None, False):
            self.failure_counter = None
        else:
            self.failure_counter = failure_counter

        # 契约6 因子归档（可选）
        self.archive = archive

        # 契约5 多样性度量（可选）：
        # 注入时供 _compute_similarity_discount 使用，不注入时内部创建 StructuralDiversity
        self._diversity = diversity

        # 状态管理器可外部注入（None=默认实例）
        self.best_tracker = best_tracker or BestTracker(
            best_pool_size=self.config.best_pool_size,
            enable_diverse_pool=self.config.enable_diverse_pool,
            signature_fn=self._structural_signature,
        )
        self.trees: List[MCTSTree] = []

        # 缓存可外部注入（None=SimpleFitnessCache）
        self._cache = cache or SimpleFitnessCache()

        # 统一随机种子: random_seed 优先，回退 config.seed
        self._rng = random.Random(random_seed if random_seed is not None else self.config.seed)

        # 种子（契约1 直接用 SeedSpec，缺省 'CLOSE' 兜底）
        self.metric = metric or ''
        self.seeds: List[SeedSpec] = list(seeds) if seeds else [SeedSpec(expression='CLOSE')]
        # [新增] 2026-08-25 P0-C: 种子父签名映射（lineage 透传，relay 已规范化 parent_sigs）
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

    # ================================================================
    # 主循环（对齐 v1）
    # ================================================================

    def run(self):
        """执行 MCTS 搜索（主入口）"""
        self.start_time = time.time()

        # 1. 初始化树（每种子一棵树）
        self.trees = [MCTSTree(str(s.expression)) for s in self.seeds]
        self._evaluate_seeds()

        # 2. 主迭代（v1 对齐）
        for i in range(self.config.n_iterations):
            self.iteration = i

            # 出度感知树选择（AlphaPROBE: 被探索多的树退避）
            outdegrees = [t.root.outdegree for t in self.trees]
            max_od = max(outdegrees) if outdegrees else 1
            weights = [max_od - od + 1 for od in outdegrees]  # 低出度→高权重
            tree = self._rng.choices(self.trees, weights=weights, k=1)[0]

            # Step 1: Selection（parent_visits 由 tree.select 内部用 node.visit_count）
            leaf = tree.select(self.selection)

            # Step 2: Expansion（v1: select 后直接 expand，不评估 leaf）
            children = tree.expand(
                leaf,
                action_config=self.action_config,
                n_branches=self.config.n_branches,
                max_depth=self.config.max_depth,
                cm=self.cm,                 # 分级约束（统一 ConstraintManager 入口）
                subtree_monitor=self.monitor,
                best_pool=self.best_tracker.top(),
                enable_graft=self.config.enable_graft,
                rng=self._rng,
            )

            # Step 3: Evaluation + Backprop（逐 child，v1 对齐）
            for child in children:
                score = self._evaluate_node(child)          # 评估（含缓存+折扣）
                tree.backpropagate(child, score,
                                   child.train_fitness, child.valid_fitness)
                self.best_tracker.update(child, trees=self.trees)
                if self.monitor is not None:
                    self.monitor.register(child.tree)
                # [P2] 2026-08-25 契约6: 评估后注册 ExpressionRecord
                if self.archive is not None:
                    self._register_to_archive(child)

            # 统计 + 日志 + 早停（v1 对齐）
            self._record_stats()
            if self.config.verbose and (i + 1) % self.config.log_every == 0:
                self._log_progress(i + 1)
            if self._should_early_stop():
                if self.config.verbose:
                    print(f"[MCTS v2] 早停触发 (iter={i + 1})")
                break

        # 最终池验证（如果 validator 注入）
        self._verify_pool()

        self.end_time = time.time()

    # ================================================================
    # 内部方法
    # ================================================================

    def _evaluate_seeds(self):
        """评估所有种子节点，建立初始最优池（v1 对齐：含 backprop + pool + monitor）"""
        for tree in self.trees:
            root = tree.root
            if not root.is_evaluated:
                score = self._evaluate_node(root)
                tree.backpropagate(root, score,
                                   root.train_fitness, root.valid_fitness)
                self.best_tracker.update(root, trees=self.trees)
                if self.monitor is not None:
                    self.monitor.register(root.tree)
                # [P2] 2026-08-25 契约6: 种子评估后也注册
                if self.archive is not None:
                    self._register_to_archive(root)

    # ── [P2] 2026-08-25 契约6 因子归档注册 ──

    def _register_to_archive(self, node: MCTSNode):
        """将节点注册到 ExpressionArchive（契约6）。

        [新增] 2026-08-25 引擎消费契约6：每次评估后自动注册，
        建立实时 DAG 谱系。archive 为 None 时无操作。
        [修复] 2026-08-25 加 try/except 防御：自定义 archive register() 抛异常
        不应中断 MCTS 主循环，archive 是辅助记录不是搜索核心。
        """
        if node.fitness is None or node.fitness < -900:
            return
        try:
            sig = node.signature or _canonicalize_key(node.tree)
            parent_sigs = ()
            if node.parent is not None:
                parent_sig = node.parent.signature or _canonicalize_key(node.parent.tree)
                parent_sigs = (parent_sig,)
            elif node.is_seed:
                # [新增] 2026-08-25 P0-C: 种子节点保留接力谱系（lineage 透传）
                parent_sigs = self._seed_parent_sigs.get(node.expression, ())
            record = ExpressionRecord(
                signature=sig,
                expression=node.expression,
                parent_sigs=parent_sigs,
                edge='mcts_expand',
                depth=node.depth,
                node_count=ast_node_count(node.tree),
                fitness=node.fitness,
                metric=self.metric,
                source='mcts/v2',
                meta={'visits': node.visit_count, 'is_seed': node.is_seed,
                      'outdegree': node.outdegree, 'generation': node.generation},
            )
            self.archive.register(record)
        except Exception:
            pass

    def _evaluate_node(self, node: MCTSNode) -> float:
        """评估单节点（含缓存 + 相似度折扣），返回 score

        数据流: node.tree → evaluator → evaluated → fitness.compute → score
        [修复] 2026-08-07 相似度折扣对齐 v1：在评估内、条件 len(pool)>=10 且 depth>=3。
        """
        sig = node.signature or _canonicalize_key(node.tree)

        # 1. 查缓存
        cached = self._cache.get(sig)
        if self.failure_counter is not None:
            # 三条路径（缓存命中 / 抛异常 / 正常）都必须记 attempt，
            # 否则 failures 可能超过 attempts、失败率失真。
            self.failure_counter.record_attempt()
        if cached is not None:
            node.fitness, node.train_fitness, node.valid_fitness = cached
            return node.fitness

        # 2. 求值
        try:
            evaluated = self.evaluator(node.tree)
            score = self.fitness.compute(evaluated)
        except Exception as e:
            score = -999.0
            # [新增] 2026-10-02 P2-35/E′：此前这里把异常整个吞掉，与「搜索质量
            # 差」表现完全一样。改为分类计数 —— 不改 score、不抛、不阻断。
            if self.failure_counter is not None:
                self.failure_counter.record('eval_exception',
                                            _expr_str(node.tree), exc=e,
                                            engine='mcts/v2')

        # 3. AlphaCFG 相似度折扣（v1 对齐：池≥10 且 深度≥3）
        if (self.config.enable_similarity_discount
                and score > -999
                and len(self.best_tracker.top()) >= 10
                and node.depth >= 3):
            discount = self._compute_similarity_discount(node)
            score = score * discount

        node.fitness = float(score)
        node.train_fitness = float(score)
        node.valid_fitness = -999.0  # 搜索阶段不做切分，由 verify 做

        # 4. 写缓存
        self._cache.put(sig, (node.fitness, node.train_fitness, node.valid_fitness))
        return node.fitness

    # ── 相似度折扣（v1 对齐）──

    def _compute_similarity_discount(self, node: MCTSNode,
                                     alpha: float = 0.5) -> float:
        """AlphaCFG 结构相似度折扣（v1 对齐）

        仅池≥3 才计算；基于子树哈希 Jaccard 相似度；<80% 不扣，≥80% 轻度扣。
        [归位] 2026-08-17 子树哈希度量归位到契约 5（utils/search/diversity.py
        的 StructuralDiversity），行为与旧版 SubtreeHasher 实现完全一致。
        [基础协议] 2026-08-25 优先使用注入的 diversity（契约5），不注入时内部创建。
        """
        pool = self.best_tracker.top()
        if len(pool) < 3:
            return 1.0
        # [基础协议] 2026-08-25 优先用注入的 diversity，回退到内部创建
        if self._diversity is not None:
            div = self._diversity
        else:
            from utils.search.diversity import StructuralDiversity
            div = StructuralDiversity()
        max_sim = 0.0
        for best_node in pool[:5]:  # Top-5 冠军
            try:
                sim = div.similarity(node.tree, best_node.tree)
                max_sim = max(max_sim, sim)
            except Exception:
                continue
        if max_sim < 0.8:
            return 1.0
        discount = 1.0 - alpha * max_sim
        return max(discount, 0.5)

    # ── 去重签名（v1 对齐：跳过等价外层包装）──

    def _structural_signature(self, node: MCTSNode) -> str:
        """提取结构签名：内层调用链（跳过 cs_rank/cs_zscore 等价包装）"""
        import ast as _ast
        hasher = SubtreeHasher()
        _cosmetic_wraps = {'cs_rank', 'cs_zscore', 'cs_scale', 'abs', 'log', 'sign'}
        tree = node.tree.body
        while isinstance(tree, _ast.Call):
            func_name = tree.func.id if isinstance(tree.func, _ast.Name) else ''
            if func_name not in _cosmetic_wraps:
                break
            tree = tree.args[0]
        return hasher.compute_full_tree(tree)

    # ── 统计 / 日志 / 早停（v1 对齐）──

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
        print(f"[MCTS v2] iter={iteration:4d}/{self.config.n_iterations} "
              f"| best={best_f:.4f} | evals={total_evals} "
              f"| nodes={total_nodes} | elapsed={elapsed:.1f}s")
        if best_expr:
            print(f"           best_expr: {best_expr}")

    # ── 池验证 ──

    def _verify_pool(self):
        """候选池 IC 检验（如果 validator 注入）"""
        if self.validator is None:
            return
        if hasattr(self.fitness, 'verify'):
            try:
                for node in self.best_tracker.top():
                    self.fitness.verify(node.tree)
            except Exception:
                pass

    # ================================================================
    # 查询接口（对齐 v1 API，方便迁移）
    # ================================================================

    def best(self) -> Optional[MCTSNode]:
        """返回全局最优节点（对齐 v1 engine.best()）"""
        return self.best_tracker.global_best

    def best_pool(self) -> List[MCTSNode]:
        """返回全局最优池（对齐 v1 best_pool）"""
        return self.best_tracker.top()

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
        """产出契约2 SearchReport（统一输出，供 GP/LLM 接力）

        [新增] 2026-08-13 遵守契约2：best_pool 转 SeedSpec 列表，可直接
        to_seed_spec_file() 落盘。metric 缺省用构造时的 self.metric。
        """
        metric = metric or self.metric
        best_pool = [
            SeedSpec(expression=node.expression,
                     score=node.fitness,
                     metric=metric,
                     source='mcts/v2',
                     meta={'depth': node.depth,
                           'visits': node.visit_count,
                           'is_seed': node.is_seed,
                           'signature': node.signature,
                           # [契约1 §2.9] 谱系快照：跨引擎接力时携带父→子关系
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
            # [新增] 2026-10-02 P2-35/E′ 失败统计随报告出去（纯附加字段，
            #   SearchReport 既有字段语义不变）
            config=dict(dataclasses.asdict(self.config),
                        **({'failure_stats': self.failure_counter.as_dict()}
                           if self.failure_counter is not None else {})),
            engine='mcts/v2',
            metric=metric,
        )
