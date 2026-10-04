# -*- coding: utf-8 -*-
"""
utils/ast/v3/spec.py — 表达式门面对象 + LLM 语法出口
=============================================================================
架构位置:
  消费端门面层（包依赖链最上游）: 聚合 parse / registry / compiler /
  signature 的能力为对象与方法，对外与 v2 同名 API 对齐；本身不实现
  求值与校验逻辑。

内部函数关系:
  AstExpression.__init__ → parse.parse_expression（唯一解析入口）;
  evaluate / evaluate_panel / evaluate_ranked → compiler 同名函数;
  expr / canonical_key / depth / node_count / functions / variables
    → signature.canonical_key + parse 结构自省四件。
  make_call → registry.SearchSpace.check_call（造树期 arity 闸，声明即契约）;
  grammar_spec_compact → 读 FUNC_CATEGORIES / MACROS / valid_var_prefixes
    生成 LLM 语法说明（宏是合法语法的一部分）。

[新增] 2026-10-04 ast v3。AstExpression 与 v2 同名同核心方法（evaluate /
evaluate_ranked），消费端迁移近似零成本；v3 附加 canonical_key（签名一套）。
"""
from __future__ import annotations

import ast
from typing import Dict, List

import numpy as np

from .compiler import eval_panel, evaluate
from .errors import DSLError
from .parse import get_functions, get_variables, parse_expression, \
    tree_depth, tree_node_count
from .registry import FUNC_CATEGORIES, FUNC_REGISTRY, MACROS, \
    valid_var_prefixes
from .signature import canonical_key

__all__ = ['AstExpression', 'grammar_spec_compact',
           'make_var', 'make_const', 'make_call']


class AstExpression:
    """v3 表达式门面对象：解析一次，多路求值 + 结构自省。

    Examples:
        >>> f = AstExpression('cs_rank(ts_roc(CLOSE, 20))')
        >>> panel = f.evaluate_panel(data_2d, ranked=True)
        >>> series = f.evaluate({'CLOSE': close_1d})   # 不含 cs_* 时
    """

    def __init__(self, expr):
        self._expr = expr if isinstance(expr, str) else None
        self.tree = parse_expression(expr) if isinstance(expr, str) else expr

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
        return self._expr if self._expr is not None else ast.dump(self.tree)

    def canonical_key(self) -> str:
        return canonical_key(self.tree.body)

    @property
    def depth(self) -> int:
        return tree_depth(self.tree.body)

    @property
    def node_count(self) -> int:
        return tree_node_count(self.tree.body)

    @property
    def functions(self) -> List[str]:
        return get_functions(self.tree)

    @property
    def variables(self) -> List[str]:
        return get_variables(self.tree)

    def __repr__(self) -> str:
        return f'AstExpression({self.expr!r})'


# ============================================================
# 造树器（GP 引擎直造 AST 用；只保留有实证需求的三个）
# ============================================================

def make_var(name: str) -> ast.Name:
    return ast.Name(id=name.upper(), ctx=ast.Load())


def make_const(value: float) -> ast.Constant:
    return ast.Constant(value=float(value))


def make_call(name: str, args: list, keywords: dict = None) -> ast.Call:
    """name 须已注册（声明即契约：造树期即过 arity 闸）。"""
    from .registry import SearchSpace
    if name not in FUNC_REGISTRY:
        raise DSLError(f'未注册的函数: {name}')
    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()),
                    args=list(args),
                    keywords=[ast.keyword(arg=k, value=v)
                              for k, v in (keywords or {}).items()])
    space = SearchSpace(functions={name}, variables=None)
    space.check_call(name, len(node.args) + len(node.keywords))
    return node


# ============================================================
# LLM 语法出口（紧凑格式；带宏列表 —— v3 宏是合法语法的一部分）
# ============================================================

def grammar_spec_compact() -> str:
    lines = ['# AST DSL Compact Grammar (v3)', '', '## Syntax',
             'Python infix: + - * / > < >= <= and or not, a if cond else b',
             'Functions: func(arg1, arg2, kw=val)',
             'Variables: ALL_CAPS, window param: d', '',
             '## Functions (%d total, by search category)'
             % len(FUNC_REGISTRY)]
    for cat in sorted(FUNC_CATEGORIES):
        names = sorted(FUNC_CATEGORIES[cat])
        lines.append(f'  {cat}: ' + ', '.join(names))
    if MACROS:
        lines.append('')
        lines.append('## Macro seeds (展开为普通表达式; GP/MCTS 种子用)')
        for m in MACROS.values():
            lines.append(f'  {m.name}({", ".join(m.params)}): {m.description}'
                         f'  [pool={list(m.param_pool) if m.param_pool else "-"}]')
    lines.append('')
    lines.append('## Variables (%d prefixes)' % len(valid_var_prefixes()))
    cats: Dict[str, List[str]] = {}
    for p in valid_var_prefixes():
        from .registry import get_var_category
        cats.setdefault(get_var_category(p), []).append(p)
    for cat in sorted(cats):
        lines.append(f'  {cat}: ' + ', '.join(sorted(cats[cat])))
    return '\n'.join(lines)
