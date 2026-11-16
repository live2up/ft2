"""
账户分析器模块 — 统一回测绩效分析入口

══════════════════════════════════════════════════════════════════════════════
构造方式（两种输入路径，最终对齐到 Dict[date, float]）
══════════════════════════════════════════════════════════════════════════════

Path 1 — 快照模式（full 回测）:
    Engine.run() 每 bar 后调用 take_snapshot() → 逐日 AccountSnapshot
    → AccountAnalyzer(account=engine.account)
    → _aggregate_daily_assets(snapshots) → _daily_assets (Dict[date, float])
    → _calculate_profit(trade_records)   → _trade_profits (FIFO 逐笔盈亏)
    可用指标: 收益 + 风险 + 交易（全部）

Path 2 — 净值模式（fast 回测 / 外部数据）:
    Engine.run() + 策略自管持仓 → 手动记录 daily_assets dict
    → AccountAnalyzer(daily_assets={date: nav, ...})
    → _daily_assets 直接赋值, _trade_profits = []
    可用指标: 收益 + 风险（交易类返回 None）

数据一致性:
    两条路径的 _daily_assets 均为逐日净值 (cash + Σ持仓市值)，
    Engine.run() 每 bar 触发 on_bar + take_snapshot，密度一致。

══════════════════════════════════════════════════════════════════════════════
内部数据流
══════════════════════════════════════════════════════════════════════════════

    __init__
      ├─ _daily_assets (Dict[date, float])     ← 核心: 所有资产指标依赖此数据
      └─ _trade_profits (List[Dict])           ← 仅 Path 1: 交易指标来源

    getTimeRange(period) → sliced_data (惰性缓存)
      ├─ 'values'   (np.array)  → max_drawdown / ulcer_index
      ├─ 'returns'  (np.array)  → volatility / var / cvar / sortino
      └─ 'daily_assets' (dict)  → return_rate

    @metric 方法 → 资产指标 (13个: 收益2 + 风险11) + 交易指标 (6个)

    _build_report_data() → to_notebook() / to_excel()
      ├─ 无基准 → 基础信息 + 收益 + 风险
      └─ 有基准 → 临时 AccountAnalyzer(daily_assets=aligned) 跑同构 metrics → 对比表

══════════════════════════════════════════════════════════════════════════════
使用示例
══════════════════════════════════════════════════════════════════════════════

    # full 模式 — 完整分析（含交易指标）
    >>> analyzer = AccountAnalyzer(account=engine.account)
    >>> analyzer.sharpe_ratio()        # 0.85
    >>> analyzer.win_rate()            # 0.62（仅 Path 1 可用）
    >>> analyzer.to_notebook("回测报告")

    # fast 模式 — 轻量分析（仅资产指标）
    >>> analyzer = AccountAnalyzer(daily_assets={date(2024,1,2): 1e6, ...})
    >>> analyzer.sharpe_ratio()        # 0.85
    >>> analyzer.win_rate()            # None（Path 2 无交易记录）
    >>> analyzer.to_notebook("回测报告")  # 无交易记录段

    # 时间区间切片
    >>> analyzer.getTimeRange('3m')    # 切到近 3 月
    >>> analyzer.volatility()          # 近 3 月波动率
    >>> analyzer.getTimeRange()        # 恢复全区间

    # 基准对比
    >>> analyzer.set_benchmark(bench_daily_assets, '沪深300')
    >>> analyzer.to_notebook("策略 vs 基准")
"""
from collections import defaultdict
from dateutil.relativedelta import relativedelta
import logging
import math
import numpy as np
import os
from datetime import datetime, date
from typing import Dict, List, Tuple, Optional
from functools import wraps
# [修复] 2026-05-30 _calculate_profit 需要用 OrderSide 枚举做比较
from .account import OrderSide, PositionEffect, PositionSide


# [新增] 2026-11-16 P9：指标计算异常留痕（_collect_metrics 不再静默吞噬）。
logger = logging.getLogger(__name__)

# [修复] 2026-11-16 浮点除零判据：精确 == 0 会漏过浮点残差并产出天文比率。
_EPS_ZERO = 1e-12


def _is_zero(x: float) -> bool:
    """None、非有限值或绝对值小于 1e-12 时视为不可作分母的零。"""
    if x is None:
        return True
    if not np.isfinite(x):
        return True
    return abs(x) < _EPS_ZERO


def _is_valid_nav_start(x) -> bool:
    """净值首值有效性（[新增] 2026-11-16 P6）。

    ⚠️ 不能复用 _is_zero（1e-12 **残差**阈值）：净值是**绝对值**不是残差。
    实测 [1e-16, 1.2e-16, 0.9e-16] 是合法序列（-10% / MDD -25%，尺度不变），
    若套 _is_zero 会被误判为零 → 指标全部返回 None（过度拒绝）。
    判据只需「有限且为正」：首值是除法基准，0 / 负值 / NaN / ±inf 都不可作基准。
    """
    if x is None:
        return False
    if not np.isfinite(x):
        return False
    return x > 0


def _is_finite_nav_series(values) -> bool:
    """净值序列是否可用于收益/回撤计算（[新增] 2026-11-16 P6）。

    两条硬要求：
      ① 首值有限且为正（除法基准，见 _is_valid_nav_start）；
      ② 全序列有限 —— 含 NaN/±inf 时不得产出"看似正常"的指标。
         此前含 NaN 时 max_dd_duration / max_dd_recovery 会返回**虚假的 0**，
         return_rate 则无视中间 NaN 给出确定数值（静默算错）。
    注意：序列**后续**出现 0 是合法的（真实 -100% 回撤），不在此拦截；
    极小正首值（如 1e-16）同样合法，比率类指标对其尺度不变。
    """
    if values is None or len(values) == 0:
        return False
    if not _is_valid_nav_start(values[0]):
        return False
    return bool(np.isfinite(values).all())


# ============================================================================
# 指标装饰器
# ============================================================================

def metric(name: str = None, group: str = '', desc: str = '', 
           fmt: str = '.2f', order: int = 99):
    """
    指标装饰器，用于标记分析方法
    
    Args:
        name: 指标名称，默认使用函数名
        group: 指标分组，如 '收益'、'风险'、'交易'，用于自动分组展示
        desc: 指标描述（可选），输入到 notebook metric-desc 标签
        fmt: 输出格式，默认 '.1%'（百分比）。可选 '.2f'、'.1f'
            仅影响 to_notebook / to_excel 的输出，不改变方法返回值
        order: 排序号，用于报告中的顺序
    
    Usage:
        @metric(name='夏普比率', group='风险', fmt='.2f', order=30)
        @metric(name='年化波动率', group='风险', order=20)
    """
    def decorator(func):
        @wraps(func)
        def wrapper(self, *args, **kwargs):
            return func(self, *args, **kwargs)
        
        wrapper._is_metric = True
        wrapper._metric_name = name or func.__name__
        wrapper._metric_group = group
        wrapper._metric_desc = desc
        wrapper._metric_fmt = fmt
        wrapper._metric_order = order
        return wrapper
    return decorator



# ============================================================================
# 账户分析类
# ============================================================================

