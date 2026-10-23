# GP v52 组件化演进方案 —— 组件切换组合不同 GP 算法

> 建档：2026-10-07
> 补记：2026-10-07 同轮新增 §9（**备选终态 X1：统一变换管线**，激进路线，含与 S2+S3 的衔接）、§3.5（配方工厂）、§7-D7（路线拍板）、§8 排除项 X2/X3。
> **定位**：在 v52（AST v3 原生引擎，2026-10-07 波二建成）现有组件化架构上，回答一个问题——
> **如何做到"只换组件、不改引擎"，就能组合出不同的 GP 算法**。
> **与既有文档的关系**：
> - 《gp升级方案.md》（2026-09-30）：v51 架构评估，结论"结构是对的，问题在验证层"。本文**承接其三条结构观察**——P-2（编排权在 population 不在引擎）、P-3（协议面 8/10）、§5.5（无代际钩子），把它们从"问题清单"转成"面向算法组合的演进方案"。对象已从 v51 换成 v52（两者同构，行级差异见波二提交 `816e8c2`）。
> - 《astv2升级v3设计方案.md》：AST 换代背景，已完成，本文不涉及。
> **体例**：结论附依据；实测条目注日期与复现路径；待拍板项集中在 §7。

---

## 0. 读法

§1 定义"组合出不同 GP 算法"的四个层级；§2 是现状解剖（哪些是实测、哪些已通）；§3 是四个子方案（S1~S4，与层级对应）+ 配方工厂（§3.5）；§4 是组合食谱（算法 = 组件排列组合的对照表）；§5 过兼容性闸门；§6 分期与验收；§7 待拍板决策；§8 已排除项；**§9 是备选终态 X1（统一变换管线）——比 S2+S3 更彻底的单层机制，及其与演进路线的衔接**。

**只关心"做什么"读 §3+§6；只关心"能组合出什么"读 §4；在"演进式 vs 直达式"之间犹豫读 §9。**

---

## 1. 目标：四个组合层级

"换组件组合出不同 GP 算法"不是一件事，是四件粒度不同的事：

| 层级 | 组合的算法差异在 | 典型算法族 | 现状 |
|:--|:--|:--|:--|
| **L1 算子级** | 选择/交叉/变异/过滤器 | 锦标赛↔ε-Lexicase、年龄惩罚、岛屿模型、算子配比、motif 注入 | ✅ **今天已通**（纯 DI 注入，见 §2.2） |
| **L2 代际方案级** | "下一代怎么产生" | 稳态（steady-state）、(μ+λ)、(μ,λ)、精英策略变体 | ❌ 须整体替换 `PopulationManager`（§2.3-A） |
| **L3 生命周期级** | "代与代之间发生什么" | AURORA 式灭绝事件、周期性多样性注入、暖启动调度 | ❌ 须覆写 `run()`（§2.3-B） |
| **MO 多目标** | 适应度本身是一组目标 | NSGA-II 式 Pareto 前沿搜索 | ❌ 标量适应度假设贯穿全链（§2.4） |

**用户拍板（2026-10-07）：四个层级全部纳入本方案。** MO 切口最深，单独成子方案（§3.4），分期排最后（§6）。

---

## 2. 现状解剖（2026-10-07 实测自 `utils/gp/v52/`）

### 2.1 DI 矩阵（12 注入点，与 v51 一一对应）

| # | 组件 | Protocol 所在文件 | 缺省 | 实测可替换（v51 时代数据，见注） |
|---|---|---|---|---|
| 1 | `evaluator` | `evaluator.py` | 必传 | — |
| 2 | `fitness` | `evaluator.py` | 必传 | — |
| 3 | `quick_filter` | `evaluator.py` | `RegexQuickFilter` | ✅ |
| 4 | `selection` | `selection.py` | 按 config 二选一 | ✅ |
| 5 | `crossover` | `operators.py` | `DefaultCrossoverOperator` | ✅ |
| 6 | `mutation` | `operators.py` | `MutationPipeline` | ✅ |
| 7 | `island_manager` | `island.py` | 按 `num_islands` | ✅ |
| 8 | `motif_library` | `motif.py` | 按 `motif_enabled` | ✅ |
| 9 | `stagnation_detector` | `stagnation.py` | `StagnationDetector` | ❌ 引擎读私有名 `_stagnant_gens`（`engine.py:317,456`） |
| 10 | `direction_tracker` | `tracking.py` | `DirectionTracker` | ✅ |
| 11 | `best_tracker` | `tracking.py` | `BestTracker` | ❌ 引擎读协议未声明的 `global_best`/`best_pool`（`engine.py:342,448,452`） |
| 12 | `population_manager` | `population.py` | `PopulationManager` | ✅ |

