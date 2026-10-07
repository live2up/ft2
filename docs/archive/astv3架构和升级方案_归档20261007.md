# utils/ast v3 — 架构与升级方案

> **文档性质**：v3 架构说明 + v2→v3 升级路线。与《astv2升级.md》（v2 问题册，权威版本）、《gp升级方案.md》并列。
> **⚠️ 2026-10-06 状态更新（本文的迁移路线部分已作废）**：AST 下一代引擎 **v4**（原代号 v31，自有 frozen IR）已立项并建成阶段 1（`5e208f0` 建成 → `3773e14` 正名），**v4 为唯一主线，v3 让位为 parity 锚 + 器官捐赠者**。⇒ 本文的 **U2（消费端迁 v3）与 U3 已作废** —— 消费端将来直迁 v4；下文凡以「迁 v3 / v3 转主线 / U2 零进度」为目标的条目一律按此读。**本文对 v3 自身架构与实现的描述（§1~§5）仍然有效。**
> **生成日期**：2026-10-04（**2026-10-04 晚复核修订**：环境版本实测订正、原语数订正、行号引用去腐化、第四转变状态更新）。
> **2026-10-05 宏模型重构**（`7a1a35a` 定稿 + 本次文档重构）：§3 由「两代机制对比」改写为**设计规范**（三条铁律：统一表 / 对外不透明 / 层级灵活），并同步 §1.2 转变表、§2.2 求值主路径、§2.3 消费面、§5.0 缺陷留档、§5.1 差异表、§6 批次、§7 风险。**本次只重构文档，不改引擎代码。**
> **环境快照（实测复核）**：CPython **3.14.7** / numba **0.66.0** / numpy **2.4.6**（原文写 0.67.0 / 2.5.2 有误，已订正；此后不必再手工维护，用 `python -c "import numba,numpy;print(numba.__version__,numpy.__version__)"` 现查）。
> **当前状态**：v3 已落地并**仍是冻结前的唯一主线候选**；v2↔v3 parity **位级一致**（12 组宏+原语混合表达式逐位比对）。**宏模型已定稿**（`7a1a35a`，2026-10-05）：树内保留宏节点 + **编译期展开** + **宏体对外不透明** + `canonical_key` 按展开式算键 —— 三条铁律见 §1.4 / §3。消费接口原子化 L0 出口层已实施（§6 U1.5-0）；宏元数据融合进统一注册表（转变④，B1 修复）已实施（§3.2 / §5.0）；种子来源层 U1.6 路线 C（消费侧 `MacroSeedFactory`）已落地（`utils/search/seeds.py`）；v2 冻结可用。宏关键字实参分叉**已消解**（`7a1a35a` 顺带消除 D1，§5.2）。
> **回归现状（2026-10-05 实测）**：v2 **44/44** · `utils.search` **8/8** · v3 **37/38**。v3 唯一红项 `test_macro_metadata_fused_impl_split` 根因在**测试装配**（根目录 `ft2/__init__.py` 使 pytest 以 `ft2.utils.ast.v3` 加载，而文件内绝对导入为 `utils.ast.v3` ⇒ 同一引擎被实例化两份、两张注册表），**引擎行为经独立探针验证正确** —— 详见 §5.0 B5 与 §6 U1.7。
> **v3 相对 v2 的净收益**（实测 2026-10-05）：引擎 **3520 → 2618 行（−26%）**；层数 6 → **4 环节**；**声明元数据一份**（原语与宏同表同推导，§3.2）；**手术面公共化**（`node_ops` 取代 `surgery.py` 8 私有名，P2-20 债基本清偿）；**错误族单一基类**（`DSLError`）；**宏运行期路径归零**（编译期展开，运行期链上无宏节点）；**宏体对外不透明**（外部算法只见宏节点，参数绑一起动，§3.4）。编译化实测峰值 **1.41x @ N=30**（`cs_*` 路径收益不明显，见 §2.5 注）。
> **尚未完成**：① 消费端切换 U2 零进度（实测 6 个消费方仍全量 import v2，§2.4）；② **宏模型残留收口未做**（统一表的入口守卫、宏默认分类口径、`MACROS`/`FUNC_REGISTRY` 字段重叠无不变式、回归装配，§6 U1.7）；③ `registry.py` 644 行 / 44 定义已成最重模块，后续可考虑切「SearchSpace 六出口」与「注册/声明存储」。
> **实施依据**：v3 按《astv2升级.md》§0.5 架构结论实施——v2 的五条同类缺陷（P1-2/P1-15/P1-16/P1-17/P2-30）同一根因：**同一份 FunctionSpec 被 9 个解读点各自翻译，声明交得出、行为交不出**。v3 的出口不是逐条修，而是换架构：解读口径收敛为 `SearchSpace` 单一出口。

---

## 1. 定位与设计原则

### 1.1 一句话定位

**引擎可换代，原语不换代**：数值语义资产沉淀在 `utils/ast/core`（版本中立），引擎（v2/v3）只是资产的消费方式。v3 是 core 的第二代消费引擎。

### 1.2 五转变（相对 v2）

| # | 转变 | v2 现状 | v3 做法 |
|---|------|---------|---------|
| ① | **宏降维（定稿 `7a1a35a`）** | 宏注册期编译为可调用，常驻 `FUNC_REGISTRY` 与原语共表，求值期与原语同路径（方案C） | 宏 = **参数化 AST 模板**（`FuncSpec.template`），**编译期一次性展开**为普通子树；运行期链上**无宏路径**（零 exec、零假签名）；**树内保留宏节点**（不再 parse 期脱糖）⇒ 对外与原语同形。宏套宏注册期禁止 |
| ② | **编译化** | 每列一次 AST 递归解释 | 每表达式**编译一次闭包链，N 列共享** |
| ③ | **声明出口** | 声明被 9 个解读点各自翻译（gp v5/v6/v51、mcts v1/v2 跨代逐字复制） | `SearchSpace` = GP 采样器 / MCTS 动作表 / 验证闸的**单一来源**，引擎不再自行解读声明 |
| ④ | **元数据融合 + 实现分流**<br>2026-10-05 | 宏与原语**两张平行表**：`FUNC_REGISTRY`(FuncSpec) vs `MACROS`(MacroTemplate)，声明元信息各存一份 | **元数据一份**：宏也是 `FuncSpec`（`func=None` + `template=AST`，`is_macro` 判定），与原语同表同推导（`scalar_slots_of`/`sig_arity` 同源）⇒ 工具层**无须认识「宏」这个类别**。<br>**实现仍分流**：原语运行期直接调用，宏**编译期展开**。详见 §3.2 + §5.1 |
| ⑤ | **层级灵活 + 对外不透明**<br>2026-10-05（`7a1a35a`） | 宏在 v2 里只是"一个能跑的函数"，占层与展开后一致；无"不透明"概念 | ① **宏在树里占 1 层**（`beta` 树内 2 层 vs 展开后 4 层）⇒ 深度预算可回收给外层组合；② **宏体对外不透明**（`walk_opaque_macros`）⇒ 外部变异算子只见宏节点、宏参数**绑在一起动**，不撕裂内部耦合语义。详见 §3.3 / §3.4 |

（**第四转变另有前置**：①「消费接口原子化」L0 出口层，2026-10-04 —— `SearchSpace` 六出口 + `node_ops.py` 手术面 + `AstExpression` 自带手术；编译器 / parse 本体一行未动。L1 组合子（`CompiledExpr` / `SearchKit`）未做，见 §6 U1.5-0。**注意顺序**：原子化（L0，10-04）先落地，随即暴露出「SearchSpace 不认识宏」这个洞，10-05 由元数据融合（④）补上；同日由 ⑤ 补上"层级/不透明"这两个 v2 从未面对过的维度 —— 见 §5.0。）

### 1.3 边界原则：资产与策略分离

- **契约面（必须一致）**：同一表达式 → **位级同结果**。载体 = core 的内核代码 + 声明数据 + 宏 body/参数声明。
- **自由面（各自演进）**：契约面之上的 parse / 编译 / 校验实现 / 语法出口 / 搜索空间组织。
- 判据：改的是"结果从哪来"→ 必须动 core、双版对账；改的是"怎么算得更快更安全"→ v3 随便动，parity 红线兜底。

### 1.4 宏模型三条铁律（2026-10-05 定稿 · 本文档的规范层）

§1.2 是「转变表」（做了什么），本节是**规范层（必须保持什么）**。三条铁律按用户定调确立，是 §3 全部设计的唯一依据；后续任何宏相关改动，先对照本节判合规。

| # | 铁律 | 一句话定义 | 判据（可执行） | 破坏它会怎样 |
|---|------|-----------|--------------|------------|
| **T1** | **原语与宏统一表管理** | 宏不是"另一类函数"，而是 `FUNC_REGISTRY` 里 `FuncSpec` 的**第二种实现形态**（`func=None` + `template`） | 宏相关能力上，`SearchSpace` 六出口 + `node_ops` 手术面**不得出现宏特判**；判定宏一律读 `FUNC_REGISTRY` + `is_macro` | 宏对工具层静默不可见（实测：采样 400 次零命中、`arity`/`build_call` 全抛 `ScopeError`，§5.0 B1） |
| **T2** | **对外不透明** | 宏体内部节点与内部参数位**不进外部算法视野**；外部只面对"一个宏调用节点" | 遍历一律用 `walk_opaque_macros`；`param_sites` 只报宏自身的数据位/标量位 | 子树变异钻进宏体、参数只改一半 ⇒ **撕裂宏的耦合语义**（如"协方差窗口 = 波动率窗口"） |
| **T3** | **层级灵活** | 宏在树中**占 1 层**，深度预算是外层组合的可支配资源 | `tree_depth` 对宏节点计 1；`max_depth` 闸按**树内层数**判定（不按展开后层数） | 宏反而**加深**表达式（实测 `beta` 展开后 4 层 > 手写等价式 3 层），`max_depth=2` 时手写通过而宏被拒 ⇒ 减层收益倒挂 |

**三者的关系（一条因果链，不是三件独立的事）**：

```
T1 统一表      ── 提供能力：工具层能看见宏，能按声明采样 / 换函数 / 校验
T3 层级灵活    ── 提供空间：宏占 1 层，深度预算可回收（树内保留宏节点）
T2 对外不透明  ── 提供保护：外部算法整块操作宏，不破坏其内部耦合
```

**顺序不可颠倒**：先有 T3（树内保留宏）才需要 T2（不透明）；先有 T1（同表）才有"外部算法统一处理宏"这个前提。两次实测教训分别对应 T1（§5.0 B1）与 T3+T2 的组合（宏在树上消失 ⇒ 无法宏级变异、深度不减反增，`7a1a35a` 提交说明）。

**边界声明（铁律不管的事）**：

- **数值语义**归 §1.3 契约面（宏 body 在 core 共享 → parity 红线守）。
- **"要不要把宏当种子"**属消费侧策略（U1.6 路线 C 的 `MacroSeedFactory`），不是引擎特性 —— 引擎只保证"宏可被采样、可被展开"。
- **宏该归哪个分类**属声明治理（§3.7 挂账），T1 只保证"进表后与原语同权"。

---

## 2. 三层架构

### 2.1 分层总览

