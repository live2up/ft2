# -*- coding: utf-8 -*-
"""utils/gp/v52b/regression_test.py — v52b 入库回归套件（Phase A / S1）

[新增] 2026-10-07 依据《docs/archive/gp组件化演进方案.md》S1-7 与 §6 Phase A 验收线。
  为什么必须**入库**：`gp升级方案.md` 提案 E 的硬约束 —— v51 时代的可替换性
  探针存放在 `tmp/`（`git ls-files tmp/` 实测 0 个数），验证资产与被验证对象
  同生共死于一个被忽略的目录。本文件把探针转正。

覆盖（与 S1 条目一一对应）：
  · S1-7  可替换性 12/12：逐槽注入自定义实现，**断言自定义方法真被调用**
         （否则"注入了没被用"会假阳性通过 —— 这是 v51 探针的方法论要点）
  · S1-1  BestTrackerProtocol 已声明 global_best / best_pool
  · S1-2  引擎读协议公共名 stagnant_gens（源码级防退化）
  · S1-3  12 个 Protocol 全部可用于 isinstance（未标 runtime_checkable 会 TypeError）
  · S1-4  协议闸：不符协议的注入在**构造期**显式 TypeError 并指出缺失成员
  · S1-5  两个死协议方法（IslandStrategy.enabled / MotifStrategy.size）已删
  · S1-6  op_probs / target_size 显式通道；引擎不再用 dataclasses.replace 夹带
  · 冒烟   小预算端到端跑通 + 报告关键字段齐全

用法：
    python utils/gp/v52b/regression_test.py     # 打印逐条 OK/FAIL + 汇总
    python -m pytest utils/gp/v52b/regression_test.py -q
"""
from __future__ import annotations

import copy
import inspect
import os
import random
import sys
import warnings

sys.path.insert(0, os.getcwd())
warnings.simplefilter('ignore')

import numpy as np                                          # noqa: E402

from utils.ast.v3 import eval_panel                         # noqa: E402

from utils.gp.v52b import (                                 # noqa: E402
    GPEngineV52B, EvolutionConfig,
    Evaluator, Fitness, QuickFilter,
    SelectionStrategy, CrossoverOperator, MutationOperator,
    IslandStrategy, MotifStrategy, StagnationStrategy,
    DirectionTrackerProtocol, BestTrackerProtocol, PopulationStrategy,
)
from utils.gp.v52b.config import Individual, TreeGenConfig   # noqa: E402
from utils.gp.v52b.evaluator import evaluate_individual       # noqa: E402
from utils.gp.v52b.tree_gen import _random_tree_explore       # noqa: E402


# ══════════════════════════════════════════════════════════════════════════
# 合成数据与最简评估链（不依赖 d2 / factor，探针可独立跑）
# ══════════════════════════════════════════════════════════════════════════

def _make_data(T: int = 90, N: int = 4, seed: int = 3) -> dict:
    g = np.random.default_rng(seed)
    close = 10.0 * np.exp(np.cumsum(g.normal(0, 0.02, (T, N)), axis=0))
    return {'CLOSE': close,
            'OPEN': np.vstack([close[:1], close[:-1]]),
            'HIGH': close * 1.01,
            'LOW': close * 0.99,
            'VOLUME': np.abs(g.normal(1e6, 2e5, (T, N)))}


_DATA = _make_data()
_TARGET = np.cumsum(np.random.default_rng(5).normal(0, 1, _DATA['CLOSE'].shape), axis=1)


def _fitness(fv) -> float:
    a = np.asarray(fv, dtype=float)
    m = np.isfinite(a) & np.isfinite(_TARGET)
    if m.sum() < 50:
        return -999.0
    return float(np.corrcoef(a[m], _TARGET[m])[0, 1])


def _small_cfg(**kw) -> EvolutionConfig:
    base = dict(population_size=12, generations=2, max_depth=3)
    base.update(kw)
    return EvolutionConfig(**base)


def _engine(**kw) -> GPEngineV52B:
    kw.setdefault('evaluator', _SpyEvaluator())
    kw.setdefault('fitness', _SpyFitness())
    kw.setdefault('tree_config', TreeGenConfig())
    kw.setdefault('evo_config', _small_cfg())
    kw.setdefault('random_seed', 1)
    kw.setdefault('metric', 'regression')
    return GPEngineV52B(**kw)


