# ft2 ↔ 掘金 gm 对齐全景对照（唯一索引）

> **版本：v1.0 | 日期：2026-09-18 | 定位：对齐现状的唯一索引**
>
> 本文只回答四个问题：**ft2 与 gm 差在哪 · 为什么差 · 数值是否可比 · 怎么复核**。
> 口径的**推导过程**不在此重复，见下表「ft2 深层文档」链接。
> 凡涉"ft2 该不该跟 gm"的争论 → 先查本文「差异定性」；凡涉字段公式出处 → 先查 §17.10 锚点表。

## 〇、证据源（本表所有结论的出处）

| 层 | 位置 | 用途 |
|---|---|---|
| gm 官方网页 | myquant.cn/docs2「数据结构」页 | 字段释义（四字级，**无公式**） |
| gm SDK 源码 | `gm/api/trade.py`（`order_*`）· `gm/api/credit.py`（`credit_*`，13 个）· `gm/model/account.py`（多账户）· `gm/api/query.py`（查询） | **函数签名权威** |
| gm SDK 存根 | `gm/pb/account_pb2.pyi` | **字段公式权威**（网页没有的公式在这里：`nav`/`fpnl`/`balance`/`available`/`cost`/`amount`） |
| ft2 深层文档 | `docs/archive/后续升级ft2.core的账户管理_归档20261023.md` §17.10（官网原文锚点表 + 推断链 + 留白清单）· §五~§九（两融设计）· `core/AI.md` §2.1~§2.3 | 口径推导与实现细节 |
| ft2 记忆 | `.codebuddy/memory/MEMORY.md` §十 | 对齐过程结论 |

**复核工具**：下单参数面（`gm/api/trade.py` ↔ `core/account.py` 的 6+8 个 def）· 回归资产 `tmp/{test_futures_smoke,_index_short_probe,_mixed_account_cash_probe,_fpnl_all_probe,_credit_probe}.py`

---

## 一、架构层

| 维度 | gm | ft2 | 性质 |
|---|---|---|---|
| **账户模型** | **多账户**：`Account(id, name, cash, positions, status)` 每账户私有账本（`gm/model/account.py`）；`context.accounts` → Dict[account_id, Account]；下单函数带 `account` 参数 | **单账户**（用户 2026-09-17 拍板）：`AccountManager`/`FastAccount` 单账本，无 account 维度 | 架构级分歧（有意） |
| **市场隔离** | 一账户一市场类型（股票/期货/期权**分账户、资金物理隔离**）——因此 gm 不存在"股票买入吃掉期货保证金"问题 | 单账户三账务模型并存：三张注册表分流（`_contracts` 期货 / `_credit_specs` 两融 / 默认股票），资金共池 | 架构级分歧（有意）；**纯市场策略数字可比，混用场景不可比** |
| **持仓表 key** | 3 元组 `(symbol, side, covered_flag)`（covered_flag=备兑仓） | 2 元组 `(symbol, side)` | 合理简化（不做备兑） |
| **引擎形态** | 引擎在 C SDK，context 是重对象（缓存/账户/回调集中） | 纯 Python，Engine 实例持状态，context 轻量（时钟+订阅+`data()` 委托） | 实现差异 |
| **模式支持** | 回测 / 仿真 / 实盘；**两融仅实盘**（官网原文："融资融券暂时仅支持实盘委托，不支持仿真交易"） | 纯回测；**两融可回测** | ⭐ 反向超越 |

**混用场景的定性**（2026-09-18 结论）：ft2 单账户混用 = 把 gm 的两个账户合成一笔钱。
⇒ 同样一个"股票多头 + 股指空头对冲"策略：gm 需两账户各配资（互不约束），ft2 一个账户（互相约束）。
**不应以 gm 数字为基准校验 ft2 的混用策略**；纯股票 / 纯期货策略逐字段可比（见 §二）。

---

## 二、算法层（账务模型）

