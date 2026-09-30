# utils/gp v51 — 组件化架构评估与升级方案

> 建档：2026-09-30
> 对象：`utils/gp/v51/`（组件化 GP，13 个文件，2957 行；`engine.py` 402 行）
> 体例对齐 [[astv2升级.md]]：所有结论附实测依据，数值标注测量日期，附录给复现命令。

## 0. 怎么读这份文档

§1 是结论摘要；§2 是架构全景图；§3 是实测方法与结果；§4 是问题清单（按严重性排序，非并列）；§5 是五项提案与推荐顺序；§6 是「已排除」的顾虑；附录给复现命令。

本文档**只评估 `gp/v51`**。`gp/v6` 是特殊设计，本轮不涉及。

---

## 1. 结论摘要

| 维度 | 评价 | 依据 |
|---|---|---|
| 引擎体量 | ✅ 好 | 402 行纯编排，零算法（对比 `gp/v5` `engine.py` 1152 行） |
| 依赖拓扑 | ✅ 好 | 星型，唯一聚合点是 `engine.py`，无组件间直接依赖 |
| 策略化 | ✅ 好 | 12 Protocol + 12 构造参数，新增策略不改引擎 |
| 配置单一来源 | ✅ 好 | 2026-08-31 主动修掉硬编码 `0.3/0.5` 静默覆盖用户配置 |
| 双道闸传递 | ✅ 好 | `engine.py:168-169` 把约束**主动继承**给注入的 population —— 注入后仍受契约 7 兜底 |
| 可替换性 | ⚠️ 名义 10/10，**实测 8/10** | §3.2 |
| 约束强制 | ❌ **缺失** | 零 mypy / 零 ruff / 零 CI / 零 pre-commit（§3.1） |

**核心判断：结构是对的，问题在验证层。** 不建议重构，建议补验证（§5 推荐顺序）。

---

## 2. 架构全景

### 2.1 分层与依赖

```
┌─────────────────────────────────────────────────────────────────────┐
│  编排层   utils/search/orchestrator.py · experiment.py              │
│           → 调 GPEngineV51.run() / to_search_report()                │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
┌──────────────────────────────▼──────────────────────────────────────┐
│  引擎层   utils/gp/v51/engine.py     GPEngineV51   402 行           │
│           薄编排器：只有 run() 一条主循环，无算法                      │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  DI 注入 12 个组件（全部走构造参数）
       ┌───────────┬───────────┼───────────┬───────────┐
       ▼           ▼           ▼           ▼           ▼
┌────────────┐┌────────────┐┌─────────┐┌───────────┐┌──────────────┐
│ 评估管道    ││ 搜索空间    ││ 可替换   ││ 可选组件   ││ 状态管理器    │
│ (必需)      ││            ││ 策略    ││ (None=关)  ││              │
├────────────┤├────────────┤├─────────┤├───────────┤├──────────────┤
│ evaluator  ││ tree_config││selection ││ direction  ││ best_tracker  │
│ fitness    ││ constraint ││crossover ││   _tracker ││ population    │
│ quick_     ││  _manager  ││ mutation ││ motif_lib  ││  _manager     │
│  filter    ││            ││          ││ island_mgr ││              │
└────────────┘└────────────┘└─────────┘│ stagnation │└──────────────┘
                                       └───────────┘

组件之间的依赖（星型，唯一聚合点是 engine.py）：
    config.py ←── 几乎所有组件
    operators.py ──→ tree_gen.py
    population.py ──→ tree_gen.py, evaluator.py
    ✗ 零个组件互相直接依赖  ✗ 零个 isinstance / 具体类判断
```

### 2.2 DI 注入矩阵

| # | 组件 | Protocol | 必需? | 缺省行为 | 实测可替换 |
|---|---|---|---|---|---|
| 1 | `evaluator` | `Evaluator` | **必需** | 无默认，必须传 | — |
| 2 | `fitness` | `Fitness` | **必需** | 无默认，必须传 | — |
| 3 | `quick_filter` | `QuickFilter` | 选 | `RegexQuickFilter()` | ✅ |
| 4 | `selection` | `SelectionStrategy` | 选 | `selection_for_config(cfg)` | ✅ |
| 5 | `crossover` | `CrossoverOperator` | 选 | `DefaultCrossoverOperator` | ✅ |
| 6 | `mutation` | `MutationOperator` | 选 | `MutationPipeline` | ✅ |
| 7 | `island_manager` | `IslandStrategy` | 选 | `IslandManager` | ✅ |
| 8 | `motif_library` | `MotifStrategy` | 选 | 受 `motif_enabled` 控 | ✅ |
| 9 | `stagnation_detector` | `StagnationStrategy` | 选 | `StagnationDetector` | ❌ |
| 10 | `direction_tracker` | `DirectionTrackerProtocol` | 选 | `DirectionTracker` | ✅ |
| 11 | `best_tracker` | `BestTrackerProtocol` | 选 | `BestTracker` | ❌ |
| 12 | `population_manager` | `PopulationStrategy` | 选 | `PopulationManager` | ✅ |

