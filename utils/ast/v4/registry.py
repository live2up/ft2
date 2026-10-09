# -*- coding: utf-8 -*-
"""
utils/ast/v4/registry.py — 声明层（冻结 dataclass + 事实出口 + 造树原语）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1。语义与 v3 registry 同源（Slot/validate_slot/
装载/注册闸逐行对齐），四处结构性差异:

  ① 宏模板载体 ast → **IR Node**（拍板 D9=①：T1/T2/T3 原样搬用，
    `FuncSpec.template: Optional[Node]`；展开走 parse._substitute 纯函数，
    v3 的 deepcopy 防污染在 frozen IR 下结构性不需要）
  ② 造树原语 make_var/make_const/make_call 产出 **IR 节点**（v3 产 ast）
  ③ **SearchSpace 拆分为事实/策略**（拍板 D7=①，配套 Y2）:
    v3 SearchSpace 的采样出口（sample_call/sample_params/resample_slot/
    sample_function/build_call）**不在 v4** —— 采样器由 `utils/search`
    直读 `utils/ast/core` 声明数据实现（阶段 3）；v4 只保留事实面
    `ScopeFacts`（arity/slots/siblings/check_call/violations/check）。
    rng 消耗顺序契约（v3 `_build_call_args` 口径）随迁 search，Y4。
  ④ **算子名保留**: 'add'…'ifelse' 等（ir.OPERATORS）在注册期即拒绝
    （`_make_func_spec` 闸）——IR 里它们是归约算子，一个语义一个名字。

另外 D5=①：FuncSpec 增加可选 `out_kind` 事实标注（numeric/predicate），
core 声明尚未提供该字段时恒为 None（零行为变更，纯元数据出口）。
"""
from __future__ import annotations

import ast
import inspect
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .errors import DSLError, DSLParamError, ScopeError
from .ir import Node, Var, Const, Call, is_operator

# ── 版本中立原语层（内核 + 声明数据；v4 是 core 的第三代消费引擎）──
from utils.ast.core import (
    DECLARATIONS, VARIABLES, BETA_MACRO, TS_VAR_MACRO,
    VALID_FUNC_CATEGORIES, resolve_primitive,
)

__all__ = [
    'Slot', 'FuncSpec', 'VarSpec', 'ScopeFacts',
    'CALLABLES', 'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'MACROS',
    'by_category', 'list_macros', 'is_cross_sectional',
    'VALID_FUNC_CATEGORIES', 'SAFE_CONSTANTS', 'valid_var_prefixes',
    'is_valid_variable', 'get_var_category',
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_variable', 'unregister_macro',
    'validate_slot', 'slots_from_declaration',
    'make_var', 'make_const', 'make_call',
]

SAFE_CONSTANTS = {'True': 1.0, 'False': 0.0, 'None': 0.0,
                  'pi': float(np.pi), 'e': float(np.e)}

_NAME_RE = re.compile(r'^[a-z][a-z0-9_]*$')


# ============================================================
# 冻结声明类型
# ============================================================

@dataclass(frozen=True)
class Slot:
    """标量参数位声明（与 v3 Slot 同口径：kind/min/max/pool/hard/choices）。

    [变更] 2026-10-07（与 v3 同步）：kind 加 `'enum'`（承载 bool/str 形参）
    与 `choices`（enum 取值集合，必填）。v4 消费**同一份** core 声明 ⇒ 必须与
    v3 同步解析，否则装载期即报（实测过一次）。

    [调整] 2026-10-07 严格参数口径（与 v3 同步）：原 `default`（可省性）**已
    删除** —— 参数一律必填，声明携带 default 即装载期报错；内核签名默认值属
    实现便利，登记在 v3 侧台账（见 v3/registry.IMPL_DEFAULT_LEDGER），不进
    DSL 表面。
    """
    name: str
    kind: str                       # 'int' | 'float' | 'enum'
    min: Optional[float] = None
    max: Optional[float] = None
    pool: Optional[Tuple[Any, ...]] = None
    hard: bool = False
    choices: Optional[Tuple[Any, ...]] = None


_SLOT_DICT_KEYS = frozenset({'name', 'kind', 'min', 'max', 'pool', 'hard',
                             'choices'})
# [新增] 2026-10-07 严格口径：`default` 已从声明 schema 移除，出现即明确报错。
_REMOVED_SLOT_KEYS = frozenset({'default'})


