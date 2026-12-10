---
name: ft2-backtest
description: ft2-backtest —— 基于 ft2 框架做回测并输出账户分析报告。当用户要把探索结论/特征/信号正式回测、跑 walk-forward 验证、对比策略与基准、或要求"用 ft2 回测""出回测报告""账户分析""AccountAnalyzer 报告""信号回测"时使用。覆盖 core 执行形态主轴（full 完整 / fast 薄封装快速 / vector 向量）、基础事件驱动引擎 Backtester、直达入口 SigEngine/FacEngine、AccountAnalyzer 全指标、to_notebook 报告输出与 Walk-Forward。
agent_created: true
---

# ft2-backtest — 回测 + 账户分析报告

把探索结论（特征 / 信号 / 因子）走 ft2 正式回测，并用 `AccountAnalyzer.to_notebook()` 出交互式报告。

**组织主轴 = core 的执行形态**：先选形态（§一）→ 对应用法（§二~§四）；
不想写 Strategy 走直达入口（§五）；指标与报告见 §六；验证纪律见坑表与 §八。

**配套 skill**：报告内的自定义图表/表格规范见 `ft-notebook`（§六有衔接说明）。

---

## 0. 先判场景（要不要出报告）

| 场景 | 目标 | 模式 | 是否出 HTML |
|---|---|---|---|
| **正式验证 / 交付** | 结论、账户分析、对比基准 | **full** | 是（`AccountAnalyzer.to_notebook()`） |
| **快速扫描 / 参数网格 / WF 快筛** | 只比大小、找方向 | fast / vector | 否（交易类指标为 `None`） |

> 出报告 = 必须有 `TradeRecord` 与快照 ⇒ **只有 full**。
> 扫描阶段用 fast，定论再跑 full；不要把 fast 的净值当成交付报告。

---

## 一、先选形态（决策表，别选错）

| 形态 | 入口 | 适用场景 | 速度 | 交易记录 |
|---|---|---|:-:|:-:|
| **full 完整** | `Backtester().run(mode='full')` | **最终验证、出报告**（快照 + TradeRecord + 全指标） | 慢 | ✅ |
| **fast 快速** | `Backtester().run(mode='fast')` | 参数网格、信号扫描（薄封装 `FastAccount`，仅净值） | ~7× | ❌ |
| **vector 向量** | `VectorBacktester.run_panel()` / `run()` | GP 初筛、千级因子排序、Top-N 轮动 | **最快** | ❌ |

**口诀：扫描用 fast，定论用 full，大规模筛 vector。**

- fast / vector 无 TradeRecord → 胜率/盈亏比等交易类指标返回 `None`；**结论只引用 full**
- **免写 Strategy 的直达入口**：有 buy/sell 表达式 → `SigEngine`（§五）；因子排名面板 → `FacEngine`（§五）

```python
import sys
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')   # ★ ft2 仓库根（固定路径）
from core import Backtester, AccountAnalyzer, OrderSide, BenchHolder, context
from core.backtest import VectorBacktester   # ★ 未导出到 core 顶层，必须深层导入
from factor.v61 import FacEngine              # 直达：因子轮动
from signals.v5 import SigEngine             # 直达：择时信号
```

> ⚠️ `core/__init__.py` 的 `__all__` 共 10 项，**不含 `VectorBacktester`**（它在 `core/backtest.py`）。
> 写 `from core import VectorBacktester` 会 ImportError。

### 1.1 费率口径 · 两档制（2026-09-04 定稿）

- **检验档（默认）**：零费、与探索同口径 —— 用于**复现对照**：SR 对不上 = 信号翻译/口径 bug，而不是成本问题。
- **成本档（按需）**：显式 `set_fee_config` 测抗费率 —— **指数回测用 ETF 档（万3 免印花）**；股票档（万3 + 千1 印花）仅个股用。`Δ = 零费 − 含费` 即水分（高换手 = 高水分）。
- **禁止两档混在一列对比**（混淆 bug 与成本）；对外结论必须标注口径档位。

---

## 二、基础引擎 Backtester（full / fast 共用的事件驱动载体）

