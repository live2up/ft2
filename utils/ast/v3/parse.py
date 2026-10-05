# -*- coding: utf-8 -*-
"""
utils/ast/v3/parse.py — 编译管线前段：parse → desugar(宏展开) → 契约闸
=============================================================================
架构位置:
  v3 编译管线前段。上游: registry（CALLABLES/SAFE_CONSTANTS/
  validate_scalar/is_valid_variable）+ errors；下游: compiler（复用
  _static_numeric 与结构自省四件）、spec（AstExpression 构造入口）、
  signature（tree_depth）。包 __init__ 在导入本模块后才触发
  registry._load_core_macros()。

内部函数关系:
  主链 = parse_expression 四步:
    ① ast.parse（失败 → DSLSyntaxError）
    ② _check_safety（_ALLOWED_NODES/_FORBIDDEN 节点闸 + 常量类型 +
       变量注册校验）；其中 Call 节点转 _check_call_contract 做
       arity/关键字名/字面量值域（经 _static_numeric 识别字面量 →
       registry.validate_scalar）
    ③ _check_complexity（tree_depth / tree_node_count 上限）
    ★ [重构] 2026-10-05 阶段 1：**树内保留宏节点**（默认不脱糖）——
       宏的判定与模板统一读 CALLABLES + is_macro（铁律 T1）；
       _MacroExpander 仅服务注册期解析宏体与编译期展开的同源实现。
    结构自省: get_variables / get_functions / tree_depth / tree_node_count
    供 compiler、spec、signature 复用（v3 无第二套深度口径）。

[新增] 2026-10-04 ast v3（架构提案转变①②的解析半边）。

与 v2 的三处结构性差异:
  1. **宏在 parse 期一次性展开**（desugar）：返回的树里只有原语调用 ——
     求值链无宏路径；宏体在注册期已展开校验过，展开结果天然过原语闸，
     v2 P2-32「宏夹带 diagnostic 绕过隔离」在 v3 结构性不可能。
  2. **契约闸在展开之后**：arity/字面量值域校验看到的是最终树，
     宏展开产物与手写表达式过同一道闸（一份声明、一道闸）。
  3. **常量类型 parse 期校验**：非数值字面量（'ab'、None 链）直接拒绝，
     v2 P2-8「解析接受、求值拒绝 → 整片 NaN」在 v3 结构性消失。

错误全部继承 DSLError（见 errors.py）。
"""
from __future__ import annotations

import ast
from typing import Dict, Iterable, List, Optional, Tuple

from .errors import DSLSecurityError, DSLSyntaxError
from .registry import (
    CALLABLES, SAFE_CONSTANTS, is_valid_variable, validate_slot,
)

__all__ = ['parse_expression', 'get_variables', 'get_functions',
           'tree_depth', 'tree_node_count']

DEFAULT_MAX_DEPTH = 30
DEFAULT_MAX_NODES = 500

# ── 白/黑名单（与 v2 同集：v3 只动结构，不放宽安全面） ──
_ALLOWED_NODES = {
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare,
    ast.IfExp, ast.Call, ast.Name, ast.Constant, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Not, ast.Invert, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.keyword,
}
_FORBIDDEN = {
    ast.Import, ast.ImportFrom, ast.Attribute, ast.Subscript, ast.Lambda,
    ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp,
    ast.Yield, ast.YieldFrom, ast.FunctionDef, ast.AsyncFunctionDef,
    ast.ClassDef, ast.Global, ast.Nonlocal, ast.Await, ast.AsyncFor,
    ast.AsyncWith, ast.Raise, ast.Try, ast.Assert, ast.Delete, ast.Pass,
    ast.Break, ast.Continue, ast.Return, ast.With, ast.For, ast.AsyncFor,
    ast.While, ast.If, ast.JoinedStr, ast.FormattedValue,
}
if hasattr(ast, 'Match'):
    _FORBIDDEN.add(ast.Match)
