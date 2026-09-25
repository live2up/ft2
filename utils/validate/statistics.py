# -*- coding: utf-8 -*-
"""
ft2/utils/validate/statistics.py — 统计严谨性检查（通用层）
================================================================================

**定位**：任何"从数据里挑出一个看起来有效的信号"的场景，都需要这层检查。
          它**不含领域知识**（不需要知道信号从哪个假设推出来），纯统计。

**与 utils/ic 的分工**
    utils/ic        —— IC 类检验的口径统一（IC/ICIR/衰减/分年度）
    本模块          —— 检验的**严谨性**（样本量 / 多重比较 / 安慰剂 / 自相关）
    两者独立、可叠加：先过 utils/ic 的口径，再用本模块查严谨性。

**铁律（与 utils/ic 一致）**
    本模块是**检验**，不是搜索目标。
    ❌ 禁止出现在 GP/MCTS 的适应度路径上。
    理由：判据一旦进入目标函数，搜索器就会学会讨好它，
          "看起来稳健"会被搜出来替代"真稳健"。
    已有证据：Granger 作 GP 门禁与样本外 SR 稳健负相关（见项目记忆）。

**设计约束**
    1. 纯函数、无状态 —— 输入数组，输出 dict；不读全局、不写文件
    2. 三态可分辨 —— passed∈{True, False}，另有 warnings 说明"为何不可判定"
    3. 强制报告三件套 —— 样本量 / 检验次数 / 临界值依据
    4. 不吞异常 —— 无法判定时返回 passed=False + 明确原因，绝不静默通过

来源：team_test1 exp1/01-f 自审诊断（2026-09-21）
      起因：01-d 的"缩量上涨更强 (t=−2.07)"是假象，由每层 1 个行业 + 无多重比较校正造成。
"""
import numpy as np
from scipy import stats

__all__ = [
    'newey_west_se',
    'tstat_with_nw',
    'check_sample_adequacy',
    'check_multiple_comparison',
    'check_placebo_threshold',
    'check_autocorrelation',
    'calibrated_threshold',
    # 常量
    'MIN_PER_LAYER_DEFAULT',
    'PLACEBO_N_DEFAULT',
]

# ── 默认阈值 ──
MIN_PER_LAYER_DEFAULT = 4        # 分层时每层每日最少标的数
PLACEBO_N_DEFAULT = 200          # 安慰剂模拟次数下限（<200 时经验分位不稳定）
MIN_T_FOR_NW = 20                # 少于该样本量不做 NW 校正（方差估计不可靠）


# ═══════════════════════════════════════════════════════════════
# 内部工具
# ═══════════════════════════════════════════════════════════════

def _res(passed, metrics, message, warnings=None, undecidable=False):
    """统一返回结构。

    [纪律] undecidable=True 表示"数据不足以判定"，与"判定为不通过"区分。
           调用方必须能分辨这两种情况（见项目铁律：缺陷隐身器）。
    """
    return {
        'passed': bool(passed),
        'undecidable': bool(undecidable),
        'metrics': dict(metrics),
        'message': str(message),
        'warnings': list(warnings or []),
    }


def _as_2d(a, name='array'):
    arr = np.asarray(a, dtype=float)
    if arr.ndim != 2:
        raise ValueError(f'{name} 必须是 (T, N) 二维数组，当前 ndim={arr.ndim}')
    return arr


def _default_nw_lag(T):
    """Newey-West (1994) 经验规则：lag = floor(4*(T/100)^(2/9))"""
    return int(np.floor(4 * (T / 100.0) ** (2.0 / 9.0)))


# ═══════════════════════════════════════════════════════════════
# 基础统计：自相关稳健的标准误
# ═══════════════════════════════════════════════════════════════

def newey_west_se(x, lag=None):
    """Newey-West HAC 标准误（Bartlett 核）。

    Args:
        x: 一维时间序列（如日收益差序列）
        lag: 滞后阶数；None → 经验规则

    Returns:
        (se, lag) —— se 为 nan 表示样本不足或方差非正
    """
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    T = x.size
    if T < MIN_T_FOR_NW:
        return np.nan, 0
    if lag is None:
        lag = _default_nw_lag(T)
    e = x - x.mean()
    s = (e @ e) / T
    for j in range(1, lag + 1):
        w = 1.0 - j / (lag + 1.0)          # Bartlett 核
        s += 2.0 * w * (e[j:] @ e[:-j]) / T
    if s <= 0:
        return np.nan, lag
    return np.sqrt(s / T), lag


