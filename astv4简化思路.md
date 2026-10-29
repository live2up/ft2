# AST v4 / 搜索适配层 · 简化思路（只读提案，未改任何代码）

> 生成日期：2026-10-29 ｜ 性质：**只读评估 + 删除影响面清单**，供用户拍板
> 依据：实测代码（`utils/ast/v4/`、`utils/search/scope.py`、`scope_adapter.py`、`sampling.py`）+ 全库 grep 调用点
> 配套：`docs/archive/astv4修正评估_归档20261022.md` §8（化繁为简的"最后一公里"已落地 `from_scope`）

---

## 0. 一句话结论

**"能不能更简" = 能。但对象不是 v4 核，而是 `scope.py` 里几处"当年为通用性预留、今天零真实消费"的历史沉淀。**
预计**净减约 150–170 行 + 少 2 个概念**，不碰任何核心解析语义、不改数值、不破冒烟基线。
按项目自身铁律「每个能力绑定一个真实消费方才启用」（R-d），这几处本就不该占位。

---

## 1. 先把"复杂"分层，避免误拆

| 层 | 现状 | 判断 | 动作 |
|---|---|---|---|
| v4 核 | 13 模块 / ~3,626 行 / 契约面 41 名 | **已足够简**（一路减法：to_tokens/to_ast/swap/prune/evaluate/make_call/Hole 均已删或降级） | **不动** |
| `search/scope.py` 解析主干 | `resolve_scope` 六步链 | **必要复杂度**（删任一步 = 放宽边界 → 静默算错，撞红线2） | **不动** |
| `search/scope.py` 历史预留件 | `fields_to_scope_spec` / `custom_groups` + `grouped()` / `describe_scope` 频率段 | **真冗余**（超集重复 / 零真实消费） | **建议删/收（本文重点）** |
| `scope_adapter.py`(134) | 版本锚工厂 + `to_flat_pool` | 已是双生子合并后的最薄形态，有真实消费 | **不动** |

---

## 2. 删除项清单（按收益 / 风险排序）

### 删除项 A：`fields_to_scope_spec`（~115 行，重复实现）

- **事实**：`scope.py:620-621` 与 `:745` 自陈「`weights_to_scope_spec` 是统一超集」——后者表达能力严格覆盖前者。
- **真实消费方**：全库**仅 1 处** —— `utils/mcts/v3/config.py:198`（MCTS 的 fields 路径）。
- **等价迁移**：`fields_to_scope_spec(category_weights=X, func_weights=Y)` 可用
  `weights_to_scope_spec` 的组语法等价表达：
  - `category_weights={'volatility':20}` + `func_weights={'volatility':{'natr':3}}` ⇔
    `weights={'volatility': ({'natr':3}, 20)}`；
  - 只给 `func_weights`（扁平分类权重 = 组内权重和）⇔ 同组语法给 `(成员, 权重和)`。
- **改法**：在 `mcts/v3/config.py` 里加一个**私有**的 `_fields_to_weights()` 小翻译（≈15 行，把 `category_weights`/`func_weights` 两个字段拼成组语法 dict），取代对 `fields_to_scope_spec` 的依赖；然后删除 `scope.py` 里的 `fields_to_scope_spec` 与 `__all__` 中的名字。
- **净减**：−115 +15 ≈ **−100 行**；少 1 个公共概念。
- **风险点**：MCTS `ActionConfig` 的 `category_weights`/`func_weights` **对外字段保持不动**（只是内部翻译改由一层完成）；需保证 `fields_to_scope_spec` 里那几条**报错文案**（分类权重必须为非负数 / func_weights 分类须 ⊆ category_weights）在新翻译里等价保留。
- **回归**：`mcts/v3`（44 项）需有至少 1 条覆盖 fields 路径的用例；`search/test_sampling_keys.py` 若有 fields 相关断言需同步。

### 删除项 B：`ScopeSpec.grouped()` + `custom_groups` 字段及其解析段（~35 行，零真实消费）

- **事实**（grep 实测）：
  - `grouped(` —— **0 处外部调用**（`core/analyzer.py` 里的 `grouped` 是同名局部变量，无关）。
  - `.custom_groups` —— **仅在 `scope.py` 自身**出现（字段定义 `:173` + 解析循环 `:417`）；**无任何构造方**。
  - `weights_to_scope_spec` 虽会填 `custom_groups`（`(成员容器, 数字)` 自定义组语法），但**GP/MCTS/测试里没有一处实际使用这种写法**（都用预置分类 + 单函数份额）。
- **判定**：符合 R-d「零真实消费不上」——这块是 2026-09-14 契约7 时期为"通用组"预留、至今无人用的预留能力。
- **改法（二选一，建议 B1）**：
  - **B1（推荐，彻底）**：删除 `grouped()` 类方法、`custom_groups` 字段、`resolve_scope` 的 ①c 自定义组解析段（`:411-447`）；`weights_to_scope_spec` 里自定义组分支改为**报错提示"暂不支持自定义组，请用预置分类"**。
  - **B2（保守）**：代码保留，仅在 `AI.md` / docstring 标「预留·无消费」，不进本轮删除。
- **净减**：约 **−35 行 +1 概念**（组间重叠、跨分类组这套语义整体下架）。
- **风险点**：需确认没有用户脚本依赖 `'my_pack': (['rsi','cci'], 15)` 写法（grep 已证实库内零使用；外部脚本请自查）。
- **注意**：这是**对外能力收缩**，按 AGENTS.md「必须破时」纪律，删除要 `[删除]` 注释留痕 + 迁移指引（"用预置分类或单函数份额表达"）。