单/多标的择时：Strategy 在 `on_bar` 查信号、下单开平仓。
`run(strategy, start, end, mode)` **只认 `'full'`（默认）与 `'fast'`**——没有 `'vector'`，向量回测是 `VectorBacktester` 专属（§四）。

**何时直接用 `core.Engine`**：Backtester 是 Engine 的二次封装（简化调用不丢灵活性——全部构造参数原样透传），以下场景才下沉：
跑 `BenchHolder` 基准（§6.4）· `bt.engine` 逃生舱做高级操作 · `credit_*` 两融精细操作。最小用法：

```python
engine = Engine(init_cash=1e6, fee_config={...})   # 构造期一次声明全部口径
engine.add_data('399317.SZ', '1d', df)             # ★ 比 Backtester 多一个 freq 位置参数
engine.run(MyStrategy, start, end)                 # 或 run(BenchHolder, ...) 跑基准
analyzer = AccountAnalyzer(account=engine.account) # run() 无返回值，从 engine.account 取
```

完整 API（subscribe / timeline / future_config 细节 / credit_*）见 `core/AI.md`。

### 2.1 数据要求

| 项 | 要求 |
|---|---|
| index | `DatetimeIndex`（内部自动转） |
| columns | OHLCV：`open/high/low/close/amount/volume` |
| `eob` 列 | **可不传**，`Backtester` 自动用 index 补 |
| `symbol_name`/`name` 列 | 可选，交易记录表自动显示"名称"列 |

> 基准数据走 `set_benchmark()`，**不要**用 `add_data()` 传（否则混入主引擎）。

### 2.2 Strategy 最小骨架

```python
bt = (Backtester()
      .set_init_cash(1_000_000)
      .set_fee_config({'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0})
      .set_benchmark('399317.SZ', df_bench, '国证A指')     # full 模式自动跑 BenchHolder
      .set_freq('1d'))
bt.add_data('399317.SZ', df, symbol_name='国证A指')

class MyStrategy:
    def on_init(self, context):
        context.my_signal = {}      # 预计算信号：T 日收盘值挂 T 日（框架 T 收盘调仓，勿额外 shift(1)，见坑表 #2）

    def on_bar(self, context, bars):
        sig = context.my_signal.get(context.now.date())
        if sig is None: return
        pos = context.account.get_position('399317.SZ')
        holding = bool(pos) and pos[0]['volume'] > 0
        if sig > 0 and not holding:
            context.account.order_percent('399317.SZ', 1.0, OrderSide.Buy,
                                          position_effect=PositionEffect.Open, note="开仓")
        elif sig <= 0 and holding:
            context.account.order_percent('399317.SZ', 1.0, OrderSide.Sell,
                                          position_effect=PositionEffect.Close, note="平仓")

analyzer = bt.run(MyStrategy(), start_time, end_time, mode='full')
```

### 2.3 下单接口（对齐掘金 gm，6 个 · [规范 v3] 2026-09-18）

| 方法 | 说明 |
|---|---|
| `order_percent(sym, pct, side, *, position_effect, price=0, note='')` | 按账户净值比例 |
| `order_volume(sym, vol, side, *, position_effect, price=0, note='')` | 按数量 |
| `order_value(sym, val, side, *, position_effect, price=0, note='')` | 按金额 |
| `order_target_volume/value/percent(sym, X, position_side, *, price=0, note='')` | 目标持仓（系统自动判开平） |

- **`position_effect` 必传且必须关键字传参**（省略 → `TypeError`）——仅对 `order_volume/percent/value`；
  `order_target_*` 不接收它（改用 `position_side`）：开多=买+`Open` / 平多=卖+`Close` / 开空=卖+`Open` / 平空=买+`Close`；
  合约另支持 `CloseToday/CloseYesterday`（股票传 → `ValueError`）
- **不设 `order_type`**（传了 → `TypeError`）；`price=0`（默认）/`None` = 当 bar 价成交
- 返回 **`List[Dict]`** 委托回报
- **失败分三种**，策略里要 **判空 + `try/except` 双保险**，否则一次下单失败会中断整轮回测：
  - 期货校验不过 / 未成交 → 返回 **`[]`**（判空即可）
  - 股票路径参数或资金不足 → **抛 `ValueError`**（`Calculated order volume is zero` / `Percent must be between -1 and 1`）
  - 省略/错传 `position_effect`、传 `order_type`、4+ 位置参 → **抛 `TypeError`**（编程错误，须显式修代码）
