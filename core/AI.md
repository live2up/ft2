# core 模块 - AI 快速上手

> 回测引擎核心 + HTML 报告（Notebook 渲染层在 `notebook/`，本文件只覆盖 analyzer 相关用法）
>
> **版本：与 `AGENTS.md` 同步（core v3） | 文档更新：2026-11-16**（core 无内部版本常量，v3.x 只是文档代号；以 AGENTS 口径为准）
>
> 本文件**只描述当前状态与用法规范**，不维护变更历史（历史见 git log）。
>
> ⭐ 权威索引：与 gm 的对齐边界见 `docs/ft2与掘金gm对齐全景对照.md`；
> 账户层历史设计推演文档**已归档、不在本仓库**（现行契约以本文 §2/§2.1/§2.3 为准）。
> 凡"要不要跟 gm 对齐"的讨论先查这两份。

## 0. 已删除 API —— 防误用清单

> 均为**硬删除**（不留别名），旧写法会**明确报错**，无静默路径。写码时若想到下列接口，按右列改。

| 已删除 | 替代写法 |
|--------|----------|
| `account.register_contract(sym, m, r)` | 构造期 `Engine(..., future_config={'contracts': {sym: {'multiplier': m, 'margin_ratio': r}}})`；`bt.register_contract(...)` **保留**（配置期语法糖，`run()` 前调用） |
| `register_shortable` / `register_index`（account + bt 双端） | 整 run 口径：`set_account_type('futures')`；单品种：`future_config['contracts']` / `bt.set_future_config(...)` |
| `register_credit(sym, ...)`（per-symbol 覆盖表） | 账户级统一参数：`Engine(credit_config={...})` / `bt.set_credit_config(...)` / `ctx.account.credit_config.update(...)` |
| `shortable_spec(sym, m, r)`（模块级工厂） | `ContractSpec(symbol=sym, multiplier=m, margin_ratio=r)`（已内联进 `_get_contract` 第四级） |
| `order_type`（下单参数） | 不传（回测无委托类型语义）；`TradeRecord.order_type` 字段保留恒 `Limit`，回执 dict 形状不变 |
| `allow_short`（`SigEngine` 开关） | 信号自证：`±1/0` 三态；原"单边多头"语义 ≡ `signal.clip(lower=0)` |
| 位置式下单 `(sym, n, side, order_type, position_effect, price)` | 规范 v3：前 3 位位置参数，其余全关键字（见 §2.2） |

---

## 架构概览

```
Engine → AccountManager / FastAccount → AccountAnalyzer → Notebook → HTML
  │           │     │                       │              │
  │ 时间线驱动  │     │ 自动扣费+记录净值        │ 指标计算       │ 渲染层
  ▼           ▼     ▼                       ▼              ▼
run() →  AccountManager      run_fast() → FastAccount
全快照  ctx.account.         零快照   ctx.account.  (替换 self.account)
       order_*()                     order_*()  → 接口完全一致
                                      mark() 记录净值
  → AccountAnalyzer(account)   → AccountAnalyzer(daily_assets)

factor/v61  FacEngine._run_vectorized()   纯矩阵向量化, 跳过事件驱动, ~38ms/次 (73x)
           → AccountAnalyzer(daily_assets)
```

**核心模型**：持仓统一为 `(symbol, side) → Position` 单方向对象 —— 股票 `side=Long` 恒多头，
期货 `Long/Short` 多空独立（无 FuturePosition、无 long_vwap/short_vwap 前缀命名）。

---

## 1. Engine — 回测引擎

```python
from core.engine import Engine
from core.storage import context
from core.account import OrderSide

engine = Engine(init_cash=1e6)  # 默认零费率
# 自定义费率 / 账户口径 / 两融 / 期货规格（构造期一次声明）:
engine = Engine(init_cash=1e6,
                fee_config={'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0},
                account_type='futures', credit_config={'fin_rate': 0.05},
                future_config={'default_margin_ratio': 0.8})

context.mode = 'backtest'
context.subscribe('399317.SZ', '1d', count=300)

# 加载数据（DataFrame 需有 eob, symbol 列）
engine.add_data('399317.SZ', '1d', df)
engine.add_data('399317.SZ', '1d', df, symbol_name='国证A指')   # 报告交易记录表显示"名称"列

# ── full 模式: AccountManager → TradeRecord + Snapshot ──
engine.run(MyStrategy, start_time, end_time)
from core.analyzer import AccountAnalyzer
analyzer = AccountAnalyzer(engine.account)       # Path 1: 快照模式（全部指标）

# ── fast 模式: FastAccount → 零快照（内部替换 self.account，ctx.account 透明切换）──
analyzer = engine.run_fast(FastStrategy(), start_time, end_time)
                                                  # Path 2: 净值模式（仅资产指标）
```

- `Engine.timeline` 是 `OrderedDict[eob → List[bar]]`，按时间排序驱动；多频率数据共线推进；每个 bar 先入缓存（`_add_bar`）再调 `on_bar`
- `run()` / `run_fast()` 共用 `_drive_timeline()`，差异只在 `snapshot=True/False`
- 引擎在 `on_bar` 后自动调用 `ctx.account.mark()` 记录日末净值，策略无需手动调用
- `start/end` 自动 clamp 到时间线边界；`init_snapshot` 锚定 start 之前的最后一根真实 bar（分析层零推断、零补偿）
- `run()/run_fast()` 入口注册 `_active_engine`、退出时恢复 ⇒ 支持嵌套多引擎；`_cache`/`bar_data_set`/`account` 归实例所有，多引擎天然隔离
- 品种名称：`add_data(symbol_name=...)` > `df['symbol_name']` > `df['name']` > 空；仅作为元数据流向 analyzer，**不进 bar / TradeRecord / 策略逻辑**；名称表为空时报告不显示该列

