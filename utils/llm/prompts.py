"""
utils/llm/prompts.py — Prompt 模板系统
=============================================================================
[迁移] 2026-08-28 从 factor/v5/llm/prompts.py 迁入 utils/llm（v5 已冻结，
LLM 内核在 utils/llm 独立演进），核心逻辑不变：
  - SYSTEM 原语表动态同步自 utils.ast.v2.grammar_spec_compact()
  - GENERATE / MUTATE / EXPLAIN / FEEDBACK 四种场景
  - build_feedback_prompt 兼容裸元组 + 契约4 FeedbackSpec
[调整] 2026-10-06 波一迁移：原语表来源 utils.ast.v2 → v3
  （用户拍板「分两步真替代」）。函数同名直迁；v3 的语法出口**多一段
  "Macro seeds"**（beta/ts_var 宏进表）——LLM prompt 文本因此与 v2 时代
  不逐位一致，属预期（本模块是文本消费者，验收口径 = 功能等价）。

原 [重构] 2026-07-10：SYSTEM 原语表改为动态同步自 grammar_spec_compact()，
彻底消除与 ast.v2 FUNC_REGISTRY 的手工不同步，任何 v2 更新自动生效。
"""

from typing import List, Optional

# [调整] 2026-10-06 波一迁移：utils.ast.v2 → v3 同名直迁。
from utils.ast.v3 import grammar_spec_compact
from utils.search.llm_interface import FeedbackSpec

# ════════════════════════════════════════════════════════════
# 系统 Prompt — 角色/规范 (静态) + 原语表 (动态同步自 ast.v3)
# ════════════════════════════════════════════════════════════

_SYSTEM_HEAD = """你是一个量化因子生成器。你的任务是生成多因子截面排名表达式，用于股票/行业轮动策略。

每个表达式对 N 个品种（股票/行业指数）计算因子值，截面排名最高的 Top K 被买入。

## 语法规则

表达式使用纯 Python 中缀语法。注意区分大小写。

## 可用原语（自动同步自 ast.v3 — FUNC_REGISTRY / 变量注册表）

> 以下原语表由代码自动生成, 与表达式引擎完全一致。不要使用表中未列出的函数或变量。

"""

_SYSTEM_TAIL = """## 因子表达式规范

1. 因子值域应近似 [-3, 3]，极端值会被截断
2. 因子用时序函数(ts_*)构造，输出原始因子值；截面排名由回测引擎自动处理，**不要写外层 cs_rank / cs_zscore**
3. 用 ts_rank / ts_zscore 做时序归一化，消除不同品种的量纲差异
4. 避免对 VOLUME/AMOUNT 直接比较(量纲差异大)，先用 ts_zscore 或 ts_roc 归一化
5. 典型模式: ts_rank( 时序算子(数据, 窗口), 排名窗口 )

## 双变量回归（v2 实际可用函数名）

- reg_slope(y, x, d)    斜率 β
- reg_intercept(y, x, d) 截距 α
- reg_resid(y, x, d)    残差
- reg_predict(y, x, d)   预测值
- reg_rsq(y, x, d)      R²
- 单变量趋势: ts_slope(x,d) / ts_resid(x,d) / ts_rsq(x,d) / ts_intercept(x,d) / ts_predict(x,d)

## 因子类别参考

| 类别 | 核心思想 | 典型模式 |
|------|---------|---------|
| 动量 | 强者恒强 | ts_roc(CLOSE, w) |
| 反转 | 涨多必跌 | -ts_roc(CLOSE, w) |
| 低波动 | 低波溢价 | -ts_std(RETURNS, w) |
| 量价背离 | 量与价脱节 | ts_corr(CLOSE, VOLUME, w) |
| 流动性 | 资金流向 | ts_roc(VOLUME, w) |
| 质量 | 价格路径质量 | ts_zscore(RETURNS, w) * ts_roc(CLOSE, w) |
| 统计偏离 | 均值回归 | -(CLOSE - ts_mean(CLOSE, w)) / ts_std(CLOSE, w) |
| 趋势强度 | 单边市特征 | adx(HIGH, LOW, CLOSE, 14) |
| 波动突破 | 低波转高波 | natr(HIGH, LOW, CLOSE, 7) / ts_mean(natr(HIGH, LOW, CLOSE, 7), 60) |

## 输出格式

每条因子一行，纯表达式字符串。带简短注释说明因子逻辑。
例如:
cs_rank(ts_roc(CLOSE, 20))  # 20日动量截面排名
"""

