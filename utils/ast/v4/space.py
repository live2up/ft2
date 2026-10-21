# -*- coding: utf-8 -*-
"""
utils/ast/v4/space.py — 通用采样层 SampleSpace（事实 + rng → IR）
=============================================================================
[新增] 2026-10-08 gpv53 波一（用户拍板）：把 v3 `SearchSpace` 的**采样半边**
以 v4 IR 原生形态重建，落 `utils/ast/v4` 内。GP v53 与计划的 MCTS v3 共用。

── 决策偏离登记（重要，勿误读为原方案原意）──────────────────────────────
  astv4 方案原定 **D7=①**：采样策略**逐出引擎**、落 `utils/search`（配套 Y2
  "采样器直读 core 声明"）。用户 2026-10-08 拍板改为**落 v4 内**，理由是
  改动集中、上手快，且 v4 当前**零消费端**（`git grep utils.ast.v4` 无命中），
  接口可自由塑形。代价与缓解：

    · 代价：v4 的 C3「引擎零策略」口径要**重新表述** —— v4 仍**不做范围解析**
      （`ScopeSpec → 函数名+权重` 留在 `utils/ast/constraints.py`）、**不做
      形状层权重、不做深度预算**；它只按"调用方给定的函数名集合（+可选权重）
      + 可选变量闭集"产出 IR。故本层的策略含量 = "按声明产合法标量"，与
      v3 `SearchSpace` 的采样半边同档，不等于"引擎内置搜索策略"。
    · 缓解：接口做成**纯事实 + rng → IR**，不含任何 GP 专有语义（无形状权重、
      无深度策略、无范围解析），未来 MCTS v3 可直接复用（其深度策略经
      `subtree` 回调注入）。
    · 偏离登记同步落 `utils/ast/v4/AI.md` 与 `astv4方案.md`（波一 todo#3）。

── 边界（为什么不能收 ScopeSpec）───────────────────────────────────────
  v4 的硬边界 C4 = **零外依赖**（只 import `utils/ast/core` + 包内），因此本层
  **不得** import `utils/ast/constraints.py`（同级顶层件）。范围解析
  （`ScopeSpec → flat_pool`）由引擎侧调用 constraints 完成，再把结果
  （`{函数名: 权重}` 或函数名集合 + 变量闭集）传进来。

── 版本切点（断代声明，用户 2026-10-08 拍板）────────────────────────────
  采样器的 **rng 消耗顺序**在此**重新定义为 v4 基线**，不与任何旧引擎的
  同 seed 逐位复现挂钩（原方案 Y4 的"逐行对齐 `_build_call_args`"作废）：

    sample_call(name, rng, subtree) 的 rng 消耗顺序（**固定，改动即破坏性变更**）：
      ① `data_vars` 固定变量：不耗 rng；
      ② 数据位（无 data_vars 时）：按位序逐个调 `subtree()`（其内部消耗由回调决定）；
      ③ 标量槽：按 `spec.slots` 槽序，每槽一次采样（enum→choice / pool→choice
         / int→randint / float→uniform）。
    `sample_function` 单独消耗一次（`randrange` 或 `choices`）；`resample_slot`
    只消耗该槽的一次（其他槽不动、不耗 rng）。

  验收口径因此改为：**v53 自身同 seed 可复现 + 语义正确**（不再跨引擎对拍）。

── 与 v3 SearchSpace 的对照 ────────────────────────────────────────────
  | v3 SearchSpace 出口 | v4 SampleSpace | 差异 |
  |---|---|---|
  | `sample_function(rng, weights=)` | 同名 | 支持构造期给 Mapping 作默认权重 |
  | `sample_params(name, rng)` | 同名 | 返回**原值**（enum 出 bool/str），不改 |
  | `resample_slot(name, slot, rng)` | `resample_slot(name, slot_idx, rng)` | 形参差异化（v4 命名独立于 v3，2026-10-08 拍板） |
  | `slots` / `arity` / `siblings` / `check_call` | 同名 | 委托 `ScopeFacts`（事实半边） |
  | `sample_call(name, rng, subtree=)` | 同名 | 标量常量改经 `slot_const`（enum 直造 Const） |
  | `build_call(name, rng, subtree=)` | 同名 | 产出 `ir.Call`（v3 产 ast.Call） |
  另：v3 的 `violations/check`（静态扫树）留在 v4 `ScopeFacts`，本层不重复实现。
"""
from __future__ import annotations

