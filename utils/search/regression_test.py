# [临时] 2026-10-02 P2-35/E′ 入库回归用例（拟并入 regression_test.py 的等价物）
# 这批断言已在 tmp/probe_failure_counter.py 跑通；此处逐条固化，
# 保证「失败可观测性」本身不会退化（否则又会退回静默 -999）。
import os, sys, warnings
sys.path.insert(0, os.getcwd())
warnings.simplefilter('ignore')

import numpy as np

from utils.search import FailureCounter, FAILURE_SENTINEL


def test_failure_counter_contract():
    """FailureCounter 基本契约：失败率 / 分类 / 异常类型 / 样本。"""
    fc = FailureCounter()
    assert fc.failure_rate == 0.0, '空计数器必须 0.0 而不是 NaN'
    assert '尚无' in fc.summary()

    for _ in range(5):
        fc.record_attempt()
    fc.record('eval_exception', 'ts_cov(2.0, VOLUME, 5)', exc=ValueError('boom'))
    fc.record('eval_exception', 'ts_mean(1.0)', exc=TypeError('bang'))
    fc.record('nan_ratio', 'rsi(CLOSE, 14)')

    assert fc.failures == 3 and fc.attempts == 5
    assert abs(fc.failure_rate - 0.6) < 1e-9, fc.failure_rate
    assert fc.failure_rate <= 1.0, '失败率不得超过 1（分母口径自洽）'
    assert dict(fc.by_reason) == {'eval_exception': 2, 'nan_ratio': 1}
    assert dict(fc.by_error) == {'ValueError': 1, 'TypeError': 1}
    assert len(fc.samples()) == 3
    assert fc.samples()[0]['expression'] == 'ts_cov(2.0, VOLUME, 5)'

    d = fc.as_dict()
    assert d['failure_rate'] == 0.6 and 'by_reason' in d and 'samples' in d
    assert '60.00%' in fc.summary()


def test_failure_counter_sample_cap():
    """样本上限只截样本，**不截计数**（长跑不能悄悄少记）。"""
    fc = FailureCounter(max_samples=5)
    for i in range(100):
        fc.record('eval_exception', 'expr%d' % i)
    assert fc.failures == 100, '计数被样本上限截断了'
    assert len(fc.samples()) == 5


def test_failure_counter_is_observation_only():
    """**核心不变量**：计数器不改变评估结果，也不阻断评估。

    这是本设施的硬约束（gp升级方案 提案 E′「零行为变更」）：带不带计数器，
    同一个表达式必须得到**同一个分数**。若此用例变红，说明计数器侵入了
    搜索路径 —— 那时任何「搜索侧改进是否有效」的结论都不再可信。
    """
    from utils.ast.v2 import parse_expression, evaluate
    from utils.gp.v51.config import Individual
    from utils.gp.v51.evaluator import evaluate_individual

    T = 120
    close = 100.0 + np.cumsum(np.random.default_rng(0).normal(0, 1, T))

    def ev(tree):
        return evaluate(tree, {'CLOSE': close})

    class Fit:
        def compute(self, fv):
            f = np.nan_to_num(np.asarray(fv, dtype=float), nan=0.0)
            if f.ndim == 1:
                f = f[:, None]
            if f.shape[0] < 2:
                return 0.0
            return float(np.mean(np.abs(f[1:] - f[:-1])))

    for expr in ('ts_mean(CLOSE, 5)', 'rsi(CLOSE, 14)',
                 'ts_mean(ts_std(CLOSE, 5), 10)',
                 'cs_rank(ts_roc(CLOSE, 20))',
                 'ts_quantile(CLOSE, 20, 0.5)'):
        ind = Individual.from_expr(expr)
        off = evaluate_individual(ev, Fit(), ind)
        fc = FailureCounter()
        on = evaluate_individual(ev, Fit(), ind, failure_counter=fc)
        assert off == on, '%s: 计数器改变了评估结果 %r -> %r' % (expr, off, on)
        assert fc.attempts == 1, '开启计数器时未记录尝试'


def test_failure_counter_engine_report():
    """引擎层：报告里带 failure_stats，且 best_fitness 不是全败哨兵。

    ⚠️ 后半条断言是**本设施的历史理由**：装它之前，evaluator 形态传错时
    best_fitness == -999.0 且**完全不可见**，与「搜索质量差」无法区分。
    """
    from utils.gp.v51 import GPEngineV51
    from utils.gp.v51.config import EvolutionConfig, TreeGenConfig

    T = 120
    close = 100.0 + np.cumsum(np.random.default_rng(0).normal(0, 1, T))

    def ev(tree):
        from utils.ast.v2 import evaluate
        return evaluate(tree, {'CLOSE': close})

    class Fit:
        def compute(self, fv):
            f = np.nan_to_num(np.asarray(fv, dtype=float), nan=0.0)
            if f.ndim == 1:
                f = f[:, None]
            if f.shape[0] < 2:
                return 0.0
            return float(np.mean(np.abs(f[1:] - f[:-1])))

    eng = GPEngineV51(
        evo_config=EvolutionConfig(population_size=24, generations=3),
        tree_config=TreeGenConfig(), evaluator=ev, fitness=Fit(),
        random_seed=7)
    rep = eng.run(verbose=False)

    fs = rep.get('failure_stats')
    assert fs is not None, '报告缺 failure_stats —— 可观测性没装上'
    assert fs['attempts'] > 0
    assert 0.0 <= fs['failure_rate'] <= 1.0
    assert rep['best_fitness'] > FAILURE_SENTINEL, \
        'best_fitness 仍是哨兵值：evaluator 形态可能又传错了'


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('  OK   %s' % name)
            except AssertionError as e:
                fails += 1
                print('  FAIL %s -> %s' % (name, e))
    print('\n%s' % ('ALL PASS' if not fails else '%d FAILED' % fails))
    sys.exit(1 if fails else 0)