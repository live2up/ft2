# notebook修复意见.md · 审核报告

> **状态：已被 v2 修复意见吸收，并已按复核结果二次修正（见文末「修订记录」）。**
> **审核对象**：`notebook/notebook修复意见.md`（2026-12-07，243 行）
> **审核方式**：逐条回源核对（`min_pyecharts.py` / `cell.py` / `notebook.py` / `notebook3D.js`）+ 实测复现（只读，脚本落在 `tmp/`，未改动任何源码）
> **结论**：**根因判断成立、P0 是真 bug 且已精确复现**；但**建议补丁存在两处必须修正的缺陷**（单图路径回归面 9/9、同类 bug 漏修 2 处），回归用例设计也有一处会导致假通过的陷阱。下文按"可直接采纳 / 必须修改 / 遗漏项"分类。
>
> ⚠ **文末「修订记录」有 4 处自我更正**（`dataZoom` 影响判定、`title` 处理、`量化复盘` 路径、`DEADENDS.md`），执行时以修订记录为准。

---

## 0. 总体判定

| # | 原文问题 | 根因判断 | 补丁正确性 | 级别建议 |
|---|---|---|---|---|
| 1 | P0 Grid 子图 `yaxis_opts` 错挂 | ✅ **成立，已复现** | ⚠️ **有回归**（见 §2.1） | **P0 保持** |
| 2 | P1 Grid tooltip 不联动 | ✅ 成立 | ⚠️ 合并式建议正确，但**前提描述有误**（见 §3.2） | P1 保持 |
| 3 | P1 `axispointer_opts` 被静默忽略 | ✅ 成立（实测确认） | ⚠️ **补法不足**，照做会产生非法键（见 §3.3） | P1 保持 |
| 4 | P1 CDN `@master` | ✅ 成立 | — | P1 保持 |
| 5 | P2 `AI.md` 旧口径 | ✅ **成立，已实测证实**（见 §4.1） | — | P2 保持 |
| 6 | P2 JS 文件头 changelog / 分区索引 | ✅ 成立，且**行号表已过期**（见 §4.2） | — | P2 保持 |
| 7 | P2 xAxis 比较假阴性 | ✅ 成立 | — | P2 保持，且**范围比原文更宽**（见 §3.5） |

**另有 4 项原文未列出的同源缺陷**（其中 2 项是同一条压缩逻辑造成的、比 P0 更容易踩到）：见 §5。

---

## 1. 已复核无误的部分（可直接采纳）

### 1.1 根因定位完全正确 ✅

原文 §1.2 的三步链条**逐条实测成立**。我在 `tmp/_audit_grid_yaxis.py` 复现，输出与原文给出的 `[{"min": 0, "max": 100, "gridIndex": 0}, {"gridIndex": 1}]` **逐字符一致**；三子图"仅中间设"也得到原文所述结果。

关键补充证据：错位**不是** `_preserve_grid_structural` 主动"按 gridIndex 错挂"造成的 —— 是 `_diff_config_list` 先压缩、`_preserve_grid_structural`（`min_pyecharts.py:586-598`）再按**下标**回填。原文对机制的描述准确，且明确否定"按 gridIndex 错挂"这一误判，这点写得好。

### 1.2 拒绝"每次 append 完整对象"的判断正确 ✅

原文 §1.3 末尾"不建议每次 `append(item)` 完整对象"——正确。实测 baseline 里单个 `yAxis` 项有 **23 个字段**，退回全量会显著推高 option 体积。

### 1.3 行号引用全部准确 ✅

抽查全部命中：`min_pyecharts.py:151-170`（`_diff_config_list`）、`:555-616`（`_preserve_grid_structural`）、`:87-94`（`_DATA_PATHS`）、`:268/288`（`axispointer_opts` 映射）、`:293-302`（`_REACTIVE_OPT_MINIMAL`）、`cell.py:107-121`（`_create_opts`）、`:763-768`（`global_opts_keys`）、`notebook.py:473`（`_CDN_PREFIX`）、`template/notebook.html:58`。JS 侧 `notebook3D.js:2012` / `:1842` / `:2014-2022` 亦准确。

