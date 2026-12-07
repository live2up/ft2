# notebook 修复意见（2026-12-07 · v2）

> **审核对象**：`ft2/notebook` 的 Grid（`chartg`）轴配置与 tooltip 联动问题
> **触发场景**：`量化复盘/exp261207/01-a-RS20动量滚动250日分位信号图.py` 的上下两子图报告
> **v2 修订**：已吸收 `notebook/notebook修复意见-审核报告.md`（2026-12-07）的核对结果——原 §1.3 补丁会破坏单图路径，改为"多轴守卫 + grid"窄化补丁；补充 grid/extend_axis 同源缺陷与回归用例。
> **当前状态**：JS 侧有一版未提交改动（`template/js/notebook3D.js`，需按 §2.3 改合并式）；Python 侧根因未修。

---

## 0. 问题总表

| # | 级别 | 问题 | 位置 | 状态 |
|---|---|---|---|---|
| 1 | **P0** | Grid 中非首子图 `yaxis_opts` 被静默错挂到第一子图（负值被裁到 0 的直接原因） | `notebook/min_pyecharts.py:151-170` + `:555-616` | 根因未修，下游脚本已绕开 |
| 1b | **P0** | 同一压缩逻辑导致 `grid` 数组错位（两子图重叠）、`extend_axis` 双 y 轴错位、`title` 列表压缩 | `notebook/min_pyecharts.py:151-170` | 未修，§1.5 |
| 2 | **P1** | Grid 多子图 tooltip 不联动（只改第一子图，第二子图不显示） | `template/js/notebook3D.js` GridChart（约 2007-2022） | 已有一版未提交改动，待改合并式 |
| 3 | **P1** | `chartg(...)` 的 `axispointer_opts` 被静默忽略（白名单与 `_create_opts` 映射都缺） | `notebook/cell.py:763-768` + `:107-121` | 未修，§3 两处必须同改 |
| 4 | **P1** | 默认导出引用 CDN `@master`，本地 JS 修改不生效且渲染不可复现 | `notebook/notebook.py:473`、`template/notebook.html:7-12,58` | 机制问题，未修 |
| 5 | **P2** | `AI.md` 多处旧口径过期（`min_/max_` 不透传、Grid 共享 xAxis、Grid 统一 category、前端规则未提联动） | `notebook/AI.md:442-443, 472-476, 840, 838-843` + `notebook.py:176` | 未修 |
| 6 | **P2** | `notebook3D.js` 文件头 changelog / 分区索引未随改动更新 | 文件头约 60-183 行 | 未修 |
| 7 | **P2** | xAxis 比较对对象型数据/NaN 会静默不联动（假阴性）；`gridIndex !== xAxisIndex` 时 `xAxisIndex:'all'` 不安全 | `template/js/notebook3D.js:2014-2022` | 待定 |

---

## 1. P0：Grid 子图 `yaxis_opts` 静默错挂

### 1.1 现象

`chartg` 连续两次调用（两个子图），只在**第二个**子图设置：

```python
nb.chartg('line', ..., yaxis_opts={'min_': 0, 'max_': 100})
```

生成 option 后，`min/max` 落到了**第一个子图**的 y 轴上：

```json
"yAxis": [
  { "min": 0, "max": 100, "gridIndex": 0 },
  { "gridIndex": 1 }
]
```

后果：第一子图（RS20 动量，实际范围约 -21% ~ +15%）的 y 轴被钉在 0~100，**所有负值曲线被裁掉**，但 tooltip 仍显示负值（数据没丢，只是轴截断）。

### 1.2 根因（已实测复现）

不是"按 `gridIndex` 错挂"，而是 **diff 压缩导致列表索引错位**：

1. `min_pyecharts.py::_diff_config_list`（151-170 行）对配置列表逐项做 `deep_diff`，**空 diff 的条目被丢弃**（只在 `if sub:` 时 `append`）→ `yAxis` 列表被压缩。
2. `_preserve_grid_structural`（555-616 行）用压缩后的下标 `i` 去 `current_list[i]` 回填 `gridIndex` → 第二子图的差异对象拿到 `gridIndex: 0`。
3. `xAxis`/`series` 因 `_DATA_PATHS`（87-94 行）保护 `data` 字段永不空 diff 而**部分免疫**；`yAxis`（value 轴无 data）不免疫。

