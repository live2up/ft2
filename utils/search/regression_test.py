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
    from utils.ast.v4 import eval_panel
    from utils.gp.v53.config import Individual
    from utils.gp.v53.evaluator import evaluate_individual

    T = 120
    close = 100.0 + np.cumsum(np.random.default_rng(0).normal(0, 1, T))

    def ev(tree):
        return eval_panel(tree, {'CLOSE': close})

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
    from utils.ast.v4 import eval_panel
    from utils.gp.v53 import GPEngineV53, EvolutionConfig, TreeGenConfig

    T = 120
    close = 100.0 + np.cumsum(np.random.default_rng(0).normal(0, 1, T))

    def ev(tree):
        return eval_panel(tree, {'CLOSE': close})

    class Fit:
        def compute(self, fv):
            f = np.nan_to_num(np.asarray(fv, dtype=float), nan=0.0)
            if f.ndim == 1:
                f = f[:, None]
            if f.shape[0] < 2:
                return 0.0
            return float(np.mean(np.abs(f[1:] - f[:-1])))

    eng = GPEngineV53(
        evo_config=EvolutionConfig(population_size=24, generations=3),
        tree_config=TreeGenConfig(), evaluator=ev, fitness=Fit(),
        random_seed=7)
    eng.run(verbose=False)

    fs = eng.failure_counter.as_dict()
    assert fs is not None, '引擎缺 failure_counter —— 可观测性没装上'
    assert fs['attempts'] > 0
    assert 0.0 <= fs['failure_rate'] <= 1.0
    assert eng.best().fitness > FAILURE_SENTINEL, \
        'best_fitness 仍是哨兵值：evaluator 形态可能又传错了'


# ============================================================
# [新增] 2026-10-05 方案 U1.6 路线 C：MacroSeedFactory（宏 → 搜索种子）
# ============================================================

class _FakeTpl:
    """鸭子类型宏模板（MacroSeedFactory 只认 .params / .slots）。

    [S1-1] 2026-10-05：`.param_pool` 已随"槽类型显式化"删除 —— 候选集改为
    **逐槽** `Slot.pool`（本 fake 用最小鸭子类型：只有 name/pool 两个属性被读）。
    """

    def __init__(self, params, slots):
        self.params = tuple(params)
        self.slots = tuple(_FakeSlot(n, p) for n, p in slots)


class _FakeSlot:
    def __init__(self, name, pool, kind='int'):
        self.name, self.pool = name, (tuple(pool) if pool else None)
        self.kind = kind


def _seed_factory():
    from utils.search.seeds import MacroBinding, MacroSeedFactory
    macros = {
        'beta': _FakeTpl(('x', 'y', 'd'), (('d', (20, 60)),)),
        'm2': _FakeTpl(('x', 'd1', 'd2'), (('d1', (5, 10)), ('d2', (20, 60)))),
    }
    return MacroSeedFactory(
        [MacroBinding('beta', ('CLOSE', 'VOLUME')),
         MacroBinding('m2', ('close',))],          # 小写 -> 构造期规范化大写
        macros)


def test_macro_seed_factory_generation():
    """生成契约：逐槽候选集取笛卡尔积、变量名大写规范化、保序去重。"""
    import random
    from utils.search.seeds import MacroBinding, MacroSeedFactory

    f = _seed_factory()
    seeds = f.sample(random.Random(0))
    # [S1-1] 逐槽候选集取**笛卡尔积**：m2 的 d1∈{5,10} × d2∈{20,60} = 4 个
    #   （旧"元组池"语义只给 2 个；新语义更通用：多槽不必手工打包成元组池）
    assert seeds == [
        'beta(CLOSE, VOLUME, 20)', 'beta(CLOSE, VOLUME, 60)',
        'm2(CLOSE, 5, 20)', 'm2(CLOSE, 5, 60)',
        'm2(CLOSE, 10, 20)', 'm2(CLOSE, 10, 60)',
    ], seeds
    assert len(f) == 6 and list(iter(f)) == seeds
    assert f.origins()['m2(CLOSE, 10, 60)'] == 'm2[d1=10, d2=60]'

    sub = f.sample(random.Random(0), n=2)          # 确定性不重复采样
    assert len(sub) == 2 and len(set(sub)) == 2
    assert all(s in seeds for s in sub)
    assert f.sample(random.Random(0), n=2) == sub

    f2 = MacroSeedFactory([MacroBinding('beta', ('CLOSE', 'VOLUME'))],
                          {'beta': _FakeTpl(('x', 'y', 'd'), (('d', (20, 20)),))})
    assert len(f2) == 1                            # 候选重复 -> 去重
    f3 = MacroSeedFactory([MacroBinding('n1', ('CLOSE',))],
                          {'n1': _FakeTpl(('x',), ())})      # 无标量位宏
    assert f3.sample(random.Random(0)) == ['n1(CLOSE)']


