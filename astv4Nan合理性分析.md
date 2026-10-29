# AST v4 原语 NaN 合理性分析（实测分类）

> 生成日期：2026-10-29 ｜ 性质：**只读实测分析**，未改任何代码
> **[订正 2026-10-29]** 本文初版 `skip=33` **低估了污染面**：初版探针只检查"缺口当根"是否 NaN，把一批 **hybrid** 原语（缺口当根 NaN、但缺口后每根仍用不完整窗口算出假值）误判成安全。codebuddy 落地 `nan_policy` 时读内核 `cnt` 累计（分母=有效数）把它们归入 `skip`，经复核**这是对的**。现行权威分类为 **`skip=45`**（见 §1.3、§附录）。初版 33 的口径保留在 §1.3 顶部作对照。
> 方法：用当前代码（v4 回归 49 passed 基线）对 **93 个已注册原语**逐个注入 NaN、实测行为，按"对自己 NaN 的处置是否合理"分类
> 探针脚本：`tmp/nan_probe.py`（可复现；结果见本文 §1）
> 判据（用户定）：**原语只要能保证"对自己产生的 NaN 处置合理"即可，NaN 本身不是问题。**

---

## 0. 一句话结论

**93 个原语里，NaN 处置"不合理、该修"的只有 2 类：`POISON`（6 个，永久毒化）+ `SKIP`（45 个，把缺口拼成假值）。** 其余 42 个 RECOVER/合理（各自合理地留 NaN / 恢复）+ 6 个 `cs_*`（2D，正常）+ 诊断类（合成输入退化，非 NaN 问题）**都是合理的，不用处理**。
> **〔订正〕** `SKIP` 初版记 33，现订正为 **45**：33 漏算了 12 个「缺口当根 NaN、但缺口后仍用部分窗口算假值」的 **hybrid** 原语（`ts_rank/ts_zscore/ts_scale/ts_slope/ts_resid/ts_predict/ts_av_diff/ts_intercept/reg_resid/reg_rsq/reg_predict/ts_*` 等，见 §1.3）。它们与纯 skip 同样有"D5 拼接假值"危害，只是假值从缺口后第 2 根才出现。据此**实际该修 = 45 + 6 = 51 个**，非 39 个。
**"追着消除 NaN"是错的**——绝大多数 NaN 是原语正确的输出。

---

## 1. 实测总表（93 个原语，逐类）

### 1.1 分类汇总（以 `core/declarations.py` 现行 `nan_policy` 为准，共 95 条）

| 类别 | 数量 | 判定 | 该修吗 |
|---|---:|---|---|
| **`poison`** 永久毒化 | **6** | 中途 1 个 NaN → 该原语从此永久全 NaN | ✅ **该修**（不合理） |
| **`skip`** 跳过式拼假值 | **45** | 纯 skip：缺口当根**照常出值**；hybrid：缺口当根 NaN 但**缺口后每根仍用不完整窗口算假值** → 停牌前后拼成假趋势 | ✅ **该修**（不合理，最隐蔽） |
| **`segment`** 满窗 | **11** | 缺口后留 `period-1` 根 NaN（信息论下界），之后恢复 | ❌ 合理（精确解），不修 |
| **`recursive`** 递归状态分离 | **3** | 缺口当根 NaN、状态冻结、下根恢复（`ema/dema/wilder_smooth`） | ❌ 合理（已修），不修 |
| **`elementwise`** 逐元素 | **30** | 输入缺 → 输出缺，其余不受影响（含 6 个 `cs_*`、`ts_delta/ts_roc/ts_delay`、`is_missing/ts_valid_count`） | ❌ 合理，不修 |
| 合计 | **95** | `poison6 + skip45 + segment11 + recursive3 + elementwise30` | — |

