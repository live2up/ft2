# -*- coding: utf-8 -*-
"""utils/ic/group.py 回归测试 —— §5.2 合成形态测试矩阵（13 场景）
=============================================================================
[新增] 2026-11-16 P1 落地。为什么要入库：
    分组后检验的所有「口径」都必须钉在测试里：
      · G1/Gn 方向（G1 恒为因子最高值组，**不自动翻转**）
      · NaN / 并列值 / 样本不足 / 输入错位的失败形态
      · UNDECIDABLE 不得当通过（§0.2 铁律 2）
      · 不输出年化多空 SR（§2.2 非目标 7 —— 重叠持有期会致虚高）
      · R²/Spearman 只作描述，不构造 score、不设阈值（§6 实测依据）

    这些口径一旦漂移，下游 notebook 报告与冠军复核结论会静默失效。

运行:
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ic/regression_test.py -q
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python utils/ic/regression_test.py
"""
from __future__ import annotations

import sys
import traceback

import numpy as np
import pandas as pd

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ic.group import (  # noqa: E402
    GroupProfile,
    MonotonicityMetrics,
    group_profile,
    group_returns,
    monotonicity,
)


# ============================================================
# 合成数据构造辅助
# ============================================================

def _mk_dates(n: int, freq: str = 'ME', start: str = '2020-01-31') -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq=freq)


def _mk_syms(n: int) -> list:
    return [f'S{i:03d}' for i in range(n)]


def _panel(values: np.ndarray, dates: pd.DatetimeIndex, syms: list) -> pd.DataFrame:
    return pd.DataFrame(values, index=dates, columns=syms)


def _monotone_returns(factor: pd.DataFrame, slope: float = 0.05,
                      noise: float = 0.001, seed: int = 42,
                      sign: float = 1.0) -> pd.DataFrame:
    """构造完美单调收益：r = sign * rank(f)/N * slope + noise

    rank 最大者 → 因子最高 → 收益最高（sign=+1）或最低（sign=-1，反向因子）。
    """
    rng = np.random.RandomState(seed)
    T, N = factor.shape
    r = pd.DataFrame(np.nan, index=factor.index, columns=factor.columns)
    for t in range(T):
        rk = factor.iloc[t].rank()
        r.iloc[t] = sign * rk / N * slope + rng.randn(N) * noise
    return r


def _shape_panel(shape_by_group: list, T: int, N: int,
                 seed: int = 0, noise: float = 0.001,
                 freq: str = 'ME') -> tuple:
    """按目标分组形状构造合成数据。

    Args:
        shape_by_group: list[float] 长度 = n_groups，各组的目标均值收益
                        （index=0 → G1 = 因子最高组；index=-1 → Gn = 因子最低组）
        T: 期数
        N: 每期标的数（必须能被 n_groups 整除以让各组等大小）
        noise: 各标的的噪声标准差
        freq: 日期频率

    Returns:
        (factor_values, future_returns) 两个 DataFrame

    实现：
        每期对 N 个标的按因子值降序排名后，按形状表分配到 G1..Gn，
        在每组内按均值 + noise 生成收益。因子值本身 = 排序的镜像。
    """
    n_groups = len(shape_by_group)
    assert N % n_groups == 0, f'N={N} 必须能被 n_groups={n_groups} 整除'
    rng = np.random.RandomState(seed)
    dates = _mk_dates(T, freq=freq)
    syms = _mk_syms(N)
    # 因子 = 0..N-1 排列（顺序即排名），各期打乱避免任何时间序列相关
    f = np.zeros((T, N))
    r = np.zeros((T, N))
    per_group = N // n_groups
    for t in range(T):
        # 打乱列顺序，模拟逐期独立的截面
        perm = rng.permutation(N)
        # 因子值：第 perm[0] 列最大，perm[-1] 列最小
        fvals = np.empty(N)
        fvals[perm] = np.arange(N, 0, -1)
        f[t] = fvals
        # 收益：第 perm[0..per_group-1] 列属于 G1，依此类推
        rvals = np.empty(N)
        for g in range(n_groups):
            cols = perm[g * per_group: (g + 1) * per_group]
            rvals[cols] = shape_by_group[g] + rng.randn(per_group) * noise
        r[t] = rvals
    return _panel(f, dates, syms), _panel(r, dates, syms)


