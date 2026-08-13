"""
utils/gp/v51/__init__.py — GP v51 公开 API
=============================================================================
[新增] 2026-08-10 基于 MCTS v2 模块化模式重构 GP v5：
  - 策略模式注入：Selection / Crossover / Mutation / Evaluator / QuickFilter
  - 可选功能独立类：IslandManager / MotifLibrary / StagnationDetector
  - 状态管理收敛：BestTracker / DirectionTracker / PopulationManager
  - 薄引擎约 300 行（vs v5 的 1152 行），DI 构造一切
"""
from .config import EvolutionConfig, Individual
from .engine import GPEngineV51

__all__ = ['GPEngineV51', 'EvolutionConfig', 'Individual']
