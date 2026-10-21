# gpv53 后续组件升级（规划挂账）

> **建立**：2026-10-12 ｜ **状态**：批 1 设计稿待拍板；批 2 挂起（量纲闸）；**批 3 MemoryHub 步骤 1 已落地**（含层级 2 数据收集，影子观察中，见 §五尤其 §5.6 现状快照）；批 4 待排期
> **来源**：论文库（`d:\01-Doc\论文\arXiv\因子挖掘-AlphaDiscovery`）三份梳理 × 三引擎现状（GP v53 / AURORA 组件 / MCTS v3）对照梳理 → 组件化吸收方案
> **红线前提**：**纯本地零 LLM，搜索自己识别**（2026-10-12 拍板）。所有增强建议只给确定性机制——已持久化到项目 memory（`search_no_llm_stance.md`）
> **落位说明**：本文档为 gp 域规划挂账，与 `AI.md` 同级；不是 API 文档，v53 契约面仍以 `v53/__init__.py` 头注释为准

---

## 一、组件化吸收范式（已定）

论文方法 → 组件，四种落位形态，**全部零引擎改动**：

| 形态 | 含义 | 先例 |
|---|---|---|
| A 槽位即插 | 实现现有协议，构造注入 | `ValidationStrategy` / `QuickFilter` |
| B 平铺策略件 | `v53/` 平铺单文件，不进 `__all__`，头注释登记 + 回归并入 | `aurora.py` |
| C 评估硬件件 | `Fitness`/`Evaluator` 实现，调用方侧 | `SRFitness` / `IndustryFitness` |
| D 编排接力 | orchestrator/relay 层 | 种子接力 |

配套纪律：默认装配行为零变化（新组件注入才生效）+ 每组件配替换测试（Spy 模式）+ 拒绝可观测（不静默）。

---

## 二、四批总表（状态一览）

| 批 | 主题 | 组件 | 状态 |
|---|---|---|---|
| **1** | 裁判层 | `GTScoreFitness`（形态C）+ `mdl_select.py`（形态B）+ `BayesianUCB.depth_fn`（参数化） | **设计稿已出，待拍板**（见 §三） |
| **2** | 约束层 | ~~FinancialSemanticValidator~~ → 缩水 → 量纲闸 | **挂起**（用户判断不好实现，见 §四） |
| **3** | 多样性/记忆 | **统一记忆层 MemoryHub**（四库三读法，整合而非零散补件） | **步骤 1 已落地**（失败档案+层级2数据收集，影子观察中，见 §五 §5.6） |
| **4** | 组合联动 | `NoveltyFitness`、`MarginalFitness`、结构邻域接力（编排层）、EFS 二轮、多岛认领 | 待排期 |

---

## 三、批 1：裁判层（设计稿已出，待拍板）

### 件 1 `gt_score()` 纯函数 + `GTScoreFitness` 壳（2602.00080）

- `GT_Score = μ·ln(z)·r²/σ_d`：统计显著门控 × 一致性 × 下行控制；N<50 大惩罚；z≈1 过渡、z<1 惩罚
- 统计件与回测壳分离：纯函数吃收益序列（零依赖可独立测试），壳与 `IndustryFitness` 同构（内部跑回测拿日收益）
- 论文价值锚点：泛化比率 **0.365 vs 0.185（+98%）**——IS 收益不占优但 OOS 保留率翻倍，验收必须看 OOS 不能看 IS
- **待核**（官方代码 `github.com/shep-analytics/gt_score`，比 L2 快）：z≈1 平滑式、N<50 惩罚具体值、σ_d=0 保护

### 件 2 `gp/v53/mdl_select.py`（2605.22374）

- `pareto_frontier(items)` + `mdl_select(items)`：fitness↑ × node_count↓ 非支配排序，前沿内代理 MDL 排序
- 鸭子协议（`fitness` + `node_count`）→ Individual / MCTSNode 通用；**不做进 BestTracker**（追踪≠裁决）
- 核心机制：多目标保前沿 + 前沿内挑——修正 v53 现状 `parsimony_penalty` "复杂度当教练"（论文证伪的做法）
- L2 标注：真 MDL（残差编码）不可恢复（fitness 已折叠标量），代理口径，L2 后可换

### 件 3 `BayesianUCB.depth_fn`（mcts/v3/selection.py，~10 行）

