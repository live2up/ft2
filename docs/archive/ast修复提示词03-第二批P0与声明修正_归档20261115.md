# AST 修复提示词 #3 —— 第二批 P0 + `nan_policy` 声明修正 + 第一批验收状态

> ## ✅ END —— 全部完成（2026-11-13 三轮复验 + 收尾卫生已清）
>
> **§2 的 8 处已全部改造完成**（`nan_aware` 开关，默认 `False`）；§3 已撤销、§4 无需施工；
> **§1.4 闭环已收**；**§8 的 4 项审核待办已全部处理并复验通过**（见 §9.1）。
>
> **§9.2 的阻塞已解除并实测复验**（§9.5）：`build_engine` 默认值**回滚为 `v52`**
> （未显式传参 → **明确 ValueError**，不再静默换引擎）；4 个历史脚本**显式切 `v53`**
> 且 tag 改 `gpv53`，历史 `gpv52` 产物**保留作对照**（`exp4/01-a` 仍读它，文件仍在）。
>
> **§9.3 收尾卫生已清**：`requirements.txt` 独立提交（`defae3f`，Python 3.15 适配，未混入 AST 线）；
> `.arts/` 入 `.gitignore`（IDE 私有空配置）。
>
> > **本批无遗留项。** 三仓库（`ft2` / `AI_tez` / `AI_tez2` / `AI_zeshi_null`）工作区均已干净。
>
> | 审核项（§8） | 状态（第二轮复验） |
> |---|---|
> | §8.2 `mem_check` 旧卡误匹配漏报 | ✅ **已修并复验有效**（反向受控测试：旧=误报、新=正确报缺失） |
> | §8.3 缺本轮过程卡 | ✅ **已补**（`--date 2026-11-12` 两库 FAIL 0 / WARN 0） |
> | §8.4 `nan_aware=True` 从未真实执行 | ✅ **已量化** —— `exp6/13-a`：SR 1.1523→1.0837（**ΔSR -0.0686**，翻转 88 天） |
> | §8.5 探针在 `ft2/tmp` 不可复现 | ✅ **已转正并入库**（`exp6/12-a`，实跑 8 处全 PASS） |
> | §8.6 结论层滞后 WARN | ✅ **已补** —— AI_tez2 结论层加 2026-11-12 口径注记 |
> | **§8 未列的第 5 缺陷**：`AI_tez2/shared` 整包不可导入 | ✅ **已修**（`355ae56`，v52 import → v53）<br>⚠️ **但引入 §9.2 的静默语义变更** |
> | **§9.2** `build_engine` 默认 v52→v53 静默切换 | ✅ **已修并实测复验通过**（§9.5）：默认回滚 v52（不传即明确 ValueError）+ 4 脚本显式 v53 + tag 改 gpv53 + 对照链未断 |
> | **§9.3** `ft2` 的 `requirements.txt` 未提交 / `.arts/` 未忽略 | ✅ **已收尾** —— `requirements.txt` 独立提交 `defae3f`；`.arts/` 入 `.gitignore`（见 §9.3） |
>
> > 代码层面（8 处 `nan_aware` 实现）已通过**独立审核 4 项判据全 PASS**（§8.1），未改任何实现语义。
> > 阻塞项不在 §2 代码，而在处理 `shared` 时**顺带的默认值变更**。

> | 章节 | 2026-11-12 施工前 | 施工后实测 | 结论 |
> |---|---|---|---|
> | §2 ① `AI_tez2/exp1/02-a` | 旧代码 | ✅ `backtest_panel(..., nan_aware=False)` | **已改** |
> | §2 ② `AI_tez2/exp3/01-a` | 旧代码 | ✅ `signal_of(..., nan_aware=False)` | **已改** |
> | §2 ③ `AI_tez2/exp4/03-a` | 旧代码 | ✅ 同上（两处逐字同步） | **已改** |
> | §2 ④ `AI_tez/exp13/02-a` | 旧代码 | ✅ `ICFitness(..., nan_aware=False)` | **已改** |
> | §2 补 4 处（exp5/02-a·02-b、exp14/01-a·03-a） | 旧代码 | ✅ 全部加开关 | **已改** |
> | §3 `linearreg`/`tsf` → `poison` | 撤销 | `segment` 保持不变 | ❌ **零改动（正确）** |
> | §4 回归白名单 | 无需施工 | v4 回归 `58 passed` | ✅ **零改动** |
> | §1.4 闭环 | 未 commit / mem_check FAIL | 三仓库已提交；`mem_check` **FAIL 0** | ✅ **已收** |
>
> ### 施工记录（2026-11-12）
>
> | 项 | 结果 |
> |---|---|
> | 落点 | `AI_tez2` 5 处（exp1/02-a、exp3/01-a、exp4/03-a、exp5/02-a、exp5/02-b）+ `AI_tez` 3 处（exp13/02-a、exp14/01-a、exp14/03-a） |
> | 开关口径 | `nan_aware: bool = False`；**False 分支逐字保留旧代码**，True 分支走 `isfinite` 掩码（NaN 与 ±inf 一并排除） |
> | 调用点 | **一个都没改** ⇒ 现有流程默认走旧口径，历史冠军 fitness 可复现 |
> | 硬验证 | 从 `git HEAD` 提取改造前函数/类，同输入对比：5 处 `ICFitness` 与 `backtest_panel` 信号、`signal_of` 两档 shift **全部逐位一致 ✔**；`nan_aware=True` 全部产生差异 |
> | 量化 | ④/补5/补6（IC 族）：`abs(IC)` 0.1906→0.1135、0.0125→0.0011；①：持仓率 0.5776→0.5172；②③：持仓率 0.5000→0.4115 |
> | 提交 | `AI_tez2 b90ef32` · `AI_tez fe617fb`（第一批闭环另为 `bc0bcb5`/`d6ac7c0`/`6e86c6f`/`15d79f5`） |
> | 过程卡 | ✅ **8/8 均有当日新卡**（AI_tez2 5 + AI_tez 3）；`mem_check` 在修复后的判定下 **FAIL 0** |
> | 真实口径量化 | ✅ `exp6/13-a`：`ts_kurt(OPEN,60)` SR 1.1523→1.0837（**ΔSR -0.0686**）、Calmar 1.2145→1.1637、翻转 88 天 |
>
> ### §6.1 四条 END 判据：全部达成
>
> ① 8 处改造 + 默认 `False` ✅ · ② 旧口径逐位可复现 ✅（`12-a` 全 PASS）
> · ③ 新口径影响量化 ✅（`13-a` 报 ΔSR/ΔCalmar；IC 族报 ΔIC）· ④ 闭环四步 ✅（卡 8/8 + commit + FAIL 0）
>
> ---
>
> ### §3 复核（本文档前提被推翻）
>
> 环境：Python 3.14.7 / **talib 0.7.1** / numpy 2.5.2。中部缺口（idx=200, n=400）：
>
> ```
> talib.LINEARREG period=10  first_recover=210  tail_valid=0.950   （应 = 210）
> talib.LINEARREG period=20  first_recover=220  tail_valid=0.900   （应 = 220）
> talib.TSF        period=10/20  与 LINEARREG 完全一致
> ft2 linearreg / tsf → 与 talib 逐位一致（ft2 仅透传）
> ft2 var / wma / trima / stddev（同为 segment）→ 恢复位置完全相同
> ```
>
> 缺口位置扫描（per=20）：`gap=100→120`、`200→220`、`300→320`、`350→370`、`370→390`；
> `gap=380` 需第 400 根才恢复（序列只到 399）—— 这是**满窗重建的正常约束**，不是「永不恢复」。
> 10 个 seed 中部缺口全部恢复，偏移恒为 0。
>
> ⇒ §3.1 的「period=20 永不恢复 / period=10 恢复在 329」应是把**缺口靠近末尾**
> （缺口后不足 period 根数据）误读成 talib 黑盒。
>
> ### §3 二次复核（2026-11-12 23:06，同环境复测 → **结论从「暂缓」升级为「撤销」**）
>
> 上文只测了 `gap=200` 单点，本次补测**缺口位置扫描**与**尾部缺口**两种形态以定位原文档误读的确切成因：
>
> ```
> gap=150/200/300 × per=10/20  →  first_recover 恒 = gap + period
>                                （gap=200,per=20 → 220；gap=200,per=10 → 210）
> gap=395（尾部缺口，缺口后 < period 根）  →  缺口后有效值 = 0   ← 原文档的「永不恢复」实测来源
> ft2 linearreg / tsf 全程与 talib 逐位一致（ft2 仅透传，自身无缺陷）
> ```
>
> **判定**：
> 1. `nan_policy='segment'` 是**正确声明**，§3.2 的 `segment → poison` 改动**会主动把对的说成错的**，
>    且会污染 `data_checks` 的缺失诊断（把"缺口后 period 根即恢复"错标为永久毒）。
> 2. 原文档「period=10 恢复在 329」只能由尾部缺口复现（`395 + 10 = 405 > 399`）。
> 3. ⇒ **§3 整章撤销，不执行任何代码改动**；§3.1 的三层验证结论（**AST v4 引擎无缺陷**）**仍然成立且已二次确认**。
>
> ### §3 三重独立证据（第三条是决定性的：全原语普查）
>
> 前两条是**定点复测**（只看 `linearreg`/`tsf`）；第三条是**社区已有的全量普查脚本**，
> 与本次独立无关联，结论完全一致：
>
> ```bash
> python AI_yinzi/tech01/15-a-nan_policy一致性核查.py
> ```
>
> ```
> 共核查 95 个已声明原语；与声明**不符** 0 个     ← 全部与声明一致 ✓
>
> 声明              个数     min      中位       max
> poison           6      0.00    0.00    0.00
> segment         11      1.00    1.00    1.00    ← linearreg / tsf 在这一档
> skip            45      1.00    1.00    1.00
> recursive        3      1.00    1.00    1.00
> elementwise     24      1.00    1.00    1.00
> ```
>
> （该脚本在 1698 天面板的 **第 700 根**注入 1 个 NaN，取尾部 40% 有效比例，
> 期望值：`poison≈0` / `segment·skip·recursive·elementwise≈1`。）
>
> ⇒ **95 条声明 0 条不符**，且 `segment` 档 11 条**尾部有效全为 1.00**。
> 若把 `linearreg`/`tsf` 改成 `poison`，就会在这个普查里变成**唯一两条"声明 poison 但实际恢复"的假声明** ——
> 这是该改动最直接的害处，比"诊断错"更严重：它会**破坏这张表的可信度**。

