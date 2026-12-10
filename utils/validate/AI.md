# utils/validate — 检验严谨性模块 AI 助手指南

> **版本：v1 | 文档更新：2026-10-23**
> **来源**：`team_test1`（已归档实验项目）exp1 的 01-d/01-e/01-f/01-g 四轮实证。01-d 曾给出"看起来非常稳定"的结论，
> 后来被证明是**假象**。本模块即把那次的教训固化成框架能力，不让它再发生。

## 模块定位

**把"搜索结果是否可信"的检验标准化。**

```
搜索器（GP / MCTS / 人工假设）    → 目标是「找到」，倾向过拟合
    ↓ 产出候选
utils/ic                          → 统一 IC 口径（IC / ICIR / 衰减 / 分年度）
utils/validate（本模块）           → 查检验的「严谨性」（样本量 / 多重比较 / 安慰剂 / 自相关）
    ↓
Report（三态：PASS / FAIL / UNDECIDABLE）
```

`utils/ic` 与 `utils/validate` **独立、可叠加**：先用 `utils/ic` 统一口径，再用本模块查严谨性。

## 🔴 铁律（违反后果严重）

### 铁律 1：本模块禁止出现在 GP/MCTS 的适应度路径上

判据一旦进入目标函数，**搜索器就会学会讨好它** ——
"看起来稳健"会被搜出来替代"真稳健"。

已有证据：Granger 作 GP 门禁与样本外 SR **稳健负相关**（原分析文档已归档、不在本仓库）。

⇒ 本模块只做**事后检验**，永不参与搜索。

### 铁律 2：UNDECIDABLE 不得视为通过

三态必须可分辨：`PASS` / `FAIL` / `UNDECIDABLE`。
`UNDECIDABLE`（数据不足以判定）**不是** PASS —— 这是"缺陷隐身器"的典型形态。
`Report.verdict` 已强制：无 FAIL 但有 UNDECIDABLE → `INCOMPLETE` → `assert_passed()` 拒绝。

### 铁律 3：强制报告三件套，缺一项即报告不完整

| 项 | 回答什么问题 |
|---|---|
| ① 样本量 | 这条结论建立在多少观测上 |
| ② 检验次数 | 在多少候选/组合上做的选择（决定多重比较校正强度） |
| ③ 临界值依据 | 判定用的阈值从哪来（教科书 / 自校准 / 领域约定） |

`Report.missing_required()` 自动检查，`print()` 会显式警告。

## 为什么值得独立成模块

`team_test1` 的 01-d 曾报出：

> "缩量上涨更强，t = −2.07 ~ −2.9，三窗口同号，8/9 年为负"

看起来非常稳定。**实际是假象**，来自三处**与领域无关**的通用问题：

| # | 缺陷 | 实测影响 |
|---|---|---|
| ① | 条件掩码把截面砍半 → 每层只剩 1 个行业（层均值 = 单标的噪声） | t 从 −2.068 → **−0.856** |
| ② | 6~15 次检验未做多重比较校正 | BH 校正后 **0/6 显著** |
| ③ | `\|t\|>2` 阈值偏松（本流程实测假阳性率 6~8%，名义 5%） | 阈值应为 **2.09~2.235** |

这三样**任何分层检验都会遇到**，与"量价关系"毫无关系 ⇒ 应固化进框架，而非散落在各探索脚本里。

## 排序：四个校正的优先级（实测）

| 校正 | 解决什么 | 实测影响 | 优先级 |
|---|---|---|---|
| **每层样本下限** | 小样本层噪声 | **大**（t 从 −2.068 → −0.856） | 🥇 |
| **多重比较（BH/Bonferroni）** | 多次检验膨胀 | **大**（0/6 显著） | 🥈 |
| **安慰剂校准** | 阈值偏松 | **中**（2.0 → 2.23） | 🥉 |
| **Newey-West** | 残差自相关 | **小**（<10%） | 4 |

