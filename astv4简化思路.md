# AST v4 / 搜索适配层 · 简化思路（重写版 v2）

> 生成 2026-10-29 ｜ 性质：**只读提案 + 删除影响面清单**，供用户拍板
> **本版按用户 2026-10-29 的口径重写**：目标 = **标准化 / 原子化 / 为未来引擎留好标准入口**，当前 GP/MCTS 只是"其中的消费者"。
> 依据：实测代码（`utils/search/scope.py` 等）+ 全库 grep + 等价性/报错行为实测。

---

## 0. 判断尺子（本版的核心变更）

用户原话：「**我原来想法是标准化，原子化，保证以后的调用方便。现在的 gp mcts 都是其中的消费而已。以后可能不同的，但我想精力减少不要的接口。**」

据此确立两条尺子，**取代**上一版单纯按「零消费即删」（R-d）的做法：

| 尺子 | 判据 | 处置 |
|---|---|---|
| **① 一语义一入口（原子化）** | 同一语义存在**第二个表达入口** ⇒ 重复，删 | ✅ 删 |
| **② 标准扩展位（标准化）** | 是**独立语义**、为未来引擎预留的标准能力 ⇒ 即使当前零消费也**保留** | ⛔ 不删，标"预留" |
| **③ 旁路工具** | 不在任何调用链上、也不承担标准化职责 ⇒ 收益低 | ⚪ 不动/低优先 |

> **与上一版的关键差异**：上一版以"零真实消费"为由建议删 `custom_groups`。**本版撤回该建议**——它是契约7 设计好的**标准语义扩展位**（跨分类、可重叠的组），不是重复入口。删它 = 砍标准化支柱，与用户初衷相反。
> 另：`describe_scope` 从"整函数可删"下调为"低优先，不动"。

**⚠ 一个必须明确的边界**：`utils/search/` 属 AGENTS.md 兼容闸门保护范围（契约与 Protocol + AST 适配层）。任何删除都要过：grep 全库调用点 → 明确报错 vs 静默错 → 回退成本。

---

## 1. 先分层：简化动的是"声明编译层"，不是"终端消费接口"

> **用户问过"这里简化的是消费接口吗"——准确答案：不是。**

| 层 | 是什么 | 谁在用 | 本提案动它吗 |
|---|---|---|---|
| **① 终端消费接口** | `GPEngineV53()` / `MCTSEngineV3()` / `SampleSpace.from_scope(weights=..., variables=...)` | 用户脚本、GP/MCTS 引擎 | ❌ **完全不动**（调用方式零变化） |
| **② 声明编译层** | `ScopeSpec` / `weights_to_scope_spec` / `fields_to_scope_spec` / `resolve_scope` | `sampling.from_scope` 内部、gp/v53 config、mcts/v3 config | ✅ **唯一动这里** |
| **③ 范围解析产物** | `ResolvedScope` / `ScopeFacts` | 引擎消费结果 | ❌ 不动 |

**一句话**：简化的是「**有几种写法能描述搜索范围**」（现在 3 套并行 → 收敛到 1 套），不是「怎么调用引擎」。终端用户写 `SampleSpace.from_scope(weights={...})` 的方式不变。

---

## 2. 唯一建议执行项：删 `fields_to_scope_spec`（一语义两入口）

### 2.1 事实

- `scope.py` 共 **901 行**；`fields_to_scope_spec` 占 **113 行**（603–715）。
- **自陈重复**：`scope.py:620-621` 与 `:745` 明写「`weights_to_scope_spec` 是统一超集」。
- **真实消费方只有 1 处**：`utils/mcts/v3/config.py:186,198`（MCTS 的 fields 声明路径）。
- 全库其他引用：`search/scope.py` 自身 + `__all__` + 一处注释。

### 2.2 等价性（已实测，非推断）

用当前代码实跑 `fields_to_scope_spec(...)` vs 等价组语法 `weights_to_scope_spec(...)`，比较 `by_category` / `primitive_weights` / `category_weights` **三元全等**：

| 用法 | 写法对照 | 结果 |
|---|---|---|
| 分层（分类权重 + 类内权重） | `fields(category_weights={'stats':10}, func_weights={'stats':{'ts_mean':1}})` ⇔ `weights({'stats': ({'ts_mean':1}, 10)})` | **EQUAL=True** |
| 只给类内权重（分类权重=组内和） | `fields(func_weights={'stats':{'ts_mean':3,'ts_median':1}})` ⇔ `weights({'stats': {'ts_mean':3,'ts_median':1}})` | **EQUAL=True** |
| 扁平混写（函数名直接给份额） | `fields(func_weights={'ema':3,'rsi':1})` ⇔ `weights({'ema':3,'rsi':1})` | **EQUAL=True** |
| 集合档（只给分类名） | `fields(category_weights={'stats'})` ⇔ `weights({'stats':1})` | **EQUAL=True** |

### 2.3 ⚠ 一处**报错语义差异**（必须写进迁移说明）

