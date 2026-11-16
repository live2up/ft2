"""
core/backtest.py — 简化回测入口 (Engine 二次封装)
============================================================

定位：core.Engine 之上的薄封装，消除重复的使用模板代码。
      不替代 Engine，内部委托 Engine.run / Engine.run_fast。

封装的模板:
  1. 创建 Engine + context.mode 配置
  2. 数据注入 (add_data 逐个传入 + eob 列 + DatetimeIndex + subscribe)
  3. 基准注入 (BenchHolder + set_benchmark, full 模式自动)

不封装的:
  - Strategy 的 on_bar 决策逻辑 (用户自己写, 保留完整事件驱动能力)
  - start_time/end_time (用户传入, 因场景而异)

用法 — 自定义 Strategy (完整事件驱动能力):
  >>> from core import Backtester
  >>> bt = Backtester()
  >>> bt.set_init_cash(1_000_000).set_benchmark('399317.SZ', df_399317, '国证A指')
  >>> bt.add_data('600000.SH', df_600000, symbol_name='浦发银行')
  >>> analyzer = bt.run(MyStrategy(), start_time, end_time, mode='full')

逃生舱: bt.engine 可直接拿原始 Engine 做高级操作。

分层架构（原子化 vs 应用层）:
  应用层 (类, 有状态/面向场景流程):
    Backtester       — Engine 事件驱动流程封装 (run: full/fast)
    VectorBacktester — 向量矩阵流程封装 (add_data → run/run_panel)
  原子层 (模块级函数, 无状态/可复用):
    run_vectorized       — 通用矩阵回测引擎 (weight_fn 回调驱动)
    make_rebalance_set   — 调仓日生成工具（[新增] 2026-11-16 P8 公开契约，四端共用）

  判断标准: 函数看"通用性" (无状态、可复用 → 原子化模块函数),
           类看"应用场景" (有状态、有流程 → 封装)。
  原子能力被多处使用时提升为模块级函数; 单一场景使用留在类内即可。

[新增] 2026-06-30 Engine 二次封装, 简化调用不丢灵活性
[新增] 2026-08-04 分层: 原子化引擎函数 + 应用层流程类 (Backtester/VectorBacktester)
"""

import numpy as np
import pandas as pd
from typing import Dict, Optional, Any

from dataclasses import asdict

from .engine import Engine
from .account import (BenchHolder, ACCOUNT_TYPES, DEFAULT_CREDIT_CONFIG,
                      _normalize_fee_config, _stock_fee)
from .storage import context
from .analyzer import AccountAnalyzer




# ============================================================
# Backtester — Engine 二次封装
# ============================================================