def _normalize_enum(value, choices) -> Any:
    """枚举成员归一化 → canonical 值；不合法返回 None（与 v3 逐行同）。"""
    for c in choices:
        if isinstance(c, bool):
            if isinstance(value, bool):
                if value is c:
                    return c
            elif isinstance(value, int) and not isinstance(value, bool):
                if int(value) == int(c):
                    return c
        elif isinstance(c, str):
            if isinstance(value, str) and value == c:
                return c
        elif type(value) is type(c) and value == c:
            return c
    return None


def slots_from_declaration(raw) -> Tuple[Slot, ...]:
    """声明 `slots=(...)` → Slot 序列（唯一入口，与 v3 同校验）。

    两种写法：① 具名 dict `{name, kind, min, max, pool, hard, choices}`
    ② 旧 6 元组（兼容期）。kind ∈ {'int','float','enum'}；enum 必带非空
    `choices` 且不得与 min/max/pool/hard 同现。

    [严格口径 2026-10-07] **不接受 `default`**（参数一律必填）：出现即报错。
    """
    out: List[Slot] = []
    for item in (raw or ()):
        if isinstance(item, Slot):
            out.append(item)
            continue
        if isinstance(item, dict):
            removed = set(item) & _REMOVED_SLOT_KEYS
            if removed:
                raise DSLError(
                    f"slot 声明不接受 {sorted(removed)}：严格参数口径下参数一律"
                    f"必填（内核默认值属实现便利，登记在 v3 侧台账）")
            unknown = set(item) - _SLOT_DICT_KEYS
            if unknown:
                raise DSLError(f"slot 声明含未知键 {sorted(unknown)}（允许: "
                               f"{sorted(_SLOT_DICT_KEYS)}）")
            name, kind = item.get('name'), item.get('kind')
            mn, mx = item.get('min'), item.get('max')
            pool, hard = item.get('pool'), item.get('hard', False)
            choices = item.get('choices')
        elif isinstance(item, (tuple, list)):
            if len(item) != 6:
                raise DSLError(
                    f"slot 声明必须是 6 元组 (name, kind, min, max, pool, hard) "
                    f"或具名 dict，实得 {item!r}")
            name, kind, mn, mx, pool, hard = item
            choices = None
        else:
            raise DSLError(f"slot 声明类型不支持: {type(item).__name__}（{item!r}）")
        if not isinstance(name, str) or not name:
            raise DSLError(f"slot 名必须是非空字符串，实得 {name!r}")
        if kind not in ('int', 'float', 'enum'):
            raise DSLError(f"slot '{name}' 的 kind 必须是 'int' / 'float' / "
                           f"'enum'，实得 {kind!r}")
        pool = tuple(pool) if pool else None
        choices = tuple(choices) if choices else None
        if kind == 'enum':
            if not choices:
                raise DSLError(f"enum 槽 '{name}' 必须声明非空 choices")
            if mn is not None or mx is not None or pool is not None or hard:
                raise DSLError(
                    f"enum 槽 '{name}' 不得与 min/max/pool/hard 同现"
                    f"（取值集合由 choices 表达）")
        else:
            if choices is not None:
                raise DSLError(f"仅 enum 槽可声明 choices（槽 '{name}'）")
            if kind == 'int' and pool is not None:
                bad = [v for v in pool if not isinstance(v, int)
                       or isinstance(v, bool)]
                if bad:
                    raise DSLError(
                        f"int 槽 '{name}' 的候选池含非整数: {bad} —— "
                        f"整数槽只能取整数窗口")
        out.append(Slot(name=name, kind=kind, min=mn, max=mx, pool=pool,
                        hard=bool(hard), choices=choices))
    return tuple(out)


