# -*- coding: utf-8 -*-
"""
utils/ast/v3/registry.py — 声明层（冻结 dataclass + v2 投影 + 宏模板 + SearchSpace）
=============================================================================
架构位置:
  v3 声明层（管线中游）。上游: errors（异常族）+ utils/ast/core（版本中立
  声明数据 DECLARATIONS/VARIABLES/BETA_MACRO 与 numba 内核）；下游:
  parse（读 FUNC_REGISTRY/MACROS 做安全与契约闸）、compiler（读
  FUNC_REGISTRY 取原语实现 + validate_scalar）、spec（造树闸与语法出口）。
  v3↔core 关系 = 「消费引擎 ↔ 声明资产」: core 出数据，v3 出引擎对象。

内部函数关系:
  模块加载期: _load_core_primitives() 逐条声明走
    _make_func_spec()（推 domain/标量槽/签名 arity + 声明↔签名对账）
      ├─ scalar_slots_of()  声明参数 → 标量槽规则元组
      ├─ _slot_names()      函数签名 → 槽名（仅报错文案）
      └─ _add_spec()        写 FUNC_REGISTRY + FUNC_CATEGORIES（覆盖注册先清旧分类）
    变量走 register_variable() → _VAR_REGISTRY；
    宏装载延后到包 __init__（parse 就绪后 _load_core_macros() →
    register_macro() → MACROS）。
  注册 API: register_function → _make_func_spec → _add_spec；
    register_macro 延迟 import parse.parse_expression 校验宏体（禁宏套宏）；
    unregister_function / unregister_variable / unregister_macro 反向清理。
  校验件（解析/运行两侧共用）: validate_scalar 被 parse._check_call_contract
    （解析期字面量）与 compiler._build_call（运行期动态实参）调用；
    is_valid_variable / get_var_category / valid_var_prefixes 被
    parse._check_safety 与 SearchSpace.violations 消费。
  SearchSpace: 构造读 FUNC_REGISTRY 过滤（默认隔离 diagnostic 类）；
    arity / check_call / sample_params / violations / check 是 GP 采样、
    MCTS 动作表、验证闸的单一出口。

[新增] 2026-10-04 ast v3（架构提案三转变之一③）。

设计要点:
  1. **独立于 v2**：内核 functions.py 逐字节复制自冻结 v2（v2 冻结 ⇒ 复制即
     零漂移）；90 条声明 + 63 变量前缀 + beta 宏经 tmp/codegen_v3_builtins.py
     一次性物化为字面代码（_builtins.py），此后随 v3 演进手工维护。
     v2↔v3 求值逐位一致由 regression_test parity 红线锁定。
  2. **纯 frozen dataclass**：FuncSpec/ParamRule/VarSpec/MacroTemplate 全部
     不可变、可 pickle/跨进程（v2 FunctionSpec 背 __getattr__ 透传导致
     序列化 RecursionError 的 P2-3 在 v3 结构性消失）。
  3. **宏 = 展开期种子模板**（转变①）：MacroTemplate 持参数化 AST 模板，
     parse 期一次性展开为普通子树 —— v3 求值链上只有原语调用，宏没有
     运行期路径（v2 的 body 编译/_mp_ 改名/Signature 装配整类消失）。
  4. **SearchSpace 出口**：搜索引擎不再自行解读声明 —— 采样/arity/语法闸
     由声明直接编译成一个对象（v2「9 个解读点」收敛的终点形态）。

依赖方向: errors ← registry ← parse ← compiler ← (门面 eval_panel)
          registry ──▶ .functions（numba 内核，仅第三方依赖）+ ._builtins（声明快照）
"""
from __future__ import annotations

import ast
import inspect
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .errors import DSLParamError, ScopeError

# ── 版本中立原语层（内核 + 声明数据；v3 是它的消费引擎之一）──
from utils.ast.core import (
    DECLARATIONS, VARIABLES, BETA_MACRO, TS_VAR_MACRO,
    VALID_FUNC_CATEGORIES, resolve_primitive,
)