| 维度 | gm（官网 + SDK 存根公式） | ft2 | 数值关系 |
|---|---|---|---|
| **nav** | 损益法：`cum_inout + cum_pnl + fpnl − cum_commission`（存根明文） | 余额法：`balance + Σnav_add − liability` | **逐位恒等**（探针 `_fpnl_all_probe` 证明；不引入 `cum_*`） |
| **balance** | **无浮盈权益**（股票买入不动） | **现金**（买入扣成本） | 持仓期间差 = 股票持仓 `amount`（⚠ 已文档化：直接读 balance 绝对值的策略两平台行为不同） |
| **占用** | `frozen` = 全持仓占用（股票成本+期货保证金；仅期货实盘填充）· `order_frozen` | `used_bail`（仅期货保证金）+ 信用冻结所得（融券卖出所得）+ `order_frozen` | `available` **数值恒等**（余额−占用的结构同构） |
| **fpnl** | `Σ每持仓 fpnl`（存根明文 `sum(each position fpnl)`） | 甲式同（含股票 + 融券空头，`Position.fpnl` 公式逐字同） | **恒等** ✅ |
| **market_value** | 持仓市值（**不参与** nav/available 公式） | 仅股票现价市值（不参与 nav） | 角色一致 ✅ |
| **available** | 无杠杆：`balance − frozen − order_frozen`；**有杠杆：再 + fpnl**（存根给了 clamp 公式） | CTP 保守：`balance − used_bail − order_frozen`（**不含浮盈**，禁止浮盈加仓）；信用模式开仓额度走 `_calc_credit_margin()` | 无杠杆分支同构；有杠杆分支**有意不跟** |
| **保证金** | `cost = vwap × volume × multiplier × margin_ratio`（单比例） | 三级解析（注册 > 品种配置 > 默认）+ **`margin_ratio_near` 临近交割分级** | ft2 更细 |
| **利息** | 实盘按日实扣（`ffe`/`dfee`/`cum_*`） | **懒计提**（`principal × rate × 自然日/360`，负债变更点即断点，数值精确） | 数值等价，零逐日钩子 |
| **费用** | 柜台费率 | `fee_config`：佣金 + 印花税 + 最低佣金；期货 `per_lot`/`per_value` | 回测自管 |
| **强平** | 券商侧自动强平 | 只记录 `maintain_ratio` + `< close_line(1.3)` 拒**新开**信用仓 | 有意分歧（探索期不引入新变量） |
| **成交** | 委托状态机 + 撮合 | **即时全额成交**（无滑点/冲击成本/涨跌停约束） | ⚠ 已知缺口在**引擎层**（不属于账户层） |

**权益恒等式（ft2 侧唯一式）**：`nav = balance + Σ nav_add − liability`，其中
`liability = Σ融资本金(含利息) + Σ融券现价市值 + Σ融券利息`；
持仓贡献唯一来源 = `_position_nav_parts()`（股票 Long → +现价市值 / 期货 → +fpnl / 融券 Short → 0 且 liability 承担）。

---

## 三、函数层

### 3.1 下单 —— `order_*` 6 个 ✅ 对齐

**逐字签名并排**（`gm/api/trade.py` ↔ `core/account.py`）：

```python
# gm
order_volume(symbol, volume, side, order_type, position_effect, price=0,
             trigger_type=0, stop_price=0, order_duration=Unknown, order_qualifier=Unknown, account="")
order_value(symbol, value, side, order_type, position_effect, price=0, order_duration, order_qualifier, account="")
order_percent(symbol, percent, side, order_type, position_effect, price=0, order_duration, order_qualifier, account="")
order_target_volume(symbol, volume, position_side, order_type, price=0, order_duration, order_qualifier, account="")
order_target_value(symbol, value, position_side, order_type, price=0, ...)
order_target_percent(symbol, percent, position_side, order_type, price=0, ...)

# ft2（[规范 v3] 2026-09-18：前 3 位位置参数；position_effect 必传·keyword-only；不设 order_type；price=0）
order_volume(symbol, volume, side, *, position_effect, price=0, note='')
order_value(symbol, value, side, *, position_effect, price=0, note='')
order_percent(symbol, percent, side, *, position_effect, price=0, note='')
order_target_volume(symbol, volume, position_side, *, price=0, note='')
order_target_value(symbol, value, position_side, *, price=0, note='')
order_target_percent(symbol, percent, position_side, *, price=0, note='')
```

**逐参数对照**：

