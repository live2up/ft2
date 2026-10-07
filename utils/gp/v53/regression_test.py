# -*- coding: utf-8 -*-
"""utils/gp/v53 回归测试 — GP v53（ast v4 原生）的入库红线

[新增] 2026-10-08 gpv53 波二。为什么必须入库：v53 是本仓库**首个 ast v4 消费端**，
  v4 契约面（`SampleSpace` / 路径手术 / `ScopeFacts` 校验）此前无任何真实使用者，
  只有把"造树→变异→交叉→去重→编排→报告"整条链固化，才能真正把 v4 的消费面
  钉住（《astv4方案.md》C2「完善性以真实消费端为准」）。

验收口径（断代后，用户 2026-10-08 拍板）：
  ① 造树/变异/交叉的产物**合法**（过 v4 `ScopeFacts.violations`）且深度受控；
  ② `expr_str` 产物**可被 v4 parse 回收**且求值同值（种子接力的前提）；
  ③ **同 seed 可复现**（不做跨引擎对拍）；
  ④ 引擎装配面：协议闸显式报错、`SearchReport` 字段齐、去重池正确。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest utils/gp/v53/regression_test.py -q
      python utils/gp/v53/regression_test.py
"""
from __future__ import annotations

import random
import sys
import traceback

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast.v4 import (Call, depth, eval_panel, expr_str,  # noqa: E402
                         parse_expression, same)
from utils.gp.v53 import (EvolutionConfig, GPEngineV53, Individual,  # noqa: E402
                         TreeGenConfig)
from utils.gp.v53.operators import (DefaultCrossoverOperator,  # noqa: E402
                                    MutationPipeline)
from utils.gp.v53.tracking import BestTracker  # noqa: E402
from utils.gp.v53.tree_gen import (_mutate_insert_condition,  # noqa: E402
                                   _mutate_logic, _mutate_param,
                                   _mutate_subtree, _random_tree,
                                   _random_tree_explore)


# ============================================================
# 合成数据与评估硬件（不依赖 factor/d2，保证本测试自包含）
# ============================================================

_T, _N = 120, 5


def _mk(base, seed):
    rng = np.random.RandomState(seed)
    x = base + np.cumsum(rng.randn(_T, _N), axis=0)
    x[rng.rand(_T, _N) < 0.02] = np.nan
    return np.abs(x) + 0.5


DATA = {k: _mk(b, i) for i, (k, b) in enumerate(
    [('OPEN', 10), ('HIGH', 11), ('LOW', 9), ('CLOSE', 10),
     ('VOLUME', 1e6), ('AMOUNT', 1e7)])}


def _evaluator(tree):
    """契约3 第一段：IR 树 → 因子面板。"""
    return eval_panel(tree, DATA, ranked=True)


class _Fitness:
    """契约3 第二段：面板 → 标量（截面离散度，够区分即可）。"""

    name = 'synthetic_std'

    def compute(self, factor_values):
        fv = np.asarray(factor_values, dtype=float)
        v = fv[np.isfinite(fv)]
        if v.size == 0:
            return -999.0
        return float(np.std(v))


def _cfg(seed=0, **kw):
    return TreeGenConfig(rng=random.Random(seed), **kw)


# ============================================================
# A. 造树（合法性 / 深度 / 打印可回收 / 同 seed 复现）
# ============================================================

def test_random_tree_legal_and_roundtrip():
    """造树合法性 + 深度受控 + **打印→回收结构无损**。

    [调整] 2026-10-08 波三：判据从"能解析 + 值相同"升级为"**结构相同**（`same`）"。
    v4 侧同批修了 3 类"打印-回收结构不一致"缺陷（负数字面量 / 三元嵌套 / 同名
    布尔嵌套）——只有结构相等才能保证 `canonical_key` 稳定（去重与种子接力不失配）。
    本用例在波三前会红；真实链路上曾因此把 `max_depth=4` 的池误报出 depth=5 成员。
    """
    cfg = _cfg(1)
    worst = 0
    for _ in range(40):
        t = _random_tree(cfg, max_depth=4)
        worst = max(worst, depth(t))
        assert cfg.facts.violations(t) == [], (expr_str(t),
                                               cfg.facts.violations(t))
        s = expr_str(t)
        assert s and s != '<invalid>', '打印失败'
        t2 = parse_expression(s)                  # 必须可回收（种子接力前提）
        assert same(t, t2), ('打印-回收结构不一致', s)
        np.testing.assert_array_equal(
            np.nan_to_num(eval_panel(t, DATA, ranked=True)),
            np.nan_to_num(eval_panel(t2, DATA, ranked=True)))
    assert worst <= 4, f'造树越界: {worst}'


def test_random_tree_reproducible_same_seed():
    """同 seed 两次造树逐位一致（断代后的复现口径）。"""
    a = [_random_tree(_cfg(3), 4) for _ in range(6)]
    b = [_random_tree(_cfg(3), 4) for _ in range(6)]
    assert all(same(x, y) for x, y in zip(a, b)), '同 seed 造树不可复现'


def test_explore_channel_stays_in_scope():
    cfg = _cfg(4, weights={'stats': 4, 'ts_rank': 2})
    for _ in range(10):
        t = _random_tree_explore(cfg, max_depth=4)
        assert cfg.facts.violations(t) == [], expr_str(t)


# ============================================================
# B. 变异（四种算子 + 深度守卫 + 枚举槽可达）
# ============================================================