# 动态拼接: 原语表取自 ast.v3, 保证与引擎完全一致
SYSTEM = _SYSTEM_HEAD + grammar_spec_compact() + _SYSTEM_TAIL

# ════════════════════════════════════════════════════════════
# Few-shot 示例
# ════════════════════════════════════════════════════════════

FEWSHOT_GENERATE = """## 优秀因子示例

# 动量类（时序排名，截面排名由回测引擎自动处理）
ts_rank(ts_roc(CLOSE, 20), 60)
ts_rank(ts_roc(CLOSE, 60), 120)

# 反转类
-ts_rank(ts_roc(CLOSE, 5), 60)
-ts_rank(ts_roc(CLOSE, 10), 60)

# 低波动
-ts_std(RETURNS, 60)
-ts_rank(ts_std(RETURNS, 20), 120)

# 量价关系
ts_corr(CLOSE, VOLUME, 20)
ts_rank(ts_roc(CLOSE, 20) * ts_roc(VOLUME, 5), 60)

# 统计偏离（从低点反弹幅度）
ts_rank(CLOSE / ts_min(CLOSE, 10) - 1, 60)
ts_zscore(ts_roc(CLOSE, 5), 60)

# 趋势 + 波动
adx(HIGH, LOW, CLOSE, 14)
ts_roc(CLOSE, 20) / (natr(HIGH, LOW, CLOSE, 14) + 0.01)

# 路径质量 (高收益+低波动)
ts_zscore(RETURNS, 20) / (ts_std(RETURNS, 20) + 0.01)

# 多因子融合（短中期动量双频确认）
ts_rank(ts_roc(CLOSE, 5), 60) + ts_rank(ts_roc(CLOSE, 20), 120)
"""

FEWSHOT_EXPLAIN = """## 因子解释示例

输入: cs_rank(ts_roc(CLOSE, 20))
解释: 这是一个动量因子。先计算每只股票过去20天的收益率(ts_roc)，然后在横截面上排名(cs_rank)。排名最高的股票是近期涨幅最大的。

输入: cs_rank(ts_corr(CLOSE, VOLUME, 20) * ts_roc(VOLUME, 5))
解释: 这是一个量价共振因子。ts_corr 度量过去20天价格与成交量的相关性(量价同步程度)，ts_roc(VOLUME,5) 度量近5天成交量变化。两者相乘：量价同步性强 + 放量的股票得分高，代表有资金推动的可持续涨势。
"""


# ════════════════════════════════════════════════════════════
# Prompt 构建函数
# ════════════════════════════════════════════════════════════

def build_generate_prompt(idea: str, n: int = 10,
                          context: str = "",
                          avoid: Optional[List[str]] = None) -> str:
    """构建因子生成 Prompt

    Args:
        idea: 因子想法描述 (自然语言)
        n: 生成数量
        context: 上下文 (已有优秀因子等)
        avoid: 已有表达式列表 (去重)
    """
    parts = [SYSTEM, FEWSHOT_GENERATE]

    if context:
        parts.append(f"\n## 已有优秀因子 (参考方向，勿重复)\n{context}")

    if avoid:
        avoid_str = "\n".join(f"- {e}" for e in list(avoid)[:20])
        parts.append(f"\n## 禁止生成的重复因子\n{avoid_str}")

    parts.append(f"""\n## 当前任务

根据以下想法，生成 {n} 个因子表达式：

"{idea}"

要求:
- 每条一行，纯表达式 + 简短注释
- 先考虑截面排名因子(cs_rank在最外层)
- 参数窗口多样化(5/10/20/60/120天)
- 输出JSON数组格式: ["表达式 # 注释", ...]""")

    return "\n".join(parts)