# ══════════════════════════════════════════════════════════════════════════
# 12 个"只实现协议声明成员"的探针实现（记录调用，供断言"真被调用"）
# ══════════════════════════════════════════════════════════════════════════

class _SpyEvaluator:
    def __init__(self):
        self.calls = 0

    def __call__(self, tree):
        self.calls += 1
        return eval_panel(tree, _DATA)


class _SpyFitness:
    def __init__(self):
        self.calls = 0

    def compute(self, factor_values):
        self.calls += 1
        return _fitness(factor_values)


class _SpyQuickFilter:
    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-filter'

    def accept(self, individual):
        self.calls += 1
        return True          # 必须放行，否则 fill_population 会空转


class _SpySelection:
    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-selection'

    def select(self, population, fitnesses, rng):
        self.calls += 1
        idx = int(np.argmax(fitnesses))
        return idx, population[idx]


class _SpyCrossover:
    """最小合法交叉：深拷贝两个亲本（可终止、无需依赖默认实现）。"""

    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-crossover'

    def crossover(self, parent1, parent2, config, rng, gen):
        self.calls += 1
        return (Individual(tree=copy.deepcopy(parent1.tree)),
                Individual(tree=copy.deepcopy(parent2.tree)))


class _SpyMutation:
    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-mutation'

    def mutate(self, individual, config, rng, gen):
        self.calls += 1
        return Individual(tree=copy.deepcopy(individual.tree))


class _SpyIsland:
    """S1-5 后协议只剩 split / migrate（enabled 已删）。"""

    def __init__(self):
        self.calls = []

    def split(self, population):
        self.calls.append('split')
        return [list(population)]

    def migrate(self, current_gen, islands):
        self.calls.append('migrate')
        return islands


class _SpyMotif:
    """S1-5 后协议只剩 update / get_seeds（size 已删）。"""

    def __init__(self):
        self.calls = []

    def update(self, population, current_gen):
        self.calls.append('update')

    def get_seeds(self, count, max_depth=6):
        self.calls.append('get_seeds')
        return []


class _SpyStagnation:
    def __init__(self):
        self.calls = 0
        self._g = 0

    def update(self, gen_best_fitness):
        self.calls += 1
        self._g += 1
        return {'mutation_prob': 0.3, 'crossover_prob': 0.5}

    @property
    def stagnant_gens(self):
        return self._g

    def reset(self):
        self._g = 0


class _SpyDirectionTracker:
    def __init__(self):
        self.calls = []

    def classify(self, individual):
        self.calls.append('classify')
        return 'other'

    def update_generation(self, gen, population):
        self.calls.append('update_generation')

    def direction_report(self):
        self.calls.append('direction_report')
        return {}


class _SpyBestTracker:
    """S1-1 后协议要求 global_best / best_pool 都在。"""

    def __init__(self):
        self.calls = []
        self._pool = []
        self.global_best = None

    @property
    def best_fitness(self):
        return self.global_best.fitness if self.global_best else -999.0

    @property
    def best_pool(self):
        return self._pool

    def update(self, population):
        self.calls.append('update')
        for ind in population:
            if ind.fitness is not None and ind.fitness > -900:
                if not self._pool or all(
                        getattr(x, '_sig', x) != getattr(ind, '_sig', ind)
                        for x in self._pool):
                    self._pool.append(ind)
                if self.global_best is None or ind.fitness > self.global_best.fitness:
                    self.global_best = ind

    def top(self, k=5):
        self.calls.append('top')
        return sorted(self._pool, key=lambda x: x.fitness or -999.0,
                      reverse=True)[:k]


