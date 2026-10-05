"""
utils/ast/v2/dsl.py — 语法层（定义"能写什么" + 1D 求值底层）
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
    [1] dsl         ★ 语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry      注册：FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
      ▼
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions  描述表：register 时兜底合并

=============================================================================
【一】架构结构 —— 第 [1] 层：语法
  结构位置    求值链上**唯一做求值**的一层：把 AST 变成数组
  上游依赖  registry（FUNC_REGISTRY 校验函数名 · is_valid_variable 校验变量名）
  下游被依赖  runtime（唯一调用方之一）· resolver（复用 evaluate/eval_colwise/
              _eval_call_args）· spec（复用 parse + 结构自省）
  同层分工    无（本层唯一文件）；求值上游是 [3] resolver，本层不感知 cs_ 语义
  本层职责    定义"能写什么"（安全白/黑名单 + 复杂度上限）+ "怎么算"（1D/2D）
  边界与注意
    · [新增] 2026-10-04 P1-2/P1-17 已落地：parse 期 _check_call_contract 统一
      arity 闸 + 字面量值域闸（窗口≥1 整数 / NaN·inf 拒绝 / ParamRange 硬域）；
      非常量实参由 registry 注册期包装器在求值期兜底（DSLParamError）。
      规则从 FunctionSpec 声明自动生成，规则定义见 registry._build_call_rules。
    · strict=False 时**数据类**列内异常被吞成 NaN（批量搜索设计，靠 fitness 兜底
      淘汰）；但**契约类**异常（DSLParamError/DSLSecurityError/TypeError/
      AttributeError）两种模式一律上浮——写错表达式必须明确报错，不得静默 NaN
    · inf 政策分层：eval_colwise 会 inf→NaN，直调 evaluate 不转（P2-28 待拍板）

=============================================================================
【二】函数结构关系 —— 1 个解析入口 + 1 个求值内核 + 2 条面板通路 + 工具
  ① 解析与校验（消费方拿到的 AST 从这里来）
     parse_expression(str, max_depth, max_nodes)         L385 ← 公开入口
          ├─ ast.parse(mode='eval')          语法错 → DSLSyntaxError
          ├─ _check_node_safety(body)        L324 递归逐节点：
          │     · 黑名单 FORBIDDEN（import/exec/lambda/循环…）
          │     · 白名单 ALLOWED（BinOp/Compare/Call/Name…）
          │     · Call → _check_call_contract(node, spec)  L270 ★2026-10-04
          │           arity 闸：复用 _reg._callee_arity，缺/多实参拒
          │           + 字面量值域闸：标量槽过 _reg._validate_scalar_param
          │           （宏注册期复用同一函数 → 宏与原语一道闸）
          │     · Name ∈ SAFE_CONSTANTS 或 is_valid_variable()
          │       违规 → DSLSecurityError
          └─ _check_complexity(body, 30, 500)  L370 深度/节点数上限（防深树）
     _static_numeric(node)               L252 字面量识别：int/float 常量 +
          一层 ±UnaryOp（拦得住 signed_power(x,-1)）；其余返回 None
          （子树实参静态不可知 → 交运行时包装器，不猜测不静默放行）

  ② 求值内核（1D）—— evaluate/_eval_node
     evaluate(tree, data)                        L452 ← 单品种 1D 公开底层
          └─ _eval_node(tree.body, data)         L469 按节点类型递归分发：
               Name/Constant → data 取值
               BinOp    → 算子表 + _safe_div L194 / _safe_mod L206
                           （除零、NaN 分母 → NaN，不抛异常也不出 inf）
               Compare  → 算子表（只支持单一比较）
               BoolOp   → and=np.minimum / or=np.maximum（NaN 传播）
               IfExp    → np.where(cond>0, a, b)
               Call     → func = FUNC_REGISTRY[name]
                          args, kwargs = _eval_call_args(node, data)
                          return func(*args, **kwargs)  ← 唯一调用原语处
                          （注册期包装器在此拦非法参数 → DSLParamError）
          _eval_call_args(node, data, skip=0)     L434 逐实参 _eval_node +
               _unwrap_scalar L420（标量数组→int/float；NaN/inf 前置守卫，
               以 float 下放参数闸裁决，不再先炸 int(nan)）
               ⚠ skip=1 供 resolver 的 cs_* 派发复用（首参已单独按 2D 求值）

  ③ 面板通路（2D）—— eval_colwise / cross_sectional_rank
     eval_colwise(tree, data, T, N, strict)      L644 逐列 evaluate
          └─ 每列 try evaluate(该列 1D)
             except 契约类（DSLParamError/DSLSecurityError/TypeError/
               AttributeError）→ 两种 strict 模式一律上浮 ★2026-10-04
             except 其余 → strict ? RuntimeError(带列号) : 整列 NaN
     cross_sectional_rank(vals)                  L698 → _cs_rank_core（唯一口径）

  ④ 辅助工具（不求值）
     normalize_data_keys L104（键全大写 + 值转 float，WQ101）· get_variables L571
     （变量名列表，函数名按调用位置排除）· get_functions L596 · validate_expression
     L605（LLM 前置校验）· ast_depth L720 / ast_node_count L732 / walk_nodes L743
     （结构自省）· 错误类 DSLSecurityError L243 / DSLSyntaxError L247
=============================================================================

[重构] 2026-06-22 从 signals/v4 提取到 utils/ast 公共层
"""
import ast
import operator
import numpy as np
from typing import Dict, Any, Union

