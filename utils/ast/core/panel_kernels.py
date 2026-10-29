# -*- coding: utf-8 -*-
"""
utils/ast/core/panel_kernels.py — 面板 VM 的执行类分派表（版本中立资产）
=============================================================================
[新增] 2026-10-10（《面板原生求值方案》P0，用户拍板"现在立项"）。

**用途**：v4 面板 VM（compile 阶段 2，E-c）按本表决定每个原语的执行路径：
  · E0  逐元素：numpy 逐元素语义，(T,N) 面板直通（含纯移位 ts_delta/delay/roc）；
  · E1  薄包装 @njit 内核：VM 分发器按 fn_id 直调 1D 内核（列块内逐列）；
  · E1b 内核 + 包装层有 numpy 前置/后置逻辑（ema/wilder 的 pairwise 种子、
        hv 的 np.diff 预处理、amt_ratio 等组合）：需逐个写 njit 驱动后进 VM；
  · E2  talib / 外部依赖 / 纯 Python：进不了 numba，子树整块走 colwise 预计算
        （`_hoist` 机制推广）；
  · cs  截面函数：已是 2D 内核 + 编译期提升，不经 VM。

**完备性闸**：`v4/regression_test.py::test_panel_exec_class_complete` 断言
每个已注册非宏原语恰好分派一次——**新增原语未分类 ⇒ 测试红**（防 drift）。
未分类名字的兜底语义 = E2（保守回落 colwise，数值不变、只是慢），由
`v4/panel_vm.py` 的适配判定执行。

**为什么表在 core 而不在 declarations.py**：declarations 的 dict 条目被
v2/v3/v4 三代装载器消费，加键有过载风险；独立表 + 完备性测试 = 零侵入
防 drift。执行类是**实现事实**（这个原语的函数体长什么样），不是声明语义，
故不属 DSL 声明三层（kind/pool/weights）的任何一层。
"""

#: 合法执行类（五类；顺序即偏好序）
VM_CLASSES = ('E0', 'E1', 'E1b', 'E2', 'cs')

