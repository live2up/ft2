"""
utils/gp/v52b/tracking.py — 最优追踪器 + 方向追踪器 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine 中提取追踪逻辑。
[新增] 2026-08-25 提取 BestTrackerProtocol/DirectionTrackerProtocol，
  并在 BestTracker 中增加可选 DiversitySpec 注入（契约5 消费）。
BestTracker: 对标 MCTS v2 BestTracker，管理 global_best + best_pool。
DirectionTracker: 语义签名分组 + 方向权重自适应（v5 _structural_skeleton / _expr_signature）。
"""

from typing import List, Dict, Optional, Tuple, Protocol, runtime_checkable, Any
import copy as _copy
from collections import defaultdict
import numpy as np
import ast as ast_module

from .config import Individual
from utils.ast.v3 import canonical_key


# ============================================================
# [新增] 2026-08-25 BestTrackerProtocol — 最优追踪插件协议
# 替换场景：签名去重→结构多样性去重→值相关性去重
# ============================================================

@runtime_checkable
class BestTrackerProtocol(Protocol):
    """最优追踪协议：维护 global_best + best_pool。

    引擎每次评估后调用 update()，通过 top()/best_fitness() 查询。
    """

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

    # [新增] 2026-10-07 Phase A / S1-1：补声明引擎实际使用的两个成员。
    #   为什么必须补：engine.py 在读 `best_tracker.global_best`（报告/接力）
    #   与 `best_tracker.best_pool`（池容量统计），但它们**从未出现在协议里**
    #   —— 按协议字面实现的自定义 tracker 注入后必然 AttributeError
    #   （《gp升级方案.md》§3.3 P-3③④ 实测的两个 ❌ 之一）。
    #   形态说明：协议用 `@property` = 声明"只读成员"；具体类 `BestTracker`
    #   目前是普通实例属性（tracking.py:86-87），`runtime_checkable` 的
    #   isinstance 走 hasattr，故普通属性实现同样满足本声明。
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
    """全局最优追踪器（对标 MCTS v2 BestTracker）。

    单一职责：维护 global_best + best_pool（top-k 去重）。

    [新增] 2026-08-25 支持可选 DiversitySpec 注入（契约5）：
      - 不注入时：用 _sig 字符串精确匹配去重（精确去重，速度快）
      - 注入时：用 diversity.distance() 做近似去重（相似度 > 阈值视为同结构，更鲁棒）
    """

    def __init__(self, max_pool_size: int = 50,
                 diversity=None, diversity_threshold: float = 0.15):
        """
        Args:
            max_pool_size: 最优池容量
            diversity: 契约5 DiversitySpec 实例（可选，None=用签名去重）
            diversity_threshold: 多样性距离阈值，<此值视为同结构（仅 diversity 注入时生效）
        """
        self.global_best: Optional[Individual] = None
        self.best_pool: List[Individual] = []
        self.max_pool_size = max_pool_size
        self._sig_seen: set = set()
        # [新增] 2026-08-25 契约5 可选注入
        self._diversity = diversity
        self._diversity_threshold = diversity_threshold

    def update(self, population: List[Individual]):
        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            self._add_to_pool(ind)

    def _add_to_pool(self, ind: Individual):
        # [修复] 2026-08-25 统一签名体系：优先 _sig → Individual.signature → canonicalize key
        # 与 _register_to_archive 的签名一致（原 expression_str[:60] 截断与 archive 不一致）
        sig = getattr(ind, '_sig', '') or getattr(ind, 'signature', '')
        if not sig:
            try:
                sig = canonical_key(ind.tree.body)
            except Exception:
                sig = str(ind.expression_str)[:60]  # 非法树兜底

        # [新增] 2026-08-25 契约5 多样性去重：注入 diversity 时用距离判断
        if self._diversity is not None and self.best_pool:
            for existing in self.best_pool:
                try:
                    dist = self._diversity.distance(ind.tree, existing.tree)
                    if dist < self._diversity_threshold:
                        # 结构近似，选最优保留
                        if ind.fitness > (existing.fitness or -999.0):
                            existing.fitness = ind.fitness
                            existing.expression_str = ind.expression_str
                            existing.tree = ind.tree
                        return
                except Exception:
                    continue
            # 通过多样性检查，加入池
            self.best_pool.append(_copy.deepcopy(ind))
            self.best_pool.sort(key=lambda x: x.fitness or -999.0, reverse=True)
            self.best_pool = self.best_pool[:self.max_pool_size]
        else:
            # 原行为：签名精确匹配去重
            if sig in self._sig_seen:
                for existing in self.best_pool:
                    if getattr(existing, '_sig', '') == sig:
                        if ind.fitness > (existing.fitness or -999.0):
                            existing.fitness = ind.fitness
                            existing.expression_str = ind.expression_str
                            existing.tree = ind.tree
                        return
                return

            self._sig_seen.add(sig)
            self.best_pool.append(_copy.deepcopy(ind))
            self.best_pool.sort(key=lambda x: x.fitness or -999.0, reverse=True)
            self.best_pool = self.best_pool[:self.max_pool_size]

        if self.global_best is None or ind.fitness > (self.global_best.fitness or -999.0):
            self.global_best = _copy.deepcopy(ind)

    def top(self, k: int = 5) -> List[Individual]:
        return self.best_pool[:k]

    @property
    def best_fitness(self) -> float:
        return self.global_best.fitness if self.global_best else -999.0


