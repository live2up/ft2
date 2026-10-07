# -*- coding: utf-8 -*-
"""
utils/ast/v2/registry.py — 注册管理 + 宏引擎 + 变量注册
=============================================================================
ast v2 架构总览（★ = 本文件；[N] = 层号，与调用顺序无关）

  求值链（消费方只认链首）
    消费方 factor.v6 / signals.v5 / GP / MCTS
      │ 只经顶层契约面 utils.ast.v2 import
      ▼
    [0] runtime        门面：eval_panel — 政策收口与维度路由
      ▼
    [3] resolver      编排：cs_* 嵌套解算（双路径 A/B）
      ▼
    [1] dsl           语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry    ★ 注册：FUNC_REGISTRY —「声明」的唯一真相
      ▼
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions  描述表：register 时兜底合并

  ★ 本层与上下游的双向关系：
    向下  functions 的实现在此注册（原语名 → 实现函数）
    向上  dsl 求值时按名取用；spec 造树时读声明；GP/MCTS 造树读声明后交
          约束层（契约7 ScopeSpec）校验；外部只读 spec_param_layout 等出口

=============================================================================
【一】架构结构 —— 第 [2] 层：注册（与 functions / descriptions 同层）
  结构位置    声明层：FUNC_REGISTRY 是"有哪些原语、参数长什么样"的唯一真相
  上游依赖  functions（注册时取引用）· descriptions（描述兜底）
  下游被依赖  dsl（校验函数名/取实现）· resolver（取 cs_* 判定）· spec（造树读声明）
              GP v51 / MCTS v2 / 约束层（经 spec_param_layout 读实参布局）
  同层分工    functions = 算得出 · descriptions = 说得清 · ★registry = 登记与自洽
  本层职责    不计算任何东西，只回答三问：
              ① 有哪些原语/变量可用   ② 实参布局是什么
              ③ 新注册的是否自洽（arity / 死形参 / 宏体 arity 三道注册期断言
                 + [新增] 2026-10-04 从声明生成参数校验规则并包装实现，见 ③）
  边界与注意
    · 宏体求值复用 dsl._eval_node（方案C）——不 exec 编译，故与 DSL 同一份算子语义
    · 延迟导入：_compile_macro / _validate_macro_body 在函数体内 import dsl，
      否则与 dsl→registry 形成循环
    · [恢复] 2026-10-06: 内核来源改回**本包 functions.py**（v2 自我封闭，不再依赖
      utils/ast/core）—— core 层随 v3 演进，共享内核会让 v2 冻结层被连带改动。
      历史：[调整] 2026-10-04 曾迁至 utils/ast/core/functions.py（v2/functions.py
      删除于 b5ba369），本次回退并自 b5ba369^ 逐字节恢复该文件
    · `import *` 不带下划线名 → 21 个 _feature_* 需显式 import

=============================================================================
【二】函数结构关系 —— 1 个主入口 + 5 组配套
  ① 注册主入口（写入口：全部声明从这里进）
     register(name, impl, category, *, data_args, param_pool,
              param_ranges, data_vars, description)              L598
          ├─ _normalize_data_args(data_args, data_vars)     L166 统一推导
          ├─ 宏路径 impl is str
          │    ├─ _infer_params(...)                    L882 形参名推导
          │    ├─ _validate_macro_body(body, params)   L944 死参数拦截（P1-13）
          │    └─ _compile_macro(name, params, body)  L1056 方案C：注册期 parse +
          │         形参改名 _mp_* + 装 inspect.Signature → 求值期复用 _eval_node
          ├─ 原语路径 impl is Callable
          │    ├─ _check_data_vars_used(name, func, data_vars)  L527 ★2026-10-03
          │    │     data_vars 形参必须真被函数体引用（AST 查源码，fail-open）
          │    └─ ★2026-10-04 _build_call_rules → _wrap_param_validation
          │          从声明生成标量参数规则并包装实现（P1-17，详见 ③）
          ├─ 分类校验 VALID_FUNC_CATEGORIES（附 2026-09-14 迁移对照）
          ├─ _check_param_arity(name, func, ...)     L498 声明参数数 vs 签名
          ├─ desc = description or DESCRIPTIONS[name]     ← 描述兜底
          └─ 写 FUNC_REGISTRY + 维护 FUNC_CATEGORIES（覆盖注册先清旧分类）
     ↳ 便捷封装：register_function L1292 / register_macro L1320 /
                 unregister_function L1343

  ② 声明出口（外部只读）
     FUNC_REGISTRY / FUNC_CATEGORIES   90 原语 + 1 宏；8 场景分类 + diagnostic
     spec_param_layout(spec)          L235 → (n_data, n_pool, n_rng) ★契约面第 29 名
          └ 三段布局 [0,n_data) 数据 | [n_data,+n_pool) 离散窗口 | 其余 ranges
     VALID_VAR_PREFIXES / VAR_CATEGORIES / VALID_FUNC_CATEGORIES

  ③ 参数契约（声明 → 规则 → 双闸）★2026-10-04 P1-2/P1-17
     DSLParamError(ValueError)      L287 参数契约违反专用异常
          （刻意继承 ValueError：旧 `except ValueError` 代码无需改动）
     _build_call_rules(*, data_args, param_pool, param_ranges, param_names)
                                    L298 纯从 FunctionSpec 声明生成规则，零手写：
          标量 pool → 1 个 ('window',) 槽；tuple pool 按槽位判「跨池成员全 int」
          （非 int 槽 → ('finite',)，修到 P2-26 的 p 槽）；ParamRange →
          ('range', lo, hi, pool, hard)。hard=True 边界/枚举也强制；
          软域只查有限性（越界是用户合法选择，不钳位不报错）
     _validate_scalar_param(rule, func_name, param_name, value)  L335 单值校验：
          bool 拒 → 必须数值标量 → np.isfinite（NaN/±inf 拒）→
          window 整数值且 ≥1（20.0 放行 / 20.5 拒，消灭 int() 静默截断）→
          hard range 查枚举/[lo,hi]；违规抛 DSLParamError
     _wrap_param_validation(func_name, func, call_rules)  L379 注册期包装实现：
          无标量槽的原语**原样返回零开销**；有槽则 functools.wraps 包装
          位置槽 [n_data, n_data+n_scalar) 与具名 kwargs（动态数组实参同覆）
     _callee_arity(spec)            L914 → (n_required, n_total)
     消费方：dsl._check_call_contract（解析期闸）复用 _callee_arity 与
     _validate_scalar_param —— 宏与原语走同一闸
     （_check_macro_call_arity 已硬删除留痕于 L937，见迁移注释）

  ④ 变量注册    is_valid_variable L1245 · register_variable L1258 ·
                unregister_variable L1268 · _sync_var_backward_compat L1278
  ⑤ 宏查询      is_macro L1136 · list_macros L1142 · macro_to_str L1147 ·
                unregister_macro L1159 · _register_builtin_macros L850（beta）
=============================================================================
[重构] 2026-07-15 方案E: 统一 register 入口 + 架构分离
[重构] 2026-09-30 方案C: 宏求值改复用 dsl._eval_node 内核 (不再 exec 编译进
        独立命名空间) —— 宏体与 DSL 求值层同一份算子实现, 语义演进自动继承。

融合原 _common.py + functions.py 模块9-11 + macros.py 为一个文件。

职责:
  1. 共享数据类 (VarSpec, ParamRange[含 hard 域标记]) + 工具函数
     (_normalize_data_args, _count_pool_args)
  2. 函数注册 (FunctionSpec[含 call_rules], FUNC_REGISTRY, register,
     register_function, register_macro)
  3. 宏构造 (_infer_params, _validate_macro_body, _compile_macro) + 查询/注销
  4. 变量注册 (_VAR_REGISTRY, is_valid_variable, register_variable)
  5. 内置注册调用 (~90 原语 + 1 宏 beta)
     [修正] 2026-09-30: 原写 "5 宏" 系过期数字, 实测仅 beta 1 个
  6. [新增] 2026-10-04 参数契约 (P1-2/P1-17): DSLParamError +
     _build_call_rules/_validate_scalar_param/_wrap_param_validation ——
     校验规则纯从声明生成, 注册期包装实现; 解析期闸在 dsl._check_call_contract
     复用同一套 (_check_macro_call_arity 已硬删除, 一个语义一个名字)

依赖方向 (无循环):
  functions.py (纯原语) ← registry.py ← dsl.py
  registry.py 单向依赖 functions.py (取原语做 register 调用)
  _validate_macro_body / _compile_macro 延迟导入 dsl.py 的
  parse_expression / _eval_node (避免循环)
=============================================================================
"""
import ast
import functools
import inspect
import re
import textwrap
import numpy as np
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

# [恢复] 2026-10-06: 内核来源改回本包 functions.py —— 让 v2 自我封闭，不再依赖
#   utils/ast/core（core 随 v3 演进，共享内核会让 v2 冻结层被连带改动）。
#   历史: [调整] 2026-10-04 曾迁至 core（v2/functions.py 删除于 b5ba369）；
#   本次按用户决策回退，恢复文件 = b5ba369^ 逐字节 + 头部留痕。
from .functions import *  # noqa: F401,F403  导入原语函数名
# [修复] 2026-07-15 import * 不导入 _ 开头的名字, 需显式导入特征函数
from .functions import (
    _feature_rsi, _feature_atr, _feature_atr_sma, _feature_bbwidth,
    _feature_stddev, _feature_adx, _feature_cci, _feature_macd,
    _feature_trima, _feature_ema, _wilder_smooth, _feature_tsf,
    _feature_kama, _feature_wma, _feature_dema, _feature_hv,
    _feature_natr, _feature_var, _feature_linearreg,
    _feature_vol_ratio, _feature_amt_ratio,
)
# [新增] 2026-09-14 描述集中表（智能体/人的语义出口；register 内兜底合并）
from .descriptions import DESCRIPTIONS


