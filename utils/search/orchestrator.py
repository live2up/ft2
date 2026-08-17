"""
utils/search/orchestrator.py — 接力编排器（契约1/2 的消费方）
=============================================================================
[新增] 2026-08-17 实现「GP ↔ MCTS 互喂种子」的编排循环。

定位：
  - 这是「编排层」，不是新契约。它消费契约1（SeedSpec）与契约2（SearchReport），
    把上一引擎的 best_pool 转成下一引擎的 seeds。
  - 引擎无关：只依赖 SeedSpec/SearchReport 的边界格式，具体引擎延迟 import
    （保证 utils/search 包本身保持纯格式层，不硬依赖 gp/mcts）。

设计要点：
  - 共享 evaluator + fitness 注入所有引擎（一对多，呼应 factor/v6）。
  - 每轮新建引擎实例（seeds 变了，且保证各轮独立）。
  - best_pool → top_k 截断 → 表达式去重 → 作为下一轮 seeds。
  - 跨 metric 安全：种子接力传的是表达式，下一引擎自动重估（符合 §2.6），
    编排器不直接复用旧 score 做决策。

用法示例：
    >>> from factor.v6 import make_evaluator, make_fitness
    >>> from utils.search.orchestrator import relay
    >>> evaluator = make_evaluator(data_dict)
    >>> fitness = make_fitness(data_dict, future_ret, returns, top_n=3)
    >>>
    >>> result = relay(
    ...     evaluator=evaluator, fitness=fitness, metric='sharpe_top_n3',
    ...     gp_kwargs={'evo_config': EvolutionConfig(...)},
    ...     mcts_kwargs={'action_config': ActionConfig(...)},
    ...     rounds=2, top_k=20,
    ... )
    >>> print(result.final_pool)   # 最终冠军池
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .seed_spec import SeedSpec
from .report import SearchReport


# ============================================================
# 结果容器
# ============================================================

@dataclass
class StageResult:
    """单个接力阶段的产出。"""
    engine: str                          # 'gp/v51' | 'mcts/v2'（引擎名）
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


def _run_gp(evaluator, fitness, metric, seeds, gp_kwargs):
    """延迟 import 跑 GP v51，返回 SearchReport。"""
    from utils.gp.v51 import GPEngineV51
    engine = GPEngineV51(
        evaluator=evaluator,
        fitness=fitness,
        seeds=seeds,
        metric=metric,
        **gp_kwargs,
    )
    engine.run()
    return engine.to_search_report(metric)


def _run_mcts(evaluator, fitness, metric, seeds, mcts_kwargs):
    """延迟 import 跑 MCTS v2，返回 SearchReport。"""
    from utils.mcts.v2 import MCTSEngine
    engine = MCTSEngine(
        evaluator=evaluator,
        fitness=fitness,
        seeds=seeds,
        metric=metric,
        **mcts_kwargs,
    )
    engine.run()
    return engine.to_search_report(metric)


# ============================================================
# 主入口
# ============================================================

def relay(evaluator, fitness, metric: str = '',
          gp_kwargs: Optional[Dict[str, Any]] = None,
          mcts_kwargs: Optional[Dict[str, Any]] = None,
          rounds: int = 2,
          top_k: int = 20,
          order: Optional[List[str]] = None,
          initial_seeds: Optional[List[SeedSpec]] = None,
          ) -> RelayResult:
    """GP ↔ MCTS 接力编排主入口。

    Args:
        evaluator: evaluator(tree) → 面板（契约3 第一段，data 已闭包）。
        fitness: fitness.compute(面板) → float（契约3 第二段）。
        metric: 评分体系标签（不透明字符串），统一注入两个引擎，
            保证产出的 best_pool 同 metric、score 可比。
        gp_kwargs: GPEngineV51 的额外构造参数（如 evo_config/tree_config/quick_filter）。
            不含 evaluator/fitness/seeds/metric（编排器统一注入）。
        mcts_kwargs: MCTSEngine 的额外构造参数（必须含 action_config）。
            不含 evaluator/fitness/seeds/metric（编排器统一注入）。
        rounds: 接力阶段数。阶段交替顺序由 order 决定，默认 ['gp','mcts'] 循环。
            例 rounds=2 → GP→MCTS；rounds=3 → GP→MCTS→GP。
        top_k: 每阶段取前 top_k 个冠军作为下一阶段种子（去重后）。
        order: 引擎交替顺序，默认 ['gp', 'mcts']。
        initial_seeds: 首阶段的初始种子（可选），不传则首阶段从零开始。

    Returns:
        RelayResult（含每阶段历史 + 最终冠军池 + 总计统计）。

    Raises:
        ValueError: mcts_kwargs 缺 action_config / order 非法 / rounds<1。
    """
    if rounds < 1:
        raise ValueError(f'rounds 必须 >= 1，收到 {rounds}')
    order = order or ['gp', 'mcts']
    if not order or any(e not in ('gp', 'mcts') for e in order):
        raise ValueError(f'order 只能含 "gp"/"mcts"，收到 {order}')
    if 'action_config' not in (mcts_kwargs or {}):
        raise ValueError('mcts_kwargs 必须包含 action_config（MCTS v2 必需参数）')

    gp_kwargs = dict(gp_kwargs or {})
    mcts_kwargs = dict(mcts_kwargs or {})

    current_seeds = list(initial_seeds) if initial_seeds else []
    result = RelayResult()

    for i in range(rounds):
        engine_name = order[i % len(order)]
        if engine_name == 'gp':
            report = _run_gp(evaluator, fitness, metric, current_seeds, gp_kwargs)
        else:
            report = _run_mcts(evaluator, fitness, metric, current_seeds, mcts_kwargs)

        # 截断去重 → 下一阶段种子
        best_pool = _dedup_top(report.best_pool, top_k)
        result.history.append(StageResult(engine_name, report, best_pool))
        result.total_evaluations += report.evaluations
        result.total_elapsed += report.elapsed_sec
        current_seeds = best_pool

    result.final_pool = current_seeds
    return result