> 注：可替换性 8/10 是 2026-09-30 在 **v51** 上的实测（《gp升级方案.md》§3.2）；v52 引擎编排与 v51 同构（`engine.py` 行数 419=419，差异仅在 AST 换源与失败计数器），结论沿用，Phase A 会在 v52 上重测固化。

### 2.2 L1 今天已可组合的算法（纯注入，零改码）

| 算法变体 | 注入/配置 |
|---|---|
| 经典代际 GP | 默认 |
| 岛屿模型（环形迁移） | `num_islands>1`，迁移周期/人数走 `EvolutionConfig`；换拓扑 = 注入自定义 `IslandStrategy` |
| ε-Lexicase | `selection=LexicaseSelection(epsilon=...)` 或 `EvolutionConfig(lexicase=True)` |
| 年龄惩罚 | `age_enabled=True, age_penalty_lr=...` |
| 算子配比变体 | `MutationPipeline(subtree/param/logic/insert_cond 四路权重)` |
| 自适应概率（AW-MEP 式） | `StagnationDetector`（逐代调交叉/变异率） |
| 构件块注入 | `motif_library`（`motif_enabled=True`） |
| 多样性精英配额 | `elite_max_per_sig`（按结构签名限每方向精英数） |
| 结构多样性去重池 | `diversity=契约5 DiversitySpec` 注入 `BestTracker` |

### 2.3 三个结构缺口

#### 缺口 A（P-2）：代际编排权在叶组件，不在引擎

`run()` 的示意图声称 `selection → crossover → mutation` 在引擎层汇合，**实际全部发生在 [population.py](utils/gp/v52/population.py) `next_generation`（约 121 行）内部**：

```
next_generation 内部焊死的编排：
  排序 → 精英段（含 27 行签名配额算法，纯算法却坐在叶组件里）
      → while 三分支（r<cp 交叉 / r<cp+mp 变异 / 否则克隆），即产即评
      → 随机注入（替换最差非精英）→ 截断返回
```

后果：**"算法长什么样"由 `PopulationManager` 整体决定**。想换稳态 GP / (μ+λ)，注入 `selection`/`crossover`/`mutation` 都没用——必须整体替换 `PopulationManager`，并被迫重写精英、注入、评估、约束过滤这些**与算法无关的管道义务**。槽位粒度太粗：一个槽位混了"算法决策"与"管道义务"。

#### 缺口 B（§5.5）：代际之间没有钩子点

`run()` 的 `2a stagnation → 2b 逐岛进化 → 2c migrate → 2d direction → 2e motif → 2f best → 2g archive` 是硬编码顺序。既有证据：gp/v6（AURORA）从 v5 复制后**整体覆写 `run()`**，因为"每 30 代一次灭绝事件"在 12 个槽位里无处安放（`next_generation` 是每岛每代调用，灭绝周期是跨岛的 30 代）。凡差异在**生命周期**而非**算子**的算法，组件切换天然走不通。

#### 缺口 C（P-3）：协议面未闭合

§2.1 的两个 ❌ 是硬伤：按协议字面实现 `StagnationStrategy`/`BestTrackerProtocol`，引擎运行即 `AttributeError`。另有：

- `selection`/`operators`/`evaluator` 三个文件的 6 个 Protocol **未标 `@runtime_checkable`**（其余 5 文件已标）；
- 两处 `getattr` 隐式契约（`population.constraint_manager`/`evaluation_count`，`engine.py:194-199,377`）——不崩但属协议外静默使用；
- P-4 两个死协议方法（`IslandStrategy.enabled` 引擎从不调用、`MotifStrategy.size`）——协议声明了引擎不用的东西，该删。