### 1.4 `AI.md` 过期判断成立 ✅

原文 §5.2 称 `AI.md:472-476`「`min_/max_` 目前不透传」已过期 —— **实测证实**：

```
单图 MinLine.set_global_opts(yaxis_opts=opts.AxisOpts(min_=0.9))
  → 输出 yAxis = [{"min": 0.9}]        # 确实已透传
```

`composeOption`（`notebook3D.js:596-602`）+ `applyDefaults`（`:582-591`）确于 v2.9 落地（提交 `f02ec77`）。这条旧口径确实会误导排查，值得单独列一条 P2。

---

## 2. P0 补丁复核 —— 必须修改

### 2.1 ⛔ 原补丁会破坏**单图**路径（9/9 场景输出变化）

原文补丁在 `parent_path in (('xAxis',), ('yAxis',))` 时**无条件** `append({})`。但 `_diff_config_list` 是**三处共用**的通用函数（`min_pyecharts.py:118`），单图路径 `minimize_option`（`:463-485`）与 `MinChart.dump_options_dict`（`:407-416`）同样经过它。

实测（`tmp/_audit_single_regression.py`，走真实 `CellBuilder.chart()`）：

| 图型 | 数据 | 改前 `yAxis` | 文中补丁 | 窄化补丁 |
|---|---|---|---|---|
| line/bar/area/scatter/kline | 单系列 | `None`（无该键） | **`[{}]`** | `None` |
| line/bar/area/scatter | 双系列 | `None` | **`[{}]`** | `None` |

即 **9/9 单图场景都凭空多出 `"yAxis": [{}]`**。危害：
- `{}` 里**没有 `type`** —— `_preserve_structural` 只补 `type` 之外的字段（`:138`），手工验证 `_preserve_structural({'yAxis':[{}]}, {'yAxis':[{'type':'value',...}]})` 会补成 `{'type': 'value'}`，但在真实 `dump_options_dict` 流程里输出就是 `[{}]`。
- 体积净增 15 字节/图（178 → 193），且**所有历史单图报告的输出都变**，与原文 §1.3「正常场景最终输出不变」的断言相反。

### 2.2 ⛔ 同类 bug 漏修：`grid` 数组错位（比 P0 更容易踩到）

同样的压缩发生在 `grid`（原文未提）。`grid[0]` 与 baseline 完全一致时会被丢弃，`grid[1]` 的差异**回填到 `grid[1]`**（`_preserve_grid_structural:606-614` 按 `current_grids[i]` 对齐 `result['grid'][i]`，但 `result['grid']` 已压缩）—— 实测真实可达：

```
# 公开用法 AI.md §5：nb.pyecharts(Grid)，子图1 用默认位置、子图2 指定 top=60%
改前: grid[0] = {"top":"60%","height":"30%"}, grid[1] = {"top":"60%","height":"30%"}   ← 两子图重叠
改后: grid[0] = {"containLabel":false},       grid[1] = {"top":"60%","height":"30%"}
```

**这是"两个子图叠在同一个位置"**，比 P0 的轴裁切更直观。原文 §8 Q2 问的正是这个，但 §1.3 的补丁只覆盖 `('xAxis',), ('yAxis',)`，**不修 grid**。

### 2.3 ⛔ 同类 bug 漏修：单图 `extend_axis`（双 y 轴）错位

`extend_axis(yaxis=opts.AxisOpts(min_=-5, max_=5))` 的第二轴差异同样被压缩到下标 0：

```
改前: yAxis = [{"min": -5, "max": 5}]          ← 用户意图是轴 1
改后: yAxis = [{}, {"min": -5, "max": 5}]      ← 正确（但需多轴守卫，见下）
```

### 2.4 ✅ 建议的修正补丁

