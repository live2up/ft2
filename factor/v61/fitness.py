# [新增] 2026-10-21 factor/v61（AST v4 原生评估硬件层）。
#   本模块**零 AST 依赖**（只依赖 core 回测底层 + utils.search 契约面），
#   与 factor/v6 的同名模块各自独立（遵守 factor 模块「禁止跨版本依赖」纪律）。
"""
factor/v61/fitness.py — 行业轮动自适应适应度

核心设计:
  N < 50:   Pipeline Sharpe做fitness (IC不可信, 跳过IC门控)
  N 50~100: 宽松IC门控 + Pipeline Sharpe (IC半可信)
  N ≥ 100:  WQB风格IC门控 + Pipeline Sharpe (IC可信)

Sharpe计算: 使用 FacEngine.backtest (fast 模式)
  - 日期+标的交集对齐、NaN→0、逐日累乘净值、√252年化
  - 调仓周期由 rebalance 参数控制

IC门控: 根据截面宽度 N 自适应
  N < 50:   跳过(IC统计量噪声大, 会误杀好因子)
  N 50~100: HR + 分年度稳定性(宽松)
  N ≥ 100:  ICIR + HR + 分年度稳定性(严格, WQB风格)

[重构] 2026-08-17 清理继承债务（v5 遗留）:
  - 删除 data 参数：只用于推断截面宽度 N，而 N 应由面板本身决定
  - 删除 cost_rate 死参数：存而不用
  - _N 从 __init__ 固化改为 compute 时从 factor_values.shape[1] 动态取
  - 新增 _assert_aligned：显式校验面板与未来收益行列对齐，防静默错配
  - batch_evaluate 删除重复 import 与未使用的 scipy
"""

import logging
import numpy as np
import pandas as pd
from typing import Dict, Optional, Tuple

from .engine import FacEngine
# [新增] 2026-08-25 契约3 多指标载体（compute_report 返回）
from utils.search.evaluator import FitnessReport


class FitnessCalculator:
    """适应度计算器基类（契约3 第二段：面板 → 标量分数）

    参数命名规范（factor/v61 内部统一）:
      factor_values  : 因子值面板 (T,N)，契约3 中间产物（evaluator 输出 → compute 输入）
      future_returns : 未来一期收益 (T,N)，预测目标（IC 门控用）
      returns        : 当日收益 (T,N)，回测收益率（Sharpe 用）
      rebalance      : 调仓频率（'ME'/'W'/... 或调度器对象），对齐 FacEngine.backtest 的 rebalance
      analyzer       : 回测结果（AccountAnalyzer），遵循 AGENTS.md 全局规范

    说明：factor_values 传入 FacEngine.backtest 时转 DataFrame，后者参数名 panel
    （排名面板）是 FacEngine 的内部 API；两者是同一数据的不同视角，不强行统一。
    """

    def __init__(self, future_returns: pd.DataFrame,
                 returns: pd.DataFrame = None,
                 rebalance=None, allocator=None):
        # [修复] 文档标"必填"但原实现允许 None（静默走 -999，IC 门控整条失效）。
        #   改为构造期明确报错：失败点应靠近根因，而不是在几十次评估后表现为恒定 -999。
        if future_returns is None:
            raise ValueError(
                'future_returns 必填 —— 它是 IC 门控与面板对齐校验（_assert_aligned）'
                '的唯一基准；若只需 Sharpe、不测 IC，请传与面板同形的收益 DataFrame')
        self.future_returns = future_returns
        self.returns = returns
        self.rebalance = rebalance
        self.allocator = allocator
        # 对齐基准：面板必须与未来收益行列完全一致（截面 IC 依赖列顺序）
        self._expected_shape = future_returns.shape if future_returns is not None else None

    def compute(self, factor_values: np.ndarray) -> float:
        raise NotImplementedError

    def _assert_aligned(self, factor_values: np.ndarray) -> None:
        """显式校验因子面板与未来收益行列对齐。

        面板第 t 行第 i 列必须对应 future_returns 第 t 行第 i 列，
        否则 _compute_daily_ics 的逐元素截面相关会静默错配。
        """
        if self._expected_shape is not None and factor_values.shape != self._expected_shape:
            raise ValueError(
                f'因子面板形状 {factor_values.shape} 与未来收益形状 '
                f'{self._expected_shape} 不对齐（列顺序必须一致），截面 IC 将错配')

    def _validate(self, factor_values: np.ndarray) -> bool:
        if np.all(np.isnan(factor_values)):
            return False
        if np.nanstd(factor_values) < 1e-10:
            return False
        return True