| # | 参数 | gm | ft2 | 判定 |
|---|---|---|---|---|
| 1 | `symbol` / 量 / `side` | 必传 · 位置 1-3 | 逐字同 | ✅ |
| 2 | `position_side`（target 系列） | 必传 · 位置 3 · 无 `position_effect` | 逐字同 | ✅ |
| 3 | `order_type` | **必传无默认** | **不设该参数**（2026-09-18 v3 删除；回测无委托类型语义、全库零消费） | ⚖ 声明差异：ft2→gm 迁移补 `order_type=OrderType_Limit`；gm→ft2 删（均响亮报错） |
| 4 | `position_effect` | **必传无默认** | **必传（keyword-only）**：省略 → 原生 `TypeError`；值域=4 枚举，股票仅 `Open/Close`（平今/平昨 → `ValueError`） | ✅ **必传面对齐**（判据：省略会多义——`Sell+Open`=开空 vs `Sell+Close`=平多）；ft2 更进一步：位置陷阱**语法级消灭**（4+ 位置参一律 `TypeError`） |
| 5 | `price` | `=0`（0=最新价） | `=0`（0/None = 未指定 → 当 bar 价成交） | ✅ **逐字同**（2026-09-18 v3；原 `=None` 差异消除） |
| 6 | `trigger_type` / `stop_price` | 有（条件单，仅期货实盘） | 无 | 有意不跟 |
| 7 | `order_duration` / `order_qualifier` | 有（仅实盘生效） | 无 | 有意不跟 |
| 8 | `account` | 有（多账户） | 无 | 有意不跟（单账户） |
| 9 | `note` | — | 有（尾部扩展） | ft2 扩展，向后兼容 |

**返回与失败形态（完全一致 ✅）**：gm `_inner_place_order` 文档原文"**下单出错的话，返回空的 list**"
⇒ 两边同为 `List[Dict]` / 失败 `[]`；成功回报字段 `filled_volume/filled_vwap/filled_amount/filled_commission` 逐字对齐 gm Order。
（ft2 对"非法参数"抛 `ValueError`——与 gm `check_gm_status` 抛错一致；**省略 `position_effect` 刻意抛 `TypeError`**——避免被调用侧
`except (ValueError, RuntimeError)` 静默吞掉，[规范 v3] 2026-09-18。）

**语义差异（同名不同行为，须知晓）**：

| 函数 | gm | ft2 |
|---|---|---|
| `order_percent` | 按**总资产**比例（柜台实现） | 股票 Buy = `nav×percent` → 按**可用资金**截断 → 扣佣金算股数；Sell = 按**持仓**比例；期货 = `nav×percent / (价格×乘数×实时保证金率)` |
| `order_target_*` | 支持全品种 | **仅合约品种**（未注册品种无目标持仓语义） |
| 成交模型 | 委托状态机（New/PartiallyFilled/…/Expired） | 即时全额成交（无状态机 ⇒ 无部分成交） |

**ft2 未实现的 gm 下单函数（4 个）**：`order_batch(order_infos, combine=False, account="")` · `order_cancel(wait_cancel_orders)`（需 `cl_ord_id`/`account_id`）· `order_cancel_all()` · `order_close_all()`（平所有可平持仓，返回 `List[Dict]`）。
**理由**：回测**即时全成、无未完成委托** ⇒ 撤单两函数语义为空；`order_batch`/`order_close_all` 可补（低价值，暂不做）。
**✅ 用户裁定（2026-09-18）**：「**回测不需要撤单函数**」——`order_cancel`/`order_cancel_all` 正式不做；`order_batch`/`order_close_all` 亦暂不做。

**注解与文档**：6 个函数返回注解已修正为 `List[Dict]`（2026-09-18，含 `_order_percent_future` 共 7 处）；`order_percent` docstring 的陈旧 "Returns: str" 同步修正。

### 3.2 两融 —— gm 13 个 → ft2 11 个

**ft2 逐字签名**（函数名对齐 gm `credit_*`）：

```python
credit_buying_on_collateral(symbol, volume, price=None, note='')        # 担保品买入 → 转发 order_volume
credit_selling_on_collateral(symbol, volume, price=None, note='')       # 担保品卖出 → 转发 order_volume
credit_buying_on_margin(symbol, volume, price=None, note='')            # 融资买入（gm 首位 position_src，回测删除）
credit_short_selling(symbol, volume, price=None, note='')               # 融券卖出（同上）
credit_repay_cash_directly(symbol, amount, note='')                     # 直接还款（gm: amount, *）
credit_repay_share_directly(symbol, volume, note='')                    # 直接还券
credit_repay_share_by_buying_share(symbol, volume, price=None, note='') # 买券还券
credit_repay_cash_by_selling_share(symbol, volume, price=None, note='') # 卖券还款
# 查询：credit_get_cash(query_time=None) / credit_get_contracts() / credit_get_borrowable_instruments()
```

