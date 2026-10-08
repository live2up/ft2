"""
utils/mcts/ — MCTS 树搜索引擎（价值驱动的路径搜索，与 GP 互补——GP 宽探索，MCTS 深挖掘）

版本状态（2026-10-08 更新）:
  · v3 = **主力**（`utils/mcts/v3/`，ast v4 原生：frozen IR + 路径寻址手术
    + SampleSpace 采样 + ScopeFacts 验证闸；组件可替换架构——
    动作/选择/签名/多样性/监控/缓存/最优追踪全 Protocol 化，
    另有 prior_fn / partial_scorer / forest_policy 三个论文对照挂点；
    回归 40 项全绿，断代声明与模块分工见 `v3/__init__.py` 头注释）
  · v2 = **转维护**（对照基线与回退路径：绑 ast v2 + surgery 私有名，
    既有调用继续可用、缺陷可修，不再接收新功能/新消费端）
  · v1 = 冻结只读（复现历史成果）

文献基础:
  AlphaJungle (2505.11122), AlphaCFG (2601.22119), AlphaPROBE (2602.11917)
  —— 论文方法 → v3 组件映射见
  `.trae/documents/mcts-v3-astv4适配方案.md` §4.3

架构定位:
  gp/v53   → 宽探索（找种子）
  mcts/v3  → 深挖掘（对种子深度优化；与 v53 同为 v4 键形，relay 可互喂）

拆分模式（对齐 utils/gp）:
  utils/mcts/v3/       ← 纯搜索算法（零评估依赖，evaluator/fitness 注入）
  factor/v6            ← 纯评估硬件（make_evaluator_ir 收 v4 IR Node）
"""
