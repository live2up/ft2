"""
utils/search/ — 规范架构的公共契约实现（契约1-6）
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》实现。
[更新] 2026-08-17 契约5（多样性度量）落地；GP/MCTS 已接入契约1/2/3。
[更新] 2026-08-25 契约6（因子记录 + 因子存储）落地；统一因子发现的数据层。

本包只定义"边界格式 + 语义约定"，不定义消费策略。
本包 import 不触发任何引擎（orchestrator / diversity / archive 均用延迟 import 保证此点）。

模块一览:
  seed_spec.py      契约1: SeedSpec 种子接力格式 + 缓存指纹
  report.py         契约2: SearchReport 统一输出
  evaluator.py      契约3: 评估管道协议（tree → 面板 → 分数）
  llm_interface.py  契约4: LLMProvider 协议 + LLM 输出解析 + FeedbackSpec
  diversity.py      契约5: 多样性度量（Structural/Value/TreeEdit；2026-10-22 IR 化）
  archive.py        契约6: ExpressionRecord 表达式记录 + ExpressionArchive 归档协议
  orchestrator.py   编排层（非契约）: relay() 实现 GP↔MCTS 互喂种子，延迟 import 引擎

**ast 适配层**（2026-10-22 C 方案，v4 最小核的下沉件；不在本文件顶层 import）:
  scope.py          范围链（契约7 ScopeSpec 族）自 utils/ast/constraints.py 迁入，
                    **RegistrySources 注入式（无缺省锚）**——零 ast / 零引擎依赖
  scope_adapter.py  双生子合并（gp/v53 + mcts/v3 的 default_scope_spec / to_flat_pool）
                    + 版本锚工厂 v4_sources() / v3_sources()
  sampling.py       SampleSpace / slot_const 自 utils/ast/v4/space.py 迁入（D7 再翻转）
  keys.py           键族统一收拢：canonical_key / subtree_keys（自 v4/signature.py）
                    + structural_key / structural_subtree_keys（自 mcts/v3/ops.py）

  〔为什么不上本文件 `__all__`〕sampling / keys 顶层 import utils.ast.v4——
  上了会破坏"import utils.search 不触发引擎"的包纪律；消费端直取子模块
  （`from utils.search.sampling import SampleSpace`）。

接入约定:
  各内核（GP/MCTS/LLM/空间工程师）通过本包消费种子、产出报告、复用评估
  协议、注册因子记录；接入点由各内核自定，本包不规定"怎么做"。
  注意：本包 import 不触发任何引擎（orchestrator / diversity / archive 用延迟 import 保证此点）。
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
from .diversity import (
    DiversitySpec,
    StructuralDiversity,
    ValueDiversity,
    TreeEditDiversity,
)
from .archive import (
    ExpressionRecord,
    ExpressionArchive,
    InMemoryArchive,
)
# [新增] 2026-08-25 引擎插件协议（非契约，消费契约1/2）
from .engine_spec import SearchEngine, IndividualLike
# [新增] 2026-10-02 评估失败可观测性（契约7 P2-35 / gp 方案提案 E′）
from .failure_counter import FailureCounter, FAILURE_SENTINEL
# [新增] 2026-10-12 失败结构记忆（MemoryHub 方案 B 步骤 1）：统计口径不变，
#   失败按键归簇 + SQLite 持久化 + 影子/拦截读端；键函数注入制（消费侧组装），
#   零引擎依赖——GP v53 / MCTS v3 各自实例化，relay 经 as_relay_dict 交换。
from .failure_memory import (FailureCluster, FailureMemory,
                             MemoryFailureCounter, FailureStructureFilter,
                             default_parse_key)
# [新增] 2026-10-05 宏 → 搜索种子生成器（方案 U1.6 路线 C；纯 stdlib，红线安全）
from .seeds import MacroBinding, MacroSeedFactory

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
    # 契约5
    'DiversitySpec', 'StructuralDiversity', 'ValueDiversity', 'TreeEditDiversity',
    # 契约6
    'ExpressionRecord', 'ExpressionArchive', 'InMemoryArchive',
    # 引擎协议
    'SearchEngine', 'IndividualLike',
    # 评估失败可观测性（契约7）
    'FailureCounter', 'FAILURE_SENTINEL',
    # 失败结构记忆（MemoryHub 方案 B 步骤 1，2026-10-12）
    'FailureCluster', 'FailureMemory',
    'MemoryFailureCounter', 'FailureStructureFilter', 'default_parse_key',
    # 种子生成（U1.6；零引擎依赖，宏表注入式）
    'MacroBinding', 'MacroSeedFactory',
]