| gm（`gm/api/credit.py`） | ft2 | 判定 |
|---|---|---|
| `credit_buying_on_collateral / selling_on_collateral(symbol, volume, price, order_type=Limit, ...)` | `(symbol, volume, price=None, note='')` | ✅ 位置同位 |
| `credit_repay_share_by_buying_share / repay_cash_by_selling_share(symbol, volume, price, *, ...)` | `(symbol, volume, price=None, note='')` | ✅ 位置同位 |
| `credit_repay_share_directly(symbol, volume, *, ...)` | `(symbol, volume, note='')` | ✅ 位置同位 |
| `credit_buying_on_margin / credit_short_selling(`**position_src**`, symbol, volume, price, ...)` | `(symbol, volume, price=None, note='')` | ⚠ 故意分歧：`position_src`（L1 普通池/L2 专项池头寸来源）**仅实盘** → 删除 ⇒ **参数错位**（gm 风格位置调用不兼容），勿补假参数 |
| `credit_repay_cash_directly(amount, *, repay_type, position_src, contract_id, ...)` | `(symbol, amount, note='')` | ⚠ 模型差异：ft2 台账按 `(symbol, side)`，gm 为账户级还款（可 `contract_id` 定向） |
| `credit_get_cash(account_id="")` | `credit_get_cash(query_time=None)` | ✅（`account_id` 单账户省略；`query_time` 为计息日期扩展） |
| `credit_get_contracts / credit_get_borrowable_instruments(`**position_src**`, account_id, df)` | `()` | ✅ 故意省略 |
| `credit_get_collateral_instruments` / `credit_get_borrowable_instruments_positions` | **不做** | ❌ [2026-09-19] 评估·不做：担保品名单 / 券源余量属券商柜台**动态数据**（实盘概念），回测无此概念（用户："这两个没有意义，不是实盘的操作"） |

**判定依据**：用户原则「**应用接口优先重点参数看齐，内部结构适度看齐**；只保留影响回测结果的字段/参数」——`position_src`/`account_id`/`df` 均不参与回测计算 ⇒ 省略；`close_line`/`pledge_rate` 等影响结果 ⇒ 全额实装。

### 3.3 查询 —— 形态不同，语义对应

| gm（模块级函数） | ft2（账户实例方法） | 字段面 |
|---|---|---|
| `get_account(account_id)` → 全字段 dict（proto 33 键） | `get_account(query_time)` → **12 键** | 见 §四 |
| `get_position(account_id)` → `List[Dict]`（33 键） | `get_position(symbol, side)` → `List[Dict]`（**5 键**） | 见 §四 |
| `get_orders(...)` → `List[Dict]` | `get_orders()` → 12 键（`filled_*` 已对齐 gm Order） | ✅ |
| `context.account.cash` / `.positions(symbol, side, covered_flag)` | `ctx.account.get_account()` / `get_position(...)` | 对应关系 |

### 3.4 注册 —— ft2 独有（gm 无对应，属柜台概念）

~~`register_contract`（account 层）~~（**2026-09-21 删除** → 构造期 `future_config['contracts']` 声明；Backtester 层保留 = 配置期语法糖）· ~~`register_shortable`~~（**2026-09-18 删除** → 账户类型分流：`futures` 型（**显式声明**）指数合约口径、免注册；默认 `stock` = 指数现货——指数代 ETF 主场景；自定义规格用 `future_config['contracts']`）· ~~`register_credit`~~（**2026-09-18 晚 删除** → [统一参数] 参数唯一来源 = 账户级 `credit_config`；[无感化] `credit_*` 调用即声明；无准入/资格开关）。
gm 靠柜台标的池 + 行情数据接口，**无注册概念**。ft2 的注册表承担"路由分派"（合约账务）+ 规格覆盖；**互斥硬闸** = 合约账务 ⇄ 两融双向拒绝（`_credit_engaged` = 注册表 **或** 台账，三侧 register 显式报错）。

---

## 四、字段面计数

