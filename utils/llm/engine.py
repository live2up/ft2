"""
utils/llm/engine.py — LLMEngine：L5 自治研究员（SearchEngine 协议实现）
=============================================================================
[新增] 2026-08-28 依据《规范架构》契约4 + SearchEngine 协议实现 LLM 内核。

定位：
  LLM 是"第四种内核"——消费种子（goal/seeds）→ 产出 AST DSL 表达式
  → 评估管道验证 → 记忆反馈 → 再生成。与 GP v51 / MCTS v2 平级，
  通过 SeedSpecFile 单向接力，零代码耦合。

核心闭环（WorkBuddy 模式，方向规划内嵌在 prompt 里）：
  for round in 1..max_rounds:
    1. memory.read(archive)            → 成功/失败模式
    2. build prompt(goal, memory, avoid) → LLM 自主决定方向
    3. provider.call()                 → 生成 N 个表达式
    4. parse + ConstraintManager 过滤
    5. evaluator(tree) + fitness.compute(panel)  → 分数（v6 硬件）
    6. archive.register(ExpressionRecord, source='llm')
  → to_search_report(metric) → best_pool 落盘供 GP/MCTS 接力

实现 SearchEngine 协议：run() / to_search_report() / best() / top(k)。
构造参数遵循 5 类分组（评估管道 / 搜索空间 / 可替换策略 / 状态管理器 / 运行参数）。
"""

import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from utils.ast.signature import SubtreeHasher
# [调整] 2026-10-07 波一迁移：utils.ast.v2 → v3。
#   改名：ast_depth→tree_depth、ast_node_count→tree_node_count；
#   口径修正：v2 的 ast_* 会自动剥 ast.Expression 包装（tree.body），
#   v3 的 tree_* 不剥 ⇒ 传 tree.body 保持原深度/节点数口径（少算会 +1）。
from utils.ast.v3 import parse_expression, tree_depth, tree_node_count
from utils.search.archive import ExpressionArchive, ExpressionRecord, InMemoryArchive
from utils.search.llm_interface import LLMProvider, FeedbackSpec, ALIVE, DEAD
from utils.search.report import SearchReport
from utils.search.seed_spec import SeedSpec

from .generator import LLMGenerator
from .memory import LLMMemory


@dataclass
class _Individual:
    """引擎产出个体的最小接口实现（满足 IndividualLike：expression/fitness/depth）。"""
    expression: str
    fitness: float
    depth: int