- `selection.py:90` 的 `(1-γ)^node.depth` 中 depth 是**动作层数**，AlphaPROBE 原意是**表达式深度**——对齐口径
- 与 `prior_fn` 同类：选择策略构造参数，非引擎槽；默认 None = 现状逐位一致
- 实现时核对 `engine.run()` 默认策略构造段（2026-10-09 修复③接 gamma/beta 的同位置）

### 裁判层可替换性（2026-10-12 补记：设计目标本身，重点）

裁判层是整套组件化里**可替换性最彻底的一层**，且天然**适配多种搜索**（Fitness 是 GP v53 / MCTS v3 / AURORA 共享的契约槽，两段式评估下换裁判 = 换注入对象，三个引擎通用同一批裁判件）：

| 层次 | 机制 | 说明 |
|---|---|---|
| **实验级** | 同引擎同 seed 换裁判各跑一遍 | 三臂对照的执行基础，归因干净 |
| **每次 run 可换** | fitness 槽构造时注入 | 引擎不携带任何评分公式（契约 3 本意），构造期协议闸保证合法性 |
| **组合级** | 装饰器链 `Novelty(Marginal(GTScore))` | 裁判是可叠的，不是单选 |
| **回滚级** | 换回原实现即回滚 | 引擎无状态残留 |
| **mdl_select 特有** | 不进搜索回路，随时可叠 | 同一 best_tracker 池可跑 MDL/GT/人工 inspect 多种后选择互相对照 |

**⚠️ 缓存串味坑（批 1 设计补充项）**：MCTS v3 `SimpleFitnessCache` 按表达式键缓存——同一表达式在 SR 裁判下 1.2、GT 裁判下可能是 0.8，**换裁判后缓存不换 = 静默读旧裁判分数**。对策二选一：① `SimpleFitnessCache` 键补 fitness 身份指纹（v5 `fitness_hash` 按"数据形状+惩罚"隔离是现成先例）；② 组件头注释约定"换裁判必换 cache 实例"。**推荐 ①**（指纹化一次性根治）。

### 待拍板 4 条

1. `gt_score` 落位三选一：AI_yinzi（有 IndustryFitness 对照）/ AI_zeshi（买入持有基准贴论文）/ ft2/factor/v61（跨项目）
2. 实现前是否先抓官方 GitHub 代码对照（推荐）
3. N 口径默认：收益期数 or 交易笔数（论文=笔数）
4. 三臂对照实验（GT-Score 臂、MDL 三臂、depth_fn 注入对照）放哪个项目跑

### 回归计划

`gt_score` 独立测试 8 项（含核心主张样例：IS-SR 与 GT 排序相反的构造对）；v53 回归 46→49；v3 回归 44→46（默认零变化 + 注入生效两钉）。

---

## 四、批 2：约束层（**挂起**）

### 演化记录

```
FinancialSemanticValidator（初版设想，AlphaCFG L_sem 全抄）
  → 五层约束体系核查：发现元数/白名单/闭集/arity（ScopeFacts）、常量进数据位
    （const_data_sites 2026-10-10）、窗口值域（Slot min/max/hard + replace 护栏）、
    越界窗口（ParamContract 运行期）、含变量（生成侧+谓词+判负联合闭环）
    —— 全部已被 ast v4 覆盖，L_sem 初版规则表大半是重复实现
  → 缩水：场景适配归第 0 层 SampleSpace 声明（各项目池子审计即可）
  → 唯一真实增量 = 量纲一致性谓词 dimensional_violations(tree)
  → **用户判断：不好实现，挂起（2026-10-12）**
```

### 五层（+候选 2.5 层）约束体系（现状结论）

```
第0层   生成声明   SampleSpace 池子声明——非法形态根本不被生成      ✅ 已有（最优）
第1层   静态违约   ScopeFacts.violations：白名单/闭集/arity         ✅ registry.py:786
第2层   类型事实   const_data_sites + Slot replace 护栏             ✅ surgery.py:159
第2.5层 语义事实   🆑 量纲一致性 dimensional_violations             【挂起】
第3层   运行期契约 ParamContract：NaN/inf/越界窗口                  ✅ errors.py:40
第4层   评估判负   evaluate_individual：常数面板/nan_ratio → -999   ✅
（另有 RegexQuickFilter 字面快筛，先于评估省算力）
```

### 量纲闸（挂起项）的完整设想存档

