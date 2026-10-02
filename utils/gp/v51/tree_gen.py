"""
utils/gp/v51/tree_gen.py — 随机树生成 + 变异算子
=============================================================================
[独立] 2026-08-13 从 v5/tree_gen.py 复制，gp/v51 不再依赖 v5。
相对导入 .config 指向 v51/config.py（内嵌了 TreeGenConfig 等符号）。
"""

import ast
import copy
import random
import logging
from typing import Dict, Optional

from utils.ast.v2 import ast_depth, walk_nodes
from utils.ast.v2 import make_var, make_const, make_compare, make_boolop, make_ifexp, make_unaryop
# [新增] 2026-10-02 参数布局改读契约面唯一口径（astv2升级.md §0.5 解读点 #4）
from utils.ast.v2 import spec_param_layout
from .config import (
    GP_VARIABLES, GP_CONSTANTS,
    TreeGenConfig, get_full_default_weights,
)
from utils.ast.surgery import (
    _collect_replaceable, _replace_subtree, _simplify_ast, _parent_map,
)

logger = logging.getLogger(__name__)


# ============================================================
# 随机树生成
# ============================================================

def _random_variable(cfg: TreeGenConfig) -> ast.Name:
    """叶子变量采样（契约7 §8.5 原则 V：变量闭集 = 物理硬边界）。

    [重构] 2026-09-14 候选 = var_weights 的键 ∩ **生效变量集**
      （生效变量集来自 TreeGenConfig 的范围解析：闭集声明时即 var_allowlist）。
      · 闭集声明 → 只在集合内采样（原实现"空交集时静默下沉到 var_weights 全量"
        与"显式声明最严格"矛盾）；
      · 未声明 → var_weights 的键（默认 6 个基础变量），权重取自 var_weights。
      注：自带变量的原语（atr/natr 等）由"原则 V 变量适配"在**范围层**剔除，
      其 data_vars 仍由 _build_call_args 直接注入（用户 2026-09-14 确认允许）。
    """
    rng = cfg.rng
    vw = cfg.var_weights or {}
    allowed = getattr(cfg, 'allowed_variables', None) or set(vw) or set(GP_VARIABLES)
    candidates = [v for v in (list(vw) or sorted(allowed)) if v in allowed]
    if not candidates:
        candidates = sorted(allowed)
    if not candidates:
        raise ValueError("变量集为空（契约7 不变量2：搜索空间不能为空）")
    weights = [float(vw.get(v, 1.0)) for v in candidates]
    return make_var(rng.choices(candidates, weights=weights, k=1)[0])


def _random_constant(cfg: TreeGenConfig) -> ast.Constant:
    return make_const(cfg.rng.choice(GP_CONSTANTS))


def _random_terminal(cfg: TreeGenConfig) -> ast.AST:
    if cfg.rng.random() < 0.85:
        return _random_variable(cfg)
    return _random_constant(cfg)


def _get_func_spec(func_name: str):
    """从 FUNC_REGISTRY 惰性查询 FunctionSpec。"""
    from utils.ast.v2 import FUNC_REGISTRY
    return FUNC_REGISTRY.get(func_name.lower())