class _SpyPopulation:
    """最简种群管理：精英保留 + 变异填充（自带 evaluator/fitness）。

    [说明] 本探针**只调用注入进来的** selection / mutation，不 import 任何
      默认实现 —— 符合"严格只实现 Protocol 声明的方法"的探针纪律。
    """

    def __init__(self, tree_config, evaluator, fitness, quick_filter,
                 parsimony_penalty=0.001, max_depth=3):
        self.tree_config = tree_config
        self.evaluator = evaluator
        self.fitness = fitness
        self.quick_filter = quick_filter
        self.parsimony_penalty = parsimony_penalty
        self.max_depth = max_depth
        self.rng = np.random.default_rng(0)
        self.evaluation_count = 0
        self.calls = []

    def _evaluate(self, ind):
        self.evaluation_count += 1
        return evaluate_individual(self.evaluator, self.fitness, ind,
                                   self.parsimony_penalty)

    def fill_population(self, target_size, seed_ratio=0.1, seeds=None,
                        motif_seeds=None):
        self.calls.append('fill_population')
        out = []
        for _ in range(target_size):
            ind = Individual(tree=_random_tree_explore(self.tree_config, self.max_depth))
            ind.fitness = self._evaluate(ind)
            out.append(ind)
        return out

    def next_generation(self, population, config, selection, crossover,
                        mutation, explore_ratio=0.15, elite_ratio=0.1,
                        random_inject_ratio=0.03, gen=0,
                        op_probs=None, target_size=None):
        self.calls.append('next_generation')
        n = target_size if target_size else config.population_size
        farr = np.array([i.fitness or -999.0 for i in population])
        sorted_pop = sorted(population, key=lambda x: x.fitness or -999.0,
                            reverse=True)
        out = [copy.deepcopy(i) for i in
               sorted_pop[:max(1, int(n * elite_ratio))]]
        while len(out) < n:
            _, parent = selection.select(sorted_pop, farr, self.rng)
            child = mutation.mutate(parent, self.tree_config, self.rng, gen)
            child.fitness = self._evaluate(child)
            out.append(child)
        return out[:n]


# ══════════════════════════════════════════════════════════════════════════
# S1-7 可替换性：逐槽注入 + 断言被调用
# ══════════════════════════════════════════════════════════════════════════

def _run_with(**kw):
    """注入指定组件跑一轮，返回 (engine, spy)。"""
    spy = kw.pop('spy')
    name = kw.pop('slot')
    engine = _engine(**{name: spy}, **kw)
    engine.run(verbose=False)
    return engine, spy


def test_replaceable_evaluator():
    e, s = _run_with(slot='evaluator', spy=_SpyEvaluator())
    assert s.calls > 0, '自定义 evaluator 未被调用（注入了没被用）'


def test_replaceable_fitness():
    e, s = _run_with(slot='fitness', spy=_SpyFitness())
    assert s.calls > 0, '自定义 fitness 未被调用'


def test_replaceable_quick_filter():
    e, s = _run_with(slot='quick_filter', spy=_SpyQuickFilter())
    assert s.calls > 0, '自定义 quick_filter 未被调用'


def test_replaceable_selection():
    e, s = _run_with(slot='selection', spy=_SpySelection())
    assert s.calls > 0, '自定义 selection 未被调用'


def test_replaceable_crossover():
    e, s = _run_with(slot='crossover', spy=_SpyCrossover())
    assert s.calls > 0, '自定义 crossover 未被调用'


def test_replaceable_mutation():
    e, s = _run_with(slot='mutation', spy=_SpyMutation())
    assert s.calls > 0, '自定义 mutation 未被调用'


def test_replaceable_island():
    e, s = _run_with(slot='island_manager', spy=_SpyIsland())
    assert 'split' in s.calls and 'migrate' in s.calls, s.calls


def test_replaceable_motif():
    e, s = _run_with(slot='motif_library', spy=_SpyMotif())
    # get_seeds 只在种群初始化时被调用（fill_population 的 motif 配额）
    assert 'get_seeds' in s.calls and 'update' in s.calls, s.calls
    assert e.best() is not None


def test_replaceable_stagnation():
    e, s = _run_with(slot='stagnation_detector', spy=_SpyStagnation())
    assert s.calls > 0, '自定义 stagnation 未被调用'


def test_replaceable_direction_tracker():
    e, s = _run_with(slot='direction_tracker', spy=_SpyDirectionTracker())
    assert 'update_generation' in s.calls and 'direction_report' in s.calls, s.calls


def test_replaceable_best_tracker():
    e, s = _run_with(slot='best_tracker', spy=_SpyBestTracker())
    assert 'update' in s.calls, s.calls
    assert s.global_best is not None, 'global_best 未被填充'
    # top() 由引擎**公开 API** 消费（报告/接力），run() 内不直接调用 ——
    # 故单独走一次 engine.top() 才能证明该成员真的被引擎使用。
    assert e.top(3) is not None
    assert 'top' in s.calls, s.calls


