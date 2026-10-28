# -*- coding: utf-8 -*-
"""
utils/mcts/v3/actions.py — 动作组件（7 种局部变换，ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3：v2 7 动作**语义等价迁移**为独立组件。
  架构上照 gp/v53 的组件化纪律：动作 = 实现 `Action` Protocol 的无状态组件，
  注册进 `DefaultActionSpace`（可整体替换 / 单独替换 / 增删）——
  论文方法→组件映射见方案 §4.3（AlphaJungle LLM 变异 = 自定义 Action 组件
  闭包携带 LLM 客户端，`ActionContext` 提供 fitness/池/回避提示素材）。

与 v2 的实现差异（表示层换 v4，语义保持）：
  · 手术 = `sites`/`get`/`replace` 纯函数路径寻址，**零 deepcopy、零
    fix_missing_locations**（frozen IR 子树可直接共享）；
  · 值域采样/同元数换名/造调用走 `SampleSpace` 出口
    （v2 自读 FUNC_REGISTRY/param_pool/param_ranges 的 ~130 行鸭子采样退役，
    P1-15 的"元组池形态假设 ×3"随之清偿）；
  · 位点口径 = v4 sites/param_sites（**宏整块不透明**，家族铁律 T2；
    v2 的 ast.walk 可钻进宏实参 —— 这是刻意的 v4 口径，非缺口）；
  · `change_function` 换名后保留实参**过 replace 护栏**逐槽校验
    （v2 依赖 expand 期 TypeConstraint 拒非法值；v3 的验证闸是
    ScopeFacts.violations——只查白名单/闭集/arity，不查槽值，
    故槽值合法性由动作内 `replace` 护栏就地收口，拒绝形态一致：返 None）；
  · 收尾一律 `simplify`（v4 语义：双负/单位元/自反/布尔展平/幂等嵌套），
    保证 canonical 形态（expand 的查重键依赖 canonical_key）。

rng 消耗顺序与 v2 不同（SampleSpace v4 基线 + 路径枚举序）——断代，
见包 __init__.py 头注释；同 seed 自复现由 v3 回归锁定。

── 挂账构想：记忆的层级 2「算子内感知」（2026-10-12 登记，暂不实施）────
  现状：失败记忆（utils/search/failure_memory.py）的消费在**生成后统一
  过滤**（整树结构键，quick_filter / expand 验证链）——只能拦「整棵树
  键命中」的坑；「新整树 + 旧子结构」型局部坑（失败根因在某子结构，
  换外层包装即成新键）拦不住。
  构想：把失败记忆的查询下沉到**动作内部**——change_param / wrap /
  graft 等在「选位点 / 选函数 / 选参数」时查失败簇的**子树键集合**
  （FailureMemory 已存 `subtree_keys` 并建倒排索引；候选子树键与失败
  子树键相交 = 局部踩坑），命中则换点重试或放弃——从源头不生成会
  失败的组合。
  形态：`MemoryAwareAction(Action)` 装饰器包装现有 7 动作（零引擎改动，
  槽位注入制；键口径消费侧组装——注入 ops.structural_subtree_keys）。
  **实施判据（数据驱动）**：影子模式跑后看 FailureMemory.summary() 的
  `仅子树命中`（subtree_only_hits）——该计数即层级 2 能拦而层级 1
  拦不住的次数；占比显著才立项，否则维持层级 1。
"""

import random
from dataclasses import dataclass
from typing import List, Optional, Protocol, Tuple, runtime_checkable

# [调整] 2026-10-22 C 方案：SampleSpace / slot_const 迁 search 适配层。
from utils.ast.v4 import (
    Node, Var, Const, Call, ScopeFacts,
    sites, get, replace, simplify, make_var,
    IF_NAME, BOOL_NAMES,
)
from utils.search.sampling import SampleSpace, slot_const

from .ops import (
    Path, data_args_of, numeric_const_sites, var_sites,
    value_sites, call_sites,
)

__all__ = [
    'Action', 'ActionContext', 'ActionSpace',
    'DefaultActionSpace', 'DEFAULT_ACTION_WEIGHTS',
    'ChangeParam', 'ChangeVariable', 'ChangeFunction',
    'WrapFunction', 'UnwrapFunction', 'AddCondition', 'Graft',
]


# ============================================================
# ActionContext — 动作的只读上下文（组件可替换的信息来源）
# ============================================================

