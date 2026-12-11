# -*- coding: utf-8 -*-
"""
core/regression_test.py — 账户层回归测试
=========================================
[新增] 2026-10-08 首建（此前 core/ 零入库测试，regression_test 仅存在于
utils/ast、utils/gp、utils/search）。随"sizing nav 口径统一"修复（P1）建立，
锁定三类行为：

  G1  fast/full NAV parity —— order_percent / order_target_percent /
      _order_percent_future 的 sizing 基准统一为实时 nav（_nav_for_sizing）
      后，两模式必须逐日一致。修复前 250 日多品种有费率轮动场景
      210/251 天净值有偏差（max 0.171%），根因 = full 用滞后 1 bar 的
      快照 nav sizing、fast 用实时 nav（证据：tmp/probe_sizing_inputs_20261008.py）。
      覆盖股票（小场景/轮动）与期货口径（account_type='futures' 1:1 合约）两分支。
  G2  AccountManager.get_account() 快照视图契约不变 —— 修复只动 sizing
      内部基准，对外查询语义（滞后 ≥1 bar 的快照反查）必须原样保留。
  G3  空仓首笔 percent 下单不受影响 —— 空仓时实时 nav == balance ==
      旧快照 nav，两模式本就一致（回归保护：修复不得改变首笔建仓）。
  G4  品种分类 golden —— 有序正则表 + 特殊代码表；[新增] 2026-12-11 锁定
      880/881 通达信指数识别，并固化 110xxx/128xxx 仍判 etf 的历史口径。
  G5  指数/期货交易单位恒 1 —— [修复] 2026-12-11 全局 lot_size=100 不再
      套到指数上（此前 881/880 被按股票 100 股整手，指数池回测被卡死）。

运行：python core/regression_test.py（纯 assert，无 pytest 依赖；全绿打印 PASS）
"""

# ────────────────────────────────────────────────────────────────────────
# [订正] 2026-11-16 施工前基线核验（详见 kimi修复提示词.md §1；复现脚本
#   tmp/_baseline_before_fix.py，基线存档 tmp/output/_baseline_*.csv）
#   ① 纯多头加仓（非空 0.5→1.0）旧逻辑**已计费**（buy 分支，实测费 150），
#      真正漏费 = 空仓建仓 + 空头平仓；
#   ② 空翻多应收 600（买平空 300 + 买开多 300），非 2600；旧逻辑实测已对；
#   ③ 调仓调度实为四份（core/v61/v6/pms），pms 返回 resample **周期标签**
#      而非交易日 —— 根因是 pms 取 `.index`，core 取 Series **值**
#      （`for d in rebalance_series`），不是"pandas .last() 返回位置"；
#      实测 core 的 W 与 pms 的 ISO 周 W 逐日一致（差集 0）；
#   ④ utils/ic 只产正权重，当前分组统计不受融券成本影响；
#   ⑤ account 融券利息按本金台账（principal×rate×days/360），非持仓市值；
#   ⑥ 净值首值不可套 _is_zero（1e-16 是合法净值，[1e-16,1.2e-16,0.9e-16]
#      实测正确算出 -10% / MDD -25%）。
#   ⑦ 补充实测：零首值时 ulcer_index 产出 NaN 且单日触发 9 条 RuntimeWarning；
#      含 NaN 序列的 return_rate 仍给出确定数值（静默算错），一并纳入 P6。
# ────────────────────────────────────────────────────────────────────────

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import numpy as np

from core.engine import Engine
from core.storage import context
from core.account import AccountManager, OrderSide, PositionEffect, PositionSide
from core.symbol_classifier import classify_symbol, explain_symbol