复现（只读）：

```python
import sys, json
sys.path.insert(0, r'D:/01-Doc/Quant/ft2')
from notebook.cell import _build_grid

def b(name, h=200):
    return {'type': 'line', 'data': {'xAxis': ['a', 'b'], 'series': [{'name': name, 'data': [1, 2]}]}, 'height': h}

charts = [b('a', 320), b('b')]
charts[1]['kwargs'] = {'yaxis_opts': {'min_': 0, 'max_': 100}}
print(json.dumps(_build_grid(charts)['yAxis'], ensure_ascii=False))
# 实测：[{"min": 0, "max": 100, "gridIndex": 0}, {"gridIndex": 1}]
```

### 1.3 建议补丁（v2 修正版）

原 v1 补丁在 `parent_path in (('xAxis',), ('yAxis',))` 时无条件 `append({})`，**会破坏单图路径**：`_diff_config_list` 是三处共用的通用函数，`minimize_option` / `MinChart.dump_options_dict` 同样经过它；单图 yAxis 列表只有 1 项时也会多出 `"yAxis": [{}]`（实测单图 line 改前 `None` → 改后 `[{}]`，9/9 单图场景输出变化）。

v2 修正：**增加多轴/多 grid 守卫**，并把 `grid` 纳入位置列表：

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
                elif parent_path in _POSITIONAL_LISTS and len(current_list) > 1:
                    result.append({})
                else:
                    continue