>
> ### 附：§3 顺带发现的 off-by-one —— ⚠️ **该建议本身是错的，已撤回**
>
> 上文原写「`declarations.py:111` 的『缺口后留 period−1 根』应改为『留 period 根』」。
> **23:06 复核推翻该建议**：口径的歧义在「**留 N 根**」是否**计入缺口那一根本身**。
>
> ```
> gap=200, per=20 → first_recover = 220
>   含缺口的连续 NaN 根数        = 220 - 200 = 20 = period
>   缺口之后的 NaN 根数（不含缺口）= 220 - 200 - 1 = 19 = period − 1
> ```
>
> 原注释写「缺口后留 period−1 根」，取的正是**「缺口之后、除缺口自身以外」**这一读法 ⇒ **原注释正确**。
> §3.1 的「应 209」错在把「留 N 根」按「含缺口」读，再套到「不含缺口」的计数上，两读法混用。
> ⇒ **不要改这条注释**；若嫌歧义，唯一可接受的做法是把措辞写成
> 「缺口后留 **period−1** 根（连缺口本身共 **period** 根 NaN）」——**只补歧义、不改数字**。
> 该建议**不属本批范围**，本次不施工。
>
> ### 附：§2「4 处」实际 8 处（同类残留漏列，2026-11-12 全库扫描确认无第 9 处）
>
> 同样 `nan_to_num → mean/std → z-score` 模式、同样服务于搜索期打分：
> - `AI_tez2/exp5/02-a-单变量空间v53-IC.py:71`
> - `AI_tez2/exp5/02-b-单变量空间v53-IC-大预算.py:66`
> - `AI_tez/exp14/01-a-v52与v52b真实链路一致性验证.py:110`
> - `AI_tez/exp14/03-a-v52b与v53真实链路对照.py:98`
>
> 另：§2.2 ④ 给的修法用 `nanmean`/`nanstd` 对 ±inf **不感知**（原代码靠 `posinf=0`
> 兜住），保留 NaN 的同时应把 ±inf 一并置 NaN，否则 `inf` 会污染 sigma。
>
> ---
>
> **文档性质**：缺陷报告 + 修复规格（供 codebuddy 执行）
> **提交日期**：2026-11-12
> **前序**：
> - `ast修复提示词.md` —— 缺陷 #1 `**` 底数钳位 → ✅ **已修复（`433bd6d`）**
> - `ast修复提示词02-NaN语义.md` v4 —— 缺陷 #2 NaN 语义 → ✅ **第一批 P0 已修复并验收通过**
> **本文档范围**（**2026-11-12 23:06 修订后**）：
> ① **第二批 P0 —— 8 处同类残留（唯一实质待办）**
> ② ~~`nan_policy` 声明修正（2 处）~~ → ❌ **整章撤销**
> ③ ~~回归测试白名单~~ → ✅ **实测无需施工**
> ④ **新增**：第一批闭环缺口补记（§1.4）+ 全库残留扫描基线（§2.5）
> **取证脚本**：`AI_zeshi_null/exp6/10-a-P0修复验收.py`（验收）
>              `AI_zeshi_null/exp6/09-a-P0真实口径重测.py`（量化）
>              `AI_zeshi_null/exp6/11-a-NaN残留全库扫描.py`（**新增**：§2 全库残留机械扫描）

---

## 0. 状态总览

| 批次 | 内容 | 状态 |
|---|---|---|
| 缺陷 #1 | `**` 底数钳位（AST 求值层） | ✅ **已完成** `433bd6d`（详见 `ast修复提示词.md` 的 END 块） |
| 缺陷 #2 第一批 | 7 处 `nan_to_num` + 统计量（AI_tez/exp12、AI_tez2/exp6-11-c） | ✅ **代码已完成 + 验收通过 + 闭环已收**（§1.2）<br>三仓库已 commit；`mem_check` FAIL 0（§1.4） |
| 缺陷 #2 第二批 | **8 处**同类残留（主清单 4 + 补列 4） | ✅ **完成度 8/8**（`nan_aware` 开关，默认 `False`；False 分支逐位一致，见文首施工记录）<br>⚠️ 仅 ②③ 的 ΔSR 未量化 |
| 声明修正 | `linearreg` / `tsf` 的 `nan_policy` | ❌ **整章撤销** —— 实测 `segment` 正确，原判据由**尾部缺口**误读而来（§3 二次复核） |
| 回归白名单 | `test_all_primitives_no_permanent_poison` 误报 | ✅ **无需施工** —— 实测本来就全绿（`58 passed`），非文档所称 1 failed |

> **⚠️ 重要结论：AST v4 引擎本身无缺陷，不要改 v4 求值/编译内核。**
> 依据见 §3.1（三层验证），**2026-11-12 23:06 二次实测再次确认**。

> **📌 本批施工已完成**：§2 的 8 处全部加 `nan_aware`（默认 `False`）；§3 撤销、§4 无需施工（零代码改动）。
> **唯一未闭合项 = ②③ 的 ΔSR 量化**（需重跑 full 回测/搜索级 A/B）。


---

## 1. 第一批 P0 —— 完成标记与验收结果（供 harness 归档）

### 1.1 已完成清单（7 处）

| # | 文件 | 行 | 修改 |
|---|---|---|---|
| 1 | `AI_tez/shared/fitness_return.py` | 47-52 | `nan_to_num` → 保留 NaN + `np.nanmedian`/`np.nanmean` |
| 2 | `AI_tez2/shared/fitness_return.py` | 47-52 | 同上 |
| 3 | `AI_tez/exp12/03-a-冠军全面检验.py` | 66-73 | `nanmedian` / `nanquantile`（含 `quantile_06`）|
| 4 | `AI_tez/exp12/03-b-三方冠军全面检验.py` | 65-72 | 同上 |
| 5 | `AI_tez/exp12/05-a-冠军独立验证.py` | 75-80 | `nanmedian` + `(fv > thr)` 自然映射 NaN→0 |
| 6 | `AI_tez/exp12/05-b-基准对比.py` | 45-48 | 同上 |
| 7 | `AI_tez2/exp6/11-c-historical-audit.py` | 72-74 | `np.nanmedian` |

> 注：3/4 两处原有 `quantile_06` 分支（`np.quantile(fv, 0.6)`），已一并改 `np.nanquantile`，
> 并正确处理了 `threshold_06`（常数阈值 0.6，本就不受 NaN 影响）。

### 1.2 验收结果（`exp6/10-a` 实测，全部通过）

**§6.1 核心回归 —— NaN 段不影响阈值**（决定性判据）：

```
面板 NaN=60，首个有效位置=60
含 NaN 段计算 nanmedian = 5.4428677798e+20
去掉 NaN 段算 median     = 5.4428677798e+20
相对差 = 0.000e+00  → ✔ 等价（NaN 不污染）

[对照] 旧口径：含NaN=5.184220e+20 vs 去NaN=5.442868e+20  相对差=4.752%
       ← 证明旧实现确实被污染
```

**§6.2 无 NaN 时新旧逐位一致**：✔（AI_tez / AI_tez2 均通过）

