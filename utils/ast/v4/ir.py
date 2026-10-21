# -*- coding: utf-8 -*-
"""
utils/ast/v4/ir.py — 自有 frozen IR（astv4 的表示层核心）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1（拍板 D1=① / D2-b=① / D4=①）。

设计要点（对照 Python ast 的结构性差距，探针实测 §2.3）:
  · 全部 frozen dataclass —— 可哈希（构造期缓存 _hash，大树反复哈希不退化）、
    可共享（子树 interning 天然可做——_hash 使整树哈希 O(1)；显式 `intern`
    工具属二期预留，一期未实现）
  · 无 ctx / lineno / 辅助节点 —— 节点数约为 ast 的一半，遍历/签名更快
  · **无函数名字段以外的"名称位"** —— Call.name 是 str，手术/签名零分支
  · **关键字实参在 parse lowering 期归位为位置实参**（D2-b 推广到全体）——
    IR 只有一种调用形态，求值/手术/签名无需处理 keywords
  · `Hole` 类型按 D4=① **仅预留**（一期不启用）：parse 不产生、求值遇之即拒

算子归约（D2-b=①）: + - * / // % **、比较、and/or/not、三元全部 lowering 为
Call（名字见 OPERATORS 元数据），printer 打印时按优先级还原中缀。
求值语义逐位镜像 v3 compiler（compile.py 的算子表即按这里的名字键控）。

哈希缓存说明: frozen dataclass 默认 __hash__ 每次递归整树，构造期预计算后
每次调用 O(1)（对象 __dict__ 持有 _hash，pickle 随 __dict__ 走，安全）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

__all__ = [
    'Node', 'Var', 'Const', 'Call', 'Hole',
    'OpSpec', 'OPERATORS',
    'BINOP_NAMES', 'UNARY_NAMES', 'CMP_NAMES', 'BOOL_NAMES', 'IF_NAME',
    'COMMUTATIVE_OPS', 'PRECEDENCE', 'is_operator',
    'walk', 'walk_opaque_macros', 'children', 'depth', 'node_count', 'same',
    'py_scalar', 'static_numeric',
]

# ── 算子元数据（D2-b=① 归约后的 Call 名字空间）────────────────────
# [设计] 2026-10-06 算子内部名加 '__op_' 前缀：core 声明里存在同名原语
# 'neg'（DSL 可写 neg(x)），无前缀会撞名；'__op_' 首字符 '_' 不满足
# 注册的 _NAME_RE（^[a-z] 开头）⇒ 该名字空间**构造上**不可能与任何
# 原语/宏名冲突（含未来新增），注册闸（is_operator）双保险。
# [新增] 2026-10-21 C1：**单一算子声明表**（OpSpec）。
#   此前算子知识分散在多张手写表（ir 7 个常量 + printer 6 张，compile 另有 3 张
#   求值表待后置），靠人肉同步 —— 2026-10-08 波一一次修的 5 类投影缺陷
#   （裸名 vs '__op_' 前缀漂移 / and→or / not 投影 / ** 结合性 / 嵌套比较）
#   全是"同一知识多份副本"的症状。
#   现统一为：名字/元数/优先级/结合性/交换律/符号 **只在本表声明一处**；
#   BINOP_NAMES 等 5 个元组 + PRECEDENCE + COMMUTATIVE_OPS **全部派生**。
#   投影细节仍留在各自模块（ast 类在 printer/parse、求值函数在 compile）——
#   ir 不 import ast/numpy 是 D1 边界（"ast 节点不出 parse 模块"）。
#   ⚠️ 派生元组的**顺序是事实契约**：`gp/v53/ops.py` 按位置索引
#   （UNARY_NAMES[2] / CMP_NAMES[4] / BINOP_NAMES[:4]），插入顺序不得改动。
@dataclass(frozen=True)
class OpSpec:
    """单个归约算子的声明（键 = IR 内部名，见 OPERATORS）。"""
    symbol: str            # 文本投影符号（'and'/'not' 为关键字；三元为 ''）
    prec: int              # 优先级（数值小 = 结合松，需要括号）
    assoc: str             # 'left' | 'right' | 'prefix' | 'compare' | 'nary' | 'ternary'
    arity: int             # 元数（n 元布尔记 -1）
    commutative: bool = False


# 插入顺序 = 各分类元组的对外顺序（事实契约，勿改）
OPERATORS = {
    # ── 二元（左结合）──
    '__op_add': OpSpec('+', 9, 'left', 2, True),
    '__op_sub': OpSpec('-', 9, 'left', 2),
    '__op_mul': OpSpec('*', 10, 'left', 2, True),
    '__op_div': OpSpec('/', 10, 'left', 2),
    '__op_floordiv': OpSpec('//', 10, 'left', 2),
    '__op_mod': OpSpec('%', 10, 'left', 2),
    '__op_pow': OpSpec('**', 12, 'right', 2),
    # ── 前缀一元 ──
    '__op_neg': OpSpec('-', 11, 'prefix', 1),
    '__op_pos': OpSpec('+', 11, 'prefix', 1),
    '__op_not': OpSpec('not', 3, 'prefix', 1),
    '__op_invert': OpSpec('~', 11, 'prefix', 1),
    # ── 比较（两侧按 prec+1 发射，防链式）──
    '__op_eq': OpSpec('==', 4, 'compare', 2, True),
    '__op_ne': OpSpec('!=', 4, 'compare', 2, True),
    '__op_lt': OpSpec('<', 4, 'compare', 2),
    '__op_le': OpSpec('<=', 4, 'compare', 2),
    '__op_gt': OpSpec('>', 4, 'compare', 2),
    '__op_ge': OpSpec('>=', 4, 'compare', 2),
    # ── n 元布尔 / 三元 ──
    '__op_and': OpSpec('and', 2, 'nary', -1, True),
    '__op_or': OpSpec('or', 1, 'nary', -1, True),
    '__op_ifelse': OpSpec('', 0, 'ternary', 3),
}

# ── 派生（名字/顺序/内容与重构前逐字一致）────────────────────────
BINOP_NAMES = tuple(k for k, v in OPERATORS.items()
                    if v.assoc in ('left', 'right'))
UNARY_NAMES = tuple(k for k, v in OPERATORS.items() if v.assoc == 'prefix')
CMP_NAMES = tuple(k for k, v in OPERATORS.items() if v.assoc == 'compare')
BOOL_NAMES = tuple(k for k, v in OPERATORS.items() if v.assoc == 'nary')
IF_NAME = next(k for k, v in OPERATORS.items() if v.assoc == 'ternary')

_OPERATOR_NAMES = frozenset(OPERATORS)

# 交换律算子（签名排序用；口径同 v3 signature 的 _COMMUTATIVE_*）
COMMUTATIVE_OPS = frozenset(k for k, v in OPERATORS.items() if v.commutative)

# printer 优先级（对齐 Python 层级，数值小 = 结合松，需要括号）
PRECEDENCE = {k: v.prec for k, v in OPERATORS.items()}


def is_operator(name: str) -> bool:
    """该 Call 名是否为归约算子（原语注册不得占用这些名字）。"""
    return name in _OPERATOR_NAMES


# ============================================================
# IR 节点（frozen · 可哈希 · 可共享）
# ============================================================

class Node:
    """IR 节点基类（类型标记；所有操作按 isinstance 分发）。

    [记录] 2026-10-08 `tree` 命名契约（讨论定案）：IR 是角色、tree 是形态，
    v4 = **树形 IR**，两词不冲突。类型系统只有 Node 一种 ⇒ 由参数名承载约定：
    `tree` 形参 = **整树入口、path 以该参数为根**（surgery 全家 / evaluate /
    eval_panel / compile_expr）；`node` 形参 = 任意节点/子树、无 path 语义
    （ir.walk/depth/node_count、expr_str、canonical_key 等递归辅助）。
    frozen 子树共享只是**对象层面**复用——值层面从根往下严格无环仍是树，
    共享是"可安全共享的树"，不构成放弃 tree 命名的理由。
    """

    __slots__ = ()


@dataclass(frozen=True)
class Var(Node):
    """变量（CLOSE…）或安全常量名（pi/e/True/False/None）。

    名字按**书写形态**存储（宏模板里的形参是小写占位符，展开按精确名匹配）；
    大小写归一发生在求值查找与签名输出（与 v3 同口径）。
    """
    name: str

    def __post_init__(self):
        object.__setattr__(self, '_hash', hash(('Var', self.name)))

    def __hash__(self):
        return self._hash


def py_scalar(value):
    """numpy 标量 → Python 原生标量（IR 值域归一；不 import numpy）。

    [新增] 2026-10-21 A3：IR 的值域承诺 = **Python 标量**（int/float/bool/str）。
    混入 numpy 标量的后果不是"慢"，是**静默错**：
      · `np.bool_` 不是 `bool` 子类 ⇒ `_const_str` 落到 `repr(float(v))` ⇒ 打成
        `1.0`（`cs_normalize(CLOSE, np.bool_(True))` 变 `cs_normalize(CLOSE, 1.0)`）；
      · `np.str_` 虽是 `str` 子类，但 NumPy 2.x 的 `repr` 是 `np.str_('x')`
        ⇒ `expr_str` 产物不可被 DSL 回收；`canonical_key` 的 `float(v)` 亦会抛。
    duck-typing：任何带**可调用** `.item()` 的值都归一（Python 的 int/float/bool/str
    均无 `.item()`，天然跳过）。
    """
    item = getattr(value, 'item', None)
    return item() if callable(item) else value


@dataclass(frozen=True)
class Const(Node):
    """IR 常量字面量（int/float/bool/str；numpy 标量在构造期归一为 Python 标量）。

    eq 口径 = Python 数值相等（1 == 1.0 同键，与 v3 canonical_key 一致）。
    [注] bool 由 **enum 槽采样**产出（如 `cs_normalize` 的 `use_std`）；parse 期
    gate 只拒绝文本字面量 `True`/`False`，两者不矛盾。
    """
    value: object  # int | float | bool | str

    def __post_init__(self):
        # [修复] 2026-10-21 A3：值域归一（numpy 标量 → Python 标量），见 `py_scalar`
        v = py_scalar(self.value)
        if v is not self.value:
            object.__setattr__(self, 'value', v)
        object.__setattr__(self, '_hash', hash(('Const', self.value)))

    def __hash__(self):
        return self._hash


def static_numeric(node: Node) -> Optional[float]:
    """IR 口径静态数值（`Const` 数值；bool 不算——与 v3 `Constant` 口径一致）。

    [搬移] 2026-10-21：原 `parse._static_numeric_ir`，实际是**只依赖 IR 常量**的
    值域事实，却被 compile 私有导入（跨模块私有引用）。移到 ir 作为公开内部契约，
    依赖方向随之归位（compile → ir，而非 compile → parse）。
    """
    if isinstance(node, Const) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    return None


@dataclass(frozen=True)
class Call(Node):
    """原语/宏/算子调用（**仅位置实参**，关键字已在 lowering 期归位）。"""
    name: str
    args: Tuple[Node, ...] = ()

    def __post_init__(self):
        object.__setattr__(
            self, '_hash', hash(('Call', self.name, tuple(self.args))))

    def __hash__(self):
        return self._hash


@dataclass(frozen=True)
class Hole(Node):
    """部分表达式的开放位（D4=① 一期预留：parse 不产生、求值遇之即拒）。

    二期为 AlphaCFG/GFlowNet 类算法服务：`holes/leftmost_hole/expand`。
    """
    hint: str = ''

    def __post_init__(self):
        object.__setattr__(self, '_hash', hash(('Hole', self.hint)))

    def __hash__(self):
        return self._hash


# ============================================================
# 遍历 / 结构事实
# ============================================================

def children(node: Node) -> Tuple[Node, ...]:
    """直接子节点（Call 的实参按序；其余节点无子节点）。"""
    return node.args if isinstance(node, Call) else ()


def walk(node: Node) -> Iterator[Node]:
    """全树 DFS（左→右；顺序稳定，供遍历/计数类消费）。"""
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, Call) and cur.args:
            stack.extend(reversed(cur.args))


def walk_opaque_macros(node: Node) -> Iterator[Node]:
    """遍历但**不进入宏调用实参内部**——宏按「整块」对待（铁律 T2 的遍历面）。

    与 v3 的差异说明: v3 的宏模板是注册表里的 AST，用户树上宏只是一个 Call，
    因此 v3 此函数实际是「跳过宏节点的子节点」。v4 IR 同构：宏体不在树中，
    这里同样只跳过宏 Call 的实参展开语义——宏的实参**仍作为整体节点被 yield**，
    但不再向下钻（v3 口径一致：param_sites 对宏只见其声明槽位）。
    """
    from .registry import CALLABLES  # 延迟导入（registry 模块级依赖 ir）
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        if not isinstance(cur, Call) or not cur.args:
            continue
        spec = CALLABLES.get(cur.name)
        if spec is not None and spec.is_macro:
            continue                       # 宏体不透明（实参不展开钻进）
        stack.extend(reversed(cur.args))


def depth(node: Node) -> int:
    """真实深度（叶子=1；Call=1+max(args)）。层级与 v3 ast 树逐层同构
    （ast 的 op/ctx 辅助节点深度恒为 1，不影响 max），max_depth 闸口径不变。"""
    if not isinstance(node, Call) or not node.args:
        return 1
    return 1 + max(depth(c) for c in node.args)


def node_count(node: Node) -> int:
    """IR 节点总数（**口径 ≠ v3 ast.walk 计数**——无 op/ctx/Load 辅助节点，
    约为 ast 计数的一半）。复杂度闸在 parse 期跑在 ast 上（与 v3 同口径），
    本计数供 GP 预算/结构统计用。"""
    return sum(1 for _ in walk(node))


def same(a: Node, b: Node) -> bool:
    """结构判等（类型相同 + 字段相等；Const 走 Python 数值相等口径，
    与 v3 node_ops.same 一致：1 == 1.0 判等、大小写敏感）。"""
    return type(a) is type(b) and a == b
