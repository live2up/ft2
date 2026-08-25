"""
utils/search/orchestrator.py — 接力编排器（契约1/2 的消费方）
=============================================================================
[新增] 2026-08-17 实现「GP ↔ MCTS 互喂种子」的编排循环。
[重构] 2026-08-25 P1: 改为引擎无关模式，通过 SearchEngine Protocol
  统一接入任意引擎，消除 _run_gp/_run_mcts 硬编码分支。

定位：
  - 这是「编排层」，不是新契约。它消费契约1（SeedSpec）与契约2（SearchReport），
    把上一引擎的 best_pool 转成下一引擎的 seeds。
  - 引擎无关：只依赖 SearchEngine Protocol + SeedSpec/SearchReport 的边界格式，
    具体引擎延迟 import（保证 utils/search 包本身保持纯格式层，不硬依赖 gp/mcts）。

设计要点：
  - 共享 evaluator + fitness 注入所有引擎（一对多，呼应 factor/v6）。
  - 每轮新建引擎实例（seeds 变了，且保证各轮独立）。
  - best_pool → top_k 截断 → 表达式去重 → 作为下一轮 seeds。
  - 跨 metric 安全：种子接力传的是表达式，下一引擎自动重估（符合 §2.6），
    编排器不直接复用旧 score 做决策。

[重构] 2026-08-25 新 API:
  engines: List[EngineSpec] — 每个阶段一个引擎规格（类+kwargs）
  旧 API (gp_kwargs/mcts_kwargs/order) 保留向后兼容，内部转换为新格式。

用法示例（新 API）:
    >>> from utils.gp.v51 import GPEngineV51
    >>> from utils.mcts.v2 import MCTSEngine
    >>> from utils.search.orchestrator import relay, EngineSpec
    >>>
    >>> result = relay(
    ...     evaluator=evaluator, fitness=fitness, metric='sharpe_top_n3',
    ...     engines=[
    ...         EngineSpec(cls=GPEngineV51, kwargs={'evo_config': cfg}),
    ...         EngineSpec(cls=MCTSEngine, kwargs={'action_config': acfg}),
    ...     ],
    ...     rounds=2, top_k=20,
    ... )

用法示例（旧 API，向后兼容）:
    >>> result = relay(
    ...     evaluator=evaluator, fitness=fitness, metric='sharpe_top_n3',
    ...     gp_kwargs={'evo_config': cfg},
    ...     mcts_kwargs={'action_config': acfg},
    ...     rounds=2, top_k=20,
    ... )
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type

from .seed_spec import SeedSpec
from .report import SearchReport


# ============================================================
# 引擎规格（新 API）
# ============================================================

@dataclass
class EngineSpec:
    """单个引擎阶段的规格说明。

    [新增] 2026-08-25 P1: 引擎无关编排的基石。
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
                metric: str, seeds: List[SeedSpec]) -> SearchReport:
    """通用引擎执行器（引擎无关）。

    [新增] 2026-08-25 P1: 替代 _run_gp/_run_mcts 硬编码分支。
    任何实现 SearchEngine Protocol 的引擎都通过此函数执行。
    """
    engine = engine_spec.cls(
        evaluator=evaluator,
        fitness=fitness,
        seeds=seeds,
        metric=metric,
        **engine_spec.kwargs,
    )
    engine.run()
    return engine.to_search_report(metric)


def _legacy_to_specs(gp_kwargs, mcts_kwargs, order) -> List[EngineSpec]:
    """旧 API (gp_kwargs/mcts_kwargs/order) → 新 API (List[EngineSpec])

    [新增] 2026-08-25 P1: 向后兼容层，旧调用方零改动。
    """
    from utils.gp.v51 import GPEngineV51
    from utils.mcts.v2 import MCTSEngine

    specs = []
    for name in order:
        if name == 'gp':
            specs.append(EngineSpec(cls=GPEngineV51, kwargs=dict(gp_kwargs or {}),
                                    name='gp/v51'))
        elif name == 'mcts':
            specs.append(EngineSpec(cls=MCTSEngine, kwargs=dict(mcts_kwargs or {}),
                                    name='mcts/v2'))
    return specs