**实际影响**（与施工前预测逐位符合）：

| 表达式 | 阈值偏差 | 翻转(全期/回测内) | SR 旧→新 | ΔSR |
|---|---|---|---|---|
| TotalRet 冠军 | -4.7520% | 30 / 21 | 0.8358 → 0.8118 | -0.0240 |
| Calmar 冠军 | -0.6177% | 9 / 6 | 1.0086 → 1.0113 | +0.0027 |

### 1.3 第一批遗留提醒

第一批修复**会改变历史 SR 可比性**：凡经这些函数的回测结果需重估。
实测影响量级：TotalRet **-0.024**、Calmar **+0.003**（**非系统性偏移，方向随表达式变**）。

### 1.4 ✅ 闭环缺口（2026-11-12 已收 —— 三仓库 commit + 13 张过程卡 + mem_check FAIL 0）

按根 `AGENTS.md` §4.5「收尾四步」，**四步已全部走完**（2026-11-12 施工后复核）：

| 项 | 施工前 | 施工后 |
|---|---|---|
| `AI_tez` 提交 | 5 个 `M` 未 commit | ✅ `bc0bcb5`（P0 修复）+ `15d79f5`（结论层口径注记） |
| `AI_tez2` 提交 | 2 个 `M` 未 commit | ✅ `d6ac7c0` |
| `AI_tez` 过程卡 | `mem_check` FAIL：4/4 脚本无同名卡 | ✅ 补 4 张（`memory/2026-11-12/exp12-03-a`·`03-b`·`05-a`·`05-b`） |
| `AI_zeshi_null` 入库 | 9 脚本 + 9 卡未跟踪（`??`） | ✅ `6e86c6f`，`mem_check` **FAIL 0** |

> 取证脚本（`AI_zeshi_null/exp6/03-a`~`11-a`）已随 `6e86c6f` 入库，属"入库缺口"而非代码缺陷。


---

## 2. 第二批 P0 —— 同类残留（**主清单 4 处 + 补列 4 处 = 8 处**；✅ 2026-11-12 施工完成：**8/8**）

### 2.1 缺陷模式完全相同

四处均为 **`np.nan_to_num(panel, nan=0.0)` → 全样本 `np.median` / `np.mean` / `np.std`**，
与第一批同源、同危害（0 被当真实观测参与排序，拉偏阈值）。

### 2.2 施工清单

#### ① `AI_tez2/exp1/02-a-v51冠军astv3交叉检验.py:75-76`

```python
# 现状（缺陷）
fv = np.nan_to_num(np.asarray(panel, dtype=float).ravel(), nan=0.0)
sig = pd.Series((fv > np.median(fv)).astype(float), index=data.index[:len(fv)])

# 修复
# [修复] 2026-11-12 NaN 语义：冷启动 NaN 不得填 0 参与阈值统计（见 ast修复提示词03 §2）
fv = np.asarray(panel, dtype=float).ravel()          # 保留 NaN
sig = pd.Series((fv > np.nanmedian(fv)).astype(float), index=data.index[:len(fv)])
# NaN > thr → False → 0（不持仓），无需额外 fillna
```

#### ② `AI_tez2/exp3/01-a-收益目标搜索与分段验证.py:84-87`

```python
# 现状（缺陷）
fv = np.nan_to_num(np.asarray(panel, dtype=float).ravel(), nan=0.0)
sig = (fv > np.median(fv)).astype(float)
s = pd.Series(sig, index=data.index[:len(sig)])
return s.shift(1).fillna(0.0) if shift else s

# 修复
# [修复] 2026-11-12 NaN 语义：保留 NaN，阈值改 nanmedian（见 ast修复提示词03 §2）
fv = np.asarray(panel, dtype=float).ravel()          # 保留 NaN
sig = (fv > np.nanmedian(fv)).astype(float)
s = pd.Series(sig, index=data.index[:len(sig)])
return s.shift(1).fillna(0.0) if shift else s
```

#### ③ `AI_tez2/exp4/03-a-收益目标v53重跑.py:69-72`

与 ② **逐字相同**（同名函数 `signal_of`），同样改法。

#### ④ `AI_tez/exp13/02-a-GP搜索择时信号.py:76-81`

```python
# 现状（缺陷）
signal = np.nan_to_num(evaluated, nan=0.0, posinf=0.0, neginf=0.0)
mu, sigma = np.mean(signal), np.std(signal)
if sigma < 1e-8:
    return -999.0
signal = (signal - mu) / sigma

# 修复
# [修复] 2026-11-12 NaN 语义：z-score 的 mu/sigma 不得被填 0 污染
#   （0 会同时拉低均值、放大标准差 → 标准化后的信号整体偏移；见 ast修复提示词03 §2）
signal = np.asarray(evaluated, dtype=float)          # 保留 NaN
mu, sigma = np.nanmean(signal), np.nanstd(signal)    # NaN 感知
if not np.isfinite(sigma) or sigma < 1e-8:
    return -999.0
signal = (signal - mu) / sigma                       # NaN 保持 NaN，下文已有 mask 过滤
```

> **④ 的下文已安全**：`L89 mask = ~(np.isnan(s) | np.isnan(f))` 会过滤 NaN，
> 故保留 NaN 不会影响后续相关性计算。

### 2.3 ⚠️ 第二批的影响面比第一批大 —— 请 harness 特别注意

| 文件 | 用途 | 影响 |
|---|---|---|
| `exp1/02-a` | v51 冠军 astv3 交叉检验 | 一致性验证，改后需重跑对照 |
| **`exp3/01-a`** | **收益目标搜索与分段验证**（AI_tez2 核心臂） | **会改变搜索期 fitness 评估 → 可能改变最终冠军** |
| **`exp4/03-a`** | **收益目标 v53 重跑**（核心臂） | 同上 |
| `exp13/02-a` | AI_tez GP 搜索择时信号 | GP 适应度函数，影响搜索方向 |

**⇒ exp3 / exp4 / exp13 是"搜索期打分类"函数。改它们意味着：**
1. 已入库的冠军**需要重新搜索**才能得到与新口径一致的结果
2. 或者：**加开关**（默认保留旧口径），新搜索时显式启用新口径

**建议 codebuddy 采用「加开关」而非直接改语义**（见 §2.4），除非用户明确要求重跑搜索。

### 2.4 推荐做法：加可选参数，默认保留旧语义

```python
def signal_of(data, panel, shift=False, nan_aware=False):
    """面板 → 0/1 信号（> 全序列中位数）。

    [新增] 2026-11-12 nan_aware：NaN 感知阈值开关。
      · False（默认）= 旧口径（nan_to_num + np.median），**保持历史结果可复现**
      · True = 新口径（保留 NaN + np.nanmedian），消除填 0 污染
    [理由] 本函数是**搜索期打分类**，直接改语义会改变已有冠军的 fitness，
      使历史结论不可复现。故用开关隔离：历史复跑用 False，新搜索用 True。
    """
    if nan_aware:
        fv = np.asarray(panel, dtype=float).ravel()      # 保留 NaN
        thr = np.nanmedian(fv)
    else:
        fv = np.nan_to_num(np.asarray(panel, dtype=float).ravel(), nan=0.0)
        thr = np.median(fv)
    sig = (fv > thr).astype(float)
    s = pd.Series(sig, index=data.index[:len(sig)])
    return s.shift(1).fillna(0.0) if shift else s
```

**默认 `False` 的三条理由**：
1. 保持历史冠军可复现（项目已入库的 SR 数字不失效）
2. 让用户显式决定"是否进入新口径时代"
3. 符合仓库兼容性闸门「能加开关就不改默认值」

**若用户选择不复用旧结果** → 才可把默认改为 `True`，并在结论层标注版本切点。

### 2.5 2026-11-12 23:06 现场核查（施工前现状，供下次接手直接对照）

**一句结论（2026-11-12 施工前基线）：本批完成度 0/8，`nan_aware` 开关全库零出现。**

> **✅ 施工后（同日）**：8 处全部加 `nan_aware=False` 开关，`grep nan_aware` 命中 **8 个文件**；
> 探针验证 False 分支与改造前**严格逐位一致**。下表为**施工前**现状，保留作对照。

全工作区机械扫描（脚本已入库 `AI_zeshi_null/exp6/11-a-NaN残留全库扫描.py`，
模式 = 7 行窗口内 `nan_to_num(...)` 后紧跟**非 NaN 感知**的 `median/mean/std/quantile`）
命中 **恰好 8 处**，与 §2.2 四处 + 文首补列四处**逐字吻合、无多余漏项**：