def test_replaceable_population_manager():
    pop = _SpyPopulation(TreeGenConfig(), _SpyEvaluator(), _SpyFitness(),
                         _SpyQuickFilter(), 0.001, 3)
    engine = _engine(population_manager=pop, quick_filter=pop.quick_filter)
    engine.run(verbose=False)
    assert pop.calls.count('fill_population') == 1, pop.calls
    assert pop.calls.count('next_generation') >= 1, pop.calls


# ══════════════════════════════════════════════════════════════════════════
# S1-1 / S1-2 / S1-3 / S1-4 / S1-5 / S1-6 逐条守卫
# ══════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════
# max_depth 硬约束回归（2026-10-07 修复 v5→v51 迁移回归）
# ══════════════════════════════════════════════════════════════════════════

def test_max_depth_is_hard_bound_on_mutation():
    """变异产物必须不超 max_depth（v5 语义）。

    为什么需要这条守卫：`gp/v5/engine.py:721-728` 原本有"变异后越深则放弃
    并回退父代"的校验；v5 → v51 组件化时，crossover 侧的校验保住了
    （`operators.py` 内的 `tree_depth(child) > self.max_depth`），**变异侧全丢**
    —— `MutationPipeline.mutate()` 只把 max_depth 传给"生成子树"，产物深度
    只记录不拒绝。

    实测后果（AI_tez `exp14-01-a`，见 memory/2026-10-07）：配置
    `max_depth=4` 时冠军 `depth=6`（独立复核 tree_depth=6）。
    `_mutate_insert_condition` 每次把子树包一层 IfExp ⇒ 深度跨代单调递增。

    本用例锁死"输入在界内 ⇒ 任何变异产物都不得越界"。
    """
    from utils.ast.v3 import parse_expression, tree_depth
    from utils.gp.v52b.operators import MutationPipeline

    base = parse_expression('ts_zscore(ts_mean(CLOSE, 10), 20)')
    ind = Individual(tree=base, fitness=0.1)
    base_depth = tree_depth(base.body)
    assert base_depth <= 3, base_depth

    for max_d in (base_depth, 5):
        pipe = MutationPipeline(max_depth=max_d)
        rng = np.random.default_rng(11)
        cfg = TreeGenConfig(rng=random.Random(7))
        violations = []
        for _ in range(300):
            child = pipe.mutate(ind, cfg, rng, 0)
            d = tree_depth(child.tree.body)
            if d > max_d:
                violations.append((d, child.expression_str))
        assert not violations, (
            '变异产物越界 %d/300 例（max_depth=%d，输入深度=%d），例如 depth=%d: %s'
            % (len(violations), max_d, base_depth,
               violations[0][0], violations[0][1]))


def test_max_depth_not_enforced_when_disabled():
    """`max_depth=None` 保持旧行为（不设硬边界）—— 兼容直接构造方。

    引擎路径**总是**显式传入 `evo_config.max_depth`（见 engine.py 构造），
    故"默认修好"由引擎保证；本条只锁"显式关闭时不误伤"。
    """
    from utils.ast.v3 import parse_expression
    from utils.gp.v52b.operators import MutationPipeline

    pipe = MutationPipeline(max_depth=None)
    rng = np.random.default_rng(3)
    cfg = TreeGenConfig(rng=random.Random(5))
    ind = Individual(tree=parse_expression('ts_mean(CLOSE, 10)'), fitness=0.1)
    for _ in range(50):                       # 只要求不抛异常
        pipe.mutate(ind, cfg, rng, 0)


def test_engine_run_respects_max_depth():
    """端到端：一次真实 run 后，种群个体深度不得超 `evo_config.max_depth`。"""
    from utils.ast.v3 import tree_depth

    MAXD = 3
    engine = _engine(evaluator=_SpyEvaluator(), fitness=_SpyFitness(),
                     evo_config=_small_cfg(generations=3, max_depth=MAXD))
    engine.run(verbose=False)
    pool = engine.top(200)
    bad = [(i.depth, i.expression_str) for i in pool if i.depth > MAXD]
    assert not bad, 'run 后仍有越界个体 %d 例，例如 depth=%d: %s' % (
        len(bad), bad[0][0], bad[0][1])
    # 顺带：Individual.depth 字段与现场复算一致（防字段与树脱节）
    for i in pool:
        assert i.depth == tree_depth(i.tree.body), i.expression_str


