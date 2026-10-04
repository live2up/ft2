# utils/ast v3 — 架构与升级方案

> **文档性质**：v3 架构说明 + v2→v3 升级路线。与《astv2升级.md》（v2 问题册，权威版本）、《gp升级方案.md》并列。
> **生成日期**：2026-10-04。环境快照：CPython 3.14.7 / numba 0.67.0 / numpy 2.5.2。
> **当前状态**：v3 已落地（回归 **25/25**，v2↔v3 parity **位级一致**）；v2 冻结可用；宏关键字实参分叉**待拍板**（§5.2）。
> **实施依据**：v3 按《astv2升级.md》§0.5 架构结论实施——v2 的五条同类缺陷（P1-2/P1-15/P1-16/P1-17/P2-30）同一根因：**同一份 FunctionSpec 被 9 个解读点各自翻译，声明交得出、行为交不出**。v3 的出口不是逐条修，而是换架构：解读口径收敛为 `SearchSpace` 单一出口。

---

## 1. 定位与设计原则

### 1.1 一句话定位

**引擎可换代，原语不换代**：数值语义资产沉淀在 `utils/ast/core`（版本中立），引擎（v2/v3）只是资产的消费方式。v3 是 core 的第二代消费引擎。

### 1.2 三转变（相对 v2）

| # | 转变 | v2 现状 | v3 做法 |
|---|------|---------|---------|
| ① | **宏降维** | 宏注册期编译为可调用，常驻 `FUNC_REGISTRY` 与原语共表，求值期与原语同路径（方案C） | `MacroTemplate` = 参数化 AST 模板，**parse 期一次性脱糖**为普通子树；求值链**无宏路径**；宏套宏注册期禁止 |
| ② | **编译化** | 每列一次 AST 递归解释 | 每表达式**编译一次闭包链，N 列共享** |
| ③ | **声明出口** | 声明被 9 个解读点各自翻译（gp v5/v6/v51、mcts v1/v2 跨代逐字复制） | `SearchSpace` = GP 采样器 / MCTS 动作表 / 验证闸的**单一来源**，引擎不再自行解读声明 |

（第四转变「消费接口原子化」已立项为 U1.5 提案，见 §6——纯出口层重排，编译器本体不动。）

### 1.3 边界原则：资产与策略分离

- **契约面（必须一致）**：同一表达式 → **位级同结果**。载体 = core 的内核代码 + 声明数据 + 宏 body/参数声明。
- **自由面（各自演进）**：契约面之上的 parse / 编译 / 校验实现 / 语法出口 / 搜索空间组织。
- 判据：改的是"结果从哪来"→ 必须动 core、双版对账；改的是"怎么算得更快更安全"→ v3 随便动，parity 红线兜底。

---

## 2. 三层架构

### 2.1 分层总览

```
消费层    signals/v5 · factor/v6 · utils/gp/v51 · utils/mcts/v2 · utils/llm · utils/search
              │  import（当前指向 v2 顶层契约面，U2 阶段切换）
引擎层    utils/ast/v2（冻结维护）      utils/ast/v3（主线，独立优化）
              │                              │
              └──────── 求值位级 parity（25/25 回归守门）────────┘
              │                              │
资产层    utils/ast/core —— 零引擎依赖，单向消费
          functions.py（numba 内核逐字节同冻结 v2 + 组合型原语段）
          declarations.py（89 原语声明 + 63 变量前缀 + beta 宏 + 分类表，纯数据）
```

### 2.2 v3 文件图与数据流

| 文件 | 职责 |
|------|------|
| `errors.py` | 错误族单一基类 `DSLError`：DSLSyntaxError / DSLSecurityError / DSLParamError / ScopeError（`except DSLError` 一网打尽） |
| `parse.py` | 安全 parse → **宏脱糖**（`_MacroExpander`，deepcopy 模板 + 形参替换）→ 契约闸（arity + 字面量值域，`_check_call_contract`） |
| `registry.py` | frozen 声明（FuncSpec/VarSpec）+ `MACROS` 模板表 + `scalar_slots_of`/`validate_scalar`（镜像 v2 同名语义）+ `SearchSpace` |
| `compiler.py` | 闭包编译 + cs_* 提升（镜像 v2 resolver 语义）；门面 `eval_panel`/`evaluate` 签名与 v2 一致 |
| `signature.py` | `canonical_key` / `subtree_keys`（结构签名，作用于**展开后的纯原语树**） |
| `spec.py` | `AstExpression` 门面对象 + `make_var/make_const/make_call` 造树器 + LLM 语法出口 |