两点改动：**① 补上 `('grid',)`；② 加 `len(current_list) > 1` 守卫**（单轴时不占位，完全消除 §2.1 回归）。

```python
# min_pyecharts.py::_diff_config_list（151-170 行）
# [修复] 2026-12-07 轴 / grid 列表按位置语义：空 diff 也必须占位，
#   否则列表压缩后 _preserve_grid_structural 按下标回填 gridIndex 会错位。
#   ⚠ 仅多轴/多 grid 时占位：单轴列表压缩无副作用，占位会让单图凭空多出
#   {"yAxis": [{}]}（实测 9/9 单图场景输出变化）。
_POSITIONAL_LISTS = (('xAxis',), ('yAxis',), ('grid',))
...
            if isinstance(base_item, dict):
                sub = deep_diff(item, base_item, parent_path)
                if sub:
                    result.append(sub)
                # [修复] 2026-12-07 见上
                elif parent_path in _POSITIONAL_LISTS and len(current_list) > 1:
                    result.append({})
                else:
                    continue
```

### 2.5 ✅ 修正补丁的实测结果（`tmp/_audit_recommended.py`）

15 个场景全量对照（改前 vs 修正补丁后）：

| 场景 | 输出一致 | 说明 |
|---|---|---|
| 单图 line/bar/area/scatter × 单/双系列（8 项） | ✅ 全部一致 | 零回归 |
| `pyecharts-Grid-全默认` | ✅ 一致 | 零回归 |
| `chartg-2子图默认` / `3子图默认` | ✅ 一致 | 零回归 |
| `chartg-2子图仅第二设轴范围（P0 本体）` | 变化 ✅ | 修复 |
| `chartg-3子图仅中间设轴范围（P0 本体）` | 变化 ✅ | 修复 |
| `单图 extend_axis` | 变化 ✅ | 修复 |
| `pyecharts-Grid 混合位置` | 变化 ✅ | 修复 |

**结论：加多轴守卫后，单图/全默认/多子图默认三条路径逐字节不变，只在"部分子图自定义轴"时行为改变** —— 正是原文 §1.3 想要的效果，但原补丁没有做到。

### 2.6 ⛔ 回归用例 3 会导致**假通过**（`_build_grid` 会改写入参）

原文 §1.4 用例 3「两子图都不设 → 输出与修改前逐字段一致」若按常规写法在**同一个 `charts` 对象上连续调用 `_build_grid`**，会得到错误结论 —— 因为 `_build_grid` 会 `kwargs.pop(...)`（`cell.py:754, 768`）**就地清空入参**：

```
cs = [...]; cs[1]['kwargs'] = {'yaxis_opts': {...}}
第 1 次调用后 cs[1]['kwargs'] == {}          ← 被 pop 空
第 2 次调用 → yAxis 已无 min/max，两次输出必然不一致
```

用例**必须每次 `copy.deepcopy(charts)`**（我全部脚本都这么做）。这点建议直接写进用例注释，否则后人复跑必然被误导。

### 2.7 建议补齐的用例（在原文 4 项之外）

5. **单图零回归**：`CellBuilder.chart()` 五种图型 × 单/双系列 → 断言**不存在** `yAxis` 键（守住 §2.1）；
6. **`grid` 错位**：`nb.pyecharts(Grid)`、子图1 默认 + 子图2 `pos_top='60%'` → 断言 `grid[0]` 不含 `top/height`；
7. **`extend_axis` 双轴**：断言 `yAxis[1]` 含 `min/max`、`yAxis[0]` 不含；
8. **`_build_grid` 入参不被污染**：调用两次（各自 deepcopy）输出逐字节一致。

---

## 3. P1 各项复核

### 3.1 ✅ tooltip 不联动 —— 现象与位置正确

`GridChart.buildOption` 确实只设了 `option.tooltip`（`:2012`），全文件仅 `PerfChart:1842` 有 `axisPointer.link`。未提交 diff（10 行）已核对，与 §2.2 一致。

