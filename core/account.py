# 账户管理模块
#
# 两个账户实现，共享相同的下单计算逻辑，差异仅在执行层：
#
#   AccountManager  — 完整账户，维护 TradeRecord + snapshots，支持事后分析
#   FastAccount     — 轻量账户，仅维护现金 + 持仓，跳过 TradeRecord/快照
#
# 架构：
#   order_percent ── 计算层 (nav → 截断 → commission → lot_size → volume) ──┐
#   order_volume  ── 验证层 (lot_size → price)                            ──┤
#                                                                           │
#   AccountManager._process_order  ← TradeRecord + snapshot + 现金更新     │
#   FastAccount._process_order     ← 现金 + 持仓更新 (无 TradeRecord)      │
#
# 设计原则：计算逻辑完全一致，FastAccount 只替换执行层，策略代码零改动。
#
#这个类是带东八时区的，逐一其他数据要时区一致
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import pandas as pd
from .storage import context
from .symbol_classifier import classify_symbol
import numpy as np


# ============================================================================
# 枚举常量 - 参考掘金SDK规范
# ============================================================================

class OrderSide:
    """买卖方向"""
    Unknown = 0
    Buy = 1      # 买入
    Sell = 2     # 卖出

    @staticmethod
    def to_str(side: int) -> str:
        """转换为字符串"""
        return 'buy' if side == OrderSide.Buy else 'sell'


class PositionEffect:
    """开平标志"""
    Unknown = 0
    Open = 1           # 开仓
    Close = 2          # 平仓
    CloseToday = 3      # 平今仓
    CloseYesterday = 4  # 平昨仓


class PositionSide:
    """持仓方向"""
    Unknown = 0
    Long = 1     # 多方向
    Short = 2    # 空方向


class OrderType:
    """委托类型"""
    Unknown = 0
    Limit = 1          # 限价委托
    Market = 2         # 市价委托


# [对齐掘金 2026-08-04] 模块级常量别名（gm 风格：OrderSide_Buy / PositionEffect_CloseToday）
#   与上述类属性数值完全等价，供掘金风格策略代码直接引用，同时保留 OrderSide.Buy 类属性用法。
OrderSide_Buy = OrderSide.Buy
OrderSide_Sell = OrderSide.Sell
OrderType_Limit = OrderType.Limit
OrderType_Market = OrderType.Market
PositionEffect_Open = PositionEffect.Open
PositionEffect_Close = PositionEffect.Close
PositionEffect_CloseToday = PositionEffect.CloseToday
PositionEffect_CloseYesterday = PositionEffect.CloseYesterday
PositionSide_Long = PositionSide.Long
PositionSide_Short = PositionSide.Short


# ============================================================================
# [新增] 2026-09-18 账户类型（口径分流；权威设计见 docs/后续升级ft2.core的账户管理.md §18.6）
#   [2026-09-18 晚 修订] 默认由 'futures' 改回 'stock' —— 主场景 = 指数代 ETF 回测（现货语义）；
#   合约口径（指数/期货双向）改为**显式声明**：account_type='futures' 或 future_config 声明
#   'stock'（默认）= 纯现货（指数也走现货）；期货品种由入口闸拒绝
#   'futures'       = 指数/期货品种 → 合约口径（保证金、双向、无印花）；个股/ETF → 现货（现金）
# ============================================================================
ACCOUNT_FUTURES = 'futures'
ACCOUNT_STOCK = 'stock'
ACCOUNT_TYPES = (ACCOUNT_FUTURES, ACCOUNT_STOCK)


def _normalize_account_type(account_type: str) -> str:
    """校验账户类型（非法值 → ValueError，不静默）"""
    if account_type not in ACCOUNT_TYPES:
        raise ValueError(f"account_type 必须为 {ACCOUNT_TYPES} 之一（收到 {account_type!r}）")
    return account_type


# ============================================================================
# 数据类
# ============================================================================

@dataclass
class ContractSpec:
    """期货合约规格数据类

    [新增] 2026-08-04 期货支持 — 由策略 on_init 通过 register_contract() 注册。
    字段命名对齐掘金官网：multiplier/margin_ratio 见 get_symbols(日度交易信息)，
    price_tick/delisted_date 见 get_symbol_infos(标的基本信息)。

    Args:
        symbol: 合约代码，如 'RB2510.SHF'
        multiplier: 合约乘数（每手对应标的单位数量），如螺纹钢=10、沪深300=300
        margin_ratio: 保证金比例，如 0.08（开仓保证金 = 价格×乘数×margin_ratio×手数）
        margin_ratio_near: [参考掘金 marginfloat_ratio2] 临近交割(距最后交易日≤2交易日)保证金上浮率，
                           None 表示不分级（恒用 margin_ratio）
        price_tick: 最小变动价位，如螺纹钢=1.0
        exchange: 交易所：SHFE/DCE/CZCE/CFFEX/INE
        delisted_date: 最后交易日（对齐掘金 get_symbol_infos.delisted_date）
    """
    symbol: str
    multiplier: int
    margin_ratio: float
    margin_ratio_near: float = None   # [参考掘金] 临近交割保证金上浮率（分级保证金）
    price_tick: float = 1.0
    exchange: str = ''
    delisted_date: str = ''

    def effective_margin_ratio(self, remaining_days: int = None) -> float:
        """按剩余交易日动态选择保证金率（对齐掘金 marginfloat_ratio1/2 分级思想）。

        remaining_days ≤ 2 且配置了 margin_ratio_near → 上浮费率；否则基准费率。
        remaining_days=None（未配置交割日）时恒用基准费率。
        """
        if self.margin_ratio_near and remaining_days is not None and remaining_days <= 2:
            return self.margin_ratio_near
        return self.margin_ratio


def shortable_spec(symbol: str, multiplier: int = 1,
                   margin_ratio: float = 1.0) -> ContractSpec:
    """可做空品种的规格工厂 —— 默认值**唯一来源**。

    [新增] 2026-09-17 收敛默认值漂移：
      此前 account.register_index(margin_ratio=0.10) 与 backtest.register_index(
      margin_ratio=1.0) 两处默认值不一致 —— 同一个动作走不同入口得到不同杠杆，
      且 0.10 是 10 倍杠杆、静默生效。此处收敛为单一来源，杜绝再次漂移。
      由账户类型分流的指数默认规格（futures 型 `_get_contract`）等使用。

    回测口径的参数语义：
        multiplier=1     → 1 点 = 1 元（不涉及真实合约乘数）
        margin_ratio=1.0 → 1:1 全额无杠杆（做空探索的 SR/MDD 应与做多策略可比）
        margin_ratio=0.8 → 贴真实融券保证金比例

    不设置 delisted_date（指数无交割日）→ _remaining_days() 恒返回 None
    → effective_margin_ratio() 恒用基准费率，分级保证金不参与。
    """
    return ContractSpec(
        symbol=symbol,
        multiplier=multiplier,
        margin_ratio=margin_ratio,
        delisted_date='',
    )


@dataclass
class Position:
    """统一持仓对象 — 对齐掘金 gm Position（股票/期货通用）

    [新增] 2026-08-04 深度B重构：股票/期货统一持仓表 (symbol, side) → Position。
    字段与 gm Position 回报一致：symbol/side/volume/volume_today/vwap/fpnl
      - 股票：side=PositionSide.Long（恒多头），multiplier=1
      - 期货：side=Long/Short，multiplier=合约乘数
    vwap = 加权开仓均价（对齐 Position.vwap，不含手续费）
    """

    symbol: str
    side: int
    volume: int = 0
    volume_today: int = 0     # 今仓（期货平今依据；股票=当日买入）
    vwap: float = 0.0         # 加权开仓均价（不含手续费）

    def is_empty(self) -> bool:
        """持仓为零"""
        return self.volume == 0

    def open(self, volume: int, price: float):
        """开仓：加权 vwap，今仓同步增加"""
        new_vol = self.volume + volume
        self.vwap = ((self.vwap * self.volume + price * volume) / new_vol
                     if new_vol > 0 else 0.0)
        self.volume = new_vol
        self.volume_today += volume

    def close(self, volume: int, today_volume: int = None):
        """平仓。today_volume=None → FIFO 先平今仓（对齐掘金"期货默认平今"）；
        CloseToday 传 today_volume=volume；CloseYesterday 传 today_volume=0。"""
        if today_volume is None:
            today_volume = min(self.volume_today, volume)
        self.volume_today -= today_volume
        self.volume -= volume

    def fpnl(self, price: float, multiplier: int = 1) -> float:
        """浮动盈亏：多头 (price-vwap)、空头 (vwap-price) × 乘数 × 手数（对齐 Position.fpnl）"""
        if self.side == PositionSide.Long:
            return (price - self.vwap) * multiplier * self.volume
        return (self.vwap - price) * multiplier * self.volume

    def used_bail(self, price: float, multiplier: int, margin_ratio: float) -> float:
        """已用保证金 = 持仓市值 × 保证金率（股票调用方传 margin_ratio=0 即无保证金）"""
        return self.volume * price * multiplier * margin_ratio

    def to_dict(self) -> Dict:
        """转 dict（get_position 对外输出，键名对齐 gm Position 回报）"""
        return {
            'symbol': self.symbol,
            'side': self.side,
            'volume': self.volume,
            'volume_today': self.volume_today,
            'vwap': round(self.vwap, 3),
        }


@dataclass
class PositionSnapshot:
    """持仓快照数据类（字段对齐掘金 Position：symbol/side/volume/volume_today/vwap）"""
    symbol: str
    side: int = PositionSide.Long
    volume: float = 0.0
    volume_today: float = 0.0
    vwap: float = 0.0
    price: float = 0.0
    created_at: datetime = None


@dataclass
class AccountSnapshot:
    """账户快照数据类（字段对齐掘金 Cash：balance/nav/available/used_bail/fpnl/market_value）"""
    balance: float       # 账面资金（对齐 Cash.balance）
    nav: float
    created_at: datetime
    positions: Dict[str, PositionSnapshot] = field(default_factory=dict)
    # [新增] 2026-08-04 期货字段（`used_bail` 仅期货持仓非零；`fpnl` 自 2026-09-17 起**含股票**）
    used_bail: float = 0.0   # 已用保证金（对齐 Cash.used_bail，当前所有期货持仓占用）
    fpnl: float = 0.0        # 浮动盈亏 = **全部持仓**之和（含股票，对齐 Cash.fpnl = sum(each position fpnl)）
                             #   ⚠ 与 NAV **解耦**：NAV 只用期货部分浮盈（股票浮盈已含在 market_value 内，再进会双算）
    # [新增] 2026-09-17 仓位管理基座（对齐 Cash.market_value）：
    #   **仅股票持仓现价市值** = Σ股票(volume × price)；期货不贡献市值（只贡献 fpnl）
    #   ⚠ 恒等式为 `nav = balance + Σ股票成本 + fpnl` —— `fpnl` 已含股票，代入 `market_value` 会双算
    market_value: float = 0.0
    # [新增] 2026-09-18 两融信用层（未注册任何 credit 标的时恒 0）：
    liability: float = 0.0        # 总负债 = Σ融资本金(含计提利息) + Σ融券现价市值 + Σ融券利息
    maintain_ratio: float = 0.0   # 维持担保比例 = (nav + liability) / liability（无负债时 0）
    interest_accrued: float = 0.0 # 累计计提利息（融资+融券，懒计提）


# [新增] 2026-09-18 两融信用层 —— 账户级默认参数（register_credit 未显式给定时回落至此）
#   数值取国内两融业务常见中枢：融资 ~5.6%、融券 ~8.6%、担保品折算 70%、融券保证金 80%
DEFAULT_CREDIT_CONFIG = {
    'fin_rate': 0.056,            # 融资年利率
    'sec_rate': 0.086,            # 融券年利率
    'pledge_rate': 0.70,          # 担保品折算率（注册标的默认值）
    'fin_margin_ratio': 1.0,      # 融资保证金比例（1.0 = 1:1 无杠杆上限）
    'sec_margin_ratio': 0.80,     # 融券保证金比例
    'default_pledge_rate': 0.65,  # 未注册两融的股票持仓折算率（仍是资产，仅折算进可用保证金）
    'warn_line': 1.50,            # 维持担保比例警戒线（低于打印警告）
    'close_line': 1.30,           # 平仓线（低于拒绝新开信用仓；不模拟强平，见 §十一 拍板 4）
}


@dataclass
class CreditSpec:
    """两融标的规格数据类 — 费率/折算率/保证金比例（gm 查询接口字段的裁剪版）。

    [新增] 2026-09-18 两融信用层；[无感化] 2026-09-18 起 register_credit() 为**可选覆盖**
    （未注册标的调用 credit_* 时按账户级默认即时生效），费率/比例缺省回落
    DEFAULT_CREDIT_CONFIG（账户级 credit_config）。
    [去资格化] 2026-09-18 删除 marginable/shortable —— 回测框架不做品种资格检验
    （券商侧概念；任何标的均可 credit_*，想限制就在策略层不调用）。

    Args:
        symbol: 标的代码（股票/ETF）
        fin_rate: 融资年利率（按自然日计息，懒计提）
        sec_rate: 融券年利率
        pledge_rate: 担保品折算率（该标的作为担保品时计入可用保证金的折扣）
        fin_margin_ratio: 融资保证金比例（1.0 = 融资买入 1 元占用 1 元保证金额度）
        sec_margin_ratio: 融券保证金比例（融券卖出 1 元市值占用 0.8 元保证金额度）
    """
    symbol: str
    fin_rate: float = 0.056
    sec_rate: float = 0.086
    pledge_rate: float = 0.70
    fin_margin_ratio: float = 1.0
    sec_margin_ratio: float = 0.80


@dataclass
class CreditLedger:
    """两融负债台账 — 按 (symbol, side) 键，与持仓表同构。

    [新增] 2026-09-18 两融信用层。
      - side=Long  → 融资负债：principal = 借入现金（含费用），liability 贡献 = principal + interest
      - side=Short → 融券：principal = 卖出所得（**冻结**，只能用于买券还券，占用不进负债）；
                     融券证券负债 = 持仓现价市值（在 _position_nav_parts 的 liability 维度）；
                     interest = 融券费用（按 principal × sec_rate 计提，计入负债）

    interest 懒计提：在开仓/还款/还券/快照/查询等"负债可能被读取"的时机调用
    _accrue_interest()，principal 变更点即计提断点，保证利息精确。
    """
    symbol: str
    side: int
    principal: float              # 融资本金 / 融券卖出所得（冻结）
    open_date: object = None      # 建仓日期（datetime.date；离线场景 None → 利息恒 0）
    rate: float = 0.056           # 该笔负债年利率（融资=fin_rate / 融券=sec_rate）
    interest: float = 0.0         # 累计计提利息
    last_accrual: object = None   # 上次计提日（懒计提游标）


@dataclass
class TradeRecord:
    """成交记录数据类 - 字段命名对齐掘金 Order 回报（filled_volume/filled_amount/filled_commission）"""
    created_at: datetime
    symbol: str
    price: float
    volume: float
    side: int                        # 买卖方向: 1=买入, 2=卖出
    position_effect: int             # 开平标志: 1=开仓, 2=平仓
    position_side: int = PositionSide.Long  # 持仓方向: 1=多, 2=空
    order_type: int = OrderType.Limit  # 委托类型: 1=限价, 2=市价
                                       #  [规范] 2026-09-18：ft2 下单不设该参数（回测无委托
                                       #  类型语义），恒为默认值 Limit；保留字段以维持 gm
                                       #  Order 回报形状（Record/回执 dict 不变）
    filled_commission: float = 0.0   # 成交手续费（对齐 Order.filled_commission）
    order_id: str = ''
    filled_volume: float = 0.0        # 已成交数量（对齐 Order.filled_volume）
    filled_amount: float = 0.0        # 成交金额（对齐 Order.filled_amount）
    multiplier: int = 1               # [新增] 2026-08-04 合约乘数（股票=1，期货=合约乘数，analyzer 盈亏用）
    # [新增] 2026-08-04 实际保证金率：命名对齐 gm get_symbols 字段 margin_ratio；
    #   股票=1，期货=开仓时生效比率（含 margin_ratio_near 分级）。内部计算字段
    #   （analyzer 保证金口径收益率），gm Order 回报无此字段，不进 to_dict()
    margin_ratio: float = 1.0
    # [新增] 2026-05-30 信号备注，可追溯每笔交易触发原因（如 "温度计75度买入"）
    note: str = ''

    def to_dict(self) -> Dict:
        """转 dict — [重构] 2026-08-04 对齐 gm get_orders 返回 List[Dict]。

        字段命名对齐 gm Order（DictLikeOrder._fields）：
        volume=委托量, price=委托价, filled_vwap=已成均价（ft2 单笔全成=price），
        status 不输出（ft2 全成交，无委托状态机）。
        """
        return {
            'order_id': self.order_id,
            'symbol': self.symbol,
            'side': self.side,
            'position_effect': self.position_effect,
            'position_side': self.position_side,
            'order_type': self.order_type,
            'volume': self.volume,
            'price': self.price,
            'filled_volume': self.filled_volume,
            'filled_vwap': self.price,
            'filled_amount': self.filled_amount,
            'filled_commission': self.filled_commission,
            'created_at': self.created_at,
            # ft2 扩展字段
            'multiplier': self.multiplier,
            'note': self.note,
        }


