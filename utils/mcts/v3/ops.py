# -*- coding: utf-8 -*-
"""
utils/mcts/v3/ops.py — IR 位点辅助（动作共用的薄封装）
=============================================================================
[新增] 2026-10-08 mcts v3。纪律照 gp/v53 ops.py：**只做构造/位点筛选，
不含策略** —— 位点怎么选（rng/权重）是动作组件的事，本模块只回答
"哪里有什么"。

全部经 `utils.ast.v4` 顶层契约面取名（sites / param_sites / get / walk）。
唯一例外：`Hole` 与 `COMMUTATIVE_OPS` 从 `utils.ast.v4.ir` 子模块直取 ——
两者都不在 CONTRACT_CALLS/CONTRACT_DECLS 名单上，而 v4 顶层 docstring
明示"被移出 __all__ 的名字未删除，仍在各子模块可直接 import（如
from utils.ast.v4.ir import Hole）"，此为 sanctioned 路径：
  · `Hole`          —— Hole-ready 骨架需要 isinstance 判定（含洞树分派）；
  · `COMMUTATIVE_OPS` —— 结构同构键的交换律排序（SubtreeHasher 语义 IR 化）。

位点口径统一"宏整块不透明"（与 v4 sites/param_sites 同视野，v3 家族铁律 T2）。
"""
from __future__ import annotations

from typing import Callable, List, Optional, Tuple

from utils.ast.v4 import (
    Node, Var, Const, Call, ScopeFacts,
    sites, param_sites, get, walk, depth,
)

__all__ = [
    'Path', 'is_numeric_const', 'data_args_of',
    'numeric_const_sites', 'var_sites', 'value_sites', 'call_sites',
    'hole_sites', 'contains_hole', 'structural_key',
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
    from utils.ast.v4.ir import Hole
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
    from utils.ast.v4.ir import Hole
    for node in walk(tree):
        if isinstance(node, Hole):
            return True
    return False


# ============================================================
# 结构同构键（SubtreeHasher 语义 IR 化 —— 三键分工的"结构键"）
# ============================================================
# 语义边界（对齐 utils/ast/signature.py:17-29 的明文声明）：
#   精确语义键（canonical_key，保留变量名）负责 缓存/查重/谱系签名；
#   结构同构键（本函数，变量匿名 + 常数舍 4 位）负责 最优池去重/相似度
#   折扣/频繁子树回避 —— "同结构不同变量"在此合并。
#   两者语义正交、不可互相替代（Y5"MCTS 三键并一"经评估改判为
#   "三键分工显式化"，登记见包 __init__.py 头注释）。

def structural_key(tree: Node,
                   _var_map: Optional[dict] = None) -> str:
    """结构同构键（v4 IR）：变量按首现顺序匿名（V0/V1…）+ 数值常数舍 4 位。

    与 v2 `SubtreeHasher.compute` 的差异：产物是**可读结构串**而非 sha256
    前 16 位（键空间由构造保证一致，可读性利于人工审查）；交换律算子
    （add/mul/eq/ne/and/or）子键排序（A+B ≡ B+A 同键）。
    `_var_map` 供子树复用同一张匿名表（频繁子树监控用），外部勿传。
    """
    from utils.ast.v4.ir import Hole, COMMUTATIVE_OPS
    own = _var_map is None
    if own:
        _var_map = {}

    def _key(node: Node) -> str:
        if isinstance(node, Var):
            name = node.name.upper()
            if name not in _var_map:
                _var_map[name] = f'V{len(_var_map)}'
            return _var_map[name]
        if isinstance(node, Const):
            v = node.value
            if isinstance(v, bool):
                return 'True' if v else 'False'
            if isinstance(v, (int, float)):
                if isinstance(v, float):
                    v = round(v, 4)
                return f'CONST_{v}'
            return f'CONST_{str(v)[:20]}'
        if isinstance(node, Call):
            ks = [_key(a) for a in node.args]
            if node.name in COMMUTATIVE_OPS:
                ks = sorted(ks)
            return f'{node.name}({",".join(ks)})'
        if isinstance(node, Hole):
            return f'Hole({node.hint})'
        return type(node).__name__

    return _key(tree)


def structural_subtree_keys(tree: Node, *, min_depth: int = 2,
                             max_depth: int = 4) -> List[str]:
    """真深度 ∈ [min_depth, max_depth] 的子树结构键列表（含重复出现）。

    v2 `SubtreeHasher.extract_all_subtrees` 的 IR 等价物：深度口径换
    v4 `depth`（叶=1），区间语义不变（中段子树，排除琐碎叶/整树）。
    频繁子树监控 / 相似度折扣共用。
    """
    out: List[str] = []

    def _rec(node: Node) -> None:
        d = depth(node)
        if d > max_depth:
            return
        if d >= min_depth:
            out.append(structural_key(node))
        if isinstance(node, Call):
            for a in node.args:
                _rec(a)

    _rec(tree)
    return out
