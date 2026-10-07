

> AI 助手自动加载。**根据任务领域，按需读取对应模块的 AI.md 以获取最新 API 速查、架构图和参数说明。**
>
> **版本：v7 | 更新日期：2026-10-08**

## 按需读取规则

| 任务涉及 | 应先读取 |
|----------|----------|
| 回测引擎 / 账户管理 / 指标计算 / 基准对比 | `core/AI.md` |
| Notebook 可视化报告 / 图表 / 表格 / HTML 模板 | `notebook/AI.md` |
| 因子挖掘 / 因子轮动 / 因子检验 / 适应度计算 | `factor/AI.md` |
| 择时信号 / 表达式引擎 / Walk-Forward / 市场宽度 | `signals/AI.md` |
| GP 遗传编程（**主力 v52b**（AST v3）；**v53**（AST v4 原生）已建成） | `utils/gp/v52b/__init__.py`（**v52b/v53 均无独立 AI.md**，以各自 `__init__.py` 头注释 + 本文件「引擎版本状态」为准）+ `utils/gp/v53/__init__.py`（**v53 模块分工 + 依赖纪律**）+ `utils/gp/AI.md`（主体仍是 v5 用法，版本块已 2026-10-08 重写） |
| MCTS 蒙特卡洛树搜索（v2 统一架构） | `utils/mcts/mcts架构.md` |
| 搜索契约 / orchestrator 编排 / 因子归档 | `utils/search/__init__.py` + `utils/search/规范架构.md` |
| DSL 原语 / AST 解析 / 变量注册 / **AST 引擎（主力 v3；v4 推进中）** | `utils/ast/AI.md`（顶层导航：共享件/v3/v4/冻结边界）+ `utils/ast/v2/AI.md`（**v2 手册**）+ `utils/ast/v3/__init__.py`（**主力契约面**）+ **`utils/ast/v4/AI.md`（v4 消费手册）** + `utils/ast/v4/__init__.py`（推进中） |
| 原语声明数据 / numba 内核（**v3/v4 及未来引擎**；v2 自 2026-10-06 起自带 `v2/functions.py`） | `utils/ast/core/declarations.py` + `utils/ast/core/__init__.py` |
| 多模块交叉（如 信号回测→报告输出） | 按依赖顺序读取多个 AI.md |

> `utils/` 各子模块（gp/mcts/search/ast）均有独立文档。
> **新探索统一走 v6 评估硬件 + v52b GP / v2 MCTS + AST v3**；GP v5 与 MCTS v1 冻结仅维护兼容，**GP v6（AURORA）是另一种 GP 算法、非冻结**，GP v4 已归档、GP v3 已删除（此处版本号均指 GP/MCTS 家族，与 AST v4 无关）。

> **⚠ 文档同步状态（2026-10-08）**：本文件为**当前权威口径**。`utils/ast/AI.md` 的
> v4 路由行已补指向 **`utils/ast/v4/AI.md`**（2026-10-08 波一），但其正文仍写"v4 已转
> 主线、v3 让位为 parity 锚"——与本文"**v3 主力 / v4 推进中**"的定位**仍不一致**，
> 待其按《astv2升级v3设计方案.md》U3 重写为「core + v4 双层说明」时一并收口。
> `utils/gp/AI.md` 的版本块已 2026-10-08 重写，但正文主体仍是 v5 用法（已加注指向）。

### 引擎版本状态（2026-10-08 定）

**AST**：**主力 `utils/ast/v3`**（消费端 8 个模块，实测 2026-10-08）；**`utils/ast/v4` 推进中** —— 阶段 1 已建成，**2026-10-08 波一**补齐消费面（采样层 `SampleSpace` / 投影修复 / 契约面冻结 / `v4/AI.md`），**波二**由 `gp/v53` 作为**首个消费端**接入并跑通真实面板；v4 消费端数 = **1**（gp/v53）。

**GP**：

