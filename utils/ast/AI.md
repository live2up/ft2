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

> **[收口] 2026-09-30 契约面**：`v2/__init__.py` 的 `__all__` = **29** 个**实证消费**名字（守卫测试 `test_contract_surface_exact` 固化，增删皆红）。
> **[新增] 2026-10-02 第 29 名 `spec_param_layout`** —— 读声明的**唯一口径**：从 `FunctionSpec` 读出 `(数据数, 离散配置数, 连续范围数)`。GP 生成/变异、约束层校验、MCTS 动作空间三处原本各写一份等价推导（astv2升级.md §0.5「9 个解读点」），漏一处就错一处（P2-30 / P1-15 的成因）。**消费方一律调它，不要自己数 `param_pool`。**
> **覆盖边界**：它返回**计数**，覆盖 arity 类解读；**不含值域语义** —— 取什么具体值仍需读 `spec.param_ranges` 里的 `ParamRange`（MCTS 的 P1-15 域内采样即属此类）。
> 求值一律经 `eval_panel`；`eval_colwise` / `cross_sectional_rank` / `CsResolver` 属内部件，零消费装饰件（元数据类型/分类查询/宏管理/规范化器）同样移出。
> 内部件与扩展件仍可经子模块取用：`from utils.ast.v2.registry import FunctionSpec, register_macro, ...`（见 `v2/__init__.py` 文件头迁移表）。

## 核心边界（2026-09-30 定）

`utils/ast/` 下**只有 `v2/` 是 ast.v2 核心**。同级两个文件属**外部功能层**，不进核心：

| 文件 | 定位 | 对 ast.v2 的依赖 | 消费方实际怎么用它 |
|---|---|---|---|
| `constraints.py` | 范围声明（契约7 `ScopeSpec` / `ConstraintManager`） | 依赖契约面 **5 个名字**：`FUNC_REGISTRY`、`FUNC_CATEGORIES`、`VALID_FUNC_CATEGORIES`、`is_valid_variable`、`spec_param_layout` | **15 个公共名** / 8 个模块，**零私有名依赖** ✅ |
| `surgery.py` | AST 拼接（子树替换 / 规范化 / 频次键） | **零依赖** —— 遍历与深度是内联实现，注释标注「语义对齐 `utils.ast.v2.dsl`」 | **8 个私有名** / 14 个模块，**零公共名被消费** ⚠️ |

**边界含义**：核心只管**自己的原语与算法** + **对外标准化消费接口**。范围声明与 AST 拼接是外部能力，因此**不进核心**，核心也不反向依赖它们。

> **「跨版本稳定」的方向性**（易误读，两句分清）：
> - `surgery.py` → ast.v2：**零依赖**，故可**无条件**跨 ast.v2 版本。
> - 消费方 → `surgery.py`：**全落在私有名上**，故 surgery 任何重构都会打断 14 个模块（见下节）。
> - `constraints.py` → ast.v2：只碰契约面那 **5** 个名字，故其稳定是**有条件**的 —— 成立前提是这 5 个名字跨版本保留。
>   （第 5 个是 `spec_param_layout`，2026-10-02 新增。**这正是它必须上契约面而非留内部件的原因**：外部层可以 import 契约面公共名，但不能 import `_infer_params` 这类私有名 —— 出口若是私有名，收敛 `TypeConstraint` 就会破坏「核心边界」。）

### ⚠ `surgery.py` 私有名已被跨层消费（已知契约缺口 · **当前不改代码**）

全库从 `utils.ast.surgery` import 的名字，**100% 是私有名，公共名零被消费**：

| 私有名 | 引用处数 | 私有名 | 引用处数 |
|---|---:|---|---:|
| `_canonicalize_key` | 9 | `_parent_map` | 3 |
| `_simplify_ast` | 8 | `_extract_subtrees` | 2 |
| `_collect_replaceable` | 7 | `_walk_nodes` | 1 |
| `_expr_str` | 7 | | |
| `_replace_subtree` | 7 | | |

消费方 14 个模块：`gp/v5`(冻结) · `gp/v6` · `gp/v51`(config·engine·operators·population·tracking·tree_gen) · `mcts/v2`(actions·engine·tree) · `search/orchestrator`。

**为何是缺口**：与 AGENTS.md「版本边界契约面」精神冲突 —— surgery 是外部层，引擎却只能 import 它的私有名。两重后果：① surgery 无法在不破坏 14 个模块的前提下重构；② 外部层**事实上不存在公共 API**，`surgery.py` 内部签名一改就是跨 14 模块的隐性破坏。

