# -*- coding: utf-8 -*-
"""
utils/ast/v4/expression.py — 表达式门面对象（求值 + 自省）
=============================================================================
[重构] 2026-10-21 S1：**门面瘦身**。原类同时承担"求值 / 自省 / 手术"三职，
手术方法又与 `surgery` 模块函数重复（两条编辑路径）——现删除类上的 8 个手术
方法（sites / param_sites / get / replace / swap / prune / mask / simplify），
树编辑**只保留 `surgery` 函数一条路**（gp/v53、mcts/v3 本来就直连函数）。
[删除] 2026-10-21 S1：`compact_grammar()`（LLM 语法出口，零生产消费）删除；
语法说明由文档承担。

门面只保留：
  · 求值：evaluate（1D）/ evaluate_ranked / evaluate_panel
  · 自省：variables / functions / depth / node_count / expr / canonical_key /
          subtree_keys
  · 构造：字符串 → parse，IR Node → 直接用（双入口）
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .compile import eval_panel, evaluate
from .ir import Node, depth as _depth, node_count as _node_count
from .parse import get_functions, get_variables, parse_expression
from .printer import expr_str as _expr_str
from .registry import make_call, make_const, make_var
from .signature import canonical_key, subtree_keys

__all__ = ['Expression', 'make_var', 'make_const', 'make_call']


class Expression:
    """v4 表达式门面对象：解析一次，多路求值 + 结构自省。

    Examples:
        >>> f = Expression('cs_rank(ts_roc(CLOSE, 20))')
        >>> panel = f.evaluate_panel(data_2d, ranked=True)
        >>> series = f.evaluate({'CLOSE': close_1d})   # 不含 cs_* 时
    """

    def __init__(self, expr):
        """expr: 表达式字符串 | IR Node（造树产出/手术产出）。"""
        self.tree: Node = parse_expression(expr) if isinstance(expr, str) \
            else expr

    # ── 求值 ──
    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """1D 直接求值（表达式不得含 cs_*）。"""
        return evaluate(self.tree, data)

    def evaluate_panel(self, data: Dict[str, np.ndarray], *,
                       ranked: bool = False, strict: bool = False
                       ) -> np.ndarray:
        """面板求值唯一入口（1D/2D 自动分流）。"""
        return eval_panel(self.tree, data, ranked=ranked, strict=strict)

    def evaluate_ranked(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        return eval_panel(self.tree, data, ranked=True)

    # ── 结构自省 ──
    @property
    def expr(self) -> str:
        """可读表达式（始终反映当前树——IR 不可变）。"""
        return _expr_str(self.tree)

    def canonical_key(self) -> str:
        """默认签名键（宏按展开式算；口径见 signature.py）。"""
        return canonical_key(self.tree)

    def subtree_keys(self, *, min_depth: int = 2, max_depth: int = 4
                     ) -> Dict[str, int]:
        return subtree_keys(self.tree, min_depth=min_depth,
                            max_depth=max_depth)

    @property
    def depth(self) -> int:
        return _depth(self.tree)

    @property
    def node_count(self) -> int:
        return _node_count(self.tree)

    @property
    def functions(self) -> List[str]:
        return get_functions(self.tree)

    @property
    def variables(self) -> List[str]:
        return get_variables(self.tree)

    def __repr__(self) -> str:
        return f'Expression({self.expr!r})'