@dataclass(frozen=True)
class FuncSpec:
    """原语/宏统一声明（纯数据，可 pickle）——唯一真相表 CALLABLES 的元素。

    与 v3 FuncSpec 的差异: template 为 IR Node（宏）；新增 out_kind 可选
    事实标注（D5=①）；其余字段同 v3（n_min/n_max/n_args 纯声明推导）。
    """
    name: str
    func: Optional[Callable]
    category: str
    data_args: int
    data_vars: Optional[Tuple[str, ...]]
    description: str
    slots: Tuple[Slot, ...] = ()
    sig_arity: Optional[Tuple[int, int]] = None
    # ── 宏形态专用（原语恒为 None / ()）──
    template: Optional[Node] = None      # [v4] 参数化 IR（形参 = Var 占位符）
    params: Tuple[str, ...] = ()
    # ── D5=① 输出类型事实标注（numeric/predicate；core 未提供时 None）──
    out_kind: Optional[str] = None

    @property
    def is_macro(self) -> bool:
        return self.template is not None

    @property
    def kind(self) -> str:
        return 'macro' if self.is_macro else 'primitive'

    @property
    def slot_names(self) -> Tuple[str, ...]:
        return tuple(s.name for s in self.slots)

    @property
    def n_min(self) -> int:
        return self.n_args

    @property
    def n_max(self) -> int:
        return self.n_args

    @property
    def n_args(self) -> int:
        return self.data_args + len(self.slots)

    # [删除] 2026-10-07 严格参数口径（与 v3 同步）：原 `n_required`（数据位 +
    #   无 default 的槽数）随"可选槽"机制移除 —— 参数一律必填 ⇒ 实参下限恒等于
    #   `n_args`，`n_min == n_max == n_args` 恢复为**无条件**不变量。

    # ── pickle: func 按名引用（跨进程恢复经注册表取回；template 随声明 pickle）──
    def __getstate__(self):
        state = dict(self.__dict__)
        if self.func is not None:
            state['func'] = ('by-name', self.name)
        return state

    def __setstate__(self, state):
        ref = state.pop('func', None)
        if isinstance(ref, tuple) and ref[0] == 'by-name':
            state['func'] = CALLABLES[ref[1]].func
        for k, v in state.items():
            object.__setattr__(self, k, v)


@dataclass(frozen=True)
class VarSpec:
    """变量白名单条目（与 v3 同）。"""
    name: str
    category: str = '自定义'
    is_prefix: bool = False
    description: str = ''


# ============================================================
# 标量槽校验（parse 期字面量闸 + 运行期动态实参闸共用，与 v3 逐行同）
# ============================================================

# [调整] 2026-10-08 参数序 (value, slot) → (slot, value)：与 slot_const(slot, value)
#   同序（v4 内唯一"槽+值"反序残留）；v4 命名独立于 v3（用户拍板）。全库 5 个
#   调用点（parse ×3 / surgery ×1 / compile ×1）均为关键字传参，零调用点改动。
def validate_slot(slot: Slot, value, func_name: str, param_name: str) -> Any:
    """类型 + 值域校验（口径与 v3 一致：pool 只作采样偏好不作硬闸）。

    [变更] 2026-10-07（与 v3 同步）：新增 `enum` 槽分支（只收 choices 成员，
    bool 集合另收 `0/1` 并归一化、拒 float）；返回值升级为**规范化后的值**。
    """
    if slot.kind == 'enum':
        norm = _normalize_enum(value, slot.choices or ())
        if norm is None:
            raise DSLParamError(
                f"参数 '{param_name}'={value!r} 不在枚举 "
                f"{list(slot.choices or ())} 内"
                f"（函数: '{func_name}'，槽: {slot.name}）")
        return norm
    if isinstance(value, bool) or not isinstance(
            value, (int, float, np.integer, np.floating)):
        raise DSLParamError(
            f"参数 '{param_name}'={value!r} 必须是数值标量（函数: '{func_name}'）")
    if isinstance(value, (float, np.floating)) and not np.isfinite(float(value)):
        raise DSLParamError(
            f"参数 '{param_name}'={value!r} 非有限实数"
            f"（NaN/±inf 不允许；函数: '{func_name}'）")
    if slot.kind == 'int':
        if isinstance(value, (float, np.floating)):
            raise DSLParamError(
                f"参数 '{param_name}'={value!r} 必须是**整数**"
                f"（int 型槽不接受 float；函数: '{func_name}'，槽: {slot.name}）")
        iv = int(value)
        lo = 1 if slot.min is None else int(slot.min)
        if iv < lo:
            raise DSLParamError(
                f"参数 '{param_name}'={iv} 无效（函数: '{func_name}'，"
                f"槽 {slot.name}）：必须是 ≥ {lo} 的整数")
        return iv
    fv = float(value)
    if slot.hard and slot.pool is None:
        if (slot.min is not None and fv < slot.min) or \
           (slot.max is not None and fv > slot.max):
            raise DSLParamError(
                f"参数 '{param_name}'={fv} 超出硬域 [{slot.min}, {slot.max}]"
                f"（函数: '{func_name}'，槽: {slot.name}）")
    if slot.hard and slot.pool is not None and fv not in slot.pool:
        raise DSLParamError(
            f"参数 '{param_name}'={fv} 不在硬域枚举 {list(slot.pool)} 内"
            f"（函数: '{func_name}'，槽: {slot.name}）")
    return fv


# ============================================================
# 注册表 —— 唯一真相 + 派生视图（与 v3 同设计）
# ============================================================

CALLABLES: Dict[str, FuncSpec] = {}
_VAR_REGISTRY: Dict[str, VarSpec] = {}

