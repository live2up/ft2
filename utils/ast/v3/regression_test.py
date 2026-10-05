# -*- coding: utf-8 -*-
"""utils/ast/v3 回归测试 — v2↔v3 逐位 parity 是验收红线

架构位置:
  v3 验收红线（非运行时模块，仅供 pytest / 直跑）。经顶层契约面导入 v3，
  并只读导入 v2 做 parity 对比（v3 不回写 v2）。

内部函数关系:
  _make_data → 生成 2D 面板与 1D 两份共用数据（模块级 DATA / DATA_1D，
  两引擎喂同一份才有 parity 意义）；
  _bits / _assert_parity → 同表达式喂 v2/v3 双求值，tobytes 逐位对比；
  用例组 A–G 分别覆盖: parity（时序/数学/cs/宏/1D）、宏降维、契约闸、
  动态参数、签名一套、SearchSpace、声明冻结（FuncSpec pickle）。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest utils/ast/v3/regression_test.py -q
      python utils/ast/v3/regression_test.py

用例组:
  A. v2↔v3 parity   时序/数学/比较/布尔/IfExp + 嵌套 cs_* + beta 宏
                    （同数据同表达式，eval_panel 输出 tobytes 逐位一致）
  B. 宏降维          parse 后树中无宏节点；宏套宏注册期拒绝；展开产物过原语闸
  C. 契约闸          缺/多参、窗口 0/-1/20.5、NaN 字面量、硬域越界、
                    非法 kwarg、字符串常量 → parse 期 DSLSecurityError
  D. 动态参数        子树实参求值后 NaN → 运行期 DSLParamError（两种 strict 上浮）
  E. 签名一套        交换律稳定（A+B≡B+A）、真深度、subtree_keys
  F. SearchSpace     arity/采样确定性/变量闭集/诊断隔离/越界拒绝
  G. 声明冻结        FuncSpec 可 pickle（v2 P2-3 治本）；契约面精确
"""
import ast
import pickle
import random
import sys

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast.v3 import (
    DSLError, DSLParamError, DSLSecurityError, DSLSyntaxError, FuncSpec,
    FUNC_REGISTRY, MACROS, SearchSpace, ScopeError, canonical_key,
    eval_panel, evaluate, expr_str, get_functions, grammar_spec_compact,
    is_valid_variable, make_call, make_const, make_var, normalize_data_keys,
    param_sites, parse_expression, replace, same, simplify, sites,
    register_function, register_macro, subtree_keys, tree_depth,
    unregister_function, unregister_macro, AstExpression,
)
from utils.ast.v2 import eval_panel as v2_eval_panel, evaluate as v2_evaluate
from utils.ast.v2 import parse_expression as v2_parse


# ============================================================
# 数据（两引擎共用同一份，parity 才有意义）
# ============================================================

def _make_data(T=80, N=5, seed=7):
    rs = np.random.RandomState(seed)
    base = np.cumsum(rs.randn(T, N) * 0.5 + 0.01, axis=0) + 50
    data = {
        'CLOSE': base,
        'OPEN': base * (1 + rs.randn(T, N) * 0.002),
        'HIGH': base * (1 + np.abs(rs.randn(T, N)) * 0.004),
        'LOW': base * (1 - np.abs(rs.randn(T, N)) * 0.004),
        'VOLUME': rs.rand(T, N) * 1e6 + 1e5,
        'AMOUNT': rs.rand(T, N) * 1e8 + 1e6,
    }
    data_1d = {k: v[:, 0].copy() for k, v in data.items()}
    return data, data_1d


DATA, DATA_1D = _make_data()

_TS_MATH_EXPRS = [
    'ts_mean(CLOSE, 10)',
    'ts_std(CLOSE, 20) / ts_mean(VOLUME, 5)',
    'ts_roc(CLOSE, 20) > 0',
    'ts_rank(CLOSE, 10) + ts_rank(VOLUME, 10) * 0.5',
    'logret(CLOSE)',
    'signed_power(ts_zscore(CLOSE, 20), 0.5)',
    'ts_corr(CLOSE, VOLUME, 30)',
    '(CLOSE > OPEN) and (VOLUME > 0)',
    '(CLOSE - OPEN) or (HIGH - LOW)',
    'ts_max(HIGH, 5) if ts_roc(CLOSE, 3) > 0 else ts_min(LOW, 5)',
    '-ts_delta(CLOSE, 5) + 1.0',
    'abs(ts_zscore(CLOSE, 15)) * sign(ts_delta(CLOSE, 2))',
    'not (CLOSE > OPEN)',
    'ts_quantile(CLOSE, 20, 0.5)',
    'cs_winsorize(CLOSE, 2.5)',
]