### 2.3 `run()` 编排时序（实测自 `engine.py:179-276`）

```
run()
 │
 ├─ ① 初始化
 │    motif_library.get_seeds()              ← MotifStrategy
 │    population.fill_population(...)       ← PopulationStrategy
 │        └─► tree_gen 随机生成 + quick_filter + constraint_manager 双道闸
 │        └─► evaluator.evaluate(tree) → fitness.compute(panel)
 │    best_tracker.update(pop)              ← BestTrackerProtocol
 │    island_manager.split(pop)             ← IslandStrategy
 │
 ├─ ② for gen in range(generations):
 │    │
 │    ├─ 2a  stagnation_detector.update(best_tracker.best_fitness)
 │    │       〔注〕每代一次 —— 2026-08-31 修复：原在岛循环内，4 岛时计数每代 +4
 │    │
 │    ├─ 2b  for i, island in enumerate(islands):        ← 每岛独立
 │    │       dynamic_cfg = replace(s_cfg, 交叉/变异概率 ← 2a 输出)
 │    │       population.next_generation(
 │    │           selection=, crossover=, mutation=)   ← ⚠ 编排权实际在此，见 §4.2
 │    │
 │    ├─ 2c  islands = island_manager.migrate(gen, islands)
 │    ├─ 2d  direction_tracker.update_generation(gen, flat_pop)
 │    ├─ 2e  motif_library.update(flat_pop, gen)
 │    ├─ 2f  best_tracker.update(flat_pop)
 │    └─ 2g  archive.register(...)  ← 契约6，可选
 │
 └─ ③ _build_report()
```

---

## 3. 实测方法与结果

### 3.1 验证机制缺失（根因）

以下配置**全部不存在**（2026-09-30 逐个检查）：

```
mypy.ini  .mypy.ini  pyproject.toml  setup.cfg  ruff.toml  .ruff.toml  tox.ini
.pre-commit-config.yaml  .github/workflows  azure-pipelines.yml  .gitlab-ci.yml
```

`requirements.txt` 存在，但**不含** mypy / pyright / ruff / flake8 / pylint / astroid 任一。

**这是 §4.1 四个断裂点的根因。** Protocol 在本项目里是**注释**，不是契约 —— 没有任何环节验证实现方是否遵守。

### 3.2 可替换性实测

方法：`git archive` 不涉及（纯当前树）。写探针，**一次只替换一个组件**，换成「严格只实现 Protocol 声明的方法」的自定义实现，记录引擎是否跑通 + 自定义方法是否真被调用（排除「注入了没被用」的假阳性）。

| 组件 | 结果 | 被调用的自定义方法 |
|---|---|---|
| `quick_filter` | ✅ | `accept` |
| `selection` | ✅ | `select` |
| `crossover` | ✅ | `crossover` |
| `mutation` | ✅ | `mutate` |
| `island` | ✅ | `split`, `migrate` |
| `motif` | ✅ | `get_seeds`, `update` |
| `direction` | ✅ | `update_generation`, `direction_report` |
| `population` | ✅ | `fill`, `next_generation` |
| `stagnation` | ❌ | `AttributeError: _stagnant_gens` |
| `best` | ❌ | `AttributeError: best_pool` |

**8/10 真正可替换。**

> 方法论注记：首轮测试**一次替换全部 10 个组件**，结果 10 个全部报同一个 `TypeError: '>' not supported between 'method' and 'float'`，错误被单一组件完全掩盖。改为逐个替换后才定位到真实分布。**多组件同时替换 ⇒ 无法归因。**

### 3.3 引擎访问注入组件的成员（穷举）

| 位置 | 代码 | Protocol 是否声明 |
|---|---|---|
| `engine.py:210` `engine.py:263` | `self.best_tracker.best_fitness` | ⚠ 声明为 `def`，实际是 `@property` |
| `engine.py:283` `engine.py:382` | `self.best_tracker.global_best` | ❌ 未声明 |
| `engine.py:386` | `self.best_tracker.best_pool` | ❌ 未声明 |
| `engine.py:264` `engine.py:390` | `self.stagnation_detector._stagnant_gens` | ❌ 协议的 `stagnant_gens()` 从未被用 |
| `engine.py:168` | `getattr(self.population, 'constraint_manager', None)` | ❌ 未声明（`getattr` 兜底，不崩） |
| `engine.py:318` | `getattr(self.population, 'evaluation_count', ...)` | ❌ 未声明（`getattr` 兜底，不崩） |

