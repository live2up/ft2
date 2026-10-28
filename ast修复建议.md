# ft2 ast v4 原语缺陷 —— **D2 修复方案**

> **状态**：**D1、D2 均已修复并验收（2026-10-28）**。D2 按本文 §8 落地为批次一 8 个原语
>   （A 档 5 + C 档 2 + `dema`）；原 `test_mid_nan_still_permanently_nan_d2_pending`
>   已按预告**翻转**为 `test_mid_nan_recovers_after_d2`。v4 回归 **49 passed**（原 42 + 7），
>   另 v3 52 / gp-v53 48 / mcts-v3 44 / factor-v61 18 / search 族 / core 4 全绿。结算见 §9。
> **v8 · 2026-10-28（落地后复核，推翻了 v7 的一条建议）**：`dema` **最终未用复合写法** ——
>   实测复合 42.7 μs vs 单趟双状态 13.0 μs vs talib 9.8 μs，两者数值等价（同掩码、
>   同缺口行为、≤1 ulp）。故 §8.2 的"推荐复合"以 §9 的落地结论为准。
> **v7 · 2026-10-28（CodeArts 复核 + 探针实测）**：**可修，方案成立**。§2 的 A/C 档修法已在本仓库
>   逐个跑通（探针 `tmp/_d2_probe.py`）：干净数据逐位一致、缺口后恢复、偏差 0.0000%、DSL 链路
>   尾部有效 0.00→1.00。**两处口径需订正**：① §2.2 称"函数定义下方一行套 `segment_safe`"会
>   **静默失效**（`resolve_primitive` 在 v3/v4 registry 模块加载期取值后才做重绑定，见 §4.2）；
>   ② `dema` 不必单趟双状态，**直接用 `2*ema − ema(ema)` 复合**（6 行、与 talib 差 1 ulp、
>   缺口后 0 根冷启动，省掉新增 numba 内核的注册/维护成本）。落地清单见 §8。
> **v6 · 2026-10-28**：**推翻 v5 的"D2 在你的零 NaN 数据上不会触发"** —— 实测 D2 由
>   **表达式内部 NaN** 触发，与数据无关（§6.4 新增 GP 死区归因：含 talib × 含 NaN 源的树死 **8.0%**，
>   而含 NaN 源但不含 talib 死 **0%**）。D2 的优先级从"可以不动"上调为 **P0**。
> **v5 · 2026-10-28**：**D2 的触发条件修正为「非有限值」（含 ±`inf`）**——
>   原稿全部用 `isnan` 判据，在 inf 输入下修复失效（实测 0.00 vs 1.00）。§1.4 新增证据，
>   §2.1/§2.2/§2.3/§6.4 的代码已全部改为 `isfinite`；新增 §6.5「为什么会出现这类缺陷」。
> **v4**：按 CodeBuddy 复审重写 —— `dema` 提档至 C+、补"缺口后 1~5 根"口径、三批次与剩余数。
>   本文累计修正自己七处：`dema` 档位、复合思路可推广、"30 天后中位 0"、运行时重绑定可验证、
>   A 档"冷启动是代价"（实为精确解）、`dema` 用复合（实为单趟双状态）、判据用 `isnan`（应为 `isfinite`）。
> **证据**：`AI_yinzi/tech01/`（08-a 毒性扫描 / 11-a 分段可行性 / 12-a 临时修复实测），
>   明细 `output/08-a-原语毒性.csv`。

---

## 0. 一页纸

| 编号 | 缺陷 | 状态 |
|:--|:--|:--|
| **D1** | 前导 NaN → 递归原语整段 NaN | ✅ **已修复**（startIdx 前移；62/62 指标全活、零回归、死区 3.2%→1.75%） |
| **D2** | **中途 NaN → 该原语从该点起永久 NaN** | ✅ **已修批次一（2026-10-28）**：8 个原语（`bb_width` `stddev` `trima` `var` `wma` `ema` `wilder_smooth` `dema`）；剩 6 个见 §9 |
| **D3** | 缺 `expanding_sum` | 待办（盘活 OBV/ADL/Chaikin） |
| **D4** | 22 个原语不适配面板 VM | 不修（数值等价，纯速度） |

**D2 一句话**：输入序列中途出现**一个** NaN，该原语从此永久全 NaN。

**代价**：0.09% 的数据缺失 → **7.3pp 的指标覆盖率损失（放大 80 倍）**。
因为毒化是"从该点起永久"，**停牌 5 天吃掉之后 1000 个交易日**。

**修复顺序（结论先行）**：

| 批次 | 原语 | 修法 | 剩余毒原语 |
|:--|:--|:--|:--|
| **一** | A 档 5 + C 档 2 + `dema` | 分段重算 / 状态分离 / 复合 | 14 → **6** |
| **二** | `kama` `natr` `atr` | 分段重算（残差 ≤1.9%） | 6 → **3** |
| **三** | `rsi` `macd` `adx` | 自实现 + bit 对拍（成本高） | 3 → **0** |

**只做批次一（零偏差、零反推）= 剩下 6 个，不是 3 个。** 本文 v3 写的"期望 3"是错的，
它默认批次二也收下了 —— 见 §4.1。

---

## 1. D2 是什么

### 1.1 名单（14 个，实测）

```
adx  atr  bb_width  dema  ema  kama  macd
natr  rsi  stddev   trima  var  wilder_smooth  wma
```

判据：尾部 40% 有效值 < 1% 且基线 > 90%（区分"永久毒化"与"冷启动延迟恢复"）。

**方向单向**：nan-aware 的下游不吃毒。例如

| 表达式 | 结果 |
|:--|:--|
| `ema(ema(CLOSE,10),10)` | 死（D1 已修，现在活） |
| `ts_mean(ema(CLOSE,10),20)` | **活**（`ts_mean` 是 nan-aware） |
| `ema(CLOSE,10) - ema(CLOSE,20)` | **活**（两个独立调用） |

### 1.2 根因（两条，来源不同）

**(a) talib 的 12 个**：TA-Lib 的 C 实现在滚动窗口遇 NaN 会 **break 出主循环**，之后不再产出。
`adx atr bb_width dema kama macd natr rsi stddev trima var wma`。

**(b) 自实现的 2 个**（`ema` / `wilder_smooth`）：递归体只看**上一期输出**，从不看 `x[i]`：

```python
for i in range(start + 1, n):
    if np.isnan(r[i - 1]):
        r[i] = np.nan                      # ← 一旦进 NaN 就永久
    else:
        r[i] = (x[i] - r[i - 1]) * k + r[i - 1]
```

`x[i]` 为 NaN 时 `r[i]` 变 NaN → 下一轮 `isnan(r[i-1])` 成立 → 永久。
**D1 修的是种子（前导），这条递归体分支没动，所以中途缺失仍然死。**

### 1.3 代价

| 场景 | 数字 |
|:--|:--|
| 31 行业里 10 个各停牌 5 天（50 个 NaN = 面板 0.09%） | 14 个原语平均覆盖率 **84.3%** |
| 同样场景，若 D2 已修 | **91.6%（+7.3pp）** |
| GP 随机树（400 棵，深度 1~4） | 含 talib 的树死区率 **9.5%**，不含 **1.0%**（10 倍） |

> GP 侧有 `valid_ratio < 0.5 → _fail('nan_ratio')` 防护，**不会静默算错**，
> 但被淘汰的个体是纯搜索配额浪费。

### 1.4 D2 的触发条件比"NaN"更宽：±`inf` 同等毒化

实测（注入 1 个值到第 700 行，看尾部 400 根有效比例）：

