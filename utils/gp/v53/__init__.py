# -*- coding: utf-8 -*-
"""
utils/gp/v53/__init__.py — GP v53 公开 API（**ast v4 原生**；**2026-10-08 v9 起为 GP 主力**）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b` 的组件化架构为蓝本重建，消费端
  改绑 **ast v4**（frozen IR + 路径寻址纯函数手术 + `SampleSpace` 采样）。
[定位] 2026-10-08 v9 用户拍板：v53 **转入主力**，`gp/v52b` 转维护（用户同日
  亦将 ast v4 转为主力）——故本次 AST 与 GP 主力**首次同代**（v4 + v53）。

── 与 v52b 的关系 ────────────────────────────────────────────────────
  · **架构同构**：薄编排器 + 全 DI（12 注入槽位）+ 构造期协议闸 + 可选组件
    （岛屿 / Motif / 停滞 / 方向追踪），组件可插拔。
  · **表示换代**：`Individual.tree` 是 v4 IR `Node`（无 `ast.Expression` 外壳）；
    树的编辑全部走"路径寻址 + 纯函数返回新树"，**零 deepcopy、零
    `fix_missing_locations`**；去重键 / 打印 / 深度 / 节点数一律取 v4 口径。
    附带收益：不可变子树**可安全共享**（精英/克隆/追踪池不再深拷贝）。
  · **断代**（用户 2026-10-08 拍板）：**不要求**与 v52b/v3 同 seed 逐位复现；
    验收 = v53 自身同 seed 可复现 + 语义正确。rng 顺序基线见
    `utils/ast/v4/AI.md` §6/§13。
  · **验证侧换代**：范围校验用 v4 `ScopeFacts.violations`（IR 原生、明确报错），
    **不再用** `constraints.ConstraintManager`（那族约束器绑 Python `ast`，
    喂 IR 会静默判非法 ⇒ 撞红线 2）。注入槽位 `constraint_manager` → `scope_facts`。
  · **定位**：v53 = GP **主力**；v52b **转维护**（保留作对照基线与回退路径，不删除，
    既有调用继续可用、缺陷可修，不再接收新功能/新消费端）。

── 依赖纪律 ──────────────────────────────────────────────────────────
  v53 依赖：`utils.ast.v4`（经顶层契约面）+ `utils.ast.constraints`（范围解析，
  IR 无关）+ `utils.ast.core`（版本中立分类集）+ `utils.search`（七契约）。
  **不依赖**：v2 / v3 引擎、`utils/ast/surgery.py` 私有名、`v4/<子模块>` 内部件。

── 命名独立（2026-10-08）────────────────────────────────────────────
  用户口径：**v53 是 v4 原生断代引擎，命名规范不受 ast v3 影响**（与同日
  ast v4 的"命名独立于 v3"同源拍板）。
  ① **去掉 v4 侧导入名的版本前缀别名**（6 文件 39 处：`_v4_` 字面 38 处 +
     `config.py` 的 `_node_count` 1 处；复现 `git grep -o "_v4_" HEAD --
     "utils/gp/v53/*.py"`）：原为"v3 / v4 并列
     区分"时代的写法（`expr_str as _v4_expr_str`、`sites as _v4_sites` …）。
     v53 只有一个 AST 后端 ⇒ 前缀失去指代对象，改直取原名。
     撞车处置（唯一一处）：`evaluator.evaluate_individual` 的局部计数
     `node_count` → `n_nodes`（否则遮蔽模块级导入名 ⇒ UnboundLocalError）。
  ② **删 `population.py` 精英配额的 v5 残留死兜底**：原读
     `getattr(ind, '_sig', '')`，而 `Individual`（本包 dataclass）无该字段、
     全库无人赋值 ⇒ 恒 `''`、分支永不改变结果。`tracking.py` 的同源兜底
     已先行去掉，此处是**漏掉的第二处**。
  ①②皆**纯重命名 / 死码清理，行为零变化**（v53 回归 35 项锁定；v53 断代后
  "同 seed 可复现"基线不受影响）。

── 参数命名规范（2026-10-08 终版，用户定案："描述现状，不是改造令"）──
  **参数名跟类型走** —— 一个名字在 v53 全引擎只有一种类型含义：
  · `cfg`        = TreeGenConfig（tree_gen 全家 + operators 协议）；
                   engine 注入槽/属性全称 `tree_config`
  · `config`     = EvolutionConfig（population.next_generation /
                   selection_for_config）；engine 侧 `evo_config`
  · `user_cfg`   = 未归一化入参（_random_tree_explore，归一化前）
  · `individual` = 签名与协议参数（全称）；`ind` 仅限**函数体内**循环简写
  · `gen`        = 当前代索引（控制流）；`generation` = Individual 的
                   出生代建档字段 —— 两个语义，不混用
  · `parent1`/`parent2` = 交叉亲本；`population` 签名全称、体内简写不限；
                   `fitness`（单值）/ `fitnesses`（数组）
  · `expr_text`  = 表达式文本形参；`expression_str` = 存档字段
                   （协议别名属性 `expression`）
  · 树/槽/路径/手术/预算的命名与 ast v4 同表 —— 见 `utils/ast/v4/AI.md` §4
  **豁免清单（存量容忍，不构成待办；仅函数因其他原因被改时顺手对齐，
  不专程开重命名轮次）**：island.migrate / motif.update 的 `current_gen`
  （其余全线 `gen`）；tracking._sig_of/_add_to_pool/_touch_global 与
  population._record_scope_outside 的签名 `ind`；tree_gen._mode_filtered_groups
  的 `gw`。

── 模块分工 ──────────────────────────────────────────────────────────
  config          个体（IR 树）/ 树生成配置（范围声明 + 解析缓存）/ 进化参数
  ops             IR 算子构造器 + 位点筛选（取代 v52b tree_ops 的父指针映射）
  tree_gen        随机造树（含探索通道）+ 4 种变异（纯函数路径寻址）
  operators       交叉 / 变异流水线（深度预算 + 后置校验两道守卫）
  population      初始化 + 代际更替 + 评估编排 + 范围校验（ScopeFacts）
  tracking        BestTracker（签名去重）/ DirectionTracker（方向报告）
  motif           高频子结构库（`expr_str` 提子树）
  selection/island/stagnation  纯标量策略（自 v52b 原样搬入）
  evaluator       QuickFilter / Evaluator·Fitness 协议 / 两段式评估编排
                  〔契约·2026-11-16〕**分数符号假设**：fitness 不保证为正
                  （接费后负分占 50%，见 factor/AI.md）。本模块 parsimony 与
                  aurora 归档门槛均已符号感知：正分走原乘法（逐位不变），
                  负分走加法惩罚（模板 `score*(1+p)` / `w+0.05*|w|`）。
                  零分是合法分数，仅 `None` 表示未评估
                  （`x.fitness if x.fitness is not None else -999.0`）。
                  新增任何乘性缩减/阈值算子前，必须先确认负分域方向正确。
  engine          GPEngineV53 薄编排器

── 可选策略件（**不进契约面**，深层导入 `from .aurora import ...`）──────────
  aurora          [新增] 2026-10-11 AURORA 算法组件（gp v6 组件化融入）：
                  FactorEncoder / BehaviorRegistry / AuroraArchive(DNS) /
                  AuroraPopulationManager(稳态 PopulationStrategy)。
                  落地"统一维护一个 GP 引擎、特色算法靠组件组合"的拍板。
"""

