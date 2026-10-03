"""
core/actions.py — MCTS 搜索动作空间（7 种局部变换）+ 协议
=============================================================================

[搬运] 2026-08-06 从 utils/mcts/v1/actions.py 搬运，逻辑不变。
[收敛] 2026-08-07 手术函数改从 utils/ast.surgery 导入（原 ast_utils.py 已删除）。
[新增] 2026-08-25 提取 ActionSpace Protocol，使动作空间可替换。
"""

import ast
import copy
import random
from typing import Optional, List, Tuple, Protocol, runtime_checkable

from utils.ast.surgery import (
    _simplify_ast, _collect_replaceable, _replace_subtree,
    _walk_nodes,
)
from .config import ActionConfig


# ============================================================
# [新增] 2026-08-25 ActionSpace Protocol — 动作空间插件协议
# 替换场景：7种AST动作→语义感知动作→LLM引导动作
# ============================================================

@runtime_checkable
class ActionSpace(Protocol):
    """动作空间协议：定义可用的局部变换操作。

    引擎在 expand 时调用 get_available_actions() 获取可用动作列表，
    通过 apply_action() 执行具体变换。
    """

    def get_available_actions(self, config: ActionConfig,
                              enable_graft: bool = False) -> List[str]:
        """获取可用动作名列表。"""
        ...

    def apply_action(self, action_name: str,
                     tree: ast.Expression,
                     config: ActionConfig,
                     rng: random.Random,
                     best_pool: Optional[List] = None) -> Optional[ast.Expression]:
        """执行动作，返回新 AST 树。失败返回 None。"""
        ...


# ============================================================
# 函数元数据
# ============================================================

def _get_func_arity(func_name: str) -> Optional[Tuple[int, int]]:
    """函数的 (数据参数数, 离散配置参数数) —— 供「换同元数函数」类动作筛选。

    [重构] 2026-10-02 改读契约面唯一口径 `spec_param_layout`
    （astv2升级.md §0.5 解读点 #7）。本函数原先自己数 param_pool，与
    registry / constraints / gp 各写一份 —— 是 P1-15 的成因之一。

    ⚠️ **覆盖边界（防承诺过满）**：本函数**仍不含 param_ranges**。
       `spec_param_layout` 返回**计数**，而 MCTS 要的是**值域内采样**，需鸭子读
       `spec.param_ranges` 里 `ParamRange` 对象的 `.min_val/.max_val/.pool`
       —— 那是 P1-15 的域内采样修复，属**行为变更**，按 astv2 的批次纪律走
       自己的条目与版本切点，**不混入本次零行为变更批**。
       即：arity 侧已收敛，值域侧仍欠账，两者别混为一谈。
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY, spec_param_layout
    except ImportError:
        return None
    spec = FUNC_REGISTRY.get(func_name.lower())
    if spec is None:
        return None
    n_data, n_pool, _n_ranges = spec_param_layout(spec)
    return (n_data, n_pool)


def _get_param_candidates(func_name: str, config: ActionConfig) -> list:
    try:
        from utils.ast.v2 import FUNC_REGISTRY
        spec = FUNC_REGISTRY.get(func_name.lower())
        if spec and spec.param_pool:
            return spec.param_pool
    except ImportError:
        pass
    return config.param_windows


def _func_n_ranges(func_name: str) -> int:
    """[新增] 2026-10-03 P1-15 连带: 函数的 param_ranges 参数个数。

    change_function 换同元函数时, (n_data, n_pool) 相同但 n_rng 不同的两个
    原语（如 ts_quantile 3 段 vs ts_mean 2 段）实参数不同 —— TypeConstraint
    (P2-30 修后含 ranges) 会拒绝换入的表达式, 动作白费。匹配键必须含本数。
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY
    except ImportError:
        return 0
    spec = FUNC_REGISTRY.get((func_name or '').lower())
    return len(spec.param_ranges) if spec and spec.param_ranges else 0


def _collect_call_arg_index(tree: ast.AST) -> dict:
    """[新增] 2026-10-03 P1-15: 一次遍历建立 常量节点 id → (函数名, 实参位置)。

    只收原语调用的**直接位置实参**中的数值常量（数据实参是 Name/Call,
    不会误入; 关键字实参不在 args 序列, 也不收）。
    """
    table = {}
    for call in _walk_nodes(tree):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
            for i, arg in enumerate(call.args):
                if isinstance(arg, ast.Constant) \
                        and isinstance(arg.value, (int, float)) \
                        and not isinstance(arg.value, bool):
                    table[id(arg)] = (call.func.id, i)
    return table


