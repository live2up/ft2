# -*- coding: utf-8 -*-
"""utils/search/experiment.py — 实验配置声明层（声明式引擎装配）
=============================================================================
[新增] 2026-09-02 用户要求：论文方法注入函数多了后，改一行构造代码切换
  容易出错，需要一个"声明式配置"——用一个字典描述实验配置，工厂方法
  自动装配引擎和全部策略组件。

设计原则:
  - 不引入新契约——消费现有契约1-6 + 各引擎的 DI 口
  - 注册表模式：策略名 → 构造函数，延迟 import 保证不触发引擎
  - 配置可序列化（JSON），跨实验可复现
  - 未知策略名报清晰错误（列出可用名）
  - 不替代手动构造——高级需求（自定义参数/自定义类）仍直接 new

用法:
  from utils.search.experiment import build_experiment, ExperimentConfig

  config = {
      'engine': 'gp_v53',
      'evaluator': {'type': 'factor_v61', 'data_split': 'train'},
      'fitness': {'type': 'cpcv', 'n_splits': 5, 'purge': 5, 'std_weight': 0.5},
      'selection': {'type': 'tournament', 'tournament_size': 7},
      'seeds': ['CLOSE'],
      'budget': 3000,           # 总评估预算
      'random_seed': 42,
      'metric': 'cpcv5_sharpe',
  }
  engine = build_experiment(config, data_panel, returns)
  engine.run()
  report = engine.to_search_report(config['metric'])

  # 换 fitness 只改一行
  config['fitness']['type'] = 'single'     # 单段基线
  engine2 = build_experiment(config, data_panel, returns)

  # 换 selection 只改一行
  config['selection']['type'] = 'lexicase'  # ε-Lexicase
  engine3 = build_experiment(config, data_panel, returns)
"""
import json
from typing import Any, Dict, List, Optional, Callable
from dataclasses import dataclass, field


# ============================================================
# 注册表 — 策略名 → 构造函数（延迟 import）
# ============================================================

_REGISTRY: Dict[str, Dict[str, Callable]] = {
    'fitness': {},
    'selection': {},
    'evaluator': {},
    'mutation': {},
    'crossover': {},
    'cache': {},
}


def register_strategy(category: str, name: str):
    """装饰器：注册一个策略构造函数。

    用法:
        @register_strategy('fitness', 'my_cool_fitness')
        def _make_my_fitness(cfg, ctx):
            return MyCoolFitness(**cfg)
    """
    def decorator(fn: Callable):
        _REGISTRY[category][name] = fn
        return fn
    return decorator


def list_strategies(category: str) -> List[str]:
    """列出某类别下所有已注册策略名。"""
    return sorted(_REGISTRY.get(category, {}).keys())


def _get_builder(category: str, name: str) -> Callable:
    """从注册表取构造函数，不存在则报清晰错误。"""
    builders = _REGISTRY.get(category, {})
    if name not in builders:
        available = ', '.join(sorted(builders.keys())) or '(无已注册策略)'
        raise ValueError(
            f'未知 {category} 策略: "{name}"。可用: {available}')
    return builders[name]


# ============================================================
# ExperimentContext — 传递给每个策略构造函数的上下文
# ============================================================

@dataclass
class ExperimentContext:
    """策略构造函数的共享上下文（避免重复传 data/returns）。"""
    data_train: Dict[str, Any]        # 训练段数据字典 {变量名: ndarray(T,N)}
    data_full: Dict[str, Any]        # 全量数据（OOS 评估用）
    returns_train: Any               # 训练段收益（pd.DataFrame）
    returns_test: Any                # 测试段收益（pd.DataFrame）
    split_idx: int                   # 训练/测试切分点
    # 可选：用户传入的额外上下文
    extra: Dict[str, Any] = field(default_factory=dict)


# ============================================================
# 默认策略注册（延迟 import，不触发引擎）
# ============================================================

