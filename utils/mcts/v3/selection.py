# -*- coding: utf-8 -*-
"""
utils/mcts/v3/selection.py — 选择策略（UCB 族，自 v2 原样搬 + prior_fn 挂点）
=============================================================================
[新增] 2026-10-08 mcts v3。纯标量策略、零 ast 依赖 —— v3"不该改"边界内，
  自 v2 selection.py 原样搬（公式逐行一致，保证与 v2 可对照）。

[新增挂点] `prior_fn: Callable[[MCTSNode], float] = None` —— 先验源接线位
  （**选择策略构造参数，非引擎槽**，见包 __init__.py 头注释"槽位 vs 参数"）：
  · None（默认）→ 消费 `node.prior_quality`（v2 行为，逐位一致）；
  · 注入 → 消费外部先验（AlphaCFG Tree-LSTM 价值网络的期望 IC /
    AlphaPROBE 贝叶斯检索器的质量先验），PUCT / BayesianUCB 均消费。
  默认 None ⇒ 行为与 v2 完全对齐（方案 §五.7：搜索语义不改）。
"""

import math
from typing import Callable, List, Optional, Protocol, runtime_checkable


@runtime_checkable
class SelectionStrategy(Protocol):
    """选择策略协议：给定父访问次数 + 子节点列表，选最优子节点"""

    def select_child(self, children: List['MCTSNode'],
                     parent_visits: int) -> Optional['MCTSNode']:
        """从 children 中选最优（按得分），返回 None 表示无可用子节点"""
        ...

    def score(self, node: 'MCTSNode', parent_visits: int) -> float:
        """计算单个子节点的选择得分"""
        ...


# ============================================================
# 默认实现（公式自 v2 逐行搬）
# ============================================================

class StandardUCB:
    """标准 UCB1"""

    def __init__(self, C: float = 1.414):
        self.C = C

    def score(self, node: 'MCTSNode', parent_visits: int) -> float:
        if node.visit_count == 0:
            if node.parent and node.parent.visit_count > 0:
                return node.parent.q_value + self.C
            return self.C * 2
        Q = node.q_value
        explore = self.C * math.sqrt(math.log(max(parent_visits, 1)) / node.visit_count)
        return Q + explore

    def select_child(self, children, parent_visits: int):
        best, best_score = None, -float('inf')
        for child in children:
            s = self.score(child, parent_visits)
            if s > best_score:
                best_score, best = s, child
        return best


class BayesianUCB:
    """贝叶斯增强 UCB（AlphaPROBE，v2 默认推荐）

    score = Q × prior × (1-γ)^depth × (1-β)^outdegree + C·sqrt(ln(N_p)/N)
    prior 默认 = node.prior_quality；注入 prior_fn 后 = prior_fn(node)。
    """

    def __init__(self, C: float = 1.414, gamma: float = 0.05, beta: float = 0.01,
                 prior_fn: Optional[Callable] = None):
        self.C = C
        self.gamma = gamma
        self.beta = beta
        # [新增] 2026-10-08 v3：先验源挂点（None = v2 行为）。prior_fn 为
        #   可调用对象 node → float ∈ [0,1]（归一化先验；消费方自保证值域）。
        self.prior_fn = prior_fn

    def _prior(self, node: 'MCTSNode') -> float:
        if self.prior_fn is not None:
            return float(self.prior_fn(node))
        return node.prior_quality

    def score(self, node: 'MCTSNode', parent_visits: int) -> float:
        if node.visit_count == 0:
            if node.parent and node.parent.visit_count > 0:
                return node.parent.q_value * self._prior(node) + self.C
            return self.C * 2
        Q = node.q_value
        explore = self.C * math.sqrt(math.log(max(parent_visits, 1)) / node.visit_count)
        depth_discount = (1 - self.gamma) ** node.depth
        outdeg_discount = (1 - self.beta) ** node.outdegree
        prior = self._prior(node) * depth_discount * outdeg_discount
        return Q * prior + explore

    def select_child(self, children, parent_visits: int):
        best, best_score = None, -float('inf')
        for child in children:
            s = self.score(child, parent_visits)
            if s > best_score:
                best_score, best = s, child
        return best


class PUCT:
    """PUCT 变体（AlphaCFG 方案）

    [新增] 2026-10-08 v3：prior_fn 挂点——注入后 prior_prob = prior_fn(node)
    （AlphaCFG 的策略/价值网络输出），None 时 = node.prior_quality（v2 行为）。
    """

    def __init__(self, c_puct: float = 1.0,
                 prior_fn: Optional[Callable] = None):
        self.c_puct = c_puct
        self.prior_fn = prior_fn

    def _prior(self, node: 'MCTSNode') -> float:
        if self.prior_fn is not None:
            return float(self.prior_fn(node))
        return node.prior_quality

    def score(self, node: 'MCTSNode', parent_visits: int) -> float:
        Q = node.q_value if node.visit_count > 0 else 0.0
        prior_prob = self._prior(node)
        explore = (self.c_puct * prior_prob *
                   math.sqrt(max(parent_visits, 1)) / (1 + node.visit_count))
        return Q + explore

    def select_child(self, children, parent_visits: int):
        best, best_score = None, -float('inf')
        for child in children:
            s = self.score(child, parent_visits)
            if s > best_score:
                best_score, best = s, child
        return best


# 工厂函数（便捷选择）
_SELECTION_REGISTRY = {
    'standard_ucb': StandardUCB,
    'bayesian_ucb': BayesianUCB,
    'puct': PUCT,
}


def create_selection(mode: str = 'bayesian_ucb', **kwargs) -> SelectionStrategy:
    """根据 mode 创建选择策略（kwargs 透传构造参数，含 prior_fn）"""
    cls = _SELECTION_REGISTRY.get(mode)
    if cls is None:
        raise ValueError(f"未知选择模式: {mode}，可用: {list(_SELECTION_REGISTRY.keys())}")
    return cls(**kwargs)
