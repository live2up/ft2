# utils/ast v2 — AI 手册

> **v2 权威规范**。AI 重点读 **registry.py**（注册表），`functions.py` 是纯计算实现细节，不需关注。

## 版本说明（必读）

| 目录 | 状态 | 说明 |
|------|------|------|
| **`v2/`** | ✅ **权威版本，统一使用** | GP v51、MCTS v2、factor v5/v6 全部 `from utils.ast.v2 import ...` |
| `v1/` | ❌ **已删除（2026-09-25）** | 全库零代码依赖后移除；旧 v1 表达式按 `v2/registry.py` 迁移表改名（ts_logret→logret、ts_reg_*→reg_*、safe_max/min→max/min）|
| `archive/v21/` | ❌ **已删除** | v2 的编译加速实验变体，评估后未采用；源码 2026-09-15 移除（`aae8b93`），残留缓存 2026-09-27 清理。无迁移项（全项目零引用） |

> **v21 留痕（2026-09-15 删除）**：曾为 v2 的编译加速实验分支——`eval_colwise()` 预编译省去每列 `ast.unparse` 开销（面板级 1.1-1.4x 加速）、`compile_expression()` 供外层编译一次内层 O(1) 调用。未采用原因：收益有限（单次 `evaluate()` 无收益）+ eval/eval_colwise/compile 三条求值路径维护成本高。**若未来确需编译加速，把 `compile_expression` 直接合入 v2，不另起平行分支。**

## 架构

| 文件 | AI 关注度 | 职责 |
|------|-----------|------|
| **`registry.py`** | **★ 核心** | **函数表/变量表/宏表** + `register()` / 热注册 / 宏编译 |
| **`runtime.py`** | **★ 核心** | **`eval_panel` 门面 —— 消费方唯一求值入口**（维度分流/NaN 政策/cs_ 派发/排名口径）|
| `dsl.py` | ★ 常用 | parse / evaluate(1D) / 安全校验 / 结构工具（`eval_colwise`·`cross_sectional_rank` = 内部件）|
| `spec.py` | ★ 常用 | AstExpression 基类（含 `from_tree` 入口）/ AST 构建器 / 语法规格 |
| `resolver.py` | ☆ 不需读 | CsResolver 截面嵌套解算 —— **eval_panel 的内部策略，外部不再 import** |
| `functions.py` | ☆ 不需读 | 纯 numba 实现细节 |

> **[收口] 2026-09-30 契约面**：`v2/__init__.py` 的 `__all__` = 28 个**实证消费**名字（守卫测试 `test_contract_surface_exact` 固化，增删皆红）。
> 求值一律经 `eval_panel`；`eval_colwise` / `cross_sectional_rank` / `CsResolver` 属内部件，零消费装饰件（元数据类型/分类查询/宏管理/规范化器）同样移出。
> 内部件与扩展件仍可经子模块取用：`from utils.ast.v2.registry import FunctionSpec, register_macro, ...`（见 `v2/__init__.py` 文件头迁移表）。

## 注册表 (registry.py)

**AI 只需读这里**：所有可用函数、变量、宏的注册定义。

```python
from utils.ast.v2 import (
    FUNC_REGISTRY,    # 90 条目: {'ts_mean': FunctionSpec, 'cs_rank': FunctionSpec, ...}
    FUNC_CATEGORIES,  # 分类索引: {'trend': [...], 'momentum': [...], ...}
    VALID_FUNC_CATEGORIES,  # 合法分类名（8 场景分类 + diagnostic）
    VALID_VAR_PREFIXES,     # 合法变量前缀（数量以 registry 实测为准）
    register, register_function, register_variable,
    unregister_function, unregister_variable,
)
```

> 契约面外（[收口] 2026-09-30 移出，需要时走子模块 —— **无 import 消费方**）：
> `from utils.ast.v2.registry import FunctionSpec, ParamRange, VarSpec, register_macro, is_macro, list_macros, macro_to_str, unregister_macro, CATEGORY_TITLES, CATEGORY_NOTES, VAR_CATEGORIES, get_func_category, get_var_category`
> `from utils.ast.v2.spec import describe_expression, normalize_expression, normalize_ast, make_call, make_binop, grammar_spec_for_llm, AST_GRAMMAR_SPEC`
> `from utils.ast.v2.dsl import get_variables, get_functions, validate_expression`
> （GP 等引擎经 `FUNC_REGISTRY` 取到的 spec 对象是鸭子类型，**不需要 import 类型本身**）

### 注册 API

```python
# 原语（Callable）
register('my_fn', lambda x, d: ..., category='trend', data_args=1, param_pool=[5,10])

# 宏（DSL 字符串，自动编译）
register('beta', 'ts_cov(x,y,d)/(ts_std(y,d)**2)', 'relation', data_args=2, param_pool=[20,60])

# 变量
register_variable('MY_VAR', category='自定义', is_prefix=False)

# 注销
unregister_function('my_fn')
unregister_macro('beta')   # 宏管理族走子模块: from utils.ast.v2.registry import unregister_macro
```

