# -*- coding: utf-8 -*-
"""
utils/mcts/v3/tree.py — MCTS 树管理（ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3：v2 tree.py 的语义等价迁移（select/expand/backprop
  逐项保留）。四处表示层/验证层差异：

  · 种子解析 = `parse_expression`（v4 DSL 闸）——v2 的裸 `ast.parse`
    （tree.py:193，Y5 登记债"绕 DSL 语法闸"）随之清偿：不合 DSL 的
    种子**明确报错**，不再静默进树；
  · 查重键 = `canonical_key`（v4 键形，断代）；验证闸 =
    `ScopeFacts.violations`（白名单/闭集/arity，替代 v2 的
    ConstraintManager——那族绑 Python ast，喂 IR 静默判非法）；
  · 频繁子树回避 = `SubtreeMonitor.should_avoid`（三步合并进监控件，
    rng 消耗口径不变：不频繁不耗 rng）；
  · 动作执行经 `ActionSpace` 协议（可整体替换；v2 是模块函数直调）。

[接线] 2026-10-10（M3-01）：`max_depth` 形参自 v2 原样保留但 v2/v3 的
  expand 体内长期未消费（v2 的深度控制在外部注入的 ConstraintManager，
  换代时闸丢失）——现已在 expand 验证链接线为**表达式深度硬闸**
  （v4 `depth()` 口径，叶=1，与 GP v53 `operators.py` 的交叉/变异
  后置校验同口径）；`None` = 显式不限。注意与 `MCTSNode.depth`
  （动作层数）是两个量纲。
"""

import random
from collections import Counter
from typing import Dict, List, Optional

# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.ast.v4 import (Node, const_data_sites,
                          # [新增] 2026-10-10 M3-01：表达式深度（叶=1）——
                          #   别名以区别于 MCTSNode.depth（动作层数）
                          depth as _expr_depth,
                          expr_str, parse_expression, simplify)
from utils.search.keys import canonical_key

from .node import MCTSNode
from .actions import ActionContext, ActionSpace, DefaultActionSpace
from .config import ActionConfig
from .monitor import SubtreeMonitor


