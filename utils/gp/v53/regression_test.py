# -*- coding: utf-8 -*-
"""utils/gp/v53 回归测试 — GP v53（ast v4 原生）的入库红线

[新增] 2026-10-08 gpv53 波二。为什么必须入库：v53 是本仓库**首个 ast v4 消费端**，
  v4 契约面（`SampleSpace` / 路径手术 / `ScopeFacts` 校验）此前无任何真实使用者，
  只有把"造树→变异→交叉→去重→编排→报告"整条链固化，才能真正把 v4 的消费面
  钉住（《docs/archive/astv4方案_归档20261022.md》C2「完善性以真实消费端为准」）。

验收口径（断代后，用户 2026-10-08 拍板）：
 ① 造树/变异/交叉的产物**合法**（过 v4 `ScopeFacts.violations`）且深度受控；
 ② `expr_str` 产物**可被 v4 parse 回收**且求值同值（种子接力的前提）；
 ③ **同 seed 可复现**（不做跨引擎对拍）；
 ④ 引擎装配面：协议闸显式报错、`SearchReport` 字段齐、去重池正确。

[补充] 2026-10-08 v9：v53 转主力后，**装配面覆盖补齐到不低于维护版 v52b** ——
  E 段 12 个 `test_replaceable_*`（逐槽注入 + 断言自定义实现**真被调用**）与
  F 段 S1 守卫 + 深度端到端，均自 `gp/v52b/regression_test.py` 移植
  （口径理由：主力引擎不应比维护版更少被钉住）。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest utils/gp/v53/regression_test.py -q
      python utils/gp/v53/regression_test.py
"""
from __future__ import annotations

import inspect
import random
import sys
import traceback

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast.v4 import (Call, Var, depth, eval_panel, expr_str,  # noqa: E402
                         parse_expression, same, walk)
from utils.gp.v53 import (BestTrackerProtocol, CrossoverOperator,  # noqa: E402
                         DirectionTrackerProtocol, Evaluator,
                         EvolutionConfig, Fitness, GPEngineV53, Individual,
                         IslandManager, IslandStrategy, MotifLibrary,
                         MotifStrategy, MutationOperator, PopulationManager,
                         PopulationStrategy, QuickFilter, SelectionStrategy,
                         StagnationStrategy, TreeGenConfig,
                         evaluate_individual)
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
    """不符协议的注入组件必须在**构造期**显式 `TypeError`（不静默回退）。

    [强化] 2026-10-08 v9（移植 v52b 的 S1-4 断言段）：不只要求"抛了 TypeError"，
    还要求**报文点名槽位与缺失成员** —— 否则用户拿到一句无信息量的 TypeError，
    仍需自行猜测哪个组件不合规（v52b 侧同款守卫见其 S1-4 用例）。
    """
    class NotSelection:
        pass

    try:
        _mk_engine(selection=NotSelection())
        raise AssertionError('协议闸未拦下不合法 selection')
    except AssertionError:
        raise
    except TypeError as exc:
        msg = str(exc)
        assert 'selection' in msg and 'select' in msg, msg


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
# D2. P2-36 收口：软偏置路径的变量闭集（2026-10-08 v9）
# ============================================================

def _vars_of(tree) -> set:
    """IR 树中的数据变量名（大写）。"""
    return {n.name.upper() for n in walk(tree) if isinstance(n, Var)}


def test_unbiased_cfg_respects_variable_fallback():
    """P2-36 收口（生成侧）：软偏置路径下**探索通道**产物变量 ⊆ 声明集。

    [修复] 2026-10-08 v9：`_unbiased_cfg` 原读 `resolved_scope.variables`
    —— 软偏置路径（只给 `var_weights`、不设 `var_allowlist`）下为空 ⇒ 回落
    **默认变量池**，探索/变异通道越界（实测 5/6；该洞自 v51 起三代同构复制，
    `tmp/probe_p236_v53_vs_v52b.py`）。改读 `cfg.allowed_variables`（带
    var_weights 兜底）＝与主通道**同一出口**（gp升级方案 §5.3 修法一）。
    本用例是 P2-36 自 v51 立项以来的**第一条定向用例**。
    """
    cfg = _cfg(21, weights={'ts_mean': 1, 'ts_std': 1, 'ts_rank': 1},
               var_weights={'CLOSE': 1.0})
    for _ in range(12):
        t = _random_tree_explore(cfg, max_depth=3)
        bad = _vars_of(t) - {'CLOSE'}
        assert not bad, (expr_str(t), bad)