_CS_EXPRS = [
    'cs_rank(ts_delta(CLOSE, 5))',
    'cs_rank(ts_mean(CLOSE, 10)) - 0.5',
    'cs_zscore(ts_roc(CLOSE, 20))',
    'cs_rank(ts_delta(cs_rank(CLOSE), 5))',          # 嵌套 cs
    'ts_mean(cs_rank(CLOSE), 10)',                    # cs 结果再过时序
    'cs_scale(ts_std(CLOSE, 20), 1.5)',
    'cs_quantile(ts_roc(CLOSE, 10), 0.3)',
]

_MACRO_EXPRS = [
    'beta(CLOSE, VOLUME, 60)',
    'beta(CLOSE, HIGH, 20)',
    'ts_mean(beta(CLOSE, VOLUME, 60), 10)',
    # [实验] 2026-10-04 ts_var 转宏: v2 仍为 lambda 原语 / v3 为宏脱糖,
    # 两条路径必须位级一致 —— 宏≡原语 的活体对照实验
    'ts_var(CLOSE, 20)',
    'ts_mean(ts_var(CLOSE, 20), 10)',
]


def _bits(x):
    return np.asarray(x, dtype=float).tobytes()


def _assert_parity(expr, data, ranked=False, strict=False):
    t2 = v2_parse(expr)
    t3 = parse_expression(expr)
    r2 = v2_eval_panel(t2, data, ranked=ranked, strict=strict)
    r3 = eval_panel(t3, data, ranked=ranked, strict=strict)
    assert r2.shape == r3.shape, f'{expr}: shape {r2.shape} vs {r3.shape}'
    assert _bits(r2) == _bits(r3), f'{expr}: v2↔v3 输出非逐位一致'


# ============================================================
# A. v2↔v3 parity
# ============================================================

def test_parity_ts_math_2d():
    for expr in _TS_MATH_EXPRS:
        _assert_parity(expr, DATA, ranked=False)


def test_parity_ts_math_ranked():
    for expr in _TS_MATH_EXPRS:
        _assert_parity(expr, DATA, ranked=True)


def test_parity_cs_expressions():
    for expr in _CS_EXPRS:
        _assert_parity(expr, DATA, ranked=False)
        _assert_parity(expr, DATA, ranked=True)


def test_parity_macro_beta():
    for expr in _MACRO_EXPRS:
        _assert_parity(expr, DATA, ranked=False)
        _assert_parity(expr, DATA, ranked=True)


def test_parity_1d_evaluate():
    for expr in ['ts_mean(CLOSE, 10)', 'ts_roc(CLOSE, 5) > 0',
                 'signed_power(ts_zscore(CLOSE, 20), 0.75)']:
        r2 = v2_evaluate(v2_parse(expr), DATA_1D)
        r3 = evaluate(parse_expression(expr), DATA_1D)
        assert _bits(r2) == _bits(r3), f'{expr}: 1D 非逐位一致'


def test_parity_1d_eval_panel_inf_to_nan():
    # 1/0 → inf：门面政策 inf→NaN（1D 与 2D 同政策）
    expr = 'CLOSE / (CLOSE * 0)'
    t2, t3 = v2_parse(expr), parse_expression(expr)
    r2 = v2_eval_panel(t2, DATA)
    r3 = eval_panel(t3, DATA)
    assert _bits(r2) == _bits(r3)
    assert np.isinf(r3).sum() == 0


# ============================================================
# B. 宏降维
# ============================================================

def test_macro_desugared_no_macro_node():
    """[改写] 2026-10-05：宏**保留在树里**，脱糖推迟到编译期。

    原断言 `assert 'beta' not in fns` + `== {'ts_cov','ts_std'}` 锁的是
    **parse 期展开**这一被本次重构推翻的旧行为（它的目的：让 GP 变异算子
    能统一处理宏 ⇒ 但 parse 期展开恰恰使宏在树上消失、GP 看不到它）。

    现改为正向断言：树里**有**宏节点（宏 ≈ 可派生原语，对外同形）；
    「展开产物」这一事实改由 `test_macro_desugared_at_compile_only` 守
    （运行期/编译结果仍是纯原语）。
    """
    tree = parse_expression('beta(CLOSE, VOLUME, 60)')
    fns = get_functions(tree)
    assert 'beta' in fns, '宏应保留为树节点（与原语同形）'
    assert fns == ['beta'], f'宏体不应对外暴露: {fns}'


