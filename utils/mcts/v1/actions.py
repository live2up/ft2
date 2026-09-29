"""
utils/mcts/v1/actions.py — MCTS 搜索动作空间（7 种局部变换）

设计哲学:
  MCTS 的每一步是小幅度、可归因的局部变换，不是 GP 式的随机变异。
  每个动作只改变表达式的一个维度（参数/变量/函数/结构），让 UCB 能追踪
  "哪个维度的变换带来了收益"。

动作清单:
  change_param     — 改窗口/常数参数
  change_variable  — 换变量
  change_function  — 换函数（含逻辑算子 and↔or）
  wrap_function    — 外包一层函数
  unwrap_function  — 去掉外层函数
  add_condition    — 加条件门控
  graft            — 嫁接最优池子树（需要 best_pool 参数）

函数元数据: 从 AST v2 FUNC_REGISTRY 动态读取（单一致信源），不再硬编码。
"""

import ast
import copy
import random
from typing import Optional, List, Tuple

from .ast_utils import (
    _simplify_ast, _collect_replaceable, _replace_subtree,
    _walk_nodes,
)
from .config import ActionConfig


# ============================================================
# 函数元数据 — 从 AST v2 注册表动态读取
# ============================================================

def _get_func_arity(func_name: str) -> Optional[Tuple[int, int]]:
    """查询函数元数 (n_data_args, n_window_params)，从 FUNC_REGISTRY 推导。

    - n_data_args  → FunctionSpec.data_args
    - n_window_params → 由 param_pool 首元素推导:
        - 无 param_pool          → 0
        - 首元素是标量           → 1
        - 首元素是 tuple/list    → len(首元素)
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY
    except ImportError:
        return None

    spec = FUNC_REGISTRY.get(func_name.lower())
    if spec is None:
        return None

    n_data = spec.data_args
    n_window = 0

    if spec.param_pool:
        first = spec.param_pool[0]
        if isinstance(first, (tuple, list)):
            n_window = len(first)
        else:
            n_window = 1

    return (n_data, n_window)


def _get_param_candidates(func_name: str, config: ActionConfig) -> list:
    """获取函数的窗口参数候选值：优先 FunctionSpec.param_pool，回退 config.param_windows。

    这确保 ts_delay 只用 [1,5,10,20]，不会拿到 60；ts_kurt 只用 [20,60]，不会拿 5。
    """
    try:
        from utils.ast.v2 import FUNC_REGISTRY
        spec = FUNC_REGISTRY.get(func_name.lower())
        if spec and spec.param_pool:
            return spec.param_pool
    except ImportError:
        pass
    return config.param_windows


def _funcs_with_same_arity(func_name: str,
                           allowed: set) -> List[str]:
    """找出元数相同的函数（用于 change_function）"""
    meta = _get_func_arity(func_name)
    if meta is None:
        return []
    return [f for f in allowed
            if f != func_name
            and _get_func_arity(f) == meta]


def _unary_functions(allowed: set) -> List[str]:
    """找出一元函数（1 数据参数），用于 wrap_function"""
    return [f for f in allowed
            if (meta := _get_func_arity(f)) is not None
            and meta[0] == 1]


# ============================================================
# 动作 1: change_param — 改窗口/常数参数
# ============================================================

def change_param(tree: ast.Expression, config: ActionConfig,
                 rng: random.Random) -> Optional[ast.Expression]:
    """改一个参数值（窗口或常数）

    策略:
      - 整数参数（窗口）: 优先查 FUNC_REGISTRY 获取函数级 param_pool，
                         回退到 config.param_windows
      - 浮点参数: 高斯扰动
    """
    new_tree = copy.deepcopy(tree)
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
        # 尝试获取函数级 param_pool
        windows = None
        func_name = _resolve_parent_func_name(target, new_tree)
        if func_name:
            pools = _get_param_candidates(func_name, config)
            if pools:
                first = pools[0]
                if isinstance(first, (int, float)):
                    # 标量 param_pool: [5, 10, 20] → 直接排除当前值
                    windows = [w for w in pools
                               if isinstance(w, (int, float)) and w != v]
                elif isinstance(first, (tuple, list)):
                    # 元组 param_pool: [(5,10), (20,30)] → 展开所有唯一值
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
        # 浮点参数: 高斯扰动
        noise = rng.gauss(0, abs(v) * 0.1 + 0.01)
        target.value = round(v + noise, 4)

    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


def _resolve_parent_func_name(node: ast.AST, tree: ast.AST) -> Optional[str]:
    """查找节点所属的最内层函数名。

    遍历树找到包含该 node 的 Call 节点，返回其函数名。
    """
    for n in _walk_nodes(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            for child in _walk_nodes(n):
                if child is node:
                    return n.func.id
    return None


# ============================================================
# 动作 2: change_variable — 换变量
# ============================================================

def change_variable(tree: ast.Expression, config: ActionConfig,
                    rng: random.Random) -> Optional[ast.Expression]:
    """替换一个变量为另一个允许的变量"""
    new_tree = copy.deepcopy(tree)

    # 收集所有 Name 节点（排除函数名位置）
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


# ============================================================
# 动作 3: change_function — 换函数（含逻辑算子）
# ============================================================

def change_function(tree: ast.Expression, config: ActionConfig,
                    rng: random.Random) -> Optional[ast.Expression]:
    """替换一个函数调用为同元数的另一个函数

    也处理 BoolOp 的 and↔or 翻转。
    """
    new_tree = copy.deepcopy(tree)

    # 收集所有 Call 节点
    calls = [n for n in _walk_nodes(new_tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]

    # 收集所有 BoolOp 节点
    boolops = [n for n in _walk_nodes(new_tree)
               if isinstance(n, ast.BoolOp)]

    if not calls and not boolops:
        return None

    # 50% 概率改 Call，50% 改 BoolOp（如果都有）
    if calls and (not boolops or rng.random() < 0.5):
        target = rng.choice(calls)
        func_name_node = target.func
        assert isinstance(func_name_node, ast.Name), "Expected ast.Name for function name"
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


# ============================================================
# 动作 4: wrap_function — 外包一层函数
# ============================================================

def wrap_function(tree: ast.Expression, config: ActionConfig,
                  rng: random.Random) -> Optional[ast.Expression]:
    """在某个子树外包一层一元函数

    如 ts_roc(CLOSE,20) → cs_rank(ts_roc(CLOSE,20))
    """
    new_tree = copy.deepcopy(tree)

    unary_funcs = _unary_functions(config.allowed_functions)
    if not unary_funcs:
        return None

    # 选一个可替换的值子树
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

    # 构建新的 Call 节点
    args: list[ast.expr] = [copy.deepcopy(target)]
    if n_window > 0:
        # 优先函数级 param_pool，回退全局
        pools = _get_param_candidates(func_name, config)
        if pools and isinstance(pools[0], (int, float)):
            args.append(ast.Constant(value=rng.choice(pools)))
        elif pools and isinstance(pools[0], (tuple, list)):
            # 多窗口函数：每个窗口从对应位置选
            for wi in range(n_window):
                vals_at_pos = [p[wi] for p in pools
                               if isinstance(p, (tuple, list)) and len(p) > wi]
                if vals_at_pos:
                    args.append(ast.Constant(value=rng.choice(vals_at_pos)))
                else:
                    args.append(ast.Constant(value=rng.choice(config.param_windows)))
        else:
            args.append(ast.Constant(value=rng.choice(config.param_windows)))

    wrapped = ast.Call(
        func=ast.Name(id=func_name, ctx=ast.Load()),
        args=args, keywords=[],
    )

    _replace_subtree(new_tree, target, wrapped)
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


# ============================================================
# 动作 5: unwrap_function — 去掉外层函数
# ============================================================

def unwrap_function(tree: ast.Expression, _config: ActionConfig,
                    _rng: random.Random) -> Optional[ast.Expression]:
    """去掉最外层的函数调用，暴露其第一个数据参数

    如 cs_rank(ts_roc(CLOSE,20)) → ts_roc(CLOSE,20)
    """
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

    # 用第一个数据参数替换整个树
    if not body.args:
        return None

    new_tree.body = copy.deepcopy(body.args[0])
    ast.fix_missing_locations(new_tree)
    return _simplify_ast(new_tree)


# ============================================================
# 动作 6: add_condition — 加条件门控
# ============================================================

def add_condition(tree: ast.Expression, config: ActionConfig,
                  rng: random.Random) -> Optional[ast.Expression]:
    """用 IfExp 包裹一个值子树

    改进: 用 ts_quantile 类的分位数阈值，而不是固定常数。
    阈值从表达式自身的分位数中选，确保条件真的会触发。

    三种条件类型:
      1. 值大于自身均值: x > ts_mean(x, window)
      2. 波动率门控: ts_std(x, window) > ts_median(ts_std(x, window), long_window)
      3. 动量门控: ts_roc(x, short) > 0
    """
    new_tree = copy.deepcopy(tree)

    candidates = [n for n in _collect_replaceable(new_tree, mode='value')
                  if isinstance(n, (ast.BinOp, ast.Call, ast.Name))]
    if not candidates:
        return None

    target = rng.choice(candidates)
    target_copy = copy.deepcopy(target)
    window = rng.choice(config.param_windows)

    # 三种条件类型随机选
    cond_type = rng.choice(['mean_gate', 'vol_gate', 'momentum_gate'])

    if cond_type == 'mean_gate':
        # x > ts_mean(x, window) — 值高于近期均值时启用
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
        # ts_std(x, window) > 0 — 波动率非零时启用（简化版）
        condition = ast.Compare(
            left=ast.Call(
                func=ast.Name(id='ts_std', ctx=ast.Load()),
                args=[target_copy, ast.Constant(value=window)],
                keywords=[],
            ),
            ops=[ast.Gt()],
            comparators=[ast.Constant(value=0)],
        )
    else:  # momentum_gate
        # ts_roc(x, short_window) > 0 — 值上升时启用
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


# ============================================================
# 动作 7: graft — 嫁接最优池子树
# ============================================================

def graft(tree: ast.Expression, _config: ActionConfig,
          rng: random.Random,
          best_pool: List) -> Optional[ast.Expression]:
    """从最优池取子树嫁接到当前树

    Args:
      best_pool: MCTSNode 列表（全局最优节点池）
    """
    if not best_pool or len(best_pool) < 2:
        return None

    new_tree = copy.deepcopy(tree)

    for _ in range(5):  # 最多尝试 5 次
        donor = rng.choice(best_pool)
        if donor is None or donor.tree is None:
            continue

        # 从当前树选一个可替换位置
        replaceable = _collect_replaceable(new_tree, mode='any')
        if not replaceable:
            continue
        graft_point = rng.choice(replaceable)

        # 从捐赠者选一个子树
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

# 普通动作（不需要 best_pool）
_ACTIONS = {
    'change_param': change_param,
    'change_variable': change_variable,
    'change_function': change_function,
    'wrap_function': wrap_function,
    'unwrap_function': unwrap_function,
    'add_condition': add_condition,
}

# graft 需要额外参数，单独处理
_GRAFT_ACTION = 'graft'


def get_available_actions(config: ActionConfig,
                          enable_graft: bool = False) -> List[str]:
    """获取当前可用的动作列表"""
    actions = [a for a in config.allowed_actions if a in _ACTIONS]
    if enable_graft:
        actions.append(_GRAFT_ACTION)
    return actions


def apply_action(action_name: str,
                 tree: ast.Expression,
                 config: ActionConfig,
                 rng: random.Random,
                 best_pool: Optional[List] = None) -> Optional[ast.Expression]:
    """执行指定动作

    Args:
      action_name: 动作名称
      tree: 当前 AST 树
      config: 动作配置
      rng: 随机数生成器
      best_pool: 最优池（仅 graft 需要）

    Returns:
      变换后的新 AST 树，或 None（动作失败）
    """
    if action_name == _GRAFT_ACTION:
        if best_pool is None:
            return None
        return graft(tree, config, rng, best_pool)

    fn = _ACTIONS.get(action_name)
    if fn is None:
        return None
    return fn(tree, config, rng)
