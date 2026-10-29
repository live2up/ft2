# ft2 ast v4 原语 NaN 缺陷 —— 决议 + 实测附录

> **文档性质**：`ast修复建议.md` 修订版（v11 · 2026-10-29）。原 1184 行过程稿压缩为「决议版 + 实测附录」。
> **核心口径（本次修订确立）**：
> **原语只需保证「对自己产生的 NaN 处置合理」即可，NaN 本身不是问题。**
> 判据不是"消除 NaN"，而是"每个原语对自己 NaN 的处置是否自洽/合理"。
> **配套实测**：`astv4Nan合理性分析.md`（93 原语逐类实测）、`tmp/nan_probe.py`（可复现探针）。
>
> **现状基线（2026-10-29 实测）**：v4 回归 **49 passed**；`pytest` 含双向契约 **53 passed**；
> v3 52 / gp-v53 48 / mcts-v3 44 / factor-v61 18 / search 族（含 sampling 23）/ core 4 全绿。
> 已注册原语 **93**（`DECLARATIONS`）/ `CALLABLES` 95（含宏 `beta`/`ts_var` 为 `func=None`）。

---

## 0. 一页纸决议

### 0.1 问题清单与状态

| 编号 | 缺陷 | 性质 | 状态 |
|:--|:--|:--|:--|
| **D1** | 前导 NaN → 递归原语整段 NaN（含 ±inf） | 原语对自己前导缺失处置不合理 | ✅ **已修**（startIdx 前移；62/62 指标全活） |
| **D2** | **中途 NaN → 该原语从此永久 NaN** | 原语对自己缺口处置不合理 | ✅ **批次一已修 8 个**；剩 6 个见 §0.2 |
| **D5** | **跳过式窗口把缺口拼成假趋势**（45 个原语被"吃掉"后产假值，非"死"而是"假活"；含"缺口当根 NaN 但缺口后每根用不完整窗口算假值"的 hybrid 子类） | 原语对自己缺口处置不合理（最隐蔽） | ⚠️ **已登记、待决策**（§A.4） |
| **D3** | 缺 `expanding_sum` | 能力缺口（非 NaN） | 待办 |
| **D4** | 22 个原语不适配面板 VM | 纯速度（数值等价） | 不修 |
| **P1** | `simplify` 的 `x - x → 0` 抹掉 NaN，违反自身数值不变式 | 手术层缺陷（真 bug） | ⚠️ 待修（§A.7） |

### 0.2 NaN 合理性总判据（本次核心，据实测）

> **不是所有 NaN 都要处理。** 对 93 个原语逐一实测（注入 1 个中途 NaN），按"处置是否合理"分为：

| 类别 | 数量 | 行为 | 合理吗 | 处置 |
|:--|--:|:--|:--|:--|
| **`elementwise`** 逐元素 | — | 输入缺 → 输出缺（含 ±d 根），其余不受影响 | ✅ 合理 | 不修 |
| **`recursive`** 递归状态分离 | `ema dema wilder_smooth` | 缺口当根 NaN、状态冻结、下根即恢复 | ✅ 合理（D1/D2 已修） | 不修 |
| **`segment`** 满窗 | 5 + 一批满窗族（`stddev var wma trima bb_width cci linearreg tsf ts_rank …`） | 缺口后留 `period-1` 根 NaN（信息论下界） | ✅ 合理（精确解） | 不修 |
| **`skip`** 跳过式 ⚠️ | **45** | 用窗口内剩余有效值算完（分母=有效数）；hybrid 子类缺口当根 NaN 但缺口后每根仍出值 → 停牌前后拼成假趋势 | ❌ **不合理** | 声明 `skip` + 让缺失可搜索（§A.4） |
| **`poison`** 永久毒 ⚠️ | **6** | 缺口起永久 NaN（talib break） | ❌ **不合理** | 批次二/三（§0.3） |

**⇒ 93 个原语里，NaN 处置"不合理、该修"的 `skip`(45) + `poison`(6) = 51 个；其余全合理。**（现行 `nan_policy` 分布：skip 45 · elementwise 30 · segment 11 · recursive 3 · poison 6）
**"一味处理 NaN"会误伤 `elementwise/recursive/segment` 共 44 个合理原语。**

完整逐类名单见 `astv4Nan合理性分析.md`；总表复述于本文 §A.1。

### 0.3 修复顺序（结论先行）