| | 版本 | 说明 |
|---|---|---|
| **主力** | `utils/gp/v52b` | `GPEngineV52B`；AST v3 原生（波二 2026-10-07 建），声明解读经 `SearchSpace` 单出口 |
| **已建成（v4 原生）** | `utils/gp/v53` | **2026-10-08 波二建成**；架构与 v52b 同构，表示层换 AST v4 frozen IR（路径寻址、零深拷贝、子树可共享）；**断代**（不与 v52b 同 seed 复现）；回归 10 项全绿；真实 31 行业面板端到端 + 3 seed 对照已跑（见 `astv4方案.md` §9.1） |
| 其他 | `v5` 冻结只读 · `v51` 旧引擎（仍绑 AST v2） · `v6`（AURORA）另一种算法、非冻结 · `v4` 已归档 · `v3` 已删除 | 此行版本号指 GP 家族，与 AST v4 无关 |

> `utils/gp/` 只有一份 `AI.md`（主体描述 v5 用法，版本块已 2026-10-08 重写）；**v52b 与 v53 均无独立 `AI.md`** —— 以各自 `__init__.py` 头注释 + 本文件为准。

### AST 引擎状态（2026-10-08 更新）

> **版本号语义（2026-10-06 定）**：**表示换代 ⇒ 主版本号；能力/口径演进 ⇒ 次版本号**。
> v3 → v4 换的是"树是什么、怎么被寻址"（表示层）⇒ 故为主版本；v4 内部的
> E-c / 采样器 / 类型化等不动表示 ⇒ 走 v4.x。

| | `utils/ast/v2` | `utils/ast/v3` | `utils/ast/v4` |
|---|---|---|---|
| 定位 | **冻结保留**（求值逐位一致，parity 红线锁定） | **主力**（消费端 8 个模块；2026-10-08 实测 —— 原记"parity 锚"已订正） | **推进中**（2026-10-06 由 v31 更名；阶段 1 已建成，波一补消费面、**波二由 `gp/v53` 首个消费端接入**） |
| 树类型 | `ast.Expression` | `ast.Expression` | **自有 frozen IR**（`Var/Const/Call/Hole`） |
| 求值模型 | 每列一次 AST 递归解释 | 每表达式编译一次闭包链，N 列共享 | 同 v3（IR 闭包；阶段 1 逐位镜像） |
| cs_* 机制 | 求值期树改写（deepcopy + NodeTransformer） | 编译期提升（`_CSHoister`） | 阶段 1 镜像 v3；阶段 2 E-c 改面板原生 |
| 宏 | 求值期特殊路径 | 注册表 template（树中保留），compile 期展开 | 同 v3；展开源 `parse._substitute` 与 signature 共用 |
| 声明 | `FunctionSpec` 可变、9 处解读点 | frozen dataclass + `SearchSpace` 六出口（含 rng） | frozen dataclass + **`ScopeFacts` 只出事实** + **`SampleSpace` 采样**（2026-10-08 波一落 v4 内 = 用户拍板改写原 D7=①，偏离登记见 `v4/AI.md` §12） |
| 错误 | 三足鼎立 | 单一基类 `DSLError` | 同 v3（搬用） |
| 手术面 | 无（消费端直取 `surgery.py` 私有名） | `v3/node_ops.py`（就地改，返回 bool） | `v4/surgery.py`（纯函数 + 路径寻址，返回新树） |
| 入库回归 | `v2/regression_test.py`（44 项） | `v3/regression_test.py`（48 项，含 v2↔v3 tobytes） | `v4/regression_test.py` —— 原 11 项（2026-10-06 入库）；**2026-10-08 波一/波二/波三新增 G 投影 / H 采样 / I 契约面 / 结构无损 与前两组补测 → 23 项，实测 23/23 PASS**；另 `gp/v53/regression_test.py`（11 项） |

- **新代码 / 新探索一律写 v3**：`from utils.ast.v3 import ...`（经顶层契约面；`v3/<子模块>` 属内部实现，随版本变动）。**v4 待前置补齐后再切换**。
  〔原记"一律写 v4、**v3 不再接收新代码**"，随 2026-10-08 主力定位翻转一并订正。〕
- **消费端现状（2026-10-08 实测订正）**：AST **v3 消费端 8 个** —— `factor/v6` · `signals/v5` · `utils/llm` · `utils/search/seeds` · `gp/v52` · `gp/v52b`（等）。**仍绑 v2 的是**：`gp/v5` · `gp/v51` · `gp/v6` · `mcts/v1` · `mcts/v2` · `factor/v5`。
  - 〔原记"`gp/v51` · `mcts/v2` · `factor/v6` · `signals/v5` 仍 import v2、迁移刻意后置"已过时 —— **`factor/v6` 与 `signals/v5` 于 2026-10-07 波一切至 v3**。复现：`git grep -l "utils.ast.v2" -- "*.py"`。〕
  - `mcts/v2` 除 v2 外还直取 `utils/ast/surgery.py` 私有名（历史缺口 P2-20，未清偿）；**不要在它仍连 v2 时替它改**。
