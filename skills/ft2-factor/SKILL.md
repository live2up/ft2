---
name: ft2-factor
description: ft2 因子/特征探索——用 GP 遗传编程与 MCTS 搜索特征表达式。当用户要"挖因子""特征探索""跑 GP""MCTS 搜索""构造适应度函数""评估硬件""表达式搜索""搜索空间声明""结论严谨性检验"，或涉及 factor.v6 / utils.gp.v51 / utils.mcts.v2 / utils.validate / DescriptiveFitness 时使用。覆盖契约3 两段式、契约7 搜索空间（weights 声明）、v6 评估硬件四件套、GP v51 全 DI 构造、MCTS v2、utils/validate 严谨性检验。
agent_created: true
---

# ft2-factor — 因子 / 特征探索

用 GP / MCTS 在表达式空间里搜索特征。主线组合：**factor.v6 评估硬件 + utils/gp/v51 + utils/mcts/v2**。

**前置**：通用铁律（防前视 / 费率 / WF / 命名）与版本状态见 **`ft2`** 导航技能。
**下游**：搜到的特征要回测出报告 → **`ft2-backtest`** + **`notebook-report`**。

---

## 一、核心架构：契约3 两段式（理解一切的前提）

v6 / gp.v51 / mcts.v2 三者共用同一范式——**搜索算法不碰数据，数据由调用方闭包进 evaluator**：

```
make_evaluator(data)  →  evaluator(tree)  →  面板 (T,N)
                                                  ↓
                              fitness.compute(面板)  →  float
                                                  ↓
                            GPEngineV51 / MCTSEngine（只做搜索调度）
```

```python
from factor.v6 import make_evaluator, IndustryFitness
evaluator = make_evaluator(data_dict)          # data 闭包，引擎零透传
fitness = IndustryFitness(future_returns=ret_df, returns=ret_df, top_n=3)

from utils.gp.v51 import GPEngineV51
gp = GPEngineV51(evaluator=evaluator, fitness=fitness, ...)
```

**为什么这样设计**：同一个 evaluator+fitness 可注入 GP、MCTS、任意搜索引擎（一对多）。
**好处**：换搜索引擎不用改评估逻辑；换适应度（IC / SR / 描述性）不用改搜索代码。

> ⚠️ **`evaluator(tree)` 是唯一正确签名**，data 由调用方闭包。
> `v51/__init__.py` 文档头写的 `evaluator(data, tree)` 是 2026-08-13 的旧版，
> 2026-08-17 已收敛为 `evaluator(tree)`（与 mcts/v2 的 `evaluator(node.tree)` 对齐）。**以源码为准。**

---

## 二、v6 评估硬件四件套

```python
from factor.v6 import make_evaluator, IndustryFitness, FacEngine, FactorExpression
```

| 组件 | 作用 | 用法 |
|---|---|---|
| `make_evaluator(data)` | 工厂，闭包 data → `evaluator(tree)` → 面板 | `ev = make_evaluator(data_dict)` |
| `FactorExpression(expr)` | 表达式求值 / 自省 | `FactorExpression("cs_rank(ts_roc(CLOSE,20))").evaluate(data)` |
| `IndustryFitness(...)` | 行业轮动适应度 | `fitness.compute(面板) → float` |
| `FacEngine.backtest(...)` | 因子轮动回测 | 返回 `AccountAnalyzer`，详见 ft2-backtest |

**FactorExpression 自省**：`expr.variables` / `expr.functions` / `expr.complexity`（AST 节点数）

**表达式语法**（`utils.ast.v2` 原语，与 signals.v5 共用同一套 DSL 基础设施）：
- 数据源：`CLOSE OPEN HIGH LOW VOLUME AMOUNT`
- 时序：`ts_mean ts_std ts_rank ts_roc ts_zscore ts_delay ts_delta ...`
- 截面：`cs_rank cs_zscore cs_scale cs_winsorize ...`
- 特征：`rsi atr macd ema tsf kama amt_ratio ...`
- 数学：`abs log sqrt sign exp tanh sigmoid gauss ...`
- Python 原生：`+ - * / > < and or not`，三元 `a if cond else b`