# [修复] 2026-09-29 P3-N12: VALID_VAR_PREFIXES 改为经模块属性访问。
#   registry.register_variable/_sync_var_backward_compat 会 global 重绑该列表,
#   值导入 (from ... import) 持有旧对象 → 热注册变量后本模块报错信息里的前缀表过期。
from . import registry as _reg
from .registry import (
    FUNC_REGISTRY, SAFE_CONSTANTS, is_valid_variable, DSLParamError,
)

# ============================================================
# 数据键规范化 — 应用端统一入口 (ALL_CAPS 约定)
# [新增] 2026-06-22 全大写规范化, 对齐 WQ101 行业标准
# ============================================================

def normalize_data_keys(data: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """[新增] 2026-06-22 规范化数据键名, 统一大小写

    规则:
      1. 所有键统一转为大写 (ALL_CAPS 约定, 对齐 WQ/聚宽 等行业标准)
      2. 所有值转为 float ndarray
      3. 冲突处理: 同名键 (如同时有 close 和 CLOSE) 后者覆盖前者

    业内规范:
      WorldQuant (WQ101/GT191)、聚宽、RiceQuant 等量化平台均采用
      ALL_CAPS 作为公式变量命名约定。数据源 (Yahoo/d2) 通常小写,
      在进入 AST 引擎前统一归一化。

    Args:
        data: 原始数据字典, 键名大小写不敏感

    Returns:
        规范化后的字典 {全部大写键: ndarray}
    """
    result = {}
    for k, v in data.items():
        key = k.upper()
        # [修复] 2026-07-06 大小写归一冲突时 warn (原静默覆盖, 难以排查数据丢失)
        if key in result:
            import warnings
            warnings.warn(
                f"normalize_data_keys: 键 '{k}' 与已有键冲突 "
                f"(归一后均为 '{key}'), 后者覆盖前者"
            )
        result[key] = np.asarray(v, dtype=float)
    return result

# ============================================================
# 安全白名单 — 允许的 AST 节点类型
# ============================================================

ALLOWED_NODE_TYPES = {
    ast.Expression,     # 顶层
    ast.BinOp,          # + - * / // % **
    ast.UnaryOp,        # -x, +x, not x
    ast.BoolOp,         # and, or
    ast.Compare,        # > < >= <= == !=
    ast.IfExp,          # a if cond else b
    ast.Call,           # 函数调用
    ast.Name,           # 变量引用
    ast.Constant,       # 常量
    ast.Load,           # 加载上下文
    ast.Add, ast.Sub, ast.Mult, ast.Div,
    ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Not, ast.Invert,
    ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    # [修复] 2026-07-06 移除 ast.Is/IsNot: 身份比较对 ndarray 无意义, 易误用为值相等
    ast.keyword,        # 关键字参数
}

# 禁止的节点类型（如有则直接拒绝）
_FORBIDDEN_TYPES = {
    ast.Import, ast.ImportFrom,
    ast.Attribute,
    ast.Subscript,
    ast.Lambda,
    ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp,
    ast.Yield, ast.YieldFrom,
    ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
    ast.Global, ast.Nonlocal,
    ast.Await, ast.AsyncFor, ast.AsyncWith,
    ast.Raise, ast.Try, ast.Assert,
    ast.Delete, ast.Pass, ast.Break, ast.Continue,
    ast.Return,
    ast.With, ast.AsyncWith,
    ast.For, ast.AsyncFor, ast.While,
    ast.If,  # 只允许 IfExp（三元），不允许 If 语句块
    ast.JoinedStr, ast.FormattedValue,
}

# Python 3.10+ 的 match-case
if hasattr(ast, 'Match'):
    _FORBIDDEN_TYPES.add(ast.Match)

# Python 3.12 之前有 Exec
if hasattr(ast, 'Exec'):
    _FORBIDDEN_TYPES.add(ast.Exec)

FORBIDDEN_NODE_TYPES = frozenset(_FORBIDDEN_TYPES)

# ============================================================
# 运算符映射
# ============================================================

def _safe_div(a, b):
    """安全除法: 分母 |b|<=1e-10 或 NaN → NaN

    [修复] 2026-09-28 P1-N2: 旧实现 np.where(np.abs(b) > 1e-10, a / b, 0.0)
      对 NaN 分母输出 0.0——停牌日 (VOLUME/AMOUNT=NaN) 的比率因子被伪装成
      0 参与截面排名, 与第一轮 P0-1 假信号同源。现对齐 WQ101: 缺失/未定义
      一律传播 NaN; 除零同样 → NaN (0 不是合法商, 0.0 填充属静默算错)。
      与 functions.ts_roc 的 a / np.where(np.abs(b) > 1e-10, b, np.nan) 同构。
    """
    return a / np.where(np.abs(b) > 1e-10, b, np.nan)


def _safe_mod(a, b):
    """安全取模: 分母 |b|<=1e-10 或 NaN → NaN (errstate 抑制 both-branch 求值警告)"""
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(np.abs(b) > 1e-10, a % b, np.nan)


BINOP_MAP = {
    ast.Add:      operator.add,
    ast.Sub:      operator.sub,
    ast.Mult:     operator.mul,
    ast.Div:      _safe_div,
    ast.FloorDiv: lambda a, b: np.floor(_safe_div(a, b)),
    ast.Mod:      _safe_mod,
    ast.Pow:      lambda a, b: np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10)),
}

