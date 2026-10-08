# -*- coding: utf-8 -*-
"""
utils/mcts/v3/cache.py — 适应度缓存 + 协议（自 v2 原样搬）
=============================================================================
[新增] 2026-10-08 mcts v3：自 v2 cache.py 搬运，逻辑不变。

[断代登记] 缓存键 = v4 `canonical_key`（键形 `name(k1,k2)`；v2 为
  surgery._canonicalize_key 的 `(Add:k1|k2)`）⇒ **跨代缓存不互通**
  （v2 的落盘缓存喂给 v3 会全部 miss；同 seed 亦不与 v2 对拍）。
"""

from typing import Dict, Optional, Tuple, Protocol, runtime_checkable


# ============================================================
# FitnessCache Protocol — 缓存插件协议（替换场景：内存→SQLite→Redis）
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
    """签名 → (fitness, train, valid) 内存缓存"""

    def __init__(self):
        self._cache: Dict[str, Tuple] = {}

    def get(self, key: str) -> Optional[Tuple]:
        return self._cache.get(key)

    def put(self, key: str, value: Tuple):
        self._cache[key] = value

    def __contains__(self, key: str) -> bool:
        return key in self._cache

    def __len__(self) -> int:
        return len(self._cache)

    def clear(self):
        self._cache.clear()
