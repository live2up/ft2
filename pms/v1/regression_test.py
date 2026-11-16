# -*- coding: utf-8 -*-
"""
pms/v1/regression_test.py — PMS 回归测试（首建）
=================================================
[新增] 2026-11-16 P8（kimi修复提示词.md §4.5 补充 B：此前 pms/ 零测试文件，
调仓日修复没有基线可对照，无法证明改对还是改错）。

锁定三组行为：
  R1 调仓日契约：十频率结果全部 ∈ 输入交易日；Y/A/Q 别名不再 ValueError；
     与 core 公开 make_rebalance_set 逐日一致；M/ME 给出具体日期真值。
  R2 改造前后对照（行为修复举证）：改造前日期集存档于
     tmp/output/_baseline_pms_dates.csv（由 tmp/_baseline_before_fix.py 在
     改动前生成）。若该文件存在，逐频率核对"旧集合 − 新集合"确为周期标签
     缺陷所致；文件缺失时只打印提示，不影响 R1/R3 的独立有效性。
  R3 端到端（fast 模式月频调仓）：2024-03-31 是周日，旧实现把 3 月调仓日
     设为该周日 ⇒ 永远命不中真实交易日 ⇒ 3 月整月静默不调仓。
     现必须在 2024-03-29（3 月最后一个工作日）换仓，4 月净值随新品种上涨。

运行：python pms/v1/regression_test.py（纯 assert，无 pytest 依赖）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd

from core.backtest import make_rebalance_set
from pms.v1 import StyleConfig, StyleManager, StyleBacktest
from pms.v1.style_composer import _make_rebalance_set as pms_make

FREQS = ('D', 'W', 'M', 'ME', 'Y', 'A', 'YE', 'Q', 'QE', '5D')
BASELINE_CSV = ROOT / 'tmp' / 'output' / '_baseline_pms_dates.csv'


def test_pms_rebalance_dates_are_real_trading_days():
    """R1：所有调仓日必须是输入 dates 中的真实交易日（旧实现 D 多出 200 个周末）。"""
    dates = pd.bdate_range('2020-01-01', periods=500)
    valid = {pd.Timestamp(d.date()) for d in dates}
    for freq in FREQS:
        out = {pd.Timestamp(d) for d in pms_make(dates, freq)}
        assert out <= valid, f'{freq}: 含非交易日 {sorted(out - valid)[:3]}'
        assert out == make_rebalance_set(dates, freq), f'{freq}: 与 core 公开实现不一致'
    # 旧实现在 pandas 3.x 下对 Y/A/Q 直接 ValueError，现必须可用且别名等价。
    assert pms_make(dates, 'Y') == pms_make(dates, 'YE') == pms_make(dates, 'A')
    assert pms_make(dates, 'Q') == pms_make(dates, 'QE')
    # 真值（不比数量）：每月最后一个真实交易日。
    me = sorted(pms_make(dates, 'ME'))
    assert me[0] == pd.Timestamp('2020-01-31'), me[0]
    assert me[1] == pd.Timestamp('2020-02-28'), f'2020-02-29 为周六，实际 {me[1]}'
    assert len(pms_make(dates, 'D')) == 500, '旧实现此处为 700（含 200 个周末）'


def test_pms_rebalance_before_after_evidence():
    """R2：与改造前基线逐频率对照，举证"变化 = 剔除周期标签"，而非随机漂移。"""
    if not BASELINE_CSV.exists():
        print(f'  [提示] 未找到 {BASELINE_CSV.name}，跳过前后对照（R1/R3 仍独立有效）')
        return
    baseline = pd.read_csv(BASELINE_CSV, parse_dates=['date'])
    baseline = baseline[baseline.owner == 'pms']
    dates = pd.bdate_range('2020-01-01', periods=500)
    valid = {pd.Timestamp(d.date()) for d in dates}
    expected_removed = {'D': 200, 'M': 23, 'ME': 7, 'W': 0, '5D': 0, 'YE': 1, 'QE': 1}
    for freq, removed_n in expected_removed.items():
        old = set(baseline[baseline.freq == freq]['date'])
        new = {pd.Timestamp(d) for d in pms_make(dates, freq)}
        removed = old - new
        assert len(removed) == removed_n, (
            f'{freq}: 剔除 {len(removed)} != 基线缺陷数 {removed_n}')
        assert not (removed & valid) or freq == 'M', (
            f'{freq}: 被剔除的日期里含真实交易日（误删）{sorted(removed & valid)[:3]}')
        assert new <= valid, f'{freq}: 新集合仍含非交易日'
        # 变化必须可归因：新集合与 core 公开实现完全一致。
        assert new == make_rebalance_set(dates, freq), freq
    # M 频率是语义级修复：旧实现返回"月初周期标签"（23 个全部不同），
    # 新实现与 core 一致返回"月末最后交易日"。此处显式登记，避免被当作漂移。
    old_m = set(baseline[baseline.freq == 'M']['date'])
    new_m = {pd.Timestamp(d) for d in pms_make(dates, 'M')}
    assert len(old_m - new_m) == 23 and len(new_m - old_m) == 23, 'M 语义变化未登记'
    # 旧实现对 Y/A/Q 抛 ValueError，基线中无记录；现必须补齐。
    for freq, n in (('Y', 2), ('A', 2), ('Q', 8)):
        assert len(pms_make(dates, freq)) == n, freq


def test_pms_month_end_rebalance_end_to_end():
    """R3：fast 模式月频调仓端到端 —— 3 月调仓日必须落在 2024-03-29。

    场景：2024-03-31 为周日，旧实现把 3 月调仓日设为该周日，
    `_StyleStrategy` 的 `if current_date not in rb_dates` 永不命中 ⇒ 3 月不换仓。
    面板在 2024-03-29 起把排名从 A 切到 B；B 在 4 月上涨 50%、A 价格恒定。
    修复后 3/29 换仓成功 ⇒ 4 月净值随 B 上行；修复前则整段持平。
    """
    dates = pd.bdate_range('2024-01-01', '2024-04-30')
    switch = pd.Timestamp('2024-03-29')
    assert switch in dates, '2024-03-29 必须是工作日（本用例的前提）'
    assert pd.Timestamp('2024-03-31').dayofweek == 6, '2024-03-31 必须是周日'

    panel = pd.DataFrame(
        {'A': np.where(dates < switch, 2.0, 1.0),
         'B': np.where(dates < switch, 1.0, 2.0)}, index=dates)
    mgr = StyleManager([StyleConfig(name='动量', panel=panel,
                                    capital_weight=1.0, top_n=1)])
    close_a = np.full(len(dates), 100.0)
    close_b = np.where(dates >= pd.Timestamp('2024-04-01'), 150.0, 100.0)
    assets = {code: pd.DataFrame({'eob': dates, 'open': close, 'high': close,
                                  'low': close, 'close': close, 'volume': 1e8},
                                 index=dates)
              for code, close in (('A', close_a), ('B', close_b))}
    analyzer = StyleBacktest.backtest(mgr, assets, rebalance='ME', mode='fast')
    daily = {pd.Timestamp(d).date(): v for d, v in analyzer.daily_assets.items()}

    rb = make_rebalance_set(dates, 'ME')
    assert switch in rb, f'3 月调仓日必须是 2024-03-29，实际 {sorted(rb)[:4]}'
    assert pd.Timestamp('2024-03-31') not in rb, '调仓日不得落在非交易日'

    nav_april = daily[pd.Timestamp('2024-04-30').date()]
    nav_march = daily[switch.date()]
    assert nav_april > nav_march * 1.4, (
        f'3/29 未换仓到 B？3/29 净值 {nav_march}，4/30 净值 {nav_april}'
        f'（旧缺陷下 4 月仍持有平价的 A，净值基本持平）')


def main():
    cases = [('R1 调仓日全为真实交易日', test_pms_rebalance_dates_are_real_trading_days),
             ('R2 改造前后日期集对照', test_pms_rebalance_before_after_evidence),
             ('R3 fast 月频调仓端到端', test_pms_month_end_rebalance_end_to_end)]
    fails = []
    for name, fn in cases:
        try:
            fn()
            print(f'PASS  {name}')
        except Exception as exc:
            print(f'FAIL  {name}: {type(exc).__name__}: {exc}')
            fails.append(name)
    print('=' * 60)
    print(f'{len(cases) - len(fails)}/{len(cases)} PASS')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())