`category` = **搜索场景分类**（`VALID_FUNC_CATEGORIES`，8 类 + 隔离标记；中文标题见 `CATEGORY_TITLES`）：

| 分类 | 标题 | 分类 | 标题 |
|:--|:--|:--|:--|
| `trend` | 趋势 / 均线 | `relation` | 关系 / 回归 |
| `momentum` | 动量 / 量价 | `stats` | 统计 / 形态 |
| `volatility` | 波动 / 风险 | `math` | 数学变换 |
| `location` | 位置 / 极值 | `cross_section` | 截面（需 2D 面板） |
| `diagnostic` | 诊断（隔离，**不进搜索池**） | | |

分类名即 `category_weights` / `weights=` 的键；分类元数据（标题/说明）在 `registry.py` 的
`CATEGORY_TITLES` / `CATEGORY_NOTES`（**唯一来源**，手册与 LLM 语法出口共用）。
`register` 传旧技术分类名（`ts_function` 等）会**直接报错并列出合法分类**。

## 注册函数表

```
时序 ts_(d): mean/std/sum/max/min/median/delta/delay/rank/roc/zscore
  scale/quantile/av_diff/decay_linear/product/skew/kurt
  argmax/argmin/corr(x,y,d)/cov(x,y,d)/autocorr(x,lag,d)
  slope/resid/rsq/intercept/predict/ar_resid(x,p)/step/hump/var

回归 reg_(y,x,d): slope/intercept/resid/predict/rsq
扩张 expanding_: mean/median/std/percentile
截面 cs_: rank/zscore/scale/winsorize/quantile/normalize

数学: abs/log/sqrt/sign/exp/tanh/sigmoid/relu/softsign/sin/cos
  gauss/p4/neg/square_sigmoid/signed_power/max(x,y)/min(x,y)/logret(x)

特征: rsi/atr/atr_sma/macd/ema/adx/cci/bb_width/vol_ratio/amt_ratio
  hv/stddev/var/linearreg/tsf/kama/wma/dema/trima/natr/wilder_smooth

信号: persist(expr,n)
宏: beta
```

## 注册变量表

```
CLOSE OPEN HIGH LOW VOLUME AMOUNT VWAP RETURNS
REL_CLOSE REL_AMOUNT REL_VOLUME BENCH_RETURNS SHARE
PE_TTM_INDEX PB_MRQ TURNOVERRATIO TOTALCAPITAL
SECTOR_UP SECTOR_MOM SECTOR_AD BREADTH_S/M/L/AMT
DISP ROTSPD NHL SKEW IND_CORR
VMED VDISP VSKEW TAILUP TAILDOWN TAILNET
ATR STDDEV HV NATR DOWNSIDE_VOL
RSI CCI MACD MFI ULTOSC ROC
更多见 VALID_VAR_PREFIXES
```

## 宏系统

```python
# 宏管理族已移出契约面 (2026-09-30), 走子模块:
from utils.ast.v2.registry import is_macro, list_macros, macro_to_str

is_macro('beta')      # → True
list_macros()         # → {'beta': FunctionSpec, ...}
macro_to_str('beta')  # → "beta(x,y,d) = ts_cov(x,y,d) / (ts_std(y,d)**2)"
```

**内置宏**: beta

## 常用 API (经 utils.ast.v2 顶层导入)

| 功能 | 用法 |
|------|------|
| **面板求值（主入口）** | `eval_panel(tree, data)` → 1D/2D 自动分流; `ranked=True` 截面排名 (0,1]; `strict=True` 列失败即抛 |
| 1D 求值 | `evaluate(tree, {'CLOSE': arr})` （单品种 1D 公开底层） |
| 表达式对象 | `AstExpression("expr")` → `.variables` / `.functions` / `.complexity`; **`AstExpression.from_tree(tree)`** 直接从 AST 构造（GP/MCTS 用, 跳过 parse） |
| 解析 | `tree = parse_expression("ts_roc(CLOSE,20) > 0")` |
| 遍历 | `walk_nodes(tree)` / `ast_depth(tree)` / `ast_node_count(tree)` |
| 内部件 | 走子模块: `from utils.ast.v2.dsl import validate_expression, eval_colwise, cross_sectional_rank` |

## 变量匹配

**精确匹配** (`is_prefix=False`): `CLOSE` ✅，`CLOSE_5` ❌
**前缀通配** (`is_prefix=True`): `REL` → `REL_CLOSE` ✅

## 关键语义（必读）

> NaN = 缺失，不参与排名，不填充极值。

- `cs_rank` / `cross_sectional_rank`: 值域 (0,1], 全 NaN 行 → NaN
- `ts_rank(x,d)`: x[i] 为 NaN → NaN
- `ts_roc(x,d)`: x[t-d]≈0 → NaN
- `ts_corr`/`ts_skew`/`ts_kurt`: std≈0 → NaN
- `ts_resid`/`ts_slope`/`ts_rsq`: window<3 或当前 NaN → NaN
- `eval_panel`（内部经 `eval_colwise`）: inf→NaN, 保留 NaN