__all__ = [
    'ParamRule', 'FuncSpec', 'VarSpec', 'MacroTemplate',
    'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'MACROS',
    'VALID_FUNC_CATEGORIES', 'SAFE_CONSTANTS', 'valid_var_prefixes',
    'is_valid_variable', 'get_var_category',
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_variable', 'unregister_macro',
    'scalar_slots_of', 'validate_scalar', 'SearchSpace',
    # [新增] 2026-10-04 造树原语（消费端不再自行拼 ast.Name/Constant）
    'make_var', 'make_const', 'make_call',
]

# ============================================================
# 基础常量（与 v2 同值）
# ============================================================

SAFE_CONSTANTS = {'True': 1.0, 'False': 0.0, 'None': 0.0,
                  'pi': float(np.pi), 'e': float(np.e)}

_NAME_RE = re.compile(r'^[a-z][a-z0-9_]*$')


# ============================================================
# 冻结声明类型
# ============================================================

@dataclass(frozen=True)
class ParamRule:
    """连续参数声明（投影自 v2 ParamRange，语义一致）。"""
    name: str
    dtype: str = 'float'
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    pool: Optional[Tuple[Any, ...]] = None
    hard: bool = False


@dataclass(frozen=True)
class FuncSpec:
    """原语声明 + 实现（纯数据，可 pickle）。

    scalar_slots: 标量槽规则元组，与数据实参之后的位置一一对应：
        ('window',)                    窗口/周期：有限 + 整数值 + ≥1
        ('finite',)                    仅有限实数
        ('range', lo, hi, pool, hard)  声明域；hard 时边界/枚举强制
    slot_names:   标量槽形参名（仅用于报错文案）。

    [新增] 2026-10-05 元数据融合：宏不再是平行的 `MacroTemplate`，而是**同一种
      FuncSpec 的第二种实现形态**。
        · 原语形态：`func` = Python 可调用（core/functions.py 的 numba 内核）
        · 宏形态  ：`func` = None，`template` = 参数化 AST，`params` = 形参名
      「**元数据融合、实现分流**」——arity / scalar_slots / param_pool / 搜索空间
      等声明类信息**只有一份**，SearchSpace 等工具不再需要认识「宏」这个类别；
      而**实现**仍分两路：原语运行期直接调用，宏在 parse 期展开（不 exec、
      无假签名，见 `parse._MacroExpander`）。
      动机：融合前宏在 `FUNC_REGISTRY` 之外 ⇒ `SearchSpace.sample_function` /
      `arity` / `siblings` / `build_call` 全部对它不可见（实测 400 次采样零命中、
      `build_call('beta')` 抛 ScopeError）—— 声明有了却没出口，与 astv2 §0.5
      「同一份声明被 9 个解读点各自翻译」是同一类病。
      ⚠️ **实现分流不受本改动影响**：宏仍只在 parse 期展开，运行期无宏路径，
      结构签名仍等于其手写展开式（parity 由 `_MACRO_EXPRS` 锁定）。
    """
    name: str
    func: Optional[Callable]
    category: str
    data_args: int
    param_pool: Optional[Tuple[Any, ...]]
    param_rules: Tuple[ParamRule, ...]
    data_vars: Optional[Tuple[str, ...]]
    description: str
    domain: str                      # 'col'（1D 逐列）| 'panel'（cs_* 2D 面板）
    scalar_slots: Tuple[tuple, ...]
    slot_names: Tuple[str, ...]
    sig_arity: Optional[Tuple[int, int]]   # 签名口径 (n_required, n_total)；None=变参不校验
    # ── 宏形态专用（元数据融合新增；原语恒为 None / ()）──
    template: Optional[ast.Expression] = None   # 参数化 AST（形参名为 Name 占位符）
    params: Tuple[str, ...] = ()                # 宏形参名（数据位在前的顺序）

    @property
    def is_macro(self) -> bool:
        """是否宏形态（元数据融合新增：两种实现形态的统一判定）。"""
        return self.template is not None

    @property
    def n_min(self) -> int:
        return self.sig_arity[0] if self.sig_arity else self.data_args

    @property
    def n_max(self) -> int:
        return self.sig_arity[1] if self.sig_arity else self.n_min

    # ── pickle: func 按名引用（跨进程恢复时经注册表取回）──
    # v2 包装函数按 qualname 反序列化会身份失配（P2-3 同族）；
    # v3 序列化声明数据 + 函数名，加载端从（同一真相的）注册表取实现。
    # [新增 2026-10-05] 宏形态无 func，template 随声明一起 pickle（AST 可 pickle）。
    def __getstate__(self):
        state = dict(self.__dict__)
        if self.func is not None:
            state['func'] = ('by-name', self.name)
        return state

    def __setstate__(self, state):
        ref = state.pop('func', None)
        if isinstance(ref, tuple) and ref[0] == 'by-name':
            state['func'] = FUNC_REGISTRY[ref[1]].func
        for k, v in state.items():
            object.__setattr__(self, k, v)


