# signals 模块 AI 助手指南

> **版本：v5 | 文档更新：2026-10-23**（AST 后端 v2 → v3；v2 已删除）

## 项目定位

择时信号研究模块。基于 Python `ast` 模块构建 DSL，LLM 原生友好。

## 版本说明

| 版本 | 状态 | 说明 |
|------|------|------|
| **v5** | **主力** | 直连 `utils.ast.v3`（2026-10-07 波一切换；v2 已于 2026-10-21 删除），`SigEngine` |
| v4 | **已归档删除**（2026-09-29） | 曾是兼容重导出壳（v1→v2 桥接），import 即 ModuleNotFoundError |
| v3 | 已删除 | 2026-09-10 移除，自研体系被 v5 完全替代 |

> **AST 版本边界**：`signals/v5` 的 AST 依赖是 **`utils.ast.v3`（维护版）**，不是 v4。
> 本文中“v2”仅出现在沿革对照；实际导入一律 `from utils.ast.v3 import ...`。

## v5 核心架构

```
v5:  Python ast.parse() → utils.ast.v3 原语实时计算 → 连续/0/1信号 → SigEngine
                            │
                    utils/ast/v3 (维护版基础设施，signals/v5 直连)
                     ├── registry.py   (原语 + 宏 + 变量)
                     ├── parse.py      (AST 解析/安全校验)
                     ├── compiler.py   (编译式求值)
                     ├── spec.py       (AstExpression 基类 + 构建器/GLM规格)
                     ├── node_ops.py   (手术面)
                     └── signature.py  (签名键)
```

## 依赖关系

```
              signals/v5/
                  Expression
                       │
                       ▼
              utils/ast/v3
            (权威 DSL: 解析/求值/安全/截面)
                       │
                       ▼
                   ft2.core
             (Engine/Account/Analyzer)
```

重要：**v5 直连 `utils.ast.v3`，无中间兼容层**。`signals/v4/`（v4→v2 桥接壳）已于 **2026-09-29 归档删除**（import 断链于 2026-07-16，全库零活跃调用方；git 历史可追溯）。

新代码推荐：`from utils.ast.v3 import register_function, register_variable`
或 `from signals.v5 import Expression, SigEngine`（一站式）

## utils/ast 版本说明（signals/v5 视角）

`signals/v5` 的 AST 依赖是 **`utils/ast/v3`**（维护版，2026-10-07 起）：

| 目录 | 状态 | 说明 |
|------|------|------|
| **`v3/`** | **✅ 现行依赖** | 原语/宏/求值/手术/签名；`signals/v5` 直连 |
| `utils/ast/v4/` | 主力（其他消费端：gp/v53 · mcts/v3 · factor/v61） | 自有 frozen IR；`signals/v5` 尚未迁移 |
| `v2/` | **已删除**（2026-10-21） | 旧版基础设施，`import` 即 `ModuleNotFoundError` |

**v3 架构细节**（AI 只需读 `registry.py` + `parse.py` + `spec.py`）：

```
utils/ast/v3/
├── registry.py   ★ 核心 — 函数表/变量表/宏表 + register() 热注册
├── parse.py      ★ 常用 — parse / 安全校验 / 宏展开
├── compiler.py   ★ 常用 — 编译式求值（闭包链 / 面板调度）
├── spec.py       ★ 常用 — AstExpression 基类 + SearchSpace 六出口
├── node_ops.py   按需   — 手术面（sites / param_sites / replace / simplify）
└── signature.py  按需   — canonical_key / subtree_keys
```

权威原语清单：`from utils.ast.v3 import FUNC_REGISTRY`（消费端一律经顶层版本契约面）

> **沿革**：v1 → v2 的 80→88 原语与 beta 宏变化见**已归档文档（不在本仓库）**；`utils/ast/v2` 已于
> 2026-10-21 删除。本文不再维护 v2 的 `dsl.py` / `resolver.py` / `functions.py` 路线。

