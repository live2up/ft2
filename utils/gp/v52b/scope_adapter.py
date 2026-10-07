# -*- coding: utf-8 -*-
"""utils/gp/v52b/scope_adapter.py — 范围解析适配层（契约7 §8.7：GP 侧消费）

职责：把"已解析好的范围"（ResolvedScope）换算为 GP 生成侧可直接消费的
      **平铺函数池**（{函数名: raw_weight}），以及给出裸 `TreeGenConfig()`
      的**默认范围声明**。

[删除] 2026-10-08（用户拍板"减少 v52b 历史包袱"）：
  · `legacy_to_scope_spec`（legacy 字段 `ts_weights`/`math_weights`/`func_allowlist`
    → ScopeSpec 的兼容转换器）—— **零外部消费者**：全库 grep 确认 v52b 的直接
    消费脚本只有 `AI_tez/exp14/01-a`、`03-a` 两个，且都用 `weights=`；其余用
    legacy 字段的几十个项目脚本走的是 v5/v51（另一套 TreeGenConfig），与 v52b
    无关。此转换器早前在 `ft2优化方案.md` 即记为"待外部脚本迁移完成后删除"。
  · `scope_to_category_pools`（两级采样视图）—— v52b 自标"已弃用"，全库零调用。

  默认池等价性（**行为零变化的红线**）：裸 `TreeGenConfig()` 原路径是
    `legacy_to_scope_spec(ts_weights=<89 函数全等权>, ..., explicit_pool=False)`
    → 分层式：`CategoryScope(weight=n_cat)`（n_cat = 该分类函数个数）。
  现在由 `default_scope_spec()` **直接构造同一份声明**（同样分层式、同样
  `weight=n_cat`、同样 v3 事实源），保证 `flat_pool` **逐位不变** —— 对照基线
  （v52↔v52b 镜像、既有 exp14 产物）不破。快照逐位对拍：`tmp/v52b_scope_snapshot.py`。
"""
from __future__ import annotations

from typing import Dict, Tuple

__all__ = ['default_scope_spec', 'to_flat_pool']

# 默认池遍历范围：只含 8 个"可搜索"分类（排除 diagnostic 隔离类）。
# 与原 `config.get_full_default_weights` 的 `_SEARCHABLE_GROUPS` 同源。
_SEARCHABLE_GROUPS: tuple = (
    'trend', 'momentum', 'volatility', 'location',
    'relation', 'stats', 'math', 'cross_section',
)


def default_scope_spec(var_allowlist=None):
    """裸 `TreeGenConfig()` 的默认范围声明（**行为等价**于被删的 legacy 默认路径）。

    分层式：`categories={cat: CategoryScope(weight=n_cat)}`（n_cat = 该分类下
    函数个数），与原 `legacy_to_scope_spec(全等权池, explicit_pool=False)` 的
    `cat_sum[cat] += 1.0` 逐位一致 ⇒ `resolve_scope` 产出的 `flat_pool` 不变。

    变量闭集 `var_allowlist` 的语义沿用原路径（`PrimitiveScope({v: 1.0})`）。

    事实源 = **v3**（v52b 现状即如此；不借 v53 的 v4 版——那是另一条断代分支，
    借进来反而引入跨代键形差异）。
    """
    from utils.ast.constraints import CategoryScope, PrimitiveScope, ScopeSpec
    from utils.ast.v3 import FUNC_REGISTRY, FUNC_CATEGORIES

    cat_n: Dict[str, float] = {}
    seen = set()
    for group in _SEARCHABLE_GROUPS:
        for name in FUNC_CATEGORIES.get(group, ()):
            if name in seen:
                continue
            seen.add(name)
            spec = FUNC_REGISTRY.get(name)
            cat = getattr(spec, 'category', 'math') if spec is not None else 'math'
            cat_n[cat] = cat_n.get(cat, 0.0) + 1.0

    variables = None
    if var_allowlist:
        variables = PrimitiveScope({str(v).upper(): 1.0 for v in var_allowlist})

    return ScopeSpec(
        categories={cat: CategoryScope(weight=n) for cat, n in cat_n.items()},
        variables=variables)


def to_flat_pool(resolved) -> Tuple[Dict[str, float], Dict[str, float]]:
    """ResolvedScope → (平铺函数池, 分类权重)。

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
