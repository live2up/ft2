# notebook3D.js 架构补充方案

> 日期：2026-11-19
> 关联：`notebook/notebook修复讨论.md`（缺陷诊断与 A/B/C 三方案）· `notebook/notebook3d修复提示词.md`（K 线缺陷）· `notebook/notebook3d优化建议.md`（更早建议稿）
> 性质：**架构决策文档**——回答"要不要重构、怎么重构、什么时候重构"，不含已落地缺陷的复述
> 结论：**该重构，但只重构一层；不拆文件、不上构建；与「声明透传」合并为同一件事**

---

## 0. 结论速览

| 问题 | 判断 | 依据 |
|---|---|---|
| 架构该不该动？ | **该动**，但只动"重建 → 合并"这一层 | 两类事故（K 线叠加、area）同一根因 |
| 要不要拆文件 / 上构建？ | **不要** | 无构建链是刻意设计；拆开会让 `<script>` 顺序成为新坑 |
| 现在是不是时机？ | **不是**；area 及三份白名单副本已于 2026-11-19 先修完 | 变更频率正在降温，重构应搭车而非另起 |
| 应该怎么做？ | **一个入口 + 一张三分表**（修复讨论里的方案 A 的 P0 部分） | 方案 B 需动后端 + 旧 HTML 迁移，性价比不成立 |
| 重构的真实产物是什么？ | **不是 `composeOption` 函数，是那张字段三分表** | 没有表 = 把"静默丢弃"换成"静默覆盖" |

---

## 1. 三条硬约束（判断前提，均已实测）

这三条决定了所有方案的可行边界，不是审美偏好。

### 1.1 没有构建链，JS 以 `<script src>` 直出

```
D:\01-Doc\Quant\ft2\package.json      → 不存在
D:\01-Doc\Quant\ft2\node_modules      → 不存在
template/notebook.html:
    <script src="{{ static_prefix }}/js/notebook3D.js"></script>
```

**推论**：模块化只能走 `window.XXX` 挂载或原生 ESM。
- `window.XXX` 挂载：跨文件依赖变成 `window.__nb.charts.GenericChart`，比单文件更晦涩，且 `<script>` 加载顺序成为新的隐性契约。
- 原生 ESM：`file://` 协议下 import 会被 CORS 拦截，而 `export_html(local_static=True)` **正是** `file://`（`notebook.py:522` 走 `Path.as_uri()`）⇒ 直接破坏离线导出。

**结论：单文件是当前形态下的正确选择，不是债务。**

### 1.2 CDN 用 `@master`，没有版本钉

```python
notebook/notebook.py:473
_CDN_PREFIX = 'https://cdn.jsdelivr.net/gh/live2up/ft2@master/template'
```

**推论**：**任何一次 push，所有历史导出的 HTML 都会立刻跟着变**。这不是理论风险——文件头已记录 6 次同风格的收敛重构（v2.1→v2.7），每次都带"CSS 类名/DOM id/按钮外观契约不变"的约束声明。

**结论：重构的代价不是"改本地代码"，是"改所有已交付报告"。这是最高的那道闸。**

### 1.3 回归面：7 个渲染器 × 12 个工具栏按钮 × 9 个状态，且无前端测试框架

```
渲染器：GenericChart / PieChart / HeatmapChart / StackedChart / PerfChart / GridChart / ChartRenderer
按钮：  %  log  归  V  名  ⇄  ⛶  ×7 组件各自组合
状态：  GenericChart 单独 9 个 ref（showDataZoom / showBarLabel / showScatterLabel / logScale /
        isFullscreen / intervalCompare / intervalStart / intervalEnd / lastPctWarnKey）
```

**结论：任何"顺手重构"都必须自带回归矩阵，否则等于裸奔。**

---

## 2. 真正的架构问题只有一个

### 2.1 症状清单

| 症状 | 量化 | 后果 |
|---|---|---|
| 各组件自建 option，不走共享规则 | `CHART_AXIS_RULES` 被调用 12 次，但 `legend:` 手写 3 处、`tooltip:` 手写 4 处 | 改一次规则要改 7 个地方 |
| series 白名单重建 | **3 处**（GenericChart 单类型 / `%` 路径 / StackedChart） | **K 线叠加层消失**（已修）、**area 退化**（已修）、**面积图开 % 后填充消失**（已修）、**堆叠面积无填充**（已修）—— 见 `notebook修复讨论.md` §1.6 / §1.9 |
| 前端伪类型 `area` | `=== 'area'` 出现 14 次，实测**永不成立** | 14 处判据里至少 4 处是死代码 |
| `chart_type` 依赖 `series[0]` | 已由 `chart_family` 部分解决 | 仍有 `getColors(chart_type)` 等残留消费点 |