| # | 文件:行 | 现状（均未改动） |
|---|---|---|
| ① | `AI_tez2/exp1/02-a-…:75` | `nan_to_num(nan=0.0)` + `np.median` |
| ② | `AI_tez2/exp3/01-a-…:84` | 同上 |
| ③ | `AI_tez2/exp4/03-a-…:69` | 同上（与②逐字相同） |
| ④ | `AI_tez/exp13/02-a-…:76` | `nan_to_num(nan=0,posinf=0,neginf=0)` + `np.mean`/`np.std` |
| 补5 | `AI_tez2/exp5/02-a-…:71` | 同④ 形态（IC 打分） |
| 补6 | `AI_tez2/exp5/02-b-…:66` | 同④ 形态 |
| 补7 | `AI_tez/exp14/01-a-…:110` | 同④ 形态 |
| 补8 | `AI_tez/exp14/03-a-…:98` | 同④ 形态 |

**扫描同时确认的两件事**：
- ✅ 第一批 7 处（`AI_tez/exp12/03-a`·`03-b`·`05-a`·`05-b`、`AI_tez/shared/fitness_return.py`、
  `AI_tez2/shared/fitness_return.py`、`AI_tez2/exp6/11-c`）**均已正确改造**，无残留。
- ⚠️ 全库另有 20+ 处 `nan_to_num` **属正常用法**（回测仓位构造、累计净值、PCA 输入等，
  NaN 填 0 即语义正确），**不要顺手一起改** —— 判据只有一条：
  **该值是否随后进入「全样本顺序统计量（median/quantile）或 z-score 的 mu/sigma」**。
  只有进入的才是缺陷。

**④/补5~补8 的 ±inf 补充要求（比 §2.2 原补丁更严）**：
这 6 处原文是 `nan_to_num(..., posinf=0.0, neginf=0.0)`，即 **±inf 被显式收敛成 0**。
改 `nanmean/nanstd` 后 ±inf 会**原样保留并直接污染 sigma**（`sigma=inf` ⇒ 全 NaN / 或 `-999`）。
故这 6 处的正确改法是先统一非有限掩码，再取统计量：

```python
# [修复] 2026-11-12 NaN 语义：±inf 与 NaN 一并排除，避免污染 mu/sigma
sig = np.asarray(evaluated, dtype=float)
finite = np.isfinite(sig)                  # NaN 与 ±inf 都不算有效观测
if finite.sum() < 30:                      # 与原 min_len 闸同量级，防空样本
    return -999.0
mu = float(np.mean(sig[finite]))           # 等价 nanmean，但对 ±inf 同样免疫
sigma = float(np.std(sig[finite]))
if sigma < 1e-8:
    return -999.0
sig = (sig - mu) / sigma                   # 非有限位置自然保持非有限，下文 mask 已过滤
```

> **对 ②③（`exp3/01-a`、`exp4/03-a`）不需要这段**：它们原代码只填 `nan=0.0`，
> 没有 `posinf/neginf` 参数，故 `np.nanmedian` 已足够；但仍建议走同一套 `isfinite` 口径，
> 保持 8 处实现一致（避免下次 grep 又出现两种写法）。


---

## 3. `nan_policy` 声明修正：`linearreg` / `tsf` 标错

> ### ❌ 本章整章撤销（2026-11-12 实测：前提被推翻）
>
> **§3.1 的「talib 永不恢复」不成立**，环境 talib 0.7.1 / numpy 2.5.2 / Python 3.14.7：
>
> | 场景 | 文档称 | 实测 |
> |---|---|---|
> | `LINEARREG(x,10)` 缺口@200 | 首个恢复 329（应 209） | **210**（= gap+period，正常） |
> | `LINEARREG(x,20)` 缺口@200 | 永不恢复，尾部有效 0.0% | **恢复@220，尾部有效 0.900** |
> | `TSF` | 同 LINEARREG | 与 LINEARREG 完全一致 ✅（这点对） |
> | ft2 `linearreg`/`tsf` | 与声明不符 | **与 talib 逐位一致**（ft2 仅透传） |
>
> 缺口位置扫描（per=20）：`gap=100→120`、`200→220`、`300→320`、`350→370`、`370→390`；
> `gap=380` 需第 400 根才恢复（序列只到 399）—— **满窗重建的正常约束**，不是「永不恢复」。
> 10 个 seed 中部缺口全部正常恢复，偏移恒为 0。
>
> ⇒ 文档的「尾部有效 0.0%」「恢复在 329」应是把**缺口靠近序列末尾**
> （缺口后不足 period 根数据）误读成了 talib 黑盒。
>
> **用户决定（2026-11-12 23:06 二次复核后）：本章整章撤销** —— 见文首「§3 二次复核」。
> `nan_policy='segment'` 实测正确，**§3.2 的 `segment → poison` 不执行**。
>
> ### 附带：一处 off-by-one —— ⚠️ **该建议本身有误，已撤回（见文首 §3 二次复核）**
>
> 原写「`declarations.py:111` 的『缺口后留 period−1 根』应为『留 period 根』」。
> 复核判定：**原注释正确**（"留 period−1 根" 不含缺口自身，实测缺口后 NaN 数恰为 19，per=20）。
> 该建议错在**两种读法混用**，**不要据此改注释**。
>
> 以下 §3.1–§3.3 为原文，保留作沿革，**已撤销，全部不执行**。

### 3.1 原文：先明确 **AST v4 引擎无缺陷，不要改 v4 内核**（结论仍成立）

三层验证（由 `linearreg` / `tsf` 的回归失败触发）：

| 层 | 行为 | 判定 |
|---|---|---|
| **AST v4 引擎**（`eval_panel` / `compile` / `safe_pow`） | NaN 原样透传，不填充、不篡改 | ✅ **正确** |
| `nan_policy='segment'` 契约语义 | 「窗口内任一非有限 ⇒ 该窗 NaN（缺口后留 period−1 根）」 | ✅ 引擎按声明执行 |
| **`talib.LINEARREG` / `TSF` 本身** | 见下 | ⚠️ **黑盒行为与声明不符** |

**直接调用 talib（完全绕过 ft2）：**

```
talib.LINEARREG(x, 20)  缺口在后 → 缺口后有有效值 = 0     ← 永不恢复
talib.LINEARREG(x, 10)  → 首个恢复 = 329              ← 应为 209（period−1=9）
talib.TSF           行为与 LINEARREG 完全一致
```

⇒ **问题在 `declarations.py` 的 `nan_policy` 字段标错**，v4 只是如实执行 talib 的行为。

### 3.2 修正内容 —— ❌ **已撤销，勿执行**

> **2026-11-12 23:06 复核：本节整表作废。** 实测 `segment` 声明正确（恢复位置恒 = `gap+period`），
> 改成 `poison` 会把正确声明改为错误声明。**下表与代码块仅作沿革保留。**

`utils/ast/core/declarations.py`：

| 原语 | 行 | 现声明 | ~~应改为~~ | ~~理由~~（已证伪） |
|---|---|---|---|---|
| `linearreg` | **200** | `nan_policy='segment'` | ~~`'poison'`~~ | ~~talib 黑盒：period=20 永不恢复；period=10 也晚至 329~~ |
| `tsf` | **275** | `nan_policy='segment'` | ~~`'poison'`~~ | ~~同上（与 LINEARREG 同实现族）~~ |

```python
# ❌ [已撤销 2026-11-12] 以下改动不执行 —— 前提被实测推翻（见文首 §3 二次复核）
# [修复] 2026-11-12 nan_policy 声明修正：segment → poison
#   实测 talib.LINEARREG(period=20) 在缺口后**永不恢复**（尾部有效 0.0%），
#   period=10 时首个恢复位置 329（应 209）；talib.TSF 同。
#   segment 的契约是"缺口后留 period−1 根"，与实际行为不符 →
#   标 poison（talib 黑盒 break）才诚实，且能让回归测试的 D2 白名单正确匹配。
'linearreg': dict(nan_policy='poison', ...),
'tsf':       dict(nan_policy='poison', ...),
```

> **不要改 v4 的 `compile.py` / `panel_vm.py` / `core/functions.py` 的 `_feature_linearreg`。**
> 改声明只是"把文档写成事实"，无运行时行为变化（`nan_policy` 是**声明字段**，
> 供 `data_checks` / 回归判据消费，不改变求值）。
> **⚠️ 本条仍然有效**：v4 内核确实无缺陷，不得改动（§7 第 1 条）。

### 3.3 影响面

`nan_policy` 是元数据字段，消费方：
- `utils/ast/core/data_checks.py`（缺失诊断）
- `utils/ast/v4/regression_test.py::test_all_primitives_no_permanent_poison`（D2 白名单判据）

**改它不会改变任何求值结果**，只影响诊断与测试判据。风险极低。

---

## 4. 回归测试修正：`test_all_primitives_no_permanent_poison`