### 3.2 ⚠️ 「payload 可带出 axisPointer」的前提需修正

原文 §2.3 称 `nb.pyecharts` + `axispointer_opts` 路径"可带出 `type:'cross'`"——**机制上成立，但走 `chartg` 不成立**：`chartg` 的 `global_opts_keys`（`cell.py:763-768`）不含 `axispointer_opts`，`kwargs` 里的该键会被**静默遗留**、永远进不了 payload（实测 `'axisPointer' in option → False`）。

所以 §2.3 的合并式补丁**方向正确**（保护 `nb.pyecharts(Grid)` 这条能逃出 axisPointer 的路径），但**理由要改**：它不是"chartg 用户可能已声明"，而是"**pyecharts 原生路径**的用户可能已声明"。这一点直接影响 §2.5 测试用例 3 的构造方式 —— 用 `chartg` 是**造不出**该场景的，必须用 `nb.pyecharts(Grid)`。

同时实测：payload 里的 `axisPointer` 经 `minimize_grid_option` **确实存活**（`{"show": false, "type": "cross", ...}`），所以合并式修正确有必要。

### 3.3 ⛔ `axispointer_opts` 补法不足：只加白名单会产生**非法键**

原文 §3 建议"补齐这两处支持"。**只补 `global_opts_keys` 白名单是不够的** —— 实测：

```
_create_opts 未登记 'axispointer_opts' → 走兜底 `return opts_dict`（cell.py:121）
  → 裸 dict 直接进 set_global_opts
  → dump 出 {"type_": "cross"}     ← pyecharts 前缀键未剥离，ECharts 静默忽略
```

对比正确写法（`_create_opts` 登记 `opts.AxisPointerOpts`）：

```
→ {"show": false, "type": "cross", "triggerTooltip": true, "triggerOn": "mousemove|click"}   ✅
```

**必须两处同改**：`cell.py:107-115` 的 `opts_map` 加 `'axispointer_opts': opts.AxisPointerOpts`，**且** `:763-768` 的 `global_opts_keys` 加 `'axispointer_opts'`。只改后者比现状更糟（现状是静默丢弃，改后是产出坏键让人误以为生效）。

另注：`AxisPointerOpts` 签名是 `type_` 而非 `type`（`opts.AxisPointerOpts(type_='cross')`；传 `type=` 直接 `TypeError`）。文档/示例里写 `type:'cross'` 时要说清这是 **JSON 层**的键名。

### 3.4 ✅ CDN `@master` —— 判断与影响面正确，建议补一条

`notebook.py:473` / `notebook.html:58` 均已核对。补充：`static_prefix` 在 `notebook.html` 里被 **7 个** `<script>/<link>` 引用（`:7-12, :58`），所以"加版本 query"要整体考虑，不能只改 JS 一处 —— 原文只提了 `:58`，实际改点更多。

另外原文说"需要用户明确授权 push 后才可生效"——**准确**，且这是本次审核中唯一必须由用户决策、不能由 Agent 自行推进的项。

### 3.5 ⚠️ xAxis 假阴性范围比原文更宽

原文 §2.4 边界表只列了"对象型 data / NaN"。**实测还有一类**：无 `data` 的轴（`type:'time'` / `'value'`）时 `refData` 为 `undefined`，`Array.isArray` 直接 false → 不注入。这本身安全（不联动），但**如果**改用"按 `.value` 归一化"来修对象型假阴性，就要同时处理"轴根本没有 data"的情况，否则会误判为"x 轴一致"而错配。

建议实现时统一成一个 `normalizeAxisData(ax)` 助手：无 `data` → 返回 `null`（不联动）；有 `data` → `map(v => (v && typeof v === 'object') ? v.value : v)`。

### 3.6 ⚠️ `xAxisIndex:'all'` 在"gridIndex ≠ xAxisIndex"时**不安全**