```
消费层    signals/v5 · factor/v6 · utils/gp/v51 · utils/mcts/v2 · utils/llm · utils/search
              │  import（⚠️ 实测仍**全部指向 v2**，U2 阶段切换）
引擎层    utils/ast/v2（冻结维护）      utils/ast/v3（主线，独立优化）
              │                              │
              └──────── 求值位级 parity（回归守门 · v2 44/44 · v3 37/38 见 §5.0 B5）────────┘
              │                              │
资产层    utils/ast/core —— 零引擎依赖，单向消费
          functions.py（numba 内核逐字节同冻结 v2 + 组合型原语段）
          declarations.py（88 原语声明 + 63 变量前缀 + beta/ts_var 宏 + 9 分类表，纯数据）

【2026-10-04 新增】v3 出口面（U1.5-0，引擎本体之外）
          SearchSpace 六出口 —— 造树/采样/变异/加权/换函数/验证
          node_ops 手术面   —— sites/param_sites/replace/simplify（取代 surgery 私有名）
          AstExpression     —— 身份面自带手术（消费端不再直接摸 tree）

【2026-10-05 新增】宏模型定稿（转变④⑤，见 §3 铁律 T1/T2/T3）
          统一表：宏 = FuncSpec 第二形态（func=None + template=AST + params，is_macro 判定）
                  ⇒ 原语与宏同表同推导，工具层无须认识「宏」类别
          层级灵活：树内保留宏节点（占 1 层）⇒ 深度预算可回收给外层组合
          对外不透明：walk_opaque_macros 供 sites/param_sites ⇒ 宏参数绑一起动
          展开时机：编译期（compiler._build_call）⇒ 运行期链上无宏路径
          唯一例外：canonical_key 按展开式算键 ⇒ 保住「宏 ≡ 手写展开式」去重等价
```
> 原语数以 `utils/ast/core/declarations.py` 的 `len(DECLARATIONS)` 为准（实测 **88**；原文 89 是 ts_var 转宏前的旧值）。分类 9 个，其中 `diagnostic` 1 个默认被 `SearchSpace` 隔离 → 默认可搜空间 **87** 个原语。**注册后 `FUNC_REGISTRY` 共 90 条**（88 原语 + `beta`/`ts_var` 两宏，元数据融合后同表，见 §3.2）。

### 2.2 v3 模块依赖链（自底向上 · 单向无环 · 实测 2026-10-05）

```
errors (48 行 · 5 定义)
   │  DSLError 基类 → DSLSyntaxError / DSLSecurityError / DSLParamError / ScopeError
   │  （`except DSLError` 一网打尽；零内部依赖）
   ▼
registry (644 行 · 44 定义)          ★ 本层最重
   │  FuncSpec（原语/宏两形态）· VarSpec · MacroTemplate · MACROS（宏模板存储，见 §3.2 注）
   │  SearchSpace 六出口 · scalar_slots_of / validate_scalar · 变量注册 · 造树原语
   ▼  ⚠️ 唯一需延迟导入的边：register_macro 要解析宏体（函数体内 import parse）
parse (269 行 · 12 定义)
   │  安全 parse → 契约闸(arity+字面量值域，按 FuncSpec.params 判宏 arity)
   ▼  ★ 树中**保留宏节点**（_expand_macros=False）——层级灵活(T3)的落点
compiler (375 行 · 21 定义)
   │  闭包编译（每表达式一次，N 列共享）+ 宏节点编译期展开 + cs_* 提升 + 求值门面
   ▼
signature (86 行 · 3 定义)   node_ops (279 行 · 13 定义)
   │  canonical_key（遇宏先展开再算键）  walk_opaque_macros + sites/param_sites/replace/simplify
   ▼  ★ node_ops 取代 utils/ast/surgery.py 的 8 个私有名；opaque 遍历=对外不透明(T2)
spec (165 行 · 18 定义)
      AstExpression 身份面（自带 evaluate + 手术）+ LLM 语法出口
   ▼
__init__ (93 行) —— 契约面装配，47 名
```

**求值主路径**（`"cs_rank(ts_roc(CLOSE, 20))"` 为例）：

```
parse_expression ─ ① ast.parse 语法错→DSLSyntaxError
                 ─ ② _check_safety：白/黑名单 + 全节点递归
                      └ Call → _check_call_contract：arity 闸 + 字面量值域闸
                         （宏按 FuncSpec.params 归位 ⇒ kw 合法，与原语同源）
                 ─ ③ _check_complexity：深度/节点数上限
                      ★ 按**树内层数**判（宏占 1 层）——层级灵活(T3)
                 ─ ④ 树内保留宏节点（默认不脱糖）⇒ 对外同形、深度可回收
compile_expr   ─ ⑤ 闭包编译一次（对比 v2 每列一次 AST 递归解释）
                 └ 遇宏节点 → _build_call 查 FuncSpec.template 替换形参后编译展开式
⑥ cs_* 提升为预计算面板变量，剥外层 cs_rank
eval_panel     ─ ⑦ 逐列复用闭包 → 终局 inf→NaN → ranked 出最终截面排名
                 → ndarray (T,N) → GP fitness / signals 信号 / factor 面板
```

> **两道"展开"的位置不同，是刻意的**：
> - **parse 期**（`registry::register_macro` 内）：解析宏体 → 宏体**只含原语调用**（宏套宏在此拒绝，smuggling 结构上不可能）。
> - **编译期**（`compiler::_build_call`）：形参替换 + 展开式编译 ⇒ 运行期链上零宏节点。
>
> 曾试过在 **parse 期**对**表达式**脱糖（`7a1a35a` 之前），已回退 —— 代价是宏在树上消失：GP/MCTS 变异算子全都作用在树上，宏不可见；`max_depth` 计展开后层数（`beta` 实测 5 层）反而更早被拒。**层级灵活（T3）是选择编译期展开的唯一决定性理由。**

**声明的三种形态**（同一张表，`is_macro` 统一判定）：

| 形态 | 载体 | `func` | `template` | 树上形态 | 求值期 |
|---|---|---|---|---|---|
| 原语 | `FuncSpec` | Python 内核（core） | — | `Call(原语名)` | 直接调用 |
| 宏 | `FuncSpec` | `None` | 参数化 AST | `Call(宏名)`，**占 1 层** | 编译期展开后调用原语；运行期无宏路径 |
| 变量 | `VarSpec` | — | — | `Name` | 名称/前缀白名单 |

> **注意「树上形态」列**：v2 的宏在展开后进树，v3 的宏**在树上保持 Call 形态**。这是 T3（层级灵活）与 T1（对外同形）的共同前提，代价是消费端若直接 `ast.walk` 会同时看到宏名与原语名 —— 故一律用 `get_functions`/不透明遍历（§3.4）。

### 2.2b 各文件职责明细

| 文件 | 职责 |
|------|------|
| `errors.py` | 错误族单一基类 `DSLError`：DSLSyntaxError / DSLSecurityError / DSLParamError / ScopeError（`except DSLError` 一网打尽） |
| `parse.py` | 安全 parse → 契约闸（arity + 字面量值域，`_check_call_contract`；宏 arity 按 `FuncSpec.params` 归位，故 kw 合法）→ 复杂度闸（**按树内层数**）→ **树内保留宏节点**（默认不脱糖）。`_MacroExpander`/`_substitute` 仍在，但只服务于①注册期解析宏体②编译期展开 |
| `registry.py` | frozen 声明（FuncSpec/VarSpec/MacroTemplate）+ `MACROS`（宏模板存储，另三处消费见 §3.2 注）+ `scalar_slots_of`/`validate_scalar`（镜像 v2 同名语义）+ **`SearchSpace`（六出口：arity / sample_params / resample_slot / sample_call / build_call / sample_function / siblings + violations / check）** + **造树原语 `make_var`/`make_const`/`make_call`** + **`register_macro` 内部转 `FuncSpec`**（T1 落点，§3.2） |
| `compiler.py` | 闭包编译 + **宏节点编译期展开**（`_build_call` 查 `FuncSpec.template` 复用 `parse._substitute`）+ cs_* 提升（镜像 v2 resolver 语义）；门面 `eval_panel`/`evaluate` 签名与 v2 一致 |
| `signature.py` | `canonical_key` / `subtree_keys`（结构签名；**遇宏先展开再算键** ⇒ 宏 ≡ 手写展开式，纯函数不改入参，§3.4 唯一例外） |
| `node_ops.py` | **AST 手术面**（`walk_opaque_macros`/`walk`/`depth`/`expr_str`/`same`/`sites`/`param_sites`/`replace`/`simplify`）——P2-20 的替代解，取代旧消费端直取 `surgery.py` 私名名的局面；`sites`/`param_sites` 走**不透明遍历**（T2 落点） |
| `spec.py` | `AstExpression` 门面对象（身份面：**自带手术** `sites`/`param_sites`/`replace`/`simplify` + 惰性结构自省）+ LLM 语法出口（`grammar_spec_compact` 读 `MACROS` 列宏清单）；造树器已于 U1.5 迁至 registry，本模块只作同名转发 |

```
表达式字符串
   │ parse_expression
   ▼
安全 parse ──► 契约闸（arity/字面量值域，宏按 params 归位）──► 复杂度闸（树内层数）
   │  树中保留宏节点（对外同形 · 占 1 层）
   ▼
闭包编译（一次）：遇宏节点 → 查 template 替换形参 → 编译展开式
   │  + cs_* 提升为预计算面板变量
   ▼
eval_panel：逐列复用闭包 → 终局 inf→NaN → ranked 剥外层 cs_rank
```

### 2.3 消费面：原子出口（消费端迁移后的目标形态）

| 需求 | 出口 | 不可手写（自读声明的旧做法） |
|---|---|---|
| 造一棵调用 | `SearchSpace.build_call(name, rng, subtree=…)` | 遍历 `data_vars`+`param_pool`+`param_ranges` |
| 采全部标量槽 | `SearchSpace.sample_params(name, rng)` | `rng.choice(spec.param_pool)` |
| 改一个参数（变异） | `SearchSpace.resample_slot(name, slot, rng)` | 自己数 pool/ranges 起点偏移 |
| 采函数名（加权） | `SearchSpace.sample_function(rng, weights=…)` | 遍历 `FUNC_CATEGORIES` 合成权重 |
| 换同元数函数 | `SearchSpace.siblings(name)` | 遍历注册表比 arity |
| 范围验证 | `SearchSpace.check(tree)` / `violations(tree)` | 自行判变量闭集 / diagnostic 隔离 |
| 改树（手术） | `node_ops.sites`/`param_sites`/`replace`/`simplify` | import `utils/ast/surgery.py` 私有名 |
| **遍历子树（不透明）** | **`node_ops.walk_opaque_macros(tree)`** | `ast.walk`（会钻进宏体，破坏宏语义） |
| **去重/结构签名** | **`canonical_key`**（宏按展开式算键） | 按宏名单独自计键（宏 ≡ 展开式会被判成两个表达式） |
| 表达式对象 | `AstExpression`（自带 evaluate + 手术） | 直接摸 `ast.Expression` |

**判据统一**：`FUNC_REGISTRY` + `is_macro`（T1）。**`MACROS` 的例外用途仅三处**（§3.2 注），新增宏逻辑时不得直接摸它。

⚠️ `SearchSpace.sample_call` 的 **rng 消耗顺序是兼容基线**（data_vars 不耗 rng → 数据子树 → 标量槽），与 `gp/v51/tree_gen.py::_build_call_args` 逐行一致——改它等同破坏同 seed 复现，属破坏性变更。

### 2.4 消费端切换现状（实测 2026-10-05）

| 消费方 | 仍 import v2 处数 | 已用 v3 |
|---|---|---|
| `signals/v5` | 13 | 0 |
| `utils/gp/v51` | 11 | 0 |
| `utils/mcts/v2` | 6 | 0 |
| `factor/v6` | 5 | 0 |
| `utils/llm` | 3 | 0 |
| `utils/search` | 3（仅探针） | 3（`MacroSeedFactory` 注入 v3 `MACROS`） |

**U2 尚未开始**（§6）。`utils/search/seeds.py` 是唯一已接 v3 的模块，且它走**注入式**（零引擎依赖红线不破）。

