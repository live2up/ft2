# -*- coding: utf-8 -*-
"""
ft2-backtest 参考模板 — 可跑骨架（自包含，合成数据）
=========================================================
来源: skill ft2-backtest | 基于 ft2 core v3.0 / factor v6
用法: 复制需要的模板 → 换真实数据 → 跑 → 拿 analyzer + HTML 报告

运行:
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python backtest_templates.py
    （HTML 落到系统临时目录 ft2_skill_output/，技能包内不留产物）

通用铁律:
  1. 默认零费率！结论前必须 set_fee_config，否则高频策略虚高
  2. 信号口径：T 日收盘信号 → T 日收盘调仓（框架当 bar 价成交），信号勿额外 shift(1)——前视风险只在信号计算含未来数据
  3. signal dict 的 key 要转 .date()，否则与 context.now.date() 对不上（silent miss）
  4. 子目录脚本 to_notebook 必须传 base_dir
  5. 结论只引用 full 模式；WF 是唯一尺子
  6. 下单要判空 + try/except：股票资金不足抛 ValueError，期货未成交返回 []
"""
import os
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from core import Backtester, AccountAnalyzer, OrderSide, PositionEffect, BenchHolder  # noqa: E402
from core.backtest import VectorBacktester  # noqa: E402  ★ 未导出到 core 顶层，必须深层导入

# [调整] 2026-09-21 产物移出技能包：技能目录按镜像同步，不能夹带运行残留
OUTPUT_DIR = os.path.join(tempfile.gettempdir(), 'ft2_skill_output')
os.makedirs(OUTPUT_DIR, exist_ok=True)

# A 股常见费率
FEE = {'commission_rate': 0.0003, 'stamp_tax_rate': 0.001, 'min_commission': 5.0}


# ══════════════════════════════════════════════════════════════
# 合成数据（真实使用时替换为 d2_api / tushare 数据）
# ══════════════════════════════════════════════════════════════
def make_ohlcv(n=800, seed=42, start='2020-01-01'):
    """随机游走生成 OHLCV DataFrame（index=DatetimeIndex）。"""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, n)))
    high = close * (1 + np.abs(rng.normal(0, 0.008, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.008, n)))
    op = close * (1 + rng.normal(0, 0.004, n))
    return pd.DataFrame({
        'open': op, 'high': high, 'low': low, 'close': close,
        'volume': rng.integers(1e6, 5e6, n).astype(float),
        'amount': rng.integers(1e8, 5e8, n).astype(float),
    }, index=dates)


def mdd(analyzer):
    """★ max_drawdown() 返回 (-dd, peak_date, trough_date) 三元组，不是纯 float。

    19 个 @metric 指标里唯一例外：
      - [0] = 回撤值（负数，-0.125 = -12.5%，2026-06-16 起改负号输出）
      - [1] = 峰值日期  [2] = 谷值日期
    直接 f"{analyzer.max_drawdown():.2%}" 会 TypeError。
    """
    r = analyzer.max_drawdown()
    return r[0] if r else None


def _sig_map(series):
    """★ pd.Series → {date: value}

    关键坑: Series.to_dict() 的 key 是 pd.Timestamp，而 context.now.date() 是
    datetime.date，两者不相等 → 直接 .get() 会全部 miss，回测静默空仓。
    """
    return {pd.Timestamp(d).date(): (None if pd.isna(v) else float(v))
            for d, v in series.items()}


