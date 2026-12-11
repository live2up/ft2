# Notebook 模块 AI 助手指南

> **AI 助手请先阅读此文件**，掌握 Notebook 输出模块的调用规范和数据格式
>
> **版本：与源码同步（前端 v2.12，2026-12-11） | 文档更新：2026-12-11**

---

## 项目定位

Notebook 是 ft2 框架的 **HTML 报告生成器**，基于 Jinja2 + Vue3 + ECharts + ft-table 构建。核心职责是将 Python 数据结构转换为美观的交互式 HTML 报告。

**设计原则：**
- Python 端只负责数据组装，不负责渲染逻辑
- 图表通过 min_pyecharts 构建，输出 ECharts option JSON
- 表格通过 ft-table Vue 组件渲染
- 最终由 Jinja2 模板 + Vue3 组装为完整 HTML
- 数据以 JSON-LD 格式注入 `<head>`，AI 可优先抓取
- **输入即输出**：xAxis 数据原样通过，前端不做日期格式转换
- **后端管布局，前端管位置**：高度/间距/legend 空间由后端管理，前端仅做 legend 偏移

---

## 文件结构

```
notebook/
├── __init__.py      # 导出 Notebook 类
├── cell.py          # Cell/Section 数据类 + CellBuilder + 图表构建器
├── min_pyecharts.py # 精简版 pyecharts（自研，671 行，含 baseline diff 优化）
├── notebook.py      # Notebook 主类（用户 API 入口）
└── AI.md            # 本文件（用户文档见仓库 README / 本文件）

template/
├── notebook.html    # Jinja2 HTML 模板（数据以 JSON-LD 注入 <head>）
└── js/
    ├── notebook3D.js        # Vue3 渲染逻辑（CHART_AXIS_RULES 共享规则 + applyGridAxisRules）
    ├── notebook3D.css       # 样式
    ├── ft-table.js          # 表格组件
    ├── echarts.min.js       # ECharts 库
    ├── vue.global.prod.js   # Vue3 运行时
    ├── marked.min.js        # Markdown 渲染
    └── snapdom.min.js       # 截图/导出辅助
```

---

## 核心 API

### 导入

```python
from notebook import Notebook
```

### 构造

```python
nb = Notebook(title: str = "Notebook Report")
# title: 报告标题，同时作为默认输出文件名

# 自动聚合开关（v2.3.0，通常无需改动）
nb.auto_section = True            # False = 关闭自动聚合，回退旧平铺
```

### 输出

```python
nb.export_html(name=None, template_path=None, local_static=False, base_dir=None)
# name: 输出文件名（不含 .html 扩展名），默认使用标题
# template_path: 自定义模板路径，默认 ../template/notebook.html
# local_static: True=本地 file:// 资源（离线），False=CDN 资源（默认）
# base_dir: 输出目录（None=自动: 实例 base_dir > cwd）
nb.to_json()                                    # 导出 JSON 字符串
nb.to_dict()                                    # 导出字典
```

**输出路径规则：** HTML 文件输出目录按优先级：显式 `base_dir` 参数 > 实例属性 `nb.base_dir` > 当前工作目录 (`os.getcwd()`)。可通过 `nb.base_dir = '/path'` 预设输出目录。
**本地测试：** 使用 `local_static=True`，浏览器通过 `file://` 协议加载本地 JS/CSS。
**NaN 清洗边界：** `to_json()` 与 `export_html()` 会递归把 `NaN`/`Inf` 转成 `null`（`_clean_nan`）；**`to_dict()` 不清洗**，拿字典自己序列化时要留意。

---

## 单元格类型一览

| 方法 | 类型 | 说明 | 必填参数 |
|------|------|------|----------|
| `nb.section(title, collapsed=None)` | 布局 | **章节容器**（推荐，所有内容放其内；不写时裸 cell 自动聚合兜底，见下节） | `title: str` |
| `nb.markdown(text)` | 文本 | **Markdown（推荐）**，支持 `##` 标题、加粗、列表等 | `text: str` |
| `nb.table(data, columns=None, title=None, **options)` | 数据 | 表格 | `data: List[Dict] / DataFrame` |
| `nb.chart(chart_type, data, title=None, height='400px', **kwargs)` | 图表 | 图表 | 见下方图表规范 |
| `nb.metrics(data, title=None, columns=4)` | 数据 | 指标卡片 | `data: List[Dict] / Dict` |
| `nb.chartg(chart_type, data, height=200, **kwargs)` | 图表 | Grid 累加 | 同 chart |
| `nb.pyecharts(chart, title=None, height='400px', width='100%')` | 图表 | pyecharts 原生 | `chart: pyecharts 对象` |
| `nb.divider()` | 布局 | 分隔线 | 无 |
| `nb.text(text, color=None)` | 文本 | 文本（支持 color） | `text: str` |
| `nb.title(text, level=1)` | 文本 | 标题（不推荐，用 markdown 替代） | `text: str` |
| `nb.code(code, language='python', output=None)` | 代码 | 代码块 | `code: str` |
| `nb.html(html_content)` | 布局 | 原始 HTML（**section 内嵌入 / section 外顶层裸**，双重形态） | `html_content: str` |