FEE = {'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0}


def _mk_dates(n):
    return pd.date_range('2024-01-01', periods=n, freq='B')


def _mk_df(dates, close0, drift, vol, seed):
    rng = np.random.RandomState(seed)
    ret = rng.normal(drift, vol, len(dates))
    close = close0 * np.exp(np.cumsum(ret))
    return pd.DataFrame({'eob': dates, 'open': close, 'high': close * 1.01,
                         'low': close * 0.99, 'close': close, 'volume': 1e6})


def _run(mode, strategy_cls, data, dates, engine_kwargs=None):
    """跑一遍回测，返回 (daily_assets_dict[date] -> nav, 账户对象快照列表)"""
    engine = Engine(init_cash=1e6, fee_config=FEE, **(engine_kwargs or {}))
    context.mode = 'backtest'
    for s in data:
        context.subscribe(s, '1d', count=30)
        engine.add_data(s, '1d', data[s].copy())
    if mode == 'full':
        engine.run(strategy_cls, dates[0], dates[-1])
        return dict(engine.account.daily_assets) if hasattr(engine.account, 'daily_assets') \
            else _snapshots_to_daily(engine.account.snapshots), engine.account
    analyzer = engine.run_fast(strategy_cls(), dates[0], dates[-1])
    return dict(analyzer.daily_assets), None


def _snapshots_to_daily(snapshots):
    """full 模式无 daily_assets —— 从快照聚合成 {date: nav}（对齐 analyzer 口径）"""
    out = {}
    for s in snapshots:
        d = pd.Timestamp(s.created_at).date()
        out[d] = s.nav          # 同日多 bar 取最后一条（与 fast 的 mark 覆盖语义一致）
    return out


# ────────────────────────────────────────────────────────────────────────
# G3 + G1（小场景）：T0 买 50%，T1 涨 10% 后再买 50%
# 修复前：full 第二笔 45434 股（滞后 nav sizing）/ fast 45440 股（实时 nav + 截断）
# ────────────────────────────────────────────────────────────────────────

def test_sizing_parity_small():
    dates = _mk_dates(3)
    df = pd.DataFrame({'eob': dates, 'open': [10., 11., 11.], 'high': [10., 11., 11.],
                       'low': [10., 11., 11.], 'close': [10., 11., 11.], 'volume': [1e6] * 3})
    vols = {}

    class S:
        def on_bar(self, ctx, bars):
            acct = ctx.account
            key = acct.__class__.__name__
            if ctx.now.date() == dates[0].date():
                # [修复] 2026-10-08（code review Minor-2/4a）：首笔成交量也纳入断言
                #   —— 兑现 G3"空仓首笔不受影响"的宣称，且防两模式同败的空洞通过
                r = acct.order_percent('600000.SH', 0.5, OrderSide.Buy,
                                       position_effect=PositionEffect.Open)
                vols[(key, 'first')] = r[0]['filled_volume'] if r else 0
            elif ctx.now.date() == dates[1].date():
                r = acct.order_percent('600000.SH', 0.5, OrderSide.Buy,
                                       position_effect=PositionEffect.Open)
                vols[(key, 'second')] = r[0]['filled_volume'] if r else 0

    for mode in ('full', 'fast'):
        _run(mode, S, {'600000.SH': df}, dates)
    for step in ('first', 'second'):
        f, s = vols[('AccountManager', step)], vols[('FastAccount', step)]
        assert f > 0, f'下单静默失败（{step} 笔成交量为 0，两模式同败 → 测试空洞）'
        assert f == s, (
            f'G1 sizing parity 破坏：{step} 笔 full {f} 股 != fast {s} 股'
            f'（sizing 基准口径分叉）')


# ────────────────────────────────────────────────────────────────────────
# G1（大场景）：3 品种每 10 日动量轮动、有费率 —— 逐日 NAV 必须一致
# ────────────────────────────────────────────────────────────────────────

def test_rotation_parity():
    dates = _mk_dates(250)
    data = {'600000.SH': _mk_df(dates, 10., 0.001, 0.02, 7),
            '600001.SH': _mk_df(dates, 20., 0.000, 0.015, 8),
            '600002.SH': _mk_df(dates, 30., -0.0005, 0.010, 9)}
    syms = list(data)
    closes = {s: data[s]['close'].values for s in syms}
    state = {'idx': 0}

    class Rot:
        def on_bar(self, ctx, bars):
            idx = state['idx']
            state['idx'] += 1
            if idx < 20 or idx % 10 != 0:
                return
            acct = ctx.account
            mom = {s: closes[s][idx] / closes[s][idx - 20] - 1 for s in syms}
            best = max(mom, key=mom.get)
            for s in syms:
                if acct.get_position(s) and s != best:
                    acct.order_percent(s, 1.0, OrderSide.Sell,
                                       position_effect=PositionEffect.Close)
            if not acct.get_position(best):
                acct.order_percent(best, 1.0, OrderSide.Buy,
                                   position_effect=PositionEffect.Open)

    state['idx'] = 0
    full_daily, _ = _run('full', Rot, data, dates)
    state['idx'] = 0
    fast_daily, _ = _run('fast', Rot, data, dates)

    assert set(full_daily) == set(fast_daily), "full/fast 净值日期集合不一致"
    max_abs = max(abs(full_daily[d] - fast_daily[d]) for d in full_daily)
    assert max_abs <= 0.01, (
        f"G1 轮动 parity 破坏：{len(full_daily)} 天中最大净值偏差 {max_abs:.4f} 元"
        f"（sizing 口径分叉 → 路径分叉不可自愈）")


# ────────────────────────────────────────────────────────────────────────
# G1（期货口径）[新增] 2026-10-08（code review Important-2）：
# account_type='futures' + 1:1 合约规格 —— percent 开仓 + target 调仓/平仓
# 全链路 sizing parity，覆盖 _calc_nav_realtime 的期货 fpnl 分支。
# 注：平仓走 order_target_*（percent-of-nav 语义不适合平仓，AI.md §2.1 硬约束①）
# ────────────────────────────────────────────────────────────────────────

def test_futures_parity():
    dates = _mk_dates(5)
    closes = [10., 11., 12., 11., 11.]
    df = pd.DataFrame({'eob': dates, 'open': closes, 'high': [c * 1.01 for c in closes],
                       'low': [c * 0.99 for c in closes], 'close': closes,
                       'volume': [1e6] * 5})
    vols = {}

    class Fut:
        def on_bar(self, ctx, bars):
            acct = ctx.account
            key = acct.__class__.__name__
            d = ctx.now.date()
            if d == dates[1].date():
                r = acct.order_percent('IF2609.CFE', 0.5, OrderSide.Buy,
                                       position_effect=PositionEffect.Open)
                vols[(key, 'open')] = r[0]['filled_volume'] if r else 0
            elif d == dates[2].date():
                r = acct.order_target_percent('IF2609.CFE', 0.3, PositionSide.Long)
                vols[(key, 'adjust')] = sum(x['filled_volume'] for x in r)
            elif d == dates[3].date():
                r = acct.order_target_volume('IF2609.CFE', 0, PositionSide.Long)
                vols[(key, 'close')] = sum(x['filled_volume'] for x in r)
                vols[(key, 'left')] = sum(p['volume'] for p in
                                          acct.get_position('IF2609.CFE'))

    kw = {'account_type': 'futures',
          'future_config': {'default_multiplier': 1, 'default_margin_ratio': 1.0}}
    full_daily, _ = _run('full', Fut, {'IF2609.CFE': df}, dates, engine_kwargs=kw)
    fast_daily, _ = _run('fast', Fut, {'IF2609.CFE': df}, dates, engine_kwargs=kw)

    for step in ('open', 'adjust', 'close'):
        f, s = vols[('AccountManager', step)], vols[('FastAccount', step)]
        assert f > 0, f'期货 {step} 成交量为 0（下单失败，测试空洞）'
        assert f == s, f'G1 期货 sizing parity 破坏：{step} 笔 full {f} != fast {s}'
    assert vols[('AccountManager', 'left')] == 0, 'full 平仓后仍有残留持仓'
    assert vols[('FastAccount', 'left')] == 0, 'fast 平仓后仍有残留持仓'
    assert set(full_daily) == set(fast_daily), 'full/fast 净值日期集合不一致'
    max_abs = max(abs(full_daily[d] - fast_daily[d]) for d in full_daily)
    assert max_abs <= 0.01, f'G1 期货 NAV parity 破坏：max {max_abs:.4f} 元'


# ────────────────────────────────────────────────────────────────────────
# G2：full 的 get_account() 快照视图契约不变（下单后仍返回交易前快照）
#     fast 的 get_account() 实时语义同样锁定（下单后 nav 立即变化）
# ────────────────────────────────────────────────────────────────────────

def test_snapshot_view_contract():
    dates = _mk_dates(3)
    df = pd.DataFrame({'eob': dates, 'open': [10., 11., 11.], 'high': [10., 11., 11.],
                       'low': [10., 11., 11.], 'close': [10., 11., 11.], 'volume': [1e6] * 3})
    cap = {}

    class S:
        def on_bar(self, ctx, bars):
            acct = ctx.account
            if ctx.now.date() == dates[1].date():
                nav_before = acct.get_account()['nav']
                acct.order_percent('600000.SH', 0.5, OrderSide.Buy,
                                   position_effect=PositionEffect.Open)
                cap[acct.__class__.__name__] = {
                    'before': nav_before,
                    'after': acct.get_account()['nav'],
                    'keys': set(acct.get_account().keys()),
                }

    _run('full', S, {'600000.SH': df}, dates)
    _run('fast', S, {'600000.SH': df}, dates)

    f, s = cap['AccountManager'], cap['FastAccount']
    # full：快照视图 —— 下单不影响本 bar 的 get_account 返回（滞后 ≥1 bar）
    assert f['after'] == f['before'], (
        f"G2 契约破坏：full 下单后 get_account nav 从 {f['before']} 变为 {f['after']}"
        f"（快照视图语义不应改变）")
    # fast：实时语义 —— 下单后 nav 立即反映成交
    assert s['after'] != s['before'], (
        "G2 契约破坏：fast 下单后 get_account nav 未变化（实时语义不应改变）")
    # 接口面：full 12 键 / fast 2 键
    assert len(f['keys']) >= 12, f"full get_account 键数异常：{len(f['keys'])}"
    assert s['keys'] == {'balance', 'nav'}, f"fast get_account 键面异常：{s['keys']}"


# ────────────────────────────────────────────────────────────────────────
# [新增] 2026-11-16 《回测框架修复.md》T1/T2/T3：vector、analyzer、频率兼容。
# 断言使用解析解或独立理论费用，避免只检查“能运行”或“结果非空”。
# ────────────────────────────────────────────────────────────────────────

class _TestScheduler:
    """测试用显式调仓日调度器；记录引擎实际传入的交易日序列。"""

    def __init__(self, dates):
        self._dates = list(dates)
        self.received = None

    def generate(self, dates_index):
        self.received = dates_index.copy()
        return self._dates


def _mk_analyzer(nav):
    from core.analyzer import AccountAnalyzer
    dates = _mk_dates(len(nav))
    return AccountAnalyzer(daily_assets={
        d.date(): float(value) for d, value in zip(dates, nav)
    })


def _nav_from_returns(returns):
    returns = np.asarray(returns, dtype=float)
    return 100.0 * np.concatenate(([1.0], np.cumprod(1.0 + returns)))


def test_vector_basic_nav():
    """T1：三日收益 +10%/+10%，vector 必须产出三点及精确首末净值。"""
    from core.backtest import VectorBacktester, run_vectorized
    dates = _mk_dates(3)
    data = pd.DataFrame({'close': [100.0, 110.0, 121.0]}, index=dates)
    calls = []

    def weight_fn(date):
        calls.append(date)
        return {'TEST': 1.0}

    analyzer = (VectorBacktester().set_init_cash(1e6)
                .add_data('TEST', data)
                .run(weight_fn, rebalance=_TestScheduler([dates[0]]),
                     start_time=dates[0], end_time=dates[-1]))
    nav = list(analyzer.daily_assets.values())
    assert len(nav) == 3, f'净值点数错误：{len(nav)} != 3'
    assert nav == [1_000_000.0, 1_100_000.0, 1_210_000.0], nav
    assert calls == [dates[0]], f'非调仓日不应调用 weight_fn：{calls}'

    # 覆盖原子函数的区间下限护栏，并核验完整错误消息。
    try:
        run_vectorized({'TEST': data}, dates[:1], ['TEST'], weight_fn)
        raise AssertionError('单日区间应抛出 ValueError')
    except ValueError as exc:
        assert str(exc) == 'vector 回测至少需要 2 个交易日', str(exc)


def test_vector_fee_deduction():
    """T1：建仓佣金 + 平价平仓扣费；换仓再扣买入佣金，覆盖买卖两分支。

    [修复] 2026-11-16 P3：旧期望（首日建仓免费、平仓恰好 1300）本身是缺陷
    行为 —— 空仓建仓此前完全不计费。现期望按费用时间线独立推导。
    """
    from core.backtest import VectorBacktester
    dates = _mk_dates(3)
    flat = pd.DataFrame({'close': [100.0] * 3}, index=dates)
    targets = {dates[0]: {'TEST': 1.0}, dates[1]: {}}
    analyzer = (VectorBacktester().set_init_cash(1e6).set_fee_config(FEE)
                .add_data('TEST', flat)
                .run(lambda date: targets.get(date, {}),
                     rebalance=_TestScheduler([dates[0], dates[1]])))
    nav = list(analyzer.daily_assets.values())
    # t0 买 1e6 → 佣金 300 ⇒ 999700；
    # t1 卖 999700 → 佣金 max(999700*0.0003,5)=299.91 + 印花 999.70 = 1299.61
    # ⇒ 998400.39。
    assert nav == [999_700.0, 998_400.39, 998_400.39], nav
    assert round(1e6 - nav[-1], 2) == 1599.61, '建仓佣金 300 + 平仓费用 1299.61'

    # 同一测试覆盖买入佣金分支：TEST → OTHER。
    other = pd.DataFrame({'close': [100.0] * 3}, index=dates)
    switches = {dates[0]: {'TEST': 1.0}, dates[1]: {'OTHER': 1.0}}
    switched = (VectorBacktester().set_init_cash(1e6).set_fee_config(FEE)
                .add_data('TEST', flat).add_data('OTHER', other)
                .run(lambda date: switches.get(date, {}),
                     rebalance=_TestScheduler([dates[0], dates[1]])))
    switched_nav = list(switched.daily_assets.values())
    # t1 卖 TEST 999700（299.91 + 999.70）+ 买 OTHER 999700（299.91）= 1599.52
    # ⇒ 999700 - 1599.52 = 998100.48。
    assert switched_nav[-1] == 998_100.48, switched_nav


def test_vector_rebalance_dates_explicit():
    """T1：显式调度器与 weight_fn 使用同源日期，防止全空仓静默通过。"""
    from core.backtest import VectorBacktester
    dates = _mk_dates(6)
    data = pd.DataFrame({'close': [100., 110., 120., 130., 140., 150.]}, index=dates)
    scheduler = _TestScheduler([dates[0], dates[-1]])
    calls = []

    def weight_fn(date):
        calls.append(date)
        return {'TEST': 1.0}

    analyzer = (VectorBacktester().set_init_cash(1e6).add_data('TEST', data)
                .run(weight_fn, rebalance=scheduler))
    nav = list(analyzer.daily_assets.values())
    assert scheduler.received.equals(dates), '调度器收到的交易日序列不一致'
    assert calls == [dates[0], dates[-1]], f'显式调仓日未逐位命中：{calls}'
    assert nav[-1] == 1_500_000.0, nav
    assert all(value > 1e6 for value in nav[1:]), f'疑似调仓未命中、全程空仓：{nav}'


def test_annualized_return_exact():
    """T2：252 个日收益均为 0.1%，年化解析解=(1.001)^252-1。"""
    nav = 1e6 * (1.001 ** np.arange(253))
    analyzer = _mk_analyzer(nav)
    expected = 1.001 ** 252 - 1
    actual = analyzer.annualized_return()
    assert actual is not None
    assert abs(actual - expected) < 1e-12, (actual, expected)

    # 护栏双路径：空输入、-100% 收益、切片缺失均不可产出年化数字。
    assert _mk_analyzer([]).annualized_return() is None
    assert _mk_analyzer([100.0, 0.0]).annualized_return() is None
    missing_slice = _mk_analyzer([100.0, 101.0])
    missing_slice.return_rate = lambda: 0.01
    missing_slice._ensure_sliced_data = lambda: None
    assert missing_slice.annualized_return() is None

    # return_rate 正常实现会拒绝单点；实例级替身直达 trading_days<=0 防御分支。
    single = _mk_analyzer([100.0])
    single.return_rate = lambda: 0.0
    single_date = next(iter(single.daily_assets))
    single._ensure_sliced_data = lambda: {
        'daily_assets': {single_date: 100.0},
    }
    assert single.annualized_return() == 0


def test_max_drawdown_exact():
    """T2：[100,120,90,110,80] 的 MDD=-1/3，峰谷日期分别锁定。"""
    analyzer = _mk_analyzer([100., 120., 90., 110., 80.])
    result = analyzer.max_drawdown()
    assert result is not None
    rate, peak, trough = result
    dates = sorted(analyzer.daily_assets)
    assert abs(rate - (-1.0 / 3.0)) < 1e-12, rate
    assert peak == dates[1], (peak, dates[1])
    assert trough == dates[-1], (trough, dates[-1])
    assert analyzer.max_dd_duration() == 3
    assert analyzer.max_dd_recovery() is None, '尚未回到前高时不应虚构恢复天数'

    # 同一组回撤在第 6 个交易日恢复前高：波谷后第 2 根净值回本。
    recovered = _mk_analyzer([100., 120., 90., 110., 80., 110., 120.])
    assert recovered.max_dd_duration() == 3
    assert recovered.max_dd_recovery() == 2

    # 非零 Ulcer Index 下，UPI 必须保留正常计算路径，不能被新零判据误伤。
    ulcer = analyzer.ulcer_index()
    expected_upi = ((analyzer.annualized_return() - analyzer.risk_free_rate)
                    / (ulcer / 100))
    assert abs(analyzer.upi() - expected_upi) < 1e-12

    # 空输入与单点输入分别覆盖切片缺失和 values 长度护栏。
    for empty in (_mk_analyzer([]), _mk_analyzer([100.0])):
        assert empty.max_drawdown() is None
        assert empty.max_dd_duration() is None
        assert empty.max_dd_recovery() is None


def test_calmar_exact():
    """T2：Calmar 精确等于 ((0.8)^(252/4)-1) / |MDD|。"""
    analyzer = _mk_analyzer([100., 120., 90., 110., 80.])
    expected = ((0.8 ** (252 / 4)) - 1) / (1.0 / 3.0)
    actual = analyzer.calmar_ratio()
    assert actual is not None
    assert abs(actual - expected) < 1e-12, (actual, expected)


def test_volatility_uses_252():
    """T2：年化波动必须等于样本标准差(ddof=1)乘 sqrt(252)。"""
    returns = np.array([0.01, -0.02, 0.03, 0.005, -0.01])
    analyzer = _mk_analyzer(_nav_from_returns(returns))
    expected = np.std(returns, ddof=1) * np.sqrt(252)
    actual = analyzer.volatility()
    assert actual is not None
    assert abs(actual - expected) < 1e-12, (actual, expected)
    assert _mk_analyzer([]).volatility() is None, '空切片不得产生波动率'
    assert _mk_analyzer([100.0]).volatility() is None, '单点输入不得产生波动率'
    assert _mk_analyzer([100.0, 101.0]).volatility() is None, '收益率不足两个时不得产生波动率'


def test_sharpe_subtracts_risk_free():
    """T2：Sharpe=(年化收益率-risk_free_rate)/年化波动，而非裸收益/波动。"""
    returns = np.array([0.01, -0.02, 0.03, 0.005, -0.01])
    analyzer = _mk_analyzer(_nav_from_returns(returns))
    annualized = analyzer.annualized_return()
    volatility = analyzer.volatility()
    expected = (annualized - analyzer.risk_free_rate) / volatility
    actual = analyzer.sharpe_ratio()
    assert actual is not None
    assert abs(actual - expected) < 1e-12, (actual, expected)
    assert abs(actual - annualized / volatility) > 1e-6, '断言未区分是否扣除无风险利率'


def test_zero_vol_returns_none():
    """T2/P0：残差级分母返回 None，同时锁定七个浮点判据及 Sortino 无 inf。"""
    from core.analyzer import _is_zero
    nav = 1e6 * (1.001 ** np.arange(253))
    analyzer = _mk_analyzer(nav)
    # 波动率自身保持原浮点结果；只有把它当分母的指标必须拒绝残差级零。
    assert 0 < analyzer.volatility() < 1e-12, analyzer.volatility()
    assert analyzer.sharpe_ratio() is None
    assert analyzer.sortino_ratio() is None
    assert analyzer.max_drawdown() is None
    assert analyzer.max_dd_duration() == 0
    assert analyzer.max_dd_recovery() == 0
    assert analyzer.upi() is None
    assert analyzer.calmar_ratio() is None

    # 有负收益但下行波动 <1e-12，覆盖 Sortino 第二个原 inf 分支。
    tiny_nav = np.array([1.0, 1.0 + 1e-14, 1.0, 1.0 + 1e-14])
    tiny_returns = np.diff(tiny_nav) / tiny_nav[:-1]
    assert (tiny_returns < 0).any(), '构造数据未覆盖负收益分支'
    downside = np.sqrt(np.mean(tiny_returns ** 2 * (tiny_returns < 0))) * np.sqrt(252)
    assert 0 < downside < 1e-12, downside
    assert _mk_analyzer(tiny_nav).sortino_ratio() is None

    # 正常下行波动必须保留 Sortino 解析结果，避免把 None 修复成过度拒绝。
    normal_returns = np.array([0.01, -0.02, 0.03, 0.005, -0.01])
    normal = _mk_analyzer(_nav_from_returns(normal_returns))
    normal_downside = (np.sqrt(np.mean(normal_returns ** 2 * (normal_returns < 0)))
                       * np.sqrt(252))
    expected_sortino = ((normal.annualized_return() - normal.risk_free_rate)
                        / normal_downside)
    assert abs(normal.sortino_ratio() - expected_sortino) < 1e-12

    # 三条提前返回护栏：无年化、切片缺失、收益率样本不足。
    assert _mk_analyzer([]).sortino_ratio() is None
    missing_slice = _mk_analyzer([100.0, 101.0])
    missing_slice.annualized_return = lambda: 0.1
    missing_slice._ensure_sliced_data = lambda: None
    assert missing_slice.sortino_ratio() is None
    single = _mk_analyzer([100.0])
    single.annualized_return = lambda: 0.1
    assert single.sortino_ratio() is None

    # max_drawdown 正常路径会把零回撤折叠为 None；实例级替身直达残差回撤判据。
    dates = sorted(analyzer.daily_assets)
    analyzer.max_drawdown = lambda: (-1e-13, dates[0], dates[-1])
    assert analyzer.calmar_ratio() is None
    assert _is_zero(None) is True
    assert _is_zero(np.nan) is True
    assert _is_zero(np.inf) is True
    assert _is_zero(-1e-13) is True
    assert _is_zero(0.161) is False


def test_all_frequencies_supported():
    """T3+P8：四端实现均支持十种频率；旧别名等价；所有日期都是真实交易日。

    [修复] 2026-11-16 P8：makers 由三端扩为四端（纳入 pms），并新增
    「结果 ⊆ 输入交易日」与「具体日期真值」断言 —— 只比数量无法发现
    pms 旧实现返回 resample 周期标签（D 曾产出 700 个日期、M/ME 含周末）。
    """
    from core.backtest import make_rebalance_set as core_make
    from factor.v61 import FacEngine as FacEngineV61
    from factor.v6 import FacEngine as FacEngineV6
    from pms.v1.style_composer import _make_rebalance_set as pms_make
    dates = pd.bdate_range('2020-01-01', periods=500)
    valid = {pd.Timestamp(d.date()) for d in dates}
    expected_counts = {
        'D': 500, 'W': 101, 'M': 23, 'ME': 23,
        'Y': 2, 'YE': 2, 'A': 2, 'Q': 8, 'QE': 8,
        # range(4, 500, 5) 的解析计数为 100；不是旧提示词表格中的 140。
        '5D': 100,
    }
    makers = {
        'core': core_make,
        'factor/v61': FacEngineV61._make_rebalance_set,
        'factor/v6': FacEngineV6._make_rebalance_set,
        'pms': pms_make,
    }
    for owner, make in makers.items():
        result = {freq: make(dates, freq) for freq in expected_counts}
        for freq, expected in expected_counts.items():
            assert len(result[freq]) == expected, (
                f'{owner} {freq}: {len(result[freq])} != {expected}')
            assert result[freq] <= valid, (
                f'{owner} {freq}: 含非交易日 {sorted(result[freq] - valid)[:3]}')
        assert result['Y'] == result['YE'] == result['A'], owner
        assert result['Q'] == result['QE'], owner
        assert min(result['5D']) == pd.Timestamp(dates[4].date()), owner
        # 真值（不比数量）：ME 必须是每月最后一个真实交易日。
        me = sorted(result['ME'])
        assert me[0] == pd.Timestamp('2020-01-31'), (owner, me[0])
        assert me[1] == pd.Timestamp('2020-02-28'), (
            f'{owner}: 2020-02-29 为周六，须回退到 2/28，实际 {me[1]}')

        # 四端实现都必须消费 Scheduler.generate，而非只验证字符串频率路径。
        scheduler = _TestScheduler([dates[0], dates[4]])
        scheduled = make(dates, scheduler)
        assert scheduled == {
            pd.Timestamp(dates[0].date()), pd.Timestamp(dates[4].date()),
        }, owner
        assert scheduler.received.equals(dates), owner


def test_make_rebalance_set_contract():
    """P8：公开契约唯一实现 + 四端私有名逐日一致 + 非法输入响亮报错。"""
    from core.backtest import make_rebalance_set, _make_rebalance_set
    from factor.v61 import FacEngine as FacEngineV61
    from factor.v6 import FacEngine as FacEngineV6
    from pms.v1.style_composer import _make_rebalance_set as pms_make
    dates = pd.bdate_range('2020-01-01', periods=500)
    delegates = {'core 私有委托': _make_rebalance_set,
                 'factor/v61': FacEngineV61._make_rebalance_set,
                 'factor/v6': FacEngineV6._make_rebalance_set,
                 'pms': pms_make}
    for freq in ('D', 'W', 'M', 'ME', 'Y', 'A', 'YE', 'Q', 'QE', '5D'):
        ref = make_rebalance_set(dates, freq)
        for owner, make in delegates.items():
            assert make(dates, freq) == ref, f'{owner} {freq} 与公开实现不一致'

    for label, fn in [('空 dates', lambda: make_rebalance_set(dates[:0], 'M')),
                      ('0D 间隔', lambda: make_rebalance_set(dates, '0D')),
                      ('非法频率', lambda: make_rebalance_set(dates, 'NOT_A_FREQ'))]:
        try:
            fn()
        except ValueError:
            pass
        else:
            raise AssertionError(f'{label} 未抛出 ValueError（非法输入不得静默通过）')

    # Scheduler 返回日期经午夜归一后必须属于输入；输入外日期不得静默过滤或保留。
    scheduler = _TestScheduler([dates[0], dates[-1]])
    assert make_rebalance_set(dates, scheduler) == {
        pd.Timestamp(dates[0].date()), pd.Timestamp(dates[-1].date())}

    class _InvalidScheduler:
        def generate(self, _idx):
            return [dates[-1] + pd.Timedelta(days=1)]

    try:
        make_rebalance_set(dates, _InvalidScheduler())
    except ValueError as exc:
        assert '输入外调仓日' in str(exc)
    else:
        raise AssertionError('Scheduler 输入外日期未抛出 ValueError')


def _run_weight_plan(plan, symbols=('A',), fee=FEE, closes=None, credit='auto', dates=None):
    """按"每日目标权重计划"跑 vector（每日都是调仓日、价格默认恒定 100）。

    [新增] 2026-11-16 P2/P3 场景脚手架：显式 Scheduler 保证每天都调仓，
    恒定价格使 NAV 变化只可能来自费用 —— 费用断言不被价格噪声稀释。
    dates 可显式传入（P1 需要跨周末的自然日间隔用例）。
    """
    from core.backtest import run_vectorized
    n = len(plan)
    dates = _mk_dates(n) if dates is None else pd.DatetimeIndex(dates)
    assets = {}
    for k, s in enumerate(symbols):
        series = [100.0] * n if closes is None else closes[s]
        assets[s] = pd.DataFrame({'close': series}, index=dates)
    table = {dates[i]: plan[i] for i in range(n)}

    class _Daily:
        def generate(self, _idx):
            return list(dates)

    # [新增] 2026-11-16 P1：含负权重的计划必须显式声明融券口径（否则响亮报错）。
    #   本脚手架对负权重场景统一选"零融券成本"研究口径，使费用断言只反映
    #   佣金/印花、不被利息污染；P1 的计息用例自行显式传 credit。
    if credit == 'auto':
        has_short = any(w < 0 for target in plan for w in target.values())
        credit = {'sec_rate': 0.0} if has_short else None
    analyzer = run_vectorized(assets, dates, list(symbols),
                              lambda d: table.get(d, {}), rebalance=_Daily(),
                              initial_capital=1e6, fee_config=fee, credit_config=credit)
    return list(analyzer.daily_assets.values())


def test_vector_fee_turnover_scenarios():
    """P2/P3：10 个换手场景的费用必须等于独立推导的时间线（含多空/开平/翻向）。

    [新增] 2026-11-16 依据 kimi修复提示词.md §3.4/§3.5。
    每个期望都是手工费用时间线的字面量（平价 100、1e6、佣金万三、印花千一、
    最低佣金 5 不触发），**不是**用旧期末值倒凑。修复前场景 1/2/4 费为 0。
    """
    L, S, F = {'A': 1.0}, {'A': -1.0}, {}
    cases = [
        # t1 买 1e6 → 佣金 300
        ('空仓→多头', [F, L, L], [1000000.0, 999700.0, 999700.0]),
        # t1 卖开 1e6 → 佣金 300 + 印花 1000
        ('空仓→空头', [F, S, S], [1000000.0, 998700.0, 998700.0]),
        # t0 买 1e6→300；t1 卖 999700 → 299.91+999.70=1299.61
        ('多头→空仓', [L, F, F], [999700.0, 998400.39, 998400.39]),
        # t0 卖开 1e6→1300；t1 买平 998700 → 299.61
        ('空头→空仓', [S, F, F], [998700.0, 998400.39, 998400.39]),
        # t0→300；t1 卖 2×999700=1999400 → 599.82+1999.40=2599.22
        ('多翻空', [L, S, S], [999700.0, 997100.78, 997100.78]),
        # t0→1300；t1 买 2×998700=1997400 → 599.22（全买入，无印花）
        ('空翻多', [S, L, L], [998700.0, 998100.78, 998100.78]),
        # t0→300；t1→1299.61；t2 重建 998400.39 → 299.520117
        ('全平后再建仓', [L, F, L], [999700.0, 998400.39, 998100.87]),
        # t0 买 A→300；t1 卖 A 999700(1299.61) + 买 B 999700(299.91) = 1599.52
        ('多品种同时买卖', [{'A': 1.0}, {'B': 1.0}, {'B': 1.0}],
         [999700.0, 998100.48, 998100.48]),
        # 全程空仓 → 零费
        ('空仓→空仓', [F, F, F], [1000000.0, 1000000.0, 1000000.0]),
        # t0 买 500000→150；t1 买 0.5×999850=499925 → 149.9775（非空加仓本就计费）
        ('多头加仓0.5→1.0', [{'A': 0.5}, {'A': 1.0}, {'A': 1.0}],
         [999850.0, 999700.02, 999700.02]),
    ]
    for name, plan, expected in cases:
        symbols = tuple(sorted({c for w in plan for c in w})) or ('A',)
        actual = _run_weight_plan(plan, symbols=symbols)
        assert actual == expected, f'{name}\n  实际={actual}\n  理论={expected}'


def test_vector_fee_order_independence():
    """P2/P3：品种输入顺序不得影响 NAV（固定 trade_nav 消除 set 哈希顺序噪声）。"""
    import itertools
    plans = [
        [{'A': 0.5, 'B': -0.3, 'C': 0.2}, {'A': -0.2, 'B': 0.4, 'C': 0.1}],
        [{'A': 1.0, 'B': 0.5}, {'C': 0.3, 'A': -0.4}],
        [{'A': -1.0}, {'A': 1.0}],
        [{'A': 0.6, 'B': 0.4}, {'A': 0.2, 'B': 0.2, 'C': 0.6}],
    ]
    for plan in plans:
        symbols = sorted({c for w in plan for c in w})
        base = None
        for perm in itertools.permutations(symbols):
            nav = _run_weight_plan(plan, symbols=perm)
            if base is None:
                base = nav
            assert nav == base, f'品种顺序 {perm} 影响 NAV：{nav} vs {base}'


def test_vector_free_fee_path_unaffected():
    """P2/P3：fee_config=None 时 NAV 只由价格与权重决定（费用代码零影响）。

    免费路径的独立推导：t0 满仓 A；t1 涨 10% ⇒ 1.1e6，再把权重降为 0.5；
    t2 A 跌 10% ⇒ ret=0.5×(-0.1)=-0.05 ⇒ 1.1e6×0.95=1045000。
    """
    nav = _run_weight_plan([{'A': 1.0}, {'A': 0.5}, {'A': 0.5}], fee=None,
                           closes={'A': [100.0, 110.0, 99.0]})
    assert nav == [1000000.0, 1100000.0, 1045000.0], nav
    # 同一计划在含费下必须不同，证明该用例确实能区分"是否计费"（非空洞通过）。
    charged = _run_weight_plan([{'A': 1.0}, {'A': 0.5}, {'A': 0.5}], fee=FEE,
                               closes={'A': [100.0, 110.0, 99.0]})
    assert charged[-1] < nav[-1]


def test_vector_credit_config_semantics():
    """P1：credit_config 三态语义 —— 未声明响亮报错 / {} 用默认 / 显式零成本。

    [新增] 2026-11-16 依据 kimi修复提示词.md §5.1/§5.6。
    """
    from core.account import DEFAULT_CREDIT_CONFIG
    from core.backtest import VectorBacktester
    plan = [{'A': -1.0}, {'A': -1.0}]
    dates = pd.DatetimeIndex(['2024-01-04', '2024-01-05'])

    # ① None（未声明）+ 负权重 → 响亮报错，消息给出两种迁移方式。
    try:
        _run_weight_plan(plan, fee=None, credit=None, dates=dates)
    except ValueError as exc:
        msg = str(exc)
        assert 'credit_config={}' in msg and 'sec_rate' in msg, msg
        assert str(DEFAULT_CREDIT_CONFIG['sec_rate']) in msg, msg
    else:
        raise AssertionError('负权重 + credit_config=None 必须 ValueError（不得静默免息）')

    # ② 显式零融券成本：零费零息 ⇒ NAV 恒定。
    free = _run_weight_plan(plan, fee=None, credit={'sec_rate': 0.0}, dates=dates)
    assert free == [1000000.0, 1000000.0], free

    # ③ {} 走默认利率：interest = 1e6 × 0.086 × 1 / 360。
    rate = DEFAULT_CREDIT_CONFIG['sec_rate']
    charged = _run_weight_plan(plan, fee=None, credit={}, dates=dates)
    assert charged == [1000000.0, round(1e6 - 1e6 * rate / 360, 2)], charged
    assert charged[-1] < free[-1], '默认口径必须真的计息（否则三态区分是空洞的）'

    # ④ 稀疏覆盖：{'sec_rate': 0.36} → 1e6 × 0.36 / 360 = 1000。
    custom = _run_weight_plan(plan, fee=None, credit={'sec_rate': 0.36}, dates=dates)
    assert custom == [1000000.0, 999000.0], custom

    # ⑤ 纯多头 + None 完全不受影响（不得误伤多头路径）。
    long_only = _run_weight_plan([{'A': 1.0}, {'A': 1.0}], fee=None,
                                 credit=None, dates=dates)
    assert long_only == [1000000.0, 1000000.0], long_only

    # ⑥ VectorBacktester 链式 setter：未设置时同样报错，设置零口径后放行。
    data = pd.DataFrame({'close': [100.0, 100.0]}, index=dates)
    try:
        (VectorBacktester().add_data('A', data)
         .run(lambda d: {'A': -1.0}, rebalance=_TestScheduler([dates[0]])))
    except ValueError as exc:
        assert 'credit_config' in str(exc)
    else:
        raise AssertionError('VectorBacktester 未透传 credit_config=None 的负权重护栏')
    analyzer = (VectorBacktester().set_credit_config({'sec_rate': 0.0})
                .add_data('A', data)
                .run(lambda d: {'A': -1.0}, rebalance=_TestScheduler([dates[0]])))
    assert list(analyzer.daily_assets.values()) == [1000000.0, 1000000.0]


def test_vector_credit_interest_natural_days():
    """P1：自然日计息顺序 —— 周五→周一 3 天、开仓日 0、当日平仓先计息、收益后基准。

    期望值由 interest = short_val × sec_rate × days / 360 的定义式直接写出，
    不调用被测实现；days 取自然日差（2024-01-05 → 2024-01-08 跨周末 = 3）。
    """
    from core.account import DEFAULT_CREDIT_CONFIG
    rate = DEFAULT_CREDIT_CONFIG['sec_rate']
    S, F = {'A': -1.0}, {}
    dates = pd.DatetimeIndex(['2024-01-04', '2024-01-05', '2024-01-08'])  # 四/五/一

    # ① 持有空头跨周末：t1 计 1 天、t2 计 3 天（不是 1 个交易日）。
    nav1 = 1e6 - 1e6 * rate * 1 / 360
    expected = [1000000.0, round(nav1, 2), round(nav1 - nav1 * rate * 3 / 360, 2)]
    actual = _run_weight_plan([S, S, S], fee=None, credit={}, dates=dates)
    assert actual == expected, (actual, expected)
    # 反证：若误按交易日间隔（1 天）计息，末值必然不同 → 用例非空洞。
    assert actual[-1] != round(nav1 - nav1 * rate * 1 / 360, 2)

    # ② 当日平仓 = 先计息再平仓；之后无空头不再计息。
    closed = _run_weight_plan([S, F, F], fee=None, credit={}, dates=dates)
    assert closed == [1000000.0, round(nav1, 2), round(nav1, 2)], closed

    # ③ 开仓当日利息 0；新开仓不承担上一区间利息。
    opened_late = _run_weight_plan([F, S, S], fee=None, credit={}, dates=dates)
    assert opened_late == [1000000.0, 1000000.0,
                           round(1e6 - 1e6 * rate * 3 / 360, 2)], opened_late

    # ④ 计息基准 = 收益后的 nav：标的 +10% ⇒ 空头 nav 变 900000，利息 215。
    two = pd.DatetimeIndex(['2024-01-04', '2024-01-05'])
    moved = _run_weight_plan([S, S], fee=None, credit={}, dates=two,
                             closes={'A': [100.0, 110.0]})
    assert moved == [1000000.0, 899785.0], moved


def test_tiny_nonzero_drawdown_kept():
    """P0 补盲：微小但非零的回撤（~1e-6）不得被 1e-12 残差判据吞掉。

    [新增] 2026-11-16 阶段 0（kimi修复提示词.md §2.1-3）。
    既有 test_zero_vol_returns_none 只锁"零/残差回撤 → None/0"，
    缺少"非零小回撤仍要算出"的对照 —— 把判据调宽也能全绿，测试有空洞。
    期望值由 cumulative 独立推导，不调用被测实现。
    """
    analyzer = _mk_analyzer([100.0, 100.0001, 100.0, 100.0002])
    expected_dd = 1.0 - 100.0 / 100.0001      # 峰=100.0001（第 2 根），谷=100.0
    result = analyzer.max_drawdown()
    assert result is not None, '非零小回撤被残差判据误杀'
    rate, peak, trough = result
    dates = sorted(analyzer.daily_assets)
    assert abs(rate + expected_dd) < 1e-12, (rate, expected_dd)
    assert (peak, trough) == (dates[1], dates[2]), (peak, trough)
    assert analyzer.max_dd_duration() == 1
    assert analyzer.max_dd_recovery() == 1, '谷后第 1 根(100.0002)已超前高'
    expected_ulcer = np.sqrt(np.mean(np.array([0.0, 0.0, expected_dd * 100, 0.0]) ** 2))
    ulcer = analyzer.ulcer_index()
    assert abs(ulcer - expected_ulcer) < 1e-9, (ulcer, expected_ulcer)
    assert analyzer.upi() is not None, '非零 Ulcer 下 UPI 不应被残差判据吞掉'


def test_nav_start_validity_guards():
    """P6：净值首值/有限性守卫 —— 异常输入一致 None，合法极端输入不受影响。

    [新增] 2026-11-16 依据 kimi修复提示词.md §6.1/§6.2/§6.4。
    """
    import warnings

    def guards(nav):
        analyzer = _mk_analyzer(nav)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            out = {'return_rate': analyzer.return_rate(), 'mdd': analyzer.max_drawdown(),
                   'duration': analyzer.max_dd_duration(),
                   'recovery': analyzer.max_dd_recovery(),
                   'ulcer': analyzer.ulcer_index(), 'volatility': analyzer.volatility(),
                   'returns_all': analyzer.returns('all')['all']}
        n = sum(issubclass(w.category, RuntimeWarning) for w in caught)
        return out, n

    # ① 极小正首值是合法净值：-10% / MDD -25%（尺度不变，不得套 _is_zero）。
    out, _ = guards([1e-16, 1.2e-16, 0.9e-16])
    assert abs(out['return_rate'] + 0.1) < 1e-12, out
    assert abs(out['mdd'][0] + 0.25) < 1e-12, out
    assert out['duration'] == 1 and out['recovery'] is None

    # ② 异常输入：首值非正/非有限、序列含 NaN 或 ±inf → 全部 None 且无警告刷屏。
    for label, nav in [('零首值', [0.0, 1.0, 1.1]), ('负首值', [-1.0, 1.0, 1.1]),
                       ('NaN首值', [np.nan, 1.0, 1.1]), ('inf首值', [np.inf, 1.0, 1.1]),
                       ('中间NaN', [100.0, np.nan, 90.0]), ('中间inf', [100.0, np.inf, 90.0])]:
        out, n = guards(nav)
        for key, value in out.items():
            assert value is None, f'{label}: {key} 应为 None，实际 {value}'
        assert n <= 1, f'{label}: RuntimeWarning 刷屏 {n} 条'

    # ③ 平坦序列与真实 -100% 回撤的既有语义不变。
    out, _ = guards([100.0, 100.0, 100.0])
    assert out['mdd'] is None and out['duration'] == 0 and out['recovery'] == 0
    assert out['ulcer'] == 0.0 and out['volatility'] == 0.0
    out, _ = guards([100.0, 50.0, 0.0])
    assert out['mdd'][0] == -1.0 and out['return_rate'] == -1.0


def test_drawdown_tie_takes_first_position():
    """P5 特征测试：并列峰/谷时 argmax 必须取**首个**位置（单源化不得改此口径）。"""
    analyzer = _mk_analyzer([100.0, 120.0, 90.0, 120.0, 90.0])
    rate, peak, trough = analyzer.max_drawdown()
    dates = sorted(analyzer.daily_assets)
    assert abs(rate - (-0.25)) < 1e-12, rate
    assert peak == dates[1], f'并列峰应取首个（{dates[1]}），实际 {peak}'
    assert trough == dates[2], f'并列最深谷应取首个（{dates[2]}），实际 {trough}'
    assert analyzer.max_dd_duration() == 1
    # 第 4 根（并列峰 120）已回到前高 ⇒ 谷后第 1 根恢复。
    # （"并列峰"与"未恢复"不可能同序列成立：第二个峰必然触发恢复。）
    assert analyzer.max_dd_recovery() == 1, analyzer.max_dd_recovery()
    # 并列最深谷 + 未恢复：首个谷仍取 dates[2]，末尾未回前高 ⇒ None。
    unrecovered = _mk_analyzer([100.0, 120.0, 90.0, 110.0, 90.0])
    assert unrecovered.max_drawdown()[2] == dates[2], '并列最深谷应取首个位置'
    assert unrecovered.max_dd_recovery() is None, '未回到前高不得虚构恢复天数'


def test_drawdown_curve_lazy_cache_per_slice():
    """P5 性能：每切片曲线只算一次；None 也缓存，重建切片后必须重算。"""
    analyzer = _mk_analyzer([100.0, 120.0, 90.0, 110.0, 80.0, 95.0])
    dates = sorted(analyzer.daily_assets)
    analyzer.set_benchmark({d: 100.0 + i for i, d in enumerate(dates)}, '基准')
    original = np.maximum.accumulate
    calls = {'n': 0}

    def counted(values):
        calls['n'] += 1
        return original(values)

    np.maximum.accumulate = counted
    try:
        analyzer._build_report_data()
        assert calls['n'] == 2, f'策略+基准应各算 1 次，实际 {calls["n"]}'
        first = analyzer._drawdown_curve()
        analyzer.metrics()
        assert calls['n'] == 2, '后续指标不得重复计算同一切片曲线'

        analyzer.getTimeRange(dates[2])
        second = analyzer._drawdown_curve()
        assert calls['n'] == 3, 'getTimeRange 重建切片后必须重算'
        assert first is not second, '新区间不得复用旧曲线对象'

        invalid = _mk_analyzer([100.0, np.nan, 90.0])
        assert invalid._drawdown_curve() is None
        assert 'drawdown_curve' in invalid.sliced_data
        assert invalid.sliced_data['drawdown_curve'] is None
        assert invalid._drawdown_curve() is None
    finally:
        np.maximum.accumulate = original


def test_bench_report_partial_degradation():
    """P7：基准报告三段降级 —— 对比表不随基准失效隐藏，超额 N/A + 诊断，无警告刷屏。"""
    import warnings
    from core.analyzer import AccountAnalyzer
    strat = [100.0, 101.0, 102.0, 103.0, 104.0]

    def report(bench, strat_vals=strat):
        analyzer = _mk_analyzer(strat_vals)
        bench_dates = _mk_dates(len(bench))
        analyzer.set_benchmark({d.date(): float(v)
                                for d, v in zip(bench_dates, bench)}, '基准')
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            data = analyzer._build_report_data()
        rows = {r['指标']: r['策略'] for r in data['cmp_rows']}
        n = sum(issubclass(w.category, RuntimeWarning) for w in caught)
        return data, rows, n

    data, rows, _ = report([200.0, 202.0, 204.0, 206.0, 208.0])
    assert data['has_bench'] and data['has_bench_table'] and not data['diagnostics']
    assert data['can_render_strategy']
    assert rows['超额收益'] != 'N/A' and '数据诊断' not in rows

    data, rows, n = report([0.0, 202.0, 204.0, 206.0, 208.0])
    assert data['has_bench_table'], '基准首值坏不应隐藏整个对比表'
    assert not data['has_bench'], '基准首值坏不应渲染基准曲线（避免全 0% 假曲线）'
    assert rows['超额收益'] == 'N/A' and '数据诊断' in rows
    assert '累计收益率' in rows, '策略与基准各自指标仍应列出'
    assert len(data['diagnostics']) == 1 and '基准首值无效' in data['diagnostics'][0]
    assert n <= 1, f'坏基准警告刷屏：{n} 条'

    data, rows, _ = report([200.0, 202.0, 204.0, 206.0, 208.0],
                           strat_vals=[0.0, 101.0, 102.0, 103.0, 104.0])
    assert data['has_bench_table'] and not data['has_bench'], '策略首值坏不得渲染归一化收益对比图'
    assert not data['can_render_strategy'], '策略零首值不得被前端画成全 0% 假曲线'
    assert rows['超额收益'] == 'N/A' and '策略首值无效' in data['diagnostics'][0]

    data, rows, n = report([200.0, 202.0, np.nan, 206.0, 208.0])
    assert rows['超额收益'] == 'N/A' and not data['has_bench']
    assert 'NaN' in data['diagnostics'][0]
    assert n <= 1

    assert AccountAnalyzer._fmt(np.nan, '.1%') == 'N/A'
    assert AccountAnalyzer._fmt(np.inf, '.2f') == 'N/A'
    assert AccountAnalyzer._fmt(-np.inf, '.1%') == 'N/A'

    # 恒定主动收益只剩浮点残差跟踪误差时，IR 不得再次放大成天文数字。
    dates = _mk_dates(253)
    nav = 1e6 * (1.001 ** np.arange(len(dates)))
    analyzer = AccountAnalyzer(daily_assets={d.date(): float(v) for d, v in zip(dates, nav)})
    analyzer.set_benchmark({d.date(): 1e6 for d in dates}, 'flat')
    rows = {r['指标']: r['策略'] for r in analyzer._build_report_data()['cmp_rows']}
    assert '信息比率' not in rows, rows.get('信息比率')


def test_collect_metrics_exception_leaves_trace():
    """P9：单指标异常不再无声消失 —— 结果留痕 error + 日志，其余指标不受影响。"""
    import logging
    analyzer = _mk_analyzer([100.0, 110.0, 105.0])

    def _boom():
        raise RuntimeError('boom')

    _boom._is_metric = True
    _boom._metric_name = '爆炸指标'
    _boom._metric_group = '风险'
    _boom._metric_desc = 'P9 测试用'
    _boom._metric_fmt = '.2f'
    _boom._metric_order = 1
    analyzer.boom_metric = _boom

    records = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger('core.analyzer')
    handler = _Capture()
    logger.addHandler(handler)
    try:
        metrics = analyzer._collect_metrics()
    finally:
        logger.removeHandler(handler)

    assert '爆炸指标' in metrics, '异常指标不应从结果中无声消失'
    entry = metrics['爆炸指标']
    assert entry['value'] is None and entry['error'] == 'RuntimeError: boom', entry
    assert '累计收益率' in metrics and metrics['累计收益率']['value'] is not None
    assert any('boom_metric' in r.getMessage() for r in records), '异常未写日志（仍属静默吞噬）'


# ────────────────────────────────────────────────────────────────────────
# [新增] 2026-12-11 G4/G5：品种分类 golden + 指数交易单位
# ────────────────────────────────────────────────────────────────────────

def test_symbol_rules_golden():
    """G4：有序正则表 + 特殊代码表 golden（通达信/国证/北证/深市指数段）"""
    golden = {
        # 通达信 880 板块 / 881 研究行业（.SH 挂牌或裸码）
        '881001.SH': 'index',
        '880301.SH': 'index',
        '881001': 'index',
        '880001': 'index',
        '999999.SH': 'index',
        # [新增] 2026-12-11 国证 .CNI / 北证 899 / 沪 950 / 深市指数段
        '980080.CNI': 'index',
        '980081.CNI': 'index',
        '970070.CNI': 'index',
        '987008.CNI': 'index',
        'CN5075.CNI': 'index',
        '921128.CNI': 'index',
        '899050.BJ': 'index',
        '899001.CSI': 'index',
        '950125.SH': 'index',
        '950580.CSI': 'index',
        '980017.SZ': 'index',
        '970070.SZ': 'index',
        '398001.SZ': 'index',
        '395001.SZ': 'index',
        'CN5075.SZ': 'index',
        'H30590.CSI': 'index',
        'CES100.CSI': 'index',
        # 既有指数
        '801010.SI': 'index',
        '000300.CSI': 'index',
        '000300.SH': 'index',
        '399317.SZ': 'index',
        '000001.SH': 'index',
        # 个股 / ETF / 期货
        '000001.SZ': 'stock',
        '600000.SH': 'stock',
        '300750.SZ': 'stock',
        '002594.SZ': 'stock',
        '510050.SH': 'etf',
        '159915.SZ': 'etf',
        # 历史口径：1 段含沪深可转债，仍判 etf（本次刻意不动）
        '110059.SH': 'etf',
        '128001.SZ': 'etf',
        'RB2510.SHF': 'future',
        'IF2609.CFE': 'future',
        # 反例
        '881001.SZ': None,
        '999999.SZ': None,
        'ABC.SH': None,
        # [新增] .CSI/.SI 只认合法形态（6位/H+5/CES+3/CN+4），非法码 → None
        'ABC.CSI': None,
        '12345.CSI': None,
        'ABC.SI': None,
        '899050.SZ': None,
        '': None,
    }
    for code, expect in golden.items():
        got = classify_symbol(code)
        assert got == expect, f'{code!r}: 期望 {expect!r}，实得 {got!r}'

    # 严谨优先：非 6 位非规范代码 → None（真实证券代码均 6 位，不按前缀猜类型）
    assert classify_symbol('60000.SH') is None
    assert classify_symbol('1234.SZ') is None
    assert classify_symbol('0000.SH') is None

    # 特殊表优先于正则（000300.SH 同时可被 sh_index_000 命中）
    hit = explain_symbol('000300.SH')
    assert hit is not None and hit[1] == 'exact:000300.SH', hit
    # 新增规则可解释
    assert explain_symbol('881001.SH')[1] == 'rule:tdx_index_88'
    # 顺序锁：899 在 .BJ 之前、深市指数段在 [023] 之前（写反会变 stock）
    assert explain_symbol('899050.BJ')[1] == 'rule:bj_index_899'
    assert explain_symbol('398001.SZ')[1] == 'rule:sz_index_segments'
    assert explain_symbol('980080.CNI')[1] == 'rule:csi_cni_index_suffix'
    # 未知代码无命中
    assert explain_symbol('ZZ9999.SH') is None


def test_symbol_lot_size_index():
    """G5：指数/期货交易单位恒 1，不受全局 lot_size=100 影响"""
    acct = AccountManager(init_cash=1e6, fee_config={'lot_size': 100})
    assert acct._get_lot_size('881001.SH') == 1
    assert acct._get_lot_size('880301.SH') == 1
    assert acct._get_lot_size('000300.SH') == 1
    # [新增] 2026-12-11 国证/北证/沪950/深市段同样吃指数口径
    assert acct._get_lot_size('980080.CNI') == 1
    assert acct._get_lot_size('899050.BJ') == 1
    assert acct._get_lot_size('950125.SH') == 1
    assert acct._get_lot_size('980017.SZ') == 1
    assert acct._get_lot_size('000001.SZ') == 100
    assert acct._get_lot_size('510050.SH') == 100

    acct2 = AccountManager(init_cash=1e6)
    assert acct2._get_lot_size('881001.SH') == 1
    assert acct2._get_lot_size('899050.BJ') == 1
    assert acct2._get_lot_size('000001.SZ') == 100
    assert acct2._get_lot_size('ZZ9999.SH') == 0.1


# ────────────────────────────────────────────────────────────────────────

def main():
    cases = [('G3+G1 小场景 sizing parity', test_sizing_parity_small),
             ('G1 多品种轮动 NAV parity', test_rotation_parity),
             ('G1 期货口径 sizing parity', test_futures_parity),
             ('G2 快照视图契约', test_snapshot_view_contract),
             ('G4 品种分类 golden（含通达信 881/880）', test_symbol_rules_golden),
             ('G5 指数交易单位恒 1', test_symbol_lot_size_index),
             ('T1 vector 基础净值', test_vector_basic_nav),
             ('T1 vector 费用扣减', test_vector_fee_deduction),
             ('T1 vector 显式调仓日', test_vector_rebalance_dates_explicit),
             ('T2 年化收益解析解', test_annualized_return_exact),
             ('T2 最大回撤解析解', test_max_drawdown_exact),
             ('T2 Calmar 解析解', test_calmar_exact),
             ('T2 波动率 252 年化', test_volatility_uses_252),
             ('T2 Sharpe 扣无风险利率', test_sharpe_subtracts_risk_free),
             ('T2/P0 浮点残差分母', test_zero_vol_returns_none),
             ('T3 全频率兼容', test_all_frequencies_supported),
             ('P0 微小非零回撤保留', test_tiny_nonzero_drawdown_kept),
             ('P2/P3 换手费用十场景', test_vector_fee_turnover_scenarios),
             ('P2/P3 品种顺序无关', test_vector_fee_order_independence),
             ('P2/P3 免费路径零影响', test_vector_free_fee_path_unaffected),
             ('P8 调仓日公开契约', test_make_rebalance_set_contract),
             ('P1 融券三态语义', test_vector_credit_config_semantics),
             ('P1 自然日计息顺序', test_vector_credit_interest_natural_days),
             ('P6 净值首值与有限性守卫', test_nav_start_validity_guards),
             ('P5 并列峰谷取首个位置', test_drawdown_tie_takes_first_position),
             ('P5 切片内回撤曲线惰性缓存', test_drawdown_curve_lazy_cache_per_slice),
             ('P7 基准报告部分降级', test_bench_report_partial_degradation),
             ('P9 指标异常留痕', test_collect_metrics_exception_leaves_trace)]
    fails = []
    for name, fn in cases:
        try:
            fn()
            print(f'PASS  {name}')
        except Exception as e:
            # [修复] 2026-10-08（code review Minor-4b）：意外异常也计 FAIL 并继续，
            #   不中断 runner（此前只捕 AssertionError，KeyError 等会终止后续用例）
            print(f'FAIL  {name}: {type(e).__name__}: {e}')
            fails.append(name)
    print('=' * 60)
    print(f'{len(cases) - len(fails)}/{len(cases)} PASS')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
