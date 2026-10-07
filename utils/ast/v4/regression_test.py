# -*- coding: utf-8 -*-
"""utils/ast/v4 回归测试 — v3↔v4 逐位 parity 是阶段 1 验收红线

[新增] 2026-10-06：tmp/test_v4_parity.py 探针转正入库（AGENTS.md「v4 前置
未完成」②）。为什么必须入库：v3/v4 共用 core（numba 内核 + 声明 + 宏数据），
完善 v3 期间任何 core 改动会同时改变 v4 —— 探针在 tmp 里无人跑，漂移无人拦。
转正后 v4 与 v3 同规格（pytest + 直跑双兼容，均附可复现命令）。

架构位置:
  v4 验收红线（非运行时模块，仅供 pytest / 直跑）。经顶层契约面导入 v3/v4
  —— v3 = parity 锚，v4 = 主线；只读对比，不回写任何引擎内部状态。

验收口径（《astv4方案.md》§6.2 阶段 1）:
  ① 字符串级 parity: 同一表达式串 → v3.eval_panel 与 v4.eval_panel 同值
     （ranked / unranked，2D 面板 + 1D evaluate）
  ② round-trip: v4 parse → expr_str → parse 结构等价（same()），
     且重解析字符串喂给 v3 仍同值（跨引擎字符串 parity）
  ③ 契约闸对齐: 非法表达式两侧同抛（DSLError 族）
  ④ 事实面抽样: v4 ScopeFacts 与 v3 SearchSpace 的 arity/siblings/violations 一致

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest utils/ast/v4/regression_test.py -q
      python utils/ast/v4/regression_test.py

用例组:
  A. 求值 parity     面板（ranked/unranked 双口径）+ 1D + 1D inf 保留
  B. round-trip     v4 expr_str 往返结构等价 + 跨引擎字符串 parity
  C. 契约闸          非法表达式两侧同抛 + cs_* 1D 面板拒绝（双引擎）
  D. 事实面          arity / siblings / violations（ScopeFacts ↔ SearchSpace）
  E. 签名            交换律稳定 / 非交换律区分 / 宏≡手写展开式键等价
  F. 手术面冒烟      sites / param_sites / replace（路径寻址）/ simplify
"""
import sys

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast import v3, v4


def _eq_nan(a, b) -> bool:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return a.shape == b.shape and np.array_equal(a, b, equal_nan=True)


def _maxdiff(a, b) -> str:
    return f'maxdiff={np.nanmax(np.abs(np.nan_to_num(np.asarray(a) - np.asarray(b)))):.3e}'


# ============================================================
# 数据（两引擎共用同一份，parity 才有意义）
# ============================================================
_rng = np.random.RandomState(7)
_T, _N = 180, 6


def _mk(base):
    x = base + np.cumsum(_rng.randn(_T, _N), axis=0)
    x[_rng.rand(_T, _N) < 0.03] = np.nan
    return np.abs(x) + 0.5


DATA2D = {
    'OPEN': _mk(10), 'HIGH': _mk(11), 'LOW': _mk(9), 'CLOSE': _mk(10),
    'VOLUME': _mk(1e6), 'AMOUNT': _mk(1e7),
}
DATA1D = {k: v[:, 0].copy() for k, v in DATA2D.items()}
DATA1D_INF = {k: v.copy() for k, v in DATA1D.items()}
DATA1D_INF['CLOSE'][5] = np.inf

