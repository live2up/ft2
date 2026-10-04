# -*- coding: utf-8 -*-
"""
utils/ast/v3/signature.py — 单一 canonical 签名（子树去重/频繁项监控共用）
=============================================================================
架构位置:
  结构签名单一实现（v3「签名一套」，v2 SubtreeHasher/_node_depth 双口径
  的收敛终点）。近叶子模块: 仅在函数内延迟 import parse.tree_depth；
  消费方: spec.AstExpression.canonical_key 与 MCTS 子树监控/去重。

内部函数关系:
  canonical_key 按 AST 节点类型递归产出规范键；交换律算子（
  _COMMUTATIVE_BINOPS/_COMMUTATIVE_CMPOPS/_COMMUTATIVE_BOOLOPS）先递归
  取子键再排序，保证 A+B ≡ B+A。
  subtree_keys 遍历整树，用 parse.tree_depth 判定真深度窗口
  [min_depth, max_depth]，窗口内子树调 canonical_key 计数 —— 注册与
  查询两侧共用本函数，键空间由构造保证一致。

[新增] 2026-10-04 ast v3（架构提案：签名一套）。

v2 在案病灶在本实现中结构性消除:
  · P2-11 SubtreeHasher 交换律不稳定（先按遍历序编号再排序）→
    v3 对交换律算子（+/×/and/or/==/!=）**先递归取子键再排序**，天然稳定；
  · P2-31(b) _node_depth 返回 BFS 序号 → v3 tree_depth 是真深度
    （parse.tree_depth 同一实现，两处不再有第二套口径）。

规则:
  Name        → 大写名
  Constant    → 数值字面量（1 与 1.0 同键）
  Call        → name(子键…;k=v…)，kwargs 按名排序
  BinOp       → 交换律算子：sort(左键,右键)；否则 (op,左,右) 有序
  Compare/BoolOp/UnaryOp/IfExp → 结构化前缀 + 子键
"""
from __future__ import annotations

import ast
from typing import Dict, List, Tuple

__all__ = ['canonical_key', 'subtree_keys']

_COMMUTATIVE_BINOPS = (ast.Add, ast.Mult)
_COMMUTATIVE_CMPOPS = (ast.Eq, ast.NotEq)
_COMMUTATIVE_BOOLOPS = (ast.And, ast.Or)


def canonical_key(node: ast.AST) -> str:
    """表达式子树的规范键（交换律稳定；用于去重/监控/种子折叠）。"""
    if isinstance(node, ast.Name):
        return node.id.upper()
    if isinstance(node, ast.Constant):
        return f'#{float(node.value)!r}'
    if isinstance(node, ast.Call):
        args = ','.join(canonical_key(a) for a in node.args)
        kws = ';'.join(f'{kw.arg}={canonical_key(kw.value)}'
                       for kw in sorted(node.keywords, key=lambda k: k.arg or ''))
        return f'{node.func.id}({args}{";" + kws if kws else ""})'
    if isinstance(node, ast.BinOp):
        lk, rk = canonical_key(node.left), canonical_key(node.right)
        if isinstance(node.op, _COMMUTATIVE_BINOPS):
            lk, rk = sorted((lk, rk))
        return f'({type(node.op).__name__}:{lk}|{rk})'
    if isinstance(node, ast.Compare):
        lk, rk = canonical_key(node.left), canonical_key(node.comparators[0])
        if isinstance(node.ops[0], _COMMUTATIVE_CMPOPS):
            lk, rk = sorted((lk, rk))
        return f'({type(node.ops[0]).__name__}:{lk}|{rk})'
    if isinstance(node, ast.BoolOp):
        ks = sorted(canonical_key(v) for v in node.values)
        return f'({type(node.op).__name__}:' + '|'.join(ks) + ')'
    if isinstance(node, ast.UnaryOp):
        return f'(u{type(node.op).__name__}:{canonical_key(node.operand)})'
    if isinstance(node, ast.IfExp):
        return (f'(if:{canonical_key(node.test)}?{canonical_key(node.body)}'
                f':{canonical_key(node.orelse)})')
    return f'(?{type(node).__name__})'


def subtree_keys(tree: ast.Expression, *, min_depth: int = 2,
                 max_depth: int = 4) -> Dict[str, int]:
    """收集真深度在 [min_depth, max_depth] 的子树规范键 → 计数表。

    [用途] MCTS 频繁子树回避（v2 P2-31 的注册/查询两侧共用本函数 ——
    键空间由构造保证一致）。
    """
    from .parse import tree_depth

    out: Dict[str, int] = {}

    def _walk(node: ast.AST) -> None:
        d = tree_depth(node)
        if d > max_depth:
            return
        if min_depth <= d <= max_depth:
            k = canonical_key(node)
            out[k] = out.get(k, 0) + 1
        for _, v in ast.iter_fields(node):
            for child in (v if isinstance(v, list) else [v]):
                if isinstance(child, ast.AST):
                    _walk(child)

    _walk(tree.body)
    return out