**公式库**：`from factor.v6.formulas import ALPHA101, ALPHA191, BASIC_FACTORS, INDUSTRY_ALPHA, ALPHA158`

---

## 三、GP v51（主线，全 DI 构造）

```python
from utils.gp.v51 import GPEngineV51, EvolutionConfig, Individual
from utils.gp.v51.config import TreeGenConfig   # ★ 未导出顶层，必须深层导入
```

### 3.1 构造参数（5 组，全部关键字调用）

```python
GPEngineV51(
    # 1. 评估管道（契约3，必须）
    evaluator=evaluator,              # evaluator(tree) → 面板
    fitness=fitness,                  # .compute(面板) → float
    # 2. 搜索空间（必须）
    tree_config=TreeGenConfig(...),   # 树生成偏置
    # 3. 可替换策略（Protocol，None=默认）
    selection=None, crossover=None, mutation=None, quick_filter=None,
    constraint_manager=None,          # 契约7 验证侧约束（默认由 tree_config 自动生成，一般不用传）
    # 4. 状态管理器（Protocol，None=默认）
    best_tracker=None, population_manager=None,
    motif_library=None, island_manager=None, stagnation_detector=None,
    direction_tracker=None, diversity=None, archive=None,
    # 5. 运行参数
    evo_config=EvolutionConfig(...),
    seeds=[SeedSpec(...)],            # ★ 契约1，List[SeedSpec]，不是 str
    metric='', random_seed=42,
)
```

### 3.2 EvolutionConfig 关键字段

| 字段 | v51 默认 | 说明 |
|---|:-:|---|
| `population_size` | 500 | 种群规模 |
| `generations` | 30 | 进化代数 |
| `max_depth` | 6 | 树深（浅树防过拟合、保可解释） |
| `tournament_size` | 7 | 锦标赛规模 |
| `elite_ratio` | 0.1 | 精英保留 |
| `crossover_prob` / `mutation_prob` | 0.5 / 0.3 | — |
| `seed_ratio` | 0.1 | 种子占初始种群比例 |
| `random_inject_ratio` | 0.03 | 每代随机注入 |
| `explore_ratio` | 0.15 | ε-greedy 探索（无视权重，保广度） |
| `parsimony_penalty` | 0.001 | 简洁度惩罚 `fitness *= (1-penalty*nodes)` |
| `lexicase` | **False** | ε-Lexicase（v5 曾默认 True） |
| `age_enabled` | **False** | 年龄衰减（v5 曾默认 True） |
| `motif_enabled` | **True** | Motif 种子库（每 3 代从 Top30% 提取高频子树） |
| `num_islands` | 1 | 岛屿模型（>1 自动开启 Lexicase） |
| `parallel_workers` | 4 | 并行评估 |

> ⚠️ **v51 与 v5 默认值不同**：`lexicase` 与 `age_enabled` 在 v51 默认 **关闭**，
> `max_depth` 6（v5 是 5）、`generations` 30（v5 是 40）。
> 抄 v5 教程的参数会踩坑——**按 v51 的 EvolutionConfig 为准**。

### 3.3 TreeGenConfig — 搜索空间声明（★ 首推 `weights` 统一组语法）

