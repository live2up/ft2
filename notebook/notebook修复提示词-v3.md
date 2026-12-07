# notebook 修复提示词（2026-12-07 · v3 源头方案）

> **用途**：交给 codebuddy 执行修复。本文是**可执行任务书**，不是分析文档——每条都给了文件:行、改法、验收判据。
> **依据**：`notebook/notebook修复-源头方案.md`（**权威**）+ `notebook修复意见.md`（v2）+ `notebook修复意见-审核报告.md`。
> **⚠ v3 变更**：**§1 已整体替换为源头方案**（长度守恒 + 全空省略 + 标量长度检查），**删除 `_POSITIONAL_LISTS` 白名单**。理由见 §1.3——白名单枚举的是开放集合，补不完（已实证 `visualMap.inRange.color`、`brush.toolbox` 两个反例）。
> **执行前必读**：§0 红线、§8 执行顺序。

---

## 0. 红线（违反即回退重做）

1. **单图路径零改动**。`_diff_config_list` / `deep_diff` 是 `minimize_option`、`MinChart.dump_options_dict`、`minimize_grid_option` **三处共用**的通用函数。任何改动后，单图输出必须与改前**逐字节一致**。
2. **不许"顺手"重构**。本次只修 §1~§3 列出的缺陷。`notebook3D.js` 已有一版未提交 diff，只在其上做最小增补，不要重排、不要重格式化。
3. **不要引入任何键名白名单**。见 §1.3——这是本次的核心设计决定。
4. **改前先自建基线快照**：在动任何代码之前，先跑 §7 的"改前快照"脚本并保存 JSON。改完用它做逐字节对比。**没有基线就没有验收**。
5. **注释格式**：`# [修复] 2026-12-07 描述` / `// [修复] 2026-12-07 描述`（AGENTS 规范）。
6. **临时脚本放 `tmp/`**，不要污染 `notebook/`。根目录保持整洁。
7. **不要提交 git**，改完等人工 review。

---

## 1. P0-A：列表 diff 长度守恒（核心修复 · 源头方案）

### 1.1 位置

`notebook/min_pyecharts.py`：
- `deep_diff`（`:97-123`）
- `_diff_config_list`（`:151-170`）

### 1.2 根因（一句话）

`_preserve_grid_structural`（`:555-616`）的**全部前提**是 `result[key][i]` 对应 `current[key][i]`；而 `_diff_config_list` 压缩列表后下标**不再对应**。二者在同一函数链里必然冲突。

→ **真正的源头是"列表 diff 必须长度守恒"，不是"哪些键要占位"。**

### 1.3 ⛔ 不要用白名单（重要）

v2 曾提议 `_POSITIONAL_LISTS = {('xAxis',), ('yAxis',), ('grid',), ('dataZoom',)}`。**本次弃用**，原因：

1. `_diff_config_list` 是**通用**函数，面对的列表种类由 pyecharts option 结构决定，是**开放集合**；
2. 白名单**补不完**——已实证两个反例：
   - `visualMap.inRange.color`（颜色渐变）：3 色被静默截断成 2 色；
   - `brush.toolbox`（笔刷工具裁剪）：`['rect','clear']` → `['clear']`，**这条在现状代码就错**。
3. tuple 技术上可以嵌套任意深度（`('visualMap','inRange','color')` 是合法写法），**所以问题不是"写不出"，而是"你不知道还有多少个要写"**。

> 〔措辞订正〕原文曾写"结构上写不出三层路径"——**不准确**（codebuddy §8.3-1 指出，正确）。真正的理由是"枚举开放集合、维护不完"。

每漏一个键就是一次新事故。**本次要消除这个 bug 类，不是这一个实例。**

### 1.4 改法（照抄）

**改动 ①** —— 在 `deep_diff` 之前新增两个判定助手：

```python
# [新增] 2026-12-07 列表长度守恒后，"全空占位"表示"无差异"
def _is_empty_placeholder(x) -> bool:
    return isinstance(x, dict) and not x


def _all_placeholders(lst) -> bool:
    return isinstance(lst, list) and len(lst) > 0 and all(_is_empty_placeholder(x) for x in lst)
```

