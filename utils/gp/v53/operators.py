# -*- coding: utf-8 -*-
"""
utils/gp/v53/operators.py — 遗传算子（交叉 / 变异）：协议 + 默认实现
=============================================================================
[新增] 2026-10-08 gpv53 波二：以 `gp/v52b/operators.py` 为蓝本重写。

三处结构性改造（全部源于 v4 表示层 / 手术面）：
  1. **零 `copy.deepcopy`、零 `ast.fix_missing_locations`**：IR frozen ⇒ 子树替换
     是纯函数（返回新树），"深拷贝防污染"整类消失；深拷贝在图挪位时更是**错**的
     （共享不可变子树是特性，不是风险）。
  2. **路径寻址**：v52b 需把"父树被换出的原子树"按**节点身份**回插（其
     `_subtree_crossover` 因此退化为单向交叉 + 直接克隆 donor）；v4 只需两条
     `Path`，`replace` 即可完成真正的双向子树交换。
  3. **同类匹配判据 = 谓词算子**：v52b 用 `isinstance(node, (BoolOp, Compare))`；
     v4 归约后等价于"算子名 ∈ {比较} ∪ {and/or}"（见 `ops.is_predicate`）。

[保留的已知限制] `DefaultCrossoverOperator` 的第二个子代仍是 **donor 原树**
（v52b 语义）。真双向交换需要 `swap`（v4 已提供，见 `surgery.swap`）；
本次**不顺手改语义** —— 保持与 v52b 同题可对照，双向化留作独立议题。

── 挂账构想：记忆的层级 2「算子内感知」（2026-10-12 登记，暂不实施）────
  失败记忆（utils/search/failure_memory.py）现状消费在生成后统一过滤
  （整树结构键）；构想 = 变异/交叉管线内查失败簇的**子树键集合**
  （MemoryAwareMutationPipeline 包装，零引擎改动），从源头不生成
  局部踩坑的组合。实施判据 = 影子轮 FailureMemory.summary() 的
  `仅子树命中` 计数占比（详见 mcts/v3/actions.py 头注释同款挂账）。
"""

from __future__ import annotations

from typing import Optional, Protocol, Tuple, runtime_checkable
import numpy as np

from utils.ast.v4 import (
    # [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名一律直取原名
    depth, node_count, expr_str,
    simplify, sites, replace, get,
)

from .config import Individual, TreeGenConfig
from .ops import is_predicate

__all__ = ['CrossoverOperator', 'MutationOperator', 'DefaultCrossoverOperator',
           'NoCrossover', 'MutationPipeline']


# ── 协议 ──

@runtime_checkable
class CrossoverOperator(Protocol):
    """交叉算子协议。"""

    def crossover(self, parent1: Individual, parent2: Individual,
                  cfg: TreeGenConfig, rng: np.random.Generator,
                  gen: int) -> Tuple[Optional[Individual], Optional[Individual]]:
        """返回 (child1, child2)。可能返回 (None, None) 表示跳过交叉。"""
        ...

    @property
    def name(self) -> str:
        ...


@runtime_checkable
class MutationOperator(Protocol):
    """变异算子协议。

    [调整] 2026-10-08 参数命名统一（用户口径："同语义同名，方便上下文理解"）：
    本模块原用 `config: TreeGenConfig`，而 tree_gen 全家用 `cfg`、population/
    selection 的 `config` 却是 EvolutionConfig —— 同名不同型、同型不同名。
    统一规则（v53 全引擎）：**参数名跟类型走** —— `TreeGenConfig → cfg`、
    `EvolutionConfig → config`。调用方（population）位置传参 ⇒ 改名零破坏。
    """

    def mutate(self, individual: Individual, cfg: TreeGenConfig,
               rng: np.random.Generator, gen: int) -> Individual:
        ...

    @property
    def name(self) -> str:
        ...


# ── 交叉实现 ──

class DefaultCrossoverOperator:
    """子树交换交叉：把 donor 的随机子树换到 child 的随机位点上。

    位点匹配规则（与 v52b 同）：child 与 donor 的位点**谓词性必须一致**
    （谓词位换谓词位、值位换值位），避免把数值表达式塞进布尔上下文。
    深度超 `max_depth` 或替换被护栏拒绝（如换到标量槽位）→ 换位点重试。
    """

    name: str = 'subtree_swap'

    def __init__(self, max_depth: int = 6, max_tries: int = 5):
        self.max_depth = max_depth
        self.max_tries = max_tries

    def crossover(self, parent1: Individual, parent2: Individual,
                  cfg: TreeGenConfig, rng: np.random.Generator,
                  gen: int) -> Tuple[Optional[Individual], Optional[Individual]]:
        gen_new = max(parent1.generation, parent2.generation) + 1
        donor_paths = sites(parent2.tree)
        if not donor_paths:
            return Individual(tree=parent1.tree, generation=gen_new), None

        for _ in range(self.max_tries):
            child_paths = sites(parent1.tree)
            if not child_paths:
                break
            path1 = child_paths[rng.choice(len(child_paths))]
            path2 = donor_paths[rng.choice(len(donor_paths))]
            n1 = get(parent1.tree, path1)
            n2 = get(parent2.tree, path2)
            if is_predicate(n1) != is_predicate(n2):
                continue
            out = replace(parent1.tree, path1, n2)
            if out is None:                     # 护栏拒绝（如目标位是标量槽）
                continue
            if depth(out) > self.max_depth:
                continue
            # [调整] 2026-10-08 波二：子树**共享**而非深拷贝（IR frozen）
            return (Individual(tree=simplify(out), generation=gen_new),
                    Individual(tree=simplify(parent2.tree),
                               generation=gen_new))

        return Individual(tree=parent1.tree, generation=gen_new), None


