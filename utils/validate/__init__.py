# -*- coding: utf-8 -*-
"""
ft2/utils/validate — 检验严谨性模块
================================================================================

**定位**：把"搜索结果是否可信"的检验标准化，避免每次手写导致结论不稳定。

**与 utils/ic 的分工**
    utils/ic     —— IC 类检验的**口径**统一（IC/ICIR/衰减/分年度）
    utils/validate —— 检验的**严谨性**（样本量/多重比较/安慰剂/自相关）
    两者独立、可叠加：先用 utils/ic 统一口径，再用本模块查严谨性。

**为什么需要独立模块**（来自 team_test1 的实证）
    01-d 曾给出"缩量上涨更强，t = −2.07 ~ −2.9、三窗口同号、8/9 年为负"
    —— 看起来非常稳定的结论。实际是假象，来自三处纯通用的问题：
      ① 条件掩码把截面砍半 → 每层只剩 1 个行业（层均值 = 单标的噪声）
      ② 6~15 次检验未做多重比较校正
      ③ |t|>2 阈值偏松（本流程实测假阳性率 6~8%，名义 5%）
    这三样与"量价关系"毫无关系 —— 任何分层检验都会遇到，
    故应固化进框架，而不是散落在各探索脚本里。

**铁律**
    ❌ 本模块禁止出现在 GP/MCTS 的适应度路径上。
       判据一旦进入目标函数，搜索器会学会讨好它 ——
       "看起来稳健"会被搜出来替代"真稳健"。
       已有证据：Granger 作 GP 门禁与样本外 SR 稳健负相关。

**快速上手**

    from utils.validate import (check_sample_adequacy,
                                check_multiple_comparison,
                                check_placebo_threshold, Report)

    rep = Report('方案X 候选检验', context={'panel': '31 SW L1'})

    # ① 样本量（含掩码削减与层样本下限）
    rep.add(check_sample_adequacy(factor, mask=cond_mask, layers=5,
                                  name='factor_A'), name='sample')

    # ② 安慰剂校准（先拿到阈值，再判显著性）
    pl = check_placebo_threshold(returns_next, mask=cond_mask, layers=5)
    rep.add(pl, name='placebo')
    t_crit = calibrated_threshold(pl)          # 用校准值，不用 1.96

    # ③ 多重比较（把所有看过的 t 统计量一次交进来）
    rep.add(check_multiple_comparison(t_list, labels=names), name='multcomp')

    rep.finalize(t_crit_used=t_crit, t_crit_source='placebo 95% 分位')
    rep.print()
    rep.to_json('output/validate_report.json')
"""

from utils.validate.statistics import (
    newey_west_se,
    tstat_with_nw,
    check_sample_adequacy,
    check_multiple_comparison,
    check_placebo_threshold,
    check_autocorrelation,
    calibrated_threshold,
    MIN_PER_LAYER_DEFAULT,
    PLACEBO_N_DEFAULT,
)
from utils.validate.report import Report, CheckResult, to_check_result

__all__ = [
    # 检查项
    'check_sample_adequacy',
    'check_multiple_comparison',
    'check_placebo_threshold',
    'check_autocorrelation',
    # 工具
    'newey_west_se',
    'tstat_with_nw',
    'calibrated_threshold',
    # 报告
    'Report',
    'CheckResult',
    'to_check_result',
    # 常量
    'MIN_PER_LAYER_DEFAULT',
    'PLACEBO_N_DEFAULT',
]