### 三种模式对比

| 模式 | 引擎路径 | 耗时 (1566天5品种) | 用途 |
|------|---------|:---:|------|
| `full` | `Engine.run()` → `_drive_timeline` → AccountManager | 2794ms | 最终验证 / Notebook 报告 |
| `fast` | `Engine.run_fast()` → `_drive_timeline` → FastAccount | 365ms | 通用策略 / 信号扫描 |
| `vector` | `FacEngine._run_vectorized()` → 矩阵运算 | **38ms** | 因子轮动 GP / 网格初筛 |

> **⚠️ `Backtester.run()` 只认 `'full'` / `'fast'`**（源码 `core/backtest.py:355`）。
> 传 `mode='vector'` 不会报错，会**静默落到 full**（慢约 70 倍）；向量回测走 `VectorBacktester`。
>
> **⚠️ vector 与 fast/full 的权重演化模型不同（[补充] 2026-11-16）**
>
> - `vector`：非调仓日 `current_weights` 不变 ⇒ 等价「**每日按固定权重再平衡**」
> - `fast`/`full`：持有固定股数，权重随价格漂移 ⇒ 等价「**买入持有**」
>
> 同一组持仓、同一调仓日，两者**必然产生差异**（实测 30 天 3 品种：期末差 0.22%；
> 400 天 6 品种：SR 差 0.086 / 4%）。差异大小随成分离散度增大。
>
> **选用建议**：
> - **指数池**（如 801xxx.SI，不可整手交易）→ 用 `vector`（连续权重是正确近似）
> - **股票池**（可整手交易）→ 用 `full`（买入持有 + 整手 + 资金约束）
> - 报告年化时**必须标注**用的是哪种模式。
>
> 文档原文「排名相关性 r=0.9985」只保证**相对排序**一致，**不保证绝对水平**一致。

> **费用与融券口径（[新增] 2026-11-16 P1/P2/P3/P8）**
>
> - **vector 计费**：调仓按"旧/新权重增量"分解买卖两侧，固定调仓前 `trade_nav`
>   汇总扣费（与品种遍历顺序无关）；空仓建仓、空头平仓、空翻多/多翻空均计费。
>   最低佣金仍按"汇总卖/买各一次"（逐品种粒度未启用）。
> - **vector 融券 = 研究代理**：`interest = Σ(-w for w<0) × nav_after_return × sec_rate × days/360`，
>   按**自然日**计提（周五→周一 = 3 天），开仓当日 0、当日平仓先计息再平仓。
>   **不等于** AccountManager 的融券**本金台账**（`core/account.py` 的 CreditLedger：
>   `principal × rate × days/360`，本金固定在卖出时点，不随市值漂移）；
>   分红、部分还券无对应 ⇒ **不得宣称与 fast/full 融券结果逐值一致**。
> - **负权重必须显式声明**：`run_vectorized(..., credit_config=...)` 或
>   `VectorBacktester().set_credit_config(...)`。`None`（默认）遇负权重 → `ValueError`；
>   `{}` → 默认 `sec_rate=0.086`；`{'sec_rate': 0.0}` → 显式零融券成本（研究用）。
>   纯多头组合不受影响；`factor/v61`、`factor/v6`、`pms` 未扩散该参数（只产正权重）。
> - **调仓日唯一实现**：`core.backtest.make_rebalance_set`（core / factor v61 /
>   factor v6 / pms 四端共用），字符串频率返回值恒为输入内真实交易日；
>   Scheduler 返回值经午夜归一后也须属于输入，否则 `ValueError`。
>   四端旧私有名 `_make_rebalance_set` 保留为兼容委托，新代码用公开名。

- vector 仅 `factor/v61` 提供（v61 主线 / v6 维护同构），不经过 `_drive_timeline`，用连续权重近似（无 lot_size）；
  相对排序与 fast/full 一致（排名相关性 r=0.9985），适合 1000+ 因子的快速筛选
- fast 与 full 的偏差：SR 单品种 `<1e-6` / 多品种 `<0.001`；NAV 单品种 `0` 元 / 多品种 `<0.2%`
  - [修复] 2026-10-08 sizing nav 口径统一：`order_percent` / `order_target_percent` 的手数基准改为
    **实时 nav**（`_nav_for_sizing()`），full/fast 逐日一致——此前 full 用滞后 1 bar 的快照 nav sizing，
    250 日多品种有费率轮动实测 210/251 天有偏差（max 0.171%），修复后 0 偏差（回归：`core/regression_test.py`）。
    ⚠ 副作用：full 模式"有持仓再 percent 下单"的历史回测数值随之微调（幅度 ≤0.2%/年量级）
- **纪律：`full` 模式 SR 是 ground truth**，fast 仅用于筛选，pandas 理论 SR 虚高禁止当结果

---

## 2. AccountManager / FastAccount — 账户管理

```python
def on_bar(self, context, bars):
    account = context.account          # full → AccountManager / fast → FastAccount

    # 下单（接口完全一致；返回 List[Dict] 委托回报，失败返回 []）
    # [规范 v3] position_effect 必传关键字；不设 order_type；price 默认 0 → 当 bar 价
    receipts = account.order_percent('399317.SZ', 1.0, OrderSide.Buy,
                                     position_effect=PositionEffect.Open, note="金叉买入")
    account.order_volume('399317.SZ', 100, OrderSide.Sell,
                         position_effect=PositionEffect.Close)

    # 查询（返回类型对齐 gm：一律 dict / List[Dict]，字段名对齐 gm）
    account.get_position(symbol)  # List[Dict]: [{symbol, side, volume, volume_today, vwap}, ...]
    account.get_orders()          # List[Dict]: order_id/symbol/side/position_effect/position_side/order_type/
                                  #   volume/price/filled_volume/filled_vwap/filled_amount/filled_commission/
                                  #   created_at/multiplier/note（共 15 键，见 TradeRecord.to_dict）
    account.get_account()         # {'balance','nav','available','used_bail','fpnl','risk_ratio',
                                  #  'order_frozen','market_value',
                                  #  'liability','maintain_ratio','interest_accrued'}  ← 后 3 键=信用层，未用恒 0
                                  #  ⚠ FastAccount 仅 {'balance','nav'} 两键
```

