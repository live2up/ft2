# -*- coding: utf-8 -*-
"""
utils/search/sampling.py — 通用采样层 SampleSpace（v4 事实 + rng → IR）
=============================================================================
[迁移] 2026-10-22 C 方案（v4 最小核 + search 适配层，用户拍板）：
  自 `utils/ast/v4/space.py` 整体迁入（原文件删除）。这是对 2026-10-08
  **D7 改写的再翻转**（当时拍板采样落 v4 内；C 方案按"搜索语义归 search 层"
  归位）。**模块搬家不改逻辑**：rng 消耗顺序基线不变（见下），同 seed 逐位复现
  由 gp/v53 回归套件（35 项）锁定。

[依赖形态] 本模块是 **ast 适配层**，顶层 import `utils.ast.v4` 契约面是本职
  （区别于 seeds.py 等纯格式层的零引擎纪律——红线测试只守护后者粒度）。

── 版本切点（rng 基线，沿用 v4 space.py 原断代声明）────────────────────
  采样器的 **rng 消耗顺序** = v4 基线（2026-10-08 拍板，不与任何旧引擎
  同 seed 逐位复现挂钩）：

    sample_call(name, rng, subtree) 的 rng 消耗顺序（**固定，改动即破坏性变更**）：
      ① `data_vars` 固定变量：不耗 rng；
      ② 数据位（无 data_vars 时）：按位序逐个调 `subtree()`（其内部消耗由回调决定）；
      ③ 标量槽：按 `spec.slots` 槽序，每槽一次采样（enum→choice / pool→choice
         / int→randint / float→uniform）。
    `sample_function` 单独消耗一次（`randrange` 或 `choices`）；`resample_slot`
    只消耗该槽的一次（其他槽不动、不耗 rng）。

── 边界 ─────────────────────────────────────────────────────────────────
  本层**默认不做范围解析**（`ScopeSpec → 函数名+权重` 是 `search/scope.py`）、
  不做形状层权重、不做深度预算；只按"调用方给定的函数名集合（+可选权重）
  + 可选变量闭集"产出 IR。
  [新增] 2026-10-22 v3.5：`SampleSpace.from_scope()` 是**声明入口** ——
  吃 `weights/scope/variables`，内部委托 `search/scope` 完成解析；
  现有 `SampleSpace(flat_pool)` 构造保持"已解析产物"语义不变。
"""
from __future__ import annotations

from typing import Any, List, Mapping, Optional, Tuple, Union

from utils.ast.v4 import (Call, Const, Node, ScopeError, ScopeFacts, Slot,
                          make_const, make_var, py_scalar)

__all__ = ['SampleSpace', 'slot_const']

# ── 采样缺省域（与 v3 `_sample_slot` 逐值同口径；不写死在文档里，只在此处成常量）──
_DEFAULT_INT_LO = 1
_DEFAULT_INT_HI = 60
_DEFAULT_FLOAT_LO = 0.0
_DEFAULT_FLOAT_HI = 1.0


def slot_const(slot: Slot, value) -> Const:
    """标量值 → IR 常量节点（按槽类型）。

    enum 槽直接 `Const(value=v)` 保留原值类型（bool/str），int/float 槽才走
    `make_const(value, kind=slot.kind)`（make_const 走 `float(value)`，遇 enum
    槽的 str 值会抛 ValueError）。
    """
    if slot.kind == 'enum':
        # enum 值原样存（bool/str），但先把 numpy 标量归一为 Python 原生标量
        # （Const 构造期亦有同一道归一，此处双保险）。
        return Const(value=py_scalar(value))
    return make_const(value, kind=slot.kind)


