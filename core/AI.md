# core 模块 - AI 快速上手

> 回测引擎核心 + HTML 报告（已融合 notebook 模块）
>
> **版本：v3.3 | 更新日期：2026-09-21**
>
> ⭐ **对齐现状（架构 / 算法 / 函数 × gm 的三维全景 + 差异定性 + 复核工具）见
> `docs/ft2与掘金gm对齐全景对照.md`（唯一索引）**——凡"要不要跟 gm 对齐"的讨论先查它。

**本轮变更（2026-09-21 · 账户层收口 —— 运行时零注册 · 费率稀疏覆盖 · 去重）：**

1. **`register_contract` 删除（account 层）**：合约规格只能**构造期**声明（`future_config['contracts']`）——迁移 `engine.account.register_contract(sym, m, r)` → `Engine(..., future_config={'contracts': {sym: {'multiplier': m, 'margin_ratio': r}}})`。`Backtester.register_contract()` **保留**（配置期语法糖，`run()` 前调用）
2. **互斥变结构性保证**：连带删除 `_credit_engaged` ⇒ "先用两融（无感）、再注册合约账务"的绕过路径不再可达（规格构造期固定 + credit 侧 `_has_contract` 守门）
3. **`shortable_spec()` 内联删除**：`_get_contract` 第四级（`futures` 型指数）直接构造 `ContractSpec`；迁移 `shortable_spec(sym, m, r)` → `ContractSpec(symbol=sym, multiplier=m, margin_ratio=r)`
4. **费率稀疏覆盖**：新增 `DEFAULT_FEE_CONFIG` + `_normalize_fee_config` —— 不传 = 零费基线；给多少算多少、缺失键补默认、断外部引用（**不做键白名单**：拼错的键静默走默认，配置后请核对数字）；三入口接入（AccountManager / FastAccount / VectorBacktester）
5. **`_get_lot_size` 上提 `_OrderMixin`**：两账户副本逐字相同 → 单点共享
6. **`DEFAULT_FUTURE_MARGIN_RATIO = 0.10`** 具名常量替换三级 fallback 的硬编码；**`futures` 型指数兜底仍 `1.0` = 1:1**（零数字变化，要杠杆用旋钮 `future_config['default_margin_ratio']`）
7. 验证：14 项探针全绿（指数做空 nav `+3157.89` 逐位 · account_type 44/44 · credit 38/38 · 规范 24/24 · fee_sparse 6/6 · margin 6/6 · smoke · matrix · percent-close · planA · mixed · fpnl · e2e · excel×2）
8. **应用端适配（账户参数透传，2026-09-21）**：`SigEngine.backtest / backtest_stateful` 尾部新增 **`engine_kwargs`**（Engine 构造参数原样透传 = `account_type` / `credit_config` / `future_config` 的统一入口；优先级 **显式 `future_config` > `engine_kwargs['future_config']` > 兜底声明**；基准 Engine 同步透传 = 同口径对比）· **`Engine.__init__` 补 `credit_config` 透传**（此前只有 AccountManager 直构能传）· **`Backtester.set_credit_config()`** 新增。因子轮动类入口（factor/v6 · pms/v1）按"多头为主"暂不提供 —— 需要时同法补（1 参数 + N 处构造点）。验证：`tmp/_engine_kwargs_probe.py` 12/12 + 存量 11 探针全绿 + nav 逐位一致
9. **信号语义简化（[破坏性] 2026-09-21）**：**删除 `allow_short` 开关** —— `SigEngine` 统一三态：`+1` 持多 / `-1` 持空 / `0` 空仓；**连续指标信号（zscore/slope/roc…）由回测入口统一归一化**为 `±1/0`（`np.sign` + `|sig|<1e-12` 容差）—— 调用方无需自己 `sign`，下游（方向判定 / 兜底声明 / note 记录）看到的都是规范化信号。**信号含 `-1` ⇒ 框架自动兜底声明合约口径 1:1**（触发条件由"开关"改为"信号自证"），要自定义规格/杠杆/两融走 `engine_kwargs`。**迁移公式**：原"单边多头"语义 ≡ **`signal.clip(lower=0)`**（负值→0→空仓，正值不变，逐位等价）。影响面：仓库内 `validate/*`、`search/grid` 的 docstring 示例均为比较式（输出 0/1、不含负值）⇒ 不受影响；`stateful_signal` 仍只产出 {0,1}（单边多头），要做空请直接传三态信号

**2026-09-18 变更（下单必传面规范 v3 —— 破坏性变更，调用方需适配）：**

1. **签名规范**：`order_volume/value/percent` → `(symbol, 数量, side, *, position_effect, price=0, note='')`；`order_target_*` → `(symbol, 数量, position_side, *, price=0, note='')` —— **前 3 位位置参数，其余一律关键字传参**
2. **`position_effect` 必传（keyword-only required）**：全库唯一必传下单参数——省略会产生多义（`Sell+Open`=开空 vs `Sell+Close`=平多）；省略 → 原生 `TypeError`（**刻意不用 ValueError**：调用侧 `except (ValueError, RuntimeError)` 会静默吞掉）
3. **删除 `order_type`**（回测无委托类型语义、全库零消费；原为 2026-03 引入 gm 形状时的占位参数）——传了 → `TypeError`；`TradeRecord.order_type` 字段保留（恒 `Limit`），**回执 dict 形状不变**
4. **`price` 默认改 `0`**（gm 逐字同）：`0`/`None` = 未指定 → 以当 bar 价成交（原默认 `None`，全入口 falsy 合并 ⇒ **零行为变化**）
5. **值域校验**：全品种 4 枚举值；**股票（未注册）仅 `Open/Close`**（平今/平昨 → `ValueError`）；合约 (side, effect) 组合仍走 `FUTURE_ORDER_MATRIX`
6. **位置陷阱语法级消灭**：4+ 位置参一律 `TypeError`（含旧"碰巧正确"写法）——"第 4 位是 order_type"的错位风险不再有任何静默路径
7. **迁移差异**：ft2→gm 需补 `order_type=OrderType_Limit`；gm→ft2 需删该参数（均响亮报错）。验证：规范探针 24/24 · smoke · 5 存量探针 · 双引擎真实 run 全绿，**纯股票/纯期货数字逐位不变**

**2026-09-18 追加（两融无感化 —— 注册表 → 覆盖表）：**

1. **未注册标的直接可用**：`credit_buying_on_margin` / `credit_short_selling` 不再拒绝未注册标的——规格即时回落账户级 `credit_config`（默认费率/比例 + 全部放行）；调用本身即完整声明
2. **[统一参数] `register_credit` 已删除（2026-09-18 晚）** —— 用户裁定"两融以统一参数为主，覆盖场景没有必要"：参数唯一来源 = 账户级 `credit_config`（初始化传入或运行时 `ctx.account.credit_config.update(...)`）；`default_pledge_rate` 两档折算率合并为 `pledge_rate`（0.70）。信用层仍**无感**（`credit_*` 调用即声明）；**[去资格化] 不做品种资格管理**（无 marginable/shortable 开关，想限制就在策略层不调用）
3. **判定基准迁移到台账**：`_position_nav_parts` / `_credit_liability` / `_get_available_cash` 的"信用仓"判定从注册表 → 方向/台账（未注册融券的估值、负债、冻结扣减全部正确）
4. **互斥硬闸保留并升级**：合约账务品种 ⇄ `credit_*` 双向拒绝；`register_shortable/register_contract` 排除判定扩为"注册表 **或** 台账已 engage"（拦"无感用两融后再注册合约"的绕过路径）
5. 验证：两融探针 **42/42**（场景 D 无感 · D5 互斥台账判定 · B4 互斥闸）· 规范探针 24/24 · smoke · mixed 全绿