**所有 cell 方法返回 `self`，支持链式调用**（例外：`nb.section()` 返回 `SectionContext` 供 `with`；`export_html()` 返回输出路径字符串）。

---

## 自动聚合（v2.3.0，AI 兜底机制）

### 动机

AI 智能体经常不写 `with nb.section()`，导致 markdown/text 等 cell 直接平铺到顶层，在页面上"浮空"、无容器视觉难看。v2.3.0 起后端自动兜底：**不写 `with` 时，顶层裸 cell 自动聚合为卡片式隐式 Section**（白底卡片 + 内边距，无标题栏、不进 TOC），不再浮空。

### 进/不进隐式卡片的完整规则

| 场景 | 行为 |
|------|------|
| `with nb.section()` 内 | 正常嵌入该 section（原逻辑不变） |
| 顶层 + 带 `title`（如 `nb.table(data, title='xx')`） | 自成单元素 section（原逻辑不变） |
| 顶层 + 无 title 的裸 cell（markdown/text/title/code/table/metrics/chart/pyecharts/chartg 合并产物） | **自动聚合进隐式卡片** |
| `nb.divider()` | 自动分段点：结束当前隐式卡片，后续裸 cell 开启新卡片 |
| `nb.html()` | **双重形态**：`with` 内 → 正常嵌入 section；section 外 → 顶层裸、不参与聚合 |
| 显式 `with nb.section()` 产物 | 直接挂顶层，绝不被收进隐式卡片 |

### 自动切分时机

连续裸 cell 聚合成一张卡片，以下时机自动落定当前卡片、开启新卡片：

1. `nb.divider()`
2. 带 `title` 的裸 cell（自成 section）
3. 显式 `with nb.section()`（含进入时）
4. `export_html()` / `to_dict()` / `to_json()`（落定尾部缓冲）

### 配置开关

| 属性 | 默认 | 说明 |
|------|------|------|
| `nb.auto_section` | `True` | 总开关。`False` 回退 v2.2 旧平铺行为 |

> 隐式 section **固定无标题**（title=None）：前端渲染为纯卡片、不进 TOC 导航。

### 最小示例

```python
nb = Notebook("极简报告")
nb.markdown("## 结论")       # 隐式卡片A
nb.metrics({'总收益': '15%'}) # 还在卡片A
nb.divider()                  # 分段
nb.markdown("## 明细")       # 隐式卡片B
nb.export_html()              # 落定尾部缓冲
```

---

## 数据格式规范（关键）

### 1. 表格 `nb.table()`

**数据输入：**

```python
# 方式1：List[Dict]（推荐）
data = [
    {'code': '000001', 'name': '平安银行', 'return': 0.15},
    {'code': '000002', 'name': '万科A', 'return': -0.05},
]

# 方式2：DataFrame（自动转换）
df = pd.DataFrame(data)
```

**columns 参数：**

```python
columns=['code', 'name', 'return']  # 字符串列表，控制显示列及顺序
# None 时显示所有列
```

**options 参数（**kwargs）：**

| 参数 | 类型 | 说明 | 示例 |
|------|------|------|------|
| `freeze` | `dict` | 冻结列 | `{'left': 2, 'right': 1}` |
| `page` | `dict / False` | 分页配置 | `{'size': 20}` 或 `False` 禁用 |
| `heatmap` | `dict` | 热力图效果 | `{'start': 2, 'end': -1, 'axis': 'column'}` |

**freeze（列冻结）使用建议：**

```python
# 场景1：多列表格，冻结标识列（最常见的推荐用法）
# 股票行情、持仓明细：冻结左侧 1-2 列标识列
nb.table(data, freeze={'left': 2})          # 前2列（代码+名称）固定

# 场景2：右侧汇总列固定
nb.table(data, freeze={'left': 2, 'right': 1})  # 左侧2列+右侧1列固定

# 何时用 freeze：
# ✅ 列数 ≥ 6 且前两列为标识列（代码+名称/日期+品种）
# ✅ 最后列为合计/汇总时，冻结 right:1
# ❌ 列数 < 5 → 不需要冻结，屏幕够宽
```

**heatmap（热力图效果）使用建议：**

> **默认风格（2026-12-10 用户确认）**：不传 `colors`，保持 `ft-table` 组件默认
> `['#2196f3', '#fff', '#f44336']`（蓝→白→红）。A 股红涨绿跌配色仅在用户明确要求时作为可选覆盖，不要当默认。
> 图表同理：**不主动写死 `series` 颜色**，默认使用 Notebook 的 `warmToCool` 调色板。

