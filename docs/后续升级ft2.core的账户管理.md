# 后续升级 ft2.core 的账户管理

> 生成日期：2026-09-16
> 触发：用户希望用指数（而非期货数据）做多空回测，探索空头策略；讨论两融是否融入账户体系
> 状态：
> - ✅ **指数做空（方案 C）已可用** —— 已实测盈亏精确，见 §十一-B
> - ✅ **Backtester 方案A 已实施** —— 幂等/配置后置/注册透传/fast 基准，9/9 验证 + 回归全绿，见 §十五
> - ✅ **[2026-09-17] `register_index` → `register_shortable`** —— 见下方「2026-09-17 变更」
> - ✅ **[2026-09-17] 资金校验口径统一** —— 股票买入不再绕过期货保证金，见下方「2026-09-17 变更（资金校验）」
> - ✅ **[2026-09-18] 下单必传面规范 v3 · 两融无感化+去资格化** —— 见 §17.11 / §17.12
> - ✅ **[2026-09-18] 账户类型（`stock` 默认 / `futures` 显式，[当晚修订]）+ `register_shortable` 删除** —— **已实施**，见 §17.13 与 §十八
> - 📐 **[2026-09-17] 标准 Account 契约已定（升级方向）** —— `get_position()` **6 字段** / `get_account()` **9 字段**（基准＝官网手册，按消费端精简），见 §十七；**已实施**：`frozen` → `order_frozen`（§17.5）· 账户层 `market_value`（§17.8）· **`fpnl` 口径对齐掘金**（§17.9，NAV 值逐位不变）；**[2026-09-19] `get_position()` 的 `price`（6 字段中的第 6）评估·不做**（纯回测无必要，见 §17.3）
> - ⏸ ~~**自动做空识别待拍板**~~ → **[2026-09-18] 被 §十八 取代**（其"Unknown 默认值"前提已被 v3 规范作废；"模型锁定"内核升级为"首单定口径 + 定格"）
> - ⏸ **两融部分待拍板 4 项**（见 §十一），方案已完整设计，未动代码
> - 📖 **gm 下单函数体系参考**见 §8.6（2026-09-16 研究补充）
> 涉及文件：`core/account.py`、`core/backtest.py`、`core/analyzer.py`、`signals/v5/expression.py`、`signals/v5/engine.py`
> 未实施事项汇总见文末「附」。

> **2026-09-17 变更：`register_index` → `register_shortable`**
> - **改名理由**：该函数实际可为**任意品种**（指数/个股/ETF）注册合约规格 —— `_has_contract` 只看 symbol 是否已注册、与品种类型无关；原名暗示只支持指数，已造成"该不该用它注册个股"的困惑
> - **签名收窄**：`(symbol, multiplier=1, margin_ratio=1.0)` —— 只暴露**影响回测结果**的字段；`price_tick` / `exchange`（纯交易规则元数据：回测按市价成交、交易时段由数据 `eob` 驱动）与 `margin_ratio_near`（仅对**有交割日**的期货合约生效，指数不触发）均移除
> - **默认值统一**：`margin_ratio` 默认 `0.10 → 1.0` —— 此前 `account.register_index(0.10)` 与 `backtest.register_index(1.0)` 不一致，同一动作走不同入口得到不同杠杆且静默生效；规格默认值**当时**收敛到模块级 `shortable_spec()`（⚠ **[2026-09-20 已删除·内联]**：该函数签名默认值从未被消费——唯一调用点三参数恒显式传入；且"1:1 全额"在 `signals/v5/engine.py::allow_short` 自动声明处另有硬编码副本 ⇒ 函数形式未真正收口。现由 `_get_contract` 第四级直接构造 `ContractSpec`，口径语义移入该处注释）
> - **迁移**（**旧名已删除、不留别名**）：`account.register_index(...)` → `account.register_shortable(...)`；`bt.register_index(...)` → `bt.register_shortable(...)`
> - ⚠ 本文档为 2026-09-16 的历史记录，**下文出现的 `register_index` 均为改名前的历史称谓**，按上表对应阅读；§15.4 的"默认值统一"待办已随之完成

> **2026-09-17 变更（资金校验）：股票买入不再绕过期货保证金**
> - **问题**：股票买入校验用 `self.balance`，但 `balance` 含期货已占用的保证金（ft2 账务模型中保证金**不进出 balance**、只记 `used_bail`）⇒ 混用账户里股票买入会**吃掉保证金** → 合约端穿仓 + NAV 虚高，且**不报错**
> - **修复**（3 处，`core/account.py`）：`AccountManager._process_order` · `FastAccount._process_order` · `order_percent` 股票 Buy 截断 → 统一改走实时 `_get_available_cash() = balance - used_bail - frozen`
> - ⚠ **必须无条件核算**：`available ≤ balance` ⇒ "余额充足"**不能**推出"可用充足"；只在 `balance < cost` 时才查会漏掉 `available < cost ≤ balance` 的**中间地带**（混用账户买满仓的情形，探针用例④已固化）
> - **兼容性**：纯股票账户 `used_bail == 0, frozen == 0` ⇒ `available == balance` ⇒ 结果**逐位不变**；纯期货 / 指数做空不受影响；**只有混用场景结果会变**（NAV 从虚高 → 正确）
> - **验证**：`tmp/_mixed_account_cash_probe.py`（新增，full + fast 双模式全绿）· `tmp/test_futures_smoke.py` 全 PASS · `tmp/_index_short_probe.py` `nav=1,003,157.89` 逐位一致
> - **口径裁定**：「可用资金」与「可用保证金」在 ft2 合并为**同一字段** `available`（资金口径同义 —— 股票占用走 `balance` 扣减、期货占用走 `used_bail`，一条公式覆盖三种账户）；掘金公开 API 同样只暴露 `available`，其 proto 内的 `enable_bail` 未公开、口径未确认。理由与三种分裂维度见 `core/AI.md` §2.1

> **速查（最小可用路径）**
> ```python
> # [2026-09-18 账户类型；（当晚修订）默认=stock] 指数做空需显式声明 futures 型（免注册做多空）
> bt.set_account_type('futures')   # 或 AccountManager(account_type='futures')：进入合约口径
> # 开空（position_effect 必传·关键字传参，见 §11-B.2）
> context.account.order_volume('000300.SH', 100, OrderSide.Sell, position_effect=PositionEffect.Open)
> # 平空
> context.account.order_volume('000300.SH', 100, OrderSide.Buy,  position_effect=PositionEffect.Close)
> ```
> 探针脚本：`tmp/_index_short_probe.py`（可复跑验证）· `tmp/_account_type_probe.py`（账户类型 44 项）

---

## 一、背景与目标

### 1.1 用户诉求

1. 不想为了测做空去获取期货数据 —— 希望**用指数直接做多空测试**，代替期货数据
2. 想让**搜索算法探索空头策略**
3. 关心**两融（融资融券）是否融入账户管理**

### 1.2 已完成的铺垫（2026-09-16 之前）

`_OrderMixin.register_index()` 已实现 —— 把指数注册为"可做空品种"，复用期货路径：

```python
context.account.register_index('000300.SH', multiplier=300, margin_ratio=0.12)
context.account.order_volume('000300.SH', 10, OrderSide.Sell, PositionEffect.Open)  # 开空
context.account.order_volume('000300.SH', 10, OrderSide.Buy,  PositionEffect.Close)  # 平空
```

配套改动：`order_volume` 分叉门控由 `_is_future()` 改为 `_has_contract()`，`_get_used_bail` / `order_target_volume` 同步跟进。

---

## 二、现状诊断：三处断点

### 2.1 断点全景

```
① 信号层   signals/v5/expression.py::stateful_signal
             └─ 只输出 {0, 1}，没有 -1 状态                    ✗ 无空头语义

② 订单转换 signals/v5/engine.py::_run_full / _run_fast
             └─ sig>0 → Buy；sig<=0 → Sell（平多）              ✗ 无 Sell+Open

③ 账户层   core/account.py::_OrderMixin
             └─ FUTURE_ORDER_MATRIX 含 (Sell,Open)=开空        ✓ 已支持
```

**结论**：账户层有能力，信号层到不了 —— 当前做空只能在**策略层手动调用** `account.order_volume()` 绕过 `SigEngine`。

### 2.2 关键代码证据

`signals/v5/expression.py:141-155`：

```python
pos, hold = 0, 0
sig = np.zeros(len(data), dtype=int)
for i in range(len(data)):
    if pos == 0 and buy_sig.iloc[i] > 0:
        sig[i] = 1   # ← 只有 0 和 1
        pos = 1
    elif pos == 1:
        if sell_trigger or timeout:
            sig[i] = 0   # ← 平仓回 0
```

`signals/v5/engine.py:100-109`：

```python
if sig > 0 and not has_pos:
    ctx.account.order_percent(symbol, 1.0, OrderSide.Buy)       # 开多
elif sig <= 0 and has_pos:
    ctx.account.order_percent(symbol, 1.0, OrderSide.Sell)      # 平多
```

### 2.3 期货账户的管理方式（现状）

```
_OrderMixin  ← 共享计算层（AccountManager / FastAccount 共用，无 __init__，靠宿主提供属性）
│
├─ 订单层（股票/期货同签名）
│   order_volume / order_percent / order_value / order_target_*
│       └─ 分叉门控：if self._has_contract(symbol)
│                       ├── 是 → _validate_future_order → _process_future_order
│                       └── 否 → _process_stock_order (hook)
│
└─ 期货层（纯计算/持仓，全部在 mixin）
    ├─ 合约规格  register_contract / register_index / _get_contract（三级解析）
    ├─ 保证金    _calc_margin / _get_used_bail / _get_available_cash（含分级）
    ├─ 手续费    _calc_future_commission（per_lot 按手 / per_value 按额）
    ├─ 合法性    FUTURE_ORDER_MATRIX（8 组合）+ _validate_future_order
    ├─ 执行      _process_future_order（保证金验仓 + 盈亏结算）
    ├─ 持仓      _update_future_position（折叠为 Position.open/close）
    └─ 记录      _record_future_trade（hook：Manager→TradeRecord / Fast→pass）
```

**账务模型**（`account.py:277-287` 原文）：

```
balance   = 账面资金，保证金不从此扣减
used_bail = 已用保证金，遍历持仓动态算
available = balance - used_bail - frozen
nav       = balance + fpnl          ← 保证金只是占用，仍在 balance 内
```

---

## 三、关键发现：融券空头 ≅ 期货空头

### 3.1 账务同构证明

```python
# 融券卖出 1 万股 @10 元
pos = Position(symbol='000300.SH', side=PositionSide.Short, vwap=10.0, volume=10000)
pos.fpnl(price=8.0)   # = (10-8) × 10000 = +20,000  ✓ 现有代码直接算对
```

| 要素 | 期货现状 | 两融需求 | 复用度 |
|------|----------|----------|--------|
| 持仓结构 `(symbol, side)` | Long/Short | 同 | **100%** |
| 开平仓矩阵 `(side, effect)` | 8 组合 | 同 | **100%** |
| 盈亏 `(vwap-price)×vol` | 有 | 同 | **100%** |
| 保证金 `used_bail` | `价格×乘数×margin_ratio` | 冻结卖出所得 | 80% |
| **负债 `liability`** | 无 | 融资本金 + 融券市值 | **新增** |
| **利息** | 无 | 按日计提 | **新增** |
| **维持担保比例** | 无 | 强平线 130% | **新增** |

### 3.2 两种记账法等价性验证

**记账法 A（严格券商口径）**：`balance` 含卖出所得，`liability` 按市值重估

```
初始 100 万，融券卖出 10 万
  开仓：balance = 110 万，liability = 10 万
  跌到 8 元：balance = 110 万，liability = 8 万 → NAV = 102 万 ✓
  还券 @8 元：balance = 102 万，liability = 0 → NAV = 102 万 ✓
```

**记账法 B（期货同构口径）**：`balance` 不含卖出所得，用 `fpnl` 表达浮盈

```
  开仓：balance = 100 万 - 手续费，used_bail = 10 万（冻结）
  跌到 8 元：fpnl = +2 万 → NAV = 102 万 ✓
  还券 @8 元：balance += 2 万 - 手续费 → NAV = 102 万 - 手续费 ✓
```

**两种等价，选 B** —— 可 100% 复用期货执行骨架。

---

## 四、统一账务模型（唯一公式）

```
NAV = balance + Σ nav_add_i − Σ liability_i
```

**四类资产口径表**（全系统唯一来源）：

| 资产类别 | 判定条件 | `nav_add` | `liability` | `used_bail` |
|----------|----------|-----------|-------------|-------------|
| 股票多头 | `side=Long` 且无台账 | `vol × price` | 0 | 0 |
| 融资多头 | `side=Long` 且有台账 | `vol × price` | `ledger.principal` | 0 |
| 期货多空 | `_has_contract()` | `fpnl` | 0 | `price×mult×ratio×vol` |
| 融券空头 | `side=Short` 且有台账 | `fpnl` | `price × vol` | 卖出所得（冻结） |

### 4.1 痛点：NAV 口径散落 3 处

同一逻辑在 3 个地方各写一遍：

```
① AccountManager.take_snapshot (L1070)     ② FastAccount.mark (L1558)
   if self._has_contract(symbol):             if self._has_contract(sym):
       total_fpnl += pos.fpnl(...)                fpnl += pos.fpnl(price, mult)
   else:                                      else:
       total_assets += pos.volume * price         nav += pos.volume * price

③ FastAccount.get_account (L1658)
   if self._has_contract(sym): fpnl += pos.fpnl(...)
   else:                       nav += pos.volume * price
```

**影响**：现在 2 类别 × 3 处 = 6 分支；加两融后 4 类别 × 3 处 = **12 分支**，漏改风险高。

**处置**：收敛为 `_position_nav_parts()` 单点表驱动。

---

## 五、目标架构

> ✅ **已实施（2026-09-18 一次构建，用户拍板「一次构建完善的 account」+ 3 项新拍板按倾向 A）**。
> 与本节设计的差异：融券卖出所得**进 balance 并冻结**（拍板 6A，§17.10·六 balance 口径）·
> 买券还券自有不足**自动融资垫付**（拍板 7A）· 新增辅助 `_credit_trade_fee` / `_settle_credit_interest` / `_credit_receipt` ·
> 快照 +3 字段（liability / maintain_ratio / interest_accrued）· `get_account()` 同步输出。
> 实现位置：`_OrderMixin` 两融信用层（注册/内核 `_position_nav_parts`/校验/8 交易/3 查询）+ 双注册互斥三侧。
> 验证：`tmp/_credit_probe.py` 32 项（A 全生命周期权益守恒 · B 风控闸 · C 直接还券，full+fast 双模式）
> + 现有 4 条回归逐位不变。设计细则见 §17.10（口径证据）与下方各节。

