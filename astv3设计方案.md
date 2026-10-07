# ast v3 设计方案（待拍板 · 2026-10-05）

> **文档性质**：提案，**未动一行代码**。每条决策给「现状实测 → 问题 → 方案 → 备选 → 影响 → 拍板项」，逐条勾选后再实施。
> **与既有文档的关系**：《astv3架构和升级方案.md》记录**已落地事实 + 升级路线**（含 `7a1a35a` 宏模型定稿）；本文是**下一轮重构的待决方案**。
> **前置结论（已达成）**：范围 = **只做内核**（原语 + 宏 + 转译）；消费接口标准化以便适配未来搜索算法；**签名 / 去重 / 采样策略 / 搜索预算不进核心**。参数系统（int/float 收紧、arity 口径）**不在本轮**，留阶段 2 单独讨论。
> **体例**：数字均为实测（探针脚本见 `tmp/`）；随代码变动的计数注明"以代码为准"。

---

## 0. 读法

```
§1 核心职责边界（做什么 / 不做什么）    ← 先确认边界，后面所有决策都依赖它
§2 现状核验（实测基线 + 7 个缺口）      ← 事实，不含判断
§3 决策 D1~D7（每条可独立拍板）         ← 本文主体
§4 表结构草图 / §5 契约面名单             ← D1/D2/D6 的具体形状
§6 阶段划分与验收 / §7 迁移表            ← 怎么落地
§8 风险与红线
§9 待拍板清单（逐条勾选）                ← 只看这一节也能拍
```

---

## 1. 核心的职责边界

| 核心**做** | 核心**不做**（外移消费侧） |
|---|---|
| 声明管理（原语 + 宏统一表，唯一真相） | 签名 / 去重口径 |
| 校验（失败必须**明确报错**，禁止静默算错） | 采样策略（rng / 权重 / 深度分配） |
| 转译（已校验树 → 可执行闭包 → 求值） | 变异 / 交叉 / 修复算子 |
| **事实查询**（供消费端 DIY 签名、采样、预算） | 搜索预算（`max_depth` 等策略量） |
| 结构编辑原语（无策略的树操作） | LLM 语法出口编排、种子策略、实验编排 |

**判据**：一件事该不该进核心，看它**是否服务于"同一表达式 → 同一结果"**。是 ⇒ 核心；否 ⇒ 消费侧。
签名 / 采样 / 预算都服务于"**找到什么表达式**"，不是"这个表达式算出什么" ⇒ 外移。

---

## 2. 现状核验（实测基线）

| 项 | 实测值 |
|---|---|
| 注册表规模 | `FUNC_REGISTRY` **90 条** = 原语 88 + 宏 2（`beta` / `ts_var`） |
| 变量前缀 | 63 条 |
| 表数量 | **4 张**（CALLABLES / 分类索引 / MACROS / 变量表） |
| 消费面 | `v3.__all__` **47 名**（v2 为 29 名） |
| 契约错误族 | 4 类（`DSLSyntaxError` / `DSLSecurityError` / `DSLParamError` / `ScopeError`） |
| 回归 | v2 44/44 · search 8/8 · v3 37/38（红项 = 测试装配，见 §8 R3） |
| arity 一致性 | 默认可搜空间 89 条中，**32 条声明 arity ≠ 签名 arity** |

### 七个管理缺口

| # | 缺口 | 实测证据 | 后果 |
|---|---|---|---|
| **G1** | 表多 + 派生索引 | 4 张表 | 索引与主表脱节成 bug 温床：已发生 2 次（注销留幽灵、注册覆盖致两容器口径相反）；注销后分类索引留空键 |
| **G2** | 宏双份存储 | `MACROS[n].template` 与 `CALLABLES[n].template` 同一对象，但 `params` / `param_pool` / `category` / `description` **各存一份** | 字段重叠无联动，无不变式 |
| **G3** | 启动对账不完整 | 已拦：实现缺失（`KeyError`）、宏体语法（注册期解析）<br>未拦：**arity 与签名必填参数一致性**、category 合法性、`register_function` 撞宏名 | 少传槽位**静默用 Python 默认值**；`'macro'` 落进非法分类键 |
| **G4** | `domain` 两处推导 | 原语按 `name.startswith('cs_')`；宏**硬编码 `'panel'`**（实测 `beta.domain='panel'`，而 beta 展开后是列域） | 口径矛盾，且该字段无人消费 |
| **G5** | 全局单例 | 模块级表；回归靠 `try/finally`、实验原语全局污染、多池并行不可 | 已被既有文档标为"唯一待重构件" |
| **G6** | 事实与策略混装 | `SearchSpace` 91 行里 `arity`/`siblings`/`violations` 是事实，`sample_*`/`build_call` 是策略 | 核心被迫"知道搜索"；契约面 47 名平铺 |
| **G7** | 宏准入闸半数靠人 | 形参拼写、形参全部出现在宏体、category 合法 —— 可自动检查但未做 | 宏体写错要等求值期才发现 |

---

## 3. 决策 D1~D7

### D1 · 单表真相：原语与宏同表，索引改派生

**方案**

```
CALLABLES : dict[str, CallableSpec]     ← 唯一真相（frozen dataclass）
VARIABLES : dict[str, VarSpec]           ← 变量白名单（语义不同，独立表）
by_category(cat) -> tuple[str, ...]      ← 实时派生函数，不是存储表
list_macros() -> tuple[str, ...]         ← 实时派生函数
```

