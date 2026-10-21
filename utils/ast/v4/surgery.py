# -*- coding: utf-8 -*-
"""
utils/ast/v4/surgery.py — IR 手术原语（纯函数 · 路径寻址 · 全公共名）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1（拍板 R6：v3 node_ops 搬用并补 swap/prune/mask）。

与 v3 node_ops 的三处结构性差异（IR 本性使然）:
  ① **纯函数**: IR frozen ⇒ replace/swap/prune/mask/simplify 全部返回**新树**，
    旧树永不改变（可安全共享/缓存；v3 的就地改写 + deepcopy 防污染整类消失）
  ② **路径寻址**: Path = Call.args 下标元组（root = ()）——interning 下
    结构相同子树共享身份，按 id 寻址有歧义；路径无歧义且是纯数据
    （可入档/可序列化，谱系库友好）
  ③ **无函数名位**: Call.name 是 str 字段，v3「Call.func 名称位不可换」
    护栏在 v4 结构性不需要

护栏（**2026-10-08 扩展**，原为"只接受数值 Const"）: 标量参数位只接受
**该槽声明合法**的 Const —— 数值槽收数值（按 int/float 与值域校验），
**枚举槽（bool/str）收 choices 成员**。`replace` 命中参数位且 new 不合法时
返回 None（v3 的 False 语义改为 None，见各函数 docstring）。

  为何扩展：原护栏（继承 v3 "数值 Const（bool 不算）"）使**枚举槽根本无法
  被写入** —— 造树侧 `SampleSpace` 能产出 `Const(True)`，`replace` 却一律拒绝
  ⇒ GP 的参数变异**永远改不动 `cs_normalize(x, True/False)` 这类枚举维度**，
  而 v3 自 2026-10-07 起已把 enum 做成一等槽类型（"让 GP 主动搜枚举维度"）。
  实测触发者：首个真实消费端 gp/v53 的 `_mutate_param`。
  收窄侧未变：非 Const（子树/变量）一律拒；值不合法（枚举外成员、int 槽给
  float、越硬域）同样拒。

Path 寻址约定: 根 = ()；Call 的第 i 个实参 = path + (i,)。
sites/param_sites 返回 Path 列表（确定性顺序: 左→右 DFS）。
"""
from __future__ import annotations

from typing import Callable, Iterator, List, Optional, Tuple

from .errors import DSLError
from .ir import Node, Var, Const, Call, Hole, BOOL_NAMES, walk, same

__all__ = [
    'Path', 'get', 'sites', 'param_sites', 'const_data_sites',
    'replace', 'swap', 'prune', 'mask', 'simplify',
]

Path = Tuple[int, ...]
Guard = Callable[[Call, int], bool]   # (parent_call, arg_index) -> True=禁止


def walk_opaque_macros(node: Node) -> Iterator[Node]:
    """遍历但**不进入宏调用实参内部**——宏按「整块」对待（铁律 T2 的遍历面）。

    [搬移] 2026-10-21：原在 `ir.py`，内部需查 `CALLABLES`（registry）⇒ `ir`
    反向依赖注册表（靠延迟导入掩盖）。本函数唯一消费方就是本模块
    （sites / param_sites），移入后 `ir` 恢复为纯表示层、零注册表依赖。

    与 v3 的差异说明: v3 的宏模板是注册表里的 AST，用户树上宏只是一个 Call，
    因此 v3 此函数实际是「跳过宏节点的子节点」。v4 IR 同构：宏体不在树中，
    这里同样只跳过宏 Call 的实参展开语义——宏的实参**仍作为整体节点被 yield**，
    但不再向下钻（v3 口径一致：param_sites 对宏只见其声明槽位）。
    """
    from .registry import CALLABLES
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

