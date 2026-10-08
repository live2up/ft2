# utils/gp v51 — 组件化架构评估与升级方案

> 建档：2026-09-30
> 补记：2026-10-02 新增 §5「与 astv2 技术债的交叉」（含 §5.6 ast v2 独立性与完善度核验）；同轮更正 P-3①（协议形态原记为缺陷，实为正确，探针注释沿用了同一错误认知）与三处「四断裂点」口径、附录 `26/26`→`34/34`，并把 **Phase 0 扩为仓库级**。新增条目标 `[实测]`。
> **同日落地两批**：Phase 0-1（`655aefe` 补 `utils/__init__.py`，P1-8 修掉）与 ast v2 主线批（`c606d28` `spec_param_layout` 上契约面，解读点 #3/#4/#7 收敛，parity 90/90 零行为变更）。§5.6 中「pytest 收集 ERROR」与「32/32」两处为**修复前写的**，已回填。
> 对象：`utils/gp/v51/`（组件化 GP，13 个文件，2957 行；`engine.py` 402 行）
> 体例对齐《astv2升级v3设计方案.md》：所有结论附实测依据，数值标注测量日期，附录给复现命令。

## 0. 怎么读这份文档

§1 是结论摘要；§2 是架构全景图；§3 是实测方法与结果；§4 是问题清单（按严重性排序，非并列）；**§5 是与《astv2升级v3设计方案.md》卷 II-A 技术债的交叉比对**（2026-10-02 新增，含 3 条本轮实测的新发现）；§6 是提案与推荐顺序；§7 是「已排除」的顾虑；附录给复现命令。

本文档**只评估 `gp/v51`**。`gp/v6` 是特殊设计，本轮不涉及。**§5 引用 astv2 条目只为交叉定位与优先级排序，不构成对 ast v2 侧的评估结论**——那些条目的定性、验收与决策权归 《astv2升级v3设计方案.md》卷 II-A。

---

## 1. 结论摘要

| 维度 | 评价 | 依据 |
|---|---|---|
| 引擎体量 | ✅ 好 | 402 行纯编排，零算法（对比 `gp/v5` `engine.py` 1152 行） |
| 依赖拓扑 | ✅ 好 | 星型，唯一聚合点是 `engine.py`，无组件间直接依赖 |
| 策略化 | ✅ 好 | 12 Protocol + 12 构造参数，新增策略不改引擎 |
| 配置单一来源 | ✅ 好 | 2026-08-31 主动修掉硬编码 `0.3/0.5` 静默覆盖用户配置 |
| 双道闸传递 | ✅ 好（**硬闭集入口下**） | `engine.py:168-169` 把约束**主动继承**给注入的 population —— 注入后仍受契约 7 兜底。软偏置入口另有分叉，见 §5.3 |
| 可替换性 | ⚠️ 名义 10/10，**实测 8/10** | §3.2 |
| 约束强制 | ❌ **缺失** | 零 mypy / 零 ruff / 零 CI / 零 pre-commit（§3.1） |
| 失败可观测性 | ❌ **缺失** | 18.5% 生成表达式异常静默转 -999，无计数无日志（§5.2，astv2 P2-35） |
| astv2 技术债叠加 | ⚠️ **4 条直接落在 v51**，其中 1 条**改变优先级** | §5 |
| 仓库级基础设施 | ❌ **三方同病**：v51 / ast v2 / MCTS v2 验证层都未建 | §5.6 |

**核心判断：结构是对的，问题在验证层。** 不建议重构，建议补验证（§6 推荐顺序）。

> **2026-10-02 补记**：与 《astv2升级v3设计方案.md》卷 II-A 交叉后，这条判断**不变但更完整**——补验证仍是首选，但验证清单里必须**新增「失败可观测性」**（§5.2）；且 **Phase 0 必须是仓库级**（§5.6：v51 / ast v2 / MCTS v2 是同一个病，不是三个各自的缺陷）。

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

**这是 §4/P-3 三个断裂点的根因。** Protocol 在本项目里是**注释**，不是契约 —— 没有任何环节验证实现方是否遵守。