`@runtime_checkable` 只标在 5 个文件上（`island` / `motif` / `population` / `stagnation` / `tracking`），`selection` / `operators` / `evaluator` **三个没有**。且 `runtime_checkable` 本身也只校验「方法名存在」，不校验属性 vs 方法、不校验是否 `@property`、不校验协议未声明的成员。

---

## 4. 问题清单（按严重性排序，**非并列**）

```
严重  P-1  零验证机制（无 mypy / ruff / CI）      ← 根因，预测了其余全部问题
  ↓
中    P-2  population.py:next_generation 独占编排权（编排层级错位）
  ↓
轻    P-3  协议声明不全 / 形态写错                 ← P-1 的产物
  ↓
最轻  P-4  2 个死协议方法                          ← 只需删
```

### P-1 零验证机制（根因，**最高杠杆**）

`Protocol` 只校验方法名存在，其余一律不管；项目又没有任何类型检查器兜底。
**P-3 的四个断裂点不是四个独立 bug，是 P-1 的必然产物** —— 装了 mypy，第一次检查就全报出来。

### P-2 编排层级错位

引擎号称薄编排器，但**最核心的一步**把编排权让渡给了叶组件。实测 `population.py`（292 行）：

```
方法                       有效代码行数
next_generation                121   ← 占该文件 41%
fill_population                 46
__init__                        14
_record_scope_outside           15
_constraint_check                9
_evaluate                        7
```

`next_generation` 内部自己编排了：

```
selection.select()  /  crossover.crossover()  /  mutation.mutate()
quick_filter.accept()  /  _evaluate()  /  _constraint_check()
```

即：引擎 `run()` 的示意图声称 `selection → crossover → mutation` 在引擎层汇合，**实际全在 `next_generation` 内部**。后果：注入一个自定义 `selection` 时，要理解它怎么被用，必须钻进 121 行去找。

附带一处：`dataclasses.replace(s_cfg, 交叉概率, 变异概率)` —— 用**不可变配置对象**当**逐代动态状态**的传递通道。`EvolutionConfig` 同时承载「用户静态配置」与「StagnationDetector 算出的动态概率」两种生命周期。

### P-3 协议声明不全 / 形态写错（**P-1 的产物，不是独立设计缺陷**）

| # | 现象 | 位置 | 照协议实现的后果 |
|---|---|---|---|
| ① | `best_fitness` 协议写 `def`，具体类是 `@property`，引擎按属性读 | `tracking.py:42` vs `engine.py:210,263` | `TypeError: '>' not supported between 'method' and 'float'` |
| ② | 引擎读私有名 `_stagnant_gens`，协议的 `stagnant_gens()` 从未被调用 | `engine.py:264,390` | `AttributeError: _stagnant_gens` |
| ③ | `global_best` 协议未声明 | `engine.py:283,382` | `AttributeError: global_best` |
| ④ | `best_pool` 协议未声明 | `engine.py:386` | `AttributeError: best_pool` |

另有两处 `getattr` 兜底（`constraint_manager` / `evaluation_count`）不崩，但属**隐式契约** —— Protocol 外的成员被引擎静默使用。

### P-4 2 个死协议方法

| 协议方法 | 声明位置 | 实测 |
|---|---|---|
| `IslandStrategy.enabled()` | `island.py` | 引擎**从不调用** |
| `MotifStrategy.size()` | `motif.py` | 引擎**从不调用** |

与 P-3 方向相反：P-3 是「引擎用了协议没声明的」（放松，需补声明），P-4 是「协议声明了引擎不用的」（收紧，直接删即可）。

---

## 5. 提案与推荐顺序

> **总判断：不重构。** 结构是对的，问题在验证层。重构会动到已经工作正常的东西，去解决一个工具能更好地解决的问题。

### A. 加类型检查（最高杠杆，一次性解决 P-3 全部四断裂点）

```bash
mypy --strict utils/gp/v51/      # 或 pyright
```

零架构改动。**建议先「只报告不阻断」跑一遍**，把 v51 现有类型问题摸清楚再决定修哪些 —— 避免一次性引入大量改动。

配套：新增 `mypy.ini`（或 `pyproject.toml`）+ `requirements.txt` 加一行。

### B. 协议从「注释」变「可执行契约」

