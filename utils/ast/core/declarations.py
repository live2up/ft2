# -*- coding: utf-8 -*-
"""
utils/ast/core/declarations.py — 原语声明数据（纯数据，零引擎依赖）
=============================================================================
[物化] 2026-10-04: 89 原语声明 + 63 变量声明 + beta 宏 + 分类表，
逐条物化自冻结 v2 注册表（tmp/codegen_ast_core.py 生成）。
[实验] 2026-10-04: ts_var 自原语声明（89→88）转宏（TS_VAR_MACRO，v3 先行）。

=============================================================================
【一】架构位置 —— core 资产层：唯一声明源（引擎只解释, 不定义）
  结构位置    core 三件套之一; v2/v3 引擎启动时读取本表构造各自的
              FuncSpec / 注册表 —— 声明的解释（值域规则 / arity 推导 /
              变量校验）是引擎层的事, 本文件不解释
  数据形态    纯数据零引擎依赖: 本文件不 import 任何引擎模块
  权威性      DECLARATIONS 的 description 字段是每个原语的**唯一权威
              语义描述** —— 其他文档（AI.md / 语法出口 / 各文件头注释）
              只可引用不得复制改写, 防双源漂移（v2 descriptions.py 的
              granger_f 死文本即教训）
=============================================================================
【二】数据功能说明
  DECLARATIONS           88 条原语声明, dict[name → dict]:
                           func          内核函数名字符串（经
                                         __init__.resolve_primitive 解析:
                                         .functions 单源）
                           category      9 分类之一（VALID_FUNC_CATEGORIES:
                                         cross_section / diagnostic / location /
                                         math / momentum / relation / stats /
                                         trend / volatility）
                           data_args     前 N 个位置实参为数据（缺省 1）
                           param_pool    标量候选池（搜索侧采样偏好, 非硬闸;
                                         元素为 int 标量或等长 tuple）
                           param_ranges  ParamRange 形态 dict 列表
                                         (name / dtype / min_val / max_val /
                                         pool / hard)
                           data_vars     语义数据形参名, 如
                                         ('HIGH', 'LOW', 'CLOSE')
                           description   权威语义描述
  VARIABLES              63 条变量声明 (前缀, 分类, is_prefix, 描述):
                         61 个具名变量（CLOSE / VOLUME / 市场宽度族 …）
                         + 2 个前缀族（is_prefix=True）
  BETA_MACRO             内置宏模板数据 (name / params / body / category /
                         description / param_pool) —— body 为 DSL 字符串,
                         引擎 parse 后成为展开期模板（v3 MacroTemplate）
  TS_VAR_MACRO           同上（ts_var 转宏实验, 2026-10-04）
  VALID_FUNC_CATEGORIES  合法分类 frozenset（引擎注册期校验用）
func 名解析: .functions 单源（见 __init__.resolve_primitive）
"""

VALID_FUNC_CATEGORIES = frozenset(['cross_section', 'diagnostic', 'location', 'math', 'momentum', 'relation', 'stats', 'trend', 'volatility'])

