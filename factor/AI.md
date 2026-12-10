# factor 模块 AI 助手指南

> **版本：v61 | 文档更新：2026-11-17**

## 项目定位

因子挖掘 + 因子轮动研究模块。评估硬件（求值/回测/适应度）与搜索算法（GP/MCTS）分层解耦。

## 版本说明

| 版本 | 状态 | 说明 |
|------|------|------|
| **v61** | **主线** | AST v4 原生纯评估硬件层，注入 utils/gp/v53 + utils/mcts/v3 主力栈，`from factor.v61 import ...` |
| v6 | 转维护（2026-10-21） | AST v3 后端纯评估硬件层，服务 `gp/v52b`（mcts/v2 已于 2026-10-21 删除，v6 不再有 MCTS 配套）；既有调用继续可用、缺陷可修、不再接收新功能 |
| v5 | 已删除（2026-10-21） | 随 ast v2 一并删除（提交 `0180260`）；原评估硬件 + GP/MCTS 搜索包装器不再可用 |
| v4 | 已归档（2026-08-25） | 与 v5 接口一致，功能已被 v5 全量覆盖 |
| v3 | 已归档（2026-08-25） | 自研 Parser + 23 原语，公式库已由 v5 完整版（191+alpha158）替代 |

## v61 核心架构

```
v3:  自研Parser → 23原语 → FactorFacEngine (ft2.core) → FactorExpression
     问题: 语法自定义(add/sub/mul), 原语少, Parser维护成本高

v4:  signals.v4 AST DSL → 72原语实时计算 → ft2.core Engine回测 → FactorExpression
     优势: 原生Python语法, 原语3倍, 回测引擎统一, 探索灵活

v5:  signals.v4 AST DSL → 72原语 → ft2.core Engine → GP/MCTS 包装层（已冻结）
     局限: 评估硬件与搜索包装器耦合, 搜索算法演进受 factor 层牵制

v6:  纯评估硬件层 → 注入 utils/gp/v52b（四/五契约）  [转维护；原 gp/v51 + mcts/v2 已删除]
     优势: 评估与搜索彻底解耦, 引擎零 factor 依赖, 一对多注入

v61: 纯评估硬件层（AST v4 原生）→ 注入 utils/gp/v53 + utils/mcts/v3（主力栈）
     变化: evaluator 收 v4 IR Node（零转换, 与 gp/v53 Individual.tree 同型）
           表达式门面以 v4 Expression 为内核（**组合**非继承）, 回测/适应度硬件零 AST 依赖故原样平移
     动机: v6 的 ast v3 后端已转维护, 且 v51/mcts-v2 均已非主力 ⇒ 主力栈配套层缺失
```

> **为什么叫 v61（次版本）而不是 v7**：按版本号语义（表示换代 ⇒ 主版本号；
> 能力/口径演进 ⇒ 次版本号）。v6 → v61 对 factor 层而言只是**求值后端换代**
> （ast v3 → ast v4），factor 层对外契约（evaluator→面板 / fitness→float /
> FacEngine 三模式）完全未变，故走次版本；v6 转维护保留（服务 gp/v52b）。

## 架构总览

```
        面板数据 Dict[str, ndarray(T,N)]
                      │
                      ▼
            factor/v61/hardware.py
            make_evaluator(data)
            evaluator(tree: v4 IR) → 面板(T,N)
                      │
      ┌───────────────┼───────────────┐
      ▼               ▼               ▼
factor/v61/      factor/v61/      factor/v61/
expression.py   fitness.py      engine.py
FactorExpression IndustryFitness FacEngine
(组合 v4 Expression) compute(面板)  fast/full/vector
                  │               │
      ┌───────────┴───────┐       │
      ▼                   ▼       │
契约3 两段式分离        │       │
evaluator + fitness     │       │
      │                 │       │
   ┌──┴──────────────┐  │       │
   ▼                 ▼  ▼       ▼
utils/gp/v53/  utils/mcts/v3/  │
GPEngineV53    MCTSEngineV3    │
   └──────────┬──────────┘      │
              └────── 共享评估硬件 ─┘
```

