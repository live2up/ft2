# astv4 新规范（v4 1.2）

> **文档性质**：`astv4方案.md` 是 2026-10-06 的历史提案（决策依据）；本文是
> v4 独立后的**架构与契约规范**（实施口径）。两者冲突时以本文 + 代码为准。
>
> **版本**：4.2-draft ｜ **日期**：2026-10-22
> **适用范围**：`utils/ast/v4/` 及其全部消费端（gp/v53、mcts/v3、factor/v61、
> signals v6 规划中）。
>
> **[4.1 · 2026-10-22 C 方案]** 本版按「只装与 IR 表示层同变化轴的件」重划边界：
> **采样（`SampleSpace`）、键族（`canonical_key`/`subtree_keys`）、范围链（`ScopeSpec` 族）
> 已迁出 v4 核 → `utils/search/{sampling,keys,scope,scope_adapter}.py`**；
> 核内保留解析/投影/求值/结构事实/手术/造树 + 声明面。随之：
> 契约面 **42 名 → 41 名**（改为 `CONTRACT_CALLS` 18 + `CONTRACT_EXTENSIONS` 6 + `CONTRACT_DECLS` 17 三表；
> **此为 C 方案阶段值，4.2 后为 42**），
> 模块 **13 → 12**（删 `signature.py` / `space.py`），非测试行数 **3,816 → 3,502**。
> 设计稿：`docs/plans/2026-10-22-ast-v4-kernel-search-adapter-design.md`。
> **本篇 §4 的四层冻结（T1~T4）是 C 方案前的模型，现已被三表模型取代**——见 §4.1 的新旧对照。
>
> **[4.2 · 2026-10-22 常量值域收口]** 新增 `values.py`（`const_kind` / `const_text` /
> `const_semantic_token` / `const_numeric`），把「Const 值域 4 类 × 6 个消费点各写一套」
> 收成单一出口；`const_semantic_token` 上声明面。
> **6 个消费点已全部接入**（printer / canonical_key / structural_key / diversity /
> compile / panel_vm）——一期 4 个 + 二期 `structural_key` / `diversity._label`（同日完成）。
> 随之：契约面 **41 → 42**（`CONTRACT_DECLS` 17 → 18）、模块 **12 → 13**、
> 非测试 **3,502 → 3,612** 行。

---

## 0. 定位与目标

### 0.1 一句话定位

**astv4 是一个独立、编译式、IR 中枢的表达式引擎；不兼容 astv3，Python `ast`
只作为 parse 的输入前端，不再作为输出/交换格式。**

### 0.2 核心功能（只有四件）

| 核心 | 入口 | 产物 |
|---|---|---|
| **解析** | `parse_expression(str)` | IR |
| **求值** | `eval_panel(tree, data)` / `Expression.evaluate*` | 面板 / 1D |
| **打印** | `expr_str(tree)` | DSL 字符串（唯一输出） |
| **结构操作** | `surgery` 函数（核内）/ `signature`·`SampleSpace`（**2026-10-22 已迁 `utils/search`**） | 新 IR / 签名键 / 新 IR |

### 0.3 设计目标

1. **单一真源**：算子、声明、求值、打印各只有一处权威定义。
2. **单入口**：每类操作只有一条公开路径，不允许"对象方法 + 函数"双入口。
3. **可测试**：每个投影都有性质级护栏（不只是"能跑"）。
4. **可演进**：契约分层冻结，新消费端不需要重写引擎。

---

## 1. 设计原则（十条）