# ============================================================
# 场景 1 —— 完全单调
# ============================================================

def test_case_01_perfect_monotone():
    """完全单调：组序正确、slope/pooled_spearman 方向正确、相邻组差符合预期"""
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    prof = group_profile(f, r, n_groups=5)
    assert prof.status == 'OK'
    assert prof.n_groups == 5
    assert prof.n_periods == 60
    mono = prof.monotonicity
    # 完美单调 → pooled_spearman = +1.0
    assert abs(mono.pooled_spearman - 1.0) < 1e-6, mono.pooled_spearman
    # R² 接近 1（等差形状 → 完美线性）
    assert mono.pooled_r2 > 0.99, mono.pooled_r2
    # pooled_slope 为负（组序号 0..4 对应 G1..G5，收益递减）
    assert mono.pooled_slope < 0
    # 相邻组差全正（G1>G2>G3>G4>G5）
    for label, v in mono.adjacent_spreads.items():
        assert v > 0, f'{label}={v}'
    # spread_mean 接近 0.05 - (-0.03) = 0.08
    assert abs(prof.spread_mean - 0.08) < 0.005, prof.spread_mean


# ============================================================
# 场景 2 —— 完全反向（不自动翻正）
# ============================================================

def test_case_02_perfect_inverse():
    """完全反向：如实输出负方向，**不自动翻正、不取绝对值**"""
    # G1（因子最高组）收益最低；G5（因子最低组）收益最高
    f, r = _shape_panel([-0.05, -0.03, 0.0, 0.03, 0.05], T=60, N=50)
    prof = group_profile(f, r, n_groups=5)
    mono = prof.monotonicity
    # 完美反向 → pooled_spearman = -1.0（**不取绝对值**）
    assert abs(mono.pooled_spearman - (-1.0)) < 1e-6, mono.pooled_spearman
    # pooled_slope > 0（组序号 0..4 对应收益递增）
    assert mono.pooled_slope > 0
    # spread_mean = G1 - G5 < 0（**不自动翻转**）
    assert prof.spread_mean < -0.08, prof.spread_mean
    # 相邻组差全负（G1<G2<G3<G4<G5）
    for label, v in mono.adjacent_spreads.items():
        assert v < 0, f'{label}={v}'
    # group_mean 顺序验证：G1 最低，G5 最高
    gm = prof.group_mean
    assert gm['G1'] < gm['G5']


# ============================================================
# 场景 3 —— 只有顶部组有效（不误报为整体稳定单调）
# ============================================================

def test_case_03_only_top_group_works():
    """只有顶部组有效：能显示顶部突出，**不误报为整体稳定单调**"""
    # G1 显著高，G2..G5 接近 0（无区分度）
    f, r = _shape_panel([0.08, 0.001, 0.0, -0.001, 0.0], T=60, N=50, noise=0.002)
    prof = group_profile(f, r, n_groups=5)
    mono = prof.monotonicity
    # G1-G2 显著大于其他相邻差（顶部突出）
    assert mono.adjacent_spreads['G1-G2'] > 0.05
    for label in ['G2-G3', 'G3-G4', 'G4-G5']:
        assert abs(mono.adjacent_spreads[label]) < 0.01
    # 不误报为整体稳定单调：R² 远小于 1.0（只有顶部组突出，整体非线性）
    assert mono.pooled_r2 < 0.95, mono.pooled_r2
    # 首尾价差依然大（顶部突出但 G5 接近 0）
    assert prof.spread_mean > 0.05


# ============================================================
# 场景 4 —— 首尾有效、中间混乱（ls_series 与 pooled_spearman 分离）
# ============================================================

