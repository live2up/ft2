# -*- coding: utf-8 -*-
"""
utils/ast/core/adapters.py — 原语薄适配器（v2 注册处 lambda 转正）
=============================================================================
[物化] 2026-10-04: v2 注册表以 lambda 形态注册的 9 个原语，此处转正为
具名 def；**函数体表达式逐字同 v2 注册行**（生成时断言）。

依赖: .functions 的公共名（ts_std/safe_log/ts_delay/regression）+ numpy。
"""
import numpy as np  # noqa: F401

from .functions import (  # noqa: F401
    ts_std, safe_log, ts_delay, regression,
)

def ts_var(x, d):
    return (ts_std(x, d) ** 2)

def logret(x):
    return (safe_log(x / ts_delay(x, 1)))

def reg_slope(y, x, d):
    return (regression(y, x, d, 0))

def reg_intercept(y, x, d):
    return (regression(y, x, d, 1))

def reg_resid(y, x, d):
    return (regression(y, x, d, 2))

def reg_predict(y, x, d):
    return (regression(y, x, d, 3))

def reg_rsq(y, x, d):
    return (regression(y, x, d, 4))

def sin(x):
    return (np.sin(x))

def cos(x):
    return (np.cos(x))