# ============================================================================
# _OrderMixin — 下单共用逻辑 (AccountManager / FastAccount 共享，股票+期货)
# ============================================================================

class _OrderMixin:
    """下单共用逻辑 — AccountManager 与 FastAccount 共享（股票+期货）。

    设计原则（对齐文件头）：计算逻辑完全一致，两个账户只替换执行层。

    [订单层] order_volume/order_percent/order_value 签名统一（对齐掘金 GM），
      参数顺序/验证链/期货分叉单份维护（杜绝两端签名错位）；
      股票执行层差异走 _process_stock_order hook，
      Sell 比例持仓读取走 _get_stock_position_volume hook。

    [期货层] 纯计算/持仓操作集中于此，持仓统一用 Position 对象（(symbol, side) 表）：

      - 合约规格：register_contract / _get_contract
      - 保证金：_calc_margin / _get_used_bail / _get_available_cash（含按到期日分级）
      - 手续费：_calc_future_commission
      - 校验：FUTURE_ORDER_MATRIX / _validate_future_order
      - 执行：_process_future_order（成交记录差异走 _record_future_trade hook）
      - 持仓：_update_future_position（操作单方向 Position）
      - 目标持仓：order_target_volume/value/percent + long/short/target

    账务模型（对齐真实期货账户 + 掘金 Cash 字段命名，做法B）：
      balance      = 账面资金（对齐 Cash.balance；初始 + 已实现盈亏 - 手续费），保证金不从此扣减
                     [信用模式] 融券卖出所得也进 balance 但**冻结**（只能买券还券，拍板 6A）
      used_bail    = 已用保证金（对齐 Cash.used_bail；遍历持仓动态计算）
      fpnl         = 浮动盈亏 = **全部持仓**之和（对齐 Cash.fpnl = sum(each position fpnl)；**含股票**）
      order_frozen = 冻结资金（对齐 Cash.order_frozen；当前恒为 0）
      market_value = 股票持仓现价市值（对齐 Cash.market_value；期货不贡献市值、只贡献 fpnl）
      liability    = 总负债 = Σ融资本金(含利息) + Σ融券现价市值 + Σ融券利息 [新增 2026-09-18 信用层]
      available    = balance - used_bail - order_frozen                       （普通模式）
                     信用开仓额度 = _calc_credit_margin()（保证金可用余额，必扣期货 used_bail）
      nav          = balance + Σ nav_add − liability
                     = balance + 股票现价市值 + 期货浮盈 − 负债
                     ≡ balance + Σ股票成本 + fpnl − liability   ← ⚠ fpnl 含股票，代入 market_value 会双算
                     （无信用负债时 liability=0，与原式逐位一致）

    持仓权益贡献唯一来源 = _position_nav_parts(symbol, pos, price) -> (nav_add, liability, occ)：
      股票 Long（含融资买入）→ +现价市值 / 期货 → +fpnl / 融券 Short → 0（负债承担）

    开仓：校验 available ≥ 保证金+手续费 → balance -= 手续费 → 持仓增加（used_bail 自动上升）
    平仓：balance += 平仓盈亏 - 手续费 → 持仓减少（used_bail 自动下降）
    与方案文档差异：文档"开仓扣保证金/平仓释放"会把持仓期 NAV 低估保证金，
    此处保证金不进出 balance，持仓期权益正确。
    """

    # ─────────────────────────────────────────────
    # 订单层（签名统一对齐掘金 GM，两端共享）
    # ─────────────────────────────────────────────

    def _check_position_effect(self, symbol: str, position_effect: int) -> None:
        """position_effect 值域校验（[规范] 2026-09-18 下单必传面规范 v3）。

        - **必传由签名保证**：`position_effect` 为 keyword-only 必传参数（省略 → 原生
          TypeError "missing 1 required keyword-only argument"）。它是全库**唯一必传**
          的下单参数——省略会产生多义（Sell+Open=开空 vs Sell+Close=平多）。
        - 本函数只校验"值对不对"：合法值 = 四枚举之一；
          **股票/ETF（未注册合约账务）仅允许 Open/Close**（平今/平昨为期货专有概念，
          股票传入必是误用 → 明确报错）。
        - 合约的 (side, position_effect) 组合合法性由 _validate_future_order /
          FUTURE_ORDER_MATRIX 承担（如 Buy+Close 无空头 → 拒绝）。
        """
        if position_effect not in (PositionEffect.Open, PositionEffect.Close,
                                   PositionEffect.CloseToday, PositionEffect.CloseYesterday):
            raise ValueError(
                f"Invalid position_effect {position_effect!r} for {symbol}："
                f"必须为 PositionEffect.Open/Close/CloseToday/CloseYesterday")
        if not self._has_contract(symbol) and position_effect not in (PositionEffect.Open,
                                                                      PositionEffect.Close):
            raise ValueError(
                f"{symbol} 为股票（未注册合约账务），position_effect 仅支持 Open/Close"
                f"（平今/平昨为期货概念），收到 {position_effect!r}")

    # ── 账户类型闸（[新增] 2026-09-18，docs §18.6）──

    def _reject_by_account_type(self, symbol: str, side: int,
                                position_effect: int) -> bool:
        """账户类型 × 品种类的口径闸（返回 True = 已拒绝，调用方直接 return []）。

        规则（全部为响亮拒绝，无静默路径）：
          ① stock 型（纯现货）不支持期货品种（消息指明改用 futures 型）
          ② 现货口径标的：Sell+Open（开空）→ 拒绝（做空走 credit_* 或初始化声明合约口径）
          ③ 现货口径标的：Buy+Close（平空）→ 拒绝（无空仓可平；买入请用 Buy+Open）
        """
        if self.account_type == ACCOUNT_STOCK and self._is_future(symbol):
            print(f"委托拒绝：账户类型 stock（纯现货）不支持期货品种 {symbol}——"
                  f"如需期货口径请用 account_type='futures'")
            return True
        if not self._has_contract(symbol):
            if side == OrderSide.Sell and position_effect == PositionEffect.Open:
                print(f"委托拒绝：{symbol} 为现货口径，不支持 Sell+Open 开空——"
                      f"做空个股请用 credit_*（两融），或声明合约口径"
                      f"（指数：account_type='futures'；任意品种："
                      f"future_config['contracts']）")
                return True
            if side == OrderSide.Buy and position_effect == PositionEffect.Close:
                print(f"委托拒绝：{symbol} 为现货口径且无空仓，不支持 Buy+Close 平空——"
                      f"买入请用 Buy+Open")
                return True
        return False

    def order_volume(
        self,
        symbol: str,
        volume: int,
        side: int,
        *,
        position_effect: int,
        price: float = 0,
        note: str = '',
    ) -> List[Dict]:
        """按指定数量委托（统一版，AccountManager/FastAccount 共享）。

        [规范] 2026-09-18 下单必传面规范 v3（详见 core/AI.md §2.2 / 全景索引 §3.1）：
        - 前 3 位为位置参数（symbol/volume/side，与 gm 同位）；**其余一律关键字传参**。
        - **position_effect 必传**（keyword-only required，省略 → 原生 TypeError）：
          全库唯一必传的下单参数——省略会让 Sell 多义（开空 vs 平多）。
        - **不提供 order_type**（回测无委托类型语义、全库零消费；gm 侧必传 ⇒ 迁移时补，
          差异声明见文档）。
        - price=0 表示未指定 → 以当 bar 价成交（gm 默认同款；0/None 等价）。

        期货分叉：side+position_effect 组合校验 → _process_future_order（保证金路径）；
        股票路径：执行层差异走 _process_stock_order hook。

        Args:
            symbol: 交易品种代码
            volume: 委托数量（正数）
            side: 买卖方向，OrderSide.Buy=1买入, OrderSide.Sell=2卖出
            position_effect: 开平标志（必传）：Open/Close；合约另支持 CloseToday/CloseYesterday
            price: 委托价格；0（默认）= 未指定，以当 bar 价成交

        Returns:
            List[Dict]: 委托回报（[重构] 2026-08-04 对齐 gm 下单返回 List[Dict]），
                        校验/资金/持仓失败返回空列表 []
        """
        if not isinstance(volume, (int, float)) or volume <= 0:
            raise ValueError("Order volume must be a positive number")

        # 品种自动识别交易单位
        lot_size = self._get_lot_size(symbol)
        volume = int(volume / lot_size) * lot_size
        if volume == 0:
            raise ValueError("Volume rounded to zero by lot_size")

        if side not in (OrderSide.Buy, OrderSide.Sell):
            raise ValueError(f"Invalid side value: {side}, must be OrderSide.Buy or OrderSide.Sell")

        # [规范] 2026-09-18 position_effect 必传（签名）+ 值域校验（本函数）
        self._check_position_effect(symbol, position_effect)

        # [新增] 2026-09-18 账户类型闸（口径分流；拒绝 → []，消息指明出路）
        if self._reject_by_account_type(symbol, side, position_effect):
            return []

        price = price or self._get_price(symbol)
        if price <= 0:
            raise ValueError(f"Invalid price {price} for {symbol}")

        # 合约分叉：校验 side+position_effect 组合合法性 → 保证金路径
        #   对齐掘金 GM：期货/注册品种用 (side, position_effect) 表达开平方向，支持做空。
        #   Buy+Open=开多 / Sell+Close=平多 / Sell+Open=开空 / Buy+Close=平空
        if self._has_contract(symbol):
            error = self._validate_future_order(symbol, volume, side, position_effect)
            if error:
                print(f"订单失败: {error}")
                return []
            filled = self._process_future_order(symbol, volume, side, position_effect,
                                                price, note)
        else:
            # 股票路径：执行层由子类提供
            filled = self._process_stock_order(symbol, volume, side, position_effect,
                                               price, note)

        if not filled:
            return []
        return self._order_receipt(symbol, volume, side, position_effect, price, note)

    def order_percent(
        self,
        symbol: str,
        percent: float,
        side: int,
        *,
        position_effect: int,
        price: float = 0,
        note: str = '',
    ) -> List[Dict]:
        """按账户净值比例委托（统一版，AccountManager/FastAccount 共享）。

        [规范] 2026-09-18：签名同 order_volume —— 前 3 位位置参数；position_effect 必传
        （关键字）；不提供 order_type；price=0 未指定 → 当 bar 价成交。
        期货按账户净值×percent 计算手数（_order_percent_future），股票按 nav×percent 计算金额。

        Args:
            symbol: 交易品种代码
            percent: 委托比例，0-1之间（正数）
            side: 买卖方向，OrderSide.Buy=1买入, OrderSide.Sell=2卖出
            position_effect: 开平标志（必传）：Open/Close；合约另支持 CloseToday/CloseYesterday
            price: 委托价格；0（默认）= 未指定，以当 bar 价成交

        Returns:
            List[Dict]: 委托回报（校验/资金/持仓失败返回 []）

        Raises:
            ValueError: 比例超出范围，或计算出的数量为0，或 position_effect 非法
        """
        if not 0 < abs(percent) <= 1:
            raise ValueError("Percent must be between -1 and 1 (non-zero)")

        # [规范] 2026-09-18 position_effect 必传（签名）+ 值域校验（提前到计算前报错）
        self._check_position_effect(symbol, position_effect)

        # [新增] 2026-09-18 账户类型闸（口径分流；拒绝 → []，消息指明出路）
        if self._reject_by_account_type(symbol, side, position_effect):
            return []

        # 合约分叉：基于可用资金(而非总权益)×percent 计算手数（期货/注册品种）
        if self._has_contract(symbol):
            return self._order_percent_future(symbol, percent, side, position_effect,
                                              price, note)

        nav = self.get_account()['nav']

        order_amount = nav * abs(percent)

        if side == OrderSide.Buy:
            # [修复] 2026-09-17 混用场景：balance 可能含期货已占用保证金，按真实可用资金截断
            #   ⚠ 必须**无条件**核算：available ≤ balance，只在"余额不足"时才查会漏掉
            #   available < amount ≤ balance 的中间地带（纯股票账户 available == balance → 零行为变化）
            order_amount = min(order_amount, max(self._get_available_cash(), 0.0))

        price = price or self._get_price(symbol)
        if price <= 0:
            raise ValueError(f"Invalid price {price} for {symbol}")

        lot_size = self._get_lot_size(symbol)  # 品种自动识别交易单位

        if side == OrderSide.Buy:
            commission = max(
                round(order_amount * self.fee_config['commission_rate'], 2),
                self.fee_config['min_commission']
            )
            available_amount = order_amount - commission
            volume = int(available_amount / price)
            volume = int(volume / lot_size) * lot_size     # 对齐交易单位
        else:
            current_pos = self._get_stock_position_volume(symbol)   # 执行层 hook
            volume = int(current_pos * abs(percent))
            volume = int(volume / lot_size) * lot_size     # 对齐交易单位

        if volume == 0:
            raise ValueError("Calculated order volume is zero")

        return self.order_volume(symbol, volume, side, position_effect=position_effect,
                                 price=price, note=note)

    def order_value(
        self,
        symbol: str,
        value: float,
        side: int,
        *,
        position_effect: int,
        price: float = 0,
        note: str = '',
    ) -> List[Dict]:
        """按指定价值委托（统一版，对齐掘金 GM order_value）。

        [规范] 2026-09-18：签名同 order_volume —— 前 3 位位置参数；position_effect 必传
        （关键字）；不提供 order_type；price=0 未指定 → 当 bar 价成交。
        计算方式（与掘金一致）：volume = value / price，向下取整到最小交易单位。

        Args:
            symbol: 交易品种代码
            value: 委托价值（金额）
            side: 买卖方向
            position_effect: 开平标志（必传）：Open/Close；合约另支持 CloseToday/CloseYesterday
            price: 委托价格；0（默认）= 未指定，以当 bar 价成交
        """
        # [规范] 2026-09-18 position_effect 必传（签名）+ 值域校验（提前到计算前报错）
        self._check_position_effect(symbol, position_effect)

        # [新增] 2026-09-18 账户类型闸（口径分流；拒绝 → []，消息指明出路）
        if self._reject_by_account_type(symbol, side, position_effect):
            return []

        price = price or self._get_price(symbol)
        if price <= 0:
            raise ValueError(f"Invalid price {price} for {symbol}")

        volume = int(value / price)
        lot_size = self._get_lot_size(symbol)
        volume = int(volume / lot_size) * lot_size
        if volume == 0:
            raise ValueError("Calculated order volume is zero")

        return self.order_volume(symbol, volume, side, position_effect=position_effect,
                                 price=price, note=note)

    def _process_stock_order(self, symbol: str, volume: int, side: int,
                             position_effect: int,
                             price: float, note: str = '') -> str:
        """股票订单执行层 hook — 由子类实现。

        AccountManager：生成 order_id → _process_order（TradeRecord+快照）
        FastAccount：直接 _process_order（现金+持仓，轻量）
        """
        raise NotImplementedError("_process_stock_order 必须由子类实现")

    def _get_stock_position_volume(self, symbol: str) -> float:
        """股票持仓数量 hook — 由子类实现（Sell 比例委托用）。

        AccountManager：持仓 dict {'volume', 'vwap'} → ['volume']
        FastAccount：持仓 float → 直接返回
        """
        raise NotImplementedError("_get_stock_position_volume 必须由子类实现")

    def register_contract(self, symbol: str, multiplier: int, margin_ratio: float,
                          price_tick: float = 1.0, exchange: str = '',
                          delisted_date: str = ''):
        """
        注册期货合约规格。期货下单前必须注册，否则拒绝成交。

        ⚠ [新增] 2026-09-18 双注册互斥：已注册两融（register_credit）的标的拒绝再注册
        合约账务——融券（负债式）与保证金式做空不可混于同一标的。

        参数命名对齐掘金官网：multiplier/margin_ratio(get_symbols)、
        price_tick/delisted_date(get_symbol_infos)。策略 on_init 中调用：

            context.account.register_contract('RB2510.SHF',
                multiplier=10, margin_ratio=0.08, price_tick=1.0)

        Args:
            symbol: 合约代码，如 'RB2510.SHF'
            multiplier: 合约乘数，如螺纹钢=10、沪深300=300
            margin_ratio: 保证金比例，如 0.08
            price_tick: 最小变动价位，默认 1.0
            exchange: 交易所：SHFE/DCE/CZCE/CFFEX/INE
            delisted_date: 最后交易日
        """
        # [新增] 2026-09-18 双注册互斥（合约口径 ⇄ 两融，同一约束）
        #   [无感化] 2026-09-18：判定扩为"注册表 或 台账已 engage"（拦住无感使用后的再注册）
        if self._credit_engaged(symbol):
            raise ValueError(
                f"标的 {symbol} 已进入两融账务（register_credit 或已有信用负债），"
                f"禁止再注册合约账务——保证金式做空与融券（负债式）不可混于同一标的")
        self._contracts[symbol] = ContractSpec(
            symbol=symbol,
            multiplier=multiplier,
            margin_ratio=margin_ratio,
            price_tick=price_tick,
            exchange=exchange,
            delisted_date=delisted_date,
        )

    def _is_future(self, symbol: str) -> bool:
        """判断是否期货合约（通过品种分类器后缀识别）"""
        return classify_symbol(symbol) == 'future'

    def _is_index(self, symbol: str) -> bool:
        """判断是否指数品种（通过品种分类器识别）

        [新增] 2026-09-18 账户类型分流：futures 型（默认）下指数默认合约口径。
        """
        return classify_symbol(symbol) == 'index'

    def _has_contract(self, symbol: str) -> bool:
        """判断是否走合约口径（期货 / 显式声明 / futures 型指数）

        [修复] 2026-09-16 补认 future_config['contracts']：
          此前该门控只看 _contracts，导致 future_config['contracts'] 里配置的非期货
          品种（如指数）永远走不到 _get_contract 的二级解析 —— 路由先被判为"无合约"
          而落到股票路径，二级解析成为死代码。
          修复后：future_config['contracts'] 的品种自动走合约路径，且因 run_fast 会把
          future_config 透传给新建的 FastAccount，full / fast 双模式行为一致。
        [新增] 2026-09-18 账户类型分流（docs §18.6）：
          - futures 型（默认）：指数 = 合约口径（第 0 笔起，零注册/零声明）
          - stock 型：指数走现货（复现旧行为）；期货品种由入口闸拒绝
          - 显式声明（_contracts / future_config['contracts']）在任何类型下都生效
        """
        return (self._is_future(symbol)
                or symbol in self._contracts
                or symbol in (self.future_config or {}).get('contracts', {})
                or (self.account_type == ACCOUNT_FUTURES and self._is_index(symbol)))

    # [删除] 2026-09-18 `register_shortable`（含旧名 `register_index`）—— 被"账户类型分流"取代：
    #   ① 指数（futures 型默认为合约口径）：无需注册、无需声明即可 Sell+Open 开空 / 双向交易
    #   ② 任意品种 / 自定义规格：初始化 future_config={'contracts': {sym: {'multiplier': ..., 'margin_ratio': ...}}}
    #   迁移表（硬删除，不留别名）：
    #     account.register_shortable(sym, m, r) → 初始化 future_config['contracts'][sym]（或整 run account_type）
    #     bt.register_shortable(sym, m, r)      → bt.set_future_config({'contracts': {sym: {...}}})
    #   删除理由：口径声明收敛到"账户类型 + 初始化配置"（运行时零注册），见 docs §18.6 / §18.7。

    def _get_contract(self, symbol: str) -> ContractSpec:
        """获取合约规格（[重构] 2026-08-04 方案A 三级解析：注册 > 品种配置 > 统一默认）。

          - 一级：register_contract() 显式注册（有品种数据时最高优先）
          - 二级：future_config['contracts'][symbol] 按品种精确配置
          - 三级：future_config 默认值兜底（无品种数据时统一乘数/保证金率，
                  需配置 default_multiplier 或 default_margin_ratio 才启用；
                  构造后缓存进 _contracts）
          - [新增] 2026-09-18：futures 型（默认）指数兜底 = shortable_spec 默认规格
                  （multiplier=1 / margin_ratio=1.0；旋钮 = future_config['default_multiplier'] /
                  ['default_margin_ratio']），实现"指数零声明即合约口径"
        均未命中抛 ValueError（未注册拒单）。
        """
        spec = self._contracts.get(symbol)
        if spec is not None:
            return spec
        fc = self.future_config or {}
        cfg = fc.get('contracts', {}).get(symbol)
        if cfg:
            spec = ContractSpec(symbol=symbol, **cfg)
            self._contracts[symbol] = spec
            return spec
        if self._is_future(symbol) and (fc.get('default_multiplier') is not None
                                        or fc.get('default_margin_ratio') is not None):
            spec = ContractSpec(
                symbol=symbol,
                multiplier=fc.get('default_multiplier') or 1,
                margin_ratio=fc.get('default_margin_ratio', 0.10),
                margin_ratio_near=fc.get('default_margin_ratio_near'),
                price_tick=fc.get('default_price_tick', 1.0),
                exchange=fc.get('default_exchange', ''),
            )
            self._contracts[symbol] = spec
            return spec
        # [新增] 2026-09-18 账户类型分流：futures 型下指数默认合约规格（零声明即可用）
        #   比例旋钮 = future_config['default_margin_ratio']（默认 1.0 = 1:1 全额，与做空探索口径一致）
        if self.account_type == ACCOUNT_FUTURES and self._is_index(symbol):
            ratio = fc.get('default_margin_ratio')
            spec = shortable_spec(symbol,
                                  fc.get('default_multiplier') or 1,
                                  1.0 if ratio is None else ratio)
            self._contracts[symbol] = spec
            return spec
        raise ValueError(f"合约 {symbol} 未注册规格且无 future_config 默认值，"
                         f"请调用 register_contract() 或配置 future_config")

    def _remaining_days(self, symbol: str) -> Optional[int]:
        """距最后交易日剩余自然日（未配置 delisted_date 返回 None → 恒用基准保证金率）"""
        spec = self._contracts.get(symbol)
        if spec is None or not spec.delisted_date:
            return None
        try:
            last = datetime.strptime(spec.delisted_date, '%Y-%m-%d').date()
            return (last - context.now.date()).days
        except (ValueError, TypeError):
            return None

    def _calc_margin(self, symbol: str, price: float, volume: int) -> float:
        """计算开仓所需保证金 = 价格 × 乘数 × 保证金率 × 手数（保证金率按到期日分级）"""
        spec = self._get_contract(symbol)
        ratio = spec.effective_margin_ratio(self._remaining_days(symbol))
        return round(price * spec.multiplier * ratio * volume, 2)

    def _get_used_bail(self) -> float:
        """计算当前所有合约持仓的已用保证金（对齐 Cash.used_bail，动态遍历）"""
        total = 0.0
        for (symbol, _side), pos in self.positions.items():
            if not self._has_contract(symbol):
                continue
            # [重构] 2026-08-04 方案A：走三级解析，不依赖缓存顺序
            try:
                spec = self._get_contract(symbol)
            except ValueError:
                continue
            try:
                price = self._get_price(symbol)
            except (ValueError, KeyError):
                continue
            if price <= 0:
                continue
            total += pos.used_bail(price, spec.multiplier,
                                   spec.effective_margin_ratio(self._remaining_days(symbol)))
        return round(total, 2)

    def _get_available_cash(self) -> float:
        """可用资金（**实时口径**）= 现金 - 已用保证金 - 冻结资金。

        [口径] 2026-09-17 全账户**唯一**的资金校验口径：股票买入 / 期货开仓验资 / order_percent 截断。
          - 股票占用已体现为 balance 减少（买入扣本金），期货占用体现为 used_bail 上升
            ⇒ 本公式对"纯股票 / 纯期货 / 混用"三种账户**同时成立**，无需按品种拆分口径
          - **不含浮盈**（CTP 口径：浮盈结算前不可用于开仓）；含浮盈的权益口径见 `nav`
            （= balance + 股票现价市值 + 期货浮盈）
          - 对比 get_account()['available']：此处**实时**（同一 bar 内连续成交即刻反映），
            后者来自**快照**（滞后 ≥1 bar，用于"当时可见信息"视图）—— 算可下单量必须用此处
          - getattr 兼容无 order_frozen 属性的 FastAccount
          - [新增] 2026-09-18 信用层（**台账非空**）时额外扣减**融券卖出所得冻结**
            （那是融券负债对应的现金，只能用于买券还券，不能买股票）；信用**开仓**的可用额度
            另见 `_calc_credit_margin()`（保证金可用余额口径，含折算率），两条口径不要混用
          - [无感化] 2026-09-18：判定基准 = **台账**（不再看注册表）——未注册标的的融券冻结同样扣减
        """
        frozen_proceeds = self._credit_frozen_proceeds()   # [无感化] 台账为空时自然为 0
        return round(self.balance - self._get_used_bail() - frozen_proceeds
                     - getattr(self, 'order_frozen', 0.0), 2)

    # ========================================================================
    # 两融信用层 [新增] 2026-09-18 —— 负债式账务（担保品 + 融资 + 融券）
    #   与期货层（保证金式）并存的第三条账务模型。
    #   [无感化+去资格化] 2026-09-18：按**调用**分流（credit_* 即声明），register_credit 降级为
    #   纯参数覆盖表（无准入注册、无资格开关）；契约约束：与合约账务互斥（_credit_engaged）。
    #
    #   权益恒等式（全账户唯一）：nav = balance + Σ nav_add − liability
    #     - 股票 Long（含融资买入的）: nav_add = +现价市值 —— 融资持仓与普通持仓同分支，
    #       差异全在负债台账（CreditLedger）；杠杆只体现为 liability
    #     - 期货:                     nav_add = +fpnl
    #     - 融券 Short:               nav_add = 0，liability = +现价市值
    #       （balance 已含冻结卖出所得，权益变动由负债端承担）
    #
    #   available 双模式口径（⚠ 同名不同义，必须区分）：
    #     - 普通模式：balance − used_bail − order_frozen（_get_available_cash）
    #     - 信用开仓额度：_calc_credit_margin()（保证金可用余额，必扣期货 used_bail）
    #
    #   强平：只记录 maintain_ratio 不触发（§十一 拍板 4）；低于 close_line 拒绝**新开**信用仓
    #
    #   下单路由：普通 order_* 在信用标的上 = **担保品买卖**（Long 侧，自有资金）；
    #   融资买入/融券卖出/还款还券必须用显式 credit_* 动作（对齐 gm"两融是独立函数集"的设计，
    #   见 §8.6）——融券持仓不接受普通 Sell（会报"持仓不足"，平仓走 credit_repay_* 系列）
    # ========================================================================

    def _now_date(self):
        """当前引擎日期（context 缺失时返回 None —— 离线/探针场景利息不计提，恒 0）"""
        d = getattr(context, 'now', None)
        return d.date() if d is not None else None

    def _credit_trade_fee(self, symbol: str, price: float, volume: int, is_sell: bool) -> float:
        """两融交易费用 = 佣金（max(成交额×费率, 最低佣金)）+ 印花税（仅卖出，保守口径）。

        与股票路径同一 fee_config 费源；融券卖出按卖出收印花税（与普通卖出一致）。
        """
        commission = max(
            round(price * volume * self.fee_config['commission_rate'], 2),
            self.fee_config['min_commission']
        )
        stamp_tax = round(price * volume * self.fee_config['stamp_tax_rate'], 2) if is_sell else 0.0
        return round(commission + stamp_tax, 2)

    # ── 注册与解析 ──

    def register_credit(self, symbol: str, *, fin_rate: float = None, sec_rate: float = None,
                        pledge_rate: float = None, fin_margin_ratio: float = None,
                        sec_margin_ratio: float = None) -> CreditSpec:
        """注册两融标的参数覆盖（**可选**：信用层无感，注册 = 纯参数覆盖表）。

        [无感化] 2026-09-18：调用 `credit_*` 本身即完整声明 —— **未注册标的直接可用**
        （费率/比例取账户级 `credit_config`）。本函数仅在需要时使用：
          - **覆盖**：如 `register_credit(sym, fin_rate=0.05)`（只改费率，未给的参数保持默认）
        [去资格化] 2026-09-18：**不做品种资格管理**（原 marginable/shortable 开关已删除）——
        回测框架不模拟券商的两融标的名单；想限制就在策略层不调用 `credit_*`。

        ⚠ 同一 symbol 禁止同时注册合约账务（future_config 合约口径 / register_contract，或已有
          信用台账）——融券（负债式）与保证金式做空是两套账务，混于同一标的会让 available 公式分裂。

        Returns:
            CreditSpec: 生效规格（含回落后的完整参数）
        """
        if self._has_contract(symbol):
            raise ValueError(
                f"标的 {symbol} 已注册合约账务（future_config / register_contract），"
                f"禁止再注册两融——融券（负债式）与保证金式做空不可混于同一标的")
        cfg = self.credit_config
        spec = CreditSpec(
            symbol=symbol,
            fin_rate=cfg['fin_rate'] if fin_rate is None else fin_rate,
            sec_rate=cfg['sec_rate'] if sec_rate is None else sec_rate,
            pledge_rate=cfg['pledge_rate'] if pledge_rate is None else pledge_rate,
            fin_margin_ratio=(cfg['fin_margin_ratio'] if fin_margin_ratio is None
                              else fin_margin_ratio),
            sec_margin_ratio=(cfg['sec_margin_ratio'] if sec_margin_ratio is None
                              else sec_margin_ratio),
        )
        self._credit_specs[symbol] = spec
        return spec

    def _has_credit(self, symbol: str) -> bool:
        return symbol in self._credit_specs

    def _resolve_credit_spec(self, symbol: str) -> CreditSpec:
        """取生效的两融规格（[无感化] 2026-09-18，注册表 = 覆盖表）。

        - 已 register_credit → 用户规格（费率/折算率/保证金比例覆盖）
        - 未注册 → **临时默认规格**（费率/比例取账户级 credit_config），
          不写入注册表 —— 调用 credit_* 本身即完整声明
        """
        spec = self._credit_specs.get(symbol)
        if spec is not None:
            return spec
        cfg = self.credit_config
        return CreditSpec(
            symbol=symbol,
            fin_rate=cfg['fin_rate'], sec_rate=cfg['sec_rate'],
            pledge_rate=cfg['default_pledge_rate'],
            fin_margin_ratio=cfg['fin_margin_ratio'],
            sec_margin_ratio=cfg['sec_margin_ratio'],
        )

    def _credit_engaged(self, symbol: str) -> bool:
        """该标的是否已进入两融账务（注册表 或 台账已有负债）—— 合约互斥判定用（[无感化]）

        ⚠ 台账判定用于拦截"先无感使用两融、再注册合约账务"的绕过路径（防账务分裂）。
        """
        return (self._has_credit(symbol)                     # 注册表成员（显式注册）
                or (symbol, PositionSide.Long) in self._credit_ledger
                or (symbol, PositionSide.Short) in self._credit_ledger)

    # ── 账务内核 ──

    def _position_nav_parts(self, symbol: str, pos: Position, price: float) -> Tuple[float, float, float]:
        """[账务内核] 单持仓对 (nav_add, liability, occupation) 的贡献 —— 四类资产口径**唯一来源**。

        [新增] 2026-09-18 两融信用层。take_snapshot / mark / get_account 全部改由本方法取数，
        消除四处重复的分支逻辑；nav_add **不取整**（调用方在累加后统一 round，保持历史逐位一致）。

        分支：
          期货（_has_contract）:      nav_add = +fpnl,           liability = 0,  occ = 保证金
          融券 Short（非合约的 Short；[无感化] 不依赖注册表）:  nav_add = 0,  liability = +现价市值,
                                      occ = 冻结卖出所得（balance 已含，扣减后不可动用）
          股票 Long（默认/信用）:      nav_add = +现价市值,        liability = 0,  occ = 0
                                      （融资买入的持仓同分支 —— 杠杆只体现在负债台账）
        """
        if self._has_contract(symbol):
            spec = self._get_contract(symbol)
            nav_add = pos.fpnl(price, spec.multiplier)
            occ = pos.used_bail(price, spec.multiplier,
                                spec.effective_margin_ratio(self._remaining_days(symbol)))
            return (nav_add, 0.0, occ)
        if pos.side == PositionSide.Short:
            # [无感化] 2026-09-18：合约空仓已在上面 return ⇒ 此处 Short 唯一来源 = 融券
            ledger = self._credit_ledger.get((symbol, PositionSide.Short))
            frozen = ledger.principal if ledger is not None else 0.0
            return (0.0, pos.volume * price, frozen)
        return (pos.volume * price, 0.0, 0.0)

    def _credit_frozen_proceeds(self) -> float:
        """融券卖出所得冻结总额（占用：只能用于买券还券，不可用于新开仓/担保品买入）"""
        return round(sum(l.principal for (sym, side), l in self._credit_ledger.items()
                         if side == PositionSide.Short), 2)

    def _credit_interest_total(self) -> float:
        return round(sum(l.interest for l in self._credit_ledger.values()), 2)

    def _accrue_interest(self, now_date=None) -> float:
        """懒计提两融利息（融资+融券）：principal × rate × 自然日 / 360。

        在开仓/还款/还券/快照/查询等"负债可能被读取"的时机调用 —— principal 变更点即
        计提断点，保证利息精确。无引擎日期（context.now 缺失）时跳过（利息恒 0）。

        Returns:
            float: 计提后的累计利息总额
        """
        if now_date is None:
            now_date = self._now_date()
        if now_date is None:
            return self._credit_interest_total()
        if isinstance(now_date, datetime):
            now_date = now_date.date()      # [防御] 调用方可能传 datetime（快照 created_at）
        for ledger in self._credit_ledger.values():
            if ledger.last_accrual is None:
                base = ledger.open_date or now_date
                ledger.last_accrual = base.date() if isinstance(base, datetime) else base
            days = (now_date - ledger.last_accrual).days
            if days <= 0:
                continue
            ledger.interest = round(
                ledger.interest + ledger.principal * ledger.rate * days / 360, 2)
            ledger.last_accrual = now_date
        return self._credit_interest_total()

    def _credit_debt(self, now_date=None) -> Tuple[float, float]:
        """融资负债（本金+利息）与融券利息。融券证券负债 = 现价市值（在持仓分支）。

        Returns:
            Tuple[float, float]: (融资负债, 融券利息)
        """
        self._accrue_interest(now_date)
        fin_debt = 0.0
        sec_interest = 0.0
        for (sym, side), l in self._credit_ledger.items():
            if side == PositionSide.Long:
                fin_debt += l.principal + l.interest
            else:
                sec_interest += l.interest
        return round(fin_debt, 2), round(sec_interest, 2)

    def _credit_liability(self, now_date=None) -> float:
        """总负债 = Σ融资本金(含利息) + Σ融券现价市值 + Σ融券利息（对齐 gm credit_get_cash.liability）"""
        self._accrue_interest(now_date)
        fin_debt, sec_interest = self._credit_debt(now_date)
        sec_mv = 0.0
        for (sym, side), pos in self.positions.items():
            if side != PositionSide.Short or self._has_contract(sym):
                continue   # [无感化] 排除合约空仓；非合约 Short 即为融券
            try:
                price = self._get_price(sym)
            except (ValueError, KeyError):
                continue
            if price > 0:
                sec_mv += pos.volume * price
        return round(fin_debt + sec_mv + sec_interest, 2)

    def _calc_credit_margin(self, now_date=None) -> float:
        """保证金可用余额（信用模式的开仓额度口径，对齐 gm credit_get_cash.marginavl）。

        marginavl = (balance − 融券冻结所得)                    ← 冻结资金不可用
                    + Σ(股票现价市值 × 折算率)                  ← 担保品（未注册股票用 default_pledge_rate）
                    − Σ(融资本金 × 融资保证金比例)
                    − Σ(融券现价市值 × 融券保证金比例)
                    − 期货 used_bail                            ← ⚠ 单账户资金池只有一笔（拍板 5B）
                    − 累计利息
        """
        self._accrue_interest(now_date)
        marginavl = self.balance - self._credit_frozen_proceeds()
        fin_occ = 0.0
        interest_total = 0.0
        for (sym, side), pos in self.positions.items():
            if self._has_contract(sym):
                continue                       # 期货占用在末尾用 _get_used_bail 统一扣
            try:
                price = self._get_price(sym)
            except (ValueError, KeyError):
                continue
            if price <= 0:
                continue
            spec = self._credit_specs.get(sym)
            if side == PositionSide.Long:
                pledge = spec.pledge_rate if spec else self.credit_config['default_pledge_rate']
                marginavl += pos.volume * price * pledge
            else:
                r = spec.sec_margin_ratio if spec else self.credit_config['sec_margin_ratio']
                marginavl -= pos.volume * price * r
        for (sym, side), l in self._credit_ledger.items():
            interest_total += l.interest
            if side == PositionSide.Long:
                spec = self._credit_specs.get(sym)
                r = spec.fin_margin_ratio if spec else self.credit_config['fin_margin_ratio']
                fin_occ += l.principal * r
        marginavl = marginavl - fin_occ - interest_total - self._get_used_bail()
        return round(marginavl, 2)

    def _maintain_ratio(self, now_date=None) -> float:
        """维持担保比例 = 资产 / 负债 = (nav + liability) / liability（无负债时返回 0）。

        资产 = balance + Σnav_add（融券 nav_add=0，其负债已计入 liability）；
        含期货浮盈（单账户资金池，期货权益也是资产）。
        """
        self._accrue_interest(now_date)
        assets = self.balance
        liability = 0.0
        for (sym, side), pos in self.positions.items():
            try:
                price = self._get_price(sym)
            except (ValueError, KeyError):
                continue
            if price <= 0:
                continue
            nav_add, pos_liab, _occ = self._position_nav_parts(sym, pos, price)
            assets += nav_add
            liability += pos_liab
        fin_debt, sec_interest = self._credit_debt(now_date)
        liability += fin_debt + sec_interest
        if liability <= 0:
            return 0.0
        return round(assets / liability, 4)

    def _settle_credit_interest(self, symbol: str, ledger: CreditLedger) -> float:
        """结清某笔融券利息（从 balance 扣；不足自动融资垫付 —— 拍板 7A）。返回结清金额。"""
        fee = ledger.interest
        if fee <= 0:
            return 0.0
        if fee > self.balance:
            fin_key = (symbol, PositionSide.Long)
            fin_ledger = self._credit_ledger.get(fin_key)
            if fin_ledger is None:
                spec = self._resolve_credit_spec(symbol)
                fin_ledger = CreditLedger(symbol=symbol, side=PositionSide.Long,
                                          principal=0.0, open_date=self._now_date(),
                                          rate=spec.fin_rate)
                self._credit_ledger[fin_key] = fin_ledger
            fin_ledger.principal = round(fin_ledger.principal + (fee - self.balance), 2)
            self.balance = 0.0
        else:
            self.balance = round(self.balance - fee, 2)
        ledger.interest = 0.0
        return fee

    def _validate_credit_open(self, symbol: str, need: float, now_date=None) -> bool:
        """信用开仓公共校验：维持担保比例 / 保证金可用余额。失败打印原因返回 False。

        [无感化] 2026-09-18：注册不再是准入条件（调用方已 `_resolve_credit_spec`）；
        合约互斥由调用方拦截。
        - liability > 0 且 maintain_ratio < close_line → 拒绝新开仓（不模拟强平，拍板 4）
        - maintain_ratio < warn_line → 打印警告（继续）
        - marginavl < need → 拒绝
        """
        cfg = self.credit_config
        self._accrue_interest(now_date)
        liability = self._credit_liability(now_date)
        if liability > 0:
            ratio = self._maintain_ratio(now_date)
            if ratio < cfg['close_line']:
                print(f"两融委托拒绝：{symbol} 维持担保比例 {ratio:.2%} 低于平仓线 "
                      f"{cfg['close_line']:.2%}，禁止新开信用仓")
                return False
            if ratio < cfg['warn_line']:
                print(f"⚠ 两融风险提示：{symbol} 维持担保比例 {ratio:.2%} 低于警戒线 "
                      f"{cfg['warn_line']:.2%}")
        marginavl = self._calc_credit_margin(now_date)
        if marginavl < need:
            print(f"两融委托拒绝：{symbol} 保证金可用余额 {marginavl:,.2f} 不足，"
                  f"需要 {need:,.2f}")
            return False
        return True

    def _resolve_credit_price(self, symbol: str, price: float = 0) -> float:
        price = price or self._get_price(symbol)
        if not price or price <= 0:
            raise ValueError(f"无法获取 {symbol} 有效价格（price={price}），"
                             f"请显式传价或确认品种已订阅")
        return float(price)

    def _credit_lot_volume(self, symbol: str, volume: int) -> int:
        """按交易单位向下取整（两融标的均为股票/ETF，股票路径同一套 lot_size）"""
        lot = self._get_lot_size(symbol)
        v = int(volume / lot) * lot
        return int(v)

    def _record_credit_trade(self, symbol: str, volume: int, side: int, position_side: int,
                             position_effect: int, price: float,
                             commission: float, note: str = ''):
        """信用成交记录 hook —— AccountManager 覆写写 TradeRecord；FastAccount 无流水（默认空实现）"""
        pass

    @staticmethod
    def _credit_receipt(symbol: str, action: str, volume: int, price: float,
                        commission: float, note: str = '') -> List[Dict]:
        """两融成交回执（对齐 order_* 返回形状：filled_volume/filled_vwap/filled_commission）"""
        return [{'symbol': symbol, 'action': action,
                 'filled_volume': volume, 'filled_vwap': price,
                 'filled_commission': commission, 'note': note}]

    # ── 两融交易动作（8 个，函数名对齐 gm credit_*）──

    def credit_buying_on_collateral(self, symbol: str, volume: int, price: float = 0,
                                    note: str = '') -> List[Dict]:
        """担保品买入 = 普通现金买入（自有资金，无负债）—— 转发 order_volume 股票路径。

        资金校验走 _get_available_cash()（信用模式下已扣融券冻结所得）。
        [规范] 2026-09-18：开平语义由函数名承担（买入=Open），内部显式传 position_effect。
        """
        return self.order_volume(symbol, volume, OrderSide.Buy,
                                 position_effect=PositionEffect.Open,
                                 price=price, note=note or '担保品买入')

    def credit_selling_on_collateral(self, symbol: str, volume: int, price: float = 0,
                                     note: str = '') -> List[Dict]:
        """担保品卖出 = 普通卖出（收全款，含印花税）—— 转发 order_volume 股票路径。

        [规范] 2026-09-18：内部显式传 position_effect=Close（卖出担保品=平多）。
        """
        return self.order_volume(symbol, volume, OrderSide.Sell,
                                 position_effect=PositionEffect.Close,
                                 price=price, note=note or '担保品卖出')

    def credit_buying_on_margin(self, symbol: str, volume: int, price: float = 0,
                                note: str = '') -> List[Dict]:
        """融资买入：借入现金买入证券，balance **不动**，负债 += 成交额+费用。

        校验：维持担保比例 · 保证金可用余额 ≥ (成交额+费用)×融资保证金比例（回测无品种资格检验）。
        """
        volume = self._credit_lot_volume(symbol, volume)
        if volume <= 0:
            print("两融委托拒绝：融资买入数量按交易单位取整后为 0")
            return []
        if self._has_contract(symbol):
            print(f"两融委托拒绝：{symbol} 已注册合约账务（保证金式做空），"
                  f"禁止用两融函数——两套账务不可混于同一标的")
            return []
        # [无感化+去资格化] 2026-09-18：未注册标的直接可用（规格回落账户级默认；无资格开关）
        spec = self._resolve_credit_spec(symbol)
        price = self._resolve_credit_price(symbol, price)
        now = self._now_date()
        fee = self._credit_trade_fee(symbol, price, volume, is_sell=False)
        principal_inc = round(volume * price + fee, 2)
        need = round(principal_inc * spec.fin_margin_ratio, 2)
        if not self._validate_credit_open(symbol, need, now):
            return []
        key = (symbol, PositionSide.Long)
        pos = self.positions.get(key)
        if pos is None:
            pos = Position(symbol=symbol, side=PositionSide.Long)
        pos.open(volume, price)
        self.positions[key] = pos
        ledger = self._credit_ledger.get(key)
        if ledger is None:
            ledger = CreditLedger(symbol=symbol, side=PositionSide.Long,
                                  principal=0.0, open_date=now, rate=spec.fin_rate)
            self._credit_ledger[key] = ledger
        ledger.principal = round(ledger.principal + principal_inc, 2)
        self._record_credit_trade(symbol, volume, OrderSide.Buy, PositionSide.Long,
                                  PositionEffect.Open, price, fee, note)
        return self._credit_receipt(symbol, 'credit_buying_on_margin',
                                    volume, price, fee, note)

    def credit_short_selling(self, symbol: str, volume: int, price: float = 0,
                             note: str = '') -> List[Dict]:
        """融券卖出：借券卖出做空。卖出所得**进 balance 并冻结**（只能用于买券还券），
        融券证券负债 = 现价市值（随行情浮动，权益变动由负债端承担）。

        校验：维持担保比例 · 保证金可用余额 ≥ 卖出金额×融券保证金比例（回测无品种资格检验）。
        印花税按卖出收取（保守口径，与普通卖出一致）。
        """
        volume = self._credit_lot_volume(symbol, volume)
        if volume <= 0:
            print("两融委托拒绝：融券卖出数量按交易单位取整后为 0")
            return []
        if self._has_contract(symbol):
            print(f"两融委托拒绝：{symbol} 已注册合约账务（保证金式做空），"
                  f"禁止用两融函数——两套账务不可混于同一标的")
            return []
        # [无感化+去资格化] 2026-09-18：未注册标的直接可用（规格回落账户级默认；无资格开关）
        spec = self._resolve_credit_spec(symbol)
        price = self._resolve_credit_price(symbol, price)
        now = self._now_date()
        fee = self._credit_trade_fee(symbol, price, volume, is_sell=True)
        proceeds = round(volume * price, 2)
        net_proceeds = round(proceeds - fee, 2)
        need = round(proceeds * spec.sec_margin_ratio, 2)
        if not self._validate_credit_open(symbol, need, now):
            return []
        key = (symbol, PositionSide.Short)
        pos = self.positions.get(key)
        if pos is None:
            pos = Position(symbol=symbol, side=PositionSide.Short)
        pos.open(volume, price)
        self.positions[key] = pos
        ledger = self._credit_ledger.get(key)
        if ledger is None:
            ledger = CreditLedger(symbol=symbol, side=PositionSide.Short,
                                  principal=0.0, open_date=now, rate=spec.sec_rate)
            self._credit_ledger[key] = ledger
        ledger.principal = round(ledger.principal + net_proceeds, 2)
        self.balance = round(self.balance + net_proceeds, 2)   # 卖出所得进 balance 并冻结（拍板 6A）
        self._record_credit_trade(symbol, volume, OrderSide.Sell, PositionSide.Short,
                                  PositionEffect.Open, price, fee, note)
        return self._credit_receipt(symbol, 'credit_short_selling',
                                    volume, price, fee, note)

    def credit_repay_cash_directly(self, symbol: str, amount: float,
                                   note: str = '') -> Dict:
        """直接还款（现金）：先还利息、后还本金。资金来自自有现金（balance）。

        Returns:
            Dict: {'symbol','repaid','interest_paid','principal_paid'}；无融资负债或资金不足返回空还款
        """
        key = (symbol, PositionSide.Long)
        ledger = self._credit_ledger.get(key)
        if ledger is None or (ledger.principal <= 0 and ledger.interest <= 0):
            print(f"还款失败：{symbol} 无融资负债")
            return {'symbol': symbol, 'repaid': 0.0, 'interest_paid': 0.0, 'principal_paid': 0.0}
        now = self._now_date()
        self._accrue_interest(now)
        amount = round(min(amount, ledger.interest + ledger.principal), 2)
        if amount <= 0:
            return {'symbol': symbol, 'repaid': 0.0, 'interest_paid': 0.0, 'principal_paid': 0.0}
        if self.balance < amount:
            print(f"还款失败：{symbol} 自有资金不足。需 {amount:,.2f}，"
                  f"可用 {self.balance:,.2f}（可改用 credit_repay_cash_by_selling_share 卖券还款）")
            return {'symbol': symbol, 'repaid': 0.0, 'interest_paid': 0.0, 'principal_paid': 0.0}
        interest_paid = round(min(amount, ledger.interest), 2)
        principal_paid = round(amount - interest_paid, 2)
        ledger.interest = round(ledger.interest - interest_paid, 2)
        ledger.principal = round(ledger.principal - principal_paid, 2)
        self.balance = round(self.balance - amount, 2)
        if ledger.principal <= 0 and ledger.interest <= 0:
            self._credit_ledger.pop(key, None)
        return {'symbol': symbol, 'repaid': amount,
                'interest_paid': interest_paid, 'principal_paid': principal_paid}

    def credit_repay_share_directly(self, symbol: str, volume: int, note: str = '') -> List[Dict]:
        """直接还券：用账户内持有的同一标的证券（担保品）归还融券负债，**不动现金**。

        冻结的卖出所得按归还比例解除冻结（解冻后成为可用资金）。
        """
        short_key = (symbol, PositionSide.Short)
        short_pos = self.positions.get(short_key)
        if short_pos is None or short_pos.volume < volume:
            cur = short_pos.volume if short_pos else 0
            print(f"还券失败：{symbol} 融券持仓不足。需还 {volume}，当前融券 {cur}")
            return []
        long_key = (symbol, PositionSide.Long)
        long_pos = self.positions.get(long_key)
        if long_pos is None or long_pos.volume < volume:
            cur = long_pos.volume if long_pos else 0
            print(f"还券失败：{symbol} 担保品持仓不足。需划转 {volume}，当前持有 {cur}")
            return []
        now = self._now_date()
        self._accrue_interest(now)
        release_ratio = volume / short_pos.volume
        ledger = self._credit_ledger.get(short_key)
        if ledger is not None:
            ledger.principal = round(ledger.principal * (1 - release_ratio), 2)
        long_pos.close(volume)
        if long_pos.is_empty():
            self.positions.pop(long_key, None)
        short_pos.close(volume)
        if short_pos.is_empty():
            self.positions.pop(short_key, None)
            # 全部还清 → 结清融券利息（拍板 7A：不足自动融资垫付）
            if ledger is not None:
                self._settle_credit_interest(symbol, ledger)
                if ledger.principal <= 0 and ledger.interest <= 0:
                    self._credit_ledger.pop(short_key, None)
        self._record_credit_trade(symbol, volume, OrderSide.Buy, PositionSide.Short,
                                  PositionEffect.Close,
                                  short_pos.vwap if short_pos else 0.0, 0.0, note)
        return self._credit_receipt(symbol, 'credit_repay_share_directly',
                                    volume, 0.0, 0.0, note)

    def credit_repay_share_by_buying_share(self, symbol: str, volume: int, price: float = 0,
                                           note: str = '') -> List[Dict]:
        """买券还券（最常见）：买入证券归还融券负债。

        资金顺序：优先用**冻结的卖出所得**，不足部分用自有现金，再不足**自动融资垫付**
        （透支转融资负债，拍板 7A —— 还券是义务，不能拒绝）。
        """
        short_key = (symbol, PositionSide.Short)
        short_pos = self.positions.get(short_key)
        if short_pos is None or short_pos.volume < volume:
            cur = short_pos.volume if short_pos else 0
            print(f"还券失败：{symbol} 融券持仓不足。需还 {volume}，当前融券 {cur}")
            return []
        price = self._resolve_credit_price(symbol, price)
        now = self._now_date()
        self._accrue_interest(now)
        fee = self._credit_trade_fee(symbol, price, volume, is_sell=False)
        cost = round(volume * price + fee, 2)
        # [拍板 7A] 买券还券是义务：自有资金不足时自动融资垫付（透支转融资负债）
        if cost > self.balance:
            shortfall = round(cost - self.balance, 2)
            fin_key = (symbol, PositionSide.Long)
            fin_ledger = self._credit_ledger.get(fin_key)
            if fin_ledger is None:
                spec = self._resolve_credit_spec(symbol)
                fin_ledger = CreditLedger(symbol=symbol, side=PositionSide.Long,
                                          principal=0.0, open_date=now, rate=spec.fin_rate)
                self._credit_ledger[fin_key] = fin_ledger
            fin_ledger.principal = round(fin_ledger.principal + shortfall, 2)
            self.balance = round(self.balance + shortfall, 2)
            print(f"⚠ {symbol} 买券还券自有资金不足 {shortfall:,.2f}，已自动融资垫付"
                  f"（计入该标的融资负债）")
        # 冻结的卖出所得在 balance 内（拍板 6A）：买入消耗 balance 全额，冻结标记按消耗额等额解除
        ledger = self._credit_ledger.get(short_key)
        frozen = ledger.principal if ledger is not None else 0.0
        from_frozen = round(min(cost, frozen), 2)
        self.balance = round(self.balance - cost, 2)
        if ledger is not None:
            ledger.principal = round(ledger.principal - from_frozen, 2)
        short_pos.close(volume)
        full_closed = short_pos.is_empty()
        if full_closed:
            self.positions.pop(short_key, None)
        # 全部还清 → 结清该笔融券利息（从 balance 扣，不足自动垫付转融资）
        if full_closed and ledger is not None:
            self._settle_credit_interest(symbol, ledger)
            if ledger.principal <= 0 and ledger.interest <= 0:
                self._credit_ledger.pop(short_key, None)
        self._record_credit_trade(symbol, volume, OrderSide.Buy, PositionSide.Short,
                                  PositionEffect.Close, price, fee, note)
        return self._credit_receipt(symbol, 'credit_repay_share_by_buying_share',
                                    volume, price, fee, note)

    def credit_repay_cash_by_selling_share(self, symbol: str, volume: int, price: float = 0,
                                           note: str = '') -> List[Dict]:
        """卖券还款：卖出担保品/融资持仓，卖出净额直接归还融资负债（先息后本），
        超出负债部分留存 balance。"""
        long_key = (symbol, PositionSide.Long)
        pos = self.positions.get(long_key)
        if pos is None or pos.volume < volume:
            cur = pos.volume if pos else 0
            print(f"卖券还款失败：{symbol} 持仓不足。需卖 {volume}，当前持有 {cur}")
            return []
        price = self._resolve_credit_price(symbol, price)
        now = self._now_date()
        self._accrue_interest(now)
        fee = self._credit_trade_fee(symbol, price, volume, is_sell=True)
        net = round(volume * price - fee, 2)
        self.balance = round(self.balance + net, 2)
        ledger = self._credit_ledger.get(long_key)
        repaid = {'symbol': symbol, 'repaid': 0.0, 'interest_paid': 0.0, 'principal_paid': 0.0}
        if ledger is not None and (ledger.principal > 0 or ledger.interest > 0):
            amount = round(min(net, ledger.interest + ledger.principal), 2)
            # [修复] 2026-09-18 卖券净额先入 balance、还款额再划出 —— 还款部分不落账面
            self.balance = round(self.balance - amount, 2)
            repaid['repaid'] = amount
            repaid['interest_paid'] = round(min(amount, ledger.interest), 2)
            repaid['principal_paid'] = round(amount - repaid['interest_paid'], 2)
            ledger.interest = round(ledger.interest - repaid['interest_paid'], 2)
            ledger.principal = round(ledger.principal - repaid['principal_paid'], 2)
            if ledger.principal <= 0 and ledger.interest <= 0:
                self._credit_ledger.pop(long_key, None)
        pos.close(volume)
        if pos.is_empty():
            self.positions.pop(long_key, None)
        self._record_credit_trade(symbol, volume, OrderSide.Sell, PositionSide.Long,
                                  PositionEffect.Close, price, fee, note)
        return self._credit_receipt(symbol, 'credit_repay_cash_by_selling_share',
                                    volume, price, fee, note)

    # ── 两融查询（3 个，函数名对齐 gm credit_*）──

    def credit_get_cash(self, query_time=None) -> Dict:
        """信用账户资金概览（字段对齐 gm credit_get_cash，按回测需要裁剪）。

        Returns:
            Dict: asset(总资产) / liability(总负债) / marginavl(保证金可用余额) /
                  fundbal(账面资金) / ftotaldebts(融资负债含息) / dtotaldebts(融券负债含息) /
                  marginrates(融资利率, 融券利率) / maintain_ratio / interest_accrued
        """
        now_date = None
        if query_time is not None:
            now_date = query_time.date() if isinstance(query_time, datetime) else query_time
        self._accrue_interest(now_date)
        fin_debt, sec_interest = self._credit_debt(now_date)
        asset = self.balance
        sec_mv = 0.0
        for (sym, side), pos in self.positions.items():
            try:
                price = self._get_price(sym)
            except (ValueError, KeyError):
                continue
            if price <= 0:
                continue
            # [修复] 2026-09-18 期货浮盈计入资产 —— 使本方法 nav 与 get_account()/take_snapshot()
            #   在混用账户（信用+期货）下同值，杜绝同名 nav 两个口径
            if self._has_contract(sym):
                spec = self._get_contract(sym)
                asset += pos.fpnl(price, spec.multiplier)
                continue
            if side == PositionSide.Long:
                asset += pos.volume * price
            else:
                sec_mv += pos.volume * price
        liability = round(fin_debt + sec_mv + sec_interest, 2)
        nav = round(asset - liability, 2)
        ratio = round((nav + liability) / liability, 4) if liability > 0 else 0.0
        cfg = self.credit_config
        return {'asset': round(asset, 2), 'liability': liability,
                'marginavl': self._calc_credit_margin(now_date),
                'fundbal': round(self.balance, 2),
                'ftotaldebts': fin_debt,
                'dtotaldebts': round(sec_mv + sec_interest, 2),
                'marginrates': (cfg['fin_rate'], cfg['sec_rate']),
                'maintain_ratio': ratio,
                'interest_accrued': self._credit_interest_total(),
                'nav': nav}

    def credit_get_contracts(self) -> List[Dict]:
        """逐笔负债合约（融资+融券台账），对齐 gm credit_get_contracts。"""
        self._accrue_interest(self._now_date())
        out = []
        for (sym, side), l in self._credit_ledger.items():
            out.append({'symbol': sym,
                        'side': '融资' if side == PositionSide.Long else '融券',
                        'principal': round(l.principal, 2),
                        'interest': round(l.interest, 2),
                        'debt': round(l.principal + l.interest, 2),
                        'open_date': str(l.open_date) if l.open_date else '',
                        'rate': l.rate})
        return out

    def credit_get_borrowable_instruments(self) -> List[Dict]:
        """已显式配置的标的参数清单（名称对齐 gm；回测**无资格概念**——所有标的均可两融）。

        [去资格化] 2026-09-18：不再输出 marginable/shortable；仅列 `register_credit`
        显式注册的标的（未注册标的即用即走，不入此表）。
        """
        return [{'symbol': s.symbol,
                 'fin_rate': s.fin_rate, 'sec_rate': s.sec_rate, 'pledge_rate': s.pledge_rate,
                 'fin_margin_ratio': s.fin_margin_ratio,
                 'sec_margin_ratio': s.sec_margin_ratio}
                for s in self._credit_specs.values()]

    def _calc_future_commission(self, symbol: str, price: float, volume: int,
                                position_effect: int) -> float:
        """计算期货手续费。

        支持两种计费模式（fee_config['per_symbol'][symbol]）：
            per_lot    按手收费：每手固定金额（期货最常见）
            per_value  按成交额收费：合约价值 × 费率
        未配置合约费率时回退到股票默认佣金逻辑。
        """
        ps = self.fee_config.get('per_symbol', {}).get(symbol)
        if ps is None:
            # 无合约级配置 → 走默认（按成交金额，兼容旧配置）
            return max(
                round(price * volume * self.fee_config['commission_rate'], 2),
                self.fee_config['min_commission']
            )

        mode = ps.get('commission_mode', 'per_value')
        is_open = position_effect == PositionEffect.Open

        if mode == 'per_lot':
            if is_open:
                rate = ps.get('open_commission_per_lot') or ps.get('commission_per_lot', 3.0)
            elif position_effect == PositionEffect.CloseToday:
                rate = ps.get('close_today_per_lot') or ps.get('close_commission_per_lot') \
                       or ps.get('commission_per_lot', 3.0)
            else:
                rate = ps.get('close_commission_per_lot') or ps.get('commission_per_lot', 3.0)
            return round(rate * volume, 2)

        # per_value 按成交额
        spec = self._get_contract(symbol)
        contract_value = price * spec.multiplier * volume
        if is_open:
            rate = ps.get('open_commission_rate', ps.get('commission_rate', 0.0001))
        elif position_effect == PositionEffect.CloseToday:
            rate = ps.get('close_today_rate') or ps.get('close_commission_rate', 0.0001)
        else:
            rate = ps.get('close_commission_rate', ps.get('commission_rate', 0.0001))
        return max(round(contract_value * rate, 2), ps.get('min_commission', 0))

    # 期货下单合法性矩阵： (side, position_effect) → (操作语义, 需持仓条件, order_business, pos_side)
    #   order_business 对齐掘金 gm OrderBusiness_FUTURE_* (10-17)：
    #   10=FUTURE_BUY_OPEN, 11=FUTURE_SELL_CLOSE, 12=FUTURE_SELL_CLOSE_TODAY,
    #   13=FUTURE_SELL_CLOSE_YESTERDAY, 14=FUTURE_SELL_OPEN, 15=FUTURE_BUY_CLOSE,
    #   16=FUTURE_BUY_CLOSE_TODAY, 17=FUTURE_BUY_CLOSE_YESTERDAY
    #   pos_side = 目标持仓方向（对齐掘金 Position.side 维度）
    FUTURE_ORDER_MATRIX = {
        (OrderSide.Buy,  PositionEffect.Open):           ("开多", None, 10, PositionSide.Long),
        (OrderSide.Sell, PositionEffect.Close):          ("平多", 'total', 11, PositionSide.Long),
        (OrderSide.Sell, PositionEffect.CloseToday):     ("平今多", 'today', 12, PositionSide.Long),
        (OrderSide.Sell, PositionEffect.CloseYesterday): ("平昨多", 'yesterday', 13, PositionSide.Long),
        (OrderSide.Sell, PositionEffect.Open):           ("开空", None, 14, PositionSide.Short),
        (OrderSide.Buy,  PositionEffect.Close):          ("平空", 'total', 15, PositionSide.Short),
        (OrderSide.Buy,  PositionEffect.CloseToday):     ("平今空", 'today', 16, PositionSide.Short),
        (OrderSide.Buy,  PositionEffect.CloseYesterday): ("平昨空", 'yesterday', 17, PositionSide.Short),
    }

    def _validate_future_order(self, symbol: str, volume: int, side: int,
                               position_effect: int) -> Optional[str]:
        """校验期货下单合法性，返回 None 表示通过，否则返回错误描述。

        校验项：
          1. (side, position_effect) 是否为合法组合（含做空）
          2. 合约是否已注册规格
          3. 平仓时对应方向持仓是否充足
        """
        key = (side, position_effect)
        rule = self.FUTURE_ORDER_MATRIX.get(key)
        if rule is None:
            return f"无效的期货下单组合: side={side}, position_effect={position_effect}"

        semantic, required, _, pos_side = rule

        # [重构] 2026-08-04 方案A：走三级解析（注册 > 品种配置 > future_config 默认值），
        #   统一默认构造后缓存进 _contracts，此处不再直接读 _contracts
        try:
            self._get_contract(symbol)
        except ValueError:
            return f"合约 {symbol} 未注册规格且无 future_config 默认值，请 register_contract() 或配置 future_config"

        if required is None:  # 开仓无需检查持仓
            return None

        pos = self.positions.get((symbol, pos_side))
        if pos is None:
            return f"平仓失败: {symbol} 无{'多' if pos_side == PositionSide.Long else '空'}头持仓 ({semantic})"

        if required == 'total':
            total = pos.volume
        elif required == 'today':
            total = pos.volume_today
        elif required == 'yesterday':
            total = pos.volume - pos.volume_today
        else:
            total = 0

        if total < volume:
            return f"平仓不足: 需要 {volume} 手, 可平 {total} 手 ({semantic})"

        return None

    def _order_percent_future(self, symbol: str, percent: float, side: int,
                              position_effect: int,
                              price: float, note: str) -> List[Dict]:
        """order_percent 的期货路径：基于账户净值 × percent 计算手数。

        对齐掘金 GM 官网手册：order_percent 按"总资产"指定比例委托，
        手数 = nav×percent / (价格×乘数×保证金率)。
        """
        nav = self.get_account()['nav']
        order_amount = nav * abs(percent)
        price = price or self._get_price(symbol)
        if price <= 0:
            raise ValueError(f"Invalid price {price} for {symbol}")
        spec = self._get_contract(symbol)
        ratio = spec.effective_margin_ratio(self._remaining_days(symbol))
        margin_per_lot = price * spec.multiplier * ratio
        volume = int(order_amount / margin_per_lot)
        if volume == 0:
            raise ValueError("Calculated order volume is zero")
        return self.order_volume(symbol, volume, side, position_effect=position_effect,
                                 price=price, note=note)

    def _process_future_order(self, symbol: str, volume: int, side: int,
                              position_effect: int,
                              price: float, note: str = '') -> int:
        """执行期货订单（核心新方法）。

        流程：
          开仓：计算保证金 → 验资 → 扣手续费 → 更新双向持仓
          平仓：结算盈亏(以持仓均价) → 扣手续费 → 更新双向持仓
        保证金不进出 balance（见类注释账务模型），used_bail 由持仓动态计算。
        成交记录通过 _record_future_trade hook 差异化解耦：
          AccountManager → TradeRecord；FastAccount → 空。
        """
        spec = self._get_contract(symbol)

        commission = self._calc_future_commission(symbol, price, volume, position_effect)

        if position_effect == PositionEffect.Open:
            # ── 开仓 ──
            margin_required = self._calc_margin(symbol, price, volume)
            available = self._get_available_cash()
            if available < margin_required + commission:
                print(f"期货开仓失败: 需要保证金 {margin_required:.0f} + 手续费 {commission:.2f}, "
                      f"可用资金 {available:.2f}")
                return 0
            self.balance = round(self.balance - commission, 2)
            self._update_future_position(symbol, volume, price, side, position_effect)
        else:
            # ── 平仓（按 matrix 推导目标持仓方向 pos_side）──
            _, _, _, pos_side = self.FUTURE_ORDER_MATRIX[(side, position_effect)]
            pos = self.positions.get((symbol, pos_side))
            if pos is None:
                print(f"期货平仓失败: {symbol} 无持仓")
                return 0
            if pos_side == PositionSide.Long:
                # 平多：盈亏 = (现价 - vwap) × 乘数 × 手数
                pnl = (price - pos.vwap) * spec.multiplier * volume
            else:
                # 平空：盈亏 = (vwap - 现价) × 乘数 × 手数
                pnl = (pos.vwap - price) * spec.multiplier * volume
            self.balance = round(self.balance + pnl - commission, 2)
            self._update_future_position(symbol, volume, price, side, position_effect)

        # ── 成交记录 hook ──
        _, _, _, pos_side = self.FUTURE_ORDER_MATRIX[(side, position_effect)]
        self._record_future_trade(
            symbol=symbol, volume=volume, side=side, position_side=pos_side,
            position_effect=position_effect,
            price=price, commission=commission, multiplier=spec.multiplier,
            margin_ratio=spec.effective_margin_ratio(self._remaining_days(symbol)),
            note=note,
        )
        return volume

    def _record_future_trade(self, **kwargs):
        """成交记录 hook 默认空实现；AccountManager 覆写为 TradeRecord。"""
        pass

    def _order_receipt(self, symbol: str, volume: int, side: int, position_effect: int,
                       price: float, note: str = '') -> List[Dict]:
        """构造 gm 风格委托回报 List[Dict]（[重构] 2026-08-04 对齐 gm 下单返回）。

        统一由 TradeRecord.to_dict() 序列化（dataclass 单一字段源，不手写 key）：
        - AccountManager：复用 trade_records[-1]（完整成交记录，含手续费/成交额）
        - FastAccount：临时构造 TradeRecord 复用 to_dict()（不落库，保持零 TradeRecord 设计；
          乘数/保证金率/手续费按合约实际值，非写死）
        - `order_type` 恒为默认 `Limit`（[规范] 2026-09-18：ft2 下单不设该参数，回测无
          委托类型语义；字段保留以维持 gm Order 回报形状）
        """
        records = getattr(self, 'trade_records', None)
        if records:
            return [records[-1].to_dict()]
        # FastAccount：临时构造 TradeRecord（不 append，保持轻量设计）
        pos_side = PositionSide.Long
        multiplier = 1
        commission = 0.0
        margin_ratio = 1.0
        if self._has_contract(symbol):
            spec = self._get_contract(symbol)
            pos_side = self.FUTURE_ORDER_MATRIX[(side, position_effect)][3]
            multiplier = spec.multiplier
            margin_ratio = spec.effective_margin_ratio(self._remaining_days(symbol))
            commission = self._calc_future_commission(symbol, price, volume, position_effect)
        trade = TradeRecord(
            created_at=getattr(context, 'now', None) or datetime.now(),
            symbol=symbol, price=price, volume=volume, side=side,
            position_effect=position_effect, position_side=pos_side,
            filled_commission=commission,
            order_id='', filled_volume=volume,
            filled_amount=round(price * multiplier * volume, 2),
            multiplier=multiplier, margin_ratio=margin_ratio, note=note,
        )
        return [trade.to_dict()]

    def _update_future_position(self, symbol: str, volume: int, price: float,
                                side: int, position_effect: int):
        """更新期货持仓（统一 (symbol, side) 表，操作单方向 Position）。

        从 FUTURE_ORDER_MATRIX 取目标持仓方向 pos_side，
        8 种组合折叠为 Position.open/close 方法调用：
        Close(默认平仓) 按 FIFO 先平今仓（对齐掘金"期货默认平今"）；
        CloseToday / CloseYesterday 通过 today_volume 参数区分。
        """
        _, _, _, pos_side = self.FUTURE_ORDER_MATRIX[(side, position_effect)]
        pos = self.positions.get((symbol, pos_side))
        if pos is None:
            pos = Position(symbol=symbol, side=pos_side)

        if position_effect == PositionEffect.Open:
            pos.open(volume, price)                      # 开仓加权 vwap
        elif position_effect == PositionEffect.Close:
            pos.close(volume)                            # 平仓(FIFO先平今)
        elif position_effect == PositionEffect.CloseToday:
            pos.close(volume, today_volume=volume)       # 平今
        elif position_effect == PositionEffect.CloseYesterday:
            pos.close(volume, today_volume=0)            # 平昨

        # 清理零持仓
        if pos.is_empty():
            self.positions.pop((symbol, pos_side), None)
        else:
            self.positions[(symbol, pos_side)] = pos

    # ── 目标持仓系列（对齐掘金 GM order_target_*，用 position_side 而非 side）──

    def order_target_volume(self, symbol: str, volume: int, position_side: int,
                            *, price: float = 0, note: str = '') -> List[Dict]:
        """调仓到目标持仓量（对齐掘金 GM order_target_volume）。

        对齐掘金：目标持仓函数用 position_side(Long/Short) 而非 side(Buy/Sell)，
        不需要传 position_effect，系统根据目标与当前持仓量自动判断开仓/平仓。
        [规范] 2026-09-18：前 3 位位置参数；price/note 关键字传参；不提供 order_type
        （回测无委托类型语义、零消费）。

        Args:
            symbol: 合约代码
            volume: 期望的最终持仓手数（≥0）
            position_side: 持仓方向，PositionSide.Long=多仓 / PositionSide.Short=空仓
            price: 委托价格；0（默认）= 未指定，以当 bar 价成交
        """
        if not self._has_contract(symbol):
            raise ValueError(f"order_target_volume 仅支持期货合约或已注册品种（{symbol} 未注册）")
        if volume < 0:
            raise ValueError("目标持仓量不能为负")
        if position_side not in (PositionSide.Long, PositionSide.Short):
            raise ValueError(f"position_side 必须为 PositionSide.Long/Short, got {position_side}")

        long_pos = self.positions.get((symbol, PositionSide.Long))
        short_pos = self.positions.get((symbol, PositionSide.Short))
        long_vol = long_pos.volume if long_pos else 0
        short_vol = short_pos.volume if short_pos else 0

        receipts = []
        if position_side == PositionSide.Long:
            # 目标多头：先平空（避免锁仓）再调整多头
            if short_vol > 0:
                receipts += self.order_volume(symbol, short_vol, OrderSide.Buy,
                                              position_effect=PositionEffect.Close,
                                              price=price, note=note + ' (平空)')
            delta = volume - long_vol
            if delta > 0:
                receipts += self.order_volume(symbol, delta, OrderSide.Buy,
                                              position_effect=PositionEffect.Open,
                                              price=price, note=note)
            elif delta < 0:
                receipts += self.order_volume(symbol, -delta, OrderSide.Sell,
                                              position_effect=PositionEffect.Close,
                                              price=price, note=note)
        else:
            # 目标空头：先平多（避免锁仓）再调整空头
            if long_vol > 0:
                receipts += self.order_volume(symbol, long_vol, OrderSide.Sell,
                                              position_effect=PositionEffect.Close,
                                              price=price, note=note + ' (平多)')
            delta = volume - short_vol
            if delta > 0:
                receipts += self.order_volume(symbol, delta, OrderSide.Sell,
                                              position_effect=PositionEffect.Open,
                                              price=price, note=note)
            elif delta < 0:
                receipts += self.order_volume(symbol, -delta, OrderSide.Buy,
                                              position_effect=PositionEffect.Close,
                                              price=price, note=note)
        return receipts

    def order_target_value(self, symbol: str, value: float, position_side: int,
                           *, price: float = 0, note: str = '') -> List[Dict]:
        """调仓到目标持仓价值（对齐掘金 GM order_target_value）。

        目标手数 = value / (价格×乘数)，再调 order_target_volume。
        """
        price = price or self._get_price(symbol)
        spec = self._get_contract(symbol)
        per_lot = price * spec.multiplier
        target_volume = int(value / per_lot) if per_lot > 0 else 0
        return self.order_target_volume(symbol, target_volume, position_side,
                                        price=price, note=note)

    def order_target_percent(self, symbol: str, percent: float, position_side: int,
                             *, price: float = 0, note: str = '') -> List[Dict]:
        """调仓到目标持仓比例（对齐掘金 GM order_target_percent）。

        目标价值 = nav × percent → 目标手数 = 目标价值 / (价格×乘数)。
        """
        if not 0 < abs(percent) <= 1:
            raise ValueError("Percent must be between -1 and 1 (non-zero)")
        price = price or self._get_price(symbol)
        spec = self._get_contract(symbol)
        nav = self.get_account()['nav']
        target_value = nav * abs(percent)
        per_lot = price * spec.multiplier
        target_volume = int(target_value / per_lot) if per_lot > 0 else 0
        return self.order_target_volume(symbol, target_volume, position_side,
                                        price=price, note=note)