### 5.1 四路径下单分叉

```
                    ctx.account.order_volume(symbol, volume, side, effect, price)
                                          │
                        ┌─────────────────▼───────────────────┐
                        │   order_volume  (mixin)             │
                        │   ① lot_size 取整 ② side 校验        │
                        │   ③ price = price or _get_price()   │
                        └─────────────────┬───────────────────┘
                                          │
        ┌─────────────────┬───────────────┴───────────────┬─────────────────┐
        │ ①_has_contract  │ ②_has_credit                  │ ③ 默认            │
        ▼                 ▼                               ▼                  │
┌───────────────┐ ┌─────────────────────┐ ┌──────────────────────┐         │
│  期货路径      │ │   两融路径 ★新增      │ │   股票路径            │         │
├───────────────┤ ├─────────────────────┤ ├──────────────────────┤         │
│ _validate_    │ │ _validate_credit_   │ │ _process_stock_order │         │
│   future_order│ │   order             │ │   (hook)             │         │
│       │       │ │       │             │ │  ├ Manager._process_ │         │
│       ▼       │ │       ▼             │ │  │   order(+记录+快照) │         │
│ _process_     │ │ _process_credit_    │ │  └ Fast._process_order│         │
│  future_order │ │   order             │ │     (仅现金+持仓)     │         │
│               │ │  ├ short_sell       │ │                      │         │
│ 保证金验资      │ │  ├ margin_buy       │ │                      │         │
│ 双向持仓       │ │  ├ collateral_*     │ │                      │         │
│ 盈亏结算       │ │  └ repay_*          │ │                      │         │
└───────────────┘ └─────────────────────┘ └──────────────────────┘         │
        └───────────────────┬─────────────────────┬───────────────────────┘
                            ▼                     ▼
                   _record_*_trade (hook)   _order_receipt → List[Dict]
```

### 5.2 统一账务内核

```python
# _OrderMixin 新增
def _position_nav_parts(self, symbol, pos, price) -> tuple:
    """返回 (nav_add, liability, used_bail)。四类资产口径的唯一来源。"""
```

改造 4 个消费者：`AccountManager.take_snapshot` / `AccountManager.get_account` / `FastAccount.mark` / `FastAccount.get_account`。

### 5.3 类结构（不新增账户类）

```
                    ┌──────────────────────────────────────────┐
                    │          _OrderMixin                     │
                    │  订单层 + 合约层 + 保证金层 + 期货执行层    │
                    │  ★新增 _position_nav_parts()             │
                    │  ★新增 两融执行层 + credit_* 接口          │
                    └────────────────┬─────────────────────────┘
                                     │ 继承
              ┌──────────────────────┴──────────────────────┐
              ▼                                             ▼
┌──────────────────────────────┐            ┌──────────────────────────────┐
│    AccountManager            │            │    FastAccount               │
│    full 模式                  │            │    fast 模式                  │
│    + _credit_ledger          │            │    + _credit_ledger          │
│    + _credit_specs           │            │    + _credit_specs           │
│    + credit_config           │            │    + credit_config           │
└──────────────────────────────┘            └──────────────────────────────┘
```

---

## 六、新增数据结构

```python
@dataclass
class CreditSpec:
    """两融标的规格 — 费率/折算率/保证金比例（[去资格化] 2026-09-18 删资格开关）"""
    symbol: str
    fin_rate: float = 0.056          # 融资年利率
    sec_rate: float = 0.086          # 融券年利率
    pledge_rate: float = 0.70        # 担保品折算率
    fin_margin_ratio: float = 1.0    # 融资保证金比例
    sec_margin_ratio: float = 0.80   # 融券保证金比例

@dataclass
class CreditLedger:
    """两融负债台账 — 按 (symbol, side) 键，与 positions 表同构"""
    symbol: str
    side: int                        # Long=融资, Short=融券
    principal: float                 # 融资本金 / 融券卖出所得
    open_date: date
    interest: float = 0.0            # 累计利息（懒计算）
```

**`AccountSnapshot` 新增 3 字段**（对齐掘金 `credit_get_cash`）：

```python
liability: float = 0.0          # 总负债
maintain_ratio: float = 0.0     # 维持担保比例
interest_accrued: float = 0.0   # 累计利息
```

---

## 七、方法清单（对齐掘金 gm `credit_*`）

掘金官网共 15 个函数（文字写"14 个"，实列 15），分类对齐如下：

### 7.1 交易类（8 个）

| 本方案方法 | gm 对应 | 账务动作 |
|-----------|---------|----------|
| `credit_buying_on_collateral` | 同 | 等同普通买入，无负债 |
| `credit_selling_on_collateral` | 同 | 等同普通卖出 |
| `credit_buying_on_margin` | 同 | 持仓 +，`ledger.principal += 金额` |
| `credit_short_selling` | 同 | `Position(Short)`，`used_bail += 卖出所得`，建台账 |
| `credit_repay_cash_directly` | 同 | `balance -= 金额`，`principal -=` |
| `credit_repay_share_directly` | 同 | 持仓减，`used_bail` 释放 |
| `credit_repay_share_by_buying_share` | 同 | 买入 + 平空（最常见） |
| `credit_repay_cash_by_selling_share` | 同 | 卖出 + 减少 principal |

### 7.2 查询类（3 个）

| 本方案方法 | gm 对应 | 返回字段 |
|-----------|---------|----------|
| `credit_get_cash()` | 同 | `asset / liability / marginavl / fundbal / ftotaldebts / dtotaldebts / marginrates / fcreditbal / dcreditbal` |
| `credit_get_contracts()` | 同 | 逐笔负债合约 |
| `credit_get_borrowable_instruments()` | 同 | 可融标的清单 |

### 7.3 内部方法（3 个）

| 方法 | 职责 |
|------|------|
| `_accrue_interest()` | 懒计提：`principal × rate × days / 360` |
| `_check_maintain_ratio()` | 风控：`(balance + Σ担保品市值 + Σ融资持仓市值) / (融资负债 + 融券市值)` |
| `_calc_credit_margin()` | 保证金可用校验 |

---

## 八、掘金 gm 对齐度分析

### 8.1 已对齐 ✅

| 维度 | 状态 |
|------|------|
| 函数命名（`credit_` 前缀 + 动宾结构） | ✅ 一致 |
| 交易语义（融资买入/融券卖出/还款/还券/担保品） | ✅ 一致 |
| 下单返回（`filled_volume/filled_vwap/filled_commission`） | ✅ 早前已对齐 |
| 资金字段（`asset/liability/marginavl/marginrates`） | ✅ 一致 |
| 负债字段（`ftotaldebts/dtotaldebts/ffe/dfee`） | ✅ 语义一致 |
| 报价字段（`vwap/fpnl/used_bail/margin_ratio`） | ✅ 早前已对齐 |
| 期货接口（复用 `order_*` + 枚举） | ✅ 一致 |

### 8.2 故意分歧 ⚠

| # | 维度 | gm 做法 | 本方案 | 分歧理由 |
|---|------|---------|--------|----------|
| 1 | 账户模型 | `account_id` 多账户隔离 | 单账户 + `credit` 模式 | ft2 是回测框架非券商系统；代价是无法模拟担保品划转 |
| 2 | 强平 | 券商侧自动强平 | 只记录 `maintain_ratio` 不触发 | 探索阶段不引入额外变量 |
| 3 | 利息 | 按日实扣（`ffe`/`dfee`） | 懒计算，平仓时一次结算 | 零 Engine 改动；数值等价 |

### 8.3 可补齐 ❌

| # | gm 特性 | 现状 | 补齐成本 |
|---|---------|------|----------|
| 1 | `position_src` 头寸来源枚举 | 无（改用 action 参数） | 低 |
| 2 | `contract_id` 指定合约还款 | 无（按 `(symbol, side)` 汇总） | 中 |
| 3 | `repay_type`（0=正常 / 1=只还息） | 无 | 低 |
| 4 | `credit_collateral_in/out` 担保品划转 | 无（单账户内无意义） | 高 |
| 5 | `credit_get_borrowable_instruments_positions` 券源查询 | ❌ [2026-09-19] 评估·不做（券源余量=柜台动态数据，实盘概念，回测无此概念） | — |
| 6 | `df=True` 返回 DataFrame | 无 | 极低 |
| 7 | `order_duration` / `order_qualifier` | 无 | 低（ft2 本就无） |

### 8.4 ⭐ 反向超越：gm 的两融不支持回测

> 掘金官网原文：「融资融券暂时**仅支持实盘委托，不支持仿真交易**」

gm 的 `credit_*` 只能连实盘柜台，**回测完全不可用**。本方案恰是为回测设计 —— 用同样的 API 形状，跑历史数据做空头策略探索。这是 gm 未覆盖的空白。

### 8.5 对齐度评分

```
命名与字段对齐度    ████████████████████░░  90%
交易语义对齐度      ████████████████████░░  90%
账户模型对齐度      ████████░░░░░░░░░░░░░░  40%   ← 最大分歧（故意）
实盘属性对齐度      ████░░░░░░░░░░░░░░░░░░  20%   （不关心）
回测可用性          ██████████████████████  100%  ← 反向超越（gm 为 0）
```

### 8.6 gm 下单函数体系（2026-09-16 研究补充）

**核心结论：gm 期货无专用下单函数，复用通用 `order_*`，靠枚举区分方向；两融才是独立函数集。**

#### 8.6.1 通用函数原型（逐字）

```python
# ① 按量委托（唯一支持条件单的函数）
order_volume(symbol, volume, side, order_type, position_effect, price=0,
           trigger_type=0, stop_price=0,
           order_duration=OrderDuration_Unknown,
           order_qualifier=OrderQualifier_Unknown, account='')

# ② 按价值委托
order_value(symbol, value, side, order_type, position_effect, price=0, ...)

# ③ 按总资产比例委托
order_percent(symbol, percent, side, order_type, position_effect, price=0, ...)

# ④⑤⑥ 目标持仓系列（用 position_side 取代 side + position_effect）
order_target_volume(symbol, volume, position_side, order_type, price=0, ...)
order_target_value(symbol, value, position_side, order_type, price=0, ...)
order_target_percent(symbol, percent, position_side, order_type, price=0, ...)

# ⑦⑧⑨⑩ 批量与撤单
order_batch(orders, combine=False, account='')   # combine 为预留字段，目前无效
order_cancel(wait_cancel_orders)
order_cancel_all()
order_close_all()                                 # 不支持市价委托类型
```

#### 8.6.2 期货方向表达矩阵

| 操作 | `side` | `position_effect` | 语义 |
|------|--------|-------------------|------|
| 做多 | `OrderSide_Buy` (1) | `PositionEffect_Open` (1) | 买开 |
| 平多 | `OrderSide_Sell` (2) | `PositionEffect_Close` (2) | 卖平 |
| **做空** | `OrderSide_Sell` (2) | `PositionEffect_Open` (1) | **卖开** |
| **平空** | `OrderSide_Buy` (1) | `PositionEffect_Close` (2) | **买平** |
| 平今多/平昨多 | `Sell` | `CloseToday`(3) / `CloseYesterday`(4) | |
| 平今空/平昨空 | `Buy` | `CloseToday`(3) / `CloseYesterday`(4) | |

#### 8.6.3 期货专有规则（4 条）

| # | 规则 |
|---|------|
| 1 | **平今/平昨默认值不同**：股票默认平昨仓，**期货默认平今仓**；`order_target_*` 目前不可修改；上期所昨仓不能平掉 |
| 2 | **最小单位**：期货买卖最小单位 = 1 向下取整；股票买入 100、卖出 1 |
| 3 | **`order_percent` 口径**：期货实盘按**合约上市的初始保证金比例**计算，非实时保证金比例 |
| 4 | **条件单只在 `order_volume`**：`trigger_type` + `stop_price`，**仅期货实盘账户可用**；仿真账户该两参数无效；仅当日有效，收盘未触发自动清除。对已有持仓 = 止盈/止损价；开仓时 = 开仓触发价 |

#### 8.6.4 枚举值权威表

```
OrderSide        Unknown=0  Buy=1       Sell=2
PositionEffect   Unknown=0  Open=1      Close=2  CloseToday=3  CloseYesterday=4
PositionSide     Unknown=0  Long=1      Short=2
OrderType        Unknown=0  Limit=1     Market=2
               （终端 3.18+ 分交易所：上交所 20/21/24/25；深交所 20/21/22/23/24）
OrderDuration    Unknown=0  FAK=1  FOK=2  GFD=3  GFS=4  GTD=5  GTC=6  GFA=7  AHT=8
OrderQualifier   Unknown=0  BOC=1  BOP=2  B5TC=3  B5TL=4
OrderStyle       Unknown=0  Volume=1  Value=2  Percent=3  TargetVolume=4  TargetValue=5  TargetPercent=6
PositionSrc      Unknown=0  L1=1（普通池）  L2=2（专项池）    ← 仅融资融券适用
OrderStatus      Unknown=0 New=1 PartiallyFilled=2 Filled=3 Canceled=5
               Rejected=8 PendingNew=10 Expired=12        ← 数值不连续，勿用区间比较
```

**`OrderBusiness` 分段**（关键：期货与两融是同一体系的不同段）：

```
0        普通交易（默认值为空，保持向前兼容）
1-2      现货：1=STOCK_BUY  2=STOCK_SELL
100      新股申购 IPO_BUY
10-17    ★ 期货
         10=FUTURE_BUY_OPEN            11=FUTURE_SELL_CLOSE
         12=FUTURE_SELL_CLOSE_TODAY    13=FUTURE_SELL_CLOSE_YESTERDAY
         14=FUTURE_SELL_OPEN           15=FUTURE_BUY_CLOSE
         16=FUTURE_BUY_CLOSE_TODAY     17=FUTURE_BUY_CLOSE_YESTERDAY
200-210  ★ 两融
         200=CREDIT_BOM 融资买入       201=CREDIT_SS 融券卖出
         202=CREDIT_RSBBS 买券还券     203=CREDIT_RCBSS 卖券还款
         204=CREDIT_DRS 直接还券       205=CREDIT_CPOM 融资平仓
         206=CREDIT_CPOSS 融券平仓     207=CREDIT_BOC 担保品买入
         208=CREDIT_SOC 担保品卖出     209=CREDIT_CI 担保品转入
         210=CREDIT_CO 担保品转出
402-404  可转债：402=转股 403=回售 404=回售撤销
```

