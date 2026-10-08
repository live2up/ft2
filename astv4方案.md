# astv4 方案（2026-10-06 建档；D1~D12 已拍板，阶段 1 已实施）

> **文档性质**：提案 —— **建档时未动代码；D1~D12 拍板后阶段 1 已实施并入库**
> （`5e208f0` 建成 → `3773e14` 正名为 v4，代码在 `utils/ast/v4/`）。本文件保留提案原貌
> 作为**决策依据**；**实现状态以 `utils/ast/v4/__init__.py` 与 `AGENTS.md`「AST 引擎
> 三轨状态」表为准**（该表同时列出 v4 迁移前的前置未完成项）。每条决策给
> 「现状实测 → 方案 → 备选 → 影响 → 拍板项」。
> **与既有文档的关系**：《astv2升级v3设计方案.md》是 v2 问题册 + v3 架构规范 + 两者对照的**唯一全集**（2026-10-07 汇编；原 `astv2升级.md` / `astv3架构和升级方案.md` / `astv3设计方案.md` 三份全文逐字保留于其**卷 II**，原件归档 `ft2/docs/archive/`）；本文回答一个更靠前的问题——**如果抛开 v2→v3 的演进路径，面向"未来搜索算法可换代"重新设计一代引擎，应该怎么建**。
> **问题来源**（用户 2026-10-06）：① 分析 astv2；② 抛开历史看 astv4 有什么方案；③ 结合 GP/MCTS 等搜索算法论文与仓库消费面，astv4 如何设计才"独立完整、方便后续搜索算法升级"；④ **是否真的用 Python ast 作为表达式语言/表示**。
> **体例**：数字均为实测（探针脚本 `tmp/bench_ir_vs_ast.py`，可复跑）；引用论文为用户文献库 `D:\01-Doc\论文\arXiv\因子挖掘-AlphaDiscovery\1-符号搜索` 下 17 篇的笔记提取；随代码变动的计数以源码为准。
> **代号沿革（2026-10-06）**：本方案代号原为 **v31**，实施后按「表示换代 ⇒ 主版本号」规则更名为 **v4** —— 代码在 `utils/ast/v4/`，本文件由 `astv31方案.md` 更名而来（git 保留改名历史）。正文内代号已同步。

---

## 0. 读法

```
§1 目标与"独立完整"的重新定义    ← 先对齐"什么叫独立完整"（v2 在这上面栽过）
§2 需求基线（论文 + 仓库 + 探针） ← 事实层，不含判断
§3 六个正交决策轴                ← astv4 的设计空间分解（含"是否用 ast"的回答）
§4 方案空间（A~E + 组合）        ← 粗粒度选型
§5 推荐组合的细节形态            ← 选定方向后的具体形状（供评审）
§6 与 v2/v3 的关系和迁移路径
§7 风险与红线
§8 待拍板清单（D1~D12）          ← 只看这一节也能拍
```

---

## 1. 目标与"独立完整"的重新定义

### 1.1 一句话定位

**引擎可换代，原语不换代；搜索可换代，引擎不换代。**

astv4 的设计目标不是"再修一代 v2 的问题"，而是：**让未来任何一种搜索算法（GP 变体 / MCTS 变体 / GFlowNet / LLM 进化 / 还没发明的方法）接入时，只需要消费引擎的公共出口，不需要读引擎的内部结构，也不需要引擎为它改一行代码。**

### 1.2 "独立完整"的重新定义（v2 的教训修正）

v2 当年的"独立完整"=「不依赖下游、可单独交付」。《astv2升级v3设计方案.md》卷 II-A §0.5 证明了它的代价：**引擎交出去的只是一份声明，声明要生效需要每个消费端各自写解释器**——9 个解读点各自翻译，漏一个坏一个（P1-2/P1-15/P1-16/P1-17/P2-30 五次显形）。

astv4 的"独立完整"必须改写为四条：

| # | 条款 | 含义 | 反例（v2/v3 的实况） |
|---|---|---|---|
| C1 | **语义自洽唯一** | 同一表达式 → 同一结果；求值/校验/展开/签名在引擎内各只有一个口径 | v2 五条求值路径（P1-N1）；v3 宏展开三处（已靠三层同源纪律收敛） |
| C2 | **出口完备** | 消费端需要的**事实与机制**（声明查询/采样原语/手术/签名/校验/序列化）全部有公共出口，**没有任何消费端需要 import 私有名** | surgery.py 8 个私有名 × 14 个模块（P2-20，至今未清偿） |
| C3 | **策略不内置** | 引擎不含任何搜索策略（权重/预算/选择/档案/适应度/去重口径）；这些变了引擎不动 | v3 `SearchSpace` 91 行混装事实与策略（astv3设计方案 G6） |
| C4 | **零外依赖** | 引擎不 import gp/mcts/factor/signals/search 的任何模块 | v2 已做到，保持 |

**C2 与 C3 是一对张力**：出口给少了，消费端自己解读声明（v2 的病）；给多了，引擎变成某个搜索算法的附属（失去 C3）。分界线用《astv2升级v3设计方案.md》卷 II-C§1 的判据：

> 一件事是否服务于「**同一表达式 → 同一结果**」。是 ⇒ 引擎核心；否（服务于"找到什么表达式"）⇒ 消费侧（`utils/search` 或搜索引擎）。

按此判据，"结构签名"这类灰区的归属见 D8（本文结论：**引擎出原料与默认键，口径选择权在消费侧**）。

### 1.3 范围

- **在内**：表达式 IR、解析/打印、声明注册与校验、求值、结构手术原语、结构签名原料、错误族。
- **在外**：采样策略与权重、搜索预算（max_depth 等）、适应度、档案/谱系库、缓存策略、评估编排、LLM prompt 编排。
- **资产不动**：`utils/ast/core`（numba 内核 + 声明数据 + 变量 + 宏数据）继续是版本中立层，astv4 是它的第三代消费引擎。

---

## 2. 需求基线（事实层）

### 2.1 论文证据：17 篇符号搜索论文对表达式引擎的要求

来源：`1-符号搜索/` 目录 17 篇（笔记提取，两篇 `_full_text` 缺失处以摘录+摘要补）。按"引擎能力"归并，不按论文逐个列：