# ============================================================================
# 账户管理类
# ============================================================================

class AccountManager(_OrderMixin):
    """
    账户管理器 — 时间轴驱动的资金、持仓、交易记录和快照管理

    snapshots[0] 恒为初始盘前快照（Engine.run() 循环前创建），后续快照由每根 bar 驱动追加。

    AccountManager
    ├── __init__()              # 初始化：资金/持仓/trade_records/snapshots/费用配置
    │
    ├── [快照操作]              # 时间轴状态切片
    │   ├── init_snapshot()     #  创建初始盘前快照（Engine.run() 循环前调用一次）
    │   ├── take_snapshot()     #  创建快照 → snapshots.append()（纯追加，不排序/不去重）
    │   └── load_snapshot()     #  从快照恢复账户状态（资金+持仓）
    │
    ├── [交易操作]              # 策略 on_bar 中调用，成交后自动触发 take_snapshot()
    │   ├── order_percent()     #  按净值比例下单 → 金额→数量 → 调用 order_volume()
    │   ├── order_volume()      #  按指定数量下单 → 调用 _process_order()
    │   ├── _process_order()    #  [私有] 费用计算 → 验资/验券 → 扣款/收款 → 记录 TradeRecord
    │   └── _update_position()  #  [私有] 均价法更新持仓（买入加权均价，卖出扣减数量）
    │
    ├── [查询操作]              # 策略中获取实时状态，优先从最新快照反查
    │   ├── get_account()       #  查询账户现金+净值（从 snapshots 反查 ≤ query_time 的快照）
    │   ├── get_position()      #  查询持仓（List[Dict]，空持仓返回 []，对齐 gm）
    │   └── get_orders()        #  查询成交记录（支持时间区间过滤）
    │
    └── [底层支撑]
        ├── _get_lot_size()    #  [私有] 品种自动识别交易单位 (stock/etf→100, index→1, 其他→0.1)
        └── _get_price()       #  [私有] 从 context 缓存获取当前价格（多频率逐次查找）
    """
    
    FREQ_ORDER = ['1m', '60s', '5m', '300s', '15m', '900s', '30m', '1800s', '60m', '3600s', '1d']

    def __init__(
        self,
        init_cash: float = 1e6,
        fee_config: Dict = None,
        future_config: Dict = None,
        credit_config: Dict = None,
        account_type: str = 'stock',
    ):
        """
        初始化账户管理器

        Args:
            init_cash: 初始资金，默认100万
            fee_config: 费用配置，包含佣金率、印花税率、最低佣金
            future_config: [新增] 2026-08-04 方案A 期货统一规格（无品种数据时兜底）：
                default_multiplier  统一乘数（必须显式给定，乘数因品种差异大无通用默认）
                default_margin_ratio 统一保证金率（默认 0.10，国内商品/股指常见中枢）
                default_margin_ratio_near 分级保证金上浮（不配=不分级）
                default_price_tick / default_exchange
                contracts: {symbol: {...}} 按品种精确覆盖（优先于默认值）
                解析优先级：register_contract > contracts[symbol] > 默认值
            credit_config: [新增] 2026-09-18 两融信用层账户级默认参数（不传=全部默认值，
                未 register_credit 时信用层完全不激活，现有路径零行为变化）：
                fin_rate/sec_rate（融资/融券年利率）· pledge_rate（担保品折算率）·
                fin_margin_ratio/sec_margin_ratio（融资/融券保证金比例）·
                default_pledge_rate（未注册两融的股票折算率）· warn_line/close_line（风控线）
            account_type: [新增] 2026-09-18 账户类型（口径分流，docs §18.6）：
                'stock'（默认，[2026-09-18 晚修订]）：纯现货（指数也走现货——指数代 ETF 主场景）；
                    期货品种拒绝（要期货口径请显式声明 'futures'）
                'futures'：指数/期货品种 → 合约口径（保证金、双向、无印花）；
                    个股/ETF → 现货（现金）。指数比例旋钮 = future_config['default_margin_ratio']（默认 1.0）
        """
        self.account_type = _normalize_account_type(account_type)
        self.balance = round(init_cash, 2)
        # [重构] 2026-08-04 深度B：统一持仓表 (symbol, side) → Position（股票 side=Long，期货 Long/Short）
        self.positions: Dict[Tuple[str, int], Position] = {}
        self.trade_records: List[TradeRecord] = []
        self.snapshots: List[AccountSnapshot] = []
        self.fee_config = fee_config or {
            'commission_rate': 0.0,
            'stamp_tax_rate': 0.0,
            'min_commission': 0.0,
        }
        # [新增] 2026-06-23 代码→品种名称映射，由 Engine._drive_timeline 注入
        #   _process_order 创建 TradeRecord 时自动查表填充 symbol_name，策略层无感知
        self._symbol_names: Dict[str, str] = {}
        # [新增] 2026-08-04 期货支持
        self._contracts: Dict[str, ContractSpec] = {}   # 合约规格注册表 (symbol → ContractSpec)
        # [改名] 2026-09-17 `frozen` → `order_frozen`：对齐 gm Cash.order_frozen（官网原文"冻结资金"）——
        #   gm 的 `frozen` 是"持仓占用资金"，该角色在 ft2 由 `used_bail` 承担，故原名名实错位
        self.order_frozen: float = 0.0                  # 冻结资金（条件单预留，当前恒为 0）
        # [新增] 2026-08-04 方案A：期货统一默认规格（与 fee_config 平级，run_fast 透传）
        self.future_config: Dict = future_config or {}
        # [新增] 2026-09-18 两融信用层：账户级默认参数 + 标的注册表 + 负债台账
        #   credit_config 不传 = 全默认值；未 register_credit 时信用层完全不激活（零行为变化）
        self.credit_config: Dict = dict(DEFAULT_CREDIT_CONFIG)
        if credit_config:
            self.credit_config.update(credit_config)
        self._credit_specs: Dict[str, CreditSpec] = {}                  # (symbol → CreditSpec)
        self._credit_ledger: Dict[Tuple[str, int], CreditLedger] = {}   # ((symbol, side) → CreditLedger)

    # ------------------------------------------------------------------------
    # 快照操作
    # ------------------------------------------------------------------------

    def init_snapshot(self, created_at: datetime):
        """
        创建初始盘前快照（仅在回测开始前调用一次）
        
        snapshots[0] 语义固定：表示首笔交易前的账户状态（初始资金，零持仓）
        时间锚定在首根 bar 的前一日，确保基准日期独立于任何交易日
        
        Args:
            created_at: 快照时间，由引擎传入（通常 = 首根 bar 的 eob - 1 天）
        """
        snapshot = AccountSnapshot(
            balance=self.balance,
            nav=self.balance,
            created_at=created_at,
            positions={}
        )
        self.snapshots.append(snapshot)

    def take_snapshot(self, created_at: datetime = None) -> AccountSnapshot:
        """
        创建账户快照
        
        Args:
            created_at: 快照时间，默认为当前上下文时间
            
        Returns:
            AccountSnapshot: 账户快照对象
        """
        if created_at is None:
            created_at = context.now

        pos_snapshots = {}
        total_assets = self.balance          # NAV 累加起点（路径不变）
        future_fpnl = 0.0            # 仅期货浮盈 —— **NAV 计算专用**（路径不变 ⇒ NAV 值逐位一致）
        fpnl_all = 0.0               # [新增] 2026-09-17 全部持仓浮盈（含股票）—— 对外 `fpnl` 口径，对齐掘金 Cash.fpnl
        stock_mv = 0.0               # [新增] 2026-09-17 股票持仓现价市值（对外留档；NAV 计算路径不变）
        liability_total = 0.0        # [新增] 2026-09-18 两融负债（融券现价市值；融资台账在循环后加入）

        # [重构] 2026-08-04 深度B：统一遍历 (symbol, side) → Position
        for (symbol, side), pos in self.positions.items():
            try:
                price = self._get_price(symbol)
            except (ValueError, KeyError):
                continue
            if price <= 0:
                continue

            if self._has_contract(symbol):
                # 期货/注册品种：NAV 只记浮动盈亏（保证金仍占用 balance 内）
                try:
                    spec = self._get_contract(symbol)
                except ValueError:
                    continue
                f = pos.fpnl(price, spec.multiplier)
                future_fpnl += f         # 进 NAV（仅期货部分）
                fpnl_all += f            # [新增] 2026-09-17 也进对外 fpnl
                pos_snap = PositionSnapshot(
                    symbol=symbol, side=side,
                    volume=pos.volume, volume_today=pos.volume_today,
                    vwap=pos.vwap, price=price, created_at=created_at,
                )
                pos_snapshots[(symbol, side)] = pos_snap
                continue

            # [重构] 2026-09-18 股票/融券统一走账务内核 _position_nav_parts：
            #   股票 Long（含融资买入）: nav_add=+现价市值, liability=0
            #   融券 Short:             nav_add=0, liability=+现价市值（balance 已含冻结卖出所得）
            nav_add, pos_liability, _occ = self._position_nav_parts(symbol, pos, price)
            total_assets += nav_add            # 股票加市值；融券 +0.0（float 上无变化，逐位一致）
            liability_total += pos_liability
            if side == PositionSide.Long:
                stock_mv += nav_add            # [新增] 2026-09-17 市值留档（含融资买入的持仓）
            # [新增] 2026-09-17 对外 fpnl = Σ 每持仓 fpnl（对齐掘金 Cash.fpnl；融券空头 fpnl=(vwap−price)×vol）
            #   ⚠ 但**不进 NAV** —— 股票浮盈已含在现价市值里，再进 NAV 会双算
            fpnl_all += pos.fpnl(price)
            pos_snap = PositionSnapshot(
                symbol=symbol, side=side,
                volume=pos.volume, volume_today=pos.volume_today,
                vwap=round(pos.vwap, 3), price=price, created_at=created_at,
            )
            pos_snapshots[(symbol, side)] = pos_snap

        # [新增] 2026-09-18 两融负债：融资台账（本金+懒计提利息）+ 融券利息
        #   （融券证券负债 = 现价市值，已在持仓分支计入 liability_total）
        created_date = created_at.date() if created_at else None
        fin_debt, sec_interest = self._credit_debt(created_date)
        liability_total = round(liability_total + fin_debt + sec_interest, 2)

        total_assets = round(total_assets + future_fpnl - liability_total, 2)
        snapshot = AccountSnapshot(
            balance=self.balance,
            nav=total_assets,
            created_at=created_at,
            positions=pos_snapshots,
            used_bail=self._get_used_bail(),
            # [变更] 2026-09-17 改为"全部持仓浮盈（含股票）"，对齐掘金 Cash.fpnl = sum(each position fpnl)
            #   ⚠ NAV 仍用 future_fpnl（仅期货）计算 ⇒ NAV 值逐位不变
            fpnl=round(fpnl_all, 2),
            market_value=round(stock_mv, 2),      # [新增] 2026-09-17
            # [新增] 2026-09-18 两融信用层（未激活时恒 0）
            liability=liability_total,
            maintain_ratio=(round((total_assets + liability_total) / liability_total, 4)
                            if liability_total > 0 else 0.0),
            interest_accrued=self._credit_interest_total(),
        )
        self.snapshots.append(snapshot)

        return snapshot

    def load_snapshot(self, snapshot: AccountSnapshot):
        """
        从快照恢复账户状态
        
        Args:
            snapshot: 账户快照对象
        """
        self.balance = round(snapshot.balance, 2)
        self.positions = {}
        for key, pos in snapshot.positions.items():
            # 兼容旧快照键格式（str）与新格式 ((symbol, side))
            symbol, side = key if isinstance(key, tuple) else (key, PositionSide.Long)
            self.positions[(symbol, side)] = Position(
                symbol=symbol, side=side,
                volume=int(pos.volume),
                volume_today=int(getattr(pos, 'volume_today', pos.volume)),
                vwap=pos.vwap,
            )
        self.current_time = snapshot.created_at

    # ------------------------------------------------------------------------
    # 交易操作
    # ------------------------------------------------------------------------

    # [重构] 2026-08-04 下单方法移入 _OrderMixin（register_contract/order_volume/
    #   order_percent/order_value 单份维护，杜绝两端签名错位）。
    #   此处仅覆写股票执行层 hook，期货路径由 mixin 统一提供。

    def _process_stock_order(self, symbol: str, volume: int, side: int,
                             position_effect: int,
                             price: float, note: str = '') -> str:
        """[覆写] 股票订单执行：生成 order_id → _process_order（TradeRecord+快照）。
        失败（资金不足/持仓不足）返回 ''，由 order_volume 出口转空列表。"""
        order_id = f"order_{len(self.trade_records)+1}"
        filled = self._process_order(symbol, volume, side, position_effect,
                                     price, order_id, note)
        return order_id if filled else ''

    def _get_stock_position_volume(self, symbol: str) -> float:
        """[覆写] 股票持仓数量（统一持仓表 (symbol, Long) → Position）"""
        pos = self.positions.get((symbol, PositionSide.Long))
        return pos.volume if pos else 0

    def _process_order(
        self,
        symbol: str,
        volume: int,
        side: int,
        position_effect: int,
        price: float,
        order_id: str,
        note: str = '',
    ) -> int:
        """
        处理订单执行

        Args:
            symbol: 交易品种代码
            volume: 委托数量（正数）
            side: 买卖方向，OrderSide.Buy=1, OrderSide.Sell=2
            position_effect: 开平标志（已由入口校验值域）
            price: 委托价格
            order_id: 订单ID

        Returns:
            int: 实际成交数量，0表示未成交
        """
        commission = max(
            round(price * volume * self.fee_config['commission_rate'], 2),
            self.fee_config['min_commission']
        )
        stamp_tax = round(price * volume * self.fee_config['stamp_tax_rate'], 2) if side == OrderSide.Sell else 0
        total_fee = round(commission + stamp_tax, 2)

        key = (symbol, PositionSide.Long)   # [重构] 2026-08-04 股票恒多头

        if side == OrderSide.Buy:
            total_cost = round(volume * price + total_fee, 2)
            # [修复] 2026-09-17 混用场景：balance 可能含期货已占用保证金，按真实可用资金校验
            #   ⚠ 必须**无条件**核算：available ≤ balance，只在"余额不足"时才查会漏掉
            #   available < total_cost ≤ balance 的中间地带（纯股票账户 available == balance → 零行为变化）
            available = self._get_available_cash()
            if available < total_cost:
                print(f"订单 {order_id} 买入 {symbol} 失败，资金不足。需要 {total_cost}，可用资金 {available}")
                return 0
            self.balance = round(self.balance - total_cost, 2)
            pos = self.positions.get(key)
            if pos is None:
                pos = Position(symbol=symbol, side=PositionSide.Long)
            pos.open(volume, price)   # vwap 不含手续费（对齐掘金 Position.vwap）
            self.positions[key] = pos
        else:
            pos = self.positions.get(key)
            if pos is None or pos.volume < volume:
                cur = pos.volume if pos else 0
                print(f"订单 {order_id} 卖出 {symbol} 失败，持仓不足。需要 {volume}，当前持仓 {cur}")
                return 0
            self.balance = round(self.balance + volume * price - total_fee, 2)
            pos.close(volume)
            if pos.is_empty():
                self.positions.pop(key, None)

        self.trade_records.append(TradeRecord(
            created_at=context.now,
            symbol=symbol,
            price=price,
            volume=volume,
            side=side,
            position_effect=position_effect,
            position_side=PositionSide.Long,
            filled_commission=total_fee,
            order_id=order_id,
            filled_volume=volume,
            filled_amount=price * volume,
            note=note,
        ))
        return volume

    # [新增] 2026-08-04 期货支持：核心逻辑见 _OrderMixin（AccountManager/FastAccount 共享）
    #   账务模型：保证金不进出 cash，NAV = cash + 股票市值 + 期货浮盈，详见 mixin 注释。
    # [重构] 2026-08-04 期货方法已移入 _OrderMixin，此处仅覆写成交记录 hook。

    def _record_future_trade(self, symbol: str, volume: int, side: int,
                             position_side: int, position_effect: int,
                             price: float, commission: float,
                             multiplier: int, note: str = '', margin_ratio: float = 1.0):
        """[覆写] 期货成交记录 → TradeRecord（FastAccount 走 mixin 默认空实现）
        position_side 由 FUTURE_ORDER_MATRIX 推导（对齐掘金 Position.side）；
        margin_ratio = 开仓时生效保证金率（含分级），供 analyzer 保证金口径收益率。"""
        order_id = f"order_{len(self.trade_records)+1}"
        self.trade_records.append(TradeRecord(
            created_at=context.now,
            symbol=symbol,
            price=price,
            volume=volume,
            side=side,
            position_effect=position_effect,
            position_side=position_side,
            filled_commission=commission,
            order_id=order_id,
            filled_volume=volume,
            filled_amount=round(price * multiplier * volume, 2),
            multiplier=multiplier,
            margin_ratio=margin_ratio,
            note=note,
        ))

    def _record_credit_trade(self, symbol: str, volume: int, side: int, position_side: int,
                             position_effect: int, price: float,
                             commission: float, note: str = ''):
        """[覆写] 信用成交记录 → TradeRecord（FastAccount 走 mixin 默认空实现）。

        融券卖出 side=Sell/Short/Open（对齐期货卖开）；买券还券 side=Buy/Short/Close（对齐买平）。
        """
        order_id = f"order_{len(self.trade_records)+1}"
        self.trade_records.append(TradeRecord(
            created_at=context.now,
            symbol=symbol,
            price=price,
            volume=volume,
            side=side,
            position_effect=position_effect,
            position_side=position_side,
            filled_commission=commission,
            order_id=order_id,
            filled_volume=volume,
            filled_amount=round(price * volume, 2),
            note=note,
        ))

    # ------------------------------------------------------------------------
    # 查询操作
    # ------------------------------------------------------------------------

    def get_account(self, query_time: datetime = None) -> Dict:
        """
        获取账户信息
        
        Args:
            query_time: 查询时间，默认为当前上下文时间
            
        Returns:
            Dict: 包含cash、nav、created_at的字典
        """
        query_time = context.now if query_time is None else query_time

        if not self.snapshots:
            return self._account_dict(self.balance, self.balance, query_time,
                                      used_bail=self._get_used_bail())

        snapshot = next(
            (s for s in reversed(self.snapshots) if s.created_at <= query_time),
            None
        )

        if snapshot is None:
            return self._account_dict(self.balance, self.balance, query_time,
                                      used_bail=self._get_used_bail())

        used_bail = getattr(snapshot, 'used_bail', 0.0)
        fpnl = getattr(snapshot, 'fpnl', 0.0)
        market_value = getattr(snapshot, 'market_value', 0.0)   # [新增] getattr 兼容旧快照对象
        # [新增] 2026-09-18 两融信用字段（getattr 兼容旧快照对象）
        liability = getattr(snapshot, 'liability', 0.0)
        maintain_ratio = getattr(snapshot, 'maintain_ratio', 0.0)
        interest_accrued = getattr(snapshot, 'interest_accrued', 0.0)
        return self._account_dict(snapshot.balance, snapshot.nav, snapshot.created_at,
                                  used_bail=used_bail, fpnl=fpnl, market_value=market_value,
                                  liability=liability, maintain_ratio=maintain_ratio,
                                  interest_accrued=interest_accrued)

    def _account_dict(self, balance: float, nav: float, created_at: datetime,
                      used_bail: float = 0.0, fpnl: float = 0.0,
                      market_value: float = 0.0, liability: float = 0.0,
                      maintain_ratio: float = 0.0, interest_accrued: float = 0.0) -> Dict:
        """构造 get_account 返回字典（三分支共用，消除重复）。

        字段对齐掘金 Cash（官网 12 字段中的 6 个）：balance / nav / available / fpnl / market_value / order_frozen
          ✅ `fpnl` 已于 2026-09-17 对齐掘金口径 = `sum(each position fpnl)`（**含股票**）
             ⚠ 但它与 `nav` **解耦**：`nav` 只用**期货**浮盈（股票浮盈已含在 `market_value` 内，再进会双算）
        ft2 扩展字段：`used_bail`（protobuf 有、官网 Cash 表未列）· `risk_ratio`（自创）

        [口径] 2026-09-17 本字典所有字段均来自**快照**（滞后 ≥1 bar），是"策略在该时刻可见的
        信息"视图。与实时口径 `_get_available_cash()` 同名不同值 —— 策略**不要**用本字典的
        `available` 反推"还能买多少手"（会拿到滞后值），算手数请走 `order_target_*` 系列。

        [恒等式] 2026-09-17（`fpnl` 改含股票后，`nav` 表达式随之调整）：
          - `nav = balance + Σ股票成本 + fpnl`，其中 `Σ股票成本 = Σ(get_position() 的 vwap × volume)`
            （⚠ `fpnl` 含股票 ⇒ **不能**与 `market_value` 同式，否则双算；股票成本的原料在 `get_position()`）
          - `available = balance - used_bail - order_frozen`（**不含浮盈**，CTP 口径，禁止浮盈加仓）
        ⚠ 无快照分支（`get_account` 前两个 return）时 `nav` 退化为 `balance`，故 `market_value` / `fpnl`
          取默认 0，以保持上述恒等式成立。
        """
        return {
            'balance': balance,
            'nav': nav,
            'created_at': created_at,
            # [新增] 2026-08-04 期货字段：可用资金/已用保证金/浮动盈亏/风险度
            # [修复] 2026-09-17 股票资金校验改用实时口径 _get_available_cash()（本字段为快照视图）
            # [修复] 2026-09-18 信用模式扣减融券冻结所得（否则快照 available 虚高——那笔钱只能买券还券）
            'available': round(balance - used_bail - self.order_frozen
                               - (self._credit_frozen_proceeds() if self._credit_specs else 0.0), 2),
            'used_bail': used_bail,
            'fpnl': fpnl,
            'risk_ratio': round(used_bail / nav, 4) if nav > 0 else 0.0,
            # [改名+新增] 2026-09-17 `frozen` → `order_frozen`（对齐 gm Cash.order_frozen = 冻结资金）：
            #   纳入输出使恒等式 `available = balance - used_bail - order_frozen` 可自证（恒为 0）
            'order_frozen': round(self.order_frozen, 2),
            # [新增] 2026-09-17 仓位管理基座（对齐 gm Cash.market_value）：
            #   ⚠ 它**不参与 nav 计算**（nav 用"股票现价市值 + 期货浮盈"，而 fpnl 已含股票 ⇒ 代入会双算）
            #   用途 = 仓位管理（占比 = market_value_i / nav）与"现价口径"查看
            'market_value': market_value,
            # [新增] 2026-09-18 两融信用层（未激活时恒 0）：负债与维持担保比例
            #   ⚠ nav 已扣 liability（权益 = 资产 − 负债），勿再手工相减
            'liability': round(liability, 2),
            'maintain_ratio': maintain_ratio,
            'interest_accrued': round(interest_accrued, 2),
        }

    def get_position(self, symbol: str = None, side: int = None) -> List[Dict]:
        """
        获取持仓信息（[重构] 2026-08-04 深度B：对齐掘金 gm get_position 返回 Position 列表）。

        Args:
            symbol: 合约/股票代码，过滤单品种
            side: 持仓方向（PositionSide.Long/Short），过滤单方向

        Returns:
            List[Dict]: [{symbol, side, volume, volume_today, vwap}, ...]，
                        空列表表示无持仓（falsy，兼容 `if get_position()` 判断）
        """
        result = []
        for (sym, s), pos in self.positions.items():
            if symbol and sym != symbol:
                continue
            if side is not None and s != side:
                continue
            result.append(pos.to_dict())
        return result

    def get_orders(
        self,
        start_query_time: datetime = None,
        end_query_time: datetime = None
    ) -> List[Dict]:
        """
        获取成交记录（[重构] 2026-08-04 返回 List[Dict]，对齐 gm get_orders 返回类型）
        
        Args:
            start_query_time: 查询起始时间
            end_query_time: 查询结束时间
            
        Returns:
            List[Dict]: 成交记录列表（字段对齐 gm Order），空列表表示无成交
        """
        trades = [t.to_dict() for t in self.trade_records]

        if start_query_time:
            trades = [t for t in trades if t['created_at'] >= start_query_time]
        if end_query_time:
            trades = [t for t in trades if t['created_at'] <= end_query_time]

        return trades

    # ------------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------------

    def _get_lot_size(self, symbol: str) -> float:
        """
        根据品种类型返回默认交易单位

        fee_config.lot_size 显式配置优先，否则自动识别：
            stock/etf → 100（整手）
            index     → 1（无约束）
            其他       → 0.1（保留一位小数）
        """
        if self.fee_config.get('lot_size') is not None:
            return self.fee_config['lot_size']
        sec_type = classify_symbol(symbol)
        if sec_type in ('stock', 'etf'):
            return 100
        if sec_type == 'index':
            return 1
        if sec_type == 'future':    # [新增] 2026-08-04 期货 1 手 = 1 张
            return 1
        return 0.1

    def _get_price(self, symbol: str) -> float:
        """
        获取品种当前价格
        
        Args:
            symbol: 交易品种代码
            
        Returns:
            float: 当前价格
            
        Raises:
            ValueError: 品种未订阅或无法获取有效价格
        """
        action_time = context.now
        subscribed_freqs = {freq for (s, freq) in context._subscribed if s == symbol}
        if not subscribed_freqs:
            raise ValueError(f"品种 {symbol} 未订阅任何频率数据")

        frequencies = [f for f in self.FREQ_ORDER if f in subscribed_freqs]
        # [修复] 2026-05-30 补充不在 FREQ_ORDER 中的自定义频率（如 m10）
        frequencies += [f for f in subscribed_freqs if f not in self.FREQ_ORDER]

        for freq in frequencies:
            try:
                raw_data = context.data(
                    symbol=symbol,
                    frequency=freq,
                    count=3,
                    fields='close,eob',
                )

                if isinstance(raw_data, pd.DataFrame):
                    data = raw_data.to_dict('records')
                else:
                    data = raw_data

                for d in reversed(data):
                    if d['eob'] <= action_time:
                        price = d['close']
                        if not isinstance(price, (float, int)) or price <= 0:
                            raise ValueError(f"Invalid price {price} for {symbol} at {action_time}")
                        return float(price)
            except Exception:
                continue

        raise ValueError(f"No valid price found for {symbol} at {action_time}")

    # [新增] 2026-06-03 重置账户状态，支持连续多次回测（walk-forward 等场景）
    def reset(self, init_cash: float = None):
        """
        重置账户到初始状态
        
        Args:
            init_cash: 可选，重置后的初始资金。不传则保持当前现金不变。
        """
        if init_cash is not None:
            self.balance = round(init_cash, 2)
        self.positions.clear()
        self.trade_records.clear()
        self.snapshots.clear()