## 目录结构

```
signals/
├── v5/                     # 主力 ← 直连 utils.ast.v3
│   ├── expression.py       # Expression (继承 utils.ast.v3.AstExpression)
│   ├── engine.py           # SigEngine (从 v4 原样迁移)
│   ├── registry.py         # 便捷重导出 → utils.ast.v3
│   ├── market_breadth.py   # 市场宽度特征
│   ├── wf_result.py        # WalkForwardResult
│   ├── search/             # 参数网格搜索（SigGPEngine 已于 2026-10-21 随 ast v2 删除）
│   │   └── grid.py         # GridSearch
│   ├── validate/           # 信号验证 (从 v4 升级)
│   │   ├── single.py       # validate_single
│   │   ├── compare.py      # compare_signals / signal_correlation
│   │   └── walkforward.py  # validate_walkforward
│   └── __init__.py         # 统一导出
├── v4/                     # 已删除 (2026-09-29 归档；兼容重导出壳，import 即 ModuleNotFoundError)
├── v3/                     # 已删除 (2026-09-10)
```

---

## 核心 API (v5)

### 0. 导入规范

```python
from signals.v5 import Expression, SigEngine

# 表达式 → 信号 → 回测 → 报告 (一站式)
expr = Expression("rsi(CLOSE, 14) > 0.3")
signal = expr.generate(data)
analyzer = SigEngine.backtest(signal, data, mode='fast')
analyzer = SigEngine.backtest(signal, data, mode='full', bench_label='399317.SZ')
analyzer.to_notebook("V5 策略回测")
```

### 1. Expression — 信号表达式 (核心)

```python
from signals.v5 import Expression

# 单品种择时
expr = Expression("rsi(CLOSE, 14) > 0.3")
signal = expr.generate(data)  # → pd.Series

# 多品种因子轮动
# [合并] 2026-09-30 evaluate_panel + rank_panel → evaluate_panel(ranked=)
panel = expr.evaluate_panel({'399967': df1, '399970': df2, ...})                # → 原值 DataFrame
ranked = expr.evaluate_panel({'399967': df1, '399970': df2, ...}, ranked=True)  # → 每日截面排名

# 表达式自省
expr.variables    # ['CLOSE']
expr.functions    # ['rsi']
expr.node_count   # IR 节点数（旧写法 expr.complexity 已删除）
expr.depth        # 树深
```

### 2. 回测 — SigEngine

> **默认 mode 不同（易踩）**：`SigEngine.backtest()` 默认 `'full'`；`backtest_stateful()` 默认 **`'fast'`**（`signals/v5/engine.py:109`）。
> 要出账户报告/交易记录，`backtest_stateful` 必须显式 `mode='full'`。

```python
from signals.v5 import SigEngine

# fast 模式: 搜索 (~25ms/次, 1566天单品种) — 内部走 core.Engine.run_fast() + FastAccount
analyzer = SigEngine.backtest(signal, data, mode='fast', start_date='2020-01-01')
# → AccountAnalyzer (sharpe_ratio()=1.16, annualized_return()=0.148, max_drawdown()=(-0.10,...))

# full 模式: 验证 + 报告 — 内部走 core.Engine.run() + AccountManager, 完整快照+交易记录
analyzer = SigEngine.backtest(signal, data, mode='full',
                               start_date='2020-01-01', bench_label='399317.SZ',
                               fee_config=None)    # 默认零费率
analyzer.to_notebook("策略回测")

# 三态信号（[简化] 2026-09-21 取消 allow_short）：1 持多 / -1 持空 / 0 空仓
# 连续指标信号（zscore/slope/roc…）由入口**统一归一化**为 ±1/0，无需自己 sign
analyzer = SigEngine.backtest(signal_3state, data)   # 信号含负值 ⇒ 自动兜底声明合约口径（1:1）
# 账户口径 / 杠杆 / 两融（[新增] 2026-09-21）— 尾部参数，默认 None ⇒ 零行为变化
analyzer = SigEngine.backtest(signal_3state, data, engine_kwargs={
    'account_type': 'futures',                       # 指数/期货走合约口径（免注册开空）
    'future_config': {'default_margin_ratio': 0.8},  # 杠杆旋钮（默认 1.0 = 1:1）
    'credit_config': {'fin_rate': 0.05},             # 两融统一参数（配合 credit_* 调用）
})
```

