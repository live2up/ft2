# [新增] 2026-10-21 factor/v61：评估硬件组装工厂（AST v4 原生主线）。
"""
factor/v61/hardware.py — 评估硬件组装工厂（AST v4 原生）
=============================================================================
`make_evaluator(data)` → `evaluator(tree: v4 IR Node)` → 因子面板 (T,N)

契约3 两段式的**第一段**：evaluator 只负责求值，第二段由
`fitness.compute(面板) → float` 承担（IndustryFitness 等）。

── 与 factor/v6 的关系 ─────────────────────────────────────────────────────
  · v6 的 `make_evaluator_ir`（v4 IR 路径，2026-10-08 gp/v53 波二新增）
    在 v61 **转正为唯一入口** `make_evaluator` —— v61 是断代层，
    名字跟随主力语义，不背负 v3 对照。
  · v6 的 `make_evaluator`（v3 `ast.Expression` 路径）留在 v6 转维护，
    服务 gp/v52b / mcts/v2 维护版既有调用（不删、不改）。

── 注入对象（主力栈）────────────────────────────────────────────────────────
  gp/v53  （AST v4 原生主力）  evaluator(tree: IR Node) → 面板
  mcts/v3 （AST v4 原生主力）  EvaluationPipeline.evaluator(node.tree) → 面板
  ⇒ 两引擎口径完全一致，**同一个 evaluator 可同时注入两者**
    （v6 当年"一对多注入"的设计目标在主力栈上成立）。

依赖纪律：`eval_panel` 用**函数内**导入 —— factor 层是共享评估硬件，
  不应因某个引擎而把 ast v4 变成所有使用方的导入期依赖（沿用 v6 纪律）。
"""
from __future__ import annotations

from typing import Dict

import numpy as np

__all__ = ['make_evaluator']


def make_evaluator(data: Dict[str, np.ndarray], *, ranked: bool = False):
    """evaluator(tree: v4 IR Node) → 因子面板 (T, N)（data 闭包，契约3 第一段）。

    Args:
        data: {变量名: ndarray} 字典，如 {'CLOSE': ..., 'OPEN': ...}。
            由调用方闭包，引擎不再持有 data。键大小写皆可
            （v4 `normalize_data_keys` 会归一）。
        ranked: True → 输出 0~1 截面排名面板（等价 v6 `evaluate_ranked`），
                与 `FacEngine.backtest(panel, ...)` 的输入口径一致；
                False → 原值。

    Returns:
        callable(tree) → ndarray(T,N)，可直接注入 gp/v53 / mcts/v3 的 evaluator 槽。
    """
    from utils.ast.v4 import eval_panel

    def evaluator(tree):
        return eval_panel(tree, data, ranked=ranked)

    return evaluator