@dataclass(frozen=True)
class VarSpec:
    name: str
    category: str = '自定义'
    is_prefix: bool = False
    description: str = ''


@dataclass(frozen=True)
class MacroTemplate:
    """宏 = 参数化 AST 模板（展开期种子，无运行期路径）。

    template: 以形参名为 Name 占位符的已验证 AST（只含原语调用）。
    param_pool: 搜索侧候选窗口（如 beta 的 (20, 60)），供 SearchSpace 采样；
                仅是采样偏好，不影响展开语义。
    """
    name: str
    params: Tuple[str, ...]
    template: ast.Expression
    category: str = 'macro'
    description: str = ''
    param_pool: Optional[Tuple[Any, ...]] = None


# ============================================================
# 标量槽规则（镜像 v2 _build_call_rules / _validate_scalar_param 语义）
# ============================================================

def scalar_slots_of(*, data_args: int, param_pool, param_ranges) -> Tuple[tuple, ...]:
    """从声明生成标量槽规则（与 v2 逐槽语义一致）。

    标量 pool → 1 个 ('window',) 槽；tuple pool 按槽位判「跨池成员全 int」
    （非 int 槽 → ('finite',)）；ParamRule → ('range', lo, hi, pool, hard)。
    """
    slots: List[tuple] = []
    if param_pool:
        first = param_pool[0]
        if isinstance(first, tuple):
            for i in range(len(first)):
                members = [t[i] for t in param_pool]
                all_int = all(isinstance(m, int) and not isinstance(m, bool)
                              for m in members)
                slots.append(('window',) if all_int else ('finite',))
        else:
            slots.append(('window',))
    for r in (param_ranges or ()):
        pool_t = tuple(r.pool) if getattr(r, 'pool', None) else None
        slots.append(('range', r.min_val, r.max_val, pool_t, bool(r.hard)))
    return tuple(slots)