> **字段命名规范（对齐掘金 `Cash` / `Position` / `Order`）**：`balance`=账面资金 · `vwap`=持仓加权均价 ·
> `fpnl`=浮动盈亏 · `used_bail`=已用保证金 · `order_frozen`=冻结资金 · `market_value`=股票市值 ·
> `filled_commission`/`filled_amount`=成交手续费/金额（Order 回报）· `liability`/`maintain_ratio`/`interest_accrued`=总负债/维持担保比例/累计利息。

- **AccountManager**：完整账户（快照聚合 + TradeRecord + FIFO 平仓匹配）
- **FastAccount**：轻量账户（`context.data()` 缓存取价、自动扣费记净值）；与 AccountManager 共享 `_OrderMixin`，
  差异**仅在记录面**（无 TradeRecord / 无 `get_orders` / `get_account` 2 键）+ 价格源
- 费用：`Engine(fee_config={...})` 构造期传入，full/fast 共享同一费源；**默认零费**（commission_rate=0, stamp_tax_rate=0, min_commission=0）
- **费率稀疏覆盖**：`DEFAULT_FEE_CONFIG` + `_normalize_fee_config()` —— 不传 = 零费基线；给多少算多少、
  缺失键补默认、`{**}` 断外部引用。**不做键白名单**（拼错的键静默走默认，配置后请自行核对数字）
- 交易单位 `_get_lot_size`（`_OrderMixin` 单点共享）：stock/etf→100，index/future→1（**优先于 `fee_config['lot_size']`，全局整手配置不覆盖指数/期货**），其他→`fee_config['lot_size']` 或 0.1
- 品种识别：`symbol_classifier.py` = 特殊代码表（`SYMBOL_TYPE_MAP`，精确覆盖、最高优先）+ 有序正则表（`SYMBOL_RULES`，fullmatch 先命中先返回，**顺序即语义**）；通达信 880/881/999999、北证 899xxx.BJ、国证 `.CNI`、沪市 950xxx、深市 395/398/470/471/480/483/487/489/970/971/980/983/987/988/989 均判 `index`；可用 `explain_symbol()` 查看命中来源
- `.CSI/.CNI` 只认合法形态（6 位 / H+5 / CES+3 / CN+4）；非法码（`ABC.CSI`/`12345.CSI`）→ None（不猜类型）
- `TradeRecord.note`：仅 full 模式，追溯每笔交易触发原因
- 重名注意：`get_account()['available']` 是**快照值**，与内部实时 `_get_available_cash()` 不同（见 §2.1）

### 2.1 期货交易

**统一配置（方案A，无品种数据时推荐）**：`future_config` 与 `fee_config` 平级，构造期一次传入全品种兜底：

```python
engine = Engine(
    init_cash=1e6,
    future_config={
        'default_multiplier': 10,           # 统一乘数（必须显式给定，无通用默认）
        'default_margin_ratio': 0.10,       # 统一保证金率（国内商品/股指常见中枢）
        'default_margin_ratio_near': None,  # 分级保证金上浮（不配=不分级）
        'default_price_tick': 1.0,
        'default_exchange': 'SHFE',
        'contracts': {                      # 可选：有数据的品种精确覆盖（优先于 default_*）
            'IF2609.CFE': {'multiplier': 300, 'margin_ratio': 0.12},
        },
    },
)
# 解析优先级：contracts[symbol] > default_* 统一兜底（运行时注册已删）
# 无 future_config 且未声明规格 → 拒单（返回 []）
```

**精确规格** —— 合约规格只能**构造期**声明（键名同 `ContractSpec`：multiplier / margin_ratio /
price_tick / exchange / delisted_date / margin_ratio_near）：

```python
from core.account import PositionSide, PositionEffect, OrderSide

Engine(init_cash=1e6, future_config={'contracts': {
    'RB2510.SHF': {'multiplier': 10, 'margin_ratio': 0.08,
                   'price_tick': 1.0, 'exchange': 'SHFE', 'delisted_date': '2026-10-15'},
}})

def on_bar(self, context, bars):
    account = context.account
    # 开多 / 开空 / 平多 / 平空（side + position_effect 组合，对齐 gm）
    account.order_percent('RB2510.SHF', 0.3, OrderSide.Buy,  position_effect=PositionEffect.Open)    # 开多 30% 净值
    account.order_percent('RB2510.SHF', 0.3, OrderSide.Sell, position_effect=PositionEffect.Open)    # 开空
    account.order_volume('RB2510.SHF', 5, OrderSide.Sell, position_effect=PositionEffect.Close)      # 平多
    account.order_volume('RB2510.SHF', 5, OrderSide.Sell, position_effect=PositionEffect.CloseToday) # 平今
    # 目标持仓（position_side 指定方向，自动先平反向避免锁仓）
    account.order_target_volume('RB2510.SHF', 4, PositionSide.Long)
    account.order_target_percent('RB2510.SHF', 0.5, PositionSide.Short)
```

