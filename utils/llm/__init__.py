"""
utils/llm — LLM 因子探索内核（L5 自治研究员，AST DSL 载体）
=============================================================================
[新增] 2026-08-28 依据《规范架构》契约4 + SearchEngine 协议。

── 状态：**暂停开发**（2026-10-21 用户拍板）──────────────────────────────────
  · **无实际对接方**：全库**零生产消费端**（无人 import 本模块）——自建成至今
    未接入任何真实流程，仅存于设计文档（docs/plans/2026-08-28-llm-engine-design.md）。
  · **暂停口径**：不接收新功能 / 新对接 / 新消费端；缺陷可修、注释可改。
    **不做 AST 换代**（不接 ast v4 / factor-v61 主力栈）、**不做 IR 适配**
    （utils/mcts/v3 挂账清单 ③ 随之暂缓）。
  · **为何保留**：契约4（LLMProvider / parse_llm_seeds）与 utils/search/llm_interface.py
    仍在使用，模块保持**只读可运行**状态；重启时从"接 v4 IR + 落实真实对接方"
    两件事起，不需推倒重来。
  · 下述"快速使用"是模块自带的自洽示例，**不代表当前推荐路径**。

定位：
  LLM 是"第四种内核"，与 utils/gp/v51、utils/mcts/v2 平级。通过
  SeedSpecFile 单向接力，零代码耦合。LLM 只负责"想"（生成 DSL 表达式），
  评估复用 factor/v6 硬件（v3 后端；llm 绑 ast v3），记忆复用契约6 ExpressionArchive。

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