@dataclass(frozen=True)
class ActionContext:
    """动作执行时的只读上下文（tree 之外的一切）。

    论文映射（方案 §4.3）：
      · `space` / `facts`   —— 采样与事实（值域/同元数/arity 的唯一来源）；
      · `best_pool`         —— graft 供体（AlphaPROBE 检索器可换 pool 内容）；
      · `param_windows` / `param_thresholds` —— 裸常数回退池（v2 语义）；
      · `node`              —— 当前扩展起点 MCTSNode（LLM 动作可读
        fitness 历史 / 谱系 / 回溯路径，AlphaJungle 反馈变异的素材位）。
    动作组件只消费不持有；需额外客户端（如 LLM）的动作以闭包携带，
    引擎零 LLM 依赖（契约4）。
    """
    space: SampleSpace
    facts: ScopeFacts
    variables: Tuple[str, ...]
    best_pool: tuple
    param_windows: Tuple[int, ...]
    param_thresholds: Tuple[float, ...]
    node: Optional[object] = None


# ============================================================
# 协议
# ============================================================

@runtime_checkable
class Action(Protocol):
    """动作组件协议：一棵树 → （可能为 None 的）新树。

    返回 None = 本次动作放弃（expand 改试其他动作）。
    返回树应为 canonical 形态（建议过 simplify）——expand 的查重键依赖
    canonical_key（见模块 docstring）。
    """
    name: str

    def apply(self, tree: Node, rng: random.Random,
              ctx: ActionContext) -> Optional[Node]:
        ...


@runtime_checkable
class ActionSpace(Protocol):
    """动作空间协议（v2 同名协议的 v3 形态）。

    引擎在 expand 时经 `get_available_actions()` 取可用动作、
    `sample_actions()`（可选，无则等权 rng.choice）取动作序列、
    `apply_action()` 执行变换。整体替换即换掉整套动作空间。
    """

    def get_available_actions(self, config, enable_graft: bool = False) -> List[str]:
        ...

    def apply_action(self, action_name: str, tree: Node,
                     rng: random.Random, ctx: ActionContext) -> Optional[Node]:
        ...


# ============================================================
# 内部辅助
# ============================================================

def _coerce_kept_slots(cand: Node, facts: ScopeFacts) -> Optional[Node]:
    """换函数后保留实参的合法性：每个声明槽位的 Const 过 replace 护栏。

    [口径] v2 的 change_function 依赖 expand 期 TypeConstraint 拒非法值；
    v3 的验证闸（ScopeFacts.violations）只查白名单/闭集/arity，
    槽值合法性由本函数就地收口（coerce 失败 → None → 动作放弃）。
    护栏顺带完成归一化（枚举槽 0/1 → False/True 等）。
    [路径口径] param_sites 返回 (call_path, slot_idx)，常量实参路径 =
    call_path + (data_args + slot_idx,)——见 ops.numeric_const_sites 同注。
    """
    from utils.ast.v4 import param_sites
    out = cand
    for call_path, slot_idx in param_sites(cand, facts):
        call = get(out, call_path)
        da = data_args_of(facts, call.name)
        vpath = call_path + (da + slot_idx,)
        v = get(out, vpath)
        if not isinstance(v, Const):
            return None
        new = replace(out, vpath, v)
        if new is None:
            return None
        out = new
    return out


def _target_nodes(tree: Node, kinds) -> List[Path]:
    """值位中指定类型的位点（v2 wrap/add_condition 的候选面）。"""
    return [p for p in value_sites(tree)
            if isinstance(get(tree, p), kinds)]


# ============================================================
# 7 个动作组件（语义等价迁移自 v2）
# ============================================================

class ChangeParam:
    """改数值参数（v2 权重 30%）

    声明槽：pool → 池内重采（排除当前值）；int 无池 → param_windows；
    float → 高斯扰动 + 值域钳位（Slot.min/max，P1-15 域内采样口径延续）。
    裸常数（比较阈值等）：无声明即无边界（v2 同口径）。
    """
    name = 'change_param'

    def apply(self, tree, rng, ctx):
        cands = numeric_const_sites(tree, ctx.facts)
        if not cands:
            return None
        path, slot = cands[rng.choice(range(len(cands)))]
        v = get(tree, path).value
        if slot is not None:
            if slot.kind == 'enum':
                c = [x for x in (slot.choices or ()) if x != v]
                new_v = rng.choice(c) if c else v
            elif slot.pool:
                c = [x for x in slot.pool if x != v]
                if not c:
                    return None
                new_v = rng.choice(c)
            elif slot.kind == 'int':
                wins = [w for w in ctx.param_windows if w != v]
                if wins:
                    new_v = rng.choice(wins)
                else:
                    new_v = max(1, int(v) + rng.choice([-5, -2, 2, 5]))
            else:  # float
                new_v = round(v + rng.gauss(0, abs(v) * 0.1 + 0.01), 4)
                if slot.min is not None:
                    new_v = max(new_v, slot.min)
                if slot.max is not None:
                    new_v = min(new_v, slot.max)
            # 声明槽 → slot_const 保类型；replace 护栏再校验/归一化，拒 → None
            out = replace(tree, path, slot_const(slot, new_v))
            return simplify(out) if out is not None else None
        # 裸常数
        if isinstance(v, int):
            wins = [w for w in ctx.param_windows if w != v]
            if wins:
                new_v = rng.choice(wins)
            else:
                new_v = max(1, v + rng.choice([-5, -2, 2, 5]))
        else:
            new_v = round(v + rng.gauss(0, abs(v) * 0.1 + 0.01), 4)
        out = replace(tree, path, Const(value=new_v))
        return simplify(out) if out is not None else None


