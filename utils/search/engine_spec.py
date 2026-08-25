"""
utils/search/engine_spec.py — 引擎插件协议（SearchEngine）
=============================================================================
[新增] 2026-08-25 统一引擎对外形状，orchestrator 据此消除硬编码分支。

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
"""
from typing import Any, List, Optional, Protocol, runtime_checkable

from .report import SearchReport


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
    """

    def run(self) -> None:
        """执行搜索主循环。状态存引擎内。"""
        ...

    def to_search_report(self, metric: str = '') -> SearchReport:
        """产出契约2 SearchReport（统一输出，供接力/落盘/比较）。"""
        ...

    def best(self) -> Any:
        """返回全局最优个体/节点。无结果返回 None。"""
        ...

    def top(self, k: int = 5) -> List[Any]:
        """返回前 k 个个体/节点。"""
        ...