class AccountAnalyzer:
    """
    账户分析器 — 基于快照的绩效分析、指标计算与报告输出

    核心原则：计算层返回纯数字，呈现层通过 @metric.fmt 控制格式。
    新增指标只需加 @metric(group='收益/风险/交易')，to_notebook/to_excel 自动拾取。

    AccountAnalyzer
    ├── __init__()                      # 三种数据源: account / daily_assets(dict) / daily_assets(list)
    │
    ├── [属性]                          # 对外只读 copy
    │   ├── daily_assets                #  Dict[date, float] 每日净值
    │   └── trade_profits               #  List[Dict] 逐笔盈亏 (symbol/profit/open_time/...)
    │
    ├── [基准对比]                      # 2026-06-02 新增
    │   └── set_benchmark()             #  注入基准日净值 → to_notebook() 懒计算对比 Table + 净值叠加 + 超额曲线
    │
    ├── [时间区间切片]                  # 缓存 sliced_data，各指标共享预计算结果
    │   ├── getTimeRange()              #  设置区间: 默认/'all'/'3m'/'1y'/自定义起止 → 预计算 values/returns
    │   └── _ensure_sliced_data()       #  惰性初始化，首次调用指标时自动 fallback 到全区间
    │
    ├── [指标计算 @metric]              # 声明式驱动，按 group 分组 (收益/风险/交易)
    │   ├── [收益] return_rate          #  累计收益率
    │   ├── [收益] annualized_return    #  年化收益率
    │   ├── [风险] volatility           #  年化波动率
    │   ├── [风险] max_drawdown         #  最大回撤 (返回 Tuple[rate, peak_date, trough_date])
    │   ├── [风险] max_dd_duration      #  最大回撤持续天数 (波峰→波谷)
    │   ├── [风险] max_dd_recovery      #  最大回撤恢复天数 (波谷→前高, 未恢复为空)
    │   ├── [风险] sharpe_ratio         #  夏普比率
    │   ├── [风险] sortino_ratio        #  索提诺比率 (仅下行风险)
    │   ├── [风险] upi                  #  溃疡绩效指数 (Ulcer Performance Index)
    │   ├── [风险] ulcer_index          #  溃疡指数
    │   ├── [风险] calmar_ratio         #  卡尔玛比率 (年化收益/|最大回撤|)
    │   ├── [风险] var                  #  VaR(95%)
    │   ├── [风险] cvar                 #  CVaR(95%)
    │   ├── [交易] win_rate             #  胜率
    │   ├── [交易] avg_profit_loss_ratio #  平均盈亏比
    │   ├── [交易] avg_holding_period   #  平均持仓天数
    │   ├── [交易] position_holding_ratio  #  持仓天数比例
    │   ├── [交易] kelly_criterion      #  凯利最优仓位
    │   ├── [交易] kelly_fraction       #  半凯利仓位
    │   ├── avg_profit()                #  (辅助) 平均盈利, 支持 amount/percentage 模式
    │   └── avg_loss()                  #  (辅助) 平均亏损
    │
    ├── [指标收集]                      # _collect_metrics() 遍历 @metric → to_notebook/to_excel 自动拾取
    │   ├── _collect_metrics()          #  收集所有 @metric 方法 → {name: {value, group, fmt, desc}}
    │   ├── metrics()                   #  公开入口
    │   └── returns()                   #  批量多区间收益率 ('1m,3m,1y')
    │
    ├── [查询]
    │   ├── get_daily_total_assets()    #  返回内部 _daily_assets
    │   ├── get_largest_profit_trades() #  盈利 Top N
    │   └── get_largest_loss_trades()   #  亏损 Top N
    │
    ├── [导出]
    │   ├── to_notebook()               #  HTML 交互式报告，header/footer 回调可选插入自定义内容
    │   └── to_excel()                  #  Excel (Sheet: 指标分析/每日资产/交易记录) + 业绩图
    │
    └── [底层]
        ├── _aggregate_daily_assets()   #  快照列表 → Dict[date, nav] (同日期取最后)
        └── _calculate_profit()         #  FIFO 匹配计算逐笔盈亏
    """

    def __init__(self, account=None, daily_assets=None):
        """
        初始化账户分析器
        
        支持两种数据输入方式：
        1. 传入 account 实例：自动聚合快照为日数据，并计算交易盈亏
        2. 传入 daily_assets：直接使用外部提供的日数据（不计算交易盈亏）
        
        Args:
            account: AccountManager 实例，提供原始快照数据
                   如果提供，将自动调用 _aggregate_daily_assets 聚合日数据
            daily_assets: 外部每日资产数据，支持两种格式：
                         - List[Dict]: [{'date': date(2024,1,1), 'assets': 100000}, ...]
                         - Dict[date, float]: {date(2024,1,1): 100000, ...}
                        如果提供，将优先使用此数据而非 account 的快照
            
        Example:
            >>> # 方式 1：使用 account 实例
            >>> analyzer = AccountAnalyzer(account=my_account)
            >>> 
            >>> # 方式 2：使用外部日数据（List 格式）
            >>> daily_data = [
            ...     {'date': date(2024, 1, 1), 'assets': 100000},
            ...     {'date': date(2024, 1, 2), 'assets': 101000},
            ... ]
            >>> analyzer = AccountAnalyzer(daily_assets=daily_data)
            >>> 
            >>> # 方式 3：使用外部日数据（Dict 格式）
            >>> daily_dict = {date(2024,1,1): 100000, date(2024,1,2): 101000}
            >>> analyzer = AccountAnalyzer(daily_assets=daily_dict)
        """
        self.account = account
        self.risk_free_rate = 0.02
        # [新增] 2026-06-16 统一置信水平参数，var/cvar 复用
        self.confidence = 0.95
        self.sliced_data = None
        # [新增] 2026-06-02 基准对比支持
        #   通过 set_benchmark() 注入基准日净值数据，to_notebook() 自动生成对比 section
        #   对比指标通过懒计算与策略日期对齐，避免时间切片不一致
        self._bench_assets = None   # Dict[date, float] 基准每日净值
        self._bench_label = ""      # str 基准名称
        
        if daily_assets is not None:
            if isinstance(daily_assets, dict):
                self._daily_assets = daily_assets
            else:
                self._daily_assets = {item['date']: item['assets'] for item in daily_assets}
            self._trade_profits = []
        elif account:
            self._daily_assets = self._aggregate_daily_assets(account.snapshots)
            self._trade_profits = self._calculate_profit(account.trade_records)
        else:
            self._daily_assets = {}
            self._trade_profits = []

        # base_dir=None 表示走 cwd；调用方可设 analyzer.base_dir 或
        # 在 to_notebook(..., base_dir=...) 传参指定输出目录。
        self.base_dir = None

    @property
    def daily_assets(self) -> Dict:
        """
        获取每日资产净值的副本
        
        返回内部存储的每日资产数据的浅拷贝，防止外部修改
        数据格式：{date: nav}
        
        Returns:
            Dict[date, float]: 每日资产净值字典的副本
            
        Example:
            >>> assets = analyzer.daily_assets
            >>> print(f"最新资产：{assets[max(assets.keys())]}")
        """
        return self._daily_assets.copy()

    @property
    def trade_profits(self) -> List:
        """
        获取交易盈亏记录的副本
        
        返回内部存储的交易盈亏数据的浅拷贝，防止外部修改
        每笔交易记录包含：symbol, profit, open_time, close_time 等信息
        
        Returns:
            List[Dict]: 交易盈亏记录列表的副本
            
        Example:
            >>> profits = analyzer.trade_profits
            >>> total_profit = sum(t['profit'] for t in profits)
            >>> print(f"总盈利：{total_profit}")
        """
        return self._trade_profits.copy()

    # ------------------------------------------------------------------------
    # 基准对比支持
    # ------------------------------------------------------------------------
    # [新增] 2026-06-02 注入基准日净值数据，to_notebook() 自动生成对比 section
    #   数据格式与 _daily_assets 保持一致：Dict[date, float] 或 List[{'date': d, 'assets': v}]
    #   指标计算采用懒加载：在 to_notebook() 里按策略日期对齐后，创建临时 AccountAnalyzer
    #   跑一次 metrics()，保证基准指标与策略指标完全同构（同一套 @metric 方法）
    #   方法返回 self 以支持链式调用

    def set_benchmark(self, daily_assets, label: str = "基准") -> 'AccountAnalyzer':
        """
        注入基准日净值数据，开启对比分析模式。

        设计说明：
            GM 在终端 GUI 中选基准指数，后台 RPC 拉收益率画线，SDK 不暴露 API。
            本框架通过 set_benchmark() 注入任意策略的日净值（通常是 BenchHolder
            的结果），由 AccountAnalyzer 内部做日期对齐、同构指标计算和对比输出。
            对比链路纯 Python，不依赖 GUI。

        基准指标在 to_notebook() 中懒计算：
        - 按策略当前日期范围对齐
        - 内部运行 AccountAnalyzer(daily_assets=aligned) 获取同构指标
        - 自动生成对比 Table + 净值叠加图 + 超额曲线

        Args:
            daily_assets: 基准每日资产净值，支持两种格式：
                         - Dict[date, float]: {date(2020,1,2): 100000, ...}
                         - List[Dict]: [{'date': date(2020,1,2), 'assets': 100000}, ...]
            label: 基准名称，显示在图例和指标中

        Returns:
            self，支持链式调用

        Example:
            bench_analyzer = run_backtest(bars, BenchHolder(), '基准')
            strategy_analyzer.set_benchmark(bench_analyzer.daily_assets, '国证A指')
            strategy_analyzer.to_notebook("策略 vs 基准")
        """
        if isinstance(daily_assets, dict):
            self._bench_assets = daily_assets
        else:
            self._bench_assets = {item['date']: item['assets'] for item in daily_assets}
        self._bench_label = label
        return self

    # ------------------------------------------------------------------------
    # 链式调用方法（支持 @metric 装饰器）
    # ------------------------------------------------------------------------

    _periods_map = {
        '1m': relativedelta(months=1),
        '3m': relativedelta(months=3),
        '6m': relativedelta(months=6),
        '1y': relativedelta(years=1),
        '2y': relativedelta(years=2),
        '3y': relativedelta(years=3),
        '5y': relativedelta(years=5),
        'all': None
    }

    def _ensure_sliced_data(self) -> Optional[Dict]:
        """
        确保切片数据已初始化
        
        如果 sliced_data 为 None，自动调用 getTimeRange() 初始化全数据
        
        Returns:
            Dict: 切片数据，格式为：
                {
                    'startDate': date,
                    'endDate': date,
                    'baseDate': date,
                    'daily_assets': Dict
                }
                数据不足时返回 None
        """
        if self.sliced_data is None:
            self.getTimeRange()
        return self.sliced_data

    def getTimeRange(self, period_or_start=None, end=None) -> Optional[Dict]:
        """
        获取时间区间信息并缓存切片数据
        
        Args:
            period_or_start: 
                - None: 使用全部数据
                - str: 周期字符串，如 '1m', '3m', '6m', '1y', 'all'
                - date: 自定义开始日期
            end: 结束日期（当 period_or_start 为 date 时使用）
        
        Returns:
            Dict: 时间区间信息，格式为：
                {
                    'startDate': date,      # 区间起始日期
                    'endDate': date,        # 区间结束日期
                    'baseDate': date,       # 基准日日期
                    'daily_assets': Dict    # 切片后的日资产数据
                }
                数据不足时返回 None
            
        Example:
            >>> timeRange = analyzer.getTimeRange('3m')
            >>> print(timeRange['startDate'], timeRange['endDate'])
            >>> timeRange = analyzer.getTimeRange(date(2024,1,1), date(2024,6,30))
        """
        if not self._daily_assets:
            return None
        
        dates = sorted(self._daily_assets.keys())
        if len(dates) < 2:
            return None
        
        all_benchmark = dates[0]
        all_start = dates[1]
        all_end = dates[-1]
        
        if period_or_start is None:
            start_date = all_start
            end_date = all_end
            benchmark_date = all_benchmark
        elif isinstance(period_or_start, str):
            if period_or_start == 'all':
                start_date = all_start
                end_date = all_end
                benchmark_date = all_benchmark
            else:
                delta = self._periods_map.get(period_or_start)
                if delta is None:
                    start_date = all_start
                    end_date = all_end
                    benchmark_date = all_benchmark
                else:
                    calculated_start = dates[-1] - delta
                    valid_dates = [d for d in dates if d <= calculated_start]
                    raw_start = max(valid_dates) if valid_dates else all_start
                    
                    if raw_start == all_start:
                        start_date = all_start
                        end_date = all_end
                        benchmark_date = all_benchmark
                    else:
                        prev_dates = [d for d in dates if d < raw_start]
                        benchmark_date = max(prev_dates) if prev_dates else all_benchmark
                        start_date = raw_start
                        end_date = all_end
        else:
            raw_start = period_or_start or all_start
            raw_end = end or all_end
            
            if raw_start < all_start:
                raw_start = all_start
            
            prev_dates = [d for d in dates if d < raw_start]
            if prev_dates:
                benchmark_date = max(prev_dates)
            else:
                benchmark_date = all_benchmark
            
            start_date = raw_start
            end_date = raw_end
        
        sliced_assets = {
            d: v for d, v in self._daily_assets.items()
            if benchmark_date <= d <= end_date
        }
        
        # ====================================================================
        # 性能优化：预计算基础数据
        # ====================================================================
        # 在切片数据时一次性计算所有指标需要的基础数据，避免重复计算
        # 
        # 优化效果：
        # 1. 日收益率只需计算一次，volatility/var/cvar/sortino_ratio 等方法共享
        # 2. 使用 NumPy 向量化计算，比循环快 10-50 倍
        # 3. 后续指标方法直接使用预计算结果，无需重复排序和计算
        # ====================================================================
        
        # 排序日期列表（用于后续索引）
        dates = sorted(sliced_assets.keys())
        
        # 资产值数组（NumPy 向量化计算的基础）
        values = np.array([sliced_assets[d] for d in dates])
        
        # 日收益率数组（向量化计算：今日/昨日 - 1）
        # 公式：(values[1:] - values[:-1]) / values[:-1]
        # 等价于：[values[i]/values[i-1] - 1 for i in range(1, len(values))]
        # 但 NumPy 向量化版本快 20-50 倍
        # [修复] 2026-11-16 P6/P7：无效净值（0/NaN）触发的逐元素 RuntimeWarning
        #   在此屏蔽（实测零首值单日 9 条、坏基准报告 18 条）。
        #   ⚠️ 这不是"掩盖计算错误"：序列是否可用由上层指标守卫
        #   `_is_finite_nav_series` 统一判定并返回 None + 诊断，警告只是噪声；
        #   正常有限序列走同一公式，数值逐位不变。
        if len(values) > 1:
            with np.errstate(divide='ignore', invalid='ignore'):
                daily_returns = (values[1:] - values[:-1]) / values[:-1]
        else:
            daily_returns = np.array([])
        
        self.sliced_data = {
            'startDate': start_date,
            'endDate': end_date,
            'baseDate': benchmark_date,
            'daily_assets': sliced_assets,  # 原始数据（兼容旧代码）
            'dates': dates,                  # 排序后的日期列表
            'values': values,                # 资产值数组（用于最大回撤、Ulcer Index 等）
            'returns': daily_returns         # 日收益率数组（用于波动率、VaR、CVaR、索提诺比率等）
        }
        
        return self.sliced_data

    @metric(name='累计收益率', group='收益', fmt='.1%', desc='统计期间内的总收益率', order=10)
    def return_rate(self) -> Optional[float]:
        """计算累计收益率（链式调用版本）"""
        if not self._daily_assets:
            return None
        
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        sliced_data = sliced_data_info['daily_assets']
        
        if len(sliced_data) < 2:
            return None
        
        dates = sorted(sliced_data.keys())
        values = np.array([sliced_data[d] for d in dates], dtype=float)
        # [修复] 2026-11-16 P6：首值须有限且为正、全序列须有限。
        #   原判据 `benchmark_value == 0` 漏掉 NaN/±inf/负首值，也无视中间 NaN
        #   （含 NaN 时曾给出确定的 -10%，属静默算错）。
        #   极小正首值（1e-16）是合法净值，不能用 _is_zero 拦截。
        if not _is_finite_nav_series(values):
            return None

        benchmark_value = values[0]
        end_value = values[-1]
        return (end_value - benchmark_value) / benchmark_value

    @metric(name='年化收益率', group='收益', fmt='.1%', desc='将收益率换算为年化基准', order=11)
    def annualized_return(self) -> Optional[float]:
        """计算年化收益率"""
        interval_return = self.return_rate()
        if interval_return is None:
            return None
        
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        sliced_data = sliced_data_info['daily_assets']
        
        dates = sorted(sliced_data.keys())
        trading_days = len(dates) - 1
        
        if trading_days <= 0:
            return 0
        if interval_return <= -1:
            return None
        
        return ((1 + interval_return) ** (252 / trading_days)) - 1

    @metric(name='年化波动率', group='风险', fmt='.1%', desc='衡量资产价格的波动程度', order=22)
    def volatility(self) -> Optional[float]:
        """计算年化波动率"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        returns = sliced_data_info.get('returns')
        if returns is None or len(returns) < 2:
            return None

        # [修复] 2026-11-16 P6/P7：净值序列无效时不产风险指标。
        #   首值非正 / 含 NaN、±inf 的序列，其 returns 带 inf/NaN，
        #   np.std / np.mean 会刷 RuntimeWarning（实测坏基准报告 2 条）并产出 NaN 指标。
        #   与回撤族同一判据：正常有限序列逐位不变。
        if not _is_finite_nav_series(sliced_data_info.get('values')):
            return None
        
        return np.std(returns, ddof=1) * np.sqrt(252)  # [修改] 2026-06-14 统一ddof=1(金融行业标准)

    @metric(name='夏普比率', group='风险', fmt='.2f', desc='每承担一单位风险获得的超额收益', order=21)
    def sharpe_ratio(self) -> Optional[float]:
        """计算夏普比率"""
        annualized = self.annualized_return()
        vol = self.volatility()
        
        # [修复] 2026-11-16 浮点残差级波动不可作分母。
        if annualized is None or _is_zero(vol):
            return None
        
        return (annualized - self.risk_free_rate) / vol

    def _drawdown_curve(self):
        """回撤曲线唯一实现（[重构] 2026-11-16 P5，纯重构零行为变更）。

        此前 4 个方法各算一遍 `np.maximum.accumulate`：
          max_drawdown / max_dd_duration / max_dd_recovery / ulcer_index
        口径漂移风险：改一处不会同步其余三处（P6 的异常输入守卫就是例证 ——
        同一判据曾在四个方法里各写一遍）。现收敛为单点：
          · 切片缺失 / values 不足两点 → None；
          · 首值非正或含 NaN、±inf → None（P6 判据的唯一落点）；
          · peak_idx / trough_idx 用 np.argmax，**并列时取首个位置**（与旧实现一致，
            特征测试 test_drawdown_tie_takes_first_position 锁定）。

        Returns:
            (cumulative, drawdown, peak_idx, trough_idx) 或 None。
            ⚠️ running_max 只用于生成 drawdown，留在 helper 内不外传。
            [优化] 2026-11-16：结果按当前 sliced_data 惰性缓存，None 同样缓存；
            getTimeRange() 重建 sliced_data 时自然失效，不使用跨切片 lru_cache。
        """
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        if 'drawdown_curve' in sliced_data_info:
            return sliced_data_info['drawdown_curve']

        curve = None
        values = sliced_data_info.get('values')
        if values is not None and len(values) >= 2 and _is_finite_nav_series(values):
            cumulative = values / values[0]
            running_max = np.maximum.accumulate(cumulative)
            drawdown = (running_max - cumulative) / running_max
            trough_idx = int(np.argmax(drawdown))
            peak_idx = int(np.argmax(cumulative[:trough_idx + 1]))
            curve = (cumulative, drawdown, peak_idx, trough_idx)

        sliced_data_info['drawdown_curve'] = curve
        return curve

    @metric(name='最大回撤', group='风险', fmt='.1%', desc='历史最大亏损幅度', order=20)
    def max_drawdown(self) -> Optional[Tuple[float, date, date]]:
        """计算最大回撤（[重构] 2026-11-16 P5：曲线与峰谷定位统一走 _drawdown_curve）"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        dates = sliced_data_info.get('dates')
        # [重构] 2026-11-16 P5：曲线/峰谷定位/异常守卫统一在 _drawdown_curve，
        #   本方法只保留"零回撤折叠为 None"的自身口径（负数输出不变）。
        curve = self._drawdown_curve()
        if curve is None:
            return None

        _, drawdown, peak_idx, trough_idx = curve
        max_dd = drawdown[trough_idx]
        if _is_zero(max_dd):
            return None

        # [调整] 2026-06-16 最大回撤改为负数输出，与收益符号一致（正=好，负=坏）
        return -max_dd, dates[peak_idx], dates[trough_idx]

    # [新增] 2026-06-16 最大回撤持续天数 — 从波峰到波谷的交易日数
    #   回撤深度需结合持续时间才有意义，同样幅度、持续越短越好
    @metric(name='最大回撤持续天数', group='风险', fmt='.0f', desc='从波峰到波谷的交易日数', order=29)
    def max_dd_duration(self) -> Optional[int]:
        """计算最大回撤的持续时间（交易日数）"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None

        # [重构] 2026-11-16 P5：统一走 _drawdown_curve（含 P6 异常守卫）。
        curve = self._drawdown_curve()
        if curve is None:
            return None

        _, drawdown, peak_idx, trough_idx = curve
        if _is_zero(drawdown[trough_idx]):
            return 0
        return int(trough_idx - peak_idx)

    # [新增] 2026-06-16 最大回撤恢复天数 — 从波谷回到前高所需的交易日数
    #   若尚未恢复则返回 None，反映策略的"回本能力"
    @metric(name='最大回撤恢复天数', group='风险', fmt='.0f', desc='从波谷恢复到前高所需的交易日数（未恢复则为空）', order=30)
    def max_dd_recovery(self) -> Optional[int]:
        """计算最大回撤的恢复天数（交易日数），未恢复则返回 None"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None

        # [重构] 2026-11-16 P5：统一走 _drawdown_curve（含 P6 异常守卫）。
        curve = self._drawdown_curve()
        if curve is None:
            return None

        cumulative, drawdown, peak_idx, trough_idx = curve
        if _is_zero(drawdown[trough_idx]):
            return 0

        peak_value = cumulative[peak_idx]
        # 在波谷之后查找恢复到前高的日期
        for j in range(trough_idx + 1, len(cumulative)):
            if cumulative[j] >= peak_value:
                return int(j - trough_idx)

        return None  # 尚未恢复

    @metric(name='VaR(95%) / 风险价值', group='风险', fmt='.1%', desc='95% 置信度下的最大可能损失', order=24)
    def var(self) -> Optional[float]:
        """计算风险价值"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        returns = sliced_data_info.get('returns')
        if returns is None or len(returns) < 2:
            return None

        # [修复] 2026-11-16 P6/P7：净值序列无效时不产风险指标。
        #   首值非正 / 含 NaN、±inf 的序列，其 returns 带 inf/NaN，
        #   np.std / np.mean 会刷 RuntimeWarning（实测坏基准报告 2 条）并产出 NaN 指标。
        #   与回撤族同一判据：正常有限序列逐位不变。
        if not _is_finite_nav_series(sliced_data_info.get('values')):
            return None
        
        # [修复] 2026-06-16 统一使用 self.confidence 实例属性
        return -np.percentile(returns, (1 - self.confidence) * 100)

    @metric(name='CVaR(95%) / 条件风险价值', group='风险', fmt='.1%', desc='超过 VaR 阈值的平均损失', order=25)
    def cvar(self) -> Optional[float]:
        """计算条件风险价值"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        returns = sliced_data_info.get('returns')
        if returns is None or len(returns) < 2:
            return None

        # [修复] 2026-11-16 P6/P7：净值序列无效时不产风险指标。
        #   首值非正 / 含 NaN、±inf 的序列，其 returns 带 inf/NaN，
        #   np.std / np.mean 会刷 RuntimeWarning（实测坏基准报告 2 条）并产出 NaN 指标。
        #   与回撤族同一判据：正常有限序列逐位不变。
        if not _is_finite_nav_series(sliced_data_info.get('values')):
            return None
        
        # [修复] 2026-06-16 统一使用 self.confidence 实例属性
        index = int((1 - self.confidence) * len(returns))
        if index < 1:
            index = 1
        
        sorted_returns = np.sort(returns)
        return -np.mean(sorted_returns[:index])

    @metric(name='Ulcer Index / 溃疡指数', group='风险', fmt='.2f', desc='衡量回撤深度和持续时间的综合指标', order=27)
    def ulcer_index(self) -> Optional[float]:
        """计算溃疡指数"""
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        # [重构] 2026-11-16 P5：统一走 _drawdown_curve（含 P6 异常守卫）；
        #   drawdown_pct ≡ drawdown × 100，数值与原实现逐位一致。
        curve = self._drawdown_curve()
        if curve is None:
            return None

        _, drawdown, _, _ = curve
        return np.sqrt(np.mean((drawdown * 100) ** 2))

    @metric(name='索提诺比率', group='风险', fmt='.2f', desc='只考虑下行风险的夏普比率改进版', order=23)
    def sortino_ratio(self) -> Optional[float]:
        """计算索提诺比率；无下行波动时不可计算，返回 None。"""
        annualized_return = self.annualized_return()
        if annualized_return is None:
            return None
        
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        returns = sliced_data_info.get('returns')
        if returns is None or len(returns) < 2:
            return None

        # [修复] 2026-11-16 P6/P7：净值序列无效时不产风险指标。
        #   首值非正 / 含 NaN、±inf 的序列，其 returns 带 inf/NaN，
        #   np.std / np.mean 会刷 RuntimeWarning（实测坏基准报告 2 条）并产出 NaN 指标。
        #   与回撤族同一判据：正常有限序列逐位不变。
        if not _is_finite_nav_series(sliced_data_info.get('values')):
            return None
        
        negative_returns = returns[returns < 0]
        # [修复] 2026-11-16 无负收益时返回 None，避免 inf 污染排序与序列化。
        if len(negative_returns) == 0:
            return None
        
        downside_variance = np.mean(returns ** 2 * (returns < 0))
        downside_deviation = np.sqrt(downside_variance)
        annualized_downside_deviation = downside_deviation * np.sqrt(252)
        
        # [修复] 2026-11-16 下行波动的浮点残差同样不可作分母。
        if _is_zero(annualized_downside_deviation):
            return None
        
        # [修复] 2026-06-16 统一使用 self.risk_free_rate 实例属性
        return (annualized_return - self.risk_free_rate) / annualized_downside_deviation

    @metric(name='UPI / 溃疡绩效指数', group='风险', fmt='.2f', desc='用溃疡指数调整的风险收益比', order=26)
    def upi(self) -> Optional[float]:
        """计算 Ulcer Performance Index"""
        annualized_return = self.annualized_return()
        ulcer_idx = self.ulcer_index()
        
        if annualized_return is None or _is_zero(ulcer_idx):
            return None
        
        # [修复] 2026-06-16 统一使用 self.risk_free_rate 实例属性
        return (annualized_return - self.risk_free_rate) / (ulcer_idx / 100)

    # [新增] 2026-06-16 Calmar比率 = 年化收益率 / |最大回撤|，衡量每单位回撤的收益回报
    #   与UPI互补: UPI用Ulcer Index(回撤平方均值)调整，Calmar用最大回撤调整
    @metric(name='Calmar / 卡尔玛比率', group='风险', fmt='.2f', desc='年化收益率与最大回撤的比值，衡量回撤调整后收益', order=28)
    def calmar_ratio(self) -> Optional[float]:
        """计算卡尔玛比率 = 年化收益率 / |最大回撤|"""
        ann_ret = self.annualized_return()
        dd_result = self.max_drawdown()

        if ann_ret is None or dd_result is None:
            return None

        max_dd_rate = dd_result[0]  # max_drawdown 返回 (rate, peak_date, trough_date)
        if _is_zero(max_dd_rate):
            return None

        return ann_ret / abs(max_dd_rate)

    @metric(name='胜率', group='交易', fmt='.1%', desc='盈利交易次数占总交易次数的比例', order=40)
    def win_rate(self) -> Optional[float]:
        """计算胜率"""
        if not self._trade_profits:
            return None
        
        wins = sum(1 for t in self._trade_profits if t['profit'] > 0)
        return wins / len(self._trade_profits)

    def avg_profit(self, mode: str = 'amount') -> Optional[float]:
        """
        计算平均盈利
        
        Args:
            mode: 计算模式
                  - 'amount': 金额模式，计算平均盈利金额
                  - 'percentage': 百分比模式，计算平均盈利占本金的比例
            
        Returns:
            float: 平均盈利
                  无盈利交易时返回 None
        """
        profitable_trades = [t for t in self._trade_profits if t['profit'] > 0]
        if not profitable_trades:
            return None
        
        if mode == 'amount':
            profits = [t['profit'] for t in profitable_trades]
        elif mode == 'percentage':
            # [重构] 2026-08-04 用 invested（开仓占用资金）替代市值口径：
            #   股票 invested=量×价；期货 invested=量×价×乘数×保证金率
            profits = [
                t['profit'] / (t.get('invested') or (abs(t['volume']) * t['open_price']))
                for t in profitable_trades
            ]
        else:
            raise ValueError("mode 必须是 'amount' 或 'percentage'")
        
        return sum(profits) / len(profits)

    def avg_loss(self, mode: str = 'amount') -> Optional[float]:
        """
        计算平均亏损
        
        Args:
            mode: 计算模式
                  - 'amount': 金额模式，计算平均亏损金额
                  - 'percentage': 百分比模式，计算平均亏损占本金的比例
            
        Returns:
            float: 平均亏损（负数）
                  无亏损交易时返回 None
        """
        loss_trades = [t for t in self._trade_profits if t['profit'] < 0]
        if not loss_trades:
            return None
        
        if mode == 'amount':
            losses = [t['profit'] for t in loss_trades]
        elif mode == 'percentage':
            # [重构] 2026-08-04 同 avg_profit：用 invested（开仓占用资金）统一股票/期货口径
            losses = [
                t['profit'] / (t.get('invested') or (abs(t['volume']) * t['open_price']))
                for t in loss_trades
            ]
        else:
            raise ValueError("mode 必须是 'amount' 或 'percentage'")
        
        return sum(losses) / len(losses)

    @metric(name='平均盈亏比', group='交易', fmt='.2f', desc='平均盈利与平均亏损的比值', order=41)
    def avg_profit_loss_ratio(self) -> Optional[float]:
        """计算平均盈亏比"""
        avg_profit = self.avg_profit()
        avg_loss = self.avg_loss()
        
        if avg_profit is None or avg_loss is None or avg_loss == 0:
            return None
        
        return abs(avg_profit / avg_loss)

    @metric(name='平均持仓天数', group='交易', fmt='.1f', desc='所有交易的平均持仓天数', order=42)
    def avg_holding_period(self) -> Optional[float]:
        """计算平均持仓时间"""
        if not self._trade_profits:
            return None
        
        total_days = sum((t['close_time'] - t['open_time']).days for t in self._trade_profits)
        return total_days / len(self._trade_profits)

    # [新增] 2026-06-17 持仓天数比例 — 有持仓的交易日/总交易日
    #   与 avg_holding_period 正交：前者是策略级别时间利用率，后者是单笔交易级别平均时长
    #   高Sharpe+低持仓比例=择时型策略(挑机会)，高Sharpe+高持仓比例=持续alpha型策略
    #   计算方式：按日聚合快照，检查每日最后快照的 positions 是否有 volume>0 的持仓
    @metric(name='持仓天数比例', group='交易', fmt='.1%', desc='有持仓的天数占总交易日的比例，衡量策略的时间利用率', order=43)
    def position_holding_ratio(self) -> Optional[float]:
        """计算持仓天数比例 = 有持仓的天数 / 总交易日数"""
        if not self.account or not self.account.snapshots:
            return None
        
        sliced_data_info = self._ensure_sliced_data()
        if sliced_data_info is None:
            return None
        
        sliced_assets = sliced_data_info['daily_assets']
        all_dates = sorted(sliced_assets.keys())
        if len(all_dates) < 2:
            return None
        
        # 按日期聚合快照，取每日最后一笔快照
        daily_last_snap = {}
        for s in self.account.snapshots:
            d = s.created_at.date()
            daily_last_snap[d] = s
        
        # 排除基准日（第一个日期），统计有持仓的天数
        trading_dates = all_dates[1:]
        holding_days = 0
        for d in trading_dates:
            snap = daily_last_snap.get(d)
            if snap and snap.positions:
                # 检查是否有任何持仓 volume > 0
                if any(pos.volume > 0 for pos in snap.positions.values()):
                    holding_days += 1
        
        if len(trading_dates) == 0:
            return None
        
        return holding_days / len(trading_dates)

    @metric(name='凯利公式最优仓位', group='交易', fmt='.1%', desc='根据胜率和盈亏比计算的最优仓位比例', order=50)
    def kelly_criterion(self) -> Optional[float]:
        """计算凯利公式最优仓位"""
        if not self._trade_profits:
            return None
        
        win_rate_val = self.win_rate()
        if win_rate_val is None:
            return None
        
        avg_profit = self.avg_profit()
        avg_loss = self.avg_loss()
        
        if avg_profit is None or avg_loss is None or avg_loss == 0:
            return None
        
        profit_loss_ratio = abs(avg_profit / avg_loss)
        return win_rate_val - (1 - win_rate_val) / profit_loss_ratio

    @metric(name='半凯利仓位', group='交易', fmt='.1%', desc='凯利公式最优仓位的50%', order=51)
    def kelly_fraction(self, fraction: float = 0.5) -> Optional[float]:
        """计算凯利分数仓位"""
        kelly = self.kelly_criterion()
        if kelly is None:
            return None
        return kelly * fraction

    def _collect_metrics(self) -> Dict:
        """收集所有 @metric 装饰器标记的方法"""
        metrics = {}
        for name in dir(self):
            if name.startswith('_'):
                continue
            attr = getattr(self, name, None)
            if callable(attr) and hasattr(attr, '_is_metric'):
                try:
                    value = attr()
                    metrics[attr._metric_name] = {
                        'name': attr._metric_name,
                        'value': value,
                        'group': getattr(attr, '_metric_group', ''),
                        'desc': attr._metric_desc,
                        'fmt': getattr(attr, '_metric_fmt', '.1%'),
                        'order': attr._metric_order,
                        'method': name
                    }
                except Exception as exc:
                    # [修复] 2026-11-16 P9：保留"单指标异常不拖垮报告"的健壮性，
                    #   但不再静默吞噬 —— 原实现使异常指标无声消失（既不在结果里，
                    #   也没有任何痕迹）。现记录异常类型与消息，并在结果中留痕，
                    #   供报告消费方与回归测试诊断；仍不捕获 KeyboardInterrupt/SystemExit。
                    logger.warning('指标 %s 计算失败: %s: %s',
                                   name, type(exc).__name__, exc, exc_info=True)
                    metrics[attr._metric_name] = {
                        'name': attr._metric_name,
                        'value': None,
                        'group': getattr(attr, '_metric_group', ''),
                        'desc': attr._metric_desc,
                        'fmt': getattr(attr, '_metric_fmt', '.1%'),
                        'order': getattr(attr, '_metric_order', 99),
                        'method': name,
                        'error': f'{type(exc).__name__}: {exc}',
                    }
        return metrics

    def metrics(self) -> Dict:
        """获取当前区间的所有指标"""
        return self._collect_metrics()

    def returns(self, periods: str = None) -> Dict:
        """批量计算多区间收益率"""
        if periods is None:
            return {'default': self.return_rate()}
        
        period_list = [p.strip() for p in periods.split(',')]
        result = {}
        
        for p in period_list:
            timeRange = self.getTimeRange(p)
            if timeRange:
                sliced_data = timeRange['daily_assets']
                if len(sliced_data) >= 2:
                    dates = sorted(sliced_data.keys())
                    # [修复] 2026-11-16 P6：与 return_rate 同一首值/有限性判据，
                    #   多区间不得出现"主区间拒绝、子区间却产出数值"的口径分叉。
                    values = np.array([sliced_data[d] for d in dates], dtype=float)
                    if _is_finite_nav_series(values):
                        result[p] = (values[-1] - values[0]) / values[0]
                    else:
                        result[p] = None
                else:
                    result[p] = None
            else:
                result[p] = None
        
        return result

    # ------------------------------------------------------------------------
    # 查询方法
    # ------------------------------------------------------------------------

    def get_daily_total_assets(self) -> Dict:
        """
        获取每日资产净值
        
        返回聚合后的每日资产数据，可用于绘制净值曲线
        
        Returns:
            Dict[date, float]: {日期：资产净值} 字典
                              日期为 date 对象，净值为 float
            
        Example:
            >>> assets = analyzer.get_daily_total_assets()
            >>> for date, value in sorted(assets.items()):
            ...     print(f"{date}: {value}")
        """
        return self._daily_assets

    def get_largest_profit_trades(self, n: int) -> List:
        """
        获取盈利最大的 N 笔交易
        
        按盈利金额降序排序，返回前 N 笔交易记录
        
        Args:
            n: 返回的交易数量
            
        Returns:
            List[Dict]: 交易记录列表，每笔交易包含：
                       - symbol: 标的代码
                       - profit: 盈亏金额
                       - open_time, close_time: 开平仓时间
                       - open_price, close_price: 开平仓价格
                       - volume: 交易数量
                       按盈利降序排序
            
        Example:
            >>> top5 = analyzer.get_largest_profit_trades(5)
            >>> for trade in top5:
            ...     print(f"{trade['symbol']}: 盈利 {trade['profit']}")
        """
        if not self._trade_profits or n <= 0:
            return []
        return sorted(self._trade_profits, key=lambda t: t['profit'], reverse=True)[:n]

    def get_largest_loss_trades(self, n: int) -> List:
        """
        获取亏损最大的 N 笔交易
        
        按亏损金额升序排序（亏损最多的在前），返回前 N 笔交易记录
        用于分析策略的失败案例，找出需要改进的地方
        
        Args:
            n: 返回的交易数量
            
        Returns:
            List[Dict]: 交易记录列表，按亏损升序排序
                       （亏损最多的交易在最前面）
            
        Example:
            >>> worst5 = analyzer.get_largest_loss_trades(5)
            >>> for trade in worst5:
            ...     print(f"{trade['symbol']}: 亏损 {abs(trade['profit'])}")
        """
        if not self._trade_profits or n <= 0:
            return []
        return sorted(self._trade_profits, key=lambda t: t['profit'])[:n]

    # ------------------------------------------------------------------------
    # 统一数据准备层
    # ------------------------------------------------------------------------
    @staticmethod
    def _fmt(val, t='.1%'):
        """格式化指标值，Python format 规范 ('.1%', '.2%', '.2f')"""
        if val is None: return 'N/A'
        if isinstance(val, tuple): val = val[0]
        # [修复] 2026-11-16 P7：展示层最后防线；中间计算仍由各指标守卫负责。
        if isinstance(val, (int, float, np.number)) and not np.isfinite(val):
            return 'N/A'
        if t.endswith('%'):
            d = int(t[1:-1])
            return f"{val*100:.{d}f}%"
        if t.endswith('f'):
            d = int(t[1:-1])
            return f"{val:.{d}f}"
        return str(val)

    def _build_report_data(self):
        """[重构] 2026-06-02 统一数据准备，消除 to_notebook/to_excel 重复逻辑
        
        Returns:
            dict: {
                'nav_values': list, 'dates': list, 'info_m': dict,
                'grouped': dict, 'base_items': list, 'has_records': bool,
                'has_bench': bool, 'cmp_rows': list, 'bench_label': str,
                'common_dates': list, 'strat_vals': np.array, 'bench_vals': np.array,
            }
            注：[调整] 2026-09-11 起 to_notebook/to_excel 均改为「基础信息 + 分组块」渲染，
            'base_items' 不再被这两个导出方法使用（保留该键仅为兼容既有调用方）。
        """
        dates = sorted(self._daily_assets.keys())
        assets = self._daily_assets
        nav_values = [assets[d] for d in dates] if len(dates) >= 2 else []
        can_render_strategy = bool(
            len(nav_values) >= 2
            and _is_valid_nav_start(nav_values[0])
            and np.isfinite(np.asarray(nav_values, dtype=float)).all())
        all_metrics = self.metrics()

        # 基础信息
        info_m = {}
        if dates and len(dates) >= 2:
            info_m['开始日期'] = dates[1].strftime('%Y-%m-%d')
            info_m['结束日期'] = dates[-1].strftime('%Y-%m-%d')
        initial_cash = self.account.snapshots[0].balance if self.account and self.account.snapshots else 0
        final_nav = self.account.snapshots[-1].nav if self.account and self.account.snapshots else 0
        if initial_cash > 0:
            info_m['初始资金'] = f"{initial_cash:,.0f}"
        if final_nav > 0:
            info_m['最终资产'] = f"{final_nav:,.0f}"

        # 指标分组
        has_records = bool(self.account and self.account.trade_records)
        grouped = {}
        for m in all_metrics.values():
            g = m.get('group', '')
            if not g:
                continue
            val = m['value']
            if isinstance(val, tuple):
                val = val[0]
            if val is not None and not (isinstance(val, float) and val == float('inf')):
                grouped.setdefault(g, []).append(
                    (m['order'], m['name'], self._fmt(val, m.get('fmt', '.1%')), m.get('desc', ''))
                )
        for items in grouped.values():
            items.sort(key=lambda x: x[0])

        # 基础指标（无基准时使用）
        base_items = []
        for k, v in info_m.items():
            base_items.append({'name': k, 'value': v})
        for group_name in ('收益', '风险'):
            if group_name in grouped:
                for _, name, val, desc in grouped[group_name]:
                    item = {'name': name, 'value': val}
                    if desc:
                        item['desc'] = desc
                    base_items.append(item)

        # 交易指标：盈亏比附加百分比
        if has_records and '交易' in grouped:
            avg_p = self.avg_profit(mode='percentage')
            avg_l = self.avg_loss(mode='percentage')
            if avg_p is not None and avg_l is not None:
                for items in grouped['交易']:
                    if items[1] == '平均盈亏比':
                        idx = grouped['交易'].index(items)
                        grouped['交易'][idx] = (items[0], items[1],
                            f"{items[2]}（盈 +{avg_p*100:.1f}% / 亏 {avg_l*100:.1f}%）", items[3])
                        break

        # 基准对比
        # [修复] 2026-11-16 P7：三段独立判断，取代单一 has_bench_data 开关。
        #   旧实现中该开关同时决定"对比表是否显示"与"图是否画基准"，导致：
        #   基准首值坏时整表被隐藏，且超额计算前的除法先刷出一屏 RuntimeWarning。
        #   ① has_bench_data   → 有可对齐的原始基准数据（决定**对比表**是否显示）；
        #   ② can_compute_excess → 可算超额（首值/有限性/分母正性，缺一即 N/A + 诊断）；
        #   ③ can_render_bench → 可安全渲染基准曲线（决定 has_bench，仅供图表与净值列）。
        cmp_rows = []
        diagnostics = []
        has_bench_data = False
        can_render_bench = False
        common_dates = []
        strat_vals = np.array([])
        bench_vals = np.array([])
        bench_label = self._bench_label or '基准'
        if self._bench_assets:
            bench_all = dict(self._bench_assets)
            strat_dates = sorted(self._daily_assets.keys())
            bench_dates = sorted(bench_all.keys())
            for d in strat_dates:
                if d < bench_dates[0]:
                    bench_all[d] = bench_all[bench_dates[0]]
            common_dates = sorted(set(self._daily_assets.keys()) & set(bench_all.keys()))
            if len(common_dates) >= 2:
                has_bench_data = True
                strat_vals = np.array([self._daily_assets[d] for d in common_dates])
                bench_vals = np.array([bench_all[d] for d in common_dates])
                # [新增] 2026-11-16 P7：首值与有限性判定（图与超额分别消费）。
                bench_start_ok = _is_valid_nav_start(bench_vals[0])
                strat_start_ok = _is_valid_nav_start(strat_vals[0])
                finite_pair = bool(np.isfinite(strat_vals).all()
                                   and np.isfinite(bench_vals).all())
                can_render_bench = bench_start_ok and strat_start_ok and finite_pair
                bench_aligned = {d: bench_all[d] for d in common_dates}
                bench_temp = AccountAnalyzer(daily_assets=bench_aligned)
                bench_all_m = bench_temp.metrics()

                sorted_metrics = sorted(all_metrics.values(), key=lambda m: m.get('order', 99))
                for s_m in sorted_metrics:
                    name = s_m['name']
                    if name not in bench_all_m:
                        continue
                    b_m = bench_all_m[name]
                    if b_m.get('group') == '交易':
                        continue
                    s_v = s_m['value']
                    b_v = b_m['value']
                    if isinstance(s_v, tuple): s_v = s_v[0]
                    if isinstance(b_v, tuple): b_v = b_v[0]
                    fmt = s_m.get('fmt', '.1%')
                    cmp_rows.append({
                        '指标': s_m['name'],
                        '策略': self._fmt(s_v, fmt),
                        bench_label: self._fmt(b_v, fmt),
                    })
                # 超额指标
                # [重构] 2026-09-11 超额口径统一（三个数字各取业内标准口径）：
                #   ① 区间超额 = 算术差 s−b：与前端 PerfChart 统计卡、公募年报"净值增长率−基准收益率"一致
                #   ② 年化超额 = 各自年化后相减 A_s−A_b：与表格「年化收益率」行可直接相减验算
                #      （注：算术差不可复合，故不能对区间超额本身做开方年化）
                #   ③ IR 分子用 Grinold 主动收益年化 mean(excess_daily)×252，与分母 TE 同源；
                #      TE 的 ddof 与 volatility() 统一为 1（金融行业标准）
                days_n = len(common_dates) - 1
                # [新增] 2026-11-16 P7：可算性**前置**判断（先判断再除法，不刷警告）。
                positive_denoms = bool(days_n > 0
                                       and (strat_vals[:-1] > 0).all()
                                       and (bench_vals[:-1] > 0).all())
                can_compute_excess = (bench_start_ok and strat_start_ok
                                      and finite_pair and positive_denoms)
                if not can_compute_excess:
                    # [新增] 2026-11-16 P7：部分降级 —— 对比表与各自指标保留，
                    #   超额标 N/A 并附一条诊断。**不剔除坏日期强行计算**：
                    #   静默删日期会让"用有效日期算出的超额"看似正常，属静默算错。
                    bad = []
                    if not bench_start_ok:
                        bad.append(f'基准首值无效（{bench_vals[0]}）')
                    if not strat_start_ok:
                        bad.append(f'策略首值无效（{strat_vals[0]}）')
                    if not finite_pair:
                        bad.append('对齐序列含 NaN/±inf')
                    elif not positive_denoms:
                        bad.append('存在非正净值，日收益无法定义')
                    if days_n <= 0:
                        bad.append('对齐交易日不足')
                    reason = ('超额指标不可算：' + '；'.join(bad) +
                              '。策略与基准各自指标仍列出，未剔除日期强行计算。')
                    diagnostics.append(reason)
                    cmp_rows.append({'指标': '超额收益', '策略': 'N/A', bench_label: '—'})
                    cmp_rows.append({'指标': '数据诊断', '策略': reason, bench_label: '—'})
                else:
                    s_total = strat_vals[-1] / strat_vals[0] - 1
                    b_total = bench_vals[-1] / bench_vals[0] - 1
                    cmp_rows.append({'指标': '超额收益', '策略': self._fmt(s_total - b_total, '.1%'), bench_label: '—'})
                    s_rets = (strat_vals[1:] - strat_vals[:-1]) / strat_vals[:-1]
                    b_rets = (bench_vals[1:] - bench_vals[:-1]) / bench_vals[:-1]
                    excess_daily = s_rets - b_rets
                    te = np.std(excess_daily, ddof=1) * np.sqrt(252)
                    ann_active = np.mean(excess_daily) * 252
                    if s_total > -1 and b_total > -1:
                        ann_excess = (1 + s_total) ** (252 / days_n) - (1 + b_total) ** (252 / days_n)
                        cmp_rows.append({'指标': '年化超额', '策略': self._fmt(ann_excess, '.1%'), bench_label: '—'})
                    # [修复] 2026-11-16 P7：跟踪误差的浮点残差不可作 IR 分母。
                    ir = ann_active / te if not _is_zero(te) else None
                    if ir is not None:
                        cmp_rows.append({'指标': '信息比率', '策略': f'{ir:.2f}', bench_label: '—'})
                    cmp_rows.append({'指标': '跟踪误差', '策略': self._fmt(te, '.1%'), bench_label: '—'})
                    day_win = np.mean(excess_daily > 0)
                    cmp_rows.append({'指标': '日超额胜率', '策略': self._fmt(day_win, '.1%'), bench_label: '—'})

        # [修复] 2026-11-16 P7：has_bench 只决定"图 / 基准净值列"是否渲染基准，
        #   对比表改由 has_bench_table 决定 —— 基准坏时仍要能看到各自指标与诊断，
        #   不能像旧实现那样连整表一起隐藏。
        has_bench = bool(self._bench_assets and can_render_bench)
        has_bench_table = bool(self._bench_assets and has_bench_data)

        # [重构] 2026-06-23 has_notes/has_names 统一计算，消除 to_notebook/to_excel 重复
        #   has_names 直接检查 account._symbol_names 名称表是否空白（权威来源），
        #   不遍历 TradeRecord.symbol_name —— 名称表是 Engine.add_data 传入的原始映射
        records = self.account.trade_records if (self.account and self.account.trade_records) else []
        has_notes = any(getattr(t, 'note', '') for t in records)
        symbol_names = getattr(self.account, '_symbol_names', {}) if self.account else {}
        has_names = bool(symbol_names)

        return {
            'nav_values': nav_values, 'dates': dates, 'info_m': info_m,
            'grouped': grouped, 'base_items': base_items, 'has_records': has_records,
            'has_bench': has_bench, 'cmp_rows': cmp_rows, 'bench_label': bench_label,
            'has_bench_table': has_bench_table, 'diagnostics': diagnostics,
            'can_render_strategy': can_render_strategy,
            'common_dates': common_dates, 'strat_vals': strat_vals, 'bench_vals': bench_vals,
            'has_notes': has_notes, 'has_names': has_names, 'symbol_names': symbol_names,
        }

    # ------------------------------------------------------------------------
    # 导出方法
    # ------------------------------------------------------------------------

    # --------------------------------------------------------------------
    # Notebook 输出
    # --------------------------------------------------------------------
    # [重构] 2026-06-04 _build_sections 提取为独立方法，to_notebook 通过
    #   header/footer 回调支持可选前后插入，保持一行导出向后兼容

    def _build_sections(self, nb):
        """将标准分析内容追加到 Notebook（指标/走势图/交易记录）"""
        # [重构] 2026-05-30 按 notebook 推荐层次结构重组：
        #   指标汇总(收益+风险+交易) → 收益分析(净值+回撤图表) → 交易明细(表格,折叠)
        d = self._build_report_data()

        with nb.section("指标分析"):
            # [调整] 2026-09-11 基础信息改为「始终输出」：原逻辑有基准时只渲染 cmp_rows（不含 info_m），
            #   无基准时才经 base_items 带出 info_m，导致同一策略「加不加基准」报告字段数不一致
            #   （有基准时缺 初始资金/最终资产）。现统一：基础信息 → (对比表 | 收益/风险明细) → 交易指标。
            info_rows = [{'指标': k, '数值': v} for k, v in d['info_m'].items()]
            if info_rows:
                nb.table(info_rows, title="基础信息", columns=['指标', '数值'])
            if d['has_bench_table']:
                # 有基准：收益/风险指标已含在对比表中（多一列基准值），不再单列，避免同指标出现两次
                # [修复] 2026-11-16 P7：改用 has_bench_table —— 基准首值坏时对比表
                #   仍要展示（超额 N/A + 诊断），只有图表退回只画策略。
                nb.table(d['cmp_rows'], title=f"策略 vs {d['bench_label']} 指标对比",
                         columns=['指标', '策略', d['bench_label']])
            else:
                # 无基准：收益/风险分块明细，块名与 to_excel 保持一致
                for g_name in ('收益', '风险'):
                    g_rows = [{'指标': n, '数值': v} for _, n, v, _ in d['grouped'].get(g_name, [])]
                    if g_rows:
                        nb.table(g_rows, title=f"{g_name}指标", columns=['指标', '数值'])

            if d['has_records'] and '交易' in d['grouped']:
                trade_m = [{'指标': n, '数值': v} for _, n, v, _ in d['grouped']['交易']]
                nb.table(trade_m, title="交易指标", columns=['指标', '数值'])

        with nb.section("收益走势图"):
            if d['has_bench']:
                nb.chart('perf', {
                    'xAxis': [dt.strftime('%Y-%m-%d') for dt in d['common_dates']],
                    'series': [
                        {'name': '策略', 'data': d['strat_vals'].tolist()},
                        {'name': d['bench_label'], 'data': d['bench_vals'].tolist()},
                    ],
                }, height='500px',
                    series_opts={'is_smooth': True},
                    datazoom_opts=[{'type_': 'slider', 'range_start': 0, 'range_end': 100}])
            elif d['nav_values'] and d['can_render_strategy']:
                nb.chart('perf', {
                    'xAxis': [dt.strftime('%Y-%m-%d') for dt in d['dates']],
                    'series': [{'name': '策略', 'data': d['nav_values']}],
                }, height='500px',
                    series_opts={'is_smooth': True},
                    datazoom_opts=[{'type_': 'slider', 'range_start': 0, 'range_end': 100}])

        if d['has_records']:
            trades = []
            has_notes = d['has_notes']
            # [新增] 2026-06-23 直接用 account._symbol_names 名称表查表显示
            #   has_names 检查名称表是否空白，渲染时按 symbol 查表
            has_names = d['has_names']
            symbol_names = d['symbol_names']
            for t in self.account.trade_records:
                row = {
                    '日期': t.created_at.strftime('%Y-%m-%d %H:%M'),
                    '标的': t.symbol,
                }
                if has_names:
                    row['名称'] = symbol_names.get(t.symbol, '')
                # [重构] 2026-08-04 混合账户方向列：期货平仓/开空显式标记（用已有字段推导，不依赖品种标记）
                eff = getattr(t, 'position_effect', PositionEffect.Open)
                pside = getattr(t, 'position_side', PositionSide.Long)
                if eff != PositionEffect.Open:            # 平仓（Close/CloseToday/CloseYesterday）
                    row['方向'] = '平多' if pside == PositionSide.Long else '平空'
                elif pside == PositionSide.Short:         # 期货开空
                    row['方向'] = '开空'
                else:
                    row['方向'] = '买入' if t.side == OrderSide.Buy else '卖出'
                row['价格'] = t.price
                row['数量'] = t.volume
                row['金额'] = round(t.filled_amount, 2)
                row['手续费'] = round(t.filled_commission, 2)
                if has_notes:
                    row['备注'] = getattr(t, 'note', '')
                trades.append(row)
            with nb.section("交易记录"):
                nb.table(trades, page={'size': 10})

    def to_notebook(self, title: str = "回测报告", header=None, footer=None,
                    base_dir: str = None):
        """导出为 Notebook 交互式报告

        标准报告 = 指标分析 → 收益走势图 → 交易记录
        header/footer 回调可在标准内容前后插入自定义模块

        输出路径优先级: base_dir 参数 > analyzer.base_dir > os.getcwd()
          - 默认: 落到当前工作目录 (cwd)，与 open()/savefig() 行为一致
          - 子目录场景: 传 base_dir="./output" 或设 analyzer.base_dir
          - 脚本旁目录: 用 __file__ 自算路径后传入（推荐子目录脚本用此方式）

        Args:
            title: 报告标题
            header: 可选的 header 回调，签名为 header(nb: Notebook) -> None
                    回调内容置于标题下、标准分析段之前
            footer: 可选的 footer 回调，签名为 footer(nb: Notebook) -> None
                    回调内容置于标准分析段之后
            base_dir: 输出目录（None=走实例 base_dir，再 None=走 cwd）

        Returns:
            str: HTML 文件路径

        Example:
            # 默认导出到 cwd
            analyzer.to_notebook("策略分析")

            # 指定输出目录
            analyzer.to_notebook("策略分析", base_dir="./output")

            # 子目录脚本：用 __file__ 锚定自身目录
            HERE = os.path.dirname(os.path.abspath(__file__))
            analyzer.to_notebook("报告", base_dir=os.path.join(HERE, "output"))

            # 前后插入自定义内容
            def add_header(nb): nb.text("## 策略逻辑")
            def add_footer(nb):
                with nb.section("归因分析"):
                    nb.table(factor_data)
            analyzer.to_notebook("策略分析",
                header=add_header, footer=add_footer)
        """
        # [新增] 2026-06-04 header/footer 回调参数
        # [重构] 2026-06-30 去掉 inspect 自动检测，默认走 cwd；
        #   子目录场景由调用方传 base_dir 或设 analyzer.base_dir
        from notebook import Notebook

        nb = Notebook(title)

        if header:
            header(nb)

        self._build_sections(nb)

        if footer:
            footer(nb)

        _dir = base_dir or self.base_dir
        return nb.export_html(base_dir=_dir)

    def to_excel(self, report_name: str = "回测报告", output_dir: str = "."):
        """导出 Excel 文件，与 notebook 报告结构对应

        Sheet 结构:
            指标分析 — 顶部标题条+副标题（交易日数/生成时间）；块顺序与 to_notebook 完全一致：
                       基础信息（开始日期/结束日期/初始资金/最终资产）→
                       （有基准：策略 vs 基准 | 无基准：收益指标、风险指标）→ 交易指标；
                       每块 = 分组色带 + 蓝色表头 + 隔行底纹数据行；Sheet 右侧为业绩图。
                       注：有基准时收益/风险指标只出现在「策略 vs 基准」块中（含基准列），
                       不再另起明细块，避免同一指标输出两次。
            每日资产 — 日期 + 策略净值 + 基准净值(有基准时) + 累计收益率 + 基准累计收益率(有基准时)
                       （有基准时基准净值和基准累计收益率作为业绩图数据源）
            交易记录 — 全部成交明细（日期/标的/名称/方向/价格/数量/金额/手续费/备注）

        注：首个 Sheet 的业绩图直接引用「每日资产」的累计收益率列，改数据图即联动。
        注：header/footer 自定义回调是 to_notebook 的专有能力（用于插入策略自述等自定义段）；
            to_excel 固定输出上述 Sheet 结构，**不提供自定义段扩展点**（用户 2026-09-11 拍板）。

        Args:
            report_name: 报告名称，用于生成文件名
                       格式：{report_name}_{YYYYMMDD_HHMM}.xlsx
            output_dir: 输出目录（相对路径，基于 base_dir；默认 "." 即 base_dir 自身）
        """
        import openpyxl
        from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

        # 统一数据准备
        d = self._build_report_data()

        # 转换为 Excel 格式（key: notebook 格式 → Excel 格式）
        # [调整] 2026-09-11 「基础信息」与 notebook 看齐：完整输出 info_m（开始日期/结束日期/初始资金/最终资产）。
        #   原先排除日期、改由顶部副标题承载区间；现日期回归本块，副标题只留「交易日数 / 生成时间」，
        #   避免同一区间在两处重复。（此前为避免收益/风险指标重复输出而做的裁剪，仍保留——那些指标由分组块承载）
        base_rows = [{'指标名称': k, '数值': v} for k, v in d['info_m'].items()]
        groups = {}
        for g_name, items in d['grouped'].items():
            groups[g_name] = [{'指标名称': n, '数值': v, '说明': desc, 'order': o}
                              for o, n, v, desc in items]

        # 基准对比转为 Excel 格式
        cmp_rows = []
        bench_label = d['bench_label']
        has_bench = d['has_bench']
        # [新增] 2026-11-16 P7：对比表/对比块用 has_bench_table（基准坏仍展示+诊断），
        #   基准净值列与图表继续用 has_bench（基准坏不画，避免全 0% 假曲线）。
        has_bench_table = d['has_bench_table']
        has_records = d['has_records']
        if has_bench_table:
            for row in d['cmp_rows']:
                excel_row = {'指标名称': row['指标'], '策略': row['策略']}
                excel_row[d['bench_label']] = row[d['bench_label']]
                cmp_rows.append(excel_row)

        # ---------- Sheet 2: 每日资产（纯净值输出，与 to_notebook 对齐） ----------
        # [重构] 2026-09-11 统一口径：策略净值 / 基准净值 / 累计收益率 / 基准累计收益率。
        #   原「现金/股票市值/期货保证金/期货浮盈」拆分列属期货混合账户语义，且对指数/纯股票策略
        #   恒为 0；改为与 to_notebook 的 nav_values/bench_vals 同源，消除两份输出的口径分歧。
        assets = self._daily_assets
        dates_sorted = sorted(assets.keys())
        first_nav = assets[dates_sorted[0]] if dates_sorted else 0.0
        # 基准净值按策略日期前向填充对齐（基准起始日晚于策略时，之前为空由图表断线）
        bench_seq = []
        if has_bench:
            bench_ref = dict(self._bench_assets)
            b_dates = sorted(bench_ref.keys())
            ptr, last_v = 0, None
            for dt in dates_sorted:
                while ptr < len(b_dates) and b_dates[ptr] <= dt:
                    last_v = bench_ref[b_dates[ptr]]
                    ptr += 1
                bench_seq.append(last_v)
        bench_base = next((v for v in bench_seq if v is not None), None)
        asset_rows = []
        for i, dt in enumerate(dates_sorted):
            nav = assets[dt]
            bv = bench_seq[i] if (has_bench and i < len(bench_seq)) else None
            has_bv = bool(bench_base) and bv is not None
            asset_rows.append({
                '日期': dt.strftime('%Y-%m-%d'),
                '策略净值': round(nav, 2),
                '基准净值': round(bv, 2) if has_bv else None,
                '累计收益率': round(nav / first_nav - 1, 6) if first_nav else None,
                '基准累计收益率': round(bv / bench_base - 1, 6) if has_bv else None,
            })

        # ---------- Sheet 3: 交易记录 ----------
        trade_rows = []
        has_notes = d['has_notes']
        # [新增] 2026-06-23 直接用 account._symbol_names 名称表查表显示
        has_names = d['has_names']
        symbol_names = d['symbol_names']
        if self.account:
            for t in self.account.trade_records:
                row = {
                    '日期': t.created_at.strftime('%Y-%m-%d %H:%M'),
                    '标的': t.symbol,
                }
                if has_names:
                    row['名称'] = symbol_names.get(t.symbol, '')
                # [重构] 2026-08-04 混合账户方向列：期货平仓/开空显式标记（用已有字段推导，不依赖品种标记）
                eff = getattr(t, 'position_effect', PositionEffect.Open)
                pside = getattr(t, 'position_side', PositionSide.Long)
                if eff != PositionEffect.Open:            # 平仓（Close/CloseToday/CloseYesterday）
                    row['方向'] = '平多' if pside == PositionSide.Long else '平空'
                elif pside == PositionSide.Short:         # 期货开空
                    row['方向'] = '开空'
                else:
                    row['方向'] = '买入' if t.side == OrderSide.Buy else '卖出'
                row['价格'] = t.price
                row['数量'] = t.volume
                row['金额'] = round(t.filled_amount, 2)
                row['手续费'] = round(t.filled_commission, 2)
                if has_notes:
                    row['备注'] = getattr(t, 'note', '')
                trade_rows.append(row)

        # ---------- 写入 Excel ----------
        # [优化] 2026-09-11 重排版式（聚焦「业绩表 + 业绩图」观感）：
        #   ① 顶部标题条 + 副标题（区间 / 交易日 / 生成时间），建立视觉层级
        #   ② 分组条统一浅蓝底 + 深蓝粗体；表头蓝底白字；数据行隔行底纹 + 细边框
        #   ③ 数值列右对齐并套用数字格式（金额千分位 / 收益率百分比），文本列左对齐
        #   ④ 业绩图叠加基准曲线、y 轴百分比、浅灰虚线网格、底部图例、x 轴标签抽稀
        wb = openpyxl.Workbook()

        # ---- 配色 / 字体 / 对齐 ----
        C_NAVY, C_BLUE, C_BAND = '1F3864', '2E75B6', 'DCE6F1'   # 标题条 / 表头 / 分组条
        C_ZEBRA, C_LINE, C_GREY, C_INK = 'F4F8FC', 'C9D3DE', '808080', '262626'
        C_STRAT, C_BENCH = '2E75B6', 'ED7D31'                   # 业绩图：策略 / 基准
        FONT_CN = '微软雅黑'

        def _fill(c):
            return PatternFill(fill_type='solid', start_color=c, end_color=c)

        def _font(sz=10, bold=False, color=C_INK):
            return Font(name=FONT_CN, size=sz, bold=bold, color=color)

        _AL_L = Alignment(horizontal='left', vertical='center', indent=1, wrap_text=True)
        _AL_C = Alignment(horizontal='center', vertical='center', wrap_text=True)
        _AL_R = Alignment(horizontal='right', vertical='center', indent=1, wrap_text=True)
        _AL_T = Alignment(horizontal='left', vertical='center', indent=1, wrap_text=True)

        def _border(style):
            return Border(left=Side(style=style, color=C_LINE), right=Side(style=style, color=C_LINE),
                          top=Side(style=style, color=C_LINE), bottom=Side(style=style, color=C_LINE))

        _B_THIN, _B_HAIR = _border('thin'), _border('hair')

        # 数字格式：金额千分位 / 收益率百分比 / 天数整数
        MONEY, PCT, INT_FMT = '#,##0.00', '0.00%', '#,##0'
        NUM_FMTS = {'策略净值': MONEY, '基准净值': MONEY,
                    '累计收益率': PCT, '基准累计收益率': PCT,
                    '价格': MONEY, '数量': INT_FMT, '金额': MONEY, '手续费': MONEY}

        def _is_num_str(s):
            """判断「17.5% / -0.0025 / 1,000 / 88」这类已格式化数值串，用于右对齐"""
            t = str(s).strip().rstrip('%').replace(',', '').lstrip('+-')
            return bool(t) and t != '.' and all(ch.isdigit() or ch == '.' for ch in t)

        def _disp_len(s):
            """估算显示宽度：中文/全角按 2 计（Excel 列宽单位近似）"""
            return sum(2 if ord(ch) > 0x2E7F else 1 for ch in str(s))

        def write_block(ws, title, headers, rows, start_row=1, autofit=True, col_widths=None):
            """写「分组条 → 表头 → 数据」三段式板块，返回下一板块起始行（板块间留一空行）"""
            n = len(headers)
            if title:
                ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=n)
                for ci in range(1, n + 1):                       # 合并区需逐格填色，否则色带只覆盖首格
                    ws.cell(row=start_row, column=ci).fill = _fill(C_BAND)
                tc = ws.cell(row=start_row, column=1, value=title)
                tc.font = _font(10.5, True, C_NAVY)
                tc.alignment = _AL_L
                ws.row_dimensions[start_row].height = 21
                start_row += 1
            for ci, h in enumerate(headers, 1):
                cell = ws.cell(row=start_row, column=ci, value=h)
                cell.font = _font(10, True, 'FFFFFF')
                cell.fill = _fill(C_BLUE)
                cell.alignment = _AL_C
                cell.border = _B_THIN
            ws.row_dimensions[start_row].height = 19
            first_data = start_row + 1
            for i, row in enumerate(rows):
                rr = first_data + i
                for ci, h in enumerate(headers, 1):
                    val = row.get(h, '')
                    cell = ws.cell(row=rr, column=ci, value=val)
                    cell.font = _font(10)
                    cell.border = _B_HAIR
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cell.alignment = _AL_R
                        if h in NUM_FMTS:
                            cell.number_format = NUM_FMTS[h]
                    elif ci == 1:
                        cell.alignment = _AL_L
                    elif _is_num_str(val):
                        cell.alignment = _AL_R                     # 指标值已是格式化字符串，右对齐与数字列统一
                    else:
                        cell.alignment = _AL_T
                    if i % 2 == 1:                                 # 隔行底纹
                        cell.fill = _fill(C_ZEBRA)
            # 列宽：显式传入（Sheet1 固定列宽）或按内容自适应（Sheet2/3）
            widths = list(col_widths[:n]) if col_widths else []
            if not widths and autofit:
                for h in headers:
                    body = max((_disp_len(r.get(h, '')) for r in rows), default=0)
                    widths.append(min(max(_disp_len(h) + 6, body + 4, 12) * 1.15, 24))
            if widths:
                for ci, w in enumerate(widths, 1):
                    ws.column_dimensions[openpyxl.utils.get_column_letter(ci)].width = w
            # [优化] 2026-09-11 显式写死行高：openpyxl 不写行高时靠打开端自动重算，
            #   但腾讯文档/WPS 在线预览不重算，会把 wrap_text 的换行文本裁掉。
            #   故按各列宽度估算换行行数，取最大者定行高（宁可略高不可裁字）。
            if widths:
                for i, row in enumerate(rows):
                    lines = 1
                    for ci, h in enumerate(headers, 1):
                        v = row.get(h, '')
                        if v is None:
                            continue
                        avail = max(int(widths[ci - 1]) - 2, 4)
                        L = _disp_len(v)
                        lines = max(lines, max(1, -(-L // avail)))
                    ws.row_dimensions[first_data + i].height = round(15.6 * lines + 2.4, 1)
            return first_data + len(rows) + 1

        # Sheet 1: 指标分析（业绩表）
        ws1 = wb.active
        ws1.title = '指标分析'

        # 顶部标题条
        ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=3)
        for ci in range(1, 4):
            ws1.cell(row=1, column=ci).fill = _fill(C_NAVY)
        tc = ws1.cell(row=1, column=1, value=report_name)
        tc.font = _font(14, True, 'FFFFFF')
        tc.alignment = _AL_L
        ws1.row_dimensions[1].height = 30

        # 副标题：交易日数 / 生成时间（数据区间已回归「基础信息」块，此处不再重复）
        bits = []
        if asset_rows:
            bits.append(f"{len(asset_rows)} 个交易日")
        bits.append(f"生成于 {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        ws1.merge_cells(start_row=2, start_column=1, end_row=2, end_column=3)
        sc = ws1.cell(row=2, column=1, value='　·　'.join(bits))
        sc.font = _font(9, False, C_GREY)
        sc.alignment = _AL_L
        ws1.row_dimensions[2].height = 18
        ws1.row_dimensions[3].height = 8

        m_headers = ['指标名称', '数值']
        W1 = [24, 20, 22]          # Sheet1 固定列宽：A 指标名称 / B 数值·策略 / C 说明·基准
        row = 4
        # 基础信息（仅资金类字段；区间日期已由副标题承载，避免重复）
        if base_rows:
            row = write_block(ws1, '基础信息', m_headers, base_rows, row, col_widths=W1)
        # 基准对比
        if has_bench_table:
            row = write_block(ws1, f'策略 vs {bench_label}',
                              ['指标名称', '策略', bench_label], cmp_rows, row, col_widths=W1)
        # 收益 / 风险 / 交易：块顺序与 to_notebook 完全一致
        # [调整] 2026-09-11 有基准时「收益/风险」已在对比块中出现（且多一列基准值），不再单列，
        #   消除「对比块 vs 明细块」同一指标输出两次的问题（与 notebook 行为对齐）。
        blocks = [('交易指标', groups.get('交易', []))]
        if not has_bench_table:
            blocks = [('收益指标', groups.get('收益', [])),
                      ('风险指标', groups.get('风险', [])),
                      ('交易指标', groups.get('交易', []))]
        for group_title, grows in blocks:
            if not grows:
                continue
            if group_title == '交易指标' and not has_records:
                continue
            headers = m_headers + (['说明'] if any(r.get('说明') for r in grows) else [])
            row = write_block(ws1, group_title, headers, grows, row, col_widths=W1)

        # 与图表间留白列（A/B/C 列宽已由 write_block 按 W1 写入）
        ws1.column_dimensions['D'].width = 2

        # Sheet 2: 每日资产（纯数据，兼作业绩图数据源）
        # [优化] 2026-09-11 数据行（含基准净值/累计收益率）已在前面构造完毕，此处直接落表
        ws2 = wb.create_sheet('每日资产')
        bench_cum_col = None
        if asset_rows and has_bench and asset_rows[0].get('基准净值') is not None:
            bench_cum_col = list(asset_rows[0].keys()).index('基准累计收益率') + 1
        a_headers = list(asset_rows[0].keys()) if asset_rows else []
        write_block(ws2, f'{report_name} — 每日资产', a_headers, asset_rows)
        ws2.freeze_panes = 'A3'                 # 冻结标题+表头，长表下滑仍可读
        last_row = 2 + len(asset_rows)          # 数据最后一行（表头row2, 数据row3..）

        # Sheet 1 右侧放业绩图（累计收益曲线，引用 Sheet2 数据）
        if asset_rows:
            from openpyxl.chart import LineChart, Reference
            from openpyxl.chart.axis import ChartLines
            from openpyxl.chart.shapes import GraphicalProperties
            from openpyxl.drawing.line import LineProperties

            keys = list(asset_rows[0].keys())
            ret_col = keys.index('累计收益率') + 1
            nav_col = keys.index('策略净值') + 1
            chart = LineChart()
            chart.title = f'{report_name} — 累计收益曲线'
            chart.style = 2
            chart.height, chart.width = 9.5, 17.5
            # [优化] 2026-09-11 坐标轴：显式 delete=False（否则部分阅读器不画轴）、y 轴百分比、浅灰虚线网格
            chart.x_axis.delete = False
            chart.y_axis.delete = False
            chart.x_axis.tickLblSkip = max(1, len(asset_rows) // 12)   # x 轴日期标签抽稀，避免挤成一团
            chart.y_axis.title = '累计收益率'
            chart.y_axis.numFmt = '0.0%'
            chart.y_axis.majorGridlines = ChartLines()
            chart.y_axis.majorGridlines.spPr = GraphicalProperties(
                ln=LineProperties(solidFill='D9D9D9', prstDash='dash'))
            chart.legend.position = 'b'                                # 图例置底，不占绘图区
            chart.legend.overlay = False

            chart.add_data(Reference(ws2, min_col=ret_col, min_row=2, max_row=last_row),
                           titles_from_data=True)
            chart.series[0].graphicalProperties = GraphicalProperties(
                ln=LineProperties(solidFill=C_STRAT, w=22000))         # 策略：实线
            chart.series[0].smooth = True
            if bench_cum_col:
                chart.add_data(Reference(ws2, min_col=bench_cum_col, min_row=2, max_row=last_row),
                               titles_from_data=True)
                chart.series[1].graphicalProperties = GraphicalProperties(
                    ln=LineProperties(solidFill=C_BENCH, w=18000, prstDash='dash'))  # 基准：虚线
                chart.series[1].smooth = True
            chart.set_categories(Reference(ws2, min_col=1, min_row=3, max_row=last_row))
            ws1.add_chart(chart, "E2")

        # Sheet 3: 交易记录
        if trade_rows:
            ws3 = wb.create_sheet('交易记录')
            write_block(ws3, f'{report_name} — 交易记录', list(trade_rows[0].keys()), trade_rows)
            ws3.freeze_panes = 'A3'

        # 保存
        from pathlib import Path
        current_datetime = datetime.now().strftime("%Y%m%d_%H%M")
        base = self.base_dir or os.getcwd()
        output_path = Path(base) / output_dir / f"{report_name}_{current_datetime}.xlsx"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)
        print(f'Excel 已生成至: {output_path}')
        return str(output_path)

    @staticmethod
    def _aggregate_daily_assets(snapshots: List) -> Dict:
        """
        聚合账户快照为日数据（每日取最后一个快照）
        
        账户类每次交易都会生成快照，一天内可能有多次交易
        此方法将日内多个快照聚合为每日一个数据点，取最后一个快照的资产值
        
        Args:
            snapshots: AccountSnapshot 对象列表
                      每个快照包含 created_at（datetime）和 nav（资产净值）
            
        Returns:
            Dict[date, float]: {日期：资产净值} 字典
                              日期为 date 对象，资产净值为 float
            
        Example:
            >>> daily = AccountAnalyzer._aggregate_daily_assets(account.snapshots)
            >>> # 结果：{date(2024, 1, 1): 100000, date(2024, 1, 2): 101500, ...}
        """
        daily_snapshots = defaultdict(list)
        for snapshot in snapshots:
            snapshot_date = snapshot.created_at.date()
            daily_snapshots[snapshot_date].append(snapshot)

        result = {
            snapshot_date: snaps[-1].nav
            for snapshot_date, snaps in daily_snapshots.items()
        }

        return dict(sorted(result.items()))


    def _calculate_profit(self, trade_records: List) -> List:
        """
        计算每笔交易的盈亏（[重构] 2026-08-04 深度B：支持期货多空）

        使用 FIFO（先进先出）原则匹配开平仓交易，持仓按 (symbol, position_side) 维度：
        - 开多(Buy+Open)：累积持仓，记录平均成本与手续费
        - 平多(Sell+Close / 股票 Sell)：盈亏 = 卖出金额 - 成本 - 手续费
        - 开空(Sell+Open)：累积空头持仓
        - 平空(Buy+Close)：盈亏 = 成本 - 买入金额 - 手续费

        盈亏公式：
        多头：盈亏 = 卖出金额 - 成本 - 手续费；成本 = (平仓量/持仓量) × 总成本
        空头：盈亏 = 成本 - 买入金额 - 手续费

        Args:
            trade_records: 成交记录列表（含 position_effect/position_side/filled_commission）

        Returns:
            List[Dict]: 盈亏记录列表（同旧结构，volume 负数为平仓）
        """
        # 持仓表 (symbol, position_side) → {volume, cost, open_time, open_price, open_fee, invested}
        #   invested = 开仓占用资金（股票=市值=量×价；期货=保证金=量×价×乘数×保证金率），
        #   供 avg_profit/avg_loss(percentage) 计算每笔收益率（混合账户股票/期货口径统一）
        positions = defaultdict(lambda: {'volume': 0, 'cost': 0, 'open_time': None, 'open_price': 0, 'open_fee': 0, 'invested': 0})
        processed_trades = []

        for trade in trade_records:
            if trade.volume == 0 or math.isnan(trade.price):
                continue
            symbol = trade.symbol
            volume = trade.volume
            abs_volume = abs(volume)
            price = trade.price
            side = trade.side
            created_at = trade.created_at
            fee = trade.filled_commission
            # [新增] 2026-08-04 合约乘数（期货盈亏 = 价差×乘数×手数；股票=1）
            multiplier = getattr(trade, 'multiplier', 1)
            position_effect = getattr(trade, 'position_effect', PositionEffect.Open)
            position_side = getattr(trade, 'position_side', PositionSide.Long)
            key = (symbol, position_side)
            pos = positions[key]

            # 开仓 vs 平仓判定（统一股票/期货）：
            #   Open:      Buy→开多；Sell+Short→开空；Sell+Long→股票平仓
            #   Close*:    Long→平多；Short→平空
            if position_effect == PositionEffect.Open:
                if side == OrderSide.Sell and position_side == PositionSide.Short:
                    # ── 开空（期货）──
                    pos['volume'] += abs_volume
                    pos['cost'] += abs_volume * price * multiplier + fee
                    pos['invested'] += abs_volume * price * multiplier * getattr(trade, 'margin_ratio', 1.0)
                    if pos['open_time'] is None:
                        pos['open_time'] = created_at
                        pos['open_price'] = price
                        pos['open_fee'] += fee
                    continue
                if side == OrderSide.Buy:
                    # ── 开多（股票买入 / 期货开多）──
                    pos['volume'] += abs_volume
                    pos['cost'] += abs_volume * price * multiplier + fee
                    pos['invested'] += abs_volume * price * multiplier * getattr(trade, 'margin_ratio', 1.0)
                    if pos['open_time'] is None:
                        pos['open_time'] = created_at
                        pos['open_price'] = price
                        pos['open_fee'] += fee
                    continue
                # Sell + Long + Open = 股票平仓 → 落入下方平仓逻辑
                if side == OrderSide.Sell and pos['volume'] == 0:
                    continue

            # ── 平仓 ──
            if pos['volume'] == 0:
                continue

            cost = (abs_volume / pos['volume']) * pos['cost']
            if position_side == PositionSide.Long:
                profit = abs_volume * price * multiplier - cost - fee
            else:
                # 空头：成本 - 买入金额 - 手续费
                profit = cost - abs_volume * price * multiplier - fee

            open_fee_portion = (abs_volume / pos['volume']) * pos['open_fee']
            invested_portion = (abs_volume / pos['volume']) * pos['invested']

            processed_trades.append({
                'symbol': symbol,
                'profit': profit,
                'open_time': pos['open_time'],
                'close_time': created_at,
                'open_price': pos['open_price'],
                'open_fee': open_fee_portion,
                'close_fee': fee,
                'close_price': price,
                'volume': volume,
                'invested': invested_portion,   # [新增] 2026-08-04 开仓占用资金（股票=市值/期货=保证金）
                'original_trade': trade
            })

            pos['volume'] -= abs_volume
            pos['cost'] -= cost
            pos['open_fee'] -= open_fee_portion
            pos['invested'] -= invested_portion

            if pos['volume'] == 0:
                pos['open_time'] = None
                pos['open_price'] = 0
                pos['open_fee'] = 0
                pos['invested'] = 0

        return processed_trades