from typing import List, Mapping, Optional, Tuple, Union

from .declarations import Slot
from .errors import ScopeError
from .facts import ScopeFacts
from .ir import Call, Const, Node, py_scalar
from .registry import make_const, make_var

__all__ = ['SampleSpace', 'slot_const']

# ── 采样缺省域（与 v3 `_sample_slot` 逐值同口径；不写死在文档里，只在此处成常量）──
_DEFAULT_INT_LO = 1
_DEFAULT_INT_HI = 60
_DEFAULT_FLOAT_LO = 0.0
_DEFAULT_FLOAT_HI = 1.0


def slot_const(slot: Slot, value) -> Const:
    """标量值 → IR 常量节点（按槽类型）。

    [新增] 2026-10-08 这是 v3 `registry._slot_const` 的 IR 等价物，且是**必须**
    补的一件：v4 `make_const` 走 `float(value)`，遇 enum 槽的 str 值会抛
    `ValueError`（造树侧自家崩）。故 enum 槽直接 `Const(value=v)` 保留原值类型
    （bool/str），int/float 槽才走 `make_const(value, kind=slot.kind)`。
    """
    if slot.kind == 'enum':
        # [修复] 2026-10-21 A3：enum 值原样存（bool/str），但先把 numpy 标量
        #   归一为 Python 原生标量（Const 构造期亦有同一道归一，此处双保险）。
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
                extra = func_set - set(facts.functions)
                if extra:
                    raise ScopeError(
                        f"SampleSpace 函数集越出给定事实面 ScopeFacts: "
                        f"{sorted(extra)}（事实面与函数集必须同源）")
        self._weights = weights

    # ════════════════════════════════════════════════════════════════════════
    # 事实查询（委托 ScopeFacts —— 事实半边不重复实现）
    # ════════════════════════════════════════════════════════════════════════

    @property
    def function_names(self) -> Tuple[str, ...]:
        """范围内函数名（排序快照；不写死数量）。"""
        return tuple(sorted(self.facts.functions))

    def __contains__(self, name: str) -> bool:
        return name in self.facts.functions

    def __len__(self) -> int:
        return len(self.facts.functions)

    def _spec(self, name: str):
        spec = self.facts.functions.get(name)
        if spec is None:
            raise ScopeError(f"函数 '{name}' 不在采样空间内")
        return spec

    def arity(self, name: str) -> Tuple[int, int]:
        """(n_min, n_max)——严格口径下二者恒等于 `n_args`。"""
        return self.facts.arity(name)

    def slots(self, name: str) -> Tuple[Slot, ...]:
        """标量槽声明序列（采样侧按它决定常量类型）。"""
        return self.facts.slots(name)

    def data_args(self, name: str) -> int:
        """数据实参数（委托 `ScopeFacts`；2026-10-10 随事实面直出补齐镜像）。"""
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
        """重采样**单个**标量槽（参数变异用）：其他槽不动、不耗 rng。

        [调整] 2026-10-08 形参 slot→slot_idx：v4 命名独立于 v3（用户拍板），
        与 `_sample_slot(spec, slot_idx, rng)` 及消费端（gp/v53）的局部名对齐；
        全库调用点均位置传参（v4 回归 + gp/v53 tree_gen），零破坏。
        """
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
        names = sorted(self.facts.functions)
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