### 2.5 代码量（截至 2026-10-05，不含回归测试）

| 版本 | 文件 | 行数 |
|------|------|------|
| v2 | descriptions / dsl / registry / resolver / runtime / spec / \_\_init\_\_ | **3046** |
| v3（U0 落地时） | errors / parse / registry / compiler / signature / spec / \_\_init\_\_ | **1330**（44%） |
| v3（+U1.5 接口原子化） | 上述 + `node_ops.py`，registry/spec/\_\_init\_\_ 增量 | **2111**（69%） |
| v3（+10-05 元数据融合） | 上述（`FuncSpec` 增 `template`/`params`/`is_macro`；`register_macro` 转 `FuncSpec`） | 约 **+30**（声明融合，实现未动） |
| v3（+10-05 宏模型定稿 `7a1a35a`） | 上述 + `node_ops`（不透明遍历）/ `signature`（展开算键）/`parse`（保留宏节点）/`compiler`（编译期展开） | 约 **+120**（`walk_opaque_macros` + `_expand_macro` 为主要增量；求值链净增 ≈0，仍是"一表达式编译一次"） |

精简主因：resolver 层整体删除（cs 语义并入 compiler 的提升变换）+ 宏运行期路径（编译器/形参改名防线）消失。
U1.5 接口原子化的增量（+781）几乎全是**新增出口**而非引擎本体：`node_ops` 手术面 279 行 + `SearchSpace` 六出口 91 行 + `AstExpression` 手术方法 26 行 —— 编译器 / parse 本体一行未动（性质与 U1.5 提案「纯出口层重排」一致）。
10-05 元数据融合只动**声明侧**（`FuncSpec` 字段 + `register_macro` 构造），**parse/compiler 展开逻辑一行未动**，故增量极小且 parity 零变化。

> **编译化收益实测**（2026-10-05，v2/v3 同表达式 `eval_panel`，仅计求值）：

| 表达式 | N=1 | N=6 | N=30 | N=100 |
|---|---|---|---|---|
| `ts_mean(CLOSE,5)` | 1.03x | 1.28x | **1.41x** | 1.26x |
| `ts_roc(CLOSE,10)` | 1.06x | 1.17x | 1.25x | 1.23x |
| `cs_rank(ts_roc(CLOSE,10))` | **0.89x** | 0.96x | 1.19x | **0.99x** |

⚠️ **勿只报好数字**：收益**温和且不均匀**，峰值 1.41x @ N=30；**`cs_*` 路径基本无收益**（N=100 时 0.99x），而 `cs_*` 是 `factor/v6` 主力；**1D 下 v3 反慢**（无列共享 ⇒ 白付编译开销）。故「编译化」的正当性主要在**结构**（求值链无宏路径、声明单一出口），性能是次要收益。

### 2.6 独立性红线

**v3 源码零 import v2**（内核唯一源 = core）；全库唯一同时驱动两版的是 `v3/regression_test.py`（parity 断言需要，测试不算依赖）。

---

## 3. 宏模型设计规范（定稿 2026-10-05）

> **本节体例**：规范，不是历史记录。三条铁律（§1.4）在此逐条落地为可执行判据；每个设计选择都附**反例**（不这么做会怎样）与**实测证据**。历史决策与踩坑留痕在 §5.0 / §6，设计提案（宏种子 A′、`CompiledExpr`/`SearchKit`）在 §6 U1.5/U1.6。
>
> **一句话设计**：
> > 宏 = **原语的二次开发**。对外**与原语同形**（同一个 `FUNC_REGISTRY`、同一条 `Call` 形态、同一套工具），对内**实现分流**（编译期展开成纯原语子树，运行期零宏路径），对外**不透明**（外部算法只见宏节点，不进宏体）。

### 3.1 铁律落地表（一页速查）

| 铁律 | 实现落点（符号） | 实测判据 | 破坏形态 |
|---|---|---|---|
| **T1 统一表** | `registry.register_macro` 内部转 `FuncSpec`（`func=None` + `template` + `params`）；`FuncSpec.is_macro`；`unregister_macro` 双表同清 | `SearchSpace().arity('beta')=(3,3)` · `sample_params('beta')=[60]` · `siblings('beta')` 8 个 · `build_call('beta')` 通 · 1000 次采样命中宏 22 次（≈2/90 与表大小一致） | 宏对工具层**静默不可见**（400 次零命中，`arity`/`build_call` 抛 `ScopeError`） |
| **T2 对外不透明** | `node_ops.walk_opaque_macros` 供 `sites` / `param_sites`；`param_sites` 按 `FuncSpec.data_args` 判参数位 | `ts_mean(beta(CLOSE,VOLUME,60),10)` 的 `param_sites` = **2 位**（`ts_mean`.d + `beta`.d），宏体 `ts_cov`/`ts_std` **不暴露**；`sites` 含宏节点可整块替换 | 参数位从 2 变 3，变异只改一半 ⇒ **撕裂宏的耦合语义** |
| **T3 层级灵活** | `parse.parse_expression` 默认 `_expand_macros=False`（树内保留宏节点）；展开挪到 `compiler._build_call` | `beta(CLOSE,VOLUME,60)` 树内 **2 层** / 展开后 4 层；`ts_var(CLOSE,20)` 2 层 / 展开后 3 层；`max_depth=2` 时 `beta` **通过**而手写展开式被拒 | 深度**不减反增**（`beta` 展开后 4 层 > 手写等价式 3 层，嵌套时 5 层）⇒ 减层收益倒挂 |

### 3.2 T1 统一表：一表两形态

**声明层**（`FUNC_REGISTRY`，实测 90 条 = 原语 88 + 宏 2）：

| | 原语形态 | 宏形态 |
|---|---|---|
| `func` | Python 内核（`utils/ast/core/functions.py`） | `None` |
| `template` | — | 参数化 AST（形参名占位） |
| `params` | `()` | 形参名元组（数据位在前，标量槽在后） |
| 声明类字段 | `data_args` / `scalar_slots` / `slot_names` / `sig_arity` / `data_vars` / `param_pool` / `param_rules` / `category` / `description` / `domain` —— **由 `scalar_slots_of` + 签名同源推导** |  |
| `is_macro` | `False` | `True` |
| 求值 | 运行期直接调用 | 编译期展开为原语子树后调用 |

**为什么元数据必须与实现分开**（这是本模型最容易被"顺手优化"掉的一点）：

- 若把实现也统一（即回到 v2 的"注册期编译成可调用"）→ 必须装假 `inspect.Signature`、必须防形参名捕获（v2 的 `_mp_` 前缀改名）、且**宏节点 ≠ 手写展开式**（去重语境变成两个不同表达式）。
- 统一元数据拿的是"**同表同工具**"，不统一实现保的是"**运行期无宏**" —— 两者管的是不同层，不冲突。

**> 注：`MACROS` 是什么**（**2026-10-05 阶段 1 已改写**）

> **原描述（`5289fda`~`7a1a35a` 期间）**："`MACROS` 是派生视图（非真相）" —— **不准确**：当时它是宏的**存储表**，与 `FUNC_REGISTRY[name]` 字段重叠（`params` / `param_pool` / `category` / `description` 各存一份，template 同一对象），且已发生两容器口径相反的实际缺陷。
>
> **现状（D1/D2 落地后）**：存储表**已删除**。
> - `CALLABLES` = **唯一真相表**（原语 88 + 宏 2 同表，键 = DSL 名）；
> - `MACROS` = 由 `CALLABLES` 实时派生的**只读视图**（元素即 `FuncSpec` 本身）；
> - `FUNC_CATEGORIES` = 同样改为派生视图 ⇒ **注销后不再残留空分类键**（原缺陷）。
>
> **合法消费点**（新增宏逻辑时不得再加第四处）：① `registry` 宏套宏检测 ② `spec.grammar_spec_compact` LLM 语法出口 ③ `utils/search/seeds.py::MacroSeedFactory`（注入式，读 `.params` / `.param_pool`）。**其余一切读 `CALLABLES` + `is_macro`。**
>
> **残留债**（字段重叠已消除；余下两项挂账 §6 U1.7）：`ARITY_MISMATCH` **31 条**声明↔签名不一致（少传槽位会落到实现默认值 = 静默算错，本轮只暴露未改行为）、宏分类语义归属（默认已从非法的 `'macro'` 改为 `'math'`，待阶段 2）。
>
> ~~（以下为 `7a1a35a` 期间的旧描述，已由上方取代：`MACROS` 曾是存储表、字段与 `FUNC_REGISTRY` 重叠、`register_function` 撞宏名会静默覆盖。）~~

### 3.3 T3 层级灵活：为什么展开必须在编译期

**三个候选时机的取舍**：

| 方案 | 宏在树中 | 深度语义 | 外部算法能否宏级变异 | 评价 |
|---|---|---|---|---|
| v2：注册期编译成可调用 | 无宏节点（本体就是函数） | 与展开后一致 | 无"宏"概念（宏已消失） | 运行期二等公民，要防假签名 |
| v3 早期：parse 期脱糖 | 消失 | **展开后层数**（`beta` 5 层） | ✗ 变异算子全作用在树上，宏不可见 | ✗ 减层倒挂 + 宏级变异不可能 |
| **v3 定稿：编译期展开** | **保留 `Call(宏名)`，占 1 层** | **树内层数**（`beta` 2 层） | ✓ 宏是一个可寻址节点 | ✓ 采用 |

**层级灵活如何变成 GP/MCTS 的实际能力**（这是 T3 的目的，不是副作用）：

1. **深度预算可回收**：`max_depth=2` 时 `beta(CLOSE,VOLUME,60)` 通过，而其手写展开式（4 层）被拒 ⇒ 宏是"**省层数**"的表达式，在同样深度预算下能表达更复杂的关系。
2. **参数耦合由结构保证**：`beta` 的 `Cov`/`Var` 窗口同名参数在模板层已锁死；外部只能动宏自己的 `d` 槽（`param_sites` 只报 1 位）。
3. **宏级变异可寻址**：`sites` 能整块替换/删除一个宏节点（等价于"把这段关系整体换掉"），这是原语做不到的粗粒度动作。
4. **种子与深度解耦**：`MacroSeedFactory`（U1.6）产出的种子天生占 1 层，GP 初始化种子的深度分布与手工种子一致，不会"种子一进去就撞深度闸"。

⚠️ **T3 的代价（须写进风险登记）**：`max_depth` 的语义从"展开后层数"变成"树内层数"，**与 v2 不同**（v2 是展开后）。若某个历史配置按 v2 语义调过深度上限，迁到 v3 后同一表达式会更早通过 —— 这是**放宽**（更多表达式可通过），不会把原本合法的表达式拒掉，但深度闸的"紧度"标定需重做一次。

### 3.4 T2 对外不透明：做什么 / 不做什么

**不透明（刻意）**：

- `walk` 系：外部遍历用 `walk_opaque_macros`，遇宏节点**整块跳过**其子树（`node_ops.sites` / `param_sites` 已切到此路径）。
- 参数位：宏**只暴露自身标量槽**（按 `FuncSpec.data_args` 判，不按"位置>0 且值为 int"的旧启发式）⇒ float 标量位同样受护（修 P2-10）。
- 内部结构优化（对宏体做 CSE、拆分 `Cov/Var`、改写宏体表达式）**对外部不可见** ⇒ 引擎将来可以自由优化宏体，不影响任何搜索算法。

**透明（刻意，唯一一处）**：`canonical_key` —— 遇宏节点先展开再算键（`signature._expand_macro`，纯函数、不改入参，与 `compiler._build_call` 共用同一份 `parse._substitute` 形参替换口径）。

