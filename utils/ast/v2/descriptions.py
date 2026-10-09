"""原语描述表（集中维护）— 智能体/人理解"每个原语做什么"的语义出口。

=============================================================================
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
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions★ 描述表：register 时兜底合并

=============================================================================
【一】架构结构 —— 第 [2] 层：描述（与 registry / functions 同层）
  结构位置    声明层的"语义注释"附属表：纯数据，无逻辑
  上游依赖  无（不 import 任何内部模块）
  下游被依赖  registry（register 时兜底查表）· LLM 语法出口 / 原语手册 / 人 review
  同层分工    registry = 登记与自洽 · descriptions = 说得清 · functions = 算得出
  本层职责    只回答"这个原语做什么用"；改描述只动这里，不动 90 行注册调用
  边界与注意
    · 零逻辑：全文件只有一个 Dict 字面量，合并规则写在 registry.register 内
    · 一句话三要素（≤60 字）：做什么 + 何时用 + 输出语义；参数池不重复（元数据已有）

【二】函数结构关系 —— 无函数，唯一符号是一个 Dict
  DESCRIPTIONS: Dict[str, str]              ← 全文件唯一符号（按函数族分段）
       ▲
       │ 合并规则（写在 registry.register 里，不在本文件）：
       │   desc = description or DESCRIPTIONS.get(name_lower, '')
       └─ ① 注册时显式给的 description 优先（如 granger_f / beta）
          ② 未给时本表兜底 ⇒ 无需改 90 行 register 调用
=============================================================================
   合并规则（写在 registry.register 里）：
       desc = description or DESCRIPTIONS.get(name_lower, '')
       ⇒ ① 注册时显式给的 description 优先（如 granger_f / beta）
               ② 未给时本表兜底 ⇒ **无需改 90 行 register 调用**

       [定位] 2026-09-14：此前 `description` 覆盖率仅 2/90（2%），"理解函数逻辑"完全
         依赖读源码。本表把 90 条补到 100%——供智能体（LLM）做实验规划、供人 review、
         供"原语手册"生成（tmp/gen_primitive_manual.py → docs/原语手册.md）。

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
    # [修复] 2026-10-09 原描述"线性外推值（下一期预测）"与实现矛盾：ts_predict 返回
    #   a+b*(window-1) = 当期拟合值（与 linearreg 等价）；"外推下一期"是 tsf。与 core 声明源同步。
    'ts_predict':     '序列对时间回归的当前期拟合值（≡ linearreg；外推下一期请用 tsf）。',
    'ts_resid':       '序列对时间回归的残差（当前值相对趋势线的偏离）。用途：去趋势后的偏离度。',
    'ts_rsq':         '序列对时间回归的 R²。用途：趋势的"干净程度"（解释度）。',
    'ts_ar_resid':    'AR(p) 自回归残差 (order 决定阶数 p, 默认 5; 窗口自动推导)。用途：剔除自身惯用模式后的"新信息"。',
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
    # ── 扩张统计（起始→当前，无固定窗口；min_p=输出起始位置，前 min_p-1 期不输出）──
    'expanding_mean':      '扩张均值：起始至当前的全历史均值。用途：长期基线。',
    'expanding_median':    '扩张中位数：起始至当前的中位数。',
    'expanding_std':       '扩张标准差：起始至当前的标准差。',
    'expanding_percentile': '扩张分位数值（nearest-rank，与 ts_quantile 口径一致）。',
    # ── 其他时序 ──
    'ts_hump':        '窗口内驼峰形态检测（先涨后跌、中间高两端低）。输出 0/1。',
    'persist':        '信号持续性：最近 n 期是否连续同向（>0）。输出 0/1；窗口内 NaN 忽略，冷启动/全 NaN 窗口输出 NaN（对齐 ts_step）。用途：滤单日噪声、确认信号。',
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
    'tsf':            '时序预测：滚动线性回归外推下一期（= ts_predict + ts_slope，talib.TSF 对齐；仅用窗口内历史数据，无未来成分）。',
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
# [删除] 2026-09-14（A 方案）业务族表 BUSINESS_GROUPS / BUSINESS_GROUP_TITLES
# ============================================================
# 曾有 12 个"业务族"（trend/momentum/volatility/volume/location/relation/stats/
# confirm/transform/cross_section/math/diagnostic）横跨旧的技术分类。
# 分类体系换代（8 场景分类 + diagnostic）后它与新分类 90% 重叠、却在 9 个函数上
# 冲突（vol_ratio/amt_ratio 量能↔momentum、logret 变换↔momentum、persist/ts_step/
# ts_hump 形态确认↔relation·stats、ts_delay/ts_decay_linear/wilder_smooth
# 变换↔stats·trend）——留着即第二套权威，语义会持续漂移，故**硬删除**。
#
# 迁移指引（若旧代码 import 了这两个名字）：
#   BUSINESS_GROUPS[n]        → FUNC_REGISTRY[n].category          （唯一权威）
#   按组遍历                   → FUNC_CATEGORIES[cat] + registry.CATEGORY_TITLES
#   "量能/形态确认/变换"等方向预算 → weights= 自定义组，配方见 docs/原语手册.md
#                              （示例：weights={'volume_pack': (['vol_ratio','amt_ratio'], 2), ...}）
# 不保留运行时别名解析（同"一语义一名"处置原则：减少调用面，兼容在调用侧改）。