**2026-09-18 追加 2（账户类型口径分流 + `register_shortable` 删除）：**

> **[当晚修订] 默认由 `futures` 改回 `stock`** —— 主场景 = 指数代 ETF 回测（现货语义）；
> 合约口径（指数/期货双向）改为**显式声明**。

1. **两值枚举**：`account_type='stock'`（**默认**）/ `'futures'` —— `stock` = 纯现货（指数也走现货——指数代 ETF 主场景）；`futures` = 指数/期货品种 → 合约口径、个股/ETF → 现货
2. **指数合约口径 = 显式声明**：`set_account_type('futures')` / `account_type='futures'` 后 `Sell+Open` 直接开空（免注册）；比例旋钮 `future_config['default_margin_ratio']`（默认 1.0 = 1:1 全额）
3. **删除 `register_shortable`**（account + backtest 双端，含旧名 `register_index`）——迁移：① 指数合约口径显式声明 `futures` 型 ② 自定义规格用初始化 `future_config['contracts']` ③ 单点用 `set_future_config` / `bt.register_contract`
4. **严格拒绝（无静默）**：个股 `Sell+Open`/`Buy+Close` → 拒绝并给出路；`stock` 型遇期货品种 → 拒绝；显式声明（`account_type='futures'` / `future_config`）**优先于**账户类型默认
5. ✅ **默认 = stock 零行为回归**：未声明 run 的指数 = 现货口径（与 account_type 引入前一致；无新代价）
6. 验证：账户类型探针 **44/44**（full+fast，含 D 默认段）· 全部存量探针全绿且**指数做空族显式 `futures` 声明后数字逐位一致**

**2026-09-18 追加 3（两融信用层一次构建 —— 普通 + 期货 + 两融三账务模型并存）：**

1. **账户架构**：不新增账户类 —— ~~`register_credit()` 注册两融标的（`_credit_specs`）~~ **[统一参数] 2026-09-18 晚 已删除**（参数 = 账户级 `credit_config`），与 `_contracts`（期货）分流三种账务模型（现货扣本金 / 合约保证金式 / 信用负债式）；**同 symbol 互斥**（`credit_*` 查合约账务 → 拒；[2026-09-21] 运行时注册已删 → 反方向结构性不可达）
2. **账务内核唯一化**：`_position_nav_parts()` = 全账户权益贡献唯一来源，`nav = balance + Σ nav_add − liability`（融资买入的持仓与普通持仓同分支，杠杆只进负债台账）
3. **两融 API（函数名对齐 gm credit_*；gm 两融不支持回测 → 无数值对齐对象）**：8 交易（`credit_buying_on_collateral / selling_on_collateral / buying_on_margin / short_selling / repay_cash_directly / repay_share_directly / repay_share_by_buying_share / repay_cash_by_selling_share`）+ 3 查询（`credit_get_cash / credit_get_contracts / credit_get_borrowable_instruments`）
4. **`get_account()` +3 字段**：`liability`（总负债）· `maintain_ratio`（维持担保比例）· `interest_accrued`（累计利息）—— 未启用信用层时恒 0，**现有路径逐位不变**（smoke + 3 探针验证）
5. **available 双模式口径**：普通 = `balance − used_bail − order_frozen`（信用模式另扣融券冻结所得）；信用**开仓额度** = `_calc_credit_margin()`（保证金可用余额：担保品×折算率 − 融资/融券占用 − **期货 used_bail** − 利息）；`balance` 含**融券卖出所得（冻结）**
6. Engine / 信号层零改动；利息懒计提（无逐日钩子）

**更早变更（2026-09-17）：**

1. **资金校验口径统一**：股票买入校验 / `order_percent` 股票买入截断由 `balance` 改为实时 `_get_available_cash()`（`AccountManager` + `FastAccount` + `order_percent` 共 3 处，**无条件核算**）→ 修掉"混用账户中股票买入吃掉期货保证金 → 合约端穿仓 + NAV 虚高"。纯股票账户 `available == balance` ⇒ 结果逐位不变。详见 §2.1「资金校验口径」
2. **新增输出字段（纯记录性改动，算法零改动）**：`get_account()` 新增 `market_value`（股票持仓现价市值，对齐 gm `Cash.market_value`）· `frozen` 改名 `order_frozen`（对齐 gm `Cash.order_frozen`）。`market_value` 是**仓位管理的基座**（占比 = `market_value_i / nav`）
3. **`fpnl` 口径对齐掘金**：`get_account()['fpnl']` 由「仅期货」改为 **`Σ全部持仓浮盈`（含股票）**，对齐掘金 `Cash.fpnl = sum(each position fpnl)`。
   ⚠ `fpnl` 与 `nav` **解耦** —— `nav` 的计算路径**未变**（仍用"股票现价市值 + 期货浮盈"）⇒ **回测数字逐位不变**（已用探针 + 3 条回归验证）；
   但 `nav = balance + market_value + fpnl` **不再成立**（会双算股票浮盈），正确式为 `nav = balance + Σ股票成本 + fpnl`（见下）

---

## 架构概览

```
Engine → AccountManager / FastAccount → AccountAnalyzer → Notebook → HTML
  │           │     │                           │               │
  │ 时间线驱动  │     │ 自动扣费+记录净值          │ 指标计算       │ 渲染层
  ▼           ▼     ▼                           ▼               ▼
run() →  AccountManager      run_fast() → FastAccount
全快照  ctx.account.         零快照  ctx.account.  (替换 self.account)
       order_percent()              order_percent() → 接口完全一致
                                      mark() 记录净值
  → AccountAnalyzer(account)        → AccountAnalyzer(daily_assets)

              factor/v4 EngineCore._run_vectorized()
              纯矩阵向量化, 跳过事件驱动, ~38ms/次 (73x)
                 → AccountAnalyzer(daily_assets)
```