> fast/full 均返回 AccountAnalyzer，接口一致。fast 不生成 TradeRecord/snapshots，交易指标返回 None。`fee_config` 控制费率，None=零费率。传入 dict 自定义，如 `{'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0}`。
> **信号语义（[简化] 2026-09-21）**：**统一三态、无 `allow_short` 开关** —— `1` 持多 / `-1` 持空 / `0` 空仓；**连续指标信号由入口统一归一化**（`np.sign` + `|sig|<1e-12` 容差），调用方无需自己 `sign`。信号含 `-1` ⇒ 框架**自动兜底声明合约口径 1:1**（触发条件 = 信号自证）。原"单边多头"语义 ≡ `signal.clip(lower=0)`。
> **`engine_kwargs`（2026-09-21）** = Engine 构造参数**原样透传**（`account_type` / `future_config` / `credit_config`）——账户口径与两融的统一入口；优先级 **显式 `future_config` > `engine_kwargs['future_config']` > 兜底声明**（三者只走一条，重名冲突 → 原生 `TypeError`）。`backtest_stateful` 同参。

### 2.1 三态信号用法

**信号语义（[简化] 2026-09-21）**：统一三态、无 `allow_short` 开关 ——
`+1` 持多 / `-1` 持空 / `0` 空仓。连续指标信号（zscore/slope/roc…）由入口
**统一归一化**为 ±1/0（`np.sign` + `|sig|<1e-12` 容差），调用方无需自己 `sign`。

#### 纯多头（{0, 1}）—— `stateful_signal`

`stateful_signal` 产出天然单边多头信号，**无需 `clip(lower=0)`**：

```python
from signals.v5 import stateful_signal, SigEngine

# buy_expr 触发 → 持仓；sell_expr 触发或 max_hold 超时 → 回空仓
signal = stateful_signal(data,
    buy_expr="rsi(CLOSE,14) < 0.3",
    sell_expr="rsi(CLOSE,14) > 0.7",
    max_hold=20)  # 可选：持仓 N 天后自动卖出（None = 永不自卖出）
analyzer = SigEngine.backtest(signal, data, mode='full')
```

- `buy_expr` / `sell_expr` 都是 AST 表达式字符串，Python 层做状态机：空仓 → BUY → 持仓 → SELL/超时 → 空仓
- 产出 `{0: 空仓, 1: 持仓}`，天然单边多头
- 也可只用 `buy_expr`（`sell_expr=None`），则永不自动卖出

#### 含空头（{-1, 0, 1}）—— 三态信号

信号**含 `-1`** ⇒ 框架**自动兜底声明合约口径 1:1**（`stock` 口径下空头信号会静默失效）：

```python
# 方式 1：连续指标由入口自动归一化（三态）
signal = Expression("ts_zscore(CLOSE, 20)").generate(data)  # 连续值 → np.sign → ±1/0
analyzer = SigEngine.backtest(signal, data, mode='full')

# 方式 2：表达式直接产生负值（入口自动取符号）
signal = Expression("ts_roc(CLOSE, 5)").generate(data)  # 有正有负有零 → ±1/0
analyzer = SigEngine.backtest(signal, data, mode='full')

# 方式 3：自定义规格 / 杠杆 / 两融（做空时必须）
analyzer = SigEngine.backtest(signal, data, mode='full', engine_kwargs={
    'account_type': 'futures',                       # 指数/期货走合约口径（免注册开空）
    'future_config': {'default_margin_ratio': 0.8},  # 杠杆旋钮（默认 1.0 = 1:1）
    'credit_config': {'fin_rate': 0.05},             # 两融统一参数
})
```