**改动 ②** —— `deep_diff` 的列表分支（原 `:117-120`）：

```python
        elif isinstance(value, list) and isinstance(baseline[key], list):
            diff_list = _diff_config_list(value, baseline[key], current_path)
            # [修复] 2026-12-07 长度守恒后，"全空占位"即"无差异" → 省略该键。
            #   否则单图会凭空多出 {"yAxis": [{}]}、Grid 会多出 "title": [{}, {}]。
            if diff_list and not _all_placeholders(diff_list):
                result[key] = diff_list
```

**改动 ③** —— 整体替换 `_diff_config_list`：

```python
def _diff_config_list(current_list: list, baseline_list: list, parent_path: tuple) -> list:
    """[修复] 2026-12-07 长度守恒：dict 列表逐项占位（空 diff → {}），
    保证 result[i] 与 current_list[i] 下标对应（_preserve_grid_structural 的前提）。
    标量列表无法用占位表达"等于默认"，改为「长度变化或有差异 → 整份保留，否则整份丢弃」。
    """
    result = []
    for i, item in enumerate(current_list):
        if isinstance(item, dict):
            base_item = _pick_series_baseline(item, i, baseline_list)
            if isinstance(base_item, dict):
                # 无条件占位：sub 为空时用 {} 表达"该项等于默认，但位置要留"
                result.append(deep_diff(item, base_item, parent_path))
            else:
                result.append(item)
        else:
            # [修复] 2026-12-07 长度变化本身即差异（含显式缩短 / 前缀恰等于默认）。
            #   ⚠ 缺这一行会丢配置：range_color=['#50a3ba']（只留默认首色）时，
            #   循环只 continue 不 append，result 为空 → 被误判"无差异"→ 省略该键。
            if len(current_list) != len(baseline_list):
                return list(current_list)
            if i < len(baseline_list) and item == baseline_list[i]:
                continue                       # 该项等于默认，暂不决定
            return list(current_list)          # 有任一差异 → 整份保留
    return result                              # 全部等于默认 → 整份丢弃
```

> **`len` 检查是 codebuddy §8.2 复核补入的**（原方案漏了这个边界，实测 `range_color` 1 色/2 色仍会被省略）。已确认"放在循环内"与"放在循环前"**结果完全等价**，按上面写法即可，不必调整位置。

### 1.5 为什么必须两处一起改（别只改一半）

| 只改 ① | 只改 ② | 两处同改 |
|---|---|---|
| 修好 visualMap/dataZoom/grid，但**引入 11 处噪声**：单图多出 `"yAxis": [{}]`（8 处）、空 `"title": [{}, {}]`（3 处） | 无意义（没有全空列表产生） | ✅ 22 场景 ALL PASS |

原理：① 修**语义**（下标必须对应），② 修**表示**（无差异就该没这个键）。**只做一半，必然要么漏修、要么噪声。**

### 1.6 验收

跑 §7 脚本，22 场景全绿（见 §7.2 表格，17 条断言覆盖）。

---

## 2. P1：Grid 多子图 tooltip 联动

### 2.1 位置

`template/js/notebook3D.js:2014-2022`（`GridChart.buildOption` 内，未提交 diff 那 10 行）。

### 2.2 要改的 3 件事

当前未提交代码（**已存在，在此基础上改，不要重写**）：

```js
const xAxes = option.xAxis || [];
const refData = xAxes[0] && xAxes[0].data;
if (xAxes.length > 1 && Array.isArray(refData) &&
    xAxes.every(ax => Array.isArray(ax && ax.data) && ax.data.length === refData.length &&
                      ax.data.every((v, i) => v === refData[i]))) {
    option.axisPointer = { link: [{ xAxisIndex: 'all' }] };
}
```

**改 ①：合并式，别整体替换**（否则 `nb.pyecharts(Grid)` 用户声明的 `axisPointer.type='cross'` 会被吞）

