# -*- coding: utf-8 -*-
"""
utils/ast/v4/compile.py — 编译管线后段（IR 闭包编译 + cs 提升 + 面板门面）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。**求值语义逐位镜像 v3 compiler.py**（阶段 1
验收红线 = 字符串级 parity：同一表达式串 → 同值）；拍板 D3-a 的面板原生
求值（E-c）是阶段 2 的事，本模块是它的前置（IR 闭包版）。
[新增] 2026-10-10 阶段 2 落地：`eval_panel` 增 `executor` 开关，面板 VM 执行体
在 `v4/panel_vm.py`（指令流 + 列块 + numba/prange 分发器，详见
ft2/docs/plans/面板原生求值方案.md；逐位一致由回归 J 组锁定）。

逐位一致契约（与 v3 compiler 头注释逐条对齐，勿改数值）:
  · 常量 → np.array([const_numeric(v)])（size-1 数组；bool → 1.0/0.0；
    str → DSLParamError，见 `values.py` 值域契约）
  · div/floordiv → |b|<=1e-10 或 NaN 分母 → NaN（P1-N2 语义）
  · mod → errstate 抑制 + 同上；pow → core.numeric.safe_pow（底数保量纲不 clip、
    指数钳 ±10、结果溢出转 NaN；2026-11-12 修复底数钳位致 |a|>1e6 幂运算退化）
  · 比较 → 1e-10 容差形式；and → 逐值 minimum（NaN 传播）；or → maximum
  · not → x==0?1:0；ifelse → where(cond>0, a, b)（**eager**，v3 同——
    两个分支都求值，与 Python 惰性不同，parity 前提）
  · cs_* → bottom-up 提升：inner 逐列 _colwise、extra 实参 _eval_raw 对
    完整 data 求值、注入 _CS_RESOLVED_n（IR 纯函数重写，v3 的
    deepcopy 工作树在 frozen IR 下不需要）

阶段 1 已知保留项（D12=② 的面板原生阶段统一，届时记版本切点）:
  · 1D/2D 政策缝隙（P2-28 inf 分叉、P2-29 2D 无守卫）按 v3 原样复刻
"""
from __future__ import annotations

import operator
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .errors import DSLError, DSLSecurityError
from .ir import (Node, Var, Const, Call, Hole, IF_NAME, BOOL_NAMES,
                 OPERATORS, static_numeric)
from .values import const_numeric
from .parse import get_variables
from .registry import CALLABLES, SAFE_CONSTANTS, validate_slot
from utils.ast.core.numeric import safe_pow

__all__ = ['evaluate', 'eval_panel', 'compile_expr', 'cross_sectional_rank',
           'normalize_data_keys']

Array = np.ndarray
Closure = Callable[[Dict[str, Array]], Array]


# ============================================================
# 算子表（镜像 v3 compiler._BINOP/_UNARY/_CMPOP —— 逐位一致红线）
# ============================================================

def _safe_div(a, b):
    """分母 |b|<=1e-10 或 NaN → NaN（v2 P1-N2 语义，勿改数值）。"""
    return a / np.where(np.abs(b) > 1e-10, b, np.nan)


def _safe_mod(a, b):
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(np.abs(b) > 1e-10, a % b, np.nan)


# ── 归约算子的求值函数（单一表；分派按 ir.OPERATORS[name].arity）──────────
# [重构] 2026-10-21 C1 收尾：原 `_BINOP_EVAL` / `_UNARY_EVAL` / `_CMP_EVAL`
#   三张表按类别各写一份，键空间与 ir 的算子元组靠人肉同步。现合并为一张
#   `_OP_EVAL`；分派改由 `OPERATORS[name].arity` 决定（1 = 前缀一元，2 = 二元/
#   比较）。完备性由 v4 回归 `test_operator_declaration_single_source` 守卫
#   （`set(_OP_EVAL) == BINOP_NAMES ∪ UNARY_NAMES ∪ CMP_NAMES`）。
#   注：bool / ifelse 不在本表（n 元 / 三元，走下方专用分支）。
_OP_EVAL = {
    # ── 二元 ──
    '__op_add': operator.add,
    '__op_sub': operator.sub,
    '__op_mul': operator.mul,
    '__op_div': _safe_div,
    '__op_floordiv': lambda a, b: np.floor(_safe_div(a, b)),
    '__op_mod': _safe_mod,
    # [修复] 2026-11-12 底数不再 clip ±1e6（见 core/numeric.safe_pow 头注释）：
    #   底数保量纲、指数仍钳 ±10、结果溢出转 NaN。
    '__op_pow': safe_pow,
    # ── 前缀一元 ──
    '__op_neg': operator.neg,
    '__op_pos': operator.pos,
    '__op_not': lambda x: np.where(x == 0, 1.0, 0.0),
    '__op_invert': operator.inv,
    # ── 比较 ──
    '__op_eq':    lambda a, b: np.where(np.abs(a - b) < 1e-10, 1.0, 0.0),
    '__op_ne':    lambda a, b: np.where(np.abs(a - b) >= 1e-10, 1.0, 0.0),
    '__op_lt':    lambda a, b: np.where(a < b, 1.0, 0.0),
    '__op_le':    lambda a, b: np.where(a <= b, 1.0, 0.0),
    '__op_gt':    lambda a, b: np.where(a > b, 1.0, 0.0),
    '__op_ge':    lambda a, b: np.where(a >= b, 1.0, 0.0),
}

