# -*- coding: utf-8 -*-
"""
utils/search/keys.py — 表达式签名键族（统一收拢点）
=============================================================================
[新增] 2026-10-22 C 方案（v4 最小核 + search 适配层，用户拍板）：
  键族是搜索系语义（缓存/去重/相似度/频繁子树回避），不属于 v4 核的
  表示层承诺，统一收拢到本模块：

  · canonical_key / subtree_keys —— 自 `utils/ast/v4/signature.py` 迁入
    （原文件删除；**实现原样、键形不变**，v53/mcts 进程内缓存零影响）。
  · structural_key / structural_subtree_keys —— 自 `utils/mcts/v3/ops.py`
    迁入（变量匿名 + 常数舍 4 位的结构同构口径）。
    [调整] 2026-10-22 二期：常量分量改走 `values.const_semantic_token`（先按 IR 判等
    归一、再粗化），不再自行判 bool/int/float/str，也不截断字符串。

三键分工（mcts/v3 头注释"三键分工显式化"口径延续）：
  精确语义键（canonical_key，保留变量名） → 缓存/查重/谱系签名；
  结构同构键（structural_key）            → 最优池去重/相似度折扣/频繁子树回避；
  两者语义正交、不可互相替代。

[依赖形态] ast 适配层：顶层 import `utils.ast.v4` 契约面是本职。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from utils.ast.v4 import (COMMUTATIVE_OPS, Call, Const, Node, Var,
                          const_semantic_token, depth, expand_macro)
# [调整] 2026-10-28 双向契约（用户拍板 3 项·整体下）：`Hole` 已出契约面
#   （零真实消费，按 R-d 降内部类型）。键族对 Hole 的分支是"含洞树键形"的
#   **预留**分支，本期改为显式内部依赖；部分表达式整体上线时再随 mask 一并
#   回契约面（连同真实消费方）。
from utils.ast.v4.ir import Hole

__all__ = ['canonical_key', 'subtree_keys',
           'structural_key', 'structural_subtree_keys']


def canonical_key(node: Node) -> str:
    """表达式子树的规范键（交换律稳定；默认键/缓存键推荐载体）。

    键形（v4 键空间，与 v3 canonical_key 的继承关系记录在案）：
      · 宏按**展开式**算键（expand_macro，三层同源）——保住
        `beta(...)` ≡ 其手写展开式的去重等价
      · Const 走 **`values.const_semantic_token`**（唯一规则）：bool/int/float
        同 token（`1.0`，与 IR `__eq__` 的 `True == 1 == 1.0` 同口径）、
        str 走 `repr`（`#'linear'`，与数值 token 构造上不相撞）；
        Var 大写；Call 名字 + 子键
      · 交换律算子（COMMUTATIVE_OPS = add/mul/eq/ne/and/or）先递归取
        子键再排序（A+B ≡ B+A）
    算子在 v4 是 Call('__op_add',…)，键为 `__op_add(k1,k2)`（v3 为 `(Add:k1|k2)`）。
    """
    if isinstance(node, Call):
        node = expand_macro(node)              # 宏 → 展开式（纯函数）
    if isinstance(node, Var):
        return node.name.upper()
    if isinstance(node, Const):
        # [重构] 2026-10-22 常量值域收口：token 一律由
        #   `values.const_semantic_token` 决定 —— 规则只有一处，本模块不再
        #   自行判断常量类型（此前 `float(value)` 遇枚举槽字符串必崩，正是
        #   "六个消费点各写一套值域假设"的一个症状）。
        #   不变式：Const(a) == Const(b) ⟹ token 相同（True/1/1.0 同 token）。
        return f'#{const_semantic_token(node.value)}'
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
        d = depth(node)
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


def structural_key(tree: Node,
                   _var_map: Optional[dict] = None) -> str:
    """结构同构键（v4 IR）：变量按首现顺序匿名（V0/V1…）+ 常量归一后舍 4 位。

    常量口径（2026-10-22 二期）：**先按 IR 判等归一，再粗化** ——
    `True ≡ 1 ≡ 1.0`（同 token `'1.0'`）、`-0.0 ≡ 0.0`、str 走 `repr` 不截断。
    不变式：`Const(a) == Const(b)` ⟹ 两者在本键中的常量分量相同
    （结构键可以**粗**＝不同的值可能同键，但不得把相等的值判成不同结构）。

    与 v2 `SubtreeHasher.compute` 的差异：产物是**可读结构串**而非 sha256
    前 16 位（键空间由构造保证一致，可读性利于人工审查）；交换律算子
    （add/mul/eq/ne/and/or）子键排序（A+B ≡ B+A 同键）。
    `_var_map` 供子树复用同一张匿名表（频繁子树监控用），外部勿传。
    """
    own = _var_map is None
    if own:
        _var_map = {}

    def _key(node: Node) -> str:
        if isinstance(node, Var):
            name = node.name.upper()
            if name not in _var_map:
                _var_map[name] = f'V{len(_var_map)}'
            return _var_map[name]
        if isinstance(node, Const):
            # [重构] 2026-10-22 二期（常量值域收口）：常量先按 **IR 判等口径归一**，
            #   再做 4 位粗化。结构键允许"粗"（round 4 位），但**不得把 IR 判等为
            #   同一节点的值判成不同结构**：
            #     · True ≡ 1 ≡ 1.0  → 同为 '1.0'（原实现 True vs CONST_1.0 分叉）
            #     · -0.0 ≡ 0.0      → 同为 '0.0'（原实现 CONST_-0.0 分叉）
            #     · str 不再截断 20 字符（原实现长串前缀相同会误合并）
            if isinstance(node.value, str):
                return f'CONST_{const_semantic_token(node.value)}'
            return f'CONST_{const_semantic_token(round(float(node.value), 4))}'
        if isinstance(node, Call):
            ks = [_key(a) for a in node.args]
            if node.name in COMMUTATIVE_OPS:
                ks = sorted(ks)
            return f'{node.name}({",".join(ks)})'
        if isinstance(node, Hole):
            return f'Hole({node.hint})'
        return type(node).__name__

    return _key(tree)


def structural_subtree_keys(tree: Node, *, min_depth: int = 2,
                            max_depth: int = 4) -> List[str]:
    """真深度 ∈ [min_depth, max_depth] 的子树结构键列表（含重复出现）。

    v2 `SubtreeHasher.extract_all_subtrees` 的 IR 等价物：深度口径换
    v4 `depth`（叶=1），区间语义不变（中段子树，排除琐碎叶/整树）。
    频繁子树监控 / 相似度折扣共用。
    """
    out: List[str] = []

    def _rec(node: Node) -> None:
        d = depth(node)
        if d > max_depth:
            return
        if d >= min_depth:
            out.append(structural_key(node))
        if isinstance(node, Call):
            for a in node.args:
                _rec(a)

    _rec(tree)
    return out
