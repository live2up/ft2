# -*- coding: utf-8 -*-
"""gp/v52b vs gp/v53 同题对照（真实 31 行业面板；**不要求同 seed 逐位一致**）。

[位置] 2026-10-29 自 `tmp/gpv53_vs_v52b.py` 迁入 `tools/bench/` 并入库——
  对照基线要"可复现"，脚本必须进 git（此前放 tmp/ 被 .gitignore 忽略，
  换机器 clone 后对比能力即消失）。

口径（公平性前提 —— 三者必须一致才可比）：
  · 同一份数据（AI_yinzi ensure_data 离线 parquet）
  · 同一份评估硬件语义：evaluator(tree) = eval_panel(tree, data, ranked=True)
    （v52b 走 v3 `eval_panel`，v53 走 v4 `eval_panel`）
  · 同一个适应度：FacEngine.backtest(mode='vector') 的 Sharpe（top_n=2, rebalance='D'）
  · 同一份搜索空间声明（同一 `weights` 组语法）与同一套 EvolutionConfig

断代声明（用户 2026-10-08 拍板）：两引擎**采样 rng 消耗顺序不同**，故不比对
逐位一致；比对"最优分数 + 收敛曲线 + 池构成 + 失败率"，即验证**换引擎未伤性能**。

运行：
    cd D:/01-Doc/Quant/ft2
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python tools/bench/v53_vs_v52b.py
产物：
    tools/bench/output_gpv53/v52b_vs_v53.json  → 再用 stats_v53_vs_v52b.py 看分布
外部依赖：
    需同机存在 `../d2`（shared.data_loader）与 `../AI_yinzi`（离线 parquet）。
    缺任一项时脚本会在 import 处明确失败——这是刻意的（不静默跳过）。
"""
import os
import sys
import time
import json

import numpy as np
import pandas as pd

# [调整] 2026-10-29：绝对路径改为"相对本仓库位置"推导，避免换机器/换用户名即失效。
_HERE = os.path.dirname(os.path.abspath(__file__))
FT2 = os.path.abspath(os.path.join(_HERE, '..', '..'))
_QUANT_ROOT = os.path.dirname(FT2)
D2 = os.path.join(_QUANT_ROOT, 'd2')
YINZI = os.path.join(_QUANT_ROOT, 'AI_yinzi')
for _p in (FT2, D2, YINZI):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from shared.data_loader import ensure_data                      # noqa: E402
from factor.v6 import FacEngine                                 # noqa: E402

from utils.ast.v3 import eval_panel as v3_eval_panel            # noqa: E402
from utils.ast.v4 import eval_panel as v4_eval_panel            # noqa: E402

from utils.gp.v52b import GPEngineV52B                          # noqa: E402
from utils.gp.v52b.config import (TreeGenConfig as TG52B,       # noqa: E402
                                  EvolutionConfig as EC52B)
from utils.gp.v53 import GPEngineV53                            # noqa: E402
from utils.gp.v53.config import (TreeGenConfig as TG53,          # noqa: E402
                                 EvolutionConfig as EC53)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output_gpv53')
os.makedirs(OUT, exist_ok=True)

POP, GENS, DEPTH = 80, 6, 3
# [调整] 2026-10-08：单 seed 的"谁更优"不具备统计意义（本项目纪律：多 seed 交叉
#   验证）。主判据是"迁移未伤性能" ⇒ 用种子分布看（均值/最差/胜率），而非取最好
#   看的那次。2026-10-08 晚：3 → **5**（用户两轮指认"覆盖不代表真实需求"后，
#   分布证据由 3 seed 升为 5 seed）。2026-10-08 更晚：5 → **10**（回应 §9.5
#   "5 seed 不足以定性"的方差问题；增量 runner `gpv53_seeds_6to10.py` 属一次性
#   探针、未入库，其结论已并入本节注释与归档文档）。
SEEDS = [42, 123, 456, 789, 1001, 2027, 2718, 3141, 5555, 8642]
TOP_N, REBALANCE = 2, 'D'

WEIGHTS = {'momentum': 4.0, 'trend': 3.0, 'volatility': 3.0, 'stats': 2.0,
           'location': 1.5, 'relation': 1.5, 'math': 2.0, 'cross_section': 2.0}
