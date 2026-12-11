---
name: ft-notebook
description: ft-notebook —— 用 ft2/notebook 生成交互式 HTML 报告。当用户要求"生成报告""出个 HTML 报告""可视化结果""导出报告""notebook 报告""把结果做成网页"，或跑完量化回测/因子分析/特征探索后需要产出可视化交付物时使用。覆盖回测报告与探索报告两个场景、版面硬下限、table/metrics/chart/chartg/section API、图表选型与自检。
agent_created: true
---

# ft-notebook — HTML 报告生成（工作流 + 版面验收）

ft2 `notebook` 模块的**使用工作流**。规则权威在 `notebook/AI.md`（约 860 行），本技能只负责：
**判定场景 → 指读哪几节 → 定版面下限 → 自检**。

> **裁决顺序：源码 > `notebook/AI.md` > 本技能。**
> 本技能里的 API 表是索引式速查；与 AI.md 冲突时以 AI.md 为准，并回修本技能。

---

## 0. 先判定场景（两选一，规则不同）

| 场景 | 判定 | 做法 | 版面要求 |
|---|---|---|---|
| **A 回测报告** | 数据来自 `AccountAnalyzer` / full 回测 | **必须** `analyzer.to_notebook()`，禁止手搭章节 | 框架已定结构，本技能只给扩展点与验收 |
| **B 探索报告** | 数据来自实验、统计、因子、对比、扫描 | 手搭 `Notebook` | 适用 §3 的**版面硬下限** |

判定口诀：**有 `analyzer` 走 A；有结论要讲清走 B。**
A 里手搭章节 = 缺项 + 口径不一致（交易记录、超额指标都会漏）；B 里套 A 的模板 = 没有内容层次。

---

## 1. 动手前必读（规则在 AI.md，不在这里）

写任何代码前，先读 `notebook/AI.md` 的这些小节（按任务挑，不必全文）：

| 要做的事 | 读 AI.md 哪节 |
|---|---|
| 表格 / 指标卡 / 图表数据格式 | 「数据格式规范」§1 表格、§2 指标卡、§3 图表（含 DataFrame 自动转换） |
| 多图共享时间轴 | §4 Grid（`chartg`） |
| pyecharts 原生对象 / K 线叠加 | §5 pyecharts 原生（overlap 组合、散点数据形态） |
| 章节 / 折叠 / 嵌套 | §6 章节容器 |
| 裸 cell 为什么自动成卡片 | 「自动聚合」 |
| 输出路径 / NaN / 参数名 | 「注意事项」 |

> 冲突时：**源码 > AI.md > 本技能**。AI.md 本身也可能滞后（见 README「AI.md 与技能的分工」）。

---

## 2. 四步工作流（不要直接从代码开始）

1. **读规则**：按 §1 读对应小节，确认数据格式与参数名。
2. **写版面大纲**（纸上 5 行，先于代码）：
   ```
   一、结论速览        metrics(3-5 个 KPI) + markdown 一句话结论
   二、核心证据        chart（时序/分布） + markdown 解读
   三、明细/对比        table（freeze + heatmap） + markdown 判读
   四、限制与下一步     markdown
   ```
3. **编码**：按大纲逐节实现；每节先写解读，再放图/表。
4. **自检**：过 §9 清单；能跑脚本时跑 `check_report.py`。

**为什么先写大纲**：报告的问题是"缺一层"而不是"少一个 API"。大纲能提前暴露"只有表没有图""没有首屏 KPI""6 个章节太碎"。

---

## 3. 版面标准

### 3.1 探索报告（B）硬下限

| 项 | 下限 | 说明 |
|---|---|---|
| 首屏 KPI | **3–5 个 `metrics`** | 放在第一个 section，回答"这轮结论是什么" |
| 图表 | **至少 1 张** | 数据是时序 / 分布 / 对比类时必须有；纯文本结论可无 |
| 数值表 | 列 ≥3 → `heatmap`；列 ≥6 → `freeze` | 热力默认 `axis:'column'`；**不传 `colors`** |
| 解读 | **有图的 section：图前必须有 `markdown`** | 先讲"这张图证明什么"；纯表格节由标题/列名说清即可 |
| 一级 section | **4–6 个** | 太少拥挤，太多琐碎 |
| 长表 | `collapsed=True` | 明细、原始日志、全量数据 |
| 多轮探索 | **Δ 对比表强制** | 引用上一轮具体数字，不许"感觉变好了" |

**豁免**：口径核对 / 数据体检类短报告（≤3 张表、无时序数据）允许纯表格；但首屏仍建议 2–3 个结论 KPI。

### 3.2 回测报告（A）不做版面下限

- 章节由 `AccountAnalyzer.to_notebook()` 生成（基础信息 → 指标对比 → perf 图 → 交易记录）。
- 本技能只允许两处扩展：
  - `header`：**只写策略自述**（表达式 / 闸门 / 费率 / 样本区间），**不要重复 KPI**；
  - `footer`：归因、分段表现、补充图。
- 需要额外图表时放 `footer` 的 `with nb.section(...)` 里，不要另起一套指标表。

