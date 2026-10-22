"""
signals/v5 — 择时信号模块 (直接适配 utils.ast.v3)

[v5] 2026-07-10 新建；2026-10-07 波一把 AST 后端由 v2 切到 v3，移除 v4 兼容重导出壳。
仍保留 register_function / register_variable 等常用注册接口，方便迁移。
"""
from .expression import Expression, stateful_signal
from .engine import SigEngine
from .registry import register_function, register_variable, unregister_function, unregister_variable

__all__ = [
    'Expression',
    'stateful_signal',
    'SigEngine',
    'register_function', 'register_variable',
    'unregister_function', 'unregister_variable',
]