VAR_WEIGHTS = {'AMOUNT': 2.5, 'VOLUME': 2.0, 'CLOSE': 3.0,
               'OPEN': 1.0, 'HIGH': 1.0, 'LOW': 1.0}


class SRFitness:
    """适应度 = vector 模式 Sharpe（两引擎共用同一实现，保证可比）。"""

    name = 'vector_sr'

    def __init__(self, returns):
        self.returns = returns
        self.n_eval = 0
        self.n_fail = 0

    def compute(self, factor_values):
        self.n_eval += 1
        fv_arr = np.asarray(factor_values, dtype=float)
        T, N = fv_arr.shape
        fv = pd.DataFrame(fv_arr, index=self.returns.index[:T],
                          columns=self.returns.columns[:N])
        try:
            analyzer = FacEngine.backtest(fv, returns=self.returns,
                                          top_n=TOP_N, rebalance=REBALANCE,
                                          mode='vector')
            sr = analyzer.sharpe_ratio()
        except Exception:                                       # noqa: BLE001
            self.n_fail += 1
            return -999.0
        if sr is None or not np.isfinite(sr):
            self.n_fail += 1
            return -999.0
        return float(sr)


def _run_v52b(data, returns, seed):
    evaluator = (lambda tree: v3_eval_panel(tree, data, ranked=True))
    fitness = SRFitness(returns)
    tree_config = TG52B(weights=dict(WEIGHTS), var_weights=dict(VAR_WEIGHTS),
                        mode='continuous')
    evo = EC52B(population_size=POP, generations=GENS, max_depth=DEPTH,
                tournament_size=7, elite_ratio=0.1, crossover_prob=0.7,
                mutation_prob=0.3, stagnation_threshold=5,
                parsimony_penalty=0.001)
    engine = GPEngineV52B(evaluator=evaluator, fitness=fitness,
                          tree_config=tree_config, evo_config=evo,
                          metric='vector_sr_d', random_seed=seed)
    curve = []
    t0 = time.time()
    report = engine.run(verbose=False,
                        callback=lambda g, b, s: curve.append(
                            {'gen': g, 'best_fitness': s['best_fitness'],
                             'avg_fitness': s['avg_fitness'],
                             'valid_count': s['valid_count']}))
    elapsed = time.time() - t0
    sr = engine.to_search_report()
    best = engine.best()
    return {'engine': 'gp/v52b', 'seed': seed, 'report': report, 'best': best,
            'sr': sr, 'curve': curve, 'elapsed': elapsed, 'fitness': fitness}


def _run_v53(data, returns, seed):
    evaluator = (lambda tree: v4_eval_panel(tree, data, ranked=True))
    fitness = SRFitness(returns)
    tree_config = TG53(weights=dict(WEIGHTS), var_weights=dict(VAR_WEIGHTS),
                       mode='continuous')
    evo = EC53(population_size=POP, generations=GENS, max_depth=DEPTH,
               tournament_size=7, elite_ratio=0.1, crossover_prob=0.7,
               mutation_prob=0.3, stagnation_threshold=5,
               parsimony_penalty=0.001)
    engine = GPEngineV53(evaluator=evaluator, fitness=fitness,
                         tree_config=tree_config, evo_config=evo,
                         metric='vector_sr_d', random_seed=seed)
    curve = []
    t0 = time.time()
    report = engine.run(verbose=False,
                        callback=lambda g, b, s: curve.append(
                            {'gen': g, 'best_fitness': s['best_fitness'],
                             'avg_fitness': s['avg_fitness'],
                             'valid_count': s['valid_count']}))
    elapsed = time.time() - t0
    sr = engine.to_search_report()
    best = engine.best()
    return {'engine': 'gp/v53', 'seed': seed, 'report': report, 'best': best,
            'sr': sr, 'curve': curve, 'elapsed': elapsed, 'fitness': fitness}