def build_mutate_prompt(expr: str, strategy: str, n: int = 5) -> str:
    """构建因子变异 Prompt

    Args:
        expr: 原始表达式
        strategy: 变异策略 (change_window / swap_operator / add_term / etc)
        n: 变异数量
    """
    strategies = {
        "change_window": "改变时序窗口参数(如20→10, 20→60, 20→120)",
        "swap_operator": "替换算子类型(如ts_roc→ts_zscore, ts_mean→ema)",
        "add_term": "在表达式中增加一个乘项/加项(增量价/波动/趋势维度)",
        "reverse_direction": "反转因子方向(如正动量→反转, 正相关→负相关)",
        "cross_section": "将时序表达式包装为截面排名(加cs_rank)",
    }
    strategy_desc = strategies.get(strategy, strategy)

    return f"""{SYSTEM}

## 变异任务

原始表达式: {expr}
变异策略: {strategy_desc}

生成 {n} 个变异体，保持原始因子的核心思想，按策略方向做局部调整。
输出JSON数组格式: ["表达式 # 注释", ...]"""


def build_explain_prompt(expr: str) -> str:
    """构建因子解释 Prompt"""
    return f"""{SYSTEM}
{FEWSHOT_EXPLAIN}

## 解释任务

请解释这个因子表达式的含义：
{expr}

要求:
- 50字以内的简洁解释
- 说明因子在做什么，看重什么特征的股票
- 指出属于哪类因子（动量/反转/波动/量价/质量等）"""


def _render_feedback_item(item) -> str:
    """把反馈条目渲染成一行（兼容 FeedbackSpec 与裸元组）。

    [新增] 2026-08-28 契约4 对齐：优先 FeedbackSpec.to_prompt_line()；
    裸元组 (expr, score[, score2]) 走旧格式。
    """
    if isinstance(item, FeedbackSpec):
        return item.to_prompt_line()
    if isinstance(item, (list, tuple)):
        if len(item) >= 3:
            return f"  ICIR={item[1]:.2f} SR={item[2]:.2f}  {item[0]}"
        if len(item) >= 2:
            return f"  IC={item[1]:+.4f}  {item[0]}"
        return f"  {item[0]}"
    return f"  {item}"


def build_feedback_prompt(idea: str, n: int = 10,
                          survivors: Optional[List] = None,
                          failures: Optional[List] = None,
                          round_id: int = 1,
                          avoid: Optional[List[str]] = None) -> str:
    """构建带评估反馈的生成 Prompt（自动化循环关键）

    Args:
        idea: 因子想法描述
        n: 生成数量
        survivors: 上一轮存活的因子（FeedbackSpec 列表或 [(expr, score, ...)]）
        failures: 上一轮失败的因子（FeedbackSpec 列表或 [(expr, 原因)]）
        round_id: 当前轮次
        avoid: 累计已生成的所有表达式（去重）
    """
    parts = [SYSTEM, FEWSHOT_GENERATE]

    if survivors or failures:
        parts.append(f"\n## 第 {round_id - 1} 轮评估反馈")

        if survivors:
            parts.append("\n### 存活因子（IC 有效）— 深入挖掘这些方向")
            for item in survivors:
                parts.append(f"  {_render_feedback_item(item)}")

        if failures:
            parts.append("\n### 失败因子（IC 无效）— 放弃这些方向")
            for item in list(failures)[:5]:
                parts.append(f"  {_render_feedback_item(item)}")

        parts.append("\n要求: 基于存活方向做变异深化，抛弃失败方向。")

    if avoid:
        avoid_str = "\n".join(f"- {e}" for e in list(avoid)[:30])
        parts.append(f"\n## 禁止生成的重复因子\n{avoid_str}")

    parts.append(f"""\n## 第 {round_id} 轮任务

根据以下想法和上一轮反馈，生成 {n} 个因子表达式：

"{idea}"

要求:
- 每条一行，纯表达式 + 简短注释
- 优先在存活方向上做窗口/算子变异
- 输出JSON数组格式: ["表达式 # 注释", ...]""")

    return "\n".join(parts)
