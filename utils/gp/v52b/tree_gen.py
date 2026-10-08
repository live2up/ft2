"""
utils/gp/v52b/tree_gen.py — 随机树生成 + 变异算子（ast v3 原生）
=============================================================================
[新增] 2026-10-07 波二：新建 gp/v52b —— 直接适配 utils.ast.v3（用户拍板）。
  结构沿用 v51（便于对照），但**声明解读一律经 v3 `SearchSpace` 单出口**，
  不再自带解读逻辑，也不依赖 v2 时代的 surgery/param_pool/spec_param_layout。

与 v51 的差异（迁移对照）：
  · `_build_call_args`（按 data_args/param_pool/param_ranges 三段自造实参）
      → 删除，改调 `SearchSpace.sample_call`（数据位 → 标量槽，v3 唯一口径）
  · `_sample_param_range`（自造 ParamRange 采样）→ 删除（`Slot` 采样在空间内）
  · `_mutate_param` 的"参数段偏移 + 池/范围分别重采样"
      → `SearchSpace.resample_slot`（按槽序号重采样，类型由槽 kind 决定）
  · `walk_nodes` → v3 `walk`；`surgery._collect_replaceable/_replace_subtree/
    _simplify_ast/_parent_map` → v3 `sites/replace/simplify` + 本地 `parent_map`
  · `ast_depth/ast_node_count` → v3 `tree_depth/tree_node_count`（**须传 `.body`**：
    v2 同名件自动剥 ast.Expression 壳，v3 不剥）
  · 算子构建器（make_compare/make_boolop/make_ifexp/make_unaryop）从本地
    `tree_ops` 取（v3 的取向是不搬这四件，用户 2026-10-07 拍板放 v52b 内部）
"""

import ast
import copy
import random
import logging
from typing import Dict, Optional