def _slot_names(func: Callable, data_args: int, n_slots: int) -> Tuple[str, ...]:
    """按签名位置取标量槽形参名（仅用于报错文案；不足补 arg{i}）。"""
    try:
        params = [p.name for p in inspect.signature(func).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    except (TypeError, ValueError):
        params = []
    names = params[data_args:data_args + n_slots]
    while len(names) < n_slots:
        names.append(f'arg{len(names)}')
    return tuple(names)


def validate_scalar(rule: tuple, func_name: str, pname: str, value) -> float:
    """单标量校验（与 v2 _validate_scalar_param 同语义）→ 返回 float 值。"""
    if isinstance(value, bool) or not isinstance(
            value, (int, float, np.integer, np.floating)):
        raise DSLParamError(
            f"参数 '{pname}'={value!r} 必须是数值标量（函数: '{func_name}'）")
    fv = float(value)
    if not np.isfinite(fv):
        raise DSLParamError(
            f"参数 '{pname}'={fv} 非有限实数（NaN/±inf 不允许；函数: '{func_name}'）")
    kind = rule[0]
    if kind == 'window':
        if not (fv == int(fv)) or fv < 1:
            raise DSLParamError(
                f"窗口/周期参数 '{pname}'={fv} 无效（函数: '{func_name}'）："
                f"必须是 ≥1 的整数")
    elif kind == 'range':
        _, lo, hi, pool_t, hard = rule
        if hard:
            if pool_t is not None:
                if not any(fv == float(m) for m in pool_t):
                    raise DSLParamError(
                        f"参数 '{pname}'={fv} 不在硬域枚举 {list(pool_t)} 内"
                        f"（函数: '{func_name}'）")
            else:
                if (lo is not None and fv < lo) or (hi is not None and fv > hi):
                    raise DSLParamError(
                        f"参数 '{pname}'={fv} 超出硬域 [{lo}, {hi}]"
                        f"（函数: '{func_name}'）")
    return fv


# ============================================================
# 注册表（v3 自有可变状态；内置内容 = v2 投影）
# ============================================================

FUNC_REGISTRY: Dict[str, FuncSpec] = {}
FUNC_CATEGORIES: Dict[str, List[str]] = {}
MACROS: Dict[str, MacroTemplate] = {}
_VAR_REGISTRY: Dict[str, VarSpec] = {}


def _reindex_category(name: str, category: str) -> None:
    FUNC_CATEGORIES.setdefault(category, []).append(name)


def _add_spec(spec: FuncSpec) -> None:
    old = FUNC_REGISTRY.get(spec.name)
    if old is not None:  # 覆盖注册：先清旧分类（对齐 v2 纪律）
        for cat, names in FUNC_CATEGORIES.items():
            if spec.name in names:
                names.remove(spec.name)
    FUNC_REGISTRY[spec.name] = spec
    _reindex_category(spec.name, spec.category)


def _make_func_spec(name: str, func: Callable, category: str, *,
                    data_args: Optional[int], param_pool=None,
                    param_rules: Tuple[ParamRule, ...] = (),
                    data_vars=None, description: str = '') -> FuncSpec:
    """FuncSpec 工厂：推导 domain/标量槽/arity，做声明↔签名对账。"""
    if not _NAME_RE.match(name):
        raise ValueError(f"函数名 '{name}' 不合法（需 snake_case 小写开头）")
    dv = tuple(data_vars) if data_vars else None
    da = len(dv) if dv is not None else (data_args if data_args is not None else 1)
    pool_t = tuple(param_pool) if param_pool else None
    slots = scalar_slots_of(data_args=da, param_pool=pool_t, param_ranges=param_rules)
    # 签名口径 arity（镜像 v2 _callee_arity：arity 读签名，声明管值域）
    sig_arity: Optional[Tuple[int, int]]
    try:
        sig = inspect.signature(func)
        plist = list(sig.parameters.values())
        if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,
                          inspect.Parameter.VAR_KEYWORD) for p in plist):
            sig_arity = None
        else:
            n_required = sum(1 for p in plist
                             if p.default is inspect.Parameter.empty)
            sig_arity = (n_required, len(plist))
    except (TypeError, ValueError):
        sig_arity = None
    # 声明↔签名对账（镜像 v2 _check_param_arity：少声明在注册期报错）
    if sig_arity is not None and sig_arity[1] < da + len(slots):
        raise ValueError(
            f"注册 '{name}' 失败: 声明参数数 {da + len(slots)} > "
            f"签名位置参数数 {sig_arity[1]}")
    domain = 'panel' if name.startswith('cs_') else 'col'
    return FuncSpec(name=name, func=func, category=category, data_args=da,
                    param_pool=pool_t, param_rules=tuple(param_rules),
                    data_vars=dv, description=description, domain=domain,
                    scalar_slots=slots,
                    slot_names=_slot_names(func, da, len(slots)),
                    sig_arity=sig_arity)


# ============================================================
# core 原语层装载（89 原语声明 + 63 变量前缀 + 内置宏 → 引擎对象）
# ============================================================