- `get_position(sym)` → `List[Dict]` `[{symbol, side, volume, vwap, ...}]`，空仓 `[]`
- `get_account()` → `{balance, nav, created_at, available, used_bail, fpnl, risk_ratio, order_frozen, market_value, liability, maintain_ratio, interest_accrued}`
  （`fpnl` = **全部持仓**浮盈，含股票；`nav` **不含** `fpnl` 的股票部分，勿用 `balance+market_value+fpnl` 推 nav；
  末 3 键 = 两融信用层，未调用 `credit_*` 时恒 0；**fast 模式的 `FastAccount.get_account()` 仅 `{balance, nav}` 两键**）
- 引擎在 `on_bar` 后自动 `mark()` 记净值，**策略无需手动调**

### 2.4 链式配置全表

| 方法 | 作用 |
|---|---|
| `set_init_cash(float)` | 初始资金，默认 1e6 |
| `set_fee_config(dict)` | `{'commission_rate', 'stamp_tax_rate', 'min_commission'}`（稀疏覆盖：给多少算多少，缺失键走零费默认） |
| `set_future_config(dict)` | 期货统一规格（无品种数据时兜底；`contracts` 可做单品种精确规格） |
| `set_account_type('stock' 或 'futures')` | 账户口径：默认 `stock` 纯现货；`futures` = 指数/期货走合约口径（`Sell+Open` 免注册开空） |
| `set_credit_config(dict)` | 两融统一参数（`fin_rate` / `sec_rate` / `pledge_rate` / `fin_margin_ratio` / `sec_margin_ratio`；不调用 `credit_*` 时零激活） |
| `register_contract(sym, multiplier, margin_ratio)` | 合约规格（配置期语法糖 → `future_config['contracts']`；⚠ 须在 `run()` 前调用，account 层运行时注册已删） |
| `set_benchmark(label, df, name)` | 基准（full 模式自动注入对比） |
| `set_freq(str)` | 数据频率，默认 `'1d'` |
| `add_data(symbol, df, symbol_name)` | 策略品种（首次调用时创建 Engine） |
| `run(strategy, start, end, mode)` | `mode='full'`（默认）/ `'fast'` |
| `bt.engine` | 逃生舱，拿原始 Engine 做高级操作 |

---

## 三、fast —— 薄封装快速（FastAccount）

- 下单接口与 full **完全一致**（`ctx.account` 透明切换），策略代码不用改
- `FastAccount.get_account()` 仅 `{balance, nav}` 两键——fast 模式不要读其余字段
- 无快照 / 无 TradeRecord → 交易类指标 `None`
- 用途：参数网格、信号扫描、WF 窗口快筛（分工见 §八）

---

## 四、vector —— 向量回测（VectorBacktester）

```python
vbt = (VectorBacktester().set_init_cash(1e6)
       .set_fee_config({'commission_rate': 0.0001}))
for code, df in assets.items():
    vbt.add_data(code, df)

# 方式1: panel 驱动 Top-N 轮动（值越大越好）
analyzer = vbt.run_panel(panel, top_n=3, buffer=0, rebalance='W')
# 方式2: 自定义权重回调 weight_fn(date) → {symbol: weight}
analyzer = vbt.run(weight_fn, rebalance='W')
```

- **无 lot_size**（连续权重近似），适合初筛；相对排序与 full 一致（r=0.9985）
- **不生成 TradeRecord** → 交易类指标（胜率/盈亏比）为 `None`
- `rebalance`: `'5D'` / `'D'` / `'W'` / `'M'` / `'ME'`，或带 `.generate()` 的 Scheduler 对象

---

## 五、直达入口（免写 Strategy）

### SigEngine — signals.v5 择时信号一站式

