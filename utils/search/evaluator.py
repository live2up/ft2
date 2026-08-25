"""
utils/search/evaluator.py — 契约3：评估管道规范
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》契约3 实现。
[收敛] 2026-08-17 GP v51 评估器签名已收敛为 evaluator(tree)，与 MCTS v2 一致。
[新增] 2026-08-25 FitnessReport 通用多指标载体：compute() 保持 float 兼容，
  compute_report() 返回完整结构（诊断/报告/多样性用）。

定位:
  契约3 是唯一真正跨内核复用的"硬件"——tree → 因子面板 → 分数。
  本文件只定义协议（数据流约定），不绑定任何具体类/实现。

数据流（统一签名，GP v51 + MCTS v2 均已符合）:
  evaluator(tree)      → np.ndarray      # 因子面板 (T, N)
  fitness.compute(面板) → float           # 分数（引擎消费，单指标）
  fitness.compute_report(面板) → FitnessReport  # 多指标（诊断/报告/多样性，可选）

说明:
  协议只约束"调用形状"，不约束内部实现。接入时各内核用自己的实现
  注入即可（评估/求值器可替换，与 GP/MCTS 现有 DI 模式一致）。
  data 由调用方闭包（make_evaluator(data) → evaluator(tree)），引擎不持有 data。

FitnessReport 设计（2026-08-25）:
  - 只固定 score + meta，不预定义场景特定字段
  - 各场景写自己的指标到 meta（约定键）:
      因子轮动: ic_mean/icir/hr/yearly_stability/sharpe
      择时:     cagr/mdd/calmar/n_trades
      GT-Score: t_stat/r2/downside_std/n_trades
  - 引擎只消费 score（零改动）；诊断/报告/多样性消费 meta
  - 多指标是超集，单指标是投影（compute 内部可调 compute_report 取 .score）
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Protocol, runtime_checkable

import numpy as np


# ============================================================
# FitnessReport — 通用多指标载体
# [新增] 2026-08-25 从 GT-Score 特定字段改为通用载体（score + meta）
# ============================================================

@dataclass
class FitnessReport:
    """适应度多指标载体（契约3 第二段的扩展输出）。

    只固定 score（主分数，引擎消费，保持 float 兼容）+ meta（自由扩展）。
    不预定义场景特定字段——各 fitness 实现把指标写入 meta 的约定键。

    约定键（各场景自选，读取器忽略未知键）:
      因子轮动: ic_mean / icir / hr / yearly_stability / sharpe
      择时:     cagr / mdd / calmar / n_trades
      GT-Score: t_stat / r2 / downside_std / n_trades
    """
    score: float                          # 主分数（引擎消费，与 compute() 返回值一致）
    meta: Dict[str, Any] = field(default_factory=dict)  # 自由扩展，各场景指标


# ============================================================
# EvaluatorSpec — 表达式求值协议
# ============================================================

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


# ============================================================
# FitnessSpec — 适应度协议
# ============================================================

@runtime_checkable
class FitnessSpec(Protocol):
    """适应度协议：因子面板 → 标量分数（+ 可选多指标报告）。

    实现约定:
        compute(factor_values) -> float
        面板无效/常数/NaN 过多 → 返回 -999.0（与现有 GP/MCTS 判负一致）。

    [新增] 2026-08-25 compute_report 可选方法：
      返回 FitnessReport（score + meta 多指标），供诊断/报告/多样性消费。
      不实现 compute_report 的 fitness 仍满足协议（引擎只调 compute）。
      实现时建议 compute 内部调 compute_report 取 .score，避免重复计算。
    """

    def compute(self, factor_values: np.ndarray) -> float:
        """把因子面板映射为标量分数。"""
        ...

    def compute_report(self, factor_values: np.ndarray) -> FitnessReport:
        """把因子面板映射为多指标报告（可选，诊断/报告/多样性用）。"""
        ...


def is_evaluator(obj: Any) -> bool:
    """协议检查：判断对象是否符合 EvaluatorSpec（仅形状校验，不调方法）。"""
    return isinstance(obj, EvaluatorSpec)


def is_fitness(obj: Any) -> bool:
    """协议检查：判断对象是否符合 FitnessSpec。"""
    return isinstance(obj, FitnessSpec)