class Backtester:
    """简化回测入口 — 封装 Engine 使用模板, 不封装 Strategy 决策

    [重构] 2026-09-16 方案A「配置即真相，执行即派生」：
      - add_data 不再创建 Engine（纯数据注入，无副作用）
      - 配置层任意时刻可改（消除"配置必须早于 add_data"的隐性契约）
      - run 每次从配置重建 Engine → 幂等（同一实例可反复 run / 参数扫描）
      - 新增 register_contract 透传（写入 _contracts 缓存，_build_engine 合并进
        future_config['contracts'] → full/fast 双模式均生效）
      - [2026-09-18] 新增 set_account_type（账户类型分流；[当晚修订] 默认 'stock'——指数代
        ETF 主场景走现货；'futures' 显式声明才进入合约口径、指数免注册开空）
      - fast 模式支持基准对比（此前直接 return，跳过基准注入）

    三层结构:
      配置层（缓存，任意时刻可改）: init_cash / fee_config / future_config /
                                   contracts / account_type / credit_config /
                                   benchmark / freq
      数据层（缓存，标准化一次）  : assets（策略品种 + 基准）
      执行层（每次重建 Engine）  : run(strategy, start, end, mode)

    封装:
      - Engine 创建 (init_cash / fee_config / future_config / contracts)
      - context.mode = 'backtest'
      - 数据注入 (add_data 逐个传入 + eob 列 + DatetimeIndex + subscribe)
      - 基准注入 (BenchHolder + set_benchmark, full/fast 均支持)

    不封装:
      - Strategy 的 on_bar (用户自定义, 保留完整事件驱动能力)
      - start_time/end_time (用户传入, 因场景而异)

    Attributes:
        engine: 最近一次 run() 创建的 Engine 实例（逃生舱）。
                run 之前访问抛 RuntimeError；需注册合约请用 bt.register_contract()。
    """

    def __init__(self):
        """构造空 Backtester, 数据在 add_data() 时传入"""
        # ── 配置层（缓存，任意时刻可改；run() 时消费）──
        self._init_cash: float = 1e6
        self._fee_config: Optional[dict] = None
        self._future_config: Optional[dict] = None  # 2026-08-04 期货统一默认规格（方案A）
        self._account_type: str = 'stock'           # [新增] 2026-09-18 账户类型（[当晚修订] 默认 stock）
        self._credit_config: Optional[dict] = None  # [新增] 2026-09-21 两融统一参数（对齐 Engine 的 credit_config）
        self._contracts: Dict[str, dict] = {}       # [新增] 2026-09-16 合约规格登记（register_contract）
        self._bench_label: Optional[str] = None
        self._freq: str = '1d'
        # ── 数据层（缓存，add_data / set_benchmark 写入）──
        self._symbol_data: Dict[str, pd.DataFrame] = {}
        self._symbol_names: Dict[str, str] = {}      # 品种名称（可选，仅用于显示）
        self._strategy_symbols: list = []            # [新增] 策略品种（区别于基准）
        # ── 执行层（run() 后指向活跃实例）──
        self._engine: Optional[Engine] = None

    # ── 配置 (链式) ──

    def set_init_cash(self, init_cash: float) -> 'Backtester':
        """设置初始资金 (对齐 Engine.__init__ 的 init_cash 参数)"""
        self._init_cash = init_cash
        return self

    def set_fee_config(self, fee_config: dict) -> 'Backtester':
        """设置费率配置 (对齐 Engine.__init__ 的 fee_config 参数)"""
        self._fee_config = fee_config
        return self

    def set_future_config(self, future_config: dict) -> 'Backtester':
        """设置期货统一默认规格 (对齐 Engine.__init__ 的 future_config 参数)

        [新增] 2026-08-04 方案A：无品种数据时统一兜底，三级解析
        (register_contract > contracts[symbol] > 默认值)。

        Example:
            >>> bt.set_future_config({'default_multiplier': 10, 'default_margin_ratio': 0.10})
        """
        self._future_config = future_config
        return self

    def set_account_type(self, account_type: str) -> 'Backtester':
        """设置账户类型（[新增] 2026-09-18 口径分流，docs §18.6）

        'stock'（默认）：纯现货（指数也走现货——指数代 ETF 主场景）；期货品种拒绝
        'futures'（显式声明）：指数/期货品种 → 合约口径（保证金、双向、无印花）；
            个股/ETF → 现货（现金）。指数零声明即合约口径、免注册开空
            （比例旋钮 = future_config['default_margin_ratio']）

        Example:
            >>> bt.set_account_type('futures')   # 指数做空/期货回测时显式声明
        """
        if account_type not in ACCOUNT_TYPES:
            raise ValueError(f"account_type 必须为 {ACCOUNT_TYPES} 之一（收到 {account_type!r}）")
        self._account_type = account_type
        return self

    def set_credit_config(self, credit_config: dict) -> 'Backtester':
        """设置两融统一参数（[新增] 2026-09-21，对齐 Engine.__init__ 的 credit_config）

        参数**唯一来源** = 账户级配置（per-symbol 的 `register_credit` 已删除）；
        不传 = 全部默认（fin_rate 5.6% / sec_rate 8.6% / pledge_rate 0.70 /
        fin_margin_ratio 1.0 / sec_margin_ratio 0.80 / warn_line 1.5 / close_line 1.3）。
        未调用任何 `credit_*` 时信用层零激活 ⇒ 现有路径逐位不变。

        Example:
            >>> bt.set_credit_config({'fin_rate': 0.05, 'sec_rate': 0.08})
        """
        self._credit_config = credit_config
        return self

    # ── 合约规格注册（[新增] 2026-09-16 透传，替代 bt.engine 逃生舱）──
    #   写入 _contracts 缓存 → _build_engine() 合并进 future_config['contracts']
    #   → full 走一级解析（Engine 自建规格），fast 走二级解析（FastAccount 重建后仍命中）

    def register_contract(self, symbol: str, multiplier: int, margin_ratio: float,
                          price_tick: float = 1.0, exchange: str = '',
                          delisted_date: str = '') -> 'Backtester':
        """注册期货合约规格（配置期语法糖 → future_config['contracts']；[2026-09-21] account 层运行时注册已删）。

        必须在 run() 之前调用；注册对 full / fast 双模式均生效。

        Example:
            >>> bt.register_contract('RB2510.SHF', multiplier=10, margin_ratio=0.08)
        """
        self._contracts[symbol] = {
            'multiplier': multiplier,
            'margin_ratio': margin_ratio,
            'price_tick': price_tick,
            'exchange': exchange,
            'delisted_date': delisted_date,
        }
        return self

    # [删除] 2026-09-18 `register_shortable`（含旧名 `register_index`）—— 被"账户类型分流"取代：
    #   ① 指数做空：显式声明 set_account_type('futures')（合约口径免注册）或 set_future_config 单点
    #   ② 任意品种 / 自定义规格：bt.set_future_config({'contracts': {sym: {'multiplier': ..., 'margin_ratio': ...}}})

    # ── 逃生舱：Engine 实例 ──

    @property
    def engine(self) -> Engine:
        """最近一次 run() 创建的 Engine 实例（逃生舱）。

        [重构] 2026-09-16 由"add_data 时创建"改为"每次 run 重建"，以换取幂等性。
        run 之前访问抛 RuntimeError（而非 NoneType 隐晦报错）；
        需注册合约请用 bt.register_contract()。
        """
        if self._engine is None:
            raise RuntimeError(
                "engine 尚未创建（run() 之后才可用）。"
                "若需注册合约，请用 bt.register_contract()（配置在 run() 时消费）。"
            )
        return self._engine

    def set_benchmark(self, bench_label: str, bench_data: pd.DataFrame,
                      symbol_name: str = None) -> 'Backtester':
        """设置基准品种 (标签+数据一起传, full 模式自动跑 BenchHolder)

        对齐 FacEngine 的 bench_label 参数，基准数据只存不加入主引擎。

        Args:
            bench_label: 基准品种代码 (如 '399317.SZ')
            bench_data: OHLCV DataFrame
            symbol_name: 品种名称 (可选, 仅用于显示)
        """
        self._bench_label = bench_label

        # 标准化数据
        df = bench_data.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        if 'eob' not in df.columns:
            df['eob'] = df.index

        # 基准数据只存 _symbol_data, 不加入主引擎
        self._symbol_data[bench_label] = df
        if symbol_name:
            self._symbol_names[bench_label] = symbol_name
        elif 'name' in df.columns:
            self._symbol_names[bench_label] = df['name'].iloc[-1]

        return self

    def set_freq(self, freq: str) -> 'Backtester':
        """设置数据频率 (默认 '1d', 支持 '1w' 等多频率)"""
        self._freq = freq
        return self

    # ── 数据注入 ──

    def add_data(self, symbol: str, data: pd.DataFrame, symbol_name: str = None) -> 'Backtester':
        """添加策略品种数据（纯数据注入，无副作用）

        注意: 基准数据请通过 set_benchmark(label, data) 传入，不走 add_data。

        [重构] 2026-09-16 方案A：不再创建 Engine（Engine 在 run() 时统一重建），
        因此配置层（set_init_cash / set_fee_config / set_future_config /
        register_contract / set_account_type / set_credit_config / set_freq）
        **可在 run() 之前任意时刻修改**。

        封装:
          - DatetimeIndex + eob 列标准化（Engine 注入推迟到 run()）
          - symbol_name 记录（run() 时透传给 Engine，Engine 亦可从 df 列自动提取）

        Args:
            symbol: 品种代码（如 '600000.SH', '399317.SZ'）
            data: OHLCV DataFrame，需满足:
                * index: 日期（DatetimeIndex / 可转换的日期字符串）
                * columns: 应含 OHLCV 字段（open/high/low/close/amount/volume 等）
                  可额外带 symbol_name/name 列（Engine 自动识别为品种名称）
                * eob 列（可选）：若不传，Backtester 自动设 eob = index
            symbol_name: 品种名称（可选，显式传入时优先于 df 列）

        Returns:
            Backtester (链式)

        Example:
            >>> from core import Backtester
            >>> bt = Backtester().set_init_cash(1e6).set_benchmark('399317.SZ', df_399317, '国证A指')
            >>> bt.add_data('600000.SH', df_600000, symbol_name='浦发银行')
            >>> analyzer = bt.run(MyStrategy(), start, end)
        """
        # 标准化数据
        df = data.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        if 'eob' not in df.columns:
            df['eob'] = df.index

        # 只存不注入（Engine 在 run() 时重建并消费）
        self._symbol_data[symbol] = df
        if symbol not in self._strategy_symbols:
            self._strategy_symbols.append(symbol)
        if symbol_name:
            self._symbol_names[symbol] = symbol_name

        return self

    # ── 构建 Engine（配置层 → Engine，含 contracts 合并）──

    def _build_engine(self) -> Engine:
        """从配置层构造 Engine。

        [新增] 2026-09-16 方案A：contracts 缓存合并进 future_config['contracts']，
        使 full（一级解析：Engine 自建规格）与 fast（二级解析：FastAccount 重建后
        从 future_config 读）双模式都能命中同一份规格。
        """
        fc = dict(self._future_config or {})
        if self._contracts:
            merged = dict(fc.get('contracts', {}))
            merged.update(self._contracts)      # register_* 优先于 set_future_config
            fc['contracts'] = merged
        return Engine(init_cash=self._init_cash, fee_config=self._fee_config,
                      future_config=fc, account_type=self._account_type,
                      credit_config=self._credit_config)

    # ── 执行 (接受任意 Strategy) ──

    def run(self, strategy: Any, start_time, end_time,
            mode: str = 'full') -> AccountAnalyzer:
        """执行回测 — 用户传 Strategy, 保留完整事件驱动能力

        Args:
            strategy: 带 on_bar 的对象或类 (同 Engine.run)
            start_time: 回测起始时间
            end_time: 回测结束时间
            mode: 'full' (快照+交易记录+基准) / 'fast' (仅净值, 无交易记录)

        Returns:
            AccountAnalyzer

        Example:
            >>> bt = Backtester().set_init_cash(1e6).set_benchmark('399317.SZ', df_399317)
            >>> bt.add_data('600000.SH', df_600000)
            >>> analyzer = bt.run(MyStrategy(), start, end, mode='full')

        [重构] 2026-09-16 方案A：每次 run() 从配置层重建 Engine，
        因此同一实例可反复 run（参数扫描 / WF 分段）而不会累积账户状态。
        """
        if not self._strategy_symbols:
            raise RuntimeError("未注入数据, 请先调 add_data()")

        context.mode = 'backtest'

        # ── 每次重建 Engine → 幂等（旧实现复用持久 account，第二次 run 会累积
        #    balance/positions/snapshots/trade_records）──
        self._engine = self._build_engine()

        # 重新注入策略品种（Engine 重建后 timeline 为空，需重新 subscribe + add_data）
        for symbol in self._strategy_symbols:
            df = self._symbol_data[symbol]
            context.unsubscribe(symbol, self._freq)
            context.subscribe(symbol, self._freq, count=300)
            self._engine.add_data(symbol, self._freq, df,
                                  symbol_name=self._symbol_names.get(symbol))

        # ── fast：仅净值 + 基准（[新增] 此前直接 return，跳过基准注入）──
        if mode == 'fast':
            analyzer = self._engine.run_fast(strategy, start_time, end_time)
            if self._bench_label:
                analyzer = self._inject_benchmark(analyzer, start_time, end_time, mode='fast')
            return analyzer

        # ── full：快照 + 交易记录 + 基准 ──
        self._engine.run(strategy, start_time, end_time)
        analyzer = AccountAnalyzer(self._engine.account)

        if self._bench_label:
            analyzer = self._inject_benchmark(analyzer, start_time, end_time, mode='full')

        return analyzer

    # ── 内部: 基准注入 (封装 BenchHolder 模板) ──

    def _inject_benchmark(self, analyzer: AccountAnalyzer,
                          start_time, end_time, mode: str = 'full') -> AccountAnalyzer:
        """跑基准 Engine + BenchHolder, 注入对比。

        [重构] 2026-09-16 方案A：
          - 基准 Engine 改用 _build_engine()（配置一致，含 future_config）
          - 支持 mode='fast'（基准不需要 TradeRecord，与主引擎同步提速）
        """
        bench_label = self._bench_label

        # 直接使用已标准化的数据
        if bench_label not in self._symbol_data:
            raise ValueError(f"基准品种 {bench_label} 未通过 set_benchmark() 注入")

        bench_df = self._symbol_data[bench_label].copy()

        # 创建基准 Engine（复用同一份配置：init_cash / fee_config / future_config / contracts）
        bench_eng = self._build_engine()

        # 基准数据需要单独 subscribe + add_data（因为没加入主引擎）
        context.unsubscribe(bench_label, self._freq)
        context.subscribe(bench_label, self._freq, count=3000)

        # 获取品种名称（用于显示，没有则回退到代码）
        bench_name = self._symbol_names.get(bench_label)

        # 传入 symbol_name（如果有的话）
        bench_eng.add_data(bench_label, self._freq, bench_df, symbol_name=bench_name)

        if mode == 'fast':
            bench_an = bench_eng.run_fast(BenchHolder, start_time, end_time)
        else:
            bench_eng.run(BenchHolder, start_time, end_time)
            bench_an = AccountAnalyzer(bench_eng.account)

        analyzer.set_benchmark(bench_an.daily_assets, bench_name or bench_label)
        return analyzer


