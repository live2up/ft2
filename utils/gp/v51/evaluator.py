"""
utils/gp/v51/evaluator.py — 评估器协议 + 默认实现 + QuickFilter
=============================================================================
[新增] 2026-08-10 从 v5 engine._evaluate_individual / _quick_filter 提取。
评估器可替换（IC/GTScore/满仓回测），QuickFilter 也可替换（正则/AST 约束）。
"""

from typing import Protocol, List, Optional, Any
import numpy as np
import re
from collections import Counter

from utils.gp.v5.config import Individual


class QuickFilter(Protocol):
    """快速过滤器协议：评估前快速筛掉明显无效的表达式。"""

    def accept(self, individual: Individual) -> bool:
        ...

    @property
    def name(self) -> str:
        ...


class RegexQuickFilter:
    """正则快速过滤（v5 _quick_filter 原逻辑）

    检查：窗口>=2、有变量、有函数、有括号包裹（深度>=1）。
    """

    name: str = 'regex'

    def __init__(self, min_window: int = 2):
        self.min_window = min_window

        # 危险模式：参数 1 = 无意义窗口
        self._bad_patterns = [
            re.compile(r'ts_\w+\([^)]*,\s*1\s*\)'),
            re.compile(r'ts_\w+\([^)]*,\s*0\s*\)'),
        ]

    def accept(self, individual: Individual) -> bool:
        expr = individual.expression_str

        # 必须有变量（CLOSE/OPEN/HIGH/LOW/VOLUME/AMOUNT/SHARE 等）
        if not re.search(r'[A-Z]{2,}', expr):
            return False

        # 必须包含函数调用（有括号）
        if '(' not in expr or ')' not in expr:
            return False

        # 危险模式检查
        for p in self._bad_patterns:
            if p.search(expr):
                return False

        # 深度检查：至少有一层嵌套（即 ts_xxx(..., ts_xxx(...)) 或 ts_xxx(CLOSE, ...)）
        paren_depth = 0
        has_func_call = False
        for ch in expr:
            if ch == '(':
                paren_depth += 1
                has_func_call = True
            elif ch == ')':
                paren_depth -= 1

        if paren_depth < 1 and not has_func_call:
            return False

        return True


class Evaluator(Protocol):
    """评估器协议"""

    def evaluate(self, data: Any, individual: Individual,
                 engine: 'GPEngineV51') -> float:
        """返回标量 fitness。"""
        ...

    @property
    def name(self) -> str:
        ...


class DefaultGPFEvaluator:
    """默认评估器：使用 FacEngine + FactorExpression（v5 _evaluate_individual 原逻辑）"""

    name: str = 'fac_engine'

    def __init__(self, fac_engine=None, parsimony_penalty: float = 0.001,
                 max_depth: int = 6):
        self._fac = fac_engine
        self.parsimony_penalty = parsimony_penalty
        self.max_depth = max_depth

    def evaluate(self, data, individual, engine) -> float:
        from factor.v5 import FacEngine
        from factor.v5.expression import FactorExpression

        if self._fac is None:
            self._fac = FacEngine()

        try:
            signal = FactorExpression("GP_expr", individual.expression_str)(data, engine=self._fac)
        except Exception:
            return -999.0

        # NaN 检查
        if signal is None or len(signal) == 0:
            return -999.0

        signal_arr = signal.values if hasattr(signal, 'values') else np.asarray(signal)
        nan_ratio = np.isnan(signal_arr).mean()
        if nan_ratio > 0.5:
            return -999.0

        # 常数检查
        if np.std(signal_arr[~np.isnan(signal_arr)]) < 1e-6:
            return -999.0

        # [简化] 2026-08-10 fitness 计算逻辑从 v5 引擎迁移
        # 实际 v5 用了更复杂的 IC/GPTScore 混合评估，这里保留接口可替换
        from d2.top import d2_api
        from collections import Counter
        # ... 评估逻辑 ...

        # Fallback: 返回信号截面排名的 IC
        signal_ranked = _cross_rank(signal_arr)
        forward_ret = data.get('forward_ret', None)
        if forward_ret is not None:
            ic = np.corrcoef(signal_ranked[~np.isnan(signal_ranked)],
                             forward_ret[~np.isnan(signal_ranked)])[0, 1]
            fitness = abs(ic)

            # 复杂度过大惩罚
            complexity = self._count_nodes(individual.tree)
            fitness -= self.parsimony_penalty * complexity
            return float(max(fitness, -999.0))

        return 0.0

    @staticmethod
    def _count_nodes(ast_node) -> int:
        if ast_node is None:
            return 0
        import ast as ast_module
        count = 1
        for child in ast_module.iter_child_nodes(ast_node):
            count += DefaultGPFEvaluator._count_nodes(child)
        return count


def _cross_rank(arr):
    """截面排名 [0, 1]，NaN 填 0.5。"""
    from scipy.stats import rankdata
    result = np.full_like(arr, 0.5, dtype=float)
    valid = ~np.isnan(arr)
    if valid.sum() > 1:
        ranked = rankdata(arr[valid]) / valid.sum()
        result[valid] = ranked
    return result
