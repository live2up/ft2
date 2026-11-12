# -*- coding: utf-8 -*-
"""
utils/ast/v4/panel_vm.py — 面板 VM（compile 阶段 2 / E-c 的 v4 侧执行体）
=============================================================================
[新增] 2026-10-10（《面板原生求值方案》P1，ft2/docs/plans/面板原生求值方案.md）。

设计（为何这样拆）：
  · **E0/算子走 Python 驱动的 2D numpy**（同一 ufunc 作用于 (T,B) 列块，
    与逐列 (T,) 构造性逐位一致——超越函数 log/exp/tanh 的 numpy-ufunc vs
    numba 1-ulp 风险整类消失）；**E1 滚动内核进 numba 分发器**
    （`core/panel_kernels._run_e1_block`，每列调用与 colwise 完全相同的
    1D 内核 ⇒ 逐位一致是构造性的）。
  · 指令流 = 拓扑序（共享子树按 id 去重 ⇒ 与 colwise 的闭包共享同值）；
    缓冲 (n_slots, B, T) 列连续布局；活性分析复用槽位（B=256 时典型
    ≤10 活槽 ⇒ MB 级内存，N=5000 面板不爆）。
  · 适配面（P1）：E0/E1 原语 + 算子 + ifelse/布尔 + Var/Const；宏先展开
    （`parse.expand_macro` 与 compile 同源）。**E1b/E2/动态槽/裸 Const
    数据位/__op_invert ⇒ build 返回 None**（auto 回落 colwise，结果不变；
    force 则 DSLError——红线 2）。E2 子树提升（hoist 推广）在 P2。

本模块不 import compile（_colwise 在 P2 提升时才需要，届时函数内惰性导入）。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from utils.ast.core.panel_kernels import EXEC_CLASS, E1_FN, _run_e1_block
from utils.ast.core.numeric import POW_RESULT_CAP

from .errors import DSLError
from .ir import (Node, Var, Const, Call, Hole,
                 BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME)
from .values import const_numeric
from .registry import CALLABLES, SAFE_CONSTANTS

__all__ = ['try_eval_vm', 'build_program', 'VM_MIN_N']

#: auto 模式的列数阈值。
#: [调整] 2026-10-10 64 → 8。原值依据"小面板 Python 调度开销本来就小"这一
#:   假设，已被实测推翻（tmp/probe_vm_minN_crossover_20261010.py，T=1700）：
#:   N=31 时 colwise→vm，轻表达式 8.1→1.5ms（5.2×）、重表达式 249→27ms（9.1×）；
#:   四种形态（E1 重 / E1 轻 / 含 pow / 含 cs）的 vm 胜出交叉点都落在 N=8
#:   （N≤6 时含 pow、含 cs 的表达式仍是 colwise 更快；N=1 全部 colwise 胜）。
#:   前置条件：pow 特化已落地（见 build_program 的 'pow_const'），VM 与 colwise
#:   逐位一致，故降阈值零数值风险。
VM_MIN_N = 8

_BLOCK = 256          # 列块宽度（内存上限与内核友好性的平衡）

# ── E0/算子 opcode 表（驱动侧 2D numpy；与 compile.py 算子表逐位镜像）──
_E0_UNARY = {  # DSL 名 → op 码（数据位 1 个的逐元素原语）
    'abs': 'abs', 'log': 'log', 'sqrt': 'sqrt', 'sign': 'sign',
    'exp': 'exp', 'tanh': 'tanh', 'sigmoid': 'sigmoid', 'relu': 'relu',
    'neg': 'neg', 'gauss': 'gauss', 'p4': 'p4', 'softsign': 'softsign',
    'square_sigmoid': 'square_sigmoid', 'sin': 'sin', 'cos': 'cos',
    'logret': 'logret',
}
_E0_PARAM1 = {'signed_power': 'signed_power'}        # p1 = exponent
_E0_SHIFT = {'ts_delta': 'delta', 'ts_delay': 'delay', 'ts_roc': 'roc'}
_E0_BINARY = {'max': 'maximum', 'min': 'minimum'}
_OP_BIN = {
    '__op_add': 'add', '__op_sub': 'sub', '__op_mul': 'mul',
    '__op_div': 'div', '__op_floordiv': 'floordiv', '__op_mod': 'mod',
    '__op_pow': 'pow',
    '__op_eq': 'eq', '__op_ne': 'ne', '__op_lt': 'lt',
    '__op_le': 'le', '__op_gt': 'gt', '__op_ge': 'ge',
}
_OP_UNARY = {'__op_neg': 'neg', '__op_pos': 'pos', '__op_not': 'not'}

# ── VM 显式不适配的算子（不留"静默漏"）────────────────────────────────
# [新增] 2026-10-21：完备性用例（v4 回归 `test_panel_vm_operator_coverage`）要求
#   `_OP_BIN ∪ _OP_UNARY ∪ _VM_UNSUPPORTED == BINOP ∪ UNARY ∪ CMP`。
# `__op_invert` = 可解析但**不可求值**的历史算子：closure 路径用 `operator.inv`，
#   对 float 面板直接 TypeError（实测）；且无任何生产方生成它（GP/MCTS 造树只走
#   注册原语，逻辑变异用 `__op_not`）。保留名字仅为兼容 Python 语法面，VM 不实现。
_VM_UNSUPPORTED = frozenset({'__op_invert'})


class Program:
    """编译产物：steps + 槽数 + 输出槽（小对象；构建 µs 级，暂不缓存）。"""

    __slots__ = ('steps', 'n_slots', 'out_slot', 'n_instr_vm')

    def __init__(self, steps, n_slots, out_slot, n_instr_vm):
        self.steps = steps
        self.n_slots = n_slots
        self.out_slot = out_slot
        self.n_instr_vm = n_instr_vm      # 观测用：进 numba 的指令条数


# ============================================================
# 宏展开（与 compile 同源：parse.expand_macro；bottom-up 递归到无宏）
# ============================================================

def _expand_all_macros(node: Node) -> Node:
    if not isinstance(node, Call):
        return node
    args = tuple(_expand_all_macros(a) for a in node.args)
    node = Call(name=node.name, args=args)
    spec = CALLABLES.get(node.name)
    if spec is not None and spec.is_macro:
        from .parse import expand_macro
        return _expand_all_macros(expand_macro(node))
    return node


# ============================================================
# 适配判定 + 构建
# ============================================================

def _node_ok(node: Node) -> bool:
    """单节点 VM 适配（P1 口径；整体适配由构建期递归保证）。"""
    if isinstance(node, Var):
        return True
    if isinstance(node, Const):
        # str（枚举槽实参）不进 VM；bool 归一 1.0/0.0（与 compile 同）
        return isinstance(node.value, (int, float, np.integer, np.floating,
                                       bool))
    if isinstance(node, Hole):
        return False
    if not isinstance(node, Call):
        return False
    name = node.name
    if name in _OP_BIN or name in _OP_UNARY:
        return True
    if name in BOOL_NAMES or name == IF_NAME:
        return True
    if name == '__op_invert':
        return False                       # 浮点按位取反语义诡异，回落 colwise
    spec = CALLABLES.get(name)
    if spec is None or spec.is_macro:
        return False                       # 宏应先被 _expand_all_macros 展开
    cls = EXEC_CLASS.get(name)
    if cls == 'E0':
        if name not in _E0_UNARY and name not in _E0_PARAM1 \
                and name not in _E0_SHIFT and name not in _E0_BINARY:
            return False
    elif cls == 'E1':
        if name not in E1_FN:
            return False
    else:
        return False                       # E1b/E2/cs ⇒ P1 不适配
    # 标量槽必须全是数值 Const（VM 不做运行期槽校验——字面量已在 parse 闸过；
    # bool/str 枚举槽不进 VM：cs 系已被 hoist，persist 无枚举槽）
    for i in range(spec.data_args, len(node.args)):
        a = node.args[i]
        if not isinstance(a, Const):
            return False
        if not isinstance(a.value, (int, float, np.integer, np.floating)) \
                or isinstance(a.value, bool):
            return False
    # persist 的 n<1 历史分支（P2-5 负索引回绕）不进 VM
    if name == 'persist' and float(node.args[1].value) < 1:
        return False
    return True


def build_program(tree: Node) -> Optional[Program]:
    """IR → 指令流；任何节点不适配 ⇒ None（调用方回落 colwise）。

    共享子树按 id 去重（同一对象只算一次——与 colwise 闭包共享同值）。
    """
    from .surgery import const_data_sites
    if const_data_sites(tree):
        return None                        # 数据位裸 Const：colwise 复现其口径
    steps: List[tuple] = []
    slot_of: Dict[int, int] = {}

    def emit(node: Node) -> Optional[int]:
        key = id(node)
        if key in slot_of:
            return slot_of[key]
        if not _node_ok(node):
            return None
        slot = len(slot_of)
        slot_of[key] = slot
        if isinstance(node, Var):
            if node.name in SAFE_CONSTANTS:
                steps.append(('const', slot, float(SAFE_CONSTANTS[node.name])))
            else:
                steps.append(('var', slot, node.name))
            return slot
        if isinstance(node, Const):
            # [重构] 2026-10-22 常量值域收口：与 compile._build 共用
            #   `values.const_numeric`（原为两份逐字重复的 bool/float 判断）。
            steps.append(('const', slot, const_numeric(node.value)))
            return slot
        name = node.name
        # [修复] 2026-10-10 pow 特化：指数为数值 Const 时走 'pow_const' 标量路径。
        #   原因：VM 的 'const' 步把标量参数物化成完整 (B,T) 缓冲，numpy 对
        #   "两操作数同形连续"的 power 调通用 libm pow（≤1 ULP 误差）；而 colwise
        #   的 Const 是 size-1 数组（stride 0），numpy 走标量指数专用内核
        #   （expo=2→x*x、0.5→sqrt、-1→倒数），两者在少数输入上差 1 ULP。
        #   实测（tmp/probe_vm_pow_mech_20261010.py）：`CLOSE ** 2` 差 1 ULP，
        #   且 size-1 侧精确；expo ∈ {-1, 0.5, 2} 有差异、{0, 1} 数值恒等、
        #   其余指数两边都走 libm pow 无差异（可证伪判据全部命中）。
        #   修法 = 用 size-1 形态复刻 colwise，恢复逐位一致（不改任何数值口径）。
        if name == '__op_pow' and isinstance(node.args[1], Const) \
                and isinstance(node.args[1].value,
                               (int, float, np.integer, np.floating, bool)):
            s0 = emit(node.args[0])
            if s0 is None:
                return None
            steps.append(('np', 'pow_const', slot, s0, -1,
                          float(node.args[1].value)))
            return slot
        child_slots = []
        for a in node.args:
            s = emit(a)
            if s is None:
                return None
            child_slots.append(s)
        if name in _OP_BIN:
            steps.append(('np', _OP_BIN[name], slot,
                          child_slots[0], child_slots[1], 0.0))
        elif name in _OP_UNARY:
            steps.append(('np', _OP_UNARY[name], slot, child_slots[0],
                          -1, 0.0))
        elif name in BOOL_NAMES:
            # 镜像 compile：and = min(1,·) 起链 / or = max(0,·) 起链
            steps.append(('np',
                          'and_start' if name == BOOL_NAMES[0] else 'or_start',
                          slot, child_slots[0], -1, 0.0))
            for s in child_slots[1:]:
                steps.append(('np', 'and' if name == BOOL_NAMES[0] else 'or',
                              slot, slot, s, 0.0))
        elif name == IF_NAME:
            steps.append(('np3', 'ifelse', slot, child_slots[0],
                          child_slots[1], child_slots[2]))
        else:
            spec = CALLABLES[name]
            da = spec.data_args
            params = [float(node.args[i].value)
                      for i in range(da, len(node.args))]
            if name in _E0_UNARY:
                steps.append(('np', _E0_UNARY[name], slot, child_slots[0],
                              -1, 0.0))
            elif name in _E0_PARAM1:
                steps.append(('np', 'signed_power', slot, child_slots[0],
                              -1, params[0]))
            elif name in _E0_SHIFT:
                steps.append(('np', _E0_SHIFT[name], slot, child_slots[0],
                              -1, params[0]))
            elif name in _E0_BINARY:
                steps.append(('np', _E0_BINARY[name], slot, child_slots[0],
                              child_slots[1], 0.0))
            else:                            # E1 → numba 指令
                in2 = child_slots[1] if da >= 2 else -1
                p1 = params[0] if params else 0.0
                p2 = params[1] if len(params) > 1 else 0.0
                steps.append(('nj', E1_FN[name], slot, child_slots[0], in2,
                              p1, p2))
        return slot

    out_slot = emit(tree)
    if out_slot is None:
        return None
    return _compact(steps, out_slot)


def _compact(steps: List[tuple], out_slot: int) -> Program:
    """两遍收尾：① 连续 nj 步合并为一个 nj_run；② 活性分析压缩槽位。

    树深 ≤8 的典型表达式活槽 ≤10 ⇒ 缓冲 (n_slots, B, T) 在 B=256 下 MB 级，
    N=5000 全列循环时内存与列数解耦。根槽钉住（写出后被驱动读，不回收）。
    """
    # ① nj 合并
    merged: List[tuple] = []
    nj_buf: List[tuple] = []

    def _flush():
        if nj_buf:
            ai = np.array([(t[1], t[2], t[3], t[4]) for t in nj_buf],
                          dtype=np.int64)
            af = np.array([(t[5], t[6]) for t in nj_buf], dtype=np.float64)
            merged.append(('nj_run', ai, af))
            nj_buf.clear()

    for st in steps:
        if st[0] == 'nj':
            nj_buf.append(st)
        else:
            _flush()
            merged.append(st)
    _flush()

    # ② 线性扫描：写入时分配（优先复用空闲槽），读取方在 last_use 步后回收
    def _rw(st):
        """返回 (写入槽 list, 读取槽 list)。"""
        if st[0] in ('var', 'const'):
            return [st[1]], []
        if st[0] == 'np3':
            return [st[2]], [st[3], st[4], st[5]]
        if st[0] == 'np':
            rs = [st[3]] + ([st[4]] if st[4] >= 0 else [])
            return [st[2]], rs
        # nj_run
        ws, rs = [], []
        for r in range(st[1].shape[0]):
            ws.append(int(st[1][r, 1]))
            for c in (2, 3):
                s = int(st[1][r, c])
                if s >= 0:
                    rs.append(s)
        return ws, rs

    last_use: Dict[int, int] = {}
    for i, st in enumerate(merged):
        ws, rs = _rw(st)
        for s in ws:
            last_use.setdefault(s, i)
        for s in rs:
            last_use[s] = i
    last_use[out_slot] = len(merged)           # 根槽钉住（驱动在循环后读）

    free: List[int] = []
    remap: Dict[int, int] = {}
    n_slots = 0
    for i, st in enumerate(merged):
        ws, rs = _rw(st)
        for w in ws:
            if w not in remap:
                if free:
                    remap[w] = free.pop()
                else:
                    remap[w] = n_slots
                    n_slots += 1
        for s in rs:
            if last_use[s] == i:
                free.append(remap[s])

    final: List[tuple] = []
    for st in merged:
        if st[0] == 'nj_run':
            ai = st[1].copy()
            for r in range(ai.shape[0]):
                ai[r, 1] = remap[int(ai[r, 1])]
                for c in (2, 3):
                    if int(ai[r, c]) >= 0:
                        ai[r, c] = remap[int(ai[r, c])]
            final.append(('nj_run', ai, st[2]))
        elif st[0] in ('var', 'const'):
            final.append((st[0], remap[st[1]], st[2]))
        elif st[0] == 'np3':
            final.append(('np3', st[1], remap[st[2]], remap[st[3]],
                          remap[st[4]], remap[st[5]]))
        else:
            final.append(('np', st[1], remap[st[2]], remap[st[3]],
                          remap[st[4]] if st[4] >= 0 else -1, st[5]))
    n_nj = int(sum(a[1].shape[0] for a in final if a[0] == 'nj_run'))
    return Program(final, n_slots, remap[out_slot], n_nj)


# ============================================================
# 驱动（列块循环；E0/算子 = 2D numpy，E1 = numba 分发器）
# ============================================================

def _pow_mask_overflow(ob: np.ndarray) -> None:
    """[新增] 2026-11-12 幂运算结果溢出守卫（原地，对齐 colwise safe_pow）。

    溢出/非有限或超出 ``POW_RESULT_CAP`` 的位 → NaN（不截断成有限假值）。
    与 ``safe_pow`` 的 ``where(bad, nan, out)`` 等价：仅"坏位"写 NaN，
    好位保持 ``np.power`` 原值 ⇒ 与 colwise 逐位一致。
    """
    bad = ~np.isfinite(ob) | (np.abs(ob) > POW_RESULT_CAP)
    if np.any(bad):
        np.putmask(ob, bad, np.nan)


def _np_step(op, bufs, B, out, a, b, p1):
    """E0/算子的 2D numpy 执行（与 compile 算子表/包装层逐位镜像）。

    [优化] 2026-10-10（P2-A/B，用户拍板"按 A+B 实施"）：全部改走 ufunc 的
    `out=` 原地写入，消除"先分配临时数组、再整体拷回缓冲"的开销；log/logret
    另把 boolean-mask 索引（`r[m] = np.log(x[m])`）换成 `out=+where=`。
    实测单步收益（tmp/probe_e0_outparam_parallel_20261010.py，B=256/T=1700）：
    abs 5.34× / add 7.91× / sqrt 1.87× / exp 1.47× / tanh 1.12×；
    log 1.75× / logret 1.64×（tmp/probe_e0_impl_opt_20261010.py）。
    红线不变：**逐位一致**（同一 ufunc、同一输入，仅改写出位置）——由回归套件
    与独立对拍 4031 用例锁定。需要保留 NaN 洞的分支统一改法 = "先填 nan +
    `where=` 只写有效位"（`where=` 不写的位置保持预填的 nan，与旧写法同值）。
    """
    ob = bufs[out][:B]                  # 输出视图（只取一次）
    xa = bufs[a][:B]
    if op == 'abs':
        np.abs(xa, out=ob)
    elif op == 'log':
        # 旧写法 r=full_like(nan); m=x>1e-10; r[m]=log(x[m])（临时数组+掩码索引）
        ob[:] = np.nan
        np.log(xa, out=ob, where=xa > 1e-10)
    elif op == 'sqrt':
        np.maximum(xa, 0.0, out=ob)
        np.sqrt(ob, out=ob)
    elif op == 'sign':
        np.sign(xa, out=ob)
    elif op == 'exp':
        np.clip(xa, -50, 50, out=ob)
        np.exp(ob, out=ob)
    elif op == 'tanh':
        np.tanh(xa, out=ob)
    elif op == 'sigmoid':
        np.clip(xa, -500, 500, out=ob)
        np.negative(ob, out=ob)
        np.exp(ob, out=ob)
        np.add(ob, 1.0, out=ob)
        np.divide(1.0, ob, out=ob)
    elif op == 'relu':
        np.maximum(xa, 0.0, out=ob)
    elif op == 'neg':
        np.negative(xa, out=ob)
    elif op == 'pos':
        np.positive(xa, out=ob)
    elif op == 'gauss':
        # -x**2 的幂保持与旧写法同一调用形态（np.power 标量指数），只加 out=
        np.power(xa, 2, out=ob)
        np.negative(ob, out=ob)
        np.exp(ob, out=ob)
    elif op == 'p4':
        np.power(xa, 4, out=ob)
        np.negative(ob, out=ob)
        np.exp(ob, out=ob)
    elif op == 'softsign':
        np.abs(xa, out=ob)
        np.add(ob, 1.0, out=ob)
        np.divide(xa, ob, out=ob)
    elif op == 'square_sigmoid':
        # [说明] 分子分母同含 x**2，保留一个中间量（无法只用单一缓冲）
        sq = np.power(xa, 2)
        np.add(sq, 1.0, out=ob)
        np.divide(sq, ob, out=ob)
    elif op == 'sin':
        np.sin(xa, out=ob)
    elif op == 'cos':
        np.cos(xa, out=ob)
    elif op == 'signed_power':
        # [说明] 需 |x|^p 与 sign(x) 两个中间量，保留一个临时（sign 侧）
        np.abs(xa, out=ob)
        np.power(ob, p1, out=ob)
        np.multiply(np.sign(xa), ob, out=ob)
    elif op == 'logret':
        # logret = safe_log(x / ts_delay(x,1))（内层是普通除法，与包装层同）
        ob[:] = np.nan
        q = xa[:, 1:] / xa[:, :-1]
        np.log(q, out=ob[:, 1:], where=q > 1e-10)
    elif op in ('delta', 'delay', 'roc'):
        d = int(p1)
        ob[:] = np.nan
        if op == 'delta':
            np.subtract(xa[:, d:], xa[:, :-d], out=ob[:, d:])
        elif op == 'delay':
            ob[:, d:] = xa[:, :-d]
        else:
            # [修复] 2026-10-10 P2-B 自查发现的坑：分子必须用独立临时。
            #   若把分子先写进 ob[:, d:] 再用 where= 做除法，分母无效位会**残留
            #   分子值**，而旧写法（np.where(..., nan) 当分母）那里是 NaN —— 实测
            #   在 extreme 面板（含 1e-15）暴露 63 例 NaN 位置不一致。故此处回到
            #   "临时分子 + where= 只写有效位"（ob[:, d:] 仍是预填的整块 nan）。
            num = xa[:, d:] - xa[:, :-d]
            np.divide(num, xa[:, :-d], out=ob[:, d:],
                      where=np.abs(xa[:, :-d]) > 1e-10)
    elif op == 'maximum':
        np.maximum(xa, bufs[b][:B], out=ob)
    elif op == 'minimum':
        np.minimum(xa, bufs[b][:B], out=ob)
    elif op == 'add':
        np.add(xa, bufs[b][:B], out=ob)
    elif op == 'sub':
        np.subtract(xa, bufs[b][:B], out=ob)
    elif op == 'mul':
        np.multiply(xa, bufs[b][:B], out=ob)
    elif op == 'div':
        xb = bufs[b][:B]
        ob[:] = np.nan
        np.divide(xa, xb, out=ob, where=np.abs(xb) > 1e-10)
    elif op == 'floordiv':
        xb = bufs[b][:B]
        ob[:] = np.nan
        np.divide(xa, xb, out=ob, where=np.abs(xb) > 1e-10)
        np.floor(ob, out=ob)
    elif op == 'mod':
        xb = bufs[b][:B]
        ob[:] = np.nan
        with np.errstate(invalid='ignore', divide='ignore'):
            np.mod(xa, xb, out=ob, where=np.abs(xb) > 1e-10)
    elif op == 'pow':
        # [修复] 2026-11-12 底数不再 clip ±1e6（原写法使 |a|>1e6 时结果退化
        #   为常数）；指数仍钳 ±10，结果溢出/非有限 → NaN。走 out= 原地写，
        #   掩码用 putmask 等价 colwise safe_pow 的 where 副本（数值同位）。
        np.power(xa, np.clip(bufs[b][:B], -10, 10), out=ob)
        _pow_mask_overflow(ob)
    elif op == 'pow_const':
        # [修复] 2026-10-10 pow 特化的执行侧（见 build_program 处说明）：
        #   指数用 **size-1 数组**形态传入，与 colwise 的 Const（np.array([v])）
        #   逐字一致 ⇒ numpy 走标量指数专用内核 ⇒ 与 colwise 逐位一致。
        #   [注意] 加 out= 不影响该特化（写出位置与计算路径无关），
        #   切忌把指数改成 Python 标量以外的形态。
        # [修复] 2026-11-12 只去掉底数 clip（同上），指数形态一字不动。
        np.power(xa, np.clip(np.array([p1]), -10, 10), out=ob)
        _pow_mask_overflow(ob)
    elif op == 'not':
        np.equal(xa, 0.0, out=ob)
    elif op == 'eq':
        np.subtract(xa, bufs[b][:B], out=ob)
        np.abs(ob, out=ob)
        np.less(ob, 1e-10, out=ob)
    elif op == 'ne':
        np.subtract(xa, bufs[b][:B], out=ob)
        np.abs(ob, out=ob)
        np.greater_equal(ob, 1e-10, out=ob)
    elif op == 'lt':
        np.less(xa, bufs[b][:B], out=ob)
    elif op == 'le':
        np.less_equal(xa, bufs[b][:B], out=ob)
    elif op == 'gt':
        np.greater(xa, bufs[b][:B], out=ob)
    elif op == 'ge':
        np.greater_equal(xa, bufs[b][:B], out=ob)
    elif op == 'and_start':
        np.minimum(1.0, xa, out=ob)
    elif op == 'or_start':
        np.maximum(0.0, xa, out=ob)
    elif op == 'and':
        np.minimum(xa, bufs[b][:B], out=ob)
    elif op == 'or':
        np.maximum(xa, bufs[b][:B], out=ob)
    else:
        raise DSLError(f'panel_vm: 未知 np op {op!r}')


def eval_vm(prog: Program, data: Dict[str, np.ndarray],
            T: int, N: int) -> np.ndarray:
    """在 (T,N) 面板上跑指令流 → (T,N) float64（终局 inf→NaN，与 _colwise 同）。"""
    bufs = np.empty((prog.n_slots, _BLOCK, T), dtype=np.float64)
    result = np.full((T, N), np.nan)
    for b0 in range(0, N, _BLOCK):
        B = min(_BLOCK, N - b0)
        for st in prog.steps:
            kind = st[0]
            if kind == 'var':
                # 键大写归一（normalize_data_keys 口径；与 compile._name_lookup 同）
                arr = data[st[2].upper()]
                if arr.ndim == 2:
                    bufs[st[1]][:B] = arr[:, b0:b0 + B].T
                else:
                    bufs[st[1]][:B] = np.asarray(arr, dtype=float)[None, :]
            elif kind == 'const':
                bufs[st[1]][:B] = st[2]
            elif kind == 'np3':               # ifelse
                bufs[st[2]][:B] = np.where(bufs[st[3]][:B] > 0,
                                           bufs[st[4]][:B], bufs[st[5]][:B])
            elif kind == 'nj_run':
                _run_e1_block(st[1], st[2], bufs, B)
            else:
                _np_step(st[1], bufs, B, st[2], st[3], st[4], st[5])
        result[:, b0:b0 + B] = bufs[prog.out_slot][:B].T
    return np.where(np.isinf(result), np.nan, result)


# ============================================================
# eval_panel 的入口（P1：仅全适配树；P2 再加非适配子树提升）
# ============================================================

def try_eval_vm(tree: Node, data: Dict[str, np.ndarray], T: int, N: int,
                *, force: bool = False) -> Optional[np.ndarray]:
    """全树适配 ⇒ VM 求值；否则 None（auto 回落）/ DSLError（force，红线2）。"""
    work = _expand_all_macros(tree)
    prog = build_program(work)
    if prog is None:
        if force:
            raise DSLError(
                '表达式不适配面板 VM（含 E1b/E2 原语、动态槽、__op_invert、'
                'Hole 或数据位裸 Const）；executor=auto 会自动回落 colwise')
        return None
    return eval_vm(prog, data, T, N)