# ============================================================
# 共享数据类 (原 _common.py)
# ============================================================

@dataclass
class VarSpec:
    """变量规格 — 描述变量名、所属类别和匹配模式。"""
    name: str
    category: str = '自定义'
    is_prefix: bool = False
    description: str = ''


@dataclass
class ParamRange:
    """参数值域约束 — 描述 param_pool 无法覆盖的带范围参数。

    [新增] 2026-10-04 P1-17: ``hard`` 区分两种值域语义（同一字段历史上混用）：
      · **硬域 hard=True** = 函数语义合法域，越界必然无意义 → 注册期包装器与
        解析期字面量闸**报错**（不钳位、不静默 NaN）。典型：ts_quantile 的 p∈[0,1]。
      · **软域 hard=False（默认）** = GP 采样偏好（搜索预算应集中的区域），
        核函数本身支持更大范围 → 仅强制有限性（NaN/inf 拒绝），手写/LLM 越界
        实参合法。典型：cs_winsorize.std、cs_scale.scale、signed_power.exponent
        （旧回归 test_p1_n1_winsorize_positional 钉死 1.5σ 必须可用）。
        日后若认定某软域应升硬域，改这一处声明即可，无需动校验器。
    """
    name: str
    dtype: str = 'float'
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    pool: Optional[List[Any]] = None
    hard: bool = False


# ============================================================
# 共享工具函数 (原 _common.py)
# ============================================================

def _normalize_data_args(data_args: Optional[int],
                         data_vars: Optional[List[str]]) -> int:
    """统一 data_args 默认值推导 (data_vars 优先)"""
    if data_vars is not None:
        return len(data_vars)
    return data_args if data_args is not None else 1


def _count_pool_args(param_pool: Optional[List[Any]]) -> int:
    """param_pool 展开后的参数数"""
    if not param_pool:
        return 0
    first = param_pool[0]
    return len(first) if isinstance(first, tuple) else 1


# ============================================================
# 函数注册表
# ============================================================

@dataclass
class FunctionSpec:
    """函数注册项：实现 + 表达式/GP 元数据。"""
    func: Callable
    category: str
    data_args: int = 1
    param_pool: Optional[List[Any]] = None
    param_ranges: Optional[List[ParamRange]] = None
    data_vars: Optional[List[str]] = None
    description: str = ''
    macro_body: Optional[str] = None  # 非 None 即宏
    # [新增] 2026-10-04 P1-2/P1-17: 参数校验规则（register 期由声明自动生成）：
    #   (n_data, scalar_rules, kw_rules)
    #     n_data       = 数据槽数（校验只看其之后的标量槽）
    #     scalar_rules = ((参数名, 规则tuple), ...)，按声明的标量槽顺序
    #     kw_rules     = {参数名: 规则tuple}
    #   规则tuple 形态（见 _build_call_rules）：
    #     ('window',)                       窗口/周期：有限实数 + 整数 + ≥1
    #     ('finite',)                       仅有限实数（NaN/inf 拒绝）
    #     ('range', lo, hi, pool, hard)     ParamRange：必有限；hard 时边界强制
    #   dsl 解析期字面量闸与注册期运行时包装器共用同一份规则（一份声明、两档表达）。
    call_rules: Optional[tuple] = None

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.func, name)


# ============================================================
# [新增] 2026-10-02 读声明的唯一口径（契约面出口，P2-30 的治本动作）
# ============================================================
# 背景：同一份 FunctionSpec 曾被 9 个解读点各自翻译（astv2升级.md §0.5）。
#   其中 #1 registry（参照实现）、#3 TypeConstraint、#4 gp.tree_gen、
#   #7 mcts.actions 各写了一份「实参布局」推导，漏一处就错一处：
#     P2-30  TypeConstraint 只数 param_pool，漏 param_ranges（双向错）
#     P1-15  MCTS 只读 pool，漏 ranges
#   逐条修会第 6 次复发；把口径提为**契约面公共函数**才是一劳永逸。
#
# 为什么必须上契约面（而不是直接暴露 _infer_params）：
#   constraints.py 属**外部功能层**，按「核心边界」不得反向依赖 ast.v2 内部件
#   （utils/ast/AI.md「核心边界」节）。外部层可以 import **契约面** 名字，
#   不能 import `_infer_params` 这类私有名。故出口必须是公共名。
#
# 口径（与 _infer_params 同源，勿改）：
#   n_data  = len(data_vars) if data_vars is not None else (data_args or 1)
#   n_pool  = len(param_pool[0]) if isinstance(param_pool[0], tuple) else 1
#   n_rngs  = len(param_ranges)
def spec_param_layout(spec) -> Tuple[int, int, int]:
    """从 FunctionSpec 读出实参布局三段计数：`(数据数, 离散配置数, 连续范围数)`。

    [新增] 2026-10-02：**读声明的唯一口径**。GP 生成/变异、约束层校验、
    MCTS 动作空间三处原本各写一份等价推导（P2-30 / P1-15 即由此而来）。

    Args:
        spec: `FunctionSpec`，或任何具备 `data_args` / `data_vars` /
              `param_pool` / `param_ranges` 属性的 spec-like 对象
              （鸭子取，外部层可传自己的 spec）。

    Returns:
        `(n_data, n_pool, n_ranges)` 三元组，均为 int。

    ⚠️ **覆盖边界**（防承诺过满）：本函数返回**计数**，覆盖全部 **arity 类**
       解读点。**不含值域语义** —— 采样/校验某个具体参数该取什么值，仍需读
       `spec.param_ranges` 里的 `ParamRange` 对象（MCTS 的 P1-15 域内采样
       即属此类，不是本函数的职责）。

    >>> spec_param_layout(FUNC_REGISTRY['ts_mean'])
    (1, 1, 0)
    """
    n_data = _normalize_data_args(getattr(spec, 'data_args', None),
                                  getattr(spec, 'data_vars', None))
    n_pool = _count_pool_args(getattr(spec, 'param_pool', None))
    n_ranges = len(getattr(spec, 'param_ranges', None) or ())
    return n_data, n_pool, n_ranges


# ============================================================
# [新增] 2026-10-04 P1-2 / P1-17 —— 从声明自动生成的参数校验
# ============================================================
# 背景（astv2升级.md P1-17「最后一公里」）：
#   声明层早已存在（param_pool / ParamRange），但它只喂 GP 采样；手写 DSL 与
#   LLM 路径可绕过声明给出任意字面量：ts_mean(CLOSE, 0) 静默截断、
#   ts_mean(CLOSE, nan)/ts_mean(CLOSE, inf) 静默整列 NaN、ts_corr 等 20+ 窗口
#   族只 int(d) 不验 d≥1（P2-38①）。旧方案需逐函数手写 _validate_window，
#   漏一个错一个；本文件改为**注册期从声明统一推导规则**，两处共用：
#     · 运行时包装器 _wrap_param_validation —— 覆盖一切入口（含动态数组实参），
#       非法即 ValueError/TypeError（明确报错，不静默算错）；
#     · dsl 解析期字面量闸 —— 对编译期常量在 parse_expression 即拒绝
#       （DSLSecurityError，LLM/手写最早失败点）。
#
# 槽规则从声明推导，不新增 90 份手写配置：
#   · param_pool 标量池（[5,10,20]）        → 该槽 ('window',)（全池探针实测
#                                              所有成员 int≥1）
#   · param_pool 元组池逐槽：全槽位 int      → ('window',)；出现 float 槽
#                                              （expanding_percentile 的概率 p）
#                                              → ('finite',)（无 ParamRange 元数据，
#                                              不编造合法域）
#   · ParamRange                            → ('range', lo, hi, pool, hard)；
#                                              一律查有限性，hard 才查边界
class DSLParamError(ValueError):
    """参数契约违反（窗口非法 / NaN·inf / 硬域越界 / 标量类型错误）。

    继承 ValueError：旧调用方 `except ValueError` 的兜底天然兼容；
    独立子类使 eval_colwise 能**精确区分**「参数契约违反」与「数值数据问题」
    —— 前者在 strict=False 的批量路径也必须上浮（明确报错，不得整列 NaN
    静默淘汰），后者维持吞异常→整列 NaN 的搜索友好策略。
    解析期字面量闸把它转译为 DSLSecurityError（parse 是最早失败点）。
    """


def _build_call_rules(*, data_args: int,
                      param_pool: Optional[List[Any]],
                      param_ranges: Optional[List[ParamRange]],
                      param_names: List[str]) -> tuple:
    """生成 (n_data, scalar_rules, kw_rules)；无标量槽时 scalar_rules 为空。

    param_names 为完整形参名（数据槽 + 标量槽）：宏由 _infer_params 推导，
    原语由签名读取。槽位与名字按声明三段布局对齐（_check_param_arity 已保证
    签名参数数 ≥ 声明数）。
    """
    n_data = data_args
    n_pool = _count_pool_args(param_pool)
    scalar_rules: List[Tuple[str, tuple]] = []

    # ── pool 段：标量池一个槽；元组池按首元长度展开，槽类型取全池成员 ──
    if param_pool:
        first = param_pool[0]
        n_slots = len(first) if isinstance(first, tuple) else 1
        for j in range(n_slots):
            vals = [t[j] if isinstance(t, tuple) else t for t in param_pool]
            all_int = all(isinstance(v, int) and not isinstance(v, bool)
                          for v in vals)
            rule = ('window',) if all_int else ('finite',)
            pname = param_names[n_data + j]
            scalar_rules.append((pname, rule))

    # ── ranges 段 ──
    for k, pr in enumerate(param_ranges or ()):
        pool_t = tuple(pr.pool) if pr.pool else None
        rule = ('range', pr.min_val, pr.max_val, pool_t, bool(pr.hard))
        pname = param_names[n_data + n_pool + k]
        scalar_rules.append((pname, rule))

    kw_rules = {pname: rule for pname, rule in scalar_rules}
    return n_data, tuple(scalar_rules), kw_rules


