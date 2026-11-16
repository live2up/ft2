# -*- coding: utf-8 -*-
"""
utils/mcts/v3/evaluator.py — 评估编排（契约3 两段式 + 缓存 + 折扣 + 部分表达式分派）
=============================================================================
[新增] 2026-10-08 mcts v3：把 v2 engine._evaluate_node / _compute_similarity_
  discount 抽成可独立替换的评估编排件（引擎更薄；评估口径全在一处）。

数据流（契约3，与 v2 一致）:
  node.tree → evaluator(tree) → evaluated → fitness.compute(evaluated) → score

与 v2 的语义差异（Hole-ready 骨架，方案 §五.8）:
  · 含洞树（部分表达式）**先分派**：
      - 未注入 `partial_scorer`（默认）→ 返回 None，引擎跳过该节点
        （不评估、不缓存、不回传、不进池——与"求值即拒"的明确失败一致，
        只是免去了必然失败的求值开销）；
      - 注入 `partial_scorer` → 打先验分（AlphaCFG Tree-LSTM 价值网络
        接线位），回传参与选择，但**不进缓存/最优池/监控/归档**
        （先验分不是真实 fitness，进缓存会与后补的真实分串味）。
  · 相似度折扣默认度量 = IRStructuralDiversity（v2 的 StructuralDiversity
    绑 Python ast，喂 IR 静默算错）；注入 diversity 槽可整体替换。
  · 折扣触发条件逐行同 v2：池≥10 且深度≥3 且 score > -999；池≥3 才计算；
    Top-5 冠军 max 相似度；<0.8 不扣；折扣 = max(1 − 0.5·sim, 0.5)。
"""

import random
from typing import List, Optional, Tuple

# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.ast.v4 import Node, expr_str
from utils.search.keys import canonical_key

from .node import MCTSNode
from .ops import contains_hole
from .tracking import IRStructuralDiversity

__all__ = ['EvaluationPipeline']


class EvaluationPipeline:
    """评估编排件：缓存查询 → 两段式求值 → 失败分类计数 → 相似度折扣。

    引擎每次评估经 `evaluate(node, best_pool)`；本件不持树/池状态
    （best_pool 由引擎传入快照），可独立实例化/替换。
    """

    def __init__(self,
                 evaluator,                  # evaluator(tree: IR Node) → evaluated
                 fitness,                    # fitness.compute(evaluated) → score
                 cache,
                 *,
                 enable_similarity_discount: bool = False,
                 diversity=None,             # 契约5 DiversitySpec（None=IR 默认）
                 failure_counter=None,       # utils.search.FailureCounter
                 partial_scorer=None,        # 含洞树先验分（None=跳过）
                 engine_tag: str = 'mcts/v3'):
        self.evaluator = evaluator
        self.fitness = fitness
        self._cache = cache
        self._enable_discount = enable_similarity_discount
        self._diversity = diversity
        self._default_div = None            # 惰性 IR 默认（构造零成本）
        self.failure_counter = failure_counter
        self.partial_scorer = partial_scorer
        self._engine_tag = engine_tag

    # ── 主出口 ──

    def evaluate(self, node: MCTSNode, best_pool: List) -> Optional[float]:
        """评估单节点，返回 score；None = 含洞树且无 partial_scorer（跳过）。"""
        # ── 部分表达式分派（Hole-ready 骨架）──
        if contains_hole(node.tree):
            node.is_partial = True
            if self.partial_scorer is None:
                return None                 # 默认跳过：不评估不缓存不回传
            try:
                score = float(self.partial_scorer(node.tree))
            except Exception:
                score = -999.0
            node.fitness = score
            node.train_fitness = score
            node.valid_fitness = -999.0
            return node.fitness             # 不进缓存/池（见模块 docstring）

        sig = node.signature or canonical_key(node.tree)

        # 1. 查缓存
        cached = self._cache.get(sig)
        if self.failure_counter is not None:
            # 三条路径（缓存命中/抛异常/正常）都必须记 attempt（v2 同口径）
            self.failure_counter.record_attempt()
        if cached is not None:
            node.fitness, node.train_fitness, node.valid_fitness = cached
            return node.fitness

        # 2. 两段式求值
        try:
            evaluated = self.evaluator(node.tree)
            score = self.fitness.compute(evaluated)
        except Exception as e:
            score = -999.0
            # [口径] v2 P2-35/E′：异常分类计数——不改 score、不抛、不阻断
            if self.failure_counter is not None:
                self.failure_counter.record('eval_exception',
                                            expr_str(node.tree), exc=e,
                                            engine=self._engine_tag)

        # 3. AlphaCFG 相似度折扣（v1/v2 对齐：池≥10 且 深度≥3）
        if (self._enable_discount
                and score > -999
                and len(best_pool) >= 10
                and node.depth >= 3):
            discount = self._discount(node, best_pool)
            # [修复] 2026-11-16 负分折扣应降低分数；正分保留原乘法逐位不变。
            if score >= 0:
                score = score * discount
            else:
                score = score - (1.0 - discount) * abs(score)

        node.fitness = float(score)
        node.train_fitness = float(score)
        node.valid_fitness = -999.0         # 搜索阶段不切分，由 verify 做

        # 4. 写缓存
        self._cache.put(sig, (node.fitness, node.train_fitness, node.valid_fitness))
        return node.fitness

    # ── 相似度折扣（v1/v2 口径逐行对齐）──

    def _discount(self, node: MCTSNode, best_pool: List,
                  alpha: float = 0.5) -> float:
        """基于结构键 Jaccard 相似度：池≥3 才算；<80% 不扣，≥80% 轻度扣。

        [口径] 阈值 0.8 / Top-5 为硬编码（v1/v2 逐行对齐）；EngineConfig 的
        `similarity_threshold` / `top_k_similar` 是**预留未接线**的调参旋钮
        （见 config.py 注释），接线时替换这两处字面量。
        """
        if len(best_pool) < 3:
            return 1.0
        if self._diversity is not None:
            div = self._diversity
        else:
            if self._default_div is None:
                self._default_div = IRStructuralDiversity()
            div = self._default_div
        max_sim = 0.0
        for best_node in best_pool[:5]:    # Top-5 冠军
            try:
                sim = div.similarity(node.tree, best_node.tree)
                max_sim = max(max_sim, sim)
            except Exception:
                continue
        if max_sim < 0.8:
            return 1.0
        return max(1.0 - alpha * max_sim, 0.5)