- **`order_percent` 期货基数 = 账户净值**（对齐 gm"按总资产比例"），超出可用资金由开仓验资拦截
- `FUTURE_ORDER_MATRIX` 校验 8 种 `(side, position_effect)` 组合；开仓验资 / 平仓盈亏结算（含乘数）、平今/平昨 FIFO
- `DEFAULT_FUTURE_MARGIN_RATIO = 0.10` 为期货普遍比例的具名常量；**`futures` 型指数兜底仍 `1.0` = 1:1**
  （零数字变化，要杠杆用旋钮 `future_config['default_margin_ratio']`）
- ⚠ **指数做空两条硬约束**：① 平仓必须走 `order_target_*`（`order_percent` 按 nav 比例算手数，语义不适合
  "平仓"意图；〔2026-10-08〕原"滞后 1 bar nav 致平仓不足 + 残留零散仓"的根因已随 sizing 实时化修复）
  ② `position_effect` 必传

**账务模型（保证金不进出 balance）：**

| 字段 | 口径 |
|------|------|
| `balance` | 账面现金 = 初始 + 已实现盈亏 − 手续费；**保证金不进出** |
| `market_value` | **仅股票**现价市值 = Σ股票(volume × price)（对齐 gm `Cash.market_value`） |
| `used_bail` | 已用保证金（遍历持仓按现价动态计算，支持 `margin_ratio_near` 分级） |
| `fpnl` | 浮动盈亏 = **全部持仓**之和（含股票，对齐 gm `Cash.fpnl`）<br>⚠ 与 NAV **解耦** —— NAV 只用**期货**部分 |
| `order_frozen` | 冻结资金（对齐 gm `Cash.order_frozen`；当前恒为 0） |
| `available` | `balance − used_bail − order_frozen`（**不含浮盈**） |
| `nav` | `balance + Σ股票成本 + fpnl`（真实权益） |

```
nav       = balance + Σ股票成本 + fpnl      Σ股票成本 = Σ(get_position() 的 vwap × volume)
available = balance − used_bail − order_frozen
```

- ⚠ **不可写 `nav = balance + market_value + fpnl`** —— `market_value` 含股票浮盈，会与 `fpnl` **双算**
- `used_bail` / `order_frozen` 是 `balance` 的**内部划分**（与 `available` 平级），不参与权益计算 ⇒ 无保证金双算
- 股票"扣本金"（成本已从 balance 扣走）vs 期货"只标记"（成本不扣，只能加相对开仓价的差额）
  ⇒ 两种标的的差异是**两套账务模型的必然结果**，非刻意设计
- `market_value` 同时是**仓位管理**的基座（占比 = `market_value_i / nav`）
- 例：初始 100 万 → 期货开空占保证金 35 万 + 股票买入 50 万：
  `nav = 500,000 + 500,000 + 0 = 1,000,000`，`available = 500,000 − 350,000 = 150,000`

**资金校验（股票 / 期货 / 混用账户共用同一条公式）：**

| 场景 | 口径 |
|------|------|
| 股票买入校验、`order_percent` 股票买入截断、期货开仓验资 | **实时** `_get_available_cash()` |
| `get_account()['available']` | **快照**（滞后 ≥1 bar），"当时可见信息"视图 |

- `_get_available_cash() = balance − used_bail − order_frozen`，对纯股票 / 纯期货 / 混用三种账户同时成立：
  股票占用体现为 `balance` 减少，期货占用体现为 `used_bail` 上升
- ⚠ **必须无条件核算**：`available ≤ balance` ⇒ "余额充足"**不能**推出"可用充足"。只在 `balance < cost` 时才查
  available 会漏掉 `available < cost ≤ balance` 的中间地带（正是混用账户买满仓的情形）
- 核算成本：有合约持仓时每笔股票买入多一次持仓遍历取价；纯股票账户 `_get_used_bail()` 逐仓短路 ⇒ 开销近似为零
- **不含浮盈**（CTP 口径：浮盈结算前不可用于开仓）⇒ 禁止浮盈加仓；含浮盈的权益口径是 `nav`
- ⚠ 策略**不要**用 `get_account()['available']` 反推"还能买多少手"（拿到的是滞后值），算手数走 `order_target_*`
- [新增] 2026-10-08 sizing nav 口径：`order_percent` / `order_target_percent` 的手数基准 = **实时 nav**
  （`_nav_for_sizing()` → `_calc_nav_realtime()`：`balance + Σ股票现价市值 + 期货浮盈 − 两融负债`，
  两账户单源）；`get_account()['nav']` 仍是快照视图（滞后 ≥1 bar，full 侧下单后本 bar 内不反映成交），
  仅作查询展示，**勿用作下单基准**
- **只保留 `available` 一个"可用"字段**（可用资金 = 可用保证金，同义，对齐掘金只暴露 `available`）；
  品种相关的"还能开多少名义仓"用方法算：`available / (price × multiplier × margin_ratio)`，不设字段

**下单返回（对齐 gm `List[Dict]`）：**
- 成功：`[{order_id, symbol, side, position_effect, position_side, order_type, volume, price, filled_volume, filled_vwap, filled_amount, filled_commission, created_at, multiplier, note}]`
  （共 15 键，对齐 gm Order；`order_type` 恒为 `Limit`：ft2 不设该下单参数，字段保留以维持 gm 回报形状）
- 失败（校验 / 资金 / 持仓不足）：`[]`；FastAccount 轻量构造同构 dict

### 2.2 账户类型 — `stock`（默认）/ `futures`（显式）

