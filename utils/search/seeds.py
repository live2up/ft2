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
  （`.params: tuple[str, ...]` + `.slots`，见 v3 `FuncSpec` 同名字段）。

职责边界（防投机纪律，方案 U1.6）:
  只做「宏 × 逐槽候选集 × 数据位绑定 → 种子表达式字符串」的确定性展开 + 去重。
  不做: 有效性体检（需要 data，属评估策略；触发条件 = 单批种子 > 100 或
  宏池出现恒 NaN 成员，届时在消费端评估管线补前置过滤）、parse/求值/签名
  （引擎职责）。

候选来源（[S1-1] 2026-10-05 改造）：
  旧实现读宏的**扁平** `param_pool`（标量池 or 元组池）；现读**逐槽** `Slot.pool`
  并取笛卡尔积 —— 多槽各自的候选集不必在声明里手工打包成元组池。
  无 `pool` 的槽（只有连续域）无法穷举 ⇒ 构造期明确报错。

用法:
    f = MacroSeedFactory(
        [MacroBinding('beta', ('CLOSE', 'VOLUME'))],
        macros=utils.ast.v3.MACROS)          # 注入式，v2 迁移期可注入 v2 宏表
    seeds = f.sample(random.Random(0))       # ['beta(CLOSE, VOLUME, 20)', ...]

[新增] 2026-10-05 方案 U1.6 路线 C 落地（用户批准「一步到位 C，A′ 缓议」）。
"""
from __future__ import annotations

import itertools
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
            # [S1-1] 2026-10-05 宏的标量候选来自**显式槽声明** `slots`
            #   （旧的 `param_pool` 字段已随反推函数一起删除）。
            collected.extend(
                self._expand(b.macro, b.data_vars, params[n_data:],
                             tuple(tpl.slots)))
        # 保序去重（pool 重复值 / 跨绑定同串只留一次）
        self._seeds: list[str] = list(dict.fromkeys(s for s, _ in collected))
        self._origins: dict[str, str] = dict(collected)

    # ── 展开：一条绑定 → [(种子串, 来源说明)]；按**逐槽候选集**取笛卡尔积 ──
    @staticmethod
    def _expand(macro: str, data_vars: tuple[str, ...],
                scalar_names: tuple[str, ...], slots
                ) -> list[tuple[str, str]]:
        """按每个标量槽自己的候选集物化全部组合（构造期）。

        [S1-1] 2026-10-05 改造：旧实现读宏的**扁平** `param_pool`（标量池 or
        元组池），现改为**逐槽**读 `Slot.pool` 并取笛卡尔积 —— 好处是
        「多槽各自的候选集」不再需要在声明里手工打包成元组池。
        无池的槽（只有连续域）无法穷举 ⇒ 构造期明确报错（种子工厂要的是
        可枚举的离散集合）。
        """
        slots = tuple(slots)
        if len(slots) != len(scalar_names):
            raise ValueError(
                f"宏 '{macro}' 槽数 {len(slots)} != 标量位数 "
                f"{len(scalar_names)}（{list(scalar_names)}）")
        if not slots:
            head = ', '.join(data_vars)
            return [(f'{macro}({head})', f'{macro}（无标量位）')]
        pools = []
        for sl, nm in zip(slots, scalar_names):
            if not sl.pool:
                raise ValueError(
                    f"宏 '{macro}' 的标量位 '{nm}'（{sl.kind}）无离散候选池 "
                    f"—— 种子工厂需可枚举集合，请在该槽声明 pool")
            pools.append(tuple(sl.pool))
        out = []
        for combo in itertools.product(*pools):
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