```python
# 核心参数
heatmap={
    'start': 2,      # 从第2列开始着色（跳过代码、名称列）
    'end': -1,       # 到倒数第1列（-1 排除最后的汇总列）
    'axis': 'column' # 'column'=每列独立归一化 / 'table'=全表统一
}

# 场景1：收益矩阵 → column 模式（默认配色，不传 colors）
heatmap={'start': 2, 'axis': 'column'}
# 效果：收益%列按组件默认 蓝→白→红；需 A 股涨跌色时用户明确要求再加
#       colors=['#4caf50', '#fff', '#f44336']

# 场景2：因子暴露 → table 模式（全表统一比较强度）
heatmap={'start': 1, 'axis': 'table', 'colors': ['#fff', '#ff9800']}
# 效果：全局按强度着色，发现最强/最弱因子

# 场景3：自定义配色（仅用户明确要求时）
heatmap={'start': 2, 'colors': ['#4caf50', '#fff', '#f44336']}  # 可选：A 股涨跌惯例（绿→白→红，跌绿涨红）
heatmap={'start': 2, 'colors': ['#fff', '#1565c0']}             # 2 色渐变：浅→深（单调强度）
# 默认保持组件默认色 ['#2196f3', '#fff', '#f44336']（蓝→白→红），不要主动覆盖
# colors 长度 2 = 双色渐变（低→高）；3 = 三色渐变（低→中→高，中间为白/中性色）

# 何时用 heatmap：
# ✅ 数据列 ≥ 3 且有数值列（收益率、因子值、权重等）
# ✅ 需要快速识别数值大小/正负的矩阵数据
# ❌ 纯文本列（策略名、分类标签）→ 不需要热力图
```

**freeze + heatmap 组合用法（推荐）：**

```python
# 场景：行业轮动矩阵
nb.table(industry_data,
    columns=['行业', '近1月', '近3月', '近6月', '近1年', '年均'],
    freeze={'left': 1},                        # 冻结行业列
    heatmap={'start': 2, 'end': -1, 'axis': 'column'},  # 数值列着色，汇总列除外
    title='行业轮动收益矩阵')

# 场景：选股结果
nb.table(stock_data,
    columns=['代码', '名称', '收益率', '因子得分', '市值', '行业'],
    freeze={'left': 2},                        # 代码+名称固定
    heatmap={'start': 3, 'end': 5, 'axis': 'column'},  # 数值列着色
    page={'size': 20},                         # 分页
    title='优选股票池')
```

**page 配置：**

```python
page=False                              # 禁用分页（≤20行时推荐）
page={'size': 20}                       # 每页 20 条
page={'size': 20, 'options': [10, 20, 50, 100]}  # 自定义选项
# 不传 page → 默认分页，每页 10 条
```

---

### 2. 指标卡片 `nb.metrics()`

**数据输入：**

```python
# 方式1：List[Dict]（推荐，支持 color）
data = [
    {'name': '总收益率', 'value': '45.2%', 'color': 'green'},
    {'name': '夏普比率', 'value': '1.85'},
    {'name': '最大回撤', 'value': '-12.5%', 'color': 'red'},
]

# 方式2：Dict（便捷，自动转换）
data = {'收益率': '15%', '夏普': '1.5'}

# columns: 每行显示卡片数，默认 4
nb.metrics(data, title='核心指标', columns=4)
```

**颜色支持：** `red`, `green`, `blue`, `yellow`, `orange`, `purple`, `gray` 等

---

### 3. 图表 `nb.chart()`

**chart_type 支持的类型：**

| 类型 | 说明 | 数据格式 |
|------|------|----------|
| `'line'` | 折线图 | 标准格式 / DataFrame |
| `'area'` | 面积图 | 标准格式 / DataFrame |
| `'bar'` | 柱状图 | 标准格式 / DataFrame |
| `'scatter'` | 散点图 | 标准格式 / DataFrame |
| `'kline'` | K线图 | 标准格式 / DataFrame |
| `'pie'` | 饼图 | 列表格式 / DataFrame |
| `'heatmap'` | 热力图 | 嵌套字典 / DataFrame |
| `'perf'` | 业绩全景 | 标准格式（传入原始资产值，前端自动计算收益/回撤/超额） |

#### 3.1 标准格式（line / area / bar / scatter / kline）

```python
{
    'xAxis': ['2024-01', '2024-02', '2024-03'],  # X 轴类目
    'series': [
        {'name': '策略', 'data': [1.0, 1.05, 1.12]},
        {'name': '基准', 'data': [1.0, 1.02, 1.05]},
    ]
}
```

#### 3.2 DataFrame 自动转换规则（按图表类型不同）

**line / area / bar：** 第一列 → xAxis，其余列 → series

```python
# df 列: ['date', 'nav', 'benchmark']
# 转换: xAxis=df['date'], series=[{'name':'nav','data':[...]}, {'name':'benchmark','data':[...]}]
nb.chart('line', df, title='净值曲线')
```

**scatter：** 第一列→名称，第二列→X，第三列→Y，第四列(可选)→气泡大小

```python
# 推荐: DataFrame
# 3列 → 散点图 (name, x, y)
df = pd.DataFrame({'股票': ['茅台','平安'], '波动率': [15.2,8.1], '收益率': [0.82,0.45]})
nb.chart('scatter', df, title='波动率 vs 收益率')
# 自动: X轴名=波动率, Y轴名=收益率, series名=波动率 vs 收益率, tooltip=茅台 (15.2, 0.82)

# 4列 → 气泡图 (name, x, y, size)
df = pd.DataFrame({'股票': ['茅台','平安'], '波动率': [15.2,8.1], '收益率': [0.82,0.45], '权重': [60,30]})
nb.chart('scatter', df, title='气泡图')
# 第4列自动映射气泡大小

# 进阶: pyecharts 原生 dict（类目散点，xAxis 为标签）
{'xAxis': ['A', 'B', 'C'], 'series': [{'name': '', 'data': [10, 20, 30]}]}
# 进阶: pyecharts 原生 dict（数值散点，xAxis 可选）
{'series': [{'name': '', 'data': [[1, 10], [2, 20]]}]}
# 进阶: pyecharts 原生 dict（气泡图）
{'series': [{'name': '', 'data': [[1, 10, 60], [2, 20, 80]]}]}
```