### 2.4 MO 的切口分析：标量适应度链

多目标不能只加一个组件——标量假设贯穿全链（2026-10-07 逐环核实）：

```
Individual.fitness: float（config.py:441）
  → evaluate_individual 返回 float（evaluator.py:116-193）
  → PopulationManager._fitness_array 1D 标量数组（population.py:261-263）
  → next_generation 排序/精英/最差替换 全部按标量
  → BestTracker 排序池 + global_best 标量比较（tracking.py:126,142,145）
  → StagnationDetector.update(best_fitness: 标量)
  → LexicaseSelection 的 2D fitnesses 分支（selection.py:88-99）是**死路**——
    _fitness_array 恒产 1D，多 case 数据无路进入
```

**结论：MO 必须作为"附加层"设计，标量链一寸不动**（方案见 §3.4），否则破兼容的半径不可控。

### 2.5 消费面现状（兼容性闸门①的输入）

- `GPEngineV52` 在 **ft2 库内零业务消费端**（2026-10-07 grep：仅 `__init__.py` 导出 + docstring 示例）；真实消费面 = **外部项目 AI_tez2**（2026-10-07 对照实验在用）+ 用户脚本。
- **v52 暂无入库回归/冒烟**（波二验证脚本在 `tmp/`，未入库）——对齐《gp升级方案.md》提案 E 的硬约束"必须进版本控制"，本方案 Phase A 一并补上。
- 附带登记：`v52/__init__.py:22` docstring 引用的 `gp/v52/升级不兼容.md` **不存在**（v51→v52 复制 docstring 时带入的死引用），Phase A 顺手修正。

---

## 3. 方案设计（S1~S4）

> 总原则：**默认装配 = 现状的逐位镜像**。用户不传任何新参数时，每条路径的 rng 消耗顺序、评估次数、报告字段与今天**逐位一致**（对齐 `sample_call` rng 顺序是兼容基线的既有纪律）。新能力全部走"尾部可选参数 + 默认装配"。

### 3.1 S1 —— 协议面闭合（L1 补齐，零行为变更）

| # | 动作 | 位置 |
|---|---|---|
| S1-1 | `BestTrackerProtocol` 补声明 `global_best` / `best_pool`（`@property` 形态，与具体类一致） | `tracking.py` |
| S1-2 | 引擎改读公共名：`self.stagnation_detector._stagnant_gens` → `stagnant_gens`（协议已声明，一行级） | `engine.py:317,456` |
| S1-3 | 6 个 Protocol 补 `@runtime_checkable`（`selection`/`operators`/`evaluator`） | 三文件 |
| S1-4 | 引擎构造末尾加协议断言段：逐组件 `isinstance(comp, XxxProtocol)`，**启动即失败**而非跑到 210 行才崩；属性存在性补手写断言（`runtime_checkable` 不查属性语义，此教训见《gp升级方案.md》§6-B） | `engine.py` |
| S1-5 | 删两个死协议方法（`IslandStrategy.enabled`、`MotifStrategy.size`），注释留痕 | `island.py`、`motif.py` |
| S1-6 | **op_probs 显式通道**（提案 D）：`stagnation_detector.update()` 产出的动态概率不再经 `dataclasses.replace(s_cfg, ...)` 夹带，`EvolutionConfig` 回归只读静态配置；`next_generation` 增加显式 `op_probs` 形参（默认 None = 用 config 静态值，行为不变） | `engine.py:280-294`、`population.py` |
| S1-7 | v52 可替换性探针 + 冒烟**入库**为 `utils/gp/v52/regression_test.py`（对齐 v2/v3 惯例）；断言必须含"自定义方法真被调用"（防"注入了没被用"假阳性，方法论见《gp升级方案.md》§3.2 注记） | 新建 |
| S1-8 | 顺手修正 `__init__.py:22` 死引用 | `__init__.py` |

