# -*- coding: utf-8 -*-
"""
utils/ast/v4/printer.py — IR 的多视图投影（D2-b=① 中缀还原 + R7 三投影）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。

投影一览（IR 是枢纽，字符串/token/ast 都是投影）:
  expr_str(node)  → DSL 字符串（人/LLM/存量资产/parity 基线）
  to_tokens(node) → 全括号前缀 token 序列（规范序列化；RL 系/缓存键载体）
  to_ast(node)    → Python ast.Expression（过渡期适配/与 v2/v3 对拍互操作）

中缀还原的括号纪律（保证 `parse(expr_str(t))` 结构等价，round-trip 由
parity 脚本实测锁定）:
  · 二元左结合: 左子同优先级不括、右子同优先级必括（浮点不满足结合律）
  · pow 右结合: 左子同优先级必括、右子不括
  · 一元: 子节点优先级 ≤ 自身优先级必括（'not x == y' = not(x==y)，
    '-x * y' = (-x)*y —— 不括会改变结构）
  · 三元（ifelse）优先级最低，凡有父节点必括
"""
from __future__ import annotations

import ast
from typing import List

from .ir import (
    Node, Var, Const, Call, Hole,
    BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME, PRECEDENCE,
)

__all__ = ['expr_str', 'to_tokens', 'to_ast']

_BIN_INFIX = {'__op_add': '+', '__op_sub': '-', '__op_mul': '*', '__op_div': '/',
              '__op_floordiv': '//', '__op_mod': '%', '__op_pow': '**'}
_UNARY_WORD = {'__op_neg': '-', '__op_pos': '+', '__op_invert': '~'}
_CMP_INFIX = {'__op_eq': '==', '__op_ne': '!=', '__op_lt': '<', '__op_le': '<=',
              '__op_gt': '>', '__op_ge': '>='}
_NOT_NAME = '__op_not'


def _const_str(v) -> str:
    """常量 → DSL 文本。

    [变更] 2026-10-07（与 v3 `ast.unparse` 口径对齐）：enum 槽的字面量
    （bool / str）必须**原样**打印 —— 旧实现无条件 `repr(float(v))`，
    遇 `'linear'` 抛 ValueError ⇒ `expr_str` 静默退化为 `'<invalid>'`
    （roundtrip 直接崩）。bool 必须先于 int 判断（`bool` 是 `int` 子类）。
    """
    if isinstance(v, bool):
        return repr(v)               # True / False
    if isinstance(v, str):
        return repr(v)               # 'linear'（带引号，可被 parse 回收）
    if isinstance(v, int):
        return str(v)
    return repr(float(v))


def expr_str(node: Node, parent_prec: int = -1) -> str:
    """IR → DSL 字符串（未降级 '<invalid>' 不抛——与 v3 node_ops.expr_str 同）。"""
    try:
        return _emit(node, parent_prec)
    except Exception:
        return '<invalid>'