> [更正] 2026-10-02：原写「§4.1 四个断裂点」。两处都错——§4 内没有编号为 4.1 的小节（P-1 是首条）；断裂点实为 **3 个**（见 §4/P-3，原记的第 ① 条经复核实为不存在）。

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
| `engine.py:210` `engine.py:263` | `self.best_tracker.best_fitness` | ✅ **已声明且形态正确** `[更正]` 原记「⚠ 声明为 `def`，实际是 `@property`」**有误**：`tracking.py:41-42` 协议侧本就是 `@property def best_fitness`，与具体类一致 |
| `engine.py:283` `engine.py:382` | `self.best_tracker.global_best` | ❌ 未声明 |
| `engine.py:386` | `self.best_tracker.best_pool` | ❌ 未声明 |
| `engine.py:264` `engine.py:390` | `self.stagnation_detector._stagnant_gens` | ⚠ 协议**已声明** `stagnant_gens`（`stagnation.py:32-33`，同为 `@property`），但引擎读的是**私有名**，协议属性从未被用 `[更正]` 原记「❌ 未声明」不准确 |
| `engine.py:168` | `getattr(self.population, 'constraint_manager', None)` | ❌ 未声明（`getattr` 兜底，不崩） |
| `engine.py:318` | `getattr(self.population, 'evaluation_count', ...)` | ❌ 未声明（`getattr` 兜底，不崩） |

`@runtime_checkable` 只标在 5 个文件上（`island` / `motif` / `population` / `stagnation` / `tracking`，共 6 处——`tracking.py` 有 2 个协议），`selection` / `operators` / `evaluator` **三个文件没有**（6 个 Protocol）。且 `runtime_checkable` 本身也只校验「方法名存在」，不校验属性 vs 方法、不校验是否 `@property`、不校验协议未声明的成员。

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
**P-3 的三个断裂点不是三个独立 bug，是 P-1 的必然产物** —— 装了 mypy，第一次检查就全报出来。

> [更正] 2026-10-02：原写「四个断裂点」。P-3① 经复核**不成立**（协议形态本就正确），断裂点实为 3 个。数量修正不影响 P-1 的结论——装了 mypy 仍会一次报全。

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

`next_generation` 里还塞着一段**纯算法**：`population.py:148-174` 的**精英按结构签名配额**（`elite_max_per_sig`，27 行）。这不是「产出下一代」，这是 v5 迁移过来的选择策略，却坐在名为 `population_manager` 的叶组件里。引擎「零算法」的自述在这 27 行上不成立。

附带一处：`dataclasses.replace(s_cfg, 交叉概率, 变异概率)` —— 用**不可变配置对象**当**逐代动态状态**的传递通道。`EvolutionConfig` 同时承载「用户静态配置」与「StagnationDetector 算出的动态概率」两种生命周期。

### P-3 协议声明不全（**P-1 的产物，不是独立设计缺陷**）

| # | 现象 | 位置 | 照协议实现的后果 |
|---|---|---|---|
| ~~①~~ | ~~`best_fitness` 协议写 `def`，具体类是 `@property`~~ **已撤销** `[更正]` | `tracking.py:41-42` | —— **协议侧本就是 `@property`，形态正确，此条不存在** |
| ② | 引擎读私有名 `_stagnant_gens`，协议的 `stagnant_gens` 属性从未被调用 | `engine.py:264,390` | `AttributeError: _stagnant_gens` |
| ③ | `global_best` 协议未声明 | `engine.py:283,382` | `AttributeError: global_best` |
| ④ | `best_pool` 协议未声明 | `engine.py:386` | `AttributeError: best_pool` |

② 与 ③④ 的性质不同：**② 是「引擎不用已声明的」**（收紧，改引擎读 `stagnant_gens` 即可，一行）；**③④ 是「协议没声明引擎就用的」**（放松，须补声明）。原记录把四条并列为同一类，掩盖了「② 一行可修、③④ 要动协议」的量级差。

