# [清空] 2026-07-16 移除 __path__ hack，不再自动重定向到 v2
# factor.v4 已归档（2026-08-25），不再需要引 utils.ast.v1
# factor.v5/v6 使用 utils.ast.v2

# [下沉] 2026-08-25 结构签名工具（SubtreeHasher/FrequentSubtreeMonitor）
# 从 utils/mcts/v2/dedup.py 下沉到 utils/ast/signature.py（方案 B），
# 契约层与算法层同向依赖，修复反向依赖。
from .signature import SubtreeHasher, FrequentSubtreeMonitor

__all__ = ['SubtreeHasher', 'FrequentSubtreeMonitor']