| 批次 | 原语 | 修法 | 剩余毒原语 |
|:--|:--|:--|:--|
| **一** | A 档 5（`bb_width stddev trima var wma`）+ C 档 2（`ema wilder_smooth`）+ `dema` | 分段重算 / 状态分离 / 单趟双状态 | 14 → **6**（已落地） |
| **二** | `kama natr atr` | 分段重算（30 天后残差 ≤1.9%） | 6 → **3** |
| **三** | `rsi macd adx` | 自实现 + bit 对拍（残差 4%~24%，性价比最差） | 3 → **0** |

**只做批次一（零偏差、零反推）= 剩 6 个，不是 3 个。**
**批次三除非有明确个股/ETF 事件驱动需求，否则不做**（有偏值比永久 NaN 更危险，见 §A.6）。

**代价量级**：0.09% 的数据缺失 → 7.3pp 的指标覆盖率损失（放大 80 倍，因"从该点起永久"）。

**⚠ 但请先读 §A.5**：继续死磕 D2 不会降低 GP 死区率（实测 1.75%→1.75%，未降）。死区主体是"量纲下溢"与"散点 NaN"，不是 D2。

---

## 1. D1 / D2 是什么（缺陷机理，保留）

### 1.1 D2 名单（14 个，实测）与根因

```
adx  atr  bb_width  dema  ema  kama  macd
natr  rsi  stddev   trima  var  wilder_smooth  wma
```

根因两条（来源不同）：
- **(a) talib 的 12 个**：TA-Lib C 实现滚动窗口遇 NaN **break 出主循环**，之后不再产出。
- **(b) 自实现 2 个**（`ema`/`wilder_smooth`）：递归体只看上一期输出，一旦进 NaN 永久：

```python
# 旧递归体（D2 根因）
if np.isnan(r[i - 1]):
    r[i] = np.nan                      # ← 一旦进 NaN 就永久
else:
    r[i] = (x[i] - r[i - 1]) * k + r[i - 1]
```

**嵌套放大**：`ema(CLOSE,10)` 单独看只是"缺口后没值"；`ema(ema(CLOSE,10),10)` 内层永久 NaN 成为外层输入缺口，外层再永久毒化 ⇒ **一个缺口 = 整棵子树全 NaN**。这正是用户反馈的"嵌套处问题"的典型，**已由 D2 修复解决**。

### 1.2 触发条件比"NaN"更宽：±`inf` 同等毒化

实测（注入 1 个值到第 700 行，看尾部 400 根有效比例）：`NaN / +inf / −inf` 三者使 `stddev/ema/rsi` 尾部有效全 **0.00**；`ts_mean`（nan-aware）仍 1.00。
⇒ **D2 准确定义 = "中途出现非有限值"；所有判据必须 `np.isfinite`，不能用 `isnan`。**（本修复自身早期两版草案曾用 `isnan`，实测 `inf` 下修复失效，是本类缺陷的"自证"——见 §A.8。）

---

## 2. 修复方法（三档 + 一个复合特例，保留为施工参考）

### 2.1 档位表（A/B/C/C+/D）

| 档 | 原语 | 修法 | 30 天后偏差>1% 根数 | 全程 max |
|:--|:--|:--|:--|:--|
| **A** | `bb_width stddev trima var wma` | 分段重算 | **0 / 963** | **0.000%** |
| **C** | `ema wilder_smooth` | **状态分离**（改内核 4 行） | **0** | **0**（无冷启动） |
| **C+** | `dema` | 单趟双状态自实现 | **0 / 963** | 1 ulp |
| **B** | `kama natr atr` | 分段重算 | 0 / 0 / 9 | 0.054% / 0.011% / 1.937% |
| **D** | `rsi macd adx` | 分段有持续偏差，需取舍 | 13 / 36 / 43 | 4.27% / 13.1% / 23.8% |

> **A 档是精确解不是近似**：实测分段重算 vs「精确窗口语义（窗口内全有效才算）」可算位置完全一致；缺口后 `period-1` 根 NaN 是**信息论下界**（算 10 日 stddev 需 10 个连续有效值），零质量代价。真正的"近似"只发生在有状态原语（B/D 档）。

### 2.2 A/B 档：分段重算 `segment_safe`（装饰器，落地写法见 §A.2）

按"所有数据位都有限"的掩码切段、逐段调原函数、缺口位留 NaN。**无缺失时走原路径、逐位不变、零开销。** 掩码判据必须 `isfinite`（含 ±inf）。

