# -*- coding: utf-8 -*-
"""
utils/ast/v2/spec.py — 规格层（表达式基类 · 造树器 · LLM 语法出口）
=============================================================================
【一、架构环节】本层不在求值链上，是「表达式」这一概念的规格层（★ = 本文件）
   消费方侧   signals/v5 · factor/v6  ──继承──▶ ★AstExpression
   搜索侧     GP v51 / MCTS v2        ──造树──▶ ★make_* 构建器
   LLM 侧     grammar_spec_compact    ──语法──▶ ★grammar_spec_for_llm
                ▲
                └── 依赖 [2] registry（可用原语/变量声明）
                    依赖 [1] dsl（parse + 结构自省）
                    反向 reach-in [3] resolver 两个私有谓词（P2-27 待清理）

   一句话：本层**不求值**，只负责"表达式的形状"——怎么表示一个表达式、
   怎么安全地拼一棵树、怎么把可用语法告诉 LLM。求值交给 [0]→[3]→[1] 链。

【二、本文件内的函数关系】
   ① 表达式基类（signals/factor 继承）
      AstExpression(expr_str)              L39  字符串入口
           └─ parse_expression ──▶ _init_from_tree        L84  ★单一初始化真源
      AstExpression.from_tree(tree)         L58  已解析树入口（GP/MCTS 产物）
           └─ cls.__new__ + _init_from_tree（跳过 parse；子类须零 __init__ 附加状态）
      _init_from_tree 做的事：variables=get_variables / functions=get_functions /
          complexity=ast_node_count / _has_cs=_has_any_cs /
          _is_outer_cs_rank=_is_outer_cs_rank_call   ← 后两个走 resolver 私有谓词

   ② 造树器（类型安全，GP 生成 AST 的唯一途径）
      make_var / make_const / make_call / make_binop /
      make_unaryop / make_compare / make_boolop / make_ifexp      L116–229
      （make_call 内部可调 make_* 组合；构建器自带参数校验）

   ③ 规范化与描述
      normalize_expression(expr)  L242 → normalize_ast L269（+ _classify_structure L323）
      describe_expression(tree)    L280 结构化描述（供 LLM 自省）

   ④ LLM 语法出口（喂 prompt 的真实文本）
      grammar_spec_for_llm()  L403 → _functions_block() L418（从 FUNC_REGISTRY
                                动态注入函数清单与分类，永不与注册表脱节）
                          └─▶ grammar_spec_compact() L438  ← 唯一对外出口
      ⚠ 改原语清单不要改这里的文本：函数块是动态注入的，示例表达式才是手写。

【三、读代码前要知道的三件事】
   1. from_tree 走 cls.__new__ **绕过 __init__**——子类若在 __init__ 附加状态，
      from_tree 造出的对象会缺状态（约定：求值类子类保持零附加状态）。
   2. spec.py 反向依赖 resolver 私有名（L31），是当前唯一的"下游→编排层私有"
      依赖，全库零消费（P2-27 待清理）。
   3. 零消费装饰件（make_call/make_binop/normalize_*/describe_expression/
      grammar_spec_for_llm 等）已移出契约面，消费方经子模块路径取用。

[新增] 2026-06-22 AST 规范化
[重构] 2026-07-08 合并 expr_base.py, AstExpression 基类移入此文件
=============================================================================
"""
import ast
import operator
from typing import Optional, List, Union

from . import registry as _reg   # [修复] 2026-09-29 P3-N16: 动态计数经模块属性访问 (热注册重绑安全)
from .registry import FUNC_REGISTRY, is_valid_variable, SAFE_CONSTANTS
from .dsl import (parse_expression, get_variables, get_functions, ast_node_count,
                  ast_depth)   # [修复] 2026-09-29 P3-N11: 统一深度实现
from .resolver import _has_any_cs, _is_outer_cs_rank_call


# ============================================================
# AstExpression — DSL 表达式基类
# [重构] 2026-07-08 从 expr_base.py 合并
# ============================================================