### 3.2 S2 —— 代际方案拆分（L2 核心）

把 `next_generation` 的 121 行拆成**四个正交策略**，`PopulationManager` 退化为"组装四策略 + 承担评估/过滤管道"：

```
                        ┌────────────────────────────────────┐
                        │  PopulationManager（管道义务）       │
                        │  约束检查 / quick_filter / 评估计数   │
                        │  / 失败计数 / parsimony 惩罚          │
                        └──┬───────┬───────┬───────┬─────────┘
                           ▼       ▼       ▼       ▼
                      ElitePolicy  Offspring   Survivor  Injection
                                     Generator   Policy    Policy
                      谁免死进      子代怎么造   亲代+子代  随机新血
                      下一代        （消费       谁留下    怎么进
                      （含签名配额）  选择/交叉/           （替换最差
                                     变异三算子）           非精英）
```

**四个 Protocol（草案签名，§7-D1/D2 待拍板）：**

```python
class ElitePolicy(Protocol):
    def select_elites(self, sorted_pop, elite_count, config) -> List[Individual]: ...

class OffspringGenerator(Protocol):
    def generate(self, sorted_pop, n_offspring, *, selection, crossover, mutation,
                 ctx: 'OffspringContext') -> List[Individual]: ...
    # ctx 携带 rng / tree_config / gen / op_probs / check / evaluate 回调
    #（评估与约束过滤以回调注入 = 管道义务留在 PopulationManager，生成器只管"造"）

class SurvivorPolicy(Protocol):
    def select(self, elites, offspring, parents, target_size, config) -> List[Individual]: ...

class InjectionPolicy(Protocol):
    def apply(self, new_pop, elite_count, *, tree_config, rng, gen,
              check, evaluate) -> List[Individual]: ...
```

**默认实现四件套 = 现状逐位镜像**：`TopFitnessElite`（含签名配额分支）/ `ThreeBranchOffspring`（v5 三分支语义）/ `GenerationalSurvivor`（精英+子代全换）/ `ReplaceWorstInjection`。

**parity 验收线（硬性）**：同 `random_seed` 下，默认四件套装配跑出的 `best_fitness`、`evaluation_count`、逐代 best 序列与当前 `next_generation` **逐位一致**。风险点与对策：拆分重组时 rng 消耗顺序必须保持现状（`fill→elite→逐子代三分支→注入`），对策是生成器只重排"代码归属"、不重排"调用时序"。

**组合示例（拆完后纯注入可得）**：

| 算法 | 装配 |
|---|---|
| 稳态 GP | `SteadyStateSurvivor`（子代只替换最差 k 个亲本）+ `NoInjection` |
| (μ+λ) | `PlusSurvivor`（亲代∪子代取 top μ） |
| (μ,λ) | `CommaSurvivor`（仅子代取 top μ，精英走 ElitePolicy 另行豁免） |
| 纯爬山/无交叉 | `MutationOnlyOffspring`（现成的算子级组合升格为代际级） |

### 3.3 S3 —— GenerationStep 钩子列表（L3）

把 `run()` 的 2a~2g 硬编码顺序换成**有序 step 列表**，每个 step 是一个实现 `GenerationStep` 协议的对象：

```python
class GenerationStep(Protocol):
    name: str
    def __call__(self, ctx: GenerationContext) -> None: ...

@dataclass
class GenerationContext:            # 每代重置的可变上下文
    gen: int
    islands: List[List[Individual]]
    op_probs: Dict[str, float]      # S1-6 的显式通道，顺路在此落地
    # 引擎服务引用：population / best_tracker / direction_tracker /
    # motif_library / archive / stagnation_detector / failure_counter
```

**默认 step 列表 = 现状 2a~2g 的逐位镜像**：

```
[StagnationStep, EvolveIslandsStep, MigrateStep,
 DirectionStep, MotifStep, BestTrackStep, ArchiveStep]
```

