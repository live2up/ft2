# -*- coding: utf-8 -*-
"""
utils/ast/v31/errors.py — 统一契约异常族（v31）
=============================================================================
[新增] 2026-10-06 astv31 阶段 1。语义与 v3 errors.py 完全一致（搬用，
一行不改数值/分类口径）：DSLError 单一基类 + 四个语义子类，外部
`except DSLError` 一网打尽。

抛出点分布（与 v3 对齐）:
  DSLSyntaxError   ← parse.parse_expression（ast.parse 失败）
  DSLSecurityError ← parse 各道闸（安全/契约/复杂度）+ compile 编译期拒绝
  DSLParamError    ← registry.validate_slot（parse 期字面量闸包装为
                     DSLSecurityError；运行期动态实参直抛）
  ScopeError       ← registry.ScopeFacts（范围闸：函数白名单/变量闭集/arity）
"""
from __future__ import annotations

__all__ = [
    'DSLError',
    'DSLSyntaxError',
    'DSLSecurityError',
    'DSLParamError',
    'ScopeError',
]


class DSLError(Exception):
    """v31 DSL 契约异常基类 —— 语法/安全/参数/范围四类违约的共同祖先。"""


class DSLSyntaxError(DSLError):
    """字符串不是合法 Python 表达式（ast.parse 失败）。"""


class DSLSecurityError(DSLError):
    """违反解析期契约: 安全白名单 / 复杂度上限 / arity / 字面量参数值域。"""


class DSLParamError(DSLError):
    """运行期参数契约违约（动态实参求值后为 NaN/inf/越界窗口/类型不符）。"""


class ScopeError(DSLError):
    """违反范围事实声明的范围（函数白名单/变量闭集/诊断隔离）。"""