| 输入 | `stddev` | `ema` | `rsi` | `ts_mean`（nan-aware） |
|:--|:--|:--|:--|:--|
| `NaN` | 0.00 | 0.00 | 0.00 | 1.00 |
| **`+inf`** | **0.00** | **0.00** | **0.00** | 0.99 |
| **`−inf`** | **0.00** | **0.00** | **0.00** | 0.99 |

⇒ **D2 的准确定义是"中途出现非有限值"，不是"中途出现 NaN"。**
所有修复判据必须用 `np.isfinite` / `not np.isfinite(v)`，**不能用 `isnan`**——
否则 `inf` 场景修复等于没做（详见 §6.5 ⑥）。

好消息：`inf` 不会变成"巨大的有限值"混进截面排名（实测输出全为非有限），
且 GP 侧 `evaluator.py` 用的是 `np.isfinite`，闸门本身是对的。

---

## 2. 修复方案：三档 + 一个复合特例

### 2.1 档位表

| 档 | 原语 | 修法 | 30 天后偏差 >1% 的根数 | 全程 max |
|:--|:--|:--|:--|:--|
| **A** | `bb_width` `stddev` `trima` `var` `wma` | 分段重算 | **0 / 963** | **0.000%** |
| **C** | `ema` `wilder_smooth` | **状态分离**（改内核 4 行） | **0** | **0**（无冷启动） |
| **C+** | **`dema`** | **改 `_feature_ema` 复合**（2 行） | **0 / 963** | **1 ulp**（见下） |
| **B** | `kama` `natr` `atr` | 分段重算 | 0 / 0 / 9 | 0.054% / 0.011% / 1.937% |
| **D** | `rsi` `macd` `adx` | 分段有持续偏差，需取舍 | 13 / 36 / 43 | 4.27% / 13.1% / 23.8% |

**`dema` 从 B 提到 C+ 的理由（实测，CodeBuddy 提出、本文已验证并修正）**：

`DEMA = 2·EMA₁ − EMA₂`，而 `_feature_ema` 已被 D1 校准到与 `talib.EMA` **浮点等价**：

| period | `2·ema − ema(ema)` vs `talib.DEMA` |
|:--|:--|
| 10 / 20 / 30（31 行业全列） | `max\|diff\|` 中位 **0.0**，最大 **2.7e-12**；15~24 / 31 列恰为 0 |

**注意：这不是严格逐位一致，是 1~2 ulp 的浮点差**（相对 ~1e-15）。
归因实测：**`_feature_ema` 自身与 `talib.EMA` 就已有 1 ulp 差**（31 列 max 1.8e-12，
13~28/31 列恰为 0），dema 只是把这个差再过一次 EMA 后放大到 2.7e-12。
所以这不是"复合写法引入的误差"，而是**D1 落地版固有的浮点级差**（早期验收只看了单列，写成"0.0"）。
**影响可忽略，但不是零，回归断言必须用容差。**

`_feature_dema` 改为**单趟双状态**，**不需要分段重算**（分段版全程 0.292% 偏差 + 段首 `period-1` 根冷启动）：

```python
# core/functions.py —— 从 talib 包装改为自实现（单趟双状态）
@njit(cache=True)
def _dema_core(x, start, seed1, k, period):
    """DEMA = 2·EMA₁ − EMA₂，e1/e2 各一个状态，NaN 处两个状态都不动。

    [为什么不用 2*ema - ema(ema)] 复合要跑两遍 EMA，实测 28.5us vs talib 7.7us（3.7 倍）；
      本实现单趟，实测 7.3us，比 talib 还略快。
    [代价] seed2 用 numba 内顺序均值（非 numpy pairwise），与复合版差 ≤1 ulp
      （p=20 实测 4.5e-13 绝对 / 1.4e-17 相对）。要求逐位则只能退回两遍。
    """
    n = len(x)
    r = np.full(n, np.nan)
    if start < 0 or start >= n:
        return r
    s1, s2, cnt, seeded2 = seed1, 0.0, 0, False
    buf = np.empty(period)
    for i in range(start, n):
        v = x[i]
        if not np.isfinite(v):
            continue                    # 缺口：两个状态都不动，r[i] 留 NaN
                                        # ⚠ 必须 isfinite（inf 会让 s1 变 NaN 并永久传播）
        if i > start:
            s1 = (v - s1) * k + s1
        if not seeded2:
            buf[cnt] = s1
            cnt += 1
            if cnt == period:           # e2 需要 period 个 e1 有效值才播种
                s2 = buf.sum() / period
                seeded2 = True
                r[i] = 2.0 * s1 - s2
        else:
            s2 = (s1 - s2) * k + s2
            r[i] = 2.0 * s1 - s2
    return r


def _feature_dema(close: np.ndarray, period: int = 20) -> np.ndarray:
    """[改动] 2026-10-28 D2：由 talib.DEMA 改为自实现单趟双状态。"""
    x = np.asarray(close, float)
    if len(x) < period:
        return np.full(len(x), np.nan)
    start = _recursive_start(x, period)
    if start < 0:
        return np.full(len(x), np.nan)
    seed1 = np.mean(x[start - period + 1:start + 1])   # 种子留在 numpy（pairwise）
    return _dema_core(x, start, seed1, 2.0 / (period + 1), int(period))
```

**三种写法实测对比**（T=1698，热态）：

| 写法 | 耗时 | 与 `talib.DEMA` 差 | 缺口后冷启动 |
|:--|:--|:--|:--|
| `talib.DEMA`（现状） | 7.71 μs | — | 永久死 |
| 复合 `2*ema − ema(ema)` | **28.52 μs** | 4.6e-13（1 ulp） | **0 根** |
| **单趟双状态（采用）** | **7.26 μs** | 4.6e-13（1 ulp） | **0 根** |
| `segment_safe(talib.DEMA)` | ~11 μs | 0.292% | 19 根 |

### 2.2 A / B 档：分段重算

按"所有数据位都有效"的掩码切段，逐段调原函数，缺口位留 NaN。

```python
# core/functions.py 顶部新增 import（当前文件没有 functools，实测确认）
import functools

# core/functions.py 新增（与 12 个 talib 包装同层）
def segment_safe(fn, ndata=1):
    """[新增] 2026-10-28 D2：按 NaN 切段逐段调用，缺口位留 NaN。

    无缺失时直接走原路径（零开销、逐位不变）。
    ndata = 数据位个数（atr/natr/adx 为 3，macd/stddev 等为 1）。

    ⚠ 掩码判据必须是 `isfinite`，不能是 `~isnan` —— 实测：输入含 1 个 `inf` 时
       talib 原语同样永久死（尾部有效 0.00），而 `~isnan` 掩码认它为有效、不切段
       ⇒ 修复失效。改用 `isfinite` 后 NaN / ±inf 三种都能救回（1.00）。
    ⚠ 掩码语义：mask = 所有数据位都**有限**的 **AND**。
       对 atr/natr/adx（H/L/C 三位）这是正确的；
       但如果只有 HIGH 缺一天而 CLOSE 完好，整段会被切断，
       代价是损失 period-1 个点（段首冷启动）。这是有意的取舍：
       宁愿少算几个点，也不要拿 H/L/C 不同步的一根去算。
    """
    @functools.wraps(fn)
    def wrapper(*args):
        arrs = [np.asarray(a, float) for a in args[:ndata]]
        # 快路径：逐个 all() 短回路，无缺失时不构造 mask 数组（实测省约一半开销）
        for a in arrs:
            if not np.isfinite(a).all():
                break
        else:
            return fn(*args)                        # 全部有限：原样走原路径
        rest = args[ndata:]
        mask = np.ones(len(arrs[0]), bool)
        for a in arrs:
            mask &= np.isfinite(a)
        out = np.full(len(arrs[0]), np.nan)
        edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
        for s, t in zip(edges[::2], edges[1::2]):
            if t - s >= 2:                          # 太短的段算不出，留 NaN
                out[s:t] = fn(*[a[s:t] for a in arrs] + list(rest))
        return out
    return wrapper
```