引擎 `run()` 收敛为：`初始化 → for gen: for step in steps: step(ctx) → 收尾报告`。**自定义生命周期事件 = 往列表里插一个 step**（例：AURORA 式灭绝 = `ExtinctionStep(every=30)` 插在 `MigrateStep` 后；暖启动 = `WarmRestartStep`）。列表可整体注入（`GPEngineV52(..., steps=None)` 默认装配），也可在默认列表前后追加。

**边界纪律**：step 只编排"代际之间"的事；代内（子代怎么造）仍归 S2 四策略——两层不互相越权。verbose 打印与计时不进 step，留在引擎（它们是观测不是算法）。

### 3.4 S4 —— 多目标附加层（MO，切口最深，放最后）

**设计定调：标量链一寸不动，多目标走附加通道。**

| # | 设计点 | 内容 |
|---|---|---|
| S4-1 | `Individual` 加可选字段 `objectives: Optional[tuple] = None`（纯附加，不参与标量计算） | `config.py` |
| S4-2 | 新增可选注入件 `objectives: Objectives = None`（协议：`compute(panel) -> tuple[float, ...]`，与 `fitness` 并列注入；为 None 时全库路径与今天逐位一致） | `evaluator.py` |
| S4-3 | 评估编排附加一行：`objectives` 存在时随 `fitness` 一并记录到个体（标量 `fitness` 仍由 `fitness.compute` 产出，作为日志/停滞检测/报告的**聚合排序键**） | `evaluator.py` |
| S4-4 | NSGA-II = **S2/S3 框架内的一组策略件**：`ParetoFrontElite`（非支配排序取精英）+ `CrowdingSurvivor`（拥挤度保持多样性）+ `RankCrowdingTournament`（选择按 rank+拥挤度）+ `ParetoTracker`（BestTracker 替换件，池内保持互不支配） | S2/S3 建成后纯新增文件 |
| S4-5 | `SearchReport`/归档照旧记标量 fitness；Pareto 前沿经 `ParetoTracker.top(k)` 出 | 不动契约2 |

**为什么不让 `fitness` 直接变向量**：§2.4 的链上一共 6 处标量假设，全改半径不可控；而"聚合标量 + objectives 附加"让 NSGA-II 的**全部算法差异落在可替换策略件里**——这正是本方案的目标形态（算法 = 组件组合）。代价：停滞检测/方向追踪仍看聚合标量（接受，它们是观测件不是选择压力）。

### 3.5 S5 —— 配方工厂（ergonomics 层，任意路线通用）

S1~S4 建成后，"手写十几行注入"会成为新的使用门槛。补一层**命名配方工厂**：

```python
# utils/gp/v52/recipes.py（新建）：每个配方 = 一个返回装配好引擎的工厂函数
def make_island_lexicase(evaluator, fitness, tree_config, **overrides) -> GPEngineV52: ...
def make_steady_state(evaluator, fitness, tree_config, **overrides) -> GPEngineV52: ...
def make_nsga2(evaluator, fitness, objectives, tree_config, **overrides) -> GPEngineV52: ...
```

**是工厂函数，不是配置 DSL**（不新造解释器——AST v2"解释权发散"的教训，§8 对配置 DSL 的排除继续成立）：配方内部就是普通的组件装配代码，用户从配方出发再用 `**overrides` 覆盖个别组件。§4 食谱表的每一行对应一个配方。**X1 路线（§9）下同样适用**，只是配方返回的是变换列表而非引擎参数。

---

## 4. 组合食谱（S1~S4 全部建成后）

| 想要的算法 | 注入这些 | 不碰 |
|---|---|---|
| 经典代际 GP | 全默认 | — |
| 岛屿 + Lexicase + 年龄惩罚 | `EvolutionConfig(num_islands=4, lexicase=True, age_enabled=True)` | 代码零改 |
| 稳态 GP | `SteadyStateSurvivor()` + `NoInjection()` | 引擎/算子不动 |
| (μ+λ) | `PlusSurvivor()` | 其余默认 |
| 灭绝-重启型（AURORA 式） | `steps=默认列表 + ExtinctionStep(every=30)` | 引擎不动 |
| NSGA-II | `objectives=MyObjectives()` + `ParetoFrontElite` + `CrowdingSurvivor` + `RankCrowdingTournament` + `ParetoTracker` | 标量评估链不动 |
| 语义交叉 GP | `crossover=SemanticCrossover()`（L1，今天已可） | — |