def _validate_scalar_param(rule: tuple, func_name: str,
                           param_name: str, value: Any) -> None:
    """按规则校验单个标量实参；违规抛 TypeError / ValueError（不静默）。

    校验顺序 = 类型 → 有限性 → 语义域：
      · bool 一律拒绝（True 当窗口 1 属典型误用，GP 采样从不产生 bool 实参）；
      · NaN/±inf 对所有规则拒绝（P2-13 / P2-26：非法参数不得靠下游运算
        静默变成整列 NaN，再被 fitness 当"差因子"淘汰——那是静默算错）；
      · 'window' 额外要求整数等值（20.0 放行、20.5 拒绝，拒绝截断）且 ≥1；
      · 'range' 仅在 hard=True 时强制边界/枚举；软域只做有限性。
    """
    if isinstance(value, bool) or not isinstance(
            value, (int, float, np.integer, np.floating)):
        raise DSLParamError(
            f"参数 '{param_name}' 必须是数值标量（函数: '{func_name}'），"
            f"收到 {type(value).__name__}: {value!r}")
    fv = float(value)
    if not np.isfinite(fv):
        raise DSLParamError(
            f"参数 '{param_name}'={value!r} 非有限实数（NaN/±inf 不允许；"
            f"函数: '{func_name}'）。非法参数不静默通过、不钳位。"
            f"若确需表达'无窗口'请改写表达式，不要传 NaN。")
    kind = rule[0]
    if kind == 'window':
        if fv != int(fv) or fv < 1:
            raise DSLParamError(
                f"窗口/周期参数 '{param_name}'={value!r} 无效（函数: "
                f"'{func_name}'）：必须是 ≥1 的整数；收到非整数或 ≤0。"
                f"历史上 ≤0 会被静默截断、20.5 被静默截成 20，均已拒绝。")
    elif kind == 'range':
        _, lo, hi, pool, hard = rule
        if not hard:
            return  # 软域 = 采样偏好；手写越界（如 winsorize 1.5σ）合法
        if pool is not None and fv not in pool:
            raise DSLParamError(
                f"参数 '{param_name}'={value!r} 不是合法枚举值（函数: "
                f"'{func_name}'）：必须 ∈ {list(pool)}。")
        if (lo is not None and fv < lo) or (hi is not None and fv > hi):
            raise DSLParamError(
                f"参数 '{param_name}'={value!r} 越界（函数: '{func_name}'）："
                f"合法域 [{lo}, {hi}]（闭区间）。")
    # 'finite' 仅有限性，到此即通过


def _wrap_param_validation(func_name: str, func: Callable,
                           call_rules: tuple) -> Callable:
    """注册期包装：调用原语/宏前校验声明的标量槽（P1-17 运行时闸）。

    无标量槽的函数（cs_rank、safe_log 等）原样返回，**零包装开销**。
    只校验落在声明标量槽上的位置实参与具名实参；数据槽（数组）与超出声明
    布局的多余实参不抢话——后者交给 Python 签名自己 TypeError（arity 已在
    解析期/注册期另设闸）。
    """
    n_data, scalar_rules, kw_rules = call_rules
    if not scalar_rules:
        return func
    n_scalar = len(scalar_rules)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        end = min(len(args), n_data + n_scalar)
        for i in range(n_data, end):
            pname, rule = scalar_rules[i - n_data]
            _validate_scalar_param(rule, func_name, pname, args[i])
        for k, v in kwargs.items():
            rule = kw_rules.get(k)
            if rule is not None:
                _validate_scalar_param(rule, func_name, k, v)
        return func(*args, **kwargs)
    return wrapper


FUNC_REGISTRY: Dict[str, FunctionSpec] = {}
FUNC_CATEGORIES: Dict[str, List[str]] = {}
# [删除] 2026-09-30 方案C: _MACRO_NAMESPACE 已随 exec 宏编译方案硬删除。
#   宏体求值经 dsl._eval_node 直查 FUNC_REGISTRY (注册表即唯一真相),
#   不再存在第二个可失同步的命名空间。历史: 2026-07-16 引入 (隔离注销),
#   2026-09-28 P2-N6 修增量同步——该缺陷类已被本删除整类消灭。
# ══════════════════════════════════════════════════════════════════════════
# [重构] 2026-09-14 分类体系: 技术来源分类 → 8 个场景分类 + 1 隔离标记
# ══════════════════════════════════════════════════════════════════════════
# 分类 = **搜索场景**（用户写 category_weights / weights 时说的词），不再是实现来源。
#   标题与一句话说明见下方 CATEGORY_TITLES / CATEGORY_NOTES（**唯一权威**，
#   手册、LLM 语法出口、报错信息一律从这里取，禁止各处再硬编码中文名）。
#
# [历史包袱] 2026-09-14 前为**技术来源**分类（ts_function / ta_function /
#   math_function / cs_function / feature_function / stat_function）：
#     · 旧体系把"实现来源"当分类，与"搜索场景"错位——ta_function 混装
#       趋势/波动/动量/量能四个方向，无法按方向给概率预算；
#     · 配套的"分类权重 = 类整体占比"在类内函数数悬殊时产生反直觉
#       （44 个 ts 与 18 个 math 等权 ⇒ 单函数概率差 2.4 倍）；
#     · 旧名全部失效（未注册分类 = 报错，不静默）。迁移对照：
#         ts_function(44)  → stats 14 | relation 12 | location 9 | trend 4
#                            | momentum 3 | volatility 2
#         ta_function(21)  → trend 9 | volatility 7 | momentum 5
#         math_function(18)→ math 18（不变）   cs_function(6) → cross_section 6（不变）
#         stat_function(1) → diagnostic 1（不变性质）  feature_function(0) → 撤销
#     · [删除] 2026-09-14（A 方案）descriptions.py 的 `BUSINESS_GROUPS`（12 业务族）
#       已**硬删除**：它与新分类 90% 重叠却在 9 个函数上冲突（如 persist 属
#       relation 还是 confirm），留着就是第二套权威。处置 = 单一权威（category）；
#       量能/形态/变换这类"方向预算"改由 `weights=` 自定义组表达（配方见
#       docs/原语手册.md 尾部"方向组配方"）。
VALID_FUNC_CATEGORIES = frozenset([
    'trend', 'momentum', 'volatility', 'location', 'relation',
    'stats', 'math', 'cross_section',
    # [隔离] diagnostic = 诊断层工具（granger_f 因果检验），永不进搜索池：
    #   ① GP 默认池不遍历本类（gp/v51/config._SEARCHABLE_GROUPS）；
    #   ② 范围解析硬黑名单（utils/ast/constraints._NON_SEARCHABLE_CATEGORIES）；
    #   ③ 任何显式白名单含它 → 启动期报错（不静默）。
    #   主用途 = DSL / ICValidator 直接调用（诊断层），不经 GP。
    'diagnostic',
])

# ── 分类元数据（标题 + 一句话说明）────────────────────────────────────────
# [新增] 2026-09-14 A 方案：分类中文名的**唯一来源**。此前中文名散落三处
#   （registry 注释 / descriptions.BUSINESS_GROUP_TITLES / 手册生成脚本），
#   改一处忘一处；现统一在此，供：
#     ① docs/原语手册.md（tmp/gen_primitive_manual.py 生成时读取）
#     ② LLM 语法出口（spec.py 的 _functions_block / grammar_spec_compact）
#     ③ 任何需要"分类名 → 人话"的地方
CATEGORY_TITLES: Dict[str, str] = {
    'trend':         '趋势 / 均线',
    'momentum':      '动量 / 量价',
    'volatility':    '波动 / 风险',
    'location':      '位置 / 极值',
    'relation':      '关系 / 回归',
    'stats':         '统计 / 形态',
    'math':          '数学变换',
    'cross_section': '截面',
    'diagnostic':    '诊断（隔离，不进池）',
}

CATEGORY_NOTES: Dict[str, str] = {
    'trend':         '均线、斜率、趋势拟合',
    'momentum':      '超买超卖、变化率、量价配合',
    'volatility':    '波动率、振幅',
    'location':      '百分位、标准化、极值位置',
    'relation':      '相关、回归、持续性',
    'stats':         '描述统计、形态判定、基础算子',
    'math':          '非线性逐元素变换',
    'cross_section': '截面排名 / 中性化（需 2D 面板）',
    'diagnostic':    'granger_f 因果检验；不可搜索（硬黑名单）',
}

# 启动期自检：分类集合与元数据表必须同步（漏写标题 = 直接报错，不静默降级）
_missing_meta = VALID_FUNC_CATEGORIES - set(CATEGORY_TITLES) - set(CATEGORY_NOTES)
if _missing_meta:
    raise ValueError(
        f"registry: 分类 {sorted(_missing_meta)} 缺少 CATEGORY_TITLES/CATEGORY_NOTES 条目"
        f"（新增分类必须同时补元数据，供手册与 LLM 语法出口使用）")


def get_func_category(name: str) -> str:
    """查询函数所属搜索场景分类（未注册 → 'math'，历史默认值）。

    [历史包袱] 返回 'math' 作为兜底是旧技术分类时代的选择（math 曾是最"无害"
      的类）。新体系下未注册函数本就该报错而非兜底——本函数只用于报告展示，
      消费侧（范围解析）走 VALID_FUNC_CATEGORIES 校验，不会静默。
    """
    spec = FUNC_REGISTRY.get(name.lower())
    return spec.category if spec is not None else 'math'


