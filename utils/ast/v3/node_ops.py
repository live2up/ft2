# -*- coding: utf-8 -*-
"""
utils/ast/v3/node_ops.py — AST 手术原语（v3 消费面 · 结构层）
=============================================================================
架构位置:
  v3 对外的结构手术面，与声明面（SearchSpace）、身份面（AstExpression）并列。
  上游: parse.tree_depth（真深度唯一口径）+ registry（param_sites 读声明）；
  下游: spec.AstExpression、将来的消费端造树/变异/交叉。
  纯结构操作 + 声明感知的可换位判定，不含任何搜索策略。

内部关系: walk（全树，跳 ctx）→ sites/param_sites；same（结构判等）；
  replace（安全替换）依赖 _parent_index/_slot_of/_is_numeric_const；
  simplify（恒等化，就地改写）；expr_str/depth 为读取口。

[新增] 2026-10-04 ast v3 接口原子化 —— 手术面独立成契约。

与 utils/ast/surgery.py 的关系:
  · surgery 是**旧消费端过渡件**（8 私有名 × 15 模块，公共名零消费，
    见 astv2升级.md P2-20）；本模块是 v3 正式手术契约面。
  · 语义大体对齐，本模块两处刻意更强:
    ① param_sites 按**声明 data_args** 判参数位；surgery 的
      _is_int_arg_position 只认「位置>0 且值为 int」，float 标量位裸奔
      （P2-10）→ 子树塞进浮点参数位会在求值期抛 TypeError。
    ② replace 内部**深拷贝入参 + fix_missing_locations**；surgery 两者皆无
      （P2-15：跨树共享污染 / 缺位置信息使 compile() 失败）。
  · 不反向 import surgery（过渡层不进 v3 依赖）。simplify 规则约 40 行
    有意并存：surgery 随消费端升级一并废弃，不做同步维护。

replace 三道护栏:
  1. Call.func 名称位不可换（换掉等于换函数）
  2. 标量参数位只接受数值 Constant（bool 也不算）
  3. 入参深拷贝 + 位置修复 → 不污染来源树、可直接 compile()
"""
from __future__ import annotations

import ast
import copy
from typing import Callable, Iterator, List, Optional, Tuple

__all__ = ['walk', 'walk_opaque_macros', 'depth', 'expr_str', 'same',
           'sites', 'param_sites', 'replace', 'simplify']

Guard = Callable[[ast.AST, ast.AST], bool]

# 可换子树位分档（与旧 _collect_replaceable 的 mode 同义）
_MODES = {
    'any': (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare,
            ast.IfExp, ast.Call, ast.Name, ast.Constant),
    'value': (ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant,
              ast.IfExp),
    'bool': (ast.BoolOp, ast.Compare, ast.UnaryOp, ast.Call),
}


# ============================================================
# 遍历 / 读取 / 判等
# ============================================================

def walk(node: ast.AST) -> Iterator[ast.AST]:
    """全树遍历（跳过 ctx 等元信息节点——它们不是语义内容）。"""
    todo = [node]
    while todo:
        cur = todo.pop()
        yield cur
        for field, value in ast.iter_fields(cur):
            if field == 'ctx':
                continue
            if isinstance(value, list):
                todo.extend(v for v in value if isinstance(v, ast.AST))
            elif isinstance(value, ast.AST):
                todo.append(value)


def _is_macro_call(node: ast.AST) -> bool:
    """是否宏调用节点（`FuncSpec.is_macro` 的结构侧判定）。"""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        return False
    from .registry import FUNC_REGISTRY
    spec = FUNC_REGISTRY.get(node.func.id)
    return bool(spec is not None and spec.is_macro)


def walk_opaque_macros(node: ast.AST) -> Iterator[ast.AST]:
    """遍历，但**不进入宏体的内部节点**（宏体对外不透明）。

    [新增] 2026-10-05。宏在 parse 后**保留为树节点**（与原语同形，便于
    「宏 ≈ 可派生原语」+ 外部算法统一写），因此需要一个「看不见宏体内部」的
    遍历视角，供 `sites` / `param_sites` 使用。

    理由（用户定调「宏的算法不需要透明」）：变异算子对宏应当**整块操作**。
    若进入宏体，`ts_mean(beta(CLOSE,VOLUME,60), 10)` 会暴露 3 个参数位
    （ts_cov.d / ts_std.d / ts_mean.d），参数变异可能只改一半 ⇒ 撕裂
    「协方差窗口 = 波动率窗口」这一 beta 语义。不透明 ⇒ 只暴露 beta 的 d
    与 ts_mean 的 d 共 2 位，beta 参数**绑在一起动**。
    """
    todo = [node]
    while todo:
        cur = todo.pop()
        yield cur
        if _is_macro_call(cur):
            continue                      # 宏体整体跳过（不透明）
        for field, value in ast.iter_fields(cur):
            if field == 'ctx':
                continue
            if isinstance(value, list):
                todo.extend(v for v in value if isinstance(v, ast.AST))
            elif isinstance(value, ast.AST):
                todo.append(value)


