"""
factor/v6 — 纯评估硬件层（最新架构）
=============================================================================

[新增] 2026-08-17 定位：因子评估硬件的独立入口层，适配最新搜索架构（五契约）。

设计要点：
  - 复用 factor/v5 的稳定硬件（FacEngine / FactorExpression / IndustryFitness），
    不复制，避免「复制独立文件 → 迁不完整」的历史债务循环。
  - 提供统一签名（契约3 两段式）的组装工厂：
      make_evaluator(data)  → evaluator(tree) → 面板（data 闭包）
      make_fitness(...)     → fitness.compute(面板) → float
  - 不含搜索包装器（gp_engine / mcts_engine 留在 v5，已冻结），
    因子探索脚本自己组装 evaluator+fitness，一对多注入任何算法引擎。

用法（一对多注入）：
    >>> from factor.v6 import make_evaluator, make_fitness
    >>> evaluator = make_evaluator(data_dict)          # evaluator(tree) → 面板
    >>> fitness = make_fitness(data_dict, future_ret, returns, top_n=3)

    >>> from utils.gp.v51 import GPEngineV51
    >>> gp = GPEngineV51(evaluator=evaluator, fitness=fitness, ...)

    >>> from utils.mcts.v2 import MCTSEngineV2
    >>> mcts = MCTSEngineV2(evaluator=evaluator, fitness=fitness, ...)
"""

from factor.v5.engine import FacEngine
from factor.v5.expression import FactorExpression, _ExpressionFromAST
from factor.v5.industry_fitness import IndustryFitness, FitnessCalculator
from .hardware import make_evaluator, make_fitness

__all__ = [
    'FacEngine', 'FactorExpression', '_ExpressionFromAST',
    'IndustryFitness', 'FitnessCalculator',
    'make_evaluator', 'make_fitness',
]
