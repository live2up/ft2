# -*- coding: utf-8 -*-
"""
utils/ast/v2/functions.py — 原语计算实现（numba 纯计算，128 函数）
=============================================================================
[恢复] 2026-10-06 — 本文件自 git 历史恢复（b5ba369^ = 2026-10-04 删除前最后版本），
  目的：让 v2 自我封闭，不再依赖 utils/ast/core 的共享内核。
  原因：core 层随 v3 一同演进（新增原语 / 内核优化会连带改变 v2 冻结层行为），
        恢复后 v2 与 v3 的演进彻底解耦（v2 保持冻结，core 可自由演进）。
  代价（知情接受）：内核出现两份（本文件 + utils/ast/core/functions.py）；
        分家时两者**代码区逐字节一致**（核对件 tmp/check_v2_kernel_restore.py），
        此后 core 侧的内核改动**不会**自动进入本文件 —— 要同步须显式决策。
  护栏：v2↔v3 求值逐位一致仍由 utils/ast/v3/regression_test.py 的 parity 组守护。
  迁移：本次同步把 v2/{registry,dsl,regression_test}.py 的 core 导入改回 `.functions`。
ast v2 架构总览（★ = 本文件；[N] = 层号，与调用顺序无关）

  求值链（消费方只认链首）
    消费方 factor.v6 / signals.v5 / GP / MCTS
      │ 只经顶层契约面 utils.ast.v2 import
      ▼
    [0] runtime        门面：eval_panel — 政策收口与维度路由
      ▼
    [3] resolver      编排：cs_* 嵌套解算（双路径 A/B）
      ▼
    [1] dsl           语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry      注册：FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
      ▼
    [2] functions   ★  计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions  描述表：register 时兜底合并

  ★ 本层的双向关系：
    向下  无依赖（纯计算，不认识 AST、不读注册表）
    向上  registry 注册时取本层实现；dsl 求值时按名调用本层函数

=============================================================================
【一】架构结构 —— 第 [2] 层：计算（与 registry / descriptions 同层）
  结构位置    求值链最底层，唯一允许出现 @njit 的地方
  上游依赖  无（numpy / numba / ta-lib / scipy 之外零内部依赖）
  下游被依赖  registry（注册时引用实现）· dsl（Call 分支按名调用）
  同层分工    registry = 登记与自洽 · descriptions = 说得清 · ★functions = 算得出
  本层职责    只做数值计算：numpy 数组进 → numpy 数组出。表达式怎么解析、结果
              怎么排名，都在上游三层
  边界与注意
    · **1D in / 1D out 是主约定，cs_* 与 granger_f 例外**（需整块 2D 面板）
      —— 上游 resolver 按此分流（路径 A 逐列 / 路径 B 面板）
    · 冷启动 NaN 是规范的一部分（前 w-1 期 NaN，不是 0）；停牌 NaN 有三种政策
      （忽略/透传/断链），各函数族已文档化，改动前先看该函数 docstring
    · 128 个函数里仍有 8 个纯 Python 未 numba 化；`_rolling` / `_expanding`
      两个通用 helper 自 Phase 1a/1b 后零调用方

=============================================================================
【二】函数结构关系 —— 9 个模块段（无横向依赖，只被 registry 注册）
  模块一 内部工具      _safe_div 等 1D 安全垫片；_validate_window 窗口守卫
                       （[对齐] 2026-10-04 与注册层 window 规则同口径：d≥1 整数
                       + 有限性 + bool 拒；本函数只防「绕过注册表直调 functions」
                       的路径——常规表达式/GP 路径由 registry 注册期包装器统一
                       拦截，P2-38① 窗口族漏校验已收口，勿再逐函数手写守卫）
      ▼
  模块二 numba 核心    @njit 时序内核（_ts_*_core 等）—— 性能与数值口径的根，
                       闭式改写必须逐位一致
      ▼
  ┌────────────── 对外注册的全部实现，按语义分族 ──────────────┐
  │ 模块三 ts_*         时序：滚动窗口，只用历史（无前视偏差）   │
  │ 模块四 expanding_*   扩张统计：起始→当前，无固定窗口         │
  │ 模块五 cs_*         截面：每日跨品种，**输入 2D 面板**       │
  │ 模块六 数学         逐元素安全运算（log/abs/max…）          │
  │ 模块七 信号         状态型信号                             │
  │ 模块八 特征         _feature_*（ta-lib 包装 rsi/atr/ema…）  │
  │ 模块九 诊断         granger_f（diagnostic，三条封死路径）   │
  └────────────────────────────────────────────────────────────┘

  调用方向：模块三/四 → 模块二内核；模块五独立走 2D；模块八 → ta-lib；
            模块六/七 纯 numpy
═══════════════════════════════════════════════════════════════
命名规范 (对齐 WQ101 行业标准)

═══════════════════════════════════════════════════════════════
命名规范 (对齐 WQ101 行业标准)

  ◆ 函数命名 (snake_case, 小写 + 前缀)
    前缀约定:
      ts_       → Time Series (窗口滚动, 只用历史数据)
      reg_      → 双变量滚动线性回归 y~x (reg_slope/reg_resid 等)
      cs_       → Cross Sectional (截面统计, 需完整 2D 面板)
      expanding_→ 扩展窗口 (起始→当前, 无固定窗口)
      无前缀    → 逐元素数学 / talib 特征 / 信号

    回归函数命名区分:
      reg_*(y, x, d)  → 双变量 y~x 回归 (如 CLOSE~VOLUME)
      ts_*(x, w)      → 单变量 x~t 趋势回归 (如 CLOSE~time)

    回归后缀统一 (统计学标准缩写):
      slope      = 斜率
      intercept  = 截距
      resid      = residual (残差)     [删除] 2026-09-14 移除 ts_resi 别名
      predict    = 预测值
      rsq        = R-squared (R²)      [删除] 2026-09-14 移除 ts_rsquare 别名

    参数约定:
      窗口: d         (对齐 WQ101, 非 w=window)
      输入: x, y      (单变量 x, 双变量 x,y)
      可选: 有默认值   (如 cs_scale(x, scale=1.0))

    [删除] 2026-09-29 P2-N7: 旧 WQ101 短名别名段 (corr/roc/kurt) 同步移除。
            该批别名已于 2026-09-14 硬删除 (见本头 L10-12), 正文描述随之过期。

  ◆ 变量 vs 函数同名 (设计如此, 互补而非冲突):
      函数: rsi(CLOSE, 14)     → 实时算, 参数灵活
      变量: ts_rank(RSI_14, 60) → 预计算, 性能优先

  ◆ 统计量约定 (对齐 WQ101 / GT191, 主流实现 pandas/scipy)
    ddof=1 (样本):   ts_std, ts_cov, cs_zscore, cs_winsorize
    ddof=0 (总体):   ts_skew, ts_kurt (偏度/峰度的 z-score 用总体方差, 然后施加 Fisher-Pearson 样本修正, 对齐 pandas rolling().skew()/.kurt())
    NaN 处理:        NaN = 缺失数据应忽略, 使用 nan* 版本函数
                     (nanmean/nanmax/nanargmax 等)
    cs_rank 并列:    competition ranking (method='min'), 见 SciPy rankdata 文档

原则:
  - 所有滚动窗口只用历史数据（无前向偏差）
  - 冷启动保护：前 window-1 天返回 NaN
  - 1D 数组输入, 1D 数组输出 (由上层逐列调用实现 2D 面板)

═══════════════════════════════════════════════════════════════
现有函数清单 (按分类; 条目总数以 FUNC_REGISTRY 实测为准, 不写死数字)
    [修复] 2026-09-29 P2-N7: 原写 "94 个", 实测 90, 与头 L8 自相矛盾

  ┌─ 内部工具 (3)
  │  _rolling / _expanding / _persist

  ├─ 时序 ts_ (31 + 1 lambda = 32 条目)
  │  基础:      mean / std / sum / max / min / median
  │  周期:      delta / delay / roc
  │  统计:      rank / zscore / scale / quantile / av_diff
  │             var(λ) / decay_linear / product
  │  相关:      corr / cov / autocorr
  │  持续性:    step
  │  形态:      hump
  │  分布形状:  skew / kurt / argmax / argmin
  │  x~t趋势:   slope / resid / rsq / intercept / predict
  │  自回归:    ar_resid
  │  [y~x回归]  reg_slope / reg_intercept / reg_resid
  │             reg_predict / reg_rsq (均调用 regression 双变量内核)
  │             [修复] 2026-09-29 P2-N7: 原列 ts_reg_* 为幽灵名 (实测不在注册表)

  ├─ 扩张 expanding_ (4)
  │  expanding_mean / expanding_median / expanding_std / expanding_percentile

  ├─ 截面 cs_ (6)
  │  cs_rank / cs_zscore / cs_scale / cs_winsorize
  │  cs_normalize / cs_quantile

  ├─ 数学 (18)
  │  基础:      abs / log / sqrt / sign / exp / max / min / logret
  │  三角函数:  sin / cos
  │  激活:      tanh / sigmoid / relu / softsign
  │  钟形族:    gauss / p4
  │  自定义:    signed_power / square_sigmoid

  ├─ 信号 (1)
  │  persist

  ├─ 统计检验 stat_ (1) — [新增] 2026-09-14, 不进 GP 默认搜索池
  │  granger_f(x, y, d, lag)  滚动 Granger 因果 F 检验 → -log10(p)
  │                           (方向 x→y; 诊断层工具, 非信号生成器)

  ├─ 特征 ta-lib (21)
  │  趋势:      ema / wma / dema / kama / trima / tsf / linearreg
  │  波动:      atr / atr_sma / natr / stddev / var / hv / bb_width
  │  动量:      rsi / macd / adx / cci
  │  量比:      vol_ratio / amt_ratio
  │  平滑:      wilder_smooth

  ├─ WQ别名 (3) — 已删除: corr / roc / kurt → ts_corr / ts_roc / ts_kurt
  │
  ├─ 旧名别名 (4) — [删除] 2026-09-14 (迁移指引见 registry.py "旧名别名" 段)
  │  ts_resi                → ts_resid     ts_rsquare             → ts_rsq
  │  ts_regression_residual → reg_resid    ts_logret              → logret

  └─ 注册 (2)
     register_function / unregister_function

═══════════════════════════════════════════════════════════════
潜在扩展函数 (按优先级, 从 WQ101/GT191/Alpha158 需求整理)

  ★ P0 — 逻辑/条件 (无此算子会导致表达式级功能缺失)
    is_nan(x)                    → 判断 NaN (当前用 `x != x` 替代, 不直观)
    if_else(cond, a, b)         → 条件选择 (当前用 cond*a+(1-cond)*b 替代, 欠明确)
    ts_last(x, d)               → 取窗口内最后一个有效值 (等价延迟, 语义清晰)
    ts_count_nans(x, d)         → 窗口内 NaN 计数 (诊断缺失率)

  ★ P1 — 组别运算 (31行业/个股级需要)
    group_rank(x, group)        → 组内排名 (替代 cs_rank 后加行业层)
    group_zscore(x, group)      → 组内标准化
    group_mean(x, group)        → 组内均值 (去行业均值 = 行业中性化)
    group_neutralize(x, group)   → 行业中性化

  ★ P2 — 时序辅助 (提升表达力)
    ts_step(x, d)               → 窗口内是否从未为 0 (持久性检测)
    ts_backfill(x, d)           → 前向填充 NaN (数据修复)
    ts_hump(x, d)               → 窗口内是否中间高两端低 (驼峰检测)
    ts_kth_element(x, d, k)     → 窗口内第 k 大/小值 (稳健极值)

  ★ P3 — 高级统计 (特定策略需求)
    ts_hurst(x, d)              → Hurst 指数 (均值回归/趋势检测)
    ts_entropy(x, d)            → 样本熵/近似熵 (复杂度测量)
    ts_dcorr(x, y, d)           → 距离相关性 (非线性相关性)
    ts_variance_ratio(x, d, k)  → 方差比检验 (随机游走检测)
    cs_winsorize_quantile(x, l, u) → 分位数截尾 (现行 std 版外的新变体)

  ★ P4 — 变换/向量 (低优先级)
    bucket(x, n)                → 连续值分箱 (截面离散化)
    vec_sum(x) / vec_avg(x)     → 向量归约 (替代 ts_sum 的语义更明确)
    trade_when(cond, expr)      → 条件触发执行 (状态机逻辑)

═══════════════════════════════════════════════════════════════
公共模式 / 可复用抽象

  # 防除零模式 (6处: ts_roc/ts_zscore/ts_scale/cs_zscore/cs_scale/regression)
  result = value / divisor if divisor > 1e-10 else 0.0

  # NaN过滤模式 (7处: ts_product/regression/ts_resid/
  #                  ts_decay_linear/ts_scale/cs_zscore/cs_scale/cs_winsorize)
  valid = ~np.isnan(arr)
  # 当前分散在各函数中, 未来可抽为 _nan_filter(seg, min_valid=1) 辅助函数

  # 防除零+NaN (可抽公共函数, 暂时分散):
  def _safe_div(num, den, fallback=0.0, eps=1e-10):
      return num / den if abs(den) > eps else fallback

═══════════════════════════════════════════════════════════════
[重构] 2026-06-22 从 registry.py 拆分, 独立为 functions.py
[修正] 2026-06-25 cs_rank→min排名, ts_*→nan*版, 对齐WQ标准
[重构] 2026-07-06 ts_*/cs_* 函数用 numba @njit 加速, _rolling 作为 fallback 保留
═══════════════════════════════════════════════════════════════
"""
import inspect
import warnings

import numpy as np
import talib
from dataclasses import dataclass, field
from numba import njit
from typing import Any, Callable, Dict, List, Optional, Union


# ============================================================
# 模块一: 内部工具函数 (1D 安全防护)
# ============================================================

def _rolling(x: np.ndarray, window: int, func, *a, **kw):
    """[修复] 2026-06-22 加 2D 防护: 时序函数只接受 1D, 误传 2D 会静默错误

    设计选择: 不过滤 NaN, 由各 func 自行处理 (各函数语义不同: nanmean/argmax 等)
    调用方约定: func 应使用 nan 安全版本 (np.nanmean, np.nanmax 等)
    [对齐] WQ标准: NaN=缺失数据应忽略, 不应污染窗口"""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError(
            f"_rolling 只接受 1D 数组, 收到 {x.ndim}D shape={x.shape}。"
            f"2D 面板需逐列调用。"
        )
    r = np.full_like(x, np.nan)
    for i in range(window - 1, len(x)):
        r[i] = func(x[i - window + 1 : i + 1], *a, **kw)
    return r


