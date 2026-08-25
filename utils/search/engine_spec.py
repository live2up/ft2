"""
utils/search/engine_spec.py — 引擎插件协议（SearchEngine + IndividualLike）
=============================================================================
[新增] 2026-08-25 统一引擎对外形状，orchestrator 据此消除硬编码分支。
[新增] 2026-08-25 基础协议层：构造参数分类规范 + IndividualLike 最小接口。

定位：
  这不是新契约，是契约1/2的消费侧协议——定义"一个搜索引擎长什么样"。
  GP v51 和 MCTS v2 已满足此形状，本协议只做正式声明。

协议要求：
  run()                           — 执行搜索（无返回，状态存引擎内）
  to_search_report(metric)        — 产出契约2 SearchReport
  best()                          — 返回全局最优个体/节点
  top(k)                          — 返回前 k 个个体/节点

设计原则：
  - 只约束"调用形状"，不约束内部实现
  - 引擎内部架构（种群/树/图）自由选择
  - 新增引擎实现此协议即可接入 orchestrator 接力

=== 基础协议：构造参数分类规范 ===

所有引擎构造参数按 5 个类别分组，顺序固定：

  1. 评估管道（契约3，必须）
     evaluator, fitness

  2. 搜索空间（引擎专属，必须）
     GP: tree_config=  /  MCTS: action_config=
     命名规则: {scope}_config=，引擎专属，不跨引擎统一

  3. 可替换策略（Protocol，可选，None=默认）
     selection=, constraint_manager=, crossover=, mutation=,
     quick_filter=, subtree_monitor=, cache=

  4. 状态管理器（Protocol，可选，None=默认）
     best_tracker=, archive=, diversity=

  5. 运行参数（值类型，可选）
     config=, seeds=, metric=, random_seed=

命名规则：
  - 策略组件: 组件名= (小写蛇形，与 Protocol 名对应)
  - 可选功能: xxx_manager= / xxx_library= / xxx_detector= (传 None = 关闭)
  - 约束:    constraint_manager= (两引擎统一)
  - 种子:    seeds= (契约1 统一, List[SeedSpec])
  - 评分标签: metric= (契约2 统一, 不透明字符串)
  - 随机种子: random_seed= (统一构造参数, 优先级 > config.seed)

配置 dataclass 规范：
  - 只装"值参数"（int/float/bool/str），不装 Protocol/函数
  - dataclasses.asdict() 可安全序列化（用于 SearchReport.config）
  - 引擎专属字段自由扩展，不跨引擎统一

meta dict 键约定：
  SeedSpec.meta:
    - lineage: dict (parent/depth/out_degree/generation, §2.9)
    - signature: str (结构签名, 可选)
  ExpressionRecord.meta:
    - generation: int (创建时代数)
    - is_seed: bool (是否种子节点)
    - visits: int (MCTS 访问次数, MCTS 专属)
    - outdegree: int (出度, MCTS 专属)
  SearchReport.config:
    - dataclasses.asdict(engine_config) 快照
"""
from typing import Any, List, Optional, Protocol, runtime_checkable

from .report import SearchReport


# ============================================================
# IndividualLike — 引擎产出个体的最小接口
# [新增] 2026-08-25 基础协议：orchestrator 和 archive 只依赖这三个字段
# GP v51 Individual 和 MCTS v2 MCTSNode 都已满足
# ============================================================

@runtime_checkable
class IndividualLike(Protocol):
    """引擎产出个体的最小接口。

    orchestrator 的 _dedup_top() 和 archive 的 register 只依赖这三个字段，
    不感知引擎内部结构（Individual 的 age/tree 或 MCTSNode 的 visit_count/Q_value）。
    """

    expression: str    # 表达式字符串（可读，用于接力/去重/归档）
    fitness: float     # 评估分数（-999=未评估）
    depth: int          # 深度/代数（用于谱系记录）


# ============================================================
# SearchEngine — 搜索引擎插件协议
# ============================================================

@runtime_checkable
class SearchEngine(Protocol):
    """搜索引擎插件协议：统一对外接口。

    实现者：
      - GP v51: GPEngineV51
      - MCTS v2: MCTSEngine
      - 未来引擎：实现此协议即可接入 orchestrator

    约定：
      - 构造参数接收 evaluator + fitness + seeds + metric（契约1/2/3 统一注入）
      - run() 后状态存引擎内，通过 best()/top()/to_search_report() 查询
      - 不持有 data（由 evaluator 闭包，契约3 收敛）
      - best()/top() 返回的对象满足 IndividualLike 协议
    """

    def run(self) -> None:
        """执行搜索主循环。状态存引擎内。"""
        ...

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 SearchReport（统一输出，供接力/落盘/比较）。"""
        ...

    def best(self) -> Optional[IndividualLike]:
        """返回全局最优个体/节点。无结果返回 None。"""
        ...

    def top(self, k: int = 5) -> List[IndividualLike]:
        """返回前 k 个个体/节点。"""
        ...
