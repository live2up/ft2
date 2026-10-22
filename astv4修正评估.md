# astv4 修正评估（外部 AI 审核 + 值域收口 + 版本独立）

> **审核日期**：2026-10-22 ｜ **修订**：v3.8（同日，§8.8 三条边界已实施）
> **审核基线**：提交 `8c94357`（文档口径统一）→ 后续 4 次修复提交（`c61173c` / `bdeefd5` / `f1f120b` / `ccb1afd`）
> **审核方式**：逐行读 diff + 逐条实跑复现 + 全量回归实测（非纸面判断）
> **一句话结论**：外部 AI 报的 P1 是真缺陷，但初版评估是**症状级**；根因是「Const 值域 4 类、6 个消费点各写一套」。
> 经一期（4 点）+ 二期（2 点）+ 版本独立守卫，**C1–C6 / D1–D3 全部闭环**，全量 **258 passed**；
> 剩余：**v3 的退出路径**（5 个维护消费组）；**消费接口边界已闭环**（v3.8，§8.8 三条全部实施）。

---

## 0. 修订记录

| 版本 | 变更 |
|---|---|
| v1 | 初版：审核外部 AI 的 11 文件改动，列 C1–C5 / D1–D3 并给处置建议 |
| v2 | 回写最终处置状态；更正本文自身过时数字（3,502 → 3,612 等）；补根因与一期方案；C3 由"不建议做"升级为"不能做"；修正 C5 推荐方案 |
| v3 | ① 补**二期**（`structural_key` / `diversity`）与 `-0.0` 复核结果；② 补**版本独立**章节（v3↔v4 关系 + 3 条守卫）；③ D1/D3 标记完成；④ 待办收敛为「v3 退出路径」；⑤ 基线更新为 **258 passed** |
| v3.1 | 补 §8「为什么还不算化繁为简」：区分 **v4 核内简化** 与 **消费端装配成本**，给出可选 `make_sample_space` facade 方案；明确这是接口层缺口，不是 P0/P1 缺陷 |
| v3.2 | 重写 §8：把"化繁为简"缺口定位为 **`SampleSpace` 输入类型**（只吃 flat_pool、不吃声明），给出 `SampleSpace.from_scope()` 方案；评审并否决 `make_sample_space` + `SampleSpaceBundle` facade 方案 |
| v3.3 | 按评审意见补全 §8.4/§8.5：**GP `var_weights` 闭集规则**、`function_weights` 命名（不用 `functions`）、`resolved`/`category_weights` 缺省 `None`、**MCTS 四路径**（from_scope 只覆盖两条）、**默认范围 variables 注入规则** |
| v3.4 | 补三个实施级缺口：① `variables` 必须在 `resolve_scope` **前**注入 `ScopeSpec`（否则只约束 facts、不裁函数池）；② `effective_var` 空集合归一为 `None`；③ MCTS `fields_to_scope_spec` 也要拿 `effective_vars`；并补 `scope` + `blacklist` 合并/冲突规则 |
| v3.5 | 复核修正 v3.4 伪代码三处坑：① `sources` 必须先默认再取 `is_valid_var`（否则 `sources=None` 时 AttributeError）；② **`variables=set()` 显式 `ValueError`**（不静默放宽为全部）；③ GP 回读 `facts.variables is None` 时必须回退 `var_weights`（`or ()` 会得空集）；另修 `scope.variables` 冲突判定用 `names()` |
| **v3.6** | **§8 方案已实施**：`sampling.py` 新增 `from_scope` + `resolved/category_weights/function_weights`；GP `TreeGenConfig` / MCTS `ActionConfig` 装配段收编；新增 10 条测试（keys 9 + GP 1）；全量 **255 passed** |
| v3.7 | 补 §8.8 审核后修改建议：① 默认路径 `blacklist` 必须与 `SYNONYM_PAIRS` **合并**（当前 replace 导致同义去重失效）；② GP `ScopeSpec.variables=PrimitiveScope()` 空对象时 `scope_vars` truthiness 误判，`var_weights` 闭集失效；③ 文档重复 v3.5 行 / 行数计数清理 |
| **v3.8（本文）** | **§8.8 三条全部实施**：默认 blacklist 并集、GP `is_empty` 判定、`from_scope` 空 `PrimitiveScope` 拒绝；新增 3 条用例（keys 23 / GP 48），全量 **258 passed**；`3,612 → 3,626`、`values.py 101 → 113` 计数回填 |

---

## 1. 审核对象（三轮叠加）

| 轮次 | 内容 | 结果 |
|---|---|---|
| 第一轮（外部 AI） | 5 项低风险修复：C1 docstring / C2 断言 / D1 日期 / D2 parity / D3 计数 | 3 项完成，D1/D3 半修复（后由我方收尾） |
| 第二轮（我方一期） | `values.py` 四投影 + printer / canonical_key / compile / panel_vm 收口；v3 同规则 | 4 个消费点 |
| 第三轮（我方二期 + 守卫） | `structural_key` / `diversity._label` 收口；`-0.0` 归一；3 条版本独立守卫 | 6 个消费点全收口 + 红线锁定 |

**第一轮逐项终态**