```
表达式字符串
   │ parse_expression
   ▼
安全 parse ──► 宏脱糖（bottom-up，展开即 deepcopy+替换）──► 契约闸（arity/字面量值域）
   │  展开后树中无宏节点（test_macro_desugared_no_macro_node 锁定）
   ▼
闭包编译（一次）+ cs_* 提升为预计算面板变量
   │
   ▼
eval_panel：逐列复用闭包 → 终局 inf→NaN → ranked 剥外层 cs_rank
```

### 2.3 代码量（截至 2026-10-04，不含回归测试）

| 版本 | 文件 | 行数 |
|------|------|------|
| v2 | descriptions / dsl / registry / resolver / runtime / spec / \_\_init\_\_ | **3046** |
| v3 | errors / parse / registry / compiler / signature / spec / \_\_init\_\_ | **1330**（44%） |

精简主因：resolver 层整体删除（cs 语义并入 compiler 的提升变换）+ 宏运行期路径（编译器/形参改名防线）消失。

### 2.4 独立性红线

**v3 源码零 import v2**（内核唯一源 = core）；全库唯一同时驱动两版的是 `v3/regression_test.py`（parity 断言需要，测试不算依赖）。

---

## 3. 宏模型：从运行期融合到展开期融合

### 3.1 两代机制对比

| | v2 | v3 |
|---|----|----|
| 宏身份 | 编译后的**可调用**（`_compile_macro`，P1-13 装 Python 签名） | **AST 模板**（`MacroTemplate`，v3/registry.py L132-145） |
| 注册表 | 与原语**共表** `FUNC_REGISTRY`（`macro_body` 字段标记） | **独立** `MACROS` 表；`FUNC_REGISTRY` 纯原语 |
| 求值 | 宏调用与原语调用同一 `_eval_node`，运行期不可区分 | **运行期无宏**——parse 期脱糖为纯原语子树 |
| 防线 | 注册期编译器 + 形参改名 `_mp_` 前缀 + 死参数拦截（P1-13） | 宏套宏注册期拒绝 + 展开期 arity/关键字拦截 + 展开产物过原语闸（smuggling 结构上不可能） |
| 定位 | 二等运行期公民（能跑但要防） | **零成本语法糖 + 搜索种子**（展开完退场） |

### 3.2 对外等同效果：结构保证而非对账保证

宏调用展开后与手写等价表达式是**同一棵 AST**，求值/编译/签名/去重只见原语树：

- `beta(CLOSE, VOLUME, 60)` 与 `ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)` **同结构签名**——去重语境下天然算同一表达式（等同效果的直接推论，防伪去重漏洞）。
- `param_pool`（如 beta 的 `(20, 60)`）**仅是 SearchSpace 采样偏好，不是对外校验闸**——`beta(x, y, 5)` 合法，v2/v3 行为一致。

### 3.3 等同性实测证据（2026-10-04）

| 验证 | 结果 |
|------|------|
| `test_parity_macro_beta`（3 表达式 × ranked/plain） | v2↔v3 **位级一致** |
| `test_parity_macro_beta` 增补（ts_var 转宏对照 ×2） | v2 lambda 原语 vs v3 宏脱糖 **位级一致** |
| `test_native_macro_seed_expansion_and_parity` | 自注册宏 `mom_ratio` vs 手写展开式**逐位一致** |
| `test_macro_desugared_no_macro_node` | 展开后树中零宏节点残留 |
| 回归套件整体 | **25/25 passed**（`python -m utils.ast.v3.regression_test`） |

---

## 4. 与 v2 的一致性契约（三条纪律）

契约面 = "同一表达式 → 位级同结果"。守住它靠三条纪律：

1. **一致的是语义，不是实现。** 宏 body/参数声明在 core 共享（已做到）；宏的调用语法契约（收不收 kw）属引擎自由度——但行使自由必须**同步改自己的语法出口**。反例即现存问题：v3 `spec.py` L115 统一宣传 `func(arg1, arg2, kw=val)`，但宏 parse 期拒绝 kw（§5.2）。
2. **校验镜像 = 手工同步负债，挂账看管。** v3 `scalar_slots_of`/`validate_scalar`（registry.py L152-217）镜像 v2 `_build_call_rules`/`_validate_scalar_param`，同步机制 = parity 测试。**规矩：v2 侧校验规则再变（如 P1-17 类），必须同批带 v3 跑双回归。** 若镜像逻辑长到难维护，再把"声明→标量槽规则"推导上收 core（现在 50 行，不值得提前抽象）。
3. **新原语/宏一律先进 core。** 禁止在 v3/registry 里直接注册新原语——那会让 core 不再是完整声明源，"两版一致"范围缩水且 parity 测不到。哪天出现 v3 需要、v2 给不了的原语，那是 v2 该退役的信号，不是分叉的理由。