def tstat_with_nw(x, lag=None):
    """同时给出朴素 t 与 Newey-West t。

    [为什么需要] 因子由滚动窗口构造 → 日间残差自相关 → 朴素 t 有偏。
                 但实测偏差通常 <10%，故**不是最优先的校正项**，
                 仍需报告以便判断。

    Returns:
        dict(mean, t_naive, t_nw, lag, n, se_naive, se_nw)
    """
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < MIN_T_FOR_NW:
        return {'mean': np.nan, 't_naive': np.nan, 't_nw': np.nan,
                'lag': 0, 'n': n, 'se_naive': np.nan, 'se_nw': np.nan}
    mu = x.mean()
    sd = x.std(ddof=1)
    se_naive = sd / np.sqrt(n) if sd > 0 else np.nan
    se_nw, lag = newey_west_se(x, lag=lag)
    return {
        'mean': float(mu),
        't_naive': float(mu / se_naive) if se_naive and se_naive > 0 else np.nan,
        't_nw': float(mu / se_nw) if se_nw and se_nw > 0 else np.nan,
        'lag': int(lag), 'n': int(n),
        'se_naive': float(se_naive), 'se_nw': float(se_nw),
    }


# ═══════════════════════════════════════════════════════════════
# G. 样本量检查
# ═══════════════════════════════════════════════════════════════

def check_sample_adequacy(panel, mask=None, layers=None, min_cross=8,
                          min_per_layer=MIN_PER_LAYER_DEFAULT,
                          min_ratio=0.5, max_short_ratio=0.05, name='panel'):
    """样本量三重检查（抓 01-d 的 P1/P2 缺陷）。

    三个问题一次查完：
      ① 截面够不够 —— 每日有效标的数（掩码是否砍太狠）
      ② 层够不够   —— 每层每日标的数（1 个标的代表一层 = 噪声）
      ③ 天数够不够 —— 可用天数占比

    Args:
        panel: (T, N) 待分层/检验的变量
        mask:  (T, N) bool 条件掩码（None = 不筛）；**这是 01-d 的坑所在**
        layers: int（要分几层）或 None（不分层，跳过②）
        min_cross: 每日最少有效标的数
        min_per_layer: 每层每日最少标的数（layers 不为 None 时生效）
        min_ratio: 可用天数占比下限
        max_short_ratio: "某层标的数不足"的天数占比上限
        name: 变量名

    Returns:
        dict，含 metrics: usable_days / usable_ratio / median_cross_n /
             p5_cross_n / median_layer_n / min_layer_p5 /
             frac_days_layer_short / mask_attrition
    """
    F = _as_2d(panel, name)
    T, N = F.shape
    m = np.isfinite(F)
    if mask is not None:
        mk = np.asarray(mask, dtype=bool)
        if mk.shape != F.shape:
            raise ValueError(f'mask 形状 {mk.shape} 与 panel {F.shape} 不符')
        m = m & mk

    base_count = int(np.isfinite(F).sum())
    kept_count = int(m.sum())
    attrition = 1.0 - kept_count / base_count if base_count else np.nan

    cross_n, min_layer, n_used, n_short = [], [], 0, 0
    for t in range(T):
        row = m[t, :]
        n = int(row.sum())
        if n < min_cross:
            continue
        n_used += 1
        cross_n.append(n)
        if layers:
            fv = F[t, :][row]
            if np.unique(fv).size == 1:      # 截面常数 → 无法分层
                n_short += 1
                min_layer.append(0)
                continue
            rk = stats.rankdata(fv, method='average')
            lay = np.minimum((rk - 1) / (len(rk) / layers),
                             layers - 1).astype(int)
            mn = min(int((lay == g).sum()) for g in range(layers))
            min_layer.append(mn)
            if mn < min_per_layer:
                n_short += 1

    if n_used == 0:
        return _res(False, {'usable_days': 0, 'mask_attrition': float(attrition)},
                    f'[样本量] {name}: 无有效日（min_cross={min_cross} 下全被过滤）',
                    ['掩码过严或变量全 NaN'], undecidable=False)

    cross_n = np.asarray(cross_n)
    usable_ratio = n_used / T
    ok_usable = usable_ratio >= min_ratio

    metrics = {
        'n_assets': int(N), 'n_periods': int(T),
        'usable_days': int(n_used), 'usable_ratio': float(usable_ratio),
        'median_cross_n': int(np.median(cross_n)),
        'p5_cross_n': int(np.percentile(cross_n, 5)),
        'mask_attrition': float(attrition),
    }
    warns = []

    if not ok_usable:
        warns.append(f'可用天数占比 {usable_ratio * 100:.1f}% < {min_ratio * 100:.0f}%')
    if np.median(cross_n) < N * 0.75:
        warns.append(f'截面中位仅 {int(np.median(cross_n))}/{N}（掩码削减 '
                     f'{attrition * 100:.1f}%）—— 条件掩码已破坏截面完整性，'
                     f'"先筛后分层"会让每层样本骤降')

    ok_layer = True
    if layers:
        min_layer = np.asarray(min_layer)
        frac_short = n_short / n_used
        metrics.update({
            'n_layers': int(layers),
            'median_layer_n': float(np.median(cross_n) / layers),
            'min_layer_p5': int(np.percentile(min_layer, 5)),
            'frac_days_layer_short': float(frac_short),
        })
        ok_layer = frac_short <= max_short_ratio
        if not ok_layer:
            warns.append(f'{frac_short * 100:.1f}% 的交易日的某层标的数 < '
                         f'{min_per_layer} —— 层均值被少数标的代表，'
                         f't 统计量会被系统性放大（01-d 即此坑）')

    passed = ok_usable and ok_layer
    parts = [f'{n_used}/{T} 日可用 ({usable_ratio * 100:.1f}%)',
             f'截面中位 {int(np.median(cross_n))}']
    if layers:
        parts.append(f'每层中位 {np.median(cross_n) / layers:.1f}，'
                     f'最少 P5={int(np.percentile(min_layer, 5))}')
    return _res(passed, metrics,
                f'[样本量] {name}: ' + '，'.join(parts), warns)


