# -*- coding: utf-8 -*-
"""
utils/gp/v53/tracking.py — 最优追踪器 + 方向追踪器 + 协议（ast v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/tracking.py` 为蓝本重建。

改造点：
  1. 去重键取 v4 `canonical_key(tree)`（v52b 需传 `.body` 拆掉 `ast.Expression` 外壳）。
  2. **去掉 `_sig` 死兜底**：v52b 的 `_add_to_pool` 先读 `getattr(ind,'_sig','')`
     再线性扫池找 `existing._sig == sig` —— 而全库**无人给 `_sig` 赋值**（v5 残留），
     该分支实际上"命中即直接返回、不更新"，与注释声称的"取更优者"不符。
     v53 改为**签名 → 个体 的字典索引**：命中即比较并按需替换，语义与注释一致。
  3. 池内个体不再 `deepcopy`（树是 frozen IR，共享安全；个体对象本身由
     `dataclasses.replace` 新造）。
"""

from typing import Dict, List, Optional, Protocol, Tuple, runtime_checkable
from collections import defaultdict
import dataclasses

import numpy as np

# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.search.keys import canonical_key

from .config import Individual


# ============================================================
# BestTrackerProtocol —— 最优追踪插件协议
# 替换场景：签名去重→结构多样性去重→值相关性去重
# ============================================================

@runtime_checkable
class BestTrackerProtocol(Protocol):
    """最优追踪协议：维护 `global_best` + `best_pool`。"""

    def update(self, population: List[Individual]) -> None:
        """从种群中更新最优池。"""
        ...

    def top(self, k: int = 5) -> List[Individual]:
        """返回前 k 个个体。"""
        ...

    @property
    def best_fitness(self) -> float:
        """全局最优 fitness。"""
        ...

    @property
    def global_best(self) -> Optional[Individual]:
        """全局最优个体。"""
        ...

    @property
    def best_pool(self) -> List[Individual]:
        """最优池（top-k 去重结果）。"""
        ...


