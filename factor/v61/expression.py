# [新增] 2026-10-21 factor/v61 建立：因子表达式门面改为 **AST v4 原生**。
"""
factor/v61/expression.py — 因子表达式（AST v4 原生，组合门面）
=============================================================================
FactorExpression 以 `utils.ast.v4` 的 **Expression 门面**（v4 frozen IR）为内核：

  构造：
    FactorExpression("cs_rank(ts_roc(CLOSE, 20))")  → 字符串自解析
    FactorExpression(tree)                          → v4 IR Node
    （gp/v53 的 `Individual.tree` 正是 v4 IR Node ⇒ 零转换）

  求值（契约3 第一段的表达式侧）：
    evaluate(data)         → ndarray(T,N) 面板原值（cs_* 变换照常生效）
    evaluate_ranked(data)  → ndarray(T,N) 截面排名 0~1
    evaluate_panel(data, ranked=…, strict=…)  → v4 门面原生入口（1D/2D 自动分流）

  自省：
    variables / functions / depth / node_count / expr
    桥接：tree（底层 IR 树，传给 v4 函数/手术时用）

── 组合而非继承（2026-10-21 D）──────────────────────────────────────────────
  原实现 `class FactorExpression(Expression)` 继承了 v4 门面的**全部 18 个公开
  成员**，而 factor 层实际只用 8 个；更麻烦的是 v4 每新增一个手术方法，本类都
  必须覆写一遍以保住返回类型（`Expression.replace` 内部硬编码 `Expression(...)`，
  不是 `type(self)` —— 9068e14 修的就是这个）⇒ 重复劳动 + 泄漏面。
  现改为**组合**：只转发因子域需要的成员；树编辑能力**不对外暴露**（需要时用
  `expr.tree` + `utils.ast.v4.surgery`，GP/MCTS 一直如此）。

── 与 v4 Expression 的唯一语义差异（**刻意**，对外 API 承诺）──────────────────
  v4 `Expression.evaluate(data)`   = 1D 直接求值（表达式不得含 cs_*）
  v61 `FactorExpression.evaluate()` = **2D 面板**求值（与 v6 口径逐位一致）

  理由：因子域的输入恒为面板 (T,N)，脚本心智是"表达式 → 面板"；
  为保持 v6 探索脚本迁移零改动，覆写为面板语义。

  **1D 语义退路**：需要 v4 原生 1D 直接求值时，调
  `utils.ast.v4.evaluate(tree, data)`（本类不提供 —— 因子域恒为面板）。

── 已删除的 v2 时代兼容名（2026-10-21）──────────────────────────────────────
  · `complexity` —— v2 在 `_init_from_tree` 里**预计算**（Python ast 上遍历贵）
    才需要这个属性；v4 的 `node_count` 是 O(n) 属性 ⇒ 只剩同义别名，删。
  · `from_tree(tree)` —— v2 的 `__init__` **只收字符串**，才需要 `cls.__new__ +
    _init_from_tree` 绕过解析；v4 构造器本身即双入口 ⇒ 直接用 `FactorExpression(tree)`。
  两名字全库零生产消费，且 `from_tree` 无类型闸（传 Python ast 会静默给出
  variables=[] / node_count=1）⇒ 按"一个语义一个名字"删除，不保留别名。

依赖纪律：只依赖 `utils.ast.v4` 顶层契约面（v4 是 AST 主力版；v3 已转维护）。
"""
from __future__ import annotations

from typing import Dict

import numpy as np

from utils.ast.v4 import Expression, eval_panel

__all__ = ['FactorExpression']


class FactorExpression:
    """因子表达式 — 字符串 / v4 IR 树 → ndarray(T,N) 面板（组合门面）。

    [重构] 2026-10-21 D：继承 → 组合。只暴露因子域需要的 8 个成员：
    求值 3（evaluate / evaluate_ranked / evaluate_panel）+ 自省 5
    （variables / functions / depth / node_count / expr）+ 桥接 tree。

    Example:
        >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
        >>> panel = expr.evaluate(data)          # ndarray(T,N) 原值
        >>> ranked = expr.evaluate_ranked(data)  # ndarray(T,N) 截面排名 0~1
        >>> expr.variables                       # ['CLOSE']
        >>> expr.functions                       # ['cs_rank', 'ts_roc']
        >>> expr.node_count                      # 节点数（IR 口径）
    """

    def __init__(self, expr):
        """expr: 表达式字符串 | v4 IR Node（gp/v53 的 `Individual.tree` 同型）。"""
        self._expr = Expression(expr)

    # ── 桥接：底层 IR 树（传给 v4 函数 / surgery 时用）──────────────────
    @property
    def tree(self):
        """底层 v4 IR 树（只读；树编辑请 `utils.ast.v4.surgery`）。"""
        return self._expr.tree

    # ── 求值（契约3 第一段的表达式侧）──────────────────────────────────
    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """面板求值 → ndarray(T,N)（原值，未排名）。

        [口径] v4 `Expression.evaluate` 是 **1D** 语义；因子域一律面板。
        走 `eval_panel` 门面：含 cs_* 的表达式在 unranked 模式下照常生效
        （与 v6 逐位一致），1D 路径保留 NaN 不做 nan_to_num 伪装。
        """
        return eval_panel(self.tree, data, ranked=False)

    def evaluate_ranked(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """截面排名求值 → ndarray(T,N)，每行 pct 排名 0~1（值越大排名越高）。"""
        return eval_panel(self.tree, data, ranked=True)

    def evaluate_panel(self, data: Dict[str, np.ndarray], *,
                       ranked: bool = False, strict: bool = False) -> np.ndarray:
        """v4 门面原生入口（1D/2D 自动分流；strict=True 求值失败即抛）。"""
        return eval_panel(self.tree, data, ranked=ranked, strict=strict)

    # ── 自省（因子域只暴露这 5 个；签名/手术原料不泄漏）────────────────
    @property
    def variables(self):
        return self._expr.variables

    @property
    def functions(self):
        return self._expr.functions

    @property
    def depth(self) -> int:
        return self._expr.depth

    @property
    def node_count(self) -> int:
        return self._expr.node_count

    @property
    def expr(self) -> str:
        return self._expr.expr

    def __repr__(self) -> str:
        return f'FactorExpression({self.expr!r})'
