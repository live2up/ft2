

> AI 助手自动加载。**根据任务领域，按需读取对应模块的 AI.md 以获取最新 API 速查、架构图和参数说明。**
>
> **版本：v13 | 更新日期：2026-10-22（v12 = C 方案落地：AST v4 最小核 + utils/search 适配层，契约面 42→41；v13 = 文档口径统一：删除 ast v2 后的引擎状态表、契约面计数、采样/键族/范围链路径全网对齐）**

> **[C 方案 · 2026-10-22 用户拍板]** 历史债务模式"消费端缺什么 → v4 临时加出口"
> （契约面 69→48→42 两度收窄史；且 gp/v53 经 constraints 缺省锚间接依赖 v3 registry）
> 按方案 C 一步到位重构。**分层尺子 = 只装"与 IR 表示层同变化轴"的件**：
> - **v4 核**：解析/投影（`parse_expression`/`expr_str`/`expand_macro`）、求值
>   （`eval_panel`）、结构事实（`walk`/`depth`/`node_count`/`same`）、手术
>   （`get`/`sites`/`param_sites`/`const_data_sites`/`replace`/`simplify`）、
>   造树（`make_var`/`make_const`）、`ScopeFacts`/`Expression` + 声明面
>   （IR 五型/算子词汇/`OPERATORS`/`py_scalar`/`Slot`/错误族）。
> - **search 适配层**：`sampling.py`（`SampleSpace`——D7 再翻转）、`keys.py`
>   （键族统一收拢）、`scope.py`（范围链，`RegistrySources` 注入式无锚）、
>   `scope_adapter.py`（双生子合并 + `v4_sources`/`v3_sources` 版本锚工厂）。
> - 顺带清偿：mcts 挂账①（diversity IR 化）②（orchestrator 私有名）、
>   gp/v53 `_OP_ARITY` 双源与 `const_data_sites` 欠接线、v4 `FUNC_REGISTRY` 别名。
> - 设计稿：`docs/plans/2026-10-22-ast-v4-kernel-search-adapter-design.md`。

## 按需读取规则

| 任务涉及 | 应先读取 |
|----------|----------|
| 回测引擎 / 账户管理 / 指标计算 / 基准对比 | `core/AI.md` |
| Notebook 可视化报告 / 图表 / 表格 / HTML 模板 | `notebook/AI.md` |
| 因子挖掘 / 因子轮动 / 因子检验 / 适应度计算 | `factor/AI.md` |
| 择时信号 / 表达式引擎 / Walk-Forward / 市场宽度 | `signals/AI.md` |
| GP 遗传编程（**主力 v53**（AST v4 原生）；**v52b / v52**（AST v3）转维护） | `utils/gp/v53/__init__.py`（**主力**：模块分工 + 依赖纪律）+ `utils/gp/v52b/__init__.py`（**维护版**：对照基线与回退路径）+ `utils/gp/AI.md`（主体仍是 v5 用法，版本块已 2026-10-22 更新为「现存 v53/v52b/v52，其余已删」） |
| MCTS 蒙特卡洛树搜索（**主力 v3**（AST v4 原生）；v2 / v1 已随 ast v2 删除） | `utils/mcts/v3/__init__.py`（**主力**：模块分工 + 断代声明 + 三键决策 + 挂账清单）+ `utils/mcts/mcts架构.md` |
| 搜索契约 / orchestrator 编排 / 因子归档 | `utils/search/__init__.py` + `utils/search/规范架构.md` |
| DSL 原语 / AST 解析 / 变量注册 / **AST 引擎（主力 v4；v3 维护）** | **`utils/ast/v4/AI.md`（v4 消费手册，主力）** + `utils/ast/v4/__init__.py`（**主力契约面**）+ `utils/ast/AI.md`（顶层导航：共享件/v3/v4/冻结边界）+ `utils/ast/v3/__init__.py`（维护版契约面，供既有消费端） |
| 原语声明数据 / numba 内核（**v3/v4 及未来引擎**的公共底座） | `utils/ast/core/declarations.py` + `utils/ast/core/__init__.py` |
| 多模块交叉（如 信号回测→报告输出） | 按依赖顺序读取多个 AI.md |

> `utils/` 各子模块（gp/mcts/search/ast）均有独立文档。
> **新探索统一走 factor/v61 评估硬件 + v53 GP + MCTS v3（三者 AST v4 原生同代）**；GP `v52b`/`v52` 转维护（对照基线与回退路径；此处版本号指 GP 家族，与 AST v4 无关）。
> **2026-10-21 断代清理**：`utils/ast/v2` 连同其绑定引擎栈 `gp/v5` · `gp/v51` · `gp/v6`（AURORA） · `mcts/v1` · `mcts/v2` · `factor/v5` 已**整体删除**（提交 `0180260`，91 文件 / −26,775 行）——文档提到它们的地方一律是**沿革记录**，不是可用模块。

> **〔沿革〕文档同步状态（2026-10-08 v9）**：本文件为**当前权威口径**。当日两次定位翻转均已
> 落到代码头注释：**AST** v4 主力 / v3 维护（与 `utils/ast/AI.md` 正文的"v4 已转主线"
> 一致；该文按《astv2升级v3设计方案.md》U3 重写为「core + v4 双层说明」仍挂账）；
> **GP** v53 主力 / v52b 维护（已同步 `utils/gp/AI.md` 版本块 + 两个 `__init__.py` 头注释）。
> `utils/gp/AI.md` 正文主体仍是 v5 用法（已加注指向）。

### 引擎版本状态（2026-10-22 C 方案后 · **本节为当前口径**）

> 〔2026-10-22 重写〕原「2026-10-08 v8 翻转」口径已被两轮变更覆盖：① 2026-10-21 删 ast v2 + 全部 v2 绑定引擎栈（`0180260`）；② 2026-10-22 C 方案把采样/键族/范围链下沉 `utils/search`。下方保留的旧数字、旧目录名仅作沿革，**现行事实以本块 + `utils/ast/v4/__init__.py`（契约面）+ `utils/ast/v4/AI.md` 为准**。

**现存引擎（git 实存，2026-10-22 核对；2026-11-16 更新回归项数）**：

