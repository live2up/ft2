# 后续升级 ft2.core 的账户管理

> 生成日期：2026-09-16
> 触发：用户希望用指数（而非期货数据）做多空回测，探索空头策略；讨论两融是否融入账户体系
> 状态：
> - ✅ **指数做空（方案 C）已可用** —— 已实测盈亏精确，见 §十一-B
> - ✅ **Backtester 方案A 已实施** —— 幂等/配置后置/注册透传/fast 基准，9/9 验证 + 回归全绿，见 §十五
> - ✅ **[2026-09-17] `register_index` → `register_shortable`** —— 见下方「2026-09-17 变更」
> - ⏸ **自动做空识别待拍板** —— `position_effect=Unknown` 默认 + 懒注册，gm 兼容已审计，见 §十六
> - ⏸ **两融部分待拍板 4 项**（见 §十一），方案已完整设计，未动代码
> - 📖 **gm 下单函数体系参考**见 §8.6（2026-09-16 研究补充）
> 涉及文件：`core/account.py`、`core/backtest.py`、`core/analyzer.py`、`signals/v5/expression.py`、`signals/v5/engine.py`
> 未实施事项汇总见文末「附」。

> **2026-09-17 变更：`register_index` → `register_shortable`**
> - **改名理由**：该函数实际可为**任意品种**（指数/个股/ETF）注册合约规格 —— `_has_contract` 只看 symbol 是否已注册、与品种类型无关；原名暗示只支持指数，已造成"该不该用它注册个股"的困惑
> - **签名收窄**：`(symbol, multiplier=1, margin_ratio=1.0)` —— 只暴露**影响回测结果**的字段；`price_tick` / `exchange`（纯交易规则元数据：回测按市价成交、交易时段由数据 `eob` 驱动）与 `margin_ratio_near`（仅对**有交割日**的期货合约生效，指数不触发）均移除
> - **默认值统一**：`margin_ratio` 默认 `0.10 → 1.0` —— 此前 `account.register_index(0.10)` 与 `backtest.register_index(1.0)` 不一致，同一动作走不同入口得到不同杠杆且静默生效；规格默认值现收敛到模块级 `shortable_spec()` **单一来源**
> - **迁移**（**旧名已删除、不留别名**）：`account.register_index(...)` → `account.register_shortable(...)`；`bt.register_index(...)` → `bt.register_shortable(...)`
> - ⚠ 本文档为 2026-09-16 的历史记录，**下文出现的 `register_index` 均为改名前的历史称谓**，按上表对应阅读；§15.4 的"默认值统一"待办已随之完成

> **速查（最小可用路径）**
> ```python
> # on_init
> context.account.register_shortable('000300.SH', multiplier=1, margin_ratio=1.0)   # 1:1 全额
> # 开空（position_effect 必须关键字传参，见 §11-B.2 参数陷阱）
> context.account.order_volume('000300.SH', 100, OrderSide.Sell, position_effect=PositionEffect.Open)
> # 平空
> context.account.order_volume('000300.SH', 100, OrderSide.Buy,  position_effect=PositionEffect.Close)
> ```
> 探针脚本：`tmp/_index_short_probe.py`（可复跑验证）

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
    """两融标的规格 — 字段对齐掘金 credit_get_borrowable_instruments"""
    symbol: str
    marginable: bool = True          # 可融资（可做多）
    shortable: bool = False          # 可融券（可做空）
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
| 5 | `credit_get_borrowable_instruments_positions` 券源查询 | 无 | 低 |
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

ft2: order_volume(symbol, volume, side, order_type=OrderType.Limit,
                position_effect=PositionEffect.Open, price=None, note='')
                ↑ 前 6 个参数顺序完全一致
```

| 参数 | gm | ft2 | 状态 |
|------|----|----|------|
| `symbol / volume / side / order_type / position_effect / price` | ✓ | ✓ | ✅ **顺序一致** |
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

| # | 选项 | 选项 A | 选项 B | 倾向 |
|---|------|--------|--------|------|
| 1 | 交付节奏 | 两步：先口径收敛，再加两融 | 一步到位 | **两步**（先收敛能让两融接入点从 3 处变 1 处） |
| 2 | 范围 | 只做融券做空 | 融资 + 融券全做 | **全做**（对称，多做融资只 +30 行） |
| 3 | 利息 | 懒计算（零 Engine 改动） | 逐日计提 | **懒计算** |
| 4 | 强平 | 只记录不触发 | 模拟强平 | **只记录**（探索阶段不引入新变量） |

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
# 策略 on_init
context.account.register_credit('000300.SH', shortable=True, sec_rate=0.086)
context.account.register_credit('600000.SH', marginable=True, fin_rate=0.056)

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
# 不需要真实期货数据，用已有指数 OHLCV 即可
context.account.register_credit('000300.SH', shortable=True, sec_rate=0.086)

# 想更贴近期货 → 调高 sec_margin_ratio（如 0.12 模拟期货保证金）
context.account.register_credit('000300.SH', shortable=True, sec_margin_ratio=0.12)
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

## 附：本次会话未实施事项汇总

| 事项 | 状态 | 备注 |
|------|------|------|
| 两融 `CreditAccount` 全套（§五~§九） | ⏸ 待拍板 4 项 | 方案完整 |
| 信号层三态 `stateful_signal_short`（§十三） | ⏸ 待拍板 | 形态 A/B 已对比 |
| 自动做空识别（§十六） | ⏸ 待拍板 | gm 兼容已审计 |
| `register_index` 默认值统一 `1.0`（§15.4） | ⏸ 一行改动 | 建议做 |
| `run_fast` 补带 `_contracts`（§15.4） | ⏸ 一行改动 | 根治 Engine 层 |
| `VectorBacktester` 负权重手续费 | ⏸ 已记录 | 纯多头不受影响 |