> **〔口径变化〕** 初版用 POISON/SKIP/RECOVER 三分框架（RECOVER 里混了 `segment/recursive/elementwise` 且把 hybrid 计入"安全"）。现改用 codebuddy 落地的 **5 类 `nan_policy`** 直接对齐代码，避免再有人凭单点探针误判。
> **该修 = `skip`(45) + `poison`(6) = 51 个；合理不修 = `segment/recursive/elementwise` 共 44 个。**
> 备注：`hurst/mutual_info`（合成输入全 NaN）、`pacf`（稀疏）在 `skip` 名单里，属"近乎退化"边界项，标 `skip` 无害但意义有限，可保留观察。

### 1.2 POISON（6，该修）—— 名单与原因

```
adx  atr  kama  macd  natr  rsi
```

> **〔订正〕** 代码现行 `poison=6` 为 `adx granger_f kama macd rsi transfer_entropy`（`atr/natr` 已由批次二移出、`kama` 因偏差挂起保留；`granger_f/transfer_entropy` 属诊断类退化并入 poison）。上面 6 个是"talib 有状态永久毒"的核心子集，完整名单见 §附录。

- **成因**：talib 黑盒有状态类，滚动窗口遇 NaN **break 出主循环**，之后不再产出 → 永久 NaN。
- **注意**：`atr/natr` 已套分段重算（批次二，有偏 ~1%）；`kama` 偏差过大挂起；`rsi/macd/adx`（批次三）需自实现 + bit 对拍。**修它们要权衡"永久 NaN" vs "有偏值"**——有偏值伪装成正常值更危险（§A.6/§A.4）。

### 1.3 SKIP（45，该修）—— "假装活着"，比 POISON 更危险

```
amt_ratio atr_sma expanding_mean expanding_median expanding_percentile
expanding_std hurst hv mutual_info pacf persist reg_intercept reg_predict
reg_resid reg_rsq reg_slope ts_argmax ts_argmin ts_autocorr ts_av_diff
ts_corr ts_cov ts_decay_linear ts_hump ts_intercept ts_kurt ts_max ts_mean
ts_median ts_min ts_predict ts_product ts_quantile ts_rank ts_resid ts_rsq
ts_scale ts_skew ts_slope ts_std ts_step ts_sum ts_zscore variance_ratio vol_ratio
```

- **成因**：自家 numba 窗口原语，用 `cnt` 计数有效值。分两种形态：
  - **纯 skip**（`ts_mean/ts_std/ts_max/...`）：缺口当根就出值（分母=有效数）。
  - **hybrid**（`ts_rank/ts_zscore/ts_scale/ts_slope/ts_resid/ts_predict/ts_av_diff/ts_intercept/reg_*`）：`if isnan(x[i]) continue` ⇒ 缺口当根 NaN，但**缺口后每根仍用不完整窗口算出值**。初版探针只查缺口当根，故漏判；实测缺口后 20/20 根均出值（见 §附录实测）。
- **危害**：`ts_mean` 在停牌跳空场景下会报出 **+15 的伪动量**（真实 Δ5≈0，§A.4）——输出"漂亮"，GP **主动选中扩散**；`evaluator` 的全局面板 50% 覆盖率闸**挡不住**。hybrid 同理，只是假值从缺口后第 2 根开始。
- **判定 = 不合理**：它对自己缺口的态度是"这格不存在，照算"，正确态度应是"承认这格缺了、留 NaN"（同 segment/recursive）。
- **这是"用你的标准"最该修的一批**——不是 NaN 太多，而是 NaN 被**悄悄吃掉产假值**。

> 说明：初版探针实测 33 个（只查缺口当根），`ast修复建议.md` §10.2 记 34 个；**现行权威为 45**（补入 12 个 hybrid 缺口后仍出值者，见 §附录）。精确复现按 §附录混合判据（缺口当根 + 缺口后 d 根是否出值）重跑。

### 1.4 合理类（segment 11 + recursive 3 + elementwise 30 = 44，不修）

