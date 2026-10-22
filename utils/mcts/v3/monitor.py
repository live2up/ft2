# -*- coding: utf-8 -*-
"""
utils/mcts/v3/monitor.py — 频繁子树监控（IR 版；AlphaJungle 频繁子树回避）
=============================================================================
[新增] 2026-10-08 mcts v3。v2 经 utils/ast/signature.py 的
  FrequentSubtreeMonitor（绑 Python ast）→ v3 内 IR 重建。

与 v2 的差异（表示层换 v4）：
  · 频率键 = `ops.structural_key`（变量匿名 + 常数舍 4 位）—— v2 为
    SubtreeHasher 匿名哈希（sha256 前 16 位），v3 为可读结构串；
  * 回避公式逐行同 v2：count ≥ threshold 判频繁；保留概率 =
    base_weight / (1 + ln(1 + count − threshold))；
  · 深度区间 [2, 4] 口径换 v4 `depth`（叶=1），区间语义不变；
  · v2 的样本簿记（keep_samples / top_candidates）未搬 —— IR 下
    `expr_str` 随时可取，按需再加（挂账，不预建）。

[协议变化] v3 `SubtreeMonitor` 协议新增 `should_avoid(tree, rng)`：
  把"判频繁 → 取回避权重 → 抛硬币"三步收敛进监控件（v2 散在
  tree.expand）。rng 消耗口径与 v2 一致：不频繁**不耗** rng，
  频繁才耗一次 `rng.random()`。
"""

import math
from typing import Callable, Dict, List, Optional, Protocol, runtime_checkable

from utils.ast.v4 import Node

# [调整] 2026-10-22 C 方案：结构键族迁 search 适配层统一收拢。
from utils.search.keys import structural_key, structural_subtree_keys

__all__ = ['SubtreeMonitor', 'FrequentSubtreeMonitor']


@runtime_checkable
class SubtreeMonitor(Protocol):
    """子树监控协议：跟踪子树出现频率，对频繁子树施加回避压力。

    引擎在 expand 中调用 `should_avoid()`（合并判频繁+回避权重+采样），
    每次评估后调用 `register()`。
    """

    def register(self, tree: Node) -> None:
        """注册一棵树的子树到频率表。"""
        ...

    def should_avoid(self, tree: Node, rng) -> bool:
        """该树是否应被回避（True = expand 跳过）。"""
        ...


class FrequentSubtreeMonitor:
    """频繁子树监控器（AlphaJungle 方案；IR 版）

    Args:
      threshold: 判频繁的最小出现次数（v2 默认 5）。
      key_fn: 全树/子树的结构键函数（默认 ops.structural_key——
              变量匿名口径；注入即换键口径，组件可替换）。
    """

    def __init__(self, threshold: int = 5,
                 key_fn: Optional[Callable[[Node], str]] = None):
        self.threshold = threshold
        self._key_fn = key_fn if key_fn is not None else structural_key
        self._freq_table: Dict[str, int] = {}

    # ── 协议出口 ──

    def register(self, tree: Node) -> None:
        """树的深度 [2,4] 子树结构键计数（每树每个不同键 +1，v2 口径）。"""
        for k in set(structural_subtree_keys(tree)):
            self._freq_table[k] = self._freq_table.get(k, 0) + 1

    def should_avoid(self, tree: Node, rng) -> bool:
        """v2 expand 的三步合并：频繁才耗一次 rng.random()，P(保留)=回避权重。"""
        k = self._key_fn(tree)
        if self._freq_table.get(k, 0) < self.threshold:
            return False
        w = self.get_avoidance_weight(k)
        return rng.random() > w

    # ── 事实查询（v2 同名出口保留，供外部/测试消费）──

    def is_frequent(self, subtree_key: str) -> bool:
        return self._freq_table.get(subtree_key, 0) >= self.threshold

    def count(self, subtree_key: str) -> int:
        return self._freq_table.get(subtree_key, 0)

    def get_avoidance_weight(self, subtree_key: str,
                             base_weight: float = 1.0) -> float:
        """回避权重（= 保留概率，越低越应回避；公式逐行同 v2）。"""
        c = self._freq_table.get(subtree_key, 0)
        if c < self.threshold:
            return base_weight
        return base_weight / (1 + math.log(1 + c - self.threshold))

    def top_frequent(self, n: int = 10) -> List:
        return sorted(self._freq_table.items(),
                      key=lambda x: x[1], reverse=True)[:n]

    def reset(self):
        self._freq_table.clear()