class NoCrossover:
    """空交叉：总是返回 None（跳过交叉阶段；测试/消融用）。"""

    name: str = 'none'

    def crossover(self, parent1, parent2, cfg, rng, gen):
        return None, None


# ── 变异实现 ──

class MutationPipeline:
    """变异流水线：按权重从 4 个子算子中抽一个执行。

    子算子（`tree_gen` 内，v4 纯函数路径寻址）：
      subtree 子树替换 / param 参数重采 / logic 逻辑变异 / insert_cond 条件插入。

    两道必要守卫（v52b 2026-10-07 的迁移教训，v53 从第一天就带上）：
      · **预算**（`_budget`）：子算子深度预算 = 显式 kwargs > `min(max_depth, cap)`
        > 既有默认（cap：subtree/param/logic = 4、insert_cond = 3）。不传
        `max_depth` 时子算子按固定预算长树，用户设的 `max_depth` 形同虚设
        （v5→v51 迁移丢过这道，实测冠军 depth=6 vs 配置 4）。
      · **后置校验**：产物深度超 `max_depth` ⇒ **放弃本次变异、回退父代克隆**
        （语义与 v5 一致；`_mutate_insert_condition` 每代包一层 IfExp，无此守卫
        则深度跨代单调递增）。
    """

    name: str = 'pipeline'

    def __init__(self,
                 subtree_weight: float = 0.4,
                 param_weight: float = 0.3,
                 logic_weight: float = 0.15,
                 insert_cond_weight: float = 0.15,
                 subtree_kwargs: dict = None,
                 param_kwargs: dict = None,
                 logic_kwargs: dict = None,
                 insert_cond_kwargs: dict = None,
                 max_depth: Optional[int] = None):
        self.weights = np.array([
            subtree_weight, param_weight, logic_weight, insert_cond_weight
        ], dtype=float)
        self.weights /= self.weights.sum()

        self.subtree_kwargs = subtree_kwargs or {}
        self.param_kwargs = param_kwargs or {}
        self.logic_kwargs = logic_kwargs or {}
        self.insert_cond_kwargs = insert_cond_kwargs or {}

        # None = 不启用（兼容直接构造方）；**引擎路径恒显式传入**（engine.py）
        self.max_depth = max_depth

    def _budget(self, kwargs: dict, cap: int) -> int:
        """子算子深度预算：显式 kwargs > `min(max_depth, cap)` > 既有默认。"""
        if 'max_depth' in kwargs:
            return kwargs['max_depth']
        if self.max_depth is not None:
            return min(self.max_depth, cap)
        return cap

    def mutate(self, individual: Individual, cfg: TreeGenConfig,
               rng: np.random.Generator, gen: int) -> Individual:
        from .tree_gen import (_mutate_subtree, _mutate_param,
                               _mutate_logic, _mutate_insert_condition)

        op = int(rng.choice(4, p=self.weights))
        try:
            if op == 0:
                new_tree = _mutate_subtree(
                    cfg, individual.tree,
                    max_depth=self._budget(self.subtree_kwargs, 4))
            elif op == 1:
                new_tree = _mutate_param(
                    cfg, individual.tree,
                    max_depth=self._budget(self.param_kwargs, 4))
            elif op == 2:
                new_tree = _mutate_logic(
                    cfg, individual.tree,
                    max_depth=self._budget(self.logic_kwargs, 4))
            else:
                new_tree = _mutate_insert_condition(
                    cfg, individual.tree,
                    max_depth=self._budget(self.insert_cond_kwargs, 3))
        except Exception:
            return self._clone_parent(individual)

        new_tree = simplify(new_tree)

        if self.max_depth is not None and depth(new_tree) > self.max_depth:
            return self._clone_parent(individual)

        return Individual(
            tree=new_tree,
            expression_str=expr_str(new_tree),
            depth=depth(new_tree),
            node_count=node_count(new_tree),
            generation=individual.generation + 1,
        )

    def _clone_parent(self, individual: Individual) -> Individual:
        """父代克隆（同树孪生体）—— 变异未能产出可用子代时的统一回退。

        [调整] 2026-10-08 波二：**不再 `copy.deepcopy` 树**（IR frozen ⇒ 共享
        天然安全；v52b 深拷贝是为防"后续就地变异污染父代"，本表示下该风险
        结构性不存在）。其余继承语义（fitness/派生字段/age+1/种子溯源）与 v52b 同。
        """
        child = Individual(tree=individual.tree,
                           fitness=individual.fitness,
                           expression_str=individual.expression_str,
                           depth=individual.depth,
                           node_count=individual.node_count,
                           generation=individual.generation + 1,
                           is_seed=individual.is_seed,
                           age=individual.age + 1,
                           signature=individual.signature)
        for _attr in ('_seed_source', '_seed_parent_sigs'):
            if hasattr(individual, _attr):
                setattr(child, _attr, getattr(individual, _attr))
        return child