三类都**合理**（口径以代码 `nan_policy` 为准）：

| 子类 | 特征 | 数量 | 成员（权威名单见 §附录） | 为什么合理 |
|---|---|---:|---|---|
| **elementwise 逐元素** | 只有缺口当根（+d 根）NaN，缺 1~2 位 | 30 | `abs log exp sqrt p4 sin cos neg relu sign tanh sigmoid … ts_delta ts_roc ts_delay` + 6 `cs_*` + `is_missing ts_valid_count` | 输入缺 → 输出缺，其余不受影响，最小 NaN，正确 |
| **recursive 递归状态分离** | 缺口当根 NaN，**状态冻结，下一根即恢复** | 3 | `ema dema wilder_smooth` | D1/D2 已修，**标准答案**（`ema(ema(x))` 实测恢复 382/400，缺口后 190/190） |
| **segment 满窗** | 缺口后留 `period-1` 根 NaN（信息论下界），之后恢复 | 11 | `stddev var wma trima bb_width cci linearreg tsf atr natr ts_ar_resid` | 算 10 日标准差需 10 个连续有效值，凑不齐只能 NaN——**精确解**，不是缺陷 |

> **〔订正〕** 初版把 `ts_rank/ts_zscore/ts_scale/ts_slope/ts_resid/ts_predict/ts_av_diff/ts_intercept/reg_*` 列入 segment 是**错的**（它们缺口后出假值，属 hybrid-skip，见 §附录）。现 segment 只剩真满窗的 11 个。

---

## 2. 对照用户判据："哪些 NaN 合理，哪些不合理"

| 现象 | 有理吗 | 修不修 |
|---|---|---|
| `ema(ema(x))` 缺口后整段死 | ❌ 不合理（原语毒化自己的 NaN） | ✅ 已修（D1/D2），`ema/wilder/dema/stddev…` |
| `ts_mean(x,20)` 停牌后出 +15 伪动量 | ❌ 不合理（把缺口拼成假值） | ✅ 待修（`nan_policy` 声明）→ SKIP 45 个 |
| `rsi/macd` 停牌后永久 NaN | ❌ 不合理（talib break） | ⏳ 批次三，权衡偏差 |
| `stddev(log(...))` 只剩 5/300 | ✅ 合理（窗口要连续有效值，NaN 是正确输出） | ❌ 不修 |
| `p4(CLOSE=3000)` 全 0 | ✅ 合理（量纲错在调用方，非原语） | ❌ 不修，改喂归一化输入 |
| 输出端 NaN → 该时点不交易 | ✅ 合理（正确做法） | ❌ 不修（禁止 ffill） |

**结论**：按你的标准，只有 SKIP（45）+ POISON（6）是原语的错；其余全合理。**"一味处理 NaN"会误伤后 4 行。**

---

## 3. 之前修复方法合不合理？—— **合理，且典型正是 `ema(ema(x))`**

D1/D2 的修法**完全符合你的标准**："让原语对自己产生的 NaN 处置合理"，而非"消灭 NaN"：
- 缺口位**仍留 NaN**（没 ffill、没造假值）；
- 递归体改"输出/状态分离"→ 缺口冻结状态、恢复无缝；
- 干净数据**逐位不变**（只修异常路径）；
- 偏差 **0.0000%**（≡物理删段重算）。

实测佐证（当前代码）：`ema(ema(x))` 干净 **382/400**、中途 1 NaN **381/400（缺口后 190/190 全恢复）**。**这就是"合理"的定义。** 你没记错——`ema(ema())` 正是当年 nested 崩溃的典型，且已被正确修好。

**唯一可挑剔的**：`ast修复建议.md` §2.1 早期的"三档分类"把窗口类一刀切成 `segment`，**漏了 skip 档**（现订正为 45 个，数量最大一档），后来 §A.3 才补；且本文初版的单点探针又把它低估成 33，最终以 codebuddy 按内核 `cnt` 判定的 **45** 为准。分类口径历经两次修正，修法本身没错。