> **原"单边多头"语义 ≡ `signal.clip(lower=0)`**（负值→0→空仓）。
> `backtest_stateful` 同参 `engine_kwargs`。
>
> **边界**：`stateful_signal` 只产 `{0,1}`。需要**空头状态机**（buy / sell / cover 三表达式）时，
> 当前没有 `stateful_signal_short`；用上面的三态路径 + `engine_kwargs`，或在策略层自行维护状态。

### 3. 表达式语法

```
# 数据源 (8个)
CLOSE  OPEN  HIGH  LOW  VOLUME  AMOUNT  VWAP  RETURNS

# ⚠ 参数口径（2026-10-07 严格化）：下面每个算子的**全部形参都必须显式写出**，
#   不允许省略 —— `ema(CLOSE)` / `macd(CLOSE)` / `cs_scale(x)` 这类写法会被拒。
#   括号里列出的就是必须写全的形参；示例：`ema(CLOSE, 20)`、
#   `macd(CLOSE, 12, 26, 9)`、`cs_quantile(CLOSE, 0.5, 'linear')`。
#   形参约定：w/d=窗口(int) · p/q=分位(float, 0~1) · lag=滞后阶 · order=阶数 ·
#   short/long=短/长窗 · period/scale/std/min_p/n=对应算子的参数名
#   （interpolation 取 'linear'/'lower'/'higher'/'nearest'/'midpoint'）。

# 时序统计（数量以 utils/ast/core/declarations.py 为准，本文不写死）
ts_mean(x, w)      ts_std(x, w)       ts_sum(x, w)       ts_max(x, w)
ts_min(x, w)       ts_median(x, w)    ts_delta(x, w)     ts_delay(x, w)
ts_rank(x, w)      ts_corr(x, y, w)   ts_cov(x, y, w)    ts_skew(x, w)
ts_kurt(x, w)      ts_argmax(x, w)    ts_argmin(x, w)    ts_roc(x, w)
ts_zscore(x, w)    ts_autocorr(x, lag, d)  ts_step(x, d)   ts_hump(x, w)
ts_scale(x, w)     ts_quantile(x, w, p) ts_av_diff(x, w) ts_decay_linear(x, w)
ts_product(x, w)   ts_var(x, w)
# 双变量回归 reg_(y, x, d)
reg_slope(y, x, d) reg_intercept(y, x, d) reg_resid(y, x, d)
reg_predict(y, x, d) reg_rsq(y, x, d)
# 单变量 x~t 趋势回归 ts_(x, window)
ts_slope(x, w)     ts_intercept(x, w) ts_resid(x, w)   ts_predict(x, w)
ts_rsq(x, w)       ts_ar_resid(x, order)

# 截面算子 (6个) ← 形参全部必填
cs_rank(x)             cs_zscore(x)                    cs_scale(x, scale)
cs_winsorize(x, std)   cs_quantile(x, q, interpolation)  cs_normalize(x, use_std)

# 扩张统计 (4个, 无前向偏差) ← 形参全部必填
expanding_mean(x, min_p)   expanding_median(x, min_p)   expanding_std(x, min_p)
expanding_percentile(x, p, min_p)

# 特征计算 (21个, 从OHLCV实时算)
rsi(CLOSE, period) atr(HIGH, LOW, CLOSE, period)  atr_sma(HIGH, LOW, CLOSE, period)
macd(CLOSE, fast, slow, signal)  adx(HIGH, LOW, CLOSE, period)
cci(HIGH, LOW, CLOSE, period)    bb_width(CLOSE, period)
ema(CLOSE, period)               tsf(CLOSE, period)
kama(CLOSE, period)              trima(CLOSE, period)
wma(CLOSE, period)               dema(CLOSE, period)
hv(CLOSE, period)                natr(HIGH, LOW, CLOSE, period)
var(CLOSE, period)               linearreg(CLOSE, period)
stddev(CLOSE, period)            vol_ratio(VOLUME, short, long)
amt_ratio(AMOUNT, short, long)   wilder_smooth(x, period)

# 信号函数 (1个)
persist(expr, n)         # 连续 n 日同向才触发

# 数学 (19个)
abs(x)  log(x)  sqrt(x)  sign(x)  exp(x)  tanh(x)  sigmoid(x)
relu(x)  softsign(x)  sin(x)  cos(x)  gauss(x)  p4(x)
neg(x)  square_sigmoid(x)  signed_power(x, e)
max(x, y)  min(x, y)  logret(x)

# 诊断 / 稳健性（2026-10 新增，数量以 declarations.py 为准）
hurst(x, w)  granger_f(x, y, w)  mutual_info(x, y, w)  pacf(x, lag)
transfer_entropy(x, y, w)  variance_ratio(x, w)  is_missing(x)  ts_valid_count(x, w)

# Python 原生运算符
+ - * / // % **            # 算术
> < >= <= == !=            # 比较
and or not                 # 逻辑
a if cond else b           # 三元
```