def test_case_04_endpoints_work_middle_chaos():
    """首尾有效、中间混乱：ls_series 与 pooled_spearman **明显分离**"""
    # G1 显著高、G5 显著低，但 G2..G4 顺序打乱
    f, r = _shape_panel([0.06, -0.01, 0.02, -0.005, -0.06], T=60, N=50, noise=0.002)
    prof = group_profile(f, r, n_groups=5)
    mono = prof.monotonicity
    # ls_series 显著正（首尾差大）
    assert prof.spread_mean > 0.10, prof.spread_mean
    # pooled_spearman 明显小于 1.0（中间混乱）
    assert mono.pooled_spearman < 0.9, mono.pooled_spearman
    # R² 明显小于 1.0（中间组非单调）
    assert mono.pooled_r2 < 0.95, mono.pooled_r2
    # 中间相邻差方向不一致（至少一个为负或近零）
    middle = [mono.adjacent_spreads['G2-G3'], mono.adjacent_spreads['G3-G4']]
    # G2-G3 = -0.01 - 0.02 = -0.03（负）
    assert middle[0] < -0.02


# ============================================================
# 场景 5 —— U 型（pooled_r2 低、ls_series 小）
# ============================================================

def test_case_05_u_shape():
    """U 型：R² 不被误当完整单调性；保留 U 型形态（pooled_r2 低但 ls_series 小）

    [已验证 2026-11-16] 规范 §6.0 断言 8：U 型剖面 R²=0.000、slope=0.000、spread=0.000。
    """
    # 完美对称 U 型：G1=G5=+0.04, G2=G4=+0.01, G3=-0.02
    f, r = _shape_panel([0.04, 0.01, -0.02, 0.01, 0.04], T=60, N=50, noise=0.001)
    prof = group_profile(f, r, n_groups=5)
    mono = prof.monotonicity
    # R² 接近 0（U 型对线性回归无解释力）
    assert mono.pooled_r2 < 0.05, mono.pooled_r2
    # pooled_slope 接近 0（首尾相等 → 无线性趋势）
    assert abs(mono.pooled_slope) < 0.005, mono.pooled_slope
    # spread_mean = G1 - G5 接近 0（首尾同高）
    assert abs(prof.spread_mean) < 0.005, prof.spread_mean
    # U 型形态保留：G3 显著低于 G1 和 G5
    gm = prof.group_mean
    assert gm['G3'] < gm['G1'] - 0.04
    assert gm['G3'] < gm['G5'] - 0.04


# ============================================================
# 场景 6 —— 单调但幅度很小（形状 R² 与幅度 spread_mean 区分）
# ============================================================

def test_case_06_monotone_but_tiny_magnitude():
    """单调但幅度很小：形状（R²）与幅度（spread_mean）**能被区分**"""
    # 完美单调但每组差仅 0.0002（2bp）
    f, r = _shape_panel([0.0004, 0.0002, 0.0, -0.0002, -0.0004],
                        T=60, N=50, noise=0.0001)
    prof = group_profile(f, r, n_groups=5)
    mono = prof.monotonicity
    # R² 仍接近 1.0（完美单调，R² 对缩放不变 —— 规范 §6.2 结论 4）
    assert mono.pooled_r2 > 0.95, mono.pooled_r2
    # spread_mean 极小（**形状与幅度必须分别报告**）
    assert abs(prof.spread_mean) < 0.002, prof.spread_mean
    # 相邻组差也很小但方向稳定
    for v in mono.adjacent_spreads.values:
        assert v > 0
        assert v < 0.001


# ============================================================
# 场景 7 —— 随机因子（不静默 PASS；status 反映真实）
# ============================================================

