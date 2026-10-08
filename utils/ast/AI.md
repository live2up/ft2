# utils/ast — 顶层导航（共享件 · v2/v3/v4 三轨 · 冻结边界）

> **[调整] 2026-10-06 手册分拆**：v2 手册回迁 `utils/ast/v2/AI.md`；本文件保留**目录级**
> 内容 —— 顶层共享件边界 · `surgery.py` 缺口 · v3/v4 手术面 · 版本路由。
> 沿革：本文件原为 `utils/ast/v2/AI.md`（2026-07-09 `a78e8dd` 以纯 rename 整体上移），
> 此后逐渐混入 v3 与共享件章节 ⇒ v2 的规范来源长在了包外，而 v2 是冻结层、顶层是随
> v3 演进的双轨文档。本次按「谁的文档跟谁走」归位：**原文一字未删**，只是各自落位。
> 待办同《astv2升级v3设计方案.md》卷 II-B U3 项：「`utils/ast/AI.md` 重写为 core + v3 双层说明」
> —— "v2 剥离 + 路由化"已完成；**core 章节仍未补齐**。**2026-10-06 更新**：v4 已转主线
> （v3 让位为 parity 锚）。**2026-10-08 v8 更新**：定位正式翻转为 **v4 主力 / v3 维护**
> （与 `ft2/AGENTS.md`「引擎版本状态」一致），故该待办的有效对象为 **core + v4**。

## 版本路由（按任务选文件）

| 任务 | 去哪 |
|---|---|
| **v2 引擎**（注册表 / 宏 / 求值门面 / 契约面 / 关键语义） | **`v2/AI.md`**（v2 权威规范） |
| **v3 引擎（维护版）**（编译式 DSL / 宏展开 / SearchSpace 六出口 / 契约面） | `v3/__init__.py` 头注释 + `v3/regression_test.py` |
| **v4 引擎（主力）**（自有 IR / 编译式 / ScopeFacts 事实面 / SampleSpace 采样 / 契约面） | **`v4/AI.md`**（v4 消费手册）+ `v4/__init__.py`（契约面名单）+ `v4/regression_test.py`（入库回归，2026-10-06 已补） |
| **版本中立内核与声明源**（numba 内核 + 原语声明 + 变量 + 宏数据；服务 v4 及未来引擎，v3 维护版共享） | `core/__init__.py`；语义权威 = `core/declarations.py` 的 `description` |
| **结构签名**（去重键 / 频繁子树监控） | `signature.py` |
| **搜索范围声明**（契约7 `ScopeSpec` / 分级约束） | `constraints.py` |
| **AST 拼接**（旧消费端过渡件） | `surgery.py`（见下方缺口节） |
| **搜索契约与编排** | `../search/规范架构.md` + `../search/__init__.py` |

> 版本状态与升级路线以《astv2升级v3设计方案.md》卷 II-B/II-C 与《astv4方案.md》为准；
> **不写死计数**（原语数 / 契约面名字数）—— 以源码实测为准。

## 核心边界（2026-09-30 定）

`utils/ast/` 下**只有 `v2/` 是 ast.v2 核心**。同级两个文件属**外部功能层**，不进核心：

| 文件 | 定位 | 对 ast.v2 的依赖 | 消费方实际怎么用它 |
|---|---|---|---|
| `constraints.py` | 范围声明（契约7 `ScopeSpec` / `ConstraintManager`） | 依赖契约面 **5 个名字**：`FUNC_REGISTRY`、`FUNC_CATEGORIES`、`VALID_FUNC_CATEGORIES`、`is_valid_variable`、`spec_param_layout` | **15 个公共名** / 8 个模块，**零私有名依赖** ✅ |
| `surgery.py` | AST 拼接（子树替换 / 规范化 / 频次键） | **零依赖** —— 遍历与深度是内联实现，注释标注「语义对齐 `utils.ast.v2.dsl`」 | **8 个私有名** / 14 个模块，**零公共名被消费** ⚠️ |

**边界含义**：核心只管**自己的原语与算法** + **对外标准化消费接口**。范围声明与 AST 拼接是外部能力，因此**不进核心**，核心也不反向依赖它们。

