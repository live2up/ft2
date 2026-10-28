# utils/ast — 顶层导航（`core` · v3 维护 · v4 主力）

> **[重写] 2026-10-22**：`utils/ast/v2` 已于 2026-10-21 整包删除（提交 `0180260`），本文件
> 原「v2/v3/v4 三轨」路由已失效；同日 C 方案把采样/键族/范围链迁出 v4 核 → `utils/search`。
> 本文件现在只回答两件事：**按任务去哪找文档** + **顶层三个共享件现在谁在用**。
> 版本状态与升级路线以 `AGENTS.md`「引擎版本状态」（2026-10-22 口径）+ `v4/AI.md` 为准。

## 版本路由（按任务选文件）

| 任务 | 去哪 |
|---|---|
| **v4 引擎（主力）**（自有 IR / 编译式 / `ScopeFacts` 事实面 / 契约面 42 名） | **`v4/AI.md`**（v4 消费手册）+ `v4/__init__.py`（契约面名单）+ `v4/regression_test.py`（入库回归 40 项） |
| **v3 引擎（维护版）**（编译式 DSL / 宏展开 / `SearchSpace` 六出口 / 契约面） | `v3/__init__.py` 头注释 + `v3/regression_test.py`（52 项） |
| **版本中立内核与声明源**（numba 内核 + 原语声明 + 变量 + 宏数据；服务 v3/v4 及未来引擎） | `core/__init__.py`；语义权威 = `core/declarations.py` 的 `description` |
| **搜索系能力**（采样 / 键族 / 范围链——**2026-10-22 起不在 v4 核内**） | `../search/sampling.py`（`SampleSpace`）· `../search/keys.py`（`canonical_key`/`subtree_keys`/structural 族）· `../search/scope.py`（`ScopeSpec` 范围链，`RegistrySources` 注入式）· `../search/scope_adapter.py`（`v4_sources`/`v3_sources` 版本锚） |
| **搜索契约与编排** | `../search/规范架构.md` + `../search/__init__.py` |

> 〔已删除〕`v2/AI.md` —— 随 `utils/ast/v2` 于 2026-10-21 删除。**不写死计数**（原语数 / 契约面名字数），以源码实测为准。

## 目录现状（2026-10-22 实测）

| 路径 | 定位 | 当前消费方 |
|---|---|---|
| `core/` | 版本中立内核 + 原语声明（引擎可换代、原语不换代） | v3 / v4 |
| `v3/` | **维护版**（`SearchSpace` 六出口、`node_ops` 手术面、52 项回归） | `factor/v6` · `signals/v5` · `utils/llm`（暂停） · `gp/v52` · `gp/v52b` |
| `v4/` | **主力**（自有 IR、路径寻址手术、`ScopeFacts`） | `gp/v53` · `mcts/v3` · `factor/v61` |
| `__init__.py` | 包级留空（2026-10-06 起不导出任何名字） | — |

顶层三个共享件（**均为历史遗留，不属任何引擎的契约面**）：

| 文件 | 现状 | 谁在用 |
|---|---|---|
| `constraints.py`（556 行） | **只剩约束器族**（`ConstraintManager` / `SyntaxConstraint` / `TypeConstraint` / `SemanticConstraint`，绑 Python `ast`）。**范围链已于 2026-10-22 迁 `../search/scope.py`** | `gp/v52` · `gp/v52b`（维护版验证闸）；`search/scope.to_syntax_constraint` 惰性引用 `SyntaxConstraint` |
| `signature.py`（244 行） | 旧签名原料（`SubtreeHasher` / `FrequentSubtreeMonitor`）。**v4 键族已在 `../search/keys.py`**，v4 主栈不再用它 | 仅 `utils/llm/engine.py`（该模块 2026-10-21 起**暂停开发**） |
| `surgery.py`（421 行） | 旧 AST 拼接（Python `ast` 谱系）。**2026-10-22 实测零 import 消费**（仅若干文档/注释提及）；v3 用 `v3/node_ops.py`、v4 用 `v4/surgery.py`，各自独立 | 无（保留未删，删除需用户拍板） |

> **跨版本稳定性（方向性，易误读）**：`surgery.py` 对 ast.v2 **零依赖**，故可跨版本；
> 但**消费方对 surgery 的依赖全落在私有名上**（`_canonicalize_key` / `_simplify_ast` /
> `_replace_subtree` / `_collect_replaceable` / `_expr_str` / `_parent_map` /
> `_extract_subtrees` / `_walk_nodes`），这正是 2026-09-30 记下的「已知契约缺口」。
> **该缺口已于 2026-10-21 自然关闭**：消费它的 `gp/v5`·`gp/v6`·`gp/v51`·`mcts/v1`·`mcts/v2`
> 随 ast v2 一并删除，v4 侧改走 `v4/surgery.py` 公共名，`orchestrator` 改走 `search/keys.py`。
> 结论：**`utils/ast/surgery.py` 现为零消费的死件**，不必再为它维护兼容性。

## 沿革（2026-09-30 定稿的「核心边界」——仅存档）

`utils/ast/` 下只有 `v2/` 曾被视为 ast.v2 核心；同级 `constraints.py` / `surgery.py` 属外部功能层，
不进核心，核心也不反向依赖它们。当时 `surgery.py` 被 **8 个私有名 / 14 个模块** 跨层直取
（`gp/v5` 冻结 · `gp/v6` · `gp/v51` · `mcts/v2` · `search/orchestrator`），故记为一笔未偿债务。

- **v3 的解法（2026-10-04）**：不复用 surgery 私有名，自建正式手术面 `v3/node_ops.py`
  （`walk` / `depth` / `expr_str` / `same` / `sites` / `param_sites` / `replace` / `simplify`），
  并在 `param_sites` 上按声明 `data_args` 判参数位（修 P2-10）、`replace` 内置
  deepcopy + `fix_missing_locations`（修 P2-15）。
- **v4 的解法（2026-10-08）**：`v4/surgery.py` —— **纯函数 + 路径寻址、返回新树**，
  取代 v3「就地改、返回 bool」；消费端目标形态 = `Expression` + `ScopeFacts` +
  （采样 `SampleSpace`）+ `v4/surgery`。
- **采样归属两次翻转**：2026-10-08 拍板落 v4 内（`v4/space.py`，改写原 D7=①）→
  2026-10-22 C 方案再翻转回 `utils/search/sampling.py`。**模块搬家未改逻辑**，
  `sample_call` 的 rng 消耗顺序（`data_vars` 不耗 rng → 数据子树 → 标量槽）不变；
  该基线**只对 v3 维护版成立**，v4/新基线断代声明见 `../search/sampling.py` 文件头与 `v4/AI.md` §13。