**kline：** 第一列 → xAxis（日期），需包含 open/close/low/high 字段（自动识别中英文列名）

```python
# 标准格式
{
    'xAxis': ['2024-01-01', '2024-01-02'],
    'series': [{'name': 'K线', 'data': [[开,收,低,高], [开,收,低,高]]}]
}
# DataFrame 格式: df 列 ['date', 'open', 'close', 'low', 'high']
# 字段映射: open→['open','开盘','Open','OPEN','o'], close→['close','收盘','Close','CLOSE','c'],
#           low→['low','最低','Low','LOW','l'], high→['high','最高','High','HIGH','h']
nb.chart('kline', df_kline, title='K线')
```

**pie：** 第一列 → name，第二列 → value

```python
# 列表格式（标准）
[{'name': '股票', 'value': 60}, {'name': '债券', 'value': 30}]
# DataFrame 格式: df 列 ['类别', '权重'] → name=类别, value=权重
nb.chart('pie', df_pie, title='资产分布')
```

**heatmap：** 第一列 → X 轴，其余列名 → Y 轴

```python
# 嵌套字典格式: {Y: {X: value}}
{'2023': {'1月': 0.02, '2月': -0.01}, '2024': {'1月': 0.05}}
# DataFrame 格式: df 列 ['月份', '策略A', '策略B']
# → X轴=['1月','2月',...], Y轴=['策略A','策略B']
nb.chart('heatmap', df_heatmap, title='月度收益')
```

#### 3.3 perf 业绩全景

```python
# 传入原始资产值（非收益率），前端自动计算收益/回撤/超额
# 数据格式与 line 相同: {'xAxis': [...], 'series': [{'name': '策略', 'data': [1.0, 1.05, ...]}]}
nb.chart('perf', data, title='业绩全景')
```

#### 3.4 图表可选参数

```python
nb.chart('line', data,
    title='净值曲线',           # Cell 标题
    height='400px',             # 容器高度
    width='100%',               # 容器宽度

    # 全局配置（dict 格式，自动转为 pyecharts opts 对象）
    title_opts={'title': '图表标题'},
    legend_opts={'is_show': True},
    tooltip_opts={'trigger': 'axis'},
    xaxis_opts={'name': '日期'},
    yaxis_opts={'min_': 0.9, 'max_': 1.3},
    datazoom_opts=[{'type_': 'slider', 'range_start': 0, 'range_end': 100}],
    visualmap_opts={'min_': 0, 'max_': 100},
    axispointer_opts={'type_': 'line'},
    grid_opts={'contain_label': True},

    # 系列配置（统一应用到所有系列）
    series_opts={'is_smooth': True, 'symbol_size': 6},
)
```

**前端工具栏（line/area 图表）**：

图表渲染后，工具栏提供以下交互按钮：

| 按钮 | 说明 |
|------|------|
| `⛶` | 全屏切换 |
| `%` | 区间收益模式（基于可见区间起点计算累计收益率） |
| `log` | 对数尺度（**只改 y 轴**；line/area、Grid 第一子图）/ 对数刻度（PerfChart 第一面板） |
| `⇄` | 滚动轴（dataZoom 滑块） |

- **按钮四分类**（2026-09-18 确立）：**轴类** `log`（禁止改数据）· **口径类** `%`（line/Grid：区间收益重定基；stacked `归`；heatmap 缩放乘数——改数据且须用户显式选择）· **视角类** `⇄` 滚动轴、PerfChart 区间选择（只改可见窗口）· **标签类** `V`/`名`/pie 与 stacked 的 `%`（只改展示）
- 对数尺度（line/area、Grid 第一子图）：**只覆盖 `yAxis`**（原生 `type:'log'` + `min/max = 'dataMin'/'dataMax'`）——数据零改动、无需反解；非正值不做处理。实测窄幅（1.00~1.20）下原生 log 只标注两端刻度（`splitNumber` 无效），精确读数请用 `%` 的线性视图
- 数值精度（2026-12-11，**仅展示层**）：原生 log 轴标签用 `fmtAxisNumber`——**最多 3 位小数且为上限**（整数原样、末尾 0 不补，`0.8718263→0.872`、`2→2`）；超长浮点尾巴（`2.2808801499999998`）由此消除。tooltip 默认 `valueFormatter` 为最多 4 位小数（保留整数部分，K 线四元组逐项格式化）。两者都只在**缺省**时补，用户 `set_global_opts` 里声明的 `axisLabel.formatter` / `tooltip.formatter` 优先；`%` + `log` 叠加时仍是 `{value}%`
- 对数刻度（PerfChart 第一面板）：**目前仍是数据变换**（`log10(1+R/100)` + 轴/tooltip 反解，`R ≤ -100%` 断线）；其「超额」为差值序列，同轴做 log 需另定规则 ⇒ 待按规范改造
- `%` 与 `log` 相互独立，可同时开启（2026-09-18 取消原互斥）；叠加 = 区间收益数据 + 对数 y 轴（**切 log 不改任何数据点**）
- **`%` 的基准按滚动位置**（2026-09-18 确认）：全部数据 ⇒ 基准 = 第一个点；区间数据 ⇒ 基准 = 起点前一根（`baseIdx = startIdx-1`），故曲线左边缘 ≈ 0%（0 点落在可见区外半根 bar）
- bar 图表不支持 log 尺度（从 0 起步的语义要求）

