"""
utils/gp/v53/evaluator.py — 评估协议 + QuickFilter + 评估编排
=============================================================================
[新增] 2026-08-10 从 v5 engine._evaluate_individual / _quick_filter 提取。
[重构] 2026-08-17 单段式评估器改为两段式注入：
  - 删除单段式 Evaluator 协议 + DefaultGPFEvaluator（残缺的 IC fallback，
    且造成 utils→factor 反向依赖）
  - Evaluator(tree) → 面板 与 Fitness.compute(面板) → float 分离注入
  - evaluate_individual() 承担评估编排（NaN/常数检查 + parsimony 惩罚）
  - 实现由调用方注入（复用 factor/v5 的 evaluator + fitness），引擎零 factor 依赖
[收敛] 2026-08-17 Evaluator 签名统一为 evaluator(tree)（data 由调用方闭包），
  对齐契约3 标准与 mcts/v2 的 evaluator(node.tree) 形态，消除 data 透传。
[新增] 2026-10-02 P2-35 / 提案 E′：求值失败**分类计数**（失败率 + 分类 +
  样本）。原实现在 5 处静默 `return -999.0`，导致「系统性失败」与「搜索质量
  差」不可区分（astv2 实测 18.5% 的生成表达式抛 numba TypingError）。
  **计数器是可选注入的**（failure_counter=None 时行为与改前**逐位一致**，
  零性能开销）；不参与任何搜索决策，不改变 fitness 数值。

[搬移] 2026-10-08 gpv53 波二：自 `gp/v52b` 搬入，**唯一改造 = 树表示换 v4 IR**：
  · `individual.tree` 现在是 v4 的 **IR `Node`**（无 `ast.Expression` 外壳）
    ⇒ 深度/节点数/打印一律取 v4 口径，去掉 v3 的 `.body` 拆壳；
  · 原实现靠**惰性 import v3**（`try/except` 兜底成 `lambda t: None`）—— 那层
    兜底会**静默吞掉**"打印失败"，使失败样本缺失而不报错（撞红线 2 的精神）。
    v53 是本引擎的 v4 原生实现，改为**顶层直接 import v4**，失败即抛。
"""

from typing import Optional, Protocol, runtime_checkable
import numpy as np
import re

from utils.search import FailureCounter, FAILURE_SENTINEL
# [新增] 2026-10-08 波二：v4 口径的表达式打印 / 节点计数（顶层导入，去掉惰性兜底）
# [调整] 2026-10-08 去 v3 参照前缀：v4 侧导入名一律直取原名（v53 是 v4 原生
#   断代引擎，版本前缀失去指代对象）。撞车处置：本模块局部 `node_count`
#   计数改名 `n_nodes`（见 evaluate_individual），故两处均可直取。
from utils.ast.v4 import expr_str, node_count

from .config import Individual


# [新增] 2026-10-07 Phase A / S1-3：补 @runtime_checkable（理由见 selection.py 同批注释）。
@runtime_checkable
class QuickFilter(Protocol):
    """快速过滤器协议：评估前快速筛掉明显无效的表达式。"""

    def accept(self, individual: Individual) -> bool:
        ...

    @property
    def name(self) -> str:
        ...


class RegexQuickFilter:
    """正则快速过滤（v5 _quick_filter 原逻辑）

    检查：窗口>=2、有变量、有函数、有括号包裹（深度>=1）。
    """

    name: str = 'regex'

    def __init__(self, min_window: int = 2):
        self.min_window = min_window

        # 危险模式：参数 1 = 无意义窗口
        self._bad_patterns = [
            re.compile(r'ts_\w+\([^)]*,\s*1\s*\)'),
            re.compile(r'ts_\w+\([^)]*,\s*0\s*\)'),
        ]

    def accept(self, individual: Individual) -> bool:
        expr = individual.expression_str

        # 必须有变量（CLOSE/OPEN/HIGH/LOW/VOLUME/AMOUNT/SHARE 等）
        if not re.search(r'[A-Z]{2,}', expr):
            return False

        # 必须包含函数调用（有括号）
        if '(' not in expr or ')' not in expr:
            return False

        # 危险模式检查
        for p in self._bad_patterns:
            if p.search(expr):
                return False

        # 深度检查：至少有一层嵌套（即 ts_xxx(..., ts_xxx(...)) 或 ts_xxx(CLOSE, ...)）
        paren_depth = 0
        has_func_call = False
        for ch in expr:
            if ch == '(':
                paren_depth += 1
                has_func_call = True
            elif ch == ')':
                paren_depth -= 1

        if paren_depth < 1 and not has_func_call:
            return False

        return True


