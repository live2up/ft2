"""
factor/v61/formulas/ — AST 语法公式库（v61 副本）

[新增] 2026-10-21 自 factor/v6/formulas 复制（遵守 factor 模块「禁止跨版本依赖」）。
  纯字符串数据、无 AST 依赖 —— 但 **"求值口径一致" ≠ "全部可解析"**：

  ⚠️ 已知不可解析 10 条（v4 与 v3 下**同样失败**，属 v6 时代既存缺陷）：
    · gtja_076 / 142 / 144 / 146 / 148 —— 使用 `ts_reg_slope`（未注册原语）
    · gtja_143 / 145 / 147 / 149 —— 使用 `ts_reg_resid`（未注册原语）
    · gtja_141 —— `ts_rank` 缺窗口（声明要求 2 参）
  根因：原语表只有**单变量** `ts_slope` / `ts_resid`，没有**双变量**
  `ts_reg_slope(x, y, d)` / `ts_reg_resid(x, y, d)`。修复二选一（待拍板）：
    ① 组合表达替代：β ≈ `ts_cov(x, y, d) / var(x, d)`；残差需再组合，写法冗长；
    ② 补两个双变量回归原语（改 `utils/ast/core/declarations.py`，属核心原语层，须过兼容闸门）。
  回归 `regression_test.py::test_formulas_all_parse_or_known_fail` 用白名单锁定本清单，
  新增坏公式会红；用 `ALPHA191` 做 GP/MCTS 种子池时请先剔除这 10 条。

子模块：
  wq101.py     — WorldQuant 101 Alpha (101 公式)
  gt191.py     — GTJA 191 Alpha (171 公式)
  basic.py     — 因子原子基元 (20 公式)
  industry.py  — 行业轮动专有因子 (16 公式)
  alpha158.py  — Qlib Alpha158 因子 (158 公式)

所有公式已转换为 Python infix 语法，可直接被 FactorExpression（v61，AST v4 原生）解析。
"""

from .wq101 import ALPHA101
from .gt191 import ALPHA191
from .basic import BASIC_FACTORS
from .industry import INDUSTRY_ALPHA
from .alpha158 import ALPHA158

__all__ = [
    'ALPHA101',
    'ALPHA191',
    'BASIC_FACTORS',
    'INDUSTRY_ALPHA',
    'ALPHA158',
]
