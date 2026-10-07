"""
utils/gp/v52b/operators.py — 遗传算子（交叉 / 变异），策略协议 + 默认实现
=============================================================================
[新增] 2026-08-10 从 v5 engine._crossover / _mutate 提取为可替换策略。
[修复] 2026-08-10 修复接口不匹配：
  - tree_gen 函数签名是 (cfg, tree, ...) 不是 (individual, config, rng, ...)
  - _subtree_crossover 不存在，需要从 engine._crossover 提取实现
交叉:
  - DefaultCrossoverOperator: 子树交换（v5 _crossover 原逻辑）
  - NoCrossover: 跳过交叉（测试用）
变异:
  - MutationPipeline: 组合多个变异算子（子树 / 参数 / 逻辑 / 条件插入）
  - 每个子算子可独立启用/禁用/调权重

注入方式：
  engine = GPEngineV52B(
      crossover=DefaultCrossoverOperator(...),
      mutation=MutationPipeline(...),
  )
"""

from typing import Protocol, List, Optional, Tuple, runtime_checkable
import copy
import ast as ast_module
import numpy as np

from .config import Individual, TreeGenConfig
from utils.ast.v3 import tree_depth, tree_node_count
from utils.ast.v3 import expr_str, replace, simplify, sites

# ── 协议 ──

# [新增] 2026-10-07 Phase A / S1-3：补 @runtime_checkable（理由见 selection.py 同批注释：
#   未标注的 Protocol 无法用于 isinstance，S1-4 的构造期断言段会直接 TypeError）。
@runtime_checkable
class CrossoverOperator(Protocol):
    """交叉算子协议"""

    def crossover(self, parent1: Individual, parent2: Individual,
                  config: TreeGenConfig, rng: np.random.Generator,
                  gen: int) -> Tuple[Optional[Individual], Optional[Individual]]:
        """返回 (child1, child2)。可能返回 (None, None) 表示跳过交叉。"""
        ...

    @property
    def name(self) -> str:
        ...


@runtime_checkable
class MutationOperator(Protocol):
    """变异算子协议"""

    def mutate(self, individual: Individual, config: TreeGenConfig,
               rng: np.random.Generator, gen: int) -> Individual:
        ...

    @property
    def name(self) -> str:
        ...


# ── 交叉实现 ──

class DefaultCrossoverOperator:
    """子树交换交叉（v5 engine._crossover 原逻辑提取）

    [修复] 2026-08-10 原 v51 试图导入不存在的 _subtree_crossover，
    现改为内联实现，直接使用 utils.ast.surgery 中的函数。

    [调整] 2026-10-07 波二（v52）：手术面换源 —— v2 时代的
      `utils/ast/surgery.py` 私有名（该文件是**跨版本共用件**，不为某一代改）
      改为 v3 的正式公共面 `utils.ast.v3`（node_ops 的 sites/replace/simplify
      + 签名/深度）；v3 未提供的算子构建器与 parent_map 在 v52b/tree_ops.py。
      语义对照：sites↔_collect_replaceable、replace↔_replace_subtree、
      simplify↔_simplify_ast、expr_str↔_expr_str、canonical_key↔_canonicalize_key
      （最后一对**须传 `.body`**：v2 版自动剥 ast.Expression 壳，v3 版不剥）。
    """

    name: str = 'subtree_swap'

    def __init__(self, max_depth: int = 6, max_tries: int = 5):
        self.max_depth = max_depth
        self.max_tries = max_tries

    def crossover(self, parent1: Individual, parent2: Individual,
                  config: TreeGenConfig, rng: np.random.Generator,
                  gen: int) -> Tuple[Optional[Individual], Optional[Individual]]:
        """子树交换：从 parent2 取子树插入 parent1 的随机位置。

        [已知限制] 2026-08-31（v5 原逻辑，暂不改行为）：child2 是 parent2 的
        深拷贝（克隆）而非对称交叉产物——parent1 被换出的原子树未回插到
        parent2，交叉的探索效率约为标准双向交换的一半。如需双向化，需先让
        replace 支持跨树节点定位（当前按对象身份 `is` 匹配）。
        """
        child_tree = copy.deepcopy(parent1.tree)
        donor_tree = parent2.tree

        candidates2_all = sites(donor_tree)
        if not candidates2_all:
            return (
                Individual(tree=child_tree, generation=max(parent1.generation, parent2.generation) + 1),
                None
            )

        for _ in range(self.max_tries):
            candidates1_all = sites(child_tree)
            if not candidates1_all:
                break
            n1 = rng.choice(len(candidates1_all))
            n2 = rng.choice(len(candidates2_all))
            n1_node = candidates1_all[n1]
            n2_node = candidates2_all[n2]
            n1_is_bool = isinstance(n1_node, (ast_module.BoolOp, ast_module.Compare))
            n2_is_bool = isinstance(n2_node, (ast_module.BoolOp, ast_module.Compare))
            if n1_is_bool != n2_is_bool:
                continue
            backup = copy.deepcopy(child_tree)
            replaced = replace(child_tree, n1_node, copy.deepcopy(n2_node))
            if not replaced:
                child_tree = backup
                continue
            ast_module.fix_missing_locations(child_tree)
            if tree_depth(child_tree.body) > self.max_depth:
                child_tree = backup
                continue
            return (
                Individual(tree=simplify(child_tree),
                           generation=max(parent1.generation, parent2.generation) + 1),
                Individual(tree=simplify(copy.deepcopy(donor_tree)),
                           generation=max(parent1.generation, parent2.generation) + 1)
            )

        return (
            Individual(tree=child_tree, generation=max(parent1.generation, parent2.generation) + 1),
            None
        )


