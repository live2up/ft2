# -*- coding: utf-8 -*-
"""
utils/mcts/v3/config.py — 引擎参数 + 动作配置（ast v4 原生）
=============================================================================
[新增] 2026-10-08 mcts v3：以 v2 config.py 为蓝本，动作空间边界语义不变，
  范围事实/采样装配换 v4 出口（ScopeFacts / SampleSpace）。

与 v2 的三处结构性差异：
  ① 新增 `facts` / `space` 两个出口 —— 生成侧（动作采样）与验证侧
     （violations 闸）共用同一份事实；验证不再走 constraints.ConstraintManager
     （那族约束器绑 Python ast，喂 IR 静默判非法 ⇒ 撞红线 2）。
  ② allowed_functions / allowed_variables 在 `__post_init__` 末尾过 v4 注册表
     闸：未注册的名字**构造期报错**（红线2：失败必须明确）。
  ③ `space` 可替换（setter）、`facts` 只读 —— "分布可换、边界刚性"，
     与 gp/v53 config.py 同一 API 形态（供将来自适应聚焦复用）。

契约7 范围链（weights / from_scope / var_allowlist）零 ast 依赖，自 v2 原样搬。
"""

import logging
import random
from dataclasses import dataclass, field
from typing import List, Set, Optional

logger = logging.getLogger(__name__)


# ============================================================
# 引擎参数（自 v2 原样搬 —— 搜索控制语义不变）
# ============================================================

@dataclass
class EngineConfig:
    """MCTS 搜索引擎参数

    所有参数均为领域无关的搜索控制参数，不含动作/变量/函数等业务配置。
    """

    # ── 迭代控制 ──
    n_iterations: int = 500          # 总迭代次数
    n_trees: int = 1                 # 并行树数（多树=多线程评估，默认单树串行）
    early_stop_rounds: int = 0       # 早停轮数（0=不停）
    # [修复] 2026-10-10（M3-01）：本字段此前是死参数（v2/v3 的 expand 均不消费，
    #   v2 的深度控制靠外部注入 ConstraintManager，换代时闸丢失——实测声明
    #   max_depth=2 下 86.5% 节点越界）。现已接线为**表达式深度**硬闸
    #   （v4 `depth()` 口径，叶=1，与 GP v53 同）；None = 显式不限。
    #   注意与 `MCTSNode.depth`（动作层数，BayesianUCB 深度折扣所用）是两个
    #   量纲，勿混。默认值维持 6（声明口径一贯是 6，此前只是未执行）。
    max_depth: Optional[int] = 6     # 最大表达式深度（None=不限）

    # ── 选择策略参数（2026-10-09 起**已接线**：run() 起始按这三个字段
    #   构造默认策略，见 engine._build_default_selection；此前是 v2 遗产
    #   死字段——配置后静默不生效）──
    selection_mode: str = 'bayesian_ucb'  # standard_ucb | bayesian_ucb | puct
    ucb_constant: float = 1.414     # UCB 探索常数（standard/bayesian 消费）
    gamma: float = 0.05             # 贝叶斯深度折扣
    beta: float = 0.01              # 贝叶斯出度折扣

    # ── 扩展参数 ──
    n_branches: int = 3             # 每次扩展生成的子节点数
    enable_graft: bool = False      # 允许嫁接动作

    # ── 最优池参数 ──
    best_pool_size: int = 20        # 全局最优池容量
    enable_diverse_pool: bool = True # 结构签名去重

    # ── 相似度折扣 ──
    enable_similarity_discount: bool = False  # AlphaCFG 相似度折扣（默认关）
    # [预留·未接线] 2026-10-09：以下两个调参旋钮暂不消费（v2 遗产字段，
    #   v2/v3 实现均硬编码"≥阈值起扣 / Top-k 冠军比对"，见
    #   evaluator.EvaluationPipeline._discount）。默认值已改写为**当前实现的
    #   真实口径**（原 0.3/1 是未接线的设计值，留着会让配置说谎）；
    #   未来接线时把这两个字段传进 EvaluationPipeline 构造即可。
    similarity_threshold: float = 0.8
    top_k_similar: int = 5

    # ── 日志 ──
    verbose: bool = True            # 打印进度
    log_every: int = 50             # 每 N 轮打印

    # ── 随机种子 ──
    seed: Optional[int] = None

    def __post_init__(self):
        if self.n_iterations < 1:
            raise ValueError("n_iterations 必须 >= 1")
        # [修复] 2026-10-10（M3-01）：None = 显式不限，须先判 None 再比较
        if self.max_depth is not None and self.max_depth < 1:
            raise ValueError("max_depth 必须 >= 1（或 None 表示不限）")
        if self.n_trees < 1:
            raise ValueError("n_trees 必须 >= 1")


# ============================================================
# 动作空间配置（契约7 范围链自 v2 原样搬；v4 事实/采样装配见 __post_init__ 尾部）
# ============================================================