# IC 可信度门槛（**时间维度**，与截面宽度 N 正交）：
#   · 单日有效配对数 < 5   ⇒ 该日截面相关无统计意义，丢弃该日
#   · 有效 IC 天数   < 30  ⇒ 整段 IC 不可信，`_ic_gate` 直接否决（返回 False）
#     ——注意这不是"放行"：T 太短时任何 IC 门控都会失败，属于有意的保守取向。
_MIN_PAIRS_PER_DAY = 5
_MIN_VALID_IC_DAYS = 30


def _compute_daily_ics(factor_values: np.ndarray, future_returns: pd.DataFrame
                       ) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    """计算日频 IC 序列 + 有效日索引（门槛见上方两个模块常量）。"""
    T = factor_values.shape[0]
    daily_ics = []
    valid_indices = []
    for t in range(T):
        fv = factor_values[t, :]
        rv = future_returns.iloc[t].values
        mask = ~np.isnan(fv) & ~np.isnan(rv)
        if mask.sum() < _MIN_PAIRS_PER_DAY:
            continue
        corr = np.corrcoef(fv[mask], rv[mask])[0, 1]
        if not np.isnan(corr):
            daily_ics.append(corr)
            valid_indices.append(t)
    if len(daily_ics) < _MIN_VALID_IC_DAYS:
        return None, None
    return np.array(daily_ics), np.array(valid_indices, dtype=int)


logger = logging.getLogger(__name__)