另有两处 `getattr` 兜底（`constraint_manager` / `evaluation_count`）不崩，但属**隐式契约** —— Protocol 外的成员被引擎静默使用。

### P-4 2 个死协议方法

| 协议方法 | 声明位置 | 实测 |
|---|---|---|
| `IslandStrategy.enabled()` | `island.py` | 引擎**从不调用** |
| `MotifStrategy.size()` | `motif.py` | 引擎**从不调用** |

与 P-3 方向相反：P-3 是「引擎用了协议没声明的」（放松，需补声明），P-4 是「协议声明了引擎不用的」（收紧，直接删即可）。

---

## 5. 与 astv2 技术债的交叉（2026-10-02 新增）

> **为什么加这一节**：§1–§4 只看了 `gp/v51` **自己**的边界（组件与组件之间），没看它**向下游兑现了什么**。《astv2升级v3设计方案.md》卷 II-A 记录的技术债里有 4 条直接落在 v51 上，其中 1 条**改变了本轮的优先级排序**。
>
> **边界**：本节引用 astv2 条目只为**交叉定位与排序**，那些条目的定性、验收与决策权归 《astv2升级v3设计方案.md》卷 II-A。本节不改写、不裁定 astv2 的任何结论。

### 5.1 交叉比对总表

| astv2 债 | v51 落点（2026-10-02 复核） | 坏的是哪个契约 | v51 该不该修 |
|---|---|---|---|
| **P2-35** 求值异常静默转 -999 | `evaluator.py:123-148`（**5 处** `except: return -999.0`）；`tree_gen.py:102-119` | B 正确性 | 🔴 **该修，且应提到 Phase 1**（§5.2） |
| **P2-36** `var_weights` 被丢弃 | `tree_gen.py:238-262` vs `config.py:297-300` | A 效率 | ✅ **已修 2026-10-08 v9**（§5.3 修法一落地，收口见 §5.3 末） |
| **P2-20** `surgery` 8 私有名零公共 API | v51 **6 处** import：`engine:17` `config:20` `operators:29` `population:157` `tracking:18` `tree_gen:20` | 契约面 | ⚠️ 修 astv2 侧会**破 v51 六个 import 点**（§6 Phase 2） |
| **P2-31** 频繁子树监控失效 | **v51 零消费** —— 全库消费点只有 `mcts/v1/tree.py:259` 与 `mcts/v2/tree.py:116` | —— | ⚠️ astv2 标的 `gp/v51/engine.py:175` **行号已漂移**，且 v51 **从未接线**（§5.4） |
| **P1-2 / P1-17** 参数双闸 | v51 已自动接线 `_build_scope_constraint` | B | ✅ v51 无需动，**是 MCTS 缺的参照** |
| **§1.2** 依赖声明缺口 | —— | —— | 🔴 **CI 的前置**（§6 Phase 0） |

### 5.2 P2-35 —— 唯一**改变优先级**的一条

astv2 实测：**18.5% 的 GP 生成表达式抛 `TypingError`，全部被静默转成 -999.0**，无计数器、无日志。原话是「系统性评估失败与搜索质量差不可区分」。

这直接击穿本文件 §6 Phase 2 的论证——C/D 重构的收益本就是「架构更纯粹」这种不可度量的东西；而现在连**基线本身是否可信都无法观测**。于是：

> **先装失败计数器，再谈重构收益。** 否则重构做完，无法回答「有没有变好」。

新增提案 **E′**（§6）：`_evaluate` / `evaluate_individual` 侧加失败分类计数（异常类型 + 表达式签名），进 `SearchReport` / `summary()`。**零行为变更**（计数器不参与搜索，只观测），但它把后续所有搜索侧改进从「争论」变成「可测」。

### 5.3 P2-36 —— 根因比原记录更准，且**不构成与 §7 的冲突**

astv2 记的是现象（「探索/变异通道变量越界 5/6」）。本轮定位到根因：**「生效变量集」在 v51 内部有两个出口，对同一语义给出不同答案。**

