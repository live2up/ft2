# -*- coding: utf-8 -*-
"""
utils/ast/core — 版本中立原语层（跨引擎版本共享的领域资产）
=============================================================================
[新增] 2026-10-04。**引擎可换代，原语不换代**：numba 内核 + 声明数据 +
变量前缀 + 内置宏数据在此，v2/v3（及未来引擎）只消费不复制。

两件套:
  functions.py     numba 纯计算内核（模块一~八逐字节同冻结 v2）+ 组合型
                   原语（模块十二; 原 adapters.py 的 9 个具名适配器同日并入）
  declarations.py  89 原语声明 + 63 变量前缀 + beta 宏 + 分类表（纯数据）

纪律:
  · 本包**零引擎依赖**（不 import v2/v3 的任何模块）；引擎层单向消费本包
  · DECLARATIONS 的 func 字段是函数名字符串 —— 引擎经 resolve_primitive()
    解析到实现；声明解释（值域规则/arity）是引擎层的事，本包不解释
  · 改任何内核须同步评估 v2/v3 两套 parity 影响面（v2 已冻结，实际只剩 v3）

用法:
    from utils.ast.core import DECLARATIONS, resolve_primitive
    fn = resolve_primitive('ts_mean')          # → functions.ts_mean
    fn = resolve_primitive('reg_slope')        # → functions.reg_slope（组合原语）
"""
from . import functions as _functions_mod
from .declarations import (
    DECLARATIONS, VARIABLES, BETA_MACRO, TS_VAR_MACRO,
    VALID_FUNC_CATEGORIES,
)

__all__ = [
    'DECLARATIONS', 'VARIABLES', 'BETA_MACRO', 'TS_VAR_MACRO',
    'VALID_FUNC_CATEGORIES',
    'resolve_primitive', 'functions',
]

# 解析唯一来源: functions.py（内核模块一~八 + 组合型原语模块十二同文件）
_SOURCES = (_functions_mod,)


def resolve_primitive(name: str):
    """声明表里的函数名 → 可调用实现（未知名 KeyError）。"""
    for mod in _SOURCES:
        fn = getattr(mod, name, None)
        if fn is not None and callable(fn):
            return fn
    raise KeyError(f'原语实现未找到: {name}（functions.py 无此名）')