@runtime_checkable
class Evaluator(Protocol):
    """评估器协议（两段式第一段）：tree → 因子面板。

    [重构] 2026-08-17 单段式（直接返回 fitness）改为两段式：
    evaluator 只负责求值，打分由 Fitness.compute 承担，两者分离注入。
    对齐契约3（utils/search/evaluator.py），消除 utils→factor 反向依赖。
    [收敛] 2026-08-17 签名统一为**单参形态** evaluator(tree)：data 由调用方闭包，
    对齐 mcts/v2 的 evaluator(node.tree) 形态。

    [修复] 2026-10-07 Phase A / S1-4（**方案外新增项**，S1-4 断言段实测暴露）：
      原声明是 `def evaluate(self, tree)` —— 一个**方法名**；但引擎与全部真实
      消费端一律把 evaluator 当**可调用对象**用：
        · 编排侧：`evaluate_individual` → `factor_values = evaluator(individual.tree)`
          （本文件 165 行）；
        · 工厂侧：`factor/v6/hardware.make_evaluator(data)` **返回一个函数**
          `def evaluator(tree)`（hardware.py:35-41），函数**没有** `.evaluate`；
        · 同源消费端：`utils/mcts/v2/engine.py:295`、`utils/llm/engine.py:145`
          均为 `self.evaluator(tree)`；
        · 文档侧：`utils/search/evaluator.py:14` 与 `orchestrator.py:227` 都写
          `evaluator(tree) → 面板`。
      即：**协议声明的是一个从未被任何人实现的成员**。若照协议字面写
      `class E: def evaluate(self, tree)`，引擎会在首次评估时以
      "'E' object is not callable" 炸掉 —— 失败点远离根因（协议）。
      修法选择「改协议以符合世界」，而不是「改引擎以符合协议」：
      后者要把 `make_evaluator` 的返回值从函数改成带 `.evaluate` 的对象，
      属跨 factor.v6 / mcts.v2 / utils.llm 的破兼容变更，收益为零。
      实测依据（tmp/probe_call_protocol.py）：`__call__` 可被 runtime_checkable
      校验 —— 函数 True / 只有 evaluate 的对象 False / int False。

    〔挂账·不在本方案范围〕`utils/search/evaluator.py` 的 `EvaluatorSpec`
      有同一缺陷（声明 `evaluate`），致使其 `is_evaluator(obj)` 对真实
      evaluator 返回 False。该文件属共享契约层，改动需另立议题。
    """

    def __call__(self, tree) -> np.ndarray:
        """把 AST 树求值为因子面板 (T, N)。树非法/不可求值 → 抛异常，由编排判 -999。"""
        ...


@runtime_checkable
class Fitness(Protocol):
    """适应度协议（两段式第二段）：面板 → 标量分数。

    [重构] 2026-08-17 新增。对齐契约3 FitnessSpec，实现由调用方注入
    （如 factor/v5/industry_fitness.py 的 IndustryFitness）。
    """

    def compute(self, factor_values: np.ndarray) -> float:
        """把因子面板映射为标量分数。面板无效/常数/NaN 过多 → 返回 -999.0。"""
        ...


