"""
utils/mcts/v2/constraints.py — 约束统一入口（转发到 utils/ast/constraints.py）
=============================================================================

[收敛] 2026-08-09 分级约束系统统一到 utils/ast/constraints.py（版本无关，
对齐 surgery.py 定位）。本文件作为 MCTS v2 的便捷 import 入口，转发全部
约束能力，避免调用方直接 import utils.ast.constraints 的深层路径。

[清理] 2026-08-25 删除旧类名兼容（CFGGrammar/SemanticValidator 别名）。
v2 未进入生产，不再保留 v1 时代的旧类名。

推荐用法:
  from utils.mcts.v2.constraints import ConstraintManager, ConstraintLevel, default_manager
  cm = default_manager(level=ConstraintLevel.SYNTAX, allowed_functions=func_set)
  engine = MCTSEngine(..., constraint_manager=cm)
"""

# 统一入口：全部约束能力来自 utils/ast/constraints.py（版本无关、零依赖）
from utils.ast.constraints import (
    ConstraintLevel,
    ConstraintManager,
    BaseConstraint,
    SyntaxConstraint,
    SemanticConstraint,
    TypeConstraint,
    FinancialSemanticConstraint,
    default_manager,
)

__all__ = [
    'ConstraintLevel', 'ConstraintManager', 'BaseConstraint',
    'SyntaxConstraint', 'SemanticConstraint', 'TypeConstraint',
    'FinancialSemanticConstraint', 'default_manager',
]