# ══════════════════════════════════════════════════════════════
# 模板 A — Backtester 单标的择时（事件驱动，最常用）
# ══════════════════════════════════════════════════════════════
class TimingStrategy:
    """信号择时：sig>0 满仓，否则空仓。

    信号在 __init__ 传入（预计算：T 日收盘值挂 T 日，框架 T 收盘调仓），on_bar 只做执行。
    """

    def __init__(self, sig_map, symbol, note=''):
        self.sig = sig_map
        self.symbol = symbol
        self.note = note

    def on_bar(self, context, bars):
        v = self.sig.get(context.now.date())
        if v is None:
            return
        acc = context.account
        pos = acc.get_position(self.symbol)
        holding = bool(pos) and pos[0]['volume'] > 0

        # ★ 下单失败有两种形态（实测）：
        #   期货校验/未成交 → 返回 []（判空）；股票资金不足 → 抛 ValueError（必须 try）
        # ★ position_effect 必须显式传（2026-09-18 规范 v3 起为 keyword-only 必传，省略 → TypeError）：
        #   多空品种上 Sell 必须明确 Close（平多）还是 Open（开空）—— 防静默语义走偏的关键
        try:
            if v > 0 and not holding:
                receipts = acc.order_percent(self.symbol, 1.0, OrderSide.Buy,
                                             position_effect=PositionEffect.Open,
                                             note=self.note or '开仓')
                if not receipts:      # 返回 [] = 未成交（不是抛异常）
                    print(f'[WARN] 开仓未成交 {context.now.date()}')
            elif v <= 0 and holding:
                acc.order_percent(self.symbol, 1.0, OrderSide.Sell,
                                  position_effect=PositionEffect.Close, note='平仓')
        except ValueError as e:
            print(f'[WARN] {context.now.date()} 下单失败: {e}')


def template_a_timing(symbol='399317.SZ', name='国证A指'):
    """路径 A 完整链路：数据 → 信号(对齐) → 回测 → 指标 → notebook 报告。"""
    df = make_ohlcv()

    # 1. 信号：20 日动量，★ T 日收盘值挂 T 日（框架 T 收盘调仓，无前视，勿额外 shift）
    signal = df['close'] / df['close'].shift(20) - 1
    sig = _sig_map(signal)

    # 2. 回测（带真实费率 + 基准）
    bt = (Backtester()
          .set_init_cash(1_000_000)
          .set_fee_config(FEE)
          .set_benchmark(symbol, df, name))
    bt.add_data(symbol, df, symbol_name=name)

    start, end = df.index[30], df.index[-1]
    analyzer = bt.run(TimingStrategy(sig, symbol, note='mom20'), start, end, mode='full')

    # 3. 账户分析
    print(f'[A] SR={analyzer.sharpe_ratio():.3f}  年化={analyzer.annualized_return():.2%}  '
          f'MDD={mdd(analyzer):.2%}  胜率={analyzer.win_rate()}')

    # 4. Notebook 报告（header 放策略自述，footer 放结论）
    # [调整] 2026-09-21 header 不再放 KPI —— 与「指标分析」段重复；
    #   顶部只回答"这是什么策略"，指标由 analyzer 自动生成
    return analyzer.to_notebook(
        "模板A 单标的择时",
        header=lambda nb: nb.markdown(
            "## 策略自述\n- 信号: 20 日动量（close / close.shift(20) − 1）\n"
            "- 执行: 信号 >0 满仓，否则空仓\n- 费率: 万3 + 千1 + 最低 5 元"),
        footer=lambda nb: nb.markdown(
            "## 结论\n- 信号: 20日动量, T 收盘信号 T 收盘调仓（无前视）\n- 含真实费率"),
        base_dir=OUTPUT_DIR)


# ══════════════════════════════════════════════════════════════
# 模板 B — VectorBacktester 因子 Top-N 轮动（最快）
# ══════════════════════════════════════════════════════════════
def template_b_rotation(symbols=('A.SZ', 'B.SZ', 'C.SZ', 'D.SZ', 'E.SZ'), top_n=3):
    """路径 B：panel 驱动 Top-N 等权轮动。无 TradeRecord，交易类指标为 None。"""
    assets = {s: make_ohlcv(600, seed=i, start='2021-01-01')
              for i, s in enumerate(symbols)}

    vbt = (VectorBacktester().set_init_cash(1e6).set_fee_config(FEE))
    for s, df in assets.items():
        vbt.add_data(s, df)

    # panel: index=日期, columns=品种, 值越大越好（20日动量, T 日收盘值挂 T 调仓日）
    panel = pd.DataFrame(
        {s: assets[s]['close'] / assets[s]['close'].shift(20) - 1
         for s in symbols}
    ).dropna()

    analyzer = vbt.run_panel(panel, top_n=top_n, buffer=0, rebalance='W')
    print(f'[B] SR={analyzer.sharpe_ratio():.3f}  年化={analyzer.annualized_return():.2%}  '
          f'MDD={mdd(analyzer):.2%}  (胜率={analyzer.win_rate()}, vector 无交易记录)')
    return analyzer