```js
option.axisPointer = {
    ...(option.axisPointer || {}),
    link: (option.axisPointer && option.axisPointer.link) || [{ xAxisIndex: 'all' }],
};
```

**改 ②：加 `gridIndex === i` 守卫**（`axisPointer.link` 按轴索引配对，手工 Grid 不保证 `gridIndex === xAxisIndex`）

在 `xAxes.every(...)` 的条件里追加：

```js
ax && (ax.gridIndex === undefined || ax.gridIndex === i)
```

注意 `every` 要拿到下标，改成 `xAxes.every((ax, i) => ...)`。

**改 ③：`data` 归一化，消除对象型假阴性**

建议抽一个局部助手（就放在条件前面，不必抽到模块级）：

```js
// 轴数据归一化：对象型 {value: ...} 取 .value；无 data 返回 null（不参与联动判定）
const axisDataOf = (ax) => {
    if (!ax || !Array.isArray(ax.data)) return null;
    return ax.data.map(v => (v !== null && typeof v === 'object') ? v.value : v);
};
```

然后判定改为：所有轴 `axisDataOf` 非 null 且逐项 `Object.is`（或对 NaN 用 `Number.isNaN` 双判）相等。

**要求**：改完 `option.tooltip = CHART_AXIS_RULES.tooltip.build()`（`:2012`）那行**不要动**——它整体覆盖 payload tooltip 是既有行为，本次不在范围内。

### 2.3 验收

用 node 侧单测（参照 `notebook/tmp/_s1b_unit.cjs` 的形态；node v26.5.0 可用）：

1. 两子图同 x → `axisPointer.link` 存在且 `[0].xAxisIndex === 'all'`；
2. 两子图异 x → 无 `axisPointer.link`；
3. payload 已带 `axisPointer: {type:'cross'}` → 注入后 `type` 仍为 `'cross'`；
4. `xAxis[1].gridIndex === 0`（≠ 1）→ 不注入；
5. `data` 为 `[{value:'2026-01-01'}, ...]` 且两轴等价 → **注入**（归一化生效）；
6. `data` 含 `NaN` 且两轴同位都是 `NaN` → 注入（NaN 视为相等）。

浏览器端（人工，可选）：鼠标在任一子图移动 → 另一子图出现十字线。

---

## 3. P1：`chartg` 的 `axispointer_opts` —— 两处必须同改

### 3.1 位置与改法

| # | 文件:行 | 改什么 |
|---|---|---|
| 1 | `notebook/cell.py:107-115` | `opts_map` 加一行 `'axispointer_opts': opts.AxisPointerOpts,` |
| 2 | `notebook/cell.py:763-768` | `_build_grid` 的 `global_opts_keys` 列表加 `'axispointer_opts'` |
| 3 | `notebook/cell.py:643-647` | `CellBuilder.chart` 的 `global_opts_keys` 同样加 `'axispointer_opts'` |

### 3.2 为什么必须三处一起改

- 只改 #2/#3（白名单）不改 #1：`_create_opts`（`:120-121`）走兜底 `return opts_dict`，裸 dict 直接进 `set_global_opts` → dump 出 **`{"type_": "cross"}`**（pyecharts 前缀键未剥离）→ ECharts **静默忽略**。这比现状更糟：现状是静默丢弃，改后是"看起来生效但实际没生效"。
- 只改 #1 不改 #2/#3：用户传的 `axispointer_opts` 仍被留在 `kwargs` 里丢弃。

### 3.3 注意

`opts.AxisPointerOpts` 的构造参数是 **`type_='cross'`**（不是 `type=`，传 `type=` 直接 `TypeError`）。JSON 层才是 `"type": "cross"`。写文档/示例时要写清这个两层差异。

### 3.4 验收

```python
nb.chartg('line', ..., axispointer_opts={'type_': 'cross'})
# 断言 payload 的 axisPointer 含 "type": "cross"（合法键），且不含 "type_"
```

