"""
core/dedup.py — 子树监控协议（SubtreeMonitor）
=============================================================================

[搬运] 2026-08-06 从 utils/mcts/v1/dedup.py 搬运，逻辑不变。
[新增] 2026-08-25 提取 SubtreeMonitor Protocol，使子树监控可替换。
[下沉] 2026-08-25 SubtreeHasher / FrequentSubtreeMonitor 下沉到
  utils/ast/signature.py（方案 B：修复契约层反向依赖）。本文件只保留
  SubtreeMonitor 协议 + 从新位置 re-import 两个类，保持向后兼容。
"""

import ast as ast_module
from typing import Protocol, runtime_checkable

# [下沉] 2026-08-25 从 utils/ast/signature.py 下沉后 re-import，保持旧 import 路径兼容
from utils.ast.signature import SubtreeHasher, FrequentSubtreeMonitor

__all__ = ['SubtreeMonitor', 'SubtreeHasher', 'FrequentSubtreeMonitor']


# ============================================================
# [新增] 2026-08-25 SubtreeMonitor Protocol — 子树监控插件协议
# ============================================================

@runtime_checkable
class SubtreeMonitor(Protocol):
    """子树监控协议：跟踪子树出现频率，对频繁子树施加回避压力。

    引擎在 expand 后调用 register()，在 expand 中调用 is_frequent()/get_avoidance_weight()。
    """

    def register(self, tree: ast_module.AST) -> None:
        """注册一棵树的子树到频率表。"""
        ...

    def is_frequent(self, subtree_hash: str) -> bool:
        """判断子树哈希是否达到频率阈值。"""
        ...

    def get_avoidance_weight(self, subtree_hash: str,
                             base_weight: float = 1.0) -> float:
        """获取回避权重（0~1，越低越应回避）。"""
        ...
