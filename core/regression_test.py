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

运行：python core/regression_test.py（纯 assert，无 pytest 依赖；全绿打印 PASS）
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import numpy as np

from core.engine import Engine
from core.storage import context
from core.account import OrderSide, PositionEffect, PositionSide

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
    """T1：平价平仓扣费 1300；换仓另扣买入佣金 300，覆盖买卖两分支。"""
    from core.backtest import VectorBacktester
    dates = _mk_dates(3)
    flat = pd.DataFrame({'close': [100.0] * 3}, index=dates)
    targets = {dates[0]: {'TEST': 1.0}, dates[1]: {}}
    analyzer = (VectorBacktester().set_init_cash(1e6).set_fee_config(FEE)
                .add_data('TEST', flat)
                .run(lambda date: targets.get(date, {}),
                     rebalance=_TestScheduler([dates[0], dates[1]])))
    nav = list(analyzer.daily_assets.values())
    # 卖出 1e6：佣金 max(1e6*0.0003, 5)=300，印花税 1e6*0.001=1000。
    assert nav == [1_000_000.0, 998_700.0, 998_700.0], nav
    assert 1e6 - nav[-1] == 1300.0, '平仓费用必须等于理论值 1300'

    # 同一测试覆盖 current_weights 非空时的买入佣金分支：TEST → OTHER。
    other = pd.DataFrame({'close': [100.0] * 3}, index=dates)
    switches = {dates[0]: {'TEST': 1.0}, dates[1]: {'OTHER': 1.0}}
    switched = (VectorBacktester().set_init_cash(1e6).set_fee_config(FEE)
                .add_data('TEST', flat).add_data('OTHER', other)
                .run(lambda date: switches.get(date, {}),
                     rebalance=_TestScheduler([dates[0], dates[1]])))
    switched_nav = list(switched.daily_assets.values())
    # 换仓总费用 = 卖出佣金 300 + 印花税 1000 + 买入佣金 300。
    assert switched_nav[-1] == 998_400.0, switched_nav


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
    """T3：三份实现均支持十种频率；旧别名与 pandas 3.x 新别名结果一致。"""
    from core.backtest import _make_rebalance_set as core_make
    from factor.v61 import FacEngine as FacEngineV61
    from factor.v6 import FacEngine as FacEngineV6
    dates = pd.bdate_range('2020-01-01', periods=500)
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
    }
    for owner, make in makers.items():
        result = {freq: make(dates, freq) for freq in expected_counts}
        for freq, expected in expected_counts.items():
            assert len(result[freq]) == expected, (
                f'{owner} {freq}: {len(result[freq])} != {expected}')
        assert result['Y'] == result['YE'] == result['A'], owner
        assert result['Q'] == result['QE'], owner
        assert min(result['5D']) == pd.Timestamp(dates[4].date()), owner

        # 三份实现都必须消费 Scheduler.generate，而非只验证字符串频率路径。
        scheduler = _TestScheduler([dates[0], dates[4]])
        scheduled = make(dates, scheduler)
        assert scheduled == {
            pd.Timestamp(dates[0].date()), pd.Timestamp(dates[4].date()),
        }, owner
        assert scheduler.received.equals(dates), owner


# ────────────────────────────────────────────────────────────────────────

def main():
    cases = [('G3+G1 小场景 sizing parity', test_sizing_parity_small),
             ('G1 多品种轮动 NAV parity', test_rotation_parity),
             ('G1 期货口径 sizing parity', test_futures_parity),
             ('G2 快照视图契约', test_snapshot_view_contract),
             ('T1 vector 基础净值', test_vector_basic_nav),
             ('T1 vector 费用扣减', test_vector_fee_deduction),
             ('T1 vector 显式调仓日', test_vector_rebalance_dates_explicit),
             ('T2 年化收益解析解', test_annualized_return_exact),
             ('T2 最大回撤解析解', test_max_drawdown_exact),
             ('T2 Calmar 解析解', test_calmar_exact),
             ('T2 波动率 252 年化', test_volatility_uses_252),
             ('T2 Sharpe 扣无风险利率', test_sharpe_subtracts_risk_free),
             ('T2/P0 浮点残差分母', test_zero_vol_returns_none),
             ('T3 全频率兼容', test_all_frequencies_supported)]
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
