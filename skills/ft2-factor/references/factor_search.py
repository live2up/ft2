# -*- coding: utf-8 -*-
"""
ft2-factor 参考模板 — GP v51 / MCTS v2 特征搜索（自包含，合成数据）
============================================================
来源: skill ft2-factor | 基于 factor.v6 评估硬件 + utils/gp.v51 + utils/mcts.v2

运行:
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python factor_search.py

契约3 两段式（核心范式）:
    make_evaluator(data) → evaluator(tree) → 面板 (T,N)
                                                  ↓
                              fitness.compute(面板) → float
                                                  ↓
                                        GPEngineV51（只做搜索调度）

铁律:
  1. evaluator 签名是 evaluator(tree)，data 由 make_evaluator 闭包 —— 不是 (data, tree)
  2. TreeGenConfig 必须从 utils.gp.v51.config 深层导入（未导出顶层）
  3. var_weights 是黑名单语义：未列出的变量一律禁用
  4. fitness 必须返回有限标量，NaN/常数面板会被判 -999
  5. 搜到的因子要走 ft2-backtest 做 full 回测 + WF，全样本 SR 不可信
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from factor.v6 import make_evaluator, FactorExpression          # noqa: E402
from utils.gp.v51 import GPEngineV51, EvolutionConfig           # noqa: E402
from utils.gp.v51.config import TreeGenConfig                   # noqa: E402 ★ 深层导入
from utils.search import SeedSpec                               # noqa: E402 契约1 种子接力


# ══════════════════════════════════════════════════════════════
# 合成面板数据（真实使用时替换为 d2_api / tushare）
# ══════════════════════════════════════════════════════════════
def make_panel(n_days=400, n_symbols=10, seed=42):
    """生成 OHLCV 面板字典 {列名: ndarray(T, N)}。"""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.02, (n_days, n_symbols)), axis=0))
    return {
        'CLOSE': close,
        'OPEN': close * (1 + rng.normal(0, 0.004, close.shape)),
        'HIGH': close * (1 + np.abs(rng.normal(0, 0.008, close.shape))),
        'LOW': close * (1 - np.abs(rng.normal(0, 0.008, close.shape))),
        'VOLUME': rng.integers(1e6, 5e6, close.shape).astype(float),
        'AMOUNT': rng.integers(1e8, 5e8, close.shape).astype(float),
    }


def _future_returns(data, horizon=5):
    """未来 N 日收益率（用于 IC 适应度）。"""
    c = data['CLOSE']
    fut = np.full_like(c, np.nan)
    fut[:-horizon] = c[horizon:] / c[:-horizon] - 1
    return fut


# ══════════════════════════════════════════════════════════════
# 适应度：契约3 第二段 compute(面板) → float
# ══════════════════════════════════════════════════════════════
class ICFitness:
    """截面 IC 均值适应度（最简单、最常用的因子适应度）。

    只要实现 compute(面板) -> float，就能注入任意搜索引擎。
    """

    def __init__(self, future_returns, min_valid=30):
        self.fut = future_returns
        self.min_valid = min_valid

    def compute(self, panel):
        fv = np.asarray(panel, dtype=float)
        if fv.ndim == 1:
            fv = fv.reshape(-1, 1)
        fv = np.nan_to_num(fv, nan=0.0, posinf=0.0, neginf=0.0)
        if np.nanstd(fv) < 1e-10:          # ★ 常数面板 → 必须返回有限值，不能 NaN
            return -999.0
        ic_series = []
        for t in range(fv.shape[0]):
            x, y = fv[t], self.fut[t]
            m = np.isfinite(x) & np.isfinite(y)
            if m.sum() < 3:
                continue
            sx, sy = np.std(x[m]), np.std(y[m])
            if sx < 1e-12 or sy < 1e-12:
                continue
            ic_series.append(np.corrcoef(x[m], y[m])[0, 1])
        if len(ic_series) < self.min_valid:
            return -999.0
        return float(np.mean(ic_series))


class DescriptiveFitnessDemo:
    """描述性适应度（AI_tez 风格）：不预测收益，评价"描述市场结构的能力"。

    三维度: 区分度 0.6 / 熵 0.2 / 稳定性 0.2
    真实项目用 AI_tez 的 shared.DescriptiveFitness（带自指惩罚与行为矩阵）；
    这里给一个最小可跑版本说明接口契约。

    ★ 维度对齐铁律: 行为矩阵必须与特征同长度——单标的场景 behaviors 是
    (T, 4) 逐日行为，特征是 (T,) 逐日因子值，hi/lo 掩码按"天"切行为分布。
    （本 demo 初版曾把行为矩阵建成 (N, 4) 按标的，掩码按天切 → IndexError
    被引擎吞成 -999 → best() 返回 None 而非报错，排查了很久。）
    """

    def __init__(self, data, w_disc=0.6, w_ent=0.2, w_stab=0.2, warmup=20):
        self.w = (w_disc, w_ent, w_stab)
        self.behaviors = self._build_behaviors(data, warmup)

    @staticmethod
    def _build_behaviors(data, warmup=20):
        """日级行为矩阵 (T, 4)：波动 / 趋势 / 量能变化 / 方向（取第 0 列标的）。"""
        c = data['CLOSE'][:, 0]
        v = data['VOLUME'][:, 0]
        ret = np.diff(c, prepend=c[:1])
        s = pd.Series(ret)
        return np.column_stack([
            s.rolling(warmup).std().to_numpy(),                             # 波动
            s.rolling(warmup).mean().to_numpy(),                            # 趋势
            np.log1p(v / pd.Series(v).rolling(warmup).mean().to_numpy()),   # 量能变化
            np.sign(ret),                                                   # 方向
        ])

    @staticmethod
    def _cohen_d(a, b):
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        if len(a) < 5 or len(b) < 5:
            return 0.0
        sa, sb = np.std(a, ddof=1), np.std(b, ddof=1)
        pooled = np.sqrt(((len(a) - 1) * sa ** 2 + (len(b) - 1) * sb ** 2) / (len(a) + len(b) - 2))
        return 0.0 if pooled < 1e-12 else (np.mean(a) - np.mean(b)) / pooled

    def compute(self, panel):
        fv = np.asarray(panel, dtype=float)
        if fv.ndim == 1:
            fv = fv.reshape(-1, 1)
        fv = np.nan_to_num(fv, nan=0.0, posinf=0.0, neginf=0.0)
        if np.nanstd(fv) < 1e-10:
            return -999.0
        # ★ 维度哨兵: 特征长度必须等于行为矩阵行数，不等直接判废
        if fv.shape[0] != self.behaviors.shape[0]:
            return -999.0
        # 取第 0 列做时序特征（单标的场景）
        f = fv[:, 0]
        med = np.median(f)
        hi, lo = f >= med, f < med
        # 区分度：特征高低段 → 截面行为差异
        disc = float(np.mean([abs(self._cohen_d(self.behaviors[hi, k], self.behaviors[lo, k]))
                              for k in range(self.behaviors.shape[1])]))
        # 熵：分布信息量（防退化）
        hist, _ = np.histogram(f, bins=20, density=True)
        p = hist / (hist.sum() + 1e-12)
        ent = float(-(p[p > 0] * np.log(p[p > 0])).sum() / np.log(20))
        # 稳定性：lag-1 自相关
        if len(f) > 2 and np.nanstd(f) > 1e-12:
            stab = float(np.corrcoef(f[:-1], f[1:])[0, 1])
        else:
            stab = 0.0
        stab = 0.0 if not np.isfinite(stab) else abs(stab)
        wd, we, ws = self.w
        return wd * disc + we * ent + ws * stab


# ══════════════════════════════════════════════════════════════
# 模板 A — 标准 GP 搜索（IC 适应度）
# ══════════════════════════════════════════════════════════════
def template_a_gp_ic():
    data = make_panel()
    fut = _future_returns(data)

    evaluator = make_evaluator(data)                  # ★ data 在此闭包
    fitness = ICFitness(fut)

    # 权重聚焦：★ 6 个变量全写（否则未列的被禁用），AMOUNT/VOLUME 偏置
    tree_config = TreeGenConfig(
        var_weights={'CLOSE': 1, 'OPEN': 1, 'HIGH': 1, 'LOW': 1, 'VOLUME': 2, 'AMOUNT': 2.5},
        ts_weights={'ts_rank': 2, 'ts_roc': 2, 'ts_mean': 1, 'ts_std': 1, 'ts_zscore': 1},
        math_weights={'log': 1, 'sqrt': 1, 'abs': 1},
        mode='continuous',                            # 纯数值因子（非布尔信号）
    )
    evo = EvolutionConfig(population_size=60, generations=6, max_depth=4,
                          parsimony_penalty=0.001, random_inject_ratio=0.05)

    # ★ 种子接力（契约1）：v51 是 seeds=List[SeedSpec]，不是 v5 的 seed_expressions=[str]
    seeds = [
        SeedSpec(expression='ts_roc(CLOSE, 20)', source='human'),
        SeedSpec(expression='ts_rank(AMOUNT, 10)', source='human'),
    ]

    engine = GPEngineV51(
        evaluator=evaluator,
        fitness=fitness,
        tree_config=tree_config,
        evo_config=evo,
        seeds=seeds,
        metric='ic_forward5',                         # 契约2 评分标签: {评分名}_{关键参数}
        random_seed=42,
    )
    print('[模板A GP 搜索]', engine.summary())
    engine.run(verbose=True)

    best = engine.best()
    print(f'\n[A] 冠军: {best.expression_str}')
    print(f'     fitness={best.fitness:.4f}  depth={best.depth}  nodes={best.node_count}')
    print('\n--- Top5 ---')
    for i, ind in enumerate(engine.top(5), 1):
        print(f'{i}. {ind.fitness:+.4f}  d{ind.depth}  {ind.expression_str}')
    return engine


# ══════════════════════════════════════════════════════════════
# 模板 B — 描述性适应度搜索（AI_tez 风格）
# ══════════════════════════════════════════════════════════════
def template_b_descriptive():
    data = make_panel(n_days=400, n_symbols=10, seed=7)
    evaluator = make_evaluator(data)
    fitness = DescriptiveFitnessDemo(data)

    tree_config = TreeGenConfig(
        var_weights={'CLOSE': 1, 'OPEN': 1, 'HIGH': 1, 'LOW': 1, 'VOLUME': 2, 'AMOUNT': 2},
        mode='continuous',
    )
    evo = EvolutionConfig(population_size=50, generations=5, max_depth=4)

    engine = GPEngineV51(evaluator=evaluator, fitness=fitness,
                         tree_config=tree_config, evo_config=evo,
                         metric='descriptive', random_seed=42)
    engine.run(verbose=False)
    best = engine.best()
    if best is None:
        # ★ fitness 内部异常被引擎静默吞成 -999（evaluator.py try/except），
        #   症状是 best() 返回 None 而不是报错。调试法: 在引擎外对种群个体
        #   手动跑两段式，让真实异常暴露。
        probe = engine._pop[0]                      # 私有字段，仅调试用
        panel = evaluator(probe.tree)               # 半段1: 表达式 → 面板
        score = fitness.compute(panel)              # 半段2: 真实异常在此抛出
        raise RuntimeError(f'模板B 全员 -999: 手动复现 compute={score!r}，'
                           f'检查 fitness 维度/异常（见 DescriptiveFitnessDemo 文档串）')
    print(f'\n[B] 描述性冠军: {best.expression_str}  fitness={best.fitness:.4f}')
    print('    ⚠ 警惕自指平凡解：若冠军形如 log(log(VOLUME)) 只是复现某行为列，'
          '需启用自指惩罚或换区分对象（见 AI_tez exp1）')
    return engine


# ══════════════════════════════════════════════════════════════
# 模板 C — 冠军表达式 → 回测验证（衔接 ft2-backtest）
# ══════════════════════════════════════════════════════════════
def template_c_verify(expr_str, data=None):
    """搜到冠军后，必须走 full 回测 + WF，不能用搜索 fitness 当结论。"""
    data = data or make_panel()
    fv = FactorExpression(expr_str).evaluate(data)
    print(f'[C] 表达式 {expr_str}')
    print(f'    面板 shape={np.asarray(fv).shape}  '
          f'std={np.nanstd(fv):.6f}  有限值占比={np.isfinite(fv).mean():.1%}')
    print('    下一步: panel → FacEngine.backtest(..., mode="full") → WF 分段验证')
    print('    详见 skill ft2-backtest')
    return fv


if __name__ == '__main__':
    print('=' * 64)
    eng_a = template_a_gp_ic()
    print('=' * 64)
    template_b_descriptive()
    print('=' * 64)
    template_c_verify(eng_a.best().expression_str)
    print('=' * 64)