### 4. 典型表达式示例

```python
# ═══ 行业结构信号 (v35) ═══
# 需要预计算行业宽度指标注入 extra_features

# 宽度上升趋势 (ts_delay 方向检测)
"BREADTH_S > ts_delay(BREADTH_S, 5) and ts_zscore(amt_ratio(AMOUNT,5,20), 60) > 0"

# 宽度 + 资金 OR 互补触发
"(BREADTH_S > 0.65 or BREADTH_AMT > 0.55) and ts_zscore(amt_ratio(AMOUNT,5,20), 60) > 0"

# 宽度上升 + NHL确认 (MDD极低)
"BREADTH_S > ts_delay(BREADTH_S, 5) and NHL > 0 and ts_zscore(amt_ratio(AMOUNT,5,20), 60) > 0"

# 拥挤度负向过滤 (not 原语)
"(BREADTH_S > 0.65 or BREADTH_AMT > 0.55) and ts_zscore(amt_ratio(AMOUNT,5,20), 60) > 0 and not (CORR > 0.7)"

# 宽度上升 + 价格OR宽松确认
"(BREADTH_S > ts_delay(BREADTH_S, 5)) and (CLOSE > OPEN or ts_roc(CLOSE, 3) > -0.02) and ts_zscore(amt_ratio(AMOUNT,5,20), 60) > 0"

# ═══ 趋势跟踪 ═══
"ema(CLOSE, 20) > ts_mean(CLOSE, 50)"

# 均值回归 (RSI超卖反弹)
"rsi(CLOSE, 14) < -0.3 and ts_roc(CLOSE, 5) > 0"

# 波动突破 (ATR放量 + 方向确认)
"atr(HIGH, LOW, CLOSE, 7) > ts_mean(atr(HIGH, LOW, CLOSE, 7), 30) and macd(CLOSE, 12, 26, 9) > 0"

# 量价共振
"vol_ratio(VOLUME, 5, 20) > 1.5 and ts_roc(CLOSE, 10) > 0"

# 价格 Z-score (布林带位置)
"(CLOSE - ts_mean(CLOSE, 50)) / ts_std(CLOSE, 50)"

# 统计偏离 (reg_rsq = R², regression的封装)
"reg_rsq(CLOSE, ts_mean(CLOSE, 20), 60) / ts_std(CLOSE, 60)"

# 多因子融合 (比率 + RSI + 量比)
"0.5 * ((CLOSE / ts_mean(CLOSE, 50) - 1) * 100) + 0.3 * rsi(CLOSE, 14) + 0.2 * amt_ratio(AMOUNT, 5, 20)"

# 信号确认 (ATR突破连续2日确认)
"persist(atr(HIGH, LOW, CLOSE, 7) > ts_mean(atr(HIGH, LOW, CLOSE, 7), 30), 2)"

# 窗口内条件计数 (比较运算输出0/1, ts_sum=计数)
"ts_sum(CLOSE > OPEN, 20) > 12"  # 过去20天超过12天收阳
"ts_sum(vol_ratio(VOLUME,5,20) > 1.5, 10) > 3"  # 过去10天有3天以上放量

# 状态切换 (趋势市追涨, 震荡市抄底)
"ema(CLOSE, 20) if adx(HIGH, LOW, CLOSE, 14) > 25 else rsi(CLOSE, 14)"

# 行业轮动因子
"(CLOSE / ts_mean(CLOSE, 50) - 1) / ts_std(CLOSE, 50)"
# → evaluate_panel() → cs_rank() → Top3
```

