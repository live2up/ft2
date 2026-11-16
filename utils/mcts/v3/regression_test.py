# -*- coding: utf-8 -*-
"""
utils/mcts/v3/regression_test.py — MCTS v3 回归（A–G 七组）
=============================================================================
[新增] 2026-10-08 mcts v3。

验收口径（断代声明，见包 __init__.py 头注释）：
  · **自身同 seed 可复现**（D 组两次 run() 对拍）+ **语义正确**
    （B 组 7 动作逐个断言、C 组三键分工不串味、G 组验证闸拒越界）；
  · 不做与 mcts/v2 的同 seed 逐位对拍（键形 / rng / 手术三处断代）。

分组：
  A 造树/解析（含 Y5 裸 parse 债清偿：DSL 闸拒绝坏种子）
  B 7 动作语义等价（逐个 + 护栏拒绝）
  C 三键分工（缓存不串味 / 结构键同构合并 / expr_str 只展示）
  D 装配面（同 seed 复现 / SearchReport / 早停 / verify_pool）
  E 注入槽（槽位自定义实现真被调用 + prior_fn + Hole-ready 骨架冒烟）
  F 协议守卫（SearchEngine / IndividualLike / lineage 透传）
  G 验证闸（violations 拒越界函数 / 变量；含正对照；
    **g04 深度闸（M3-01）/ g05 类型闸（M3-02/03），2026-10-10 新增**）

运行：OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/mcts/v3/regression_test.py -q
"""
import random
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # 仓库根

from utils.ast.v4 import (
    parse_expression, expr_str, same, eval_panel,
    sites, get, mask, make_var, walk,
    DSLError, Var, Const, Call, IF_NAME,
    # [新增] 2026-10-10 g04：表达式深度（叶=1）——别名避免与 MCTSNode.depth
    #   （动作层数）混淆，两者是不同量纲
    depth as expr_depth,
)
# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.search.keys import canonical_key
from utils.mcts.v3 import (
    MCTSEngineV3, EngineConfig, ActionConfig, MCTSNode, MCTSTree,
    DefaultActionSpace, ActionContext, BestTracker, EvaluationPipeline,
    SimpleFitnessCache, FrequentSubtreeMonitor,
    structural_key, structural_signature,
)
from utils.search import (SeedSpec, SearchEngine, IndividualLike,
                          InMemoryArchive, FailureCounter)


# ============================================================
# 夹具（合成面板 + 真实 v4 求值；与 factor/v61.make_evaluator 同数据流）
# ============================================================

