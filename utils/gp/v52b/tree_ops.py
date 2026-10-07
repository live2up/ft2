# -*- coding: utf-8 -*-
"""utils/gp/v52b/tree_ops.py — v52 局部树工具（算子构建器 + parent_map + walk 转发）
=============================================================================
[新增] 2026-10-07 波二（新建 gp/v52b 直接适配 ast v3）。

为什么这些件在 v52b 而不在 v3（用户 2026-10-07 拍板）：
  v52b 的目标是"直接适配 ast v3、抛开 v2 包袱"，v3 侧一行不改。v2 曾有两族
  树工具，v3 的取向是**不搬**：
    · 算子构建器 make_compare / make_boolop / make_unaryop / make_ifexp
      （v2 spec.py）—— v3 的取向是"树里直接用原生 ast 算子节点"，
      只保留 make_var / make_const / make_call 三个注册面构建器；
    · `walk_nodes` / `_parent_map`（v2 surgery.py 私有件被当契约用）——
      v3 有正式手术面 `node_ops`（walk/sites/replace/simplify/depth/expr_str），
      但**未提供父指针映射**（其内部 `_parent_index` 是私有实现）。
  故：walk 直接转发 v3 `node_ops.walk`（同一口径）；其余五件在此本地实现
  （~60 行），供 v52b 的 tree_gen / operators 使用。

纪律：本模块只做"节点构造/定位"，不含任何声明解读（那是 SearchSpace 的事）。
"""
from __future__ import annotations

import ast
from typing import Dict, List

# 遍历口径复用 v3 手术面（跳过 ctx 等元信息节点 —— 单一深度/遍历口径）
from utils.ast.v3 import walk  # noqa: F401  （本模块 __all__ 转发）

__all__ = ['walk', 'parent_map', 'make_compare', 'make_boolop',
           'make_unaryop', 'make_ifexp']


def parent_map(tree: ast.AST) -> Dict[ast.AST, ast.AST]:
    """子节点 → 父节点 映射（按节点对象为键，v52b 变异算子定位用）。

    口径说明：v2 `surgery._parent_map` 同样以**节点对象**为键（ast 节点按
    身份可哈希），故调用方 `parents.get(node)` 的写法零改动。
    注：v3 `node_ops` 无此公共出口（内部有 `_parent_index`，按 id 为键）。
    """
    return {child: node for node in walk(tree)
            for child in ast.iter_child_nodes(node)}


def make_compare(left: ast.AST, op: type, right: ast.AST) -> ast.Compare:
    """比较节点（op 传**类**，如 ast.Gt —— 与 v2 spec.make_compare 同形）。"""
    return ast.Compare(left=left, ops=[op()], comparators=[right])


def make_boolop(op: type, *values: ast.AST) -> ast.BoolOp:
    """布尔节点（op 传类，如 ast.And；values ≥ 2 —— 与 v2 同形）。"""
    if len(values) < 2:
        raise ValueError('BoolOp 至少需要 2 个操作数')
    return ast.BoolOp(op=op(), values=list(values))


def make_unaryop(op: type, operand: ast.AST) -> ast.UnaryOp:
    """一元节点（op 传类，如 ast.USub / ast.Not —— 与 v2 同形）。"""
    return ast.UnaryOp(op=op(), operand=operand)


def make_ifexp(test: ast.AST, body: ast.AST, orelse: ast.AST) -> ast.IfExp:
    """三元节点（body if test else orelse —— 与 v2 同形）。"""
    return ast.IfExp(test=test, body=body, orelse=orelse)