| 项 | 文件 | 终态 |
|---|---|---|
| C1 docstring | `utils/search/keys.py` | ✅ 已修（规则收敛到 `values.py`） |
| C2 测试断言 | `utils/search/test_sampling_keys.py` | ✅ 已被矩阵/快照/不变式用例取代 |
| D1 迁移日期 | 7 个 py 文件 | ✅ 13 处 `2026-10-06` → `2026-10-07`，代码内 0 残留 |
| D2 parity 旧句 | `AGENTS.md:109`、`v4/AI.md:76` | ✅ 已修 |
| D3 原语计数 | `signals/AI.md` | ✅ 已改为不写死（指向 `FUNC_REGISTRY`） |

---

## 2. 原始缺陷（P1）：`canonical_key` 遇枚举字符串常量必崩

### 2.1 复现

```python
canonical_key(parse_expression("cs_quantile(CLOSE, 0.5, 'linear')"))
# 旧实现：ValueError: could not convert string to float: 'linear'
# 现实现：cs_quantile(CLOSE,#0.5,#'linear')
```

### 2.2 可达性（为什么是 P1）

| 事实 | 证据 |
|---|---|
| 枚举槽只有 2 个，都在默认搜索池 | `cs_quantile.interpolation`（5 个字符串）、`cs_normalize.use_std`（False/True）；`default_scope_spec()` → 87 个原语，两者在内 |
| 采样层正常产出字符串常量 | `search/sampling.py:47-58` `slot_const`：enum → `Const(value=py_scalar(v))` |
| 崩溃不是"某一条路径" | `mcts/v3/tree.py:58` 根节点构造**无 try/except** → 直接崩；`gp/v53/config.py:287` 吞成空签名 → `engine.py:421` 回落再崩；`aurora.py:320` 无保护 |

### 2.3 判定

修复方向正确、实现可用。但初版评估把它当"补一个 str 分支"是**症状级** —— 同一个 `Const` 值域假设在 6 个消费点各写了一遍。

---

## 3. 问题清单与最终处置

| # | 级别 | 问题 | 最终处置 | 落点 / 证据 |
|---|---|---|---|---|
| **C1** | P3 | `canonical_key` docstring 未同步 | ✅ **已修** | 规则只在 `values.py` 一处，键层 docstring 指向 `const_semantic_token` |
| **C2** | P3 | 测试断言只验子串 | ✅ **已修（被更强用例取代）** | v4 K 组 `test_const_value_domain_matrix`（4 类 × 4 投影）+ keys `test_canonical_key_shape_frozen`（8 条字面量键形） |
| **C3** | P2 | bool 与 1.0 同键（`#1.0`），与 `structural_key` 区分 bool 不一致 | ❌ **否决（不能改）** | `Const(True) == Const(1) == Const(1.0)`，hash 也相等（实测）⇒ IR 已定义三者同一节点 ⇒ 键必须同 token。改 `#True` 会制造"相等树不同键"。由 `test_const_token_respects_ir_equality` 锁死 |
| **C4** | P1 | `utils/ast/v3/signature.py:85` 同族缺陷 | ✅ **已修** | 维护版复制同规则（不跨版本 import）；`test_signature_enum_string_constants`；v3 回归 51 → **52** |
| **C5** | P3 | 1D 求值路径对 str 常量抛裸 `ValueError` | ✅ **已修（换方案）** | 不特判 cs_（原建议错误：`DSLSecurityError` 是解析期错误、"需要 2D"是运行期形状错误）。`compile._build` / `panel_vm` 共用 `const_numeric`，str → `DSLParamError` |
| **C6** | P2 | `-0.0` 与 `0.0` 在 IR 判等但 token 不同（`'-0.0'` vs `'0.0'`） | ✅ **已修** | `const_semantic_token` 数值零归一；`CLOSE * -0.0` 与 `* 0.0` 同键；v4 + keys 各 1 条断言 |
| **D1** | P2 | 迁移日期 10-06 / 10-07 混用 | ✅ **已完成** | 13 处全部改 `2026-10-07`（提交 `f4cedb4` 实际日期），代码内 0 残留 |
| **D2** | P2 | `AGENTS.md:109` 的 v4-vs-v3 parity 旧口径 | ✅ **已修** | 改为"v4 golden 自指纹，不 import v3"；`v4/AI.md:76` 同步 |
| **D3** | P3 | 原语计数写死 | ✅ **已完成** | `signals/AI.md` 改为「全部注册原语 + 宏 + 临时注册（权威见 `FUNC_REGISTRY`）」 |

---

## 4. 根因与两期方案

### 4.1 收口前矩阵（实测）

| 消费点 | bool | int | float | str |
|---|---|---|---|---|
| `printer._const_str` | `True` | `1` | `1.0` | `'linear'` |
| `canonical_key` | `#1.0` | `#1.0` | `#1.0` | ❌ `ValueError` |
| `structural_key` | `True` | `CONST_1` | `CONST_1.0` | `CONST_linear`[:20] |
| `diversity._label` | `const:True` | `const:1` | `const:1.0` | `const:linear`（`'1'` → `const:1` **撞 int**） |
| `compile._build` | 1.0 | float | float | ❌ `ValueError` |
| `panel_vm` 指令化 | 1.0 | float | float | ❌ `ValueError` |

**6 个点、4 套口径、2 处必崩**（键层 + 编译层）。`printer._const_str` 早在 **2026-10-21 A3** 就修过同类问题 —— 同一根因的第三个症状。