> 每一行配一个配方工厂函数（§3.5），用户从配方出发覆盖个别组件，不手写全量装配。

---

## 5. 兼容性闸门（AGENTS.md 四项，`utils/gp/v52` 在闸门清单内）

**① 调用点 grep**（2026-10-07 实测）：ft2 库内 `GPEngineV52` 零业务消费端；外部消费面 = AI_tez2 + 用户脚本。
→ S1 不动构造签名；S2 的四策略经 `PopulationManager(..., elite_policy=None, ...)` **尾部可选参数**注入；S3 引擎加 `steps=None` 尾参；S4 全附加。**用户侧显式自查项**：AI_tez2 若有直接调用 `population.next_generation(...)` 位置参数的地方，S1-6 加形参时需按尾部默认值兼容（设计已保证）。

**② 回测结果可比性**：Phase A/D 零行为变更；Phase B/C 的验收线 = 默认装配同 seed **逐位一致**（best_fitness / evaluation_count / 逐代序列）。不达标不合并。

**③ 失败形态**：所有新协议的违约形态 = **启动期显式报错**（S1-4 断言段），杜绝"静默退回默认实现"；parity 探针失败 = 硬报错附首处分歧代数。

**④ 回退成本**：v51 全程不动；v52 按 Phase 独立提交，每个 Phase 可单独 revert；默认装配逻辑与现状镜像，用户不传新参即走原路径。

---

## 6. 分期与验收

| Phase | 内容 | 风险 | 行为变更 | 验收 |
|:--|:--|:--|:--|:--|
| **A** | S1 全部（协议闭合 + op_probs 通道 + v52 回归入库） | 零 | 零 | 可替换性 **10/10**；v52 回归套件建起来并全绿；v2 44 / v3 55 / v4 11 / search 8 回归不退 |
| **B** | S2 四策略拆分 | 中（动 `population.py` 核心路径） | 默认装配须逐位 parity | parity 探针（同 seed 逐位一致）+ 纯注入组出稳态 GP、(μ+λ) 各冒烟一次 |
| **C** | S3 GenerationStep | 中（动 `run()` 编排） | 默认 step 列表须逐位 parity | parity 探针 + 自定义 step（灭绝事件样例）注入跑通 |
| **D** | S4 多目标附加层 | 低（附加层，不碰标量链） | 零（不传 `objectives` 时） | 标量路径回归不动 + NSGA-II 装配冒烟 + Pareto 前沿经 `ParetoTracker.top()` 出 |

**顺序理由**：A 先行——它是零风险且把"可替换性"从名义变成实测（B/C/D 的验收都依赖 A 建起来的回归套件）；B 在 C 前——L2 的四策略正是 MO（D）所需策略件的挂点，而 C 只动代际之间、与 B 正交；D 最后——依赖 B 的策略槽位。

> **路线分叉（§7-D7 待拍板）**：若拍板**直达 X1**（§9），则 Phase B/C 被"X1 一次性摊平"替代（Phase A 不变、Phase D 不变——MO 附加层在 X1 下同样成立）；若走**演进式**，X1 登记为终态，将来由"两层边界是否碍事"的实测决定要不要落到它。

---

## 7. 待拍板决策