class AstExpression:
    """DSL 表达式基类

    封装了 DSL 表达式从字符串到 AST 树的完整解析和自省流程。
    子类只需实现各自的求值方法 (generate / evaluate / evaluate_ranked)。

    Attributes:
        expr_str (str):     原始表达式字符串
        name (str):         表达式名称 (默认取前60字符)
        _tree (ast.Expression): 解析后的 Python AST 树
        variables (list):   表达式引用的变量名列表 (ALL_CAPS)
        functions (list):   表达式调用的函数名列表 (snake_case)
        complexity (int):   AST 节点总数
    """

    def __init__(self, expr_str: str, name: str = None):
        self._init_from_tree(parse_expression(expr_str.strip()),
                             name, expr_str=expr_str.strip())

    @classmethod
    def from_tree(cls, tree: ast.Expression, name: str = None) -> 'AstExpression':
        """[新增] 2026-09-30 tree 入口 — 跳过 parse, 直接从已解析 AST 构造

        主线消费方 factor/v6._ExpressionFromAST 由此硬删除（2026-09-30，迁移表见
        factor/v6/expression.py）。子类无需额外包装类即可求值：

            FactorExpression.from_tree(tree).evaluate(data)   # 与旧包装器逐位等价

        [修复] 2026-09-30 措辞收窄: factor/v5._ExpressionFromAST 与
          signals/v5._SignalFromAST 保留不删——前者属冻结层，后者承载信号域
          "NaN→0 表示无信号"政策（与因子端保留 NaN 相反），均非本入口的可替代对象。

        [新增] 2026-09-30 子类约定（重要）: 本入口经 cls.__new__ 绕过 __init__，
          只执行 _init_from_tree 的公共初始化。子类若在 __init__ 中附加自有状态，
          from_tree 构造的对象将缺失该状态。约定: 求值类子类保持零 __init__
          附加状态（现状 FactorExpression 即是）；需要状态的子类须自行覆写 from_tree。

        Args:
            tree: parse_expression() 返回的 AST（或 GP/MCTS 生成的等价树）
            name: 表达式名（默认取 unparse 后前 60 字符）
        """
        obj = cls.__new__(cls)          # 绕过 __init__ 的 parse 步骤
        obj._init_from_tree(tree, name)
        return obj

    def _init_from_tree(self, tree: ast.Expression, name: str = None,
                        expr_str: str = None) -> None:
        """[新增] 2026-09-30 __init__ 与 from_tree 的共享初始化（单一真源）

        expr_str 已由调用方持有（字符串入口）时直接沿用，避免多余 unparse。
        """
        self._tree = tree
        self.expr_str = expr_str if expr_str is not None else ast.unparse(tree)
        self.name = name or self.expr_str[:60]
        self.variables = get_variables(self._tree)
        self.functions = get_functions(self._tree)
        self.complexity = ast_node_count(self._tree)
        self._has_cs = _has_any_cs(self._tree)
        self._is_outer_cs_rank = _is_outer_cs_rank_call(self._tree)

    @property
    def features_used(self) -> List[str]:
        """表达式依赖的所有变量 (兼容旧 API)"""
        return self.variables

    def __repr__(self):
        cls_name = type(self).__name__
        return f"{cls_name}({self.expr_str[:60]!r})"

    def __str__(self):
        return self.expr_str


# ============================================================
# AST 节点构建器 — 类型安全的树构造
# ============================================================

def make_var(name: str) -> ast.Name:
    """构建变量引用节点

    Args:
        name: 变量名 (大小写不敏感, 如 'CLOSE', 'RSI_14')

    Returns:
        ast.Name(id=name, ctx=Load())

    Raises:
        ValueError: 变量名未注册
    """
    if not is_valid_variable(name) and name not in SAFE_CONSTANTS:
        raise ValueError(
            f"变量 '{name}' 未注册。可用前缀见 VALID_VAR_PREFIXES"
        )
    return ast.Name(id=name, ctx=ast.Load())


def make_const(value: Union[int, float, bool]) -> ast.Constant:
    """构建常量节点"""
    if isinstance(value, bool):
        return ast.Constant(value=value)
    if isinstance(value, int):
        return ast.Constant(value=value)
    if isinstance(value, float):
        return ast.Constant(value=value)
    raise ValueError(f"不支持的常量类型: {type(value)}")