**处置：如实记录，零代码改动。** 待决选项：① 提为公共名并改 12 处 import（**会触及冻结层 gp v5/v6，需明确授权**）；② 明确记为「surgery 内部件，由上层引擎直取」并接受其变动风险。**未决前不要动 surgery 的这些签名。**

> 附注（冻结层，未处理）：`mcts/v1/ast_utils.py:16,258` 另有一份 `_expr_str` / `_canonicalize_key` **重复实现**，同时 `mcts/v1/tree.py:30,31` 又从 surgery import 同名符号 —— v1 为冻结层，暂不动。

### ✅ v3 手术面 `v3/node_ops.py`（2026-10-04 新增，P2-20 的**替代解**）

ast.v3 **不复用 surgery 的私有名**，而是自建正式手术契约面 `v3/node_ops.py`（8 个公共名）：

| 公共名 | 取代 surgery 私有名 | 相比旧实现的增强 |
|---|---|---|
| `walk` / `depth` | `_walk_nodes` / `_ast_depth` | 单一深度口径（转发 `parse.tree_depth`） |
| `expr_str` / `same` | `_expr_str` / `_nodes_equal` | `same` 补 `IfExp`/`Call` 逐字段比对 |
| `sites` | `_collect_replaceable` | 同 mode 语义，标注**不排除参数位** |
| `param_sites` | （无对应） | **按声明 `data_args` 判参数位** → 修 P2-10（float 标量位不再裸奔） |
| `replace` | `_replace_subtree` | 内置 **deepcopy + fix_missing_locations** → 修 P2-15；护栏可注入 `guard` |
| `simplify` | `_simplify_ast` | 就地改写并回填父节点 field（初版曾丢弃递归返回值，已修） |

**surgery.py 现状定性**：**旧消费端过渡件**，随 `gp/v51`·`mcts/v2` 升级逐步废弃。当前 14 个模块仍在用，故**保留不动**；v3 **不反向 import 它**（约 40 行 simplify 规则有意并存，不做同步维护）。

**消费端迁移时的目标形态**：只 import `AstExpression` + `SearchSpace` + `node_ops` 三者，不再 import surgery 私有名、不再遍历 `param_pool`/`param_ranges`/`data_vars`。`SearchSpace` 六出口（`sample_call`/`sample_params`/`resample_slot`/`sample_function`/`siblings`/`build_call`）已可完全覆盖 GP 造树·参数变异·换函数三处解读逻辑。

> **rng 消耗顺序 = 兼容基线**：`sample_call` 固定按 `data_vars（不耗 rng）→ 数据子树 → 标量槽` 消耗，与旧 `gp/v51/tree_gen.py:_build_call_args` 逐行一致。这是未来迁移做到「同 seed 逐位复现」的前提，**改动此顺序须视为破坏性变更**。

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
from utils.ast.v2.registry import (
    register_macro, unregister_macro,
    is_macro, list_macros, macro_to_str,
)

