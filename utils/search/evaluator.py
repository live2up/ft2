"""
utils/search/evaluator.py — 契约3：评估管道规范
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》契约3 实现。
[收敛] 2026-08-17 GP v51 评估器签名已收敛为 evaluator(tree)，与 MCTS v2 一致。

定位:
  契约3 是唯一真正跨内核复用的"硬件"——tree → 因子面板 → 分数。
  本文件只定义协议（数据流约定），不绑定任何具体类/实现。

数据流（统一签名，GP v51 + MCTS v2 均已符合）:
  evaluator(tree)      → np.ndarray      # 因子面板 (T, N)
  fitness.compute(面板) → float           # 分数

说明:
  协议只约束"调用形状"，不约束内部实现。接入时各内核用自己的实现
  注入即可（评估/求值器可替换，与 GP/MCTS 现有 DI 模式一致）。
  data 由调用方闭包（make_evaluator(data) → evaluator(tree)），引擎不持有 data。
"""

from typing import Any, Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class EvaluatorSpec(Protocol):
    """表达式求值协议：AST 树 → 因子面板。

    实现约定:
        evaluate(tree) -> np.ndarray
        树非法/不可求值 → 抛异常或返回含 NaN 面板，由 fitness 判 -999。
    """

    def evaluate(self, tree: Any) -> np.ndarray:
        """把表达式树求值为因子面板 (T, N)。"""
        ...


@runtime_checkable
class FitnessSpec(Protocol):
    """适应度协议：因子面板 → 标量分数。

    实现约定:
        compute(factor_values) -> float
        面板无效/常数/NaN 过多 → 返回 -999.0（与现有 GP/MCTS 判负一致）。
    """

    def compute(self, factor_values: np.ndarray) -> float:
        """把因子面板映射为标量分数。"""
        ...


def is_evaluator(obj: Any) -> bool:
    """协议检查：判断对象是否符合 EvaluatorSpec（仅形状校验，不调方法）。"""
    return isinstance(obj, EvaluatorSpec)


def is_fitness(obj: Any) -> bool:
    """协议检查：判断对象是否符合 FitnessSpec。"""
    return isinstance(obj, FitnessSpec)