def _make_data():
    rng = np.random.default_rng(42)
    return {v: rng.normal(100.0, 5.0, (60, 6))
            for v in ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']}

DATA = _make_data()


class MeanFitness:
    def compute(self, panel):
        arr = np.asarray(panel, dtype=float)
        return float(np.nanmean(arr)) if arr.size else -999.0


def _evaluator(tree):
    return eval_panel(tree, DATA)


def _ac(**kw) -> ActionConfig:
    base = dict(
        allowed_variables=['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT'],
        allowed_functions={'ts_mean', 'ts_std', 'ts_rank', 'ts_roc', 'ts_delta',
                           'ts_zscore', 'ts_min', 'ts_max',
                           'cs_rank', 'cs_zscore', 'abs', 'log', 'sign', 'sqrt'},
    )
    base.update(kw)
    return ActionConfig(**base)


def _ctx(ac: ActionConfig, best_pool=()) -> ActionContext:
    return ActionContext(space=ac.space, facts=ac.facts,
                         variables=tuple(ac.allowed_variables),
                         best_pool=tuple(best_pool),
                         param_windows=tuple(ac.param_windows),
                         param_thresholds=tuple(ac.param_thresholds))


def _node(text: str, depth: int = 0, fitness: float = 1.0) -> MCTSNode:
    tree = parse_expression(text)
    return MCTSNode(expression=expr_str(tree), tree=tree, depth=depth,
                    fitness=fitness, signature=canonical_key(tree))


def _engine(seed_exprs=('cs_rank(ts_mean(CLOSE, 20))',), random_seed=0,
            n_iterations=4, fitness=None, config=None, **kw) -> MCTSEngineV3:
    return MCTSEngineV3(
        _evaluator, fitness if fitness is not None else MeanFitness(), _ac(),
        config=config or EngineConfig(n_iterations=n_iterations, n_branches=2,
                                      verbose=False),
        seeds=[SeedSpec(expression=s) for s in seed_exprs],
        random_seed=random_seed, **kw)


# ============================================================
# A 组 · 造树 / 解析
# ============================================================

def test_a01_seed_parse_root_signature():
    tree = MCTSTree('cs_rank(ts_mean(CLOSE, 20))')
    assert tree.root.is_seed
    assert tree.root.signature == canonical_key(
        parse_expression('cs_rank(ts_mean(CLOSE, 20))'))
    assert tree.root.expression == 'cs_rank(ts_mean(CLOSE, 20))'


def test_a02_build_call_reproducible():
    ac = _ac()
    c1 = ac.space.build_call('ts_mean', random.Random(9),
                            subtree=lambda: make_var('CLOSE'))
    c2 = ac.space.build_call('ts_mean', random.Random(9),
                            subtree=lambda: make_var('CLOSE'))
    assert same(c1, c2)
    assert c1.name == 'ts_mean' and isinstance(c1.args[0], Var)


def test_a03_parse_gate_rejects_bad_seed():
    """Y5 裸 parse 债清偿：未注册函数进 DSL 闸 → 明确报错（不静默进树）。"""
    with pytest.raises(DSLError):
        MCTSTree('no_such_func(CLOSE)')


# ============================================================
# B 组 · 7 动作语义等价
# ============================================================

def test_b01_change_param():
    ac = _ac()
    t = parse_expression('cs_rank(ts_mean(CLOSE, 20))')
    out = DefaultActionSpace().apply_action('change_param', t,
                                            random.Random(1), _ctx(ac))
    assert out is not None
    assert expr_str(out) != expr_str(t)
    assert ac.facts.violations(out) == []
    eval_panel(out, DATA)                        # 可求值


def test_b02_change_param_rejects_const_free():
    out = DefaultActionSpace().apply_action(
        'change_param', parse_expression('CLOSE'),
        random.Random(0), _ctx(_ac()))
    assert out is None


def test_b03_change_variable():
    ac = _ac()
    t = parse_expression('ts_mean(CLOSE, 20)')
    out = DefaultActionSpace().apply_action('change_variable', t,
                                            random.Random(0), _ctx(ac))
    assert out is not None
    root = get(out, ())
    assert root.name == 'ts_mean'
    assert get(out, (0,)).name != 'CLOSE'


def test_b04_change_variable_rejects_out_of_allowlist():
    ac = _ac(allowed_variables=['CLOSE'])
    out = DefaultActionSpace().apply_action(
        'change_variable', parse_expression('OPEN'),
        random.Random(0), _ctx(ac))
    assert out is None


def test_b05_change_function_property():
    """换同元数函数：多次采样下产物全部过验证闸且可求值（护栏收口）。"""
    ac = _ac()
    t = parse_expression('ts_mean(CLOSE, 20)')
    space = DefaultActionSpace()
    changed = 0
    for seed in range(30):
        out = space.apply_action('change_function', t,
                                 random.Random(seed), _ctx(ac))
        if out is None:
            continue
        changed += 1
        assert ac.facts.violations(out) == []
        eval_panel(out, DATA)
    assert changed > 0                             # 30 个种子里至少换名成功一次


def test_b06_change_function_bool_flip():
    ac = _ac()
    t = parse_expression('CLOSE > OPEN and OPEN > CLOSE')   # 纯算子树 → 布尔翻转支
    out = DefaultActionSpace().apply_action('change_function', t,
                                            random.Random(0), _ctx(ac))
    assert out is not None
    assert expr_str(out) != expr_str(t)
    assert '__op_or' in expr_str(out) or any(
        isinstance(n, Call) and n.name == '__op_or' for n in walk(out))


def test_b07_wrap_function():
    ac = _ac()
    out = DefaultActionSpace().apply_action(
        'wrap_function', parse_expression('CLOSE'),
        random.Random(2), _ctx(ac))
    assert isinstance(out, Call)
    assert out.name in ac.allowed_functions
    assert isinstance(out.args[0], Var) and out.args[0].name == 'CLOSE'
    assert ac.facts.violations(out) == []


def test_b08_unwrap_function():
    ac = _ac()
    out = DefaultActionSpace().apply_action(
        'unwrap_function', parse_expression('cs_rank(ts_mean(CLOSE, 20))'),
        random.Random(0), _ctx(ac))
    assert isinstance(out, Call) and out.name == 'ts_mean'


def test_b09_unwrap_rejects_operator_root():
    """IR 算子是 Call 但不在 facts.functions —— 与 v2（算子非 ast.Call）同拒。"""
    out = DefaultActionSpace().apply_action(
        'unwrap_function', parse_expression('CLOSE + 1'),
        random.Random(0), _ctx(_ac()))
    assert out is None


def test_b10_add_condition():
    ac = _ac()
    out = DefaultActionSpace().apply_action(
        'add_condition', parse_expression('ts_mean(CLOSE, 20)'),
        random.Random(5), _ctx(ac))
    assert out is not None
    assert any(isinstance(n, Call) and n.name == IF_NAME for n in walk(out))
    assert ac.facts.violations(out) == []
    eval_panel(out, DATA)


def test_b11_graft():
    ac = _ac()
    d1 = _node('ts_mean(CLOSE, 20)', fitness=1.0)
    d2 = _node('cs_rank(OPEN)', fitness=0.9)
    t = parse_expression('ts_delta(VOLUME, 10)')
    space = DefaultActionSpace()
    found = False
    for seed in range(10):
        out = space.apply_action('graft', t, random.Random(seed),
                                 _ctx(ac, [d1, d2]))
        if out is not None:
            found = True
            assert ac.facts.violations(out) == []
            eval_panel(out, DATA)
    assert found


# ============================================================
# C 组 · 三键分工（缓存不串味 / 结构键同构合并 / expr_str 只展示）
# ============================================================

def test_c01_cache_no_cross_contamination():
    """精确键保留变量名：CLOSE 与 OPEN 不同键（缓存不串味）。"""
    calls = []

    def ev(tree):
        calls.append(expr_str(tree))
        return eval_panel(tree, DATA)

    pipe = EvaluationPipeline(ev, MeanFitness(), SimpleFitnessCache())
    pipe.evaluate(_node('ts_mean(CLOSE, 20)'), [])
    pipe.evaluate(_node('ts_mean(CLOSE, 20)'), [])     # 缓存命中
    pipe.evaluate(_node('ts_mean(OPEN, 20)'), [])      # 不同键 → 真评估
    assert len(calls) == 2


def test_c02_structural_key_merges_isomorphic():
    """结构键变量匿名：同结构不同变量合并（最优池去重/多样性口径）。"""
    assert structural_key(parse_expression('ts_mean(CLOSE, 20)')) == \
           structural_key(parse_expression('ts_mean(OPEN, 20)'))
    # 交换律：A+B ≡ B+A 同键
    assert structural_key(parse_expression('CLOSE + OPEN')) == \
           structural_key(parse_expression('OPEN + CLOSE'))
    # BestTracker 默认签名：剥等价外层后同构 → 同池
    n1 = _node('cs_rank(ts_mean(CLOSE, 20))')
    n2 = _node('log(ts_mean(CLOSE, 20))')
    assert structural_signature(n1) == structural_signature(n2)


def test_c03_expr_str_display_round_trip():
    t = parse_expression('cs_rank(ts_mean(CLOSE, 20))')
    assert same(parse_expression(expr_str(t)), t)


def test_c04_best_pool_structural_dedup():
    """同构异变量进池合并：剥壳后同构 → 池内只留一个（引擎默认口径）。"""
    from utils.mcts.v3 import structural_signature
    tracker = BestTracker(best_pool_size=10, enable_diverse_pool=True,
                           signature_fn=structural_signature)
    tracker.update(_node('cs_rank(ts_mean(CLOSE, 20))', fitness=0.5))
    tracker.update(_node('cs_rank(ts_mean(OPEN, 20))', fitness=0.4))   # 同构
    tracker.update(_node('ts_delta(VOLUME, 10)', fitness=0.3))         # 异构
    assert len(tracker.top()) == 2


# ============================================================
# D 组 · 装配面
# ============================================================

def test_d01_same_seed_reproducible():
    def run_once():
        e = MCTSEngineV3(
            _evaluator, MeanFitness(), _ac(),
            config=EngineConfig(n_iterations=10, n_branches=3, verbose=False),
            seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))'),
                   SeedSpec(expression='ts_delta(OPEN, 10)')],
            random_seed=2026)
        e.run()
        return e

    a, b = run_once(), run_once()
    assert a.best().expression == b.best().expression
    assert a.stats == b.stats
    assert [t.node_count() for t in a.trees] == [t.node_count() for t in b.trees]