> ### ✅ 无需施工（2026-11-12 实测复核）
>
> 本节前提**不成立**：该测试与 `test_all_primitives_declare_nan_policy` 在现行环境
> **本来就是全绿**。实测 `python -m pytest utils/ast/v4/regression_test.py -q` → **58 passed**；
> 单跑这两个测试 → **2 passed**。
>
> 原因与 §3 同源：`linearreg` / `tsf` 在本环境（talib 0.7.1）缺口后**可正常恢复**
> （`tail_valid` 0.90~0.95，远高于 0.5 判据），不会进入 `bad` 列表，
> 因此不需要登记进 `KNOWN_D2_POISON`。
>
> ⇒ **不要**为这两条原语增补白名单。`KNOWN_D2_POISON` 现行为
> `{rsi, macd, adx, kama, granger_f, transfer_entropy}`，与声明侧 `poison` 集合一致（守卫测试已锁）。
>
> 以下 §4.1–§4.3 为原文，保留作沿革，**不执行**。

### 4.1 原文：现状（**实测不成立**）

`utils/ast/v4/regression_test.py::test_all_primitives_no_permanent_poison`
原文称当前 **1 failed**，报：

```
AssertionError: 以下原语中途 1 个 NaN 后未恢复（若属已知 talib 黑盒，登记进
KNOWN_D2_POISON 并说明理由）: [('linearreg', 0.0), ('tsf', 0.0)]
```

> **❌ 2026-11-12 实测：此失败不可复现。** 同环境（talib 0.7.1 / numpy 2.5.2 / Py 3.14.7）
> 跑 `python -m pytest utils/ast/v4/regression_test.py -q` → **58 passed, 0 failed**；
> 单独跑 `test_all_primitives_no_permanent_poison` + `test_all_primitives_declare_nan_policy` → **2 passed**。
> 原因见 §3：`linearreg`/`tsf` 缺口后可恢复（`tail_valid` 0.90~0.95 ≫ 0.5 判据），不进 `bad` 列表。

**测试本身的设计是对的** —— 它的错误信息已经给出了正确处置方式：
「若属已知 talib 黑盒，登记进 `KNOWN_D2_POISON` 并说明理由」。
但本环境**没有**这类黑盒，故**不需要登记任何东西**。

### 4.2 修正 —— ❌ **不执行**

```python
# ❌ [已撤销 2026-11-12] 以下改动不执行：前提（1 failed）不可复现
# [修复] 2026-11-12 登记 talib 黑盒 D2 类原语
#   依据：talib.LINEARREG / TSF 在缺口后不恢复（period=20 尾部有效 0.0%、
#   period=10 首个恢复 329 ≫ period−1=9），属 talib 黑盒行为，非 ft2 缺陷。
#   同步修正 declarations.py 的 nan_policy: segment → poison（见 ast修复提示词03 §3）。
KNOWN_D2_POISON = {
    ...既有条目...,
    'linearreg': 'talib.LINEARREG 黑盒：缺口后不恢复（period=20 → 0.0%，period=10 → 329）',
    'tsf':       'talib.TSF 同线性回归族，行为同 LINEARREG',
}
```

> **⚠️ 反向红线**：`KNOWN_D2_POISON` 是**误锁**来源 —— 一旦把能恢复的原语登记进去，
> 该原语将来真出永久毒时测试也不会报警。`linearreg`/`tsf` **必须留在白名单外**。

### 4.3 验收（照此执行，无需改代码）

```bash
cd D:\01-Doc\Quant\ft2
python -m pytest utils/ast/v4/regression_test.py -q
# 实测现状（2026-11-12）：58 passed, 5 warnings in 6.27s   ✅ 已达标
# 原文"期望 62 passed"是建立在"当前 61 passed + 1 failed"的错误前提上，作废。
```

---

## 5. 兼容性闸门

| # | 自查项 | 第二批 P0（**唯一在办**） | ~~nan_policy 修正~~（已撤销） |
|---|---|---|---|
| ① | grep 全库调用点 | **8 处已列**（§2.2 + 文首补列；`11-a` 全库扫描再确认无第 9 处） | ~~2 处声明字段~~ |
| ② | 影响回测可比性 | **会**（凡经这些函数的 SR）→ 故必须加开关，默认 `False` | ~~不会（纯元数据）~~ |
| ③ | 失败形态 | 静默偏移（0 被当真实观测） | ~~无运行时行为~~ |
| ④ | 回退成本 | 低（8 个函数体，均自带开关可回旧口径） | ~~极低~~ |

**需用户自查的外部调用（第二批，主清单 4 + 复核补 4）**：
- `AI_tez2/exp1/02-a-v51冠军astv3交叉检验.py:75`
- `AI_tez2/exp3/01-a-收益目标搜索与分段验证.py:84`
- `AI_tez2/exp4/03-a-收益目标v53重跑.py:69`
- `AI_tez/exp13/02-a-GP搜索择时信号.py:76`
- 【复核补充】`AI_tez2/exp5/02-a-单变量空间v53-IC.py:71`
- 【复核补充】`AI_tez2/exp5/02-b-单变量空间v53-IC-大预算.py:66`
- 【复核补充】`AI_tez/exp14/01-a-v52与v52b真实链路一致性验证.py:110`
- 【复核补充】`AI_tez/exp14/03-a-v52b与v53真实链路对照.py:98`

---

## 6. 执行顺序建议（2026-11-12 施工后更新 —— **已全部执行**）

| 序 | 任务 | 风险 | 状态 |
|---|---|---|---|
| ~~0~~ | ~~§3 `nan_policy` 声明修正 + §4 回归白名单~~ | ~~极低~~ | ❌ **已闭合，零改动**：§4 全绿（`58 passed`）；§3 **整章撤销** |
| 1 | **§2.5 全部 8 处**（主清单 4 + 补列 4） | 低~中高 | ✅ **已完成 8/8**：`nan_aware` 默认 `False` + `isfinite` 掩码；`AI_tez2 b90ef32` / `AI_tez fe617fb` |
| 2 | 第一批闭环（§1.4） | 极低 | ✅ **已完成**：`bc0bcb5`/`d6ac7c0`/`6e86c6f`/`15d79f5`；13 张过程卡；`mem_check` FAIL 0 |
| 3 | ②③ 的 ΔSR 量化 | 中 | ✅ **已完成**：`exp6/13-a` → ΔSR **-0.0686**（翻转 88 天） |

**施工内部建议次序**（风险从低到高，便于中途停下）：

| 步 | 文件 | 与历史结论的关系 |
|---|---|---|
| 1 | `exp1/02-a` | 仅一致性验证用，改动无副作用 ✅ 最安全起手 |
| 2 | `exp5/02-a`、`exp5/02-b`、`exp14/01-a`、`exp14/03-a` | IC 打分，属"引擎/链路对照"，不进冠军结论 |
| 3 | `exp13/02-a` | GP 适应度，影响搜索方向（AI_tez） |
| 4 | `exp3/01-a`、`exp4/03-a` | **AI_tez2 核心臂**，会影响已入库冠军的 fitness —— 最后做，且**必须默认 `False`** |

> **⚠️ 开关默认值纪律（重申）**：`nan_aware` 一律默认 `False`。改完后的第一次运行
> 结果应与历史逐位一致（这是验证开关实现正确的判据）；随后显式传 `nan_aware=True`
> 才得到新口径。**不要**在图省事时把默认翻成 `True`。

### 6.1 标 END 的四条判据（全过才可把文首改 ✅ END）

| # | 判据 | 状态（2026-11-12 施工后） |
|---|---|---|
| 1 | 8 处全部改造，且 `nan_aware` 默认 `False` | ✅ **达成**：`grep -rl nan_aware` → 8 个文件；默认值全 `False` |
| 2 | **旧口径逐位可复现** | ✅ **达成**：`tmp/verify_nan_aware_batch1.py`/`batch2.py` 从 `git HEAD` 提取旧实现对比，8 处全部逐位一致 |
| 3 | 新口径影响量化并留档 | ⚠️ **部分**：④/补5/补6 已报 `ΔIC`（0.1906→0.1135、0.0125→0.0011）；①②③ 已报信号/持仓率变化；**②③ 的 ΔSR 未量化** |
| 4 | 闭环四步走完 | ⚠️ **部分**：`AI_tez2` 只有 3 张本轮新卡（exp4/exp5-a/exp5-b）+ 汇总卡；`AI_tez` 只有 1 张（exp13/02-a）。**实际 8 处中 4 处无本轮新卡**（`mem_check` 因旧卡误匹配报了 OK，见 §8.2/§8.3） |

> §3 / §4 **不在 END 判据内**（已撤销 / 无需施工，零改动）。
> **当前缺两环**：判据 3 的 ΔSR 量化 + 判据 4 的 4 张过程卡（详见 §8.4 / §8.3）。
> `mem_check` 报的 "FAIL 0" 不能作为判据 4 已达成的证据 —— 它有旧卡误匹配漏报（§8.2）。