def depth(node: ast.AST) -> int:
    """真实深度（转发 parse.tree_depth —— 全 v3 唯一深度口径）。"""
    from .parse import tree_depth
    return tree_depth(node)


def expr_str(tree: ast.AST) -> str:
    """表达式字符串（unparse 优先，失败降级 '<invalid>' 不抛）。"""
    try:
        return ast.unparse(tree.body if isinstance(tree, ast.Expression) else tree)
    except Exception:
        return '<invalid>'


def same(a: ast.AST, b: ast.AST) -> bool:
    """结构判等（比 unparse 快；Constant/Name 快路径，其余逐字段比）。"""
    if type(a) is not type(b):
        return False
    if isinstance(a, ast.Constant):
        return a.value == b.value
    if isinstance(a, ast.Name):
        return a.id == b.id
    if isinstance(a, ast.BinOp):
        return (type(a.op) is type(b.op) and same(a.left, b.left)
                and same(a.right, b.right))
    if isinstance(a, ast.UnaryOp):
        return type(a.op) is type(b.op) and same(a.operand, b.operand)
    if isinstance(a, ast.BoolOp):
        return (type(a.op) is type(b.op) and len(a.values) == len(b.values)
                and all(same(x, y) for x, y in zip(a.values, b.values)))
    if isinstance(a, ast.Compare):
        return (len(a.ops) == len(b.ops)
                and all(type(o1) is type(o2) for o1, o2 in zip(a.ops, b.ops))
                and same(a.left, b.left)
                and all(same(x, y) for x, y in zip(a.comparators, b.comparators)))
    if isinstance(a, ast.IfExp):
        return (same(a.test, b.test) and same(a.body, b.body)
                and same(a.orelse, b.orelse))
    if isinstance(a, ast.Call):
        return (isinstance(b.func, ast.Name) and a.func.id == b.func.id
                and len(a.args) == len(b.args)
                and all(same(x, y) for x, y in zip(a.args, b.args)))
    return ast.dump(a) == ast.dump(b)


# ============================================================
# 可换位判定
# ============================================================

def sites(tree: ast.AST, mode: str = 'any') -> List[ast.AST]:
    """可替换的语义子树位（自动排除 Call.func 名称位）。

    mode: 'any' 全部 / 'value' 产数值 / 'bool' 产布尔。
    [注意] 本函数**不排除参数位**——标量位「可换但只接受数值常量」由
    replace 的护栏判定；「哪些位是参数位」用 param_sites 交叉查询。
    """
    kinds = _MODES.get(mode, _MODES['any'])
    func_names = {id(n.func) for n in walk_opaque_macros(tree)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return [n for n in walk_opaque_macros(tree)
            if isinstance(n, kinds) and id(n) not in func_names]


def param_sites(tree: ast.AST, space=None
                ) -> List[Tuple[ast.Call, int, ast.AST]]:
    """标量参数位清单：(Call 节点, 槽序号 0-based, 实参节点)。

    space: SearchSpace（推荐，尊重其函数范围）；None = 读全局注册表。
    判定口径 = 声明的 data_args（**不是**「位置>0 且值为 int」），故 float
    标量位同样受保护（修旧 surgery 的 P2-10）。

    [新增] 2026-10-05 **宏与原语同形**：宏节点本身是一个 Call，按其
      `FuncSpec.data_args` 判参数位 ⇒ 与原语同一套代码路径，无需特判。
      且遍历用 `walk_opaque_macros` —— **不进入宏体内部**（用户定调「宏的
      算法不需要透明」），故 `ts_mean(beta(CLOSE,VOLUME,60), 10)` 只暴露
      beta 的 d 与 ts_mean 的 d **两个**位，beta 参数绑在一起动。
    """
    if space is not None:
        getter = space.functions.get
    else:
        from .registry import FUNC_REGISTRY
        getter = FUNC_REGISTRY.get
    out: List[Tuple[ast.Call, int, ast.AST]] = []
    for node in walk_opaque_macros(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        spec = getter(node.func.id)
        if spec is None:
            continue
        for i, arg in enumerate(node.args):
            if i >= spec.data_args:
                out.append((node, i - spec.data_args, arg))
    return out


# ============================================================
# 手术
# ============================================================

def _parent_index(tree: ast.AST) -> dict:
    return {id(child): node for node in walk(tree)
            for child in ast.iter_child_nodes(node)}


def _is_func_name_position(parent: ast.AST, old: ast.AST) -> bool:
    return isinstance(parent, ast.Call) and parent.func is old


def _slot_of(parent: ast.AST, old: ast.AST) -> Optional[int]:
    """old 在 parent 的标量槽序号；非参数位返回 None（需注册表）。"""
    if not (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name)):
        return None
    from .registry import FUNC_REGISTRY
    spec = FUNC_REGISTRY.get(parent.func.id)
    if spec is None:
        return None
    for i, arg in enumerate(parent.args):
        if arg is old and i >= spec.data_args:
            return i - spec.data_args
    return None


def _is_numeric_const(node: ast.AST) -> bool:
    """数值常量（bool 不算——True 进窗口位会被 validate_scalar 拒）。"""
    return (isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool))