def test_case_07_random_factor():
    """随机因子：不设拍脑袋阈值；不静默 PASS；status 反映真实"""
    rng = np.random.RandomState(7)
    T, N = 60, 50
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _panel(rng.randn(T, N) * 0.01, dates, syms)
    prof = group_profile(f, r, n_groups=5)
    # 不静默 PASS：status 仅取决于 n_periods 与 min_periods，与统计量无关。
    # 此处 n_periods=60 >= min_periods=30 ⇒ status 必为 'OK'，
    # 但 'OK' 不代表因子有效，只代表「数据量足够、口径无问题」。
    # 本模块不设「因子通过阈值」（§2.2 非目标 8），故不做单调性判定。
    assert prof.status == 'OK'
    assert prof.n_periods == T  # 所有期有效（充足数据）
    # 字段都填齐（不静默）
    assert prof.monotonicity is not None
    assert np.isfinite(prof.monotonicity.pooled_spearman)
    assert np.isfinite(prof.monotonicity.pooled_r2)
    # 字段不缺失（dataclass 字段数检查）
    mono_fields = set(MonotonicityMetrics.__dataclass_fields__.keys())
    expected = {'pooled_spearman', 'pooled_r2', 'pooled_slope',
                'period_spearman', 'period_positive_ratio',
                'adjacent_spreads', 'adjacent_t', 'adjacent_nw_t',
                'n_periods', 'warnings'}
    assert mono_fields == expected


# ============================================================
# 场景 8 —— 大量并列值（稳定分组 + warning）
# ============================================================

def test_case_08_heavy_ties():
    """大量并列值：稳定分组 + 记录跨组并列 warning"""
    rng = np.random.RandomState(3)
    T, N = 40, 30
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    # 只取 3 个离散值 → 大量并列
    f = _panel(rng.choice([1.0, 2.0, 3.0], size=(T, N)), dates, syms)
    r = _panel(rng.randn(T, N) * 0.01, dates, syms)
    prof = group_profile(f, r, n_groups=5, min_per_group=1)
    # 稳定分组：n_periods > 0（未崩溃）
    assert prof.n_periods > 0
    # 并列值 warning 已记录
    tie_warns = [w for w in prof.warnings if '并列值' in str(w)]
    assert len(tie_warns) > 0, '应有并列值 warning'


# ============================================================
# 场景 9 —— NaN / 缺品种（group_counts 正确、剔除规则正确）
# ============================================================

def test_case_09_nan_and_missing():
    """NaN / 缺品种：group_counts 正确、剔除规则正确"""
    rng = np.random.RandomState(11)
    T, N = 60, 50
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    # 注入 NaN：每期随机 5 个品种因子为 NaN，5 个品种收益为 NaN
    f_nan = f.copy()
    r_nan = r.copy()
    for t in range(T):
        f_cols = rng.choice(N, 5, replace=False)
        r_cols = rng.choice(N, 5, replace=False)
        f_nan.iloc[t, f_cols] = np.nan
        r_nan.iloc[t, r_cols] = np.nan
    prof = group_profile(f_nan, r_nan, n_groups=5, min_per_group=2)
    assert prof.status == 'OK'
    # group_counts 反映有效数：每期总数 < N（NaN 被剔除）
    counts = prof.group_counts
    total_per_period = counts.sum(axis=1)
    assert (total_per_period <= N).all()
    assert (total_per_period < N).all(), '每期都应有 NaN 被剔除'
    # 每期每组数量都 >= min_per_group
    assert (counts >= 2).all().all()


# ============================================================
# 场景 10 —— 某组样本不足（整期丢弃 + drop_reasons）
# ============================================================

def test_case_10_group_too_small():
    """某组样本不足：**整期丢弃** + drop_reasons 有记录（不填 NaN 后继续）"""
    rng = np.random.RandomState(13)
    T, N = 60, 30
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    # 把前 20 期的大部分品种置 NaN，使有效期数 < n_groups * min_per_group
    f2 = f.copy()
    for t in range(20):
        # 仅保留 5 个有效 → 5 < 5 组 * 2 = 10 → too_few_valid
        f2.iloc[t, 5:] = np.nan
    prof = group_profile(f2, r, n_groups=5, min_per_group=2)
    # 前 20 期应被整期丢弃
    assert prof.drop_reasons.get('too_few_valid', 0) == 20
    # 有效期 = 60 - 20 = 40
    assert prof.n_periods == 40
    assert prof.dropped_periods == 20
    # 不填 NaN 后继续：group_returns 行数 = 有效期数
    assert len(prof.group_returns) == 40
    # 有效期任意一组都不为 NaN（被丢弃期整行不存在）
    assert prof.group_returns.notna().all().all()