---

## 7. 不要做的事

1. **不要改 AST v4 引擎**（`v4/compile.py`、`v4/panel_vm.py`、`v4/ir.py`）——
   引擎无缺陷（§3.1），改了会引入新风险。
2. **不要改 `_feature_linearreg` / `_feature_tsf` 的实现**去"修" talib 行为 ——
   那会让 ft2 偏离 talib 对齐口径，且需重跑所有历史结果。
3. **不要改 `nan_policy` 声明**（§3 已撤销）—— `linearreg` / `tsf` 保持 `segment`。
4. **不要改 `declarations.py:111` 的「period−1」注释** —— 该注释正确，
   原"应改为 period 根"的建议已撤回（两种读法混用所致，见 §3 二次复核）。
5. **不要给 `KNOWN_D2_POISON` 加 `linearreg`/`tsf`**（§4）—— 它们本就能恢复，加了会误锁。
6. **不要把本批修复与前视议题混提交** —— 全样本统计量的前视（§4.5 of 提示词02）
   是**口径选择**，与本批的**实现错误**正交。
7. **不要顺手改全库其它 `nan_to_num`** —— 仓位构造 / 累计净值 / PCA 输入那 20+ 处
   填 0 是**语义正确**的；判据只有一条（见 §2.5 末）。
8. **不要在提交信息里写"修复后 SR 提升"** —— 本批是修正错误，`ΔSR` 方向随表达式变
   （TotalRet -0.024 / Calmar +0.003），不是系统性提升。

---

## 8. 独立审核（2026-11-12 23:39，施工后复核 —— **4 项待办已于同日全部处理，见各小节标题**）

> 审核方式：**不看注释、只跑代码**。用 AST 从 8 个文件抽出函数/方法源码，
> 在隔离命名空间执行（绕开 `AI_tez2/shared/__init__.py` import 已退役的 `utils.gp.v52`
> 导致整包不可 import 的问题），对真实实现做判据测试。

### 8.1 ✅ 代码正确性：8 处全部通过（无需修改）

| 判据 | 结果 | 证据 |
|---|---|---|
| **A. `nan_aware=False` 与改造前逐位一致** | ✅ **PASS** | 4 种输入（全有限 / 冷启动NaN / 中部NaN / 含±inf）× median 类 3 处 `array_equal=True`；`backtest_panel` 打桩回测两档均可调用 |
| **B1. `True` + 全有限 ⇒ 与旧口径等价** | ✅ **PASS** | 无 NaN 时开关不该改结果，实测逐位一致 |
| **B2. `True` + 冷启动 NaN ⇒ 阈值不被 0 污染** | ✅ **PASS** | 新阈值 = 真值（相对差 `0.000e+00`）；旧口径阈值被拉偏 `100%`（`-0.1169 → 0`）；NaN 段信号全 0 |
| **C. `±inf` 不污染 `mu/sigma`** | ✅ **PASS** | 5 处 z-score 类全部实走 `isfinite` 掩码：正确 sigma `0.965591`，且 `np.nanstd` 反例返回 `nan`（证实文档警告真实存在） |

**结论：§2 的施工在代码层面无可指摘，不需要 IDE 改。**

### 8.2 ✅ 已修：`mem_check` 旧卡误匹配（Quant `8795093`）

> **处理结果**：`tools/mem_check.py` 新增 `card_files_for_date()`，卡片侧也按 `--date` 过滤
> （只认 `memory/<date>/*.md` + 根层汇总）；`check_card_coverage` 改用它，信息里注明「仅当日卡」。
> 修复后立刻暴露 **5 处**缺卡（比本文列出的 4 处多 1 处：`AI_tez2/exp6/11-c`）。
> 下述为原分析与修法，保留作沿革。

**现象**：`python tools/mem_check.py AI_tez2 --date 2026-11-12` 输出
`[ OK ] (1) 卡片覆盖 6 个脚本均有过程卡`；但手工核对发现其中 **2 个脚本本轮并没有写卡**：

| 脚本 | 本轮新卡 | 实际匹配到的卡 |
|---|---|---|
| `exp1/02-a-v51冠军astv3交叉检验.py` | ❌ **无** | `memory/2026-10-07/exp1-02-a-v51冠军astv3交叉检验.md`（旧卡） |
| `exp3/01-a-收益目标搜索与分段验证.py` | ❌ **无** | `memory/2026-10-07/exp3-01-a-收益目标搜索与分段验证.md`（旧卡） |

`AI_tez` 同理：`exp14/01-a` 匹配 `2026-10-07` 旧卡、`exp14/03-a` 匹配 `2026-10-08` 旧卡，本轮均无新卡。

**根因**（`tools/mem_check.py:153`）：

```python
keys = {norm_key(p.stem) for p in card_files(mem)}   # ← 取全库所有日期的卡
```

`card_files()` 遍历 `memory/**/*.md` **不限日期**，于是只要历史上存在同名卡就算"覆盖"。
`--date` 只过滤了**脚本侧**（`scripts_touched`），没过滤**卡片侧**。

**修法**（二选一，改动很小）：

```python
# 方案 A（推荐，最贴合"当日自查"语义）：卡片侧只认当日目录 + 汇总卡
def card_files_for_date(mem: Path, date: str) -> list[Path]:
    d = mem / date
    cards = list(d.glob("*.md")) if d.is_dir() else []
    # 汇总卡可能放根目录或当日目录，保留根目录下非层文件的 md
    return cards + [p for p in mem.glob("*.md") if p.name not in LAYER_FILES]

# 方案 B（最小改动）：保留全库卡，但旧卡仅"提示"不"通过"
#   命中旧卡时输出 WARN：「本轮未写卡，仅命中 <date> 旧卡」。
```

> **注意**：这是 `tools/mem_check.py`（工作区通用工具），不是本批 §2 的代码。
> 修它会让"闭环"从"工具说 OK"变成"真的 OK"——**建议修，但独立提交**，
> message 建议：`[tools] mem_check 卡片覆盖只认当日卡（修旧卡误匹配漏报）`。

### 8.3 ✅ 已补 5 张过程卡

> **实际补了 5 张**（harness 列 4 张，`mem_check` 修复后暴露第 5 张）：
> `AI_tez2` exp1/02-a·exp3/01-a·**exp6/11-c** + `AI_tez` exp14/01-a·exp14/03-a。
> `mem_check` 三项目 **FAIL 0**（提交 `355ae56` / `34c829e`）。

| 项目 | 缺卡脚本 |
|---|---|
| `AI_tez2` | `exp1/02-a-v51冠军astv3交叉检验`、`exp3/01-a-收益目标搜索与分段验证` |
| `AI_tez` | `exp14/01-a-v52与v52b真实链路一致性验证`、`exp14/03-a-v52b与v53真实链路对照` |

写入位置：`{项目}/memory/2026-11-12/{exp目录}-{脚本名}.md`，六字段 frontmatter
（`name` / `description` / `type` / `verdict` / `metrics` / `script`）+ 判读。
**同批 commit**（与 §8.2 的工具修复分开）。

### 8.4 ✅ 已量化：`exp6/13-a` 真实口径 ΔSR

> **结果**：`ts_kurt(OPEN,60)`（AI_tez2 exp4 v53 冠军）
> SR **1.1523 → 1.0837（ΔSR -0.0686）**、Calmar 1.2145 → 1.1637、年化 0.1800 → 0.1724、
> **信号翻转 88 天**、MDD 不变。约为第一批 NaN 修复（-0.024）的 3 倍。
> ⇒ 默认保持 `False` 的决策得到真实数据支持。提交 `32eee48`。
> 注意：调用点仍**未改**（零 `nan_aware=True`），量化由独立脚本显式传参完成。

```
grep "nan_aware=True"  → 零命中
```

`AI_tez2/memory/2026-11-12/ft2修复-nan-aware开关8处.md` 第 37 行自己也写明
「**调用点：一个都没改**」。这符合"默认 False"的设计，但意味着：

1. **新口径从未在真实流程中执行过一遍** —— 现有验证都是"打桩/单函数"级；
2. §6.1 判据 3 要求"新口径影响量化"，而真正的量化必须**走到调用链**。

**待办**：至少各跑一次真实流程并留档（`signal_of`/`backtest_panel` 传 `nan_aware=True`），
报出 ΔSR / ΔIC，补进 `AI_tez2/memory/2026-11-12/...` 卡片。

### 8.5 ✅ 已转正：`AI_zeshi_null/exp6/12-a-nan_aware开关逐位校验.py`

> **处理结果**：探针转正入库（`32eee48`），项目与 ref 参数化：
> 默认 `AI_tez=15d79f5` / `AI_tez2=d6ac7c0`，可用 `--ref REPO=COMMIT` 覆盖。
> 实测 **8 处全部 PASS**（False 逐位一致 + True 有差异），退出码 0。