> ⚠️ 不要被"要做 NW"的教科书直觉带偏 —— 这项在本类数据上影响最小。
> 最该先做的是**样本量下限**。

## 快速上手

```python
from utils.validate import (check_sample_adequacy, check_multiple_comparison,
                            check_placebo_threshold, check_autocorrelation,
                            calibrated_threshold, Report)

rep = Report('方案X 候选检验', context={'panel': '31 SW L1', 'span': '2019-2026'})

# ① 样本量（含掩码削减与每层样本下限）—— 最先做，性价比最高
rep.add(check_sample_adequacy(factor, mask=cond_mask, layers=5, name='factor_A'),
        name='sample')

# ② 安慰剂校准：先拿阈值，再判显著性
pl = check_placebo_threshold(returns_next, mask=cond_mask, layers=5)
rep.add(pl, name='placebo')
t_crit = calibrated_threshold(pl)              # 用校准值，不用 1.96

# ③ 多重比较（把所有看过的 t 统计量一次交进来）
rep.add(check_multiple_comparison(t_list, labels=names), name='multcomp')

# ④ 自相关诊断（低优先级，但报告里要有）
rep.add(check_autocorrelation(layered_diff_series), name='acf')

rep.finalize(t_crit_used=t_crit, t_crit_source='placebo 95% 分位')
rep.print()
rep.to_json('output/validate_report.json')
rep.assert_passed()                            # 自动化脚本用
```

## API 速查

### 基础统计

| 函数 | 签名 | 说明 |
|---|---|---|
| `newey_west_se` | `(x, lag=None) -> (se, lag)` | NW HAC 标准误，Bartlett 核，`lag=floor(4*(T/100)^(2/9))`（NW 1994） |
| `tstat_with_nw` | `(x, lag=None) -> dict` | 同时给 `t_naive` 与 `t_nw`，附 `mean/n/lag/se_*` |

### 检查项（统一返回 `_res` 结构）

| 函数 | 抓什么缺陷 | 关键 metrics |
|---|---|---|
| `check_sample_adequacy` | 截面被掩码砍半 / 每层只剩 1~2 个标的 / 天数不足 | `usable_days` `median_cross_n` `min_layer_p5` `frac_days_layer_short` `mask_attrition` |
| `check_multiple_comparison` | 只看过一次 α=0.05 | `n_tests` `n_sig_uncorrected` `n_sig_bonf` `n_sig_bh` `bh_thresholds` |
| `check_placebo_threshold` | 阈值用教科书 1.96 | `fp_rate_at_2` `crit_95` `crit_99` `n_sim` |
| `check_autocorrelation` | 残差自相关被忽略 | `acf` `lag1` `suggest_nw` |

### 报告层

| 方法 | 说明 |
|---|---|
| `Report(title, context)` | 建报告 |
| `.add(result, name=None)` | 加一项（接受 dict 或 `CheckResult`） |
| `.finalize(t_crit_used=, t_crit_source=)` | 定稿，声明临界值依据 |
| `.verdict` | `EMPTY` / `FAIL` / `INCOMPLETE` / `PASS` |
| `.missing_required()` | 返回缺失的强制报告项列表 |
| `.to_dict()` / `.to_json(path)` | 结构化输出 |
| `.print()` | 带标记的文本报告 |
| `.assert_passed(allow_undecidable=False)` | 断言式接口，默认不允许 UNDECIDABLE 通过 |

### 常量

| 常量 | 默认 | 含义 |
|---|---|---|
| `MIN_PER_LAYER_DEFAULT` | 4 | 每层每日最少标的数 |
| `PLACEBO_N_DEFAULT` | 200 | 安慰剂模拟次数下限（<200 分位不稳会报警） |
| `MIN_T_FOR_NW` | 20 | 少于该样本量不做 NW（方差估计不可靠） |

## 关键设计决策

### 1. 安慰剂必须是「噪声因子 × 打乱时序的真实收益」