套用（**8 处**，函数定义下方一行；`dema` 不在此列，见 §2.1）：

```python
_feature_stddev  = segment_safe(_feature_stddev)
_feature_var     = segment_safe(_feature_var)
_feature_wma     = segment_safe(_feature_wma)
_feature_trima   = segment_safe(_feature_trima)
_feature_bbwidth = segment_safe(_feature_bbwidth)
_feature_kama    = segment_safe(_feature_kama)          # 批次二
_feature_atr     = segment_safe(_feature_atr, ndata=3)  # 批次二
_feature_natr    = segment_safe(_feature_natr, ndata=3) # 批次二
```

**必须写在 `functions.py` 模块底部**：`registry` 在 import 期就把函数对象存进了 `CALLABLES`，
模块级重绑定必须**早于** registry 构建才生效（§4.2 有实测）。

### 2.3 C 档：状态分离（`ema` / `wilder_smooth`）

比分段重算更优：**无冷启动损失、缺口位仍 NaN、恢复后无缝**。
只改递归体，**不动 D1 已修好的种子逻辑**：

```python
# 现状态（D1 已修种子，递归体仍毒）
r[start] = seed
for i in range(start + 1, n):
    if np.isnan(r[i - 1]):
        r[i] = np.nan
    else:
        r[i] = (x[i] - r[i - 1]) * k + r[i - 1]

# 改成：输出与状态分离
r[start] = seed
state = seed                       # ← 新增：独立状态
for i in range(start + 1, n):
    v = x[i]
    if not np.isfinite(v):
        continue                   # ← 缺口：r[i] 留 NaN，state 不动
                                   # ⚠ 必须 isfinite 而非 isnan —— inf 输入同样会永久毒化
                                   #    （实测 isnan 版 inf 后尾部有效 0.00，isfinite 版 1.00）
    state = (v - state) * k + state  # ← 用 state 而非 r[i-1]
    r[i] = state
```

**为什么不能只加 `if isnan(v): r[i]=r[i-1]`**：那会把缺口填成平台值（等于 ffill），
且下一轮 `isnan(r[i-1])` 不成立会继续算 —— 看似"修好"，实则**造假值**：
退市段会变成永久平台、波动率被压向 0，绕过 `valid_ratio` 安全网。

**实测（已跑）**：

| 项 | 结果 |
|:--|:--|
| 干净数据 vs talib.EMA | `max\|diff\| = 0.0`（单列实测；31 列全量 max **1.8e-12**，即 ~1 ulp） |
| 停牌 5 天 | 缺口位全 NaN，恢复后有效 **1.00** |
| 缺口后 1~5 根 | **有值**（不等冷启动），偏差 `0.0000%` |
| **无接缝证明** | 缺口后的值 ≡「物理删除缺口段后重算」，`max\|diff\| = 0.0` |

### 2.4 D 档：为什么不能"同样复合一下"就完事

一个诱人的想法是：既然 `dema` 能复合到 1 ulp，那 `atr` / `macd` / `rsi` 也复合一下。
**实测全部打回**，而且**连 talib 自己都不自洽**：

| 复合尝试 | 参照 | `max\|diff\|` |
|:--|:--|:--|
| `2·EMA − EMA(EMA)` | `talib.DEMA` | **0.0** ✅ 唯一成功 |
| `EMA(12) − EMA(26)` | `talib.MACD` 的 DIF | **5.2126** ❌ |
| `Wilder(TR)` | `talib.ATR` | ~1.8e-2 ❌ |
| `100·AG/(AG+AL)` | `talib.RSI` | ~0.5 ❌ |

关键：`talib.EMA(12) − talib.EMA(26)` 与自己家的 `talib.MACD` 的 DIF **都对不上（5.21）**。
原因是 talib 内部 `TA_INT_EMA` 的 unstable period 起算位与独立 `EMA()` 不同
（`TA_MACD_Lookback` 之类会整体后移 lookback）。**这是 talib 的实现细节，不是 ft2 的 bug。**

⇒ **`dema` 能免费拿到纯属特殊情况**（它恰好是唯一一个"外层就是两次标准 EMA"的原语）。
`atr/macd/rsi` 要 0 偏差就必须自实现 + 逐组 bit 对拍 —— 当年 `_feature_ema` 就是这么做的（9 组用例全等才敢用）。
**这是批次三的成本，不要低估。**

### 2.5 落点：`core`，不是 `v4/compile.py`

| 落点 | v3（`factor/v6` `signals/v5` `gp/v52/52b`） | v4 | 评价 |
|:--|:--|:--|:--|
| **`core/functions.py`** | ✅ 同时生效 | ✅ | **选这个** |
| `v4/compile.py` | ❌ 继续中毒 | ✅ | 会分叉 |

D1 已经验证过：改 `core` 后 `v3.AstExpression('ema(ema(CLOSE,10),10)')` 与 v4 **逐位一致**。

> **[订正] 2026-10-28 v7：落点是 `core` 的前提是"改函数体"，不是"在模块底部重绑定"。**
> `resolve_primitive`（`utils/ast/core/__init__.py`）按**名**从模块取属性，但 v3/v4 的
> `registry.py` 在**自身模块加载期**（`_load_core_primitives()` 在文件末尾调用）就把返回值存进
> `CALLABLES[...].func`。此时 `functions.py` 已全量执行完 ⇒ 模块底部的
> `_feature_stddev = segment_safe(_feature_stddev)` **对 registry 已取到的那个函数对象无效**，
> 结果就是"改了源码、DSL 却不生效"的静默失效（探针实测：底部重绑定后 DSL 尾部有效仍 0.00）。
> ⇒ **必须把 `segment_safe` 套在函数定义上**（`@segment_safe` 装饰器或 `return segment_safe(...)(...)`
> 在函数体内），**不能**在文件末尾做模块级重绑定。落地写法见 §8.2。

---

## 3. 实测数据

### 3.1 覆盖率（注入 10 行业 × 5 天停牌）

| 原语 | 现状 | 修复后 | 提升 |
|:--|:--|:--|:--|
| `stddev` `var` `bb_width` | 84.5% | 99.2% | **+14.7pp** |
| `trima` | 83.9% | 98.4% | +14.5pp |
| `wma` | 84.8% | 99.6% | +14.8pp |
| `ema` `wilder_smooth`（C 档） | 84.5~84.8% | 99.2~99.6% | +14.8pp |
| `rsi` `atr` `adx` `macd` `dema` `kama` `natr` | ~84% | 98%+（若采用 A/B 档同法） | — |
| **14 个平均** | **84.3%** | **91.6%** | **+7.3pp** |

覆盖率的"现状"为何只有 84%：一次 5 天停牌 → 该列之后全部 NaN → 该列覆盖率掉到 ~40%，
10/31 列受影响 → 整体掉 ~15pp。

### 3.2 偏差（分段重算 vs 物理删除重算）—— 三段时间分开看

> **这里修掉一个口径错误（CodeBuddy 指出）**：v3 只看"30 天后 max"，
> 而**峰值偏差其实落在缺口后 6~30 根**，且缺口后头几根是冷启动（NaN，不是小偏差）。

注入 5 天缺口，`G=700`，单位 %（相对该序列振幅）：

