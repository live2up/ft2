# -*- coding: utf-8 -*-
"""
utils/ast/core/declarations.py — 原语声明数据（纯数据，零引擎依赖）
=============================================================================
[物化] 2026-10-04: 89 原语声明 + 63 变量声明 + beta 宏 + 分类表，
逐条物化自冻结 v2 注册表（一次性 codegen 脚本生成，不入库）。
[实验] 2026-10-04: ts_var 自原语声明（89→88）转宏（TS_VAR_MACRO，v3 先行）。

=============================================================================
【一】架构位置 —— core 资产层：唯一声明源（引擎只解释, 不定义）
  结构位置    core 三件套之一; **v3** 启动时读取本表构造 FuncSpec / 注册表
              —— 声明的解释（值域规则 / arity 推导 / 变量校验）是引擎层的
              事, 本文件不解释。
              [订正] 2026-10-06: 原表述「v2/v3 引擎启动时读取本表」不成立
              —— v2 从不读本表（其声明内联在 v2/registry.py 的 register(...)
              调用里），本表的消费方只有 v3
  数据形态    纯数据零引擎依赖: 本文件不 import 任何引擎模块
  权威性      DECLARATIONS 的 description 字段是每个原语的**唯一权威
              语义描述** —— 其他文档（AI.md / 语法出口 / 各文件头注释）
              只可引用不得复制改写, 防双源漂移（v2 descriptions.py 的
              granger_f 死文本即教训）
=============================================================================
【二】数据功能说明
  DECLARATIONS           95 条原语声明, dict[name → dict]:
                         [更新] 2026-10-14：88 → 93（两批诊断类原语同日落地：
                         第一梯队结构量 pacf / variance_ratio / hurst +
                         第二梯队信息论依赖量 mutual_info / transfer_entropy）
                         [更新] 2026-10-29：93 → 95（`ts_valid_count` / `is_missing`
                         两个"缺失信息"原语，见 ast修复建议.md §A.4；同时全部条目
                         新增 `nan_policy` 字段）
    slots          标量槽显式声明 —— 2026-10-05 S1-1 起为**唯一真相**
                   （不再从 param_pool 反推）。两种写法（等价，新代码用 dict）：
                     ① 旧 6 元组 (name, kind, min, max, pool, hard) —— 兼容期保留
                     ② 具名 dict {name, kind, min, max, pool, hard, choices}
                   kind='int'   只收 int（窗口/周期）
                   kind='float' 收 int|float（比例/分位），hard=True 强制 [min,max]
                   kind='enum'  取值集合（`choices` 必填），承载 bool / str 形参；
                                **不得与 min/max/pool/hard 同现**
                   [严格参数口径 2026-10-07（用户拍板）]
                   · **参数一律必填**：声明**不得携带 `default`**（出现即装载期
                     报错）；DSL 入口的实参个数**精确等于** `data_args + 槽数`，
                     少传即拒 —— v2 的"简写"（落到内核签名默认值）不再合法。
                   · 依据：表达式字符串是本项目的**存档格式**（gp_top_results /
                     *_pool.json / ic_results 都是表达式文本），简写会让存档
                     依赖"当时的默认值"而不可复现（实测反例：`tsf(CLOSE)` 在
                     v2 取内核默认 7，而声明池是 (10,20,60) —— 域外值）。
                   · 内核签名里的默认值属**实现便利**，登记在 v3/registry 的
                     `IMPL_DEFAULT_LEDGER`（33 原语 / 39 槽，装载期与回归双向
                     锁死：新增差异或台账过时都报错）；并附"内核默认值必须落在
                     声明域内"的闸（`check_impl_default_in_domain`）。
                   · enum 槽由"必填 + choices"承担类型校验（bool 集合收 0/1 并
                     归一化为 False/True；字符串只允许落在 enum 槽位）。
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
                           nan_policy    **对自己 NaN 的处置方式**（5 值；2026-10-29
                                         新增，逐档口径/实测分布/名单见本文件
                                         "原语 NaN 语义声明"注释段）
  VARIABLES              63 条变量声明 (前缀, 分类, is_prefix, 描述):
                         61 个具名变量（CLOSE / VOLUME / 市场宽度族 …）
                         + 2 个前缀族（is_prefix=True）
  BETA_MACRO             内置宏模板数据 (name / params / body / category /
                         description / param_pool) —— body 为 DSL 字符串,
                         引擎 parse 后成为展开期模板（v3 MacroTemplate）
  TS_VAR_MACRO           同上（ts_var 转宏实验, 2026-10-04）
  VALID_FUNC_CATEGORIES  合法分类 frozenset（引擎注册期校验用）
func 名解析: .functions 单源（见 __init__.resolve_primitive）
=============================================================================
【三】设计意图（2026-10-08 v9 补记，防将来误改——证据见 docs/archive/astv4方案_归档20261022.md §9.5）
  参数管理三条不变量（其反例都在 v2 散字段时代真实炸过）：
  ① **参数语义 = 声明层的事实，一份声明喂全部消费方**（造树 / 变异 /
     验证闸 / 内核参数校验 / 种子工厂 / LLM 出口）——解读点每多一处就是
     一处漂移（v2 的 P1-15「ranges 纯装饰」、P2-30「漏算 ranges 双向错」、
     P2-36「生效变量集多出口，被复制惯性带过四代」都是这条的违反）。
  ② **语义自由度刻意留白**：结构性类型（数据位=向量 / 槽位=标量+域）已由
     data_args + Slot.kind 完整承载，**不得再建第二套类型注解**（input_types
     已评估为不做并删除，2026-10-08）；布尔→数值（0/1 面板）、跨类型组合
     是合法语义自由度（`ts_mean(CLOSE > OPEN, 20)` = 20 日上涨占比）——
     严格类型会剪掉此类合法 alpha（constraints.py 旧警告"避免剪掉意外
     alpha"的同一教训）。
  ③ **本文件版本中立**：引擎可换代，原语不换代（v2→v3→v4 三代引擎共用；
     v2 自 2026-10-06 起自带 v2/functions.py，是刻意的分家冻结，不是欠账）。
=============================================================================
"""

