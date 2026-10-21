# -*- coding: utf-8 -*-
"""
ft2-factor 参考模板 — GP v53 接线（自包含，合成数据）
============================================================
来源: skill ft2-factor | 基于 factor.v61 评估硬件（AST v4 原生）+ utils/gp.v53 + utils.search

运行:
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python factor_search.py

py 只固化三类「结构固定」的内容:
    1. 合成数据夹具      make_panel
    2. 契约3 接口骨架    FitnessSkeleton —— 只含 compute 签名 + 三条 -999 纪律
    3. GP v53 接线       完整接线(A) / 最小接线+失败防御(B) / 回测衔接(C)

py 不固化「评分设计」: 目标函数是任务变量，每个探索必须重新决策
（IC / SR / 描述性 / 事件研究…设计空间见 SKILL.md §六）。
# [重构] 2026-09-23 移除 ICFitness / DescriptiveFitnessDemo 具体评分实现——
#   评分属任务方法论，归 SKILL.md §六文字描述；可复用目标函数的归宿是
#   factor 库（参照 IndustryFitness 的库内地位），勿堆进本模板。

MCTS v3 与 GP 架构对称（同遵契约3，差异仅 action_config），接线见 SKILL.md §四；
MCTS v3 同为 **ast v4 原生**（配 factor.v61 的 make_evaluator）；mcts v2 转维护（配 factor.v6 的 make_evaluator，勿用）。

铁律:
  1. evaluator 签名是 evaluator(tree)，data 由 make_evaluator 闭包 —— 不是 (data, tree)；
     v53 的 tree 是 **v4 IR Node**（v52b 才配 factor.v6 的 make_evaluator 收 v3 ast.Expression）
  2. v53 的 TreeGenConfig **在顶层**（from utils.gp.v53 import TreeGenConfig）；
     只有 v52b / v51 才需 from utils.gp.v5X.config 深层导入
  3. var_weights 是黑名单语义：未列出的变量一律禁用
  4. fitness 必须返回有限标量，NaN/常数面板会被判 -999（纪律详见 FitnessSkeleton）
  5. 搜到的因子要走 ft2-backtest 做 full 回测 + WF，全样本 SR 不可信
"""
import os
import sys

import numpy as np

sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from factor.v61 import make_evaluator, FactorExpression       # noqa: E402
from utils.gp.v53 import GPEngineV53, EvolutionConfig, TreeGenConfig   # noqa: E402 ★ 顶层全导出
from utils.search import SeedSpec                               # noqa: E402 契约1 种子接力


# ══════════════════════════════════════════════════════════════
# 合成面板数据（真实使用时替换为 d2_api / tushare）
# ══════════════════════════════════════════════════════════════
def make_panel(n_days=400, n_symbols=10, seed=42):
    """生成 OHLCV 面板字典 {列名: ndarray(T, N)}。"""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.02, (n_days, n_symbols)), axis=0))
    return {
        'CLOSE': close,
        'OPEN': close * (1 + rng.normal(0, 0.004, close.shape)),
        'HIGH': close * (1 + np.abs(rng.normal(0, 0.008, close.shape))),
        'LOW': close * (1 - np.abs(rng.normal(0, 0.008, close.shape))),
        'VOLUME': rng.integers(1e6, 5e6, close.shape).astype(float),
        'AMOUNT': rng.integers(1e8, 5e8, close.shape).astype(float),
    }


# ══════════════════════════════════════════════════════════════
# 契约3 第二段 — 最小骨架：只固化接口与纪律，评分每任务重写
# ══════════════════════════════════════════════════════════════
class FitnessSkeleton:
    """契约3 的 fitness 侧最小骨架 —— compute(面板) → float。

    ★ 这不是可用的目标函数：返回的只是占位统计量（平均截面离散度），
      作用是让搜索管线跑通。真实评分每任务重新设计（SKILL.md §六）；
      需要跨任务复用的目标函数应沉淀进 factor 库（参照 IndustryFitness）。

    三条纪律（违反的表象 = 全员 -999 / best() 为 None，静默失败不报错）:
      1. 有限标量 + 量纲中性 —— NaN/Inf 会被引擎判 -999；评分不消除量纲时
         GP 会收敛到 abs(AMOUNT) / exp(OPEN) 这类数值爆炸退化解（实测，
         fitness 高达 1e20）——先标准化再打分
      2. 退化早退 —— 常数面板 / 样本不足直接 -999，不要硬算
      3. 维度哨兵 —— 评分依赖的外部矩阵（未来收益/行为）行数必须与面板对齐：
         曾因把行为矩阵建成 (N,4) 按标的、掩码按天切 → IndexError 被引擎
         吞成 -999 → best() 返回 None 而非报错，排查了很久（防御见模板 B）
    """

    def __init__(self, expected_len=None):
        # 与契约3 同构：任务数据（未来收益/行为矩阵）在构造期闭包，compute 只收面板
        self.expected_len = expected_len

    def compute(self, panel):
        fv = np.asarray(panel, dtype=float)
        if fv.ndim == 1:
            fv = fv.reshape(-1, 1)
        fv = np.nan_to_num(fv, nan=0.0, posinf=0.0, neginf=0.0)   # 纪律1 前置消毒
        if np.nanstd(fv) < 1e-10:                                 # 纪律2 退化早退
            return -999.0
        if self.expected_len is not None and fv.shape[0] != self.expected_len:
            return -999.0                                         # 纪律3 维度哨兵
        # TODO(每任务重写): 占位评分 = 标准化后的日截面标准差均值，仅证明管线通。
        # 换真实目标时保留上面纪律不动，只改这一行（记住量纲中性，见纪律 1）。
        mu, sd = np.nanmean(fv), np.nanstd(fv)
        fv = (fv - mu) / (sd + 1e-12)
        return float(np.nanmean(np.nanstd(fv, axis=1)))


