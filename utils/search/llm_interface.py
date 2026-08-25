"""
utils/search/llm_interface.py — 契约4：LLM 接口规范
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》契约4 实现。
[标注] 2026-08-25 契约4 为「未来扩展」：协议已定义完整，待 LLM 内核接入。
  不影响 GP/MCTS 应用（GP/MCTS 不消费契约4）。接入时只需实现 SearchEngine
  + 复用 5 类参数分组（evaluator/fitness/seeds/metric/archive），零改现有契约。

定位:
  LLM 本质是"第四种内核"——消费种子（想法/前内核冠军）→ 产出表达式
  → 评估管道验证 → 反馈 → 再生成。契约4 补齐 LLM 侧的进出格式。

本文件只定义:
  1. LLMProvider 协议      — LLM 后端可插拔（OpenAI/DeepSeek/vLLM/Ollama）
  2. parse_llm_seeds()     — LLM 输出 → SeedSpec 列表（严格 JSON 优先）
  3. FeedbackSpec          — 反馈格式 schema（替代裸元组 survivors/failures）
  4. feedback_specs_from_report() — 从 SearchReport 自动构造反馈

不包含（归属 factor/v5/llm，已存在，不改动）:
  - prompt 构建（build_generate_prompt 等）
  - OpenAI/DeepSeek client 具体实现
  - generate / mutate / explain 业务逻辑
"""

from dataclasses import dataclass, field
import json
import re
from typing import Any, Callable, Dict, List, Optional, Protocol, runtime_checkable

from .seed_spec import SeedSpec


# ============================================================
# LLMProvider — LLM 后端协议（可插拔）
# ============================================================

@runtime_checkable
class LLMProvider(Protocol):
    """LLM 调用协议。

    实现约定:
        call(messages, temperature=0.8, max_tokens=2000) -> str

    新 provider：实现 call() 即可，零改 generator 业务逻辑。
    现有 factor/v5/llm/generator.py 的 custom_call 可包装成此协议的实现。
    """

    def call(self, messages: List[Dict[str, str]],
             temperature: float = 0.8,
             max_tokens: int = 2000) -> str:
        """发起一次 LLM 对话，返回文本回复。"""
        ...


# ============================================================
# LLM 输出解析（契约4 §5.2：严格 JSON 优先，兼容行格式）
# ============================================================