同样对 `nb.chart(..., axispointer_opts=...)` 验一遍（走 `CellBuilder.chart`）。

---

## 4. P2：文档同步（6 处）

**逐条改，不要合并改写**：

| # | 文件:行 | 现状 → 改成 |
|---|---|---|
| 1 | `notebook/AI.md:442-443` | 「所有子图**共享 xAxis**」→「每个子图独立 xAxis（各带 data），dataZoom 联动全部子图；x 轴 data 一致时 tooltip 轴指示器自动联动」 |
| 2 | `notebook/AI.md:472-476` | 「`min_/max_`…目前不透传」→ 已过期。v2.9 `composeOption`+`applyDefaults` 后单图已透传；Grid 路径 `applyGridAxisRules` 也保留 `...y`。**改成"已透传"并注明验证日期 2026-12-07** |
| 3 | `notebook/AI.md:840` | 「Grid 统一 `type='category'`」→「Grid 在 `x.type` 缺省时补 `category`；用户声明的 `time` 轴会保留」 |
| 4 | `notebook/AI.md:838-843` | 补一条 tooltip 联动规则（同 #1 末句） |
| 5 | `notebook/notebook.py:176` | docstring「所有子图共享 xAxis，独立 yAxis」→ 与 #1 同口径 |
| 6 | `template/js/notebook3D.js` 文件头 | 加 changelog 条目；分区索引表行号更新为：第三部分 **2208**、第四部分 **2343**、第五部分 **2405**、第六部分 **2539**、第七部分 **2556**（起点实测值；终点请按改完后的实际行号重算） |

> 注意 #6：**改完 §2/§3 后行号会再变**，务必最后一步做，用实际行号覆盖。

---

## 5. P1：CDN `@master`（**需用户授权，不要自行执行**）

- 现状：`notebook.py:473` `_CDN_PREFIX = '...@master/template'`；`template/notebook.html` 有 **7 处**静态引用（`:7-12` + `:58`）。
- 后果：本地改 JS 后默认报告仍跑旧 JS；`@master` + jsDelivr 缓存（~12h）导致同一 HTML 渲染不可复现。
- **本次不要改代码**。只在文档写清：验证 JS 改动必须 `local_static=True`。
- 版本化方案（`?v=commit` vs 导出时复制本地 JS）**等用户拍板**再动。

---

## 6. 下游脚本（`D:\01-Doc\Quant\量化复盘\exp261207\`，**不在 ft2 仓库**）

> 已核实该目录存在，`01-a-RS20动量滚动250日分位信号图.py` 共 152 行。**本仓库内的修改不影响它，需单独授权。**

| # | 行 | 问题 | 改法 |
|---|---|---|---|
| 1 | `:25` | `pd.Timestamp.now()` 依赖机器本地时区。UTC 机器在北京时间 17:00 时 `hour=9 < 15` → 误删当天已收盘 bar | `pd.Timestamp.now(tz='Asia/Shanghai').tz_localize(None)`。**不要用 `tz_convert(None)`**（会转成 UTC-naive） |
| 2 | `:24` | 注释「收盘前=上一收盘的重复」只对盘前成立，盘中是实时价 | 按 AGENTS 规范改 `# [修复] 2026-12-07 ...` 并修正语义 |
| 3 | `:39` | `pd.cut(..., [0, .1, ...])` 默认 `include_lowest=False`，`PCT==0` 掉出分桶 | 加 `include_lowest=True` |
| 4 | — | 全库仅此脚本剔除占位 bar（实测 `hour<15` 仅 1 处命中） | 建议抽 `量化复盘/common.py::load_daily_closed`，**待用户确认后再做** |

---

## 7. 回归脚本（**必须新建，这是交付物的一部分**）

新建 `notebook/tmp/_grid_yaxis_regression.py`（注意：`tmp/` 被 `.gitignore:12` 忽略，属临时验证件；若希望入库，放 `notebook/regression_test.py` 并另行说明）。

### 7.1 先建"改前快照"（动代码前做）