> 注：**直接还款（CREDIT 直接还款）不通过委托接口**，走资金接口。

#### 8.6.5 ft2 与 gm 通用函数对齐度

```
gm:  order_volume(symbol, volume, side, order_type, position_effect, price=0,
                trigger_type=0, stop_price=0, order_duration=..., order_qualifier=..., account='')

ft2: order_volume(symbol, volume, side, *, position_effect, price=0, note='')
                ↑ 前 3 位顺序一致；effect 起一律关键字（必传）
                ⚠ [规范 v3] 2026-09-18：order_type 已删除（见 §17.11）
```

| 参数 | gm | ft2 | 状态 |
|------|----|----|------|
| `symbol / volume / side` | ✓ | ✓ | ✅ **位置 1-3 一致** |
| `position_effect` | 必传 | **必传（keyword-only）** | ✅ 必传面一致（省略均报错） |
| `order_type` | 必传 | **不设** | ⚖ 声明差异（迁移补/删，见 §17.11） |
| `price` | `=0` | `=0`（0/None = 当 bar 价） | ✅ 逐字同 |
| `trigger_type` / `stop_price`（条件单） | ✓ | ✗ | ❌ 未实现（仅期货实盘） |
| `order_duration` / `order_qualifier` | ✓ | ✗ | ❌ 未实现（仅实盘生效） |
| `account` | ✓ | ✗ | ❌ 单账户设计 |
| `note` | ✗ | ✓ | ➕ ft2 扩展 |
| 枚举数值 | ✓ | ✓ | ✅ 全部一致 |

#### 8.6.6 gm 三套体系总结（「入口分离，数据同构」）

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  入口层                                                                       │
│   ① 通用 order_*  ──► 股票 / 基金 / 可转债 / 期货（期货与股票完全共用函数）      │
│        方向用 (side, position_effect) 或 position_side 枚举表达                │
│   ② 两融 credit_* ──► 独立函数集，方向隐含在函数名（不需要 side/effect）        │
├──────────────────────────────────────────────────────────────────────────────┤
│  底层：同一个 Order 回报结构（OrderBusiness 分段区分业务：10-17 期货 / 200-210 两融）│
└──────────────────────────────────────────────────────────────────────────────┘
```

**对本方案的印证**：
1. `credit_*` 独立入口，**不加进 `order_volume` 分派链** → 参数零冲突
2. 底层复用 `_order_receipt` 的 Order 回报结构（gm 也是共用的）
3. **唯一需防护**：同一 symbol 不能既 `register_index` 又 `register_credit`（注册互斥校验）
4. **`order_volume` 参数顺序与 gm 完全一致** → 策略代码未来可零改动迁 gm 实盘

---

## 九、改动清单

| # | 文件 | 位置 | 改动 | 行数 |
|---|------|------|------|------|
| 1 | `account.py` | `_OrderMixin` | 新增 `_position_nav_parts()` | +25 |
| 2 | `account.py` | `take_snapshot` / `mark` / `get_account` ×2 | 改用新方法 | −30 |
| 3 | `account.py` | 模块级 | 新增 `CreditSpec` / `CreditLedger` | +40 |
| 4 | `account.py` | `AccountSnapshot` | 新增 3 字段 | +3 |
| 5 | `account.py` | 两个 `__init__` | 新增状态（含 `FastAccount.__slots__`） | +12 |
| 6 | `account.py` | `_OrderMixin` | 新增 `register_credit()` / `_get_credit_spec()` / `_has_credit()` | +30 |
| 7 | `account.py` | `_OrderMixin` | 新增 `_process_credit_order()` | +70 |
| 8 | `account.py` | `_OrderMixin` | 新增 8 个 `credit_*` 交易方法 | +130 |
| 9 | `account.py` | `_OrderMixin` | 新增 3 个 `credit_get_*` 查询 | +45 |
| 10 | `account.py` | `_OrderMixin` | 新增 `_accrue_interest` / `_check_maintain_ratio` | +40 |
| 11 | `analyzer.py` | `AccountAnalyzer` | 新增信用指标（利息成本/最低担保比例/强平次数） | +50 |

**净增约 +415 行**；`credit_config` 不传时全分支不激活，**现有股票/期货路径零行为变化**。

---

## 十、⚠ 实现约束

### 10.1 `FastAccount.__slots__` 硬约束

```python
class FastAccount(_OrderMixin):
    __slots__ = ('balance', 'positions', 'fee_config', 'future_config',
                 'daily_assets', '_latest_prices', '_contracts')   # 白名单
```

`__slots__` 禁止动态属性。现状用 `getattr(self, 'frozen', 0.0)` 兜底缺失字段，但两融**不能照搬**：

```python
self._credit_ledger['X'] = ...   # ✗ AttributeError（未列入 slots）
```

**结论**：`_credit_ledger` / `_credit_specs` / `credit_config` **必须显式加进 `FastAccount.__slots__`**。

### 10.2 可选收敛：消除双初始化

现状「两处状态声明」导致每加一个字段要改 2 个 `__init__`。可在 mixin 加初始化辅助：

```python
class _OrderMixin:
    def _init_order_state(self, fee_config=None, future_config=None, credit_config=None):
        """订单相关状态的单点初始化 —— 两个子类 __init__ 各调一次"""
        self.fee_config = fee_config or {...}
        self.future_config = future_config or {}
        self._contracts = {}
        self._credit_specs = {}
        self._credit_ledger = {}
        self.credit_config = credit_config or {}
```

- **收益**：以后新增字段只改 1 处
- **成本**：改动现有 2 个 `__init__`（移除重复赋值），约 −20 行
- **风险**：低（纯状态初始化，无行为变化）
- 注：`FastAccount.__slots__` 仍要显式列出新字段（Python 语言限制）

---

## 十一、待拍板选项

> ✅ **2026-09-18 全部拍板并实施**：1 = 代码一次构建、验证分层（五道闸）· 2 = 全做 · 3 = 懒计息 ·
> 4 = 只记录不强平（< close_line 拒新开仓）· 5 = B（信用 available 必扣期货 used_bail）。
> 新增拍板 6/7/8 均按 A：⑥ 融券卖出所得进 balance（冻结）· ⑦ 还券不足自动融资垫付 · ⑧ 暂不拆文件。

| # | 选项 | 选项 A | 选项 B | 倾向 |
|---|------|--------|--------|------|
| 1 | 交付节奏 | 两步：先口径收敛，再加两融 | 一步到位 | **两步**（先收敛能让两融接入点从 3 处变 1 处） |
| 2 | 范围 | 只做融券做空 | 融资 + 融券全做 | **全做**（对称，多做融资只 +30 行） |
| 3 | 利息 | 懒计算（零 Engine 改动） | 逐日计提 | **懒计算** |
| 4 | 强平 | 只记录不触发 | 模拟强平 | **只记录**（探索阶段不引入新变量） |
| 5 | 混用资金池 [2026-09-18 新增] | 信用模式 available 只算信用占用 | `_calc_credit_margin` **必须扣减期货 `used_bail`** | **B（必选非可选）**——单账户资金池只有一笔，否则重蹈"股票吃保证金"bug（见 §17.10·六/七） |

> **2026-09-18 复核（结合 §17.10·七 多账户发现）**：本方案"单账户 + credit 层"**维持不变，且获关键新论据**——
> ① 真实**信用账户本身就是"单账户混合账本"**（担保品股票 + 融资持仓 + 融券空头 + 负债同账本，维持担保比例统一风控）
> ⇒ ft2 的单账户混合架构与信用账户**天然同构**；改成 gm 式多账户反而是把信用账户拆开，违背业务本质；
> ② gm 两融不支持回测（§8.4）⇒ 多账户架构的"对齐收益"= 0，对齐对象只有 `credit_*` 的函数名/参数面（§七 已对齐）；
> ③ **新增硬约束：同一 symbol 禁止 `_contracts` 与 `_credit_specs` 双注册**（register 时显式报错）——融券（负债式：卖出所得冻结 +
> 利息 + 维持担保比例）与合约口径（保证金式：不进 balance、无利息；原 register_shortable）是两套做空账务，同一 symbol 双注册 = available 公式分裂；
> ④ **available 信用分支口径须提前定死**：信用模式下 `available` = 保证金可用余额（`_calc_credit_margin`），与普通模式
> `balance − used_bail − order_frozen` **不同式** —— 必须在类头 docstring + `core/AI.md` 写死"available 双模式口径"
> （教训同 `fpnl`：同名不同义必须显式声明，不能靠猜）。

---

## 十一-B、⭐ 用户拍板：走「方案 C」——指数当准期货，直接开空/平仓

> 2026-09-16 用户决策："我现在方案 C，直接开空，再平仓就好了。按照下单参数来处理。"

### 11b.1 标准用法（已实测验证）

```python
# on_init：一行注册，1:1 全额（无杠杆，最直观）
context.account.register_index('000300.SH', multiplier=1, margin_ratio=1.0)

# 开空
context.account.order_volume('000300.SH', 100, OrderSide.Sell,
                             position_effect=PositionEffect.Open)

# 平空
context.account.order_volume('000300.SH', 100, OrderSide.Buy,
                             position_effect=PositionEffect.Close)
```

### 11b.2 ⚠ 参数顺序陷阱（实测踩到，必须关键字传参）

```python
order_volume(symbol, volume, side, order_type, position_effect, price, note)
                                  ↑ 第4位是 order_type！
```

| 写法 | 解析结果 | 后果 |
|------|----------|------|
| `order_volume(SYM, 100, Buy, PositionEffect.Close)` | `order_type=2`(Market) + `position_effect=Open`(默认) | ✗ **静默开多仓，而非平空** |
| `order_volume(SYM, 100, Sell, PositionEffect.Open)` | `order_type=1`(Limit) + `position_effect=Open` | 碰巧正确（`Open`=1 与 `Limit`=1 同值） |
| `order_volume(SYM, 100, Buy, position_effect=PositionEffect.Close)` | 正确 | ✓ |

**这是 gm 原生设计**（gm 签名同序），不是 ft2 缺陷。正确姿势：**`position_effect=` 一律用关键字**。

> ⚠ **后向修订（2026-09-18 规范 v3，见 §17.11）**：ft2 已**删除 `order_type`** 并将 `position_effect` 改为 **keyword-only 必传** ⇒ 上表三行位置传参写法（含"碰巧正确"行）现在**一律 `TypeError`**——位置陷阱已被语法级消灭，本表仅存作历史记录。

### 11b.3 探针实测结果（`tmp/_index_short_probe.py`，可复跑）

```
① 初始                    px=3500.0  nav= 1000000.00  持仓：（无）
② 开空 Sell+Open           px=3478.9  nav= 1000000.00  持仓：空100@3478.9
③ 下跌中                   px=3405.3  nav= 1006315.79  持仓：空100@3478.9
④ 平空 Buy+Close           px=3321.1  nav= 1014736.84  持仓：（无）
⑤ 空仓验证                 px=3300.0  nav= 1015789.47  持仓：（无）
⑥ target_volume 建空 200   px=3310.5  nav= 1015789.47  持仓：空200@3310.5
⑦ target_volume 平空回 0   px=3373.7  nav= 1005263.15  持仓：（无）

第一笔盈亏: (3478.95 − 3321.05) × 100 = +15,790  →  实测 +15,789.47  ✓
第二笔盈亏: (3310.53 − 3373.68) × 200 = −12,630  →  实测 −12,631.58  ✓
终值: 1,000,000 → 1,003,157.89
```

**结论：账户层功能完整、盈亏计算精确，方案 C 无需改代码即可落地。**

### 11b.4 另外 3 个已知摩擦点（未修）

| # | 摩擦点 | 影响 |
|---|--------|------|
| 1 | `get_account()` 读快照（**滞后 1 bar**）vs `get_position()` 读实时 | on_bar 里查 `used_bail` 做风控会慢一根 bar |
| 2 | `order_percent` 是**增量**语义 | 实测原空 100 → `order_percent(0.3)` 后变 192（+92 加仓），非目标仓位 |
| 3 | `register_index` 默认 `margin_ratio=0.10` = **10 倍杠杆** | 要 1:1 必须显式传 `1.0` |

### 11b.5 更直观的替代写法（备选，无参数陷阱）

```python
# 目标空头名义 = nav × 0.5（自动处理开平，无参数顺序问题）
context.account.order_target_percent('000300.SH', 0.5, PositionSide.Short)

# 平空（percent 不能传 0，必须用 target_volume）
context.account.order_target_volume('000300.SH', 0, PositionSide.Short)

# 反手做多
context.account.order_target_percent('000300.SH', 0.5, PositionSide.Long)
```

`order_target_volume` 会自动先平反向持仓（避免锁仓），是设计得最好的接口。

---

## 十二、使用示例（目标形态）

```python
# [统一参数] 2026-09-18 晚：参数在 Engine/账户初始化类给定（无 per-symbol 注册）
# 例：Engine(init_cash=1e6, credit_config={'sec_rate': 0.086, 'fin_rate': 0.056})