| 原语 | 1~5 根 | 6~30 根 max | 30 天后 max | 30 天后 >1% 的根数 | p99 |
|:--|:--|:--|:--|:--|:--|
| `bb_width` `stddev` `trima` `var` | **NaN**（冷启动） | 0.00% | 0.000% | 0 / 963 | 0.000% |
| `wma` | 0.00% | 0.00% | 0.000% | 0 / 963 | 0.000% |
| `dema`（分段） | **NaN** | 0.29% | 0.049% | 0 / 963 | 0.010% |
| `kama` | **NaN** | 0.41% | 0.054% | 0 / 963 | 0.025% |
| `natr` | **NaN** | 3.23% | 0.011% | 0 / 963 | 0.001% |
| `atr` | **NaN** | 6.34% | 1.937% | 9 / 963 | 0.950% |
| `rsi` | **NaN** | 22.89% | 4.271% | 13 / 963 | 1.058% |
| `macd` | **NaN** | **NaN**（冷启动更长） | 13.116% | 36 / 960 | 5.208% |
| `adx` | **NaN** | 27.92% | 23.804% | 43 / 963 | 12.026% |

**两条要读出来的事实**：

1. **`bb_width`/`stddev`/`trima`/`var` 的"1~5 根 NaN"就是冷启动代价** ——
   它们不是"偏差小"，而是**缺口后头 19 根根本没有值**。这比"缺 5 天"要多丢 19 天。
   这是 A 档可接受的代价（相对永久丢弃之后 1000 天），但**不能声称"零损失"**。
2. **`adx`/`macd` 的偏差不是"个别瞬间"** —— v3 说"中位 0 ⇒ 只在个别时点"是**错的**。
   `adx` 在 30 天后仍有 4.5% 的交易日偏差 >1%，p99 = 12.0%。
   这是**持续的**，会真实污染截面排名。⇒ 这两个必须归 D 档。

### 3.3 批次一临时修复实测（`12-a-临时修复（批次一）.py`）

不改源码，运行时用 `object.__setattr__` 替换 `CALLABLES[*].func`，进程内生效、退出还原。

| 项 | 结果 |
|:--|:--|
| 中途 NaN 毒原语 | **14 → 6**（剩 `kama natr atr rsi macd adx`） |
| 嵌套 / 前导 | 保持 0 / 0（未回退） |
| 覆盖率（10 行业 × 5 天，31 列平均） | 14 个：80.3% → **91.0%（+10.7pp）**；批次一 8 个：80.4% → **99.2%（+18.7pp）** |
| 零回归（31 列全扫） | **7 个逐位一致**；`dema` 差 4.5e-13（相对 1.4e-17，即 1 ulp） |
| 62 条技术指标 | **62 / 62 可求值，0 全 NaN** |
| 缺口行为 | C 档 3 个（`ema`/`wilder_smooth`/`dema`）：缺口位 NaN、**恢复后首 5 根即有值、冷启动 0 根**<br>A 档 5 个：缺口位 NaN、**冷启动丢 4~19 根**（`wma` 4 / `stddev` `var` `bb_width` 9 / `trima` 19） |
| vs 删段重算 | 批次一 8 个全部 **0.0000%** |

**性能（热态，T=1698，warm 200 次；多次重复，给区间）**：

| 函数 | 修复前 | 修复后 | 变化 |
|:--|:--|:--|:--|
| `ema(10)` | 12.1~13.1 μs | **8.6~8.8 μs** | **−29% ~ −33%**（state 留寄存器，不必每轮读写 `r[i-1]`） |
| `wilder_smooth(14)` | 14.6~15.0 μs | **12.7~13.1 μs** | **−10% ~ −16%** |
| `dema(20)` | 8.1~8.3 μs | 7.7~8.5 μs | −5% ~ +6%（单趟双状态；**复合版要 +253%**） |
| `stddev(20)` | 8.4 μs | 11.0~11.1 μs | +31% ~ +32%（`segment_safe` 无缺失快路径开销） |
| `wma(20)` | 3.8~3.9 μs | 6.4~6.6 μs | +63% ~ +72%（函数本身便宜，固定开销占比高） |

> C 档**变快**是这次唯一意外收益：原递归体每轮读 `r[i-1]` 再判 NaN，新写法把 state 放在标量变量里。
> A 档的 +31%~+72% 是 `segment_safe` 的固定开销（约 2.5 μs/次），**与数据长度无关**
> ⇒ 数据越长摊得越薄，T=1698 是偏悲观的情形。

---

## 4. 验收判据

### 4.1 期望值（按批次，别混用）

```bash
cd D:/01-Doc/Quant/AI_yinzi/tech01
D:/Programs/mamba/envs/py314/python.exe "08-a-原语毒性体检.py"
```

| 完成范围 | 中途 NaN 期望 | 说明 |
|:--|:--|:--|
| 现状 | **14** | 自嵌套 0 / 前导 NaN 0（D1 已修） |
| 批次一（A5 + C2 + dema） | **6** ✅ **已实测验证**（§3.3） | 剩 `kama natr atr rsi macd adx` |
| 批次一 + 二 | **3** | 剩 `rsi macd adx` |
| 全三批 | **0** | 需 bit 对拍 |

> **v7 · 2026-10-28（探针实测，`tmp/_d2_probe.py`）**：下表偏差列已复核，全部成立；
> 覆盖率列补实测（10 列 × 5 天停牌，单列口径：现状 0.405 → A 档 0.975 / C 档 0.986）。
> 性能一栏的变化幅度与 §3.3 的运行时替换实测**同量级**（`ema` 提速约 −30%、`stddev` 约 +28%），
> 说明本仓库直接改源码可得同样效果。


**零回归红线（必须全过）**：

```bash
cd D:/01-Doc/Quant/ft2
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ast/v4/regression_test.py -q   # 40 passed
```

### 4.2 验证陷阱：运行时 monkeypatch 看不到效果

**实测（本文新增，与 CodeBuddy 的判断相反）**：在进程内重绑定模块属性 **不会** 生效。

| 方式 | 结果 |
|:--|:--|
| `F._feature_stddev = wrapper`（运行时） | 尾部有效仍 **0.00** —— 无效 |
| `object.__setattr__(CALLABLES['stddev'], 'func', wrapper)` | 尾部有效 **1.00** —— 有效 |

原因两条：

1. `CALLABLES[name].func` **存的是函数对象本身**（注册期 `resolve_primitive` 解析后就固化了），
   之后的模块级重绑定不影响它。
2. `FuncSpec` 是 **frozen dataclass**，`CALLABLES['x'].func = ...` 直接抛 `FrozenInstanceError`。

所以：

- **源码改动（写在 `functions.py` 底部）有效** —— 它早于 registry 构建，`CALLABLES` 拿到的是 wrapper。
- **验证用的临时代码必须用 `object.__setattr__`**，否则会误判"修复无效"。
- `functools.wraps` 保留 `__name__`，`FuncSpec.__setstate__` 按名回查不会断（实测确认）。
- `functions.py` **当前没有 `import functools`**（实测确认），要加。

### 4.3 新增守卫测试