```python
# -*- coding: utf-8 -*-
"""notebook Grid 轴/布局回归 —— 改前基线快照"""
import sys, json, copy
sys.path.insert(0, r'D:/01-Doc/Quant/ft2')
import notebook.min_pyecharts as mp
from notebook.cell import _build_grid, CellBuilder
from pyecharts.charts import Grid, Line, Scatter
from pyecharts import options as opts
# 需要 brush 用例时：from pyecharts.charts import Scatter 已有，BrushOpts 在 opts 里

def b(name, h=200, sn='x'):
    return {'type': 'line',
            'data': {'xAxis': ['a', 'b'], 'series': [{'name': sn, 'data': [1, 2]}]},
            'height': h}

def snap():
    out = {}
    D1 = {'xAxis': ['1月','2月','3月'], 'series': [{'name':'s','data':[1.0,1.05,1.12]}]}
    D2 = dict(D1, series=D1['series'] + [{'name':'b','data':[1.0,1.02,1.04]}])
    for ct in ('line','bar','area','scatter'):
        for tag, d in (('单', D1), ('双', D2)):
            out[f'单图-{ct}-{tag}'] = CellBuilder.chart(ct, copy.deepcopy(d)).content['charts']
    def dual():
        c = Line(); c.add_xaxis(['a','b']); c.add_yaxis('A',[1,2]); c.add_yaxis('B',[10,20],yaxis_index=1)
        c.extend_axis(yaxis=opts.AxisOpts(min_=-5,max_=5)); return c
    out['单图-extend_axis'] = CellBuilder.pyecharts(dual()).content['charts']
    def grid_mixed():
        g = Grid()
        c1 = Line(); c1.add_xaxis(['1月','2月']); c1.add_yaxis('净值',[1.0,1.05])
        g.add(c1, grid_opts=opts.GridOpts())
        c2 = Line(); c2.add_xaxis(['1月','2月']); c2.add_yaxis('仓位',[0.3,0.5])
        g.add(c2, grid_opts=opts.GridOpts(pos_top='60%', height='30%'))
        return g
    out['pyecharts-Grid-混合位置'] = CellBuilder.pyecharts(grid_mixed()).content['charts']
    def grid_default():
        g = Grid()
        for n in ('a','b'):
            c = Line(); c.add_xaxis(['x','y']); c.add_yaxis(n,[1,2])
            g.add(c, grid_opts=opts.GridOpts())
        return g
    out['pyecharts-Grid-全默认'] = CellBuilder.pyecharts(grid_default()).content['charts']
    def stacked_dz():
        c = Line(); c.add_xaxis(['a','b','c']); c.add_yaxis('s',[1,2,3], stack='g')
        c.set_global_opts(datazoom_opts=[opts.DataZoomOpts(),
                                         opts.DataZoomOpts(type_='inside', range_start=10, range_end=90)])
        return c
    out['单图-stacked-双dataZoom'] = CellBuilder.pyecharts(stacked_dz()).content['charts']
    def vm(colors):
        c = Scatter(); c.add_xaxis(['a','b']); c.add_yaxis('s',[1,2])
        c.set_global_opts(visualmap_opts=opts.VisualMapOpts(
            is_show=True, min_=0, max_=10, range_color=colors))
        return c
    out['visualMap-3色保留默认首色'] = CellBuilder.pyecharts(vm(['#50a3ba', '#0f0', '#f00'])).content['charts']
    out['visualMap-3色全自定义']     = CellBuilder.pyecharts(vm(['#00f', '#0f0', '#f00'])).content['charts']
    out['visualMap-1色仅默认首色']    = CellBuilder.pyecharts(vm(['#50a3ba'])).content['charts']
    out['visualMap-2色默认前2']      = CellBuilder.pyecharts(vm(['#50a3ba', '#eac763'])).content['charts']
    out['visualMap-空列表']         = CellBuilder.pyecharts(vm([])).content['charts']
    def brush_crop():
        c = Scatter(); c.add_xaxis(['a','b']); c.add_yaxis('s',[1,2])
        c.set_global_opts(brush_opts=opts.BrushOpts(tool_box=['rect', 'clear']))
        return c
    out['brush-toolbox裁剪'] = CellBuilder.pyecharts(brush_crop()).content['charts']
    out['chartg-2子图默认'] = _build_grid([b('a'), b('b')])
    out['chartg-3子图默认'] = _build_grid([b('a'), b('b'), b('c')])
    cs = [b('a',320), b('b')]; cs[1]['kwargs'] = {'yaxis_opts': {'min_':0,'max_':100}}
    out['P0-2子图仅第二设'] = _build_grid(cs)
    cs2 = [b('a'), b('b'), b('c')]; cs2[1]['kwargs'] = {'yaxis_opts': {'min_':0,'max_':100}}
    out['P0-3子图仅中间设'] = _build_grid(cs2)
    return out

if __name__ == '__main__':
    print(json.dumps(snap(), ensure_ascii=False, sort_keys=True, indent=1))
```