from .config import EvolutionConfig, Individual, TreeGenConfig
from .island import IslandStrategy, IslandManager
from .motif import MotifStrategy, MotifLibrary
from .stagnation import StagnationStrategy, StagnationDetector
from .tracking import (BestTrackerProtocol, DirectionTrackerProtocol,
                       BestTracker, DirectionTracker)
from .population import PopulationStrategy, PopulationManager
from .selection import (SelectionStrategy, TournamentSelection,
                        LexicaseSelection, selection_for_config)
from .operators import (CrossoverOperator, MutationOperator,
                        DefaultCrossoverOperator, MutationPipeline)
from .evaluator import (QuickFilter, Evaluator, Fitness, RegexQuickFilter,
                        evaluate_individual)
from .engine import GPEngineV53

__all__ = [
    'GPEngineV53', 'EvolutionConfig', 'Individual', 'TreeGenConfig',
    # ── 注入契约面：12 槽位协议（调用方经顶部即可拿到"注入契约"本身）──
    'Evaluator', 'Fitness', 'QuickFilter',
    'SelectionStrategy', 'CrossoverOperator', 'MutationOperator',
    'IslandStrategy', 'MotifStrategy', 'StagnationStrategy',
    'DirectionTrackerProtocol', 'BestTrackerProtocol', 'PopulationStrategy',
    # ── 默认实现 ──
    'TournamentSelection', 'LexicaseSelection', 'selection_for_config',
    'DefaultCrossoverOperator', 'MutationPipeline', 'RegexQuickFilter',
    'IslandManager', 'MotifLibrary', 'StagnationDetector',
    'BestTracker', 'DirectionTracker', 'PopulationManager',
    # ── 评估编排（契约3 两段式的落点，调用方自建 fitness 时需要）──
    'evaluate_individual',
]