- **价值论证**：五层拦的都是"必炸/必常数"（可见、被计数）；量纲错误（`CLOSE + VOLUME` 元+股）**求值成功、面板合法、IS 可能还有伪信号**——伪方向被选择器当真追，污染 archive/最优池/方向统计，比炸掉更贵。ast v4 全库无量纲概念（已核），是真实空白
- **设想形态**：变量量纲标注（CLOSE→元、VOLUME→股、RETURNS→无量纲）+ 原语量纲签名（ts_mean 保量纲 / ts_corr·比值·rank 消量纲）+ 静态推导谓词；只闸加/减/比较/if-else 合流点，**相关性/比值/排名天然消量纲不能闸**
- **挂起原因（用户判断"不好实现"，要点）**：
  1. 原语注册表逐个标量纲的一次性成本 + 新注册原语强制量纲签名的维护纪律（改注册入口，涉及 ast v4 契约面带宽 26±4）
  2. 灰色地带多：`CLOSE * VOLUME`（量纲≈AMOUNT，不必然是垃圾）、乘法组合是否可解释需逐个判断
  3. 运算分类要精确到"哪些消量纲哪些不消"，错一刀就砍合法因子——护栏（影子模式→抽查→逐条硬闸）流程重
- **重启条件（未来再议）**：若伪信号问题显性化（如同量纲伪方向在 archive 中占比可观测地高），可先以**影子模式**（只计数+留样，零拦截）低成本试水，再决定是否立项

---

## 五、统一记忆层 MemoryHub（批 3 升级方案，2026-10-12 定稿）

> **定位**：不新增孤件，把现有五个分散记忆点（BestTracker / ExpressionArchive / FailureCounter / MotifLibrary / AURORA archive）整合为一个**引擎无关的统一记忆层**，补齐失败回路与读端。用户拍板：统一架构优于零散更换记忆件。

### 5.1 架构：四库 · 三读法 · 两钩子 · 一持久化

```
                     ┌────────────── 读法（全部确定性）─────────────────┐
                     │ ① 查失败  候选树→结构键→命中失败簇→回避/降权       │
                     │ ② 查父代  贝叶斯先验选父(质量×(1-γ)^深度×(1-β)^出度)│
                     │ ③ 查行为  面板摘要值相关 → 新颖性/多样性           │
                     └──────────────────────────────────────────────┘
 ①失败档案          ②成功谱系              ③行为摘要          ④结构 Motif
 FailureMemory      ExpressionArchive      PanelRegistry      MotifLibrary
 🆕新增             ✅已有(契约6)          🆕新增              ✅已有
 {结构键→簇计数,     {DAG:parent_sigs,      {结构键→面板
  代表样本,          fitness,is_seed}       摘要向量}}
  原因分布}
 ──────────────── 写入钩子 ─────────────┬──── 持久化 + 跨轮 ────
 FailureCounter.record 同源分流          │ SQLite 落盘(带引擎/键形指纹,防跨代串味)
 (统计口径不变,档案是它的持久化读端)      │ SearchReport 扩 failure_clusters → relay 跨轮
```

**治理**：失败档案按簇聚合（同结构键合并）+ 容量上限 + 最近命中代 LRU（老簇可因数据变化复活）；成功谱系全保留、读时出度/深度降权即"遗忘"（AlphaPROBE 公式自带）；行为摘要随 BestTracker 池生命周期。

### 5.2 跨引擎通用性（用户确认的核心诉求）

**MemoryHub 引擎无关，同时服务 GP v53 与 MCTS v3**，三个保证：

1. **中枢零引擎依赖**：只消费统一事件流 `(tree, 原因, fitness, 阶段)`，不 import 任何引擎；失败事件源——GP 侧 `evaluate_individual`/`FailureCounter.record`，MCTS 侧 `EvaluationPipeline`/`expand_rejects`，两边同构；
2. **键函数注入制**：`key_fn` 消费侧组装（v3 头注释 D8=① 既有拍板"口径族消费侧组装、不进 v4 契约面"）——mcts 注入 `structural_key`（结构键，同参数族命中），gp 初期注入 `canonical_key`（精确键，粒度细=保守但正确）；
3. **接入点各自适配**：gp 走 quick_filter 槽（`FailureStructureFilter`，A 形态），mcts 走 expand 验证链 / `ValidationStrategy`；中枢提供两个适配件。