```python
FEE = {'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0}

# 信号 → 回测（返回 AccountAnalyzer，§六报告链路直接可用）
analyzer = SigEngine.backtest(signal, data, symbol='399317.SZ', mode='full',
                              fee_config=FEE, bench_label='399317.SZ')

# 表达式状态机（一站式）：buy 触发→持多 / sell·超时→空仓
analyzer = SigEngine.backtest_stateful(data, buy_expr, sell_expr, max_hold=10,
                                       mode='full', fee_config=FEE)
```

- **信号语义（2026-09-21 定型）：统一三态、无开关** —— `sig>0` 持多 / `sig<0` 持空 / `=0` 空仓；
  连续值**入口统一取符号**（`|v|<1e-12` 视为 0）；含负值 ⇒ 自动按 1:1 合约口径兜底声明（仅兜底，可被覆盖）
- `backtest_stateful` 产出 {0,1} 单边多头（sell→0）——**做空要用三态信号直接调 `backtest`**
- `engine_kwargs`：Engine 构造参数透传——`{'account_type': 'futures'}` / `{'credit_config': {...}}`；
  优先级：显式 `future_config` > `engine_kwargs['future_config']` > 兜底声明
- ⚠ 兜底 1:1 = **全额占用**：满仓 target 时余量只来自手数取整，取整粒度不足 ⇒ 开仓失败（返回 `[]` 不抛错）。
  要稳定满仓请显式留余量：`engine_kwargs={'future_config': {'contracts': {symbol: {'multiplier': 1, 'margin_ratio': 0.8}}}}`
- `data` = 单标的 OHLCV DataFrame：index=DatetimeIndex，列名**小写**（引擎按小写取价，不转换列名）；信号按 index 对齐

### FacEngine — factor.v61 因子轮动

```python
analyzer = FacEngine.backtest(panel, assets, mode='full', top_n=3,
                              rebalance='W', bench_label='399317.SZ',
                              fee_config={'commission_rate': 0.0003})
```

参数：`panel`(因子排名 DataFrame) / `assets`({code: OHLCV}) 或 `returns` / `top_n` / `rebalance` / `mode` / `initial_capital` / `start_date` / `bench_label` / `buffer` / `fee_config`。

---

## 六、AccountAnalyzer — 账户分析 + Notebook 输出

### 6.1 两种构造路径

```python
from core.analyzer import AccountAnalyzer

# Path 1: 快照模式（full 回测）— 全部指标可用
analyzer = AccountAnalyzer(account=engine.account)

# Path 2: 净值模式（fast/vector 或外部数据）— 仅资产类指标
analyzer = AccountAnalyzer(daily_assets={date(2024,1,2): 1e6, ...})
```

### 6.2 指标全表（19 个，`@metric` 声明式）

| group | 指标 | 方法 | fmt |
|---|---|---|---|
| 收益 | 累计收益率 | `return_rate()` | `.1%` |
| 收益 | 年化收益率 | `annualized_return()` | `.1%` |
| 风险 | 最大回撤 ⚠️ | `max_drawdown()` | `.1%` |
| 风险 | 夏普比率 | `sharpe_ratio()` | `.2f` |
| 风险 | 年化波动率 | `volatility()` | `.1%` |
| 风险 | 索提诺比率 | `sortino_ratio()` | `.2f` |
| 风险 | VaR(95%) | `var()` | `.1%` |
| 风险 | CVaR(95%) | `cvar()` | `.1%` |
| 风险 | UPI | `upi()` | `.2f` |
| 风险 | Ulcer Index | `ulcer_index()` | `.2f` |
| 风险 | 卡玛比率 | `calmar_ratio()` | `.2f` |
| 风险 | 最大回撤持续天数 | `max_dd_duration()` | `.0f` |
| 风险 | 最大回撤恢复天数 | `max_dd_recovery()` | `.0f` |
| 交易 | 胜率 | `win_rate()` | `.1%` |
| 交易 | 平均盈亏比 | `avg_profit_loss_ratio()` | `.2f` |
| 交易 | 平均持仓天数 | `avg_holding_period()` | `.1f` |
| 交易 | 持仓天数比例 | `position_holding_ratio()` | `.1%` |
| 交易 | 凯利最优仓位 | `kelly_criterion()` | `.1%` |
| 交易 | 半凯利仓位 | `kelly_fraction()` | `.1%` |

