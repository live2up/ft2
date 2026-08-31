"""
utils/llm/memory.py — LLM 内核记忆封装（成功/失败模式）
=============================================================================
[新增] 2026-08-28 依据《本地搜索框架》融合点1（统一因子库）设计。

定位：
  契约6 ExpressionArchive 是 LLM 内核的长期记忆（结构化、可查询）。
  本模块做薄封装：从 Archive 提取「成功模式」与「失败模式」，
  格式化为 prompt 上下文，供 LLM 读记忆决定方向（WorkBuddy 循环的记忆环）。

记忆语义（对齐 XAlpha/FactorMiner 经验记忆）：
  - 成功模式 = 高 fitness 的存活因子 → 提示 LLM「深入这些方向」
  - 失败模式 = fitness == -999（评估无效/IC 门控不过）→ 提示 LLM「放弃这些方向」

说明：
  - Archive 已由 engine 在评估后 register，本模块只读不写。
  - metric 过滤保证跨评分体系不混比（契约1 §2.6）。
"""

from typing import List, Optional, Tuple

from utils.search.archive import ExpressionRecord, ExpressionArchive


class LLMMemory:
    """LLM 内核记忆封装。

    Args:
        archive: 契约6 表达式归档库（共享实例，engine 写入后本模块读取）。
        metric: 评分体系标签（只读同 metric 的记录，跨 metric 不混比）。
        source: 来源过滤（默认 'llm'，只看本内核产出的记录；传 '' 看全部）。
    """

    def __init__(self, archive: ExpressionArchive,
                 metric: str = '',
                 source: str = 'llm'):
        self.archive = archive
        self.metric = metric
        self.source = source

    def _all_records(self) -> List[ExpressionRecord]:
        records = self.archive.query(metric=self.metric) if self.metric else \
            [r for r in self._all_unfiltered()]
        if self.source:
            records = [r for r in records if r.source == self.source]
        return records

    def _all_unfiltered(self) -> List[ExpressionRecord]:
        # [新增] 2026-08-28 query 不接受空 metric 过滤，空 metric 时退化为 top_k 全集
        # 用一个大 k 取全部记录（InMemoryArchive 单进程规模有限，可接受）
        return self.archive.top_k(k=len(self.archive), metric='')

    def success_patterns(self, k: int = 10) -> List[ExpressionRecord]:
        """成功模式：fitness 最高的 k 个（已按降序）。"""
        return self.archive.top_k(k, metric=self.metric)

    def failure_patterns(self, k: int = 5) -> List[ExpressionRecord]:
        """失败模式：fitness == -999（评估无效/IC 门控不过）的 k 个。

        -999 语义 = 语法通过但金融上无效（NaN 面板 / 常数 / IC 门控拒绝），
        正对应「放弃这些方向」的反馈。
        """
        invalid = [r for r in self._all_records() if r.fitness <= -999.0]
        return invalid[:k]

    def context_string(self, k_success: int = 10,
                       k_failure: int = 5) -> str:
        """把成功 + 失败模式格式化为 prompt 上下文字符串。

        Returns:
            可直接嵌入 build_generate_prompt(context=...) 的文本；
            无记忆时返回空字符串。
        """
        parts = []

        success = self.success_patterns(k_success)
        if success:
            lines = [
                f"- {r.expression}  (fitness={r.fitness:+.3f})"
                for r in success
            ]
            parts.append("存活因子（深入这些方向）:\n" + "\n".join(lines))

        failure = self.failure_patterns(k_failure)
        if failure:
            lines = [f"- {r.expression}" for r in failure]
            parts.append("无效因子（放弃这些方向）:\n" + "\n".join(lines))

        return "\n\n".join(parts)

    def snapshot(self, k_success: int = 10, k_failure: int = 5
                 ) -> Tuple[List[ExpressionRecord], List[ExpressionRecord]]:
        """返回 (成功记录, 失败记录) 二元组，供 engine 灵活使用。"""
        return self.success_patterns(k_success), self.failure_patterns(k_failure)

    def __len__(self) -> int:
        return len(self._all_records())