def _load_core_primitives() -> None:
    """读 core 声明数据 → v3 FuncSpec（声明解释是引擎层职责）。"""
    for name, d in DECLARATIONS.items():
        rules = tuple(
            ParamRule(name=r['name'], dtype=r['dtype'], min_val=r['min_val'],
                      max_val=r['max_val'],
                      pool=tuple(r['pool']) if r['pool'] else None,
                      hard=bool(r['hard']))
            for r in d.get('param_ranges', ()))
        _add_spec(_make_func_spec(
            name, resolve_primitive(d['func']), d['category'],
            data_args=d.get('data_args'),
            param_pool=d.get('param_pool'),
            param_rules=rules,
            data_vars=d.get('data_vars'),
            description=d.get('description', '')))
    for vn, cat, is_prefix, desc in VARIABLES:
        register_variable(vn, cat, is_prefix, desc)


def _load_core_macros() -> None:
    """内置宏数据 → 展开期模板。

    调用时机: 包 __init__ 在导入 parse 之后（register_macro 需要解析宏体）。
    """
    register_macro(**BETA_MACRO)
    # [实验] 2026-10-04: ts_var 原语→宏（body 纯组合, 与 beta 同构;
    # v2 侧暂保留 lambda 原语形态, parity 由 regression _MACRO_EXPRS 锁定）
    register_macro(**TS_VAR_MACRO)


def register_function(name: str, func: Callable, category: str, *,
                      data_args: Optional[int] = None, param_pool=None,
                      param_ranges=None, data_vars=None,
                      description: str = '') -> FuncSpec:
    """注册新原语（v3 原生入口；声明即契约，注册期完成对账）。"""
    if category not in VALID_FUNC_CATEGORIES:
        raise ValueError(
            f"分类 '{category}' 不合法，可选: {sorted(VALID_FUNC_CATEGORIES)}")
    rules = tuple(
        r if isinstance(r, ParamRule) else
        ParamRule(name=r.name, dtype=r.dtype, min_val=r.min_val,
                  max_val=r.max_val,
                  pool=tuple(r.pool) if r.pool else None, hard=bool(r.hard))
        for r in (param_ranges or ()))
    spec = _make_func_spec(name, func, category, data_args=data_args,
                           param_pool=param_pool, param_rules=rules,
                           data_vars=data_vars, description=description)
    _add_spec(spec)
    return spec


def register_macro(name: str, params, body: str, category: str = 'macro',
                   description: str = '', param_pool=None) -> MacroTemplate:
    """注册宏模板（展开期种子；宏体只允许原语，禁止宏套宏）。

    延迟导入 parse：parse → registry 是正向依赖，registry 的宏体解析
    在函数体内 import，避免循环（与 v2 同一手法）。
    """
    from .parse import parse_expression
    if not _NAME_RE.match(name):
        raise ValueError(f"宏名 '{name}' 不合法（需 snake_case 小写开头）")
    if name in FUNC_REGISTRY:
        raise ValueError(f"宏名 '{name}' 与原语冲突")
    params = tuple(params)
    if not params or not all(isinstance(p, str) and p.isidentifier()
                             and p.islower() for p in params):
        raise ValueError(f"宏 '{name}' 形参名需为小写标识符: {params}")
    # 宏套宏前置检测（宏名不在 FUNC_REGISTRY，正式 parse 会报"未注册函数"，
    # 这里提前给出准确语义）
    try:
        raw = ast.parse(body.strip(), mode='eval')
    except SyntaxError as e:
        raise ValueError(f"宏 '{name}' 宏体语法错误: {e.msg}") from e
    for nd in ast.walk(raw.body):
        if (isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name)
                and nd.func.id in MACROS):
            raise ValueError(
                f"宏 '{name}' 的宏体调用了其他宏 '{nd.func.id}'："
                f"v3 不允许宏套宏（需要组合请直接写成更长的宏体）")
    # 宏体解析：不展开宏（_expand_macros=False）+ 形参视为占位符变量
    template = parse_expression(body, _expand_macros=False,
                                _macro_params=params)
    for node in ast.walk(template.body):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in MACROS):
            raise ValueError(f"宏 '{name}' 的宏体调用了其他宏 '{node.func.id}'："
                             f"v3 不允许宏套宏（需要组合请直接写成更长的宏体）")
    tpl = MacroTemplate(name=name, params=params, template=template,
                        category=category, description=description,
                        param_pool=tuple(param_pool) if param_pool else None)
    MACROS[name] = tpl
    # ── [新增] 2026-10-05 元数据融合：宏同时进 FUNC_REGISTRY（同一份元数据）──
    # 声明侧字段（data_args / scalar_slots / slot_names / param_pool / sig_arity）
    # 由**与原语同一套推导**产生，故 SearchSpace 等工具无须认识「宏」这一类别。
    # 口径：宏形参 = 数据位（在前）+ 标量槽（在后）；标量槽规则仍走
    # `scalar_slots_of`（与原语同源），故 beta(20,60) 的 d 槽同样是 ('window',)。
    n_slots = len(scalar_slots_of(data_args=len(params),
                                  param_pool=tpl.param_pool, param_ranges=()))
    n_data = len(params) - n_slots
    _add_spec(FuncSpec(
        name=name, func=None, category=category,
        data_args=n_data, param_pool=tpl.param_pool, param_rules=(),
        data_vars=None, description=description, domain='panel',
        scalar_slots=scalar_slots_of(data_args=n_data,
                                     param_pool=tpl.param_pool,
                                     param_ranges=()),
        slot_names=params[n_data:],          # 标量槽形参名（如 beta 的 d）
        sig_arity=(len(params), len(params)),  # 宏形参全必选（对齐 v3 宏契约）
        template=template, params=params))
    return tpl