**v3.0 更新要点（2026-08-04）——深度 B 重构 + 期货支持 + 对齐掘金 gm：**
- **持仓模型统一 `(symbol, side) → Position`**：单方向对象，股票 side=Long 恒多头，期货 Long/Short 多空独立；删除 FuturePosition 与 long_vwap/short_vwap 前缀命名
- **期货交易**：构造期 `future_config['contracts']` 声明合约规格（multiplier/margin_ratio/price_tick/exchange/delisted_date + margin_ratio_near 保证金分级），`FUTURE_ORDER_MATRIX` 校验 8 种 (side, position_effect) 组合，开仓验资/平仓盈亏结算（含乘数）、平今/平昨 FIFO
- **下单接口对齐 gm（6 个）**：order_volume/value/percent + order_target_volume/value/percent，签名 `(symbol, 数量, side, *, position_effect, price=0)`（⚠ [2026-09-18 规范 v3 修订] 原位置式 `(…, order_type, position_effect, price)` 已作废 —— `order_type` 删除、`position_effect` 必传关键字，详见 §2.2）、枚举数值与 gm 一致、**返回 `List[Dict]` 委托回报（失败返回 `[]`）**；已删除非 gm 的便捷包装（order_target_long/short/target）
- **order_percent 期货基数 = 账户净值**（对齐 gm"按总资产比例"），超出可用资金由开仓验资拦截
- **查询接口对齐 gm**：get_position()/get_orders() 返回 `List[Dict]`（空持仓 `[]`），get_account() 返回 dict（balance/nav/available/used_bail/fpnl/risk_ratio，字段对齐掘金 Cash）
- **字段命名对齐 gm**：`vwap`=加权开仓均价（Position.vwap）、`used_bail`=已用保证金（Cash.used_bail）、`fpnl`=浮动盈亏（Cash.fpnl）、`filled_vwap/filled_amount/filled_commission`（Order 回报）
- **FastAccount 期货适配**：复用 `_OrderMixin` 共享核心（保证金/手续费/持仓更新），差异仅轻量执行（不生成 TradeRecord/快照）
- **analyzer 期货多空**：`_calculate_profit` 按 `(symbol, position_side)` 维度 FIFO，盈亏含合约乘数

**v2.8 更新要点（2026-06-23）：**
- 新增品种名称表：`Engine.add_data(symbol_name=...)` 记录品种名称，`_drive_timeline` 自动注入到 `account._symbol_names`，analyzer 报告交易记录表自动显示"名称"列
- 自动适配数据源：未显式传入 `symbol_name` 时，自动从 DataFrame 的 `symbol_name`/`name` 列提取
- `add_data()` 优先顺序：显式参数 > df['symbol_name'] > df['name'] > 空
- 名称不进入 bar 数据、不进入 TradeRecord，仅作为元数据流向 analyzer 报告
- FastAccount 无名称表（`hasattr` 守卫跳过），run_fast 模式下名称不参与回测
- 名称表为空时 analyzer 不显示名称列，行为与改动前完全一致

**v2.7 更新要点（2026-06-21）：**
- factor/v4 新增 `mode='vector'`：纯矩阵向量化因子轮动，跳过 `_drive_timeline`，约 73x 快于 full
- vector 用连续权重近似（无 lot_size），适合因子扫描/GP 初筛，相对排序与 fast/full 完全一致 (r=0.9985)
- FastAccount 新增 `__slots__`，减少内存占用，加速属性查找

**v2.6 重构要点（2026-06-21）：**
- FastAccount 计算逻辑与 AccountManager 完全对齐：nav → 截断 → commission → lot_size → 扣款同一公式
- FastAccount 新增 `_latest_prices` 价格缓存：引擎每 bar 注入 bar.close，消除 `_get_price` → DataFrame 往返
- 性能实测：fast 约 8~28x 快于 full（1566天，单品种择时 25ms，5品种轮动 373ms）
- SR 偏差：单品种 < 0.000001，多品种 < 0.001；NAV 偏差：单品种 0.00 元，多品种 < 0.2%
- fast/full 统一走 `_process_order` 命名（计算逻辑一致，差异仅在 TradeRecord/快照）
- _drive_timeline 支持 fast 模式 init_snapshot，天数与 full 对齐

**v2.5 重构要点：**
- 新增 `FastAccount` 轻量账户：走 `context.data()` 缓存取价，无快照/TradeRecord
- `run_fast()` 替换 `self.account` 为 `FastAccount`，策略统一用 `ctx.account` 下单
- fast/full 下单接口完全一致：`ctx.account.order_percent(symbol, 1.0, OrderSide.Buy, position_effect=...)`（⚠ [2026-09-18 规范 v3] `position_effect` 已改为必传关键字参数，省略即 `TypeError`）
- `Engine(fee_config={...})` 构造时传入费率，full/fast 共享同一费源
- 默认费率改为零 (commission_rate=0, stamp_tax_rate=0, min_commission=0)

---

## 1. Engine — 回测引擎

```python
from core.engine import Engine
from core.storage import context
from core.account import OrderSide

engine = Engine(init_cash=1e6)  # 默认零费率
# 或自定义费率:
engine = Engine(init_cash=1e6, fee_config={'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0})
# 账户口径 / 两融 / 期货规格（5 个构造参数；[2026-09-21] credit_config 已补齐 Engine 层透传）:
engine = Engine(init_cash=1e6, account_type='futures', credit_config={'fin_rate': 0.05},
                future_config={'default_margin_ratio': 0.8})
context.mode = 'backtest'
context.subscribe('399317.SZ', '1d', count=300)

# 加载数据（DataFrame 需有 eob, symbol 列）
engine.add_data('399317.SZ', '1d', df)

# 带品种名称加载（报告交易记录表自动显示）
engine.add_data('399317.SZ', '1d', df, symbol_name='国证A指')
# 若 df 含 'name' 或 'symbol_name' 列，名称自动提取，无需显式传参

# ── full 模式: AccountManager → TradeRecord + Snapshot → AccountAnalyzer(account) ──
engine.run(MyStrategy, start_time, end_time)
from core.analyzer import AccountAnalyzer
analyzer = AccountAnalyzer(engine.account)       # Path 1: 快照模式 (全部指标)

# ── fast 模式: FastAccount → 零快照 → AccountAnalyzer(daily_assets) ──
# run_fast() 内部将 self.account 替换为 FastAccount，策略 ctx.account 透明切换
analyzer = engine.run_fast(FastStrategy(), start_time, end_time)
                                                  # Path 2: 净值模式 (仅资产指标)
```

- `Engine.timeline` 是 `OrderedDict[eob → List[bar]]`，按时间排序驱动；多频率数据共线
- 每个 bar 先入缓存（`_add_bar`），再调 `on_bar`
- `run()` / `run_fast()` 共用 `_drive_timeline()` 时间线循环，差异只在 `snapshot=True/False`
- `run_fast()` 不生成 TradeRecord/snapshots，FastAccount 自动管理仓位+费率+净值，约 8~28x 快于 full（实测）
- `ctx.account` 在 fast 模式下指向 FastAccount，接口兼容 AccountManager（order_percent/order_volume/get_position）
- 引擎在 on_bar 后自动调用 `ctx.account.mark()` 记录日末净值，策略无需手动调用
- `start/end` 自动 clamp 到时间线边界，`init_snapshot` 锚定时间线上 start 之前的真实 bar
- `run()`/`run_fast()` 入口注册 `_active_engine`，退出时恢复，支持嵌套多引擎
- `add_data(symbol_name=...)` 可传入品种名称，不传时自动从 DataFrame 的 `name`/`symbol_name` 列提取。
  名称不进入 bar/TradeRecord，仅作为元数据流向 analyzer 报告显示。

### 三种模式对比