# ══════════════════════════════════════════════════════════════
# 模板 C — 自定义权重回调（风格配置 / 固定权重）
# ══════════════════════════════════════════════════════════════
def template_c_weight_fn(symbols=('A.SZ', 'B.SZ', 'C.SZ')):
    """weight_fn(date) → {symbol: weight}，权重和=1，空 dict 表示空仓。"""
    assets = {s: make_ohlcv(400, seed=100 + i) for i, s in enumerate(symbols)}
    vbt = VectorBacktester().set_init_cash(1e6).set_fee_config(FEE)
    for s, df in assets.items():
        vbt.add_data(s, df)

    n = len(symbols)

    def weight_fn(date):
        # 示例: 按月切换等权 / 半仓
        if date.month % 3 == 0:
            return {}
        return {s: 1.0 / n for s in symbols}

    return vbt.run(weight_fn, rebalance='M')


# ══════════════════════════════════════════════════════════════
# 模板 D — Walk-Forward 分段验证 ★ 结论可信度的唯一尺子
# ══════════════════════════════════════════════════════════════
def template_d_walkforward(symbol='399317.SZ', segments=(('2Y', 504), ('1Y', 252), ('6M', 126))):
    """分段 WF：全样本 SR 会虚高，分段衰减才是真实稳健性。

    用户实测教训: 05-a 冠军 ts_rsq(VOLUME,10) 全样本 1.047 → WF 后 0.567 塌方。
    """
    df = make_ohlcv(1000)
    signal = df['close'] / df['close'].shift(20) - 1
    sig = _sig_map(signal)

    rows = []
    for label, ndays in segments:
        end = df.index[-1]
        start = df.index[max(-len(df), -(ndays + 1))]
        bt = (Backtester().set_init_cash(1e6).set_fee_config(FEE)
              .set_benchmark(symbol, df, '基准'))
        bt.add_data(symbol, df)
        an = bt.run(TimingStrategy(sig, symbol), start, end, mode='full')
        rows.append({'区间': label, 'SR': round(an.sharpe_ratio(), 3),
                     '年化': f"{an.annualized_return():.2%}",
                     'MDD': f"{mdd(an):.2%}"})
        print(f'[D] {label}: SR={rows[-1]["SR"]}  年化={rows[-1]["年化"]}  MDD={rows[-1]["MDD"]}')

    # WF 对比报告
    from notebook import Notebook
    nb = Notebook("Walk-Forward 分段验证")
    nb.base_dir = OUTPUT_DIR
    with nb.section("一、分段结果"):
        nb.table(rows, columns=['区间', 'SR', '年化', 'MDD'],
                 freeze={'left': 1}, heatmap={'start': 2, 'axis': 'column'}, page=False)
    with nb.section("二、判读"):
        nb.markdown(
            "**判读规则**：\n"
            "- 分段 SR 全部 > 0 且衰减 < 30% → 稳健\n"
            "- 某段 SR 转负 / 衰减 > 50% → 疑似过拟合，结论不可用于实盘\n"
            "- **全样本 SR 不能作为结论，WF 是唯一尺子**")
    return nb.export_html()


if __name__ == '__main__':
    print('=' * 60)
    p1 = template_a_timing();      print(f'  → {p1}')
    print('=' * 60)
    template_b_rotation()
    print('=' * 60)
    template_c_weight_fn();        print('  → 自定义权重回调 OK')
    print('=' * 60)
    p4 = template_d_walkforward(); print(f'  → {p4}')
    print('=' * 60)