| 家族 | 主力 | 维护 | 已删除 |
|---|---|---|---|
| AST | `utils/ast/v4`（契约面 41 名 = CALLS 18 + EXT 6 + DECLS 17；13 模块 3,626 行） | `utils/ast/v3`（契约面 + 52 项回归，仅既有消费端） | `utils/ast/v2`（2026-10-21） |
| GP | `utils/gp/v53`（AST v4 原生，回归 52 项，2026-11-16 实测） | `utils/gp/v52b`（AST v3） | `v5` · `v51` · `v6` · **`v52`（2026-10-29 退役）** |
| MCTS | `utils/mcts/v3`（AST v4 原生，回归 47 项，2026-11-16 实测） | — | `v1` · `v2` |
| factor | `factor/v61`（AST v4 原生，回归 19 项，2026-11-16 实测） | `factor/v6`（AST v3，服务 gp/v52b） | `v5`（含 `v5/llm`） |

> **[契约] 2026-11-16 分数符号假设**：`fitness` **不保证为正**（零费率+rf=0.02 下 17% 个体为负，
> 接费后 **50%**）。故搜索层所有「乘性缩减 / 阈值比较」必须**符号感知**：
> 正分走原乘法（**逐位不变**，历史结论可比），负分走加法惩罚。已修 `gp/v53` parsimony +
> aurora 归档门槛、`mcts/v3` 相似度折扣；**零分是合法分数**（仅 `None` 表示未评估）。
> **未修挂账**：`mcts/v3` 的 `BayesianUCB` 在 `Q<−0.64` 区间选择方向反转（见
> `utils/mcts/v3/__init__.py` 挂账 ④，禁止用 tanh 绕过）。
> 详见 `utils/gp/AI.md` §7.1、`factor/AI.md` 口径表、`审核意见.md`。

**AST**：主力 `utils/ast/v4`——自有 IR（`Var/Const/Call/Hole`）+ 路径寻址手术；**搜索系能力不在核内**：`SampleSpace` → `utils/search/sampling.py`、键族 → `search/keys.py`、范围链 → `search/scope.py`（`RegistrySources` 注入式）。v4 消费端 **3**：`gp/v53` · `mcts/v3` · `factor/v61`（同代 AST v4 原生）。**`utils/ast/v3` 维护**：现存消费端 `factor/v6` · `signals/v5` · `utils/llm`（暂停开发）· `gp/v52b`；缺陷可修、**不接收新功能/新消费端**。〔2026-10-29：`gp/v52` 退役（零生产引用、无 regression_test），v3 消费端由 5 个降至 4 个。〕

**GP**：

| | 版本 | 说明 |
|---|---|---|
| **主力** | `utils/gp/v53` | `GPEngineV53`；**AST v4 原生**（2026-10-08 波二建成、同日 v9 转正）；架构与 v52b 同构，表示层为 frozen IR（路径寻址、零深拷贝、子树可共享）；**断代**（不与 v52b 同 seed 复现；验收 = 自身同 seed 可复现 + 语义正确）；回归 **52 项全绿**（2026-11-16 实测；含同 seed 复现用例 + I 组负分符号/零分哨兵）；真实 31 行业面板端到端 + **5 seed 分布对照**（均值 0.7719 vs 0.7003 / 最差持平 / v53 方差较大，见 `docs/archive/astv4方案_归档20261022.md` §9.1/§9.4/§9.5） |
| **维护** | `utils/gp/v52b` | `GPEngineV52B`；AST v3 原生（2026-10-07 建）。**转维护**：保留作**对照基线与回退路径**，既有调用继续可用、缺陷可修，不再接收新功能/新消费端；因其绑 v3 维护版，与 v53 存在口径差异（裸默认池、`canonical_key` 键形、rng 断代）。**P2-36 已修**（2026-10-08 v9，生成侧改读 `allowed_variables`，非软偏置配置逐位不变，见 `gp升级方案.md` §5.3） |
| 其他 | **`v5` · `v51` · `v6`（AURORA）已于 2026-10-21 随 ast v2 删除**（`0180260`，目录已空）· `v52` AST v3 维护版（无外部消费）· `v4` 已归档 · `v3` 已删除 | 此行版本号指 GP 家族，与 AST v4 无关 |

> `utils/gp/` 只有一份 `AI.md`（**正文主体仍是 v5 用法**——v5 已删除，仅作 API 沿革参考；版本块已于 2026-10-22 更新为「现存 v53 / v52b / v52，其余已删」）；**v52b 与 v53 均无独立 `AI.md`** —— 以各自 `__init__.py` 头注释 + 本文件为准。

**MCTS**：

| | 版本 | 说明 |
|---|---|---|
| **主力** | `utils/mcts/v3` | `MCTSEngineV3`；**AST v4 原生**（2026-10-08 v10 建成转正，gp/v53 后第二个 v4 消费端）；**组件可替换架构**（动作/选择/签名/多样性/监控/缓存/最优追踪全 Protocol 化 + `prior_fn`/`partial_scorer`/`forest_policy` 三挂点，默认 None ⇒ v2 语义对齐——论文方法→组件映射见 `.trae/documents/mcts-v3-astv4适配方案.md` §4.3）；**断代**（canonical_key 键形 / rng 顺序 / 手术语义三处切点，不与 v2 同 seed 复现；验收 = 自身同 seed 可复现 + 语义正确）；回归 **47 项全绿**（2026-11-16 实测；A 造树 / B 七动作 / C 三键分工 / D 装配面 / E 注入槽 / F 协议 / G 验证闸含深度闸+类型闸 / I 相似度折扣符号）+ 真实 31 行业面板端到端 + relay 与 gp/v53 互喂冒烟；模块分工、断代声明、三键分工（Y5"三键并一"改判为"分工显式化"）、挂账清单（search/llm 的 IR 适配、orchestrator 私有名）见 `v3/__init__.py` 头注释 |
| ~~维护~~ | ~~`utils/mcts/v2`~~ **已删除** | 随 ast v2 于 2026-10-21 删除（`0180260`）；`experiment.py` 的 `mcts_v2` 工厂已先行移除（现仅 `gp_v53` / `mcts_v3`）。原 P2-20（直取 `utils/ast/surgery.py` 私有名）随之消失，无需处置 |
| 其他 | ~~`v1`~~ **已删除** | 单体 MCTS，随 ast v2 于 2026-10-21 删除 |

### AST 引擎状态（2026-10-22 修订；下表为 2026-10-08 沿革快照）