**所有方法返回纯数字**（如 `0.159`），格式化由 `@metric(fmt=)` 控制。

> ⚠️ **唯一例外**：`max_drawdown()` 返回**三元组** `(-dd, peak_date, trough_date)`，
> 值是**负数**（-0.125 = -12.5%，2026-06-16 起改负号输出）。
> 直接 `f"{analyzer.max_drawdown():.2%}"` 会 `TypeError: unsupported format string passed to tuple`。
> 正确写法：`mdd = analyzer.max_drawdown(); mdd[0] if mdd else None`
> （19 个指标里仅此一个是元组；`max_dd_duration()` 返回 `int` 无回撤时 0，
> `max_dd_recovery()` 未恢复时为 `None`，其余全部 `float`）

```python
analyzer.metrics()      # → Dict[name → {name, value, group, desc, fmt, order}]
analyzer.daily_assets   # Dict[date, nav]
analyzer.trade_profits  # List[Dict] 逐笔盈亏（fast/vector 为空）
analyzer.getTimeRange('3m')                       # 区间切片 '1m/3m/6m/1y/2y/3y/5y/all'
analyzer.get_largest_profit_trades(5)             # 最大盈利 N 笔
analyzer.get_largest_loss_trades(5)               # 最大亏损 N 笔
```

### 6.3 Notebook 报告输出 ★

```python
analyzer.to_notebook(title="回测报告", header=None, footer=None, base_dir=None)
```

**输出路径优先级**：`base_dir` 参数 > `analyzer.base_dir` > `os.getcwd()`
（2026-06-30 重构后**不做调用者检测**，子目录脚本必须显式传 `base_dir`）

```python
# 子目录脚本推荐写法：用 __file__ 锚定
HERE = os.path.dirname(os.path.abspath(__file__))
analyzer.to_notebook("exp6 回测", base_dir=os.path.join(HERE, "output"))
```

**自动生成的结构**（源码 `_build_sections` 实测；section 顺序固定，header/footer 可选）：

有基准（`set_benchmark` 生效）：

```
{title}
├── [header(nb) 回调内容]
├── 指标分析 · section
│   ├── table「基础信息」               开始日期 / 结束日期 / 初始资金 / 最终资产
│   ├── table「策略 vs {基准名} 指标对比」  13 资产指标 + 5 超额行
│   └── table「交易指标」               6 行（需有成交记录）
├── 收益走势图 · section
│   └── chart perf（无标题）            策略 + 基准双 series，height=500px + datazoom
├── 交易记录 · section（不折叠；需有成交记录）
│   └── table 7~9 列（7 必选 + 名称/备注可选），page size=10
└── [footer(nb) 回调内容]
```

无基准（探索期最常见）—— `指标分析` 内换成三块表：

```
{title}
├── [header(nb) 回调内容]
├── 指标分析 · section
│   ├── table「基础信息」  4 行
│   ├── table「收益指标」  2 行
│   ├── table「风险指标」  ≤11 行
│   └── table「交易指标」  6 行
├── 收益走势图 · section
│   └── chart perf（单 series）
├── 交易记录 · section（不折叠）
│   └── table 7~9 列（7 必选 + 名称/备注可选），page size=10
└── [footer(nb) 回调内容]
```

**三条布局规则（容易踩）**：

| # | 规则 |
|:-:|---|
| 1 | **基础信息始终输出**（2026-09-11 起）—— 加不加基准都有这 4 行；「开始日期」取**第 2 个交易日**（首日是净值基准） |
| 2 | **有基准 ⇒ 收益/风险指标不单列**，只出现在对比表里（避免同一指标出现两次）；无基准才拆成「收益指标」「风险指标」两块 |
| 3 | **分组表过滤 `None` / `inf`**（不占行）—— 故风险块常见 10 行而非 11 行；**对比表不过滤**，`None` 显示 `N/A` |

**交易记录表**：`日期 / 标的 / [名称] / 方向 / 价格 / 数量 / 金额 / 手续费 / [备注]`
（名称列依赖 `add_data(symbol_name=...)`，备注列依赖订单带 `note=`；
「方向」5 值 = 买入 / 卖出 / 开空 / 平多 / 平空，由 `position_effect × position_side × side` 推导）