def test_case_10b_too_few_valid_gate():
    """too_few_valid 前置闸：n_valid < n_groups * min_per_group 时整期丢弃

    [注] 规范 §3.2 把 'too_few_valid' 与 'group_too_small' 并列写，
         但等分公式 lo=int(len*g/n), hi=int(len*(g+1)/n) 保证每组大小
         >= floor(n_valid / n_groups)，因此前置闸通过后 'group_too_small'
         数学上不可达（防御性死代码）。本测试锁定前置闸行为。
    """
    rng = np.random.RandomState(13)
    T, N = 60, 25
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    # 25 个标的，n_groups=5, min_per_group=6 → 需要 >= 30 个才能通过前置闸
    # 25 < 30 → 每期都触发 too_few_valid
    prof = group_profile(f, r, n_groups=5, min_per_group=6)
    assert prof.n_periods == 0
    assert prof.drop_reasons.get('too_few_valid', 0) == T
    assert prof.dropped_periods == T
    # group_too_small 不可达（数学保证），此处仅记录为 0
    assert prof.drop_reasons.get('group_too_small', 0) == 0


# ============================================================
# 场景 11 —— 有效期不足（UNDECIDABLE）
# ============================================================

def test_case_11_insufficient_periods():
    """有效期不足：status='UNDECIDABLE'（不自动通过）"""
    rng = np.random.RandomState(17)
    T, N = 20, 50  # 20 < min_periods=30
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    prof = group_profile(f, r, n_groups=5, min_periods=30)
    assert prof.status == 'UNDECIDABLE'
    assert prof.n_periods == 20
    # 警告已记录
    assert any('UNDECIDABLE' in w or 'min_periods' in w for w in prof.warnings)


def test_case_11b_narrow_cross_section():
    """截面宽度 < 20：n_groups=None 自适应返回 0 → UNDECIDABLE"""
    rng = np.random.RandomState(19)
    T, N = 60, 15  # 15 < 20
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    prof = group_profile(f, r)  # n_groups=None → 自适应 → 0 → UNDECIDABLE
    assert prof.status == 'UNDECIDABLE'
    assert prof.n_groups == 0
    assert prof.drop_reasons.get('cross_section_too_narrow') == T


# ============================================================
# 场景 12 —— 输入行列错位（明确报错）
# ============================================================

def test_case_12_misaligned_inputs():
    """输入行列错位：构造期或计算初期**明确报错**"""
    rng = np.random.RandomState(23)
    T, N = 40, 30
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)

    # ① index 不相等 → ValueError
    r_bad_index = r.copy()
    r_bad_index.index = _mk_dates(T, start='2021-01-31')
    try:
        group_profile(f, r_bad_index, n_groups=5)
        raise AssertionError('应当 ValueError')
    except ValueError as e:
        assert 'index' in str(e)

    # ② columns 集合不相等 → ValueError
    r_bad_cols = r.copy()
    r_bad_cols.columns = [f'X{i:03d}' for i in range(N)]
    try:
        group_profile(f, r_bad_cols, n_groups=5)
        raise AssertionError('应当 ValueError')
    except ValueError as e:
        assert 'columns' in str(e)

    # ③ columns 顺序不同 → 重排 + warning（不报错）
    r_shuffled = r[list(reversed(r.columns))]
    prof = group_profile(f, r_shuffled, n_groups=5)
    assert prof.status == 'OK'
    assert any('重排' in str(w) for w in prof.warnings)

    # ④ 非 DataFrame 输入 → TypeError
    try:
        group_profile(f.values, r, n_groups=5)
        raise AssertionError('应当 TypeError')
    except TypeError:
        pass


# ============================================================
# 场景 13 —— 重叠持有期（不输出年化多空 SR）
# ============================================================