_CONTRACT_ERRORS = (DSLError, TypeError, AttributeError)


# ============================================================
# 编译器（IR → 闭包）
# ============================================================

def _unwrap(val):
    """size-1 数组 → Python 标量（与 v2 _unwrap_scalar 同语义，含有限守卫）。"""
    if isinstance(val, np.ndarray) and val.size == 1:
        v = val.item()
        if isinstance(v, float) and np.isfinite(v) and v == int(v) and abs(v) < 1e12:
            return int(v)
        return v
    return val


def compile_expr(tree: Node,
                 data_keys: Optional[set] = None) -> Closure:
    """IR → 闭包（列域）。data_keys 给定时，缺失变量在编译期即报错。"""
    if data_keys is not None:
        known = {k.upper() for k in data_keys}
        for var in get_variables(tree):
            if var not in known and not any(
                    var.startswith(k + '_') for k in known):
                raise DSLSecurityError(
                    f"变量 '{var}' 不在数据字典中（可用: {sorted(known)[:12]}...）")
    return _build(tree)


def _name_lookup(name: str, data: Dict[str, Array]) -> Array:
    if name in SAFE_CONSTANTS:
        return np.array([SAFE_CONSTANTS[name]])
    upper = name.upper()
    if upper in data:
        return np.asarray(data[upper], dtype=float)
    for key in data:  # 大小写容错（与 v2/v3 同）
        if key.upper() == upper:
            return np.asarray(data[key], dtype=float)
    raise KeyError(f"变量 '{name}' 不在数据字典中。可用: {sorted(data.keys())}")


def _build(node: Node) -> Closure:
    # 常量 → size-1 数组（v3 同形态，保证逐位一致）
    # [重构] 2026-10-22 常量值域收口：数值投影统一走 `values.const_numeric`
    #   （bool→1/0、int/float→float、str→DSLParamError）。原实现自行判断
    #   bool 后 `float(v)`，遇枚举槽字符串常量抛裸 ValueError，且与面板 VM
    #   的同段逻辑是两份副本。
    if isinstance(node, Const):
        val = const_numeric(node.value)
        return lambda data: np.array([val])

    if isinstance(node, Var):
        name = node.name
        return lambda data: np.asarray(_name_lookup(name, data), dtype=float)

    if isinstance(node, Hole):
        raise DSLSecurityError(
            'Hole 是部分表达式预留节点（D4=① 未启用），不可求值')

    if not isinstance(node, Call):
        raise DSLSecurityError(f"未处理的节点类型: {type(node).__name__}")

    name = node.name

    # ── 归约算子（D2-b=① 的求值面；逐位镜像 v3 算子表）──
    # [重构] 2026-10-21：三表合并后按 arity 分派（1 = 前缀一元，2 = 二元/比较）
    if name in _OP_EVAL:
        op = _OP_EVAL[name]
        if OPERATORS[name].arity == 1:
            xf = _build(node.args[0])
            return lambda data: op(xf(data))
        lf, rf = _build(node.args[0]), _build(node.args[1])
        return lambda data: op(lf(data), rf(data))

    if name in BOOL_NAMES:
        fns = [_build(v) for v in node.args]
        if name == BOOL_NAMES[0]:
            def _and(data, _fns=tuple(fns)):
                result = np.ones_like(_fns[0](data))
                for f in _fns:
                    result = np.minimum(result, f(data))
                return result
            return _and

        def _or(data, _fns=tuple(fns)):
            result = np.zeros_like(_fns[0](data))
            for f in _fns:
                result = np.maximum(result, f(data))
            return result
        return _or

    if name == IF_NAME:
        cf, af, bf = (_build(node.args[0]), _build(node.args[1]),
                      _build(node.args[2]))
        return lambda data: np.where(cf(data) > 0, af(data), bf(data))

    return _build_call(node)


