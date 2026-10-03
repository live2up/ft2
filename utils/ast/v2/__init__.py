"""
utils/ast — 公共 AST 基础设施 (signals 和 factor 模块共享)

═══════════════════════════════════════════════════════════════
版本边界 (2026-09-29 定 / 2026-09-30 收紧):
  本文件 = **版本契约面**, 消费方一律经此 import; `v2/<子模块>` 属内部实现,
  随版本变动。唯一例外: 触碰私有件的内部测试 (regression_test.py) 可走子模块路径。

消费指引 (按你要做什么, 无需通读 internals):
  要面板值 (因子/信号) → AstExpression(expr).evaluate / .evaluate_ranked
  要 1D 序列            → evaluate(tree, data_1d)      (单品种专用)
  要解析/结构自省        → parse_expression / ast_depth / ast_node_count / walk_nodes
  要造树 (GP)           → make_* 家族 (见 __all__ 造树组)
  要查可用原语          → FUNC_REGISTRY / FUNC_CATEGORIES (搜索空间单一事实来源)
  要注册新原语          → register_function / register_variable
  要给 LLM 写语法       → grammar_spec_compact()

架构 (6 个实质文件 + 描述表):

  0. 门面    (runtime.py)     → 消费方唯一入口
     eval_panel()          — 维度分流 / NaN 政策 / cs_ 派发 / 截面排名 收口
                             ([新增] 2026-09-28 架构收口, 消费方禁 reach-in)

  1. 语法层  (dsl.py)        → 定义"能写什么" + 1D 求值底层
     parse_expression()    — Python AST 解析 (白名单/黑名单安全校验)
                             ([新增] 2026-10-04 调用契约闸: 缺/多实参 + 标量
                             字面量值域 (窗口≥1 整数 / NaN·inf 拒 / 硬域边界),
                             违规 DSLSecurityError; 非常量实参由求值期包装器兜底)
     evaluate()            — 递归求值 AST 节点 (单品种 1D 公开底层)
     eval_colwise()        — 面板逐列求值 (2D 安全; 经门面使用)
                             ([新增] 2026-10-04 契约类异常 (DSLParamError/
                             DSLSecurityError/TypeError/AttributeError) 一律上浮)
     cross_sectional_rank()— 截面排名 0~1 (经门面使用)
     normalize_data_keys() — 数据键 ALL_CAPS 规范化

  2. 原语+变量层  (registry.py + functions.py + descriptions.py)
     registry.py           — FunctionSpec/FUNC_REGISTRY/register/宏引擎/变量表
                             ([重构] 2026-07-15 方案E 融合注册/宏/变量层)
                             ([新增] 2026-10-04 P1-17: 注册期从声明生成参数校验
                             规则并包装实现; 宏与原语共用一道解析期闸)
     functions.py          — numba 纯计算实现 (~90 原语)
     descriptions.py       — 原语描述集中表 (100% 覆盖, register 内兜底合并)
     FUNC_REGISTRY         — 90 函数（8 场景分类 + diagnostic 隔离标记）
     FunctionSpec          — 函数元数据 (category/data_args/param_pool/param_ranges
                             /call_rules)
     ParamRange            — 参数值域约束 (dtype/min/max/pool/hard;
                             hard=True 边界/枚举强制, 软域只强制有限性)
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

═══════════════════════════════════════════════════════════════════════
[收口] 2026-09-30 契约面收口 (守卫 test_contract_surface_exact 固化):
  29 个名字移出 __all__ (= 退到内部实现, **功能无损**, 子模块路径仍可取):
  (VALID_FUNC_CATEGORIES 经实证消费 — constraints.py 契约7 — 留在契约面, 不在移出之列)

  · 内部件 (runtime.py:13 早已定"外部不再直接 import", 本次对齐):
      eval_colwise / cross_sectional_rank / CsResolver
      _get_cs_functions / _has_any_cs / _is_outer_cs_rank_call
    迁移: 求值一律 eval_panel(tree, data, ranked=?, strict=?)

  · 零消费装饰件 (grep 全库含 skills/文档, 无 import 消费方):
      make_binop / make_call / get_variables / get_functions
      validate_expression / normalize_expression / normalize_ast
      describe_expression
      grammar_spec_for_llm / AST_GRAMMAR_SPEC  (LLM 实证消费 grammar_spec_compact)
      register_macro / is_macro / list_macros / macro_to_str / unregister_macro
      CATEGORY_TITLES / CATEGORY_NOTES / get_func_category / get_var_category
      VAR_CATEGORIES
      FunctionSpec / ParamRange / VarSpec  (经 FUNC_REGISTRY 取对象, 鸭子类型)
    需要时: from utils.ast.v2.dsl / .registry / .spec import ...

  新增导出须有实证消费方, 否则走子模块路径 (契约7 §8 同一纪律)。
═══════════════════════════════════════════════════════════════════════
"""