### 2.2 归因

`GenericChart` 一处就有 `xAxis=5 / yAxis=5 / legend=2 / tooltip=3 / grid=3` 次赋值。这些不是"写得多"，而是**同一件事被每个分支各写一遍**：

```
buildOption(extracted)
  ├─ line/bar 分支   → 自建 xAxis/yAxis/grid/legend/tooltip  ← 4 件
  ├─ scatter 分支    → 自建 xAxis/yAxis/grid/tooltip          ← 4 件
  └─ candlestick 分支→ 自建 xAxis/yAxis/grid（原缺 legend/tooltip）
```

**根因一句话**：传输层送来的是"一份近乎完整的 ECharts option"，消费层却把它当"数据表"，用白名单重建。**声明与渲染之间没有契约，没被点名的字段默认丢弃，且静默。**

这就是 `notebook修复讨论.md` §2.2 的诊断。此处不重复论证，只确认：**它是唯一需要动的那一层，其余都是下游症状。**

---

## 3. 不做什么（明确反对项）

| 反对 | 理由 |
|---|---|
| 拆成 15 个文件 + `window.` 挂载 | 无构建链下，依赖从"同文件作用域"退化为"全局命名空间 + 加载顺序"，可追踪性下降 |
| 上 Vite / Rollup | 为 2381 行引入工具链、`dist` 产物、版本漂移；与"单文件 HTML + CDN 直出"的设计正面冲突 |
| 动 `useChart` 生命周期收口 | v2.4 刚做完（`init`/`dispose`/`resize`/主题监听统一），是全文件最健康的部分 |
| 让 `chartType === 'area'` 成立 | `area` 是**前端伪类型**，正确方向是承认它不该存在（见 §5.2），而不是把判据救活 |
| 顺便改组件内部实现风格 | 与"声明透传"无关，纯增回归面；应严格限于 option 组装层 |

---

## 4. 该做什么：一个入口 + 一张三分表

### 4.1 核心原则

> **payload 里的声明默认全部存活；引擎只覆盖"必需项"，且覆盖时必须可见。**

这不是新发明——`scatter` 分支第 1057 行已经是这么写的：

```js
option.xAxis = { ...pyXAxis, type: hasXData ? 'category' : 'value', data: ... };
//             ^^^^^^^^^ 保留 pyecharts 的轴声明，只覆盖 type/data
```

**要做的是把这个模式从 1 个分支推广到 6 个组件**，而不是另造一套抽象。

### 4.2 唯一入口（放在 `CHART_AXIS_RULES` 同级）

```js
// [新增] 2026-xx-xx 声明合并：payload 声明为基线，引擎 patch 覆盖必需项
//   与"白名单重建"的区别：未点名的字段**保留**而非丢弃
function composeOption(raw, patch) {
    return deepAssign(deepClone(raw || {}), patch);
}

const deepClone = (v) => (v === undefined ? v : JSON.parse(JSON.stringify(v)));

// 数组按索引浅合并（xAxis[0] 的 name 与 data 属同一个对象，需合并而非替换）
function deepAssign(target, patch) {
    const isPlain = (v) => v && typeof v === 'object' && !Array.isArray(v);

    for (const k of Object.keys(patch || {})) {
        const pv = patch[k], tv = target[k];

        // ★ A. 引擎必需项：整体替换，禁止按索引合并
        //    data（轴类目 / series 数据点）与 type（坐标/系列类型）若按索引合并，
        //    新数组更短时会残留旧元素 → 数据污染（实测 [[10,10],[20,20],[3,3]]）
        if (k === 'data' || k === 'type') { target[k] = deepClone(pv); continue; }

        // ★ B. patch 是对象但 payload 是数组（xAxis/yAxis/legend/series 常态）
        //   实测 payload 形状为 {xAxis:[{data:[...]}], yAxis:[{name,min,max}], legend:[{data:[...]}]}
        //   而 patch 通常写 {xAxis:{type:'category'}} —— 若不加这一支，会整体替换掉数组，
        //   payload 的 name/min/max 全丢（连带把"声明透传"做成"声明覆盖"）
        if (isPlain(pv) && Array.isArray(tv)) {
            if (tv.length === 0) { tv.push(deepClone(pv)); continue; }
            //    series 必须按索引一对一：把同一份 patch 套到每条元素上会互相污染
            //    （patch.series[0] 的 data 会被复制进 series[1]）
            //    另：非 series 的多轴场景（Grid）应把 patch 写成数组，否则会套到每一条轴
            if (k === 'series') {
                pv.forEach((item, i) => { if (isPlain(item) && isPlain(tv[i])) deepAssign(tv[i], item); });
            } else {
                tv.forEach((item) => { if (isPlain(item)) deepAssign(item, pv); });
            }
            continue;
        }

        // ★ C. 其余：对象递归；数组按索引（元素为对象时继续递归）
        if (isPlain(pv) && isPlain(tv)) {
            deepAssign(tv, pv);
        } else if (Array.isArray(pv) && Array.isArray(tv)) {
            pv.forEach((item, i) => {
                if (isPlain(item) && isPlain(tv[i])) deepAssign(tv[i], item);
                else tv[i] = deepClone(item);
            });
            if (tv.length > pv.length) tv.length = pv.length;   // 防旧元素残留
        } else {
            target[k] = deepClone(pv);
        }
    }
    return target;
}
```

