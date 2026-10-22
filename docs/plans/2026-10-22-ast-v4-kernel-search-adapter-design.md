# AST v4 最小核 + search 适配层 设计稿

> 2026-10-22 用户拍板：按方案 C 一步到位实施，抛弃历史包袱。三个断代点均已确认。

## 背景与问题

历史债务模式：「消费端缺什么 → v4 临时加函数」（案例：get 补回 / const_data_sites /
Hole·COMMUTATIVE_OPS 先直取后转正 / SampleSpace 落 v4 的 D7 翻转），契约面被动膨胀
69→48→42。结构根源：v4 唯一出口承受全部消费端演进压力。

调查中新发现的架构倒挂：gp/v53（v4 原生）经 `constraints.resolve_scope` 间接依赖
**v3.registry**（`constraints.py:792-796` 惰性 import）——主力引擎依赖维护版引擎。

## 分层原则（一根尺子）

**v4 核 = 只装"与 IR 表示层同变化轴"的东西**：IR 变了它必须跟着变的留核；
只有搜索引擎消费、随搜索策略演进的下沉 `utils/search`。

- 手术（get/sites/param_sites/const_data_sites/replace/simplify）**留核**：
  路径寻址是 D1 表示层决策的一部分，surgery 是 IR 编辑代数（纯函数、无策略）。
- 采样（SampleSpace/slot_const）、签名键族（canonical_key/subtree_keys +
  mcts structural 族）、范围链（ScopeSpec 族）**下沉 search**。

## v4 核名单（42 → 38）

- CONTRACT_CALLS 17：parse_expression, expr_str, eval_panel,
  walk, depth, node_count, same,
  get, sites, param_sites, const_data_sites, replace, simplify,
  make_var, make_const, ScopeFacts, Expression
  （-canonical_key, -subtree_keys, -SampleSpace, -slot_const 下沉；mask 出契约面、
  函数保留在 surgery 子模块）
- CONTRACT_EXTENSIONS 6：不变（register/unregister ×3）
- CONTRACT_DECLS 15：is_valid_variable, Node, Var, Const, Call, Hole,
  BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME, COMMUTATIVE_OPS,
  DSLError, ScopeError, **+ OPERATORS**（算子元数据随表示层发布，
  灭 gp/v53 `_OP_ARITY` 双源）

## search 适配层（4 个新模块）

| 模块 | 内容 | 来源 |
|---|---|---|
| `search/sampling.py` | SampleSpace + slot_const | v4/space.py 整体迁入（删） |
| `search/keys.py` | canonical_key / subtree_keys + 统一键族（收拢 mcts structural 族） | v4/signature.py 迁入（删）+ mcts/v3/ops.py |
| `search/scope.py` | 范围链（ScopeSpec/CategoryScope/PrimitiveScope/resolve_scope/weights_to_scope_spec/fields_to_scope_spec/narrow_by_variables），**事实源改注入式** | constraints.py 范围链迁出；该文件只剩约束器族（供维护版 v52/v52b） |
| `search/scope_adapter.py` | default_scope_spec + to_flat_pool 双生子合并 | 删 gp/v53、mcts/v3 两份 |

## 顺手清偿的挂账

1. orchestrator.py `_canonicalize_key` 私有名 → search/keys.py
2. diversity.py IR 化（绑 Python ast + SubtreeHasher → v4 IR），mcts 挂账①
3. gp/v53 接线 const_data_sites（"常量进数据位"同族欠债）
4. mcts/v3 头注释过时修正；registry.py FUNC_REGISTRY 兼容别名硬删除

## 断代声明（用户已确认）

1. **D7 再翻转**：SampleSpace 下沉 search（10-08 拍板落 v4 的偏离再翻转）；
   模块搬家不改逻辑，rng 顺序不变。
2. **键族断代**：canonical_key 实现不变键值不变；mcts structural 键族收拢后
   键形变（进程内缓存不落盘，影响为零）。
3. **diversity IR 化断代**：Jaccard 键变（运行时行为不落盘）。

## 消费端迁移

- factor/v61：生产零改动（Expression/eval_panel 在核）；测试 canonical_key 改 import
- gp/v53、mcts/v3：手术/事实/IR 类型 import 不动；采样/键族/范围链改 import search；
  删各自 scope_adapter.py 与 `_OP_ARITY`
- gp/v52·v52b（维护版）：constraints 范围链 import 改 search.scope；约束器族不动

## 验证

全套回归（v4 守卫更新 / gp/v53 / mcts/v3 / factor/v61 / search / v52b / v3）
+ 新增分层守卫（消费端零 constraints 直取、search 不 import gp/mcts/factor）
+ build_experiment(gp_v53 + factor_v61) 端到端冒烟。

---

## 实施结果回写（2026-10-22，落地后补记）

**本文 §"v4 核名单（42 → 38）"是设计与拍板时的目标值，实施后实际为 41 名**（后续 4.2 常量值域收口 +1 = **42**），差额来自三处
实施期修正（均已随代码 + 守卫冻结，**以 `utils/ast/v4/__init__.py` 为准**）：

| 项 | 设计值 | 落地值 | 原因 |
|---|---|---|---|
| `CONTRACT_CALLS` | 17 | **18** | +`expand_macro`：键族迁出后 `search/keys` 需宏展开语义，宏展开必须走 v4 唯一出口（否则 search 侧私取 `parse` 子模块名） |
| `CONTRACT_DECLS` | 15 | **17** | +`Slot`（`search/sampling` 的类型标注与槽读取）+ `py_scalar`（IR 值域归一，采样层跨包消费） |
| 合计 | 38 | **41** | 三表 18 + 6 + 17 |

另：`mask` 按计划出契约面（函数留 `surgery` 子模块）；`FUNC_REGISTRY` 兼容别名硬删除；
diversity IR 化、orchestrator 键族切换、gp/v53 `_OP_ARITY` 双源与 `const_data_sites` 欠接线四条挂账全部清偿。