### 4.2 方案（已全部落地）

```python
# utils/ast/v4/values.py（当前 113 行，只依赖 errors）
const_kind(v)            -> 'bool'|'int'|'float'|'str'   # 唯一判别（bool 先于 int）
const_text(v)            -> 'True' | '1' | '1.0' | "'linear'"   # printer 唯一出口
const_semantic_token(v)  -> bool/int/float → repr(float(v))（-0.0 归一）；str → repr(v)  # 键族/多样性
const_numeric(v)         -> bool→1.0/0.0；int/float→float；str→DSLParamError
```

**硬不变式**：`Const(a) == Const(b)` ⟹ `token(a) == token(b)`。这是 C3 不能改的根本理由，也是去重/缓存的正确性前提。

**二期（`structural_key` / `diversity`）**：先按 IR 判等归一再粗化 ——
`str → token(v)`；`numeric → token(round(float(v), 4))`。保留 4 位粗化（不同的值可同键），
但相等的值不再被判成不同结构；`Const('1')` 与 `Const(1)` 不再同标签。

---

## 5. 版本独立（2026-10-22 追加）

> 用户口径：顶层 `surgery.py` / `signature.py` / `constraints.py` **保留**（维护版/历史资产），
> **astv4 不得依赖**；v3 与 v4 平行独立，唯一共享只允许发生在 `utils/ast/core`（原语层）。

### 5.1 依赖实测

| 方向 | 结果 |
|---|---|
| `v4 → v3` | **0 命中** |
| `v3 → v4` | **0 命中** |
| `v4 → 三个顶层共享件` | **0 import**（仅 `__init__.py:62` 有一条"不 import 它们"的历史注释，非依赖） |
| `gp/v53 · mcts/v3 · factor/v61 → v3` | **0 命中** |
| `utils/search → v3` | 仅 `scope_adapter.v3_sources()` 惰性工厂（维护版专用）+ `scope.py::to_syntax_constraint` 的 `SyntaxConstraint` 桥 |
| `utils/ast/core → v3/v4` | **0 命中**（原语层，版本中立） |

### 5.2 三条守卫（`utils/search/regression_test.py`，11 → 14 项）

1. `test_v4_kernel_no_legacy_shared_dependency` —— v4 不得 import 三个顶层件
2. `test_v4_v3_mutually_independent` —— v4 ↛ v3 且 v3 ↛ v4（双向）
3. `test_core_layer_version_neutral` —— `core/*.py` 不得 import 任何版本包

实现用 **AST 口径**（`ast.Import` / `ast.ImportFrom`），不用文本扫描：
首版文本扫描被 `v4/__init__.py:62` 的历史注释「**不 import** `utils/ast/constraints.py`」误报，
已做负向自检（真 import 被抓、注释/文档串不误报）。

### 5.3 关系结论

- **v3 与 v4 是平行两代**：共享原语层，零代码依赖、零契约共享。
- v3 仍服务 **5 个消费组**：`factor/v6`、`signals/v5`、`utils/llm`、`gp/v52`、`gp/v52b` —— 这是它暂不能删的唯一原因。
- 三个顶层件保留，但已从 v4 视野中隔离（守卫锁定）。

---

## 6. 文档数字校正（含我方上一轮的错误）

### 6.1 现状值（以 Python 实测为准）

| 项 | v1 评估时 | 现值 |
|---|---:|---:|
| v4 非测试行数 / 模块数 | 3,502 / 12 | **3,626 / 13**（+`values.py`，2026-10-22 v3.4 实测） |
| 契约面 | 41（CALLS 18 + EXT 6 + DECLS 17） | **42**（DECLS 18，+`const_semantic_token`） |
| `constraints.py` | 556 | 556 |
| `utils/ast/signature.py` | 244 | 244 |
| `utils/ast/surgery.py` | 421 | 421 |
| v4 回归 | 32 | **34** |
| v3 回归 | 51 | **52** |
| `test_sampling_keys.py` | 8 | **12**（+键形快照、-0.0 同键、二期 2 条不变式） |
| `utils/search` 架构守卫 | 11 | **14**（+3 条版本独立守卫） |

### 6.2 方法论事故记档（保留）

我最早用 PowerShell `(Get-Content $f).Count` 统计行数，对 **LF-only 文件会少算**：
`registry.py` 真实 526 → 数成 489；`constraints.py` 真实 556 → 数成 455。
CRLF 文件（如 `ir.py`）两者一致，所以当轮没露馅。
**铁律：行数一律用 Python `splitlines()` / `count('\n')`，不用 PowerShell `Get-Content`。**

### 6.3 对 v1 建议的自我修正

| v1 建议 | 终版修正 |
|---|---|
| "C3 不建议做（收益≈0）" | **不能做** —— 不是收益问题，是违反 IR 判等不变式 |
| "C5 建议 B（不改）或 A（`_build` 通用报错）" | 已按 A 落地，且**不特判 cs_**；原"1D 入口抛 `DSLSecurityError`"是错的（异常族语义不符） |
| "D1 只是文档日期" | 实际波及 **13 处代码注释**，外部 AI 的半修复曾造成 `signals/v5/expression.py` 文件内两个日期并存 |

---

## 7. 验证基线（当前实测，2026-10-22）