### 2.3 C 档：状态分离（`ema`/`wilder_smooth`）

```python
# 旧（毒）                                  # 新（状态分离）
r[start] = seed                            r[start] = seed
for i in range(start+1, n):                state = seed
    if np.isnan(r[i-1]):                   for i in range(start+1, n):
        r[i] = np.nan                          v = x[i]
    else:                                      if not np.isfinite(v):
        r[i] = (x[i]-r[i-1])*k + r[i-1]            continue        # 缺口：留 NaN，state 不动
                                               state = (v-state)*k + state
                                               r[i] = state
```

**为什么不能只 `if isnan(v): r[i]=r[i-1]`**：那会把缺口填成平台值（=ffill），退市段变永久平台、波动率压向 0，**造假值**绕过 `valid_ratio` 安全网。**必须让缺口位留 NaN。**

### 2.4 D 档：为什么不能"复合一下就完事"

实测全部打回，连 talib 自己都不自洽：`2·EMA−EMA(EMA)` vs `talib.DEMA` **0.0** ✅（唯一成功）；`EMA(12)−EMA(26)` vs `talib.MACD.DIF` **5.21** ❌；`Wilder(TR)` vs `talib.ATR` ❌；`100·AG/(AG+AL)` vs `talib.RSI` ❌。根因是 talib 内部 unstable period 起算位与独立函数不同。⇒ `dema` 能免费拿到纯属特殊情况；D 档要 0 偏差必须自实现 + 逐组 bit 对拍（批次三成本，不要低估）。

### 2.5 落点：`core`（`utils/ast/core/functions.py`），不是 `v4/compile.py`

改 `core` ⇒ v3（`factor/v6`·`signals/v5`·`gp/v52/v52b`）与 v4 **同时生效**，不分叉。**前提是"改函数体/套装饰器"，不是"模块底部重绑定"**（registry 在自身模块加载期就取值进 `CALLABLES`，事后重绑定对 DSL 静默无效——见 §A.2）。

---

## 3. 验收判据（保留）

```bash
cd D:/01-Doc/Quant/ft2
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ast/v4/regression_test.py -q   # 现应 49 passed
```

**零回归红线（必须全过）**：
- 干净数据 vs talib：已修原语**逐位一致**（`dema` 1 ulp，用相对容差）；
- 中途缺口：缺口位 NaN、尾部有效 1.00；
- 偏差 vs「物理删除缺口段后重算」：**0.0000%**；
- ⚠ 不允许为过测试调松 `valid_ratio`，不允许把缺口填 ffill。

**验证陷阱**：运行时 `F._feature_x = wrapper` **无效**（`CALLABLES[*].func` 已固化且 `FuncSpec` frozen）；验证用临时代码须 `object.__setattr__(CALLABLES['x'], 'func', wrapper)`。源码改动（`@segment_safe` 挂在函数定义上）才真正生效。

---

## 4. 结算（批次一已落地 · 2026-10-28）

**改动清单**（全部在 `utils/ast/core/functions.py`，v3/v4 共享）：
1. `import functools`；
2. `segment_safe(fn=None, *, ndata=1)` 装饰器工厂（支持 `@segment_safe` 与 `@segment_safe(ndata=3)`）；
3. A 档 5 个加 `@segment_safe`；
4. `_wilder_core` / 5. `_ema_core` 递归体 → 输出/状态分离；
6. 新增 `_dema_core`（`@njit` 单趟双状态）+ `_feature_dema` 改自实现。

**验收数据**：v4 **49 passed**（含翻转的 `test_mid_nan_recovers_after_d2`）· v3/gp-v53/mcts-v3 **52/48/44** · factor-v61/search 族/core 全绿。`dema` vs `talib.DEMA` 掩码一致、`max|diff|` 2.8e-14（~1 ulp）。中途 5 天缺口：缺口位 NaN；A 档冷启动 24 根（=p−1 信息论下界）、C 档 5 根（无缝）；偏差 **0.0000%**；面板覆盖率 0.393~0.410 → **0.975~0.992**。

**性能（T=1698，热态）**：`ema` 相对修复前 **快 21%**（状态留寄存器）；A 档 `segment_safe` 固定开销 ≈2.4 μs/次（与 T 无关，数据越长摊越薄）。

