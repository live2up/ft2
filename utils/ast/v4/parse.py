# -*- coding: utf-8 -*-
"""
utils/ast/v4/parse.py — 编译管线前段：parse(借 ast 前端) → 契约闸 → lowering 到 IR
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。

三层分工（拍板 D1=① 的分层落地，见 ir.py 头注释）:
  表面语法  人/LLM 写的 Python 表达式子集（不变，存量资产零迁移）
  解析前端  **借 `ast.parse` 做词法/语法分析**（白捡的健壮 parser +
            v2/v3 现成安全白/黑名单经验）——ast 节点不出本模块
  内部表示  lowering 为自有 IR（关键字实参归位为位置实参、算子归约为 Call）

契约闸（与 v3 同口径，全部跑在 lowering **之前**的 ast 上）:
  ① 安全白/黑名单（_ALLOWED/_FORBIDDEN，与 v3 同集——不放宽安全面）
  ② Call 契约闸（arity + 关键字名 + 字面量值域，经 registry.validate_slot）
  ③ 常量类型（仅数值 int/float/bool）
  ④ 复杂度（ast 口径 depth/node_count，与 v3 同口径同默认值）
  ⑤ **宏在树中保留**（与 v3 阶段 1 重构同决策）：IR 里宏是普通 Call，
    展开推迟到 compile 期/签名期（三层同源：compile 与 signature 共用
    本模块 `_substitute`，求值/签名/手术一个口径）

与 v3 的差异（记录在案，parity 验收不含这些口径）:
  · 返回值类型 ast.Expression → IR Node（消费端 stage 3 适配）
  · 删除 `_expand_macros` 参数（v3 中无消费方的兼容路径；v4 注册宏体的
    套宏检查走 registry 的 ast 预扫 + IR walk 双闸，不需要 ast 展开器）
"""
from __future__ import annotations

import ast
from typing import Dict, List, Optional, Tuple

from .errors import DSLError, DSLSecurityError, DSLSyntaxError
from .ir import (
    Node, Var, Const, Call,
    BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME,
)
from .registry import (
    CALLABLES, SAFE_CONSTANTS, is_valid_variable, register_macro_spec,
    validate_slot,
)
from utils.ast.core import BETA_MACRO, TS_VAR_MACRO

# [删除] 2026-10-08 tree_depth / tree_node_count：v3 同名别名（纯转发
#   ir.depth / ir.node_count），v4 命名独立于 v3（用户拍板）⇒ 一个语义一个
#   名字；唯一消费者 spec.py 改直用 ir.depth / ir.node_count，外部引用这两个
#   名的模块全部走 v3（gp/v52·v52b·utils/llm·AI_tez），互不影响。
__all__ = ['parse_expression', 'get_variables', 'get_functions',
           'expand_macro', 'register_macro', 'load_core_macros', '_substitute']

DEFAULT_MAX_DEPTH = 30
DEFAULT_MAX_NODES = 500

# ── 白/黑名单（与 v3 同集：不放宽安全面）──────────────────────────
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
    ast.Break, ast.Continue, ast.Return, ast.With, ast.For,
    ast.While, ast.If, ast.JoinedStr, ast.FormattedValue,
}
if hasattr(ast, 'Match'):
    _FORBIDDEN.add(ast.Match)

# ── ast 算子 → IR 算子名（lowering 映射表；名字带 __op_ 前缀，见 ir.py）──
_AST_BINOP = {ast.Add: '__op_add', ast.Sub: '__op_sub', ast.Mult: '__op_mul',
              ast.Div: '__op_div', ast.FloorDiv: '__op_floordiv',
              ast.Mod: '__op_mod', ast.Pow: '__op_pow'}
_AST_UNARY = {ast.USub: '__op_neg', ast.UAdd: '__op_pos', ast.Not: '__op_not',
              ast.Invert: '__op_invert'}
_AST_CMP = {ast.Eq: '__op_eq', ast.NotEq: '__op_ne', ast.Lt: '__op_lt',
            ast.LtE: '__op_le', ast.Gt: '__op_gt', ast.GtE: '__op_ge'}


# ============================================================
# 静态字面量求值（ast 口径；与 v3 _static_numeric 同语义）
# ============================================================