def _check_param_arity(name: str, func: Callable,
                       data_args: int,
                       param_pool: Optional[List[Any]],
                       param_ranges: Optional[List[ParamRange]]) -> None:
    """校验函数签名与 FunctionSpec 声明的参数数一致性"""
    try:
        sig = inspect.signature(func)
    except (ValueError, TypeError):
        return
    params = list(sig.parameters.values())
    if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
        return
    n_required = sum(1 for p in params if p.default is p.empty)
    n_total = len(params)
    n_declared = data_args + _count_pool_args(param_pool)
    if param_ranges:
        n_declared += len(param_ranges)
    if n_declared < n_required:
        raise ValueError(
            f"register: '{name}' 签名需要 {n_required} 个位置参数, "
            f"但 spec 只声明了 {n_declared} 个. GP 会生成缺参数的调用."
        )
    elif n_declared > n_total:
        raise ValueError(
            f"register: '{name}' 签名只有 {n_total} 个参数, "
            f"但 spec 声明了 {n_declared} 个. GP 会生成多余参数."
        )


def _check_data_vars_used(name: str, func: Callable,
                          data_vars: Optional[List[str]]) -> None:
    """[新增] 2026-10-03 P1-16 档1: 原语侧「声明即契约」—— data_vars 形参必须全被函数体引用。

    P1-16 实例: vol_ratio 声明 data_vars=['CLOSE','VOLUME'] 但函数体零引用
    close ⇒ GP 以为生成了量价因子、实际只有量 ⇒ 结构签名漂移 + 变量闭集剔除
    失真, 且 GP 花预算变异一个不影响输出的槽位。宏路径不适用本守卫（impl 为
    str, 已有 _validate_macro_body 同构校验, 见 test_macro_declared_params_all_used）。

    检查方式 = AST 解析函数体源码（非裸字符串匹配: 注释/docstring 里的形参名
    会被裸匹配误判成「已使用」）。对 lambda 取源码语句中的 Lambda 节点 body。
    无法取源码的调用对象（functools.partial / 内置等）跳过——fail-open:
    守卫不阻断合法热注册; 90 个内置原语全部可检（探针 tmp/probe_p116_data_vars.py
    实测仅 vol_ratio 命中, 已随本修复同步修正）。
    """
    if not data_vars:
        return
    # 形参名取自**函数签名按位置**（data_vars[i] ↔ 第 i 个形参, 与 _infer_params
    #   的 data_vars[i].lower() 推导同构——内置原语两者一致; 热注册函数形参名
    #   可任意, reg test_p116 的 (a,b) 即例, 按位置取真名才覆盖）。
    #   变参签名跳过（对齐 _check_param_arity 立场）; arity 缺口由其兜底。
    try:
        sig = inspect.signature(func)
    except (ValueError, TypeError):
        return
    plist = list(sig.parameters.values())
    if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,
                      inspect.Parameter.VAR_KEYWORD) for p in plist):
        return
    if len(plist) < len(data_vars):
        return
    try:
        # [修复] 2026-10-03: getsource 对嵌套/类内 def 返回带缩进源码,
        #   直接 parse 抛 IndentationError(SyntaxError 子类) → fail-open
        #   漏检 (regression test_p116 抓到)。dedent 后再 parse。
        src = textwrap.dedent(inspect.getsource(func))
        tree = ast.parse(src)
    except (OSError, TypeError, SyntaxError):
        return
    target = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            target = node  # BFS 首个命中 = 最外层 def/lambda
            break
    if target is None:
        return
    body = target.body
    mod = ast.Module(body=body if isinstance(body, list) else [body],
                     type_ignores=[])
    used = set()
    for n in ast.walk(mod):
        if isinstance(n, ast.Name):
            used.add(n.id)
        elif isinstance(n, ast.Attribute):
            used.add(n.attr)
        elif isinstance(n, ast.keyword) and n.arg:
            used.add(n.arg)
    dead = [plist[i].name for i in range(len(data_vars))
            if plist[i].name not in used]
    if dead:
        raise ValueError(
            f"P1-16 声明即契约: 函数 '{name}' 声明了 data_vars={data_vars}, "
            f"但对应形参 {dead} 在函数体源码中零引用（死参数: GP 采到它而输出不变）。"
            f"请同步修正声明与函数签名——删死形参, 不留被静默忽略的后门。"
        )


# ============================================================
# register — 统一注册入口
# ============================================================