原文 §8 Q3 问得对，答案倾向"**否**"：`axisPointer.link` 的 `xAxisIndex:'all'` 是按**轴索引**配对的。当前后端 `_build_grid` 恰好满足 `xAxis[i].gridIndex === i`，所以眼下安全；但 `nb.pyecharts(Grid)` 的手工 Grid 不保证这一点（`cell.py` 不校验）。建议加守卫：仅当 `xAxis[i].gridIndex === i`（或两者都缺省）时注入，否则不联动 —— 这与 §2.2 已有的"data 逐项一致"守卫是同一类思路，可合并写在一个函数里。

---

## 4. P2 两项

### 4.1 ✅ `AI.md` 过期 —— 成立，另发现 2 处

原文列的 3 处均成立（`442-443` 共享 xAxis、`472-476` 不透传、`838-843` 缺联动规则）。**补充 2 处**：

- **`AI.md:840`**「Grid 统一 `type='category'`」：`applyGridAxisRules`（`notebook3D.js:747-757`）实际是 `if (!x.type && x.data) x.type = 'category'` —— 是**缺省才补**，用户声明的 `time` 轴会保留。原文口径错误。
- **`notebook.py:176`** docstring 里「所有子图共享 xAxis，独立 yAxis」与 `AI.md:442` 是同一处错误口径，**改文档时要一起改**（否则下次又是"文档 A 对文档 B 错"）。

另：`AI.md:834` 的高度公式 `30×(n-1) + 28×n` 与 `notebook.py:139-141` 的 `gap=30 / legend_h=28` 一致 ✅，无需改。

### 4.2 ✅ JS 文件头索引确实已过期（不止"本次插入 10 行"）

分区索引表（`notebook3D.js:173-182`）声称各分区行号按 v2.9 定稿，但实测当前实际起点已偏移：

| 分区 | 表中行号 | 实际行号 | 偏移 |
|---|---|---|---|
| 第二部分 | 1128-2197 | **1128** | 起点巧合一致 |
| 第三部分 | 2198-2332 | **2208** | **+10** |
| 第四部分 | 2333-2394 | **2343** | **+10** |
| 第五部分 | 2395-2528 | **2405** | **+10** |
| 第六部分 | 2529-2545 | **2539** | **+10** |
| 第七部分 | 2546-2622 | **2556** | **+10** |

（第二~七部分的**终点**也全部需重算；文件实际 2632 行，表里最长写到 2622。）

有意思的是：偏移量正是本次 diff 的 10 行 —— 说明**表格写定时 diff 尚未包含**，即原文 §6.4「本次在 2014 行插入 10 行，后续全部后移」的判断**准确**，但要注意 **changelog 条目（`-- v2.9` 段）也需同步**，原文只提了行号表。

---

## 5. 原文未列出、但同源的 4 项缺陷（建议一并登记）

这 4 项与 P0 **共享同一条压缩逻辑**，修 P0 时应一起覆盖：

| # | 缺陷 | 触发方式 | 建议 |
|---|---|---|---|
| A | `grid` 数组错位 → **两子图重叠** | `nb.pyecharts(Grid)`，前序子图用默认位置 | 补丁加 `('grid',)`（§2.2，已验证可修且零回归） |
| B | 单图 `extend_axis` 双 y 轴错位 | `CellBuilder.pyecharts(Line().extend_axis(...))` | 同上（多轴守卫下自然修好） |
| C | `title` 列表压缩 | `chartg` 仅第二子图设 `title_opts` → 只输出 1 项，标题落到图顶部居中、不区分 grid | 同类；可选修（优先级低于 A/B） |
| D | `axispointer_opts` 裸 dict 产出非法键 `type_` | 只补白名单不补 `opts_map` 的中间态 | 见 §3.3，两处必须同改 |

**免疫项核实**（回应 §8 Q2）：