### 4.1 v7 的两条建议被落地结论推翻
1. §2.1 曾推荐 `dema` 用复合 → 实测复合 42.7 μs（4.4× talib）、单趟 13.0 μs，数值等价 ⇒ **改单趟双状态**。
2. 曾建议批次二"一起做掉" → 未执行：`atr` 1.9% 持续偏差需产品决策，属"语义取舍"非"重构"，留给批次二单独评审。

### 4.2 未做的事（明确边界）
- 未引入 `nan_policy` 声明（§A.4 待决策）：本次只修实现；新增原语仍靠 `test_all_primitives_no_permanent_poison` 兜底。
- 未做 L1 入口闸（§A.5）：独立改动。
- 未改批次二/三（6 个原语）。
- 未动面板 VM：8 个原语全 E1b/E2，`panel_vm` 本就不接，无需重跑 J 组（已跑，全绿）。

---

## 5. 仍待办 / 待决策
见本文末 §A.9「开放问题」。

---
---

# 附录 A：实测证据与分档勘误

## A.1 95 条声明 NaN 行为全表（以 `core/declarations.py` 现行 `nan_policy` 为准）

> 方法：合成 300 根 `N(100,1)` 随机游走；第 150 根注入 1 个 NaN；判据 = 缺口当根是否 finite **或** 缺口后 d 根是否有出值（hybrid 判据，见 `astv4Nan合理性分析.md` §附录）。
> 脚本 `tmp/nan_probe.py`（旧单点版）；明细 `astv4Nan合理性分析.md`。

| 类别 | 数量 | 名单（权威） |
|:--|--:|:--|
| `poison` | **6** | `adx granger_f kama macd rsi transfer_entropy`（`atr/natr` 已批次二移出、`kama` 因偏差挂起保留） |
| `skip` ⚠️ | **45** | `amt_ratio atr_sma expanding_mean/median/percentile/std hurst hv mutual_info pacf persist reg_intercept/predict/resid/rsq/slope ts_argmax/argmin/autocorr/av_diff/corr/cov/decay_linear/hump/intercept/kurt/max/mean/median/min/predict/product/quantile/rank/resid/rsq/scale/skew/slope/std/step/sum/zscore variance_ratio vol_ratio` |
| `recursive` | 3 | `ema dema wilder_smooth` |
| `segment` | **11** | `atr bb_width cci linearreg natr stddev trima ts_ar_resid tsf var wma` |
| `elementwise` | **30** | `abs cos cs_* (6) exp gauss is_missing log logret max min neg p4 relu sigmoid sign signed_power sin softsign sqrt square_sigmoid tanh ts_delay ts_delta ts_roc ts_valid_count` |
| 宏（func=None） | 2 | `beta ts_var`（继承展开式；在 `CALLABLES` 中，非 95 声明） |

> **〔订正 2026-10-29〕** 旧表 `skip=33` 漏了 12 个 hybrid（缺口当根 NaN、缺口后仍出值），且把 `ts_rank/ts_zscore/ts_scale/ts_slope/ts_resid/ts_predict/ts_av_diff/ts_intercept/reg_*` 误列 segment。现按代码 5 类对齐。合计 skip45+elementwise30+segment11+recursive3+poison6 = 95。

## A.2 落地唯一正确写法：套在函数定义上（⚠ 关键勘误）

**§2.2 的"函数定义下方一行套 `segment_safe`" 无效！** v3/v4 `registry.py` 在自身模块加载期就调 `_load_core_primitives()`，那时 `functions.py` 已全量执行、`resolve_primitive` 拿到的是原始函数对象；之后的**模块级重绑定不会回写 `CALLABLES`**（探针实测：底部重绑定后 DSL 尾部有效仍 0.00）。

✅ **正确**：写成装饰器挂在函数定义上：

```python
import functools          # 当前无此 import（实测），须新增

@segment_safe
def _feature_stddev(close, period=20): ...
@segment_safe
def _feature_bbwidth(close, period=20): ...
# atr/natr 三数据位：@segment_safe(ndata=3)（装饰器工厂支持）
```

## A.3 三分法勘误：实为 **5 档**（按 nan_policy），且 SKIP 是数量最大一档（45:5）

**§2.1 的三分法（elementwise / 窗口类→segment / 递归）漏掉了 `skip` 档**，而它是数量最多的一档（**45 个**）。原"窗口类→分段重算"只覆盖极少数真满窗原语（segment 仅 11）；**45 个自家 numba 窗口原语走的是"跳过式"（缺口当根出值，或 hybrid：缺口后每根用不完整窗口出值）**，在旧方案表里没有位置。**分段重算是少数派，不是窗口类的通用解。**