VALID_FUNC_CATEGORIES = frozenset(['cross_section', 'diagnostic', 'location', 'math', 'momentum', 'relation', 'stats', 'trend', 'volatility'])

# ============================================================
# 原语 NaN 语义声明（nan_policy）—— 2026-10-29 新增
# ============================================================
# [新增] 2026-10-29（`ast修复建议.md` §A.4 / `astv4Nan合理性分析.md` §4.1）：
#   "这个原语该如何对待自己的 NaN" 从**人记的名单**变成**声明事实** —— v3/v4 同读，
#   GP/MCTS/回测第一次能"知道"谁有毒、谁在跳。**本次只加声明，不改任何原语实现。**
#
# 5 值口径（判据一律 `isfinite`：缺失 = NaN 或 ±inf）：
#   elementwise  逐元素/移位：缺位只影响自身（含 ts_delta/ts_roc 的 ±d 根），其余不受影响
#   recursive    递归状态分离：缺口当根 NaN、**状态冻结**、下根续算（ema/dema/wilder_smooth）
#   segment      满窗语义：窗口内任一非有限 ⇒ 该窗 NaN（缺口后留 period−1 根，信息论下界）
#   skip       ⚠ 跳过式：窗口含缺口仍用剩余有效值算完（分母=有效数）⇒ 停牌前后拼成假值
#   poison     ⚠ 永久毒：缺口起永久 NaN（talib 黑盒 break / 诊断类稀疏硬闸）
#
# 实测分布（95 条，2026-10-29 逐原语探针实测；含本次新增 2 个。探针为一次性脚本、
#   不入库；口径与证据见 astv4Nan合理性分析.md §附录）：
#   skip 45 · elementwise 30 · segment 11 · poison 6 · recursive 3
#
# ⚠ **skip(45) + poison(6) = 51 条"处置仍不合理"**：skip 那批不是"NaN 太多"，
#   而是 NaN 被**悄悄吃掉产假值**（D5，最隐蔽）；poison 是"缺口起整段死"（D2 未修部分）。
#   本条不主张把它们改成 segment —— 正常数据缺采时 skip 的可用性是设计取舍，
#   治理方向是"让缺失可被搜索"（`ts_valid_count` / `is_missing` 两个新原语）。
#
# 逐档名单（与 `astv4Nan合理性分析.md` 的出入已在该文档口径上做实测订正）：
#   poison      adx granger_f kama macd rsi transfer_entropy
#               （文档把 granger_f/transfer_entropy 归"诊断类退化"，但实测缺口起
#                 永久 NaN ⇒ 按 5 值口径只能标 poison。`atr/natr` 已于 2026-10-29
#                 批次二套 `@segment_safe` 改标 segment；`kama` **仍挂起** ——
#                 实测偏差 20~250 倍于文档值（p50 1~4%，max 13%），不强行收下，
#                 见 functions._feature_kama 的 [挂起] 注记）
#   recursive   dema ema wilder_smooth
#   segment     atr bb_width cci linearreg natr stddev trima ts_ar_resid tsf var wma
#   skip        amt_ratio atr_sma expanding_mean expanding_median
#               expanding_percentile expanding_std hurst hv mutual_info pacf
#               persist reg_intercept reg_predict reg_resid reg_rsq reg_slope
#               ts_argmax ts_argmin ts_autocorr ts_av_diff ts_corr ts_cov
#               ts_decay_linear ts_hump ts_intercept ts_kurt ts_max ts_mean
#               ts_median ts_min ts_predict ts_product ts_quantile ts_rank
#               ts_resid ts_rsq ts_scale ts_skew ts_slope ts_std ts_step ts_sum
#               ts_zscore variance_ratio vol_ratio
#   elementwise 其余（数学族 / cs_* 6 / ts_delta ts_delay ts_roc 移位族 / logret）
#
# 与 `astv4Nan合理性分析.md` 的三处**实测订正**（探针 + 读内核二次确认）：
#   ① `ts_rank ts_zscore ts_scale ts_av_diff ts_slope ts_resid ts_rsq ts_intercept
#      ts_predict` 文档 §1.4 归 segment，但内核是 `cnt` 累计、**分母=有效数**
#      ⇒ 窗口含缺口仍出值，语义上是 skip（`_ts_zscore_core`/`_ts_rank_core` 均如此）。
#   ② `ts_delay` 文档 §1.3 归 skip，但它没有窗口（纯移位 x[t-d]，前 d 根 NaN）
#      ⇒ elementwise（与 ts_delta/ts_roc 同族）。
#   ③ `reg_resid` / `reg_predict` 文档两处名单冲突（skip vs segment），实测共用
#      `_regression_core`（`cnt>=3` 跳过缺失对）⇒ 5 个 reg_* 统一 skip。
#   另：`beta` / `ts_var` 两个内置宏不在本表（`func=None`，见 BETA_MACRO /
#   TS_VAR_MACRO）—— 其 NaN 行为继承展开式（beta→ts_cov/ts_std，ts_var→ts_std²），
#   均为 skip，故不单列字段。

