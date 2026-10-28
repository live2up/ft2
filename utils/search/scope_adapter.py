# -*- coding: utf-8 -*-
"""
utils/search/scope_adapter.py — 范围链适配层（版本锚工厂 + 装配辅助）
=============================================================================
[新增] 2026-10-22 C 方案（v4 最小核 + search 适配层，用户拍板）：

  ① **双生子合并**：gp/v53 与 mcts/v3 各自的 `scope_adapter.py`（
    default_scope_spec / to_flat_pool 逐行同构）合并到本模块，两份原文件删除。
  ② **版本锚集中**：范围链（`search/scope.py`）事实源注入化后，"事实源锚在
    哪个引擎版本"的知识集中在**本模块一处**（v4_sources / v3_sources），
    scope.py 本体不认识任何引擎。

[纪律] 包级零引擎装载：所有引擎 import 均为函数内惰性（同 failure_memory 先例），
`import utils.search` 不触发任何 ast 引擎。
"""
from __future__ import annotations

from typing import Dict, Tuple

from .scope import RegistrySources

__all__ = ['default_scope_spec', 'to_flat_pool', 'v4_sources', 'v3_sources']


def default_scope_spec(*, allow_diagnostics: bool = False):
    """默认范围声明：**全部可搜索分类等权**（分层式声明，锚 v4 事实面）。

    [设计] 形态选择（契约7 §8.3）：分层式（只声明分类、不点名原语），
    语义 = "默认范围" ⇒ 变量不适配的原语**静默剔除**（§8.5 规则2），
    而不是报错。若走扁平式（逐一点名全部函数），语义会变成"用户点名"⇒
    与变量声明冲突时报错，默认场景下会误伤。

    [同义去重] 2026-10-09：默认池排除 `core.SYNONYM_PAIRS` 的 talib 版
    （linearreg / wma —— 与自研版 ts_predict / ts_decay_linear 数值等价），
    避免同一语义被重复探索。**仅作用于默认池**：`weights` / `scope` 显式入口
    不受此 blacklist 影响。维护版 gp/v52b 不跟随（保持对照基线）。
    """
    from utils.ast.core import SYNONYM_PAIRS
    from utils.ast.v4 import ScopeFacts
    from .scope import CategoryScope, ScopeSpec

    facts = ScopeFacts(allow_diagnostics=allow_diagnostics)
    # [调整] 2026-10-28 双向契约：遍历声明走 specs()（原直取 .functions.values()）。
    categories = sorted({spec.category for _, spec in facts.specs()})
    return ScopeSpec(
        categories={cat: CategoryScope(weight=1.0) for cat in categories},
        blacklist=frozenset(SYNONYM_PAIRS))


def to_flat_pool(resolved) -> Tuple[Dict[str, float], Dict[str, float]]:
    """ResolvedScope → (平铺函数池, 分类权重)（原 gp/v53 版，语义不变）。

    一级采样：所有函数在一个池里，每个函数的 raw_weight = 分类权重
    × 组内显式比例（无显式时 = 分类权重本身，不做 1/n 稀释）。

    返回:
      flat_pool: {函数名: raw_weight}  —— 直接用于 rng.choices
      cat_weights: {分类: 归一化权重}    —— 仅供报告/调试
    """
    flat_pool: Dict[str, float] = {}
    cat_weights = dict(resolved.category_weights)

    for cat, funcs in resolved.by_category.items():
        cat_w = cat_weights.get(cat, 0.0)
        wmap = resolved.primitive_weights.get(cat, {})
        n = max(len(funcs), 1)

        # 判断是否有显式组内权重
        has_explicit = any(
            f in wmap and wmap[f] != 1.0 / n
            for f in funcs
        )

        if has_explicit:
            # 组内显式概率：按显式权重分配 category_weight 这个预算
            sum_explicit = sum(wmap[f] for f in funcs if f in wmap)
            if sum_explicit > 0:
                for f in funcs:
                    if f in wmap:
                        flat_pool[f] = cat_w * (wmap[f] / sum_explicit)
        else:
            # 无显式：每个函数权重 = 分类权重（不稀释）
            for f in funcs:
                flat_pool[f] = cat_w

    return flat_pool, cat_weights


# ============================================================
# 版本锚工厂（RegistrySources；进程内缓存一次）
# ============================================================

_V4_SOURCES_CACHE = None


def v4_sources() -> RegistrySources:
    """主力栈事实源：v4 `ScopeFacts`（读 core 声明数据）+ core 合法分类集。

    [迁移] 2026-10-22：原 gp/v53 `config._registry_sources()` 提升至此
    （mcts/v3 同需，双端共用一份缓存）。
    """
    global _V4_SOURCES_CACHE
    if _V4_SOURCES_CACHE is None:
        from utils.ast.core import VALID_FUNC_CATEGORIES
        from utils.ast.v4 import ScopeFacts, is_valid_variable
        facts = ScopeFacts(allow_diagnostics=True)
        # [调整] 2026-10-28 双向契约：整表拷贝走 specs()（原直取 dict(facts.functions)）。
        registry = dict(facts.specs())
        buckets: Dict[str, list] = {}
        for name, spec in registry.items():
            buckets.setdefault(spec.category, []).append(name)
        categories = {c: tuple(sorted(v)) for c, v in buckets.items()}
        _V4_SOURCES_CACHE = RegistrySources(
            func_registry=registry, func_categories=categories,
            valid_categories=frozenset(VALID_FUNC_CATEGORIES),
            is_valid_var=is_valid_variable)
    return _V4_SOURCES_CACHE


_V3_SOURCES_CACHE = None


def v3_sources() -> RegistrySources:
    """维护版事实源：v3 registry（gp/v52·v52b 用；惰性 import 不拖累主力栈）。"""
    global _V3_SOURCES_CACHE
    if _V3_SOURCES_CACHE is None:
        from utils.ast.v3 import (FUNC_REGISTRY, FUNC_CATEGORIES,
                                  is_valid_variable)
        from utils.ast.v3.registry import VALID_FUNC_CATEGORIES
        _V3_SOURCES_CACHE = RegistrySources(
            func_registry=FUNC_REGISTRY, func_categories=FUNC_CATEGORIES,
            valid_categories=frozenset(VALID_FUNC_CATEGORIES),
            is_valid_var=is_valid_variable)
    return _V3_SOURCES_CACHE
