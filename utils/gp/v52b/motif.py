"""
utils/gp/v52b/motif.py — Motif 库 + 协议
=============================================================================
[新增] 2026-08-10 从 v5 engine._update_motif_library / _get_motif_seeds 提取。
[新增] 2026-08-25 提取 MotifStrategy Protocol，使 Motif 库可替换。
"""

# [修复] 2026-08-31 清理未用导入：hashlib/numpy 及 typing Dict/Set/Optional
# 均无任何消费方（全文仅 import 行命中），删除避免误导。Tuple 仍被
# _motif_pool 的类型标注使用，保留。
from typing import List, Tuple, Protocol, runtime_checkable
from collections import Counter
import ast as ast_module

from .config import Individual


# ============================================================
# [新增] 2026-08-25 MotifStrategy Protocol — Motif 库插件协议
# 替换场景：频率统计→IC加权→结构签名→外部预训练 motif
# ============================================================

@runtime_checkable
class MotifStrategy(Protocol):
    """Motif 库协议：跟踪高频子结构，产出复用种子。

    引擎在每代结束后调用 update()，在初始化时调用 get_seeds()。
    """

    def update(self, population: List[Individual], current_gen: int) -> None:
        """从种群中提取/更新 motif 库。"""
        ...

    def get_seeds(self, count: int, max_depth: int = 6) -> List[str]:
        """获取 top-k 高频子结构作为种子表达式。"""
        ...

    # [删除] 2026-10-07 Phase A / S1-5：协议曾声明 `size` 属性，但**引擎从不调用**
    #   （《gp升级方案.md》§4 P-4 实测；全库 grep 亦零消费）。
    #   迁移指引：`MotifLibrary.size` **实现保留**（公开只读访问器，删它会成为
    #   独立的破兼容项）；它只是不再属于**注入契约**，自定义 MotifStrategy
    #   无需实现它。


# ============================================================
# 默认实现
# ============================================================

class MotifLibrary:
    """高频子结构库：跟踪子树出现频率，发现有效 pattern 复用为种子。

    v52b 版（承自 v51）：独立类，可插拔（关闭 = motif_enabled=False）。
    """

    def __init__(self, min_fitness: float = 0.0,
                 max_depth_ratio: float = 0.5,
                 max_library_size: int = 200,
                 update_every: int = 3):
        self.min_fitness = min_fitness
        self.max_depth_ratio = max_depth_ratio
        self.max_library_size = max_library_size
        self.update_every = update_every

        self._subtree_counter: Counter = Counter()
        self._motif_pool: List[Tuple[str, int]] = []   # [(subtree_str, count), ...]
        # [修复] 2026-08-31 删除 _fitness_index 死代码：该"子树→平均fitness"
        # 索引从未被任何读取方消费（get_seeds 排序纯按频率），且其增量均值
        # 算法有误（(old_avg+new)/2 是有偏 EMA）。将来若做"质量加权 motif"
        # 再重新实现。
        self._max_depth: int = 6

    def update(self, population: List[Individual], current_gen: int):
        """每 update_every 代更新 motif 库"""
        if current_gen % self.update_every != 0:
            return

        # 收集有效个体的子树
        # [已知差异] 2026-08-31（v5→v51 迁移漂移，暂不改行为）：v5 从
        # "Top 30% 个体"提取 motif；v51 的门槛是 fitness >= min_fitness
        # （默认 0.0，远宽于 Top 30%）。如需对齐 v5，调用方把 min_fitness
        # 设为当代种群的 Top30% 分位值即可。
        for ind in population:
            if ind.fitness is None or ind.fitness < self.min_fitness:
                continue
            subtrees = self._extract_subtrees(ind.tree, max_depth=3)
            for st in subtrees:
                self._subtree_counter[st] += 1

        # 按频率排序，保留 top-k
        self._motif_pool = self._subtree_counter.most_common(self.max_library_size)

    def get_seeds(self, count: int, max_depth: int = 6) -> List[str]:
        """获取 top-k 高频子结构作为种子表达式"""
        seeds = []
        for st_str, freq in self._motif_pool[:count]:
            # 只有被多次出现的才保留
            if freq >= 2:
                seeds.append(st_str)
        return seeds[:count]

    def _extract_subtrees(self, ast_node, max_depth: int = 3,
                          current_depth: int = 0) -> List[str]:
        """递归提取 AST 子树（深度 ≥ 1 的非叶子节点）"""
        if ast_node is None or current_depth > max_depth:
            return []

        subtrees = []
        # 只有 operator 类型的节点才作为 motif（FuncDef / BinOp / UnaryOp / Compare）
        if isinstance(ast_node, ast_module.Call) and current_depth > 0:
            try:
                st_str = ast_module.unparse(ast_node)
                subtrees.append(st_str)
            except Exception:
                pass

        for child in ast_module.iter_child_nodes(ast_node):
            subtrees.extend(self._extract_subtrees(child, max_depth, current_depth + 1))

        return subtrees

    @property
    def size(self) -> int:
        return len(self._motif_pool)