> **一对多注入**：gp/v53 与 mcts/v3 的 evaluator 口径完全一致
> （`tree: v4 IR Node → 面板`），故 **同一个 evaluator 可同时注入两者**
> ——v6 当年的设计目标在主力栈上成立（已端到端验证：gp/v53 best 0.868、
> mcts/v3 best 1.578，合成 31 行业面板）。

## 目录结构

```
factor/
├── v61/                    # 主线 ← AST v4 原生纯评估硬件层（唯一演进版本）
│   ├── __init__.py         # 统一导出
│   ├── engine.py           # FacEngine (fast/full/vector 三模式, ft2.core 驱动)
│   ├── expression.py       # FactorExpression (组合 v4 Expression 门面, 面板求值)
│   ├── fitness.py          # IndustryFitness + FitnessCalculator (面板→分数)
│   ├── hardware.py         # make_evaluator (收 v4 IR Node, 评估硬件组装工厂)
│   ├── regression_test.py  # 入库回归 (19 项, 合成数据自包含；2026-11-16 实测；本次 +1)
│   └── formulas/           # 公式库 (ALPHA101/191/158/BASIC/INDUSTRY)
├── v6/                     # 转维护 (AST v3 后端, 服务 gp/v52b + mcts/v2)
│   ├── __init__.py         # 统一导出
│   ├── engine.py           # FacEngine (fast/full/vector 三模式, ft2.core 驱动)
│   ├── expression.py       # FactorExpression (AST v3 求值；v3 无 from_tree 类方法)
│   ├── fitness.py          # IndustryFitness + FitnessCalculator (面板→分数)
│   └── hardware.py         # make_evaluator (v3 路径) + make_evaluator_ir (v4 路径)
├── v5/                     # 冻结 (评估硬件 + GP/MCTS 搜索包装器)
│   ├── __init__.py         # 统一导出
│   ├── base.py             # FactorLibrary + FactorMetadata
│   ├── engine.py           # FacEngine (fast/full/vector 三模式, ft2.core 驱动)
│   ├── expression.py       # FactorExpression (基于 signals.v4 AST DSL)
│   ├── gp_engine.py        # GP 包装层（v5 已删除；现行核心在 utils/gp/v53）
│   ├── mcts_engine.py      # MCTS 包装层 (核心在 utils/mcts/v1)
│   ├── validator.py        # IC/IR/Bootstrap 检验
│   ├── industry_fitness.py # 行业适应度 + FitnessCalculator 基类
│   ├── knowledge.py        # 因子知识树 (FactorKnowledgeBase)
│   ├── llm/                # LLM 因子生成器
│   ├── formulas/           # 公式库 (V5 语法)
│   └── discovered/         # GP 发现因子存档
├── [v4]                    # 已归档 2026-08-25 (git 历史)
└── [v3]                    # 已归档 2026-08-25 (git 历史)
```

---

## 核心 API (v61，主线)

v61 是纯评估硬件层（AST v4 原生），搜索算法在 `utils/gp/v53` / `utils/mcts/v3`。探索脚本自己组装 evaluator + fitness，一对多注入算法引擎。

