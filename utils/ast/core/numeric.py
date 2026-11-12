# -*- coding: utf-8 -*-
"""
utils/ast/core/numeric.py — 版本中立数值保护辅助（v3 / v4 共用）
=============================================================================
[新增] 2026-11-12。修复 `**` 底数钳位缺陷（`ast修复提示词.md`）。

缺陷（原实现，v3/v4 同源）::

    np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))

底数 `a` 被硬截断到 ±1e6。金融原始字段量纲远大于此
（`AMOUNT` ≈ 1e12、`VOLUME` ≈ 1e10、`ts_std(AMOUNT,60)` ≈ 1e11），
于是 `x ** 2` 与 `x * x` 数学等价却给出不同结果：
`x ** 2` 静默退化为常数 `1e12`（`x*x` 正常）——语义不一致，且**不报错**，
命中仓库红线「禁用静默算错」。

修复原则
--------
**该钳的是「结果」，不是「底数」**：底数携带量纲语义，钳它就破坏语义；
指数无量纲（钳 ±10 防爆合理）；最终结果做溢出守卫。

结果溢出口径（对齐 `core/data_checks.py`：缺失 = 非有限值）：
超出 ``POW_RESULT_CAP`` 或非有限（±inf / NaN）→ **NaN**，
不做"截断成有限假值"——假值会静默污染下游统计。

纪律
----
本模块**零引擎依赖**（仅 numpy），与 `utils/ast/core` 其余件同属版本中立资产，
v3（`v3/compiler.py`）与 v4（`v4/compile.py`、`v4/panel_vm.py`）同读，避免两处漂移。
"""
from __future__ import annotations

import numpy as np

__all__ = ['POW_RESULT_CAP', 'safe_pow']

#: 幂运算结果软上限。
#: 旧实现的底数钳位上限 1e6 对金融数据过小（A股日成交额即 1e12 量级）；
#: 取 float64 可表示范围的保守子集，既防溢出又保证"真值可表达即不截断"。
POW_RESULT_CAP = 1e300


def safe_pow(a, b, exponent_cap: float = 10.0):
    """幂运算：底数**保持量纲**，只对指数与最终结果做保护。

    与旧实现的区别（本次修复核心）：
      · 旧：`np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))`
            └─ 底数被截断 ⇒ |a| > 1e6 时结果退化为常数（缺陷）
      · 新：`np.power(a, np.clip(b, -10, 10))` 后再对结果做溢出守卫
            └─ 底数语义不变 ⇒ `x ** 2 == x * x` 恒成立

    参数
    ----
    a : array_like  底数（保持原量纲，不截断）
    b : array_like  指数（钳到 ±exponent_cap）
    exponent_cap : float  指数绝对上限（无量纲，防爆）

    返回
    ----
    np.ndarray(float64)：与 `np.power(a, clip(b))` 同位；溢出/非有限位 → NaN。
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.clip(np.asarray(b, dtype=np.float64), -exponent_cap, exponent_cap)
    with np.errstate(over='ignore', invalid='ignore'):
        out = np.power(a, b)
    bad = ~np.isfinite(out) | (np.abs(out) > POW_RESULT_CAP)
    if np.any(bad):
        out = np.where(bad, np.nan, out)
    return out