# 兼容别名（阶段 3 消费端迁移后硬删除，同 v3 TODO）
FUNC_REGISTRY = CALLABLES


class _DerivedNameMap(Mapping):
    """由 CALLABLES 实时派生的只读 名字→FuncSpec 视图（按谓词筛选）。"""

    __slots__ = ('_pred', '_label')

    def __init__(self, pred, label: str):
        self._pred = pred
        self._label = label

    def __getitem__(self, name: str) -> FuncSpec:
        spec = CALLABLES.get(name)
        if spec is None or not self._pred(spec):
            raise KeyError(name)
        return spec

    def __contains__(self, name) -> bool:
        spec = CALLABLES.get(name)
        return spec is not None and bool(self._pred(spec))

    def __iter__(self):
        return iter(sorted(n for n, s in CALLABLES.items() if self._pred(s)))

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return f'<derived {self._label} view: {len(self)} entries>'


class _DerivedCategoryMap(Mapping):
    """由 CALLABLES 实时派生的只读 分类→tuple(名字) 视图。"""

    __slots__ = ()

    def __contains__(self, category) -> bool:
        # 显式实现（避开 Mapping 默认实现与 __getitem__ 互调 RecursionError）
        return any(s.category == category for s in CALLABLES.values())

    def __getitem__(self, category: str) -> Tuple[str, ...]:
        if category not in self:
            raise KeyError(category)
        return tuple(sorted(n for n, s in CALLABLES.items()
                            if s.category == category))

    def __iter__(self):
        return iter(sorted({s.category for s in CALLABLES.values()}))

    def __len__(self) -> int:
        return len({s.category for s in CALLABLES.values()})

    def __repr__(self) -> str:
        return f'<derived category view: {sorted(self)}>'


FUNC_CATEGORIES = _DerivedCategoryMap()
MACROS = _DerivedNameMap(lambda s: s.is_macro, 'macro')


def by_category(category: str) -> Tuple[str, ...]:
    """分类 → 名字元组（事实查询）。"""
    return FUNC_CATEGORIES[category]


def list_macros() -> Tuple[str, ...]:
    """全部已注册宏名（判定 = is_macro，不认第二张表）。"""
    return tuple(MACROS)


def is_cross_sectional(spec: FuncSpec) -> bool:
    """是否截面函数（分类声明 或 cs_ 前缀，与 v3 同口径）。"""
    return spec.category == 'cross_section' or spec.name.startswith('cs_')


def _add_spec(spec: FuncSpec) -> None:
    CALLABLES[spec.name] = spec