# 策略 on_bar
# ① 融券做空
account.credit_short_selling('000300.SH', 10000, price=3500)
# ② 买券还券（平空）
account.credit_repay_share_by_buying_share('000300.SH', 10000, price=3400)
# ③ 融资做多
account.credit_buying_on_margin('600000.SH', 10000, price=10.5)
# ④ 卖券还款（平多）
account.credit_repay_cash_by_selling_share('600000.SH', 10000, price=11.0)
# ⑤ 查询（对齐掘金 credit_get_cash）
cash = account.credit_get_cash()
# → {'asset':..., 'liability':..., 'marginavl':..., 'marginrates': 2.15, ...}
```

### 12.1 用指数做"准期货/准两融"的实战参数

```python
# 不需要真实期货数据，用已有指数 OHLCV 即可（[统一参数]：账户级一次性设定）
Engine(init_cash=1e6, credit_config={'sec_rate': 0.086, 'sec_margin_ratio': 0.12})
# 或运行时：context.account.credit_config.update({'sec_margin_ratio': 0.12})
```

---

## 十三、遗留：信号层空头支持（独立课题）

账户层就绪后，**搜索算法要表达空头信号仍需扩展信号层**：

| 层级 | 改动 |
|------|------|
| `stateful_signal` | 输出扩展为 `{-1, 0, 1}`：-1=空头开仓，0=空仓，1=多头开仓 |
| `SigEngine._run_full/_run_fast` | `sig=-1` → `Sell+Open`；从空头回 0 → `Buy+Close` |

**过渡方案**：策略层直接调 `credit_short_selling()` 绕过 `SigEngine`，先验证信号质量，再决定要不要扩展到信号层。

---

## 十四、一句话总结

架构从「**双路径 + 三处散落口径**」演进为「**四路径 + 单点统一内核**」：账户类数量不变、新增文件为零，风险集中在 `_OrderMixin` 的扩展与新数据类；命名与字段看齐掘金 gm，账户模型不照搬（gm 是券商多账户系统，ft2 是单账户回测框架），且**补齐了 gm 自己不具备的两融回测能力**。

---

## 十五、✅ 已实施：Backtester 方案A「配置即真相，执行即派生」（2026-09-16）

> 用户拍板："好，按照方案A试一下。"

### 15.1 改动概览（2 files, 221 insertions, 52 deletions）

**`core/backtest.py` 七项**：

| # | 改动 | 解决缺口 |
|---|------|----------|
| 1 | 三层结构（配置层/数据层/执行层）分离 | — |
| 2 | `add_data` 去副作用（只存不建 Engine） | 配置时序契约 |
| 3 | 新增 `register_contract()` / `register_index()` 透传 | 无注册入口 |
| 4 | 新增 `_build_engine()`（`_contracts` 合并进 `future_config['contracts']`） | fast 丢注册 |
| 5 | `run` 每次重建 Engine → **幂等** | **run 不幂等（最严重）** |
| 6 | `engine` 改 property，run 前访问抛清晰 RuntimeError | 体验 |
| 7 | fast 模式补基准注入 + `_inject_benchmark` 复用配置 | fast 无基准 |

**`core/account.py` 一项关键修复**：`_has_contract` 补认 `future_config['contracts']`。

发现的既有死代码缺陷：路由门控只看 `_contracts`，导致 `future_config['contracts']` 里配置的非期货品种（如指数）**永远走不到 `_get_contract` 二级解析**——被误判"无合约"落到股票路径。实测症状：开空报"卖出失败，持仓不足"。

```python
# 修复后
def _has_contract(self, symbol):
    return (self._is_future(symbol)
            or symbol in self._contracts
            or symbol in (self.future_config or {}).get('contracts', {}))
```

### 15.2 验证（9/9 + 回归全绿）

| 验证项 | 实测 |
|--------|------|
| run 幂等 | nav 1013793.1 == 1013793.1，成交 2/2 不累积 |
| 开空盈亏精确 | 3472.41→3334.48 × 100 = +13793.1 ✓ |
| 配置后置生效 | `add_data` 后改费率 → 手续费 [347.24, 333.45] |
| `register_index` fast 生效 | nav 有变动且与 full 一致 |
| fast 基准可用 | label=沪深300 |
| 逃生舱/未注入数据报错 | 清晰 RuntimeError |

回归：探针输出一致 · 技能模板 A/B/C/D 全过 · `signals/v5/smoke_test` 1-7 全过（步骤 8 为 v4 冻结层既有断链，与本次无关）。

### 15.3 新用法

```python
bt = (Backtester().set_init_cash(1e6)
      .set_benchmark('000300.SH', df_bench, '沪深300')
      .add_data('399317.SZ', df)
      .register_index('399317.SZ', multiplier=1, margin_ratio=1.0))   # 1:1 全额
analyzer = bt.run(ShortStrat, start, end, mode='fast')   # fast 也有基准了
```

### 15.4 遗留小项

- ⚠ **两个 `register_index` 默认值不一致**：`account.py` 默认 `margin_ratio=0.10`（期货式杠杆），`backtest.py` 默认 `1.0`（1:1 全额）。建议统一为 `1.0`（做空探索的 SR/MDD 应无杠杆才能与做多策略对比）。
- `Engine.run_fast` 重建 `FastAccount` 只带 `fee_config`/`future_config` 不带 `_contracts`——Backtester 层已用 future_config 传递绕过；若直接在 `engine.account` 上注册仍会丢（根治需改 engine.py 一行）。
- `VectorBacktester` 负权重手续费错误（`w > new_w` 判据对负权重恒 False）——纯多头策略无影响，做空不可用。

---

## 十六、⏳ 待拍板：自动做空识别（不注册指数，参数即语义）

> 用户提议："如果不注册指数，直接通过开仓参数来处理可以的吗？"
> 即四行写法不经注册直接生效（gm 兼容性已审计，见 §16.5）。
>
> **[2026-09-18 演进]** 本章**前提 1**（`position_effect=Unknown` 默认值）已被 **下单必传面规范 v3**（§17.11：effect 必传、keyword-only）**作废**；**前提 2**（"同一品种的账务模型不能混用"）**内核保留并升级**为 **§17.13 账户类型分流**（futures 型指数合约口径、免注册——[当晚修订] 需显式声明；默认 stock = 指数现货；个股 `Sell+Open` 明确拒绝）。下文为 2026-09-16 的历史方案原貌。

### 16.1 现状：四行写法中三行已能跑

| 写法 | 未注册时现状 | 问题 |
|------|--------------|------|
| `Buy + Open` | ✅ 股票买入（effect 被忽略） | 无 |
| `Sell + Close` | ✅ 股票卖出（effect 被忽略） | 无 |
| `Buy + Close` | ✅ 股票买入（effect 被忽略） | 语义怪但能跑 |
| **`Sell + Open`** | ❌ 股票卖出 → "持仓不足" | **唯一断点** |

### 16.2 两个绕不开的技术前提

**前提 1：必须区分"显式传 Open"与"默认 Open"——改默认值为 `PositionEffect.Unknown(0)`**

`position_effect` 当前默认 `Open`，Python 无法区分显式与默认。全库 **8+ 处现有 `Sell` 调用不传 effect**（吃默认 Open），语义全是"卖出"：

```
skills/.../backtest_templates.py:109   Sell   ← 注释明确写"平仓"
signals/v5/engine.py:107,156           Sell   ← 平多
factor/v6/engine.py:164,283            Sell   ← 轮动卖出
pms/v1/style_composer.py:323           Sell   ← 卖出
factor/v5, signals/v4                  同
```

⇒ 若直接把 `Sell+Open` 解释为开空，**以上全部静默变成开空**。

**gm 兼容性关键发现**：gm 的 `position_effect` 是**必传参数（无默认值）**；gm 对可选枚举参数的惯例是 `Xxx_Unknown=0`（如 `order_duration=OrderDuration_Unknown`）。⇒ ft2 的 `position_effect=Open` 默认值是自创的、唯一的对齐偏差；**改成 `Unknown(0)` 反而更贴 gm**。

**前提 2：同一品种的账务模型不能混用——懒注册 + 模型锁定**

```
股票买入 100@10：  balance -= 1000（扣本金），NAV = balance + 市值
期货开多 100@10：  balance 只扣手续费，used_bail 冻结，NAV = balance + fpnl
```

混用丢本金：股票路径开的多头（本金已扣），平仓若走期货路径只回加 `pnl` → NAV 凭空少一块。解法：第一次显式 effect 调用即锁定期货模式（= 懒注册），并守卫：懒注册时若已有股票路径持仓 → 报错拒绝。

### 16.3 最终规则表

```python
# effect 显式传入（Open/Close/CloseToday/CloseYesterday）
已注册品种            → 期货矩阵 8 组合（现状不变）
未注册 + Sell+Open    → ★ 懒注册(multiplier=1, margin_ratio=1.0) + 期货开空
                         └─ 已有股票路径持仓 → 报错（模型冲突守卫）
未注册 + 其他组合      → 股票语义（Buy+Open=买入, Sell+Close=卖出, Buy+Close=买入）现状

# effect 未传（Unknown）
未注册 → 股票语义：Buy=买入, Sell=卖出            ✓ 全库 8 处零破坏
已注册 → 按持仓推断：Sell: 有多→平多, 无→开空
                     Buy:  有空→平空, 无→开多     ★ 修复 SigEngine+注册指数的既有 bug