# ═══════════════════════════════════════════════════════════════
# H. 多重比较校正
# ═══════════════════════════════════════════════════════════════

def check_multiple_comparison(t_stats, labels=None, alpha=0.05, df=None,
                              name='tests'):
    """多重比较校正（抓 01-d 的 P3 缺陷）。

    [为什么需要] 只要在同一批数据上看了 k 次，族错误率 = 1-(1-α)^k。
                 01-d 在三窗口 × 五层上看了至少 6~15 次，却按单次 α=0.05 判读。
                 实测结果：6 次检验中无一项通过校正。

    Args:
        t_stats: t 统计量列表
        labels:  对应名称（报告用）
        alpha:   族错误率
        df:      自由度；None → 正态近似
        name:    报告用名

    Returns:
        dict，含 pvals / sig_bonf / sig_bh / bh_thresholds / alpha_bonf
    """
    ts = np.asarray(t_stats, dtype=float)
    keep = np.isfinite(ts)
    dropped = int((~keep).sum())
    ts = ts[keep]
    m = ts.size
    if m == 0:
        return _res(False, {}, f'[{name}] 无有效 t 统计量', undecidable=True)
    labels = list(labels or [f'#{i}' for i in range(m)])
    if len(labels) != m:
        labels = [f'#{i}' for i in range(m)]

    if df is None:
        ps = 2 * (1 - stats.norm.cdf(np.abs(ts)))
    else:
        ps = 2 * (1 - stats.t.cdf(np.abs(ts), int(df)))

    a_bonf = alpha / m
    bonf_sig = ps < a_bonf

    order = np.argsort(ps)
    bh_th = (np.arange(1, m + 1) / m) * alpha
    bh_sig = np.zeros(m, dtype=bool)
    for i in range(m - 1, -1, -1):
        if ps[order[i]] <= bh_th[i]:
            bh_sig[order[:i + 1]] = True
            break
    th_full = np.full(m, np.nan)
    th_full[order] = bh_th

    passed = bool(bonf_sig.any() or bh_sig.any())
    warns = []
    if not passed:
        warns.append(f'{m} 次检验中**无一项**通过多重比较校正 —— '
                     f'未校正时的"显著"极可能是族错误率膨胀的产物')
    if dropped:
        warns.append(f'{dropped} 个 t 统计量为 NaN，已剔除（不计入检验次数）')

    return _res(passed, {
        'n_tests': int(m), 'n_dropped': dropped, 'alpha': float(alpha),
        'alpha_bonf': float(a_bonf),
        'n_sig_uncorrected': int((ps < alpha).sum()),
        'n_sig_bonf': int(bonf_sig.sum()), 'n_sig_bh': int(bh_sig.sum()),
        'pvals': [float(v) for v in ps],
        'labels': labels,
        'sig_bonf': bonf_sig.tolist(), 'sig_bh': bh_sig.tolist(),
        'bh_thresholds': [float(v) for v in th_full],
    }, f'[{name}] {m} 次检验：未校正显著 {int((ps < alpha).sum())} 项，'
       f'Bonferroni(α={a_bonf:.4f}) {int(bonf_sig.sum())} 项，'
       f'BH {int(bh_sig.sum())} 项', warns)