**header/footer 扩展（签名为 `fn(nb: Notebook) -> None`）**：
header 只放**策略自述**（表达式 / 闸门 / 费率 / 样本区间），**不要重复 KPI**——「指标分析」段已自动生成全部指标；
footer 放归因/补充说明；内部可用完整 Notebook API（`markdown`/`table`/`section`/`chart`/`chartg`，
数据格式与参数规范见 **`ft-notebook`** skill）。可跑示例见 `references/backtest_templates.py` 模板 A。

### 6.4 基准对比

```python
from core import BenchHolder, Engine

# 推荐：同 Engine 跑 BenchHolder，日期天然对齐
bench_engine = Engine(init_cash=1e6, fee_config={...})   # 与主策略同口径
bench_engine.add_data('399317.SZ', '1d', df_bench)       # Engine 层多一个 freq 位置参数
bench_engine.run(BenchHolder, start_time, end_time)
bench_an = AccountAnalyzer(bench_engine.account)

analyzer.set_benchmark(bench_an.daily_assets, '国证A指')
analyzer.to_notebook("策略 vs 基准")
```

`set_benchmark(daily_assets, label='基准')` 接受：`Dict[date, float]` 或 `List[Dict][{'date','assets'}]`。

**注入基准后报告发生的变化**：

| 位置 | 变化 |
|---|---|
| 指标分析 | 收益/风险指标**并入**「策略 vs {基准} 指标对比」表（多一列基准值）不再单列 —— 见 §6.3 规则 2 |
| 对比表内容 | 13 个资产指标（**交易类 6 指标自动跳过**，策略/基准不可比）+ **5 个超额行**；超额行的基准列填 `—` |
| 超额口径 | 超额收益 = 区间算术差；年化超额 = 各自年化后相减；信息比率 = 年化主动收益 / 跟踪误差；跟踪误差 ddof=1；日超额胜率 = 日超额 > 0 占比 |
| 收益走势图 | perf 图变**双 series**（策略 + 基准），前端自动算收益/回撤/超额 + 区间选择 |

> ⚠️ 超额就是**表格里的 5 行指标**，不存在独立的"超额累计曲线"节；perf 图内的「超额」是前端系列（默认隐藏，点图例打开）。
> 用 `Backtester.set_benchmark()` 时，full 模式**自动**完成上述注入，无需手动。

---

## 七、常见坑（Top 13）

| # | 坑 | 正确做法 |
|:-:|---|---|
| 1 | **忘记设费率** → 高频结论虚高 | 默认零费！必须显式 `set_fee_config`。用户实测：15m 裸信号 SR 2.091，加真实费率后 **−0.936** |
| 2 | **信号前视** | 框架口径：T 日收盘信号 → T 日收盘成交（当 bar 价；vector 调仓时序相同，见 `run_vectorized`），信号**不需要 shift(1)**。前视只发生在信号计算用了未来数据——检查挂载日期 ≤ 计算所用数据最后一日；面板路径同理（T 日因子值直接给 T 调仓日 weight_fn） |
| 3 | 子目录脚本报告跑到 cwd | `to_notebook(base_dir=...)` 或 `analyzer.base_dir = ...` |
| 4 | 下单失败没察觉 / 直接把回测跑崩 | `order_*` 返回 `List[Dict]`；期货校验/未成交返回 `[]`，但**股票资金不足会抛 `ValueError`** → 判空 + `try/except` 双保险 |
| 5 | 基准用 `add_data()` 混入主引擎 | 基准走 `set_benchmark()`；它在主引擎外单独跑 |
| 6 | fast/vector 出交易指标 | 这两种模式无 TradeRecord，胜率/盈亏比返回 `None`。**结论只引用 full** |
| 7 | 图表键名写 `'x'` | Notebook 图表是 `'xAxis'`（自定义 header/footer 时易踩） |
| 8 | 死信号未审计 | 信号全 0 / 全 1 会让回测"看似有效"，先做信号对齐检查（挂载日期 vs 计算窗口）+ 信号分布统计 |
| 9 | 信号字典查不到 → 全程空仓（**静默失败**） | `Series.to_dict()` 的 key 是 `Timestamp`，而 `context.now.date()` 是 `date`，两者不等。转：`{pd.Timestamp(d).date(): v for d, v in s.items()}` |
| 10 | `from core import VectorBacktester` ImportError | 未导出到顶层，用 `from core.backtest import VectorBacktester` |
| 11 | `max_drawdown()` 格式化报 TypeError | 返回三元组，见 §6.2 说明 |
| 12 | `SigEngine.backtest(..., allow_short=...)` 报 TypeError | `allow_short` 已于 2026-09-21 删除：信号统一三态（±1/0），原单边多头 ≡ `signal.clip(lower=0)`（见 §五） |
| 13 | **期货手续费漏乘合约乘数 → 费率≈0（静默）** | 只传 `commission_rate` 走默认分支 = 价格×数量×费率，**漏乘 multiplier**（实测名义差 300 倍）。期货正确路径：`set_fee_config({'per_symbol': {sym: {'commission_mode': 'per_value', 'commission_rate': FEE}}})`（按 价格×乘数×数量 名义额计费，源码 `core/account.py::_calc_future_commission`）。历史期货回测若未走 `per_value`，费率项应视为≈0、结论需复核 |
| 14 | `backtest_stateful()` 默认跑 fast，报告里没有交易记录 | 源码默认 `mode='fast'`（`signals/v5/engine.py:109`）；要出报告必须显式 `mode='full'` |
| 15 | 回测报告手搭章节，缺交易记录/超额指标 | 走 `AccountAnalyzer.to_notebook()`，只加 header/footer（见 skill `ft-notebook` §0/§3） |