```python
TreeGenConfig(
    weights={                                     # ★ 首推（契约7 §8.3）：一份声明覆盖四种粒度
        'trend': 30,                                # 预置组（8 个场景分类）
        'volatility': ({'natr': 3, 'atr': 1}, 20),  # 预置组 + 组内比例 3:1
        'my_pack': (['rsi', 'cci'], 15),            # 自定义组（可跨分类、可重叠）
        'natr': 5,                                  # 单函数份额（自动归属分类）
    },
    var_weights={'AMOUNT': 3, 'VOLUME': 2, 'CLOSE': 1, 'OPEN': 1, 'HIGH': 1, 'LOW': 1},
    var_allowlist={'CLOSE', 'AMOUNT'},            # 变量闭集（硬约束，优先级最高）
    mode='continuous',                            # None / continuous / predicate / hybrid
    rng=random.Random(42),
)
```

| 字段 | 说明 |
|---|---|
| `weights` ★ | **首推入口**：预置组（8 场景分类）/ 自定义组 / 单函数份额；dict = 概率档，set/list = 集合档（与 MCTS 同源，见 §四） |
| `scope` | `ScopeSpec`（`utils.ast.constraints`，程序化构造）；与 `weights` **互斥**（同时给 → ValueError） |
| `var_weights` | 变量偏置：**黑名单式**，未列即禁。想"偏置不禁"必须把 6 个变量全写上 |
| `var_allowlist` | 变量闭集（契约7 原则 V）：自动剔除变量需求越界的原语；与显式聚焦冲突 → **启动期报错** |
| `group_weights` | 形状层占比（func/comparison/logic/binary_op/unary_op/ternary），一般不改；**类间比例由 `weights` 决定** |
| `mode` | `continuous`=纯数值因子；`predicate`=只布尔；`None`/hybrid=全开 |
| legacy `ts_weights`/`math_weights`/`func_allowlist` · `adaptive`/`adaptive_lr`/`adaptive_every`（❌ **2026-09-14 已删**） | 前者仍收：自动归一化为 `weights` + 一次迁移 warning，**新代码勿用**；后者传了直接 TypeError（v5 的 EMA 方向闭环未随 v51 迁移，属空转字段；方向闭环替代见下注） |

> **已不是"静默忽略"**：权重池含未注册函数名、`group_weights` 含未知形状组 ⇒ **启动期 ValueError**（契约7：冲突不静默）。
> 方向闭环（adaptive 的替代）：自读 `engine.direction_tracker.direction_report()` 后自行回写权重。
> 出口：`tree_config.flat_pool`（一级采样池）/ `resolved_scope`（剔除原因）/ `describe()`（一行摘要，进实验日志）。

### 3.4 运行与结果

```python
engine.run(verbose=True)      # ★ 只接受 verbose，没有 callback 参数
```

| 方法 | 返回 | 说明 |
|---|---|---|
| `engine.run(verbose=True)` | `Dict` | 主进化循环；每 5 代打日志，返回结果字典（`best_expression`/`direction_report`/`elapsed_seconds` 等） |
| `engine.best()` | `Individual` | 全局最优（`None` = 全员 -999，见坑表 #11） |
| `engine.top(k=5)` | `List[Individual]` | ★ 形参名是 **`k`** 不是 `n`（`top(n=10)` 会 TypeError）；岛屿模式自动合并 |
| `engine.summary()` | `str` | 配置摘要，**建议 run() 前打印**。★ 无参数（v5 的 `summary(title)` 传参会 TypeError） |
| `engine.to_search_report(metric)` | `SearchReport` | 契约2 统一报告，best_pool 可接力 |
| `engine.direction_tracker.direction_report()` | `Dict[str, Dict]` | 方向探索报告（★ 属 tracker，不是 engine 的方法） |
| `engine.motif_library.get_seeds(count, max_depth)` | `List[str]` | Motif 库 Top-N（跨轮复用）；engine 侧入口是私有 `_get_motif_seeds()` |
| `engine.report()` / `engine.direction_report()` / `engine.get_motif_seeds(n=10)` / `engine.history` | — | ★ **v51 均不存在**（v5 时代写法，照抄会 AttributeError）。逐代信息看 `run()` 返回值和 verbose 日志 |