`§6.1 判据 2` 引用的探针脚本实际位置：

```
D:\01-Doc\Quant\ft2\tmp\verify_nan_aware_batch1.py
D:\01-Doc\Quant\ft2\tmp\verify_nan_aware_batch2.py
```

两个问题：
1. `ft2/tmp/` 被 `.gitignore:9`（`tmp/`）忽略 ⇒ **不入库**；
2. 探针被放在 `ft2/`（只读核心模块仓库）里，但校验的是 `AI_tez`/`AI_tez2` 的代码 —— 归属错位。

**修法**：把这两个探针转正为
`AI_zeshi_null/exp6/12-a-nan_aware开关逐位校验.py`（与 `11-a` 同族、同项目、入库），
再更新文档与卡片里的引用路径。**注意**该探针依赖 `git HEAD` 取旧实现，
转正后需把 `git -C <项目> show HEAD:<path>` 的调用写成参数化（项目可配），不要硬编码。

### 8.6 ✅ 已核查但**无需处理**的项（避免 IDE 白跑）

| 疑点 | 实测结论 |
|---|---|
| median 类 3 处（exp1/exp3/exp4）`True` 分支没加 `isfinite` 掩码，是否缺陷？ | **不是**。实测 inf 占比 1/2/50/199（<50%）时新旧口径阈值与持仓率**完全一致**（中位数对极值天然稳健）；inf 占比 ≥50% 时**两者同样退化**（旧口径 `nan_to_num` 把 inf 变 `1.8e308`）⇒ 属输入数据异常，非本批回归，**不要加** |
| `np.where(finite, (raw-mu)/sigma, np.nan)` 会不会对 inf 迸 `RuntimeWarning`？ | **不会**，实测警告数 0（`np.where` 先算后选，但被 `finite` 掩码位不参与下游） |
| `signed_ic` 辅助函数未暴露开关 | 它只是诊断用（卡片已记），**不需要**加 |
| 全库 20+ 处其它 `nan_to_num`（仓位/净值/PCA） | 填 0 语义正确，**不要动**（判据见 §2.5 末） |
| `AI_tez2` 结论层滞后 15.5 天 WARN | 旧问题，非本批引入，可择机补 |

### 8.7 建议执行顺序（给 IDE）

| 序 | 任务 | 关联 | 是否阻塞标 END |
|---|---|---|---|
| 1 | 修 `tools/mem_check.py` 卡片覆盖的旧卡误匹配 | §8.2 | 否（但决定"闭环是否真实"） |
| 2 | 补 4 张过程卡（AI_tez 2 + AI_tez2 2） | §8.3 | **是**（判据 4） |
| 3 | 探针转正到 `AI_zeshi_null/exp6/12-a` | §8.5 | 否 |
| 4 | 跑 `nan_aware=True` 真实流程，报 ΔSR/ΔIC | §8.4 + 判据 3 | **是** |
| 5 | 全部达成后把文首改 ✅ END | — | — |

> 任务 1 与 2 建议**合并成一次工具+记忆提交**（都在"闭环真实性"这条线上）；
> 任务 4 单独提交（带 `verdict` 与指标）。任务 3 可随手做。

---

## 9. 第二/三轮审核（2026-11-13 00:22 与 06:25，§8 四项待办处理后的复验）

> 审核方式同 §8：只跑代码。逐项复验 §8 的四项待办，并审查处理过程中**新增**的改动。

### 9.1 ✅ §8 四项待办：全部真实完成（实测通过）

| §8 待办 | 声称 | 实测复验 | 判定 |
|---|---|---|---|
| §8.2 `mem_check` 旧卡误匹配 | 新增 `card_files_for_date()` | 代码存在且被 `check_card_coverage` 调用（`mem_check.py:170`）；**反向受控测试**：模拟"当天忘写卡" → 旧逻辑 `hit=True`（误报）、新逻辑 `hit=False`（正确报缺失） | ✅ **修复有效** |
| §8.3 补过程卡 | 补 5 张 | `AI_tez2/memory/2026-11-12/` 已有 exp1-02-a·exp3-01-a·exp6-11-c；`AI_tez/` 已有 exp14-01-a·exp14-03-a；`mem_check --date 2026-11-12` 两库 **FAIL 0 / WARN 0** | ✅ **已补** |
| §8.4 `nan_aware=True` 从未真实执行 | `exp6/13-a` 量化 | 实跑通过：`ts_kurt(OPEN,60)` **SR 1.1523→1.0837（ΔSR -0.0686）**、Calmar 1.2145→1.1637、Δ年化 -0.0075、**信号翻转 88 天**；已落盘 `output/exp6_13a_nan_aware_delta_sr.json` | ✅ **已量化** |
| §8.5 探针在 `ft2/tmp` 不可复现 | 转正 `exp6/12-a` | 文件存在且**已入库**（`32eee48`）；实跑 **8 处全 PASS**（A: False 逐位一致 · B: True 有差异），ref 已参数化为 `{'AI_tez': '15d79f5', 'AI_tez2': 'd6ac7c0'}` | ✅ **已转正** |

> 另：`AI_tez2/shared` 整包不可导入（`utils.gp.v52` 已退役）确实是 §8 未列的**第 5 个真实缺陷**，
> 已由 `355ae56` 修复。**但该修法引入了 1 个新的静默语义变更 —— 见 §9.2。**

### 9.2 ✅ 已修复：`build_engine` 默认引擎 `v52 → v53` 静默语义变更

> **处理结果（2026-11-13，采用方案 A+B 组合）**：
>
> 1. **`build_engine` 默认回滚 `'v52'`** ⇒ 未显式传参的调用得到**明确报错**
>    （`ValueError: engine='v52' 已退役 …… 请改用 'v53'`），不再静默换引擎。
> 2. **4 个历史脚本显式切 `v53`**：
>    - `exp1/01-a`：`tag` `exp1-01a-gpv52` → **`exp1-01a-gpv53`**
>    - `exp1/01-b`：`tag` `exp1-01b-lambda08` → **`exp1-01b-lambda08-gpv53`**
>    - `exp2/01-a`：`tag` `exp2-01a-gpv52` → **`exp2-01a-gpv53`**
>    - `exp3/01-a`：仅补 `engine='v53'`（tag 原已不含 `gpv52`）
> 3. **历史 `gpv52` 产物保留不覆盖** —— `exp4/01-a` 仍读 `exp1-01a-gpv52.json` 作 v52 对照基准。
>
> **验证**：默认 `v52` → 明确 ValueError；显式 `v53` → `GPEngineV53` 可用；`py_compile` 全过。
> **当日过程卡**：4 张已补（`AI_tez2/memory/2026-11-13/`），`mem_check` **FAIL 0**。
>
> **⬆️ 2026-11-13 06:25 第三轮独立复验：以上全部实测通过，详见 §9.5。**
>
> 以下为原问题描述与两个候选方案，保留作沿革。

`AI_tez2` `355ae56` 把 `shared/gp_runner.py` 的
`build_engine(..., engine='v52')` 默认值改成了 `engine='v53'`。

**修 import 的部分是对的**（`v52` 已退役，不改则整包不可导入）；
**但顺手改默认值超出了"修可导入性"的必要范围**，且违反仓库兼容性闸门：

> `ft2/AGENTS.md`：「**能加开关就不改默认值**」；「必须破时：旧名/旧语义硬删除 + 注释留痕 + 迁移表」

**影响面（实测）**：4 个**未显式传 `engine=`** 的历史脚本，复跑时会静默换引擎：

| 脚本 | 原臂 | 现在实际跑 | 产物 tag | 已有 v52 历史产物 |
|---|---|---|---|---|
| `exp1/01-a-自指诊断描述性搜索.py` | v52 | **v53** | `exp1-01a-**gpv52**` | `exp1-01a-gpv52.json` ✔ 存在 |
| `exp1/01-b-自指惩罚抑制实验.py` | v52 | **v53** | `exp1-01b-lambda08` | — |
| `exp2/01-a-波动率结构搜索.py` | v52 | **v53** | `exp2-01a-**gpv52**` | `exp2-01a-gpv52.json` ✔ 存在 |
| `exp3/01-a-收益目标搜索与分段验证.py` | v52 | **v53** | `exp3-01a-{TARGET}` | — |

**三重危害**：

1. **产物 tag 与引擎不符** —— 文件名写 `gpv52`，实际是 v53 的输出。这是**错误标注**，比"结果变了"更难发现。
2. **历史结论不可复现** —— 这些脚本的首轮结论（`memory/2026-10-07`、`2026-10-08` 卡片）都建立在 v52 臂上；
   现在复跑得到的 v53 结果（断代：不保证同 seed 复现）会被误当作"复现成功/失败"。
