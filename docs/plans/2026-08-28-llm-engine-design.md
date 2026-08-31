# LLM 因子探索内核设计（utils/llm）

> 日期：2026-08-28 | 状态：实施中（第一版）
> 目标：把冻结的 `factor/v5/llm` 编译器升级为「量化专用 WorkBuddy」——L5 自治研究员（AST DSL 载体）

## 一、定位与边界

- **LLM = 第四种内核**（契约4），与 GP v51 / MCTS v2 平级，通过 `SeedSpecFile` 单向接力。
- **载体 = AST DSL 表达式**（不做代码级），语法由 `utils.ast.v2` + ConstraintManager 保证。
- **LLM 只负责"想"**（提出假设、生成表达式、读记忆决定方向），评估/记忆复用契约底座。
- **方向规划不独立成角色**——融合在 `build_round_prompt` 里（把 goal + 记忆 + avoid 喂给 LLM 自主决定方向），对齐 WorkBuddy 模式。

## 二、三个硬约束（区别于通用 agent）

1. 输出约束为 AST DSL 表达式（`parse_expression` + ConstraintManager 守门）
2. 评估是确定性硬件（`factor/v6` make_evaluator + fitness）
3. 记忆是结构化 Archive（`ExpressionRecord`，非自然语言会话）

## 三、目录结构

```
utils/llm/
├── provider.py     # LLMProvider 实现（OpenAI 兼容 / 自定义），契约4 可插拔
├── prompts.py      # 迁移自 factor/v5/llm + 原语表动态同步（grammar_spec_compact）
├── generator.py    # 迁移 LLMGenerator（generate/mutate/explain/feedback），去硬编码 client
├── memory.py       # 记忆封装：从 Archive 提取成功/失败模式，格式化为 prompt 上下文
├── engine.py       # LLMEngine 实现 SearchEngine 协议，run() 闭环
└── __init__.py
```

## 四、核心闭环（run）

```
for round in 1..max_rounds:
  1. memory.read(archive)          → 成功模式(top_k) + 失败模式(低 fitness)
  2. build_round_prompt(goal, memory, avoid)  → 方向规划内嵌
  3. provider.call()               → LLM 生成 N 个表达式
  4. parse_llm_seeds + parse_expression + ConstraintManager 过滤
  5. evaluator(tree) + fitness.compute(panel)  → 分数（v6 硬件）
  6. archive.register(ExpressionRecord, source='llm')
  7. avoid 累积（去重）
结束 → to_search_report(metric) → best_pool 落盘 SeedSpecFile 供 GP/MCTS 接力
```

## 五、目标来源（goal）

- 首版：人工传入 `goal`（A 模式，最贴近现有探索习惯）。
- 预留：`auto_goal`（B 模式，从 Archive 空白方向自动派生）后续加。

## 六、红线

- LLM 冠军不得直接进 EXPRESSIONS 扫描列表，只做参照系。
- 任何新发现必须 full 独立验证（fast/quick 只做方向筛选）。
- 防前瞻偏差（LAP）：样本内/外严格隔离，OOS 不参与门控。
- 成本预算：max_rounds × n_per_round 上限，避免无限烧钱。
