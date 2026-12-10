# utils/ast/v4 — 消费手册（主线引擎 · frozen IR · v4 最小核）

> **版本 v4 | 文档更新 2026-10-29（双向契约登记 + `Hole` 降内部类型）**
> **[调整] 2026-10-22 C 方案**：采样层（`SampleSpace`）、签名键族
> （`canonical_key` / `subtree_keys`）、范围链（`ScopeSpec` 族）已迁
> `utils/search/`（`sampling.py` / `keys.py` / `scope.py` + `scope_adapter.py`）。
> v4 只保留"与 IR 表示层同变化轴"的件：解析 / 投影 / 求值 / 手术 / IR 事实。
> **本文中标 [迁出] 的段落保留作历史，实际入口以迁出后的新址为准。**
> 本文是 **v4 的消费面手册**。目录级导航（共享件现状 / 版本路由）见 `../AI.md`；
> 〔`../v2/AI.md` 已随 `utils/ast/v2` 于 2026-10-21 删除〕。
> 行为一律以本目录当前代码为准；**本文不写死计数**（原语数 / 出口名数）——
> 出口名单由 `__init__.CONTRACT_CALLS` / `CONTRACT_EXTENSIONS` / `CONTRACT_DECLS`
> 锁定，计数由守卫测试保证。

---

## 1. 定位与版本状态

| | `utils/ast/v2`（**已删除 2026-10-21**） | `utils/ast/v3` | `utils/ast/v4` |
|---|---|---|---|
| 定位 | ~~冻结保留（parity 红线）~~ 已删除 | 维护（既有消费端，52 项回归） | **主线** |
| 树类型 | `ast.Expression` | `ast.Expression` | **自有 frozen IR**（`Var/Const/Call/Hole`） |
| 手术 | `surgery.py` 私有名 | `v3/node_ops.py`（就地改，返回 bool） | **`v4/surgery.py`**（纯函数 + 路径寻址，返回新树） |
| 声明 | `FunctionSpec` 可变 | frozen dataclass + `SearchSpace` 六出口 | frozen dataclass + **`ScopeFacts`**（采样已迁 search，见 §6） |

- **新代码一律经顶层**：`from utils.ast.v4 import ...`（`v4/<子模块>` 属内部实现，随版本变动）。
- **v2 已删除**（2026-10-21，`0180260`）；**v3 不动**（维护版，既有消费端的 parity 锚）。
- `core/`（`utils/ast/core`）是版本中立资产层（numba 内核 + 原语声明数据 + 宏数据）：
  **引擎可换代，原语不换代**。新增原语改 `core/declarations.py`，对 v3/v4 同时生效。
- v4 硬边界 **C4 零外依赖**：v4 只 import `utils/ast/core` + 包内，**不 import**
  同级顶层件（`constraints.py` 等），也不 import gp/mcts/factor/signals/search
  （分层守卫 `utils/search/regression_test.py::test_v4_kernel_no_search_dependency`
  锁定反方向）。〔2026-10-22：`signature.py` / `space.py` 已删除——内容迁 search〕

---

## 2. 契约面（消费端只需要这些）

`utils/ast/v4/__init__.py` 的三张表 + `__all__` 由守卫测试
（`regression_test.py::test_contract_face_frozen`）**增删皆红**：

> **现行契约面 = `CONTRACT_CALLS` + `CONTRACT_EXTENSIONS` + `CONTRACT_DECLS`（名单以 `__init__.py` 为准，勿手抄数字）。**
> 下文 §2 沿革中出现的 "41→42 / 42→41" 只是变更记录，不是当前值。

| 表 | 语义 | 带宽约束 |
|---|---|---|
| `CONTRACT_CALLS` | **引擎消费面**：gp/v53 / mcts/v3 / factor/v61 / utils/search 直接调用 | **18（C 方案核，守卫带宽 14~22）** |
| `CONTRACT_EXTENSIONS` | **公共扩展面**：`register_*` / `unregister_*`（外部注册，非引擎依赖） | 6（固定） |
| `CONTRACT_DECLS` | **声明面**：IR 数据类型 + **算子词汇/元数据**（`OPERATORS`）+ 值域事实（`py_scalar` / `const_semantic_token`）+ 槽类型（`Slot`）+ 错误基类 | 随声明/算子词汇演进，不入带宽统计 |

> **[调整] 2026-10-22 常量值域收口（契约面 41 → 42）**：
> · 入 `const_semantic_token`（DECLS）—— 值域投影里**唯一跨包消费**的名字
>   （`search/keys.py` 算键）；与 `py_scalar` 同属"IR 值域事实"，故随声明面发布。
>   其余三个投影（`const_kind` / `const_text` / `const_numeric`）只有 v4 包内消费，
>   留 `values` 子模块不进契约面。

> **[调整] 2026-10-28 双向契约登记（契约面 42 → 41，DECLS 18 → 17）**（用户拍板 1/2/3 项）：
> · **加 `consumer_contract_test.py`**（consumer-driven contract）：每个消费端
>   （gp/v53 / mcts/v3 / factor/v61 / utils/search）登记 `names`（顶层取用集）与
>   `internal_ir`（允许直取 `v4.ir` 的白名单），两条断言互补 ——
>   **登记 ⊆ 契约面**（v4 不得单方面删名）+ **实际 ⊆ 登记**（消费端不得擅自
>   扩大依赖）。另加 **IR 节点字段形状守卫**（`Var/Const/Call/Hole` 的
>   dataclass 字段集冻结；消费端有 55 处裸字段访问，原单向冻结看不见形状）。
>   与 `test_contract_face_frozen`（单向名字冻结）并存，不替代。
> · **`ScopeFacts` 补三个出口**：`has(name)`（范围成员，容错不抛）/
>   `is_macro(name)`（宏判别，范围外 False）/ `spec_of(name)`（整份声明只读
>   视图）。动机：`gp/v53/tree_gen._mutate_param` 原直取 `facts.functions`
>   读 `is_macro/data_args/slots`，违反 AGENTS.md §7「声明解读权归引擎」；
>   补齐后该处改经出口，声明解读权真正闭环。
> · **`Hole` 出 DECLS → 内部类型**：复核 `surgery.mask()` **全库零调用**
>   （唯一生产者不存在），mcts/v3 `contains_hole` 只是 Hole-ready 骨架的防御性
>   isinstance（零真实消费）⇒ 按 R-d「零真实消费不上契约面」降级。
>   消费端（mcts/v3 / search keys / search diversity）改为
>   `from utils.ast.v4.ir import Hole` 显式内部依赖。2026-10-21 的「Hole 上
>   契约面」判断作废（当时把预留骨架误判为真实消费）。未来做部分表达式时，
>   `mask` + `Hole` + 真实消费方**整体**上线。