| # | 决策点 | 选项 | 建议 |
|---|---|---|---|
| D1 | `next_generation` 拆几个策略 | ① 四策略（精英/繁衍/存活/注入）② 三策略（注入并入存活） | **①**：注入是"新血来源"、存活是"竞争规则"，语义不同；合并会让 (μ+λ)+注入 的组合表达不出来 |
| D2 | 繁衍器内评估管道的形态 | ① 回调注入（`ctx.check/ctx.evaluate`）② 繁衍器只产候选、统一批量评估 | **①**：保 rng/评估时序逐位 parity；② 更干净但评估顺序变了，parity 风险自担 |
| D3 | MO 适应度载体 | ① `Individual.objectives` 附加字段 + 标量 fitness 保留 ② `fitness` 直接向量化 | **①**（§3.4 论证；② 破链 6 处，半径不可控） |
| D4 | 阶段顺序 | ① A→B→C→D ② B/C 并行 | **①**：B/C 虽正交，但同时动 `population.py` 与 `run()` 会让 parity 失败时无法归因 |
| D5 | v52 回归套件位置 | ① 新建 `utils/gp/v52/regression_test.py` ② 并入 `utils/search/regression_test.py` | **①**（对齐 v2/v3 各带自家套件的惯例；search 套件只管契约层） |
| D6 | Phase 交付节奏 | ① 每 Phase 一次评审拍板再进下一 Phase ② 一次全做 | **①**（每个 Phase 的 parity 证据是下一个的开工前提） |
| D7 | **路线选择**（2026-10-07 新增，§9 写入后补的拍板项） | ① 演进式：S1→S2→S3→S4，X1 登记为终态 ② 直达式：S1→X1→S4，跳过 S2/S3 的中间形态 | **①**——理由同当初"不重构 v51"：X1 的增量收益（评估组件化、消灭分层纪律）真实但不 blocking；先把 L2/L3 能力拿到手，X1 留作有实测依据时的落点。若你认定两层机制终将是负担且接受一次性大 diff，选 ② |

---

## 8. 已排除项（记录以免重复讨论）

| 排除项 | 理由 |
|---|---|
| 重构/重写引擎 | 《gp升级方案.md》既定结论"结构是对的"继续成立；本方案全部走"拆分 + 附加"，不重写 |
| 配置文件声明式装配（YAML/字典描述算法） | 组合面用 Python 对象注入已足够表达；引入配置 DSL 是新造一层解读器（ast v2"解释权发散"的教训），不做 |
| `fitness` 向量化 | 见 §3.4（S4 用附加通道达成同目标） |
| 动 v51 / gp/v5 / gp/v6 | v51 冻结为对照基线；v5 冻结；v6（AURORA）是另一种算法范式，将来如需要可作为 S3 的**消费端**验证灭绝 step，不在本方案改动它 |
| **X2 函数组合子库**（无引擎，算法 = 纯函数复合 `fold(generation, pop0, budget)`） | 灵活性理论上限，但契约1（SeedSpec）/契约2（SearchReport）/契约6（archive）/orchestrator 的 SearchEngine 协议全部假定"引擎对象有 `run()`/`to_search_report()`"——走这条路等于推倒契约生态，而生态正是 GP↔MCTS↔LLM 接力的价值所在；边际灵活性收益抵不上生态断裂 |
| **X3 迁移 DEAP**（买不自建） | DEAP 内置 NSGA-II/稳态等，但我们的资产在别处：AST v3 引擎、numba 内核、SearchSpace 单出口、FailureCounter 可观测性、契约生态。用 DEAP 要么翻译树表示（丢 parity），要么只借算法骨架（表示层还得自己写，收益≈零） |
| 并行评估（`parallel_workers` 字段目前未接线） | 与本方案正交，单列议题；但 S2 的繁衍器回调形态**预留**了批量评估的演进空间（D2 选①不妨碍将来加批量路径）；X1 路线（§9）下它变成"换一个 Evaluate 变换"的事 |

## 9. 备选终态：X1 统一变换管线（激进路线，2026-10-07 补记）

> **本节性质**：比 S2+S3 更彻底的架构终态。**是否落地由 §7-D7 拍板**；本节把设计、收益、代价一次写清，避免后续重复讨论。
> **核心观察**：S2 的四策略（代内）和 S3 的 GenerationStep（代际）其实是**同一个抽象的两个实例**——都是"拿到种群和上下文，产出新种群"。X1 把这个观察推到底：只留**一种**插件。

### 9.1 设计

```python
class Transform(Protocol):
    """一切皆可插拔：算子、评估、存活、迁移、灭绝、追踪、归档。"""
    name: str
    phase: Phase          # PRODUCE / EVALUATE / SELECT / OBSERVE —— 装配期校验用
    def __call__(self, pop, ctx) -> pop: ...
```