UNARYOP_MAP = {
    ast.USub:   operator.neg,
    ast.UAdd:   operator.pos,
    ast.Not:    lambda x: np.where(x == 0, 1.0, 0.0),
    ast.Invert: operator.inv,
}

CMPOP_MAP = {
    ast.Eq:    lambda a, b: np.where(np.abs(a - b) < 1e-10, 1.0, 0.0),
    ast.NotEq: lambda a, b: np.where(np.abs(a - b) >= 1e-10, 1.0, 0.0),
    ast.Lt:    lambda a, b: np.where(a < b, 1.0, 0.0),
    ast.LtE:   lambda a, b: np.where(a <= b, 1.0, 0.0),
    ast.Gt:    lambda a, b: np.where(a > b, 1.0, 0.0),
    ast.GtE:   lambda a, b: np.where(a >= b, 1.0, 0.0),
    # [修复] 2026-07-06 移除 ast.Is/IsNot: 身份比较对 ndarray 无意义
}

# ============================================================
# 解析 + 校验
# ============================================================

class DSLSecurityError(Exception):
    """安全校验失败"""
    pass

class DSLSyntaxError(Exception):
    """语法错误"""
    pass


def _static_numeric(node: ast.AST):
    """[新增] 2026-10-04 P1-2: 编译期数字字面量求值。

    覆盖 ast.Constant（int/float，bool 作为 int 子类也返回——交校验器拒绝，
    报错比"跳过"更准）与一层 ±数字（UnaryOp USub/UAdd，故 signed_power(x,-1)
    的 -1 能被解析期闸看见）。非数字字面量（str/None）或非常量表达式
    （CLOSE、嵌套 Call 等）返回 None，表示"解析期不可知，交运行时包装器"。
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, (int, float)) else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _static_numeric(node.operand)
        if v is None:
            return None
        return (+v) if isinstance(node.op, ast.UAdd) else (-v)
    return None


def _check_call_contract(node: ast.Call, spec) -> None:
    """[新增] 2026-10-04 P1-2 / P1-17: 函数调用的解析期契约闸。

    两道闸（与注册期 _check_param_arity / 运行时 _wrap_param_validation 同源）：
      ① arity：缺参/多参 → DSLSecurityError（变参签名不查，与 _callee_arity 一致）；
      ② 编译期字面量参数：对落在声明标量槽上的数字常量应用 spec.call_rules
        （窗口 d≥1 整数 / NaN·inf 拒绝 / ParamRange 硬域），违规在 parse 即失败。
        非常量实参（数据、嵌套表达式）解析期不可知 → 运行时包装器兜底
        （P1-17：动态数组实参路径同样拦得住）。
    宏体注册期校验（registry._validate_macro_body）复用本函数，两入口同一份闸。
    """
    func_name = node.func.id
    arity = _reg._callee_arity(spec)
    if arity is not None:
        n_min, n_max = arity
        n_given = len(node.args) + len(node.keywords)
        if n_given < n_min:
            raise DSLSecurityError(
                f"函数 '{func_name}' 实参不足: 给了 {n_given} 个, "
                f"至少需要 {n_min} 个（解析期拦截；原会延迟到求值期 TypeError）")
        if n_given > n_max:
            raise DSLSecurityError(
                f"函数 '{func_name}' 实参过多: 给了 {n_given} 个, "
                f"至多接受 {n_max} 个（解析期拦截）")

    call_rules = getattr(spec, 'call_rules', None)
    if not call_rules:
        return
    n_data, scalar_rules, kw_rules = call_rules

    def _guard(pname: str, rule: tuple, value):
        try:
            _reg._validate_scalar_param(rule, func_name, pname, value)
        except (TypeError, ValueError) as e:
            raise DSLSecurityError(
                f"参数非法（解析期拦截，函数 '{func_name}'）: {e}") from e

    for i, arg in enumerate(node.args):
        slot = i - n_data
        if 0 <= slot < len(scalar_rules):
            v = _static_numeric(arg)
            if v is not None:
                pname, rule = scalar_rules[slot]
                _guard(pname, rule, v)
    for kw in node.keywords:
        if kw.arg is None:
            continue  # **dict 展开：编译期不可知，跳过
        pair = kw_rules.get(kw.arg)
        if pair is not None:
            v = _static_numeric(kw.value)
            if v is not None:
                _guard(kw.arg, pair, v)


def _check_node_safety(node: ast.AST):
    """递归检查 AST 节点安全性"""
    # 禁止节点检查
    for forbidden in FORBIDDEN_NODE_TYPES:
        if isinstance(node, forbidden):
            raise DSLSecurityError(
                f"禁止的节点类型: {type(node).__name__}。"
                f"只允许数学表达式和函数调用。"
            )

    # 白名单检查
    if not any(isinstance(node, allowed) for allowed in ALLOWED_NODE_TYPES):
        raise DSLSecurityError(
            f"不允许的节点类型: {type(node).__name__}"
        )

    # 额外检查：函数调用必须是白名单
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
            if func_name not in FUNC_REGISTRY:
                raise DSLSecurityError(
                    f"未注册的函数: '{func_name}'。"
                    f"可用函数: {sorted(FUNC_REGISTRY.keys())}"
                )
            # [新增] 2026-10-04 P1-2/P1-17: arity 闸 + 字面量值域闸
            _check_call_contract(node, FUNC_REGISTRY[func_name])
        else:
            raise DSLSecurityError("只允许直接函数调用，不支持属性/下标调用")
    
    # 变量名检查（跳过函数名——它们在 Call 节点中已校验）
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        name = node.id
        if name in SAFE_CONSTANTS or name in FUNC_REGISTRY:
            return  # 安全常量 / 注册函数名通过
        if not is_valid_variable(name):
            raise DSLSecurityError(
                f"未注册的变量: '{name}'。"
                f"变量名必须匹配前缀: {_reg.VALID_VAR_PREFIXES}"
            )
    
    # 递归检查子节点
    for child in ast.iter_child_nodes(node):
        _check_node_safety(child)


def _check_complexity(node: ast.AST, max_depth: int = 30, max_nodes: int = 500):
    """检查表达式复杂度
    [修正] 2026-06-25 max_depth 15→30, max_nodes 200→500.
    原限制 15 深度不足以支撑分层组合(多组 cs_rank 嵌套+算术)."""
    # [修复] 2026-09-29 P3-N11: 统一到本模块唯一公共实现 ast_depth (原 _ast_depth
    #   三份等价副本, 另两份在 spec.py:286 与 mcts/v1/ast_utils.py, 前者已同步删除)
    depth = ast_depth(node)
    if depth > max_depth:
        raise DSLSecurityError(f"表达式深度 {depth} 超过上限 {max_depth}")
    
    node_count = sum(1 for _ in ast.walk(node))
    if node_count > max_nodes:
        raise DSLSecurityError(f"表达式节点数 {node_count} 超过上限 {max_nodes}")


def parse_expression(expr_str: str, 
                     max_depth: int = 30,
                     max_nodes: int = 500) -> ast.Expression:
    """
    解析并校验表达式字符串
    
    Returns:
        ast.Expression 节点
    
    Raises:
        DSLSyntaxError: 语法错误
        DSLSecurityError: 安全/语义校验失败
    """
    # 清理
    expr_str = expr_str.strip()
    if not expr_str:
        raise DSLSyntaxError("表达式为空")
    
    # 解析
    try:
        tree = ast.parse(expr_str, mode='eval')
    except SyntaxError as e:
        raise DSLSyntaxError(f"Python 语法错误: {e.msg} (位置: 行{e.lineno}, 列{e.offset})")
    
    # 三层校验
    _check_node_safety(tree.body)
    _check_complexity(tree.body, max_depth, max_nodes)
    
    return tree


# ============================================================
# 求值器
# ============================================================

def _unwrap_scalar(val: np.ndarray):
    """将标量数组解包为 Python 原生类型（int 或 float）"""
    if val.size != 1:
        return val
    v = val.item()
    # [修复] 2026-10-04 P1-17/P2-13: 先挡非有限值——int(nan) 抛 ValueError、
    #   int(inf) 抛 OverflowError，旧顺序让 NaN 标量实参在参数解包阶段就以
    #   混乱消息炸掉，到不了注册包装器的 DSLParamError（"非法参数"语义被掩盖）。
    #   NaN/inf 原样以 float 下放，由参数闸统一报"非有限实数"。
    if isinstance(v, float) and np.isfinite(v) and v == int(v) and abs(v) < 1e12:
        # 检查原始 AST Constant 是否整数，保持 int 类型
        return int(v)
    return v

def _eval_call_args(node: ast.Call, data: Dict[str, np.ndarray],
                    skip: int = 0):
    """求值函数调用的实参 (位置 + 关键字), 标量自动解包为 Python 原生类型。

    [新增] 2026-09-28 P1-N1: 抽出"实参求值 + 标量解包"规则, 供 CsResolver 的
      cs_* 派发复用。resolver 此前手写副本只传首个数据参, args[1:] 与 keywords
      被静默丢弃 → registry 声明的 param_ranges (cs_winsorize.std / cs_scale.scale)
      在 resolver 路径失效, GP 搜索空间与评估空间不一致。

    Args:
        skip: 跳过的前导位置参数个数 (cs_* 首参为已单独按 2D 面板求值的输入)。
    """
    args = [_unwrap_scalar(_eval_node(a, data)) for a in node.args[skip:]]
    kwargs = {kw.arg: _unwrap_scalar(_eval_node(kw.value, data))
              for kw in node.keywords}
    return args, kwargs


def evaluate(tree: ast.Expression, 
             data: Dict[str, np.ndarray]) -> np.ndarray:
    """
    求值 AST 表达式
    
    Args:
        tree: parse_expression() 返回的 AST
        data: 数据字典 {变量名: np.ndarray}
              包含原始 OHLCV (CLOSE, OPEN, HIGH, LOW, VOLUME)
              和预计算特征 (RSI_14, ATR_7, EMA_20, ...)
    
    Returns:
        np.ndarray，形状与数据长度一致
    """
    return _eval_node(tree.body, data)


def _eval_node(node: ast.AST, data: Dict[str, np.ndarray]) -> np.ndarray:
    """递归求值 AST 节点"""
    
    # 常量
    if isinstance(node, ast.Constant):
        value = node.value
        if value is None:
            return np.array([0.0])
        if isinstance(value, bool):
            return np.array([1.0 if value else 0.0])
        if isinstance(value, (int, float)):
            return np.array([float(value)])
        raise DSLSecurityError(f"不支持的常量类型: {type(value)}")
    
    # 变量引用
    if isinstance(node, ast.Name):
        name = node.id
        # 安全常量（True/False/None/pi/e）
        if name in SAFE_CONSTANTS:
            return np.array([SAFE_CONSTANTS[name]])
        # 数据变量
        name_upper = name.upper()
        if name_upper in data:
            return np.asarray(data[name_upper], dtype=float).copy()
        if name in data:
            return np.asarray(data[name], dtype=float).copy()
        # 模糊匹配（允许大小写容错）
        for key in data:
            if key.upper() == name_upper:
                return np.asarray(data[key], dtype=float).copy()
        raise KeyError(
            f"变量 '{name}' 不在数据字典中。"
            f"可用变量: {sorted(data.keys())}"
        )
    
    # 二元运算: a + b, a * b, etc.
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, data)
        right = _eval_node(node.right, data)
        op_func = BINOP_MAP.get(type(node.op))
        if op_func is None:
            raise DSLSecurityError(f"不支持的二元运算: {type(node.op).__name__}")
        return op_func(left, right)
    
    # 一元运算: -x, +x, not x
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, data)
        op_func = UNARYOP_MAP.get(type(node.op))
        if op_func is None:
            raise DSLSecurityError(f"不支持的一元运算: {type(node.op).__name__}")
        return op_func(operand)
    
    # 比较运算: a > b, a < b, a == b, etc.
    if isinstance(node, ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise DSLSecurityError("只支持单一比较运算（如 a > b，不支持 a > b > c）")
        left = _eval_node(node.left, data)
        right = _eval_node(node.comparators[0], data)
        op_func = CMPOP_MAP.get(type(node.ops[0]))
        if op_func is None:
            raise DSLSecurityError(f"不支持的比较运算: {type(node.ops[0]).__name__}")
        return op_func(left, right)
    
    # 布尔运算: a and b, a or b
    if isinstance(node, ast.BoolOp):
        values = [_eval_node(v, data) for v in node.values]
        if isinstance(node.op, ast.And):
            result = np.ones_like(values[0])
            for v in values:
                result = np.minimum(result, v)  # AND: 两者都 >0
            return result
        elif isinstance(node.op, ast.Or):
            result = np.zeros_like(values[0])
            for v in values:
                result = np.maximum(result, v)  # OR: 任一 >0
            return result
    
    # 三元表达式: a if cond else b
    if isinstance(node, ast.IfExp):
        cond = _eval_node(node.test, data)
        a_val = _eval_node(node.body, data)
        b_val = _eval_node(node.orelse, data)
        return np.where(cond > 0, a_val, b_val)
    
    # 函数调用
    if isinstance(node, ast.Call):
        func_name = node.func.id if isinstance(node.func, ast.Name) else None
        if func_name is None or func_name not in FUNC_REGISTRY:
            raise DSLSecurityError(f"未注册的函数: {func_name}")
        
        func = FUNC_REGISTRY[func_name]
        args, kwargs = _eval_call_args(node, data)

        return func(*args, **kwargs)
    
    raise DSLSecurityError(f"未处理的节点类型: {type(node).__name__}")


# ============================================================
# 工具函数
# ============================================================

def get_variables(tree: ast.Expression) -> list:
    """提取表达式中引用的所有变量名

    排除安全常量 (True/False/None/pi/e)；函数名按**调用位置**排除
    (仅排除处于 Call.func 的 Name), 不按名字全局排除。

    [修复] 2026-09-29 P1-N3: 旧实现 `name.lower() in FUNC_REGISTRY` 按名全局
      排除, 误伤 17 个与函数同名的大写变量 (RSI/ATR/ADX/MACD/EMA/VAR/HV 等,
      枚举见 审核报告.md P1-N3) → variables 漏列 → signals 数据注入漏列·
      validate_expression 漏报·factor 端 eval_colwise(strict=False) 整列静默 NaN。
      修复: 先收集 Call.func 位置的 Name 集合, 仅排除函数位置的 Name。
    """
    func_names = {n.func.id for n in ast.walk(tree.body)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    vars_set = set()
    for node in ast.walk(tree.body):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
            if name in SAFE_CONSTANTS or name in func_names:
                continue  # 跳过安全常量和调用位置上的函数名
            if is_valid_variable(name):
                vars_set.add(name.upper())
    return sorted(vars_set)


def get_functions(tree: ast.Expression) -> list:
    """提取表达式中调用的所有函数名"""
    funcs = set()
    for node in ast.walk(tree.body):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            funcs.add(node.func.id)
    return sorted(funcs)


def validate_expression(expr_str: str, available_vars: list = None) -> dict:
    """LLM 前置校验: 表达式语法 + 变量存在性

    不依赖数据求值, 只做 parse + 变量对比。
    适合 LLM 生成表达式后立即调用, 避免等到 evaluate() 才发现 KeyError。

    Args:
        expr_str: 表达式字符串
        available_vars: 可用变量名列表 (大小写不敏感), None 则跳过变量存在性检查

    Returns:
        {'valid': bool, 'errors': [str], 'variables': [str], 'missing_vars': [str]}
    """
    result = {'valid': True, 'errors': [], 'variables': [], 'missing_vars': []}
    try:
        tree = parse_expression(expr_str)
        result['variables'] = get_variables(tree)
    except (DSLSyntaxError, DSLSecurityError) as e:
        result['valid'] = False
        result['errors'].append(str(e))
        return result

    if available_vars is not None:
        avail_upper = {v.upper() for v in available_vars}
        for var in result['variables']:
            if var.upper() not in avail_upper:
                result['missing_vars'].append(var)
                result['valid'] = False
                result['errors'].append(
                    f"变量 '{var}' 不在可用数据中。"
                    f"可用: {sorted(avail_upper)}"
                )
    return result


# ============================================================
# 面板逐列求值器 — 时序函数在 1D 上安全求值
# ============================================================

def eval_colwise(tree: ast.Expression, data: Dict[str, np.ndarray],
                 T: int, N: int, strict: bool = False) -> np.ndarray:
    """逐列求值 AST — 时序函数在 1D 上安全求值

    设计理由:
      _rolling / _expanding / _persist 只处理 1D 数组,
      因此 2D 面板必须逐列调用 evaluate()。

    Args:
        strict: False=静默返回NaN (批量回测/搜索模式),
                True=异常立即抛出 (调试模式, 带列号定位)

    [重构] 2026-06-22 从 resolver.py 移动到 dsl.py (通用工具)
    [修复] 2026-07-13 对齐 WQ101 NaN 处理规范:
           - NaN (冷启动/求值失败) 保留为 NaN, 不转 0。
             WQ101 规范: NaN=缺失数据, 截面算子应跳过, 不参与排名。
             下游 _cs_rank_core 已 nan-aware (跳过 NaN 行), 保留 NaN 安全。
           - inf/-inf (除零等) 转为 NaN, 因 inf 非合法因子值且
             _cs_rank_core 只跳 NaN 不跳 inf, 需在此归一化。
           - 原实现 nan_to_num(nan=0.0) 把冷启动 NaN 误转为 0,
             被 cross_sectional_rank 当真实值排名, 产生假信号 (P0-1)。
    """
    result = np.full((T, N), np.nan)
    for j in range(N):
        col_data = {}
        for k, v in data.items():
            if isinstance(v, np.ndarray) and v.ndim == 2:
                col_data[k] = v[:, j]
            else:
                col_data[k] = v
        try:
            col_result = evaluate(tree, col_data)
            if isinstance(col_result, np.ndarray):
                result[:, j] = col_result[:T].ravel()
            elif isinstance(col_result, (int, float, np.integer, np.floating)):
                result[:, j] = float(col_result)
        except (DSLParamError, DSLSecurityError, TypeError, AttributeError):
            # [新增] 2026-10-04 P1-2/P1-17: 契约类错误**两种模式一律上浮**。
            #   参数契约违反（DSLParamError）/ 绕过 parse 的 AST 安全违约 /
            #   类型或属性错误（arity 已在解析期闸死，运行期再见到即内部违约）
            #   属"调用方写错了"，不是"这列数据算不出"——吞成 NaN 就是
            #   静默算错（GP 编排层 evaluator 外有 per-individual except 兜底，
            #   搜索不会因上浮中断，失败还会被 failure_counter 分类计数）。
            raise
        except Exception as e:
            if strict:
                raise RuntimeError(
                    f"eval_colwise 第 {j} 列求值失败: {e}"
                ) from e
            result[:, j] = np.nan
    # [修复] 2026-07-13 对齐 WQ101: 保留 NaN (下游 _cs_rank_core 跳过), 仅 inf→NaN
    return np.where(np.isinf(result), np.nan, result)


def cross_sectional_rank(vals: np.ndarray) -> np.ndarray:
    """每日截面排名 → (0, 1] (min 竞争排名, 与 signals/v4 cs_rank 逻辑一致)

    全 NaN 行保持 NaN (不参与排名), 对齐 WQ 规范: NaN=缺失, 截面算子应跳过.
    [修复] 2026-07-09 改为直接调用 functions._cs_rank_core (numba @njit):
           ① 统一与 cs_rank() 的语义, 消除 scipy/numba 双实现分歧 (P3-B);
           ② 全 NaN 行由 0.0 改为 NaN, 对齐 WQ "NaN 不排名" 规范 (P1-D);
           ③ ~28x 加速.
    [修正] 2026-06-25 改为 method='min', 对齐 WQ/DolphinDB 行业标准.
    [重构] 2026-06-22 从 resolver.py 移动到 dsl.py (通用工具)
    """
    vals = np.asarray(vals, dtype=float)
    if vals.ndim != 2:
        return vals
    # [恢复] 2026-10-06: 走本包内核（v2 自我封闭），不再依赖 utils/ast/core
    from .functions import _cs_rank_core
    return _cs_rank_core(vals)


# ============================================================
# 表达式自省扩展 — 结构化描述
# ============================================================

def ast_depth(tree) -> int:
    """计算 AST 最大深度"""
    def _depth(node):
        children = list(ast.iter_child_nodes(node))
        if not children:
            return 1
        return 1 + max(_depth(c) for c in children)
    # [兼容] 2026-07-08 支持任意 AST 节点，不仅限于 ast.Expression
    body = tree.body if hasattr(tree, 'body') else tree
    return _depth(body)


def ast_node_count(tree) -> int:
    """计算 AST 节点总数"""
    # [兼容] 2026-07-08 支持任意 AST 节点，不仅限于 ast.Expression
    body = tree.body if hasattr(tree, 'body') else tree
    return sum(1 for _ in ast.walk(body))


# ============================================================
# AST 遍历统一入口 — 安全遍历表达式节点
# ============================================================

def walk_nodes(tree: ast.AST) -> list:
    """安全遍历 AST 所有节点（统一入口）。

    兼容 ast.Expression / ast.Module / 任意 AST 节点，
    消费者不再需要关心 .body 细节。

    用法:
        from utils.ast.v2 import walk_nodes
        for node in walk_nodes(tree):
            if isinstance(node, ast.Call):
                ...

    Args:
        tree: 任意 AST 节点（通常为 parse_expression 返回的 ast.Expression）

    Returns:
        list: 遍历得到的节点列表（不包括 Expression/Module 等容器节点本身）
    """
    # ast.Expression: 内部 body 是单节点，需要 walk(body) 避免遍历 Expression 自身
    if isinstance(tree, ast.Expression):
        return list(ast.walk(tree.body))
    # ast.Module: body 是语句列表，需要 walk 每个 statement
    if isinstance(tree, ast.Module):
        nodes = []
        for stmt in tree.body:
            nodes.extend(ast.walk(stmt))
        return nodes
    # 已经是裸节点或任意其他 AST 类型，直接 walk
    return list(ast.walk(tree))
