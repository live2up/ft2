# -*- coding: utf-8 -*-
"""
utils/mcts/v3/ — MCTS 搜索引擎 v3（**ast v4 原生**；MCTS 主力）
=============================================================================
[新增] 2026-10-08 mcts v3：以 v2 为蓝本，**换表示层、不换搜索语义**——
  主循环（出度感知选树 → select → expand → evaluate → backprop）、
  7 动作、UCB 族、早停/最优池/相似度折扣口径全部逐项保留；
  表示/采样/验证/签名/手术换 v4 契约面。

── 版本定位（2026-10-08 用户拍板）─────────────────────────────────────
  · v3 = **MCTS 主力**（继 gp/v53 后 AST v4 的第二个原生消费端）；
  · v2 = **转维护**（对照基线与回退路径：既有调用继续可用、缺陷可修，
    不再接收新功能/新消费端）；
  · v1 = 冻结只读（复现历史成果）。

── 断代声明（照 gp/v53 处置；验收 = 自身同 seed 可复现 + 语义正确）────
  ① 查重/缓存/谱系键：v4 `canonical_key`（键形 `name(k1,k2)`；
     v2 为 surgery._canonicalize_key 的 `(Add:k1|k2)`）⇒ 跨代缓存与
     已落盘 signature 不互通；
  ② rng 消耗顺序：动作/采样按 v4 `SampleSpace` 基线
     （utils/ast/v4/AI.md §13）+ 路径枚举序，与 v2 不同；
  ③ 手术语义：纯函数 + 路径寻址（v2 = deepcopy + 就地改 +
     ast.fix_missing_locations）；
  ⇒ v3 **不与 v2 同 seed 逐位复现**；跨引擎对照走分布对照
    （多 seed 均值/最差/方差，同 gp/v53 ↔ v52b 先例）。

── 三键分工显式化（Y5 改判登记；方案 §3）────────────────────────────
  astv4方案.md §2.5 Y5 原表述"MCTS 三键并一"经实测评估**改判**为
  "三键分工显式化"（utils/ast/signature.py:17-29 明文：两种键语义不同、
  并存合理、不可互相替代——并到结构键会让缓存串味【静默算错，撞红线2】，
  并到精确键会让最优池被同构异变量刷屏）：
    · 精确键 = v4 `canonical_key`        → 缓存 / expand 查重 / 谱系签名；
    · 结构键 = v3 `tracking.structural_key`（变量匿名 + 常数舍 4 位，
      SubtreeHasher 语义 IR 化；D8=① 拍板"口径族消费侧组装"⇒ 落 v3 内、
      不进 v4 契约面；经 signature_fn / diversity / key_fn 三处注入可整体
      替换）→ 最优池去重 / 相似度折扣 / 频繁子树回避；
    · expr_str = 展示 / 日志 / 落盘，**不作任何去重键**。

── 依赖纪律 ──────────────────────────────────────────────────────────
  · 一律经 `utils.ast.v4` 顶层契约面取名（parse_expression / sites /
    get / replace / simplify / canonical_key / expr_str / SampleSpace /
    ScopeFacts / slot_const / make_var / walk / depth / node_count…）；
    范围解析经 `utils.ast.constraints`（零 ast 依赖链）+ `utils.ast.core`。
  · 唯一例外：`Hole` / `COMMUTATIVE_OPS` 自 `utils.ast.v4.ir` 子模块直取
    ——两者不在 CONTRACT_CALLS/CONTRACT_DECLS 名单，而 v4 顶层 docstring
    明示该路径 sanctioned（"被移出 __all__ 的名字仍在子模块可直接
    import（如 from utils.ast.v4.ir import Hole）"）。
  · **不依赖**：v2 引擎、`utils/ast/surgery.py` 私有名（P2-20 在 v3 侧
    结构性消失——全部走 v4 公共手术面）、`utils/ast/signature.py`（绑
    Python ast 的 SubtreeHasher 族，v3 内 IR 重建）。

── 模块分工 ──────────────────────────────────────────────────────────
  config        EngineConfig / ActionConfig（契约7 范围链 + facts/space 装配缝）
  scope_adapter default_scope_spec / to_flat_pool（范围声明 → 平铺池）
  ops           IR 位点辅助（只做构造/位点筛选，不含策略）+ 结构同构键
  node          MCTSNode（tree = v4 IR Node；is_partial 含洞标记）
  selection     UCB 族（自 v2 原样搬）+ prior_fn 先验挂点
  actions       Action/ActionSpace 协议 + ActionContext + 7 动作组件 + 注册表
  tree          MCTSTree（select/expand/backprop；expand 查重/闸/回避）
  cache         FitnessCache 协议 + SimpleFitnessCache
  tracking      BestTracker + 结构签名组件（structural_key / IR 多样性）
  monitor       SubtreeMonitor 协议 + IR 版频繁子树监控（AlphaJungle 回避）
  evaluator     EvaluationPipeline（两段式 + 缓存 + 折扣 + 含洞树分派）
  engine        MCTSEngineV3 薄编排器（SearchEngine 协议）

── 槽位 vs 参数（防未来把策略焊死回引擎；方案 §五.9）────────────────
  · `prior_fn`        = **选择策略构造参数**（PUCT/BayesianUCB 消费；
    AlphaCFG 价值网络 / AlphaPROBE 贝叶斯先验接线位），默认 None；
  · `partial_scorer`  = **引擎可选槽**（含洞树先验分；AlphaCFG 部分推导态
    接线位），默认 None ⇒ 含洞子节点跳过（不评估不回传不进池）；
  · `forest_policy`   = **引擎可替换点**（树间选树，默认 v2 出度感知）。
  三者默认均为 v2 语义 ⇒ 默认装配 = v2 搜索（方案 §五.7）。

── 2026-10-09 审核修复（用户复核后拍板）─────────────────────────────
  ① **构造期协议闸补齐**（engine._assert_protocols，照 gp/v53 形制——
     计划 §五.3 的验收项当时漏装；注入组件不满足协议 → 构造期 TypeError，
     不拖到运行期）。闸内：selection / action_space / monitor / cache /
     validator；best_tracker / diversity / archive 鸭子面不入闸（理由见
     engine.py 注释）。
  ② **validator 假槽真接线**：原先只当开关（`is not None` ⇒ 调
     `fitness.verify`），对象本身从不被调用——方案 §4.3 声称的
     "AlphaCFG L_sem → validator 槽"实际不存在。现 `_verify_pool` 直接
     调 `validator.verify(tree)`，并新增 `ValidationStrategy` 协议。
  ③ **EngineConfig 死字段接线**：`selection_mode`/`ucb_constant`/`gamma`/
     `beta`（v2 遗产，v2/v3 均不消费、配置静默不生效）接线到
     `run()` 的默认策略构造；默认值与 BayesianUCB 形参默认逐位相同
     ⇒ 默认装配行为零变化。未知 mode 显式报错。
  ④ **死字段/死配置清理**：删 `MCTSNode.expression_str`（写两次、全库
     零读取；文本以 `expression` 为唯一字段）；`similarity_threshold`/
     `top_k_similar` 标注**预留·未接线**（实现硬编码 0.8/Top-5，默认值
     已改写为真实口径 0.8/5，避免配置说谎）。
  回归 40 → 42 项（新增 d05 选择接线 / d06 协议闸）；D 组同 seed
  复现测试锁定默认装配行为零变化。

── 2026-10-10 换代丢闸修复（M3-01/02/03，AI_tez2 exp5 探针暴露）─────
  背景：v2 的深度/类型约束靠**外部注入** ConstraintManager（cm 位），
  v3 换代把该位换成 scope_facts（只查范围）⇒ 两道闸同时丢失。
  ① **M3-01 深度闸接线**：`EngineConfig.max_depth` 原系死参数（实测声明
     =2 下 86.5% 节点越界、冠军本身越界）。现 expand 验证链消费之
     （v4 `depth()` 口径叶=1，与 GP v53 同）；`None`=显式不限；默认
     维持 6。种子超深不拒但 run() 起始打印告警（其扩展子代必全灭）。
  ② **M3-02/03 类型闸新增**：v4 侧新增 `const_data_sites` 谓词
     （已注册原语/宏的数据位不得为裸 Const——求值必炸的废子），
     expand 验证链渠道无关拦截（graft 供体 Const + change_function
     同元数跨 data_args 互换两条通道同闸关闭）。实测 graft 开关间
     失败率落差 8.7× → 消除（25.2%→0.0% / 6.1%→0.5%）。
  ③ **拒绝可观测**：`MCTSTree.expand_rejects`（dup/depth/scope/type/
     avoid 五桶 Counter）——闸收紧后拒绝是静默的，无计数则"闸太紧
     掐死搜索"不可见。
  回归 42 → 44 项（新增 g04 深度闸 / g05 类型闸）；类型闸与范围闸
  独立（scope_facts=False 不关闭类型闸）。GP v53 侧同族欠债
  （`reg_predict(0.0, CLOSE, 60)` 类）可复用同一谓词清偿，未接线（另案）。

── 挂账清单（不阻塞 v3；search/llm 层议题，须单独讨论）──────────────
  ① `utils/search/diversity.py` StructuralDiversity / TreeEditDiversity
    绑 Python ast——v3 引擎内已用 IRStructuralDiversity 替代，但契约5
    层的 IR 适配（含 GP 侧）未做；
  ② `utils/search/orchestrator.py` 的 `_dedup_top` 按 expression 串去重、
    `_canonicalize_key` 直取 surgery 私有名（P2-20 同族缺口，:155）——
    涉及 GP v51/v52b 键形，动它须先过兼容性闸门；
  ③ `utils/llm` 的 IR 适配（GP 侧同样未适配）——〔2026-10-21〕llm 已**暂停开发**
    （无实际对接方），本项暂缓，不随主力栈换代推进。
  relay 混跑口径：v3 与 gp/v53 同为 v4 键形可互喂；与 v52b/v51（v3 键形）
  混跑时谱系键不互通——属已知断代，登记不修。

── 论文方法 → 组件映射 ───────────────────────────────────────────────
  8 篇核心论文（AlphaJungle / AlphaCFG / AlphaPROBE / AlphaSAGE /
  FactorEngine / GT-Score / MDL-GP / EFS）的机制全部落在槽位/组件层、
  零引擎改动，逐篇映射表见方案 §4.3（.trae/documents/mcts-v3-astv4适配方案.md）。
  GFlowNet 类"换循环"方法不走本引擎——直接消费 v4 SampleSpace（astv4
  设计初衷）；DAG 谱系 / 多岛 / 轨迹进化属编排层（archive/relay/orchestrator）。
"""