实测签名（v51）：`run(verbose: bool = True)` / `top(k: int = 5)` / `summary()` / `best()`。

`Individual`：`tree` / `fitness` / `expression_str` / `depth` / `node_count` / `generation` / `is_seed` / `age` / `signature`
（另：`expression` 是 `expression_str` 的只读别名，满足 `IndividualLike` 协议；构造用 `Individual.from_expr('ts_roc(CLOSE,20)')`）

---

## 四、MCTS v2（与 GP v51 对称）

```python
from utils.mcts.v2 import MCTSEngine
MCTSEngine(
    evaluator=evaluator,              # evaluator(tree) → evaluated
    fitness=fitness,                  # .compute(evaluated) → score
    action_config=ActionConfig(...),  # ★ MCTS 专属：搜索空间边界
    selection=None,                   # 默认 BayesianUCB
    validator=None, constraint_manager=None, subtree_monitor=None, cache=None,
    best_tracker=None, archive=None, diversity=None,
    config=EngineConfig(...), seeds=[SeedSpec(...)], metric='', random_seed=42,
)
```

> ⚠️ `ActionConfig` **未导出到 `utils.mcts.v2` 顶层**（与 GP 的 `TreeGenConfig` 同类坑）：
> 必须 `from utils.mcts.v2.config import ActionConfig`，写 `from utils.mcts.v2 import ActionConfig` 会 ImportError。
> [契约7] 它也支持与 GP **同源**的范围声明：`ActionConfig(weights={...})`（MCTS 只消费集合档——
> 展平为 `allowed_functions`，权重忽略、方向交给 UCB）或 `ActionConfig.from_scope(resolved)`。

与 GP v51 **架构完全对称**（同遵 utils/search 契约），差异只在 `action_config`（MCTS 需要显式的动作空间定义）。

**选型**：表达式空间大、要全局搜索 → GP；有强先验、要在窄空间精搜 → MCTS。
两者可通过 `utils.search.orchestrator.relay()` 互喂种子。

---

## 五、搜索契约（utils/search）

```python
from utils.search import SeedSpec, SearchReport, EvaluatorSpec, FitnessSpec, \
    ExpressionRecord, InMemoryArchive, DiversitySpec, SearchEngine, IndividualLike
```

| 契约 | 内容 |
|---|---|
| 契约1 `SeedSpec` | 种子统一格式；引擎 `seeds` 参数只收 `List[SeedSpec]`，**不兼容裸 str** |
| 契约2 `SearchReport` | 统一报告，`engine.to_search_report(metric)` 产出，best_pool 可接力 |
| 契约3 两段式 | `evaluator(tree)→面板` + `fitness.compute(面板)→float` |
| 契约4 LLM 接口 | 引擎不感知，接力在编排层 |
| 契约5 `DiversitySpec` | 多样性折扣 |
| 契约6 `ExpressionArchive` | 表达式归档（`ExpressionRecord` + `InMemoryArchive`，DAG 谱系） |
| 契约7 搜索空间 | **一份声明、两档表达、双道闸**：`weights`（首推）/ `scope=ScopeSpec`；GP 取概率档、MCTS 取集合档（同源合法集）；原则 V（变量闭集自动剔原语）；验证侧 `to_syntax_constraint()`。详见 `utils/search/规范架构.md` §8 |

> 契约7 出口：`tree_config.flat_pool`（一级平铺采样池）/ `resolved_scope`（剔除原因 + 警告）/ `describe()`（一行摘要）。
> 种子与 motif **豁免验证侧闸门但记录**。新增范围/聚焦能力前先读契约7，别另造字段。

---

## 六、描述性适应度（不依赖未来收益的目标函数）

与 IC / SR 类相反的另一条路——**不评价"预测收益的能力"，而评价"描述市场结构的能力"**：

```python
from factor.v6 import make_evaluator

evaluator = make_evaluator(data_dict)
fitness = MyDescriptiveFitness(data)      # 自行实现 compute(panel) → float
score = fitness.compute(panel)            # 面板 (T,) 或 (T,1)
```

