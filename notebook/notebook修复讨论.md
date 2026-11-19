# notebook 渲染修复讨论

> 日期：2026-11-19
> 涉及文件：`template/js/notebook3D.js` · `notebook/AI.md` · `notebook/cell.py`（只读） · `notebook/min_pyecharts.py`（未改）
> 关联文档：`notebook/notebook3d修复提示词.md`（K 线缺陷原始提示词）· `notebook/notebook3d优化建议.md`（更早的建议稿，含 3 处已证伪结论）
> 状态：**第一部分已落地并验证通过；area 单类型路径（P0-a）已于 2026-11-19 落地（见 §1.6 落地记录）；第二部分（轴层声明透传）待拍板**

---

## 0. 一句话结论

- **K 线叠加层消失**是 candlestick 分支强转所有 series 类型导致的静默丢弃，已用「族判定」彻底修掉（不再依赖 `series[0]` 顺序）。
- 顺着同一条线索查出**更大的一层问题**：前端把 pyecharts 送来的 option 当"数据表"重建，凡是没被白名单点名的渲染声明（`areaStyle` / `symbol` / `markLine` / 轴 `min-max` / `legend` / `tooltip`）**全部被丢弃且零提示**。`areaStyle` 只是第一个被撞见的采样点。
- 彻底解法有三条（A 只 patch 不重建 / B 数据·声明双层契约 / C 丢弃诊断兜底），本文给出对比、三分表与分阶段路线，**待拍板后实施**。
- **2026-11-19 复核补记**：K 线叠加一条（§1）实证通过；但同源的 **area 面积图缺陷在本次修复后仍然存在**——单类型纯图仍走白名单重建路径，`areaStyle` 继续被丢（§1.6）。另新函数 `applySeriesStyleByType` 的 `type === 'area'` 分支是死代码（§1.7）。

---

## 1. 已落地：K 线叠加层静默消失（v2.7）

### 1.1 现象与根因

`Kline().overlap(Line).overlap(Scatter)` 经 `nb.pyecharts()` 导出后：K 线正常，均线与散点整层消失，**控制台零报错**。

根因（原提示词已实测确认，本次复核无误）：

```951:957:template/js/notebook3D.js（修复前）
} else if (chartType === 'candlestick') {
    option.xAxis = ...; option.yAxis = ...; option.grid = ...;
    option.series = extracted.series.map(s => ({ name: s.name, type: 'candlestick', data: s.data }));
}
```

- ECharts 按 `series.type` 选解析器；candlestick 解析器只认 `[开,收,低,高]`，遇到均线的 1D 数值 / 散点的 `[x,y]` **静默丢弃**（实测：`setOption` 不抛错、`console` 零输出、图元只归 series 0）。
- `chart_type` 取自 `series[0].type`（修复前 `:484`，现 `:618`），所以只有 K 线排在第一位才进该分支 —— 这是它长期未被发现的直接原因。
- 同分支还缺 `legend` / `tooltip`：纯 K 线既无图例也无提示（实测 `getOption().tooltip === []`，组件根本没创建）。
- line/bar 分支（`:878` 修复前）同样硬转类型：`Line.overlap(Bar)` 柱子被画成折线、`Line.overlap(Kline)` 的 K 线被压成 1 个图元。

### 1.2 决策：不用顺序修，也不用形状猜，用「类型集合」

讨论中确认了两条否定项：

- **不能靠顺序**（"K 线必须第一位"）——用户明确否决：不能简单通过顺序判断。
- **不该靠数据形状**做主判据——4 元数组不是 K 线专属（`[x,y,z,w]` 自定义系列同样 4 元），3 元数组在 scatter（气泡）与 heatmap（`[x,y,value]`）语义冲突；而 `series.type` 本来就是 pyecharts 声明的元数据，且被 `min_pyecharts` 保证不会精简掉：

```83:83:notebook/min_pyecharts.py
_STRUCTURAL_PRESERVE_KEYS = {'type'}
```

形状的正确用途只剩两个：**type 缺失时的兜底** + **type↔形状矛盾的护栏**。

### 1.3 实现（全部在 `template/js/notebook3D.js`）

