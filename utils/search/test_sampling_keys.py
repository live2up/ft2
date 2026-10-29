# -*- coding: utf-8 -*-
"""
utils/search/test_sampling_keys.py — 采样层 + 键族回归（自 v4 回归迁出）
=============================================================================
[迁移] 2026-10-22 C 方案：SampleSpace/slot_const 迁 `search/sampling.py`、
  canonical_key/subtree_keys 迁 `search/keys.py` 后，原 v4 regression_test 的
  E 组（签名）与 H 组（采样）用例随迁本文件（合并为 23 个测试函数），判据原样。

[修正] 2026-10-22：原 `test_const_normalizes_numpy_scalars` 尾部
  `sp.resample_slot('ts_rank', 9, ...)` 引用**未定义**的 `sp`/`random`
  （NameError 被 except Exception 吞掉，形同虚设）——拆出为独立用例并
  补上夹具。
"""
from __future__ import annotations

import random

import numpy as np
import pytest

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


def test_signature_enum_string_constants():
    """枚举 str 槽（cs_quantile.interpolation）必须可入键，且不同枚举值不同键。

    [修复] 2026-10-22：原 canonical_key 对 Const 一律 float(value)，遇到
    `Const('linear')` 抛 ValueError；GP archive / MCTS 根节点构造会中断，
    Individual 侧则被 try/except 吞成空签名。
    """
    k_linear = canonical_key(v4.parse_expression(
        "cs_quantile(CLOSE, 0.5, 'linear')"))
    k_nearest = canonical_key(v4.parse_expression(
        "cs_quantile(CLOSE, 0.5, 'nearest')"))
    assert k_linear == "cs_quantile(CLOSE,#0.5,#'linear')"
    assert k_nearest == "cs_quantile(CLOSE,#0.5,#'nearest')"
    assert k_linear != k_nearest, '不同枚举值不得同键'
    # expr_str → parse 回环必须同键（打印/回收不改变去重身份）
    assert canonical_key(v4.parse_expression(v4.expr_str(
        v4.parse_expression("cs_quantile(CLOSE, 0.5, 'linear')")))) == k_linear


def test_canonical_key_shape_frozen():
    """键形快照（收口前后必须逐位相同；任何格式漂移即红）。

    [新增] 2026-10-22 常量值域收口：把 `canonical_key` 从「各处自行 `float(v)`」
    改为「`values.const_semantic_token` 单点投影」时，**键形承诺零变化**——
    本用例把这一承诺钉成字面量。改动键形 = 去重/缓存口径断代，必须先改这里
    并在提交信息里登记断代原因。
    """
    cases = [
        ('ts_mean(CLOSE, 20)', 'ts_mean(CLOSE,#20.0)'),
        ('cs_rank(ts_roc(CLOSE, 10))', 'cs_rank(ts_roc(CLOSE,#10.0))'),
        ('CLOSE + HIGH', '__op_add(CLOSE,HIGH)'),
        ('beta(CLOSE, VOLUME, 60)',
         '__op_div(ts_cov(CLOSE,VOLUME,#60.0),__op_pow(ts_std(VOLUME,#60.0),#2.0))'),
        ("cs_quantile(CLOSE, 0.5, 'linear')", "cs_quantile(CLOSE,#0.5,#'linear')"),
        ('cs_normalize(CLOSE, True)', 'cs_normalize(CLOSE,#1.0)'),
        ('CLOSE ** 2', '__op_pow(CLOSE,#2.0)'),
        ('ts_delta(CLOSE, 1)', 'ts_delta(CLOSE,#1.0)'),
    ]
    for expr, expected in cases:
        got = canonical_key(v4.parse_expression(expr))
        assert got == expected, f'键形漂移: {expr} → {got!r}（期望 {expected!r}）'