# ══════════════════════════════════════════════════════════════
# 模板 A — GP v53 完整接线（搜索空间声明 + 契约1 种子）
# ══════════════════════════════════════════════════════════════
def template_gp_search():
    data = make_panel()

    evaluator = make_evaluator(data)               # ★ data 在此闭包（v53 收 IR Node）
    fitness = FitnessSkeleton()                       # 占位评分，真实任务换成你的目标

    # 权重聚焦：★ 6 个变量全写（否则未列的被禁用），AMOUNT/VOLUME 偏置
    tree_config = TreeGenConfig(
        var_weights={'CLOSE': 1, 'OPEN': 1, 'HIGH': 1, 'LOW': 1, 'VOLUME': 2, 'AMOUNT': 2.5},
        weights={'ts_rank': 2, 'ts_roc': 2, 'ts_mean': 1, 'ts_std': 1, 'ts_zscore': 1,
                 'log': 1, 'sqrt': 1, 'abs': 1},
        mode='continuous',                            # 纯数值因子（非布尔信号）
    )
    evo = EvolutionConfig(population_size=60, generations=6, max_depth=4,
                          parsimony_penalty=0.001, random_inject_ratio=0.05)

    # ★ 种子接力（契约1）：seeds=List[SeedSpec]，不是 v5 的 seed_expressions=[str]
    seeds = [
        SeedSpec(expression='ts_roc(CLOSE, 20)', source='human'),
        SeedSpec(expression='ts_rank(AMOUNT, 10)', source='human'),
    ]

    engine = GPEngineV53(
        evaluator=evaluator,
        fitness=fitness,
        tree_config=tree_config,
        evo_config=evo,
        seeds=seeds,
        metric='dispersion_demo',                     # 契约2 评分标签: {评分名}_{关键参数}
        random_seed=42,
    )
    print('[模板A GP 完整接线]', engine.summary())
    engine.run(verbose=True)

    best = engine.best()
    print(f'\n[A] 冠军: {best.expression_str}')
    print(f'     fitness={best.fitness:.4f}  depth={best.depth}  nodes={best.node_count}')
    print('\n--- Top5 ---')
    for i, ind in enumerate(engine.top(5), 1):
        print(f'{i}. {ind.fitness:+.4f}  d{ind.depth}  {ind.expression_str}')
    return engine


# ══════════════════════════════════════════════════════════════
# 模板 B — 最小接线 + best() 为 None 的防御排查
# ══════════════════════════════════════════════════════════════
def template_gp_min():
    data = make_panel(n_days=400, n_symbols=10, seed=7)
    evaluator = make_evaluator(data)
    # 维度哨兵用法演示：实际任务中传未来收益/行为矩阵的行数（构造期闭包）
    fitness = FitnessSkeleton(expected_len=data['CLOSE'].shape[0])

    tree_config = TreeGenConfig(
        var_weights={'CLOSE': 1, 'OPEN': 1, 'HIGH': 1, 'LOW': 1, 'VOLUME': 2, 'AMOUNT': 2},
        mode='continuous',
    )
    evo = EvolutionConfig(population_size=50, generations=5, max_depth=4)

    engine = GPEngineV53(evaluator=evaluator, fitness=fitness,
                         tree_config=tree_config, evo_config=evo,
                         metric='dispersion_demo', random_seed=42)
    engine.run(verbose=False)
    best = engine.best()
    if best is None:
        # ★ fitness 内部异常被引擎静默吞成 -999（evaluator.py try/except），
        #   症状是 best() 返回 None 而不是报错。换自定义评分后若触发本分支:
        #   在引擎外对种群个体手动跑两段式，让真实异常暴露。
        probe = engine._pop[0]                      # 私有字段，仅调试用
        panel = evaluator(probe.tree)               # 半段1: 表达式 → 面板
        score = fitness.compute(panel)              # 半段2: 真实异常在此抛出
        raise RuntimeError(f'全员 -999: 手动复现 compute={score!r}，'
                           f'检查 fitness 维度/异常（见 FitnessSkeleton docstring 三条纪律）')
    print(f'\n[B] 最小接线冠军: {best.expression_str}  fitness={best.fitness:.4f}')
    return engine


# ══════════════════════════════════════════════════════════════
# 模板 C — 冠军表达式 → 回测验证（衔接 ft2-backtest）
# ══════════════════════════════════════════════════════════════
def template_c_verify(expr_str, data=None):
    """搜到冠军后，必须走 full 回测 + WF，不能用搜索 fitness 当结论。

    注：这里用 factor.v61 的 `FactorExpression`（AST v4 表达式路径）求值 —— 冠军是**字符串**，
    表面语法两代通用；若要直接用 v4 IR 求值，见 `utils/ast/v4` 的 `parse_expression` + `eval_panel`。
    """
    data = data or make_panel()
    fv = FactorExpression(expr_str).evaluate(data)
    print(f'[C] 表达式 {expr_str}')
    print(f'    面板 shape={np.asarray(fv).shape}  '
          f'std={np.nanstd(fv):.6f}  有限值占比={np.isfinite(fv).mean():.1%}')
    print('    下一步: panel → FacEngine.backtest(..., mode="full") → WF 分段验证')
    print('    详见 skill ft2-backtest')
    return fv


if __name__ == '__main__':
    print('=' * 64)
    eng_a = template_gp_search()
    print('=' * 64)
    template_gp_min()
    print('=' * 64)
    template_c_verify(eng_a.best().expression_str)
    print('=' * 64)
