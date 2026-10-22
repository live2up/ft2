# astv4 修正评估（外部 AI 改动审核 + 值域收口一期）

> **审核日期**：2026-10-22 ｜ **修订**：v2（同日，含修复落地后的状态回写）
> **审核基线**：提交 `8c94357`（我方文档口径统一）+ 其后工作区未提交改动
> **审核方式**：逐行读 diff + 逐条实跑复现 + 全量回归实测（非纸面判断）
> **一句话结论**：外部 AI 的 P1 修复方向正确（`canonical_key` 遇枚举 str 必崩，已复现）；
> 但我方初版评估是**症状级**，真正根因是「Const 值域有 4 类、6 个消费点各写一套」。
> 一期已按根因落地 `values.py` 单点投影；**C1/C2/C4/C5 已解决、C3 被否决、D1/D3 仍有残留**。

---

## 0. 修订记录

| 版本 | 变更 |
|---|---|
| v1 | 初版：审核外部 AI 的 11 文件改动，列出 C1–C5 / D1–D3 并给处置建议 |
| **v2（本文）** | ① 逐项回写**最终处置状态**（已修 / 否决 / 仍残留）；② 更正本文自身的过时数字（3,502 → 3,612 等）；③ 补根因分析与一期方案；④ **把 C3 的建议由"不建议做"升级为"不能做"**（IR 判等证据）；⑤ 修正 C5 的推荐方案（原推荐"1D 入口特判 cs_"不成立） |

---

## 1. 审核对象

两轮改动叠加，当前工作区 = **20 个已改文件 + 2 个新增文件**（`utils/ast/v4/values.py`、本文）。

**第一轮（外部 AI，5 项低风险修复）**

| 项 | 文件 | 结果 |
|---|---|---|
| C1 docstring | `utils/search/keys.py` | ✅ 已修 |
| C2 测试断言 | `utils/search/test_sampling_keys.py` | ✅ 已修（后被一期矩阵/快照测试强化） |
| D1 迁移日期 | `signals/AI.md`、`signals/v5/{__init__,expression}.py` | ⚠️ **只改 4 处，剩 13 处** |
| D2 parity 旧句 | `AGENTS.md:109`、`utils/ast/v4/AI.md:76` | ✅ 已修 |
| D3 原语计数 | `signals/AI.md:426` | ⚠️ **line 426 已修，line 390 仍写"88个注册原语"** |

**第二轮（我方一期：常量值域收口）**

| 文件 | 改动 |
|---|---|
| `utils/ast/v4/values.py`（新增） | 四投影唯一出口：`const_kind` / `const_text` / `const_semantic_token` / `const_numeric` |
| `utils/ast/v4/printer.py` | `_const_str` 12 行实现 → 转发 `const_text` |
| `utils/search/keys.py` | `canonical_key` 常量分支 → `'#' + const_semantic_token(v)` |
| `utils/ast/v4/compile.py` / `panel_vm.py` | 常量数值投影 → `const_numeric`（两份重复判断合一） |
| `utils/ast/v3/signature.py` | 维护版同规则副本（不跨版本 import） |
| `utils/ast/v4/__init__.py` | `const_semantic_token` 上 `CONTRACT_DECLS`（41 → 42 名） |
| 回归 | v4 +2 用例、v3 +1、keys +1（含键形快照守卫） |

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

**修复方向正确、实现可用**。但初版评估把它当"补一个 str 分支"是**症状级** —— 同一个 `Const` 值域假设在 6 个消费点各写了一遍。

---

## 3. 问题清单与最终处置