def test_macro_desugared_at_compile_only():
    """[新增] 2026-10-05：宏在**编译期**展开，运行期链上无宏。

    展开时机由 parse 移到 compile（`compiler._build_call`）——树里保留宏是
    为了让外部算法统一写；编译时展开则保证**运行期仍无宏路径**（既有性能
    结论不变），且数值与「parse 期展开」逐位一致。
    """
    from .compiler import compile_expr
    tree = parse_expression('beta(CLOSE, VOLUME, 60)')
    assert 'beta' in get_functions(tree), 'parse 后应保留宏节点'
    # 编译闭包链：宏已在编译期展开 ⇒ 链上无宏调用
    #   注意：compile_expr 返回的闭包作用于**单列 1D**（内核口径），
    #   2D 面板路径走 eval_panel（内部逐列）。
    closure = compile_expr(tree, {'CLOSE', 'VOLUME'})
    col = {'CLOSE': DATA['CLOSE'][:, 0], 'VOLUME': DATA['VOLUME'][:, 0]}
    out = np.asarray(closure(col), dtype=float)
    ref = np.asarray(eval_panel(
        parse_expression('ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)'),
        DATA), dtype=float)[:, 0]
    np.testing.assert_array_equal(out, ref)   # 展开求值与手写展开式逐位一致


def test_macro_arity_and_kw_rejected_at_parse():
    """宏 arity 闸：缺参/多参仍拒；**关键字实参现被接受**（对齐 v2）。

    [变更] 2026-10-05：原第三条 `beta(CLOSE, VOLUME, d=60)` 也在「应拒」列表里
    （D1：v3 parse 期展开按位置绑定 ⇒ 拒 kw）。**脱糖推迟到编译期后**，宏的
    arity 闸改走「按 `FuncSpec.params` 归位」，kw 按形参名绑定 ⇒ **该写法
    变为合法**，与 v2（P1-13 Python 签名绑定）一致。
    这是本次重构**顺带消除 D1**（§5.2 待拍板项之一），非巧合 —— 故在此
    显式固化，避免将来被当成回归改回去。
    """
    for bad in ['beta(CLOSE, VOLUME)', 'beta(CLOSE, VOLUME, 20, 60)']:
        try:
            parse_expression(bad)
        except DSLSecurityError:
            continue
        raise AssertionError(f'{bad} 未被解析期闸拦截')
    # 关键字实参：按形参名归位，与手写位置实参求值一致
    a = eval_panel(parse_expression('beta(CLOSE, VOLUME, d=60)'), DATA)
    b = eval_panel(parse_expression('beta(CLOSE, VOLUME, 60)'), DATA)
    assert _bits(a) == _bits(b), 'kw 与位置实参应等价'


def test_macro_in_macro_rejected_at_register():
    try:
        register_macro('m_wrap_beta', ['x', 'd'], 'beta(x, x, d)')
    except ValueError as e:
        assert '宏套宏' in str(e) or '其他宏' in str(e)
        return
    finally:
        unregister_macro('m_wrap_beta')
    raise AssertionError('宏套宏未被注册期拒绝')


def test_native_macro_seed_expansion_and_parity():
    """v3 原生注册宏（GP/MCTS 种子语义）→ 展开正确 + 求值正确。"""
    register_macro('mom_ratio', ['x', 'fast', 'slow'],
                   'ts_roc(x, fast) / (ts_roc(x, slow) + 1.0)',
                   description='动量比: 短窗ROC/长窗ROC')
    try:
        tree = parse_expression('mom_ratio(CLOSE, 5, 20)')
        # [改写] 2026-10-05：宏保留在树里（脱糖移到编译期），故 parse 后
        # 应见宏节点本身；「展开求值 == 手写展开式」由求值侧继续验证。
        assert set(get_functions(tree)) == {'mom_ratio'}, get_functions(tree)
        r3 = eval_panel(tree, DATA)
        manual = parse_expression(
            'ts_roc(CLOSE, 5) / (ts_roc(CLOSE, 20) + 1.0)')
        assert _bits(r3) == _bits(eval_panel(manual, DATA))
    finally:
        unregister_macro('mom_ratio')


# ============================================================
# C. 解析期契约闸
# ============================================================

def test_gate_arity():
    for bad in ['ts_mean(CLOSE)', 'ts_mean()', 'ts_mean(CLOSE, 5, 6)',
                'cs_rank()']:
        try:
            parse_expression(bad)
        except DSLSecurityError as e:
            assert '实参' in str(e)
            continue
        raise AssertionError(f'{bad} 未被 arity 闸拦截')