```python
from factor.v61 import make_evaluator, IndustryFitness, FacEngine, FactorExpression

# 1. 求值硬件：make_evaluator(data) → evaluator(tree: v4 IR Node) → 面板(T,N)
evaluator = make_evaluator(data_dict)               # data 闭包，引擎零透传
evaluator_ranked = make_evaluator(data_dict, ranked=True)   # 截面排名面板

# 2. 适应度硬件：fitness.compute(面板) → float（两段式第二段）
#    默认口径显式写清：零费率 + rf=0.02（与历史裸构造一致，不代表含费部署口径）
fitness = IndustryFitness(
    future_returns=ret_df, returns=ret_df, top_n=3,
    fee_config=None, risk_free_rate=0.02,
)
#    含费实验需显式传 fee_config；每次 compute_report 的 meta 都记录这两个口径参数。

# 3. 回测硬件：FacEngine 三模式（与 v5/v6 接口一致）
analyzer = FacEngine.backtest(panel, assets, mode='fast', top_n=3, rebalance='W')

# 4. 注入搜索引擎（一对多，同一 evaluator 可喂两个引擎）
from utils.gp.v53 import GPEngineV53
gp = GPEngineV53(evaluator=evaluator, fitness=fitness, tree_config=..., ...)

from utils.mcts.v3 import MCTSEngineV3, ActionConfig, EngineConfig
mcts = MCTSEngineV3(evaluator=evaluator, fitness=fitness,
                    action_config=ActionConfig(...), config=EngineConfig(...))
```

> **[口径] 2026-11-16 显式化（默认值不变）**：`fee_config`（默认 `None` = 零费率）与
> `risk_free_rate`（默认 `0.02`）已升级为构造参数，**尾部追加、默认值 = 历史口径**，
> 故既有 `IndustryFitness(fr, ret, top_n=3)` 调用零影响、历史分数逐位不变。
>
> **为什么不直接改默认值**：改默认会让全部历史 SR 与既有结论作废（口径切换属破坏性变更，
> 按 `AGENTS.md`「核心模块改动兼容性闸门」须单独立项）。**接费用请显式传参，不要改默认**。
>
> **实测影响**（31 行业、K=2、5D、12 条真实 `INDUSTRY_ALPHA` 因子）：
>
> | 口径 | 分数均值 | 负分占比 |
> |---|---:|---:|
> | 零费率 + rf=0.02（默认/生产现状） | +0.251 | 0.17 |
> | 零费率 + rf=0 | +0.340 | 0.08 |
> | 含费 + rf=0.02 | +0.012 | **0.50** |
>
> ⇒ 接费后负分个体占比从 17% 升到 50%，这正是 `gp/v53` 与 `mcts/v3` 负分符号修复
> （2026-11-16）的必要性来源。`meta` 在**所有**返回路径（含 `valid=False`、IC 门控拒绝）
> 都写入这两个键，故报告不会只记成功样本。


> v61 只含 engine/expression/fitness/hardware 四模块 + formulas 副本 + 回归测试；
> 不含搜索包装器（gp_engine/mcts_engine 冻结在 v5）。详见 `factor/v61/__init__.py`。
> 表达式侧：`FactorExpression("cs_rank(ts_roc(CLOSE, 20))").evaluate(data)` → 面板；
> `evaluate_ranked(data)` → 0~1 排名面板；`variables/functions/node_count` 自省可用。
> （`complexity` / `from_tree` 两个 v2 时代兼容名已于 2026-10-21 删除，见 `v61/expression.py` 头注释。）

## 核心 API (v5 — 已删除 · 仅历史留档)

> ⚠ **本节所有 `from factor.v5 import ...` 都已不可用**：v5 于 2026-10-21 随 ast v2 删除，照抄必 `ModuleNotFoundError`。
> 现行写法看上方「核心 API (v61，主线)」+ `utils/gp/v53` / `utils/mcts/v3`。
> 本节保留只为接口对照与历史经验，**不是可用 API**。

### 0. 导入规范

```python
# [已删除] from factor.v5 import FactorExpression, FacEngine, FactorLibrary, GPEngine

# 表达式 → 因子面板 → 回测 → 报告 (一站式)
expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
panel = expr.evaluate_ranked(data_dict)      # 因子排名面板
result = FacEngine.backtest(panel, assets, mode='fast', top_n=3, rebalance='W')
# result.sharpe_ratio(), result.annualized_return(), result.max_drawdown()

# full 模式: 验证 + 报告
analyzer = FacEngine.backtest(panel, assets, mode='full', top_n=3,
                               rebalance='W', bench_label='399317.SZ')
analyzer.to_notebook("因子轮动回测")
```

