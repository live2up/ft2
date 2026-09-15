"""
utils/ast — 公共 AST 基础设施 (signals 和 factor 模块共享)

═══════════════════════════════════════════════════════════════
架构 (5 个实质文件):

  1. 语法层  (dsl.py)        → 定义"能写什么"
     parse_expression()    — Python AST 解析 (白名单/黑名单安全校验)
     evaluate()            — 递归求值 AST 节点
     eval_colwise()        — 面板逐列求值 (2D 安全)
     cross_sectional_rank()— 截面排名 0~1
     normalize_data_keys() — 数据键 ALL_CAPS 规范化

  2. 原语+变量层  (functions.py)  → 定义"能算什么"+"能引用什么"
     FUNC_REGISTRY          — 90 函数（8 场景分类 + diagnostic 隔离标记）
                              ([新增] 2026-09-14 granger_f 因果检验 → diagnostic 隔离;
                               [删除] 2026-09-14 清理 4 个旧名别名, 条目 94 → 90;
                               [重构] 2026-09-14 分类体系: 技术来源分类 → 8 场景分类,
                                      迁移对照见 registry.py 顶部注释)
     FunctionSpec           — 函数元数据 (category/data_args/param_pool/param_ranges)
     ParamRange             — 参数值域约束 (dtype/min/max/pool)
     FUNC_CATEGORIES        — 按分类索引（8 场景分类 + diagnostic）
    CATEGORY_TITLES/NOTES  — 分类中文标题/说明（唯一来源，供手册与 LLM 语法出口）
     VALID_VAR_PREFIXES     — 70+ 合法变量前缀
     VAR_CATEGORIES         — 按类别索引

  3. 编排层  (resolver.py)   → 截面函数嵌套解算
     CsResolver.resolve()   — 单遍 bottom-up AST 变换
     自动发现 cs_* 前缀函数, 处理任意深度嵌套/组合

  4. 规格层  (spec.py)       → AST 构建+表达式基类
     AstExpression          — DSL 表达式基类 (解析+自省)
     make_var/make_call/... — 类型安全 AST 节点构建器 (供 GP 引擎)
     normalize_expression() — 表达式规范化
     describe_expression()  — 表达式结构化描述 (供 LLM)
     grammar_spec_for_llm() — 语法规格 (供 LLM prompt)

  兼容层: variables.py (内容已并入 functions.py, 仅 re-export)
  宏定义层: macros.py (引擎逻辑) + functions.py 模块十二 (内置宏注册)

  依赖方向: 语法 ← 原语+变量 ← 编排 ← 规格
═══════════════════════════════════════════════════════════════

命名约定 (对齐 WQ101 行业标准):
  变量:   ALL_CAPS          CLOSE, REL_CLOSE, SECTOR_UP
  函数:   prefix_snake      ts_roc, cs_rank, expanding_std
  窗口:   参数名 d (day)      ts_mean(x, d)  ← 不对齐 WQ101 的 w
  统计:   样本 ddof=1         ts_std, ts_skew, cs_zscore

[重构] 2026-06-22 从 signals/v4 和 factor/v4 提取到 utils 公共层
[重构] 2026-07-08 合并 variables.py→functions.py, expr_base.py→spec.py, 删除 registry.py
"""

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