> **[调整] 2026-10-22 C 方案（契约面 42 → 41）**：
> · 出：`canonical_key` / `subtree_keys`（→ `search/keys.py`）、
>   `SampleSpace` / `slot_const`（→ `search/sampling.py`）、`mask`
>   （生产零消费，函数留 `surgery` 子模块）。
> · 入：`expand_macro`（CALLS——宏语义唯一出口，键族跨包消费）、
>   `OPERATORS` / `py_scalar` / `Slot`（DECLS——事实面：算子元数 /
>   IR 值域归一 / 槽声明类型，灭 `gp/v53/ops._OP_ARITY` 硬编码双源）。
> · 分层尺子：**只装"与 IR 表示层同变化轴"的件**——IR 变了必须跟着变的留核；
>   只有搜索引擎消费、随搜索策略演进的下沉 `utils/search`。

> **两处"首个真实消费端"补入**（2026-10-08，gp/v53 波二 —— 判据 = 方案 §7 R-d
> "每个能力绑定一个真实消费方才启用"）：
> · `get`（调用面）：路径寻址是"**取 + 换**"一对，只有 `replace` 无法让消费端
>   检视/筛选位点（v53 变异要按位点节点的类型与算子名分流）。
> · **算子名词汇**（声明面）：`BINOP_NAMES` / `UNARY_NAMES` / `CMP_NAMES` /
>   `BOOL_NAMES` / `IF_NAME`。造树必须知道每类运算符的**名字与元数**；不发布则
>   引擎只能自己复制一份等价常量表（双源漂移：v4 新增算子时引擎静默失配）。

> **[删除] 2026-10-21 S1**：`to_tokens` / `to_ast` **已删除**（零生产消费；
> v4 不再把 Python ast 当作输出/交换格式，ast 只作 `parse` 的输入前端）。
> 唯一输出 = `expr_str`。

> **[重命名] 2026-10-08 v4 符号独立化**（用户口径：**v4 内部用 IR，命名不受 v3
> 影响**）：`AstExpression` → **`Expression`** —— v4 的树是自有 frozen IR
> （`Var`/`Const`/`Call`），不是 Python `ast`，原名的 "Ast" 已无所指；
> `grammar_spec_compact` → `compact_grammar`（**已于 2026-10-21 S1 删除**，
> 零生产消费）。`AstExpression` → `Expression` 保留。两个旧名在 v4 侧
> **零外部消费端** ⇒ 独立化成本 = 0。**契约面计数不变**，
> 守卫断言按新名同步。caveat：v3 是既有消费端的维护版基线；**v4 自身已于
> 2026-10-21 把 §14 重定性为 golden 自基准，不再以 v3 作 parity 锚**。
> 本次独立的是**命名**，不是求值语义。

> **[新增] 2026-10-10 `const_data_sites`（调用面 26→27，带宽内）**：类型层
> 事实谓词"已注册原语/宏的数据位不得为裸 `Const`"（R-d 消费方 = mcts/v3
> expand 类型闸，M3-02/03）。与 `replace` 的参数位护栏互为镜像（一个管
> "参数位只收合法 Const"，一个管"数据位不收 Const"）。

**被移出 `__all__` 的名字没有删除**，仍在子模块可直接取：

```python
from utils.ast.v4.ir import Hole, children, is_operator, PRECEDENCE   # IR 内部事实
from utils.ast.v4.parse import get_variables, get_functions           # 自省工具
from utils.ast.v4.registry import FUNC_CATEGORIES, FuncSpec, Slot     # 注册表视图/类型
from utils.ast.v4.compile import cross_sectional_rank, compile_expr   # 编译中间件
```

> 判据：**"谁会调用它"**。有真实消费方的进契约面；纯实现件留子模块。
> 新增出口必须先有消费方（避免《astv4 方案（已归档，不在本仓库）》§7 R-d"为想象中的需求过度建设"）。

---

## 3. 快速上手

```python
import sys; sys.path.insert(0, r'd:\01-Doc\Quant\ft2')
from utils.ast.v4 import Expression, eval_panel, make_var
from utils.search.sampling import SampleSpace      # [迁出] 采样在 search 适配层
from utils.search.keys import canonical_key        # [迁出] 键族同址
import random

data = {'CLOSE': ..., 'VOLUME': ...}          # {变量: ndarray}，2D=(T,N) 面板

# ── 求值 ──
f = Expression('cs_rank(ts_roc(CLOSE, 20))')
panel = f.evaluate_panel(data, ranked=True)    # 2D 面板（cs_* 需 2D）
series = Expression('ts_mean(CLOSE, 20)').evaluate(data)   # 1D 单品种

# ── 造树 / 采样（GP v53 / MCTS v3 共用；2026-10-22 起 import 自 search）──
# ① 声明入口（推荐）：weights / scope / variables → 一步拿空间
sp = SampleSpace.from_scope(
    weights={'trend': 30, 'volatility': 20},
    variables={'CLOSE', 'VOLUME', 'HIGH', 'LOW'},
)
print(len(sp), sp.facts.variables, len(sp.resolved.dropped))

# ② 低层构造（已解析 flat_pool）：保留，语义不变
sp = SampleSpace({'ts_rank': 3.0, 'ts_mean': 1.0}, variables={'CLOSE', 'VOLUME'})
rng = random.Random(42)
call = sp.build_call('ts_rank', rng, subtree=lambda: make_var('VOLUME'))
print(call)                                    # Call(name='ts_rank', args=(...))
print(canonical_key(call))                     # 精确签名键（v4 键形）
```