def _make_func_spec(name: str, func: Callable, category: str, *,
                    data_args: Optional[int], slots: Tuple[Slot, ...] = (),
                    data_vars=None, description: str = '',
                    out_kind: Optional[str] = None) -> FuncSpec:
    """FuncSpec 工厂（声明↔实现对账，与 v3 同；新增算子名保留闸）。

    [v4 新增] 算子名保留: **`__op_add` / `__op_ifelse` 等**（IR 归约算子的内部名，
    见 `ir.BINOP_NAMES` / `UNARY_NAMES` / `CMP_NAMES` / `BOOL_NAMES` / `IF_NAME`）是保留名，
    注册为原语会与 lowering 映射撞名（一个语义一个名字，注册期即拒）。
    注: 用户写的是 `a + b` / `x if c else y`，这些内部名不出现在 DSL 表面语法里。
    [订正 2026-10-06] 原文写 'add'/'ifelse' 裸名 —— 系算子加 `__op_` 前缀时漏改
    （与 printer 的 to_ast/算子表缺陷同源）。
    """
    if not _NAME_RE.match(name):
        raise DSLError(f"函数名 '{name}' 不合法（需 snake_case 小写开头）")
    if is_operator(name):
        raise DSLError(
            f"函数名 '{name}' 是 v4 保留算子名（+ - * / // % ** 比较 and/or/not "
            f"三元 lowering 后的内部名），请换一个原语名")
    if category not in VALID_FUNC_CATEGORIES:
        raise DSLError(
            f"分类 '{category}' 不合法（函数 '{name}'），"
            f"可选: {sorted(VALID_FUNC_CATEGORIES)}")
    dv = tuple(data_vars) if data_vars else None
    da = len(dv) if dv is not None else (data_args if data_args is not None else 1)
    sig_arity: Optional[Tuple[int, int]]
    try:
        sig = inspect.signature(func)
        plist = list(sig.parameters.values())
        if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,
                          inspect.Parameter.VAR_KEYWORD) for p in plist):
            sig_arity = None
        else:
            n_sig_required = sum(1 for p in plist
                                 if p.default is inspect.Parameter.empty)
            sig_arity = (n_sig_required, len(plist))
            # [新增] 2026-10-07 严格口径（与 v3 `check_impl_default_in_domain`
            #   同口径）：内核签名默认值必须落在该槽的**声明域**内。样本：
            #   `tsf.period` 默认 7 而声明池 (10,20,60) —— 域外值一旦被接回
            #   （可省性或直接 Python 调用内核）就会静默变成非法参数。
            for _sl, _p in zip(slots, plist[da:da + len(slots)]):
                if _p.default is inspect.Parameter.empty:
                    continue
                _v = _p.default
                if _sl.kind == 'enum':
                    if _normalize_enum(_v, _sl.choices or ()) is None:
                        raise DSLError(
                            f"注册 '{name}' 失败: 槽 '{_sl.name}' 的内核默认值 "
                            f"{_v!r} 不在 choices {list(_sl.choices or ())} 内")
                elif _sl.pool:
                    if _v not in _sl.pool:
                        raise DSLError(
                            f"注册 '{name}' 失败: 槽 '{_sl.name}' 的内核默认值 "
                            f"{_v!r} 不在声明池 {list(_sl.pool)} 内")
                elif ((_sl.min is not None and _v < _sl.min)
                      or (_sl.max is not None and _v > _sl.max)):
                    raise DSLError(
                        f"注册 '{name}' 失败: 槽 '{_sl.name}' 的内核默认值 "
                        f"{_v!r} 超出声明域 [{_sl.min}, {_sl.max}]")
    except (TypeError, ValueError):
        sig_arity = None
    # 声明↔实现对账：签名容得下声明的全部位置参数（与 v3 同，不改 core 内核）
    if sig_arity is not None and sig_arity[1] < da + len(slots):
        raise DSLError(
            f"注册 '{name}' 失败: 声明参数数 {da + len(slots)} > "
            f"实现签名位置参数数 {sig_arity[1]}（声明与实现脱节）")
    return FuncSpec(name=name, func=func, category=category, data_args=da,
                    data_vars=dv, description=description,
                    slots=tuple(slots), sig_arity=sig_arity, out_kind=out_kind)


# ============================================================
# core 装载 + 注册 API
# ============================================================

def _load_core_primitives() -> None:
    """读 core 声明数据 → FuncSpec（声明解释是引擎层职责；与 v3 同）。"""
    for name, d in DECLARATIONS.items():
        slots = slots_from_declaration(d.get('slots', ()))
        try:
            impl = resolve_primitive(d['func'])
        except KeyError as e:
            raise DSLError(
                f"原语 '{name}' 的实现不可解析: {e} —— 声明的 func='{d['func']}'"
                f"在 core 内核中不存在（声明↔实现脱节）") from e
        _add_spec(_make_func_spec(
            name, impl, d['category'],
            data_args=d.get('data_args'),
            slots=slots,
            data_vars=d.get('data_vars'),
            description=d.get('description', ''),
            out_kind=d.get('out_kind')))
    for vn, cat, is_prefix, desc in VARIABLES:
        register_variable(vn, cat, is_prefix, desc)


def _load_core_macros() -> None:
    """内置宏数据 → CALLABLES 宏形态条目（包 __init__ 在 parse 就绪后调用）。"""
    register_macro(**BETA_MACRO)
    register_macro(**TS_VAR_MACRO)


def register_function(name: str, func: Callable, category: str, *,
                      data_args: Optional[int] = None, slots=(),
                      data_vars=None, description: str = '',
                      out_kind: Optional[str] = None) -> FuncSpec:
    """注册新原语（声明即契约，注册期完成对账；与 v3 同，撞宏名即拒）。"""
    if name in MACROS:
        raise DSLError(
            f"函数名 '{name}' 已是宏（宏形态），请用 register_macro —— "
            f"一个语义一个入口，不留双路")
    spec = _make_func_spec(name, func, category, data_args=data_args,
                           slots=slots_from_declaration(slots),
                           data_vars=data_vars, description=description,
                           out_kind=out_kind)
    _add_spec(spec)
    return spec


