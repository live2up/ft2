"""utils/ast/v2 回归测试 — 固化历次审核修复, 防止再漂移

覆盖:
  P1-N1  CsResolver._resolve_node 丢弃 cs_* 额外参数 (std/scale/use_std/q)
  P1-N2  除法族 NaN/除零分母 → NaN (停牌日比率因子伪装 0 已修复)
  P1-N3  同名大写变量不再漏列 (函数名按调用位置排除, 原按名全局排除误伤 17 个)
  P2-N5  ts_autocorr lag=0 显式拒绝 (原恒返回 1 虚假自相关)
  P2-N4  register 覆盖清旧分类 / unregister 清全部分类
  P2-N6  宏命名空间增量同步 + 注销清理
  P2-N8  persist NaN 语义对齐 ts_step (窗口 NaN 忽略/冷启动与全 NaN → NaN)
  P2-N20 eval_panel 1D 路径保留 NaN (factor nan_to_num 残留已收口)
  P2-N19 截面排名唯一口径 min 竞争排名 (signals rank_panel 双分裂已收口)
  P3-N15 cs_* 零参数明确 DSLSecurityError (原 fall-through 到 IndexError)
  路径B  嵌套 cs_* 的 strict 透传 (调试模式内层失败不再静默 NaN)
  收口   eval_panel 门面: 维度分流 / NaN 政策 / cs_ 派发 / 排名口径

设计:
  · 主体用"注入变量法": 直接读 _CSVisitor 注入的 `_CS_RESOLVED_*` 预计算值,
    绕开 resolve() 末尾 cross_sectional_rank 的**保序掩盖**——否则 cs_scale /
    cs_normalize 的参数差异是仿射变换, 最终 rank 恒同, 测不出丢参。
  · 面板取 30 品种等间距 1..30 → 行内第一/第二极值的 z 分别为 1.675/1.559,
    均 > 1.5σ ⇒ 1.5σ 截断在两端各制造**并列值**, 使参数差异在最终 rank 上
    也可观测 (均匀分布需 N≥23 才有第二个极值越过 1.5σ 阈值, 见 z_{N-1}>1.5)。
  · 另附护栏: 无参(缺省)路径不变 / evaluate() 标量解包不变——锁住修复边界。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python utils/ast/v2/regression_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))

import numpy as np

from utils.ast.v2 import (
    CsResolver, evaluate, eval_colwise, eval_panel,
    parse_expression, cross_sectional_rank,
)
from utils.ast.v2.functions import (
    cs_normalize, cs_quantile, cs_scale, cs_winsorize, ts_quantile,
)

T, N = 5, 30
_PANEL = np.tile(np.arange(1.0, N + 1.0), (T, 1))
_DATA = {'CLOSE': _PANEL.copy()}
_CLOSE_1D = np.sin(np.arange(60, dtype=float)) * 10.0 + 100.0


def _inject(expr: str) -> np.ndarray:
    """注入变量法: 返回 _CSVisitor 注入的预计算值 (绕开最终 cross_sectional_rank)。"""
    resolver = CsResolver()
    data_norm = resolver._normalize_data({'CLOSE': _PANEL.copy()})
    node = parse_expression(expr).body
    name_node = resolver._resolve_node(node, data_norm)
    return data_norm[name_node.id]


# ============================================================
# P1-N1: cs_* 额外参数透传
# ============================================================

def test_p1_n1_winsorize_positional():
    got = _inject('cs_winsorize(CLOSE, 1.5)')
    np.testing.assert_allclose(got, cs_winsorize(_PANEL, 1.5))
    assert not np.allclose(got, cs_winsorize(_PANEL)), '缺省 4.0σ'


def test_p1_n1_winsorize_keyword():
    got = _inject('cs_winsorize(CLOSE, std=1.5)')
    np.testing.assert_allclose(got, cs_winsorize(_PANEL, 1.5))
    assert not np.allclose(got, cs_winsorize(_PANEL))


def test_p1_n1_scale_positional():
    got = _inject('cs_scale(CLOSE, 2.0)')
    np.testing.assert_allclose(got, cs_scale(_PANEL, 2.0))
    assert not np.allclose(got, cs_scale(_PANEL)), '缺省 1.0'


def test_p1_n1_quantile_positional():
    got = _inject('cs_quantile(CLOSE, 0.9)')
    np.testing.assert_allclose(got, cs_quantile(_PANEL, 0.9))
    assert not np.allclose(got, cs_quantile(_PANEL)), '缺省 0.5'


def test_p1_n1_normalize_keyword():
    got = _inject('cs_normalize(CLOSE, use_std=True)')
    np.testing.assert_allclose(got, cs_normalize(_PANEL, True))
    assert not np.allclose(got, cs_normalize(_PANEL)), '缺省 use_std=False'


def test_p1_n1_end_to_end_public_resolve():
    """公共入口 resolve() 上可见 (winsorize 截断制造并列 → rank 可辨)。"""
    got = CsResolver().resolve(parse_expression('cs_winsorize(CLOSE, 1.5)'),
                               {'CLOSE': _PANEL.copy()})
    want = cross_sectional_rank(cs_winsorize(_PANEL, 1.5))
    default = cross_sectional_rank(cs_winsorize(_PANEL))
    np.testing.assert_allclose(got, want)
    assert not np.allclose(got, default), 'resolve() 仍丢参 (退回缺省 4.0σ)'


# ============================================================
# 护栏: 修复不改变无参路径
# ============================================================

def test_guard_default_args_unchanged():
    np.testing.assert_allclose(_inject('cs_winsorize(CLOSE)'), cs_winsorize(_PANEL))
    np.testing.assert_allclose(_inject('cs_scale(CLOSE)'), cs_scale(_PANEL))
    np.testing.assert_allclose(_inject('cs_quantile(CLOSE)'), cs_quantile(_PANEL))
    np.testing.assert_allclose(_inject('cs_normalize(CLOSE)'), cs_normalize(_PANEL))


def test_guard_evaluate_scalar_unwrap_unchanged():
    """护栏: evaluate() 的标量实参解包 (位置 / 关键字) 行为不变。"""
    got_pos = evaluate(parse_expression('ts_quantile(CLOSE, 5, 0.9)'), {'CLOSE': _CLOSE_1D})
    got_kw = evaluate(parse_expression('ts_quantile(CLOSE, 5, p=0.9)'), {'CLOSE': _CLOSE_1D})
    want = ts_quantile(_CLOSE_1D, 5, 0.9)
    np.testing.assert_allclose(got_pos, want, equal_nan=True)
    np.testing.assert_allclose(got_kw, want, equal_nan=True)


# ============================================================
# 收口: eval_panel 门面 (维度分流 / NaN 政策 / cs_ 派发 / 排名口径)
# ============================================================

def test_facade_1d_dispatch():
    """1D 数据 → 直接求值, 结果与 evaluate 一致 (ranked 参数无效)"""
    tree = parse_expression('ts_mean(CLOSE, 5)')
    got = eval_panel(tree, {'CLOSE': _CLOSE_1D}, ranked=True)
    np.testing.assert_allclose(got, evaluate(tree, {'CLOSE': _CLOSE_1D}),
                               equal_nan=True)


def test_facade_2d_unranked_no_cs():
    """2D 无 cs_ 表达式 unranked → 与 eval_colwise 逐位一致"""
    tree = parse_expression('ts_mean(CLOSE, 3)')
    got = eval_panel(tree, {'CLOSE': _PANEL.copy()}, ranked=False)
    want = eval_colwise(tree, {'CLOSE': _PANEL.copy()}, T, N)
    np.testing.assert_allclose(got, want, equal_nan=True)


def test_facade_2d_unranked_cs_works():
    """2D cs_ 表达式 unranked → cs_ 变换生效 (旧版逐列退化全 NaN 的陷阱已消除)"""
    got = eval_panel(parse_expression('cs_winsorize(CLOSE, 1.5)'),
                     {'CLOSE': _PANEL.copy()}, ranked=False)
    np.testing.assert_allclose(got, cs_winsorize(_PANEL, 1.5))
    assert not np.isnan(got).all(), 'cs_ unranked 退化为全 NaN'


def test_facade_ranked_matches_rank_core():
    """2D ranked → 唯一口径 cross_sectional_rank (_cs_rank_core)"""
    tree = parse_expression('ts_mean(CLOSE, 3)')
    got = eval_panel(tree, {'CLOSE': _PANEL.copy()}, ranked=True)
    vals = eval_colwise(tree, {'CLOSE': _PANEL.copy()}, T, N)
    np.testing.assert_allclose(got, cross_sectional_rank(vals), equal_nan=True)


def test_facade_1d_keeps_nan():
    """P2-N20 固化: 1D 冷启动 NaN 保留 (不 nan_to_num 伪装 0)"""
    got = eval_panel(parse_expression('ts_mean(CLOSE, 5)'), {'CLOSE': _CLOSE_1D})
    assert np.isnan(got[:4]).all(), '1D 冷启动 NaN 被转 0'
    assert not np.isnan(got[5:]).any()


def test_facade_rank_tie_min_policy():
    """P2-N19 固化: 并列排名 min 竞争口径 (非 scipy average)"""
    panel = np.array([[1.0, 2.0, 2.0, 3.0]])
    got = eval_panel(parse_expression('CLOSE'), {'CLOSE': panel}, ranked=True)
    # min 竞争排名: 1→1/4, 2→2/4 (两个并列同值), 3→4/4
    # scipy average 会给 0.25, 0.625, 0.625, 1.0
    np.testing.assert_allclose(got[0], [0.25, 0.5, 0.5, 1.0])


def test_facade_strict_raises():
    """strict=True → 列求值失败立即抛出; strict=False → 失败列置 NaN"""
    tree = parse_expression('ts_mean(CLOSE, 3)')
    bad = {'VOLUME': _PANEL.copy()}  # 表达式引用 CLOSE 但数据未提供
    got = eval_panel(tree, bad, ranked=False, strict=False)
    assert np.isnan(got).all(), '失败列应置 NaN'
    try:
        eval_panel(tree, bad, ranked=False, strict=True)
        raise AssertionError('strict=True 应抛出 RuntimeError')
    except RuntimeError:
        pass


# ============================================================
# P1-N2: 除法族 NaN/除零 → NaN
# ============================================================

def test_p1_n2_div_nan_denominator():
    """P1-N2 固化: NaN 分母 → NaN (原伪装 0.0); 真除零 → NaN"""
    vol = np.array([2.0, np.nan, 4.0, 0.0])
    data = {'CLOSE': np.array([1.0, 1.0, 3.0, 4.0]), 'VOLUME': vol}
    got = evaluate(parse_expression('CLOSE / VOLUME'), data)
    np.testing.assert_array_equal(got, [0.5, np.nan, 0.75, np.nan])
    got_f = evaluate(parse_expression('CLOSE // VOLUME'), data)
    np.testing.assert_array_equal(got_f, [0.0, np.nan, 0.0, np.nan])
    got_m = evaluate(parse_expression('CLOSE % VOLUME'), data)
    np.testing.assert_array_equal(got_m, [1.0, np.nan, 3.0, np.nan])


def test_p1_n2_div_nan_propagates_into_rank():
    """P1-N2 固化: 停牌列的 NaN 不再以 0.0 身份参与截面排名

    行内有效值 3 个 (品种1 停牌): 0.5/1.5/2.0 → min 排名 1/3, 2/3, 3/3。
    若 NaN 仍伪装 0.0 参与排名, 品种0 会被挤出为 2/4=0.5 而非 1/3。"""
    panel = {'CLOSE': np.tile([1.0, 2.0, 3.0, 4.0], (2, 1)),
             'VOLUME': np.full((2, 4), 2.0)}
    panel['VOLUME'][:, 1] = np.nan  # 品种 1 停牌
    got = eval_panel(parse_expression('CLOSE / VOLUME'), panel, ranked=True)
    assert np.isnan(got[:, 1]).all(), '停牌列伪装 0 参与排名'
    np.testing.assert_allclose(got[0], [1 / 3, np.nan, 2 / 3, 1.0])
    np.testing.assert_allclose(got[1], got[0])


# ============================================================
# P2-N5: ts_autocorr lag 校验
# ============================================================

def test_p2_n5_autocorr_lag_zero_rejected():
    """P2-N5 固化: lag=0 显式报错 (原恒返回 1.0 虚假完美自相关)"""
    x = np.sin(np.arange(40, dtype=float)) + 2.0
    try:
        evaluate(parse_expression('ts_autocorr(CLOSE, 0, 10)'), {'CLOSE': x})
        raise AssertionError('lag=0 应抛 ValueError')
    except ValueError as e:
        assert 'lag' in str(e)
    # lag=1 正常
    got = evaluate(parse_expression('ts_autocorr(CLOSE, 1, 10)'), {'CLOSE': x})
    assert len(got) == len(x)


# ============================================================
# P2-N4 / P2-N6: 注册表与宏命名空间一致性
# ============================================================

def test_p2_n4_register_overwrite_cleans_old_category():
    """P2-N4 固化: 覆盖注册后函数只挂在新分类 (原双分类 = GP 变相加权)"""
    from utils.ast.v2 import register_function, unregister_function, FUNC_CATEGORIES
    try:
        register_function('p2n4_probe', lambda x: x, category='math')
        assert 'p2n4_probe' in FUNC_CATEGORIES['math']
        register_function('p2n4_probe', lambda x: x + 1, category='trend')
        hits = [c for c, names in FUNC_CATEGORIES.items() if 'p2n4_probe' in names]
        assert hits == ['trend'], f'残留旧分类: {hits}'
    finally:
        unregister_function('p2n4_probe')
    ghosts = [c for c, names in FUNC_CATEGORIES.items() if 'p2n4_probe' in names]
    assert ghosts == [], '注销后幽灵条目残留'


def test_p2_n6_macro_namespace_sync():
    """P2-N6 固化: 热注册原语对宏体立即可见; 注销后宏体不再"借尸还魂" """
    from utils.ast.v2 import (
        register_function, register_macro, unregister_function,
        unregister_macro, list_macros,
    )
    from utils.ast.v2.registry import _MACRO_NAMESPACE
    try:
        register_function('p2n6_prim', lambda x: x * 10, category='math')
        register_macro('p2n6_macro', 'p2n6_prim(x) + 1', 'math')
        assert 'p2n6_prim' in _MACRO_NAMESPACE, '热注册原语未进宏命名空间'
        got = evaluate(parse_expression('p2n6_macro(CLOSE)'),
                       {'CLOSE': np.array([1.0, 2.0])})
        np.testing.assert_allclose(got, [11.0, 21.0])
        assert unregister_function('p2n6_prim')
        assert 'p2n6_prim' not in _MACRO_NAMESPACE, '注销后命名空间残留'
    finally:
        unregister_macro('p2n6_macro')
        unregister_function('p2n6_prim')
    assert 'p2n6_macro' not in list_macros()


# ============================================================
# P1-N3: 同名变量不再漏列 (函数名按调用位置排除)
# ============================================================

def test_p1_n3_same_name_variables_listed():
    from utils.ast.v2 import get_variables
    got = get_variables(parse_expression('rsi(CLOSE, 14) + RSI + ATR'))
    assert got == ['ATR', 'CLOSE', 'RSI'], got
    # 函数名 (调用位置) 仍被排除
    assert get_variables(parse_expression('ts_roc(CLOSE, 20)')) == ['CLOSE']
    # 全量枚举: 所有与函数同名的大写变量逐一可见
    from utils.ast.v2.registry import VALID_VAR_PREFIXES, FUNC_REGISTRY
    same_names = [p for p in VALID_VAR_PREFIXES if p.lower() in FUNC_REGISTRY]
    assert len(same_names) >= 17, same_names
    for p in same_names:
        assert get_variables(parse_expression(p)) == [p], p


# ============================================================
# P2-N8: persist NaN 语义对齐 ts_step
# ============================================================

def test_p2_n8_persist_nan_aligned_ts_step():
    from utils.ast.v2.functions import _persist, _ts_step_core
    x = np.array([1.0, np.nan, 1.0, 1.0, -1.0])
    p = _persist(x, 3)
    s = _ts_step_core(x, 3)
    # 冷启动前 2 期 NaN (原 full_like(0.0) 伪装 0)
    assert np.isnan(p[:2]).all(), p
    # 窗口内 NaN 忽略: i=2 [1,nan,1] → 1; i=3 [nan,1,1] → 1; i=4 含 -1 → 0
    assert p[2] == 1.0 and p[3] == 1.0 and p[4] == 0.0, p
    # 与 ts_step 输出完全一致 (同输入同立场)
    np.testing.assert_array_equal(p, s)
    # 全 NaN 窗口 → NaN
    assert np.isnan(_persist(np.full(5, np.nan), 3)).all()


# ============================================================
# P3-N15: cs_* 零参数明确报错 (原 IndexError 崩溃)
# ============================================================

def test_p3_n15_empty_cs_call_rejected():
    from utils.ast.v2.dsl import DSLSecurityError
    p = {'CLOSE': _PANEL.copy()}
    # 外层零参数 (ranked=True 不再误判为可剥离)
    try:
        eval_panel(parse_expression('cs_rank()'), p, ranked=True)
        raise AssertionError('cs_rank() 应抛 DSLSecurityError')
    except DSLSecurityError:
        pass
    # 嵌套位置同样报错 (路径B)
    try:
        eval_panel(parse_expression('cs_rank() + 1'), p, ranked=False)
        raise AssertionError('cs_rank() + 1 应抛 DSLSecurityError')
    except DSLSecurityError:
        pass
    # 护栏: 正常带参 cs_rank 仍照常剥离
    assert eval_panel(parse_expression('cs_rank(CLOSE)'), p, ranked=True).shape == _PANEL.shape


# ============================================================
# 路径B: strict 透传 (嵌套 cs_* 内层失败可见)
# ============================================================

def test_path_b_strict_propagates():
    p = {'CLOSE': _PANEL.copy()}
    bad = parse_expression('cs_zscore(ts_mean(REL_FOO, 5))')
    # strict=False (生产): 静默 NaN, 不中断批量
    assert np.isnan(eval_panel(bad, p, ranked=True)).all()
    # strict=True (调试): 内层失败经 RuntimeError 链可见 (原恒静默)
    try:
        eval_panel(bad, p, ranked=True, strict=True)
        raise AssertionError('strict=True 应抛内层求值失败')
    except RuntimeError as e:
        assert '第' in str(e), str(e)


def main() -> int:
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith('test_') and callable(v)]
    print('=' * 60)
    print('utils/ast/v2 回归测试')
    print('=' * 60)
    failed = []
    for name, fn in tests:
        try:
            fn()
            print(f'  OK   {name}')
        except Exception as e:  # noqa: BLE001 — 汇总所有失败后一次性报告
            failed.append(name)
            print(f'  FAIL {name}\n        {type(e).__name__}: {e}')
    print('-' * 60)
    if failed:
        print(f'{len(failed)}/{len(tests)} 失败: {failed}')
        return 1
    print(f'{len(tests)}/{len(tests)} 全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