```python
from core import Backtester, OrderSide, PositionEffect, Engine

# ① 默认即 stock 型：指数代 ETF 回测（现货语义）——Long 侧 Buy+Open 直接可用
analyzer = (Backtester().set_init_cash(1e6)
            .add_data('399317.SZ', df)
            .run(LongStrat, start, end, mode='fast'))

# ② 指数做空 / 期货口径：显式声明 futures（其后指数免注册、Sell+Open 直接可用）
bt.set_account_type('futures')      # 指数→合约口径、个股→现货；期货品种可用
# 不做任何声明 = stock：指数也走现货；期货品种拒绝

# ③ 比例旋钮 / 任意品种自定义规格（构造期声明，运行时零注册）
Engine(init_cash=1e6, future_config={
    'default_margin_ratio': 1.0,   # 指数默认保证金比例（1.0 = 1:1 全额，无杠杆错觉）
    'contracts': {'600000.SH': {'multiplier': 1, 'margin_ratio': 1.0}},  # 给个股开合约口径（特例）
})
```

- **语义**：`stock`（默认）= 纯现货（指数也走现货 —— 指数代 ETF 主场景）；`futures`（显式）= 指数/期货品种
  → **合约口径**（保证金、双向、无印花；`Sell+Open` 即开空，免注册），个股/ETF 仍走现货
- **个股做空**：主通道 = `credit_*`（两融，负债式）；要按合约口径 → 构造期 `future_config['contracts']`
  显式声明（**显式声明优先于账户类型**）
- **严格拒绝（无静默路径）**：stock 型下个股 `Sell+Open`（开空）/ `Buy+Close`（平空）→ 明确拒绝并给出路；
  stock 型遇期货品种 → 拒绝
- ⚠ **同账户混用"股票多头 + 合约空头"**（如个股多头 + 指数空头对冲）：两侧共用同一实时可用资金 ——
  合约保证金会**真实约束**股票买入、反之亦然。单池纪律汇总见 `docs/ft2与掘金gm对齐全景对照.md` §二（历史成本拆分文档已归档，不在本仓库）
- `price_tick` / `exchange` / `margin_ratio_near` 可声明，但不参与撮合：前两者是纯交易规则元数据（回测按市价成交、时段由数据 `eob` 驱动）；
  后者只对**有交割日**的期货合约生效（指数无交割日 → 恒用基准费率）

**下单规范 v3（破坏性，调用方必须遵守）：**

```python
account.order_volume('399317.SZ', 100, OrderSide.Sell, position_effect=PositionEffect.Close)
account.order_percent('399317.SZ', 1.0, OrderSide.Buy, position_effect=PositionEffect.Open, note="金叉")
account.order_target_volume('RB2510.SHF', 4, PositionSide.Long)   # target 系列第 3 位用 position_side
```

- 签名：`order_volume/value/percent(symbol, 数量, side, *, position_effect, price=0, note='')`；
  `order_target_*(symbol, 数量, position_side, *, price=0, note='')` —— **前 3 位位置参数，其余一律关键字**
- **`position_effect` 必传（keyword-only required）**：全库唯一必传下单参数 —— 省略会产生多义
  （`Sell+Open`=开空 vs `Sell+Close`=平多）；省略 → 原生 **`TypeError`**
  （**刻意不用 `ValueError`**：调用侧 `except (ValueError, RuntimeError)` 会静默吞掉）
- **`price` 默认 `0`**（gm 逐字同）：`0`/`None` = 未指定 → 以当 bar 价成交
- **值域**：全品种 4 枚举值；**股票（未注册）仅 `Open/Close`**（平今/平昨 → `ValueError`）；
  合约 `(side, effect)` 组合走 `FUTURE_ORDER_MATRIX`
- **位置陷阱语法级消灭**：4+ 位置参一律 `TypeError`（含旧"碰巧正确"写法）⇒ "第 4 位是 order_type"的错位风险无任何静默路径
- 迁移差异：ft2→gm 补 `order_type=OrderType_Limit`；gm→ft2 删该参数（均响亮报错）。
  细则见 `docs/ft2与掘金gm对齐全景对照.md` §3.1

**账户参数透传（应用层入口）：**

```python
# signals/v5：构造参数原样透传给 Engine —— account_type / credit_config / future_config 的统一入口
SigEngine.backtest(signal, data, mode='fast', engine_kwargs={'account_type': 'futures'})
# 优先级：显式 future_config > engine_kwargs['future_config'] > 兜底声明；基准 Engine 同步透传（同口径对比）
```

- `Backtester` 侧对应：`set_account_type` / `set_credit_config` / `set_future_config` / `register_contract`（均为 `run()` 前调用）
- 因子轮动类入口（`factor/v61` · `pms/v1`）按"多头为主"**暂不提供**，需要时同法补（1 参数 + N 处构造点）
- **信号语义（`SigEngine` 统一三态）**：`+1` 持多 / `-1` 持空 / `0` 空仓；连续指标信号（zscore/slope/roc…）
  由回测入口统一归一化为 `±1/0`（`np.sign` + `|sig|<1e-12` 容差），调用方无需自己 `sign`。
  **信号含 `-1` ⇒ 框架自动兜底声明合约口径 1:1**（触发条件 = 信号自证），要自定义规格/杠杆/两融走 `engine_kwargs`

### 2.3 两融信用层 — `credit_*`

```python
# 参数 = 账户级统一：Engine(init_cash=1e6, credit_config={'fin_rate': 0.05}) / bt.set_credit_config(...) / ctx.account.credit_config.update(...)
account.credit_buying_on_collateral('600000.SH', 10_000, price=10.0)        # 担保品买入（自有资金）
account.credit_buying_on_margin('600000.SH', 10_000, price=10.0)            # 融资买入（杠杆，balance 不动）
account.credit_short_selling('600000.SH', 10_000, price=10.0)               # 融券卖出（做空，卖出所得冻结）
account.credit_repay_share_by_buying_share('600000.SH', 10_000, price=9.5)  # 买券还券
account.credit_get_cash()   # asset/liability/marginavl/ftotaldebts/dtotaldebts/maintain_ratio/...
```

