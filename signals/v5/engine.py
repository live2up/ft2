"""
signals/v5/engine.py — 统一回测引擎 (ft2.core 驱动)

[v5] 2026-07-10 从 v4 原样迁移，与 AST 版本无关。
[重构] 2026-09-17 信号→下单桥接重写：方向感知 + 平仓改走 order_target_* + 支持做空。
  详见 `_place_by_signal` 的注释与 `_current_dir` 的修复说明。
"""
import numpy as np
import pandas as pd
from typing import List, Optional, Union

from core.engine import Engine
from core.account import OrderSide, PositionEffect, PositionSide, BenchHolder
from core.storage import context
from core.analyzer import AccountAnalyzer


class SigEngine:
    """v5 统一回测引擎 — ft2.core 驱动, full/fast 双模式

    [v5] 2026-07-10 从 v4 原样迁移，接口保持完全一致。

    信号语义（[简化] 2026-09-21 —— 统一三态，取消 `allow_short` 开关）：
        sig > 0 → 持多   |   sig < 0 → 持空   |   sig == 0 → 空仓（平掉）
    连续值按**符号**判方向（`|sig| < 1e-12` 视为 0，防浮点噪声）；信号含负值时框架自动按
    1:1 全额（multiplier=1 / margin_ratio=1.0）把 symbol 声明为合约口径（**仅兜底**）；
    要自定义规格 / 杠杆 / 两融，走 `future_config` 或 `engine_kwargs`（见 backtest docstring）。
    """

    @staticmethod
    def backtest(
        signal: Union[pd.Series, np.ndarray, list],
        data: pd.DataFrame,
        symbol: str = '399317.SZ',
        freq: str = '1d',
        initial_capital: float = 1_000_000,
        start_date: str = None,
        mode: str = 'full',
        fee_config: dict = None,
        note_fields: List[str] = None,
        bench_label: str = None,
        future_config: dict = None,
        engine_kwargs: dict = None,
    ):
        """统一回测入口。两种模式均返回 AccountAnalyzer。

        **信号语义（[简化] 2026-09-21）：统一三态、无开关** ——
            `1`（或任意正数）持多 · `-1`（或任意负数）持空 · `0` 空仓（连续值取符号）。
            信号含负值 ⇒ 框架自动兜底声明合约口径（1:1，symbol 级），否则空头信号会在
            stock 口径下静默失效。
        [新增] 2026-09-21 engine_kwargs：Engine 构造参数**原样透传**（账户口径 / 两融的
            统一入口）：
              {'account_type': 'futures'}                         → 指数/期货走合约口径（免注册开空）
              {'account_type': 'futures', 'future_config': {...}} → 合约口径 + 自定义规格/杠杆旋钮
              {'credit_config': {'fin_rate': 0.05}}               → 两融统一参数（配合 credit_* 调用）
            优先级：显式 future_config > engine_kwargs['future_config'] > 兜底声明
            （三者只走一条，避免 Engine 构造重复关键字）；与 init_cash/fee_config 重名
            → 原生 TypeError（响亮，不静默）。
        """
        if isinstance(signal, np.ndarray):
            signal = pd.Series(signal.ravel(), index=data.index[:len(signal)])
        elif isinstance(signal, list):
            signal = pd.Series(signal, index=data.index[:len(signal)])
        elif not isinstance(signal, pd.Series):
            raise TypeError(f"signal 类型不支持: {type(signal)}")

        # ── 连续指标信号 → 三态（[简化] 2026-09-21）──
        #   指标信号即使连续（zscore / slope / roc …）也**统一限制**为三态再进回测：
        #     +1 持多 / -1 持空 / 0 空仓；|值| < 1e-12 视为 0（防浮点噪声）
        #   ⇒ 下游（方向判定 / 兜底声明 / note 记录）看到的都是规范化后的三态值
        _v = np.array(signal.fillna(0.0), dtype=float)   # np.array = 复制（to_numpy 可能是只读视图）
        _v[np.abs(_v) < 1e-12] = 0.0
        signal = pd.Series(np.sign(_v), index=signal.index)

        # 归一化后：含 -1 ⇒ 需要合约口径（做空）；全 0 不触发
        has_negative = bool((signal < 0).any())

        # ── 账户参数归一化（[新增] 2026-09-21）──
        #   优先级：显式 future_config > engine_kwargs['future_config'] > 兜底声明
        engine_kwargs = dict(engine_kwargs or {})
        fc = future_config if future_config is not None else engine_kwargs.pop('future_config', None)
        if has_negative and fc is None:
            # 1:1 全额（[2026-09-18 晚：默认回 stock] stock 默认下指数走现货，
            #   不声明则 Sell+Open 被拒 → 空头信号静默失效）
            #   [2026-09-21 简化] 触发条件由 `allow_short` 开关改为**信号自证**（含负值即需要）
            fc = {'contracts': {symbol: {'multiplier': 1, 'margin_ratio': 1.0}}}
        engine_kwargs['future_config'] = fc   # None ⇒ Engine 内部按 {} 处理（零行为变化）

        if mode == 'fast':
            return SigEngine._run_fast(signal, data, symbol, freq,
                                       initial_capital, start_date, fee_config,
                                       engine_kwargs)
        else:
            return SigEngine._run_full(signal, data, symbol, freq,
                                       initial_capital, start_date,
                                       note_fields, bench_label, fee_config,
                                       engine_kwargs)

    @staticmethod
    def backtest_stateful(
        data: pd.DataFrame,
        buy_expr: str,
        sell_expr: str = None,
        max_hold: int = None,
        symbol: str = '399317.SZ',
        freq: str = '1d',
        initial_capital: float = 1_000_000,
        start_date: str = None,
        mode: str = 'fast',
        fee_config: dict = None,
        note_fields: list = None,
        bench_label: str = None,
        extra_features: dict = None,
        future_config: dict = None,
        engine_kwargs: dict = None,
    ):
        """非对称 BUY/SELL 状态机回测（一站式）。

        [新增] 2026-09-21 engine_kwargs：Engine 构造参数透传（账户口径 / 两融），
               语义与优先级同 `backtest`。
        注：`stateful_signal` 产出 {0, 1}（BUY 触发→1 / SELL·超时→0）—— 单边多头语义，
        天生不含负值；要做空请直接用三态信号调 `backtest`（如 `np.sign(expr)` 或手写 -1/0/1）。
        """
        from .expression import stateful_signal
        signal = stateful_signal(data, buy_expr, sell_expr, max_hold, extra_features)
        return SigEngine.backtest(signal, data, symbol, freq, initial_capital,
                                   start_date, mode, fee_config, note_fields,
                                   bench_label, future_config, engine_kwargs)

    # ── 信号 → 下单 桥接（[新增] 2026-09-17，full/fast 共用，消除两份重复逻辑）──
    #   此前 _Strategy / _FastStrategy 各写一遍下单分支 —— 两处重复正是 position_effect
    #   默认值歧义长期未被发现的土壤，故提为单点。

    @staticmethod
    def _current_dir(acct, symbol: str) -> int:
        """当前持仓方向：1=多 / -1=空 / 0=空仓。

        [修复] 2026-09-17 此前用 `bool(acct.get_position())` 判断"有没有持仓"、**不分方向** ——
          在已注册可做空品种上持空头同样返回 True，信号翻转时会被误判为"已持仓"而漏调仓。
        """
        long_vol = sum(p['volume'] for p in acct.get_position(symbol, PositionSide.Long))
        short_vol = sum(p['volume'] for p in acct.get_position(symbol, PositionSide.Short))
        if long_vol > 0:
            return 1
        if short_vol > 0:
            return -1
        return 0

    @staticmethod
    def _place_by_signal(acct, symbol: str, sig: float, note: str = ''):
        """按信号把持仓调到目标方向（方向感知 + 平仓可靠）。

        [修复] 2026-09-17 两条路径分开处理，根因是**合约账务的平仓不可靠**：

          - **已注册品种（合约账务）** → 走 `order_target_*`（绝对手数、自带"先平反向再建仓"）。
            此前用 order_percent 平仓：其期货路径按 `nav × percent / (price×乘数×保证金率)`
            算手数、且 `nav = get_account()['nav']` **读的是滞后 1 bar 的快照**，与真实持仓
            完全脱节 ⇒ 实测出现"平仓不足"失败 + 残余零散仓位
            （证据：tmp/_sigengine_short_fix_probe.py、tmp/_short_percent_close_probe.py）
            〔2026-10-08 注〕该"滞后 nav"根因已随 core 账户层 sizing 实时化修复
            （core/account.py `_nav_for_sizing`）；order_target_* 路径不变——percent
            语义本身仍不适合平仓（percent×nav 与持仓价值天然不对齐）。
          - **未注册品种（股票账务）** → 保持 `order_percent`：其 Sell 分支是"按持仓比例"
            （percent=1.0 时正好平干净）；显式传 position_effect 消除默认值歧义。

        [简化] 2026-09-21：目标方向 = 信号符号（统一三态，无开关）—— `1` 多 / `-1` 空 / `0` 平。

        ⚠ 目标与当前一致时**直接返回** —— 不每根 bar 重算目标手数：`order_target_*` 的手数
        随 nav 浮动，而 1/持仓手数 ≈ 0.35% 的净值波动就会触发 1 手调整，无脑调用会把换手率
        与手续费放大到失真。只在**信号变化时**调仓。
        """
        target = 0 if abs(sig) < 1e-12 else (1 if sig > 0 else -1)
        cur = SigEngine._current_dir(acct, symbol)
        if target == cur:
            return

        if acct._has_contract(symbol):
            if target == 1:
                acct.order_target_percent(symbol, 1.0, PositionSide.Long, note=note)
            elif target == -1:
                acct.order_target_percent(symbol, 1.0, PositionSide.Short, note=note)
            elif cur == 1:
                acct.order_target_volume(symbol, 0, PositionSide.Long, note=note)
            else:
                acct.order_target_volume(symbol, 0, PositionSide.Short, note=note)
        else:
            if target == 1:
                acct.order_percent(symbol, 1.0, OrderSide.Buy,
                                   position_effect=PositionEffect.Open, note=note)
            else:
                acct.order_percent(symbol, 1.0, OrderSide.Sell,
                                   position_effect=PositionEffect.Close, note=note)

    @staticmethod
    def _run_full(signal, data, symbol, freq, initial_capital, start_date,
                  note_fields, bench_label, fee_config,
                  engine_kwargs=None):
        """full 模式: 完整 Engine.run() → AccountAnalyzer

        [2026-09-21] `future_config` 形参并入 `engine_kwargs`（归一化在 backtest 入口完成）。
        """
        df = SigEngine._prepare_data(data, signal, start_date)
        engine = Engine(init_cash=initial_capital, fee_config=fee_config,
                        **(engine_kwargs or {}))
        context.mode = 'backtest'

        context.unsubscribe(symbol, freq)
        context.subscribe(symbol, freq, count=300)
        engine.add_data(symbol, freq, df)

        note_fields = note_fields or []

        class _Strategy:
            def on_bar(self, ctx, bars):
                bar = bars[0]
                sig = bar.get('_signal', 0)

                note_parts = [f"signal={sig:.4f}"]
                for f in note_fields:
                    if f in bar:
                        note_parts.append(f"{f}={bar[f]}")
                note = ', '.join(note_parts)

                try:
                    SigEngine._place_by_signal(ctx.account, symbol, sig, note)
                except (ValueError, RuntimeError):
                    pass

        engine.run(_Strategy, df['eob'].iloc[0], df['eob'].iloc[-1])
        analyzer = AccountAnalyzer(engine.account)

        if bench_label is not None:
            bench_df = data.copy()
            if start_date:
                bench_df = bench_df.loc[bench_df.index >= pd.Timestamp(start_date)]
            if 'eob' not in bench_df.columns:
                bench_df['eob'] = bench_df.index
            bench_eng = Engine(init_cash=initial_capital, fee_config=fee_config,
                               **(engine_kwargs or {}))   # 基准与策略同口径（否则对比失真）
            context.unsubscribe(symbol, freq)
            context.subscribe(symbol, freq, count=3000)
            bench_eng.add_data(symbol, freq, bench_df)
            bench_eng.run(BenchHolder,
                          bench_df.index[0].to_pydatetime(),
                          bench_df.index[-1].to_pydatetime())
            bench_an = AccountAnalyzer(bench_eng.account)
            analyzer.set_benchmark(bench_an.daily_assets, bench_label)

        return analyzer

    @staticmethod
    def _run_fast(signal, data, symbol, freq, initial_capital, start_date, fee_config,
                  engine_kwargs=None):
        """fast 模式: Engine.run_fast() 时间线驱动

        [2026-09-21] `future_config` 形参并入 `engine_kwargs`（归一化在 backtest 入口完成）。
        """
        df = SigEngine._prepare_data(data, signal, start_date)
        engine = Engine(init_cash=initial_capital, fee_config=fee_config,
                        **(engine_kwargs or {}))
        context.mode = 'backtest'

        context.unsubscribe(symbol, freq)
        context.subscribe(symbol, freq, count=300)
        engine.add_data(symbol, freq, df)

        class _FastStrategy:
            def on_bar(self, ctx, bars):
                bar = bars[0]
                sig = bar.get('_signal', 0)
                try:
                    SigEngine._place_by_signal(ctx.account, symbol, sig)
                except (ValueError, RuntimeError):
                    pass

        return engine.run_fast(_FastStrategy(), df['eob'].iloc[0], df['eob'].iloc[-1])

    @staticmethod
    def _prepare_data(data, signal, start_date):
        """信号嵌入 + start_date 截断"""
        df = data.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        if 'eob' not in df.columns:
            df['eob'] = df.index

        df['_signal'] = signal.reindex(df.index).fillna(0).values

        if start_date is not None:
            df = df.loc[df.index >= pd.Timestamp(start_date)].copy()

        return df