- **v4 前置清单（2026-10-08 波一/波二/波三后）**：① ~~`printer` 的 `to_ast` / 算子名表缺陷~~ ✅ **已修**（投影 5 处：KeyError / `and`→`or` / `not` 投影 / `**` 结合性 / **嵌套比较**；另修"打印→回收结构无损" 3 处：**带符号字面量** `parse` 折叠 / **三元嵌套** 条件位与 body 位加括号 / **同名布尔嵌套** `simplify` 展平 —— 后 3 处由真实链路对照暴露；回归 G 组锁定）② ~~入库回归缺失~~ ✅ **已入库**并扩至 23 项 ③ `ScopeFacts` 消费：**采样器已落 `v4/space.py`（`SampleSpace`）** —— 用户拍板对原 **D7=①** 的改写，偏离登记见 `v4/AI.md` §12 与 `astv4方案.md` §9.1；**语义层校验仍未出口**（`utils/ast/constraints.py` 约束器族约 519 行绑 Python `ast`，喂 v4 IR 的失败形态是**静默判非法**；**v53 已绕过** —— 范围校验改走 `ScopeFacts.violations`，IR 原生）④ ~~契约面未冻结、无 `v4/AI.md`~~ ✅ **已完成**（69 → `CONTRACT_CALLS` 28 ∈ 26±4 + `CONTRACT_DECLS` 21 = 49；守卫测试增删皆红；`v4/AI.md` 已建）。
  - 〔订正 2026-10-08（波一/波二实测）：原记"`and`→`or` / `not` 投影 / `**` 左结合 **三条已修复**"**不准确** —— 那三条只对 `expr_str` 成立（它一直用 `_NOT_NAME` / `BOOL_NAMES`）；`to_ast` 的三条路径**当时全坏**（无消费端故无人测），`expr_str` 的 `**` 判据也仍写裸名 `'pow'` ⇒ `(a**b)**c` 打印丢括号、重解析成右结合（**语义静默改变**）。此外**首个消费端又暴露三类**：嵌套比较打印成链式比较（产物不可回收）、`ScopeFacts.violations` 误报算子越界（验证闸全量误报）、参数位护栏拒枚举常量（枚举槽不可写）。全部已修并补入回归。〕
- **版本中立资产在 `utils/ast/core`**（numba 内核 + 原语声明 + 变量 + 宏数据）—— **引擎可换代，原语不换代**。新增原语改 `core/declarations.py`，**只对 v3/v4 及未来引擎生效**；**v2 自 2026-10-06 起自我封闭**：用自带的 `utils/ast/v2/functions.py`（分家时代码区与 core 逐字节一致），不再共享内核，要同步须显式决策。
- **求值逐位一致由回归锁定**：`utils/ast/v3/regression_test.py`（含 v2↔v3 `tobytes` 对比）。改 v3 求值语义必须先跑它。**v4 已入库回归（11 项）**，但 parity 闸为**值级** `np.array_equal(..., equal_nan=True)`，v3 为 `tobytes()` **位级** —— **差一档**，记为待补（2026-10-08 实测订正，原记"v4 尚无入库回归"已不成立）。
- **v2 独立性（2026-10-06 定）**：`utils/ast/v2` 生产代码**零包外依赖** —— 内核自带（`v2/functions.py`），`utils/ast/__init__.py` 的 `.signature` 再导出已删（零消费的死条目）。**判据**：`import utils.ast.v2` 不应连带任何包外 ft2 模块。**不要**为"方便"把共享件再导出回顶层、或让 v2 生产代码 import 包外；v2 回归另有 **2 处已登记**的跨模块依赖（`utils.ast.constraints` / `utils.gp.v51`，见 `v2/regression_test.py` 文件头登记块），那是刻意保留、不是可顺手补的缺口。
- **⛔ v2 冻结口径（2026-10-06 用户明确）**：**astv2 处于冻结阶段，不接受任何改动** —— **含注释与文档级**（此前对 v2 的改动被用户点名为"太激进"）。新需求一律落 **v3 / `core/` / 顶层文档**；确需动 v2 时**必须先获得用户明确指示**，并在提交信息里登记"改了什么、为什么非改不可"。2026-10-06 的两批 v2 触碰（内核回迁 `9402410`、依赖登记）是**冻结口径确立前的最后一批**。