| 模式 | 引擎路径 | 耗时 (1566天5品种) | 用途 |
|------|---------|:---:|------|
| `full` | `Engine.run()` → `_drive_timeline` → AccountManager | 2794ms | 最终验证/Notebook报告 |
| `fast` | `Engine.run_fast()` → `_drive_timeline` → FastAccount | 365ms | 通用策略/信号扫描 |
| `vector` | `EngineCore._run_vectorized()` → 矩阵运算 | **38ms** | 因子轮动GP/网格初筛 |

vector 模式仅在 `factor/v4` 可用，不经过 `_drive_timeline`，用连续权重近似（无 lot_size）。
相对排序与 fast/full 完全一致 (排名相关性 r=0.9985)，适合 1000+ 因子的快速筛选。

---

## 2. AccountManager / FastAccount — 账户管理

```python
# 策略内部通过 context.account 访问（委托到活跃 Engine 的账户）
# full 模式 → AccountManager (快照+TradeRecord)
# fast 模式 → FastAccount (零快照, 缓存取价, 自动记录净值)
def on_bar(self, context, bars):
    account = context.account

    # 下单（接口完全一致；返回 List[Dict] 委托回报，对齐 gm，失败返回 []）
    # [规范 v3] position_effect 必传（keyword-only）；不设 order_type；price 默认 0 → 当 bar 价
    receipts = account.order_percent('399317.SZ', 1.0, OrderSide.Buy,
                                     position_effect=PositionEffect.Open, note="金叉买入")  # [{symbol, volume, price, filled_volume, filled_vwap, filled_amount, filled_commission, ...}]
    account.order_volume('399317.SZ', 100, OrderSide.Sell,
                         position_effect=PositionEffect.Close)

    # 查询（返回类型对齐 gm：一律 dict / List[Dict]，字段名对齐 gm）
    account.get_position(symbol)  # List[Dict]: [{symbol, side, volume, volume_today, vwap}, ...]
    account.get_orders()          # List[Dict]: 字段对齐 gm Order (order_id/symbol/side/position_effect/volume/price/filled_volume/filled_vwap/filled_amount/filled_commission/created_at)
    account.get_account()         # {'balance','nav','available','used_bail','fpnl','risk_ratio','order_frozen','market_value',
                                  #  'liability','maintain_ratio','interest_accrued'}  ← 后 3 键 = 两融信用层（未调用 credit_* 时恒 0）
                                  #  (字段对齐掘金 Cash；恒等式各项可自证；⚠ FastAccount 仅 {'balance','nav'} 两键)
```

> **字段命名规范（2026-08-04 对齐掘金 myquant.cn；2026-09-17 补 `order_frozen`；2026-09-18 补信用层 3 键）**：`balance`=账面资金(Cash.balance)、`vwap`=持仓加权均价(Position.vwap)、`fpnl`=浮动盈亏(Cash.fpnl，f=floating)、`used_bail`=已用保证金(Cash.used_bail)、`order_frozen`=冻结资金(Cash.order_frozen)、`filled_commission`/`filled_amount`=成交手续费/金额(Order 回报)、`liability`/`maintain_ratio`/`interest_accrued`=总负债/维持担保比例/累计利息(信用层)。
> **下单签名（规范 v3，2026-09-18）**：前 3 位对齐掘金 `(symbol, 数量, side)`（目标持仓第 3 位用 `position_side`）；**`position_effect` 必传（关键字）**；**不设 `order_type`**（gm 侧必传 ⇒ 迁移时补，属声明差异）；`price` 默认 `0`（gm 逐字同，0/None = 当 bar 价）。

- **AccountManager**: 完整账户，快照聚合 + TradeRecord + FIFO 平仓匹配
- **FastAccount**: 轻量账户，通过 `context.data()` 缓存获取价格，自动扣费+记录净值
- `run_fast()` 时将 `self.account` 替换为 `FastAccount`，`ctx.account` 透明切换
- 费用配置：通过 `Engine(fee_config={...})` 构造时传入，full/fast 共享同一费源
- 默认费率：零费（commission_rate=0, stamp_tax_rate=0, min_commission=0）
- 交易单位：`_get_lot_size` 单点共享（`_OrderMixin`，2026-09-19 去重）：stock/etf→100，index/future→1，其他→0.1；`fee_config['lot_size']` 显式配置优先
- `TradeRecord.note`：仅 full 模式，追溯每笔交易触发原因
- FastAccount 每个 bar 通过 `update_prices(bars)` 缓存 close 价，mark()/get_account()/order_percent 零开销取价

### 2.1 期货交易（v3.0 新增）

**统一配置（方案A，无品种数据时推荐）**：`future_config` 与 `fee_config` 平级，在 `Engine()` 构造时一次传入，全品种兜底：

```python
engine = Engine(
    init_cash=1e6,
    future_config={
        'default_multiplier': 10,           # 统一乘数（必须显式给定，无通用默认）
        'default_margin_ratio': 0.10,       # 统一保证金率（国内商品/股指常见中枢 10%）
        'default_margin_ratio_near': None,  # 分级保证金上浮（不配=不分级）
        'default_price_tick': 1.0,
        'default_exchange': 'SHFE',
        'contracts': {                      # 可选：有数据的品种精确覆盖（优先于默认值）
            'IF2609.CFE': {'multiplier': 300, 'margin_ratio': 0.12},
        },
    },
)
# 解析优先级：contracts[symbol] > default_* 统一兜底（[2026-09-21] 运行时注册已删）
# 无 future_config 且未声明规格 → 拒单（返回 []）
```

**精确规格（有品种数据时）** —— 合约规格只能**构造期**声明（⚠ [2026-09-21] account 层 `register_contract` 已删除；`Backtester` 侧仍可用 `bt.register_contract(...)`，同为配置期语法糖）：

```python
from core.account import PositionSide, PositionEffect, OrderSide

engine = Engine(init_cash=1e6, future_config={
    'contracts': {
        # 优先于 default_* 兜底；键名同 ContractSpec
        # (multiplier / margin_ratio / price_tick / exchange / delisted_date / margin_ratio_near)
        'RB2510.SHF': {'multiplier': 10, 'margin_ratio': 0.08,
                       'price_tick': 1.0, 'exchange': 'SHFE',
                       'delisted_date': '2026-10-15'},
    },
})

def on_bar(self, context, bars):
    account = context.account
    # 开多 / 开空 / 平多 / 平空（side+position_effect 组合，对齐 gm）
    account.order_percent('RB2510.SHF', 0.3, OrderSide.Buy,  position_effect=PositionEffect.Open)    # 开多 30% 净值
    account.order_percent('RB2510.SHF', 0.3, OrderSide.Sell, position_effect=PositionEffect.Open)    # 开空
    account.order_volume('RB2510.SHF', 5, OrderSide.Sell, position_effect=PositionEffect.Close)      # 平多
    account.order_volume('RB2510.SHF', 5, OrderSide.Buy,  position_effect=PositionEffect.Close)      # 平空
    account.order_volume('RB2510.SHF', 5, OrderSide.Sell, position_effect=PositionEffect.CloseToday) # 平今
    # 目标持仓（position_side 指定方向，自动先平反向避免锁仓）
    account.order_target_volume('RB2510.SHF', 4, PositionSide.Long)
    account.order_target_percent('RB2510.SHF', 0.5, PositionSide.Short)
```