def test_macro_seed_factory_contract_errors():
    """构造期校验：未注册宏 / 数据位超形参 / 槽数与标量位数不符 / 槽无候选池。"""
    from utils.search.seeds import MacroBinding, MacroSeedFactory

    macros = {'beta': _FakeTpl(('x', 'y', 'd'), (('d', (20, 60)),)),
              'm2': _FakeTpl(('x', 'd1', 'd2'), (('d1', (5, 10)), ('d2', (20, 60)))),
              'n0': _FakeTpl(('x', 'd'), (('d', None),))}   # 槽无候选池
    cases = [
        (KeyError, [MacroBinding('nope', ('CLOSE', 'VOLUME'))],
         '未注册宏'),
        (ValueError, [MacroBinding('beta', ('CLOSE', 'VOLUME', 'OPEN'))],
         '标量位 0 个但给了标量槽'),
        (ValueError, [MacroBinding('beta', ('CLOSE',))],
         '标量位 2 个但只给 1 个数据位 ⇒ 槽数不匹配'),
        (ValueError, [MacroBinding('m2', ('CLOSE', 'VOLUME'))],
         '数据位 2 个 ⇒ 槽数不匹配'),
        (ValueError, [MacroBinding('n0', ('CLOSE',))],
         '有标量位但该槽无候选池'),
        (ValueError, [], 'bindings 为空'),
    ]
    for exc, bindings, why in cases:
        try:
            MacroSeedFactory(bindings, macros)
            raise AssertionError('构造期未拦截: %s' % why)
        except exc:
            pass