| 套件 | 结果 |
|---|---|
| `utils/ast/v4` | **34/34** |
| `utils/ast/v3` | **52/52** |
| `utils/gp/v53` | **48/48** |
| `utils/mcts/v3` | **44/44** |
| `factor/v61` | **18/18** |
| `utils/search`（架构守卫） | **14/14** |
| `utils/search/test_sampling_keys` | **23/23** |
| `utils/gp/v52b` | **25/25** |
| **合计** | **258 passed**；lints 0 |

**键形零变化对拍**（一期核心承诺）：928 条语料（gt191 / wq101 / alpha158 / basic）
→ 477 条可解析 → 476 条走旧路径 → **476/476 键逐位相同、0 条不同**；
唯一旧实现崩点 `cs_quantile(..., 'linear')` 现可用。

**行为差异清单（三项，均符合预期）**：
1. 1D 求值遇字符串常量：`ValueError: could not convert string to float` → `DSLParamError: …仅用于 2D 面板语义`
2. `structural_key` 常量口径（二期）：`True ≡ 1 ≡ 1.0` → `CONST_1.0`、`-0.0 ≡ 0.0`、str 带引号不截断、int 形如 `CONST_20.0`。
   影响**进程内**结构去重/相似度/频繁子树（不落盘，无迁移成本）；`diversity` 标签同步统一
3. 新增 `values.py` 与 8 条用例（v4 K 组 2 + v3 1 + keys 5）+ 3 条版本独立守卫；数值/面板/VM 全路径无变化（golden + VM parity 全绿）

---

## 8. 消费接口：化繁为简的最后一公里（2026-10-22 补充）

> **结论：v4 核已简化、GP/MCTS 默认路径已简化；未简化的是 `SampleSpace` 的构造入口 ——
> 它只接受"已解析的 flat_pool"，不接受"声明"。这不是缺一个 facade，是接口的输入类型错了；
> 正解是让 `SampleSpace` 自己吃声明（`from_scope`），而不是在坏接口外面再套一层。**

### 8.1 已经简化掉的部分

| 维度 | 现状 | 判断 |
|---|---|---|
| v4 核 | 13 个非测试模块 / 约 3.6k 行；42 名契约面 = CALLS 18 + EXT 6 + DECLS 18 | 已简化 |
| 搜索语义 | 采样 / 键族 / 范围链已下沉 `utils/search`，v4 不再装搜索策略 | 已分层 |
| 默认消费 | `TreeGenConfig()` / `ActionConfig` 裸配置即可运行 | 已简化 |
| 常量值域 | `values.py` 6 个消费点全部收口（含二期 structural/diversity） | 已闭合 |
| 版本关系 | v4↔v3 双向零 import，v4↛三个顶层共享件，core 版本中立 | 已隔离 |

所以如果"化繁为简"指 **核内部件少、边界清楚、默认路径能跑**，这部分已经实现。

### 8.2 缺口：接口只认中间产物，不认声明

调用方手里是**声明**（`weights` / `scope` / `variables`），而 `SampleSpace.__init__` 只收
**解析后的 `functions`（flat_pool）** —— 类型不匹配，于是每个调用方都必须自己跑完整装配：

```python
sources = v4_sources()
spec = weights_to_scope_spec(weights, variables=..., sources=sources)
resolved = resolve_scope(spec, sources=sources)
flat_pool, category_weights = to_flat_pool(resolved)
facts = ScopeFacts(functions=set(flat_pool), variables=...)
space = SampleSpace(flat_pool, facts=facts)
```

实测两份副本：`gp/v53/config.py:162-185` 与 `mcts/v3/config.py:184-236`。
两者还不完全同构（GP 用 `to_flat_pool` 保留逐函数权重；MCTS 只取 `set(flatten_functions())`）。

**6 个概念、2 份副本** —— 这就是"消费接口不够规范"的具体形态。

对照 v4 的 `Expression("..." )`：它吃**声明**（字符串）、内部解析；`SampleSpace` 是它的反面 ——
只吃**中间产物**，把解析责任推给所有调用方。

### 8.3 为什么"加 facade"不是正解

对原 §8.4 方案（`make_sample_space()` + `SampleSpaceBundle`）的评审：

| 问题 | 说明 |
|---|---|
| 多一个入口 | `SampleSpace` 仍只吃 flat_pool；下一个消费者仍会绕过 facade 直接用构造函数 |
| 多一个类型 | `SampleSpaceBundle` 只是为了保住 `resolved` 诊断 —— 这可以直接做成 `SampleSpace` 的属性 |
| 不消除重复 | 若 GP/MCTS 两个 config 不改调 facade，重复仍在（变成 3 份实现） |

**结论：facade 是"在坏接口外面再套一层好接口"，治标；应直接修 `SampleSpace` 的输入类型。**

### 8.4 正解：`SampleSpace.from_scope()` 吃声明

用法（注意：`natr`/`atr` 需要 `HIGH,LOW`，否则 `ScopeError` —— 原 §8.4 示例即因缺变量而跑不通）：

```python
from utils.search.sampling import SampleSpace

space = SampleSpace.from_scope(
    weights={'trend': 30, 'volatility': ({'natr': 3, 'atr': 1}, 20)},
    variables={'CLOSE', 'HIGH', 'LOW', 'AMOUNT'},
)
space.facts               # 事实面（验证闸共用）
space.resolved.dropped    # 解析诊断不丢
```