```

**设计精髓**：`Sell+Open` 是**唯一**股票语义解释不了的组合（`Buy+Open`=买入、`Sell+Close`=卖出都有合理解释）——拿它当触发器，侵入面最小。

**修复 ⑤ 的说明**：今天在注册指数上跑 SigEngine，`order_percent(sym, 1.0, Sell)`（不传 effect）命中 `(Sell, Open)=开空`——即"has_pos 不分多空"bug。改 Unknown + 持仓推断后，**SigEngine 不改一行就能在注册指数上正确多空切换**。

### 16.4 改动清单（约 +37 行）

| # | 位置 | 内容 |
|---|------|------|
| 1 | `order_volume` / `order_percent` / `order_value` | `position_effect=PositionEffect.Unknown` 默认值 |
| 2 | `order_volume` 路由 | 未注册 + `Sell+Open` → `_ensure_auto_spec()` 懒注册分支 |
| 3 | `_ensure_auto_spec(symbol)` | 隐式规格 + 模型冲突守卫（约 +15 行） |
| 4 | `_validate_future_order` / 期货路径 | Unknown → 按持仓推断（有多头 Sell=平多 / 有空 Buy=平空 / 否则开仓） |
| 5 | Backtester | 无需改（显式 `register_index` 优先于隐式规格） |

### 16.5 gm 兼容性审计（已逐参数核验）

| 调用风格 | 现状 | 改后 | 兼容？ |
|----------|------|------|--------|
| ① gm 期货风格：显式传全 6 参（已注册） | 期货矩阵 | 期货矩阵 | ✅ 不变 |
| ② gm 股票惯例：`Buy+Open`/`Sell+Close`（未注册股票） | 股票买/卖 | 股票买/卖 | ✅ 不变 |
| ③ ft2 现有风格：不传 effect（全库 8 处） | 股票买/卖 | Unknown → 股票买/卖 | ✅ 不变 |
| ④ 未注册指数 + `Sell+Open` 显式 | 报错 | 懒注册+开空 | 🆕 新能力 |
| ⑤ 已注册 + 不传 effect | 开空（bug） | 持仓推断 | 🔧 修 bug |

前 6 参位置顺序与 gm 完全一致；枚举数值全部一致；返回结构核心成交字段齐。

### 16.6 待自查点（拍板后实施前）

检查个人策略脚本（v31-v37 等）里有没有**对股票显式传 `position_effect`** 的调用：

```python
# 这种写法改后会对股票触发懒注册 → 走期货账务（无印花税！）
order_volume('600000.SH', 100, Buy, position_effect=PositionEffect.Open)   # ← 自查
```

grep 全库框架代码：**零处**（`order_target_*` 内部显式 effect 均有 `_has_contract` 门控保护）。

### 16.7 三路线对比

| | 注册制（现状） | 自动识别（本提案） |
|---|---------------|-------------------|
| 使用成本 | `bt.register_index(sym)` 一行 | 零 |
| 语义 | 显式声明，读代码即知 | 隐式，需记住懒注册规则 |
| 杠杆控制 | 显式传 margin_ratio | 默认 1.0，改需先注册 |
| 混用风险 | 无 | 模型冲突守卫兜底 |
| 与 gm 一致性 | gm 需合约存在，更贴近 | gm 无此机制，ft2 扩展 |
| 附带收益 | — | Unknown 默认修复 SigEngine+指数 bug |

---

## 十七、⭐ 标准 Account 契约（升级方向，2026-09-17 定）

> **用户拍板**：「先设计好我的标准 account，后面再对齐 fastaccount」·「不能完全看 gm 包的底层，应该看官网手册的输出规范。我们要看齐的是这个对外规范。内部适度简化」·「我还真的不需要这么多参数，你看看我的上下应用消费端，保留简化就可以了」
>
> **本节把"标准"记录下来作为升级方向 —— 尚未实施。**

### 17.1 两条设计原则（用户定）

1. **对齐基准 = 掘金官网手册的输出规范**（myquant.cn/docs2「数据结构」页），**不是 proto 底层**
   proto 反射/源码只用于交叉验证；官网标注"实盘适用"/"仅某交易所支持"的字段，回测**适度简化不做**
2. **以消费端为准，不做"全字段对齐"** —— 只保留真正被消费的字段

### 17.2 消费端实测（精简依据）

**`get_position()` 全库 6 个消费点：**

| 消费端 | 实际用法 |
|---|---|
| `skills/ft2-backtest/references/backtest_templates.py:97` | `pos[0]['volume']` |
| `signals/v5/engine.py:115` | `p['volume']` + 用 `get_position(symbol, PositionSide.X)` 的 **side 过滤** |
| `signals/v4/engine.py:176,243` | `bool(get_position())` 只判空 |
| `pms/v1/style_composer.py:321` | `hold['symbol']`、`hold.get('volume',0)` |
| `factor/v6/engine.py:158,282` | `p['symbol']`、`p.get('volume',0)` |
| `factor/v5/engine.py:166,288` | 同上 |

⇒ **实际只消费 `symbol` / `volume` / `side`（当过滤参数）**

**`get_account()`**：主线唯一消费 = `core/account.py` 内部 3 处 `['nav']`（`order_percent:422` / `_order_percent_future:779` / `order_target_percent:992`）；`signals/` · `factor/` · `pms/` **零消费**

**analyzer 不走这两个查询接口**：直接读 `account.snapshots`（`snapshot.balance` / `nav` / `created_at` / `positions[].volume`）与 `account.trade_records` ⇒ `PositionSnapshot` 只被消费 `volume`

### 17.3 目标契约

**`get_position()` = 6 字段**

| 字段 | 状态 | 说明 |
|---|---|---|
| `symbol` `side` `volume` `volume_today` `vwap` | 保留 | 现有 5 字段一字不动（`volume_today`/`vwap` 当前无人消费，但 `core/AI.md` 已承诺 + 探针在用 ⇒ 宁留不删） |
| `price` | ❌ **不做**（[2026-09-19] 评估） | 原设计理由 = "唯一不可推导量"；**评估否决**：① 纯回测场景策略在 `on_bar` 手中有 bar 价（一行自算）② 账户层 `market_value`（§17.8）已覆盖聚合口径 ③ gm 回测自身 `price`=0（对齐不可用字段无意义）——用户："我只是做回测，没必要搞得账户管理很复杂" |

> ⚠ **`fpnl` 已从本清单移出**（2026-09-17 用户裁定"看齐掘金"）—— 见 **§17.9**：`fpnl` 在**账户层与持仓层必须同时定义**，否则会出现"同名不同口径 + 不可加总"的歧义（掘金 `Cash.fpnl = sum(Position.fpnl)`，含股票；ft2 账户层现状是**仅期货**）。

**`get_account()` = 8 字段（7 现有 + 补 `order_frozen`）**
`balance, nav, available, used_bail, fpnl, risk_ratio, created_at, order_frozen`
> 唯一的"新增"是 `order_frozen`（恒 0）—— 纳入它是为了**让恒等式 `available = balance - used_bail - order_frozen` 可自证**，顺带完成 §17.5 的改名（2026-09-17 已实施）。
> 原计划的 `market_value` 仍**不加**（消费端零使用）。

**快照类：不变**（`AccountSnapshot` / `PositionSnapshot` 无消费端需求）

### 17.4 砍掉的字段（备查，避免重复讨论）

按官网 `Position` 24 字段裁剪，**以下全部不做**：

| 字段 | 不做理由 |
|---|---|
| `market_value`（**持仓层**） | `volume × price × multiplier` 可自算（`price` 已在 §17.3 给出）⇒ 不重复给。⚠ **账户层同名 `Cash.market_value` 是例外 —— 要做**（见 §17.8） |
| `amount` | 同上；`volume × vwap` 可自算 |
| `cost` | 同上；需 `margin_ratio`，可查合约 |
| `available` / `available_today` / `available_now` | ⭐ **回测无挂单状态机**（全部即时成交）⇒ `available` 恒等于 `volume`、`available_today` 恒等于 `volume_today` ⇒ 纯冗余 |
| `order_frozen` / `order_frozen_today` | 同上 —— 冻结恒 0，零信息量（用户 2026-09-17：「我的是回测，不需要这种持仓冻结这类参数」） |
| `multiplier` | `TradeRecord` 里已有 |
| `account_id` / `account_name` | 单账户 |
| `vwap_open` / `vwap_diluted` / `fpnl_open` / `fpnl_diluted` | 官网自己标注"**实盘适用**" |
| `credit_position_sellable_volume` | 两融担保品 |
| `created_at` / `updated_at` | 需额外维护建仓时间；查建仓走 `get_orders` |

> 官网 Cash 12 字段同理：`market_value` **不加**；`order_frozen` 保留并纳入输出（因它参与 `available` 公式，见 §17.3 / §17.5）。

### 17.5 ✅ 已实施：`frozen` 命名修正（2026-09-17）

`self.frozen`（条件单预留，恒 0）语义 ≈ 掘金 `order_frozen`，而掘金 `frozen` 的角色在 ft2 由 `used_bail` 承担 ⇒ **名实错位**。

> **官网原文口径（2026-09-17 核对）**：`Cash.frozen` = "持仓占用资金（仅期货实盘支持，股票实盘不支持）"；`Cash.order_frozen` = "**冻结资金**"（原文仅此四字）。
> ⚠ 注意 `Position.order_frozen` 的原文才是"**挂单冻结仓位**"（仓位维度）—— Cash 与 Position 同名字段口径不同，**ft2 的资金字段对齐 Cash 口径，故措辞用"冻结资金"而非"挂单冻结资金"**（此前草稿措辞已修正）。

**已改**（全库无外部引用，仅 `core/account.py` 内部）：
- `self.frozen` → `self.order_frozen`（`__init__:1070` · `_get_available_cash:668` · `_account_dict:1365` + 类头账务模型注释）
- **`get_account()` 新增输出键 `order_frozen`** —— 使恒等式 `available = balance - used_bail - order_frozen` **可自证**（恒为 0）
- 输出键数 7 → 8：`balance, nav, created_at, available, used_bail, fpnl, risk_ratio, order_frozen`
- 文档同步：`core/AI.md`（§2.1 表格加 `order_frozen` 行 · 两处公式 · 接口示例 · 字段命名规范补 `fpnl`/`order_frozen` 中文对照）
- **验证全绿**：lint 0 · `order_frozen` 键 + 恒等式断言过 · smoke `ALL PASSED` · 混用探针 full+fast 双绿 · 指数做空 `nav=1,003,157.89` 逐位一致

### 17.6 未决项

| # | 事项 | 说明 |
|---|---|---|
| D1 | **下单路径读快照 `nav`** | `order_percent:422` / `_order_percent_future:779` / `order_target_percent:992` 都读 `get_account()['nav']`（**滞后 ≥1 bar**）⇒ 手数按上一 bar 净值算。改它会**改所有 order_percent 策略的成交手数**（历史结论作废）⇒ 暂保持，仅文档化 |
| D5 | `price` 回测取值 | 官网注明掘金回测 `price` = 0（效率妥协）。ft2 有价格缓存 ⇒ **给真值**（有意超越；字段名/类型不变，不破坏契约） |

### 17.7 实施清单（方向启动时）

1. ❌ ~~`Position.to_dict(price=None, multiplier=1)` 加可选参数~~ —— [2026-09-19] 评估·不做（见 §17.3）
2. ❌ ~~`AccountManager.get_position()` 注入价格 → 输出 6 字段~~ —— [2026-09-19] 随 `price` 一并取消
3. ✅ **`self.frozen` → `self.order_frozen`（已实施 2026-09-17，见 §17.5）**
4. ✅ **账户层 `market_value`（已实施 2026-09-17，见 §17.8）**
5. 🟡 契约文档化：`core/AI.md` 的 `available` 公式 / 字段表 / 命名规范 / 结构图已同步 ✅；`get_position()` 字段表待补 ⬜
6. ❌ ~~新探针 `tmp/_account_contract_probe.py` 固化 6 字段~~ —— [2026-09-19] 随 `price` 取消（现有字段表已由 `core/AI.md` 文档化）
7. ⬜ **（后续）FastAccount 对齐**：`get_position()` 补同样 1 字段（`price`）；`get_account()` 补 `available`/`used_bail`/`fpnl`/`risk_ratio`/`order_frozen`/`market_value`（当前只返 `{balance, nav}`，与 `core/AI.md` 宣称的字段不符）

### 17.8 ✅ 已实施：`market_value`（账户层）—— 仓位管理基座

**提议**：`get_account()` 输出 `market_value`（股票持仓现价市值），使 `nav = balance + market_value + fpnl` **可自证**（与 `available` 的自证同理）。

> ⚠ **后续修正（2026-09-17，见 §17.9）**：`fpnl` 之后改为**含股票** ⇒ 上述恒等式**已作废**（会双算），现行式为 `nav = balance + Σ股票成本 + fpnl`。本节保留提案时的原貌。

**✅ 已实施（2026-09-17）** —— 用户：「这个能先实施吗。我慢慢打磨，逐个完善。」
- `AccountSnapshot` 加字段 `market_value: float = 0.0`（**末位 + 默认值** ⇒ 不破坏位置参数）
- `take_snapshot` 加 `stock_mv` 累加 —— **`total_assets` 累加路径保持原样**，仅把同一份市值单独留档 ⇒ **NAV 数字逐位不变**
- `_account_dict` 加参数 + 输出键；`get_account()` 第三分支用 `getattr(snapshot, 'market_value', 0.0)`（兼容旧快照对象）
- 口径写死：**仅股票持仓现价市值** = `Σ股票(volume × price)`（期货不贡献市值、只贡献 `fpnl`）
- ⚠ 无快照分支：`nav` 退化为 `balance`（既有简化）⇒ `market_value` / `fpnl` 取默认 0，保持恒等式自洽
- **验证全绿**：lint 0 · 恒等式断言（混用账户 `nav 1,000,000 = bal 500,000 + mv 500,000 + fpnl 0`）✅ · smoke `ALL PASSED` · 混用探针 full+fast · 指数做空 `nav=1,003,157.89` **逐位一致**
- 输出键数 8 → **9**；文档同步 `core/AI.md`（§2.1 表格 + 恒等式块 + 接口示例 + 版本头）

**掘金依据（2026-09-17 核官网原文）**：**两处都有** —— `Cash.market_value` 原文「市值」（账户层）· `Position.market_value` 原文「持仓市值」（持仓层）；**两者官网均未给公式**；proto 账户层另有 `market_value_long`(24) / `market_value_short`(25)（官网文档未列）。
⚠ **口径须 ft2 自己定死**：掘金 proto 有 long/short 拆分，暗示账户层 `market_value` 可能是"多空合计"或含期货名义 —— 若含期货名义，`nav = balance + market_value + fpnl` 就不成立。ft2 应定为**"仅股票持仓现价市值"**（唯一计入 nav 的市值项）。

**成本极低、算法零改动**：`take_snapshot` 里 `Σ股票(volume × price)` **已经算出**（`:1141`），只是被直接加进 `total_assets` 没单独存 ⇒ 拆一个变量 + `AccountSnapshot` 加字段 + `_account_dict` 输出，约 +5 行。

**此前暂缓的理由**：按「消费端精简」原则（§17.2），当前全库无消费点 —— 轮动策略用 `order_percent` 按比例下单，不读市值。（**用户已确认必要性，故改列为"要做"，只待启用时机**）

**⭐ 用户定位（2026-09-17）**：「你这个提议可以考虑，以后作为**仓位管理**的思路来分析有需要的。」
**✅ 必要性确认（2026-09-17 续）**：「这样看来针对仓位管理的市值**有必要看齐**。持仓品种的不需要计算，我的是回测，不需要这种持仓冻结这类参数。」
⇒ 它的价值不止"账目对账"，更是**仓位管理的基座** —— 已从"可选"升级为**应看齐项**。

**范围裁定（2026-09-17 用户）**：

| 层 | 字段 | 做不做 | 理由 |
|---|---|---|---|
| 账户层 | `Cash.market_value` | ✅ **做** | 仓位管理基座；**不可由返回值推出**（须自己遍历持仓取价） |
| 持仓层 | `Position.market_value` | ❌ 不做 | `volume × price × multiplier` 可算（`price` 已在 §17.3 给出） |
| 持仓层 | `order_frozen` / `order_frozen_today` / `available` / `available_today` / `available_now` | ❌ **一律不做** | ⭐ **回测无挂单状态机**（全部即时成交）⇒ 冻结恒 0、`available` 恒等于 `volume` ⇒ **零信息量** |

**仓位管理场景下它为何是刚需**：要回答"每个标的当前占比多少 / 总敞口多大 / 该调多少"，必须有 `market_value_i`
⇒ 仓位占比 = `market_value_i / nav`。没有它，调用方只能自己遍历 `get_position()` 再逐个取价 —— 而账户内部本来就有价。

**与 §17.3 的联动**：`get_position()` 的 `price` / `fpnl` 与账户层的 `market_value` 构成**仓位管理的最小数据集**（单标的现价、单标的浮盈、账户层市值合计）
⇒ **建议三者在「仓位管理」课题中一并设计实施，不要分散做。**

**后续（仓位管理课题）**：账户层 `market_value` ✅ **已就位**；`get_position()` 的 `price` ❌ [2026-09-19] 评估·不做（回测场景策略自算即可）。

---

### 17.9 🟡 账务口径对齐掘金（`fpnl` 可加总 ✅ 已实施 · `cum_*` 已否决）

**缘起（2026-09-17）**：设计 `get_position()` 是否该给 `fpnl` 时，发现 ft2 与掘金存在**口径分歧**：

| | 账户层 `fpnl` | 持仓层 `fpnl` | 可加总？ |
|---|---|---|---|
| **掘金** | `sum(each position fpnl)`（**含股票**） | `(price-vwap)*volume*multiplier`（含股票） | ✅ |
| **ft2 现状** | **仅期货** | （未实现） | ❌ 照搬会变"同名不同口径 + 不可加总" |

**用户裁定**：「我觉得看齐掘金的好。它**适合放在完善的账户回测**。」⇒ 选定**对齐掘金**，但登记为**独立课题**（不是加个字段的事）

#### 掘金账务口径全文（`gm/pb/account_pb2.pyi` 字段注释 = 权威）

**Cash（账户层）**
```
nav   = cum_inout + cum_pnl + fpnl - cum_commission       ← 损益法（不用 market_value）
pnl   = nav - cum_inout
fpnl  = sum(each position fpnl)                            ← 含股票
available（无杠杆）= cum_inout + cum_pnl - cum_commission - frozen - order_frozen
available（有杠杆）= 上式 + fpnl（fpnl 先做"正负 vs frozen"截断）
market_value_long / market_value_short = 期权字段（权利仓 / 义务仓市值）
```

**Position（持仓层）**
```
price        = 当前行情价格
fpnl         = (price - vwap) * volume * multiplier        ← 股票/期货统一
fpnl_diluted = (price - vwap_diluted) * volume * multiplier
fpnl_open    = (price - vwap_open) * volume * multiplier   （适用于期货）
available    = 当前可平仓位（按标的 T+N 属性计算）
market_value = 持仓市值
```

#### ⭐ 差异的根源：`balance` 语义不同

| | ft2 `balance` | 掘金 `cum_inout` |
|---|---|---|
| 定义 | **现金余额**（买入扣、卖出加） | **累计出入金**（只记外部转账） |
| 买股票后 | **减少** | **不变** |

⇒ 掘金用"入金 + 已实现 + 浮盈 − 费用"算 nav，天然不需要 `market_value`；
ft2 的 `balance` 已被股票成本占用，故必须用"余额 + 市值 + 浮盈"。

**两者数学等价（已验证）**：
```
ft2:  balance = cum_inout + cum_pnl - cum_commission - 股票成本
      nav = balance + market_value(现价) + fpnl_期货
          = cum_inout + cum_pnl + fpnl_全部 - cum_commission        ≡ 掘金