```

实测（审核报告 `tmp/_audit_recommended.py`，15 场景）：单图 8 项、Grid 全默认、chartg 2/3 子图默认均**逐字节不变**；P0 本体、`grid` 混合位置、`extend_axis` 三处被修复。

### 1.4 回归用例（v2 修正版）

> ⚠ **必须每次 `copy.deepcopy(charts)`**：`_build_grid` 会 `kwargs.pop(...)` 就地清空入参（`cell.py:754, 768`），实测同一对象第二次调用时 `kwargs` 已为空，用例会假通过。

1. 两子图，仅第二子图 `yaxis_opts={'min_':0,'max_':100}` → 断言 `yAxis[1]` 含 `min/max`、`yAxis[0]` 不含；
2. 三子图，仅中间子图设置 → 断言 `yAxis[1]` 含、`yAxis[0]/[2]` 不含；
3. 两子图都不设 → 输出与修改前逐字段一致（每次 deepcopy）；
4. 两子图都设不同范围 → 各自留在自己的 `gridIndex`；
5. **单图零回归**：`CellBuilder.chart()` 五种图型 × 单/双系列 → 断言**不存在** `yAxis` 键；
6. **`grid` 错位**：`nb.pyecharts(Grid)`、子图1 默认 + 子图2 `pos_top='60%'` → 断言 `grid[0]` 不含 `top/height`；
7. **`extend_axis` 双轴**：断言 `yAxis[1]` 含 `min/max`、`yAxis[0]` 不含；
8. **入参不被污染**：调用两次（各自 deepcopy）输出逐字节一致。

### 1.5 同源缺陷（审核报告 §2.2/§2.3/§5）

同一 `_diff_config_list` 压缩逻辑还影响：

| 缺陷 | 触发方式 | 实测 |
|---|---|---|
| `grid` 数组错位 → **两子图重叠** | `nb.pyecharts(Grid)`，前序子图默认位置、后续子图自定义 `pos_top='60%'` | `grid[0]` 与 `grid[1]` 都变成 `{"top":"60%","height":"30%"}` |
| 单图 `extend_axis` 双 y 轴错位 | `Line().extend_axis(yaxis=opts.AxisOpts(min_=-5,max_=5))` | 输出 `yAxis=[{"min":-5,"max":5}]`，范围落到轴 0 |
| `title` 列表压缩 | `chartg` 仅第二子图设 `title_opts` | `title=[{"text":"B标题"}]`，只剩一项、不区分 grid（低优先级，可选修） |

`dataZoom` 列表同样会被压缩，但 `GridChart` 在前端 `showDataZoom` 开启时会自己重建（`notebook3D.js:2110-2129`）；**注意 `showDataZoom` 默认 false，payload 的 dataZoom 仍可能生效**，不能简单宣称"影响为零"，此条列为低优先级观察项。

---

## 2. P1：Grid 多子图 tooltip 不联动

### 2.1 现状

- `GridChart` 的 `buildOption` 只设置 `option.tooltip = CHART_AXIS_RULES.tooltip.build()`（`notebook3D.js:2012`），没有 `axisPointer.link`。
- 全文件只有 `PerfChart` 有联动（`:1842`）：`axisPointer: { link: [{ xAxisIndex: 'all' }] }`。
- 结果：鼠标在上图移动时，下图没有对应的十字线/tooltip。

### 2.2 方案与已落地改动（未提交）

在 `GridChart buildOption` 中，仅当所有 `xAxis.data` 逐项一致时注入 link（`axisPointer.link` 按轴索引配对，x 轴不一致会误配日期）：

```js
// [新增] 2026-12-07 上下子图 tooltip 默认同步：link 按轴索引配对而非按日期值，
// 故仅当各 x 轴 data 完全一致时才联动，避免 x 轴错位时把不同日期当成同一横坐标
const xAxes = option.xAxis || [];
const refData = xAxes[0] && xAxes[0].data;
if (xAxes.length > 1 && Array.isArray(refData) &&
    xAxes.every(ax => Array.isArray(ax && ax.data) && ax.data.length === refData.length &&
                      ax.data.every((v, i) => v === refData[i]))) {
    option.axisPointer = { link: [{ xAxisIndex: 'all' }] };
}
```

### 2.3 已知问题（待修）

1. **整体替换会丢用户声明**：`option.axisPointer = { link: ... }` 若 payload 已声明 `axisPointer`（**`nb.pyecharts(Grid)` 路径**可通过 `axispointer_opts` 带出 `type:'cross'`、`show:false` 等，`min_pyecharts.py:268/288` 有映射且精简后仍存活），会被静默丢弃。改为合并式：

```js
option.axisPointer = {
    ...(option.axisPointer || {}),
    link: (option.axisPointer && option.axisPointer.link) || [{ xAxisIndex: 'all' }],
};
```

2. **`xAxisIndex:'all'` 在 `gridIndex !== xAxisIndex` 时不安全**：`_build_grid` 恒满足 `xAxis[i].gridIndex === i`，但 `nb.pyecharts(Grid)` 手工 Grid 不保证。建议加守卫：仅当 `(ax.gridIndex ?? i) === i` 时注入，否则不联动。
3. **`chartg` 路径无法声明 `axisPointer`**：`cell.py:763-768` 白名单没有 `axispointer_opts`，需要走 §3 的两处补齐；本节测试用例 3 必须用 `nb.pyecharts(Grid)` 构造，不能用 `chartg`。

### 2.4 边界

| 情形 | 行为 | 判定 |
|---|---|---|
| `xAxis` 不是数组（单轴） | 不注入 | ✅ 安全 |
| `xAxis[i]` 为 null / `data` 非数组 / time 轴无 data | 不注入 | ✅ 安全（静默不联动） |
| `data` 元素为对象（`{value:'2026-01-01'}`） | `===` 比对象身份 → 不注入 | ⚠ 假阴性，建议按 `.value` 归一化或注释说明 |
| `data` 含 NaN | `NaN !== NaN` → 不注入 | ⚠ 假阴性，可接受 |
| 大量数据 | O(轴数×点数) 比较 | ✅ 可忽略（同函数已有全量深拷贝，量级更大） |

### 2.5 测试

用 `notebook/tmp/_s1b_decl.py` 同形态（Chrome 打开导出 HTML，`getOption()` 断言）：

1. 两子图同 x → `getOption().axisPointer.link` 存在且 `xAxisIndex === 'all'`；
2. 两子图异 x → `axisPointer.link` 不存在；
3. payload 已声明 `axisPointer.type='cross'`（用 `nb.pyecharts(Grid)` 构造）→ 注入后 `type` 仍为 `cross`；
4. 交互：鼠标在任一子图移动，另一子图同步出现十字线/tooltip。

---

## 3. P1：`chartg` 的 `axispointer_opts` 被静默忽略（两处必须同改）

1. **白名单**：`cell.py::_build_grid` 的 `global_opts_keys`（763-768 行）缺 `'axispointer_opts'` → 用户传入被留在 `kwargs` 静默丢弃；`CellBuilder.chart` 的 643-647 行同样缺。
2. **映射**：`_create_opts`（107-121 行）的 `opts_map` 缺 `'axispointer_opts': opts.AxisPointerOpts` → 若只加白名单，会走兜底 `return opts_dict`，dump 出 `{"type_":"cross"}`（pyecharts 前缀键未剥离，ECharts 静默忽略）。**两处必须同改**。
3. `AxisPointerOpts` 的构造参数是 `type_='cross'`；JSON 层才是 `type:'cross'`，文档示例要写清。

---

## 4. P1：CDN `@master` 导致修改不生效 / 不可复现

- `notebook.py:473`：`_CDN_PREFIX = 'https://cdn.jsdelivr.net/gh/live2up/ft2@master/template'`
- `template/notebook.html` 共有 **7 处**静态引用（`:7-12` 的 CSS/Vue/ft-table/echarts/marked/snapdom + `:58` 的 notebook3D.js），版本化要整体考虑，不能只改一处。
- 后果：① 本地改 JS 后，所有 `local_static=False`（默认）的报告仍跑旧 JS；② `@master` 是移动引用 + jsDelivr 缓存（最长约 12h），同一 HTML 在不同时间/机器渲染结果可能不同。
- 建议：短期用 jsDelivr purge 刷新；中长期 `static_prefix` 带 commit SHA 或 `?v=` 版本 query。需要用户明确授权 push 后才可生效。

---

## 5. P2：文档同步清单

1. `notebook/AI.md:442-443`「所有子图**共享 xAxis**」表述不准确：实际是每个子图各一条 xAxis（各带 data），仅 dataZoom 联动；建议改为「每个子图独立 xAxis，dataZoom 联动全部子图；x 轴 data 一致时 tooltip 轴指示器自动联动」。
2. `notebook/AI.md:472-476`「`set_global_opts` 的轴范围 `min_/max_`…目前不透传」已过期：v2.9 `composeOption` + `applyDefaults` 后单图路径已透传；Grid 路径 `applyGridAxisRules` 也保留 `...y`。本条旧口径直接误导了本次排查。
3. `notebook/AI.md:840`「Grid 统一 `type='category'`」不准确：`applyGridAxisRules`（`notebook3D.js:747-757`）只在 `!x.type && x.data` 时补 `category`，用户声明的 `time` 轴会保留。
4. `notebook/AI.md:838-843` 前端渲染规则补一条 tooltip 联动规则。
5. `notebook.py:176` docstring 的「所有子图共享 xAxis，独立 yAxis」与 `AI.md:442` 是同一处错误口径，改文档时要一起改。
6. `notebook3D.js` 文件头 changelog 增加本次版本条目；按文件自身约定更新"分区索引行号表"（本次在 2014 行插入 10 行，第三~七部分起点实测 +10：2208/2343/2405/2539/2556）。

---

## 6. 下游配套（量化复盘 `exp261207/01-a`，非本仓库但需一起改）

> 说明：该目录位于 `D:/01-Doc/Quant/量化复盘/`，不在 `ft2` 仓库内；审核报告在 ft2 内无法核验属正常，下面是绝对路径供复核。

1. **[应修] 时区**：`pd.Timestamp.now()` 依赖机器本地时区。UTC 机器在北京时间 17:00 时 `hour=9 < 15`，会把当天已收盘 bar 误删。建议 `pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)`（不要用 `tz_convert(None)`，会转成 UTC-naive）；15:00 边界留分钟余量，或按 `Volume==0 / Close==前收` 判占位。
2. **[应修] 注释格式**：按 AGENTS §3.1 改为 `# [修复] 2026-12-07 ...`；"收盘前=上一收盘重复"只对盘前成立，盘中是实时价。
3. **[建议] `pd.cut(..., [0,...])` 默认 `include_lowest=False`**，`PCT==0` 会掉出分桶；建议 `include_lowest=True`。
4. **[建议] 22 个日线脚本仅此脚本剔除占位 bar**，建议抽公共函数（如 `量化复盘/common.py::load_daily_closed`）统一口径。