---

### 4. Grid 图表 `nb.chartg()`

将多个图表垂直合并为一个 Grid 布局，**累加模式**。
主要用于**同一时间轴的多个数据纵向堆叠**（如净值+仓位+信号）。

```python
nb.chartg('line', nav_data, height=300)
nb.chartg('bar',  pos_data, height=150)
nb.chartg('line', sig_data, height=100)
# 在下一个 cell 或 section 退出时自动合并输出
```

**高度语义（px 绝对定位）：**
- `height=300` → chart 绘图区 300px（不包含 legend 和间距）
- 总高度 = `sum(heights) + gap×(n-1) + legend_h×n`
- `gap=30px`（子图间距，后端常量）
- `legend_h=28px`（每子图 legend 预留，后端常量，前端 `GRID_LEGEND_HEIGHT` 同步）

**Grid 特性：**
- 每个子图**独立 xAxis**（各带 data），dataZoom 联动全部子图；x 轴 data 一致时 tooltip 轴指示器自动联动
- datazoom 滑块**联动全部子图**
- 各子图的 legend 分别定位在各自 grid 上方 28px
- Y 轴左对齐（统一 `left: 80px`，`containLabel: false`）
- 折线图/面积图从 X 轴起点开始（`boundaryGap: false`），柱状图/K线留白（`true`）

**触发合并的时机：**
- 调用任何非 chartg 的 cell 方法时
- 退出 `with nb.section(...)` 时
- 调用 `export_html()` 时

---

### 5. pyecharts 原生 `nb.pyecharts()`

当 `nb.chart()` 的简化封装不够用时，直接使用 pyecharts 对象。**输出会自动精简**（经 `minimize_option` 处理），去除冗余默认值，减小 HTML 体积。

```python
from pyecharts.charts import Line
from pyecharts import options as opts

line = Line()
line.add_xaxis(['1月', '2月', '3月'])
line.add_yaxis('策略', [1.0, 1.05, 1.12], is_smooth=True)
line.add_yaxis('基准', [1.0, 1.02, 1.04], is_smooth=False)
line.set_global_opts(yaxis_opts=opts.AxisOpts(min_=0.9))

nb.pyecharts(line, title='净值曲线', height='500px')
```

> **轴层透传（2026-12-07 复核）**：`set_global_opts(...)` 的 **轴范围（`min_`/`max_`）、轴名已透传**——
> v2.10 `composeOption` + `applyDefaults` 后单图路径生效；Grid 路径 `applyGridAxisRules` 也保留 `...y`（上例的 `yaxis_opts=min_=0.9` 已生效）。
> `legend` 位置/`tooltip` 形式在 Grid 路径仍由前端统一构建（本次未改）。
> **series 级属性已透传**：`areaStyle` / `symbol` / `symbolSize` / `lineStyle` / `markLine` 均会保留。

**同图叠加（`.overlap()`）支持范围（2026-11-19 起）：**

| 组合 | 说明 |
|------|------|
| `candlestick + line` | K 线 + 均线 |
| `candlestick + scatter` | K 线 + 买卖点 |
| `line + bar` | 折线 + 柱状 |
| `line + scatter` | 折线 + 散点 |

图层顺序**不影响识别**：图表族按 `series` 的类型集合判定（优先级 `candlestick > bar > 纯 scatter > line/area`），所以 `Line().overlap(Kline())` 与 `Kline().overlap(Line())` 等价。坐标系（`boundaryGap` / `scale`）按族里最强制约的类型取值。

```python
kline = Kline().add_xaxis(dates).add_yaxis('日K', ohlc)            # 每项 [开,收,低,高]
ma5 = Line().add_xaxis(dates).add_yaxis('MA5', ma5_values)
buy = Scatter().add_xaxis([]).add_yaxis('买点', [[3, 9.5]], symbol='pin')
nb.pyecharts(kline.overlap(ma5).overlap(buy), title='K线+均线+买卖点')
```

**散点数据形态（`category` 轴，务必按此写）：**

| 写法 | 精简后数据 | 落点 | 结论 |
|------|-----------|------|------|
| `add_xaxis([])` + `[[x, y]]` | `[[1, 9], [3, 8]]` | 9 / 8 | **推荐**（绝对坐标） |
| `add_xaxis(类目)` + `[y]`（1D） | `[['2024-01-01', 9], ...]` | 9 / 8 | 可用 |
| `add_xaxis([])` + `ScatterItem(name=..., value=[x, y])` | `[{name, value}]` | 9 / 8 | 可用 |
| `add_xaxis(类目)` + `[[x, y]]` | `[['2024-01-01', 1, 9], ...]` | **1 / 3** | **禁止**（pyecharts 拼成 3 元，y 错位） |