#: **幂等一元原语**：`f(f(x)) ≡ f(x)`（数值实测恒等，见 simplify docstring）。
#: [新增] 2026-10-08 v9。为何是常量而不是声明事实：`core` 目前没有"幂等"这个
#:   事实字段，为 3 个名字去动版本中立声明层（影响 v3 与全部 FuncSpec 构造路径）
#:   不划算；按"每个能力绑定一个真实消费方才启用"的判据，先落本模块常量。
#:   **新增幂等原语时必须同步此集**（否则冗余嵌套又开始产出两个 `canonical_key`）；
#:   若第二个消费方出现，再提升为 `core/declarations.py` 的声明事实。
_IDEMPOTENT_UNARY = frozenset({'cs_rank', 'abs', 'sign'})


# ============================================================
# 路径寻址原语
# ============================================================

def get(tree: Node, path: Path) -> Node:
    """取 path 处的子树（空路径 = 根本身）。"""
    node = tree
    for i in path:
        if not isinstance(node, Call) or not (0 <= i < len(node.args)):
            raise DSLError(f"无效路径 {path}: 位置 {i} 不存在")
        node = node.args[i]
    return node


def _rebuild(node: Node, path: Path, new: Node) -> Node:
    """纯函数替换: 返回 path 处换为 new 的新树（路径沿途重建，子树共享）。"""
    if not path:
        return new
    i = path[0]
    if not isinstance(node, Call) or not (0 <= i < len(node.args)):
        raise DSLError(f"无效路径 {path}: 位置 {i} 不存在")
    args = list(node.args)
    args[i] = _rebuild(args[i], path[1:], new)
    return Call(name=node.name, args=tuple(args))


def _parent_of(tree: Node, path: Path) -> Tuple[Optional[Call], int]:
    """path 的父 Call 与下标（根路径父为 None）。"""
    if not path:
        return None, -1
    parent = get(tree, path[:-1])
    if not isinstance(parent, Call):
        raise DSLError(f"无效路径 {path}: 父节点不是 Call")
    return parent, path[-1]


# ============================================================
# 位点收集（walk_opaque_macros：宏整块不透明，与 v3 同视野）
# ============================================================

def sites(tree: Node, mode: str = 'any') -> List[Path]:
    """可替换子树位的路径（mode: any/value/bool，与 v3 同档位语义）。

    IR 节点种类少，档位映射（口径对齐 v3）:
      any   = Call | Var | Const（v3: BinOp/Unary/BoolOp/Compare/IfExp/Call/Name/Constant）
      value = Call | Var | Const（v3 含 UnaryOp——IR 的 not/neg 都是 Call，同集）
      bool  = Call（v3: BoolOp/Compare/UnaryOp/Call——IR 全部归一为 Call）
    参数位**不排除**（可换但只收数值 Const，由 replace 护栏 enforcement）。
    """
    if mode == 'bool':
        kinds = (Call,)
    elif mode in ('any', 'value'):
        kinds = (Call, Var, Const)
    else:
        raise DSLError(f"未知 sites mode: {mode!r}（可选 any/value/bool）")
    out: List[Path] = []

    def _rec(node: Node, path: Path) -> None:
        if isinstance(node, kinds):
            out.append(path)
        if isinstance(node, Call) and node.args:
            from .registry import CALLABLES
            spec = CALLABLES.get(node.name)
            if spec is not None and spec.is_macro:
                return                       # 宏体不透明（T2）
            for i, a in enumerate(node.args):
                _rec(a, path + (i,))

    _rec(tree, ())
    return out


def param_sites(tree: Node, space=None) -> List[Tuple[Path, int]]:
    """标量参数位 (path, 槽序号 0-based)——按声明 data_args 判定（与 v3 同口径）。

    space: ScopeFacts（推荐，尊重其函数范围）；None = 读全局注册表。
    宏整块不透明: `ts_mean(beta(CLOSE,VOLUME,60),10)` 只暴露 beta.d 与
    ts_mean.d 两个位（beta 内部槽绑在一起动，与 v3 同语义）。
    """
    if space is not None:
        getter = space.functions.get
    else:
        from .registry import CALLABLES
        getter = CALLABLES.get
    out: List[Tuple[Path, int]] = []

    def _rec(node: Node, path: Path) -> None:
        if isinstance(node, Call):
            spec = getter(node.name)
            if spec is not None:
                for i, _ in enumerate(node.args):
                    if i >= spec.data_args:
                        out.append((path, i - spec.data_args))
            if spec is not None and spec.is_macro:
                return                       # 宏体不透明
            for i, a in enumerate(node.args):
                _rec(a, path + (i,))

    _rec(tree, ())
    return out


