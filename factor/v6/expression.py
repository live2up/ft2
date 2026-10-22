# [独立] 2026-08-17 从 factor/v5/expression.py 独立复制，评估硬件唯一演进版本
#   不跨 factor.v5 引用，只依赖 utils.ast.v2（只读共享底层）。
# [调整] 2026-10-07 波一迁移：求值引擎由 utils.ast.v2 切到 v3
#   （用户拍板「分两步真替代」，v3 主线化）。同名直迁，零行为变化 ——
#   parity 由 utils/ast/v3/regression_test.py（v2↔v3 逐位比对）锁定。
"""
factor/v6/expression.py — 因子表达式引擎 (继承 AstExpression)
=============================================================================

FactorExpression 是 AstExpression 的因子子类，在基类的解析+自省能力之上，
增加 2D 面板 → ndarray(T,N) 的求值能力。

职责:
  - evaluate(data_dict)         → 原值 ndarray（cs_* 变换生效，未排名）
  - evaluate_ranked(data_dict)  → 截面排名 0~1  (经 eval_panel 门面)

GP/MCTS 引擎传入已构建的 AST 树时，用基类入口
AstExpression.from_tree(tree) 构造（2026-09-30 起取代旧平行包装类
_ExpressionFromAST，后者硬删除、迁移表见下方 import 处注释）。

用法:
  >>> from factor.v6 import FactorExpression
  >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
  >>> panel = expr.evaluate(data_dict)    # ndarray(T,N)
  >>> ranked = expr.evaluate_ranked(data_dict)  # 截面排名 0~1
=============================================================================
"""
import numpy as np
from typing import Dict

# [收口] 2026-09-28 求值路径迁移至 eval_panel 门面（utils/ast/v2/runtime.py）：
#   CsResolver/eval_colwise 降级为门面内部策略，消费方不再直接 import。
# [删除] 2026-09-30 _ExpressionFromAST 硬删除 → 改用基类 AstExpression.from_tree。
#   该类与 factor/v5、signals/v5 的 _*FromAST 结构相同、各自零共享（纯重复），
#   且其 evaluate 就是 eval_panel(tree, data, ranked=False) 的一行包装。
#   迁移表: _ExpressionFromAST(tree).evaluate(data)
#          → FactorExpression.from_tree(tree).evaluate(data)   （逐位等价，同走门面）
#   保留位置: signals/v5._SignalFromAST 不在此删除——它承载信号域 NaN→0 政策
#   （"NaN 表示无信号"），与因子端保留 NaN 的政策相反，非重复代码。
# [调整] 2026-10-07 波一迁移：utils.ast.v2 → v3（同名直迁，门面签名一致）。
from utils.ast.v3 import AstExpression, eval_panel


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
        # [调整] 2026-10-07 波一迁移：v3 AstExpression 树属性 `_tree` → `tree`。
        return eval_panel(self.tree, data, ranked=False)

    def evaluate_ranked(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """截面排名求值 → 0~1 排名矩阵

        经 eval_panel 门面（ranked=True），支持注册表中所有截面函数
        (cs_rank/cs_zscore/cs_scale/...) 的嵌套/组合。

        Returns:
            ndarray(T,N), 每行截面排名(pct, 0~1), 值越大排名越高
        """
        return eval_panel(self.tree, data, ranked=True)