def _register_defaults():
    """注册内置默认策略。延迟 import 保证本模块 import 不触发引擎。"""

    # ── fitness ──

    @register_strategy('fitness', 'single')
    def _make_single_fitness(cfg: dict, ctx: ExperimentContext):
        """单段 Pipeline Sharpe（基线，与 bench_common BenchFitness 一致）。"""
        from utils.gp.cpcv import fast_sharpe_score

        class SingleFitness:
            name = 'single_sharpe'
            def __init__(self, returns, top_n=3, rebal_every=5):
                self.returns = returns
                self.top_n = top_n
                self.rebal_every = rebal_every
            def compute(self, panel):
                return fast_sharpe_score(panel, self.returns,
                                        self.top_n, self.rebal_every)
        return SingleFitness(ctx.returns_train,
                            top_n=cfg.get('top_n', 3),
                            rebal_every=cfg.get('rebal_every', 5))

    @register_strategy('fitness', 'cpcv')
    def _make_cpcv_fitness(cfg: dict, ctx: ExperimentContext):
        """CPCV OOS 聚合适应度（2608.23808）。"""
        from utils.gp.cpcv import CPCVFitness
        return CPCVFitness(
            ctx.returns_train,
            top_n=cfg.get('top_n', 3),
            n_splits=cfg.get('n_splits', 5),
            purge=cfg.get('purge', 5),
            std_weight=cfg.get('std_weight', 0.5))

    @register_strategy('fitness', 'cached_cpcv')
    def _make_cached_cpcv(cfg: dict, ctx: ExperimentContext):
        """CPCV + 面板缓存（推荐日常使用）。"""
        from utils.gp.cpcv import CPCVFitness, CachedFitness
        inner = CPCVFitness(
            ctx.returns_train,
            top_n=cfg.get('top_n', 3),
            n_splits=cfg.get('n_splits', 5),
            purge=cfg.get('purge', 5),
            std_weight=cfg.get('std_weight', 0.5))
        return CachedFitness(inner)

    # ── evaluator ──

    @register_strategy('evaluator', 'factor_v6')
    def _make_factor_v6_evaluator(cfg: dict, ctx: ExperimentContext):
        """factor.v6 make_evaluator（训练段数据闭包）。

        [口径] 2026-10-21：注册键 `factor_v6` **保留**（改名会破兼容），
        它指向 **ast v3 后端**的评估硬件（配 gp/v52b 维护栈）。
        主力栈（gp/v53 + mcts/v3，ast v4 原生）请用 `factor_v61` 策略。
        """
        from factor.v6 import make_evaluator
        return make_evaluator(ctx.data_train)

    @register_strategy('evaluator', 'factor_v61')
    def _make_factor_v61_evaluator(cfg: dict, ctx: ExperimentContext):
        """factor.v61 make_evaluator（训练段数据闭包）—— **ast v4 原生**。

        [新增] 2026-10-21：配 gp/v53 / mcts/v3 主力栈（两引擎 evaluator 口径一致：
        `tree: v4 IR Node → 面板`，故同一 evaluator 可喂两者）。
        `cfg['ranked']` 可选，默认 False（原始值面板）。
        """
        from factor.v61 import make_evaluator
        return make_evaluator(ctx.data_train, ranked=cfg.get('ranked', False))

    # ── selection ──
    # [删除] 2026-10-21：原 `tournament` / `lexicase` 两个注册项绑
    #   `utils.gp.v51.selection`（v51 已随 ast v2 退役）。gp_v53 的选择策略由
    #   `EvolutionConfig.lexicase` 布尔直接驱动，无需注册表注入。

    # ── cache ──

    @register_strategy('cache', 'cached')
    def _make_cached_fitness(cfg: dict, ctx: ExperimentContext):
        """通用面板缓存包装器。"""
        from utils.gp.cpcv import CachedFitness
        inner_cfg = cfg.get('inner', {'type': 'cpcv'})
        inner = _get_builder('fitness', inner_cfg['type'])(inner_cfg, ctx)
        return CachedFitness(inner)


# ============================================================
# 构建器 — 配置字典 → 可运行引擎
# ============================================================

# 引擎 / evaluator 的树形态（错配闸用；2026-10-21）
_ENGINE_TREE_KIND = {'gp_v53': 'v4-ir', 'mcts_v3': 'v4-ir'}
_EVALUATOR_TREE_KIND = {'factor_v61': 'v4-ir', 'factor_v6': 'py-ast'}