```python
def test_segment_safe_noop_without_nan():
    """无缺失时必须走原路径（逐位不变、无额外开销）。
    注意 equal_nan=True —— 默认的 array_equal 对 NaN 返回 False，会误报。"""
    x = np.random.default_rng(0).normal(100, 5, 500)
    assert np.array_equal(segment_safe(_feature_stddev)(x, 20),
                          _feature_stddev(x, 20), equal_nan=True)

def test_segment_safe_recovers_after_gap():
    x = np.random.default_rng(0).normal(100, 5, 500); x[200:205] = np.nan
    out = segment_safe(_feature_stddev)(x, 20)
    assert np.isnan(out[200:205]).all()          # 缺口位仍 NaN（不造假）
    assert np.isfinite(out[230:]).all()          # 恢复（不永久死）

def test_dema_float_equivalent_to_talib():
    """dema 改复合后必须与 talib.DEMA 浮点等价。

    ⚠ 不要写 max|diff| == 0.0 —— 实测随机数据会差 1~2 ulp（1.4e-14 ~ 2.8e-14），
      真实 31 列也有 7~16 列非零（最大 2.7e-12）。
      这是计算顺序差，不是 bug，但断言必须用容差。"""
    x = np.random.default_rng(0).normal(100, 5, 500)
    for p in (10, 20, 30):
        a, b = _feature_dema(x, p), talib.DEMA(x, p)
        assert np.array_equal(np.isnan(a), np.isnan(b))          # 掩码必须一致
        assert np.nanmax(np.abs(a - b)) <= 1e-10 * np.nanmax(np.abs(b))

def test_segment_safe_masks_and_on_multi_inputs():
    """atr 三数据位：任一缺失即切段（AND 语义）。"""
    h = np.random.default_rng(1).normal(101, 5, 500)
    l = h - 2.0; c = h - 1.0
    h[200] = np.nan
    out = segment_safe(_feature_atr, ndata=3)(h, l, c, 14)
    assert np.isfinite(out[100:190]).all()
    assert not np.isfinite(out[200])             # 缺口当根无效
```

---

## 5. 风险

| 风险 | 说明 | 缓解 |
|:--|:--|:--|
| **段首冷启动** | 每段重新播种，缺口后头 `period-1` 点是 **NaN**（不是小偏差） | 相对"永久丢弃"是净收益；越短的段损失越大。A 档实测缺 5 天要多丢 19 天 |
| **D 档持续偏差** | `adx` 30 天后仍有 4.5% 交易日偏差 >1%、p99 12% | 不修（选项③），比"缺一天"更安全 |
| **`dema` 非零回归** | 改复合后与 `talib.DEMA` 差 1~2 ulp（≤2.7e-12 绝对） | 相对误差 ~1e-15，不影响排序与 IC；但回归断言必须用容差，不能写 `== 0.0` |
| **AND 掩码误切** | 只有 HIGH 缺一天，CLOSE 完好，整段被切 | 有意取舍：宁可少算，不拿 H/L/C 不同步的一根去算；已在 docstring 写明 |
| **验证误判** | 运行时 monkeypatch 无效 ⇒ 会误以为"修复没生效" | 用 `object.__setattr__`，见 §4.2 |
| **性能** | 每次 O(T) 的 `isfinite().all()` 短回路，无缺失时是唯一新增开销 | 实测 ≈2.5 μs/次，与 T 无关；`stddev` 实测 +31%，D1 已验证整体 +30% 可接受 |
| **语义** | 缺口期输出的仍是 NaN（不 ffill）⇒ `valid_ratio` 闸继续有效 | 这是与"ffill 方案"的关键区别，**不要改成填值** |
| **v3 分叉** | 落 `core` 则自动同步；落 `v4/compile.py` 会留中毒 | 见 §2.5 |

---

## 6. 更根的修复路径（分层）

**先把根因说准**：不是"14 个函数各有 bug"，而是**引擎没有声明 NaN 语义**。
94 个原语的 NaN 行为是三种库的偶然叠加（talib 遇 NaN break / numpy 传播 / 自实现毒化）。
**14 是现象数，不是根因数。**

### 6.1 一处框架修正：A 档不是"近似"，是精确解

本文早先把 A 档"缺口后丢 4~19 根"记作代价，**这个框架是错的**。实测（`stddev`，p=10，缺口 5 天）：

| 项 | 结果 |
|:--|:--|
| 分段重算 vs「精确窗口语义」（窗口内全有效才算） | 可算位置**完全一致**（`array_equal = True`） |
| 数值差（同 ddof=0） | 2.5e-9（float 累加，非语义差） |
| 缺口后 NaN 根数 | 分段 9 / 精确 9 = **p−1** |

⇒ 那 9 根 NaN 是**信息论下界**：算 10 日 stddev 必须有 10 个有效值，缺一天就必然少一根输出。
**A 档的 `segment_safe` 是精确解，零质量代价。**
真正的"近似"只发生在**有状态**原语上（`rsi` 4.3% / `macd` 13.1% / `adx` 23.8%）。
这个区分决定了：**A 档可以放心做，B/C 档才需要斟酌。**

### 6.2 四层，按深度排序

| 层 | 做法 | 解决什么 | 不解决什么 | 建议 |
|:--|:--|:--|:--|:--|
| **L0** | 用 mask 数组替代 NaN 承载缺失（masked array 语义） | 缺什么信息都显式，原语永不猜 | 全库签名重写，改造量 > 收益 | 不做 |
| **L1** | 数据契约 + 加载期闸：断言"无中途 NaN"，有则报错 | 把**静默失真**变成**显式失败**（约 10 行） | 不提升能力，只提升可观测性 | **现在做** |
| **L2** | 声明表加 `nan_kind` 字段 + 注册期统一包装 + 完备性测试 | 14 处手写 → **1 个 wrapper + 14 条声明**；新原语自动继承；v3/v4 共享；GP 可据此在生成侧回避 | 有状态原语的**精确**语义仍须自实现（talib 黑盒做不到） | **上个股/ETF 前做** |
| **L3** | 整个表达式树按有效段求值 | 任何原语（含嵌套）自动正确，零逐函数维护 | ① 段数爆炸的性能；② 对有状态原语 = 重置种子，正是 4~24% 偏差来源；③ 会把 `adx`/`macd` 从"缺失"变成"有偏差"，**比现状更糟** | 只用于 window 类 |

### 6.3 为什么 L2 是"根"而 L3 不是

L3 看着最彻底，但它把**语义正确**和**状态连续性**混成一件事。
有状态原语在缺口处有两个都站得住的选择（冻结状态 / 重置状态），全局切段强行选了后者且不可逆。

L2 把这个选择**显式化**：`window` 走切段（精确）、`stateful` 走状态分离（精确）、
`stateful_opaque`（talib 黑盒那 6 个）声明为"不可精确"并由生成侧回避。
**一条规则，三类落地，一个登记处。**

具体形状（复用项目已有的 `EXEC_CLASS` + 完备性闸范式）：

```python
# core/declarations.py —— 每条声明加一个字段
'stddev': {..., 'nan_kind': 'window'},
'ema':    {..., 'nan_kind': 'stateful'},
'rsi':    {..., 'nan_kind': 'stateful_opaque'},   # talib 黑盒

# v4/registry.py::_load_core_primitives —— 唯一装载点，包一次即可
impl = resolve_primitive(d['func'])
impl = apply_nan_policy(impl, d.get('nan_kind', 'strict'), d.get('data_args') or 1)
```

配套守卫（照抄 `panel_kernels.EXEC_CLASS` + `test_panel_exec_class_complete`）：

```python
def test_nan_kind_complete():
    """每个原语都必须声明 nan_kind —— 新增原语不登记即测试失败。"""
    missing = set(CALLABLES) - {n for n, d in DECLARATIONS.items() if 'nan_kind' in d}
    assert not missing, f'未声明 nan_kind: {sorted(missing)}'
```

这一条正是 CodeBuddy 的 A4 批评的解药：**消灭"知识副本"**，而不是把 `NAN_POLICY` 写成第二个 frozenset。

### 6.4 D2 在"零缺失数据"上依然会触发（**本文 v5 的判断已修正**）

v5 曾写"你的数据 31 行业指数 CLOSE 零 NaN ⇒ D2 永远不会触发"——**这句是错的**。
D2 的触发源不止数据，**表达式内部就能造出中途 NaN**：

| 表达式（数据零 NaN） | 内层中途 NaN | 外层有限比例 |
|:--|:--|:--|
| `stddev(log(CLOSE - ts_mean(CLOSE,5)), 10)` | **24 016** | **0.000** |
| `rsi(log(CLOSE - ts_max(CLOSE,10)), 14)` | — | **0.000** |
| `ema(sqrt(ts_rank(CLOSE,20)-0.5), 10)` | 0 | 0.984（无害） |