- **为什么这一处必须透明**：结构去重/频繁子树监控需要"**宏 ≡ 其手写展开式**"的等价性。若按宏名单独计键，`beta(...)` 与手写展开式得到两个不同键 ⇒ 去重把它们当两个表达式（这正是 v2 的行为；v3 早期靠"parse 期展开"天然规避，改为树内保留后**必须显式补上**）。
- **为什么这不违反 T2**：T2 管的是"**外部算法不得依赖宏体内部结构**"。`canonical_key` 依赖的是"**宏的语义等价类**"，不是"宏体怎么写的" —— 它对宏的取值是**纯函数**（同一宏名+参数 ⇒ 固定展开式 ⇒ 固定键），外部拿到的仍是稳定的去重口径，不需要知道宏体长什么样。
- 实测：`canonical_key('beta(CLOSE, VOLUME, 60)') == canonical_key('ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)')` → `True`。

**不透明 ≠ 不校验**：宏体在 `register_macro` 时就经 `parse_expression` 解析并**只允许原语调用**（宏套宏注册期拒绝）⇒ 展开产物必然过原语闸，smuggling 结构上不可能。运行期还按 `FuncSpec.params` 做 arity 归位 + `validate_scalar` 校验动态标量。

### 3.5 等价性证据（parity 红线 + 结构等价）

| 验证 | 结果 |
|------|------|
| `test_parity_macro_beta`（beta/ts_var/嵌套 × ranked/plain） | v2↔v3 **tobytes 逐位一致** |
| `test_parity_ts_math_2d` / `_ranked` / `test_parity_1d_*` | 原语侧同样逐位一致（宏的存在不改变原语语义） |
| `test_native_macro_seed_expansion_and_parity` | 自注册宏 `mom_ratio` vs 手写展开式**逐位一致** |
| `test_macro_desugared_at_compile_only` | 编译期展开后的闭包 ≡ 手写展开式求值（`assert_array_equal`） |
| `test_macro_desugared_no_macro_node` | 树中**有**宏节点（正向断言；旧版锁的是被推翻的 parse 期展开行为） |
| `test_macro_is_primitive_like_for_mutation` | T2/T3 四不变量：对外同形 / 宏级可寻址 / 宏体不透明 / 宏减层 |
| `test_macro_metadata_fused_impl_split` | T1 三不变量：元数据同表 / 编译期展开 / 注销双表 |
| `beta(...)` vs 手写展开式 | **同 `canonical_key`**（去重等价，见 §3.4） |
| 回归套件 | v2 **44/44** · `utils.search` **8/8** · v3 **37/38**（唯一红项=测试装配，§5.0 B5；引擎行为经独立探针验证正确） |

### 3.6 与 v2 的宏机制对照（留档）

| | v2 | v3（定稿） |
|---|---|---|
| 宏身份 | 注册期编译出的**可调用**（`_compile_macro`，P1-13 装 Python 签名） | **AST 模板**（`FuncSpec.template`），编译期按需展开 |
| 注册表 | 与原语共表（`macro_body` 字段标记） | **同表**（`func=None` + `template`，`is_macro` 判定） |
| 树上形态 | 无宏节点（展开进树） | **保留 `Call(宏名)`**，占 1 层 |
| 求值 | 宏与原语同一 `_eval_node`，运行期不可区分 | **运行期无宏**（编译期展开 → 纯原语链） |
| 外部遍历 | 无"不透明"概念（宏已消失） | 宏体不透明（`walk_opaque_macros`），参数绑一起动 |
| 结构签名 | 宏名参与（与手写展开式**不同键**） | 按展开式算键（与手写展开式**同键**，特性） |
| 防线 | 假签名 + 形参改名 `_mp_` + 死参数拦截 | 宏套宏注册期拒绝 + arity 按形参归位（kw 合法）+ 展开产物过原语闸 |
| 关键字实参 | 接受（Python 签名绑定） | 接受（`7a1a35a` 起按形参名归位，**D1 已消解**） |
| 注销 | `unregister_function` 单路 | 双表同清；`unregister_function` 遇宏报错（不留双路） |
| 定位 | 二等运行期公民（能跑但要防） | **零成本语法糖 + 可寻址节点 + 搜索种子** |

### 3.7 边界与挂账（宏模型的已知未决项）

| # | 项 | 现状（实测） | 处置建议 |
|---|---|---|---|
| U1 | `register_function` 不检查宏名 | 用宏名注册原语会**静默覆盖** `FUNC_REGISTRY`、而 `MACROS` 仍持模板 ⇒ 双容器口径相反（求值按注册表走） | 加对称守卫：`name in MACROS` → 报错并指向 `register_macro`（与现有 `unregister_function` 拒宏对称） |
| U2 | 宏默认 `category='macro'` 不在 `VALID_FUNC_CATEGORIES`（9 个搜索分类）内 | 用户 `register_macro` 不显式给 category 时落进非法键；消费端 `weights[spec.category]` 会 miss | 默认改 `'math'`（对齐 v2 口径）；或把 `macro` 纳入合法分类并定义其权重语义 |
| U3 | 分类索引空键残留 | `unregister_macro` 后 `FUNC_CATEGORIES['macro']` 留 `[]`，键集与合法分类漂移 | `_remove_spec` 回收空分类键 |
| U4 | `MACROS` 与 `FuncSpec` 字段重叠、无不变式 | `params`/`param_pool`/`category`/`description` 两处各存一份 | 补不变式测试（两者必须逐项相等）；或让 `MACROS` 退化为纯 `{name: template}` 索引 |
| U5 | 宏 `domain` 硬编码 `'panel'` | 原语按 `cs_` 前缀推导、宏直接写死（实测 `beta.domain='panel'`） | 宏展开后必为列域语义，改 `'col'` 或抽成按形态推导 |
| U6 | 宏无 `data_vars` 声明 | `build_call` 不指定数据位时从变量池采 ⇒ 可能 `beta(CLOSE, CLOSE)` 恒退化 | **不给宏发明原语没有的规则**（用户定调），退化是采样层通病（`ts_corr(CLOSE,CLOSE,10)` 同理），随 GP 迁移统一处理 |
| U7 | 深度语义与 v2 不同（树内层数 vs 展开后层数） | 见 §3.3 代价说明 | 迁移表写明；深度闸标定重做一次 |


---

## 4. 与 v2 的一致性契约（三条纪律）

契约面 = "同一表达式 → 位级同结果"。守住它靠三条纪律：

1. **一致的是语义，不是实现。** 宏 body/参数声明在 core 共享（已做到）；宏的调用语法契约（收不收 kw）属引擎自由度——但行使自由必须**同步改自己的语法出口**。**现状已自洽**（`7a1a35a` 起宏 arity 按 `FuncSpec.params` 归位，kw 合法，与原语同源），历史上的"语法出口宣传 kw、宏却拒绝"矛盾已消解（D1，§5.2）。
2. **校验镜像 = 手工同步负债，挂账看管。** v3 `scalar_slots_of`/`validate_scalar`（`v3/registry.py`）镜像 v2 `_build_call_rules`/`_validate_scalar_param`，同步机制 = parity 测试。**规矩：v2 侧校验规则再变（如 P1-17 类），必须同批带 v3 跑双回归。** 若镜像逻辑长到难维护，再把"声明→标量槽规则"推导上收 core（现在 50 行，不值得提前抽象）。
3. **新原语/宏一律先进 core。** 禁止在 v3/registry 里直接注册新原语——那会让 core 不再是完整声明源，"两版一致"范围缩水且 parity 测不到。哪天出现 v3 需要、v2 给不了的原语，那是 v2 该退役的信号，不是分叉的理由。

**终点**：v3 验证成熟 → 硬删 v2（注释留痕 + 迁移表，不留别名）→ core 资产长存。收敛方向 = 一个引擎 + 一份资产。

---

## 5. 已知差异与待决事项

### 5.0 实测发现的 bug 与随之而来的设计改动（记录留档）

> 体例：本节记**「实测发现了什么 → 因此改了什么」**，与 §5.1（v2↔v3 行为差异）分开——前者是 v3 自身在演进中被自己的护栏/探针抓出的问题，后者是跨版本的对外差异。所有条目附 commit。

#### B1 · SearchSpace 完全不认识宏（严重 · 已修 2026-10-05 `5289fda`）

**症状**：`MacroTemplate` 被放在平行的 `MACROS` 表、`FUNC_REGISTRY` 之外。`SearchSpace` 只读 `FuncSpec`，于是宏对全部工具不可见：

| 实测（探针 `probe_searchspace_macro.py`） | 融合前 |
|---|---|
| `SearchSpace.functions`（默认 87 个） | **不含** `beta`/`ts_var` |
| `sample_function(rng)` 采样 400 次 | **零命中**宏 |
| `arity('beta')` / `siblings('beta')` / `build_call('beta')` | 全抛 `ScopeError` |
| `check(tree)`（含宏的树） | ✅ 通过（**验证闸与生成闸读了两份不同白名单**——「处理了一半」） |

**根因**：与 astv2 §0.5「同一份 `FunctionSpec` 被 9 个解读点各自翻译」**同病**——声明有了却没出口。此处具体化为「宏的声明元信息在 `MacroTemplate`，而工具层只认 `FuncSpec`」。

**修复**：元数据融合进统一注册表（见 §1.2 转变④ + §3.2）。融合后实测全转绿：`arity('beta')=(3,3)`、`sample_function` 300 次采到宏、`build_call` 通。**实现仍分流**——当时（`5289fda`）展开逻辑一行未动，12 组宏+原语混合 parity 仍位级一致；**后续 `7a1a35a` 把展开时机从 parse 挪到编译期（T3），本条的"实现未动"仅对 `5289fda` 成立**。

**教训**：「降维/解耦」类重构容易**连带切断下游可见性**。落地任何「把 X 移出主表」的改动后，必须回头验证「读主表的工具」对 X 是否仍可用——否则就是制造了一个**静默不可用**的洞（比报错更难发现）。

#### B2 · 回归用例锁的是「坑存在时的行为」（中 · 已改写 2026-10-05 `5289fda`）

**症状**：`test_searchspace_arity_and_sampling` 有一行 `assert 'beta' not in space.functions  # 宏不在原语空间`。

**问题**：这条断言**锁的正是 B1 那个 bug 的表现**（宏不在空间），把它当「正确行为」固化了下来。若不察觉，修复 B1 反而会被这条回归挡住、或逼人绕过。

**处置**：按 AGENTS.md「必须破时：硬删除 + 注释留痕 + 迁移表」**改写为正向断言**（元数据同表 + 两种形态共存），原断言原文与「为何要改」写进注释留档。**教训**：写回归时问「这条锁的是**正确**还是**当前**行为」——锁当前行为的断言会在修 bug 时变成路障。

#### B3 · `unregister_macro` 只清一张表 → 幽灵条目（中 · 已修 2026-10-05 `5289fda`）

**症状**：元数据融合**引入的新缺陷**。`unregister_macro` 原本只 `MACROS.pop`，融合后 `FUNC_REGISTRY` 里同名 spec 残留 → **幽灵条目**（仍被 `SearchSpace`/语法出口看到，但展开期查不到模板 ⇒「看起来可用、实际报错」）。

**与 astv2 P2-N4「索引与注册表脱节」同源**。修法：`unregister_macro` 双表+分类索引同清；`unregister_function` 遇宏形态直接报错（一个语义一个入口，不留双路）。新增 `test_macro_metadata_fused_impl_split` 锁「注销双表」这条不变量。**教训**：多表设计里，**增删必须成对**——融合类改动每次都要问「还有哪张表没同步」。

#### B4 · 元数据融合的入口守卫不对称（中 · **未修**，挂账 §3.7 U1/U2/U3）