| 对象 | gm | ft2 | 说明 |
|---|---|---|---|
| Cash | proto **32** / 网页 **12** | `get_account()` **12 键** | ft2 键：`balance/nav/created_at/available/used_bail/fpnl/risk_ratio/order_frozen/market_value/liability/maintain_ratio/interest_accrued`（`risk_ratio`/`liability`/`maintain_ratio`/`interest_accrued` 为 ft2 扩展或信用扩展；`used_bail` 对齐 proto） |
| Position | **32** | `get_position()` **5 键** | ft2 键：`symbol/side/volume/volume_today/vwap`；~~设计目标 6（+`price`）~~ ❌ [2026-09-19] **评估·不做**（纯回测：策略手中有 bar 价；账户层 market_value 已覆盖聚合口径；gm 回测 `price`=0） |
| Order | Order 全字段 | TradeRecord.to_dict **12 键** | `filled_volume/filled_vwap/filled_amount/filled_commission` 已对齐 |

---

## 五、差异定性（三类，无第四类）

1. **有意不跟**（占比最大）：gm 的实盘/多账户/柜台概念 —— `trigger_type`/`stop_price`/`order_duration`/`order_qualifier`/`account`/`position_src`/`account_id`/`df`/`enable_bail`/`covered_flag`/`vwap_diluted` 等。
   判据：不参与回测计算（用户原则）或属多账户维度（单账户拍板）。
2. **引擎层缺口**（不属账户层）：滑点/冲击成本/成交量约束/涨跌停/停牌/前视防护 —— 见 `MEMORY.md` §四业务缺口。
3. **在途改进**（唯一清单）：
   - ~~`get_position()` 补 `price`~~ ❌ [2026-09-19] **评估·不做**（用户："我只是做回测，没必要搞得账户管理很复杂"）——"在途改进"清单现为下述 2 项
   - ~~两融 2 个查询薄壳（`credit_get_collateral_instruments` / `..._positions`）~~ ❌ [2026-09-19] **评估·不做**（实盘/柜台动态数据，回测无此概念——用户："这两个没有意义，不是实盘的操作"）
   - FastAccount `get_account()` 2 键 → 9 键对齐（§17.7 第 7 步待办）
   - **配置层未接通两融**（2026-09-18 兼容审计发现；[统一参数] 晚修订）：`Engine`/`run_fast` **不透传 `credit_config`**（"Backtester 无 register_credit"一项已随该函数删除消解）
     （fast 重建 FastAccount 时只传 `fee_config`/`future_config`）。**[无感化] 2026-09-18 后影响收窄**：注册本身已非必需
     （`credit_*` 直接可用），但**自定义 `credit_config`（费率/风控线）仍只能在 `on_init` 里 `ctx.account.credit_config.update(...)`**
     （full/fast 均有效，已验证）；weight_fn 类无 on_init 的策略仍无法定制两融参数。成本 ~15 行（尾部参数 + 透传）

**已知数值差异（1 处）**：`balance` 字段持仓期间与 gm 不同（差=股票持仓 `amount`）——ft2 维持现金模型（改动=改所有策略手数），仅文档化。

**已知同名不同义（须警惕，均已文档化）**：`get_account()['available']` 快照 vs `_get_available_cash()` 实时 · 信用模式 `available`=保证金可用余额 · 对外 `fpnl`（含股票）≠ nav 的加数。

---

## 六、变更记录

