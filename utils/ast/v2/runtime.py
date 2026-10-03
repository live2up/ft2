"""
utils/ast/v2/runtime.py — 面板求值门面（消费方唯一入口）
=============================================================================
【一、架构环节】v2 求值链（层号见括号，与层号≠调用顺序）
   消费方 factor.v6 / signals.v5 / GP / MCTS
        │  只经顶层契约面 utils.ast.v2 import
        ▼
   [0] runtime   ★本文件：eval_panel —— 四项政策收口（维度/NaN/cs_派发/排名）
        ▼
   [3] resolver      CsResolver —— cs_* 嵌套解算（双路径 A/B）
        ▼
   [1] dsl           parse_expression · evaluate(1D) · eval_colwise(2D)
        ▼
   [2] registry      FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
        ▼
   [2] functions     numba 纯计算（128 函数，无上游依赖）

   另有两层不在这条链上：spec [4]（造树/LLM 语法出口，消费 registry+dsl）
                        descriptions [2]（描述表，register 时兜底合并）

【二、本文件内的函数关系】
   eval_panel(tree, data, *, ranked, strict)        L54  ← 全文唯一函数
        │
        └─▶ CsResolver().resolve(tree, data, ranked=ranked, strict=strict)
                    ▲
                    └── 门面的全部实现都在 resolver；本文件只做**路由**。

   四项政策（在 resolver 里落地，门面只是入口）：
     维度分流  1D 直接求值 / 2D 面板逐列（自动探测 T,N）
     NaN 政策  保留 NaN（缺失），仅 inf → NaN（WQ101）
     cs_ 派发  CsResolver（内部策略，外部禁止直接 import）
     截面排名  唯一口径 _cs_rank_core（min 竞争排名，(0,1]）

【三、读代码前要知道的口径】
   1. strict=False（默认）时列内异常被 eval_colwise 吞成整列 NaN——批量搜索
      的设计（病态表达式靠 fitness 兜底淘汰，不中断搜索）；strict=True 才抛
      RuntimeError（__cause__ 链着原始异常）。
   2. 1D 路径 inf→NaN 与直接调 dsl.evaluate 的"保留 inf"不同（P2-28 待拍板：
      signals/v5 generate() 仍走 evaluate，信号侧 inf 会 ">0 判真"）。
   3. dsl.evaluate() 是契约面公开的 1D 底层，不是绕过门面的旁路。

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