另：`cci/linearreg/tsf` 实测能恢复（tail 50/50），与同为 talib 的 `adx/natr` 永久毒不同 ⇒ **"talib 黑盒 = 毒"不成立**，档位必须以实测行为定，不能按实现来源推。

> **〔二次订正 2026-10-29〕** 初版此处写"6 档"，实为 5 档 `nan_policy`（elementwise/skip/segment/recursive/poison）。旧"6 档"把 elementwise 与"满窗 leave-blank"拆算了，现统一按代码 5 类。skip 数也从 33/34 订正为 **45**（补入 hybrid）。

## A.4 D5：跳过式窗口把缺口拼成趋势（最隐蔽，该修）

**D2 是"原语死了"（可见、被 evaluator 淘汰）；D5 是"原语假装活着"（不可见、GP 反而主动选中）。**

**铁证**（停牌跳空场景：停牌前 100、停 10 天、复牌跳空 130、之后横盘）：

| t | 真实价格 | 真实 Δ5 | `ts_mean(20)` | 均值的 Δ5（伪动量） |
|--:|--:|--:|--:|--:|
| 113 | 130.19 | — | 112.04 | **+12.09** |
| 115 | 129.99 | **−0.93** | 118.06 | **+15.10** |
| 118 | 129.52 | **−0.67** | 127.12 | **+15.08** |

价格横盘（Δ5≈±1），而"20 日均值的 5 日动量"连续 10 天报 **+15**——完全来自"停牌前旧值滑出、复牌新值滑入"的拼接，不对应任何趋势。同一位置 `stddev`（分段式）为 NaN。

**为什么比 D2 在 GP 里更危险**：

| | D2（永久毒） | 跳过式拼接（D5） |
|:--|:--|:--|
| 表现 | 死树，尾部 valid=0 | 活树，输出"漂亮" |
| 被谁拦 | `evaluator.py:207` `valid_ratio<0.5 → _fail('nan_ratio')` | **拦不住**（只查"NaN 够不够少"，不查"有没有被拼成假值"） |
| GP 命运 | 判 -999.0 淘汰 | 得分高 → 保留 → 交叉 → **扩散** |
| 可见性 | 可计数（`failure_counter` 有 `nan_ratio`） | **不可见**（无计数器） |

**处置（最小三条，不改已验收代码）**：
1. **声明加 `nan_policy`（5 值：`elementwise/skip/segment/recursive/poison`）+ 完备性守卫**（任一原语缺字段即红）→ 处置方式变声明事实，v3/v4 同读；毒名单从测试侧迁到声明侧，GP/MCTS/回测第一次能"知道"谁有毒、谁在跳。
2. **导出 `ts_valid_count(x,d)` / `is_missing(x)`**（`_ts_mean_core` 里已有 `cnt` 累加，复用）→ **让缺失信息可被搜索**，GP 显式学"停牌越久越怎样"，而非被动吃假趋势。
3. **evaluator 增加分标的覆盖率检查**（全局面板 50% 挡不住单标的整段停牌）。

**明确不做**：
- ❌ 不主张全库统一成"留空"（会砍掉 45 个 skip 原语在正常数据缺采下的可用性；散点 NaN 下留空式恢复率仅 ~2.5%）；
- ❌ 不改输出端 NaN（`fitness.compute` 收含 NaN 面板是正确行为，`fillna(0)` 会把"不交易"变"中性仓位"，倒退）。

## A.5 死区复测：**没有下降**，主体是"量纲下溢+散点"，不是 D2（2026-10-29）

`09-a` 同脚本/同 400 棵/同 seed：死区（valid<0.5）**修复前 7 棵=1.75% → 修复后 7 棵=1.75%（同一批）**。§8.5 预期"8.0% 应显著下降"**未兑现**。

用"首/末有效位"重新归因 7 棵死树：

| # | 表达式（截断） | 归因 |
|--:|:--|:--|
| 40/41/98/100/173 | `reg_rsq(...)` / `bb_width(p4(VOLUME),10)` / … | **输入退化**（全段无有效值） |
| 186 | `dema(wilder_smooth(ts_roc(p4(HIGH),5),10),10)` | **输入退化**（`p4(HIGH)≡0` ⇒ `ts_roc` 0/0） |
| 300 | `adx(…, log(ts_autocorr...), …)` | **真 D2**（且用未修的 `adx`） |