---

## 八、Walk-Forward —— 全样本 SR 不能作为结论

**现成入口**（signals.v5.validate，勿手搓分段）：

```python
from signals.v5.validate import validate_walkforward

rep = validate_walkforward(expr_str, data, train='2Y', test='1Y', step='6M', symbol='399317.SZ')
# → {'windows': [...], 'mean_sharpe': ..., 'stability': ...}
```

**分工：fast 扫窗，full 定论** —— `validate_walkforward` 内部用 `mode='fast'`（窗口快筛稳定性足够）；
入选结论必须用 full 复核（§一：结论只引用 full）。

用户经验：`05-a 冠军 ts_rsq(VOLUME,10)` 全样本 1.047 → WF 后 **0.567 塌方**——**全样本 SR 不能作为结论，WF 是唯一尺子**。

**探索结论 → 正式回测的心法**（完整可跑示例见 `references/backtest_templates.py`：模板 A 择时 / B 向量 / C 权重回调 / D WF 分段）：
信号对齐（T 收盘信号 → T 收盘调仓，勿多余 shift）· 显式 `set_fee_config` · 下单判空 + `try/except`（详见坑表 #2/#1/#4）。

---

## 九、交付前自检清单

- [ ] 结论用的是 **full**（fast/vector 只用于筛选）
- [ ] 显式设了费率（指数用 ETF 档万3，个股才加千1印花；期货走 `per_value`）
- [ ] 信号对齐检查：挂载日期 ≤ 计算窗口；`sig` 的 key 已转 `.date()`
- [ ] 下单已判空 + `try/except`（股票资金不足会抛 `ValueError`）
- [ ] 报告走 `AccountAnalyzer.to_notebook()`，`base_dir` 显式
- [ ] header 只写策略自述，没有重复 KPI
- [ ] 有基准时，报告含「策略 vs 基准」对比表 + 超额 5 行
- [ ] 关键结论经过 WF（`validate_walkforward`）并用 full 复核

---

## 参考（路径相对 ft2 仓库根）

- 官方文档：`core/AI.md`（core）、`factor/AI.md`（factor v61）、`signals/AI.md`（signals v5，§五 SigEngine）
- 源码：`core/engine.py`（Engine）、`core/backtest.py`（Backtester/VectorBacktester）、`core/analyzer.py`（AccountAnalyzer + @metric）、`signals/v5/validate/walkforward.py`（validate_walkforward）
- 可跑模板：`references/backtest_templates.py`
- 报告图表规范：skill `ft-notebook`