算法 = 一个扁平的 Transform 列表；引擎缩成薄壳（装配校验 + 循环 + 报告，兑现 SearchEngine 协议）：

```python
# 经典代际 GP（默认配方，与现状逐位一致）
[EliteSelect, Breed(three_branch), InjectWorst,      # PRODUCE
 Evaluate,                                            # EVALUATE
 Survive(generational),                               # SELECT
 Migrate, StagnationAdapt, TrackBest, Archive]        # OBSERVE

# 稳态 GP     = 换 Survive(steady_state) + 去掉 InjectWorst
# AURORA 灭绝 = OBSERVE 段插 Extinction(every=30)
# NSGA-II     = Survive(nsga2_crowding) + EliteSelect(pareto_front) + TrackBest(pareto)
# 并行评估    = 换 Evaluate 为 ParallelEvaluate（顺带救活死字段 parallel_workers）
```

### 9.2 相比 S2+S3 多换来什么

| # | 增量收益 | 说明 |
|---|---|---|
| 1 | **评估成为一等公民** | S2 里评估是埋在 PopulationManager 回调里的管道义务；X1 里 `Evaluate` 是变换——批量/缓存/并行评估都是换组件，不改引擎（`parallel_workers` 死字段复活的载体） |
| 2 | **消灭"两层不互相越权"纪律** | §3.3 的边界靠纪律维持；X1 用机制消灭"新行为该进策略还是进 step"这个问题本身 |
| 3 | **单一机制表达全部算法族** | §4 食谱表每一行更短；L1/L2/L3 的层级划分坍缩为列表位置差异 |

### 9.3 代价（与 S2+S3 对照）

| # | 代价 | 对策 |
|---|---|---|
| 1 | **装配安全要自建**：引擎不再硬编码顺序后，"先评估后存活"这类约束没人兜底 | Transform 标 `phase`，装配期校验（PRODUCE→EVALUATE→SELECT→OBSERVE 各段齐全、EVALUATE 必在 SELECT 前），违例**启动即报错**——符合"失败形态显式化"纪律，但这是 S2+S3 不需要的新基础设施 |
| 2 | **一次性迁移面大**：S2、S3 分两个 Phase 各做一次 parity；X1 把 `run()`+`next_generation` 同时摊平，parity 风险集中释放 | 验收线不变（默认配方同 seed 逐位一致：best_fitness / evaluation_count / 逐代序列），但一次要稳住的面更宽 |
| 3 | **契约整合要重绑**：archive/report/relay 现在是引擎方法 | 变成 OBSERVE 段的 Transform；SearchEngine 协议（orchestrator 消费）由薄壳引擎继续兑现，对外不变 |

### 9.4 业界参照

- **pymoo**：`GeneticAlgorithm = mating(selection, crossover, mutation) + survival + advance`，NSGA-II 只是换 survival 对象——证明的是 **S2 形状**（四策略拆分）的实战有效性。
- **DEAP**：算法模板实质是"复制函数体改步骤"，灵活性上限高但无装配校验——是 X2（§8 已排除）的弱化版实践。
- **X1 = 两者合并再多走半步**：比 pymoo 多组件化评估与观测，比 DEAP 多装配期 phase 校验。

### 9.5 与 S2+S3 的衔接（两条路线）

```
S1（协议闭合）── 任何路线都要做，零风险
   │
   ├─ 演进式：S2 → S3 → S4（每步 parity，风险分期释放）
   │        └─ 将来若两层边界实测碍事，再摊平成 X1
   │           （S2 的四策略、S3 的 step 天然就是 Transform 候选件，
   │            摊平 = 改挂接点，不重写算法件）
   │
   └─ 直达式：S1 → X1 → S4（一次性摊平，S4 附加层不变）
```

**建议演进式**：X1 的增量收益（评估组件化、消灭分层纪律）是真实的，但今天不 blocking 任何目标算法族；S2+S3 先把 L2/L3 能力拿到手，X1 留作"两层边界是否真的碍事"有实测依据后的落点。拍板项见 §7-D7。
