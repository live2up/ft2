"""
utils/mcts/v2/ — MCTS 搜索引擎 v2（扁平模块，对齐 GP v5 风格）
=============================================================================

设计:
  - 引擎只做编排（select→expand→evaluate→backprop），0 业务判断
  - 通过构造参数显式注入 evaluator + fitness + selection，适配因子/择时/任意场景

与 v1 的关系:
  - v2 完全独立（不 import v1），复用代码通过"复制独立文件"实现
  - v1 保留供现有成果复现

[重构] 2026-08-06 基于 v1 事故教训：BestTracker 收敛全局最优、UCB 选择策略独立、
  场景策略（fitness/validation）归属于应用层。

[新增] 2026-08-13 遵守 utils/search 契约：
  - 契约1 SeedSpec：engine.seeds 参数直接接收 List[SeedSpec]
  - 契约2 SearchReport：engine.to_search_report(metric) 产出统一报告
  - 契约3 评估管道：evaluator(tree)/fitness.compute 已符合协议
  - 契约4 LLM 接口：引擎不感知，接力发生在编排层（SeedSpec 文件）
  - 契约5 DiversitySpec：diversity= 可选注入（相似度折扣）
  - 契约6 ExpressionArchive：archive= 可选注入（评估后自动注册）

[清理] 2026-08-25 删除旧参数兼容层（constraint_mgr/cfg_grammar/semantic_validator）。
  v2 未进入生产，只保留 constraint_manager= 新 API。
"""
from .engine import MCTSEngine
from .config import EngineConfig
from .node import MCTSNode
from .tree import MCTSTree
from .best_tracker import BestTracker
# [新增] 2026-08-25 P0+P3: 导出内部插件 Protocol
from .dedup import SubtreeMonitor
# [下沉] 2026-08-25 SubtreeHasher/FrequentSubtreeMonitor 下沉到 utils/ast/signature.py
from utils.ast.signature import SubtreeHasher, FrequentSubtreeMonitor
from .cache import FitnessCache, SimpleFitnessCache
from .actions import ActionSpace

__all__ = [
    'MCTSEngine', 'EngineConfig', 'MCTSNode', 'MCTSTree', 'BestTracker',
    # P0+P3 Protocol 导出
    'SubtreeMonitor', 'SubtreeHasher', 'FrequentSubtreeMonitor',
    'FitnessCache', 'SimpleFitnessCache',
    'ActionSpace',
]