```

#### 若要对齐，需动的整条链（不是单点改动）
1. `take_snapshot` 的 `total_fpnl` 改为**对全部持仓**累加（含股票）
2. **`nav` 表达必须连带改**：`nav = balance + market_value + fpnl` 会**双算股票浮盈**
   ⇒ 需改为 `nav = balance + 股票成本市值 + fpnl(全部)`，或引入 `cum_*` 系列走损益法
3. ~~需新增累计量追踪~~ → **降级为内部实现细节**（2026-09-17 按「内部结构适度看齐」原则调整）：
   `cum_inout`（回测里恒等于 `init_cash`）· `cum_pnl` · `cum_commission` **均不新增为对外字段**
   —— 它们是非重点的累计统计量；若走损益法表达，用**私有累加器**即可（判据：计算逻辑合理，不追求与 gm 逐行同构）
4. ⚠ `available` 的"有杠杆"分支（掘金**把浮盈计入可用**）—— ft2 是 CTP 保守口径（**不含浮盈**）、禁止浮盈加仓 ⇒ **建议不跟**

#### ⚠️ 必须拍板的 trade-off：`fpnl` 含股票 ⟷ `nav` 恒等式自证

`fpnl` 改为"Σ全部持仓"后，与 `market_value` 在**股票部分重叠**（`market_value` 已含股票浮盈）
⇒ 现行的自证恒等式 **`nav = balance + market_value + fpnl` 不再成立**（会双算股票浮盈）。

三条出路：

| 路 | 做法 | 代价 |
|---|---|---|
| **A 放弃 `nav` 自证**（倾向） | `nav` 保持 ft2 现行算法（**值不变**），`fpnl` 独立输出"全部浮盈"，文档写明两者关系 | 失去 `nav` 的可对账性（`available` 那条自证仍保留） |
| **B `market_value` 改成本口径** | `nav = balance + market_value(股票成本) + fpnl(全部)` ✅ 自证 + `fpnl` 含股票 | ⚠ `market_value` **名实不符**（叫"市值"却给成本，官网原文就是"市值"）⇒ 违背"重点参数看齐" |
| **C 引入 `cum_*` 走损益法** | `nav = init_cash + cum_pnl + fpnl − cum_commission` ✅ 自证（与掘金同构） | ⚠ 需把 `cum_*` 变成对外字段 ⇒ 违背"内部结构适度看齐" |

**倾向 A**：① `nav` 算法不变 ⇒ 零风险（最大价值）② `fpnl` 含股票满足"重点参数看齐" ③ `cum_*` 是非重点累计量，不该为它破坏"内部适度"原则
**但留话**：若将来要做完整掘金账务体系（`Cash.pnl` / 出入金 / 绩效归因），**C 才是终局** ⇒ 届时再定。

#### ⚠ 未核清的点（实施前必须确认）
掘金**股票账务**里 `balance` / `available` 的精确行为：官网 Cash 表 `frozen` 注为"仅期货实盘支持，股票实盘不支持"，
那**股票买入的资金占用体现在哪个字段**（`cum_trade`？`balance` 直接减？）**尚未核实** ⇒ **不要在确认前动手**。

#### 📊 对齐前后差异对照（2026-09-17，已核全库消费点）

**字段级对照**

| 字段 | 对齐前（ft2 现状） | 对齐后（掘金口径） | 值是否变 | 外部消费点 |
|---|---|---|---|---|
| `nav` | `balance + market_value + fpnl(期货)` | `cum_inout + cum_pnl + fpnl(全部) - cum_commission` | **不变** ✅（数学等价） | `account.py` ×3（算手数）· `analyzer.py` ×2（报告头 + `_aggregate_daily_assets` = **全部指标**） |
| `fpnl` | **仅期货** | **Σ全部持仓**（含股票） | **变** ⚠ | **零**（全库仅 `core/account.py` 内部） |
| `market_value` | 股票现价市值（`nav` 的加数） | 持仓市值（**不参与** nav 计算） | 不变 | 零 |
| `balance` | 现金余额 | **待核** | 待核 | 零直接消费 |
| `available` | `balance - used_bail - order_frozen` | `cum_inout + cum_pnl - cum_commission - frozen - order_frozen` | ⚠ **可能错**（见下） | `account.py` 内部（下单校验 / 截断） |
| `cum_inout` · `cum_pnl` · `cum_commission` · `pnl` | 无 | 新增 | — | 零 |

**数值对比**（init 100 万；股票 5 万股 @10 → 现价 12；期货空 100 手 @3500 → 现价 3400）

| 字段 | 对齐前（余额法） | 对齐后（损益法） |
|---|---|---|
| `balance` | 50 万 | 50 万 |
| `market_value` | 60 万 | 60 万（不再参与 nav） |
| `fpnl` | **1 万**（仅期货） | **11 万**（股票 10 万 + 期货 1 万） |
| **`nav`** | 50 + 60 + 1 = **111 万** | 100 + 0 + 11 − 0 = **111 万** ✅ |
| `used_bail` | 35 万 | 35 万 |

⇒ **两种算法 `nav` 结果相同**（等价性得到数值验证 ✅）

⚠️ **但数值对比同时暴露了"未核清点"** —— `available` 对不上：
```
ft2:      available = balance(50万) - used_bail(35万) = 15 万
掘金公式:  available = cum_inout(100万) + cum_pnl(0) - cum_commission(0) - frozen(35万) - order_frozen(0) = 65 万
```
⇒ **股票占用的 50 万在掘金公式里没有体现**！要么 `frozen` 实际含股票占用，要么还有未列出的项
⇒ **`available` 的表达式在核清前绝不能照搬** ❌

#### ⚠️ 对外兼容性影响（按 AGENTS.md 4 项闸门）

| 闸门 | 结论 |
|---|---|
| ① **调用点** | `fpnl` **零外部消费** ✅ · `nav` 消费点 = `core/account.py` ×3（`order_percent` / `_order_percent_future` / `order_target_percent` 算手数）+ `core/analyzer.py` ×2（报告头 + `_aggregate_daily_assets` → **全部收益/风险指标**）· `market_value` 零 |
| ② **历史结论** | `nav` 值不变 ⇒ analyzer 全部指标不变 ⇒ **不作废** ✅；`fpnl` 值变但零消费 ⇒ 无影响 |
| ③ **失败形态** | 🔴 **唯一真风险 = 静默双算** —— 若只改 `fpnl` 口径而**忘改 `nav` 表达**，`nav` 会双算股票浮盈（虚高），**analyzer 全部指标静默错误**。对策：**成对修改 + 等价性断言**（`nav_损益法 == nav_余额法`） |
| ④ **回退成本** | `take_snapshot` + `_account_dict` + `AccountSnapshot` 三处本体 + 新增 `cum_*` 追踪（涉及 `_process_order` / `_process_future_order` 的累加点） |

**风险矩阵**

| 改动 | 值变化 | 消费点 | 风险 |
|---|---|---|---|
| `fpnl` 口径 → 含股票 | 变 | **零** | 🟢 低 |
| `nav` 表达 → 损益法 | **不变** | 5 处 | 🟢 低（等价性保持） |
| ⚠ `fpnl` 改了但 `nav` 忘改 | 变（虚高） | 5 处 | 🔴 **高（静默）** |
| `available` 表达 → 掘金式 | **可能错**（股票占用丢失） | 内部 | 🔴 **不做**（未核清） |
| 新增 `cum_*` | 无 | 零 | 🟢 低 |

#### ✅ 落地建议（2026-09-17 定稿并实施）
1. ~~只对齐 `nav` + `fpnl`~~ → **实际只改 `fpnl` 口径，`nav` 的计算路径不动** —— 比"改 nav 表达式"更稳（值逐位不变）
2. **`available` 保持 ft2 余额法** —— 掘金公式未体现股票占用，**核清前不动** ✅ 维持
3. **`cum_*` 不引入**（用户：「我这里不会有中途出入金。是回测的」⇒ 那是实盘资金流水模型，回测里 `cum_inout` 恒为常数）✅ 已否决
4. **`nav` 自证取舍** → 选 **A（放弃"返回值内自证"）**：恒等式改为 `nav = balance + Σ股票成本 + fpnl`，"股票成本"原料取自 `get_position()`

#### ✅ 实施记录（甲式 · 2026-09-17 完成）

**用户拍板**：「我这里不会有中途出入金。是回测的」⇒ 走甲式

| 项 | 定稿 |
|---|---|
| `fpnl`（对外） | **Σ全部持仓浮盈**（含股票）—— 对齐掘金 `Cash.fpnl = sum(each position fpnl)` ✅ |
| `nav` | **计算路径完全不变**（`balance + 股票现价市值 + 期货浮盈`）⇒ 值**逐位一致** ✅ |
| 恒等式 | `nav = balance + Σ股票成本 + fpnl`（`Σ股票成本` 取自 `get_position()` 的 `vwap × volume`）<br>⚠ `nav = balance + market_value + fpnl` **作废**（会双算股票浮盈） |
| `market_value` / `available` | 不变 |

**代码改动（`core/account.py` 3 处）**：`take_snapshot` 拆出 `fpnl_all`（对外口径）与 `total_fpnl`（NAV 专用，路径不变）· `AccountSnapshot.fpnl` 注释更新 · `_account_dict` docstring 恒等式更新

**✅ 验证全绿**：
| 项 | 结果 |
|---|---|
| lint | 0 errors |
| 新探针 `tmp/_fpnl_all_probe.py` | `fpnl = +200,000`（股票 10 万 + 期货 10 万）✅ · `nav = 1,200,000` = 余额法独立算 ✅ · 恒等式 `balance + Σ股票成本 + fpnl` ✅ · 反例 `balance + market_value + fpnl = 1,300,000`（虚高 10 万，证明**不可同式**） |
| `test_futures_smoke.py` | `ALL DEEP-B SMOKE TESTS PASSED` |
| `_mixed_account_cash_probe.py` | full + fast 双模式全过 |
| `_index_short_probe.py` | `nav=1,003,157.89` **逐位一致** ✅ |

**⇒ §17.9 剩余**：~~`get_position()` 补 `price`（§17.3）~~ ❌ [2026-09-19] 取消 · FastAccount 对齐（§17.7 第 7 步，可选项）

#### 建议的分步
- ~~**第一步**：`get_position()` 只加 `price`~~ —— ❌ [2026-09-19] 取消（纯回测无必要）
- **第二步（本课题）**：`fpnl` 在账户层与持仓层**同时定义**，一次到位 —— 不留过渡期的同名歧义

### 17.10 官网 doc 原文锚点表（2026-09-17 定稿 —— 口径争议的唯一证据源）

**背景**：用户确认**无法用掘金仿真对照**（「目前是没法和仿真对照的。只能通过推断。从官网的 doc 手册，理解变量的关系」）
⇒ 本节所录官网**逐字原文**（myquant.cn 帮助中心 · Python SDK 数据结构页，页面标注 2026-04-24 更新）是口径推断的**唯一依据**。
此后凡涉字段口径争议：**先查本节原文，不重开讨论**；原文不覆盖的按「留白清单」维持现行裁定。

#### 一、官网原文（逐字）

**Cash（资金）** —— 12 字段中的 7 个口径字段：

| 字段 | 官网释义原文 |
|------|------|
| `nav` | **总资产** |
| `balance` | **资金余额** |
| `available` | **可用资金** |
| `fpnl` | **浮动盈亏** |
| `frozen` | **持仓占用资金（仅期货实盘支持，股票实盘不支持）** |
| `order_frozen` | **冻结资金** |
| `market_value` | **市值** |

**Position（持仓）** —— 带公式或限定语的关键字段：

| 字段 | 官网释义原文（含公式） |
|------|------|
| `fpnl` | **持仓浮动盈亏 ((price - vwap) * volume * multiplier)（根据持仓均价计算）** |
| `fpnl_open` | 浮动盈亏（**期货适用**，根据开仓均价计算） |
| `fpnl_diluted` | 摊薄浮动盈亏（**股票适用**，实盘适用） |
| `amount` | **持仓额 (volume*vwap*multiplier)** |
| `cost` | **持仓成本 (vwap * volume * multiplier * margin_ratio)** |
| `market_value` | **持仓市值** |
| `price` | 当前行情价格（**回测时值为 0**；回测 fpnl 仅换仓或每日更新，回测 price 为当天收盘价） |
| `available` | 非挂单冻结仓位（**仅适用于期货**） |
| `vwap` | 持仓均价（…实盘时期货跨天持仓自动变昨结价，**仿真是开仓均价**） |

#### 二、推断链（原文 → ft2 口径，标注强度）

| # | 推断 | 原文锚点 | 强度 |
|---|------|------|------|
| 1 | **gm `frozen` ≈ ft2 `used_bail`**（§17.5 改名 `order_frozen` 正确） | `frozen`="持仓占用资金（仅期货实盘）" + `cost` 公式含 **margin_ratio** ⇒ "持仓占用资金"即保证金口径；`cost`（单持仓）/`frozen`（账户合计）是同一概念的两级表达 | 🟢 原文+公式互证 |
| 2 | **gm `order_frozen` = 挂单冻结资金**（与 ft2 同义） | 原文"冻结资金"；Position 侧 `order_frozen`="挂单冻结**仓位**"（资金↔仓位对应） | 🟢 |
| 3 | **Cash.`fpnl` = Σ全部持仓 fpnl（含股票）** | **官方 SDK stub 明文：`fpnl`="浮动盈亏(sum(each position fpnl))"**（见下·五）；网页佐证：同表 `frozen` 标"仅期货实盘" ⇒ 限定语逐字段标注，`fpnl` 无限定即不限 | 🟢 **stub 明文** |
| 4 | **Cash.`market_value` ≈ Σ持仓 market_value** | Position.`market_value`="持仓市值"（股票/期货同字段） | 🟡 **是否含期货名义未定**（留白③） |
| 5 | **`nav` = 权益口径（含浮盈）** | 原文"总资产"；`frozen`/`order_frozen` 是"占用/冻结"语义，占用不减"总资产" | 🟡 **公式未给**（留白①） |
| 6 | **`available` = balance − frozen − order_frozen** | 三字段同表语义互补；`cost` 公式确认"占用"=保证金口径 | 🟡 **公式未给**（留白②） |
| 7 | ft2 不输出 `frozen`、以 `used_bail` 承担其角色 | 推断 1 + "仅期货实盘支持" ⇒ 回测/股票场景该字段官网即声明不适用 | 🟢 |

#### 三、⭐ 官网原文修正/强化的既有认知

1. **`cost`/`amount` 语义确认（D4 悬案解决）**：公式官方给定（见上表）——`amount`=**成本口径**持仓额、`cost`=**保证金口径**持仓成本。§17.4"可自算"的裁剪理由不变，语义猜测转正。
   ⭐⭐ **连带发现：§17.9 路线 B（nav 自证）有官网字段背书的可行版** —— 恒等式 `nav = balance + Σ股票成本 + fpnl` 中的
   "Σ股票成本"，官方字段名就是 **`amount`**（成本口径、公式给定；股票 multiplier=1 ⇒ amount = vwap×volume）。
   若 `get_position()` 输出 `amount`，恒等式可写成 `nav = balance + Σ股票 amount + fpnl` —— **每个量都有官方字段名与公式**，
   B 路线从"违背名实相符"变为"完全合规"。（是否实施另议：需裁定账户级是否同时输出合计、期货 amount（名义额）如何隔离）
2. **`price` 回测=0 + `fpnl` 回测低频更新**（§17.6 D5 已录"给真值"，此处补原文强度）：官网明示回测模式价格派生字段**不可用/每日更新**
   ⇒ ft2 `get_position()` 注入当 bar 价格是**有意超越**，且正是"gm 回测下策略本要自己做的事"（取价算浮盈）——超集方向正确，
   但字段**更新时机**与 gm 不同，策略迁移须知。
3. **Position.`available`**：网页标"仅适用于期货"，但官方 stub 给出通用公式 **available = volume − order_frozen**（见下·五）
   ⇒ ft2 股票输出 `available`（恒=volume）恰是**官方公式的零冻结特例**（ft2 无挂单冻结 ⇒ order_frozen=0），
   **非自造扩展**（"仅适用于期货"理解为：实盘数据源只对期货填充该字段）。
4. **`vwap` 跨天口径**：gm 实盘期货跨天变昨结价，仿真/回测为开仓均价 ⇒ ft2（恒开仓均价）与 gm **仿真/回测一致**、与 gm **实盘**不一致（回测无影响）。

#### 四、留白清单（官网推不出 ⇒ 维持 ft2 现行裁定）

| # | 未知项 | 官网状态 | ft2 现行裁定（维持） |
|---|------|------|------|
| ① | ~~`nav` 公式~~ → **官方公式已获得（stub，见下·五）**：`cum_inout + cum_pnl + fpnl − cum_commission`（损益法）= balance + fpnl | stub 明文 | ft2 维持余额法 `balance + 股票现价市值 + 期货浮盈`（与官方式**数值恒等**，见下·六），不引入 `cum_*` |
| ② | `available` 是否含浮盈（杠杆分支） | 无公式 | CTP 保守口径（不含浮盈，禁止浮盈加仓）—— §17.9 已裁定"核清前不动" |
| ③ | Cash.`market_value` 是否含期货名义市值 | stub 公式未给；⭐ `market_value_long/short` 官方注释是**期权字段**（权利仓/义务仓市值）——"暗示含期货名义"的旧猜测**解除** | **仅股票现价市值**（唯一计入 nav 的市值项；`market_value` 本就不参与官方 nav/available 公式） |
| ④ | ~~Cash.`fpnl` 含股票~~ → **已解**：stub 明文 `sum(each position fpnl)` | 官方明文 | Σ全部持仓（含股票）—— 甲式 = 官方口径；内部以 `future_fpnl` 区分 NAV 专用口径 |

#### 五、⭐ 证据升级：官方 SDK `.pyi` 存根自带公式（2026-09-18 发现）

网页 doc 只有字段名+四字释义；**随 gm 包分发的 `gm/pb/account_pb2.pyi`（官方类型存根，注释源自 proto 源）给出了完整公式**
—— 口径证据从"推断"整体升级为"官方明文"：

| 字段 | 官方 stub 注释原文 |
|------|------|
| `Cash.fpnl` | **浮动盈亏(sum(each position fpnl))** |
| `Cash.nav` | **净值(cum_inout + cum_pnl + fpnl - cum_commission)** |
| `Cash.balance` | no leverage: `available=(cum_inout + cum_pnl - cum_commission - frozen - order_frozen)`<br>has leverage: `fpnl=(fpnl>0 ? fpnl : (frozen < \|fpnl\|) ? (frozen-\|fpnl\|) : 0)`、`available=(cum_inout + cum_pnl - cum_commission - frozen - order_frozen + fpnl)`<br>资金余额 |
| `Cash.cum_pnl` | 累计平仓收益(没扣除手续费) |
| `Cash.used_bail` / `enable_bail` | 已用保证金 / 可用保证金（ft2 的 `used_bail` 命名有官方出处；网页未列此二字段） |
| `Cash.market_value_long/short` | **期权字段**：权利仓市值 / 义务仓市值 |
| `Position.available` | **可平总仓位(volume-order_frozen)** |
| `Position.vwap` | 持仓均价(**股票为基于开仓价的持仓均价，期货为基于结算价的持仓均价**) |

**由官方公式系唯一自洽推出的 gm 账务模型**（`nav` 式 + `balance` 隐含式 + `cum_pnl`="累计平仓收益"三式联立）：

```
balance = cum_inout + cum_pnl − cum_commission   ← 无浮盈权益（股票买入不动 balance）
frozen  = 全部持仓占用资金                        ← 股票=成本额、期货=保证金
nav     = balance + fpnl
available = balance − frozen − order_frozen      （无杠杆分支）
```

> 网页"frozen 仅期货实盘支持"只描述**实盘数据源**（券商不回传）——回测引擎里 nav/available 公式要求股票持仓也必须被
> frozen 吸收占用，否则全仓买入后 available 仍为初始资金（可无限买入），公式系自相矛盾。

#### 六、⚠ 对照结论：一个此前未识别的真实偏差（`balance` 字段值）

ft2 与 gm 是**同构模型**（偏移量成对出现）⇒ `nav` / `available` / `fpnl` **数值恒等**，但 `balance` 与"占用"字段
在**持仓期间不等**：

| 量 | gm（官方模型） | ft2（现行） | 数值 |
|---|---|---|---|
| `nav` | balance_gm + fpnl | balance_ft2 + 股票市值 + 期货浮盈 | **恒等** ✓ |
| `available` | balance_gm − frozen | balance_ft2 − used_bail − order_frozen | **恒等** ✓ |
| `fpnl` | sum(each position fpnl) | 甲式同 | **恒等** ✓ |
| **`balance`** | **无浮盈权益**（股票买入不动） | **现金**（买入扣成本） | **差 = 股票持仓 amount** ✗ |
| 占用字段 | `frozen`（含股票成本） | `used_bail`（仅期货） | 差 = 股票持仓 amount ✗（与 balance 成对，相减后消掉） |

- **含义**：依赖 `balance` **绝对值**的策略（如按 balance 比例算仓位）在两平台行为不同；依赖 `nav`/`available`/`fpnl`
  或组合 `balance − used_bail` 的策略**不受影响**。ft2 内部校验与下单全部走 `available`/`nav` ⇒ **回测数字不受影响**（已回归验证）
- **处置**：ft2 维持现金模型不动（改成 gm 模型 = 改所有策略手数，违背兼容性闸门②），仅文档化此差异；
  策略迁移指南应提示"balance 两平台口径不同"

#### 七、⭐ 根因：gm 是**多账户架构**，股票 / 期货 / 期权天然分账（2026-09-18 SDK 证实）

SDK 源码证据（`gm/model/account.py` · `gm/model/storage.py`）：

```python
class Account(object):
    """账户"""
    def __init__(self, id, name, cash, positions, conn_status):
        self.cash = cash          # 每个账户**自己的** Cash
        # inside_positions: (symbol.side) → Position，也是账户私有