**三维度（实现参考）**：

| 维度 | 权重 | 含义 |
|---|:-:|---|
| 状态区分度 | 0.6 | 特征按中位数切高/低段 → 市场行为差异 Cohen's d |
| 信息量 | 0.2 | 分布熵（归一化，防退化） |
| 稳定性 | 0.2 | lag-1 自相关（平滑 = 描述市场而非噪声） |

> 进阶变体：把"稳定性"换成**跨期一致性**（三段区分度 min/mean），并加参数校验 +
> 划分等价去重（`dedup_by_partition`）两道白盒护栏 —— 降低"换个窗口就换结论"的风险。

**关键优势**：不需要未来数据 → 过拟合风险低，产出可解释。

**但有陷阱**：描述性目标 ≠ 免过拟合。
GP 会收敛到 `log(log(VOLUME))` 这类**自指平凡解**——直接复现行为矩阵的某一列。
剔除列无法根治（剔 4 列后冠军仍复现量能列）。只能靠**双视角打分 + 自指惩罚 λ + 换区分对象**。

---

## 七、搜索之后：结论严谨性检验（utils/validate）

搜索出的"显著"结论必须过四道检验，**只做事后检验，禁止进适应度路径**：

```python
from utils.validate import (check_sample_adequacy, check_multiple_comparison,
                            check_placebo_threshold, check_autocorrelation,
                            calibrated_threshold, Report)

rep = Report('候选检验', context={'panel': '...', 'span': '...'})
rep.add(check_sample_adequacy(factor, mask=cond_mask, layers=5), name='sample')  # ① 样本量
pl = check_placebo_threshold(returns_next, mask=cond_mask, layers=5)             # ② 安慰剂校准
rep.add(pl, name='placebo')
rep.add(check_multiple_comparison(t_list, labels=names), name='multcomp')        # ③ 多重比较
rep.add(check_autocorrelation(layered_diff_series), name='acf')                  # ④ 自相关
rep.finalize(t_crit_used=calibrated_threshold(pl), t_crit_source='placebo 95% 分位')
rep.print(); rep.to_json('output/validate_report.json')
```

| 规则 | 说明 |
|---|---|
| 🔴 铁律 | **禁止出现在 GP/MCTS 适应度路径**——判据进目标函数，搜索器会学会"讨好"它（Granger 作 GP 门禁与 OOS SR 稳健负相关） |
| 优先级 | 每层样本下限 🥇 > 多重比较 BH/Bonferroni 🥈 > 安慰剂校准 🥉 > Newey-West（本类数据影响最小，别被教科书直觉带偏） |
| 三态 | `PASS` / `FAIL` / `UNDECIDABLE`；**UNDECIDABLE 不得当通过**（`assert_passed()` 拒绝） |

> 与 `utils/ic` 分工：ic 管 IC 口径统一，validate 管严谨性；两者独立可叠加。详见 `utils/validate/AI.md`。

---

## 八、常见坑

