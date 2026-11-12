# -*- coding: utf-8 -*-
"""
utils/ast/core — 版本中立原语层（跨引擎版本共享的领域资产）
=============================================================================
[新增] 2026-10-04。**引擎可换代，原语不换代**：numba 内核 + 声明数据 +
变量前缀 + 内置宏数据在此，引擎只消费不复制。
[恢复] 2026-10-06：消费方现为 **v3**（及未来引擎）—— v2 已恢复自带的
`v2/functions.py`（同名同源副本，分家时代码区逐字节一致）以求自我封闭，
不再消费本包；parity 由 v3/regression_test.py 的 v2↔v3 tobytes 比对守护。

三件套:
  functions.py     numba 纯计算内核（模块一~八逐字节同冻结 v2）+ 组合型
                   原语（模块十二; 原 adapters.py 的 9 个具名适配器同日并入）
  declarations.py  89 原语声明 + 63 变量前缀 + beta 宏 + 分类表（纯数据）
  numeric.py       数值保护辅助（safe_pow —— `**` 底数保量纲/结果溢出转 NaN；
                   2026-11-12 v3/v4 共用，修复底数钳位缺陷）

纪律:
  · 本包**零引擎依赖**（不 import v2/v3 的任何模块）；引擎层单向消费本包
  · DECLARATIONS 的 func 字段是函数名字符串 —— 引擎经 resolve_primitive()
    解析到实现；声明解释（值域规则/arity）是引擎层的事，本包不解释
  · 改任何内核只影响 v3 及未来引擎（v2 自 2026-10-06 起用自带副本，
    不再跟随本包）；若要同步给 v2 须显式决策并跑 v2(44) 回归

用法:
    from utils.ast.core import DECLARATIONS, resolve_primitive
    fn = resolve_primitive('ts_mean')          # → functions.ts_mean
    fn = resolve_primitive('reg_slope')        # → functions.reg_slope（组合原语）
"""
from . import functions as _functions_mod
from .declarations import (
    DECLARATIONS, VARIABLES, BETA_MACRO, TS_VAR_MACRO,
    VALID_FUNC_CATEGORIES, SYNONYM_PAIRS,
)
from .numeric import POW_RESULT_CAP, safe_pow

__all__ = [
    'DECLARATIONS', 'VARIABLES', 'BETA_MACRO', 'TS_VAR_MACRO',
    'VALID_FUNC_CATEGORIES',
    # [新增] 2026-11-12 版本中立数值保护（`**` 底数保量纲 / 结果溢出转 NaN；
    #   v3/v4 求值层同读，避免两处漂移 —— 见 numeric.py 头注释）
    'POW_RESULT_CAP', 'safe_pow',
    # [新增] 2026-10-09 同义重复原语表（默认搜索池去重依据；两个主力引擎的
    #   scope_adapter 消费，见 declarations.SYNONYM_PAIRS 处说明）
    'SYNONYM_PAIRS',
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