### 3.3 内容习惯（结构之外的另一半）

| 习惯 | 做法 | 为什么 |
|---|---|---|
| 解读先于图表 | 每节开头 `nb.markdown()` 讲清"在证明什么" | 报告是给自己复盘的，解读比图本身重要 |
| 标题带关键数字 | `title=f"{name}（IC={ic:+.3f}）"` | 扫一眼能定位要看的那张 |
| 产物分目录 | 报告进 `output/`，中间数据进 `cache/` | 重跑不误删 |
| 负面结论单独成章 | 被证伪的方向与正面结论同权 | 价值等同正面结论 |

---

## 4. API 速查（索引式；**以 `notebook/AI.md` 为准**）

| 方法 | 用途 | 关键参数 |
|---|---|---|
| `nb.section(title, collapsed=None)` | 章节容器（`with` 用） | `None`=不可折叠 / `True`=默认折叠 / `False`=可折叠默认展开 |
| `nb.markdown(text)` | **推荐文本方式**（`##`、加粗、列表、代码块） | — |
| `nb.metrics(data, title=None, columns=4)` | 指标卡片 | `List[Dict]` 或 `Dict`；支持 `color` |
| `nb.table(data, columns=None, title=None, **opts)` | 表格 | `freeze` / `page` / `heatmap` |
| `nb.chart(type, data, title=None, height='400px', **kw)` | 图表 | line/area/bar/scatter/kline/pie/heatmap/perf |
| `nb.chartg(type, data, height=200, **kw)` | Grid 累加（共享 X 轴堆叠） | 触发合并：`divider()` / 退出 section / export |
| `nb.pyecharts(chart, title=None, height='400px', width='100%')` | pyecharts 原生对象 | overlap 支持 K 线+线/散点、线+柱/散点 |
| `nb.text(text, color=None)` | 单行文本 | red/green/blue/gray… |
| `nb.divider()` | 分隔线（隐式卡片分段点） | — |
| `nb.code(code, language='python', output=None)` | 代码块 | — |
| `nb.html(html)` | 原始 HTML | section 内嵌入；section 外顶层裸、不参与聚合 |
| `nb.export_html(name=None, base_dir=None, local_static=False)` | 导出 | 路径优先级 `base_dir` > `nb.base_dir` > `cwd` |
| `nb.auto_section` | 自动聚合开关 | 默认 `True`；`False` 回退旧平铺 |

**返回约定**：所有 **cell 方法**返回 `self`；`nb.section()` 返回 `SectionContext`（供 `with`），`export_html()` 返回路径字符串。

**图表数据**：统一 `{'xAxis': [...], 'series': [{'name': ..., 'data': [...]}]}`。
键名是 **`xAxis`**（大驼峰），写 `'x'` 会静默失败。

**热力表默认配色（用户已确认）**：

```python
nb.table(df, heatmap={'start': 2, 'end': -1, 'axis': 'column'})   # 不传 colors
```

- 默认沿用 `ft-table` 的 `['#2196f3', '#fff', '#f44336']`（蓝→白→红）。
- **只有用户明确要求**时才传 `colors`；A 股涨跌色 `['#4caf50','#fff','#f44336']` 是可选，不是默认。
- 图表同理：**不主动写死 `series` 颜色**，默认走 Notebook 的 `warmToCool` 调色板。

---

## 5. 场景模板

### 模板 A — 回测报告（★ 不要手搭章节）

```python
from core.analyzer import AccountAnalyzer

analyzer = AccountAnalyzer(account=engine.account)          # full 回测
# 或 AccountAnalyzer(daily_assets={date: nav, ...})         # 净值模式

def add_header(nb):
    nb.markdown("## 策略自述\n- 表达式: `ts_roc(CLOSE,20)`\n- 闸门: v34 · 费率: 万3+千1")

def add_footer(nb):
    with nb.section("归因分析"):
        nb.markdown("...")

analyzer.to_notebook("XX 策略回测", header=add_header, footer=add_footer, base_dir=OUTPUT_DIR)
```

自动结构、基准注入、交易记录列数见 skill `ft2-backtest` §6。

### 模板 B — 因子 / 特征分析

```
一、核心指标          metrics: IC均值 / IR / IC>0占比 / 样本区间
二、IC 表现            chart bar: IC 序列 | chart heatmap: 月度 IC
三、分组收益           table: freeze left:1 + heatmap column
四、明细（collapsed）  全量数据表
```

### 模板 C — 探索实验（多轮 Δ 对比）

```
一、本轮总览           metrics: 冠军 / 最佳IC / SR / MDD
二、与上一轮对比        table: 本轮 / 上一轮 / Δ / 证据   ★ 强制
三、分方向结果          每个方向一个二级 section（含图表）
四、归因与负面结论      markdown: 哪些被证伪
五、下一步假设          markdown: P0/P1/P2
六、原始输出（collapsed）
```

「分方向结果」的循环写法（C 场景特有，不固化进模板代码）：