> **版本号语义（2026-10-06 定）**：**表示换代 ⇒ 主版本号；能力/口径演进 ⇒ 次版本号**。
> v3 → v4 换的是"树是什么、怎么被寻址"（表示层）⇒ 故为主版本；v4 内部的
> E-c / 采样器 / 类型化等不动表示 ⇒ 走 v4.x。
> **[2026-10-22 标注]** 下表是 2026-10-08 三轨快照：**v2 列已因删除失效**（2026-10-21），
> **v4 列的采样面已迁 `utils/search`**（C 方案）；现行清单见上方「现存引擎」表。

| | `utils/ast/v2`（**已删除**） | `utils/ast/v3`（维护） | `utils/ast/v4`（主力） |
|---|---|---|---|
| 定位 | **冻结保留**（求值逐位一致，parity 红线锁定） | **维护阶段**（2026-10-08 v8 转入：既有 8 个消费端继续用、缺陷可修、**不接收新功能/新消费端**；52 项回归留作 parity 参照） | **主力**（2026-10-08 v8 用户拍板转正；阶段 1 + 消费面 + 首个消费端 `gp/v53` 均已建成） |
| 树类型 | `ast.Expression` | `ast.Expression` | **自有 frozen IR**（`Var/Const/Call/Hole`） |
| 求值模型 | 每列一次 AST 递归解释 | 每表达式编译一次闭包链，N 列共享 | 同 v3（IR 闭包；阶段 1 逐位镜像） |
| cs_* 机制 | 求值期树改写（deepcopy + NodeTransformer） | 编译期提升（`_CSHoister`） | 阶段 1 镜像 v3；阶段 2 E-c 改面板原生 |
| 宏 | 求值期特殊路径 | 注册表 template（树中保留），compile 期展开 | 同 v3；展开源 `parse._substitute`（`expand_macro` 已上契约面，签名键族跨包消费） |
| 声明 | `FunctionSpec` 可变、9 处解读点 | frozen dataclass + `SearchSpace` 六出口（含 rng） | frozen dataclass + **`ScopeFacts` 只出事实**；**采样策略在 `utils/search/sampling.py`（`SampleSpace`）**——`space.py` 已于 2026-10-22 删除（D7 再翻转，见 `v4/AI.md` §12） |
| 错误 | 三足鼎立 | 单一基类 `DSLError` | 同 v3（搬用） |
| 手术面 | 无（消费端直取 `surgery.py` 私有名） | `v3/node_ops.py`（就地改，返回 bool） | `v4/surgery.py`（纯函数 + 路径寻址，返回新树） |
| 入库回归 | ~~`v2/regression_test.py`（44 项）~~ **已删除** | `v3/regression_test.py`（52 项） | `v4/regression_test.py`（**49 项**；C 方案把 E 组签名 6 项 + H 组采样 6 项随迁 `utils/search/test_sampling_keys.py` **23 项**；2026-10-22 常量值域收口 +2；2026-10-28 D1 修复 +6、±inf 判据补漏 +2、**D2 修复 +7**）；另 `gp/v53`（**52 项**）· `mcts/v3`（**47 项**）· `factor/v61`（**19 项**），2026-11-16 实测全绿 |

- **新代码 / 新探索一律写 v4**：`from utils.ast.v4 import ...`（经顶层契约面 `CONTRACT_CALLS`/`CONTRACT_DECLS`；`v4/<子模块>` 属内部实现，随版本变动）。**v3 进入维护**：既有消费端继续用、缺陷可修，不再接收新功能/新消费端。
  〔2026-10-08 v8 用户拍板翻回"v4 主力"——同日早些曾因 v4 零消费端翻转为"v3 主力"；现 v4 消费面前置与首个消费端（gp/v53）已全部就位。〕
- **消费端现状（2026-10-29 实测；`gp/v52` 退役后）**：AST **v4 消费端 3 个** —— `gp/v53` · `mcts/v3` · `factor/v61`。AST **v3 消费端 4 个** —— `factor/v6` · `signals/v5` · `utils/llm` · `gp/v52b`（`utils/search/seeds.py` 零引擎依赖，文件头已声明不 import `utils.ast`）。**v2 消费端 = 0**（连同引擎已删）。〔2026-10-22 时为 v3 消费端 5 个，含 `gp/v52`；该版 2026-10-29 退役。〕
  - 〔`factor/v6`（v3 后端）**转维护**；其 v4 IR 路径转正为 `factor/v61`（AST v4 原生，主力栈 gp/v53 + mcts/v3 配套）。〕
  - 〔2026-10-21 用户拍板〕**`utils/llm` 暂停开发** —— 全库**零生产消费端**（无实际对接方；自 2026-08-28 建成未接入任何真实流程）。口径：不接收新功能 / 新对接 / 新消费端，缺陷可修、注释可改；**不做 AST 换代**（不接 v4 / factor-v61 主力栈）、**不做 IR 适配**（`utils/mcts/v3` 挂账 ③ 暂缓）。保留**只读可运行**状态（契约4 `LLMProvider` / `parse_llm_seeds` 与 `utils/search/llm_interface.py` 仍在用）；重启时从"接 v4 IR + 落实真实对接方"两件事起。
  - 〔`mcts/v2` 已删除（2026-10-21），原 P2-20（直取 `utils/ast/surgery.py` 私有名）随之关闭。〕
