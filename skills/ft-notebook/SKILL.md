---
name: ft-notebook
description: ft-notebook —— 用 ft2/notebook v2.3 生成交互式 HTML 报告。当用户要求"生成报告""出个 HTML 报告""可视化结果""导出报告""notebook 报告""把结果做成网页"，或跑完量化回测/因子分析/特征探索后需要产出可视化交付物时使用。覆盖 table/metrics/chart/chartg/section 全部 API、数据格式、章节模板、图表选型索引。
agent_created: true
---

# ft-notebook — ft2 HTML 报告生成

ft2 `notebook` 模块（v2.3.0）的调用规范。基于 Jinja2 + Vue3 + ECharts + ft-table，把 Python 数据结构转为单文件交互式 HTML。

**适用报告类型**：回测报告、因子/特征分析、探索实验对比、数据普查结果。

---

## 一、最小可跑骨架

```python
import sys, os
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')   # ★ ft2 仓库根（固定路径）

from notebook import Notebook

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output')
os.makedirs(OUTPUT_DIR, exist_ok=True)

nb = Notebook("报告标题")
nb.base_dir = OUTPUT_DIR          # ★ 预设输出目录，否则落到 os.getcwd()

with nb.section("一、核心指标"):
    nb.metrics({...})

nb.export_html()                   # → output/报告标题.html
```

**输出路径优先级**：`export_html(base_dir=)` > `nb.base_dir` > `os.getcwd()`。
**离线调试**：`export_html(local_static=True)` 走 `file://` 本地资源，否则默认 CDN（需联网）。

**默认风格约束（2026-12-10 用户确认）**：
- **热力表不随意改配色**：默认不传 `colors`，沿用 `ft-table` 默认 `['#2196f3', '#fff', '#f44336']`（蓝→白→红）。
- **图表不主动写死 `series` 颜色**：默认使用 Notebook 的 `warmToCool` 调色板。
- **报告骨架优先 `with nb.section()`**：4-6 个一级 section，嵌套不超过 2 层。

---

## 二、API 速查

| 方法 | 用途 | 关键参数 |
|---|---|---|
| `nb.section(title, collapsed=None)` | 章节容器（`with` 用） | `collapsed`: None=不可折叠 / True=默认折叠 / False=可折叠默认展开 |
| `nb.markdown(text)` | **推荐文本方式**，支持 `##`、加粗、列表、代码块 | — |
| `nb.metrics(data, title=None, columns=4)` | 指标卡片 | data: `List[Dict]` 或 `Dict` |
| `nb.table(data, columns=None, title=None, **opts)` | 表格 | `freeze` / `page` / `heatmap` |
| `nb.chart(type, data, title=None, height='400px', **kw)` | 图表 | type: line/area/bar/scatter/kline/pie/heatmap/perf |
| `nb.chartg(type, data, height=200, **kw)` | Grid 累加（共享 X 轴堆叠） | 同 chart |
| `nb.pyecharts(chart, title=None, height='400px', width='100%')` | pyecharts 原生对象（高级需求） | — |
| `nb.text(text, color=None)` | 单行文本 | color: red/green/blue/gray 等 |
| `nb.divider()` | 分隔线（同时是隐式卡片分段点） | — |
| `nb.code(code, language='python', output=None)` | 代码块 | — |
| `nb.html(html_content)` | 原始 HTML（双重形态，见 §六） | — |
| `nb.export_html(name=None, ...)` | 导出 HTML | name 默认取标题 |
| `nb.to_json()` / `nb.to_dict()` | 导出结构化数据 | — |

所有方法返回 `self`，支持链式。**优先用 markdown，不要主动用 `nb.title()`。**

---

## 三、数据格式（易错点集中区）

### 3.1 表格 `nb.table()`

```python
# 数据：List[Dict] 或 DataFrame（自动转换）
nb.table(df, columns=['代码','名称','收益率','IC'], freeze={'left': 2})

# 三件套参数
freeze  = {'left': 2, 'right': 1}                      # 冻结列
page    = False | {'size': 20} | {'size':20,'options':[10,20,50]}   # 不传=默认每页10
heatmap = {'start': 2, 'end': -1, 'axis': 'column'}    # 着色
```

| 场景 | freeze | heatmap | page |
|---|---|---|---|
| 绩效汇总（≤10 行） | — | — | `False` |
| 持仓/选股明细 | `left:2` | `start:3,end:5` column | `{size:20}` |
| 行业/因子矩阵 | `left:1` | `start:2,end:-1` column | `False` |
| 因子暴露（全表比强度） | `left:1` | `start:2` **table** | `False` |
| 交易记录（纯文本） | — | — | `{size:20}` |

