# -*- coding: utf-8 -*-
"""
utils/ast/v4/printer.py — IR 的多视图投影（D2-b=① 中缀还原 + R7 三投影）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。

投影（IR 是枢纽，**唯一输出形态 = DSL 字符串**）:
  expr_str(node)  → DSL 字符串（人/LLM/存量资产/归档键）
  [删除] 2026-10-21 S1：`to_tokens` / `to_ast` 两个零消费投影删除 —— v4 不再把
  Python ast 当作输出/交换格式，Python ast 仅保留为 `parse` 的**输入前端**。

中缀还原的括号纪律（保证 `parse(expr_str(t))` 结构等价 + **无冗余括号**）:
  **单一机制 —— 阈值门槛**：每个节点携带 `min_prec`（所在位置要求的最低优先级），
  自身 `prec < min_prec` 时自括；父节点只负责算门槛、**不拼接任何括号**。
  门槛差即结合性：
  · 二元左结合: (左 `prec`, 右 `prec+1`)（浮点不满足结合律）
  · pow 右结合: (左 `prec+1`, 右 `prec`)
  · 前缀一元: 操作数 `prec+1`（'not x == y' = not(x==y)，'-x * y' = (-x)*y）
  · 比较: 两侧 `prec+1`（防 `a < b < c` 链式，parse 拒绝）
  · n 元布尔: 全部 `prec`；三元: (cond/body `prec+1`, orelse `prec`)
  · 原语/宏实参: `-1`（原子上下文，永不自括）
  [重构] 2026-10-21 B：此前是"子节点自括 + 父节点再括"双机制并存 ⇒ 重复括号；
  现结构上只有一个加括号出口（本函数末尾的 `prec < min_prec`）。
"""
from __future__ import annotations

from .ir import Node, Var, Const, Call, Hole, OPERATORS

__all__ = ['expr_str']

# [重构] 2026-10-21 C1：**符号三表已删除** —— 直接读 `ir.OPERATORS[name].symbol`。
#   原 `_BIN_INFIX` / `_UNARY_WORD` / `_CMP_INFIX` 三张手写表与 ir 的名字元组靠
#   人肉同步（2026-10-08 波一 5 类投影缺陷的同源根因），现由单一声明表派生。
#   本模块只剩一张投影表 `_AST_OP_CLS`（ast 类；`not` / `ifelse` 特殊处理不入表）。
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


def expr_str(node: Node, min_prec: int = -1) -> str:
    """IR → DSL 字符串（未降级 '<invalid>' 不抛——与 v3 node_ops.expr_str 同）。

    Args:
        min_prec: 该节点所在位置要求的最低优先级（默认 -1 = 顶层/原子上下文）。
            只用门槛值表达上下文，不再由父节点拼接括号（见 `_emit`）。
    """
    try:
        return _emit(node, min_prec)
    except Exception:
        return '<invalid>'


def _emit(node: Node, min_prec: int) -> str:
    """IR → DSL 文本（**阈值单机制**：括号只有一个决策点）。

    [重构] 2026-10-21 B（治根）：原实现"父子各括一次" —— 子节点按 `prec` 发射
    时其内部已按 `prec < parent_prec` 自括一次，父节点又用 lp/rp（或 o_prec）
    判据再括一次 ⇒ `(CLOSE + OPEN) * 2` 打成 `((CLOSE + OPEN)) * 2`
    （公式库 486 条中 199 条受影响；修前 486 条 round-trip 全过，故属纯形状缺陷）。

    现统一为 precedence-climbing：
      · **父节点唯一职责** = 给孩子算门槛 `min_prec`（各分支见下）；
      · **子节点唯一职责** = 自身 `prec < min_prec` 时自括；
      · 父节点不再拼接任何括号字符串 ⇒ 结构上不可能重复。

    结合性即门槛差：左结合 → (左 `prec`, 右 `prec+1`)；右结合 `**` → 反向；
    前缀 → 操作数 `prec+1`；比较 → 两侧 `prec+1`（防链式）；n 元布尔 → `prec`；
    三元 → (cond `prec+1`, body `prec+1`, orelse `prec`)；原语实参 → `-1`。
    """
    if isinstance(node, Var):
        return node.name
    if isinstance(node, Const):
        return _const_str(node.value)
    if isinstance(node, Hole):
        return f'<{node.hint}>' if node.hint else '<>'
    if not isinstance(node, Call):
        return '<invalid>'

    name = node.name
    spec = OPERATORS.get(name)
    if spec is None:
        # 原语/宏调用 = 原子：实参各自在 -1 上下文，永不自括
        return f"{name}({', '.join(_emit(a, -1) for a in node.args)})"

    prec, kind, sym = spec.prec, spec.assoc, spec.symbol

    if kind == 'left':
        out = f'{_emit(node.args[0], prec)} {sym} {_emit(node.args[1], prec + 1)}'
    elif kind == 'right':                      # `**`（右结合）
        out = f'{_emit(node.args[0], prec + 1)} {sym} {_emit(node.args[1], prec)}'
    elif kind == 'prefix':
        operand = _emit(node.args[0], prec + 1)
        out = f'not {operand}' if name == _NOT_NAME else f'{sym}{operand}'
    elif kind == 'compare':
        # 两侧 prec+1：否则库内合法嵌套比较会被打印成链式、不可回收
        out = (f'{_emit(node.args[0], prec + 1)} {sym} '
               f'{_emit(node.args[1], prec + 1)}')
    elif kind == 'nary':
        out = f' {sym} '.join(_emit(a, prec) for a in node.args)
    elif kind == 'ternary':
        # cond/body 用 prec+1（否则三元嵌套静默改语义或不可回收）；
        # orelse 保持 prec —— 右侧结合是 Python cond_expr 的原生形态
        out = (f'{_emit(node.args[1], prec + 1)} if '
               f'{_emit(node.args[0], prec + 1)} else {_emit(node.args[2], prec)}')
    else:                                      # pragma: no cover - 声明期已封闭
        return '<invalid>'

    return f'({out})' if prec < min_prec else out



