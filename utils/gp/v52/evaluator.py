"""
utils/gp/v52/evaluator.py — 评估协议 + QuickFilter + 评估编排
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
"""

from typing import Optional, Protocol
import numpy as np
import re

from utils.search import FailureCounter, FAILURE_SENTINEL

from .config import Individual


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


class Evaluator(Protocol):
    """评估器协议（两段式第一段）：tree → 因子面板。

    [重构] 2026-08-17 单段式（evaluate 直接返回 fitness）改为两段式：
    evaluator 只负责求值，打分由 Fitness.compute 承担，两者分离注入。
    对齐契约3（utils/search/evaluator.py），消除 utils→factor 反向依赖。
    [收敛] 2026-08-17 签名统一为 evaluate(tree)：data 由调用方闭包，
    对齐 mcts/v2 的 evaluator(node.tree) 形态。
    """

    def evaluate(self, tree) -> np.ndarray:
        """把 AST 树求值为因子面板 (T, N)。树非法/不可求值 → 抛异常，由编排判 -999。"""
        ...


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
                        _expr_str_fn=None) -> float:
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
        if _expr_str_fn is None:
            try:
                # [调整] 2026-10-07 波二（v52）：手术面换源 v3 `node_ops.expr_str`
                #   （等价于 v2 surgery._expr_str；同为本文件失败采样的表达式还原）。
                from utils.ast.v3 import expr_str as _es
                _expr_str_fn = _es
            except Exception:
                _expr_str_fn = lambda t: None       # noqa: E731
        try:
            expr = _expr_str_fn(individual.tree)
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
    node_count = getattr(individual, 'node_count', 0) or 0
    if node_count <= 0:
        from utils.ast.v3 import tree_node_count
        node_count = tree_node_count(individual.tree.body)
    penalty = parsimony_penalty * node_count
    return float(score * (1.0 - penalty))