# ═══════════════════════════════════════════════════════════════
# I. 安慰剂校准
# ═══════════════════════════════════════════════════════════════

def check_placebo_threshold(returns, n_sim=PLACEBO_N_DEFAULT, mask=None,
                            layers=5, min_per_layer=MIN_PER_LAYER_DEFAULT,
                            min_cross=8, alpha=0.05, seed=20260921,
                            t_crit_naive=2.0, name='placebo'):
    """安慰剂校准：用**打乱时序的真实收益**测本流程的假阳性率与经验临界值。

    [为什么需要] 教科书阈值 1.96 假设独立同分布。但"分层 + 条件掩码 + 小样本层"
                 这套流程的实际噪声特性与之不符 —— 必须自己校准。
                 01-d 实测 |t|>2 的假阳性率为 6~8%（名义 5%）。

    [设计要点]
        安慰剂 = 噪声因子 × **打乱时序的真实收益**
        ✅ 保留收益的边际分布（真实数据的厚尾、波动聚集被保留）
        ❌ 破坏"因子 → 收益"的任何真实联系
        ⚠️ 注意：不要用"噪声因子 × 真实收益"（因子分布不真实，会高估假阳性率）
                也不要让因子当收益（恒等式，t → ∞）

    [不覆盖什么] 本检查不覆盖"真实数据的残差自相关"——那由 Newey-West 覆盖。
                 两者互补，都要做。

    Args:
        returns: (T, N) 收益面板（**必须**；次日收益或持有期收益）
        n_sim:   模拟次数（<200 时经验分位不稳定，会报警）
        mask:    (T, N) bool，与主检验相同的条件掩码（保持流程一致）
        layers:  层数；None → 不分层，做普通截面 IC 的安慰剂
        seed:    随机种子（保证可复现）

    Returns:
        dict，含 fp_rate / crit_95 / crit_99 / n_sim
    """
    R = _as_2d(returns, name='returns')
    T, N = R.shape
    rng = np.random.default_rng(seed)

    m_ret = np.isfinite(R)
    if mask is not None:
        mk = np.asarray(mask, dtype=bool)
        if mk.shape != R.shape:
            raise ValueError(f'mask 形状 {mk.shape} 与 returns {R.shape} 不符')
        m_ret = m_ret & mk

    min_valid = max(min_cross, (layers or 1) * min_per_layer)
    ts = []
    n_skipped = 0

    for _ in range(int(n_sim)):
        # ① 打乱每个标的的收益时序
        R_perm = np.full_like(R, np.nan)
        for j in range(N):
            col = R[:, j]
            ok = np.isfinite(col)
            if ok.sum() < MIN_T_FOR_NW:
                continue
            tmp = np.full(T, np.nan)
            tmp[ok] = rng.permutation(col[ok])
            R_perm[:, j] = tmp
        # ② 噪声因子
        Fn = rng.standard_normal((T, N))
        # ③ 跑与主检验相同的流程
        if layers:
            hi, lo = [], []
            for t in range(T):
                m = m_ret[t, :] & np.isfinite(Fn[t, :]) & np.isfinite(R_perm[t, :])
                n = int(m.sum())
                if n < min_valid:
                    continue
                fv, rv = Fn[t, :][m], R_perm[t, :][m]
                if np.unique(fv).size == 1:
                    continue
                rk = stats.rankdata(fv, method='average')
                lay = np.minimum((rk - 1) / (len(rk) / layers),
                                 layers - 1).astype(int)
                if min(int((lay == g).sum()) for g in range(layers)) < min_per_layer:
                    continue
                hi.append(rv[lay == layers - 1].mean())
                lo.append(rv[lay == 0].mean())
            d = np.asarray(hi) - np.asarray(lo)
        else:
            ics = []
            for t in range(T):
                m = m_ret[t, :] & np.isfinite(Fn[t, :]) & np.isfinite(R_perm[t, :])
                if int(m.sum()) < min_valid:
                    continue
                fv, rv = Fn[t, :][m], R_perm[t, :][m]
                if np.unique(fv).size == 1:
                    continue
                ic = stats.spearmanr(fv, rv).statistic
                if np.isfinite(ic):
                    ics.append(ic)
            d = np.asarray(ics)

        if d.size < MIN_T_FOR_NW or d.std(ddof=1) == 0:
            n_skipped += 1
            continue
        ts.append(d.mean() / (d.std(ddof=1) / np.sqrt(d.size)))

    ts = np.asarray(ts)
    if ts.size < 20:
        return _res(False, {'n_sim': int(ts.size), 'n_skipped': n_skipped},
                    f'[{name}] 有效模拟仅 {ts.size} 次（<20），无法校准',
                    ['样本过短或掩码过严导致大部分模拟无法计算'],
                    undecidable=True)

    fp_nominal = float((np.abs(ts) > t_crit_naive).mean())
    crit_95 = float(np.percentile(np.abs(ts), (1 - alpha) * 100))
    crit_99 = float(np.percentile(np.abs(ts), 99))
    passed = fp_nominal <= alpha * 1.5      # 允许 50% 相对偏差
    warns = []
    if not passed:
        warns.append(f'实测假阳性率 {fp_nominal * 100:.2f}% 显著高于名义 '
                     f'{alpha * 100:.0f}% —— 判定阈值应改用经验值 '
                     f'{crit_95:.3f}（而非教科书 1.96）')
    if n_sim < PLACEBO_N_DEFAULT:
        warns.append(f'模拟次数 {int(n_sim)} < {PLACEBO_N_DEFAULT}，'
                     f'经验分位不稳定（建议 ≥{PLACEBO_N_DEFAULT}）')

    return _res(passed, {
        'n_sim': int(ts.size), 'n_skipped': n_skipped,
        'fp_rate_at_2': fp_nominal, 'fp_rate_at_2.58': float((np.abs(ts) > 2.58).mean()),
        'crit_95': crit_95, 'crit_99': crit_99,
        'crit_naive': float(t_crit_naive),
        'mean_abs_t': float(np.abs(ts).mean()),
    }, f'[{name}] {int(ts.size)} 次安慰剂：|t|>{t_crit_naive} 假阳性率 '
       f'{fp_nominal * 100:.2f}%（名义 {alpha * 100:.0f}%），'
       f'经验临界值 95%={crit_95:.3f} / 99%={crit_99:.3f}', warns)