DECLARATIONS = {
    'abs': dict(func='safe_abs', category='math', description='绝对值（幅度）。'),
    'adx': dict(func='_feature_adx', category='trend', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14, 20), description='平均趋向指数（Wilder 平滑）。用途：趋势强度（趋势市 vs 震荡市）。'),
    'amt_ratio': dict(func='_feature_amt_ratio', category='momentum', data_args=1, data_vars=('AMOUNT',), param_pool=((5, 20),), description='额比 = 短期均额 / 长期均额（默认 5/20）。用途：资金活跃度。'),
    'atr': dict(func='_feature_atr', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14,), description='平均真实波幅（TR 的 Wilder 平滑）。用途：波动幅度、止损宽度。'),
    'atr_sma': dict(func='_feature_atr_sma', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14,), description='TR 的简单滚动均值（V4 兼容版，非 Wilder）。'),
    'bb_width': dict(func='_feature_bbwidth', category='volatility', param_pool=(10, 20, 60), description='布林带宽度 = (上轨 − 下轨) / 中轨。用途：波动扩张/收缩。'),
    'cci': dict(func='_feature_cci', category='momentum', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14, 20), description='商品通道指数（偏离均值的标准化）。用途：超买超卖、通道突破。'),
    'cos': dict(func='cos', category='math', description='余弦（周期振荡映射，值域 [-1,1]）。'),
    'cs_normalize': dict(func='cs_normalize', category='cross_section', description='截面归一化：缩放至 [0,1]；use_std=True 时先 zscore 再缩放。'),
    'cs_quantile': dict(func='cs_quantile', category='cross_section', description='截面分位值（可指定插值方式）。用途：稳健的横截面排序。'),
    'cs_rank': dict(func='cs_rank', category='cross_section', description='截面排名，归一化至 (0,1]（并列取最小排名）。用途：横截面选股排序。'),
    'cs_scale': dict(func='cs_scale', category='cross_section', param_ranges=(dict(name='scale', dtype='float', min_val=0.5, max_val=2.0, pool=None, hard=False),), description='截面线性缩放至 [0,1]。'),
    'cs_winsorize': dict(func='cs_winsorize', category='cross_section', param_ranges=(dict(name='std', dtype='float', min_val=2.0, max_val=5.0, pool=None, hard=False),), description='截面缩尾：按 std 倍数截断极值。用途：抑制异常值对截面统计的污染。'),
    'cs_zscore': dict(func='cs_zscore', category='cross_section', description='截面 z 分数（去均值、除标准差）。用途：跨标的可比强度。'),
    'dema': dict(func='_feature_dema', category='trend', param_pool=(10, 20, 60), description='双指数移动平均 EMA(EMA)，比 EMA 滞后更小。'),
    'ema': dict(func='_feature_ema', category='trend', param_pool=(5, 10, 20, 60), description='指数移动平均（递归，k=2/(p+1)，初始值 SMA）。用途：快速趋势线。'),
    'exp': dict(func='safe_exp', category='math', description='指数 e^x。⚠️ 大输入易溢出（先标准化再用）。'),
    'expanding_mean': dict(func='expanding_mean', category='stats', param_pool=(20, 60), description='扩张均值：起始至当前的全历史均值。用途：长期基线。'),
    'expanding_median': dict(func='expanding_median', category='stats', param_pool=(20, 60), description='扩张中位数：起始至当前的中位数。'),
    'expanding_percentile': dict(func='expanding_percentile', category='stats', param_pool=((0.1, 20), (0.5, 20), (0.9, 20)), description='扩张分位数值（nearest-rank，与 ts_quantile 口径一致）。'),
    'expanding_std': dict(func='expanding_std', category='stats', param_pool=(20, 60), description='扩张标准差：起始至当前的标准差。'),
    'gauss': dict(func='safe_gauss', category='math', description='exp(−x²)：钟形，峰在 0，两端快速衰减。'),
    'granger_f': dict(func='granger_f', category='diagnostic', data_args=2, param_pool=((60, 5), (120, 5), (60, 10), (120, 10)), description='滚动 Granger 因果检验 (x 是否为 y 的因), 返回 -log10(p), 越大因果证据越强; NaN=冷启动/样本不足'),
    'hv': dict(func='_feature_hv', category='volatility', param_pool=(20, 60), description='历史波动率（对数收益的滚动标准差）。'),
    'kama': dict(func='_feature_kama', category='trend', param_pool=(10, 20, 30), description='自适应移动平均（按效率比自动调节平滑系数）。'),
    'linearreg': dict(func='_feature_linearreg', category='trend', param_pool=(10, 20), description='滚动线性回归的拟合值（当前期）。'),
    'log': dict(func='safe_log', category='math', description='自然对数。⚠️ 非正输入 → NaN（先取 abs 或偏移）。'),
    'logret': dict(func='logret', category='momentum', description='对数收益 log(x / x[d−1])（隐含延迟 1 期）。用途：标准化收益。'),
    'macd': dict(func='_feature_macd', category='momentum', param_pool=((12, 26, 9),), description='MACD 柱 = 2 × (DIF − DEA)（非 DIF 本身）。用途：动量加速/衰竭。'),
    'max': dict(func='safe_max', category='math', data_args=2, description='逐元素取大者（双参数）。'),
    'min': dict(func='safe_min', category='math', data_args=2, description='逐元素取小者（双参数）。'),
    'natr': dict(func='_feature_natr', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(5, 14), description='归一化 ATR = ATR/收盘价。用途：跨标的可比的波动率。'),
    'neg': dict(func='safe_neg', category='math', description='取负 −x（方向反转）。'),
    'p4': dict(func='safe_p4', category='math', description='exp(−x⁴)：平顶陡降，对微小变化不敏感（比 gauss 更"方"）。'),
    'persist': dict(func='persist', category='relation', param_pool=(3, 5, 10), description='信号持续性：最近 n 期是否连续同向（>0）。输出 0/1；窗口内 NaN 忽略，冷启动/全 NaN 窗口输出 NaN（对齐 ts_step）。用途：滤单日噪声、确认信号。'),
    'reg_intercept': dict(func='reg_intercept', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='双变量滚动回归 y~x 的截距。'),
    'reg_predict': dict(func='reg_predict', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='双变量滚动回归 y~x 的拟合/预测值。'),
    'reg_resid': dict(func='reg_resid', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='双变量滚动回归 y~x 的残差。用途：y 中 x 解释不了的部分。'),
    'reg_rsq': dict(func='reg_rsq', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='双变量滚动回归 y~x 的 R²。用途：x 对 y 的解释力。'),
    'reg_slope': dict(func='reg_slope', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='双变量滚动回归 y~x 的斜率。用途：y 对 x 的敏感度（暴露/beta）。'),
    'relu': dict(func='safe_relu', category='math', description='max(x, 0)：负值截断（半波整流）。'),
    'rsi': dict(func='_feature_rsi', category='momentum', param_pool=(14, 20), description='相对强弱指数，中心化至 [-1,1]（talib 对齐）。用途：超买超卖、动量反转。'),
    'sigmoid': dict(func='safe_sigmoid', category='math', description='1/(1+e^−x)，值域 (0,1)。单调 S 形压缩。'),
    'sign': dict(func='safe_sign', category='math', description='符号函数：−1 / 0 / +1。'),
    'signed_power': dict(func='signed_power', category='math', param_ranges=(dict(name='exponent', dtype='float', min_val=0.5, max_val=4.0, pool=None, hard=False),), description='sign(x)×|x|^e：保方向的幂变换（e>1 放大极端，e<1 压缩幅度）。'),
    'sin': dict(func='sin', category='math', description='正弦（周期振荡映射）。'),
    'softsign': dict(func='safe_softsign', category='math', description='x/(1+|x|)，值域 (−1,1)：tanh 的多项式尾版（极端值仍有区分度）。'),
    'sqrt': dict(func='safe_sqrt', category='math', description='平方根。⚠️ 负数 → NaN。'),
    'square_sigmoid': dict(func='safe_square_sigmoid', category='math', description='x²/(1+x²)：倒钟形（谷在 0，越极端越接近 1）。'),
    'stddev': dict(func='_feature_stddev', category='volatility', param_pool=(10, 20, 60), description='滚动标准差（talib 对齐版）。'),
    'tanh': dict(func='safe_tanh', category='math', description='双曲正切，值域 (−1,1)。'),
    'trima': dict(func='_feature_trima', category='trend', param_pool=(20, 40, 60), description='三角移动平均（双重 SMA，比 SMA 更平滑）。'),
    'ts_ar_resid': dict(func='ts_ar_resid', category='relation', param_pool=(3, 5, 10), description='AR(p) 自回归残差 (order 决定阶数 p, 默认 5; 窗口自动推导)。用途：剔除自身惯用模式后的"新信息"。'),
    'ts_argmax': dict(func='ts_argmax', category='location', param_pool=(10, 20, 60), description='窗口内最大值距今的期数（0=当前即峰）。用途：距峰天数。'),
    'ts_argmin': dict(func='ts_argmin', category='location', param_pool=(10, 20, 60), description='窗口内最小值距今的期数（0=当前即谷）。用途：距谷天数。'),
    'ts_autocorr': dict(func='ts_autocorr', category='relation', param_pool=((1, 10), (5, 20), (10, 60)), description='滚动自相关（x 与其 lag 期前自身的相关）。用途：趋势延续性/记忆性。'),
    'ts_av_diff': dict(func='ts_av_diff', category='location', param_pool=(10, 20, 60), description='当前值 − 窗口均值。用途：偏离度（超买超卖）。'),
    'ts_corr': dict(func='ts_corr', category='relation', data_args=2, param_pool=(10, 20, 60), description='滚动 Pearson 相关系数（x 与 y）。用途：同步性/共振。'),
    'ts_cov': dict(func='ts_cov', category='relation', data_args=2, param_pool=(5, 10, 20, 60), description='滚动协方差（x 与 y）。'),
    'ts_decay_linear': dict(func='ts_decay_linear', category='stats', param_pool=(5, 10, 20, 60), description='线性衰减加权平均（近端权重线性更大）。用途：平滑且重近轻远。'),
    'ts_delay': dict(func='ts_delay', category='stats', param_pool=(1, 5, 10, 20, 60), description='延迟 d 期的值（x[t-d]）。'),
    'ts_delta': dict(func='ts_delta', category='momentum', param_pool=(1, 5, 10, 20, 60), description='一阶差分 x − x[d]（延迟 d 期）。用途：变化量。'),
    'ts_hump': dict(func='ts_hump', category='stats', param_pool=(10, 20, 60), description='窗口内驼峰形态检测（先涨后跌、中间高两端低）。输出 0/1。'),
    'ts_intercept': dict(func='ts_intercept', category='trend', param_pool=(10, 20, 60), description='序列对时间的滚动回归截距。'),
    'ts_kurt': dict(func='ts_kurt', category='stats', param_pool=(20, 60), description='滚动峰度。用途：尾部厚度（极端行情风险）。'),
    'ts_max': dict(func='ts_max', category='location', param_pool=(10, 20, 60), description='窗口内最大值。用途：区间高点（距峰、突破判断）。'),
    'ts_mean': dict(func='ts_mean', category='stats', param_pool=(5, 10, 20, 60), description='滚动均值。用途：平滑去噪、趋势基线（价格相对均线偏离）。前 w-1 期 NaN。'),
    'ts_median': dict(func='ts_median', category='stats', param_pool=(10, 20, 60), description='窗口内中位数。用途：抗极值的稳健中枢。'),
    'ts_min': dict(func='ts_min', category='location', param_pool=(10, 20, 60), description='窗口内最小值。用途：区间低点。'),
    'ts_predict': dict(func='ts_predict', category='trend', param_pool=(10, 20, 60), description='序列对时间回归的线性外推值（下一期预测）。'),
    'ts_product': dict(func='ts_product', category='stats', param_pool=(10, 20, 60), description='窗口内连乘。用途：区间复利因子。'),
    'ts_quantile': dict(func='ts_quantile', category='location', param_pool=(5, 10, 20, 60), param_ranges=(dict(name='p', dtype='float', min_val=0.0, max_val=1.0, pool=None, hard=True),), description='窗口内 p 分位数值（p=0.5 即中位数）。用途：稳健刻度、通道边界。'),
    'ts_rank': dict(func='ts_rank', category='location', param_pool=(5, 10, 20, 60), description='当前值在窗口内的分位排名 (0,1]。用途：相对位置（高分位=近期高位）。'),
    'ts_resid': dict(func='ts_resid', category='relation', param_pool=(10, 20, 60), description='序列对时间回归的残差（当前值相对趋势线的偏离）。用途：去趋势后的偏离度。'),
    'ts_roc': dict(func='ts_roc', category='momentum', param_pool=(5, 10, 20, 60), description='变化率 (x / x[d] − 1) × 100。用途：区间涨幅百分比。'),
    'ts_rsq': dict(func='ts_rsq', category='trend', param_pool=(10, 20, 60), description='序列对时间回归的 R²。用途：趋势的"干净程度"（解释度）。'),
    'ts_scale': dict(func='ts_scale', category='location', param_pool=(10, 20, 60), description='窗口内线性缩放至 [0,1]。'),
    'ts_skew': dict(func='ts_skew', category='stats', param_pool=(20, 60), description='滚动偏度。用途：分布不对称性（收益左偏/右偏）。'),
    'ts_slope': dict(func='ts_slope', category='trend', param_pool=(10, 20, 60), description='序列对时间的滚动回归斜率。用途：趋势方向与强度。'),
    'ts_std': dict(func='ts_std', category='volatility', param_pool=(10, 20, 60), description='滚动标准差。用途：波动幅度、通道宽度。'),
    'ts_step': dict(func='ts_step', category='stats', param_pool=(5, 10, 20, 60), description='窗口内符号持续性：是否从未翻负（全部 ≥0）。输出 0/1。'),
    'ts_sum': dict(func='ts_sum', category='stats', param_pool=(5, 10, 20, 60), description='滚动求和。用途：区间累计（如 n 日累计量）。'),
    'ts_zscore': dict(func='ts_zscore', category='location', param_pool=(10, 20, 60), description='(当前值 − 窗口均值) / 标准差。用途：标准化偏离幅度。'),
    'tsf': dict(func='_feature_tsf', category='trend', param_pool=(10, 20, 60), description='时序预测（滚动线性回归外推下一期）。'),
    'var': dict(func='_feature_var', category='volatility', param_pool=(10, 20), description='滚动方差（talib 对齐版）。'),
    'vol_ratio': dict(func='_feature_vol_ratio', category='momentum', data_args=1, data_vars=('VOLUME',), param_pool=((5, 20),), description='量比 = 短期均量 / 长期均量（默认 5/20）。用途：放量/缩量识别。'),
    'wilder_smooth': dict(func='_wilder_smooth', category='trend', param_pool=(10, 20, 60), description='Wilder 平滑（递归 S=(S_prev×(p−1)+x)/p，初始值 SMA）。ATR/RSI 同款平滑。'),
    'wma': dict(func='_feature_wma', category='trend', param_pool=(5, 10, 20, 60), description='加权移动平均（线性权重，近端权重大）。'),
}