def make_call(func_name: str, *args, **kwargs) -> ast.Call:
    """构建函数调用节点

    Args:
        func_name: 注册的函数名 (如 'ts_roc', 'cs_rank')
        *args: 位置参数 (ast 节点)
        **kwargs: 关键字参数 (ast 节点)

    Returns:
        ast.Call(func=Name(func_name), args=[...], keywords=[...])

    Raises:
        ValueError: 函数未注册
    """
    if func_name not in FUNC_REGISTRY:
        raise ValueError(
            f"函数 '{func_name}' 未注册。"
            f"可用函数: {sorted(FUNC_REGISTRY.keys())}"
        )
    keywords = [ast.keyword(arg=k, value=v) for k, v in kwargs.items()]
    return ast.Call(
        func=ast.Name(id=func_name, ctx=ast.Load()),
        args=list(args),
        keywords=keywords,
    )


def make_binop(left: ast.AST, op: type, right: ast.AST) -> ast.BinOp:
    """构建二元运算节点

    Args:
        left, right: 左右子节点
        op: 运算符类型 (ast.Add, ast.Sub, ast.Mult, ast.Div, etc.)

    Usage:
        make_binop(make_var('CLOSE'), ast.Add, make_const(1.0))
    """
    return ast.BinOp(left=left, op=op(), right=right)


def make_unaryop(op: type, operand: ast.AST) -> ast.UnaryOp:
    """构建一元运算节点

    Args:
        op: 运算符类型 (ast.USub for -, ast.UAdd for +, ast.Not for not)
        operand: 操作数节点

    Usage:
        make_unaryop(ast.USub, make_var('CLOSE'))  # -CLOSE
        make_unaryop(ast.Not, make_var('CLOSE'))   # not CLOSE
    """
    return ast.UnaryOp(op=op(), operand=operand)


def make_compare(left: ast.AST, op: type, right: ast.AST) -> ast.Compare:
    """构建比较运算节点

    Args:
        left, right: 左右子节点
        op: 比较运算符类型 (ast.Gt, ast.Lt, ast.Eq, etc.)

    Usage:
        make_compare(make_var('CLOSE'), ast.Gt, make_var('OPEN'))
        # → CLOSE > OPEN
    """
    return ast.Compare(left=left, ops=[op()], comparators=[right])


def make_boolop(op: type, *values: ast.AST) -> ast.BoolOp:
    """构建布尔运算节点

    Args:
        op: 布尔运算符 (ast.And, ast.Or)
        *values: 参与运算的节点 (至少2个)

    Usage:
        make_boolop(ast.And, cond1, cond2, cond3)  # cond1 and cond2 and cond3
    """
    if len(values) < 2:
        raise ValueError("BoolOp 至少需要 2 个操作数")
    return ast.BoolOp(op=op(), values=list(values))


def make_ifexp(test: ast.AST, body: ast.AST, orelse: ast.AST) -> ast.IfExp:
    """构建三元表达式节点

    Usage:
        make_ifexp(cond, true_val, false_val)  # true_val if cond else false_val
    """
    return ast.IfExp(test=test, body=body, orelse=orelse)


# ============================================================
# 表达式规范化器 — 消除等价表达式的结构差异
# ============================================================

def normalize_expression(expr_str: str) -> str:
    """规范化表达式字符串

    执行以下变换:
      1. 统一空格和括号风格 (通过 ast.unparse 重写)
      2. 统一运算符格式 (如 1.0 → 1, True → True)

    Args:
        expr_str: 原始表达式字符串

    Returns:
        规范化后的表达式字符串

    Note:
        当前实现为字符串级规范化。后续可升级为 AST 级规范化
        (处理 not (a > b) → a <= b 等逻辑等价变换, 以及变量名大小写统一)。
    """
    # 解析确保语法正确
    from .dsl import parse_expression
    tree = parse_expression(expr_str)

    # 用 ast.unparse 重写 (Python 3.9+)
    normalized = ast.unparse(tree)

    return normalized


def normalize_ast(tree: ast.Expression) -> ast.Expression:
    """AST 级规范化: 重新解析 unparse 结果 (确保一致性)"""
    normalized_str = ast.unparse(tree)
    from .dsl import parse_expression
    return parse_expression(normalized_str)


# ============================================================
# 表达式自省 — 供 LLM 理解表达式结构
# ============================================================