```
✅ 正确：噪声因子 × 打乱时序的真实收益
        → 保留收益的边际分布（厚尾、波动聚集）
        → 破坏"因子→收益"的真实联系

❌ 错误：噪声因子 + 真实收益（不平移）
        → 因子分布不真实 → 高估假阳性率（实测 8.0% vs 正确 6.0%）

❌ 严重错误：让因子当收益
        → 恒等式，t → ∞
        → 实测假阳性率 100.00%、阈值 223.594（见下方"踩过的坑"）
```

### 2. 校准阈值 ≠ 教科书 1.96

本流程（分层 + 条件掩码 + 小样本层）实际噪声特性与 i.i.d. 不符，
实测 `|t|>2` 假阳性率 **6~8%**（名义 5%），经验 95% 分位 **2.09~2.235**。

⇒ **所有判定必须用 `calibrated_threshold(placebo_result)` 的返回值。**

### 3. `check_placebo_threshold` 必须显式传 `returns`

初版把噪声因子本身当"收益"用 → L5 均值 − L1 均值恒等于层间距 → 必然为正。
现在 `returns` 是必填参数；若逻辑上无法提供真实收益，请返回 `undecidable=True`，**不要伪造**。

### 4. `layers` 的切层公式

```python
lay = np.minimum((rk - 1) / (n / K), K - 1).astype(int)
```

穷举验证（n=8..32，K=3/5）**无空层**。分档后**必须断言每档 `n>0`** ——
曾因分位数边界写反导致中间两档样本为 0，静默输出 `nan%` 不报错。

## 踩过的坑（写代码时注意）

| 坑 | 现象 | 根因 | 修法 |
|---|---|---|---|
| 分档边界写反 | 中间两档 n=0，输出 `nan%` **不报错** | 手写分位数边界 | 改 `np.argsort` + `np.array_split`，并断言每档 n>0 |
| 安慰剂自指 | 假阳性率 100%、阈值 223 | 因子当收益 | 要求显式传 `returns` |
| `except Exception` 兜底 | 失败行与真实 0 无法区分 | 异常被吞 | 本模块不吞异常：无法判定 → `undecidable=True` |
| 判定项"同号"未标方向 | PASS 但实际是**同负** | 布尔语义含糊 | 拆为"方向正确"与"方向同号"两个独立位 |

## 与其它模块的分工

| 模块 | 管什么 | 不管什么 |
|---|---|---|
| `utils/ic` | IC 口径统一（怎么算 IC） | 算出来的 IC 可不可信 |
| `utils/validate`（本模块） | 检验严谨性（可信度） | 领域知识、IC 口径 |
| `factor/v5/validator`（历史，已随 v5 删除） | 因子工程内的 IC 实现 | 通用严谨性 |
| GP/MCTS fitness | 搜索目标（最大化） | **禁止调用本模块** |

## 当前状态与后续

**已落地**：`statistics.py`（通用层）+ `report.py`（报告层）+ `__init__.py`（入口 + 用法）

**已在 `team_test1` 侧复现验证**（模块独立复现了 01-d 的两个缺陷）：
```
[样本量] 01d_仅上涨: 1307/1974 日可用 (66.2%)，截面中位 20，每层中位 4.0，最少 P5=1
  WARN: 46.4% 的交易日的某层标的数 < 4 —— 层均值被少数标的代表，t 统计量会被系统性放大（01-d 即此坑）
[01d流程] 200 次安慰剂：|t|>2.0 假阳性率 6.00%（名义 5%），经验临界值 95%=2.235
[01g六检验] 6 次检验：未校正显著 2 项，Bonferroni(α=0.0083) 0 项，BH 0 项
```

**未做（下次接续）**：
- `team_test1/shared/prior_check.py`（历史实验项目，已归档）的 D 项（截面样本量）需补"每层下限"
- 项目侧 `探索记录.md` 中 01-d 结论需标注"已由 01-g 推翻"
- 待裁决：01-d"跌+放量→超跌反弹" vs 01-g"下跌域内高量能→后续更弱"（口径不同，需统一口径的专门检验）