`config.py:297-300` 的 `allowed_variables` 带兜底（`resolved.variables` 为空时回落 `var_weights` 键）；`tree_gen.py:253` 的 `_unbiased_cfg` 直接读 `resolved_scope.variables`，**无兜底**。实测（`tmp/probe_p236_varsplit.py`）：

```
[1] 默认 TreeGenConfig()                   → 两个访问器分叉（None vs 6 变量池）
[2] var_weights={"CLOSE": 1.0}   (软偏置)   → 分叉：None vs ['CLOSE']；_unbiased_cfg 落到默认 6 变量池 → 越界 5/6
[3] var_allowlist={"CLOSE"}      (硬闭集)   → ✅ 一致
[4] scope=ScopeSpec(variables=…) (硬闭集)   → ✅ 一致
```

两点结论：

1. **硬闭集入口下双道闸是闭合的** —— 所以 §7 那句「注入的 population 不会绕过契约 7」**结论正确**，只是需补限定：**仅在硬闭集入口下**。两份文档不冲突，是各看到不同侧面（§7 看 B 正确性，astv2 量化 A 效率损失）。
2. **真缺陷是「一个语义一个名字」被违反**（AGENTS.md 明令）——「生效变量集」两个出口。修法二选一：`_unbiased_cfg` 改用 `cfg.allowed_variables`，或正式把 `var_weights` 的聚焦能力废止、归一到 `scope.variables`。**须先拍板哪条是合法入口**。

按 astv2 §0.5 的分类，`var_weights` 属**软偏置**（契约 A），不紧急；`var_allowlist` / `scope` 属**硬边界**（契约 B），已完好。

> **✅ 收口（2026-10-08 v9）**：拍板 = **修法一** —— `_unbiased_cfg` 改用 `cfg.allowed_variables`
> （「生效变量集」单一出口），`gp/v51` 不动（冻结层），**`gp/v52b` 与 `gp/v53` 已修**（各 ~2 行）。
> 定向实测（`tmp/probe_p236_v53_vs_v52b.py`，触发条件 = `weights` 声明函数集 + `var_weights={'CLOSE':1.0}`）：
> - **修前**：v52b 探索通道原始产物越界 **5/6** 且**进入评估**（91 棵中含 5 个越界变量 ——
>   该洞自 v51 起三代同构复制，验证侧 `SyntaxConstraint` 只查函数名故无人拦截）；
>   v53 生成侧同洞、由第二道闸（`ScopeFacts.violations` 查变量闭集）兜住（进入评估零越界）。
> - **修后**：v52b / v53 生成侧与验证侧**全部零越界**。
> - **随机流安全**：`random.choices(k=1)` 恒消耗一次抽样（实测）⇒ 非软偏置配置
>   （`var_allowlist`/`scope.variables`，两出口恒等）**逐位不变**，v52b↔v52 镜像与
>   v53 同 seed 复现基线均不破。
> - **回归**：`test_unbiased_cfg_respects_variable_fallback` + `test_engine_softbias_scope_closed_end_to_end`
>   （v52b / v53 各两条；**P2-36 自 v51 立项以来首条定向用例**）。
> - **教训（跨代复制纪律）**：组件化复制会复制代码但不会复制审查 —— 挂账随复制扩散了三代。
>   新规：复制生成新一代引擎时，必须显式过一遍上一代的挂账清单（逐条判定"已修 / 仍存在 / 因换代失效"）。

### 5.4 P2-31 —— 需要更正 astv2 的归因

astv2 把 `gp/v51/engine.py:175` 列为 P2-31 的位置之一。两点实测出入：

- **行号已漂移**：`engine.py:175` 现为注释分隔行，无相关内容。
- **v51 从未接线**：`is_frequent()` / `get_avoidance_weight()` 在 `utils/gp/` 下**零命中**；全库消费点只有 `mcts/v1` 与 `mcts/v2`。

即：v51 **不是这个缺陷的受害者，是「未接线」**。这不改变 P2-31 本身的定性，但把它记成 v51 的问题会让修复优先级失真。**建议 astv2 侧更正该行的位置列表**（决定权在 astv2 文档，此处只记录）。