### v4 现状与 v53 前置（2026-10-08 波一 + 波二）

**AST v4 现状（波三后）**：新增 `space.py`（`SampleSpace` 采样层）与 `AI.md`（消费手册）；消费端 **1**（`utils/gp/v53`，波二建成并跑通真实面板；波三由它**在真实链路上又暴露 3 类缺陷**并修复）；契约面 `__all__` = `CONTRACT_CALLS`(28 ∈ 26±4) + `CONTRACT_DECLS`(21) = **49 名**（守卫测试锁定，原 69）；事实面 `ScopeFacts` + **采样面 `SampleSpace`**；入库回归 **23 项**全绿。

**gp/v53 状态**：**已建成**（`utils/gp/v53/`，10 项回归全绿；同 seed 可复现；真实 31 行业面板端到端 + 3 seed 对照见 `astv4方案.md` §9.1）。

**gp/v53 前置清单（1、2 已清；3 已由 v53 绕过，仍待正式处置）** —— 来源：`gp/v52b` 的只读消费面映射（v52b 已 100% 绑 v3 公共面，是一条干净的迁移基线）：

1. ~~采样器未落位~~ ✅ **已落 `v4/space.py`**（`SampleSpace`：`sample_call` / `sample_params` / `resample_slot` / `sample_function` / `build_call` / `siblings`，产 v4 IR）。**这是对原 D7=① 的用户拍板改写**（原定迁 `utils/search`）；偏离与代价登记见 `v4/AI.md` §12，rng 顺序**断代**声明见 §13。
2. ~~无 `parent_map` 出口~~ ✅ **结构性消解**：v4 用 `Path` 路径寻址 —— 变异/交叉按**路径**定位（`sites` / `param_sites` 直接给出位点），"子节点 → 父节点"映射在 v4 下不再需要（v52b 自造的 46 行随之退役）。
3. **语义层校验无出口** —— `utils/ast/constraints.py` 的约束器族（`BaseConstraint` :107 · `SyntaxConstraint` :125 · `SemanticConstraint` :177 · `TypeConstraint` :290 · `ConstraintManager` :429）约 519 行**绑 Python `ast`**（实测 `ast_module` 出现在行 0–599 共 43 处，600 行后零命中）；行 595–1381 的范围链（`ScopeSpec` / `resolve_scope` / `weights_to_scope_spec`）**零 ast 依赖，可原样复用**。喂 v4 IR 的失败形态是**静默判非法**（`gp/v52b/population.py` 已记录同族事故：`ast.walk(str)` 抛 `TypeError` 被 `try/except` 吞 ⇒ 全体个体 `fitness=-999`），撞红线 2「禁止静默算错」。
   → **v53 的处置（2026-10-08 波二）**：**绕过该族** —— 范围校验改走 v4 `ScopeFacts.violations`（IR 原生、明确报错），注入槽位 `constraint_manager` → `scope_facts`。约束器族本身的 IR 适配仍**挂账**（等真实需求再动，避免为想象中的需求建设）。

> 另两处口径（非阻塞，波二已按此定）：`canonical_key` 键形变化（v3 `(Add:k1|k2)` → v4 `add(k1,k2)`）⇒ 跨代缓存 / 去重键**不兼容**（v53 用 v4 键，断代）；motif 库键从 `ast.unparse` 改为 `expr_str` ⇒ 已存库需重键或清库（v53 的 motif 是进程内构建、不落盘，无迁移成本）。

## 技能入口（工作流路由，与 AI.md 互补）

上表解决"这个模块的 API 是什么"，技能解决"接到任务该走哪条路"。**任务模糊、或需要跨模块串联时，先加载 `ft2` 导航技能**。