---

## 4. 该怎么处理（按你的判据，只做该做的）

### 4.1 原则：NaN 分档写进声明，不外推

给每个原语声明 `nan_policy`（5 值），**把"这个原语该如何对待自己的 NaN"变成声明事实**，而不是靠人记：

| nan_policy | 含义 | 原语数（实测） | 合理性 |
|---|---|---:|---|
| `elementwise` | 输入缺则输出缺 | 30（含 6 `cs_*`、`ts_delta/ts_roc/ts_delay`、`is_missing/ts_valid_count`） | ✅ 合理 |
| `recursive` | 状态冻结、输出留 NaN、恢复续算 | 3（ema/dema/wilder） | ✅ 合理（已修） |
| `segment` | 窗口内任一缺失→整窗 NaN（满窗） | 11（stddev/var/wma/trima/bb_width/cci/atr/natr…） | ✅ 合理（精确解） |
| `skip` ⚠️ | 缺口当根出值 / 缺口后每根用不完整窗口算假值 | **45** | ❌ **不合理，应留空/segment** |
| `poison` ⚠️ | 缺口起永久 NaN | **6** | ❌ **不合理，待修** |

> **这一步不是"修 NaN"，是把"每个函数各有其合理 NaN 逻辑"落地成代码**——正是你上一轮说的判据。

### 4.2 落地最小三步（不改已验收代码）

1. **`core/declarations.py` 每条加 `nan_policy` 字段** + **完备性守卫**（任一原语缺字段即红）。毒名单从测试侧迁到声明侧，引擎（GP/MCTS/回测）第一次能"知道"谁有毒、谁在跳。
2. **SKIP 的 45 个**：与批次二/三不同，这批**核心语义是"跳过"是有意的**（正常数据缺采时可用）。建议**不粗暴改实现**，而是：声明 `skip` + 导出 `ts_valid_count(x,d)` / `is_missing(x)`，**让缺失信息可被搜索**（GP 显式学"缺多久"，而非被动吃假趋势）。
3. **POISON 的 6 个**：`atr/natr/kama` 分段重算（1.9% 偏差需产品拍板可接受）；`rsi/macd/adx` 保留或自实现（性价比最低，除非有事件驱动需求）。

### 4.3 明确不做

- ❌ 不把 SKIP 全部改成分段重算（会砍掉正常数据缺采下的可用性）；
- ❌ 不 ffill / fillna（会把"不交易"变"中性仓位"，倒退）；
- ❌ 不动 segment/recursive/elementwise 共 44 个（它们已经合理）；
- ❌ 不改 `p4`/窗口下界这类"合理 NaN"。

---

## 5. 与"嵌套导致很多 NaN"的关系

你最初的观察"嵌套导致很多 NaN"——实测拆开后**不是单一问题**：

| 你看到的 | 真实类别 | 是否原语错 |
|---|---|---|
| `ema(ema(x))` 整段死 | 曾 POISON（D2），**已修**→RECOVER | 曾是不合理，现已合理 |
| `bb_width(p4(CLOSE))` 全 NaN | 量纲（p4 下溢），p4 自身合理 | ❌ 调用方喂错量纲 |
| `stddev(log(...))` 大量 NaN | segment 满窗信息论下界 | ❌ 合理 |
| `ts_mean(...)` 停牌后出怪值 | SKIP 45 个 | ✅ 不合理，待修 |

⇒ **只有最后一行（SKIP）和未修的 POISON 6 个是"原语该修的"。** 前两种不是原语的问题，追着改原语是徒劳。
（注：初版此表 `ema(ema(x))` 写"已修→RECOVER"，现按 5 类口径归 `recursive`。）

---

## 6. 复现脚本