is_macro('beta')      # → True
list_macros()         # → {'beta': FunctionSpec, ...}
macro_to_str('beta')  # → "beta(x, y, d) = ts_cov(x, y, d) / (ts_std(y, d) ** 2)"
```

**内置宏**: beta

### 宏的搜索价值（为什么用宏而不是让 GP 自己撞）

宏把一棵固定子树折叠为单个语义节点 —— `beta` 折叠 `ts_cov/(ts_std**2)`
共 3 层结构并**锁死分子分母同窗口**（单 `d` 参数）。对 GP 的效果：
① `max_depth` 预算重新分配给外层组合；② 参数耦合由结构保证（结构上不可能
生成 `Cov(20)/Var(60)` 错配变体）；③ 消除同义碎片（`ts_var` vs `**2`）；
④ 契约7 下一个语义一个名额、不变相加权，`grammar_spec_compact` 对 LLM 同样可见。

### 宏准入纪律（候选 → 入库门槛）

1. **只收领域标准量**：行业定义（Beta / 相关性结构 / 换手流动性...），
   不收随手封装——宏多了搜索池被成品塞满，GP 退化成公式超市模式。
2. **参数封闭**：宏体只引用形参（`_validate_macro_body` 强制），
   自动继承原语 numba 内核的 NaN / 冷启动政策，无前视偏差风险传递。
3. **声明即契约**（2026-10-02 新增，P1-13）：`param_pool` / `param_ranges`
   里的**每个形参都必须在宏体出现**，否则注册期 `DSLSecurityError`。
   反过来看——从宏体删掉一个形参却忘删对应注册参数，会留下**死参数**：
   GP 花权重采出它而输出逐位不变（实测 20 与 60 完全一致），宏还会被选为
   自身子树目标，形成与参数完全无关的死搜索路径。
   双向校验意味着：改宏体前先看 `macro_to_str`，改完必须同步注册参数。
4. **一个语义一个宏**：与既有原语/宏语义重复不注册（GP 权重池变相加权）。
5. **变体另立新宏**（如 `ew_beta`），不塞旧宏——GP 探索不到变体是宏的
   固有代价，有价值的变体靠人工固化补回，而不是期望 GP 碰运气。
6. **名额意识**：1 宏 = 搜索池 1 投票单元 + `param_pool` 采样点。
   `register_macro` 默认 `category='math'`（**会进池**）；仅调试用途的宏
   显式给 `category='diagnostic'`（三条封死路径，不进池）。
7. **拼写纪律**：宏体变量名与形参拼写**完全一致**（以 `macro_to_str` 为准）。
   已知限制：`_validate_macro_body` 大小写不敏感（宏体内 `X` 与 `x` 等价，
   因为形参改名走 `_mp_` 前缀时统一 lower）；**该限制现已被纪律 3 夹逼**——
   大小写写错导致宏体不引用该形参时，会被纪律 3 当作死参数拦下。
8. **数值等价验证**：注册前跑「宏调用 vs 手写展开」逐位比对
   （`np.testing.assert_allclose(..., equal_nan=True)`）。
9. **description 必填**（进 LLM 语法出口，供选元理解语义）。

### 宏的调用契约（与原语完全同构）

宏在调用侧与原语**无任何差异**——消费端不需要知道它是宏（2026-10-02 P1-13
固化，原先 `macro_func(*vals)` 无签名闭包导致三处分叉）：

```python
beta(CLOSE, VWAP, 20)              # 位置调用
beta(x=CLOSE, y=VWAP, d=20)        # 关键字调用（与原语一样支持）
beta(CLOSE, VWAP, 20, 5)            # → TypeError: too many positional arguments
beta(CLOSE, VWAP)                   # → TypeError: missing a required argument: 'd'
inspect.signature(spec.func)       # → (x, y, d) 具名形参，可内省
```

**失败形态与原语同源**（都由 Python 自己的实参绑定规则产生），报错含明文形参名、
**不泄露内部绑定前缀**。回归锁定见 `regression_test.py::test_macro_call_contract_parity`
（成对断言宏与同形态原语，而非单边快照）。

> 原语侧的已知不对称：宏有纪律 3 的死参数检查，**原语没有**——判定 Python 函数体
> 的形参是否被使用需要字节码分析，成本远超收益。给原语声明了却不用的
> `param_pool` 仍是既有缺口。

### 频繁子树 → 宏候选（人工确认标准流程）

搜索产物提升为宏的闭环：MCTS/GP 跑出的高频子树，人工确认后固化为宏，
下一代搜索从更高起点开始。样本簿记由 `FrequentSubtreeMonitor` 支持
（2026-09-30 新增 `keep_samples`，默认关闭零开销）：

```python
# ① 搜索期: 挂 monitor 并保留样本文本
from utils.ast.signature import FrequentSubtreeMonitor
monitor = FrequentSubtreeMonitor(threshold=5, keep_samples=True)
monitor.register(tree)          # MCTS v2 内置调用点不变

# ② 收割: 导出高频结构候选 [(hash, count, 原始文本样本)]
for h, cnt, samples in monitor.top_candidates(n=20, min_count=5):
    print(cnt, samples)   # 同 hash 多样本 = 同构异变量, 多样性是宏化证据

# ③ 人工审查清单（逐项过）:
#    □ 语义清晰可命名（说得出这是什么统计量）
#    □ 参数封闭且窗口/池有标准取值
#    □ 与既有原语/宏不重复（一个语义一个宏）
#    □ 样本多样性: 多个同构变体共用该结构 → 通用模板 ✓
#                  单一表达式反复出现 → 已是成品，不值得宏化
#    □ 池子密度可承受（当前池规模见 grammar_spec_compact()）

# ④ 固化: 写成 register_macro 语句（进 registry._register_builtin_macros
#    或脚本级临时注册），宏体取样本中变量名最规范的一条
# ⑤ 验证: 宏调用 vs 手写展开逐位一致 + regression_test 补用例
```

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