# ============================================================================
# FastAccount — 轻量快速账户 (fast 模式专用)
# ============================================================================

class FastAccount(_OrderMixin):
    """轻量账户：不走快照/TradeRecord，通过 context.data() 从缓存获取价格。

    在 run_fast() 时替换 Engine.account，策略统一用 ctx.account 下单，
    接口完全兼容 AccountManager (order_percent / order_volume / get_position)。

    fee_config 从 AccountManager 继承，与 full 模式共享同一费源。
    [新增] 2026-08-04 期货支持：核心逻辑复用 _OrderMixin，
      持仓 Position 对象（统一 (symbol, side) 表），账务与 AccountManager 完全一致（NAV = balance + 股票市值 + 期货浮盈）。
    """

    __slots__ = ('balance', 'positions', 'fee_config', 'future_config', 'daily_assets',
                 '_latest_prices', '_contracts', 'account_type',
                 'credit_config', '_credit_specs', '_credit_ledger')  # [新增] 2026-09-18 两融信用层 + 账户类型

    FREQ_ORDER = ['1m', '60s', '5m', '300s', '15m', '900s',
                  '30m', '1800s', '60m', '3600s', '1d']

    def __init__(self, cash: float = 1e6, fee_config: Dict = None, future_config: Dict = None,
                credit_config: Dict = None, account_type: str = 'stock'):
        self.account_type = _normalize_account_type(account_type)
        self.balance = float(cash)
        # [重构] 2026-08-04 深度B：统一持仓表 (symbol, side) → Position（与 AccountManager 一致）
        self.positions: Dict[Tuple[str, int], Position] = {}
        self.fee_config = fee_config or {
            'commission_rate': 0.0,
            'stamp_tax_rate': 0.0,
            'min_commission': 0.0,
        }
        self.future_config: Dict = future_config or {}  # [新增] 2026-08-04 方案A：期货统一默认规格
        self.daily_assets: Dict = {}  # {datetime.date: nav}
        self._latest_prices: Dict[str, float] = {}  # [优化] 2026-06-21 缓存 bar 价格，避免 _get_price
        self._contracts: Dict[str, ContractSpec] = {}  # [新增] 2026-08-04 合约注册表
        # [新增] 2026-09-18 两融信用层（⚠ __slots__ 白名单已同步扩展；未 register_credit 时零激活）
        self.credit_config: Dict = dict(DEFAULT_CREDIT_CONFIG)
        if credit_config:
            self.credit_config.update(credit_config)
        self._credit_specs: Dict[str, CreditSpec] = {}                  # (symbol → CreditSpec)
        self._credit_ledger: Dict[Tuple[str, int], CreditLedger] = {}   # ((symbol, side) → CreditLedger)

    # ── 价格查询 (读 context.data 缓存) ──

    def _get_price(self, symbol: str) -> float:
        """从缓存获取当前价格。优先读 _latest_prices，兜底走 context.data。"""
        # [优化] 2026-06-21 优先读引擎注入的 bar 价格缓存，跳过 DataFrame 构造
        cached = self._latest_prices.get(symbol)
        if cached is not None and cached > 0:
            return cached

        action_time = context.now
        subscribed_freqs = {freq for (s, freq) in context._subscribed if s == symbol}
        if not subscribed_freqs:
            raise ValueError(f"品种 {symbol} 未订阅任何频率数据")

        frequencies = [f for f in self.FREQ_ORDER if f in subscribed_freqs]
        frequencies += [f for f in subscribed_freqs if f not in self.FREQ_ORDER]

        for freq in frequencies:
            try:
                raw_data = context.data(symbol=symbol, frequency=freq,
                                        count=3, fields='close,eob')
                if isinstance(raw_data, pd.DataFrame):
                    data = raw_data.to_dict('records')
                else:
                    data = raw_data
                for d in reversed(data):
                    if d['eob'] <= action_time:
                        price = d['close']
                        if isinstance(price, (float, int, np.integer)) and price > 0:
                            return float(price)
            except Exception:
                continue
        return 0.0

    # ── 价格缓存 ([优化] 2026-06-21 消除 mark/get_account 中的 _get_price 开销) ──

    def update_prices(self, bars: List[Dict]):
        """引擎注入当前 bar 价格，mark()/get_account() 优先读缓存。

        由 _drive_timeline 在每个 bar 前调用，避免 mark() 和 get_account()
        反复通过 context.data() → DataFrame 查价（约 1.2ms/次/品种）。
        """
        for b in bars:
            close = b.get('close')
            if close is not None and close > 0:
                self._latest_prices[b['symbol']] = float(close)

    # ── 交易单位 ──

    def _get_lot_size(self, symbol: str) -> float:
        """获取交易单位，对齐 AccountManager._get_lot_size"""
        if self.fee_config.get('lot_size') is not None:
            return self.fee_config['lot_size']
        sec_type = classify_symbol(symbol)
        if sec_type in ('stock', 'etf'):
            return 100
        if sec_type == 'index':
            return 1
        if sec_type == 'future':    # [新增] 2026-08-04 期货 1 手 = 1 张
            return 1
        return 0.1

    def init_snapshot(self, date):
        """[修复] 2026-06-21 初始化净值记录，对齐 AccountManager.init_snapshot"""
        self.mark(date=date)

    # ── 净值记录 ──

    def mark(self, date=None):
        """记录当日净值到 daily_assets。优先读 _latest_prices 缓存，兜底 _get_price。

        [新增] 2026-08-04 期货持仓按浮盈计入 NAV
        （对齐 AccountManager：NAV = balance + 股票现价市值 + 期货浮盈）。
        """
        if date is None:
            date = context.now.date()
        nav = self.balance
        future_fpnl = 0.0       # 仅期货浮盈（内部 NAV 用）；⚠ 对外 `fpnl` 字段**含股票**，两者**不同义**
        liability = 0.0         # [新增] 2026-09-18 两融负债（融券现价市值；融资台账在循环后加入）
        # [重构] 2026-08-04 深度B：统一遍历 (symbol, side) → Position
        for (sym, _side), pos in self.positions.items():
            # [优化] 2026-06-21 优先读引擎注入的 bar 价格缓存
            price = self._latest_prices.get(sym)
            if price is None:
                try:
                    price = self._get_price(sym)
                except (ValueError, KeyError):
                    pass
            if price:
                if self._has_contract(sym):
                    try:
                        spec = self._get_contract(sym)
                    except ValueError:
                        continue
                    future_fpnl += pos.fpnl(price, spec.multiplier)
                else:
                    # [重构] 2026-09-18 股票/融券统一走账务内核：
                    #   股票 Long → +现价市值；融券 Short → +0（权益变动由负债端承担）
                    nav_add, pos_liability, _occ = self._position_nav_parts(sym, pos, price)
                    nav += nav_add
                    liability += pos_liability
        nav += future_fpnl
        # [新增] 2026-09-18 两融负债：持仓侧融券现价市值 + 融资台账（本金+懒计提利息）+ 融券利息
        fin_debt, sec_interest = self._credit_debt(date)
        nav -= (liability + fin_debt + sec_interest)
        self.daily_assets[date] = round(nav, 2)

    # ── 下单 (逻辑由 _OrderMixin 统一提供，此处仅覆写股票执行层 hook) ──
    #   [重构] 2026-08-04 order_percent/order_volume/order_value 及期货分叉
    #   移入 _OrderMixin，签名/验证链单份维护；差异仅在执行层：
    #     AccountManager → _process_order (TradeRecord + 快照)
    #     FastAccount    → _process_order (现金 + 持仓, 无 TradeRecord/快照)

    def _process_stock_order(self, symbol: str, volume: int, side: int,
                             position_effect: int,
                             price: float, note: str = '') -> str:
        """[覆写] 股票订单执行：轻量路径（现金+持仓，无 TradeRecord/快照）。
        返回成交量，0=失败（由 order_volume 出口转空列表）。"""
        return self._process_order(symbol, volume, side, price)

    def _get_stock_position_volume(self, symbol: str) -> float:
        """[覆写] 股票持仓数量（统一持仓表 (symbol, Long) → Position）"""
        pos = self.positions.get((symbol, PositionSide.Long))
        return pos.volume if pos else 0

    def _process_order(self, symbol: str, volume: int, side: int,
                       price: float) -> int:
        """执行订单 — 现金+持仓更新，对齐 AccountManager._process_order 现金计算。

        与 AccountManager._process_order 的区别：不生成 TradeRecord，不触发快照。
        [重构] 2026-08-04 深度B：股票持仓用 Position 对象（(symbol, Long) 表）。
        """
        fee = self.fee_config

        commission = max(
            round(price * volume * fee['commission_rate'], 2),
            fee['min_commission']
        )
        stamp_tax = round(price * volume * fee['stamp_tax_rate'], 2) if side == OrderSide.Sell else 0
        total_fee = round(commission + stamp_tax, 2)

        key = (symbol, PositionSide.Long)

        if side == OrderSide.Buy:
            total_cost = round(volume * price + total_fee, 2)
            # [修复] 2026-09-17 混用场景：balance 可能含期货已占用保证金，按真实可用资金校验
            #   ⚠ 必须**无条件**核算：available ≤ balance，只在"余额不足"时才查会漏掉
            #   available < total_cost ≤ balance 的中间地带（纯股票账户 available == balance → 零行为变化）
            available = self._get_available_cash()
            if available < total_cost:
                print(f"FastAccount 买入 {symbol} 失败，资金不足。需要 {total_cost}，可用资金 {available}")
                return 0
            self.balance = round(self.balance - total_cost, 2)
            pos = self.positions.get(key)
            if pos is None:
                pos = Position(symbol=symbol, side=PositionSide.Long)
            pos.open(volume, price)   # vwap 不含手续费（对齐掘金 Position.vwap）
            self.positions[key] = pos
        else:
            pos = self.positions.get(key)
            if pos is None or pos.volume < volume:
                cur = pos.volume if pos else 0
                print(f"FastAccount 卖出 {symbol} 失败，持仓不足。需要 {volume}，当前持仓 {cur}")
                return 0
            self.balance = round(self.balance + volume * price - total_fee, 2)
            pos.close(volume)
            if pos.is_empty():
                self.positions.pop(key, None)

        return volume

    # ── 查询 (兼容 AccountManager 接口) ──

    def get_position(self, symbol: str = None, side: int = None):
        """返回持仓信息（[重构] 2026-08-04 对齐掘金：Position dict 列表，可用 symbol/side 过滤）。

        Returns:
            List[Dict]: [{symbol, side, volume, volume_today, vwap}, ...]
        """
        result = []
        for (sym, s), pos in self.positions.items():
            if symbol and sym != symbol:
                continue
            if side is not None and s != side:
                continue
            result.append(pos.to_dict())
        return result

    def get_account(self, query_time=None):
        """返回账户概览。nav = balance + 股票市值 + 期货浮盈 − 两融负债，优先读 _latest_prices 缓存。

        ⚠ 返回字段暂为 {'balance','nav'}（FastAccount 对齐 get_account 9 字段是 §17.7 第 7 步待办）；
        信用账户的负债/担保比例详情请用 credit_get_cash()。
        """
        nav = self.balance
        future_fpnl = 0.0       # 仅期货浮盈（内部 NAV 用）；⚠ 对外 `fpnl` 字段**含股票**，两者**不同义**
        liability = 0.0         # [新增] 2026-09-18 两融负债（融券现价市值；融资台账在循环后加入）
        for (sym, _side), pos in self.positions.items():
            price = self._latest_prices.get(sym)
            if price is None:
                try:
                    price = self._get_price(sym)
                except (ValueError, KeyError):
                    pass
            if price:
                if self._has_contract(sym):
                    try:
                        spec = self._get_contract(sym)
                    except ValueError:
                        continue
                    future_fpnl += pos.fpnl(price, spec.multiplier)
                else:
                    # [重构] 2026-09-18 股票/融券统一走账务内核
                    nav_add, pos_liability, _occ = self._position_nav_parts(sym, pos, price)
                    nav += nav_add
                    liability += pos_liability
        nav += future_fpnl
        now_date = None
        if query_time is not None:
            now_date = query_time.date() if isinstance(query_time, datetime) else query_time
        fin_debt, sec_interest = self._credit_debt(now_date)
        # [新增] 2026-09-18 两融负债 = 持仓侧融券现价市值 + 融资台账（本金+利息）+ 融券利息
        nav -= (liability + fin_debt + sec_interest)
        return {'balance': self.balance, 'nav': round(nav, 2)}