| 件 | 位置 | 职责 |
|---|---|---|
| `resolveChartFamily(series)` | `:447` | 按类型集合定族，优先级 `candlestick > bar > 纯 scatter > line/area` |
| `resolveSeriesType(s, fallback)` | `:458` | 显式 type 优先（`area→line`）；缺失时按形状兜底（≥4 元 = K 线四元组） |
| `applySeriesStyleByType(base, type, opts)` | `:468` | 逐系列样式（smooth/showSymbol / areaStyle / itemStyle / label），仅混杂与 K 线叠加路径使用 |
| `decorateScatterSeries(option, showLabel)` | `:487` | 气泡尺寸 + 名称标签，从纯散点分支抽出，叠加场景复用 |
| `checkSeriesShape(series)` | `:518` | type↔形状矛盾护栏：K 线非四元组 / 疑似漏写 type → console + Toast，去重、不改数据 |

三个顺序依赖消费点全部改按族判定：

| 消费点 | 位置 | 原行为（问题） |
|---|---|---|
| buildOption 分支 | `:938-943` / `:1090` | K 线非首位 → 掉进 line 分支，被压成折线 |
| toolbar 按钮 | `:1152` | K 线非首位 → 冒出 `%`/`log`，点了把 `[开,收,低,高]` 当数值算 |
| dataZoom 白名单 | `:1119` | 同上，判定跟首元素漂移 |

附带：`ChartRenderer` 入口分发改按类型集合（`:1941`）；candlestick 分支保留各 series 自身 `type`（`{...s}`，同时保住 `symbol`/`symbolSize`/`stack`）+ 补 legend/tooltip。

**保持不变**：类型一致（`size<=1`）时各分支走原内联语句，逐位不变；纯散点气泡/标签逻辑等价；Grid / Perf / Stacked / Pie / Heatmap 的 `buildOption` 未动。

### 1.4 验证证据

| 层 | 方法 | 结果 |
|---|---|---|
| 语法 | `node --check template/js/notebook3D.js` | PASS（2026-11-19 复核重跑，exit 0） |
| 单元 | node 打桩 Vue/window，17 条断言（含 K 线在首位/中间/末位三种顺序） | 17/17 PASS，护栏不修改数据 |
| 端到端 | `export_html(local_static=True)` → headless Chrome 真渲染 → dump `getOption()` → 喂回 node SSR 统计图元 | 见下表 |

> 复核重跑（2026-11-19）：`resolveChartFamily` 三种顺序（`candlestick` 首位/中间/末位）均返回 `'candlestick'`，顺序无关性成立；`:447/:458/:468/:487/:518/:618/:1090/:1119/:1152/:1941` 行号全部核对无误。
> **但本表覆盖不到 area 单类型纯图** —— 见 §1.6。

图元归属（`ecmeta_series_index`）：


| 场景 | series 顺序 | 图元归属 | 结论 |
|---|---|---|---|
| K线+均线+散点 | candlestick, line, scatter | `{0:22, 1:2, 2:5}` | 三层全出（修复前仅 `{0:22}`） |
| 均线在前、K线在后 | line, candlestick | `{0:2, 1:22}` | 顺序无关成立 |
| 纯 line 双系列 | line, line | `{0:2, 1:2}` | 不变 |
| 纯 K 线 | candlestick | `{0:22}` + legend + tooltip | 图例/提示补齐 |
| 线 + 柱混排 | line, bar | `{0:2, 1:22}` | 柱子真画成柱 |

> 注意：`local_static=False`（默认）走 CDN（`notebook.py:473` `_CDN_PREFIX`），改完 JS 不传 `local_static=True` 导出的 HTML 仍是线上旧版 —— 这是最容易误判"没修好"的坑。

### 1.5 两个仍未拍板的小项

1. K 线 `tooltip` 现复用 `CHART_AXIS_RULES.tooltip.build()`（`trigger:'axis'` + `axisPointer:'shadow'`）。ECharts 官方 K 线范式是 `cross`，阴影带偏"柱状图观感"。改一行即可。
2. 叠加的 line 在用户未显式设置时补 `showSymbol:false`（已实现于 `applySeriesStyleByType`），是否要同时补 `smooth`。

### 1.6 【复核补记】area 面积图缺陷：本次修复未覆盖（仍未修）

> 2026-11-19 复核发现问题。§1 改的是「类型混杂」与「K 线叠加」两条路径，而 **area 是单类型纯图**，恰好落在未改动的原内联路径上。

**实测（修复后的代码，`CellBuilder.chart('area', df)`）**：

```
payload:  series[0] = {name:'净值', type:'line', data:[...], areaStyle:{opacity:0.3}}
          content.chartType = 'area'          ← buildOption 读不到（只读 charts）
最终:     {name:'净值', type:'line', data:[1,1.05,1.12], smooth:true, showSymbol:false}
          ↑ 没有 areaStyle
```