| # | 原则 | 含义 |
|---|---|---|
| 1 | **IR 是唯一表示** | 树只有 `Var / Const / Call / Hole` 四种节点；字符串、token、Python ast 都只是投影 |
| 2 | **字符串是唯一输出** | `expr_str` 是唯一文本出口；不再提供 token / Python ast 投影 |
| 3 | **一个语义一个名字** | 同义别名删除（如 `complexity` / `from_tree` / `tree_depth`） |
| 4 | **声明与投影分离** | `ir.OPERATORS` 声明算子；parse / printer / compile / VM 各自持有投影表，完备性测试锁对齐 |
| 5 | **事实与策略分离** | `ScopeFacts` 出事实，`SampleSpace` 出采样策略；引擎不自行解读声明 |
| 6 | **IR frozen + 路径寻址** | 手术纯函数返回新树；GP/MCTS 零深拷贝 |
| 7 | **错误显式** | 失败必须抛 `DSLError` 族；禁止静默返回 `-999`/`<invalid>` 掩盖 |
| 8 | **消费端决定契约** | 每个顶层名字必须绑定真实生产消费方；零消费名不进契约 |
| 9 | **不兼容 v3** | v4 不 import v3、不以 v3 作测试 oracle、不为 v3 改语义 |
| 10 | **分层冻结** | T1 冻结 / T2 半冻结 / T3 冻结 / T4 随 IR 版本 |

---

## 2. 架构选型回顾

在"v4 独立"前提下比较过四个整机方案：

| 方案 | 核心做法 | 加权分 | 结论 |
|---|---|---|---|
| **A 稳态演进** | IR 枢纽 + 多投影 + 共享 `core` | **3.9** | ✅ 采用 |
| B 自包含内核 | fork `core`（3,786 行）进 v4 | 3.5 | ❌ 复制内核 = 重犯 v2 的双源错误 |
| C 编译器平台 | Pass 管线 + 分层包 | 3.25 | ❌ 当前无优化 pass 需求，过度设计 |
| D 最小内核 | 13 模块合并为 5 个 | 3.1 | ❌ 复杂度搬进大文件，不解决边界问题 |

**采用 A 的三个理由**：

1. v3 仍有 signals/v5、factor/v6、gp/v52b 三个消费方，fork `core` 会制造第二份
   3,154 行 numba 内核副本；
2. 当前 13 个模块的职责边界清晰，拆分/合并都不产生功能收益；
3. 双求值器（闭包 + VM）经实测是必需的：VM 对随机 GP 树覆盖 49.6%、公式库
   74.1%，`cs_*` / 1D / 动态槽必须回落闭包。

---

## 3. 模块分层与依赖

### 3.1 模块清单

| 模块 | 职责 | 行数（约） |
|---|---|---|
| `errors.py` | 错误族（DSLError + 4 子类） | 44 |
| `ir.py` | IR 节点 + `OpSpec` / `OPERATORS` + 遍历/深度/节点数 | 265 |
| `values.py` | **Const 值域契约与投影**（kind/text/semantic_token/numeric 唯一出口） | 101 |
| `declarations.py` | `Slot` / `VarSpec` / `slots_from_declaration` / `validate_slot` | 209 |
| `registry.py` | `CALLABLES` 状态 + core 装载 + `register_*` + `make_*` | 526 |
| `facts.py` | `ScopeFacts` 只读事实 | 131 |
| `parse.py` | 安全闸 + lowering + 静态字面量 + 宏注册/展开 + 自省 | 549 |
| `printer.py` | `expr_str`（唯一文本投影；常量文本走 `values.const_text`） | 121 |
| `compile.py` | 闭包编译 + 面板调度 + cs 提升 + `_OP_EVAL`（常量走 `const_numeric`） | 412 |
| `panel_vm.py` | 面板 VM（第二求值器；常量走 `const_numeric`） | 559 |
| `surgery.py` | 路径寻址手术（get/sites/param_sites/const_data_sites/replace/simplify） | 380 |
| `expression.py` | `Expression` 门面（求值 + 自省） | 86 |
| `__init__.py` | 契约面装配（三表 + `__all__`） | 229 |

**非测试合计 3,612 行 / 13 模块**（2026-10-22 常量值域收口后实测，按总行数计）。