> **[补注] 2026-10-08 v8 目录现状**：上表写于 2026-09-30，当时 `utils/ast/` 只有 `v2/` 与
> 两个顶层件。现为 **`v2/`（冻结）+ `v3/`（维护）+ `v4/`（主力，2026-10-06 由 v31 更名）
> + `core/`（v2/v3 曾经共享的内核与声明源；2026-10-06 起 v2 已恢复自带
> `v2/functions.py`，`core/` 实际服务 v4 及未来引擎，v3 维护版共享）
> + `signature.py`/`constraints.py`/`surgery.py`（顶层共享件）`**。
> 另：`utils/ast/__init__.py` 于 2026-10-06 移除 `.signature` 顶层再导出（零消费的死
> 条目，且是 v2 的最后一条 import 期包外耦合）—— 需要 `SubtreeHasher` /
> `FrequentSubtreeMonitor` 时一律写 `from utils.ast.signature import ...`。

> **「跨版本稳定」的方向性**（易误读，两句分清）：
> - `surgery.py` → ast.v2：**零依赖**，故可**无条件**跨 ast.v2 版本。
> - 消费方 → `surgery.py`：**全落在私有名上**，故 surgery 任何重构都会打断 14 个模块（见下节）。
> - `constraints.py` → ast.v2：只碰契约面那 **5** 个名字，故其稳定是**有条件**的 —— 成立前提是这 5 个名字跨版本保留。
>   （第 5 个是 `spec_param_layout`，2026-10-02 新增。**这正是它必须上契约面而非留内部件的原因**：外部层可以 import 契约面公共名，但不能 import `_infer_params` 这类私有名 —— 出口若是私有名，收敛 `TypeConstraint` 就会破坏「核心边界」。）

### ⚠ `surgery.py` 私有名已被跨层消费（已知契约缺口 · **当前不改代码**）

全库从 `utils.ast.surgery` import 的名字，**100% 是私有名，公共名零被消费**：

| 私有名 | 引用处数 | 私有名 | 引用处数 |
|---|---:|---|---:|
| `_canonicalize_key` | 9 | `_parent_map` | 3 |
| `_simplify_ast` | 8 | `_extract_subtrees` | 2 |
| `_collect_replaceable` | 7 | `_walk_nodes` | 1 |
| `_expr_str` | 7 | | |
| `_replace_subtree` | 7 | | |

消费方 14 个模块：`gp/v5`(冻结) · `gp/v6` · `gp/v51`(config·engine·operators·population·tracking·tree_gen) · `mcts/v2`(actions·engine·tree) · `search/orchestrator`。

**为何是缺口**：与 AGENTS.md「版本边界契约面」精神冲突 —— surgery 是外部层，引擎却只能 import 它的私有名。两重后果：① surgery 无法在不破坏 14 个模块的前提下重构；② 外部层**事实上不存在公共 API**，`surgery.py` 内部签名一改就是跨 14 模块的隐性破坏。

**处置：如实记录，零代码改动。** 待决选项：① 提为公共名并改 12 处 import（**会触及冻结层 gp v5/v6，需明确授权**）；② 明确记为「surgery 内部件，由上层引擎直取」并接受其变动风险。**未决前不要动 surgery 的这些签名。**

> 附注（冻结层，未处理）：`mcts/v1/ast_utils.py:16,258` 另有一份 `_expr_str` / `_canonicalize_key` **重复实现**，同时 `mcts/v1/tree.py:30,31` 又从 surgery import 同名符号 —— v1 为冻结层，暂不动。

### ✅ v3 手术面 `v3/node_ops.py`（2026-10-04 新增，P2-20 的**替代解**）

ast.v3 **不复用 surgery 的私有名**，而是自建正式手术契约面 `v3/node_ops.py`（8 个公共名）：

| 公共名 | 取代 surgery 私有名 | 相比旧实现的增强 |
|---|---|---|
| `walk` / `depth` | `_walk_nodes` / `_ast_depth` | 单一深度口径（转发 `parse.tree_depth`） |
| `expr_str` / `same` | `_expr_str` / `_nodes_equal` | `same` 补 `IfExp`/`Call` 逐字段比对 |
| `sites` | `_collect_replaceable` | 同 mode 语义，标注**不排除参数位** |
| `param_sites` | （无对应） | **按声明 `data_args` 判参数位** → 修 P2-10（float 标量位不再裸奔） |
| `replace` | `_replace_subtree` | 内置 **deepcopy + fix_missing_locations** → 修 P2-15；护栏可注入 `guard` |
| `simplify` | `_simplify_ast` | 就地改写并回填父节点 field（初版曾丢弃递归返回值，已修） |

**surgery.py 现状定性**：**旧消费端过渡件**，随 `gp/v51`·`mcts/v2` 升级逐步废弃。当前 14 个模块仍在用，故**保留不动**；v3 **不反向 import 它**（约 40 行 simplify 规则有意并存，不做同步维护）。

**消费端迁移时的目标形态**：只 import `AstExpression` + `SearchSpace` + `node_ops` 三者，不再 import surgery 私有名、不再遍历 `param_pool`/`param_ranges`/`data_vars`。`SearchSpace` 六出口（`sample_call`/`sample_params`/`resample_slot`/`sample_function`/`siblings`/`build_call`）已可完全覆盖 GP 造树·参数变异·换函数三处解读逻辑。

> **rng 消耗顺序 = 兼容基线**：`sample_call` 固定按 `data_vars（不耗 rng）→ 数据子树 → 标量槽` 消耗，与旧 `gp/v51/tree_gen.py:_build_call_args` 逐行一致。这是未来迁移做到「同 seed 逐位复现」的前提，**改动此顺序须视为破坏性变更**。

> **v4 对应形态（2026-10-08 v8 更新，修正上两段的"目标形态"）**：v4 转主力后，消费端目标
> import 改为 **`AstExpression` + `ScopeFacts` + `SampleSpace` + `v4/surgery`**
> （`get`/`sites`/`param_sites`/`replace`/`swap`/`prune`/`mask`/`simplify` —— **纯函数 +
> 路径寻址，返回新树**，取代 v3 `node_ops` 的"就地改、返回 bool"）。
> **`SearchSpace` 六出口是 v3（维护版）专属**；v4 已由 **`SampleSpace`**（`v4/space.py`，
> 六出口同名）承担采样 —— **[订正] 原记"v4 按 D7=① 把采样策略逐出引擎、落 `utils/search`"**：
> 用户 2026-10-08 拍板**改写 D7=①**，采样器落 v4 包内（偏离登记见 `v4/AI.md` §12）。
> 故上条「rng 消耗顺序」基线**只对 v3 维护版成立**（v4 `SampleSpace.sample_call` 已声明
> 断代，新基线见 `v4/space.py` 文件头与 `v4/AI.md` §13），两侧互不挂钩。