| 技能 | 何时用 |
|---|---|
| `skills/ft2/` | **导航层，优先**：判断该用哪个子技能 / 读哪份 AI.md |
| `skills/ft2-backtest/` | 回测/账户分析/Walk-Forward，含三条路径选型 + 19 指标表 |
| `skills/ft2-factor/` | 因子探索/GP v52b/MCTS v2，含契约3 两段式与实测坑 |
| `skills/notebook-report/` | HTML 报告生成，含三类章节模板 |

**双份结构**：`ft2/skills/` 是**维护源**（随本仓库提交），`~/.workbuddy/skills/ft2*` 是**生效副本**（WorkBuddy 只从这里加载）。改完维护源需同步到用户级，命令见 `skills/README.md`。

- 技能内的版本状态、导入路径**以本仓库源码为准**；发现冲突先信源码，并回修技能。
- **不写死数字常量**（版本号/原语数）—— 这类硬编码是过期重灾区，一律指向权威文件。
- 三个技能均带自包含模板（合成数据可跑）：`references/backtest_templates.py`、`factor_search.py`、`template_report.py`，运行加前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1`。

## 快速导入

```python
import sys; sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

# ── 核心回测 ──
from core import Engine, AccountAnalyzer, context, OrderSide, BenchHolder

# ── 因子轮动（v6 主线） ──
from factor.v6 import make_evaluator, IndustryFitness, FacEngine, FactorExpression
# ast v4（IR）评估入口（gp/v53 用）：
# from factor.v6 import make_evaluator_ir

# ── 择时信号（v5 主线） ──
from signals.v5 import Expression, SigEngine, stateful_signal

# ── 搜索算法（v52b GP 主力；v53 = ast v4 原生 + v2 MCTS） ──
from utils.gp.v52b import GPEngineV52B
from utils.gp.v53 import GPEngineV53, TreeGenConfig as TreeGenConfigV53
from utils.mcts.v2 import MCTSEngine

# ── 搜索契约与编排 ──
from utils.search import (
    SeedSpec, SearchReport, EvaluatorSpec, FitnessSpec,
    ExpressionRecord, InMemoryArchive, DiversitySpec,
    SearchEngine, IndividualLike,
)
from utils.search import orchestrator  # relay() GP↔MCTS 互喂种子

# ── DSL 基础设施（消费端一律经 utils.ast.v3 顶层 — 主力版本契约面） ──
from utils.ast.v3 import (
    parse_expression, eval_panel, register_function, register_variable,
    register_macro, AstExpression, SearchSpace,
)

# ── Notebook 报告 ──
from notebook import Notebook
```

> **v4 契约面差异（2026-10-08 波一/波二后）**：`utils/ast/v4` **不导出 `SearchSpace`**
> —— 采样**未**按原 D7=① 逐出引擎，而是落 `v4/space.py` 的 **`SampleSpace`**（用户
> 2026-10-08 拍板改写，偏离登记见 `utils/ast/v4/AI.md` §12）。故 v4 的写法是：
> ```python
> from utils.ast.v4 import (SampleSpace, ScopeFacts, AstExpression, parse_expression,
>                           eval_panel, expr_str, sites, param_sites, get, replace, ...)
> ```
> 事实面 = `ScopeFacts`（`arity` / `slots` / `siblings` / `check` / `check_call` / `violations`）
> ＋ 采样面 `SampleSpace`。完整出口名单见 `utils/ast/v4/__init__.py` 的
> `CONTRACT_CALLS` / `CONTRACT_DECLS`（守卫测试锁定，增删皆红），手册见 `utils/ast/v4/AI.md`。
> 照旧例写 `from utils.ast.v4 import ... SearchSpace` 会 `ImportError`。

## 数据约定

- DataFrame: `index=日期`, `columns=股票代码`
- 图表: `{'xAxis': [...], 'series': [...]}`

## 开发规范

- 代码修改添加注释: `# [修复] 2026-05-29 描述`（或 `# [新增]`），格式 `[类型] 日期 描述`
- 修改前先读取源码确认
- 临时脚本/测试文件放 `tmp/` 目录，根目录保持整洁
- 修改引擎核心/公契约前，先与用户讨论方案（用户红线：未明确要求修改时不得直接改代码）
- **核心模块改动：先过兼容性闸门**（2026-09-17）
  - **范围**：`core/` · `utils/ast`（含契约7 ScopeSpec）· `utils/search` 契约与 Protocol · `signals/v5` · `factor/v6` · `utils/gp/v52b` · `utils/mcts/v2` —— 凡会被外部脚本 / 技能 / 其他模块 import 的对外 API 都算
    〔2026-10-08 调整：原列 `utils/gp/v51`；GP 主力已为 `v52b`。`v53`（规划中，基于 AST v4）建成后一并纳入。〕
  - **破兼容前必查 4 项**：① grep 全库调用点，分清「主线业务代码 / 冻结层 v4·v5 / `skills/` / 文档示例 / 用户脚本」② 是否影响**回测结果可比性**（会让历史 SR 与既有结论作废吗）③ 失败形态是**明确报错**还是**静默算错**（后者必须先消除）④ 回退成本
  - **优先不破**：能加尾部可选参数就不动位置；能加开关就不改默认值；纯元数据字段（不参与计算）宁留不删
  - **必须破时**：旧名/旧语义 **硬删除 + 注释留痕 + 迁移表**（不留别名，同"一个语义一个名字"）；并在回复中**显式列出需用户自查的外部调用**
  - 范例：`register_shortable` / account 层 `register_contract` **硬删除**（grep 确认业务代码零调用 → `[删除]` 留痕 + 迁移表 → 探针重跑逐位一致；同时给出"构造期声明"替代入口 —— `future_config['contracts']` / `account_type` 分流）；反面：`price_tick` / `exchange` 死字段**选择不删**（删了会破坏 `core/AI.md` 的示例调用写法）