def test_four_mutators_legal_and_structurally_recyclable():
    """四种变异子算子：产物合法 + **打印→回收结构无损**。

    [新增] 2026-10-08 波三。为何单列：`_mutate_logic` 的 `and ↔ or` 互换会造出
    **同名布尔嵌套**（`or(and(a,b), c)` → `and(and(a,b), c)`），而 IR 的 and/or 是
    n 元、打印时会平铺 ⇒ 不 `simplify` 就会"同一语义两个 `canonical_key`"。
    该风险只在子算子层可见（流水线层的后置 `simplify` 会掩盖它）。
    """
    base = _random_tree(_cfg(5), 4)
    for fn in (_mutate_subtree, _mutate_param, _mutate_logic,
               _mutate_insert_condition):
        cfgm = _cfg(6)
        for _ in range(30):
            t = fn(cfgm, base, max_depth=4)
            assert cfgm.facts.violations(t) == [], (
                fn.__name__, expr_str(t), cfgm.facts.violations(t))
            assert same(t, parse_expression(expr_str(t))), (fn.__name__, expr_str(t))


def test_mutation_pipeline_respects_max_depth():
    """`max_depth` 是**硬边界**：`insert_cond` 每代包一层 IfExp，无后置校验则单调增深。"""
    mp = MutationPipeline(max_depth=3)
    ind = Individual(tree=_random_tree(_cfg(8), 3))
    rng = np.random.default_rng(0)
    worst = 0
    for g in range(60):
        ind = mp.mutate(ind, _cfg(9), rng, g)
        worst = max(worst, depth(ind.tree))
    assert worst <= 3, f'max_depth 失效: {worst}'


def test_enum_param_mutation_reaches_all_values():
    """枚举槽参数变异必须真的能改（v4 参数位护栏 2026-10-08 扩展的验收）。

    旧护栏"参数位只接受数值 Const（bool 不算）"使枚举槽**不可写入** ⇒ 本用例
    在修复前必红。
    """
    cfg = _cfg(7, weights={'cs_normalize': 1})
    tree = parse_expression('cs_normalize(CLOSE, True)')
    seen = {expr_str(_mutate_param(cfg, tree, max_depth=4)) for _ in range(30)}
    assert any('False' in s for s in seen), f'枚举槽改不动: {seen}'


def test_crossover_children_legal_and_bounded():
    co = DefaultCrossoverOperator(max_depth=5)
    rng = np.random.default_rng(1)
    produced = 0
    for _ in range(30):
        p1 = Individual(tree=_random_tree(_cfg(10), 4))
        p2 = Individual(tree=_random_tree(_cfg(11), 4))
        c1, c2 = co.crossover(p1, p2, _cfg(12), rng, 0)
        for c in (c1, c2):
            if c is None:
                continue
            produced += 1
            assert depth(c.tree) <= 5, f'交叉越界: {depth(c.tree)}'
            assert _cfg(12).facts.violations(c.tree) == [], expr_str(c.tree)
            # [新增] 2026-10-08 波三：交叉产物同样要"打印→回收结构无损"
            assert same(c.tree, parse_expression(expr_str(c.tree))), expr_str(c.tree)
    assert produced > 0, '交叉从未产出子代'


# ============================================================
# C. 去重（BestTracker 签名索引）
# ============================================================

def test_best_tracker_dedup_and_global_best():
    bt = BestTracker(max_pool_size=10)
    a1 = Individual.from_expr('ts_mean(CLOSE, 20)')
    a2 = Individual.from_expr('ts_sum(CLOSE, 20) / 20')   # 不同表达式 → 不同签名
    b_bad = Individual.from_expr('ts_mean(CLOSE, 20)')
    a1.fitness, a2.fitness, b_bad.fitness = 1.0, 2.0, 5.0
    bt.update([a1, a2, b_bad])
    assert len(bt.best_pool) == 2, f'同签名未去重: {[i.expression_str for i in bt.best_pool]}'
    assert bt.best_fitness == 5.0, '全局最优应按 fitness 取更优者'
    # 同签名更优 → 就地刷新池内代表
    assert max(i.fitness for i in bt.best_pool) == 5.0


# ============================================================
# D. 引擎装配面（协议闸 / 冒烟 / 报告字段 / 同 seed 复现）
# ============================================================

def _mk_engine(seed=42, **kw):
    return GPEngineV53(evaluator=_evaluator, fitness=_Fitness(),
                       evo_config=EvolutionConfig(population_size=24,
                                                  generations=2,
                                                  max_depth=4),
                       random_seed=seed, **kw)


def test_protocol_gate_raises_at_construction():
    """不符协议的注入组件必须在**构造期**显式 `TypeError`（不静默回退）。"""
    try:
        _mk_engine(selection=object())
        raise AssertionError('协议闸未拦下不合法 selection')
    except AssertionError:
        raise
    except TypeError:
        pass


def test_engine_smoke_and_report_fields():
    engine = _mk_engine(seed=7)
    report = engine.run(verbose=False)
    assert report['generations_run'] == 2
    assert report['best_fitness'] > -998.0, '两代内应至少产出一个有效个体'
    assert engine.best() is not None and engine.top(3)
    sr = engine.to_search_report()
    assert sr.engine == 'gp/v53' and sr.best_pool
    for spec in sr.best_pool:
        # 接力前提：报告里的表达式必须能被 v4 重新解析
        assert parse_expression(str(spec.expression)) is not None


def test_engine_reproducible_same_seed():
    r1 = _mk_engine(seed=11).run(verbose=False)
    r2 = _mk_engine(seed=11).run(verbose=False)
    assert r1['best_fitness'] == r2['best_fitness'], (
        r1['best_fitness'], r2['best_fitness'])
    assert r1['best_expression'] == r2['best_expression']


# ============================================================
# main 入口（与 pytest 双兼容）
# ============================================================

def main() -> int:
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith('test_') and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f'  PASS {name}')
        except Exception:
            failed += 1
            print(f'  FAIL {name}')
            traceback.print_exc()
    print(f'\n{len(tests) - failed}/{len(tests)} passed')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