**为什么索引不存储**：存储索引必然与主表脱节 —— G1 的两个已发生缺陷（B3 注销留幽灵、B4 注册覆盖）**都是"派生事实被物化成第二份存储"造成的**。n = 90，派生成本 O(n) 可忽略，换来整类 bug 结构上消失。

**兼容**：`MACROS` / `FUNC_CATEGORIES` 改为**派生视图对象**（只读 `Mapping` / 序列），使 `utils/search/seeds.py`（注入 `MACROS` 读 `.params` / `.param_pool`）与 `spec.py::grammar_spec_compact`（列宏清单）**零改动**。

**备选**：① 保留分类索引表（快，但保留脱节面）② 单表 + 缓存索引（缓存需失效逻辑，复杂度更高）

**影响**：消费端无感（视图兼容）；内部消除 2 张表的同步义务。

**拍板项**
- [ ] D1-a 分类索引改派生（推荐）
- [ ] D1-b `MACROS` / `FUNC_CATEGORIES` 以兼容视图保留（推荐）／硬删除并改 3 个消费点

---

### D2 · 宏不再双份存储

**方案**：宏就是 `CALLABLES[name]`（`kind='macro'` + `impl=None` + `template=AST` + `params`）。删除 `MacroTemplate` 运行时类（构造期中间对象或直接构造 `CallableSpec`）。注册时**只写一处** —— G2 结构性消失。

**配套不变式**（测试锁定，见 §6 验收 A4）
- 宏条目：`impl is None and template is not None and len(params) > 0`
- 原语条目：`impl is not None and template is None`

**影响**：`register_macro` 内部转 `CallableSpec` 的逻辑不变（v3 已如此），只是不再落第二张表。

**拍板项**
- [ ] D2 删除 `MacroTemplate` 运行时类（推荐）／保留为构造期 DTO

---

### D3 · 启动期 fail-fast 对账（四项）

| # | 检查 | 现状 | 处置 |
|---|---|---|---|
| A1 | 实现可解析（声明 `func` → callable） | ✅ 已有（抛 `KeyError`） | 改抛 `DSLError` 统一异常族 |
| A2 | **声明必填参数数 ≤ 实现签名必填参数数** | ❌ 无 | 新增。产出「不一致清单」= **32 条**（见右） |
| A3 | `category ∈ VALID_FUNC_CATEGORIES` | ❌ 无 | 新增。宏默认 `'macro'` 当前不合法 |
| A4 | 宏：形参为小写标识符 + **每个形参都在宏体出现** + 宏体只含已注册原语 + 拼写与形参一致 | 部分（套宏已有） | 新增前两项 |

**A2 的不一致清单（实测节选，89 条中 32 条）**

```
adx         声明 4 (period)      签名 (3,4)   ⇒ adx(CLOSE,HIGH,LOW) 可过闸，落默认 period
bb_width    声明 2 (period)      签名 (1,2)   ⇒ bb_width(CLOSE) 可过闸，落默认 period
cs_quantile 声明 1               签名 (1,3)   ⇒ q 未声明 ⇒ 0 槽 ⇒ 该槽完全不校验
cs_winsorize 声明 2 (std)       签名 (1,2)
...（共 32 条）
```

**这条为什么重要**：它不是"报错方式不同"，而是**少传槽位会被静默补默认值** —— 与项目纪律「失败形态必须明确报错，禁止静默算错」直接冲突。

**本轮只暴露、不改行为**：A2 先做成**启动期一致性检查 + 显式清单**（异常类型可配 `error` / `warn`），"是否改为纯声明推导 arity"留阶段 2 与参数讨论一起拍板（见 §9 P2）。

**拍板项**
- [ ] D3-a A2 落地为「启动即报」还是「启动即告警 + 清单」（推荐 warn 起步，阶段 2 决定是否升级为 error）
- [ ] D3-b A3 失败形态：`DSLError`（推荐）
- [ ] D3-c A4 全部四项进注册期（推荐）

---

### D4 · 删除 `domain` 字段，改事实判定

**现状**：原语 `domain` 由 `name.startswith('cs_')` 推导；宏在 `register_macro` 里**硬编码 `'panel'`**（实测 `beta.domain='panel'`，而 beta 展开后是列域语义）。该字段目前**无任何消费方**。

**方案**：删字段。若求值需要区分"列域 / 面板域"，用事实判定函数 `is_cross_sectional(spec)`（依据：声明里显式字段，或分类 ∈ `cross_section`）—— 一处推导，宏不再硬编码。

**备选**：① 保留字段但改为显式声明（每条声明写 `panel=True/False`）② 保留硬编码不动（不建议，已知矛盾）

**影响**：零消费方改动。

**拍板项**
- [ ] D4-a 删字段 + `is_cross_sectional(spec)` 事实判定（推荐）
- [ ] D4-b 保留字段但改为显式声明

---

### D5 · `Registry` 对象化（模块级表 → 实例）

**现状**：模块级全局表。三个具体痛点（均为实测/已论证）：
1. 回归测试注册/注销全靠 `try/finally`（单例态的伤口）；
2. GP 实验性自定义原语**全局污染**（跑完一个实验，后续实验基线变了）；
3. 多池并行 / 可复现快照**无从谈起**。

**方案**

```
class Registry:
    CALLABLES: dict[str, CallableSpec]
    VARIABLES: dict[str, VarSpec]
    # 派生：by_category / list_macros / catalog
    def register(...) / unregister(...) ...
DEFAULT = Registry()        ← 兼容层：模块级名字全部转发到 DEFAULT
```

- 消费端与 v3 内部代码**零改动**（`DEFAULT` 转发）。
- 测试可 `Registry()` 起独立实例，无需清理。
- D1/D2 收口后注册面已是单一入口，对象化是"顺水推舟"（不新增概念）。