def replace(tree: ast.Expression, old: ast.AST, new: ast.AST, *,
            guard: Optional[Guard] = None) -> bool:
    """把 tree 中的 old 替换为 new（三道护栏，见模块 docstring）。

    guard: 可选 (parent, old) -> bool，返回 True = 该位禁止替换；供消费端
          追加自定义约束（如"深度已满的位不再加子树"）。
    返回 True 表示替换成功。**就地改写** tree。
    """
    new = copy.deepcopy(new)  # [修复] 不 deepcopy 会让来源树被后续改动污染
    if isinstance(tree, ast.Expression) and tree.body is old:
        tree.body = new
        ast.fix_missing_locations(tree)
        return True
    parent = _parent_index(tree).get(id(old))
    if parent is None:
        return False
    if _is_func_name_position(parent, old):
        return False
    if _slot_of(parent, old) is not None and not _is_numeric_const(new):
        return False  # 标量位只收数值常量（P2-10：float 位同样受护）
    if guard is not None and guard(parent, old):
        return False
    for field, value in ast.iter_fields(parent):
        if isinstance(value, list):
            for i, item in enumerate(value):
                if item is old:
                    value[i] = new
                    # [修复] 缺位置信息会让下游 compile() 失败（P2-15）
                    ast.fix_missing_locations(tree)
                    return True
        elif value is old:
            setattr(parent, field, new)
            ast.fix_missing_locations(tree)
            return True
    return False


def simplify(tree: ast.Expression) -> ast.Expression:
    """结构恒等化（就地改写并返回同一棵树）。

    规则：双重否定 → 单位元（x*1 / x/1 / x+0 / x-0）→ 自反（x-x / x/x）。
    只做**语义等价**化简，不改数值语义（x*1→x 对 NaN/inf/±0 亦等价）。
    """
    def _rewrite(node):
        """自底向上化简：先就地替换子节点，再化简本节点；返回化简结果。

        [修复] 2026-10-04 初版写成 `for child: _rewrite(child)` 丢弃返回值 →
                子树化简结果从未回填父节点 field，(x*1)+0 化简不掉。
        """
        for field, value in ast.iter_fields(node):
            if field == 'ctx':
                continue
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, ast.AST):
                        new = _rewrite(item)
                        if new is not item:
                            value[i] = new
            elif isinstance(value, ast.AST):
                new = _rewrite(value)
                if new is not value:
                    setattr(node, field, new)
        # 双重否定 / 单位元 / 自反
        if (isinstance(node, ast.UnaryOp)
                and isinstance(node.operand, ast.UnaryOp)
                and type(node.op) is type(node.operand.op)):
            return node.operand.operand
        if isinstance(node, ast.BinOp):
            op = type(node.op)
            if op in (ast.Mult, ast.Add, ast.Sub, ast.Div):
                ident = 1 if op in (ast.Mult, ast.Div) else 0
                if (isinstance(node.right, ast.Constant)
                        and not isinstance(node.right.value, bool)
                        and node.right.value == ident):
                    return node.left
            if op in (ast.Sub, ast.Div) and same(node.left, node.right):
                if op is ast.Sub:
                    return ast.Constant(value=0)
        return node

    tree.body = _rewrite(tree.body)
    ast.fix_missing_locations(tree)
    return tree