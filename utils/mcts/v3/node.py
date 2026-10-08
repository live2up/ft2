# -*- coding: utf-8 -*-
"""
utils/mcts/v3/node.py — MCTS 树节点数据结构（ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3：自 v2 node.py 搬运，语义不变。两处表示层差异：
  · `tree` 是 **v4 IR `Node`**（v2 是 `ast.Expression`，带 `.body` 外壳）
    —— 求值/手术/签名一律直接消费 IR，不再拆壳；
  · 新增 `is_partial`（Hole-ready 骨架）：含洞树（部分表达式）标记，
    引擎据此分派——默认跳过真实评估，注入 `partial_scorer` 后打先验分；
    部分表达式**不进最优池/监控/归档**（不是完整因子）。
"""

from dataclasses import dataclass, field
from typing import Optional, List

from utils.ast.v4 import Node


@dataclass
class MCTSNode:
    """MCTS 树节点 = 一个表达式（v4 IR）

    生命周期:
      创建 → expand 产生子节点 → evaluate 计算 fitness → backpropagate 更新统计
    """

    # ── 表达式核心 ──
    expression: str                          # 表达式字符串（expr_str 口径）
    tree: Node                               # v4 IR 树（无 .body 外壳）
    fitness: float = -999.0                  # 评估后的 fitness（-999 表示未评估）

    # ── MCTS 统计 ──
    visit_count: int = 0                      # 被访问次数（反向传播累计）
    total_value: float = 0.0                  # 累计价值总和
    reward_history: List[float] = field(default_factory=list)

    # ── 树结构 ──
    parent: Optional['MCTSNode'] = None
    children: List['MCTSNode'] = field(default_factory=list)
    edge: Optional[str] = None                # 从父到本节点的动作名

    # ── 元信息 ──
    depth: int = 0                           # 树深度（根=0）
    is_seed: bool = False                    # 是否是种子节点
    generation: int = 0                      # 创建时的代数
    # [删除] 2026-10-09 `expression_str` 死字段：写两次（tree.py 构造处）、
    #   全库零读取；表达式文本以 `expression` 为唯一字段（IndividualLike
    #   协议口径）。需要现算文本时用 v4 `expr_str(node.tree)`。

    # ── 去重签名（精确键：canonical_key；结构键另见 tracking.structural_signature）──
    signature: str = ''

    # ── 贝叶斯先验 ──
    prior_quality: float = 1.0               # 归一化质量（0~1）
    outdegree: int = 0                      # 当前出度

    # ── 评估/训练分离 ──
    train_fitness: float = -999.0
    valid_fitness: float = -999.0

    # ── 部分表达式（Hole-ready 骨架）──
    is_partial: bool = False                 # 含洞树标记（见模块 docstring）

    @property
    def q_value(self) -> float:
        if self.visit_count == 0:
            return self.fitness if self.fitness > -999 else 0.0
        return self.total_value / self.visit_count

    @property
    def is_evaluated(self) -> bool:
        return self.fitness > -999.0

    @property
    def is_leaf(self) -> bool:
        return len(self.children) == 0

    @property
    def is_root(self) -> bool:
        return self.parent is None

    def path_to_root(self) -> List['MCTSNode']:
        path = []
        node = self
        while node is not None:
            path.append(node)
            node = node.parent
        return path

    def sibling_count(self) -> int:
        if self.parent is None:
            return 0
        return len(self.parent.children)

    def __repr__(self) -> str:
        fit_str = f"{self.fitness:.4f}" if self.is_evaluated else "NA"
        partial = ' [partial]' if self.is_partial else ''
        return (f"MCTSNode(expr={self.expression[:40]}..., "
                f"fit={fit_str}{partial}, Q={self.q_value:.4f}, "
                f"visits={self.visit_count}, depth={self.depth}, "
                f"outdeg={self.outdegree})")