`fields_to_scope_spec` 有一条严格校验：**`func_weights` 里出现的分类，必须在 `category_weights` 里显式声明**，否则报错：
> `func_weights 含分类 stats，但 category_weights 未声明它——请补上该分类权重…`

而组语法 `{'stats': ({...}, 10)}` **自带组权重**，属合法写法，不会报错。
⇒ 迁移后：**原本会报"缺分类权重"的写法，现在会被接受并按其自带的组权重生效**。这不是"变差"，但**是行为语义变化**，迁移时必须显式登记（若要保持严格，可在 MCTS 的私有翻译里先做一次集合一致性检查再调 `weights_to_scope_spec`）。

其余错误场景（未注册分类 / 负权重 / 未注册原语）两边都报 `ScopeError`，语义一致。

### 2.4 改法（2026-10-29 已实施，实际走**方案 B**）

**实际体量修正（2026-10-29）**：忠实复刻旧 `fields_to_scope_spec` 的 ①②③ 校验链实测约
**118 行**（不是计划的 15 行）——旧实现的校验分支远比预期细（分类层 / 细分层 / 严格校验 /
扁平项按注册表归属折叠 / 原语名小写归一）。这一事实直接推翻了「删 113 行、加 15 行、
净减 98 行」的估算：若走复刻路线，`scope.py` 减 113、MCTS 加 118 ⇒ **净增 5 行，等于白干**。
⇒ 因此改走 **方案 B**：MCTS 直接删除 `category_weights` / `func_weights` 两个平铺字段，
只保留 `weights=` 组语法，真正的"一语义一入口"（用户 2026-10-29 拍板）。

**方案 B 实际改动（4 处，均已落地）**：

1. `utils/search/scope.py`：删 `fields_to_scope_spec`（603–715，113 行）+ `__all__` 名字，
   原位留 `[删除]` 迁移注释（17 行）。
2. `utils/mcts/v3/config.py`：删 `ActionConfig.category_weights` / `func_weights` 两字段，
   及与之配套的私有翻译 `_fields_to_weights`（118 行）；`__post_init__` 只留 `has_weights`
   一条声明路径，"两种写法互斥"报错随之删除。
3. `utils/mcts/v3/regression_test.py`：H 组改为「组语法单入口可用」+「旧字段 TypeError」两条守卫
   （原 fields/组语法等价性用例随字段删除而退役）。
4. 文档：本节 + `utils/search/规范架构.md` §8.3 + `AGENTS.md` 搜索适配层导入清单。

### 2.5 收益与风险

- **净减**：`scope.py` **−96 行**（删 113、留 17 行迁移注释）+ `mcts/v3/config.py` **−118 行**
  （`_fields_to_weights` 整块，随两字段删除）⇒ **合计约 −214 行**；**声明语法从 3 套 → 2 套**
  （MCTS 侧从 2 套 → 1 套）。
- **风险**：低（方案 B 版）。`category_weights`/`func_weights` 为 MCTS `ActionConfig` 独有、
  库内外零真实消费（grep 确认含 `skills/`），MCTS 只消费集合档、不消费权重 ⇒ 删除无功能损失。
  唯一"破"的是旧写法构造会 `TypeError`（明确报错，非静默）。
- **回归**：`mcts/v3`（46）+ `v4`（56）+ `v3`（52）+ `gp/v53`（48）+ `search`（37）+ `factor/v61`（18）+ `gp/v52b`（25）全绿。

---

## 3. 明确**不动**的（防止误删标准扩展位）

| 部件 | 语义 | 为什么保留 |
|---|---|---|
| **`ScopeSpec.custom_groups` + `grouped()` + `resolve_scope` ①c 解析段（~43 行）** | **独立语义**：跨分类、可重叠的"用户自定义组" | **这是标准化扩展位**。当前库内零使用（grep 证实：`grouped(` 0 调用、`.custom_groups` 仅 scope.py 自身），但它是契约7 预先设计好的标准能力，为未来引擎（可能不是 GP/MCTS）预留。**删它=砍标准化支柱，违背用户初衷。** 建议仅在 docstring/文档标「预留·当前无消费」，**不进本轮删除** |
| `describe_scope`（37 行） | 旁路报告工具 | 零调用，但不在任何链路上、不构成"第 2 个入口"，删它不减少心智负担（不读=不存在）。**低优先，不动**（若坚持精简，最多摘 `sampled` 频率段 ~15 行） |
| `resolve_scope` 六步解析链（~240 行） | 范围解析核心 | 每步都有报错断言；删任一步 = 放宽边界 → 静默算错（撞红线2） |
| `RegistrySources` 注入式 | 事实源注入（无缺省锚） | C 方案核心收益：灭"gp/v53 主力依赖 v3 维护版"的架构倒挂 |
| `variables_scope` / 原则 V | 变量闭集物理边界 | 显式声明不静默的落点 |
| `narrow_by_variables` | MCTS 变量自动收窄（`:215` 真实消费） | 有真实消费 |
| `scope_adapter.to_flat_pool` / `v4_sources` | gp/v53、`from_scope`、mcts/v3 真实消费 | 有真实消费 |
| **v4 核任何出口** | 41 名契约面 | 全是真实消费，减法已做足 |

