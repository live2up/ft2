# -*- coding: utf-8 -*-
"""factor/v61 回归测试 — 因子评估硬件层（AST v4 原生）的入库红线
=============================================================================
[新增] 2026-10-21 factor/v61 建立。为什么要入库：v61 是 factor 层面向
**主力栈（gp/v53 + mcts/v3）** 的唯一评估硬件入口，factor/v6 已转维护。
factor 层此前**从未有过测试**（v5/v6 均无），一旦评估口径静默漂移
（面板形状 / 排名区间 / NaN 政策 / IC 门控），搜索侧只会看到"fitness 变了"，
定位成本极高 ⇒ 把口径钉在测试里。

验收口径：
  ① evaluator(tree: v4 IR Node) → 面板 (T,N)：形状正确、数值有限（NaN 输入不外泄）；
  ② FactorExpression 求值与 v4 `eval_panel` **逐位一致**（含 ranked 与 NaN 政策）；
  ③ 自省 API（variables / functions / complexity）可用且口径正确；
  ④ IndustryFitness 冒烟：N<50 走 sharpe_only、N≥100 走严格 IC 门控；
  ⑤ FacEngine 回测冒烟：fast 模式产出可读 Sharpe。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest factor/v61/regression_test.py -q
      python factor/v61/regression_test.py
"""
from __future__ import annotations

import sys
import traceback

import numpy as np
import pandas as pd

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast.v4 import eval_panel, parse_expression  # noqa: E402

from factor.v61 import (FacEngine, FactorExpression,  # noqa: E402
                        IndustryFitness, make_evaluator)


# ============================================================
# 合成数据（自包含，不依赖 factor/d2）
# ============================================================

_T, _N = 120, 6


def _mk(base, seed):
    rng = np.random.RandomState(seed)
    x = base + np.cumsum(rng.randn(_T, _N), axis=0)
    x[rng.rand(_T, _N) < 0.02] = np.nan
    return np.abs(x) + 0.5


DATA = {k: _mk(b, i) for i, (k, b) in enumerate(
    [('OPEN', 10), ('HIGH', 11), ('LOW', 9), ('CLOSE', 10),
     ('VOLUME', 1e6), ('AMOUNT', 1e7)])}

DATES = pd.date_range('2024-01-01', periods=_T, freq='B')
RETURNS = pd.DataFrame(
    np.random.RandomState(7).randn(_T, _N) * 0.01,
    index=DATES,
    columns=[f'S{i}' for i in range(_N)])


# ============================================================
# A. evaluator（契约3 第一段）
# ============================================================

def test_evaluator_shape_and_finite():
    """evaluator(v4 IR Node) → 面板 (T,N)；NaN 只来自输入传播，不新增非有限值。

    [口径] 因子端**保留 NaN**（信号域才 NaN→0），故此处断言"非 NaN 元素全部有限"，
    而非"面板全有限"——后者与 NaN 政策自相矛盾。
    """
    evaluator = make_evaluator(DATA)
    panel = evaluator(parse_expression('ts_mean(CLOSE, 5)'))
    assert panel.shape == (_T, _N), panel.shape
    assert np.all(np.isfinite(panel[~np.isnan(panel)])), '面板含 inf 等非有限值'


def test_evaluator_ranked_in_unit_range():
    """ranked=True → 每行截面排名落在 [0,1]（FacEngine.backtest 的输入口径）。"""
    evaluator = make_evaluator(DATA, ranked=True)
    panel = evaluator(parse_expression('ts_roc(CLOSE, 5)'))
    assert panel.shape == (_T, _N)
    finite = panel[np.isfinite(panel)]
    assert finite.min() >= 0.0 and finite.max() <= 1.0, (finite.min(), finite.max())


def test_evaluator_matches_eval_panel_bitwise():
    """v61 evaluator 与 v4 `eval_panel` 逐位一致（口径不得漂移）。"""
    tree = parse_expression('cs_rank(ts_roc(CLOSE, 10))')
    for ranked in (False, True):
        got = make_evaluator(DATA, ranked=ranked)(tree)
        ref = eval_panel(tree, DATA, ranked=ranked)
        np.testing.assert_allclose(got, ref, rtol=0, atol=0, equal_nan=True)


# ============================================================
# B. FactorExpression（AST v4 原生门面）
# ============================================================