**期货账务模型（保证金不进出 balance，NAV = balance + 股票市值 + 浮盈）：**

| 字段 | 口径 |
|------|------|
| `balance` | 账面资金 = 初始 + 已实现盈亏 - 手续费，保证金不进出 |
| `market_value` | **股票持仓现价市值** = Σ股票(volume × price)（对齐 gm `Cash.market_value`；期货不贡献市值、只贡献 `fpnl`） |
| `used_bail` | 已用保证金（遍历持仓按现价动态计算，支持 margin_ratio_near 分级） |
| `fpnl` | 浮动盈亏 = **全部持仓**之和（含股票，对齐掘金 `Cash.fpnl = sum(each position fpnl)`）<br>⚠ 与 NAV **解耦** —— NAV 只用**期货**部分（股票浮盈已含在市值里） |
| `order_frozen` | 冻结资金（对齐 gm `Cash.order_frozen`，官网原文即"冻结资金"；当前恒为 0） |
| `available` | balance - used_bail - order_frozen（**不含浮盈**） |
| `nav` | balance + 股票现价市值 + 期货浮盈（真实权益）<br>⚠ **不可写** `balance + market_value + fpnl`（`fpnl` 含股票 ⇒ 双算），正确恒等式见下 |

**字段层级（一眼看清谁包含谁）：**

```
nav（总权益）──┬─ balance（现金）
               │     ├─ available    ← 能自由动用
               │     └─ used_bail    ← 被期货保证金锁住（仍是你的钱）
               ├─ 股票现价市值      ← 对应 `market_value` 字段（= 股票成本 + 股票浮盈）
               └─ 期货浮动盈亏
```

- `nav` 的**三个加数**：`balance` + **股票现价市值** + **期货浮盈**
- ⚠ `used_bail` / `order_frozen` **不在 `nav` 公式里** —— 它们是 `balance` 的**内部划分**（与 `available` 平级），
  只回答"这笔现金能不能动用"，不参与权益计算 ⇒ **不存在保证金双算**
- ⚠ **股票浮盈不单列进 NAV**，隐含在市值里 —— 股票全额买入、成本已从 `balance` 扣走（现价市值直接计入即可）；
  **期货**成本不从 `balance` 扣 ⇒ 加名义市值会双算，只能加相对开仓价的差额
  ⇒ 两种标的的差异是**两套账务模型的必然结果**（现货"扣本金" vs 合约"只标记"），非刻意设计
- ⚠⚠ **`fpnl` 字段与 NAV 解耦**（2026-09-17）：`fpnl = Σ全部持仓浮盈`（**含股票**，对齐掘金、可加总），
  而 NAV 只用**期货**浮盈 ⇒ **不可写 `nav = balance + market_value + fpnl`**（会双算股票浮盈）；
  正确恒等式见下（用"股票成本"而非"市值"）

> 例：初始 100 万 → 期货开空占用保证金 35 万 + 股票买入 50 万
> `balance 500,000 + 股票成本 500,000 + fpnl 0 = nav 1,000,000`；`available = 500,000 − 350,000 = 150,000`

**账目恒等式（2026-09-17；`fpnl` 改含股票后 nav 表达式随之调整）：**

```
nav       = balance + Σ股票成本 + fpnl       Σ股票成本 = Σ(get_position() 的 vwap × volume)
available = balance - used_bail - order_frozen
```

> 用途：`available` 那条**在 `get_account()` 返回值内即可对账**；
> `nav` 那条的"股票成本"原料在 `get_position()` 里（`vwap` × `volume`）——
> ⚠ `market_value` **不能**代入该式（它含股票浮盈，会与 `fpnl` 双算）。
> `market_value` 同时是**仓位管理**的基座（占比 = `market_value_i / nav`）。

**资金校验口径（2026-09-17 统一）—— 股票 / 期货 / 混用账户共用同一条公式：**

| 场景 | 口径 |
|------|------|
| 股票买入校验、`order_percent` 股票买入截断 | **实时** `_get_available_cash()` |
| 期货开仓验资 | **实时** `_get_available_cash()` |
| `get_account()['available']` | **快照**（滞后 ≥1 bar），"当时可见信息"视图 |

- `_get_available_cash() = balance - used_bail - order_frozen`，对**纯股票 / 纯期货 / 混用**三种账户同时成立：
  股票占用体现为 `balance` 减少（买入扣本金），期货占用体现为 `used_bail` 上升（balance 不减）
- ⚠ **必须无条件核算**：`available ≤ balance` ⇒ "余额充足"**不能**推出"可用充足"。只在 `balance < cost` 时才查
  available 会漏掉 `available < cost ≤ balance` 的**中间地带** —— 正是"混用账户买满仓"的情形（已用探针 `tmp/_mixed_account_cash_probe.py` 用例④固化）
- 核算成本：账户**有合约持仓**时每笔股票买入多一次持仓遍历取价；纯股票账户 `_get_used_bail()` 对每个持仓
  立即 `continue` 短路 ⇒ 开销近似为零
- **不含浮盈**（CTP 口径：浮盈结算前不可用于开仓）→ 禁止浮盈加仓；含浮盈的权益口径是 `nav`
- ⚠ 策略**不要**用 `get_account()['available']` 反推"还能买多少手"（拿到的是滞后值），算手数走 `order_target_*` 系列
- **只保留一个"可用"字段**：`available`（可用资金 = 可用保证金，资金口径同义，对齐掘金公开 API 只暴露 `available`）；
  品种相关的"还能开多少名义仓"用方法算（`available / (price × multiplier × margin_ratio)`），不设字段
  —— 因不同品种 margin_ratio 不同，"可用保证金"若指名义额度则归一不成单值

**下单返回（对齐 gm `List[Dict]`）：**
- 成功：`[{symbol, side, position_effect, position_side, order_type, volume, price, filled_volume, filled_vwap, filled_amount, filled_commission, created_at}]`
  （`order_type` 恒为 `Limit`：ft2 不设该下单参数，字段保留以维持 gm Order 回报形状）
- 失败（校验/资金/持仓不足）：`[]`
- FastAccount 轻量构造同构 dict（无 TradeRecord）

### 2.2 账户类型 — `stock`（默认）/ `futures`（显式）（[2026-09-18] 由 `register_shortable` 演进；当晚修订默认）

```python
from core import Backtester, OrderSide, PositionEffect, Engine

# ① 默认即 stock 型：指数代 ETF 回测（现货语义）——长仓 Buy+Open 直接可用
analyzer = (Backtester().set_init_cash(1e6)
            .add_data('399317.SZ', df)
            .run(LongStrat, start, end, mode='fast'))

# ② 指数做空 / 期货口径：显式声明 futures 型（其后指数免注册、Sell+Open 直接可用）
bt.set_account_type('futures')      # 指数→合约口径、个股→现货（现金）；期货品种可用
# 不做任何声明 = stock：指数也走现货；期货品种拒绝

# ③ 比例旋钮 / 任意品种自定义规格（初始化配置，运行时零注册）
Engine(init_cash=1e6, future_config={
    'default_margin_ratio': 1.0,   # 指数默认保证金比例（默认 1.0 = 1:1 全额，无杠杆错觉）
    'contracts': {'600000.SH': {'multiplier': 1, 'margin_ratio': 1.0}},  # 给个股开合约口径（特例）
})

# 开空 / 平空（position_effect 必传 · 关键字传参）
account.order_volume('000300.SH', 100, OrderSide.Sell, position_effect=PositionEffect.Open)
account.order_volume('000300.SH', 100, OrderSide.Buy,  position_effect=PositionEffect.Close)
```