- **接口面（函数名对齐 gm）**：8 交易 = `credit_buying_on_collateral` / `selling_on_collateral` / `buying_on_margin` /
  `short_selling` / `repay_cash_directly` / `repay_share_directly` / `repay_share_by_buying_share` / `repay_cash_by_selling_share`；
  3 查询 = `credit_get_cash` / `credit_get_contracts` / `credit_get_borrowable_instruments`
- **三种账务模型一个恒等式**：`nav = balance + Σ nav_add − liability`；
  `liability = Σ融资本金(含利息) + Σ融券现价市值 + Σ融券利息`。融资买入的持仓与普通持仓**同分支**
  （杠杆只进负债台账）；融券空头的权益变动由负债端承担（`balance` 已含冻结卖出所得）
- **利息懒计提**：`principal × rate × 自然日 / 360`，在开仓/还款/还券/快照/查询时机断点计提
  （principal 变更点即断点，数值精确）；无引擎日期（`context.now` 缺失）时恒 0
- **风控**：`maintain_ratio = (nav + liability) / liability`；低于 `warn_line`(1.5) 打印警告、
  低于 `close_line`(1.3) **拒绝新开信用仓**（不模拟强平）
- **available 双模式口径**（⚠ 同名不同义）：担保品买卖走 `_get_available_cash()`（**台账非空**时扣融券冻结所得）；
  融资/融券**开仓额度**走 `_calc_credit_margin()`（必扣期货 `used_bail` —— 单账户资金池只有一笔）
- **无感 + 去资格化 + 统一参数**：`credit_*` 无任何准入门槛与资格检验，任何标的直接可用
  （规格即时取账户级 `credit_config`，**唯一参数来源**）；信用仓判定 = **台账单源**
  ⇒ 融券的负债 / 冻结 / 估值精确；`credit_get_borrowable_instruments()` **恒返回 `[]`**
  （回测无名单/资格概念，保留函数名对齐 gm 接口面）
- **普通 `order_*` 在信用标的上 = 担保品买卖**（Long 侧）；融券开平必须走 `credit_*`
  （对齐 gm"两融是独立函数集"的设计；融券持仓不接受普通 Sell）
- **互斥硬闸（不可放宽）**：合约账务品种 ⇄ `credit_*` 双向拒绝。已演化为**结构性保证** ——
  合约规格只能构造期声明 + `credit_*` 侧由 `_has_contract` 守门 ⇒ "先用两融、再注册合约"不再可达
- 不调用任何 `credit_*` 时信用层完全不激活 ⇒ 现有股票/期货路径**逐位不变**
- `get_account()` 增 3 键：`liability`（总负债）· `maintain_ratio`（维持担保比例）· `interest_accrued`（累计利息）
- ⚠ **回归覆盖缺口**：`core/regression_test.py` 已覆盖 sizing / rotation / futures / snapshot / vector 融券等
  （项数以该文件 pytest 收集为准），但 **`AccountManager` 的 `credit_*` 分支仍缺回归** —— 改 `_OrderMixin` 信用分支需手测；补信用层回归是已知待办。

---

## 3. AccountAnalyzer — 分析器

```python
from core.analyzer import AccountAnalyzer

# Path 1: 快照模式 (full 回测) — 全部指标可用
analyzer = AccountAnalyzer(account=engine.account)
#   _daily_assets ← _aggregate_daily_assets(snapshots)
#   _trade_profits ← _calculate_profit(trade_records)   # 期货多空按 (symbol, position_side) FIFO，盈亏含合约乘数

# Path 2: 净值模式 (fast 回测 / 外部数据) — 仅资产指标可用
analyzer = AccountAnalyzer(daily_assets={date(2024,1,2): 1e6, ...})   # _trade_profits = []
# 两条路径均归一到 Dict[date, float]，返回同一套 @metric 指标；fast 下交易指标（胜率/盈亏比等）返回 None
```

### 3.1 指标定义：@metric 装饰器

**所有指标通过 `@metric` 声明元数据，一处定义全局生效：**

```python
@metric(name='夏普比率', group='风险', fmt='.2f', order=30)
def sharpe_ratio(self): return 0.57      # 纯数字

@metric(name='年化波动率', group='风险', fmt='.1%', order=20)
def volatility(self): return 0.125       # 输出显示 12.5%
```

| 参数 | 说明 | 默认 |
|------|------|------|
| `name` | 展示名 | 函数名 |
| `group` | 分组：`收益`/`风险`/`交易` | `''` |
| `fmt` | 输出格式：`.1%` 百分比 / `.2f` 数值 | `.2f` |
| `desc` | 描述（显示在 notebook metric-desc） | `''` |
| `order` | 组内排序 | `99` |

**计算层返回纯数字，呈现层负责格式化**；新增指标只需加 `@metric`，`to_notebook/to_excel` 自动拾取。

### 3.2 统一收集 / 3.3 输出

```python
analyzer.metrics()   # → Dict[name → {name, value, group, desc, fmt, order, method}]
                     #   单指标异常时另有 'error' 键（P9：不再静默吞噬，见 §3.4 注）

# Notebook 交互式报告（推荐，自动保存 HTML）
analyzer.to_notebook("策略回测")
analyzer.to_excel("策略回测")     # Sheet1 回测指标(分组) / Sheet2 每日资产 / Sheet3 交易记录

# header/footer 回调支持完整 Notebook API（chart/table/section 等）
def add_header(nb):
    nb.metrics({'夏普': '1.85', '胜率': '52%'}, title="核心 KPI", columns=2)

analyzer.to_notebook("策略回测", header=add_header, footer=lambda nb: nb.markdown("## 结论\n年化超额 +5.2%"))
```