### 5.5 结构性观察：代际循环之间**没有钩子点**

`run()` 里 migrate / direction / motif / archive 是硬编码调用顺序，没有 stage 列表。证据在 gp/v6（AURORA）：它从 **v5 复制**（`v5/engine.py` → `v6/engine.py` 删 163 行），`AURORAEngine` 直接**整体覆写 `run()`**——因为「灭绝事件」这种周期性生命周期事件在 12 个槽位里无处安放（`next_generation` 是**每岛每代**调用，灭绝周期是 30 代）。

这说明 §6 的 C/D 只是半程：完整形态是**把 `run()` 的硬编码顺序换成 `GenerationStep` 协议列表**。代价与验收见 §6 Phase 3。**本轮不建议做**（收益是纯架构，无度量口径），但记录在此以免后续重复讨论。

### 5.6 ast v2 侧核验：独立性与完善度（**为判定 v51 的 Phase 0/1 能否落地**）

> **本节不评估 ast v2 本身**（那是 《astv2升级v3设计方案.md》卷 II-A 的职责）。核验它的**唯一目的**是回答一个问题：§6 的 Phase 0（CI 前置）与 Phase 1（静态检查）**能不能真的落地**。
> 探针：[tmp/probe_ast_independence.py](tmp/probe_ast_independence.py)，2026-10-02 实测。

#### 独立性：基本达成 ✅，三个尾巴

| 检查 | 结果 |
|---|---|
| `utils/ast/v2/*.py` 项目内出向依赖 | **越界依赖数 = 0**。6 个实质文件 + `__init__` 全部只走包内相对导入 |
| 主线消费端深路径违规 | **零**（`core`/`factor`/`signals`/`gp`/`mcts`/`notebook`/`pms`/`demo`/`template` 全部经顶层） |
| 契约面 `__all__` | **29** 名与实际导出**零差异**（2026-10-02 起 28→29，新增 `spec_param_layout` 读声明唯一口径） |

三个尾巴：

1. **`utils.ast.constraints` ↔ `utils.ast.v2` 包级循环** —— `constraints.py` 反向 import v2；`surgery.py` / `signature.py` 无。**当前文件级无环**（v2 核心只有 `regression_test.py` 碰 constraints，测试不算核心），故不炸。但 astv2 P1-10 定了「constraints 属外部层、不进核心」——那么「外部层」实际并不独立于核心。**这是雷，不是 bug**：一旦 `dsl.py` 想内建类型检查，环就闭上。
2. **契约面纪律靠自觉** —— 7 个子模块 import 后自动成为包属性，`from utils.ast.v2 import dsl` **照样可用**。零违规是当前事实，**不是机制保证**（astv2 §0.5 提的「第三条腿」仓库扫描断言尚未做）。
3. **`utils/` 缺 `__init__.py`** —— 全库唯一缺失的一层，**是 astv2 P1-8 的根因**（见下）。

#### 完善度：功能完善，验证层近乎裸奔

**功能层站得住**：90 原语全池可求值；**回归套件 34/34 全通过**（32 条存量 + Phase 0d 新增 2 条守卫）；三轮 numba 化 7448 条逐位对拍零差异；导入层干净。

**验证层（实测）**：

| 项 | 状态 |
|---|---|
| 8 个静态护栏（mypy / ruff / pyproject / pre-commit / CI） | **全部缺失** 🔴 |
| 回归套件 pytest 收集 | ✅ **已修同日**（commit `655aefe`，Phase 0-1 落地）：收集 0 → 34，34 passed。**本行原记「ERROR，零测试收集」，写于修复前** |
| 探针入库 | `git ls-files tmp/` → **0 个** 🔴 |
| 原语覆盖 | 15/90 = **16.7%** |
| 发布目录残留 | `utils/ast/v2/tmp/` **12 个脚本** + `审核报告.md` **61 KB** 🔴 |
| `requirements.txt` | 缺 numba / ta-lib / openpyxl / jinja2 🔴 |

#### 顺带定位了 astv2 P1-8 的**根因**（文档只记了症状）

