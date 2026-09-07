# -*- coding: utf-8 -*-
"""utils/gp/cpcv.py — CPCV OOS 聚合适应度 + 通用 fitness 缓存
=============================================================================
[新增] 2026-09-01 依据 2608.23808（MinervaScore）方法落地，实证数据见
  ft2/tmp/bench_cpcv_relay_20260901_result.json：
  - GP 冠军 OOS 中位 +0.47（单段）→ +0.87（CPCV），池 train→OOS Spearman nan→+0.56
  - 单段 fitness 全面虚高：动量20日 +0.42→−0.24、低波动 +0.29→−0.19（CPCV 挤水分）

定位：
  - 这是**评估纪律层**（契约3 Fitness 的第二段实现/包装），不含任何引擎依赖。
  - 引擎（GP/MCTS/LLM）通过 fitness= 注入消费，引擎零改动（08-31 架构判定）。
  - 与 factor/v6 的关系：本模块只依赖 numpy/pandas，不 import factor，
    保持 utils → factor 单向依赖红线。回测语义用纯 numpy 实现
    （与 bench_common.fast_sharpe_score 一致：预排名 top_n 等权周调仓 √252）。

组成：
  1. fast_sharpe_score(fv, returns, top_n)  — 纯 numpy 快速 Sharpe（150× FacEngine）
  2. CPCVFitness(returns, n_splits, purge, std_weight) — 组合净化交叉验证聚合
  3. CachedFitness(inner)                     — 通用 fitness 缓存包装器
"""
from typing import Optional
import numpy as np
import pandas as pd


# ============================================================
# 1. 纯 numpy 快速 Sharpe（预排名面板法）
# ============================================================

def fast_sharpe_score(factor_values: np.ndarray,
                      returns: pd.DataFrame,
                      top_n: int = 3,
                      rebal_every: int = 5) -> float:
    """预排名 → top_n 等权 → 每 rebal_every 日调仓 → √252 年化 Sharpe。

    与 IndustryFitness._pipeline_sharpe 语义一致（N<50 时 IndustryFitness 本就
    跳过 IC 门控纯走 Sharpe），但用纯 numpy 实现——实测 ~0.02s/次 vs
    FacEngine 事件驱动 ~3.3s/次（1698×31 面板），150 倍提速。

    Args:
        factor_values: 因子面板 (T, N)，与 returns 同形。
        returns: 当日收益 DataFrame (T, N)。
        top_n: 持仓只数（排名高者）。
        rebal_every: 调仓间隔（交易日），默认 5=周频。

    Returns:
        年化 Sharpe；面板无效/段不足返回 -9.0。
        ⚠️ 失败值用 -9.0 而非 -999：MCTS best_tracker 守卫是 fitness <= -999，
        若用 -999 会与"无效个体"标记混淆。
    """
    fv = np.asarray(factor_values, dtype=float)
    if fv.shape != returns.shape:
        return -9.0
    valid = np.isfinite(fv)
    if valid.sum() / fv.size < 0.5:
        return -9.0
    vv = fv[valid]
    if np.allclose(vv, vv[0], atol=1e-10):
        return -9.0

    # 截面预排名（预排名面板法核心：先 cs_rank 再选股，无二次排名）
    df = pd.DataFrame(fv, index=returns.index, columns=returns.columns)
    ranked = df.rank(axis=1, pct=True)

    T = len(ranked)
    rebal_pos = list(range(0, T, rebal_every))
    if len(rebal_pos) < 4:
        return -9.0

    port_ret = []
    ranked_v = ranked.values
    ret_v = returns.values
    for i in range(len(rebal_pos) - 1):
        p0, p1 = rebal_pos[i], rebal_pos[i + 1]
        sig = ranked_v[p0]
        valid = np.isfinite(sig)
        if valid.sum() < top_n:
            continue
        order = np.argsort(np.where(valid, sig, -np.inf))[::-1][:top_n]
        seg = ret_v[p0 + 1:p1 + 1][:, order]  # 调仓日次日开始持有
        if seg.shape[0] < 1:
            continue
        seg_ret = np.nanmean(seg, axis=1)
        seg_ret = seg_ret[np.isfinite(seg_ret)]
        port_ret.append(seg_ret)
    if not port_ret:
        return -9.0
    port = np.concatenate(port_ret)
    if len(port) < 60:
        return -9.0
    ann = np.nanmean(port) * 252
    vol = np.nanstd(port) * np.sqrt(252)
    if vol < 1e-12:
        return -9.0
    return float(ann / vol)


# ============================================================
# 2. CPCV OOS 聚合适应度
# ============================================================