```python
with nb.section("三、分方向结果"):
    for d in directions:
        with nb.section(d['title']):
            if d.get('note_md'):
                nb.markdown(d['note_md'])
            nb.chart(d['chart_type'], d['data'], title=d.get('chart_title', d['title']),
                     height=d.get('height', '300px'))
```

---

## 6. 图表索引（数据 → 图表）

| 数据 | 图表 | 推荐 height / 参数 |
|---|---|---|
| 净值 / 资产曲线 | `line` 或 `perf` | 300–400px，`series_opts={'is_smooth': True}` |
| 回撤序列 | `area` | 200–300px |
| 月度 / 年度收益 | `bar` | 150–200px |
| IC / 因子值序列 | `bar` | 200px |
| 收益矩阵（年×月） | `heatmap` | 300px |
| 因子暴露 / 相关矩阵 | `heatmap` | 300px，`axis:'table'` |
| 两变量关系 | `scatter` | 350px（DataFrame 3–4 列自动映射） |
| 仓位占比 | `pie` | 300px |
| K 线 + 信号 | `kline` 或 `pyecharts` overlap | 300px |
| 净值 + 仓位 + 信号 | `chartg` | 300+150+100 |

**chart vs chartg**：独立图表用 `chart()`；共享时间轴纵向堆叠用 `chartg()`。
**perf 图**：传**原始资产值**（1.0→1.15），不是收益率。

---

## 7. 渲染规则（v2.3 起自动聚合）

| 写法 | 结果 |
|---|---|
| `with nb.section()` 内 | 正常嵌入（标题栏 / 折叠 / TOC） |
| 顶层 + 带 `title` 的 cell | 自成单元素 section |
| 顶层 + 无 title 裸 cell | 自动聚合为隐式卡片（无标题、不进 TOC） |
| `nb.divider()` | 隐式卡片分段点 |
| `nb.html()` | section 内嵌入；section 外不参与聚合 |

> **仍推荐显式 `with nb.section()`**：只有它给标题栏、折叠与 TOC 锚点。隐式卡片是兜底，不是排版选择。

---

## 8. 常见坑（Top 12）

| # | 坑 | 正确做法 |
|:-:|---|---|
| 1 | 图表键名写 `'x'` | 必须 `'xAxis'` |
| 2 | 输出跑到 cwd | 设 `nb.base_dir = OUTPUT_DIR` 或 `export_html(base_dir=...)` |
| 3 | 图表空白 / JSON.parse 报错 | 数据含 NaN/Inf → 转 `None`；`export_html` 会清洗，但 `to_dict()` **不**清洗 |
| 4 | perf 图收益算错 | perf 传原始资产值，不是收益率 |
| 5 | 表格看不清 | 列 ≥6 用 `freeze`；数值列 ≥3 用 `heatmap` |
| 6 | 随意改热力表配色 | 默认不传 `colors`；只有用户明确要求才覆盖 |
| 7 | chartg 没合并 | 补 `nb.divider()` / 退出 section / export |
| 8 | `min` / `type` 参数报错 | 避关键字用下划线：`min_` / `max_` / `type_` / `range_start` |
| 9 | `max_drawdown()` 格式化报 TypeError | 返回三元组 `(-dd, peak, trough)`；取 `mdd[0]` |
| 10 | OpenBLAS 内存分配失败、静默退出 | 前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` |
| 11 | **回测报告手搭章节** | 走 `AccountAnalyzer.to_notebook()`；只加 header/footer |
| 12 | 一堆表格但无首屏 KPI / 无图 | 按 §3.1 补 metrics + 至少 1 图；短报告才可豁免 |

---

## 9. 自检清单（交付前逐项过）

- [ ] 场景判定正确：A 走 `analyzer.to_notebook()`，B 手搭且有大纲
- [ ] 已读 `notebook/AI.md` 对应小节（数据格式 / Grid / section）
- [ ] B：首屏 3–5 个 KPI `metrics`
- [ ] B：时序/分布/对比数据至少有 1 张图
- [ ] B：数值表列 ≥3 有 `heatmap`，列 ≥6 有 `freeze`
- [ ] 有图的 section，图前有 `markdown` 解读
- [ ] 一级 section 4–6 个；长表 `collapsed=True`
- [ ] 未主动覆盖热力默认配色 / series 颜色
- [ ] `nb.base_dir` 或 `export_html(base_dir=...)` 已设置
- [ ] 运行质检：

```bash
python skills/ft-notebook/references/check_report.py output/报告.html
# 默认 --scenario auto：自动识别回测报告（指标分析/收益走势图/交易记录）并跳过对应规则
# 也可显式 --scenario explore|backtest；退出码 0 = 无 ERROR；WARN 需逐条判断是否接受
```

---

## 参考（路径相对 ft2 仓库根）

- **规则权威**：`notebook/AI.md`
- 源码：`notebook/notebook.py`、`notebook/cell.py`、`template/js/notebook3D.js`
- 冒烟探针：`skills/ft-notebook/references/template_report.py`（验证 API 可跑，**不是排版骨架**）
- 版面质检：`skills/ft-notebook/references/check_report.py`
- 回测报告结构：skill `ft2-backtest` §6
