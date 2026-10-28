# -*- coding: utf-8 -*-
"""
utils/mcts/v3/ops.py — IR 位点辅助（动作共用的薄封装）
=============================================================================
[新增] 2026-10-08 mcts v3。纪律照 gp/v53 ops.py：**只做构造/位点筛选，
不含策略** —— 位点怎么选（rng/权重）是动作组件的事，本模块只回答
"哪里有什么"。

全部经 `utils.ast.v4` **顶层契约面**取名（sites / param_sites / get / walk）。
[调整] 2026-10-28 双向契约（用户拍板 3 项·整体下）：`Hole` 出 CONTRACT_DECLS
  （零真实消费 ⇒ 按 R-d 降内部类型），本模块改为
  `from utils.ast.v4.ir import Hole` 显式依赖内部实现。2026-10-21 的
  「Hole 上契约面」记录作废：当时把 Hole-ready 骨架误判为真实消费。
[迁出] 2026-10-22 C 方案：结构键族（structural_key 族，含 COMMUTATIVE_OPS
  消费）迁 `utils/search/keys.py`（键族统一收拢点）。

位点口径统一"宏整块不透明"（与 v4 sites/param_sites 同视野，v3 家族铁律 T2）。
"""
from __future__ import annotations

from typing import Callable, List, Tuple

from utils.ast.v4 import (
    Node, Var, Const, Call, ScopeFacts,
    sites, param_sites, get, walk,
)
# [调整] 2026-10-28 双向契约（用户拍板 3 项·整体下）：`Hole` 已出契约面
#   （复核：`surgery.mask()` 全库零调用，本模块 `contains_hole` 只是骨架防御性
#   isinstance，零真实消费 ⇒ 按 R-d 降为内部类型）。骨架本期保留不动，改为
#   **显式**依赖内部实现：骨架真正启用（产出含洞树）时，须连同 mask + 真实消费
#   方整体上契约面，否则此 import 随骨架一并删除。
from utils.ast.v4.ir import Hole

__all__ = [
    'Path', 'is_numeric_const', 'data_args_of',
    'numeric_const_sites', 'var_sites', 'value_sites', 'call_sites',
    'hole_sites', 'contains_hole',
]

Path = Tuple[int, ...]


def is_numeric_const(node: Node) -> bool:
    """数值常量判定（bool 不算——枚举槽的 bool 常量不参与参数变异）。"""
    return (isinstance(node, Const) and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool))


def data_args_of(facts: ScopeFacts, name: str) -> int:
    """数据实参数（2026-10-10 起 = `facts.data_args(name)` 的一行委托）。

    [调整] 原实现靠 `n_max − len(slots)` 反推（严格元数口径下的恒等式）——
    反推把注册表结构不变量复制进消费端；v4 `ScopeFacts.data_args` 直出后
    改为委托。保留本函数名是因为包内已有 4 处调用点（actions.py ×3 +
    numeric_const_sites ×1）。
    """
    return facts.data_args(name)


def numeric_const_sites(tree: Node, facts: ScopeFacts
                        ) -> List[Tuple[Path, object]]:
    """数值常量位点 → (path, slot|None)。

    slot = 所属原语的声明槽（Slot 对象，供值域采样/钳位）；
    None = 裸常数（比较阈值等，无声明即无边界——v2 同口径）。
    宏整块不透明：宏自身的声明槽可见，宏实参内部不钻。

    [路径口径] `param_sites` 返回 (call_path, slot_idx) —— 路径指向**父
    Call 本身**（v4 契约口径），常量实参的真实路径 = call_path + (data_args
    + slot_idx,)。此处换算；消费侧勿直接把 param_sites 的 path 当常量路径。
    """
    declared = {}
    for call_path, slot_idx in param_sites(tree, facts):
        call = get(tree, call_path)
        da = data_args_of(facts, call.name)
        declared[call_path + (da + slot_idx,)] = slot_idx
    out: List[Tuple[Path, object]] = []
    for p in sites(tree, 'any'):
        node = get(tree, p)
        if not is_numeric_const(node):
            continue
        slot = None
        if p in declared:
            parent = get(tree, p[:-1])          # 参数位 ⇒ 父必为已注册 Call
            slot = facts.slots(parent.name)[declared[p]]
        out.append((p, slot))
    return out


def var_sites(tree: Node, allowed_variables) -> List[Path]:
    """变量位点（限 allowed_variables 内的 Var；宏不透明）。"""
    out: List[Path] = []
    for p in sites(tree, 'any'):
        node = get(tree, p)
        if isinstance(node, Var) and node.name in allowed_variables:
            out.append(p)
    return out


def value_sites(tree: Node) -> List[Path]:
    """值位（Call|Var|Const；v2 wrap / add_condition 的候选面，宏不透明）。"""
    return list(sites(tree, 'value'))


def call_sites(tree: Node, mode: str = 'any') -> List[Tuple[Path, Call]]:
    """Call 位点 → (path, call)。含根；mode 透传 sites（any/value/bool）。"""
    out: List[Tuple[Path, Call]] = []
    for p in sites(tree, mode):
        node = get(tree, p)
        if isinstance(node, Call):
            out.append((p, node))
    return out


# ============================================================
# Hole-ready 骨架（部分表达式；见方案 §4.3 / §五.8）
# ============================================================

def hole_sites(tree: Node) -> List[Path]:
    """洞位点（mask 产物；洞扩路动作 / 部分表达式冒烟用）。

    [说明] v4 `sites()` 的档位语义不含 Hole（kinds = Call|Var|Const），
    故洞位须自走一遍路径——洞不能作为位点被替换是 sites 的口径，
    而 `replace(tree, path, …)` 按路径重建**不挑节点类型**，填洞合法。
    """
    out: List[Path] = []

    def _rec(node: Node, path: Path) -> None:
        if isinstance(node, Hole):
            out.append(path)
        elif isinstance(node, Call):
            for i, a in enumerate(node.args):
                _rec(a, path + (i,))

    _rec(tree, ())
    return out


def contains_hole(tree: Node) -> bool:
    """树是否含洞（评估分派用：默认跳过 / partial_scorer 打先验分）。"""
    for node in walk(tree):
        if isinstance(node, Hole):
            return True
    return False


# ============================================================
# 结构同构键（SubtreeHasher 语义 IR 化 —— 三键分工的"结构键"）
# ============================================================
# [迁出] 2026-10-22 C 方案：`structural_key` / `structural_subtree_keys`
#   已迁 **utils/search/keys.py**（键族统一收拢点，与 canonical_key 同家）；
#   实现原样、键形不变。包内消费方（tracking.py / monitor.py）改直取 keys.py。
#   语义边界（延续）：精确语义键（canonical_key，保留变量名）负责缓存/查重/
#   谱系签名；结构同构键负责最优池去重/相似度折扣/频繁子树回避。