- **语义（`stock` 默认）**：指数/期货默认走现货语义（指数代 ETF 主场景）；个股/ETF → **现货**（现金交易）；两融走 `credit_*`（与类型正交，去资格化后无准入门槛）
- **`futures` 型（显式声明）**：指数/期货品种 → **合约口径**（保证金、双向、无印花；`Sell+Open` 即开空，免注册）；个股/ETF 仍走现货——用于指数做空 / 多空对冲 / 期货研究
- **个股做空**：主通道 = `credit_*`（两融，负债式）；要按合约口径 → 初始化 `future_config['contracts']` 显式声明（**显式声明优先于账户类型**）
- **严格拒绝（无静默路径）**：个股 `Sell+Open`（开空）/ `Buy+Close`（平空）→ 明确拒绝并给出路；`stock` 型遇期货品种 → 拒绝
- ✅ **默认 = stock（[当晚修订]）**：未声明 run 的指数 = 现货口径（与 account_type 引入前为零行为回归）；做空/期货 → 显式 `set_account_type('futures')`（或 `future_config['contracts']` 单点）
- **删除**：`register_shortable`（含旧名 `register_index`，account + backtest 双端，硬删除不留别名）——迁移 = ① 指数无需任何调用 ② 自定义规格用 `future_config['contracts']` ③ 整 run 用 `set_account_type`
- ⚠ **同账户混用"股票多头 + 合约空头"**（如个股多头 + 指数空头对冲）：两侧共用同一实时可用资金 —— 合约保证金会**真实约束**股票买入、反之亦然（2026-09-17 修复；探针 `tmp/_mixed_account_cash_probe.py` 固化）。单池纪律汇总见 `docs/后续升级ft2.core的账户管理.md` §十八
- 探针：`tmp/_account_type_probe.py`（22 用例 × full/fast = 44，含 D 默认段）· `tmp/_index_short_probe.py`（做空全链路）
- ⚠⚠ [规范 v3] 2026-09-18 **`position_effect` 必传（keyword-only required）** —— 全品种（含股票）省略 → 原生 `TypeError`；
  值域：全品种 4 枚举值，**股票仅 `Open/Close`**（平今/平昨 → `ValueError`）。**位置陷阱已语法级消灭**：4+ 位置参一律 `TypeError`
  （旧"第 4 位 = order_type"错位写法与"碰巧正确"写法均无静默路径）。
  探针：`tmp/_order_api_spec_probe.py`（12 用例 × full/fast）· 迁移差异细则见 `docs/ft2与掘金gm对齐全景对照.md` §3.1
- `price_tick` / `exchange` / `margin_ratio_near` 未暴露：前两者是纯交易规则元数据（回测按市价成交、时段由数据 `eob` 驱动），后者只对**有交割日**的期货合约生效（指数无交割日 → 恒用基准费率）；真做期货合约请用构造期 `future_config['contracts']`（或 `bt.register_contract`）

### 2.3 两融信用层 — `credit_*`（2026-09-18 新增；[统一参数] 晚：`register_credit` 已删除）

```python
# 参数 = 账户级统一（替换原 register_credit）：初始化 credit_config 或运行时 update
# Engine(init_cash=1e6, credit_config={'fin_rate': 0.05})
account.credit_buying_on_collateral('600000.SH', 10_000, price=10.0)    # 担保品买入（自有资金）
account.credit_buying_on_margin('600000.SH', 10_000, price=10.0)        # 融资买入（杠杆，balance 不动）
account.credit_short_selling('600000.SH', 10_000, price=10.0)           # 融券卖出（做空，卖出所得冻结）
account.credit_repay_share_by_buying_share('600000.SH', 10_000, price=9.5)  # 买券还券
account.credit_get_cash()   # asset/liability/marginavl/ftotaldebts/dtotaldebts/maintain_ratio/...
```

- **三种账务模型一个恒等式**：`nav = balance + Σ nav_add − liability`；
  `liability = Σ融资本金(含利息) + Σ融券现价市值 + Σ融券利息`。
  融资买入的持仓与普通持仓**同分支**（杠杆只在负债台账）；融券空头的权益变动由负债端承担（balance 已含冻结卖出所得）
- **利息懒计提**：`principal × rate × 自然日 / 360`，在开仓/还款/还券/快照/查询时机断点计提
  （principal 变更点即断点，数值精确）；无引擎日期（`context.now` 缺失）时恒 0
- **风控**：`maintain_ratio = (nav + liability) / liability`；低于 `warn_line`(1.5) 打印警告、
  低于 `close_line`(1.3) **拒绝新开信用仓**（不模拟强平）
- **available 双模式口径**（⚠ 同名不同义）：担保品买入走 `_get_available_cash()`（**台账非空**时扣融券冻结所得）；
  融资/融券**开仓**额度走 `_calc_credit_margin()`（必扣期货 `used_bail` —— 单账户资金池只有一笔）
- **普通 `order_*` 在信用标的上 = 担保品买卖**（Long 侧）；融券开平必须走 `credit_*`
  （对齐 gm"两融是独立函数集"的设计；融券持仓不接受普通 Sell）
- **[无感化+去资格化+统一参数] 2026-09-18：`credit_*` 无任何准入门槛与资格检验** —— 任何标的
  直接可用（规格即时取账户级 `credit_config`，**唯一参数来源**；`register_credit` 已删除）。
  判定基准 = **台账** ⇒ 融券的负债/冻结/估值精确
- **互斥硬闸（不可放宽）**：合约账务品种 ⇄ `credit_*` 双向拒绝；互斥判定 = **台账已 engage**
  （拦"先用两融（无感）、再注册合约账务"的绕过路径；`credit_*` 侧查 `_has_contract` 兜另一方向）
- **查询口径**：`credit_get_contracts` = 逐笔负债台账；`credit_get_borrowable_instruments` = **恒返回 []**
  （回测无名单/资格概念——保留函数名对齐 gm 接口面）
- 不调用任何 `credit_*` 时信用层完全不激活 ⇒ 现有股票/期货路径**逐位不变**（已回归验证）

---

## 3. AccountAnalyzer — 分析器