- **v4 前置清单（2026-10-08 波一/波二/波三后）**：① ~~`printer` 的 `to_ast` / 算子名表缺陷~~ ✅ **已修**（投影 5 处：KeyError / `and`→`or` / `not` 投影 / `**` 结合性 / **嵌套比较**；另修"打印→回收结构无损" 3 处：**带符号字面量** `parse` 折叠 / **三元嵌套** 条件位与 body 位加括号 / **同名布尔嵌套** `simplify` 展平 —— 后 3 处由真实链路对照暴露；回归 G 组锁定）② ~~入库回归缺失~~ ✅ **已入库**，C 方案后 **32 项**、常量值域收口后 **34 项**、**2026-10-28 D1 修复后 42 项、D2 修复后 49 项**（E 组签名 + H 组采样原 12 项随迁 `utils/search/test_sampling_keys.py`，现 23 个测试函数） ③ `ScopeFacts` 消费：**采样器现落 `utils/search/sampling.py`（`SampleSpace`）** —— 2026-10-08 曾拍板落 v4 内（D7=②），2026-10-22 C 方案**再翻转回 search 层**（D7 再翻转，登记见 `v4/AI.md` §12 与 `docs/archive/astv4方案_归档20261022.md` §9.1）；**语义层校验仍未出口**（`utils/ast/constraints.py` 约束器族绑 Python `ast`，文件现 556 行、范围链已迁 `search/scope.py`；喂 v4 IR 的失败形态是**静默判非法**；**v53 已绕过** —— 范围校验改走 `ScopeFacts.violations`，IR 原生）④ ~~契约面未冻结、无 `v4/AI.md`~~ ✅ **已完成**（**现行 41 名 = `CONTRACT_CALLS` 18 + `CONTRACT_EXTENSIONS` 6 + `CONTRACT_DECLS` 17**，2026-10-28 双向契约登记后实测；沿革：69 → 47（26+21）→ 42 → 41 → 42 → **41（Hole 降内部类型）**。守卫测试 `test_contract_face_frozen` 三表增删皆红 + `consumer_contract_test.py` 双向登记；`v4/AI.md` 已建）。
  - 〔订正 2026-10-08（波一/波二实测）：原记"`and`→`or` / `not` 投影 / `**` 左结合 **三条已修复**"**不准确** —— 那三条只对 `expr_str` 成立（它一直用 `_NOT_NAME` / `BOOL_NAMES`）；`to_ast` 的三条路径**当时全坏**（无消费端故无人测），`expr_str` 的 `**` 判据也仍写裸名 `'pow'` ⇒ `(a**b)**c` 打印丢括号、重解析成右结合（**语义静默改变**）。此外**首个消费端又暴露三类**：嵌套比较打印成链式比较（产物不可回收）、`ScopeFacts.violations` 误报算子越界（验证闸全量误报）、参数位护栏拒枚举常量（枚举槽不可写）。全部已修并补入回归。〕
- **版本中立资产在 `utils/ast/core`**（numba 内核 + 原语声明 + 变量 + 宏数据）—— **引擎可换代，原语不换代**。新增原语改 `core/declarations.py`，**只对 v3/v4 及未来引擎生效**。
- **求值回归**：`utils/ast/v3/regression_test.py`（52 项，维护版基线）。改 v3 求值语义必须先跑它。**v4 入库回归 49 项为 golden 自指纹**（2026-10-21 起重定性，**不再 import v3**；见 `utils/ast/v4/regression_test.py` 头注释）。
- **〔封存〕v2 三节（独立性 / 冻结口径 / 逐字节 parity）**：`utils/ast/v2` 已于 **2026-10-21 删除**（提交 `0180260`），以下三条历史约束**不再有作用对象**，保留仅作沿革：① v2 生产代码零包外依赖（自带 `v2/functions.py`）；② **⛔ astv2 冻结、含注释与文档级不受理**（2026-10-06 用户明确）；③ v2 回归 2 处已登记的跨模块依赖（`utils.ast.constraints` / `utils.gp.v51`）。**v3 的 parity 参照仍以自身 52 项回归为准。**

### v4 建设与消费端接入记录（2026-10-08 波一/二/三 → 2026-10-22 C 方案）

**AST v4 现状（2026-10-28 双向契约登记 + `Hole` 降内部类型后）**：**13 个非测试模块 / 3,626 行**；契约面 **41 名**（`CONTRACT_CALLS` 18 + `CONTRACT_EXTENSIONS` 6 + `CONTRACT_DECLS` 17，守卫测试 `test_contract_face_frozen` 三表增删皆红）；**双向契约登记 `consumer_contract_test.py`**（4 个消费端登记 `names` / `internal_ir`，两向断言：登记 ⊆ 契约面、实际 ⊆ 登记；另冻结 4 个 IR 节点字段形状）；事实面 `ScopeFacts`（2026-10-28 增 `has` / `is_macro` / `spec_of`，闭环「声明解读权归引擎」）；**采样面在 `utils/search/sampling.py`**（`SampleSpace`，D7 再翻转）；**常量值域投影在 `v4/values.py`**（6 个消费点全部收口：printer / canonical_key / structural_key / diversity / compile / panel_vm）；入库回归 **49 项**（2026-10-28 D1 修复 +6、±inf 判据补漏 +2、D2 修复 +7）+ `utils/search/test_sampling_keys.py` **23 项**。

〔沿革〕**2026-10-22**：C 方案收窄 42 → 41，常量值域收口又回 42；**2026-10-28**：`Hole` 按 R-d 降内部类型（`mask()` 全库零调用、骨架零真实消费），42 → **41（现行）**。**2026-10-08** 波一/二/三补齐消费面并跑通真实 31 行业面板，由 gp/v53 反向暴露并修复 3 类缺陷；当时口径为契约面 26+21=47、采样落 `v4/space.py`、回归 23 项 —— **三项均已被 C 方案改写**。

**gp/v53 状态**：**主力**（`utils/gp/v53/`，回归 **52 项**全绿，2026-11-16 实测；同 seed 可复现；真实 31 行业面板端到端 + **5 seed 分布对照**见 `docs/archive/astv4方案_归档20261022.md` §9.1/§9.4；P2-36 收口、自适应聚焦与分布证据见 §9.5）。

**gp/v53 前置清单** —— 来源：`gp/v52b` 的只读消费面映射（v52b 已 100% 绑 v3 公共面，是一条干净的迁移基线）：