class ChangeVariable:
    """换变量（v2 权重 15%）：allowed_variables 内的变量位点换名。"""
    name = 'change_variable'

    def apply(self, tree, rng, ctx):
        paths = var_sites(tree, ctx.variables)
        if not paths:
            return None
        p = rng.choice(paths)
        cur = get(tree, p)
        alts = [v for v in ctx.variables if v != cur.name]
        if not alts:
            return None
        out = replace(tree, p, make_var(rng.choice(alts)))
        return simplify(out) if out is not None else None


class ChangeFunction:
    """换同元数函数（v2 权重 25%）；或布尔算子翻转（and ↔ or）。

    同元数候选 = `space.siblings`（arity 白名单内匹配）；保留实参逐槽过
    replace 护栏（非法 → 动作放弃，与 v2 被 TypeConstraint 拒绝同形态）。
    """
    name = 'change_function'

    def apply(self, tree, rng, ctx):
        facts = ctx.facts
        # [调整] 2026-10-28 双向契约：成员判定走事实面出口 has()（原直取 .functions）。
        prim = [(p, c) for p, c in call_sites(tree)
                if facts.has(c.name)]
        bools = [(p, c) for p, c in call_sites(tree)
                 if c.name in BOOL_NAMES]
        if not prim and not bools:
            return None
        if prim and (not bools or rng.random() < 0.5):
            p, call = rng.choice(prim)
            reps = list(ctx.space.siblings(call.name))
            if not reps:
                return None
            new_name = rng.choice(reps)
            cand = Call(name=new_name, args=call.args)
            fixed = _coerce_kept_slots(cand, facts)
            if fixed is None:
                return None
            out = replace(tree, p, fixed)
            return simplify(out) if out is not None else None
        if bools:
            p, call = rng.choice(bools)
            other = '__op_or' if call.name == '__op_and' else '__op_and'
            out = replace(tree, p, Call(name=other, args=call.args))
            return simplify(out) if out is not None else None
        return None


class WrapFunction:
    """一元函数包裹（v2 权重 15%）：值位外再套一层调用。

    实参构造走 `space.build_call`（槽值按声明采样，v2 的手工窗口池
    构造与元组池解包退役）；固定数据变量型（data_vars）原语会丢弃
    被包裹目标 —— 身份探测拒绝（v2 无此形态，v4 新增防护）。
    """
    name = 'wrap_function'

    def apply(self, tree, rng, ctx):
        facts = ctx.facts
        # [调整] 2026-10-28 双向契约：集合枚举走 names()（已有序，无需再 sorted）。
        unary = [f for f in facts.names()
                 if data_args_of(facts, f) == 1]
        if not unary:
            return None
        targets = _target_nodes(tree, (Call, Var))
        if not targets:
            return None
        target_path = rng.choice(targets)
        target = get(tree, target_path)
        fname = rng.choice(unary)
        call = ctx.space.build_call(fname, rng, subtree=lambda: target)
        # data_vars 固定型原语不消费 subtree —— 目标不在实参内即放弃
        if not any(a is target for a in call.args):
            return None
        out = replace(tree, target_path, call)
        return simplify(out) if out is not None else None


class UnwrapFunction:
    """去外层函数（v2 权重 5%）：根调用剥离，返回首个实参。

    仅剥已注册原语/宏（v2 的 ast.Call+Name 等价口径；IR 算子
    __op_* 是 Call 但不在 facts.functions，天然被排除）。
    """
    name = 'unwrap_function'

    def apply(self, tree, rng, ctx):
        if not isinstance(tree, Call):
            return None
        # [调整] 2026-10-28 双向契约：成员判定走 has()（原直取 .functions）。
        if not ctx.facts.has(tree.name):
            return None
        if data_args_of(ctx.facts, tree.name) < 1:
            return None
        if not tree.args:
            return None
        return simplify(tree.args[0])


