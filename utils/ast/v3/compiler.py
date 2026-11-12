# -*- coding: utf-8 -*-
"""
utils/ast/v3/compiler.py — 编译管线后段：闭包编译 + cs 提升 + 面板门面
=============================================================================
架构位置:
  v3 编译管线后段 + 求值门面。上游: parse（_static_numeric/get_variables/
  tree_depth/tree_node_count）、registry（FUNC_REGISTRY/SAFE_CONSTANTS/
  validate_scalar）、errors；下游: spec（evaluate/eval_panel 的唯一消费方）。
  数值内核在 utils/ast/core/functions（numba，如 _cs_rank_core）。

内部函数关系:
  编译链: compile_expr（data_keys 变量预检）→ _build 按节点类型递归出闭包:
    Constant/Name（→ _name_lookup）│ BinOp/UnaryOp/Compare（→ _BINOP/
    _UNARY/_CMPOP 算子表，镜像 v2 逐位一致）│ BoolOp/IfExp │
    Call（→ _build_call: 实参子闭包 + 动态标量槽运行期 _unwrap +
    registry.validate_scalar 校验）。
  门面链: eval_panel = normalize_data_keys → ranked 剥外层
    （_is_outer_cs_rank）→ _has_cs 检测 → _CSHoister（bottom-up 提升 cs_*:
    inner 子树走 _colwise、extra 实参走 _eval_raw→_build 一次性求值、
    产物注入 _CS_RESOLVED_n）→ _colwise（闭包编译一次 N 列复用，异常按
    _CONTRACT_ERRORS 分级）→ 终局 cross_sectional_rank（core numba 内核）。
  evaluate = compile_expr + 闭包单次调用（1D 直通，保留 inf）。

[新增] 2026-10-04 ast v3（架构提案转变②：求值编译化）。

核心变化 vs v2:
  v2 每列做一次完整 AST 递归解释（_eval_node）；v3 **每表达式编译一次**
  闭包链，N 列共享同一闭包 —— 列循环里只剩 Python 闭包调用 + numba 内核。
  层间结构开销从 O(列数 × 节点数) 降到 O(节点数)。

逐位一致性契约（验收红线）:
  算子表/NaN 政策/常量形态全部镜像 v2 dsl.py：
    · 常量 → np.array([float(v)])（size-1 数组，与 v2 _eval_node 同形态）
    · Div/FloorDiv → |b|<=1e-10 或 NaN 分母 → NaN（P1-N2 语义）
    · Mod → errstate 抑制 + 同上
    · Pow → core.numeric.safe_pow：底数保量纲（不 clip）、指数钳 ±10、
            结果溢出转 NaN（2026-11-12 修复底数钳位致 |a|>1e6 幂运算退化）
    · Compare → NaN 位得 0.0（numpy 比较对 NaN 返回 False）
    · and → 逐值 minimum（NaN 传播）；or → maximum；not → x==0?1:0
    · IfExp → where(cond>0, a, b)
  cs_* 语义镜像 v2 resolver：bottom-up 提升、inner 逐列、extra 实参按
  v2 _eval_call_args(skip=1) 同法对完整 data 求值、注入 _CS_RESOLVED_n。

门面政策（与 v2 eval_panel 一致）:
  维度自动分流 / 保留 NaN 仅 inf→NaN / ranked 剥外层 cs_rank /
  strict 列失败抛错（契约类一律上浮，其余 strict=False 吞整列 NaN）。
"""
from __future__ import annotations

import ast
import copy
import operator
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .errors import DSLError, DSLSecurityError
from .parse import _static_numeric, get_variables, tree_depth, tree_node_count
from .registry import FUNC_REGISTRY, SAFE_CONSTANTS, validate_slot
from utils.ast.core.numeric import safe_pow

__all__ = ['evaluate', 'eval_panel', 'compile_expr', 'cross_sectional_rank',
           'normalize_data_keys']

Array = np.ndarray
Closure = Callable[[Dict[str, Array]], Array]

# ============================================================
# 算子表（镜像 v2 dsl.BINOP_MAP / UNARYOP_MAP / CMPOP_MAP —— 逐位一致红线）
# ============================================================


def _safe_div(a, b):
    """分母 |b|<=1e-10 或 NaN → NaN（v2 P1-N2 语义，勿改数值）。"""
    return a / np.where(np.abs(b) > 1e-10, b, np.nan)


def _safe_mod(a, b):
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(np.abs(b) > 1e-10, a % b, np.nan)