def _build_call(node: Call) -> Closure:
    """原语调用编译：标量槽运行期校验（字面量已在 parse 闸过）。

    宏在此展开（IR 纯函数替换，三层同源——与 signature 共用 parse._substitute）。
    """
    from .parse import expand_macro
    spec = CALLABLES.get(node.name)
    if spec is None:
        raise DSLSecurityError(f"未注册的函数: '{node.name}'")
    if spec.is_macro:
        return _build(expand_macro(node))

    arg_fns = [_build(a) for a in node.args]
    fn = spec.func
    fname = spec.name

    # 非字面量标量槽（实参是子树）→ 运行期逐次校验
    dyn_pos: List[Tuple[int, Any, str]] = []
    n_declared = spec.data_args + len(spec.slots)
    for i in range(spec.data_args, n_declared):
        if i < len(node.args):
            if static_numeric(node.args[i]) is None:
                slot = spec.slots[i - spec.data_args]
                dyn_pos.append((i - spec.data_args, slot, slot.name))

    def _call(data):
        args = [_unwrap(f(data)) for f in arg_fns]
        for slot_idx, slot, pname in dyn_pos:
            arg_i = spec.data_args + slot_idx
            if arg_i < len(args):
                # [调整] 2026-10-08 关键字书写序统一为 (slot=, value=)：
                #   与 validate_slot 新定义位置序 (slot, value)（bf0d621 拍板，
                #   与 slot_const 同序）一致。语义不变——关键字绑定与书写序无关；
                #   同批统一 parse.py ×3 / surgery.py ×1 共 5 处。
                args[arg_i] = validate_slot(slot=slot, value=args[arg_i],
                                            func_name=fname, param_name=pname)
        return fn(*args)

    return _call


# ============================================================
# 面板门面（镜像 v3 eval_panel 政策）
# ============================================================

def _has_cs(node: Node) -> bool:
    from .ir import walk
    return any(isinstance(n, Call) and n.name.startswith('cs_')
               for n in walk(node))


def _eval_raw(node: Node, data: Dict[str, Array]) -> Array:
    """cs extra 实参的一次性求值（对完整 data 求值，与 v3 _eval_raw 同）。

    [新增] 2026-10-07（与 v3 同步）：enum 槽的非数值字面量（bool/str）**原样
    返回** —— 标量语义参数（`cs_quantile(..., 'lower')`、`cs_normalize(..., True)`）
    不该走 float 转换路径（`float('linear')` 会抛 ValueError）。
    """
    if isinstance(node, Const) and isinstance(node.value, (bool, str)):
        return node.value
    return _unwrap(_build(node)(data))


def normalize_data_keys(data: Dict[str, Any]) -> Dict[str, Array]:
    """键全大写 + 值转 float（与 v2/v3 同语义：冲突告警后者覆盖）。"""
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


def _colwise(tree: Node, data: Dict[str, Array],
             T: int, N: int, strict: bool) -> Array:
    """逐列求值（闭包编译一次，N 列复用）。

    异常分级与 v3 _colwise 一致：契约类（DSLError/TypeError/
    AttributeError）两种模式一律上浮；其余 strict 抛 RuntimeError、
    非 strict 吞整列 NaN。终局 inf→NaN。
    """
    closure = _build(tree)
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


def _is_outer_cs_rank(node: Node) -> bool:
    return isinstance(node, Call) and node.name == 'cs_rank' and bool(node.args)