if hasattr(ast, 'Exec'):
    _FORBIDDEN.add(ast.Exec)


# ============================================================
# 宏展开（desugar）—— 转变①的核心
# ============================================================

class _MacroExpander(ast.NodeTransformer):
    """bottom-up 把宏调用替换为模板展开的普通子树。

    [重构] 2026-10-05 阶段 1（D1/D2 铁律 T1）：宏的判定与模板**统一从
    `CALLABLES` + `is_macro` 取**（原读独立 `MACROS` 表）。该类现在只服务
    ① 注册期解析宏体（`parse_expression(..., _expand_macros=True)`）与
    ② 编译期展开的同源实现（`compiler._build_call` 复用 `parse._substitute`）；
    表达式 parse 路径默认**不再脱糖**（树内保留宏节点，见 `parse_expression`）。

    展开即 deepcopy 模板体 + 形参 Name → 实参子树替换。宏体注册期已确保
    只含原语，因此展开产物与手写表达式同质，后续闸无需感知宏存在。
    """

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)
        if not (isinstance(node.func, ast.Name)):
            return node
        spec = CALLABLES.get(node.func.id)
        if spec is None or not spec.is_macro:
            return node
        tpl, params = spec.template, spec.params
        n_given = len(node.args) + len(node.keywords)
        if n_given != len(params):
            raise DSLSecurityError(
                f"宏 '{node.func.id}' 实参数 {n_given} != 形参数 {len(params)}"
                f"（形参: {list(params)}）")
        if node.keywords:
            raise DSLSecurityError(
                f"宏 '{node.func.id}' 不接受关键字实参（模板按位置展开）")
        binding = dict(zip(params, node.args))
        # [关键] 深拷贝模板再替换 —— 原地改写会污染 CALLABLES 里的模板，
        # 第二次展开残留第一次的实参（实测 beta 双调用 295NaN 事故根因）
        import copy
        expanded = _substitute(copy.deepcopy(tpl.body), binding)
        return expanded


def _substitute(node: ast.AST, binding: Dict[str, ast.AST]) -> ast.AST:
    """深拷贝模板子树，把形参 Name 替换为实参子树（同样深拷贝）。"""
    if isinstance(node, ast.Name) and node.id in binding:
        import copy
        return copy.deepcopy(binding[node.id])
    for field, value in ast.iter_fields(node):
        if isinstance(value, list):
            new = [_substitute(v, binding) if isinstance(v, ast.AST) else v
                   for v in value]
            value[:] = new
        elif isinstance(value, ast.AST):
            setattr(node, field, _substitute(value, binding))
    return node


# ============================================================
# 静态字面量求值（与 v2 _static_numeric 同语义）
# ============================================================

def _static_numeric(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, (int, float)) else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _static_numeric(node.operand)
        if v is None:
            return None
        return (+v) if isinstance(node.op, ast.UAdd) else (-v)
    return None


# ============================================================
# 契约闸（展开后 trees 上的 arity + 字面量值域）
# ============================================================