### 1. FactorExpression — 因子表达式

```python
# [已删除] from factor.v5 import FactorExpression

# 字符串 → 因子值面板
expr = FactorExpression("cs_rank(ts_roc(CLOSE, 20))")
panel = expr.evaluate(data_dict)         # → ndarray(T, N)
ranked = expr.evaluate_ranked(data_dict) # → 截面排名 0~1

# 表达式自省（v61 用 node_count；下方 complexity 是 v5 旧名，已删除）
expr.variables    # ['CLOSE']
expr.functions    # ['cs_rank', 'ts_roc']
expr.complexity   # 旧名，v5 已删除；v61 用 expr.node_count
```

**表达式语法与 signals.v4 完全一致** (72 原语，详见 signals/AI.md)：
- 数据源: `CLOSE OPEN HIGH LOW VOLUME AMOUNT`
- 时序: `ts_mean ts_std ts_rank ts_roc ts_zscore ts_delay ts_delta ...`
- 截面: `cs_rank cs_zscore cs_scale cs_winsorize ...`
- 特征: `rsi atr macd ema tsf kama ...`
- 数学: `abs log sqrt sign exp tanh sigmoid ...`
- Python 原生: `+ - * / > < and or not a if cond else b`

### 2. FacEngine — 因子轮动回测

```python
# [已删除] from factor.v5 import FacEngine

# fast 模式: 搜索 (~400ms/次, 1566天5品种)
analyzer = FacEngine.backtest(panel, assets, mode='fast', top_n=3, rebalance='W')
# → AccountAnalyzer

# full 模式: 验证 + 报告 — 完整快照+交易记录
analyzer = FacEngine.backtest(panel, assets, mode='full', top_n=3,
                               rebalance='W', bench_label='399317.SZ',
                               buffer=2)                        # 缓冲区
analyzer.to_notebook("因子轮动")

# vector 模式: 纯矩阵向量化 (~50-100x 快于 full)
analyzer = FacEngine.backtest(panel, assets, mode='vector', top_n=3, rebalance='W')
```

**FacEngine.backtest() 参数说明：**

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `panel` | 因子排名面板, DataFrame(index=日期, columns=品种) | — |
| `assets` | `{品种代码: OHLCV DataFrame}` | — |
| `returns` | 日收益率 DataFrame (自动合成 OHLCV，二选一) | None |
| `top_n` | 持仓品种数 | 3 |
| `rebalance` | 调仓频率 'D'/'W'/'M'/'ME'/'5D' | 'W' |
| `mode` | 'fast'/'full'/'vector' | 'fast' |
| `initial_capital` | 初始资金 | 1_000_000 |
| `start_date` | 回测起始日 | None=数据首位 |
| `bench_label` | full 模式基准标签 | None |
| `buffer` | 排名缓冲数 | 0 |
| `fee_config` | 费率配置 dict | None |

> fast/full/vector 均返回 AccountAnalyzer，接口一致。vector 模式为纯矩阵运算，不生成 TradeRecord。

### 3. GP 因子引擎 (v5)

```python
# [已删除] from factor.v5 import GPEngine
# [已删除] from factor.v5.gp_engine import TreeGenConfig

gp = GPEngine(
    data=panel_dict,            # {col: ndarray(T,N)}
    fitness_calculator=fitness_calc,  # 可插拔适应度
    seed_expressions=[
        'ts_zscore(CLOSE, 20) > 0 and amt_ratio(AMOUNT, 5, 20) > 1',
        'persist(ts_roc(CLOSE, 5) > 0, 2)',
    ],
    tree_gen_config=TreeGenConfig(
        var_weights={'CLOSE': 1, 'VOLUME': 2, 'AMOUNT': 3},
        mode='continuous',  # 纯数值模式，适合单因子发现
    ),
    config={
        'population_size': 300,
        'generations': 30,
        'max_depth': 4,
        'seed_ratio': 0.35,
        'random_inject_ratio': 0.10,
        'lexicase': True,  # ε-Lexicase 选择
        'num_islands': 3,  # 岛屿模型
    },
    random_seed=42,
)
gp.run()
best = gp.best()
# best.expression_str, best.fitness, best.depth
```

