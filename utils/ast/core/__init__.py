# -*- coding: utf-8 -*-
"""
utils/ast/core — 版本中立原语层（跨引擎版本共享的领域资产）
=============================================================================
[新增] 2026-10-04。**引擎可换代，原语不换代**：numba 内核 + 声明数据 +
变量前缀 + 内置宏数据在此，v2/v3（及未来引擎）只消费不复制。

三件套:
  functions.py     numba 纯计算内核（代码逐字节同冻结 v2，仅头注释不同）
  adapters.py      9 个 v2 注册 lambda 转正的具名薄适配器（表达式逐字同）
  declarations.py  89 原语声明 + 63 变量前缀 + beta 宏 + 分类表（纯数据）

纪律:
  · 本包**零引擎依赖**（不 import v2/v3 的任何模块）；引擎层单向消费本包
  · DECLARATIONS 的 func 字段是函数名字符串 —— 引擎经 resolve_primitive()
    解析到实现；声明解释（值域规则/arity）是引擎层的事，本包不解释
  · 改任何内核须同步评估 v2/v3 两套 parity 影响面（v2 已冻结，实际只剩 v3）

用法:
    from utils.ast.core import DECLARATIONS, resolve_primitive
    fn = resolve_primitive('ts_mean')          # → functions.ts_mean
    fn = resolve_primitive('reg_slope')        # → adapters.reg_slope
"""
from . import functions as _functions_mod
from . import adapters as _adapters_mod
from .declarations import (
    DECLARATIONS, VARIABLES, BETA_MACRO, VALID_FUNC_CATEGORIES,
)

__all__ = [
    'DECLARATIONS', 'VARIABLES', 'BETA_MACRO', 'VALID_FUNC_CATEGORIES',
    'resolve_primitive', 'functions', 'adapters',
]

# 解析顺序：内核在前（主实现），适配器兜底（转正的 9 个薄封装）
_SOURCES = (_functions_mod, _adapters_mod)


def resolve_primitive(name: str):
    """声明表里的函数名 → 可调用实现（先内核后适配器；未知名 KeyError）。"""
    for mod in _SOURCES:
        fn = getattr(mod, name, None)
        if fn is not None and callable(fn):
            return fn
    raise KeyError(f'原语实现未找到: {name}（functions/adapters 均无此名）')