_BINOP = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.FloorDiv: lambda a, b: np.floor(_safe_div(a, b)),
    ast.Mod: _safe_mod,
    # [修复] 2026-11-12 底数不再 clip ±1e6（原写法使 |a|>1e6 时结果退化为常数），
    #   改走 shared safe_pow：底数保量纲、指数仍钳 ±10、结果溢出转 NaN。
    ast.Pow: safe_pow,
}
_UNARY = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: lambda x: np.where(x == 0, 1.0, 0.0),
    ast.Invert: operator.inv,
}
_CMPOP = {
    ast.Eq:    lambda a, b: np.where(np.abs(a - b) < 1e-10, 1.0, 0.0),
    ast.NotEq: lambda a, b: np.where(np.abs(a - b) >= 1e-10, 1.0, 0.0),
    ast.Lt:    lambda a, b: np.where(a < b, 1.0, 0.0),
    ast.LtE:   lambda a, b: np.where(a <= b, 1.0, 0.0),
    ast.Gt:    lambda a, b: np.where(a > b, 1.0, 0.0),
    ast.GtE:   lambda a, b: np.where(a >= b, 1.0, 0.0),
}

# 契约类异常（两种 strict 模式一律上浮；对齐 v2 eval_colwise 分级）
_CONTRACT_ERRORS = (DSLError, TypeError, AttributeError)


# ============================================================
# 编译器
# ============================================================

def _unwrap(val):
    """size-1 数组 → Python 标量（与 v2 _unwrap_scalar 同语义，含有限守卫）。"""
    if isinstance(val, np.ndarray) and val.size == 1:
        v = val.item()
        if isinstance(v, float) and np.isfinite(v) and v == int(v) and abs(v) < 1e12:
            return int(v)
        return v
    return val


def compile_expr(tree: ast.Expression,
                 data_keys: Optional[set] = None) -> Closure:
    """AST → 闭包（列域）。data_keys 给定时，缺失变量在编译期即报错。"""
    if data_keys is not None:
        known = {k.upper() for k in data_keys}
        for var in get_variables(tree):
            if var not in known and not any(
                    var.startswith(k + '_') for k in known):
                raise DSLSecurityError(
                    f"变量 '{var}' 不在数据字典中（可用: {sorted(known)[:12]}...）")
    return _build(tree.body)


def _name_lookup(name: str, d: Dict[str, Array]) -> Array:
    if name in SAFE_CONSTANTS:
        return np.array([SAFE_CONSTANTS[name]])
    upper = name.upper()
    if upper in d:
        return np.asarray(d[upper], dtype=float)
    for key in d:  # 大小写容错（与 v2 同）
        if key.upper() == upper:
            return np.asarray(d[key], dtype=float)
    raise KeyError(f"变量 '{name}' 不在数据字典中。可用: {sorted(d.keys())}")


def _build(node: ast.AST) -> Closure:
    # 常量 → size-1 数组（v2 同形态，保证逐位一致）
    if isinstance(node, ast.Constant):
        v = node.value
        if isinstance(v, bool):
            val = 1.0 if v else 0.0
        else:
            val = float(v)
        return lambda d: np.array([val])

    if isinstance(node, ast.Name):
        name = node.id
        return lambda d: np.asarray(_name_lookup(name, d), dtype=float)

    if isinstance(node, ast.BinOp):
        lf = _build(node.left)
        rf = _build(node.right)
        op = _BINOP.get(type(node.op))
        if op is None:
            raise DSLSecurityError(f"不支持的二元运算: {type(node.op).__name__}")
        return lambda d: op(lf(d), rf(d))

    if isinstance(node, ast.UnaryOp):
        xf = _build(node.operand)
        op = _UNARY.get(type(node.op))
        if op is None:
            raise DSLSecurityError(f"不支持的一元运算: {type(node.op).__name__}")
        return lambda d: op(xf(d))

    if isinstance(node, ast.Compare):
        lf = _build(node.left)
        rf = _build(node.comparators[0])
        op = _CMPOP.get(type(node.ops[0]))
        if op is None:
            raise DSLSecurityError(f"不支持的比较运算: {type(node.ops[0]).__name__}")
        return lambda d: op(lf(d), rf(d))

    if isinstance(node, ast.BoolOp):
        fns = [_build(v) for v in node.values]
        if isinstance(node.op, ast.And):
            def _and(d, _fns=tuple(fns)):
                result = np.ones_like(_fns[0](d))
                for f in _fns:
                    result = np.minimum(result, f(d))
                return result
            return _and
        else:
            def _or(d, _fns=tuple(fns)):
                result = np.zeros_like(_fns[0](d))
                for f in _fns:
                    result = np.maximum(result, f(d))
                return result
            return _or

    if isinstance(node, ast.IfExp):
        cf = _build(node.test)
        af = _build(node.body)
        bf = _build(node.orelse)
        return lambda d: np.where(cf(d) > 0, af(d), bf(d))

    if isinstance(node, ast.Call):
        return _build_call(node)

    raise DSLSecurityError(f"未处理的节点类型: {type(node).__name__}")