### 5. 临时自定义注册 (外部模板热添加)

```python
from signals.v5 import register_function, register_variable, Expression

# 注册自定义函数 (签名为 fn(*np.ndarray) -> np.ndarray)
def my_smooth(x, fast=5, slow=20):
    return np.convolve(x, np.ones(fast)/fast, 'same') - np.convolve(x, np.ones(slow)/slow, 'same')
register_function('my_smooth', my_smooth, 'stats')   # category 必填（v3 签名）

# 注册自定义变量前缀
register_variable('MY_VAR')

# 直接使用
expr = Expression("MY_VAR > 0 and my_smooth(BREADTH_S, 5, 20) > 0")
signal = expr.generate(data, extra_features={'MY_VAR': ..., 'BREADTH_S': ...})

# 注销 (清理)
from signals.v5 import unregister_function, unregister_variable
unregister_function('my_smooth')
unregister_variable('MY_VAR')
```

> **注意**: 注册是进程级全局操作，重复注册会覆盖并警告。推荐脚本顶部注册、末尾注销。
> 新代码推荐直接 `from utils.ast.v3 import register_function, register_variable`。

### 6. V5 原语覆盖 (vs 竞品)

| 类别 | WorldQuant | Hubble | AKQuant | ft2 V5（历史快照） |
|------|:--:|:--:|:--:|:--:|
| 时序 | 24 | 4 | 12 | 见源码 |
| 截面 | 6 | 2 | 2 | 见源码 |
| 特征计算 | 0 | 0 | 0 | 见源码 |
| 扩张统计 | 0 | 0 | 0 | 见源码 |
| 数学/逻辑 | 26 | 4 | 7 | 见源码 |
| 回归 | — | — | — | 见源码 |
| **总计** | **56** | **10** | **21** | **—** |

> **注意**: ft2 列是 2026-09 的历史快照，**已过期，不再维护计数**；权威原语清单与总数以
> `utils/ast/core/declarations.py`（`DECLARATIONS`）与 `utils/ast/v3/registry.py`（`FUNC_REGISTRY`）为准。
> `signals/v4/` 桥接壳已于 2026-09-29 归档删除。新增原语请用 `register_function()` 注册到 `utils/ast/v3`。

---

## 安全模型

```
ast.parse(expr) → 三层白名单校验 (实现在 utils/ast/v3/parse.py):
  1. 节点类型白名单 (Import/Attribute/Lambda 等35种禁止)
  2. 函数名白名单（全部注册原语 + 宏 + 临时注册；权威清单见 `FUNC_REGISTRY`）
  3. 变量名白名单 (70+合法变量前缀)

LLM 生成 → ast.parse → 白名单校验 → 回测 → 报告，全链路安全。
```

---

## V4 → V5 迁移

v5 从 v4 原样迁移，核心变化仅为 AST 源路径：