---

## 4. IR 表示

```python
Var(name: str)                     # 变量（按书写形态存储；大写归一在求值/签名期）
Const(value: object)               # int | float | bool | str（bool/str 只来自 enum 槽）
Call(name: str, args: Tuple[Node, ...])
Hole(hint: str = '')               # D4=① 一期仅预留：parse 不产生、求值遇之即拒
```

### 4.1 常量值域契约与投影（2026-10-22 收口）

`Const` 值域 = **bool / int / float / str**（构造期 `py_scalar` 归一；`bool` 必须先于 `int` 判别）。
值域投影**只允许**走 `v4/values.py`，禁止消费点自行 `float(...)` / `str(...)`。
**接入进度**：**6 个消费点全部收口**（printer / canonical_key / structural_key /
diversity / compile / panel_vm）——一期 4 个，二期 `structural_key` / `diversity._label` 同日完成。

| 投影 | 规则 | 消费点 |
|---|---|---|
| `const_kind(v)` | 唯一判别：`'bool'` / `'int'` / `'float'` / `'str'`；非法值 → `DSLParamError` | values 内部 / 需分流的消费点 |
| `const_text(v)` | DSL 文本：`True` / `1` / `1.0` / `'linear'`（可被 parse 回收） | `printer.expr_str` |
| `const_semantic_token(v)` | 语义 token：bool/int/float → `repr(float(v))`（**-0.0 归一到 0.0**）；str → `repr(v)` | `search/keys` 键族（**契约面 DECLS**） |
| `const_numeric(v)` | 编译期数值：bool→1.0/0.0；int/float→float；**str→`DSLParamError`** | `compile._build` / `panel_vm` |

**硬不变式**：`Const(a) == Const(b)` ⟹ `token(a) == token(b)`。
`Const.__eq__`/`__hash__` 是 Python 口径（`True == 1 == 1.0`，`-0.0 == 0.0`），所以：
· bool/int/float **必须同 token（`'1.0'`）** —— 给 bool 单独键形（如 `#True`）会制造
"相等的树得到不同键"，破坏去重/缓存；
· **`-0.0` 必须归一到 `0.0`** —— 否则 `CLOSE * -0.0` 与 `CLOSE * 0.0` 键分叉
（2026-10-22 复核发现并修复）。
两条均由 `regression_test.py::test_const_token_respects_ir_equality` 锁死。

**为什么不是每处各判一次**：收口前 6 个消费点（printer / canonical_key /
structural_key / diversity / compile / panel_vm）有 4 套口径，枚举 str 常量在
键层与编译层各崩一次；printer 早在 10-21
修过同一类问题 —— "同一知识多份副本"才是这批缺陷的共同根因。
**新增消费 `Const` 的代码必须先在 `values.py` 选投影、并补 K 组矩阵用例。**

**参数命名规范（2026-10-08 定，跨模块/跨引擎一致，读一侧可迁移到另一侧）**：

> **适用范围（用户划界）**：本表**只约束 ast v4 及其消费端（gp/v53）**——
> 命名以 v4 的 IR 体系自身为准，**v3 不是参照系、不是兼容对象、更不在统一范围**。
> v3 是维护版（既有消费端与 rng 兼容基线），其命名一律不动；v2 已删除（2026-10-21）；
> v4 代码中保留的"与 v3 同/异"字样仅为历史出处标注，不构成命名义务。

| 语义 | 规范名 | 说明 |
|---|---|---|
| **整棵树**（函数入口收全树） | `tree` | `evaluate` / `eval_panel` / `compile_expr` / surgery 全家；**path 以它为根** |
| **任意节点/子树**（递归辅助、单点操作） | `node` | `ir.walk/depth/node_count`、`printer.expr_str`（`canonical_key` 已迁 `utils/search/keys.py`） |
| **路径** | `path` | surgery 全家；双路径简写 `p1` / `p2` |
| 要装入的节点 | `new` | `replace(tree, path, new)`、`_coerce_param_const(spec, slot, new)` |
| 掩码提示 | `hint` | `mask(tree, path, hint)` → `Hole(hint)` |
| 手术护栏（callable） | `guard` | `guard(parent_call, arg_index)` 返回真值 = **禁止**，仅 `replace` |
| 表达式**文本**形参 | `expr_text` | `parse_expression(expr_text)`；仅指字符串 |
| 表达式**文本**（打印/属性） | `expr_str` | `printer.expr_str(node)` 打印函数；`Expression.expr` 属性 |
| 门面构造（串**或**树） | `expr` | `Expression(expr)` —— 语义比 `expr_text` 宽，拍板保持 |
| 数据字典/面板 | `data` | 公开签名与 compile 闭包一律 `data`；面板维度 `T` / `N` 仅 compile 内部 |
| 复杂度**预算** | `max_depth` / `max_nodes` / `min_depth` | `parse_expression`、`subtree_keys`；与**已算结果** `depth` / `node_count` 成对 |
| **槽对象**（`Slot` 类型） | `slot` | `slot_const(slot, value)`、`validate_slot(slot, value, …)` |
| **槽索引**（int） | `slot_idx` | `resample_slot(name, slot_idx, rng)`、`_sample_slot(spec, slot_idx, rng)` |
| 槽/参数的合法值 | `value` | `validate_slot` / `slot_const` / `make_const(value, kind)` |
| **函数名**（字符串） | `name` | registry / space / surgery / ir 全线 |
| 报错定位名对 | `func_name` / `param_name` | `validate_slot` 专用于错误信息，与 `name` 分工 |
| 规格（FuncSpec/MacroSpec） | `spec` | `_check_call_contract(node, spec)`、`SampleSpace._spec(name)` |
| 可调用体 | `func` | `register_function(name, func, …)`；`fn` 仅 `parse._normalize_call_args` 私有 |
| 实参/关键字/宏形参/宏体 | `args` / `keywords` / `params` / `body` | `make_call`、`_normalize_call_args`、`register_macro(name, params, body, …)` |
| 随机源 | `rng` | 采样全家（v4 与 v53 同名同型） |
| 权重映射 | `weights` | `sample_function(rng, weights=)`、`TreeGenConfig.weights` |
| 替换子树 | `subtree` | `sample_call` / `build_call(name, rng, subtree=)` |
| 模式 | `mode` | `sites(mode)`、`site_nodes(tree, mode, pred)`、`TreeGenConfig.mode` |
| 求值开关 | `ranked` / `strict` | `eval_panel` / `Expression.evaluate_panel` |
| 变量名/类别 | `name` + `category` | `register_variable(name, category, is_prefix, …)`、`by_category(category)` |