**架构红利（单引擎记忆做不到）**：两引擎**共用同一记忆库**——MCTS 踩的结构坑 GP relay 时直接回避，反之亦然；relay 从"只传成功种子"升级为"成功+失败双通道"。

〔可选升级，需重新拍板〕gp 侧也用结构键 ⇒ 须把 `structural_key` 从 mcts/v3 提升共享层——这是 D8=① 既有拍板的范围变更，标注待议，不擅自做。

### 5.3 三步落地（每步独立可验收）

| 步骤 | 内容 | 验收判据 |
|---|---|---|
| **1 最小闭环** | FailureMemory（写钩子+结构键归簇+落盘）+ FailureStructureFilter（quick_filter 消费） | 同结构重复失败率↓（同 seed 无记忆臂对照）；有效评估占比↑ |
| **2 DAG 读端** | PedigreeRetriever（BayesianUCB 同款公式作用到档案节点）+ relay 接入 | 谱系选父 vs 随机选父的二轮产出对照（AlphaPROBE 消融同款） |
| **3 值维** | PanelRegistry + CompositeDiversity | Top-N 两两 \|IC 相关\|均值↓ |

### 5.4 实施决策与状态（2026-10-12 拍板方案 B，步骤 1 已落地）

**架构拍板**：三案对比（A 集中共享 / B 各自自持+relay 双通道 / C 极简过渡）→ **用户拍板 B**。理由：relay 串行工作流下 B 覆盖 ~80% 收益；不碰 D8=① 与契约层两条既有拍板；B 是 A 的合法子集，未来可升级不推倒。

**步骤 1 已实施**（2026-10-12，ft2 仓库）：

| 件 | 文件 | 说明 |
|---|---|---|
| `FailureCluster` / `FailureMemory` | `utils/search/failure_memory.py` | 纯存储+查询+治理+SQLite 持久化（指纹=key_name+engine_tag，拒混读）；`as_relay_dict`/`ingest_summary` relay 双通道接口；零 ast/零引擎依赖 |
| `MemoryFailureCounter` | 同上 | **FailureCounter 子类在线分流**（record 走父类口径 + parse expr→树→key_fn 归簇）；替换注入即完成接线，引擎零改动；绝不抛异常（观测件红线继承） |
| `FailureStructureFilter` | 同上 | QuickFilter 协议读端（鸭子 `.tree`）；`shadow=True` 默认（影子先行），False 且计数≥threshold 才真拒；键异常计 unparsed 不静默 |
| 回归 | `utils/search/test_failure_memory.py` | **10/10 过**：归簇/影子/硬拦/分流零变更/SQLite 指纹 roundtrip/LRU/relay 键形守卫/Filter/default_parse_key |

- 落位定案：`utils/search/`（FailureCounter 同域；**新增独立文件，零既有契约改动**——与 §5.2"动契约层需确认"不冲突）；
- 键口径：默认 `default_parse_key`（v4 parse + canonical_key，GP 精确键）；MCTS 侧注入 `mcts.v3.ops.structural_key`（吃 IR Node，签名天然兼容）；
- **防丢失败设计变更**：原设想"run 后离线归档"被否——`FailureCounter.samples` 上限 50 条会丢失败，改为**子类在线分流**（每次 record 即归簇）；
- 影子→硬闸切换：跑 1-2 轮探索后人工抽查 `memory.summary()` 与留样，确认拒绝的都是垃圾再 `shadow=False`；
- **层级 2 数据收集已加**（2026-10-12 同日追加）：`FailureCluster.subtree_keys`（失败样本子树键并集，默认 v4 `subtree_keys` 口径，可注入/可关）+ 子树键倒排索引 + `probe()` 两级探测 + `summary()` 输出 `仅子树命中`（subtree_only_hits）——该计数即层级 2 的潜在增量度量，影子轮自动产出，回归 10→16 项全过；
- **层级 2「算子内感知」挂账登记**（暂不实施）：构想 = Action/变异管线包装器在生成时查子树键（`MemoryAwareAction`，零引擎改动）；登记位置 = `mcts/v3/actions.py` 与 `gp/v53/operators.py` 头注释；实施判据 = `subtree_only_hits` 占比显著才立项；
- 待办：MCTS 侧接线（同款 MemoryFailureCounter 注入 v3 评估编排，键换 structural_key）＝步骤 1.5；PedigreeRetriever＝步骤 2；PanelRegistry/CompositeDiversity＝步骤 3。

### 5.4-旧 待拍板 3 条（已由上方实施决策覆盖存档）