class DirectionTracker:
    """方向追踪器：语义签名、方向权重自适应、方向报告。

    从 v5 engine 中 _structural_skeleton / _expr_signature / direction_report
    / _update_direction_weights 提取。
    """

    # [简化] 2026-08-10 微骨架关键字（与 v5 一致）
    _SKELETON_KEYWORDS = {
        'momsr', 'aroon', 'er', 'rsq', 'bb_width', 'atr', 'natr',
        'avg_true_range', 'true_range', 'kama', 'dema', 'tema',
        'tsf', 'linearreg', 'adx', 'cci', 'willr', 'macd',
        'ultosc', 'ht_dcperiod', 'minus_di', 'plus_di',
        'stoch', 'rsi', 'correl', 'beta', 'alpha',
    }

    # 11 个方向标签
    _DIRECTIONS = [
        'momentum', 'reversal', 'volatility', 'trend',
        'oscillator', 'statistical', 'volume', 'price',
        'math_transform', 'cycle', 'other'
    ]

    # 方向权重（start: uniform）
    _DIRECTION_WEIGHTS: List[float] = [1.0 / 11] * 11

    def __init__(self, update_every: int = 3):
        self.update_every = update_every
        self._direction_log: Dict[int, Dict[str, float]] = {}
        self._gen_best_per_dir: Dict[str, List[Tuple[int, float]]] = defaultdict(list)

    def classify(self, individual: Individual) -> str:
        """根据表达式 AST 分类到 11 个方向之一"""
        expr = individual.expression_str.lower()
        # 各类关键词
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
        """记录每代各方向的最优 fitness"""
        if gen % self.update_every != 0:
            return

        dir_best: Dict[str, float] = {}
        dir_best_ind: Dict[str, Individual] = {}

        for ind in population:
            if ind.fitness is None or ind.fitness < -900:
                continue
            d = self.classify(ind)
            if ind.fitness > dir_best.get(d, -999.0):
                dir_best[d] = ind.fitness
                dir_best_ind[d] = ind

        self._direction_log[gen] = dir_best

        for d, fit in dir_best.items():
            self._gen_best_per_dir[d].append((gen, fit))
            if len(self._gen_best_per_dir[d]) > 100:  # 只保留最近 100 代
                self._gen_best_per_dir[d] = self._gen_best_per_dir[d][-100:]

    def direction_report(self) -> Dict[str, Dict]:
        """生成方向报告（对标 v5 direction_report）"""
        report = {}
        for d in self._DIRECTIONS:
            entries = self._gen_best_per_dir.get(d, [])
            if entries:
                fits = [e[1] for e in entries]
                report[d] = {
                    'best': max(fits),
                    'mean': float(np.mean(fits)),
                    'trend': 'improving' if len(fits) > 1 and fits[-1] > fits[0] else 'stable',
                    'active_gens': len(entries),
                }
            else:
                report[d] = {'best': -999.0, 'mean': -999.0, 'trend': 'inactive', 'active_gens': 0}
        return report

    @property
    def weights(self) -> List[float]:
        return self._DIRECTION_WEIGHTS

    @property
    def directions(self) -> List[str]:
        return list(self._DIRECTIONS)

# [修复] 2026-08-31 删除 GenerationSnapshot 死代码：原为 type() 动态构造的
# 伪类（__init__ 为无操作 lambda），无任何使用方，误导阅读。