| # | 需求 | 论文证据（代表） | 对引擎的含义 |
|---|---|---|---|
| R1 | **结构元数据廉价可得**：结构签名、节点数、去重符号数、常数码长、可寻址子树 | 热启动GP（2412.00896 结构骨架签名+显式拒绝重复个体）；MDL-GP（2605.22374：`k·log n + Σlog c_i`）；AlphaJungle FSA | IR 必须**天然可哈希、可枚举、可寻址**——这是签名/去重/复杂度罚三件事的公共基座 |
| R2 | **签名不是一个键，是一族口径**：去参数化树形（FSA 只抽象树形）、交换律规范化（对称算子无序）、精确键 | AlphaJungle（FSA 忽略参数值）；AlphaCFG（对称算子子树无序的相似度） | 引擎出**签名原料 + 一个默认键**，口径族由消费侧组装（C3 判据：去重口径服务"找到什么"） |
| R3 | **部分表达式（含洞树）是一等公民**：最左非终结符、开放叶、掩码-再展开 | AlphaCFG（非终结符部分推导态）；AlphaSAGE（开放叶加 token） | IR 需要 `Hole` 节点类型 + 洞定位/展开原语——MCTS/GFlowNet/CFG 类算法的接入前提 |
| R4 | **合法性前置到生成层**（文法内嵌/动作 mask/保型变异），优于事后校验 | AlphaCFG（约束嵌文法）；AlphaSAGE（采样分布 mask）；GPTL（"构造即合法"闭包保证） | 声明必须能**驱动生成**（合法动作枚举 = arity + 槽类型 + 变量闭集），校验闸留给手写/LLM 入口 |
| R5 | **槽位级类型 + 参数域标注**：供保型采样与贝叶斯微观参数优化 | AlphaSAGE（RGCN 类型化边：算子→特征 vs 算子→窗口是不同关系）；FactorEngine（LLM 定结构、贝叶斯定参数，需"可优化常数及范围"标注） | v3 的 `Slot(name, kind, min, max, pool, hard)` 方向正确，保留并升格为一等出口 |
| R6 | **子树手术三件套+**：替换/交换/剪枝/掩码再展开 | TreEvo（子树交换/替换/剪枝）；AlphaCFG（掩码-再展开）；全部 GP 系 | 手术面是**公共契约面**（v3 `node_ops` 已对，astv4 搬用并补 swap/mask） |
| R7 | **多视图互转**：DSL 字符串 ⇄ 线性化 token 序列 ⇄ 代码导出 | 协同Alpha（2401.02710，token 序列 + 离散常数集）；AlphaSAGE（前缀序列对照）；FactorEngine/QuantaAlpha/CogAlpha（表达式↔代码双表示） | IR 是枢纽，字符串/token/代码都是**投影**。Python 语法子集只是其中一种投影 |
| R8 | **复杂度罚放选择层，不放适应度层** | MDL-GP 受控实验（放适应度层被反杀 76%）；GT-Score（适应度只放收益分布形状偏好） | 引擎只出事实（节点数/参数量/描述长度/收益分布由评估侧出），**罚策略一律出核心**（C3 的论文级证据） |
| R9 | **种子/热启动与谱系**：种子注入是标配；谱系 DAG 是**元数据层**，不是表达式的表示 | 热启动GP；AlphaPROBE（谱系 DAG + 出度惩罚 + 树编辑距离） | 表达式保持**树**（不需要把 IR 做成 DAG）；引擎保证树可哈希可序列化，谱系库挂 `utils/search` |
| R10 | **评估分层与缓存键 = 结构签名**：粗评/精评/并行/嵌入预计算 | AlphaSAGE（嵌入+KNN 预计算缓存）；STVGP（子窗口分段评估）；AlphaJungle（一表达式 3 组参数摊薄） | 求值器**无状态纯函数**（tree, data) → ndarray 是全部前提；缓存/分段/并行都在消费侧，引擎只给稳定键 |
| R11 | **强类型（Numeric/Boolean）保型变异**：在策略类 DSL 实证有效，但主流因子挖掘普遍无类型 | STVGP（Boolean/Vector 两类型，根必须布尔）；GPTL（两类型+无隐式转换）vs 主流因子挖掘（无类型） | **分歧点，不做强绑定**：声明层加可选 `输出类型` 事实（廉价），保型强制留给搜索侧按 ScopeSpec 组装（见 D5） |
| R12 | **表示粒度分歧**：公式树（主流）vs token 序列（RL）vs 图灵完备代码（LLM 系） | 7/9 树派；2401.02710 token 派；AlphaEvolve/CogAlpha 代码派 | 不求统一——IR 只承诺 R7 的三种投影无损互转，**不接"图灵完备代码"为引擎本体**（那是另一个产品） |

**一句话**：论文没有要求引擎变成某个算法；它们共同要求的是——**廉价的结构元数据 + 可寻址的手术 + 生成层的合法性 + 稳定的签名 + 多视图投影**。这五件全是"IR 设计"问题，不是"求值性能"问题。

### 2.2 仓库消费面现状（逐文件盘点实测，2026-10-06）

> 来源：对 `utils/search/*` · `utils/gp/v51/*` · `utils/mcts/v2/*` · `factor/v6` · `signals/v5` · `utils/llm` 的逐文件 import 与字段级消费盘点。

**搜索侧消费有四条独立通道**：

| 通道 | 内容 | 消费方与量级 |
|---|---|---|
| ① v2 顶层契约面 | 求值/解析/造树/注册表查询 | signals/v5 13 处 · gp/v51 11 处 · mcts/v2 6 处 · factor/v6 5 处 · utils/llm 3 处 |
| ② `surgery.py` 私有名 | **8 个下划线私有名 × 14 个模块**（跨包直取 10 个文件；含冻结层 gp/v5·gp/v6·mcts/v1 的同构副本） | **最大单点脆弱面**（P2-20），违反 C2 |
| ③ `signature.py` | `SubtreeHasher` / `FrequentSubtreeMonitor` | mcts/v2 tree/engine/dedup + utils/llm + search/diversity |
| ④ `constraints.py` | ScopeSpec 范围链 + ConstraintManager 验证闸 | gp/v51 config/scope_adapter/tree_gen · mcts/v2 config/engine · utils/llm |

**树操作全集（去重后 27 项）**——astv4 手术面/签名面的事实需求清单，核心 12 项：随机造树（含无偏等权）· 子树替换（GP 交叉+4 变异、MCTS 3 动作）· 位点收集 · 参数重采样（spec 感知）· 换同元数函数 · wrap/unwrap · 换变量 · 条件门控 · 逻辑变异 · 嫁接 · 化简 · 规范化签名。其余含：结构同构哈希、频繁子树监控、深度/节点数（**现有三份实现**：v2 ast_depth、surgery._ast_depth、constraints 自实现）、unparse（`_expr_str` 9 处 + motif 直用 stdlib）、遍历/父映射、解析（**带闸/裸 `ast.parse` 两路径并存**——mcts/v2 `tree.py:193` 裸 parse 绕安全闸，已知缺陷）、motif 子树提取、剥装饰外层签名（MCTS `_cosmetic_wraps` 6 名硬编码）、多样性度量三实现、evaluator(tree) 面板求值、范围解析双道闸。

**声明字段级消费**：
- 实参三段布局**已收敛**到 `spec_param_layout`（4 消费点：GP tree_gen ×2、MCTS actions ×2、constraints ×1）；
- **值域采样仍是鸭子读欠账**：MCTS 6 个 spec 辅助函数（~130 行）自读 `param_pool`/`param_ranges`，其中"元组池解包"**3 处各自实现**——astv4 声明出口必须覆盖值域采样，否则这批无法退役；
- `param_pool[0] is tuple` 形态假设 3 处——v3 显式 `Slot` 可整类退役之；
- ~~`TypeConstraint` 已预留 `input_types`/`output_type` 宽松通道（现网未声明）~~ **〔2026-10-08 v9：`input_types` 通道已删除（评估不做，见 §9.5——结构性类型已由 `data_args`+`Slot.kind` 承载，语义类型刻意留白）；`out_kind` 事实保留在 v4 `FuncSpec`〕**——与论文证据 R11（输出类型）呼应，轴 4 的 `out_kind` 有现成落点。

**rng / 可复现性**：
- GP **双流**（numpy 选择/交叉 + random.Random 造树），`run()` 开头重种两条流；MCTS 单流 random.Random，集合顺序 `sorted` 固定化根治 PYTHONHASHSEED；
- **兼容基线** = `_build_call_args` 消耗顺序（data_vars 不耗 rng → 数据子树 → param_pool → param_ranges），v3 `SearchSpace.sample_call` 已逐行对齐。采样器迁移要么逐行对齐此顺序，要么显式声明版本切点（P1-18 有先例）。

**缓存键/去重键：四套并存**（这是 D8 的现实依据）：
1. 精确语义键 `_canonicalize_key`（交换律+常数折叠）——**9 个消费点**（GP 签名/精英配额/归档、MCTS 节点签名/expand 去重/fitness 缓存键、orchestrator）；
2. 结构同构键 `SubtreeHasher`（变量匿名+常数舍入）——MCTS 最优池去重/相似度折扣/频繁子树、llm；
3. 字符串键——orchestrator 去重、GP Motif Counter、DirectionTracker、RegexQuickFilter（基于字符串 ⇒ IR 可 unparse 即幸存）；
4. 缓存指纹 `make_cache_fingerprint`（数据形状+惩罚+metric）。
已知不一致：`Individual._sig` 永不赋值（4 处 getattr 死兜底，v5 残留）；MCTS 三键并用。

