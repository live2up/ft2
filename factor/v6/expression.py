# [独立] 2026-08-17 从 factor/v5/expression.py 独立复制，评估硬件唯一演进版本
#   不跨 factor.v5 引用，只依赖 utils.ast.v2（只读共享底层）。
"""
factor/v6/expression.py — 因子表达式引擎 (继承 AstExpression)
=============================================================================

FactorExpression 是 AstExpression 的因子子类，在基类的解析+自省能力之上，
增加 2D 面板 → ndarray(T,N) 的求值能力。

职责:
  - evaluate(data_dict)         → 原值 ndarray（cs_* 变换生效，未排名）
  - evaluate_ranked(data_dict)  → 截面排名 0~1  (经 eval_panel 门面)

对应的内部类 _ExpressionFromAST 是 GP 引擎使用的轻量包装器，
接收已有 AST 树跳过 parse 步骤直接求值。

用法:
  >>> from factor.v6 import FactorExpression
  >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
  >>> panel = expr.evaluate(data_dict)    # ndarray(T,N)
  >>> ranked = expr.evaluate_ranked(data_dict)  # 截面排名 0~1
=============================================================================
"""
import ast
import numpy as np
from typing import Dict

# [收口] 2026-09-28 求值路径迁移至 eval_panel 门面（utils/ast/v2/runtime.py）：
#   CsResolver/eval_colwise 降级为门面内部策略，消费方不再直接 import。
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
        """直接求值 AST 树 → 1D 或 2D 原值

        [收口] 2026-09-28 改经 eval_panel 门面。
        [修复] 2026-09-28 P2-N20: 1D 路径对齐 2D 口径——保留 NaN（缺失），
          不再 nan_to_num 伪装 0（与自身 2D 路径矛盾的残留，审核建议项）。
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
        """求值 → 1D 数组或 (T, N) 面板（原值，未排名）

        [收口] 2026-09-28 改经 eval_panel 门面，两处行为修正：
          · 含 cs_* 的表达式不再需要绕行 evaluate_ranked——cs_ 变换在
            unranked 模式下照常生效（旧版逐列退化全 NaN + 运行时警告，
            陷阱已消除，警告随之删除）
          · 1D 路径保留 NaN（P2-N20），不再 nan_to_num 伪装 0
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
