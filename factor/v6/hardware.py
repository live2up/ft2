"""
factor/v6/hardware.py — 评估硬件组装工厂
=============================================================================

[新增] 2026-08-17 factor/v6 是「纯评估硬件层」的最新架构版本：
  - 复用 factor/v5 的稳定硬件实现（FacEngine / FactorExpression /
    _ExpressionFromAST / IndustryFitness），不复制。
  - 提供统一签名（契约3 两段式）的组装工厂：
      make_evaluator(data)  → evaluator(tree) → 面板（data 闭包）
      make_fitness(...)     → fitness.compute(面板) → float
  - 一对多注入：同一个 evaluator+fitness 可注入任何算法引擎（gp v51 / mcts v2）。

与 factor/v5 的关系：
  - v5 是评估硬件实现库（含历史搜索包装器 gp_engine/mcts_engine，已冻结）
  - v6 是适配最新架构（五契约/两段式/一对多）的独立入口层
"""

from factor.v5.expression import _ExpressionFromAST
from factor.v5.industry_fitness import IndustryFitness


def make_evaluator(data):
    """evaluator(tree) → 因子面板 (T, N)，data 闭包，统一契约3 签名。

    Args:
        data: {变量名: ndarray} 字典，如 {'CLOSE': ..., 'OPEN': ...}。
            由调用方闭包，引擎不再持有 data。

    Returns:
        callable(tree) → ndarray，可直接注入 gp v51 / mcts v2 的 evaluator 参数。
    """
    def evaluator(tree):
        return _ExpressionFromAST(tree).evaluate(data)
    return evaluator


def make_fitness(data, future_returns, returns=None, cost_rate=0.0,
                 scheduler=None, allocator=None, top_n=3, min_hr=0.5,
                 min_yearly=0.5, icir_threshold=0.15):
    """fitness.compute(面板) → float，两段式第二段（契约3 FitnessSpec）。

    返回 IndustryFitness 实例，其 compute(factor_values) 已是契约3 标准形态。
    参数语义与 factor/v5/industry_fitness.py 的 IndustryFitness 完全一致。
    """
    return IndustryFitness(
        data, future_returns, returns=returns, cost_rate=cost_rate,
        scheduler=scheduler, allocator=allocator, top_n=top_n,
        min_hr=min_hr, min_yearly=min_yearly, icir_threshold=icir_threshold)