DECLARATIONS = {
    'abs': dict(nan_policy='elementwise', slots=(), func='safe_abs', category='math', description='绝对值（幅度）。'),
    'adx': dict(nan_policy='poison', slots=(('period', 'int', None, None, (14, 20), False),), func='_feature_adx', category='trend', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14, 20), description='平均趋向指数（Wilder 平滑）。用途：趋势强度（趋势市 vs 震荡市）。'),
    'amt_ratio': dict(nan_policy='skip', slots=(('short', 'int', None, None, (5,), False), ('long', 'int', None, None, (20,), False)), func='_feature_amt_ratio', category='momentum', data_args=1, data_vars=('AMOUNT',), param_pool=((5, 20),), description='额比 = 短期均额 / 长期均额（默认 5/20）。用途：资金活跃度。'),
    'atr': dict(nan_policy='segment', slots=(('period', 'int', None, None, (14,), False),), func='_feature_atr', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14,), description='平均真实波幅（TR 的 Wilder 平滑）。用途：波动幅度、止损宽度。缺口：分段重算（缺口后 period−1 根 NaN 后恢复，有 ≤1~8% 相对偏差，见 functions._feature_atr）。'),
    'atr_sma': dict(nan_policy='skip', slots=(('period', 'int', None, None, (14,), False),), func='_feature_atr_sma', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14,), description='TR 的简单滚动均值（V4 兼容版，非 Wilder）。'),
    'bb_width': dict(nan_policy='segment', slots=(('period', 'int', None, None, (10, 20, 40, 60), False),), func='_feature_bbwidth', category='volatility', param_pool=(10, 20, 40, 60), description='布林带宽度 = (上轨 − 下轨) / 中轨。用途：波动扩张/收缩。'),
    'cci': dict(nan_policy='segment', slots=(('period', 'int', None, None, (14, 20), False),), func='_feature_cci', category='momentum', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(14, 20), description='商品通道指数（偏离均值的标准化）。用途：超买超卖、通道突破。'),
    'cos': dict(nan_policy='elementwise', slots=(), func='cos', category='math', description='余弦（周期振荡映射，值域 [-1,1]）。'),
    # [调整] 2026-10-07 严格参数口径（用户拍板「按严格的参数来管理 ast v3」）：
    #   **声明不得携带 default** —— 参数一律必填；内核签名里的默认值属"实现便利"，
    #   由台账登记（v3/registry.IMPL_DEFAULT_LEDGER），DSL 表面不可见。
    #   enum 槽保留 choices（承担类型/成员校验，不再承担可省性）。
    'cs_normalize': dict(nan_policy='elementwise', slots=({'name': 'use_std', 'kind': 'enum', 'choices': (False, True)},), func='cs_normalize', category='cross_section', description='截面归一化：缩放至 [0,1]；use_std=True 时先 zscore 再缩放。'),
    'cs_quantile': dict(nan_policy='elementwise', slots=({'name': 'q', 'kind': 'float', 'min': 0.0, 'max': 1.0, 'hard': True}, {'name': 'interpolation', 'kind': 'enum', 'choices': ('linear', 'lower', 'higher', 'nearest', 'midpoint')}), func='cs_quantile', category='cross_section', param_ranges=(dict(name='q', dtype='float', min_val=0.0, max_val=1.0, pool=None, hard=True),), description='截面分位值（可指定插值方式）。用途：稳健的横截面排序。'),
    'cs_rank': dict(nan_policy='elementwise', slots=(), func='cs_rank', category='cross_section', description='截面排名，归一化至 (0,1]（并列取最小排名）。用途：横截面选股排序。'),
    'cs_scale': dict(nan_policy='elementwise', slots=(('scale', 'float', 0.5, 2.0, None, False),), func='cs_scale', category='cross_section', param_ranges=(dict(name='scale', dtype='float', min_val=0.5, max_val=2.0, pool=None, hard=False),), description='截面线性缩放至 [0,1]。'),
    'cs_winsorize': dict(nan_policy='elementwise', slots=(('std', 'float', 2.0, 5.0, None, False),), func='cs_winsorize', category='cross_section', param_ranges=(dict(name='std', dtype='float', min_val=2.0, max_val=5.0, pool=None, hard=False),), description='截面缩尾：按 std 倍数截断极值。用途：抑制异常值对截面统计的污染。'),
    'cs_zscore': dict(nan_policy='elementwise', slots=(), func='cs_zscore', category='cross_section', description='截面 z 分数（去均值、除标准差）。用途：跨标的可比强度。'),
    'dema': dict(nan_policy='recursive', slots=(('period', 'int', None, None, (10, 20, 40, 60), False),), func='_feature_dema', category='trend', param_pool=(10, 20, 40, 60), description='双指数移动平均 EMA(EMA)，比 EMA 滞后更小。'),
    'ema': dict(nan_policy='recursive', slots=(('period', 'int', None, None, (5, 10, 20, 40, 60), False),), func='_feature_ema', category='trend', param_pool=(5, 10, 20, 40, 60), description='指数移动平均（递归，k=2/(p+1)，初始值 SMA）。用途：快速趋势线。'),
    'exp': dict(nan_policy='elementwise', slots=(), func='safe_exp', category='math', description='指数 e^x。⚠️ 大输入易溢出（先标准化再用）。'),
    'expanding_mean': dict(nan_policy='skip', slots=(('min_p', 'int', None, None, (20, 40, 60), False),), func='expanding_mean', category='stats', param_pool=(20, 40, 60), description='扩张均值：起始至当前的全历史均值。用途：长期基线。'),
    'expanding_median': dict(nan_policy='skip', slots=(('min_p', 'int', None, None, (20, 40, 60), False),), func='expanding_median', category='stats', param_pool=(20, 40, 60), description='扩张中位数：起始至当前的中位数。'),
    'expanding_percentile': dict(nan_policy='skip', slots=(('p', 'float', None, None, (0.1, 0.5, 0.9), False), ('min_p', 'int', None, None, (20,), False)), func='expanding_percentile', category='stats', param_pool=((0.1, 20), (0.5, 20), (0.9, 20)), description='扩张分位数值（nearest-rank，与 ts_quantile 口径一致）。'),
    'expanding_std': dict(nan_policy='skip', slots=(('min_p', 'int', None, None, (20, 40, 60), False),), func='expanding_std', category='stats', param_pool=(20, 40, 60), description='扩张标准差：起始至当前的标准差。'),
    'gauss': dict(nan_policy='elementwise', slots=(), func='safe_gauss', category='math', description='exp(−x²)：钟形，峰在 0，两端快速衰减。'),
    'granger_f': dict(nan_policy='poison', slots=(('d', 'int', None, None, (60, 120), False), ('lag', 'int', None, None, (5, 10), False)), func='granger_f', category='diagnostic', data_args=2, param_pool=((60, 5), (120, 5), (60, 10), (120, 10)), description='滚动 Granger 因果检验 (x 是否为 y 的因), 返回 -log10(p), 越大因果证据越强; NaN=冷启动/样本不足'),
    # [新增] 2026-10-14 第一梯队"时序结构量"（进池判据见 ft2优化方案.md §P1·GP:
    #   统计检验/结构量按 diagnostic 隔离 —— DSL 可调、独立可调，不进 GP 默认池）。
    # [修复] 2026-10-15 基准数字重测（100 列 × 4000 bar 白噪声，协议见 functions.hurst
    #   docstring）：旧值 0.606@d128 / 0.587@d250 实测复现不出（实际 0.586 / 0.560），
    #   区分度 0.05/0.02 亦偏悲观（实际 0.090/0.055）。旧数字会把 d=250 的白噪声
    #   误判成均值回归；d<64 口径改为如实分档（首版曾按旧文档硬封 d<64 →
    #   ValueError，复核发现会打破 AI_tez2/exp6/01-d 的 hurst(x,32) 短窗展示
    #   用法 —— diagnostic 类是分析层工具，硬拒绝是替分析层做决定，故回滚）。
    'hurst': dict(nan_policy='skip', slots=(('d', 'int', None, None, (64, 128, 250), False),), func='hurst', category='diagnostic', param_pool=(64, 128), description='滚动 Hurst 指数（R/S 三尺度）: 高于基准=趋势/持续, 低于基准=均值回归。⚠️阈值必须相对**白噪声基准**读（本实现实测基准 ≈0.635@d64 / 0.586@d128 / 0.560@d250，100列×4000bar；d 越大越接近 0.5）；区分度随 d 衰减（AR(1)φ=0.4 与白噪声的差 0.120@d64 → 0.090@d128 → 0.055@d250）⇒ **推荐 d=64~128**（d=250 仍可用，只是边际变小）。输入应为平稳序列（如收益）；d<32 不足两尺度返回 NaN；32≤d<64 仅两尺度（有偏，判别请用 d≥64）。'),
    'hv': dict(nan_policy='skip', slots=(('period', 'int', None, None, (20, 40, 60), False),), func='_feature_hv', category='volatility', param_pool=(20, 40, 60), description='历史波动率（对数收益的滚动标准差）。'),
    # [新增] 2026-10-29 缺失信息可搜索（ast修复建议.md §A.4）：配套 nan_policy=skip
    #   的假值治理 —— 只**统计**缺失，不填补（禁 ffill/fillna）。
    'is_missing': dict(nan_policy='elementwise', slots=(), func='is_missing', category='stats', description='某点是否缺失（NaN 或 ±inf）→ 1.0/0.0。用途：把"这一段没有数据"变成可搜索的特征，让下游能区分"真 0"与"缺值"（配套 ts_valid_count）。⚠️它只报告缺失，不做任何填补。'),
    'kama': dict(nan_policy='poison', slots=(('period', 'int', None, None, (10, 20, 30), False),), func='_feature_kama', category='trend', param_pool=(10, 20, 30), description='自适应移动平均（按效率比自动调节平滑系数）。'),
    # [新增] 2026-10-09 补同义关系说明: 与 ts_predict 数值等价（无缺口全窗口 rel≤4e-15，
    #   实测），差异仅在**缺口行为** —— talib 版窗口内含 NaN 即输出 NaN（缺口滞留 w-1 期），
    #   自研版跳过 NaN 继续。默认搜索池保留 ts_predict（见文件末 SYNONYM_PAIRS）。
    'linearreg': dict(nan_policy='segment', slots=(('period', 'int', None, None, (10, 20), False),), func='_feature_linearreg', category='trend', param_pool=(10, 20), description='滚动线性回归的拟合值（当前期）。≡ ts_predict（无缺口等价；缺口时本函数窗口含 NaN 即输出 NaN）。'),
    'log': dict(nan_policy='elementwise', slots=(), func='safe_log', category='math', description='自然对数。⚠️ 非正输入 → NaN（先取 abs 或偏移）。'),
    'logret': dict(nan_policy='elementwise', slots=(), func='logret', category='momentum', description='对数收益 log(x / x[d−1])（隐含延迟 1 期）。用途：标准化收益。'),
    'macd': dict(nan_policy='poison', slots=(('fast', 'int', None, None, (12,), False), ('slow', 'int', None, None, (26,), False), ('signal', 'int', None, None, (9,), False)), func='_feature_macd', category='momentum', param_pool=((12, 26, 9),), description='MACD 柱 = 2 × (DIF − DEA)（非 DIF 本身）。用途：动量加速/衰竭。'),
    'max': dict(nan_policy='elementwise', slots=(), func='safe_max', category='math', data_args=2, description='逐元素取大者（双参数）。'),
    'min': dict(nan_policy='elementwise', slots=(), func='safe_min', category='math', data_args=2, description='逐元素取小者（双参数）。'),
    # [新增] 2026-10-14 第二梯队"信息论依赖量"（诊断隔离，见 ft2优化方案.md §P1·GP）。
    # [修复] 2026-10-15 池内 (120, 8) 是**恒 NaN 死组合**：稀疏硬闸需有效配对
    #   ≥ 2×8² = 128，而窗口 d=120 最多只有 120 个点 ⇒ 任何数据上全 NaN，使用者
    #   会误读为"该信号测不出依赖"。改为 (250, 8)（128 ≤ 250，真实可用）。
    'mutual_info': dict(nan_policy='skip', slots=(('d', 'int', None, None, (120, 250), False), ('bins', 'int', 3, None, (5, 8), False)), func='mutual_info', category='diagnostic', data_args=2, param_pool=((120, 5), (250, 5), (250, 8)), description='滚动分箱互信息 MI(X;Y)（秩分箱=等频，单位 nats）: 0=窗口内条件独立, 越大依赖越强。⚠️有有限样本正偏差（独立变量亦>0）⇒ 必须与置换基准比较; 稀疏硬闸=有效配对<2×bins² 返回 NaN（bins 域 [3,32]，取池值均可满足）。与 ts_corr 分工: 后者只测线性同期关系。'),
    'natr': dict(nan_policy='segment', slots=(('period', 'int', None, None, (5, 14), False),), func='_feature_natr', category='volatility', data_args=3, data_vars=('HIGH', 'LOW', 'CLOSE'), param_pool=(5, 14), description='归一化 ATR = ATR/收盘价。用途：跨标的可比的波动率。缺口：分段重算（同 atr 的有偏修复，见 functions._feature_natr）。'),
    'neg': dict(nan_policy='elementwise', slots=(), func='safe_neg', category='math', description='取负 −x（方向反转）。'),
    'p4': dict(nan_policy='elementwise', slots=(), func='safe_p4', category='math', description='exp(−x⁴)：平顶陡降，对微小变化不敏感（比 gauss 更"方"）。'),
    'pacf': dict(nan_policy='skip', slots=(('lag', 'int', None, None, (1, 2, 5), False), ('d', 'int', None, None, (60, 120), False)), func='pacf', category='diagnostic', param_pool=((1, 60), (2, 120), (5, 120)), description='滚动偏自相关（阶数=lag）: AR(lag) 第 lag 项系数。"ACF 衰减 vs PACF 截尾"用于辨识 AR 阶数；槽序 (lag, d) 同 ts_autocorr；**lag=1 与 ts_autocorr 逐位同值（含 NaN 位置）**；值域 [-1,1]（样本 ACF 非正定或退化窗口返回 NaN，不静默给值）；输入应为平稳序列。'),
    'persist': dict(nan_policy='skip', slots=(('n', 'int', None, None, (3, 5, 10), False),), func='persist', category='relation', param_pool=(3, 5, 10), description='信号持续性：最近 n 期是否连续同向（>0）。输出 0/1；窗口内 NaN 忽略，冷启动/全 NaN 窗口输出 NaN（对齐 ts_step）。用途：滤单日噪声、确认信号。'),
    'reg_intercept': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='reg_intercept', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='双变量滚动回归 y~x 的截距。'),
    'reg_predict': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='reg_predict', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='双变量滚动回归 y~x 的拟合/预测值。'),
    'reg_resid': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='reg_resid', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='双变量滚动回归 y~x 的残差。用途：y 中 x 解释不了的部分。'),
    'reg_rsq': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='reg_rsq', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='双变量滚动回归 y~x 的 R²。用途：x 对 y 的解释力。'),
    'reg_slope': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='reg_slope', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='双变量滚动回归 y~x 的斜率。用途：y 对 x 的敏感度（暴露/beta）。'),
    'relu': dict(nan_policy='elementwise', slots=(), func='safe_relu', category='math', description='max(x, 0)：负值截断（半波整流）。'),
    'rsi': dict(nan_policy='poison', slots=(('period', 'int', None, None, (14, 20), False),), func='_feature_rsi', category='momentum', param_pool=(14, 20), description='相对强弱指数，中心化至 [-1,1]（talib 对齐）。用途：超买超卖、动量反转。'),
    'sigmoid': dict(nan_policy='elementwise', slots=(), func='safe_sigmoid', category='math', description='1/(1+e^−x)，值域 (0,1)。单调 S 形压缩。'),
    'sign': dict(nan_policy='elementwise', slots=(), func='safe_sign', category='math', description='符号函数：−1 / 0 / +1。'),
    'signed_power': dict(nan_policy='elementwise', slots=(('exponent', 'float', 0.5, 4.0, None, False),), func='signed_power', category='math', param_ranges=(dict(name='exponent', dtype='float', min_val=0.5, max_val=4.0, pool=None, hard=False),), description='sign(x)×|x|^e：保方向的幂变换（e>1 放大极端，e<1 压缩幅度）。'),
    'sin': dict(nan_policy='elementwise', slots=(), func='sin', category='math', description='正弦（周期振荡映射）。'),
    'softsign': dict(nan_policy='elementwise', slots=(), func='safe_softsign', category='math', description='x/(1+|x|)，值域 (−1,1)：tanh 的多项式尾版（极端值仍有区分度）。'),
    'sqrt': dict(nan_policy='elementwise', slots=(), func='safe_sqrt', category='math', description='平方根。⚠️ 负数 → NaN。'),
    'square_sigmoid': dict(nan_policy='elementwise', slots=(), func='safe_square_sigmoid', category='math', description='x²/(1+x²)：倒钟形（谷在 0，越极端越接近 1）。'),
    'stddev': dict(nan_policy='segment', slots=(('period', 'int', None, None, (10, 20, 40, 60), False),), func='_feature_stddev', category='volatility', param_pool=(10, 20, 40, 60), description='滚动标准差（talib 对齐版）。'),
    'tanh': dict(nan_policy='elementwise', slots=(), func='safe_tanh', category='math', description='双曲正切，值域 (−1,1)。'),
    # [修复] 2026-10-15 池内 (1, 120, 4) 是**恒 NaN 死组合**：稀疏硬闸需有效三元组
    #   ≥ 2×4³ = 128，而 d=120 的窗口（再扣掉 lag 边界）最多 120 个三元组 ⇒ 恒全
    #   NaN。槽池 bins 仅 (4,5)，d=120 配 bins=5 需 250 更不可行，故直接剔除该组合，
    #   保留两个 d=250 的可用组合。
    'transfer_entropy': dict(nan_policy='poison', slots=(('lag', 'int', None, None, (1, 5), False), ('d', 'int', None, None, (120, 250), False), ('bins', 'int', 3, None, (4, 5), False)), func='transfer_entropy', category='diagnostic', data_args=2, param_pool=((1, 250, 4), (5, 250, 4)), description='滚动转移熵 TE(x→y)=I(y_t;x_{t-lag}|y_{t-lag})（秩分箱, nats）: x 的过去对 y 未来在 y 自身历史之外的增量信息。⚠️三维分箱稀疏风险大（建议 bins≤5、d≥250；有效三元组<2×bins³ 返回 NaN，bins 域 [3,32]）; 仅需滞后依赖时优先用 mutual_info(ts_delay(x,lag), y, d, bins)。'),
    'trima': dict(nan_policy='segment', slots=(('period', 'int', None, None, (20, 40, 60), False),), func='_feature_trima', category='trend', param_pool=(20, 40, 60), description='三角移动平均（双重 SMA，比 SMA 更平滑）。'),
    'ts_ar_resid': dict(nan_policy='segment', slots=(('order', 'int', None, None, (3, 5, 10), False),), func='ts_ar_resid', category='relation', param_pool=(3, 5, 10), description='AR(p) 自回归残差 (order 决定阶数 p, 默认 5; 窗口自动推导)。用途：剔除自身惯用模式后的"新信息"。'),
    'ts_argmax': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_argmax', category='location', param_pool=(10, 20, 40, 60), description='窗口内最大值距今的期数（0=当前即峰）。用途：距峰天数。'),
    'ts_argmin': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_argmin', category='location', param_pool=(10, 20, 40, 60), description='窗口内最小值距今的期数（0=当前即谷）。用途：距谷天数。'),
    'ts_autocorr': dict(nan_policy='skip', slots=(('lag', 'int', None, None, (1, 5, 10), False), ('d', 'int', None, None, (10, 20, 40, 60), False)), func='ts_autocorr', category='relation', param_pool=((1, 10), (5, 20), (10, 60)), description='滚动自相关（x 与其 lag 期前自身的相关）。用途：趋势延续性/记忆性。'),
    'ts_av_diff': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_av_diff', category='location', param_pool=(10, 20, 40, 60), description='当前值 − 窗口均值。用途：偏离度（超买超卖）。'),
    'ts_corr': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_corr', category='relation', data_args=2, param_pool=(10, 20, 40, 60), description='滚动 Pearson 相关系数（x 与 y）。用途：同步性/共振。'),
    'ts_cov': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_cov', category='relation', data_args=2, param_pool=(5, 10, 20, 40, 60), description='滚动协方差（x 与 y）。'),
    'ts_decay_linear': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_decay_linear', category='stats', param_pool=(5, 10, 20, 40, 60), description='线性衰减加权平均（近端权重线性更大）。用途：平滑且重近轻远。'),
    'ts_delay': dict(nan_policy='elementwise', slots=(('d', 'int', None, None, (1, 5, 10, 20, 40, 60), False),), func='ts_delay', category='stats', param_pool=(1, 5, 10, 20, 40, 60), description='延迟 d 期的值（x[t-d]）。'),
    'ts_delta': dict(nan_policy='elementwise', slots=(('d', 'int', None, None, (1, 5, 10, 20, 40, 60), False),), func='ts_delta', category='momentum', param_pool=(1, 5, 10, 20, 40, 60), description='一阶差分 x − x[d]（延迟 d 期）。用途：变化量。'),
    'ts_hump': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_hump', category='stats', param_pool=(10, 20, 40, 60), description='窗口内驼峰形态检测（先涨后跌、中间高两端低）。输出 0/1。'),
    'ts_intercept': dict(nan_policy='skip', slots=(('window', 'int', None, None, (10, 20, 40, 60), False),), func='ts_intercept', category='trend', param_pool=(10, 20, 40, 60), description='序列对时间的滚动回归截距。'),
    'ts_kurt': dict(nan_policy='skip', slots=(('d', 'int', None, None, (20, 40, 60), False),), func='ts_kurt', category='stats', param_pool=(20, 40, 60), description='滚动峰度。用途：尾部厚度（极端行情风险）。'),
    'ts_max': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_max', category='location', param_pool=(10, 20, 40, 60), description='窗口内最大值。用途：区间高点（距峰、突破判断）。'),
    'ts_mean': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_mean', category='stats', param_pool=(5, 10, 20, 40, 60), description='滚动均值。用途：平滑去噪、趋势基线（价格相对均线偏离）。前 w-1 期 NaN。'),
    'ts_median': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_median', category='stats', param_pool=(10, 20, 40, 60), description='窗口内中位数。用途：抗极值的稳健中枢。'),
    'ts_min': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_min', category='location', param_pool=(10, 20, 40, 60), description='窗口内最小值。用途：区间低点。'),
    # [修复] 2026-10-09 原描述"线性外推值（下一期预测）"与实现矛盾 ——
    #   ts_predict 走 _ts_linear_reg_core(rettype=3) 返回 a+b*(window-1)，即**当期**拟合值
    #   （实测与 linearreg 等价，maxdiff=8e-12）；"外推下一期"是 tsf（talib.TSF，a+b*window）。
    #   错描述会让人把两者当同义（同一因子用 tsf / ts_predict 平滑，排名与 SR 均不同），故按实现改写。
    'ts_predict': dict(nan_policy='skip', slots=(('window', 'int', None, None, (10, 20, 40, 60), False),), func='ts_predict', category='trend', param_pool=(10, 20, 40, 60), description='序列对时间回归的当前期拟合值（≡ linearreg；外推下一期请用 tsf）。'),
    'ts_product': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_product', category='stats', param_pool=(10, 20, 40, 60), description='窗口内连乘。用途：区间复利因子。'),
    'ts_quantile': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False), ('p', 'float', 0.0, 1.0, None, True)), func='ts_quantile', category='location', param_pool=(5, 10, 20, 40, 60), param_ranges=(dict(name='p', dtype='float', min_val=0.0, max_val=1.0, pool=None, hard=True),), description='窗口内 p 分位数值（p=0.5 即中位数）。用途：稳健刻度、通道边界。'),
    'ts_rank': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_rank', category='location', param_pool=(5, 10, 20, 40, 60), description='当前值在窗口内的分位排名 (0,1]。用途：相对位置（高分位=近期高位）。'),
    'ts_resid': dict(nan_policy='skip', slots=(('window', 'int', None, None, (10, 20, 40, 60), False),), func='ts_resid', category='relation', param_pool=(10, 20, 40, 60), description='序列对时间回归的残差（当前值相对趋势线的偏离）。用途：去趋势后的偏离度。'),
    'ts_roc': dict(nan_policy='elementwise', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_roc', category='momentum', param_pool=(5, 10, 20, 40, 60), description='变化率 (x / x[d] − 1) × 100。用途：区间涨幅百分比。'),
    'ts_rsq': dict(nan_policy='skip', slots=(('window', 'int', None, None, (10, 20, 40, 60), False),), func='ts_rsq', category='trend', param_pool=(10, 20, 40, 60), description='序列对时间回归的 R²。用途：趋势的"干净程度"（解释度）。'),
    'ts_scale': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_scale', category='location', param_pool=(10, 20, 40, 60), description='窗口内线性缩放至 [0,1]。'),
    'ts_skew': dict(nan_policy='skip', slots=(('d', 'int', None, None, (20, 40, 60), False),), func='ts_skew', category='stats', param_pool=(20, 40, 60), description='滚动偏度。用途：分布不对称性（收益左偏/右偏）。'),
    'ts_slope': dict(nan_policy='skip', slots=(('window', 'int', None, None, (10, 20, 40, 60), False),), func='ts_slope', category='trend', param_pool=(10, 20, 40, 60), description='序列对时间的滚动回归斜率。用途：趋势方向与强度。'),
    'ts_std': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_std', category='volatility', param_pool=(10, 20, 40, 60), description='滚动标准差。用途：波动幅度、通道宽度。'),
    'ts_step': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_step', category='stats', param_pool=(5, 10, 20, 40, 60), description='窗口内符号持续性：是否从未翻负（全部 ≥0）。输出 0/1。'),
    'ts_sum': dict(nan_policy='skip', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_sum', category='stats', param_pool=(5, 10, 20, 40, 60), description='滚动求和。用途：区间累计（如 n 日累计量）。'),
    # [新增] 2026-10-29 缺失信息可搜索（ast修复建议.md §A.4）。
    'ts_valid_count': dict(nan_policy='elementwise', slots=(('d', 'int', None, None, (5, 10, 20, 40, 60), False),), func='ts_valid_count', category='stats', param_pool=(5, 10, 20, 40, 60), description='窗口 [i-d+1, i] 内有效（非 NaN/±inf）值个数（0..d）。用途：让"缺失"可被搜索 —— 与 ts_mean 等 nan_policy=skip 的原语搭配，可区分"窗口攒满且齐"与"窗口攒满但缺了 k 根"（skip 类会把后者拼成假值）。**冷启动不强制 NaN**：前 d-1 根按实际覆盖元素数计数。⚠️只统计，不填补。'),
    'ts_zscore': dict(nan_policy='skip', slots=(('d', 'int', None, None, (10, 20, 40, 60), False),), func='ts_zscore', category='location', param_pool=(10, 20, 40, 60), description='(当前值 − 窗口均值) / 标准差。用途：标准化偏离幅度。'),
    'tsf': dict(nan_policy='segment', slots=(('period', 'int', None, None, (10, 20, 40, 60), False),), func='_feature_tsf', category='trend', param_pool=(10, 20, 40, 60), description='时序预测：滚动线性回归外推下一期（= ts_predict + ts_slope，talib.TSF 对齐；仅用窗口内历史数据，无未来成分）。'),
    'var': dict(nan_policy='segment', slots=(('period', 'int', None, None, (10, 20), False),), func='_feature_var', category='volatility', param_pool=(10, 20), description='滚动方差（talib 对齐版）。'),
    # [修复] 2026-10-15 补白噪声基线（旧描述只写"理论中心 1"，会让使用者直接把
    #   0.95/0.9 读成均值回归；实测池内组合的基线低至 0.886）。
    'variance_ratio': dict(nan_policy='skip', slots=(('k', 'int', None, None, (2, 5, 10), False), ('d', 'int', None, None, (60, 120), False)), func='variance_ratio', category='diagnostic', param_pool=((2, 60), (5, 120), (10, 120)), description='滚动方差比（Lo-MacKinlay）= Var(k 期滚动和)/(k×Var(1 期值)): 1=随机游走, >1 趋势/动量, <1 反转/均值回归。⚠️阈值必须相对**白噪声基线**读，不能直接用 1：重叠 k 期和的有限样本下偏使基线<1，且 k 越大越低（本实现实测 0.983@(2,60) / 0.949@(5,120) / 0.886@(10,120)）⇒ 池内 (10,120) 的白噪声基线就有 0.886，别把 0.9 读成均值回归。输入必须为收益/差分序列。'),
    'vol_ratio': dict(nan_policy='skip', slots=(('short', 'int', None, None, (5,), False), ('long', 'int', None, None, (20,), False)), func='_feature_vol_ratio', category='momentum', data_args=1, data_vars=('VOLUME',), param_pool=((5, 20),), description='量比 = 短期均量 / 长期均量（默认 5/20）。用途：放量/缩量识别。'),
    'wilder_smooth': dict(nan_policy='recursive', slots=(('period', 'int', None, None, (10, 20, 40, 60), False),), func='_wilder_smooth', category='trend', param_pool=(10, 20, 40, 60), description='Wilder 平滑（递归 S=(S_prev×(p−1)+x)/p，初始值 SMA）。ATR/RSI 同款平滑。'),
    # [新增] 2026-10-09 补同义关系: 与 ts_decay_linear 数值等价（无缺口全窗口 rel≤4e-13），
    #   差异仅在缺口行为（talib 窗口含 NaN 即 NaN vs 自研跳过）。默认池保留 ts_decay_linear。
    'wma': dict(nan_policy='segment', slots=(('period', 'int', None, None, (5, 10, 20, 40, 60), False),), func='_feature_wma', category='trend', param_pool=(5, 10, 20, 40, 60), description='加权移动平均（线性权重，近端权重大）。≡ ts_decay_linear（无缺口等价；缺口时本函数窗口含 NaN 即输出 NaN）。'),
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
#
# ⚠️ 宏 ≠ 原语（2026-10-21 实测）：本节两个内置宏都**不是**近名原语的等价别名。
#   定位 = **示例 / GP 种子模板**，演示"宏 = 既有原语的组合"，不承诺与原语同口径。
#   需要严格统计口径时请直接调原语。
BETA_MACRO = dict(
    name='beta', params=('y', 'x', 'd'),
    body='ts_cov(y, x, d) / (ts_std(x, d) ** 2)',
    category='relation',
    description='Beta系数示例宏: Cov(y,x)/Var(x)（非严格 OLS；含 NaN 面板请用 reg_slope 原语）',
    # ── 形参命名（2026-10-21 规范对齐）──
    #   本宏形参 `(y, x, d)` = (被解释, 解释)，与 `reg_slope(y, x, d)` **完全一致**，
    #   也符合业内主流"被解释变量在前"：
    #     · WorldQuant Alpha101 `ts_regression(y, x, d, lag, rettype)`
    #     · GTJA 191 `REGBETA(Y, X, d)`
    #     · statsmodels `OLS(endog, exog)`；R `lm(y ~ x)`；Excel `SLOPE(known_ys, known_xs)`
    #     例外：`scipy.stats.linregress(x, y)` 为"解释在前"。
    #   [变更] 2026-10-21 原形参为 `(x, y)`（用 x 表示被解释变量，与数学习惯
    #     相反、且与 reg_slope 字母顺序颠倒）→ 改为 `(y, x)`。
    #     **位置语义未变**（第 1 参数仍=被解释、第 2 参数仍=解释）⇒ 所有位置调用
    #     （如 `beta(CLOSE, VOLUME, 20)`）的语义与历史结果不变（v3/v4 parity 为值级）。
    #
    # ── 与 `reg_slope` 原语的关系（2026-10-21 实测，**勿当等价别名**）──
    #   `beta(y,x,d)` ≡ Cov(y,x)/Var(x)；`reg_slope(y,x,d)` ≡ OLS(y~x) 斜率。
    #   · 干净数据：逐位一致（实测 max|diff| 1.8e-12）
    #   · 含 NaN 5%：**偏差可达 0.24**（约 20% 量级）—— 分子 `ts_cov` 按 y/x
    #     **配对**过滤 NaN，分母 `ts_std` 只过滤 **x 单边** NaN ⇒ 两者不是同一批点
    #   · 近零方差（var < 1e-15）：`reg_slope` 显式判 NaN；本宏是裸除，
    #     会给百万级数值
    #   ⇒ 需要严格 OLS 斜率/残差请用 `reg_slope` / `reg_resid` 原语
    #     （同一批有效配对点算 var/cov，且带零方差闸）。
    #   [拍板] 2026-10-21 用户：本宏保留"一般示例"定位，**不**改为 `reg_slope` 别名。
    # [S1-1] 2026-10-05 显式槽声明（6 元组：name/kind/min/max/pool/hard）。
    #   宏的标量槽与原语**同一套** `Slot` 声明 —— 铁律 T1「工具层零宏特判」。
    slots=(('d', 'int', None, None, (20, 40, 60), False),),
)

# [实验] 2026-10-04: ts_var 自 DECLARATIONS 原语转宏（v3 先行; v2 冻结层暂
# 保留 lambda 原语形态, 两引擎求值位级一致由 v3 regression parity 锁定）。
# 转宏依据: body 纯属既有原语组合（ts_std 的平方）, 与 beta 同构; 且方差与
# std 单调等价, 转宏腾出 volatility 池一个冗余名额（种子仍可用）。
#
# ⚠️ 与 `var` **原语**不等价（2026-10-21 实测，**勿互换**）：
#   · ddof：本宏 = ts_std²（**ddof=1**）；`var` 原语 = `_feature_var`（talib 对齐，
#     **ddof=0**）⇒ 比值恒为 n/(n-1)（窗口 d=10 时 ratio≈1.111，相对偏差 11%）
#   · 缺口：含 NaN 数据下本宏跳过 NaN（有效点≥2 即出值）；`var` 原语在缺口
#     场景大量 NaN（实测 T=100 / NaN 5%：本宏 9 个 NaN vs 原语 97 个）
#   ⇒ 需 talib 口径方差用 `var` 原语；需"std²(ddof=1)"口径用本宏。两者不互换。
TS_VAR_MACRO = dict(
    name='ts_var', params=('x', 'd'),
    body='ts_std(x, d) ** 2',
    category='volatility',
    description='滚动方差示例宏 = ts_std²(ddof=1)；与原语 var(talib/ddof=0) 不等价',
    slots=(('d', 'int', None, None, (10, 20, 40, 60), False),),
)


# ── 同义重复原语（数值等价，仅实现来源不同）─────────────────────────────────
# [新增] 2026-10-09 搜索池去重依据。两对原语在无缺口数据上数值等价（实测全窗口
#   rel ≤ 4e-15 / 4e-13），同时在池会让 GP 重复探索同一语义、因子库出现两种签名。
#   处置: **默认池只保留自研版**（缺口更鲁棒、参数池不更小），talib 版仅从默认池
#   排除 —— 仍可求值、仍可用 `weights` / `scope` 显式启用（不报错）。
#   消费方: gp/v53 与 mcts/v3 的 `default_scope_spec()` → `ScopeSpec(blacklist=…)`。
#   注: 维护版（gp/v52b 等）**不消费**本表，以保持与历史实验对照的基线口径。
SYNONYM_PAIRS = {
    'linearreg': 'ts_predict',        # talib.LINEARREG ≡ ts_predict（当期回归拟合值）
    'wma': 'ts_decay_linear',         # talib.WMA       ≡ ts_decay_linear（线性加权均值）
}