**`to_notebook()` 内部链路与报告层次：**

```
AccountAnalyzer.to_notebook()
  ├── nb = Notebook(title)
  ├── cells: 指标分析(基础/交易/基准对比 table) → 收益走势图(chart:perf, datazoom) → 交易记录(table, page=10)
  ├── nb.export_html()：数据序列化 JSON-LD → 注入 <head> → Jinja2 渲染 template/notebook.html → 输出到 cwd（`base_dir` > `nb.base_dir` > cwd）
  └── 前端: Vue3 初始化 → ECharts 绑定 → ft-table 渲染
```

### 3.4 完整指标列表

| group | 指标名 | 方法 | fmt | order |
|-------|--------|------|-----|-------|
| 收益 | 累计收益率 | `return_rate()` | `.1%` | 10 |
| 收益 | 年化收益率 | `annualized_return()` | `.1%` | 11 |
| 风险 | 最大回撤 | `max_drawdown()` | `.1%` | 20 |
| 风险 | 夏普比率 | `sharpe_ratio()` | `.2f` | 21 |
| 风险 | 年化波动率 | `volatility()` | `.1%` | 22 |
| 风险 | 索提诺比率 | `sortino_ratio()` | `.2f` | 23 |
| 风险 | VaR(95%) | `var()` | `.1%` | 24 |
| 风险 | CVaR(95%) | `cvar()` | `.1%` | 25 |
| 风险 | UPI / 溃疡绩效指数 | `upi()` | `.2f` | 26 |
| 风险 | Ulcer Index | `ulcer_index()` | `.2f` | 27 |
| 风险 | Calmar / 卡尔玛比率 | `calmar_ratio()` | `.2f` | 28 |
| 风险 | 最大回撤持续天数 | `max_dd_duration()` | `.0f` | 29 |
| 风险 | 最大回撤恢复天数 | `max_dd_recovery()` | `.0f` | 30 |
| 交易 | 胜率 | `win_rate()` | `.1%` | 40 |
| 交易 | 平均盈亏比 | `avg_profit_loss_ratio()` | `.2f` | 41 |
| 交易 | 平均持仓天数 | `avg_holding_period()` | `.1f` | 42 |
| 交易 | 持仓天数比例 | `position_holding_ratio()` | `.1%` | 43 |
| 交易 | 凯利公式最优仓位 | `kelly_criterion()` | `.1%` | 50 |
| 交易 | 半凯利仓位 | `kelly_fraction()` | `.1%` | 51 |

> **指标健壮性（2026-11-16 P5/P6/P7/P9）**：
> - 回撤类统一走 `_drawdown_curve`（按 `getTimeRange` 切片惰性缓存），不要自己重算。
> - 净值首值非正 / 含 `NaN`、`±inf` 时，相关指标返回 `None`（**不静默算错**）；`max_drawdown()` 零回撤返回 `None`。
> - 基准数据坏时报告**部分降级**：对比表保留并给诊断，perf 图退回只画策略。
> - 单个指标计算出异常 → `_collect_metrics` 记 `logger.warning`，该指标结果带 `error` 键（报告不因此崩）。

### 3.5 时间区间切片 / 3.6 公共查询

```python
analyzer.getTimeRange('3m')          # 支持 '1m','3m','6m','1y','2y','3y','5y','all'
analyzer.returns('1m,3m')            # 多区间收益率
analyzer.daily_assets                # Dict[date, nav]
analyzer.trade_profits               # List[Dict] 逐笔盈亏
analyzer.get_daily_total_assets()
analyzer.get_largest_profit_trades(5) / get_largest_loss_trades(5)
```

### 3.7 基准对比

```python
from core import BenchHolder

# 推荐：同一份 bars 跑两个策略，共享 init_snapshot(start_time-1天)，日期天然对齐
bench_engine = Engine()
bench_engine.add_data(...)                            # 加载相同数据
bench_engine.run(BenchHolder, start_time, end_time)   # 买入持有（基准＝标的本身）
bench_analyzer = AccountAnalyzer(bench_engine.account)

engine.run(MyStrategy, start_time, end_time)
strategy_analyzer = AccountAnalyzer(engine.account)

strategy_analyzer.set_benchmark(bench_analyzer.daily_assets, '国证A指')   # 注入 → to_notebook 自动生成对比 section
strategy_analyzer.to_notebook("策略 vs 基准")
```

- `set_benchmark` 接受 `Dict[date, float]`（每日净值）或 `List[Dict]`（`{'date':..., 'assets':...}`）
- 对比输出：同构指标表（交易类跳过，含 5 行超额指标：超额收益 / 年化超额 / 信息比率 / 跟踪误差 / 日超额胜率）· perf 净值叠加图（归一化至 1.0；「超额」是图内默认为隐藏的 series，**没有独立的超额累计曲线章节**）
  （超额收益 / 年化超额 / 信息比率 / 跟踪误差 / 日超额胜率）
- 对齐机制：双方共用 `init_snapshot(start_time - 1 day)` ⇒ `dates[0]` 恒为初始资金；
  策略盘中交易 vs 基准前收盘价入场 ⇒ 超额 metric 在交集日期计算；外部基准缺 init 日期时自动向前扩展首日值补齐
- **基准＝真实策略**：`BenchHolder` 走与主策略相同的引擎 + 数据 + 账户通道，对比结果无偏差

### 3.8 Notebook 直接使用

`to_notebook()` 预置结构不够用时，可直接构建自定义报告（完整 API 见 **`notebook/AI.md`**）：