| 日期 | 变更 |
|---|---|
| 2026-09-18 | 建档（全景对照唯一索引）。含：gm 多账户架构证实 · SDK 存根公式（`nav`/`fpnl`/`available`/`cost`/`amount`）确认 · 两融信用层实施后的 credit_* 首审 · 7 处 `-> str` 注解修正 |
| 2026-09-18 | **下单必传面规范 v3**（§3.1 重写）：`position_effect` 必传（keyword-only，省略→TypeError）· **删除 `order_type`**（⚖ 声明差异）· `price` 默认改 `0`（逐字同）· 位置陷阱语法级消灭。调用方全量适配（v4/v5 引擎 · 担保品买卖 · 探针 6 条），纯股票/纯期货数字逐位不变 |
| 2026-09-18 | **两融无感化 + 去资格化**（用户拍板"不想注册了，无感丝滑"→"回测框架不需要检验品种是否两融标的"）：`credit_*` 取消准入门槛——未注册标的直接可用（规格回落账户级默认）；`register_credit` 降级为**参数覆盖表**并**删除 `marginable`/`shortable` 资格开关**；信用仓判定从注册表**迁移到台账**（`_position_nav_parts`/`_credit_liability`/`_get_available_cash`）；互斥硬闸升级为 `_credit_engaged`（注册表或台账，防绕过）。探针 42/42 |
| 2026-09-18 | **账户类型（口径分流 + 去注册；[当晚修订] 默认回 `stock`）**：`account_type='stock'`（**默认**——指数代 ETF 主场景 = 现货语义）/ `'futures'`（显式声明：指数/期货 → 合约口径、免注册 `Sell+Open` 开空）· 个股 → 现货（现金）· 两融走 `credit_*`（与类型正交）；**删除 `register_shortable`**（account + backtest 双端）→ 替代 = 账户类型声明 / `future_config['contracts']`；个股 `Sell+Open`/`Buy+Close` → 明确拒绝；比例旋钮 `future_config['default_margin_ratio']`。探针 **44/44**（+D 默认段）+ 存量全绿（**指数做空族显式声明后数字逐位一致**） |
| 2026-09-18 | **[统一参数] `register_credit` 删除**（用户："我的两融基本以统一参数为主，覆盖场景没有必要"）：两融参数唯一来源 = 账户级 `credit_config`；`default_pledge_rate` 两档折算率合并为 `pledge_rate`（0.70）；`credit_get_borrowable_instruments` 退化为恒空（保留 gm 函数名）；互斥判定收敛为**台账单源**（`_credit_engaged`）；顺修快照 `available` 的 `_credit_specs` 旧守卫（无感融券同样扣冻结，与实时口径一致）。探针 **38/38** + 存量全绿 |
| 2026-09-18 | **兼容性审计**（针对此前版本）：零破坏结论 —— 无改名/无删参/新字段纯增量（`getattr` 兜底）· `AccountSnapshot` 尾插默认值 · 构造点全关键字或尾参 · 冻结层（signals/v4·v5、factor/v6、pms/v1）与 skills 零感知 · 7 个引擎/账户级探针全绿。登记 2 项功能缺口（见 §五·3） |
| 2026-09-19 | **[简化] `get_position()` 补 `price` 评估·不做**（用户："我只是做回测，没必要搞得账户管理很复杂"）：纯回测场景策略在 `on_bar` 手中有 bar 价（一行自算）；账户层 `market_value` 已覆盖聚合口径；gm 回测 `price`=0 ⇒ 对齐无意义。原则：**字段/功能只保留"被消费或影响回测结果"者，不为 gm 形状完整性加复杂度** |
| 2026-09-19 | **[简化] 两融 2 个查询薄壳评估·不做**（用户："这两个没有意义，不是实盘的操作"）：担保品名单（`credit_get_collateral_instruments`）/ 券源余量（`credit_get_borrowable_instruments_positions`）属券商柜台**动态数据**（实盘概念，由柜台实时维护）⇒ 正式不做；"在途改进"清单收敛为 **2 项**（FastAccount 9 键可选 · `credit_config` 透传） |
| 2026-09-19 | **[定位定论] FastAccount = 继承全账户（含两融）+ 不保留交易记录**（用户："直接按照这个功能就好了。这样的fast账户也好"）：与 AccountManager 共享 `_OrderMixin`（单一实现源），差异面实测仅 4 项（记录面 · 价格源 · `get_account` 键数 · `_get_lot_size` 重复实现）；拆 `_CreditMixin` 方案**评估·不做**——"删功能是概念收益、非工程简化" |
| 2026-09-18 | **`position_effect` 语义守卫**（用户要求"显式赋值，不然 Sell 默认变 Sell+Open 不行"）：已注册品种不传 → `ValueError`（不再静默开空）；股票可省略 ⇒ 冻结层/旧脚本零变化。`order_volume/value/percent` 三入口统一走 `_resolve_position_effect()`。探针 `tmp/_position_effect_guard_probe.py` 14/14；两个旧对照探针（`_sigengine_short_fix_probe`·`_short_order_matrix_probe`）升级为"守卫生效"证据。**撤单类函数经用户裁定不做** —— ⚠ **同日稍后被"下单必传面规范 v3"取代**（见下行：守卫退场，约束上移签名级） |
