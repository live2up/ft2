"""
utils/search/diversity.py — 契约 5：多样性度量（DiversitySpec）
=============================================================================
[新增] 2026-08-17 契约 5 落地。提供三种跨内核通用的多样性度量：

  - StructuralDiversity：子树哈希 Jaccard 距离（AlphaCFG 结构相似度）
  - ValueDiversity：1 - |pearson|（AlphaSAGE R_NOV 新颖性）
  - TreeEditDiversity：AST 树编辑距离（AlphaPROBE 三维多样性）

设计原则（对齐契约 5）：
  - 只定「度量」形状 distance(a, b) → float（0=完全相同，越大越不同），
    用法（折扣/惩罚/硬过滤/新颖性奖励）由各引擎自定。
  - StructuralDiversity 延迟 import utils/ast 的 SubtreeHasher，保证
    「import utils.search 不触发任何引擎」，且行为与 MCTS v2 现有折扣 100% 一致。

归属说明（2026-08-25 已下沉）：
  - SubtreeHasher 是纯 AST 工具，已下沉到 utils/ast/signature.py（方案 B），
    契约层（utils/search）与算法层（utils/mcts/v2）同向依赖它，反向依赖已消除。
"""

from typing import Protocol, runtime_checkable
import ast
import numpy as np


@runtime_checkable
class DiversitySpec(Protocol):
    """契约 5 协议：distance(a, b) → float，0=完全相同，越大越不同。"""
    def distance(self, a, b) -> float: ...


class StructuralDiversity:
    """结构签名同构度量：子树哈希集合的 Jaccard 距离（AlphaCFG / AlphaAgent FSA）

    distance   = 1 - |hash_a ∩ hash_b| / |hash_a ∪ hash_b|
    similarity =     |hash_a ∩ hash_b| / |hash_a ∪ hash_b|

    输入 a, b 是 ast.Expression 或 ast.AST 子树。
    子树哈希复用 utils/ast/signature.py 的 SubtreeHasher（变量规范化 + 常量舍入），
    行为与 MCTS v2 的 _compute_similarity_discount 完全一致。
    """

    def _hashes(self, tree) -> set:
        # [下沉] 2026-08-25 SubtreeHasher 下沉到 utils/ast/signature.py，
        # 契约层不再反向依赖算法层（utils/mcts/v2）。
        from utils.ast.signature import SubtreeHasher
        hasher = SubtreeHasher()
        return set(hasher.extract_all_subtrees(tree))

    def similarity(self, a, b) -> float:
        """Jaccard 相似度（0~1，1=结构完全相同）。任一无子树 → 0（不相似）。"""
        ha, hb = self._hashes(a), self._hashes(b)
        if not ha or not hb:
            return 0.0
        return len(ha & hb) / len(ha | hb)

    def distance(self, a, b) -> float:
        """Jaccard 距离（0=相同，1=无公共子树）。"""
        return 1.0 - self.similarity(a, b)


class ValueDiversity:
    """值相关性度量：1 - |pearson(a, b)|（AlphaSAGE R_NOV 新颖性）

    度量两个因子值面板是否表达同一信息。
    distance = 0 表示完全共线（无新颖性），1 表示完全正交（新颖）。
    输入 a, b 是 (T,) 或 (T,N) 的因子值 ndarray（NaN 自动剔除）。
    """

    def distance(self, a, b) -> float:
        fa = np.asarray(a, dtype=float).ravel()
        fb = np.asarray(b, dtype=float).ravel()
        mask = np.isfinite(fa) & np.isfinite(fb)
        if mask.sum() < 5:
            return 1.0  # 有效样本不足，视为不同（不误伤）
        fa, fb = fa[mask], fb[mask]
        if np.std(fa) < 1e-12 or np.std(fb) < 1e-12:
            return 1.0  # 常数序列无法算相关，视为不同
        r = np.corrcoef(fa, fb)[0, 1]
        if not np.isfinite(r):
            return 1.0
        return float(1.0 - abs(r))


class TreeEditDiversity:
    """AST 树编辑距离（AlphaPROBE 三维多样性之一，初版简化）

    用节点标签的递归编辑距离（插入/删除/替换）度量两棵树差异。
    子节点按顺序对齐（不处理重排）——对 GP 因子（子节点顺序通常有意义）足够。
    输入 a, b 是 ast.Expression 或 ast.AST。

    注：这是「未实现 → 初版」的落地，语义为「编辑操作数」，
    数值随树规模增长（非归一化），适合做相对比较而非绝对阈值。
    """

    @staticmethod
    def _label(node) -> str:
        if isinstance(node, ast.Name):
            return f'var:{node.id}'
        if isinstance(node, ast.Constant):
            return f'const:{node.value}'
        if isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else '?'
            return f'call:{fn}'
        if isinstance(node, ast.BinOp):
            return f'binop:{type(node.op).__name__}'
        if isinstance(node, ast.UnaryOp):
            return f'unary:{type(node.op).__name__}'
        if isinstance(node, ast.Expression):
            return 'expr'
        return type(node).__name__

    def _edit(self, a, b) -> float:
        if a is None and b is None:
            return 0.0
        if a is None or b is None:
            return 1.0
        cost = 0.0 if self._label(a) == self._label(b) else 1.0
        ca = list(ast.iter_child_nodes(a))
        cb = list(ast.iter_child_nodes(b))
        n = max(len(ca), len(cb))
        for i in range(n):
            child_a = ca[i] if i < len(ca) else None
            child_b = cb[i] if i < len(cb) else None
            cost += self._edit(child_a, child_b)
        return cost

    def distance(self, a, b) -> float:
        return float(self._edit(a, b))