**两处叠加导致，缺一不可**：

1. `isMixed = false`（只有 `line` 一种类型）→ 走原内联白名单 `{ name, type, data }` → payload 的 `areaStyle` 被丢；
2. 唯一补偿 `if (chartType === 'area')`（`:1032`）→ `chart_type` 实为 `'line'` → **永不执行**。

即：**§2 诊断出的病灶就是它，但 §1 的修复没碰这条路径**。面积图至今静默退化为折线图。

**建议修法（二选一，倾向 ①）**：

```js
// ① 单类型路径也保留 payload 声明（与混杂路径同构，最小改动）
const baseOption = { ...s, type: resolveSeriesType(s, chartFamily), data: s.data };
//   显式声明优先于引擎补偿；再用 if (!baseOption.areaStyle) 补默认渐变

// ② 让 area 语义走 content.chartType（后端确实写了，cell.py:_build_xy_chart 的 is_area 分支）
//   但 buildOption 只收到 charts，需先在 extractData 里把 content.chartType 带进来
```

> 注意：`area` 是**前端伪类型**，`charts.series[].type` 恒为 `'line'`（pyecharts 侧是 `MinLine` + `areastyle_opts`）。任何依赖 `chartType === 'area'` 的判据都不可能命中——详见 §1.7。

**落地记录（2026-11-19，P0-a 已完成）**：采纳修法 ①，单类型路径改为 `const baseOption = { ...s, name: s.name, type: st, data: s.data };`，并删除 `if (chartType === 'area')` 死补偿。实测（`export_html(local_static=True)` → headless Chrome → `getOption()` / SSR）：

| 用例 | 修复前 | 修复后 |
|---|---|---|
| `nb.chart('area')` 单系列 | `hasAreaStyle: false` | `hasAreaStyle: true`，`areaStyle={opacity:0.3}` |
| 双系列 area | 两条都丢 | 两条都带 `areaStyle` |
| SSR 填充路径 | 仅 `fill-opacity="0"` | 出现 `fill-opacity="0.3"`（填充真的画出来了） |
| 纯 line / 纯 bar | — | 图元数与字段不变（`smooth`/`showSymbol`/bar 的 `itemStyle`/`label` 仍由引擎覆盖） |
| K 线三场景 | `{0:22,1:2,2:5}` / `{0:2,1:22}` | 同左，无回归 |
| 用户显式声明（`symbol='triangle'`/`symbolSize=9`/`markLine`/`areaStyle(0.5)`） | 全部丢失 | `symbol`/`symbolSize`/`markLine`/`areaStyle` 均存活（`smooth` 仍被引擎置 true，属"引擎独占"项） |

> 仍未透传：`yAxis.min/max/name`、`xAxis.name`、`legend` 位置、`tooltip` 形式 —— 这些住在轴层（每条分支都新建 `xAxis`/`yAxis`），归 P1 `composeOption` 处理。

### 1.7 【复核补记】新函数里复制了同一类死代码

`applySeriesStyleByType`（`:468`）中：

```js
if (type === 'line' || type === 'area') {        // :469  'area' 半边不可达
    ...
    if (type === 'area' && !base.areaStyle) base.areaStyle = buildAreaStyle(opts.color);  // :472 整条不可达
}
```

而调用点传入的 `type` 全部来自 `resolveSeriesType`（`:1039` / `:1103`），该函数把 `'area'` **显式映射为 `'line'`**（`:459` / `:463`）。实测 `resolveSeriesType` 永不返回 `'area'`：

| 输入 | fallback | 返回 |
|---|---|---|
| `{type:'area'}` | `'line'` | `'line'` |
| `{data:[1,2]}`（无 type） | `'area'` | `'line'` |
| `{type:'line'}` | `'line'` | `'line'` |
| `{data:[[1,2,3,4]]}`（无 type） | `'line'` | `'candlestick'` |

⇒ `:472` 是死代码。**同一份文档在 §2.2 精确诊断了 `:1032` 的同构死代码，却在新增函数里写下了同样形态的一条。**

**处置**：要么删除 `:472`（承认 area 一律走 payload 透传，配合 §1.6 修法 ①），要么让 `resolveSeriesType` 保留面积信息（如返回 `{ type, isArea }`），二选一，不要留半条不可达分支。