**症状**（2026-10-05 独立探针实测，非推演）：`register_macro` 会拒绝与原语同名（`'宏名 X 与原语冲突'`），但 `register_function` **不检查宏名**：

```
register_function('beta', lambda x,y,d: x, 'relation', data_args=2, param_pool=[20])
→ FUNC_REGISTRY['beta'].is_macro == False   （已覆盖为原语）
→ MACROS 仍有 beta 的模板                    （模板未被清）
```

即：**注册表说"原语"、宏表说"宏"，两容器口径相反**，且无任何报错。这与 astv2 P2-N4「索引与注册表脱节」同源，是 B3（注销幽灵条目）的**镜像**（B3 是删一侧留一侧，本次是加一侧覆盖另一侧）。

同批实测到的两条同族问题：
- `register_macro` 默认 `category='macro'`，不在 `VALID_FUNC_CATEGORIES`（9 个搜索分类）内 ⇒ 用户自注册宏落进非法分类键，消费端 `weights[spec.category]` 会 miss（v2 默认是合法的 `'math'`）。
- `unregister_macro` 之后 `FUNC_CATEGORIES['macro']` 留 `[]` 空键 ⇒ 键集与合法分类集漂移。

**为何现在不修**：三处都只影响"用户自注册宏"这条冷路径（内置宏 `beta`/`ts_var` 的分类是合法的 `relation`/`volatility`），且修 U1 需要新增一条报错路径（属契约面变更）。**处置：挂账 §3.7 U1/U2/U3 + §6 U1.7**，与消费端迁移同批做，避免单独为冷路径开一次契约面变更。

**教训**：**双向表/双容器的增删改必须对称设防**。B3 修的是"删"，本次发现"改"也会漂移 —— 守卫应加在**所有写入口**上，而不是只补事故现场那一处。

#### B5 · 回归装配双实例：v3 套件 1 红（中 · **未修**，挂账 §6 U1.7）

**症状**：`7a1a35a` 提交信息写「验收：v3 38/38」，但从仓库根用 `python -m pytest utils/ast/v3/regression_test.py` 实测为 **37/38**，红项 `test_macro_metadata_fused_impl_split`。直接 `python utils/ast/v3/regression_test.py` 另有 3 个 `ImportError`。

**根因**（pdb 实测确认）：工作区根存在 `ft2/__init__.py`（5-30 入库）⇒ pytest 的 prepend 导入模式沿 `__init__.py` 一路上溯，把该文件加载为 **`ft2.utils.ast.v3.regression_test`**；而文件内的绝对导入是 `from utils.ast.v3 import ...` ⇒ **同一引擎被实例化两份、两张注册表**。用例中 `register_macro`（来自 `utils.ast.v3`）写入 A 实例的表，而 `_CATS`（`from .registry import` → 解析到 `ft2.utils.ast.v3.registry`）读的是 B 实例的表 ⇒ 断言失败。

**关键判定：引擎行为本身正确。** 同一断言在单进程独立复刻（`register_macro` + 顶层 `utils.ast.v3.registry`）全绿；三张表都正确更新、宏在 `SearchSpace` 六出口全可见。**这是测试装配缺陷，不是引擎缺陷** —— 但它使"38/38"这句话不可复现，属验收红线污染。

**处置**：把文件内 `from .registry / .compiler import` 统一改为**顶层绝对导入**（`compile_expr` / `FUNC_CATEGORIES` 均已在 `v3.__all__`）⇒ 单实例，38/38 可复现。改动仅限测试文件，不触引擎。挂账 §6 U1.7（须与 B4 同批做，避免连续两次动测试装配）。

**教训**：**验收数字必须写"可复现的运行方式"**。`python -m utils.ast.v3.regression_test`（直跑）与 `python -m pytest <file>`（包上下文）在本仓库会得到不同结果 —— 前者 3 个相对导入 ImportError，后者 1 个双实例失败。以后写"验收 N/N"须附命令。

#### B6 · 文档与代码脱节：parse 期展开的描述残留（低 · **已修** 2026-10-05 本次文档重构）

**症状**：`7a1a35a` 已把"展开时机"从 parse 挪到编译期，但本文档 §1.2 转变①、§2.2 依赖链图、§2.2b 文件表、§2.2b 流程图、§3 全章仍写"parse 期脱糖 / 树中无宏节点 / 展开产物复检"，且把 `MACROS` 误称为"派生视图"（实为模板存储 + 三处合法消费，见 §3.2 注）。

**处置**：§3 整章改写为设计规范（铁律 T1/T2/T3 + 反例 + 实测），§1.2 / §2.1 / §2.2 / §2.2b / §2.3 / §4 纪律 1 同步；新增 §1.4 铁律层、§3.7 挂账清单、§5.1 D11/D12。**教训**：改语义不动文档，文档会在下一次重构时把已推翻的设计"复活"成规范 —— 语义变更与文档同步应视为同一批交付。

#### 设计改动留档

| 日期 | 改动 | 位置 | 说明 |
|---|---|---|---|
| 2026-10-04 | **消费接口原子化（L0 出口层）** | `SearchSpace` 六出口 + `node_ops.py` 手术面 + `AstExpression` 手术 | 编译器/parse 本体一行未动；纯出口层重排。见 §1.2 转变④前置 |
| 2026-10-05 | **元数据融合 + 实现分流** | `FuncSpec` 增 `template`/`params`/`is_macro`；`register_macro` 内部转 `FuncSpec` | 由 B1 驱动；宏同表同推导。见 §1.2 转变④、§3.2 |
| 2026-10-05 | **宏模型定稿（层级灵活 + 对外不透明）** `7a1a35a` | `parse` 树内保留宏节点（`_expand_macros=False`）· `compiler::_build_call` 编译期展开 · `node_ops::walk_opaque_macros` · `signature::_expand_macro` | 用户定调「宏≈可派生原语」；实测深度 5→3、参数位 3→2、同签名保住。见 §1.2 转变⑤、§3.3 / §3.4 |
| 2026-10-05 | **文档重构（本批，只改文档）** | §1.4 铁律层新增 · §3 全章改写为规范 · §5.0 加 B4/B5/B6 · §5.1 加 D11/D12 · §6 加 U1.7 | 由 B6 驱动；未改任何引擎代码 |

### 5.1 v2→v3 行为差异总表（实测 2026-10-04，`7a1a35a` 后 2026-10-05 补 D11/D12）

| # | 差异 | v2 | v3 | 定性 |
|---|------|----|----|------|
| **D1** | **宏关键字实参** `beta(CLOSE, VOLUME, d=60)` | **ACCEPT**（P1-13 Python 签名绑定） | **ACCEPT**（`7a1a35a` 起按 `FuncSpec.params` 归位） | ✅ **已消解**（§5.2）：v2 历史写法零迁移，`grammar_spec_compact` 无需改动 |
| D2 | 非法窗口报错指向 `beta(CLOSE, VOLUME, 0)` | 报宏名 `'beta'` | 报宏名 `'beta'`（未展开即报错，展开式在编译期） | 语义等价，定位粒度不同 |
| D3 | 宏内省 API `is_macro` / `list_macros` / `macro_to_str` | 有 | `FUNC_REGISTRY` + `is_macro`（判定）／`MACROS` + `MacroTemplate`（清单与模板）；无 `macro_to_str` 等 v2 便捷函数 | 接口形态变化，消费方自查 |
| D4 | 错误族 | `DSLSecurityError` / `DSLSyntaxError` | 增 `DSLError` 基类 + `DSLParamError` / `ScopeError` | 消费端建议 `except DSLError` |
| D5 | `evaluate` 1D 的 inf 政策 | **保留 inf**（P2-28 现状） | **同样保留 inf**（`v3/compiler.py::evaluate` 明确同语义） | v3 忠实镜像，**P2-28 未被 v3 解决**，仍挂账 |
| D6 | 宏结构签名 | 宏调用以宏名参与结构（与手写展开式**不同键**） | `canonical_key` 按**展开式**算键（与手写展开式**同键**） | 特性：去重更干净（`7a1a35a` 显式补齐，否则树内保留宏会让该等价性回归） |
| D7 | 宏参数错误时机 | parse 期（P1-17 后） | parse 期（arity 按形参归位 + 字面量值域闸） | 一致 |
| **D8** | **AST 手术面** | 无公共面；消费端直取 `utils/ast/surgery.py` 的 **8 个私有名**（14 模块当契约用） | `v3/node_ops.py` 公共契约面（含 `walk_opaque_macros`）；**两处更强**：`param_sites` 按声明 `data_args` 判参数位（修 P2-10）、`replace` 内置 deepcopy + `fix_missing_locations`（修 P2-15） | 新旧并存：`surgery.py` 保留为旧消费端过渡件（随 U2 退役）；约 40 行 `simplify` 规则**有意不同同步维护** |
| **D9** | **造树原语位置** | `v2/spec.py` 定义 `make_var/make_const/make_call` | 迁至 `v3/registry.py`（声明层持有"怎么造"），**顶层导出路径不变** | 位置调整，非破坏性；`make_call` 内部改走 `SearchSpace.check_call` 过 arity 闸 |
| **D10** | **`AstExpression` 入口宽度** | 基类**不含**求值方法（由子类实现） | 直接带 `evaluate/evaluate_panel/evaluate_ranked` + 手术方法，且**接受裸子树节点**（造树产出可直接包成身份对象） | 消费端 `factor/v6`·`signals/v5` 的 `FactorExpression(AstExpression)` 可简化；回溯兼容（`from_tree` 仍在） |
| **D11** | **树形：宏在树中的存在性**（`7a1a35a` 起） | parse 后树中**无宏节点**（已展开） | parse 后树中**保留 `Call(宏名)`**；`get_functions` 会同时返回宏名与原语名；`ast.walk` 会看到宏节点 | **需消费端自查**：深度闸口径改为树内层数（T3）；做结构遍历必须用 `walk_opaque_macros`（T2）；`get_functions` 的结果不再恒为"原语集" |
| **D12** | **宏默认分类** | `register_macro` 默认 `category='math'`（合法搜索分类） | 默认 `category='macro'`，而 `VALID_FUNC_CATEGORIES` 无此键 | ⚠️ 未收口（§3.7 U2）：用户自注册宏落进非法分类键，消费端按 `weights[spec.category]` 取权重会 miss |

### 5.2 ~~待拍板：宏关键字实参~~（**已消解 2026-10-05 `7a1a35a`**）

> **结论：走方案 A，且是"顺带消除"**。宏 arity 闸从"按位置展开绑定"改为"按 `FuncSpec.params` 归位"（`compiler::_build_call`），kw 写法 `beta(CLOSE, VOLUME, d=60)` 因此**合法且与位置实参逐位等价** —— 与 v2（P1-13 Python 签名绑定）一致，`grammar_spec_compact` 的 `kw=val` 宣传不再是空头。
>
> 本条从待拍板移入 §5.1 D1，回归以 `test_macro_arity_and_kw_rejected_at_parse` 的**正向断言**锁定（"kw 与位置实参应等价"），防将来被当成回归改回去。
>
> 历史两案留档：
> - **A（对齐 v2）· 已采纳**：kw 按形参名映射回位置；v2 历史写法零迁移。
> - **B（维持拒绝）· 未采纳**：需在语法出口标注"宏仅位置实参"，等于收窄语法面，与"宏 ≡ 原语"原则冲突。

### 5.3 文档过期点

