# -*- coding: utf-8 -*-
"""
utils/mcts/v3/scope_adapter.py — 范围解析适配（v3 原生 · 只留必要件）
=============================================================================
[新增] 2026-10-08 mcts v3。照 gp/v53 scope_adapter.py 形制搬入（该模块已是
  v4 原生、零 ast 依赖），供 experiment 装配工厂与程序化范围声明复用：
  · `default_scope_spec()` —— 默认范围（全部可搜索分类等权，分层式声明）；
  · `to_flat_pool()` —— ResolvedScope → 平铺函数池（MCTS 消费集合档，权重忽略）。

[纪律] 本模块只做"范围声明 → 平铺池"的机械换算；事实源由调用方从
  v4 契约面（ScopeFacts）与版本中立资产（utils/ast/core）注入。
"""
from __future__ import annotations

from typing import Dict, Tuple

__all__ = ['default_scope_spec', 'to_flat_pool']


def default_scope_spec(*, allow_diagnostics: bool = False):
    """默认范围声明：**全部可搜索分类等权**（分层式声明）。

    [设计] 形态选择（契约7 §8.3）：分层式（只声明分类、不点名原语），
    语义 = "默认范围" ⇒ 变量不适配的原语**静默剔除**（§8.5 规则2），
    而不是报错。分类成员取自 v4 事实面 ScopeFacts（经顶层契约面）。

    [新增] 2026-10-09 同义去重: 默认池排除 `core.SYNONYM_PAIRS` 的 talib 版
    （linearreg / wma —— 与自研版 ts_predict / ts_decay_linear 数值等价），
    避免同一语义被重复探索。**仅作用于默认池**：`weights` / `scope` 显式入口
    不受此 blacklist 影响。维护版 mcts/v2、gp/v52b 不跟随（保持对照基线）。
    """
    from utils.ast.constraints import CategoryScope, ScopeSpec
    from utils.ast.core import SYNONYM_PAIRS
    from utils.ast.v4 import ScopeFacts

    facts = ScopeFacts(allow_diagnostics=allow_diagnostics)
    categories = sorted({spec.category for spec in facts.functions.values()})
    return ScopeSpec(
        categories={cat: CategoryScope(weight=1.0) for cat in categories},
        blacklist=frozenset(SYNONYM_PAIRS))


def to_flat_pool(resolved) -> Tuple[Dict[str, float], Dict[str, float]]:
    """ResolvedScope → (平铺函数池, 分类权重)。（照 gp/v53 原样搬用，语义不变）

    一级采样：所有函数在一个池里，每个函数的 raw_weight = 分类权重
    × 组内显式比例（无显式时 = 分类权重本身，不做 1/n 稀释）。
    MCTS 默认装配不消费权重（集合档），本函数供需要概率档的装配方复用。
    """
    flat_pool: Dict[str, float] = {}
    cat_weights = dict(resolved.category_weights)

    for cat, funcs in resolved.by_category.items():
        cat_w = cat_weights.get(cat, 0.0)
        wmap = resolved.primitive_weights.get(cat, {})
        n = max(len(funcs), 1)

        has_explicit = any(
            f in wmap and wmap[f] != 1.0 / n
            for f in funcs
        )

        if has_explicit:
            sum_explicit = sum(wmap[f] for f in funcs if f in wmap)
            if sum_explicit > 0:
                for f in funcs:
                    if f in wmap:
                        flat_pool[f] = cat_w * (wmap[f] / sum_explicit)
        else:
            for f in funcs:
                flat_pool[f] = cat_w

    return flat_pool, cat_weights
