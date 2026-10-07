# -*- coding: utf-8 -*-
"""
utils/ast/v3 — 编译式 DSL 引擎（v2 冻结后的新一代，宏=展开期种子）
=============================================================================
架构位置:
  v3 包的唯一对外出口（版本契约面），消费端一律经本文件 import。
  内部依赖链（自底向上）:
    errors（异常族叶子）→ registry（声明层，读 utils/ast/core 声明数据）
    → parse（管线前段，读 registry 注册表）→ compiler（管线后段+求值门面）
    → signature（结构签名叶子）→ spec（消费端门面，聚合以上全部）。
  与 v2 平行（不 import v2）；与 utils/ast/core 是「消费引擎 ↔ 版本中立资产」。

内部函数关系:
  本文件不定义业务函数，职责是**按依赖序装配**:
    ① import errors（异常族先就位）
    ② import parse（管线前段）
    ③ registry._load_core_macros() —— 内置宏数据转展开期模板，
       必须在 parse 就绪后调用（register_macro 需解析宏体）
    ④ import compiler → registry → signature → spec
  最后经 __all__ 重导出六模块全部公开名。

[新增] 2026-10-04 ast v3。按《astv2升级.md》架构提案实施：

四个环节（比 v2 少一层）:
  [门面]  eval_panel / AstExpression —— 签名与 v2 一致, 消费端近零迁移
  [编译]  pipeline: parse → desugar(宏展开) → 契约闸 → 闭包编译 + cs 提升
  [声明]  registry: frozen 声明(读 core 声明数据构造) + 宏模板 + SearchSpace
  [手术]  node_ops: sites/param_sites/replace/simplify/walk/depth/expr_str/same
  [内核]  utils/ast/core —— **版本中立原语层**(numba 内核+声明数据+变量+宏),
          v3 是它的消费引擎之一; 引擎可换代, 原语不换代

[新增] 2026-10-04 接口原子化（消费面成型）:
  消费端从「读 FuncSpec 字段自行解读声明」改为「问 SearchSpace 要能力」——
  sample_call / sample_params / resample_slot / sample_function / siblings /
  build_call 六出口覆盖造树·变异·换函数；手术面独立成 node_ops（取代
  utils/ast/surgery.py 的 8 个私有名，后者是旧消费端过渡件）。
  消费端迁移时的目标形态：**只碰 AstExpression + SearchSpace + node_ops**，
  不再 import surgery 私有名、不再遍历 param_pool/param_ranges/data_vars。

三转变:
  ① 宏降维   MacroTemplate = 参数化 AST 模板, parse 期一次性展开为普通
             子树 —— 求值链无宏路径; 宏套宏禁止; 宏体 smuggling 在结构上
             不可能(展开产物过原语闸)
  ② 编译化   每表达式编译一次闭包链, N 列共享(对比 v2 每列一次 AST 递归)
  ③ 声明出口 SearchSpace = GP 采样器/MCTS 动作表/验证闸的单一来源,
             引擎不再自行解读声明

错误: 全部继承 DSLError(`except DSLError` 一网打尽):
  DSLSyntaxError / DSLSecurityError / DSLParamError / ScopeError

版本边界: 消费端一律经本文件 import; v3/<子模块> 属内部实现。
v2 保持冻结可用(v3 导入 v2 只读投影, 不回写)。
"""
from .errors import (
    DSLError, DSLSyntaxError, DSLSecurityError, DSLParamError, ScopeError,
)
from . import registry as _registry_mod
from .parse import (
    parse_expression, get_variables, get_functions, tree_depth,
    tree_node_count,
)
from .node_ops import (
    walk, walk_opaque_macros, depth, expr_str, same, sites, param_sites,
    replace, simplify,
)
# parse 已就绪 → 内置宏数据转展开期模板（beta 等）
_registry_mod._load_core_macros()
# [重构] 2026-10-05 阶段 2（S1-2）：arity 闸统一为**纯声明推导**（`n_args`），
#   与实现签名不再是两套口径 ⇒ 阶段 1 的 `ARITY_MISMATCH` 审计 + 启动 warn
#   **一并删除**（registry 内留有删除留痕）。实现签名现在只做注册期对账：
#   "能否吃下声明的全部实参"，不再参与 arity 闸。
from .compiler import (
    eval_panel, evaluate, compile_expr, cross_sectional_rank,
    normalize_data_keys,
)
from .registry import (
    CALLABLES, FUNC_REGISTRY, FUNC_CATEGORIES, MACROS, FuncSpec, SearchSpace,
    Slot, is_valid_variable, get_var_category, valid_var_prefixes,
    by_category, list_macros, is_cross_sectional, slots_from_declaration,
    validate_slot, audit_declaration,
    # [新增] 2026-10-07 严格参数口径的可见性出口：内核便利默认值台账 +
    #   域一致性闸（见 registry 内同名定义）。
    IMPL_DEFAULT_LEDGER, impl_defaults_of,
    check_impl_default_ledger, check_impl_default_in_domain,
    register_function, register_macro, register_variable,
    unregister_function, unregister_variable, unregister_macro,
    make_var, make_const, make_call,
)
from .signature import canonical_key, subtree_keys
from .spec import AstExpression, grammar_spec_compact, make_var, make_const, \
    make_call

__all__ = [
    # ── 求值（签名与 v2 一致）──
    'eval_panel', 'evaluate', 'normalize_data_keys',
    # ── 表达式对象 ──
    'AstExpression',
    # ── 解析与结构自省 ──
    'parse_expression', 'get_variables', 'get_functions',
    'tree_depth', 'tree_node_count', 'canonical_key', 'subtree_keys',
    'compile_expr', 'cross_sectional_rank',
    # ── AST 手术（[新增] node_ops：取代 surgery.py 私有件） ──
    'walk', 'walk_opaque_macros', 'depth', 'expr_str', 'same', 'sites',
    'param_sites', 'replace', 'simplify',
    # ── 注册与搜索空间 ──
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_variable', 'unregister_macro',
    'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'MACROS',
    'FuncSpec', 'Slot',
    'SearchSpace', 'is_valid_variable', 'get_var_category',
    'valid_var_prefixes',
    # ── [新增] 2026-10-05 阶段 1/2：唯一真相表 + 事实查询出口（D1/D4/S1）──
    'CALLABLES', 'by_category', 'list_macros', 'is_cross_sectional',
    'slots_from_declaration', 'validate_slot', 'audit_declaration',
    # ── [新增] 2026-10-07 严格参数口径：台账 + 域一致性闸 ──
    'IMPL_DEFAULT_LEDGER', 'impl_defaults_of',
    'check_impl_default_ledger', 'check_impl_default_in_domain',
    # ── 造树（GP）──
    'make_var', 'make_const', 'make_call',
    # ── LLM 语法出口 ──
    'grammar_spec_compact',
    # ── 错误族（单一基类）──
    'DSLError', 'DSLSyntaxError', 'DSLSecurityError', 'DSLParamError',
    'ScopeError',
]