def test_d02_to_search_report():
    engine = _engine(n_iterations=5, random_seed=1)
    engine.run()
    r = engine.to_search_report('ic')
    assert r.engine == 'mcts/v3'
    assert r.metric == 'ic'
    assert r.evaluations > 0
    assert all(isinstance(s, SeedSpec) for s in r.best_pool)
    assert 'n_iterations' in r.config
    for s in r.best_pool:
        assert s.source == 'mcts/v3'
        assert 'lineage' in s.meta


def test_d03_early_stop():
    class FlatFitness:
        def compute(self, panel):
            return 1.0

    engine = MCTSEngineV3(
        _evaluator, FlatFitness(), _ac(),
        config=EngineConfig(n_iterations=30, n_branches=2,
                            early_stop_rounds=3, verbose=False),
        seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))')],
        random_seed=7)
    engine.run()
    assert len(engine.stats['best_fitness']) < 30


def test_d04_verify_pool():
    """validator 真接线（2026-10-09 修复）：池成员逐个过 validator.verify。
    修复前 validator 只是开关、实际调 fitness.verify（v2 遗产假槽）。"""
    class SpyValidator:
        def __init__(self):
            self.verified = []

        def verify(self, tree):
            self.verified.append(tree)

    validator = SpyValidator()
    engine = MCTSEngineV3(
        _evaluator, MeanFitness(), _ac(),
        validator=validator,
        config=EngineConfig(n_iterations=3, n_branches=2, verbose=False),
        seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))')],
        random_seed=7)
    engine.run()
    assert validator.verified               # 池节点全部过了 validator.verify