**已处置（2026-11-19）**：取 ① —— 删除 `type === 'area'` 的不可达分支（现为 `if (type === 'line')`），不留半条死路径；
`resolveSeriesType` 的 `'area' → 'line'` 映射**保留**（它守的是"ECharts 没有 `area` 这个合法 type"这一事实，面积语义改由 payload 的 `areaStyle` 透传承担）。

### 1.8 【复核补记】§1.5 待拍板项 1 的顺带结论

「K 线 tooltip 用 `shadow` 还是 `cross`」——若 §2 落地「声明透传」，这条不必在引擎侧二选一：用户的 `TooltipOpts(axis_pointer_type='cross')` 会直接生效，引擎仅在**用户未声明时**给缺省值。故本项可并入 §2 一并解决，不必单独立项。


### 1.9 【P0-b 落地】另两份白名单副本 + 死方法（2026-11-19）

P0-a 只清了 GenericChart 的单类型路径。全库另有**三处同构来源**，一并处理：

| # | 位置 | 原问题 | 处置 |
|---|---|---|---|
| ① | `%` 区间收益的 displaySeries 重建（原 `:994`） | 白名单 `{name,type,stack,data}` → 面积图点开 `%` 后 `areaStyle` 被吞，填充消失 | 改 `{ ...s, data: r.data }` |
| ② | StackedChart 的 series map（原 `:1400`） | 堆叠面积图**一出生就没填充**；另有 `chartType === 'area'` 死分支 + 两处死三元 | 改 `{...s}` + `type: resolveSeriesType(s, chartType)`；删死分支 |
| ③ | `CHART_AXIS_RULES.series.apply` | 全库零调用方（各组件自建 series），内含 2 条 `'area'` 不可达分支 | 整段删除，保留 `applyGrid`（GridChart 在用） |

实测（headless Chrome，**点 `%` 前后各取一次 `getOption()`**）：

| 用例 | 点 `%` 前 | 点 `%` 后 |
|---|---|---|
| area 单系列 | `areaStyle={opacity:0.3}`、`data0=1` | `areaStyle` 仍在、`data0=0`（% 基准已生效） |
| area 双系列 | 两条都有 | 两条都在 |
| 堆叠面积（StackedChart） | `areaStyle={opacity:0.4}`、`stack='g'` | 不变 |
| 堆叠柱 | 无 `areaStyle`、有 `itemStyle` | 不变 |
| K线+均线+散点 | `{0:14, 1:2, 2:4}` | 不变 |

SSR 复算填充：area 单/双系列出现 `fill-opacity="0.3"`，堆叠面积出现 `fill-opacity="0.4"`，堆叠柱无填充。

> 至此"白名单重建"在 GenericChart / % 路径 / StackedChart 三处**全部改为透传**；剩余未透传的只有**轴层**（`xAxis`/`yAxis`/`legend`/`tooltip` 整体新建），归 P1 `composeOption`。

---

## 2. 待办：pyecharts 的渲染声明被大面积丢弃

### 2.1 实测（同一张 `nb.pyecharts()` 图）

后端 payload 明确声明 7 项，前端最终 `getOption()` 里剩 0 项：

| payload 声明（`minimize_option` 后仍在） | 前端最终 option | 结果 |
|---|---|---|
| `yAxis: {name:'净值', min:0.95, max:1.2}` | `name:''`、`min:null`、`max:null` | 丢 |
| `xAxis: {name:'日期'}` | `name:''` | 丢 |
| `tooltip: {axisPointer:{type:'cross'}}` | `{type:'shadow'}` | 被覆盖 |
| `legend: {top:'1%'}` | `{top:5}` | 被覆盖 |
| `series: {symbol:'triangle', symbolSize:9}` | `'emptyCircle'`、`6` | 丢（回落 ECharts 默认） |
| `series: {areaStyle:{opacity:0.5}}` | 无 | 丢 |
| `series: {markLine:{...}}` | 无 | 丢 |

⇒ **`AI.md` 里 `line.set_global_opts(yaxis_opts=opts.AxisOpts(min_=0.9))` 这个示例目前是不生效的。**