def const_data_sites(tree: Node) -> List[Path]:
    """已注册原语/宏的**数据位**上裸 `Const` 的路径列表（DFS 左→右确定性序）。

    [新增] 2026-10-10（MCTS v3 M3-02/03 修复的类型闸判定事实；首个消费方 =
    mcts/v3 expand 验证链）。不变量：**数据位（`args[:spec.data_args]`）不得
    是裸 `Const`** —— `Const` 编译为 size-1 数组、`_unwrap` 后成 0-D 标量，
    而注册内核一律要 1D 序列（实测 `persist(3, 5)` → ValueError），故这类树
    是求值必炸的废子。本谓词与既有 `replace` 参数位护栏互为镜像：
    一个管"参数位只收合法 Const"，一个管"数据位不收 Const"。

    口径：
      · 恒走全局注册表 `CALLABLES`（类型不变量是声明层事实，与搜索范围无关，
        故不设 space 形参；未注册函数/越界 arity 由 `ScopeFacts.violations`
        负责，不在此查）；
      · 算子（`__op_*` / `__op_ifelse`）是保留名、**不在注册表** ⇒ 天然豁免
        （`CLOSE * 2`、`x if c else 0` 走 numpy 广播，合法且常用）；
      · 宏的**表层**数据位受约束（`beta(3, CLOSE, 60)` 展开后内核同样必炸）；
        实参内部的嵌套 Call 照常下钻（IR 树里只有实参，宏体模板不在树中）；
      · 整树为裸 `Const`（无父 Call、无数据位归属）不算违例——那是退化
        表达式问题（截面区分度为零），不属本不变量。
    """
    from .registry import CALLABLES
    out: List[Path] = []

    def _rec(node: Node, path: Path) -> None:
        if isinstance(node, Call):
            spec = CALLABLES.get(node.name)
            if spec is not None:
                for i in range(min(spec.data_args, len(node.args))):
                    if isinstance(node.args[i], Const):
                        out.append(path + (i,))
            for i, a in enumerate(node.args):
                _rec(a, path + (i,))

    _rec(tree, ())
    return out


# ============================================================
# 手术（纯函数，返回新树）
# ============================================================

def _is_numeric_const(node: Node) -> bool:
    """数值常量判定（bool 不算）—— `simplify` 的单位元/自反规则用。"""
    return isinstance(node, Const) and isinstance(node.value, (int, float)) \
        and not isinstance(node.value, bool)


def _param_slot(tree: Node, path: Path):
    """path 落点若在某 Call 的标量槽位 → 返回 (parent_call, spec, slot)，
    否则 None（含根路径 / 数据位 / 非法路径）。"""
    if not path:
        return None
    from .registry import CALLABLES
    parent, idx = _parent_of(tree, path)
    if parent is None:
        return None
    spec = CALLABLES.get(parent.name)
    if spec is None or idx < spec.data_args:
        return None
    slot_idx = idx - spec.data_args
    if slot_idx >= len(spec.slots):
        return None
    return parent, spec, spec.slots[slot_idx]


def _is_param_position(tree: Node, path: Path) -> bool:
    """path 是否落在某 Call 的标量槽位（需注册表）。"""
    return _param_slot(tree, path) is not None