def register(name: str, impl, category: str, *,
             data_args: Optional[int] = None,
             param_pool: Optional[List[Any]] = None,
             param_ranges: Optional[List[ParamRange]] = None,
             data_vars: Optional[List[str]] = None,
             description: str = '') -> None:
    """统一注册函数 — impl 为 Callable 是原语, 为 str 是宏

    [重构] 2026-07-16 宏路径对齐原语:
      - data_args 提前规范化 (两条路径一致, 修复 data_vars 在宏路径被忽略的 bug)
      - data_vars 参与宏形参推导 (形参名 = data_vars[i].lower(), 与原语签名同构)
      - _validate_macro_body 替代 _parse_macro_body (线程安全, 不修改全局 _VAR_REGISTRY)
      - _compile_macro 用独立 _MACRO_NAMESPACE (不污染 functions 模块)
        [过时] 2026-09-30 方案C: _MACRO_NAMESPACE 已删除, 宏体经 _eval_node
        直查 FUNC_REGISTRY (见 _compile_macro docstring)
    """
    name_lower = name.lower()

    # [修复] 2026-07-16 统一提前规范化 data_args, 保障宏/原语两条路径一致
    data_args = _normalize_data_args(data_args, data_vars)

    if isinstance(impl, str):
        # 宏路径: str → Callable (构造后与原语无差别)
        params = _infer_params(data_args, param_pool, param_ranges, data_vars)
        _validate_macro_body(impl, params)
        func = _compile_macro(name_lower, params, impl)
        macro_body = impl
    else:
        # 原语路径: Callable 直接用
        func = impl
        macro_body = None
        # [新增] 2026-10-03 P1-16 档1: 声明即契约（原语侧; 宏侧同构校验
        #   见 _validate_macro_body, P1-13 已落地）
        _check_data_vars_used(name_lower, impl, data_vars)

    if category not in VALID_FUNC_CATEGORIES:
        raise ValueError(
            f"无效函数分类 '{category}' (函数 '{name_lower}')。"
            f"有效分类: {sorted(VALID_FUNC_CATEGORIES)}\n"
            f"  [历史包袱] 2026-09-14 分类换代：旧技术分类名 ts_function/"
            f"ta_function/math_function/cs_function/feature_function/stat_function "
            f"已作废，迁移对照见本文件顶部注释。"
        )
    # 统一签名校验 (宏/原语走同一个 _check_param_arity)
    _check_param_arity(name_lower, func, data_args, param_pool, param_ranges)

    # [新增] 2026-10-04 P1-2/P1-17: 从声明生成参数校验规则 + 运行时包装。
    #   形参名：宏取 _infer_params 结果（上方宏分支的 params）；原语读签名。
    #   functools.wraps 透传 __wrapped__，inspect.signature 仍解析到原签名，
    #   _callee_arity / TypeConstraint 对包装无感。
    if macro_body is not None:
        param_names = params
    else:
        try:
            _sig = inspect.signature(func)
            param_names = [p.name for p in _sig.parameters.values()
                           if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                         inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        except (ValueError, TypeError):
            param_names = []
    _n_declared = (data_args + _count_pool_args(param_pool)
                   + len(param_ranges or ()))
    if len(param_names) < _n_declared:
        param_names = list(param_names) + [
            f'arg{i}' for i in range(len(param_names), _n_declared)]
    call_rules = _build_call_rules(
        data_args=data_args, param_pool=param_pool,
        param_ranges=param_ranges, param_names=param_names)
    func = _wrap_param_validation(name_lower, func, call_rules)

    # [新增] 2026-09-14 描述兜底：显式 description 优先；否则查集中表
    #   （descriptions.py：覆盖率 2/90 → 100%，**无需改 90 行 register 调用**）
    desc = description or DESCRIPTIONS.get(name_lower, '')
    FUNC_REGISTRY[name_lower] = FunctionSpec(
        func=func, category=category, data_args=data_args,
        param_pool=param_pool, param_ranges=param_ranges,
        data_vars=data_vars, description=desc,
        macro_body=macro_body, call_rules=call_rules,
    )
    # [修复] 2026-09-28 P2-N4: 覆盖注册先清旧分类——同名函数此前可同时挂在
    #   两个分类下（GP 权重池双名额 = 变相加权；LLM 语法出口重复列出）
    for _names in FUNC_CATEGORIES.values():
        if name_lower in _names:
            _names.remove(name_lower)
    if category not in FUNC_CATEGORIES:
        FUNC_CATEGORIES[category] = []
    if name_lower not in FUNC_CATEGORIES[category]:
        FUNC_CATEGORIES[category].append(name_lower)
    # [删除] 2026-09-30 方案C: 原 P2-N6 的宏命名空间增量同步已随
    #   _MACRO_NAMESPACE 硬删除——宏体经 _eval_node 直查 FUNC_REGISTRY,
    #   热注册/注销对既有宏体天然实时可见, 无同步动作可做。


# ============================================================
# 内置原语注册 (~90 个)
# ============================================================

# ── 时序 (ts_) ──
register('ts_mean', ts_mean, 'stats', param_pool=[5, 10, 20, 60])
register('ts_std', ts_std, 'volatility', param_pool=[10, 20, 60])
# [调整] 2026-07-17 统一 param_pool 覆盖 5/10/20/60 (周/双周/月/季), 缺 60 的补上
register('ts_sum', ts_sum, 'stats', param_pool=[5, 10, 20, 60])
register('ts_max', ts_max, 'location', param_pool=[10, 20, 60])
register('ts_min', ts_min, 'location', param_pool=[10, 20, 60])
register('ts_median', ts_median, 'stats', param_pool=[10, 20, 60])
register('ts_delta', ts_delta, 'momentum', param_pool=[1, 5, 10, 20, 60])
register('ts_delay', ts_delay, 'stats', param_pool=[1, 5, 10, 20, 60])
register('ts_rank', ts_rank, 'location', param_pool=[5, 10, 20, 60])
register('ts_corr', ts_corr, 'relation', data_args=2, param_pool=[10, 20, 60])
register('ts_skew', ts_skew, 'stats', param_pool=[20, 60])
register('ts_kurt', ts_kurt, 'stats', param_pool=[20, 60])
register('ts_argmax', ts_argmax, 'location', param_pool=[10, 20, 60])
register('ts_argmin', ts_argmin, 'location', param_pool=[10, 20, 60])
register('ts_roc', ts_roc, 'momentum', param_pool=[5, 10, 20, 60])
register('ts_cov', ts_cov, 'relation', data_args=2, param_pool=[5, 10, 20, 60])
# [新增] 2026-10-07 已知语义分叉登记（用户授权的冻结层注释补充；v2 冻结不修，
#   正式使用走 v3）：本 lambda 内 `**` 是**裸 numpy 幂**，而手写 DSL
#   `ts_std(x, d) ** 2` 走算子表 Pow（clip(a,±1e6) ** clip(b,±10)，见
#   dsl.BINOP_MAP）—— 大量纲输入（如 AMOUNT，|ts_std| 可达 1.8e11 >> 1e6）
#   下两者结果不同（AI_tez 真实数据实测 maxdiff 3.26e22），违反
#   「具名式 ≡ 手写展开式」契约。属 v2 方案C（2026-09-30）修宏 exec 时
#   定性的「静默算错家族」在 lambda 原语路径的漏网：触发需 |ts_std|>1e6
#   （CLOSE 尺度永不触发，故 44 项回归未暴露）。v3 已将 ts_var 转宏
#   （core TS_VAR_MACRO，展开走 DSL 算子表 = 手写语义），**以 v3 为准**；
#   且 DSL 语义下该特征在未归一化输入上正确地饱和为常数（被 fitness 淘汰），
#   v2 lambda 的大数值反而可能伪装虚假 IC。同族潜伏点见下方 logret。
#   审计全文：ft2 根目录《v2v3完整比较.md》§8.1。
register('ts_var', lambda x, d: ts_std(x, d) ** 2, 'volatility', param_pool=[10, 20, 60])
# [修正] 2026-09-14 分类归属: math → ts（实现含 ts_delay，属时序变换；
#   原归 math 使"math 类=逐元素无状态"的假设失真，也让 category_weights
#   的 math 类意外带上一个需要历史窗口的函数）
# [新增] 2026-10-07 同类潜伏分叉登记（冻结不修，仅知会）：lambda 内 `/` 是
#   裸除法，手写 DSL `log(CLOSE / ts_delay(CLOSE, 1))` 走 _safe_div
#   （|分母|<=1e-10 或 NaN 分母 → NaN；lambda → ±inf）。eval_panel 的
#   inf→NaN 政策在面板路径掩盖，1D evaluate 路径可见（实测确认）。
#   v2/v3 的 logret 逐字节同款（core 物化）⇒ 跨引擎一致，不构成替代障碍；
#   U0 已拍板 logret 保留原语位，故仅登记不处置。同族主案见上方 ts_var。
register('logret', lambda x: safe_log(x / ts_delay(x, 1)), 'momentum')
register('ts_zscore', ts_zscore, 'location', param_pool=[10, 20, 60])
register('ts_autocorr', ts_autocorr, 'relation', param_pool=[(1, 10), (5, 20), (10, 60)])
register('ts_step', ts_step, 'stats', param_pool=[5, 10, 20, 60])
register('ts_hump', ts_hump, 'stats', param_pool=[10, 20, 60])
register('ts_scale', ts_scale, 'location', param_pool=[10, 20, 60])
# [新增] 2026-10-04 P1-17: p∈[0,1] 是**硬域**（分位数定义即概率，越界无语义），
#   hard=True → 字面量解析期 + 运行时双闸拒绝；区别于 std/scale/exponent 软域。
register('ts_quantile', ts_quantile, 'location', param_pool=[5, 10, 20, 60],
         param_ranges=[ParamRange('p', 'float', 0.0, 1.0, hard=True)])
register('ts_av_diff', ts_av_diff, 'location', param_pool=[10, 20, 60])
register('ts_decay_linear', ts_decay_linear, 'stats', param_pool=[5, 10, 20, 60])
register('ts_product', ts_product, 'stats', param_pool=[10, 20, 60])
# ── 双变量回归 reg_ ──
# [调整] 2026-07-17 param_pool [5,10] → [5,10,20,60], 对齐 ts_* 标准窗口
register('reg_slope', lambda y, x, d: regression(y, x, d, 0), 'relation', data_args=2, param_pool=[5, 10, 20, 60])
register('reg_intercept', lambda y, x, d: regression(y, x, d, 1), 'relation', data_args=2, param_pool=[5, 10, 20, 60])
register('reg_resid', lambda y, x, d: regression(y, x, d, 2), 'relation', data_args=2, param_pool=[5, 10, 20, 60])
register('reg_predict', lambda y, x, d: regression(y, x, d, 3), 'relation', data_args=2, param_pool=[5, 10, 20, 60])
register('reg_rsq', lambda y, x, d: regression(y, x, d, 4), 'relation', data_args=2, param_pool=[5, 10, 20, 60])
register('ts_slope', ts_slope, 'trend', param_pool=[10, 20, 60])
register('ts_intercept', ts_intercept, 'trend', param_pool=[10, 20, 60])
register('ts_resid', ts_resid, 'relation', param_pool=[10, 20, 60])
register('ts_predict', ts_predict, 'trend', param_pool=[10, 20, 60])
register('ts_rsq', ts_rsq, 'trend', param_pool=[10, 20, 60])
register('ts_ar_resid', ts_ar_resid, 'relation', param_pool=[3, 5, 10])

# ── 扩张统计 (expanding_) ──
register('expanding_mean', expanding_mean, 'stats', param_pool=[20, 60])
register('expanding_median', expanding_median, 'stats', param_pool=[20, 60])
register('expanding_std', expanding_std, 'stats', param_pool=[20, 60])
register('expanding_percentile', expanding_percentile, 'stats', param_pool=[(0.1, 20), (0.5, 20), (0.9, 20)])

# ── 截面 (cs_) ──
register('cs_rank', cs_rank, 'cross_section')
register('cs_zscore', cs_zscore, 'cross_section')
register('cs_scale', cs_scale, 'cross_section',
         param_ranges=[ParamRange('scale', 'float', 0.5, 2.0)])
register('cs_winsorize', cs_winsorize, 'cross_section',
         param_ranges=[ParamRange('std', 'float', 2.0, 5.0)])
register('cs_quantile', cs_quantile, 'cross_section')
register('cs_normalize', cs_normalize, 'cross_section')

# ── 数学 ──
register('abs', safe_abs, 'math')
register('log', safe_log, 'math')
register('sqrt', safe_sqrt, 'math')
register('sign', safe_sign, 'math')
register('exp', safe_exp, 'math')
register('tanh', safe_tanh, 'math')
register('sigmoid', safe_sigmoid, 'math')
register('relu', safe_relu, 'math')
register('softsign', safe_softsign, 'math')
register('sin', lambda x: np.sin(x), 'math')
register('cos', lambda x: np.cos(x), 'math')
register('gauss', safe_gauss, 'math')
register('p4', safe_p4, 'math')
register('neg', safe_neg, 'math')
register('square_sigmoid', safe_square_sigmoid, 'math')
register('signed_power', signed_power, 'math',
         param_ranges=[ParamRange('exponent', 'float', 0.5, 4.0)])
register('max', safe_max, 'math', data_args=2)
register('min', safe_min, 'math', data_args=2)

# ── 信号 ──
register('persist', persist, 'relation', param_pool=[3, 5, 10])

# ── 特征计算 ──
# [调整] 2026-07-17 TA 函数 param_pool 补齐 60 (季度), 单值池扩展多选项
register('rsi', _feature_rsi, 'momentum', param_pool=[14, 20])
register('atr', _feature_atr, 'volatility', data_args=3, param_pool=[14], data_vars=['HIGH', 'LOW', 'CLOSE'])
register('atr_sma', _feature_atr_sma, 'volatility', data_args=3, param_pool=[14], data_vars=['HIGH', 'LOW', 'CLOSE'])
register('bb_width', _feature_bbwidth, 'volatility', param_pool=[10, 20, 60])
register('stddev', _feature_stddev, 'volatility', param_pool=[10, 20, 60])
register('adx', _feature_adx, 'trend', data_args=3, param_pool=[14, 20], data_vars=['HIGH', 'LOW', 'CLOSE'])
register('cci', _feature_cci, 'momentum', data_args=3, param_pool=[14, 20], data_vars=['HIGH', 'LOW', 'CLOSE'])
register('macd', _feature_macd, 'momentum', param_pool=[(12, 26, 9)])
register('trima', _feature_trima, 'trend', param_pool=[20, 40, 60])
register('ema', _feature_ema, 'trend', param_pool=[5, 10, 20, 60])
# [修正] 2026-09-14 分类归属: feature → ta（消除孤例分类；与同族 talib 平滑函数一致；
#   类中无条目时 VALID_FUNC_CATEGORIES 保留空分类无害）
register('wilder_smooth', _wilder_smooth, 'trend', param_pool=[10, 20, 60])
register('tsf', _feature_tsf, 'trend', param_pool=[10, 20, 60])
register('kama', _feature_kama, 'trend', param_pool=[10, 20, 30])
register('wma', _feature_wma, 'trend', param_pool=[5, 10, 20, 60])
register('dema', _feature_dema, 'trend', param_pool=[10, 20, 60])
register('hv', _feature_hv, 'volatility', param_pool=[20, 60])
register('natr', _feature_natr, 'volatility', data_args=3, param_pool=[5, 14], data_vars=['HIGH', 'LOW', 'CLOSE'])
register('var', _feature_var, 'volatility', param_pool=[10, 20])
register('linearreg', _feature_linearreg, 'trend', param_pool=[10, 20])
# [修复] 2026-10-03 P1-16: 原声明 data_vars=['CLOSE','VOLUME'] 但函数体零引用
#   close —— GP 以为生成量价因子、实际只有量。声明收窄 + 函数签名删 close
#   （functions.py）。生成形态 vol_ratio(CLOSE,VOLUME,s,l) → vol_ratio(VOLUME,s,l),
#   旧 4 实参表达式求值 TypeError 由 fitness 兜底淘汰（明确报错优于静默错位）。
#   ⚠ 版本切点 2026-10-03：新旧表达式结构签名不同, 历史归档对比需分层。
register('vol_ratio', _feature_vol_ratio, 'momentum', param_pool=[(5, 20)], data_vars=['VOLUME'])
register('amt_ratio', _feature_amt_ratio, 'momentum', param_pool=[(5, 20)], data_vars=['AMOUNT'])

# ── 诊断类 (diagnostic — 不进搜索池; 三条封死路径见 VALID_FUNC_CATEGORIES 上方注释) ──
# [新增] 2026-09-14 因果检验原语: 滚动 Granger 因果 F 检验 (方向 x → y)
#   返回 -log10(p) 序列, 越大因果证据越强。
#   参数建议: d=60,p=5 → df2=44;  d=120,p=5 → df2=104;  d=60,p=10 → df2=29。
#   因果族**仅此一个实现** (传递熵/卡尔曼已评估为不实现, 见 ft2优化方案.md §〇.5)。
#   实现细节 / 统计陷阱 / 跨周期用法 见 functions.granger_f 文档字符串。
register('granger_f', granger_f, 'diagnostic',
         data_args=2,
         param_pool=[(60, 5), (120, 5), (60, 10), (120, 10)],
         description='滚动 Granger 因果检验 (x 是否为 y 的因), 返回 -log10(p), '
                     '越大因果证据越强; NaN=冷启动/样本不足')

# ── 旧名别名（已删除，仅留迁移指引）──
# [删除] 2026-09-14 清理 4 个旧名别名，不再 register。
#   原因：① 别名与主名共享同一实现，在 GP 权重池内各占 1 个名额
#          → 同一函数被变相加权（实测 ts_weights 73 项中含 2 组重复名额）；
#        ② 别名不增加任何表达力，只增加调用面与维护面；
#        ③ 别名会让 GP 采出语义等价但名字不同的表达式，污染结构签名去重。
#   影响：FUNC_REGISTRY 条目 94 → 90；ts_function 46 → 43；math_function 20 → 19。
#   迁移指引（旧脚本若报"未注册函数"按此改名）：
#     ts_resi                → ts_resid    （原为同一 func 对象的第二个名字）
#     ts_rsquare             → ts_rsq      （同上）
#     ts_regression_residual → reg_resid   （y~x 残差，等价 regression(y, x, d, 2)）
#     ts_logret              → logret      （实现逐字相同: safe_log(x / ts_delay(x, 1))）
# 处置方式：硬删除（不做运行时别名解析）——保留任何解析路径都会让"减少调用面"
#   的目标落空；如需兼容，请在调用侧改表达式，而不是在此处留后门。


# ============================================================
# 内置宏注册
# ============================================================

_BUILTIN_MACROS_REGISTERED = False


def _register_builtin_macros() -> None:
    """注册内置宏定义 (延迟调用, 避免循环导入)"""
    global _BUILTIN_MACROS_REGISTERED
    if _BUILTIN_MACROS_REGISTERED:
        return
    _BUILTIN_MACROS_REGISTERED = True

    # ── 风险指标 ──
    register('beta', 'ts_cov(x, y, d) / (ts_std(y, d) ** 2)', 'relation',
             data_args=2, param_pool=[20, 60],
             description='Beta系数: Cov(资产,市场) / Var(市场)')


# ============================================================
# [删除] 2026-09-30 方案C: 「宏编译命名空间」整段移除
#   (_MACRO_NAMESPACE / _get_macro_namespace, 2026-07-16 引入)。
#   旧方案把宏体 exec 成独立命名空间里的 Python 函数, 需要复制 FUNC_REGISTRY
#   快照 + P2-N6 增量同步 + 线程安全阶段约定三件套来维持一致性, 且
#   `_MACRO_NAMESPACE['np'] = np` 注入与宏体校验 (禁止 ast.Attribute) 自相
#   矛盾——宏体永远写不了 np.where, 该注入不可达 (死代码)。方案C 下宏体经
#   dsl._eval_node 直查 FUNC_REGISTRY: 注册表即唯一真相, 三件套连同注入
#   整类消失。
# ============================================================


# ============================================================
# 宏构造工具 (主体同文件; dsl 的延迟导入见函数内, 避免循环)
# ============================================================

_MACRO_NAME_RE = re.compile(r'^[a-z][a-z0-9_]*$')


def _infer_params(data_args: Optional[int],
                  param_pool: Optional[List],
                  param_ranges: Optional[List[ParamRange]],
                  data_vars: Optional[List[str]] = None) -> List[str]:
    """推导宏的形参名 (对齐原语函数签名风格: snake_case)

    优先级:
      data_vars[i].lower()  → 语义形参名 (如 high/low/close, 与 _feature_atr 同构)
      x/y/z/x4/...          → 自动推导 (无 data_vars 时)
      d/d2/d3/...           → 窗口参数
      ParamRange.name       → 范围参数 (原样)

    [重构] 2026-07-16 接受 data_vars, 形参名与原语函数签名对齐
    """
    da = _normalize_data_args(data_args, data_vars)
    params = []
    for i in range(da):
        if data_vars and i < len(data_vars):
            params.append(data_vars[i].lower())  # HIGH → high
        elif i < 3:
            params.append(['x', 'y', 'z'][i])
        else:
            params.append(f'x{i+1}')
    n_pool = _count_pool_args(param_pool)
    for i in range(n_pool):
        params.append('d' if i == 0 else f'd{i+1}')
    if param_ranges:
        for pr in param_ranges:
            params.append(pr.name)
    return params


def _callee_arity(spec: FunctionSpec):
    """被调原语/宏的 (最少, 至多) 位置实参个数; 变参签名返回 None (不校验)。

    [新增] 2026-09-30 方案C: 宏体调用 arity 注册期前置校验的支撑。
    宏 callee 的参数全为必选 (与 exec 时代具名签名一致), 个数由
    _infer_params 从 spec 声明推导; 原语 callee 读函数签名。
    """
    if spec.macro_body is not None:
        n = len(_infer_params(spec.data_args, spec.param_pool,
                              spec.param_ranges, spec.data_vars))
        return n, n
    try:
        sig = inspect.signature(spec.func)
    except (ValueError, TypeError):
        return None
    plist = list(sig.parameters.values())
    if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,
                      inspect.Parameter.VAR_KEYWORD) for p in plist):
        return None
    n_required = sum(1 for p in plist if p.default is inspect.Parameter.empty)
    return n_required, len(plist)