`axis: 'column'` = 每列独立归一化（最常用）；`'table'` = 全表统一（找最强/最弱因子）。

**热力表默认风格（重要：不要随意改配色）**：

```python
# 默认写法：只声明着色范围，不传 colors
nb.table(df, heatmap={'start': 2, 'end': -1, 'axis': 'column'})
```

- **默认不传 `colors`**：沿用 `ft-table` 组件默认配色 `['#2196f3', '#fff', '#f44336']`（蓝→白→红）。
- **只有用户明确要求时才传 `colors`**；如明确要求 A 股涨跌色，再用 `['#4caf50', '#fff', '#f44336']`（绿→白→红，跌绿涨红），不要把它当默认。
- `colors` 长度 2 = 双色渐变，3 = 三色（中间为白/中性色）；图表也不要主动写死 `series` 颜色，默认走 Notebook 的 `warmToCool` 调色板。

### 3.2 指标卡片 `nb.metrics()`

```python
nb.metrics({'总收益率': '45.2%', '夏普': '1.85'}, title='核心指标')     # Dict 便捷式
nb.metrics([{'name':'最大回撤','value':'-12.5%','color':'red'}], columns=4)  # 支持 color
```

### 3.3 图表 `nb.chart()`

**统一标准格式**（line/area/bar/scatter/kline/perf）：

```python
{'xAxis': [...], 'series': [{'name': '策略', 'data': [...]}, {'name':'基准','data':[...]}]}
```

> ⚠️ 键名是 **`'xAxis'`**（大驼峰），不是 `'x'`。写错会静默渲染失败。

**各类型 DataFrame 自动转换规则**：

| 类型 | 转换规则 |
|---|---|
| line / area / bar | 第一列 → xAxis，其余列 → series |
| scatter | 3 列 → (name, X, Y)；4 列 → 第 4 列做气泡大小 |
| kline | 第一列 → xAxis + 自动识别 open/close/low/high（支持中英文列名） |
| pie | 第一列 → name，第二列 → value |
| heatmap | 第一列 → X 轴，其余列名 → Y 轴；或嵌套 dict `{Y:{X:v}}` |
| perf | 格式同 line，但**传原始资产值**（如 1.0→1.15），前端自动算收益/回撤/超额 |

**常用可选参数**：

```python
nb.chart('line', data, title='净值曲线', height='300px', width='100%',
         series_opts={'is_smooth': True},        # 系列级：平滑、symbol_size
         yaxis_opts={'min_': 0.9},               # 注意 min_ 下划线（避 Python 关键字）
         datazoom_opts=[{'type_':'slider'}])
```

| 参数 | 说明 |
|---|---|
| `width` | 容器宽度，默认 `'100%'` |
| `series_opts` | 系列级配置：`is_smooth`（平滑）、`symbol_size` 等 |
| `yaxis_opts` | Y 轴配置，避关键字用下划线：`min_` / `max_` |
| `datazoom_opts` | 数据缩放：`[{'type_': 'slider'}]` |
| `xaxis_opts` / `legend_opts` / `tooltip_opts` | 同理，避关键字用下划线 |
| `visualmap_opts` | 视觉映射（色带） |
| `grid_opts` | 网格配置 |

> **前端工具栏**（图表渲染后右上角按钮）：`%` = 区间收益重定基 · `log` = **对数尺度，只改 y 轴不改数据** · `⇄` = dataZoom 滑块 · `⛶` = 全屏。
> `log` 适用于净值/比值型量（恒正、以 1.0 为平衡点）；**不适用于**收益率/回撤等以 0 为平衡点的差值型量。

### 3.4 Grid 堆叠 `nb.chartg()`

同一时间轴的多个指标纵向堆叠（净值 + 仓位 + 信号）。**累加模式**，遇非 chartg 操作 / section 退出 / export 自动合并。

```python
nb.chartg('line', nav_data, height=300)   # height = 该子图绘图区高度（px）
nb.chartg('bar',  pos_data, height=150)
nb.chartg('line', sig_data, height=100)
nb.divider()   # 触发合并
# 总高 = sum(h) + 30×(n-1) + 28×n = 300+150+100+60+84 = 694px（后端自动算）
```

共享 xAxis + datazoom 联动，各自独立 yAxis。

---

## 四、章节模板（按报告类型选）

> 分工：**A 走账户分析类**（回测报告有专用输出，**不许手搭**）；
> **B / C 原生手搭**（因子分析、探索实验没有对应的分析器类）。
>
> **py 模板只锚定 A / B 两个规范场景**（`references/template_report.py`，可跑验证）；
> C 与各类技法（Grid 堆叠、图表选型、渲染规则）**以本文描述为准** ——
> 技法灵活多变，固化成代码会变成两头维护。