# ═══════════════════════════════════════════════════════════════
# 辅助：自相关诊断（判断是否需要 NW 校正）
# ═══════════════════════════════════════════════════════════════

def check_autocorrelation(series, max_lag=10, name='series'):
    """诊断残差自相关强度，判断 NW 校正的必要性。

    [用途] 如果自相关很弱，NW 与朴素 t 几乎相同，可省去校正。
           实测本类因子的偏差通常 <10%，故这是**低优先级**检查项。

    Returns:
        dict，含 acf（前 max_lag 阶）、lag1_abs、suggest_nw
    """
    x = np.asarray(series, dtype=float)
    x = x[np.isfinite(x)]
    T = x.size
    if T < MIN_T_FOR_NW:
        return _res(False, {'n': int(T)}, f'[自相关] {name}: 样本不足',
                    undecidable=True)
    e = x - x.mean()
    denom = e @ e
    if denom <= 0:
        return _res(False, {'n': int(T)}, f'[自相关] {name}: 序列为常数',
                    undecidable=True)
    acf = [float((e[j:] @ e[:-j]) / denom) for j in range(1, min(max_lag, T - 1) + 1)]
    lag1 = acf[0] if acf else 0.0
    # 经验判据：|lag1| > 0.2 时建议做 NW
    suggest = abs(lag1) > 0.2
    warns = []
    if suggest:
        warns.append(f'lag-1 自相关 {lag1:+.3f}（|ρ|>0.2）→ 建议同时报告 NW t')
    return _res(True, {
        'n': int(T), 'acf': acf, 'lag1': lag1,
        'sum_abs_acf': float(np.sum(np.abs(acf))), 'suggest_nw': bool(suggest),
    }, f'[自相关] {name}: lag-1 = {lag1:+.3f}，'
       f'前{len(acf)}阶 |ρ| 均值 {np.mean(np.abs(acf)):.3f}', warns)


def calibrated_threshold(placebo_result, fallback=2.0):
    """从安慰剂结果取校准阈值（供判定使用）。

    [纪律] 所有判定必须用校准阈值，不用教科书 1.96。
    """
    if not placebo_result or 'metrics' not in placebo_result:
        return float(fallback)
    v = placebo_result['metrics'].get('crit_95')
    return float(v) if v else float(fallback)