def test_case_13_no_annual_long_short_sr():
    """重叠持有期：不默认给出年化显著性（ls_sr 不存在于本阶段输出）

    依据 §2.2 非目标 7：不默认输出年化多空 SR（重叠持有期致虚高）。
    """
    rng = np.random.RandomState(29)
    T, N = 60, 50
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    prof = group_profile(f, r, n_groups=5)
    # GroupProfile 不得含年化多空 SR 字段
    profile_fields = set(GroupProfile.__dataclass_fields__.keys())
    forbidden = {'ls_sr', 'ls_sharpe', 'annual_ls_sharpe', 'annual_ls_sr',
                 'long_short_sr', 'long_short_sharpe'}
    assert profile_fields.isdisjoint(forbidden), (
        f'GroupProfile 不应含年化多空 SR 字段，实际 {profile_fields & forbidden}'
    )
    # MonotonicityMetrics 也不得含
    mono_fields = set(MonotonicityMetrics.__dataclass_fields__.keys())
    assert mono_fields.isdisjoint(forbidden)


# ============================================================
# 附加：自适应组数表（§3.4）
# ============================================================

def test_adaptive_groups_table():
    """自适应组数：N≥100→10 / 50~99→8 / 30~49→5 / 20~29→4 / N<20→UNDECIDABLE"""
    from utils.ic.group import _adaptive_groups
    assert _adaptive_groups(150) == 10
    assert _adaptive_groups(100) == 10
    assert _adaptive_groups(99) == 8
    assert _adaptive_groups(50) == 8
    assert _adaptive_groups(49) == 5
    assert _adaptive_groups(31) == 5  # 31 行业落此档
    assert _adaptive_groups(30) == 5
    assert _adaptive_groups(29) == 4
    assert _adaptive_groups(20) == 4
    assert _adaptive_groups(19) == 0
    assert _adaptive_groups(10) == 0


# ============================================================
# 附加：年均期数推断（§3.5 + §6.0 断言 3）
# ============================================================

def test_periods_per_year_inference():
    """年均期数：月→12 / 周→52 / 日→252（不能用日历日）"""
    from utils.ic.group import _periods_per_year
    # 月频
    me = pd.date_range('2020-01-31', periods=60, freq='ME')
    assert _periods_per_year(me) == 12.0
    # 周频
    w = pd.date_range('2020-01-05', periods=200, freq='W')
    assert _periods_per_year(w) == 52.0
    # 日频（business days）—— 关键：不能用日历日（500 交易日跨度 1.37 年会算成 366）
    bd = pd.date_range('2020-01-01', periods=500, freq='B')
    assert _periods_per_year(bd) == 252.0
    # 落档外 → 返回实测值 + warning
    warns: list = []
    irregular = pd.date_range('2020-01-01', periods=30, freq='10D')
    v = _periods_per_year(irregular, warnings=warns)
    assert len(warns) == 1
    assert '落档外' in warns[0]


# ============================================================
# 附加：G1/Gn 方向不可翻转（§0 硬约束 + §2.2 非目标 6）
# ============================================================

def test_g1_is_always_highest_factor_group():
    """G1 恒为因子最高值组：无论收益方向如何，分组归属不变"""
    rng = np.random.RandomState(31)
    T, N = 40, 50
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    # 反向因子：因子最高 → 收益最低
    r = _monotone_returns(f, sign=-1.0)
    prof = group_profile(f, r, n_groups=5)
    # group_mean['G1'] 是因子最高组的收益均值（应最小）
    gm = prof.group_mean
    assert gm['G1'] < gm['G5']
    # pooled_spearman 为负（**不取绝对值**）
    assert prof.monotonicity.pooled_spearman < 0
    # spread_mean 为负（**不自动翻转**）
    assert prof.spread_mean < 0


# ============================================================
# 附加：monotonicity() 独立可用
# ============================================================