def test_factor_expression_panel_and_ranked():
    """evaluate → 面板原值；evaluate_ranked → 0~1 排名面板。"""
    expr = FactorExpression('cs_rank(ts_roc(CLOSE, 20))')
    panel = expr.evaluate(DATA)
    assert panel.shape == (_T, _N), panel.shape
    ranked = expr.evaluate_ranked(DATA)
    finite = ranked[np.isfinite(ranked)]
    assert finite.min() >= 0.0 and finite.max() <= 1.0


def test_factor_expression_accepts_ir_node():
    """构造收 v4 IR 树（gp/v53 的 Individual.tree 形态）⇒ 零转换可用。"""
    tree = parse_expression('ts_mean(CLOSE, 5)')
    expr = FactorExpression(tree)
    assert expr.evaluate(DATA).shape == (_T, _N)
    assert expr.from_tree(tree).evaluate(DATA).shape == (_T, _N)


def test_factor_expression_introspection():
    """自省 API：variables / functions / complexity(=node_count) / depth。"""
    expr = FactorExpression('cs_rank(ts_roc(CLOSE, 20))')
    assert expr.variables == ['CLOSE'], expr.variables
    assert set(expr.functions) == {'cs_rank', 'ts_roc'}, expr.functions
    assert expr.complexity == expr.node_count
    assert expr.depth >= 3, expr.depth
    assert 'ts_roc' in expr.expr


def test_factor_expression_nan_policy():
    """NaN 政策：因子端保留 NaN（不像信号域那样 NaN→0）。"""
    expr = FactorExpression('ts_mean(CLOSE, 5)')
    panel = expr.evaluate(DATA)
    assert np.isnan(panel).any(), '输入含 NaN，面板应保留 NaN（未做 nan_to_num 伪装）'


# ============================================================
# C. IndustryFitness（契约3 第二段）
# ============================================================

def test_industry_fitness_sharpe_only_below_50():
    """N<50 → 跳过 IC 门控（mode_label=sharpe_only），compute 返回 float。"""
    fitness = IndustryFitness(future_returns=RETURNS, returns=RETURNS, top_n=2)
    assert 'sharpe_only' in fitness.mode_label, fitness.mode_label
    panel = make_evaluator(DATA)(parse_expression('ts_roc(CLOSE, 5)'))
    score = fitness.compute(panel)
    assert isinstance(score, float)


def test_industry_fitness_report_meta():
    """compute_report 保留诊断 meta（N / valid / ic_gate_passed / sharpe）。"""
    fitness = IndustryFitness(future_returns=RETURNS, returns=RETURNS, top_n=2)
    panel = make_evaluator(DATA)(parse_expression('ts_roc(CLOSE, 5)'))
    report = fitness.compute_report(panel)
    assert report.meta.get('N') == _N, report.meta
    assert 'valid' in report.meta


def test_industry_fitness_shape_mismatch_raises():
    """面板与未来收益形状不一致 ⇒ 显式报错（防静默错配）。"""
    fitness = IndustryFitness(future_returns=RETURNS, returns=RETURNS, top_n=2)
    try:
        fitness.compute(np.zeros((_T, _N + 1)))
    except ValueError:
        return
    raise AssertionError('形状错配必须显式报错')


# ============================================================
# D. FacEngine（回测硬件冒烟）
# ============================================================

def test_fac_engine_fast_mode_smoke():
    """fast 模式冒烟：产出 AccountAnalyzer 且 Sharpe 可读。"""
    panel = pd.DataFrame(
        make_evaluator(DATA, ranked=True)(parse_expression('ts_roc(CLOSE, 5)')),
        index=DATES,
        columns=RETURNS.columns)
    analyzer = FacEngine.backtest(panel, returns=RETURNS, mode='fast',
                                   top_n=2, rebalance='ME')
    assert np.isfinite(analyzer.sharpe_ratio()), analyzer.sharpe_ratio()


# ============================================================
# E. 内部实现护栏（2026-10-21 复审补）
# ============================================================

def test_surgery_methods_return_factor_expression():
    """手术面一律返回 FactorExpression（v4 父类硬编码 Expression，会丢面板语义）。"""
    fe = FactorExpression('cs_rank(ts_roc(CLOSE, 5))')
    sub = parse_expression('ts_mean(CLOSE, 5)')
    outs = {'replace': fe.replace((0,), sub), 'simplify': fe.simplify()}
    for name, out in outs.items():
        assert type(out).__name__ == 'FactorExpression', (name, type(out).__name__)
        assert out.evaluate(DATA).shape == (_T, _N), name