def _emit(node: Node, parent_prec: int) -> str:
    if isinstance(node, Var):
        return node.name
    if isinstance(node, Const):
        return _const_str(node.value)
    if isinstance(node, Hole):
        return f'<{node.hint}>' if node.hint else '<>'
    if not isinstance(node, Call):
        return '<invalid>'

    name = node.name
    prec = PRECEDENCE.get(name, 20)   # 原语调用 = 原子（优先级最高一档）

    if name in _BIN_INFIX:
        lp = PRECEDENCE.get(node.args[0].name, 20) \
            if isinstance(node.args[0], Call) else 20
        rp = PRECEDENCE.get(node.args[1].name, 20) \
            if isinstance(node.args[1], Call) else 20
        left = _emit(node.args[0], prec)
        right = _emit(node.args[1], prec)
        # 左子: 更低必括；同优先级仅 pow 需括（右结合）
        if lp < prec or (lp == prec and name == 'pow'):
            left = f'({left})'
        # 右子: 更低必括；同优先级除 pow 外必括（左结合，保 round-trip）
        if rp < prec or (rp == prec and name != 'pow'):
            right = f'({right})'
        out = f'{left} {_BIN_INFIX[name]} {right}'
        return f'({out})' if prec < parent_prec else out

    if name in _UNARY_WORD or name == _NOT_NAME:
        op_txt = 'not ' if name == _NOT_NAME else _UNARY_WORD[name]
        operand = node.args[0]
        op_prec = PRECEDENCE[name]
        o_txt = _emit(operand, op_prec)
        if isinstance(operand, Call):
            o_prec = PRECEDENCE.get(operand.name, 20)
            if o_prec <= op_prec:               # 见模块 docstring 的反面教材
                o_txt = f'({o_txt})'
        out = f'not {o_txt}' if name == _NOT_NAME else f'{op_txt}{o_txt}'
        return f'({out})' if prec < parent_prec else out

    if name in _CMP_INFIX:
        left = _emit(node.args[0], prec)
        right = _emit(node.args[1], prec)
        out = f'{left} {_CMP_INFIX[name]} {right}'
        return f'({out})' if prec < parent_prec else out

    if name in BOOL_NAMES:
        word = 'and' if name == BOOL_NAMES[0] else 'or'
        out = f' {word} '.join(_emit(a, prec) for a in node.args)
        return f'({out})' if prec < parent_prec else out

    if name == IF_NAME:
        out = (f'{_emit(node.args[1], 0)} if {_emit(node.args[0], 0)} '
               f'else {_emit(node.args[2], 0)}')
        return f'({out})' if 0 < parent_prec else out

    # 原语/宏调用
    return f"{name}({', '.join(_emit(a, -1) for a in node.args)})"


def to_tokens(node: Node) -> str:
    """规范 token 序列（全括号前缀 S-表达式）——签名/缓存/序列化的稳定载体。"""
    if isinstance(node, Var):
        return node.name
    if isinstance(node, Const):
        return f'#{_const_str(node.value)}'
    if isinstance(node, Hole):
        return f'<{node.hint}>' if node.hint else '<>'
    if isinstance(node, Call):
        inner = ' '.join(to_tokens(a) for a in node.args)
        return f'({node.name}{" " + inner if inner else ""})'
    return '<invalid>'


# ============================================================
# ast 适配出口（过渡期互操作；与 parse.lowering 互为逆映射）
# ============================================================

def to_ast(node: Node) -> ast.Expression:
    """IR → ast.Expression（调试/与 v2·v3 对拍用；宏不展开——宏体在注册表）。"""
    return ast.Expression(body=_to_ast_node(node))


def _to_ast_node(node: Node) -> ast.AST:
    if isinstance(node, Var):
        return ast.Name(id=node.name, ctx=ast.Load())
    if isinstance(node, Const):
        return ast.Constant(value=node.value)
    if isinstance(node, Hole):
        raise ValueError('Hole 无 ast 投影（一期预留类型，未启用）')
    name = node.name
    args = [_to_ast_node(a) for a in node.args]
    if name in _BIN_INFIX:
        op = {'add': ast.Add(), 'sub': ast.Sub(), 'mul': ast.Mult(),
              'div': ast.Div(), 'floordiv': ast.FloorDiv(), 'mod': ast.Mod(),
              'pow': ast.Pow()}[name]
        return ast.BinOp(left=args[0], op=op, right=args[1])
    if name in _UNARY_WORD:
        op = {'neg': ast.USub(), 'pos': ast.UAdd(), 'invert': ast.Invert()}[name]
        return ast.UnaryOp(op=op, operand=args[0])
    if name == 'not':
        return ast.UnaryOp(op=ast.Not(), operand=args[0])
    if name in _CMP_INFIX:
        op = {'eq': ast.Eq(), 'ne': ast.NotEq(), 'lt': ast.Lt(), 'le': ast.LtE(),
              'gt': ast.Gt(), 'ge': ast.GtE()}[name]
        return ast.Compare(left=args[0], ops=[op], comparators=[args[1]])
    if name in BOOL_NAMES:
        op = ast.And() if name == 'and' else ast.Or()
        return ast.BoolOp(op=op, values=args)
    if name == IF_NAME:
        return ast.IfExp(test=args[0], body=args[1], orelse=args[2])
    return ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=args,
                    keywords=[])