```python
from core.analyzer import AccountAnalyzer

# ── 两种输入路径 ──

# Path 1: 快照模式 (full 回测) — 全部指标可用
analyzer = AccountAnalyzer(account=engine.account)
# _daily_assets ← _aggregate_daily_assets(snapshots)
# _trade_profits ← _calculate_profit(trade_records)   # [v3.0] 期货多空按 (symbol, position_side) FIFO，盈亏含合约乘数

# Path 2: 净值模式 (fast 回测 / 外部数据) — 仅资产指标可用
analyzer = AccountAnalyzer(daily_assets={date(2024,1,2): 1e6, ...})
# _daily_assets ← 直接赋值, _trade_profits = []

# 两种路径均归一到 Dict[date, float]，返回同一套 @metric 指标
# fast 模式下交易指标 (胜率/盈亏比等) 返回 None
```

### 3.1 指标定义：@metric 装饰器

**所有指标通过 `@metric` 声明元数据，一处定义全局生效：**

```python
@metric(name='夏普比率', group='风险', fmt='.2f', order=30)
def sharpe_ratio(self): return 0.57  # 纯数字

@metric(name='年化波动率', group='风险', fmt='.1%', order=20)
def volatility(self): return 0.125  # 输出显示 12.5%
```

| 参数 | 说明 | 默认 |
|------|------|------|
| `name` | 展示名 | 函数名 |
| `group` | 分组：`收益`/`风险`/`交易` | `''` |
| `fmt` | 输出格式：`.1%` 百分比 / `.2f` 数值 / `.1f` | `.2f` |
| `desc` | 描述（显示在 notebook metric-desc） | `''` |
| `order` | 组内排序 | `99` |

**新增指标只需加 `@metric`，`to_notebook/to_excel` 自动拾取。**

### 3.2 统一收集

```python
analyzer.metrics()  # → Dict[name → {name, value, group, desc, fmt, order}]
                    #    一次调用收集所有 @metric 方法结果
```

### 3.3 输出

```python
# Notebook 交互式报告（推荐，自动保存 HTML）
analyzer.to_notebook("策略回测")
# 内部: Notebook(title) → 构建 cells(指标表格/净值图/交易记录) → Jinja2 渲染 → 输出 .html

# 带自定义内容的报告（header/footer 回调）
analyzer.to_notebook("策略回测",
    header=lambda nb: nb.markdown("## 策略参数\n- MA5/20 交叉择时"),
    footer=lambda nb: nb.markdown("## 结论\n年化超额 +5.2%"))

# header/footer 支持完整 Notebook API（chart/table/section 等）
def add_header(nb):
    nb.metrics({'夏普': '1.85', '胜率': '52%'}, title="核心 KPI", columns=2)

def add_footer(nb):
    with nb.section("归因分析"):
        nb.table(factor_data, columns=['日期', '因子暴露', '收益贡献'])

analyzer.to_notebook("策略回测", header=add_header, footer=add_footer)

# Excel 报告
analyzer.to_excel("策略回测")
# → Sheet1: 回测指标(分组)  Sheet2: 每日资产  Sheet3: 交易记录
```

**to_notebook() 内部渲染链路：**

```
AccountAnalyzer.to_notebook()
  ├── 1. from notebook import Notebook → nb = Notebook(title)
  ├── 2. 构建 cells:
  │     ├── nb.section("指标分析") → nb.table(指标对比/基础指标/交易指标)
  │     ├── nb.section("收益走势图") → nb.chart('perf', {xAxis+series+datazoom})
  │     └── nb.section("交易记录") → nb.table(trades, page={size:10})
  ├── 3. nb.export_html()
  │     ├── 数据序列化为 JSON-LD → 注入 <head>
  │     ├── Jinja2 渲染 template/notebook.html
  │     └── 输出到 base_dir（调用者脚本所在目录）
  └── 前端: Vue3 初始化 → ECharts 绑定 → ft-table 渲染
```

**模板文件位置：**
| 文件 | 用途 |
|------|------|
| `template/notebook.html` | Jinja2 主模板，JSON-LD 注入 + Vue3 挂载点 |
| `template/js/notebook3D.js` | Vue3 渲染逻辑（图表/表格/section 交互） |
| `template/js/notebook3D.css` | 样式 |
| `template/js/ft-table.js` | 表格 Vue 组件（冻结/分页/热力图） |
| `template/js/echarts.min.js` | ECharts 库 |

**Notebook 报告层次（to_notebook 自动生成）：**

```
策略回测报告
├── 指标分析 (section)
│   ├── 基础/交易指标 (table)
│   └── [有基准时] 策略 vs 基准对比表 (table)
├── 收益走势图 (section)
│   └── 净值曲线 / 叠加对比图 (chart:perf, height=500px, datazoom slider)
└── 交易记录 (section)
    └── 全部成交明细 (table, page=10)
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

> 每个指标返回纯数字，格式化由 `@metric(fmt=...)` 控制。新增指标只需加 `@metric`，`to_notebook/to_excel` 自动拾取。

### 3.5 时间区间切片

```python
analyzer.getTimeRange('3m')     # 近3月
analyzer.getTimeRange('1y')     # 近1年
analyzer.getTimeRange('1m', '6m', '1y', '2y', '3y', '5y', 'all')
```

### 3.6 公共查询

```python
analyzer.daily_assets          # Dict[date, nav]
analyzer.trade_profits         # List[Dict] 逐笔盈浮
analyzer.returns('1m,3m')      # 多区间收益率
analyzer.get_daily_total_assets()
analyzer.get_largest_profit_trades(5)
analyzer.get_largest_loss_trades(5)
```

### 3.7 基准对比（2026-06-02 新增）

```python
from core import BenchHolder

# 推荐：同一份 bars 跑两个策略，共享 init_snapshot(start_time-1天)，日期天然对齐
bench_engine = Engine()
# ... 加载相同数据到 bench_engine ...
bench_engine.run(BenchHolder, start_time, end_time)  # 买入持有（基准＝标的本身）
bench_analyzer = AccountAnalyzer(account)

engine.run(MyStrategy, start_time, end_time)          # 择时策略
strategy_analyzer = AccountAnalyzer(account)

# 注入基准 → to_notebook() 自动生成对比 section
strategy_analyzer.set_benchmark(bench_analyzer.daily_assets, '国证A指')
strategy_analyzer.to_notebook("策略 vs 基准")
```

**set_benchmark 接受的格式：**

| 格式 | 示例 |
|------|------|
| `Dict[date, float]` | `{date(2024,1,3): 100000.0, ...}` — 每日净值 |
| `List[Dict]` | `[{'date': date(2024,1,3), 'assets': 100000.0}, ...]` |

**对比输出内容：**

| Section | 内容 |
|---------|------|
| 对比 Table | 策略 vs 基准同构指标（收益/风险类，交易类跳过） |
| 净值叠加图 | 归一化至 1.0 的双线对比 |
| 超额累计曲线 | 每日超额累计乘积，起点=1.0 |
| 超额指标 | 超额收益、年化超额、信息比率、跟踪误差、日超额胜率 |

**对齐机制：**
- 双方共用引擎 `init_snapshot(start_time - 1 day)` → `dates[0]` 恒为初始资金
- 策略盘中交易 vs 基准前收盘价入场 → 超额 metric 在交集日期计算，严格对齐
- 外部基准数据缺少 init 日期时，自动向前扩展首日值补齐

### 3.8 Notebook 直接使用（高级）

当 `to_notebook()` 的预置结构不够用时，可直接操作 Notebook 构建自定义报告：

```python
from notebook import Notebook