---

## 7. 验收清单（全部通过才算修完）

- [ ] `_grid_yaxis_regression.py` 8 项全绿（含单图零回归 / grid / extend_axis / 入参不污染）；
- [ ] 两子图报告：RS20 负值正常显示、分位子图轴自适应、两轴无错挂；
- [ ] tooltip：上下图同步；x 轴不一致时不同步且不误配；
- [ ] `axisPointer` 用户声明（type/show/link）不被覆盖；
- [ ] `chartg(axispointer_opts=...)` 全链路：payload 含合法 `axisPointer.type`（非 `type_`）；
- [ ] `local_static=True` 的真实浏览器验证（CDN 未部署时）；
- [ ] `AI.md` 三处 + `notebook.py:176` 口径更新；
- [ ] 下游脚本时区/注释修正，`mem_check` 通过。

---

## 8. 审核报告结论摘要（2026-12-07）

对 `notebook修复意见-审核报告.md` 的采纳情况：

| 审核意见 | 采纳 | 处理 |
|---|---|---|
| 原 §1.3 补丁破坏单图（9/9 输出多 `yAxis:[{}]`） | ✅ 采纳 | v2 §1.3 加 `len(current_list) > 1` 守卫 |
| `grid` 数组错位（两子图重叠） | ✅ 采纳 | v2 §1.3 加入 `('grid',)`；§1.5 单列 |
| `extend_axis` 双轴错位 | ✅ 采纳 | v2 §1.5 单列 |
| `_build_grid` 污染入参 kwargs | ✅ 采纳 | v2 §1.4 增加 deepcopy 警告、用例 8 |
| `axispointer_opts` 两处必须同改、`type_` 键风险 | ✅ 采纳（原文已列两处，但需强调同时改） | v2 §3 明确两处 + 非法键示例 |
| payload axisPointer 只经 `nb.pyecharts(Grid)` 可达 | ✅ 采纳（原文 §2.3 已写 `nb.pyecharts`，非 chartg） | v2 §2.3 明确区分路径 |
| `xAxisIndex:'all'` 需 `gridIndex === i` 守卫 | ✅ 采纳 | v2 §2.3 第 2 条 |
| `title` 列表压缩 | ✅ 采纳为低优先级 | v2 §1.5 |
| `AI.md:840` / `notebook.py:176` 补漏 | ✅ 采纳 | v2 §5 第 3/5 条 |
| 文件头索引偏移 +10 | ✅ 采纳 | v2 §5 第 6 条 |
| `dataZoom` 前端重建 → 影响为零 | ⚠️ 部分采纳 | `showDataZoom` 默认 false，payload 仍可能生效，v2 §1.5 标为低优先级观察 |
| `DEADENDS.md` 全库不存在 | ⚠️ 仅在 ft2 仓库成立 | 量化复盘有 `memory/DEADENDS.md`；登记去向以 §8 的 `ft2/审核意见.md` 为准 |