# ── 门面 (runtime.py) — 消费方唯一求值入口 ──
from .runtime import eval_panel

# ── 语法层 (dsl.py) ──
# [收口] 2026-09-30 移出: validate_expression / get_variables / get_functions /
#   eval_colwise / cross_sectional_rank (零消费 + 门面内部件, 见文件头迁移表)
from .dsl import (
    parse_expression, evaluate, normalize_data_keys,
    ast_depth, ast_node_count, walk_nodes,
    DSLSecurityError, DSLSyntaxError,
)

# ── 注册层 (registry.py) ──
# [重构] 2026-07-15 方案E: 统一 register 入口, 融合 _common/macros/functions 模块9-11
# [收口] 2026-09-30 移出零消费装饰件: 元数据类型(FunctionSpec/ParamRange/VarSpec) /
#   分类元数据(CATEGORY_TITLES/CATEGORY_NOTES/get_*_category/VAR_CATEGORIES) /
#   宏管理族(register_macro/is_macro/list_macros/macro_to_str/unregister_macro)
#   —— 需要时走 .registry 子模块。VALID_FUNC_CATEGORIES 经 constraints.py
#   消费, 留在契约面。
from .registry import (
    FUNC_REGISTRY, FUNC_CATEGORIES, SAFE_CONSTANTS,
    VALID_VAR_PREFIXES, VALID_FUNC_CATEGORIES, is_valid_variable,
    register, register_function, register_variable,
    unregister_function, unregister_variable,
    # [新增] 2026-10-02 读声明的唯一口径（§0.5「9 个解读点」的收敛出口）
    spec_param_layout,
)

# ── 规格层 (spec.py) ──
# [收口] 2026-09-30 移出零消费件: make_call / make_binop / normalize_expression /
#   normalize_ast / describe_expression / grammar_spec_for_llm / AST_GRAMMAR_SPEC
from .spec import (
    AstExpression,
    make_var, make_const, make_compare,
    make_boolop, make_unaryop, make_ifexp,
    grammar_spec_compact,
)

__all__ = [
    # ── 求值 ── 2D 面板唯一入口; evaluate 仅限单品种 1D
    'eval_panel', 'evaluate', 'normalize_data_keys',

    # ── 表达式对象 ── signals/factor 继承的基类 (解析 + 自省)
    'AstExpression',

    # ── 解析与结构自省 ── 搜索引擎的结构控制
    'parse_expression', 'ast_depth', 'ast_node_count', 'walk_nodes',

    # ── 造树 (GP) ── 类型安全的 AST 节点构建器
    'make_var', 'make_const', 'make_compare',
    'make_boolop', 'make_unaryop', 'make_ifexp',

    # ── 注册与搜索空间 ── 搜索空间的单一事实来源
    'register', 'register_function', 'register_variable',
    'unregister_function', 'unregister_variable',
    'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'SAFE_CONSTANTS',
    'VALID_VAR_PREFIXES', 'VALID_FUNC_CATEGORIES', 'is_valid_variable',
    # [新增] 2026-10-02 读声明的唯一口径 —— 引擎与约束层都从这里读参数布局,
    #   不再各写一份 (P2-30 的治本动作)。外部功能层 constraints.py 亦可消费。
    'spec_param_layout',

    # ── LLM 语法出口 ──
    'grammar_spec_compact',

    # ── 错误类型 ──
    'DSLSecurityError', 'DSLSyntaxError',
]

# ============================================================
# 注册内置宏 (在所有模块加载完成后调用, 避免循环导入)
# [新增] 2026-07-15
# ============================================================
from .registry import _register_builtin_macros
_register_builtin_macros()