> **修订（2026-11-19，实施前复核）**：初版 `deepAssign` 与本文结论不一致，三处已改：
> ① `series[].data` / `type` 未做"整体替换"，照抄会按索引合并残留旧数据点（污染）；
> ② "对象 patch → 数组 target" 会把同一份 patch 套到**每一条**元素，`series` 需按索引一对一；
> ③ `tv.push(pv)` 是引用别名（后续 patch 改动会连带改到 option），改为 `deepClone`。
> 另补 `tv.length = pv.length` 截断，防"patch 比 payload 短"时的旧元素残留。
>
> **实施补充（2026-11-19，S1-b 落地时暴露，本文原方案未覆盖）**：
> ④ **`deepClone` 不能用 `JSON.parse(JSON.stringify(v))`** —— 遇到函数时 `stringify` 返回 `undefined`，
>    `JSON.parse(undefined)` 直接抛 `"undefined is not valid JSON"`。实测把**散点图整张打挂**
>    （`decorateScatterSeries` 给 series 塞了 `symbolSize` 函数）；即使不抛，对象里的回调
>    （`tooltip.formatter`）也会被静默丢弃。改为**递归克隆**：原始值与函数原样返回。
> ⑤ **需要 `omitKeys`**：payload 里的 `legend` 是 pyecharts 自动生成的（`_DATA_PATHS` 保护 `legend.data`
>    使其永不被剥），照单全收会让"设计上无图例"的散点图凭空多出图例 → 散点家族剔除 `legend`。
> ⑥ **构建失败必须可见**：`buildOption` 的异常原先从 `nextTick` 里冒出，页面只表现为"容器空着"。
>    现在 `getChartOption` 用 try/catch 包住，`console.error` + 记录到 `window.__buildErrors`。
> ⑦ **`%` 只能作用于 line 系列**（code review 发现）：`intervalReturns` 会对**全部** series 跑，
>    `toNumeric` 对 2 元数组取 `v[1]` → `line + scatter` 混合图里散点的 `[x,y]` 会被静默换算成
>    收益率，坐标语义全毁（与"把 K 线四元组当数值"同一类）。基准与类目轴也应取**首个 line 系列**，
>    不能取 `rawSeries[0]`（混合图首位是散点时基准错位）。
> ⑧ **"payload 有 legend" ≠ "用户要图例"**：pyecharts 无条件写 `legend.data`（且被 `_DATA_PATHS` 保护），
>    故"是否丢弃"不能只看族，而要看它是否只有 `data`（`isAutoLegend`）——用户 `set_global_opts`
>    配过 `top/orient/…` 时必须保留。

**三个必踩的坑（均已实测）**：

1. **`xAxis`/`yAxis`/`legend`/`series` 在 payload 里是数组，patch 里通常写对象**（实测：`xAxis: [{data:[...]}]`、`yAxis: [{name:'净值',min:0.9}]`）。
   不做"对象 patch → 数组 target"的归一，`deepAssign` 两个分支都不命中，走 `target[k] = pv` 把**整个数组替换成对象** ⇒ `name`/`min`/`max` 全丢，等于白做。