> **2026-11-19 复核**：复跑同一场景（`Line` + `symbol='triangle'` + `smooth` + `markLine` + `areaStyle(0.5)` + 轴 `name/min/max` + `tooltip cross` + `legend top='1%'`），
> 按「payload 值与最终值逐项相等」判据，**存活 0 / 10 项**（把 `symbol`/`symbolSize` 拆开计）。
> 上表 7 项全部复现，**无一项例外**。补充实测细节：
>
> - `yAxis` 最终为 `{type:'value', scale:true}` —— `name`/`min`/`max` 均不存在（不是 `null`，是键都没了）；
> - `tooltip` 最终为 `{trigger:'axis', axisPointer:{type:'shadow'}}` —— 被引擎默认**覆盖**；
> - `legend` 最终 `top: 5`（数字 px），payload 是 `'1%'`（字符串）—— 类型都被换掉；
> - `series` 最终只剩 `{name, type, data, smooth, showSymbol}`，`symbol`/`symbolSize`/`areaStyle`/`markLine` 全无。
>
> 即：这不只是"偶尔丢字段"，而是**整层声明被系统性替换为引擎默认**。


### 2.2 根因：契约断层

- 传输层送的是"一个近乎完整的 ECharts option"；
- 消费层把它当"数据表"，用白名单字段重建：series 只搬 `name/type/data/stack`，`xAxis`/`yAxis`/`legend`/`tooltip`/`grid` 全部新建；
- 于是"声明"与"渲染"之间没有契约：没被点名的字段默认丢弃，**且静默**。

两个具体病灶：

```
1027: template/js/notebook3D.js  ← series 白名单（areaStyle / symbol / markLine 全丢）
const baseOption = { name: s.name, type: chartType === 'area' ? 'line' : chartType, data: s.data };
1032:                              ← 本该补偿 areaStyle 的语句
if (chartType === 'area') baseOption.areaStyle = buildAreaStyle(colors[i % colors.length]);
```

`chartType` 来自 `series[0].type`，而 `nb.chart('area')` 的 Python 侧只是 `MinLine` + `areastyle_opts`（`cell.py:255-259`），`series.type` 恒为 `'line'` ⇒ **`chartType === 'area'` 从 3C 模板（`8f37075`, 2026-05-21）引入以来一次都没命中过**，是死代码。`StackedChart`（`:1394`）有同一份死代码。

> **2026-11-19 复核（历史与现状双向确认）**：
>
> 1. **现状**：`CellBuilder.chart('area', df)` → `series[0].type = 'line'`、`series[0].areaStyle = {opacity:0.3}`、`content.chartType = 'area'`；
>    `extractData` 出的 `chart_type = 'line'` ⇒ 判据 `=== 'area'` 不可能成立。
> 2. **历史**：`git show 8f37075:template/js/notebook3D.js` 中 `'area'` 已出现 10 次，
>    含 `type: chartType === 'area' ? 'line' : chartType` 与 `if (chartType === 'area') baseOption.areaStyle = ...` —— 与今日形态一致。
> 3. **后端侧更早**：`'area': {...}` 注册项由 `f9dc60c`（2026-03-21）引入，早于 3D 模板（2026-05-21）两个月。
>    故"从 3C 引入起就没命中过"成立；准确说是**后端自 2026-03-21 支持 area，前端从未实现对应的透传**。
> 4. **复核排除项**：`getColors(chart_type)`（`:640`）看似也受影响，实测**不受影响**——
>    `typeToGroup` 里 `area: 'chart'`（`:2334`），而 fallback 也是 `'chart'`（`:171`），两条路径同组同色板，结果一致。配色无需修。


### 2.3 为什么长期没暴露

面积图与折线图只差一层填充，线照常渲染、不抛错、legend/tooltip/轴全正常 —— 与 K 线那次属同一类"静默失败"。**这是本次讨论最重要的方法论结论：这个前端里"不报错"不等于"生效"。**

---

## 3. 三条彻底方案

### 方案 A：只 patch、不重建（推荐作为主干）

```js
const option = deepClone(raw);                  // 声明基线：用户写什么就有什么
mergeByIdx(option.xAxis, engine.xAxis);         // 只改引擎必需项
mergeByIdx(option.yAxis, engine.yAxis);
mergeSeries(option.series, engine.series);      // 按 name / index 对齐
option.legend  = mergeKeepUser(option.legend, engineDefaults.legend);
option.tooltip = mergeKeepUser(option.tooltip, engineDefaults.tooltip);
```

配套**字段三分表**（关键：没有它，只是把"静默丢弃"换成"静默覆盖"）：

