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
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .errors import DSLError, DSLParamError, ScopeError

# ── 版本中立原语层（内核 + 声明数据；v3 是它的消费引擎之一）──
from utils.ast.core import (
    DECLARATIONS, VARIABLES, BETA_MACRO, TS_VAR_MACRO,
    VALID_FUNC_CATEGORIES, resolve_primitive,
)

__all__ = [
    'Slot', 'FuncSpec', 'VarSpec',
    'CALLABLES', 'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'MACROS',
    # [新增] 2026-10-05 阶段 1（D1/D4）：事实查询出口
    'by_category', 'list_macros', 'is_cross_sectional',
    'VALID_FUNC_CATEGORIES', 'SAFE_CONSTANTS', 'valid_var_prefixes',
    'is_valid_variable', 'get_var_category',
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_variable', 'unregister_macro',
    'validate_slot', 'slots_from_declaration', 'SearchSpace',
    # [新增] 2026-10-07 声明↔内核签名双向对账（可省性/枚举缺口的结构性护栏）
    'audit_declaration',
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

# [删除] 2026-10-05 阶段 2（S1-1）`ParamRule`（投影自 v2 `ParamRange` 的连续
#   参数声明）。它的唯一用途是喂 `scalar_slots_of` 生成 `('range', ...)` 槽规则；
#   槽类型显式化后 `Slot` 直接承载 `min`/`max`/`pool`/`hard` ⇒ 该类无引用。
#   硬删除（不留双路）：留着会让人以为"还能用 param_ranges 声明值域"。
#   迁移：`param_ranges=(dict(name='p', min_val=0.0, max_val=1.0, hard=True),)`
#   → `slots=(('p', 'float', 0.0, 1.0, None, True),)`


# [新增] 2026-10-05 阶段 2（S1-1）**显式标量槽类型** —— 第 0 层过滤的唯一真相。
#
# 为什么不再从 `param_pool` 反推（删除 `scalar_slots_of`）：
#   反推规则是「tuple pool 的成员是否全 int」⇒ `('window',)` / `('finite',)`。
#   该规则有两处实测缺陷：
#     ① **信息丢失**：`expanding_percentile` 的 `p` 槽被判成 `('finite',)`，
#        而候选值 (0.1/0.5/0.9) 明明在 pool 里 —— 采样时退回"中性默认 20"，
#        GP 因此产出**非法分位参数 p=20**（实测 sample_params → (20, 20)）。
#     ② **类型靠猜**：`20` 与 `20.0` 都是"有限实数"，int 槽与 float 槽无法区分
#        ⇒ 无法在**生成期**（第 0 层）阻止 GP 造出 `ts_mean(CLOSE, 20.0)`。
#   显式声明后，类型是数据而非推断结果：采样器按 `kind` 直接产出合法值
#   （**不产生**非法参数，零丢弃），parse 期按 `kind` 明确报错（用户手写）。
@dataclass(frozen=True)
class Slot:
    """一个标量参数位的声明（槽序 = 标量槽在数据位之后的顺序）。

    kind:  'int'   —— 窗口/周期/期数。**只接受 Python int**（拒 float 与 bool），
                     语义是"必须是整数个样本/周期"。
           'float' —— 比例/分位/系数。接受 int 与 float（数值塔：p=1 合法）。
    min/max: float 槽的**硬域**（`hard=True` 时越界报错）；int 槽的 min 兜底下界。
    pool:   离散候选集（**存在即从池采样**；int 池给窗口步长，float 池给分位档位）。
    hard:    值域是否强制（`hard=False` 的域只是**采样偏好**，不拦用户手写 —— 镜像 v2）。
    """
    name: str
    kind: str                       # 'int' | 'float' | 'enum'
    min: Optional[float] = None
    max: Optional[float] = None
    pool: Optional[Tuple[Any, ...]] = None
    hard: bool = False
    # [新增] 2026-10-07（枚举槽）：kind='enum' 的取值集合（**必填非空**）；
    #   承载 bool / str 形参（v2 对这两类形参无从声明 ⇒ 其合法写法在 v3 解析失败）。
    #   成员判定走 `_normalize_enum`（bool 集合收 0/1 归一化、拒 float）。
    # [调整] 2026-10-07 严格参数口径（用户拍板「按严格的参数来管理 ast v3」）：
    #   原 `default` 字段（= 可省性）**已删除**。参数一律必填，声明携带
    #   default 在装载期即报错；内核签名里的默认值属**实现便利**，登记在
    #   IMPL_DEFAULT_LEDGER（可见 + 有回归锁），但不进 DSL 表面
    #   ⇒ 不存在"树内补默认值"这条路径（少一层隐式语义）。
    choices: Optional[Tuple[Any, ...]] = None


_SLOT_DICT_KEYS = frozenset({'name', 'kind', 'min', 'max', 'pool', 'hard',
                             'choices'})
# [新增] 2026-10-07 严格口径：`default` 已从声明 schema 移除，出现即**明确报错**
#   （而非走"未知键"泛报，便于后人一眼看出这是口径决定、不是笔误）。
_REMOVED_SLOT_KEYS = frozenset({'default'})


def _normalize_enum(value, choices) -> Any:
    """枚举成员归一化 → canonical 值；不合法返回 None。

    [新增] 2026-10-07：bool 集合收 `0/1`（v2 写法 `cs_normalize(x, 1)` 合法）
    并归一化为 `False/True`；**拒 float**（`1.0` 不算 bool，避免"数值塔"把
    `True` 与 `1.0` 混成一件事）；str 集合只收 str。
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
    """声明里的 `slots=(...)` → `Slot` 序列（唯一入口）。

    两种写法（等价）：
      ① 具名 dict `{name, kind, min, max, pool, hard, choices}`
      ② 旧 6 元组 `(name, kind, min, max, pool, hard)` —— 兼容期保留
    **只接受显式 `slots`** —— 缺失即报错（不 fallback 到反推，见上）。

    kind ∈ {'int','float','enum'}；enum 必带**非空** `choices`，且不得与
    min/max/pool/hard 同现（`choices` 已表达取值集合，混用即口径不清）。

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
                    f"必填；内核签名的默认值属实现便利，登记在 "
                    f"IMPL_DEFAULT_LEDGER，不进 DSL 表面")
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
                # int 槽的池必须是整数：否则 GP 会产出 float 窗口（回到旧的歧义）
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
    """原语/宏**统一声明**（纯数据，可 pickle）——唯一真相表 `CALLABLES` 的元素。

    ★ [重构] 2026-10-05 阶段 1（D1/D2/D4）：原语与宏是**同一种对象的两种形态**，
      不再"宏另有一张表 + 另有一个类"：
        · 原语形态：`impl` = core 内核（Python 可调用），`template` = None
        · 宏形态  ：`impl` = None，`template` = 参数化 AST，`params` = 形参名
      判据统一为 `is_macro`；**宏的元数据不再双份存储**（原 `MACROS` 表删除，
      改为由本表派生的只读视图 —— 见模块级 `MACROS`）。
      为什么：双份存储是"索引与主表脱节"类 bug 的温床（本项目已发生 2 次：
      注销留幽灵条目、注册覆盖致两容器口径相反）。派生视图让这类缺陷结构上消失。

    scalar_slots: 标量槽规则元组，与数据实参之后的位置一一对应：
        ('window',)                    窗口/周期：有限 + 整数值 + ≥1
        ('finite',)                    仅有限实数
        ('range', lo, hi, pool, hard)  声明域；hard 时边界/枚举强制
    slot_names:   标量槽形参名（仅用于报错文案）。

    [重构] 2026-10-05（D4）**删除 `domain` 字段**：原语按 `name.startswith('cs_')`
    推导、宏在 `register_macro` 里硬编码 `'panel'`，两处推导互相矛盾（实测
    `beta.domain == 'panel'` 而 beta 展开后是列域语义），且该字段无任何消费方。
    需要区分时用模块函数 `is_cross_sectional(spec)`（单一事实判定）。
    """
    name: str
    func: Optional[Callable]
    category: str
    data_args: int
    data_vars: Optional[Tuple[str, ...]]
    description: str
    slots: Tuple[Slot, ...] = ()          # [S1-1] 显式槽声明（类型是数据）
    sig_arity: Optional[Tuple[int, int]] = None   # 签名口径 (n_required, n_total)
    # ── 宏形态专用（原语恒为 None / ()）──
    template: Optional[ast.Expression] = None   # 参数化 AST（形参名为 Name 占位符）
    params: Tuple[str, ...] = ()                # 宏形参名（数据位在前的顺序）

    # ── 派生性质（单一真相的推论，不重复存储）──
    @property
    def is_macro(self) -> bool:
        """是否宏形态（两种实现形态的统一判定）。"""
        return self.template is not None

    @property
    def kind(self) -> str:
        """形态名（`primitive` / `macro`）—— 供 catalog 展示，判定仍以 is_macro 为准。"""
        return 'macro' if self.is_macro else 'primitive'

    @property
    def slot_names(self) -> Tuple[str, ...]:
        """标量槽形参名（报文字案用；由 slots 派生，不重复存储）。"""
        return tuple(s.name for s in self.slots)

    @property
    def n_min(self) -> int:
        """实参下限（**纯声明推导**，S1-2）。"""
        return self.n_args

    @property
    def n_max(self) -> int:
        """实参上限（**纯声明推导**，S1-2）。"""
        return self.n_args

    @property
    def n_args(self) -> int:
        """**声明口径**的实参总数 = 数据位 + 槽数（`slots` 是唯一真相）。

        同时是**树的规范形元数**（入口规范化后恒为全参）。
        """
        return self.data_args + len(self.slots)

    # [删除] 2026-10-07 严格参数口径：原 `n_required`（数据位 + 无 default 的
    #   槽数）随"可选槽"机制一同移除 —— 参数一律必填 ⇒ 实参下限恒等于 `n_args`，
    #   `n_min == n_max == n_args` 恢复为**无条件**不变量（S1-2 原口径）。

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
            state['func'] = CALLABLES[ref[1]].func
        for k, v in state.items():
            object.__setattr__(self, k, v)