### 模板 A — 回测报告（★ **不要手搭**，走账户分析类）

**回测报告的唯一规范做法 = `AccountAnalyzer.to_notebook()`** —— 章节由框架自动生成
（基础信息 → 策略 vs 基准对比表〔含 5 个超额指标〕 → 交易指标 / perf 净值图 / 交易记录 9 列）。
手搭必然缺项、口径也不一致。**本技能只负责扩展点**：

```python
from core.analyzer import AccountAnalyzer

analyzer = AccountAnalyzer(account=engine.account)        # full 回测，指标最全
# 或 AccountAnalyzer(daily_assets={date: nav, ...})       # 净值模式，仅资产类指标

def add_header(nb):
    # ★ 只放策略自述（表达式 / 闸门 / 费率 / 样本区间）
    #   不要在 header 重复 KPI ——「指标分析」段已自动生成全部指标
    nb.markdown("## 策略自述\n- 表达式: `ts_roc(CLOSE,20)`\n- 闸门: v34 · 费率: 万3+千1")

def add_footer(nb):
    with nb.section("归因分析"):
        nb.markdown("...")

analyzer.to_notebook("XX 策略回测", header=add_header, footer=add_footer, base_dir=OUTPUT_DIR)
```

> 自动结构（3 个 section + 5 条布局规则）与基准注入效果详见 **skill `ft2-backtest` §5.3 / §5.4**。
> `notebook/AI.md` 的「典型报告层次参考」是**通用示例**，不是回测报告规范。

### 模板 B — 因子 / 特征分析报告

```
一、核心指标          metrics: IC均值 / IC标准差 / IR / IC>0占比
二、IC 表现            chart bar: IC 序列 | chart heatmap: 月度 IC
三、分组收益           table: 分组收益（freeze left:1 + heatmap column）
四、明细（collapsed）  全量数据表
```

> **可选第五节「稳健性」**：WF 分段对比 table + 跨期一致性 chart，按需手搭（模板未实现）。

**首屏 metrics 必放**：IC 均值、IR、IC>0 占比、样本区间。

### 模板 C — 探索实验报告（多轮 Δ 对比）

```
一、本轮总览           metrics: 冠军 / 最佳IC / SR / MDD
二、与上一轮对比        table: Δ 对比表（本轮 / 上一轮 / Δ / 证据）★ 强制
三、分方向结果         每个探索方向一个二级 section（含图表）
四、归因与负面结论      markdown: 哪些特征贡献、哪些过拟合、哪些被证伪
五、下一步假设          markdown: H_{n+1} 清单（P0/P1/P2）
六、原始输出（collapsed） 表格/日志
```

**「分方向结果」是本场景特有的写法**（循环 + 二级 section，不在 py 模板里，按需照抄）：

```python
with nb.section("三、分方向结果"):
    for d in directions:                      # 每个方向一个二级 section
        with nb.section(d['title']):
            if d.get('note_md'):
                nb.markdown(d['note_md'])
            nb.chart(d['chart_type'], d['data'],
                     title=d.get('chart_title', d['title']),
                     height=d.get('height', '300px'))
```

> ★ 探索类报告的灵魂是**第二章 Δ 对比表**：必须引用上一轮的具体数字，不许"感觉变好了"。
> 负面结论（被证伪的方向）单独成章，价值等同正面结论。

**章节通用原则**：

| 原则 | 说明 |
|---|---|
| 一级 section 4~6 个 | 太少拥挤，太多琐碎 |
| 嵌套深度 ≤ 2 | 更深影响可读性 |
| section 内 cell 加 `title` | 作为 h3 小标题 |
| 长列表 `collapsed=True` | 交易明细、原始日志 |
| 中文序号 | 用户习惯用「一、二、三」做一级标题 |

---

## 五、图表索引（数据 → 图表决策表）

| 数据 | 图表 | 推荐 height / 参数 |
|---|---|---|
| 净值 / 资产曲线 | `line` 或 `perf` | 300~400px，`series_opts={'is_smooth':True}` |
| 回撤序列 | `area` | 200~300px |
| 月度 / 年度收益 | `bar` | 150~200px |
| IC / 因子值序列 | `bar` | 200px |
| 收益矩阵（年×月） | `heatmap` | 300px |
| 因子暴露 / 相关矩阵 | `heatmap` | 300px，`axis:'table'` 配色 |
| 两变量关系（波动 vs 收益） | `scatter` | 350px，DataFrame 3~4 列自动映射 |
| 仓位占比 / 构成 | `pie` | 300px |
| K 线 + 信号 | `kline` | 300px |
| 净值 + 仓位 + 信号（同时间轴） | `chartg` 组合 | 300+150+100 |