# ============================================================
# VectorBacktester — 向量化回测流程封装（与 Backtester 平级但独立）
# ============================================================
# [新增] 2026-08-04 补全 vector 高层流程：导入数据 → weight_fn → 执行 → AccountAnalyzer。
#   与 Backtester 的关系：Backtester 封装 Engine（事件驱动 full/fast）；
#   本类封装矩阵路径（run_vectorized），两者互不依赖、使用体验对齐（add_data → run）。
#   分层定位：应用层（有状态：assets/init_cash/fee_config；面向流程），
#   底层原子引擎见模块级 run_vectorized（无状态纯函数）。

class VectorBacktester:
    """向量化回测流程封装（矩阵近似，无 lot_size）

    对齐 Backtester 使用体验：
        vbt = VectorBacktester().set_init_cash(1e6).set_fee_config({...})
        vbt.add_data('600000.SH', df_600000).add_data('000001.SZ', df_000001)
        analyzer = vbt.run(weight_fn, rebalance='W')
        print(analyzer.sharpe_ratio())

    策略表达为 weight_fn(date) → {symbol: weight}（调仓日目标权重），
    决策逻辑由调用方提供，引擎只做矩阵/时序/费率/净值。

    Attributes:
        assets: 导入的数据 {symbol: DataFrame}
    """

    def __init__(self):
        self.assets: Dict[str, pd.DataFrame] = {}
        self._symbol_names: Dict[str, str] = {}
        self._init_cash: float = 1e6
        self._fee_config: Optional[dict] = None
        self._credit_config: Optional[dict] = None  # [新增] 2026-11-16 P1

    # ── 配置 (链式) ──

    def set_init_cash(self, init_cash: float) -> 'VectorBacktester':
        """设置初始资金"""
        self._init_cash = init_cash
        return self

    def set_fee_config(self, fee_config: dict) -> 'VectorBacktester':
        """设置费率配置"""
        self._fee_config = fee_config
        return self

    def set_credit_config(self, credit_config: dict) -> 'VectorBacktester':
        """[新增] 2026-11-16 P1：设置 vector 路径的融券口径（三态语义）。

        · 不调用本方法（None）→ weight_fn 给出负权重即 ValueError（响亮报错）；
        · set_credit_config({}) → 按 DEFAULT_CREDIT_CONFIG 的 sec_rate=0.086 计息；
        · set_credit_config({'sec_rate': 0.0}) → 显式零融券成本（研究用）。

        ⚠️ 与 Backtester.set_credit_config 同名但口径不同：本方法作用于
        **vector 连续权重模型的融券市值研究代理**，事件驱动 full/fast 走的是
        AccountManager 的融券本金台账，两者不逐值等价（见 run_vectorized docstring）。
        """
        self._credit_config = credit_config
        return self

    # ── 数据注入 ──

    def add_data(self, symbol: str, data: pd.DataFrame,
                 symbol_name: str = None) -> 'VectorBacktester':
        """添加品种数据（只需 close 列 + DatetimeIndex）

        Args:
            symbol: 品种代码
            data: OHLCV DataFrame（index 为日期，含 close 列；index 可自动转换）
            symbol_name: 品种名称（可选，仅用于显示）
        """
        df = data.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        self.assets[symbol] = df
        if symbol_name:
            self._symbol_names[symbol] = symbol_name
        return self

    # ── panel 工具（融合 factor 的 Top-N 能力）──

    @staticmethod
    def make_top_n_weight_fn(panel: pd.DataFrame, top_n: int, buffer: int = 0):
        """从排名面板构造 Top-N 等权 weight_fn（含 buffer 保留，闭包维护 held 跨调仓日状态）

        [新增] 2026-08-04 融合 factor 的 panel 驱动能力：
        factor 的 FacEngine 与 VectorBacktester.run_panel 共用此工具，避免各版本复制 Top-N 逻辑。
        """
        panel = panel.copy()
        if not isinstance(panel.index, pd.DatetimeIndex):
            panel.index = pd.to_datetime(panel.index)
        dates = panel.index.sort_values()
        symbols = panel.columns.tolist()
        symbols_set = set(symbols)
        use_buffer = buffer > 0
        buffer_rank = top_n + buffer

        # 预计算每日 top 排名索引 (T × k)
        panel_arr = panel.values
        top_indices = np.argsort(-panel_arr, axis=1)[:, :max(top_n, buffer_rank if use_buffer else top_n)]
        date_to_i = {d: i for i, d in enumerate(dates)}
        held = set()

        def weight_fn(date):
            nonlocal held
            i = date_to_i.get(date)
            if i is None:                      # 调仓日不在 panel 中（数据不齐）→ 空仓
                return {}
            top_codes = {symbols[j] for j in top_indices[i, :top_n] if symbols[j] in symbols_set}
            if use_buffer:
                buffer_codes = {symbols[j] for j in top_indices[i, :buffer_rank] if symbols[j] in symbols_set}
                keep = held & buffer_codes
            else:
                keep = held & top_codes
            n_slots = top_n - len(keep)
            new_codes = [c for c in top_codes if c not in held][:n_slots]
            target = keep | set(new_codes)
            held = target
            if not target:
                return {}
            wt = 1.0 / len(target)
            return {c: wt for c in target}

        return weight_fn

    # ── 执行 ──

    def run_panel(self, panel: pd.DataFrame, top_n: int, buffer: int = 0,
                  rebalance='W', start_time=None, end_time=None) -> AccountAnalyzer:
        """panel 驱动的向量回测（factor Top-N 等权轮动）

        [新增] 2026-08-04 融合 factor 的 panel 能力：内部用 make_top_n_weight_fn
        构造 Top-N 权重，再委托 run()。factor 的 FacEngine(mode='vector') 与
        通用用户均可用此入口，无需复制 Top-N 逻辑。

        Args:
            panel: 因子排名面板, index=日期, columns=品种, 值越大越好
            top_n: 持仓品种数
            buffer: 排名缓冲数（0=严格 Top-N）
            rebalance / start_time / end_time: 同 run()
        """
        weight_fn = self.make_top_n_weight_fn(panel, top_n, buffer)
        return self.run(weight_fn, rebalance, start_time, end_time)

    def run(self, weight_fn, rebalance='W', start_time=None, end_time=None) -> AccountAnalyzer:
        """执行向量化回测

        Args:
            weight_fn: 策略权重回调 weight_fn(date) → {symbol: weight}（仅调仓日调用）
            rebalance: 调仓频率（'5D'/'D'/'W'/'M'/'ME' 或 Scheduler 对象）
            start_time / end_time: 可选时间范围（None=全数据）

        Returns:
            AccountAnalyzer(daily_assets)
        """
        if not self.assets:
            raise RuntimeError("未注入数据，请先调 add_data()")

        # 对齐交易日（所有品种 index 并集）
        dates = pd.DatetimeIndex(sorted(set().union(*[set(df.index) for df in self.assets.values()])))
        if start_time is not None:
            dates = dates[dates >= pd.Timestamp(start_time)]
        if end_time is not None:
            dates = dates[dates <= pd.Timestamp(end_time)]
        if len(dates) < 2:
            raise ValueError("回测区间不足 2 个交易日")

        return run_vectorized(self.assets, dates, list(self.assets.keys()),
                              weight_fn, rebalance, self._init_cash,
                              start_time, self._fee_config, self._credit_config)