- [x] `AGENTS.md` 技能路由表指向 `utils/ast/v2/functions.py`（该文件已随 `b5ba369` 删除）—— **2026-10-04 已修**：DSL 行改指 `utils/ast/AI.md` + `v3/__init__.py`，另加一行「原语声明数据 / numba 内核 → `utils/ast/core/`」；快速导入改 v3；新增「AST 引擎双轨状态」表（v2 冻结 / v3 即将转主线）与「§7 声明解读权归引擎」（SearchSpace 六出口对照表 + rng 顺序红线）。措辞保留「即将」——消费端尚未切换。
- [x] `utils/ast/AI.md` 缺 v3 章节 —— **2026-10-04 已补**「v3 手术面」节，并给 `surgery.py` 补定性（旧消费端过渡件）。
- [x] 本文件 §2.2 文件图 / §2.3 代码量未含 `node_ops.py` —— **2026-10-04 已补**。
- [x] **全文行号引用腐化**（`registry.py L152-217` / `spec.py L115` / `compiler.py L342` / `v3/registry.py L132-145`）—— **已去腐化**：改为符号引用（`函数名::` 或模块名 + 函数名）。行号是这类文档的头号腐化源，改动代码即失效。
- [x] **写死数字失真** —— 环境版本（numba 0.67.0→**0.66.0**、numpy 2.5.2→**2.4.6**）、原语数（89→**88**）、回归数（25/25→**35/35**）、契约面名字数（约 40→**47**）已按实测订正，并注明「以代码为准，现查不手写」。

---

## 6. 升级方案（U0→U3）

### U0 已落地（2026-10-04，`a8c1925` + `b5ba369`）

- [x] core 资产层抽取：v2/functions.py 删除，内核唯一源 = core（字节级同源验证）
- [x] adapters.py 并入 functions.py（同日追加，模块十二「组合型原语」；解析退化为 `.functions` 单源，core 收敛为两文件；v2 44/44 + v3 25/25 双回归绿）
- [x] [实验] ts_var 原语→宏（同日追加，v3 先行）：core 声明 89→88 + `TS_VAR_MACRO`；v2 冻结层保留 lambda 原语形态作 parity 对照（`_MACRO_EXPRS` 增 2 表达式锁定位级一致）；签名合并 `ts_var(...) ≡ ts_std(...)**2`，volatility 池腾出冗余名额。判定判据：body 纯组合即宏位，原语位只留给独立算法/外部绑定（logret/reg_* 因独立语义或 regression 未注册而保留原语位）
- [x] v3 引擎全量：parse 契约闸 / 闭包编译 / cs 提升 / SearchSpace / 签名（U0 落地时为"parse 脱糖"，展开时机后于 `7a1a35a` 改为编译期，见 §3.3）
- [x] parity 红线：25/25（`python -m utils.ast.v3.regression_test`）—— *此处为 U0 落地时的历史值，U1.5-0 后扩至 **35/35**，元数据融合后 **36/36**，parity 组本身未变*
- [x] 顶层契约面：消费端一律 `from utils.ast.v3 import ...`，子模块属内部实现
- [x] **宏元数据融合进统一注册表（2026-10-05，`5289fda`）**：由 §5.0 B1 驱动。`FuncSpec` 增 `template`/`params`/`is_macro`，宏同表同推导（T1）；`MACROS` 定位见 §3.2 注。**附带修 B2（回归锁错行为）/ B3（注销幽灵条目）**。验收 v3 36/36 · v2 44/44 · search 8/8
- [x] **宏模型定稿：层级灵活 + 对外不透明（2026-10-05，`7a1a35a`）**：由用户定调「宏 ≈ 可派生原语」驱动。树内保留宏节点（T3）+ 编译期展开 + `walk_opaque_macros`（T2）+ `canonical_key` 按展开式算键。实测：深度 5→3、`param_sites` 3→2 位、8 组 v2↔v3 parity 逐位一致。**附带消解 D1（宏 kw）**。⚠️ 其"验收 38/38"因 §5.0 B5（测试装配双实例）不可复现，实测 37/38

### U1 契约面收口

- [x] 宏 kw：走**方案 A**（`7a1a35a` 顺带完成，按 `FuncSpec.params` 归位，kw 与位置实参逐位等价）—— §5.2 已消解
- [x] 语法出口与实现自洽：`grammar_spec_compact` 宣传的 `kw=val` 对宏已如实成立
- [x] `AGENTS.md` 过期引用修正（§5.3）—— **2026-10-04 已修**（另附 `utils/ast/AI.md` v3 章节）
- [ ] 验收：回归维持绿；**v3 需回到 38/38**（依赖 U1.7 修 §5.0 B5 的测试装配）

### U1.5 消费接口原子化（三层原子模型 · 提案 · U1.5a 先行，U1.5b 并入 U2 批次）

> **性质**：纯出口层重排，落在"契约面之上自由演进"区域——编译器 / parse / registry 本体一行不动（Registry 对象化除外，单列批次），core 不动，parity 契约面不受影响。

**判据**（原子化的验收尺）：每个消费角色只认识**一个入口**；v3 内部重构不破坏消费端；测试可注入替身。

**模型**：三层，铁律是**每层只能由下一层组合而成**——

```
L0 内核原子   parse / compile / eval / signature / sample / validate / make_* / register
              纯能力，词汇表禁止出现任何消费方角色（backtest/search/factor…）
L1 组合子     CompiledExpr、SearchKit —— 只用 L0 组装的库存便利品，非"唯一接口"
L2 角色门面   回测门面、搜索注入、LLM 语法出口 —— 只用 L1 组装
```

**"脱离现有消费约束"的准确含义**：不是无视现存消费方（signals/v5、factor/v6 是主线，必须继续零适配层直连），而是 **L0 的设计词汇表里不出现任何消费方角色**——原子按引擎本征语义命名（树进树出、数据进数组出、签名进指纹出）。现存消费方迁移到 L1/L2；未来消费形态从 L0 自由拼装自己的 L1/L2。

**现状缺口**（接口层残影）：顶层 `__all__` 平铺 **47 名**（实测 `len(v3.__all__)`，U1.5-0 后由 40 增至 47 —— 增的 7 个即手术面 `walk/depth/expr_str/same/sites/param_sites/replace/simplify` 中的 8 个去掉未导出项后的净增），四类消费角色各自拼装——signals/factor 拿散装动词自行编排；gp/mcts 四个能力四个来源（SearchSpace + FuncSpec 布局 + make_* + canonical_key）；constraints 穿透 registry 内部。解读口径已收敛（SearchSpace），消费动作仍散装。

**L0 原子盘点**（七成已就位）：

| 原子 | v3 现状 | 纯化动作 |
|---|---|---|
| parse | `parse_expression` | 已纯（AST 进出 + 错误族） |
| compile / eval | `compile_expr` / 闭包链 | 已纯 |
| signature | `canonical_key` / `subtree_keys` | 已纯（零内部依赖） |
| sample / validate | `SearchSpace` 方法 | 已对象化 |
| make_* | `make_var` / `make_const` / `make_call` | 已纯（U1.5-0 迁至 registry，导出路径不变） |
| **surgery** | **`v3/node_ops.py`**（U1.5-0 新增，**本次补入清单**） | 已纯：`sites`/`param_sites`/`replace`/`simplify`/`walk`/`depth`/`expr_str`/`same` —— 取代 `surgery.py` 私有名被 14 模块当契约用的局面 |
| register | **三张模块级全局表**（FUNC_REGISTRY / MACROS / _VAR_REGISTRY） | **唯一待重构件** → `Registry` 对象 + `DEFAULT` 实例保兼容；注册收敛为**一个原子** `add_callable(name, 载荷=内核|组合|宏)`，共享命名/分类/描述权威校验 |

**Registry 对象化的实证收益**（含金量最高的 L0 动作）：回归测试 `register/unregister` 全靠 try/finally 兜底（单例全局态的伤口实证）；GP 实验性自定义原语会全局污染；多池并行 / 可复现快照无从谈起。对象化后三者白拿。

**L1 库存组合**（按需加，防投机）：

- **`CompiledExpr` = `v3.compile(expr)`**（AstExpression 原地升格，非新类）：构造即 parse→契约闸→**编译期展开**→闭包编译一次；`.eval_panel` / `.evaluate` / `.signature` / `.variables` 等惰性派生 + 缓存；`__eq__/__hash__` 走 canonical_key
- **`SearchKit` = `v3.SearchKit(scope_spec)`**：`.sample` / `.validate` / `.signature` / `.subtrees` / 造树器 / **`.catalog()`**（统一目录：name / kind=primitive|macro / params / slots / pool / category / description——宏与原语一本账，消费方零双路径，顺带消灭 constraints 穿透 registry 缺口）；注入式交付，与 utils/search 契约层（EvaluatorSpec / SearchEngine Protocol）同构

**「宏 ≡ 原语」在接口层的落实**：求值与约束层已结构等同（展开即同树，25/25 parity）。接口层三处不对称的处置——①注册面：Registry 统一原子（载荷区分内核/组合/宏，校验共享）；②目录面：`kit.catalog()` 一本账；③溯源面：CompiledExpr 编译后宏身份消失是签名去重的**特性**，溯源以 `.expr_str` 源串为准，明示为性质而非缺陷。搜索侧角色差（池成员 vs 展开期种子）是引擎用法不是函数特性，`catalog.kind` 标注供知情。

**唯二保留的散装面**：`register_*`（扩展作者）+ `grammar_spec_compact`（LLM）。

**四条红线**（防原子化变质）：

1. 每层只能由下一层组合；L0 命名禁止消费方角色词汇
2. 原子就是 v3 顶层出口本身（`from utils.ast.v3 import SearchKit`）——禁止包成第二封装层（零封装原则）
3. 版本边界不动：消费端一律经 `utils.ast.v3` 顶层 import
4. 编译器 / parse / core 本体不动（Registry 对象化单列，见批次）

**防投机纪律**：新增 L0 原子必须有 ≥1 个具体消费场景立项后才准加，不为想象中的未来预置抽象。

**迁移表**：

| 消费方 | 现状 | 目标 | 批次 |
|---|---|---|---|
| signals/v5 · factor/v6 | 散装动词编排 | 持有 `CompiledExpr`（L1） | U1.5a（AstExpression 升格，向后兼容，独立可回退） |
| utils/gp.v51 | 自拼采样+闸+签名 | 注入 `SearchKit`（L1） | U1.5b（与 U2 同批，避免改两遍） |
| utils/mcts.v2 | 自拼动作表+闸 | 注入 `SearchKit` | U1.5b |
| constraints.py | 穿透 registry | kit.validate / SearchSpace 公共方法 | U1.5b |
| utils/llm | grammar 字符串 | 不动 | — |
| v3 内部 + 测试 | 三张全局表 | `Registry` 对象 + DEFAULT 兼容实例 | U2 之后独立批次（触碰全部内部引用面，需独立回归） |

**拍板项**：

- [ ] CompiledExpr 先行（U1.5a）是否批准——**2026-10-04 用户选择「先做出口层，暂不做组合子」**，故未实施，仍待批
- [ ] SearchKit 注入改造（U1.5b）是否与 U2 同批执行
- [ ] Registry 对象化是否立项（U2 后独立批次；不立项则维持全局表 + try/finally 纪律）
- [x] **手术面（`node_ops`）升为 L0 原子** —— 2026-10-04 已实施并追认（见 U1.5-0）；理由：P2-20 实锤（8 个私有名 × 14 模块被当契约用），不建公共面则每轮消费端迁移都要重踩一遍

**验收**：回归维持绿（**现状 v3 37/38 · v2 44/44 · search 8/8**；v3 红项为测试装配缺陷 §5.0 B5，非引擎问题，U1.7 修）；四类消费角色各自 import 面收敛为 ≤1 个原子入口；gp/mcts 单测可用替身 kit 注入；（若 Registry 立项）测试无 try/finally 注册清理、实验池隔离可演示。