class LLMEngine:
    """LLM 自治因子探索内核（L5）。

    Args:
        evaluator: 契约3 求值器 callable(tree) -> ndarray(T,N)。
            用 factor.v6.make_evaluator(data) 构造（llm 绑 ast v3，
            故配 v3 后端的维护层）。[状态] 本模块**已暂停开发**（2026-10-21，
            无实际对接方），暂不接 ast v4 / factor-v61 主力栈；重启时再换代。
        fitness: 契约3 适应度 callable.compute(panel) -> float。
            用 factor.v6.IndustryFitness(...) 构造。
        provider: 契约4 LLMProvider 实现（utils.llm.provider.make_provider）。
        goal: 人给的高层目标（自然语言方向描述，如「探索动量类因子」）。
        metric: 评分体系标签（不透明字符串，进指纹与归档）。
        seeds: 可选初始种子（List[SeedSpec]），冷启动/接力用。
        archive: 可选契约6 归档库（None=内部创建 InMemoryArchive）。
        constraint_manager: 可选语法约束（utils.ast.constraints.default_manager）。
        max_rounds: 迭代轮数（预算上限）。
        n_per_round: 每轮生成表达式数。
        temperature: LLM 采样温度。
        top_n_keep: best_pool 保留条数。
        source: 归档来源标签（默认 'llm'）。
    """

    def __init__(self,
                 evaluator,
                 fitness,
                 provider: LLMProvider,
                 goal: str = '',
                 metric: str = 'sharpe_top3',
                 seeds: Optional[List[SeedSpec]] = None,
                 archive: Optional[ExpressionArchive] = None,
                 constraint_manager=None,
                 max_rounds: int = 3,
                 n_per_round: int = 10,
                 temperature: float = 0.8,
                 top_n_keep: int = 10,
                 source: str = 'llm'):
        # 1. 评估管道（契约3）
        if evaluator is None or fitness is None:
            raise ValueError('LLMEngine 需要 evaluator + fitness（契约3 评估管道）')
        self.evaluator = evaluator
        self.fitness = fitness

        # 2. 搜索空间（LLM 专属：prompt + DSL，无 tree_config/action_config）
        self._generator = LLMGenerator(provider)

        # 3. 可替换策略
        self.constraint_manager = constraint_manager

        # 4. 状态管理器
        self.archive = archive if archive is not None else InMemoryArchive()
        self._memory = LLMMemory(self.archive, metric=metric, source=source)
        self._hasher = SubtreeHasher()

        # 5. 运行参数
        self.goal = goal
        self.metric = metric
        self.seeds = list(seeds) if seeds else []
        self.max_rounds = max_rounds
        self.n_per_round = n_per_round
        self.temperature = temperature
        self.top_n_keep = top_n_keep
        self.source = source

        # 运行状态
        self._evaluations = 0
        self._elapsed = 0.0
        self._avoid: set = set()

    # ════════════════════════════════════════════════════════
    # 解析 / 约束 / 评估 / 归档
    # ════════════════════════════════════════════════════════

    def _parse(self, expr_str: str):
        """字符串 → ast.Expression tree；非法返回 None。"""
        try:
            return parse_expression(expr_str)
        except Exception:
            # [修复] 2026-08-28 LLM 输出的非法表达式（语法/安全违规）静默跳过，
            # 不因单条坏表达式中断整轮探索。
            return None

    def _passes_constraint(self, tree) -> bool:
        """约束过滤：未注入约束管理器时放行，注入时按级别 check。"""
        if self.constraint_manager is None:
            return True
        try:
            ok, _ = self.constraint_manager.check(tree)
            return ok
        except Exception:
            return False

    def _evaluate(self, tree) -> float:
        """评估：evaluator(tree) → 面板 → fitness.compute → 分数。异常判 -999。"""
        try:
            panel = self.evaluator(tree)
            score = self.fitness.compute(panel)
            return float(score)
        except Exception:
            return -999.0

    def _register(self, expr_str: str, tree, score: float) -> None:
        """评估结果注册到契约6 Archive（带结构签名 + 复杂度）。"""
        record = ExpressionRecord(
            signature=self._hasher.compute_full_tree(tree),
            expression=expr_str,
            parent_sigs=(),
            edge='generate',
            depth=int(tree_depth(tree.body)),
            node_count=int(tree_node_count(tree.body)),
            fitness=score,
            metric=self.metric,
            source=self.source,
            meta={'round': self._current_round, 'goal': self.goal},
        )
        self.archive.register(record)

    def _evaluate_seeds(self, seeds: List[SeedSpec]) -> None:
        """预热：外部传入的种子直接评估入库（跨内核接力）。"""
        for spec in seeds:
            expr_str = str(spec.expression)
            if expr_str in self._avoid:
                continue
            tree = self._parse(expr_str)
            if tree is None or not self._passes_constraint(tree):
                continue
            score = self._evaluate(tree)
            self._register(expr_str, tree, score)
            self._avoid.add(expr_str)
            self._evaluations += 1

    # ════════════════════════════════════════════════════════
    # SearchEngine 协议
    # ════════════════════════════════════════════════════════

    def run(self) -> None:
        """执行主循环：goal 冷启动 → 多轮「生成→评估→记忆反馈」闭环。"""
        t0 = time.time()
        self._current_round = 0

        # 预热：接力种子（如果有）
        self._evaluate_seeds(self.seeds)

        for round_id in range(1, self.max_rounds + 1):
            self._current_round = round_id

            # 1. 读记忆（成功 + 失败模式）
            survivors, failures = self._memory.snapshot()
            # 2. 构建 prompt（方向规划内嵌：goal + 记忆 + avoid）
            if survivors or failures:
                exprs = self._generator.generate_with_feedback(
                    self.goal,
                    survivors=self._to_feedback(survivors, ALIVE),
                    failures=self._to_feedback(failures, DEAD),
                    round_id=round_id,
                    n=self.n_per_round,
                    avoid=sorted(self._avoid),
                    temperature=self.temperature,
                )
            else:
                exprs = self._generator.generate(
                    self.goal, n=self.n_per_round,
                    context=self._memory.context_string(),
                    avoid=sorted(self._avoid),
                    temperature=self.temperature,
                )

            # 3~6. 解析 → 约束过滤 → 评估 → 归档
            for expr_str in exprs:
                if expr_str in self._avoid:
                    continue
                tree = self._parse(expr_str)
                if tree is None or not self._passes_constraint(tree):
                    continue
                score = self._evaluate(tree)
                self._register(expr_str, tree, score)
                self._avoid.add(expr_str)
                self._evaluations += 1

        self._elapsed = time.time() - t0

    @staticmethod
    def _to_feedback(records: List[ExpressionRecord],
                     status: str) -> List[FeedbackSpec]:
        """ExpressionRecord 列表 → FeedbackSpec 列表（契约4 反馈格式）。"""
        out = []
        for r in records:
            score = r.fitness if r.fitness > -999 else None
            out.append(FeedbackSpec(
                expression=r.expression,
                score=score,
                metric=r.metric,
                reason=r.edge,
                status=status,
            ))
        return out

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 SearchReport（best_pool 供 GP/MCTS 接力）。"""
        metric = metric or self.metric
        best_records = self.archive.top_k(self.top_n_keep, metric=metric)
        best_pool = [r.to_seed_spec() for r in best_records]
        return SearchReport(
            best_pool=best_pool,
            evaluations=self._evaluations,
            elapsed_sec=self._elapsed,
            config={
                'goal': self.goal,
                'max_rounds': self.max_rounds,
                'n_per_round': self.n_per_round,
                'temperature': self.temperature,
                'top_n_keep': self.top_n_keep,
                'n_archived': len(self.archive),
            },
            engine='llm',
            metric=metric,
        )

    def best(self) -> Optional[_Individual]:
        """返回全局最优个体。"""
        recs = self.archive.top_k(1, metric=self.metric)
        if not recs:
            return None
        r = recs[0]
        return _Individual(expression=r.expression,
                           fitness=r.fitness, depth=r.depth)

    def top(self, k: int = 5) -> List[_Individual]:
        """返回前 k 个个体。"""
        return [
            _Individual(expression=r.expression, fitness=r.fitness, depth=r.depth)
            for r in self.archive.top_k(k, metric=self.metric)
        ]