def parse_llm_seeds(text: str) -> List[SeedSpec]:
    """把 LLM 回复解析为 SeedSpec 列表。

    支持格式（按优先级）:
      1. JSON 对象:  {"seeds": [{"expression": "...", "meta": {...}}, ...]}
      2. JSON 数组:  [{"expression": "..."}, ...]
      3. JSON 数组:  ["expr1", "expr2", ...]          （expression-only）
      4. 行格式:     每行一个表达式，支持 # 注释 / 编号前缀（兼容旧 generator）

    Args:
        text: LLM 原始回复文本。

    Returns:
        SeedSpec 列表。无法解析出任何表达式时返回空列表。
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    # 尝试从代码块中提取 JSON
    for pattern in (
        r'```json\s*(\{.*?\})\s*```',
        r'```\s*(\{.*?\})\s*```',
        r'```json\s*(\[.*?\])\s*```',
        r'```\s*(\[.*?\])\s*```',
    ):
        m = re.search(pattern, cleaned, re.DOTALL)
        if m:
            try:
                return _parse_json_seeds(json.loads(m.group(1)))
            except (json.JSONDecodeError, ValueError):
                continue

    # 尝试整段直接 JSON 解析
    try:
        return _parse_json_seeds(json.loads(cleaned))
    except (json.JSONDecodeError, ValueError):
        pass

    # 退回行格式
    return _parse_line_seeds(cleaned)


def _parse_json_seeds(raw: Any) -> List[SeedSpec]:
    """从 JSON 数据构建 SeedSpec 列表。"""
    if isinstance(raw, dict):
        seeds = raw.get('seeds')
        if seeds is None:
            raise ValueError('JSON 对象缺少 seeds 字段')
    elif isinstance(raw, list):
        seeds = raw
    else:
        raise ValueError(f'LLM JSON 输出必须是对象或数组，收到 {type(raw).__name__}')

    result: List[SeedSpec] = []
    for item in seeds:
        if isinstance(item, str):
            expr = _clean_expression(item)
            if expr:
                result.append(SeedSpec(expression=expr))
        elif isinstance(item, dict):
            expr = item.get('expression')
            if expr is None:
                continue  # 缺必填字段的条目跳过（不因单条失败放弃整体）
            if not isinstance(expr, str):
                continue  # [修复] 2026-08-13 非字符串 expression（如数字）拒绝，
                          # 与行格式分支的 _looks_like_expression 行为一致（P2）
            expr = _clean_expression(expr)
            if expr:
                result.append(SeedSpec.from_dict({**item, 'expression': expr}))
    return result


def _parse_line_seeds(text: str) -> List[SeedSpec]:
    """行格式解析（兼容旧 generator 输出）。

    仅保留"看起来像表达式"的行——必须含变量（大写字母）或括号，
    排除 LLM 拒绝/闲聊等纯文本行（如"很抱歉，我无法生成因子。"）。
    """
    result: List[SeedSpec] = []
    for line in text.split('\n'):
        line = line.strip()
        if not line or line.startswith(('#', '//', '```')):
            continue
        if '#' in line:
            line = line.split('#')[0].strip()
        expr = _clean_expression(line)
        if expr and _looks_like_expression(expr):
            result.append(SeedSpec(expression=expr))
    return result


def _looks_like_expression(s: str) -> bool:
    """启发式判断是否像因子表达式（而非自然语言文本）。

    因子 DSL 表达式特征: 至少包含一个大写变量名（如 CLOSE/AMOUNT）或一对括号。
    说明: 纯启发式，宽松放行（宁可多收再过滤，不误杀合法表达式）。
    """
    if '(' in s or ')' in s:
        return True
    return bool(re.search(r'[A-Z]{2,}', s))


def _clean_expression(s: str) -> str:
    """清理单条表达式字符串：去引号/分隔符/编号前缀。"""
    s = s.strip().strip('"').strip("'").strip(',').strip(';')
    s = re.sub(r'^\d+[\.\)、]\s*', '', s)
    return s


# ============================================================
# FeedbackSpec — 反馈格式 schema（契约4 §5.3）
# ============================================================

ALIVE = 'alive'
DEAD = 'dead'
_VALID_STATUS = {ALIVE, DEAD}


@dataclass
class FeedbackSpec:
    """单条评估反馈（替代裸元组 survivors/failures）。

    Args:
        expression: 被反馈的表达式。
        score: 评估分数。必须带 metric 语义（跨 metric 不写入 prompt）。
        metric: 评分体系标签（与契约1同一体系，不透明字符串）。
        reason: 失败原因 / 存活依据（LLM 可读的自然语言）。
        status: 存活状态，'alive' | 'dead'。
    """
    expression: str
    score: Optional[float] = None
    metric: str = ''
    reason: str = ''
    status: str = ALIVE

    def __post_init__(self):
        """[修复] 2026-08-13 宽松归一 status 与 score（P3）。

        收敛裸字符串 status 的拼写错误隐患（未知值归 ALIVE），并对 score
        做数值归一（防御性；正常路径已由 SeedSpec._coerce_score 处理）。
        宽松而非硬拒绝，符合"演进友好"哲学。
        """
        if self.status not in _VALID_STATUS:
            self.status = ALIVE
        if self.score is not None and not isinstance(self.score, (int, float)):
            try:
                self.score = float(self.score)
            except (TypeError, ValueError):
                self.score = None

    def to_prompt_line(self) -> str:
        """渲染为一行可读文本（供 prompt 直接嵌入）。"""
        score_str = f'{self.score:+.4f}' if self.score is not None else 'NA'
        return f'[{self.status}] {score_str} ({self.metric})  {self.expression}'


def feedback_specs_from_report(report,
                               status_fn: Optional[Callable[[SeedSpec], str]] = None,
                               reason_fn: Optional[Callable[[SeedSpec], str]] = None,
                               metric: str = '') -> List[FeedbackSpec]:
    """从 SearchReport 自动构造 FeedbackSpec 列表。

    Args:
        report: 契约2 的 SearchReport（含 best_pool）。
        status_fn: 每条的 status 判定函数 spec -> 'alive'|'dead'。None 默认全 alive。
        reason_fn: 每条的 reason 生成函数 spec -> str。None 默认空。
        metric: 覆盖 report.metric；为空则用 report.metric。

    Returns:
        FeedbackSpec 列表（与 best_pool 一一对应）。
    """
    pool = getattr(report, 'best_pool', [])
    metric = metric or getattr(report, 'metric', '')
    out: List[FeedbackSpec] = []
    for spec in pool:
        out.append(FeedbackSpec(
            expression=_to_str(spec.expression),
            score=spec.score,
            metric=spec.metric or metric,
            reason=reason_fn(spec) if reason_fn else '',
            status=status_fn(spec) if status_fn else ALIVE,
        ))
    return out


def _to_str(expression: Any) -> str:
    """expression 转字符串（当前版本约定为 DSL 字符串）。"""
    if isinstance(expression, str):
        return expression
    return str(expression)