- **原语命名：一个语义一个名字，不留别名**（2026-09-14）
  - 别名与主名共享同一实现，却在 GP 权重池内各占 1 个名额 → 同一函数被**变相加权**；且 GP 会采出语义等价、名字不同的表达式，污染结构签名去重
  - 处置 = **硬删除 + 注释留痕**：删除注册处**必须写清删除原因与迁移指引表**（范式见 `utils/ast/v3/registry.py`；历史遗留段见冻结的 `utils/ast/v2/registry.py:854`），旧代码按表改名**逐步迁移**
  - 原语声明改 `utils/ast/core/declarations.py`（版本中立），**不要**直接写进 v2 或 v3 的注册代码
  - **禁止**做运行时别名解析（保留任何后门都会让"减少调用面"落空）；**新增原语时禁止再注册旧名兼容别名**
- **搜索范围：一份声明、两档表达、双道闸**（2026-09-14，契约7 见 `utils/search/规范架构.md` §8）
  - 范围统一用 `ScopeSpec`（`utils/ast/constraints.py`，零引擎依赖）：**分类 → 细分原语** 两层；两种形态——分层式（`categories=`）与扁平式（原语列表，分类自动归属）；**权重可省略**（省略即集合档，供 MCTS 等非概率引擎消费）
  - **物理约束优先（原则 V）**：变量闭集声明（`var_allowlist`）⇒ 自动剔除变量需求越界的原语；被剔除项若属"用户显式聚焦"⇒ **报错**（冲突不静默）；剔除必须可见（`ResolvedScope.dropped`）
  - **双道闸**：同一范围同时喂生成侧（GP 两级按权重采样 / MCTS 展平集合）与验证侧（`SyntaxConstraint` 硬拒绝越界）；种子/motif **豁免但必须记录**
  - 搜索空间类参数必须有**安全默认**（裸配置即可运行且不含诊断类）；"必须显式"只留给无法给出合理默认的参数（如 `evaluator`/`fitness`）
  - **新增范围/聚焦能力前先读契约7**，不要另造字段——历史上的 GP 7 个分散字段与四条泄露即由此而来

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
# 好 — 直接调 factor.v6，无中间函数
from factor.v6 import FactorExpression, FacEngine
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

# 好 — factor.v6 显式传参
r = FacEngine.backtest(panel, assets, top_n=3, mode='full',
    bench_label='399317.SZ', fee_config={'commission_rate': 0.0003})

# 坏 — 依赖闭包变量，模板复制后跑不通
def stateful_engine(data, buy, sell):
    return stateful_signal(data, buy, sell, extra_features=extra_features)  # extra_features 从哪来？