```
ModuleNotFoundError: No module named 'ast.v2'; 'ast' is not a package
```

pytest 默认 `prepend` 导入模式从测试文件往上找**第一个没有 `__init__.py` 的目录** —— 停在 `utils/`，把 `utils/` 塞进 `sys.path`，模块遂被当作 `ast.v2.regression_test` 导入；此时 `ast` 撞上 **pytest 自己已导入的标准库 `ast`** → 不是包 → 报错。

**修法一行**：补 `utils/__init__.py`（或根 `conftest.py` + `--import-mode=importlib`）。

> ⚠️ 附带隐患：`utils/ast` 这个包名**本身就撞标准库 `ast`**。今天没出事是靠 `sys.path.insert(0, repo_root)` 走完整路径 `utils.ast`；一旦谁 `cd utils && python ast/v2/...` 就会踩到。

#### 对 v51 的意义

> **ast v2 是"独立达标、完善不足"，而不足之处与 v51、与 MCTS v2 是同一个病：验证层没建起来。**

这不是三个模块各自的缺陷，而是**仓库级缺一组基础设施**：`utils/__init__.py` + 静态检查配置 + 入库的回归套件 + 完整 `requirements.txt`。**故 §6 的 Phase 0 应按仓库级做一次，不要三个模块各补一遍。**

---

## 6. 提案与推荐顺序

> **总判断：不重构。** 结构是对的，问题在验证层。重构会动到已经工作正常的东西，去解决一个工具能更好地解决的问题。
> **2026-10-02 补记**：结论不变，但清单扩容——新增 **Phase 0**（**仓库级**基础设施，见 §5.6）、**提案 E′**（失败可观测性），并给 E 加一条硬约束（**必须入库**）。

### A. 加类型检查（最高杠杆，一次性解决 P-3 全部**三**断裂点）

```bash
mypy --strict utils/gp/v51/      # 或 pyright
```

零架构改动。**建议先「只报告不阻断」跑一遍**，把 v51 现有类型问题摸清楚再决定修哪些 —— 避免一次性引入大量改动。

配套：新增 `mypy.ini`（或 `pyproject.toml`）+ `requirements.txt` 加一行。

### B. 协议从「注释」变「可执行契约」

1. 12 个 Protocol 全部补 `@runtime_checkable`（当前 **6 个没有**：`selection` / `operators`×2 / `evaluator`×3）
2. 引擎构造末尾加断言段：逐个 `isinstance(comp, XxxProtocol)`
3. **必须补一条手写属性断言** —— `runtime_checkable` 不校验属性存在（`global_best` / `best_pool` 它都查不出）；`@property` 形态它**现在查得出了**（`runtime_checkable` 对 property 做 `hasattr`，协议侧已是 `@property`，故 P-3① 已撤销）
4. 断言清单按 §4/P-3 收敛为 **3 条**：`global_best` / `best_pool` 补协议声明 + 改 `engine.py:264,390` 读 `stagnant_gens` 而非私有名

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

**硬约束：必须进版本控制。** `tmp/` 在 `.gitignore` 里（astv2 P2-33 实测 `git ls-files tmp/` 返回 0），放 `tmp/` 等于没做。

### E′. 失败可观测性（2026-10-02 新增，来自 astv2 P2-35）

给评估失败装计数器，让「系统性失败」与「搜索质量差」可区分。

```python
# 评估失败分类计数：{异常类型: 次数} + 失败样本（表达式签名 top-N）
# 挂在 evaluator.evaluate_individual 的 5 个 return -999.0 分支上
```

- 出口：`summary()` 与 `to_search_report()` 附带失败率；失败率超阈值时 `run(verbose=True)` 打警告
- **零行为变更**：计数器不参与搜索、不影响 fitness、不影响 `SearchReport` 口径
- 价值：这是后续**一切**搜索侧改进（尤其 Phase 3 的重构）唯一的度量口径

### Phase 0（2026-10-02 新增，**仓库级**，来自 astv2 §1.2 + §5.6 核验）