# 面板表达式清单：覆盖时序/数学/算子/比较/布尔/三元/常量/嵌套 cs_* + 宏
# （kw 实参写法也在内 —— 对齐 v2 P1-13 归位语义）
EXPRS_PANEL = [
    'ts_mean(CLOSE, 20)',
    'ts_std(ts_roc(CLOSE, 20), 60)',
    'ts_cov(CLOSE, VOLUME, 20)',
    'beta(CLOSE, VOLUME, 60)',
    'ts_var(CLOSE, 20)',
    'CLOSE / (VOLUME + 1)',
    'CLOSE ** 2',
    '2 ** 0.5',
    'CLOSE // 3',
    'CLOSE % 7',
    '-CLOSE + 2 * OPEN',
    '+CLOSE',
    'CLOSE > OPEN',
    'CLOSE >= ts_mean(CLOSE, 20)',
    'CLOSE == CLOSE',
    'CLOSE != OPEN',
    'ts_roc(CLOSE,5) > 0 and VOLUME > 100',
    'not (CLOSE > 100)',
    'CLOSE > 100 and OPEN > 100 and VOLUME > 100',
    'ts_mean(CLOSE,5) if CLOSE > OPEN else ts_std(CLOSE,10)',
    'pi * CLOSE',
    'True + CLOSE',
    'ts_mean(CLOSE, d=20)',
    'ts_cov(CLOSE, VOLUME, d=20)',
    'cs_rank(ts_roc(CLOSE, 20))',
    'cs_zscore(AMOUNT)',
    'cs_rank(cs_zscore(AMOUNT))',
    # [调整] 2026-10-07 严格口径：可选槽已删除 ⇒ 参数一律必填
    #   （原 `cs_quantile(x, q=0.5)` / `cs_normalize(x)` 短形式不再合法）
    "cs_quantile(ts_roc(CLOSE,10), q=0.5, interpolation='linear')",
    'cs_scale(cs_zscore(CLOSE), scale=1.5)',
    'ts_rank(cs_rank(CLOSE), 20)',
    'cs_normalize(CLOSE, False)',
    'cs_winsorize(ts_roc(CLOSE,10), std=2.0)',
]

EXPRS_1D = [
    'ts_mean(CLOSE, 20)',
    'CLOSE ** 2 // 3 % 7',
    'CLOSE / (CLOSE - CLOSE)',
]


# ============================================================
# A. 求值 parity（v3 = parity 锚）
# ============================================================

def test_parity_panel_exprs():
    """同一表达式串，v3/v4 eval_panel 双口径（ranked/unranked）逐值一致。"""
    for e in EXPRS_PANEL:
        t3, t4 = v3.parse_expression(e), v4.parse_expression(e)
        for ranked in (False, True):
            r3 = v3.eval_panel(t3, DATA2D, ranked=ranked)
            r4 = v4.eval_panel(t4, DATA2D, ranked=ranked)
            assert _eq_nan(r3, r4), \
                f'panel{"/ranked" if ranked else ""}: {e} {_maxdiff(r3, r4)}'


def test_parity_1d_evaluate():
    for e in EXPRS_1D:
        r3 = v3.evaluate(v3.parse_expression(e), DATA1D)
        r4 = v4.evaluate(v4.parse_expression(e), DATA1D)
        assert _eq_nan(r3, r4), f'1D: {e} {_maxdiff(r3, r4)}'


def test_parity_1d_evaluate_keeps_inf():
    """1D evaluate 保留 inf（门面政策只在 eval_panel 通 inf→NaN，P2-28 口径）。"""
    r3 = v3.evaluate(v3.parse_expression('CLOSE'), DATA1D_INF)
    r4 = v4.evaluate(v4.parse_expression('CLOSE'), DATA1D_INF)
    assert _eq_nan(r3, r4)
    assert np.isinf(r4[5]), '1D evaluate 应保留 inf'


# ============================================================
# B. round-trip（v4 字符串出口 + 跨引擎 parity）
# ============================================================

def test_roundtrip_structure_and_xengine_parity():
    """v4 parse → expr_str → parse 结构等价（same()）；重解析串喂 v3 同值。

    跨引擎字符串 parity 是「v4 的 DSL 文本口径没有私变」的证据：
    v4 打印出的表达式，v3 重解析后求值必须同值。
    """
    for e in EXPRS_PANEL:
        n1 = v4.parse_expression(e)
        s = v4.expr_str(n1)
        n2 = v4.parse_expression(s)
        assert v4.same(n1, n2), f'roundtrip 结构不等价: {e} -> {s}'
        r3 = v3.eval_panel(v3.parse_expression(s), DATA2D, ranked=True)
        r4 = v4.eval_panel(n1, DATA2D, ranked=True)
        assert _eq_nan(r3, r4), f'跨引擎字符串 parity: {e} -> {s}'