| 维度 | v4 (已删除) | v5 (主力) |
|------|-----------|-----------|
| AST 源 | `utils.ast` (v1→v2 桥接) | `utils.ast.v3` (直连) |
| 表达式基类 | `utils.ast.AstExpression` | `utils.ast.v3.AstExpression`（顶层）|
| 评估函数 | `utils.ast.dsl.evaluate` | `utils.ast.v3.evaluate`（顶层）|
| 注册表 | `utils.ast` | `utils.ast.v3` |
| 搜索核心 | `utils.gp.v4`（已删除） | `utils.gp.v53`（主力）/ `v52b`（维护） |
| 导入方式 | `from signals.v4 import ...` | `from signals.v5 import ...` |

迁移成本：仅替换 import 路径，表达式语法、API 接口、引擎行为完全不变。

---

## 注意事项

- **v5 主力**：`from signals.v5 import Expression, SigEngine`，直连 utils.ast.v3
- utils/ast/v1 已删除（2026-09-25，全库零依赖后移除），新代码一律 `utils.ast.v3`
- v4 **🔒 冻结**，仅含兼容重导出壳，仅供历史检验
- v3 已删除（2026-09-10），自研 Parser/FeatureSpace/Pipeline/Scoring/Monitor 均被 v5 替代
- `generate()` 确保索引对齐到 data 尾部；`evaluate_panel()` 取**资产公共日期**为 index（[合并] 2026-09-30 取消逐列 dropna 交集裁剪，冷启动行保留 NaN）
- fast 模式内部走 `core.Engine.run_fast()` + `FastAccount`，不生成快照/交易记录；Sharpe 与 full 一致
- **滚动窗口预热**: `ts_zscore(60)` 等滚动函数要求满窗口才输出有效值（前59天为 NaN→0）
- **自定义注册**: `register_function()` / `register_variable()` 进程级全局，推荐脚本顶部注册、末尾注销。
  新代码推荐直接使用 `from utils.ast.v3 import register_function, register_variable`
- **原语覆盖 WorldQuant 时序算子的 96%+**，截面 100%。权威清单见 `utils/ast/core/declarations.py`（`DECLARATIONS`）与 `utils/ast/v3/registry.py` (`FUNC_REGISTRY`)
- 扩展新原语：写函数 → `register_function()` 注册 → LLM 即用（无需改 `utils/ast/core/functions.py`）

### 变量命名规范（对齐 ft2 外部调用准则）

通用命名（`data` / `analyzer` / `symbols`）以 **`AGENTS.md`「命名规范」** 为准，本文不重复。
本模块特有：

| 场景 | 规范写法 | 避免写法 |
|------|---------|---------|
| 信号序列 | `signal` | `sig` / `pred` / `signals` |
| 表达式字符串 | `expr` / `buy_expr` / `sell_expr` | `formula` / `expr_str` |
| 额外特征 | `extra_features` | `features` / `feats` / `ctx` |

## 行业结构变量 (extra_features 注入)

| 变量 | 说明 | 典型用法 |
|------|------|---------|
| `BREADTH_S/M/L` | 均线上方行业占比 | `BREADTH_S > 0.65` |
| `BREADTH_AMT` | 成交额均线上方行业占比 | `BREADTH_AMT > 0.55` |
| `DISP` | 行业收益截面标准差 | `DISP < 0.01` (一致) |
| `SKEW` | 行业收益截面偏度 | `SKEW < -1` (负偏反转) |
| `NHL` | 新高-新低净差 | `NHL > 0` |
| `CORR` | 行业平均两两相关性 | `CORR > 0.3` (系统性), `not (CORR > 0.7)` (拥挤过滤) |
| `ROTSPD` | 行业轮动速度 | 领涨切换频率 |
| `TAILUP/DOWN/NET` | 尾部极端行情密度 | 尾部风险信号 |
| `VMED/VDISP/VSKEW` | 成交量结构 | 资金流向 |
| `SECTOR_UP/AD` | 上涨比例/涨跌比 | 广度基础 |