**做一次，全仓库受益，不要三个模块各补一遍。** 四件事：

| # | 内容 | 依据 |
|---|---|---|
| 0-1 | 补 `utils/__init__.py`（全库唯一缺失的一层） | **astv2 P1-8 的根因**：不补则回归套件永远无法被 pytest 收集 |
| 0-2 | `requirements.txt` 补 `numba` / `ta-lib` / `openpyxl` / `jinja2` + `requirements-lock.txt` | astv2 §1.2：现状是**任何解释器升级都无法复现环境** |
| 0-3 | 静态检查配置（`pyproject.toml` 或 `mypy.ini`）+ `.pre-commit-config.yaml` | §4/P-1 是 v51 的根因，而它同样是仓库级 |
| 0-4 | CI（`.github/workflows`）—— **必须在 0-1/0-2/0-3 之后**，否则建在装不出来的环境上 | — |

**零行为变更。** 0-1 与 0-2 是 0-3/0-4 的前置，顺序不能颠倒。

> 0-1 顺带修掉一个隐患：`utils/ast` 包名撞标准库 `ast`，补 `__init__.py` 后包名解析才有确定语义（详见 §5.6）。

### 推荐顺序

| 阶段 | 内容 | 架构风险 | 行为变更 |
|---|---|---|---|
| **Phase 0** | **仓库级**基础设施：`utils/__init__.py` · 依赖声明 · 静态检查配置 · CI（§5.6） | 零 | 零 |
| **Phase 1** | **A + B + E + E′** | 零 | 零 |
| **Phase 2** | 「生效变量集」出口收敛（§5.3）· `surgery` 公共 API（**会破 v51 六个 import 点**） | 中（契约面） | 可能 |
| **Phase 3** | C + D + `GenerationStep`（§5.5，**待定**） | 高（改核心路径） | 可能 |

理由：

- **Phase 0** 是**仓库级**的，v51 / ast v2 / MCTS v2 三方共用（§5.6 的结论：三者同病——验证层没建起来）。**一次做完，不要各模块各补一遍。**

- **Phase 1** 零架构风险、零行为变更，能把当前 8/10 变成 10/10 并**永久防退化**；其中 E′ 提供后续一切改进的度量口径。
- **Phase 2** 是契约面收敛，须过兼容性闸门四项。其中 `surgery` 那条**必须先 grep 全库调用点**（v51 6 处 + mcts 3 处 + orchestrator 1 处 + 冻结层 v5/v6），分清「主线 / 冻结层 / 文档示例」。
- **Phase 3** 是真重构，收益是「架构更纯粹」而非「修 bug」—— 应先确认现有痛点值得付这个代价。

---

## 7. 已排除的顾虑

以下都**不是**问题，记录以免后续重复讨论：

| 顾虑 | 实测结论 |
|---|---|
| 「引擎用了 `isinstance` 钉死实现」 | **零处**，引擎不钉死任何实现类 |
| 「组件互相耦合、难拆」 | **零**。星型拓扑，仅 `engine.py` 聚合，各组件只依赖 `config` |
| 「新增策略要改引擎」 | 不用。12 个构造参数覆盖全部策略位 |
| 「注入的 population 会绕过契约 7 双道闸」 | 不会。`engine.py:168-169` **主动继承** `constraint_manager`，设计细节考虑得很细。**限定：硬闭集入口（`var_allowlist` / `scope`）下成立**；软偏置入口 `var_weights` 另有一处分叉，见 §5.3 |
| 「组件有硬编码默认值」 | 无。全部走 `EvolutionConfig`（2026-08-31 已修 `0.3/0.5` 静默覆盖用户配置那一处） |
| 「v51 也有频繁子树监控问题（astv2 P2-31）」 | **不是**。v51 从未接线该监控，全库消费点只在 `mcts/v1` 与 `mcts/v2`，见 §5.4 |

---

## 附录：证据与复现命令

