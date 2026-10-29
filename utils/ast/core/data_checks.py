# -*- coding: utf-8 -*-
"""
utils/ast/core/data_checks.py — 输入数据质量检测（L1 入口闸，版本中立、**默认不启用**）
=============================================================================
[新增] 2026-10-29（`ast修复建议.md` §A.5 / 缺陷 D2 的"入口侧"配套）。

【一】为什么需要它
  D2（中途 NaN ⇒ 原语永久毒化）已在**原语侧**修掉 8 个、批次二修掉 `atr/natr`，
  但入口侧一直是静默的：数据里"中途断一段又续上"（停牌复牌 / 数据源缺采）会被
  原语按各自语义吃掉 —— 好的留 `period-1` 根 NaN 后恢复，坏的（`nan_policy=skip`
  那一批 45 个）直接把缺口拼成**假值**（§10.4 实测：价格横盘 Δ5≈±1，
  `ts_mean(20)` 的 5 日动量连续报 +15）。
  ⇒ 需要一层"**数据进来时就知道它有没有中途缺口**"的能力，把静默失真变成
  显式信号（报错或告警由调用方决定）。

【二】为什么默认不接线
  `v4/compile.py::normalize_data_keys` 是 v3/v4 共享的数据入口、被多处调用，
  **直接在里面 raise 会打崩现有正常流程**（很多调用方本就传含 NaN 的数据，
  且"含 NaN"是合法的：停牌、上市前、退市后都该是 NaN）。
  ⇒ 本模块只**提供能力**（纯函数 + opt-in 闸），不塞进任何热路径；
     要用的调用方自己显式调（Factor 装载、回测入口、研究脚本）。

【三】口径（与全库一致）
  **缺失 = 非有限值（NaN 或 ±inf）**，判据一律 `np.isfinite` —— 用 `isnan` 会漏
  掉 ±inf（§1.2 实测：1 个 `inf` 就能让 talib 原语尾部有效全 0.00）。
  **只数"中途"**：首个有效位之前（上市前/前导缺失）与末个有效位之后（退市/尾部缺失）
  都不算 —— 它们是数据的正常形态，不是"缺口"。
"""
from typing import Any, Dict, Tuple

import numpy as np

__all__ = ['InteriorGapError', 'count_interior_nonfinite',
           'check_interior_nonfinite']


class InteriorGapError(ValueError):
    """中途缺口超过阈值（opt-in 闸的显式失败，属调用方自愿引入的硬失败）。"""


def count_interior_nonfinite(a) -> int:
    """1D 序列"中途"非有限值个数（首个有效位与末个有效位之间）。

    参数
    ----
    a : 1D array_like

    返回
    ----
    int : 0 表示无中途缺口（含"全有限"、"全缺失"、"只有前导/尾部缺失"三种形态）。

    口径：判据 `isfinite`（`NaN` 与 `±inf` 同计）；只数首/末有效位之间 ——
    尾部缺失 = 退市、前导缺失 = 上市前，都不是缺口。
    """
    arr = np.asarray(a, dtype=float).ravel()
    good = np.isfinite(arr)
    if not good.any() or good.all():
        return 0
    lo = int(np.argmax(good))                        # 首个有效位
    hi = len(arr) - 1 - int(np.argmax(good[::-1]))   # 末个有效位
    return int((~good[lo:hi + 1]).sum())


def check_interior_nonfinite(data: Dict[str, Any], *, max_interior: int = 0,
                             raise_on_gap: bool = True
                             ) -> Tuple[Dict[str, int], Dict[str, int]]:
    """opt-in 闸：检查数据字典里每条序列的中途缺口。

    参数
    ----
    data : {键: 1D 或 2D(T,N) 数组} —— 2D 按列取最大值（`.ravel()` 不适合面板，
           故 2D 逐列调用后取 max）
    max_interior : 允许的最大中途非有限值个数（默认 0 = 一个都不许）
    raise_on_gap : True → 超阈值抛 `InteriorGapError`； False → 只返回报告

    返回
    ----
    (bad, report) : bad = 超阈值的 {键: 个数}；report = 全部 {键: 个数}（含 0）

    ⚠ **这是可选的严格闸，不是默认行为**：`max_interior=0` 对真实行情面板几乎必然
      触发（停牌一天也算缺口）。研究/回测入口若要放宽，请显式给阈值（如 5）并
      只告警不 raise —— 缺失本身是合法数据，本闸的用途是"**让缺口可见**"。
    """
    report: Dict[str, int] = {}
    bad: Dict[str, int] = {}
    for key, val in data.items():
        arr = np.asarray(val, dtype=float)
        if arr.ndim == 2:
            n = max((count_interior_nonfinite(arr[:, j])
                     for j in range(arr.shape[1])), default=0)
        else:
            n = count_interior_nonfinite(arr)
        report[key] = n
        if n > max_interior:
            bad[key] = n
    if bad and raise_on_gap:
        detail = '、'.join(f'{k}={v}' for k, v in sorted(bad.items()))
        raise InteriorGapError(
            f'数据存在中途非有限值（NaN 或 ±inf），超过阈值 max_interior='
            f'{max_interior}: {detail}。**这些缺口会让 nan_policy=skip 的原语产出'
            f'假值**（停牌前后被拼成趋势），请确认数据源或用 '
            f'ts_valid_count/is_missing 显式建模缺失。若确属正常行情（停牌），'
            f'请放宽 max_interior 并只取报告（raise_on_gap=False）。')
    return bad, report