def test_engine_softbias_scope_closed_end_to_end():
    """P2-36 收口（端到端）：软偏置配置跑一轮，**进入评估**的个体 ⊆ 声明集。

    判据 = "进入评估"（记录型 evaluator）：任何个体到达评估前必已通过
    `population._constraint_check`（验证侧）——本用例同时锁生成侧与验证侧。
    """
    seen = []

    def rec_eval(tree):
        seen.append(tree)
        return eval_panel(tree, DATA, ranked=True)

    cfg = TreeGenConfig(rng=random.Random(3),
                        weights={'ts_mean': 1, 'ts_std': 1, 'ts_rank': 1},
                        var_weights={'CLOSE': 1.0})
    eng = GPEngineV53(evaluator=rec_eval, fitness=_Fitness(), tree_config=cfg,
                      evo_config=EvolutionConfig(population_size=24,
                                                 generations=2, max_depth=3),
                      random_seed=1, metric='probe')
    eng.run(verbose=False)
    assert seen, '没有任何个体进入评估'
    bad = sorted({v for t in seen for v in _vars_of(t)} - {'CLOSE'})
    assert not bad, f'越界变量进入评估: {bad}'


# ============================================================
# D3. 自适应聚焦（weight_provider）：分布可动、边界不可动（2026-10-08 v9）
# ============================================================

def test_apply_focus_swaps_space_not_facts():
    """自适应聚焦的结构不变量：**分布（space）可换、边界（facts）不可换**。

    [新增] 2026-10-08 v9。"灵活性加在分布层，刚性留在边界层"的用例化：
    provider 重建 SampleSpace 后，候选集（`function_names`）与 `facts` 对象
    恒等；越界键由 SampleSpace 构造闸以 `ScopeError` 拒绝（不静默裁剪，红线 2）；
    plan 为 None ⇒ 还原静态。`facts` 本身无 setter（结构性只读）。
    """
    from utils.ast.v4 import ScopeError
    eng = _mk_engine(seed=5)
    static = eng.tree_config.space
    eng.evo_config.weight_provider = lambda gen, i, rep: {'ts_mean': 1.0}
    eng._apply_focus(0, 0, static)
    assert eng.tree_config.space is not static, 'space 应被重建'
    assert eng.tree_config.space.function_names == static.function_names, \
        '候选集不得变（边界层刚性）'
    assert eng.tree_config.facts is static.facts, 'facts 不得换'
    eng.tree_config.space = static                       # 还原
    # provider 返回 None ⇒ 还原静态
    eng.evo_config.weight_provider = lambda gen, i, rep: None
    eng._apply_focus(1, 0, static)
    assert eng.tree_config.space is static
    # 越界键 ⇒ ScopeError（不静默裁剪）
    eng.evo_config.weight_provider = lambda gen, i, rep: {'nope': 1.0}
    try:
        eng._apply_focus(2, 0, static)
        raise AssertionError('越界键应被 ScopeError 拒绝')
    except ScopeError:
        pass
    finally:
        eng.tree_config.space = static
        eng.evo_config.weight_provider = None


def test_weight_provider_deterministic_and_per_island():
    """provider 生效时：① 同 seed 仍可复现；② 每代每岛都被调用（island_idx 可用）。

    [新增] 2026-10-08 v9。确定性口径：provider 必须是 `(gen, island_idx, report)`
    的**纯函数**（不得内部持随机源）——这是 provider 契约的一部分，本用例以
    "同 seed 两次 run 逐位一致"锁死。
    """
    calls = []

    def provider(gen, island_idx, report):
        calls.append((gen, island_idx))
        return {'ts_mean': 3.0, 'ts_std': 1.0} if gen >= 1 else None

    def build():
        return GPEngineV53(
            evaluator=_evaluator, fitness=_Fitness(),
            tree_config=TreeGenConfig(rng=random.Random(9)),
            evo_config=EvolutionConfig(population_size=24, generations=2,
                                       max_depth=3, num_islands=2,
                                       weight_provider=provider),
            random_seed=13, metric='probe')

    r1 = build().run(verbose=False)
    calls.clear()
    r2 = build().run(verbose=False)
    assert r1['best_fitness'] == r2['best_fitness'], (
        r1['best_fitness'], r2['best_fitness'])
    assert r1['best_expression'] == r2['best_expression']
    assert {(0, 0), (0, 1), (1, 0), (1, 1)} <= set(calls), sorted(set(calls))


# ============================================================
# E. 注入面可替换性 12/12（S1-7：逐槽注入 + 断言"真被调用"）
# ============================================================
#
# [新增] 2026-10-08 v9（v53 转主力后与 v52b 对齐）。自 `gp/v52b/regression_test.py`
#   同段移植，方法论要点原样保留：
#     · 探针**只实现协议声明的成员**（不 import 任何默认实现）；
#     · 断言**自定义方法真被调用** —— 否则"注入了没被用"会假阳性通过。
#   v53 侧的适配只有一处：树是 v4 **IR（不可变）** ⇒ 探针的"克隆"直接**共享子树**，
#   不再需要 `copy.deepcopy`（v52b 侧必须深拷贝防就地污染）。

def _engine_any(**kw) -> GPEngineV53:
    """setdefault 形态的引擎构造（避免与 `_mk_engine` 的显式实参撞名）。"""
    kw.setdefault('evaluator', _SpyEvaluator())
    kw.setdefault('fitness', _SpyFitness())
    kw.setdefault('evo_config', EvolutionConfig(population_size=12,
                                                generations=2, max_depth=3))
    kw.setdefault('random_seed', 1)
    kw.setdefault('metric', 'regression')
    return GPEngineV53(**kw)