| 类别 | 字段 | 冲突时 |
|---|---|---|
| **引擎必需** | `series[].type`、`series[].data`（`%` 口径是唯一例外）、`xAxis[].type='category'`、`dataZoom` | 引擎赢，**并告警** |
| **用户优先** | `symbol`/`symbolSize`/`areaStyle`/`markLine`/`lineStyle`、`yAxis.min/max/name`、`xAxis.name`、`tooltip.formatter`、`legend.orient` | 用户赢，引擎仅在缺省时补 |
| **引擎独占** | `grid`、`color`、`legend.top`（本仓库统一布局）、`%`/`log` 覆盖项 | 引擎赢，文档写明 |

- 收益：一次解决 `areaStyle`/`symbol`/`markLine`/`min-max`/`axisLabel`/`tooltip`/`legend` 全部同类问题，以后 pyecharts 新增配置自动生效。
- 代价：需要合并原语 + 三分表；6 个组件逐个搬迁；纯图会**多出用户声明的字段**（视觉变化，但那本来就是用户要的）。

### 方案 B：数据 / 声明双层契约（最正式，需动后端）

后端输出 `charts: { data: {...}, decl: {...} }`：`data` 只放 xAxis 类目 + series 数值，`decl` 放其余渲染声明；前端 `merge(decl, ui)`，语义极简（顶层合并、series 按 name 对齐）。

- 收益：契约最干净，不需要"猜哪些字段是数据"，也便于将来换渲染层。
- 代价：改 `cell.py` / `min_pyecharts.py` / 全部组件；旧导出 HTML 需双读兼容（`charts.series` 的读取点很多）。工作量高一个量级。

### 方案 C：不丢弃诊断（无论 A/B 都应做）

`getChartOption()` 出口做一次递归 diff：**payload 里有、最终 option 里没有的非默认字段** → `console.warn` 汇总。约 40 行，把这类"静默丢弃"永久变成可见。可与 `checkSeriesShape` 合并为统一诊断入口。

### 对比

| | A 只 patch | B 双层契约 | C 诊断 |
|---|---|---|---|
| 彻底性 | 高 | 最高 | —（兜底） |
| 需动后端 | 否 | 是 | 否 |
| 旧 HTML 兼容 | 天然兼容 | 需双读 | 天然兼容 |
| 工作量 | 中 | 高 | 极低 |
| 主要风险 | 视觉变化面广 | 迁移面大 | 无 |

---

## 4. 落地路线

| 阶段 | 内容 | 风险 | 完成判据 |
|---|---|---|---|
| **P0** | series 改 `{...s}`；轴层保留用户声明（把 scatter 分支已有的 `{...pyXAxis}` 模式推广到 line/bar/candle）；`chartType === 'area'` 死代码一并清理；加丢弃诊断 | 中 | 上表 7 项声明全部存活；纯 line/bar 的 option diff 逐条审过 |
| **P0-a** ✅ 已完成（2026-11-19） | 【复核新增】**单类型路径也要保留 payload 声明**（`{...s}` 而非 `{name,type,data}`），修掉 area 面积图退化为折线（§1.6）；同时删除 `applySeriesStyleByType` 的死分支（§1.7） | 低 | 已达成：`areaStyle` 存活、SSR 出现 `fill-opacity="0.3"`；纯 line/bar 图元数与字段不变；K 线三场景无回归（详见 §1.6 落地记录） |
| **P0-b** ✅ 已完成（2026-11-19） | 【实施新增】清掉白名单重建的另两份副本（`%` 路径、StackedChart）+ 删除零调用方的 `CHART_AXIS_RULES.series.apply` 死方法 | 低 | 已达成：area 开 `%` 后填充仍在、堆叠面积有填充、堆叠柱与 K 线无回归（§1.9） |
| **P1-a** ✅ 已完成（2026-11-19） | 先把重复的轴/图例/tooltip 收敛到共享规则（不含 composeOption）：折线平滑 5 处 → 一个常量 + `applyLineSmooth`；StackedChart 的 xAxis/scale/legend/tooltip → `CHART_AXIS_RULES` | 低 | 已达成：9 类图（line/bar/area/scatter/堆叠柱/堆叠面积/K线叠加/Grid）option 逐字段 diff 为空，SSR 图元数与填充数一致 |
| **P1** ✅ 已完成（2026-11-19） | 抽 `composeOption(raw, patch, defaults, omitKeys)` 单一入口 + 三分表：payload 声明做基线、引擎只覆盖必需项、引擎默认缺省才补；StackedChart 与 GenericChart 三分支已迁移 | 中高 | 已达成：`set_global_opts` 的 `yAxis.min/max/name`、`xAxis.name`、`legend.top`、`tooltip.axisPointer.type` 全部存活（12/12）；9 类图 diff 为空 |
| **P2** | option 对拍（导出 HTML → headless dump → 与 fixture 比对），把"用户声明必须存活"变成硬断言 | 低 | 新增一条断言即可复现本次两类事故 |
| **P2-a** | 【复核新增】补一条 area 用例进对拍集：断言 `payload.series[0].areaStyle` 必须存活 | 低 | 该断言在现状下**应红**（当前确实丢），修复后转绿 |