**摩擦点（方案成本的实测依据）**：
- **F.1 换 IR 的震中**：`tree_gen.py`(444) + `actions.py`(495) + `operators.py`(226) + `surgery.py`(421) + `signature.py`(244) ≈ **1830 行**全绑定 ast；constraints.py 检查类 ~450 行绑定、ScopeSpec 链 ~600 行 IR 无关可存活；factor ~3 处、signals ~6 处（注意：契约3 的 `evaluator(tree)` 第一参数类型变更）；**`utils/search` 极轻**（orchestrator 1 处 + diversity ~60 行；seeds.py 零依赖 = 注入式红利）。
- **F.2 采样/签名外移**：GP 采样 ~125 行 + MCTS 6 辅助 ~130 行被替换；签名外移 15 个消费点改路径；**⚠️ 红线冲突**：`utils/search` 硬纪律"import 不触发任何引擎"——采样外移 = search 必须读注册表 ⇒ 要么破红线，要么声明消费下沉 core（见 §2.5 Y2）。
- **F.3 冻结层爆炸半径**：gp/v5 · gp/v6 · mcts/v1 持有 surgery 同构副本 ⇒ `surgery.py` **不得改名/删除/改签名**；astv4 的新手术面只能是**新增**，旧件留到冻结层退役。

### 2.3 IR 选型探针（实测，`tmp/bench_ir_vs_ast.py`，2026-10-06）

GP 搜索主战场四类高频操作，Python `ast` vs 最小 frozen-dataclass IR 原型：

| 操作 | Python ast | 自有 IR | 倍数 |
|---|---|---|---|
| 造树（make_call/const/var 模式） | 6.30 µs/次 | 2.96 µs/次 | ~2x |
| 全树遍历（2000 棵树） | 11.3 ms | 1.9 ms | ~6x |
| 结构签名（去重键） | 9.84 µs/次（`ast.dump`，已是其下限） | 0.51 µs/次（`hash(node)` 直出） | ~19x |
| 子树替换（变异主操作） | 36.2 µs/次（deepcopy + fix_missing_locations） | 0.28 µs/次（纯函数、路径重建、零深拷贝） | ~130x |
| 子树共享 / interning | **做不到**（节点可变，共享即被手术误伤） | 天然支持（frozen） | — |

口径注记：ast 树平均节点数约为 IR 的 2 倍（`Load`/`Add`/`ctx` 等辅助节点），遍历差距有约一半来自节点数；**替换与签名的数量级差距是结构性的**（可变性 + 不可哈希），不随调参消失。

### 2.4 v2/v3 已解决与未解决（避免重复建设）

**v3 已交付、astv4 应直接继承的设计成果**（不重新发明）：

| 成果 | 状态 | astv4 处置 |
|---|---|---|
| `Slot` 显式槽类型（int/float 分离、第 0 层过滤） | ✅ v3 阶段 2 | **搬用**（对应 R5） |
| `CALLABLES` 单表真相 + 派生视图 | ✅ v3 阶段 1 | **搬用** |
| 宏模型三铁律（T1 统一表 / T2 对外不透明 / T3 层级灵活） | ✅ 定稿 `7a1a35a` | **搬用**，模板载体从 ast 换 IR |
| `DSLError` 单一错误族 | ✅ | **搬用** |
| SearchSpace 六出口的形态 | ✅（但混装策略） | **拆分**（事实留、策略出，见 D7） |
| v2↔v3 parity 回归方法论（tobytes） | ✅ | **搬用**为验收红线 |
| `core/` 版本中立资产 | ✅ | **不动** |

**v2/v3 都没解决、留给 astv4 的**：

| 缺口 | 现状 |
|---|---|
| IR 寄生于 Python `ast`（可变/不可哈希/带 ctx 与行号/手术必 deepcopy/无洞概念） | v2/v3 同 |
| 求值模型 = 逐列解释/闭包 + cs_* 求值期树改写（resolver/_CSHoister 整层） | v2/v3 同（v3 实测 cs 路径 0.99x，无收益） |
| 1D/2D 政策缝隙（P2-28 inf 分叉、P2-29 2D 无守卫） | 挂账未决 |
| surgery 私有名消费面（P2-20） | v3 备了 `node_ops`，消费端未迁 |
| Registry 全局单例（D5 对象化未做） | 挂账 |
| `ts_ar_resid` 占全池期望成本 82% | 内核问题，引擎换代救不了，单独评估（P2-24 QR 路线） |

### 2.5 盘点结论的五条硬约束

| # | 约束 | 落点 |
|---|---|---|
| **Y1** | **契约面一次给齐**：parse(带闸) / unparse / depth+node_count / walk+sites+replace+simplify / canonical_key+subtree_hash / build_call+sample_params+resample_slot+siblings+sample_function / scope 解析+check / eval_panel——且每件都能被"字符串种子进、签名出"的接力链路（orchestrator/seeds）以**零引擎依赖**方式消费 | §5.6 契约面名单按此核对 |
| **Y2** | **声明消费下沉 core**：`utils/search` 的"零引擎依赖"红线不破的前提下，采样器只能直接消费 `core/declarations.py`（版本中立数据）——引擎与搜索**互不 import，都消费 core**。seeds.py 的鸭子类型+注入式即现成范式 | D7 的前提条件 |
| **Y3** | **冻结层爆炸半径**：surgery.py 永不动（改名/删除会同时打碎 gp/v5·gp/v6·mcts/v1）；astv4 手术面纯新增 | §7 风险表、S2 |
| **Y4** | **rng 顺序是兼容基线**：迁移逐行对齐 `_build_call_args` 顺序，或显式版本切点 | §6.2 阶段 3 |
| **Y5** | **已知消费端缺陷随迁移清偿**：mcts/v2 裸 parse 绕闸（tree.py:193）、`Individual._sig` 死兜底 ×4、元组池形态假设 ×3、MCTS 三键并用 | §6.2 阶段 3 清单 |

---

## 3. 六个正交决策轴（含"是否真的用 ast"的回答）

astv4 的设计空间可分解为六个**互相正交**的轴——每个轴可独立拍板，组合出 §4 的方案。

### 轴 1 · 内部表示（IR）：**是否真的用 Python ast？**

**结论先行：表面语法继续用 Python 表达式子集；内部表示不再用 Python `ast` 节点。**

分三层说清（这三层常被混为一谈）：

| 层 | 是什么 | astv4 的选择 | 理由 |
|---|---|---|---|
| **表面语法** | 人/LLM 写的 `ts_roc(CLOSE, 20)` 字符串 | **保留 Python 表达式子集** | 存量表达式资产、LLM 语法出口、`parse_expression` 用户习惯全部零迁移；WQ101/聚宽同形态 |
| **解析前端** | 字符串 → 结构 | **继续借 `ast.parse` 做词法/语法分析**（白捡的健壮 parser + 现成安全白/黑名单经验），但**立刻 lowering 成自有 IR**，`ast` 节点不出 parse 模块 | 重写 tokenizer 是纯浪费；ast 作为"前端中间态"没有可变性/哈希问题 |
| **内部表示（IR）** | 引擎内一切操作的对象 | **自有 frozen dataclass 节点** | 探针实测（§2.3）：造树 2x、遍历 6x、签名 19x、替换 130x；子树可共享 interning；`Hole` 类型可加（R3）；不再有 ctx/lineno/fix_missing_locations/deepcopy |

即："ast" 在 astv4 里退化为**品牌名与前端实现细节**，不再是架构承诺。GP/MCTS/签名/手术/宏模板全部作用于自有 IR。

