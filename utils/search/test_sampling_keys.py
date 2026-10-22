# -*- coding: utf-8 -*-
"""
utils/search/test_sampling_keys.py — 采样层 + 键族回归（自 v4 回归迁出）
=============================================================================
[迁移] 2026-10-22 C 方案：SampleSpace/slot_const 迁 `search/sampling.py`、
  canonical_key/subtree_keys 迁 `search/keys.py` 后，原 v4 regression_test 的
  E 组（签名）与 H 组（采样）5 条用例随迁本文件，判据原样。

[修正] 2026-10-22：原 `test_const_normalizes_numpy_scalars` 尾部
  `sp.resample_slot('ts_rank', 9, ...)` 引用**未定义**的 `sp`/`random`
  （NameError 被 except Exception 吞掉，形同虚设）——拆出为独立用例并
  补上夹具。
"""
from __future__ import annotations

import random

import numpy as np

from utils.ast import v4
from utils.search.sampling import SampleSpace
from utils.search.keys import canonical_key

DATA2D = {k: np.abs(np.random.RandomState(i).randn(40, 6)) + 1.0
          for i, k in enumerate(('CLOSE', 'OPEN', 'HIGH', 'LOW',
                                 'VOLUME', 'AMOUNT'))}


# ============================================================
# 键族（原 v4 E 组：交换律 + 宏≡手写展开式键等价）
# ============================================================

def test_signature_commutative_and_macro_equivalence():
    k1 = canonical_key(v4.parse_expression('CLOSE + VOLUME'))
    k2 = canonical_key(v4.parse_expression('VOLUME + CLOSE'))
    assert k1 == k2, '交换律 add 应同键'
    k3 = canonical_key(v4.parse_expression('CLOSE - VOLUME'))
    k4 = canonical_key(v4.parse_expression('VOLUME - CLOSE'))
    assert k3 != k4, '非交换律 sub 不得同键'
    kb = canonical_key(v4.parse_expression('beta(CLOSE, VOLUME, 60)'))
    kx = canonical_key(v4.parse_expression(
        'ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)'))
    assert kb == kx, '宏 ≡ 手写展开式 键等价（去重语境天然算同一表达式）'


# ============================================================
# 采样层（原 v4 H 组）
# ============================================================

def test_sample_space_slot_types_and_facts():
    """按槽类型产出常量（int/float/enum 原值），且产物过事实面（arity/变量闭集）。"""
    sp = SampleSpace({'ts_rank': 1.0, 'cs_normalize': 1.0,
                      'cs_quantile': 1.0, 'ts_mean': 1.0},
                     variables={'CLOSE', 'AMOUNT'})
    rng = random.Random(0)
    c = sp.build_call('ts_rank', rng, subtree=lambda: v4.make_var('AMOUNT'))
    assert isinstance(c, v4.Call) and c.name == 'ts_rank'
    assert isinstance(c.args[1].value, int), type(c.args[1].value)
    cb = sp.build_call('cs_normalize', rng)          # enum(bool) 槽
    assert isinstance(cb.args[1].value, bool), type(cb.args[1].value)
    cq = sp.build_call('cs_quantile', rng)           # float 槽 + enum(str) 槽
    assert isinstance(cq.args[1].value, float), type(cq.args[1].value)
    assert cq.args[2].value in ('linear', 'lower', 'higher', 'nearest',
                                'midpoint'), cq.args[2]
    for t in (c, cb, cq):
        assert sp.facts.violations(t) == [], (v4.expr_str(t),
                                              sp.facts.violations(t))


def test_sample_space_reproducible_same_seed():
    """同一 seed 两次采样逐位一致（断代后的复现口径：v53 自身可复现）。"""
    sp = SampleSpace({'ts_rank': 1.0, 'cs_quantile': 1.0})

    def run(seed):
        r = random.Random(seed)
        return [sp.build_call(n, r) for n in ('ts_rank', 'cs_quantile')]

    assert run(5) == run(5), '同 seed 采样不可复现'


def test_sample_space_weights_and_resample():
    """构造期 Mapping 作为默认权重；`resample_slot` 只动指定槽。"""
    sp = SampleSpace({'ts_rank': 3.0, 'ts_mean': 1.0})
    assert 'ts_rank' in {sp.sample_function(random.Random(i)) for i in range(40)}
    v = sp.resample_slot('ts_mean', 0, random.Random(1))
    assert 1 <= float(v) <= 200, v


def test_sample_space_resample_out_of_range_slot_rejected():
    """越界槽号必须明确报错（不静默）。

    [修正] 2026-10-22：本判据原误置于 `test_const_normalizes_numpy_scalars`
    尾部、引用未定义的 `sp`（NameError 被 except 吞掉，从未真跑过）。
    """
    sp = SampleSpace({'ts_rank': 1.0})
    try:
        sp.resample_slot('ts_rank', 9, random.Random(1))
        raise AssertionError('越界槽号未被拒')
    except AssertionError:
        raise
    except Exception:
        pass


def test_sample_space_enum_native_types_both_rngs():
    """枚举槽采样必须产 **Python 原生** bool/str —— numpy Generator 也不例外。

    [新增] 2026-10-21 A3：`rng.choice` 在 `np.random.Generator` 下返回
    `np.bool_` / `np.str_`：
      · `np.bool_` 不是 bool 子类 ⇒ 打印落到 `repr(float(v))` ⇒ `1.0`（值也错）；
      · `np.str_` 的 NumPy 2.x repr 是 `np.str_('x')` ⇒ 打印产物不可被 DSL 回收。
    本用例锁两件事：**类型原生** + `expr_str` **可回收**（结构等价）。
    """
    sp = SampleSpace({'cs_normalize': 1.0, 'cs_quantile': 1.0},
                     variables={'CLOSE'})
    factories = (('random.Random', lambda s: random.Random(s)),
                 ('np.default_rng', lambda s: np.random.default_rng(s)))
    for label, make in factories:
        for fn in ('cs_normalize', 'cs_quantile'):
            call = sp.build_call(fn, make(0),
                                 subtree=lambda: v4.make_var('CLOSE'))
            enum_val = call.args[-1].value
            assert type(enum_val) in (bool, str), (label, fn, type(enum_val))
            text = v4.expr_str(call)
            assert v4.same(call, v4.parse_expression(text)), (label, fn, text)


def test_const_normalizes_numpy_scalars():
    """`Const` 构造期把 numpy 标量归一为 Python 标量（IR 值域承诺）。

    [新增] 2026-10-21 A3：打印/签名/哈希都假设 Python 标量；numpy 标量混入会
    静默错（`np.bool_` → `1.0`）或直接抛（`canonical_key` 的 `float(np.str_)`）。
    """
    cases = [
        (np.bool_(True), bool, 'True'),
        (np.str_('linear'), str, "'linear'"),
        (np.int64(5), int, '5'),
        (np.float64(1.5), float, '1.5'),
    ]
    for raw, want_type, want_text in cases:
        c = v4.Const(value=raw)
        assert type(c.value) is want_type, (raw, type(c.value))
        assert v4.expr_str(c) == want_text, (raw, v4.expr_str(c))