1. 12 个 Protocol 全部补 `@runtime_checkable`（当前 7/12 没有）
2. 引擎构造末尾加断言段：逐个 `isinstance(comp, XxxProtocol)`
3. **必须补一条手写属性断言** —— `runtime_checkable` 不校验属性存在（`global_best` / `best_pool` / `@property` 形态它都查不出）

效果：启动即失败，而不是跑到 `engine.py:210` 才崩。

### C. 把 `next_generation` 的编排权收回引擎（**唯一真正的重构**）

```python
# 引擎内显式编排；population 只负责「产出下一代 + 评估过滤」
for i, island in enumerate(islands):
    parents  = self.selection.select(island, k=...)
    children = [self.crossover.crossover(a, b, ...) if r < p_cp
                else self.mutation.mutate(a, ...) for ...]
    island   = self.population.advance(children, evaluate=self._evaluate_batch)
```

收益：注入自定义 `selection` 时，能在**引擎这一层**看到它怎么被用。

代价：改动 `population.py` 核心路径。**属于兼容性闸门范围**（`utils/gp/v51` 在 §闸门清单内），须先做四项检查（grep 调用点 / 回测可比性 / 失败形态 / 回退成本）。

### D. 动态概率走显式参数，不走 config

```python
next_generation(population, config, op_probs, selection, crossover, mutation, ...)
```

`EvolutionConfig` 回归「只读静态配置」，逐代动态概率有独立通道，不再用 `dataclasses.replace` 夹带。

### E. 固化可替换性回归测试

把 §3.2 的探针固化进 `utils/gp/v51/`（或并入 `regression_test.py`），**逐个组件替换 + 断言自定义方法被调用**，防止将来退化。

> 这是我本轮实际写过的探针（`tmp/probe_v51_replaceable.py`），可直接改造。断言必须包含「自定义方法真被调用」，否则「注入了没被用」会假阳性通过。

### 推荐顺序

| 阶段 | 内容 | 架构风险 | 行为变更 |
|---|---|---|---|
| **第一阶段** | **A + B + E** | 零 | 零 |
| **第二阶段** | C + D（**待定**） | 高（改核心路径） | 可能 |

理由：A/B/E 零架构风险、零行为变更，能把当前 8/10 变成 10/10 并**永久防退化**。C/D 是真重构，收益是「架构更纯粹」而非「修 bug」—— 应先确认现有痛点值得付这个代价。

---

## 6. 已排除的顾虑

以下都**不是**问题，记录以免后续重复讨论：

| 顾虑 | 实测结论 |
|---|---|
| 「引擎用了 `isinstance` 钉死实现」 | **零处**，引擎不钉死任何实现类 |
| 「组件互相耦合、难拆」 | **零**。星型拓扑，仅 `engine.py` 聚合，各组件只依赖 `config` |
| 「新增策略要改引擎」 | 不用。12 个构造参数覆盖全部策略位 |
| 「注入的 population 会绕过契约 7 双道闸」 | 不会。`engine.py:168-169` **主动继承** `constraint_manager`，设计细节考虑得很细 |
| 「组件有硬编码默认值」 | 无。全部走 `EvolutionConfig`（2026-08-31 已修 `0.3/0.5` 静默覆盖用户配置那一处） |

---

## 附录：证据与复现命令

```bash
# 统一前置
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NUMBA_CACHE_DIR="$TEMP/nbcache-ft2"
export NUMBA_CACHE_LOCATOR_CLASSES='numba.core.caching.UserProvidedCacheLocator'

# 回归套件（改任何东西后必跑）
python utils/ast/v2/regression_test.py            # 期望 26/26 通过

# §3.1 验证机制缺失
ls mypy.ini pyproject.toml setup.cfg ruff.toml .pre-commit-config.yaml .github/workflows 2>&1

# §3.2 可替换性实测（10 个组件逐个替换）
python tmp/probe_v51_replaceable.py

# §3.3 引擎访问注入组件的成员
grep -n 'best_tracker\.\w\+\|stagnation_detector\._' utils/gp/v51/engine.py
grep -c 'isinstance' utils/gp/v51/engine.py       # 期望 0

# §4.2 population.py 规模
python -c "import ast,sys; [print(f'{n.name}: {n.end_lineno-n.lineno+1} 行') for n in ast.walk(ast.parse(open('utils/gp/v51/population.py',encoding='utf-8').read())) if isinstance(n,ast.FunctionDef)]"
```

> 探针脚本存 `tmp/`（已 gitignore）。`tmp/` 目录对 Python 进程**不可写**（ACL 限制），写文件需在会话工作区根下建临时子目录。