def _expanding(x: np.ndarray, func, min_p: int = 20, *a, **kw):
    """扩展窗口计算，自动跳过 NaN（与 v3 _expanding_mean 语义一致）

    [修复] 2026-06-22 加 2D 防护
    [修正] 2026-09-29 P3-N14: min_p 实为「输出起始位置」——前 min_p-1 期
      不输出; 此后只要有 >=1 个有效值即输出 (此前 descriptions 旧述为
      "最少样本数", 语义不符: 有效值不足 min_p 个时依然会输出)。"""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError(
            f"_expanding 只接受 1D 数组, 收到 {x.ndim}D shape={x.shape}。"
            f"2D 面板需逐列调用。"
        )
    r = np.full_like(x, np.nan)
    for i in range(min_p - 1, len(x)):
        valid = x[:i + 1]
        valid = valid[~np.isnan(valid)]
        if len(valid) > 0:
            r[i] = func(valid, *a, **kw)
    return r


@njit(cache=True)
def _persist_core(x, n):
    """滑窗「是否全部 > 0」(窗口内 NaN 忽略)。

    [优化] 2026-09-30 原 Python 逐窗循环 (每窗一次掩码 + 一次压缩分配)
           → numba 滑窗最小值。**逐位一致**: 全程只有比较运算、无浮点累加,
           9 组用例 (干净/前导/中段/尾部/全 NaN/常量/含 0/短序列) max|diff|=0
           且 bit 全等。实测 T=1200 加速 ~43x。
    """
    ln = len(x)
    r = np.full(ln, np.nan)
    for i in range(n - 1, ln):
        mn = np.inf
        any_valid = False
        for j in range(i - n + 1, i + 1):
            v = x[j]
            if not np.isnan(v):
                any_valid = True
                if v < mn:
                    mn = v
        # 全 NaN 窗口 → NaN (对齐 ts_step); 否则最小值 >0 即 1.0
        if any_valid:
            r[i] = 1.0 if mn > 0.0 else 0.0
    return r


def _persist(x: np.ndarray, n: int) -> np.ndarray:
    """[修复] 2026-06-22 加 2D 防护
    [修复] 2026-09-29 P2-N8: NaN 语义对齐 ts_step —— 窗口内 NaN 忽略,
      冷启动期与全 NaN 窗口输出 NaN (原为 0.0)。
      旧实现 `s = x > 0` (NaN > 0 = False) 使停牌日在 `persist(...) > 0`
      阈值判断中伪装成"持续性中断"的 0.0 有效信号, 与 _ts_step_core 的
      NaN 忽略语义相反; 冷启动期亦由 full_like(0.0) 伪装。
      属"静默算错 → 正确"修复: 含 persist 的历史表达式在停牌数据上的
      数值会变, 版本切点 2026-09-29。
    [核实] 2026-09-30 TA-Lib **无对应导出**: 无 PERSIST/CONSECUTIVE 类函数。
           只能自实现, 本次改 numba 加速 (逐位一致)。
    [优化] 2026-09-30 n>=1 走 numba _persist_core (逐位一致)。n<1 仍走原
      循环 —— P2-5 记录的负索引回绕行为**刻意不在本次优化中改变**。
    """
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError(
            f"_persist 只接受 1D 数组, 收到 {x.ndim}D shape={x.shape}。"
            f"2D 面板需逐列调用。"
        )
    if n >= 1:
        return _persist_core(x, int(n))
    # [保留] n<1 的历史行为 (P2-5), 未修复
    r = np.full(len(x), np.nan)
    for i in range(n - 1, len(x)):
        win = x[i - n + 1 : i + 1]
        valid = win[~np.isnan(win)]
        if valid.size == 0:
            continue  # 全 NaN 窗口 → NaN (对齐 ts_step)
        r[i] = 1.0 if np.all(valid > 0) else 0.0
    return r


# [修复] 2026-07-06 窗口参数校验: d<1 时 range(d-1, n) 会从 -1 开始, 静默污染末元素
# [调整] 2026-10-04 P1-17: 与 registry._validate_scalar_param 的 'window' 规则
#   对齐 —— 非有限（NaN/±inf，旧 int(nan)/int(inf) 报错信息混乱或 OverflowError）、
#   非整数等值（旧 int(20.5) 静默截断为 20）一律 ValueError。本函数是内核层防线，
#   注册包装器（DSL/GP/LLM 主路径）之外的**直调 functions 模块**路径走这里，
#   两条入口同一语义，不留"直调能截断、经注册表不能"的分叉。
def _validate_window(d, name):
    """校验窗口参数：有限实数 + 整数等值 + ≥1，返回 int(d)。"""
    if isinstance(d, bool) or not isinstance(d, (int, float, np.integer, np.floating)):
        raise ValueError(
            f"窗口参数 d={d!r} 无效, 必须是数值标量 (函数: {name})"
        )
    fv = float(d)
    if not np.isfinite(fv):
        raise ValueError(
            f"窗口参数 d={d!r} 无效, NaN/±inf 不允许 (函数: {name})"
        )
    if fv != int(fv):
        raise ValueError(
            f"窗口参数 d={d!r} 无效, 必须是整数（不再静默截断小数）(函数: {name})"
        )
    d_int = int(fv)
    if d_int < 1:
        raise ValueError(
            f"窗口参数 d={d} 无效, 必须 >= 1 (函数: {name})"
        )
    return d_int


# ============================================================
# 模块二: numba @njit 核心函数
# 所有 ts_*/cs_* 的计算逻辑在此实现, 上层 ts_* 为薄包装
# NaN 处理: 跳过窗口内 NaN, 全 NaN 返回 NaN (ts_resid 返回 0.0)
# ============================================================

@njit(cache=True)
def _ts_mean_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动均值, 跳过 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                cnt += 1
        if cnt > 0:
            r[i] = s / cnt
    return r


@njit(cache=True)
def _ts_std_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动标准差 (ddof=1), 跳过 NaN, count<2 返回 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                sq += x[j] * x[j]
                cnt += 1
        if cnt >= 2:
            mean = s / cnt
            var = (sq - cnt * mean * mean) / (cnt - 1)
            if var < 0.0:
                var = 0.0
            r[i] = np.sqrt(var)
    return r


@njit(cache=True)
def _ts_sum_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动求和, 跳过 NaN, 全 NaN 返回 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                cnt += 1
        if cnt > 0:
            r[i] = s
    return r


@njit(cache=True)
def _ts_max_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动最大值, 跳过 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        m = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                if cnt == 0 or x[j] > m:
                    m = x[j]
                cnt += 1
        if cnt > 0:
            r[i] = m
    return r


@njit(cache=True)
def _ts_min_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动最小值, 跳过 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        m = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                if cnt == 0 or x[j] < m:
                    m = x[j]
                cnt += 1
        if cnt > 0:
            r[i] = m
    return r


@njit(cache=True)
def _ts_median_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动中位数, 收集有效值后排序取中位
    [修复] 2026-07-17 P2-7/P3-6: 预分配 buf, 单遍收集+计数, 消除内层分配和双重遍历"""
    n = len(x)
    r = np.full(n, np.nan)
    buf = np.empty(d)  # [修复] P2-7: 预分配, 内层复用
    for i in range(d - 1, n):
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                buf[cnt] = x[j]
                cnt += 1
        if cnt > 0:
            sorted_v = np.sort(buf[:cnt])
            mid = cnt // 2
            if cnt % 2 == 1:
                r[i] = sorted_v[mid]
            else:
                r[i] = (sorted_v[mid - 1] + sorted_v[mid]) / 2.0
    return r


@njit(cache=True)
def _ts_rank_core(x, d):
    """滚动排名: 当前值 x[i] 在窗口内的归一化排名 [1/cnt, 1]。

    算法: 收集窗口内有效值 → 排序 → searchsorted 定位 x[i] → (pos+1)/cnt
    返回: 值域 [1/cnt, 1], 冷启动/NaN 返回 NaN
    [对齐] WQ101 ts_rank(x,d): 当前值在窗口内的排名位置, 归一化到 (0,1]
    [分歧] ft2 输出范围 (0, 1], 最低得 1/cnt 而非 0。这是为避免 0 值被下游算子
           静默忽略, 保留最小区分度。对相对排名无影响。
    [重构] 2026-07-06 numba @njit 加速
    [修复] 2026-07-06 当前值 x[i] 为 NaN 时返回 NaN (原用 valid[cnt-1] 返回过期排名, 污染截面)
    [修复] 2026-07-17 P2-7/P3-6: 预分配 buf, 单遍收集+计数, 消除内层分配和双重遍历"""
    n = len(x)
    r = np.full(n, np.nan)
    buf = np.empty(d)  # [修复] P2-7: 预分配, 内层复用
    for i in range(d - 1, n):
        # [修复] 当前值为 NaN 时无法计算排名, 保持 NaN
        if np.isnan(x[i]):
            continue
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                buf[cnt] = x[j]
                cnt += 1
        if cnt > 0:
            sorted_v = np.sort(buf[:cnt])
            # [修复] 用 x[i] (当前值) 而非 valid[cnt-1] (最后有效值)
            pos = np.searchsorted(sorted_v, x[i])
            r[i] = (pos + 1) / cnt
    return r


@njit(cache=True)
def _ts_argmax_core(x, d):
    """滚动窗口最大值位置: 返回最大值距今天数。

    算法: 遍历窗口 [i-d+1, i], 记录最大值及其索引 → i - best_idx
    返回: 值域 [0, d-1], 0=当前日出现最大值, d-1=最远日出现最大值
    冷启动/全 NaN 窗口返回 NaN
    [对齐] WQ101 ts_argmax(x,d): 返回窗口内最大值位置。ft2 采用距今天数 (0=当前)，
            比 WQ101/DolphinDB 的 0=最旧约定更直观，使用时注意方向相反。
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        best_val = 0.0
        best_idx = -1
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                if cnt == 0 or x[j] > best_val:
                    best_val = x[j]
                    best_idx = j
                cnt += 1
        if cnt > 0:
            r[i] = i - best_idx
    return r


@njit(cache=True)
def _ts_argmin_core(x, d):
    """滚动窗口最小值位置: 返回最小值距今天数。

    算法: 遍历窗口 [i-d+1, i], 记录最小值及其索引 → i - best_idx
    返回: 值域 [0, d-1], 0=当前日出现最小值, d-1=最远日出现最小值
    冷启动/全 NaN 窗口返回 NaN
    [对齐] WQ101 ts_argmin(x,d): 返回窗口内最小值位置。ft2 采用距今天数 (0=当前)，
            比 WQ101/DolphinDB 的 0=最旧约定更直观，使用时注意方向相反。
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        best_val = 0.0
        best_idx = -1
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                if cnt == 0 or x[j] < best_val:
                    best_val = x[j]
                    best_idx = j
                cnt += 1
        if cnt > 0:
            r[i] = i - best_idx
    return r


@njit(cache=True)
def _ts_corr_core(x, y, d):
    """滚动 Pearson 相关系数: cov(x,y) / (std_x * std_y)。

    算法: 同时跳过 x/y 的 NaN → 计算样本协方差和方差 (ddof=1) → 相关系数
    返回: 值域 [-1, 1], 有效值<3 或 std_x/std_y≈0 时返回 NaN
    [对齐] WQ101 correlation(x,y,d): Pearson 相关系数, ddof=1, 跳过 NaN
    [重构] 2026-07-06 numba @njit 加速
    [修复] 2026-07-06 std≈0 时返回 NaN (原 0.0 与 ts_zscore 不一致, 掩盖无法计算的事实)"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        sx = 0.0
        sy = 0.0
        sxy = 0.0
        sxx = 0.0
        syy = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not (np.isnan(x[j]) or np.isnan(y[j])):
                sx += x[j]
                sy += y[j]
                sxy += x[j] * y[j]
                sxx += x[j] * x[j]
                syy += y[j] * y[j]
                cnt += 1
        if cnt >= 3:
            mx = sx / cnt
            my = sy / cnt
            cov_xy = (sxy - cnt * mx * my) / (cnt - 1)
            var_x = (sxx - cnt * mx * mx) / (cnt - 1)
            var_y = (syy - cnt * my * my) / (cnt - 1)
            if var_x < 0.0:
                var_x = 0.0
            if var_y < 0.0:
                var_y = 0.0
            std_x = np.sqrt(var_x)
            std_y = np.sqrt(var_y)
            # [修复] std≈0 时保持 NaN (原 r[i]=0.0 与 ts_zscore 不一致)
            if std_x > 1e-10 and std_y > 1e-10:
                r[i] = cov_xy / (std_x * std_y)
    return r


@njit(cache=True)
def _ts_cov_core(x, y, d):
    """滚动样本协方差: cov(x,y) = Σ((x-mean_x)*(y-mean_y)) / (n-1)。

    算法: 同时跳过 x/y 的 NaN → 计算样本协方差 (ddof=1)
    返回: 值域无界, 有效值<3 返回 NaN
    [对齐] WQ101 covariance(x,y,d): 样本协方差, ddof=1, 跳过 NaN
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        sx = 0.0
        sy = 0.0
        sxy = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not (np.isnan(x[j]) or np.isnan(y[j])):
                sx += x[j]
                sy += y[j]
                sxy += x[j] * y[j]
                cnt += 1
        if cnt >= 3:
            mx = sx / cnt
            my = sy / cnt
            cov_xy = (sxy - cnt * mx * my) / (cnt - 1)
            r[i] = cov_xy
    return r


@njit(cache=True)
def _ts_skew_core(x, d):
    """样本偏度 (Fisher-Pearson): 衡量分布不对称程度。

    算法: 总体偏度 g1 = m3/m2^1.5 → Fisher-Pearson 样本修正 G1 = g1 * sqrt(n*(n-1))/(n-2)
    返回: 值域无界, 有效值<3 返回 NaN
    [对齐] pandas/scipy skew(bias=False): Fisher-Pearson 样本偏度
    [说明] m2/m3 均用总体矩 (分母 cnt, ddof=0), 这是偏度/峰度标准定义的要求,
           与 ts_std (ddof=1) 的差异是统计量定义不同, 非不一致。
    [修复] 2026-07-06 统一为 Fisher-Pearson 样本修正"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                sq += x[j] * x[j]
                cnt += 1
        if cnt >= 3:
            mean = s / cnt
            # 总体方差 ddof=0 (m2 需与 m3/m4 分母一致)
            m2 = (sq - cnt * mean * mean) / cnt
            if m2 < 0.0:
                m2 = 0.0
            std = np.sqrt(m2)
            if std > 1e-10:
                m3 = 0.0
                for j in range(i - d + 1, i + 1):
                    if not np.isnan(x[j]):
                        z = (x[j] - mean) / std
                        m3 += z * z * z
                # 总体偏度 → Fisher-Pearson 样本偏度修正
                g1 = m3 / cnt
                r[i] = g1 * np.sqrt(cnt * (cnt - 1)) / (cnt - 2)
    return r


