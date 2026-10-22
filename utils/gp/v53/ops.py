# -*- coding: utf-8 -*-
"""
utils/gp/v53/ops.py — IR 算子构造器 + 位点筛选（v4 原生）
=============================================================================
[新增] 2026-10-08 gpv53 波二：取代 v52b 的 `tree_ops.py`。两处结构性差异：

  ① **算子构造器**：v52b 用 5 个"原生 ast 节点构建器"（`make_compare` /
     `make_boolop` / `make_unaryop` / `make_ifexp`），v4 的 IR 把**全部算子
     lowering 成 `Call(name='__op_*')`** ⇒ 这里收敛为**一个** `op_call()`，
     名字与元数取自 v4 契约面发布的算子词汇（`BINOP_NAMES` 等），
     **不复制第二份常量表**（避免 v4 新增算子时引擎静默失配）。
  ② **不再需要 `parent_map`**：v52b 的 `parent_map`（子节点 → 父节点，按**节点
     对象身份**做键，46 行）是为"就地改 + 按身份定位"服务的。v4 手术面是
     **路径寻址**（`Path = Call.args 下标元组`）⇒ 变异直接拿到位点路径，
     父位由路径天然给出（`path[:-1]`），整件退役。

[纪律] 本模块只做"节点构造 / 位点筛选"，**不含声明解读**（槽采样是
  `SampleSpace` 的事）、不含任何生成策略（那是 tree_gen 的事）。
"""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple

from utils.ast.v4 import (
    Node, Var, Const, Call,
    BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME, OPERATORS,
    # [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名直取原名
    get, sites, make_const, make_var,
)

__all__ = [
    'op_call', 'is_operator_call', 'is_predicate', 'op_arity',
    'site_nodes', 'value_call_sites', 'predicate_sites',
    'NOT_OP', 'NEG_OP', 'AND_OP', 'OR_OP', 'CMP_ORDER_OPS', 'BINOP_ARITH',
]

# ── 算子事实（取自 v4 契约面，不另立常量表）──
_ALL_OPS = frozenset(BINOP_NAMES + UNARY_NAMES + CMP_NAMES + BOOL_NAMES
                     + (IF_NAME,))
#: 谓词算子（布尔上下文）—— 等价 v52b 的 `isinstance(node, (BoolOp, Compare))`
#: 判据（`not` 在 v52b 也被排除在外，此处保持一致：`__op_not` 不在集合内）。
_PREDICATE_OPS = frozenset(BOOL_NAMES) | frozenset(CMP_NAMES)
#: 各算子的实参区间 `(n_min, n_max)`；`n_max=None` = **变长**。
#: [订正] 2026-10-08：`and` / `or` 在 IR 里是 **n 元**（与 Python `ast.BoolOp`
#:   `values` 列表一一对应：`a and b and c` → `__op_and(a, b, c)`，见
#:   `parse._lower` 与 `compile._build` 的 minimum/maximum 归约）——
#:   首版误记为"二元嵌套"，会拒绝合法的三元以上布尔调用。
#: [调整] 2026-10-22 C 方案：改读 v4 契约面 `OPERATORS`（OpSpec.arity）——
#:   原硬编码循环是双源点（v4 新增算子/改元数时本表需人肉同步，静默失配）。
#:   口径映射：`arity == -1`（n 元布尔）→ 变长 `(2, None)`。
_OP_ARITY = {
    name: ((2, None) if spec.arity == -1 else (spec.arity, spec.arity))
    for name, spec in OPERATORS.items()
}


# ── 常用算子的**具名引用**（一律指向 v4 契约面发布的元组，不写字面量副本）──
NOT_OP = UNARY_NAMES[2]                       # '__op_not'
NEG_OP = UNARY_NAMES[0]                       # '__op_neg'
AND_OP, OR_OP = BOOL_NAMES                    # ('__op_and', '__op_or')
BINOP_ARITH = BINOP_NAMES[:4]                 # add / sub / mul / div（造树侧常用四则）
#: 造树侧的比较算子抽签序（gt / lt / ge / le）—— **对齐 v52b** 的
#: `[ast.Gt, ast.Lt, ast.GtE, ast.LtE]` 顺序（断代只影响跨引擎比对，不影响本引擎可复现）。
CMP_ORDER_OPS = (CMP_NAMES[4], CMP_NAMES[2], CMP_NAMES[5], CMP_NAMES[3])


def is_operator_call(node: Node) -> bool:
    """该节点是否为**归约算子** Call（区别于注册原语/宏 Call）。"""
    return isinstance(node, Call) and node.name in _ALL_OPS


def is_predicate(node: Node) -> bool:
    """该节点是否处于**布尔语义**（比较 / 逻辑）——子树交叉的同类匹配判据。"""
    return isinstance(node, Call) and node.name in _PREDICATE_OPS


def op_arity(name: str) -> Tuple[int, Optional[int]]:
    """算子实参区间 `(n_min, n_max)`（`n_max=None` = 变长）；非算子报错不静默。"""
    if name not in _OP_ARITY:
        raise ValueError(
            f"'{name}' 不是 IR 归约算子（合法算子见 utils.ast.v4 的 "
            f"BINOP_NAMES / UNARY_NAMES / CMP_NAMES / BOOL_NAMES / IF_NAME）")
    return _OP_ARITY[name]


def op_call(name: str, *args: Node) -> Call:
    """构造算子 `Call`（arity 按算子类别校验 —— 造树侧构造即合法）。

    为什么必须校验：v4 的 `Call` 是纯数据构造器（不校验 arity），而
    `make_call` 只接受**注册原语**（算子名是保留名，注册被拒）⇒ 算子树的
    形状正确性必须由本出口把关，否则会造出 `__op_add(a)` 这类非法树，
    一路静默到求值期才炸（撞红线 2）。
    """
    n_min, n_max = op_arity(name)
    if len(args) < n_min or (n_max is not None and len(args) > n_max):
        rng_txt = f"{n_min}" if n_max == n_min else (
            f"≥{n_min}" if n_max is None else f"[{n_min},{n_max}]")
        raise ValueError(
            f"算子 '{name}' 需要 {rng_txt} 个实参，收到 {len(args)}")
    return Call(name=name, args=tuple(args))


def site_nodes(tree: Node, mode: str = 'any',
               pred: Optional[Callable[[Node], bool]] = None
               ) -> List[Tuple[tuple, Node]]:
    """位点 `(path, node)` 列表（macro 体天然不透明 —— 由 v4 `sites` 保证）。

    [设计] v4 手术面只给**路径**；消费端要按位点节点的类型/算子名分流时，
    用 `get(tree, path)` 取回节点再筛。本函数把这套"取 + 筛"收成一个出口。
    """
    out: List[Tuple[tuple, Node]] = []
    for path in sites(tree, mode):
        node = get(tree, path)
        if pred is None or pred(node):
            out.append((path, node))
    return out


def value_call_sites(tree: Node) -> List[Tuple[tuple, Node]]:
    """值语义的**函数调用**位点（`__op_ifelse` 包装用；排除叶与裸常量）。

    口径对齐 v52b `_mutate_insert_condition` 的 `isinstance(n, (BinOp, Call))`：
    IR 下 BinOp 已归约为算子 Call，故等价于"所有 Call"。
    """
    return site_nodes(tree, 'value', lambda n: isinstance(n, Call))


def predicate_sites(tree: Node) -> List[Tuple[tuple, Node]]:
    """谓词位点（比较 / 逻辑；`and/or` 追加条件用）。"""
    return site_nodes(tree, 'bool', is_predicate)