# [删除] 2026-10-04 P1-2: _check_macro_call_arity 已硬删除。
#   迁移指引：唯一调用点（_validate_macro_body 的 Call 分支）改调
#   dsl._check_call_contract(node, spec) —— 同一 arity 口径（_callee_arity）
#   外加字面量值域闸，DSL 解析与宏注册两入口共用一份实现（一个语义一个名字）。
#   _callee_arity 保留（_check_call_contract 经它读 arity）。


def _validate_macro_body(body: str, params: List[str]) -> None:
    """校验宏体 (线程安全, 不修改全局 _VAR_REGISTRY)

    校验规则:
      1. Python 语法 (ast.parse mode='eval')
      2. AST 安全白名单 (复用 dsl 的节点校验, 跳过变量名校验)
      3. 函数调用必须在 FUNC_REGISTRY
      4. 变量引用必须 ⊆ params (形参) 或 SAFE_CONSTANTS
      5. [新增] 2026-09-30 方案C: 函数调用实参个数与被调者签名一致
         (_check_macro_call_arity, 缺参/多参注册期拦截)
      6. [新增] 2026-10-02 P1-13: 反向校验 —— params 必须 ⊆ 宏体引用的名字
         (声明即契约, 杜绝 param_pool/param_ranges 里的死参数)

    与原语的区别:
      原语函数体是 Python 代码, 形参由函数签名决定, 自由变量是 import 的名字。
      宏体是 DSL 表达式, 所有变量必须是形参 (不能引用数据变量或全局名)。
      这保证宏的"参数-体"契约与原语一致: 调用方传入的实参唯一决定宏体行为。

    [重构] 2026-07-16 替代 _parse_macro_body, 线程安全:
      - 不再临时修改全局 _VAR_REGISTRY (消除竞态)
      - 不再调用 _sync_var_backward_compat() (避免重复全表重建)
      - 变量校验改为局部 param_set 查询
    """
    from .dsl import (FORBIDDEN_NODE_TYPES, ALLOWED_NODE_TYPES,
                      DSLSecurityError, DSLSyntaxError, _check_call_contract)

    try:
        tree = ast.parse(body, mode='eval')
    except SyntaxError as e:
        raise DSLSyntaxError(
            f"宏体语法错误: {e.msg} (行{e.lineno}, 列{e.offset})"
        )

    param_set = {p.lower() for p in params}

    def _check(node):
        # 节点白名单/黑名单 (复用 dsl 的常量)
        for fb in FORBIDDEN_NODE_TYPES:
            if isinstance(node, fb):
                raise DSLSecurityError(
                    f"宏体禁止节点: {type(node).__name__}。"
                    f"只允许数学表达式和函数调用。"
                )
        if not any(isinstance(node, a) for a in ALLOWED_NODE_TYPES):
            raise DSLSecurityError(
                f"宏体不允许节点: {type(node).__name__}"
            )

        # 函数调用校验
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id not in FUNC_REGISTRY:
                    raise DSLSecurityError(
                        f"宏体引用未注册函数: '{node.func.id}'。"
                        f"可用: {sorted(FUNC_REGISTRY.keys())}"
                    )
                # [新增] 2026-09-30 方案C: arity 校验（缺参/多参注册期拦截）
                # [调整] 2026-10-04 P1-2: 改用与 DSL 解析期同一道闸
                #   （_check_call_contract = arity + 字面量值域），原
                #   _check_macro_call_arity 单一 arity 实现已硬删除（一个语义一个名字）
                _check_call_contract(node, FUNC_REGISTRY[node.func.id])
            else:
                raise DSLSecurityError("宏体只允许直接函数调用")

        # 变量引用校验: 必须是形参或安全常量
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
            if name in SAFE_CONSTANTS:
                return  # True/False/None/pi/e
            if name.lower() in FUNC_REGISTRY:
                return  # 函数名出现在 Name 节点 (罕见, 放行)
            if name.lower() not in param_set:
                raise DSLSecurityError(
                    f"宏体引用未声明变量 '{name}'。"
                    f"声明的形参: {sorted(param_set)}。"
                    f"宏体只能引用形参, 不能引用数据变量 (由调用方传入)。"
                )

        for child in ast.iter_child_nodes(node):
            _check(child)

    _check(tree.body)

    # [修复] 2026-10-02 P1-13: 反向校验 —— 声明即契约。
    #   上述 _check 是**单向**的: 只验「引用的名字 ⊆ 声明的形参」, 不验反向。
    #   于是宏体删掉一个形参却忘删 param_pool/param_ranges 时, 注册照常放行,
    #   该参数变成**死参数**: GP 花权重采出它, 输出逐位不变 —— 实测
    #   register_macro(..., 'ts_zscore(x)', data_args=1, param_pool=[20,60])
    #   后 (HIGH,20) 与 (HIGH,60) 输出逐位一致, 宏甚至被选为自身子树目标,
    #   形成与参数完全无关的死搜索路径。这是搜索主线上真实生效的缺陷。
    #
    #   宏侧可静态判定 (body 就是本文件能看到的 AST); 原语侧函数体是 Python
    #   代码, 判定"形参未使用"需字节码分析 (co_varnames 只给形参名,
    #   co_names 只给全局名), 成本远超收益 —— 故**只对宏设卡**, 原语侧
    #   记为已知限制 (utils/ast/v2/AI.md 宏系统章节 —— [调整] 2026-10-06 手册回迁)。
    #   收集必须排除 Call.func: ast.walk 会把函数名一并算作 Name,
    #   但函数名不在 param_set 里, 集合差天然滤除, 无需特判。
    used = {
        n.id.lower()
        for n in ast.walk(tree.body)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }
    unused = sorted(param_set - used)
    if unused:
        raise DSLSecurityError(
            f"宏体声明了未被引用的形参: {unused}。"
            f"声明即契约: param_pool / param_ranges 的每个形参都必须在宏体出现"
            f"(死参数会让搜索侧采出不影响输出的值)。"
            f"→ 从注册参数中删除它, 或在宏体中使用它。"
        )


