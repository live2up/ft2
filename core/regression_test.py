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

def main():
    cases = [('G3+G1 小场景 sizing parity', test_sizing_parity_small),
             ('G1 多品种轮动 NAV parity', test_rotation_parity),
             ('G1 期货口径 sizing parity', test_futures_parity),
             ('G2 快照视图契约', test_snapshot_view_contract)]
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
