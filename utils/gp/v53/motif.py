# -*- coding: utf-8 -*-
"""
utils/gp/v53/motif.py — Motif 库 + 协议（ast v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/motif.py` 为蓝本重建。

改造点（**唯一**要改的地方就是"子树字符串化"）：
  v52b 用 stdlib `ast.unparse` + `ast.iter_child_nodes` 提子树；v53 改为
  **v4 `expr_str` + 自递归 `Call.args`**。为什么不能用 `to_tokens`：motif 池的
  产物最终作为**种子表达式串**被 `Individual.from_expr()` 重新 parse（见
  `population.fill_population`），故必须是可被 DSL 解析的中缀文本。

[口径登记] v52b 用 `ast.unparse`、v53 用 v4 `expr_str`，两者的括号/常量写法
  可能不同 ⇒ **已存 motif 库的键不通用**（与 AGENTS.md 记的 `canonical_key`
  键形变化同批结论）。Motif 是进程内实时构建的，不落盘，故无迁移成本。
"""

from typing import List, Protocol, Tuple, runtime_checkable
from collections import Counter

from utils.ast.v4 import Call, expr_str

from .config import Individual


# ============================================================
# MotifStrategy Protocol —— Motif 库插件协议
# 替换场景：频率统计→IC加权→结构签名→外部预训练 motif
# ============================================================

@runtime_checkable
class MotifStrategy(Protocol):
    """Motif 库协议：跟踪高频子结构，产出复用种子。"""

    def update(self, population: List[Individual], current_gen: int) -> None:
        """从种群中提取/更新 motif 库。"""
        ...

    def get_seeds(self, count: int, max_depth: int = 6) -> List[str]:
        """获取 top-k 高频子结构作为种子表达式。"""
        ...


# ============================================================
# 默认实现
# ============================================================

class MotifLibrary:
    """高频子结构库：统计子树出现频率，把有效 pattern 复用为种子。

    关闭方式：`EvolutionConfig(motif_enabled=False)`（引擎不构造本件）。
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
        self._motif_pool: List[Tuple[str, int]] = []
        self._max_depth: int = 6

    def update(self, population: List[Individual], current_gen: int):
        """每 `update_every` 代从有效个体提取子树、累加频次、刷新 top-k。"""
        if current_gen % self.update_every != 0:
            return
        for ind in population:
            if ind.fitness is None or ind.fitness < self.min_fitness:
                continue
            for st in self._extract_subtrees(ind.tree, max_depth=3):
                self._subtree_counter[st] += 1
        self._motif_pool = self._subtree_counter.most_common(
            self.max_library_size)

    def get_seeds(self, count: int, max_depth: int = 6) -> List[str]:
        """取 top-k 高频子结构（仅保留出现 ≥2 次的），作为种子表达式。"""
        seeds = [st for st, freq in self._motif_pool[:count] if freq >= 2]
        return seeds[:count]

    def _extract_subtrees(self, tree, max_depth: int = 3) -> List[str]:
        """递归提取子树的中缀文本（只收 `depth > 0` 的 **Call** 节点）。

        [调整] 2026-10-08 波二：v4 版自递归（v52b 用 stdlib `iter_child_nodes`），
        字符串化用 `expr_str`（可被 DSL 重新 parse）。`depth > 0` 排除根节点本身
        （与 v52b 同口径：motif 是"可复用的局部结构"而非完整表达式）。

        注：v4 IR 里**宏体不在树中**（模板存注册表），故递归天然不会钻进宏内部；
        `expr_str` 对宏 Call 打印其调用形态（如 `beta(CLOSE, VOLUME, 60)`），
        作为种子可解析 —— 与 v52b 的 `ast.unparse` 行为一致。
        """
        out: List[str] = []

        def _rec(node, cur: int) -> None:
            if cur > max_depth:
                return
            if isinstance(node, Call):
                if cur > 0:
                    s = expr_str(node)
                    if s and s != '<invalid>':
                        out.append(s)
                for a in node.args:
                    _rec(a, cur + 1)

        _rec(tree, 0)
        return out

    @property
    def size(self) -> int:
        return len(self._motif_pool)