def _build_call(node: ast.Call) -> Closure:
    """调用节点的编译：宏在此展开；原语走实参闭包 + 标量槽契约。

    [新增] 2026-10-05 **宏的展开时机从 parse 移到 compile**：parse 保留宏节点
    （使宏与原语对外同形，GP 变异算子可统一处理，见 `parse.parse_expression`
    说明）；本函数遇到宏节点即查 `FuncSpec.template` 替换形参后编译其展开式。
    ⇒ **运行期链上仍无宏**（展开后的纯原语子链），既有性能结论不变，
    数值与「parse 期展开」逐位一致（求值的是同一棵展开树）。
    """
    spec = FUNC_REGISTRY[node.func.id]

    # ── 宏形态：展开后编译（宏体不透明 —— 体内部节点不进外部算法视野）──
    if spec.is_macro:
        from .parse import _substitute          # 复用形参替换（同一份口径）
        binding: Dict[str, ast.AST] = {}
        for p, arg in zip(spec.params, node.args):
            binding[p] = copy.deepcopy(arg)
        for kw in node.keywords:
            if kw.arg in spec.params:            # 关键字实参按形参名归位
                binding[kw.arg] = copy.deepcopy(kw.value)
        expanded = _substitute(copy.deepcopy(spec.template), binding)
        ast.fix_missing_locations(expanded)
        return _build(expanded.body)

    arg_fns = [_build(a) for a in node.args]
    kw_fns = {kw.arg: _build(kw.value) for kw in node.keywords}
    fn = spec.func
    fname = spec.name

    # 非字面量标量槽（实参是子树）→ 运行期逐次校验（字面量已在 parse 闸过）
    # 上界 = 声明槽数（cs_quantile.q 未声明则不校验，与 v2 P2-19 口径一致）
    dyn_pos: List[Tuple[int, Any, str]] = []
    n_declared = spec.data_args + len(spec.slots)
    for i in range(spec.data_args, n_declared):
        if i < len(node.args):
            if _static_numeric(node.args[i]) is None:
                slot = spec.slots[i - spec.data_args]
                dyn_pos.append((i - spec.data_args, slot, slot.name))
    dyn_kw: List[Tuple[str, Any]] = []
    for kw in node.keywords:
        names = spec.slot_names
        if kw.arg in names:
            if _static_numeric(kw.value) is None:
                idx = names.index(kw.arg)
                dyn_kw.append((kw.arg, spec.slots[idx]))

    def _call(d):
        args = [_unwrap(f(d)) for f in arg_fns]
        kwargs = {k: _unwrap(f(d)) for k, f in kw_fns.items()}
        for slot_idx, slot, pname in dyn_pos:
            arg_i = spec.data_args + slot_idx
            if arg_i < len(args):
                args[arg_i] = validate_slot(value=args[arg_i], slot=slot,
                                            func_name=fname, param_name=pname)
        for kname, slot in dyn_kw:
            if kname in kwargs:
                kwargs[kname] = validate_slot(value=kwargs[kname], slot=slot,
                                              func_name=fname, param_name=kname)
        return fn(*args, **kwargs)

    return _call


def _has_cs(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id.startswith('cs_')):
            return True
    return False