# ============================================================
# 向量化回测核心 — [新增] 2026-08-04 从 factor/v4/v5、pms/v1 的 _run_vectorized 上移
# ============================================================
# 分层定位：原子层（无状态纯函数，矩阵回测引擎）。
#   被 VectorBacktester（流程封装）与 pms/v1（直接调用）共同复用；
#   引擎不依赖任何流程类，保持"流程依赖引擎、引擎独立"的方向。

def make_rebalance_set(dates: pd.DatetimeIndex, rebalance) -> set:
    """生成调仓日集合（**公开契约**，core / factor v61 / factor v6 / pms 四端共用唯一实现）。

    [新增] 2026-11-16 P8 收口。此前四份私有实现：
      core/backtest.py · factor/v61/engine.py · factor/v6/engine.py ·
      pms/v1/style_composer.py。
      pms 版本取 `resample(...).index`（**周期标签**）而非真实交易日：
      实测 500 个工作日输入下 D 产出 700 个日期（多 200 个周末）、M 有 6 个、
      ME 有 7 个非交易日，Y/A/Q 直接 ValueError。pms 的 fast/full 模式用
      `if current_date not in rb_dates` 判调仓，这些月份永不命中 ⇒ 整月静默不调仓。
      其余三端取 Series 的**值**（`for d in rebalance_series`），结果本就落在输入内，
      本函数原样保留该值路径作为 parity 基准（core/v61/v6 逐日期不变）。

    契约：
      1. 返回 set[pd.Timestamp]（午夜归一，沿用既有 `Timestamp(d.date())` 口径）；
      2. 字符串频率下每个结果都是 dates 中真实存在的交易日
         —— 不返回 resample 周期标签、不返回输入外日期；
      3. 支持 D / W / M / ME / Y / A / YE / Q / QE / ND（如 '5D'）；
      4. 支持 Scheduler 对象（有 .generate 方法），返回值午夜归一后必须属于
         dates；输入外日期响亮报错，不静默过滤、不把周期标签当真实交易日；
      5. 最后一个不完整周期由 resample 自然处理（与旧版一致）。

    Args:
        dates: 完整交易日序列（升序 DatetimeIndex）
        rebalance: 'D'/'W'/'M'/'ME'/'Y'/'A'/'YE'/'Q'/'QE'/'5D' 或 Scheduler

    Returns:
        set[pd.Timestamp]；字符串频率下每个元素都属于 set(dates) 的午夜归一形式

    Raises:
        ValueError: dates 为空；ND 间隔 <= 0；频率无法被 pandas 解析；
            Scheduler 返回午夜归一后不属于 dates 的调仓日。
    """
    if len(dates) == 0:
        raise ValueError('dates 为空，无法生成调仓日')

    if hasattr(rebalance, 'generate'):
        rb_dates = rebalance.generate(dates)
        normalized = {pd.Timestamp(d).normalize() for d in rb_dates}
        valid = {pd.Timestamp(d).normalize() for d in dates}
        invalid = normalized - valid
        if invalid:
            raise ValueError(f'Scheduler 返回输入外调仓日: {sorted(invalid)[:3]}')
        return normalized

    rebalance = str(rebalance)
    if rebalance.endswith('D') and rebalance[:-1].isdigit():
        interval = int(rebalance[:-1])
        if interval <= 0:
            raise ValueError(f'非法调仓间隔: {rebalance}（必须 >= 1D）')
        return {pd.Timestamp(dates[i].date())
                for i in range(interval - 1, len(dates), interval)}

    # [修复] 2026-11-16 pandas 3.x 废弃 Y/A/Q 别名，统一映射到 YE/QE。
    freq_map = {'M': 'MS', 'ME': 'ME',
                'Y': 'YE', 'A': 'YE', 'YE': 'YE',
                'Q': 'QE', 'QE': 'QE'}
    freq = freq_map.get(rebalance, rebalance)
    # [契约] 取 Series 的**值**而非 .index：resample(...).last() 的值是该周期内
    #   最后一个真实交易日，而 .index 是周期标签（可能落在周末等非交易日）。
    rebalance_series = dates.to_series().resample(freq).last().dropna()
    return {pd.Timestamp(d.date()) for d in rebalance_series}