def test_d05_default_selection_from_config():
    """selection_mode / ucb_constant 接线（2026-10-09）：默认策略按配置构造。"""
    from utils.mcts.v3 import PUCT, StandardUCB, BayesianUCB
    # puct
    e = _engine(config=EngineConfig(n_iterations=2, n_branches=2,
                                    selection_mode='puct', verbose=False),
                random_seed=21)
    e.run()
    assert isinstance(e.selection, PUCT)
    # standard_ucb + 自定义 C
    e = _engine(config=EngineConfig(n_iterations=2, n_branches=2,
                                    selection_mode='standard_ucb',
                                    ucb_constant=3.0, verbose=False),
                random_seed=22)
    e.run()
    assert isinstance(e.selection, StandardUCB) and e.selection.C == 3.0
    # 默认 = bayesian_ucb，参数默认与 config 默认逐位相同
    e = _engine(random_seed=23, n_iterations=2)
    e.run()
    assert isinstance(e.selection, BayesianUCB)
    assert (e.selection.C, e.selection.gamma, e.selection.beta) == (1.414, 0.05, 0.01)
    # 未知 mode → 显式报错（不静默回退）
    e = _engine(config=EngineConfig(n_iterations=2, n_branches=2,
                                    selection_mode='nope', verbose=False),
                random_seed=24)
    with pytest.raises(ValueError):
        e.run()


def test_d06_protocol_gate():
    """构造期协议闸（2026-10-09 补，照 gp/v53 形制）：不满足协议的注入组件
    在构造期显式 TypeError，不拖到运行期。"""
    from utils.mcts.v3 import MCTSEngineV3 as _E
    # cache 缺 __len__/__contains__
    with pytest.raises(TypeError, match='契约闸'):
        _E(_evaluator, MeanFitness(), _ac(), cache=object())
    # validator 缺 verify（修复前的"开关式假槽"形态现在直接被拒）
    with pytest.raises(TypeError, match='契约闸'):
        _E(_evaluator, MeanFitness(), _ac(), validator='on')
    # 合法组件照常通过
    _engine(cache=SimpleFitnessCache(), random_seed=25)


# ============================================================
# E 组 · 注入槽（自定义实现真被调用）
# ============================================================