| # | 级别 | 问题 | 最终处置 | 落点 / 证据 |
|---|---|---|---|---|
| **C1** | P3 | `canonical_key` docstring 未同步 | ✅ **已修（并被一期强化）** | docstring 现指向 `values.const_semantic_token`；规则只在 `values.py` 一处 |
| **C2** | P3 | 测试断言只验子串 | ✅ **已修（被更强用例取代）** | v4 K 组 `test_const_value_domain_matrix`（4 类 × 4 投影）+ keys `test_canonical_key_shape_frozen`（8 条字面量键形） |
| **C3** | P2 | bool 与 1.0 同键（`#1.0`），与 `structural_key` 区分 bool 不一致 | ❌ **否决（不能改）** | `Const(True) == Const(1) == Const(1.0)`，hash 也相等（实测）⇒ IR 已定义三者同一节点 ⇒ 键必须同 token。改 `#True` 会制造"相等树不同键"，破坏去重/缓存。由 `test_const_token_respects_ir_equality` 锁死 |
| **C4** | P1 | `utils/ast/v3/signature.py:85` 同族缺陷 | ✅ **已修** | v3 维护版复制同规则（不跨版本 import）；新增用例 `test_signature_enum_string_constants`；v3 回归 51 → **52** |
| **C5** | P3 | 1D 求值路径对 str 常量抛裸 `ValueError` | ✅ **已修（换方案）** | 不是在"1D 入口特判 cs_"（原建议错误：`DSLSecurityError` 是解析期错误、`cs_*` 需要 2D 是运行期形状错误）。改为 `compile._build` / `panel_vm` 共用 `const_numeric`，str → `DSLParamError`（"仅 2D 面板语义"） |
| **D1** | P2 | 迁移日期 10-06 / 10-07 混用 | ⚠️ **仍有 13 处残留** | 外部 AI 只改了 `signals/AI.md`×2 + `signals/v5/__init__.py` + `signals/v5/expression.py` 1 处；`signals/v5/expression.py` 同文件 line 5 与 line 17/41/48 **日期并存**；另有 `factor/v6/{expression,hardware}.py`、`utils/llm/{prompts,engine}.py`、`signals/v5/{registry,smoke_test}.py` |
| **D2** | P2 | `AGENTS.md:109` 的 v4-vs-v3 parity 旧口径 | ✅ **已修** | 改为"v4 golden 自指纹，不 import v3"；`v4/AI.md:76` 同步 |
| **D3** | P3 | 原语计数写死 | ⚠️ **部分修复** | `signals/AI.md:426` 已改（指向 `DECLARATIONS`）；**line 390 仍写"88个注册原语 + beta宏"**（实际 93 条声明 / 95 条注册） |

---

## 4. 根因：Const 值域有 4 类，6 个消费点各写一套

### 4.1 收口前矩阵（实测）

| 消费点 | bool | int | float | str |
|---|---|---|---|---|
| `printer._const_str` | `True` | `1` | `1.0` | `'linear'` |
| `canonical_key` | `#1.0` | `#1.0` | `#1.0` | ❌ `ValueError`（外部 AI 修） |
| `structural_key` | `True` | `CONST_1` | `CONST_1.0` | `CONST_linear`[:20] |
| `diversity._label` | `const:True` | `const:1` | `const:1.0` | `const:linear`（`'1'` → `const:1` **撞 int**） |
| `compile._build` | 1.0 | float | float | ❌ `ValueError` |
| `panel_vm` 指令化 | 1.0 | float | float | ❌ `ValueError` |

**6 个点、4 套口径、2 处必崩**（键层 + 编译层）。且 `printer._const_str` 早在 **2026-10-21 A3** 就修过同类问题 —— 同一根因长出的第三个症状。

### 4.2 一期方案（已落地）

```python
# utils/ast/v4/values.py（101 行，只依赖 errors）
const_kind(v)            -> 'bool'|'int'|'float'|'str'   # 唯一判别（bool 先于 int）
const_text(v)            -> 'True' | '1' | '1.0' | "'linear'"   # printer 唯一出口
const_semantic_token(v)  -> bool/int/float → repr(float(v))（-0.0 归一）；str → repr(v)  # 键族
const_numeric(v)         -> bool→1.0/0.0；int/float→float；str→DSLParamError
```

**硬不变式**：`Const(a) == Const(b)` ⟹ `token(a) == token(b)`。
这是 C3 不能改的根本理由，也是去重/缓存的正确性前提。

---

## 5. 文档数字校正（含我方上一轮的错误）

### 5.1 现状值（以 Python 实测为准）

| 项 | v1 评估时 | 现值 |
|---|---:|---:|
| v4 非测试行数 / 模块数 | 3,502 / 12 | **3,612 / 13**（+`values.py`） |
| 契约面 | 41（CALLS 18 + EXT 6 + DECLS 17） | **42**（DECLS 18，+`const_semantic_token`） |
| `constraints.py` | 556 | 556 |
| `utils/ast/signature.py` | 244 | 244 |
| `utils/ast/surgery.py` | 421 | 421 |
| v4 回归 | 32 | **34** |
| v3 回归 | 51 | **52** |
| `test_sampling_keys.py` | 8 | **12**（+键形快照、-0.0 同键、二期 2 条不变式） |

### 5.2 方法论事故记档（v1 已记，保留）

我最早用 PowerShell `(Get-Content $f).Count` 统计行数，对 **LF-only 文件会少算**：
`registry.py` 真实 526 → 数成 489；`constraints.py` 真实 556 → 数成 455。
CRLF 文件（如 `ir.py`）两者一致，所以当轮没露馅。
**铁律：行数一律用 Python `splitlines()` / `count('\n')`，不用 PowerShell `Get-Content`。**

### 5.3 对 v1 建议的自我修正