---

## 9. 附：当前未提交的 JS diff（供对照）

```diff
@@ -2011,6 +2011,16 @@ const GridChart = {
             option.color = colors;
             option.tooltip = CHART_AXIS_RULES.tooltip.build();

+            // [新增] 2026-12-07 上下子图 tooltip 默认同步：link 按轴索引配对而非按日期值，
+            // 故仅当各 x 轴 data 完全一致时才联动，避免 x 轴错位时把不同日期当成同一横坐标
+            const xAxes = option.xAxis || [];
+            const refData = xAxes[0] && xAxes[0].data;
+            if (xAxes.length > 1 && Array.isArray(refData) &&
+                xAxes.every(ax => Array.isArray(ax && ax.data) && ax.data.length === refData.length &&
+                                  ax.data.every((v, i) => v === refData[i]))) {
+                option.axisPointer = { link: [{ xAxisIndex: 'all' }] };
+            }
+
             // [重构] 2026-05-30 legend 适配：pyecharts Grid 的 legend 数组 → 每个对应其 grid 位置
```

> 注：该 diff 尚未提交、未部署；`notebook3D.js` 当前工作区为修改状态。下一步应先把 `option.axisPointer` 改为 §2.3 的合并式，并按 §2.3 加 `gridIndex` 守卫。