def _random_call(cfg: TreeGenConfig, depth: int,
                 category: Optional[str] = None) -> ast.Call:
    """统一函数调用生成器（契约7 §8.7：一级平铺采样）。

    [重构] 2026-09-15 从"两级采样"改为"一级平铺采样"：
      · 所有函数在一个池里，每个函数的 raw_weight = 分类权重
        （不除以函数数量，不稀释）；
      · 组内显式概率：分类权重 × 显式权重比例；
      · 直接 rng.choices 从统一池抽样；
      · 池为空 → 报错（契约7 不变量2，绝不回退 FUNC_REGISTRY 全池）。

    [历史] 2026-07-08 合并 _random_data_call + _random_math_call；
      函数元数据 (data_args/data_vars/param_pool/param_ranges) 统一从 FUNC_REGISTRY 读。
    """
    rng = cfg.rng
    # [新增] 2026-09-15 一级平铺采样：直接从 flat_pool 抽
    pool = dict(cfg.flat_pool) if cfg.flat_pool else {}
    if not pool:
        raise ValueError("范围为空：无任何可用原语（契约7 不变量2）")

    func_names = list(pool.keys())
    func_weights = [pool[f] for f in func_names]
    func_name = rng.choices(func_names, weights=func_weights, k=1)[0]

    spec = _get_func_spec(func_name)
    args = _build_call_args(cfg, spec, depth)
    return ast.Call(
        func=ast.Name(id=func_name, ctx=ast.Load()),
        args=args, keywords=[],
    )


def _build_call_args(cfg: TreeGenConfig, spec, depth: int) -> list:
    """根据 FunctionSpec 构建函数参数列表。

    [重构] 2026-07-08 提取公共逻辑，供生成和变异复用。
    顺序: data_vars/子树 → param_pool → param_ranges
    """
    rng = cfg.rng
    args = []

    # 1. 数据参数: data_vars 优先 (固定变量), 否则按 data_args 生成子树
    #    [重构] 2026-10-02 计数改读契约面出口 spec_param_layout（解读点 #4）。
    #      原写 `range(spec.data_args)`：data_args 为 None 时崩、data_vars==[]
    #      时与 _mutate_param 算出的偏移不一致（潜在线径分歧，当前 90 个 spec
    #      无这两种形态，故本批零行为变更）。
    if spec and spec.data_vars:
        for v in spec.data_vars:
            args.append(make_var(v))
    elif spec:
        n_data, _n_pool, _n_rng = spec_param_layout(spec)
        for _ in range(n_data):
            args.append(_grow_tree(cfg, depth - 1, prefer_variable=True))
    else:
        args.append(_grow_tree(cfg, depth - 1, prefer_variable=True))

    # 2. 离散配置参数: 从 param_pool 抽选
    if spec and spec.param_pool:
        chosen = rng.choice(spec.param_pool)
        if isinstance(chosen, tuple):
            for p in chosen:
                args.append(make_const(p))
        else:
            args.append(make_const(chosen))

    # 3. 连续范围参数: 从 param_ranges 采样
    if spec and spec.param_ranges:
        for pr in spec.param_ranges:
            args.append(make_const(_sample_param_range(pr, rng)))

    return args


def _sample_param_range(pr, rng) -> float:
    """从 ParamRange 采样一个值。"""
    if pr.pool is not None:
        return rng.choice(pr.pool)
    if pr.dtype == 'int':
        lo = int(pr.min_val) if pr.min_val is not None else 1
        hi = int(pr.max_val) if pr.max_val is not None else 100
        return rng.randint(lo, hi)
    lo = pr.min_val if pr.min_val is not None else 0.0
    hi = pr.max_val if pr.max_val is not None else 1.0
    return rng.uniform(lo, hi)


def _random_compare(cfg: TreeGenConfig, left: ast.AST) -> ast.Compare:
    rng = cfg.rng
    threshold = rng.choice([0, 0, 0, 1.0, 1.5, 2.0, -1.0])
    op = rng.choice([ast.Gt, ast.Lt, ast.GtE, ast.LtE])
    return make_compare(left, op, make_const(threshold))