def describe_expression(tree: ast.Expression) -> dict:
    """结构化描述表达式, 供 LLM 理解

    Returns:
        {
            'raw': str,               # 原始表达式
            'normalized': str,        # 规范化后
            'variables': [str],       # 引用的变量
            'functions': [str],       # 调用的函数
            'function_categories': {}, # 函数分类
            'complexity': {
                'depth': int,         # AST 深度
                'nodes': int,         # 节点总数
            },
            'structure': str,         # 结构类型: 'comparison', 'arithmetic', 'logic', 'ternary', 'mixed'
        }
    """
    from .dsl import get_variables, get_functions

    raw = ast.unparse(tree)
    normalized = ast.unparse(normalize_ast(tree))
    variables = get_variables(tree)
    functions = get_functions(tree)

    from .registry import get_func_category
    func_categories = {f: get_func_category(f) for f in functions}

    depth = ast_depth(tree.body)   # [修复] 2026-09-29 P3-N11
    nodes = sum(1 for _ in ast.walk(tree.body))

    structure = _classify_structure(tree.body)

    return {
        'raw': raw,
        'normalized': normalized,
        'variables': variables,
        'functions': functions,
        'function_categories': func_categories,
        'complexity': {'depth': depth, 'nodes': nodes},
        'structure': structure,
    }


def _classify_structure(node: ast.AST) -> str:
    """分类表达式结构类型"""
    has_compare = has_op = has_logic = has_ternary = has_arithmetic = False

    for n in ast.walk(node):
        if isinstance(n, ast.Compare):
            has_compare = True
        elif isinstance(n, ast.BoolOp):
            has_logic = True
        elif isinstance(n, ast.IfExp):
            has_ternary = True
        elif isinstance(n, ast.BinOp):
            has_arithmetic = True
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            has_op = True

    if has_ternary:
        return 'ternary'
    if has_logic and has_compare:
        return 'logic_comparison'
    if has_logic:
        return 'logic'
    if has_compare:
        return 'comparison'
    if has_arithmetic:
        return 'arithmetic'
    return 'simple'


# ============================================================
# 语法规格 — LLM Prompt 可直接引用
# ============================================================

AST_GRAMMAR_SPEC = """
## AST DSL 语法规格

### 基础规则
- 只允许数学表达式和函数调用
- 禁止: import, lambda, 属性访问(.), 下标([]), 循环, try/except
- 变量名: ALL_CAPS (如 CLOSE, RSI_14, BREADTH_S)
- 函数名: snake_case (如 ts_roc, cs_rank, expanding_mean)
- 窗口参数: 命名为 d (如 ts_mean(CLOSE, 20))
- 统计量: 样本标准差 ddof=1

### 支持的 Python 语法
```
# 算术: + - * / // % **
# 比较: > < >= <= == !=
# 逻辑: and or not
# 三元: a if cond else b
# 函数调用: func(arg1, arg2, ...)
# 括号分组: (a + b) * c
```

### 操作符语义 (量化专用)
- `and` → 逐元素 minimum (两者都 >0 才为 1)
- `or`  → 逐元素 maximum (任一 >0 即为 1)
- `not` → 逐元素取反 (0→1, >0→0)
- `/`   → 安全除法 (分母 ≈0 或缺失 → NaN, 对齐 WQ101)
- `a if cond else b` → 逐元素选择

### 函数清单（按**搜索场景分类**；分类名即 `category_weights` / `weights` 的键）
{FUNCTIONS_BY_CATEGORY}
（上述清单由 grammar_spec_for_llm() 从注册表**动态注入**，与引擎可用分类同名；
  函数用途说明见 docs/原语手册.md 或 descriptions.DESCRIPTIONS）
> 聚焦提示：`{"trend": 30, "volatility": 20}` 控制分类间配比；
> `{"natr": 3, "atr": 1}` 直接点名原语（自动归属分类）。同一份声明 GP/MCTS 通用。

### 典型表达式模式
- 趋势跟踪: ema(CLOSE, 20) > ts_mean(CLOSE, 50)
- 均值回归: rsi(CLOSE, 14) < -0.3 and ts_roc(CLOSE, 5) > 0
- 量价共振: vol_ratio(VOLUME, 5, 20) > 1.5 and ts_roc(CLOSE, 10) > 0
  ([修复] 2026-10-03 P1-16: 量比只依赖成交量, 旧示例 vol_ratio(CLOSE,VOLUME,…) 的
   CLOSE 是死实参, 随声明收窄同步更正)
- 多因子融合: 0.5*((CLOSE/ts_mean(CLOSE,50)-1)*100) + 0.3*rsi(CLOSE,14) + 0.2*amt_ratio(AMOUNT,5,20)
- 状态切换: ema(CLOSE,20) if adx(HIGH,LOW,CLOSE,14)>25 else rsi(CLOSE,14)
- 信号确认: persist(atr(HIGH,LOW,CLOSE,7) > ts_mean(atr(HIGH,LOW,CLOSE,7),30), 2)
"""


