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
  Constant    → 语义 token（bool/int/float 同 token：1 与 1.0、True 同键；
                str 走 repr `#'linear'`）—— 与 v4 `values.const_semantic_token`
                同规则，维护版按"不跨版本 import"纪律保留本副本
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


def _expand_macro(node: ast.AST) -> ast.AST:
    """返回宏节点的展开式副本；**非宏则原样返回入参**（纯函数，不改调用方的树）。

    [新增] 2026-10-05。使 `canonical_key` 对宏「按展开式算键」，保住
    `beta(...)` ≡ 其手写展开式的去重等价性（详见 canonical_key 说明）。
    与 `compiler._build_call` 共用同一份形参替换口径 `_substitute`。
    """
    import copy
    from .parse import _substitute
    from .registry import FUNC_REGISTRY
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        return node
    spec = FUNC_REGISTRY.get(node.func.id)
    if spec is None or not spec.is_macro:
        return node
    binding: Dict[str, ast.AST] = {}
    for p, arg in zip(spec.params, node.args):
        binding[p] = copy.deepcopy(arg)
    for kw in node.keywords:
        if kw.arg in spec.params:
            binding[kw.arg] = copy.deepcopy(kw.value)
    expanded = _substitute(copy.deepcopy(spec.template), binding)
    ast.fix_missing_locations(expanded)
    return expanded.body


def canonical_key(node: ast.AST) -> str:
    """表达式子树的规范键（交换律稳定；用于去重/监控/种子折叠）。

    [新增] 2026-10-05 **宏按展开式算键**：parse 保留宏节点后（宏与原语同形，
    便于外部算法统一写），若直接按宏名算键，则 `beta(...)` 与其手写展开式
    会得到**两个不同的键** ⇒ 结构去重把它们当两个表达式（这正是 v2 的
    行为，v3 此前靠「parse 期展开」天然规避）。现改为：遇宏节点先展开再算键，
    **保住「宏 ≡ 其手写展开式」的等价性**（§3.3 对外等同效果）。
    """
    if isinstance(node, ast.Call):
        node = _expand_macro(node)          # 宏 → 展开式（纯函数，见 _expand_macro）
    if isinstance(node, ast.Name):
        return node.id.upper()
    if isinstance(node, ast.Constant):
        # [修复] 2026-10-22 常量值域收口：enum 槽会产 `Constant('linear')`
        #   （cs_quantile.interpolation），原 `float(value)` 直接 ValueError。
        #   规则与 v4 `values.const_semantic_token` 逐条对齐：
        #   bool/int/float → repr(float(v))（True == 1 == 1.0 同 token）；
        #   str → repr(v)（带引号，与数值 token 构造上不相撞）。
        #   维护版不 import v4（跨版本依赖红线），故此处保留等价副本。
        if isinstance(node.value, str):
            return f'#{node.value!r}'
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