| v1 建议 | v2 修正 |
|---|---|
| "C3 不建议做（收益≈0）" | **不能做** —— 不是收益问题，是违反 IR 判等不变式 |
| "C5 建议 B（不改）或 A（`_build` 通用报错）" | 已按 A 落地，且**不特判 cs_**；原"1D 入口抛 `DSLSecurityError`"是错的（异常族语义不符） |
| "D1 只是文档日期" | 实际波及 **13 处代码注释**，外部 AI 的半修复造成 `signals/v5/expression.py` 文件内两个日期并存 |

---

## 6. 验证基线（当前实测，2026-10-22）

| 套件 | 结果 |
|---|---|
| `utils/ast/v4` | **34/34** |
| `utils/ast/v3` | **52/52** |
| `utils/gp/v53` | **46/46** |
| `utils/mcts/v3` | **44/44** |
| `factor/v61` | **18/18** |
| `utils/search`（架构守卫） | **14/14** |
| `utils/search/test_sampling_keys` | **12/12** |
| `utils/gp/v52b` | **25/25** |
| **合计** | **245 passed**；lints 0 |

**键形零变化对拍**（一期核心承诺）：928 条语料（gt191 / wq101 / alpha158 / basic）
→ 477 条可解析 → 476 条走旧路径 → **476/476 键逐位相同、0 条不同**；
唯一旧实现崩点 `cs_quantile(..., 'linear')` 现可用。

**复核补丁（2026-10-22，外部评估指出）**：`-0.0` 与 `0.0` 在 IR 判等（`==`/hash 均相同）
但 `repr(-0.0)='-0.0'` ⇒ `CLOSE * -0.0` 与 `CLOSE * 0.0` 键分叉，违反硬不变式。
已在 `const_semantic_token` 归一（`-0.0 → 0.0`）并补两条断言（v4 不变式 + keys 同键），
**keys 9 → 10、全量 239 → 240**。

**行为差异清单（三项，均符合预期）**：
1. 1D 求值遇字符串常量：`ValueError: could not convert string to float` → `DSLParamError: …仅用于 2D 面板语义`
2. `structural_key` 常量口径（二期）：`True ≡ 1 ≡ 1.0` 统一为 `CONST_1.0`、`-0.0 ≡ 0.0`、str 带引号且不截断；int 常量形如 `CONST_20.0`（原 `CONST_20`）。
   影响**进程内**结构去重/相似度/频繁子树（不落盘，无迁移成本）；`diversity` 标签同步统一。
3. 新增 `values.py` 与 7 条用例（v4 K 组 2 + v3 1 + keys 5）；数值/面板/VM 全路径无变化（golden + VM parity 全绿）

---

## 7. 仍待办

| 项 | 说明 | 建议 |
|---|---|---|
| ~~二期：`structural_key` / `diversity._label`~~ | ✅ **已完成（2026-10-22）**：两者改调 `const_semantic_token`，`True≡1≡1.0`、`-0.0≡0.0` 同键/同标签，`Const('1')` 与 `Const(1)` 不再相撞；4 位粗化语义保留 | 新增 2 条不变式用例；全量 240 → 242（后续 +3 条版本独立守卫 = **245**） |
| ~~D1 残留 13 处~~ | ✅ **已完成（2026-10-22）**：13 处 `2026-10-06 波一迁移` 全部改为 `2026-10-07`（提交 `f4cedb4` 实际日期），代码内 0 残留 | 与 `signals/v5/expression.py:5` 口径统一 |
| ~~D3 残留 1 处~~ | ✅ **已完成**：`signals/AI.md:390` 改为「全部注册原语 + 宏 + 临时注册（权威见 `FUNC_REGISTRY`）」，不再写死数字 | — |
| **`Const` 构造期校验（可选）** | `Const(None)` 能构造，直到投影期才报错 | 若要"边界即契约"，在 `__post_init__` 拒绝非 4 类值（会引入 TypeError，需拍板） |

---

## 8. 结论

- **外部 AI 的 P1 修复成立**：缺陷真实、可达、实现正确；其"只修一个点"的局限由一期补齐。
- **初版评估是症状级**：C1–C5 逐条打补丁，掩盖了"值域投影无单一出口"的结构问题；v2 已改为根因方案。
- **一期+二期已落地**：6 个消费点全部收口到 `values.py`，键形/结构键口径统一，245 项回归全绿。
- **C3 必须维持现状**（`#1.0` 合并 True/1/1.0）——这是 IR 判等的直接推论，不是风格选择。
- **剩余风险集中在仓库级遗留**：顶层 `surgery.py`（零消费）/ `signature.py`（仅 llm）/ `constraints.py`（维护版）的处置，以及 v3 的退出条件（均需拍板）。
