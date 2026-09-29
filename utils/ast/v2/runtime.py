"""
utils/ast/v2/runtime.py — 面板求值门面（消费方唯一入口）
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