**成本**：v3 内部所有 `FUNC_REGISTRY` / `MACROS` / `_VAR_REGISTRY` 引用点改为 `DEFAULT.xxx`（约 30~40 处，含 `node_ops` / `compiler` / `parse` / `signature` 的函数内 import）。

**备选**：① 只做 D1/D2，保持全局表 + 强制"注册必须配对清理"纪律 ② 完整对象化

**拍板项**
- [ ] D5-a 阶段 1 做（推荐：与 D1/D2 同批，注册面刚收干净）
- [ ] D5-b 推迟到阶段 3（若想压阶段 1 风险）
- [ ] D5-c 不做，接受全局表 + try/finally 纪律

---

### D6 · 契约面收窄：核心只给"事实 + 转译"，采样与签名外移

**现状**：`v3.__all__` 47 名平铺；`SearchSpace` 91 行混合"事实"（`arity` / `siblings` / `violations`）与"策略"（`sample_*` / `build_call` / `resample_slot`）。

**拆分原则**：**事实留核心，策略出核心**。

| 核心保留（事实 / 转译） | 外移到 `utils/search`（策略） |
|---|---|
| `parse_expression` / `evaluate` / `eval_panel` / `AstExpression` | `SearchSpace` 整类（6 个 `sample_*` / `build_call` / `resample_slot` / `siblings`） |
| `arity` / `slots` / `slot_domain` / `catalog`（新） | 签名与去重：`canonical_key` / `subtree_keys` |
| `check` / `check_call`（新，事实闸） | 变异 / 交叉 / 修复算子策略 |
| 树事实与编辑：`walk` / `walk_opaque_macros` / `expr_str` / `same` / `depth` / `sites` / `param_sites` / `replace` / `simplify` | 搜索预算（`max_depth` 等策略量） |
| 造树：`make_var` / `make_const` / `make_call` | 种子策略（`MacroSeedFactory` 已在 `utils/search`） |

**注意**：`siblings`（同元数函数）是**纯声明推导 = 事实**，建议**留在核心**（改名 `same_arity_functions(name)` 更明确）；只有"用 rng 抽一个"才是策略。

**核心承诺三件事**（写进文档与 docstring）：
1. 同一表达式**求值逐位一致**（parity 红线）
2. 树形 / 变量 / 原语 / 槽域**事实可查**
3. 宏展开**确定且唯一**（同一宏调用 → 唯一展开式）

**核心不再承诺**：签名等价、去重口径、深度预算、采样分布。
消费端要"宏 ≡ 手写展开式"的去重等价，就用事实（`same` / `expr_str` / 展开后求值一致）**自己构造** —— 这正是"消费接口标准化、适配未来搜索算法"的含义：GP 想去重、MCTS 想监控频繁子树，各建各的口径，引擎不偏袒。

**拍板项**
- [ ] D6-a 采纳拆分（签名 + 采样出核心），落点 `utils/search`（推荐）
- [ ] D6-b `siblings` 留核心并改名 `same_arity_functions`（推荐）
- [ ] D6-c 签名外移的落点：`utils/search` 还是新模块 `utils/canon`（待议）

---

### D7 · 宏准入闸自动化（把纪律从文档搬进注册期）

**现状**：宏的 9 条准入门（见 `utils/ast/AI.md`）只有 3 条在代码里（套宏拒绝、参数封闭间接、kw 处理）。

**本轮落地 4 条可自动检查**（进 `register_macro`）：

| # | 检查 | 失败形态 |
|---|---|---|
| B1 | 形参均为小写标识符 | `DSLError`（已有类似） |
| B2 | **每个形参都在宏体中被引用**（防死参数：GP 采出它而输出逐位不变） | `DSLError` + 指出未引用形参 |
| B3 | 宏体只含**已注册**原语（smuggling 结构上不可能） | `DSLError` |
| B4 | 宏体形参拼写与声明一致（`X` vs `x`） | `DSLError` |

**不在本轮落地**：数值等价验证（宏 vs 手写展开 `assert_allclose`）—— 属测试/脚本，不放注册期（会拖慢启动，且断言属 parity 范畴）。

**拍板项**
- [ ] D7-a 四条检查进注册期（推荐）
- [ ] D7-b 死参数（ B2）失败形态：直接报错（推荐）vs 告警

---

## 4. 表结构草图（D1/D2 的具体形状）

```python
@dataclass(frozen=True)
class CallableSpec:
    name: str
    kind: str                 # 'primitive' | 'macro'   ← 原语/宏同表
    category: str             # ∈ VALID_FUNC_CATEGORIES（阶段 2 讨论默认值口径）
    impl: Callable | None     # 原语=core 内核；宏=None
    template: ast.AST | None  # 宏=参数化 AST（形参名占位）；原语=None
    params: tuple[str, ...]   # 宏形参名（数据位在前，标量槽在后）
    data_args: int            # 数据位个数
    slots: tuple[Slot, ...]   # 标量槽（阶段 2 定类型；本轮形状不变）
    param_pool: tuple | None  # 采样偏好（不作为对外校验闸）
    data_vars: tuple[str,...] | None   # 固定数据位（如 adx(HIGH,LOW,CLOSE)）
    description: str
    # 派生性质（frozen dataclass 用 cached_property 或 plain @property）
    is_macro  -> kind == 'macro'
    n_args    -> data_args + len(slots)      # 阶段 2 再定是否作为 arity 唯一口径

@dataclass(frozen=True)
class VarSpec:
    name: str; category: str; is_prefix: bool; description: str

# 派生（函数，不是表）
def by_category(cat) -> tuple[str, ...]
def list_macros() -> tuple[str, ...]
def catalog() -> tuple[dict, ...]        # 供消费端 DIY 采样/签名/预算
```