def build_experiment(config: Dict[str, Any],
                     data_train: Dict[str, Any],
                     returns_train: Any,
                     data_full: Optional[Dict[str, Any]] = None,
                     returns_full: Any = None,
                     split_idx: int = 0,
                     ) -> Any:
    """从声明式配置构建可运行引擎。

    Args:
        config: 实验配置字典（见模块 docstring 示例）。
        data_train: 训练段数据 {变量名: ndarray(T,N)}。
        returns_train: 训练段收益。
        data_full: 全量数据（OOS 用，None=data_train）。
        returns_full: 全量收益（OOS 用，None=returns_train）。
        split_idx: 训练/测试切分点。

    Returns:
        引擎实例（已注入全部策略，调 .run() 即可搜索）。
    """
    _register_defaults()  # 确保注册表有默认策略

    ctx = ExperimentContext(
        data_train=data_train,
        data_full=data_full or data_train,
        returns_train=returns_train,
        returns_test=(returns_full.iloc[split_idx:]
                      if returns_full is not None and split_idx > 0
                      else returns_train),
        split_idx=split_idx,
    )

    engine_type = config.get('engine', 'gp_v53')

    # ── 构造 fitness（可能套 cache）──
    fitness_cfg = config.get('fitness', {'type': 'cpcv'})
    if fitness_cfg.get('type') == 'cached':
        fitness = _get_builder('cache', 'cached')(fitness_cfg, ctx)
    else:
        fitness = _get_builder('fitness', fitness_cfg['type'])(fitness_cfg, ctx)

    # ── 构造 evaluator ──
    eval_cfg = config.get('evaluator', {'type': 'factor_v61'})
    evaluator = _get_builder('evaluator', eval_cfg['type'])(eval_cfg, ctx)

    # ── 通用参数 ──
    budget = config.get('budget', 3000)
    seed_exprs = config.get('seeds', ['CLOSE'])
    metric = config.get('metric', 'default')
    random_seed = config.get('random_seed', 42)

    # ── 引擎 × evaluator 树形态闸（防"构造成功、整代 -999"）──────────
    # [新增] 2026-10-21：v4 原生引擎只认 v4 IR，v3 后端 evaluator 只认 Python ast。
    #   错配时旧行为是构造成功、运行时全 -999（不可区分"形态错"与"搜索差"）。
    want = _ENGINE_TREE_KIND.get(engine_type)
    got = _EVALUATOR_TREE_KIND.get(eval_cfg['type'])
    if want and got and want != got:
        raise ValueError(
            f"引擎 '{engine_type}' 需要 {want} 树，evaluator "
            f"'{eval_cfg['type']}' 产 {got} 树 —— 组合不兼容。"
            f"（gp_v53 / mcts_v3 配 factor_v61）")

    if engine_type == 'gp_v53':
        return _build_gp_v53(config, ctx, evaluator, fitness,
                             seed_exprs, budget, metric, random_seed)
    elif engine_type == 'mcts_v3':
        return _build_mcts_v3(config, ctx, evaluator, fitness,
                              seed_exprs, budget, metric, random_seed)
    else:
        raise ValueError(
            f'未知引擎: "{engine_type}"。可用: gp_v53, mcts_v3')