**`tree` 命名定案（2026-10-08 讨论，用户确认）**：IR 是**角色**、tree 是**形态**——
v4 是**树形 IR**，两词不冲突（需要放弃 tree 词汇的是 SSA/DAG 那类结构）。
frozen 子树共享只发生在**对象层面** ⇒ 内存可 DAG、**值层面从根往下严格无环仍是
树**——共享是"可安全共享的树"，不是 tree 名不副实。`tree`/`node` 两名承载真实
契约：**`tree` 形参的 path 以该参数为根**（surgery 全家 / `evaluate` / `eval_panel` /
`compile_expr`），`node` 形参 = 任意子树、无 path 语义（ir / printer / signature 的
递归辅助）。若统一成单一 `node` 会丢路径参照系信息（收益为负），故保留两分法。
契约同时写进 `ir.Node` docstring。词汇与 GP 生态（v53 `Individual.tree` / `tree_gen` /
`TreeGenConfig`）及 GP 文献（program tree）一致。

**gp/v53 侧（跟类型走，与上表互补）**：

| 语义 | 规范名 | 说明 |
|---|---|---|
| 树生成配置 | `cfg` | `TreeGenConfig`（tree_gen 全家 + operators 协议）；engine 注入槽/属性全称 `tree_config` |
| 进化配置 | `config` | `EvolutionConfig`（`population.next_generation` / `selection_for_config`）；engine 侧 `evo_config` |
| 未归一化的用户配置 | `user_cfg` | `_random_tree_explore` 入参（`_unbiased_cfg` 归一化前），与 `cfg` 分工 |
| 个体（签名/协议） | `individual` | 全称；`ind` 仅限**函数体内**循环简写 |
| **当前代索引**（控制流） | `gen` | engine / population / operators / tree_gen / tracking / stagnation |
| 个体的出生代（建档字段） | `generation` | `Individual.generation`、`from_expr(generation)` —— 与 `gen` 是**两个语义**，不混用 |
| 组权重字典 | `group_weights` | `TreeGenConfig.group_weights` 及其同名局部 |
| 交叉亲本 | `parent1` / `parent2` | `CrossoverStrategy.crossover`（GP 文献惯例） |
| 种群 | `population` | 签名与协议全称；体内简写不限 |
| 适应度 | `fitness` / `fitnesses` | 单值 / 数组（`select(population, fitnesses, rng)`） |
| 种子 | `seeds` / `motif_seeds` | 配额 `seed_ratio` |
| 配比通道 | `target_size` / `explore_ratio` / `elite_ratio` / `random_inject_ratio` / `op_probs` | 显式通道，不借 `EvolutionConfig` 夹带 |

**豁免清单（存量容忍）**——以下与规范不符的**现状**登记在案，**不构成待办**；
仅当该函数因其他原因被改动时顺手对齐，**不专程开重命名轮次**：
- `island.migrate(current_gen)` / `motif.update(…, current_gen)` —— 其余全线 `gen`
- `tracking._sig_of / _add_to_pool / _touch_global(ind)`、
  `population._record_scope_outside(ind)` —— 私有辅助签名的简写
- `tree_gen._mode_filtered_groups(gw)` —— 形参缩写

> **终版声明（2026-10-08，用户定案）**：本表即最终规范 —— **描述现状**，不是改造令。
> 新代码照此写；存量除"豁免清单"所列外已合规；豁免项按上述纪律处理。
> 本规范**不再通过"审计 → 发现违规 → 重命名"的方式维护**；
> 需要机械保障时再补守卫测试，不靠人工复审。

- **全部 `frozen=True`**，构造期预算 `_hash` ⇒ 可哈希、可共享、**手术零深拷贝**。
- `Call` **没有 func 字段**（函数名是 `name: str`），实参**只有位置形态**
  （关键字在 lowering 期归位）。
- **数据位与标量槽都是 `args` 的位置项**，由 `FuncSpec.data_args` 划分
  （下标 `>= data_args` 即标量槽）。
- **算子是归约的**：`+ - * / // % **`、比较、`and/or/not`、三元全部 lowering 成
  `Call('__op_add' …)`（名字见 `ir.BINOP_NAMES/UNARY_NAMES/CMP_NAMES/BOOL_NAMES/IF_NAME`）。
  `__op_` 前缀使该名字空间**构造上**不与任何原语/宏撞名（注册闸 `is_operator` 双保险）。
- 遍历/事实：`walk`（DFS 左→右）、`depth`（叶=1）、`node_count`（**口径 ≠ v3 ast.walk**：
  无 op/ctx 辅助节点，约为其一半）、`same`（结构判等，`1 == 1.0` 判等）。

---

## 5. 手术面（`v4/surgery.py`，纯函数 + 路径寻址）

`Path = Tuple[int, ...]`：根 = `()`，`Call` 的第 i 个实参 = `path + (i,)`。

| 出口 | 语义 |
|---|---|
| `get(tree, path)` | 取路径处子树 |
| `sites(tree, mode='any')` | 可替换位点路径（`any`/`value`/`bool`；**参数位不排除**，由 replace 护栏兜底） |
| `param_sites(tree, space=None)` | 标量参数位 `(path, 槽序号0基)`；**宏整块不透明** |
| `const_data_sites(tree)` | **类型闸谓词**（2026-10-10 新增）：已注册原语/宏的数据位上裸 `Const` 的路径列表；算子不在注册表天然豁免；恒走全局注册表。消费方 = mcts/v3 expand 类型闸（M3-02/03） |
| `replace(tree, path, new, *, guard=None)` | 返回新树；被护栏拒绝返回 **`None`** |
| `mask / simplify` | 掩码为 `Hole` / 恒等化简（含 **同名 `and`/`or` 嵌套展平**，见 §10 波三）。`swap` / `prune` 已随 S1 删除 |