@njit(cache=True)
def _ts_kurt_core(x, d):
    """样本超额峰度 (Fisher): 衡量分布尾重程度。

    算法: 总体超额峰度 g2 = m4/m2^2 - 3 → Fisher 样本修正 G2 = (n-1)/((n-2)(n-3)) * ((n+1)*g2+6)
    返回: 值域无界, 有效值<4 返回 NaN
    [对齐] pandas/scipy kurt(bias=False): Fisher 样本超额峰度 (正态分布=0)
    [说明] m2/m4 均用总体矩 (分母 cnt, ddof=0), 这是峰度标准定义的要求,
           与 ts_std (ddof=1) 的差异是统计量定义不同, 非不一致。
    [修复] 2026-07-06 统一为 Fisher 样本超额峰度修正"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                sq += x[j] * x[j]
                cnt += 1
        if cnt >= 4:
            mean = s / cnt
            # 总体方差 ddof=0 (m2 需与 m4 分母一致)
            m2 = (sq - cnt * mean * mean) / cnt
            if m2 < 0.0:
                m2 = 0.0
            std = np.sqrt(m2)
            if std > 1e-10:
                m4 = 0.0
                for j in range(i - d + 1, i + 1):
                    if not np.isnan(x[j]):
                        z = (x[j] - mean) / std
                        m4 += z * z * z * z
                # 总体超额峰度 → Fisher 样本超额峰度修正
                g2 = m4 / cnt - 3.0
                r[i] = ((cnt + 1) * g2 + 6) * (cnt - 1) / ((cnt - 2) * (cnt - 3))
    return r


@njit(cache=True)
def _ts_scale_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动缩放, x[i]/sum(|x|), sum_abs<=1e-10 返回 0"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += abs(x[j])
                cnt += 1
        if cnt > 0:
            if s > 1e-10:
                r[i] = x[i] / s
            else:
                r[i] = 0.0
    return r


@njit(cache=True)
def _ts_decay_linear_core(x, d):
    """线性衰减加权均值: 近期数据权重更高。

    算法: 窗口内按绝对时间位置分配权重 [1,2,...,d], 跳过 NaN 后加权平均
    返回: 加权均值, 全 NaN 窗口返回 NaN
    [对齐] WQ101 decay_linear(x,d): 线性时间加权, 近期权重高
    [修复] 2026-07-17 P2-1: 权重改为按绝对时间位置 j-(i-d+1)+1 分配,
           而非有效值出现顺序 k=1,2,...,cnt。窗口含 NaN 时对齐 WQ 语义。
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        wsum = 0.0
        wsum_x = 0.0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                # [修复] P2-1: 按绝对时间位置分配权重, 跳过 NaN 位置但保留时间间隔
                w = float(j - (i - d + 1) + 1)
                wsum += w
                wsum_x += x[j] * w
        if wsum > 0.0:
            r[i] = wsum_x / wsum
    return r


@njit(cache=True)
def _ts_product_core(x, d):
    """[重构] 2026-07-06 numba @njit 加速: 滚动乘积, 跳过 NaN, 全 NaN 返回 NaN"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        p = 1.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                p *= x[j]
                cnt += 1
        if cnt > 0:
            r[i] = p
    return r


@njit(cache=True)
def _ts_quantile_core(x, d, p):
    """滚动分位数值: 返回窗口内 p 分位数的值 (非排名)。

    算法: 收集有效值 → 排序 → nearest-rank 取 ceil(p*cnt)-1 位 (0-indexed)
    返回: 值域 [min, max], 有效值<1 返回 NaN
    [注意] WQ101 原始公式集无 ts_quantile 算子 (分位数由 rank/percentile 排名实现)
           本函数采用 nearest-rank 方法, 与 np.percentile linear 插值不同
    [修复] 2026-07-06 用 ceil(p*cnt)-1 替代 floor(p*cnt), 并限制范围
    [修复] 2026-07-17 P2-7/P3-6: 预分配 buf, 单遍收集+计数, 消除内层分配和双重遍历"""
    n = len(x)
    r = np.full(n, np.nan)
    buf = np.empty(d)  # [修复] P2-7: 预分配, 内层复用
    for i in range(d - 1, n):
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                buf[cnt] = x[j]
                cnt += 1
        if cnt > 0:
            # 排序取 nearest-rank (1-indexed: ceil(p*cnt), 转 0-indexed: -1)
            sorted_v = np.sort(buf[:cnt])
            # [修复] ceil(p*cnt)-1 替代 floor(p*cnt), 并限制范围
            idx = int(np.ceil(p * cnt)) - 1
            if idx < 0:
                idx = 0
            elif idx > cnt - 1:
                idx = cnt - 1
            r[i] = sorted_v[idx]
    return r


@njit(cache=True)
def _ts_zscore_core(x, d):
    """滚动 Z-score: (x[i] - mean) / std, 样本标准差 ddof=1。

    算法: 计算窗口均值和样本标准差 → (x[i] - mean) / std
    返回: 值域无界, std≈0 或冷启动返回 NaN
    [对齐] WQ101 无直接对应, ft2 扩展用于标准化
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                s += x[j]
                sq += x[j] * x[j]
                cnt += 1
        if cnt >= 2:
            mean = s / cnt
            var = (sq - cnt * mean * mean) / (cnt - 1)
            if var < 0.0:
                var = 0.0
            std = np.sqrt(var)
            if std > 1e-10:
                r[i] = (x[i] - mean) / std
    return r


@njit(cache=True)
def _ts_autocorr_core(x, lag, d):
    """滚动自相关系数: 序列 x 与其 lag 期延迟值在窗口 d 内的 Pearson 相关系数。

    算法: 收集窗口内 x[t] 和 x[t-lag] 都有效的配对 → 计算样本协方差和方差 (ddof=1) → 相关系数
    返回: 值域 [-1, 1], 有效配对<3 或 std≈0 返回 NaN
    [对齐] WQ101 无直接对应, ft2 扩展用于动量持续性检测
    [新增] 2026-07-10"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        sx = 0.0
        sy = 0.0
        sxy = 0.0
        sxx = 0.0
        syy = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            k = j - lag
            if k < 0:
                continue
            if not (np.isnan(x[j]) or np.isnan(x[k])):
                sx += x[j]
                sy += x[k]
                sxy += x[j] * x[k]
                sxx += x[j] * x[j]
                syy += x[k] * x[k]
                cnt += 1
        if cnt >= 3:
            mx = sx / cnt
            my = sy / cnt
            cov_xy = (sxy - cnt * mx * my) / (cnt - 1)
            var_x = (sxx - cnt * mx * mx) / (cnt - 1)
            var_y = (syy - cnt * my * my) / (cnt - 1)
            if var_x < 0.0:
                var_x = 0.0
            if var_y < 0.0:
                var_y = 0.0
            std_x = np.sqrt(var_x)
            std_y = np.sqrt(var_y)
            if std_x > 1e-10 and std_y > 1e-10:
                r[i] = cov_xy / (std_x * std_y)
    return r


@njit(cache=True)
def _ts_step_core(x, d):
    """窗口内符号持续性: 窗口内所有值是否都 >= 0 (从未翻转为负)。

    算法: 检查窗口 [i-d+1, i] 内所有非 NaN 值是否都 >= 0
    返回: 1.0 (全部 >= 0) 或 0.0 (出现 < 0), 冷启动/全 NaN 返回 NaN
    [对齐] WQ101 无直接对应, ft2 扩展用于趋势持续性检测
    [注意] 与 persist 不同: persist 是"连续满足条件的天数"(累计), ts_step 是"整个窗口内是否从未翻转"(二值)
    [新增] 2026-07-10"""
    n = len(x)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        all_nonneg = True
        has_valid = False
        for j in range(i - d + 1, i + 1):
            if not np.isnan(x[j]):
                has_valid = True
                if x[j] < 0:
                    all_nonneg = False
                    break
        if has_valid:
            r[i] = 1.0 if all_nonneg else 0.0
    return r


@njit(cache=True)
def _ts_hump_core(x, d):
    """窗口内驼峰检测: 是否中间高两端低 (先涨后跌形态)。

    算法: 检查窗口 [i-d+1, i] 内最大值位置是否在中间区域 [d*0.3, d*0.7],
          且最大值 > 窗口起始值 且 最大值 > 窗口结束值
    返回: 1.0 (驼峰形态) 或 0.0 (非驼峰), 冷启动/全 NaN 返回 NaN
    [对齐] WQ101 无直接对应, ft2 扩展用于形态检测
    [注意] 与 persist 不同: persist 检测同向持续性, ts_hump 检测先涨后跌的倒 U 形态
    [新增] 2026-07-10"""
    n = len(x)
    r = np.full(n, np.nan)
    lo = int(d * 0.3)
    hi = int(d * 0.7)
    for i in range(d - 1, n):
        window = x[i - d + 1: i + 1]
        # 找最大值及其位置
        max_val = 0.0
        max_idx = 0
        valid_cnt = 0
        for j in range(d):
            if not np.isnan(window[j]):
                valid_cnt += 1
                if valid_cnt == 1 or window[j] > max_val:
                    max_val = window[j]
                    max_idx = j
        if valid_cnt < 3:
            continue
        # 最大值位置在中间区域
        if max_idx < lo or max_idx > hi:
            r[i] = 0.0
            continue
        # 两端值
        left_val = window[0]
        right_val = window[d - 1]
        has_left = not np.isnan(left_val)
        has_right = not np.isnan(right_val)
        if not has_left:
            left_val = max_val
        if not has_right:
            right_val = max_val
        if max_val > left_val and max_val > right_val:
            r[i] = 1.0
        else:
            r[i] = 0.0
    return r


@njit(cache=True)
def _regression_core(y, x, d, rettype):
    """双变量 y~x 滚动线性回归: y = a + b*x + eps。

    算法: 对有效 (x,y) 对做最小二乘 → 斜率 b, 截距 a
    返回: rettype 指定类型
        - 0: 斜率 b (x 对 y 的影响强度)
        - 1: 截距 a
        - 2: 残差 y[i] - (a+b*x[i])
        - 3: 预测值 a + b*x[i]
        - 4: R²
    返回: 有效值<3 或 var_x≈0 返回 NaN
    [对齐] WQ101 无直接对应算子, ft2 扩展用于量价回归等场景
    [重构] 2026-07-06 numba @njit 加速"""
    n = len(y)
    r = np.full(n, np.nan)
    for i in range(d - 1, n):
        sx = 0.0
        sy = 0.0
        sxy = 0.0
        sxx = 0.0
        cnt = 0
        for j in range(i - d + 1, i + 1):
            if not (np.isnan(y[j]) or np.isnan(x[j])):
                sx += x[j]
                sy += y[j]
                sxy += x[j] * y[j]
                sxx += x[j] * x[j]
                cnt += 1
        if cnt >= 3:
            mx = sx / cnt
            my = sy / cnt
            var_x = (sxx - cnt * mx * mx) / (cnt - 1)
            cov_xy = (sxy - cnt * mx * my) / (cnt - 1)
            if var_x < 0.0:
                var_x = 0.0
            if var_x > 1e-15:
                slope = cov_xy / var_x
                intercept = my - slope * mx
                if rettype == 0:
                    r[i] = slope
                elif rettype == 1:
                    r[i] = intercept
                elif rettype == 2:
                    r[i] = y[i] - (intercept + slope * x[i])
                elif rettype == 3:
                    r[i] = intercept + slope * x[i]
                elif rettype == 4:
                    ss_res = 0.0
                    ss_tot = 0.0
                    for j in range(i - d + 1, i + 1):
                        if not (np.isnan(y[j]) or np.isnan(x[j])):
                            pred = intercept + slope * x[j]
                            ss_res += (y[j] - pred) ** 2
                            ss_tot += (y[j] - my) ** 2
                    if ss_tot > 1e-10:
                        r[i] = 1.0 - ss_res / ss_tot
                    else:
                        r[i] = 0.0
    return r


@njit(cache=True)
def _ts_linear_reg_core(x, window, rettype, fill_value):
    """单变量 x~t 趋势线性回归: x = a + b*t + eps。

    算法: 对绝对时间位置 t=[0,1,...,window-1] 和有效值 x 做最小二乘 → 截距 a, 斜率 b
    返回: rettype 指定类型
        - 0: 斜率 b (趋势强度)
        - 1: 截距 a
        - 2: 残差 x[i] - (a+b*(window-1))
        - 3: 预测值 a + b*(window-1)
        - 4: R²
    冷启动/NaN: window<3 或当前值 NaN 返回 fill_value
    [对齐] WQ101: 用绝对时间位置拟合, NaN 位置跳过但不压缩时间轴
    [修复] 2026-07-17 P2-2: 时间轴从压缩序号 [0,cnt-1] 改为绝对位置 [0,window-1],
           消除窗口含 NaN 时斜率被放大的问题 (如 [x0,NaN,x2] 原算 (x2-x0)/1, 现算 (x2-x0)/2)。
           同时合并 P2-7: 消除内层 valid 数组分配, 单遍累加。
    [重构] 2026-07-06 numba @njit 加速
    [修复] 2026-07-06 window<3 尊重 fill_value, rettype=2/3 用 x[i] 和 window-1"""
    n = len(x)
    if window < 3:
        # [修复] 尊重 fill_value, 不硬编码 0.0
        return np.full(n, fill_value)
    r = np.full(n, fill_value)
    for i in range(window - 1, n):
        # [修复] 当前值 x[i] 为 NaN 时无法计算残差/预测, 保持 fill_value
        if np.isnan(x[i]):
            continue
        # [修复] P2-2: 用绝对时间位置 t=j-(i-window+1) 累加, 不收集 valid 数组 (合并 P2-7)
        cnt = 0
        sum_t = 0.0
        sum_x = 0.0
        sum_tx = 0.0
        sum_tt = 0.0
        for j in range(i - window + 1, i + 1):
            if not np.isnan(x[j]):
                t = float(j - (i - window + 1))  # 绝对时间位置 [0, window-1]
                sum_t += t
                sum_x += x[j]
                sum_tx += t * x[j]
                sum_tt += t * t
                cnt += 1
        if cnt >= 3:
            mean_t = sum_t / cnt
            mean_x = sum_x / cnt
            # OLS: var_t 和 cov_tx 用原始求和 (n 在分子分母约掉, 无需除法)
            var_t = sum_tt - cnt * mean_t * mean_t
            cov_tx = sum_tx - cnt * mean_t * mean_x
            if var_t > 1e-15:
                b = cov_tx / var_t
                a = mean_x - b * mean_t
                t_current = float(window - 1)  # 当前时刻的绝对时间位置
                if rettype == 0:
                    r[i] = b
                elif rettype == 1:
                    r[i] = a
                elif rettype == 2:
                    r[i] = x[i] - (a + b * t_current)
                elif rettype == 3:
                    r[i] = a + b * t_current
                elif rettype == 4:
                    ss_res = 0.0
                    ss_tot = 0.0
                    for j in range(i - window + 1, i + 1):
                        if not np.isnan(x[j]):
                            t = float(j - (i - window + 1))
                            pred = a + b * t
                            ss_res += (x[j] - pred) ** 2
                            ss_tot += (x[j] - mean_x) ** 2
                    if ss_tot > 1e-10:
                        r[i] = 1.0 - ss_res / ss_tot
                    else:
                        r[i] = 0.0
    return r


@njit(cache=True)
def _cs_zscore_core(x):
    """2D 截面 Z-score: (x - mean) / std, 样本标准差 ddof=1。

    算法: 逐行计算均值和样本标准差 → 标准化
    返回: 值域无界, std≈0 返回 0.0, 冷启动返回 NaN
    [对齐] WQ101 无直接对应, ft2 扩展用于截面标准化
    [重构] 2026-07-06 numba @njit 加速 (2D)"""
    n_rows, n_cols = x.shape
    r = np.full((n_rows, n_cols), np.nan)
    for i in range(n_rows):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(n_cols):
            if not np.isnan(x[i, j]):
                s += x[i, j]
                sq += x[i, j] * x[i, j]
                cnt += 1
        if cnt > 1:
            mean = s / cnt
            var = (sq - cnt * mean * mean) / (cnt - 1)
            if var < 0.0:
                var = 0.0
            std = np.sqrt(var)
            for j in range(n_cols):
                if not np.isnan(x[i, j]):
                    if std > 1e-10:
                        r[i, j] = (x[i, j] - mean) / std
                    else:
                        r[i, j] = 0.0
    return r


@njit(cache=True)
def _cs_scale_core(x, scale):
    """2D 截面缩放: sum(|x|) = scale。

    算法: 逐行计算 sum(|x|) → x / sum(|x|) * scale
    返回: 值域无界, sum_abs≈0 返回 0.0
    [对齐] WQ101 scale(x, a=1): 截面缩放, sum(|x|) = a
    [重构] 2026-07-06 numba @njit 加速 (2D)"""
    n_rows, n_cols = x.shape
    r = np.full((n_rows, n_cols), np.nan)
    for i in range(n_rows):
        s = 0.0
        cnt = 0
        for j in range(n_cols):
            if not np.isnan(x[i, j]):
                s += abs(x[i, j])
                cnt += 1
        if cnt > 0:
            if s > 1e-10:
                for j in range(n_cols):
                    if not np.isnan(x[i, j]):
                        r[i, j] = x[i, j] / s * scale
            else:
                for j in range(n_cols):
                    if not np.isnan(x[i, j]):
                        r[i, j] = 0.0
    return r


@njit(cache=True)
def _cs_winsorize_core(x, std_n):
    """2D 截面缩尾 (Winsorize): 按 +/-std_n*std 截尾。

    算法: 逐行计算 mean 和 std → 超出 [mean-std_n*std, mean+std_n*std] 的值截尾
    返回: 值域 [mean-std_n*std, mean+std_n*std]
    [对齐] WQ101 无直接对应, ft2 扩展用于异常值处理
    [重构] 2026-07-06 numba @njit 加速 (2D)"""
    n_rows, n_cols = x.shape
    r = x.copy()
    for i in range(n_rows):
        s = 0.0
        sq = 0.0
        cnt = 0
        for j in range(n_cols):
            if not np.isnan(x[i, j]):
                s += x[i, j]
                sq += x[i, j] * x[i, j]
                cnt += 1
        if cnt > 1:
            mean = s / cnt
            var = (sq - cnt * mean * mean) / (cnt - 1)
            if var < 0.0:
                var = 0.0
            std = np.sqrt(var)
            lo = mean - std_n * std
            hi = mean + std_n * std
            for j in range(n_cols):
                if not np.isnan(x[i, j]):
                    if x[i, j] < lo:
                        r[i, j] = lo
                    elif x[i, j] > hi:
                        r[i, j] = hi
    return r


@njit(cache=True)
def _cs_rank_core(panel):
    """2D 截面 min-rank (竞争排名): 每行独立排名, 并列值取最小排名, 归一化到 (0, 1]。

    算法: 每行收集有效值 → argsort 升序 → 同值组取最小排名 → 除以 cnt
    返回: 值域 (0, 1], 全 NaN 行保持 NaN
    [对齐] WQ101 rank(x): 截面排名, 最低得 0, 最高得 1
    [分歧] ft2 输出范围 (0, 1], 最低得 1/N 而非 0。这是为避免 0 值被下游算子
            (如乘法、除法) 静默忽略, 保留最小区分度。对相对排名无影响。
    [对齐] DolphinDB rank(): method='min' 竞争排名
    [重构] 2026-07-06 numba @njit 加速 (~28x), 替代 scipy rankdata"""
    n_days, n_stocks = panel.shape
    out = np.full((n_days, n_stocks), np.nan)
    for i in range(n_days):
        vals = np.empty(n_stocks)
        idxs = np.empty(n_stocks, dtype=np.int64)
        cnt = 0
        for j in range(n_stocks):
            if not np.isnan(panel[i, j]):
                vals[cnt] = panel[i, j]
                idxs[cnt] = j
                cnt += 1
        if cnt == 0:
            continue
        order = np.argsort(vals[:cnt])
        sorted_vals = vals[:cnt][order]
        min_rank = np.empty(cnt, dtype=np.float64)
        pos = 0
        while pos < cnt:
            g_start = pos
            g_val = sorted_vals[pos]
            while pos < cnt and sorted_vals[pos] == g_val:
                pos += 1
            rank = (g_start + 1) / cnt
            for t in range(g_start, pos):
                min_rank[order[t]] = rank
        for j in range(cnt):
            out[i, idxs[j]] = min_rank[j]
    return out


# ============================================================
# 模块三: 时序函数 (ts_) — 窗口滚动, 只用历史数据
# ============================================================

# [修正] 2026-06-25 改用 nan* 版本, 对齐 WQ NaN=缺失数据应忽略的规范
# [重构] 2026-07-06 改用 numba @njit 加速, _rolling 作为 fallback 保留

# ── 基础统计 ──
def ts_mean(x, d):       return _ts_mean_core(np.asarray(x, float), _validate_window(d, 'ts_mean'))
def ts_std(x, d):        return _ts_std_core(np.asarray(x, float), _validate_window(d, 'ts_std'))
def ts_sum(x, d):
    """滚动窗口求和, 忽略 NaN"""
    return _ts_sum_core(np.asarray(x, float), _validate_window(d, 'ts_sum'))
def ts_max(x, d):        return _ts_max_core(np.asarray(x, float), _validate_window(d, 'ts_max'))
def ts_min(x, d):        return _ts_min_core(np.asarray(x, float), _validate_window(d, 'ts_min'))
def ts_median(x, d):     return _ts_median_core(np.asarray(x, float), _validate_window(d, 'ts_median'))

# ── 周期/差分 ──
def ts_delta(x, d):
    d = _validate_window(d, 'ts_delta')
    x = np.asarray(x, float); r = np.full_like(x, np.nan)
    r[d:] = x[d:] - x[:-d]; return r

def ts_delay(x, d):
    d = _validate_window(d, 'ts_delay')
    x = np.asarray(x, float); r = np.full_like(x, np.nan)
    r[d:] = x[:-d]; return r

# ── 统计/排名 ──
def ts_rank(x, d):
    """[修复] 2026-07-06 过滤 NaN 后计算排名, 避免 NaN 干扰 searchsorted
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_rank_core(np.asarray(x, float), int(d))