> P0-a 是 P0 的子集，但可独立先做：三处小改动（单类型构造改 `{...s}`、删 `chartType === 'area'` 死补偿、
> 删 `applySeriesStyleByType` 的 area 半边），不依赖 `composeOption` 重构。
> **注意风险描述需修正**：改动行数少，但影响面是"所有单类型 XY 图"——实际视觉增量 ≈ area 恢复填充 +
> 用户显式声明的 series 属性（`symbol`/`symbolSize`/`lineStyle`/`markLine`）开始生效；
> bar 与 K 线因 `itemStyle`/`label`/`smooth` 仍被引擎覆盖而无变化。
> 之所以单列，是因为 §1 已"落地并通过验证"，若不留痕，这条会被默认视为已修。


---

## 5. 待拍板

1. **冲突优先级**：引擎必需项（`type` / 坐标系类别）覆盖用户并告警，其余用户优先 —— 是否认可？
2. **是否接受视觉变化**：透传后 `set_global_opts` 会真的生效（y 轴范围、legend 位置、tooltip 形式、markLine 都会出现）。这是修 bug，但对既有报告是可见改动。
3. **动不动后端**：不动 → 走 A；愿意动 → B 更彻底但需迁移旧 HTML。
4. ~~K 线 tooltip 指针用 `shadow`（现状）还是 `cross`（ECharts 官方范式）。~~
   → **复核建议并入 §2**：透传落地后用户的 `cross` 直接生效，引擎只在缺省时兜底，不必单独二选一（见 §1.8）。
5. ~~【复核新增】area 单类型路径是否先单独修（P0-a）~~ → **已拍板并已落地（2026-11-19）**：
   三处改动（`{...s}` / 删 `chartType === 'area'` 死补偿 / 删 `applySeriesStyleByType` 的 area 半边）已提交，
   `nb.chart('area')` 恢复面积填充，K 线三场景与纯 line/bar 已回归验证（§1.6 落地记录）。

---

## 6. 复核记录（2026-11-19）

对本文全部可核验主张做了独立复跑，结论：

| 主张 | 复核方法 | 结论 |
|---|---|---|
| `chartType === 'area'` 是死代码 | 打桩加载 JS + 真实 `CellBuilder` payload，追踪 `chart_type` | ✅ 成立（`chart_type = 'line'`） |
| 该死代码自 3C（`8f37075`）引入 | `git show 8f37075:template/js/notebook3D.js` | ✅ 成立（`'area'` 已出现 10 次） |
| area 后端支持更早 | `git log -S"'area': {"` → `f9dc60c`（2026-03-21） | ✅ 成立（早 3D 模板两个月） |
| §2.1 七项声明全部丢弃 | 构造带 7 项声明的 `Line`，复刻前端 buildOption，逐项比对 | ✅ 成立（**0 / 10 存活**，拆细计数） |
| 族判定与顺序无关 | `resolveChartFamily` 三种顺序输入 | ✅ 成立（均返回 `candlestick`） |
| 文中引用的行号 | 逐行读取 | ✅ 全部准确（447/458/468/487/518/618/1090/1119/1152/1394/1941） |
| `node --check` PASS | 重跑 | ✅ exit 0 |
| `getColors('area')` 受影响 | 查 `typeToGroup` 与 fallback | ❌ **排除**：两者同为 `'chart'`，配色无需修 |
| **area 图已被 §1 修好** | 修复后代码端到端复跑 | ❌ **不成立**：`areaStyle` 仍被丢，area 仍退化为折线（§1.6） |
| **新函数无同类问题** | 追踪 `applySeriesStyleByType` 的 `type` 来源 | ❌ **不成立**：`:472` 是复制的同一类死代码（§1.7） |

**方法论沉淀**：本文 §2.3 的结论"这个前端里『不报错』不等于『生效』"经复核**完全成立**，且比文中所述更甚——
本次连"已经修过"本身也不能作为生效证据：§1 的验证矩阵（图元归属）确实全绿，但它**只覆盖了类型混杂/K 线叠加场景**，
恰好漏掉单类型纯图。**验证矩阵的覆盖面本身也需要被审查**，这与"静默失败"是同一枚硬币的两面。

