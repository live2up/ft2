"""
factor/v61/formulas/ — AST 语法公式库（v61 副本）

[新增] 2026-10-21 自 factor/v6/formulas 复制（遵守 factor 模块「禁止跨版本依赖」）。
  纯字符串数据、无 AST 依赖 —— 但 **"求值口径一致" ≠ "全部可解析"**：

  ✅ **2026-10-21 已修复 10 条"不可解析"**（原记录为 v6 时代既存缺陷）：
    · 根因**不是缺原语**，而是**命名笔误** —— 双变量回归原语一直在，名为
      `reg_slope` / `reg_resid`（**无 `ts_` 前缀**；另有 `reg_intercept` /
      `reg_predict` / `reg_rsq`），v2 起即注册、v3/v4 沿用（组合原语，底层
      `_regression_core` numba 内核）。
    · gtja_142/144/146/148：`ts_reg_slope(...)` → `reg_slope(...)`
    · gtja_143/145/147/149：`ts_reg_resid(...)` → `reg_resid(...)`
    · gtja_076：原为"同类自回归"（y=x ⇒ 斜率恒 1，无信息）→ 按原注释改 `ts_slope(Δ, 60)`
    · gtja_141：`ts_rank` 补窗口 5
    · 数值对拍：`reg_slope` / `reg_resid` vs 手算滚动 OLS，max|diff| ≈ 3e-12。
    · ⚠️ 内置 `beta(y,x,d)` 宏**不是** `reg_slope` 的等价别名：干净数据下一致
      （1.8e-12），但**含 NaN 时偏差可达 0.24**（`ts_cov` 按 y/x 配对过滤而
      `ts_std` 只过滤 x 单边 ⇒ 不是同一批点），近零方差还会给百万级数值。
      明细见 `utils/ast/core/declarations.py` 的 BETA_MACRO 注释。
      ⇒ 严格 OLS 一律用原语；宏仅作示例 / GP 种子模板。
    · 现 5 个库**全部可解析**（101 + 191 + 20 + 16 + 158 = 486 条）。
  回归 `regression_test.py::test_formulas_all_parse` 锁死"全量可解析"（白名单已空）。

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