from .config import EngineConfig, ActionConfig
from .node import MCTSNode
from .tree import MCTSTree
from .selection import (SelectionStrategy, StandardUCB, BayesianUCB, PUCT,
                        create_selection)
from .actions import (Action, ActionSpace, ActionContext, DefaultActionSpace,
                      DEFAULT_ACTION_WEIGHTS,
                      ChangeParam, ChangeVariable, ChangeFunction,
                      WrapFunction, UnwrapFunction, AddCondition, Graft)
from .cache import FitnessCache, SimpleFitnessCache
from .tracking import (BestTracker, structural_key, structural_subtree_keys,
                       structural_signature, IRStructuralDiversity)
from .monitor import SubtreeMonitor, FrequentSubtreeMonitor
from .evaluator import EvaluationPipeline
from .engine import MCTSEngineV3, outdegree_weighted_forest, ValidationStrategy
# [调整] 2026-10-22 C 方案：scope_adapter 双生子合并进 search 适配层
#   （本包 scope_adapter.py 已删；此处 re-export 维持包出口形态不变）。
from utils.search.scope_adapter import default_scope_spec, to_flat_pool

__all__ = [
    # ── 引擎与配置 ──
    'MCTSEngineV3', 'EngineConfig', 'ActionConfig', 'MCTSNode', 'MCTSTree',
    'outdegree_weighted_forest',
    # ── 注入槽协议 + 默认实现（组件可替换的契约面）──
    'Action', 'ActionSpace', 'ActionContext', 'DefaultActionSpace',
    'DEFAULT_ACTION_WEIGHTS',
    'SelectionStrategy', 'StandardUCB', 'BayesianUCB', 'PUCT', 'create_selection',
    'SubtreeMonitor', 'FrequentSubtreeMonitor',
    'FitnessCache', 'SimpleFitnessCache',
    'BestTracker', 'EvaluationPipeline',
    'ValidationStrategy',
    # ── 默认动作组件（可单独替换/增删）──
    'ChangeParam', 'ChangeVariable', 'ChangeFunction',
    'WrapFunction', 'UnwrapFunction', 'AddCondition', 'Graft',
    # ── 结构签名组件（三键分工的"结构键"；D8=① 消费侧组装）──
    'structural_key', 'structural_subtree_keys', 'structural_signature',
    'IRStructuralDiversity',
    # ── 范围适配 ──
    'default_scope_spec', 'to_flat_pool',
]