class _SpySelection:
    def __init__(self):
        self.calls = 0

    def score(self, node, parent_visits):
        return 0.0

    def select_child(self, children, parent_visits):
        self.calls += 1
        return children[0] if children else None


class _SpyCache:
    def __init__(self):
        self.gets = self.puts = 0
        self._d = {}

    def get(self, k):
        self.gets += 1
        return self._d.get(k)

    def put(self, k, v):
        self.puts += 1
        self._d[k] = v

    def __contains__(self, k):
        return k in self._d

    def __len__(self):
        return len(self._d)


class _SpyMonitor:
    def __init__(self):
        self.registers = self.avoids = 0

    def register(self, tree):
        self.registers += 1

    def should_avoid(self, tree, rng):
        self.avoids += 1
        return False


class _SpyTracker(BestTracker):
    def __init__(self):
        super().__init__()
        self.updates = 0

    def update(self, node, trees=None):
        self.updates += 1
        super().update(node, trees)


class _CyclingSpace:
    """自定义动作空间：绕开默认 7 动作，循环包裹指定函数（验证槽真被用）。"""

    def __init__(self, base):
        self.base = base
        self.names = ['cs_rank', 'abs', 'sign', 'log', 'sqrt']
        self.i = 0

    def get_available_actions(self, config, enable_graft=False):
        return ['cycle']

    def apply_action(self, name, tree, rng, ctx):
        w = self.names[self.i % len(self.names)]
        self.i += 1
        return Call(w, (self.base,))


class _MaskAction:
    """洞动作组件（Hole-ready 骨架冒烟）：mask 造洞。"""

    name = 'mask_action'

    def apply(self, tree, rng, ctx):
        ps = [p for p in sites(tree, 'any')
              if not isinstance(get(tree, p), Const)]
        if not ps:
            return None
        return mask(tree, rng.choice(ps), hint='e2e')


def test_e01_custom_selection():
    spy = _SpySelection()
    engine = _engine(selection=spy, random_seed=2, n_iterations=4)
    engine.run()
    assert spy.calls > 0


def test_e02_prior_fn_consumed_by_default_selection():
    calls = []
    engine = _engine(prior_fn=lambda n: (calls.append(n) or 1.0),
                     random_seed=3, n_iterations=4)
    engine.run()
    assert calls, 'prior_fn 未被默认 BayesianUCB 消费'


def test_e03_custom_action_space():
    base = parse_expression('ts_mean(CLOSE, 20)')
    space = _CyclingSpace(base)
    engine = _engine(action_space=space, random_seed=4, n_iterations=3)
    engine.run()
    assert space.i > 0
    assert engine.trees[0].root.children        # 子节点经自定义空间产生


def test_e04_custom_cache():
    cache = _SpyCache()
    engine = _engine(cache=cache, random_seed=5, n_iterations=3)
    engine.run()
    assert cache.gets > 0 and cache.puts > 0


def test_e05_custom_monitor():
    spy = _SpyMonitor()
    engine = _engine(subtree_monitor=spy, random_seed=6, n_iterations=3)
    engine.run()
    assert spy.registers > 0 and spy.avoids > 0


def test_e06_custom_signature_fn():
    calls = []
    engine = _engine(signature_fn=lambda n: (calls.append(1) or 'k'),
                     random_seed=8, n_iterations=3)
    engine.run()
    assert calls


def test_e07_custom_diversity_in_discount():
    class SpyDiv:
        def __init__(self):
            self.calls = 0

        def similarity(self, a, b):
            self.calls += 1
            return 0.0

    spy = SpyDiv()
    pipe = EvaluationPipeline(_evaluator, MeanFitness(), SimpleFitnessCache(),
                              enable_similarity_discount=True, diversity=spy)
    pool = [_node('ts_mean(CLOSE, 20)', depth=3) for _ in range(10)]
    pipe.evaluate(_node('ts_delta(OPEN, 10)', depth=3), pool)
    assert spy.calls == 5                      # Top-5 冠军逐个比对


def test_e08_custom_best_tracker():
    tracker = _SpyTracker()
    engine = _engine(best_tracker=tracker, random_seed=9, n_iterations=3)
    engine.run()
    assert tracker.updates > 0