**备选**：① 继续 Python ast（省一次重写，但 §2.3 的四类差距 + R1/R3 永远补不上——热启动 GP 的"结构骨架签名"和 AlphaCFG 的"含洞树"在 ast 上都只能硬凑）；② 以 token 序列为主表示（RL 派做法；树操作变串操作，手术与类型检查变难，否决为主表示，保留为投影视图 R7）。

### 轴 2 · IR 的具体形态

```python
# 全部 frozen、可哈希、可共享；节点不带行号/上下文
class Node: ...                                  # 基类
@dataclass(frozen=True)
class Var(Node):   name: str                     # 变量（CLOSE…）
@dataclass(frozen=True)
class Const(Node): value: int | float            # 字面量（int/float 即槽类型，S1-1 延续）
@dataclass(frozen=True)
class Call(Node):  name: str; args: tuple[Node, ...]          # 原语/宏调用（位置实参；关键字在 lowering 期归位）
@dataclass(frozen=True)
class BinOp(Node): op: str; left: Node; right: Node           # + - * / // % ** 与比较/布尔/三元（或全归约为 Call，见 D2-b）
@dataclass(frozen=True)
class Hole(Node):  hint: str = ''                # 部分表达式的开放位（R3；一期可先不启用，类型预留）
```

要点：
- **关键字实参在 lowering 期归位为位置实参**（v3 宏已按 `FuncSpec.params` 归位，推广到全体）⇒ IR 里只有一种调用形态，手术/签名/求值零分支；
- `BinOp` 是否归约为 `Call`（Lisp 化）见拍板项 D2-b——归约后 IR 只剩 4 种节点，打印时还原中缀；
- interning（同构子树共享同一对象）天然可做：GP 种群内存与去重双赢；
- 与 Python ast 的互转（`to_ast`/`from_ast`）保留为适配出口，供过渡期和调试。

### 轴 3 · 求值模型

| 候选 | 内容 | 评价 |
|---|---|---|
| E-a 逐列解释（v2） | 每列一次 AST 递归 | 已淘汰（v3 证明可编译化） |
| E-b 逐列闭包（v3） | 每表达式编译一次闭包链，N 列共享 | 实测收益温和（峰值 1.41x @ N=30），**cs 路径 0.99x 无收益**；cs_* 仍靠求值期树改写 |
| **E-c 面板原生** | 形状推导一遍 + 全部原语原生吃 2D：ts 内核包 axis-0 numba 列循环（**内部调用现有 1D njit 内核**，每列计算顺序逐位不变）；cs_* 只是 `axis=1` 的普通原语；TA-Lib 族走带列循环的适配内核 | **删整层**：resolver/_CSHoister/求值期树改写/deepcopy/`_CS_RESOLVED_n` 全部消失；1D/2D 政策缝隙（P2-28/P2-29）整类愈合；numba 列循环可 nogil/可 prange。**parity 由构造保证**（外壳逐列调旧内核，不是靠测试撞） |
| E-d 全表达式融合/codegen | 整式编译成一个 numba 函数，融合中间数组 | 收益真实但工程量大（numba 不吃 dict 环境、调试栈深）；**定位为 E-c 之后的可选加速器，不做一期目标** |

**推荐 E-c**。纪律红线：**只允许给现有 1D 内核包 2D 外壳，任何人不得顺手"优化"内核本体**（浮点顺序一变 parity 即破）。1D 单品种场景是退化 (T,1) 还是保留快车道，见 D3-b。

### 轴 4 · 类型与约束的位置

- **槽位级类型**：v3 `Slot` 已做到（int/float、pool、hard 域），astv4 保留并把"可优化参数及其域"做成一等出口（R5，FactorEngine 贝叶斯微观优化的接入口）。
- **输出类型**（Numeric/Boolean，R11）：论文证据分歧（策略类 DSL 强类型实证有效；主流因子挖掘无类型）。**建议**：声明层为每个原语加可选 `out_kind ∈ {numeric, predicate}` **事实标注**（廉价、不强制）；保型变异/根类型约束由搜索侧用该事实 + ScopeSpec 自行组装——引擎不内化"必须保型"的策略（C3）。
- **约束位置**：生成层内嵌（R4）——采样器按声明**构造即合法**（v3 第 0 层已验证方向）；事后校验闸保留给手写/LLM 入口（parse 期 arity + 字面量值域闸不变）。

### 轴 5 · 事实与策略的边界（SearchSpace 拆分）

按 R8 + C3 + **Y2（search 红线）**，把 v3 `SearchSpace` 拆成两半：

| 留引擎（事实/机制） | 出引擎（策略，落 `utils/search`） |
|---|---|
| `arity` / `slots` / `slot_domain` / `catalog` / `by_category` / `check` / `check_call` / `violations` | `sample_call` / `sample_params` / `resample_slot` / `sample_function` / `build_call`（采样器实现由 gp/v51 现有逻辑平移，**直接消费 `core/declarations.py`**——版本中立数据层，满足 search"零引擎依赖"红线；rng 顺序契约随迁，Y4） |
| 树事实与编辑：`walk` / `sites` / `param_sites` / `replace` / `swap` / `prune` / `mask` / `simplify` / `depth` / `expr_str` / `same` | 结构签名**口径**（精确/去参数/交换律规范化的选择与组合；§2.2 四套键并存现状的收敛方向） |
| 签名**原料**（子树枚举、规范化原语、交换律算子事实）+ 一个默认键 | 去重/FSA/频繁子树监控策略、谱系库、档案 |
| 造树：`make_var` / `make_const` / `make_call` | 种子策略（MacroSeedFactory 已在 search，注入式零引擎依赖 = Y2 的现成范式）、预算、适应度 |

**Y2 的架构含义（盘点新发现，本文采纳）**：声明层事实上要服务**两个互不 import 的消费方**（引擎、搜索）。`core/declarations.py` 已是纯数据；采样器读 core 的声明数据（Slot/池/域），引擎把同一声明编译成注册表——**声明下沉、解释各半**：采样语义在 search，求值语义在引擎，两者的公共输入只有 core 数据。这与"引擎可换代，原语不换代"同构：**搜索可换代，声明不换代**。

引擎承诺三件事（写进契约面文档）：① 同一表达式求值逐位一致；② 树形/变量/原语/槽域事实可查；③ 宏展开确定且唯一。**不承诺**：签名等价口径、去重口径、深度预算、采样分布。

### 轴 6 · 增量搜索支持（部分表达式）

IR 预留 `Hole` 类型（轴 2），配套三个原语：`holes(tree)` / `leftmost_hole(tree)` / `expand(tree, hole, production)`——production = 一个原语名或子树。这把 AlphaCFG 的"最左非终结符展开"、AlphaSAGE 的"开放叶加 token"、掩码-再展开统一为一个机制。**建议一期只预留类型与接口，二期启用**（等首个 CFG/GFlowNet 类消费方出现，避免为想象中的需求建逻辑）。

---

## 4. 方案空间（粗粒度选型）

| 方案 | 内容 | 根治什么 | 结构收益 | 性能预期 | parity 风险 | 工作量估 |
|---|---|---|---|---|---|---|
| **A 延续收口** | 走完 v3 既定路线（D5 对象化、契约面收窄、消费端迁 v3） | 注册面卫生 | 小 | +0x | 极低（现有锁） | 小（周级） |
| **B 面板原生** | 轴 3 = E-c | 求值模型（删一整层） | 大 | 中~大（cs 路径首获益） | 低（外壳构造保证） | 中（~30 内核包壳 + 门面重写） |
| **C 自有 IR** | 轴 1/2 | IR 寄生 + R1/R2/R3/R7 | 大（GP 主战场 2~130x） | 中（GP 侧） | 中（树操作全重写，求值不动） | 中~大 |
| **D 融合后端** | 轴 3 = E-d | 无（纯性能） | 小 | 大（需先 B） | 中 | 大 |
| **E 外包成熟引擎** | polars/pandas.eval 等 | — | — | 未知 | **不可接受**（NaN/rank 口径不可控，历史回测可比性作废） | —（否决） |