**终点**：v3 验证成熟 → 硬删 v2（注释留痕 + 迁移表，不留别名）→ core 资产长存。收敛方向 = 一个引擎 + 一份资产。

---

## 5. 已知差异与待决事项

### 5.1 v2→v3 行为差异总表（实测 2026-10-04）

| # | 差异 | v2 | v3 | 定性 |
|---|------|----|----|------|
| D1 | **宏关键字实参** `beta(CLOSE, VOLUME, d=60)` | **ACCEPT**（P1-13 Python 签名绑定） | **REJECT**（parse 期，"模板按位置展开"） | 待拍板（§5.2） |
| D2 | 非法窗口报错指向 `beta(CLOSE, VOLUME, 0)` | 报宏名 `'beta'` | 报展开后原语名 `'ts_cov'` | 语义等价，定位粒度不同 |
| D3 | 宏内省 API `is_macro` / `list_macros` / `macro_to_str` | 有 | 无（直接查 `MACROS` dict，`MacroTemplate` 自带元数据） | 接口形态变化，消费方自查 |
| D4 | 错误族 | `DSLSecurityError` / `DSLSyntaxError` | 增 `DSLError` 基类 + `DSLParamError` / `ScopeError` | 消费端建议 `except DSLError` |
| D5 | `evaluate` 1D 的 inf 政策 | **保留 inf**（P2-28 现状） | **同样保留 inf**（compiler.py L342 明确同语义） | v3 忠实镜像，**P2-28 未被 v3 解决**，仍挂账 |
| D6 | 宏结构签名 | 宏调用以宏名参与结构 | 展开后以原语组合参与（与手写展开式同签名） | 特性：去重更干净 |
| D7 | 宏参数错误时机 | parse 期（P1-17 后） | parse 期（展开器 + 展开后契约闸） | 一致 |

### 5.2 待拍板：宏关键字实参（阻塞 U1）

> **判据更新（2026-10-04）**：「宏 ≡ 原语」原则确立（宏的特性应等同原语函数）——原语收 kw 而宏拒绝 kw 即接口自相矛盾，**本档倾向方案 A**。最终确认后本条移出待拍板。

| 方案 | 内容 | 代价 | 后果 |
|------|------|------|------|
| **A（对齐 v2）** | `_MacroExpander` 把 kw 按形参名映射回位置（`d=60` → `args[2]`），约 10 行；翻掉 `test_macro_arity_and_kw_rejected_at_parse` 的 kw 断言 | 小 | v2 历史写法零迁移；语法出口 L115 不用动，自洽 |
| **B（维持拒绝）** | 代码不动；`spec.py` 语法出口对宏标注"仅位置实参"；迁移表记录此差异 | 更小 | LLM/手写历史表达式中的 `beta(..., d=60)` 在 v3 明确报错（非静默） |

两案都消除"语法出口宣传 kw、宏却拒绝"的内部矛盾；差别只在**兼容旧写法**还是**收窄语法面**。

### 5.3 文档过期点（现存，顺手修）

- `AGENTS.md` 技能路由表仍指向 `utils/ast/v2/functions.py`——该文件已随 `b5ba369` 删除，应改为 `utils/ast/core` + 对应版本引擎。

---

## 6. 升级方案（U0→U3）

### U0 已落地（2026-10-04，`a8c1925` + `b5ba369`）