def grammar_spec_for_llm() -> str:
    """返回可直接注入 LLM prompt 的语法规格。

    [重构] 2026-09-14：函数清单**从注册表动态生成**——
      原手写清单已漂移：漏列 14/43 个 ts 函数、`safe_max`/`safe_min` 与注册名
      `max`/`min` 不符、persist 归类与注册层不一致。动态生成后永不漂移；
      函数用途见 docs/原语手册.md（或 descriptions.DESCRIPTIONS）。
    [重构] 2026-09-14（A 方案）：清单分组从"业务族"改为 **category（8 场景分类）**
      ——让 prompt 里的组名与 `category_weights` / `weights` 的键同名，
      LLM 输出可直接喂引擎，无需翻译。
    """
    return AST_GRAMMAR_SPEC.strip().replace(
        '{FUNCTIONS_BY_CATEGORY}', _functions_block())


def _functions_block() -> str:
    """按**搜索场景分类**列出全部原语（供 LLM prompt 注入）。

    [设计] 分类名 = 用户在 `category_weights` / `weights` 里写的词 ⇒ prompt 与
      引擎"同一套词"（此前用 12 业务族，LLM 会看到 volume/confirm/transform
      这些引擎不认的组名，属口径不一致）。中文标题唯一来源 = registry.CATEGORY_TITLES。
    [注意] `diagnostic` 也列出但显式标注"禁入搜索"——LLM 需要知道它存在（诊断
      可用），但不该把它当搜索积木（硬黑名单，显式白名单也会报错）。
    """
    from .registry import CATEGORY_TITLES, FUNC_CATEGORIES
    lines = []
    for cat, title in CATEGORY_TITLES.items():
        names = sorted(FUNC_CATEGORIES.get(cat, ()))
        if not names:
            continue
        tag = f'{title} · 禁入搜索循环（诊断工具）' if cat == 'diagnostic' else title
        lines.append(f'- **{cat}** {tag}（{len(names)}）: ' + ', '.join(names))
    return '\n'.join(lines)


def grammar_spec_compact() -> str:
    """返回紧凑版语法规格 (减少 token)。

    [修复] 2026-09-14：原实现使用 `FUNC_REGISTRY` 但**从未 import**
      （NameError；因 utils/llm 零引用而未被触发——属于"死了的 bug"）。
    [重构] 2026-09-14（A 方案）：函数清单按 **category（8 场景分类 + diagnostic）**
      分组——组名与 `category_weights` / `weights` 的键同名，LLM 输出可直接使用。
    """
    from .registry import CATEGORY_TITLES, FUNC_CATEGORIES, FUNC_REGISTRY, VAR_CATEGORIES

    lines = [
        "# AST DSL Compact Grammar",
        "",
        "## Syntax",
        "Python infix: + - * / > < >= <= and or not, a if cond else b",
        "Functions: func(arg1, arg2, kw=val)",
        "Variables: ALL_CAPS, window param: d",
        "",
        f"## Functions ({len(FUNC_REGISTRY)} total, by search category)",
    ]
    for cat in CATEGORY_TITLES:
        names = sorted(FUNC_CATEGORIES.get(cat, ()))
        if names:
            lines.append(f"  {cat}: {', '.join(names)}")

    lines.append("")
    # [修复] 2026-09-29 P3-N16: 动态计数 (原硬编码 "70+ prefixes", 实测 63)
    lines.append(f"## Variables ({len(_reg.VALID_VAR_PREFIXES)} prefixes)")
    for cat, prefixes in VAR_CATEGORIES.items():
        lines.append(f"  {cat}: {', '.join(prefixes)}")

    return '\n'.join(lines)
