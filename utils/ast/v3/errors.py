# -*- coding: utf-8 -*-
"""
utils/ast/v3/errors.py — 统一契约异常族
=============================================================================
架构位置:
  v3 全包依赖链的最底层叶子：被 registry / parse / compiler / spec 引用，
  自身零内部依赖、零第三方依赖；全 v3 错误策略的单一事实源。

内部函数关系:
  DSLError 基类 ← 四个子类（仅语义区分，无行为差异），抛出点分布:
    DSLSyntaxError   ← parse.parse_expression（ast.parse 失败）
    DSLSecurityError ← parse 各道闸（安全/契约/复杂度）+ compiler 编译期拒绝
    DSLParamError    ← registry.validate_scalar（运行期标量校验，经
                       parse._check_call_contract / compiler._build_call 触达）
    ScopeError       ← registry.SearchSpace（范围闸: 函数白名单/变量闭集/arity）
  compiler._CONTRACT_ERRORS 据本族成员做异常分级上浮。

[新增] 2026-10-04 ast v3: 单一基类设计（v2 三足鼎立的治本）。

v2 痛点: DSLSecurityError/DSLSyntaxError 继承 Exception、DSLParamError 继承
ValueError —— 外部想"捕获所有契约错误"必须知道三个名字且写两个 except。
v3 收敛: 全部继承 DSLError，外部 `except DSLError` 一网打尽；
按需再细分捕获。ScopeError（契约7 范围违约）也归入同族。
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
    """v3 DSL 契约异常基类 —— 语法/安全/参数/范围四类违约的共同祖先。

    外部捕获建议:
        except DSLError          → 一网打尽（推荐默认）
        except DSLSyntaxError    → 仅字符串不是合法 Python 表达式
        except DSLSecurityError  → 违反安全白名单 / arity / 字面量值域
        except DSLParamError     → 运行期参数违约（动态实参求值后不合法）
        except ScopeError        → 违反 SearchSpace 声明的函数/变量范围
    """


class DSLSyntaxError(DSLError):
    """字符串不是合法 Python 表达式（ast.parse 失败）。"""


class DSLSecurityError(DSLError):
    """违反解析期契约: 安全白名单 / 复杂度上限 / arity / 字面量参数值域。"""


class DSLParamError(DSLError):
    """运行期参数契约违约（动态实参求值后为 NaN/inf/越界窗口等）。

    [说明] v2 的 DSLParamError 刻意继承 ValueError 以兼容旧 except；
    v3 无历史包袱，回归单一基类。
    """


class ScopeError(DSLError):
    """违反 SearchSpace 声明的范围（函数白名单/变量闭集/诊断隔离）。"""