| # | 坑 | 正确做法 |
|:-:|---|---|
| 1 | `from utils.gp.v51 import TreeGenConfig` ImportError | 未导出顶层 → `from utils.gp.v51.config import TreeGenConfig` |
| 2 | `evaluator(data, tree)` 签名报错 | 已收敛为 **`evaluator(tree)`**，data 闭包 |
| 3 | `var_weights={'AMOUNT':3}` 后种群只剩 AMOUNT | 黑名单语义，未列即禁。想偏置就把 6 个变量全写上 |
| 4 | 权重键拼错（如 `'Ts_Rank'`） | **启动期 ValueError**（契约7：冲突不静默）——未注册函数名 / 未知形状组均报错。键名查 `FUNC_REGISTRY`，分类名查 `VALID_FUNC_CATEGORIES`（均定义于 `utils/ast/v2/registry.py`） |
| 5 | 适应度返回 NaN / 常数面板 | 会被判 `-999` 并计入缓存，浪费搜索。必须返回有限标量 |
| 6 | 改了 fitness 逻辑但结果没变 | **仅 v5/v6 适用**（SQLite 适应度缓存，`cache_db` 不换就读旧值）。**v51 无 fitness 缓存**，同表达式会重复评估，改逻辑即时生效 |
| 7 | 直用 `utils.gp.v5` 忘传 evaluator | 所有个体 fitness = -999。用 v51 + factor.v6 评估硬件无此问题 |
| 8 | 抄 v5 参数到 v51 | `lexicase`/`age_enabled` 默认值不同，见 §3.2 |
| 9 | 搜索出的因子直接当结论 | 必须走 `ft2-backtest` 的 **full 回测 + WF 验证**，全样本 SR 不可信 |
| 10 | `seed_expressions=['str',...]`（v5 API）构造报 TypeError | v51 是契约1 `seeds=[SeedSpec(expression='...'), ...]`，从 `utils.search` 导入 |
| 11 | `engine.best()` 返回 `None`（后续 `.expression_str` AttributeError） | **fitness 内部异常被引擎静默吞成 -999**（`evaluator.py` 两处 try/except），全员 -999 → tracker 跳过 → global_best=None。调试：引擎外手动跑两段式 `panel = evaluator(tree); fitness.compute(panel)` 让真实异常抛出 |
| 12 | 描述性适应度维度错位（行为矩阵按标的 (N,4)，掩码按天切） | 行为矩阵必须与特征**同长度**：单标的场景 behaviors 是 (T,4) 逐日行为，hi/lo 掩码按"天"切。建议 compute 开头加维度哨兵 `if fv.shape[0] != self.behaviors.shape[0]: return -999.0` |
| 13 | `TreeGenConfig(adaptive=True)` → TypeError | `adaptive`/`adaptive_lr`/`adaptive_every` **2026-09-14 已硬删除**（v51 从未消费）。方向闭环 = 自读 `engine.direction_tracker.direction_report()` 后回写权重 |
| 14 | 同时给 `weights` 和 `scope`（或 legacy 字段）→ ValueError | 范围声明**入口互斥**，只用一个（首推 `weights`）；legacy 自动归一化并打一次迁移 warning |

---

## 九、典型工作流

```
1. 准备 data_dict / data
2. make_evaluator(data) → evaluator
3. 选/写 fitness（IC / SR / DescriptiveFitness / 自定义）
4. 配 TreeGenConfig（★ 主动设计搜索空间：weights 声明 + var_weights，别放任默认）
5. GPEngineV51(evaluator=, fitness=, tree_config=, evo_config=, seeds=, random_seed=42)
6. engine.summary() → run(verbose=True) → best() / top(10) / direction_report()
7. 冠军表达式 → ft2-backtest 做 full 回测 + WF → notebook-report 出报告
8. 关键结论 → utils/validate 事后检验（样本量/多重比较/安慰剂），Report 留档
9. 负面结论（被证伪方向）同样记录
```

---

## 参考

- 官方文档：`ft2/factor/AI.md`（v6）、`ft2/utils/gp/AI.md`（正文讲 v5，头部声明 v51 主线，注意滞后）
- 源码：`factor/v6/{engine,expression,fitness,hardware}.py`、`utils/gp/v51/{engine,config,tree_gen,evaluator}.py`
- 搜索空间（契约7）：`utils/ast/constraints.py`、`utils/search/规范架构.md` §8
- 事后检验：`utils/validate/AI.md`（四道检查 + 禁进适应度铁律）
- 版本对比：`utils/gp/v51/V51_vs_V5.md`、`utils/gp/v51/升级不兼容.md`
- 可跑模板：`skills/ft2-factor/references/factor_search.py`