# context.accounts → Dict[account_id, Account]（多账户）；注释原文：
# "只有一个账户 且未有account_id 的情况下返回唯一用户"
```

⇒ **gm 的公式（nav/available/frozen）都是"单账户内"的公式**，且每个账户只服务**一个市场类型**：

| 账户类型 | frozen 的内容 | 网页"frozen 仅期货实盘支持"的真实含义 |
|---|---|---|
| 期货账户 | 保证金（= `cost`） | 有值 ✅ |
| 股票账户（回测/仿真） | 股票持仓成本 | 有值（否则全仓买入后 available 不减，公式自相矛盾） |
| 股票账户（**实盘**） | 不回传（券商接口无此字段） | "不支持"只描述**实盘数据源**；股票实盘的 balance/available 由券商直接给 |
| 期权账户 | — | `market_value_long/short`（权利仓/义务仓）是期权账户的字段 |

**⇒ 三个连锁结论**：
1. **gm 世界里不存在 ft2 的"混用账户"** —— 股票与期货分属两个账户、**两笔独立资金**，期货占用保证金不影响股票账户的 available。ft2 单账户里"股票买入吃掉期货保证金"的 bug（§17.9 修复），在 gm 架构下**结构上不可能发生**
2. ft2 的单账户混合账务（用户 2026-09-17 拍板"我们的账户是单账户"）= 把 gm 的两个账户合成一笔钱 ⇒ **混用策略的资金数字与 gm 天然不可比**（不是口径没对齐，是账户架构不同）：gm 跑对冲 = 两个账户各配资；ft2 = 一个账户、股票与保证金互相约束
3. **对齐边界就此清晰**：纯股票策略 / 纯期货策略（单一市场账户）⇒ ft2 与 gm 逐字段可比（nav/available/fpnl 恒等已证）✅；**混用对冲策略** ⇒ 资金约束天然不同，**不应以 gm 数字为基准校验 ft2**

### 17.11 下单必传面规范 v3（2026-09-18 定稿 —— 签名级约束）

**背景**：`position_effect` 的默认值（`Open`）是"单一股票账户时代"的简化——2026-03-24 `2854d72`（首次按 gm 形状重构账户类：文件头"枚举常量-参考掘金SDK规范"）随 `side`/`order_type` 一并引入，当时纯股票、effect 无计算意义；
账户覆盖期货（2026-08-04）与两融（2026-09-18）后，同一参数变为**语义参数**——默认值从"简化"变成"隐患"（裸 `Sell` 静默变"Sell+Open=开空"，§16 语义陷阱）。
用户裁定：「按严谨处理，规范看齐，适配兼容，**从根源处理**」⇒ 下列规范**替换** 2026-09-17 的过渡版"语义守卫"（守卫是补丁，签名是根源）。

#### 规范条款（ft2 下单面 · 与 core/AI.md §2 同步）

| # | 条款 | 判据/理由 |
|---|------|-----------|
| 1 | `order_volume/value/percent` 签名 = `(symbol, X, side, *, position_effect, price=0, note='')`；`order_target_*` = `(symbol, X, position_side, *, price=0, note='')` | 前 3 位与 gm 同位；其余关键字化，消灭位置错位空间 |
| 2 | **`position_effect` 必传（keyword-only required）** | **省略会多义**（`Sell+Open`=开空 vs `Sell+Close`=平多）⇒ 全库唯一必传参数 |
| 3 | **不设 `order_type`**（2026-09-18 删除；gm 必传 ⇒ 声明差异） | 回测**零消费**（无撮合分支、仅记录）+ 与自家 `credit_*`（早已裁剪该参数）一致 + 既有原则"只保留影响回测结果的参数" |
| 4 | `price` 默认 `0`（gm 逐字同）；0/None = 未指定 → 当 bar 价成交 | 全入口 falsy 合并（`price or self._get_price` 系原设计 DNA）⇒ 与旧 `None` **零行为变化** |
| 5 | 值域：全品种 4 枚举值；股票（未注册）仅 `Open/Close`（平今/平昨 → `ValueError`）；合约 (side,effect) 组合走 `FUTURE_ORDER_MATRIX` | 必传解决"有没有"，值域解决"对不对" |
| 6 | 失败形态：省略 effect / 传 order_type / 4+ 位置参 → **原生 `TypeError`**；非法值 → `ValueError`；**无静默退化路径** | **刻意不用 ValueError**——调用侧 `except (ValueError, RuntimeError)` 会静默吞掉；TypeError 才能响亮失败逼适配 |

#### 迁移差异（双向各一行，均响亮报错，写入迁移清单）

| 方向 | 动作 |
|---|---|
| ft2 → gm | 补 `order_type=OrderType_Limit`（gm 必传） |
| gm → ft2 | 删 `order_type=...`（unexpected keyword）；`position_effect` 必须关键字传参 |

#### 实施记录（同批完成，2026-09-18）

- **代码**：6 签名改造 + `_check_position_effect`（值域校验；`_resolve_position_effect` 守卫退场）+ 内部调用全关键字化 + 担保品买卖显式开平（`credit_buying/selling_on_collateral`）+ 记录链去 `order_type` 线程（`TradeRecord.order_type` 字段保留恒 `Limit`，**回执 dict 形状不变**）
- **消费端**：signals/v4 · factor/v5（补 effect）；signals/v5 · factor/v6 · pms/v1 · skills 模板（本已合规）；探针 6 条同步 + `tmp/_order_api_spec_probe.py` 新建（12 用例 × full/fast = 24/24）
- **验证**：规范探针 24/24 · smoke · index（nav=1,003,157.89 **逐位一致**）· mixed · fpnl · credit（32/32）· matrix · percent-close · sigengine · planA（9/9）· SigEngine allow_short 真实 run · E2E full/fast（SR 差 0.000）

### 17.12 两融无感化（2026-09-18 二次定稿 —— 注册表 → 覆盖表）

**用户裁定**：「注册品种有点麻烦……我现在反而觉得有点不想注册了。既然下单函数可以识别多、空开仓，我完全可以直接通过下单参数来处理。不需要逐个注册。这样才是无感丝滑。」
⇒ **信用层取消准入门槛**：`credit_*` 的调用本身即完整声明（体验对齐 gm —— 策略不维护标的池，由柜台裁决；ft2 由账户级默认裁决）。

| 项 | 变更 |
|---|---|
| 未注册标的 | `credit_buying_on_margin` / `credit_short_selling` **直接可用**（规格即时回落 `credit_config`：默认费率/比例 + 全部放行；不写入注册表） |
| `register_credit` | **[统一参数] 2026-09-18 晚 已删除**（用户："两融基本以统一参数为主"）→ 参数唯一来源 = 账户级 `credit_config`；`default_pledge_rate` 两档折算率合并为 `pledge_rate`；**[去资格化] `marginable`/`shortable` 开关已删** |
| 判定基准 | "信用仓"判定从注册表 → **方向/台账**：`_position_nav_parts`（非合约 Short=融券）· `_credit_liability`（排除合约空仓）· `_get_available_cash`（冻结按台账扣减）——三处不改会静默算错（空头当资产 / 负债漏计 / 冻结不扣） |
| 互斥硬闸 | **保留并升级**：合约账务 ⇄ `credit_*` 双向拒绝；排除判定 `_credit_engaged` = 注册表 **或** 台账（拦"无感用两融后再注册合约"的绕过路径） |
| 资格管理 | **不做（去资格化）**：无任何准入/资格开关；想限制就在策略层不调用 `credit_*`（调用即声明） |

**验证**：`tmp/_credit_probe.py` **42/42**（full+fast；场景 D 无感：D1 未注册融资买入 · D2 未注册融券+冻结扣减 · D3 覆盖费率生效 · D4 注册不改变放行 · D5 无感使用后注册合约被拒；B4 改为"合约⇄两融互斥"闸）+ 规范探针 24/24 + smoke + mixed 全绿。

### 17.13 账户类型（口径分流 + 去注册）（2026-09-18 **已实施**）

**用户定调**：「不用混合模式，反而简单了——声明为期货，指数默认代替期货品种交易；个股普通交易，也可以用信用下单来交易两融。」

> **[2026-09-18 晚 修订]** 用户复核主场景：「最开始是通过指数代替 ETF 回测，所以默认应该是**股票账户状态**，不是期货账户状态」
> ⇒ 默认由 `futures` 改回 **`stock`**；合约口径（指数/期货双向）改为**显式声明**。

| 项 | 变更 |
|---|---|
| 类型枚举 | `account_type='stock'`（**默认**，[当晚修订]）/ `'futures'`（显式）—— 两值（`mixed`/`credit` 未列入实现） |
| `futures` 型（显式声明） | 指数/期货 → 合约口径（第 0 笔起，**免注册**）；个股/ETF → 现货（现金）；`credit_*` 正交可用 |
| `stock` 型（**默认**） | 指数也走现货——**指数代 ETF 主场景**；期货品种入口拒绝 |
| `register_shortable` | **删除**（account + backtest 双端，含旧名 `register_index`）；迁移 = ① 指数合约口径显式声明 `futures` ② 自定义规格 `future_config['contracts']` ③ 整 run `set_account_type` |
| 严格拒绝 | 个股 `Sell+Open`/`Buy+Close` → 拒绝并给出路；`stock` 型期货品种 → 拒绝；**显式声明优先于账户类型** |
| 比例旋钮 | `future_config['default_margin_ratio']`（默认 1.0 = 1:1 全额），futures 型指数自动规格读取 |
| 落点 | `_is_index` + `_has_contract` 分流 · `_get_contract` 指数兜底层 · `_reject_by_account_type`（`order_volume/percent/value` 入口闸）· 两账户构造点 + `__slots__` · Engine/Backtester 透传（`set_account_type`）+ `run_fast` 同步 |

**✅ [2026-09-18 晚 修订] 默认 = stock**：未声明 run 的指数 = 现货口径（**零行为回归**——与 account_type 引入前一致）；指数做空/期货 → 显式 `set_account_type('futures')`（或 `future_config['contracts']` 单点）。此前"默认切换代价"（futures 默认时代）已随修订撤销。

**验证**：`tmp/_account_type_probe.py` **44/44**（full+fast：新增 D 默认段〔未声明=stock：指数现货/开空拒绝/期货品种拒绝/显式 futures 后免注册〕· F 型指数/个股分流 · 混用互不吃 · 旋钮 · 特例 · S 显式 stock · 两融通用）；存量探针全绿且**指数做空族显式 `futures` 声明后数字逐位一致**（index `nav=1,003,157.89` · matrix `999,657.63` · percent-close `1,017,777.78` · sigengine · planA 9/9 · credit 42/42（互斥用例改用 `register_contract`）· 规范 24/24 · smoke · mixed · fpnl · e2e · allow_short `1,226,500.00`）。

---

## 十八、⭐ 超级账户：单池资金纪律（关键细节 · 2026-09-18）

> **用户定调**：「这个账户要作为超级账户的视觉，钱是公用的。」
> ⇒ 现货 / 合约 / 信用**三条业务线共用同一个资金池**，所有资金校验读同一本账。
> 本章 = 单池的占用矩阵与交叉纪律；**§18.1–18.4 为已实现事实**，§18.5–18.6 为待实施方向。

### 18.1 占用矩阵（六条线的真实记账行为）

| 业务线 | 对 `balance` | 对 `used_bail` | 对"融券冻结" | 对普通 `available` 净影响 | 对信用额度 |
|---|---|---|---|---|---|
| 现货买入 | −金额−费 | — | — | **−金额−费** | +担保品（市值×折算率） |
| 现货卖出 | +金额−费−税 | — | — | +金额−费−税 | −原折算 |
| 合约开仓 | −手续费 | +保证金 | — | **−保证金−费** | −保证金 |
| 合约平仓 | +盈亏−费 | −保证金释放 | — | +盈亏−费 | 释放 |
| 融资买入 | **不动** | — | — | **不动** | −本金×融资保证金比例 |
| 融券卖出 | +净所得 | — | +净所得 | **0（进池即冻）** | −卖出额×融券比例 |
| 买券还券 | −买回成本 | — | −解冻 | −成本+解冻 | 释放 |
| 直接还券 | 不动 | — | −解冻 | +解冻 | 释放 |

### 18.2 两条"可用"公式——互扣对方（单池核心纪律）

```python
# ① 普通链路唯一验资口径（现货买入 / 合约开仓 / order_percent 截断）  core/account.py:794
available = balance − used_bail − 融券冻结所得 − order_frozen