def _panel_neg_corr(T=200, N=60, seed=3):
    """构造与 future_returns 负相关的面板（日频 IC≈-1 ⇒ hr≈0 ⇒ 触发 IC 门控）。"""
    rng = np.random.RandomState(seed)
    rets = pd.DataFrame(rng.randn(T, N) * 0.01,
                        index=pd.date_range('2022-01-01', periods=T, freq='B'))
    panel = -rets.values + rng.randn(T, N) * 0.0005
    return panel, rets


def test_ic_gate_loose_branch_rejects():
    """N>=50 宽松档：HR 过低 ⇒ ic_gate_passed=False、score=-999（此前该分支零覆盖）。"""
    panel, rets = _panel_neg_corr(N=60)
    fitness = IndustryFitness(future_returns=rets, returns=rets, top_n=3)
    report = fitness.compute_report(panel)
    assert report.meta.get('ic_gate_passed') is False, report.meta
    assert report.score == -999.0, report.score


def test_ic_gate_strict_branch_rejects():
    """N>=100 严格档：|ICIR| 低于阈值 ⇒ 拒绝（此前该分支零覆盖）。"""
    rng = np.random.RandomState(5)
    T, N = 200, 120
    rets = pd.DataFrame(rng.randn(T, N) * 0.01,
                        index=pd.date_range('2022-01-01', periods=T, freq='B'))
    panel = rng.randn(T, N)          # 纯噪声 ⇒ ICIR≈0
    fitness = IndustryFitness(future_returns=rets, returns=rets, top_n=3)
    report = fitness.compute_report(panel)
    assert report.meta.get('ic_gate_passed') is False, report.meta
    assert report.score == -999.0, report.score


def test_evaluate_panel_strict_raises():
    """strict=True 是"求值失败不被吞"的唯一开关（默认 False 会静默变整列 NaN）。

    构造"能解析、但求值失败"的场景：丢一个 data 键（CLOSE 是注册变量，解析通过；
    closure 取列时 KeyError）。注：语法坏表达式在 parse 期就拦，到不了这里。
    """
    data_missing = {k: v for k, v in DATA.items() if k != 'CLOSE'}
    expr = FactorExpression('ts_mean(CLOSE, 5)')
    try:
        expr.evaluate_panel(data_missing, strict=True)
    except Exception:
        pass
    else:
        raise AssertionError('strict=True 必须抛错（求值失败不得静默判 NaN）')
    out = expr.evaluate_panel(data_missing, strict=False)
    assert np.isnan(out).all(), 'strict=False 应吞成整列 NaN'


def test_future_returns_required():
    """future_returns=None ⇒ 构造期明确报错（文档标必填，原实现静默 -999）。"""
    try:
        IndustryFitness(future_returns=None, returns=RETURNS, top_n=2)
    except ValueError:
        return
    raise AssertionError('future_returns=None 必须在构造期报错')


# 已知不可解析白名单（v6 时代既存缺陷；根因与修复选项见 formulas/__init__.py 头注释）
_KNOWN_BAD_FORMULAS = {
    'gtja_076', 'gtja_142', 'gtja_144', 'gtja_146', 'gtja_148',
    'gtja_143', 'gtja_145', 'gtja_147', 'gtja_149', 'gtja_141',
}


def test_formulas_all_parse_or_known_fail():
    """公式库全量可解析性：失败集合必须 == 已知白名单（新增坏公式会红）。"""
    from factor.v61.formulas import (ALPHA101, ALPHA158, ALPHA191,
                                     BASIC_FACTORS, INDUSTRY_ALPHA)

    def _expr(v):
        return v[0] if isinstance(v, (tuple, list)) else v

    failed = set()
    for lib in (ALPHA101, ALPHA191, BASIC_FACTORS, INDUSTRY_ALPHA, ALPHA158):
        for name, val in lib.items():
            try:
                parse_expression(_expr(val))
            except Exception:
                failed.add(name)
    assert failed == _KNOWN_BAD_FORMULAS, (
        f'公式可解析性漂移：新增坏 {sorted(failed - _KNOWN_BAD_FORMULAS)}；'
        f'已修复 {sorted(_KNOWN_BAD_FORMULAS - failed)} —— 修复后请从白名单移除')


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