**推荐组合：B + C 一体设计、分期实施；D 作为三期可选加速器；A 的内容（对象化/契约面收窄）拆进各期顺手做。**

理由：
- 只做 A：v3 的两条没动的轴（IR、求值模型）原样带进下一代，论文证据（§2.1）与探针（§2.3）都指向这两条轴才是搜索侧的真实瓶颈；
- B 与 C **正交但互为放大器**：IR 换了之后，求值期树改写（E-b 的 cs 路径）是在新 IR 上重写一遍手术逻辑——一次做对就是面板原生，避免在 ast 上改写一遍再在 IR 上重写一遍；
- 顺序上 **C 先行或并行**（IR 是地基，B 的编译器直接写在新 IR 上）。

---

## 5. 推荐组合（astv4 = C + B）的细节形态

> 本节是"如果 §4 拍板通过"的评审用草图，不是实施稿。

### 5.1 目录与依赖（单向无环；零外依赖 = C4）

```
utils/ast/v4/
  __init__.py    契约面装配（守卫测试固化名单）
  errors.py      DSLError 族（搬用 v3）
  ir.py          Node/Var/Const/Call/BinOp/Hole + walk/depth/same + interning
  parse.py       字符串 →（ast.parse 前端）→ lowering → IR；关键字归位；契约闸
  printer.py     IR → DSL 字符串 / token 序列（全括号前缀）/ Python 代码 / ast（适配出口）
  registry.py    CALLABLES 单表 + Slot + 事实出口（catalog/arity/slots/check/violations）
  surgery.py     sites/param_sites/replace/swap/prune/mask/simplify（全公共名，P2-20 根治）
  signature.py   签名原料 + 默认键（口径族在 utils/search）
  compile.py     IR → 面板原生求值（形状推导 + 2D 内核派发 + ranked 终局）
```

消费 `utils/ast/core`（内核 + 声明），不反向依赖任何模块。

### 5.2 求值主路径（面板原生）

```
字符串 ──parse──▶ IR（关键字已归位、字面量已过闸、宏节点保留）
       ──compile──▶ 形状推导（每节点标 panel/scalar；cs_* 只是 axis=1 原语）
                  ▶ 宏按声明展开（三层同源纪律延续：求值/签名/手术共用同一展开口径）
                  ▶ 生成 2D 执行计划
       ──eval_panel──▶ 整面板执行（ts 内核 = 1D njit 的 axis-0 外壳，逐列逐位一致）
                  ▶ 终局 inf→NaN → ranked 截面排名（_cs_rank_core 不变）
```

### 5.3 签名族（R2 的落法）

```
引擎出原料：walk / children / slot_values / 交换律算子表（声明层加 commutative: bool 事实）
引擎出默认键：key_exact(tree)（全结构+参数；缓存键推荐）
消费侧组装：key_shape（去参数，FSA 用）、key_canon（交换律规范化，去重用）、
           结构骨架（热启动 GP 用）——均为原料的组合，引擎不加第四个名字
```

### 5.4 宏模型

T1/T2/T3 原样搬用，模板载体换成 IR：`FuncSpec.template: Node`；`walk_opaque_macros` 概念简化为 IR 谓词。宏 ≡ 手写展开式的签名等价 = 默认键按展开式算（延续 v3 `canonical_key` 决策）。

### 5.5 多视图投影（R7）

| 投影 | 方向 | 服务谁 |
|---|---|---|
| DSL 字符串 | 双向 | 人 / LLM / 存量表达式资产 / parity 基线 |
| token 序列（全括号前缀） | 双向 | RL 系（2401.02710）、序列模型编码（AlphaSAGE 对照组形态） |
| Python 代码 | 单向导出 | FactorEngine/CogAlpha 式"表达式↔代码双表示"、调试 |
| Python ast | 双向 | 过渡期适配、与 v2/v3 回归对拍互操作 |

### 5.6 契约面规模目标

约 **26±4 名**（对齐《astv2升级v3设计方案.md》卷 II-C§5 的收窄目标；守卫测试固化，增删皆红）。完备性核对单 = **Y1 八件**（盘点实测的最小完备集）：

| Y1 件 | astv4 出口（形态） |
|---|---|
| parse（带闸）/ unparse | `parse_expression` / `expr_str`（IR 版） |
| depth + node_count | `depth` / `node_count`（IR 单一实现，退役现存三份） |
| walk + sites + replace + simplify | `walk` / `sites` / `param_sites` / `replace` / `simplify`（+`swap`/`prune`/`mask` 论文增量） |
| canonical_key + subtree_hash | 签名原料 + 默认键（`key_exact`） |
| build_call + sample_* + siblings | **在 `utils/search`**（读 core 声明，Y2），引擎侧只留 `make_*` 与事实查询 |
| scope 解析 + check | `constraints.py` 存活（ScopeSpec 链 IR 无关，~600 行零改动）；引擎出 `check`/`violations` |
| evaluator(tree) 面板求值 | `eval_panel`（契约3 第一参数由 ast.Expression 换 IR——factor/v6 ~3 处、signals/v5 ~6 处适配） |

采样/签名口径/谱系/档案均不在契约面（轴 5）。

---

## 6. 与 v2/v3 的关系和迁移路径

### 6.1 三代同堂期纪律

- **v2 冻结口径不变**（2026-10-06 用户明确）：astv4 任何工作**不触碰** `utils/ast/v2`（含注释）。parity 基线从 v2 只读投影。
- **v3 的处置**是拍板项（D11）。事实前提：v3 外部消费端**零迁移**（唯一接入的 `utils/search/seeds.py` 走注入式）⇒ 没有三轨并行的外部负担，只有仓库内负担。
- **core 不动**：内核与声明继续版本中立；astv4 是 core 的第三代消费引擎；v2 自带内核副本的隔离不变。

### 6.2 迁移顺序（若 B+C 通过）

| 阶段 | 内容 | 验收 |
|---|---|---|
| 0 | 本文拍板 + 契约面名单冻结 | 拍板清单全勾 |
| 1 | IR + parse/lowering + printer + surgery + signature 原料（**不动求值**：compile 先复刻 v3 闭包语义） | IR 与 v3 的互转往返一致；字符串级 parity（同一表达式串 → 同值） |
| 2 | registry/Slot/事实出口迁移 + **面板原生求值**（E-c）+ 宏模板换 IR | 逐列 tobytes parity（v2 基线，含 cs 嵌套/宏/1D 全族）；回归方法论复用 v3 套件改写 |
| 3 | 消费端迁移试点（建议 gp/v51 先行——它是手术/签名/采样的最大消费方）+ 采样器迁 `utils/search`（读 core 声明，Y2）+ rng 顺序契约逐行对齐或显式切点（Y4）+ 消费端旧债清偿（Y5：mcts/v2 裸 parse 接闸、`Individual._sig` 死兜底、元组池假设 ×3、MCTS 三键并一） | gp/v51 同 seed 对照（或断代声明 + 新版本切点）；Y5 四项清零 |
| 4（可选） | D 融合后端 / Hole 启用 / out_kind 保型组装的搜索侧落地 | 按需 |

**不做的事**：不为 astv4 做"v3 兼容适配层"（零封装原则）；不在一期启用 Hole；不动 `ts_ar_resid` 内核（P2-24 QR 单独立项）。

---

## 7. 风险与红线