def test_gate_window_literals():
    for bad in ['ts_mean(CLOSE, 0)', 'ts_mean(CLOSE, -3)',
                'ts_mean(CLOSE, 20.5)', 'ts_mean(CLOSE, np.nan)'.replace('np.', ''),
                'ts_quantile(CLOSE, 20, 1.5)', 'ts_quantile(CLOSE, 20, -0.1)']:
        try:
            parse_expression(bad)
        except DSLSecurityError:
            continue
        raise AssertionError(f'{bad} 未被字面量闸拦截')


def test_gate_bad_kwarg_and_str_constant():
    for bad in ['ts_mean(CLOSE, w=5)', "'ab' + CLOSE"]:
        try:
            parse_expression(bad)
        except (DSLSecurityError, DSLSyntaxError):
            continue
        raise AssertionError(f'{bad} 未被解析期拒绝')


def test_soft_domain_out_of_range_allowed():
    """软域（winsorize.std）越界合法保留——只查有限性（v2 行为继承）。"""
    parse_expression('cs_winsorize(CLOSE, 1.5)')
    parse_expression('cs_winsorize(CLOSE, 9.9)')


# ============================================================
# D. 动态参数运行期闸
# ============================================================

def test_dynamic_nan_param_raises_both_strict_modes():
    # ts_std*0/0 → NaN 动态窗口 → 运行期 DSLParamError（v2 同款语义）
    expr = 'ts_mean(CLOSE, ts_std(CLOSE, 5) * 0 / 0)'
    t3 = parse_expression(expr)
    for strict in (False, True):
        try:
            eval_panel(t3, DATA, strict=strict)
        except DSLParamError:
            continue
        except DSLError as e:
            raise AssertionError(f'strict={strict} 抛了非 Param 类: {e!r}')
        raise AssertionError(f'strict={strict}: NaN 动态窗口未上浮')
    # v2 行为对照（同款上浮）
    t2 = v2_parse(expr)
    try:
        v2_eval_panel(t2, DATA, strict=False)
        raise AssertionError('v2 对照: 未上浮？')
    except ValueError:
        pass  # v2 DSLParamError 继承 ValueError


# ============================================================
# E. 签名一套
# ============================================================

def test_signature_commutative_stability():
    k1 = canonical_key(parse_expression('CLOSE + HIGH').body)
    k2 = canonical_key(parse_expression('HIGH + CLOSE').body)
    assert k1 == k2, 'CLOSE+HIGH 与 HIGH+CLOSE 应同键'
    k3 = canonical_key(parse_expression('CLOSE * VOLUME').body)
    k4 = canonical_key(parse_expression('VOLUME * CLOSE').body)
    assert k3 == k4
    k5 = canonical_key(parse_expression('CLOSE - HIGH').body)
    k6 = canonical_key(parse_expression('HIGH - CLOSE').body)
    assert k5 != k6, '非交换算子不得同键'
    k7 = canonical_key(parse_expression('CLOSE and HIGH').body)
    k8 = canonical_key(parse_expression('HIGH and CLOSE').body)
    assert k7 == k8


def test_signature_real_depth_and_subtrees():
    expr = 'ts_mean(ts_mean(ts_mean(CLOSE, 5), 5), 5)'
    tree = parse_expression(expr)
    assert tree_depth(tree.body) == 4, f'真深度应为 4, 得 {tree_depth(tree.body)}'
    keys = subtree_keys(tree, min_depth=2, max_depth=4)
    assert len(keys) >= 3, '应收集到多层子树键'
    assert all(isinstance(v, int) and v >= 1 for v in keys.values())


# ============================================================
# F. SearchSpace
# ============================================================

def test_searchspace_arity_and_sampling():
    space = SearchSpace()
    assert space.arity('ts_mean') == (2, 2)
    # [改写] 2026-10-05 元数据融合：原断言 `assert 'beta' not in space.functions`
    #   （「宏不在原语空间」）**锁的是坑存在时的行为**，非正确行为 —— 融合前
    #   `sample_function`/`arity`/`siblings`/`build_call` 对宏全部不可见
    #   （实测采样 400 次零命中、`build_call('beta')` 抛 ScopeError），
    #   与 astv2 §0.5「同一份声明被 9 个解读点各自翻译」同病。
    #   现改为正向断言：**宏与原语同表、同工具**，元数据一份、实现分流。
    assert 'beta' in space.functions, '宏须与原语同表（元数据融合）'
    assert 'ts_var' in space.functions
    assert space.arity('beta') == (3, 3), space.arity('beta')
    assert space.sample_params('beta', random.Random(0)), '宏标量槽须可采样'
    assert space.siblings('beta'), '宏须可查同元数同类'
    # 两种实现形态共存于同一张表（决定「怎么算」，不影响声明口径）
    assert FUNC_REGISTRY['ts_mean'].is_macro is False, '原语形态'
    assert FUNC_REGISTRY['beta'].is_macro is True, '宏形态'
    assert FUNC_REGISTRY['beta'].func is None, '宏无 Python 实现（parse 期展开）'