nb = Notebook("自定义分析报告")

# 顶层 KPI 卡片
nb.metrics({'总收益率': '45.2%', '夏普比率': '1.85', '最大回撤': '-12.5%'},
           title="核心指标", columns=4)

# Section 层次组织
with nb.section("收益分析"):
    nb.chart('line', {'xAxis': dates, 'series': [...]},
             title='净值曲线', height='400px',
             series_opts={'is_smooth': True})

with nb.section("风险分析"):
    nb.chart('line', {'xAxis': dates, 'series': [{'name': '回撤', 'data': dd}]},
             title='回撤序列')

with nb.section("交易明细", collapsed=True):
    nb.table(trades, columns=['日期', '标的', '方向', '价格', '数量'],
             freeze={'left': 1}, page={'size': 20})

nb.export_html()  # → 输出到当前脚本所在目录
```

**Notebook 核心 API 速查：**

| 方法 | 用途 | 示例 |
|------|------|------|
| `nb.metrics(data, title, columns)` | KPI 指标卡片 | `List[Dict]` 或 `Dict`，支持 `color` |
| `nb.table(data, columns, title, **opts)` | 数据表格 | `freeze`/`heatmap`/`page` 配置 |
| `nb.chart(type, data, title, height, **opts)` | 图表 | `line`/`bar`/`area`/`scatter`/`kline`/`pie`/`heatmap` |
| `nb.chartg(type, data, height, **opts)` | Grid 累加图表 | 多图共享时间轴纵向堆叠 |
| `nb.section(title, collapsed)` | 章节容器 | `with nb.section(...)` 上下文管理器 |
| `nb.text/markdown/code/divider/html` | 文本/布局 | 补充说明、分隔线、原始 HTML |
| `nb.pyecharts(chart, title, height)` | pyecharts 原生 | 当 chart() 封装不够用时 |

**数据格式规范（关键）：**
- 图表标准格式：`{'xAxis': [...], 'series': [{'name': '...', 'data': [...]}]}`
- 图表也支持 DataFrame（line/bar/area: 第一列→xAxis, 余列→series；kline: 自动识 OHLC 字段）
- scatter **不支持** DataFrame，必须传 dict（`series[0].data` 为 `[[x,y], ...]`）
- xAxis 数据原样透传，前端不做日期格式转换

**表格增强选项：**
- `freeze={'left': 2}` — 冻结前 2 列（标识列固定）
- `heatmap={'start': 2, 'axis': 'column'}` — 数值列着色（红涨绿跌）
- `page={'size': 20}` / `page=False` — 分页控制（≤20 行建议禁用）

**品种名称列（交易记录自动显示）：**
- 使用 `Engine.add_data(symbol_name=...)` 传入了品种名称，或 DataFrame 含 `name`/`symbol_name` 列时，
  analyzer 自动在交易记录表插入"名称"列（冻结在标的代码右侧）。
- 名称表为空时 `to_notebook/to_excel` 不显示该列，行为与改动前完全一致。
- 名称仅作为元数据流向报告，不写入 bar 数据 / TradeRecord / 策略逻辑。

---

### 变量命名规范（回测引擎）

| 场景 | 规范写法 | 避免写法 |
|:-----|:---------|:---------|
| OHLCV 数据 | `data` | `df` / `klines` / `ohlcv` |
| 品种代码列表 | `symbol`（单） / `symbols`（多） | `code` / `ticker` |
| 回测结果 | `analyzer` | `result` / `r` / `bt` |
| 策略类 | `MyStrategy` 或 `类名+Strategy` | 匿名类（除非内部内联） |
| 引擎实例 | `engine` | `eng` / `e` |
| 账户对象 | `account`（通过 `ctx.account`） | `acct` |
| 费率配置 | `fee_config` | `fees` / `commission` |
| 品种名称表 | `symbol_names` 或 DataFrame `name` 列 | 单独传参 |
| 基准标签 | `bench_label` | `benchmark` / `bench` |

## 关键设计原则

1. **计算层返回纯数字，呈现层负责格式化** — 方法返回 `0.159`，`fmt='.1%'` 控制输出 `15.9%`
2. **`@metric` 声明式驱动** — 指标元数据集中管理，输出层零硬编码
3. **引擎天然防未来** — `eob` 时间线 + `context.now` 保证每时刻只能看到 ≤当前的数据
4. **频率无限制** — `freq` 是纯字符串 key，支持 `'1d'`/`'m10'`/`'my_signal'` 等任意自定义频率；多频数据共线推进
5. **三种回测模式** — `full` (AccountManager, 精确), `fast` (FastAccount, 8~28x), `vector` (矩阵运算, 73x)
   - full: 完整 TradeRecord + snapshots，用于最终验证和报告
   - fast: 事件驱动 + 价格缓存，通用策略兜底
   - vector: 跳过事件循环，仅 factor/v5（冻结）因子轮动，适合扫描/GP 初筛
6. **初始快照独立** — `init_snapshot(start_time前一根真实bar)` 作为 `snapshots[0]`，分析层零推断、零补偿
7. **缓存实例化隔离** — `_cache`/`bar_data_set`/`account` 归 Engine 实例所有，多引擎天然隔离，无需 `account.reset()`
8. **基准＝真实策略** — `BenchHolder` 走与主策略相同的引擎+数据+账户通道，对比结果无偏差
9. **Notebook 渲染层内聚** — `analyzer.to_notebook()` 内部完成全链路；支持 `header/footer` 回调扩展
10. **期货账务模型** — 保证金占用不进出 balance（NAV = balance + 浮盈），used_bail/fpnl 由持仓动态计算，持仓期权益正确
11. **对齐掘金 gm** — 账户/交易接口的命名、枚举数值、返回类型（`List[Dict]`）与 gm 一致，策略代码可在 gm/ft2 间迁移

---

## 文件清单

```
core/
├── engine.py          # 回测引擎 (Engine + timeline 驱动，run/run_fast)
├── account.py         # 账户管理 (AccountManager + FastAccount + Position/ContractSpec + _OrderMixin + 枚举/BenchHolder)
├── analyzer.py        # 分析器 (AccountAnalyzer + @metric + to_notebook/to_excel)
├── storage.py         # 数据存储 (context 上下文)
├── symbol_classifier.py # 品种分类
├── __init__.py        # 统一导出
└── AI.md              # 本文件

notebook/              # Notebook 渲染模块（core 内部依赖）
├── notebook.py        # Notebook 主类 (cell 构建 + Jinja2 渲染)
├── cell.py            # Cell/Section 数据类 + CellBuilder + 图表构建器
├── min_pyecharts.py   # 精简 ECharts option 构建器 (668行)
└── __init__.py

template/              # HTML 模板（Jinja2 + Vue3 前端）
├── notebook.html      # 主模板 (JSON-LD 注入 + Vue3 挂载)
└── js/
    ├── notebook3D.js  # Vue3 渲染逻辑
    ├── notebook3D.css # 样式
    ├── ft-table.js    # 表格组件
    └── echarts.min.js # ECharts 库
```