def main():
    d = ensure_data(_force_local=True)
    panel, returns = d['panel'], d['returns']
    data = {k: np.asarray(v, dtype=float)
            for k, v in panel.items()
            if isinstance(v, np.ndarray) and v.ndim == 2}
    print('数据: 面板 %s | 品种 %d | 预算 pop=%d gen=%d depth=%d | seeds=%s'
          % (data['close'].shape, len(d['symbols']), POP, GENS, DEPTH, SEEDS))

    per_seed = []
    for seed in SEEDS:
        row = {'seed': seed}
        for name, fn in (('v52b', _run_v52b), ('v53', _run_v53)):
            print('>>> seed=%s 运行 %s ...' % (seed, name))
            r = fn(data, returns, seed)
            row[name] = r
            print('    best=%r  evals=%s  %.1fs  fail=%.2f%%'
                  % (r['report']['best_fitness'], r['sr'].evaluations,
                     r['elapsed'],
                     100.0 * r['fitness'].n_fail / max(r['fitness'].n_eval, 1)))
        per_seed.append(row)

    print('\n' + '=' * 78)
    print('同题对照（断代口径：不要求同 seed 逐位一致）')
    print('=' * 78)
    print('| seed | v52b best | v53 best | 差值 | v52b 秒 | v53 秒 |')
    print('|---|---:|---:|---:|---:|---:|')
    wins = 0
    fb, fc, tb, tc = [], [], [], []
    for row in per_seed:
        a, b = row['v52b'], row['v53']
        fa = a['report']['best_fitness']
        fb_ = b['report']['best_fitness']
        fb.append(fa)
        fc.append(fb_)
        tb.append(a['elapsed'])
        tc.append(b['elapsed'])
        wins += 1 if fb_ >= fa else 0
        print('| %s | %.4f | %.4f | %+.4f | %.0f | %.0f |'
              % (row['seed'], fa, fb_, fb_ - fa, a['elapsed'], b['elapsed']))
    print('| **均值** | **%.4f** | **%.4f** | **%+.4f** | **%.0f** | **%.0f** |'
          % (sum(fb) / len(fb), sum(fc) / len(fc),
             (sum(fc) - sum(fb)) / len(fb), sum(tb) / len(tb), sum(tc) / len(tc)))
    print('\nv53 ≥ v52b 的种子数: %d / %d' % (wins, len(per_seed)))

    print('\n收敛曲线（seed=%s，每代 best_fitness）' % SEEDS[0])
    a, b = per_seed[0]['v52b'], per_seed[0]['v53']
    print('| gen | v52b | v53 |')
    print('|---|---|---|')
    for i in range(max(len(a['curve']), len(b['curve']))):
        va = a['curve'][i]['best_fitness'] if i < len(a['curve']) else None
        vb = b['curve'][i]['best_fitness'] if i < len(b['curve']) else None
        print('| %d | %s | %s |'
              % (i, ('%.4f' % va) if va is not None else '-',
                 ('%.4f' % vb) if vb is not None else '-'))
    for row in per_seed:
        print('seed=%s 冠军: v52b `%s` | v53 `%s`'
              % (row['seed'], row['v52b']['report']['best_expression'],
                 row['v53']['report']['best_expression']))

    payload = {
        'budget': {'pop': POP, 'gens': GENS, 'depth': DEPTH, 'seeds': SEEDS,
                   'top_n': TOP_N, 'rebalance': REBALANCE},
        'panel_shape': list(data['close'].shape),
        'per_seed': [
            {'seed': r['seed'],
             'v52b': {'best_fitness': r['v52b']['report']['best_fitness'],
                      'best_expression': r['v52b']['report']['best_expression'],
                      'evaluations': r['v52b']['sr'].evaluations,
                      'elapsed': r['v52b']['elapsed'],
                      'curve': r['v52b']['curve'],
                      'pool': [[s.expression, s.score]
                               for s in r['v52b']['sr'].best_pool]},
             'v53': {'best_fitness': r['v53']['report']['best_fitness'],
                     'best_expression': r['v53']['report']['best_expression'],
                     'evaluations': r['v53']['sr'].evaluations,
                     'elapsed': r['v53']['elapsed'],
                     'curve': r['v53']['curve'],
                     'pool': [[s.expression, s.score]
                              for s in r['v53']['sr'].best_pool]}}
            for r in per_seed],
        'summary': {'v52b_mean': sum(fb) / len(fb),
                    'v53_mean': sum(fc) / len(fc),
                    'v53_wins': wins, 'n_seeds': len(per_seed)},
    }
    path = os.path.join(OUT, 'v52b_vs_v53.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
    print('\n产物: %s' % path)


if __name__ == '__main__':
    main()