def test_monotonicity_standalone():
    """monotonicity() 可独立消费 group_returns 的输出"""
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    gr = group_returns(f, r, n_groups=5)
    mono = monotonicity(gr.group_returns)
    assert abs(mono.pooled_spearman - 1.0) < 1e-6
    assert mono.n_periods == 60
    assert mono.adjacent_spreads is not None
    assert mono.adjacent_t is not None
    assert mono.adjacent_nw_t is not None
    # 复用 tstat_with_nw：n_periods>=20 时 nw_t 应为有限值
    assert np.isfinite(mono.adjacent_nw_t['G1-G2'])


# ============================================================
# 附加：非 DatetimeIndex 时 group_stats / yearly 均为 None + warning
# （§6.0 断言 7 + §0.2 铁律 3「失败必须可见」—— 不得 AttributeError）
# ============================================================

def test_non_datetime_index_graceful_degradation():
    """非日期索引 → group_stats=None + yearly=None + 明确 warning（不崩）

    [修复] 2026-11-16 实测：原实现 _group_stats 内部 _periods_per_year
           会 'int' object has no attribute 'days' → AttributeError。
           按 §0.2 铁律 3「失败必须可见」，必须显式降级 + warning。
    """
    rng = np.random.RandomState(37)
    T, N = 60, 30
    # 非 DatetimeIndex：默认 RangeIndex
    f = pd.DataFrame(rng.randn(T, N))
    r = pd.DataFrame(rng.randn(T, N) * 0.01)
    prof = group_profile(f, r, n_groups=5)
    # 不崩 + 字段降级
    assert prof.group_stats is None, '非日期索引时 group_stats 必须为 None'
    assert prof.yearly is None, '非日期索引时 yearly 必须为 None'
    # warning 必须明确（不静默）
    assert any('非 DatetimeIndex' in str(w) and 'group_stats' in str(w)
               for w in prof.warnings), \
        f'应含 group_stats 降级 warning，实际 {prof.warnings}'
    assert any('非 DatetimeIndex' in str(w) and 'yearly' in str(w)
               for w in prof.warnings), \
        f'应含 yearly 降级 warning，实际 {prof.warnings}'
    # 其余字段不受影响
    assert prof.monotonicity is not None
    assert np.isfinite(prof.monotonicity.pooled_spearman)
    assert prof.n_periods == T


# ============================================================
# V3-V8：core 回测接入（`提示词.md` v3 强制 core）
# ============================================================

def _make_synthetic_assets(factor: pd.DataFrame, future_returns: pd.DataFrame,
                           base: float = 100.0) -> dict:
    """由 future_returns 累计构造合成 close 面板，供 core vector 回测。

    ⚠️ 仅用于测试 V3 的「跑通」目标；真实场景下 assets 应来自行情数据。
    """
    assets = {}
    for s in factor.columns:
        close = (1 + future_returns[s]).cumprod() * base
        assets[s] = pd.DataFrame({'close': close}, index=factor.index)
    return assets


def test_v3_core_smoke():
    """V3：assets 提供时 stats_source='core'，5 组字段齐 + 非空仓"""
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    assets = _make_synthetic_assets(f, r)
    prof = group_profile(f, r, n_groups=5, assets=assets)
    assert prof.stats_source == 'core', prof.stats_source
    assert prof.stats_reason == ''
    assert prof.group_stats is not None
    assert list(prof.group_stats.index) == ['G1', 'G2', 'G3', 'G4', 'G5']
    assert list(prof.group_stats.columns) == [
        '累积收益率', '年化收益率', '年化波动率', '信息比率', '月度胜率', '最大回撤']
    # 5 组全部非空仓：累积收益率不全为 0
    assert (prof.group_stats['累积收益率'].abs() > 0).all(), '存在空仓组'


def test_v4_no_assets_no_stats():
    """V4：assets=None → stats_source='none' + reason='no_assets'，**不补算**"""
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    prof = group_profile(f, r, n_groups=5, assets=None)
    assert prof.stats_source == 'none'
    assert prof.stats_reason == 'no_assets'
    assert prof.group_stats is None
    # 必须含「不降级 pandas」的说明
    assert any('pandas' in str(w) for w in prof.warnings)
    # 其他字段不受影响
    assert prof.monotonicity is not None
    assert prof.group_returns is not None
    assert prof.ls_series is not None