**不变式（注册期保证 + 测试锁定）**
1. 宏：`impl is None and template is not None and params != ()`
2. 原语：`impl is not None and template is None`
3. `name` 在 `CALLABLES` 内唯一；一个语义一个名字（无别名）
4. `category ∈ VALID_FUNC_CATEGORIES`（D3-A3）
5. 声明必填参数数 ≤ 实现签名必填参数数（D3-A2）
6. 注销后派生视图与主表一致（**索引脱敏回归**：反复注册/注销 N 轮，断言 `by_category` / `list_macros` / `catalog` 与主表一致）

---

## 5. 契约面名单（D6 的具体名单）

**目标：47 名 → 26 名**，且每个名字都是"事实或转译"，无策略。

| 组 | 保留核心（26） | 说明 |
|---|---|---|
| 求值 | `parse_expression` `evaluate` `eval_panel` `AstExpression` | 与 v2 签名一致，消费端零适配 |
| 注册 | `register_function` `register_macro` `register_variable` `unregister_function` `unregister_macro` `unregister_variable` | 六个入口，一个语义一个 |
| 声明事实 | `catalog` `arity` `slots` `slot_domain` `same_arity_functions` `check` | **新增 4 个**（原 `SearchSpace` 的事实部分拆出） |
| 树事实 | `walk` `walk_opaque_macros` `expr_str` `same` `depth` `node_count` | 供消费端 DIY 签名 |
| 树编辑 | `sites` `param_sites` `replace` `simplify` | 无策略的树操作 |
| 造树 | `make_var` `make_const` `make_call` | 声明驱动的节点工厂 |
| 错误 | `DSLError` `DSLSyntaxError` `DSLSecurityError` `DSLParamError` `ScopeError` | 单基类族 |
| 兼容视图 | `MACROS` `FUNC_REGISTRY` | 派生只读视图（非真相） |

**移出核心（21 名 → 消费侧）**

| 移出名 | 新落点 | 理由 |
|---|---|---|
| `SearchSpace`（类） | `utils/search` | 采样策略 + 事实混合体 |
| `sample_call` `build_call` `sample_params` `resample_slot` `sample_function` | `utils/search` | rng 策略 |
| `canonical_key` `subtree_keys` | `utils/search`（或新模块 `utils/canon`） | 去重/监控策略，核心不再偏袒 |
| `compile_expr` | 核心（保留） | 转译能力本身 |
| `cross_sectional_rank` `normalize_data_keys` | 核心内部化（删除公开名） | 实现细节，契约面不该暴露 |

**关于"保留还是移出"的判据示例**：`siblings` 留核心（纯声明推导）；`sample_function` 出核心（权重策略）。
**移出后消费端怎么活**：`gp/v51` 迁到 `utils/search` 的 `SearchKit` 上（既有 U1.5b 计划不变，只是把 `SearchSpace` 换成 `utils/search` 内的采样器 + 核心 `catalog`/`slot_domain` 事实）。

---

## 6. 阶段划分与验收

### 阶段 1（核心原语与宏 · 本轮提案范围）

| 步骤 | 内容 | 触碰 parity? |
|---|---|---|
| 1.1 | D1 单表真相（分类索引 / `list_macros` 改派生） | 否 |
| 1.2 | D2 宏单份存储（删 `MacroTemplate` 运行时类 + 双份字段） | 否 |
| 1.3 | D4 删 `domain` + `is_cross_sectional` 事实判定 | 否 |
| 1.4 | D3 启动期四项对账（A1 异常族统一 / A2 warn 起步 / A3 / A4） | 否 |
| 1.5 | D7 宏准入闸四条 | 否 |
| 1.6 | **算法链复核**：88 原语 + 2 宏 的 注册 → 校验 → 闭包 → 求值 全链路 parity | 是（红线） |

**验收标准（阶段 1）**

| # | 验收项 | 判据 |
|---|---|---|
| A1 | parity 红线 | v2 ↔ v3 **逐位一致**（现有 8 组 + 宏 2 组；新增"原语全量抽查"抽样 20 条） |
| A2 | 启动对账 | 4 项全绿；A2 的 32 条不一致**出现在清单里**（warn 模式不阻断） |
| A3 | 契约面 | `len(v3.__all__)` 精确等于目标名单（守卫测试固化，增删皆红） |
| A4 | 宏不变式 | 宏/原语两条形态不变式 + `canonical_key(宏) == canonical_key(手写展开)`（消费端口径，核心只保证展开确定） |
| A5 | **索引脱敏回归** | 注册/注销交替 10 轮，断言派生视图与主表一致（D1 的核心不变式） |
| A6 | 回归套件 | v3 38/38（需先修 §8 R3 测试装配）、v2 44/44、search 8/8 |

### 阶段 2（参数系统 · 讨论后实施）

议题（**本轮不决定**）：槽类型显式化（int/float/enum）、`int` 槽拒 float、arity 是否纯声明推导（依赖 D3-A2 清单结论）、造树常量类型化（`make_const` 声明驱动）、兼容面体检与迁移表。
入口条件：D3-A2 的 32 条清单 + 现有因子字符串写法扫描结果。

### 阶段 3（消费面收窄与外移）

D5 `Registry` 对象化 · D6 采样/签名外移落地 · 消费端零适配迁移（`gp/v51` / `mcts/v2` / `factor/v6` / `signals/v5` / `utils/llm`）。