@dataclass
class ActionConfig:
    """7 种局部变换的动作空间边界

    定义哪些变量/函数/参数可用，以及哪些动作允许。
    这个配置在各场景（因子/择时）中通常不同。
    """

    # 变量列表
    allowed_variables: List[str] = field(default_factory=list)
    # 函数允许集
    allowed_functions: Set[str] = field(default_factory=set)
    # 可用动作
    allowed_actions: List[str] = field(default_factory=lambda: [
        'change_param', 'change_variable', 'change_function',
        'wrap_function', 'unwrap_function', 'add_condition', 'graft',
    ])
    # 窗口参数候选
    param_windows: List[int] = field(default_factory=lambda: [5, 10, 20, 60, 120])
    # 阈值候选
    param_thresholds: List[float] = field(default_factory=lambda: [0.05, 0.1, 0.2])
    # 随机种子
    seed: Optional[int] = None

    # ── 契约7 §8.3：范围声明（与 GP TreeGenConfig 同源；MCTS 只消费集合档）──
    #   [删除] 2026-10-29 `category_weights` / `func_weights` 两个平铺字段：
    #   它们是 `weights` 组语法的第二种写法（一语义两入口）。库内库外零真实消费
    #   （grep 实测：只有本文件/测试/文档），MCTS 又只消费集合档、不消费权重 ⇒
    #   整对删除，声明统一走 `weights=`。迁移：
    #     category_weights={'trend':10}, func_weights={'trend':{'ema':3}}
    #       ⇔ weights={'trend': ({'ema':3}, 10)}
    #     func_weights={'ema':3,'dema':1}   ⇔ weights={'ema':3,'dema':1}
    #     func_weights={'ema','dema'}       ⇔ weights={'ema':1,'dema':1}
    #   （原"func_weights 分类必须 ⊆ category_weights"的严格校验随字段一并消失——
    #     组语法里分类权重由 (成员, 权重) 自带，本就不存在该错误形态。）
    weights: Optional[object] = None
    var_allowlist: Optional[Set[str]] = None

    @classmethod
    def from_scope(cls, resolved, *, variables=None,
                   allowed_actions: Optional[List[str]] = None,
                   param_windows: Optional[List[int]] = None,
                   param_thresholds: Optional[List[float]] = None,
                   seed: Optional[int] = None) -> 'ActionConfig':
        """契约7 §8.7 **集合档**：从范围解析产物（ResolvedScope）构造动作空间。

        MCTS 是"集合 + UCB"引擎，**不消费概率档**：
          · 只取候选集（`flatten_functions()`）与变量集（`ResolvedScope.variables`）；
          · 权重信息一律忽略（MCTS 的方向选择由 UCB 负责，不由配置权重决定）。
        """
        funcs = set(resolved.flatten_functions())
        if not funcs:
            raise ValueError("范围为空：无可用函数（契约7 不变量2：搜索空间不能为空）")
        vars_ = list(variables) if variables else list(resolved.variables)
        if not vars_:
            raise ValueError(
                "变量集为空：请在范围声明中用变量闭集声明，或显式传入 variables=")

        # 契约7 §8.7：未被本引擎消费的信息必须可见（不静默）
        cw = dict(getattr(resolved, 'category_weights', {}) or {})
        if len({round(v, 9) for v in cw.values()}) > 1:
            logger.info(
                "[MCTS] 范围声明含分类权重，但 MCTS 只消费集合档"
                "（方向由 UCB 决定，权重已忽略）——如需概率聚焦请用 GP 或后续扩展点")

        kw = {'allowed_functions': funcs, 'allowed_variables': vars_}
        if allowed_actions is not None:
            kw['allowed_actions'] = list(allowed_actions)
        if param_windows is not None:
            kw['param_windows'] = list(param_windows)
        if param_thresholds is not None:
            kw['param_thresholds'] = list(param_thresholds)
        if seed is not None:
            kw['seed'] = seed
        return cls(**kw)

    # [删除] 2026-10-29 方案 B：`_fields_to_weights`（原 118 行）随
    #   `category_weights` / `func_weights` 两个平铺字段一并删除。
    #   理由：这两个字段是 `weights` 组语法的第二种写法（一语义两入口），
    #   且 MCTS 只消费集合档、不消费权重 ⇒ 对 MCTS 无功能价值
    #   （库内库外零真实使用，见字段定义处的 [删除] 注释）。
    #   迁移：category_weights={'trend':10} + func_weights={'trend':{'ema':3}}
    #        ⇔ weights={'trend': ({'ema':3}, 10)}；
    #        func_weights={'ema':3,'dema':1} ⇔ weights={'ema':3,'dema':1}；
    #        func_weights={'ema','dema'}     ⇔ weights={'ema':1,'dema':1}；
    #        category_weights={'trend'}      ⇔ weights={'trend':1}。
    #   详见 astv4简化思路.md 与 utils/search/规范架构.md §8.3。

    def __post_init__(self):
        # ── 契约7：范围声明 → 集合（MCTS 只消费集合档）──
        #   [调整] 2026-10-29 方案 B：`category_weights` / `func_weights` 已删除，
        #   声明统一走 `weights=`（组语法，单入口）；"同一份声明两种写法互斥"
        #   这条报错随之失去对象，一并删除。
        has_weights = bool(self.weights)
        if has_weights and self.allowed_functions:
            raise ValueError(
                "同时声明了 allowed_functions 与范围声明（weights）——"
                "两套显式声明冲突，请二选一（声明式写法会自动展平为集合）")
        if has_weights:
            # [调整] 2026-10-22 v3.5：范围解析 + 采样空间收敛到
            #   `SampleSpace.from_scope` 单入口；variables 必须在 resolve 前
            #   进入 ScopeSpec（否则只约束 facts、不裁函数池）。
            from utils.search.sampling import SampleSpace
            from utils.search.scope_adapter import v4_sources
            sources = v4_sources()
            eff_vars = self.var_allowlist or set(self.allowed_variables)
            if not eff_vars:
                raise ValueError(
                    "allowed_variables 不能为空（请显式指定，或用范围声明/"
                    "var_allowlist）")
            self._space = SampleSpace.from_scope(
                weights=self.weights, variables=eff_vars, sources=sources)
            self._facts = self._space.facts
            self._resolved = self._space.resolved   # 供报告/一致性核对（只读产物）
            self.allowed_functions = list(self._space.function_names)
            eff = self._facts.variables
            self.allowed_variables = (
                sorted({str(v).upper() for v in eff}) if eff is not None
                else sorted({str(v).upper() for v in eff_vars}))
        elif self.var_allowlist:
            # 变量闭集自动收窄（与 GP 同一实现：公共层 narrow_by_variables）
            from utils.search.scope import narrow_by_variables
            from utils.search.scope_adapter import v4_sources
            keep, _dropped = narrow_by_variables(self.allowed_functions,
                                                 self.var_allowlist,
                                                 sources=v4_sources())
            self.allowed_functions = set(keep)
            self.allowed_variables = sorted({str(v).upper()
                                             for v in self.var_allowlist})

        if not self.allowed_variables:
            raise ValueError("allowed_variables 不能为空（请显式指定，或用范围声明/"
                             "var_allowlist）")
        if not self.allowed_functions:
            raise ValueError("allowed_functions 不能为空（请显式指定，或用 "
                             "weights 声明）")
        # 源头有序化（v2 2026-08-26 同修）：set 无序遍历依赖 PYTHONHASHSEED，
        # 统一 sorted list，从源头根治同 seed 不可复现。
        self.allowed_functions = sorted(self.allowed_functions)

        # ── [新增] 2026-10-08 v3：v4 注册表闸 + 事实面/采样空间装配 ──
        #   生成侧（动作采样）与验证侧（violations）共用同一份事实；
        #   未注册名字构造期报错（明确，不静默）。
        #   [调整] 2026-10-22 v3.5：声明路径已由 `from_scope` 建好 space/facts，
        #   此处只服务"显式 allowed_functions / 仅 var_allowlist"两条路径。
        if getattr(self, '_space', None) is None:
            from utils.ast.v4 import ScopeFacts
            from utils.search.sampling import SampleSpace
            universe = ScopeFacts(allow_diagnostics=True)
            # [调整] 2026-10-28 双向契约：集合枚举走 names()（原直取 .functions）。
            bad = sorted(set(self.allowed_functions) - set(universe.names()))
            if bad:
                raise ValueError(
                    f"allowed_functions 含 v4 注册表未收录的函数: {bad}"
                    "（请核对 utils/ast/core/declarations.py 的声明）")
            self._facts = ScopeFacts(functions=set(self.allowed_functions),
                                     variables=set(self.allowed_variables))
            self._space = SampleSpace(set(self.allowed_functions),
                                      facts=self._facts)

    # ── v3 出口：事实面（只读）+ 采样空间（可换）──

    @property
    def resolved_scope(self):
        """契约7 解析产物（仅声明式入口有值；显式集合入口为无）。"""
        return getattr(self, '_resolved', None)

    @property
    def facts(self):
        """范围事实面（ScopeFacts）：arity / slots / data_args / siblings / violations / check。

        [新增] 2026-10-08 v3：验证闸与动作事实的唯一来源 —— **不再需要**
        `constraints.ConstraintManager`（那族约束器绑 Python ast，喂 IR 静默
        判非法）。引擎一律用 `facts.violations(tree)` 做范围校验。
        """
        return self._facts

    @property
    def space(self):
        """采样空间（v4 `SampleSpace`，产出 IR；rng 基线见 utils/ast/v4/AI.md §13）。"""
        return self._space

    @space.setter
    def space(self, v) -> None:
        """分布层可换、事实层不可换（与 gp/v53 config.py 同口径）。"""
        from utils.search.sampling import SampleSpace
        if not isinstance(v, SampleSpace):
            raise TypeError(
                f'space 只接受 SampleSpace 实例，收到 {type(v).__name__}')
        self._space = v