#: DSL 名 → 执行类（2026-10-10 逐个人工核对 functions.py 实现形态）
EXEC_CLASS = {
    # ── E0 逐元素（18 数学 + 3 移位 + 1 组合）──
    'abs': 'E0', 'log': 'E0', 'sqrt': 'E0', 'sign': 'E0', 'exp': 'E0',
    'tanh': 'E0', 'sigmoid': 'E0', 'relu': 'E0', 'neg': 'E0', 'gauss': 'E0',
    'p4': 'E0', 'softsign': 'E0', 'square_sigmoid': 'E0', 'signed_power': 'E0',
    'max': 'E0', 'min': 'E0', 'sin': 'E0', 'cos': 'E0',
    'ts_delta': 'E0', 'ts_delay': 'E0', 'ts_roc': 'E0',
    'logret': 'E0',                      # safe_log(x / ts_delay(x,1))，E0 组合
    # ── E1 薄包装 @njit 内核（37）──
    'ts_mean': 'E1', 'ts_std': 'E1', 'ts_sum': 'E1', 'ts_max': 'E1',
    'ts_min': 'E1', 'ts_median': 'E1', 'ts_rank': 'E1', 'ts_zscore': 'E1',
    'ts_scale': 'E1', 'ts_quantile': 'E1', 'ts_decay_linear': 'E1',
    'ts_product': 'E1', 'ts_step': 'E1', 'ts_hump': 'E1',
    'ts_autocorr': 'E1', 'ts_av_diff': 'E1', 'ts_argmax': 'E1',
    'ts_argmin': 'E1', 'ts_skew': 'E1', 'ts_kurt': 'E1',
    'ts_corr': 'E1', 'ts_cov': 'E1',
    'ts_resid': 'E1', 'ts_slope': 'E1', 'ts_rsq': 'E1', 'ts_intercept': 'E1',
    'ts_predict': 'E1',
    'reg_slope': 'E1', 'reg_intercept': 'E1', 'reg_resid': 'E1',
    'reg_predict': 'E1', 'reg_rsq': 'E1',
    'expanding_mean': 'E1', 'expanding_median': 'E1', 'expanding_std': 'E1',
    'expanding_percentile': 'E1',
    'persist': 'E1',
    # ── E1b 内核 + 包装前置/后置逻辑（6；逐位复刻驱动见 P2）──
    'ema': 'E1b', 'wilder_smooth': 'E1b', 'hv': 'E1b',
    'amt_ratio': 'E1b', 'vol_ratio': 'E1b', 'atr_sma': 'E1b',
    # ── E2 talib / 外部 / 纯 Python（17；提升预计算，不进 VM）──
    'rsi': 'E2', 'atr': 'E2', 'natr': 'E2', 'adx': 'E2', 'cci': 'E2',
    'macd': 'E2', 'trima': 'E2', 'tsf': 'E2', 'kama': 'E2', 'wma': 'E2',
    'dema': 'E2', 'linearreg': 'E2', 'stddev': 'E2', 'var': 'E2',
    'bb_width': 'E2',
    'ts_ar_resid': 'E2',                 # 纯 Python lstsq 逐窗循环
    'granger_f': 'E2',                   # diagnostic + scipy 惰性导入
    # [新增] 2026-10-14 第一梯队结构量（pacf / variance_ratio / hurst）：
    #   纯 numba 内核、理论上可进 VM，但按"**诊断类一律 E2**"的现状统一登记，
    #   与 granger_f 同段 —— 理由: ① 诊断原语以人工/分析层调用为主，不需要
    #   VM 提速；② 进 VM 需在 _E1_KERNELS 分发器补入口并逐位对拍，收益为负
    #   （面板场景逐列即可，单标的 N=1 无差别）。漏登记会让
    #   test_panel_exec_class_complete 完备性守卫变红。
    'pacf': 'E2', 'variance_ratio': 'E2', 'hurst': 'E2',
    # [新增] 2026-10-14 第二梯队信息论依赖量（mutual_info / transfer_entropy）：
    #   同为诊断类 ⇒ 同段登记 E2（理由同上一条；两者的秩分箱需逐窗 O(d log d)
    #   排序，本就不适合 VM 的列块批处理形态）。
    'mutual_info': 'E2', 'transfer_entropy': 'E2',
    # [新增] 2026-10-29 缺失信息原语（ast修复建议.md §A.4）：登记 **E2** = 不进
    #   面板 VM、子树走 colwise 回落（数值与 E0/E1 等价，只是慢）。
    #   为何不登记 E0/E1：E0 需在 `v4/panel_vm.py` 的 `_E0_UNARY` 名单登记、
    #   E1 需在下方 `E1_FN` 分发器加分支（本次改动范围不含 panel_vm 计算逻辑）；
    #   E2 是保守默认，数值逐位一致，仅速度差异 —— 与本表文件头"未分类名字的
    #   兜底语义 = E2"同源。后续若要提速，按 E1 流程补分发码并跑 J 组对拍即可。
    'ts_valid_count': 'E2', 'is_missing': 'E2',
    # ── cs 截面（6；2D 内核 + hoist，不经 VM）──
    'cs_rank': 'cs', 'cs_zscore': 'cs', 'cs_scale': 'cs',
    'cs_winsorize': 'cs', 'cs_quantile': 'cs', 'cs_normalize': 'cs',
}


def exec_class(name: str) -> str:
    """查执行类；未登记名字保守报 'E2'（回落 colwise——安全兜底，数值不变）。"""
    return EXEC_CLASS.get(name, 'E2')


# ============================================================
# E1 分发器（面板 VM 的 numba 侧；全库只编译一次）
# ============================================================
# [新增] 2026-10-10 P1（《面板原生求值方案》§五）。逐位一致的构造性来源 =
# 每条指令调用与 colwise **完全相同的 1D 内核**；E0/算子不进 numba（在
# v4/panel_vm.py 的 Python 驱动里跑 2D numpy，同一 ufunc ⇒ 构造性逐位一致）。
# 缓冲布局 (n_slots, B, T)：每"列"是连续 1D。reg_*/ts 回归族的 rettype
# 在分支内写死（与包装层 reg_slope→0 / reg_resid→2 … 逐字同）。
# persist 的 n<1 历史分支（P2-5）不进 VM：构建期闸要求 n>=1，否则回落。