def evaluate_individual(evaluator, fitness, individual,
                        parsimony_penalty: float = 0.001,
                        failure_counter: Optional[FailureCounter] = None,
                        # [重命名] 2026-10-08 _expr_str_fn → expr_str_fn：带"私有
                        #   下划线"却是公开可注入参数，名实矛盾；实测 v53 唯一调用方
                        #   （population）不传此参 ⇒ 改名零破坏
                        expr_str_fn=expr_str) -> float:
    """两段式评估编排（对齐 v5 _evaluate_individual 的完整链路）。

    [重构] 2026-08-17 从 DefaultGPFEvaluator 的残缺单段式迁移而来，补齐 v5 的
    完整评估链：evaluator → NaN 检查 → 常数检查 → fitness → parsimony 惩罚。
    不再 import factor/d2，实现全部由调用方注入（消除反向依赖）。
    [收敛] 2026-08-17 evaluator 签名统一为 evaluator(tree)，data 由调用方闭包。
    [新增] 2026-10-02 P2-35/E′：可选 `failure_counter` 把 5 个静默 -999.0
    分支**分类计数**。`failure_counter=None` 时行为与改前**逐位一致**。

    返回标量 fitness；任一环节失败/判负返回 FAILURE_SENTINEL（-999.0，沿用
    既有口径不改数值）。
    """
    if evaluator is None or fitness is None:
        if failure_counter is not None:
            failure_counter.record_attempt()
            failure_counter.record('missing_pipeline')
        return FAILURE_SENTINEL

    # 失败样本要留可复现的表达式；取不到就留 None（不为此增加一次 unparse 开销）
    expr = None
    if failure_counter is not None:
        failure_counter.record_attempt()
        # [调整] 2026-10-08 波二：打印器由**顶层注入的 v4 `expr_str`** 承担
        #   （默认参数已给 `expr_str`，不再惰性 import v3、不再兜底成
        #   `lambda t: None` —— 那会把"打印失败"静默变成"样本缺失"）。
        try:
            expr = expr_str_fn(individual.tree)
        except Exception:
            expr = None

    def _fail(reason, exc=None):
        if failure_counter is not None:
            failure_counter.record(reason, expr, exc=exc)
        return FAILURE_SENTINEL

    try:
        factor_values = evaluator(individual.tree)
    except Exception as e:
        return _fail('eval_exception', e)

    fv = np.asarray(factor_values, dtype=float)
    if fv.size == 0:
        return _fail('empty_panel')

    # NaN 检查：有效值占比 < 50% → 窗口过大或全停牌（对齐 v5 2026-07-20 修复）
    valid_mask = np.isfinite(fv)
    valid_ratio = valid_mask.sum() / valid_mask.size
    if valid_ratio < 0.5:
        return _fail('nan_ratio')

    # 常数检查：只看有效值区域（排除预热 NaN 干扰）
    valid_vals = fv[valid_mask]
    if np.allclose(valid_vals, valid_vals[0], atol=1e-10):
        return _fail('constant_panel')

    try:
        score = fitness.compute(factor_values)
    except Exception as e:
        return _fail('fitness_exception', e)
    if not np.isfinite(score) or score < -998.0:
        return _fail('non_finite_score')

    # parsimony 惩罚（复用 Individual.node_count，未计则现场算）
    # [调整] 2026-10-08 局部计数改名 node_count→n_nodes：模块级已直取 v4
    #   `node_count`，同名局部变量会在函数内构成遮蔽（原靠 `_v4_` 前缀规避，
    #   前缀已按"命名独立于 v3"去掉）⇒ 改名保持"导入名直取"与"局部无遮蔽"两者兼得。
    n_nodes = getattr(individual, 'node_count', 0) or 0
    if n_nodes <= 0:
        # [调整] 2026-10-08 波二：v4 `node_count` 直接吃 IR 树（v3 需 `.body` 拆壳）。
        #   注：v4 口径**不含** op/ctx 辅助节点，故同一表达式下比 v3 计数约小一半
        #   ⇒ parsimony 惩罚的绝对力度随表示变化（断代口径，已在 v4/AI.md 记）。
        n_nodes = node_count(individual.tree)
    penalty = parsimony_penalty * n_nodes
    # [修复] 2026-11-16 负分乘法缩减会奖励复杂度；正分保留原表达式逐位不变。
    if score >= 0:
        return float(score * (1.0 - penalty))
    return float(score * (1.0 + penalty))