1. ~~采样器未落位~~ ✅ **已落 `utils/search/sampling.py`**（`SampleSpace`：`sample_call` / `sample_params` / `resample_slot` / `sample_function` / `build_call` / `siblings`，产 v4 IR）。**D7 两度翻转**：2026-10-08 拍板落 v4 内（原定迁 `utils/search`），2026-10-22 C 方案翻回 search 层；**模块搬家未改逻辑**，rng 顺序基线不变，断代声明见 `search/sampling.py` 文件头与 `v4/AI.md` §13。
2. ~~无 `parent_map` 出口~~ ✅ **结构性消解**：v4 用 `Path` 路径寻址 —— 变异/交叉按**路径**定位（`sites` / `param_sites` 直接给出位点），"子节点 → 父节点"映射在 v4 下不再需要（v52b 自造的 46 行随之退役）。
3. **语义层校验无出口** —— `utils/ast/constraints.py` 的约束器族（`BaseConstraint` / `SyntaxConstraint` / `SemanticConstraint` / `TypeConstraint` / `ConstraintManager`）**绑 Python `ast`**，C 方案后只剩该族（556 行），服务维护版 gp/v52b 验证闸。**范围链已迁 `utils/search/scope.py`**（`ScopeSpec` / `resolve_scope` / `weights_to_scope_spec`，零 ast 依赖 + `RegistrySources` 注入式，主力栈与维护栈共用）。喂 v4 IR 的失败形态是**静默判非法**（`gp/v52b/population.py` 已记录同族事故：`ast.walk(str)` 抛 `TypeError` 被 `try/except` 吞 ⇒ 全体个体 `fitness=-999`），撞红线 2「禁止静默算错」。
   → **v53 的处置（2026-10-08 波二）**：**绕过该族** —— 范围校验改走 v4 `ScopeFacts.violations`（IR 原生、明确报错），注入槽位 `constraint_manager` → `scope_facts`。约束器族本身的 IR 适配仍**挂账**（等真实需求再动，避免为想象中的需求建设）。
   → **定性订正（2026-10-08 v9，实测）**：原记"v53 能力收窄"**措辞不准确** —— 实测 `gp/v52b/engine.py:26-36` 的默认闸**只 add 一项** `SyntaxConstraint(flatten_functions())`，其 `check` 只看函数名（`constraints.py:143-155`，**不查变量**）；族内其余（分级 `set_level` / `penalty` 软惩罚 / `TypeConstraint` / `SemanticConstraint` / STRICT）在 GP 主路径**从未启用**。⇒ **默认验证能力 v53 是超集**（多查变量闭集 + arity），**唯一真实收窄 = 自定义校验插点**。若将来要做插点，按 `Callable[[Node], List[str]]`（与 `violations` 同形）加一个可选槽，**不重建分级 / manager / 软惩罚**。另：v3 `SemanticConstraint` 唯一无替代的规则（冗余嵌套）已按"实测恒等"口径补进 `v4/surgery.simplify`（`cs_rank/abs/sign` 幂等 ✅；**`log` 排除** —— `log(log(x)) ≠ log(x)`）。

> 另两处口径（非阻塞，波二已按此定）：`canonical_key` 键形变化（v3 `(Add:k1|k2)` → v4 `add(k1,k2)`）⇒ 跨代缓存 / 去重键**不兼容**（v53 用 v4 键，断代）；motif 库键从 `ast.unparse` 改为 `expr_str` ⇒ 已存库需重键或清库（v53 的 motif 是进程内构建、不落盘，无迁移成本）。

## 技能入口（工作流路由，与 AI.md 互补）

上表解决"这个模块的 API 是什么"，技能解决"接到任务该走哪条路"。**任务模糊、或需要跨模块串联时，先加载 `ft2` 导航技能**。

| 技能 | 何时用 |
|---|---|
| `skills/ft2/` | **导航层，优先**：判断该用哪个子技能 / 读哪份 AI.md |
| `skills/ft2-backtest/` | 回测/账户分析/Walk-Forward，含三条路径选型 + 19 指标表 |
| `skills/ft2-factor/` | 因子探索/GP v53（v52b 转维护）/MCTS v3，含契约3 两段式与实测坑 |
| `skills/ft-notebook/` | HTML 报告生成，含三类章节模板 |

**命名规范**：目录名 = SKILL.md `name`，当前技能名为 `ft2`（导航根）· `ft2-backtest` · `ft2-factor` · `ft-notebook`（2026-12-10 用户指定）。

**双份结构**：`ft2/skills/` 是**维护源**（随本仓库提交），`~/.workbuddy/skills/ft*` 是**生效副本**（WorkBuddy 只从这里加载）。改完维护源需同步到用户级，命令见 `skills/README.md`。

- 技能内的版本状态、导入路径**以本仓库源码为准**；发现冲突先信源码，并回修技能。
- **不写死数字常量**（版本号/原语数）—— 这类硬编码是过期重灾区，一律指向权威文件。
- 三个技能均带自包含模板（合成数据可跑）：`references/backtest_templates.py`、`factor_search.py`、`template_report.py`，运行加前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1`。

## 快速导入

```python
import sys; sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

# ── 核心回测 ──
from core import Engine, AccountAnalyzer, context, OrderSide, BenchHolder

# ── 因子轮动（v61 主线，AST v4 原生；v6 转维护） ──
from factor.v61 import make_evaluator, IndustryFitness, FacEngine, FactorExpression
#   v61 的 make_evaluator 收 **v4 IR Node**（= gp/v53 Individual.tree / mcts/v3 node.tree），
#   同一 evaluator 可同时注入 gp/v53 与 mcts/v3（一对多注入）。
# 维护版（服务 gp/v52b，新代码勿用；mcts/v2 已删除，v6 现只配 v52b）：
# from factor.v6 import make_evaluator

# ── 择时信号（v5 主线） ──
from signals.v5 import Expression, SigEngine, stateful_signal

# ── 搜索算法（v53 GP + MCTS v3 主力，AST v4 原生同代；v52b / v52 转维护） ──
from utils.gp.v53 import GPEngineV53, TreeGenConfig as TreeGenConfigV53
from utils.mcts.v3 import MCTSEngineV3, ActionConfig, EngineConfig
# 维护版（对照基线与回退路径，新代码勿用）：
# from utils.gp.v52b import GPEngineV52B
# MCTS v2 / v1 已于 2026-10-21 随 ast v2 删除，无维护版可用

# ── 搜索契约与编排 ──
from utils.search import (
    SeedSpec, SearchReport, EvaluatorSpec, FitnessSpec,
    ExpressionRecord, InMemoryArchive, DiversitySpec,
    SearchEngine, IndividualLike,
)
from utils.search import orchestrator  # relay() GP↔MCTS 互喂种子

# ── DSL 基础设施（消费端一律经 utils.ast.v4 顶层 — 主力版本契约面） ──
from utils.ast.v4 import (
    parse_expression, eval_panel, register_function, register_variable,
    register_macro, Expression, ScopeFacts, expr_str,
    get, sites, param_sites, replace, simplify,   # 手术面（留核）
)
# 维护版（仅供既有 v3 消费端，新代码勿用）：
# from utils.ast.v3 import parse_expression, eval_panel, AstExpression, SearchSpace

# ── 搜索适配层（2026-10-22 C 方案：采样/键族/范围链迁 utils.search） ──
from utils.search.sampling import SampleSpace, slot_const      # 采样（D7 再翻转）
from utils.search.keys import (canonical_key, subtree_keys,     # 键族统一收拢
                               structural_key, structural_subtree_keys)