```

### 4. 能主线就用主线

ft2 已有功能的不要手写。主力版本：`core`（v3）、`signals.v5`、`factor.v6`、`utils.gp.v52b`、`utils.mcts.v2`、`utils.ast.v3`（AST v4 推进中，见上方「引擎版本状态」）。
〔2026-10-08 订正：原列 `utils.gp.v51` 与 `utils.ast.v4`。〕

```python
# 好 — 用现成函数
from signals.v5.validate import signal_correlation
corr = signal_correlation(signals, data)

from factor.v6 import FactorExpression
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
from factor.v6 import FacEngine, FactorExpression
from utils.gp.v52b import GPEngineV52B
from utils.mcts.v2 import MCTSEngine
from utils.ast.v3 import parse_expression, eval_panel, AstExpression
from utils.search import SeedSpec, SearchReport, ExpressionRecord, InMemoryArchive

# 坏 — 多层 import 跳转
from signals.v5.expression import stateful_signal
from signals.v5.engine import SigEngine
from factor.v6.expression import FactorExpression
from utils.gp.v52b.engine import GPEngineV52B
from utils.ast.v3.parse import parse_expression
```

**AST 版本边界（2026-10-08 更新）**：AST 引擎消费端**一律经 `utils.ast.v3` 顶层**导入——`v3/__init__.py` 是**主力版本契约面**，`v3/<子模块>`（parse / compiler / registry / node_ops / signature / spec）属内部实现，随版本变动。**v4 推进中**：其契约面已建（`v4/__init__.py`）但**零消费端**、前置未完成，待补齐后再切换（见上方「AST 引擎状态」与「v4 现状与 v53 阻塞项」）。
唯一例外：需触碰**私有件**的内部测试，可走子模块路径。
〔原记"一律经 `utils.ast.v4` 顶层、**v3 为 parity 锚，新代码不写 v3**"，随 2026-10-08 主力定位翻转一并订正。〕
**新代码不得再 import v2**；`v2` 已冻结，其顶层路径仅供尚未迁移的旧消费端（`gp/v5`·`gp/v51`·`gp/v6`·`mcts/v1`·`mcts/v2`·`factor/v5`）继续使用。
〔2026-10-08 订正：原列 `gp/v51`·`mcts/v2`·`factor`·`signals` —— `factor/v6` 与 `signals/v5` 已于 2026-10-07 波一切至 v3。〕

```python
# 好 — 顶层版本契约面（切下一代只改此处一处）
from utils.ast.v3 import parse_expression, eval_panel, SearchSpace

# 坏 — 子模块深路径（内部实现的物理布局）
from utils.ast.v3.parse import parse_expression

# 坏 — 新代码 import 冻结的 v2
from utils.ast.v2 import parse_expression
```

### 7. 声明解读权归引擎（2026-10-04 定，AST v3 消费面铁律；v4 对应面见节末注）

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

> **v4 对应面（2026-10-06 记，2026-10-08 补注）**：v4 的手术面是 `v4/surgery.py`（`sites` / `param_sites` / `replace` / `swap` / `prune` / `mask` / `simplify`）——**纯函数 + 路径寻址，返回新树**（v3 是就地改、返回 bool）；事实面由 `ScopeFacts` 出（**无采样、无 rng**），采样器落 `utils/search`（阶段 3）。上面的 `SearchSpace` 六出口是 **v3 专属**。
> **本节上表（`SearchSpace` 六出口 + `v3/node_ops`）仍是当前主力 v3 的有效口径**；v4 为推进中，其对应面待前置补齐后才切换（阻塞项见「v4 现状与 v53 阻塞项」）。

**`sample_call` 的 rng 消耗顺序是兼容基线**（`data_vars`不耗rng → 数据子树 → 标量槽），与旧 `gp/v51/tree_gen.py:_build_call_args` 逐行一致 —— 改它等同破坏同 seed 复现，属破坏性变更。（该逻辑现由主力 `gp/v52b/tree_gen.py` 经 `SearchSpace.sample_call` 承接，基线随之延续。）

### 6. 调用链不超过 2 层

```
  模板 -> signals.v5            ✓ 好
  模板 -> factor.v6             ✓ 好
  模板 -> utils.gp.v52b         ✓ 好（搜索直接注入评估硬件，不经 v5 包装层）
  模板 -> 自封装层 -> v3        ✗ 中间层无新增价值（v4 推进中，同理）
```