`log(负值)` / `sqrt(负值)` / `ts_zscore(std=0)` / `ts_roc(分母≈0)` / `ts_product(溢出)`
都是合法的 DSL 写法，GP 会自然生成；一旦它们接进 talib 族，整棵子树从那一根起永久报废。

**GP 死区归因（09-a，400 棵随机树，全部在零 NaN 面板上求值）**：

| 含 talib | 含 NaN 源 | 棵数 | 死（valid<0.5） | 死区率 |
|:--|:--|:--|:--|:--|
| 否 | 否 | 251 | 3 | 1.2% |
| 否 | **是** | 44 | **0** | **0.0%** |
| 是 | 否 | 80 | 2 | 2.5% |
| **是** | **是** | 25 | 2 | **8.0%** |

读法：**有 NaN 源但不含 talib ⇒ 0% 死**（nan-aware 原语扛得住）；
**两者同时具备 ⇒ 8.0%**，是基线的 6.7 倍。**这就是 D2 在你当前数据上的真实代价。**

⇒ 所以 L1（入口闸）**不能**兜住这一半 —— 内部 NaN 不过入口。
要压掉这 8%，只能修原语（批次一 + 二把 11/14 修掉），或让 L2 的 `nan_kind`
把这个信息交给 GP 的生成侧去回避。

L1 仍然值得做（挡住来自原始数据的 `inf` / NaN），但它解决的是另一半。

最该做的一步，仍是先让它在触发时**立刻叫出来**：

```python
# 数据装载后（normalize_data_keys / loader 出口）—— 逐列检测「中途非有限值」
def count_interior_bad(a):         # a: 1D；判据是 isfinite，含 ±inf
    good = np.isfinite(a)
    if not good.any() or good.all():
        return 0
    lo = int(np.argmax(good))                       # 首个有效位
    hi = len(a) - 1 - int(np.argmax(good[::-1]))    # 末个有效位
    # 首个与末个有效值之间若还有非有限值 ⇒ 中途缺口（尾部缺失是退市，D2 不触发）
    return int((~good[lo:hi + 1]).sum())

for field, a in panel.items():
    if a.ndim == 1:
        a = a[:, None]
    n_bad = sum(count_interior_bad(a[:, j]) for j in range(a.shape[1]))
    if n_bad:
        raise ValueError(f'{field} 含 {n_bad} 个中途非有限值 ⇒ 14 个原语会被永久毒化'
                         f'（见 ft2/ast修复建议.md D2）')
```

**成本约 10 行，收益是把"要不要修 D2"变成由数据决定的问题，而不是靠记忆。**

### 6.5 为什么会发生这类缺陷（是机制，不是粗心）

**① 契约缺位，判据由"碰巧调用的库"决定。**
原语层是一批**函数**，不是一套**语义**。没有任何地方写过"输入含缺失时输出应该怎样"，
于是答案被隐式外包给 talib / numpy / 自实现三方，得到 3 种互不相容的偶然行为。

**② "talib 对齐"这句话被当成了"等价"。**
所有 docstring 写的是"talib 对齐"，它只验证了**干净数据上的数值相等**。
异常路径从未被测过，于是"对齐"在口头与文档里悄悄升级成"等价"。
`_feature_ema` 的 docstring 明明记过"前导 NaN 时不同"——**知识是存在的，只是局部而非系统**。

**③ 测试覆盖域与生产数据分布重合。**
D1 的验收是"62/62 指标全活、零回归"，全部在**零 NaN 的 31 行业面板**上测。
这套测试在结构上就看不见 D2。缺陷不是"没测到"，是"测的分布不包含触发条件"。

**④ 同一知识的多份副本。**
"新增原语要改 4 处"（分类 / EXEC_CLASS / 声明 / 文档）是这个项目的既有约定。
它的失败模式就是"漏改一处静默失效"。D2 是这一模式的一个实例，不是特例。

**⑤ 缺失的三种含义在数据层就被抹平了。**
停牌（可冻结状态）、数据缺失（不该 ffill）、退市（不该有值）在数组里**都变成 NaN**。
引擎拿不到区分信息，所以任何"统一处理"在某些场景必然是错的。
这是 v1 方案（全局 ffill）被推翻的深层原因。

**⑥ 最有说服力的证据：连这次修复自己都犯了同一个错。**

我最初两版草案，`segment_safe` 用 `~np.isnan` 做掩码、状态分离用 `if np.isnan(v)`。
实测：

| 输入 1 个 | `isnan` 判据 | `isfinite` 判据 |
|:--|:--|:--|
| `NaN` | 尾部有效 1.00 | 1.00 |
| **`+inf` / `−inf`** | **0.00（修复失效）** | **1.00** |

talib 族对 `inf` 的反应与 NaN **完全相同**（永久死，`atr/rsi/stddev` 全部掉到 0.40），
但 `~isnan` 认 `inf` 为有效、不切段 ⇒ 修复等于没做。
**这就是"契约没写下来"的代价：连专门来修它的人，也会凭直觉选错载体。**
（唯一的例外是 GP 侧：`evaluator.py` 用的是 `np.isfinite`，那里是对的。）

⇒ **所以"更根"的不是某段代码，而是把判据写成一句话**：
> **缺失 = 非有限值（NaN 或 ±inf）**；窗口类 → 窗口内任一非有限则输出非有限；递归类 → 状态不前进、输出非有限。

### 6.6 结论

| 时机 | 做什么 |
|:--|:--|
| **现在（P0）** | **D2 批次一 + 二**（11/14）。理由见 §6.4：内部 NaN 让「含 talib × 含 NaN 源」的树死 **8%**，这是**已经发生**的成本，不是未来风险 |
| 现在（P1） | **L1** 入口闸（判据 `isfinite`，10 行）—— 挡原始数据的 NaN/inf，覆盖另一半 |
| 上个股 / ETF 前 | **L2**（wrapper + `nan_kind` + 完备性测试）；未修的那 3 个标 `stateful_opaque` 让 GP 回避 |
| 批次三（`rsi`/`macd`/`adx` 自实现 + bit 对拍） | **性价比最差，最后做** |

---

## 7. 附：已结案项

### D1（已修复 2026-10-28，含 ±inf 补漏）

用户按 `_feature_ema` docstring 指引补 **startIdx 前移**：新增 `_recursive_start(x, period)`
（要求**连续** period 个有效值，照 talib `TA_INT_EMA` 的"遇 NaN 即清零"语义），
`_ema_core` / `_wilder_core` 形参 `period` → `start`。**递归体未动 ⇒ D2 保留**。

**二修（同日）**：`_recursive_start` 的判据 `np.isnan(x)` → `~np.isfinite(x)`。
前导 `inf` 原先被当作有效值进种子窗口（`mean([...inf...]) = inf`）⇒ 整段报废；
改后 `start` 会跳过含 `inf` 的窗口。实测（`x[:30]=inf, period=10`）：`start=39`、尾部有效 **1.00**。

验收（本次复测）：