# ② 信用开仓额度（两融专用）  core/account.py:1018
marginavl = balance − 融券冻结 + Σ(非合约持仓市值×折算率)
            − Σ融资本金×融资比例 − Σ融券市值×融券比例 − used_bail − 利息
```

- 两条公式**都扣对方**：合约保证金挤压股票买入（①扣 `used_bail`）；融券冻结挤压一切（①②同扣）；信用占用挤压信用额度但**不挤现金**（融资不花 `balance`，普通 `available` 合理不动）
- ⚠ **历史教训**（2026-09-17 已修）：混用账户"股票买入吃掉期货保证金 → 合约端穿仓 + NAV 虚高"——3 处校验统一改走实时 `_get_available_cash()`；探针 `tmp/_mixed_account_cash_probe.py` 固化（用例④中间地带）
- 口径说明：①是**实时**口径（同一 bar 连续成交即刻反映）；`get_account()['available']` 来自**快照**（滞后 ≥1 bar，用于"当时可见信息"视图）——算可下单量必须用实时口径

### 18.3 口径稳定性 × 资金安全（为什么不会"翻账"）

账务口径由 **（账户类型 × 品种类）在初始化时一次性确定**，run 内恒定（[2026-09-18 简化] 首单识别/定格机制已随 `mixed` 删除而退场）：

- 指数 / 期货品种 → 合约口径（保证金、双向、无印花）；个股 / ETF → 现货口径（现金）——从第 0 笔起固定
- ⇒ **不存在中途换账务的可能**（换账务 = nav 断裂：现货多 `+现值市值` → 合约多 `+fpnl`，瞬间差一个成本额；且伴随费率漂移——"多头 vs 多空 费率误读"的根源）
- 个股做空 = **两融（`credit_*`，负债式）**——与合约账务同标的互斥（互斥闸照旧）；要把个股按合约口径交易 → per-symbol 特例声明（初始化）

### 18.4 五个"活细节"（文档化 + 探针固化，缺一不可）

1. **同 bar 顺序敏感性**：先买股票还是先开合约，验资读的都是实时口径 ⇒ 可成交量不同；回测固有，不引入"自动排序"
2. **保证金/冻结随现价浮动**：合约浮亏 → `used_bail` 上升 → 挤压其它线买入能力（特性，非 bug；不冻结在开仓价）
3. **费率形状按标的口径并存**：现货/信用（佣金+印花；融券卖出照收印花）· 合约（手续费，无印花）——同一 run 内不同标的形状不同 = **设计**
4. **融券冻结是"死钱"**：唯一出口 = 买券还券——买股票、开合约、担保品买入三处全拦（已核）
5. **nav 恒等式四线并存仍成立**：`nav = balance + Σnav_add − liability`（现货 mv / 合约 fpnl / 融券负债，加总无交叉）

### 18.5 探针矩阵（待实施时落地）

| 新增 | 内容 |
|---|---|
| 超级账户综合 | 股票多 + 指数空 + 融券空 + 真期货**四线并存** → 断言 ①nav 恒等式 ②两条可用公式 ③各自费率形状 ④互不吃 |
| 首单定格 | 未用标的 `Sell+Open` 自动合约 · 已现货 `Sell+Open` 报错 · `Buy+Close` 无空仓报错 · 信用互斥 |

回归：credit 42/42 · 规范 24/24 · index（nav 逐位）· fpnl · mixed · planA 9/9 · e2e · smoke · short×3

### 18.6 关联设计：账户类型（[2026-09-18] **已实施**，见 §17.13；[当晚修订] 默认 = `stock`）

**收敛为两个值（`mixed` 删除）**：

| 账户类型 | 指数 | 期货品种 | 个股 / ETF | 两融 `credit_*` |
|---|---|---|---|---|
| **`stock`（默认）** | 现货（**指数代 ETF 主场景**） | ✗ 拒绝 | 现货（严格，见下） | ✓ 可用 |
| `futures`（显式声明） | **期货口径（自动，第 0 笔起）** | 期货口径 | **现货（普通交易，现金）** | ✓ 可用 |

> **[2026-09-18 简化]** 用户定调：「不用混合模式，反而简单了——声明为期货，指数默认代替期货品种交易；
> 个股普通交易，也可以用信用下单来交易两融。更直接、完善。」
> **[2026-09-18 晚 修订]** 用户复核主场景：「最开始是通过指数代替 ETF 回测，所以默认应该是**股票账户状态**」
> ⇒ 默认 `futures` → **`stock`**（指数代 ETF = 现货语义）；指数合约口径（做空/双向）改为**显式声明**。
> ⇒ **删除**：`mixed` 型 · 首单定口径/定格机制 · 类型级 `credit_*` 隔离；
> **保留**：① 按品种类自动分流（futures 型：指数/期货 → 合约、个股 → 现货）② per-symbol 特例声明 ③ 同标的两融 ⇄ 合约互斥闸（原有）。
>
> ✅ **默认 = stock（零行为回归）**：未声明 run 里的指数 = 现货口径（与 account_type 引入前一致）；
> 指数做空/期货 → 显式 `set_account_type('futures')` 或 `future_config['contracts']` 单点声明。
>
> 个股在两种类型下均为**现货**：`Sell+Open` / `Buy+Close` → **明确报错**（做空个股走 `credit_*`，或 per-symbol 特例声明）。

- 特例工具（不变）：`future_config['contracts'][sym]` 给任意代码开合约口径 · `default_margin_ratio` = 比例旋钮（默认 1.0）
- `register_shortable` 仍**删除**（account + backtest 双端）；股票开空 = 两融（`credit_*`）或特例声明

### 18.7 子账户化评估结论（2026-09-18 · **不做**）

**结论：保留单账户**（"大账户管理"足够）。子账户化的爆炸半径实测（`account.py` 2738 行）：
`self.balance` **53 处** · `positions` 访问 **30 处** · `used_bail` **43 处** · `_credit_ledger` **28 处** · `_has_contract` 路由 **17 处**——
且共享池下"子账户间占用/结算"必须在跨账户规则里**重写 §18.2**（复杂度是**增加而非转移**；gm 亦无"共享池子账户"原型）。

| 需求 | 方案 | 成本 |
|---|---|---|
| 分线呈现（看得清） | 只读视图 `line_view(...)` | 半天级、零风险 |
| **简单资产比例限制** | **校验层（单账户）**——入口校验"该线占用份额 ≤ 上限"，超限 → 明确报错（不静默截断） | 几十行（可选件） |
| 分线资金隔离 / 熔断 / 多策略隔离 | 真子账户化 | 多天 + 多轮回归；仅在需求真正出现时单独排期 |

> ⚠ 语义边界：单账户的比例限制 = **软约束**（限制"开仓占用份额"）；盈亏仍是全账户的（`nav` 一条公式）
> ——这正是"钱公用"的含义。需要"某线亏光不影响其它线"才是子账户（资金隔离），**已明确不做**。

---

## 附：本次会话未实施事项汇总

| 事项 | 状态 | 备注 |
|------|------|------|
| 两融 `CreditAccount` 全套（§五~§九） | ⏸ 待拍板 4 项 | 方案完整 |
| 信号层三态 `stateful_signal_short`（§十三） | ⏸ 待拍板 | 形态 A/B 已对比 |
| ~~自动做空识别（§十六）~~ → **账户类型（§17.13）** | ✅ **已实施** | `stock` 默认 / `futures` 显式（[当晚修订]）；`register_shortable` 已删除；探针 **44/44** |
| **超级账户单池资金纪律（§十八）** | ✅ **已记录** | 占用矩阵 + 两条可用公式（已实现事实）+ 5 活细节 + 探针矩阵 |
| `register_index` 默认值统一 `1.0`（§15.4） | ⏸ 一行改动 | 建议做 |
| `run_fast` 补带 `_contracts`（§15.4） | ⏸ 一行改动 | 根治 Engine 层 |
| `VectorBacktester` 负权重手续费 | ⏸ 已记录 | 纯多头不受影响 |
| 子账户化（共享池） | ❌ **已评估·不做** | 单账户足够：分线呈现=只读视图 · 比例限制=校验层（§18.7） |
| FastAccount 两融剥离（拆 `_CreditMixin`） | ❌ **已评估·不做**（2026-09-19） | 保持"继承全账户（含两融）+ 不保留交易记录"模型（用户拍板"直接按这个功能就好了"）：单一实现源、两融零成本继承（不调用=零激活）；差异**仅记录面**（daily_assets / `get_account` 2 键 / 无 `get_orders`） |
| **标准 Account 契约实施（§十七）** | 🟡 **部分实施（收敛定型）** | ✅ `frozen`→`order_frozen` 改名 + 纳入 `get_account()` 输出（§17.5）；❌ `get_position()` 补 `price` [2026-09-19] 评估·不做（纯回测无必要）；🟡 FastAccount 9 键对齐 = 可选 |
| **`market_value`（账户层）** | ✅ **已实施**（§17.8） | 输出键 8 → 9，`nav` 恒等式可自证；回归逐位一致 |
| **账务口径对齐掘金（§17.9）** | 🟡 **`fpnl` 已实施 · `cum_*` 否决** | ✅ `fpnl` 改为 Σ全部持仓（含股票），NAV 路径不动 ⇒ 值**逐位不变**；❌ `cum_*` 否决（回测无出入金）；❌ `get_position()` 补 `price` [2026-09-19] 取消 · 🟡 FastAccount 对齐 = 可选 |
| 下单路径读快照 `nav`（§17.6 D1） | ⏸ 仅文档化 | 改它会改所有 order_percent 策略手数 |