> [历史] 当时 GP 核心算法在 `utils/gp/v5/`、`factor/v5/gp_engine.py` 为包装层——二者均已删除。现行：核心在 `utils/gp/v53/`，评估硬件在 `factor/v61`。

### 4. 行业适应度

```python
# [已删除] from factor.v5.industry_fitness import IndustryFitness

# 行业轮动自适应适应度 (N≥100严格, N50~100宽松, N<50仅Sharpe)
fitness = IndustryFitness(
    data=panel_dict,
    future_returns=returns_df,
    returns=returns_df,
    top_n=3,
)

# GPEngine 中使用
gp = GPEngine(
    data=panel_dict,
    fitness_calculator=fitness,
    seed_expressions=[...],
)
```

### 5. 因子检验

```python
# [已删除] from factor.v5 import FactorValidator

validator = FactorValidator(factor_values, future_returns)
ic = validator.information_coefficient()
# ic['ic_mean'], ic['ic_std'], ic['ir'], ic['positive_ratio']
decay = validator.decay_rate(max_lookforward=20)
```

### 6. 因子库 + 持久化

```python
# [已删除] from factor.v5 import FactorLibrary
# [已删除] from factor.v5.base import LibraryEntry

lib = FactorLibrary()
lib.register(LibraryEntry('alpha001', formula, fitness=1.5, source='gp'))
lib.register_batch(entries)

# 查询
lib.top(10, sort_by='sharpe')
lib.to_dataframe()

# 持久化
lib.save('./discovered/gp_round_001.json')
lib2 = FactorLibrary.load('./discovered/gp_round_001.json')
```

### 7. 公式库（v61/v6/v5 多副本，历史经验资产）

```python
# v61 主线（推荐）
from factor.v61.formulas import ALPHA101, ALPHA191, BASIC_FACTORS, INDUSTRY_ALPHA, ALPHA158
# v6 维护层（同副本）
from factor.v6.formulas import ALPHA101, ALPHA191, BASIC_FACTORS
# v5 冻结层（同副本）
# [已删除] from factor.v5.formulas import ALPHA101, ALPHA191, BASIC_FACTORS

len(ALPHA101)        # 101   WorldQuant 101 Alpha
len(ALPHA191)        # 191   国泰安 191 Alpha（v5 完整版）
len(BASIC_FACTORS)   # 20    因子原子基元
len(INDUSTRY_ALPHA)  # 16    行业轮动因子
len(ALPHA158)        # 158   Qlib Alpha158
```

> 公式库为纯数据（表达式+分类），2026-08-25 从 v5 复制到 v6 双副本保留历史经验。

### 8. LLM 因子生成

```python
# [已删除] from factor.v5.llm import LLMGenerator, quick_ic_batch

gen = LLMGenerator(provider="deepseek")
exprs = gen.generate("量价背离反转", n=10)
results = quick_ic_batch(exprs, panel_data, returns)
```

---

## v5 vs v4 vs v3 关键差异