> **[迁出·2026-10-22]** 原 `signature.py`（70 行）与 `space.py`（280 行）已删除，内容分别迁
> `utils/search/keys.py`（`canonical_key` / `subtree_keys` + mcts structural 族）与
> `utils/search/sampling.py`（`SampleSpace` / `slot_const`）。**v4 核不得反向 import `utils.search`**（§3.3 I9）。

### 3.2 依赖方向（只算模块级 import）

```
errors ─┐
ir ─────┴──▶ declarations ──▶ registry ──▶ facts
                                  │
                                  ▼
                                parse
                                  │
        ┌─────────────┬───────────┬────────────┬──────────────┐
        ▼             ▼           ▼            ▼              ▼
     printer       surgery     compile      panel_vm     expression
        └─────────────┴───────────┴────────────┴──────────────┘
                                  │
                              __init__（装配）

 ── 包外（不属 v4 核）──────────────────────────────────────────
 utils/search：sampling.py（SampleSpace）· keys.py（canonical_key/subtree_keys）
               scope.py（ScopeSpec 范围链）· scope_adapter.py（v4_sources/v3_sources）
               ↑ 单向：search → v4 核（v4 核不 import search）
```

### 3.3 依赖不变量（架构测试必须守）

| # | 不变量 |
|---|---|
| I1 | `ir` 只 import stdlib（不 import 任何兄弟模块） |
| I2 | `declarations` 只 import `errors`（+ stdlib） |
| I3 | `registry` 只 import `declarations / ir / errors / utils.ast.core` |
| I4 | `facts` 只 import `registry / ir / core` |
| I5 | `parse` 只 import `registry / ir / errors / core` |
| I6 | `compile` / `printer` / `surgery` / `panel_vm` 只 import 下层，不 import `expression / __init__` |
| I7 | 任何模块**不得引用其他模块的下划线私有名**（`_xxx`） |
| I8 | 模块级 import 图**无环**；延迟 import 不得用于掩盖反向边 |
| I9 | **v4 核不 import `utils.search`**（C4 延伸）；`utils.search` 不 import 任何引擎（gp/mcts/factor） |

> 违反以上任一，视为架构回归。

---

## 4. 契约面（**现行 = 三表**；4.2~4.5 的四层分级为设计意图存档）

### 4.1 总量（2026-10-22 实测：**三表模型**）

```
42 名 = CONTRACT_CALLS 18 + CONTRACT_EXTENSIONS 6 + CONTRACT_DECLS 18
```

> **[4.1 · C 方案变更]** 原「四层冻结 42 名」是 2026-10-21 模型。落地改为**按消费端分三表**
> （`utils/ast/v4/__init__.py` 三个常量，守卫测试 `test_contract_face_frozen` 增删皆红）。
> 新旧映射与差额：
> - T1 CORE (10) + T2 ENGINE (13) → **`CONTRACT_CALLS` (18)**：−`canonical_key`/`subtree_keys`/
>   `SampleSpace`/`slot_const`（迁 `utils/search`，−4）· −`mask`（零生产消费）· −`is_valid_variable`
>   （移入 DECLS）· +`expand_macro`（宏语义唯一出口，键族跨包消费）。
> - T3 EXTENSIONS (6) → **`CONTRACT_EXTENSIONS` (6)**：**不变**。
> - T4 DECLS (13) → **`CONTRACT_DECLS` (17)**：+`Slot` / `OPERATORS`（灭 gp/v53 `_OP_ARITY` 双源）/
>   `py_scalar`（IR 值域归一）· +`is_valid_variable`。
>
> 下方 4.2~4.5 保留为**冻结承诺的强弱分级**（设计意图），**名单以 `v4/__init__.py` 为准**。

### 4.2 T1 CORE（10）—— 4.x 冻结

```
parse_expression  expr_str  eval_panel
canonical_key     subtree_keys
same  walk  depth  node_count
Expression
```

**承诺**：4.x 生命周期内名字、语义、返回类型不变；改名/删除必须 v5。