from numba import njit, prange  # noqa: E402
import numpy as np  # noqa: E402

from .functions import (  # noqa: E402
    _ts_mean_core, _ts_std_core, _ts_sum_core, _ts_max_core, _ts_min_core,
    _ts_median_core, _ts_rank_core, _ts_zscore_core, _ts_scale_core,
    _ts_quantile_core, _ts_decay_linear_core, _ts_product_core,
    _ts_step_core, _ts_hump_core, _ts_autocorr_core, _ts_argmax_core,
    _ts_argmin_core, _ts_skew_core, _ts_kurt_core, _ts_corr_core,
    _ts_cov_core, _ts_linear_reg_core, _regression_core,
    _expanding_mean_core, _exp_median_core, _expanding_std_core,
    _exp_percentile_core, _persist_core,
)

#: E1 DSL 名 → 分发码（新增 E1 原语时在此登记并补分发分支；测试闸会拦遗漏）
E1_FN = {
    'ts_mean': 1, 'ts_std': 2, 'ts_sum': 3, 'ts_max': 4, 'ts_min': 5,
    'ts_median': 6, 'ts_rank': 7, 'ts_zscore': 8, 'ts_scale': 9,
    'ts_quantile': 10, 'ts_decay_linear': 11, 'ts_product': 12,
    'ts_step': 13, 'ts_hump': 14, 'ts_autocorr': 15, 'ts_argmax': 16,
    'ts_argmin': 17, 'ts_skew': 18, 'ts_kurt': 19, 'ts_corr': 20,
    'ts_cov': 21, 'ts_resid': 22, 'ts_slope': 23, 'ts_rsq': 24,
    'ts_intercept': 25, 'ts_predict': 26,
    'reg_slope': 27, 'reg_intercept': 28, 'reg_resid': 29,
    'reg_predict': 30, 'reg_rsq': 31,
    'expanding_mean': 32, 'expanding_median': 33, 'expanding_std': 34,
    'expanding_percentile': 35, 'persist': 36, 'ts_av_diff': 37,
}