---

## 7. 迁移表

### 7.1 内部（v3 自己）

| 现状 | 阶段 1 后 | 阶段 3 后 |
|---|---|---|
| `FUNC_REGISTRY`（表） | 保留（唯一真相） | `DEFAULT.CALLABLES` |
| `FUNC_CATEGORIES`（表） | 删 → `by_category()` 派生 | 同 |
| `MACROS`（表） | 删 → 只读派生视图 | 同 |
| `MacroTemplate` | 删（构造期合并进 `CallableSpec`） | 同 |
| `FuncSpec.domain` | 删 → `is_cross_sectional()` | 同 |
| `FuncSpec.n_min/n_max`（取签名） | 本轮不动，阶段 2 决定 | 纯声明推导（若拍板） |
| `SearchSpace` | 本轮不动 | 迁 `utils/search` |
| 模块级表 | 本轮不动 | `Registry.DEFAULT` |

### 7.2 消费端（阶段 3 才动，先登记）

| 消费方 | v2 import 处数 | 阶段 3 目标 | 适配量 |
|---|---|---|---|
| `signals/v5` | 13 | 核心 `parse/eval/AstExpression`（签名一致） | import 改行 |
| `utils/gp/v51` | 11 | 核心 `catalog/slot_domain/same_arity_functions/make_*` + `utils/search` 采样器 | 动作表重接到 `utils/search` |
| `utils/mcts/v2` | 6 | 同 gp | 动作表重接 |
| `factor/v6` | 5 | 核心门面 | import 改行 |
| `utils/llm` | 3 | `grammar_spec_compact`（核心） | import 改行 |
| `utils/search` | 3（探针） | 新增采样/签名模块 | 承接外移能力 |

**零兼容承诺**：v2 仍冻结可用，迁移期靠"import 改回 v2"回退；不设适配层（AGENTS.md 零封装原则）。

---

## 8. 风险与红线

| # | 风险 | 等级 | 缓解 |
|---|---|---|---|
| R1 | 索引脱敏改造漏一处消费点（`MACROS` / `FUNC_CATEGORIES` 的 grep 面） | 中 | 阶段 1 验收 A3 契约面精确测试 + 启动时对账 D3 |
| R2 | D3-A2 的 32 条不一致在 warn 模式下被忽略，直到阶段 2 才处理 | 中 | 清单落进文档并在启动日志打印一次；阶段 2 入口条件绑定此清单 |
| R3 | **测试装配双实例**（根目录 `ft2/__init__.py` 使 pytest 以 `ft2.utils.ast.v3` 加载，绝对导入形成两套注册表）⇒ "38/38" 不可复现 | 中 | 阶段 1 顺带修：回归文件统一用顶层绝对导入（`compile_expr` / `FUNC_CATEGORIES` 均在契约面） |
| R4 | 删 `MacroTemplate` / `MACROS` 表时被外部脚本直取 | 低 | 全库 grep 已确认消费点仅 3 处（`seeds.py` / `spec.py` / 回归测试）；提供只读派生视图兜底 |
| R5 | 阶段 1 动了太多文件导致 review 困难、回归定位困难 | 低 | 每步独立 commit，每步跑 A1 parity；不合并提交 |
| R6 | 采样/签名外移后消费端"接口不够用" | 中 | 外移时提供 `utils/search` 的现成采样器实现（由 gp/v51 现有逻辑平移），不要求消费端从零写 |
| **红线** | parity 逐位一致 | — | 任何触碰求值链的改动必须跑 v2↔v3 逐位比对 |
| **红线** | 失败必须明确报错，禁止静默算错 | — | D3-A2 是这条红线的最大缺口来源（32 条静默默认） |
| **红线** | 一个语义一个名字，不留别名、不留双路 | — | D1/D2 全部服务于这条（消除双容器 = 消除"两个真相"） |

---

## 9. 待拍板清单（逐条勾选）

### 阶段 1 范围与形态

| # | 议题 | 选项 | 我的建议 |
|---|---|---|---|
| P1.1 | 阶段 1 做哪几项 | ① D1+D2+D3+D4+D7（推荐）② 再加 D5 ③ 再加 D6 | ①（不碰 Registry/契约面，风险最低，且把参数系统要改的对象先备好） |
| P1.2 | 分类索引 | ① 派生（推荐）② 保留存储表 | ① |
| P1.3 | `MACROS`/`FUNC_CATEGORIES` 兼容视图 | ① 保留只读视图（推荐）② 硬删改消费点 | ① |
| P1.4 | `MacroTemplate` | ① 删（推荐）② 留构造期 DTO | ① |
| P1.5 | D3-A2 失败形态 | ① warn + 清单（推荐）② 直接 error | ①（阶段 2 再升级为 error） |
| P1.6 | D4 `domain` | ① 删 + `is_cross_sectional`（推荐）② 改显式声明字段 | ① |
| P1.7 | D7 死参数（形参未引用） | ① error（推荐）② warn | ①（这类宏会被 GP 采出且输出逐位不变，是纯浪费） |
| P1.8 | 是否顺带修 §8 R3 测试装配 | ① 修（推荐，让 38/38 可复现）② 不修（挂账） | ① |

### 阶段 2（参数系统，本轮只登记议题）