#### U1.5-0 已实施（2026-10-04）：出口层原子化，**未触及 L1**

用户在「不急迁移 gp v51 / mcts v2（两引擎后续还要大改）」的前提下批准先做引擎侧出口层。**实施范围与原提案的偏差需记录在案**：

| 原提案（L1 组合子） | 本次实际 | 判定 |
|---|---|---|
| `CompiledExpr` = AstExpression 原地升格（惰性派生 + 缓存 + `__eq__/__hash__`） | **未做**（仅给 AstExpression 加了手术方法与裸子树接收） | U1.5a 未批准，保留待办 |
| `SearchKit(scope_spec)` 注入 | **未做** | U1.5b，随 U2 同批 |
| Registry 对象化 | **未做** | 仍按原计划 U2 后独立批次 |
| L0 `sample` 原子（提案只写「已对象化」，无方法清单） | `SearchSpace` 六出口：`sample_call` / `build_call` / `resample_slot` / `sample_function` / `siblings` + 既有 `sample_params` | **本次核心交付** |
| L0 `make_*`（提案已纯，未指明模块） | 从 `spec.py` **迁至 `registry.py`**（声明层持有「怎么造」），顶层导出路径不变 | 位置调整 |

**方案外新增（P2-20 的替代解，须并入 L0 原子盘点）**：`v3/node_ops.py` 手术面。
提案的 L0 原子清单（parse / compile / eval / signature / sample / validate / make_\* / register）**不含手术面**，而实测显示消费端 8 个 surgery 私有名被 14 个模块当契约用（`astv2升级.md` P2-20）。本轮以 v3 公共契约面取代，**不修改 `surgery.py`**（旧消费端仍在用，随 U2 迁移一并退役）：

- 两处刻意强于旧实现：**`param_sites` 按声明 `data_args` 判参数位**（修 P2-10：float 标量位不再裸奔）、**`replace` 内置 deepcopy + `fix_missing_locations`**（修 P2-15：不再污染来源树 / 编译失败）。
- 约 40 行 `simplify` 规则与 `surgery._simplify_ast` **有意并存**，不做同步维护。
- 开发中实测并修掉一处真 bug：`simplify` 初版 `for child: _rewrite(child)` 丢弃递归返回值，子树化简结果从未回填父节点 field（`(x*1)+0` 化简不掉），已由 `test_simplify_keeps_semantics` 锁住。

**新增红线（写进 AGENTS.md §7）**：`sample_call` 的 rng 消耗顺序（`data_vars`不耗rng → 数据子树 → 标量槽）与旧 `gp/v51/tree_gen.py:_build_call_args` 逐行一致，是未来迁移做到「同 seed 逐位复现」的前提 —— **改它等同破坏复现性，属破坏性变更**。

**回归**：25/25 → **35/35**（新增 H 组 10 项，含 P2-10 / P2-15 针对性断言与一条消费面端到端闭环模板）。parity 组原样保留，故「求值逐位一致」这条主线未受影响。

### U1.6 种子来源层：宏 → 搜索种子（**已落地 · 路线 C**，2026-10-05）

> **本节前提已于 2026-10-05 变更**：当时「宏不在 `FUNC_REGISTRY`」是**刻意分离**的设计选择（见下），该选择已在同日被**元数据融合（§5.0 B1 / §1.2 转变④）取代** —— 宏现在同表，`SearchSpace.sample_params('beta')` 不再抛 `ScopeError`。下方「定性澄清」保留为**决策留痕**，其「宏进 SearchSpace 结构上自相矛盾」这一判断**已被证明不成立**：宏以「元数据同源 + 实现分流」入表，既不引入运行期宏路径，也不损失 parse 期展开的正确性。
>
> **教训**：当时「宏刻意不进 SearchSpace」的判断，是从「脱糖后树中无宏节点」这一个事实推出的**过度外推**——它没区分「宏**要不要**被采样」与「宏**怎么**求值」两件事。§5.0 B1 就是这个过度外推的代价。**声明可见性**与**实现形态**本就是可以解耦的两层。

> **背景**（2026-10-05，用户提出前）：用户拟把宏函数作为搜索引擎的种子来源。实测确认引擎侧已具备的与缺口的：
>
> | 已具备（实测） | 缺口 |
> |---|---|
> | 展开后树中无宏节点，与手写等价式逐位一致 | 宏参数采样**无引擎出口**（`SearchSpace.sample_params('beta')` → `ScopeError`：宏在 `MACROS` 表不在 `FUNC_REGISTRY`，系刻意分离） |
> | 展开产物过原语闸，`space.check` 干净通过 | 种子有效性**无体检**（实测 T=50 < 窗口 60 → 有效值 0%，全在预热期） |
> | 宏种子与手写等价式**同 canonical_key**（去重合并，防重复预算） | 种子注入的正确位置是**字符串/树入口 parse 时**（手拼含宏 AST 会被判越界——正确行为） |
>
> **定性澄清**：以上均非设计缺陷。宏进 `SearchSpace` 在结构上自相矛盾（脱糖后树中无宏节点，变异时按宏名找槽位无的放矢；要么宏带运行期路径=v2 病根，要么做 NP 级逆折叠）。缺的只是**消费侧种子便利层**。

**候选方案对比**（补齐「宏 → 种子」链路）：

| 方案 | 改动位置 | 触碰契约面 | L0 纪律 | 成本 | 判定 |
|------|---------|-----------|--------|------|------|
| A：`v3/registry.py` 加 `macro_seed(name, rng, n, vars_)` | v3 L0 | 否 | **✗** —— "seed" 是搜索角色词汇，违反 U1.5 红线 1「L0 命名禁止消费方角色」；`vars_` 需启发式推断数据位（宏模板无 data_args） | ~15 行 | ✗ 弃 |
| **A′：`MacroTemplate.expand(bindings) -> ast.Expression`** | v3 L0 | 否 | **✓** —— 树进树出、无角色词汇（`make_*` 家族的宏对应物）；形参**全量绑定**无启发式；复用 parse 期同款 deepcopy+替换（`parse._substitute` 逻辑） | ~20 行 | **⏸ 缓议**（2026-10-05：C 实测不依赖它；唯一独有价值 = 数据位绑已有 AST 子树，暂无实证需求；独立可加不锁死） |
| B：core 声明加 `data_args`/`seed_vars` 字段 | core | **是**（双版 parity 重跑） | ✓ | 大 | ✗ 宏定位是「轻量语法糖」，加声明字段变重；绑定语义由调用方知晓即可 |
| **C：消费侧 `SeedFactory`**（采样 + expand + 体检 + 拼串入池） | utils/search 或 gp/mcts 升级时 | 否 | ✓ —— 种子策略本属 L2 角色门面 | 中 | **✓ 消费侧推荐**（随 U2 同批，正好赶两引擎大改） |

**路线定夺（2026-10-05 用户拍板）：C 一步到位，A′ 缓议**。关键事实：**C 不依赖 A′** ——
SeedFactory 走字符串拼装 + parse 路径（`f"beta(CLOSE, VOLUME, {d})"`），树内保留宏节点、编译期展开天然兜底；
嵌套也能拼（`beta(cs_rank(CLOSE), VOLUME, 60)` 是合法 DSL）。A′ 的唯一独有价值是「数据位绑
**已有 AST 子树**」（省 unparse→拼串→parse 往返），当前无实证需求（GP/MCTS 种子入口本来就是
字符串），且 `expand` 独立可加、不影响 C 的任何 API —— 砍掉不锁死。附带收益：v3 契约面保持
47 名不膨胀，引擎零改动。

```
C 设计（utils/search/seeds.py，~50 行，零引擎依赖）:
  MacroSeedFactory(bindings, macros)     # macros 注入（鸭子类型：.params/.param_pool）
    · bindings: [(宏名, (数据位变量名...)), ...]   # x→CLOSE / y→VOLUME 是使用者的语义决策，
                                                    #  引擎与模板都不知道，故由使用方声明
    .sample(rng, n=1) -> list[str]       # 宏 × param_pool 组合展开为字符串，按 canonical_key 去重
                                         #   pool 两形态对齐 FuncSpec 语义：标量池 (20,60) /
                                         #   多标量位元组池 ((5,20),(10,60)) 按位组合
  体检闸：**降级，不单独立项**（2026-10-05 修正）
    · 价值随种子规模线性增长；< 100 个种子时全 NaN 个体被评估管线自然淘汰
      （fitness=-999），浪费可忽略 —— 符合「防投机纪律：无 ≥1 个具体消费场景不预置抽象」
    · 种子规模上百再补，落点=消费端评估管线前置过滤（eval_panel + isfinite 尾部有效率），
      ~5 行；触发条件写明：单批种子 > 100 或宏池出现恒 NaN 成员
```

**已实测的可行性证据**（2026-10-05，临时脚本跑通后清理）：
- `expand` 产物与 `parse_expression('beta(CLOSE, VOLUME, 20)')` 表达式相同、求值**逐位一致**；
- 数据位绑子树（`cs_rank(CLOSE)` 绑入 x 位）成功 → 种子可嵌套复合结构；
- 体检必要性实证：T=50、窗口 60 → 有效值 **0%**；T=250 同数据形态 → **100%**（教训：体检第一关是「max 窗口 vs 样本长度」，不是数据分布）。

**拍板项（2026-10-05 更新）**：
- [x] **路线定夺：C 一步到位，A′ 缓议** —— 用户拍板；理由：C 不依赖 A′（字符串拼装 + 树内保留宏节点、编译期展开兜底），A′ 唯一独有价值（数据位绑已有 AST 子树）暂无实证需求且独立可加
- [x] **C 已实施（2026-10-05，用户批准落点）** —— `utils/search/seeds.py`（146 行，零引擎依赖）：`MacroBinding`（宏名 + 数据位绑定，大写规范化）+ `MacroSeedFactory`（构造期物化 + 保序去重 + pool 两形态校验 + `sample/origins`）；契约层入口 `utils.search` 重导出两名；测试 4 项（生成契约 / 构造期校验 ×6 / **子进程红线检查** / v3 MACROS 端到端 parse+求值）全绿，v3 35/35 不动
- [ ] **体检闸触发条件**：单批种子 > 100 或宏池出现恒 NaN 成员时，在消费端评估管线补前置过滤（~5 行）—— 现阶段不做（防投机纪律）

### U1.7 宏模型收口（**提案 · 未实施** · 2026-10-05 文档重构产出）

> **性质**：把 §3.7 的挂账项与 §5.0 B4/B5 一次性收口。全部改动**不触求值链**（`compiler` 的展开逻辑与 `core` 一行不动）⇒ **parity 契约面零风险**，可独立成批。
> **为何现在做**：这批缺陷都出自"统一表"这一次融合（入口守卫、分类口径、容器一致性、验收装配），**与 U2 消费端迁移同批做最省**——迁移时消费端第一次真实使用 `register_macro`/`MACROS`，守卫与口径若还没定，错误用法会立刻扩散。