@dataclass(frozen=True)
class VarSpec:
    """变量白名单条目（独立于 `CALLABLES`：语义不同 —— 只做名称/前缀匹配）。"""
    name: str
    category: str = '自定义'
    is_prefix: bool = False
    description: str = ''


# [重构] 2026-10-05 阶段 1（D2）：`MacroTemplate` **删除**。
#   原：宏有自己的运行时类 + 自己的表（`MACROS`），`params` / `param_pool` /
#   `category` / `description` 与 `FuncSpec` **各存一份**（实测 template 同一
#   对象、其余字段重复）—— 双份存储就是"两边口径相反"的来源。
#   现：宏就是 `FuncSpec`（`impl=None` + `template=AST` + `params`），
#   `MACROS` 改为**由 CALLABLES 派生的只读视图**（见 `_DerivedNameMap`），
#   视图元素即 `FuncSpec` 本身 ⇒ `seeds.py`（读 `.params`/`.param_pool`）与
#   `spec.grammar_spec_compact`（读 `.name`/`.params`/`.description`）零改动。


# ============================================================
# 标量槽声明（S1-1：类型显式，见上方 `Slot` 的设计说明）
# ============================================================

# [删除] 2026-10-05 阶段 2（S1-1）`scalar_slots_of`（槽类型反推）与
#   `_slot_names`（按签名取槽名）。
#   反推规则「tuple pool 成员是否全 int」的两处实测缺陷见 `Slot` docstring；
#   槽名现由 `Slot.name` 显式声明（不再从实现签名反推 —— 签名是实现细节）。
#   硬删除而非保留：留着会让人以为"还有第二条槽来源"（一个语义一个名字）。
#   迁移：新原语在 `core/declarations.py` 写
#   `slots=(('d', 'int', None, None, (5, 10, 20, 60), False),)`；
#   宏在 `BETA_MACRO` / `TS_VAR_MACRO` 同字段。