def _coerce_param_const(spec, slot, new: Node) -> Optional[Const]:
    """把候选 new 校准为该标量槽的合法常量。

    [新增] 2026-10-08：替换"只接受数值 Const"的旧护栏（见模块 docstring 的
    "为何扩展"）。合法 = Const **且**通过 `validate_slot`（类型 + 值域/枚举
    成员 + 归一化）。返回**归一化后的 Const**（如枚举槽的 `0/1` → `False/True`），
    非法返回 None。归一化保持树内常量的 canonical 形态（与 parse 期一致）。
    """
    if not isinstance(new, Const):
        return None
    from .registry import validate_slot
    try:
        # [调整] 2026-10-08 关键字书写序统一为 (slot=, value=)，对齐定义位置序
        norm = validate_slot(slot=slot, value=new.value,
                             func_name=spec.name, param_name=slot.name)
    except Exception:
        return None                       # 不合法 → 拒绝（明确，不静默改写）
    return Const(value=norm)


def replace(tree: Node, path: Path, new: Node, *,
            guard: Optional[Guard] = None) -> Optional[Node]:
    """把 path 处子树替换为 new，返回新树；被护栏拒绝返回 None。

    护栏（v4 口径）:
      ① 标量参数位只接受**该槽声明合法**的 Const（数值槽收数值、枚举槽收
         choices 成员）；非 Const 或不合法值 → 返回 None
      ② guard(parent_call, arg_index) 返回 True = 禁止（消费端自定义，
        如「深度已满的位不再加子树」）
    """
    hit = _param_slot(tree, path)
    if hit is not None:
        _, spec, slot = hit
        coerced = _coerce_param_const(spec, slot, new)
        if coerced is None:
            return None
        new = coerced
    if guard is not None and path:
        parent, idx = _parent_of(tree, path)
        if parent is not None and guard(parent, idx):
            return None
    return _rebuild(tree, path, new)


def swap(tree: Node, p1: Path, p2: Path) -> Node:
    """交换两棵子树（TreEvo 子树交换算子；纯函数）。"""
    n1, n2 = get(tree, p1), get(tree, p2)
    out = _rebuild(tree, p1, n2)
    out = _rebuild(out, p2, n1)
    return out


def prune(tree: Node, path: Path, terminal: Optional[Node] = None) -> Node:
    """剪枝: 把 path 子树替换为终端节点（默认 Var('CLOSE')）。

    terminal 为 None 时取 Var('CLOSE')（v4 的 GP 缺省嫁接终端与 v3 造树
    默认一致）；标量位剪枝请显式给**该槽合法**的 Const（2026-10-08 起枚举槽
    也接受其 choices 成员常量，见模块 docstring）。
    """
    if terminal is None:
        terminal = Var(name='CLOSE')
    hit = _param_slot(tree, path)
    if hit is not None:
        _, spec, slot = hit
        coerced = _coerce_param_const(spec, slot, terminal)
        if coerced is None:
            raise DSLError("参数位剪枝只接受该槽声明合法的 Const 终端")
        terminal = coerced
    return _rebuild(tree, path, terminal)


def mask(tree: Node, path: Path, hint: str = '') -> Node:
    """掩码: 把 path 子树替换为 Hole（部分表达式/掩码-再展开的一期接口）。

    参数位不可掩码（标量位只收数值 Const，Hole 会撕裂声明）。
    """
    if _is_param_position(tree, path):
        raise DSLError("参数位不可掩码（标量槽只收数值 Const）")
    return _rebuild(tree, path, Hole(hint=hint))