def test_macro_seed_factory_zero_engine_import():
    """红线：import utils.search.seeds 不得触发引擎（numba/utils.ast/gp/mcts）。"""
    import subprocess
    code = (
        'import sys; import utils.search.seeds; '
        "bad = [m for m in sys.modules if m.startswith("
        "('utils.ast', 'numba', 'utils.gp', 'utils.mcts', "
        "'utils.search.orchestrator'))]; assert not bad, bad"
    )
    env = dict(os.environ, PYTHONPATH=os.getcwd())
    r = subprocess.run([sys.executable, '-c', code], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_macro_seeds_parse_and_eval_with_v3():
    """端到端：注入 v3.MACROS -> 生成的种子全部可 parse（宏展开）-> 可求值。"""
    import random
    import numpy as np
    from utils.ast.v3 import MACROS, parse_expression, eval_panel
    from utils.search.seeds import MacroBinding, MacroSeedFactory

    f = MacroSeedFactory([MacroBinding('beta', ('CLOSE', 'VOLUME')),
                          MacroBinding('ts_var', ('CLOSE',))], MACROS)
    assert len(f) >= 3, f'内置宏应产出多种子，实际 {len(f)}'

    rs = np.random.RandomState(9)
    data = {'CLOSE': np.cumsum(rs.randn(250, 3) * 0.5, 0) + 50,
            'VOLUME': rs.rand(250, 3) * 1e6 + 1e5}
    for expr in f.sample(random.Random(0)):
        tree = parse_expression(expr)              # 宏已注册 -> 树中保留宏节点
        r = eval_panel(tree, data)                 # 编译期展开，求值链无宏路径
        assert r.shape == data['CLOSE'].shape, expr
    # [改写] 2026-10-05：宏脱糖由 parse 移到 compile，故 parse 后应见宏节点本身
    #（旧断言 == ['ts_cov','ts_std'] 锁的是 parse 期展开这一被推翻的行为）。
    # 端到端等价性由上面「逐个种子求值成功 + 形状正确」保证。
    from utils.ast.v3 import get_functions
    assert get_functions(parse_expression('beta(CLOSE, VOLUME, 20)')) == ['beta']


# ============================================================
# 分层守卫（2026-10-22 C 方案：v4 最小核 + search 适配层）
# ============================================================

def _import_lines(path):
    import io
    out = []
    for i, line in enumerate(io.open(path, encoding='utf-8'), 1):
        s = line.strip()
        if s.startswith(('from ', 'import ')) or ' import ' in s:
            out.append((i, s))
    return out


def _imported_modules(path):
    """真实 import 语句的 (行号, 完整模块名) —— AST 口径，不误伤注释/文档串。

    [新增] 2026-10-22：`_import_lines` 是文本口径，会把"**不 import x**"这类
    注释/文档串算成依赖（首版守卫即被 `__init__.py:62` 的历史注记误报）。
    """
    import ast
    import io
    tree = ast.parse(io.open(path, encoding='utf-8').read(), filename=path)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                out.append((node.lineno, f'{node.module or ""}.{alias.name}'.lstrip('.')))
    return out


def test_engines_never_import_constraints_scope_chain():
    """gp/v53、mcts/v3 不得再 import `utils.ast.constraints`（范围链已迁 search/scope.py；
    约束器族是维护版 gp/v52·v52b 专属）——防"直取旧家"回流。"""
    import glob
    bad = []
    for pattern in (r'utils/gp/v53/*.py', r'utils/mcts/v3/*.py'):
        for f in glob.glob(pattern):
            for i, line in _import_lines(f):
                if 'utils.ast.constraints' in line or 'utils/ast/constraints' in line:
                    bad.append(f'{f}:{i} {line}')
    assert not bad, '主力引擎直取 constraints（范围链旧家）:\n' + '\n'.join(bad)


def test_search_adapter_no_engine_reverse_dependency():
    """search 适配层（scope/sampling/keys/scope_adapter）不得 import 引擎
    （gp/mcts/factor/signals）——分层方向只能 引擎 → 适配层 → ast。"""
    import io
    bad = []
    for f in ('utils/search/scope.py', 'utils/search/scope_adapter.py',
              'utils/search/sampling.py', 'utils/search/keys.py'):
        for i, line in enumerate(io.open(f, encoding='utf-8'), 1):
            s = line.strip()
            if not (s.startswith(('from ', 'import '))):
                continue
            for eng in ('utils.gp', 'utils.mcts', 'factor.', 'signals.'):
                if f'import {eng}' in s or f'from {eng}' in s:
                    bad.append(f'{f}:{i} {s}')
    assert not bad, 'search 适配层反向依赖引擎:\n' + '\n'.join(bad)


def test_v4_kernel_no_search_dependency():
    """v4 核不得 import utils.search（C4 零外依赖的 C 方案延伸）。"""
    import glob
    import io
    bad = []
    for f in glob.glob(r'utils/ast/v4/*.py'):
        for i, line in enumerate(io.open(f, encoding='utf-8'), 1):
            s = line.strip()
            if s.startswith(('from ', 'import ')) and 'utils.search' in s:
                bad.append(f'{f}:{i} {s}')
    assert not bad, 'v4 核依赖 search 适配层（方向倒置）:\n' + '\n'.join(bad)


def test_v4_kernel_no_legacy_shared_dependency():
    """ast v4 不得 import ast 顶层三个共享件（surgery / signature / constraints）。

    [新增] 2026-10-22 用户口径：三个顶层件**保留**（维护版/历史资产，只服务
    v3·v52b·llm），但 v4 必须自成一体 —— 它们不属 v4 表示层，防"顺手复用旧件"回流。
    """
    import glob
    tokens = ('utils.ast.surgery', 'utils.ast.signature', 'utils.ast.constraints')
    bad = []
    for f in glob.glob(r'utils/ast/v4/*.py'):
        for lineno, mod in _imported_modules(f):
            if mod.startswith(tokens):
                bad.append(f'{f}:{lineno} import {mod}')
    assert not bad, 'v4 核直取 ast 顶层共享件:\n' + '\n'.join(bad)


def test_v4_v3_mutually_independent():
    """v4 与 v3 双向零 import（每版独立；v3 是平行维护版，不是依赖）。

    [新增] 2026-10-22：v3 是 v4 的前身，但两者必须独立 —— v4 不借 v3 的求值/
    键族/手术，v3 不借 v4 新件；唯一允许的共享是 `utils/ast/core`（原语层）。
    """
    import glob
    bad = []
    for pat, forbidden in ((r'utils/ast/v4/*.py', 'utils.ast.v3'),
                           (r'utils/ast/v3/*.py', 'utils.ast.v4')):
        for f in glob.glob(pat):
            for lineno, mod in _imported_modules(f):
                if mod.startswith(forbidden):
                    bad.append(f'{f}:{lineno} import {mod}')
    assert not bad, 'v3/v4 出现跨版本依赖:\n' + '\n'.join(bad)


def test_core_layer_version_neutral():
    """`utils/ast/core`（原语声明 + numba 内核）不得 import 任何版本包。

    [新增] 2026-10-22：core 是 v3/v4 唯一的共享层，定位为「原语层、非版本」——
    它若反向依赖 v3/v4，"版本独立"与"原语不换代"两个前提会同时破产。
    """
    import glob
    bad = []
    for f in glob.glob(r'utils/ast/core/*.py'):
        for lineno, mod in _imported_modules(f):
            if mod.startswith(('utils.ast.v3', 'utils.ast.v4')):
                bad.append(f'{f}:{lineno} import {mod}')
    assert not bad, 'core 反向依赖版本包:\n' + '\n'.join(bad)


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