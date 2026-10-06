# -*- coding: utf-8 -*-
"""
utils/ast/v31 — 编译式 DSL 引擎（自有 IR · ast 退化为前端实现细节）
=============================================================================
[新增] 2026-10-06 astv31 阶段 1，按《astv31方案.md》拍板项实施：
  D1=① 自有 frozen IR（表面语法保留 Python 表达式子集，ast.parse 只做前端）
  D2-b=① 算子 lowering 为 Call（printer 按优先级还原中缀）
  D3-a 阶段 1 = IR 闭包编译（**逐位镜像 v3**）；面板原生 E-c 为阶段 2
  D4=① Hole 仅预留；D5=① out_kind 事实标注；D6=① 构造即合法（parse 闸）
  D7=① 采样策略迁 utils/search（阶段 3），本包只出事实面 ScopeFacts
  D8=① 签名原料 + 默认键（canonical 字符串口径族在消费侧）
  D9=① 宏 T1/T2/T3 搬用，模板载体换 IR

架构位置:
  v31 包的唯一对外出口（版本契约面），消费端一律经本文件 import。
  内部依赖链（自底向上）:
    errors（异常族叶子）→ ir（frozen IR + 算子元数据）
    → registry（声明层，读 utils/ast/core 声明数据；模板为 IR）
    → parse（ast 前端 + 契约闸 + lowering）
    → printer（多视图投影）→ surgery（路径寻址纯函数手术）
    → signature（默认键）→ compile（IR 闭包 + cs 提升 + 门面）→ spec。

  与 core 是「消费引擎 ↔ 版本中立资产」；**零外依赖**（不 import gp/mcts/
  factor/signals/search 的任何模块，C4）。

引擎承诺（写进契约的三件事）:
  ① 同一表达式求值逐位一致（阶段 1 = v3 口径；阶段 2 记版本切点）
  ② 树形/变量/原语/槽域事实可查（ScopeFacts）
  ③ 宏展开确定且唯一（compile 与 signature 共用 parse._substitute）
不承诺: 签名等价口径族 / 去重口径 / 深度预算 / 采样分布（策略出引擎，C3）。

版本边界: 消费端一律经本文件 import；v31/<子模块> 属内部实现。
v2 冻结不动；v3 停更转维护（消费端零迁移 ⇒ 无三轨外部负担）。
"""
from .errors import (
    DSLError, DSLSyntaxError, DSLSecurityError, DSLParamError, ScopeError,
)
from . import registry as _registry_mod
from .ir import (
    Node, Var, Const, Call, Hole,
    BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME,
    COMMUTATIVE_OPS, PRECEDENCE, is_operator,
    walk, walk_opaque_macros, children, depth, node_count, same,
)
from .parse import (
    parse_expression, get_variables, get_functions, tree_depth, tree_node_count,
)
from .surgery import (
    Path, get, sites, param_sites, replace, swap, prune, mask, simplify,
)
# parse 已就绪 → 内置宏数据转 IR 模板（beta / ts_var）
_registry_mod._load_core_macros()
from .printer import expr_str, to_tokens, to_ast
from .signature import canonical_key, subtree_keys
from .compile import (
    eval_panel, evaluate, compile_expr, cross_sectional_rank,
    normalize_data_keys,
)
from .registry import (
    CALLABLES, FUNC_REGISTRY, FUNC_CATEGORIES, MACROS, FuncSpec, VarSpec, Slot,
    ScopeFacts, is_valid_variable, get_var_category, valid_var_prefixes,
    by_category, list_macros, is_cross_sectional,
    register_function, register_macro, register_variable,
    unregister_function, unregister_variable, unregister_macro,
    validate_slot, slots_from_declaration,
    make_var, make_const, make_call,
)
from .spec import AstExpression, grammar_spec_compact

__all__ = [
    # ── 求值（阶段 1 逐位镜像 v3）──
    'eval_panel', 'evaluate', 'normalize_data_keys',
    # ── 表达式对象 ──
    'AstExpression',
    # ── 解析与结构自省 ──
    'parse_expression', 'get_variables', 'get_functions',
    'tree_depth', 'tree_node_count', 'compile_expr', 'cross_sectional_rank',
    # ── IR（新表示层的公共类型/事实）──
    'Node', 'Var', 'Const', 'Call', 'Hole',
    'is_operator', 'COMMUTATIVE_OPS', 'PRECEDENCE',
    'walk', 'walk_opaque_macros', 'children', 'depth', 'node_count', 'same',
    # ── 多视图投影（R7）──
    'expr_str', 'to_tokens', 'to_ast',
    # ── 签名（原料 + 默认键）──
    'canonical_key', 'subtree_keys',
    # ── 手术（路径寻址 · 纯函数）──
    'Path', 'get', 'sites', 'param_sites',
    'replace', 'swap', 'prune', 'mask', 'simplify',
    # ── 注册与范围事实（D7=①：无采样）──
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_variable', 'unregister_macro',
    'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'MACROS',
    'FuncSpec', 'VarSpec', 'Slot', 'ScopeFacts',
    'is_valid_variable', 'get_var_category', 'valid_var_prefixes',
    'by_category', 'list_macros', 'is_cross_sectional',
    'validate_slot', 'slots_from_declaration',
    # ── 造树（GP）──
    'make_var', 'make_const', 'make_call',
    # ── LLM 语法出口 ──
    'grammar_spec_compact',
    # ── 错误族（单一基类）──
    'DSLError', 'DSLSyntaxError', 'DSLSecurityError', 'DSLParamError',
    'ScopeError',
]
