"""
utils/search/diversity.py — 契约 5：多样性度量（DiversitySpec）
=============================================================================
[新增] 2026-08-17 契约 5 落地。提供三种跨内核通用的多样性度量：

  - StructuralDiversity：子树结构键集合的 Jaccard 距离（AlphaCFG 结构相似度）
  - ValueDiversity：1 - |pearson|（AlphaSAGE R_NOV 新颖性）
  - TreeEditDiversity：树编辑距离（AlphaPROBE 三维多样性）

设计原则（对齐契约 5）：
  - 只定「度量」形状 distance(a, b) → float（0=完全相同，越大越不同），
    用法（折扣/惩罚/硬过滤/新颖性奖励）由各引擎自定。

[IR 化] 2026-10-22 C 方案（mcts/v3 挂账①清偿）：
  - StructuralDiversity 的输入由 Python `ast` 树改为 **v4 IR Node**，子树键
    改用同包 `keys.structural_subtree_keys`（变量匿名 + 常数舍 4 位）——
    原实现绑 `utils.ast.signature.SubtreeHasher`（绑 Python ast；喂 IR 会
    静默算错，mcts/v3 因此在引擎内自建了 IRStructuralDiversity，两者
    语义同构：子树键 Jaccard）。
  - TreeEditDiversity 的输入同步改 v4 IR Node（节点标签改按 IR 类型分发）。
  - 包纪律保持：v4 / keys 的 import 均为**函数内延迟**（`import
    utils.search` 不触发 ast 装载，红线测试守护 seeds 同口径）。
  - 断代声明：两件的相似度数值口径随键形切换（进程内运行、不落盘，
    无迁移成本）；维护版（gp/v52·v52b）从未实例化这两件（死 import），
    不受断代影响。
"""

from typing import Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class DiversitySpec(Protocol):
    """契约 5 协议：distance(a, b) → float，0=完全相同，越大越不同。"""
    def distance(self, a, b) -> float: ...


class StructuralDiversity:
    """结构签名同构度量：子树结构键集合的 Jaccard 距离（AlphaCFG / AlphaAgent FSA）

    distance   = 1 - |keys_a ∩ keys_b| / |keys_a ∪ keys_b|
    similarity =     |keys_a ∩ keys_b| / |keys_a ∪ keys_b|

    输入 a, b 是 v4 IR `Node`（2026-10-22 起；原 Python ast 树形态已退役）。
    子树键复用 `search/keys.py` 的 structural_subtree_keys（与 mcts/v3
    引擎内的 IRStructuralDiversity 同源同口径）。
    """

    def _hashes(self, tree) -> set:
        # [延迟 import] 包纪律：utils/search 顶层 import 不触发 ast 装载
        from .keys import structural_subtree_keys
        return set(structural_subtree_keys(tree))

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
    """IR 树编辑距离（AlphaPROBE 三维多样性之一，初版简化）

    用节点标签的递归编辑距离（插入/删除/替换）度量两棵树差异。
    子节点按顺序对齐（不处理重排）——对 GP 因子（子节点顺序通常有意义）足够。
    输入 a, b 是 v4 IR `Node`（2026-10-22 起；原 Python ast 形态已退役）。

    注：这是「未实现 → 初版」的落地，语义为「编辑操作数」，
    数值随树规模增长（非归一化），适合做相对比较而非绝对阈值。
    """

    @staticmethod
    def _label(node) -> str:
        from utils.ast.v4 import Call, Const, Var, const_semantic_token
        # [调整] 2026-10-28 双向契约（用户拍板 3 项·整体下）：`Hole` 出契约面
        #   （零真实消费 ⇒ 降内部类型）；标签分支保留为预留，显式依赖内部实现。
        from utils.ast.v4.ir import Hole
        if isinstance(node, Var):
            return f'var:{node.name}'
        if isinstance(node, Const):
            # [重构] 2026-10-22 二期：常量标签走 `const_semantic_token` ——
            #   IR 判等的值必须同标签（True ≡ 1 ≡ 1.0、-0.0 ≡ 0.0），
            #   且 str 带引号避免与数值撞标签（原 `const:{value}` 会让
            #   Const('1') 与 Const(1) 都得到 'const:1'）。
            return f'const:{const_semantic_token(node.value)}'
        if isinstance(node, Call):
            return f'call:{node.name}'
        if isinstance(node, Hole):
            return f'hole:{node.hint}'
        return type(node).__name__

    def _edit(self, a, b) -> float:
        from utils.ast.v4 import Call
        if a is None and b is None:
            return 0.0
        if a is None or b is None:
            return 1.0
        cost = 0.0 if self._label(a) == self._label(b) else 1.0
        ca = list(a.args) if isinstance(a, Call) else []
        cb = list(b.args) if isinstance(b, Call) else []
        n = max(len(ca), len(cb))
        for i in range(n):
            child_a = ca[i] if i < len(ca) else None
            child_b = cb[i] if i < len(cb) else None
            cost += self._edit(child_a, child_b)
        return cost

    def distance(self, a, b) -> float:
        return float(self._edit(a, b))