```python
from notebook import Notebook

nb = Notebook("自定义分析报告")
nb.metrics({'总收益率': '45.2%', '夏普比率': '1.85'}, title="核心指标", columns=4)   # 顶层 KPI

with nb.section("收益分析"):
    nb.chart('line', {'xAxis': dates, 'series': [...]}, title='净值曲线', height='400px')
with nb.section("交易明细", collapsed=True):
    nb.table(trades, columns=['日期','标的','方向','价格','数量'], freeze={'left': 1}, page={'size': 20})

nb.export_html()   # → 输出到 cwd（或 nb.base_dir / base_dir 参数）
```

- 单元类型：`nb.metrics`（KPI 卡片，支持 `color`）/ `nb.table`（`freeze`/`heatmap`/`page`）/
  `nb.chart`（`line`/`bar`/`area`/`scatter`/`kline`/`pie`/`heatmap`）/ `nb.chartg`（Grid 累加，多图共享时间轴）/
  `nb.section`（可嵌套章节）/ `nb.text`·`markdown`·`code`·`divider`·`html` / `nb.pyecharts`（原生逃生舱）
- 图表标准格式：`{'xAxis': [...], 'series': [{'name': ..., 'data': [...]}]}`；也支持 DataFrame
  （line/bar/area 首列→xAxis、余列→series；kline 自动识 OHLC 字段）；**scatter 不支持 DataFrame**，必须传 dict
- xAxis 数据原样透传，前端不做日期格式转换
- 表格增强：`freeze={'left': 2}` 冻结标识列 · `heatmap={'start': 2, 'axis': 'column'}` 数值着色（红涨绿跌） ·
  `page={'size': 20}` / `page=False`（≤20 行建议禁用）
- **品种名称列**：传了 `symbol_name`（或 DataFrame 含 `name`/`symbol_name` 列）时报告自动在标的代码右侧插入"名称"列；
  名称表为空则不显示该列，行为与未传完全一致

---

## 变量命名规范

通用命名（`data` / `panel` / `analyzer` / `signal` / `expr` / `symbols` / `extra_features`）以 **`AGENTS.md`「命名规范」** 为准，本文不重复。
本模块特有：

| 场景 | 规范写法 | 避免写法 |
|:-----|:---------|:---------|
| 引擎实例 | `engine` | `eng` / `e` |
| 账户对象 | `account`（策略内经 `ctx.account`） | `acct` |
| 费率配置 | `fee_config` | `fees` / `commission` |
| 策略类 | `MyStrategy` 或 `类名+Strategy` | 匿名类（除非内部内联） |
| 品种名称表 | `symbol_names` 或 DataFrame `name` 列 | 单独传参 |
| 基准标签 | `bench_label` | `benchmark` / `bench` |

## 关键设计原则

1. **计算层返回纯数字，呈现层负责格式化** — 方法返回 `0.159`，`fmt='.1%'` 控制输出 `15.9%`
2. **`@metric` 声明式驱动** — 指标元数据集中管理，输出层零硬编码
3. **引擎天然防未来** — `eob` 时间线 + `context.now` 保证每时刻只能看到 ≤当前的数据
4. **频率无限制** — `freq` 是纯字符串 key，支持 `'1d'`/`'m10'`/`'my_signal'` 等任意自定义频率；多频数据共线推进
5. **三种回测模式** — `full`（AccountManager，精确）/ `fast`（FastAccount，8~28x）/ `vector`（矩阵运算，73x）；
   vector 仅 `factor/v61`（v61 主线 / v6 维护同构）因子轮动，适合扫描 / GP 初筛
6. **初始快照独立** — `init_snapshot(start_time 前一根真实 bar)` 作为 `snapshots[0]`，分析层零推断、零补偿
7. **缓存实例化隔离** — `_cache`/`bar_data_set`/`account` 归 Engine 实例所有，多引擎天然隔离，无需 `account.reset()`
8. **基准＝真实策略** — `BenchHolder` 走与主策略相同的引擎 + 数据 + 账户通道，对比结果无偏差
9. **Notebook 渲染层内聚** — `analyzer.to_notebook()` 内部完成全链路；支持 `header/footer` 回调扩展
10. **期货账务模型** — 保证金占用不进出 `balance`；`used_bail`/`fpnl` 由持仓动态计算；NAV = `balance + Σ股票成本 + fpnl`
11. **对齐掘金 gm** — 账户/交易接口的命名、枚举数值、返回类型（`List[Dict]`）与 gm 一致，策略代码可在 gm/ft2 间迁移

---

## 文件清单

```
core/
├── engine.py          # 回测引擎 (Engine + timeline 驱动，run/run_fast)
├── account.py         # 账户管理 (AccountManager + FastAccount + Position/ContractSpec + _OrderMixin + 枚举/BenchHolder)
├── backtest.py        # 简化入口 (Backtester 链式配置 + VectorBacktester)
├── analyzer.py        # 分析器 (AccountAnalyzer + @metric + to_notebook/to_excel)
├── storage.py         # 数据存储 (context 上下文)
├── symbol_classifier.py  # 品种分类（识别可以、数据不行）
└── AI.md              # 本文件

notebook/              # Notebook 渲染模块（详见 notebook/AI.md）
├── notebook.py        # Notebook 主类 (cell 构建 + Jinja2 渲染)
├── cell.py            # Cell/Section 数据类 + CellBuilder + 图表构建器
└── min_pyecharts.py   # 精简 ECharts option 构建器

template/              # HTML 模板（Jinja2 + Vue3 前端）
├── notebook.html      # 主模板 (JSON-LD 注入 + Vue3 挂载)
└── js/                # notebook3D.js / notebook3D.css / ft-table.js / echarts.min.js
```