签名（草案）：

```python
@classmethod
def from_scope(
    cls,
    *,
    weights=None,                 # 组语法声明；与 scope 二选一
    scope=None,                   # 显式 ScopeSpec（fields_to_scope_spec 路径用）
    variables=None,               # 候选变量闭集（注入规则见 8.4.2）
    blacklist=(),                 # 原语黑名单（weights/默认路径直接生效；scope 路径合并）
    auto_narrow=False,            # 变量闭集自动收窄（传给 resolve_scope）
    sources=None,                 # 默认 v4_sources()；v3_sources() 仅作测试/特殊入口
    allow_diagnostics=False,
) -> 'SampleSpace': ...
```

#### 8.4.1 构造规则（唯一实现，v3.5 复核修正）

```python
# 0) sources 先归一（v3.5：v3.4 在默认前用了 sources.is_valid_var，sources=None 会 AttributeError）
sources = sources or v4_sources()

if weights is not None and scope is not None:
    raise ValueError('weights 与 scope 只能二选一')
# v3.5：空集合显式拒绝，不静默放宽为“全部”
if variables is not None and not variables:
    raise ValueError('variables 不能为空集；不限制请传 None')

# 变量归一（set/list/dict/PrimitiveScope → 闭集 PrimitiveScope；空集已在上一步拒绝）
var_scope = (variables_scope(variables, is_valid_var=sources.is_valid_var)
             if variables is not None else None)

# 1) 声明 → ScopeSpec（variables 必须进入 spec，不能只进 ScopeFacts）
if weights is not None:
    spec = weights_to_scope_spec(weights, variables=var_scope,
                                 blacklist=blacklist, sources=sources)
elif scope is not None:
    spec = scope
    if var_scope is not None:
        cur = spec.variables
        if cur is None or cur.is_empty:
            spec = replace(spec, variables=var_scope)
        elif set(cur.names()) != set(var_scope.names()):
            raise ValueError('scope.variables 与 variables 冲突，请只声明一处')
        # names 相同 = 同一闭集；变量权重不参与冲突判定
    if blacklist:
        spec = replace(spec, blacklist=frozenset(set(spec.blacklist) | set(blacklist)))
else:
    spec = default_scope_spec(allow_diagnostics=allow_diagnostics)
    if var_scope is not None:
        spec = replace(spec, variables=var_scope)
    if blacklist:
        spec = replace(spec, blacklist=frozenset(
            set(spec.blacklist or ()) | set(blacklist)))

# 2) 解析；变量已进 spec，resolve_scope 才会按 data_vars 裁函数池
resolved = resolve_scope(spec, sources=sources, auto_narrow=auto_narrow)
flat_pool, cw = to_flat_pool(resolved)

# 3) facts 变量闭集：resolved 优先，空则回落 var_scope，最后 None=全部
effective_var = (tuple(resolved.variables)
                 or (tuple(var_scope.names()) if var_scope is not None else ())
                 or None)
facts = ScopeFacts(functions=set(flat_pool), variables=effective_var,
                   allow_diagnostics=allow_diagnostics)

space = cls(flat_pool, facts=facts)
space.resolved = resolved
space.category_weights = cw
```

- `weights` 与 `scope` **同时给 → `ValueError`**（与 `TreeGenConfig` 的互斥口径一致）
- 两者皆空 → `default_scope_spec()`（实测 87 原语 / 8 分类）
- `scope` + `blacklist`：**合并**到 `scope.blacklist`，不静默丢弃
- `scope.variables` 与 `variables` 同时给且**名字集不同**：**报错**（权重差异不参与判定）
- `variables=None` → 不限制（全部注册变量）；**`variables=set()` → `ValueError`**（v3.5 修正 v3.4 的"静默归一为 None"）

#### 8.4.2 `variables` 注入规则（**GP `var_weights` 在此**）

| 情形 | 生效闭集 | 说明 |
|---|---|---|
| `weights` 路径 | `weights_to_scope_spec(..., variables=var_scope)` → `resolved.variables` | 变量在解析前进入 `ScopeSpec` |
| `scope` 路径，`scope.variables` 已有 | `scope.variables` | 与 `variables` 名字集不同则 **ValueError**，不静默裁决 |
| `scope`/默认路径，`scope.variables` 为空且传入 `variables` | 注入后的 `ScopeSpec.variables` → `resolved.variables` | **先注入再 `resolve_scope`，不能只进 `ScopeFacts`**（实测：default 87 → CLOSE 80、CLOSE+HIGH+LOW 85） |
| 都没有变量声明 | `None` = 全部注册变量 | 与 `SampleSpace()` 现状一致（默认范围无变量收窄） |

**GP `var_weights` 的处理（最容易漏的一点）**：
- `var_weights` 是**变量权重**（默认 `{v: 1.0 for v in GP_VARIABLES}`，实测 6 个变量），
  消费方是 `tree_gen`（候选 = `var_weights` 键 ∩ 生效变量集），**不是 `SampleSpace` 的职责**。