| 项目 | v3 | v4 | **v5** |
|------|----|----|-------|
| 表达式语法 | 自研 `add/sub/mul` | Python 原生 `+ - * /` | 同 v4 |
| 原语数 | 23 | 72 (与 signals 共享) | 同 v4 |
| 回测引擎 | FactorFacEngine | FacEngine (fast/full) | **FacEngine (fast/full/vector)** |
| GP 引擎位置 | 内嵌 | 内嵌 | **独立抽取到 utils/gp/v53** |
| GP 特性 | 基础 | 基础 | **权重聚焦 + 岛屿模型 + Motif库 + ε-Lexicase** |
| 参数搜索 | 内置 search.py | 内置 search.py | **移除，GP 内部 _mutate_param 覆盖** |
| 向量化回测 | 无 | 无 | **vector 模式 (~50-100x)** |
| 翻译器 | 无 | translate_v3.py | **移除（ast.v2 更严谨）** |

---

## 数据格式约定

- **因子值面板：** `DataFrame`，index=日期，columns=股票代码，values=因子值
- **收益率面板：** 同上，values=日收益率
- **面板数据字典：** `Dict[str, ndarray(T,N)]`
- **assets 字典：** `Dict[str, DataFrame]`，品种代码 → OHLCV DataFrame

---

## 配套工具：Notebook 可视化报告

因子验证结果可通过 `notebook` 模块生成交互式 HTML 报告。

详见 [`notebook/AI.md`](../notebook/AI.md)

---

## 注意事项

- **v61 主线**：`from factor.v61 import make_evaluator, IndustryFitness, FacEngine, FactorExpression`
  （AST v4 原生，配套主力搜索栈 utils/gp/v53 + utils/mcts/v3）
- v6 转维护：接口仍可用（`from factor.v6 import make_evaluator, ...`），服务 gp/v52b + mcts/v2 维护版；
  其 `make_evaluator` 收 v3 树、`make_evaluator_ir` 收 v4 IR（v61 的入口即由此转正）
- v5 已删除（2026-10-21）：现行接口见 `factor/v61`；`factor/v5` 的 import 一律不可用
- v4 已删除（2026-08-25 归档，git 历史可追溯）
- FactorExpression 曾基于 signals.v4 Expression（v4 已于 2026-09-29 归档删除）；
  **v61 基 `utils.ast.v4` 的 Expression 门面**（v6 为 ast v3），语法完全一致
- FacEngine 与 signals/v4 FacEngine 架构对齐（v4 已归档），新增 vector 纯矩阵模式
- fast 模式内部走 `core.Engine.run_fast()` + `FastAccount`，不生成快照/交易记录
- full 模式走 `core.Engine.run()` + `AccountManager`，完整快照+交易记录
- 截面排名推荐使用 `evaluate_ranked()` 或 `make_evaluator(data, ranked=True)`
- 因子端**保留 NaN**（信号域才 NaN→0）：面板里的 NaN 是输入传播，不是"无信号"标记
- 72 原语覆盖 WorldQuant 时序算子的 96%，截面 100%
- 扩展新原语：`utils.ast.v4.register_function()` 注册 → 因子模块即用（v6 层为 ast.v3）
- 知识库指标键频率后缀：`sharpe_ratio_d`（日度）、`sharpe_ratio_w`（周度）、`sharpe_ratio_m`（月度）
- GP 引擎核心算法在 `utils/gp/v53/`（`factor/v5/gp_engine.py` 已随 v5 删除）
- GP 内部参数调优：`_mutate_param` 权重 40%，自动探索窗口/常数最优值，无需外部网格
- 向量化模式用于 GP 初筛/批量评估，速度比 full 快 50-100 倍

### 变量命名规范（因子探索）

| 场景 | 规范写法 | 避免写法 |
|------|---------|---------|
| 因子排名面板 | `panel` | `ranked` / `factor_df` / `fv` |
| OHLCV 字典 | `assets` | `data` / `ohlcv_dict` |
| 面板数据字典 | `data` 或 `panel_data` |  |
| 回测结果 | `analyzer` | `result` / `r` / `bt` |
| 品种代码列表 | `symbols` | `codes` / `tickers` |
| 表达式字符串 | `expr` | `formula` / `expr_str` |
| 品种名称映射 | 嵌入 DataFrame `name` 列 | 显式传参 |
