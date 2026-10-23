"""
utils/gp/v52b/__init__.py — GP v52b 公开 API（ast v3 原生；**2026-10-08 v9 起转维护**）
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

[独立] 2026-08-13 gp/v52b 不再依赖 gp/v5：
  - Individual / TreeGenConfig / 权重管理 → 内嵌到 v52b/config.py
  - 随机树生成 + 变异算子 → 复制到 v52b/tree_gen.py
  - 对齐 MCTS v2 的"复制独立文件"模式，v5 保留供历史成果复现

[修复] 2026-10-07 Phase A / S1-8：删除死引用。原文写"破坏性变更见
  gp/v52b/升级不兼容.md"——**该文件不存在**（v51→v52→v52b 复制 docstring
  时带入的死引用，`ls` 实测确认）。现改指向真实存在的迁移总表。

[新增] 2026-10-07 Phase A（S1）：v52b 承接《docs/archive/gp组件化演进方案.md》S1 的
  "协议面闭合"——
    · 12 个注入槽位的 Protocol 全部可 `isinstance` 校验（S1-3 补
      @runtime_checkable）；
    · 引擎构造末尾加契约闸，不符协议的注入**构造期**即显式 TypeError（S1-4）；
    · 故本文件把 12 个 Protocol 全部纳入 __all__，使调用方**只需经顶层**
      即可拿到"注入契约"本身（此前只导出 6 个，另 6 个须钻子模块）。

[定位] 2026-10-08 v9：**v52b 转入维护阶段**（用户拍板，GP 主力换为 `gp/v53`，
  后者 ast v4 原生）。
  · 保留作**对照基线与回退路径**：既有调用继续可用、缺陷可修，不删除；
  · **不再接收新功能 / 新消费端**；新代码请用 `utils.gp.v53`；
  · 绑 ast v3（v3 亦已转维护）⇒ 与 v53 有口径差异：裸默认池（v52b 按分类规模
    加权 / v53 等权）、`canonical_key` 键形、rng 断代（不与 v53 同 seed 复现）；
  · `SearchSpace` 的 `sample_call` rng 顺序仍是本引擎的同 seed 复现基线。
"""
from .config import EvolutionConfig, Individual
from .engine import GPEngineV52B
# [新增] 2026-08-25 P0: 导出内部插件 Protocol
# [调整] 2026-10-07 S1-8：补齐另 6 个协议（原只导出 6 个），形成完整注入契约面
from .island import IslandStrategy, IslandManager
from .motif import MotifStrategy, MotifLibrary
from .stagnation import StagnationStrategy, StagnationDetector
from .tracking import BestTrackerProtocol, DirectionTrackerProtocol, BestTracker, DirectionTracker
from .population import PopulationStrategy, PopulationManager
from .selection import SelectionStrategy, TournamentSelection, LexicaseSelection
from .operators import CrossoverOperator, MutationOperator, DefaultCrossoverOperator, MutationPipeline
from .evaluator import QuickFilter, Evaluator, Fitness, RegexQuickFilter, evaluate_individual

__all__ = [
    'GPEngineV52B', 'EvolutionConfig', 'Individual',
    # ── 注入契约面：12 槽位协议（S1 协议面闭合）──
    'Evaluator', 'Fitness', 'QuickFilter',
    'SelectionStrategy', 'CrossoverOperator', 'MutationOperator',
    'IslandStrategy', 'MotifStrategy', 'StagnationStrategy',
    'DirectionTrackerProtocol', 'BestTrackerProtocol', 'PopulationStrategy',
    # ── 默认实现 ──
    'TournamentSelection', 'LexicaseSelection',
    'DefaultCrossoverOperator', 'MutationPipeline', 'RegexQuickFilter',
    'IslandManager', 'MotifLibrary', 'StagnationDetector',
    'BestTracker', 'DirectionTracker', 'PopulationManager',
    # ── 评估编排（两段式契约3 的落点，调用方自建 fitness 时需要）──
    'evaluate_individual',
]
