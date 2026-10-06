# -*- coding: utf-8 -*-
"""
utils/ast/v31/signature.py — 签名原料 + 默认键（拍板 D8=①）
=============================================================================
[新增] 2026-10-06 astv31 阶段 1。

分工（D8=①）: 引擎出**原料 + 一个默认键**，签名口径族（去参数/交换律/
结构骨架）由消费侧用原料组装（`utils/search`，C3 策略不内置）。

默认键语义（v31 新键空间，与 v3 canonical_key 的**继承关系**）:
  · 宏按**展开式**算键（parse._expand_macro，三层同源）——保住
    `beta(...)` ≡ 其手写展开式的去重等价（v3 2026-10-05 决策延续）
  · Const 按 float 值入键（1 与 1.0 同键）；Var 大写；Call 名字 + 子键
  · 交换律算子（ir.COMMUTATIVE_OPS = add/mul/eq/ne/and/or）先递归取
    子键再排序（A+B ≡ B+A，v3 P2-11 修复口径延续）

性能: IR frozen + 构造期缓存 hash——键的底层原料天然 O(1) 起步；
如需更强（共享子树键缓存），二期加 interning 后按身份记忆化。
"""
from __future__ import annotations

from typing import Dict

from .ir import Node, Var, Const, Call, COMMUTATIVE_OPS, depth as _depth
from .parse import _expand_macro

__all__ = ['canonical_key', 'subtree_keys']


def canonical_key(node: Node) -> str:
    """表达式子树的规范键（交换律稳定；默认键/缓存键推荐载体）。

    与 v3 键形差异（记录在案）: 算子在 v31 是 Call('add',…)，键为
    `add(k1,k2)`（v3 为 `(Add:k1|k2)`）；去参数/骨架等口径族不在本函数。
    """
    if isinstance(node, Call):
        node = _expand_macro(node)             # 宏 → 展开式（纯函数）
    if isinstance(node, Var):
        return node.name.upper()
    if isinstance(node, Const):
        return f'#{float(node.value)!r}'
    if isinstance(node, Call):
        ks = [canonical_key(a) for a in node.args]
        if node.name in COMMUTATIVE_OPS:
            ks = sorted(ks)
        return f"{node.name}({','.join(ks)})"
    return f'(?{type(node).__name__})'


def subtree_keys(tree: Node, *, min_depth: int = 2,
                 max_depth: int = 4) -> Dict[str, int]:
    """收集真深度在 [min_depth, max_depth] 的子树规范键 → 计数表。

    （频繁子树回避/结构去重共用；键空间由构造保证一致。）
    """
    out: Dict[str, int] = {}

    def _walk(node: Node) -> None:
        d = _depth(node)
        if d > max_depth:
            return
        if min_depth <= d <= max_depth:
            k = canonical_key(node)
            out[k] = out.get(k, 0) + 1
        if isinstance(node, Call) and node.args:
            for a in node.args:
                _walk(a)

    _walk(tree)
    return out
