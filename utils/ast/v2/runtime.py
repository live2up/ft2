"""
utils/ast/v2/runtime.py — 面板求值门面（消费方唯一入口）
=============================================================================
ast v2 架构总览（★ = 本文件；[N] = 层号，与调用顺序无关）

  求值链（消费方只认链首）
    消费方 factor.v6 / signals.v5 / GP / MCTS
      │ 只经顶层契约面 utils.ast.v2 import
      ▼
    [0] runtime    ★ 门面：eval_panel — 政策收口与维度路由
      ▼
    [3] resolver      编排：cs_* 嵌套解算（双路径 A/B）
      ▼
    [1] dsl           语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry      注册：FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
      ▼
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions  描述表：register 时兜底合并

=============================================================================
【一】架构结构 —— 第 [0] 层：门面
  结构位置    求值链的**唯一对外入口**；对外（消费方）零暴露内部件
  上游依赖    resolver（仅此一个文件）
  下游被依赖  factor.v6 · signals.v5 · GP v51 · MCTS v2（全部经此取值）
  同层分工    无（本层唯一文件，是架构收口的锚点）
  本层职责    把「AST → 值」的全部政策统一到一个函数，消除多路径副本
  边界与注意
    · 只做路由与政策，**不含任何原语计算**（那是 [2] functions 的事）
    · strict=False 时列内异常被下层吞成整列 NaN（批量搜索设计，靠 fitness
      兜底淘汰）；strict=True 才抛 RuntimeError（__cause__ 链原始异常）
    · 1D 路径 inf→NaN 与直调 dsl.evaluate 的"保留 inf"不同（P2-28 待拍板）
    · dsl.evaluate() 是契约面公开的 1D 底层，不是绕过门面的旁路

=============================================================================
【二】函数结构关系 —— 全文 1 个函数（单行委托）
  eval_panel(tree, data, *, ranked, strict)            L54 ← 唯一入口
       │
       └─▶ CsResolver().resolve(tree, data, ranked=ranked, strict=strict)
                   ▲
                   └── 全部实现都在 resolver；本文件只做参数转发

  门面的四项收口政策（落地位置均在 resolver，列此便于对照理解）：
    维度分流   1D 直接求值 / 2D 面板逐列（自动探测 T,N）
    NaN 政策   保留 NaN（缺失），仅 inf → NaN（WQ101）
    cs_ 派发   CsResolver（内部策略，外部禁止直接 import）
    截面排名   唯一口径 _cs_rank_core（min 竞争排名，(0,1]）
=============================================================================
[新增] 2026-09-28 架构收口（P1-N1 同源问题的根治）:
  「AST → 值」此前存在 5 条手写路径——dsl.evaluate（1D）/ dsl.eval_colwise
  （面板）/ resolver._resolve_node（cs_ 派发）/ signals rank_panel（手写
  scipy 排名 + 逐列 dropna）/ factor 1D（nan_to_num 残留）——同一套调用
  语义五处副本，三轮审核的 P1-N1/N2、P2-N19/N20 全部落于此。
  本门面收口为唯一属主:

    · 维度分流    1D 数据直接求值 / 2D 面板逐列求值（自动探测）
    · NaN 政策    保留 NaN（缺失），仅 inf → NaN（WQ101 规范）
    · cs_ 派发    CsResolver 降级为内部策略，外部不再直接 import
    · 截面排名    唯一口径 _cs_rank_core（min 竞争排名，(0,1]，全 NaN 行 → NaN）

  消费方（signals/v5 · factor/v6 · GP · MCTS）只经本入口取值。
  dsl.evaluate() 保留为单品种 1D 直接求值的公开底层；信号侧"NaN→0 表示
  无信号"属信号语义，由 signals 层自行处理，不属于求值政策。
=============================================================================
"""
import ast
from typing import Dict

import numpy as np

from .resolver import CsResolver


def eval_panel(tree: ast.Expression, data: Dict[str, np.ndarray], *,
               ranked: bool = False, strict: bool = False) -> np.ndarray:
    """面板求值唯一入口 —— 维度分流 + NaN 政策 + cs_ 派发 + 截面排名

    Args:
        tree:   parse_expression() 返回的 AST
        data:   {变量名: ndarray}；含 2D (T,N) 面板 → 面板路径，全 1D → 直接求值
                维度语义: 任一 2D 数组即定 (T,N)（取首个 2D 数组的形状）；
                混合 dict 中 1D 数组不切列、逐列原样共享——市场级/索引级变量
                与单品种全 1D 数据均可混用（[修复] 2026-09-30 契约补记：
                该语义原只活在 dsl.eval_colwise 代码里，未写入文档）
        ranked: True  → 2D 输出截面排名 (0,1]（外层 cs_rank 由最终排名替代）
                False → 输出排名前原值（cs_* 变换照常生效——旧版 evaluate()
                        遇 cs_ 逐列退化全 NaN 的陷阱由此消除）
                1D 数据无截面可排，本参数无效
        strict: True  → 某列求值失败立即抛出（带列号，调试用）
                False → 失败列置 NaN（批量搜索默认）

    Returns:
        1D 数据 → (T,) 数组; 2D 数据 → (T,N) 数组

    Examples:
        >>> vals   = eval_panel(tree, panel_dict)                # 原值
        >>> ranked = eval_panel(tree, panel_dict, ranked=True)   # 截面排名 0~1
    """
    return CsResolver().resolve(tree, data, ranked=ranked, strict=strict)
