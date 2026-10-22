# -*- coding: utf-8 -*-
"""
utils/ast/v4/values.py — Const 值域契约与投影（唯一出口）
=============================================================================
[新增] 2026-10-22「常量值域收口」：根因不是某个函数漏判 str，而是
  **IR 声明 Const 值域为 4 类（bool/int/float/str），却没有值域投影的单一出口** ——
  printer / canonical_key / structural_key / diversity / compile / panel_vm
  六个消费点各自解释，长出 4 套口径、2 处必崩（枚举槽 `Const('linear')`）。

本模块把「值域判别」与「三个 projection」集中到一处，**规则上**消费点只许调这里：

  · `const_kind`            —— 唯一判别（bool 先于 int：bool 是 int 子类）
  · `const_text`            —— DSL 文本（printer 唯一出口；可被 parse 回收）
  · `const_semantic_token`  —— 语义 token（**canonical_key 已接入**；`structural_key` /
                               `diversity._label` 属二期，尚未接入）
  · `const_numeric`         —— 编译期数值（1D 闭包 + 面板 VM 共用；str 明确报错）

**当前接入进度（一期，2026-10-22）**：printer / canonical_key / compile / panel_vm
四个消费点已收口；`structural_key` 与 `diversity._label` 仍是自有口径，二期处理。
〔表述纪律：不要写成"6 个消费点已唯一出口"——那是二期目标，不是现状。〕

设计约束（勿破）:
  · 本模块只依赖 `errors`（不 import ir —— 值域投影是对**值**的函数，不需要节点；
    也不 import numpy）。
  · **语义 token 必须与 IR 的 __eq__/__hash__ 同口径**：`Const.__eq__` 走 Python
    相等 ⇒ `True == 1 == 1.0` 是同一个节点，故三者必须同 token（`'1.0'`）。
    若在此区分 bool（如 `'True'`），会造成「相等的树得到不同键」，直接破坏
    去重/缓存的基本不变式。这条不变式由 `test_const_token_respects_ir_equality` 锁死。
  · 文本投影与语义投影**故意不同口径**：`const_text(1)` 打 `1`（DSL 里 1 与 1.0
    已同值，但打印保留原形态可读性好）；`const_semantic_token(1)` 归一到 `'1.0'`
    （键必须合并）。两者共用 `const_kind`，不再各自判断类型。
"""
from __future__ import annotations

from .errors import DSLParamError

__all__ = ['CONST_KINDS', 'const_kind', 'const_text',
           'const_semantic_token', 'const_numeric']

#: IR 允许的全部常量值域（与 `ir.Const` 的 docstring 同一份事实）。
CONST_KINDS = ('bool', 'int', 'float', 'str')


def const_kind(value) -> str:
    """常量值域判别（唯一入口）。非法值 → `DSLParamError`。

    ⚠️ `bool` 必须先于 `int` 判断 —— `bool` 是 `int` 的子类。
    """
    if isinstance(value, bool):
        return 'bool'
    if isinstance(value, int):
        return 'int'
    if isinstance(value, float):
        return 'float'
    if isinstance(value, str):
        return 'str'
    raise DSLParamError(
        f'IR 常量值域仅支持 {CONST_KINDS}，收到 {type(value).__name__}: {value!r}')


def const_text(value) -> str:
    """常量 → DSL 文本（`printer.expr_str` 的唯一出口）。

    bool / str 原样 `repr`（`True` / `'linear'`，可被 parse 回收）；
    int 保留整数形态（`1`）；float 走 `repr(float(...))`（`1.0`）。
    """
    kind = const_kind(value)
    if kind == 'bool':
        return repr(bool(value))
    if kind == 'str':
        return repr(value)
    if kind == 'int':
        return str(int(value))
    return repr(float(value))


def const_semantic_token(value) -> str:
    """常量 → 语义 token（`canonical_key` 已接入；多样性度量二期接入）。

    不变式：**`Const(a) == Const(b)` ⟹ `token(a) == token(b)`**
    （`ir.Const` 的 `__eq__`/`__hash__` 是 Python 口径：`True == 1 == 1.0`）。
    故 bool / int / float 一律走 `repr(float(v))`；str 保留 `repr`（带引号，
    与数值 token 构造上不相交）。

    ⚠️ **-0.0 必须归一到 0.0**：Python 里 `-0.0 == 0.0` 为 True、hash 亦相同
    ⇒ IR 判等为同一节点，但 `repr(-0.0)` 是 `'-0.0'` —— 不归一会让两个相等的树
    得到 `#-0.0` / `#0.0` 两个键（2026-10-22 复核发现，已由
    `test_const_token_respects_ir_equality` 的 `(-0.0, 0.0)` 用例锁死）。
    """
    kind = const_kind(value)
    if kind == 'str':
        return repr(value)
    num = float(value)
    if num == 0.0:
        num = 0.0                     # -0.0 → 0.0（与 IR 判等口径一致）
    return repr(num)


def const_numeric(value) -> float:
    """常量 → 编译期数值（1D 闭包编译与面板 VM 共用）。

    bool → `1.0/0.0`；int/float → `float`；**str → `DSLParamError`**
    （字符串/枚举常量只存在于 2D 面板语义的标量参数槽，如
    `cs_quantile.interpolation`；1D 求值路径遇到它属调用方用法错误，
    必须明确报错而不是让 `float('linear')` 漏出去）。
    """
    kind = const_kind(value)
    if kind == 'str':
        raise DSLParamError(
            f'字符串常量 {value!r} 不能进入数值求值路径'
            '（枚举/字符串参数仅用于 2D 面板语义，如 cs_quantile.interpolation）')
    if kind == 'bool':
        return 1.0 if value else 0.0
    return float(value)