### 4.3 T2 ENGINE（13）—— 半冻结

```
get  sites  param_sites  const_data_sites  replace  mask  simplify
make_var  make_const
SampleSpace  slot_const  ScopeFacts
is_valid_variable
```

**承诺**：4.x 内**可增**；删除/改名需一个 minor 版本的弃用期 + 迁移指引。
（T2 是"引擎接入面"，允许随新搜索引擎演进，不承诺永久稳定。）

### 4.4 T3 EXTENSIONS（6）—— 4.x 冻结

```
register_function  register_macro  register_variable
unregister_function  unregister_macro  unregister_variable
```

### 4.5 T4 DECLS（13）—— 随 IR 版本

```
Node  Var  Const  Call  Hole
BINOP_NAMES  UNARY_NAMES  CMP_NAMES  BOOL_NAMES  IF_NAME  COMMUTATIVE_OPS
DSLError  ScopeError
```

**承诺**：只增不改名；算子元组的**顺序是事实契约**（`gp/v53/ops.py` 按位置索引）。

### 4.6 消费者 Profile

| Profile | 允许层 | 典型消费端 |
|---|---|---|
| `notebook` | T1 | 手工研究 / notebook |
| `factor` | T1 | factor/v61 |
| `signals` | T1 + T3 + `is_valid_variable` | signals v6（规划） |
| `gp` | T1 + T2 + T4 | gp/v53 |
| `mcts` | T1 + T2 + T4 | mcts/v3 |
| `extension` | T3 | 外部注册用户 |

**规则**：消费端 import 的名字必须落在其 Profile 内；新增 Profile 必须同时
登记真实消费方（R-d 判据）。

### 4.7 消费者原型矩阵（通用性检查）

| 原型 | 需求 | 覆盖 |
|---|---|---|
| Notebook | parse / eval / print / 自省 | ✅ T1 |
| Factor v61 | 2D 面板 + ranked | ✅ T1 |
| Signals v6 | 1D 求值 / 注册原语 / 变量校验 | ✅ T1 + T3；`normalize_data_keys` / `valid_var_prefixes` 走 signals 适配层 |
| GP v53 | 采样 / 范围事实 / 手术 / 签名 | ✅ T1 + T2 + T4 |
| MCTS v3 | 上述 + Hole / 交换律 / 裸 Const 谓词 | ✅ T1 + T2 + T4 |
| LLM（暂停） | 语法说明 / 候选校验 | ⚠️ 语法说明由文档承担，不进契约 |
| 未来新搜索 | 读树 / 采样 / 编辑 / 签名 | ✅ T1 + T2 + T4（接入协议见 §7.3） |

---

## 5. 单入口原则（S1 概念精简）

2026-10-21 S1 已执行，删除以下**非核心投影/双入口**：

| 删除项 | 原位置 | 原因 |
|---|---|---|
| `to_tokens` | printer | 零生产消费；token 流是 v3 适配遗产 |
| `to_ast` | printer | 零生产消费；v4 不再把 Python ast 当输出 |
| `compact_grammar` | expression | LLM 语法出口，零消费 |
| `swap` / `prune` | surgery | 零生产、零测试调用 |
| `Expression.sites/param_sites/get/replace/swap/prune/mask/simplify` | expression | 树编辑只保留 `surgery` 函数一条路 |

**结果**：

| 维度 | S1 前 | S1 后 |
|---|---|---|
| 输出形式 | 字符串 / token / ast | **字符串** |
| 树编辑 | 函数 + 对象方法 | **函数** |
| `Expression` 方法数 | 18 | **10**（求值 3 + 自省 7） |
| printer 出口 | 3 | **1** |
| Python ast 角色 | 输入 + 输出 | **仅输入前端** |

---

## 6. 内部质量规则

### 6.1 算子单一真源