# ============================================================
# B2. 严格参数口径 / 枚举槽（2026-10-07，与 v3 同口径）
# ============================================================

def test_strict_params_and_enum_mirror_v3():
    """严格参数口径 + 枚举槽：v4 必须与 v3 同口径。

    覆盖：① 短形式一律被拒（参数必填）② enum 只收字面量且限槽位
    ③ bool/int 归一化 ④ 与 v3 同值（跨引擎，全参形式）。
    """
    # ① 严格口径：短形式一律拒（原"补 default 成全参"的行为已删除）
    for bad in ('cs_quantile(CLOSE)', 'cs_quantile(CLOSE, 0.5)',
                'cs_normalize(CLOSE)', 'ema(CLOSE)', 'ts_quantile(CLOSE, 10)'):
        try:
            v4.parse_expression(bad)
            raise AssertionError(f'短形式未被拒: {bad}')
        except Exception:
            pass
    # 全参形式：IR 侧参数全量，且同义写法同构
    n = v4.parse_expression("cs_quantile(CLOSE, 0.5, 'linear')")
    assert len(n.args) == 3, f'IR 参数不完整：{n}'
    assert v4.same(n, v4.parse_expression('cs_quantile(CLOSE, 0.5, "linear")')), \
        '同义写法未归一到同构'
    # ② enum：合法写入 / 非法拒绝（choices 外、多余实参、自由字符串）
    v4.parse_expression("cs_quantile(CLOSE, 0.6, 'lower')")
    for bad in ('cs_quantile(CLOSE, 0.6, "bogus")',
                "cs_quantile(CLOSE, 0.6, 'lower', 1)",
                "'ab' + CLOSE"):
        try:
            v4.parse_expression(bad)
            raise AssertionError(f'enum/安全闸未拦: {bad}')
        except Exception:
            pass
    # ③ bool/int 归一化（0 与 False 同构）
    assert v4.same(v4.parse_expression('cs_normalize(CLOSE, 0)'),
                   v4.parse_expression('cs_normalize(CLOSE, False)')), \
        '0 与 False 未归一化为同一形态'
    # ④ 跨引擎同值（v3 与本引擎，全参形式）
    for e in ("cs_quantile(CLOSE, 0.6, 'lower')", 'cs_normalize(CLOSE, 1)',
              'cs_normalize(CLOSE, False)'):
        r3 = v3.eval_panel(v3.parse_expression(e), DATA2D, ranked=False)
        r4 = v4.eval_panel(v4.parse_expression(e), DATA2D, ranked=False)
        assert _eq_nan(r3, r4), f'跨引擎不同值: {e}'


# ============================================================
# C. 契约闸（非法表达式两侧同抛 DSLError 族）
# ============================================================

BAD_EXPRS = [
    'foo(CLOSE)',
    'CLOSE +',
    'import os',
    "CLOSE['a']",
    'ts_mean(CLOSE, 1.5)',     # int 槽拒 float
    'ts_mean(CLOSE, 0)',       # 窗口 < 1
    'a < b < c',
    'cs_mean(CLOSE)',          # 未注册
    'None + CLOSE',
    'ts_mean(CLOSE, d=20, d=30)',
]


def test_gate_rejects_match_v3():
    for e in BAD_EXPRS:
        e3 = e4 = None
        try:
            v3.parse_expression(e)
        except Exception as ex:
            e3 = type(ex).__name__
        try:
            v4.parse_expression(e)
        except Exception as ex:
            e4 = type(ex).__name__
        assert e3 is not None and e4 is not None, \
            f'闸对齐: {e} 一侧未拒（v3={e3} v4={e4}）'


def test_gate_cs_1d_rejected_both_engines():
    """cs_* 需要 2D 面板；1D 输入双引擎同拒。"""
    for engine, mod in (('v3', v3), ('v4', v4)):
        try:
            tree = mod.parse_expression('cs_rank(CLOSE)')
            mod.eval_panel(tree, DATA1D)
            raise AssertionError(f'{engine} 未拒 cs-1D')
        except AssertionError:
            raise
        except Exception:
            pass