# ============================================================
# 主入口
# ============================================================

def relay(evaluator, fitness, metric: str = '',
          # ── 新 API ──
          engines: Optional[List[EngineSpec]] = None,
          # ── 旧 API（向后兼容，engines 优先）──
          gp_kwargs: Optional[Dict[str, Any]] = None,
          mcts_kwargs: Optional[Dict[str, Any]] = None,
          order: Optional[List[str]] = None,
          # ── 公共参数 ──
          rounds: int = 2,
          top_k: int = 20,
          initial_seeds: Optional[List[SeedSpec]] = None,
          ) -> RelayResult:
    """接力编排主入口（引擎无关）。

    [重构] 2026-08-25 P1: 新增 engines 参数，支持任意 SearchEngine 实现。
    旧 API (gp_kwargs/mcts_kwargs/order) 保留向后兼容。

    Args:
        evaluator: evaluator(tree) → 面板（契约3 第一段，data 已闭包）。
        fitness: fitness.compute(面板) → float（契约3 第二段）。
        metric: 评分体系标签（不透明字符串），统一注入所有引擎，
            保证产出的 best_pool 同 metric、score 可比。
        engines: 引擎规格列表（新 API）。每个 EngineSpec 含引擎类和 kwargs。
            引擎类必须实现 SearchEngine Protocol。
            不含 evaluator/fitness/seeds/metric（编排器统一注入）。
        gp_kwargs: GPEngineV51 的额外构造参数（旧 API，向后兼容）。
        mcts_kwargs: MCTSEngine 的额外构造参数（旧 API，向后兼容）。
        order: 引擎交替顺序（旧 API），默认 ['gp', 'mcts']。
        rounds: 接力阶段数。阶段交替顺序由 engines/order 循环。
        top_k: 每阶段取前 top_k 个冠军作为下一阶段种子（去重后）。
        initial_seeds: 首阶段的初始种子（可选），不传则首阶段从零开始。

    Returns:
        RelayResult（含每阶段历史 + 最终冠军池 + 总计统计）。

    Raises:
        ValueError: 参数冲突 / rounds<1 / 旧 API mcts_kwargs 缺 action_config。
    """
    if rounds < 1:
        raise ValueError(f'rounds 必须 >= 1，收到 {rounds}')

    # ── 引擎规格解析：新 API 优先，旧 API 兜底 ──
    if engines is not None:
        engine_specs = engines
    else:
        # 旧 API 兼容
        order = order or ['gp', 'mcts']
        if not order or any(e not in ('gp', 'mcts') for e in order):
            raise ValueError(f'order 只能含 "gp"/"mcts"，收到 {order}')
        if 'action_config' not in (mcts_kwargs or {}):
            raise ValueError('mcts_kwargs 必须包含 action_config（MCTS v2 必需参数）')
        engine_specs = _legacy_to_specs(gp_kwargs, mcts_kwargs, order)

    if not engine_specs:
        raise ValueError('至少需要一个引擎规格（engines 或 gp_kwargs/mcts_kwargs）')

    current_seeds = list(initial_seeds) if initial_seeds else []
    result = RelayResult()

    for i in range(rounds):
        spec = engine_specs[i % len(engine_specs)]
        report = _run_engine(spec, evaluator, fitness, metric, current_seeds)

        # 截断去重 → 下一阶段种子
        best_pool = _dedup_top(report.best_pool, top_k)
        engine_name = spec.name or spec.cls.__name__
        result.history.append(StageResult(engine_name, report, best_pool))
        result.total_evaluations += report.evaluations
        result.total_elapsed += report.elapsed_sec
        current_seeds = best_pool

    result.final_pool = current_seeds
    return result