> ⚠ **每个用例必须 `copy.deepcopy`**：`_build_grid` 会 `kwargs.pop(...)` **就地清空入参**（`cell.py:754, 768`）。同一对象连调两次，第二次已无配置，用例会**假通过**。

把改前输出存成 `tmp/_grid_baseline.json`。

### 7.2 改后断言（必须全绿 · 22 场景 / 17 条）

| # | 用例 | 期望 | 断言 |
|---|---|---|---|
| 1 | 单图 8 项（line/bar/area/scatter × 单/双系列） | **不变** | 与 baseline 逐字节一致，且 `'yAxis' not in out` |
| 2 | `pyecharts-Grid-全默认` | **不变** | 逐字节一致 |
| 3 | `chartg-2子图默认` / `chartg-3子图默认` | **不变** | 逐字节一致 |
| 4 | `visualMap-3色全自定义` | **不变** | 逐字节一致 |
| 5 | `visualMap-空列表` | **不变** | 与"不传 range_color"输出一致（锁定 pyecharts 归一化语义） |
| 6 | `P0-2子图仅第二设` | **变** | `min/max` 在 `yAxis[1]`，`yAxis[0]` 无 |
| 7 | `P0-3子图仅中间设` | **变** | `min/max` 在 `yAxis[1]`，`[0]`/`[2]` 无 |
| 8 | `pyecharts-Grid-混合位置` | **变** | `grid[0]` 无 `top`/`height`；`grid[1]` 有 `60%`/`30%` |
| 9 | `单图-extend_axis` | **变** | `yAxis[0]` 无 `min/max`；`yAxis[1]` 有 `-5/5` |
| 10 | `单图-stacked-双dataZoom` | **变** | `dataZoom` 项数 = **2**（改前 1） |
| 11 | `visualMap-3色保留默认首色` | **变** | `inRange.color` 3 色完整（改前只有 2 色） |
| 12 | `visualMap-1色仅默认首色` | **变** | `inRange.color` = `["#50a3ba"]`（改前该键被省略） |
| 13 | `visualMap-2色默认前2` | **变** | `inRange.color` = `["#50a3ba","#eac763"]`（改前被省略） |
| 14 | `brush-toolbox裁剪` | **变** | `brush.toolbox` = `["rect","clear"]`（改前只有 `["clear"]`） |
| 15 | 两子图都设不同范围 | — | 各自留在自己 gridIndex |
| 16 | 入参不污染 | — | 同一对象连调两次（各自 deepcopy 前先验原对象）输出一致 |
| 17 | `axispointer_opts` | — | `chartg` / `chart` 两条路径 payload 均含合法 `axisPointer.type`（非 `type_`） |

> **第 6~14 项是必须发生变化的回归用例**——它们锁住本次修复的 8 个缺陷。若某项"没变化"，说明没修好。
>
> 第 12/13 项是 codebuddy §8.2 复核发现的边界（原方案无 `len` 检查时这两项**仍然错**）；第 14 项是本次复核新发现——`brush.toolbox` 在**现状代码**就错，与本次改动无关，但会被源头方案自动修好。
>
> 表内 17 条覆盖 22 个快照场景（第 1、3 条各含多个）。