def _check_call_contract(node: ast.Call, spec) -> None:
    n_args = len(node.args) + len(node.keywords)
    if n_args < spec.n_min:
        raise DSLSecurityError(
            f"'{spec.name}' 实参不足: {n_args} < {spec.n_min}"
            f"（数据 {spec.data_args} + 标量 {len(spec.slots)}）")
    if n_args > spec.n_max:
        raise DSLSecurityError(
            f"'{spec.name}' 实参过多: {n_args} > {spec.n_max}")
    # 关键字名必须在声明的标量槽名内（干净报错优于运行期 TypeError）
    for kw in node.keywords:
        if kw.arg is not None and kw.arg not in spec.slot_names:
            raise DSLSecurityError(
                f"'{spec.name}' 不接受关键字实参 '{kw.arg}'"
                f"（可用: {list(spec.slot_names)}）")
    # 字面量值域闸：位置实参落在【已声明的】标量槽且为静态数字 → 立即校验。
    # [S1-1] 槽为显式声明；`cs_quantile.q` 已于 S1-1 补声明（此前 0 槽 ⇒
    # 该槽完全不校验，是 v2 P2-19 挂账项，现已闭环）。
    n_declared = spec.data_args + len(spec.slots)
    for i, arg in enumerate(node.args):
        if spec.data_args <= i < min(spec.n_max, n_declared):
            lit = _static_numeric(arg)
            if lit is not None:
                slot = spec.slots[i - spec.data_args]
                try:
                    validate_slot(value=lit, slot=slot, func_name=spec.name,
                                  param_name=slot.name)
                except Exception as e:  # DSLParamError → 解析期 DSLSecurityError
                    raise DSLSecurityError(str(e)) from e
    # 关键字实参的字面量值域
    for kw in node.keywords:
        names = spec.slot_names
        if kw.arg in names:
            idx = names.index(kw.arg)
            lit = _static_numeric(kw.value)
            if lit is not None:
                try:
                    validate_slot(value=lit, slot=spec.slots[idx],
                                  func_name=spec.name, param_name=kw.arg)
                except Exception as e:
                    raise DSLSecurityError(str(e)) from e



# ============================================================
# 安全 + 复杂度闸
# ============================================================

