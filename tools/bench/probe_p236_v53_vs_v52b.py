# -*- coding: utf-8 -*-
"""定向实测 P2-36（软偏置变量越界）在 v52b / v53 的状态。

[位置] 2026-10-29 自 `tmp/` 迁入 `tools/bench/` 并入库（对照基线要可复现）。

背景：P2-36（`gp升级方案.md` §5.3 挂账）＝ 只声明 `var_weights`（软偏置、不设
`var_allowlist`）时，主通道受 `allowed_variables` 约束，但**探索通道 / 子树替换变异**
经 `_unbiased_cfg` 重建配置（其 `resolved.variables` 为空 ⇒ 回落默认变量池）⇒
生成侧越界。文档记 v52 注释声称闭合但"**是否真闭合未测**"，四代均无定向用例。

本探针回答三问（不修改任何源码）：
  Q1 生成侧：`_random_tree_explore(cfg)` 的原始产物是否越界？
  Q2 验证侧：跑完一轮后**进入评估**的个体（= 已过闸）变量集是否闭合？
  Q3 结论：v52b 是否仍开着？v53 是否由第二道闸兜住？

判据：变量集超出 {CLOSE} 即为越界。触发条件复刻 P2-36：
`weights={'ts_mean','ts_std','ts_rank'}` + `var_weights={'CLOSE': 1.0}`，
**不设** `var_allowlist` / `scope.variables`。

运行：`python tools/bench/probe_p236_v53_vs_v52b.py`
"""
from __future__ import annotations

import ast as _pyast
import os
import random
import sys

import numpy as np

# [调整] 2026-10-29：绝对路径 → 相对本仓库位置推导（换机器不再失效）。
sys.path.insert(0, os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..')))

# ── 合成面板（自包含，不依赖 factor/d2）──
_T, _N = 90, 5
_SCOPE = {'CLOSE'}                      # 用户软偏置只点名 CLOSE
_WEIGHTS = {'ts_mean': 1, 'ts_std': 1, 'ts_rank': 1}


def _mk(base, seed):
    rng = np.random.RandomState(seed)
    x = base + np.cumsum(rng.randn(_T, _N), axis=0)
    return np.abs(x) + 0.5


_DATA = {k: _mk(b, i) for i, (k, b) in enumerate(
    [('OPEN', 10), ('HIGH', 11), ('LOW', 9), ('CLOSE', 10),
     ('VOLUME', 1e6), ('AMOUNT', 1e7)])}


def _vars_v4(tree):
    from utils.ast.v4 import Var, walk
    return {n.name.upper() for n in walk(tree) if isinstance(n, Var)}


def _vars_v3(tree):
    """v3 树里的**变量名**（排除函数名 —— v3 的 `Call.func` 也是 `ast.Name`）。"""
    funcs = set()
    for n in _pyast.walk(tree):
        if isinstance(n, _pyast.Call) and isinstance(n.func, _pyast.Name):
            funcs.add(id(n.func))
    out = set()
    for n in _pyast.walk(tree):
        if isinstance(n, _pyast.Name) and id(n) not in funcs \
                and n.id not in ('True', 'False', 'None', 'math'):
            out.add(n.id.upper())
    return out


class _Recorder:
    """记录型 evaluator：每个**进入评估**的树都会经过闸（population._constraint_check）。"""

    def __init__(self, panel_fn):
        self.panel_fn = panel_fn
        self.trees = []

    def __call__(self, tree):
        self.trees.append(tree)
        return self.panel_fn(tree)


class _Fit:
    name = 'std'

    def compute(self, fv):
        v = np.asarray(fv, dtype=float)
        v = v[np.isfinite(v)]
        return float(np.std(v)) if v.size else -999.0


def _report(tag, var_sets):
    bad = sorted({v for s in var_sets for v in (s - _SCOPE)})
    print(f'  {tag:<26} n={len(var_sets):<4} 越界变量={bad if bad else "无"}')
    return bad


def main() -> int:
    from utils.ast.v3 import eval_panel as panel3
    from utils.ast.v4 import eval_panel as panel4
    from utils.gp.v52b import GPEngineV52B
    from utils.gp.v52b.config import EvolutionConfig as Evo52, \
        TreeGenConfig as Cfg52
    from utils.gp.v53 import EvolutionConfig as Evo53, GPEngineV53, \
        TreeGenConfig as Cfg53

    print(f'触发条件: weights={_WEIGHTS} + var_weights={{"CLOSE": 1.0}}'
          f'（不设 var_allowlist）')

    # ── Q1 生成侧：探索通道的原始产物（不经闸）──
    print('\n[Q1] 生成侧 `_random_tree_explore` 原始产物（不经闸）')
    from utils.gp.v52b.tree_gen import _random_tree_explore as rt52
    cfg = Cfg52(rng=random.Random(7), weights=dict(_WEIGHTS),
                var_weights={'CLOSE': 1.0})
    _report('v52b explore 原始',
            [_vars_v3(rt52(cfg, max_depth=3)) for _ in range(12)])

    from utils.gp.v53.tree_gen import _random_tree_explore as rt53
    cfg = Cfg53(rng=random.Random(7), weights=dict(_WEIGHTS),
                var_weights={'CLOSE': 1.0})
    _report('v53  explore 原始',
            [_vars_v4(rt53(cfg, max_depth=3)) for _ in range(12)])

    # ── Q2 验证侧：跑一轮，看"进入评估"的个体是否闭合 ──
    print('\n[Q2] 跑一轮（pop=30, gen=3, depth=3, seed=1）后进入评估的个体')
    results = {}

    rec52 = _Recorder(panel3)
    eng52 = GPEngineV52B(
        evaluator=rec52, fitness=_Fit(),
        tree_config=Cfg52(rng=random.Random(3), weights=dict(_WEIGHTS),
                          var_weights={'CLOSE': 1.0}),
        evo_config=Evo52(population_size=30, generations=3, max_depth=3),
        random_seed=1, metric='probe')
    eng52.run(verbose=False)
    results['v52b'] = _report('v52b 进入评估',
                              [_vars_v3(t) for t in rec52.trees])

    rec53 = _Recorder(panel4)
    eng53 = GPEngineV53(
        evaluator=rec53, fitness=_Fit(),
        tree_config=Cfg53(rng=random.Random(3), weights=dict(_WEIGHTS),
                          var_weights={'CLOSE': 1.0}),
        evo_config=Evo53(population_size=30, generations=3, max_depth=3),
        random_seed=1, metric='probe')
    eng53.run(verbose=False)
    results['v53'] = _report('v53  进入评估',
                             [_vars_v4(t) for t in rec53.trees])

    # ── Q3 结论 ──
    print('\n[Q3] 结论')
    print(f'  v52b：越界={results["v52b"] or "无"}  ⇒ '
          f'{"仍开着（P2-36 未闭合）" if results["v52b"] else "已闭合"}')
    print(f'  v53 ：越界={results["v53"] or "无"}  ⇒ '
          f'{"闸未兜住" if results["v53"] else "验证侧零越界（2026-10-08 v9 起生成侧亦已闭合）"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