- `series` ✅ 免疫 —— `_DATA_PATHS` 保护 `('series','data')`，真实 payload 的 series 恒有 `data`；
- `xAxis` ✅ 在 `_build_grid` 路径免疫（恒有 `data`），**但** `nb.pyecharts` 手工 Grid 的 `time`/`value` 轴无 `data` 时**不免疫** —— 实测两轴无 data 且首轴与 baseline 一致时，第二轴的 `name` 会落到下标 0。即**"免疫"的真正原因是 `data` 字段存在，不是"是 xAxis"**；
- `legend` ✅ 免疫（`('legend','data')` 受保护）；
- `dataZoom` ❌ 不免疫（纯配置列表，无 data 保护）。~~但 `chartg` 路径下前端 `GridChart` 会自己重建 `dataZoom`，payload 这份不起作用，故实际影响为零。~~
  **⚠ 此判断已被推翻，见文末「更正 1」**：`GridChart` 确实重建（Grid 路径覆盖），但**单图 `StackedChart`** 的 `composeOption` 既不 patch 也不 defaults `dataZoom` → payload **真实生效**，压缩会让滑块消失。**`dataZoom` 必须纳入 `_POSITIONAL_LISTS`。**

---

## 6. 对原文 §8「请审核方重点回答」的逐条答复

| Q | 答复 |
|---|---|
| **1** | ❌ **不能直接采纳**。`{}` 占位会改变单图输出（9/9 场景多出 `yAxis:[{}]`）。需加 `len(current_list) > 1` 守卫 —— 加后单图/多子图默认/全默认 Grid 三条路径**逐字节不变**（15 场景实测，§2.5）。**另**：`_strip_reactive_opts` 不受影响（它只看 `_REACTIVE_OPT_MINIMAL` 里的 8 个顶层键，与列表压缩无关）；`_preserve_structural` 会正常工作但补不回 `type`（`{}` 场景下无 `type` 可补）。 |
| **2** | ✅ **有**：`grid`（真实可达，两子图重叠，见 §2.2）、`title`（可达但影响轻）。`xAxis`/`series` **部分免疫**：免疫的是 `data` 字段而非列表本身（§5 免疫项核实）。`dataZoom` 不免疫但被前端重建掩盖。 |
| **3** | ⚠️ **当前恰好正确，但无保证**。`_build_grid` 恒满足 `xAxis[i].gridIndex === i`；`nb.pyecharts` 手工 Grid 不保证。建议加 `gridIndex === i` 守卫。 |
| **4** | **保留用户已有 `link`**（原文合并式写法正确）。若用户已有 link 但 x 轴不一致：**尊重用户声明、不再追加自动 link**（用户显式声明优先于引擎默认，与 `applyDefaults` 的既有约定一致）。注意别用 `||` 兜底覆盖空数组。 |
| **5** | ❌ **不建议加 `chartg` 参数**。理由：① 现状 `GridChart` 只在 x 轴全一致时联动，已是"安全默认"；② 加参数会暴露给 `AI.md` 的 `chartg` 签名，与 AGENTS「搜索/配置类参数必须有安全默认」一致但**不必显式**；③ 真正需要的是 `nb.pyecharts` 的逃生口，那条路径用户本来就能写 `axisPointer.link`（且经 §2.3 合并式修正后不会被覆盖）。**默认开 + 可选关闭**若一定要做，用 `notebook3D.js` 侧的一处全局开关，不要动 Python 签名。 |
| **6** | **`export_html` 时复制本地 JS（`local_static=True` 语义）更稳妥**，`?v=commit` 次之。原因：`?v=` 只解决缓存，**不解决"改 JS 后跑旧代码"**——jsDelivr 需 push + purge 才生效，链路长、不可控；而复制本地文件让报告**自包含可复现**，也顺带解决 §4 的"不可复现"。折中：默认仍走 CDN（不改变既有体积/部署习惯），文档明确写"验证 JS 改动必须 `local_static=True`"。 |
| **7** | ✅ **建议登记到 `ft2/审核意见.md`**（该文件存在，234 行）。**不要**登记到 `DEADENDS.md` —— 全库**不存在**该文件（实测搜索 0 命中）。 |
| **8** | 三子图以上 ✅ 已验证（3/4 子图混合类型均正常）；`time` 轴 ⚠️ 见 §5（`nb.pyecharts` 手工 Grid 下不免疫）；空数据 ✅ 安全（`xAxes.length > 1` 守卫）；`xAxis.data` 为 `DateTime` 对象 ⚠️ 会假阴性（§3.5 建议归一化）；`dataZoom` 拖动重复比较 ✅ 可忽略（`buildOption` 只在 `updateChart` 触发，非逐帧）。 |