---

## 8. 执行顺序

```
0. 存 §7.1 改前快照                     ← 必须先做
1. §1 min_pyecharts.py 三处改动（长度守恒 + 全空省略 + 标量长度检查）
2. 跑 §7.2 断言 1~16                    ← 单图零回归是红线；6~14 必须"变"
3. §3 cell.py 三处 axispointer_opts
4. 跑断言 17
5. §2 notebook3D.js 三处改动（合并式 / gridIndex 守卫 / 归一化）
6. node 单测（§2.3 的 6 项）
7. §4 文档 6 处（行号表最后做）
8. 报告 diff，等人工 review —— 不要提交
```

**卡住就问，不要猜**：
- §1.3（**为什么不能用白名单**，以及 `visualMap.inRange.color` / `brush.toolbox` 实证）；
- §1.5（为什么必须两处一起改，只改一半会怎样）；
- §3.2（`axispointer_opts` 三处同改的原因）。

这三处理解偏了，修完就是"看起来对了但埋了新坑"。

---

## 9. 交付物清单

- [ ] `notebook/min_pyecharts.py`：`_is_empty_placeholder` / `_all_placeholders` + `deep_diff` 列表分支 + `_diff_config_list` 重写（带 `[修复]` 注释，**无白名单**）
- [ ] `notebook/cell.py`：3 处 `axispointer_opts`
- [ ] `template/js/notebook3D.js`：tooltip 联动三处改动 + 文件头 changelog
- [ ] `notebook/AI.md`：4 处口径
- [ ] `notebook/notebook.py`：1 处 docstring
- [ ] `notebook/tmp/_grid_yaxis_regression.py`：**22 场景 / 17 条断言**全绿（含 visualMap 4 例 + brush 1 例）
- [ ] 改前/改后逐字节对比报告（贴关键差异即可）
- [ ] `git status` 确认未提交

---

## 附：审核口径修正记录（避免反复）

| 项 | 原判断 | 修正 | 依据 |
|---|---|---|---|
| **修复策略** | v2 白名单 `_POSITIONAL_LISTS` | **改为长度守恒 + 全空省略（源头方案）** | 白名单枚举的是**开放集合、补不完**：`visualMap.inRange.color`（3→2 色）、`brush.toolbox`（`['rect','clear']`→`['clear']`，现状代码就错）。注意 tuple 本身可嵌套任意深度，问题不是"写不出"而是"不知道还有多少个"。详见 `notebook修复-源头方案.md` §1 |
| `dataZoom` 压缩是否生效 | 审核报告判"前端重建 → 影响为零" | **改判为真实生效** | 单图 `StackedChart` 走 `composeOption`，但 `patch`/`defaults` **都不含 `dataZoom`** → payload 原样保留。实测两条压缩成一条，滑块消失。源头方案自动覆盖，无需单列 |
| `title` 占位 | 曾列"可选修" | **不修** | 实测加入后输出 `[{}, {"text":"T2"}]`，可见效果与现状**完全相同**（`title` 无 `gridIndex` 语义）。源头方案已自动处理：全空则省略，所以 `title` 也不会冒出噪声 |
| `量化复盘` 目录 | 审核报告报"NOT FOUND" | **更正**：在 `D:\01-Doc\Quant\量化复盘\`，文件存在（152 行） | 上轮只在 ft2 仓库内搜索，判断有误 |
| `DEADENDS.md` | 报"全库不存在" | **部分更正**：ft2 内不存在，但 `量化复盘\memory\DEADENDS.md` 存在 | 同上。登记去向仍以 `ft2/审核意见.md` 为准 |
| `xAxis` 免疫表述 | 审核报告指出免疫靠 `data` 字段 | **维持** | 源头方案下无需讨论：所有列表统一长度守恒，"哪些免疫"不再是问题 |