3. **静默** —— 不报错、不告警，符合红线「禁止静默算错」。

**建议修法（二选一，推荐 A）**：

```python
# 方案 A（推荐，符合"能加开关就不改默认值"）：恢复 v52 语义为默认，但用**明确报错**代替 ImportError
def build_engine(data_dict, fitness, *, engine='v52', ...):
    """...
    [调整] 2026-11-12：`v52` 已退役（2026-10-29）。默认值**保持 'v52' 以暴露既有调用**：
      未显式指定 engine 的历史脚本会得到清晰报错「v52 已退役，请显式传 engine='v53'」，
      而不是静默跑成 v53。新脚本请显式传 engine='v53'。
    """
    ...

# 方案 B（保留新默认值，但必须留下"可见证据"）：
#   1) 4 个受影响脚本全部显式补 engine='v53'，并**改 tag** 去掉 gpv52 字样；
#   2) 在各自 memory 卡片 + CONCLUSIONS.md 标注「臂已从 v52 切到 v53，结果不可与首轮直接比」；
#   3) 提交 message 写明切点。
```

> **为什么这是阻塞项**：本文档已标 ✅ END，但 END 的前提是"不改历史结论的可复现性"。
> 现在 `exp1/01-a`、`exp2/01-a` 复跑会得到**标着 gpv52 的 v53 产物**，
> 这正是提示词02 §4.5 反复强调要避免的"口径混用"。

### 9.3 ✅ 已收尾：`ft2` 未提交改动已清理（2026-11-13 施工）

```
ft2 git status（2026-11-13 06:25 复验时）:
  M requirements.txt      ← 未提交
  ?? .arts/               ← 未被 .gitignore 忽略
```

**两项已按建议独立处理，互不混淆**：

| # | 动作 | 结果 |
|---|---|---|
| 1 | `requirements.txt` 独立提交（Python 3.15 适配，**未并入 AST 修复线**） | ✅ `defae3f` |
| 2 | `.arts/` 加入 `.gitignore`（与 `.vscode/`、`.trae/`、`.qoder*` 同族 IDE 私有目录） | ✅ 见本节提交 |

`.arts/` 实测内容仅 `.arts/settings.json`（内容 `{}`，4 字节），纯 IDE 生成的空配置，确认应忽略。

`.gitignore` 的改动（带 `# [新增] 2026-11-13` 留痕注释）：

```gitignore
# [新增] 2026-11-13 IDE 私有配置目录（实测内容仅空 settings.json {}），
#   与 .vscode/ .trae/ 同族，不入库
.arts/
```

> 验证：`git check-ignore -v .arts .arts/settings.json` → 均命中 `.gitignore:11:.arts/`；
> `git status` 中 `.arts/` 已消失。

### 9.4 待办清单（给 IDE）—— 2026-11-13 全部完成

| 序 | 任务 | 依据 | 最终状态 |
|---|---|---|---|
| 1 | 处理 `build_engine` 默认引擎 v52→v53 的静默变更 | §9.2 | ✅ **已完成并实测通过**（详见 §9.5） |
| 2 | `requirements.txt` 独立提交（Python 3.15 适配，勿并入 AST 线） | §9.3 | ✅ **已完成**（`defae3f`） |
| 3 | `.arts/` 入 `.gitignore` | §9.3 | ✅ **已完成**（`git check-ignore` 验证通过） |

> **实际采用方案 A+B 组合**：默认值回滚 v52（方案 A）+ 4 个脚本显式切 v53 并改 tag（方案 B）。
> 阻塞已解除，本文档标 ✅ END。**§9.3 的两项收尾卫生现已全部清干净。**


### 9.5 ✅ §9.2 修复的实测复验（2026-11-13 06:25，`aafa953`）

逐条跑代码验证，全部通过：

| 验证项 | 命令/方式 | 实测结果 |
|---|---|---|
| 默认值已回滚 | `inspect.signature(build_engine).parameters['engine'].default` | **`'v52'`** ✅ |
| 传退役引擎明确报错 | `_resolve_engine('v51')` / `('v52')` | 均 `ValueError: engine='v52' 已退役…请改用 'v53'` ✅ |
| v53 可用 | `_resolve_engine('v53')` | `OK GPEngineV53` ✅ |
| **默认路径真实行为** | `build_engine({}, None, population=10, generations=1)`（不传 engine） | **明确抛 ValueError**，不再静默跑 v53 ✅ |
| 4 脚本已显式传参 | 读 `exp1/01-a`·`01-b`、`exp2/01-a`、`exp3/01-a` | 均 `engine='v53'` ✅ |
| tag 已改 | 同上 | `exp1-01a-gpv53`、`exp1-01b-lambda08-gpv53`、`exp2-01a-gpv53`；`exp3-01a-{TARGET}`（原无 gpv52 字样，无需改）✅ |
| **对照链未断** | `grep` 下游读取 | `exp4/01-a` 仍读 `exp1-01a-gpv52.json`，该文件**仍存在**（实测 `exp1/output/` 下）；`exp1-01a-gpv52.json`、`exp2-01a-gpv52.json` 均未覆盖 ✅ |
| 语法 | `py_compile` 5 个文件 | 全通过 ✅ |
| 过程卡 | `mem_check AI_tez2 --date 2026-11-13` | **FAIL 0 / WARN 0**，4 张当日卡齐全 ✅ |

> **额外核查（排除误报）**：`grep build_engine(` 还命中 `exp7/13-a-价格变换基座.py:146/176`，
> 但那是**本地函数 `_build_engine`**（直接构造 `GPEngineV53`，不走 `shared.build_engine`），
> 非同一函数 ⇒ **不是遗漏，无需处理**。
>
> ⇒ **§9.2 阻塞完全解除，且未引入新问题。**



---
---

## 附：三份提示词的完整脉络

| 文档 | 缺陷 | 层次 | 状态 |
|---|---|---|---|
| `ast修复提示词.md` | `**` 底数钳位（`x**2` 退化为常数） | AST 求值层 | ✅ **END** 已修 `433bd6d` |
| `ast修复提示词02-NaN语义.md` v4 | `nan_to_num` 后算顺序统计量 | 信号消费层（1D 时序） | ✅ **END**（P0 范围；7 处已修 + 验收；⚠️ 闭环见本文档 §1.4） |
| `ast修复提示词02-NaN语义-勘误清单.md` | 对提示词02的施工前纠偏 | 文档核对 | ✅ **END**（E1–E6 + R1–R5 全部被吸收） |
| **本文档 #3** | 同类残留 8 处 + `nan_policy` 声明 + 回归白名单 | 项目侧 / 元数据 / 测试 | ✅ **END**：8/8 施工 + 独立审核全 PASS + §8 四项已复验 + §9.2 默认引擎静默切换已修复 |

**共同原则**：NaN 在"参与统计"之前必须保持 NaN；只在"最终输出信号"时决定如何处置。

---

## 附二：本轮复核的取证方式（便于他人复现，2026-11-12 23:06）

| 结论 | 取证命令 / 脚本 |
|---|---|
| §2 施工前 0/8，无额外漏项 | `python AI_zeshi_null/exp6/11-a-NaN残留全库扫描.py`（全工作区 7 行窗口扫描，`TOTAL 32`，其中真缺陷 = 本文 8 处） |
| **§2 施工后 8/8** | `grep -rl nan_aware --include=*.py AI_tez AI_tez2` → **8 个文件**；`tmp/verify_nan_aware_batch1.py` / `batch2.py` → False 分支逐位一致 |
| `nan_aware` 未落地 | `grep -r "nan_aware" --include=*.py .` → 零命中 |
| §4 全绿 | `cd ft2 && python -m pytest utils/ast/v4/regression_test.py -q` → **58 passed** |
| §3 talib 行为 | `gap=150/200/300 × per=10/20` → `first_recover` 恒 `= gap + period`；`gap=395` → 缺口后有效 0（尾部缺口） |
| §3 全原语声明一致（决定性） | `python AI_yinzi/tech01/15-a-nan_policy一致性核查.py` → **95 条声明 0 条不符**；`segment` 档 11 条尾部有效全 1.00 |
| §3 off-by-one 撤回 | `per=20, gap=200` → 缺口后 NaN 数 **19**（= period−1，不含缺口自身）← 原注释正确 |
| §1 验收仍有效 | `python AI_zeshi_null/exp6/10-a-P0修复验收.py` → `总判定: 全部通过 ✔` |
| §1 闭环缺口 | `git -C AI_tez status --short` / `git -C AI_tez2 status --short` → 均为 `M` 未提交；`python tools/mem_check.py AI_tez --date 2026-11-12` → FAIL |
| v4 内核零改动 | `git -C ft2 status --short` → 仅 4 份提示词文档 + `requirements.txt`，`utils/` 下无改动 |


---