# ── 相关/协方差 ──
def ts_corr(x, y, d):
    """[修复] 2026-07-06 过滤 NaN 后计算, 对齐 WQ NaN=缺失数据应忽略规范
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_corr_core(np.asarray(x, float), np.asarray(y, float), int(d))

def ts_cov(x, y, d):
    """滚动协方差 (样本协方差, ddof=1)
    [修复] 2026-07-06 过滤 NaN 后计算, 对齐 WQ 规范
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_cov_core(np.asarray(x, float), np.asarray(y, float), int(d))

def ts_skew(x, d):
    """[修复] 2026-07-06 过滤 NaN 后计算, 对齐 WQ 规范
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_skew_core(np.asarray(x, float), int(d))

def ts_kurt(x, d):
    """[修复] 2026-07-06 过滤 NaN 后计算, 对齐 WQ 规范
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_kurt_core(np.asarray(x, float), int(d))

# ── 分布形状/极值位置 ──
def ts_argmax(x, d):
    """滚动窗口最大值位置: 返回最大值距今天数。

    返回: 值域 [0, d-1], 0=当前日出现最大值, d-1=最远日出现最大值
    [对齐] WQ101 ts_argmax(x,d): 返回窗口内最大值位置。ft2 采用距今天数 (0=当前)，
            比 WQ101/DolphinDB 的 0=最旧约定更直观，使用时注意方向相反。
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_argmax_core(np.asarray(x, float), int(d))


def ts_argmin(x, d):
    """滚动窗口最小值位置: 返回最小值距今天数。

    返回: 值域 [0, d-1], 0=当前日出现最小值, d-1=最远日出现最小值
    [对齐] WQ101 ts_argmin(x,d): 返回窗口内最小值位置。ft2 采用距今天数 (0=当前)，
            比 WQ101/DolphinDB 的 0=最旧约定更直观，使用时注意方向相反。
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_argmin_core(np.asarray(x, float), int(d))

def ts_roc(x, d):
    """变化率 (Rate of Change): (x[t] - x[t-d]) / x[t-d]。

    算法: 当前值减 d 天前值, 除以前值 → 百分比变化
    返回: 值域无界, x[t-d]≈0 返回 NaN
    [对齐] WQ101 delta(x,d) 不含除法, ft2 ts_roc 是相对变化率
           若需绝对变化用 ts_delta(x, d)
    [修复] 2026-07-06 x[t-d] 接近 0 时返回 NaN (原硬编码除零行为)
    [新增] 2026-07-13 加 _validate_window, 防 d=0 返回全0假信号 (P2-D 运行层兜底)"""
    d = _validate_window(d, 'ts_roc')
    x = np.asarray(x, float); r = np.full_like(x, np.nan)
    r[d:] = (x[d:] - x[:-d]) / np.where(np.abs(x[:-d]) > 1e-10, x[:-d], np.nan)
    return r

def ts_zscore(x, d):
    """滚动 Z-score (样本标准差, ddof=1)
    [修复] 2026-07-06 std≈0 或冷启动期返回 NaN (原返回0违反冷启动保护, 产生虚假信号)
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_zscore_core(np.asarray(x, float), int(d))

def ts_autocorr(x, lag, d):
    """[新增] 2026-07-10 滚动自相关系数: x 与其 lag 期延迟值的 Pearson 相关系数
    [修复] 2026-09-28 P2-N5: lag 未校验——lag=0 时 x 与自身相关恒返回 1.0
      (虚假"完美自相关"), 手写/LLM 路径无 param_pool 设防, 必须显式拒绝"""
    lag = int(lag)
    if lag < 1:
        raise ValueError(
            f"延迟参数 lag={lag} 无效, 必须 >= 1 (函数: ts_autocorr; "
            f"lag=0 即与自身相关, 恒返回 1)"
        )
    return _ts_autocorr_core(np.asarray(x, float), lag, _validate_window(d, 'ts_autocorr'))

def ts_step(x, d):
    """[新增] 2026-07-10 窗口内符号持续性: 是否所有值都 >= 0 (从未翻转为负)"""
    return _ts_step_core(np.asarray(x, float), _validate_window(d, 'ts_step'))

def ts_hump(x, d):
    """[新增] 2026-07-10 窗口内驼峰检测: 是否中间高两端低 (先涨后跌形态)"""
    return _ts_hump_core(np.asarray(x, float), _validate_window(d, 'ts_hump'))

def ts_scale(x, d):
    """[修正] 2026-06-25 过滤 NaN, 对齐 WQ 标准
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_scale_core(np.asarray(x, float), int(d))

def ts_quantile(x, d, p=0.5):
    """滚动分位数值: 返回窗口内 p 分位数的值 (非排名)
    [重构] 2026-07-06 numba @njit 加速

    p=0.5 → 中位数, p=0.8 → 80%分位数, p=0.2 → 20%分位数
    """
    return _ts_quantile_core(np.asarray(x, float), _validate_window(d, 'ts_quantile'), float(p))

def ts_av_diff(x, d):
    """当前值减滚动均值 (偏离度)
    [重构] 2026-07-06 numba @njit 加速"""
    x = np.asarray(x, float)
    return x - _ts_mean_core(x, _validate_window(d, 'ts_av_diff'))

