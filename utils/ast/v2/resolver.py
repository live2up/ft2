"""
utils/ast/v2/resolver.py — 编排层（cs_* 截面函数嵌套解算）
=============================================================================
ast v2 架构总览（★ = 本文件；[N] = 层号，与调用顺序无关）

  求值链（消费方只认链首）
    消费方 factor.v6 / signals.v5 / GP / MCTS
      │ 只经顶层契约面 utils.ast.v2 import
      ▼
    [0] runtime        门面：eval_panel — 政策收口与维度路由
      ▼
    [3] resolver    ★  编排：cs_* 嵌套解算（双路径 A/B）
      ▼
    [1] dsl           语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry      注册：FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
      ▼
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
                      ⚠ 本层的两个私有谓词被 spec 反向引用（P2-27 待清理）
    [2] descriptions  描述表：register 时兜底合并

=============================================================================
【一】架构结构 —— 第 [3] 层：编排
  结构位置    求值链中段，门面与语法层之间；把 cs_* 的 2D 面板语义插进表达式
  上游依赖  registry（FUNC_REGISTRY 查 cs_*）· dsl（evaluate / eval_colwise /
              cross_sectional_rank / _eval_call_args / normalize_data_keys）
  下游被依赖  runtime（**唯一**调用方）· spec（反向引用两个私有 AST 谓词）
  同层分工    无（本层唯一文件）
  本层职责    ts_* 只能在 1D 列上算、cs_* 需要整块 2D 面板 —— 本层在 **AST 层**
              把两种语义缝起来，使混写表达式（如 cs_rank(ts_delta(cs_rank(A),5))）
              各自用对的维度求值
  边界与注意
    · 本层是**求值策略**，不加原语实现；外部禁止直接 import（须经 runtime 门面）
    · 状态挂实例（_counter/_T/_N/_strict）且 resolve() 重置 ⇒ 不可重入
    · 路径 B 每次求值 deepcopy 整棵树（性能注记非缺陷）

=============================================================================
【二】函数结构关系 —— 1 个主入口（双路径）+ 1 个访问器 + 5 个谓词
  CsResolver.resolve(tree, data, *, ranked, strict)        L96 ← 唯一入口
       │
       ├─ _normalize_data(data)                    L157 → dsl.normalize_data_keys
       │                                            + 探测 (T,N) 存 self._T/_N
       ├─[N==0] 1D 捷径 ──▶ dsl.evaluate ──▶ inf→NaN ──▶ 返回
       │
       ├─ Step0 _is_outer_cs_rank_call(tree)       L254
       │        └ ranked 模式剥掉最外层 cs_rank（最终排名将替代它）
       ├─ Step1 _has_any_cs(work_tree)             L258
       │
       ├─ 路径A（无 cs_*）──────────────────────────────
       │      dsl.eval_colwise ──▶ [ranked] dsl.cross_sectional_rank
       │
       └─ 路径B（有 cs_*）──────────────────────────────
             copy.deepcopy(tree)
                  ▼
             _CSVisitor(self, current_data).visit()   L211  NodeTransformer
                  │  generic_visit 先处理子节点 ⇒ 内层 cs_* 先替换（bottom-up）
                  └─ visit_Call → CsResolver._resolve_node      L167
                         1) dsl.eval_colwise(inner_tree)  逐列求值内层表达式
                         2) fn = FUNC_REGISTRY[func_name]
                            fn(inner_vals, *_eval_call_args(node, skip=1))
                                            ↑ dsl：P1-N1 额外实参透传
                         3) 注入 data['_CS_RESOLVED_n']（纯 counter，不用 id()）
                         4) 返回 ast.Name 替换原 Call 节点
                  ▼
             dsl.eval_colwise(resolved_tree) ──▶ [ranked] cross_sectional_rank

  纯 AST 谓词（不求值）
    _is_cs_function L38 · _get_cs_functions L42      前缀+注册表动态发现（支持热注册）
    _is_outer_cs_rank_call L254 · _has_any_cs L258 · _has_any_cs_in_expr L267
                                                    └─ 后两个被 spec 反向引用
=============================================================================
[重构] 2026-06-22 从 factor/v4 提取到 utils/ast 公共层
"""

import ast
import copy
import numpy as np
from typing import Dict, Set, Optional

from .registry import FUNC_REGISTRY
from .dsl import (
    normalize_data_keys, evaluate, eval_colwise, cross_sectional_rank,
    _eval_call_args, DSLSecurityError,
)

# ============================================================
# 截面函数检测 — 运行时动态查询 FUNC_REGISTRY (支持热注册)
# ============================================================

def _is_cs_function(name: str) -> bool:
    """[新增] 2026-06-22 运行时动态检测: 是否为截面函数 (支持 register_function 热注册)"""
    return name.startswith('cs_') and name in FUNC_REGISTRY