- 因此 `from_scope` 只接收**闭集**；GP 的传参规则（v3.5 明确）：

  ```python
  if self.var_allowlist:
      variables = set(self.var_allowlist)          # 显式闭集优先
  elif self.scope is not None and getattr(self.scope, 'variables', None):
      variables = None                             # scope 已声明；var_allowlist 若同时给，config 记 warning
  else:
      variables = set(self.var_weights)            # 键作闭集；权重仍归 tree_gen
  ```

- 变量**权重**仍留在 `TreeGenConfig`（`tree_gen` 读），不迁入 `SampleSpace`；
  `space.facts.variables` 只保证"可抽样变量不越界"，不表达权重。
- 生效变量集回读（**v3.5 修正**：`None` = 全部，不能写成 `or ()`）：

  ```python
  eff = space.facts.variables                      # Optional[frozenset]
  self._allowed_variables = ({str(v).upper() for v in eff} if eff is not None
                             else {str(v).upper() for v in self.var_weights})
  ```

- 变量集回读语义与 GP 现状一致：显式闭集优先；否则 `var_weights` 兜底（`config.py:176-180`）。

**MCTS `ActionConfig`**：生效变量集是 `allowed_variables`（**必填非空**，`config.py:212-217` 校验）；
`var_allowlist` 是**可选**的收窄器（只在声明路径上裁函数集）。因此 `from_scope` 的 `variables` 传
`self.var_allowlist or set(self.allowed_variables)`；**同时必须把同一个 `effective_vars` 传进
`fields_to_scope_spec(... variables=effective_vars)`**，否则 `resolve_scope` 看不到变量闭集，
只会在 `ScopeFacts` 里兜底 —— 这是 v3.4 修掉的第二个缺口。
`resolved.variables` 非空时优先（与 `ActionConfig.from_scope` 的现有口径一致）。
附：`ActionConfig.from_scope(resolved, variables=...)` **已存在**（`config.py:128-164`，集合档），
`SampleSpace.from_scope` 与其同名同风格 —— 命名有先例，不是新造词。

#### 8.4.3 新增属性（命名定案）

| 属性 | 类型 | 直接构造（flat_pool） | `from_scope` | 说明 |
|---|---|---|---|---|
| `resolved` | `Optional[ResolvedScope]` | **`None`** | `ResolvedScope` | 没走解析就是 `None`，不造空对象（避免"有对象没数据"的假阳性） |
| `category_weights` | `Optional[Mapping[str,float]]` | **`None`** | `to_flat_pool` 第二返回值 | 分类权重 |
| `function_weights` | `Optional[Mapping[str,float]]` | 构造时传 Mapping → 该映射；否则 `None` | 带权重 flat pool | **不用 `space.functions`**：与 `facts.functions`（name→FuncSpec）语义冲突 |
| `function_names` | `Tuple[str,...]` | 已有 | 同 | 排序快照 |
| `facts` | `ScopeFacts` | 已有 | 同 | 事实面 |

> 命名结论：权重池叫 **`function_weights`**（等价 GP 的 `_flat_pool`）；
> `functions` 一词在 v4 已被 `ScopeFacts.functions`（声明对象表）占用，不能复用。

### 8.5 两个 config 收编（按路径写清）

**GP `TreeGenConfig`（1 次调用，三种声明归一）**

```python
space = SampleSpace.from_scope(
    weights=self.weights, scope=self.scope,
    variables=(set(self.var_allowlist) if self.var_allowlist
               else (set(self.var_weights)
                     if self.scope is None
                     or not getattr(self.scope, 'variables', None)
                     else None)),          # scope.variables 已声明时不传 var_weights
    sources=_registry_sources())
self._resolved = space.resolved
self._flat_pool = dict(space.function_weights)   # Mapping[str, float]
self._category_weights = dict(space.category_weights or {})
self._facts = space.facts
self._allowed_variables = {
    str(v).upper() for v in (space.facts.variables or ())
}
```

行为不变要点：
- 声明优先级 `weights > scope > 默认` 由 `from_scope` 承接（GP 不再自己 if/elif）
- `var_weights` 的**权重**仍由 `tree_gen` 消费（未迁入 space），只有键作为闭集
- `var_allowlist` 的 `is_valid_variable` 校验仍在 config（`config.py:154-160`）
- **GP 传的 `variables` 同时进入 `weights_to_scope_spec` / `ScopeSpec`（v3.4）**，不是只进 `ScopeFacts`
- **`scope` 已声明 `variables` 时不要传 `var_weights`**：`scope.variables` 优先，避免与
  `from_scope` 的冲突规则打架（这是 GP 收编最容易漏的分支）

**MCTS `ActionConfig`（四路径，from_scope 只覆盖前两条）**

| 输入 | 路径 |
|---|---|
| `weights` | `SampleSpace.from_scope(weights=..., variables=effective_vars, sources=v4_sources())` |
| `category_weights` / `func_weights` | `spec = fields_to_scope_spec(..., variables=effective_vars, sources=...)`，再 `SampleSpace.from_scope(scope=spec, variables=effective_vars, ...)` |
| `allowed_functions` 显式集合（无声明） | 保持 `SampleSpace(set(self.allowed_functions), variables=...)`（不经过 from_scope） |
| 仅 `var_allowlist`、无范围声明 | `narrow_by_variables(...)` → `SampleSpace(set(kept), variables=...)`（不经过 from_scope） |

其中 `effective_vars = self.var_allowlist or set(self.allowed_variables)`；fields 路径必须在
`fields_to_scope_spec` 和 `from_scope` 两处使用同一个值，确保解析期与事实期同源。