from utils.ast.v3 import walk
from utils.ast.v3 import make_var, make_const
from utils.ast.v3 import replace, simplify, sites
from utils.gp.v52b.tree_ops import (
    parent_map, make_compare, make_boolop, make_ifexp, make_unaryop,
)
from .config import (
    GP_VARIABLES, GP_CONSTANTS,
    # [删除] 2026-10-08（包袱清理）：`get_full_default_weights` 已随 legacy 字段
    #   一并删除；本文件本就只消费 GP_VARIABLES / GP_CONSTANTS。
    TreeGenConfig,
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
    """从 v3 主表（FUNC_REGISTRY 即 CALLABLES）惰性查询 FuncSpec。"""
    from utils.ast.v3 import FUNC_REGISTRY
    return FUNC_REGISTRY.get(func_name.lower())


def _space(cfg: TreeGenConfig):
    """由 cfg 的解析产物构造（并缓存）v3 `SearchSpace` —— 声明解读的唯一出口。

    [新增] 2026-10-07 波二（v52 核心差异）：v51 把"怎么按声明造实参"写在
    `_build_call_args` 里（三段式 data_args / param_pool / param_ranges），
    属 astv2升级.md §0.5「9 个解读点」的一处。v52b 改由 v3 的 SearchSpace
    单出口承担：
      · 函数闭集 = cfg.flat_pool（范围解析产物，契约7 §8.7）
      · 变量闭集 = cfg.allowed_variables（同上）
    缓存在 cfg 私有属性（同一 cfg 多次造树复用同一空间对象，避免重复校验）。
    """
    sp = getattr(cfg, '_v3_space', None)
    if sp is None:
        from utils.ast.v3 import SearchSpace
        funcs = set(cfg.flat_pool)
        if not funcs:
            raise ValueError("范围为空：无任何可用原语（契约7 不变量2）")
        sp = SearchSpace(functions=funcs,
                         variables=set(cfg.allowed_variables) or None)
        cfg._v3_space = sp
    return sp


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

    [调整] 2026-10-07 波二（v52）：实参构造改调 `SearchSpace.sample_call`
      —— 数据位（data_vars 固定变量不耗 rng；否则递归子树的 rng 消耗顺序与
      v51 一致：data_args 个数据子树 → 标量槽）与标量槽（pool/int/float 三态
      由 `Slot` 声明决定，且按槽类型产出 int/float 字面量）统一在空间内完成。
      v51 的 `_build_call_args` 三段式解读随之删除。
    """
    rng = cfg.rng
    # [新增] 2026-09-15 一级平铺采样：直接从 flat_pool 抽
    pool = dict(cfg.flat_pool) if cfg.flat_pool else {}
    if not pool:
        raise ValueError("范围为空：无任何可用原语（契约7 不变量2）")

    func_names = list(pool.keys())
    func_weights = [pool[f] for f in func_names]
    func_name = rng.choices(func_names, weights=func_weights, k=1)[0]

    args = _space(cfg).sample_call(
        func_name, rng,
        subtree=lambda: _grow_tree(cfg, depth - 1, prefer_variable=True))
    return ast.Call(
        func=ast.Name(id=func_name, ctx=ast.Load()),
        args=args, keywords=[],
    )


# [删除] 2026-10-07 波二（v52）：`_build_call_args` 与 `_sample_param_range`
#   一并硬删除 —— 它们是 v51 自带的**声明解读逻辑**（三段式：data_args 数据位 /
#   param_pool 离散池 / param_ranges 连续范围），正对 astv2升级.md §0.5
#   「9 个解读点」里的 #4。
#   迁移对照：
#     _build_call_args(cfg, spec, depth)
#         → SearchSpace.sample_call(name, rng, subtree=lambda: _grow_tree(...))
#           （v52b `_random_call` 内，见上）
#     _sample_param_range(pr, rng)
#         → SearchSpace._sample_slot / resample_slot（按 Slot 声明产出，
#           且 int 槽产出 int 字面量 —— v51 的三段式在这里会产出 float）
#   不出兼容别名：v52b 是 v3 原生新引擎，老的解读路径没有第二条消费者。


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
    return simplify(tree)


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
    # [修复] 2026-10-08 v9（P2-36 收口，gp升级方案 §5.3 修法一）：原读
    #   `resolved_scope.variables` —— 软偏置路径（只给 var_weights、不设
    #   var_allowlist）下为空 ⇒ 探索/变异通道回落**默认变量池**（实测越界 5/6，
    #   tmp/probe_p236_v53_vs_v52b.py；该洞自 v51 起三代同构复制）。改读
    #   `cfg.allowed_variables`（带 var_weights 兜底）＝与主通道**同一出口**。
    #   random.choices(k=1) 恒消耗一次抽样 ⇒ 非软偏置配置逐位不变（v52 镜像不破）。
    var = cfg.allowed_variables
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
    return simplify(tree)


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
    candidates = sites(new_tree)
    if not candidates:
        return new_tree
    target = rng.choice(candidates)
    # [重构] 2026-09-14：无偏置配置统一由 _unbiased_cfg 构造（用户范围内等权）。
    #   历史：原实现手工取"ts/math 两池 or 默认池"再 _filter_funcs_by_var_scope——
    #   两处实现（此处与探索通道）易漂移，且"用户权重池含池外函数"时语义不闭合。
    explore_cfg = _unbiased_cfg(cfg)
    replacement = _grow_tree(explore_cfg, rng.randint(1, max_depth))
    replace(new_tree, target, replacement)
    ast.fix_missing_locations(new_tree)
    return simplify(new_tree)


def _mutate_param(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 4) -> ast.Expression:
    """参数变异: 按 v3 `Slot` 声明重采样标量槽。

    [重构] 2026-07-08 合并 _mutate_constant + _mutate_window。
    [调整] 2026-10-07 波二（v52）：原读 param_pool / param_ranges 两族并用
      `spec_param_layout` 算三段偏移（解读点 #4 的另一半），现统一经
      `SearchSpace.resample_slot`：
        · 槽序号 = 实参序号 - `spec.data_args`（v3 声明里数据位恒在前）
        · 取值与类型由 `Slot` 决定（池内选 / int 区间 / float 区间）
        · 宏节点（`is_macro`）跳过重采样 —— 其形参多为子表达式，走兜底扰动
      分类：
      - 落在标量槽内 → 按槽重采样
      - 其余常数 → 高斯扰动兜底
    """
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)

    # 收集所有 (常量节点, 所属 Call, 参数索引)
    parents = parent_map(new_tree)
    candidates = []
    for node in walk(new_tree):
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

    # 尝试从 v3 声明重采样该实参对应的标量槽
    if call_node is not None:
        spec = _get_func_spec(call_node.func.id)
        if spec is not None and not spec.is_macro:
            slot_idx = arg_idx - spec.data_args
            if 0 <= slot_idx < len(spec.slots):
                target.value = _space(cfg).resample_slot(
                    call_node.func.id, slot_idx, rng)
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
    nodes = walk(new_tree)
    bool_ops = [n for n in nodes if isinstance(n, ast.BoolOp)]
    not_ops = [n for n in nodes
               if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not)]

    if bool_ops and rng.random() < 0.5:
        target = rng.choice(bool_ops)
        target.op = ast.Or() if isinstance(target.op, ast.And) else ast.And()
    elif not_ops and rng.random() < 0.6:
        target = rng.choice(not_ops)
        replace(new_tree, target, target.operand)
        ast.fix_missing_locations(new_tree)
    else:
        candidates = [n for n in sites(new_tree)
                      if isinstance(n, (ast.Compare, ast.BoolOp))]
        if candidates:
            target = rng.choice(candidates)
            not_node = make_unaryop(ast.Not, copy.deepcopy(target))
            replace(new_tree, target, not_node)
            ast.fix_missing_locations(new_tree)

    return new_tree


def _mutate_insert_condition(cfg: TreeGenConfig, tree: ast.Expression, max_depth: int = 3) -> ast.Expression:
    """条件插入变异: 用 if-else 或 and/or 包装子树"""
    rng = cfg.rng
    new_tree = copy.deepcopy(tree)

    if rng.random() < 0.5:
        candidates = [n for n in sites(new_tree, mode='value')
                      if isinstance(n, (ast.BinOp, ast.Call))]
        if candidates:
            target = rng.choice(candidates)
            condition = _grow_tree(cfg, max_depth)
            if not isinstance(condition, (ast.Compare, ast.BoolOp)):
                condition = make_compare(condition, ast.Gt, make_const(0))
            ifelse = make_ifexp(condition, copy.deepcopy(target), make_const(0))
            replace(new_tree, target, ifelse)
    else:
        candidates = [n for n in sites(new_tree, mode='bool')
                      if isinstance(n, (ast.Compare, ast.BoolOp))]
        if candidates:
            target = rng.choice(candidates)
            extra_cond = _grow_tree(cfg, max_depth)
            if not isinstance(extra_cond, (ast.Compare, ast.BoolOp)):
                extra_cond = make_compare(extra_cond, ast.Gt, make_const(0))
            op = ast.And if rng.random() < 0.6 else ast.Or
            combined = make_boolop(op, copy.deepcopy(target), extra_cond)
            replace(new_tree, target, combined)

    ast.fix_missing_locations(new_tree)
    return new_tree