| # | 议题 | 备注 |
|---|---|---|
| P2.1 | arity 是否纯声明推导 | 依赖 D3-A2 的 32 条清单结论；影响 `bb_width(CLOSE)` 等"省略尾参"写法从静默通过变明确报错 |
| P2.2 | 槽类型显式化（int / float / enum） | 需补 88 原语声明（建议脚本生成 + CI 校验，不手改） |
| P2.3 | `int` 槽是否拒 float | 实测 `ts_mean(CLOSE, 20.0)` / `2e1` 现通过；收紧会让 GP 造树（`make_const` 统一 float）被自家闸拒 ⇒ 必须与造树侧同步 |
| P2.4 | 宏默认 `category` 口径 | 现默认 `'macro'` 不在合法分类集；v2 是 `'math'` |

### 版本策略（需拍板）

| # | 议题 | 选项 | 我的建议 |
|---|---|---|---|
| P0 | 重构落在哪 | ① 原地改 v3（推荐）② 新建 v4 与 v3 并行 | ①：v3 未转主线、消费端零迁移 ⇒ 无外部兼容负担，原地改避免三轨并行 |

---

## 10. 决策补记（2026-10-05 讨论产出）

### 10.1 禁宏套宏 —— **确认保留**（用户拍板）

**决策**：宏**不得嵌套宏**（注册期拒绝），v3 保持此设计。

**理由（留档）**：
1. **宏是糖，不是语言**。宏的价值 = 把一坨组合折成 1 层 + 给外部一个可寻址的名字。允许套宏等于让糖自己长出语法层 ⇒ 深度、签名、变异、审计全部要多一套规则。
2. **可组合性已经够了**。需要"两个关系式组合"时，搜索侧直接在树上放**两个并列宏节点**即可，不需要语法嵌套。真正需要"折成一棵树且锁死参数耦合"的场景才是宏（如 `beta` 的 `Cov`/`Var` 同窗）—— 而那种场景恰恰**不希望**内部再可拆。
3. **展开口径唯一**。禁套宏保证"展开一次即到原语"，形参替换 `_substitute` 只有一个调用形态；允许套宏则 `compiler` / `signature` / 将来的第三处都要处理"模板里还有模板"，同源性立刻变脆。

**代价（知情接受）**：v2 能套宏（宏体经 `_eval_node` 直查注册表），v3 不能 —— 这是**能力取舍**，不是缺陷。回归 `test_macro_expansion_layers_are_consistent` 末段固化本决策。

### 10.2 宏展开的**三层同源纪律**（实施中新识别，最高优先级维护约束）

宏有三处"看得见展开结果"的位置，**必须共用同一份展开口径**（`parse._substitute` + `FuncSpec.template`）：

| 层 | 位置 | 语义 |
|---|---|---|
| ① 求值 | `compiler._build_call` | 展开后编译 ⇒ 运行期零宏节点 |
| ② 签名 | `signature._expand_macro` | 算键前展开 ⇒ 宏 ≡ 手写展开式（去重等价） |
| ③ 手术 | `node_ops.walk_opaque_macros` / `sites` / `param_sites` | 不透明 ⇒ 外部不见宏体内部 |

**为什么必须绑在一起**：这三处若各自实现展开，会出现"求值展开了、签名没展开"这类**静默不一致** —— 数值对、去重错、变异撕裂，且都不报错。

**防回归**：`test_macro_expansion_layers_are_consistent`（2026-10-05 新增）对 4 组宏调用**同时**断言 ① 逐位一致 ② 同 `canonical_key` ③ 不透明 + 减层。此前三条用例分别锁了各层，挡不住"只改一层"。

**将来若引入第四处展开**（例如 `simplify` 是否进宏体、导出器是否展开），**必须复用同一口径**并在上述用例中追加断言。

---


> 本节记录**实际做了什么**（含与提案的偏差与实施中新发现的问题）。决策条款本身保持原样，便于对照。

## 11. 实施记录（2026-10-05 阶段 1 已落地）

> 本节记录**实际做了什么**（含与提案的偏差与实施中新发现的问题）。决策条款本身保持原样，便于对照。

### 11.1 已实施：P1.1 ① = D1 + D2 + D3 + D4 + D7

| 决策 | 落地内容 | 文件 |
|---|---|---|
| **D1** | `CALLABLES`（90 条 = 原语 88 + 宏 2）成为**唯一真相表**；`FUNC_CATEGORIES` / `MACROS` 改为**实时派生只读视图**（`_DerivedCategoryMap` / `_DerivedNameMap`）；新增 `by_category` / `list_macros`；`FUNC_REGISTRY` 保留为**同对象别名**（旧契约面兼容） | `registry.py` |
| **D2** | 删除 `MacroTemplate` 运行时类；宏直接构造 `FuncSpec`（`func=None` + `template` + `params`）；`unregister_macro` 只删主表一处 | `registry.py` |
| **D3** | A1 实现缺失 → 包成 `DSLError`；**A2 新增 `_audit_arity()` + `ARITY_MISMATCH` 清单 + 启动期聚合 `RuntimeWarning`**（31 条）；A3 `category` 校验下移进 `_make_func_spec`（`DSLError`）；A4 宏四闸（形参小写 / 宏体只含已注册原语 / **死参数拒** / 套宏拒） | `registry.py` + `__init__.py` |
| **D4** | 删除 `FuncSpec.domain`；新增 `is_cross_sectional(spec)` 事实判定（分类为准、`cs_` 前缀兜底） | `registry.py` |
| **D7** | 宏准入四条进注册期；**宏默认 `category` 由 `'macro'` 改为 `'math'`**（`'macro'` 不在 `VALID_FUNC_CATEGORIES`，原为静默落进非法分类键） | `registry.py` |
| 额外 | **测试装配双实例修复**（§8 R3）：回归文件内 `from .registry/.compiler/.node_ops/.parse import` 全部改为顶层绝对导入（单实例）；`walk_opaque_macros` 升入契约面 | `regression_test.py` + `__init__.py` |