def _macro_spec(name: str, params: Tuple[str, ...], body: str, *,
                category: str, description: str, slots) -> FuncSpec:
    """宏体 → FuncSpec（宏形态）+ 注册期四道闸（与 v3 同口径，模板为 IR）。

    闸③套宏检查保持双扫: ast 预扫（拿准确报错定位）+ IR 模板 walk（同口径）。
    """
    from .parse import parse_expression          # 延迟导入：parse → registry 正向
    if not _NAME_RE.match(name):
        raise DSLError(f"宏名 '{name}' 不合法（需 snake_case 小写开头）")
    if is_operator(name):
        raise DSLError(f"宏名 '{name}' 是 v4 保留算子名，不能注册为宏")
    if name in CALLABLES:
        raise DSLError(f"宏名 '{name}' 与原语冲突")
    if category not in VALID_FUNC_CATEGORIES:
        raise DSLError(
            f"宏 '{name}' 的分类 '{category}' 不合法，可选: "
            f"{sorted(VALID_FUNC_CATEGORIES)}")
    params = tuple(params)
    if not params or not all(isinstance(p, str) and p.isidentifier()
                             and p.islower() for p in params):
        raise DSLError(f"宏 '{name}' 形参名需为小写标识符: {params}")
    # 闸③前置：宏体语法 + 禁宏套宏（ast 预扫，报错定位准确）
    try:
        raw = ast.parse(body.strip(), mode='eval')
    except SyntaxError as e:
        raise DSLError(f"宏 '{name}' 宏体语法错误: {e.msg}") from e
    for nd in ast.walk(raw.body):
        if (isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name)
                and _is_macro_name(nd.func.id)):
            raise DSLError(
                f"宏 '{name}' 的宏体调用了其他宏 '{nd.func.id}'："
                f"不允许宏套宏（需要组合请直接写成更长的宏体）")
    # 宏体解析 → IR 模板（不展开宏；形参视为占位符变量）
    template = parse_expression(body, _macro_params=params)
    for nd in _ir_walk(template):
        if isinstance(nd, Call) and _is_macro_name(nd.name):
            raise DSLError(f"宏 '{name}' 的宏体调用了其他宏 '{nd.name}'："
                           f"不允许宏套宏（需要组合请直接写成更长的宏体）")
    # 闸④：形参必须全部被引用（死参数 = 搜索空间的静默浪费）
    used = {nd.name for nd in _ir_walk(template) if isinstance(nd, Var)}
    dead = [p for p in params if p not in used]
    if dead:
        raise DSLError(
            f"宏 '{name}' 存在**未被宏体引用**的形参: {dead} —— "
            f"死参数：搜索时会被采出而输出逐位不变，请删除形参或补上引用")
    # 宏标量槽显式声明（与原语同一套 Slot）；形参 = 数据位在前 + 槽位在后
    slot_objs = slots_from_declaration(slots)
    n_slots = len(slot_objs)
    n_data = len(params) - n_slots
    if n_data < 0:
        raise DSLError(
            f"宏 '{name}' 声明的标量槽数 {n_slots} 超过形参数 {len(params)}")
    tail = params[n_data:]
    if tuple(s.name for s in slot_objs) != tail:
        raise DSLError(
            f"宏 '{name}' 的槽名 {tuple(s.name for s in slot_objs)} 与尾部形参 "
            f"{tail} 不一致（口径：宏形参 = 数据位在前 + 标量槽在后）")
    return FuncSpec(
        name=name, func=None, category=category,
        data_args=n_data, data_vars=None, description=description,
        slots=slot_objs,
        sig_arity=(len(params), len(params)),
        template=template, params=params)


def _ir_walk(node: Node):
    from .ir import walk
    return walk(node)


def register_macro(name: str, params, body: str, category: str = 'math',
                   description: str = '', slots=()) -> FuncSpec:
    """注册宏（展开期种子，模板为 IR）→ 返回 FuncSpec（宏形态）。"""
    spec = _macro_spec(name, tuple(params), body, category=category,
                       description=description, slots=slots)
    _add_spec(spec)
    return spec


def _is_macro_name(name: str) -> bool:
    spec = CALLABLES.get(name)
    return spec is not None and spec.is_macro


def unregister_macro(name: str) -> bool:
    """注销宏（只删 CALLABLES 一处；非宏不动，一个语义一个入口）。"""
    spec = CALLABLES.get(name)
    if spec is None or not spec.is_macro:
        return False
    del CALLABLES[name]
    return True


def _remove_spec(name: str) -> bool:
    return CALLABLES.pop(name, None) is not None


def unregister_function(name: str) -> bool:
    """注销原语（宏形态拒绝 —— 请用 unregister_macro，不留双路）。"""
    spec = CALLABLES.get(name)
    if spec is not None and spec.is_macro:
        raise DSLError(
            f"'{name}' 是宏（宏形态），请用 unregister_macro —— "
            f"一个语义一个入口，不留双路")
    return _remove_spec(name)