```
ir.OPERATORS           声明：name / symbol / prec / assoc / arity / commutative
printer._AST_OP_CLS    ast 投影（仅 parse 前端使用）
compile._OP_EVAL       求值投影（17 条）
panel_vm._OP_BIN/_OP_UNARY + _VM_UNSUPPORTED
```

**规则**：新增算子必须同时更新声明 + 三处投影；`test_operator_declaration_single_source`
与 `test_panel_vm_operator_coverage` 是红线。

### 6.2 投影性质测试

| 性质 | 判据 | 位置 |
|---|---|---|
| 结构往返 | `same(t, parse(expr_str(t)))` | v4 回归 G 组 |
| 括号最小 | 任一对括号删除后若仍 `same` ⇒ 冗余 | v4 回归 + v61 公式库 |
| 签名稳定 | `canonical_key(t) == canonical_key(parse(expr_str(t)))` | v61 投影闭环 |
| VM 覆盖 | 覆盖集 ∪ `_VM_UNSUPPORTED` == 声明集 | v4 回归 |
| 采样类型 | 两种 rng 下枚举槽均产 Python `bool/str`，且可回收 | v4 回归 |
| 幂等 | `expr_str(parse(expr_str(t))) == expr_str(t)` | v4 回归 |

### 6.3 架构不变量测试

必须把 §3.3 的 I1~I8 写成 AST 扫描用例（`test_architecture_layering`），
禁止只靠人工 review。

### 6.4 代码规模指引

- 单模块 > 600 行必须说明职责；> 800 行应拆分。
- 新增顶层名字前先回答："它的生产消费方是谁？"（R-d 判据）
- 新增模块前先回答："能否放进现有模块而不破坏 §3.3？"

---

## 7. 演进规则

### 7.1 新增算子

```
① ir.OPERATORS 增 OpSpec
② printer._AST_OP_CLS 增 ast 类（若支持打印）
③ compile._OP_EVAL 增求值函数
④ panel_vm 增 opcode，或登记 _VM_UNSUPPORTED
⑤ 跑 test_operator_declaration_single_source + test_panel_vm_operator_coverage
⑥ 若影响 T4 算子元组顺序：视为契约变更，走弃用流程
```

### 7.2 新增原语

```
① utils/ast/core/declarations.py 增声明（版本中立资产）
② registry 自动装载（无需改代码）
③ 若属于 v4 专属：走 v4 本地注册，不污染 core
④ 跑 v4 / gp/v53 / mcts/v3 / v61 回归
```

### 7.3 新增消费端（新搜索引擎）

```
① 选 Profile：gp / mcts / notebook / 新登记
② 只允许 import 该 Profile 的层
③ 实现四件套：parse → eval → sample → edit → sign
④ 加一条"最小接入"回归：仅用 T1+T2 完成一轮评估
⑤ 若缺能力：先提 T2 扩展申请（附真实消费方），不直接摸子模块
```

### 7.4 删除 / 改名

| 层 | 规则 |
|---|---|
| T1 CORE | 只能 v5 大版本 |
| T2 ENGINE | 一个 minor 弃用期 + 迁移指引 |
| T3 EXT | 4.x 内不变 |
| T4 DECLS | 只增不改名；算子顺序不可动 |
| 子模块内部 | 可随时改，但不得破坏 T1~T4 |

### 7.5 禁止事项

| 禁止 | 原因 |
|---|---|
| v4 import v3 / 以 v3 作测试 oracle | 已独立，v3 只维护 |
| 使用 `ast.unparse` 做生产打印 | 文本随 Python 版本漂移；字符串是键 |
| 私有名跨模块引用 | 隐式契约，改一处炸三处 |
| 新增无消费方的顶层名 | 契约面只认真实消费 |
| 同一语义两份算子表 | 历史 5 类投影缺陷的根因 |
| 修改 frozen IR 节点 | 手术/缓存/哈希全部依赖不可变 |
| 用延迟 import 掩盖反向依赖 | 依赖方向必须显式 |

---

## 8. 与 astv3 的对比