| # | 风险 | 等级 | 缓解 |
|---|---|---|---|
| R-a | IR 重写面大，手术/签名/造树的消费断点估错 | 中 | 断点已有逐文件盘点（§2.2 F.1：震中 ~1830 行五文件）；gp/v51 试点先行 |
| R-b | 面板原生求值的 parity 口径需重写（不再是 v2↔v3 对拍，而是逐列对 1D 内核） | 中 | 验收脚本化：`∀原语 ∀列: kernel2d(x,d)[:,j] == kernel1d(x[:,j],d)`（tobytes）；外壳纪律红线（轴 3） |
| R-c | 三代同堂期的维护漂移（v2 冻结 / v3 停更 / v4 在建） | 中 | D11 拍板 v3 去留；文档互指；任何共享语义改动只进 core |
| R-d | 为想象中的需求过度建设（Hole / out_kind / token 视图没有首个消费方） | 中 | 一期只预留类型与接口（轴 6）；每个能力绑定一个真实消费方才启用 |
| R-e | rng 顺序断代使历史搜索轨迹不可复现 | 低 | Y4：逐行对齐 `_build_call_args` 顺序，或声明版本切点（P1-18 有先例） |
| R-f | **冻结层爆炸半径**：surgery 同构副本在 gp/v5·gp/v6·mcts/v1，旧 surgery 一改全碎 | 中 | Y3：`surgery.py` 永不动；新手术面纯新增；冻结层永久走旧路径（不演进 ⇒ 无维护成本） |
| R-g | 采样外移后 search 侧误 import 引擎（破自身红线） | 低 | Y2：采样器只 import `utils.ast.core`；search 包内加 import 守卫测试 |
| **红线 1** | 数值语义 = core 内核；引擎换代**不改任何内核数值**（B 只包壳） | — | parity 逐位比对为验收闸 |
| **红线 2** | 失败必须明确报错，禁止静默算错 | — | 契约闸/槽校验延续 v3 口径 |
| **红线 3** | 一个语义一个名字，不留别名、不留双路 | — | 契约面守卫测试 |
| **红线 4** | 引擎零策略（C3）；策略外移必须有真实承接方（`utils/search`），不许悬空 | — | 轴 5 表格即检查单 |

---

## 8. 待拍板清单（逐条勾选）

### 主轴

| # | 议题 | 选项 | 我的建议 |
|---|---|---|---|
| **D1** | IR 选型 | ① 自有 frozen IR（语法面保留 Python 表达式子集）② 继续 Python ast ③ token 序列为主 | **①**（§2.1 R1/R3 + §2.3 探针；② 把已证实的差距带进下一代） |
| **D2-a** | 表面语法 | ① 保持 Python 表达式子集 ② 自定义语法 | **①**（存量资产与 LLM 出口零迁移） |
| **D2-b** | BinOp 是否归约为 Call（IR 只余 4 种节点） | ① 归约（Lisp 化，打印时还原中缀）② 保留中缀节点 | **①**（节点种类越少，手术/签名/求值分支越少；代价是 printer 多一层还原，~50 行）——弱建议，可议 |
| **D3-a** | 求值模型 | ① 面板原生 E-c ② 闭包逐列 E-b（v3 现状）③ 融合 E-d | **①**；E-d 降级为三期可选加速器 |
| **D3-b** | 1D 单品种路径 | ① 退化为 (T,1) 面板走同一路径 ② 保留 1D 快车道 | **①**（单一路径愈合 P2-28/P2-29 缝隙；若实测 1D 回归明显再开 ② 的后门） |
| **D4** | 部分表达式（Hole） | ① IR 预留类型与接口，二期启用 ② 一期启用 ③ 不做 | **①**（绑 AlphaCFG/GFlowNet 类首个真实消费方再启用） |
| **D5** | 输出类型（Numeric/Boolean） | ① 声明层加 `out_kind` 事实标注，强制策略留搜索侧 ② 引擎内建强类型保型 ③ 不做 | **①**（R11 证据分歧；GPTL/STVGP 式强类型可由搜索侧用该事实组装） |
| **D6** | 约束位置 | ① 生成层内嵌（构造即合法）+ 手写/LLM 入口保留校验闸 ② 仅事后校验 | **①**（延续 v3 第 0 层方向，R4） |
| **D7** | SearchSpace 拆分 | ① 事实留引擎、采样策略迁 `utils/search`（采样器直接读 core 声明，不破 search 红线，Y2）② 整体留引擎 ③ 整体外移 | **①**（R8 + C3；采样器由 gp/v51 现有逻辑平移，值域采样出口必须给全——否则 MCTS 6 个辅助函数无法退役，§2.2）<br>⚠️ **2026-10-08 用户拍板改写为 ②**：采样落 `v4/space.py`（`SampleSpace`），理由与代价见文末「实施记录」 |
| **D8** | 结构签名 | ① 引擎出原料 + 默认键，口径族在消费侧 ② 引擎内建三口径全家桶 ③ 全部外移 | **①**（R2；默认键服务缓存，口径服务策略） |
| **D9** | 宏模型 | ① T1/T2/T3 搬用，模板换 IR ② 重新设计 | **①**（三层同源纪律延续） |
| **D10** | 谱系/档案 | ① 引擎只保证树可哈希可序列化，谱系 DAG 在 `utils/search` ② 引擎内建谱系 | **①**（AlphaPROBE 证据：DAG 是元数据层） |
| **D11** | 落地形态与 v3 去留 | ① 新建 `utils/ast/v4`，v3 停更转维护（消费端零迁移 ⇒ 无三轨外部负担），v2 继续冻结 ② 原地改 v3 改名 v4 ③ v4 直接替换 core 之上引擎层并硬删 v3 | **① 或 ②**（① 干净但多一个目录名；② 省一次契约面再冻结。③ 不建议——v3 parity 套件是现成验收资产） |
| **D12** | 语义重订闸 | ① parity 红线包含既有全部语义（含 1D inf 保留等政策缝隙）② 借换代收口 P2-28/P2-29（1D/2D 政策统一），记版本切点 | **②**（换代是统一政策缝隙的唯一低成本窗口；但须显式声明切点，历史回测对照分层） |

### 配套确认项

| # | 议题 | 建议 |
|---|---|---|
| S1 | `ts_ar_resid`（全池期望成本 82%） | 与 astv4 **解耦**，P2-24 QR 路线单独立项评估（引擎换代救不了它） |
| S2 | surgery.py 旧私有名消费面 | astv4 手术面**纯新增**，旧 `surgery.py` 永不动（Y3 冻结层爆炸半径）；gp/v51·mcts/v2 迁移时改 import（10 个跨包文件），冻结层永久走旧路径 |
| S3 | 首个试点消费方 | **gp/v51**（手术/签名/采样最大消费方；迁移即验证 C2 出口完备性；断点已有逐文件清单 §2.2 F.1） |

---

> **下一步**：拍板 D1~D12 后，按 §6.2 阶段 0/1 出实施稿（含契约面名单、parity 验收脚本形态、逐文件断点清单）。

---

## 9. 实施记录（波次台账）

### 9.1 波一 + 波二（2026-10-08 · gpv53 立项）

**触发**：用户「参考 gpv52b 架构构建 gpv53、原生适配 ast v4、减少转换；且 ast v4 将来服务 MCTS v3
⇒ **先优化 ast v4 的消费接口（原生、通用）**，再建 gpv53」。

**决策偏离登记 —— D7=① 被改写为「采样落 v4 内」**（用户 2026-10-08 拍板）：

| 项 | 内容 |
|---|---|
| 原定 | D7=①：事实留引擎、采样策略**逐出**引擎落 `utils/search`（配套 Y2） |
| 现定 | 采样落 **`utils/ast/v4/space.py`**（`SampleSpace`），引擎自带 |
| 理由 | 改动集中、上手快；v4 当时**零消费端**（全库 grep 零命中），接口可自由塑形 |
| 代价 | v4 的 **C3「引擎零策略」口径需重新表述**；原方案 **Y4（rng 顺序逐行对齐）作废** |
| 缓解 | 接口做成「**纯事实 + rng → IR**」：不做范围解析（`ScopeSpec` 仍留 `constraints.py`）、不做形状权重、不做深度预算（深度经 `subtree` 回调注入）⇒ **不含 GP 专有语义，MCTS v3 可直接复用**；`space.py` **不 import `constraints`**，C4 零外依赖守住 |
| 版本切点 | 采样 rng 消耗顺序**重新定义为 v4 基线**并文档化；验收 = **消费端自身同 seed 可复现 + 语义正确**，不再跨引擎对拍 |