护栏（**2026-10-08 扩展**）：**标量参数位只接受"该槽声明合法"的 Const**
（数值槽收数值、按 int/float 与值域校验；**枚举槽收 `choices` 成员**，如
`cs_normalize(x, True/False)`；写入时按 `validate_slot` 归一化，`0/1` → `False/True`）。
非 `Const`（子树/变量）与不合法的值一律拒（`replace` 返回 `None`）；
`mask` 参数位直接抛错。`guard(parent_call, arg_index)` 供消费端注入"深度已满不加子树"类策略。

> **为何扩展**：原护栏"只接受数值 Const（bool 不算）"使**枚举槽根本无法被写入** ——
> 造树侧 `SampleSpace` 能产出 `Const(True)`，`replace` 却一律拒绝 ⇒ GP 的参数变异
> 永远改不动枚举维度，而 v3 自 2026-10-07 起已把 enum 做成一等槽类型
> （"让 GP 主动搜枚举维度"）。触发者 = 首个真实消费端 gp/v53 的 `_mutate_param`。

> **与 v3 `node_ops` 的三处结构差异**：① 纯函数返回新树（v3 就地改、返回 bool）
> ② 路径寻址（v3 按对象身份） ③ 无"函数名位不可换"护栏（IR 里函数名是 str 字段，
> 结构性不需要）。**消费端不需要 `deepcopy`、不需要 `fix_missing_locations`。**

---

## 6. 采样层 `SampleSpace`〔[迁出] 2026-10-22 → `utils/search/sampling.py`〕

> **[迁出] 2026-10-22 C 方案**：本节描述的 v4 `space.py` 已删除，`SampleSpace` / `slot_const` 现位于 `utils/search/sampling.py`（实现原样、rng 消耗顺序基线不变——模块搬家不改逻辑；gp/v53 回归锁定同 seed 复现，项数以 pytest 为准）。这是对 2026-10-08 D7 改写的**再翻转**；下文保留作历史。

```python
# ① 声明入口（推荐，2026-10-22 v3.5）
SampleSpace.from_scope(*, weights=None, scope=None, variables=None,
                       blacklist=(), auto_narrow=False,
                       sources=None, allow_diagnostics=False)
#   内部：weights_to_scope_spec / scope → resolve_scope → to_flat_pool
#         → ScopeFacts → SampleSpace（唯一装配实现）
#   新增属性：resolved（诊断）/ category_weights / function_weights

# ② 低层构造（已解析 flat_pool；保留）
SampleSpace(functions, *, variables=None, facts=None, allow_diagnostics=False)
#   functions: Mapping[str, float] → 键=函数名、值=**默认采样权重**（范围解析产物可直接用）
#            | Iterable[str]      → 仅函数名集（等权）
#            | None              → 全部已注册函数（排除 diagnostic）
#   facts:     可选的已建 ScopeFacts（复用，避免重复读注册表）；给出时以它为准
```

出口：

| 出口 | 说明 |
|---|---|
| `sample_function(rng, *, weights=None)` | 采一个函数名（权重缺省用构造期 Mapping） |
| `sample_params(name, rng)` | 采全部标量槽 → **原值**列表（int/float/bool/str 按槽类型） |
| `resample_slot(name, slot_idx, rng)` | 重采**单个**槽（其他槽不动、不耗 rng） |
| `sample_call(name, rng, *, subtree=None)` | 实参**元组**（IR 节点）；`subtree` 注入深度策略 |
| `build_call(name, rng, *, subtree=None)` | 完整 `Call` |
| `arity / slots / siblings / check_call` | 事实查询，委托 `ScopeFacts` |
| `slot_const(slot, value)`（模块函数） | 值 → IR 常量；**enum 槽直接 `Const(value)` 保留原值类型** |

**边界（务必按此理解）**：低层构造只做 "事实 + rng → IR"；**范围解析已由
`from_scope()` 承接**（内部委托 `utils/search/scope.py` 的
`weights_to_scope_spec` / `resolve_scope` / `to_flat_pool`，不再回 `constraints.py`）。
本层**不做**形状层权重、**不做**深度预算（深度策略经 `subtree` 回调注入）。
故它**不含 GP 专有语义**，MCTS v3 可直接复用。

---

## 7. 求值

| 出口 | 说明 |
|---|---|
| `eval_panel(tree, data, *, ranked=False, strict=False, executor='auto')` | 面板求值唯一入口（1D/2D 自动分流）；`executor`：`'auto'` 默认（**N≥8** 且全树适配 ⇒ 面板 VM，**与 colwise 逐位一致**，J 组矩阵 + pow 特化用例锁定）/ `'colwise'`（阶段 1 锚）/ `'vm'`（强制，不适配显式 DSLError） |
| `evaluate(tree, data)` | 1D 直接求值（表达式不得含 `cs_*`） |