def test_canonical_key_negative_zero_same_key():
    """`-0.0` 与 `0.0` 必须同键（IR 判等为同一节点）。

    [修复] 2026-10-22 复核发现：`Const(-0.0) == Const(0.0)` 且 hash 相等，
    但 `repr(-0.0) == '-0.0'` —— 未归一前 `CLOSE * -0.0` 与 `CLOSE * 0.0`
    会得到 `#-0.0` / `#0.0` 两个键，违反「IR 判等 ⟹ 同 token」。
    现由 `values.const_semantic_token` 统一归一，本用例钉在键族出口。
    """
    k_neg = canonical_key(v4.parse_expression('CLOSE * -0.0'))
    k_pos = canonical_key(v4.parse_expression('CLOSE * 0.0'))
    assert k_neg == k_pos, f'-0.0 与 0.0 键分叉: {k_neg!r} vs {k_pos!r}'


def test_structural_key_respects_ir_equality():
    """结构键也必须遵守 IR 判等（二期，2026-10-22）。

    结构键允许"粗"（数值舍 4 位 ⇒ 不同的值可以同键），但**不得把 IR 判等为
    同一节点的值判成不同结构**：`True ≡ 1 ≡ 1.0`、`-0.0 ≡ 0.0`；
    str 不得与数值同标签（`'1'` ≠ `1`）。
    """
    from utils.search.keys import structural_key
    for a, b in ((True, 1), (1, 1.0), (False, 0), (0, 0.0), (-0.0, 0.0)):
        assert v4.Const(a) == v4.Const(b)
        assert structural_key(v4.Const(a)) == structural_key(v4.Const(b)), \
            f'结构键把相等常量判成不同结构: {a!r} vs {b!r}'
    assert structural_key(v4.Const('1')) != structural_key(v4.Const(1))
    # 4 位粗化语义保留（粗 ≠ 破坏判等）
    assert structural_key(v4.Const(1.23456)) == structural_key(v4.Const(1.23457))


def test_diversity_label_uses_value_token():
    """`TreeEditDiversity` 的常量标签必须走语义 token（二期，2026-10-22）。"""
    from utils.search.diversity import TreeEditDiversity
    label = TreeEditDiversity._label
    assert label(v4.Const(True)) == label(v4.Const(1.0))
    assert label(v4.Const(-0.0)) == label(v4.Const(0.0))
    assert label(v4.Const('1')) != label(v4.Const(1)), \
        "Const('1') 与 Const(1) 不得同标签（原实现都是 'const:1'）"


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


# ============================================================
# 声明入口 SampleSpace.from_scope（2026-10-22 v3.5）
# ============================================================

def test_from_scope_default():
    """零参数 = 默认范围（89 原语 / 8 分类 / 变量不限制）。

    [更新] 2026-10-29：87 → 89（新增 `ts_valid_count` / `is_missing`，category=stats
    ⇒ 进默认池，这是"让缺失信息可被搜索"的落地；见 core/declarations.py）。
    """
    from utils.search.sampling import SampleSpace
    sp = SampleSpace.from_scope()
    assert len(sp) == 89, len(sp)
    assert sp.resolved is not None
    assert len(sp.category_weights) == 8
    assert sp.facts.variables is None


def test_from_scope_weights_and_variables():
    """weights 声明 + 变量闭集：变量进 facts、权重池保真、诊断可见。"""
    from utils.search.sampling import SampleSpace
    sp = SampleSpace.from_scope(
        weights={'trend': 30, 'volatility': ({'natr': 3, 'atr': 1}, 20)},
        variables={'CLOSE', 'HIGH', 'LOW', 'AMOUNT'})
    assert sp.facts.variables == frozenset(
        {'CLOSE', 'HIGH', 'LOW', 'AMOUNT'}), sp.facts.variables
    assert len(sp.function_weights) == len(sp)
    assert len(sp.resolved.dropped) == 0


def test_from_scope_scope_path():
    """显式 ScopeSpec 入口；variables 在 resolve 前注入。"""
    from utils.search.sampling import SampleSpace
    from utils.search.scope import weights_to_scope_spec
    from utils.search.scope_adapter import v4_sources
    s = v4_sources()
    sp = SampleSpace.from_scope(
        scope=weights_to_scope_spec({'trend': 30}, sources=s),
        variables={'CLOSE'}, sources=s)
    assert sp.facts.variables == frozenset({'CLOSE'})
    assert sp.resolved is not None


