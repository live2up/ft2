"""
signals/v5/registry.py — 便捷重导出

直接从 utils.ast.v3 重导出，方便 signals/v5 用户一站式导入。
新代码推荐直接使用:

    from utils.ast.v3 import register_function, register_variable

[调整] 2026-10-07 波一迁移：重导出来源 utils.ast.v2 → v3。
  `VALID_VAR_PREFIXES`（v2 常量）→ `valid_var_prefixes()`（v3 函数，
  实时快照，避免 v2 P3-N12 的值导入过期问题）；全库无下游消费该名字。
  `SAFE_CONSTANTS` 不再重导出：它是 U2 迁移表中的「v2 独有」名，不在 v3
  顶层契约面；全库 grep 零下游消费（原仅为本 shim 的便利重导出）。
"""
from utils.ast.v3 import *  # noqa: F401,F403
from utils.ast.v3 import FUNC_REGISTRY, is_valid_variable, valid_var_prefixes  # noqa: F401
from utils.ast.v3 import register_function, register_variable, unregister_function, unregister_variable  # noqa: F401