**本波实际交付**：
- `v4/space.py`（`SampleSpace` 六出口 + `slot_const`）；`v4/__init__.py` 契约面收窄 69 → 49
  （`CONTRACT_CALLS` 28 ∈ 26±4 / `CONTRACT_DECLS` 21）+ 守卫测试；`v4/AI.md` 新建；
  `regression_test.py` 11 → 21 项。
- **消费端暴露并修复的 v4 缺陷共 4 类**（原计划只预期 printer 一类）：
  ① printer 四处算子投影（KeyError / `and`→`or` / `not` / `**` 结合性）；
  ② **嵌套比较**打印成链式比较、产物不可回收（本波新发现）；
  ③ `ScopeFacts.violations` 把算子 Call 误报为"函数越界"（验证闸全量误报）；
  ④ 参数位护栏只收数值 Const ⇒ **枚举槽不可写**（GP 改不动枚举维度）。
- `utils/gp/v53/` 新建（首个 v4 消费端）：造树/变异/交叉全部路径寻址纯函数、零深拷贝；
  范围校验换 `ScopeFacts`；`regression_test.py` 10 项全绿；同 seed 可复现。
- `factor/v6/hardware.py` **纯新增** `make_evaluator_ir`（IR 评估入口）。
- 真实验证（31 行业 × 1698 天，`tmp/gpv53_e2e.py` / `tmp/gpv53_vs_v52b.py`）：
  v53 独立复算差值 **0.0**（口径自洽）；3 seed 同题对照 v53 均值 **0.7955** vs v52b **0.6925**，
  v53 胜 2/3 seed，耗时 74s vs 78s（**断代口径，不比对逐位一致**）。

**未做（挂账）**：④ `constraints.py` 约束器族的 IR 适配（v53 已绕过，用 `ScopeFacts` 替代）；
§2.5 Y5 的 mcts/v2 裸 parse 接闸等旧债；parity 闸升 `tobytes()` 位级（本轮用户未选）。

### 9.2 波三（2026-10-08 · 真实链路对照暴露"打印→回收结构无损"缺陷 3 处）

**触发**：用户要求"在 `AI_tez` 找一个真实案例，用 gpv53 / gpv52b 做测试"。
案例 = `AI_tez/exp14/03-a-v52b与v53真实链路对照.py`（399317.SZ 真实日线 +
`DescriptiveFitness` / `ICFitness`，pop=300/gen=30/depth=4，与 exp14-01-a 同预算）。

**发现（判据 = "打印 → 回收结构无损"，即 `same(t, parse(expr_str(t)))`）**：
v52b 侧池超界 0，v53 侧池出现 **2 条 depth=5**（配置 `max_depth=4`）。定位后确认
**不是引擎越界**，而是 v4 的"树 ↔ 字符串"链不闭合，共 3 类同源缺陷（后两类还更重）：

| # | 缺陷 | 后果 | 修复点 |
|---|---|---|---|
| ⑥ | 带符号数字字面量：`make_const(-1.0)`（单节点 `Const`）vs `parse('-1.0')`（`__op_neg(Const(1.0))`） | 往返 `same=False`、`depth`/`node_count` +1（就是本次误报 depth=5 的直接原因）；同一语义两个 `canonical_key` | `parse._lower` **折叠**带符号数值字面量（单点覆盖槽采样/变异兜底/手写 Const 全部生产方） |
| ⑦ | 三元嵌套：条件位 `(A if C else B) if D else E` 打印成 `A if C else B if D else E` ⇒ 回收为 `A if C else (B if D else E)`；body 位则丢括号 ⇒ 回收直接 `DSLSyntaxError` | **静默改语义**（不报错）＋ **产物不可回收** | `printer._emit`：条件位与 body 位按 `prec+1` 发射（orelse 位保持不加括号 —— 右侧结合是 `cond_expr` 原生形态） |
| ⑧ | 同名 `and`/`or` 嵌套（IR 的 and/or 是 **n 元**，造树/交叉/逻辑变异可产出二元嵌套） | 打印平铺、回收后不同构 ⇒ 同一语义两个键 | `surgery.simplify` 新增**同名布尔展平**（数学无损）；`gp/v53._mutate_logic` 产物统一过 `simplify` |

**含义（写进方法论）**：v4 的验收不能停在"**能解析**"或"**数值相同**" —— 必须
`same(t, parse(expr_str(t)))`。**结构不等价 = 签名不唯一**，直接打击去重与种子接力；
⑦ 的条件位一例更是**静默语义改变**（撞 §7 红线 2）。判据已固化：v4 回归 G 组
`test_roundtrip_structure_lossless_signed_literals_boolop_ifexp`、v53 回归
`test_random_tree_legal_and_roundtrip` / `test_four_mutators_legal_and_structurally_recyclable`
/ 交叉用例（全部断言 `same`）。

**修复后量化（同题同预算同 seed，`exp14/output/v52b_vs_v53_对照报告.md`）**：

| 目标 | v52b best | v53 best | 比 | pool 超界 | 独立复算 |
|---|---:|---:|---:|---:|---|
| descriptive | 0.69932 | 0.71244 | 1.019 | 0 / 0 | ✅ 两侧自洽 |
| ic | 0.16942 | 0.24337 | 1.437 | 0 / 0 | ✅ 两侧自洽 |

回归：v4 **22/22**、v53 **11/11**、v52b 23/23（合计 56 passed）。
〔2026-10-08 v9 订正：原记 v4 "23/23" 系笔误 —— 波三时实测 **22** 条（`22+11+23=56`
与本行括注自洽，原 23 则合计应为 57）；**v9 新增 `simplify` 幂等嵌套用例后回到 23**。〕

**方法论收获**：本轮 8 处 v4 缺陷（投影 5 + 结构无损 3）**全部由真实消费端/真实链路暴露**，
其中 3 处（结构无损）是**领域外的对照实验**（换引擎跑同一真实案例）才逼出来的 ——
只跑合成数据的单元回归**不会**发现它们。这是 §1.2「完善性以真实消费端为准」的第二批实证。

### 9.4 v9 转正（2026-10-08 · 用户拍板：AST v4 与 GP v53 双双转主力）

**触发**：gp/v53 建成 + 真实面板对照通过后，用户当日拍板两次定位翻转 ——
`utils/ast/v4` 转**主力**（v3 转维护）、`utils/gp/v53` 转**主力**（v52b 转维护）。
⇒ **AST 与 GP 主力首次同代（v4 + v53）**；v52b 保留为**对照基线与回退路径**
（仍受兼容性闸门保护）。

**落地（文档面，零代码行为变更）**：
- `ft2/AGENTS.md` v7 → v8 → v9：阅读路由 / 引擎版本状态（AST + GP 两张表）/ 快速导入 /
  §4 主力清单 / §5 导入示例 / §6 调用链 / §7 声明解读权 / 兼容性闸门范围；
- `utils/ast/AI.md`：v3 转维护、v4 主力；并**订正**其"D7=① 采样器落 `utils/search`"
  的过时表述（实为 `SampleSpace` 落 v4 包内，偏离登记见 `v4/AI.md` §12）；
- `utils/gp/AI.md` 版本块 + `utils/gp/v53/__init__.py` / `utils/gp/v52b/__init__.py` 头注释。

