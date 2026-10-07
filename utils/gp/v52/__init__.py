"""
utils/gp/v52/__init__.py — GP v52 公开 API（ast v3 原生）
=============================================================================
[新增] 2026-08-10 基于 MCTS v2 模块化模式重构 GP v5：
  - 策略模式注入：Selection / Crossover / Mutation / Evaluator / QuickFilter
  - 可选功能独立类：IslandManager / MotifLibrary / StagnationDetector
  - 状态管理收敛：BestTracker / DirectionTracker / PopulationManager
  - 薄引擎约 300 行（vs v5 的 1152 行），DI 构造一切

[新增] 2026-08-13 遵守 utils/search 四契约：
  - 契约1 SeedSpec：engine.seeds 参数直接接收 List[SeedSpec]（不再兼容 str）
  - 契约2 SearchReport：engine.to_search_report(metric) 产出统一报告，best_pool 可接力
  - 契约3 评估管道：v51 改为两段式 evaluator(data,tree)→面板 + fitness.compute(面板)→分数
    （2026-08-17 归位，对齐 v5 与契约3，消除 utils→factor 反向依赖，见升级不兼容.md）
  - 契约4 LLM 接口：引擎不感知，接力发生在编排层（SeedSpec 文件）

[独立] 2026-08-13 gp/v52 不再依赖 gp/v5：
  - Individual / TreeGenConfig / 权重管理 → 内嵌到 v51/config.py
  - 随机树生成 + 变异算子 → 复制到 v51/tree_gen.py
  - 对齐 MCTS v2 的"复制独立文件"模式，v5 保留供历史成果复现

  破坏性变更见 gp/v52/升级不兼容.md。
"""
from .config import EvolutionConfig, Individual
from .engine import GPEngineV52
# [新增] 2026-08-25 P0: 导出内部插件 Protocol
from .island import IslandStrategy, IslandManager
from .motif import MotifStrategy, MotifLibrary
from .stagnation import StagnationStrategy, StagnationDetector
from .tracking import BestTrackerProtocol, DirectionTrackerProtocol, BestTracker, DirectionTracker
from .population import PopulationStrategy, PopulationManager

__all__ = [
    'GPEngineV52', 'EvolutionConfig', 'Individual',
    # P0 Protocol 导出
    'IslandStrategy', 'IslandManager',
    'MotifStrategy', 'MotifLibrary',
    'StagnationStrategy', 'StagnationDetector',
    'BestTrackerProtocol', 'DirectionTrackerProtocol',
    'BestTracker', 'DirectionTracker',
    'PopulationStrategy', 'PopulationManager',
]
