"""
utils/search/orchestrator.py — 接力编排器（契约1/2 的消费方）
=============================================================================
[新增] 2026-08-17 实现「GP ↔ MCTS 互喂种子」的编排循环。
[重构] 2026-08-25 P1: 改为引擎无关模式，通过 SearchEngine Protocol
  统一接入任意引擎，消除 _run_gp/_run_mcts 硬编码分支。
[清理] 2026-08-25 删除旧 API (gp_kwargs/mcts_kwargs/order) 兼容层。
  v2 未进入生产，只保留 engines 新 API。
[新增] 2026-08-25 P0-C: 共享 archive 实例 + lineage 透传。
  - relay(archive=...) 创建/接收共享 ExpressionArchive，注入所有引擎
  - 每阶段结束后把冠军池注册到共享因子库（带 lineage 谱系）
  - RelayResult.archive 暴露最终因子库

定位：
  - 这是「编排层」，不是新契约。它消费契约1（SeedSpec）与契约2（SearchReport），
    把上一引擎的 best_pool 转成下一引擎的 seeds。
  - 引擎无关：只依赖 SearchEngine Protocol + SeedSpec/SearchReport 的边界格式，
    具体引擎延迟 import（保证 utils/search 包本身保持纯格式层，不硬依赖 gp/mcts）。

设计要点：
  - 共享 evaluator + fitness 注入所有引擎（一对多，呼应 factor/v61）。
  - 每轮新建引擎实例（seeds 变了，且保证各轮独立）。
  - best_pool → top_k 截断 → 表达式去重 → 作为下一轮 seeds。
  - 跨 metric 安全：种子接力传的是表达式，下一引擎自动重估（符合 §2.6），
    编排器不直接复用旧 score 做决策。

用法示例:
    >>> from utils.gp.v53 import GPEngineV53
    >>> from utils.mcts.v3 import MCTSEngineV3
    >>> from utils.search.orchestrator import relay, EngineSpec
    >>>
    >>> result = relay(
    ...     evaluator=evaluator, fitness=fitness, metric='sharpe_top_n3',
    ...     engines=[
    ...         EngineSpec(cls=GPEngineV53, kwargs={'evo_config': cfg}),
    ...         EngineSpec(cls=MCTSEngineV3, kwargs={'action_config': acfg}),
    ...     ],
    ...     rounds=2, top_k=20,
    ... )
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type

from .seed_spec import SeedSpec
from .report import SearchReport


# ============================================================
# 引擎规格
# ============================================================

@dataclass
class EngineSpec:
    """单个引擎阶段的规格说明。

    cls 实现 SearchEngine Protocol，kwargs 不含 evaluator/fitness/seeds/metric
    （编排器统一注入）。
    """
    cls: Type                    # 实现 SearchEngine Protocol 的引擎类
    kwargs: Dict[str, Any] = field(default_factory=dict)
    name: str = ''               # 引擎名（用于报告，缺省取 cls.__name__）


# ============================================================
# 结果容器
# ============================================================

@dataclass
class StageResult:
    """单个接力阶段的产出。"""
    engine: str                          # 引擎名
    report: SearchReport                 # 该阶段完整报告
    best_pool: List[SeedSpec]            # 截断去重后的冠军池（传给下一阶段）


@dataclass
class RelayResult:
    """接力编排的完整产出。"""
    history: List[StageResult] = field(default_factory=list)
    final_pool: List[SeedSpec] = field(default_factory=list)
    total_evaluations: int = 0
    total_elapsed: float = 0.0
    # [新增] 2026-08-25 P0-C: 共享因子库（契约6 ExpressionArchive）
    archive: Optional[Any] = None

    def summary(self) -> str:
        """人类可读的接力摘要。"""
        lines = ['=== 接力编排摘要 ===']
        for i, st in enumerate(self.history, 1):
            top = st.best_pool[0] if st.best_pool else None
            top_str = f'{top.score:.4f}' if top and top.score is not None else 'n/a'
            lines.append(
                f'[{i}] {st.engine:<10} 池={len(st.best_pool):<4} '
                f'评估={st.report.evaluations:<7} 冠军={top_str}'
            )
        if self.archive is not None:
            lines.append(f'共享因子库={len(self.archive)} 条')
        lines.append(f'总计评估={self.total_evaluations}  耗时={self.total_elapsed:.1f}s')
        return '\n'.join(lines)


# ============================================================
# 内部工具
# ============================================================

def _dedup_top(pool: List[SeedSpec], top_k: int) -> List[SeedSpec]:
    """按 expression 去重（保留首次出现的最高分），再取 top_k。

    去重理由：GP 的 best_pool 可能含大量结构近似的个体，全喂给下一引擎会
    拖慢评估且稀释多样性。按 expression 字符串去重是保守做法（不误删等价但
    字面不同的表达式，等价性归引擎内部的结构签名去重处理）。
    """
    seen = {}
    for s in pool:
        key = str(s.expression)
        if key not in seen:
            seen[key] = s
    unique = list(seen.values())
    # 稳定排序：有分的按分降序，无分的排后
    unique.sort(key=lambda s: (s.score is not None, s.score or 0.0), reverse=True)
    return unique[:top_k]


def _run_engine(engine_spec: EngineSpec, evaluator, fitness,
                metric: str, seeds: List[SeedSpec],
                archive=None) -> SearchReport:
    """通用引擎执行器（引擎无关）。

    任何实现 SearchEngine Protocol 的引擎都通过此函数执行。
    [新增] 2026-08-25 P0-C: 注入共享 archive（契约6），所有引擎共用同一因子库。
    kwargs 里的 archive 被忽略（archive 由 relay 统一注入，保证共享语义）。
    """
    kwargs = dict(engine_spec.kwargs)
    kwargs.pop('archive', None)
    engine = engine_spec.cls(
        evaluator=evaluator,
        fitness=fitness,
        seeds=seeds,
        metric=metric,
        archive=archive,
        **kwargs,
    )
    engine.run()
    return engine.to_search_report(metric)


def _expr_to_sig(expr: str) -> str:
    """表达式 → 结构签名（v4 canonical_key，与主力引擎注册键同源）。

    [调整] 2026-10-22 C 方案（P2-20 同族缺口清偿）：原取
    `utils.ast.surgery._canonicalize_key`（顶层 surgery **私有名**，v2 谱系
    键形 `(Add:k1|k2)`）——跨包直取私有名 + 与主力引擎（gp/v53、mcts/v3
    的 v4 canonical_key）键形不互通。现改 v4 parse + 同包 keys.canonical_key
    （函数内延迟 import 不变，包纪律不受影响）。
    断代声明：relay 种子签名键形切换（v2 谱系 → v4），与历史 archive 记录
    不互通（进程内运行，无落盘迁移成本）。
    """
    try:
        from utils.ast.v4 import parse_expression
        from .keys import canonical_key
        return canonical_key(parse_expression(expr))
    except Exception:
        return expr  # 非法表达式兜底：用字符串本身


def _normalize_lineage(pool: List[SeedSpec]) -> None:
    """规范化种子 lineage：契约1 单父 parent → 契约6 parent_sigs 签名元组。

    [新增] 2026-08-25 P0-C: 引擎消费 seeds 时直接读 meta.lineage.parent_sigs，
    无需自己转换。原地修改 SeedSpec.meta（编排层职责）。
    """
    for spec in pool:
        meta = spec.meta or {}
        lineage = meta.get('lineage')
        if not isinstance(lineage, dict):
            continue
        if not lineage.get('parent_sigs') and lineage.get('parent'):
            lineage['parent_sigs'] = [_expr_to_sig(str(lineage['parent']))]


def _register_pool_to_archive(archive, pool: List[SeedSpec],
                              source: str, metric: str) -> None:
    """把接力冠军池注册到共享因子库（契约6），保留 lineage 谱系。

    [新增] 2026-08-25 P0-C: 每阶段结束后调用，保证跨引擎冠军池进入
    统一因子库，且 SeedSpec.meta.lineage 的谱系信息被显式记录为 DAG 边。

    兼容两种 lineage 格式：
      - 契约1 §2.9: {'parent': str, 'depth': int, ...}（单父表达式）
      - 契约6:      {'parent_sigs': [sig, ...], 'depth': int}（多父签名）
    """
    from .archive import ExpressionRecord

    for spec in pool:
        meta = spec.meta or {}
        lineage = meta.get('lineage') or {}
        expr = str(spec.expression)

        parent_sigs = tuple(lineage.get('parent_sigs', []))
        if not parent_sigs and lineage.get('parent'):
            parent_sigs = (_expr_to_sig(str(lineage['parent'])),)

        record = ExpressionRecord(
            signature=meta.get('signature') or _expr_to_sig(expr),
            expression=expr,
            parent_sigs=parent_sigs,
            edge='relay_seed',
            depth=lineage.get('depth', 0),
            fitness=spec.score if spec.score is not None else -999.0,
            metric=spec.metric or metric,
            source=source,
            meta={'is_seed': True, 'relay': True},
        )
        archive.register(record)


# ============================================================
# 主入口
# ============================================================

def relay(evaluator, fitness, metric: str = '',
          engines: List[EngineSpec] = None,
          rounds: int = 2,
          top_k: int = 20,
          initial_seeds: Optional[List[SeedSpec]] = None,
          archive=None,
          ) -> RelayResult:
    """接力编排主入口（引擎无关）。

    Args:
        evaluator: evaluator(tree) → 面板（契约3 第一段，data 已闭包）。
        fitness: fitness.compute(面板) → float（契约3 第二段）。
        metric: 评分体系标签（不透明字符串），统一注入所有引擎，
            保证产出的 best_pool 同 metric、score 可比。
        engines: 引擎规格列表。每个 EngineSpec 含引擎类和 kwargs。
            引擎类必须实现 SearchEngine Protocol。
            不含 evaluator/fitness/seeds/metric/archive（编排器统一注入）。
        rounds: 接力阶段数。阶段交替顺序由 engines 循环。
        top_k: 每阶段取前 top_k 个冠军作为下一阶段种子（去重后）。
        initial_seeds: 首阶段的初始种子（可选），不传则首阶段从零开始。
        archive: 共享因子库（契约6 ExpressionArchive，可选）。
            None → 内部创建 InMemoryArchive，所有引擎共用。
            传入 → 使用调用方实例（可跨 relay 调用持久共享）。

    Returns:
        RelayResult（含每阶段历史 + 最终冠军池 + 共享因子库 + 总计统计）。

    Raises:
        ValueError: engines 为空 / rounds<1。
    """
    if rounds < 1:
        raise ValueError(f'rounds 必须 >= 1，收到 {rounds}')
    if not engines:
        raise ValueError('engines 不能为空，至少需要一个引擎规格')

    # [新增] 2026-08-25 P0-C: 共享因子库（None=内部创建，所有引擎共用）
    if archive is None:
        from .archive import InMemoryArchive
        archive = InMemoryArchive()

    current_seeds = list(initial_seeds) if initial_seeds else []
    result = RelayResult(archive=archive)

    for i in range(rounds):
        spec = engines[i % len(engines)]
        report = _run_engine(spec, evaluator, fitness, metric, current_seeds, archive)

        # 截断去重 → 下一阶段种子
        best_pool = _dedup_top(report.best_pool, top_k)
        engine_name = spec.name or spec.cls.__name__
        # [新增] 2026-08-25 P0-C: 冠军池注册到共享因子库（带 lineage 谱系）
        _register_pool_to_archive(archive, best_pool, engine_name, metric)
        # [新增] 2026-08-25 P0-C: 规范化 lineage（parent → parent_sigs），供下一引擎透传
        _normalize_lineage(best_pool)
        result.history.append(StageResult(engine_name, report, best_pool))
        result.total_evaluations += report.evaluations
        result.total_elapsed += report.elapsed_sec
        current_seeds = best_pool

    result.final_pool = current_seeds
    return result