def _hoist(node: Node, data: Dict[str, Array], T: int, N: int,
           strict: bool, counter: List[int],
           allow_vm: bool = False) -> Node:
    """bottom-up 把 cs_* 调用提升为预计算面板变量（镜像 v3 _CSHoister）。

    IR 纯函数版: 返回重写后的新树；预计算面板写入 data（'_CS_RESOLVED_n'，
    与 v3 同名——_colwise 的 2D 列切片对注入变量同样生效）。

    [新增] 2026-10-10（阶段 2）：`allow_vm=True` 时 cs 内层子树优先走
    面板 VM（逐位一致已由 J 组矩阵锁定），消除"cs 内层仍逐列"的结构性
    慢点；内层不适配 VM 时自动回落 colwise（结果不变）。
    """
    if not isinstance(node, Call):
        return node
    new_args = tuple(_hoist(a, data, T, N, strict, counter, allow_vm)
                     for a in node.args)
    node = Call(name=node.name, args=new_args)
    if not node.name.startswith('cs_'):
        return node
    if not node.args:
        raise DSLSecurityError(
            f"{node.name}() 缺少参数: 截面函数至少需要 1 个数据参数")
    inner = None
    if allow_vm:
        from .panel_vm import try_eval_vm
        inner = try_eval_vm(node.args[0], data, T, N)
    if inner is None:
        inner = _colwise(node.args[0], data, T, N, strict)
    fn = CALLABLES[node.name].func
    extra_args = [_eval_raw(a, data) for a in node.args[1:]]
    result = np.asarray(fn(inner, *extra_args), dtype=float)
    counter[0] += 1
    var = f'_CS_RESOLVED_{counter[0]}'
    data[var] = result
    return Var(name=var)


def cross_sectional_rank(vals: Array) -> Array:
    """截面排名 (0,1]（唯一口径 = _cs_rank_core numba 内核，与 v2/v3 逐位一致）。"""
    vals = np.asarray(vals, dtype=float)
    if vals.ndim != 2:
        return vals
    from utils.ast.core.functions import _cs_rank_core
    return _cs_rank_core(vals)


def evaluate(tree: Node, data: Dict[str, Array]) -> Array:
    """单品种 1D 直接求值（公开底层；保留 inf，与 v2/v3 evaluate 同语义）。"""
    closure = compile_expr(tree, data_keys=set(data.keys()))
    return closure({k.upper(): np.asarray(v, dtype=float)
                    for k, v in data.items()})


def eval_panel(tree: Node, data: Dict[str, Array], *,
               ranked: bool = False, strict: bool = False,
               executor: str = 'auto') -> Array:
    """面板求值唯一入口（政策与 v2/v3 eval_panel 一致）。

    编译一次闭包 + cs 提升 + 逐列执行；1D 数据直通；inf→NaN；
    ranked 剥最外层 cs_rank 由最终排名替代。

    [新增] 2026-10-10 `executor`（阶段 2 / E-c，方案见 ft2/docs/plans/面板原生求值方案.md）：
      · 'auto'（默认）：N ≥ VM_MIN_N 且全树适配 ⇒ 面板 VM；否则 colwise
        （回落静默但**结果逐位一致**——VM 每条 E1 指令调用与 colwise 相同
        的 1D 内核、E0/算子跑同一 numpy ufunc；回归 J 组矩阵锁定）；
      · 'colwise'：强制逐列闭包（阶段 1 路径，对拍锚）；
      · 'vm'：强制 VM——树不适配则 DSLError（红线 2：显式失败）。
    """
    data_norm = normalize_data_keys(data)
    T = N = 0
    for v in data_norm.values():
        arr = np.asarray(v, dtype=float)
        if arr.ndim == 2:
            T, N = arr.shape
            break

    if N == 0:
        if _has_cs(tree):
            raise DSLSecurityError(
                'cs_* 需要整块 2D 面板数据；单品种 1D 请走 evaluate() 且'
                '表达式不含截面函数')
        r = evaluate(tree, data_norm)
        return np.where(np.isinf(r), np.nan, r)

    work = tree
    if ranked and _is_outer_cs_rank(tree):
        work = tree.args[0]

    # ── 阶段 2：面板 VM 执行体（不适配回落见 panel_vm.try_eval_vm 文档）──
    _try_vm = None
    _force = False
    if executor != 'colwise':
        from .panel_vm import VM_MIN_N, try_eval_vm
        if executor == 'vm' or N >= VM_MIN_N:
            _try_vm = try_eval_vm
            _force = (executor == 'vm')

    if _has_cs(work):
        data_work = dict(data_norm)
        work = _hoist(work, data_work, T, N, strict, [0],
                      allow_vm=_try_vm is not None)
    else:
        data_work = data_norm

    if _try_vm is not None:
        vals = _try_vm(work, data_work, T, N, force=_force)
        if vals is not None:
            return cross_sectional_rank(vals) if ranked else vals

    vals = _colwise(work, data_work, T, N, strict)
    return cross_sectional_rank(vals) if ranked else vals