> **[新增] 2026-10-10 阶段 2（E-c）落地**：面板 VM 在 `v4/panel_vm.py`（内部实现，
> 不上契约面）——IR → 指令流 → 列块驱动；E0/算子跑 2D numpy（同一 ufunc ⇒
> 构造性逐位一致），E1 滚动内核进单次预编译的 numba/prange 分发器
> （`core/panel_kernels.py`，复用同一 1D 内核）；执行类分派表 `EXEC_CLASS`
> （E0/E1/E1b/E2/cs）完备性由 `test_panel_exec_class_complete` 锁定。
>
> **[修复/调整] 2026-10-10 同日两项收敛**：
> ① **pow 特化**（`build_program` 发 `'pow_const'`，执行侧用 size-1 指数）：
>    VM 的 `const` 步把标量参数物化成 (B,T) 连续缓冲，numpy 对"两操作数同形
>    连续"的 power 调**通用 libm pow**（≤1 ULP 误差）；colwise 的 Const 是
>    size-1 数组（stride 0），走**标量指数专用内核**（expo=2→`x*x`、0.5→`sqrt`、
>    -1→倒数）—— 故仅 `**` 曾差 1 ULP（暴露点 expo ∈ {-1, 0.5, 2}；{0,1}
>    数值恒等；其余指数两边都走 libm pow 无差异）。修法 = size-1 形态复刻
>    colwise，**恢复全原语逐位一致**（独立对拍 4031 用例：语义差异 171 → 0）。
> ② **`VM_MIN_N` 64 → 8**：原值依据"小面板 Python 调度开销本来就小"的假设，
>    被实测推翻（`tmp/probe_vm_minN_crossover_20261010.py`，T=1700：E1 重 /
>    E1 轻 / 含 pow / 含 cs 四种形态的 vm 胜出交叉点都落在 N=8）。前提①已落地
>    ⇒ 降阈值**零数值变化**，31 行业 / 124 二级工作面直接受益。
>
> **[优化] 2026-10-10 P2-A/B**（用户拍板"按 A+B 实施"）：`panel_vm._np_step`
> 全部改走 ufunc 的 **`out=` 原地写入**（消除"先分配临时数组、再整块拷回缓冲"），
> `log`/`logret` 另把 **boolean-mask 索引**（`r[m] = np.log(x[m])`）换成
> **`out=+where=`**（`where=` 不写的位置保持预填 nan，与旧写法同值）。
> **红线不变：逐位一致**——回归套件 + 独立对拍 4031 用例 0 差异锁定
> （期间自查抓出 `roc` 分支一处真坑：分子若先写进输出缓冲，分母无效位会残留
> 分子值；已改为"临时分子 + `where=`"，见该分支注释）。
> 实测（`tmp/probe_e0_outparam_parallel_20261010.py`，T=1700、reps=21 中位数）：
> 单步 abs 5.34× / add 7.91× / sqrt 1.87× / exp 1.47×、log 1.75× / logret 1.64×；
> 序列级 pure E0 16T 226.9→111.7ms（**2.03×**）、mix 228.7→125.8ms（**1.82×**）；
> N=2000 各形态 1.11~1.33×，N=31 基本持平（小块预填 nan 的固定开销占比高）。
> 副作用是**正向**的：`vm/colwise` 比值全面上升（pure E0 0.99× → 1.77×）。
> 适配面 P1 = E0/E1 + 算子 + 宏（自动展开）；E1b/E2/动态槽/数据位裸 Const
> ⇒ auto 回落 colwise（结果不变）。E2(talib) 子树提升为 P2 挂账。

- 面板格式 `dict[str, ndarray]`，值按 `np.asarray(float)`（键转大写）；**2D = (T, N)**。
- `cs_*` 在**编译期**提升（IR 纯函数改写 + 注入解析列），不逐次改写树。
- `ranked=True`：剥最外层 `cs_rank` 后求值、末尾补截面排名（供「裸因子值 + 引擎统一排名」的调用方）。
- **数值语义 = `core` 内核**，引擎换代不改任何内核数值（红线 1）。

---

## 8. 签名〔[迁出] 2026-10-22 → `utils/search/keys.py`（canonical_key / subtree_keys + mcts structural 族统一收拢）〕

- `canonical_key(node) -> str`：宏先展开、`Var` 大写、`Const` 按 float、
  `Call` 为 `name(k1,k2)`，`COMMUTATIVE_OPS`（add/mul/eq/ne/and/or）先排序。
- `subtree_keys(tree, *, min_depth=2, max_depth=4) -> Dict[str, int]`：频繁子树监控原料。
- **键形与 v3 不同**（v4 = `add(k1,k2)`，v3 = `(Add:k1|k2)`）⇒ **不可与 v3 存量键逐字互换**。
  v4 只出"原料 + 一个默认键"，**去重口径族由消费侧组装**（D8=①）。

---

## 9. 事实面 `ScopeFacts`

> [拆分] 2026-10-21：`registry.py` 831 行拆三件 —— `declarations.py`（Slot /
> VarSpec / validate_slot）/ `registry.py`（注册表状态 + 装载 + make_*）/
> `facts.py`（本类）。依赖方向 facts → registry → declarations → ir。
> 顶层 `from utils.ast.v4 import ScopeFacts` 不变。

```python
ScopeFacts(functions=None, variables=None, allow_diagnostics=False)
#   .functions: Dict[str, FuncSpec]      .variables: Optional[frozenset]
#   names() / specs()                                   ← 集合枚举（2026-10-28 新增）
#   has(name) / is_macro(name) / spec_of(name)          ← 范围成员 + 声明视图（2026-10-28 新增）
#   arity(name) / slots(name) / data_args(name) / siblings(name, *, exclude_self=True)
#   check_call(name, n) / violations(tree) / check(tree)   ← 有违约抛 ScopeError
```

- **只有事实，没有采样、没有 rng**（采样见 §6）。
- `functions=None` ⇒ 全部已注册函数（默认排除 `diagnostic` 类）。
- **两个集合出口**（[新增] 2026-10-28）：`names()` 返回 `sorted` tuple 函数名，
  `specs()` 返回 `sorted` tuple `(名, FuncSpec)`。动机：`has()` 只回答"某个名在
  不在"，表达不了"遍历全部"；补齐前有 9 处消费端直取 `.functions`
  （gp/v53 population、mcts/v3 actions×4 + config、search sampling×5、
  scope_adapter×2）。返回 tuple 而非 `dict_keys`：① 不可变；② 有序（规避 set
  遍历依赖 PYTHONHASHSEED）；③ 一次排序多处受益。
  至此事实面闭环 —— **按名查询**走 `has / is_macro / spec_of / arity / slots / …`，
  **集合枚举**走 `names() / specs()`，业务代码 `.functions` 直取为零。