### 5.5 与论文记忆机制的对比结论（2026-10-12 评估）

- **地基优于论文**：全自动写入、失败归因细度（5 类/5 桶，论文只有"失败轨迹"粒度）、DAG 零成本（AlphaPROBE 需三层 Agent 维护）、全确定性可复现（零 token 零幻觉）；
- **回路少于论文**（四差距）：失败断路 / 读取全局统计式而非按候选检索 / 跨轮只传成功 / 无语义抽象层——前三条由本方案用**结构键索引**确定性补齐（结构键=语义检索的确定性近似），第四条（市场逻辑级记忆）是零 LLM 红线下主动放弃的代价，也是论文侧 LLM 唯一真优势项。

### 5.6 记忆机制现状快照（2026-10-12 实施后，**代码现状权威视图**）

> 本节是实施后的现状快照；5.1/5.3 是规划态，若与本节冲突**以本节为准**。

**① 四库三读法落地状态**

```
 ①失败档案            ②成功谱系              ③行为摘要          ④结构 Motif
 FailureMemory        ExpressionArchive      PanelRegistry      MotifLibrary
 ✅已落地              ✅已有(契约6)          ⏳规划(步骤3)        ✅已有
 ├ 整树键簇           ├ DAG谱系              └ 面板值相关          └ 高频子树
 └ 子树键并集+倒排     └ 读端⏳PedigreeRetriever (步骤2)             (正向注入)
 读法① 查失败: ✅层级1(影子) / ✅层级2数据收集 / ⏳层级2算子感知(挂账)
 读法② 查父代: ⏳规划(步骤2)  读法③ 查行为: ⏳规划(步骤3)
 钩子: ✅失败在线分流 + ✅评估即写(已有)   持久化: ✅SQLite+指纹 / relay ✅失败半边
```

**② 已落地记忆清单（代码级事实）**