def register_variable(name: str, category: str = '自定义',
                      is_prefix: bool = False, description: str = '') -> VarSpec:
    spec = VarSpec(name.upper(), category, is_prefix, description)
    _VAR_REGISTRY[spec.name] = spec
    return spec


def unregister_variable(name: str) -> bool:
    return _VAR_REGISTRY.pop(name.upper(), None) is not None


def is_valid_variable(name: str) -> bool:
    """与 v2/v3 同语义：精确名或 is_prefix 前缀（前缀后需 [A-Za-z0-9_]+）。"""
    upper = name.upper()
    if upper in _VAR_REGISTRY:
        return True
    for spec in _VAR_REGISTRY.values():
        if spec.is_prefix and upper.startswith(spec.name + '_'):
            rest = upper[len(spec.name) + 1:]
            if rest and all(c.isascii() and (c.isalnum() or c == '_')
                            for c in rest):
                return True
    return False


def get_var_category(name: str) -> str:
    upper = name.upper()
    spec = _VAR_REGISTRY.get(upper)
    if spec is not None:
        return spec.category
    for spec in _VAR_REGISTRY.values():
        if spec.is_prefix and upper.startswith(spec.name + '_'):
            return spec.category
    return '自定义'


def valid_var_prefixes() -> List[str]:
    """实时变量前缀快照（数量随注册变化，不写死）。"""
    return list(_VAR_REGISTRY.keys())


# ============================================================
# 造树原语（GP 直造 IR —— 放声明层，消费端不必经门面）
# ============================================================

def make_var(name: str) -> Var:
    """变量节点（统一大写，与注册表口径一致）。"""
    return Var(name=name.upper())


def make_const(value, kind: Optional[str] = None) -> Const:
    """数值常量节点（按目标槽类型产出：kind='int' → int，否则 float）。

    与 v3 同设计（S1-1）：int 槽只收 int 字面量，否则自家 parse 闸拒。
    """
    if kind == 'int':
        return Const(value=int(value))
    return Const(value=float(value))


def make_call(name: str, args: list, keywords: dict = None) -> Call:
    """造 Call 节点并过 arity 闸（关键字按声明归位为位置实参，IR 无关键字形态）。

    与 parse._normalize_call_args 同口径（双填/缺位干净报错），但直接
    操作 IR 节点（造树侧不经过 ast）。
    """
    if name not in CALLABLES:
        raise DSLError(f'未注册的函数: {name}')
    spec = CALLABLES[name]
    pos: List[Node] = list(args)
    if keywords:
        if any(k not in spec.slot_names for k in keywords):
            bad = [k for k in keywords if k not in spec.slot_names]
            raise DSLError(
                f"'{name}' 不接受关键字实参 {bad}（可用: {list(spec.slot_names)}）")
        out: List[Any] = list(pos) + [None] * (spec.n_args - len(pos))
        for k, v in keywords.items():
            p = spec.data_args + spec.slot_names.index(k)
            if p < len(pos):
                raise DSLError(
                    f"'{name}' 的位置 {p} 已由位置实参填充，关键字 '{k}' 重复")
            if out[p] is not None:
                raise DSLError(f"'{name}' 关键字 '{k}' 重复填充位置 {p}")
            out[p] = v
        if any(v is None for v in out):
            raise DSLError(f"'{name}' 实参缺位（位置实参 + 关键字未覆盖全部槽）")
        pos = out
    ScopeFacts(functions={name}).check_call(name, len(pos))
    return Call(name=name, args=tuple(pos))


# ============================================================
# ScopeFacts —— 范围事实对象（D7=①：v3 SearchSpace 的事实半边）
# ============================================================