行为不变要点：
- `allowed_functions` 与声明**互斥**（`config.py:176-180` 已有校验），from_scope 只处理声明路径
- MCTS 不需要 `to_flat_pool` 的权重（只取 `set(flatten_functions())`）→ 用 `space.function_names` 即可
- `resolved` 仍存 `self._resolved`（报告/一致性核对）
- `ActionConfig.from_scope(resolved, variables=...)` 已存在（集合档 + 权重忽略告警）；
  `SampleSpace.from_scope` 只负责产 space，两者不重复：前者产配置，后者产采样空间

### 8.6 顺带的接口规范修正

| 问题 | 现状 | 应改为 |
|---|---|---|
| `facts` 给出时，`variables` / `allow_diagnostics` 被**静默忽略** | 仅 docstring 约定 | 显式 `ValueError`（冲突声明不允许静默降级） |
| `functions` 的 Mapping 值隐式当"权重" | `SampleSpace({'ts_rank': 3.0})` 里 `3.0` 是权重，语义藏在类型里 | 保留兼容，但 `weights=` 升为一等参数并在签名/文档写明 |
| 直接构造时 `resolved` / `category_weights` 缺省 | 无该属性 | 一律 `None`（不造空 `ResolvedScope`），`from_scope` 才赋值 |
| `scope` + `blacklist` | 旧草案只对 weights 生效，scope 路径会静默忽略 | **合并**进 `scope.blacklist`；若不支持则 `ValueError` |
| `sources=v3_sources()` | 旧草案写成维护版通用入口 | **不作为正式入口**；v52b 继续用 `v3.SearchSpace`，若保留只作测试（实测技术上可跑，但违反版本独立） |
| `sources=None` 时 `sources.is_valid_var` | v3.4 在默认前使用 → AttributeError | 首行 `sources = sources or v4_sources()` |
| `variables=set()` | v3.4 归一为 None（静默放宽为全部） | **显式 `ValueError`**；`None` 才表示不限制 |

### 8.7 判定与代价

| 问题 | 是否解决 |
|---|---|
| v4 核内部件少、边界清晰 | ✅ 已实现 |
| GP/MCTS 默认路径简单 | ✅ 已实现 |
| 直接构造 `SampleSpace` 一步完成 | ✅ **已实现（`from_scope`）** |
| 调用方需知道的概念数 | **6 → 1**（`SampleSpace`），`weights/scope/variables` 只是参数 |
| GP `var_weights` 语义 | ✅ 闭集进 space、权重留 tree_gen（§8.4.2） |
| `variables` 在解析前生效 | ✅ v3.5：`resolve_scope` 前注入 `ScopeSpec`；空集显式拒绝 |

**实施结果（2026-10-22 已落地）**：
- `utils/search/sampling.py`：新增 `from_scope()` + `resolved` / `category_weights` / `function_weights` 三属性（+~75 行）；构造入口增加 facts/variables 冲突显式拒绝
- `utils/gp/v53/config.py`：装配段 24 行 → 1 次 `from_scope` 调用；`var_weights` 只取键、回读 `facts.variables is None` 时回退
- `utils/mcts/v3/config.py`：声明路径（weights / fields）走 `from_scope`；显式集合与 var_allowlist 路径保持原构造
- 测试 **10 条**（keys 9 + GP 1）：weights / scope / 默认 / 二选一冲突 / 诊断可见 / `var_weights` 闭集 / `variables` 注入裁函数 / `scope.variables` 冲突 / `sources=None` 默认 / GP `facts.variables=None` 回读
- 回归：v53 **48/48** · keys **23/23** · 全量 **258 passed**；`SampleSpace(flat_pool)` 构造完全不动（向后兼容）

### 8.8 审核后修改建议（v3.7 提出，v3.8 已实施）

> 2026-10-22 复核：主体实现正确（v3.7 复核时 **255** 项全绿；v3.8 实施后 **258**）；以下边界修完后消费接口才算真正闭环。

#### 8.8.1 默认路径的 `blacklist` 必须合并，不能覆盖（P1）

`utils/search/sampling.py::SampleSpace.from_scope` 的默认分支当前是：

```python
spec = default_scope_spec(allow_diagnostics=allow_diagnostics)
if var_scope is not None:
    spec = replace(spec, variables=var_scope)
if blacklist:
    spec = replace(spec, blacklist=frozenset(blacklist))   # ← 覆盖默认值
```

`default_scope_spec()` 的默认黑名单是 `SYNONYM_PAIRS`（`linearreg` / `wma`）。因此：

```python
sp = SampleSpace.from_scope(blacklist={'ts_rank'})
```

实测：

- `len(sp) == 88`（默认应为 87）
- `linearreg` 重新进入函数池
- `ts_rank` 被排除

**建议改为合并**：

```python
spec = replace(spec, blacklist=frozenset(
    set(spec.blacklist or ()) | set(blacklist)))
```

并补测试：

```python
sp = SampleSpace.from_scope(blacklist={'ts_rank'})
assert 'ts_rank' not in sp
assert 'linearreg' not in sp
assert 'wma' not in sp
```

`astv4修正评估.md` 的 §8.4.1 伪代码也要同步改成分支合并，避免文档再次教错。