def _build_gp_v53(config, ctx, evaluator, fitness,
                  seeds, budget, metric, random_seed):
    """装配 GP v53 引擎（ast v4 原生主力）。

    [新增] 2026-10-21：替代 gp_v51 分支（v51 随 ast v2 退役）。
    与 v51 的差异：
      · 树 / 手术 / 签名全部 v4 IR（evaluator 必须是 factor_v61）；
      · 范围声明走 `TreeGenConfig(weights=…)` / `scope=ScopeSpec`；
      · 选择策略由 `EvolutionConfig.lexicase` 布尔驱动，不注入 v51 选择类。
    """
    from utils.gp.v53 import GPEngineV53, EvolutionConfig, TreeGenConfig
    from utils.search import SeedSpec

    pop = config.get('population_size', 200)
    evo_cfg = EvolutionConfig(
        population_size=pop,
        generations=max(1, budget // pop),
        max_depth=config.get('max_depth', 6),
        tournament_size=config.get('tournament_size', 7),
        elite_ratio=config.get('elite_ratio', 0.1),
        crossover_prob=config.get('crossover_prob', 0.5),
        mutation_prob=config.get('mutation_prob', 0.3),
        seed_ratio=config.get('seed_ratio', 0.1),
        random_inject_ratio=config.get('random_inject_ratio', 0.03),
        lexicase=config.get('selection', {}).get('type') == 'lexicase',
        num_islands=config.get('num_islands', 1),
        motif_enabled=config.get('motif_enabled', True),
        parsimony_penalty=config.get('parsimony_penalty', 0.001),
    )

    tree_kw = {}
    if config.get('scope_weights') is not None:
        tree_kw['weights'] = config['scope_weights']
    if config.get('scope') is not None:
        tree_kw['scope'] = config['scope']
    if config.get('var_allowlist') is not None:
        tree_kw['var_allowlist'] = set(config['var_allowlist'])
    if config.get('var_weights') is not None:
        tree_kw['var_weights'] = dict(config['var_weights'])
    tree_cfg = TreeGenConfig(**tree_kw)

    sel_cfg = config.get('selection')
    if sel_cfg and sel_cfg.get('type') not in ('tournament', 'lexicase'):
        raise ValueError(
            f"gp_v53 不支持自定义 selection 类型 '{sel_cfg['type']}'"
            f"（仅 tournament / lexicase；自定义选择请直接构造引擎）")

    return GPEngineV53(
        evaluator=evaluator,
        fitness=fitness,
        tree_config=tree_cfg,
        evo_config=evo_cfg,
        seeds=[SeedSpec(expression=s) for s in seeds],
        metric=metric,
        random_seed=random_seed,
    )


def _build_mcts_v3(config, ctx, evaluator, fitness,
                   seeds, budget, metric, random_seed):
    """[新增] 2026-10-08 装配 MCTS v3 引擎（ast v4 原生主力）。

    与 v2 时代的 MCTS 装配相比：ActionConfig 经 v3 顶层导出（v2 的
    "ActionConfig 不在包顶层" 坑在 v3 修复）；范围声明可直接用
    weights/契约7 链（config['scope_weights']），键形为 v4 canonical。
    """
    from utils.mcts.v3 import MCTSEngineV3, EngineConfig, ActionConfig
    from utils.search import SeedSpec

    scope_kw = {}
    if config.get('scope_weights') is not None:
        # 契约7 统一组语法（v3 采集档）：{'trend': 30, 'my_pack': (['rsi'], 15)}
        scope_kw['weights'] = config['scope_weights']
    if config.get('var_allowlist') is not None:
        scope_kw['var_allowlist'] = set(config['var_allowlist'])
    if scope_kw:
        ac = ActionConfig(
            param_windows=config.get('param_windows', [5, 10, 20, 60, 120]),
            param_thresholds=config.get('param_thresholds', [0.05, 0.1, 0.2]),
            **scope_kw)
    else:
        ac = ActionConfig(
            allowed_variables=config.get('allowed_variables',
                ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']),
            allowed_functions=config.get('allowed_functions',
                {'ts_roc', 'ts_rank', 'ts_std', 'ts_min', 'ts_max',
                 'ts_mean', 'ts_sum', 'ts_delta', 'ts_zscore',
                 'cs_rank', 'cs_zscore', 'abs', 'log', 'sign', 'sqrt'}),
            param_windows=config.get('param_windows', [5, 10, 20, 60, 120]),
            param_thresholds=config.get('param_thresholds', [0.05, 0.1, 0.2]),
        )
    n_branches = config.get('n_branches', 3)
    cfg = EngineConfig(
        n_iterations=max(1, budget // n_branches),
        n_branches=n_branches,
        max_depth=config.get('max_depth', 6),
        early_stop_rounds=config.get('early_stop_rounds', 0),
        best_pool_size=config.get('best_pool_size', 20),
        enable_diverse_pool=config.get('enable_diverse_pool', True),
        enable_similarity_discount=config.get('enable_similarity_discount', False),
        verbose=config.get('verbose', False),
        seed=random_seed,
    )
    return MCTSEngineV3(
        evaluator=evaluator,
        fitness=fitness,
        action_config=ac,
        config=cfg,
        seeds=[SeedSpec(expression=s) for s in seeds],
        metric=metric,
        random_seed=random_seed,
    )


# ============================================================
# 配置序列化（可存盘/复现）
# ============================================================

def save_config(config: Dict[str, Any], path: str):
    """把实验配置存为 JSON（可复现）。"""
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def load_config(path: str) -> Dict[str, Any]:
    """从 JSON 加载实验配置。"""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def diff_configs(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, str]:
    """对比两个配置的差异（实验对照用）。

    Returns:
        {key: 'a→b'} 差异表，只含不同的字段。
    """
    diffs = {}
    all_keys = set(a.keys()) | set(b.keys())
    for k in sorted(all_keys):
        va, vb = a.get(k), b.get(k)
        if va != vb:
            diffs[k] = f'{va} → {vb}'
    return diffs