**两种形态约束（前端会报警，不会自动改数据）：**

- **K 线数据必须是 `[开,收,低,高]` 四元组**。不是四元组时 ECharts 会**静默丢弃**整条 series（不抛错、无 console），现由前端护栏给出 `console.warn` + Toast 提示。
- 数据是四元组但 `series.type` 不是 `candlestick`（如手写 dict 漏了 type）时同样会提示，避免"看着像 K 线却画成折线"。

**toolbar 按钮按族给出**：`line` 族 → `%` / `log`；`bar` 族 → `V`（数值标签）；纯 `scatter` 族 → `名`；`candlestick` 族 → 仅 `⇄`（滚动轴）。K 线不支持 `%` / `log`（`[开,收,低,高]` 按数值口径换算无意义）。

---

### 6. 章节容器 `nb.section()`

```python
# 基础章节
with nb.section("收益分析"):
    nb.metrics([...], title="核心指标")
    nb.chart('line', {...}, title="净值曲线")

# 可折叠章节
with nb.section("详细数据", collapsed=True):   # 默认折叠
    nb.table(data)

# 可折叠但默认展开
with nb.section("风险分析", collapsed=False):
    nb.chart('line', {...})

# 嵌套章节（level 自动递增）
with nb.section("风险分析"):
    with nb.section("回撤分析"):
        nb.chart('line', {...})
```

**collapsed 参数：**
- `None`（默认）：不可折叠
- `True`：可折叠，默认折叠
- `False`：可折叠，默认展开

---

## 输出 JSON-LD 结构

Notebook 最终输出到 HTML `<head>` 中的 JSON-LD 数据：

```python
{
    "@context": "https://schema.org",
    "@type": "Dataset",
    "title": "报告标题",
    "createdAt": "2026-05-11 10:30:00",
    "children": [
        {
            "type": "title",
            "content": "标题文本",
            "options": {"level": 1}
        },
        {
            "type": "metrics",
            "content": [{"name": "收益率", "value": "15%"}],
            "options": {"columns": 4}
        },
        {
            "type": "table",
            "content": [{"code": "000001", ...}],
            "options": {"columns": [{"field": "code", "title": "代码"}], "freeze": {"left": 2}}
        },
        {
            "type": "chart",
            "content": {"charts": {/* echarts option */}, "width": "100%", "height": "400px", "chartType": "line"}
        },
        {
            "type": "section",
            "title": "章节标题",
            "options": {"level": 1},
            "children": [...]
        }
    ]
}
```

**模板渲染：** 数据以 `<script id="notebook-data" type="application/ld+json">` 注入 `<head>`，AI 优先读取，Vue3 从同一数据源初始化。

**自动聚合的隐式 section（v2.3.0）：** 与显式 section 相同 JSON 形态，但**无 `title` 字段**（前端因此不渲染标题栏、不进 TOC）：

```python
{
    "type": "section",
    "children": [
        {"type": "markdown", "content": "## 结论"},
        {"type": "metrics", "content": [{"name": "收益", "value": "15%"}], "options": {"columns": 4}}
    ]
    # 无 "title" → 前端渲染为纯卡片（隐式），不进 TOC 导航
}
```

---

## 常见模式

### 回测报告

```python
from notebook import Notebook

nb = Notebook("策略回测报告")

nb.metrics({
    '总收益率': '45.2%',
    '年化收益': '18.5%',
    '夏普比率': '1.85',
    '最大回撤': '-12.5%',
}, title="核心指标")

nb.chart('line', {
    'xAxis': dates,
    'series': [
        {'name': '策略', 'data': nav_list},
        {'name': '基准', 'data': benchmark_list},
    ]
}, title='净值曲线', series_opts={'is_smooth': True})

with nb.section("风险分析"):
    nb.chart('line', {
        'xAxis': dates,
        'series': [{'name': '回撤', 'data': drawdown_list}]
    }, title='回撤曲线')

with nb.section("交易明细", collapsed=True):
    nb.table(trade_data, columns=['date', 'code', 'action', 'price', 'amount'])

nb.export_html()
```

### 因子分析报告

```python
nb = Notebook("因子分析报告")

nb.metrics({
    'IC均值': '0.0523',
    'IC标准差': '0.1834',
    'IR': '0.2852',
    'IC>0占比': '62.3%',
}, title="IC统计")

nb.chart('bar', {
    'xAxis': dates,
    'series': [{'name': 'IC', 'data': ic_series}]
}, title='IC序列')

nb.chart('heatmap', monthly_returns_dict, title='月度收益热力图')

with nb.section("分组收益"):
    nb.table(group_data, columns=['group', 'return', 'count'],
             heatmap={'start': 2, 'axis': 'column'})

nb.export_html()
```

### Grid 多图合并（同时间轴）