from utils.search.scope import (ScopeSpec, CategoryScope, PrimitiveScope,  # 范围链
                                resolve_scope, weights_to_scope_spec,
                                narrow_by_variables, RegistrySources)
from utils.search.scope_adapter import (v4_sources, v3_sources,           # 版本锚工厂
                                        default_scope_spec, to_flat_pool)

# ── Notebook 报告 ──
from notebook import Notebook
```

> **v3 → v4 契约面对照（2026-10-22 C 方案后）**：`utils/ast/v4` **不导出 `SearchSpace`
> 也不导出 `SampleSpace`** —— 采样层与键族已下沉 `utils/search`（`sampling.py` /
> `keys.py`），范围链在 `search/scope.py`（`RegistrySources` 注入式、无缺省锚）。
> 故 v4 的写法是：
> ```python
> from utils.ast.v4 import (ScopeFacts, Expression, parse_expression,
>                           eval_panel, expr_str, sites, param_sites, get,
>                           replace, simplify, OPERATORS, py_scalar, Slot, ...)
> ```
> 核 = 解析/投影 + 求值 + 手术 + IR/声明事实（`ScopeFacts` / `OPERATORS` /
> 算子词汇）；搜索系件走 `utils.search`。完整出口名单见 `utils/ast/v4/__init__.py`
> 的 `CONTRACT_CALLS`(18) / `CONTRACT_EXTENSIONS`(6) / `CONTRACT_DECLS`(17)
> （守卫测试锁定，增删皆红），手册见 `utils/ast/v4/AI.md`。
> 照旧例写 `from utils.ast.v4 import ... SearchSpace / SampleSpace` 会 `ImportError`。
> 分层守卫：`utils/search/regression_test.py`（引擎不直取 constraints /
> 适配层不反依赖引擎 / v4 核不依赖 search，三条）。

## 数据约定

- DataFrame: `index=日期`, `columns=股票代码`
- 图表: `{'xAxis': [...], 'series': [...]}`

## 开发规范

- 代码修改添加注释: `# [修复] 2026-05-29 描述`（或 `# [新增]`），格式 `[类型] 日期 描述`
- 修改前先读取源码确认
- 临时脚本/测试文件放 `tmp/` 目录，根目录保持整洁
- 修改引擎核心/公契约前，先与用户讨论方案（用户红线：未明确要求修改时不得直接改代码）
- **核心模块改动：先过兼容性闸门**（2026-09-17）
  - **范围**：`core/` · `utils/ast`（**主力 v4**、v3 维护）· `utils/search` 契约与 Protocol + AST 适配层（采样/键族/**契约7 ScopeSpec 范围链**）· `signals/v5` · `factor/v61`（**主线**，2026-10-21 建）· `factor/v6`（转维护）· `utils/gp/v53`（**主力**）· `utils/gp/v52b`（维护）· `utils/mcts/v3`（**主力**） —— 凡会被外部脚本 / 技能 / 其他模块 import 的对外 API 都算
    〔2026-10-29 调整：`utils/gp/v52` 退役（零生产引用、无 regression_test），退出闸门范围。〕
    〔2026-10-08 v9 调整：GP 主力由 `v52b` 换为 `v53`（AST v4 原生），`v52b` 转维护但仍受本闸保护（对照基线与回退路径）。〕
    〔2026-10-21 调整：`utils/mcts/v2` 随 ast v2 删除，退出闸门范围。〕
  - **破兼容前必查 4 项**：① grep 全库调用点，分清「主线业务代码 / 冻结层 v4·v5 / `skills/` / 文档示例 / 用户脚本」② 是否影响**回测结果可比性**（会让历史 SR 与既有结论作废吗）③ 失败形态是**明确报错**还是**静默算错**（后者必须先消除）④ 回退成本
  - **优先不破**：能加尾部可选参数就不动位置；能加开关就不改默认值；纯元数据字段（不参与计算）宁留不删
  - **必须破时**：旧名/旧语义 **硬删除 + 注释留痕 + 迁移表**（不留别名，同"一个语义一个名字"）；并在回复中**显式列出需用户自查的外部调用**
  - 范例：`register_shortable` / account 层 `register_contract` **硬删除**（grep 确认业务代码零调用 → `[删除]` 留痕 + 迁移表 → 探针重跑逐位一致；同时给出"构造期声明"替代入口 —— `future_config['contracts']` / `account_type` 分流）；反面：`price_tick` / `exchange` 死字段**选择不删**（删了会破坏 `core/AI.md` 的示例调用写法）
- **原语命名：一个语义一个名字，不留别名**（2026-09-14）
  - 别名与主名共享同一实现，却在 GP 权重池内各占 1 个名额 → 同一函数被**变相加权**；且 GP 会采出语义等价、名字不同的表达式，污染结构签名去重
  - 处置 = **硬删除 + 注释留痕**：删除注册处**必须写清删除原因与迁移指引表**（范式见 `utils/ast/v3/registry.py`；v4 侧见 `utils/ast/core/declarations.py` 的 `[删除]` 段），旧代码按表改名**逐步迁移**
  - 原语声明改 `utils/ast/core/declarations.py`（版本中立），**不要**直接写进 v3 的注册代码（v2 已删除）
  - **禁止**做运行时别名解析（保留任何后门都会让"减少调用面"落空）；**新增原语时禁止再注册旧名兼容别名**
- **搜索范围：一份声明、两档表达、双道闸**（2026-09-14，契约7 见 `utils/search/规范架构.md` §8）
  - 范围统一用 `ScopeSpec`（`utils/search/scope.py`，零引擎依赖 · RegistrySources 注入式；2026-10-22 自 `utils/ast/constraints.py` 迁出）：**分类 → 细分原语** 两层；两种形态——分层式（`categories=`）与扁平式（原语列表，分类自动归属）；**权重可省略**（省略即集合档，供 MCTS 等非概率引擎消费）
  - **物理约束优先（原则 V）**：变量闭集声明（`var_allowlist`）⇒ 自动剔除变量需求越界的原语；被剔除项若属"用户显式聚焦"⇒ **报错**（冲突不静默）；剔除必须可见（`ResolvedScope.dropped`）
  - **双道闸**：同一范围同时喂生成侧（GP 两级按权重采样 / MCTS 展平集合）与验证侧（`SyntaxConstraint` 硬拒绝越界）；种子/motif **豁免但必须记录**
  - 搜索空间类参数必须有**安全默认**（裸配置即可运行且不含诊断类）；"必须显式"只留给无法给出合理默认的参数（如 `evaluator`/`fitness`）
  - **新增范围/聚焦能力前先读契约7**，不要另造字段——历史上的 GP 7 个分散字段与四条泄露即由此而来
- **封装决策准则：v4 只做标准接口，便利性归外层**（2026-10-29 用户定）
  - **前提**：AST v4 契约面 **41 名保持不变**。任何"让调用更方便"的诉求**不得往 v4 核里加出口**——那是契约面 69→48→42 膨胀史的重演路径。v4 只装"与 IR 表示层同变化轴"的件。
  - **新增任何封装层前，按顺序过三条判据**：
    1. **概念收敛**：封装后调用方要理解的概念数**变少**（如把「ScopeSpec → resolve_scope → to_flat_pool → ScopeFacts」4 个概念收成 `SampleSpace.from_scope(weights=...)` 1 个）。没减少 = 纯负担，不做。
    2. **非薄壳**：封装体做的是**组合多个 v4 调用**或**领域语义固化**，不是给已有 API 换名字。✅ `make_evaluator(...)` / `FacEngine.backtest(...)` / `GPEngineV53(...)`；❌ `def my_parse(s): return parse_expression(s)`（即 §2 零封装原则反对的对象）。
    3. **不反向侵入**：封装层**单向依赖** v4，不要求 v4 为它新增出口/字段/分支。违反 = 重演"消费端缺什么 → v4 临时加出口"的历史债务。
  - **一句话判据**：**封装只有在「调用方少学了概念」时才成立。** 若封装后调用方仍需理解 v4 全部概念，这层应删。
  - **已符合的现状**（可作范式）：`SampleSpace.from_scope` / `search.keys` / `factor/v61 make_evaluator` / `GPEngineV53` / `MCTSEngineV3` —— 都单向依赖 v4 且都真的减少了调用方概念数。
  - 详细论证与反面清单见 `docs/archive/astv4简化思路_归档20261029.md` §7。

## 外部模块调用准则

AI Agent 或外部项目调用 ft2 时，遵循以下原则保障上下文沟通简洁：

### 1. 命名对齐 ft2 规范

| 场景 | ft2 规范 | 外部模块应使用 |
|------|----------|---------------|
| OHLCV 数据 | `data`（不是 `raw_data` / `df` / `klines`） | `data` |
| 因子排名面板 | `panel`（不是 `ranked` / `factor_df` / `fv`） | `panel = expr.evaluate_ranked(data)` |
| 回测结果 | `analyzer`（不是 `result` / `backtest` / `r` / `bt`） | `analyzer = FacEngine.backtest(...)` 或 `analyzer = SigEngine.backtest(...)` |
| 信号序列 | `signal`（不是 `sig` / `signals` / `pred`） | `signal` |
| 额外特征 | `extra_features`（不是 `features` / `feats` / `ctx`） | `extra_features` |
| 表达式字符串 | `expr` / `buy_expr` / `sell_expr` | `expr` / `buy_expr` / `sell_expr` |
| 品种名称映射 | `symbol_names`（如 `{'801010.SI': '农林牧渔(申万)'}`） | 嵌入 DataFrame `name` 列即可自动传递 |

### 2. 零封装原则

直接调用 ft2 API，不要创建中间封装层：

```python
# 好 — 直接调 signals.v5，无中间函数
from signals.v5 import stateful_signal, SigEngine
signal = stateful_signal(data, buy_expr, sell_expr, max_hold=10)
r = SigEngine.backtest(signal, data, mode='fast')
# 好 — 直接调 factor.v61，无中间函数
from factor.v61 import FactorExpression, FacEngine
panel = FactorExpression("cs_rank(ts_roc(CLOSE, 20))").evaluate_ranked(data)
r = FacEngine.backtest(panel, assets, top_n=3, mode='fast')

# 坏 — 又包一层，Agent 需要学两套 API
def my_backtest(data, b, s):
    sig = stateful_signal(data, b, s)
    return SigEngine.backtest(sig, data)
r = my_backtest(data, buy_expr, sell_expr)
```

### 3. 显式传参，不依赖闭包

```python
# 好 — 参数显式传递
signal = stateful_signal(data, buy_expr, sell_expr, extra_features=ef)
r = SigEngine.backtest(signal, data, mode='fast', start_date=start_date)

# 好 — factor.v61 显式传参
r = FacEngine.backtest(panel, assets, top_n=3, mode='full',
    bench_label='399317.SZ', fee_config={'commission_rate': 0.0003})

# 坏 — 依赖闭包变量，模板复制后跑不通
def stateful_engine(data, buy, sell):
    return stateful_signal(data, buy, sell, extra_features=extra_features)  # extra_features 从哪来？
```

### 4. 能主线就用主线

ft2 已有功能的不要手写。主力版本：`core`（v3）、`signals.v5`、`factor.v61`、`utils.gp.v53`、`utils.mcts.v3`、`utils.ast.v4`（AST v3 / GP v52b·v52 / **factor v6** 转维护，见上方「引擎版本状态」）。
〔2026-10-08 v9 订正：AST 主力由 v3 翻回 v4、GP 主力由 v52b 换为 v53（均为用户拍板）；两者同日转正，故 AST 与 GP 主力**首次同代**（v4 + v53）。〕
〔2026-10-21 订正：factor 主力由 v6 换为 **v61**（AST v4 原生评估硬件层，配套 gp/v53 + mcts/v3 主力栈）；v6 转维护，服务 gp/v52b（mcts/v2 已删除，v6 不再有 MCTS 配套）。〕

```python
# 好 — 用现成函数
from signals.v5.validate import signal_correlation
corr = signal_correlation(signals, data)

from factor.v61 import FactorExpression
panel = FactorExpression("cs_rank(ts_roc(CLOSE, 20))").evaluate_ranked(data)

# 坏 — 自实现同样逻辑
def my_correlation(signals, data):
    ...  # 45 行手写计算

def my_momentum(data):
    ...  # 手写截面排名+时序ROC
```

### 5. 保持 import 链简单

```python
# 好 — 直接从顶层导入
from signals.v5 import stateful_signal, SigEngine
from factor.v61 import FacEngine, FactorExpression
from utils.gp.v53 import GPEngineV53
from utils.mcts.v3 import MCTSEngineV3
from utils.ast.v4 import parse_expression, eval_panel, Expression
from utils.search import SeedSpec, SearchReport, ExpressionRecord, InMemoryArchive

# 坏 — 多层 import 跳转
from signals.v5.expression import stateful_signal
from signals.v5.engine import SigEngine
from factor.v61.expression import FactorExpression
from utils.gp.v53.engine import GPEngineV53
from utils.ast.v4.parse import parse_expression
```

**AST 版本边界（2026-10-28 双向契约登记更新）**：AST 引擎消费端**一律经 `utils.ast.v4` 顶层**导入——`v4/__init__.py` 是**主力版本契约面**（`CONTRACT_CALLS` 18 + `CONTRACT_EXTENSIONS` 6 + `CONTRACT_DECLS` 17 = 41 名，守卫测试锁定，增删皆红）；**唯一例外**：`Hole` 已于 2026-10-28 降为内部类型（零真实消费），消费端（mcts/v3 / search keys / diversity）显式走 `from utils.ast.v4.ir import Hole` 并登记在 `consumer_contract_test.py` 的 `internal_ir`；搜索系能力（采样/键族/范围链）经 `utils.search` 适配层。`v4/<子模块>`（errors / ir / **values** / declarations / registry / facts / parse / printer / compile / panel_vm / surgery / expression）属内部实现，随版本变动。〔`signature.py` / `space.py` 已于 2026-10-22 删除——内容迁 `search/keys.py` / `search/sampling.py`〕**v3 转入维护**：`v3/__init__.py` 作为**维护版契约面**仅供既有消费端继续使用（见上方「AST 引擎状态」）。
唯一例外：需触碰**私有件**的内部测试，可走子模块路径。
〔2026-10-08 v8 用户拍板翻回"v4 主力 / v3 维护"——同日早些曾因 v4 零消费端翻转为 v3 主力；现前置（消费面 + 首个消费端 gp/v53）已全部就位。〕
**`utils/ast/v2` 已于 2026-10-21 删除**（连同其全部绑定引擎栈：`gp/v5`·`gp/v51`·`gp/v6`·`mcts/v1`·`mcts/v2`·`factor/v5`，提交 `0180260`）——全库**不存在 v2 路径**，任何 `import utils.ast.v2` 都会 `ModuleNotFoundError`。现存维护版只到 **v3**（契约面见 `utils/ast/v3/__init__.py`）。

```python
# 好 — 顶层版本契约面（切下一代只改此处一处）
from utils.ast.v4 import parse_expression, eval_panel, ScopeFacts
# 好 — 搜索系能力走 search 适配层
from utils.search.sampling import SampleSpace
from utils.search.keys import canonical_key

# 坏 — 子模块深路径（内部实现的物理布局）
from utils.ast.v4.parse import parse_expression

# 坏 — 新代码 import 维护版 v3（v2 已删除）
from utils.ast.v3 import parse_expression
```

### 7. 声明解读权归引擎（2026-10-04 定；2026-10-08 v8 起 v4 为主力消费面，v3 对应面留作维护版参照）

**消费端不许自己读 `FuncSpec` 字段推导采样**。一律经 `SearchSpace` 六出口：

| 需求 | 用 | 不要手写 |
|---|---|---|
| 造一棵调用 | `space.build_call(name, rng, subtree=...)` | 遍历 `data_vars` + `param_pool` + `param_ranges` |
| 采全部标量槽 | `space.sample_params(name, rng)` | `rng.choice(spec.param_pool)` |
| 改一个参数（变异） | `space.resample_slot(name, slot, rng)` | 自己数「pool 起点 / ranges 起点」偏移 |
| 采函数名（加权） | `space.sample_function(rng, weights=...)` | 自己遍历 `FUNC_CATEGORIES` 合成权重 |
| 换同元数函数 | `space.siblings(name)` | 自己遍历注册表比 arity |
| 范围验证 | `space.check(tree)` / `violations(tree)` | 自己判变量闭集 / diagnostic 隔离 |

手术面同理：改树用 `v3/node_ops`（`sites` / `param_sites` / `replace` / `simplify`），**不要** import `utils/ast/surgery.py` 的私有名（那是旧消费端过渡件，见 `utils/ast/AI.md`）。

> **v4 对应面（2026-10-22 C 方案）**：采样面 = **`SampleSpace`**（`utils/search/sampling.py`，六出口同名：`build_call` / `sample_params` / `resample_slot` / `sample_function` / `siblings`，`check` / `violations` / `check_call` 委托 `ScopeFacts`；**D7 再翻转**——原 2026-10-08 拍板落 v4 内，现已按"搜索语义归 search 层"归位，偏离登记见 `v4/AI.md` §12）；键族 = `utils/search/keys.py`；范围链 = `utils/search/scope.py` + `scope_adapter.py`；事实面 = `ScopeFacts`（无采样、无 rng）；手术面 = `v4/surgery.py`（`get` / `sites` / `param_sites` / `const_data_sites` / `replace` / `simplify`；`mask` 出契约面、函数留子模块）——**纯函数 + 路径寻址，返回新树**（v3 是就地改、返回 bool）。
> 上表的 `SearchSpace` 六出口 + `v3/node_ops` 转为**维护版 v3 消费端的有效口径**；新代码一律按 v4 对应面写（迁移对照亦见 `v4/AI.md`）。

**`sample_call` 的 rng 消耗顺序是 v3 维护版的兼容基线**（`data_vars`不耗rng → 数据子树 → 标量槽），与旧 `gp/v51/tree_gen.py:_build_call_args`（v51 已删除，仅作沿革对照）逐行一致 —— 维护期内改它等同破坏 v3 / `gp/v52b` 的同 seed 复现，属破坏性变更。**`SampleSpace.sample_call` 已声明断代**（新基线随迁固定于 `utils/search/sampling.py` 文件头与 `v4/AI.md` §13，**模块搬家未改逻辑**），两侧互不挂钩。

### 6. 调用链不超过 2 层

```
  模板 -> signals.v5            ✓ 好
  模板 -> factor.v61            ✓ 好
  模板 -> utils.gp.v53          ✓ 好（搜索直接注入评估硬件，不经 v5 包装层）
  模板 -> utils.mcts.v3         ✓ 好（同上；配 factor.v61 的 make_evaluator）
  模板 -> 自封装层 -> v4        ✗ 中间层无新增价值（v3 维护版同理）
```