def _mode_filtered_groups(gw: dict, mode: str) -> dict:
    """形状层模式过滤。

    [重构] 2026-09-14：函数类节点由 5 个分类键（ts/cs/ta/feature/math_function）
      **合并为单键 'func'**——形状层只管"函数节点 vs 形状节点"，类间比例由范围
      声明（weights/category_weights）决定，两级正交（消除旧"双重控制"）。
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


def _grow_tree(cfg: TreeGenConfig, depth: int, prefer_variable: bool = False) -> ast.AST:
    rng = cfg.rng
    if depth <= 1 or (prefer_variable and rng.random() < 0.7):
        return _random_terminal(cfg)

    gw = _mode_filtered_groups(cfg.group_weights, cfg.mode)
    groups = list(gw.keys())
    gweights = [gw[g] for g in groups]
    chosen = rng.choices(groups, weights=gweights, k=1)[0]

    if chosen == 'func':
        # [重构] 2026-09-15 契约7：**一级平铺采样**。
        #   形状层命中 'func'（函数类节点）后，`_random_call` 直接从
        #   平铺池（所有函数按分类权重加权）抽样，不再两级分步。
        #   分类权重 → 每个函数的 raw_weight（不除以 n，不稀释）。
        return _random_call(cfg, depth)
    elif chosen == 'comparison':
        return _random_compare(cfg, _grow_tree(cfg, depth - 1, prefer_variable=True))
    elif chosen == 'logic':
        left = _grow_tree(cfg, depth - 1)
        right = _grow_tree(cfg, depth - 1)
        op = ast.And if rng.random() < 0.6 else ast.Or
        return make_boolop(op, left, right)
    elif chosen == 'binary_op':
        left = _grow_tree(cfg, depth - 1, prefer_variable=True)
        right = _grow_tree(cfg, depth - 1, prefer_variable=True)
        op = rng.choice([ast.Add(), ast.Sub(), ast.Mult(), ast.Div()])
        return ast.BinOp(left=left, op=op, right=right)
    elif chosen == 'unary_op':
        operand = _grow_tree(cfg, depth - 1)
        if cfg.mode == 'continuous':
            if isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.USub):
                return operand.operand
            return make_unaryop(ast.USub, operand)
        elif cfg.mode == 'predicate':
            if isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not):
                return operand.operand
            return make_unaryop(ast.Not, operand)
        else:
            if rng.random() < 0.5:
                if isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.USub):
                    return operand.operand
                return make_unaryop(ast.USub, operand)
            if isinstance(operand, ast.UnaryOp) and isinstance(operand.op, ast.Not):
                return operand.operand
            return make_unaryop(ast.Not, operand)
    else:
        cond = _grow_tree(cfg, depth - 1)
        a_val = _grow_tree(cfg, depth - 1, prefer_variable=True)
        b_val = _grow_tree(cfg, depth - 1, prefer_variable=True)
        return make_ifexp(cond, a_val, b_val)


def _random_tree(cfg: TreeGenConfig, max_depth: int = 6) -> ast.Expression:
    rng = cfg.rng
    depth = rng.randint(2, max(2, max_depth))
    body = _grow_tree(cfg, depth)
    tree = ast.Expression(body=body)
    ast.fix_missing_locations(tree)
    return _simplify_ast(tree)


def _unbiased_cfg(cfg: Optional[TreeGenConfig]) -> TreeGenConfig:
    """构造"用户范围内**等权**"的无偏置配置（探索通道 / 子树替换变异共用）。

    [重构] 2026-09-15：替代旧的两级采样——
      · 函数集 = 用户范围的**解析产物**展平（含变量适配 / 黑名单 / 组归一，契约7
        不变量"生成侧白名单 = 解析产物"）⇒ 探索通道不再有越界漏洞；
      · 等权化 = 每个函数权重 1.0（打破用户权重偏置，保留方向多样性）；
      · 变量闭集照传（解析链自动适配，无需手工二次过滤）。
      [入口] 2026-09-15 声明统一为 weights / scope 两入口，legacy 自动归一化。
    cfg 为 None → 引擎默认池（全可搜索分类等权）。
    """
    from utils.ast.constraints import PrimitiveScope, ScopeSpec
    if cfg is None:
        return TreeGenConfig()
    funcs = cfg.resolved_scope.flatten_functions()
    var = cfg.resolved_scope.variables
    spec = ScopeSpec(
        primitives_flat=PrimitiveScope({f: 1.0 for f in funcs}),
        variables=(PrimitiveScope({v: 1.0 for v in var}) if var else None))
    return TreeGenConfig(
        mode=cfg.mode,
        group_weights=dict(cfg.group_weights),
        scope=spec,
        rng=cfg.rng,
    )


def _random_tree_explore(user_cfg: TreeGenConfig, max_depth: int = 6) -> ast.Expression:
    """ε-greedy 探索通道: 在**用户声明范围内等权**生成树（打破权重偏置，不越界）。

    [历史] 原实现"无视用户权重，用默认全空间生成树"（v5 语义）：
      [修复] 2026-07-09 传递 var_allowlist / func_allowlist，避免探索通道生成白名单外变量；
      [修复] 2026-07-20 同步应用 _filter_funcs_by_var_scope，防止 data_vars 超限函数漏入。
    新实现下这些手工补丁不再需要——范围与变量边界统一由解析链保证（见 _unbiased_cfg）。
    """
    explore_cfg = _unbiased_cfg(user_cfg)
    rng = explore_cfg.rng
    depth = rng.randint(2, max(2, max_depth))
    body = _grow_tree(explore_cfg, depth)
    tree = ast.Expression(body=body)
    ast.fix_missing_locations(tree)
    return _simplify_ast(tree)


# ============================================================
# 变异算子
# ============================================================

def _mutate_subtree(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 4) -> ast.Expression:
    """子树替换变异

    [修改] 2026-07-20 替换子树用无偏置全空间生成，打破"变异强化主导方向"的正反馈。
    原用 cfg(用户偏置权重) → 变异只在已有方向内微调，种群收敛后失去探索能力。
    现用全量等权配置 + var_allowlist 过滤 → 变异成为真正的多样性来源。
    """
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)
    candidates = _collect_replaceable(new_tree)
    if not candidates:
        return new_tree
    target = rng.choice(candidates)
    # [重构] 2026-09-14：无偏置配置统一由 _unbiased_cfg 构造（用户范围内等权）。
    #   历史：原实现手工取"ts/math 两池 or 默认池"再 _filter_funcs_by_var_scope——
    #   两处实现（此处与探索通道）易漂移，且"用户权重池含池外函数"时语义不闭合。
    explore_cfg = _unbiased_cfg(cfg)
    replacement = _grow_tree(explore_cfg, rng.randint(1, max_depth))
    _replace_subtree(new_tree, target, replacement)
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def _mutate_param(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 4) -> ast.Expression:
    """参数变异: spec 感知，从 FunctionSpec 重新采样参数。

    [重构] 2026-07-08 合并 _mutate_constant + _mutate_window。
    读取 param_pool / param_ranges，在合法范围内重新采样:
    - 窗口参数 (int): 从 param_pool 重新采样，无 pool 则 ±delta
    - 范围参数 (float): 从 param_ranges 范围内重新采样
    - 通用常数: 高斯扰动
    """
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)

    # 收集所有 (常量节点, 所属 Call, 参数索引)
    parents = _parent_map(new_tree)
    candidates = []
    for node in walk_nodes(new_tree):
        # [修复] 2026-07-08 排除 bool (bool 是 int 子类, 不应参与参数变异)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            parent = parents.get(node)
            if isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name):
                arg_idx = parent.args.index(node)
                candidates.append((node, parent, arg_idx))
            else:
                candidates.append((node, None, -1))

    if not candidates:
        return new_tree

    target, call_node, arg_idx = rng.choice(candidates)

    # 尝试从 spec 读取参数约束
    if call_node is not None:
        spec = _get_func_spec(call_node.func.id)
        if spec:
            # [重构] 2026-10-02 参数布局改读契约面唯一口径 spec_param_layout
            #   （astv2升级.md §0.5 解读点 #4）。本函数原先自己算 n_data/n_pool
            #   两处，与 registry / constraints / mcts 各写一份 —— 逐条修会复发。
            n_data, n_pool, _n_rng = spec_param_layout(spec)
            pool_start = n_data
            pool_end = pool_start + n_pool
            constraint_start = pool_end

            # 窗口参数: 从 param_pool 重新采样
            if pool_start <= arg_idx < pool_end:
                if spec.param_pool:
                    chosen = rng.choice(spec.param_pool)
                    if isinstance(chosen, tuple):
                        target.value = chosen[arg_idx - pool_start]
                    else:
                        target.value = chosen
                    return new_tree

            # 范围参数: 从 param_ranges 重新采样
            if arg_idx >= constraint_start and spec.param_ranges:
                ci = arg_idx - constraint_start
                if 0 <= ci < len(spec.param_ranges):
                    target.value = _sample_param_range(spec.param_ranges[ci], rng)
                    return new_tree

    # fallback: 通用常数扰动
    v = target.value
    if isinstance(v, int) and not isinstance(v, bool):
        delta = rng.choice([-5, -2, -1, 1, 2, 5])
        target.value = max(1, v + delta)
    elif isinstance(v, float) and abs(v) < 0.1:
        target.value = rng.choice([0.001, 0.01, 0.02, 0.05])
    else:
        noise = rng.gauss(0, abs(v) * 0.1 + 0.01)
        target.value = round(v + noise, 4)
    return new_tree


def _mutate_logic(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 4) -> ast.Expression:
    """逻辑变异: and↔or, 添加/移除 not"""
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)
    nodes = walk_nodes(new_tree)
    bool_ops = [n for n in nodes if isinstance(n, ast.BoolOp)]
    not_ops = [n for n in nodes
               if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not)]

    if bool_ops and rng.random() < 0.5:
        target = rng.choice(bool_ops)
        target.op = ast.Or() if isinstance(target.op, ast.And) else ast.And()
    elif not_ops and rng.random() < 0.6:
        target = rng.choice(not_ops)
        _replace_subtree(new_tree, target, target.operand)
        ast.fix_missing_locations(new_tree)
    else:
        candidates = [n for n in _collect_replaceable(new_tree)
                      if isinstance(n, (ast.Compare, ast.BoolOp))]
        if candidates:
            target = rng.choice(candidates)
            not_node = make_unaryop(ast.Not, copy.deepcopy(target))
            _replace_subtree(new_tree, target, not_node)
            ast.fix_missing_locations(new_tree)

    return new_tree


def _mutate_insert_condition(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 3) -> ast.Expression:
    """条件插入变异: 用 if-else 或 and/or 包装子树"""
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)

    if rng.random() < 0.5:
        candidates = [n for n in _collect_replaceable(new_tree, mode='value')
                      if isinstance(n, (ast.BinOp, ast.Call))]
        if candidates:
            target = rng.choice(candidates)
            condition = _grow_tree(cfg, max_depth)
            if not isinstance(condition, (ast.Compare, ast.BoolOp)):
                condition = make_compare(condition, ast.Gt, make_const(0))
            ifelse = make_ifexp(condition, copy.deepcopy(target), make_const(0))
            _replace_subtree(new_tree, target, ifelse)
    else:
        candidates = [n for n in _collect_replaceable(new_tree, mode='bool')
                      if isinstance(n, (ast.Compare, ast.BoolOp))]
        if candidates:
            target = rng.choice(candidates)
            extra_cond = _grow_tree(cfg, max_depth)
            if not isinstance(extra_cond, (ast.Compare, ast.BoolOp)):
                extra_cond = make_compare(extra_cond, ast.Gt, make_const(0))
            op = ast.And if rng.random() < 0.6 else ast.Or
            combined = make_boolop(op, copy.deepcopy(target), extra_cond)
            _replace_subtree(new_tree, target, combined)

    ast.fix_missing_locations(new_tree)
    return new_tree
