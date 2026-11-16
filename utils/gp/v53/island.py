"""
utils/gp/v53/island.py — 岛屿模型管理器 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine._migrate 提取。
[新增] 2026-08-25 提取 IslandStrategy Protocol，使岛屿模型可替换。
num_islands=1 → 关闭岛屿模型，等价于单一种群。
[搬移] 2026-10-08 gpv53 波二：自 `gp/v52b` **原样搬入**。零改动理由：本模块
  只做"种群列表的分割 / 迁移"，`copy.deepcopy(ind)` 对 v4 frozen IR 同样成立
  （IR 节点冻结但可深拷贝；且迁移本就是跨岛独立副本的语义，共享反而危险）。
"""

from typing import List, Optional, Protocol, runtime_checkable
import copy as _copy
import numpy as np

from .config import Individual


# ============================================================
# [新增] 2026-08-25 IslandStrategy Protocol — 岛屿模型插件协议
# 替换场景：单岛→多岛→自适应迁移策略→拓扑岛屿
# ============================================================

@runtime_checkable
class IslandStrategy(Protocol):
    """岛屿模型协议：种群分割 + 周期性迁移。

    实现者自由选择迁移拓扑（环形/星形/全连接）和选择策略。
    """

    # [删除] 2026-10-07 Phase A / S1-5：协议曾声明 `enabled` 属性，但**引擎从不调用**
    #   （《gp升级方案.md》§4 P-4 实测）—— 属"协议声明了引擎不用的东西"，按
    #   AGENTS.md"一个语义一个名字"的口径硬删除，不留别名。
    #   迁移指引：`IslandManager.enabled` **实现保留**（本文件内部 3 处使用：
    #   split/migrate 的分支判定）；它只是不再属于**注入契约**，自定义
    #   IslandStrategy 无需实现它。
    def split(self, population: List[Individual]) -> List[List[Individual]]:
        """将种群分割到各岛屿。"""
        ...

    def migrate(self, current_gen: int,
                islands: List[List[Individual]]) -> List[List[Individual]]:
        """周期性迁移：各岛屿交换个体。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class IslandManager:
    """岛屿模型：多子种群并行进化 + 周期性迁移。

    每次 migrate 后，各岛屿交换最优个体。
    """

    def __init__(self, num_islands: int = 1,
                 migrate_every: int = 5,
                 migrate_count: int = 2,
                 rng: np.random.Generator = None):
        self.num_islands = num_islands
        self.migrate_every = migrate_every
        self.migrate_count = migrate_count
        self.rng = rng or np.random.default_rng()

        self._islands: List[List[Individual]] = []

    @property
    def enabled(self) -> bool:
        return self.num_islands > 1

    def split(self, population: List[Individual]) -> List[List[Individual]]:
        """将种群均匀分到各岛屿"""
        if not self.enabled:
            self._islands = [population.copy()]
            return self._islands

        pop_size = len(population)
        island_size = pop_size // self.num_islands
        shuffled = list(population)
        self.rng.shuffle(shuffled)

        self._islands = []
        for i in range(self.num_islands):
            start = i * island_size
            end = start + island_size if i < self.num_islands - 1 else pop_size
            self._islands.append(shuffled[start:end])

        return self._islands

    def migrate(self, current_gen: int, islands: List[List[Individual]]) -> List[List[Individual]]:
        """环形迁移：岛 i 的最优个体 → 岛 i+1"""
        if not self.enabled or current_gen % self.migrate_every != 0:
            return islands

        for i in range(self.num_islands):
            src_island = islands[i]
            dst_island = islands[(i + 1) % self.num_islands]

            # [修复] 2026-11-16 0 分是合法 fitness，仅 None 映射失败哨兵。
            # 选出源岛最优 k 个
            sorted_src = sorted(
                src_island,
                key=lambda x: (x.fitness if x.fitness is not None else -999.0),
                reverse=True)
            emigrants = [_copy.deepcopy(ind) for ind in sorted_src[:self.migrate_count]]

            # 替换目标岛最差的 k 个
            sorted_dst = sorted(
                dst_island,
                key=lambda x: (x.fitness if x.fitness is not None else -999.0),
                reverse=True)
            for k in range(len(emigrants)):
                if k < len(sorted_dst):
                    worst_idx = dst_island.index(sorted_dst[-(k + 1)])
                    dst_island[worst_idx] = emigrants[k]

        return islands

    def merge(self) -> List[Individual]:
        """合并所有岛屿为单一种群"""
        if not self.enabled:
            return self._islands[0] if self._islands else []
        result = []
        for island in self._islands:
            result.extend(island)
        return result