class NoCrossover:
    """空交叉：总是返回 None（跳过交叉阶段）"""

    name: str = 'none'

    def crossover(self, parent1, parent2, config, rng, gen):
        return None, None


# ── 变异实现 ──

class MutationPipeline:
    """变异流水线：按权重选择一个子算子执行。

    对标 v5 _mutate 中的算子权重分发，但拆成独立组件。

    [修复] 2026-08-10 tree_gen 变异函数签名是 (cfg, tree, max_depth) 返回 ast.Expression，
    非 (individual, config, rng)。此处做适配：提取 individual.tree → 变异 → 构造新 Individual。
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
        ])
        self.weights /= self.weights.sum()

        self.subtree_kwargs = subtree_kwargs or {}
        self.param_kwargs = param_kwargs or {}
        self.logic_kwargs = logic_kwargs or {}
        self.insert_cond_kwargs = insert_cond_kwargs or {}

        # [新增] 2026-10-07 修复 v5→v51 迁移回归（R2）：变异产物的**深度硬上限**。
        #   为什么需要：v5/engine.py:721-728 原本是
        #     `mutate_fn(cfg, tree, max_depth=min(self.max_depth, 4))`
        #   并把产物与 `self.max_depth` 比对后决定是否放弃。组件化到 v51 后，
        #   子算子的预算被硬编码成 4/4/4/3，且引擎构造 MutationPipeline 时
        #   **不传 max_depth** ⇒ 用户设 max_depth=3 时子算子仍按 4 预算生成，
        #   产物必然越界（进而被（修复后的）守卫大量拒绝 = 变异率实质塌陷）。
        #   故 R2 必须与 R1（产物后置校验）同批修：前者保证"生得出来"，
        #   后者保证"过不了界"。
        #   None = 不启用（保持旧行为），兼容直接构造方；**引擎路径恒显式传入**
        #   （engine.py 构造处），故真实使用一律受约束。
        self.max_depth = max_depth

    def _budget(self, kwargs: dict, cap: int) -> int:
        """子算子的深度预算：显式 kwargs > 由 max_depth 推导 > 既有默认。

        推导式 `min(max_depth, cap)` 与 v5 完全一致；`cap` 对
        subtree/param/logic 取 4、对 insert_cond 取 3 —— 后者是**唯一必然
        +1 深度**的算子（把子树包进 IfExp），沿用 v51 起的更紧预算，
        不在此处叠加第二个语义变更。
        """
        if 'max_depth' in kwargs:
            return kwargs['max_depth']
        if self.max_depth is not None:
            return min(self.max_depth, cap)
        return cap

    def mutate(self, individual: Individual, config: TreeGenConfig,
               rng: np.random.Generator, gen: int) -> Individual:
        from .tree_gen import (_mutate_subtree, _mutate_param,
                                _mutate_logic, _mutate_insert_condition)

        op = rng.choice(4, p=self.weights)
        try:
            # [调整] 2026-10-07（R2）：预算改经 `_budget` 推导（显式 > min(max_depth,cap) > 默认）
            if op == 0:
                new_tree = _mutate_subtree(config, individual.tree,
                                           max_depth=self._budget(self.subtree_kwargs, 4))
            elif op == 1:
                new_tree = _mutate_param(config, individual.tree,
                                         max_depth=self._budget(self.param_kwargs, 4))
            elif op == 2:
                new_tree = _mutate_logic(config, individual.tree,
                                         max_depth=self._budget(self.logic_kwargs, 4))
            else:
                new_tree = _mutate_insert_condition(config, individual.tree,
                                                    max_depth=self._budget(self.insert_cond_kwargs, 3))
        except Exception:
            return self._clone_parent(individual)

        new_tree = simplify(new_tree)

        # [新增] 2026-10-07 修复 v5→v51 迁移回归（R1）：变异产物**后置深度校验**。
        #   v5/engine.py:721-728 原本在每次变异后比对
        #     `if ast_depth(new_tree) > self.max_depth: new_tree = deepcopy(parent)`
        #   —— 即"越界则放弃本次变异，回退父代"。组件化到 v51 时该守卫**未随迁移
        #   保留**（crossover 侧保住了，见本文件 DefaultCrossoverOperator 内的比对），
        #   后果是 max_depth 失去硬约束：`_mutate_insert_condition` 每次把子树包进
        #   一层 IfExp，深度跨代单调递增。实测（AI_tez exp14-01-a）配置 max_depth=4
        #   时冠军 depth=6；单元级 300 次采样的越界率 38/300（12.7%）。
        #   语义与 v5 一致：**放弃变异**（而非重试其他算子），回退父代克隆。
        #   为什么复用 `_clone_parent` 而不另写一套：本文件须只保留**一个**克隆语义
        #   （AGENTS.md「一个语义一个名字」）—— 异常兜底与深度拒绝都是"本次变异
        #   未能产出可用子代"，同因同果。
        if self.max_depth is not None and tree_depth(new_tree.body) > self.max_depth:
            return self._clone_parent(individual)

        return Individual(
            tree=new_tree,
            expression_str=expr_str(new_tree),
            depth=tree_depth(new_tree.body),
            node_count=tree_node_count(new_tree.body),
            generation=individual.generation + 1,
        )

    def _clone_parent(self, individual: Individual) -> Individual:
        """父代克隆（同树孪生体）—— 变异未能产出可用子代时的统一回退。

        [重构] 2026-10-07：从 `mutate()` 的 except 分支原样提取，供
        **异常兜底**与**深度拒绝**（R1）两条路径共用。
        [修复] 2026-08-31 变异失败退化为父代克隆：深拷贝父代树（避免
        与父代共享 AST 子树、被后续变异就地污染），并继承父代
        fitness/expression_str/depth/node_count/signature（不触发
        __post_init__ 重算，父代字段必已就绪）。
        说明：原注释"-999 错杀好父代/进入种群后不再重评"与调用链事实
        不符——PopulationManager.next_generation 对变异子代无条件重评
        （child.fitness = self._evaluate(child)），继承的 fitness 在引擎
        路径上会被覆盖。本修复的真实收益是"树不共享 + 派生字段免重算"，
        并保证 mutate() 契约层面不产出无效个体。
        [修复] 2026-08-31 M1+M2：失败克隆是父代的同树孪生体，按精英语义
        处理——age=parent.age+1（v5 精英 age+1 同款，区别于新子代的
        age=1，防 -999 个体借变异失败反复"复壮"稀释年龄惩罚）；并继承
        谱系元数据 is_seed/_seed_source/_seed_parent_sigs，保证失败
        路径不切断 relay/archive 的种子溯源。
        """
        child = Individual(tree=copy.deepcopy(individual.tree),
                           fitness=individual.fitness,
                           expression_str=individual.expression_str,
                           depth=individual.depth,
                           node_count=individual.node_count,
                           generation=individual.generation + 1,
                           is_seed=individual.is_seed,
                           age=individual.age + 1,
                           signature=individual.signature)
        # 非 dataclass 字段用 setattr 透传（Individual 无 _seed_* 槽位）
        for _attr in ('_seed_source', '_seed_parent_sigs'):
            if hasattr(individual, _attr):
                setattr(child, _attr, getattr(individual, _attr))
        return child