---

## 7. 验收清单（在原 §7 基础上补充）

原 §7 的 7 项均合理。**建议追加 5 项**（对应本次发现的回归面）：

- [ ] **单图零回归**：5 图型 × 单/双系列 → 输出**不含** `yAxis` 键；
- [ ] **`grid` 数组不错位**：`nb.pyecharts(Grid)` 前序默认 + 后续自定义位置；
- [ ] **`extend_axis` 双 y 轴**范围落在轴 1；
- [ ] **`_build_grid` 入参不被污染**（连续两次调用，各自 deepcopy）；
- [ ] **`axispointer_opts` 全链路**：`chartg(axispointer_opts=...)` → payload 含合法 `axisPointer.type`（非 `type_`）。

---

## 8. 附：审核过程说明

- 全部验证脚本落在 `tmp/`（`_audit_grid_yaxis.py` / `_audit_patch.py` / `_audit_single_regression.py` / `_audit_recommended.py` / `_audit_grid_fix.py` 等，共 15 个），**未修改 `notebook/` 下任何源码**，`git status` 仅有原有的 `M template/js/notebook3D.js` 及未跟踪文档。
- 补丁验证方式：用 `monkeypatch` 替换 `min_pyecharts._diff_config_list` 后跑真实 `_build_grid` / `CellBuilder.chart()` / `CellBuilder.pyecharts()` 路径，**改前改后对照**，非构造桩。
- 环境：`pandas 3.1.1` / `pyecharts 2.1.0` / Windows / Python（工作区默认）。
- 原文 §6（下游 `量化复盘` 脚本）**无法核验** —— 该目录在本仓库内不存在（`量化复盘/exp261207/...` 实测 NOT FOUND）。其中 §6.1 时区建议与 §6.3 `pd.cut` 建议我做了独立验证：`pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)` 正确（pandas 3.1.1 下可用；`tz_convert(None)` 会转成 UTC-naive，**不能用**）；`pd.cut(include_lowest=True)` 确能把 `0.0` 纳入首桶。§6.2 注释格式与 §6.4 抽公共函数的建议属工程惯例，无异议。

---

**建议处置顺序**：§2.4 修正补丁（含 grid）→ 补 §2.6/§2.7 用例 → §3.3 `axispointer_opts` 两处同改 → §3.2/§3.6 前端守卫 → §4 文档同步 → §3.4 CDN 待用户拍板。

---

## 修订记录（2026-12-07 二次复核，以本节为准）

v2 修复意见（`notebook修复意见.md` 修订版，9:56）对本报告提出异议，逐条复核结果如下 —— **4 处需更正，其余维持**。

### 更正 1：`dataZoom` 压缩**真实生效**，应纳入 `_POSITIONAL_LISTS`（原判"影响为零"错误）

原报告 §5 判「`dataZoom` 不免疫，但前端 `GridChart` 会重建 → **实际影响为零**」。**这个判断是错的**，v2 的"部分采纳"才正确。

实测根因：`GridChart` 确实用 `JSON.parse` 直取 payload 后**无条件**赋值 `option.dataZoom`（`notebook3D.js:2126/2128`），所以 **Grid 路径**确实覆盖。但**单图 `StackedChart`** 走 `composeOption`（`:1640`），其 `patch`（`:1610-1634`）与 `defaults`（`:1635-1639`）**都不含 `dataZoom`** → payload 的 `dataZoom` 原样保留、**直接生效**。

