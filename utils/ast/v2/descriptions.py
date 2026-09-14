"""原语描述表（集中维护）— 智能体/人理解"每个原语做什么"的语义出口。

[定位] 2026-09-14：此前 `description` 覆盖率仅 2/90（2%），"理解函数逻辑"完全
  依赖读源码。本表把 90 条补到 100%——供智能体（LLM）做实验规划、供人 review、
  供"原语手册"生成（tmp/gen_primitive_manual.py → docs/原语手册.md）。

[与 registry.py 的关系]
  · `register(..., description='...')` 显式给定的优先（如 granger_f / beta）；
  · 未给时由本表兜底（register 内合并）⇒ **无需改 90 行 register 调用**；
  · 集中一处便于 review：想改描述只动这里，不动注册行。

[写法] 一句话三要素（≤60 字）：做什么 + 用途（何时用）+ 关键输出语义。
  参数池不在这里重复（元数据 param_pool 已有），只说"w=回看窗口"。

[维护] 新增原语时在此补一条；标 `TODO` 的表示待作者确认。
"""

from typing import Dict

DESCRIPTIONS: Dict[str, str] = {
    # ── 时序基础统计 (ts_) ──
    'ts_mean':        '滚动均值。用途：平滑去噪、趋势基线（价格相对均线偏离）。前 w-1 期 NaN。',
    'ts_std':         '滚动标准差。用途：波动幅度、通道宽度。',
    'ts_sum':         '滚动求和。用途：区间累计（如 n 日累计量）。',
    'ts_max':         '窗口内最大值。用途：区间高点（距峰、突破判断）。',
    'ts_min':         '窗口内最小值。用途：区间低点。',
    'ts_median':      '窗口内中位数。用途：抗极值的稳健中枢。',
    'ts_skew':        '滚动偏度。用途：分布不对称性（收益左偏/右偏）。',
    'ts_kurt':        '滚动峰度。用途：尾部厚度（极端行情风险）。',
    'ts_var':         '滚动方差（std 的平方）。',
    'ts_product':     '窗口内连乘。用途：区间复利因子。',
    'ts_quantile':    '窗口内 p 分位数值（p=0.5 即中位数）。用途：稳健刻度、通道边界。',
    # ── 时序回归/趋势 ──
    'ts_slope':       '序列对时间的滚动回归斜率。用途：趋势方向与强度。',
    'ts_intercept':   '序列对时间的滚动回归截距。',
    'ts_predict':     '序列对时间回归的线性外推值（下一期预测）。',
    'ts_resid':       '序列对时间回归的残差（当前值相对趋势线的偏离）。用途：去趋势后的偏离度。',
    'ts_rsq':         '序列对时间回归的 R²。用途：趋势的"干净程度"（解释度）。',
    'ts_ar_resid':    'AR(1) 自回归残差。用途：剔除自相关后的"新信息"。',
    'reg_slope':      '双变量滚动回归 y~x 的斜率。用途：y 对 x 的敏感度（暴露/beta）。',
    'reg_intercept':  '双变量滚动回归 y~x 的截距。',
    'reg_resid':      '双变量滚动回归 y~x 的残差。用途：y 中 x 解释不了的部分。',
    'reg_predict':    '双变量滚动回归 y~x 的拟合/预测值。',
    'reg_rsq':        '双变量滚动回归 y~x 的 R²。用途：x 对 y 的解释力。',
    # ── 时序位置/极值 ──
    'ts_argmax':      '窗口内最大值距今的期数（0=当前即峰）。用途：距峰天数。',
    'ts_argmin':      '窗口内最小值距今的期数（0=当前即谷）。用途：距谷天数。',
    'ts_av_diff':     '当前值 − 窗口均值。用途：偏离度（超买超卖）。',
    # ── 时序变换 ──
    'ts_rank':        '当前值在窗口内的分位排名 (0,1]。用途：相对位置（高分位=近期高位）。',
    'ts_zscore':      '(当前值 − 窗口均值) / 标准差。用途：标准化偏离幅度。',
    'ts_scale':       '窗口内线性缩放至 [0,1]。',
    'ts_delta':       '一阶差分 x − x[d]（延迟 d 期）。用途：变化量。',
    'ts_roc':         '变化率 (x / x[d] − 1) × 100。用途：区间涨幅百分比。',
    # ── 时序延迟/衰减 ──
    'ts_delay':       '延迟 d 期的值（x[t-d]）。',
    'ts_decay_linear': '线性衰减加权平均（近端权重线性更大）。用途：平滑且重近轻远。',
    'ts_step':        '窗口内符号持续性：是否从未翻负（全部 ≥0）。输出 0/1。',
    # ── 时序相关 ──
    'ts_corr':        '滚动 Pearson 相关系数（x 与 y）。用途：同步性/共振。',
    'ts_cov':         '滚动协方差（x 与 y）。',
    'ts_autocorr':    '滚动自相关（x 与其 lag 期前自身的相关）。用途：趋势延续性/记忆性。',
    # ── 扩张统计（起始→当前，无固定窗口；min_p=最少样本数）──
    'expanding_mean':      '扩张均值：起始至当前的全历史均值。用途：长期基线。',
    'expanding_median':    '扩张中位数：起始至当前的中位数。',
    'expanding_std':       '扩张标准差：起始至当前的标准差。',
    'expanding_percentile': '扩张分位数值（nearest-rank，与 ts_quantile 口径一致）。',
    # ── 其他时序 ──
    'ts_hump':        '窗口内驼峰形态检测（先涨后跌、中间高两端低）。输出 0/1。',
    'persist':        '信号持续性：最近 n 期是否连续同向（>0）。输出 0/1。用途：滤单日噪声、确认信号。',
    'beta':           'Beta 系数 = Cov(y,x)/Var(x)：y 相对 x（市场）的暴露。',

    # ── 截面 (cs_)：需完整 2D 面板（多标的横截面），单品种择时不可用 ──
    'cs_rank':        '截面排名，归一化至 (0,1]（并列取最小排名）。用途：横截面选股排序。',
    'cs_zscore':      '截面 z 分数（去均值、除标准差）。用途：跨标的可比强度。',
    'cs_scale':       '截面线性缩放至 [0,1]。',
    'cs_quantile':    '截面分位值（可指定插值方式）。用途：稳健的横截面排序。',
    'cs_winsorize':   '截面缩尾：按 std 倍数截断极值。用途：抑制异常值对截面统计的污染。',
    'cs_normalize':   '截面归一化：缩放至 [0,1]；use_std=True 时先 zscore 再缩放。',

    # ── 技术指标 (ta-lib 对齐) ──
    'ema':            '指数移动平均（递归，k=2/(p+1)，初始值 SMA）。用途：快速趋势线。',
    'wma':            '加权移动平均（线性权重，近端权重大）。',
    'dema':           '双指数移动平均 EMA(EMA)，比 EMA 滞后更小。',
    'kama':           '自适应移动平均（按效率比自动调节平滑系数）。',
    'trima':          '三角移动平均（双重 SMA，比 SMA 更平滑）。',
    'tsf':            '时序预测（滚动线性回归外推下一期）。',
    'linearreg':      '滚动线性回归的拟合值（当前期）。',
    'atr':            '平均真实波幅（TR 的 Wilder 平滑）。用途：波动幅度、止损宽度。',
    'atr_sma':        'TR 的简单滚动均值（V4 兼容版，非 Wilder）。',
    'natr':           '归一化 ATR = ATR/收盘价。用途：跨标的可比的波动率。',
    'stddev':         '滚动标准差（talib 对齐版）。',
    'var':            '滚动方差（talib 对齐版）。',
    'hv':             '历史波动率（对数收益的滚动标准差）。',
    'bb_width':       '布林带宽度 = (上轨 − 下轨) / 中轨。用途：波动扩张/收缩。',
    'rsi':            '相对强弱指数，中心化至 [-1,1]（talib 对齐）。用途：超买超卖、动量反转。',
    'macd':           'MACD 柱 = 2 × (DIF − DEA)（非 DIF 本身）。用途：动量加速/衰竭。',
    'adx':            '平均趋向指数（Wilder 平滑）。用途：趋势强度（趋势市 vs 震荡市）。',
    'cci':            '商品通道指数（偏离均值的标准化）。用途：超买超卖、通道突破。',
    'vol_ratio':      '量比 = 短期均量 / 长期均量（默认 5/20）。用途：放量/缩量识别。',
    'amt_ratio':      '额比 = 短期均额 / 长期均额（默认 5/20）。用途：资金活跃度。',
    'wilder_smooth':  'Wilder 平滑（递归 S=(S_prev×(p−1)+x)/p，初始值 SMA）。ATR/RSI 同款平滑。',

    # ── 数学（逐元素；无窗口/无历史）──
    'abs':            '绝对值（幅度）。',
    'cos':            '余弦（周期振荡映射，值域 [-1,1]）。',
    'exp':            '指数 e^x。⚠️ 大输入易溢出（先标准化再用）。',
    'gauss':          'exp(−x²)：钟形，峰在 0，两端快速衰减。',
    'log':            '自然对数。⚠️ 非正输入 → NaN（先取 abs 或偏移）。',
    'logret':         '对数收益 log(x / x[d−1])（隐含延迟 1 期）。用途：标准化收益。',
    'max':            '逐元素取大者（双参数）。',
    'min':            '逐元素取小者（双参数）。',
    'neg':            '取负 −x（方向反转）。',
    'p4':             'exp(−x⁴)：平顶陡降，对微小变化不敏感（比 gauss 更"方"）。',
    'relu':           'max(x, 0)：负值截断（半波整流）。',
    'sigmoid':        '1/(1+e^−x)，值域 (0,1)。单调 S 形压缩。',
    'sign':           '符号函数：−1 / 0 / +1。',
    'signed_power':   'sign(x)×|x|^e：保方向的幂变换（e>1 放大极端，e<1 压缩幅度）。',
    'sin':            '正弦（周期振荡映射）。',
    'softsign':       'x/(1+|x|)，值域 (−1,1)：tanh 的多项式尾版（极端值仍有区分度）。',
    'sqrt':           '平方根。⚠️ 负数 → NaN。',
    'square_sigmoid': 'x²/(1+x²)：倒钟形（谷在 0，越极端越接近 1）。',
    'tanh':           '双曲正切，值域 (−1,1)。',

    # ── 统计检验（诊断层，不进搜索池）──
    'granger_f':      '滚动 Granger 因果 F 检验（x 是否为 y 的因），返回 −log10(p)：越大证据越强；'
                      'NaN=冷启动/样本不足。诊断工具，禁入 GP 循环（见 ft2优化方案 §P1）。',
}


