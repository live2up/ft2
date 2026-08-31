"""
utils/llm/generator.py — LLM 因子生成器
=============================================================================
[迁移] 2026-08-28 从 factor/v5/llm/generator.py 迁入 utils/llm（v5 已冻结）。
[重构] 2026-08-28 去硬编码 client：LLMGenerator 改为接收契约4 LLMProvider 对象，
  由调用方（探索脚本 / LLMEngine）注入，client 构造收敛到 provider.py。

提供能力（与原版一致）:
  generate(idea, n)           → 按自然语言想法生成因子表达式
  generate_with_feedback(...)  → 带评估反馈的迭代生成
  mutate(expr, strat)         → 语义变异
  explain(expr)               → 自然语言解释

[重构] 2026-08-28 解析改用契约4 parse_llm_seeds（严格 JSON 优先 + 行格式兼容），
  替代原 _parse_response 的脆弱正则，LLM 输出合法性由格式契约根治。
"""

from typing import Callable, List, Optional, Tuple

from utils.search.llm_interface import LLMProvider, parse_llm_seeds

from .prompts import (
    build_generate_prompt, build_mutate_prompt,
    build_explain_prompt, build_feedback_prompt,
)

_SYSTEM_GENERATE = "你是量化因子生成器。严格按照要求输出，不要多余文字。"
_SYSTEM_MUTATE = "你是量化因子变异器。严格输出，不要多余文字。"
_SYSTEM_EXPLAIN = "你是量化因子解释器。简洁扼要。"


class LLMGenerator:
    """LLM 因子生成器 — 自然语言 → AST DSL 表达式编译器

    用法:
        >>> from utils.llm import make_provider, LLMGenerator
        >>> provider = make_provider("deepseek", api_key=...)
        >>> gen = LLMGenerator(provider)
        >>> exprs = gen.generate("量价背离方向", n=10)
    """

    def __init__(self, provider: LLMProvider):
        """
        Args:
            provider: 满足契约4 LLMProvider 协议的对象（call(messages)->str）。
                用 utils.llm.provider.make_provider() 构造。
        """
        if provider is None:
            raise ValueError('LLMGenerator 需要 provider（LLMProvider 协议）')
        self.provider = provider

    # ── 内部 ──

    def _call(self, prompt: str, temperature: float,
              max_tokens: int, system: str) -> str:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        return self.provider.call(messages, temperature=temperature,
                                  max_tokens=max_tokens)

    @staticmethod
    def _dedup(exprs: List[str], n: int) -> List[str]:
        """保序去重，截断到 n 条"""
        seen = set()
        result = []
        for e in exprs[:n]:
            if e not in seen:
                seen.add(e)
                result.append(e)
        return result

    # ── 公开 API ──

    def generate(self, idea: str, n: int = 10,
                 context: str = "",
                 avoid: Optional[List[str]] = None,
                 temperature: float = 0.8) -> List[str]:
        """根据自然语言想法生成因子表达式

        Returns:
            因子表达式字符串列表（已去重、截断到 n）
        """
        prompt = build_generate_prompt(idea, n, context, avoid)
        text = self._call(prompt, temperature, max_tokens=3000,
                          system=_SYSTEM_GENERATE)
        seeds = parse_llm_seeds(text)
        exprs = [str(s.expression) for s in seeds]
        return self._dedup(exprs, n)

    def generate_with_feedback(self, idea: str,
                               survivors: Optional[List] = None,
                               failures: Optional[List] = None,
                               round_id: int = 1,
                               n: int = 10,
                               avoid: Optional[List[str]] = None,
                               temperature: float = 0.8) -> List[str]:
        """带评估反馈的迭代生成（自动化循环入口）

        Args:
            idea: 因子想法描述
            survivors: 存活因子（FeedbackSpec 列表或 [(expr, score, ...)]）
            failures: 失败因子（FeedbackSpec 列表或 [(expr, 原因)]）
            round_id: 当前轮次编号
            n: 生成数量
            avoid: 累计已生成的所有表达式（去重）
            temperature: 创造力参数

        Returns:
            因子表达式字符串列表
        """
        prompt = build_feedback_prompt(idea, n, survivors, failures,
                                       round_id, avoid)
        text = self._call(prompt, temperature, max_tokens=3000,
                          system=_SYSTEM_GENERATE)
        seeds = parse_llm_seeds(text)
        exprs = [str(s.expression) for s in seeds]
        return self._dedup(exprs, n)

    def mutate(self, expr: str, strategy: str = "change_window",
               n: int = 5, temperature: float = 0.7) -> List[str]:
        """对给定表达式做语义变异

        Args:
            expr: 原始表达式
            strategy: 变异策略（change_window/swap_operator/add_term/
                      reverse_direction/cross_section）
            n: 变异数量
        """
        prompt = build_mutate_prompt(expr, strategy, n)
        text = self._call(prompt, temperature, max_tokens=1500,
                          system=_SYSTEM_MUTATE)
        seeds = parse_llm_seeds(text)
        return [str(s.expression) for s in seeds][:n]

    def explain(self, expr: str) -> str:
        """用自然语言解释因子含义（一句话）"""
        prompt = build_explain_prompt(expr)
        return self._call(prompt, temperature=0.3, max_tokens=200,
                          system=_SYSTEM_EXPLAIN).strip()