def simplify(tree: Node) -> Node:
    """结构恒等化（纯函数，返回新树；规则与 v3 node_ops.simplify 逐条同，**另加一条**）:

      双重否定/双负号 → 操作数（neg(neg(x)) → x；not(not(x)) → x 除外——
        v3 未化 not；保持同口径，not 不参与）
      单位元: x*1 / x/1 → x；x+0 / x-0 → x
      自反: x-x → 0
      布尔展平: and(a, and(b, c)) → and(a, b, c)（同名 and/or 嵌套展平）
      **幂等原语嵌套**: f(f(x)) → f(x)（f ∈ `_IDEMPOTENT_UNARY` = cs_rank / abs / sign）
      **负常量折叠**: neg(数值常量) → 负常量（[新增] 2026-10-09；与 parse 的带符号
        字面量折叠对齐 —— printer 把 neg(Const(x)) 打成 `-x`、回收即 Const(-x)）
    只做语义等价化简，不改数值语义（NaN/inf/±0 下亦等价）。

    [新增] 2026-10-08 v9（幂等嵌套）: 规则**准入判据 = 数值实测恒等**，不是照搬
    v3 `constraints.SemanticConstraint._REDUNDANT_NESTING`（后者是**搜索空间启发式**，
    剪的是"无意义"，不保证数学恒等）。实测（`eval_panel`，60×8 合成面板）：
      `cs_rank(cs_rank(x)) ≡ cs_rank(x)` ✅（三重嵌套亦塌缩到一层）
      `abs(abs(x)) ≡ abs(x)` ✅ ；`sign(sign(x)) ≡ sign(x)` ✅
      **`log(log(x)) ≠ log(x)` ❌ —— 故 log 被明确排除**（照搬会让 `simplify`
      静默改数值语义，撞 §7 红线 2）。
    为何要做：与布尔展平同源 —— 冗余嵌套是"同一语义两个 `canonical_key`"的
    制造者（去重失效 / 种子接力漂移）；且它属"改"而非"判"，放本模块正合
    该模块自己的约定"**先简化后验证**"（`constraints.py` 文件头）。

    [新增] 2026-10-08 波三（布尔展平）：**IR 的 and/or 是 n 元**（`parse._lower`
    对 `ast.BoolOp.values` 平铺），而造树/交叉可产出"同名嵌套"的二元形态
    `and(a, and(b,c))` —— 它打印成 `a and b and c`、再解析回来是**平铺**的
    n 元形态 ⇒ `same` 为 False，同一语义两个 `canonical_key`（去重失效 / 接力漂移），
    与负数字面量折叠（`parse._lower`）属同一类"打印-回收结构不一致"缺陷。
    展平在数学上无损：`compile` 对 and/or 用 `np.minimum`/`np.maximum` 归约，
    结合律与交换律成立、NaN 传播行为一致。
    """
    if isinstance(tree, Call) and tree.args:
        args = tuple(simplify(a) for a in tree.args)
        node: Node = Call(name=tree.name, args=args)
    else:
        node = tree
    if not isinstance(node, Call):
        return node
    name = node.name
    if name == '__op_neg' and isinstance(node.args[0], Call) \
            and node.args[0].name == '__op_neg':
        return node.args[0].args[0]
    if name == '__op_neg' and _is_numeric_const(node.args[0]):
        # [新增] 2026-10-09 一元负号作用于数值常量 → 折叠为负常量，与 `parse._lower`
        #   的"带符号字面量折叠"口径对齐。缺口背景: printer 把 `__op_neg(Const(0.05))`
        #   打印成 `-0.05`，而 `parse('-0.05')` 折叠为 `Const(-0.05)` ⇒ 原形态经
        #   "打印→回收"后 same=False（结构不闭合、canonical_key 漂移）。造树/变异会
        #   产出该形态（gp/v53 `_mutate_subtree` 采样一元算子命中 neg + 数值常量），
        #   故在 canonical 点收敛。数值逐位等价（含 ±0），不改语义。
        return Const(value=-node.args[0].value)
    if name in _IDEMPOTENT_UNARY and len(node.args) == 1 \
            and isinstance(node.args[0], Call) and node.args[0].name == name:
        return node.args[0]
    if name in ('__op_mul', '__op_div', '__op_add', '__op_sub') \
            and _is_numeric_const(node.args[1]):
        ident = 1 if name in ('__op_mul', '__op_div') else 0
        if node.args[1].value == ident:
            return node.args[0]
    if name == '__op_sub' and same(node.args[0], node.args[1]):
        return Const(value=0)
    if name in BOOL_NAMES:
        flat: list = []
        for a in node.args:
            if isinstance(a, Call) and a.name == name:
                flat.extend(a.args)
            else:
                flat.append(a)
        if len(flat) != len(node.args):
            return Call(name=name, args=tuple(flat))
    return node