# ============================================================
# 业务族（横跨 category 边界）— 业务视角的分组
# ============================================================
# [定位] 2026-09-14：`category` 是"实现来源"分组（talib / 自研 ts_ / 数学），
#   不是业务逻辑——例如"趋势"这件事，`ta` 的 ema 与 `ts` 的 ts_slope 本该在一起。
#   本表提供**业务视角分组**（12 族，每个都是能脱口而出的词）：
#     ① 手册按业务族重排 → 智能体/人"一眼看全某类工具"
#     ② 将来若需"按业务族聚焦"，数据已就绪
#   **不替代 category**：建池 / 隔离 / category_weights 仍用 category。
BUSINESS_GROUP_TITLES: Dict[str, str] = {
    'trend':         '趋势 / 均线',
    'momentum':      '动量 / 振荡',
    'volatility':    '波动 / 风险',
    'volume':        '量能',
    'location':      '位置 / 极值 / 标准化',
    'relation':      '关系 / 回归',
    'stats':         '基础统计',
    'confirm':       '形态确认',
    'transform':     '变换 / 预处理',
    'cross_section': '截面（需 2D 面板）',
    'math':          '数学（逐元素）',
    'diagnostic':    '诊断（不进池）',
}

BUSINESS_GROUPS: Dict[str, str] = {
    # ── 趋势 / 均线（含 ts 的回归族与 ta 的均线族）──
    'ts_slope': 'trend', 'ts_intercept': 'trend', 'ts_predict': 'trend', 'ts_rsq': 'trend',
    'ema': 'trend', 'wma': 'trend', 'dema': 'trend', 'kama': 'trend', 'trima': 'trend',
    'tsf': 'trend', 'linearreg': 'trend', 'adx': 'trend',
    # ─ 动量 / 振荡 ──
    'ts_delta': 'momentum', 'ts_roc': 'momentum',
    'rsi': 'momentum', 'macd': 'momentum', 'cci': 'momentum',
    # ── 波动 / 风险 ──
    'ts_std': 'volatility', 'ts_var': 'volatility',
    'atr': 'volatility', 'atr_sma': 'volatility', 'natr': 'volatility',
    'stddev': 'volatility', 'var': 'volatility', 'hv': 'volatility', 'bb_width': 'volatility',
    # ── 量能 ──
    'vol_ratio': 'volume', 'amt_ratio': 'volume',
    # ── 位置 / 极值 / 标准化 ──
    'ts_rank': 'location', 'ts_zscore': 'location', 'ts_scale': 'location',
    'ts_quantile': 'location', 'ts_max': 'location', 'ts_min': 'location',
    'ts_argmax': 'location', 'ts_argmin': 'location', 'ts_av_diff': 'location',
    # ── 关系 / 回归 ──
    'ts_corr': 'relation', 'ts_cov': 'relation', 'ts_autocorr': 'relation',
    'ts_resid': 'relation', 'ts_ar_resid': 'relation', 'beta': 'relation',
    'reg_slope': 'relation', 'reg_intercept': 'relation', 'reg_resid': 'relation',
    'reg_predict': 'relation', 'reg_rsq': 'relation',
    # ── 基础统计 ──
    'ts_mean': 'stats', 'ts_median': 'stats', 'ts_sum': 'stats', 'ts_product': 'stats',
    'ts_skew': 'stats', 'ts_kurt': 'stats',
    'expanding_mean': 'stats', 'expanding_median': 'stats', 'expanding_std': 'stats',
    'expanding_percentile': 'stats',
    # ── 形态确认 ──
    'persist': 'confirm', 'ts_step': 'confirm', 'ts_hump': 'confirm',
    # ─ 变换 / 预处理 ──
    'logret': 'transform', 'ts_delay': 'transform', 'ts_decay_linear': 'transform',
    'wilder_smooth': 'transform',
    # ── 截面 ──
    'cs_rank': 'cross_section', 'cs_zscore': 'cross_section', 'cs_scale': 'cross_section',
    'cs_winsorize': 'cross_section', 'cs_quantile': 'cross_section',
    'cs_normalize': 'cross_section',
    # ── 数学 ─
    'abs': 'math', 'cos': 'math', 'exp': 'math', 'gauss': 'math', 'log': 'math',
    'max': 'math', 'min': 'math', 'neg': 'math', 'p4': 'math', 'relu': 'math',
    'sigmoid': 'math', 'sign': 'math', 'signed_power': 'math', 'sin': 'math',
    'softsign': 'math', 'sqrt': 'math', 'square_sigmoid': 'math', 'tanh': 'math',
    # ── 诊断 ──
    'granger_f': 'diagnostic',
}