- **三个声明视图出口**（[新增] 2026-10-28，双向契约 2 项）：
  `has(name)` 判范围成员（**容错不抛**——位点筛选里 `__op_add` 这类归约算子名
  必然不在册，抛错会逼消费端回到直取字典）；`is_macro(name)` 判宏（范围外
  → `False`，与调用方"跳过"语义一致）；`spec_of(name)` 返回整份 `FuncSpec`
  （`@dataclass(frozen=True)`，不可变快照）。
  动机：AGENTS.md §7「声明解读权归引擎」明文禁止消费端读 `FuncSpec` 字段，
  但原实现缺宏判别出口 ⇒ `gp/v53/tree_gen._mutate_param` 只能直取
  `facts.functions` 读 `is_macro/data_args/slots`（唯一违反点，已改经出口）。
- **`data_args(name)` 直出数据实参数**（2026-10-10 新增）：与 `slots()` 合起来
  完整划分 `args`（数据区 | 参数区）；此前消费端靠 `n_max − len(slots)` 反推
  （依赖严格元数假设），直出后零假设依赖。`SampleSpace` 有同名委托。
- `violations` 静态扫树：函数白名单 / 变量闭集 / arity 三类违约一并返回。
  **[修复] 2026-10-08 波二**：**跳过归约算子**（`__op_add` 等）—— 原实现把算子 Call
  与注册原语同等对待 ⇒ 任何含运算符的表达式都被误报 `函数 '__op_add' 越界`
  （实测 `violations(parse_expression('CLOSE + 1'))` 非空），使该闸对 GP 的验证侧
  **全量误报**（闸不可用 = 与"静默算错"同果）。

---

## 10. 多视图投影（R7）

| 出口 | 产物 |
|---|---|
| `expr_str(node)` | DSL 字符串（人 / LLM / 存量资产；**契约面**） |

> [删除] 2026-10-21 S1：`to_tokens` / `to_ast` **已删除**。`printer` 只剩
> `expr_str` 一个出口（唯一输出形态 = DSL 字符串）。

> **[修复] 2026-10-08 波一 / 波二**（投影缺陷 **5 处**）
> `expr_str` 的算子投影错误（同源根因：映射表/判据用**裸名**
> `'add'/'not'/'pow'`，而 IR 内部名带 `__op_` 前缀）：
> ① 含算子即 `KeyError`；② `and` 静默变 `or`；③ `not` 投影成内部名 `Call`；
> ④ `(a ** b) ** c` 丢失括号被打印成右结合（**语义静默改变**）；
> ⑤ **嵌套比较** `(a < b) < c` 被打印成 `a < b < c`（链式比较），而 parse 明确拒绝
> ⇒ 产物**不可回收**（GP 造树可产出该形态；落盘/接力/日志全失效）。

> **[修复] 2026-10-08 波三**（"打印 → 回收"**结构无损**缺陷 **3 处** —— 与上面同源：
> 都是"库内合法树 ↔ 字符串"这条链不闭合，后果是**同一语义两个结构 ⇒ 两个
> `canonical_key`**（去重失效 / 种子接力后签名漂移）；验收判据必须是**结构相等**
> `same(t, parse(expr_str(t)))`，不能只看"能解析"或"数值相同"）：
> ⑥ **带符号数字字面量**：造树侧 `make_const(-1.0)` 得单节点 `Const(-1.0)`，而
> `parse('-1.0')` 得 `__op_neg(Const(1.0))` ⇒ 往返后 `same=False`、`depth` +1
> （实测把 `max_depth=4` 的池误报出 depth=5 成员）。**改在 `parse._lower` 折叠**
> 带符号数值字面量（一处咽喉点覆盖槽采样/变异兜底/手写 Const 全部生产方）。
> ⑦ **三元嵌套**：条件位 `(A if C else B) if D else E` 原打印成
> `A if C else B if D else E` ⇒ 被解析成 `A if C else (B if D else E)`
> （**静默改语义且不报错**）；body 位则丢括号 ⇒ 再解析直接 `DSLSyntaxError`
> （**不可回收**）。**改在 printer**：条件位与 body 位按 `prec+1` 发射
> （orelse 位保持不加括号 —— 右侧结合是 `cond_expr` 原生形态）。
> ⑧ **同名 `and`/`or` 嵌套**：IR 的 and/or 是 **n 元**（`parse._lower` 对
> `ast.BoolOp.values` 平铺），而造树/交叉/逻辑变异可产出二元嵌套
> `and(a, and(b,c))` ⇒ 打印时平铺、回收后不同构。**改在 `simplify`**：新增
> "同名布尔展平"规则（数学无损：`compile` 用 `np.minimum`/`np.maximum` 归约，
> 结合律/交换律成立、NaN 传播一致）；同时 `gp/v53` 的逻辑变异产物统一过
> `simplify`（该变异是"造出同名嵌套"的唯一来源）。
>
> 回归覆盖见 `regression_test.py` 的 **G 组**（含
> `test_roundtrip_structure_lossless_signed_literals_boolop_ifexp`）。

---

## 11. 范围解析不在 v4〔2026-10-22：范围链 → `utils/search/scope.py`（RegistrySources 注入式，无锚）+ `scope_adapter.py`（v4_sources 工厂）〕

`ScopeSpec` / `resolve_scope` / `weights_to_scope_spec` 已迁 **`utils/search/scope.py`**
（零 ast 依赖，事实源由 `RegistrySources` 显式注入，**无缺省锚**）；`utils/ast/constraints.py`
只剩约束器族（`ConstraintManager` 等，绑 Python `ast`，服务维护版 gp/v52b）。
新一代引擎按注入式解析：

```python
from utils.search.scope import resolve_scope, weights_to_scope_spec
from utils.search.scope_adapter import v4_sources

sources = v4_sources()
spec = weights_to_scope_spec(weights, variables=var_allowlist, sources=sources)
resolved = resolve_scope(spec, sources=sources)
# → 展平为 {函数名: 权重} 后喂 SampleSpace
```

> v4 仍保持 C4 零外依赖（不 import `utils.search` 的搜索实现）；范围语义单点在
> `utils/search/scope.py`，消费侧经 `search/scope_adapter.py` 注入事实源。

---

## 12. 决策偏离登记（原方案 D7=① 被改写）〔2026-10-22 再翻转：采样已回迁 `utils/search/sampling.py`，本节保留作历史〕

