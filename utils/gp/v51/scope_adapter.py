"""
utils/gp/v51/scope_adapter.py — 范围声明适配层（契约7 §8.7：GP 侧消费）
=============================================================================
职责：把"用户声明"（ScopeSpec 或 legacy 字段）归一化为 GP 生成侧可直接消费的
      **平铺函数池**（{函数名: raw_weight}）+ **分类权重**，并提供范围摘要。

[新增] 2026-09-14 契约7（utils/search/规范架构.md §8）：
  原实现把 cs/ta/feature/signal 四类混装进 ts_weights、group 层只有 ts/math 两键，
  导致两个结构性缺陷：
    ① **分类概率不可表达**：`group_weights['ts_function']` 实为"所有非 math 函数"
       的合并池 ⇒ math 单函数中选概率 0.75% vs 非 math 0.41%（1.8 倍优待）；
    ② **白名单被两池各自过滤**：与白名单无交集的那个池静默保持全池
       （实测 allowlist={'ts_mean','ts_std'} 仍采出 22 个函数）。
  本模块把"两池"恢复为"按注册分类的一对一映射"。

[重构] 2026-09-15 一级平铺采样：
  从"两级采样"（先选分类 → 再选函数）改为"一级平铺"（所有函数在一个池里）。
  每个函数的 raw_weight = 分类权重 × 组内显式比例（无显式时 = 分类权重，不除以 n）。
  解决了"分类函数越多，每函数概率越低"的稀释问题。
"""

import logging
from typing import Dict, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)


def legacy_to_scope_spec(*, ts_weights: Optional[Mapping[str, float]],
                         math_weights: Optional[Mapping[str, float]],
                         func_allowlist: Optional[set] = None,
                         var_allowlist: Optional[set] = None,
                         explicit_pool: bool = False):
    """legacy 字段 → ScopeSpec（契约7 §8.3 两形态分工）。

    [形态选择 — 决定"变量冲突是报错还是静默剔除"]
      · **扁平式**（逐个点名）：当 `func_allowlist` 给出，或**用户显式给出权重池**
        （`explicit_pool=True`）时使用。语义 = "我点名的就是全部" ⇒ 与变量声明
        冲突时报错（两个显式之间的冲突不静默，契约7 §8.5 规则3）；
      · **分层式**（分类声明，`primitives=None` ⇒ 分类内全等权）：当用户**未声明**
        权重池（用引擎默认池）时使用。语义 = "默认范围" ⇒ 变量适配**静默剔除**
        不兼容原语（默认服从显式，契约7 §8.5 规则2）。

    [其他语义]
      · `func_allowlist` = **全集限定**：不仅"只减"，也能引入池外函数（原实现拉不进），
        权重缺省 1.0；
      · `var_allowlist` 非空 = 闭集 ⇒ 触发原则 V；`var_weights` 是软偏置，不触发；
      · 诊断/评价类由 resolve_scope 的黑名单统一剔除（不在此处判断）。
    """
    from utils.ast.constraints import CategoryScope, PrimitiveScope, ScopeSpec

    items: Dict[str, float] = {}
    for f, w in (ts_weights or {}).items():
        items[str(f).lower()] = float(w)
    for f, w in (math_weights or {}).items():
        items[str(f).lower()] = float(w)

    variables = None
    if var_allowlist:
        variables = PrimitiveScope({str(v).upper(): 1.0 for v in var_allowlist})

    if func_allowlist or explicit_pool:
        # ── 扁平式：显式点名 ──
        from utils.ast.v2.registry import FUNC_REGISTRY
        if func_allowlist:
            allowed = {str(f).lower() for f in func_allowlist}
            items = {f: w for f, w in items.items() if f in allowed}
            for f in sorted(allowed):        # 契约7 §8.3：白名单可引入池外函数
                if f not in items and f in FUNC_REGISTRY:
                    items[f] = 1.0
        return ScopeSpec(primitives_flat=PrimitiveScope(items), variables=variables)

    # ── 分层式：分类声明（该分类全部原语等权，非"显式聚焦"）──
    # [历史包袱] 兜底 category='math' 为旧技术分类名的 fallback；
    #   2026-09-14 分类换代后注册表已使用 8 场景分类，此 fallback 不可达
    #   （池内函数均来自注册表，必带合法场景分类）。
    from utils.ast.v2.registry import FUNC_REGISTRY
    cat_sum: Dict[str, float] = {}
    for f, w in items.items():
        spec = FUNC_REGISTRY.get(f)
        cat = getattr(spec, 'category', 'math') if spec is not None else 'math'
        cat_sum[cat] = cat_sum.get(cat, 0.0) + float(w)
    categories = {cat: CategoryScope(weight=w) for cat, w in cat_sum.items()}
    return ScopeSpec(categories=categories, variables=variables)


def scope_to_category_pools(resolved) -> Tuple[Dict[str, Dict[str, float]], Dict[str, float]]:
    """ResolvedScope → (分类池, 分类权重)。

    [已弃用] 2026-09-15 改为一级平铺采样。保留供报告/调试使用。
    分类池   : {分类: {原语: 分类内归一化权重}}
    分类权重 : {分类: 归一化权重}（形状层之下、分类之间的分布）
    """
    pools: Dict[str, Dict[str, float]] = {}
    for cat, funcs in resolved.by_category.items():
        wmap = resolved.primitive_weights.get(cat, {})
        n = max(len(funcs), 1)
        pools[cat] = {f: float(wmap.get(f, 1.0 / n)) for f in funcs}
    return pools, dict(resolved.category_weights)


def to_flat_pool(resolved) -> Tuple[Dict[str, float], Dict[str, float]]:
    """ResolvedScope → (平铺函数池, 分类权重)。

    一级采样：所有函数在一个池里，每个函数的 raw_weight = 分类权重
    × 组内显式比例（无显式时 = 1）。不做 1/n 稀释。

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


# [删除] 2026-09-14 describe_config / category_pool_weights / pool_of：
#   三个便捷包装均无调用方（死代码）。替代：
#     · 范围摘要 → `cfg.resolved_scope.summary()` 或 constraints.describe_scope(...)
#     · 分类池/权重 → `cfg.category_pools` / `cfg.resolved_category_weights`
