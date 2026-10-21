"""
factor/v6/hardware.py — 评估硬件组装工厂
=============================================================================

[转维护] 2026-10-21：主线已移交 `factor/v61`（AST v4 原生，服务 gp/v53 + mcts/v3）。
  本模块继续可用、缺陷可修；`make_evaluator_ir`（v4 IR 路径）在 v61 转正为唯一入口
  `make_evaluator`，本层的 v3 路径保留服务 gp/v52b / mcts/v2 维护版。

[独立] 2026-08-17 factor/v6 是「纯评估硬件层」的最新架构版本：
  - 独立拥有评估硬件实现（engine/expression/fitness），不跨 factor.v5 引用，
    只依赖 core + utils.ast.v3（只读共享底层）。
  - 提供统一签名（契约3 两段式）的组装工厂：
      make_evaluator(data)  → evaluator(tree) → 面板（data 闭包）
  - 一对多注入：同一个 evaluator 可注入任何算法引擎（gp v51 / mcts v2）。

[重构] 2026-08-17 删除 make_fitness：
  fitness 类（IndustryFitness 等）本身已满足契约3 的 compute(面板)→float，
  无需工厂封装，探索脚本直接实例化注入即可；GT-Score 落地时并列新增
  GTScoreFitness 类，不必改 hardware。

与 factor/v5 的关系：
  - v5 是冻结的历史版本（评估硬件 + 搜索包装器 gp_engine/mcts_engine，不再演进）
  - v6 是评估硬件的独立副本，为唯一演进版本
"""

from .expression import FactorExpression


def make_evaluator(data):
    """evaluator(tree) → 因子面板 (T, N)，data 闭包，统一契约3 签名。

    Args:
        data: {变量名: ndarray} 字典，如 {'CLOSE': ..., 'OPEN': ...}。
            由调用方闭包，引擎不再持有 data。

    Returns:
        callable(tree) → ndarray，可直接注入 gp v51 / mcts v2 的 evaluator 参数。
    """
    def evaluator(tree):
        # [收口] 2026-09-30 平行包装类 _ExpressionFromAST 硬删除 → 基类 tree 入口
        # [调整] 2026-10-06 波一迁移：v3 AstExpression 无 from_tree 类方法
        #   （U2 迁移表「v2 独有需对账」项），等价写法 = 构造函数直接收
        #   ast.Expression（v3 spec.AstExpression.__init__ 原生支持）。
        return FactorExpression(tree).evaluate(data)
    return evaluator


def make_evaluator_ir(data, *, ranked: bool = False):
    """evaluator(tree: IR Node) → 因子面板 (T, N)，面向 **ast v4**（契约3 第一段）。

    [新增] 2026-10-08 gpv53 波二。与上方 `make_evaluator` **并存、互不影响**：
      · `make_evaluator`    收 v3 `ast.Expression`（`FactorExpression` 包一层）；
      · `make_evaluator_ir` 收 **v4 IR `Node`**（`AstExpression.tree` 就是 IR Node，
        gp/v53 的 `Individual.tree` 亦然）⇒ 直接走 v4 `eval_panel`，**零转换**。

    为什么放在 factor/v6 而不在 gp/v53 内：契约3 的"评估硬件"归属 factor 层
    （引擎零 factor 依赖），v53 只负责注入自己那份新入口，与 v52b 用
    `make_evaluator` 对称 —— 两引擎的 evaluator/fitness 装配方式因此可直接对照。

    Args:
        data: `{变量名: ndarray}`（键大小写皆可，v4 `normalize_data_keys` 会归一）。
        ranked: True → 输出 0~1 截面排名面板（等价 v3 `evaluate_ranked`），
                与 `FacEngine.backtest(panel, ...)` 的输入口径一致；False → 原值。

    注：`utils.ast.v4` 用**函数内**导入 —— `factor/v6` 是共享评估硬件，不应因
    某个新引擎而把 v4 变成它所有使用方的导入期依赖。
    """
    from utils.ast.v4 import eval_panel

    def evaluator(tree):
        return eval_panel(tree, data, ranked=ranked)
    return evaluator