def _run_with(slot, spy, **kw):
    """注入指定槽位跑一轮，返回 (engine, spy)。"""
    engine = _engine_any(**{slot: spy}, **kw)
    engine.run(verbose=False)
    return engine, spy


class _SpyEvaluator:
    def __init__(self):
        self.calls = 0

    def __call__(self, tree):
        self.calls += 1
        return eval_panel(tree, DATA, ranked=True)


class _SpyFitness:
    def __init__(self):
        self.calls = 0

    def compute(self, factor_values):
        self.calls += 1
        fv = np.asarray(factor_values, dtype=float)
        v = fv[np.isfinite(fv)]
        return float(np.std(v)) if v.size else -999.0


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
    """最小合法交叉：IR 不可变 ⇒ 直接共享两个亲本的树（零深拷贝）。"""

    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-crossover'

    def crossover(self, parent1, parent2, config, rng, gen):
        self.calls += 1
        return Individual(tree=parent1.tree), Individual(tree=parent2.tree)


class _SpyMutation:
    def __init__(self):
        self.calls = 0

    @property
    def name(self):
        return 'spy-mutation'

    def mutate(self, individual, config, rng, gen):
        self.calls += 1
        return Individual(tree=individual.tree)


class _SpyIsland:
    def __init__(self):
        self.calls = []

    def split(self, population):
        self.calls.append('split')
        return [list(population)]

    def migrate(self, current_gen, islands):
        self.calls.append('migrate')
        return islands


class _SpyMotif:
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
    """签名去重 + 全局最优（成员与 `BestTrackerProtocol` 一致，不得多不得少）。"""

    def __init__(self):
        self.calls = []
        self._pool = []
        self.global_best = None
        self._by_sig = {}

    @property
    def best_fitness(self):
        return self.global_best.fitness if self.global_best else -999.0

    @property
    def best_pool(self):
        return self._pool

    def update(self, population):
        self.calls.append('update')
        for ind in population:
            if ind.fitness is None or ind.fitness <= -900:
                continue
            sig = ind.signature or ind.expression_str
            prev = self._by_sig.get(sig)
            if prev is None:
                self._by_sig[sig] = ind
                self._pool.append(ind)
            elif ind.fitness > prev.fitness:      # 同签名 → 更优者胜
                self._pool[self._pool.index(prev)] = ind
                self._by_sig[sig] = ind
            if self.global_best is None or ind.fitness > self.global_best.fitness:
                self.global_best = ind

    def top(self, k=5):
        self.calls.append('top')
        return sorted(self._pool, key=lambda x: x.fitness if x.fitness is not None else -999.0,
                      reverse=True)[:k]


