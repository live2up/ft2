# -*- coding: utf-8 -*-
"""
utils/mcts/v3/tracking.py — 最优追踪 + 结构签名组件（ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3。BestTracker 自 v2 原样搬（单一维护点语义不变）；
  结构签名层为 v3 新建（三键分工的"结构键"落点，方案 §3.3）：

三键分工（Y5 改判为"分工显式化"，登记见包 __init__.py 头注释）：
  · 精确键  = v4 `canonical_key`（保留变量名）→ 缓存/查重/谱系签名；
  · 结构键  = `structural_key`（变量匿名 + 常数舍 4 位，SubtreeHasher
              语义 IR 化，D8=① 拍板"签名口径族消费侧组装"⇒ 落 v3 内、
              不进 v4 契约面）→ 最优池去重 / 相似度折扣 / 频繁子树回避；
  · expr_str = 展示/日志/落盘，不作任何去重键。
  结构键经 `signature_fn` 注入 BestTracker —— 多样性口径可整体替换（组件可替换诉求）。
"""
from typing import List, Optional, Set

from utils.ast.v4 import Call, Node

from .node import MCTSNode
# [调整] 2026-10-22 C 方案：结构键族迁 search 适配层统一收拢（实现原样、
#   键形不变）；本模块 re-export 维持 `tracking.structural_key` 出口形态。
from utils.search.keys import structural_key, structural_subtree_keys

__all__ = ['BestTracker', 'structural_key', 'structural_subtree_keys',
           'structural_signature', 'IRStructuralDiversity',
           'COSMETIC_WRAPS']


# 等价外层包装（v2 _structural_signature 同集）：剥掉后再取结构键
COSMETIC_WRAPS = frozenset({'cs_rank', 'cs_zscore', 'cs_scale', 'abs', 'log', 'sign'})


def structural_signature(node: MCTSNode) -> str:
    """节点级结构签名：剥等价外层（cs_rank/abs/…）后取结构同构键。

    [语义等价] v2 engine._structural_signature 的 IR 版：最优池去重用，
    "cs_rank(x) 与 x 同池" —— 变量匿名口径让"同结构不同变量"合并。
    """
    tree = node.tree
    while isinstance(tree, Call) and tree.name in COSMETIC_WRAPS and tree.args:
        tree = tree.args[0]
    return structural_key(tree)


# ============================================================
# IRStructuralDiversity — 契约5 DiversitySpec 的 IR 实现
# ============================================================

class IRStructuralDiversity:
    """结构相似度（子树结构键集合的 Jaccard；v2 相似度折扣的默认度量）。

    [归位] v2 折扣经契约5 `StructuralDiversity`（绑 Python ast，喂 IR 会
    静默算错）——v3 引擎内默认换本实现（similarity/distance 双口径与
    契约5 同形，可注入 diversity 槽整体替换）。
    """

    def _keys(self, tree: Node) -> set:
        return set(structural_subtree_keys(tree))

    def similarity(self, a: Node, b: Node) -> float:
        """Jaccard 相似度（0~1，1=结构完全相同）。任一无中段子树 → 0。"""
        ha, hb = self._keys(a), self._keys(b)
        if not ha or not hb:
            return 0.0
        return len(ha & hb) / len(ha | hb)

    def distance(self, a: Node, b: Node) -> float:
        """Jaccard 距离（0=相同，1=无公共子树）。"""
        return 1.0 - self.similarity(a, b)


# ============================================================
# BestTracker — 最优状态单一维护点（自 v2 原样搬）
# ============================================================

class BestTracker:
    """最优状态单一维护点

    v1 教训：global_best / best_pool / tree.best_node 三处分散维护 → 死代码。
    根治：所有最优状态收敛到本类，引擎只调 update()。

    引擎 lifecycle:
      每次评估后: tracker.update(node, trees)
      查询最优: tracker.global_best / tracker.top()
      最终报告: tracker.report()

    [新增] 2026-10-08 v3: 含洞节点（is_partial）不进池（部分表达式
      不是完整因子；见 evaluator.py 分派说明）。
    """

    def __init__(self, best_pool_size: int = 10,
                 enable_diverse_pool: bool = True,
                 signature_fn: Optional[callable] = None):
        """BestTracker 最优状态单一维护点

        Args:
          best_pool_size: 最优池容量（v1/v2 默认 20）
          enable_diverse_pool: 结构去重（默认 True）
          signature_fn: 去重签名计算函数 node → str（默认
                        tracking.structural_signature —— 剥等价外层 +
                        变量匿名结构键；注入即换多样性口径）。
        """
        self._global_best: Optional[MCTSNode] = None
        self._best_pool: List[MCTSNode] = []
        self._pool_size = best_pool_size
        self._enable_diverse = enable_diverse_pool
        self._signature_fn = signature_fn
        self._signature_tracker: Set[str] = set()
        self.total_evaluated: int = 0

    # ── 核心更新（唯一入口！）──

    def _sig(self, node: MCTSNode) -> str:
        if self._signature_fn is not None:
            return self._signature_fn(node)
        return node.signature or ""

    def update(self, node: MCTSNode, trees: Optional[List] = None):
        """评估完一个节点后调用此方法

        职责:
          1. 更新 best_pool（含可选结构多样性去重）
          2. 更新 global_best
          3. 同步各树 best_node

        Args:
          node: 刚评估完的节点
          trees: MCTSTree 列表（用于同步 tree.best_node）
        """
        self.total_evaluated += 1

        if not node.is_evaluated or node.fitness <= -999:
            return
        if node.is_partial:
            return                     # 含洞节点不进池（完整因子语义）

        sig = self._sig(node)

        # 1. 更新最优池
        if self._enable_diverse and sig:
            if sig in self._signature_tracker:
                # 同签名已存在，替换更高 fitness
                for i, existing in enumerate(self._best_pool):
                    if self._sig(existing) == sig:
                        if node.fitness > existing.fitness:
                            self._best_pool[i] = node
                        break
            else:
                self._best_pool.append(node)
                self._signature_tracker.add(sig)
        else:
            self._best_pool.append(node)

        # 排序 + 截断
        self._best_pool.sort(key=lambda n: n.fitness, reverse=True)
        if len(self._best_pool) > self._pool_size:
            removed = self._best_pool[self._pool_size:]
            self._best_pool = self._best_pool[:self._pool_size]
            if self._enable_diverse:
                for r in removed:
                    if self._sig(r):
                        self._signature_tracker.discard(self._sig(r))

        # 2. 更新全局最优
        if self._global_best is None or node.fitness > self._global_best.fitness:
            self._global_best = node
            # 3. 同步各树 best_node
            if trees:
                for tree in trees:
                    tree.best_node = node

    # ── 查询 ──

    @property
    def global_best(self) -> Optional[MCTSNode]:
        return self._global_best

    def top(self, n: int = None) -> List[MCTSNode]:
        if n is None:
            return list(self._best_pool)
        return self._best_pool[:n]

    def best_expr(self) -> str:
        if self._global_best:
            return self._global_best.expression
        return ""

    # ── 统计 ──

    def best_fitness(self) -> float:
        return self._global_best.fitness if self._global_best else -999.0

    def pool_fitnesses(self) -> List[float]:
        return [n.fitness for n in self._best_pool]

    def report(self) -> dict:
        return {
            'total_evaluated': self.total_evaluated,
            'best_fitness': self.best_fitness(),
            'best_expression': self.best_expr(),
            'pool_size': len(self._best_pool),
            'pool_top5': [n.fitness for n in self._best_pool[:5]],
        }
