# -*- coding: utf-8 -*-
"""
utils/ast/v4/facts.py — 范围事实对象（registry 拆分 ③/③）
=============================================================================
[拆分] 2026-10-21：`ScopeFacts` 是**只读查询**（arity/slots/siblings/check_call/
violations/check），与 registry 的可变注册表状态职责不同，从 831 行的 registry
中独立出来。依赖方向：facts → registry → declarations → ir，单向无环。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .errors import ScopeError
from .ir import Call, Node, Var, is_operator, walk
from .registry import CALLABLES, SAFE_CONSTANTS, FuncSpec, is_valid_variable

__all__ = ['ScopeFacts']


class ScopeFacts:
    """由声明编译的范围事实（函数白名单 + 变量闭集 + arity/槽/校验）。

    [设计] v4 把 v3 SearchSpace 拆成事实（本类）与策略（采样，迁
    `utils/search` 直读 core 声明，阶段 3）。本类**无采样、无 rng**；
    引擎承诺事实可查，不承诺采样分布（C3 策略不内置）。

    Args:
        functions: 允许的原语/宏名集合；None = 全部（默认排除 diagnostic）
        variables: 变量闭集（前缀或精确名）；None = 全部已注册变量
        allow_diagnostics: True 时 diagnostic 类进入函数集（显式聚焦才用）
    """

    def __init__(self, functions: Optional[set] = None,
                 variables: Optional[set] = None,
                 allow_diagnostics: bool = False):
        if functions is None:
            functions = {n for n, s in CALLABLES.items()
                         if allow_diagnostics or s.category != 'diagnostic'}
        else:
            unknown = set(functions) - set(CALLABLES)
            if unknown:
                raise ScopeError(f"范围含未注册函数: {sorted(unknown)}")
        self.functions: Dict[str, FuncSpec] = {n: CALLABLES[n]
                                               for n in functions}
        self.variables: Optional[frozenset] = (
            frozenset(v.upper() for v in variables) if variables is not None
            else None)

    # ── 范围成员 + 声明视图（消费端唯一合法入口）──
    # [新增] 2026-10-28 双向契约（用户拍板 1/2 项）：原消费端判"这个 Call 是不是
    #   注册原语/宏"只能 `facts.functions.get(name) is not None` 直取内部字典，
    #   再读 `spec.is_macro / spec.data_args / spec.slots` —— 违反 AGENTS.md §7
    #   「声明解读权归引擎」（实测 gp/v53 tree_gen._mutate_param 是唯一违反点）。
    #   三个出口补齐后，消费端位点分流不再需要触碰 `.functions`。
    def specs(self) -> Tuple[Tuple[str, FuncSpec], ...]:
        """范围内 `(名, 声明)` 的**有序不可变快照**（需遍历声明对象时用）。

        [新增] 2026-10-28 双向契约：`names()` 只给名，覆盖不了"按声明字段聚合"
        的场景 —— 实测 `utils/search/scope_adapter.py:43`（按 `spec.category`
        聚类别）与 `:106`（`dict(facts.functions)` 整表拷贝）必须拿到 spec。
        与 `names()` 同族（sorted tuple），保证遍历顺序可复现。
        """
        return tuple(sorted(self.functions.items()))

    def names(self) -> Tuple[str, ...]:
        """范围内函数名的**有序不可变快照**（遍历 / 差集 / 展示用）。

        [新增] 2026-10-28 双向契约（用户拍板）：`has()` 只回答"某个名在不在"，
        表达不了"遍历全部" ⇒ 实测 7 处消费端只能 `set(facts.functions)` /
        `sorted(facts.functions)` 直取内部字典（gp/v53 population、mcts/v3
        actions×3 + config、utils/search sampling）。本出口补齐后事实面才真正
        完整：按名查询走 `has/arity/slots/...`，集合枚举走 `names()`。

        返回 `sorted` tuple 而非 dict_keys：① 不可变，消费端无从写回；
        ② 有序，规避 set 遍历依赖 PYTHONHASHSEED（mcts/v3 config 曾为重排
        专门 `sorted` 一次，现在可直接用）；③ 一次排序多处受益。
        """
        return tuple(sorted(self.functions))

    def has(self, name: str) -> bool:
        """该名是否在范围内（未注册 / 不在白名单 → False，**不抛错**）。

        为什么不复用 `_spec()`：位点筛选场景里 `__op_add` 这类**归约算子名**
        必然不在范围内（算子不经注册表），抛错会让消费端退回 try/except 或
        直取字典。故成员判定必须容错。
        """
        return name in self.functions

    def is_macro(self, name: str) -> bool:
        """是否为宏（范围外 → False，与调用方"跳过"语义一致）。

        宏整块不透明（位点视野铁律 T2）：含宏的 Call 其数据位/槽位语义不由
        消费端解释，故这是分流的第一判据。
        """
        spec = self.functions.get(name)
        return bool(spec is not None and spec.is_macro)

    def spec_of(self, name: str) -> FuncSpec:
        """整份声明的**只读视图**（需读多个字段时的单次出口）。

        FuncSpec 为 `@dataclass(frozen=True)`，返回即不可变快照，无别名风险。
        范围外名抛 `ScopeError`（与 `arity()` / `slots()` 同口径）。
        """
        return self._spec(name)

    # ── arity / 槽事实 ──
    def arity(self, name: str) -> Tuple[int, int]:
        spec = self._spec(name)
        return spec.n_min, spec.n_max

    def _spec(self, name: str) -> FuncSpec:
        spec = self.functions.get(name)
        if spec is None:
            raise ScopeError(f"函数 '{name}' 不在范围内")
        return spec

    def slots(self, name: str) -> Tuple:
        """标量槽声明序列（事实查询；采样侧按它决定常量类型）。"""
        return self._spec(name).slots

    def data_args(self, name: str) -> int:
        """数据实参数（声明一手事实；与 `slots()` 合起来完整划分 args）。

        [新增] 2026-10-10：此前契约面不直出，消费端（如 mcts/v3 的
        change_function / wrap / unwrap，原 `ops.data_args_of`）靠
        `n_max − len(slots)` 反推——恒等式依赖严格元数假设，反推把
        注册表结构不变量复制进消费端（声明层一旦引入可选槽/可变数据位
        即静默算错）。直出后消费端零假设依赖。
        """
        return self._spec(name).data_args

    def siblings(self, name: str, *, exclude_self: bool = True) -> tuple:
        """同元数函数（换函数用）：范围内 arity 相同者，按名排序。"""
        n_min, n_max = self.arity(name)
        return tuple(sorted(
            f for f, s in self.functions.items()
            if s.n_min == n_min and s.n_max == n_max
            and (f != name or not exclude_self)))

    # ── 校验闸 ──
    def check_call(self, name: str, n_args: int) -> None:
        n_min, n_max = self.arity(name)
        if n_args < n_min:
            raise ScopeError(f"'{name}' 实参不足: {n_args} < {n_min}")
        if n_args > n_max:
            raise ScopeError(f"'{name}' 实参过多: {n_args} > {n_max}")

    def violations(self, tree: Node) -> List[str]:
        """静态扫树：返回全部范围违约（函数白名单/变量闭集/arity）。"""
        out: List[str] = []
        for node in walk(tree):
            if isinstance(node, Call):
                fn = node.name
                # [修复] 2026-10-08 gpv53 波一（首个消费端暴露）：IR 把算术/比较/
                #   逻辑/三元**算子 lowering 成 Call**（`__op_add` / `__op_and` /
                #   `__op_ifelse` …），它们**不是注册原语**。原实现不区分算子与
                #   原语 ⇒ 任何含运算符的表达式都会被误报 `函数 '__op_add' 越界`
                #   （实测 `violations(parse_expression('CLOSE + 1'))` 非空），
                #   使本闸对 GP v53 的验证侧**全量误报**（闸不可用 = 回归到
                #   "静默算错"的同一后果）。算子自带 arity（二/一元/三元）且不在
                #   函数白名单内，故此处直接跳过，只校验注册原语/宏。
                if is_operator(fn):
                    continue
                if fn not in self.functions:
                    out.append(f"函数 '{fn}' 越界")
                else:
                    n = len(node.args)
                    n_min, n_max = (self.functions[fn].n_min,
                                    self.functions[fn].n_max)
                    if n < n_min or n > n_max:
                        out.append(f"'{fn}' 实参数 {n} 越界 [{n_min},{n_max}]")
            elif isinstance(node, Var):
                if node.name in SAFE_CONSTANTS:
                    continue
                if not is_valid_variable(node.name):
                    out.append(f"变量 '{node.name}' 未注册")
                elif self.variables is not None:
                    up = node.name.upper()
                    if not any(up == v or up.startswith(v + '_')
                               for v in self.variables):
                        out.append(f"变量 '{node.name}' 越出变量闭集")
        return out

    def check(self, tree: Node) -> None:
        """有违约即抛 ScopeError（首条），无违约静默返回。"""
        bad = self.violations(tree)
        if bad:
            raise ScopeError('范围违约: ' + '; '.join(bad[:5]))
