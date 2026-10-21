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
