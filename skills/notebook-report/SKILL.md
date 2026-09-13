---
name: notebook-report
description: 用 ft2/notebook v2.3 生成交互式 HTML 报告。当用户要求"生成报告""出个 HTML 报告""可视化结果""导出报告""notebook 报告""把结果做成网页"，或跑完量化回测/因子分析/特征探索后需要产出可视化交付物时使用。覆盖 table/metrics/chart/chartg/section 全部 API、数据格式、章节模板、图表选型索引。
agent_created: true
---

# notebook-report — ft2 HTML 报告生成

ft2 `notebook` 模块（v2.3.0）的调用规范。基于 Jinja2 + Vue3 + ECharts + ft-table，把 Python 数据结构转为单文件交互式 HTML。

**适用报告类型**：回测报告、因子/特征分析、探索实验对比、数据普查结果。

---

## 一、最小可跑骨架

```python
import sys, os
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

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
| `nb.pyecharts(chart, title=None, height='400px')` | pyecharts 原生对象（高级需求） | — |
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

> ⚠️ **A 股配色**：收益类涨跌数据用 `colors: ['#4caf50', '#fff', '#f44336']`（**绿→白→红，跌绿涨红**）。
> ft2 官方 `AI.md` 把 `['#2196f3','#fff','#f44336']` 标注为"A 股风格"，实际不符合红涨绿跌惯例，不要照抄。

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
nb.chart('line', data, title='净值曲线', height='300px',
         series_opts={'is_smooth': True},        # 系列级：平滑、symbol_size
         yaxis_opts={'min_': 0.9},               # 注意 min_ 下划线（避 Python 关键字）
         datazoom_opts=[{'type_':'slider'}])
```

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

## 四、章节模板（三套，按报告类型选）

### 模板 A — 因子 / 特征分析报告

```
一、核心指标          metrics: IC均值 / IC标准差 / IR / IC>0占比
二、IC 表现            chart bar: IC 序列 | chart heatmap: 月度 IC
三、分组收益           table: 分组收益（freeze left:1 + heatmap column）
四、稳健性             WF 分段对比 table | 跨期一致性 chart
五、明细（collapsed）  全量数据表
```

**首屏 metrics 必放**：IC 均值、IR、IC>0 占比、样本区间。

### 模板 B — 回测报告

```
一、核心指标          metrics: 总收益 / 年化 / 夏普 / 最大回撤 / 卡玛
二、收益分析          chart perf: 业绩全景（传原始资产值）| chart bar: 月度收益
三、风险分析          metrics: 风险指标 | chart area: 回撤序列
                      └ 二级 section: VaR / 波动率
四、交易分析          metrics: 交易统计 | chart bar: 盈亏分布
五、交易明细（collapsed=True）  table: 全部成交（page size:20）
```

**首屏 metrics 必放**：年化、夏普、最大回撤、卡玛。

### 模板 C — 探索实验报告（多轮 Δ 对比，AI_tez 场景）

```
一、本轮总览           metrics: 冠军 / 最佳IC / SR / MDD
二、与上一轮对比        table: Δ 对比表（本轮 / 上一轮 / Δ / 证据）★ 强制
三、分方向结果         每个探索方向一个二级 section（含图表）
四、归因与负面结论      markdown: 哪些特征贡献、哪些过拟合、哪些被证伪
五、下一步假设          markdown: H_{n+1} 清单（P0/P1/P2）
六、原始输出（collapsed） 表格/日志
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

## 六、渲染规则（section 自动聚合）

v2.3.0 起，不写 `with nb.section()` 时顶层裸 cell 自动聚合为**隐式卡片**（无标题、不进 TOC），避免视觉浮空。

| 场景 | 行为 |
|---|---|
| `with nb.section()` 内 | 正常嵌入该 section |
| 顶层 + 带 `title` 的 cell | 自成单元素 section |
| 顶层 + 无 title 裸 cell | 自动聚合进隐式卡片 |
| `nb.divider()` | 分段点，结束当前卡片 |
| `nb.html()` | **双重形态**：section 内嵌入；section 外顶层裸、不参与聚合 |
| 显式 section 产物 | 直接挂顶层，不会被收进隐式卡片 |

自动切分时机：`divider()` / 带 title 的 cell / 显式 section / `export_html()`。

**仍然推荐显式写 `with nb.section()`** —— 才有标题栏、折叠交互、TOC 导航锚点。

---

## 七、常见坑（Top 8）

| # | 坑 | 正确做法 |
|:-:|---|---|
| 1 | 图表键写成 `'x'` | 必须是 **`'xAxis'`** |
| 2 | 输出文件跑到 cwd | 预设 `nb.base_dir = OUTPUT_DIR` |
| 3 | 图表空白 / JSON.parse 报错 | 数据含 NaN/Inf → 转 `None`（`[None if np.isnan(v) else v ...]`）。框架虽有 `_clean_nan` 兜底，但 series 内建议主动清洗 |
| 4 | perf 图收益算错 | `perf` 传**原始资产值**（1.0→1.15），不是收益率 |
| 5 | 表格看不清 | 列数 ≥6 用 `freeze`；数值列 ≥3 用 `heatmap` |
| 6 | 热力图配色反了 | A 股红涨绿跌：`['#4caf50','#fff','#f44336']` |
| 7 | chartg 没合并 | 补 `nb.divider()` 或退出 section / export 触发 |
| 8 | `min` / `type` 参数报错 | pyecharts 避关键字用下划线：`min_` / `max_` / `type_` / `range_start` |
| 9 | 报 `OpenBLAS error: Memory allocation still failed`，脚本静默退出 | 线程数受限环境（沙箱/容器）专有。加前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python xxx.py` 即可 |

---

## 八、AI_tez 项目约定（用户量化探索场景）

在 `D:\01-Doc\Quant\AI_tez` 下生成报告时的既有惯例：

```python
sys.path.insert(0, r'D:\01-Doc\Quant\AI_tez')   # shared 包
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from shared import load_data, DescriptiveFitness, FactorExpression
from notebook import Notebook

nb = Notebook("区分度与衰减 — 数学逻辑可视化")
nb.base_dir = OUTPUT_DIR        # 各 exp 目录下的 output/
```

- **章节用中文序号**：`with nb.section("一、区分度是什么")`
- **markdown 承载解读**：每个 section 开头先用 `nb.markdown()` 讲清"这张图在证明什么"，再放图——用户的报告是给自己复盘看的，解读比图表本身重要
- **图表标题带关键数字**：`title=f"{name}（d={d:+.3f}）【自指列】"`，扫一眼就能定位
- **输出目录**：`expN/output/`，与 `cache/` 分开

---

## 参考

- 完整 API 与 JSON-LD 结构：`D:\01-Doc\Quant\ft2\notebook\AI.md`（官方 v2.3.0 AI 指南，795 行）
- 源码：`D:\01-Doc\Quant\ft2\notebook\notebook.py`（Notebook 主类）、`cell.py`（Cell 构建）
- 真实用例：`D:\01-Doc\Quant\AI_tez\exp1\visual-区分度逻辑.py`、`visual-特征可视化.py`