def test_macro_metadata_fused_impl_split():
    """[新增] 2026-10-05 元数据融合的核心不变量：**元数据一份、实现分流**。

    分开锁三件事（任一被破坏都是回归）：
      ① 元数据同表  —— 宏在 FUNC_REGISTRY 内，arity/采样/同类/搜索全部可用
      ② 实现分流  —— 宏在 parse 期展开，**展开后树中零宏节点残留**；
         结构签名等于其手写展开式（去重语境下天然算同一表达式）
      ③ 注销双表  —— unregister_macro 必须同时清 FUNC_REGISTRY/MACROS/分类，
         否则留下**幽灵条目**（看起来可用、实际 parse 查不到模板），
         与 astv2 P2-N4「索引与注册表脱节」同源
    """
    # ① 元数据同表：宏对 SearchSpace 六出口全部可用
    space = SearchSpace()
    assert 'beta' in space.functions
    assert space.arity('beta') == (3, 3)
    assert space.sample_params('beta', random.Random(0))
    assert space.sample_function(random.Random(0)) in space.functions

    # ② 实现分流：编译期展开（运行期链上无宏）+ 签名按展开式去重
    t = parse_expression('ts_mean(beta(CLOSE, VOLUME, 60), 10)')
    assert 'beta' in get_functions(t), 'parse 后应保留宏节点'
    from .compiler import compile_expr
    assert callable(compile_expr(parse_expression('beta(CLOSE, VOLUME, 60)'),
                                {'CLOSE', 'VOLUME'}))
    assert (canonical_key(parse_expression('beta(CLOSE, VOLUME, 60)'))
            == canonical_key(parse_expression(
                'ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)'))), \
        '宏与其手写展开式应同结构签名（去重语境天然算同一表达式）'

    # ③ 注销双表：不得留幽灵条目
    from .registry import FUNC_CATEGORIES as _CATS      # 用例局部引用，避免污染模块级 import 面
    register_macro('tmp_fuse_probe', ['x'], 'ts_mean(x, 5)')
    assert ('tmp_fuse_probe' in FUNC_REGISTRY
            and 'tmp_fuse_probe' in MACROS
            and 'tmp_fuse_probe' in _CATS.get('macro', []))
    assert unregister_macro('tmp_fuse_probe')
    assert 'tmp_fuse_probe' not in FUNC_REGISTRY, '幽灵条目：FUNC_REGISTRY 未清'
    assert 'tmp_fuse_probe' not in MACROS, 'MACROS 未清'
    assert 'tmp_fuse_probe' not in _CATS.get('macro', []), '分类索引未清'
    # 一个语义一个入口：宏不许走 unregister_function
    try:
        unregister_function('beta')
        raise AssertionError('宏应拒绝走 unregister_function（不留双路）')
    except ValueError as e:
        assert 'unregister_macro' in str(e), e