def _make_rebalance_set(dates: pd.DatetimeIndex, rebalance) -> set:
    """[兼容] 2026-11-16 P8：实现已收口为公开 `make_rebalance_set`（四端唯一实现）。

    保留本私有名仅为不破坏既有 import（含历史回归测试与外部脚本）；
    新代码请直接使用公开名。委托不产生任何行为差异。
    """
    return make_rebalance_set(dates, rebalance)


def run_vectorized(assets: Dict[str, pd.DataFrame], dates: pd.DatetimeIndex,
                   symbols: list, weight_fn, rebalance='W',
                   initial_capital: float = 1e6, start_date=None,
                   fee_config: Optional[dict] = None,
                   credit_config: Optional[dict] = None) -> AccountAnalyzer:
    """通用向量化回测核心（矩阵近似，无 lot_size）。

    将"每日调仓权重"抽象为回调 weight_fn，统一实现：
    价格/收益率矩阵、调仓时序、费率模拟、NAV 迭代 → AccountAnalyzer。
    因子轮动（Top-N）与风格配置（预计算权重）都只需提供 weight_fn，无需复制矩阵引擎。

    调仓时序: 当日收盘后用旧权重计收益 → 调仓 → 记录净值（与事件驱动 _drive_timeline 一致）

    Args:
        assets: Dict[symbol, DataFrame(OHLCV)] — 只需 close 列
        dates: pd.DatetimeIndex — 回测交易日序列（升序）
        symbols: List[str] — 候选品种
        weight_fn: Callable[[pd.Timestamp], Dict[str, float]] — 调仓日目标权重回调
            （仅调仓日调用；返回 {symbol: weight}，权重和=1；空 dict 表示空仓）
        rebalance: 调仓频率（'5D'/'D'/'W'/'M'/'ME' 或 RebalanceScheduler 对象）
        initial_capital: 初始资金
        start_date: 可选起始日期
        fee_config: 费率 {'commission_rate', 'stamp_tax_rate', 'min_commission'}
            （默认零费；需要费率时由调用方通过此参数传入，如佣金万1 → {'commission_rate': 0.0001}）
        credit_config: [新增] 2026-11-16 P1 融券口径（**仅 vector 路径**，三态语义）：
            · None（默认）= 未声明 → 一旦 weight_fn 给出负权重即**响亮报错** ValueError
              （不再静默忽略融券成本；多空 SR 此前因此虚高）；
            · {} = 显式采用 DEFAULT_CREDIT_CONFIG（sec_rate=0.086）计息；
            · {'sec_rate': 0.0} = 显式选择零融券成本（研究用免费口径）；
            · 其他稀疏 dict = 以 DEFAULT_CREDIT_CONFIG 为默认做稀疏覆盖。
            ⚠️ 判定必须写 `credit_config is not None`，不能写 `if credit_config:`
            （{} 是"显式用默认"，不是"不启用"）。纯多头组合不受本参数影响。

            **口径声明：这是 vector 连续权重模型下的融券市值研究代理**：
                interest = Σ(-w for w<0) × nav_after_return × sec_rate × days / 360
            **不等于** AccountManager 的融券卖出净所得**本金台账**
            （core/account.py 的 CreditLedger：principal × rate × days / 360）。
            差异来源：① 市值随价格变动，代理口径的"本金"会漂移，本金台账固定在卖出时点；
            ② 分红、部分还券等场景无对应；③ vector 是固定权重连续模型，
            与事件驱动固定股数的持仓演化模型不同（见 core/AI.md）。
            ⇒ 不得宣称 vector 与 fast/full 的融券结果逐值一致。

    Returns:
        AccountAnalyzer(daily_assets)
    """
    if start_date is not None:
        dates = dates[dates >= pd.Timestamp(start_date)]
    if len(dates) < 2:
        raise ValueError("vector 回测至少需要 2 个交易日")
    sym_to_idx = {c: i for i, c in enumerate(symbols)}
    n = len(dates)

    # 价格 + 收益率矩阵 (T × N)
    price_arr = np.full((n, len(symbols)), np.nan)
    for code in symbols:
        if code in assets:
            price_arr[:, sym_to_idx[code]] = assets[code]['close'].reindex(dates).values
    returns_arr = np.nan_to_num(np.diff(price_arr, axis=0) / (price_arr[:-1] + 1e-12), nan=0.0)

    # 调仓日
    rebalance_set = make_rebalance_set(dates, rebalance)
    fee = _normalize_fee_config(fee_config)   # [简化] 2026-09-20 稀疏覆盖归一化（单点共享）

    nav = float(initial_capital)
    daily_nav = {dates[0].date(): round(nav, 2)}
    current_weights: Dict[str, float] = {}

    # [新增] 2026-11-16 P1：融券利率在循环外解析一次（三态语义见 docstring）。
    #   None = 未声明（负权重将响亮报错）；{} 走默认 sec_rate=0.086；
    #   稀疏 dict 以 DEFAULT_CREDIT_CONFIG 为默认覆盖。
    sec_rate = (None if credit_config is None
                else credit_config.get('sec_rate', DEFAULT_CREDIT_CONFIG['sec_rate']))

    for i in range(n):
        date = dates[i]

        # 1. 当日收益: 旧权重 × 当日收益率 (i-1 → i)
        if i > 0 and current_weights:
            ret = 0.0
            for c, w in current_weights.items():
                j = sym_to_idx.get(c)
                if j is not None:
                    ret += w * returns_arr[i - 1, j]
            nav *= (1.0 + ret)

        # [新增] 2026-11-16 P1：融券成本（研究代理口径，顺序硬约束）。
        #   先计收益 → 再按"调仓前旧空头"计提本自然日间隔利息 → 再调仓：
        #   ① 开仓当日利息为 0（当日尚无旧空头）；
        #   ② 当日平仓 = 先计息再平仓；
        #   ③ 周五→周一 days=3，按自然日而非交易日；
        #   ④ 新开仓不承担上一区间利息（用 current_weights 旧值）；
        #   ⑤ 计息基准 nav 是"收益后、扣息前"，调仓的 trade_nav 则是扣息后的值。
        if i > 0 and sec_rate and current_weights:
            days = (date.date() - dates[i - 1].date()).days
            if days > 0:
                short_val = sum(-w for w in current_weights.values() if w < 0) * nav
                if short_val > 0:
                    nav -= short_val * sec_rate * days / 360

        # 2. 调仓 (收盘后)
        if date in rebalance_set:
            new_weights = weight_fn(date) or {}

            # [新增] 2026-11-16 P1：负权重必须显式声明融券口径，否则响亮报错。
            #   检查放在 weight_fn 返回时（weight_fn 是惰性回调，不能入口预取）。
            #   依据：未声明时融券成本被静默忽略，多空 SR 因此虚高。
            if credit_config is None and any(w < 0 for w in new_weights.values()):
                raise ValueError(
                    f'vector 路径检测到负权重（{date}），但未声明 credit_config ⇒ '
                    f'融券成本将被静默忽略。请二选一：\n'
                    f'  ① 传 credit_config={{}}        → 使用默认融券利率 '
                    f'{DEFAULT_CREDIT_CONFIG["sec_rate"]}\n'
                    f'  ② 传 credit_config={{"sec_rate": 0.0}} → 显式选择零融券成本（研究用）\n'
                    f'或改用 mode="full"（但指数池因整手约束会失真，见 core/AI.md）')

            # [修复] 2026-11-16 P2/P3：正负权重增量分解 + 固定 trade_nav + 汇总扣费。
            #   原实现两个缺陷：
            #     ① `if current_weights:` 使**空仓建仓 / 全平后再建仓**完全不计费
            #        （实测：空仓→多头 1.0 费 0，应为 300；空仓→空头费 0，应为 1300）；
            #     ② 买卖判据 `w > new_weights.get(c,0)` 假设权重为正，
            #        使**空头平仓（-1→0）**两个分支都漏（实测费 0，应为 300）。
            #        注：非空纯多头加仓旧逻辑已计费、空翻多旧逻辑已得 600，不在缺陷内。
            #   现用 set 并集遍历 + 增量符号分解，统一覆盖多空/开平/翻向/建仓。
            #
            #   [为什么固定 trade_nav] 若逐品种立即扣费，下一品种成交额会基于已扣费
            #   的 nav → 费用依赖品种遍历顺序，set 哈希顺序进入数值语义。
            #   固定调仓前净值基准可消除该顺序噪声（顺序无关性有回归锁定）。
            #
            #   [为什么阈值 1e-9] 权重浮点相减会留下 ~1e-16 残差，乘以 nav 后约 1e-10 元；
            #   若沿用 `> 0`，残差成交额会触发 min_commission（如 5 元）的误收。
            #   1e-9 元以下视为无成交，常规数值下与旧公式逐位等价。
            trade_nav = nav
            sell_val = 0.0
            buy_val = 0.0
            for c in set(current_weights) | set(new_weights):
                a = current_weights.get(c, 0.0)      # 旧权重
                b = new_weights.get(c, 0.0)          # 新权重
                if b < a:                            # 净卖出（含卖空开仓、多翻空两腿）
                    sell_val += (a - b) * trade_nav
                elif b > a:                          # 净买入（含买平空、空翻多两腿）
                    buy_val += (b - a) * trade_nav

            # 卖出一次、买入一次（最低佣金粒度本阶段**不改**，见 P4 待确认项）
            if sell_val > 1e-9:
                # [收口] 2026-09-27 走 account._stock_fee 唯一实现（round_digits=None 保持本路径历史不 round 口径）
                commission, stamp_tax = _stock_fee(sell_val, True, fee, round_digits=None)
                nav -= commission
                nav -= stamp_tax
            if buy_val > 1e-9:
                commission, _ = _stock_fee(buy_val, False, fee, round_digits=None)
                nav -= commission

            current_weights = new_weights

        daily_nav[date.date()] = round(nav, 2)

    return AccountAnalyzer(daily_assets=daily_nav)