def test_e09_custom_forest_policy():
    engine = _engine(seed_exprs=('cs_rank(ts_mean(CLOSE, 20))',
                                 'ts_delta(OPEN, 10)'),
                     random_seed=10, n_iterations=4)
    engine.forest_policy = lambda trees, rng: trees[0]
    engine.run()
    assert engine.trees[0].node_count() > 1
    assert engine.trees[1].node_count() == 1   # 第二棵树从未被选


def test_e10_failure_counter_shared():
    fc = FailureCounter()
    engine = _engine(failure_counter=fc, random_seed=11, n_iterations=3)
    engine.run()
    assert fc.attempts > 0


def test_e11_hole_default_skip():
    """Hole-ready 骨架（默认）：含洞子节点跳过——不评估不回传不进池。"""
    space = DefaultActionSpace(actions={'mask_action': _MaskAction()})
    ac = _ac(allowed_actions=['mask_action'])
    engine = MCTSEngineV3(
        _evaluator, MeanFitness(), ac,
        action_space=space,
        config=EngineConfig(n_iterations=3, n_branches=2, verbose=False),
        seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))')],
        random_seed=12)
    engine.run()
    assert engine.trees[0].root.children       # 含洞 child 在树上（骨架可流经）
    assert all(not n.is_partial for n in engine.best_pool())
    # 含洞节点未被评估（默认跳过：不评估不回传）
    assert all(n.fitness <= -999
               for tree in engine.trees for n in tree.all_nodes.values()
               if n.is_partial)


def test_e12_hole_partial_scorer():
    """Hole-ready 骨架（注入 partial_scorer）：含洞树打先验分并回传。"""
    space = DefaultActionSpace(actions={'mask_action': _MaskAction()})
    ac = _ac(allowed_actions=['mask_action'])
    engine = MCTSEngineV3(
        _evaluator, MeanFitness(), ac,
        action_space=space,
        config=EngineConfig(n_iterations=3, n_branches=2, verbose=False),
        seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))')],
        random_seed=13)
    engine.partial_scorer = lambda tree: 0.5
    engine.run()
    partials = [n for tree in engine.trees
                for n in tree.all_nodes.values() if n.is_partial]
    assert partials and all(n.fitness == 0.5 for n in partials)
    assert engine.trees[0].root.visit_count > 1        # 先验分参与回传
    assert all(not n.is_partial for n in engine.best_pool())


# ============================================================
# F 组 · 协议守卫
# ============================================================

def test_f01_search_engine_protocol():
    engine = _engine(random_seed=14)
    assert isinstance(engine, SearchEngine)
    assert isinstance(engine.best() or MCTSNode(expression='x',
                                                 tree=parse_expression('CLOSE')),
                      IndividualLike)


def test_f02_individual_like():
    node = _node('ts_mean(CLOSE, 20)')
    assert isinstance(node, IndividualLike)


def test_f03_lineage_passthrough():
    """种子 meta.lineage.parent_sigs 透传到契约6 归档（relay 接力口径）。"""
    arch = InMemoryArchive()
    engine = MCTSEngineV3(
        _evaluator, MeanFitness(), _ac(),
        archive=arch,
        config=EngineConfig(n_iterations=3, n_branches=2, verbose=False),
        seeds=[SeedSpec(expression='cs_rank(ts_mean(CLOSE, 20))',
                        meta={'lineage': {'parent_sigs': ['p1', 'p2']}})],
        random_seed=15)
    engine.run()
    assert len(arch) >= 1
    recs = arch.query()
    assert any(r.parent_sigs == ('p1', 'p2') for r in recs)


# ============================================================
# G 组 · 验证闸（ScopeFacts.violations；含正对照）
# ============================================================

class _FixedSpace:
    """恒定产出给定树的动作空间（闸门测试用）。"""

    def __init__(self, factory):
        self.factory = factory
        self.applied = 0

    def get_available_actions(self, config, enable_graft=False):
        return ['fixed']

    def sample_actions(self, available, n, rng):
        return list(available) * n

    def apply_action(self, name, tree, rng, ctx):
        self.applied += 1
        return self.factory()


def _expand_with(factory, ac):
    tree = MCTSTree('CLOSE')
    space = _FixedSpace(factory)
    children = tree.expand(tree.root, action_config=ac, n_branches=3,
                           scope_facts=ac.facts, rng=random.Random(0),
                           action_space=space)
    return children, space