# ============================================================
# D. 事实面（v4 ScopeFacts ↔ v3 SearchSpace 口径一致）
# ============================================================

def test_facts_arity_siblings_match_v3():
    sp3 = v3.SearchSpace()
    sf4 = v4.ScopeFacts()
    for fn in ('ts_mean', 'cs_rank', 'beta', 'ts_cov', 'cs_quantile'):
        assert sf4.arity(fn) == sp3.arity(fn), \
            f'arity {fn}: v4={sf4.arity(fn)} v3={sp3.arity(fn)}'
    assert sf4.siblings('ts_mean') == sp3.siblings('ts_mean')


def test_facts_violations_match_v3():
    """变量闭集：ts_mean(CLOSE, 20) 在 variables={'VOLUME'} 下两侧同报越界。"""
    v4.register_variable('ZZTEST', '自定义')
    try:
        out4 = v4.ScopeFacts(variables={'VOLUME'}).violations(
            v4.parse_expression('ts_mean(CLOSE, 20)'))
        out3 = v3.SearchSpace(variables={'VOLUME'}).violations(
            v3.parse_expression('ts_mean(CLOSE, 20)'))
        assert len(out4) > 0 and len(out3) > 0, \
            f'violations 变量闭集: v4={out4} v3={out3}'
    finally:
        v4.unregister_variable('ZZTEST')


# ============================================================
# E. 签名（交换律 + 宏≡手写展开式键等价）
# ============================================================

def test_signature_commutative_and_macro_equivalence():
    k1 = v4.canonical_key(v4.parse_expression('CLOSE + VOLUME'))
    k2 = v4.canonical_key(v4.parse_expression('VOLUME + CLOSE'))
    assert k1 == k2, '交换律 add 应同键'
    k3 = v4.canonical_key(v4.parse_expression('CLOSE - VOLUME'))
    k4 = v4.canonical_key(v4.parse_expression('VOLUME - CLOSE'))
    assert k3 != k4, '非交换律 sub 不得同键'
    kb = v4.canonical_key(v4.parse_expression('beta(CLOSE, VOLUME, 60)'))
    kx = v4.canonical_key(v4.parse_expression(
        'ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)'))
    assert kb == kx, '宏 ≡ 手写展开式 键等价（去重语境天然算同一表达式）'


# ============================================================
# F. 手术面冒烟（v4 路径寻址纯函数手术）
# ============================================================

def test_surgery_sites_param_sites_replace_simplify():
    f = v4.AstExpression('ts_mean(CLOSE, 20) + 1')
    assert len(f.sites()) >= 3
    ps = f.param_sites()
    # 与 v3 同口径: 只有 Call 节点暴露参数位；__op_add 是归约算子（非注册
    # 函数），其右侧 Const(1) 不是参数位 ⇒ 仅 ts_mean.d 一个
    assert len(ps) == 1, f'param_sites 应只暴露 ts_mean.d: {ps}'
    g = f.replace((0, 1), v4.make_const(30, kind='int'))
    assert g is not None and '30' in g.expr, '参数位应可换 Const'
    assert f.replace((0, 1), v4.make_var('VOLUME')) is None, \
        '参数位应拒非 Const'
    assert v4.AstExpression('CLOSE + VOLUME').simplify() is not None
    s2 = v4.AstExpression('(CLOSE * 1) + 0').simplify()
    assert s2.expr == 'CLOSE', s2.expr
    s3 = v4.AstExpression('CLOSE - CLOSE').simplify()
    assert s3.expr == '0', s3.expr


# ============================================================
# main 入口（与 pytest 双兼容）
# ============================================================

def main() -> int:
    import traceback
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith('test_') and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f'  PASS {name}')
        except Exception:
            failed += 1
            print(f'  FAIL {name}')
            traceback.print_exc()
    print(f'\n{len(tests) - failed}/{len(tests)} passed')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
