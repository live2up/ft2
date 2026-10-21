"""
utils/llm — LLM 因子探索内核（L5 自治研究员，AST DSL 载体）
=============================================================================
[新增] 2026-08-28 依据《规范架构》契约4 + SearchEngine 协议。

定位：
  LLM 是"第四种内核"，与 utils/gp/v51、utils/mcts/v2 平级。通过
  SeedSpecFile 单向接力，零代码耦合。LLM 只负责"想"（生成 DSL 表达式），
  评估复用 factor/v6 硬件，记忆复用契约6 ExpressionArchive。

  [口径] 2026-10-21：llm 是 **ast v3 消费端**，故配 **v3 后端**的 factor/v6
  （已转维护）；主力层 factor/v61 是 ast v4 原生，与 llm 当前树类型不匹配，
  llm 若要接 v4 主线需先做 AST 换代（另行立项）。

模块：
  provider.py   — LLMProvider 可插拔实现（OpenAI 兼容 / 自定义）
  prompts.py    — Prompt 模板（原语表动态同步自 ast.v2）
  generator.py  — LLMGenerator（generate/mutate/explain/feedback）
  memory.py     — LLMMemory（成功/失败模式，底层用 Archive）
  engine.py     — LLMEngine（SearchEngine 协议 + run 闭环）

快速使用：
  >>> from utils.llm import make_provider, LLMEngine
  >>> from factor.v6 import make_evaluator, IndustryFitness
  >>> provider = make_provider("deepseek", api_key="...")
  >>> evaluator = make_evaluator(data_dict)
  >>> fitness = IndustryFitness(future_ret, returns, top_n=3)
  >>> engine = LLMEngine(evaluator, fitness, provider,
  ...                    goal="探索动量类因子", metric="sharpe_top3")
  >>> engine.run()
  >>> report = engine.to_search_report()
"""

from .provider import (
    make_provider,
    OpenAICompatibleProvider,
    CustomProvider,
)
from .generator import LLMGenerator
from .memory import LLMMemory
from .engine import LLMEngine

__all__ = [
    # provider
    'make_provider', 'OpenAICompatibleProvider', 'CustomProvider',
    # generator
    'LLMGenerator',
    # memory
    'LLMMemory',
    # engine
    'LLMEngine',
]