def test_g01_gate_rejects_out_of_scope_function():
    ac = _ac(allowed_functions={'ts_mean'})       # 无 cs_rank
    children, space = _expand_with(
        lambda: Call('cs_rank', (make_var('CLOSE'),)), ac)
    assert children == []
    assert space.applied >= 1                      # 动作被执行，被闸拒绝


def test_g02_gate_rejects_out_of_scope_variable():
    ac = _ac(allowed_functions={'ts_mean'}, allowed_variables=['CLOSE'])
    children, _ = _expand_with(
        lambda: Call('ts_mean', (make_var('VOLUME'), Const(20))), ac)
    assert children == []


def test_g03_gate_accepts_in_scope():
    """正对照（MDE 纪律）：范围内树应通过闸。"""
    ac = _ac(allowed_functions={'ts_mean'}, allowed_variables=['CLOSE'])
    children, _ = _expand_with(
        lambda: Call('ts_mean', (make_var('CLOSE'), Const(20))), ac)
    assert len(children) >= 1
    assert children[0].parent is not None
    assert children[0].edge == 'fixed'


def test_g04_depth_gate():
    """M3-01：expand 消费 max_depth —— 表达式深度硬闸（v4 `depth()` 口径，叶=1）。

    [新增] 2026-10-10。背景：v2→v3 换代把 expand 的 `cm` 注入位换成
    scope_facts（只查范围），深度语义没有对应物 ⇒ `EngineConfig.max_depth`
    成为死参数（实测 600 iter / 声明 max_depth=2 下 86.5% 节点越界、
    冠军本身越界）。修复后闸序：查重 → **深度闸** → violations →
    类型闸（g05）→ 回避。
    """
    ac = _ac()
    # ① 确定性闸：固定动作空间产出 depth=3 的树，max_depth=2 ⇒ 全拒
    space = _FixedSpace(
        lambda: parse_expression('ts_mean(ts_roc(CLOSE, 5), 20)'))
    assert expr_depth(space.factory()) == 3
    tree = MCTSTree('CLOSE')
    children = tree.expand(tree.root, action_config=ac, n_branches=3,
                           max_depth=2, scope_facts=ac.facts,
                           rng=random.Random(0), action_space=space)
    assert children == [] and space.applied >= 1
    assert tree.expand_rejects['depth'] >= 1     # 拒绝原因可观测
    # ② 边界含等号：max_depth=3 放行同一候选
    tree2 = MCTSTree('CLOSE')
    children2 = tree2.expand(tree2.root, action_config=ac, n_branches=3,
                             max_depth=3, scope_facts=ac.facts,
                             rng=random.Random(0), action_space=space)
    assert len(children2) >= 1
    # ③ None = 显式不限（config 校验不得把 None 当 int 比较）
    assert EngineConfig(max_depth=None).max_depth is None
    tree3 = MCTSTree('CLOSE')
    children3 = tree3.expand(tree3.root, action_config=ac, n_branches=3,
                             max_depth=None, scope_facts=ac.facts,
                             rng=random.Random(0), action_space=space)
    assert len(children3) >= 1
    # ④ 引擎级端到端：全程产物深度 ≤ max_depth，且闸确实拦过
    eng = _engine(seed_exprs=('CLOSE',), random_seed=7,
                  config=EngineConfig(n_iterations=30, n_branches=3,
                                      max_depth=2, verbose=False, seed=7))
    eng.run()
    for t in eng.trees:
        for n in t.all_nodes.values():
            assert expr_depth(n.tree) <= 2, \
                f'越界节点 depth={expr_depth(n.tree)}: {n.expression}'
    assert sum(t.expand_rejects['depth'] for t in eng.trees) >= 1