2. **`series[].data` 必须整体替换，不能按索引合并**。数据是数组，若走"数组按索引浅合并"分支，会把新旧数据点混在一起（实测：`[[1,1],[2,2],[3,3]]` 被 `[10,20]` 污染成 `[[10,10],[20,20],[3,3]]`）。三分表把 `data` 列在"引擎必需 / 整体替换"，实现上需在 `series` 合并时对 `data` 单独处理：

   ```js
   // series 合并时跳过 data/type 的深度合并，直接替换
   if (k === 'data' || k === 'type') { target[k] = pv; continue; }
   ```

3. **deepClone 用 `JSON.parse(JSON.stringify(...))`**，与 `GridChart:1771` 保持一致；不要引入 `structuredClone`（Safari 15.4 以下不支持，且无法处理 Vue Proxy）。
   副作用：函数值（如 `symbolSize` 的 function、`tooltip.formatter`）会在 clone 时丢失 —— 但本流程中 payload 来自 JSON，本就不含函数；引擎侧函数是 patch 进去的，不受影响。

> **本节代码已实测（2026-11-19）**：以真实 payload 形状（轴为数组）构造 15 条断言，覆盖
> `yAxis.name/min/max` 保留、`yAxis.type` 引擎覆盖、`legend.top` 与 `legend.type` 各自来源、
> `series.symbol/symbolSize/areaStyle/markLine/name` 保留、`series.data` 整体替换无污染 —— **15/15 PASS**；
> 另加 area 场景 `areaStyle` 存活 1 条，**合计 16/16 PASS**。
>
> **初版曾漏掉"对象 patch → 数组 target"这一支**，实测会整体替换掉数组导致 `name`/`min`/`max` 全丢，
> 即把"声明透传"做成"声明覆盖"——与本次要修的问题同构。该分支现已在上面代码中，并在 §7.1 用例 2 中作为回归项锁定。


### 4.3 字段三分表（**这才是重构的真正产物**）

没有这张表，`composeOption` 只是把"静默丢弃"换成"静默覆盖"，问题原地平移。

| 类别 | 字段 | 冲突时 | 理由 |
|---|---|---|---|
| **引擎必需** | `series[].type` | 引擎赢（**告警**） | ECharts 按 type 选解析器；错则静默丢整条 series |
| | `series[].data` | 引擎赢（**整体替换**） | `%` 口径、2D→1D 转换、归一化都由引擎算 |
| | `xAxis[].type = 'category'` | 引擎赢 | 日期轴必须 category；`time` 类型在本仓库不用 |
| | `dataZoom` | 引擎独占 | 受工具栏按钮控制，不与声明合并 |
| | `grid` | 引擎独占 | 统一布局（`left:8/right:40/top:50`），见 `CHART_AXIS_RULES.grid` |
| **用户优先** | `series[].symbol` / `symbolSize` | 用户赢 | 纯展示声明，pyecharts 侧 `symbol='pin'` 就靠这条 |
| | `series[].areaStyle` | 用户赢 | **area 缺陷正解**（见 §5.1） |
| | `series[].markLine` / `markArea` / `markPoint` | 用户赢 | 标注类，引擎无对应能力 |
| | `series[].lineStyle` / `itemStyle` / `label` | 用户赢 | 样式类需按字段级合并，不整体丢弃 |
| | `series[].stack` | 用户赢 | 堆叠是用户语义 |
| | `xAxis[].name` / `yAxis[].name` | 用户赢 | 轴标题，引擎无意见 |
| | `yAxis[].min` / `max` / `scale` | 用户赢（`scale` 例外见下） | **`AI.md` 里 `min_=0.9` 的示例靠这条生效** |
| | `tooltip.formatter` | 用户赢 | 自定义格式化 |
| | `legend.orient` / `pageIconSize` / `textStyle` | 用户赢 | 布局细节 |
| **引擎默认（用户缺省时才补）** | `yAxis[].scale` | 用户声明优先，否则按族给 | bar 需从 0 起步；line/kline 自适应 |
| | `xAxis[].boundaryGap` | 同上 | bar/candlestick 为 true，其余 false |
| | `legend.top` / `type` / `width` | 同上 | 统一布局，但允许用户覆盖 |
| | `tooltip.trigger` / `axisPointer.type` | 同上 | **K 线 `shadow` vs `cross` 之争由此消失**（见 §5.3） |
| | `color` | 引擎独占 | 主题调色板（`getColors`），不参与合并 |