- **原方案**：D7=① —— 事实留引擎（`ScopeFacts`）、**采样策略逐出引擎**落
  `utils/search`（配套 Y2：采样器直读 `core` 声明）。
- **历史现状（用户 2026-10-08 拍板）**：采样曾落 **v4 内**（`space.py` / `SampleSpace`）。
  理由：改动集中、上手快，且 v4 当时**零消费端**，接口可自由塑形。
- **最终落地（2026-10-22 C 方案，再翻转）**：采样回迁 **`utils/search/sampling.py`**，
  `v4/space.py` 已删除。分层尺子改为「只装与 IR 表示层同变化轴的件」——采样属**搜索策略**，
  随搜索引擎演进，不进表示层契约。**模块搬家未改逻辑**，§13 的 rng 顺序基线原样保留
  （现固定在 `search/sampling.py` 文件头）。
- **代价与缓解**：
  - 代价：v4 的 **C3「引擎零策略」口径要重新表述** —— 见 §6 的"边界"段。
  - 缓解：接口做成"纯事实 + rng → IR"，**不含 GP 专有语义**；未来 MCTS v3 直接复用。
- **连带认定**：原方案 **Y4**（rng 顺序逐行对齐 `_build_call_args`）**作废**，
  改为下面的版本切点声明。

---

## 13. 版本切点声明（采样 rng 顺序 · 断代）

`SampleSpace.sample_call(name, rng, subtree)` 的 **rng 消耗顺序固定为 v4 基线**，
**改动即破坏性变更**：

1. `data_vars` 固定变量：**不耗 rng**；
2. 数据位（无 `data_vars` 时）：按位序逐个调 `subtree()`（其内部消耗由回调决定）；
3. 标量槽：按 `spec.slots` **槽序**每槽一次（enum→`choice` / pool→`choice` /
   int→`randint` / float→`uniform`）。

`sample_function` 单独消耗一次；`resample_slot` 只消耗该槽的一次。

**验收口径**：v53 自身**同 seed 可复现** + 语义正确（**不与 v52b/v3 同 seed 逐位复现**）。

---

## 14. 回归与验收

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ast/v4/regression_test.py -q
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python utils/ast/v4/regression_test.py
```

用例组（**计数以 pytest 收集为准**，历史沿革不再手抄）：
A 求值 golden 指纹（v4 自基准）· B round-trip（v4 自身结构等价）· B2 严格参数/枚举槽 ·
C 契约闸 · D 事实面 · F 手术冒烟 · **G 投影（printer）** ·
**I 契约面冻结** ·〔E 签名 + H 采样 原 12 项已于 C 方案随迁 `utils/search/test_sampling_keys.py`（现 23 个测试函数）〕·
**J 面板 VM**（2026-10-10 阶段 2：E0/E1 全原语 bit 对拍矩阵 + 组合/回落 +
pow 特化位级用例 + `VM_MIN_N=8` 阈值与小面板安全）· **K 常量值域契约** ·
**L 原语 NaN 语义**（2026-10-28：D1 递归平滑 startIdx 前移 —— 干净数据逐位不变 /
嵌套可算 / 前导无前视；**D2 已修** —— 递归类输出/状态分离 + 窗口类
`segment_safe` 分段重算 + `dema` 单趟双状态 + 全原语中途 NaN 扫描白名单）。

> **[修复] 2026-10-28 D2（中途缺失永久毒化）** 落地位置同 D1，是
> `core/functions.py`：① `segment_safe` 装饰器（A 档窗口类 5 个：
> `stddev/var/wma/trima/bb_width`，缺口位留 NaN、冷启动 period-1 根是
> 信息论下界、偏差 0.0000%）；② `_ema_core`/`_wilder_core` 改**输出与状态
> 分离**（缺口冻结状态、恢复无缝，且更快）；③ `_feature_dema` 由 talib 改
> 单趟双状态自实现（与 talib 差 ≤1 ulp，回归用相对容差）。
> **仍毒白名单** `KNOWN_D2_POISON` = `rsi/macd/adx/atr/natr/kama/granger_f/
> transfer_entropy`（talib 黑盒有状态类，分段重算有 1.9%~23.8% 持续偏差，
> 属"比永久 NaN 更危险"，待批次二/三决策）。**只会少不会多**。
> 另：`segment_safe` 必须写在**函数定义上**（`@segment_safe`），不能在模块
> 底部重绑定 —— registry 在自身模块加载期就取值进 `CALLABLES`。

> **[修复] 2026-10-28 D1（前导 NaN / 嵌套死锁）** 落地位置是
> `core/functions.py`（`_recursive_start` 新增 + `_ema_core` / `_wilder_core`
> 形参 `start` 化 + 两个包装层），**不在 v4 包内**：v3/v4 同读 core 声明，
> 改一处双引擎同时生效。详见 §4.1 表下的 D1 注记。

---

## 15. 常见坑

1. **`replace` 被护栏拒绝返回 `None`**（v3 是返回 `False`）—— 别把 `None` 当"原树"用。
2. **标量位只收数值 `Const`**：想让参数位放枚举/子树，`replace` 会静默拒绝（返回 `None`）；
   枚举槽必须 `Const(value=...)` 直造，**不能走 `make_const`**（它 `float(value)`，遇 str 抛错）。
3. **`node_count` 口径 ≠ v3**：IR 无 op/ctx 辅助节点，约为 v3 的一半。跨引擎比结构规模时注意。
4. **`canonical_key` 键形 ≠ v3**：不能与 v3 存量签名混用同一去重表。
5. **`Hole` 不可求值**：`compile` 遇之即拒（一期仅预留类型）。
6. **`expr_str` 失败静默返回 `'<invalid>'`** —— 需要"必须成功"时用 `parse(expr_str(t))` 自查。
7. **v4 不 import `constraints.py`**：低层 `SampleSpace(functions, ...)` 只接受已解析的
   flat_pool；声明入口用 `SampleSpace.from_scope(scope=ScopeSpec(...))`，由 search 层负责解析。