def test_macro_is_primitive_like_for_mutation():
    """[新增] 2026-10-05 **宏 ≈ 可派生原语**：对外同形 + 宏级变异可寻址。

    用户定调的目标（§1.2 转变⑤）：用宏做原语的「二次开发」，使对外运算
    （变异算子等）保持**简单通用**，不为宏单开一套。本用例把该意图固化为
    可执行断言，防止将来回退：

      ① 对外同形      宏是 Call，有 arity / 标量槽，走同一套 param_sites 判定
      ② 宏级变异可寻址 `param_sites` / `sites` 都能定位到 beta 节点
      ③ 宏体不透明    beta 内部（ts_cov.d / ts_std.d）**不暴露** ⇒ 参数
                     绑在一起动，不会撕裂「协方差窗口 = 波动率窗口」语义
      ④ 宏减层        beta 占 1 层而非展开后的多层（`max_depth` 闸口径）
    """
    from .node_ops import param_sites, sites, walk_opaque_macros

    space = SearchSpace()
    # ① 对外同形：与原语同一套判定，无特判
    assert space.arity('beta') == (3, 3), '宏应与原语同形地暴露 arity'
    t = parse_expression('ts_mean(beta(CLOSE, VOLUME, 60), 10)')

    # ② 宏级变异可寻址
    ids = [(c.func.id, i) for c, i, _ in param_sites(t)]
    assert ('beta', 0) in ids, f'宏节点应可被参数变异寻址: {ids}'
    assert any(isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'beta'
               for n in sites(t)), '宏节点应可被子树替换整体换掉'

    # ③ 宏体不透明：beta 内部不暴露
    assert ('ts_cov', 0) not in ids and ('ts_std', 0) not in ids, \
        f'宏体应对外不透明（否则变异会撕裂 beta 语义）: {ids}'
    assert len(ids) == 2, f'应只见 beta.d 与 ts_mean.d 两个位: {ids}'
    opaque_fns = {n.func.id for n in walk_opaque_macros(t)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert opaque_fns == {'ts_mean', 'beta'}, opaque_fns

    # ④ 宏减层：beta 占 1 层，不按展开后多层算
    from .parse import tree_depth
    assert tree_depth(parse_expression('beta(CLOSE, VOLUME, 60)')) <= 3, \
        '宏应显著减层（此前展开后实测 5 层，比裸 ts_cov 还深）'
    rng1, rng2 = random.Random(7), random.Random(7)
    s1 = [space.sample_params('ts_mean', rng1) for _ in range(20)]
    s2 = [space.sample_params('ts_mean', rng2) for _ in range(20)]
    assert s1 == s2, '同 seed 采样必须可复现'
    for win in s1:
        assert win[0] in (5, 10, 20, 60), f'窗口采样出池: {win}'
    pq = [space.sample_params('ts_quantile', random.Random(1))
          for _ in range(50)]
    # ts_quantile 槽序: [窗口 d(池采样), p(硬域 [0,1] 均匀采样)]
    assert all(0.0 <= p[1] <= 1.0 for p in pq), 'p 采样越硬域'
    assert all(p[0] in (5, 10, 20, 60) for p in pq), 'd 采样出池'


def test_searchspace_scope_gates():
    space = SearchSpace()
    assert 'granger_f' not in space.functions, '诊断类默认须排除'
    assert 'granger_f' in SearchSpace(allow_diagnostics=True).functions
    bad_tree = parse_expression('ts_mean(CLOSE, 5)')
    space.check(bad_tree)  # 不抛
    # 变量闭集：只允许 CLOSE
    tight = SearchSpace(variables={'CLOSE'})
    bad = parse_expression('ts_mean(HIGH, 5)')
    try:
        tight.check(bad)
    except ScopeError as e:
        assert '越出变量闭集' in str(e) or 'HIGH' in str(e)
        return
    raise AssertionError('变量越界未被拒绝')


def test_searchspace_smuggled_function_rejected():
    space = SearchSpace()
    viol = space.violations(parse_expression('ts_mean(CLOSE, 5)'))
    assert viol == []
    # 伪造树（绕过 parse 直接构造）也逃不过语法闸 —— GP 直造树场景
    fake = ast.parse('granger_f(CLOSE, VOLUME, 20, 5)', mode='eval')
    viol = space.violations(fake)
    assert any('granger_f' in v for v in viol), '越界函数须被语法闸捕获'


# ============================================================
# G. 声明冻结 + 契约面
# ============================================================

def test_funcspec_pickle():
    spec = FUNC_REGISTRY['ts_mean']
    clone = pickle.loads(pickle.dumps(spec))
    assert clone.name == spec.name and clone.n_min == spec.n_min
    assert clone.scalar_slots == spec.scalar_slots


def test_v3_native_register_unregister():
    calls = []

    def _ts_mean3(x, y, z):
        calls.append(1)
        return (x + y + z) / 3.0

    spec = register_function('ts_mean3', _ts_mean3, 'stats',
                             data_args=3,
                             description='v3 原生注册冒烟')
    assert spec.n_min == 3
    try:
        r = eval_panel(parse_expression('ts_mean3(CLOSE, OPEN, HIGH)'), DATA)
        assert r.shape == DATA['CLOSE'].shape
    finally:
        unregister_function('ts_mean3')
    try:
        parse_expression('ts_mean3(CLOSE, OPEN, HIGH)')
        raise AssertionError('注销后 parse 应失败')
    except DSLSecurityError:
        pass


def test_contract_surface_and_grammar():
    import utils.ast.v3 as v3
    for name in v3.__all__:
        assert getattr(v3, name, None) is not None, f'契约面死条目: {name}'
    spec = grammar_spec_compact()
    assert 'Macro seeds' in spec and 'beta' in spec
    assert 'ts_mean' in spec and 'cs_rank' in spec
    assert is_valid_variable('CLOSE') and is_valid_variable('REL_CLOSE_5')
    assert not is_valid_variable('not_a_var')


def test_facade_object():
    f = AstExpression('cs_rank(ts_roc(CLOSE, 20))')
    assert f.depth == 3 and f.node_count >= 5
    assert f.functions == ['cs_rank', 'ts_roc']
    assert f.variables == ['CLOSE']
    r = f.evaluate_panel(DATA, ranked=True)
    assert r.shape == DATA['CLOSE'].shape
    assert float(np.nanmin(r)) > 0 and float(np.nanmax(r)) <= 1.0


def test_astexpression_expr_str():
    f = AstExpression('ts_mean(CLOSE, 20)')
    assert f.expr == 'ts_mean(CLOSE, 20)'


# ============================================================
# H. 消费面原子化（[新增] 2026-10-04 SearchSpace 采样出口 + node_ops）
# ============================================================

def test_searchspace_sample_call_contract():
    """sample_call 造出的实参长度/类型符合声明；data_vars 路径零 rng 消耗。"""
    space = SearchSpace()
    # 全原语遍历断言：长度 = data_args + 标量槽数（不写死任何原语细节）
    for name in sorted(space.functions):
        spec = FUNC_REGISTRY[name]
        args = space.sample_call(name, random.Random(7),
                                 subtree=lambda: make_var('CLOSE'))
        assert len(args) == spec.data_args + len(spec.scalar_slots), name
        if spec.data_vars:
            assert ([getattr(a, 'id', None) for a in args[:spec.data_args]]
                    == list(spec.data_vars)), name
        else:
            assert getattr(args[0], 'id', None) == 'CLOSE'
            assert all(isinstance(a, ast.Constant)
                       for a in args[spec.data_args:]), name
    # data_vars 路径不生成子树（subtree 回调零调用）
    called = []
    space.sample_call('adx', random.Random(42),
                      subtree=lambda: called.append(1))
    assert not called


def test_searchspace_build_call_end_to_end():
    """build_call 造的树可求值（造树面 ↔ 求值面闭环）。"""
    space = SearchSpace()
    node = space.build_call('ts_mean', random.Random(11),
                            subtree=lambda: make_var('CLOSE'))
    tree = ast.Expression(body=node)
    ast.fix_missing_locations(tree)
    out = eval_panel(tree, DATA)
    assert out.shape == DATA['CLOSE'].shape


def test_searchspace_resample_slot():
    """resample_slot 只动一个槽（其余不耗随机数）；越界槽位报错。"""
    space = SearchSpace()
    spec = FUNC_REGISTRY['ts_mean']
    n = len(spec.scalar_slots)
    assert n >= 1
    rng, mirror = random.Random(3), random.Random(3)
    v = space.resample_slot('ts_mean', 0, rng)
    # 镜像同一次采样（choice 走 getrandbits，不能用 random() 比对状态）
    mirror.choice(list(spec.param_pool))
    assert rng.random() == mirror.random()      # 恰好一次消耗
    if spec.param_pool:
        assert v in list(spec.param_pool)
    try:
        space.resample_slot('ts_mean', n, rng)
        raise AssertionError('越界槽位应抛 ScopeError')
    except ScopeError:
        pass


def test_searchspace_siblings_and_function_sampling():
    space = SearchSpace()
    sib = space.siblings('ts_mean')
    ar = space.arity('ts_mean')
    assert 'ts_mean' not in sib and len(sib) > 0
    for f in sib:
        assert space.arity(f) == ar
    tiny = SearchSpace(functions={'ts_mean', 'ts_std'})
    rng = random.Random(5)
    assert tiny.sample_function(rng) in {'ts_mean', 'ts_std'}
    assert tiny.sample_function(rng, weights={'ts_mean': 1.0}) == 'ts_mean'
    try:
        tiny.sample_function(rng, weights={'ts_mean': 0.0})
        raise AssertionError('全零权重应抛 ScopeError')
    except ScopeError:
        pass


def test_param_sites_protects_float_slot():
    """[P2-10] 标量位按声明判定 —— float 位同样禁子树（不再只护 int 位）。"""
    tree = parse_expression('ts_quantile(CLOSE, 20, 0.5)')
    ps = param_sites(tree)
    assert len(ps) == 2 and all(c.func.id == 'ts_quantile' for c, _, _ in ps)
    _, _, q = ps[1]                      # 第三个实参 = float 分位 0.5
    before = expr_str(tree)
    assert replace(tree, q, make_var('CLOSE')) is False   # 子树进 float 位 → 拒
    assert expr_str(tree) == before                      # 拒绝后原树不变
    assert replace(tree, q, make_const(0.9)) is True      # 常量可换
    assert expr_str(tree) == 'ts_quantile(CLOSE, 20, 0.9)'


def test_replace_deepcopy_and_locations():
    """[P2-15] 替换深拷贝入参（来源树不被污染）+ 位置信息完整可编译。"""
    tree = parse_expression('ts_mean(CLOSE, 20)')
    donor = parse_expression('ts_std(VOLUME, 10)')
    donor_before = expr_str(donor)
    target = [n for n in sites(tree) if isinstance(n, ast.Name)][0]
    assert replace(tree, target, donor.body) is True
    assert expr_str(donor) == donor_before        # 来源树零污染
    compile(tree, '<test>', 'eval')              # 缺位置信息会炸（P2-15）
    # 函数名位不可替换
    tree2 = parse_expression('ts_mean(CLOSE, 20)')
    fname = [n for n in ast.walk(tree2.body)
             if isinstance(n, ast.Call)][0].func
    assert replace(tree2, fname, make_var('X')) is False


def test_simplify_keeps_semantics():
    before = eval_panel(parse_expression('(CLOSE * 1) + 0'), DATA)
    tree = parse_expression('(CLOSE * 1) + 0')
    simplify(tree)
    assert expr_str(tree) == 'CLOSE'
    after = eval_panel(tree, DATA)
    assert np.array_equal(np.nan_to_num(before, nan=-999.),
                          np.nan_to_num(after, nan=-999.))


def test_astexpression_surgery_flow():
    """表达式身份自带手术：改写后 expr/canonical_key/求值同步生效。"""
    f = AstExpression('ts_mean(CLOSE, 20)')
    base = AstExpression('ts_mean(CLOSE, 20)').canonical_key()
    ps = f.param_sites()
    assert len(ps) == 1
    assert f.replace(ps[0][2], make_const(30)) is True
    # [注意] make_const 统一 float 形态 → unparse 显示 30.0（语义同 30）
    assert f.expr == 'ts_mean(CLOSE, 30.0)'
    assert f.canonical_key() != base
    assert f.evaluate_panel(DATA).shape == DATA['CLOSE'].shape
    # simplify 链式 + 就地生效
    g = AstExpression('ts_mean(CLOSE, 1)').simplify()
    assert g.expr == 'ts_mean(CLOSE, 1)'
    # 自反化简 x-x → 0
    t = parse_expression('CLOSE - CLOSE')
    simplify(t)
    assert expr_str(t) == '0'


def test_make_call_arity_gate():
    assert make_call('ts_mean', [make_var('CLOSE'), make_const(20)])
    try:
        make_call('ts_mean', [make_var('CLOSE')])
        raise AssertionError('实参不足应被造树期闸拦下')
    except ScopeError:
        pass


def test_consumer_face_end_to_end():
    """消费面最小闭环（迁移参考模板）：采样 → 造树 → 变异 → 简化 → 去重 → 求值。

    全程只用 v3 契约面（SearchSpace / AstExpression / node_ops），
    **不读任何 FuncSpec 字段、不 import surgery 私有名**。
    """
    space = SearchSpace(functions={'ts_mean', 'ts_std', 'ts_rank',
                                  'ts_delta', 'abs'})
    rng = random.Random(2026)
    keys = set()
    for _ in range(20):
        name = space.sample_function(rng)
        node = space.build_call(
            name, rng,
            subtree=lambda: space.build_call(
                space.sample_function(rng), rng,
                subtree=lambda: make_var('CLOSE')))
        space.check_call(name, len(node.args))
        f = AstExpression(node)
        space.check(f.tree)                      # 范围闸：零违规
        # 变异：重采一个标量槽（按声明槽号，不数位置）
        ps = f.param_sites(space)
        if ps:
            call, slot, arg = ps[rng.randrange(len(ps))]
            new_v = space.resample_slot(call.func.id, slot, rng)
            assert f.replace(arg, make_const(new_v)) is True
        f.simplify()
        keys.add(f.canonical_key())              # 去重键
        assert f.evaluate_panel(DATA).shape == DATA['CLOSE'].shape
    assert len(keys) > 1, '20 次采样应产出多种结构'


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