def _check_safety(node: ast.AST, macro_params: Optional[Tuple[str, ...]]) -> None:
    # 函数名按 Call.func 位置排除（不按名全局排除，v2 P1-N3 同款纪律）
    func_names = {n.func.id for n in ast.walk(node)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    for n in ast.walk(node):
        t = type(n)
        if t in _FORBIDDEN:
            raise DSLSecurityError(f"禁止的语法节点: {t.__name__}")
        if t not in _ALLOWED_NODES:
            # 未列入白名单的罕见节点（如 ast.Slice）一律拒绝
            raise DSLSecurityError(f"不允许的语法节点: {t.__name__}")
        if isinstance(n, ast.Constant):
            if not isinstance(n.value, (int, float, bool)):
                raise DSLSecurityError(
                    f"不支持的常量类型: {type(n.value).__name__}（仅数值；"
                    f"字符串/None 字面量在 v3 解析期即拒绝）")
        elif isinstance(n, ast.Compare):
            if len(n.ops) != 1 or len(n.comparators) != 1:
                raise DSLSecurityError('只支持单一比较运算（不支持链式比较）')
        elif isinstance(n, ast.Call):
            if not (isinstance(n.func, ast.Name)):
                raise DSLSecurityError('函数调用必须形如 name(...)（无属性链）')
            fn = n.func.id
            if fn not in CALLABLES:
                raise DSLSecurityError(
                    f"未注册的函数: '{fn}'（共 {len(CALLABLES)} 个原语可用）")
            _check_call_contract(n, CALLABLES[fn])
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if n.id in SAFE_CONSTANTS or n.id in func_names:
                continue
            if macro_params and n.id in macro_params:
                continue
            if not is_valid_variable(n.id):
                raise DSLSecurityError(
                    f"变量 '{n.id}' 未注册（ALL_CAPS / 前缀_后缀 形态）")


def _check_complexity(node: ast.AST, max_depth: int, max_nodes: int) -> None:
    d = tree_depth(node)
    if d > max_depth:
        raise DSLSecurityError(f"表达式深度 {d} 超上限 {max_depth}")
    n = tree_node_count(node)
    if n > max_nodes:
        raise DSLSecurityError(f"表达式节点数 {n} 超上限 {max_nodes}")


# ============================================================
# 主入口
# ============================================================

def parse_expression(expr_str: str, *, max_depth: int = DEFAULT_MAX_DEPTH,
                     max_nodes: int = DEFAULT_MAX_NODES,
                     _expand_macros: bool = False,
                     _macro_params: Optional[Tuple[str, ...]] = None
                     ) -> ast.Expression:
    """解析 DSL 表达式 → 已过闸的 AST（v3 编译管线入口）。

    流程: ast.parse → 安全白名单 → 契约闸（arity/字面量值域）
          → 常量类型 → 复杂度上限。

    [重构] 2026-10-05 **宏在树中保留，脱糖推迟到编译期**（`_expand_macros`
      默认 False）。此前 parse 期即展开，导致宏节点在下游完全不可见：
        · GP/MCTS 的变异算子（subtree / param / logic / insert_condition）
          **全都作用在树上**，宏消失 ⇒ 无法做宏级变异；
        · `max_depth` 计的是展开后的深度（`beta` 实测 5 层，比裸 `ts_cov`
          的 3 层还深）⇒ 宏本该「减层」的效果被完全抵消。
      改为保留宏节点后，宏与原语**对外同形**：都是一个 `Call`，有 arity、
      有标量槽 ⇒ 外部算法可统一写，无需为宏单开一套（宏 ≈ 可派生的原语）。

      **展开时机移到 `compiler.compile_expr`**：编译器遇宏节点即查
      `FuncSpec.template` 替换形参后编译 ⇒ **运行期仍无宏路径**（既有性能
      结论不变），且数值与「parse 期展开」逐位一致（求值的是同一棵展开树）。

      ⚠️ **树形与 v2 不同**（v2 展开、v3 保留宏节点）：数值 parity 不受影响，
      但 `parse_expression` 返回的 AST 形状变了，已记为 §5.1 一条 D 差异。

    _macro_params 为注册宏体时的内部用法（形参视为占位符），外部勿传。
    """
    try:
        tree = ast.parse(expr_str.strip(), mode='eval')
    except SyntaxError as e:
        raise DSLSyntaxError(f"语法错误: {e.msg}（位置 {e.offset}）") from e
    if _expand_macros and any(s.is_macro for s in CALLABLES.values()):
        # [兼容路径] 仅注册宏体时使用：展开已注册宏（宏体禁套宏，正常一轮完成）
        for _ in range(8):
            before = ast.dump(tree)
            tree = _MacroExpander().visit(tree)
            ast.fix_missing_locations(tree)
            if ast.dump(tree) == before:
                break
        else:
            raise DSLSecurityError('宏展开未收敛（疑似宏套宏）')
    _check_safety(tree.body, _macro_params)
    _check_complexity(tree.body, max_depth, max_nodes)
    return tree


# ============================================================
# 结构自省
# ============================================================

def tree_depth(node: ast.AST) -> int:
    """真实深度（max 子树深度 + 1；叶子=1）—— v2 P1-3 的 BFS 序号错误在 v3 结构性消失。

    ctx 字段（ast.Load 等，非语法内容）不计入。
    """
    if not isinstance(node, ast.AST):
        return 0
    children = (v for f, v in ast.iter_fields(node) if f != 'ctx'
                for v in (v if isinstance(v, list) else [v])
                if isinstance(v, ast.AST))
    return 1 + max((tree_depth(c) for c in children), default=0)


def tree_node_count(node: ast.AST) -> int:
    return sum(1 for _ in ast.walk(node))


def get_variables(tree: ast.Expression) -> List[str]:
    """表达式引用的变量名（排除安全常量与 Call.func 位置的函数名）。"""
    func_names = {n.func.id for n in ast.walk(tree.body)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    out = set()
    for n in ast.walk(tree.body):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if n.id in SAFE_CONSTANTS or n.id in func_names:
                continue
            if is_valid_variable(n.id):
                out.add(n.id.upper())
    return sorted(out)


def get_functions(tree: ast.Expression) -> List[str]:
    """表达式调用的全部函数名（v3 树已展开，结果即真实原语集）。"""
    return sorted({n.func.id for n in ast.walk(tree.body)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)})