def _get_cs_functions() -> Set[str]:
    """[新增] 2026-06-22 获取当前所有 cs_* 函数名 (调试用)"""
    return {name for name in FUNC_REGISTRY if name.startswith('cs_')}


# ============================================================
# CsResolver — 单遍截面函数解析器
# ============================================================

class CsResolver:
    """单遍截面函数解析器

    替代原有 while-loop 多轮迭代, 使用 ast.NodeTransformer bottom-up
    遍历实现单遍处理。所有截面函数通过注册表 CS_FUNCTIONS 管理。

    Usage:
        [收口] 2026-09-30 本类降级为 eval_panel 门面的内部策略，外部不再直接
        实例化（原示例 `from utils.ast import CsResolver` 的顶层路径已随
        契约面收口失效）。消费方一律经:

        >>> from utils.ast.v2 import eval_panel
        >>> ranked = eval_panel(tree, data, ranked=True)  # → ndarray(T,N) 0~1
    """

    def __init__(self):
        self._counter = 0
        self._T = 0
        self._N = 0
        # [修复] 2026-09-29 路径B strict 透传: resolve(strict=True) 时内层
        #   eval_colwise (_resolve_node) 此前恒 strict=False → 嵌套 cs_* 表达式
        #   在内层求值失败时静默 NaN, 调试模式失效。默认 False 兼容直调场景
        #   (regression_test 的 _inject 直接调 _resolve_node)。
        self._strict = False

    def resolve(self, tree: ast.Expression, data: Dict[str, np.ndarray], *,
                ranked: bool = True, strict: bool = False) -> np.ndarray:
        """解析 AST 中所有截面函数 → ndarray

        Args:
            ranked: True  → 截面排名 (0,1]（外层 cs_rank 剥离，由最终排名替代）
                    False → 排名前原值（cs_* 变换照常生效；外层 cs_rank 是
                            表达式的一部分，保留不剥离）
            strict: True  → 列求值失败立即抛出（带列号，调试用）
                    False → 失败列置 NaN（批量搜索默认）

        [收口] 2026-09-28 架构收口: 本方法成为 eval_panel 门面（runtime.py）
          的唯一执行路径。外部消费方一律经 utils.ast.v2.eval_panel 取值，
          不再直接实例化 CsResolver（signals/v5 · factor/v6 旧直调已迁移）。
        [修复] 2026-09-28 P2-N19 同源: ranked 参数消除 unranked 2D 求值只能
          绕行 eval_colwise 的限制——cs_* 表达式此前在该旁路上于 1D 列退化
          全 NaN（factor/v6.evaluate 的静默陷阱），现 cs_ 变换照常生效。

        流程:
          1. 规范化数据 key, 检测维度
          2. 排名模式剥离外层 cs_rank (最终排名替代)
          3. 无截面函数 → 逐列求值 (+可选截面排名)
          4. 有截面函数 → 单遍 bottom-up 替换 → 逐列求值 (+可选截面排名)
        """
        data_norm = self._normalize_data(data)
        if self._N == 0:
            # 1D 数据, 直接求值
            result = evaluate(tree, data_norm)
            # [修复] 2026-07-17 P2-E 同源: 保留 NaN (冷启动/缺失), 仅 inf→NaN,
            #        对齐 eval_colwise 的 WQ101 规范, 不再把 NaN 静默转 0 产生假信号
            return np.where(np.isinf(result), np.nan, result)

        self._counter = 0
        self._strict = strict   # [修复] 2026-09-29 路径B strict 透传 (见 __init__ 注释)

        # Step 0: 剥离外层 cs_rank (仅排名模式——最终排名已覆盖其语义;
        #         unranked 模式下外层 cs_rank 是表达式的一部分, 保留)
        is_outer_cs_rank = ranked and _is_outer_cs_rank_call(tree)
        if is_outer_cs_rank:
            work_tree = ast.Expression(body=tree.body.args[0])
        else:
            work_tree = tree

        # Step 1: 检测截面函数存在性
        if not _has_any_cs(work_tree):
            # 路径A: 无截面函数 → 逐列求值 (+可选截面排名)
            vals = eval_colwise(work_tree, data_norm, self._T, self._N, strict=strict)
            return cross_sectional_rank(vals) if ranked else vals

        # 路径B: 有截面函数 → 单遍 bottom-up 替换
        work_tree_copy = copy.deepcopy(work_tree)
        current_data = dict(data_norm)  # 注入预计算变量的数据集

        transformer = _CSVisitor(self, current_data)
        resolved_tree = transformer.visit(work_tree_copy)
        ast.fix_missing_locations(resolved_tree)

        # 最终: 逐列求值替换后的 AST + 可选截面排名
        vals = eval_colwise(resolved_tree, current_data, self._T, self._N, strict=strict)
        return cross_sectional_rank(vals) if ranked else vals

    def _normalize_data(self, data: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
        """[重构] 2026-06-22 复用 utils/ast normalize_data_keys"""
        result = normalize_data_keys(data)
        for v in result.values():
            arr = np.asarray(v, dtype=float)
            if arr.ndim == 2:
                self._T, self._N = arr.shape
                break
        return result

    def _resolve_node(self, node: ast.Call, data: Dict[str, np.ndarray]) -> ast.Name:
        """处理单个截面函数节点 → 替换为预计算变量名

        调用时机: _CSVisitor 确认 node 的子节点中已无截面函数,
        可以安全地用完整 2D 面板求值。

        步骤:
          1. 逐列求值内部表达式 → (T,N) 因子值
          2. 应用截面函数 (2D 面板上)
          3. 注入为预计算变量
          4. 返回 Name 节点替换原 Call 节点
        """
        func_name = node.func.id
        inner_tree = ast.Expression(body=node.args[0])

        # 逐列求值内部表达式 (时序函数需要 1D)
        # [修复] 2026-09-29 路径B: 透传 resolve 的 strict (原恒 False)
        inner_vals = eval_colwise(inner_tree, data, self._T, self._N,
                                  strict=self._strict)

        # 应用截面变换 — 统一从注册表获取 (cs_rank/cs_zscore/cs_scale/...)
        fn = FUNC_REGISTRY.get(func_name)
        if fn is not None:
            # [修复] 2026-09-28 P1-N1: 透传额外实参 (std/scale/use_std/q)。
            #   此前只传面板, registry 声明的 param_ranges 被静默丢弃
            #   → GP 生成的 cs_winsorize(X, 3.91) 实际按默认 4.0 评估, 搜索空间失真。
            extra_args, extra_kwargs = _eval_call_args(node, data, skip=1)
            result = np.asarray(fn(inner_vals, *extra_args, **extra_kwargs), dtype=float)
        else:
            result = inner_vals

        # 注入预计算变量
        self._counter += 1
        # [修复] 2026-07-06 移除 id(node), 用纯 counter 保证稳定唯一 (id 在对象回收后可能重复)
        var_name = f'_CS_RESOLVED_{self._counter}'
        data[var_name] = result

        return ast.Name(id=var_name, ctx=ast.Load())


# ============================================================
# _CSVisitor — AST 访问器 (bottom-up 替换)
# ============================================================

class _CSVisitor(ast.NodeTransformer):
    """Bottom-up 遍历, 在 visit_Call 中替换截面函数节点

    设计保证:
      - generic_visit 先处理子节点, 后检查当前节点
      - 处理外层 cs_rank 时, 内层 cs_rank 已被替换为 Name 节点
      - 安全检查: args 子树中无截面函数 → 可安全求值
    """

    def __init__(self, resolver: CsResolver, data: Dict[str, np.ndarray]):
        self._resolver = resolver
        self._data = data

    def visit_Call(self, node: ast.Call):
        # 1. Bottom-up: 先处理所有子节点
        node = self.generic_visit(node)

        # 2. 检查当前节点是否为截面函数
        if not (isinstance(node.func, ast.Name)
                and _is_cs_function(node.func.id)):
            return node

        # 2.5 [修复] 2026-09-29 P3-N15: cs_* 零参数 → 明确 DSLSecurityError。
        #   原实现 fall-through 到求值期, `cs_rank()` 触发 IndexError 崩溃
        #   (parse 层不拦——cs_* 是合法函数名, 缺参属调用形态错误)。
        if not node.args:
            raise DSLSecurityError(
                f"{node.func.id}() 缺少参数: 截面函数至少需要 1 个数据参数"
            )

        # 3. 安全检查: args 子树中是否还有未处理的截面函数
        if _has_any_cs_in_expr(node.args[0]):
            # 仍有嵌套截面函数未处理 → 本轮不处理, 留给下一轮
            # (在单遍 bottom-up 中不会发生, 保留为防御)
            return node

        # 4. 安全: 可以求值替换
        return self._resolver._resolve_node(node, self._data)


# ============================================================
# 辅助函数
# ============================================================

def _is_outer_cs_rank_call(tree: ast.Expression) -> bool:
    """检测最外层是否为 cs_rank 调用

    [修复] 2026-09-29 P3-N15: 加 args 非空检查——cs_rank() 无参时若判定为
      外层剥离目标, resolve 会 body.args[0] → IndexError; 现返回 False,
      交由 _CSVisitor 抛明确 DSLSecurityError。
    """
    body = tree.body
    return (isinstance(body, ast.Call)
            and isinstance(body.func, ast.Name)
            and body.func.id == 'cs_rank'
            and bool(body.args))


def _has_any_cs(tree: ast.Expression) -> bool:
    """检测 AST 中是否包含任意注册的截面函数 (运行时动态查询)"""
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and _is_cs_function(node.func.id)):
            return True
    return False


def _has_any_cs_in_expr(expr_node) -> bool:
    """检测表达式节点子树中是否包含截面函数 (不检查自身, 运行时动态查询)"""
    for node in ast.walk(expr_node):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and _is_cs_function(node.func.id)):
            return True
    return False
