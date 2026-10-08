# -*- coding: utf-8 -*-
"""
utils/ast/v4/printer.py — IR 的多视图投影（D2-b=① 中缀还原 + R7 三投影）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。

投影一览（IR 是枢纽，字符串/token/ast 都是投影）:
  expr_str(node)  → DSL 字符串（人/LLM/存量资产/parity 基线）
  to_tokens(node) → 全括号前缀 token 序列（规范序列化；RL 系/缓存键载体）
                    〔2026-10-08 出契约面：R-d 零消费方；未来 MCTS 缓存启用再加回〕
  to_ast(node)    → Python ast.Expression（调试投影；v4 回归 G 组在用）
                    〔2026-10-08 出契约面："与 v2/v3 对拍互操作"使命随 v4 独立化结束〕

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
# [新增] 2026-10-08 波一：幂算子内部名提到常量（结合性判据与 to_ast 映射共用，
#   避免"裸名 vs __op_ 前缀"漂移 —— 原先正是这处漂移引出的四个缺陷）。
_POW_NAME = '__op_pow'

# [新增] 2026-10-08 波一 printer 缺陷②：`to_ast` 的算子还原表**统一以 IR 内部名
#   为键**（原表键为裸名 'add'/'neg'/'eq'/'and'，而传入的是 '__op_add'…⇒ 全算子
#   KeyError；`not`/`and` 分支亦用裸名 ⇒ not 投影成内部名 Call、and 恒变 or）。
_BIN_OP_CLS = {'__op_add': ast.Add, '__op_sub': ast.Sub, '__op_mul': ast.Mult,
               '__op_div': ast.Div, '__op_floordiv': ast.FloorDiv,
               '__op_mod': ast.Mod, '__op_pow': ast.Pow}
_UNARY_OP_CLS = {'__op_neg': ast.USub, '__op_pos': ast.UAdd,
                 '__op_invert': ast.Invert}
_CMP_OP_CLS = {'__op_eq': ast.Eq, '__op_ne': ast.NotEq, '__op_lt': ast.Lt,
               '__op_le': ast.LtE, '__op_gt': ast.Gt, '__op_ge': ast.GtE}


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
        # [修复] 2026-10-08 波一 printer 算子缺陷①：结合性判据原写裸名 `'pow'`，
        #   而 IR 里幂算子的内部名是 `'__op_pow'`（见 ir.BINOP_NAMES）⇒ 判据恒假：
        #   左嵌套 `(a ** b) ** c` 丢失括号被打印成 `a ** b ** c`，再 parse 后变
        #   右结合 `a ** (b ** c)`，**语义静默改变**（round-trip 断裂）。
        #   统一改用 `_POW_NAME`（= ir 内部名），与下方 _BIN_INFIX 的键口径同源。
        is_pow = (name == _POW_NAME)
        # 左子: 更低必括；同优先级仅 pow 需括（右结合）
        if lp < prec or (lp == prec and is_pow):
            left = f'({left})'
        # 右子: 更低必括；同优先级除 pow 外必括（左结合，保 round-trip）
        if rp < prec or (rp == prec and not is_pow):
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
        # [修复] 2026-10-08 波二（首个真实消费端暴露的第四类投影缺陷）：比较运算
        #   的操作数必须按 **prec+1** 发射 —— 否则库内**合法**的比较嵌套
        #   `__op_lt(__op_lt(a,b), c)`（GP 造树可产出；DSL 里不可写）会被打印成
        #   `a < b < c`，而 parse 明确拒绝链式比较（`_check_safety` 只支持单一比较）
        #   ⇒ `expr_str` 的产物**不可回收**（round-trip 断裂，落盘/接力/日志全失效）。
        #   `prec+1` 使嵌套比较被判为"更低优先级"而加括号 → `(a < b) < c`。
        left = _emit(node.args[0], prec + 1)
        right = _emit(node.args[1], prec + 1)
        out = f'{left} {_CMP_INFIX[name]} {right}'
        return f'({out})' if prec < parent_prec else out

    if name in BOOL_NAMES:
        word = 'and' if name == BOOL_NAMES[0] else 'or'
        out = f' {word} '.join(_emit(a, prec) for a in node.args)
        return f'({out})' if prec < parent_prec else out

    if name == IF_NAME:
        # [修复] 2026-10-08 波三（首个真实消费端真实链路暴露的第五类投影缺陷）：
        #   **条件位与 body 位**必须按 `prec+1` 发射，否则三元嵌套会**静默改变语义**
        #   或**产物不可回收**（两例实测）：
        #     · 条件位：`(A if C else B) if D else E` 原打印成 `A if C else B if D else E`
        #       —— Python 的 `cond_expr` 只允许 `or_test` 出现在 `if` 之前，故该串被
        #       解析成 `A if C else (B if D else E)`（**结构/语义都变了，且不报错**）；
        #     · body 位：`1.0 if (2.0 if CLOSE>0 else 3.0) else 4.0` 原打印丢括号，
        #       再解析直接 `DSLSyntaxError: expected 'else' after 'if' expression`
        #       （**不可回收**，落盘/接力全失效）。
        #   `prec+1` 令三元子节点被判"更低优先级"而加括号；**orelse 位保持 `prec`**
        #   —— 右侧结合是 Python `cond_expr` 的原生形态，不加括号也精确等价。
        cond = _emit(node.args[0], prec + 1)
        body = _emit(node.args[1], prec + 1)
        orelse = _emit(node.args[2], prec)
        out = f'{body} if {cond} else {orelse}'
        return f'({out})' if prec < parent_prec else out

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
    """IR → ast.Expression（调试/与 v2·v3 对拍用；宏不展开——宏体在注册表）。

    [修复] 2026-10-08 波一：返回值补 `ast.fix_missing_locations` —— 原实现产出的
    树**无 lineno/col_offset**，`ast.unparse` 尚可容忍，但 `compile()` 直接报错，
    使该投影"存在但不可用"（方案 §2.2 C2 记分的反例）。补上是零语义变更的
    可互操作性修复（`_attributes` 仅在缺失时填默认值）。
    """
    tree = ast.Expression(body=_to_ast_node(node))
    ast.fix_missing_locations(tree)
    return tree


def _to_ast_node(node: Node) -> ast.AST:
    if isinstance(node, Var):
        return ast.Name(id=node.name, ctx=ast.Load())
    if isinstance(node, Const):
        return ast.Constant(value=node.value)
    if isinstance(node, Hole):
        raise ValueError('Hole 无 ast 投影（一期预留类型，未启用）')
    name = node.name
    args = [_to_ast_node(a) for a in node.args]
    # [修复] 2026-10-08 波一 printer 缺陷②③④：下方三张映射表原以**裸名**为键
    #   （'add'/'neg'/'eq'…），而 IR 算子的 name 一律带 `__op_` 前缀 ⇒ 含算子的
    #   树在此**必然 KeyError**；`not` 判据写 `name == 'not'` 亦永不命中（落到末尾
    #   的 `ast.Call(id='__op_not')`）；`and/or` 用 `name == 'and'` 判断 ⇒ 恒取 else
    #   分支，`and` 被**静默打印/投影成 `or`**。现统一改以内部名为键，与
    #   `ir.BINOP_NAMES/UNARY_NAMES/CMP_NAMES/BOOL_NAMES` 同源（一个语义一个名字）。
    if name in _BIN_OP_CLS:
        return ast.BinOp(left=args[0], op=_BIN_OP_CLS[name](), right=args[1])
    if name in _UNARY_OP_CLS:
        return ast.UnaryOp(op=_UNARY_OP_CLS[name](), operand=args[0])
    if name == _NOT_NAME:
        return ast.UnaryOp(op=ast.Not(), operand=args[0])
    if name in _CMP_OP_CLS:
        return ast.Compare(left=args[0], ops=[_CMP_OP_CLS[name]()],
                           comparators=[args[1]])
    if name in BOOL_NAMES:
        op = ast.And() if name == BOOL_NAMES[0] else ast.Or()
        return ast.BoolOp(op=op, values=args)
    if name == IF_NAME:
        return ast.IfExp(test=args[0], body=args[1], orelse=args[2])
    return ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=args,
                    keywords=[])