def _code_only(src: str) -> str:
    """剔除注释后的源码 —— 源码级守卫的判据面。

    为什么不能直接对 `inspect.getsource` 结果做字符串断言：改造注释里
    常常"引述"被修掉的旧写法（如"原读私有名 `_stagnant_gens`"），
    直接断言会把自己的说明文字判成回归。故先按行切掉 `#` 之后的内容。
    """
    return '\n'.join(line.split('#', 1)[0] for line in src.splitlines())


def test_s1_1_best_tracker_protocol_declares_engine_used_members():
    attrs = set(getattr(BestTrackerProtocol, '__protocol_attrs__', ()))
    assert {'global_best', 'best_pool'} <= attrs, attrs

    # 断言段真能把"缺这两个成员"的实现挡下来（不短路：必须真去构造引擎）
    class Bad:
        def update(self, population): ...
        def top(self, k=5): return []
        @property
        def best_fitness(self): return -999.0
    try:
        _engine(best_tracker=Bad())
    except TypeError as exc:
        assert 'global_best' in str(exc) or 'best_pool' in str(exc), exc
    else:
        raise AssertionError('缺 global_best/best_pool 的实现应被构造期拦截')


def test_s1_2_engine_reads_public_stagnant_gens():
    code = _code_only(inspect.getsource(GPEngineV52B))
    assert '_stagnant_gens' not in code, '引擎仍读私有名 _stagnant_gens'
    assert 'stagnation_detector.stagnant_gens' in code


def test_s1_3_all_twelve_protocols_are_runtime_checkable():
    protos = [Evaluator, Fitness, QuickFilter, SelectionStrategy,
              CrossoverOperator, MutationOperator, IslandStrategy,
              MotifStrategy, StagnationStrategy, DirectionTrackerProtocol,
              BestTrackerProtocol, PopulationStrategy]
    assert len(protos) == 12, len(protos)
    for p in protos:
        # 未标 @runtime_checkable 时 isinstance 直接抛
        # TypeError: Instance and class checks can only be used with
        # @runtime_checkable protocols. 本断言即该缺陷的守卫。
        try:
            isinstance(object(), p)
        except TypeError as exc:
            raise AssertionError(
                '%s 未标 @runtime_checkable: %s' % (p.__name__, exc)) from exc


def test_s1_4_protocol_gate_rejects_and_names_missing_members():
    class NotSelection:
        pass
    try:
        _engine(selection=NotSelection())
        raise AssertionError('不符协议的组件应在构造期被拒')
    except TypeError as exc:
        msg = str(exc)
        assert 'selection' in msg and 'select' in msg, msg


def test_s1_5_dead_protocol_methods_removed():
    for proto, dead in ((IslandStrategy, 'enabled'), (MotifStrategy, 'size')):
        attrs = set(getattr(proto, '__protocol_attrs__', ()))
        assert dead not in attrs, (proto.__name__, dead, attrs)
    # 实现侧保留（内部使用 / 公开访问器），不做破坏性删除
    from utils.gp.v52b import IslandManager, MotifLibrary
    assert hasattr(IslandManager, 'enabled')
    assert hasattr(MotifLibrary, 'size')


def test_s1_6_explicit_channel_signature_and_no_config_smuggling():
    from utils.gp.v52b.population import PopulationManager
    sig = inspect.signature(PopulationManager.next_generation)
    assert 'op_probs' in sig.parameters and 'target_size' in sig.parameters
    assert sig.parameters['op_probs'].default is None, '默认 None = 回落 config（兼容旧调用方）'
    assert sig.parameters['target_size'].default is None
    assert list(sig.parameters)[-2:] == ['op_probs', 'target_size'], '必须在尾部（不动既有位置参数）'
    src = inspect.getsource(GPEngineV52B.run)
    assert 'replace(s_cfg' not in src.replace(' ', ''), '引擎仍在用 dataclasses.replace 夹带动态状态'
    assert 'op_probs=op_probs' in src and 'target_size=len(island_pop)' in src


