# AST 修复提示词 #3 —— 第二批 P0 + `nan_policy` 声明修正 + 第一批验收状态

> **文档性质**：缺陷报告 + 修复规格（供 codebuddy 执行）
> **提交日期**：2026-11-12
> **前序**：
> - `ast修复提示词.md` —— 缺陷 #1 `**` 底数钳位 → ✅ **已修复（`433bd6d`）**
> - `ast修复提示词02-NaN语义.md` v4 —— 缺陷 #2 NaN 语义 → ✅ **第一批 P0 已修复并验收通过**
> **本文档范围**：① 第二批 P0（4 处同类残留）② `nan_policy` 声明修正（2 处）③ 回归测试白名单
> **取证脚本**：`AI_zeshi_null/exp6/10-a-P0修复验收.py`（验收）
>              `AI_zeshi_null/exp6/09-a-P0真实口径重测.py`（量化）

---

## 0. 状态总览

| 批次 | 内容 | 状态 |
|---|---|---|
| 缺陷 #1 | `**` 底数钳位（AST 求值层） | ✅ **已完成** `433bd6d` |
| 缺陷 #2 第一批 | 6 处 `nan_to_num` + 统计量（AI_tez/exp12、AI_tez2/exp6-11-c） | ✅ **已完成 + 验收通过**（见 §1） |
| 缺陷 #2 第二批 | **4 处**同类残留（AI_tez2/exp1·exp3·exp4、AI_tez/exp13） | ⬜ **本文档主要内容，待修** |
| 声明修正 | `linearreg` / `tsf` 的 `nan_policy` 标错 | ⬜ **待修**（见 §3） |
| 回归白名单 | `test_all_primitives_no_permanent_poison` 误报 | ⬜ **待修**（见 §4） |

> **⚠️ 重要结论：AST v4 引擎本身无缺陷，不要改 v4 求值/编译内核。**
> 依据见 §3.1（三层验证）。

---

## 1. 第一批 P0 —— 完成标记与验收结果（供 harness 归档）

### 1.1 已完成清单（6 处）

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

---

## 2. 第二批 P0 —— 4 处同类残留（待修）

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

---

## 3. `nan_policy` 声明修正：`linearreg` / `tsf` 标错

### 3.1 先明确：**AST v4 引擎无缺陷，不要改 v4 内核**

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

### 3.2 修正内容

`utils/ast/core/declarations.py`：

| 原语 | 行 | 现声明 | 应改为 | 理由 |
|---|---|---|---|---|
| `linearreg` | **200** | `nan_policy='segment'` | **`'poison'`** | talib 黑盒：period=20 永不恢复；period=10 也晚至 329 |
| `tsf` | **275** | `nan_policy='segment'` | **`'poison'`** | 同上（与 LINEARREG 同实现族） |

```python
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

### 3.3 影响面

`nan_policy` 是元数据字段，消费方：
- `utils/ast/core/data_checks.py`（缺失诊断）
- `utils/ast/v4/regression_test.py::test_all_primitives_no_permanent_poison`（D2 白名单判据）

**改它不会改变任何求值结果**，只影响诊断与测试判据。风险极低。

---

## 4. 回归测试修正：`test_all_primitives_no_permanent_poison`

### 4.1 现状

`utils/ast/v4/regression_test.py::test_all_primitives_no_permanent_poison`
当前 **1 failed**，报：

```
AssertionError: 以下原语中途 1 个 NaN 后未恢复（若属已知 talib 黑盒，登记进
KNOWN_D2_POISON 并说明理由）: [('linearreg', 0.0), ('tsf', 0.0)]
```

**测试本身的设计是对的** —— 它的错误信息已经给出了正确处置方式：
「若属已知 talib 黑盒，登记进 `KNOWN_D2_POISON` 并说明理由」。

### 4.2 修正

```python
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

### 4.3 验收

```bash
cd D:\01-Doc\Quant\ft2
python -m pytest utils/ast/v4/regression_test.py -q
# 期望：62 passed（当前 61 passed + 1 failed → 修后全绿）
```

---

## 5. 兼容性闸门

| # | 自查项 | 第二批 P0 | nan_policy 修正 |
|---|---|---|---|
| ① | grep 全库调用点 | 4 处已列（§2.2） | 2 处声明字段 |
| ② | 影响回测可比性 | **会**（凡经这些函数的 SR）→ 故建议加开关 | **不会**（纯元数据） |
| ③ | 失败形态 | 静默偏移 | 无运行时行为 |
| ④ | 回退成本 | 低（4 个函数体） | 极低（2 个字段） |

**需用户自查的外部调用（第二批 4 处）**：
- `AI_tez2/exp1/02-a-v51冠军astv3交叉检验.py:75`
- `AI_tez2/exp3/01-a-收益目标搜索与分段验证.py:84`
- `AI_tez2/exp4/03-a-收益目标v53重跑.py:69`
- `AI_tez/exp13/02-a-GP搜索择时信号.py:76`

---

## 6. 执行顺序建议

| 序 | 任务 | 风险 | 建议 |
|---|---|---|---|
| 1 | §3 `nan_policy` 声明修正 + §4 回归白名单 | **极低**（纯元数据/测试） | **可立即做**，先让回归全绿 |
| 2 | §2.2 ① `exp1/02-a` | 低（一致性验证用） | 可直接改语义 |
| 3 | §2.2 ④ `exp13/02-a` | 中（GP 适应度） | 建议加开关 |
| 4 | §2.2 ②③ `exp3/01-a`、`exp4/03-a` | **中高（核心臂打分函数）** | **建议加开关**，默认 False |

---

## 7. 不要做的事

1. **不要改 AST v4 引擎**（`v4/compile.py`、`v4/panel_vm.py`、`v4/ir.py`）——
   引擎无缺陷（§3.1），改了会引入新风险。
2. **不要改 `_feature_linearreg` / `_feature_tsf` 的实现**去"修" talib 行为 ——
   那会让 ft2 偏离 talib 对齐口径，且需重跑所有历史结果。
3. **不要把本批修复与前视议题混提交** —— 全样本统计量的前视（§4.5 of 提示词02）
   是**口径选择**，与本批的**实现错误**正交。
4. **不要在提交信息里写"修复后 SR 提升"** —— 本批是修正错误，`ΔSR` 方向随表达式变
   （TotalRet -0.024 / Calmar +0.003），不是系统性提升。

---

## 附：三份提示词的完整脉络

| 文档 | 缺陷 | 层次 | 状态 |
|---|---|---|---|
| `ast修复提示词.md` | `**` 底数钳位（`x**2` 退化为常数） | AST 求值层 | ✅ 已修 `433bd6d` |
| `ast修复提示词02-NaN语义.md` v4 | `nan_to_num` 后算顺序统计量 | 信号消费层（1D 时序） | ✅ 第一批 6 处已修 + 验收 |
| **本文档 #3** | 同类残留 4 处 + `nan_policy` 声明 + 回归白名单 | 项目侧 / 元数据 / 测试 | ⬜ **待修** |

**共同原则**：NaN 在"参与统计"之前必须保持 NaN；只在"最终输出信号"时决定如何处置。