class AddCondition:
    """条件化包裹（v2 权重 5%）：

    `target if <gate> else 0`，gate ∈ {mean_gate: target > ts_mean(target, w),
    vol_gate: ts_std(target, w) > 0, momentum_gate: ts_roc(target, sw) > 0}，
    所需函数按范围白名单过滤（P1-14 口径延续）。frozen IR 下 target
    三处共享同一对象（v2 需三份 deepcopy）。
    """
    name = 'add_condition'

    def apply(self, tree, rng, ctx):
        targets = _target_nodes(tree, (Call, Var))
        if not targets:
            return None
        target_path = rng.choice(targets)
        target = get(tree, target_path)
        window = rng.choice(ctx.param_windows)
        # [调整] 2026-10-28 双向契约：集合枚举走 names()（原直取 .functions）。
        allowed = set(ctx.facts.names())
        gates = [g for g, need in
                 [('mean_gate', 'ts_mean'), ('vol_gate', 'ts_std'),
                  ('momentum_gate', 'ts_roc')]
                 if need in allowed]
        if not gates:
            return None
        g = rng.choice(gates)
        if g == 'mean_gate':
            cond = Call('__op_gt', (target,
                                    Call('ts_mean', (target, Const(value=window)))))
        elif g == 'vol_gate':
            cond = Call('__op_gt', (Call('ts_std', (target, Const(value=window))),
                                    Const(value=0)))
        else:
            sw = rng.choice([3, 5, 10])
            cond = Call('__op_gt', (Call('ts_roc', (target, Const(value=sw))),
                                    Const(value=0)))
        ifelse = Call(IF_NAME, (cond, target, Const(value=0)))
        out = replace(tree, target_path, ifelse)
        return simplify(out) if out is not None else None


class Graft:
    """嫁接（v2 权重 5%，需 enable_graft）：最优池供体子树植入当前树。

    frozen IR 下供体子树**直接共享**（零拷贝，v4 卖点）；护栏
    （参数位只收合法 Const）拒绝时换点重试（v2 同为 5 次尝试）。
    """
    name = 'graft'

    def apply(self, tree, rng, ctx):
        pool = ctx.best_pool
        if not pool or len(pool) < 2:
            return None
        for _ in range(5):
            donor = rng.choice(pool)
            if donor is None or getattr(donor, 'tree', None) is None:
                continue
            graft_points = list(sites(tree, 'any'))
            if not graft_points:
                continue
            gp = rng.choice(graft_points)
            donor_paths = list(sites(donor.tree, 'any'))
            if not donor_paths:
                continue
            sp = rng.choice(donor_paths)
            donor_sub = get(donor.tree, sp)
            out = replace(tree, gp, donor_sub)
            if out is not None:
                return simplify(out)
        return None


# ============================================================
# 默认动作空间（注册表 + 可选权重）
# ============================================================

# [登记] 权重表来自 mcts架构.md §五的设计值；v2/v3 默认装配均为**等权采样**
# （v2 expand 实现是 rng.choice，未消费权重）——注入 weights 后才启用加权。
DEFAULT_ACTION_WEIGHTS = {
    'change_param': 30, 'change_function': 25, 'change_variable': 15,
    'wrap_function': 15, 'unwrap_function': 5, 'add_condition': 5, 'graft': 5,
}


def default_actions() -> dict:
    """名 → 组件实例（无状态组件，共享实例安全）。"""
    return {c.name: c for c in (
        ChangeParam(), ChangeVariable(), ChangeFunction(),
        WrapFunction(), UnwrapFunction(), AddCondition(), Graft(),
    )}


class DefaultActionSpace:
    """默认动作空间：7 动作注册表。

    Args:
      actions: 名 → Action 组件映射（可替换单个组件 / 增删新动作，
               如未来洞扩路动作族、LLM 变异组件）。
      weights: 动作名 → 权重（None = 等权 rng.choice，v2 默认口径）。
    """

    def __init__(self, actions: Optional[dict] = None,
                 weights: Optional[dict] = None):
        self._actions = actions if actions is not None else default_actions()
        self.weights = dict(weights) if weights else None

    def get_available_actions(self, config, enable_graft: bool = False) -> List[str]:
        avail = [a for a in config.allowed_actions if a in self._actions]
        if enable_graft and 'graft' in self._actions and 'graft' not in avail:
            avail.append('graft')
        return avail

    def sample_actions(self, available: List[str], n: int,
                       rng: random.Random) -> List[str]:
        """动作序列采样（可选出口；weights=None → 等权，v2 口径）。"""
        if self.weights is not None:
            w = [max(0.0, float(self.weights.get(a, 0.0))) for a in available]
            if sum(w) <= 0:
                return [rng.choice(available) for _ in range(n)]
            return rng.choices(available, weights=w, k=n)
        return [rng.choice(available) for _ in range(n)]

    def apply_action(self, action_name: str, tree: Node,
                     rng: random.Random, ctx: ActionContext) -> Optional[Node]:
        comp = self._actions.get(action_name)
        if comp is None:
            return None
        return comp.apply(tree, rng, ctx)