### 删除项 C：`describe_scope` 的 `sampled` 频率核验段（~15 行）

- **事实**：`describe_scope(scope, *, sampled=None, ...)` 的 `sampled` 参数**全库零传参**；函数本身也**零真实调用**（仅 `scope.py` 定义 + gp/v52 一句过时注释提及）。
- **建议**：
  - 若 `describe_scope` 完全无外部调用 → **整函数可删**（保留 `ResolvedScope.summary()` 一行摘要即可）。
  - 若想保留报告能力 → 至少摘掉 `sampled` 频率核验分支（`expected_frequency` 若无其它消费方则一并评估）。
- **净减**：约 **−30 行**（整函数）/ −15 行（只摘频率段）。
- **风险点**：几乎为零（无消费方）；但 `ResolvedScope.expected_frequency` 若也仅有 `describe_scope` 一个消费者，可顺带评估是否删。

---

## 3. 明确"不建议动"的（防止过度简化）

| 部件 | 为什么不能删 |
|---|---|
| `resolve_scope` 六步解析链（~240 行） | 每步都有报错断言；删 = 放宽边界 → 静默算错，撞红线2「禁止静默算错」 |
| `RegistrySources` 注入式（无缺省锚） | C 方案核心收益：灭"gp/v53 主力依赖 v3 维护版"的架构倒挂 |
| `variables_scope` / 原则 V 变量适配 | 物理硬边界 + 冲突报错，是"显式声明不静默"的落点 |
| `narrow_by_variables` | 真实消费：`mcts/v3/config.py:215` |
| `scope_adapter.to_flat_pool` / `v4_sources` | 真实消费：gp/v53、`from_scope`、mcts/v3 |
| v4 核任何出口 | 41 名契约面 = 减法结果，再删即砍真实消费方 |

---

## 4. 汇总：简化前后对比（估算）

| 指标 | 现状 | 简化后 | 差 |
|---|---:|---:|---:|
| `scope.py` 行数 | 901 | ~730 | **−约 170** |
| scope 层公共概念 | fields_to_scope_spec / custom_groups / grouped / describe_scope(sampled) | 删 3 个公共入口 | **−3 概念** |
| `utils/search` 总行数 | ~1,700 | ~1,530 | −约 170 |
| v4 核行数 / 契约面 | 3,626 / 41 | 不变 | 0 |
| 数值 / 面板 / VM 行为 | — | **不变**（不碰解析主干与内核） | 0 |

> 精简比例不高（`utils/search` 约 −10%），但**去掉的是"看不懂在干嘛"的部件**——心智负担的下降大于行数下降。

---

## 5. 若拍板，建议的实施顺序（分步、每步全绿再走下一步）

1. **只读确认**（已完成）：本文即影响面清单。
2. **Step 1 — 删 A（最大收益、最低语义风险）**：MCTS 加私有 `_fields_to_weights` → 迁 `mcts/v3/config.py` → 删 `fields_to_scope_spec` → 跑 `mcts/v3`(44) + `search/test_sampling_keys`(23) + build_experiment 冒烟。
3. **Step 2 — 收 B**：删 `grouped`/`custom_groups` 解析段，改 `weights_to_scope_spec` 自定义组分支为报错 → 跑 `search` 架构守卫 + gp/v53(48) + mcts/v3(44) + v52b(25)。
4. **Step 3 — 摘 C**：删/瘦 `describe_scope` → 跑 search 回归。
5. **Step 4 — 文档同步**：`AGENTS.md` 契约面注记、`utils/search/__init__.py`、`utils/ast/v4/AI.md` §11、`utils/search/规范架构.md` §8 的入口名单 + 删除留痕（`[删除]` 注释 + 迁移表）。

每步都过**兼容性闸门**（`utils/search` 属受保护范围）：grep 全库调用点 → 明确报错 vs 静默错 → 回退成本。

---

## 6. 需要用户拍板的开放问题

1. **B 项自定义组**：确认是否有**库外脚本**依赖 `'my_pack': (['rsi','cci'], 15)` 这种写法？库内已零使用；若你确认没有，可彻底删；否则走 B2 保守标注。
2. **C 项 `describe_scope`**：它是调试/报告辅助，是否有你在 notebook / 实验里手调的习惯？无则整函数删，有则只摘 `sampled` 频率段。
3. **节奏**：三步分次提交（每步可回退）还是一次性一轮做完？（建议分步，风险可控）

---

## 附：本清单的证据出处

- `utils/search/scope.py`：`fields_to_scope_spec`(603–715)、`custom_groups` 解析(411–447)、`grouped()`(206–212)、`describe_scope`(865–901)、自陈超集关系(620–621 / 745)。
- `utils/mcts/v3/config.py:186-203`：`fields_to_scope_spec` 唯一真实消费点。
- grep 结论：`grouped(` 0 外部调用；`.custom_groups` 仅 scope.py 自身；`describe_scope` 仅定义处 + gp/v52 过时注释；`narrow_by_variables` 真实消费 mcts:215。
- 项目铁律：AGENTS.md R-d「每个能力绑定一个真实消费方才启用」、红线2「禁止静默算错」、核心模块改动前先讨论。