def _param_range_at(func_name: str, arg_index: int):
    """[新增] 2026-10-03 P1-15: 原语第 arg_index 个实参对应的 ParamRange（无则 None）。

    实参布局按契约面唯一口径 `spec_param_layout` 三段切分:
    [0, n_data) 数据 / [n_data, n_data+n_pool) 离散窗口 / 其余落 param_ranges。
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY, spec_param_layout
    except ImportError:
        return None
    spec = FUNC_REGISTRY.get((func_name or '').lower())
    if spec is None:
        return None
    n_data, n_pool, _n_rng = spec_param_layout(spec)
    k = arg_index - n_data - n_pool
    ranges = spec.param_ranges or []
    if 0 <= k < len(ranges):
        return ranges[k]
    return None


def _range_defaults(func_name: str) -> list:
    """[新增] 2026-10-03 P1-15: 为 wrap_function 生成 ranges 参数的补齐值。

    取值 = 声明域内中点（pool 型取中位候选）——确定性选择, 后续扰动交给
    change_param（本批已改为域内采样）。
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY
    except ImportError:
        return []
    spec = FUNC_REGISTRY.get((func_name or '').lower())
    if spec is None or not spec.param_ranges:
        return []
    vals = []
    for pr in spec.param_ranges:
        if pr.pool:
            vals.append(pr.pool[len(pr.pool) // 2])
        elif pr.min_val is not None and pr.max_val is not None:
            vals.append(round((pr.min_val + pr.max_val) / 2.0, 4))
        else:
            vals.append(1.0)
    return vals


def _funcs_with_same_arity(func_name: str, allowed: set) -> List[str]:
    meta = _get_func_arity(func_name)
    if meta is None:
        return []
    # [修复] 2026-08-26 set 遍历顺序依赖 PYTHONHASHSEED，导致同样 seed 结果不可复现；
    # 用 sorted() 固定顺序，消除不可控随机（探索性随机由 random_seed 显式控制）。
    # [修复] 2026-10-03 P1-15 连带: 匹配键补 n_rng —— (n_data, n_pool) 相同但
    #   param_ranges 数不同的原语实参数不同, 换入后会被 TypeConstraint 拒绝。
    n_rng_self = _func_n_ranges(func_name)
    return [f for f in sorted(allowed)
            if f != func_name and _get_func_arity(f) == meta
            and _func_n_ranges(f) == n_rng_self]


def _unary_functions(allowed: set) -> List[str]:
    # [修复] 2026-08-26 set 遍历顺序依赖 PYTHONHASHSEED，导致同样 seed 结果不可复现；
    # 用 sorted() 固定顺序，消除不可控随机（探索性随机由 random_seed 显式控制）。
    return [f for f in sorted(allowed)
            if (meta := _get_func_arity(f)) is not None
            and meta[0] == 1]


# ============================================================
# 动作实现（v1 搬运）
# ============================================================

def _resolve_parent_func_name(node: ast.AST, tree: ast.AST) -> Optional[str]:
    for n in _walk_nodes(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            for child in _walk_nodes(n):
                if child is node:
                    return n.func.id
    return None


def change_param(tree: ast.Expression, config: ActionConfig,
                 rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    # [新增] 2026-10-03 P1-15: 常量 → (原语名, 实参位置) 对照表,
    #   供 float 分支查所属原语的 ParamRange 声明域。
    call_arg_table = _collect_call_arg_index(new_tree)
    param_nodes = []
    for node in _walk_nodes(new_tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
           and not isinstance(node.value, bool):
            param_nodes.append(node)
    if not param_nodes:
        return None
    target = rng.choice(param_nodes)
    v = target.value
    if isinstance(v, int):
        windows = None
        func_name = _resolve_parent_func_name(target, new_tree)
        if func_name:
            pools = _get_param_candidates(func_name, config)
            if pools:
                first = pools[0]
                if isinstance(first, (int, float)):
                    windows = [w for w in pools
                               if isinstance(w, (int, float)) and w != v]
                elif isinstance(first, (tuple, list)):
                    all_vals = set()
                    for t in pools:
                        if isinstance(t, (tuple, list)):
                            all_vals.update(x for x in t
                                            if isinstance(x, (int, float)))
                    windows = sorted(w for w in all_vals if w != v)
        if not windows:
            windows = [w for w in config.param_windows if w != v]
        if windows:
            target.value = rng.choice(windows)
        else:
            target.value = max(1, v + rng.choice([-5, -2, 2, 5]))
    else:
        # [修复] 2026-10-03 P1-15: 连续参数按所属原语的 ParamRange 声明域内
        #   扰动 + 钳位（原为裸高斯噪声, 可越出 [min_val, max_val]——如
        #   ts_quantile 的 p∈[0,1] 扰到 1.045 / cs_winsorize 的 std∈[2,5]
        #   扰到 1.9）。域内高斯扰动保持「局部搜索」语义; 不属任何原语
        #   参数的裸常数（比较阈值等）维持原噪声行为（无声明即无边界）。
        meta = call_arg_table.get(id(target))
        pr = _param_range_at(*meta) if meta else None
        new_v = round(v + rng.gauss(0, abs(v) * 0.1 + 0.01), 4)
        if pr is not None:
            if pr.pool:
                cands = [p for p in pr.pool if p != v]
                new_v = rng.choice(cands) if cands else v
            else:
                if pr.min_val is not None:
                    new_v = max(new_v, pr.min_val)
                if pr.max_val is not None:
                    new_v = min(new_v, pr.max_val)
        target.value = new_v
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def change_variable(tree: ast.Expression, config: ActionConfig,
                    rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    func_name_ids = set()
    for node in _walk_nodes(new_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            func_name_ids.add(id(node.func))
    candidates = [n for n in _walk_nodes(new_tree)
                  if isinstance(n, ast.Name) and id(n) not in func_name_ids
                  and n.id in config.allowed_variables]
    if not candidates:
        return None
    target = rng.choice(candidates)
    alternatives = [v for v in config.allowed_variables if v != target.id]
    if not alternatives:
        return None
    target.id = rng.choice(alternatives)
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def change_function(tree: ast.Expression, config: ActionConfig,
                    rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    calls = [n for n in _walk_nodes(new_tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    boolops = [n for n in _walk_nodes(new_tree)
               if isinstance(n, ast.BoolOp)]
    if not calls and not boolops:
        return None
    if calls and (not boolops or rng.random() < 0.5):
        target = rng.choice(calls)
        func_name_node = target.func
        func_name = func_name_node.id
        replacements = _funcs_with_same_arity(func_name, config.allowed_functions)
        if not replacements:
            return None
        func_name_node.id = rng.choice(replacements)
    elif boolops:
        target = rng.choice(boolops)
        target.op = ast.Or() if isinstance(target.op, ast.And) else ast.And()
    else:
        return None
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def wrap_function(tree: ast.Expression, config: ActionConfig,
                  rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    unary_funcs = _unary_functions(config.allowed_functions)
    if not unary_funcs:
        return None
    candidates = [n for n in _collect_replaceable(new_tree, mode='value')
                  if isinstance(n, (ast.Call, ast.Name, ast.BinOp, ast.UnaryOp))]
    if not candidates:
        return None
    target = rng.choice(candidates)
    func_name = rng.choice(unary_funcs)
    meta = _get_func_arity(func_name)
    if meta is None:
        return None
    _, n_window = meta
    args: list = [copy.deepcopy(target)]
    if n_window > 0:
        pools = _get_param_candidates(func_name, config)
        if pools and isinstance(pools[0], (int, float)):
            args.append(ast.Constant(value=rng.choice(pools)))
        elif pools and isinstance(pools[0], (tuple, list)):
            for wi in range(n_window):
                vals_at_pos = [p[wi] for p in pools
                               if isinstance(p, (tuple, list)) and len(p) > wi]
                if vals_at_pos:
                    args.append(ast.Constant(value=rng.choice(vals_at_pos)))
                else:
                    args.append(ast.Constant(value=rng.choice(config.param_windows)))
        else:
            args.append(ast.Constant(value=rng.choice(config.param_windows)))
    # [修复] 2026-10-03 P1-15 连带: 有 param_ranges 的原语（ts_quantile 的 p /
    #   cs_winsorize 的 std / cs_scale 的 scale / signed_power 的 exponent）
    #   wrap 后必须补齐实参 —— TypeConstraint(P2-30 修后含 ranges) 会拒绝
    #   缺参调用, 动作白费。取声明域内中点（确定性, 扰动交给 change_param）。
    args.extend(ast.Constant(value=x) for x in _range_defaults(func_name))
    wrapped = ast.Call(
        func=ast.Name(id=func_name, ctx=ast.Load()),
        args=args, keywords=[],
    )
    _replace_subtree(new_tree, target, wrapped)
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def unwrap_function(tree: ast.Expression, _config: ActionConfig,
                    _rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    body = new_tree.body
    if not isinstance(body, ast.Call):
        return None
    if not isinstance(body.func, ast.Name):
        return None
    func_name = body.func.id
    meta = _get_func_arity(func_name)
    if meta is None or meta[0] < 1:
        return None
    if not body.args:
        return None
    new_tree.body = copy.deepcopy(body.args[0])
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def add_condition(tree: ast.Expression, config: ActionConfig,
                  rng: random.Random) -> Optional[ast.Expression]:
    new_tree = copy.deepcopy(tree)
    candidates = [n for n in _collect_replaceable(new_tree, mode='value')
                  if isinstance(n, (ast.BinOp, ast.Call, ast.Name))]
    if not candidates:
        return None
    target = rng.choice(candidates)
    target_copy = copy.deepcopy(target)
    window = rng.choice(config.param_windows)
    # [修复] 2026-10-03 P1-14: gate 模板所需函数按 scope 白名单过滤 —— 原实现
    #   硬编码 ts_mean/ts_std/ts_roc, 把范围声明之外的函数写进表达式
    #   （复评实测 57.6% 越界节点的主要来源）。无可用模板则放弃本动作,
    #   expand 会改试其他动作。
    allowed = set(config.allowed_functions)
    gates = [name for name, needed in
             [('mean_gate', 'ts_mean'), ('vol_gate', 'ts_std'),
              ('momentum_gate', 'ts_roc')]
             if needed in allowed]
    if not gates:
        return None
    cond_type = rng.choice(gates)
    if cond_type == 'mean_gate':
        condition = ast.Compare(
            left=target_copy,
            ops=[ast.Gt()],
            comparators=[ast.Call(
                func=ast.Name(id='ts_mean', ctx=ast.Load()),
                args=[copy.deepcopy(target), ast.Constant(value=window)],
                keywords=[],
            )],
        )
    elif cond_type == 'vol_gate':
        condition = ast.Compare(
            left=ast.Call(
                func=ast.Name(id='ts_std', ctx=ast.Load()),
                args=[target_copy, ast.Constant(value=window)],
                keywords=[],
            ),
            ops=[ast.Gt()],
            comparators=[ast.Constant(value=0)],
        )
    else:
        short_window = rng.choice([3, 5, 10])
        condition = ast.Compare(
            left=ast.Call(
                func=ast.Name(id='ts_roc', ctx=ast.Load()),
                args=[target_copy, ast.Constant(value=short_window)],
                keywords=[],
            ),
            ops=[ast.Gt()],
            comparators=[ast.Constant(value=0)],
        )
    ifelse = ast.IfExp(
        test=condition,
        body=copy.deepcopy(target),
        orelse=ast.Constant(value=0),
    )
    _replace_subtree(new_tree, target, ifelse)
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def graft(tree: ast.Expression, _config: ActionConfig,
          rng: random.Random, best_pool: List) -> Optional[ast.Expression]:
    if not best_pool or len(best_pool) < 2:
        return None
    new_tree = copy.deepcopy(tree)
    for _ in range(5):
        donor = rng.choice(best_pool)
        if donor is None or donor.tree is None:
            continue
        replaceable = _collect_replaceable(new_tree, mode='any')
        if not replaceable:
            continue
        graft_point = rng.choice(replaceable)
        donor_subtrees = _collect_replaceable(donor.tree, mode='any')
        if not donor_subtrees:
            continue
        donor_subtree = copy.deepcopy(rng.choice(donor_subtrees))
        ok = _replace_subtree(new_tree, graft_point, donor_subtree)
        if ok:
            ast.fix_missing_locations(new_tree)
            return _simplify_ast(new_tree)
    return None


# ============================================================
# 动作注册表
# ============================================================

_ACTIONS = {
    'change_param': change_param,
    'change_variable': change_variable,
    'change_function': change_function,
    'wrap_function': wrap_function,
    'unwrap_function': unwrap_function,
    'add_condition': add_condition,
}
_GRAFT_ACTION = 'graft'


def get_available_actions(config: ActionConfig,
                          enable_graft: bool = False) -> List[str]:
    actions = [a for a in config.allowed_actions if a in _ACTIONS]
    if enable_graft:
        actions.append(_GRAFT_ACTION)
    return actions


def apply_action(action_name: str,
                 tree: ast.Expression,
                 config: ActionConfig,
                 rng: random.Random,
                 best_pool: Optional[List] = None) -> Optional[ast.Expression]:
    if action_name == _GRAFT_ACTION:
        if best_pool is None:
            return None
        return graft(tree, config, rng, best_pool)
    fn = _ACTIONS.get(action_name)
    if fn is None:
        return None
    return fn(tree, config, rng)
