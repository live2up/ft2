# -*- coding: utf-8 -*-
"""
utils/ast/v4/expression.py — 表达式门面对象 + LLM 语法出口
=============================================================================
[重命名] 2026-10-08 spec.py → expression.py：v4 抛历史包袱（用户拍板）——
  原名是 v3 版图遗产（v3 spec.py 装"规格对象"），本模块实际装的是
  Expression 门面，改名表意化并对齐 factor 系 expression.py 门面模块
  惯例；唯一 import 方是 __init__.py，子模块层零外部消费。
[重命名] 2026-10-08 AstExpression → Expression + grammar_spec_compact →
  compact_grammar：**v4 命名独立于 ast v3**（用户拍板口径："v4 内部用 IR，
  命名规范不该被 v3 影响"）。两个名字都是 v3 同名遗产：`AstExpression`
  里的 "Ast" 指 Python `ast` 表示（v3 用 `ast.Expression`），而 v4 的树是
  **自有 frozen IR**（`Var`/`Const`/`Call`）——"Ast" 在 v4 已无所指；
  `grammar_spec_compact` 的 "spec" 对应已删除的 v3 `spec.py`。
  实测两个名字在 v4 侧**零外部消费端**（`git grep "from utils.ast.v4 import
  AstExpression"` 为空；全库同名命中皆为 v2/v3 自己的导入）⇒ 独立化成本=0，
  只改本模块 + `__init__.py` 契约面 + 回归 + 手册。
  注：docstring 的 v3 parity 备注保留——v3 仍是**数值/行为语义** parity 锚，
  本次独立的是**命名**，不是求值语义。
[新增] 2026-10-06 astv4 阶段 1。门面类核心方法与 v3 同名同核心方法
（evaluate / evaluate_ranked），差异:

  · tree 是 **IR Node**（v3 是 ast.Expression）——stage 3 消费端适配点
  · 手术方法**返回新对象**（IR 纯函数；v3 就地改写）——replace 命中
    护栏返回 None（v3 返回 False），其余返回新 AstExpression
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from . import surgery as _surg
from .compile import eval_panel, evaluate
# [调整] 2026-10-08 v4 独立命名：parse 层的 tree_depth / tree_node_count
#   别名已删，深度 / 节点数直用正名 ir.depth / ir.node_count
from .ir import (Node, Var, Const, Call,
                 depth as _depth, node_count as _node_count)
from .parse import get_functions, get_variables, parse_expression
from .printer import expr_str as _expr_str
from .signature import canonical_key, subtree_keys
from .registry import FUNC_CATEGORIES, CALLABLES, MACROS, \
    make_call, make_const, make_var, valid_var_prefixes

__all__ = ['Expression', 'compact_grammar',
           'make_var', 'make_const', 'make_call']


class Expression:
    """v4 表达式门面对象：解析一次，多路求值 + 结构自省 + 手术。

    Examples:
        >>> f = Expression('cs_rank(ts_roc(CLOSE, 20))')
        >>> panel = f.evaluate_panel(data_2d, ranked=True)
        >>> series = f.evaluate({'CLOSE': close_1d})   # 不含 cs_* 时
    """

    def __init__(self, expr):
        """expr: 表达式字符串 | IR Node（造树产出/手术产出）。

        [拍板] 2026-10-08 构造参数保持 `expr`（用户）：其语义是"表达式，串或树"，
        比 `expr_text` 宽；`parse_expression(expr_text)` 的形参仅指字符串文本，
        两者分工不同，不属同一语义、不需要同名统一。
        """
        self._expr = expr if isinstance(expr, str) else None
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
        """可读表达式（始终反映当前树——IR 不可变，手术后即新对象）。"""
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

    # ── 手术（纯函数：返回新对象 / None = 护栏拒绝）──
    def sites(self, mode: str = 'any') -> list:
        """可替换子树位的路径（mode: any/value/bool）。"""
        return _surg.sites(self.tree, mode)

    def param_sites(self, space=None) -> list:
        """标量参数位：(path, 槽序号) 列表（宏整块不透明）。"""
        return _surg.param_sites(self.tree, space)

    def get(self, path) -> 'Node':
        """取路径处的子树。"""
        return _surg.get(self.tree, path)

    def replace(self, path, new: Node, *, guard=None) -> Optional['Expression']:
        """替换子树；成功返回新 Expression，护栏拒绝返回 None。"""
        out = _surg.replace(self.tree, tuple(path), new, guard=guard)
        return None if out is None else Expression(out)

    def swap(self, p1, p2) -> 'Expression':
        return Expression(_surg.swap(self.tree, tuple(p1), tuple(p2)))

    def prune(self, path, terminal: Optional[Node] = None) -> 'Expression':
        return Expression(_surg.prune(self.tree, tuple(path), terminal))

    def mask(self, path, hint: str = '') -> 'Expression':
        return Expression(_surg.mask(self.tree, tuple(path), hint))

    def simplify(self) -> 'Expression':
        return Expression(_surg.simplify(self.tree))

    def __repr__(self) -> str:
        return f'Expression({self.expr!r})'


# ============================================================
# LLM 语法出口（紧凑格式；宏是合法语法的一部分——与 v3 同形态）
# ============================================================

def compact_grammar() -> str:
    """生成 LLM 语法说明（函数分类 + 宏槽声明 + 变量分类 + 算子语法）。"""
    lines = ['# AST DSL Compact Grammar (v4)', '', '## Syntax',
             'Python infix: + - * / // % ** > < >= <= == != and or not, '
             'a if cond else b',
             'Functions: func(arg1, arg2, kw=val)（kw 在 lowering 期归位）',
             'Variables: ALL_CAPS, window param: d', '',
             '## Functions (%d total, by search category)'
             % len(CALLABLES)]
    for cat in sorted(FUNC_CATEGORIES):
        names = sorted(FUNC_CATEGORIES[cat])
        lines.append(f'  {cat}: ' + ', '.join(names))
    if MACROS:
        lines.append('')
        lines.append('## Macro seeds (展开为普通表达式; GP/MCTS 种子用)')
        for m in MACROS.values():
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