### 11.2 与提案的偏差（含理由）

| # | 提案 | 实际 | 理由 |
|---|---|---|---|
| 1 | A2 清单 32 条 | **31 条** | 提案的 32 条含"签名比声明**更宽裕**"（如 `cs_quantile` 声明 1 / 签名 `(1,3)`，实现有可选参数）—— 那种**不构成静默算错**。A2 只取"实现必填 < 声明实参"这一危险方向（少传槽位→落到默认值） |
| 2 | 契约面目标 26 名 | 阶段 1 后为 **52 名**（原 47） | 阶段 1 新增 5 个事实出口（`CALLABLES` / `by_category` / `list_macros` / `is_cross_sectional` / `ARITY_MISMATCH`）+ `walk_opaque_macros` 升入 − `MacroTemplate` 删除。**收窄到 26 名是阶段 3（D6 外移）的目标**，阶段 1 只加不减（外移会破坏尚未迁移的消费端） |
| 3 | D3-A1/A3/A4 抛 `DSLError` | 另把**函数名/宏名不合法**也从 `ValueError` 改为 `DSLError` | 契约失败形态统一（`except DSLError` 一网打尽），符合 §8 红线 |
| 4 | 提案未提 | 新增 `warnings` 依赖 + `_audit_arity()` 在 `__init__` 装载后调用 | 审计需在"原语+宏都就位"后才有意义 |

### 11.3 实施中新发现并修掉的缺陷

| # | 缺陷 | 根因 | 处置 |
|---|---|---|---|
| **B7** | `RecursionError` 崩在 `_DerivedCategoryMap.__getitem__` 首行 | `collections.abc.Mapping.__contains__` 的默认实现是 `try: self[key] except KeyError`，而我在 `__getitem__` 里用 `category not in self` 判存在 ⇒ **两者互调** | 两个派生视图都**显式实现 `__contains__`**（并在注释里写明"不可省"，防止后人改回默认实现） |

### 11.4 验收结果（阶段 1）

| # | 验收项 | 结果 |
|---|---|---|
| A1 | parity 红线 | ✅ 8 组 v2↔v3 `tobytes` 逐位一致（时序/数学/比较/布尔/IfExp/嵌套 cs/宏/1D） |
| A2 | 启动对账 | ✅ 四项全绿；`ARITY_MISMATCH` = **31 条**清单 + 一次聚合 warn |
| A3 | 契约面 | ✅ 52 名，无死条目（`test_contract_surface_has_no_dead_entries`） |
| A4 | 宏不变式 | ✅ 形态两态 + `MACROS['beta'] is CALLABLES['beta']` + 宏≡手写展开式同签名 |
| A5 | **索引脱敏回归** | ✅ 10 轮增删后分类视图键集零漂移（新用例） |
| A6 | 回归套件 | ✅ **v3 45/45**（原 37/38，双实例已修）· **v2 44/44** · **search 8/8** = **97/97**；零 lint |

### 11.5 未做（留后续阶段）

- **D5** `Registry` 对象化（模块级表仍在）
- **D6** 契约面收窄 + 采样/签名外移（契约面仍 52 名）
- **阶段 2 参数系统**：arity 是否纯声明推导（`ARITY_MISMATCH` 31 条是入口条件）、槽类型显式化、`int` 槽拒 float、宏分类语义
- **阶段 3 消费端迁移**：`gp/v51` / `mcts/v2` / `factor/v6` / `signals/v5` / `utils/llm`

---

## 12. 阶段 2 · S1 实施记录（2026-10-05）

> 拍板结论：只做内核、参数类型**比 v2 更严**、int/float 分离。目的是给 GP 提供**第 0 层过滤** —— 采样期就不产生非法参数（而非产生后丢弃）。

### 12.1 已实施

| 项 | 内容 |
|---|---|
| **S1-1 显式槽类型** | 新增 `Slot(name, kind, min, max, pool, hard)`；`core/declarations.py` 88 条 + `BETA_MACRO`/`TS_VAR_MACRO` **物化 `slots=(...)`**（共 **74 个槽**：69 int + 5 float），**删除** `scalar_slots_of` 反推与 `ParamRule`/`param_ranges`/`FuncSpec.param_pool` |
| **S1-1 第 0 层过滤** | `SearchSpace._sample_slot` 按 `kind` 产出（int 池出 int / float 域出 float）；`sample_call` 按 kind 造常量；`make_const(v, kind=)` |
| **S1-1 第 1 层校验** | `validate_slot` 取代 `validate_scalar`：**int 槽只收 Python int**（拒 float / 拒 bool / ≥1）；float 槽收 int|float（数值塔）+ `hard` 域强制；`pool` 只作采样偏好（镜像 v2，parity 友好） |
| **S1-2 arity 纯声明推导** | `n_min = n_max = n_args`；**删除** `ARITY_MISMATCH` + `_audit_arity` + 启动 warn；实现签名只在注册期对账"能否吃下声明全部实参" |
| 顺带修 bug | ① `expanding_percentile.p` 曾被采成非法值 **20**（旧 `('finite',)` 规则丢弃 tuple pool 的 0.1/0.5/0.9）② `cs_quantile.q` **从未声明**（v2 P2-19 挂账 ⇒ 该槽完全不校验），已补声明 |

### 12.2 关键前置发现（降低了风险）

`utils/ast/v2` **只 import `core.functions`（内核），不读 `core/declarations.py`** ⇒ 改声明只影响 v3，parity 安全。
因此**未改 `core/functions.py`**（那会连带改变 v2 冻结层的 arity 闸），也**未删 31 处实现默认值** —— 改为注册期对账 `签名总数 ≥ 声明实参数`。