**chart vs chartg**：独立图表用 `chart()`（各自标题/轴）；共享时间轴纵向堆叠用 `chartg()`。

---

## 六、渲染规则（section 自动聚合，v2.3.0 核心机制）

**v2.3.0 起，AI 不写 `with nb.section()` 也不会浮空** —— 顶层裸 cell 自动聚合为**隐式卡片**（无标题、不进 TOC、有卡片边框内边距）。但仍有代价：**无小节标题、无折叠交互、无 TOC 导航锚点**。

| 场景 | 行为 |
|---|---|
| `with nb.section()` 内 | 正常嵌入该 section（有标题栏/折叠/TOC） |
| 顶层 + 带 `title` 的 cell（如 `nb.table(data, title='xx')`） | 自成单元素 section |
| 顶层 + 无 title 裸 cell（markdown/text/table/metrics/chart 等） | **自动聚合进隐式卡片** |
| `nb.divider()` | 分段点，结束当前隐式卡片，后续裸 cell 开启新卡片 |
| `nb.html()` | **双重形态**：with 内嵌入 section；section 外顶层裸、不参与聚合 |
| 显式 `with nb.section()` 产物 | 直接挂顶层，绝不被收进隐式卡片 |

**自动切分时机**：`divider()` / 带 `title` 的 cell / 显式 section / `export_html()` / `to_dict()` / `to_json()`。

> ⭐ **推荐始终显式写 `with nb.section()`** —— 才有标题栏、折叠交互、TOC 导航锚点。
> 隐式卡片仅作为 AI 生成时的兜底保障，不应作为最终报告的排版选择。

---

## 七、常见坑（Top 10）

| # | 坑 | 正确做法 |
|:-:|---|---|
| 1 | 图表键写成 `'x'` | 必须是 **`'xAxis'`** |
| 2 | 输出文件跑到 cwd | 预设 `nb.base_dir = OUTPUT_DIR` |
| 3 | 图表空白 / JSON.parse 报错 | 数据含 NaN/Inf → 转 `None`（`[None if np.isnan(v) else v ...]`）。框架虽有 `_clean_nan` 兜底，但 series 内建议主动清洗 |
| 4 | perf 图收益算错 | `perf` 传**原始资产值**（1.0→1.15），不是收益率 |
| 5 | 表格看不清 | 列数 ≥6 用 `freeze`；数值列 ≥3 用 `heatmap` |
| 6 | 随意改热力表配色 | **默认不传 `colors`**，沿用组件默认蓝→白→红；只有用户明确要求时才覆盖（A 股涨跌色是可选，不是默认） |
| 7 | chartg 没合并 | 补 `nb.divider()` 或退出 section / export 触发 |
| 8 | `min` / `type` 参数报错 | pyecharts 避关键字用下划线：`min_` / `max_` / `type_` / `range_start` |
| 9 | `max_drawdown()` 格式化报 TypeError | 返回**三元组** `(-dd, peak_date, trough_date)`，非纯浮点。正确写法：`mdd = analyzer.max_drawdown(); mdd[0] if mdd else None`（仅 account 层指标此例外） |
| 10 | 报 `OpenBLAS error: Memory allocation still failed`，脚本静默退出 | 线程数受限环境（沙箱/容器）专有。加前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python xxx.py` 即可 |

---

## 八、内容撰写习惯（结构之外的另一半）

结构对了只是一半，另一半是内容。三条通用经验：

| 习惯 | 做法 | 为什么 |
|---|---|---|
| **解读先于图表** | 每个 section 开头先用 `nb.markdown()` 讲清"这张图在证明什么"，再放图 | 报告是给自己复盘的，**解读比图表本身重要** |
| **标题带关键数字** | `title=f"{name}（IC={ic:+.3f}）"`、`title="A vs B（Δ=+0.155）"` | 扫一眼就能定位到要看的那张，不用点进去 |
| **产物分目录** | 报告放 `output/`、中间数据放 `cache/` | 重跑不误删，互不污染 |

> 同理适用于探索记录：一页报告要能回答「**这轮比上轮好在哪、为什么**」，而不只是罗列数字。

---

## 参考（路径相对 ft2 仓库根）

- 完整 API 与 JSON-LD 结构：`notebook/AI.md`（官方 AI 指南）
- 源码：`notebook/notebook.py`（Notebook 主类）、`notebook/cell.py`（Cell 构建）
- 可跑模板：`skills/ft-notebook/references/template_report.py`