class IndustryFitness(FitnessCalculator):
    """行业轮动自适应适应度

    根据截面宽度 N 自适应选择评估策略:
      N < 50:   IC统计量噪声大 → 跳过IC门控, 直接Pipeline Sharpe
      N 50~100: IC半可信       → 宽松IC门控 + Pipeline Sharpe
      N ≥ 100:  IC可信         → WQB风格门控 + Pipeline Sharpe

    Sharpe计算:
      直接复用 FacEngine.backtest(mode='fast')。
      调仓周期由 rebalance 参数控制, 默认月末。

    参数:
      future_returns: 未来收益 DataFrame(T, N)，IC 门控 + 对齐基准（必填）
      returns:        日收益率 DataFrame，Sharpe 回测用（若 None 则 Sharpe 判 -999）
      top_n:          选 Top N 个行业持有, 默认 3
      rebalance:      调仓频率, 默认 None(自动 'ME' 月末)
      allocator:      分配器, 默认 None(用 top_n 等权)
      min_hr:         IC门控HR阈值(N≥50时生效), 默认 0.5
      min_yearly:     IC门控分年度稳定性(N≥50时生效), 默认 0.5
      icir_threshold: IC门控绝对阈值(N≥100时生效), 默认 0.15
      fee_config:   交易费用配置, 默认 None(零费率，保持历史口径)
      risk_free_rate: Sharpe 无风险利率, 默认 0.02(保持历史口径)
    """

    def __init__(self, future_returns: pd.DataFrame,
                 returns: pd.DataFrame = None,
                 rebalance=None, allocator=None,
                 # Industry特有参数
                 top_n: int = 3,
                 min_hr: float = 0.5,
                 min_yearly: float = 0.5,
                 icir_threshold: float = 0.15,
                 fee_config: dict = None,
                 risk_free_rate: float = 0.02):
        super().__init__(future_returns, returns, rebalance, allocator)
        self.top_n = top_n
        self.min_hr = min_hr
        self.min_yearly = min_yearly
        self.icir_threshold = icir_threshold
        # [新增] 2026-11-16 口径显式化：尾部可选参数保持旧默认，不切换生产语义。
        self.fee_config = dict(fee_config) if fee_config is not None else None
        self.risk_free_rate = risk_free_rate

    def _pipeline_sharpe(self, factor_values: np.ndarray) -> float:
        """FacEngine fast Sharpe"""
        if self.returns is None:
            return -999.0

        T, N = factor_values.shape
        # [修复] returns 比面板小 ⇒ 原实现用 [:T]/[:N] 切片会静默错配（行/列错位），
        #   改为明确拒绝并返回 -999（与 FacEngine 失败同口径）。
        if self.returns.shape[0] < T or self.returns.shape[1] < N:
            logger.debug('_pipeline_sharpe: returns %s 小于面板 %s，拒绝回测',
                         self.returns.shape, factor_values.shape)
            return -999.0
        try:
            fv_df = pd.DataFrame(factor_values,
                                 index=self.returns.index[:T],
                                 columns=self.returns.columns[:N])
            rebalance = self.rebalance if self.rebalance is not None else 'ME'
            _top_n = getattr(self.allocator, 'top_n', self.top_n) if self.allocator is not None else self.top_n
            analyzer = FacEngine.backtest(fv_df, returns=self.returns,
                                           top_n=_top_n, rebalance=rebalance, mode='fast',
                                           fee_config=self.fee_config)
            # [新增] 2026-11-16 仅改 analyzer 实例；core 全局默认 rf 不动。
            analyzer.risk_free_rate = self.risk_free_rate
            return float(analyzer.sharpe_ratio())
        except Exception as e:
            logger.debug(f"IndustryFitness FacEngine Sharpe失败: {e}")
            return -999.0

    def _ic_gate(self, factor_values: np.ndarray, N: int) -> Tuple[bool, Dict[str, float]]:
        """IC门控(N ≥ 50时生效)

        返回: (pass, stats_dict)
        """
        daily_ics, valid_indices = _compute_daily_ics(factor_values, self.future_returns)

        if daily_ics is None:
            return False, {'icir': 0.0, 'hr': 0.0, 'yearly_stability': 0.0}

        ic_mean = float(np.mean(daily_ics))
        ic_std = float(np.std(daily_ics, ddof=1))
        icir = ic_mean / ic_std if ic_std > 1e-10 else 0.0
        hr = float(np.mean(daily_ics > 0))

        # 分年度稳定性
        yearly_stability = 0.5
        if (self.future_returns is not None and
                hasattr(self.future_returns, 'index') and
                hasattr(self.future_returns.index, 'year')):
            valid_years = np.asarray(self.future_returns.index[valid_indices].year)
            yearly_means = []
            for yr in sorted(set(valid_years)):
                yr_ics = daily_ics[valid_years == yr]
                if len(yr_ics) > 0:
                    yearly_means.append(float(np.mean(yr_ics)))
            if yearly_means:
                main_dir = np.sign(ic_mean)
                yearly_stability = float(np.mean(
                    [1.0 for ym in yearly_means if np.sign(ym) == main_dir]))

        stats = {'icir': icir, 'hr': hr, 'yearly_stability': yearly_stability}

        # 门控条件(根据N自适应)
        if N >= 100:
            # IC可信: WQB风格严格门控
            if abs(icir) < self.icir_threshold:
                return False, stats
            if hr < self.min_hr:
                return False, stats
            if yearly_stability < self.min_yearly:
                return False, stats
        elif N >= 50:
            # IC半可信: 只卡HR(方向稳定性), 放宽ICIR
            if hr < self.min_hr:
                return False, stats
            # 宽松档固定 0.4（**不读** min_yearly：该参数只在严格档 N>=100 生效）
            if yearly_stability < 0.4:
                return False, stats
        else:
            # N < 50: IC不可信, 跳过门控
            pass

        return True, stats

    def compute_report(self, factor_values: np.ndarray) -> FitnessReport:
        """主入口: 自适应评估（多指标版，契约3 compute_report）

        [新增] 2026-08-25 从 compute() 重构：保留所有中间指标到 meta，
        供诊断（为什么被拒）/报告/多样性消费。compute() 内部调本方法取 .score。

        meta 约定键:
          N / valid / icir / hr / yearly_stability / ic_gate_passed / sharpe
          fee_config / risk_free_rate（所有返回路径均记录评估口径）

        N < 50:   废因子过滤 → 快速Sharpe
        N 50~100: IC门控(宽松) → 快速Sharpe
        N ≥ 100:  IC门控(严格) → 快速Sharpe

        注意: factor_values 必须与 future_returns 行列对齐（开头显式校验）。
        """
        self._assert_aligned(factor_values)

        # [新增] 2026-11-16 失败与门控拒绝路径同样保留口径，避免报告只记成功样本。
        caliber_meta = {
            'fee_config': (dict(self.fee_config)
                           if self.fee_config is not None else None),
            'risk_free_rate': self.risk_free_rate,
        }
        if not self._validate(factor_values):
            return FitnessReport(score=-999.0,
                                 meta={**caliber_meta, 'valid': False})

        N = factor_values.shape[1]
        meta = {**caliber_meta, 'N': N, 'valid': True}

        # IC门控(N ≥ 50时)
        if N >= 50:
            passed, stats = self._ic_gate(factor_values, N)
            meta.update(stats)  # icir / hr / yearly_stability
            meta['ic_gate_passed'] = passed
            if not passed:
                return FitnessReport(score=-999.0, meta=meta)

        # Pipeline Sharpe
        try:
            sharpe = self._pipeline_sharpe(factor_values)
        except Exception as e:
            logger.debug(f"IndustryFitness 快速Sharpe失败: {e}")
            sharpe = -999.0
        meta['sharpe'] = sharpe
        return FitnessReport(score=sharpe, meta=meta)

    def compute(self, factor_values: np.ndarray) -> float:
        """主入口: 自适应评估（单指标版，契约3 compute）

        [重构] 2026-08-25 内部调 compute_report 取 .score，避免重复计算。
        引擎只消费 float，多指标在 compute_report 里。
        """
        return self.compute_report(factor_values).score

    @property
    def mode_label(self) -> str:
        """当前评估模式标签（N 取数据集的截面宽度）"""
        N = self._expected_shape[1] if self._expected_shape is not None else 0
        if N >= 100:
            return f"INDUSTRY[strict](N={N})"
        elif N >= 50:
            return f"INDUSTRY[loose](N={N})"
        else:
            return f"INDUSTRY[sharpe_only](N={N})"

    def batch_evaluate(self, factor_dict: Dict[str, np.ndarray],
                       dates=None, returns=None) -> pd.DataFrame:
        """批量评估多个因子, 返回评估表

        Args:
            factor_dict: {因子名: (T, N) ndarray}
            dates: 日期索引(可选, 默认用 self.returns.index)
            returns: 收益率(可选, 默认用 self.returns)

        Returns:
            DataFrame: 每行一个因子, 列=评估指标
        """
        if returns is None:
            returns = self.returns
        if dates is None:
            dates = returns.index if returns is not None else None

        rows = []
        for name, fv in factor_dict.items():
            # 形状过滤：只评估与数据集对齐的因子
            if self._expected_shape is not None and fv.shape != self._expected_shape:
                continue

            row = {'name': name}

            # IC统计
            daily_ics, valid_indices = _compute_daily_ics(fv, self.future_returns)
            if daily_ics is not None:
                ic_mean = float(np.mean(daily_ics))
                ic_std = float(np.std(daily_ics, ddof=1))
                row['ic_mean'] = ic_mean
                row['icir'] = ic_mean / ic_std if ic_std > 1e-10 else 0.0
                row['hr'] = float(np.mean(daily_ics > 0))

                # 分年度
                if (self.future_returns is not None and
                        hasattr(self.future_returns, 'index') and
                        hasattr(self.future_returns.index, 'year')):
                    valid_years = np.asarray(self.future_returns.index[valid_indices].year)
                    yearly_means = []
                    for yr in sorted(set(valid_years)):
                        yr_ics = daily_ics[valid_years == yr]
                        if len(yr_ics) > 0:
                            yearly_means.append(float(np.mean(yr_ics)))
                    if yearly_means:
                        main_dir = np.sign(ic_mean)
                        row['yearly_stability'] = float(np.mean(
                            [1.0 for ym in yearly_means if np.sign(ym) == main_dir]))

            row['quick_sharpe'] = self._pipeline_sharpe(fv)

            rows.append(row)

        return pd.DataFrame(rows).sort_values('quick_sharpe', ascending=False)