⇒ **6/7 棵是"输入退化"，只有 1 棵是真 D2（且用未修原语）。** 更正 v6 §6.4 的"8.0% 归因 D2"是**误判**（2/25 小样本，其中 1 棵实为 `p4` 下溢）。D2 在这 400 棵的真实贡献 = **1 棵 0.25%**。

**真正吃掉死区的是"量纲不匹配"**：一元 math 原语直接吃 `CLOSE`（~1e3）→ `p4=exp(−x⁴)` 在价格量级下溢为 0 ⇒ 下游 `bb_width`(除中轨)/`ts_roc`(0/0) 全 NaN。**不是 bug**（这些函数要求归一化输入），但 GP 对 VARS 均匀采样 ⇒ 大概率生成。

**⇒ 若目标是降死区，方向不是继续修 D2，而是 GP 采样侧的量纲约束**（把 `p4/exp/gauss/tanh/sigmoid` 的输入限定为 z-score/rank 节点）。

### A.5.1 连续缺口 vs 散点 NaN：A 档的适用边界（实测）

| 输入 | 连续有效段数 | 中位段长 | A 档恢复率 |
|:--|:--|:--|:--|
| **真实停牌**（连续缺 5 天） | 2 | 993 | **≈100%** |
| **内部散点 NaN**（`log(CLOSE-ts_mean)`） | 211 | **3** | **≈2.5%** |

⇒ A 档对**连续缺口**是完美解；对**散点 NaN** 受信息论下界限制（算 10 日 stddev 需 10 个连续有效值，中位段长仅 3 ⇒ 必然大量失效）。**这不是缺陷。** D2 修复的真实价值是**真实停牌场景的原语可用性（39%→99%）**，不是降低 GP 死区率。

## A.6 仍中毒名单 `KNOWN_D2_POISON`（只减不增）

```
rsi  macd  adx  atr  natr  kama     (talib 黑盒有状态，分段后有 1.9%~23.8% 持续偏差)
+ granger_f  transfer_entropy        (干净数据上本就近全 NaN，诊断类参数域不适配，另一类问题)
```
前 6 个不套 `segment_safe`：分段后有偏值伪装成正常值污染截面排名，**比永久 NaN 更危险**，等批次二/三决策。回归 `test_all_primitives_no_permanent_poison` 遍历全部原语，新增原语若忘处理 NaN 即红。

## A.7 P1 真 bug：`simplify` 的 `x - x → 0` 抹掉 NaN

`v4/surgery.py:369` 的 `simplify` docstring 承诺"不改数值语义（NaN/inf/±0 下亦等价）"，但**实测违反**：`simplify('ts_mean(CLOSE,20) - ts_mean(CLOSE,20)')` → `0`；含 25 个 NaN 的输入被抹成 0（NaN 从 25 → 0）。`log(0)-log(0)` 同理 `nan → 0`。**且 gp/v53 的逻辑变异产物统一过 simplify** ⇒ 会静默把 NaN 变 0。
**建议**：删除该规则，或仅在"可证两操作数无 NaN/inf"时适用（静态不可证 ⇒ 实为删除）；补 NaN/inf 矩阵用例。

## A.8 为什么会发生这类缺陷（是机制，不是粗心）

1. **契约缺位**：原语层是一批"函数"不是一套"语义"，没有任何地方写过"输入含缺失时输出应怎样"，答案被外包给 talib/numpy/自实现三方 → 三种互不相容行为。
2. **"talib 对齐"被当成"等价"**：docstring 只验证了干净数据的数值相等，异常路径从未测过。
3. **测试覆盖域与生产数据重合**：D1 验收全在零 NaN 面板，结构上看不见 D2/D5。
4. **同一知识多份副本**："新增原语要改 4 处"的失败模式就是漏改一处静默失效。
5. **缺失的三种含义在数据层被抹平**：停牌（可冻结）/ 数据缺失（不该 ffill）/ 退市（不该有值）在数组里都是 NaN，任何"统一处理"必然在某些场景错。
6. **最自证的一条**：本修复自身早期两版草案 `segment_safe` 用 `~np.isnan`、状态分离用 `if np.isnan(v)`——实测 `inf` 下修复失效（尾部 0.00 vs 1.00）。**连专门来修它的人，也会凭直觉选错载体**（唯一例外：GP `evaluator.py` 用 `np.isfinite`，那是对的）。