| 维度 | ast v3（维护） | ast v4（主线） |
|---|---|---|
| 表示 | Python `ast.Expression` | **4 种 frozen IR 节点** |
| 求值 | 闭包编译 | **闭包 + 面板 VM**（宽面板快 2~3×） |
| 截面处理 | 运行期 CsResolver | **编译期 cs 提升** |
| 宏 | 注册期宏引擎 | **parse 期一次性展开** |
| 声明 | 可变 `FunctionSpec` | **frozen `FuncSpec` + `Slot` + `ScopeFacts`** |
| 手术 | `node_ops` | **`surgery` 路径寻址纯函数** |
| 错误 | 散落 | **`DSLError` 单一基类 + 4 子类** |
| 对外名字 | 57 | **42**（CALLS 18 / EXT 6 / DECLS 18，2026-10-22 常量值域收口后） |
| 代码行（非测试） | 4,467 | **3,612**（13 模块） |
| 与 v2 关系 | 曾以 v2 为 parity 锚 | **零依赖**（v2 已删除） |

---

## 9. 当前状态基线（2026-10-22 实测）

### 9.1 已完成

| 项 | 结果 |
|---|---|
| v2 及旧引擎栈删除 | −26.7k 行（v2 / gp v51·v5·v6 / mcts v1·v2 / factor v5） |
| registry 拆三件 | 831 → declarations 209 + registry 526 + facts 131 |
| 反向依赖解除 | `ir → registry` / `registry → parse` 均清零 |
| 私有名跨模块 | 5 → **0** |
| 契约分层 | **42 名三表**（CALLS 18 / EXT 6 / DECLS 18）；核/声明面全部有生产消费 |
| C 方案（2026-10-22） | 采样/键族/范围链下沉 `utils/search`；`constraints.py` 1419 → 556；架构倒挂（v53 → constraints → v3.registry）清零 |
| S1 概念精简 | −210 行；`Expression` 18 → 10 方法；printer 3 → 1 出口 |
| 算子单源 | 声明 1 + ast 投影 1 + 求值投影 1 |
| 采样类型 | numpy 标量归一（fuzz 不可回收 36 → 0） |
| 投影护栏 | printer 最小括号 / v61 公式闭环 / VM 覆盖 |

### 9.2 验证基线

| 套件 | 结果 |
|---|---|
| `utils/ast/v4` | **34/34**（C 方案把 E 组签名 6 + H 组采样 6 随迁；+2 常量值域用例） |
| `utils/gp/v53` | 47/47 |
| `utils/mcts/v3` | 44/44 |
| `factor/v61` | 18/18 |
| `utils/ast/v3` | 52/52 |
| `utils/gp/v52b` | 25/25 |
| `utils/search` | **14/14**（11 条原守卫 + 3 条版本独立守卫；+ `test_sampling_keys.py` 21/21） |

### 9.3 开放决策（待拍）

| 事项 | 现状 | 建议 |
|---|---|---|
| `__op_invert`（`~`） | 可解析/打印但不可求值，已登记 `_VM_UNSUPPORTED` | 彻底删除（会动 T4 顺序）或保留为语法兼容 |
| `cost()` vs `node_count` | 只有 `node_count` | 搜索侧需要 parsimony 时再加独立 `cost()` |
| `compile` / `parse` 拆分 | 未拆 | 无真实痛点，保持 |
| LLM 语法出口 | S1 已删 `compact_grammar` | 需要时按 T3 EXT 重新提案 |
| 结构化 IR 序列化 | 只有 `expr_str` 往返 | 跨进程归档够用；需要时再加 |

---

## 10. 一句话

> **v4 的竞争力不在"功能更多"，而在"边界更清"：一个 IR、一个输出、一条编辑路径、
> 一张算子表、三表契约、零 v3 依赖、零反向依赖。**
> 任何新增能力，先回答"它属于哪一层、谁是消费方、怎么测"；答不上来就不进 v4。