> **★ 第四类：不可表达项（默认值被剥除，合并救不回来）** —— 2026-11-19 补充
>
> `minimize_option` 会把"与 pyecharts 默认值相同"的声明 diff 掉，于是用户**显式设成默认值**的字段在 payload 里
> **根本不存在**，引擎"缺省才补"必然覆盖用户意图。这**不是合并顺序问题，是传输层信息缺失**：
>
> | 用户写的 | payload 里有吗 | 后果 |
> |---|---|---|
> | `is_smooth=False`（= pyecharts 默认） | 无 `smooth` 键 | 引擎补 `smooth:true` ⇒ **无法表达"我要直线"**（实测：C7 用例 `is_smooth=False` 最终为 `smooth:true`） |
> | `AxisOpts(scale=False)`（= 默认） | 无 `scale` 键 | 引擎按族补 `scale:true`（bar 除外） |
> | `LegendOpts(pos_top='auto')` 等默认值 | 无 | 引擎补 `top:5` |
>
> **S1 之前必须拍板**，二选一：
> 1. **认了**：把这些键登记为"引擎独占"，文档写明不由此通道控制（成本 0，但用户的 `is_smooth=False` 永远无效）；
> 2. **改传输**：`minimize_option` 对少数"表达性字段"（`smooth` / `scale`）免除 diff，payload 恒带显式值（成本小，但要动 `_DATA_PATHS` 之外的判定逻辑）。
>
> 无论选哪个，三分表都要**显式列出**这一类，否则 S2 验收时会以"我明明设了 False"的形式反复撞墙。

### 4.4 六个组件的迁移方式（**只改 patch，不改组件结构**）

迁移不是重写，是"把现有赋值语句从 `option.xAxis = {...}` 改成 `patch.xAxis = {...}`"：

```js
// 迁移前（GenericChart line 分支，现有写法）
option.xAxis = { type:'category', boundaryGap: false, data: extracted.xAxis };
option.yAxis = { type:'value', scale: true };
option.legend = CHART_AXIS_RULES.legend.build(rawSeries);
option.series = displaySeries.map((s,i) => ({ name:s.name, type:chartType, data:s.data }));

// 迁移后
const patch = {
    xAxis:  { type:'category', data: extracted.xAxis },   // 不再带 boundaryGap
    yAxis:  { type:'value' },                             // 不再带 scale
    legend: { data: rawSeries.map(s => ({name:s.name, icon:'rect'})) },
    series: displaySeries.map((s,i) => ({ type: resolveSeriesType(s, chartFamily), data: s.data })),
};
const option = composeOption(raw, patch);
// boundaryGap / scale / legend.top 由 "引擎默认" 规则在缺省时补
```

**6 个组件的迁移顺序（按回归面从小到大）**：

| 顺序 | 组件 | 行数 | 风险 | 说明 |
|---|---|---|---|---|
| 1 | PieChart | 41 | 低 | 无轴，只有 series/legend/tooltip |
| 2 | Toast / ColorPicker / TocMenu | 13/58/130 | 无 | 不走 buildOption，**不需迁移** |
| 3 | HeatmapChart | 70 | 低 | visualMap 是引擎必需项，需登记 |
| 4 | StackedChart | 128 | 中 | 有 `area` 死代码，顺带清理 |
| 5 | GridChart | 175 | 中 | `mode:'raw'`，已是 `JSON 深拷贝` 范式，最接近目标形态 |
| 6 | PerfChart | 316 | 中高 | 5 个 series 全为前端构造，用户声明面最小 |
| 7 | GenericChart | 256 | **最高** | 3 个分支 + 9 个 ref + `%`/`log` 数据变换 |

> `GenericChart` 放最后：它是唯一同时涉及"数据变换"与"声明透传"的组件，需等前 6 个验证完三分表的正确性。

---

## 5. 与既有两个缺陷的关系

### 5.1 area 缺陷：本方案的正解，但不能等

`notebook修复讨论.md` §1.6 记录 area 曾退化为折线。本方案的 `composeOption` 会自然修复它（`areaStyle` 属"用户优先"列，payload 有就保留）。

**✅ 已完成（2026-11-19，S0）**：没有等重构，按"一行改动先修"落地，并顺带清掉另两份同构白名单：

