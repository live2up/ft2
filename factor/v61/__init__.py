"""
factor/v61 — 纯评估硬件层（AST v4 原生，主力栈配套）
=============================================================================
[新增] 2026-10-21 建立 `factor/v61`，服务 GP 主力栈 gp/v53 + MCTS 主力栈 mcts/v3。

── 定位 ─────────────────────────────────────────────────────────────────────
  · **AST v4 原生**（v4 是 AST 主力版；v3 已转维护、不再接收新消费端）
  · **纯评估硬件层**：不含搜索包装器，引擎零 factor 依赖，一对多注入
  · 契约3 两段式：`evaluator(tree: v4 IR Node) → 面板` + `fitness.compute(面板) → float`

── 为什么是 v61（次版本）而非 v7（主版本）────────────────────────────────────
  按版本号语义（表示换代 ⇒ 主版本号；能力/口径演进 ⇒ 次版本号）：
  v6 的**表示**（ast v3 → ast v4）对 factor 层而言只是"求值后端换代"，
  factor 层对外契约（evaluator→面板 / fitness→float / FacEngine 三模式）未变，
  故走次版本 v61，v6 转维护保留（服务 gp/v52b / mcts/v2 维护版既有调用）。

── 与 v6 的分工 ─────────────────────────────────────────────────────────────
  | 维度        | v6（转维护）              | v61（主线）                |
  |-------------|---------------------------|---------------------------|
  | AST 后端    | v3（维护版）               | **v4（主力版）**           |
  | evaluator   | make_evaluator(v3 树)     | **make_evaluator(v4 IR)**  |
  | 表达式门面  | FactorExpression(v3)      | **FactorExpression(v4)**   |
  | 回测/适应度 | FacEngine / IndustryFitness（零 AST 依赖，两层各自独立副本） |
  | 服务引擎    | gp/v52b、mcts/v2（维护版）| **gp/v53、mcts/v3（主力）** |

── 用法 ─────────────────────────────────────────────────────────────────────
  from factor.v61 import make_evaluator, IndustryFitness, FacEngine, FactorExpression

  evaluator = make_evaluator(data_dict)             # evaluator(v4 IR Node) → 面板
  fitness = IndustryFitness(future_returns, returns, top_n=3)
  analyzer = FacEngine.backtest(panel, assets, mode='fast', top_n=3, rebalance='W')

  from utils.gp.v53 import GPEngineV53
  gp = GPEngineV53(evaluator=evaluator, fitness=fitness, ...)
"""

from .engine import FacEngine
from .expression import FactorExpression
from .fitness import IndustryFitness, FitnessCalculator
from .hardware import make_evaluator

__all__ = [
    'FacEngine', 'FactorExpression',
    'IndustryFitness', 'FitnessCalculator',
    'make_evaluator',
]