def test_from_scope_conflicts_raise():
    """weights/scope 二选一；variables 空集显式拒绝（不静默放宽为全部）。"""
    from utils.search.sampling import SampleSpace
    from utils.search.scope import weights_to_scope_spec
    from utils.search.scope_adapter import v4_sources
    sp_spec = weights_to_scope_spec({'trend': 30}, sources=v4_sources())
    with pytest.raises(ValueError):
        SampleSpace.from_scope(weights={'trend': 30}, scope=sp_spec)
    with pytest.raises(ValueError):
        SampleSpace.from_scope(variables=set())


def test_from_scope_default_blacklist_merges():
    """默认路径 blacklist 必须与 SYNONYM_PAIRS 合并（v3.7）。

    默认池的 `linearreg` / `wma` 是同义去重项（与 ts_predict / ts_decay_linear
    数值等价）。用户 blacklist 只能追加，不能覆盖掉这两个。
    """
    from utils.search.sampling import SampleSpace
    sp = SampleSpace.from_scope(blacklist={'ts_rank'})
    assert 'ts_rank' not in sp
    assert 'linearreg' not in sp, '默认同义去重被用户 blacklist 覆盖'
    assert 'wma' not in sp
    # [更新] 2026-10-29：87 → 89（新增两原语）后，追加一条 blacklist 为 86 → 88
    assert len(sp) == 88, len(sp)


def test_from_scope_empty_primitive_scope_rejected():
    """空 PrimitiveScope 与空 set 同罪：显式拒绝，不静默视为“不限制”（v3.7）。"""
    from utils.search.sampling import SampleSpace
    from utils.search.scope import PrimitiveScope
    with pytest.raises(ValueError):
        SampleSpace.from_scope(variables=PrimitiveScope())


def test_from_scope_variables_narrow_functions():
    """variables 必须参与 resolve：default 89 → CLOSE 82（掉 9 个）。"""
    from utils.search.sampling import SampleSpace
    full = SampleSpace.from_scope()
    narrow = SampleSpace.from_scope(variables={'CLOSE'})
    # [更新] 2026-10-29：89 − 9 = 82（掉的那 9 个仍是"需要非 CLOSE 数据位"的原语；
    #   新增的 ts_valid_count / is_missing 都是单数据位 ⇒ 留在 CLOSE 闭集里）
    assert len(narrow) == 82, len(narrow)
    assert len(narrow) < len(full)


def test_from_scope_scope_variables_conflict():
    """scope.variables 与 variables 名字集不同 → ValueError。"""
    from utils.search.sampling import SampleSpace
    from utils.search.scope import weights_to_scope_spec
    from utils.search.scope_adapter import v4_sources
    s = v4_sources()
    spec = weights_to_scope_spec({'trend': 30}, variables={'CLOSE'}, sources=s)
    with pytest.raises(ValueError):
        SampleSpace.from_scope(scope=spec, variables={'AMOUNT'}, sources=s)


def test_from_scope_diagnostics_visible():
    """剔除/告警必须通过 resolved 可见。"""
    from utils.search.sampling import SampleSpace
    sp = SampleSpace.from_scope(
        weights={'trend': 30, 'volatility': 20}, variables={'CLOSE'})
    assert len(sp.resolved.dropped) >= 1, sp.resolved.dropped
    assert sp.resolved.warnings is not None


def test_from_scope_sources_default():
    """sources 不传 = v4_sources()（v3.5：先默认再取 is_valid_var）。"""
    from utils.search.sampling import SampleSpace
    sp = SampleSpace.from_scope(weights={'trend': 30})
    assert len(sp) == 13, len(sp)
    assert sp.resolved is not None


def test_legacy_constructor_unchanged():
    """直接构造（已解析 flat_pool）语义不变：resolved/category_weights 为 None。"""
    from utils.search.sampling import SampleSpace
    sp = SampleSpace({'ts_mean': 1.0})
    assert sp.resolved is None
    assert sp.category_weights is None
    assert sp.function_weights == {'ts_mean': 1.0}
    with pytest.raises(ValueError):
        SampleSpace({'ts_mean': 1.0}, variables={'CLOSE'}, facts=sp.facts)