# [调整] 2026-10-08 改名 _static_numeric → _static_numeric_ast（ast 口径）。
# [搬移] 2026-10-21：原 IR 侧的 `_static_numeric_ir` 移入 `ir.static_numeric`
#   —— 它只依赖 IR 常量，却被 compile 私有跨模块导入；移到 ir 后依赖方向归位。
def _static_numeric_ast(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, (int, float)) else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _static_numeric_ast(node.operand)
        if v is None:
            return None
        return (+v) if isinstance(node.op, ast.UAdd) else (-v)
    return None


def _static_literal(node: ast.AST):
    """静态**字面量**求值：int/float/bool/str（一元 ± 仅数值）。与 v3 同。

    [新增] 2026-10-07：enum 槽（bool/str）需要泛化版识别。
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, (int, float, bool, str)) else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _static_numeric_ast(node.operand)
        if v is None or isinstance(v, bool):
            return None
        return (+v) if isinstance(node.op, ast.UAdd) else (-v)
    return None


# ============================================================
# 契约闸（跑在 lowering 前的 ast 上）
# ============================================================

def _check_call_contract(node: ast.Call, spec) -> None:
    """arity + 关键字名 + 字面量值域（与 v3 parse._check_call_contract 同口径）。

    [调整] 2026-10-07 严格参数口径（与 v3 同步）：**实参个数必须精确等于**
    声明参数数（`n_min == n_max == n_args`）。原 `[n_required, n_args]` 区间
    与"入口补默认值"已随 `Slot.default` 一并删除。
    """
    n_args = len(node.args) + len(node.keywords)
    if n_args != spec.n_args:
        raise DSLSecurityError(
            f"'{spec.name}' 实参个数不符: 给出 {n_args}，声明要求 {spec.n_args}"
            f"（数据 {spec.data_args} + 标量槽 {len(spec.slots)}；严格口径下"
            f"参数须全部显式）")
    for kw in node.keywords:
        if kw.arg is not None and kw.arg not in spec.slot_names:
            raise DSLSecurityError(
                f"'{spec.name}' 不接受关键字实参 '{kw.arg}'"
                f"（可用: {list(spec.slot_names)}）")
        if kw.arg is not None:      # 同一槽不得位置+关键字双给（镜像 Python）
            _slot_i = spec.data_args + spec.slot_names.index(kw.arg)
            if _slot_i < len(node.args):
                raise DSLSecurityError(
                    f"'{spec.name}' 的实参 '{kw.arg}' 同时以位置与关键字给出")
    n_declared = spec.data_args + len(spec.slots)
    for i, arg in enumerate(node.args):
        if spec.data_args <= i < min(spec.n_max, n_declared):
            slot = spec.slots[i - spec.data_args]
            lit = _static_literal(arg)
            if lit is None:
                if slot.kind == 'enum':
                    raise DSLSecurityError(
                        f"'{spec.name}' 的枚举槽 '{slot.name}' 只接受字面量"
                        f"{list(slot.choices or ())}，不接受子树")
                continue
            if isinstance(lit, str) and slot.kind != 'enum':
                raise DSLSecurityError(
                    f"字符串字面量 {lit!r} 只能出现在声明了 choices 的枚举槽位"
                    f"（函数 '{spec.name}' 的槽 '{slot.name}' 不是枚举槽）")
            try:
                # [调整] 2026-10-08 关键字书写序统一为 (slot=, value=)，对齐定义位置序
                validate_slot(slot=slot, value=lit, func_name=spec.name,
                              param_name=slot.name)
            except Exception as e:  # DSLParamError → 解析期 DSLSecurityError
                raise DSLSecurityError(str(e)) from e
    for kw in node.keywords:
        names = spec.slot_names
        if kw.arg in names:
            idx = names.index(kw.arg)
            slot = spec.slots[idx]
            lit = _static_literal(kw.value)
            if lit is None:
                if slot.kind == 'enum':
                    raise DSLSecurityError(
                        f"'{spec.name}' 的枚举槽 '{slot.name}' 只接受字面量"
                        f"{list(slot.choices or ())}，不接受子树")
                continue
            if isinstance(lit, str) and slot.kind != 'enum':
                raise DSLSecurityError(
                    f"字符串字面量 {lit!r} 只能出现在声明了 choices 的枚举槽位"
                    f"（函数 '{spec.name}' 的槽 '{slot.name}' 不是枚举槽）")
            try:
                # [调整] 2026-10-08 关键字书写序统一为 (slot=, value=)，对齐定义位置序
                validate_slot(slot=slot, value=lit,
                              func_name=spec.name, param_name=kw.arg)
            except Exception as e:
                raise DSLSecurityError(str(e)) from e


def _check_str_positions(tree: ast.AST) -> None:
    """字符串字面量只允许落在"声明了 choices 的 enum 槽位"上（安全红线）。

    [新增] 2026-10-07（与 v3 同步）：_check_safety 放行 str 常量后，由本函数做
    **全树位置**把关（槽级闸看不到 `'ab' + CLOSE`、数据位字符串这类情况）。
    """
    allowed = set()
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)):
            continue
        spec = CALLABLES.get(n.func.id)
        if spec is None:
            continue
        for i, a in enumerate(n.args):
            idx = i - spec.data_args
            if (isinstance(a, ast.Constant) and isinstance(a.value, str)
                    and 0 <= idx < len(spec.slots)
                    and spec.slots[idx].kind == 'enum'):
                allowed.add(id(a))
        for kw in n.keywords:
            if kw.arg is None or kw.arg not in spec.slot_names:
                continue
            sl = spec.slots[spec.slot_names.index(kw.arg)]
            if (isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str) and sl.kind == 'enum'):
                allowed.add(id(kw.value))
    for n in ast.walk(tree):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                and id(n) not in allowed):
            raise DSLSecurityError(
                f"字符串字面量 {n.value!r} 只能出现在声明了 choices 的枚举槽位；"
                f"其它位置（运算数/数据位/自由表达式）一律拒绝")


def _canonical_arg(arg: ast.AST, spec, i: int) -> ast.AST:
    """enum 槽的静态字面量 → 规范化常量（`0/1` → `False/True`）；其余原样。"""
    idx = i - spec.data_args
    if 0 <= idx < len(spec.slots) and spec.slots[idx].kind == 'enum':
        lit = _static_literal(arg)
        if lit is not None:
            slot = spec.slots[idx]
            # [调整] 2026-10-08 关键字书写序统一为 (slot=, value=)，对齐定义位置序
            norm = validate_slot(slot=slot, value=lit,
                                 func_name=spec.name, param_name=slot.name)
            return ast.Constant(value=norm)
    return arg


def _normalize_call_form(tree: ast.AST) -> None:
    """调用形态归一（**不再补默认值**，与 v3 同步）。

    [调整] 2026-10-07 严格参数口径：原 `_normalize_defaults` 的"省略尾参补
    default"职责**已删除**（参数一律必填；契约闸已保证实参个数精确等于
    `n_args`）。保留的两件事与可省性无关，属**形态唯一化**：
      · 关键字实参并入位置形（`f(x, d=20)` → `f(x, 20)`）
      · enum 字面量归一（`cs_normalize(x, 0)` → `cs_normalize(x, False)`）
    ⇒ lowering 成 IR 前形态唯一。

    [留痕] 原 `_default_const` 一并删除；它记录过一条踩坑：v4 的
    `registry.make_const` 返回的是 **IR `Const`**，直接塞进 ast 树会被
    `_check_safety` 判"不允许的语法节点: Const"（若将来又需要造 ast 常量，
    必须显式构造 `ast.Constant`）。
    """
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)):
            continue
        spec = CALLABLES.get(n.func.id)
        if spec is None:
            continue
        kwmap = {kw.arg: kw.value for kw in n.keywords if kw.arg is not None}
        if (not kwmap and len(n.args) == spec.n_args
                and all(s.kind != 'enum' for s in spec.slots)):
            continue
        full: List[ast.AST] = []
        for i in range(spec.n_args):
            if i < len(n.args):
                full.append(_canonical_arg(n.args[i], spec, i))
                continue
            slot_idx = i - spec.data_args
            sname = spec.slot_names[slot_idx] if slot_idx >= 0 else None
            if sname is not None and sname in kwmap:
                full.append(_canonical_arg(kwmap[sname], spec, i))
            else:
                # 不可达：契约闸已拒绝实参不足（防御式）
                raise DSLSecurityError(
                    f"'{spec.name}' 缺少第 {i} 个实参"
                    f"（严格口径：参数须全部显式）")
        n.args = full
        n.keywords = []
        ast.fix_missing_locations(n)


def _check_safety(node: ast.AST, macro_params: Optional[Tuple[str, ...]]) -> None:
    """安全闸（白/黑名单 + 常量类型 + 变量注册 + Call 契约），与 v3 同口径。"""
    func_names = {n.func.id for n in ast.walk(node)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    for n in ast.walk(node):
        t = type(n)
        if t in _FORBIDDEN:
            raise DSLSecurityError(f"禁止的语法节点: {t.__name__}")
        if t not in _ALLOWED_NODES:
            raise DSLSecurityError(f"不允许的语法节点: {t.__name__}")
        if isinstance(n, ast.Constant):
            # [变更] 2026-10-07（与 v3 同步）：放行 str 常量（供 enum 槽），
            #   位置由 _check_str_positions 全树把关；None 仍拒。
            if not isinstance(n.value, (int, float, bool, str)):
                raise DSLSecurityError(
                    f"不支持的常量类型: {type(n.value).__name__}（仅 int/float/"
                    f"bool/str；None 字面量在解析期即拒绝）")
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


def _ast_depth(node: ast.AST) -> int:
    """ast 口径真深度（与 v3 parse.tree_depth 逐行同——闸口径不变；
    op/ctx 辅助节点深度恒为 1，不影响 max）。"""
    if not isinstance(node, ast.AST):
        return 0
    children = (v for f, v in ast.iter_fields(node) if f != 'ctx'
                for v in (v if isinstance(v, list) else [v])
                if isinstance(v, ast.AST))
    return 1 + max((_ast_depth(c) for c in children), default=0)


def _ast_node_count(node: ast.AST) -> int:
    return sum(1 for _ in ast.walk(node))


def _check_complexity(node: ast.AST, max_depth: int, max_nodes: int) -> None:
    d = _ast_depth(node)
    if d > max_depth:
        raise DSLSecurityError(f"表达式深度 {d} 超上限 {max_depth}")
    n = _ast_node_count(node)
    if n > max_nodes:
        raise DSLSecurityError(f"表达式节点数 {n} 超上限 {max_nodes}")


# ============================================================
# lowering：ast → IR（算子归约 + 关键字归位）
# ============================================================

def _normalize_call_args(fn: str, args: list, keywords: list) -> list:
    """关键字实参按声明归位为位置实参（D2-b 推广到全体 ⇒ IR 无关键字形态）。

    闸已在 _check_call_contract 跑过（总数 == n_args、关键字名合法），
    这里只负责重排并防御双填/缺位（干净报错优于静默错位）。
    """
    spec = CALLABLES[fn]
    n = spec.n_args
    if not keywords:
        return list(args)
    out: List[Optional[ast.AST]] = list(args) + [None] * (n - len(args))
    for kw in keywords:
        idx = spec.slot_names.index(kw.arg)
        p = spec.data_args + idx
        if p < len(args):
            raise DSLSecurityError(
                f"'{fn}' 的位置 {p} 已由位置实参填充，关键字 '{kw.arg}' 重复")
        if out[p] is not None:
            raise DSLSecurityError(f"'{fn}' 关键字 '{kw.arg}' 重复填充位置 {p}")
        out[p] = kw.value
    if any(v is None for v in out):
        raise DSLSecurityError(f"'{fn}' 实参缺位（位置实参 + 关键字未覆盖全部槽）")
    return out


def _lower(node: ast.AST) -> Node:
    """ast 子树 → IR 节点（算子归约 / 关键字归位 / 宏保留为普通 Call）。"""
    if isinstance(node, ast.Constant):
        return Const(value=node.value)
    if isinstance(node, ast.Name):
        return Var(name=node.id)
    if isinstance(node, ast.BinOp):
        name = _AST_BINOP.get(type(node.op))
        if name is None:
            raise DSLSecurityError(f"不支持的二元运算: {type(node.op).__name__}")
        return Call(name=name, args=(_lower(node.left), _lower(node.right)))
    if isinstance(node, ast.UnaryOp):
        name = _AST_UNARY.get(type(node.op))
        if name is None:
            raise DSLSecurityError(f"不支持的一元运算: {type(node.op).__name__}")
        operand = _lower(node.operand)
        # [修复] 2026-10-08 波三：**带符号数字字面量折叠**（`-1.0` / `+1.0` → 单个 Const）。
        #   为什么必须折：Python 的 `ast` 把 `-1.0` 表为 `UnaryOp(USub, Constant(1.0))`，
        #   而造树侧 `make_const(-1.0)`（GP 的 `_random_constant` 池含 `-1.0`、参数变异
        #   与浮点槽采样同样可能产出负值）得到的是**单节点** `Const(-1.0)` ⇒ 两条路径对
        #   "同一个 -1.0"给出**两个不同结构**，后果是 `expr_str` 打印 `-1.0` 后再 parse
        #   得到 `__op_neg(Const(1.0))`：
        #     · `same(树, parse(expr_str(树)))` 恒为 False ⇒ 同一语义两个 `canonical_key`
        #       ⇒ 去重失效 / 种子接力后签名漂移；
        #     · `depth` / `node_count` 往返后 +1 ⇒ "打印→回收"这条链上的深度口径不可信
        #       （实测在真实链路上把 `max_depth=4` 的池误报成有 depth=5 成员）。
        #   折叠比"让 `make_const` 反向包一层 `__op_neg`"更稳：parity 的咽喉点只有这里
        #   一处，且能同时覆盖槽采样 / 变异兜底 / 手写 `Const(-1.0)` 等全部生产方。
        #   数值语义不变（`-x` 与负字面量按 IEEE 逐位相同，含 `-0.0`）；bool 不参与折叠。
        if name in ('__op_neg', '__op_pos') and isinstance(operand, Const) \
                and isinstance(operand.value, (int, float)) \
                and not isinstance(operand.value, bool):
            v = operand.value
            return Const(value=(-v if name == '__op_neg' else +v))
        return Call(name=name, args=(operand,))
    if isinstance(node, ast.BoolOp):
        name = BOOL_NAMES[0] if isinstance(node.op, ast.And) else BOOL_NAMES[1]
        return Call(name=name, args=tuple(_lower(v) for v in node.values))
    if isinstance(node, ast.Compare):
        name = _AST_CMP.get(type(node.ops[0]))
        if name is None:
            raise DSLSecurityError(f"不支持的比较运算: {type(node.ops[0]).__name__}")
        return Call(name=name, args=(_lower(node.left),
                                     _lower(node.comparators[0])))
    if isinstance(node, ast.IfExp):
        return Call(name=IF_NAME, args=(_lower(node.test), _lower(node.body),
                                        _lower(node.orelse)))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise DSLSecurityError('函数调用必须形如 name(...)（无属性链）')
        fn = node.func.id
        norm = _normalize_call_args(fn, list(node.args), list(node.keywords))
        return Call(name=fn, args=tuple(_lower(a) for a in norm))
    raise DSLSecurityError(f"不允许的语法节点: {type(node).__name__}")


# ============================================================
# 宏展开（IR 口径；三层同源纪律：compile 与 signature 共用本实现）
# ============================================================

def _substitute(node: Node, binding: Dict[str, Node]) -> Node:
    """宏模板形参替换（**纯函数**——IR frozen，实参子树共享即安全，
    v3 的 deepcopy 防污染在 v4 结构性不需要）。"""
    if isinstance(node, Var) and node.name in binding:
        return binding[node.name]
    if isinstance(node, Call) and node.args:
        return Call(name=node.name,
                    args=tuple(_substitute(a, binding) for a in node.args))
    return node


def expand_macro(node: Call) -> Node:
    """宏 Call → 展开式 IR（非宏原样返回）。

    [公开] 2026-10-21：宏展开是 parse / signature / compile / panel_vm **四个模块
    共用的核心语义**，原以 `_expand_macro` 私有名被三方跨模块直取（隐式契约）。
    现提升为 parse 的**公开内部契约**（不进 v4 顶层 CONTRACT_CALLS，避免动冻结
    名单）：调用方一律 `from .parse import expand_macro`。
    """
    spec = CALLABLES.get(node.name)
    if spec is None or not spec.is_macro:
        return node
    if len(node.args) != len(spec.params):
        raise DSLSecurityError(
            f"宏 '{node.name}' 实参数 {len(node.args)} != 形参数 "
            f"{len(spec.params)}（IR 已归位为位置实参，此处为防御闸）")
    binding = dict(zip(spec.params, node.args))
    return _substitute(spec.template, binding)


# ============================================================
# 宏注册（字符串入口；IR 模板组装在 registry.register_macro_spec）
# ============================================================

def register_macro(name: str, params, body: str, category: str = 'math',
                   description: str = '', slots=()):
    """注册宏（字符串入口）：ast 预扫 → 解析为 IR 模板 → registry 组装。

    [拆分] 2026-10-21：原 `registry._macro_spec` 内延迟 import parse 解析宏体
    —— `registry → parse` 反向边。现"字符串 → IR"留在本模块（ast/parse 能力
    本来就在这里），registry 只接收**已解析模板**，依赖方向归位。
    """
    params = tuple(params)
    # 闸③前置：宏体语法 + 禁宏套宏（ast 预扫，报错定位准确；命名规则由
    # registry.register_macro_spec 统一校验，一处口径）

    try:
        raw = ast.parse(body.strip(), mode='eval')
    except SyntaxError as e:
        raise DSLError(f"宏 '{name}' 宏体语法错误: {e.msg}") from e
    for nd in ast.walk(raw.body):
        if isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name):
            spec = CALLABLES.get(nd.func.id)
            if spec is not None and spec.is_macro:
                raise DSLError(
                    f"宏 '{name}' 的宏体调用了其他宏 '{nd.func.id}'："
                    f"不允许宏套宏（需要组合请直接写成更长的宏体）")
    template = parse_expression(body, _macro_params=params)
    return register_macro_spec(name, params, template, category=category,
                               description=description, slots=slots)


def load_core_macros() -> None:
    """内置宏数据（beta / ts_var）→ CALLABLES；包 `__init__` 在 parse 就绪后调用。"""
    register_macro(**BETA_MACRO)
    register_macro(**TS_VAR_MACRO)


# ============================================================
# 主入口 + 结构自省
# ============================================================

def parse_expression(expr_text: str, *, max_depth: int = DEFAULT_MAX_DEPTH,
                     max_nodes: int = DEFAULT_MAX_NODES,
                     _macro_params: Optional[Tuple[str, ...]] = None) -> Node:
    """解析 DSL 表达式 → 已过闸的 IR（astv4 编译管线入口）。

    [调整] 2026-10-08 形参 expr_str→expr_text：v4 独立命名（用户拍板），消除
    与 printer 导出函数 `expr_str` 的同名遮蔽；全库调用点均位置传参，零破坏。

    流程: ast.parse → 安全闸（白名单/常量/变量/Call 契约）→ 复杂度闸
          → lowering（算子归约 + 关键字归位）→ IR。

    与 v3 同决策：**宏在 IR 中保留为普通 Call**（对外同形，GP/MCTS 统一处理；
    展开推迟到 compile/签名期，三层同源）。树形 = v3 lowering 后形态。
    """
    try:
        tree = ast.parse(expr_text.strip(), mode='eval')
    except SyntaxError as e:
        raise DSLSyntaxError(f"语法错误: {e.msg}（位置 {e.offset}）") from e
    _check_safety(tree.body, _macro_params)
    # [新增] 2026-10-07（与 v3 同步）：字符串位置红线 + 调用形态归一
    #   （严格口径下实参个数已由契约闸精确把关，归一不再补默认值）
    _check_str_positions(tree.body)
    _normalize_call_form(tree.body)
    _check_complexity(tree.body, max_depth, max_nodes)
    return _lower(tree.body)


def get_variables(node: Node) -> List[str]:
    """表达式引用的变量名（大写、去重、排序；排除安全常量名）。

    IR 无「Call.func 位置的 Name」歧义（函数名是 Call 的 str 字段），
    因此 v3 的 func_names 排除逻辑在 v4 结构性不需要。
    """
    out = {v.name.upper() for v in _walk_all(node)
           if isinstance(v, Var) and v.name not in SAFE_CONSTANTS}
    return sorted(out)


def get_functions(node: Node) -> List[str]:
    """表达式调用的全部函数/算子/宏名（宏未展开——口径与 v3 parse 后树一致）。"""
    return sorted({c.name for c in _walk_all(node) if isinstance(c, Call)})


def _walk_all(node: Node):
    from .ir import walk
    return walk(node)