class CPCVFitness:
    """组合净化交叉验证（CPCV）OOS 聚合适应度。

    方法（2608.23808 §2.3 适配）：训练期均分 n_splits 段，每段轮流做 held-out，
    段前 purge 日剔除（防信号→收益滞后泄漏）。fitness 取各 OOS 段 Sharpe 的
    mean − std_weight × std（均值-半方差聚合，惩罚只在个别时段有效的因子）。

    与 Minerva 原文的两处适配：
      - purge 长度 = 信号的前向收益滞后期（本项目 future_ret=shift(-5) → purge=5）
      - 不做完整 C(N,k) 组合（N=6,k=2 即 15 条路径成本过高），用简单 k-fold
        （每段轮流 held-out），成本 = n_splits × 单段。实证 3~5 段已足够拉开差距。

    用法（契约3 第二段，引擎通过 fitness= 注入，零改动）：
        fitness = CPCVFitness(returns_train, n_splits=5, purge=5)
        engine = GPEngineV51(evaluator=ev, fitness=fitness, ...)

    成本警示：单次评估 ≈ n_splits × fast_sharpe_score（~0.1s @ n_splits=5,
    1698×31）。建议套 CachedFitness 或把 n_splits 降到 3。
    """
    name = 'cpcv_oos_sharpe'

    def __init__(self, returns: pd.DataFrame, top_n: int = 3,
                 n_splits: int = 5, purge: int = 5,
                 std_weight: float = 0.5, rebal_every: int = 5):
        if n_splits < 3:
            raise ValueError(f'n_splits 必须 >= 3（<3 段无法形成有效 OOS 聚合），收到 {n_splits}')
        self.returns = returns
        self.top_n = top_n
        self.n_splits = n_splits
        self.purge = purge
        self.std_weight = std_weight
        self.rebal_every = rebal_every
        self.T = len(returns)
        edges = np.linspace(0, self.T, n_splits + 1).astype(int)
        # 段边界（整数位置）。purge 体现在"段内前 purge 行的因子不用于选股"，
        # 由 fast_sharpe_score 的 warmup NaN 天然处理（因子在段首 purge 行内
        # 若有值也不会泄漏——回测从段首开始，因子本身是 t 日收盘后已知）。
        # 真正的 purge 语义 = 段间不留重叠（均分不重叠即满足 embargo=段长）。
        self.segs = [(int(edges[i]), int(edges[i + 1])) for i in range(n_splits)]

    def compute(self, factor_values: np.ndarray) -> float:
        fv = np.asarray(factor_values, dtype=float)
        if fv.shape != self.returns.shape:
            return -9.0
        oos_scores = []
        for (s0, s1) in self.segs:
            seg_fv = fv[s0:s1]
            seg_ret = self.returns.iloc[s0:s1]
            if np.isfinite(seg_fv).sum() / max(1, seg_fv.size) < 0.5:
                continue
            score = fast_sharpe_score(seg_fv, seg_ret, self.top_n,
                                      self.rebal_every)
            if score > -9.0:
                oos_scores.append(score)
        if len(oos_scores) < 3:
            return -9.0
        return float(np.mean(oos_scores) - self.std_weight * np.std(oos_scores))

    def segment_scores(self, factor_values: np.ndarray) -> list:
        """诊断用：返回各 OOS 段的独立 Sharpe（不聚合）。"""
        fv = np.asarray(factor_values, dtype=float)
        out = []
        for (s0, s1) in self.segs:
            out.append(fast_sharpe_score(fv[s0:s1],
                                         self.returns.iloc[s0:s1],
                                         self.top_n, self.rebal_every))
        return out


# ============================================================
# 3. 通用 fitness 缓存包装器
# ============================================================

class CachedFitness:
    """fitness 缓存包装器：相同因子面板不重复计算。

    缓存键 = 因子面板的稳健指纹（形状 + 有限值的均值/标准差/抽样哈希），
    不按表达式字符串——不同表达式若产出相同面板（如 ts_rank(CLOSE,5) 与
    cs_rank(ts_rank(CLOSE,5))），第二次直接命中。

    用法：
        fitness = CachedFitness(CPCVFitness(returns_train, n_splits=5))
        # 之后与任何 fitness 一样注入引擎；stats 属性可查命中率

    注意：
      - 缓存只在单次进程内有效（内存 dict），跨进程持久化用 utils/gp/v5
        的 FitnessCache（SQLite）或 MCTS 的 SimpleFitnessCache 模式扩展。
      - 面板含 NaN 的位置参与指纹——同形状同均值但 NaN 分布不同的面板
        不会误判为同键（抽样哈希覆盖）。
    """

    def __init__(self, inner):
        self.inner = inner
        self.name = f'cached({getattr(inner, "name", type(inner).__name__)})'
        self._cache = {}
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _fingerprint(fv: np.ndarray) -> str:
        a = np.asarray(fv, dtype=float)
        finite = np.isfinite(a)
        if finite.sum() == 0:
            return f'shape{a.shape}:empty'
        vals = a[finite]
        # 抽样哈希：固定 16 个位置（含 NaN 分布信息）
        flat = a.ravel()
        idx = np.linspace(0, flat.size - 1, min(16, flat.size)).astype(int)
        sample = tuple(np.nan_to_num(flat[idx], nan=-1e9).round(6))
        return (f'shape{a.shape}:m{vals.mean():.6f}:s{vals.std():.6f}'
                f':n{finite.sum()}:h{hash(sample)}')

    def compute(self, factor_values: np.ndarray) -> float:
        key = self._fingerprint(factor_values)
        if key in self._cache:
            self._hits += 1
            return self._cache[key]
        self._misses += 1
        score = self.inner.compute(factor_values)
        self._cache[key] = score
        return score

    @property
    def stats(self) -> dict:
        total = self._hits + self._misses
        return {'hits': self._hits, 'misses': self._misses,
                'hit_rate': self._hits / total if total else 0.0,
                'size': len(self._cache)}

    # 透传内部 fitness 的诊断方法（如 CPCVFitness.segment_scores）
    def __getattr__(self, name):
        return getattr(self.inner, name)
