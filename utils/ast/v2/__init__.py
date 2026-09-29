"""
utils/ast — 公共 AST 基础设施 (signals 和 factor 模块共享)

═══════════════════════════════════════════════════════════════
架构 (6 个实质文件 + 描述表):

  0. 门面    (runtime.py)     → 消费方唯一入口
     eval_panel()          — 维度分流 / NaN 政策 / cs_ 派发 / 截面排名 收口
                             ([新增] 2026-09-28 架构收口, 消费方禁 reach-in)

  1. 语法层  (dsl.py)        → 定义"能写什么" + 1D 求值底层
     parse_expression()    — Python AST 解析 (白名单/黑名单安全校验)
     evaluate()            — 递归求值 AST 节点 (单品种 1D 公开底层)
     eval_colwise()        — 面板逐列求值 (2D 安全; 经门面使用)
     cross_sectional_rank()— 截面排名 0~1 (经门面使用)
     normalize_data_keys() — 数据键 ALL_CAPS 规范化

  2. 原语+变量层  (registry.py + functions.py + descriptions.py)
     registry.py           — FunctionSpec/FUNC_REGISTRY/register/宏引擎/变量表
                             ([重构] 2026-07-15 方案E 融合注册/宏/变量层)
     functions.py          — numba 纯计算实现 (~90 原语)
     descriptions.py       — 原语描述集中表 (100% 覆盖, register 内兜底合并)
     FUNC_REGISTRY         — 90 函数（8 场景分类 + diagnostic 隔离标记）
     FunctionSpec          — 函数元数据 (category/data_args/param_pool/param_ranges)
     ParamRange            — 参数值域约束 (dtype/min/max/pool)
     FUNC_CATEGORIES       — 按分类索引（8 场景分类 + diagnostic）
    CATEGORY_TITLES/NOTES  — 分类中文标题/说明（唯一来源，供手册与 LLM 语法出口）
     VALID_VAR_PREFIXES    — 合法变量前缀白名单（数量以 registry 实测为准，不写死）
                            [修复] 2026-09-29 P3-N16: 原写 "70", 实测 63
     VAR_CATEGORIES        — 按类别索引

  3. 编排层  (resolver.py)   → 截面函数嵌套解算 (eval_panel 的内部策略)
     CsResolver.resolve()  — 单遍 bottom-up AST 变换 (ranked/strict 可调)
     自动发现 cs_* 前缀函数, 处理任意深度嵌套/组合

  4. 规格层  (spec.py)       → AST 构建+表达式基类
     AstExpression          — DSL 表达式基类 (解析+自省)
     make_var/make_call/... — 类型安全 AST 节点构建器 (供 GP 引擎)
     normalize_expression() — 表达式规范化
     describe_expression()  — 表达式结构化描述 (供 LLM)
     grammar_spec_for_llm() — 语法规格 (供 LLM prompt)

  依赖方向: 语法 ← 原语+变量 ← 编排 ← 规格; 门面(runtime)在编排之上
═══════════════════════════════════════════════════════════════

命名约定 (对齐 WQ101 行业标准):
  变量:   ALL_CAPS          CLOSE, REL_CLOSE, SECTOR_UP
  函数:   prefix_snake      ts_roc, cs_rank, expanding_std
  窗口:   参数名 d (day)      ts_mean(x, d)  ← 不对齐 WQ101 的 w
  统计:   样本 ddof=1         ts_std, ts_skew, cs_zscore

[重构] 2026-06-22 从 signals/v4 和 factor/v4 提取到 utils 公共层
[重构] 2026-07-08 合并 variables.py→functions.py, expr_base.py→spec.py
[收口] 2026-09-28 新增 runtime.eval_panel 门面; signals/v5·factor/v6 求值
        路径迁移至门面, CsResolver 降级为内部策略 (P2-N19/N20 同步修复)
"""

# ── 门面 (runtime.py) — 消费方唯一求值入口 ──
from .runtime import eval_panel

# ── 语法层 (dsl.py) ──
from .dsl import (
    parse_expression, evaluate, validate_expression,
    get_variables, get_functions,
    normalize_data_keys,
    eval_colwise, cross_sectional_rank,
    ast_depth, ast_node_count, walk_nodes,
    DSLSecurityError, DSLSyntaxError,
)

# ── 注册层 (registry.py) ──
# [重构] 2026-07-15 方案E: 统一 register 入口, 融合 _common/macros/functions 模块9-11
from .registry import (
    FUNC_REGISTRY, SAFE_CONSTANTS,
    FunctionSpec, ParamRange, VarSpec,
    register, register_function, register_macro, unregister_function,
    FUNC_CATEGORIES, VALID_FUNC_CATEGORIES, get_func_category,
    CATEGORY_TITLES, CATEGORY_NOTES,
    VALID_VAR_PREFIXES, is_valid_variable,
    register_variable, unregister_variable,
    VAR_CATEGORIES, get_var_category,
    is_macro, list_macros, macro_to_str, unregister_macro,
)

# ── 编排层 (resolver.py) ──
from .resolver import (
    CsResolver,
    _get_cs_functions, _has_any_cs, _is_outer_cs_rank_call,
)

# ── 基类层 (expr_base.py → spec.py) ──
from .spec import AstExpression

# ── 规格层 (spec.py) ──
from .spec import (
    # 构建器
    make_var, make_const, make_call,
    make_binop, make_unaryop, make_compare,
    make_boolop, make_ifexp,
    # 规范化器
    normalize_expression, normalize_ast,
    # 自省
    describe_expression,
    # 规格
    grammar_spec_for_llm, grammar_spec_compact,
    AST_GRAMMAR_SPEC,
)

__all__ = [
    # runtime — 门面 (消费方唯一求值入口)
    'eval_panel',

    # dsl — 语法层
    'parse_expression', 'evaluate', 'validate_expression',
    'get_variables', 'get_functions',
    'normalize_data_keys',
    'eval_colwise', 'cross_sectional_rank',
    'ast_depth', 'ast_node_count', 'walk_nodes',
    'DSLSecurityError', 'DSLSyntaxError',

    # base — AST 表达式基类
    'AstExpression',

    # registry — 注册层 (函数+宏+变量, 统一管理)
    'FUNC_REGISTRY', 'SAFE_CONSTANTS',
    'FunctionSpec', 'ParamRange', 'VarSpec',
    'register', 'register_function', 'register_macro', 'unregister_function',
    'FUNC_CATEGORIES', 'VALID_FUNC_CATEGORIES', 'get_func_category',
    'CATEGORY_TITLES', 'CATEGORY_NOTES',
    'VALID_VAR_PREFIXES', 'is_valid_variable',
    'register_variable', 'unregister_variable',
    'VAR_CATEGORIES', 'get_var_category',
    'is_macro', 'list_macros', 'macro_to_str', 'unregister_macro',

    # resolver — 编排层
    'CsResolver', '_get_cs_functions',
    '_has_any_cs', '_is_outer_cs_rank_call',

    # spec — 规格层
    'make_var', 'make_const', 'make_call',
    'make_binop', 'make_unaryop', 'make_compare',
    'make_boolop', 'make_ifexp',
    'normalize_expression', 'normalize_ast',
    'describe_expression',
    'grammar_spec_for_llm', 'grammar_spec_compact',
    'AST_GRAMMAR_SPEC',
]

# ============================================================
# 注册内置宏 (在所有模块加载完成后调用, 避免循环导入)
# [新增] 2026-07-15
# ============================================================
from .registry import _register_builtin_macros
_register_builtin_macros()
