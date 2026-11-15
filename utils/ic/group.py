# -*- coding: utf-8 -*-
"""utils/ic/group.py — 分组剖面与单调性后检验（P1，2026-11-16）
=============================================================================

定位:
    补 ft2 缺失的「截面收益形状」视角。

    既有三视角不能回答的问题：
      · Top-N 多头 Sharpe —— 顶部组合能否赚钱，但不知道区分度是否贯穿整个截面
      · IC / RankIC / ICIR —— 整体相关性，但不知道各组是否单调、在哪一组断裂
      · 顶底价差 —— 首尾是否有差异，但不知道中间组是否有稳定梯度

    本模块补的就是最后一行。

与既有模块的关系:
    utils/ic/validator.py —— 并列不替代：IC 是连续相关，分组是区间形状。
                              两者实测相关仅 0.47，应同时报。
    utils/validate       —— 复用不修改：`tstat_with_nw` 用于 `adjacent_nw_t`。
    notebook             —— 只消费：模板读 `GroupProfile`，不重复计算。

设计原则（§0.2 三条铁律）:
    1. 后检验不得进入 GP/MCTS 适应度路径 —— 本模块所有函数不得被任何 fitness 引用。
    2. UNDECIDABLE 不得当通过 —— 样本不足/口径不明必须显式 status='UNDECIDABLE'。
    3. 失败必须可见 —— 不得 `try/except: pass` 吞样本不足；不得把丢弃期静默填 0。

非目标（§2.2，本模块严格不实现）:
    ❌ 不新增 Fitness（含 MonotonicityFitness / LongShortFitness）
    ❌ 不把任何分组指标加入 GP/MCTS
    ❌ 不自动翻转因子方向、不取绝对值美化（G1 恒为因子最高值组）
    ❌ 不默认输出年化多空 SR（重叠持有期会致虚高）
    ❌ 不设任何「因子通过阈值」（R²/Spearman 只作描述，实测见规范 §6）

[新增] 2026-11-16 P1 落地。依据《扩展实施规范.md》§3 逐函数规格；
       8 项技术细节已在 2026-11-16 实测验证（规范 §6.0），实现严格遵循。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd
from scipy import stats

# [新增] 2026-11-16 复用 utils/validate 的 NW t 统计量，不重写。
#   依据：规范 §6.0 断言 1 —— tstat_with_nw(x, lag=None) 返回含 t_nw/lag/se_nw 的 dict。
from utils.validate import tstat_with_nw

__all__ = [
    'GroupProfile',
    'MonotonicityMetrics',
    'group_returns',
    'monotonicity',
    'group_profile',
]


# ============================================================
# 结果对象（dataclass）
# ============================================================

@dataclass
class MonotonicityMetrics:
    """单调性的**事实描述**（不是评分，不是通过判据）。

    ⚠️ 设计要点（依据实测，见规范 §6.2）：
      · 5 组时 Spearman 只取 21 个离散值，随机 |ρ|≥0.8 概率 13.33% ⇒ 不可当阈值
      · R² 无法区分「强非线性单调」与「随机」（随机 p95=0.771，强凸仅 0.740）
      ⇒ 所有字段**只作描述**，不构造 score，不设单一阈值
    """

    # ── pooled（全样本形状）──
    pooled_spearman: float = np.nan
    """全样本组均值 vs 预期组序（G1→Gn 对应 n→1 降序）的 Spearman。
       正 = 因子值越高收益越高；负 = 方向相反。⚠️ 不取绝对值"""

    pooled_r2: float = np.nan
    """组均值对组序号的 OLS 决定系数。只描述线性形状，**不等于严格单调**。"""

    pooled_slope: float = np.nan
    """上述 OLS 斜率（每组的收益变化量）。与 R² 联合使用，防止忽略方向。"""

    # ── 逐期（稳定性）──
    period_spearman: Optional[pd.Series] = None
    """逐期 Spearman。index=期。⚠️ 小组数下离散，**只看分布**，不单独过线。"""

    period_positive_ratio: float = np.nan
    """period_spearman 与 pooled 同方向的期数占比。
       ⚠️ 实测参考：24 条冠军因子中位仅 45% ⇒ **不设 0.55 硬闸门**（规范 §6.3）"""

    # ── 相邻组（断裂定位）──
    adjacent_spreads: Optional[pd.Series] = None
    """相邻组差 G1-G2, ..., G(n-1)-Gn 的**逐期均值**。index=['G1-G2',...]"""

    adjacent_t: Optional[pd.Series] = None
    """相邻组差的 t 统计量（配对，逐期）。实现：scipy.stats.ttest_1samp(spread, 0)"""

    adjacent_nw_t: Optional[pd.Series] = None
    """经 Newey-West 校正的 t。实现：复用 utils.validate.tstat_with_nw（不重写）"""

    # ── 元信息 ──
    n_periods: int = 0
    warnings: list = field(default_factory=list)


@dataclass
class GroupProfile:
    """分组收益剖面 —— 保留原始面板与样本量，不只返回标量。

    设计原则：报告与复核**不需要重新计算**，故所有中间产物都保留。
    """

    # ── 核心事实（不压缩）──
    group_returns: Optional[pd.DataFrame] = None
    """各组逐期等权收益。index=期, columns=['G1'..'Gn']（G1=因子最高值组）"""

    group_counts: Optional[pd.DataFrame] = None
    """各组逐期有效标的数。index=期, columns=['G1'..'Gn']。用于判断小组噪声。"""

    group_mean: Optional[pd.Series] = None
    """全样本各组逐期收益均值。index=['G1'..'Gn']。可能与极端期有关，需配合 yearly。"""

    group_stats: Optional[pd.DataFrame] = None
    """各组统计表（对齐研报「十分组绩效」）。
       columns: ['累积收益率','年化收益率','年化波动率','信息比率','月度胜率','最大回撤']
       ⚠️ 「信息比率」此处 = 年化收益 / 年化波动（不是 Grinold IR），docstring 注明计算式。
       ⚠️ 「月度胜率」此处 = 逐期 (ret>0) 占比；列名沿用研报口径。"""

    # ── 首个/末个组（派生诊断）──
    ls_series: Optional[pd.Series] = None
    """首尾价差 = G1 - Gn，逐期。⚠️ 这只是首尾端点投影，不等于整体单调性。"""

    spread_mean: float = np.nan
    """首尾价差逐期均值（毛收益，不扣费）。"""

    # ── 单调性事实 ──
    monotonicity: Optional[MonotonicityMetrics] = None

    # ── 分年度 ──
    yearly: Optional[pd.DataFrame] = None
    """分年度组均值 + 首尾价差 + 单调性摘要。
       index=年份, columns=['G1'..'Gn', 'spread', 'pooled_spearman', 'pooled_r2']
       非 DatetimeIndex → None + warning（规范 §6.0 断言 7）"""

    # ── 元信息（必须暴露，用于判断可信度）──
    n_groups: int = 0
    n_periods: int = 0
    """实际参与统计的期数（= 总期数 - dropped_periods）"""

    dropped_periods: int = 0
    """被丢弃的期数（任一组有效标的数 < min_per_group，或收益/因子无效）"""

    drop_reasons: dict = field(default_factory=dict)
    """丢弃原因计数。如 {'group_too_small': 12, 'too_few_valid': 3}
       ⚠️ 必须可枚举，不得只给总数。"""

    status: str = 'OK'
    """'OK' / 'UNDECIDABLE'。UNDECIDABLE 时下游不得视为通过。"""

    warnings: list = field(default_factory=list)
    """口径警告（并列值跨组 / 组数不匹配 / 持有期重叠等）。不得静默。"""


# ============================================================
# 内部工具：自适应组数 & 年均期数推断
# ============================================================

# [新增] 2026-11-16 截面宽度 → 默认组数（规范 §3.4）。
#   依据：utils/validate.check_sample_adequacy 的 min_per_layer=4 精神；
#         N<20 时 3 组每组不足 7 个，组均值噪声淹没信号 ⇒ 返回 0。
_GROUP_TABLE = (
    (100, 10),
    (50,   8),
    (30,   5),
    (20,   4),
)


def _adaptive_groups(n: int) -> int:
    """按截面宽度返回默认组数。

    ⚠️ N < 20 不分组 —— 返回 0，由调用方置 status='UNDECIDABLE'。
    """
    for threshold, groups in _GROUP_TABLE:
        if n >= threshold:
            return groups
    return 0


def _periods_per_year(index: pd.DatetimeIndex,
                      warnings: Optional[list] = None) -> float:
    """由 index 推断年均期数（不接收 freq 参数）。

    [已验证 2026-11-16] 三种频率的判据（规范 §6.0 断言 3）：
      月频 → 12；周频 → 52；日频 → 252（**不能用日历日**，否则 500 交易日会算成 366）

    实现：用 index 的中位期数密度 + 量级归一，避免个别长假期影响。
    落档外 → 返回实测值并在 warnings 里记一条（**不静默猜测**）。
    """
    if len(index) < 2:
        raise ValueError('index 至少需要 2 个日期')
    span_days = (index[-1] - index[0]).days
    if span_days <= 0:
        raise ValueError('index 跨度必须为正')
    per_calendar_year = len(index) / (span_days / 365.25)
    # 就近归一到 12 / 52 / 252 三档
    for target in (12, 52, 252):
        if abs(per_calendar_year - target) <= target * 0.25:
            return float(target)
    # 不落在三档内 → 返回实测值并记 warning（不静默）
    if warnings is not None:
        warnings.append(
            f'年均期数推断落档外：实测 per_calendar_year={per_calendar_year:.2f}，'
            f'不在 12/52/252 三档 ±25% 内；已使用实测值。请检查输入频率'
        )
    return float(per_calendar_year)


# ============================================================
# group_returns() —— 纯函数，只算分组
# ============================================================

def group_returns(factor_values: pd.DataFrame,
                  future_returns: pd.DataFrame,
                  n_groups: Optional[int] = None,
                  min_per_group: int = 2,
                  ) -> GroupProfile:
    """按因子值分组，计算各组逐期等权收益。

    Args:
        factor_values: 因子值面板。index=期(日期), columns=品种, values=**原始值**（内部自行排名）
        future_returns: 与 factor_values **对同一持有期**的收益面板。
            [t, i] = 品种 i 在 t 期之后一个明确持有期的收益。
            ⚠️ 由调用方构造（不自行 shift，避免未来函数与重复平移）
        n_groups: 组数。None → 按 §3.4 自适应（N<20 返回 0 → UNDECIDABLE）
        min_per_group: 某期任一组的有效标的数低于此值 → 该期整体丢弃并记入 drop_reasons

    Returns:
        GroupProfile（monotonicity/group_stats/yearly 为 None，由 group_profile 填充；
                      仅含分组事实 + ls_series + spread_mean + status='OK' 或 'UNDECIDABLE'）

    Raises:
        TypeError: 输入非 DataFrame
        ValueError: index 不相等 / columns 集合不相等 / n_groups < 2 / n_groups > 有效标的数

    ⚠️ 关键口径：
        1. G1 恒为因子值**最高**组，Gn 恒为最低组 —— 不因结果自动翻转
        2. 各组标的数尽量相等，组内**算术等权**
        3. 并列值：稳定降序（保留原列顺序），跨组时记 warning
        4. 因子或收益为 NaN 的品种在该期剔除，并计入 group_counts
    """
    # ── 输入校验（失败要响亮）──
    if not isinstance(factor_values, pd.DataFrame) or not isinstance(future_returns, pd.DataFrame):
        raise TypeError('factor_values / future_returns 必须是 pd.DataFrame')
    if not factor_values.index.equals(future_returns.index):
        raise ValueError('index 必须完全相等（含顺序）')
    # [折中] columns 允许顺序不同，但集合必须相等；内部按 factor_values 顺序重排
    warnings: list = []
    if set(factor_values.columns) != set(future_returns.columns):
        raise ValueError('columns 集合必须相等')
    if list(factor_values.columns) != list(future_returns.columns):
        warnings.append('columns 顺序不一致，已按 factor_values 顺序重排')
        future_returns = future_returns[factor_values.columns]

    # ── 自适应组数 ──
    # 有效截面宽度用 median 估计（NaN 剔除后的稳定宽度）
    eff_per_period = (factor_values.notna() & future_returns.notna()).sum(axis=1)
    effective_n = int(eff_per_period.max()) if len(eff_per_period) else 0
    if n_groups is None:
        n_groups = _adaptive_groups(effective_n)
        if n_groups == 0:
            # N<20 → UNDECIDABLE（规范 §3.4）
            return GroupProfile(
                n_groups=0,
                n_periods=0,
                dropped_periods=int(len(factor_values)),
                drop_reasons={'cross_section_too_narrow': int(len(factor_values))},
                status='UNDECIDABLE',
                warnings=warnings + [
                    f'截面宽度 {effective_n} < 20，按规范 §3.4 不分组；'
                    f'所有 {len(factor_values)} 期均标记为不可判定'
                ],
            )
    # 显式 n_groups 合法性
    if n_groups < 2:
        raise ValueError(f'n_groups 必须 >= 2，当前 = {n_groups}')

    group_labels = [f'G{g + 1}' for g in range(n_groups)]
    index = factor_values.index
    T = len(index)

    # ── 逐期分组 ──
    gr = pd.DataFrame(np.nan, index=index, columns=group_labels, dtype=float)
    gc = pd.DataFrame(0, index=index, columns=group_labels, dtype=int)
    drop_reasons: dict = {}

    def _bump(reason: str) -> None:
        drop_reasons[reason] = drop_reasons.get(reason, 0) + 1

    for t in index:
        f = factor_values.loc[t]
        r = future_returns.loc[t]
        valid = f.notna() & r.notna()
        n_valid = int(valid.sum())
        if n_valid < n_groups * min_per_group:
            _bump('too_few_valid')
            continue
        if n_groups > n_valid:
            raise ValueError(
                f'n_groups={n_groups} > 当期有效标的数 {n_valid}（期 {t}）；'
                f'请降低 n_groups 或检查输入'
            )

        # [新增] 2026-11-16 稳定降序：先按值降序，值相同保留原列顺序。
        #   依据：规范 §6.0 断言 2 —— np.argsort(-v, kind='stable') 保留并列原序。
        fv = f[valid].values
        rv = r[valid]
        order = np.argsort(-fv, kind='stable')
        syms = rv.index[order]

        # ties 检测：相邻值相等即跨组风险
        sorted_vals = fv[order]
        if np.any(np.diff(sorted_vals) == 0):
            warnings.append(f'{t}: 存在并列值，稳定排序可能影响组归属')

        # 等分（第 g 组取 [g*len/n, (g+1)*len/n)）
        period_broken = False
        for g in range(n_groups):
            lo = int(len(syms) * g / n_groups)
            hi = int(len(syms) * (g + 1) / n_groups)
            sel = syms[lo:hi]
            if len(sel) < min_per_group:
                _bump('group_too_small')
                period_broken = True
                break
            gr.loc[t, group_labels[g]] = float(rv[sel].mean())
            gc.loc[t, group_labels[g]] = int(len(sel))
        if period_broken:
            # 整期丢弃：清空已写入的部分，避免半期数据污染统计
            gr.loc[t, :] = np.nan
            gc.loc[t, :] = 0

    # ── 只保留有效期（任一组非 NaN 即视为有效；被丢弃的行整行 NaN）──
    valid_mask = gr.notna().all(axis=1)
    gr_valid = gr.loc[valid_mask]
    gc_valid = gc.loc[valid_mask]
    n_periods = int(valid_mask.sum())
    dropped_periods = int(T - n_periods)

    # ── 派生：ls_series / spread_mean / group_mean ──
    if n_periods > 0:
        ls_series = gr_valid['G1'] - gr_valid[f'G{n_groups}']
        spread_mean = float(ls_series.mean())
        group_mean = gr_valid.mean(axis=0)
    else:
        ls_series = pd.Series(dtype=float)
        spread_mean = float('nan')
        group_mean = pd.Series(np.nan, index=group_labels)

    return GroupProfile(
        group_returns=gr_valid,
        group_counts=gc_valid,
        group_mean=group_mean,
        group_stats=None,
        ls_series=ls_series,
        spread_mean=spread_mean,
        monotonicity=None,
        yearly=None,
        n_groups=n_groups,
        n_periods=n_periods,
        dropped_periods=dropped_periods,
        drop_reasons=drop_reasons,
        status='OK',
        warnings=warnings,
    )


# ============================================================
# monotonicity() —— 从分组结果算形状
# ============================================================

def monotonicity(group_df: pd.DataFrame) -> MonotonicityMetrics:
    """从分组收益计算单调性事实。

    Args:
        group_df: group_returns 产出的各组逐期收益（index=期, columns=['G1'..'Gn']）

    Returns:
        MonotonicityMetrics

    ⚠️ 不返回任何「分数」，不返回 pass/fail（规范 §2.2 第 8 条）
    """
    if group_df is None or len(group_df) == 0:
        return MonotonicityMetrics(
            n_periods=0,
            warnings=['group_df 为空，无法计算单调性'],
        )

    group_labels = list(group_df.columns)
    n_groups = len(group_labels)
    n_periods = len(group_df)
    warnings: list = []

    # [新增] 2026-11-16 expected_rank 方向：必须是 arange(n, 0, -1)。
    #   已验证：组均值递减 [3,2,1,0,-1] + arange(5,0,-1) → rho=+1.0 ✅
    #   若误写 arange(1, n+1) → rho=-1.0（方向反了）❌
    expected_rank = np.arange(n_groups, 0, -1)

    # ── pooled ──
    group_mean = group_df.mean(axis=0).values
    if np.std(group_mean) < 1e-12:
        # 截面常数（U 型的对称特例也会接近）：spearman 无定义
        pooled_spearman = 0.0
        warnings.append('组均值标准差近零，pooled_spearman 记为 0.0')
    else:
        pooled_spearman = float(stats.spearmanr(group_mean, expected_rank).statistic)
    sl = stats.linregress(np.arange(n_groups), group_mean)
    pooled_r2 = float(sl.rvalue ** 2)
    pooled_slope = float(sl.slope)

    # ── 逐期 ──
    def _row_rho(row: pd.Series) -> float:
        v = row.values
        if np.std(v) < 1e-12:
            return 0.0
        return float(stats.spearmanr(v, expected_rank).statistic)

    period_rho = group_df.apply(_row_rho, axis=1)

    # 同方向占比（用 pooled 符号定方向，不用绝对值）
    direction = np.sign(pooled_spearman) if pooled_spearman != 0 else 0.0
    period_positive_ratio = float((np.sign(period_rho) == direction).mean())

    # ── 相邻组差 ──
    adj_spreads: dict = {}
    adj_t: dict = {}
    adj_nw_t: dict = {}
    for g in range(n_groups - 1):
        label = f'G{g + 1}-G{g + 2}'
        s = group_df[f'G{g + 1}'] - group_df[f'G{g + 2}']
        adj_spreads[label] = float(s.mean())
        s_clean = s.dropna()
        if len(s_clean) >= 2 and s_clean.std(ddof=1) > 0:
            adj_t[label] = float(stats.ttest_1samp(s_clean, 0).statistic)
        else:
            adj_t[label] = float('nan')
        # 复用 utils.validate.tstat_with_nw，不重写（规范 §6.0 断言 1）
        nw = tstat_with_nw(s_clean.values)
        adj_nw_t[label] = float(nw['t_nw']) if np.isfinite(nw['t_nw']) else float('nan')

    return MonotonicityMetrics(
        pooled_spearman=pooled_spearman,
        pooled_r2=pooled_r2,
        pooled_slope=pooled_slope,
        period_spearman=period_rho,
        period_positive_ratio=period_positive_ratio,
        adjacent_spreads=pd.Series(adj_spreads),
        adjacent_t=pd.Series(adj_t),
        adjacent_nw_t=pd.Series(adj_nw_t),
        n_periods=n_periods,
        warnings=warnings,
    )


# ============================================================
# group_stats（对齐研报「十分组绩效」表格）
# ============================================================

def _group_stats(ret: pd.DataFrame, index: pd.DatetimeIndex,
                 warnings: list) -> pd.DataFrame:
    """各组统计表。

    列：['累积收益率','年化收益率','年化波动率','信息比率','月度胜率','最大回撤']

    ⚠️ 「信息比率」此处 = 年化收益 / 年化波动（**不是 Grinold IR**）
    ⚠️ 「月度胜率」此处 = 逐期 (ret>0) 占比（沿用研报列名）

    [已验证 2026-11-16] 年均期数推断（规范 §6.0 断言 3）：
      月频 → 12；周频 → 52；日频 → 252（**不能用日历日**，否则 500 交易日会算成 366）
    """
    n_per_year = _periods_per_year(index, warnings=warnings)
    years = len(ret) / n_per_year  # 用期数推算年数，不用日历日
    cum = (1 + ret).prod() - 1
    ann = (1 + ret).prod() ** (1.0 / years) - 1 if years > 0 else pd.Series(np.nan, index=ret.columns)
    vol = ret.std(ddof=1) * np.sqrt(n_per_year)
    ir = ann / vol.replace(0, np.nan)  # 除零防护：波动为 0 → NaN
    win = (ret > 0).mean()
    nav = (1 + ret).cumprod()
    mdd = (nav / nav.cummax() - 1).min()
    return pd.DataFrame({
        '累积收益率': cum,
        '年化收益率': ann,
        '年化波动率': vol,
        '信息比率': ir,
        '月度胜率': win,
        '最大回撤': mdd,
    })


# ============================================================
# yearly（分年度）
# ============================================================

def _yearly_table(gr: pd.DataFrame, mono: MonotonicityMetrics,
                  n_groups: int, warnings: list) -> Optional[pd.DataFrame]:
    """分年度组均值 + 首尾价差 + 单调性摘要。

    [新增] 2026-11-16 非 DatetimeIndex 时返回 None + warning（规范 §6.0 断言 7）。
    """
    if not isinstance(gr.index, pd.DatetimeIndex):
        warnings.append('index 非 DatetimeIndex，yearly=None')
        return None
    years = gr.index.year
    rows = []
    g_labels = [f'G{g + 1}' for g in range(n_groups)]
    expected_rank = np.arange(n_groups, 0, -1)
    for yr in sorted(set(years)):
        sub = gr.loc[years == yr]
        if len(sub) == 0:
            continue
        row = {g: float(sub[g].mean()) for g in g_labels}
        row['spread'] = float(sub['G1'].mean() - sub[f'G{n_groups}'].mean())
        gm = sub.mean(axis=0).values
        if np.std(gm) < 1e-12:
            row['pooled_spearman'] = 0.0
            row['pooled_r2'] = 0.0
        else:
            row['pooled_spearman'] = float(stats.spearmanr(gm, expected_rank).statistic)
            row['pooled_r2'] = float(stats.linregress(np.arange(n_groups), gm).rvalue ** 2)
        row['n_periods'] = int(len(sub))
        rows.append((yr, row))
    if not rows:
        return None
    df = pd.DataFrame([r for _, r in rows], index=[y for y, _ in rows])
    df.index.name = 'year'
    return df


# ============================================================
# group_profile() —— 一站式
# ============================================================

def group_profile(factor_values: pd.DataFrame,
                  future_returns: pd.DataFrame,
                  n_groups: Optional[int] = None,
                  min_per_group: int = 2,
                  min_periods: int = 30,
                  ) -> GroupProfile:
    """= group_returns + monotonicity + group_stats + yearly + 状态判定。

    Args:
        min_periods: 有效期数下限。低于此值 → status='UNDECIDABLE'
                     （默认 30，对齐 utils/ic/validator.py 的 min_days 默认；
                      规范 §10 决策 10 —— 与 ICValidator.min_days 一致）

    Returns:
        GroupProfile（所有字段填齐；status 由 min_periods 与 N<20 规则共同决定）
    """
    # ① 分组
    prof = group_returns(factor_values, future_returns,
                         n_groups=n_groups, min_per_group=min_per_group)
    if prof.status == 'UNDECIDABLE':
        # N<20 已被 group_returns 标 UNDECIDABLE，直接返回
        return prof

    # ② 单调性
    mono = monotonicity(prof.group_returns)
    prof.monotonicity = mono
    prof.warnings.extend(mono.warnings)

    # ③ group_stats（有效期 ≥ 2 且 index 为 DatetimeIndex 才能算）
    #   [修复] 2026-11-16 非日期索引时，_periods_per_year 需要 (index[-1]-index[0]).days
    #         会 AttributeError；按规范 §6.0 断言 7 的精神，失败必须可见且明确。
    #         ⇒ 非 DatetimeIndex 时 group_stats=None + warning，yearly=None + warning。
    is_dt_index = isinstance(prof.group_returns.index, pd.DatetimeIndex)
    if prof.n_periods < 2:
        prof.group_stats = None
        prof.warnings.append(f'n_periods={prof.n_periods} < 2，group_stats=None')
    elif not is_dt_index:
        prof.group_stats = None
        prof.warnings.append('index 非 DatetimeIndex，无法推断年均期数 → group_stats=None')
    else:
        stats_warns: list = []
        prof.group_stats = _group_stats(prof.group_returns, prof.group_returns.index,
                                        warnings=stats_warns)
        prof.warnings.extend(stats_warns)

    # ④ yearly
    yearly_warns: list = []
    prof.yearly = _yearly_table(prof.group_returns, mono, prof.n_groups,
                                warnings=yearly_warns)
    prof.warnings.extend(yearly_warns)

    # ⑤ 状态判定（min_periods）
    if prof.n_periods < min_periods:
        prof.status = 'UNDECIDABLE'
        prof.warnings.append(
            f'n_periods={prof.n_periods} < min_periods={min_periods} → UNDECIDABLE'
        )
    else:
        prof.status = 'OK'
    return prof