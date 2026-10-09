# -*- coding: utf-8 -*-
"""
utils/gp/v53/scope_adapter.py — 范围解析适配（v53 原生 · 只留必要件）
=============================================================================
[新增] 2026-10-08 gpv53 波二（原生适配 ast v4）。

与 v52b `scope_adapter.py` 的差异（**抛开历史包袱**）：
  · v52b 的 `legacy_to_scope_spec` 是"legacy 字段（`ts_weights` / `math_weights` /
    `func_allowlist`）→ ScopeSpec"的兼容转换层。v53 不再支持 legacy 字段，
    范围声明只有两个入口（`TreeGenConfig.weights` 统一组语法 /
    `TreeGenConfig.scope=ScopeSpec`），故该转换器**不搬**。
  · v52b 的 `scope_to_category_pools`（两级采样视图）v52b 自身已标"已弃用"，
    同样不搬。
  · 只留 `default_scope_spec()` 与 `to_flat_pool()`。

[口径变更登记] **默认池的分布变了**：
  · v52b：默认池由 legacy 两池填充 → 每函数 raw_weight = 其分类的**函数个数**
    （分类内相等、分类间按规模加权）。
  · v53：默认 = **分类等权 → 每函数等权**（一级平铺后所有函数同权）。
  理由：v53 是断代新引擎（不要求与 v52b 同 seed 复现），等权是更可预测、
  更易解释的默认；需要精确控制时仍走 `weights` / `scope` 两个显式入口。

[纪律] 本模块只做"范围声明 → 平铺池"的机械换算，不读 ast 引擎内部件：
  `resolve_scope` 的事实源由调用方（`config.py`）从 **v4 契约面**（`ScopeFacts`）
  与 **版本中立资产**（`utils/ast/core`）注入。
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence, Tuple

__all__ = ['default_scope_spec', 'to_flat_pool']


def default_scope_spec(*, allow_diagnostics: bool = False):
    """默认范围声明：**全部可搜索分类等权**（分层式声明）。

    [设计] 形态选择（契约7 §8.3）：这里走**分层式**（只声明分类、不点名原语），
    语义 = "默认范围" ⇒ 变量不适配的原语**静默剔除**（§8.5 规则2），而不是
    报错。若走扁平式（逐一点名全部函数），语义会变成"用户点名"⇒ 与变量声明
    冲突时报错，默认场景下会误伤。

    分类成员取自 v4 事实面 `ScopeFacts`（经顶层契约面），故**不 import
    `utils/ast/v4/registry` 等内部件**。

    [新增] 2026-10-09 同义去重: 默认池排除 `core.SYNONYM_PAIRS` 的 talib 版
    （linearreg / wma —— 与自研版 ts_predict / ts_decay_linear 数值等价），
    避免 GP 对同一语义重复探索、因子库出现两种签名。**仅作用于默认池**：
    `weights` / `scope` 两个显式入口走另一条路径，不受此 blacklist 影响
    （显式声明即照用）。维护版 gp/v52b 不跟随，以保持历史实验的对照基线。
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
    """ResolvedScope → (平铺函数池, 分类权重)。（原样搬用 v52b，语义不变）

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


# [未搬] `legacy_to_scope_spec` / `scope_to_category_pools`：见模块 docstring
#   的"差异"段（v53 无 legacy 入口；两级视图已弃用）。**不留兼容别名** ——
#   一个语义一个名字，老路径没有第二条消费者（v52b 仍在，需要时照旧用它）。