| 项 | 结果 |
|:--|:--|
| v4 回归 | **42 passed**（原 40 + 新增 `test_ema_leading_inf_recovers`、`test_mid_nan_still_permanently_nan_d2_pending`） |
| 前导 `NaN` / `+inf` / `−inf` | 三者均 `start=39`、尾部有效 **1.00** |
| 干净数据早退分支 | `_recursive_start = period-1`（9 / 19），构造性保证逐位不变 |
| 62 条指标 | **62 / 62 健康，0 失败** |
| 策略层零回归 | `01-a` 与 `03-a` 结果 CSV **逐位一致**（15 个数值列最大差 `0.000e+00`） |
| v3 同步 | `AstExpression('ema(ema(CLOSE,10),10)')` 尾部有效 1.00（core 共享） |
| 中途 `NaN` / `inf` | 仍 **0.00**（D2 未动，已被 `test_mid_nan_still_permanently_nan_d2_pending` 钉住） |
| 性能 | `_recursive_start` 2.2 μs；`_feature_ema(10)` 11.4 μs（较 `isnan` 版 +约 0.7 μs，多一次 `isfinite` 遍历） |

> **`inf` 的真实风险面已被收窄**：实测 `log(CLOSE-CLOSE)`、`1/(CLOSE-CLOSE)`、
> `ts_roc(CLOSE-CLOSE,1)` 等表达式在 DSL 层**全部返回 NaN，inf 数为 0** ——
> 引擎的 Div/Log 加固已挡住内部 inf。⇒ `inf` 只可能来自**原始数据**，
> 所以 `_recursive_start` 这一改已覆盖能真实发生的部分；D2 的 mid-`inf` 分支实际风险≈0。
>
> 注：本文早期草案用"前 period 个有效值"取种子（可跨缺口），**落地实现更严格**（要求连续）。
> 实测 `[NaN×5, 有效×5, NaN, 有效×89]`：落地 `start=20`（跳过不够长的段），草案会 `start=14`（错）。
> 落地版是对的。

### D3（待办）

`expanding_*` 族缺 **sum**（现有 mean/median/percentile/std）。补上即可精确表达
OBV / A.D. / Chaikin / NVI / PVI（现在只能 `ts_sum` 滚动近似）。
纯新增、零数值变更，**建议最先做**；注意同步登记 `EXEC_CLASS`（E1）与 `NAN_POLICY`。
（注：`NAN_POLICY` 当前全库不存在，是 §6.3 L2 的待建机制，见 §8.2。）

---

## 8. 落地清单（v7 · 2026-10-28 探针复核后）

### 8.1 实测结论：可修

探针 `tmp/_d2_probe.py`（不改源码，纯函数级验证）结果：

| 检查项 | 结果 |
|:--|:--|
| 干净数据逐位一致（`stddev/var/wma/trima/bb_width` p=10/20/30；`ema/wilder` p=10/20/30） | **全部 `bitwise=True`** |
| 注入 5 天缺口后 | 缺口位仍 NaN、尾部有效 **1.00**（A 档冷启动 19 根 = p−1，即信息论下界；C 档 0 根） |
| 偏差 vs「物理删除缺口段后重算」 | 6 个原语 **30 天后 0.0000% / 6~30 根 0.0000% / 缺口后 1~5 根 0.0000%** |
| 面板覆盖率（10 列 × 5 天停牌） | A 档 0.405 → **0.975**；C 档 0.405 → **0.986** |
| v4 DSL 真实链路（`CALLABLES` 注入后求值） | `stddev/var/wma/trima/ema/wilder_smooth/ema(ema(...))` 尾部有效 **0.00 → 1.00** |
| 性能（T=1698 单列，热态 best-of-50） | `ema(10)` 15.4 → **10.4 μs（−32%）**；`wilder(14)` 26.8 → **18.8 μs（−30%）**；A 档固定开销 ≈ +2.1 μs/次 |

> **性能口径**：本机 `ema` 基线 15.4 μs 是"Python 包装 + numba 热态"，C 档收益 **−32%**，
> 与 §3.3 的 −29%~−33% 一致；A 档 +2.1 μs 与 §3.3 的"约 2.5 μs/次固定开销"同量级，**与 T 无关**。

> **`stddev(log(CLOSE - ts_mean(CLOSE,5)),10)` 一项尾部有效仅 0.03** —— 这是**表达式本身**的问题
> （该内层序列全样本就有 848 个非有限值，占 50%），不是修复失效：段切分把"永远算不出"的位置
> 如实留 NaN。

### 8.2 改动落点（**唯一正确写法：套在函数定义上**）

⚠ §2.2 的"函数定义下方一行套 `segment_safe`" **无效** —— 见 §2.5 的 [订正]：
v3/v4 `registry.py` 在自己的模块加载期就调 `_load_core_primitives()`，那时 `functions.py`
已全量执行、`resolve_primitive` 拿到的是原始函数对象；之后的模块级重绑定不会回写 `CALLABLES`。

```python
# utils/ast/core/functions.py —— 顶部
import functools          # 当前无此 import（实测），须新增

# A 档 5 个（批次一）+ kama/atr/natr（批次二）：一律用装饰器挂在 Python 包装函数上
@segment_safe
def _feature_stddev(close, period=20): ...
@segment_safe
def _feature_var(close, period=20): ...
@segment_safe
def _feature_wma(close, period=20): ...
@segment_safe
def _feature_trima(close, period=40): ...
@segment_safe
def _feature_bbwidth(close, period=20): ...
```

`segment_safe` 现签名 `segment_safe(fn, ndata=1)`，**不能直接写 `@segment_safe(ndata=3)`**。
`atr/natr` 两个自洽选择：① 给 `segment_safe` 加装饰器工厂（多 2 行，**推荐**，将来 L2 的
`nan_kind` 直接复用 `ndata` 字段）；② 函数体内包薄壳 `_seg_atr = segment_safe(_atr_raw, ndata=3)`。

**`dema`（v7 改法：复合，不新增内核）**：
```python
def _feature_dema(close: np.ndarray, period: int = 20) -> np.ndarray:
    """[修复] 2026-10-28 D2：改为 2·EMA − EMA(EMA)。
    [`_feature_ema` 已由 D1 修前导、D2 状态分离] ⇒ 复合后前导/中途都可恢复。
    与 talib.DEMA 差 ~1 ulp（实测 4.5e-13），回归断言用相对容差。"""
    e = _feature_ema(close, period)
    return 2.0 * e - _feature_ema(e, period)
```
比 §2.1 的单趟双状态**更快落地**（不新增 numba 内核、不增缓存条目），代价是约 3.7 倍耗时；
`dema` 属 E2（不进面板 VM），单次 ~28 μs 在 GP 池里可忽略。若后续热点定位到它，再换回 §2.1。

### 8.3 断言红线（改完必须全绿）

```bash
cd D:/01-Doc/Quant/ft2
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ast/v4/regression_test.py -q
# 现状基线：42 passed（本次复核实测 77s）
```

必须新增/翻转的用例（**v4 回归 L 组**）：

1. **翻转** `test_mid_nan_still_permanently_nan_d2_pending` → `test_mid_nan_recovers_d2`，
   断言改为：缺口位 NaN、`out[200 + period:]` 全有限；
2. `test_segment_safe_noop_without_nan`（§4.3 已有，**记得 `equal_nan=True`**）；
3. `test_segment_safe_recovers_after_gap`；
4. `test_segment_safe_masks_and_on_multi_inputs`（`atr` 三数据位 AND 语义）；
5. **`test_all_primitives_no_permanent_poison`（建议新增）**：遍历 `CALLABLES` 中
   `data_args>=1` 的全部原语，在零 NaN 基准序列中间注入 1 个 NaN，断言修好的 11 个尾部有效
   > 0.9，仍毒的 3 个（`rsi/macd/adx`）列入 `KNOWN_POISON = {...}` 白名单 —— 白名单**只减不增**，
   批次二做完减 3 个。这正是 §6.5 ③ 的解法：**把触发分布写进测试**，而不是只测干净面板。

> ⚠ **不允许**为过测试把 `valid_ratio` 闸调松，也**不允许**把缺口填成 ffill（§5 红线）。

### 8.4 与面板 VM / v3 的交互（探针已确认）