class _SpyPopulation:
    """最简种群管理：精英保留 + 变异填充（自带 evaluator / fitness）。

    只调用注入进来的 selection / mutation，不 import 任何默认实现。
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
            ind = Individual(tree=_random_tree_explore(self.tree_config,
                                                       self.max_depth))
            ind.fitness = self._evaluate(ind)
            out.append(ind)
        return out

    def next_generation(self, population, config, selection, crossover,
                        mutation, explore_ratio=0.15, elite_ratio=0.1,
                        random_inject_ratio=0.03, gen=0,
                        op_probs=None, target_size=None):
        self.calls.append('next_generation')
        n = target_size if target_size else config.population_size
        farr = np.array([i.fitness if i.fitness is not None else -999.0 for i in population])
        sorted_pop = sorted(population, key=lambda x: x.fitness if x.fitness is not None else -999.0,
                            reverse=True)
        out = [Individual(tree=i.tree) for i in
               sorted_pop[:max(1, int(n * elite_ratio))]]
        while len(out) < n:
            _, parent = selection.select(sorted_pop, farr, self.rng)
            child = mutation.mutate(parent, self.tree_config, self.rng, gen)
            child.fitness = self._evaluate(child)
            out.append(child)
        return out[:n]


def test_replaceable_evaluator():
    _, s = _run_with('evaluator', _SpyEvaluator())
    assert s.calls > 0, '自定义 evaluator 未被调用（注入了没被用）'


def test_replaceable_fitness():
    _, s = _run_with('fitness', _SpyFitness())
    assert s.calls > 0, '自定义 fitness 未被调用'


def test_replaceable_quick_filter():
    _, s = _run_with('quick_filter', _SpyQuickFilter())
    assert s.calls > 0, '自定义 quick_filter 未被调用'


def test_replaceable_selection():
    _, s = _run_with('selection', _SpySelection())
    assert s.calls > 0, '自定义 selection 未被调用'


def test_replaceable_crossover():
    _, s = _run_with('crossover', _SpyCrossover())
    assert s.calls > 0, '自定义 crossover 未被调用'


def test_replaceable_mutation():
    _, s = _run_with('mutation', _SpyMutation())
    assert s.calls > 0, '自定义 mutation 未被调用'


def test_replaceable_island():
    _, s = _run_with('island_manager', _SpyIsland())
    assert 'split' in s.calls and 'migrate' in s.calls, s.calls


def test_replaceable_motif():
    e, s = _run_with('motif_library', _SpyMotif())
    # get_seeds 只在种群初始化时被调用（fill_population 的 motif 配额）
    assert 'get_seeds' in s.calls and 'update' in s.calls, s.calls
    assert e.best() is not None


def test_replaceable_stagnation():
    _, s = _run_with('stagnation_detector', _SpyStagnation())
    assert s.calls > 0, '自定义 stagnation 未被调用'


def test_replaceable_direction_tracker():
    _, s = _run_with('direction_tracker', _SpyDirectionTracker())
    assert 'update_generation' in s.calls and 'direction_report' in s.calls, s.calls


def test_replaceable_best_tracker():
    e, s = _run_with('best_tracker', _SpyBestTracker())
    assert 'update' in s.calls, s.calls
    assert s.global_best is not None, 'global_best 未被填充'
    # top() 由引擎**公开 API** 消费（报告 / 接力），run() 内不直接调用 ——
    # 故单独走一次 engine.top() 才能证明该成员真的被引擎使用。
    assert e.top(3) is not None
    assert 'top' in s.calls, s.calls


def test_replaceable_population_manager():
    pop = _SpyPopulation(TreeGenConfig(), _SpyEvaluator(), _SpyFitness(),
                         _SpyQuickFilter(), 0.001, 3)
    engine = _engine_any(population_manager=pop, quick_filter=pop.quick_filter)
    engine.run(verbose=False)
    assert pop.calls.count('fill_population') == 1, pop.calls
    assert pop.calls.count('next_generation') >= 1, pop.calls


# ============================================================
# F. 深度端到端 + S1 协议面守卫（自 v52b 移植，逐条核对过 v53 现状）
# ============================================================

def test_max_depth_not_enforced_when_disabled():
    """`max_depth=None` 保持旧行为（不设硬边界）—— 兼容直接构造方。

    引擎路径**总是**显式传入 `evo_config.max_depth`（见 engine 构造），
    故"默认修好"由引擎保证；本条只锁"显式关闭时不误伤"。
    """
    pipe = MutationPipeline(max_depth=None)
    rng = np.random.default_rng(3)
    cfg = _cfg(5)
    ind = Individual(tree=parse_expression('ts_mean(CLOSE, 10)'))
    for _ in range(50):                       # 只要求不抛异常
        pipe.mutate(ind, cfg, rng, 0)


def test_engine_run_respects_max_depth():
    """端到端：一次真实 run 后，最优池个体深度不得超 `evo_config.max_depth`。

    [依据] v52b 2026-10-07 的实测教训（`max_depth=4` 却出 depth=6，见
      `memory/2026-10-07`）：`insert_cond` 每代包一层 IfExp，缺后置校验则单调增深。
      v53 首日即带后置校验，本条把它锁在**引擎**层面（不只流水线层面）。
    """
    MAXD = 3
    engine = _engine_any(evo_config=EvolutionConfig(population_size=24,
                                                    generations=3,
                                                    max_depth=MAXD))
    engine.run(verbose=False)
    pool = engine.top(200)
    bad = [(i.depth, i.expression_str) for i in pool if i.depth > MAXD]
    assert not bad, 'run 后仍有越界个体 %d 例，例如 depth=%d: %s' % (
        len(bad), bad[0][0], bad[0][1])
    # 顺带：`Individual.depth` 字段与现场复算一致（防字段与树脱节）
    for i in pool:
        assert i.depth == depth(i.tree), i.expression_str


def _code_only(src: str) -> str:
    """剔除注释后的源码 —— 源码级守卫的判据面。

    为什么不能直接对 `inspect.getsource` 做字符串断言：改造注释里常"引述"被
    修掉的旧写法，直接断言会把自己的说明文字判成回归。故先按行切掉 `#` 之后内容。
    """
    return '\n'.join(line.split('#', 1)[0] for line in src.splitlines())


def test_s1_1_best_tracker_protocol_declares_engine_used_members():
    attrs = set(getattr(BestTrackerProtocol, '__protocol_attrs__', ()))
    assert {'global_best', 'best_pool'} <= attrs, attrs

    class Bad:                      # 缺 global_best / best_pool
        def update(self, population):
            ...

        def top(self, k=5):
            return []

        @property
        def best_fitness(self):
            return -999.0

    try:
        _engine_any(best_tracker=Bad())
    except TypeError as exc:
        msg = str(exc)
        assert 'global_best' in msg or 'best_pool' in msg, msg
    else:
        raise AssertionError('缺 global_best/best_pool 的实现应被构造期拦截')


def test_s1_2_engine_reads_public_stagnant_gens():
    code = _code_only(inspect.getsource(GPEngineV53))
    assert '_stagnant_gens' not in code, '引擎仍读私有名 _stagnant_gens'
    assert 'stagnation_detector.stagnant_gens' in code


def test_s1_3_all_twelve_protocols_are_runtime_checkable():
    protos = [Evaluator, Fitness, QuickFilter, SelectionStrategy,
              CrossoverOperator, MutationOperator, IslandStrategy,
              MotifStrategy, StagnationStrategy, DirectionTrackerProtocol,
              BestTrackerProtocol, PopulationStrategy]
    assert len(protos) == 12, len(protos)
    for p in protos:
        # 未标 @runtime_checkable 时 isinstance 直接抛 TypeError
        # ("Instance and class checks can only be used with @runtime_checkable
        #  protocols.")。本断言即该缺陷的守卫。
        try:
            isinstance(object(), p)
        except TypeError as exc:
            raise AssertionError(
                '%s 未标 @runtime_checkable: %s' % (p.__name__, exc)) from exc


def test_s1_5_dead_protocol_methods_removed():
    for proto, dead in ((IslandStrategy, 'enabled'), (MotifStrategy, 'size')):
        attrs = set(getattr(proto, '__protocol_attrs__', ()))
        assert dead not in attrs, (proto.__name__, dead, attrs)
    # 实现侧保留（内部使用 / 公开访问器），不做破坏性删除
    assert hasattr(IslandManager, 'enabled')
    assert hasattr(MotifLibrary, 'size')


def test_s1_6_explicit_channel_signature_and_no_config_smuggling():
    sig = inspect.signature(PopulationManager.next_generation)
    assert 'op_probs' in sig.parameters and 'target_size' in sig.parameters
    assert sig.parameters['op_probs'].default is None, '默认 None = 回落 config'
    assert sig.parameters['target_size'].default is None
    assert list(sig.parameters)[-2:] == ['op_probs', 'target_size'], \
        '必须在尾部（不动既有位置参数）'
    src = inspect.getsource(GPEngineV53.run)
    assert 'replace(s_cfg' not in src.replace(' ', ''), \
        '引擎仍在用 dataclasses.replace 夹带动态状态'
    assert 'op_probs=op_probs' in src and 'target_size=len(island_pop)' in src


def test_s1_6_target_size_is_honoured():
    """行为面：`target_size` 显式给出时，代数输出长度听它而非 `population_size`。"""
    pop = _SpyPopulation(TreeGenConfig(), _SpyEvaluator(), _SpyFitness(),
                         _SpyQuickFilter(), 0.001, 3)
    parents = pop.fill_population(8)
    cfg = EvolutionConfig(population_size=99)
    out = pop.next_generation(parents, cfg, _SpySelection(), _SpyCrossover(),
                              _SpyMutation(), target_size=6)
    assert len(out) == 6, len(out)


# ============================================================
# G. AURORA 组件（gp v6 算法组件化融入，2026-10-11）
# ============================================================

def test_aurora_stats_shape_and_finite():
    """8 维行为统计：形状正确 + 全部有限（NaN 面板输入也不许泄漏 NaN）。"""
    from utils.gp.v53.aurora import extract_factor_stats
    panel = np.random.RandomState(0).randn(60, 4)
    panel[0, 0] = np.nan
    stats = extract_factor_stats(panel)
    assert stats.shape == (8,), stats.shape
    assert np.all(np.isfinite(stats)), stats
    # 退化输入（全常数）不许炸
    assert np.all(np.isfinite(extract_factor_stats(np.ones((10, 3)))))
    assert np.all(np.isfinite(extract_factor_stats(np.array([[1.0]]))))


def test_aurora_encoder_reproducible_and_fit():
    """同 seed 编码逐位一致；MSE 自编码器训练后 loss 下降。"""
    from utils.gp.v53.aurora import FactorEncoder
    e1, e2 = FactorEncoder(seed=7), FactorEncoder(seed=7)
    stats = np.random.RandomState(1).randn(20, 8)
    np.testing.assert_array_equal(e1.encode(stats), e2.encode(stats))
    before = float(np.mean((e1.decode(e1.encode(stats)) - stats) ** 2))
    e1.fit_stats(stats, steps=30, lr=0.01)
    after = float(np.mean((e1.decode(e1.encode(stats)) - stats) ** 2))
    assert after < before, (before, after)


def test_aurora_registry_wrap_fills_stats():
    """BehaviorRegistry.wrap 后的 evaluator：评估即登记，键 = canonical_key。"""
    from utils.gp.v53.aurora import BehaviorRegistry
    from utils.search.keys import canonical_key
    reg = BehaviorRegistry()
    ev = reg.wrap(_evaluator)
    tree = parse_expression('ts_mean(CLOSE, 10)')
    panel = ev(tree)
    assert panel is not None
    stats = reg.get(canonical_key(tree))
    assert stats is not None and stats.shape == (8,)


def test_aurora_archive_capacity_dns_and_extinction():
    """archive 容量闸 + DNS 局部竞争 + 灭绝保留 best。"""
    from utils.gp.v53.aurora import AuroraArchive, AuroraConfig
    ac = AuroraConfig(archive_size=10, dns_k_neighbors=3, sig_quota=2,
                      extinction_retention=0.3)
    arch = AuroraArchive(ac, rng=np.random.default_rng(0))
    for i in range(30):
        ind = Individual(
            tree=parse_expression('ts_mean(CLOSE, %d)' % (i + 2)),
            fitness=float(i))
        arch.try_add(ind, stats=np.full(8, float(i) * 0.01),
                     phi=np.array([float(i) * 0.01, 0.0]))
    assert len(arch) <= 10, len(arch)
    assert arch.get_best().fitness >= 20.0
    n_before = len(arch)
    arch.extinction()
    assert 2 <= len(arch) <= max(2, int(n_before * 0.3)) + 1, len(arch)
    # 灭绝后 best 必在
    best_fit = arch.get_best().fitness
    assert best_fit == max(e.individual.fitness for e in arch.entries())


def test_aurora_archive_rejects_missing_phi():
    """无 phi 的条目必须被拒（DNS 无从计算距离）——静默收进会污染邻域。"""
    from utils.gp.v53.aurora import AuroraArchive, AuroraConfig
    arch = AuroraArchive(AuroraConfig(archive_size=5),
                         rng=np.random.default_rng(0))
    ind = Individual(tree=parse_expression('ts_mean(CLOSE, 5)'), fitness=1.0)
    assert arch.try_add(ind, stats=np.zeros(8), phi=None) is False
    assert len(arch) == 0


def test_aurora_pm_is_population_strategy():
    from utils.gp.v53.aurora import AuroraPopulationManager, BehaviorRegistry
    pm = AuroraPopulationManager(
        tree_config=_cfg(11), rng=np.random.default_rng(11),
        evaluator=_evaluator, fitness=_Fitness(), quick_filter=None,
        behavior=BehaviorRegistry())
    assert isinstance(pm, PopulationStrategy)


def _aurora_engine(seed, **ackw):
    """小预算 AURORA 引擎（合成数据自包含）。"""
    from utils.gp.v53.aurora import (AuroraConfig, AuroraPopulationManager,
                                     BehaviorRegistry)
    reg = BehaviorRegistry()
    ac = AuroraConfig(archive_size=24, children_per_gen=8,
                      encoder_update_every=1, extinction_period=2, **ackw)
    tc = _cfg(seed)
    pm = AuroraPopulationManager(
        tree_config=tc, rng=np.random.default_rng(seed),
        evaluator=reg.wrap(_evaluator), fitness=_Fitness(), quick_filter=None,
        behavior=reg, aurora_config=ac, max_depth=3)
    return GPEngineV53(
        evaluator=reg.wrap(_evaluator), fitness=_Fitness(),
        tree_config=tc, population_manager=pm,
        evo_config=EvolutionConfig(population_size=16, generations=3,
                                   max_depth=3, motif_enabled=False),
        random_seed=seed, metric='regression')


def test_aurora_engine_end_to_end():
    """端到端：v53 + AuroraPM 跑通；best 非空；archive 不超容量。"""
    engine = _aurora_engine(5)
    engine.run(verbose=False)
    assert engine.best() is not None
    assert engine.best().fitness > -900
    assert len(engine.population.archive) <= 24


def test_aurora_same_seed_reproducible():
    """断代口径：v53+AURORA 自身同 seed 逐位复现（最优表达式 + fitness）。"""
    e1, e2 = _aurora_engine(9), _aurora_engine(9)
    e1.run(verbose=False)
    e2.run(verbose=False)
    assert e1.best().expression_str == e2.best().expression_str
    assert e1.best().fitness == e2.best().fitness


def test_aurora_next_generation_gen_idempotent():
    """同 gen 重复调用 next_generation（岛屿循环场景）必须是幂等空操作。"""
    engine = _aurora_engine(13)
    pm = engine.population
    engine.run(verbose=False)
    pop = [e.individual for e in pm.archive.entries()]
    n_eval = pm.evaluation_count
    out1 = pm.next_generation(pop, engine.evo_config, engine.selection,
                              engine.crossover, engine.mutation, gen=999)
    n_after_first = pm.evaluation_count
    out2 = pm.next_generation(pop, engine.evo_config, engine.selection,
                              engine.crossover, engine.mutation, gen=999)
    assert n_after_first > n_eval, '首次调用必须真实进化'
    assert pm.evaluation_count == n_after_first, '同 gen 二次调用不得再评估'
    assert len(out1) == len(out2)


def test_aurora_fill_caps_at_archive_size():
    """初始化填充数 = min(target_size, archive_size)，不为超容候选浪费评估。"""
    from utils.gp.v53.aurora import (AuroraConfig, AuroraPopulationManager,
                                     BehaviorRegistry)
    reg = BehaviorRegistry()
    pm = AuroraPopulationManager(
        tree_config=_cfg(17), rng=np.random.default_rng(17),
        evaluator=reg.wrap(_evaluator), fitness=_Fitness(), quick_filter=None,
        behavior=reg, aurora_config=AuroraConfig(archive_size=10), max_depth=3)
    pm.fill_population(target_size=50)
    assert pm.evaluation_count == 10, pm.evaluation_count
    # 容量上限不破（评估无效的个体会被 DNS 拒收，故是 ≤ 而非 ==）
    assert 0 < len(pm.archive) <= 10, len(pm.archive)


def test_aurora_last_gen_resets_on_refill():
    """同一 PM 二次 run()：fill_population 必须重置 _last_gen，否则首轮 gen=0 被跳过。"""
    engine = _aurora_engine(21)
    engine.evo_config.generations = 1     # 只跑 1 代 ⇒ _last_gen 停在 0
    pm = engine.population
    engine.run(verbose=False)
    pm.fill_population(target_size=16)
    n_eval = pm.evaluation_count
    pm.next_generation([], engine.evo_config, engine.selection,
                       engine.crossover, engine.mutation, gen=0)
    assert pm.evaluation_count > n_eval, '重填充后 gen=0 不得被幂等守卫误跳'


def test_tree_config_var_weights_closure():
    """GP 变量闭集：var_weights 只取键、权重留 tree_gen；variables 参与解析裁剪。

    [新增] 2026-10-22 v3.5：TreeGenConfig 收编 `SampleSpace.from_scope` 后，
    生效变量集仍须满足「var_allowlist 优先 → scope.variables → var_weights 键」；
    且变量闭集必须在 resolve 前进入 ScopeSpec（default 89 → CLOSE 82）。
    [更新] 2026-10-29：默认池 87 → 89（新增 `ts_valid_count` / `is_missing`，
      两个都是单数据位原语 ⇒ CLOSE 闭集 80 → 82）。
    """
    from utils.gp.v53.config import GP_VARIABLES, TreeGenConfig
    cfg = TreeGenConfig()
    assert cfg.allowed_variables == set(GP_VARIABLES)
    assert len(cfg.flat_pool) == 89, len(cfg.flat_pool)

    cfg2 = TreeGenConfig(var_weights={'CLOSE': 1.0})
    assert cfg2.allowed_variables == {'CLOSE'}
    assert len(cfg2.flat_pool) == 82, len(cfg2.flat_pool)

    cfg3 = TreeGenConfig(weights={'trend': 30},
                         var_allowlist={'CLOSE', 'HIGH', 'LOW'})
    assert cfg3.allowed_variables == {'CLOSE', 'HIGH', 'LOW'}
    assert len(cfg3.flat_pool) == 13, len(cfg3.flat_pool)


def test_tree_config_empty_scope_variables_falls_back():
    """ScopeSpec.variables 为空 PrimitiveScope 时，var_weights 闭集必须生效。

    [修复] 2026-10-22 v3.7：PrimitiveScope 是普通 dataclass，空对象也 truthy；
    原 `if scope_vars:` 会把它误判为"scope 已声明变量"，导致 facts.variables
    变成 None（验证闸放宽）、函数池保留需要 HIGH/LOW 的函数。
    """
    import dataclasses
    from utils.search.scope import PrimitiveScope, weights_to_scope_spec
    from utils.search.scope_adapter import v4_sources
    from utils.gp.v53.config import TreeGenConfig

    spec = dataclasses.replace(
        weights_to_scope_spec({'trend': 30}, sources=v4_sources()),
        variables=PrimitiveScope())
    cfg = TreeGenConfig(scope=spec, var_weights={'CLOSE': 1.0})
    assert cfg.facts.variables == frozenset({'CLOSE'}), cfg.facts.variables
    assert len(cfg.flat_pool) == 12, len(cfg.flat_pool)


# ============================================================
# I. 确定性缺陷：负分惩罚与合法零分（2026-11-16）
# ============================================================


def test_parsimony_positive_bitwise_and_negative_monotonic():
    """正分保留原乘法；负分复杂度越高得分越低，不再奖励复杂树。"""
    class FixedFitness:
        def __init__(self, score):
            self.score = score

        def compute(self, factor_values):
            return self.score

    evaluator = lambda tree: np.array([0.0, 1.0, 2.0, 3.0])
    tree = parse_expression('ts_mean(CLOSE, 20)')
    rate = 0.01

    positive = Individual(tree=tree, node_count=10)
    positive_score = 2.0
    positive_penalty = rate * positive.node_count
    expected_positive = float(positive_score * (1.0 - positive_penalty))
    actual_positive = evaluate_individual(
        evaluator, FixedFitness(positive_score), positive, rate)
    assert actual_positive == expected_positive, (actual_positive, expected_positive)

    shallow = Individual(tree=tree, node_count=5)
    deep = Individual(tree=tree, node_count=20)
    negative_shallow = evaluate_individual(
        evaluator, FixedFitness(-2.0), shallow, rate)
    negative_deep = evaluate_individual(
        evaluator, FixedFitness(-2.0), deep, rate)
    assert negative_shallow == float(-2.0 * (1.0 + 0.05))
    assert negative_deep == float(-2.0 * (1.0 + 0.20))
    assert negative_deep < negative_shallow < -2.0

    zero = evaluate_individual(
        evaluator, FixedFitness(0.0), deep, rate)
    assert zero == 0.0


def test_zero_fitness_survives_tracker_and_fitness_array():
    """0 是合法分数：必须排在负分之前，且不能被后续负分替换。"""
    zero = Individual.from_expr('ts_mean(CLOSE, 5)')
    negative = Individual.from_expr('ts_std(CLOSE, 5)')
    unevaluated = Individual.from_expr('ts_rank(CLOSE, 5)')
    zero.fitness, negative.fitness, unevaluated.fitness = 0.0, -0.1, None
    np.testing.assert_array_equal(
        PopulationManager._fitness_array([zero, negative, unevaluated]),
        np.array([0.0, -0.1, -999.0]))

    tracker = BestTracker(max_pool_size=10)
    tracker.update([zero, negative])
    assert tracker.best_fitness == 0.0
    assert [ind.fitness for ind in tracker.top(2)] == [0.0, -0.1]

    # 同签名更差候选也不得覆盖合法零分代表。
    worse_same = Individual.from_expr('ts_mean(CLOSE, 5)')
    worse_same.fitness = -0.2
    tracker.update([worse_same])
    representative = next(ind for ind in tracker.best_pool
                          if ind.signature == zero.signature)
    assert representative.fitness == 0.0
    assert tracker.best_fitness == 0.0

    # 可选 diversity 去重路径同样只允许更优候选替换。
    class ZeroDistance:
        def distance(self, a, b):
            return 0.0

    diverse = BestTracker(diversity=ZeroDistance())
    diverse.update([zero, negative])
    assert len(diverse.best_pool) == 1
    assert diverse.best_pool[0].fitness == 0.0
    assert diverse.best_fitness == 0.0


def test_zero_fitness_is_elite_and_migrates_above_negative():
    """种群精英与岛屿迁移均按 0 > 负分处理；None 才是失败哨兵。"""
    zero = Individual.from_expr('ts_mean(CLOSE, 5)')
    negative = Individual.from_expr('ts_std(CLOSE, 5)')
    zero.fitness, negative.fitness = 0.0, -1.0

    class SelectBest:
        name = 'select-best'

        def select(self, population, fitnesses, rng):
            idx = int(np.argmax(fitnesses))
            return idx, population[idx]

    class CloneMutation:
        name = 'clone'

        def mutate(self, individual, config, rng, gen):
            return Individual(tree=individual.tree)

    manager = PopulationManager(
        tree_config=_cfg(31), rng=np.random.default_rng(31),
        evaluator=lambda tree: np.array([0.0, 1.0]),
        fitness=None, quick_filter=None, max_depth=3)
    # 隔离本用例：只验父代精英排序，子代与随机注入不进入真实评估。
    manager._constraint_check = lambda individual: False
    config = EvolutionConfig(population_size=2, crossover_prob=0.0,
                             mutation_prob=1.0)
    next_pop = manager.next_generation(
        [zero, negative], config, SelectBest(), None, CloneMutation(),
        elite_ratio=0.5, random_inject_ratio=0.0, target_size=2)
    assert next_pop[0].fitness == 0.0
    assert next_pop[0].expression_str == zero.expression_str

    other_zero = Individual.from_expr('ts_rank(CLOSE, 5)')
    other_negative = Individual.from_expr('ts_delta(CLOSE, 5)')
    other_zero.fitness, other_negative.fitness = 0.0, -2.0
    islands = [[zero, negative], [other_zero, other_negative]]
    migrated = IslandManager(
        num_islands=2, migrate_every=1, migrate_count=1,
        rng=np.random.default_rng(3)).migrate(1, islands)
    assert all(ind.fitness == 0.0 for island in migrated for ind in island), [
        [ind.fitness for ind in island] for island in migrated]


def test_aurora_negative_replacement_requires_real_improvement():
    """同签名超额时：更差候选拒绝，改善不足 5% 拒绝，足够改善才替换。"""
    from utils.gp.v53.aurora import AuroraArchive, AuroraConfig

    def replace_result(worst, candidate):
        archive = AuroraArchive(
            AuroraConfig(archive_size=1, dns_k_neighbors=1, sig_quota=1,
                         mix_alpha_schedule=(1.0,)),
            rng=np.random.default_rng(0))
        incumbent = Individual.from_expr('ts_mean(CLOSE, 5)')
        incumbent.fitness = worst
        assert archive.try_add(incumbent, stats=np.zeros(8), phi=np.zeros(2))
        challenger = Individual.from_expr('ts_mean(CLOSE, 5)')
        challenger.fitness = candidate
        accepted = archive.try_add(
            challenger, stats=np.zeros(8), phi=np.zeros(2))
        return accepted, archive.get_best().fitness

    cases = [
        (-0.50, -0.52, False),   # 原 w*1.05 会错误放行更差候选
        (-0.50, -0.49, False),   # 改善 2%，不足 5%
        (-0.50, -0.40, True),
        (0.50, 0.52, False),     # 正分原阈值 0.525 不变
        (0.50, 0.60, True),
    ]
    for worst, candidate, expected_accepted in cases:
        accepted, best = replace_result(worst, candidate)
        assert accepted is expected_accepted, (worst, candidate, accepted)
        assert best == (candidate if expected_accepted else worst), (best, worst)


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