class ScopeFacts:
    """由声明编译的范围事实（函数白名单 + 变量闭集 + arity/槽/校验）。

    [设计] v4 把 v3 SearchSpace 拆成事实（本类）与策略（采样，迁
    `utils/search` 直读 core 声明，阶段 3）。本类**无采样、无 rng**；
    引擎承诺事实可查，不承诺采样分布（C3 策略不内置）。

    Args:
        functions: 允许的原语/宏名集合；None = 全部（默认排除 diagnostic）
        variables: 变量闭集（前缀或精确名）；None = 全部已注册变量
        allow_diagnostics: True 时 diagnostic 类进入函数集（显式聚焦才用）
    """

    def __init__(self, functions: Optional[set] = None,
                 variables: Optional[set] = None,
                 allow_diagnostics: bool = False):
        if functions is None:
            functions = {n for n, s in CALLABLES.items()
                         if allow_diagnostics or s.category != 'diagnostic'}
        else:
            unknown = set(functions) - set(CALLABLES)
            if unknown:
                raise ScopeError(f"范围含未注册函数: {sorted(unknown)}")
        self.functions: Dict[str, FuncSpec] = {n: CALLABLES[n]
                                               for n in functions}
        self.variables: Optional[frozenset] = (
            frozenset(v.upper() for v in variables) if variables is not None
            else None)

    # ── arity / 槽事实 ──
    def arity(self, name: str) -> Tuple[int, int]:
        spec = self._spec(name)
        return spec.n_min, spec.n_max

    def _spec(self, name: str) -> FuncSpec:
        spec = self.functions.get(name)
        if spec is None:
            raise ScopeError(f"函数 '{name}' 不在范围内")
        return spec

    def slots(self, name: str) -> Tuple[Slot, ...]:
        """标量槽声明序列（事实查询；采样侧按它决定常量类型）。"""
        return self._spec(name).slots

    def data_args(self, name: str) -> int:
        """数据实参数（声明一手事实；与 `slots()` 合起来完整划分 args）。

        [新增] 2026-10-10：此前契约面不直出，消费端（如 mcts/v3 的
        change_function / wrap / unwrap，原 `ops.data_args_of`）靠
        `n_max − len(slots)` 反推——恒等式依赖严格元数假设，反推把
        注册表结构不变量复制进消费端（声明层一旦引入可选槽/可变数据位
        即静默算错）。直出后消费端零假设依赖。
        """
        return self._spec(name).data_args

    def siblings(self, name: str, *, exclude_self: bool = True) -> tuple:
        """同元数函数（换函数用）：范围内 arity 相同者，按名排序。"""
        n_min, n_max = self.arity(name)
        return tuple(sorted(
            f for f, s in self.functions.items()
            if s.n_min == n_min and s.n_max == n_max
            and (f != name or not exclude_self)))

    # ── 校验闸 ──
    def check_call(self, name: str, n_args: int) -> None:
        n_min, n_max = self.arity(name)
        if n_args < n_min:
            raise ScopeError(f"'{name}' 实参不足: {n_args} < {n_min}")
        if n_args > n_max:
            raise ScopeError(f"'{name}' 实参过多: {n_args} > {n_max}")

    def violations(self, tree: Node) -> List[str]:
        """静态扫树：返回全部范围违约（函数白名单/变量闭集/arity）。"""
        from .ir import walk
        out: List[str] = []
        for node in walk(tree):
            if isinstance(node, Call):
                fn = node.name
                # [修复] 2026-10-08 gpv53 波一（首个消费端暴露）：IR 把算术/比较/
                #   逻辑/三元**算子 lowering 成 Call**（`__op_add` / `__op_and` /
                #   `__op_ifelse` …），它们**不是注册原语**。原实现不区分算子与
                #   原语 ⇒ 任何含运算符的表达式都会被误报 `函数 '__op_add' 越界`
                #   （实测 `violations(parse_expression('CLOSE + 1'))` 非空），
                #   使本闸对 GP v53 的验证侧**全量误报**（闸不可用 = 回归到
                #   "静默算错"的同一后果）。算子自带 arity（二/一元/三元）且不在
                #   函数白名单内，故此处直接跳过，只校验注册原语/宏。
                if is_operator(fn):
                    continue
                if fn not in self.functions:
                    out.append(f"函数 '{fn}' 越界")
                else:
                    n = len(node.args)
                    n_min, n_max = (self.functions[fn].n_min,
                                    self.functions[fn].n_max)
                    if n < n_min or n > n_max:
                        out.append(f"'{fn}' 实参数 {n} 越界 [{n_min},{n_max}]")
            elif isinstance(node, Var):
                if node.name in SAFE_CONSTANTS:
                    continue
                if not is_valid_variable(node.name):
                    out.append(f"变量 '{node.name}' 未注册")
                elif self.variables is not None:
                    up = node.name.upper()
                    if not any(up == v or up.startswith(v + '_')
                               for v in self.variables):
                        out.append(f"变量 '{node.name}' 越出变量闭集")
        return out

    def check(self, tree: Node) -> None:
        """有违约即抛 ScopeError（首条），无违约静默返回。"""
        bad = self.violations(tree)
        if bad:
            raise ScopeError('范围违约: ' + '; '.join(bad[:5]))


# ── 模块加载：装载 core 原语/变量（宏模板延后到 __init__，待 parse 就绪）──
_load_core_primitives()