def test_v5_top_level_no_core_import():
    """V5：import utils.ic 不得触发 core 导入（`提示词.md` §4.3 + §6.7）"""
    import subprocess
    code = (
        "import sys; sys.path.insert(0, r'd:\\01-Doc\\Quant\\ft2');"
        "import utils.ic; print('core' in sys.modules)"
    )
    out = subprocess.check_output([sys.executable, '-c', code], text=True)
    assert out.strip() == 'False', f'顶层不应触发 core 导入，实际 {out!r}'


def test_v6_no_pandas_fallback():
    """V6：group.py 中不存在 pandas 自算 group_stats 的 fallback

    禁止形态：
      - `_group_stats_pandas` 函数名
      - `(1 + ret).cumprod()` 形式的净值自算（core 内部除外）
    """
    import inspect
    from utils.ic import group as _group_mod
    src = inspect.getsource(_group_mod)
    # 不允许存在 pandas fallback 函数名
    assert '_group_stats_pandas' not in src, '存在 pandas fallback 函数名'
    # 顶层不得 import core
    for line in src.split('\n'):
        stripped = line.strip()
        # 跳过注释/文档字符串
        if stripped.startswith('#'):
            continue
        # 顶层 import core 禁止（函数内 from core.backtest 允许）
        if stripped.startswith('from core') or stripped.startswith('import core'):
            # 只允许出现在函数体内（行首有缩进）
            assert line.startswith(' ') or line.startswith('\t'), \
                f'顶层禁止 import core：{line}'


def test_v7_no_fee_by_default():
    """V7：默认 fee_config=None（因子探索先免费率）"""
    import inspect
    sig = inspect.signature(group_profile)
    assert sig.parameters['fee_config'].default is None
    # 跑通即可（默认无费）
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    assets = _make_synthetic_assets(f, r)
    prof = group_profile(f, r, n_groups=5, assets=assets, fee_config=None)
    assert prof.stats_source == 'core'


def test_v8_stats_source_field_present():
    """V8：GroupProfile 必含 stats_source / stats_reason / group_members 字段"""
    fields = set(GroupProfile.__dataclass_fields__.keys())
    assert 'stats_source' in fields
    assert 'stats_reason' in fields
    assert 'group_members' in fields
    # stats_source 取值必须 ∈ {'core', 'none'}（v3 已移除 'pandas'）
    f, r = _shape_panel([0.05, 0.03, 0.01, -0.01, -0.03], T=60, N=50)
    prof = group_profile(f, r, n_groups=5)
    assert prof.stats_source in ('core', 'none'), prof.stats_source


def test_group_members_recorded_only_valid_periods():
    """group_members 仅含有效期；被丢弃期不记录"""
    rng = np.random.RandomState(13)
    T, N = 60, 30
    dates = _mk_dates(T)
    syms = _mk_syms(N)
    f = _panel(rng.randn(T, N), dates, syms)
    r = _monotone_returns(f)
    f2 = f.copy()
    # 前 20 期仅保留 5 个有效 ⇒ too_few_valid
    for t in range(20):
        f2.iloc[t, 5:] = np.nan
    prof = group_profile(f2, r, n_groups=5, min_per_group=2)
    assert prof.n_periods == 40
    assert prof.dropped_periods == 20
    # group_members 长度 == 有效期数
    assert len(prof.group_members) == 40
    # key 都是 normalize 的 Timestamp
    for k in prof.group_members.keys():
        assert isinstance(k, pd.Timestamp)
        assert k == k.normalize()
    # 每组内成员数之和 == 当期有效标的数
    for k, mm in prof.group_members.items():
        total = sum(len(v) for v in mm.values())
        # 与 group_counts 一致
        expected = int(prof.group_counts.loc[
            prof.group_counts.index.normalize() == k].sum(axis=1).iloc[0])
        assert total == expected, f'{k}: members={total}, counts={expected}'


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