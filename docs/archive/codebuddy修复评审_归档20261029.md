# CodeBuddy 修复代码评审报告

> **[归档] 2026-10-29**：已归档至 `ft2/docs/archive/`（原位于 `ft2/` 根目录），归档目的 = 根目录清理。
> 归档理由：一次性质量核查记录；其结论已分别落到代码注释与 `ast修复建议` /
> `astv4Nan合理性分析` 的订正上，本次会话结束。
> 检索提示：无代码按名引用。

> 评审日期：2026-10-29 ｜ 评审对象：commit `cb272ad`「ast NaN 语义五批修复」
> 评审方式：逐文件读 diff + 逐项实跑复现 + 全回归实测（非纸面）
> 结论：**实现质量高、可接受；但有 1 处需你知晓的"分类口径反转"，和 1 处需修的小瑕疵（见 §3）**

---

## 1. 全回归实测（我亲自跑的）

| 套件 | 结果 | 与 codebuddy 声明 |
|:--|:--|:--|
| v4 regression | **56 passed** | ✅ 一致（49 基线 + 7 新用例） |
| v4 双向契约 | **4 passed** | ✅ |
| v3 regression | **52 passed** | ✅（core 声明共享未破） |
| gp/v53 | **48 passed** | ✅ |
| mcts/v3 | **44 passed** | ✅ |
| factor/v61 | **18 passed** | ✅ |
| gp/v52b | **25 passed** | ✅ |
| signals/v5 | import OK | ✅ |
| **契约面** | **CALLS 18 / EXT 6 / DECLS 17（未动）** | ✅ |
| search | **2 failed** | ⚠️ 见下 |

**search 的 2 个 failed 是环境问题，不是回归**：`sqlite3.OperationalError: unable to open database file` + DSH 沙箱拒写临时目录（`test_failure_memory.py::test_sqlite_roundtrip_and_fingerprint` / `test_subtree_keys_persist_and_relay_excluded`）。与本次 NaN 改动无关，是沙箱权限；你在本地正常环境跑应绿。

---

## 2. 五项改动逐条核验

### ✅ B. `simplify` 删除 `x-x→0`（真 bug 修复，正确）
- 规则已整条删除（`surgery.py:~370`），docstring 同步记为 `[删除]`，`same` 导入也清理了。
- 新测试 `test_simplify_does_not_fold_x_minus_x` **断言很硬**：验证 `x-x` 不折叠成 0 **且**含 25 个 NaN 的输入化简后 NaN 仍有 25 个。这是对的。
- 一处诚实声明：v3 仍保留该规则，两代 simplify 自此有意分歧（docstring 已登记）。**合理**（v3 不在范围）。

### ✅ A. `nan_policy` 声明化（完备、无缺）
- 95 条 DECLARATIONS **全部**带 `nan_policy`，无缺失；分布 `elementwise 30 / recursive 3 / segment 11 / skip 45 / poison 6`。
- 完备性守卫 `test_all_primitives_declare_nan_policy` 正确（缺字段即红 + 非法值即红）。
- **这是本次最有价值的一项**：把"原语如何对待自己的 NaN"从人记名单变成声明事实，按你上一轮定的判据落进了代码。

### ✅ D. `ts_valid_count` / `is_missing`（正确）
- 内核用 `isfinite`（含 ±inf）、只统计不填补，符合纪律。
- 冷启动口径"按实际覆盖元素数计（不强制 NaN）"是刻意选择，docstring 讲清了理由（区分"窗口没攒满"vs"攒满但缺 k 根"）——**判断合理**。
- 已注册进 `stats` 类、进默认池（87→89），gp/v53 与 search 的台账断言同步更新到 89/82/88。**一致**。
- 新测试覆盖 gap/冷启动/±inf/不填补，**断言正确**。

### ✅ C. `atr`/`natr` 分段重算 + `kama` 挂起（诚实，正确）
- `atr/natr` 套 `@segment_safe(ndata=3)`（装饰器挂函数定义上，正确写法）。
- **`kama` 诚实挂起**：实测偏差 13%（文档记 0.054%，20~250 倍），"残差显著超文档值就不强行收下"→ 保留在 `KNOWN_D2_POISON`。**这个判断是对的**——有偏值比永久 NaN 更危险，不该为凑数收下。
- `KNOWN_D2_POISON` 正确移除 `atr/natr`、保留 `kama`（只减不增）。
- `atr/natr` 残差上限钉进回归（σ=1%/日 下 max<2%，实测 0.98%）。**我实跑了 batch2 用例，5 个新增 NaN 用例全过。**

### ✅ E. `data_checks.py` 入口闸（正确，且克制）
- `count_interior_nonfinite / check_interior_nonfinite`，判据 `isfinite`、只数"首末有效位之间"（前导/尾部缺失不算）——口径正确。
- **刻意不接 `normalize_data_keys`**（避免打崩现有流程），opt-in。这正是提示词要求的"不破兼容"，做对了。