class SampleSpace:
    """由声明编译的**采样空间**（v4 IR 原生；事实半边复用 `ScopeFacts`）。

    [定位] 事实由 `ScopeFacts` 承担（可复用外部已建实例，避免重复读注册表）；
    本类只补"按声明产合法实参"的采样半边。

    Args:
        functions: 允许的原语/宏名。
            · `Mapping[str, float]` → 键为函数名、值为**默认采样权重**
              （引擎的范围解析产物 `flat_pool` 直接可用）；
            · `Iterable[str]` → 仅函数名集（等权）；
            · `None` → 全部已注册函数（默认排除 diagnostic），仅当 `facts` 为 None。
        variables: 变量闭集（前缀或精确名）；None = 全部已注册变量。
        facts: 可选的**已建事实面**（`ScopeFacts`）。给出时以它为准，
            `functions` 仅作权重来源与一致性交叉检查（越界即 `ScopeError`），
            `variables`/`allow_diagnostics` 被忽略（避免两处口径分叉）。
        allow_diagnostics: True 时 diagnostic 类进入函数集（显式聚焦才用）。

    Examples:
        >>> sp = SampleSpace({'ts_rank': 3.0, 'ts_mean': 1.0},
        ...                  variables={'CLOSE', 'AMOUNT'})
        >>> import random
        ...  # 造一棵完整调用（数据位用回调注入深度策略）
        >>> call = sp.build_call('ts_rank', random.Random(0),
        ...                      subtree=lambda: make_var('CLOSE'))
        >>> call.name, len(call.args)
        ('ts_rank', 2)
    """

    def __init__(self, functions: Union[Mapping, Iterable, None] = None, *,
                 variables: Optional[set] = None,
                 facts: Optional[ScopeFacts] = None,
                 allow_diagnostics: bool = False):
        # [接口规范] 2026-10-22 v3.5：facts 已给时 variables/allow_diagnostics
        #   一律显式拒绝，不再"docstring 约定、代码静默忽略"。
        if facts is not None and variables is not None:
            raise ValueError(
                "SampleSpace: facts 与 variables 不能同时给（facts 已含变量闭集）")
        if facts is not None and allow_diagnostics:
            raise ValueError(
                "SampleSpace: facts 与 allow_diagnostics 不能同时给（事实面已定型）")
        # ── 权重来源：Mapping 形态时提取为默认权重（Iterable/None 则等权）──
        weights: Optional[dict] = None
        if isinstance(functions, Mapping):
            weights = {str(k): float(v) for k, v in functions.items()}
            func_set: Optional[set] = set(weights)
        elif functions is not None:
            func_set = {str(n) for n in functions}
        else:
            func_set = None

        if facts is None:
            self.facts = ScopeFacts(
                functions=func_set, variables=variables,
                allow_diagnostics=allow_diagnostics)
        else:
            self.facts = facts
            if func_set is not None:
                # [调整] 2026-10-28 双向契约：集合枚举走 names()（原直取 .functions）。
                extra = func_set - set(facts.names())
                if extra:
                    raise ScopeError(
                        f"SampleSpace 函数集越出给定事实面 ScopeFacts: "
                        f"{sorted(extra)}（事实面与函数集必须同源）")
        self._weights = weights
        # [新增] 2026-10-22 v3.5：解析产物 —— 只有 from_scope() 会赋值；
        #   直接构造（已解析 flat_pool）时保持 None，不造空 ResolvedScope。
        self.resolved: Optional[Any] = None
        self.category_weights: Optional[dict] = None

    # ════════════════════════════════════════════════════════════════════════
    # 事实查询（委托 ScopeFacts —— 事实半边不重复实现）
    # ════════════════════════════════════════════════════════════════════════

    @property
    def function_names(self) -> Tuple[str, ...]:
        """范围内函数名（排序快照；不写死数量）。"""
        # [调整] 2026-10-28 双向契约：委托事实面 names()（原直取 .functions）。
        return self.facts.names()

    @property
    def function_weights(self) -> Optional[Mapping[str, float]]:
        """带权重的函数池（等价 GP 的 `_flat_pool`）；等权/直接传集合时为 None。

        命名说明：不用 `functions` —— 该词在 v4 已被 `ScopeFacts.functions`
        （name → FuncSpec 声明对象表）占用，避免语义冲突。
        """
        return dict(self._weights) if self._weights is not None else None

    @classmethod
    def from_scope(cls, *, weights=None, scope=None, variables=None,
                   blacklist=(), auto_narrow: bool = False,
                   sources=None, allow_diagnostics: bool = False) -> 'SampleSpace':
        """从**声明**构造采样空间（唯一装配入口，2026-10-22 v3.5）。

        Args:
            weights: 组语法声明（`weights_to_scope_spec` 的语法）；与 scope 二选一。
            scope: 显式 `ScopeSpec`；与 weights 二选一。两者皆空 = 默认范围。
            variables: 候选变量闭集（set/list/dict/PrimitiveScope）。
                **必须在 resolve 前进入 ScopeSpec** —— 否则只约束 facts、
                不裁函数池（实测 default 87→CLOSE 80）。None = 不限制；
                空集 → ValueError（不静默放宽为全部）。
            blacklist: 原语黑名单；scope 路径合并进 `scope.blacklist`。
            auto_narrow: 传给 `resolve_scope` 的变量闭集自动收窄。
            sources: 默认 `v4_sources()`；`v3_sources()` 仅测试用（版本独立）。
            allow_diagnostics: 默认范围/事实面是否纳入 diagnostic 类。

        Returns:
            SampleSpace：另带 `.resolved`（ResolvedScope）与 `.category_weights`。
        """
        from dataclasses import replace

        from .scope import (resolve_scope, variables_scope,
                            weights_to_scope_spec)
        from .scope_adapter import default_scope_spec, to_flat_pool, v4_sources

        sources = sources or v4_sources()

        if weights is not None and scope is not None:
            raise ValueError('SampleSpace.from_scope: weights 与 scope 只能二选一')
        if variables is not None:
            # v3.7：空闭集一律显式拒绝（set() 与空 PrimitiveScope 同罪，
            #   否则会被静默当成"不限制"，把变量边界放宽为全部）。
            if getattr(variables, 'is_empty', False) or not variables:
                raise ValueError(
                    'SampleSpace.from_scope: variables 不能为空闭集；'
                    '不限制请传 None')

        var_scope = (variables_scope(variables, is_valid_var=sources.is_valid_var)
                     if variables is not None else None)

        if weights is not None:
            spec = weights_to_scope_spec(weights, variables=var_scope,
                                         blacklist=blacklist, sources=sources)
        elif scope is not None:
            spec = scope
            if var_scope is not None:
                cur = spec.variables
                if cur is None or cur.is_empty:
                    spec = replace(spec, variables=var_scope)
                elif set(cur.names()) != set(var_scope.names()):
                    raise ValueError(
                        'SampleSpace.from_scope: scope.variables 与 variables '
                        '冲突，请只声明一处')
            if blacklist:
                spec = replace(spec, blacklist=frozenset(
                    set(spec.blacklist or ()) | set(blacklist)))
        else:
            spec = default_scope_spec(allow_diagnostics=allow_diagnostics)
            if var_scope is not None:
                spec = replace(spec, variables=var_scope)
            if blacklist:
                # v3.7：默认池的 blacklist 是 SYNONYM_PAIRS（linearreg/wma 的
                #   同义去重），用户 blacklist 必须**并集**而不是覆盖。
                spec = replace(spec, blacklist=frozenset(
                    set(spec.blacklist or ()) | set(blacklist)))

        resolved = resolve_scope(spec, sources=sources, auto_narrow=auto_narrow)
        flat_pool, cw = to_flat_pool(resolved)

        effective_var = (tuple(resolved.variables)
                         or (tuple(var_scope.names()) if var_scope is not None else ())
                         or None)
        facts = ScopeFacts(functions=set(flat_pool), variables=effective_var,
                           allow_diagnostics=allow_diagnostics)

        space = cls(flat_pool, facts=facts)
        space.resolved = resolved
        space.category_weights = dict(cw)
        return space

    # [调整] 2026-10-28 双向契约：成员判定委托 facts.has()。
    def __contains__(self, name: str) -> bool:
        return self.facts.has(name)

    def __len__(self) -> int:
        # [调整] 2026-10-28 双向契约：计数经 names()（原直取 .functions）。
        return len(self.facts.names())

    # [调整] 2026-10-28 双向契约：改经 facts.spec_of()（原直取 .functions.get）；
    #   保留本层错误消息（"不在采样空间内"）以区分上下文，事实面抛的是
    #   "不在范围内"。
    def _spec(self, name: str):
        try:
            return self.facts.spec_of(name)
        except ScopeError:
            raise ScopeError(f"函数 '{name}' 不在采样空间内")

    def arity(self, name: str) -> Tuple[int, int]:
        """(n_min, n_max)——严格口径下二者恒等于 `n_args`。"""
        return self.facts.arity(name)

    def slots(self, name: str) -> Tuple[Slot, ...]:
        """标量槽声明序列（采样侧按它决定常量类型）。"""
        return self.facts.slots(name)

    def data_args(self, name: str) -> int:
        """数据实参数（委托 `ScopeFacts`）。"""
        return self.facts.data_args(name)

    def siblings(self, name: str, *, exclude_self: bool = True) -> tuple:
        """同元数函数（换函数用）：范围内 arity 相同者，按名排序。"""
        return self.facts.siblings(name, exclude_self=exclude_self)

    def check_call(self, name: str, n_args: int) -> None:
        """实参个数闸（越界抛 `ScopeError`）。"""
        self.facts.check_call(name, n_args)

    # ════════════════════════════════════════════════════════════════════════
    # 采样出口（rng 顺序 = v4 基线，见模块 docstring 版本切点）
    # ════════════════════════════════════════════════════════════════════════

    @staticmethod
    def _sample_slot(spec, slot_idx: int, rng):
        """按槽声明产出一个**类型与值域都合法**的参数值（第 0 层过滤）。

        口径（与 v3 `SearchSpace._sample_slot` 逐值同）：
          · `enum` → 从 `choices` 抽（bool/str 原值）；
          · `pool` → 从池里抽（int 池出 int、float 池出 float）；
          · 否则 int 槽 → `randint(lo, hi)`（lo 默认 1、无上界用 60）；
          · 否则 float 槽 → `uniform(lo, hi)`（缺省 0~1）。
        """
        slot = spec.slots[slot_idx]
        # [修复] 2026-10-21 A3：`rng.choice` 在 numpy Generator 下返回 numpy 标量
        #   （np.bool_ / np.str_ / np.int64），违反本方法"Python 类型严格按槽类型"
        #   的承诺，并会打印出不可回收的表达式串 ⇒ 统一归一。
        if slot.kind == 'enum':
            return py_scalar(rng.choice(list(slot.choices or ())))
        if slot.pool:
            return py_scalar(rng.choice(list(slot.pool)))
        if slot.kind == 'int':
            lo = _DEFAULT_INT_LO if slot.min is None else int(slot.min)
            hi = _DEFAULT_INT_HI if slot.max is None else int(slot.max)
            return rng.randint(lo, hi) if hi > lo else lo
        lo = _DEFAULT_FLOAT_LO if slot.min is None else slot.min
        hi = _DEFAULT_FLOAT_HI if slot.max is None else slot.max
        return rng.uniform(lo, hi) if hi > lo else lo

    def sample_params(self, name: str, rng) -> list:
        """按声明采样**全部**标量槽 → 原值列表（槽序 = `spec.slots` 序）。

        返回值 Python 类型严格按槽类型：int 槽 → `int`，float 槽 → `float`，
        enum 槽 → choices 原值（bool/str）。可直接喂 `slot_const` 造合法常量。
        """
        spec = self._spec(name)
        return [self._sample_slot(spec, i, rng) for i in range(len(spec.slots))]

    def resample_slot(self, name: str, slot_idx: int, rng):
        """重采样**单个**标量槽（参数变异用）：其他槽不动、不耗 rng。"""
        spec = self._spec(name)
        if not 0 <= slot_idx < len(spec.slots):
            raise ScopeError(
                f"函数 '{name}' 无标量槽 {slot_idx}（共 {len(spec.slots)} 个: "
                f"{list(spec.slot_names)}）")
        return self._sample_slot(spec, slot_idx, rng)

    def sample_function(self, rng, *, weights: Optional[Mapping] = None) -> str:
        """按权重采一个函数名。

        weights 缺省 → 用构造期从 Mapping 提取的默认权重；仍无 → 空间内等权。
        **不消耗** `subtree` 类的额外随机数（只一次 `randrange` 或 `choices`）。
        """
        # [调整] 2026-10-28 双向契约：取有序名集走 names()（原 sorted(.functions)）。
        names = self.facts.names()
        if not names:
            raise ScopeError('采样空间为空：无任何可用原语（不变量：空间非空）')
        w = weights if weights is not None else self._weights
        if w is None:
            return names[rng.randrange(len(names))]
        wl = [max(0.0, float(w.get(n, 0.0))) for n in names]
        if sum(wl) <= 0:
            raise ScopeError('权重全为 0，无法采样函数名')
        return rng.choices(names, weights=wl, k=1)[0]

    def sample_call(self, name: str, rng, *, subtree=None) -> Tuple[Node, ...]:
        """按声明生成**实参元组**（IR 节点），rng 顺序见模块 docstring。

        subtree: 数据实参的生成回调，消费端注入深度策略
            （如 `lambda: _grow_tree(cfg, depth - 1)`）；None 且声明无 `data_vars`
            时退化为 `CLOSE` 变量（保证可运行的默认，与 v3 同）。
        """
        spec = self._spec(name)
        args: List[Node] = []
        if spec.data_vars:
            # 固定数据变量：不耗 rng
            args.extend(make_var(v) for v in spec.data_vars)
        else:
            for _ in range(spec.data_args):
                args.append(subtree() if subtree is not None else make_var('CLOSE'))
        # 标量槽：按槽序逐个采样并造**类型正确**的常量（enum 保留原值）
        for i, v in enumerate(self.sample_params(name, rng)):
            args.append(slot_const(spec.slots[i], v))
        self.check_call(name, len(args))
        return tuple(args)

    def build_call(self, name: str, rng, *, subtree=None) -> Call:
        """造一棵完整调用（函数名已定 + 实参按声明采样）→ `ir.Call`。"""
        return Call(name=name, args=self.sample_call(name, rng, subtree=subtree))