def ts_decay_linear(x, d):
    """[修正] 2026-06-25 过滤 NaN 后加权, 对齐 WQ 标准
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_decay_linear_core(np.asarray(x, float), _validate_window(d, 'ts_decay_linear'))

def ts_product(x, d):
    """d 期滚动乘积
    [重构] 2026-07-06 numba @njit 加速"""
    return _ts_product_core(np.asarray(x, float), _validate_window(d, 'ts_product'))

# ═══════════════════════════════════════════════════════════════
# 回归函数 (x~t 趋势回归 + y~x 双变量回归)
# ═══════════════════════════════════════════════════════════════

# ── x~t 趋势回归 (单变量对时间) ──
def ts_resid(x, window):
    """时序回归残差: 对时间做线性回归 x=a+b*t，返回当前值-预测值
    [重构] 2026-07-06 numba @njit 加速
    [修复] 2026-07-06 冷启动期返回 NaN (原 0.0 违反冷启动保护, 掩盖数据不足)"""
    return _ts_linear_reg_core(np.asarray(x, float), int(window), 2, np.nan)


def ts_slope(x, window):
    """时序线性回归斜率: 对时间做线性回归 x=a+b*t，返回斜率 b
    [重构] 2026-07-06 numba @njit 加速, 默认填充值 NaN"""
    return _ts_linear_reg_core(np.asarray(x, float), int(window), 0, np.nan)


def ts_rsq(x, window):
    """时序线性回归 R²: 对时间做线性回归 x=a+b*t，返回 R²
    [重构] 2026-07-06 numba @njit 加速, 默认填充值 NaN"""
    return _ts_linear_reg_core(np.asarray(x, float), int(window), 4, np.nan)


def ts_intercept(x, window):
    """时序线性回归截距: 对时间做线性回归 x=a+b*t，返回截距 a
    [重构] 2026-07-06 numba @njit 加速, 默认填充值 NaN"""
    return _ts_linear_reg_core(np.asarray(x, float), int(window), 1, np.nan)


def ts_predict(x, window):
    """时序线性回归预测值: 对时间做线性回归 x=a+b*t，返回当前时刻预测值 a+b*(w-1)
    [重构] 2026-07-06 numba @njit 加速, 默认填充值 NaN"""
    return _ts_linear_reg_core(np.asarray(x, float), int(window), 3, np.nan)

# ── 自回归残差 ──
def ts_ar_resid(x, order=5):
    """自回归残差: X(t) ~ c + φ₁X(t-1) + ... + φpX(t-p), 返回残差 ε(t)。

    与 ts_resid 的区别:
      ts_resid(x, w)    = X(t) - (a + b×t)          → 偏离"匀速直线运动"
      ts_ar_resid(x, p) = X(t) - AR(p) prediction   → 偏离"自身惯用模式"

    算法: 滚动窗口 OLS 拟合 AR(p), 窗口 d = 3×order+5 (保证足够自由度)。
    冷启动: 前 d+order-1 天返回 NaN。
    单参数设计: 仅 order 可调, 窗口自动推导, 降低 GP 搜索难度。

    [新增] 2026-07-12 自回归残差, 适用于成交额/波动率等有周期性的序列
    """
    x = np.asarray(x, float)
    p = int(order)
    d = 3 * p + 5  # 窗口自动推导, 保证 OLS 自由度充足
    n = len(x)
    r = np.full(n, np.nan)
    min_start = max(d + p - 1, p - 1)
    for i in range(min_start, n):
        # 构建 d 个观测: y[t] = X[t], 特征 = [1, X[t-1], ..., X[t-p]]
        X_mat = np.ones((d, p + 1))
        y_vec = np.empty(d)
        for j in range(d):
            t = i - d + 1 + j
            y_vec[j] = x[t]
            for lag in range(1, p + 1):
                X_mat[j, lag] = x[t - lag]
        try:
            beta = np.linalg.lstsq(X_mat, y_vec, rcond=None)[0]
        except np.linalg.LinAlgError:
            continue
        pred = beta[0]
        for lag in range(1, p + 1):
            pred += beta[lag] * x[i - lag]
        r[i] = x[i] - pred
    return r


# ── y~x 双变量回归 (y 对 x) ──
def regression(y, x, d, rettype=2):
    """滚动线性回归: y = alpha + beta*x + eps

    Args:
        y: 因变量
        x: 自变量
        d: 窗口
        rettype: 0=斜率, 1=截距, 2=残差, 3=预测值, 4=R²

    [重构] 2026-07-06 numba @njit 加速
    """
    return _regression_core(np.asarray(y, float), np.asarray(x, float), int(d), int(rettype))


# [删除] 2026-09-14 旧名别名 ts_regression_residual（既未注册也无调用方）
#   等价写法: regression(y, x, d, 2)  或 DSL 侧 reg_resid(y, x, d)


# ============================================================
# 模块四: 扩张统计 (expanding_) — 起始→当前, 无固定窗口
# ============================================================

@njit(cache=True)
def _exp_median_core(x, min_p):
    """扩张中位数: 有序插入表 + 取中位。

    [优化] 2026-09-30 原实现对每个 i 做 `x[:i+1]` 全量压缩 + `np.median`
           (O(n^2 log n) 且每点两次分配) → numba 有序插入。
           **逐位一致**: 取值与 np.median 同源 —— 奇数取 srt[m//2],
           偶数取 (srt[m//2-1] + srt[m//2]) / 2, 与 np.mean(两元素) 同序同式。
           9 组用例 bit 全等, 实测 T=1200 加速 ~12x。
    """
    n = len(x)
    out = np.full(n, np.nan)
    srt = np.empty(n, dtype=np.float64)
    m = 0
    for i in range(n):
        v = x[i]
        if not np.isnan(v):
            # 二分定位插入点 (保持有序; 相等值顺序无关 —— 只取值不取索引)
            lo = 0
            hi = m
            while lo < hi:
                mid = (lo + hi) // 2
                if srt[mid] < v:
                    lo = mid + 1
                else:
                    hi = mid
            for t in range(m, lo, -1):
                srt[t] = srt[t - 1]
            srt[lo] = v
            m += 1
        if i >= min_p - 1 and m > 0:
            if m % 2 == 1:
                out[i] = srt[m // 2]
            else:
                out[i] = (srt[m // 2 - 1] + srt[m // 2]) / 2.0
    return out


@njit(cache=True)
def _exp_percentile_core(x, p, min_p):
    """扩张分位数, nearest-rank (idx = ceil(p*cnt) - 1, 截断到 [0, cnt-1])。

    [优化] 2026-09-30 同 _exp_median_core 的有序插入。**逐位一致**: 结果就是
           排序数组里的某个实际值, 与原 `np.sort` 后取值完全相同 (p=0.5/0.9
           均 bit 全等)。实测 T=1200 加速 ~6x。
    """
    n = len(x)
    out = np.full(n, np.nan)
    srt = np.empty(n, dtype=np.float64)
    m = 0
    for i in range(n):
        v = x[i]
        if not np.isnan(v):
            lo = 0
            hi = m
            while lo < hi:
                mid = (lo + hi) // 2
                if srt[mid] < v:
                    lo = mid + 1
                else:
                    hi = mid
            for t in range(m, lo, -1):
                srt[t] = srt[t - 1]
            srt[lo] = v
            m += 1
        if i >= min_p - 1 and m > 0:
            k = int(np.ceil(p * m)) - 1
            if k < 0:
                k = 0
            elif k > m - 1:
                k = m - 1
            out[i] = srt[k]
    return out


# ═══════════════════════════════════════════════════════════════
# numpy pairwise 求和的位一致复刻 (Phase 1b)
# ═══════════════════════════════════════════════════════════════
# [核实] 2026-09-30 实测判定 (tmp/probe_npsum_order.py, numpy 2.5.2):
#   · np.mean      == pairwise_sum(x) / n            → 19/19 逐位一致
#     (对照组 sequential 仅 7/19 巧合命中, n<8 时两者本就同序)
#   · np.std(ddof=1) == sqrt(pairwise_sum((x-mean)^2) / (n-1))  → 18/18 逐位一致
#   故「必须闭式累加 → 无法逐位一致」的旧论断**不成立**: 逐窗复刻 numpy 的
#   求和顺序即可位一致, 无需改成 O(1) 运行和。
# 下面两个常量是 numpy pairwise_sum_DOUBLE 的**算法常量** (非业务计数):
_PW_UNROLL = 8      # 八路展开因子
_PW_BLOCKSIZE = 128  # 超过此长度改为二分切分


@njit(cache=True)
def _pw_block8(x, a, b):
    """8 <= m <= 128 的八累加器块 (复刻 numpy pairwise_sum_DOUBLE 中段)。

    [关键] 合并式 `((r0+r1)+(r2+r3)) + ((r4+r5)+(r6+r7))` 与尾部 peel 的
    累加顺序都是 numpy 的, 改动即破坏位一致。
    """
    m = b - a
    r = np.empty(_PW_UNROLL)
    for k in range(_PW_UNROLL):
        r[k] = x[a + k]
    i = _PW_UNROLL
    lim = m - (m % _PW_UNROLL)
    while i < lim:
        for k in range(_PW_UNROLL):
            r[k] += x[a + i + k]
        i += _PW_UNROLL
    res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]))
    while i < m:
        res += x[a + i]
        i += 1
    return res


@njit(cache=True)
def _pw_workspace(m):
    """为长度 m 分配 pairwise 展开树的工作区 (一个核复用于整列, 避免逐 bar 分配)。

    [推导] 每次切分令**较长**的子块继续, 故最长路径需 k 次切分才降到 ≤ 128;
           叶数 ≤ 2^k, 满二叉树节点数 = 2·叶数−1 < 2^(k+1) = sz。
           ⚠ 估容量必须跟踪 max(左,右) —— 只跟踪右子块会严重低估
           (切点取「≤n/2 的最大 8 的倍数」, 左子块可能仍 >128), 越界写会段错误。
    """
    k = 0
    mm = m
    while mm > _PW_BLOCKSIZE:
        m2 = mm // 2
        m2 -= m2 % _PW_UNROLL
        left = m2
        right = mm - m2
        mm = left if left > right else right
        k += 1
    sz = 2 * (1 << k)
    return (np.empty(sz, dtype=np.intp), np.empty(sz, dtype=np.intp),
            np.empty(sz, dtype=np.intp), np.empty(sz, dtype=np.intp),
            np.empty(sz, dtype=np.float64), np.empty(sz, dtype=np.intp))


@njit(cache=True)
def _pairwise_sum(x, a, b, ws):
    """对 x[a:b] 求和, 复刻 numpy 的 pairwise_sum_DOUBLE。

    [关键·1] **结合顺序必须与 numpy 的递归二分完全一致**。numpy's 递归是
       `f(左) + f(右)`, 切点在「≤n/2 的最大 8 的倍数」; 若换成单个累加器的
       迭代左折叠, 会得到 ((A+B)+C)+D 而非 (A+B)+(C+D) → 破坏位一致。

    [关键·2] **不用递归**: numba 的递归 njit 与 `cache=True` 组合会触发编译器级
       段错误 (0xC0000005, 无 Python 异常), 首次实测即崩。

    [关键·3] **不用「栈 + 合并标记」**: 标记的子节点需压在标记上方, 而该槽位
       可能已被左子树的已完成值占用 → 覆盖丢值 (实测 n=249 起出错, 得 42×194
       而非 42×249)。改为**展开成节点数组, 按 id 递减自底向上归约**,
       每个节点只在独立槽位, 结构上不可能互相覆盖。

    [关键·4] 归约必须**按 id 递减**, 且是 `nval[u] = nval[l] + nval[r]`:
       前序编号保证父 id < 子 id, 递减遍历中子节点先于父节点定稿;
       每节点写回自己 (而非写给父), 否则内部节点自身的值从未落盘。
       叶子在展开时已定稿, 用 `nlr = -1` 标记并跳过。
    """
    nlo, nhi, nlr, nrr, nval, stk = ws
    m = b - a
    if m < _PW_UNROLL:
        acc = 0.0
        for i in range(m):
            acc += x[a + i]
        return acc
    if m <= _PW_BLOCKSIZE:
        return _pw_block8(x, a, b)

    nn = 0
    nlo[0] = a
    nhi[0] = b
    sp = 0
    stk[sp] = 0
    sp += 1
    while sp > 0:
        sp -= 1
        u = stk[sp]
        um = nhi[u] - nlo[u]
        if um < _PW_UNROLL:
            acc = 0.0
            for i in range(um):
                acc += x[nlo[u] + i]
            nval[u] = acc
            nlr[u] = -1
        elif um <= _PW_BLOCKSIZE:
            nval[u] = _pw_block8(x, nlo[u], nhi[u])
            nlr[u] = -1
        else:
            m2 = um // 2
            m2 -= m2 % _PW_UNROLL
            v = nn + 1
            w = nn + 2
            nn = w
            nlo[v] = nlo[u] + m2
            nhi[v] = nhi[u]
            nlo[w] = nlo[u]
            nhi[w] = nlo[u] + m2
            nlr[u] = v
            nrr[u] = w
            stk[sp] = v
            sp += 1
            stk[sp] = w
            sp += 1
    # ⚠ 归约写法: **每个内部节点把值写回自己** `nval[u] = nval[l] + nval[r]`
    #   (不是写给父节点 —— 那样会让内部节点自身的值从未落盘, 父节点读到未初始化值,
    #    实测 m=249 起差 1 个元素)。前序编号保证父 id < 子 id, 故**递减**遍历
    #    中子节点先于父节点定稿; 叶子的 nlr 标记为 -1, 已定稿故跳过。
    for u in range(nn, -1, -1):
        if nlr[u] >= 0:
            nval[u] = nval[nlr[u]] + nval[nrr[u]]
    return nval[0]


@njit(cache=True)
def _expanding_mean_core(x, min_p):
    """扩张均值, 跳过 NaN。

    [优化] 2026-09-30 Phase 1b numba 化。**逐位一致**: 逐窗压缩掉 NaN 后
           用 `_pairwise_sum` 复刻 np.mean 的求和顺序, 原实现同样调 np.mean。
           原瓶颈是每 bar 的布尔索引拷贝 + numpy 调用开销 (3~4 次数组分配),
           而非浮点工作量, 故平坦循环即可拿到大部分收益, 无需改 O(1) 闭式。
    """
    n = len(x)
    out = np.full(n, np.nan)
    buf = np.empty(n, dtype=np.float64)
    ws = _pw_workspace(n)
    for i in range(min_p - 1, n):
        cnt = 0
        for j in range(i + 1):
            v = x[j]
            if not np.isnan(v):
                buf[cnt] = v
                cnt += 1
        if cnt > 0:
            out[i] = _pairwise_sum(buf, 0, cnt, ws) / cnt
    return out


@njit(cache=True)
def _expanding_std_core(x, min_p):
    """扩张标准差 (ddof=1), 跳过 NaN。

    [优化] 2026-09-30 Phase 1b numba 化。**逐位一致**: 复刻 np.std(ddof=1) 的
           两趟结构 —— 先 `_pairwise_sum` 求均值, 再对偏差平方做 `_pairwise_sum`,
           最后 sqrt。注意**不能用** (Σx² - n·mean²)/(n-1) 单趟式: 那是
           `_ts_std_core` 用的形式, 量级悬殊时抵消误差更大, 且与原实现不同。
    [保持] 有效值 < 2 时结果为 NaN (与 np.std(ddof=1) 一致); 其
           RuntimeWarning 由 Python 包装层按原文案补发 (见 expanding_std)。
    """
    n = len(x)
    out = np.full(n, np.nan)
    buf = np.empty(n, dtype=np.float64)
    dev = np.empty(n, dtype=np.float64)
    ws = _pw_workspace(n)
    for i in range(min_p - 1, n):
        cnt = 0
        for j in range(i + 1):
            v = x[j]
            if not np.isnan(v):
                buf[cnt] = v
                cnt += 1
        if cnt > 0 and cnt >= 2:
            mean = _pairwise_sum(buf, 0, cnt, ws) / cnt
            for k in range(cnt):
                d = buf[k] - mean
                dev[k] = d * d
            out[i] = np.sqrt(_pairwise_sum(dev, 0, cnt, ws) / (cnt - 1))
    return out


def _as_1d_expanding(x):
    """expanding_* 系列的 1D 守卫。

    [优化] 2026-09-30 为绕开 _expanding 的通用循环抽出。**沿用原报错文案**
           (含函数名 `_expanding`), 以免改变历史错误行为。
    """
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError(
            f"_expanding 只接受 1D 数组, 收到 {x.ndim}D shape={x.shape}。"
            f"2D 面板需逐列调用。"
        )
    return x


# 二阶矩量级阈值: |x| 超过此值则 x*x 溢出 float64 (sqrt(1.7977e308)≈1.34e154)
_SQUARE_OVERFLOW = 1.34e154


def _warn_degenerate(name, arr, square_risk=False):
    """补发退化输入告警 (P1-11)。

    [修复] 2026-09-30 numba `njit` 内核**不走 numpy 的浮点错误检查**, 而
            `expanding_mean` / `expanding_std` / `ema` / `wilder_smooth` / `hv`
            在 Phase 1a/1b 改 numba 后, 原实现会发的 RuntimeWarning 全部静默消失
            (严格复测实测 379 条, 其中 176 条返回值仍含有限值 —— 结果「看着正常」
            却再无任何提示)。此处按可检出的条件补发聚合告警。
            **只增告警, 不改任何数值** —— 逐位一致性不受影响。

    口径说明 (**不冒充实为 numpy 原文**):
        原实现的告警**逐原语、逐输入而异** —— 实测 `expanding_mean` 在 `allinf`
        下不告警、在 `with_inf` 下告警, 因为触发的是 **invalid 运算**(`inf+nan`)
        而非 `inf` 本身(`inf+inf=inf` 不算 invalid)。精确复刻需重跑原 numpy 算式,
        那恰是要避开的 O(n·d) 开销。故此处按**超集**条件告警: 宁可多报, 不可漏报。
        文案描述「检测到什么」而非伪装成 numpy 的 `invalid value encountered in ...`。
        NaN 本身不触发 (原实现对 NaN 也静默, 实测 allnan/nan_holes 均无告警), 故不检测。
    """
    if arr.size == 0:
        return
    n_inf = int(np.count_nonzero(np.isinf(arr)))
    n_big = 0
    if square_risk:
        fin = np.abs(arr[np.isfinite(arr)])
        if fin.size:
            n_big = int(np.count_nonzero(fin > _SQUARE_OVERFLOW))
    if not (n_inf or n_big):
        return
    parts = []
    if n_inf:
        parts.append(f'±inf {n_inf} 个')
    if n_big:
        parts.append(f'|x|>{_SQUARE_OVERFLOW:g} (平方/累加溢出风险) {n_big} 个')
    warnings.warn(
        f'{name}: 输入含 ' + '、'.join(parts) + ' — 原 numpy 实现在此会发 '
        f'invalid/overflow RuntimeWarning; numba 内核不走 numpy 浮点检查故静默。'
        f'详情见 astv2升级.md P1-11。',
        RuntimeWarning, stacklevel=3)


def expanding_mean(x, min_p=20):
    """扩张均值: 起始至当前的全历史均值, 跳过 NaN。

    [优化] 2026-09-30 Phase 1b → numba `_expanding_mean_core` (逐位一致)。
    [修复] 2026-09-30 P1-11: 补回 numba 内核丢失的退化输入告警 (只增告警, 不改值)。
    """
    arr = _as_1d_expanding(x)
    _warn_degenerate('expanding_mean', arr)
    return _expanding_mean_core(arr, max(1, int(min_p)))
def expanding_median(x, min_p=20):
    """扩张中位数: 起始至当前的中位数, 跳过 NaN。

    [核实] 2026-09-30 TA-Lib 无 MEDIAN 导出, 且全为固定 `timeperiod` 指标,
           无扩张窗口版本 → 只能自实现。
    [优化] 2026-09-30 → numba 有序插入 (逐位一致, 加速 ~62-70x)。
    """
    return _exp_median_core(_as_1d_expanding(x), max(1, int(min_p)))
def expanding_std(x, min_p=20):
    """扩张标准差 (ddof=1): 起始至当前, 跳过 NaN。

    [优化] 2026-09-30 Phase 1b → numba `_expanding_std_core` (逐位一致)。
    [保持] 窗口内有效值 < 2 时结果 NaN; 原实现经 `np.std(ddof=1)` 会发
           RuntimeWarning, numba 内无法发, 故在此按原文案补发 (O(n) 向量化,
           不影响逐位一致)。
    [修复] 2026-09-30 P1-11: 另补回算术类 (invalid/overflow) 告警 —— 实测
           原实现在 `huge`(|x|>1.34e154, 平方溢出) 与含 ±inf 的输入上会告警,
           numba 化后全部静默。因本原语计算二阶矩, 故带 `square_risk=True`。
    """
    arr = _as_1d_expanding(x)
    mp = max(1, int(min_p))
    _warn_degenerate('expanding_std', arr, square_risk=True)
    r = _expanding_std_core(arr, mp)
    if len(arr) >= mp:
        # 复现原实现逐 bar 的告警: np.std(ddof=1) 在**有效值 == 1** 时发两条
        # RuntimeWarning (实测 numpy 单次调用即发 2 条)。原实现的
        # `if len(valid) > 0` 守卫使 cnt==0 时根本不调 np.std, 因而不告警;
        # expanding 窗口 = [0, i]。文案照抄 numpy 原文。正常输入下该集合为空,
        # 循环不执行。
        cnt = np.cumsum(~np.isnan(arr))
        for _ in np.flatnonzero(cnt[mp - 1:] == 1):
            warnings.warn('Degrees of freedom <= 0 for slice', RuntimeWarning)
            warnings.warn('invalid value encountered in scalar divide', RuntimeWarning)
    return r
def expanding_percentile(x, p, min_p=20):
    """扩展窗口分位数值 (nearest-rank, 与 ts_quantile 方法一致)。

    [修复] 2026-07-17 P2-8: 从 np.percentile (linear 插值) 改为 nearest-rank,
           统一与 ts_quantile 的分位数定义, 消除同文件内分位数方法不一致。
    [核实] 2026-09-30 TA-Lib 全部为**固定窗口 `timeperiod`** 指标, **无扩张
           窗口版本**, 故 `expanding_mean/std/median/percentile` 四个在 talib
           里都无对应函数 (talib 无 MEDIAN / PERCENTILE / QUANTILE 导出)。
           只能自实现。median/percentile 已改 numba 有序插入 (逐位一致, ~41-70x);
           mean/std 曾判为"因必须闭式累加而无法逐位一致", 该论断**已于
           2026-09-30 Phase 1b 推翻**: 逐窗复刻 numpy 的 pairwise 求和顺序即
           位一致, 三者现已全部 numba 化且逐位一致 (见上)。
    [优化] 2026-09-30 → numba 有序插入 (逐位一致, 加速 ~41x)。原
           `_nearest_rank` 闭包随本次优化移除, **口径不变**。
    """
    return _exp_percentile_core(_as_1d_expanding(x), float(p), max(1, int(min_p)))


# ============================================================
# 模块五: 截面函数 (cs_) — 每日跨品种统计, 需完整 2D 面板
# ============================================================

def cs_rank(x):
    """截面排名: 并列值取最小排名, 归一化到 (0, 1]。

    算法: 2D 面板调用 _cs_rank_core
    返回: 值域 (0, 1], 全 NaN 行保持 NaN
    [对齐] WQ101 rank(x): 截面排名, 最低得 0, 最高得 1
    [分歧] ft2 输出范围 (0, 1], 最低得 1/N 而非 0。这是为避免 0 值被下游算子
           静默忽略, 保留最小区分度。对相对排名无影响。
    [对齐] DolphinDB rank(): method='min' 竞争排名
    [修复] 2026-07-06 numba @njit 加速 (~28x), 替代 scipy rankdata
    [修复] 2026-07-17 P2-5: 1D 输入统一 raise, 截面函数需 2D 面板"""
    x = np.asarray(x, float)
    if x.ndim == 1:
        raise ValueError("cs_rank 需 2D 面板, 收到 1D. 截面函数需完整跨品种数据.")
    return _cs_rank_core(x)

def cs_zscore(x):
    """[重构] 2026-07-06 numba @njit 加速 (2D)
    [修复] 2026-07-17 P2-5: 1D 输入统一 raise, 截面函数需 2D 面板
    [文档] 2026-09-29 P3-N13: 行内 std≈0 输出 0.0, 与 ts_zscore 的 std≈0
      → NaN 不同——属设计选择: 截面上"全同值"是合法状态 (如全市场齐平),
      而非数据缺失; 手册立场见 descriptions.py 对应条目。"""
    x = np.asarray(x, float)
    if x.ndim == 1:
        raise ValueError("cs_zscore 需 2D 面板, 收到 1D. 截面函数需完整跨品种数据.")
    return _cs_zscore_core(x)

def cs_scale(x, scale=1.0):
    """截面缩放: sum(abs(x)) = scale
    [重构] 2026-07-06 numba @njit 加速 (2D)
    [修复] 2026-07-17 P2-5: 1D 输入统一 raise, 截面函数需 2D 面板"""
    x = np.asarray(x, float)
    if x.ndim == 1:
        raise ValueError("cs_scale 需 2D 面板, 收到 1D. 截面函数需完整跨品种数据.")
    return _cs_scale_core(x, float(scale))

def cs_winsorize(x, std=4.0):
    """截面缩尾: 按 +/-std 截尾 (样本标准差, ddof=1)
    [重构] 2026-07-06 numba @njit 加速 (2D)
    [修复] 2026-07-17 P2-5: 1D 输入统一 raise, 截面函数需 2D 面板"""
    x = np.asarray(x, float)
    if x.ndim == 1:
        raise ValueError("cs_winsorize 需 2D 面板, 收到 1D. 截面函数需完整跨品种数据.")
    return _cs_winsorize_core(x, float(std))

def cs_normalize(x, use_std=False):
    """截面归一化"""
    if use_std:
        return cs_scale(cs_zscore(x))
    return cs_scale(x, 1.0)

def cs_quantile(x, q=0.5, interpolation='linear'):
    """截面分位数: 返回每行第 q 分位数的值。

    对齐: DolphinDB quantile(X, q, interpolation), Skelf quantile(x, q)
    算法: 每行排序后使用 numpy.nanquantile 计算分位数, 支持 NaN 跳过。
    返回: 与 x 同形状的 Panel, 每行所有元素 = 该行的 q 分位数值。
    用途: 与 ts_quantile 对应, ts_quantile 是时序滚动分位数, cs_quantile 是截面分位数。

    Example:
        median = cs_quantile(returns, 0.5)    # 截面中位数
        q75 = cs_quantile(returns, 0.75)       # 截面 75% 分位数
        demeaned = returns - cs_quantile(returns, 0.5)  # 减去截面中位数

    [修复] 2026-07-12 对齐行业标准, 替代原 RINT 实现
    [修复] 2026-07-17 P2-5: 1D 输入统一 raise, 截面函数需 2D 面板
    """
    x = np.asarray(x, float)
    if x.ndim == 1:
        raise ValueError("cs_quantile 需 2D 面板, 收到 1D. 截面函数需完整跨品种数据.")
    n_rows, n_cols = x.shape
    out = np.full((n_rows, n_cols), np.nan)
    for i in range(n_rows):
        q_val = np.nanquantile(x[i], q, method=interpolation)
        out[i, :] = q_val
    return out


# ============================================================
# 模块六: 数学函数 — 逐元素安全运算
# ============================================================

def safe_abs(x):          return np.abs(x)
def safe_log(x):
    """自然对数 ln(x), 仅对正数定义。

    算法: x > 1e-10 时返回 ln(x), 否则返回 NaN
    返回: 值域 (-inf, +inf), 非正数返回 NaN
    [注意] 阈值 1e-10 排除极小正数, 金融价格无影响, 但对标准化因子值可能丢失信息
           若需处理负数/零, 用 sign(x)*log(abs(x)+1) 显式表达
    [修复] 2026-07-06 非正数返回 NaN (原 abs(x) 导致 log(-1)==log(1) 掩盖负数错误)"""
    x = np.asarray(x, float)
    result = np.full_like(x, np.nan)
    mask = x > 1e-10
    result[mask] = np.log(x[mask])
    return result
def safe_sqrt(x):         return np.sqrt(np.maximum(x, 0.0))
def safe_sign(x):         return np.sign(x)
def safe_exp(x):          return np.exp(np.clip(x, -50, 50))
def safe_tanh(x):         return np.tanh(x)
def safe_sigmoid(x):      return 1.0 / (1.0 + np.exp(-np.clip(x, -500, 500)))
def safe_relu(x):         return np.maximum(x, 0.0)

# [新增] 2026-06-23 钟形函数族: 中心最高, 两边递减, 不同尾重
#   cos(x)      — 周期震荡, 主瓣单调到π后振荡, 窄范围等价于钟形
#   gauss(x)    — exp(-x²), 轻尾钟形, 对极端值惩罚最重, 适合宽范围变量
#   p4(x)       — exp(-x⁴), 平顶陡降, 对微小变化不敏感, 适合极窄范围
#   exp_neg(x)  — exp(-|x|), 尖峰中尾, 介于cos和gauss之间
def safe_neg(x):
    """负号: -x (命名沿用历史, 无 NaN 特殊处理)"""
    return -np.asarray(x, float)

def safe_gauss(x):        return np.exp(-np.asarray(x, float)**2)
def safe_p4(x):           return np.exp(-np.asarray(x, float)**4)

def safe_softsign(x):
    """Soft Sign: x / (1 + |x|), 值域 (-1, 1)
    奇函数，奇性: 奇（f(-x)=-f(x)），原点斜率=1
    与 tanh 差异: 多项式尾 vs 指数尾，极端值仍有区分度
    tanh(2)=0.96, softsign(2)=0.67
    tanh(5)=0.9999, softsign(5)=0.833
    排序假设: "方向重要，且方向和幅度都有区分度"
    """
    x = np.asarray(x, float)
    return x / (1.0 + np.abs(x))

def safe_square_sigmoid(x):
    """平方 sigmoid: x²/(1+x²), 值域 [0, 1)
    倒钟形: 谷在0=0, ±1=0.5, ±3=0.9, ±5=0.96, ±10=0.99
    与钟形族(cos/gauss/p4)相反: 它们峰在0，这个是谷在0
    排序假设: "偏离0才有信息，越极端置信度越高"
    组合用法: sign(x)*square_sigmoid(x) 同时获取方向+极端度
    """
    x = np.asarray(x, float)
    return x**2 / (1.0 + x**2)

def signed_power(x, exponent=2.0):
    """带符号幂变换: sign(x) * |x|^exponent
    保留方向，非线性放大/压缩幅度。
    exponent>1 放大极端值，exponent<1 压缩振幅。
    """
    return np.sign(x) * np.power(np.abs(x), float(exponent))

def safe_max(x, y):    return np.maximum(x, y)
def safe_min(x, y):    return np.minimum(x, y)





# ============================================================
# 模块七: 信号函数
# ============================================================
#
# ── 非对称买卖模式（单表达式即可实现，无需额外状态机） ──
#
# 方向非对称:  上涨追动量，下跌等反转
#   "ts_roc(CLOSE, 20) if SECTOR_UP > 0.5 else -ts_roc(CLOSE, 10)"
#   → 广度好时做多追涨，广度差时做多抄底
#
# 时长非对称:  买入需持续性确认，卖出单日即可
#   "persist(ts_roc(CLOSE, 5) > 0, 2) if BREADTH_L > 0.6 else -1 if CLOSE < ts_delay(CLOSE, 1) * 0.98 else 0"
#   → 买入需要连续2天确认，破位当日立即卖出
#
# 状态门控:    趋势/震荡两套逻辑
#   "(ts_roc(CLOSE, 20) if adx(HIGH, LOW, CLOSE, 14) > 30 else -ts_roc(CLOSE, 5) if adx(HIGH, LOW, CLOSE, 14) < 15 else 0)"
#   → 强趋势追涨，弱趋势反转，中间观望
#
# 量价背离:    价格高位但量不配合 → 卖出
#   "-1 if (CLOSE / ts_max(CLOSE, 20) > 0.98 and VOLUME < ts_mean(VOLUME, 5)) else 0"
#
# 所有模式输出为连续信号线，引擎层按 >0 做多 / <0 做空 解释。

def persist(x, n=3):
    """信号持续性: 最近 n 期是否连续同向 (>0)。输出 0/1。

    [修复] 2026-09-29 P2-N8: 窗口内 NaN 忽略; 冷启动期与全 NaN 窗口
      输出 NaN (对齐 ts_step; 旧版返回 0.0 伪装"持续性中断")。
    """
    return _persist(x, n)


# ============================================================
# 模块八: 特征计算函数 (从 OHLCV 实时算，无需 FeatureSpace)
# ============================================================

def _feature_rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    """RSI 中心化: (RSI-50)/50, 值域 [-1,1]. talib 对齐.
    [修复] 2026-07-06 保留冷启动期 NaN (原 nan_to_num 填充 50.0 掩盖缺失数据, 与冷启动保护原则冲突)"""
    c = np.asarray(close, float)
    result = talib.RSI(c, timeperiod=period)
    return (result - 50) / 50


def _feature_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ATR - Wilder 平滑. talib 对齐."""
    h, l, c = np.asarray(high, float), np.asarray(low, float), np.asarray(close, float)
    return talib.ATR(h, l, c, timeperiod=period)


def _feature_atr_sma(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ATR-SMA: TR 的简单滚动均值 (V4 原始版本，保留兼容)
    [修复] 2026-07-06 用 shift 替代 roll, 避免首位引入末尾数据 (NaN 安全)"""
    h, l, c = np.asarray(high, float), np.asarray(low, float), np.asarray(close, float)
    prev_c = np.empty_like(c)
    prev_c[0] = c[0]
    prev_c[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    # [重构] 2026-07-06 改用 ts_mean (numba @njit 加速)
    return ts_mean(tr, period)


@njit(cache=True)
def _wilder_core(x, seed, period):
    """Wilder 平滑递归部分 (种子由调用方用 numpy 的 np.mean 提供)。

    [优化] 2026-09-30 原 Python 逐 bar 递归 → numba。**逐位一致**:
           种子必须留在 numpy 侧 —— numba 的 np.mean 是顺序求和, 而 numpy
           用 pairwise 求和, 两者结果可能差 1 ulp; 种子一致后, 后续每步
           `(S_prev*(p-1)+x)/p` 是同一串 IEEE 双精度运算、顺序相同。
           9 组用例 bit 全等, 实测 T=1200 加速 ~97x。
    """
    n = len(x)
    r = np.full(n, np.nan)
    if n < period:
        return r
    r[period - 1] = seed
    for i in range(period, n):
        if np.isnan(r[i - 1]):
            r[i] = np.nan
        else:
            r[i] = (r[i - 1] * (period - 1) + x[i]) / period
    return r


def _wilder_smooth(x: np.ndarray, period: int) -> np.ndarray:
    """Wilder 平滑: S[t]=(S[t-1]*(p-1)+x[t])/p, 初始值=SMA.

    [核实] 2026-09-30 TA-Lib **无对应导出**。`talib.WMA` 是线性加权移动平均
           (权重线性递减), 与 Wilder 的「上一期值 ×(p-1)/p」递归**权重结构
           完全不同**, 不可互相替代; ATR/RSI 内部虽用 Wilder 平滑, 但未
           暴露为独立函数。故只能自实现, 改用 numba 加速 (逐位一致)。
    """
    x = np.asarray(x, float)
    n = len(x)
    if n < period:
        return np.full(n, np.nan)
    # 种子保留在 numpy 侧求 (pairwise), 之后交给 numba 递归
    _warn_degenerate('wilder_smooth', x)
    return _wilder_core(x, np.mean(x[:period]), int(period))


@njit(cache=True)
def _ema_core(x, seed, period, k):
    """EMA 递归部分 (种子由调用方用 numpy 的 np.mean 提供)。

    [优化] 2026-09-30 同 _wilder_core —— 种子留在 numpy 侧保证逐位一致,
           递归进 numba。9 组用例 bit 全等, 实测 T=1200 加速 ~134x。
    """
    n = len(x)
    r = np.full(n, np.nan)
    if n < period:
        return r
    r[period - 1] = seed
    for i in range(period, n):
        if np.isnan(r[i - 1]):
            r[i] = np.nan
        else:
            r[i] = (x[i] - r[i - 1]) * k + r[i - 1]
    return r


def _feature_ema(x: np.ndarray, period: int = 20) -> np.ndarray:
    """EMA: 递归计算. k=2/(p+1), 初始值=SMA.

    [核实] 2026-09-30 与 `talib.EMA` 逐位对拍 (T=300):
             干净数据 / 中段 NaN  → **逐位一致, max|diff| = 0.0**
             **前导 NaN          → NaN 位完全不同** (本实现整段 NaN)
           根因: TA-Lib 走原生 `startIdx` 语义, 会**前移 lookback** 直到凑够
           period 个有效值再起算, 故前导缺失可恢复; 本实现直接
           `np.mean(x[:period])`, 含 NaN 则种子为 NaN 并沿递归永久传播。
           ⚠ 本 docstring 旧版写「talib 同语义」, 在**前导 NaN** 上不成立,
             已于 2026-09-30 更正; 保留此说明以免再被误当作等价实现。

    [决策] 2026-09-30 **不换 `talib.EMA`** —— 两点理由:
             ① 收益微乎其微: 实测 5.0 µs vs 2.0 µs/列, 而 ema 在全池 139 ms
                期望成本中占比 < 0.1 ms, 换掉省不到万分之一;
             ② 前导 NaN 语义会变 (停牌开盘股从「整段 NaN」变为「可算因子」),
                属数值 + 持仓口径变更, 须过 AGENTS.md 兼容闸门。
             若将来决定统一, 正确做法是**补上 startIdx 前移**而非直接换库。

    [优化] 2026-09-30 递归 → numba, **逐位一致**。**本次只改速度, 不改
      NaN 语义** —— 上面的前导 NaN 行为属产品决策, 未获授权不动。
    [修复] 2026-09-30 P1-11: 补回 numba 内核丢失的退化输入告警 (只增告警, 不改值)。
    """
    x = np.asarray(x, float)
    n = len(x)
    if n < period:
        return np.full(n, np.nan)
    k = 2.0 / (period + 1)
    _warn_degenerate('ema', x)
    return _ema_core(x, np.mean(x[:period]), int(period), k)


def _feature_bbwidth(close: np.ndarray, period: int = 20) -> np.ndarray:
    """布林带宽度 = (上轨-下轨)/中轨. talib 对齐.
    [修复] 2026-07-09 NaN 透传, 对齐 WQ 规范: talib 在停牌/冷启动返回 NaN, 不应被填 0
           伪装成"最窄布林带"; middle 为 NaN 或 <=0 时返回 NaN (NaN=缺失, 不参与截面排名)."""
    c = np.asarray(close, float)
    upper, middle, lower = talib.BBANDS(c, timeperiod=period, nbdevup=2, nbdevdn=2, matype=0)
    # [修复] 2026-07-09 middle NaN/<=0 → NaN (WQ: 缺失不排名); errstate 抑制 0 除警告
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(middle > 0, (upper - lower) / middle, np.nan)


def _feature_stddev(close: np.ndarray, period: int = 20) -> np.ndarray:
    """标准差. talib 对齐."""
    c = np.asarray(close, float)
    return talib.STDDEV(c, timeperiod=period, nbdev=1)


def _feature_adx(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """ADX - 平均趋向指数. talib 对齐."""
    h, l, c = np.asarray(high, float), np.asarray(low, float), np.asarray(close, float)
    return talib.ADX(h, l, c, timeperiod=period)


def _feature_cci(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """CCI - 商品通道指数. talib 对齐."""
    h, l, c = np.asarray(high, float), np.asarray(low, float), np.asarray(close, float)
    return talib.CCI(h, l, c, timeperiod=period)


def _feature_macd(close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> np.ndarray:
    """MACD 柱状图 = 2*(DIF-DEA). talib 对齐."""
    c = np.asarray(close, float)
    dif, dea, hist = talib.MACD(c, fastperiod=fast, slowperiod=slow, signalperiod=signal)
    return 2 * (dif - dea)


def _feature_trima(close: np.ndarray, period: int = 40) -> np.ndarray:
    """TRIMA - 三角移动平均. talib 对齐."""
    c = np.asarray(close, float)
    return talib.TRIMA(c, timeperiod=period)


def _feature_tsf(close: np.ndarray, period: int = 7) -> np.ndarray:
    """TSF - 时间序列预测. talib 对齐."""
    c = np.asarray(close, float)
    return talib.TSF(c, timeperiod=period)


def _feature_kama(close: np.ndarray, period: int = 30) -> np.ndarray:
    """KAMA - 卡夫曼自适应移动平均. talib 对齐."""
    c = np.asarray(close, float)
    return talib.KAMA(c, timeperiod=period)


def _feature_wma(close: np.ndarray, period: int = 20) -> np.ndarray:
    """WMA - 加权移动平均. talib 对齐."""
    c = np.asarray(close, float)
    return talib.WMA(c, timeperiod=period)


def _feature_dema(close: np.ndarray, period: int = 20) -> np.ndarray:
    """DEMA - 双指数移动平均. talib 对齐."""
    c = np.asarray(close, float)
    return talib.DEMA(c, timeperiod=period)


@njit(cache=True)
def _hv_core(rets, period):
    """滚动窗口年化波动率 (×100), 跳过 NaN。

    [优化] 2026-09-30 Phase 1b numba 化。**逐位一致**: 复刻 np.nanstd(ddof=1)
           的两趟 pairwise 结构; 乘子顺序严格保留 `((std * sqrt(252)) * 100)`。
    [保持] 有效值 < 2 时 NaN (原 `_hv_std` 显式守卫, 且**不发** warning,
           故此处无需补发)。
    """
    n = len(rets)
    out = np.full(n, np.nan)
    buf = np.empty(period, dtype=np.float64)
    dev = np.empty(period, dtype=np.float64)
    ws = _pw_workspace(period)
    for i in range(period - 1, n):
        cnt = 0
        for j in range(i - period + 1, i + 1):
            v = rets[j]
            if not np.isnan(v):
                buf[cnt] = v
                cnt += 1
        if cnt >= 2:
            mean = _pairwise_sum(buf, 0, cnt, ws) / cnt
            for k in range(cnt):
                d = buf[k] - mean
                dev[k] = d * d
            out[i] = np.sqrt(_pairwise_sum(dev, 0, cnt, ws) / (cnt - 1)) * np.sqrt(252.0) * 100.0
    return out


def _feature_hv(close: np.ndarray, period: int = 20) -> np.ndarray:
    """历史波动率: 日收益率年化标准差 x100.
    [修复] 2026-07-09 np.std→nanstd, 对齐 WQ 规范: 窗口内 NaN(停牌)应跳过, 用剩余有效值计算;
           与 ts_std(numba nan-aware core) 行为一致, 不再因单日停牌丢弃整段波动率.
    [核实] 2026-09-30 TA-Lib **无对应导出**。⚠ `talib.VOLATILITY` 名字相近但
           **口径不同**: 它是「真实波幅 TR」口径, 本函数是「收盘价对数/简单
           收益率」的年化标准差。两者不可互换 (数值与含义都不同), 勿替换。
    [已知遗留] 2026-09-29 P3-N17: rets[0]=0 占位 (无前一日收益) 进入首个窗口,
      使首窗波动率轻微低估; 影响极小, 保留占位以维持与 RETURNS 序列的对齐.
    [优化] 2026-09-30 Phase 1b → numba `_hv_core` (逐位一致)。
    [核实] 2026-09-30 上文「与 ts_std 行为一致」**不准确**: hv 走 np.nanstd 的
           **两趟** (先均值, 再偏差平方), 而 `ts_std` 的 `_ts_std_core` 走
           **单趟** `(sq - cnt·mean²)/(cnt-1)`。两者是不同算法, 且单趟式在
           `var << mean²` 时抵消误差更大 (即 ts_std 才是较弱的那个)。
           逐位一致是相对**原 hv 实现**, 不是相对 ts_std。见 astv2升级.md。
    [修复] 2026-09-30 P1-11: 补回 numba 内核丢失的退化输入告警 (只增告警, 不改值)。
           检测对象是**送进内核的 `rets`** 而非 `close` —— `inf` 进 close 后,
           经 `np.diff`/除法可能变成 `nan`(`inf-inf`) 而非 `inf`, 故查 `rets`
           才是内核真正看到的输入。本原语算二阶矩, 带 `square_risk=True`。
    """
    c = np.asarray(close, float)
    if c.ndim != 1:
        raise ValueError(
            f"_rolling 只接受 1D 数组, 收到 {c.ndim}D shape={c.shape}。"
            f"2D 面板需逐列调用。"
        )
    rets = np.diff(c) / np.where(c[:-1] > 0, c[:-1], 1)
    rets = np.insert(rets, 0, 0)
    _warn_degenerate('hv', rets, square_risk=True)
    return _hv_core(rets, int(period))


def _feature_natr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """NATR - 归一化 ATR. talib 对齐."""
    h, l, c = np.asarray(high, float), np.asarray(low, float), np.asarray(close, float)
    return talib.NATR(h, l, c, timeperiod=period)


def _feature_var(close: np.ndarray, period: int = 20) -> np.ndarray:
    """方差. talib 对齐."""
    c = np.asarray(close, float)
    return talib.VAR(c, timeperiod=period)


def _feature_linearreg(close: np.ndarray, period: int = 20) -> np.ndarray:
    """线性回归值. talib 对齐."""
    c = np.asarray(close, float)
    return talib.LINEARREG(c, timeperiod=period)


def _feature_vol_ratio(volume: np.ndarray, short: int = 5, long: int = 20) -> np.ndarray:
    """量比 = SMA(成交量,短期) / SMA(成交量,长期). 无 talib 等价.
    [重构] 2026-07-06 改用 ts_mean (numba @njit 加速)
    [修复] 2026-10-03 P1-16: 删除死形参 close（函数体从未引用, 原被静默忽略）。
        声明同步收窄为 data_vars=['VOLUME']（registry.py）。旧 4 实参表达式
        vol_ratio(CLOSE,VOLUME,s,l) 求值时 TypeError（明确报错优于保留后门
        造成 3 实参新形态静默错位），由 fitness 兜底淘汰；版本切点 2026-10-03。"""
    v = np.asarray(volume, float)
    # [重构] 2026-07-06 改用 ts_mean (numba @njit 加速)
    vs = ts_mean(v, short)
    vl = ts_mean(v, long)
    # [修复] 2026-07-09 NaN 透传, 对齐 WQ 规范: 长期均量 NaN(停牌)或 <=0 时返回 NaN,
    #        不填 0 伪装"地量"; ts_mean 已 nan-aware, 此处仅放行 NaN
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(vl > 0, vs / vl, np.nan)


def _feature_amt_ratio(amount: np.ndarray, short: int = 5, long: int = 20) -> np.ndarray:
    """额比 = 短期均值 / 长期均值
    [重构] 2026-07-06 改用 ts_mean (numba @njit 加速)"""
    a = np.asarray(amount, float)
    # [重构] 2026-07-06 改用 ts_mean (numba @njit 加速)
    ms = ts_mean(a, short)
    ml = ts_mean(a, long)
    # [修复] 2026-07-09 NaN 透传, 对齐 WQ 规范: 长期均值 NaN(停牌)或 <=0 时返回 NaN,
    #        不填 0 伪装"低额比"; 顺带消除 ts_mean(a,long) 重复调用
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(ml > 0, ms / ml, np.nan)


# ============================================================
# 模块九: 诊断类原语 (diagnostic — 不进 GP 默认搜索池)
#   隔离标记；显式白名单含它 → 启动期报错。
# ============================================================
#
# [新增] 2026-09-14 因果检验: 滚动 Granger 因果 F 检验 (granger_f)
#
#   背景: 原语层原本只有 ts_corr / ts_cov (同期相关, 对称), 无法区分
#         "量驱动价 (有向因果)" 与 "量价同期共振 (非因果)"。
#
#   ts_corr(x, y, d)      → 同期相关, 对称, 无方向
#   granger_f(x, y, d, p) → 有向预测力, 不对称: "x 是否为 y 的 Granger 因"
#
#   统计口径 (与 statsmodels.grangercausalitytests 的 ssr_ftest 同构):
#     受限模型   : y_t = a0 + Σ_{i=1..p} a_i·y_{t-i}
#     非受限模型 : y_t = a0 + Σ a_i·y_{t-i} + Σ b_i·x_{t-i}
#     原假设 H0  : b_1 = ... = b_p = 0 (x 的滞后项对预测 y 无增量贡献)
#     F = ((SSR_r - SSR_u) / p) / (SSR_u / df2),  df2 = n - (2p + 1)
#     两个模型共用同一样本 (common sample) → SSR 可比, 避免样本差异污染 F。
#
#   返回值: -log10(p_value), 越大表示"x Granger-cause y"的证据越强。
#           0   = 无证据 (F=0 ⇒ p=1);
#           300 = 数值上限 (p 下溢到 1e-300);
#           NaN = 冷启动 (前 d-1 点) / 有效样本不足 / 数值奇异 / y 为常数。
#
#   统计注意事项 (使用方必读, 陷阱已内建说明):
#     1. 窗口 d 内有效回归行 n = d - p ⇒ df2 = d - 3p - 1。
#        需 d ≥ 3p + 6; **推荐 df2 ≥ 20 (即 d ≥ 3p + 21)**;
#        例: d=60,p=5 → df2=44 ✓;  d=60,p=10 → df2=29 ✓。
#        df2 < 5 时本原语直接返回 NaN, 拒绝输出不可靠统计量。
#     2. 滚动窗口之间互相重叠 ⇒ 相邻时点的输出强相关。
#        **禁止**用"输出序列里有多少个 > 2"来推断 (伪重复);
#        正确判据 = 序列中位数 / 显著比例, 并与**白噪声基准**对照。
#     3. 跨周期检验: 请先在**数据层做非重叠重采样**, 再调用本原语。
#        **不要**用 ts_mean(x, 5) 模拟周频 —— 滚动均值会让窗口重叠加剧, 虚高显著性。
#
#   复杂度: 滑动累加正规方程 O(T·(2p+1)²) + 每窗消元 O((2p+1)³)。
#           (d=60,p=5,T≈1500 约 1ms 量级, 比 ts_corr 慢约两个数量级
#            ⇒ 故独立 diagnostic 分类, 不进 GP 默认搜索池)


@njit(cache=True)
def _accum_row(S, b, Z, t, yv, ku, sign):
    """把第 t 行设计向量累加(+1)/扣除(-1)到正规方程 S/β 中。

    [新增] 2026-09-14 滑动窗口累加子程序 (numba 不支持闭包改外部变量, 故独立成节)
    sign = +1.0 表示进入窗口, -1.0 表示离开窗口。
    """
    for r in range(ku):
        zr = Z[t, r]
        for c in range(ku):
            S[r, c] += sign * zr * Z[t, c]
        b[r] += sign * zr * yv[t]


@njit(cache=True)
def _solve_normal_eq(S, b, k, syy):
    """解正规方程 S·β = b (高斯消元 + 部分主元), 返回 OLS 残差平方和 SSR。

    恒等式: SSR = y'y - β'X'y = syy - β'b  (含截距 OLS 成立)
    奇异 (主元 < 1e-12) → 返回 -1.0, 由调用方转为 NaN。

    [新增] 2026-09-14 纯 numba 实现, 避免在 @njit 内核里依赖 np.linalg/scipy。
    """
    A = np.empty((k, k + 1))
    for r in range(k):
        for c in range(k):
            A[r, c] = S[r, c]
        A[r, k] = b[r]

    for col in range(k):
        # 部分主元: 选绝对值最大的行, 提升数值稳定性
        piv = col
        best = abs(A[col, col])
        for r in range(col + 1, k):
            v = abs(A[r, col])
            if v > best:
                best = v
                piv = r
        if best < 1e-12:
            return -1.0
        if piv != col:
            for c in range(col, k + 1):
                tmp = A[col, c]
                A[col, c] = A[piv, c]
                A[piv, c] = tmp
        pv = A[col, col]
        for r in range(col + 1, k):
            f = A[r, col] / pv
            if f != 0.0:
                for c in range(col, k + 1):
                    A[r, c] -= f * A[col, c]

    beta = np.empty(k)
    for r in range(k - 1, -1, -1):
        s = A[r, k]
        for c in range(r + 1, k):
            s -= A[r, c] * beta[c]
        beta[r] = s / A[r, r]

    ssr = syy
    for r in range(k):
        ssr -= beta[r] * b[r]
    return ssr


@njit(cache=True)
def _granger_f_core(x, y, d, p):
    """滚动 Granger F 统计量内核 → (F, df2)。

    受限模型 = 非受限设计矩阵的**前 p+1 列** (截距 + y 滞后),
    故只需累加一份 (2p+1) 阶正规方程, 受限模型取其左上 (p+1)×(p+1) 子块。

    [新增] 2026-09-14 因果检验内核。
    """
    n_total = len(y)
    F_out = np.full(n_total, np.nan)
    df2_out = np.full(n_total, np.nan)
    ku = 2 * p + 1
    kr = p + 1

    # 参数下限: d > p (窗口内至少 1 行有效) 且 df2 = d-3p-1 >= 5
    if d <= p or d - 3 * p - 1 < 5:
        return F_out, df2_out

    # 1) 预计算设计矩阵 Z[t] = [1, y_{t-1..t-p}, x_{t-1..t-p}] 与有效性标记
    #    有效性: y[t] 及两族滞后项全部非 NaN (两模型共用样本 ⇒ 一次判定)
    Z = np.zeros((n_total, ku))
    ok = np.zeros(n_total, dtype=np.int64)
    for t in range(p, n_total):
        good = not np.isnan(y[t])
        if good:
            for j in range(1, p + 1):
                if np.isnan(y[t - j]) or np.isnan(x[t - j]):
                    good = False
                    break
        if good:
            Z[t, 0] = 1.0
            for j in range(1, p + 1):
                Z[t, j] = y[t - j]
                Z[t, p + j] = x[t - j]
            ok[t] = 1

    # 2) 滑动累加正规方程 S(ku×ku) / b(ku) / syy / cnt
    S = np.zeros((ku, ku))
    b = np.zeros(ku)
    syy = 0.0
    cnt = 0

    # 初始窗口 i = d-1 覆盖回归行 t ∈ [p, d-1]
    for t in range(p, d):
        if ok[t] == 1:
            _accum_row(S, b, Z, t, y, ku, 1.0)
            syy += y[t] * y[t]
            cnt += 1

    for i in range(d - 1, n_total):
        if i > d - 1:
            # 进入窗口: 行 i;  离开窗口: 行 i-d+p
            if ok[i] == 1:
                _accum_row(S, b, Z, i, y, ku, 1.0)
                syy += y[i] * y[i]
                cnt += 1
            rem = i - d + p
            if rem >= p and ok[rem] == 1:
                _accum_row(S, b, Z, rem, y, ku, -1.0)
                syy -= y[rem] * y[rem]
                cnt -= 1

        df2 = cnt - ku
        # y 为常数 (syy<=0) / 样本不足 ⇒ 拒绝给出统计量
        if df2 >= 5 and cnt >= kr + 5 and syy > 0.0:
            ssr_u = _solve_normal_eq(S, b, ku, syy)
            if ssr_u >= 0.0:
                # 受限模型: 取左上 kr×kr 子块 (显式拷贝, 避免非连续视图)
                S_r = np.empty((kr, kr))
                for r in range(kr):
                    for c in range(kr):
                        S_r[r, c] = S[r, c]
                b_r = np.empty(kr)
                for r in range(kr):
                    b_r[r] = b[r]
                ssr_r = _solve_normal_eq(S_r, b_r, kr, syy)
                if ssr_r >= 0.0:
                    num = ssr_r - ssr_u
                    if num < 0.0:
                        num = 0.0  # 浮点误差容许: 嵌套模型必有 SSR_r >= SSR_u
                    if ssr_u > 1e-300:
                        F_out[i] = (num / p) / (ssr_u / df2)
                        df2_out[i] = df2

    return F_out, df2_out


def granger_f(x, y, d=60, lag=5):
    """滚动 Granger 因果 F 检验: "x 是否为 y 的 Granger 因" (方向 x → y)。

    [新增] 2026-09-14 因果检验原语 (diagnostic 分类, 不进 GP 默认搜索池)。

    Args:
        x:   候选"因"序列 (1D), 如 VOLUME / AMOUNT
        y:   被预测序列 (1D), 如 CLOSE / RETURNS
        d:   滚动窗口长度 (bar 数), 默认 60
        lag: 滞后阶数 p, 默认 5

    Returns:
        np.ndarray (与输入等长): -log10(p_value), 越大因果证据越强。
        NaN 的四种来源:
          ① 冷启动 (前 d-1 点);
          ② 有效样本不足 (df2 = d-3p-1 < 5);
          ③ 数值奇异 (滚动窗内设计矩阵退化, 如 y 在窗内为常数);
          ④ **[边界] x 恰为 y 的滞后 k 位且 k < p**: 此时 x 的滞后项
             x_{t-i} = y_{t-k-i} 与受限模型的自回归项 y_{t-1..t-p} **完全重复**,
             设计矩阵精确奇异 ⇒ 该窗全为 NaN (实测 k≥p 即恢复正常)。
             语义上"测 y 对自身滞后的因果"本不成立, 故返回 NaN 属安全失败;
             但**全 NaN 是静默的**, 若结果意外全空请先排查此项。
             [实测 2026-09-14] p=5 时 k=1,2,3,4 全 NaN, k=5,6,10 正常。

    参数选择 (实测功效曲线, 2026-09-14):
        滚动窗口 Granger 功效依赖 df2 = d-3p-1, **默认 d=60 偏保守**。
        同一 DGP (N=1750, p=5) 下稳定检出所需的真实效应 beta:
          d=60  → beta≈0.32    (额外解释力 ~10%)
          d=120 → beta≈0.20    (~4%)
          d=250 → beta≈0.13    (~1.7%)
        ⇒ 下结论(尤其"不显著"类结论)时建议 **d 取 120~250**;
          用 d=60 得到的"不显著"不能排除 10% 量级的弱因果。
          上表即 **MDE (最小可检出效应)**; 完整论证见 `ft2/量价因果检验报告.md`。

    用法 (DSL):
        "granger_f(VOLUME, CLOSE, 60, 5) > 2"     # p < 0.01: 量 → 价
        "granger_f(CLOSE, VOLUME, 60, 5) > 2"     # 反向: 价 → 量
    两个方向结论可以相反 —— 这正是它相对 ts_corr (对称相关) 的核心价值。

    注意: 本原语**不**跨周期; 需要周频/双周频结论时, 请先做数据层非重叠重采样,
          再对重采样后的序列调用 (禁止用 ts_mean 模拟周期, 会虚高显著性)。

    GP 可用性 (2026-09-14 契约7 落地后):
        本原语属 `diagnostic`（诊断隔离标记），**不可搜索**——三条路径全部封死：
          · GP 默认池不遍历该分类；
          · 范围解析硬黑名单（显式列入 = 启动期报错，非静默剔除）；
          · 验证侧白名单亦不含它。
        设计意图是"诊断层工具不应被 GP 随机嵌进信号树"。需要在 GP 内做因果门控时，
        应作为正式特性立项（例如独立的"门控前置"阶段），而不是把它塞回搜索池。
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.ndim != 1 or y.ndim != 1:
        raise ValueError(
            f"granger_f 只接受 1D 数组, 收到 x.ndim={x.ndim}, y.ndim={y.ndim}。"
            f"2D 面板需逐列调用。"
        )
    if x.shape[0] != y.shape[0]:
        raise ValueError(
            f"granger_f 需要等长序列, 收到 len(x)={x.shape[0]}, len(y)={y.shape[0]}"
        )
    d = _validate_window(d, 'granger_f')
    p = _validate_window(lag, 'granger_f')
    if p > 12:
        raise ValueError(
            f"granger_f 滞后阶数 lag={lag} 过大 (上限 12, 否则 (2p+1) 阶矩阵消元开销失控)"
        )

    F, df2 = _granger_f_core(x, y, d, p)

    out = np.full(y.shape[0], np.nan)
    m = np.isfinite(F) & np.isfinite(df2)
    if m.any():
        # [新增] 2026-09-14 惰性导入: 仅本原语需要 scipy, ft2 核心默认不引入 scipy 依赖
        # 说明: scipy.stats 首次导入约 0.8s (一次性, 每进程只付一次);
        #       ICValidator 等已有模块也依赖 scipy, 常规分析流程中该成本常已被摊掉。
        from scipy import stats as _st
        with np.errstate(invalid='ignore', under='ignore'):
            pv = _st.f.sf(F[m], p, df2[m])
        # p 下溢 → 上限 300 (对应 p ≤ 1e-300), 避免 inf 污染下游
        out[m] = -np.log10(np.clip(pv, 1e-300, 1.0))
    return out


# [重构] 2026-07-15 模块九~十一 (注册/变量/用户API) 已移到 registry.py
# functions.py 现在只保留纯原语实现 (模块一~八)