- `ema` / `wilder_smooth` 是 `EXEC_CLASS='E1b'`、`dema` 是 `'E2'` ⇒ **都不进面板 VM**
  （`panel_vm` 对非 E0/E1 一律回落 colwise）⇒ 改递归体**不需要**动 `panel_kernels`、
  不需要重跑 J 组 bit 对拍。
- `segment_safe` 包的是 **E2 的 talib 包装**（`stddev/var/wma/trima/bb_width/kama/atr/natr`）
  ⇒ 同样零 VM 改动。
- `core` 被 v3 共享（`v3/registry.py` 同走 `resolve_primitive`）⇒ v3 与 v4 **同时生效**，
  不会分叉；`signals/v5`、`factor/v6` 随之受益。
- `_warn_degenerate` 位于 `segment_safe` 之**下** ⇒ 分段调用时告警按段发出（可能变多）。
  若要"一次输入一次告警"，把 `_warn_degenerate` 提到装饰器外层（薄壳），不改数值。

### 8.5 GP 侧口径（批次一落地后复测）

D2 修好后，§6.4 的 **8.0% 死区**中的"含 talib × 含 NaN 源"部分应显著下降。建议用同一份 `09-a`
脚本、同一 400 棵随机树、同一 seed 复跑，只改 `core` 实现，把"死区率 8.0% → ?"作为
**修复效果验收指标**（比单看尾部有效比例更贴近真实收益）。

### 8.6 建议顺序（结论）

1. **先做批次一（8 个）**：A 档 5 个 `@segment_safe`、C 档 2 个改递归体、`dema` 用复合。
   零偏差、零反推、不改 VM、v3 同步生效 —— **本仓库能做的最低风险一步**。
2. 同时补 §8.3 的 5 条守卫（含白名单式全量扫描），把防线从人肉改成测试。
3. 批次二（`kama/natr/atr`）不引入任何新机制（只是 `ndata=3` 的差别，`kama` 同 A 档），
   **一起做掉更省事**；但 `atr` 30 天后 1.937% 偏差要先确认可接受。
4. 批次三（`rsi/macd/adx`）**不要做**，除非有明确的个股/ETF 事件驱动需求（§2.4/§6.6）。
5. L1 入口闸（10 行）独立于以上，可**并行**先上（只挡原始数据的 NaN/±inf）。
---

## 9. 结算（批次一已落地 · 2026-10-28）

### 9.1 改动清单（全部在 `utils/ast/core/functions.py`，v3/v4 共享）

| # | 改动 | 位置 |
|:--|:--|:--|
| 1 | `import functools` | 模块头 |
| 2 | `segment_safe(fn=None, *, ndata=1)` —— 装饰器工厂（支持 `@segment_safe` 与 `@segment_safe(ndata=3)`） | 模块一（`_validate_window` 之后） |
| 3 | A 档 5 个加 `@segment_safe` | `_feature_stddev` / `_feature_var` / `_feature_wma` / `_feature_trima` / `_feature_bbwidth` |
| 4 | `_wilder_core` 递归体 → 输出/状态分离 | `state` 标量 + `if not isfinite(v): continue` |
| 5 | `_ema_core` 递归体 → 输出/状态分离 | 同上 |
| 6 | 新增 `_dema_core`（`@njit`，单趟双状态）+ `_feature_dema` 改为自实现 | 原 talib 包装处 |

**⚠ 装饰器必须写在函数定义上**（`@segment_safe`），**不能**在模块底部做
`_feature_x = segment_safe(...)` 重绑定 —— registry 在自身模块加载期就取值进
`CALLABLES`，重绑定对 DSL 静默无效（§2.5/§8.2）。

### 9.2 验收数据（改后实测）

| 项 | 结果 |
|:--|:--|
| v4 回归 | **49 passed**（原 42 + 7；含翻转的 `test_mid_nan_recovers_after_d2`） |
| v3 / gp-v53 / mcts-v3 | 52 / 48 / 44 passed |
| factor-v61 / search 族 / core | 18 / 55（含 sampling 23）/ 4 passed |
| 干净数据 vs talib | `stddev/var/wma/trima` **逐位一致**（p=10/20/40）；`ema`/`wilder` 与 D1 前参考实现逐位一致 |
| `dema` vs `talib.DEMA` | 掩码一致，`max|diff|` **2.8e-14**（相对 2.6e-16，~1 ulp） |
| 中途 5 天缺口 | 缺口位 NaN；A 档冷启动 24 根（=p+... 信息论下界）、C 档 5 根（=缺口长度，无缝）；尾部有效 **1.00** |
| 偏差 vs「物理删除缺口段后重算」 | 8 个原语 **30 天后 max = 0.0000%** |
| 面板覆盖率（10 列 × 5 天停牌） | 修复前 **0.393~0.410** → 修复后 **0.975~0.992** |
| DSL 真实链路 | `stddev/var/wma/trima/bb_width/ema/wilder_smooth/dema/ema(ema())` 尾部有效 **0.00 → 1.00** |

**性能（T=1698，热态，对 talib 直调）**：

| 原语 | talib | 修复后 | 变化 |
|:--|:--|:--|:--|
| `ema(10)` | 5.30 μs | 12.20 μs | 相对 talib 慢 2.3×，但比修复前的 ft2 实现（15.5 μs）**快 21%** |
| `dema(20)` | 9.60 μs | 12.60 μs | +31%（**复合写法是 42.7 μs，已弃用**） |
| `stddev(20)` | 8.80 μs | 11.20 μs | +27%（`segment_safe` 固定开销 ≈2.4 μs，与 T 无关） |
| `var(20)` | 5.40 μs | 7.80 μs | +44% |
| `wma(20)` | 4.30 μs | 6.60 μs | +53% |
| `trima(20)` | 5.40 μs | 7.80 μs | +44% |

> A 档的固定开销与数据长度无关（数据越长摊得越薄）；C 档是净提速。

### 9.3 仍中毒的名单（`KNOWN_D2_POISON`，只减不增）

`rsi` `macd` `adx` `atr` `natr` `kama` `granger_f` `transfer_entropy`

- 前 6 个是 talib 黑盒有状态类：分段重算后 30 天仍有 1.9%~23.8% 持续偏差，
  **比"永久 NaN"更危险**（有偏值伪装成正常值污染截面排名）⇒ 不套 `segment_safe`，
  等批次二/三决策。
- 后 2 个在干净数据上本身就接近全 NaN（诊断类参数域不适配），属另一类问题。
- 回归 `test_all_primitives_no_permanent_poison` 会遍历全部原语；新增原语若忘处理
  NaN 语义即红，若确认属已知黑盒须登记进白名单并写明理由。

### 9.4 v7 的两条建议被落地结论推翻

1. **§8.2 推荐 `dema` 用复合** → 实测复合 42.7 μs（4.4× talib）、单趟 13.0 μs，
   两者数值等价。**已改为单趟双状态自实现**。
2. **§8.6 说批次二"一起做掉更省事"** → 未执行：`atr` 的 1.9% 持续偏差需产品决策，
   不属"重构"而属"语义取舍"，留给批次二单独评审。

### 9.5 未做的事（明确边界）

- **未引入 `nan_kind` 声明**（§6.3 L2）：本次只修实现、未建声明机制。新增原语仍需
  人工处理 NaN 语义，`test_all_primitives_no_permanent_poison` 是当前的兜底。
- **未做 L1 入口闸**（§6.4）：属独立改动，与本次互不依赖。
- **未改批次二/三**（6 个原语）。
- **未动面板 VM**：本次涉及的 8 个原语全部是 E1b/E2 类，`panel_vm` 本就不接它们
  ⇒ 无需重跑 J 组 bit 对拍（已跑，仍全绿）。