⇒ **"更根"的不是某段代码，而是把判据写成一句话**：
> **缺失 = 非有限值（NaN 或 ±inf）**；窗口类 → 窗口内任一非有限则输出非有限；递归类 → 状态不前进、输出非有限。

## A.9 v4 架构评估的独立发现（非 NaN，登记备查）

| 级别 | 问题 | 位置 | 建议 |
|:--|:--|:--|:--|
| **P1** | `same` 在契约面但零生产消费（CALLS 18 名里唯一一条） | `v4/__init__.py:182` | 降级到 `v4.ir` 子模块，CALLS 18→17（与 `Hole` 同把尺子） |
| **P2** | `consumer_contract_test.py` 登记表漏 `factor/v6` | `v4/consumer_contract_test.py:46` | 增反向完备性断言：全库扫 `from utils.ast.v4 import`，未登记即红 |
| **P2** | `_compact` 的 `free` 池可能含重复槽位 | `v4/panel_vm.py:331` | `free` 去重（3 行）；实测 45+70 形态逐位一致，当前被兜住 |
| **P3** | 文档计数漂移（契约面/回归项数） | 多处 | 以 `v4/__init__.py` 与 `pytest` 实测为准（现契约面 41、pytest 53） |
| **P3** | 面板 VM 与 colwise 失败语义不同 | `v4/panel_vm.py:515` vs `compile.py:283` | 补同样分级或文档显式登记 |
| **P3** | `expression.py` 缺 `Dict` 导入 | `v4/expression.py:22` | 补 import（`get_type_hints` 会 NameError） |

> 注：原 §11 记的"契约面 42 / 回归 49"为旧值；现契约面 **41**（`Hole` 已降内部类型）、`pytest` **53 passed**（49 回归 + 4 双向契约）。以代码为准。

## A.10 开放问题（待用户拍板）

> **[已拍板 2026-10-29] 以下两项已有结论，不再挂起：**

1. **`kama` 收不收 → 决定：不收，维持 `poison` 状态。**
   理由：KAMA 自适应系数在低效率比时趋近 2/301，分段重启后状态偏差衰减极慢 ⇒ 长段"看起来正常的偏值"（实测 p50 为文档值 20 倍、max 达 250 倍，约 `atr` 的 2 倍）。按"有偏值比永久 NaN 更危险"的红线，**继续留在 `KNOWN_D2_POISON`**，`nan_policy` 保持 `poison`。
   若要根治：改"状态接续"型自实现（先接续再分段，偏差可降到接近 0），属批次三性质的工作量，等真实需求再做。

2. **`atr` 在个股波动（2%/日）下 max 4.09%（超任务书举例的 2.5%）→ 决定：接受。**
   理由：属口径差 —— 文档 1.937% 是单次抽样、指数级波动；多 seed GBM 实测 **σ=1%/日 时 max 1.72%、0 根 >1%**（与文档同量级），随波动档位放大（σ=2%→4.09%、σ=4%→7.65%）符合预期。ATR 为波动率类原语，个股 2%/日属高波场景，4% 相对偏差对截面排名影响有限；替代方案"永久 NaN"的覆盖率损失被放大 ~80 倍，两害相权取有偏。**已接受，回归上限钉在 σ=1%/日 下 <2%。**

> **以下仍待拍板：**

3. **SKIP 45 个怎么处置**：走"声明 `skip` + 导出 `ts_valid_count` 让 GP 可学"（推荐，保留正常缺采可用性），还是逐个改分段重算（损可用性）？
4. **`rsi/macd/adx`（批次三）**：是否有事件驱动需求？无则不做（性价比最差，4%~24% 持续偏差）。
5. **是否立项 `nan_policy` 声明机制** —— ✅ **已落地**（codebuddy 2026-10-29，`core/declarations.py` 95 条全带 + 完备性守卫）。
6. **`simplify x-x→0`（P1）** —— ✅ **已修**（2026-10-29，整条删除 + 回归锁定）。

> 本文为修订稿，**未改任何代码**。涉及 `core/functions.py`、`core/declarations.py`、`v4/surgery.py` 的改动均属核心模块，按 AGENTS.md 红线须先讨论方案、过兼容闸门再动。
