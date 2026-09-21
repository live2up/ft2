#这个是回测引擎，尽量精简导入的模块
from collections import OrderedDict
from .storage import context, _Cache
from .account import AccountManager, FastAccount
import pandas as pd

class Engine:
    """回测引擎 — 时间线驱动

    与 GM 架构的核心差异：
        GM 的引擎是 C SDK（.pyd/.dll），Python 层只做事件分发。GM 的 cache 和 account
        放全局 context，因为每进程只有一个数据源（C SDK 推送），不存在多引擎场景。
        
        本框架是纯 Python 引擎，同一进程可运行多个 Engine 实例（基准+策略）。
        因此 _cache、bar_data_set、account 归 Engine 实例所有，天然隔离。

    [重构] 2026-06-09 _cache 和 bar_data_set 移入 Engine 实例
    [重构] 2026-06-09 account 移入 Engine 实例：
        - 每实例独立账户，无需 account.reset()
        - 策略通过 context.account 访问（委托到活跃 Engine）
        - 实盘时替换为 RealBroker，接口不变
    """
    def __init__(self, init_cash=1e6, fee_config=None, future_config=None,
                 account_type='stock', credit_config=None):
        self.init_cash = init_cash
        self.timeline = OrderedDict()
        self.cache_count = 100
        self._cache = _Cache()
        self.bar_data_set = set()
        # [新增] 2026-08-04 方案A：期货统一默认规格（future_config 与 fee_config 平级）
        # [新增] 2026-09-18 account_type：账户类型（口径分流；[当晚修订] 默认 'stock'——指数代
        #   ETF 主场景为现货语义；'futures' = 合约口径显式声明，见 docs §18.6）
        # [新增] 2026-09-21 credit_config：两融统一参数（**唯一参数来源**）—— 补齐 Engine 层
        #   透传（此前只有 AccountManager 直构能传，Backtester.set_credit_config 无从落地）；
        #   不传 = 全默认，未调用 credit_* 时信用层零激活 ⇒ 现有路径逐位不变
        self.account = AccountManager(init_cash=init_cash, fee_config=fee_config,
                                      future_config=future_config,
                                      account_type=account_type,
                                      credit_config=credit_config)
        self.fast_account = None  # 每次 run_fast() 时重建
        # [新增] 2026-06-23 代码→品种名称映射，由 add_data(symbol_name=...) 填充
        #   _drive_timeline 启动时注入到 account._symbol_names，analyzer 报告查表显示
        self._symbol_names: dict = {}

    def set_cache_count(self, cache_count):
        self.cache_count = cache_count

    # [重构] 2026-06-09 缓存管理方法移入 Engine（原 context 委托方法）
    def _init_cache(self, symbol, freq, format, fields, count):
        self._cache.init_cache(symbol, freq, format, fields, count)

    def _has_cache(self, symbol, freq):
        return self._cache.has_cache(symbol, freq)

    def _rm_cache(self, symbol, freq):
        self._cache.rm_cache(symbol, freq)

    def _add_data_to_cache(self, symbol, freq, data):
        if data is None:
            return
        self._cache.add_data(symbol, freq, data)

    def _add_bar2bar_data_cache(self, bar):
        """逐 bar 加入缓存（去重）"""
        kk = (bar["symbol"], bar["frequency"], bar["eob"])
        if kk in self.bar_data_set:
            from .storage import logger
            logger.debug("bar data %s 已存在, 跳过不加入", kk)
        else:
            self._add_data_to_cache(bar["symbol"], bar["frequency"], bar)
            self.bar_data_set.add(kk)

    def add_data(self, symbol, freq, data, symbol_name=None):
        """加载数据到时间线

        [新增] 2026-06-23 symbol_name 参数：品种名称（可选）
            传入后记录到 self._symbol_names，_drive_timeline 启动时注入到 account._symbol_names，
            analyzer 报告时查表显示品种名称。
            名称不进入 bar（策略 on_bar 不需要），不进入 TradeRecord（交易记录保持纯净），
            仅作为元数据流向 analyzer 报告。
            不传时名称表为空，analyzer 不显示名称列，行为与改动前一致。

        自动适配数据源：
            若未显式传入 symbol_name，但 data 含 'symbol_name' 或 'name' 列，则自动提取。
            优先级：显式参数 > symbol_name列 > name列 > 空
        """
        # [新增] 2026-06-23 自动适配数据源：未显式传参时，从 data 列提取品种名称
        #   优先级：显式 symbol_name > df['symbol_name'] > df['name'] > 空
        #   [修复] 2026-06-23 NaN 值过滤 + DataFrame/list fallback 行为统一 + 空 df 防御
        if symbol_name is None:
            if isinstance(data, pd.DataFrame):
                if len(data) > 0:
                    val = data.iloc[0].get('symbol_name')
                    if pd.isna(val) or not val:
                        val = data.iloc[0].get('name')
                    if pd.notna(val) and val:
                        symbol_name = val
            elif isinstance(data, list) and data:
                first = data[0]
                val = first.get('symbol_name')
                if pd.isna(val) or not val:
                    val = first.get('name')
                if pd.notna(val) and val:
                    symbol_name = val

        if isinstance(data, pd.DataFrame):
            data = data.to_dict('records')

        # [新增] 2026-06-23 记录品种名称到名称表，供 _drive_timeline 注入到 account
        #   名称不注入 bar，不进入 TradeRecord，仅作为元数据供 analyzer 查表
        if symbol_name:
            self._symbol_names[symbol] = str(symbol_name)

        params = context.get_subscribe_params(symbol, freq)
        if params is None:
            sample_bar = data[0]
            fields = list(sample_bar.keys())
            count = self.cache_count
            format_ = None
        else:
            sample_bar = data[0]
            available_fields = set(sample_bar.keys())
            requested_fields = params['fields'] or list(available_fields)
            fields = [f for f in requested_fields if f in available_fields]
            count = params.get('count', self.cache_count)
            format_ = params.get('format')

        if not self._has_cache(symbol, freq):
            self._init_cache(symbol, freq, format=format_, fields=fields, count=count)

        for bar in data:
            bar['symbol'] = symbol
            bar['frequency'] = freq
            eob = bar.get('eob')
            if eob is None:
                continue

            eob = self._normalize_eob(eob)
            bar['eob'] = eob

            if eob in self.timeline:
                for b in self.timeline[eob]:
                    if b['symbol'] == symbol and b['frequency'] == freq:
                        b.update(bar)
                        break
                else:
                    self.timeline[eob].append(bar)
            else:
                self.timeline[eob] = [bar]

    @staticmethod
    def _normalize_eob(eob):
        """规范化 bar 结束时间：纯日期(00:00:00) → 15:00，已有时间的不动"""
        ts = pd.Timestamp(eob)
        if ts.hour == 0 and ts.minute == 0 and ts.second == 0:
            return ts.replace(hour=15, minute=0, second=0)
        return ts

    def run(self, strategy, start_time, end_time):
        if isinstance(strategy, type):
            strategy = strategy()
        self._drive_timeline(strategy, start_time, end_time, snapshot=True)

    def run_fast(self, strategy, start_time, end_time):
        """快速回测：替换 self.account 为 FastAccount，策略统一用 ctx.account 下单。

        跑完时间线后从 FastAccount.daily_assets 构造 AccountAnalyzer，
        跳过快照聚合和 FIFO 交易匹配，约 6x 快于 full 模式。

        策略契约：
        - ctx.account 在 fast 模式下指向 FastAccount (接口兼容 AccountManager)
        - 策略调用 ctx.account.order_percent/order_volume 下单 (自动扣费)
        - 引擎在 on_bar 后自动调用 ctx.account.mark() 记录日末净值

        Returns:
            AccountAnalyzer: 统一分析器 (仅资产指标可用，交易指标返回 None)
        """
        from .analyzer import AccountAnalyzer
        if isinstance(strategy, type):
            strategy = strategy()

        # 替换 account 为 FastAccount，策略 ctx.account 透明切换
        # [新增] 2026-09-18 account_type 透传（账户类型分流对 fast 模式同样生效）
        original_account = self.account
        self.fast_account = FastAccount(self.init_cash, original_account.fee_config,
                                        getattr(original_account, 'future_config', None),
                                        account_type=getattr(original_account, 'account_type', 'stock'),
                                        # [新增] 2026-09-21 credit_config 透传（fast 模式两融一致）
                                        credit_config=getattr(original_account, 'credit_config', None))
        self.account = self.fast_account

        try:
            self._drive_timeline(strategy, start_time, end_time, snapshot=False)
            daily = self.fast_account.daily_assets
            if not daily:
                raise RuntimeError(
                    "fast 模式未产生任何净值记录。"
                    "请确认策略在 on_bar 中调用了 order_percent/order_volume。"
                )
            return AccountAnalyzer(daily_assets=daily)
        finally:
            self.account = original_account

    # ── 内部时间线驱动 (run/run_fast 共用) ──
    def _drive_timeline(self, strategy, start_time, end_time, snapshot=True):
        """时间线驱动循环：逐 bar → on_bar → (可选)take_snapshot

        start/end 取传入值与时间线边界的交集：传入超出范围自动 clamp。
        init_snapshot 锚定时间线上 start_time 之前的最后一根 bar（而非日历-1天）。
        """
        sorted_times = sorted(self.timeline.keys())
        if not sorted_times:
            return

        start_time = pd.Timestamp(start_time)
        end_time = pd.Timestamp(end_time)
        if end_time.hour == 0 and end_time.minute == 0 and end_time.second == 0:
            end_time = end_time.replace(hour=23, minute=59, second=59)

        # clamp 到时间线范围
        t_min, t_max = sorted_times[0], sorted_times[-1]
        if start_time < t_min:
            start_time = t_min
        if end_time > t_max:
            end_time = t_max
        if start_time > end_time:
            return

        prev_engine = context._active_engine
        context._active_engine = self

        try:
            # [新增] 2026-06-23 注入品种名称表到 account，analyzer 报告时查表显示品种名称
            #   FastAccount 无 _symbol_names 属性，hasattr 守卫跳过；run_fast 模式下名称不参与回测
            if hasattr(self.account, '_symbol_names'):
                self.account._symbol_names = self._symbol_names

            _add_bar = self._add_bar2bar_data_cache
            _snapshot = self.account.take_snapshot if snapshot else None

            # [修复] 2026-06-21 fast 模式也记录初始净值，对齐 full 模式的天数
            prev = [t for t in sorted_times if t < start_time]
            if prev:
                init_date = prev[-1]
            else:
                init_date = start_time - pd.Timedelta(days=1)
            if snapshot:
                self.account.init_snapshot(init_date)
            elif hasattr(self.account, 'init_snapshot'):
                self.account.init_snapshot(init_date.date())

            for current_time, bars in sorted(self.timeline.items()):
                context._current_time = current_time

                for bar in bars:
                    _add_bar(bar)

                # [优化] 2026-06-21 注入 bar 价格到 FastAccount，消除 mark()/get_account() 中的 _get_price 开销
                if hasattr(self.account, 'update_prices'):
                    self.account.update_prices(bars)

                if start_time <= current_time <= end_time:
                    strategy.on_bar(context, bars)
                    if _snapshot:
                        _snapshot()
                    elif hasattr(self.account, 'mark'):
                        self.account.mark()
        finally:
            context._active_engine = prev_engine


# [重构] 2026-06-09 移除全局 engine 实例
#   旧架构：全局 engine + 全局 account，需手动 reset()
#   新架构：每次回测创建 Engine(init_cash=...) 新实例，内置独立账户
