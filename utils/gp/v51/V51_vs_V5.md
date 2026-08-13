"""
GP v5 vs v51 架构对比
=====================
[新增] 2026-08-10 对齐 MCTS v1→v2 的模块化改造，展示 GP v51 设计方案。

对比维度
--------
| 维度               | v5 (当前)                                    | v51 (提议)                                    |
|--------------------|----------------------------------------------|-----------------------------------------------|
| 引擎行数           | 1152 行，34 方法                             | ~300 行，15 方法                              |
| 架构模式           | 单体类，所有逻辑在 GPEngine 内               | 薄编排器 + DI，组件各自独立                   |
| 加新选择算法       | 改 _select_parent 的 if/elif + 加属性         | 实现 SelectionStrategy 协议，注入             |
| 替换评估器         | 需要继承/重写 _evaluate_individual           | 实现 Evaluator 协议，注入                     |
| 关闭 Island        | 改 if 分支 + 检查 num_islands==1             | 不传 IslandManager 或 num_islands=1           |
| 约束检查           | _quick_filter 正则 + 评估时 NaN 检查          | 注入 ConstraintManager（SEMANTIC 级）          |
| 方向追踪           | inline engine 方法                           | DirectionTracker 独立类                       |
| Motif 库           | inline engine 方法                           | MotifLibrary 独立类                           |
| 停滞检测           | inline engine 方法                           | StagnationDetector 独立类                     |
| 测试友好           | 必须构造完整引擎                             | 可独立测试每个组件                             |
| 代码复用           | v5/v6 各自的 engine.py                        | 共享 selection / evaluator / operators 等      |
| 集成 constraints   | 需要大改 engine                              | 注入 constraint_manager 即可                   |

文件结构对比
------------
v5:
  engine.py  (1152 lines, 34 methods)
  config.py  (TreeGenConfig + Individual)
  tree_gen.py
  cache.py

v51:
  engine.py           (~300 lines)   ← 薄编排器
  config.py           (EvolutionConfig + 复用 v5 Individual/TreeGenConfig)
  selection.py         ← 新：策略协议 + Tournament/Lexicase
  evaluator.py         ← 新：Evaluator/QuickFilter 协议 + 默认实现
  operators.py         ← 新：CrossoverOperator/MutationOperator 协议 + 默认
  population.py        ← 新：种群管理
  tracking.py          ← 新：BestTracker + DirectionTracker
  motif.py             ← 新：MotifLibrary（可选）
  island.py            ← 新：IslandManager（可选）
  stagnation.py        ← 新：StagnationDetector（可选）
  tree_gen.py          → 从 v5 引入（不变）
  cache.py            → 从 v5 引入（不变）

核心设计决策（对照 MCTS v2）
-----------------------------
1. Selection Strategy（对齐 MCTS v2 SelectionStrategy）
   - v5: if/elif 在 _select_parent 中
   - v51: SelectionStrategy 协议 → TournamentSelection | LexicaseSelection | 自定义
   - MCTS v2: SelectionStrategy 协议 → BayesianUCB | StandardUCB | PUCT

2. BestTracker（对齐 MCTS v2 BestTracker）
   - v5: engine.best_individual + manually managed
   - v51: BestTracker 类（global_best + best_pool + sig dedup）
   - MCTS v2: BestTracker 类（global_best + best_pool）

3. 可选组件 DI（对齐 MCTS v2 的可选缓存/去重）
   - v5: 所有功能都在引擎内，无关闭/替换机制
   - v51: IslandManager / MotifLibrary / StagnationDetector 通过传参控制
   - MCTS v2: SimpleFitnessCache / FrequentSubtreeMonitor 通过传参控制

4. Config 分离（对齐 MCTS v2 EngineConfig vs ActionConfig）
   - v5: 混合 dict + 属性
   - v51: EvolutionConfig (进化参数) + TreeGenConfig (AST 参数，复用 v5)
   - MCTS v2: EngineConfig (搜索参数) + ActionConfig (操作参数)

不建议拆分的内容
----------------
- tree_gen.py: 已经独立，保持
- cache.py: 已经独立，保持
- 约束检查: 注入约束管理器，不走独立策略（约束级别太多，一个实例就够了

兼容性
------
- v51 完全兼容 v5 的 TreeGenConfig / Individual（直接复用）
- v51 的 EvolutionConfig 是 v5 散落参数的 struct 化
- v51 引擎的 run() 返回格式与 v5 保持一致
- v5 的探索脚本迁移成本 = 改 import + 调参方式改为 dataclass
"""