- [x] core 资产层抽取：v2/functions.py 删除，内核唯一源 = core（字节级同源验证）
- [x] adapters.py 并入 functions.py（同日追加，模块十二「组合型原语」；解析退化为 `.functions` 单源，core 收敛为两文件；v2 44/44 + v3 25/25 双回归绿）
- [x] [实验] ts_var 原语→宏（同日追加，v3 先行）：core 声明 89→88 + `TS_VAR_MACRO`；v2 冻结层保留 lambda 原语形态作 parity 对照（`_MACRO_EXPRS` 增 2 表达式锁定位级一致）；签名合并 `ts_var(...) ≡ ts_std(...)**2`，volatility 池腾出冗余名额。判定判据：body 纯组合即宏位，原语位只留给独立算法/外部绑定（logret/reg_* 因独立语义或 regression 未注册而保留原语位）
- [x] v3 引擎全量：parse 脱糖 / 契约闸 / 闭包编译 / cs 提升 / SearchSpace / 签名
- [x] parity 红线：25/25（`python -m utils.ast.v3.regression_test`）
- [x] 顶层契约面：消费端一律 `from utils.ast.v3 import ...`，子模块属内部实现

### U1 契约面收口（前置：§5.2 拍板）

- [ ] 宏 kw：按拍板结果实施方案 A 或 B
- [ ] 语法出口与实现自洽（L115 与宏 kw 行为一致）
- [ ] `AGENTS.md` 过期引用修正（§5.3）
- [ ] 验收：回归 25/25 维持；kw 若走方案 A，补"kw 与位置实参等价"位级断言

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

**现状缺口**（接口层残影）：顶层 `__all__` 平铺约 40 名，四类消费角色各自拼装——signals/factor 拿散装动词自行编排；gp/mcts 四个能力四个来源（SearchSpace + FuncSpec 布局 + make_* + canonical_key）；constraints 穿透 registry 内部。解读口径已收敛（SearchSpace），消费动作仍散装。

**L0 原子盘点**（七成已就位）：

| 原子 | v3 现状 | 纯化动作 |
|---|---|---|
| parse | `parse_expression` | 已纯（AST 进出 + 错误族） |
| compile / eval | `compile_expr` / 闭包链 | 已纯 |
| signature | `canonical_key` / `subtree_keys` | 已纯（零内部依赖） |
| sample / validate | `SearchSpace` 方法 | 已对象化 |
| make_* | `make_var` / `make_const` / `make_call` | 已纯 |
| register | **三张模块级全局表**（FUNC_REGISTRY / MACROS / _VAR_REGISTRY） | **唯一待重构件** → `Registry` 对象 + `DEFAULT` 实例保兼容；注册收敛为**一个原子** `add_callable(name, 载荷=内核|组合|宏)`，共享命名/分类/描述权威校验 |

**Registry 对象化的实证收益**（含金量最高的 L0 动作）：回归测试 `register/unregister` 全靠 try/finally 兜底（单例全局态的伤口实证）；GP 实验性自定义原语会全局污染；多池并行 / 可复现快照无从谈起。对象化后三者白拿。

**L1 库存组合**（按需加，防投机）：

- **`CompiledExpr` = `v3.compile(expr)`**（AstExpression 原地升格，非新类）：构造即 parse→脱糖→契约闸→闭包编译一次；`.eval_panel` / `.evaluate` / `.signature` / `.variables` 等惰性派生 + 缓存；`__eq__/__hash__` 走 canonical_key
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

- [ ] CompiledExpr 先行（U1.5a）是否批准——向后兼容、独立可回退、不动引擎
- [ ] SearchKit 注入改造（U1.5b）是否与 U2 同批执行
- [ ] Registry 对象化是否立项（U2 后独立批次；不立项则维持全局表 + try/finally 纪律）

**验收**：回归 25/25 维持；四类消费角色各自 import 面收敛为 ≤1 个原子入口；gp/mcts 单测可用替身 kit 注入；（若 Registry 立项）测试无 try/finally 注册清理、实验池隔离可演示。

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
| kw 历史写法迁移炸点 | 低 | 明确报错非静默；U1 拍板后迁移表给改写样例 |
| numba 首次 JIT（core 缓存路径与旧 v2 不同，首次调用重编译一次） | 低 | 已实测确认仅首调受影响，热态一致 |
| P2-28 镜像保留（`evaluate` 1D 保留 inf） | 低 | 非新增问题；挂账在《astv2升级.md》，v3 不扩大 |

---

## 附：本文件与其他文档的关系

- 《astv2升级.md》：v2 问题册与升级路线（**继续有效**，其中 §0.5 根因分析是 v3 的立项依据；v3 落地后其 Phase 2+ 待办需按本文 U1-U3 重新归位）
- `utils/ast/AI.md`：API 速查（当前仍以 v2 为主，U3 重写）
- `utils/ast/v2/审核报告.md`：v2 冻结前审核记录（历史存档）
