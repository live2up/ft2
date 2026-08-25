"""
ft2.factor — 因子挖掘与回测框架

版本：
  v6/ — 当前主线（纯评估硬件层，注入 utils/gp/v51 + utils/mcts/v2 搜索引擎）
  v5/ — 冻结（评估硬件 + GP/MCTS 搜索包装器，不再演进）
  v4/ — 已归档（2026-08-25，git 历史可追溯）
  v3/ — 已归档（2026-08-25，git 历史可追溯）
  v2/ — 已归档
  v1/ — 已归档（2026-05-25），只读存档

使用方式：
  from factor.v6 import make_evaluator, IndustryFitness, FacEngine     # 推荐（主线）
  from factor.v5 import FactorExpression, FacEngine, FactorLibrary      # 冻结版本

禁止跨版本依赖，归档版本（v1/v2/v3/v4）仅存于 git 历史。
"""