```js
// 单类型路径（原 :1027）
- const baseOption = { name: s.name, type: chartType === 'area' ? 'line' : chartType, data: s.data };
+ const baseOption = { ...s, name: s.name, type: st, data: s.data };

// % 区间收益的 displaySeries 重建（原 :994）
- return { name: s.name, type: s.type, stack: s.stack, data: r.data };
+ return { ...s, data: r.data };

// StackedChart 的 series map（原 :1400）
- const baseOption = { name: s.name, type: chartType === 'area' ? 'line' : chartType, data: s.data, stack: s.stack, label: ... };
+ const baseOption = { ...s, name: s.name, type: resolveSeriesType(s, chartType), data: s.data, stack: s.stack, label: ... };

// 并删除零调用方的死方法 CHART_AXIS_RULES.series.apply（内含 2 条 'area' 不可达分支）
```

理由：area 是**用户可见的功能缺失**，重构是**内部质量**。两者时间尺度不同，不应捆绑。

> 判据修正：`{...s}` 之后纯 line/bar **不再是"逐位不变"** —— 用户显式声明的 `symbol`/`symbolSize`/`lineStyle`/`markLine` 会开始生效（这是修复，不是回归）。
> 准确的判据是：**图元数与引擎覆盖项（`smooth`/`showSymbol`/bar 的 `itemStyle`·`label`）不变，用户声明项开始生效**。

### 5.2 `area` 前端伪类型的处置

`area` 在后端只是 `MinLine + areastyle_opts`，`series[].type` 恒为 `'line'`。因此：

- `chartType === 'area'` 的 14 处判据**应逐步删除**，而不是修好；
- 面积的语义由 `series[].areaStyle` 承载（payload 已带 `{opacity: 0.3}`），无需伪类型；
- 若确实需要"这是面积图"的语义（如工具栏给不同按钮），用 `cell.content.chartType`（后端已有该字段，`cell.py` 写入）。

### 5.3 K 线 tooltip `shadow` vs `cross`

`notebook修复讨论.md` §1.5 的待拍板项，在本方案下**自动消失**：

- `tooltip.axisPointer.type` 属"引擎默认（用户缺省时才补）"；
- 用户写 `TooltipOpts(axis_pointer_type='cross')` → 保留 `cross`；
- 用户没写 → 引擎补 `shadow`（现状不变）。

**不需要二选一，也不需要为它单独立项。**

---

## 6. 落地路线

| 阶段 | 内容 | 风险 | 完成判据 |
|---|---|---|---|
| **S0** ✅ 已完成（2026-11-19） | 修 area：单类型路径改 `{...s}` + 删 `applySeriesStyleByType` 死分支；顺带清掉 `%` 路径与 StackedChart 两份同构白名单 + 删死方法 `CHART_AXIS_RULES.series.apply` | 低 | 已达成：`chart('area')` 最终 option 含 `areaStyle`（含开 `%` 后、含堆叠面积）；SSR 出现 `fill-opacity=0.3/0.4`；图元数与引擎覆盖项不变 |
| **S1-a** ✅ 已完成（2026-11-19） | 轴/图例/tooltip 收敛到共享规则（**不含 composeOption**）：折线平滑 5 处 → `DEFAULT_LINE_SMOOTH` + `applyLineSmooth`；StackedChart 的 xAxis / yAxis.scale / legend / tooltip → `CHART_AXIS_RULES`（`legend.build` 加可选 `{type}`） | 低 | 已达成：9 类图 option 逐字段 diff **为空**，SSR 图元数与填充路径数完全一致 |
| **S1-b** ✅ 已完成（2026-11-19） | 落 `composeOption` + `deepAssign` + `applyDefaults` + `buildOptionDefaults`，**StackedChart 与 GenericChart（line-bar / scatter / candlestick 三分支）**改走"传 patch" | 中高 | 已达成：9 类图 option 逐字段 diff 为空、SSR 图元/填充数一致、% 与 log 回归通过、16 项合并语义单测 + 12 项声明存活断言全绿 |
| **S2** | 迁 GenericChart（3 分支 × 9 ref） | **高** | 7 项声明全部存活（修复讨论 §2.1 的表）+ 全部工具栏按钮回归 |
| **S3**（可选） | CDN 加版本钉（`?v=<git sha>` 或 hash） | 低 | 旧 HTML 引用的 JS 不再随 push 变化 |