@njit(cache=True, parallel=True)
def _run_e1_block(iargs, fargs, bufs, B):
    """在列块上顺序执行一段 E1 指令流。

    iargs: (k, 4) int64 = [fn, out, in1, in2]（in2 缺省 -1）；
    fargs: (k, 2) float64 = [p1, p2]；bufs 布局 (n_slots, B_max, T)。
    """
    for k in range(iargs.shape[0]):
        fn = iargs[k, 0]
        ob = bufs[iargs[k, 1]]
        xa = bufs[iargs[k, 2]]
        yb = bufs[iargs[k, 3]]
        p1 = fargs[k, 0]
        p2 = fargs[k, 1]
        # ── (x, d) 单窗族 ──
        if fn == 1:
            for j in prange(B): ob[j] = _ts_mean_core(xa[j], int(p1))
        elif fn == 2:
            for j in prange(B): ob[j] = _ts_std_core(xa[j], int(p1))
        elif fn == 3:
            for j in prange(B): ob[j] = _ts_sum_core(xa[j], int(p1))
        elif fn == 4:
            for j in prange(B): ob[j] = _ts_max_core(xa[j], int(p1))
        elif fn == 5:
            for j in prange(B): ob[j] = _ts_min_core(xa[j], int(p1))
        elif fn == 6:
            for j in prange(B): ob[j] = _ts_median_core(xa[j], int(p1))
        elif fn == 7:
            for j in prange(B): ob[j] = _ts_rank_core(xa[j], int(p1))
        elif fn == 8:
            for j in prange(B): ob[j] = _ts_zscore_core(xa[j], int(p1))
        elif fn == 9:
            for j in prange(B): ob[j] = _ts_scale_core(xa[j], int(p1))
        elif fn == 10:
            for j in prange(B): ob[j] = _ts_quantile_core(xa[j], int(p1), p2)
        elif fn == 11:
            for j in prange(B): ob[j] = _ts_decay_linear_core(xa[j], int(p1))
        elif fn == 12:
            for j in prange(B): ob[j] = _ts_product_core(xa[j], int(p1))
        elif fn == 13:
            for j in prange(B): ob[j] = _ts_step_core(xa[j], int(p1))
        elif fn == 14:
            for j in prange(B): ob[j] = _ts_hump_core(xa[j], int(p1))
        elif fn == 15:
            for j in prange(B): ob[j] = _ts_autocorr_core(xa[j], int(p1), int(p2))
        elif fn == 16:
            for j in prange(B): ob[j] = _ts_argmax_core(xa[j], int(p1))
        elif fn == 17:
            for j in prange(B): ob[j] = _ts_argmin_core(xa[j], int(p1))
        elif fn == 18:
            for j in prange(B): ob[j] = _ts_skew_core(xa[j], int(p1))
        elif fn == 19:
            for j in prange(B): ob[j] = _ts_kurt_core(xa[j], int(p1))
        # ── (x, y, d) 双序列族 ──
        elif fn == 20:
            for j in prange(B): ob[j] = _ts_corr_core(xa[j], yb[j], int(p1))
        elif fn == 21:
            for j in prange(B): ob[j] = _ts_cov_core(xa[j], yb[j], int(p1))
        # ── ts 回归族（rettype 写死：slope=0 intercept=1 resid=2 predict=3 rsq=4）──
        elif fn == 22:
            for j in prange(B): ob[j] = _ts_linear_reg_core(xa[j], int(p1), 2, np.nan)
        elif fn == 23:
            for j in prange(B): ob[j] = _ts_linear_reg_core(xa[j], int(p1), 0, np.nan)
        elif fn == 24:
            for j in prange(B): ob[j] = _ts_linear_reg_core(xa[j], int(p1), 4, np.nan)
        elif fn == 25:
            for j in prange(B): ob[j] = _ts_linear_reg_core(xa[j], int(p1), 1, np.nan)
        elif fn == 26:
            for j in prange(B): ob[j] = _ts_linear_reg_core(xa[j], int(p1), 3, np.nan)
        # ── 双变量回归族（in1=y, in2=x；rettype 同序写死）──
        elif fn == 27:
            for j in prange(B): ob[j] = _regression_core(xa[j], yb[j], int(p1), 0)
        elif fn == 28:
            for j in prange(B): ob[j] = _regression_core(xa[j], yb[j], int(p1), 1)
        elif fn == 29:
            for j in prange(B): ob[j] = _regression_core(xa[j], yb[j], int(p1), 2)
        elif fn == 30:
            for j in prange(B): ob[j] = _regression_core(xa[j], yb[j], int(p1), 3)
        elif fn == 31:
            for j in prange(B): ob[j] = _regression_core(xa[j], yb[j], int(p1), 4)
        # ── 扩张族（包装层 max(1, int(min_p)) 归一在分支内复刻）──
        elif fn == 32:
            mp = max(1, int(p1))
            for j in prange(B): ob[j] = _expanding_mean_core(xa[j], mp)
        elif fn == 33:
            mp = max(1, int(p1))
            for j in prange(B): ob[j] = _exp_median_core(xa[j], mp)
        elif fn == 34:
            mp = max(1, int(p1))
            for j in prange(B): ob[j] = _expanding_std_core(xa[j], mp)
        elif fn == 35:
            mp = max(1, int(p2))
            for j in prange(B): ob[j] = _exp_percentile_core(xa[j], p1, mp)
        elif fn == 36:
            for j in prange(B): ob[j] = _persist_core(xa[j], int(p1))
        elif fn == 37:
            for j in prange(B): ob[j] = xa[j] - _ts_mean_core(xa[j], int(p1))