---

## 4. 汇总（实际结果 2026-10-29）

| 指标 | 简化前 | 实际（方案 B） | 差 |
|---|---:|---:|---:|
| `utils/search/scope.py` 行数 | 901 | **805** | **−96**（删函数体 113 行，原位留 17 行迁移注释） |
| `utils/mcts/v3/config.py` 声明入口 | 2 套（`weights` / 平铺两字段） | **1 套**（`weights`） | **−1 套**；同时删 `_fields_to_weights` 118 行 + 2 个平铺字段 |
| scope 层**声明语法入口** | 3 套（组语法 / fields 两字段 / 自定义组） | **2 套**（组语法 / 自定义组） | **−1 套重复语法** |
| 保留的标准化扩展位 | custom_groups（预留） | **保留**（标"预留"） | 0 |
| v4 核行数 / 契约面 | 3,626 / 41 | 不变 | 0 |
| 数值 / 面板 / VM 行为 | — | **不变**（不碰解析主干与内核） | 0 |
| 终端调用方式 | `from_scope(weights=...)` | **完全不变** | 0 |

> 本次是**双删**（`scope.py` 的 `fields_to_scope_spec` + MCTS 的两个平铺字段及其 118 行翻译层）：
> 若只删前者、在 MCTS 复刻校验链，行数会**净增 5 行**（等于白干）；删掉后者才是真正的
> "一语义一入口"。去掉的是"同一件事的第二种写法"——这正是"原子化"的要义；而"标准化扩展位"
> （custom_groups）被明确保住，符合"为未来引擎留标准入口"。

---

## 5. 实施顺序（单步即可，风险可控）

> **[作废] 2026-10-29**：下面的 Step 1「MCTS 加私有 `_fields_to_weights`」路线未采用
> （实测净增 5 行，见 §2.4）；实际执行的是**方案 B**（连平铺字段一起删）。保留本节
> 仅作决策沿革。

1. **只读确认**（本文即影响面清单；等价性已实测）。
2. **Step 1**：MCTS 加私有 `_fields_to_weights` → 改 `mcts/v3/config.py:198` → 删 `fields_to_scope_spec` → 跑 `mcts/v3`(44) + `search/test_sampling_keys` + `gp/v53`(48) + 端到端冒烟。
3. **Step 2（纯文档）**：`scope.py` 删除处留 `[删除]` 注释 + 迁移表；`utils/search/规范架构.md` §8.3 注明"fields 写法已并入组语法"；`utils/ast/v4/AI.md` §11 同步。

**不做的**：不动 custom_groups / describe_scope / resolve_scope / v4 核。

---

## 6. 待用户确认

> **[已落定 2026-10-29]** 实际按**方案 B** 执行：第 1 项（删 `fields_to_scope_spec`）已做；
> 第 2 项（严格校验是否保留）随平铺字段删除而消解（组语法里不存在"未声明分类"这一错误
> 形态）；第 3 项 custom_groups 按"标准扩展位"保留。以下保留原决策记录。

1. **A 项执行确认**：删 `fields_to_scope_spec`（等价性已实测 4 种用法；唯一消费方 MCTS 内部）。**建议执行。**
2. **报错语义差异确认**：迁移后"func_weights 分类未在 category_weights 声明"从报错变为接受（组语法自带权重）。是否要在 MCTS 私有翻译里**保留严格检查**（推荐，行为零变化）？
3. **自定义组（B）确认保留**：同意按"标准扩展位"保留、仅标"预留·当前无消费"吗？

---

## 附：证据出处（2026-10-29 实测）

- `utils/search/scope.py`：总 901 行；`fields_to_scope_spec` 603–715（113 行）；`weights_to_scope_spec` 718–834；`describe_scope` 865–901（37 行）；`custom_groups` 字段 173、`grouped()` 207、resolve ①c 411–447。
- 等价性实测：4 组用例（分层 / 只 func_weights / 扁平混写 / 集合档）`by_category + primitive_weights + category_weights` **全部 EQUAL=True**。
- 报错差异实测：`fields(category_weights={'trend':10}, func_weights={'stats':{...}})` → `ScopeError`；组语法 `{'stats': ({...},10)}` → **无错**。其余（未注册分类/负权重/未注册原语）两边均 `ScopeError`。
- 消费点 grep：`fields_to_scope_spec` 仅 `mcts/v3/config.py:186,198`；`grouped(` 0 外部调用；`describe_scope` 仅定义 + 注释。
- 项目铁律：AGENTS.md §7「声明解读权归引擎」、红线2「禁止静默算错」、`utils/search` 兼容闸门。