# 变量前缀（63 个；前缀_后缀 形态合法）
VARIABLES = (
    ('ADX', '趋势指标', False, ''),
    ('AMOUNT', '原始OHLCV', False, '成交额'),
    ('ATR', '波动率', False, ''),
    ('AVGPRICE', '价格水平', False, ''),
    ('BBWIDTH', '通道指标', False, ''),
    ('BENCH', '相对基准', True, 'BENCH_CLOSE/BENCH_RETURNS'),
    ('BREADTH_AMT', '市场宽度', False, ''),
    ('BREADTH_L', '市场宽度', False, ''),
    ('BREADTH_M', '市场宽度', False, ''),
    ('BREADTH_S', '市场宽度', False, ''),
    ('CCI', '动量指标', False, ''),
    ('CLOSE', '原始OHLCV', False, '收盘价'),
    ('CORREL', '统计指标', False, ''),
    ('DEMA', '趋势指标', False, ''),
    ('DISP', '市场结构', False, ''),
    ('DOWNSIDE_VOL', '下行风险', False, '下行标准差'),
    ('EMA', '趋势指标', False, ''),
    ('HIGH', '原始OHLCV', False, '最高价'),
    ('HV', '波动率', False, ''),
    ('IND_CORR', '市场结构', False, ''),
    ('KAMA', '趋势指标', False, ''),
    ('LINEARREG', '统计指标', False, ''),
    ('LOW', '原始OHLCV', False, '最低价'),
    ('MA', '趋势指标', False, ''),
    ('MACD', '动量指标', False, ''),
    ('MFI', '动量指标', False, ''),
    ('NATR', '波动率', False, ''),
    ('NHL', '市场结构', False, ''),
    ('OBV', '量价指标', False, ''),
    ('OPEN', '原始OHLCV', False, '开盘价'),
    ('PB_MRQ', '基本面', False, '市净率'),
    ('PE_TTM_INDEX', '基本面', False, '滚动市盈率'),
    ('REL', '相对基准', True, 'REL_CLOSE/REL_AMOUNT/REL_VOLUME'),
    ('RETURNS', '原始OHLCV', False, '收益率'),
    ('ROC', '动量指标', False, ''),
    ('ROTSPD', '市场结构', False, ''),
    ('RSI', '动量指标', False, ''),
    ('SECTOR_AD', '市场宽度', False, ''),
    ('SECTOR_MOM', '市场宽度', False, ''),
    ('SECTOR_UP', '市场宽度', False, ''),
    ('SHARE', '市场份额', False, '跨品种成交额占比'),
    ('SKEW', '市场结构', False, ''),
    ('SMA', '趋势指标', False, ''),
    ('STDDEV', '波动率', False, ''),
    ('TAILDOWN', '尾部风险', False, ''),
    ('TAILNET', '尾部风险', False, ''),
    ('TAILUP', '尾部风险', False, ''),
    ('TOTALCAPITAL', '基本面', False, '总市值'),
    ('TRIMA', '趋势指标', False, ''),
    ('TSF', '趋势指标', False, ''),
    ('TURNOVERRATIO', '基本面', False, '换手率'),
    ('ULTOSC', '动量指标', False, ''),
    ('UP_RATIO', '量价指标', False, ''),
    ('VAR', '统计指标', False, ''),
    ('VDISP', '资金结构', False, ''),
    ('VMED', '资金结构', False, ''),
    ('VOLUME', '原始OHLCV', False, '成交量'),
    ('VOL_CHG', '量价指标', False, ''),
    ('VOL_RATIO', '量价指标', False, ''),
    ('VSKEW', '资金结构', False, ''),
    ('VWAP', '原始OHLCV', False, '均价 (WQ065)'),
    ('WCLPRICE', '价格水平', False, ''),
    ('WMA', '趋势指标', False, ''),
)

# 内置宏（展开期种子模板数据；GP/MCTS 种子用）
BETA_MACRO = dict(
    name='beta', params=('x', 'y', 'd'),
    body='ts_cov(x, y, d) / (ts_std(y, d) ** 2)',
    category='relation',
    description='Beta系数: Cov(资产,市场) / Var(市场)',
    param_pool=(20, 60),
)

# [实验] 2026-10-04: ts_var 自 DECLARATIONS 原语转宏（v3 先行; v2 冻结层暂
# 保留 lambda 原语形态, 两引擎求值位级一致由 v3 regression parity 锁定）。
# 转宏依据: body 纯属既有原语组合（ts_std 的平方）, 与 beta 同构; 且方差与
# std 单调等价, 转宏腾出 volatility 池一个冗余名额（种子仍可用）。
TS_VAR_MACRO = dict(
    name='ts_var', params=('x', 'd'),
    body='ts_std(x, d) ** 2',
    category='volatility',
    description='滚动方差（std 的平方）。',
    param_pool=(10, 20, 60),
)