> **S3 单独说明**：它比任何重构都更能降低"改前端影响历史报告"的风险，但需改 `notebook.py` 的模板变量与 `_CDN_PREFIX` 生成方式，且会让"改完立刻生效"变成"需重新导出"。**建议单独决策，不要塞进本次重构。**

### 6.1 与修复讨论 §4 的对应

| 修复讨论 | 本方案 | 差异 |
|---|---|---|
| P0 | S1 + S2 | 一致 |
| P0-a（area 单类型路径） | **S0** | 本方案把它提前为独立第一步 |
| P1（抽 `composeOption` 单一入口） | S1 的核心 | 一致 |
| P2（option 对拍） | §7 的验收手段 | 一致，本方案给了具体对拍脚本骨架 |

---

## 7. 验收：option 对拍（把"声明必须存活"变成硬断言）

仓库无前端 test runner，沿用修复讨论附录的方法，但**新增"声明存活"这一维度**：

```js
// 对拍脚本骨架（node，不入库）
const CASES = [
  { name: 'line+声明', chart: lineWithDecls, expect: ['yAxis.0.name', 'yAxis.0.min',
      'series.0.symbol', 'series.0.markLine', 'series.0.areaStyle',
      'legend.0.top', 'tooltip.axisPointer.type'] },
  { name: 'area',      chart: areaChart,     expect: ['series.0.areaStyle'] },
  { name: 'kline+ma',  chart: klineWithMA,   expect: ['series.1.type === "line"'] },
];

function checkSurvives(payload, finalOption, paths) {
  return paths.filter(p => resolvePath(finalOption, p) === undefined);
}
// 断言：返回空数组
```

**关键**：断言的是"payload 里有的字段，最终 option 里也有"，而不是"值等于某常量"。后者会随引擎默认值变化而误报。

### 7.1 回归矩阵（与修复讨论 §1.4 的图元归属法合并使用）

| # | 场景 | 判据 |
|---|---|---|
| 1 | 纯 line（无声明） | 对拍 diff 为空（逐位不变） |
| 2 | 纯 line（7 项声明） | 7 项全部存活 |
| 2b | **轴 patch 写对象、payload 是数组** | `yAxis[0].name/min/max` 必须在（§4.2 坑 1 的回归锁） |
| 3 | area | `areaStyle` 存活 |
| 4 | 纯 bar | 对拍 diff 为空 |
| 5 | K线+MA+散点 | 图元归属 `{0:n, 1:n, 2:n}` 三层全出 |
| 6 | 散点（气泡/名称） | `symbolSize` 为函数、`label.formatter` 存在 |
| 7 | Grid 双子图 | `gridIndex`/`xAxisIndex` 保留 |
| 8 | perf 业绩全景 | 5 面板全出、统计卡数值不变 |
| 9 | stacked 归一化 | 切换后数据为百分比 |
| 10 | 全部工具栏按钮 | 逐个点击无异常、无 console 报错 |

---

## 8. 什么情况下应该改变本方案

本方案的"不拆分、不上构建"依赖三条约束成立。若下列任一条变化，应重新评估：

| 触发条件 | 影响 |
|---|---|
| 引入构建链（Vite/ESM bundler） | 可拆文件；但需同时解决 `file://` 离线导出 |
| CDN 改为带版本钉 | 重构风险大幅下降，"影响历史报告"消失 |
| 组件数 > 10 或单组件 > 500 行 | 单文件维护成本陡增，拆分收益 > 加载顺序成本 |
| 出现第二个消费方（如 React 版渲染器） | 需抽出框架无关的 option 组装层 |

**当前均不成立**，故维持结论。

---

## 9. 一句话总结

> 重构的正当理由是"改动成本已高于重构成本"，而不是"代码看起来不优雅"。
> 本案的改动成本确实已经到线——同一个 bug（白名单重建）以 K 线叠加、area、`%` 路径、堆叠面积**四种面貌**各犯一次
> （前三种与堆叠面积已于 2026-11-19 全部改为透传，见 `notebook修复讨论.md` §1.6 / §1.9）。
> 但**唯一该动的是"重建 → 合并"这一层**；拆文件、上构建、换框架，都是在给这个问题加杠杆，而不是解决它。
> 而且真正的交付物不是 `composeOption` 这个函数，是**那张字段三分表**——函数三天能写完，表要吵三个月。
