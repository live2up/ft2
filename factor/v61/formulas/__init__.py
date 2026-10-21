"""
factor/v61/formulas/ — AST 语法公式库（v61 副本）

[新增] 2026-10-21 自 factor/v6/formulas 复制（遵守 factor 模块「禁止跨版本依赖」）。
  纯字符串数据，无 AST 依赖；v4 与 v3 求值口径逐位一致（parity 由
  utils/ast/v3/regression_test.py 锁定），故公式内容无需改动。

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
