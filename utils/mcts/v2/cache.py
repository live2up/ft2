"""
core/cache.py — 适应度缓存 + 协议
=============================================================================

[搬运] 2026-08-06 从 utils/mcts/v1/cache.py 搬运。
[新增] 2026-08-25 提取 FitnessCache Protocol，使缓存可替换。
"""

from typing import Dict, Optional, Tuple, Protocol, runtime_checkable


# ============================================================
# [新增] 2026-08-25 FitnessCache Protocol — 缓存插件协议
# 替换场景：内存→SQLite→Redis
# ============================================================

@runtime_checkable
class FitnessCache(Protocol):
    """适应度缓存协议：签名 → (fitness, train, valid) 元组。

    引擎在评估前查缓存，评估后写缓存。
    """

    def get(self, key: str) -> Optional[Tuple]:
        """查缓存。不存在返回 None。"""
        ...

    def put(self, key: str, value: Tuple) -> None:
        """写缓存。"""
        ...

    def __contains__(self, key: str) -> bool:
        """签名是否已缓存。"""
        ...

    def __len__(self) -> int:
        """缓存条目数。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class SimpleFitnessCache:
    """签名 → (fitness, depth, node_count) 内存缓存"""

    def __init__(self):
        self._cache: Dict[str, Tuple[float, int, int]] = {}

    def get(self, key: str) -> Optional[Tuple[float, int, int]]:
        return self._cache.get(key)

    def put(self, key: str, value: Tuple[float, int, int]):
        self._cache[key] = value

    def __contains__(self, key: str) -> bool:
        return key in self._cache

    def __len__(self) -> int:
        return len(self._cache)

    def clear(self):
        self._cache.clear()
