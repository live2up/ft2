# [重构] 2026-06-22 继承 utils.ast.AstExpression 公共基类
"""
factor/v5/expression.py — 因子表达式引擎 (继承 AstExpression)
=============================================================================

FactorExpression 是 AstExpression 的因子子类，在基类的解析+自省能力之上，
增加 2D 面板 → ndarray(T,N) 的求值能力。

职责:
  - evaluate(data_dict)         → 逐列求值 ndarray(T,N)
  - evaluate_ranked(data_dict)  → 截面排名 0~1  (委托 CsResolver)

对应的内部类 _ExpressionFromAST 是 GP 引擎使用的轻量包装器，
接收已有 AST 树跳过 parse 步骤直接求值。

与 signals/v4/Expression 的关系:
  - 共同基类: utils.ast.AstExpression (parse→variables→functions→complexity)
  - 差异: FactorExpression 输入 Dict[str, ndarray], 输出 ndarray(T,N)
          Expression 输入 pd.DataFrame, 输出 pd.Series

用法:
  >>> from factor.v5 import FactorExpression
  >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
  >>> panel = expr.evaluate(data_dict)    # ndarray(T,N)
  >>> ranked = expr.evaluate_ranked(data_dict)  # 截面排名 0~1
=============================================================================
"""
import ast
import numpy as np
from typing import Dict

# [收口] 2026-09-30 契约面收口的连带迁移: CsResolver/eval_colwise 已移出
#   utils.ast.v2 顶层 (= 门面内部策略), 本模块改经 eval_panel 求值。
#   行为变化（版本切点 2026-09-30）:
#     · 1D 路径不再 nan_to_num 伪装 0, 保留 NaN（与 factor/v6 口径统一, P2-N20）
#     · 2D evaluate 经 eval_panel 后, 含 cs_* 的表达式不再逐列退化全 NaN
#       （旧代码靠运行时警告提示改用 evaluate_ranked, 现已无退化, 警告删除）
from utils.ast.v2 import AstExpression, eval_panel


class _ExpressionFromAST:
    """轻量 AST 包装器: 接收已有 AST 树直接求值 (跳过 parse)

    使用场景: GP 引擎在内部生成/变异 ast.Expression 对象，
    直接传入此包装器求值，避免反复 parse 字符串。

    与 AstExpression 的区别:
      - AstExpression: expr_str → parse → tree → evaluate
      - _ExpressionFromAST: tree (已有) → evaluate
    """

    def __init__(self, tree: ast.Expression, name: str = ''):
        self._tree = tree
        self.name = name

    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """求值 1D 或 2D 数据 → ndarray

        [收口] 2026-09-30 改经 eval_panel 门面（原手工 T/N 探测 + eval_colwise）。
        1D 路径保留 NaN（与 factor/v6 口径统一），不再 nan_to_num 伪装 0。
        """
        return eval_panel(self._tree, data, ranked=False)


class FactorExpression(AstExpression):
    """因子表达式 — 字符串 → AST → ndarray(T,N)

    继承 AstExpression 的解析+自省能力，提供 2D 面板求值。

    Attributes (继承自 AstExpression):
        expr_str, name, _tree, variables, functions, complexity
        _has_cs, _is_outer_cs_rank

    Example:
        >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
        >>> panel = expr.evaluate(data_dict)    # ndarray(T,N)
        >>> ranked = expr.evaluate_ranked(data_dict)  # 截面排名 0~1
        >>> print(expr.variables)               # ['CLOSE']
        >>> print(expr.functions)               # ['cs_rank', 'ts_roc']
    """

    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """求值 → 1D 数组或 (T,N) 面板（原值，未排名）

        [收口] 2026-09-30 改经 eval_panel 门面（原手工 T/N 探测 + eval_colwise）：
          · 含 cs_* 的表达式不再需要绕行 evaluate_ranked——cs_ 变换在 unranked
            模式下照常生效（旧版逐列退化全 NaN + 运行时警告，陷阱已消除）
          · 1D 路径保留 NaN，不再 nan_to_num 伪装 0
        """
        return eval_panel(self._tree, data, ranked=False)

    def evaluate_ranked(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """截面排名求值 → 0~1 排名矩阵

        经 eval_panel 门面（ranked=True），支持注册表中所有截面函数
        (cs_rank/cs_zscore/cs_scale/...) 的嵌套/组合。

        Returns:
            ndarray(T,N), 每行截面排名(pct, 0~1), 值越大排名越高
        """
        return eval_panel(self._tree, data, ranked=True)