### 12.3 D 类行为变化（迁移表）

| # | 变化 | 原因 | 使用方怎么办 |
|---|---|---|---|
| D-a | 32 个原语**少传槽位**从静默默认变**明确报错**（`bb_width(CLOSE)` / `adx(CLOSE,HIGH,LOW)` / …） | arity 闸纯声明推导 | 补全参数。**GP 采样始终给全参 ⇒ 搜索侧零影响** |
| D-b | `cs_quantile(x)` 报错（`q` 现为必填 float 槽） | 补声明（此前 0 槽不校验） | 写 `cs_quantile(x, 0.5)` |
| D-c | `cs_normalize(x, use_std)` / `cs_quantile(x, q, interpolation)` 不再支持 | **刻意**：bool / str 开关不进 DSL 标量槽 | 固定用默认行为 |
| D-d | `ts_mean(CLOSE, 20.0)` / `2e1` 报错 | int 槽只收 int（本次核心目标） | 写 `20` |
| D-e | `MacroSeedFactory` 多槽组合由"元组池"变**逐槽笛卡尔积** | 候选集随 `Slot.pool` 分槽声明 | 种子数可能变多（`m2` 由 2 → 4）；语义更通用 |

### 12.4 验收

| 项 | 结果 |
|---|---|
| 第 0 层 | 全表 200 次/槽抽样，**非法参数 0 个**（`test_layer0_sampling_never_produces_invalid`） |
| 第 1 层 | int 槽拒 `20.0`/`2e1`/`0`；float 槽收 `1`；硬域越界拒；soft 域不拦（`test_slot_types_explicit_and_strict`） |
| arity | 全表 `n_min == n_max == n_args`；少传槽位报错；宏 arity == 形参数（`test_arity_gate_is_declaration_only`） |
| parity | v2↔v3 8 组 `tobytes` 逐位一致 |
| 回归 | **v2 44/44 · v3 48/48 · search 8/8 = 100/100**，零 lint |

### 12.5 S1 剩余

- 补 v2 的 `data_vars` 使用检查（AST 查源码，防"声明钉了变量但实现没引用"）
- 现有因子字符串**体检脚本**（扫 D-a~D-d 四类变化在历史因子库里的实际命中）
- 上面 D 类变化的**迁移表**落到既有升级文档

### 12.6 严格参数口径落地（2026-10-07 用户拍板）

**决定**：ast v3 的 DSL **参数一律必填** —— 不接受 v2 式"简写"（少传尾部参数、
落到内核签名默认值）。这条直接终结了本节 §D3/A2 提出的"32 条不一致清单"：
不是给它们补 `default`，而是**取消可省性这个概念本身**。

**依据（全为实测）**：

| # | 事实 |
|---|---|
| 1 | v2 的 arity 闸取**内核签名** ⇒ 可简写原语 **33 个 / 39 个槽**（`ema(CLOSE)`、`macd(CLOSE)`、`ts_quantile(CLOSE,10)`、`cs_quantile(CLOSE)` …） |
| 2 | 简写的语义 = 内核签名默认值，**不受声明约束**：`tsf(CLOSE)` 在 v2 落到 7，而声明池是 (10,20,60) —— 全表唯一"域外"样本（本轮把内核默认修为 20） |
| 3 | 表达式字符串是本项目的**存档格式**（`gp_top_results.txt` / `*_pool.json` / `ic_results.csv` 皆为表达式文本）⇒ 简写让存档依赖"当时的默认值"，**不可复现** |
| 4 | 对搜索侧**零成本**：GP 采样器从不省略参数（原始预算 A/B 在"可选槽"开关前后**逐位相同**；本次严格化后 v51 仍逐位不变） |
| 5 | 唯一真实资产影响 = AI_tez 的 8 处简写；补入值取**内核默认值**时**逐位保语义**（6/6 实测，含 `macd(CLOSE)→macd(CLOSE,12,26,9)`、`ts_quantile(CLOSE,10)→(…,0.5)`） |

**落地物（v3 + v4 同步）**：

- `Slot.default` / `FuncSpec.n_required` / `parse._normalize_defaults` 的"补默认值"
  职责**删除**；声明携带 `default` 即装载期报错。
- 入口 arity **精确等于 `n_args`**（`_check_call_contract`）——少传即报错。
- `IMPL_DEFAULT_LEDGER`（33 原语 / 39 槽）+ 装载期与回归**双向锁死**（新增差异、
  台账过时都报）= S1-2 删掉的 `ARITY_MISMATCH` 清单的**替代物**。
- `check_impl_default_in_domain`：内核默认值必须落在声明域内（全表 **0 违规**）。
- enum 槽改为**必填 + choices**，采样侧必然从 choices 取（原"有 default 恒取
  default"分支删除 ⇒ 原 P2"让 GP 搜枚举"自动落地）。
- 回归：**v2 44 · v3 55 · v4 11 · search 8 = 118/118**；gp/v52 冒烟 PASS。

**未消化的已知项（登记备查）**：多槽函数的"**联合池**"语义 —— v2 的
`param_pool` 元组表示"一组取值"（`macd: ((12,26,9),)`、`ts_autocorr: ((1,10),(5,20),(10,60))`），
v3 拆成逐槽独立后仅 `ts_autocorr` 真扩张（3 组 → 9 组），且已在 v52 的 top10
现形（`ts_autocorr(AMOUNT, 5, 60)`）。属**独立议题**，与"参数是否必填"无关。