```bash
cd D:/01-Doc/Quant/ft2
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python tmp/nan_probe.py
# 输出：total 95 / status{OK83, ERR_CLEAN6, CLEAN_MOSTLY_NAN4, NOFUNC2}
#       mid-class 旧口径{RECOVER44, SKIP33, POISON6}
#       ⚠ 旧口径只查"缺口当根"，漏判 hybrid；现行 5 类以 core/declarations.py 为准：
#       skip45 / segment11 / recursive3 / elementwise30 / poison6
```
判据：合成 300 根 `N(100,1)` 随机游走；第 150 根注入 1 个 NaN；看缺口当根是否 finite、
缺口后尾部 200 根有效比例（对比干净基线）。文件写入受限时脚本已改为 stdout 输出 JSON。

---

## 附录：权威 5 类名单 + hybrid 实测证据（2026-10-29 复核）

> 以 `utils/ast/core/declarations.py` 现行 `nan_policy` 为准（95 条）。

**`skip`（45，该修）**：
`amt_ratio atr_sma expanding_mean expanding_median expanding_percentile expanding_std hurst hv mutual_info pacf persist reg_intercept reg_predict reg_resid reg_rsq reg_slope ts_argmax ts_argmin ts_autocorr ts_av_diff ts_corr ts_cov ts_decay_linear ts_hump ts_intercept ts_kurt ts_max ts_mean ts_median ts_min ts_predict ts_product ts_quantile ts_rank ts_resid ts_rsq ts_scale ts_skew ts_slope ts_std ts_step ts_sum ts_zscore variance_ratio vol_ratio`

**`poison`（6，该修）**：
`adx granger_f kama macd rsi transfer_entropy`

**`segment`（11，合理）**：
`atr bb_width cci linearreg natr stddev trima ts_ar_resid tsf var wma`

**`recursive`（3，合理）**：
`dema ema wilder_smooth`

**`elementwise`（30，合理）**：
`abs cos cs_normalize cs_quantile cs_rank cs_scale cs_winsorize cs_zscore exp gauss is_missing log logret max min neg p4 relu sigmoid sign signed_power sin softsign sqrt square_sigmoid tanh ts_delay ts_delta ts_roc ts_valid_count`

### hybrid 判据（为什么初版 33 漏判）

初版探针只看"缺口当根"是否 NaN。但一批原语 `if isnan(x[i]) continue` ⇒ 缺口当根出 NaN，
**却对缺口后的每一根仍用不完整窗口算出值**（`cnt` = 窗口内有效数，分母就是它）。实测（d=20，缺口在 100 根）：

| 原语 | 缺口当根 | 缺口后 [101,121) 出值 | 定性 |
|:--|:--|:--|:--|
| `ts_mean/ts_std/ts_max` | 出值 | 20/20 | 纯 skip |
| `ts_rank/ts_zscore/ts_scale/ts_slope` | **NaN** | **20/20** | **hybrid（缺口后造假值）** |
| `stddev/var/wma` | NaN | ~1/20 | 真 segment |

⇒ hybrid 与纯 skip 同属"D5 拼接假值"，故统一归 `skip`。完整判据 = **缺口当根出值 OR 缺口后 d 根有出值**。

---

## 7. 待你拍板

1. **SKIP 45 个怎么处置**：走"声明 `skip` + 导出 `ts_valid_count` 让 GP 可学"（推荐，保留正常缺采可用性），还是"逐个改成分段重算"（会损可用性）？
2. **POISON 6 个**：`atr/natr/kama` 的 ~1.9% 偏差是否可接受（→分段重算）？`rsi/macd/adx` 是否有事件驱动需求（否则不做）？
3. **是否立项 `nan_policy` 声明机制**（改动 `core/declarations.py` + 完备性守卫，v3/v4 共享，需过兼容闸门）？

> 本文纯实测分析，未改任何代码。所有涉及 `core/`、`v4/surgery.py` 的改动均须先讨论方案、过兼容性闸门。