| # | 项 | 动作 | 触碰面 | 风险 |
|---|---|---|---|---|
| 1 | **B5 测试装配双实例** | `v3/regression_test.py` 内 `from .registry` / `from .compiler` 改为顶层绝对导入（`FUNC_CATEGORIES` / `compile_expr` 均在 `__all__`）⇒ 单实例 | 仅测试文件 | 零；目标 **38/38 可复现** |
| 2 | **U1 入口守卫对称** | `register_function` 加 `name in MACROS` → 报错并指向 `register_macro` | `registry.register_function`（契约面新增一条报错路径） | 低：仅影响"用宏名注册原语"这条错误用法 |
| 3 | **U2 宏默认分类** | `register_macro` 默认 `category` `'macro'` → `'math'`（对齐 v2 与 `VALID_FUNC_CATEGORIES`） | `registry.register_macro` 签名默认值 | 低：仅影响未显式给 category 的自注册宏 |
| 4 | **U3 空分类键** | `_remove_spec` 回收空分类列表 | `registry._remove_spec` | 零（`SearchSpace` 从不读空键） |
| 5 | **U4 双容器不变式** | 新增测试：`MACROS[n]` 与 `FUNC_REGISTRY[n]` 的 `params`/`param_pool`/`category`/`description` 逐项相等；template 对象同一 | 仅测试 | 零 |
| 6 | **U5 宏 domain** | 宏 `domain` 由硬编码 `'panel'` 改 `'col'`（宏展开后必为列域语义） | `registry.register_macro` 构造 | 零：`domain` 目前无人消费，纯口径纠正 |

**验收**：v3 **38/38**（含新增不变式用例）· v2 44/44 · search 8/8 · parity 组 8 组逐位一致不变。
**拍板项**：
- [ ] 是否批准本批（用户定："先阶段提交"⇒ 本批可独立成批）
- [ ] 第 2 项属契约面新增报错路径（AGENTS.md 兼容性闸：失败形态是**明确报错**而非静默算错 ⇒ 合规）
- [ ] 第 3 项是否改默认值（破坏性：若有代码已依赖 `'macro'` 键做权重分组，需同步迁移 —— 实测当前仅测试用例用过该键）

### U2 消费端切换（v3 转主线）

**清单**（当前 import v2 顶层的主线消费方，grep 实测）：

| 模块 | 文件 | 迁移量 |
|------|------|--------|
| signals/v5 | expression.py, registry.py | import 改一行（门面签名一致） |
| factor/v6 | expression.py | 同上（factor/v5 冻结不动） |
| utils/gp/v51 | config / evaluator / tree_gen / scope_adapter / operators | import 改行 + `spec_param_layout`→`FuncSpec` 布局对账 + 造树器对账（见迁移表） |
| utils/mcts/v2 | engine.py, actions.py | import 改行 + 动作表切 `SearchSpace` |
| utils/llm | prompts.py, engine.py | import 改行 + 语法出口文本核对 |
| utils/ast 外层 | constraints.py, surgery.py | 按 v3 契约面对账（constraints 属搜索契约，随 SearchSpace 对接） |

**分批纪律**：每批切换 → 跑该模块回归 + v3 parity 套件 → 绿了再下一批。v2 未删前任意时点可回退（import 改回 v2 顶层即可，无数据迁移）。

### U2 迁移表（v2 `__all__` 29 名 → v3）

| 类别 | 名单 |
|------|------|
| 同名直迁 | `eval_panel` `evaluate` `normalize_data_keys` `AstExpression` `parse_expression` `register_function` `register_variable` `unregister_function` `unregister_variable` `FUNC_REGISTRY` `FUNC_CATEGORIES` `is_valid_variable` `grammar_spec_compact` `DSLSyntaxError` `DSLSecurityError` `make_var` `make_const` |
| 改名 | `ast_depth`→`tree_depth`；`ast_node_count`→`tree_node_count`；`VALID_VAR_PREFIXES`（常量）→`valid_var_prefixes`（函数） |
| v2 独有（消费方对账） | `walk_nodes` `make_compare` `make_boolop` `make_unaryop` `make_ifexp` `register` `SAFE_CONSTANTS` `spec_param_layout` —— v3 对应物分别是 `get_functions`/`make_call`/`FuncSpec`+`SearchSpace` 等，**逐个消费点核对后再切** |
| v3 新增 | `get_variables` `get_functions` `canonical_key` `subtree_keys` `compile_expr` `cross_sectional_rank` `register_macro` `unregister_macro` `MACROS` `FuncSpec` `ParamRule` `VarSpec` `MacroTemplate` `SearchSpace` `get_var_category` `valid_var_prefixes` `make_call` `DSLError` `DSLParamError` `ScopeError` |

### U3 硬删 v2（v3 稳定运行一个验证周期后）

**前置：冻结层处置（拍板项）**。以下冻结/归档层仍在 import v2（grep 实测），直接删 v2 会在**导入期**炸掉它们：

| 冻结层 | 文件 |
|--------|------|
| factor/v5 | expression.py |
| utils/gp/v5 | engine.py, tree_gen.py, config.py |
| utils/gp/v6 | engine.py, tree_gen.py, config.py |
| utils/mcts/v1 | engine.py, actions.py |

处置三选一：**(a)** 机械迁 v3（门面签名一致，仅改 import；冻结层是否容忍依赖切换需拍板）；**(b)** v2 改"归档不下架"（移出可导入路径，冻结层随迁）；**(c)** 冻结层先退役再删 v2。

- [ ] 冻结层按拍板处置
- [ ] 删除 `utils/ast/v2/` 整目录 + 注释留痕 + 本表升级为唯一迁移指引（不留运行时别名）
- [ ] `descriptions.py` 处置：v2 删除后其"fallback 表"使命终结，随目录删除（`granger_f` 死文本条目一并消失）
- [ ] `utils/ast/AI.md` 重写为 core + v3 双层说明；`AGENTS.md` 路由表更新
- [ ] 全库 grep `utils.ast.v2` 应仅剩历史文档命中，**代码命中清零**
- [ ] （可选）core/functions.py 拆分：私有内核（`_core` 系列 + 内部工具，约半数篇幅）→ `kernels.py`，注册面留 functions.py。**切线是私有/公共，不是 numba/非 numba**——注册面三种形态混居（纯 Python 包装→numba 内核 / 纯 numpy-talib 直实现 / 组合原语），按 numba 拆会把对外原语散落两个文件。动作纯机械；趁 U3 重写 parity 锚点陈述时一并做，成本最低。不做也可接受（体量 ~2.5k 行，已有 `_core` 后缀 + 模块分段 + 头注释九族导航兜底可读性）

### 验收标准（全程有效）

1. parity 位级一致（改 core 必跑双版回归；只动 v3 自由面跑 v3 套件）
2. 主线模块（signals/v5、factor/v6、gp/v51、mcts/v2）全量回归绿
3. 失败形态：所有约束违规必须 parse/注册期明确报错，禁止静默算错

---

## 7. 风险登记

| 风险 | 等级 | 缓解 |
|------|------|------|
| 校验镜像漂移（纪律 2 的负债） | 中 | parity 套件 + "v2 规则变更同批带 v3"规矩；长期可选上收 core |
| v3-only 声明侵蚀 core 唯一源 | 中 | 纪律 3 写入评审清单 |
| **双手术面并存漂移**（`v3/node_ops.py` 与 `utils/ast/surgery.py` 各一份 `simplify`/`replace`/`collect_replaceable`） | 中 | **有意为之**（v3 不背过渡层依赖）；缓解=纪律「只改 v3 侧、surgery 冻结不修」，surgery 随 U2 消费端迁移整体退役；若 U2 延期过久，**两边的简化规则会分叉**，届时的判定是「以 v3 为准，surgery 保持最后已知状态」 |
| **`sample_call` rng 顺序被后人"优化"** | 中 | 已写进 `AGENTS.md` §7 红线 + 本档 U1.5-0；改它等同破坏同 seed 复现，须视为破坏性变更并在本文档记痕 |
| kw 历史写法迁移炸点 | 低 | 明确报错非静默；U1 拍板后迁移表给改写样例 |
| **宏元数据双表残留**（`MACROS` 与 `FUNC_REGISTRY` 字段重叠、无联动；`register_function` 不拦宏名可致口径相反） | 中 | 已修 `unregister_macro` 双表同清 + `unregister_function` 拒宏（§5.0 B3）；**残留**双容器字段重叠与入口守卫不对称（§5.0 B4 / §3.7 U1、U4）⇒ 挂账 U1.7；判定依据一律用 `FUNC_REGISTRY` + `is_macro`；`MACROS` 合法消费点仅三处（§3.2 注） |
| **T2 不透明屏蔽内部结构**（外部无法对宏体做 CSE / 拆分 / 改写；宏体自身复杂度对搜索不可见） | 中 | **有意接受**：宏体语义靠"参数绑一起动"保护，外部整块操作正是设计意图；若将来需"展开后优化"，走 §3.4 的唯一透明口 `canonical_key` 口径扩展，而不是给 `walk` 开洞 |
| **T3 深度语义与 v2 不同**（树内层数 vs 展开后层数） ⇒ 历史深度上限标定失效 | 低 | 只会**放宽**（更多表达式通过），不会拒掉原本合法的表达式；迁移表写明（D11/U7），迁 GP 时重标一次深度闸 |
| **宏默认分类 `'macro'` 不在合法分类集** ⇒ 消费端 `weights[spec.category]` 取权重 miss | 低 | 内置宏分类合法（`relation`/`volatility`）；仅自注册宏受影响 ⇒ U1.7 第 3 项改默认值为 `'math'` |
| **验收数字被测试装配污染**（B5：根目录 `ft2/__init__.py` ⇒ pytest 双实例，"38/38" 不可复现） | 中 | U1.7 第 1 项修复；此后写"验收 N/N"必须附**可复现命令**（`python -m pytest <file>` 与直跑结果不同） |
| **`build_call` 对宏的数据位语义未定**（不指定 `data_vars` 时从变量池采 ⇒ 可能 `beta(CLOSE,CLOSE)` 恒退化） | 中 | 用户定调：**不给宏发明原语没有的规则**，继承原语「从变量池采」；退化是采样层通病（`ts_corr(CLOSE,CLOSE,10)` 同理），**挂账**，待 GP 迁移时统一处理 |
| numba 首次 JIT（core 缓存路径与旧 v2 不同，首次调用重编译一次） | 低 | 已实测确认仅首调受影响，热态一致 |
| P2-28 镜像保留（`evaluate` 1D 保留 inf） | 低 | 非新增问题；挂账在《astv2升级.md》，v3 不扩大 |

---

## 附：本文件与其他文档的关系

- 《astv2升级.md》：v2 问题册与升级路线（**继续有效**，其中 §0.5 根因分析是 v3 的立项依据；v3 落地后其 Phase 2+ 待办需按本文 U1-U3 重新归位）
- `utils/ast/AI.md`：API 速查（**已补 v3 手术面章节 + surgery 定性 · 2026-10-04**；整体仍以 v2 为主，U3 时重写为 core + v3 双层说明）
- `AGENTS.md`：主线路由（**已补 AST 双轨状态表 + §7 声明解读权归引擎 · 2026-10-04**；措辞「v3 即将转入主线」，转正时机待消费端切换完成后改）
- `utils/ast/v2/审核报告.md`：v2 冻结前审核记录（历史存档）

### 本文档的维护纪律（2026-10-05 重构时确立）

1. **§1.4 是规范层，§3 是展开层，其余是事实层。** 改设计先改 §1.4/§3；只更新事实（行数、回归数、实测）时不动规范层。
2. **语义变更与文档同步视为同一批交付**（B6 教训）：改了展开时机/树形/分类口径，必须同批更新 §1.2 转变表 + §2.2 流程 + §3 + §5.1 差异表，否则文档会在下一轮重构里把已推翻的设计"复活"成规范。
3. **数字必须标实测日期与运行命令**（B5 教训）：`python -m pytest <file>` 与 `python <file>.py` 在本仓库结果不同（根目录 `ft2/__init__.py` ⇒ 双实例）。写"N/N"须附命令。
4. **只写符号引用，不写行号**（既有纪律，行号是头号腐化源）。
5. **不写死随代码变动的计数**（原语数、契约面名字数等）⇒ 注明"以代码为准，现查不手写"。