| 库 | 内容 | 写入时机 | 读取方式 | 生命周期 |
|---|---|---|---|---|
| **FailureMemory** 🆕 | 键→簇：count/原因分布/≤3样本/**子树键并集**/last_hit | 评估失败当场（`MemoryFailureCounter.record()` 在线分流） | ①`judge()` 生成侧判定（影子计数/硬拦截）②`probe()` 两级统计 ③`query()` 人工抽查 | SQLite（指纹=SCHEMA/键形/引擎标签）+ 容量2000 LRU |
| **ExpressionArchive** | DAG 谱系（fitness/parent_sigs/is_seed/scope_outside） | 评估成功即注册（v53 已接线） | ⏳读端未建（PedigreeRetriever 规划） | 契约层（落盘方式待议） |
| **MotifLibrary** | 高频子树库 | 每 N 代从 Top30% 提子树 | `get_seeds()` 正向注入 | 引擎内 + 跨轮种子 |
| **BestTracker 池** | run 内最优（签名去重） | 每代 update | top() | run 内 |
| **MCTS 侧** | structural_key 去重 / FSA 监控 / expand_rejects 五桶 | expand 与评估 | accept 拒绝 / 池去重 | run 内 |
| **FailureCounter** | 失败总数/分类/≤50 样本（父类口径） | 同 FailureMemory | `summary()`/`as_dict()` → SearchReport | run 内 |
| **AURORA archive** | φ 行为空间档案 + sig_quota | 稳态每子代 | DNS 竞争 + 方向采样 | run 内 |
| **项目 memory/** | 探索记录（人工） | 人工 | 人工 | 跨轮（未接搜索） |

**③ 搜索循环内数据流（写入→读取全程在 run() 内）**

```
run() 循环
├─ 生成候选 → quick_filter.accept（FailureStructureFilter）
│     ├─ 整树键 → memory.judge()    ══►【读·层级1】影子计数 / 硬拦截
│     └─ 子树键 → memory.probe()    ══►【读·层级2统计】tree/subtree_only_hits 累计
├─ 评估 → 失败 → failure_counter.record（MemoryFailureCounter）
│     ├─ 父类统计逐位不变
│     └─ parse→键+子树键 → memory.ingest()  ══►【写·在线】
└─ 边界：memory.save()→SQLite ｜ as_relay_dict()→SearchReport ══►【跨轮/跨引擎】
```

**④ 影子轮决策仪表盘**（`memory.summary()` 一行输出）

`N簇 / 归簇 / 未解析 / 影子拒 X / 硬拒 | 命中: 整树 X' / 仅子树 Y | Top3簇`
- **X** = 层级 1 拦截量 → 决定是否切硬闸（`shadow=False`）；
- **Y** = 层级 2 能拦而层级 1 拦不住的量 → 决定是否立项 `MemoryAwareAction`；
- `未解析` = parse 失败数（兼作"表达式不可回收"质检信号）。

**⑤ 纪律（16 项回归钉住）**：观测不改变行为（父类零变更+不外抛）/ 不静默（全计数）/ 断代隔离（指纹拒混读写）/ 影子先行 / 键形消费侧组装 / relay 键形守卫（子树键不跨键形传）。

**⑥ 状态总表**

| 状态 | 项 |
|---|---|
| ✅ 已落地 | 失败档案（整树级影子/硬 + 子树级数据收集）+ 在线分流 + SQLite/指纹/LRU + relay 失败半边 + 16 项回归 |
| ⏳ 待接线（步骤 1.5） | MCTS 侧注册同款件（键换 structural_key）；SearchReport 扩 failure_clusters 字段 |
| 🔍 数据决策 | 影子轮 X/Y 两个数字 → 分别决定"切硬闸"与"层级 2 立项" |
| ⏳ 挂账 | 层级 2 `MemoryAwareAction`（算子注释已登记）、步骤 2 PedigreeRetriever、步骤 3 PanelRegistry+CompositeDiversity |
| ❌ 明确不做 | 语义抽象层记忆（市场逻辑级，零 LLM 红线主动放弃） |

**一句话**：记忆机制从"成功侧单通道（谱系/Motif/池）"升级为"**成功+失败双通道**"——失败档案已内部实时工作（写在线、读在生成侧），当前处于**影子观察期**，X/Y 两个数字将分别驱动"切硬闸"与"层级 2 立项"。

## 六、批 4（简表，未设计）

| 件 | 落位形态 | 论文源 | 要点 |
|---|---|---|---|
| SegmentedEvaluator | C（evaluator 侧） | STVGP | 分段交错评估 ~3× 提速；排序保真需先验证（Top-k 重合 ≥80%） |
| NoveltyFitness / MarginalFitness | C（Fitness 装饰器链） | AlphaSAGE R_NOV / EFS | 依赖记忆层③行为摘要（PanelRegistry）提供已知库；EFS 只在幸存者层用 |
| 结构邻域接力 | D（orchestrator） | 热启动GP | MCTS 7 动作展开冠军种子邻域 → 喂 GP seeds；gp 不依赖 mcts，必须编排层；种子源可升级为 PedigreeRetriever 选父 |
| 多岛认领 | 配置 | FactorEngine | 2 岛/每7代/迁Top-3，v53 组件现成 |

## 七、已定决策记录

1. **纯本地零 LLM**（2026-10-12）：搜索引擎不接 LLM 生成/裁判；`prior_fn`/`partial_scorer` 挂点永久空置
2. **约束五层归属**：元数/类型/窗口/含变量/越界全部 ast v4 已覆盖，任何新约束先对照 §四体系图，不重做
3. **吸收四形态**（A/B/C/D）：论文方法=组件，引擎零改动
4. **护栏通用模式**：默认装配行为零变化 + 影子模式（计数不拦截→人工抽查→逐条硬闸）+ 拒绝可观测
5. **裁判层哲学**：复杂度当裁判不当教练（MDL 后选择）；目标函数内嵌防过拟合（GT-Score）；验收一律看 OOS
6. **统一记忆层**（2026-10-12）：记忆机制走 MemoryHub 统一架构（四库三读法，§五），优于零散更换/新增记忆件；MemoryHub 引擎无关、key_fn 注入制，GP v53 与 MCTS v3 共用同一记忆库（跨引擎失败/成功双通道 relay）
7. **记忆分层与数据驱动立项**（2026-10-12）：记忆消费分两级——层级 1 生成后统一过滤（整树键，已落地·影子）、层级 2 算子内感知（子树键，`MemoryAwareAction` **暂不实施**，构想登记于 `mcts/v3/actions.py` + `gp/v53/operators.py` 头注释）；层级 2 是否立项由影子轮 `subtree_only_hits` 占比数据决定。失败档案**在线分流**（`MemoryFailureCounter` 子类）而非 run 后离线归档——`FailureCounter.samples` 上限 50 条会丢失败
