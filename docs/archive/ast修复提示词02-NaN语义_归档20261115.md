# AST 修复提示词 #2 —— 冷启动 NaN 被下游当真实观测（`nan_to_num` 语义问题）

> ## ✅ END —— P0 范围全部完成（2026-11-12）
>
> **6 处 P0 已修复，验收全部通过**（`AI_zeshi_null/exp6/10-a-P0修复验收.py`）：
> - §6.1 NaN 段不影响阈值：`nanmedian(含NaN) == median(去NaN)`，相对差 **0.000e+00** ✔
> - §6.2 无 NaN 时新旧逐位一致 ✔（AI_tez / AI_tez2 均通过）
> - 实际影响：TotalRet 阈值偏差 -4.7520%/翻转 21 天/ΔSR -0.024；Calmar -0.6177%/6 天/**+0.0027**
>
> **落点复核（2026-11-12）**：6 处代码改动均在且为 `nan`/`nanmedian`/`nanquantile` 口径 ——
> `AI_tez/shared/fitness_return.py:50-54`、`AI_tez2/shared/fitness_return.py:50-54`、
> `AI_tez/exp12/03-a:67`、`03-b:66`、`05-a:76`、`05-b:46`、`AI_tez2/exp6/11-c:73`。
> R6 的 `quantile_06` 分支已一并改为 `np.nanquantile`（`03-a:71`、`03-b:70`）。
> ⚠️ 这 6 处目前仍是**两个实验库的工作区未提交改动**（`git status` 显示 `M`），未入库。
>
> **本文档范围在此终止。** 未纳入本轮的项各有去处：
> - **第二批 4 处 P0 残留** → `ast修复提示词03-第二批P0与声明修正.md` §2（⬜ 仍未修，2026-11-12 复核）
> - **P3 标注**（`signals/v5/expression.py:220` 补「政策锚点、勿改语义」）→ 尚未补注释（死代码，无运行时影响）
> - **P2 判口径**（`skills/ft2-factor/references/factor_search.py:88-90`）→ 维持占位不动（无运行时消费者）
> - **P2 低**（`factor/v61/engine.py:119` / `v6:118` 的 `fillna(0)`）→ 维持不动（§9.3，需单独闸门评估）
> - **§4.5 全样本 median 前视**（独立议题 A）→ 未动，待用户拍板
>
> **文档性质**：缺陷报告 + 修复规格（供 codebuddy 执行）
> **提交日期**：2026-11-12
> **修订日期**：**2026-11-12 v4**（按 `ast修复提示词02-NaN语义-勘误清单.md` 修订，见文末「修订记录」）
> **前序**：`ast修复提示词.md`（`**` 底数钳位，已由 `433bd6d` 修复）
> **取证脚本**：`AI_zeshi_null/exp6/07-a-NaN影响取证.py`（扩张口径）、
>              `AI_zeshi_null/exp6/09-a-P0真实口径重测.py`（**全样本口径 = P0 代码真实口径**）
> **缺陷等级**：**中**（不报错、不崩溃，但会让统计量系统性偏移）

---

## 0. 一句话

**求值层（AST v4）已正确保留 NaN；问题出在下游把 NaN 填成 0 之后又拿去算中位数/分位数等统计量** ——
0 被当成真实观测参与排序，把阈值永久拉偏。

**这不是 AST 求值缺陷，是"NaN 填 0"这一转换的语义缺陷。**

> **⚠️ 影响范围（详见 §9）**：本缺陷适用于**统计量经全样本/时序聚合**的路径。
> - **受影响**：1D 时序阈值（`_panel_to_signal`）
> - **不受影响**：**统计量经 `cs_rank`** 的 2D 截面路径（内核 `if not np.isnan(...)` 跳过，实测 max\|Δ\|=0.0000）
> - **另论**：2D 面板上做**全样本 `nanmean/nanstd`**（技能模板）或 `engine.fillna(0)` 的路径，见 §9 与 E2

> **⚠️ 数字口径提醒（E3）**：本文 §3.1 的 `89% / 83 天 / 32 天` 是**扩张 median(250)+shift(1)** 口径；
> **P0 待改代码用的是全样本 `np.median`**，其真实数字见 **§3.4**（`翻转 30/21 天、ΔSR -0.024`）。
> **验收请用 §3.4 的数字，勿套 §3.1。**

---

## 1. 先厘清：问题不在 AST 求值层

实测（`399317.SZ`，2015-01-05~2026-06-08，n=2775）：

```
表达式: ts_std(ts_var(AMOUNT, 60), 10) * linearreg(ts_rank(AMOUNT, 10), 10)
utils.ast.v4.eval_panel 输出: 总长 2775 | NaN 60
首个 NaN 位置 = 0   末个 = 59
```

→ **AST v4 求值层保留 NaN（仅前 60 天冷启动期），不填 0。这是正确行为。**

并且 ft2 内部已有明确纪律记载：

- `factor/v6/expression.py:68`：「1D 路径**保留 NaN**（P2-N20），不再 nan_to_num 伪装 0」
- `factor/v61/expression.py:92`：「（与 v6 逐位一致），1D 路径**保留 NaN** 不做 nan_to_num 伪装」
- `factor/v61/regression_test.py:141`：断言「输入含 NaN，面板应保留 NaN」 ← **最贴切的通用证据**
- `utils/ast/core/functions.py:1305`（`ts_zscore`）：冷启动期返回 NaN，不填充

> [勘误修正 E6-附] 原引 `core/functions.py:1728` 有误 —— 该行实为 `_SQUARE_OVERFLOW = 1.34e154`；
> 原引文实出自 `:2023`（`_feature_rsi`），且描述的是 RSI 特征而非通用求值层。已替换为上述更贴切证据。

**即：ft2 已经系统性地把"保留 NaN"确立为纪律，且已完成过同类修复。**

## 2. 问题在信号消费层：`nan_to_num(nan=0.0)`

残留的旧口径调用点（**按危害分级**）：

| 优先级 | 位置 | 代码 | 路径 | 口径 |
|---|---|---|---|---|
| **P0 必改** ✅ | `AI_tez/shared/fitness_return.py:47-49` | `nan_to_num(panel,0)` → `np.median(fv)` | 1D 时序 | **全样本 median** |
| **P0 必改** ✅ | `AI_tez2/shared/fitness_return.py:47-49` | 同上 | 1D 时序 | 全样本 median |
| **P0 必改** ✅ | `AI_tez/exp12/03-a:66-68`、`03-b:65`、`05-a:75-76`、`05-b:45` | 同上（4 处） | 1D 时序 | 全样本 median |
| **P0 必改** ✅ | `AI_tez2/exp6/11-c-historical-audit.py:72-73` | `nan_to_num(fv,0)` → `np.median(x)` | 1D 时序 | 全样本 median |
| **P0 第二批** ⬜ | `AI_tez2/exp1/02-a:75`、`exp3/01-a:84`、`exp4/03-a:69`、`AI_tez/exp13/02-a:76` | 同上（4 处） | 1D 时序 | 全样本 median |

> ✅ = 第一批已修复并验收通过（见文档头「完成状态」）；
> ⬜ = 第二批待修，详见 `ast修复提示词03-第二批P0与声明修正.md`。
| **P3 标注** | `ft2/signals/v5/expression.py:220` | `np.nan_to_num(result, nan=0.0, ...)` | **死代码** | — |
| **P2 判口径** | `ft2/skills/ft2-factor/references/factor_search.py:88-90` | `fv = np.nan_to_num(fv, nan=0.0, ...)` | 2D 因子（模板） | **全样本 nanmean/nanstd** |
| **P2 低** | `factor/v61/engine.py:119`、`factor/v6/engine.py:118` | `panel[code].reindex(...).fillna(0)` | 2D 选股 | 按单股时序 |

### 2.1 E1 更正：`signals/v5/expression.py:220` 是**死代码**，非"共享出口"

原本文把该处列为 **P1「1D 共享出口，影响所有消费者」**，**定性反了**。实测证据：

```
signals/v5/__init__.py  __all__ = ['Expression', 'stateful_signal', 'SigEngine',
                                   'register_function', 'register_variable',
                                   'unregister_function', 'unregister_variable']
                                   ← 无 _SignalFromAST，未导出

全工作区 grep 'SignalFromAST'：仅 2 处命中
  ft2/signals/v5/expression.py:L194   类定义
  ft2/factor/v6/expression.py:L38     仅一句注释（说明"有意保留作政策锚点"）
```

- `L220` 位于 `class _SignalFromAST`（`signals/v5/expression.py:194-221`）的 `evaluate()` 内
- 该类**全库 0 处 import / 调用**
- 真正在用的 `Expression.generate`（L43）与 `Expression.evaluate_panel`（L107）**均不做 `nan_to_num`**

→ **原 P1 施工 = 修改一段无人调用的代码**；"会影响 AI_zeshi 全部历史结论"是**反的**（它连一行结果都影响不到）。
**处置**：降 **P3**，仅需在注释补「政策锚点、勿改语义」。

### 2.2 E2 更正：`factor/v6/factor_search.py` **不存在**

原本文写 `ft2/factor/v6/factor_search.py:88-90`，该路径不存在。实测真实位置：

```
ft2/skills/ft2-factor/references/factor_search.py:88-90
    （FitnessSkeleton.compute，技能模板里的占位 fitness，注释「纪律1 前置消毒」）
```

**附加事实（重要）**：该占位 fitness 用的是 **`np.nanmean` / `np.nanstd` 全面板标准化**，
**既不是 `cs_rank` 也不是纯 `ts_*` 窗口**。因此 §9 的"2D 由 cs_rank 免疫"**不覆盖它** ——
若将来提升为真实 fitness，`nan→0` 会污染全样本均值/标准差。

**处置**：标 P2，注明"技能模板占位评分、不影响任何历史结论；若转正需改用 NaN 感知的 `nanmean/nanstd`"。

> [R4 修正 2026-11-12] 原此处另有「P2 补充说明：若下游是 `cs_rank`…若下游是 `ts_*`…」一段，
> 与上述精确口径重复且**不准确**（该模板实为全样本 `nanmean/nanstd`，既非 `cs_rank` 也非 `ts_*` 窗口）。
> 已删除，以本节更正内容为准。

## 3. 危害机制（已实测量化）

以上述冠军表达式为例，`AMOUNT` 量级 ≈ 1e12，面板量级 ≈ 5e20，前 60 天为 NaN。

### 3.1 【扩张口径】填 0 会被 `expanding().median()` 当成真实观测

> ⚠️ **本节为「扩张 median(250)+shift(1)」口径**（`exp6/06-a` V2/V4、`exp6/07-a`），
> **不是 P0 代码的口径**。保留作为机制说明；**验收请用 §3.4**。

```python
np.nan_to_num(panel, nan=0.0)          # 前 60 个 NaN → 0.0
pd.Series(...).expanding(250).median() # 0.0 参与中位数计算 ← 缺陷
```

实测后果（`exp6/07-a`）：

| 项 | 数值 |
|---|---|
| 阈值首次分歧 | 2016-04-13（位置 310） |
| 分歧时 V2(保留 NaN)=2.589e21 vs V4(填0)=1.880e21 | 偏差 **28%** |
| **阈值不同的天数** | **2465 / 2775 = 89%** |
| 信号分歧天数 | 83 天（其中 **32 天在回测区间内**） |
| 持仓率 | 67.9% → 70.0%（阈值被拉低 → 更易判持仓） |
| **SR** | **0.5745 → 0.5426（Δ = -0.0319）** |

**关键点**：偏差**不会随时间消失** —— 60 个 0 永久留在扩张窗口里。
2016 年占样本 19%、2024 年占 2.4%，影响递减但**永不归零**。

### 3.2 危害不限于扩张窗口

即使用全样本中位数：

```python
thr = np.median(np.nan_to_num(panel, nan=0.0))   # 60 个 0 参与 → 阈值偏低
```

同样被拉偏。**只要是"填 0 后再算顺序统计量"就有问题。**

### 3.3 为什么填 0 特别有害（而非填别的值）

- 本面板量级 ~5e20，**0 远低于任何真实值** → 排在最底部
- 顺序统计量（median / quantile / rank / percentile）对"底部堆积"极其敏感
- 若填的是 `nan_median`（中枢值），偏差会小得多 —— 但仍然是错的口径

### 3.4 【★ 全样本口径 = P0 代码真实口径】验收基准

> 由 `exp6/09-a-P0真实口径重测.py` 实测。**这是 P0 改动应使用的验收数字。**

| 表达式 | NaN数 | 阈值偏差 | 信号翻转(全期/回测内) | SR现状 | SR修复 | **ΔSR** |
|---|---|---|---|---|---|---|
| **TotalRet 冠军** | 60 | **-4.75%** | 30 / **21** | 0.8358 | 0.8118 | **-0.0240** |
| **Calmar 冠军** | 19 | -0.62% | 9 / 6 | 1.0086 | 1.0113 | **+0.0027** |

**两点必须注意**：
1. **ΔSR 符号取决于表达式**（TotalRet -0.024，Calmar **+0.003**）。
   不得笼统表述为"填 0 系统性高估 SR"——它是"随机偏移"，方向不定。
2. 原 §3.1 的 `89%/32天/ΔSR 0.03` 是扩张口径，**套到全样本代码上会失真**（偏大约 3 倍）。

### 3.5 【E4 新增】偏差随冷启动 NaN 数放大 → **排序非中性**

> 这一点比单表达式 ΔSR 更重要，请 codebuddy 特别注意。

实测（全样本 median 口径，人为设置冷启动 NaN 数）：

| 人为 NaN 数 k | 阈值偏差 | 信号翻转(全期) | 持仓率变化 |
|---|---|---|---|
| **k=0**（沿用原始 60 个 NaN；实跑 k=0/30/60 同值，因 k≤60 为 no-op） | -4.75% | 30 | -1.08% |
| 120 | **-7.36%** | 60 | -2.16% |
| 250 | **-14.45%** | 125 | -4.50% |

**含义**：填 0 造成的是**与 NaN 数量成正比的阈值偏移** →
**长回看窗口的表达式被系统性惩罚**（回看越长、冷启动 NaN 越多、偏差越大）。

⇒ **这不仅"把某条 SR 数字挪了一点"，而是可能改变搜索最终选出哪个表达式**（排序非中性）。
⇒ **因此验证方式应从"单表达式 ΔSR"升级为"同 seed 搜索级 A/B"**（修 vs 不修，看冠军与 Top-N 排名是否变化），
作为主判据。详见文末「待人工拍板」第 2 项。

---

## 4. 修复规格

### 4.1 核心原则

> **NaN 在"参与统计"之前必须保持 NaN；只在"最终输出信号"时才决定如何处置。**

`pandas` / `numpy` 的 `nanmedian` / `expanding(skipna=True)` / `nanquantile` 等**默认会跳过 NaN**，
它们**本就是为缺失值设计的正确工具**。填 0 反而制造了假观测。

### 4.2 分级处置建议

| 层 | 现状 | 建议 |
|---|---|---|
| **AST v4 求值层** | ✅ 已保留 NaN | **不动**（这是正确的） |
| **`fitness_return._panel_to_signal`**（项目侧，**P0**） | `nan_to_num(nan=0)` → `np.median` | **必改**：保留 NaN，用 `nanmedian`；仅在最后 `sig.fillna(0)` |
| **`signals/v5/expression.py:220`**（**P3**） | `nan_to_num(nan=0)` | **死代码**（见 §2.1），**只需补注释**「政策锚点、勿改语义」，**无需**按破坏性变更评估 |
| **`skills/ft2-factor/references/factor_search.py:88-90`**（**P2**） | `nan_to_num(nan=0)` | 技能模板占位 fitness，**不影响历史结论**；若转正需改 `nanmean/nanstd` |
| **`factor/v61/engine.py:119` / `v6:118`**（**P2 低**） | `panel[code].reindex(...).fillna(0)` | 仅 bottom_n / 多空 / 全排序需改；top_n 正向选股**免疫**（见 §9.3） |

### 4.3 推荐实现（项目侧 `_panel_to_signal`）

> **[R6 补充 2026-11-12] 实现核对时发现遗漏的 `quantile_06` 分支 —— 请一并修。**
> 实际代码（`AI_tez/shared/fitness_return.py:36-53`）的 `method` 支持 **`'median'` / `'mean'` / 其它(→0)** 三种，
> 但 **`AI_tez/exp12/03-a:67-70` 与 `03-b:66-69`** 另有一个 **`quantile_06`** 分支：
> ```python
> elif method == 'quantile_06':
>     thr = np.quantile(fv, 0.6)          # ← 同为顺序统计量，同样被 0 污染
> ```
> `np.quantile` 与 `np.median` 一样对"底部堆积"敏感，**必须同改为 `np.nanquantile`**。
> 这类分支若只在 `fitness_return.py` 里改而漏掉 `exp12` 两处，会出现"同名方法、两套阈值"的不一致。
>
> **施工前请先 grep 确认全部 `method ==` 分支**：
> ```bash
> grep -rn "method == '\|np.median(fv)\|np.mean(fv)\|np.quantile(fv" \
>     AI_tez/shared/fitness_return.py AI_tez2/shared/fitness_return.py \
>     AI_tez/exp12/03-a*.py AI_tez/exp12/03-b*.py \
>     AI_tez/exp12/05-a*.py AI_tez/exp12/05-b*.py \
>     AI_tez2/exp6/11-c*.py
> ```

```python
def _panel_to_signal(panel, method='median', causal=False, min_periods=60):
    """连续面板 → 布尔信号。

    [修复] 2026-11-12 不再 `nan_to_num(panel, nan=0.0)`：
      · 0 会被 nanmedian / expanding.median / nanquantile 当作**真实观测**参与排序，
        把阈值系统性拉偏；
      · 实测（全样本 median 口径，即本函数原口径）：
          TotalRet冠军 阈值偏差 -4.75%、信号翻转 30/2775（回测内 21 天）、ΔSR -0.024；
          Calmar 冠军  阈值偏差 -0.62%、信号翻转 9/2775（回测内 6 天）、ΔSR +0.003；
      · 偏差量级**随冷启动 NaN 数成正比放大**（NaN=120 → -7.4%，NaN=250 → -14.5%），
        故会**系统性惩罚长回看窗口的表达式** ⇒ 搜索排序非中性（详见 §3.5）。
    [调整] 改为：统计量用 NaN 感知版本（nanmedian / nanmean / nanquantile），
      仅在**输出信号**时把 NaN 映射为 0（= 不持仓）。
    [注意] 本修复**不改阈值口径**，默认 causal=False 仍为全样本统计量（保留原语义）。
      全样本统计量本身是前视（见 §4.5），属**独立议题，不得与本修复混提交**。
    """
    s = pd.Series(np.asarray(panel, dtype=float))     # 保留 NaN

    if method == 'median':
        if causal:
            thr = s.expanding(min_periods=min_periods).median().shift(1)
        else:
            thr = np.nanmedian(s.to_numpy())          # 原 np.median(fv)
    elif method == 'mean':
        if causal:
            thr = s.expanding(min_periods=min_periods).mean().shift(1)
        else:
            thr = np.nanmean(s.to_numpy())            # 原 np.mean(fv)
    elif method == 'quantile_06':                     # ← [R6] exp12 两处有此分支
        if causal:
            thr = s.expanding(min_periods=min_periods).quantile(0.6).shift(1)
        else:
            thr = np.nanquantile(s.to_numpy(), 0.6)   # 原 np.quantile(fv, 0.6)
    else:
        thr = 0.0                                     # 原语义：非以上方法 → 阈值 0

    sig = (s > thr).astype(float)
    return sig.fillna(0.0).to_numpy()                 # NaN → 不持仓（仅在最后）
```

### 4.4 关于 `shift(1)` 的正确理解（重要，避免过度修正）

实测对比（`exp6/06-a`，**扩张口径**）：

| 口径 | SR | 信号分歧 |
|---|---|---|
| V1 扩张中位数·**含当日** | 0.5745 | — |
| V2 扩张中位数·**shift(1)** | 0.5745 | **0 / 1556 天** |

**逐日信号完全一致，一天都没差。** 数学原因：加入一个点使中位数移动量级 ~O(1/n)，
n=250 时仅约 0.004 分位，几乎不可能跨过判定边界。

**所以 `shift(1)` 的价值不在"提高/降低 SR"，而在"可执行性定义"**：

- 若 `fv[t]` 依赖当日收盘价（15:00 才确定），则**含当日**的阈值在 14:55 是事后值
- `shift(1)` 后只用 `median(fv[0..t-1])` → 14:55 **确定可知**

→ **应当加 `shift(1)`，但必须如实写成"可执行性规范"，不得宣称"它修正了多少 SR"。**
本次实测该值就是 0.0000，若写成"修复前视提升 X"就是虚假陈述。

> ⚠️ **口径提醒（E5）**：上述 0.5745/0/1556 是**扩张口径**的实验结果，
> **不能**用来论证"P0 代码（全样本 median）的前视也无所谓"。两者不是同一把尺子。

### 4.5 【E5 新增】本修复**不解决**全样本 median 的前视（独立议题）

`_panel_to_signal` 现状 `thr = np.median(fv)` 是**全样本统计量，含未来数据**
（`exp6/06-a` 自己把它标为 **V0「现状（真前视）」**，实测 **SR 0.8358 → 0.5745，ΔSR -0.2613**）。

> **分解（勿混淆两个分量）**：
> | 环节 | 口径 | SR | 分量 |
> |---|---|---|---|
> | 现状（含 NaN→0 缺陷） | 全样本 median + `nan_to_num` | 0.8358 | — |
> | **仅修 NaN** | 全样本 median + `nanmedian` | 0.8118 | **NaN 分量 = -0.024** |
> | **再改因果** | 扩张 median + NaN 保留 | 0.5745 | **纯前视 = -0.237** |
>
> ⇒ 合起来 -0.2613，但其中只有 **-0.024 属本提示词范围**；**纯前视 -0.237 是独立议题**。
> **前视约为 NaN 影响的 10 倍** —— 历史 ~0.8 的 SR 结论"偏乐观"的主因是前视，不是 NaN。

**§4.3 的最小修复（`np.nanmedian` + `causal=False`）保留了这一前视。** 这是有意的：

| 议题 | 内容 | 可否混提交 |
|---|---|---|
| **本提示词范围** | NaN 填 0 污染顺序统计量 | — |
| **独立议题 A** | 全样本 median → 因果（扩张）阈值 | ❌ **不可混提交** |
| **独立议题 B** | 扩张阈值是否加 `shift(1)` | ❌ 可执行性规范，ΔSR=0 |

**处置**：本提示词只修 NaN；**全样本前视是否改因果，需单独量化代价后由用户拍板**
（见文末「待人工拍板」第 3 项）。**若把两件事混在一个 commit 里，将无法归因。**

---

## 5. 兼容性闸门（按仓库 `AGENTS.md` 要求逐条自查）

| # | 自查项 | 结论 / 待办 |
|---|---|---|
| ① | grep 全库调用点 | **已执行**。P0 共 6 处（项目侧，全样本 median 口径）；P3 死代码 1 处（0 引用）；P2 低 2 处 |
| ② | 是否影响回测结果可比性 | **会**。凡经 `nan_to_num` 后再算顺序统计量的历史 SR 都需重估（P0 6 处） |
| ③ | 失败形态：明确报错 or 静默算错 | 现状 = **静默偏移**（阈值被拉偏但不报错）；且**排序非中性**（§3.5） |
| ④ | 回退成本 | **低** —— P0 全部在项目侧，单函数改动，不涉 ft2 核心 |

**需显式列出需用户自查的外部调用（P0，6 处）**：
- `AI_tez/shared/fitness_return.py:47-49`
- `AI_tez2/shared/fitness_return.py:47-49`
- `AI_tez/exp12/03-a:66-68`、`03-b:65`、`05-a:75-76`、`05-b:45`
- `AI_tez2/exp6/11-c-historical-audit.py:72-73`

**不需要自查的**：
- `signals/v5/expression.py:220`（死代码，0 引用，§2.1）
- `skills/ft2-factor/references/factor_search.py`（技能模板，无运行时消费者）

---

## 6. 回归用例（必须新增）

### 6.1 核心判据：NaN 不得改变其他日的统计量

```python
def test_nan_does_not_pollute_threshold():
    """[新增] 2026-11-12 回归：冷启动 NaN 不得污染阈值

    缺陷本质：把 NaN 填 0 后，0 被 expanding/median 当成真实观测，永久拉偏阈值。
    """
    n = 500
    base = np.full(n, 100.0)
    base[:60] = np.nan                      # 冷启动 60 天
    base[60:] = np.linspace(1.0, 400.0, n - 60)

    # 正确：保留 NaN（skipna 自动跳过）
    s_ok = pd.Series(base)
    thr_ok = s_ok.expanding(250).median().shift(1)

    # 缺陷：填 0 后 0 参与统计
    s_bad = pd.Series(np.nan_to_num(base, nan=0.0))
    thr_bad = s_bad.expanding(250).median().shift(1)

    # 判据：填 0 应显著改变阈值（证明缺陷存在），且修复版不受污染
    valid = np.isfinite(thr_ok) & np.isfinite(thr_bad)
    assert valid.sum() > 100
    assert np.abs(thr_ok[valid] - thr_bad[valid]).max() > 1.0, \
        '本用例用于锁定缺陷：若填0与不填0已无差异，说明缺陷已修，可删此断言'
    # 修复版阈值在第 250 天后不应受前 60 天 NaN 影响
    # （用"把前60天去掉后重算"的阈值对比验证）
    s_ref = pd.Series(base[60:])
    thr_ref = s_ref.expanding(190).median().shift(1)
    tail_ok = thr_ok.iloc[60 + 190:].to_numpy()
    tail_ref = thr_ref.iloc[190:].to_numpy()
    m = min(len(tail_ok), len(tail_ref))
    assert np.allclose(tail_ok[:m], tail_ref[:m], rtol=1e-12, equal_nan=True), \
        '保留 NaN 版本：去掉冷启动段后阈值应当等价'


def test_nan_maps_to_no_position_only_at_output():
    """[新增] 2026-11-12 回归：NaN 只应在最终信号处映射为 0（不持仓）"""
    panel = np.array([np.nan] * 5 + [1.0, 2.0, 3.0, 4.0, 5.0])
    sig = _panel_to_signal(panel)        # 修复版实现
    assert sig[:5].sum() == 0.0, 'NaN 段应映射为不持仓'
    assert np.all(np.isin(sig, [0.0, 1.0])), '信号应为布尔'
```

### 6.2 数值等价回归（防修复引入新偏差）

```python
def test_panel_to_signal_matches_manual_nanmedian():
    """无 NaN 时，修复版应与原版逐位一致"""
    rng = np.random.RandomState(0)
    panel = rng.randn(300)
    old = (panel > np.median(panel)).astype(float)
    new = _panel_to_signal(panel)         # 修复版
    assert np.array_equal(old, new), '无 NaN 时新旧实现必须逐位一致'
```

---

## 7. 验证步骤

```bash
# 1. P0 真实口径重测（验收基准，全样本 median 口径）
python D:\01-Doc\Quant\AI_zeshi_null\exp6\09-a-P0真实口径重测.py

# 2. 复核取证脚本（扩张口径，仅作机制说明）
python D:\01-Doc\Quant\AI_zeshi_null\exp6\07-a-NaN影响取证.py

# 3. 阈值口径解剖（含 V0/V1/V2/V3/V4 五档）
python D:\01-Doc\Quant\AI_zeshi_null\exp6\06-a-阈值口径解剖.py

# 4. 项目侧单测（若已改 fitness_return）
python -m pytest <项目>/shared/test_fitness.py -q
```

**验收判据（★ 按 §3.4 全样本口径 = P0 代码真实口径）**：

| 判据 | 修复前 | 期望 |
|---|---|---|
| **TotalRet 阈值相对偏差** | **-4.75%** | **≈0** |
| **TotalRet 信号翻转（回测区间内）** | **21 天** | **0** |
| **Calmar 阈值相对偏差** | -0.62% | ≈0 |
| **Calmar 信号翻转（回测区间内）** | 6 天 | 0 |
| 无 NaN 时新旧实现 | — | **逐位一致** |
| 冷启动 NaN 数放大后偏差（§3.5） | -4.75%→-14.45% | **不随 NaN 数变化** |

> ⚠️ **不要用 §3.1 的「2465→0 / 32 天→0」作为验收标准** —— 那是扩张口径的数字，
> P0 代码是全样本口径，套错标尺会误判"修复无效"。

---

## 8. 给 codebuddy 的三点提醒

1. **修改范围已收窄，比原文档小得多**。
   - **只改 P0 的 6 处**（全在项目侧 `shared/fitness_return.py` 与 `exp12`/`exp6-11-c` 脚本），
     回退成本极低，不涉 ft2 核心。
   - **`signals/v5/expression.py:220` 是死代码**（0 引用、未导出），**不要按破坏性变更评估**，
     最多补一句注释。
   - **`factor_search.py` 在 `skills/` 下**（不是 `factor/v6/`），是技能模板占位评分，无运行时消费者。

2. **不要过度宣称**。本次调查确认了三件事，请在提交信息里如实区分：
   - 「NaN 填 0 污染顺序统计量」→ **真缺陷**，但影响**因表达式而异**：
     TotalRet **ΔSR -0.024**、Calmar **ΔSR +0.003**。**不是**系统性高估，是随机偏移。
   - 「不 shift(1)」→ 实测 **ΔSR 0.0000**（0/1556 天信号差异），属**可执行性规范**，不是收益修正。
   - 「全样本 median 前视」→ 实测 **ΔSR -0.26**（远大于 NaN 影响），但**不在本提示词范围**（§4.5）。

   把第二项写成"修复前视提升收益"、或把第三项混进本次提交，都是错误的。

3. **排序非中性才是本缺陷的主要危害**（§3.5）。
   阈值偏差随冷启动 NaN 数成正比放大（-4.75% → -14.45%），
   意味着**长回看窗口的表达式被系统性惩罚** ⇒ 可能改变 GP/MCTS 最终选出哪个表达式。
   建议评估时补一轮「同 seed 修 vs 不修」的搜索级 A/B（见文末「待人工拍板」第 2 项）。

---

## 9. 【影响范围界定】本缺陷不适用于 2D 横截面因子面板

> **⚠️ 这一节请务必先读，避免把因子侧也当成紧急缺陷去改。**
> 取证脚本：`AI_zeshi_null/exp6/08-a-因子面板NaN影响.py`

### 9.1 两条路径的 NaN 语义在架构上不同

| | 择时（1D 时序） | 因子（2D 横截面） |
|---|---|---|
| 聚合方向 | **沿时间轴**（`expanding` / `median`） | **沿横截面**（`cs_rank` 每行独立） |
| NaN 填 0 后 | 0 成为**真实观测**参与排序 → 阈值被拉偏 | `cs_rank` 内核 `if not np.isnan(...)` **显式跳过**，NaN 根本不进排序 |
| 危害 | ✅ **真缺陷**（全样本口径实测 ΔSR -0.024 / +0.003，见 §3.4） | ❌ **统计量经 `cs_rank` 时不受影响**（实测 max\|Δ\| = 0.0000） |

> **[E6 措辞收窄]** "2D 不受影响"的**前提是统计量确实经由 `cs_rank`**。
> 任何在 2D 面板上做**全样本/时序统计**的路径**不在豁免范畴**：
> - `skills/ft2-factor/references/factor_search.py` 的 `nanmean/nanstd`（见 §2.2 / E2）
> - `factor/v61|v6/engine.py` 的 `fillna(0)`（见 §9.3，属另一类问题）
>
> 不要把"2D 免疫"当成"因子侧全部无需关注"。

`utils/ast/core/functions.py::_cs_rank_core` 的实现证据：

```python
for i in prange(n_days):
    cnt = 0
    for j in range(n_stocks):
        if not np.isnan(panel[i, j]):     # ← NaN 被跳过，不收集
            vals[cnt] = panel[i, j]
            cnt += 1
    if cnt == 0:                          # ← 全 NaN 行
        continue                          #    整行保持 NaN
```

### 9.2 实测：框架排名与"填 0 再排名"的对照

面板 2775 天 × 7 只，`cs_rank(ts_roc(CLOSE, 20))`：

| 项 | 值 |
|---|---|
| 原始面板 NaN 数 | 140 |
| 两者都有效的格 | 19285 |
| **框架排名 vs 填0排名，差异** | **max = 0.0000** |
| 仅框架有效（不存在） | 0 |
| 仅"填0"有效（凭空产生） | **140**，排名均值 0.1429，100% 落在 < 0.2 |

→ **框架排名完全正确**；填 0 会为 140 个缺失格凭空制造"最差排名"。

### 9.3 唯一需注意的因子侧风险点（低优先级）

`ft2/factor/v61/engine.py:119`（及 `factor/v6/engine.py:118`）：

```python
df['_rank'] = panel[code].reindex(df.index).fillna(0).values
```

语义：按**单只股票**取时间序列，缺失格填 0。因 `cs_rank` 输出域为 `(0, 1]`，
`0` 比任何真实排名都小 → 该股被判为"截面最差"。

**实测影响取决于用法**：

| 场景 | 是否受影响 |
|---|---|
| **top_n 正向选股（`top_n=3`）** | **0 / 2755 天，完全无影响** ✅ |
| `bottom_n` 反向选股 | ❌ 会把"未知"错选成"最差" |
| 多空组合（空头端） | ❌ 空头端误选缺失值 |
| 全排序 / 加权 | ❌ 权重被 0 拉偏 |

原因：0 是最小值，**永远排不进 top_n**，正向选股天然免疫。
当前工作区主力用法（AI_yinzi / AI_tez / AI_tez2 的 `FacEngine.backtest(top_n=...)`）都是正向选股，
故该问题长期未暴露。

**建议**（低优先级，仅在反向/多空场景需要）：

```python
# 语义应为"无因子值 → 不参与选股"，而非"排名最差"
df['_rank'] = panel[code].reindex(df.index)      # 保持 NaN
# 下游选股处显式过滤 NaN，或填 -np.inf（明确不进 top_n）
```

⚠️ **但不要顺手改**：改它会改变所有 `FacEngine` 消费者的历史结果（含 AI_yinzi 全部轮动结论），
必须按 §5 兼容性闸门单独评估、单独提交。

### 9.4 修复优先级（结论，已按勘误校正）

| 优先级 | 项 | 位置 | 理由 |
|---|---|---|---|
| **P0 必改** ✅ | 择时侧阈值 NaN 污染 | `AI_tez*/shared/fitness_return.py:47-49` 等 **6 处**（**全样本 median 口径**） | 实测阈值偏差 -4.75%/-0.62%，回测内翻转 21/6 天 —— **已完成并验收通过** |
| **P2 判口径** | 技能模板占位 fitness | `skills/ft2-factor/references/factor_search.py:88-90` | 全样本 `nanmean/nanstd` 口径；无运行时消费者，非紧急 |
| **P2 低** | 因子侧 `engine.py` 的 `fillna(0)` | `factor/v61:119`、`factor/v6:118` | top_n 正向选股 0/2755 天无影响；仅反向/多空需改 |
| **P3 标注** | ~~P1~~ `signals/v5/expression.py:220` | 死代码（0 引用、未导出） | 补一句"政策锚点、勿改语义"即可 |
| **另议** | 全样本 median 前视（V0） | `_panel_to_signal` | 与 NaN 正交（§4.5），单独量化后由用户拍板 |

**⇒ 请勿把 §9.3 与技能模板当作紧急项；本提示词的修复重点仍是 §4.3 的 1D 时序阈值。**
**⇒ 但也请勿把 §2.1 的死代码当"影响所有消费者"去评估——它连一行结果都影响不到。**

---

## 10. 待人工拍板 / 未决（勘误 §5 转记）

| # | 议题 | 说明 | 建议 |
|---|---|---|---|
| 1 | **口径统一** | 是否按全样本口径把 `_panel_to_signal` 的真实 ΔSR 与信号翻转重跑，替换 §3/§7 的扩张口径数字？ | **已做**（§3.4，由 `exp6/09-a` 产出）。后续以 §3.4 为验收基准 |
| 2 | **搜索级 A/B** | 是否补一轮「同 seed、修 vs 不修」的搜索对照，确认冠军/Top-N 排名是否变化？ | **推荐做**。§3.5 证明排序非中性，这比单表达式 ΔSR 更能决定历史结论要不要重算 |
| 3 | **前视范围** | 全样本 median 前视（ΔSR -0.26）是否纳入本次，还是另立议题？ | 建议**另立议题**。它与 NaN 正交，混提交会导致无法归因 |
| 4 | **历史结论** | 6 处 P0 改动会改变历史 SR 可比性（§5 ②） | 若相关探索已封存→加注即可；若仍需引用→按新口径重算受影响表达式 |

---

## 修订记录

**v4 · 2026-11-12** —— 施工前最终核对，补 **R6**：

| 编号 | 瑕疵 | 修订 |
|---|---|---|
| **R6** | §4.3 参考实现遗漏 `quantile_06` 分支 | `exp12/03-a:67-70`、`03-b:66-69` 有 `elif method == 'quantile_06': thr = np.quantile(fv, 0.6)` —— 同为顺序统计量、同被 0 污染。已在 §4.3 补该分支（→ `np.nanquantile`）并加 grep 核对命令 |

> **施工提示**：`fitness_return.py` 的 `method` 只有 `median`/`mean`/其它→0，
> 但 `exp12` 两处脚本**另有 `quantile_06`**。若只改前者会漏改，造成"同名方法两套阈值"。

**v3 · 2026-11-12** —— 按勘误清单 §6「v2 复核记录」修 R1–R5（均经本侧独立复核属实）：

| 编号 | 瑕疵 | 修订 |
|---|---|---|
| **R1** | 文末附表"SR 差约 0.03"是扩张口径旧数 | 改为「全样本口径实测 ΔSR：TotalRet -0.024、Calmar +0.003，方向随表达式变」 |
| **R2** | 附表"2D 由 cs_rank skipna 免疫"未带 §9.1 收窄前提 | 改为「2D 中**统计量经 `cs_rank`** 的路径免疫；模板 `nanmean`/`engine.fillna(0)` 另论」 |
| **R3** | §4.5 的 -0.2613 混了两个分量 | 加分解表：**NaN 分量 -0.024** + **纯前视 -0.237**；并注明前视约为 NaN 的 10 倍 |
| **R4** | §2 末「P2 补充说明」与 §2.2 精确口径不一致 | 删除该段，留修正说明指回 §2.2 |
| **R5** | §3.5 表首行"0（原始 60）"易误读 | 改为「k=0（沿用原始 60 个 NaN；实跑 k=0/30/60 同值，因 k≤60 为 no-op）」 |

> 独立复核：本侧已重跑 `exp6/09-a`，§3.4/§3.5 全部数字**逐位复现**
> （-4.7520% / 30·21 / ΔSR -0.0240；Calmar -0.6177% / 9·6 / +0.0027；E4 三档逐值一致），
> R3 的 -0.2373 亦经独立验算吻合。**勘误复核可信。**

**v2 · 2026-11-12** —— 按 `ast修复提示词02-NaN语义-勘误清单.md` 修订（逐条已复核属实）：

| 编号 | 勘误项 | 修订内容 |
|---|---|---|
| **E1** | `signals/v5/expression.py:220` 是死代码 | §2 表 P1→**P3**；新增 §2.1 附 grep 证据；§8 提醒同步 |
| **E2** | `factor/v6/factor_search.py` 不存在 | §2 路径改为 `skills/ft2-factor/references/factor_search.py:88-90`；标注全样本 `nanmean/nanstd` 口径，§9.1 不再是其豁免依据 |
| **E3** | 口径错配（扩张 vs 全样本） | 新增 **§3.4**（全样本口径验收基准）；§3.1 加口径警示；§7 验收判据全部改用 §3.4 数字 |
| **E4** | 遗漏"排序非中性" | 新增 **§3.5**（偏差随 NaN 数放大实测表）；§8 第 3 点；§10 第 2 项 |
| **E5** | 遗漏"全样本 median 本身是前视" | 新增 **§4.5**；§4.3 docstring 补注；§4.4 加口径提醒 |
| **E6** | "2D 完全免疫"措辞过宽 | §9.1 加收窄说明（仅在统计量经 `cs_rank` 时成立） |
| E6-附 | `functions.py:1728` 引文行号错误 | §1 证据改为 `factor/v61/regression_test.py:141` 与 `core/functions.py:1305` |

**v1 · 2026-11-12** —— 初版（含 §9 影响范围界定）。

---

## 附：本缺陷与 `#1 幂运算钳位` 的关系

| | 缺陷 #1 | 缺陷 #2 |
|---|---|---|
| 位置 | AST 求值层（`**` 实现） | 信号消费层（`nan_to_num` 后算统计量） |
| 性质 | 数值钳位导致静默退化 | 缺失值被当真实观测 |
| 影响量级 | 面板**完全退化**（uniq=1，SR 差 0.28+） | 阈值偏移（**全样本口径实测 ΔSR**：TotalRet **-0.024**、Calmar **+0.003**，方向随表达式变；见 §3.4） |
| 作用路径 | **1D 与 2D 均受影响** | **仅 1D 时序**（2D 中**统计量经 `cs_rank`** 的路径免疫；模板 `nanmean` / `engine.fillna(0)` 另论，见 §9.1） |
| 状态 | ✅ 已修（`433bd6d`） | **✅ P0 已修（6 处，验收通过）；⬜ 第二批 4 处残留另见提示词03** |

两者**独立**，修好 #1 不会自动修好 #2 —— `exp6/06-a` 的 V2/V4 对比正是在 #1 已修的前提下测出来的。