```bash
# 统一前置
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export NUMBA_CACHE_DIR="$TEMP/nbcache-ft2"
export NUMBA_CACHE_LOCATOR_CLASSES='numba.core.caching.UserProvidedCacheLocator'

# 回归套件（改任何东西后必跑）
python utils/ast/v2/regression_test.py            # 期望 34/34 通过（32 存量 + 2 守卫）
#   [更正] 原写 26/26 → 32/32 → 现 34/34（Phase 0-1 与 Phase 0d 两批各推一次）
#   ✅ pytest 路径现可用（Phase 0-1 已修 P1-8：补 utils/__init__.py）

# §3.1 验证机制缺失
ls mypy.ini pyproject.toml setup.cfg ruff.toml .pre-commit-config.yaml .github/workflows 2>&1

# §3.2 可替换性实测（10 个组件逐个替换）
python tmp/probe_v51_replaceable.py

# §3.3 引擎访问注入组件的成员
grep -n 'best_tracker\.\w\+\|stagnation_detector\._' utils/gp/v51/engine.py
grep -c 'isinstance' utils/gp/v51/engine.py       # 期望 0

# §4.2 population.py 规模
python -c "import ast,sys; [print(f'{n.name}: {n.end_lineno-n.lineno+1} 行') for n in ast.walk(ast.parse(open('utils/gp/v51/population.py',encoding='utf-8').read())) if isinstance(n,ast.FunctionDef)]"

# ── 以下为 2026-10-02 交叉轮新增 ────────────────────────────────

# §3.3 撤销 P-3① 的依据（协议侧本就是 @property）
sed -n '41,42p' utils/gp/v51/tracking.py
python tmp/probe_protocol_sigs.py          # 打印全部 Protocol 精确签名

# §5.1 P2-20：v51 对 utils.ast.surgery 私有名的 import 点（6 处）
grep -rn 'from utils.ast.surgery import' utils/gp/v51/ utils/mcts/v2/ utils/search/

# §5.1 P2-35：v51 侧静默 -999 的 5 个分支
grep -n 'return -999.0' utils/gp/v51/evaluator.py

# §5.1 P2-31：v51 从未接线频繁子树监控（预期 gp/ 下零命中）
grep -rn 'is_frequent\|get_avoidance_weight' utils/gp/ ; echo "exit=$?  # 预期 1=零命中"

# §5.3 P2-36：「生效变量集」两个出口的分叉实测
python tmp/probe_p236_varsplit.py

# §5.4 P2-31 行号漂移确认（engine.py:175 现为注释分隔行）
sed -n '175p' utils/gp/v51/engine.py

# §6 Phase 0 前置：依赖声明缺口
grep -Ei 'numba|ta-lib|ta_lib|openpyxl' requirements.txt ; echo "exit=$?  # 预期 1=全缺"

# §5.6 ast v2 独立性与完善度（出向依赖/契约面/验证资产/护栏/P1-8 根因）
python tmp/probe_ast_independence.py

# §5.6 P1-8 根因：utils/ 是全库唯一缺 __init__.py 的一层
python -m pytest utils/ast/v2/regression_test.py --collect-only -q 2>&1 | tail -3
#   → 预期 ERROR: No module named 'ast.v2'; 'ast' is not a package
ls utils/__init__.py utils/ast/__init__.py utils/ast/v2/__init__.py 2>&1

# §5.6 尾巴 2：契约面纪律靠自觉（子模块仍可深路径导入）
python -c "import utils.ast.v2 as A; print(hasattr(A,'dsl'))"   # → True = 可绕过顶层
```

> 探针脚本存 `tmp/`（已 gitignore）——**这正是提案 E 的硬约束来源**（astv2 P2-33：`git ls-files tmp/` 返回 0，验证资产与被验证对象同生共死于一个被忽略的目录）。`tmp/` 目录对 Python 进程**不可写**（ACL 限制），写文件需在会话工作区根下建临时子目录。
>
> **Windows 运行提醒**（2026-10-02 实测踩到）：`probe_v51_replaceable.py` 打印 ✅/❌，在默认 GBK 编码下 `UnicodeEncodeError` 直接崩，须 `PYTHONUTF8=1` 或 `chcp 65001`。