**回归补至与维护版对等（B1 挂账清偿）**：`utils/gp/v53/regression_test.py`
**11 → 31 项** —— 自 `gp/v52b/regression_test.py` 移植 12 个 `test_replaceable_*`
（逐槽注入 + 断言自定义实现**真被调用**）+ S1 协议面守卫 6 项 + 深度端到端 2 项，
并按 v52b 的 **S1-4** 口径**强化**了协议闸用例（要求报文本点名槽位与缺失成员）。
口径：**主力引擎的装配面覆盖不应低于维护版**（v52b 23 项 ⇒ v53 31 项为超集）。
实测 `31/31 passed`（`python utils/gp/v53/regression_test.py` 与 `-m pytest` 双入口同绿）。
移植时的唯一适配：v4 IR 不可变 ⇒ spy 探针的"克隆"直接**共享子树**（v52b 侧须深拷贝）。

**验证侧定性订正（2026-10-08 v9，实测）**：原挂账项写作"v53 能力收窄"，**措辞不准确**。
实测 `gp/v52b/engine.py:26-36` 的默认闸 = `ConstraintManager(SYNTAX)` 且**只 add 一项**
`to_syntax_constraint()` = `SyntaxConstraint(flatten_functions())`，其 `check` 只看
`ast.Call` 的函数名（`constraints.py:143-155`）——**不查变量**；族内其它部分
（分级 `set_level` / `penalty` 软惩罚 / `TypeConstraint` / `SemanticConstraint` /
`FinancialSemanticConstraint`）在 GP 主路径**从未启用**（`default_manager` 才 add Semantic，
而 GP 不用它；唯一其它真实消费者是 `mcts/v2` 与 `llm/engine.py`）。逐项对照：

| 能力 | v52b 默认 GP 路径 | v53（`ScopeFacts.violations`） |
|---|---|---|
| 函数白名单 | ✅ | ✅ 等价 |
| 变量闭集 / 未注册变量 | ❌ 不查（P2-36 越界 5/6 即此洞） | ✅ **更强** |
| arity 区间 | ❌（Type 未启用） | ✅ **更强** |
| 深度上限 / 恒等冗余 | ❌（Semantic 未启用） | ✅ 造树预算 + 变异后置 + `simplify` |
| 冗余嵌套 `cs_rank(cs_rank)` | ❌ | ✅ **本波补**（见下） |
| 逐参类型匹配 `input_types` | ❌ | ❌（v4 无该事实，两侧都未启用） |
| **自定义校验插点** | ✅ 可注入任意实现 | ❌ **唯一真实收窄** |
| 分级 / 软惩罚 | 未用 | ❌（零消费者的抽象） |

⇒ 准确结论：**默认验证能力是超集，收窄的只是"自定义插点"**；而 `ScopeFacts.violations`
本身**已是目标形态**（无状态、无分级、不短路地返回全部违约、直接吃 IR）。

**本波补的原子能力**：`v4/surgery.py::simplify` 新增**幂等原语嵌套** `f(f(x)) → f(x)`
（`f ∈ {cs_rank, abs, sign}`）。准入判据 = **数值实测恒等**：`cs_rank/abs/sign` ✅
（三重亦塌缩），而 **`log(log(x)) ≠ log(x)` ❌ ⇒ log 明确排除** —— v3 的
`SemanticConstraint` 把它当搜索启发式拒绝，照搬进 `simplify` 会**静默改数值语义**（红线 2）。
回归锁定：`test_simplify_idempotent_nesting_and_log_excluded`（v4 回归 22 → **23 项**）。
放"改"侧而非"判"侧，合 `constraints.py` 自己的"**先简化后验证**"约定。

**仍未做（挂账）**：`constraints.py` 约束器族的 IR 适配；**自定义校验插点** —— 将来若要做，
按 `Callable[[Node], List[str]]`（与 `violations` 同形、可列表拼接）加**一个**可选槽，
**不重建分级 / manager / 软惩罚**（零消费者的抽象）；`utils/ast/AI.md` 的 U3
「core + v4 双层说明」重写；parity 闸升 `tobytes()` 位级（本轮用户未选）；§2.5 Y5 旧债。

### 9.5 v9 续：P2-36 收口 + 自适应聚焦（"分布可动、边界不可动"）

**触发**：用户复盘"当初为权重聚焦设计了原语函数与变量两个门闸，方案是否合理"⇒
逐代（v51/v52/v52b/v53）核对后发现两条结构性结论，随后用户拍板实施。

**设计结论（跨代有效，已写入文档与记忆）**：

1. **门闸的真实形态是"2 类侧 × 3 维度"，不是两个门闸** —— 函数维度两道（生成加权 +
   验证白名单）、变量维度一道半（验证侧缺维度）、参数维度一道半（验证侧 TypeConstraint
   未启用）。函数维度无事故的根因 = `ResolvedScope.flatten_functions()` 是**单一来源**
   同时喂两道；变量维度出事故（P2-36）的根因 = "生效变量集"**多出口**（`allowed_variables`
   带兜底 / `resolved.variables` 无兜底 / 验证侧无此维度）。
2. **"按维度各建检查器"是被表示形态绑架的设计** —— `SyntaxConstraint` 只会遍历
   `ast.Call` ⇒ 结构上表达不了变量维度。正确形态（v4 已实现）= **一份声明 → 一份事实
   （含全部维度）→ 一道全树扫描**：验证的维度集自动等于声明的维度集。
3. **"双道闸"原则保留且已被实测兑现**：生成侧的洞活了四代，最终由 v53 的第二道闸兜住
   （`gp升级方案.md` §5.3 收口数据）。
4. **灵活性加在分布层，刚性留在边界层**：运行期改**边界**（候选集/闭集）会摧毁"实验结论
   可归因于声明"（契约7 立身之本），不做；自适应聚焦只动**分布**。

**P2-36 收口**（详见 `gp升级方案.md` §5.3 末）：`_unbiased_cfg` 改读 `cfg.allowed_variables`
（修法一），v52b + v53 各 ~2 行；修前 v52b 越界 5/6 进入评估、v53 由闸兜住，修后全部归零；
`random.choices(k=1)` 恒一次抽样 ⇒ 非软偏置配置逐位不变（镜像与复现基线均不破）。
回归：两引擎各 2 条定向用例（**P2-36 首条**）。

**自适应聚焦（v53 独有，v4 零改动）**：`EvolutionConfig.weight_provider`
（`(gen, island_idx, direction_report) -> Optional[Mapping]`，默认 None = 逐位不变）；
引擎每代每岛重建 `tree_config.space`（`SampleSpace` 构造闸拒绝越界键），`facts` 不换
（`space` 加 setter、`facts` 保持只读 —— 设计原则 API 化）。顺带支持**每岛子空间**
（island_idx）。背景：自适应权重是 **v5 有**（`_update_direction_weights` EMA 闭环）、
**v6 换到选择层**（AURORA softmax）、**v51–v53 都没有**的能力（`DirectionTracker` 纯报告）——
本条把它以 provider 形态接回，且只接分布层。回归 4 条：结构不变量 / 越界键 ScopeError /
同 seed 复现 / 每岛覆盖。回归总数：v53 **35**、v52b **25**、v4 **23**（合计 83 passed）。

**显式不做**：变量侧自适应（6 变量收益小，挂账）；验证侧插点/软惩罚（`quick_filter` /
`Fitness.compute` 已覆盖）；运行期改边界；**`input_types` 逐参类型匹配评估为不做**
（2026-10-08 实测 `tmp/probe_type_check.py`：结构性类型错误——换位/向量进标量槽/布尔进
int 槽——生成侧不可能产出、外部输入由内核参数校验以 `DSLParamError` 拦截（不静默、
失败计数器已分类）；且**布尔→数值（0/1 面板）是刻意的合法语义自由度**，指标代数的根基
（如 `ts_mean(CLOSE > OPEN, 20)` = 20 日上涨占比）——严格类型会剪掉此类合法 alpha，
重蹈"高级别约束剪掉意外 alpha"的覆辙；唯一的实际价值（LLM 反馈的错误细分类）由
`failure_counter` 分类 + `DSLParamError` message 承载即可）。登记此条以避免将来重复讨论。