def _compile_macro(name: str, params: List[str], body: str) -> Callable:
    """把宏体构造为可调用对象 (方案 C: 复用 dsl._eval_node 内核, 不再 exec)

    [重构] 2026-09-30 方案C (替换 2026-07-16 的 exec 编译方案):
      - 旧方案把宏体 f-string 成 `def name(params): return <体>` 后 exec 进
        _MACRO_NAMESPACE, 宏体运算符 (/ ** and or) 走 numpy 裸语义, 与 DSL
        求值层的 _safe_div / Pow-clip / 逐元素 min-max 语义分叉 (实测:
        beta 在分母 ts_std≈0 时输出 ±inf 伪装有效值参与下游排名, 而等价
        DSL 表达式为 NaN —— 即"静默算错"家族)。
      - 新方案: 注册期 parse 宏体 + 形参改名 (_mp_ 前缀, 纵深防御——绑定
        字典与外部数据变量/SAFE_CONSTANTS 完全隔离, 不经 _eval_node 的
        大小写容错路径), 求值期复用 dsl._eval_node 解释。宏体与 DSL
        求值层**同一份算子实现**: 语义演进自动继承, 无 exec, 报错上下文
        与手写表达式一致。
      - 宏调用宏: 宏体内 Call 经 _eval_node 查 FUNC_REGISTRY (注册名小写),
        注册表即真相, 无第二命名空间可失同步 (P2-N6 缺陷类整类消灭)。
      - 实测 (tmp/macro_dc_compare_20260930.py): 与手写等价表达式位级一致
        (正常 + 退化数据 + 两层宏), 单宏解释开销 +9% (71 vs 65 µs, T=1200,
        numba 原语占大头), 宏稀用时无感。
    """
    if not _MACRO_NAME_RE.match(name):
        raise ValueError(
            f"宏名 '{name}' 不合法, 必须是 snake_case "
            f"(小写字母开头, 仅含 a-z0-9_)"
        )
    from .dsl import _eval_node   # 延迟导入 (dsl ← registry 单向依赖)
    tree = ast.parse(body, mode='eval')
    param_set = {p.lower() for p in params}

    class _RenameParams(ast.NodeTransformer):
        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load) and node.id.lower() in param_set:
                return ast.copy_location(
                    ast.Name(id=f'_mp_{node.id.lower()}', ctx=node.ctx), node)
            return node

    tree = _RenameParams().visit(tree)
    body_node = tree.body
    keys = tuple(f'_mp_{p.lower()}' for p in params)

    # [修复] 2026-10-02 P1-13: 给宏装 Python 签名, 让调用契约与原语同构。
    #   旧 macro_func(*vals) 是无签名闭包, 实参绑定无人负责, 三宗罪:
    #     ① 多余实参被 dict(zip(keys, vals)) **静默截断** —— 写错 arity
    #        却不报错, 表达式照常进回测与搜索 (静默算错);
    #     ② 缺参时 zip 少一项 → _eval_node 查不到 '_mp_d' → 报错泄露
    #        内部绑定前缀, 消费端无法定位;
    #     ③ 关键字实参无处安放 → TypeError: unexpected keyword 'x',
    #        而语法出口 spec.py:451 明写 "func(arg1, arg2, kw=val)", LLM
    #        看得见宏名 + 看得见 kw=val, 写了必炸。
    #   改由 inspect.Signature 承担绑定: 报错形态 = Python 自己的绑定规则,
    #   与原语 func(*args) 完全同源 (宏/原语本就该不可区分)。顺带修好
    #   "消费方内省 spec.func 签名退化" —— 宏此前拿不到任何形参名。
    #
    #   热路径守卫: GP/MCTS 按 spec 布局生成的调用是精确 arity 的位置调用,
    #   不进 bind 分支, 相对改前零开销。签名绑定本身约 5-10 µs, 而一次
    #   宏求值约 63 µs —— 不加守卫会引入 >10% 的回退, 故必须判 len。
    n_params = len(params)
    sig = inspect.Signature([
        inspect.Parameter(p, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        for p in (p_.lower() for p_ in params)   # 与 keys 的 lower() 口径一致
    ])

    def macro_func(*vals, **kwargs):
        if kwargs or len(vals) != n_params:
            # 违规路径: 交回 Python 绑定, 产出与原语同形态的 TypeError
            vals = sig.bind(*vals, **kwargs).args
        return _eval_node(body_node, dict(zip(keys, vals)))

    macro_func.__name__ = name
    param_list = ', '.join(params)
    macro_func.__doc__ = f"宏: {name}({param_list}) = {body}"
    # 消费方 (约束层 / 调试 / 文档生成) 内省时能拿到具名形参
    macro_func.__signature__ = sig
    return macro_func


# ============================================================
# 宏查询/注销
# ============================================================

def is_macro(name: str) -> bool:
    """判断函数是否为宏 (macro_body is not None)"""
    spec = FUNC_REGISTRY.get(name.lower())
    return spec is not None and spec.macro_body is not None


def list_macros() -> Dict[str, FunctionSpec]:
    """列出所有已注册的宏"""
    return {k: v for k, v in FUNC_REGISTRY.items() if v.macro_body is not None}


def macro_to_str(name: str) -> str:
    """返回宏定义的人类可读字符串"""
    name_lower = name.lower()
    spec = FUNC_REGISTRY.get(name_lower)
    if spec is None or spec.macro_body is None:
        raise KeyError(f"'{name}' 不是宏")
    # [修复] 2026-07-16 传入 data_vars, 形参名与编译时一致
    params = _infer_params(spec.data_args, spec.param_pool, spec.param_ranges,
                           spec.data_vars)
    return f"{name_lower}({', '.join(params)}) = {spec.macro_body}"


def unregister_macro(name: str) -> bool:
    """注销宏定义, 返回是否成功。

    [更新] 2026-09-30 方案C: 原 _MACRO_NAMESPACE 清理动作随命名空间删除——
      FUNC_REGISTRY 即唯一注册真相, unregister_function 已覆盖全部清理。
    """
    name_lower = name.lower()
    spec = FUNC_REGISTRY.get(name_lower)
    if spec is None or spec.macro_body is None:
        return False
    unregister_function(name_lower)
    return True


# ============================================================
# 变量注册
# ============================================================

SAFE_CONSTANTS = {'True': 1.0, 'False': 0.0, 'None': 0.0, 'pi': np.pi, 'e': np.e}

_VAR_REGISTRY: Dict[str, VarSpec] = {
    'OPEN':    VarSpec('OPEN', '原始OHLCV', description='开盘价'),
    'HIGH':    VarSpec('HIGH', '原始OHLCV', description='最高价'),
    'LOW':     VarSpec('LOW', '原始OHLCV', description='最低价'),
    'CLOSE':   VarSpec('CLOSE', '原始OHLCV', description='收盘价'),
    'VOLUME':  VarSpec('VOLUME', '原始OHLCV', description='成交量'),
    'AMOUNT':  VarSpec('AMOUNT', '原始OHLCV', description='成交额'),
    'VWAP':    VarSpec('VWAP', '原始OHLCV', description='均价 (WQ065)'),
    'RETURNS': VarSpec('RETURNS', '原始OHLCV', description='收益率'),
    'REL':   VarSpec('REL', '相对基准', is_prefix=True, description='REL_CLOSE/REL_AMOUNT/REL_VOLUME'),
    'BENCH': VarSpec('BENCH', '相对基准', is_prefix=True, description='BENCH_CLOSE/BENCH_RETURNS'),
    'SHARE': VarSpec('SHARE', '市场份额', description='跨品种成交额占比'),
    'DOWNSIDE_VOL': VarSpec('DOWNSIDE_VOL', '下行风险', description='下行标准差'),
    'PE_TTM_INDEX':  VarSpec('PE_TTM_INDEX', '基本面', description='滚动市盈率'),
    'PB_MRQ':        VarSpec('PB_MRQ', '基本面', description='市净率'),
    'TURNOVERRATIO': VarSpec('TURNOVERRATIO', '基本面', description='换手率'),
    'TOTALCAPITAL':  VarSpec('TOTALCAPITAL', '基本面', description='总市值'),
    'ATR':    VarSpec('ATR', '波动率'),
    'STDDEV': VarSpec('STDDEV', '波动率'),
    'HV':     VarSpec('HV', '波动率'),
    'NATR':   VarSpec('NATR', '波动率'),
    'BBWIDTH': VarSpec('BBWIDTH', '通道指标'),
    'TRIMA': VarSpec('TRIMA', '趋势指标'), 'SMA': VarSpec('SMA', '趋势指标'),
    'MA':    VarSpec('MA', '趋势指标'), 'EMA': VarSpec('EMA', '趋势指标'),
    'TSF':   VarSpec('TSF', '趋势指标'), 'WMA': VarSpec('WMA', '趋势指标'),
    'DEMA':  VarSpec('DEMA', '趋势指标'), 'KAMA': VarSpec('KAMA', '趋势指标'),
    'ADX':   VarSpec('ADX', '趋势指标'),
    'RSI':   VarSpec('RSI', '动量指标'), 'CCI': VarSpec('CCI', '动量指标'),
    'MACD':  VarSpec('MACD', '动量指标'), 'MFI': VarSpec('MFI', '动量指标'),
    'ULTOSC': VarSpec('ULTOSC', '动量指标'), 'ROC': VarSpec('ROC', '动量指标'),
    'LINEARREG': VarSpec('LINEARREG', '统计指标'),
    'VAR':   VarSpec('VAR', '统计指标'), 'CORREL': VarSpec('CORREL', '统计指标'),
    'VOL_RATIO': VarSpec('VOL_RATIO', '量价指标'), 'VOL_CHG': VarSpec('VOL_CHG', '量价指标'),
    'OBV':   VarSpec('OBV', '量价指标'), 'UP_RATIO': VarSpec('UP_RATIO', '量价指标'),
    'AVGPRICE': VarSpec('AVGPRICE', '价格水平'), 'WCLPRICE': VarSpec('WCLPRICE', '价格水平'),
    'SECTOR_UP': VarSpec('SECTOR_UP', '市场宽度'), 'SECTOR_MOM': VarSpec('SECTOR_MOM', '市场宽度'),
    'SECTOR_AD': VarSpec('SECTOR_AD', '市场宽度'),
    'BREADTH_S': VarSpec('BREADTH_S', '市场宽度'), 'BREADTH_M': VarSpec('BREADTH_M', '市场宽度'),
    'BREADTH_L': VarSpec('BREADTH_L', '市场宽度'), 'BREADTH_AMT': VarSpec('BREADTH_AMT', '市场宽度'),
    'DISP':   VarSpec('DISP', '市场结构'), 'ROTSPD': VarSpec('ROTSPD', '市场结构'),
    'NHL':    VarSpec('NHL', '市场结构'), 'SKEW': VarSpec('SKEW', '市场结构'),
    'IND_CORR': VarSpec('IND_CORR', '市场结构'),
    'VMED':   VarSpec('VMED', '资金结构'), 'VDISP': VarSpec('VDISP', '资金结构'),
    'VSKEW':  VarSpec('VSKEW', '资金结构'),
    'TAILUP': VarSpec('TAILUP', '尾部风险'), 'TAILDOWN': VarSpec('TAILDOWN', '尾部风险'),
    'TAILNET': VarSpec('TAILNET', '尾部风险'),
}

VALID_VAR_PREFIXES: List[str] = list(_VAR_REGISTRY.keys())
VAR_CATEGORIES: Dict[str, list] = {}
for _spec in _VAR_REGISTRY.values():
    VAR_CATEGORIES.setdefault(_spec.category, []).append(_spec.name)


def get_var_category(name: str) -> str:
    """查询变量所属分类"""
    upper = name.upper()
    spec = _VAR_REGISTRY.get(upper)
    if spec is not None:
        return spec.category
    for spec in _VAR_REGISTRY.values():
        if spec.is_prefix and upper.startswith(spec.name + '_'):
            return spec.category
    return '自定义'


def is_valid_variable(name: str) -> bool:
    """检查变量名是否合法（匹配已注册变量）"""
    upper = name.upper()
    if upper in _VAR_REGISTRY:
        return True
    for spec in _VAR_REGISTRY.values():
        if spec.is_prefix and upper.startswith(spec.name + '_'):
            rest = upper[len(spec.name) + 1:]
            if rest and all(c.isascii() and (c.isalnum() or c == '_') for c in rest):
                return True
    return False


def register_variable(name: str, category: str = '自定义',
                      is_prefix: bool = False,
                      description: str = '') -> None:
    """临时注册自定义变量到表达式引擎。"""
    upper = name.upper()
    if upper not in _VAR_REGISTRY:
        _VAR_REGISTRY[upper] = VarSpec(upper, category=category, is_prefix=is_prefix, description=description)
        _sync_var_backward_compat()


def unregister_variable(name: str) -> bool:
    """注销自定义变量，返回是否成功。"""
    upper = name.upper()
    if upper in _VAR_REGISTRY:
        del _VAR_REGISTRY[upper]
        _sync_var_backward_compat()
        return True
    return False


def _sync_var_backward_compat():
    """同步 VALID_VAR_PREFIXES 和 VAR_CATEGORIES 与 _VAR_REGISTRY 一致"""
    global VALID_VAR_PREFIXES, VAR_CATEGORIES
    VALID_VAR_PREFIXES = list(_VAR_REGISTRY.keys())
    cats = {}
    for spec in _VAR_REGISTRY.values():
        cats.setdefault(spec.category, []).append(spec.name)
    VAR_CATEGORIES = cats


# ============================================================
# 用户便捷注册 API (覆盖警告)
# ============================================================

def register_function(
    name: str,
    func: Callable,
    category: str = 'math',   # 逐元素变换——自定义函数最常见的形态
    data_args: Optional[int] = None,
    param_pool: Optional[List[Any]] = None,
    param_ranges: Optional[List[ParamRange]] = None,
    data_vars: Optional[List[str]] = None,
    description: str = '',
) -> None:
    """临时注册自定义函数到表达式引擎 (覆盖时警告)

    category 须为 8 个场景分类之一（trend/momentum/volatility/location/
    relation/stats/math/cross_section；'diagnostic' 注册后会进隔离不进池）。
    缺省 'math'（逐元素变换——自定义函数最常见的形态）。
    """
    name_lower = name.lower()
    if name_lower in FUNC_REGISTRY:
        import warnings
        warnings.warn(
            f"register_function: '{name}' 已存在，将被覆盖。"
            f"原函数: {FUNC_REGISTRY[name_lower].__name__}"
        )
    register(name_lower, func, category, data_args=data_args,
             param_pool=param_pool, param_ranges=param_ranges,
             data_vars=data_vars, description=description)


def register_macro(
    name: str,
    body: str,
    category: str = 'math',   # 逐元素变换——自定义函数/宏最常见的形态
    data_args: Optional[int] = None,
    param_pool: Optional[List[Any]] = None,
    param_ranges: Optional[List[ParamRange]] = None,
    data_vars: Optional[List[str]] = None,
    description: str = '',
) -> None:
    """临时注册宏函数 (DSL 短语封装, 覆盖时警告)；category 同 register_function。"""
    name_lower = name.lower()
    if name_lower in FUNC_REGISTRY:
        import warnings
        warnings.warn(
            f"register_macro: '{name}' 已存在，将被覆盖。"
            f"原函数: {FUNC_REGISTRY[name_lower].__name__}"
        )
    register(name_lower, body, category, data_args=data_args,
             param_pool=param_pool, param_ranges=param_ranges,
             data_vars=data_vars, description=description)


def unregister_function(name: str) -> bool:
    """注销自定义函数，返回是否成功。

    [修复] 2026-09-28 P2-N4: 清理全部分类（原 break 只清一个, 覆盖注册过的
      函数会留幽灵条目, LLM 语法出口会列出已注销函数 → LLM 生成即被 parse 拒绝）
    [更新] 2026-09-30 方案C: 原 P2-N6 的宏命名空间同步清理已随
      _MACRO_NAMESPACE 删除——FUNC_REGISTRY.pop 即完成全部注销。
    """
    name_lower = name.lower()
    removed = FUNC_REGISTRY.pop(name_lower, None) is not None
    if removed:
        for cat_names in FUNC_CATEGORIES.values():
            if name_lower in cat_names:
                cat_names.remove(name_lower)
    return removed