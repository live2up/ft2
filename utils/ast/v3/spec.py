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
from .node_ops import expr_str, param_sites as _param_sites, \
    replace as _replace, simplify as _simplify, sites as _sites
from .parse import get_functions, get_variables, parse_expression, \
    tree_depth, tree_node_count
from .registry import FUNC_CATEGORIES, FUNC_REGISTRY, MACROS, \
    make_call, make_const, make_var, valid_var_prefixes
from .signature import canonical_key, subtree_keys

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
        """expr: 表达式字符串 | ast.Expression | 任意子树节点（造树产出）。

        [新增] 2026-10-04 接受裸子树 —— 消费端「build_call 造树 → 立刻包成
        身份对象求值」是闭环必需，故补位置信息（求值链不读 lineno，但
        unparse / compile / 调试需要它齐整）。
        """
        self._expr = expr if isinstance(expr, str) else None
        if isinstance(expr, str):
            self.tree = parse_expression(expr)
        elif isinstance(expr, ast.Expression):
            self.tree = expr
        else:
            self.tree = ast.Expression(body=expr)
            for n in ast.walk(self.tree):
                if not hasattr(n, 'lineno'):
                    n.lineno, n.col_offset = 1, 0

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
        """可读表达式（[新增] 始终反映当前树 —— 手术后就地生效，不留旧串）。"""
        return expr_str(self.tree)

    def canonical_key(self) -> str:
        """精确去重 key（交换律稳定；常量字面量参与键）。"""
        return canonical_key(self.tree.body)

    def subtree_keys(self, *, min_depth: int = 2, max_depth: int = 4
                     ) -> Dict[str, int]:
        """真深度窗口内的子树键计数（频繁子树回避 / 结构去重）。"""
        return subtree_keys(self.tree, min_depth=min_depth,
                            max_depth=max_depth)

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

    # ── 手术（[新增] 2026-10-04 身份面自带改写：消费端不再直接摸 tree） ──
    def sites(self, mode: str = 'any') -> list:
        """可替换子树位（mode: any/value/bool；自动排除函数名位）。"""
        return _sites(self.tree, mode)

    def param_sites(self, space=None) -> list:
        """标量参数位：(Call 节点, 槽序号, 实参节点)，按声明 data_args 判定。"""
        return _param_sites(self.tree, space)

    def replace(self, old: ast.AST, new: ast.AST, *, guard=None) -> bool:
        """替换子树（护栏见 node_ops.replace）；成功后本对象即新表达式。"""
        ok = _replace(self.tree, old, new, guard=guard)
        if ok:
            self._expr = None      # 原始串失效 → expr 改为按树重算
        return ok

    def simplify(self):
        """结构恒等化（就地）；返回 self 便于链式。"""
        _simplify(self.tree)
        self._expr = None
        return self

    def __repr__(self) -> str:
        return f'AstExpression({self.expr!r})'


# ============================================================
# 造树器已迁至 registry（2026-10-04）——声明层持有「怎么造」，
#   make_var/make_const/make_call 经包契约面从 registry 导出，
#   本模块顶部 __all__ 保留同名转发（旧导入路径不断）。
# ============================================================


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
            # [S1-1] 2026-10-05 槽声明是唯一真相：宏清单从 `spec.slots` 投影
            #   （旧实现读 `param_pool`，该字段已随显式 slots 删除）。
            slot_txt = ', '.join(
                f'{s.name}:{s.kind}'
                + (f'∈{list(s.pool)}' if s.pool else
                   (f'∈[{s.min}, {s.max}]' if s.min is not None or s.max is not None
                    else ''))
                for s in m.slots) or '-'
            lines.append(f'  {m.name}({", ".join(m.params)}): {m.description}'
                         f'  [slots {slot_txt}]')
    lines.append('')
    lines.append('## Variables (%d prefixes)' % len(valid_var_prefixes()))
    cats: Dict[str, List[str]] = {}
    for p in valid_var_prefixes():
        from .registry import get_var_category
        cats.setdefault(get_var_category(p), []).append(p)
    for cat in sorted(cats):
        lines.append(f'  {cat}: ' + ', '.join(sorted(cats[cat])))
    return '\n'.join(lines)
