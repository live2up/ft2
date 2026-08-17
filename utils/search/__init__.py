"""
utils/search/ — 规范架构的公共契约实现（契约1-4）
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》实现。待审核，未接入任何引擎。

本包只定义"边界格式 + 语义约定"，不定义消费策略，不依赖任何现有引擎
（gp / mcts / factor / signals 均不 import 本包）。

模块一览:
  seed_spec.py      契约1: SeedSpec 种子接力格式 + 缓存指纹
  report.py         契约2: SearchReport 统一输出
  evaluator.py      契约3: 评估管道协议（tree → 面板 → 分数）
  llm_interface.py  契约4: LLMProvider 协议 + LLM 输出解析 + FeedbackSpec
  orchestrator.py   编排层（非契约）: relay() 实现 GP↔MCTS 互喂种子，延迟 import 引擎

接入约定:
  各内核（GP/MCTS/LLM/空间工程师）通过本包消费种子、产出报告、复用评估
  协议；接入点由各内核自定，本包不规定"怎么做"。
  注意：本包 import 不触发任何引擎（orchestrator 用延迟 import 保证此点）。
"""

from .seed_spec import (
    SCHEMA_VERSION,
    FINGERPRINT_VERSION,
    SeedSpec,
    SeedSpecFile,
    load_seed_spec_file,
    save_seed_spec_file,
    make_cache_fingerprint,
    make_metric_tag,
)
from .report import (
    SearchReport,
    report_from_seed_file,
)
from .evaluator import (
    EvaluatorSpec,
    FitnessSpec,
    is_evaluator,
    is_fitness,
)
from .llm_interface import (
    LLMProvider,
    FeedbackSpec,
    ALIVE,
    DEAD,
    parse_llm_seeds,
    feedback_specs_from_report,
)

__all__ = [
    # 契约1
    'SCHEMA_VERSION', 'FINGERPRINT_VERSION',
    'SeedSpec', 'SeedSpecFile',
    'load_seed_spec_file', 'save_seed_spec_file',
    'make_cache_fingerprint', 'make_metric_tag',
    # 契约2
    'SearchReport', 'report_from_seed_file',
    # 契约3
    'EvaluatorSpec', 'FitnessSpec', 'is_evaluator', 'is_fitness',
    # 契约4
    'LLMProvider', 'FeedbackSpec', 'ALIVE', 'DEAD',
    'parse_llm_seeds', 'feedback_specs_from_report',
]