def test_g05_type_gate_const_in_data_slot():
    """M3-02/03：已注册原语/宏的数据位收裸 Const ⇒ expand 类型闸拒。

    [新增] 2026-10-10。这类树求值必炸（内核要 1D、Const 编译成 0-D），
    是永远浪费评估预算的废子；graft（供体 Const → 数据位）与
    change_function（同元数不同 data_args 的 siblings 互换把窗口常量
    搬进新函数数据位）两条通道共用本闸 —— 闸挂 expand 验证链（渠道无关），
    不依赖逐个动作自检。算子/三元常量走 numpy 广播合法、不在注册表 ⇒
    天然豁免（正对照③）。
    """
    ac = _ac()
    # ① 数据位常量 ⇒ 拒（ts_delta 数据位 1 个：x）
    children, space = _expand_with(
        lambda: Call('ts_delta', (Const(5), Const(10))), ac)
    assert children == [] and space.applied >= 1
    # ② 正对照：数据位 Var + 参数位 Const ⇒ 放行（闸不误杀合法参数位）
    children2, _ = _expand_with(
        lambda: Call('ts_delta', (make_var('CLOSE'), Const(10))), ac)
    assert len(children2) >= 1
    # ③ 算子豁免：__op_mul 不在注册表 ⇒ `CLOSE * 2` 放行
    children3, _ = _expand_with(lambda: parse_expression('CLOSE * 2'), ac)
    assert len(children3) >= 1


# ============================================================
# H 范围声明：一语义一入口（2026-10-29 方案 B：平铺字段已删除）
# ============================================================

def test_h01_weights_path_only_entry():
    """方案 B（2026-10-29）：声明入口只有 weights 组语法；平铺字段已删除。

    原 `test_h01_fields_path_equivalent_to_weights_path` 随
    `ActionConfig.category_weights` / `func_weights` 删除而退役——不再存在两套
    写法，也就无需等价性对照。本用例改为验证组语法本身在 MCTS ActionConfig 上
    可用（覆盖分层 / 扁平单函数份额 / 集合档成员容器三种形态）。
    """
    cases = [
        {'trend': ({'ema': 3, 'dema': 1}, 10)},   # 分层（原 category+func 组合）
        {'ema': 3, 'dema': 1},                    # 扁平单函数份额（自动归属分类）
        {'trend': ({'ema', 'dema'}, 1)},          # 集合档（成员容器 = 等权）
    ]
    for weights in cases:
        ac = ActionConfig(weights=weights,
                          allowed_variables=['CLOSE', 'HIGH', 'LOW'])
        assert ac.allowed_functions, weights
        assert 'ema' in ac.allowed_functions, weights


def test_h02_flat_fields_removed():
    """方案 B（2026-10-29）：`category_weights` / `func_weights` 已删除，
    传任一旧字段应 TypeError（字段不存在），而不是被静默接受。
    """
    with pytest.raises(TypeError):
        ActionConfig(allowed_variables=['CLOSE'], category_weights={'trend': 10})
    with pytest.raises(TypeError):
        ActionConfig(allowed_variables=['CLOSE'], func_weights={'ema': 3})

# ============================================================
# I. 确定性缺陷：相似度折扣的符号方向（2026-11-16）
# ============================================================


def test_i01_similarity_discount_penalizes_negative_score():
    """相似度=1 ⇒ discount=0.5：正分减半，负分按幅度加重，零分不变。"""
    class FixedFitness:
        def __init__(self, score):
            self.score = score

        def compute(self, panel):
            return self.score

    class IdenticalDiversity:
        def similarity(self, a, b):
            return 1.0

    pool = [_node('ts_mean(CLOSE, 20)', depth=3) for _ in range(10)]
    expected = {1.0: 0.5, 0.0: 0.0, -1.0: -1.5}
    for raw_score, adjusted_score in expected.items():
        pipe = EvaluationPipeline(
            _evaluator, FixedFitness(raw_score), SimpleFitnessCache(),
            enable_similarity_discount=True, diversity=IdenticalDiversity())
        node = _node('ts_delta(OPEN, 10)', depth=3)
        result = pipe.evaluate(node, pool)
        assert result == pytest.approx(adjusted_score), (raw_score, result)
        assert node.fitness == pytest.approx(adjusted_score)
        assert node.train_fitness == pytest.approx(adjusted_score)
        assert node.valid_fitness == -999.0

    # 默认关闭折扣：原始正负分均不调整，锁住可选开关的默认路径。
    for raw_score in (1.0, -1.0):
        pipe = EvaluationPipeline(
            _evaluator, FixedFitness(raw_score), SimpleFitnessCache(),
            diversity=IdenticalDiversity())
        node = _node('ts_delta(OPEN, 10)', depth=3)
        assert pipe.evaluate(node, pool) == pytest.approx(raw_score)