def validate_slot(value, slot: Slot, func_name: str, param_name: str) -> Any:
    """单个标量槽的**类型 + 值域**校验（第 1 层；parse 期与运行期共用一份）。

    [新增] 2026-10-05 阶段 2（S1-1）：按 `Slot.kind` 判类型，取代旧的
    「值推断」（`fv == int(fv)`）—— 旧口径下 `20` 与 `20.0` 都算合法窗口。

    口径（与 v2 保持一致的部分：不把采样偏好当校验闸）：
      · `int` 槽  —— 必须是 Python `int`（**拒 float、拒 bool**），且 ≥ `min`（默认 1）。
        `pool` 只作**采样偏好**（`ts_mean(CLOSE, 7)` 仍合法）⇒ parity 不受影响。
      · `float` 槽 —— 接受 `int` 与 `float`（数值塔：`p=1` 合法）；
        仅当 `hard=True` 时强制 `[min, max]`；`pool` 同样只作采样偏好。
      · `enum` 槽 —— 只收 `choices` 成员（bool 集合另收 `0/1` 并归一化，
        **拒 float**）—— [新增] 2026-10-07，承载 bool / str 形参。
      · 所有槽 —— NaN / inf 一律拒（跨版本一致）。

    返回值 = **规范化后的值**（enum 的 `0/1` → `False/True`；数值同原值），
    供入口 parse 写回树（保证树内形态唯一、去重键唯一）。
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
            # [S1-1] 关键收紧点：int 槽只收 int。旧口径 `fv == int(fv)` 会让
            # `20.0` 混进窗口位，GP 造树（make_const 统一 float）因此天然违规。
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
    # float 槽：接受 int（数值塔）
    fv = float(value)
    if slot.hard and slot.pool is None:
        lo = 0.0 if slot.min is None else slot.min
        hi = 1.0 if slot.max is None else slot.max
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


def declaration_vs_signature(name: str, *, func=None, decl_slots=None,
                             data_args: Optional[int] = None):
    """声明 ↔ 内核签名对账 → `(问题清单, [(槽名, 签名默认值), …])`。

    [重构] 2026-10-07 严格参数口径：原"五项对账"里的 ③④⑤ 都围绕
    `decl.default`（可省性）—— 该字段已删除 ⇒ 那三项检查失去对象。现在只剩
    **结构三查**：

      ① 槽名与签名形参**按位置同名**（口径可视化）
      ② 声明参数数（数据位 + 槽数）≤ 签名位置参数数（声明不得超出实现）
      ③ 声明槽数 == 可对应参数数（防声明与实现错位）

    第二返回值是"可见性"的来源 —— 把签名默认值逐槽取出，供
      · `impl_defaults_of`（内核便利默认值 → 台账）
      · `check_impl_default_in_domain`（域一致性闸）
    使用。
    """
    spec = CALLABLES.get(name)
    fn = func if func is not None else (spec.func if spec is not None else None)
    if fn is None:
        return [f"'{name}' 无内核实现，无法对账"], []
    slots = (spec.slots if decl_slots is None
             else slots_from_declaration(decl_slots))
    da = (data_args if data_args is not None
          else (spec.data_args if spec is not None else 1))
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError) as e:
        return [f"'{name}' 内核签名不可 introspect: {e}"], []
    params = list(sig.parameters.values())
    if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,
                      inspect.Parameter.VAR_KEYWORD) for p in params):
        return [f"'{name}' 内核含 *args/**kwargs，声明口径无法对账"], []
    plist = [p for p in params
             if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                           inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    out: List[str] = []
    declared_total = da + len(slots)
    if declared_total > len(plist):
        out.append(f"声明参数数 {declared_total} > 签名位置参数数 "
                   f"{len(plist)}（声明超出实现）")
    tail = plist[da:da + len(slots)]
    if len(tail) != len(slots):
        out.append(f"声明槽数 {len(slots)} 与签名可对应参数数 {len(tail)} 不符")
    pairs: List[Tuple[str, Any]] = []
    for sl, p in zip(slots, tail):
        if sl.name != p.name:
            out.append(f"槽 '{sl.name}' 与签名第 {plist.index(p)} 位参数 "
                       f"'{p.name}' 不同名（按位置对账）")
        pairs.append((sl.name, p.default))
    return out, pairs


def audit_declaration(name: str, *, func=None, decl_slots=None,
                      data_args: Optional[int] = None) -> List[str]:
    """声明 ↔ 内核签名对账（严格口径）→ **真错误**清单（空 = 一致）。

    用法：回归测试全表断言；`_make_func_spec` 装载期对"声明结构"强制。

    注意"内核签名**有**默认值"**不是**错误 —— 那是实现便利，属**登记项**
    （见 `impl_defaults_of` 与 `IMPL_DEFAULT_LEDGER`；装载期全表比对，
    新增差异与台账过时都会报错 ⇒ 差异永远可见）。
    """
    return declaration_vs_signature(name, func=func, decl_slots=decl_slots,
                                   data_args=data_args)[0]


def impl_defaults_of(name: str, *, func=None, decl_slots=None,
                     data_args: Optional[int] = None
                     ) -> Tuple[Tuple[str, Any], ...]:
    """该函数"内核签名持有默认值"的槽：`((槽名, 默认值), …)`（声明序）。

    严格口径下这些槽**不可省**（DSL 一律全参）⇒ 默认值只是实现便利。
    台账 `IMPL_DEFAULT_LEDGER` 把它逐条登记，保证"差异可见、可审计、只减不增"。
    """
    _issues, pairs = declaration_vs_signature(
        name, func=func, decl_slots=decl_slots, data_args=data_args)
    return tuple((sn, dv) for sn, dv in pairs
                 if dv is not inspect.Parameter.empty)


def check_impl_default_in_domain(name: str, *, func=None, decl_slots=None,
                                 data_args: Optional[int] = None) -> List[str]:
    """内核默认值必须落在该槽的**声明域**内 → 问题清单（空 = 一致）。

    [新增] 2026-10-07 严格口径附带闸：`tsf.period` 的默认值原为 7，
    **不在**声明池 (10, 20, 60) —— 全表唯一。一旦有人把"可省性"接回内核
    默认值（或直接以 Python 调用内核），域外的 7 会静默变成非法参数。
    本闸把"内核默认 ∉ 声明域"钉死在装载期。修完 `tsf` 后全表 0 处（实测）。
    """
    spec = CALLABLES.get(name)
    slots = (spec.slots if decl_slots is None
             else slots_from_declaration(decl_slots))
    by_name = {s.name: s for s in slots}
    out: List[str] = []
    for sn, dv in impl_defaults_of(name, func=func, decl_slots=decl_slots,
                                   data_args=data_args):
        slot = by_name.get(sn)
        if slot is None:
            continue
        if slot.kind == 'enum':
            if _normalize_enum(dv, slot.choices or ()) is None:
                out.append(f"槽 '{sn}' 的内核默认值 {dv!r} 不在 choices "
                           f"{list(slot.choices or ())} 内")
        elif slot.pool:
            if dv not in slot.pool:
                out.append(f"槽 '{sn}' 的内核默认值 {dv!r} 不在声明池 "
                           f"{list(slot.pool)} 内")
        elif ((slot.min is not None and dv < slot.min)
              or (slot.max is not None and dv > slot.max)):
            out.append(f"槽 '{sn}' 的内核默认值 {dv!r} 超出声明域 "
                       f"[{slot.min}, {slot.max}]")
    return out


# ============================================================
# 内核便利默认值台账（严格口径下"差异可见"的载体）
# ============================================================
# [新增] 2026-10-07 严格参数口径（用户拍板「按严格的参数来管理 ast v3」）：
#   DSL 侧**参数一律必填**（声明不得携带 default；入口 arity **精确等于**
#   `n_args`）。但 core 内核有 33 个原语在**签名**里带默认值 —— 那是"实现便利"，
#   不进 DSL 表面。本台账把它逐条登记，作用是：
#     ① **差异可见**：这是 S1-2 删掉的 `ARITY_MISMATCH` 清单的替代物。当时删的
#        理由是"清单永远非空，后人会误读成未修缺陷"⇒ 本台账逐条写明性质是
#        "内核便利、DSL 不可省"，不含歧义；
#     ② **只减不增**：装载期 + 回归都做全表比对，**实测集合 ≠ 台账集合**即报错
#        （新增差异会红；台账过时也会红）。
#   维护：内核新增签名默认值 → 台账同步；内核去掉默认值 → 台账删条目。
#
#   实测（2026-10-07）：33 个原语 / 39 个槽，构成：
#     · 32 个"池类窗口"（period / min_p / d / n / order / fast / slow / signal
#       / short / long）—— 这些在 v2 里可简写（落到内核默认值），v3 严格后必填；
#     · 5 个"语义标准值"（ts_quantile.p=0.5 / cs_quantile.q=0.5 /
#       cs_scale.scale=1.0 / cs_winsorize.std=4.0 / signed_power.exponent=2.0）；
#     · 2 个 enum 默认（cs_normalize.use_std=False / cs_quantile.interpolation
#       ='linear'）。
#   [更新] 2026-10-14：**38 个原语 / 46 个槽** —— 两批诊断类原语同日落地：
#     ① 第一梯队结构量 pacf / variance_ratio / hurst（各 1 个默认值 d）；
#     ② 第二梯队信息论依赖量 mutual_info / transfer_entropy（各 2 个：d + bins）。
#     ⇒ 构成变为 39 池类 / 5 语义标准值 / 2 enum（比例不变）。
#     回归哨兵同步见 regression_test.test_strict_audit_ledger_and_domain。
IMPL_DEFAULT_LEDGER: Dict[str, Tuple[str, ...]] = {
    'adx': ('period',),
    'amt_ratio': ('short', 'long'),
    'atr': ('period',),
    'atr_sma': ('period',),
    'bb_width': ('period',),
    'cci': ('period',),
    'cs_normalize': ('use_std',),
    'cs_quantile': ('q', 'interpolation'),
    'cs_scale': ('scale',),
    'cs_winsorize': ('std',),
    'dema': ('period',),
    'ema': ('period',),
    'expanding_mean': ('min_p',),
    'expanding_median': ('min_p',),
    'expanding_percentile': ('min_p',),
    'expanding_std': ('min_p',),
    'granger_f': ('d', 'lag'),
    # [新增] 2026-10-14 第一梯队结构量（pacf / variance_ratio / hurst）：
    #   三者的 d 在**内核签名**里带默认值（独立直调便利），DSL 侧仍参数一律必填
    #   （声明不带 default）。登记依据见本台账表头 ① ② 两条。
    'hurst': ('d',),
    'hv': ('period',),
    'kama': ('period',),
    'linearreg': ('period',),
    'macd': ('fast', 'slow', 'signal'),
    'mutual_info': ('d', 'bins'),
    'natr': ('period',),
    'pacf': ('d',),
    'persist': ('n',),
    'rsi': ('period',),
    'signed_power': ('exponent',),
    'stddev': ('period',),
    'transfer_entropy': ('d', 'bins'),
    'trima': ('period',),
    'ts_ar_resid': ('order',),
    'ts_quantile': ('p',),
    'tsf': ('period',),
    'var': ('period',),
    'variance_ratio': ('d',),
    'vol_ratio': ('short', 'long'),
    'wma': ('period',),
}


def _ledger_pairs() -> set:
    """台账展开为 `{(函数名, 槽名)}` 集合（比对用）。"""
    return {(n, s) for n, ss in IMPL_DEFAULT_LEDGER.items() for s in ss}


def check_impl_default_ledger() -> List[str]:
    """全表比对"内核便利默认值"实测集合 vs 台账 → 问题清单（空 = 一致）。

    只覆盖**原语**（宏无内核签名）；跳过无声明槽的函数。
    """
    out: List[str] = []
    measured = set()
    for name, spec in CALLABLES.items():
        if spec.is_macro or spec.func is None or not spec.slots:
            continue
        for sn, _dv in impl_defaults_of(name):
            measured.add((name, sn))
    ledger = _ledger_pairs()
    for n, s in sorted(measured - ledger):
        out.append(f"内核默认值未登记: {n}.{s}（新增即需登记，禁止静默）")
    for n, s in sorted(ledger - measured):
        out.append(f"台账过时: {n}.{s}（内核已无该默认值，请从台账删除）")
    return out


# ============================================================
# 注册表 —— 唯一真相 + 派生视图
# ============================================================

# [重构] 2026-10-05 阶段 1（D1）：**一张真相表**。
#   原：4 张表（FUNC_REGISTRY / FUNC_CATEGORIES / MACROS / _VAR_REGISTRY），
#       其中分类索引与宏表都是"可从主表派生的第二份存储"。
#   现：主表 `CALLABLES`（原语 + 宏同表，键=DSL 名）；分类视图与宏视图均为
#       **实时派生**（`_DerivedCategoryMap` / `_DerivedNameMap`），不落第二份事实。
#   为什么：存储型索引必然与主表脱节 —— 本项目已发生 2 次（B3 注销留幽灵条目、
#   B4 注册覆盖致两容器口径相反），根因都是"派生事实被物化"。n≈90，派生成本
#   O(n) 可忽略，换来整类缺陷结构上消失。
CALLABLES: Dict[str, FuncSpec] = {}
_VAR_REGISTRY: Dict[str, VarSpec] = {}

# 兼容名（旧契约面消费者：gp/v51·mcts/v2·constraints·回归测试）。
# [重构] 2026-10-05：与 CALLABLES **同一对象**（别名，不是副本）。
# TODO(阶段 3)：消费端切到 `catalog`/`by_category` 后硬删除本别名（不留双路）。
FUNC_REGISTRY = CALLABLES


class _DerivedNameMap(Mapping):
    """由 `CALLABLES` 实时派生的只读 `名字 → FuncSpec` 视图（按谓词筛选）。

    [新增] 2026-10-05 阶段 1（D1/D2）：替代原 `MACROS` 存储表。元素**就是**
    `FuncSpec` 本身（不复制包装），故消费端读 `.params` / `.param_pool` /
    `.name` / `.description` 的代码零改动。
    """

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
        """显式实现（原因同 `_DerivedCategoryMap.__contains__`：避免与
        `Mapping.__contains__` 默认实现互调造成 RecursionError）。"""
        spec = CALLABLES.get(name)
        return spec is not None and bool(self._pred(spec))

    def __iter__(self):
        return iter(sorted(n for n, s in CALLABLES.items() if self._pred(s)))

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return f'<derived {self._label} view: {len(self)} entries>'


class _DerivedCategoryMap(Mapping):
    """由 `CALLABLES` 实时派生的只读 `分类 → tuple(名字)` 视图。

    [新增] 2026-10-05 阶段 1（D1）：替代原 `FUNC_CATEGORIES` 存储表。
    派生而非存储 ⇒ **注销后不再残留空分类键**（原缺陷：`_remove_spec` 只删名字
    不回收空列表，键集与 `VALID_FUNC_CATEGORIES` 漂移）。
    """

    __slots__ = ()

    def __contains__(self, category) -> bool:
        """显式实现（**不可省**）。

        [修复] 2026-10-05：`collections.abc.Mapping.__contains__` 的默认实现是
        `try: self[key] except KeyError: return False`，若 `__getitem__` 内部
        又用 `category not in self` 判存在 ⇒ 两者互调 → **RecursionError**
        （实测三个用例直接崩在 `__getitem__` 首行）。派生视图必须自己回答
        "这个键在不在"，不走默认实现。
        """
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
    """分类 → 名字元组（**事实查询**，D6 的核心出口之一）。"""
    return FUNC_CATEGORIES[category]

def list_macros() -> Tuple[str, ...]:
    """全部已注册宏名（**事实查询**）。判定依据 = `is_macro`，不认第二张表。"""
    return tuple(MACROS)


def is_cross_sectional(spec: FuncSpec) -> bool:
    """是否截面函数（需 2D 面板）—— **单一事实判定**（D4）。

    [新增] 2026-10-05 阶段 1：替代被删除的 `FuncSpec.domain` 字段。原字段两处
    推导互相矛盾（原语按 `cs_` 前缀、宏硬编码 `'panel'`），且无消费方。
    口径：分类为 `cross_section`（声明语义）**或**名字前缀 `cs_`（历史约定）——
    两者一致时无争议；不一致时以**分类**为准（声明是真相，前缀是历史写法）。
    """
    return spec.category == 'cross_section' or spec.name.startswith('cs_')


def _add_spec(spec: FuncSpec) -> None:
    """写入唯一真相表（覆盖注册直接替换 —— 派生视图自动跟随，无索引要清）。"""
    CALLABLES[spec.name] = spec


# [删除] 2026-10-05 阶段 2（S1-2）`ARITY_MISMATCH` + `_audit_arity()`。
#   为什么删：它们存在的唯一理由是"声明口径 n_args 与签名口径 n_min 并存"
#   （阶段 1 只暴露不改行为）。S1-2 之后 **arity 闸统一走纯声明推导**
#   （`n_min = n_max = n_args`）⇒ 双口径消失 ⇒ 清单与 warn 一并失去意义。
#   保留它等于留一个"永远非空的历史清单"，后人会误以为仍有未修的静默算错。
#   口径变更的落点与影响见《astv3设计方案.md》§6 阶段 2 与 D 类差异表。



def _make_func_spec(name: str, func: Callable, category: str, *,
                    data_args: Optional[int], slots: Tuple[Slot, ...] = (),
                    data_vars=None, description: str = '') -> FuncSpec:
    """FuncSpec 工厂：吃**显式槽声明**，做声明↔实现对账。

    [重构] 2026-10-05 阶段 2（S1-1）：槽不再从 pool 反推；本函数只做
    ① 名字/分类校验 ② 槽声明 → `Slot` ③ 声明与实现签名的位置数对账。
    """
    if not _NAME_RE.match(name):
        # [修复] 2026-10-05 阶段 1：DSL 名不合法也是**契约违约**（原语/宏名必须
        # snake_case），统一抛 DSLError，让 `except DSLError` 能一网打尽
        # （原为 ValueError，与另两处契约失败形态不一致）。
        raise DSLError(f"函数名 '{name}' 不合法（需 snake_case 小写开头）")
    # [新增] 2026-10-05 阶段 1（D3-A3）：category 是**声明契约**，非法分类在
    #   注册期就拒。原缺陷：宏默认 category='macro' 而它不在
    #   VALID_FUNC_CATEGORIES 内 ⇒ 静默落进非法分类键，消费端按
    #   `weights[spec.category]` 取权重会 miss（无报错）。
    if category not in VALID_FUNC_CATEGORIES:
        raise DSLError(
            f"分类 '{category}' 不合法（函数 '{name}'），"
            f"可选: {sorted(VALID_FUNC_CATEGORIES)}")
    dv = tuple(data_vars) if data_vars else None
    da = len(dv) if dv is not None else (data_args if data_args is not None else 1)
    # 签名口径 arity（**仅作对账**，不再作 arity 闸 —— 闸走纯声明推导 `n_args`）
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
    # 声明↔实现对账：**要求签名能吃下声明的全部位置参数**。
    # [S1-2] 刻意**不**要求"必填数 == 声明数" —— 实现带默认值是合法便利
    #（core 内核 31 个原语如此），只要总数容得下即可；否则会对 core 内核做
    # 不必要侵入，并连带影响同样 import `core.functions` 的 **v2 冻结层**
    #（v2 的 arity 闸读签名，改签名=v2 行为变化）。
    # 真正禁止的是"声明比签名还多"（DSL 侧传不进去 = 声明与实现脱节）。
    if sig_arity is not None and sig_arity[1] < da + len(slots):
        raise DSLError(
            f"注册 '{name}' 失败: 声明参数数 {da + len(slots)} > "
            f"实现签名位置参数数 {sig_arity[1]}（声明与实现脱节）")
    # [调整] 2026-10-07 严格参数口径：原"白名单双向对账"改为**两条全表闸** ——
    #   ① 声明结构对账（`audit_declaration`：同名校验 / 声明不得超出实现）；
    #   ② 内核默认值域一致性（`check_impl_default_in_domain`）。
    #   两者对**每个**注册生效（白名单已删除）；"内核有默认值"本身不是错误，
    #   它的可见性由 `IMPL_DEFAULT_LEDGER` 在 core 装载期统一把关。
    _issues = audit_declaration(name, func=func, decl_slots=tuple(slots),
                                data_args=da)
    if _issues:
        raise DSLError(
            f"注册 '{name}' 失败：声明与内核签名对账不平 —— "
            + '；'.join(_issues))
    _dom = check_impl_default_in_domain(name, func=func,
                                        decl_slots=tuple(slots), data_args=da)
    if _dom:
        raise DSLError(
            f"注册 '{name}' 失败：内核默认值不在声明域内 —— "
            + '；'.join(_dom))
    return FuncSpec(name=name, func=func, category=category, data_args=da,
                    data_vars=dv, description=description,
                    slots=tuple(slots), sig_arity=sig_arity)


# ============================================================
# core 原语层装载（88 原语声明 + 63 变量前缀 + 内置宏 → 引擎对象）
# ============================================================

def _load_core_primitives() -> None:
    """读 core 声明数据 → FuncSpec（声明解释是引擎层职责）。"""
    for name, d in DECLARATIONS.items():
        # [S1-1] 吃声明里的显式 `slots`（不再是 param_pool/param_ranges 反推）
        slots = slots_from_declaration(d.get('slots', ()))
        # [修复] 2026-10-05 阶段 1（D3-A1）：实现缺失原先抛 `KeyError`
        #   （不在契约异常族内 ⇒ 消费端 `except DSLError` 抓不到）。统一包成
        #   DSLError，让"声明与实现脱节"走同一条失败路径。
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
            description=d.get('description', '')))
    for vn, cat, is_prefix, desc in VARIABLES:
        register_variable(vn, cat, is_prefix, desc)
    # [新增] 2026-10-07 严格口径：core 全表比对"内核便利默认值" vs 台账 ——
    #   新增差异与台账过时都在装载期即拒（差异永远可见；补回 S1-2 删掉的清单）。
    _led = check_impl_default_ledger()
    if _led:
        raise DSLError("core 内核默认值台账不一致 —— " + '；'.join(_led))


def _load_core_macros() -> None:
    """内置宏数据 → CALLABLES 中的宏形态条目。

    调用时机: 包 __init__ 在导入 parse 之后（register_macro 需要解析宏体）。
    """
    register_macro(**BETA_MACRO)
    # [实验] 2026-10-04: ts_var 原语→宏（body 纯组合, 与 beta 同构;
    # v2 侧暂保留 lambda 原语形态, parity 由 regression _MACRO_EXPRS 锁定）
    register_macro(**TS_VAR_MACRO)


def register_function(name: str, func: Callable, category: str, *,
                      data_args: Optional[int] = None, slots=(),
                      data_vars=None, description: str = '') -> FuncSpec:
    """注册新原语（v3 原生入口；声明即契约，注册期完成对账）。

    [重构] 2026-10-05 阶段 2（S1-1）：`param_pool` / `param_ranges` 参数
    **已删除**（不留双路）—— 槽的唯一声明形态是 `slots=`。
    迁移：`register_function('f', fn, 'stats', param_pool=[5,10,20])`
    → `register_function('f', fn, 'stats',
    slots=(('d', 'int', None, None, (5, 10, 20), False),))`
    """
    # [新增] 2026-10-05 阶段 1（D3-A3）：category 合法性下移进
    #   `_make_func_spec`（单一校验点），此处不再重复校验。
    # [新增] 2026-10-05 阶段 1（D3 守卫对称）：原语名**不得撞宏名**。
    #   原缺陷（实测）：`register_function('beta', ...)` 会静默覆盖
    #   CALLABLES 里的宏条目，而宏视图仍持旧模板 ⇒ 两容器口径相反
    #   （注册表说原语、宏表说宏），求值按注册表走 → 声明与行为不一致。
    #   与 `unregister_function` 拒宏形态对称，一个语义一个入口。
    if name in MACROS:
        raise DSLError(
            f"函数名 '{name}' 已是宏（宏形态），请用 register_macro —— "
            f"一个语义一个入口，不留双路")
    spec = _make_func_spec(name, func, category, data_args=data_args,
                           slots=slots_from_declaration(slots),
                           data_vars=data_vars, description=description)
    _add_spec(spec)
    return spec


def _macro_spec(name: str, params: Tuple[str, ...], body: str, *,
                category: str, description: str, slots) -> FuncSpec:
    """宏体 → `FuncSpec`（宏形态）+ 注册期四道闸。

    [重构] 2026-10-05 阶段 1（D2/D7）：宏不再落第二张表、不再有
    `MacroTemplate` 运行时类 —— 直接构造与原语**同一种** `FuncSpec`：
    `func=None` + `template=参数化 AST` + `params=形参名`。声明类字段
    （`data_args` / `scalar_slots` / `slot_names` / `sig_arity`）由**与原语
    同一套**推导（`scalar_slots_of`），故工具层零宏特判（铁律 T1）。

    注册期四道闸（D7，其中"禁宏套宏"为原有）：
      ① 宏名合法 + 不与原语撞名
      ② 形参为小写标识符（拼写纪律：宏体内大写 `X` 会被 parse 判"变量未注册"）
      ③ 宏体只含**已注册原语**（smuggling 结构上不可能）
      ④ **每个形参都在宏体中被引用**（防死参数：GP 采出它而输出逐位不变，
         实测历史上 20 与 60 产出完全一致）
    """
    from .parse import parse_expression          # 延迟导入：parse → registry 是正向依赖
    if not _NAME_RE.match(name):
        raise DSLError(f"宏名 '{name}' 不合法（需 snake_case 小写开头）")
    if name in CALLABLES:
        raise DSLError(f"宏名 '{name}' 与原语冲突")
    if category not in VALID_FUNC_CATEGORIES:
        # [修复] 2026-10-05（D3-A3）：默认分类从 'macro' 改为 'math'。
        #   原默认 'macro' **不在** VALID_FUNC_CATEGORIES 内 ⇒ 用户自注册宏
        #   静默落进非法分类键，消费端 `weights[spec.category]` 取权重必 miss
        #   且无任何报错。改用合法默认值后与 v2 口径一致（v2 亦为 'math'）。
        #   TODO(阶段 2 / P2.4)：宏该不该有独立分类语义，待参数讨论一并定。
        raise DSLError(
            f"宏 '{name}' 的分类 '{category}' 不合法，可选: "
            f"{sorted(VALID_FUNC_CATEGORIES)}")
    params = tuple(params)
    if not params or not all(isinstance(p, str) and p.isidentifier()
                             and p.islower() for p in params):
        raise DSLError(f"宏 '{name}' 形参名需为小写标识符: {params}")
    # 闸③ 前置：宏体语法 + 禁宏套宏（先做 ast.parse 拿准确报错语义）
    try:
        raw = ast.parse(body.strip(), mode='eval')
    except SyntaxError as e:
        raise DSLError(f"宏 '{name}' 宏体语法错误: {e.msg}") from e
    for nd in ast.walk(raw.body):
        if (isinstance(nd, ast.Call) and isinstance(nd.func, ast.Name)
                and _is_macro_name(nd.func.id)):
            raise DSLError(
                f"宏 '{name}' 的宏体调用了其他宏 '{nd.func.id}'："
                f"v3 不允许宏套宏（需要组合请直接写成更长的宏体）")
    # 宏体解析：不展开宏（_expand_macros=False）+ 形参视为占位符变量
    # （parse 的安全闸会顺带把"引用了未注册函数/未注册变量"拦掉 ⇒ 闸③ 覆盖）
    template = parse_expression(body, _expand_macros=False,
                                _macro_params=params)
    for node in ast.walk(template.body):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and _is_macro_name(node.func.id)):
            raise DSLError(f"宏 '{name}' 的宏体调用了其他宏 '{node.func.id}'："
                           f"v3 不允许宏套宏（需要组合请直接写成更长的宏体）")
    # 闸④：形参必须全部被引用（死参数 = 搜索空间的静默浪费）
    used = {n.id for n in ast.walk(template.body)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    dead = [p for p in params if p not in used]
    if dead:
        raise DSLError(
            f"宏 '{name}' 存在**未被宏体引用**的形参: {dead} —— "
            f"死参数：搜索时会被采出而输出逐位不变，请删除形参或补上引用")
    # [S1-1] 宏的标量槽用**显式声明**（与原语同一套 Slot）；形参 = 数据位 + 槽位
    slot_objs = slots_from_declaration(slots)
    n_slots = len(slot_objs)
    n_data = len(params) - n_slots
    if n_data < 0:
        raise DSLError(
            f"宏 '{name}' 声明的标量槽数 {n_slots} 超过形参数 {len(params)}")
    # 槽名必须与宏的**尾部形参**逐一对应（数据位在前、槽位在后 —— 固定口径）
    tail = params[n_data:]
    if tuple(s.name for s in slot_objs) != tail:
        raise DSLError(
            f"宏 '{name}' 的槽名 {tuple(s.name for s in slot_objs)} 与尾部形参 "
            f"{tail} 不一致（口径：宏形参 = 数据位在前 + 标量槽在后）")
    return FuncSpec(
        name=name, func=None, category=category,
        data_args=n_data, data_vars=None, description=description,
        slots=slot_objs,
        sig_arity=(len(params), len(params)),  # 宏形参全必选（对齐 v3 宏契约）
        template=template, params=params)


def register_macro(name: str, params, body: str, category: str = 'math',
                   description: str = '', slots=()) -> FuncSpec:
    """注册宏（展开期种子）→ 返回其 `FuncSpec`（宏形态）。

    [重构] 2026-10-05 阶段 2（S1-1）：`param_pool` 参数**已删除**（不留双路），
    槽的唯一声明形态是 `slots=`（6 元组，与原语同源）。
    迁移：`register_macro('m', ('x','d'), 'ts_std(x,d)**2', param_pool=(10,20))`
    → `register_macro('m', ('x','d'), 'ts_std(x,d)**2',
    slots=(('d', 'int', None, None, (10, 20), False),))`
    """
    spec = _macro_spec(name, tuple(params), body, category=category,
                       description=description, slots=slots)
    _add_spec(spec)
    return spec



def _is_macro_name(name: str) -> bool:
    """该 DSL 名当前是否指向宏（判定统一走 CALLABLES + is_macro，铁律 T1）。"""
    spec = CALLABLES.get(name)
    return spec is not None and spec.is_macro


def unregister_macro(name: str) -> bool:
    """注销宏（只删 `CALLABLES` 一处 —— 派生视图自动跟随）。

    [重构] 2026-10-05 阶段 1（D1/D2）：原实现需"同清两张表"（MACROS +
    FUNC_REGISTRY + 分类索引），正是因为**派生事实被物化成第二份存储**；
    单表 + 派生视图后，注销只有一次删除 ⇒ B3「幽灵条目」整类缺陷不可能再发生。
    非宏条目一律不动（一个语义一个入口：原语走 `unregister_function`）。
    """
    spec = CALLABLES.get(name)
    if spec is None or not spec.is_macro:
        return False
    del CALLABLES[name]
    return True


def _remove_spec(name: str) -> bool:
    """从 `CALLABLES` 移除一个条目（unregister 共用；派生视图自动跟随）。"""
    return CALLABLES.pop(name, None) is not None


def unregister_function(name: str) -> bool:
    """注销原语（宏形态拒绝 —— 请用 `unregister_macro`，不留双路）。"""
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


def make_const(value, kind: Optional[str] = None) -> ast.Constant:
    """数值常量节点（**按目标槽类型产出** —— 第 0 层过滤的造树侧）。

    [重构] 2026-10-05 阶段 2（S1-1）：旧实现无条件 `float(value)`，导致
    GP 造出的窗口字面量是 `20.0` —— int 槽一旦严格，这种树会被自家 parse 闸
    拒（"int 槽不接受 float"），即"采样器造出的树自己过不了自己的闸"。
    故：`kind='int'` → `int` 字面量；`kind='float'`/None → `float`。

    正确用法：`make_const(v, kind=space.slots(name)[i].kind)`，或直接用
    `SearchSpace.sample_params` / `resample_slot`（它们已按槽类型产出）。
    """
    if kind == 'int':
        return ast.Constant(value=int(value))
    return ast.Constant(value=float(value))



def _slot_const(value, slot) -> ast.Constant:
    """按槽类型造常量字面量（造树侧唯一口径）。

    [新增] 2026-10-07：int → `int`；float → `float`；**enum → 原值**
    （bool/str 直接落 `ast.Constant`，不经 `make_const` 的 float 转换）。
    """
    if slot.kind == 'enum':
        return ast.Constant(value=value)
    return make_const(value, kind=slot.kind)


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

    # ── 采样：单槽（**第 0 层过滤 —— 按 Slot.kind 直接产出合法值**）──
    @staticmethod
    def _sample_slot(spec: FuncSpec, slot_idx: int, rng):
        """按槽声明产出一个**类型与值域都合法**的参数值。

        [新增] 2026-10-05 阶段 2（S1-1）：这是"第 0 层过滤"的落点 ——
        **不产生**非法参数（而不是产生了再丢弃），因此 GP/MCTS 零浪费。

        口径：
          · `pool` 存在 → 从池里选（int 池出 int、float 池出 float）
          · 否则 int 槽 → `randint(lo, hi)`（lo 默认 1；无上界时用 60）
          · 否则 float 槽 → `uniform(lo, hi)`（缺省 0~1）
        """
        slot = spec.slots[slot_idx]
        if slot.kind == 'enum':
            # [调整] 2026-10-07 严格参数口径：enum 槽一律**必填**（default 机制
            #   已删除）⇒ 采样时必然要产出一个值，只能从 choices 抽。这就是原
            #   P2「让 GP 主动搜枚举维度」——严格口径下它不是可选升级项，而是
            #   唯一自洽的行为（不取值就构不成合法调用）。
            return rng.choice(list(slot.choices or ()))
        if slot.pool:
            return rng.choice(list(slot.pool))
        if slot.kind == 'int':
            lo = 1 if slot.min is None else int(slot.min)
            hi = 60 if slot.max is None else int(slot.max)
            return rng.randint(lo, hi) if hi > lo else lo
        lo = 0.0 if slot.min is None else slot.min
        hi = 1.0 if slot.max is None else slot.max
        return rng.uniform(lo, hi) if hi > lo else lo

    # ── 采样：全部标量槽（rng: random.Random；确定性由调用方种子保证） ──
    def sample_params(self, name: str, rng) -> list:
        """按声明采样全部标量槽 → 数值列表（槽序 = `spec.slots` 序）。

        返回值的 Python 类型**严格按槽类型**（int 槽 → `int`，float 槽 → `float`），
        可直接喂 `make_const(v, kind=...)` 造出合法树。
        """
        spec = self._spec(name)
        return [self._sample_slot(spec, i, rng) for i in range(len(spec.slots))]

    def slots(self, name: str) -> Tuple[Slot, ...]:
        """标量槽声明序列（事实查询；GP 按它决定造树与变异的常量类型）。"""
        return self._spec(name).slots

    def resample_slot(self, name: str, slot: int, rng):
        """重采样**单个**标量槽（参数变异用；其他槽不动、不耗随机数）。"""
        spec = self._spec(name)
        if not 0 <= slot < len(spec.slots):
            raise ScopeError(
                f"函数 '{name}' 无标量槽 {slot}（共 "
                f"{len(spec.slots)} 个: {list(spec.slot_names)}）")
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
        # [S1-1] 标量常量**按槽类型**产出（int 槽 → int 字面量）——
        #   否则造出的树会被自家 parse 闸拒（"int 槽不接受 float"）。
        #   [新增] 2026-10-07：enum 槽产原值字面量（bool/str），不走 make_const
        #   （后者 `float(value)` 会对 str 抛 ValueError —— 造树侧自家崩）。
        args.extend(_slot_const(v, spec.slots[i])
                    for i, v in enumerate(self.sample_params(name, rng)))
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