```python
nb = Notebook("策略综合分析")

# 同一时间轴的多个指标纵向堆叠
nb.chartg('line', nav_data, height=300)   # 净值：chart 绘图区 300px
nb.chartg('bar',  pos_data, height=150)   # 仓位：chart 绘图区 150px
nb.chartg('line', sig_data, height=100)   # 信号：chart 绘图区 100px
nb.divider()  # 触发合并，总高 = 300+150+100 + 30×2 + 28×3 = 694px
              # v2.3.0: divider 同时作为隐式卡片分段点

nb.export_html()
```

---

## 注意事项

1. **xAxis 键名**：图表标准格式使用 `'xAxis'`（不是 `'x'`）
2. **DataFrame 转换规则（按类型不同）**：line/area/bar → 第一列→xAxis其余→series；kline → 第一列→xAxis+自动识别OHLC字段；pie → 第一列→name第二列→value；heatmap → 第一列→X轴其余列名→Y轴
3. **scatter DataFrame 格式**：3列→散点(name,X,Y)，4列→气泡(第4列=大小)，自动推断轴名+series名
4. **chartg 自动合并**：chartg 是累加模式，在下一个非 chartg 操作时自动 flush
5. **输入即输出原则**：xAxis 日期字符串原样传入，前端用 `category` 类型直接显示，不做时区/格式转换
6. **Grid 高度语义**：`height` = chart 绘图区高度（px），不包含 legend 和间距，后端自动累加
7. **输出路径**：`export_html()` 输出目录优先级：显式 `base_dir` > `nb.base_dir` > `os.getcwd()`。可预设 `nb.base_dir = '/path'`。
8. **链式调用**：所有 cell 方法返回 self，可 `nb.title("A").text("B").divider()`
9. **section 内 title**：在 `with nb.section(...)` 内，cell 的 `title` 参数作为小标题；在 section 外，`title` 参数会自动创建一个单元素 section；`title` 为空的顶层裸 cell 会自动聚合为卡片式隐式 Section（v2.3.0）
10. **pyecharts 延迟导入**：pyecharts 仅在首次使用图表时导入，不影响纯文本/表格场景的性能

---

## AI 建议性用法

### 表格 ft-table 最佳实践

| 场景 | freeze | heatmap | page | 说明 |
|------|--------|---------|------|------|
| 持仓明细 | `left:2` | `start:3` column | `{size:20}` | 代码+名称固定，盈亏列着色 |
| 交易记录 | — | — | `{size:20}` | 纯文本为主，不需要冻结 |
| 行业轮动矩阵 | `left:1` | `start:2,end:-1` column | False | 行业名固定；默认不传 `colors`，用户明确要求 A 股涨跌色时再配绿→白→红 |
| 因子暴露分析 | `left:1` | `start:2` table | False | 全表统一比较，找最强因子 |
| 选股结果 | `left:2` | `start:3,end:5` column | `{size:20}` | 多列数值指标着色 |
| 绩效汇总（≤10行） | — | — | False | 行少直接展示，不用分页 |

**推荐原则：**
- 标识列（代码/名称/日期）→ freeze 左冻结
- 数值列 ≥ 3 → heatmap 着色，`axis: 'column'` 最常见
- **默认不传 `colors`** → 保持组件默认蓝→白→红；只有用户明确要求 A 股涨跌色时才用绿→白→红
- 汇总/合计列 → `end: -1` 排除，不参与着色
- 行数 ≤ 20 → `page: False`，一眼看完
- freeze + heatmap 组合是最出彩的表格用法

### Section 层次结构（推荐）

`with nb.section()` 是组织报告层次的核心机制，遵循以下推荐结构：

```python
# ═══════ 推荐报告结构 ═══════
with nb.section("核心指标"):    # 一级 section
    nb.metrics({...})          # 顶层概览，无需 title

with nb.section("收益分析"):    # 一级 section
    nb.chart('line', {...}, title='净值曲线')     # title 作为小标题
    nb.chart('bar', {...}, title='月度收益')

with nb.section("风险分析"):    # 一级 section
    nb.metrics({...}, title='风险指标')
    nb.chart('area', {...}, title='回撤序列')

    with nb.section("VaR 分析"):   # 二级 section（嵌套）
        nb.metrics({...})
        nb.chart('line', {...})

with nb.section("交易明细", collapsed=True):  # 默认折叠
    nb.table(trades)
```

**推荐原则：**

| 原则 | 说明 |
|------|------|
| **顶层放概览** | 报告标题后 `nb.metrics()` 放核心 KPI（推荐包在 `with nb.section("核心指标")` 内；不写也会自动聚合兜底），让读者一眼掌握全局 |
| **一级 section 按主题划分** | 核心指标 / 收益分析 / 风险分析 / 交易分析，每个 `<h2>` 大标题 |
| **二级 section 用于细分** | 风险分析下可嵌套 VaR / 最大回撤 / 波动率 等子主题 |
| **深度 ≤ 2** | 最多嵌套到二级 section，更深会影响可读性 |
| **section 内 cell 加 title** | 在 section 内部，图表/表格的 `title` 作为 `<h3>` 小标题展示 |
| **text/markdown 推荐在 section 内** | `nb.text()` 和 `nb.markdown()` 推荐放 `with nb.section()` 内获得小节标题；不写也会被自动聚合兜底（v2.3.0） |
| **长列表 section 折叠** | 交易明细、原始数据等用 `collapsed=True`，保持报告简洁 |
| **4-6 个一级 section** | 太少内容拥挤，太多层级琐碎，4-6 个主题是最佳平衡 |