def unregister_macro(name: str) -> bool:
    """注销宏。

    [修复] 2026-10-05 元数据融合后**必须同时清两张表**：宏现在也进
    FUNC_REGISTRY，只清 MACROS 会留下**幽灵条目**——它仍会被
    `SearchSpace.functions` / `sample_function` / 语法出口看到，而 parse 期
    展开却已经查不到模板 ⇒「看起来可用、实际报错」。与 astv2 P2-N4
    「索引与注册表脱节」同源，本条即该缺陷在融合后的复现。
    """
    gone = MACROS.pop(name, None) is not None
    # 清统一注册表（宏形态才清，避免误删同名原语）
    spec = FUNC_REGISTRY.get(name)
    if spec is not None and spec.is_macro:
        _remove_spec(name)
        gone = True
    return gone


def _remove_spec(name: str) -> bool:
    """从 FUNC_REGISTRY + FUNC_CATEGORIES 移除一个条目（unregister 共用）。"""
    spec = FUNC_REGISTRY.pop(name, None)
    if spec is None:
        return False
    for cat, names in FUNC_CATEGORIES.items():
        if name in names:
            names.remove(name)
    return True


def unregister_function(name: str) -> bool:
    spec = FUNC_REGISTRY.get(name)
    if spec is not None and spec.is_macro:
        raise ValueError(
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
    """与 v2 同语义：精确名或 is_prefix 前缀（前缀后需为 [A-Za-z0-9_]+）。"""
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
    """实时变量前缀快照（数量随 register_variable 变化，不写死）。"""
    return list(_VAR_REGISTRY.keys())


# ============================================================
# 造树原语（GP 直造 AST —— 放声明层，消费端不必经门面）
# ============================================================

def make_var(name: str) -> ast.Name:
    """变量节点（统一大写，与注册表口径一致）。"""
    return ast.Name(id=name.upper(), ctx=ast.Load())


def make_const(value: float) -> ast.Constant:
    """数值常量节点（统一 float —— 与 parse 闸的数值字面量口径一致）。"""
    return ast.Constant(value=float(value))


def make_call(name: str, args: list, keywords: dict = None) -> ast.Call:
    """造 Call 节点并过 arity 闸（声明即契约：造树期即拦截，不留到求值期）。"""
    from .errors import DSLError
    if name not in FUNC_REGISTRY:
        raise DSLError(f'未注册的函数: {name}')
    node = ast.Call(func=ast.Name(id=name, ctx=ast.Load()),
                    args=list(args),
                    keywords=[ast.keyword(arg=k, value=v)
                              for k, v in (keywords or {}).items()])
    SearchSpace(functions={name}).check_call(
        name, len(node.args) + len(node.keywords))
    return node


# ============================================================
# SearchSpace — 搜索空间的单一出口（声明 → 采样/arity/语法闸）
# ============================================================

class SearchSpace:
    """由声明直接编译的搜索空间对象（GP 采样器 / MCTS 动作表 / 验证闸）。

    [设计] v2 的「9 个解读点」在 v3 收敛为这一个出口：引擎不再读
    FuncSpec 字段自行解释 param_pool/param_ranges，一律经本对象。

    Args:
        functions:          允许的原语名集合；None = 全部原语
                            （默认排除 diagnostic 类——诊断隔离的声明式封死）
        variables:          变量闭集（前缀或精确名）；None = 全部已注册变量
        allow_diagnostics:  True 时 diagnostic 类进入函数集（显式聚焦才用）
    """

    def __init__(self, functions: Optional[set] = None,
                 variables: Optional[set] = None,
                 allow_diagnostics: bool = False):
        if functions is None:
            functions = {n for n, s in FUNC_REGISTRY.items()
                         if allow_diagnostics or s.category != 'diagnostic'}
        else:
            unknown = set(functions) - set(FUNC_REGISTRY)
            if unknown:
                raise ScopeError(f"SearchSpace 含未注册函数: {sorted(unknown)}")
        self.functions: Dict[str, FuncSpec] = {n: FUNC_REGISTRY[n]
                                               for n in functions}
        self.variables: Optional[frozenset] = (
            frozenset(v.upper() for v in variables) if variables is not None
            else None)

    # ── arity ──
    def arity(self, name: str) -> Tuple[int, int]:
        spec = self.functions.get(name)
        if spec is None:
            raise ScopeError(f"函数 '{name}' 不在搜索空间内")
        return spec.n_min, spec.n_max

    # ── 内部：空间内取 spec（越界即 ScopeError，统一出口） ──
    def _spec(self, name: str) -> FuncSpec:
        spec = self.functions.get(name)
        if spec is None:
            raise ScopeError(f"函数 '{name}' 不在搜索空间内")
        return spec

    # ── 采样：单槽（slot_idx 显式传入 —— tuple 池需按槽位取同位置成员） ──
    @staticmethod
    def _sample_slot(spec: FuncSpec, slot_idx: int, rng) -> float:
        slot = spec.scalar_slots[slot_idx]
        kind = slot[0]
        if kind == 'window' and spec.param_pool:
            first = spec.param_pool[0]
            if isinstance(first, tuple):      # 元组池：取各成员同槽位值
                return rng.choice([t[slot_idx] for t in spec.param_pool])
            return rng.choice(list(spec.param_pool))
        if kind == 'range':
            _, lo, hi, pool_t, _hard = slot
            if pool_t:
                return rng.choice(list(pool_t))
            lo_v = 0.0 if lo is None else lo
            hi_v = 1.0 if hi is None else hi
            return rng.uniform(lo_v, hi_v)
        return 20  # ('finite',) 无池无域：中性默认（与 v3 既有口径一致）

    # ── 采样：全部标量槽（rng: random.Random；确定性由调用方种子保证） ──
    def sample_params(self, name: str, rng) -> list:
        """按声明采样全部标量槽 → 数值列表（槽序 = scalar_slots 序）。"""
        spec = self._spec(name)
        return [self._sample_slot(spec, i, rng)
                for i in range(len(spec.scalar_slots))]

    def resample_slot(self, name: str, slot: int, rng) -> float:
        """重采样**单个**标量槽（参数变异用；其他槽不动、不耗随机数）。"""
        spec = self._spec(name)
        if not 0 <= slot < len(spec.scalar_slots):
            raise ScopeError(
                f"函数 '{name}' 无标量槽 {slot}（共 "
                f"{len(spec.scalar_slots)} 个: {list(spec.slot_names)}）")
        return self._sample_slot(spec, slot, rng)

    # ── 采样：函数名（权重由调用方合成 —— 引擎不做两级权重策略） ──
    def sample_function(self, rng, *, weights=None) -> str:
        """按权重采一个函数名（weights=None → 空间内等权）。"""
        if not self.functions:
            raise ScopeError('搜索空间为空：无任何可用原语')
        names = sorted(self.functions)
        if weights is None:
            return names[rng.randrange(len(names))]
        w = [max(0.0, float(weights.get(n, 0.0))) for n in names]
        if sum(w) <= 0:
            raise ScopeError('权重全为 0，无法采样函数名')
        return rng.choices(names, weights=w, k=1)[0]

    def siblings(self, name: str, *, exclude_self: bool = True) -> tuple:
        """同元数函数（换函数用）：空间内 arity 相同者，按名排序。"""
        n_min, n_max = self.arity(name)
        return tuple(sorted(
            f for f, s in self.functions.items()
            if s.n_min == n_min and s.n_max == n_max
            and (f != name or not exclude_self)))

    # ── 造树：实参与完整调用（rng 消耗顺序 = data → subtree → 标量， ──
    #    与消费端现行 _build_call_args 逐行一致，是未来迁移的复现基线） ──
    def sample_call(self, name: str, rng, *, subtree=None) -> list:
        """按声明生成实参列表：data_vars（不耗 rng）→ 数据子树 → 标量槽。

        subtree: 数据实参的生成回调，消费端注入深度策略（如
                 `lambda: grow(depth - 1)`）；None 且声明无 data_vars 时
                 退化为 CLOSE 变量（保证可运行的默认）。
        """
        spec = self._spec(name)
        args: List[ast.AST] = []
        if spec.data_vars:
            args.extend(make_var(v) for v in spec.data_vars)
        else:
            for _ in range(spec.data_args):
                args.append(subtree() if subtree is not None
                            else make_var('CLOSE'))
        args.extend(make_const(v) for v in self.sample_params(name, rng))
        return args

    def build_call(self, name: str, rng, *, subtree=None) -> ast.Call:
        """造一棵完整调用（函数名已定 + 实参按声明采样）。"""
        return ast.Call(func=ast.Name(id=name, ctx=ast.Load()),
                        args=self.sample_call(name, rng, subtree=subtree),
                        keywords=[])

    # ── 验证闸 ──
    def check_call(self, name: str, n_args: int) -> None:
        n_min, n_max = self.arity(name)
        if n_args < n_min:
            raise ScopeError(f"'{name}' 实参不足: {n_args} < {n_min}")
        if n_args > n_max:
            raise ScopeError(f"'{name}' 实参过多: {n_args} > {n_max}")

    def violations(self, tree: ast.Expression) -> List[str]:
        """静态扫树：返回全部范围违约（函数白名单/变量闭集/arity）。"""
        out: List[str] = []
        func_names = {n.func.id for n in ast.walk(tree.body)
                      if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        for node in ast.walk(tree.body):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                fn = node.func.id
                if fn not in self.functions:
                    out.append(f"函数 '{fn}' 越界")
                else:
                    n = len(node.args) + len(node.keywords)
                    n_min, n_max = self.functions[fn].n_min, self.functions[fn].n_max
                    if n < n_min or n > n_max:
                        out.append(f"'{fn}' 实参数 {n} 越界 [{n_min},{n_max}]")
            elif (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                  and node.id not in func_names):
                if node.id in SAFE_CONSTANTS:
                    continue
                if not is_valid_variable(node.id):
                    out.append(f"变量 '{node.id}' 未注册")
                elif self.variables is not None:
                    up = node.id.upper()
                    if not any(up == v or up.startswith(v + '_')
                               for v in self.variables):
                        out.append(f"变量 '{node.id}' 越出变量闭集")
        return out

    def check(self, tree: ast.Expression) -> None:
        """有违约即抛 ScopeError（首条），无违约静默返回。"""
        bad = self.violations(tree)
        if bad:
            raise ScopeError('范围违约: ' + '; '.join(bad[:5]))


# ── 模块加载：装载 core 原语/变量（宏模板延后到 __init__，待 parse 就绪）──
_load_core_primitives()
