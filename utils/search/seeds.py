# -*- coding: utf-8 -*-
"""
utils/search/seeds.py — 宏 → 搜索种子生成器（方案 U1.6 · 路线 C）
=============================================================================
架构位置:
  utils/search 契约层的新增纯工具（非契约）。上游: 调用方注入的宏表
  （鸭子类型，v3 的 `MACROS`/`MacroTemplate` 即合规）；下游: 各搜索引擎的
  种子入口（GP `config.seeds` / MCTS 初始个体，均为字符串表达式）。

红线:
  **零引擎依赖** —— 本模块不 import `utils.ast`（v2/v3 皆不），也不 import
  numba / utils.gp / utils.mcts。`import utils.search` 不触发引擎的既有红线
  因此保持成立。宏表由调用方注入，本模块只认鸭子类型
  （`.params: tuple[str, ...]` + `.param_pool`，见 `MacroTemplate` 同名字段）。

职责边界（防投机纪律，方案 U1.6）:
  只做「宏 × param_pool × 数据位绑定 → 种子表达式字符串」的确定性展开 + 去重。
  不做: 有效性体检（需要 data，属评估策略；触发条件 = 单批种子 > 100 或
  宏池出现恒 NaN 成员，届时在消费端评估管线补前置过滤）、parse/求值/签名
  （引擎职责）。

pool 两形态（对齐 `FuncSpec.param_pool` 语义）:
  标量池  (20, 60)              —— 要求标量位数 == 1，每成员填入唯一标量位
  元组池  ((5, 20), (10, 60))   —— 每成员等长 == 标量位数，按位展开

用法:
    f = MacroSeedFactory(
        [MacroBinding('beta', ('CLOSE', 'VOLUME'))],
        macros=utils.ast.v3.MACROS)          # 注入式，v2 迁移期可注入 v2 宏表
    seeds = f.sample(random.Random(0))       # ['beta(CLOSE, VOLUME, 20)', ...]

[新增] 2026-10-05 方案 U1.6 路线 C 落地（用户批准「一步到位 C，A′ 缓议」）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

__all__ = ['MacroBinding', 'MacroSeedFactory']


@dataclass(frozen=True)
class MacroBinding:
    """一条宏种子声明：宏名 + 数据位按形参序绑定的变量名（自动大写规范化）。

    数据位绑定是**使用者的语义决策**（beta 的 x 绑 CLOSE 还是 OPEN 由策略
    定），引擎与宏模板都不知道 —— 故在此显式声明，而不猜。
    """
    macro: str
    data_vars: tuple[str, ...]

    def __init__(self, macro: str, data_vars: Sequence[str]):
        object.__setattr__(self, 'macro', macro)
        object.__setattr__(self, 'data_vars',
                           tuple(v.upper() for v in data_vars))


class MacroSeedFactory:
    """宏种子工厂：构造期物化全部组合（宏 × pool 有限组合），sample 只做采样。

    生成的种子是**宏调用形态的字符串**（如 ``beta(CLOSE, VOLUME, 20)``），
    宏展开发生在消费端 parse 期 —— 种子产出后宏身份即完成使命。
    """

    def __init__(self, bindings: Sequence[MacroBinding],
                 macros: Mapping[str, Any]):
        if not bindings:
            raise ValueError('bindings 为空：至少声明一条宏种子绑定')
        collected: list[tuple[str, str]] = []
        for b in bindings:
            tpl = macros.get(b.macro)
            if tpl is None:
                raise KeyError(
                    f"宏 '{b.macro}' 不在注入的宏表中（可用: "
                    f"{sorted(macros)}）—— 未注册的宏无法在 parse 期展开")
            params: tuple[str, ...] = tuple(tpl.params)
            n_data = len(b.data_vars)
            if n_data > len(params):
                raise ValueError(
                    f"宏 '{b.macro}' 数据位 {n_data} 个 > 形参 "
                    f"{len(params)} 个（{list(params)}）")
            collected.extend(
                self._expand(b.macro, b.data_vars, params[n_data:],
                             tpl.param_pool))
        # 保序去重（pool 重复值 / 跨绑定同串只留一次）
        self._seeds: list[str] = list(dict.fromkeys(s for s, _ in collected))
        self._origins: dict[str, str] = dict(collected)

    # ── 展开：一条绑定 → [(种子串, 来源说明)]；pool 形态校验（构造期报错） ──
    @staticmethod
    def _expand(macro: str, data_vars: tuple[str, ...],
                scalar_names: tuple[str, ...], param_pool
                ) -> list[tuple[str, str]]:
        n_scalar = len(scalar_names)
        if not param_pool:
            if n_scalar:
                raise ValueError(
                    f"宏 '{macro}' 有 {n_scalar} 个标量位"
                    f"（{list(scalar_names)}）但未声明 param_pool —— "
                    f"标量位无法取值")
            head = ', '.join(data_vars)
            return [(f'{macro}({head})', f'{macro}（无标量位）')]
        first = param_pool[0]
        if isinstance(first, tuple):
            combos = [tuple(p) for p in param_pool]
            bad = next((c for c in combos if len(c) != n_scalar), None)
            if bad is not None:
                raise ValueError(
                    f"宏 '{macro}' 元组池成员长度 {len(bad)} != 标量位数 "
                    f"{n_scalar}（{list(scalar_names)}）")
        else:
            if n_scalar != 1:
                raise ValueError(
                    f"宏 '{macro}' 标量池要求标量位数 == 1，实际 "
                    f"{n_scalar}（{list(scalar_names)}）—— 请改用元组池")
            combos = [(v,) for v in param_pool]
        out = []
        for combo in combos:
            args = list(data_vars) + [str(v) for v in combo]
            seed = f'{macro}({", ".join(args)})'
            slot = ', '.join(f'{n}={v}' for n, v in zip(scalar_names, combo))
            out.append((seed, f'{macro}[{slot}]'))
        return out

    # ── 对外 ──
    def __len__(self) -> int:
        """种子池大小（构造期去重后的组合数）。"""
        return len(self._seeds)

    def __iter__(self):
        return iter(self._seeds)

    def sample(self, rng, n: int | None = None) -> list[str]:
        """取种子：n=None 全量（保序）；n 给定则不重复随机抽样
        （确定性由调用方 rng 种子保证）。"""
        if n is None or n >= len(self._seeds):
            return list(self._seeds)
        return rng.sample(self._seeds, n)

    def origins(self) -> Mapping[str, str]:
        """种子串 → 来源说明（`宏名[标量位=值]`），调试 / 报告用。"""
        return dict(self._origins)

    def __repr__(self) -> str:
        macros = sorted({o.split('[')[0] for o in self._origins.values()})
        return f'MacroSeedFactory(n_seeds={len(self._seeds)}, macros={macros})'