实测（`StackedChart` 路径，`series` 带 `stack`）：

```
pyecharts 给两条 DataZoomOpts（首条=默认 20/80，次条 inside 10/90）
  改前 payload dataZoom count = 1   ← 压缩，滑块消失
  纳入 _POSITIONAL_LISTS 后    = 2   ← 恢复
```

**结论**：`_POSITIONAL_LISTS` 应为 **4 项** `{('xAxis',), ('yAxis',), ('grid',), ('dataZoom',)}`。

### 更正 2：`title` **不修**（维持现状），非"可选修"

v2 §1.5 把 `title` 列为"低优先级，可选修"。实测加进去后输出从 `[{"text":"T2"}]` 变成 `[{}, {"text":"T2"}]` —— **可见效果完全相同**（ECharts `title` 用 `top`/`left` 定位，无 `gridIndex` 语义，空占位项不渲染任何内容），只是凭空多一个空对象、增体积。**净负收益，不加。** 原报告的"可选修"应改为"不修"。

### 更正 3：`量化复盘` 目录**存在**，原报告"NOT FOUND"判断错误

原报告 §8 称「`量化复盘/exp261207/...` 在本仓库内不存在，无法核验」。**实际存在**于 `D:\01-Doc\Quant\量化复盘\exp261207\01-a-RS20动量滚动250日分位信号图.py`（126/152 行，已核）。上轮只在 ft2 仓库内搜索，判断有误。经核验，原文 §6 的 3 条技术主张**全部成立**：

- `:25` `pd.Timestamp.now()` 确为本地时区依赖，`:26` `_now.hour < 15` 判据如原文所述；
- `:24` 注释「收盘前=上一收盘的重复」确只对盘前成立；
- `:39` `pd.cut(..., [0,.1,.2,.5,.8,.9,1.0])` 确未传 `include_lowest`，`PCT==0` 会掉出首桶（实测 NaN）。

另：全库 `hour < 15` 仅此 1 处命中（`Timestamp.now()` 有 55 处），故原文 §6.4「仅此脚本剔除占位 bar」成立。

### 更正 4：`DEADENDS.md` **部分存在**

原报告说「全库不存在 `DEADENDS.md`」——在 **ft2 仓库内**成立，但 `D:\01-Doc\Quant\量化复盘\memory\DEADENDS.md` **存在**（另有 `CONCLUSIONS.md`）。原文 v2 的更正正确。登记去向仍建议 `ft2/审核意见.md`（该文件在 ft2 内确实存在，234 行）。

### 维持不变的结论

- P0 根因（`_diff_config_list` 压缩 + 下标回填）✅
- 原 v1 补丁破坏单图 9/9 ✅
- `grid` 数组错位 → 两子图重叠 ✅
- 单图 `extend_axis` 双轴错位 ✅
- `_build_grid` 污染入参 → 回归用例需 `deepcopy` ✅
- `axispointer_opts` 两处必须同改、`type_` 非法键 ✅
- payload `axisPointer` 仅经 `nb.pyecharts(Grid)` 可达（`chartg` 白名单缺项）✅
- `xAxisIndex:'all'` 需 `gridIndex === i` 守卫 ✅
- `AI.md:840` / `notebook.py:176` 补漏、文件头索引 +10 ✅
- `xAxis` 免疫靠 `_DATA_PATHS` 保护 `data` 字段、非"是 xAxis" ✅

### 最终验证

4 项 `_POSITIONAL_LISTS` 下 16 个场景全量对照（`tmp/_audit_final4.py`）：**ALL PASS** —— 单图 8 项 + Grid 全默认 + chartg 2/3 子图默认共 11 项逐字节不变；P0 轴 / Grid 混合位置 / extend_axis / stacked dataZoom / P0 三子图共 5 项按预期修复。