> 建议把这句补进 §2.3 的方法论结论：「**没被验证矩阵覆盖的路径，等同于没被验证**」。

---

## 附录：验证方法（可复现）

仓库没有前端 test runner（无 `node_modules` / 无 pytest 之外的 JS 框架），本次验证用**一次性脚本 + 真实浏览器**，不入库：

1. `node --check template/js/notebook3D.js` —— 语法。
2. node 侧打桩 `Vue` / `window` 后 `require` 该文件，用 `module.exports` 暴露的纯函数做断言（`resolveChartFamily` / `resolveSeriesType` / `checkSeriesShape` 已加入导出，`:2368`）。
3. `nb.export_html(local_static=True)` → `chrome --headless=new --dump-dom` 打开，页面内注入探针脚本：
   - 用 `echarts.getInstanceByDom(el).getOption()` 取前端**最终** option；
   - 把 JSON 写进一个 `div`，`--dump-dom` 后从输出里正则提取。
4. 把提取到的 option 喂回 node + `echarts.init(null, …, {ssr:true, renderer:'svg'})`，按 `ecmeta_series_index` 统计每个 series 的图元数 —— 这是判断"某系列到底有没有画出来"最直接的手段（ECharts 对非法数据静默，只数图元才靠得住）。

> 踩过的坑：PowerShell 内联 `python -c` 带引号/正则必翻车，脚本一律写文件；`chrome > file.txt` 重定向拿不到 stdout，须用 `Start-Process -RedirectStandardOutput`。

### 附录 A：复核用的最小脚本（不依赖浏览器，可直接跑）

§1.6 / §1.7 的结论不需 headless Chrome，node + 真实 JS 即可复现：

```js
// 打桩加载 notebook3D.js（注意：文件顶部有 const {ref,...} = Vue，桩要装在 context 上，
// 不能在同层用 function ref(){} 声明，否则报 "Identifier 'ref' has already been declared"）
const vm = require('vm'), fs = require('fs');
const M = {};
const sb = { module:{exports:M}, exports:M, console, process, setTimeout, clearTimeout,
             JSON, Math, Object, Array, Set, Map, Date, RegExp, parseInt, parseFloat,
             isNaN, String, Number, Boolean, Error, Promise };
const ctx = vm.createContext(sb);
vm.runInContext(`
  var window = { addEventListener(){}, removeEventListener(){}, dispatchEvent(){},
                 __resizeManager:{ register(){ return function(){}; } }, __fsEsc: new Set(),
                 colorPalettes: null, showToast: null };
  var document = { body:{style:{}}, createElement(){return{};}, addEventListener(){} };
  var Vue = { createApp:function(){return{ mount(){return{};}, use(){return this;},
                component(){return this;}, directive(){return this;}, provide(){}, config:{} };},
              ref:function(v){return{value:v};}, reactive:function(o){return o;},
              computed:function(f){return{get value(){return f();}};},
              watch:function(){return function(){};}, onMounted(){}, onUnmounted(){},
              nextTick:function(f){if(f)try{f();}catch(e){}}, h:function(){return{};},
              defineComponent:function(x){return x;} };
`, ctx);
vm.runInContext(fs.readFileSync('template/js/notebook3D.js','utf8'), ctx);

// §1.7 判定：resolveSeriesType 能否返回 'area'
console.log(sb.module.exports.resolveSeriesType({ type:'area', data:[] }, 'line')); // → 'line'

// §1.6 判定：area payload 的 areaStyle 是否存活（复刻 :1027 的白名单重建）
const s = { name:'净值', type:'line', data:[1,2], areaStyle:{opacity:0.3} };
console.log('areaStyle' in { name:s.name, type:s.type, data:s.data });  // → false
```

Python 侧取 payload：

```python
import sys; sys.path.insert(0, r'D:\01-Doc\Quant\ft2')
import pandas as pd
from notebook.cell import CellBuilder
df = pd.DataFrame({'日期':['2024-01-01','2024-01-02'], '净值':[1.0,1.05]})
cell = CellBuilder.chart('area', df)
print(cell.content['chartType'])                  # 'area'  ← 前端读不到
print(cell.content['charts']['series'][0]['type'])       # 'line'  ← chartType 的真实来源
print(cell.content['charts']['series'][0]['areaStyle'])  # {'opacity': 0.3} ← 前端会丢
```

