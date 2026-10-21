# [新增] 2026-10-21 factor/v61 建立：因子表达式门面改为 **AST v4 原生**。
"""
factor/v61/expression.py — 因子表达式（AST v4 原生）
=============================================================================
FactorExpression 基于 `utils.ast.v4` 的 **Expression 门面**（v4 frozen IR）：

  构造：
    FactorExpression("cs_rank(ts_roc(CLOSE, 20))")  → 字符串自解析
    FactorExpression(tree)                          → v4 IR Node
    （gp/v53 的 `Individual.tree` 正是 v4 IR Node ⇒ 零转换）

  求值（契约3 第一段的表达式侧）：
    evaluate(data)         → ndarray(T,N) 面板原值（cs_* 变换照常生效）
    evaluate_ranked(data)  → ndarray(T,N) 截面排名 0~1
    evaluate_panel(data, ranked=…, strict=…)  → v4 门面原生入口（1D/2D 自动分流）

  自省：
    variables / functions / depth / node_count / complexity / expr / canonical_key()

── 与 v4 Expression 的唯一语义差异（**刻意**，对外 API 承诺）──────────────────
  v4 `Expression.evaluate(data)`   = 1D 直接求值（表达式不得含 cs_*）
  v61 `FactorExpression.evaluate()` = **2D 面板**求值（与 v6 口径逐位一致）

  理由：因子域的输入恒为面板 (T,N)，脚本心智是"表达式 → 面板"；
  为保持 v6 探索脚本迁移零改动，覆写为面板语义。

  **1D 语义退路**：需要 v4 原生 1D 直接求值时，调
  `utils.ast.v4.evaluate(tree, data)`（本类不提供 —— 因子域恒为面板；
  直接继承父类 `evaluate` 反而危险：它对 2D 输入在 `ts_mean`/`ts_zscore`
  等时序原语上会崩 numba TypingError）。

依赖纪律：只依赖 `utils.ast.v4` 顶层契约面（v4 是 AST 主力版；v3 已转维护）。
"""
from __future__ import annotations

from typing import Dict

import numpy as np

from utils.ast.v4 import Expression, eval_panel

__all__ = ['FactorExpression']


class FactorExpression(Expression):
    """因子表达式 — 字符串 / v4 IR 树 → ndarray(T,N) 面板。

    Example:
        >>> expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
        >>> panel = expr.evaluate(data)        # ndarray(T,N) 原值
        >>> ranked = expr.evaluate_ranked(data)  # ndarray(T,N) 截面排名 0~1
        >>> expr.variables                    # ['CLOSE']
        >>> expr.functions                    # ['cs_rank', 'ts_roc']
        >>> expr.complexity                   # 节点数（v4 口径 node_count）
    """

    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """面板求值 → ndarray(T,N)（原值，未排名）。

        [口径] 覆写 v4 `Expression.evaluate` 的 1D 语义 → 因子域一律面板。
        走 `eval_panel` 门面：含 cs_* 的表达式在 unranked 模式下照常生效
        （与 v6 逐位一致），1D 路径保留 NaN 不做 nan_to_num 伪装。
        """
        return eval_panel(self.tree, data, ranked=False)

    def evaluate_ranked(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """截面排名求值 → ndarray(T,N)，每行 pct 排名 0~1（值越大排名越高）。"""
        return eval_panel(self.tree, data, ranked=True)

    @property
    def complexity(self) -> int:
        """表达式复杂度（既有脚本兼容名）= v4 口径 `node_count`。"""
        return self.node_count

    @classmethod
    def from_tree(cls, tree) -> 'FactorExpression':
        """从 v4 IR 树构造（等价 `cls(tree)`，既有脚本兼容入口）。"""
        return cls(tree)

    # ── 手术面：一律返回本类，避免"面板语义丢失" ──────────────────────
    # [修复] v4 父类的手术方法内部硬编码 `Expression(...)`（不是 type(self)），
    #   直接继承会让手术产物退化为父类 Expression —— 对含 ts_mean / ts_zscore
    #   的表达式再调 `.evaluate(2D)` 会崩 numba TypingError（实测）。此处统一
    #   以 type(self) 重新包一层，保证 `factor.v61` 的产物始终是因子域名片。
    def replace(self, path, new, *, guard=None):
        out = super().replace(path, new, guard=guard)
        return None if out is None else type(self)(out.tree)

    def swap(self, p1, p2) -> 'FactorExpression':
        return type(self)(super().swap(p1, p2).tree)

    def prune(self, path, terminal=None) -> 'FactorExpression':
        return type(self)(super().prune(path, terminal).tree)

    def mask(self, path, hint: str = '') -> 'FactorExpression':
        return type(self)(super().mask(path, hint).tree)

    def simplify(self) -> 'FactorExpression':
        return type(self)(super().simplify().tree)