def _eval_raw(node: ast.AST, data: Dict[str, Array]) -> Array:
    """cs extra 实参的一次性求值（镜像 v2 _eval_call_args 的取值环境：
    对完整 data 求值，2D 面板原样传递；仅 v3 复用编译闭包）。

    [新增] 2026-10-07：enum 槽的非数值字面量（bool/str）**原样返回** —— 它们是
    标量语义参数（如 `cs_quantile(..., 'lower')`、`cs_normalize(..., True)`），
    不该走"常量 → size-1 数组 → 解包成 float"的数值路径（否则 `float('lower')`
    抛 ValueError）。bool 原样传递也更贴近 v2（v2 直接透传 Python 值）。
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, (bool, str)):
        return node.value
    return _unwrap(_build(node)(data))


# ============================================================
# 面板门面（镜像 v2 runtime + resolver + eval_colwise 政策）
# ============================================================

def normalize_data_keys(data: Dict[str, Any]) -> Dict[str, Array]:
    """键全大写 + 值转 float（与 v2 同语义：冲突告警后者覆盖）。"""
    import warnings
    result: Dict[str, Array] = {}
    for k, v in data.items():
        key = k.upper()
        if key in result:
            warnings.warn(
                f"normalize_data_keys: 键 '{k}' 与已有键冲突 "
                f"(归一后均为 '{key}'), 后者覆盖前者")
        result[key] = np.asarray(v, dtype=float)
    return result


def _colwise(tree: ast.Expression, data: Dict[str, Array],
             T: int, N: int, strict: bool) -> Array:
    """逐列求值（v3：闭包编译一次，N 列复用）。

    异常分级与 v2 eval_colwise 一致：契约类（DSLError/TypeError/
    AttributeError）两种模式一律上浮；其余 strict 抛 RuntimeError、
    非 strict 吞整列 NaN。终局 inf→NaN。
    """
    closure = _build(tree.body)
    result = np.full((T, N), np.nan)
    for j in range(N):
        col = {k: (v[:, j] if isinstance(v, np.ndarray) and v.ndim == 2 else v)
               for k, v in data.items()}
        try:
            r = closure(col)
            if isinstance(r, np.ndarray):
                result[:, j] = r[:T].ravel()
            elif isinstance(r, (int, float, np.integer, np.floating)):
                result[:, j] = float(r)
        except _CONTRACT_ERRORS:
            raise
        except Exception as e:
            if strict:
                raise RuntimeError(f"eval_panel 第 {j} 列求值失败: {e}") from e
            result[:, j] = np.nan
    return np.where(np.isinf(result), np.nan, result)


def _is_outer_cs_rank(body: ast.AST) -> bool:
    return (isinstance(body, ast.Call) and isinstance(body.func, ast.Name)
            and body.func.id == 'cs_rank' and bool(body.args))


class _CSHoister(ast.NodeTransformer):
    """bottom-up 把 cs_* 调用提升为预计算面板变量（镜像 v2 _CSVisitor）。"""

    def __init__(self, data: Dict[str, Array], T: int, N: int, strict: bool):
        self._data = data
        self._T, self._N, self._strict = T, N, strict
        self._counter = 0

    def visit_Call(self, node: ast.Call):
        node = self.generic_visit(node)
        if not (isinstance(node.func, ast.Name)
                and node.func.id.startswith('cs_')):
            return node
        if not node.args:
            raise DSLSecurityError(
                f"{node.func.id}() 缺少参数: 截面函数至少需要 1 个数据参数")
        inner_tree = ast.Expression(body=node.args[0])
        inner = _colwise(inner_tree, self._data, self._T, self._N,
                         self._strict)
        fn = FUNC_REGISTRY[node.func.id].func
        extra_args = [_eval_raw(a, self._data) for a in node.args[1:]]
        extra_kwargs = {kw.arg: _eval_raw(kw.value, self._data)
                        for kw in node.keywords}
        result = np.asarray(fn(inner, *extra_args, **extra_kwargs),
                            dtype=float)
        self._counter += 1
        var = f'_CS_RESOLVED_{self._counter}'
        self._data[var] = result
        return ast.Name(id=var, ctx=ast.Load())


def cross_sectional_rank(vals: Array) -> Array:
    """截面排名 (0,1]（唯一口径 = _cs_rank_core numba 内核，与 v2 逐位一致）。"""
    vals = np.asarray(vals, dtype=float)
    if vals.ndim != 2:
        return vals
    from utils.ast.core.functions import _cs_rank_core
    return _cs_rank_core(vals)


def evaluate(tree: ast.Expression, data: Dict[str, Array]) -> Array:
    """单品种 1D 直接求值（公开底层；保留 inf，与 v2 evaluate 同语义）。"""
    closure = compile_expr(tree, data_keys=set(data.keys()))
    return closure({k.upper(): np.asarray(v, dtype=float)
                    for k, v in data.items()})


def eval_panel(tree: ast.Expression, data: Dict[str, Array], *,
               ranked: bool = False, strict: bool = False) -> Array:
    """面板求值唯一入口（v3 门面；签名与政策与 v2 eval_panel 一致）。

    编译一次闭包 + cs 提升 + 逐列执行；1D 数据直通；inf→NaN；
    ranked 剥最外层 cs_rank 由最终排名替代。
    """
    data_norm = normalize_data_keys(data)
    T = N = 0
    for v in data_norm.values():
        arr = np.asarray(v, dtype=float)
        if arr.ndim == 2:
            T, N = arr.shape
            break

    if N == 0:
        if _has_cs(tree.body):
            raise DSLSecurityError(
                'cs_* 需要整块 2D 面板数据；单品种 1D 请走 evaluate() 且'
                '表达式不含截面函数')
        r = evaluate(tree, data_norm)
        return np.where(np.isinf(r), np.nan, r)

    work = tree
    if ranked and _is_outer_cs_rank(tree.body):
        work = ast.Expression(body=tree.body.args[0])

    if _has_cs(work.body):
        import copy as _copy
        work = _copy.deepcopy(work)
        data_work = dict(data_norm)
        work = _CSHoister(data_work, T, N, strict).visit(work)
        ast.fix_missing_locations(work)
    else:
        data_work = data_norm

    vals = _colwise(work, data_work, T, N, strict)
    return cross_sectional_rank(vals) if ranked else vals