**典型报告层次参考：**

```
策略回测报告
├── 核心指标 (一级 section)               ← 顶层 KPI 卡片
├── 收益分析 (一级 section)
│   ├── 净值曲线 (chart, title='净值曲线')
│   └── 月度收益 (chart, title='月度收益')
├── 风险分析 (一级 section)
│   ├── 风险指标 (metrics, title='风险指标')
│   ├── 回撤序列 (chart, title='回撤序列')
│   └── VaR 分析 (二级 section)
│       └── VaR/CVaR (metrics)
├── 交易分析 (一级 section)
│   ├── 交易统计 (metrics, title='交易统计')
│   └── 盈亏分布 (chart, title='盈亏分布')
└── 交易明细 (一级 section, collapsed=True)  ← 默认折叠
    └── 全部成交记录 (table)
```

**核心原则：优先用 `with nb.section()` 包裹内容；不写也会被自动兜底（v2.3.0）。**

Notebook 的 HTML 报告视觉层次依赖 section 构建——section 提供标题栏、卡片边框、折叠交互、导航锚点。完整规则见上方 **「自动聚合（v2.3.0，AI 兜底机制）」** 章节。

- **推荐写法**：常规报告仍用 `with nb.section()`，获得标题栏、可折叠、TOC 导航锚点
- **兜底效果**：不写 with 时裸 cell 自动成卡片；连续裸 cell 聚合为一张卡片，`divider()` 分段
- **`nb.html()` 双重形态**：`with` 内正常嵌入 section；section 外顶层裸、不参与自动聚合

**title / text / markdown 的正确用法：**

 `nb.markdown()` 是**最推荐**的文本方式（支持 `##` 标题、加粗、列表、代码块等），其次是 `nb.text()`（支持 color）。`nb.title()` 不推荐主动使用。

 所有文本方法都**推荐在 section 内部使用**（v2.3.0 起不写 `with` 也会自动聚合兜底）：

 ```python
 with nb.section("收益分析"):
     nb.markdown("### 净值走势")                      # 推荐：用 ## 做小标题
     nb.chart('line', {...})
     nb.markdown("**解读：** 净值持续创新高")          # 加粗文本
     nb.text("备注：数据截至 2026-06-30", color="gray") # 辅助说明
 ```

**不使用 section 的情况（v2.3.0 起有兜底）：**

```python
# ⚠️ 不写 with：所有裸 cell 会被自动聚合为一张卡片（不浮空），但无小节标题/导航
nb.metrics({...})
nb.chart('line', {...}, title='净值')
nb.chart('bar', {...}, title='收益')
nb.table(data)
# 兜底效果：自动聚合成 1 张隐式卡片；若要分小节，在两组内容间加 nb.divider() 即可自动分段

# ✅ 推荐：用 with 显式分组，获得标题栏 + TOC 导航 + 可折叠
with nb.section("核心指标"):
    nb.metrics({...})
with nb.section("收益分析"):
    nb.chart('line', {...}, title='净值')
    nb.chart('bar', {...}, title='收益')
```

### 图表高度选择

| 场景 | 推荐 height | 说明 |
|------|------------|------|
| 主净值图 | 300-400 | 核心图表，应占较多视觉空间 |
| K线图 | 300 | 蜡烛图需要足够高度才能看清 |
| 柱状图 | 150-200 | 适合月度收益、仓位等 |
| 信号/辅助图 | 100-150 | 次要信息，紧凑即可 |
| Grid 总计 | 500-700 | 2-3 个子图组合的推荐总高 |

### 何时用 chart vs chartg

```
chart()  → 独立图表，需要单独标题/legend/坐标轴
chartg() → 多个图表共享时间轴，纵向堆叠（如净值+仓位+信号）
```

### Grid 高度计算规则

```python
# 后端自动计算，无需手动
total = sum(chart_heights) + 30×(n-1) + 28×n
# 例: 300+150+150 → total = 600 + 30×2 + 28×3 = 744px
```

### 前端渲染规则（AI 无需关心，仅供参考）

- xAxis: Grid 在 `x.type` 缺省且 `x.data` 存在时补 `category`；用户声明的 `time` 轴会保留；单图 `time`(日期)/`category`(非日期) 自动检测
- yAxis: line/scatter/kline → `scale:true`（自适应），bar → `scale:false`（从0起步）
- tooltip: Grid 多子图在 x 轴 data 完全一致时，`axisPointer` 自动联动（2026-12-07）
- legend: 始终 `type='scroll'`，ECharts 自动根据容器宽度决定是否翻页
- Grid Y轴对齐: `left: 80px` + `containLabel: false`

---

## 依赖

- Python >= 3.8
- pandas
- jinja2
- pyecharts >= 2.1.0

---

> 最后更新：2026-12-10