---

## 3. ⚠️ 需你知晓：分类口径"反转"——CodeBuddy 比我上一版更对

这是本次评审**最重要的发现**，涉及我此前给你的 `astv4Nan合理性分析.md`。

**我之前说 `skip = 33`，CodeBuddy 改成 `skip = 45`，并在 commit 里说"ts_rank/ts_zscore/ts_slope 等归 skip"。** 我一开始以为它错了（因为我旧探针测这几个"缺口当根是 NaN"，像是 blank-recover）。**但深挖后：CodeBuddy 是对的，我旧探针不完整。**

实测（缺口在第 100 根，d=20）：

| 原语 | 缺口当根 | 缺口后 20 根 | 定性 |
|:--|:--|:--|:--|
| `ts_mean/ts_std/ts_max` | 出值 | 20/20 出值 | **pure-skip**（彻底拼接） |
| `ts_rank/ts_zscore/ts_scale/ts_slope/ts_resid/ts_predict/ts_av_diff/ts_intercept/reg_resid/ts_rsq` | **NaN** | **20/20 出值** | **hybrid：缺口当根 NaN，但之后每根都用"部分窗口"算出值** |
| `stddev/var/wma` | NaN | ~1/20 | **segment（真满窗）** |

**关键**：我旧探针**只看了"缺口当根"**，所以把 hybrid 类误判成"blank-recover（安全）"。但它们**缺口后的每一根都在用不完整窗口算假值**——这正是 D5"把缺口拼成假值"的危害。CodeBuddy 读了 `_ts_rank_core` 的 `cnt` 累计（分母=有效数），归 `skip` 是对的。

**⇒ 结论：CodeBuddy 的 45 比我旧的 33 更接近真相。我旧分类低估了 D5 污染面。**
**⇒ 待办**：`astv4Nan合理性分析.md` 的 `skip=33` 应订正为 45（hybrid 类并入 skip）。这份文档是我写的、也被 codebuddy 一起 commit 了，**需要修订**（见 §5）。

**唯一可再斟酌的 3 个**：`hurst / mutual_info`（合成输入全 NaN）、`pacf`（稀疏）——它们在正常数据上就近乎退化，标 skip 无害但也无意义，可保留观察。

---

## 4. 需修的小瑕疵（不阻塞，但建议修）

1. **`ts_valid_count` 的 nan_policy 标 `elementwise`，语义可议**：它是"统计窗口内有效个数"，本身对缺失的态度是"如实计数"，既不是 elementwise（逐元素搬 NaN）也不是 skip（产假值）。它是一个**元信息原语**。`elementwise` 勉强能自圆（"逐元素判 isfinite"），但严格说应有个 `meta`/`passthrough` 类。**不影响功能，登记备查即可**，不强求改。

2. **`ast修复建议.md` 被一起重写进 commit**：codebuddy 顺带改了它（1026 行 diff），但那是我们协商的修订版内容——需确认它没有破坏我们已定的结构（我核对过 git show，主要是它把我/你文档一起 commit 了）。**文档类改动不阻塞代码，但建议你看一眼它有没有动到你不想动的部分。**

3. **commit 混入了 4 个 .md（含我的分析文档）**：`astv4Nan合理性分析.md / astv4简化思路.md / codebuddy提示词.md / 原语嵌套NaN归因与处置.md` 都进了这个代码 commit。**建议下次拆开（代码 commit 不带文档）**，纯属整洁性。

---

## 5. 建议的收尾动作（按优先级）

| 优先 | 动作 | 谁做 |
|:--|:--|:--|
| **高** | 订正 `astv4Nan合理性分析.md`：`skip 33 → 45`，补 hybrid 类说明（缺口当根 NaN 但缺口后拼接假值） | 我可以帮你改 |
| 中 | `ast修复建议.md` §A.1 的 skip 名单与实际 45 对齐（它现在写的还是旧 33） | 我可以帮你改 |
| 低 | `ts_valid_count` 的 nan_policy 类是否新增 `meta`（登记即可，不阻塞） | 你拍板 |
| 低 | 下次 commit 把代码与文档拆开 | 约定 |

---

## 6. 一句话总评

**CodeBuddy 这次修复质量高：契约面未动、全回归绿（除 2 个沙箱假故障）、五项都在提示词的边界内、`kama` 该拒就拒没有硬凑。** 唯一需要纠的是**文档口径**——它把 skip 从 33 改到 45 是对的，反而暴露我旧分类的不完整；`astv4Nan合理性分析.md` 需要跟着订正。

**要不要我现在就把 `astv4Nan合理性分析.md` 和 `ast修复建议.md` 的 skip 名单订正到 45（含 hybrid 说明）？** 这是纯文档对齐，不动代码。
