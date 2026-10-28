# -*- coding: utf-8 -*-
"""
utils/gp/v53/tree_gen.py — 随机造树 + 4 种变异算子（**ast v4 原生**）
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/tree_gen.py` 为蓝本重写。

与 v52b 的结构性差异（三条，全部源于 v4 表示层）：
  1. **树是 IR `Node`**，没有 `ast.Expression` 外壳 ⇒ 无 `ast.fix_missing_locations`
     （IR 无行号属性）、无 `copy.deepcopy`（IR frozen，纯函数手术返回新树）。
  2. **实参构造一律经 `TreeGenConfig.space`（v4 `SampleSpace`）单出口**
     —— v52b 是 `SearchSpace.sample_call`（v3）；口径与 rng 顺序见
     `utils/ast/v4/AI.md` §6/§13。
  3. **变异按路径定位**（`sites()` 返回 `Path`），不再需要"父指针映射"
     （v52b `tree_ops.parent_map` 已随本模块的路径化而退役）。

其余生成语义（形状层组权重、`prefer_variable` 偏向、探索通道、算子预算
`min(max_depth, cap)`）**与 v52b 保持一致**，便于两引擎同题对照时把差异归因于
"实现/表示"而非"生成策略"。
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional

# [调整] 2026-10-22 C 方案：slot_const 迁 search 适配层（采样语义）。
from utils.ast.v4 import (
    Node, Var, Const, Call, simplify,
    # [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名直取原名
    sites, replace, get,
    IF_NAME, make_var, make_const,
)
from utils.search.sampling import slot_const

from .config import (
    GP_VARIABLES, GP_CONSTANTS, TreeGenConfig,
)
from .ops import (
    op_call, is_predicate, site_nodes, value_call_sites, predicate_sites,
    NOT_OP, NEG_OP, AND_OP, OR_OP, CMP_ORDER_OPS, BINOP_ARITH,
)

__all__ = [
    '_random_tree', '_random_tree_explore',
    '_mutate_subtree', '_mutate_param', '_mutate_logic',
    '_mutate_insert_condition',
]

#: 变异位点抽签的重试次数（替换被护栏拒绝时换位点重试；全失败则放弃本次变异）
_MAX_SITE_TRIES = 3


# ============================================================
# 随机树生成
# ============================================================

def _random_variable(cfg: TreeGenConfig) -> Var:
    """叶子变量采样（变量闭集 = 物理硬边界：只在生效变量集内采样）。

    候选 = `var_weights` 的键 ∩ 生效变量集（`cfg.allowed_variables`）；
    为空则退化为生效变量集本身（集合非空由配置校验保证）。
    """
    rng = cfg.rng
    vw = cfg.var_weights or {}
    allowed = cfg.allowed_variables or set(vw) or set(GP_VARIABLES)
    candidates = [v for v in (list(vw) or sorted(allowed)) if v in allowed]
    if not candidates:
        candidates = sorted(allowed)
    if not candidates:
        raise ValueError("变量集为空（不变量：搜索空间不能为空）")
    weights = [float(vw.get(v, 1.0)) for v in candidates]
    return make_var(rng.choices(candidates, weights=weights, k=1)[0])


def _random_constant(cfg: TreeGenConfig) -> Const:
    return make_const(cfg.rng.choice(GP_CONSTANTS))


def _random_terminal(cfg: TreeGenConfig) -> Node:
    if cfg.rng.random() < 0.85:
        return _random_variable(cfg)
    return _random_constant(cfg)


def _random_call(cfg: TreeGenConfig, depth: int,
                 category: Optional[str] = None) -> Call:
    """函数调用生成（一级平铺采样 + `SampleSpace` 造实参）。

    [重构] 2026-10-08 波二：函数名与实参均交给 v4 `SampleSpace`：
      · 函数名：`sample_function(rng)`（权重 = 范围解析产物 `flat_pool`；
        构造期已作为默认权重注入空间，故此处无需再传）；
      · 实参：`sample_call(name, rng, subtree=...)` —— 数据位（`data_vars`
        固定变量不耗 rng；否则按位调 `subtree`）→ 标量槽（按 `Slot.kind`
        产出 int/float/enum 原值，再经 `slot_const` 造常量）。
      v52b 的 `_build_call_args` 三段式解读在 v4 下已结构性消失。
    """
    sp = cfg.space
    func_name = sp.sample_function(cfg.rng)
    args = sp.sample_call(
        func_name, cfg.rng,
        subtree=lambda: _grow_tree(cfg, depth - 1, prefer_variable=True))
    return Call(name=func_name, args=args)


def _random_compare(cfg: TreeGenConfig, left: Node) -> Call:
    rng = cfg.rng
    threshold = rng.choice([0, 0, 0, 1.0, 1.5, 2.0, -1.0])
    op = rng.choice(list(CMP_ORDER_OPS))
    return op_call(op, left, make_const(threshold))


def _mode_filtered_groups(gw: dict, mode: str) -> dict:
    """形状层模式过滤（口径与 v52b 逐条同）。

    形状层只管"函数节点 vs 形状节点"，**类间比例由范围声明决定**（两级正交）。
    """
    if not mode or mode == 'hybrid':
        return gw
    if mode == 'continuous':
        invalid = {'comparison', 'logic', 'ternary'}
    elif mode == 'predicate':
        invalid = {'func', 'binary_op', 'unary_op'}
    else:
        return gw
    return {k: v for k, v in gw.items() if k not in invalid}


def _grow_tree(cfg: TreeGenConfig, depth: int,
               prefer_variable: bool = False) -> Node:
    rng = cfg.rng
    if depth <= 1 or (prefer_variable and rng.random() < 0.7):
        return _random_terminal(cfg)

    gw = _mode_filtered_groups(cfg.group_weights, cfg.mode)
    groups = list(gw.keys())
    gweights = [gw[g] for g in groups]
    chosen = rng.choices(groups, weights=gweights, k=1)[0]

    if chosen == 'func':
        return _random_call(cfg, depth)
    if chosen == 'comparison':
        return _random_compare(cfg, _grow_tree(cfg, depth - 1,
                                               prefer_variable=True))
    if chosen == 'logic':
        left = _grow_tree(cfg, depth - 1)
        right = _grow_tree(cfg, depth - 1)
        op = AND_OP if rng.random() < 0.6 else OR_OP
        # [调整] 2026-10-08 波二：左子同算子时**平铺为 n 元**（IR 的 and/or 是 n 元，
        #   见 parse._lower）—— 否则会生成 `and(and(a,b),c)` 这类与 parse
        #   canonical 形态不同的嵌套二元树，`expr_str` 打印时被平铺、结构不再等价。
        if isinstance(left, Call) and left.name == op:
            return Call(name=op, args=left.args + (right,))
        return op_call(op, left, right)
    if chosen == 'binary_op':
        left = _grow_tree(cfg, depth - 1, prefer_variable=True)
        right = _grow_tree(cfg, depth - 1, prefer_variable=True)
        op = rng.choice(list(BINOP_ARITH))
        return op_call(op, left, right)
    if chosen == 'unary_op':
        operand = _grow_tree(cfg, depth - 1)
        if cfg.mode == 'continuous':
            op = NEG_OP
        elif cfg.mode == 'predicate':
            op = NOT_OP
        else:
            op = NEG_OP if rng.random() < 0.5 else NOT_OP
        # 双重否定即塌缩（与 v52b 的 `neg(neg(x)) → x` 守卫同语义）
        if isinstance(operand, Call) and operand.name == op:
            return operand.args[0]
        return op_call(op, operand)
    # ternary（ifelse）：IR 实参序 = (cond, body, orelse)，与 v52b make_ifexp 同
    cond = _grow_tree(cfg, depth - 1)
    a_val = _grow_tree(cfg, depth - 1, prefer_variable=True)
    b_val = _grow_tree(cfg, depth - 1, prefer_variable=True)
    return op_call(IF_NAME, cond, a_val, b_val)


def _random_tree(cfg: TreeGenConfig, max_depth: int = 6) -> Node:
    """随机造树（深度在 [2, max_depth] 内抽）→ 化简后的 IR 树。"""
    rng = cfg.rng
    depth = rng.randint(2, max(2, max_depth))
    return simplify(_grow_tree(cfg, depth))


def _unbiased_cfg(cfg: Optional[TreeGenConfig]) -> TreeGenConfig:
    """构造"用户范围内**等权**"的无偏置配置（探索通道 / 子树替换变异共用）。

    [设计] 与 v52b 同：函数集 = 解析产物展平、等权（打破用户权重偏置但**不越界**），
    变量闭集照传。差异只有"入口只剩 `scope`"（v53 无 legacy 字段）。
    [新增] 2026-10-08 波二：结果**缓存**在源 cfg 上（v52b 每次重建，`resolve_scope`
    在变异热路径上被反复调用）。缓存安全的前提是"除 rng 外全部静态"，故每次
    取用时**重新绑定 rng** —— 引擎 `run()` 会重绑 `cfg.rng`（新 `random.Random`），
    若沿用旧引用，重种后的探索通道会继续消耗上一轮的随机流（不可复现）。
    """
    cached = getattr(cfg, '_unbiased_cfg', None)
    if cached is None:
        from utils.search.scope import PrimitiveScope, ScopeSpec
        if cfg is None:
            cached = TreeGenConfig()
        else:
            funcs = cfg.resolved_scope.flatten_functions()
            # [修复] 2026-10-08 v9（P2-36 收口，gp升级方案 §5.3 修法一）：原读
            #   `resolved_scope.variables` —— 软偏置路径（只给 var_weights、不设
            #   var_allowlist）下为空 ⇒ 本配置回落**默认变量池**，探索/变异通道
            #   越界（实测 5/6，四代同构复制；tmp/probe_p236_v53_vs_v52b.py）。
            #   改读 `cfg.allowed_variables`（带 var_weights 兜底）＝与主通道
            #   **同一出口**，「生效变量集」唯一化。安全性实测：random.choices(k=1)
            #   恒消耗一次抽样 ⇒ 非软偏置配置（两出口恒等）逐位不变。
            var = cfg.allowed_variables
            spec = ScopeSpec(
                primitives_flat=PrimitiveScope({f: 1.0 for f in funcs}),
                variables=(PrimitiveScope({v: 1.0 for v in var}) if var else None))
            cached = TreeGenConfig(
                mode=cfg.mode,
                group_weights=dict(cfg.group_weights),
                scope=spec,
                rng=cfg.rng)
        cfg._unbiased_cfg = cached
    else:
        cached.rng = cfg.rng          # 跟随引擎重种（见 docstring）
    return cached


def _random_tree_explore(user_cfg: TreeGenConfig, max_depth: int = 6) -> Node:
    """ε-greedy 探索通道：在**用户声明范围内等权**生成树（打破权重偏置，不越界）。"""
    explore_cfg = _unbiased_cfg(user_cfg)
    rng = explore_cfg.rng
    depth = rng.randint(2, max(2, max_depth))
    return simplify(_grow_tree(explore_cfg, depth))


# ============================================================
# 变异算子（纯函数 · 路径寻址）
# ============================================================

def _mutate_subtree(cfg: TreeGenConfig, tree: Node,
                    max_depth: int = 4) -> Node:
    """子树替换变异：随机位点 → 用**无偏置**配置长一棵新子树换上去。

    为什么用无偏置配置（v52b 2026-07-20 的结论，沿用）：若沿用用户偏置权重，
    变异只在既有方向内微调 ⇒ 种群收敛后失去探索能力；无偏置让变异成为真正的
    多样性来源。
    """
    rng = cfg.rng
    paths = sites(tree)
    if not paths:
        return tree
    explore = _unbiased_cfg(cfg)
    # 目标位点可能是**标量参数位**：v4 `replace` 的护栏只收该类槽合法的 Const
    # （子树一律拒）⇒ 命中即返回 None，换位点重试，全失败则放弃本次变异。
    for _ in range(_MAX_SITE_TRIES):
        target = rng.choice(paths)
        replacement = _grow_tree(explore, rng.randint(1, max(1, max_depth)))
        out = replace(tree, target, replacement)
        if out is not None:
            return simplify(out)
    return tree


def _mutate_param(cfg: TreeGenConfig, tree: Node, max_depth: int = 4) -> Node:
    """参数变异：随机选一个常量位点 —— 落在标量槽则**按槽重采样**，
    否则做通用常数扰动（与 v52b 同分流）。

    [调整] 2026-10-08 波二：不再需要"父指针映射 + 三段偏移"（v52b 用
    `parent_map` 定位父 Call、再算 `arg_idx - spec.data_args`）。v4 的路径天然
    给出父位（`path[:-1]`）与实参下标（`path[-1]`）。
    """
    rng = cfg.rng
    facts = cfg.facts
    cands = site_nodes(tree, 'any', lambda n: isinstance(n, Const))
    if not cands:
        return tree
    path, node = rng.choice(cands)
    arg_idx = path[-1]

    # ① 标量槽：按声明重采样（类型 + 值域由 `Slot` 决定，构造即合法）
    parent = get(tree, path[:-1]) if path else None
    # [调整] 2026-10-28 双向契约（用户拍板 2 项）：原实现直取 `facts.functions`
    #   读 `spec.is_macro / .data_args / .slots` —— 违反 AGENTS.md §7「声明解读权
    #   归引擎」（同族债 mcts/v3 ops.data_args_of 已还）。改经 ScopeFacts 出口；
    #   语义等价：has() 容错判范围（`__op_*` 算子必不在册）、is_macro() 对范围外
    #   返回 False、data_args/slots 只在 has() 成立的分支调用，不会抛 ScopeError。
    if isinstance(parent, Call) and facts.has(parent.name) \
            and not facts.is_macro(parent.name):
        n_data = facts.data_args(parent.name)
        if arg_idx >= n_data:
            slot_idx = arg_idx - n_data
            slots = facts.slots(parent.name)
            if slot_idx < len(slots):
                value = cfg.space.resample_slot(parent.name, slot_idx, rng)
                out = replace(tree, path, slot_const(slots[slot_idx], value))
                if out is not None:
                    return out

    # ② 兜底：通用常数扰动（非参数位的裸常量，如 `x + 1` 的 1）
    v = node.value
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return tree                      # 枚举常量不参与盲目数值扰动
    if isinstance(v, int):
        delta = rng.choice([-5, -2, -1, 1, 2, 5])
        new_v = max(1, v + delta)
    elif abs(v) < 0.1:
        new_v = rng.choice([0.001, 0.01, 0.02, 0.05])
    else:
        new_v = round(v + rng.gauss(0, abs(v) * 0.1 + 0.01), 4)
    out = replace(tree, path, Const(value=new_v))
    return out if out is not None else tree


def _mutate_logic(cfg: TreeGenConfig, tree: Node, max_depth: int = 4) -> Node:
    """逻辑变异：`and` ↔ `or` 互换 / 去否定 / 给谓词包一层否定。

    [调整] 2026-10-08 波三：产物统一过 `simplify` —— `and ↔ or` 互换可能造出
    **同名嵌套**（`or(and(a,b), c)` → `and(and(a,b), c)`），而 IR 的 and/or 是
    n 元 ⇒ 打印后回收会平铺、与原树不同构（同一语义两个 `canonical_key`）。
    `simplify` 的同名展平规则（v4 侧波三新增）在此把产物拉回 canonical 形态。
    """
    rng = cfg.rng
    bools = site_nodes(tree, 'bool',
                       lambda n: isinstance(n, Call) and n.name in (AND_OP, OR_OP))
    nots = site_nodes(tree, 'any',
                      lambda n: isinstance(n, Call) and n.name == NOT_OP)

    out = None
    if bools and rng.random() < 0.5:
        path, node = rng.choice(bools)
        other = OR_OP if node.name == AND_OP else AND_OP
        out = replace(tree, path, Call(name=other, args=node.args))
    elif nots and rng.random() < 0.6:
        path, node = rng.choice(nots)
        out = replace(tree, path, node.args[0])
    else:
        preds = predicate_sites(tree)
        if preds:
            path, node = rng.choice(preds)
            out = replace(tree, path, op_call(NOT_OP, node))
    return simplify(out) if out is not None else tree


def _mutate_insert_condition(cfg: TreeGenConfig, tree: Node,
                             max_depth: int = 3) -> Node:
    """条件插入变异：值位包 `if-else`，或谓词位追加 `and`/`or` 条件。

    注：IR 不可变 ⇒ 直接**共享**原子树（v52b 需 `deepcopy(target)` 防就地污染，
    v4 结构性不需要）。
    """
    rng = cfg.rng
    if rng.random() < 0.5:
        cands = value_call_sites(tree)
        if cands:
            path, target = rng.choice(cands)
            condition = _grow_tree(cfg, max_depth)
            if not is_predicate(condition):
                condition = op_call(CMP_ORDER_OPS[0], condition,
                                    Const(value=0.0))
            out = replace(
                tree, path,
                op_call(IF_NAME, condition, target, Const(value=0.0)))
            return out if out is not None else tree
    else:
        cands = predicate_sites(tree)
        if cands:
            path, target = rng.choice(cands)
            extra = _grow_tree(cfg, max_depth)
            if not is_predicate(extra):
                extra = op_call(CMP_ORDER_OPS[0], extra, Const(value=0.0))
            op = AND_OP if rng.random() < 0.6 else OR_OP
            # [调整] 2026-10-08 波二：同算子时**追加为 n 元**而非再嵌一层 ——
            #   IR 的 and/or 是 n 元（`parse._lower` 对 `ast.BoolOp.values` 平铺），
            #   嵌套二元形态虽语义等价，但与 parse 的 canonical 形态不同 ⇒
            #   `expr_str` 打平时会改变结构、`canonical_key` 也会分叉（同一语义
            #   两个键 ⇒ 去重失效）。同算子追加即与 parse 同形。
            if isinstance(target, Call) and target.name == op:
                new_node = Call(name=op, args=target.args + (extra,))
            else:
                new_node = op_call(op, target, extra)
            out = replace(tree, path, new_node)
            return out if out is not None else tree
    return tree