def test_s1_6_target_size_is_honoured():
    """行为面：target_size 显式给出时，代数输出长度听它而非 config.population_size。"""
    pop = _SpyPopulation(TreeGenConfig(), _SpyEvaluator(), _SpyFitness(),
                         _SpyQuickFilter(), 0.001, 3)
    parents = pop.fill_population(8)
    cfg = _small_cfg(population_size=99)
    out = pop.next_generation(parents, cfg, _SpySelection(), _SpyCrossover(),
                              _SpyMutation(), target_size=6)
    assert len(out) == 6, len(out)


def test_engine_smoke_report_fields():
    engine = _engine(evaluator=_SpyEvaluator(), fitness=_SpyFitness())
    report = engine.run(verbose=False)
    for key in ('best_fitness', 'best_expression', 'best_pool_size',
                'generations_run', 'stagnant_gens', 'engine_version'):
        assert key in report, (key, sorted(report))
    assert report['engine_version'] == 'v52b'
    assert engine.best() is not None
    sr = engine.to_search_report()
    assert sr.engine == 'gp/v52b' and sr.evaluations > 0
    assert all(s.expression for s in sr.best_pool), 'best_pool 表达式不得为空'


# ══════════════════════════════════════════════════════════════════════════
# P2-36 收口：软偏置路径的变量闭集（2026-10-08 v9；自 v51 立项以来首条定向用例）
# ══════════════════════════════════════════════════════════════════════════

def _v3_vars(tree) -> set:
    """v3 树中的**数据变量名**（排除函数名 —— v3 的 `Call.func` 也是 `ast.Name`）。"""
    import ast as _ast
    funcs = {id(n.func) for n in _ast.walk(tree)
             if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Name)}
    return {n.id.upper() for n in _ast.walk(tree)
            if isinstance(n, _ast.Name) and id(n) not in funcs
            and n.id not in ('True', 'False', 'None', 'math')}


def _ast_unparse(tree) -> str:
    import ast as _ast
    return _ast.unparse(tree)


def test_unbiased_cfg_respects_variable_fallback():
    """[修复] 2026-10-08 v9（gp升级方案 §5.3 修法一）：`_unbiased_cfg` 改读
    `cfg.allowed_variables`（带 var_weights 兜底）＝与主通道**同一出口**。

    原读 `resolved_scope.variables` 在软偏置路径（只给 var_weights、不设
    var_allowlist）下为空 ⇒ 探索/变异通道回落**默认变量池**（实测越界 5/6，
    `tmp/probe_p236_v53_vs_v52b.py`；该洞自 v51 起三代同构复制，验证侧
    `SyntaxConstraint` 只查函数名故无人拦截）。随机流安全已实测：
    `random.choices(k=1)` 恒消耗一次抽样 ⇒ 非软偏置配置逐位不变。
    """
    cfg = TreeGenConfig(rng=random.Random(7),
                        weights={'ts_mean': 1, 'ts_std': 1, 'ts_rank': 1},
                        var_weights={'CLOSE': 1.0})
    for _ in range(12):
        t = _random_tree_explore(cfg, max_depth=3)
        bad = _v3_vars(t) - {'CLOSE'}
        assert not bad, (_ast_unparse(t), bad)


def test_engine_softbias_scope_closed_end_to_end():
    """P2-36 端到端：软偏置配置跑一轮，**进入评估**的个体变量 ⊆ 声明集。"""
    seen = []

    def rec_eval(tree):
        seen.append(tree)
        return eval_panel(tree, _DATA)

    cfg = TreeGenConfig(rng=random.Random(3),
                        weights={'ts_mean': 1, 'ts_std': 1, 'ts_rank': 1},
                        var_weights={'CLOSE': 1.0})
    engine = _engine(evaluator=rec_eval, fitness=_SpyFitness(),
                     tree_config=cfg,
                     evo_config=_small_cfg(population_size=24, generations=2,
                                           max_depth=3))
    engine.run(verbose=False)
    assert seen, '没有任何个体进入评估'
    bad = sorted({v for t in seen for v in _v3_vars(t)} - {'CLOSE'})
    assert not bad, f'越界变量进入评估: {bad}'


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('  OK   %s' % name)
            except Exception as exc:                      # noqa: BLE001
                fails += 1
                print('  FAIL %s -> %s: %s' % (name, type(exc).__name__, exc))
    print('\n%s' % ('ALL PASS' if not fails else '%d FAILED' % fails))
    sys.exit(1 if fails else 0)