@runtime_checkable
class DirectionTrackerProtocol(Protocol):
    """方向追踪协议：分类表达式到方向标签，记录各方向最优。"""

    def classify(self, individual: Individual) -> str:
        """分类到方向标签。"""
        ...

    def update_generation(self, gen: int, population: List[Individual]) -> None:
        """记录每代各方向最优 fitness。"""
        ...

    def direction_report(self) -> Dict[str, Dict]:
        """生成方向报告。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class BestTracker:
    """全局最优追踪器：维护 `global_best` + `best_pool`（按签名去重）。

    [新增] 2026-10-08 波二：可选注入契约5 `DiversitySpec` —— 注入时用
    `diversity.distance()` 做近似去重（相似度 < 阈值视为同结构，取更优者保留）；
    不注入时按 v4 `canonical_key` 精确去重。
    """

    def __init__(self, max_pool_size: int = 50,
                 diversity=None, diversity_threshold: float = 0.15):
        self.global_best: Optional[Individual] = None
        self.best_pool: List[Individual] = []
        self.max_pool_size = max_pool_size
        # 签名 → 池内个体（去重索引；随池截断重建）
        self._by_sig: Dict[str, Individual] = {}
        self._diversity = diversity
        self._diversity_threshold = diversity_threshold

    def update(self, population: List[Individual]):
        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            self._add_to_pool(ind)

    def _sig_of(self, ind: Individual) -> str:
        sig = getattr(ind, 'signature', '') or ''
        if sig:
            return sig
        try:
            return canonical_key(ind.tree)
        except Exception:
            return str(ind.expression_str)[:60]      # 非法树兜底

    def _add_to_pool(self, ind: Individual):
        # [修复] 2026-11-16 本类所有 fitness 比较仅将 None 视为未评估，保留合法 0 分。
        if self._diversity is not None and self.best_pool:
            for existing in self.best_pool:
                try:
                    if self._diversity.distance(ind.tree, existing.tree) \
                            < self._diversity_threshold:
                        existing_fitness = (existing.fitness
                                            if existing.fitness is not None else -999.0)
                        if ind.fitness > existing_fitness:
                            existing.fitness = ind.fitness
                            existing.expression_str = ind.expression_str
                            existing.tree = ind.tree
                        self._touch_global(ind)
                        return
                except Exception:
                    continue
            self.best_pool.append(dataclasses.replace(ind))
        else:
            sig = self._sig_of(ind)
            existing = self._by_sig.get(sig)
            if existing is not None:
                existing_fitness = (existing.fitness
                                    if existing.fitness is not None else -999.0)
                if ind.fitness > existing_fitness:
                    existing.fitness = ind.fitness
                    existing.expression_str = ind.expression_str
                    existing.tree = ind.tree
                self._touch_global(ind)
                return
            self._by_sig[sig] = dataclasses.replace(ind)
            self.best_pool.append(self._by_sig[sig])

        self.best_pool.sort(
            key=lambda x: (x.fitness if x.fitness is not None else -999.0),
            reverse=True)
        if len(self.best_pool) > self.max_pool_size:
            self.best_pool = self.best_pool[:self.max_pool_size]
            self._by_sig = {self._sig_of(i): i for i in self.best_pool}
        self._touch_global(ind)

    def _touch_global(self, ind: Individual) -> None:
        if self.global_best is None or \
                ind.fitness > (self.global_best.fitness
                               if self.global_best.fitness is not None else -999.0):
            self.global_best = dataclasses.replace(ind)

    def top(self, k: int = 5) -> List[Individual]:
        return self.best_pool[:k]

    @property
    def best_fitness(self) -> float:
        return self.global_best.fitness if self.global_best else -999.0


class DirectionTracker:
    """方向追踪器：按表达式文本关键词分类到 11 个方向 + 方向报告。

    [说明] 分类判据是**表达式字符串关键词**（与 v52b 同口径，读
    `Individual.expression_str`）⇒ 本模块**与树表示无关**，换 v4 IR 零改动语义。
    """

    _SKELETON_KEYWORDS = {
        'momsr', 'aroon', 'er', 'rsq', 'bb_width', 'atr', 'natr',
        'avg_true_range', 'true_range', 'kama', 'dema', 'tema',
        'tsf', 'linearreg', 'adx', 'cci', 'willr', 'macd',
        'ultosc', 'ht_dcperiod', 'minus_di', 'plus_di',
        'stoch', 'rsi', 'correl', 'beta', 'alpha',
    }

    _DIRECTIONS = [
        'momentum', 'reversal', 'volatility', 'trend',
        'oscillator', 'statistical', 'volume', 'price',
        'math_transform', 'cycle', 'other'
    ]

    _DIRECTION_WEIGHTS: List[float] = [1.0 / 11] * 11

    def __init__(self, update_every: int = 3):
        self.update_every = update_every
        self._direction_log: Dict[int, Dict[str, float]] = {}
        self._gen_best_per_dir: Dict[str, List[Tuple[int, float]]] = \
            defaultdict(list)

    def classify(self, individual: Individual) -> str:
        """按表达式关键词分类到 11 个方向之一（口径与 v52b 逐条同）。"""
        expr = individual.expression_str.lower()
        if any(k in expr for k in ['roc', 'mom', 'tsf', 'triple', 'trix']):
            return 'momentum'
        if any(k in expr for k in ['rev', 'neg(', '-', 'ts_argmin', 'ts_rank(']):
            return 'reversal'
        if any(k in expr for k in ['std', 'atr', 'vol', 'hl_', 'true_range']):
            return 'volatility'
        if any(k in expr for k in ['ts_mean', 'ts_sum', 'ts_intercept', 'ts_slope',
                                   'linearreg', 'reg_', 'kama', 'dema']):
            return 'trend'
        if any(k in expr for k in ['rsi', 'stoch', 'willr', 'cci', 'ultosc',
                                   'macd', 'adx', 'dx', 'pdi']):
            return 'oscillator'
        if any(k in expr for k in ['corr', 'cov', 'beta', 'alpha', 'rsq', 'ic',
                                   'zscore', 'skew', 'kurt']):
            return 'statistical'
        if any(k in expr for k in ['volume', 'amount', 'amt', 'share', 'vwap',
                                   'obv', 'mfi']):
            return 'volume'
        if any(k in expr for k in ['close', 'open', 'high', 'low', 'hlc3', 'median',
                                   'typical', 'wcl']):
            return 'price'
        if any(k in expr for k in ['sin', 'cos', 'tan', 'log', 'exp', 'sqrt',
                                   'abs', 'relu', 'sigmoid', 'gauss']):
            return 'math_transform'
        return 'other'

    def update_generation(self, gen: int, population: List[Individual]):
        """记录每代各方向的最优 fitness（每 `update_every` 代一次）。"""
        if gen % self.update_every != 0:
            return

        dir_best: Dict[str, float] = {}
        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            d = self.classify(ind)
            if ind.fitness > dir_best.get(d, -999.0):
                dir_best[d] = ind.fitness

        self._direction_log[gen] = dir_best
        for d, fit in dir_best.items():
            self._gen_best_per_dir[d].append((gen, fit))
            if len(self._gen_best_per_dir[d]) > 100:      # 只保留最近 100 代
                self._gen_best_per_dir[d] = self._gen_best_per_dir[d][-100:]

    def direction_report(self) -> Dict[str, Dict]:
        """生成方向报告（对标 v52b `direction_report`）。"""
        report = {}
        for d in self._DIRECTIONS:
            entries = self._gen_best_per_dir.get(d, [])
            if entries:
                fits = [e[1] for e in entries]
                report[d] = {
                    'best': max(fits),
                    'mean': float(np.mean(fits)),
                    'trend': 'improving' if len(fits) > 1 and fits[-1] > fits[0]
                             else 'stable',
                    'active_gens': len(entries),
                }
            else:
                report[d] = {'best': -999.0, 'mean': -999.0,
                             'trend': 'inactive', 'active_gens': 0}
        return report

    @property
    def weights(self) -> List[float]:
        return self._DIRECTION_WEIGHTS

    @property
    def directions(self) -> List[str]:
        return list(self._DIRECTIONS)