#### 8.8.2 GP `scope_vars` 空 `PrimitiveScope` 的 truthiness 误判（P2）

`utils/gp/v53/config.py` 当前是：

```python
scope_vars = (getattr(self.scope, 'variables', None)
              if self.scope is not None else None)
if scope_vars:
    variables = None
elif self.var_allowlist:
    variables = set(self.var_allowlist)
else:
    variables = set(self.var_weights)
```

`PrimitiveScope` 是普通 dataclass，即使 `is_empty` 为真，对象本身也是真值。因此：

```python
ScopeSpec.layered(..., variables=PrimitiveScope())
```

会被误判为“scope 已声明变量”，`var_weights` 的键不会进入 `from_scope`，最终 `facts.variables` 变成 `None`，验证闸被放宽。

**建议改为**：

```python
if scope_vars is not None and not scope_vars.is_empty:
    variables = None
elif self.var_allowlist:
    variables = set(self.var_allowlist)
else:
    variables = set(self.var_weights)
```

并补测试：

```python
cfg = TreeGenConfig(
    scope=ScopeSpec.layered(..., variables=PrimitiveScope()),
    var_weights={'CLOSE': 1.0},
)
assert cfg.facts.variables == frozenset({'CLOSE'})
```

#### 8.8.3 文档清理（P3，已修正）

- ~~`astv4修正评估.md` 的修订记录里 v3.5 曾重复出现两次~~ → 已删除重复行
- ~~`astv4新规范.md` / `AGENTS.md` 仍写 v4 **3,612 行**~~ → 已统一为 **3,626 行**；
  `values.py` 表已由 **101 → 113**
- 这些不影响代码，但会让下一轮审计重复抓取

> **实施记录（v3.8，2026-10-22）**：§8.8.1 默认分支改 `spec.blacklist ∪ blacklist`；
> §8.8.2 GP 改 `scope_vars is not None and not scope_vars.is_empty`；
> 另补 `from_scope(variables=PrimitiveScope())` 空闭集显式 `ValueError`。
> 新增 3 条用例（keys 21→23、GP 47→48），全量 **258 passed**。

---

## 9. 仍待办

| 项 | 说明 | 建议 |
|---|---|---|
| **v3 退出路径** | v3 仍服务 5 个消费组：`factor/v6`（4 文件）、`signals/v5`（4）、`utils/llm`（3）、`gp/v52`（9）、`gp/v52b` | 先定"谁最后迁"：signals/v5 → factor/v6 → gp/v52/v52b → 删 v3；否则"两套契约"的维护面会一直存在 |
| ~~消费接口 `SampleSpace.from_scope`~~ | ✅ **主体已实现（2026-10-22）**：`from_scope` 吃 `weights/scope/variables`；GP 1 次调用、MCTS 声明路径 2 条；**keys 23 / GP 48，全量 258 passed** | §8.8 三个边界已修（v3.8）；再评估外部直用 |
| ~~§8.8.1 默认 `blacklist` 合并~~ | ✅ **已修（v3.8）**：`spec.blacklist ∪ blacklist`；`linearreg`/`wma` 不再被用户黑名单挤掉 | 新增 `test_from_scope_default_blacklist_merges` |
| ~~§8.8.2 GP 空 `PrimitiveScope`~~ | ✅ **已修（v3.8）**：改判 `scope_vars is not None and not scope_vars.is_empty`；`facts.variables` 不再被放宽 | 新增 `test_tree_config_empty_scope_variables_falls_back` |
| ~~`from_scope` 空 `PrimitiveScope`~~ | ✅ **已修（v3.8）**：与 `variables=set()` 同罪，显式 `ValueError` | 新增 `test_from_scope_empty_primitive_scope_rejected` |
| **`Const` 构造期校验（可选）** | `Const(None)` 能构造，直到投影期才报错 | 若要"边界即契约"，在 `__post_init__` 拒绝非 4 类值（会引入 TypeError，需拍板） |
| ~~三个顶层共享件处置~~ | ✅ **已拍板**：保留，但 v4 不得依赖（3 条守卫锁定） | — |

---

## 10. 结论

- **外部 AI 的 P1 修复成立**：缺陷真实、可达、实现正确；其"只修一个点"的局限由一期补齐。
- **初版评估是症状级**：C1–C5 逐条打补丁，掩盖了"值域投影无单一出口"的结构问题；v2/v3 已改为根因方案。
- **值域线已闭合**：6 个消费点全部收口到 `values.py`，`True/1/1.0`、`-0.0/0.0`、`'1'/1` 三类判等/碰撞均有测试锁死。
- **版本线已闭合**：v4 ↔ v3 双向零 import、v4 ↛ 三个顶层件、core 版本中立——从"事实"变成"红线"。
- **消费接口线主体闭合**：`SampleSpace.from_scope()` 已落地（§8.4），`SampleSpace` 直接吃 `weights/scope/variables`；GP/MCTS 两份装配副本消失，调用方概念 6 → 1。
- **消费接口边界已闭环（v3.8）**：默认路径 `blacklist` 合并、GP 空 `PrimitiveScope` 判定、`from_scope` 空闭集拒绝全部修复；**258 passed**。
- **剩余结构性事项**：v3 的退出路径（5 个维护消费组），以及可选的 `Const` 构造期校验。
