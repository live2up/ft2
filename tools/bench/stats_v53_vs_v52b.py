# -*- coding: utf-8 -*-
"""读对照产物，打印分布统计量（均值/标准差/极值/胜率）。

[位置] 2026-10-29 自 `tmp/` 迁入 `tools/bench/` 并入库（配套 `v53_vs_v52b.py`）。
输入：`tools/bench/output_gpv53/v52b_vs_v53.json`（由 v53_vs_v52b.py 生成）
运行：`python tools/bench/stats_v53_vs_v52b.py`
"""
import json
import os

import numpy as np

P = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 'output_gpv53', 'v52b_vs_v53.json')

with open(P, encoding='utf-8') as f:
    d = json.load(f)

a = np.array([r['v52b']['best_fitness'] for r in d['per_seed']], dtype=float)
b = np.array([r['v53']['best_fitness'] for r in d['per_seed']], dtype=float)
ea = np.array([r['v52b']['evaluations'] for r in d['per_seed']], dtype=float)
eb = np.array([r['v53']['evaluations'] for r in d['per_seed']], dtype=float)
ta = np.array([r['v52b']['elapsed'] for r in d['per_seed']], dtype=float)
tb = np.array([r['v53']['elapsed'] for r in d['per_seed']], dtype=float)

print('seeds =', [r['seed'] for r in d['per_seed']])
for name, x in (('v52b', a), ('v53 ', b)):
    print(f'{name}: mean={x.mean():.4f} std={x.std():.4f} '
          f'min={x.min():.4f} max={x.max():.4f}')
print(f'差值: mean={b.mean() - a.mean():+.4f} '
      f'相对={100 * (b.mean() - a.mean()) / a.mean():+.1f}%')
print(f'v53 胜/平: {int((b >= a).sum())}/{len(a)}')
print(f'评估次数: v52b {ea.mean():.0f} vs v53 {eb.mean():.0f}')
print(f'耗时: v52b {ta.mean():.0f}s vs v53 {tb.mean():.0f}s')
print(f'v52b 最好 seed ({a.max():.4f}) < v53 均值 ({b.mean():.4f}): '
      f'{bool(a.max() < b.mean())}')
