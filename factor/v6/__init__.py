"""
factor/v6 — 纯评估硬件层（最新架构，独立于 factor/v5）
=============================================================================

[独立] 2026-08-17 定位：因子评估硬件的独立实现层，适配最新搜索架构（五契约）。

设计要点：
  - 独立拥有评估硬件实现（engine.py / expression.py / fitness.py），
    不跨 factor.v5 引用，只依赖 core + utils.ast.v2（只读共享底层）。
  - 契约3 两段式：evaluator(tree)→面板 + fitness.compute(面板)→float。
    make_evaluator(data) 闭包 data 生成 evaluator；fitness 直接实例化
    （IndustryFitness 等），无需工厂。
  - 不含搜索包装器（gp_engine / mcts_engine 留在 v5，已冻结），
    因子探索脚本自己组装 evaluator+fitness，一对多注入任何算法引擎。

用法（一对多注入）：
    >>> from factor.v6 import make_evaluator, IndustryFitness
    >>> evaluator = make_evaluator(data_dict)                  # evaluator(tree) → 面板
    >>> fitness = IndustryFitness(future_ret, returns, top_n=3)  # compute(面板) → float

    >>> from utils.gp.v51 import GPEngineV51
    >>> gp = GPEngineV51(evaluator=evaluator, fitness=fitness, ...)

    >>> from utils.mcts.v2 import MCTSEngine
    >>> mcts = MCTSEngine(evaluator=evaluator, fitness=fitness, ...)
"""

from .engine import FacEngine
from .expression import FactorExpression
from .fitness import IndustryFitness, FitnessCalculator
# [新增] 2026-10-08 gpv53 波二：面向 ast v4 IR 的 evaluator 入口（纯新增，
#   与 v3 路径的 make_evaluator 并存；见 hardware.py 的说明）。
from .hardware import make_evaluator, make_evaluator_ir

# [删除] 2026-09-30 _ExpressionFromAST 移出导出（改 AstExpression.from_tree）
__all__ = [
    'FacEngine', 'FactorExpression',
    'IndustryFitness', 'FitnessCalculator',
    'make_evaluator', 'make_evaluator_ir',
]