# ============================================================================
# 内置基准策略
# ============================================================================

class BenchHolder:
    """
    买入持有基准策略 — 首 bar 全仓买入第一只标的，后续持有不动

    设计说明（与 GM 的差异）：
        GM 的基准对比是通过终端 GUI 选一个指数（如沪深300），后台 RPC 拉该指数的
        收益率序列来画线。Python SDK 不暴露 get_benchmark_return() API。
        
        本框架的基准是一个真实的策略（BenchHolder），走和主策略完全相同的引擎、
        数据和账户通道。好处：
        1. 基准和策略数据源一致，不存在因来源不同导致的偏差
        2. 基准可任意定制（不限于预设指数，可以是任何自定义策略）
        3. 对比链路完全可编程，不依赖 GUI

    [重构] 2026-06-09 改用 context.account 访问活跃 Engine 的账户（不再依赖全局 account）

    用法:
        bench_engine.run(BenchHolder, start_time, end_time)
        bench_analyzer = AccountAnalyzer(bench_engine.account)
        strategy_analyzer.set_benchmark(bench_analyzer.daily_assets, '国证A指')
    """
    
    def on_bar(self, context, bars):
        if context.account.get_position():
            return
        # [调整] 2026-09-17 显式传 position_effect：默认值 Open 在"已注册可做空品种"上
        #   与 Sell 组合会命中 (Sell, Open)=开空；基准恒为开多，显式声明消除歧义
        context.account.order_percent(bars[0]['symbol'], 1.0, OrderSide.Buy,
                                      position_effect=PositionEffect.Open, note='基准买入持有')


# [重构] 2026-06-09 移除全局 account 实例
#   旧架构：全局 account 被 Engine.run() 期间使用，需手动 account.reset()
#   新架构：每 Engine 实例内置独立 AccountManager，通过 context.account 委托访问
#   全局实例已无使用场景，移除以避免误用
