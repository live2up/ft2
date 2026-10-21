# -*- coding: utf-8 -*-
"""
utils/ast/v4/declarations.py — 声明类型与槽校验（registry 拆分 ①/③）
=============================================================================
[拆分] 2026-10-21：原 `registry.py` 831 行混了五种职责，按依赖方向拆三件：
  · 本文件   —— **冻结声明类型 + 槽校验**（无注册表状态、无副作用）
  · registry —— 注册表状态 + 装载 + 注册 API + 造树原语（依赖本文件）
  · facts    —— ScopeFacts 范围事实（依赖 registry）

为什么 FuncSpec 留在 registry：它的 `__setstate__` 需要按名回查 `CALLABLES`
（pickle 恢复），放本文件会形成 declarations → registry 的反向边。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

import numpy as np

from .errors import DSLError, DSLParamError

__all__ = [
    'Slot', 'VarSpec', 'slots_from_declaration', 'validate_slot',
    'normalize_enum',
]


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


def normalize_enum(value, choices) -> Any:
    """枚举成员归一化 → canonical 值；不合法返回 None（与 v3 逐行同）。

    [公开] 2026-10-21：registry 的 `_make_func_spec`（内核默认值对账）也要用，
    从 `_normalize_enum` 提升为公开内部契约，避免新的私有名跨模块引用。
    """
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
        norm = normalize_enum(value, slot.choices or ())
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