class MCTSTree:
    """MCTS 树：管理所有节点、路径、统计

    v2 变化保留：select 接受 SelectionStrategy；树内 best_node 仅作展示，
    全局最优由 engine.best_tracker 维护。
    """

    def __init__(self, root_expression: str):
        root_tree = self._parse_expression(root_expression)
        self.root = MCTSNode(
            expression=expr_str(root_tree),
            tree=root_tree,
            depth=0,
            is_seed=True,
            signature=canonical_key(root_tree),
        )
        self.all_nodes: Dict[str, MCTSNode] = {}
        self.signature_index: Dict[str, MCTSNode] = {}
        self.subtree_freq: Dict[str, int] = {}

        self.best_node: MCTSNode = self.root
        self.best_path_nodes: List[MCTSNode] = []
        self.total_evaluations: int = 0
        # [新增] 2026-10-10（M3-01/02 配套）：expand 拒绝原因计数器
        #   （dup/depth/scope/type/avoid）。动机：闸收紧后拒绝是静默的
        #   （实测深度闸拦 97.8% 候选），无计数则"闸太紧掐死搜索"不可见；
        #   纯观测设施，不影响搜索行为。
        self.expand_rejects: Counter = Counter()

        if self.root.signature:
            self.all_nodes[self.root.signature] = self.root
            self.signature_index[self.root.signature] = self.root

    # ── Step 1: Selection（策略参数注入，v2 同）──

    def select(self, selection_strategy,
               parent_visits: Optional[int] = None) -> MCTSNode:
        """从根开始按选择策略选路，直到叶节点

        Args:
          selection_strategy: SelectionStrategy（含 select_child 方法）
          parent_visits: 父访问次数（可选，用于跨树 UCB）
        """
        node = self.root
        while not node.is_leaf:
            pv = parent_visits if parent_visits is not None else node.visit_count
            best_child = selection_strategy.select_child(node.children, pv)
            if best_child is None:
                break
            node = best_child
        return node

    # ── Step 2: Expansion（v2 逻辑逐项保留；动作/验证换 v4 出口）──

    def expand(self, node: MCTSNode,
               action_config: ActionConfig,
               n_branches: int = 3,
               max_depth: Optional[int] = 6,
               scope_facts=None,            # ScopeFacts（None=不约束；v2 cm 同位）
               subtree_monitor: Optional[SubtreeMonitor] = None,
               best_pool: Optional[List[MCTSNode]] = None,
               enable_graft: bool = False,
               rng: Optional[random.Random] = None,
               action_space: Optional[ActionSpace] = None
               ) -> List[MCTSNode]:
        """扩路：采样动作 → 手术 → simplify → 查重 → 验证闸 → 频繁子树回避。

        [对齐 v2] 动作序列长 2×n_branches、逐个尝试直到取满；动作异常
        吞掉换下一个（v2 try/except 同）；查重先查 signature_index 再查
        本次 tried；闸序：查重 → **深度** → violations → **类型** → 回避
        （v2：查重 → cm → 回避；v2 的深度/类型约束靠注入 cm，2026-10-10
        接线为内建两道闸，见 M3-01/M3-02）。
        """
        if rng is None:
            rng = random.Random()
        space = action_space if action_space is not None else DefaultActionSpace()
        children: List[MCTSNode] = []
        tried_signatures: set = set()
        available = space.get_available_actions(action_config, enable_graft)
        if not available:
            return children
        if hasattr(space, 'sample_actions'):
            selected_actions = space.sample_actions(available,
                                                     n_branches * 2, rng)
        else:
            # [对齐 v2] 等权采样（自定义动作空间未提供采样出口时）
            selected_actions = [rng.choice(available)
                                for _ in range(n_branches * 2)]
        ctx = ActionContext(
            space=action_config.space,
            facts=action_config.facts,
            variables=tuple(action_config.allowed_variables),
            best_pool=tuple(best_pool or ()),
            param_windows=tuple(action_config.param_windows),
            param_thresholds=tuple(action_config.param_thresholds),
            node=node,
        )
        for action_name in selected_actions:
            if len(children) >= n_branches:
                break
            try:
                new_tree = space.apply_action(action_name, node.tree, rng, ctx)
            except Exception:
                continue
            if new_tree is None:
                continue
            # 动作侧已 simplify（Action 协议约定）；此处只做查重与闸
            sig = canonical_key(new_tree)
            if sig in self.signature_index or sig in tried_signatures:
                self.expand_rejects['dup'] += 1
                continue
            tried_signatures.add(sig)
            # [新增] 2026-10-10 深度闸（M3-01）：表达式深度（v4 depth()，
            #   叶=1）超 max_depth ⇒ 拒。与 GP v53 的交叉/变异后置校验同口径；
            #   None = 显式不限。为何放在查重后：同签名超深树在本次 expand 内
            #   只计一次拒绝，且 dedup 命中优先归因 dup。
            if max_depth is not None and _expr_depth(new_tree) > max_depth:
                self.expand_rejects['depth'] += 1
                continue
            # 验证闸（v2 cm.check 同位）：白名单 / 变量闭集 / arity
            if scope_facts is not None and scope_facts.violations(new_tree):
                self.expand_rejects['scope'] += 1
                continue
            # [新增] 2026-10-10 类型闸（M3-02/03）：已注册原语/宏的数据位
            #   不得为裸 Const（求值必炸的废子：Const → 0-D，内核要 1D）。
            #   渠道无关（graft 供体 Const、change_function 跨 data_args 互换
            #   都拦），与范围闸独立：即使 scope_facts=None 也生效；算子/ifelse
            #   的常量不在注册表，天然豁免。
            if const_data_sites(new_tree):
                self.expand_rejects['type'] += 1
                continue
            if subtree_monitor is not None \
                    and subtree_monitor.should_avoid(new_tree, rng):
                self.expand_rejects['avoid'] += 1
                continue
            child = MCTSNode(
                expression=expr_str(new_tree),
                tree=new_tree,
                parent=node,
                depth=node.depth + 1,
                generation=self.total_evaluations + len(children) + 1,
                signature=sig,
                edge=action_name,
            )
            self.all_nodes[sig] = child
            self.signature_index[sig] = child
            node.children.append(child)
            children.append(child)
        return children

    # ── Step 4: Backpropagation（v2 修复版逐行搬）──

    def backpropagate(self, node: MCTSNode, score: float,
                      train_fitness: float = -999.0,
                      valid_fitness: float = -999.0):
        """从叶节点向根反向传播更新统计

        [对齐 v2] sigmoid 先验更新（z = 2·Q 截断 ±20）+ 沿路径出度累计。
        """
        import math
        node.fitness = score
        if train_fitness > -999:
            node.train_fitness = train_fitness
        if valid_fitness > -999:
            node.valid_fitness = valid_fitness

        # 更新树内最优
        if self.best_node is None or score > self.best_node.fitness:
            self.best_node = node
            self.best_path_nodes = node.path_to_root()

        self.total_evaluations += 1

        current = node
        while current is not None:
            current.visit_count += 1
            current.total_value += score
            current.reward_history.append(score)
            if current.visit_count > 0:
                raw_q = current.q_value
                z = raw_q * 2.0
                if z > 20.0:
                    current.prior_quality = 1.0
                elif z < -20.0:
                    current.prior_quality = 0.0
                else:
                    current.prior_quality = 1.0 / (1.0 + math.exp(-z))
            if current.parent is not None:
                current.parent.outdegree += 1
            current = current.parent

    # ── 路径与查询 ──

    def best_path(self) -> List[MCTSNode]:
        if not self.best_path_nodes:
            self.best_path_nodes = self.best_node.path_to_root()
        return list(reversed(self.best_path_nodes))

    def get_node(self, signature: str) -> Optional[MCTSNode]:
        return self.signature_index.get(signature)

    def node_count(self) -> int:
        return len(self.all_nodes)

    @staticmethod
    def _parse_expression(expression: str) -> Node:
        """种子解析：v4 DSL 闸（Y5 裸 parse 债清偿——不合 DSL 明确报错）。"""
        tree = parse_expression(expression.strip())
        return simplify(tree)
