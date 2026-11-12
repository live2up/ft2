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
  H. 严格参数 + 枚举槽  [调整] 2026-10-07（用户拍板「按严格的参数管理 ast v3」）：
                    参数一律必填（简写全表必拒、全参必收）、enum choices 闸、
                    字符串位置红线、bool↔int 归一化、结构对账 + 内核默认值台账
                    锁死、内核默认值域一致性、v2 简写 ≡ v3 全参的迁移保语义
  I. 常量值域        枚举 str 槽（cs_quantile.interpolation）入键 + bool 路由同 token
                    （2026-10-22 常量值域收口，规则对齐 v4 values.const_semantic_token）
"""
import ast
import pickle
import random
import sys

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast.v3 import (
    CALLABLES, DSLError, DSLParamError, DSLSecurityError,
    DSLSyntaxError, FuncSpec, MACROS, ScopeError, SearchSpace, by_category,
    FUNC_CATEGORIES, canonical_key, compile_expr, cross_sectional_rank,
    eval_panel, evaluate,    expr_str, get_functions, get_variables, grammar_spec_compact,
    is_cross_sectional, is_valid_variable, list_macros, make_call, make_const,
    make_var, normalize_data_keys, param_sites, parse_expression, replace,
    same, simplify, sites, slots_from_declaration, subtree_keys, tree_depth,
    walk_opaque_macros,
    # [新增] 2026-10-07 严格参数口径：台账 + 域一致性闸 + 结构对账
    IMPL_DEFAULT_LEDGER, audit_declaration, impl_defaults_of,
    check_impl_default_ledger, check_impl_default_in_domain,
    register_function, register_macro, register_variable,
    unregister_function, unregister_macro, unregister_variable,
    AstExpression, FUNC_REGISTRY,
)

# [修复] 2026-10-05 阶段 1（原 §5.0 B5）：本文件原先混用「顶层绝对导入
#   utils.ast.v3」与「函数内相对导入 from .registry / .compiler / .node_ops」，
#   而工作区根存在 ft2/__init__.py ⇒ pytest 沿 __init__.py 上溯把本模块加载为
#   `ft2.utils.ast.v3.regression_test`，相对导入解析到**另一份** v3 实例
#   ⇒ 同一引擎被实例化两次、两张注册表，`test_macro_metadata_fused_impl_split`
#   跨实例比较必然失败（37/38）。现统一走顶层契约面（AGENTS.md「消费端一律经
#   utils.ast.v3 顶层 import」），单实例，38/38 可复现。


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
    # [调整] 2026-10-07 严格口径 + 枚举槽的现实：`cs_quantile` 在 v2 与 v3 之间
    #   **没有共同可写的形态** —— v2 的 DSL 完全不支持字符串常量（求值期
    #   `不支持的常量类型: str`），而 v3 严格口径下 interpolation 槽必填。
    #   故本 parity 列表用 bool 形参的 `cs_normalize`（v2/v3 都收 bool）；
    #   cs_quantile 的跨版本**值等价**由
    #   （原 `test_migration_v2_shorthand_equals_v3_full_form` 已随 ast v2 删除。）
    'cs_normalize(ts_roc(CLOSE, 10), False)',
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


# ============================================================
# A. 求值冒烟（ast v2 已删除，原「v2↔v3 parity」组退役）
# ============================================================

def test_eval_smoke_2d():
    """v3 自检：时序/截面/宏表达式均可编译求值，形状与面板一致。"""
    for expr in _TS_MATH_EXPRS + _CS_EXPRS + _MACRO_EXPRS:
        for ranked in (False, True):
            r = eval_panel(parse_expression(expr), DATA, ranked=ranked)
            assert r.shape == DATA['CLOSE'].shape, expr


def test_eval_smoke_1d():
    for expr in ['ts_mean(CLOSE, 10)', 'ts_roc(CLOSE, 5) > 0',
                 'signed_power(ts_zscore(CLOSE, 20), 0.75)']:
        r = evaluate(parse_expression(expr), DATA_1D)
        assert r.shape == DATA_1D['CLOSE'].shape, expr


def test_eval_inf_to_nan():
    # 1/0 → inf：门面政策 inf→NaN
    r = eval_panel(parse_expression('CLOSE / (CLOSE * 0)'), DATA)
    assert np.isinf(r).sum() == 0


def test_pow_preserves_bucket_magnitude():
    """[新增] 2026-11-12 回归：** 不得因底数超 1e6 而退化（对应底数钳位缺陷）。

    DATA / DATA_1D 的 AMOUNT 约 1e6~1e8，**本来就在缺陷区间内**；此前无任何
    用例断言 x**2 == x*x，故缺陷长期未被发现。取证：ast修复提示词.md。
    """
    for dd in (DATA_1D, DATA):
        # ① 语义一致性：x**2 必须等于 x*x
        a = np.asarray(eval_panel(parse_expression('AMOUNT ** 2'), dd), dtype=float)
        b = np.asarray(eval_panel(parse_expression('AMOUNT * AMOUNT'), dd),
                       dtype=float)
        assert np.allclose(a, b, rtol=1e-12, equal_nan=True), \
            'AMOUNT**2 与 AMOUNT*AMOUNT 不一致 —— 底数仍在被钳位'
        # ② 不得退化为常数（旧实现在此恒为 1e12）
        fin = a[np.isfinite(a)]
        assert len(np.unique(fin)) > 50, 'AMOUNT**2 退化为常数'
        # ③ 宏传播：ts_var 不得退化（1D 上直接比对）
        if dd is DATA_1D:
            v = np.asarray(eval_panel(parse_expression('ts_var(AMOUNT, 60)'), dd),
                           dtype=float)
            s = np.asarray(eval_panel(
                parse_expression('ts_std(AMOUNT, 60) * ts_std(AMOUNT, 60)'), dd),
                dtype=float)
            assert np.allclose(v, s, rtol=1e-12, equal_nan=True), \
                'ts_var 宏与显式乘法不一致'
    # ④ 小量级不受影响（防修复引入回归）
    c = np.asarray(eval_panel(parse_expression('CLOSE ** 2'), DATA_1D), dtype=float)
    d = np.asarray(eval_panel(parse_expression('CLOSE * CLOSE'), DATA_1D),
                   dtype=float)
    assert np.allclose(c, d, rtol=1e-12, equal_nan=True)
    # ⑤ beta 宏分母不得退化
    y = np.asarray(eval_panel(parse_expression('beta(CLOSE, AMOUNT, 60)'),
                              DATA_1D), dtype=float)
    assert np.isfinite(y).sum() > 0 and np.unique(y[np.isfinite(y)]).size > 10, \
        'beta 宏分母可能退化为常数 1e12'


def test_pow_overflow_to_nan_not_clamp():
    """[新增] 2026-11-12 回归：溢出转 NaN，不返回截断假值。"""
    dd = {k: v.copy() for k, v in DATA_1D.items()}
    dd['CLOSE'] = np.full_like(dd['CLOSE'], 1e200)
    out = np.asarray(eval_panel(parse_expression('CLOSE ** 10'), dd), dtype=float)
    assert np.all(~np.isfinite(out)), '溢出应转 NaN，而不是截断成有限假值'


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
    from utils.ast.v3 import compile_expr as _ce   # 单实例（见文件头 B5 说明）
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
    except DSLError as e:      # [重构] 2026-10-05 阶段 1：宏闸失败形态统一为 DSLError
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
    assert callable(compile_expr(parse_expression('beta(CLOSE, VOLUME, 60)'),
                                {'CLOSE', 'VOLUME'}))
    assert (canonical_key(parse_expression('beta(CLOSE, VOLUME, 60)'))
            == canonical_key(parse_expression(
                'ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)'))), \
        '宏与其手写展开式应同结构签名（去重语境天然算同一表达式）'

    # ③ 注销：单表 + 派生视图，不得留幽灵条目
    #    [重构] 2026-10-05 阶段 1（D1/D2）：分类索引与宏表已改派生 ⇒ 断言口径
    #    从"清了三张表"改为"主表已清 + 两个派生视图自动跟随"。
    register_macro('tmp_fuse_probe', ['x'], 'ts_mean(x, 5)')
    probe_cat = CALLABLES['tmp_fuse_probe'].category
    assert ('tmp_fuse_probe' in CALLABLES
            and 'tmp_fuse_probe' in MACROS
            and 'tmp_fuse_probe' in CALLABLES
            and 'tmp_fuse_probe' in by_category(probe_cat))
    assert unregister_macro('tmp_fuse_probe')
    assert 'tmp_fuse_probe' not in CALLABLES, '主表未清'
    assert 'tmp_fuse_probe' not in MACROS, '宏派生视图未跟随'
    assert 'tmp_fuse_probe' not in by_category(probe_cat), '分类派生视图未跟随'
    # 一个语义一个入口：宏不许走 unregister_function
    try:
        unregister_function('beta')
        raise AssertionError('宏应拒绝走 unregister_function（不留双路）')
    except DSLError as e:
        assert 'unregister_macro' in str(e), e
    # [新增] 2026-10-05 阶段 1（D3 守卫对称）：原语名也不许撞宏名
    try:
        register_function('beta', lambda x, y, d: x, 'relation',
                          data_args=2,
                          slots=(('d', 'int', None, None, (20,), False),))
        raise AssertionError('宏名应拒绝走 register_function（不留双路）')
    except DSLError as e:
        assert 'register_macro' in str(e), e
    assert CALLABLES['beta'].is_macro, 'beta 形态不得被原语注册覆盖'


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
    from utils.ast.v3 import param_sites as _ps, sites as _st, \
        walk_opaque_macros as _wo
    param_sites, sites, walk_opaque_macros = _ps, _st, _wo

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
    assert tree_depth(parse_expression('beta(CLOSE, VOLUME, 60)')) <= 3, \
        '宏应显著减层（此前展开后实测 5 层，比裸 ts_cov 还深）'
    rng1, rng2 = random.Random(7), random.Random(7)
    s1 = [space.sample_params('ts_mean', rng1) for _ in range(20)]
    s2 = [space.sample_params('ts_mean', rng2) for _ in range(20)]
    assert s1 == s2, '同 seed 采样必须可复现'
    # [2026-10-07] 原断言硬编码 (5, 10, 20, 60) —— "骨架补 40 档"（用户拍板：
    #   池从 {5,10,20,60} 扩为 {5,10,20,40,60}）时立即变红，属 B2 类
    #   「锁当前行为」的断言。此处真正要保的**不变量**是"采样值来自声明池"，
    #   故改为从声明动态取 —— 日后再调池不会再假红。
    mean_pool = CALLABLES['ts_mean'].slots[0].pool
    for win in s1:
        assert win[0] in mean_pool, f'窗口采样出池: {win}'
    pq = [space.sample_params('ts_quantile', random.Random(1))
          for _ in range(50)]
    # ts_quantile 槽序: [窗口 d(池采样), p(硬域 [0,1] 均匀采样)]
    assert all(0.0 <= p[1] <= 1.0 for p in pq), 'p 采样越硬域'
    assert all(p[0] in CALLABLES['ts_quantile'].slots[0].pool
               for p in pq), 'd 采样出池'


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
    assert clone.slots == spec.slots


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
        assert len(args) == spec.data_args + len(spec.slots), name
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
    n = len(spec.slots)
    assert n >= 1
    rng, mirror = random.Random(3), random.Random(3)
    v = space.resample_slot('ts_mean', 0, rng)
    # 镜像同一次采样（choice 走 getrandbits，不能用 random() 比对状态）
    mirror.choice(list(spec.slots[0].pool or ()))
    assert rng.random() == mirror.random()      # 恰好一次消耗
    if spec.slots[0].pool:
        assert v in list(spec.slots[0].pool)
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
# I. 核心构造不变式（[新增] 2026-10-05 阶段 1：D1/D2/D3/D4/D7）
# ============================================================

def test_single_truth_table_and_derived_views():
    """D1：**一张真相表** + 两个**派生**视图（分类 / 宏）。

    原实现有 4 张表，其中分类索引与宏表是"可从主表派生的第二份存储" ——
    两次已发生缺陷（B3 注销留幽灵、B4 注册覆盖致口径相反）都源于此。
    本用例锁死：主表是唯一存储，两个视图的读操作与主表恒等。
    """
    assert set(CALLABLES.values()) >= set()          # 主表存在
    assert MACROS is not CALLABLES                   # 视图 ≠ 主表本体
    # 视图内容 = 主表按谓词筛选
    assert set(MACROS) == {n for n, s in CALLABLES.items() if s.is_macro}
    assert set(list_macros()) == set(MACROS)
    for cat in ('trend', 'math', 'relation', 'volatility', 'cross_section'):
        assert set(by_category(cat)) == {
            n for n, s in CALLABLES.items() if s.category == cat}
    # 分类索引是派生的 ⇒ 每个条目恰好出现在一个分类里（不可能漏登记）
    all_cats = {s.category for s in CALLABLES.values()}
    assert sum(len(by_category(c)) for c in all_cats) == len(CALLABLES)


def test_no_stale_category_key_after_unregister():
    """D1 专属：反复注册/注销**不得**在分类视图里留下空键或幽灵名字。

    原缺陷：`_remove_spec` 只删名字、不回收空分类列表 ⇒ `FUNC_CATEGORIES`
    键集与 `VALID_FUNC_CATEGORIES` 漂移（实测注销后残留 `macro: []`）。
    """
    before_cats = set(FUNC_CATEGORIES)
    for i in range(10):                              # 10 轮增删
        name = f'tmp_view_{i}'
        register_macro(name, ['x'], 'ts_mean(x, 5)')
        assert name in CALLABLES and name in MACROS
        assert unregister_macro(name)
        assert name not in CALLABLES
        assert name not in MACROS
        assert name not in by_category('math')
    assert set(FUNC_CATEGORIES) == before_cats, '分类视图键集发生漂移'
    # 非宏分类键也不该被宏污染（宏默认 math 属合法分类，但名字应只出现在自己分类）
    assert 'tmp_view_0' not in by_category('math')


def test_macro_and_primitive_are_same_spec_kind():
    """D2：宏与原语是**同一种** `FuncSpec` 的两种形态（不再有第二个类/表）。

    锁死四条形态不变式（任一被破坏都是"又退回双份存储"的信号）：
      宏  ：impl is None ∧ template is not None ∧ params 非空
      原语：impl is not None ∧ template is None
    """
    macro = CALLABLES['beta']
    prim = CALLABLES['ts_mean']
    assert isinstance(macro, FuncSpec) and isinstance(prim, FuncSpec)
    assert (macro.kind, prim.kind) == ('macro', 'primitive')
    assert macro.func is None and macro.template is not None and macro.params
    assert prim.func is not None and prim.template is None and prim.params == ()
    for spec in CALLABLES.values():                  # 全表扫描
        if spec.is_macro:
            assert spec.func is None and spec.template is not None
            assert spec.params and spec.n_args == len(spec.params)
        else:
            assert spec.func is not None and spec.template is None
    # 视图元素就是主表对象本身（不是包装副本）
    assert MACROS['beta'] is CALLABLES['beta']


def test_macro_admission_gates():
    """D7：宏注册期四道闸（死参数 / 形参 / 原语白名单 / 分类合法）。"""
    # ① 死参数：形参未在宏体出现 → 拒（否则 GP 采出它而输出逐位不变）
    try:
        register_macro('tmp_dead', ['x', 'unused'], 'ts_mean(x, 5)')
        raise AssertionError('死参数应被注册期拒绝')
    except DSLError as e:
        assert 'unused' in str(e), e
    # ② 形参非小写标识符 → 拒
    try:
        register_macro('tmp_pcase', ['X'], 'ts_mean(X, 5)')
        raise AssertionError('大写形参应被拒')
    except DSLError:
        pass
    # ③ 宏体引用未注册原语 → 拒（parse 安全闸）
    try:
        register_macro('tmp_unk', ['x'], 'no_such_prim(x, 5)')
        raise AssertionError('未注册原语应被拒')
    except DSLError:
        pass
    # ④ 分类非法 → 拒（不再静默落进非法分类键）
    try:
        register_macro('tmp_cat', ['x'], 'ts_mean(x, 5)', category='macro')
        raise AssertionError('非法分类应被拒')
    except DSLError as e:
        assert '分类' in str(e), e
    # 宏套宏 → 拒
    try:
        register_macro('tmp_wrap', ['x', 'd'], 'beta(x, x, d)')
        raise AssertionError('宏套宏应被拒')
    except DSLError as e:
        assert '宏' in str(e), e
    # 默认分类必须落在合法集合内（原默认 'macro' 非法）
    spec = register_macro('tmp_ok', ['x'], 'ts_mean(x, 5)')
    try:
        assert spec.category in {s.category for s in CALLABLES.values()}
        assert spec.category != 'macro', '默认分类不得是宏专用键'
    finally:
        unregister_macro('tmp_ok')
        unregister_macro('tmp_dead') if 'tmp_dead' in CALLABLES else None
    assert not any(n.startswith('tmp_') for n in CALLABLES), '临时宏未清理干净'


# ============================================================
# H. 严格参数口径（2026-10-07 用户拍板）与枚举槽
# ============================================================

def _shorthand_of(name, spec):
    """构造"省略尾部槽"的调用（数据位照给）→ 严格口径下必须被拒。"""
    data = list(spec.data_vars) if spec.data_vars else ['CLOSE'] * spec.data_args
    return f'{name}({", ".join(data)})'


def _full_form_of(name, spec):
    """构造**全参**形式：每槽取"内核默认值（若有，已对账在域内）"或声明域内的确定值。"""
    sigmap = dict(impl_defaults_of(name))
    args = list(spec.data_vars) if spec.data_vars else ['CLOSE'] * spec.data_args
    for sl in spec.slots:
        if sl.name in sigmap:
            v = sigmap[sl.name]
        elif sl.pool:
            v = sl.pool[0]
        elif sl.kind == 'enum':
            v = (sl.choices or (None,))[0]
        elif sl.kind == 'int':
            v = int(sl.min) if sl.min is not None else 20
        elif sl.min is not None and sl.max is not None:
            v = (sl.min + sl.max) / 2
        else:
            v = 0.5
        args.append(repr(v) if isinstance(v, (str, bool)) else str(v))
    return f'{name}({", ".join(args)})'


def test_strict_params_shorthand_all_rejected():
    """严格口径：**参数一律必填** —— 台账内 38 个原语的简写全拒、全参全收。

    背景（实测）：v2 的 arity 闸取**内核签名** ⇒ 签名带默认值的 31~33 个原语
    可少传（落到默认值，其中 `tsf` 的 7 还落在声明池外）；v3 严格口径下
    arity **精确等于声明参数数** ⇒ 少传即报错，内核默认值不再进入 DSL 表面。
    [更新] 2026-10-14：33 → 36（pacf / variance_ratio / hurst）→ **38**
      （再 +mutual_info / transfer_entropy，各带 d+bins 默认值），
      "简写全拒 + 全参全收"两向覆盖随之扩到 38 个原语。
    """
    assert len(IMPL_DEFAULT_LEDGER) == 38, \
        f'台账规模变了（{len(IMPL_DEFAULT_LEDGER)}）—— 请同步本用例'
    n_rej = n_ok = 0
    for name in sorted(IMPL_DEFAULT_LEDGER):
        spec = CALLABLES[name]
        short, full = _shorthand_of(name, spec), _full_form_of(name, spec)
        try:
            parse_expression(short)
            raise AssertionError(f'简写未被拒: {short}')
        except DSLError:
            n_rej += 1
        try:
            parse_expression(full)
            n_ok += 1
        except DSLError as e:
            raise AssertionError(f'全参形式被误拒: {full}（{e}）')
    assert n_rej == n_ok == 38, f'拒 {n_rej} / 收 {n_ok}'
    # 对照：内核无默认值的原语，两边都拒
    for bad in ('ts_mean(CLOSE)', 'ts_std(CLOSE)', 'ts_sum(CLOSE)'):
        try:
            parse_expression(bad)
            raise AssertionError(f'必填槽被放行: {bad}')
        except DSLError:
            pass


# [删除] 2026-10-21：`test_migration_v2_shorthand_equals_v3_full_form` 随 ast v2
#   删除（对照基准 v2 已不存在）；v3 全参形式本身的合法性由其它用例覆盖。


def test_enum_slot_choices_gate():
    """枚举槽：只有**声明过的 choices**可写，且必须是静态字面量。"""
    spec = CALLABLES['cs_quantile']
    slots = spec.slots
    assert len(slots) == 2, f'cs_quantile 应有 2 个槽（q + interpolation），实得 {slots}'
    interp = slots[1]
    assert getattr(interp, 'kind', None) == 'enum', \
        f'第 2 槽应为 enum（实得 kind={getattr(interp, "kind", None)}）'
    assert getattr(interp, 'choices', None) and interp.choices[0] == 'linear'
    for ok in ("cs_quantile(CLOSE, 0.5, 'linear')",
               "cs_quantile(CLOSE, 0.5, 'lower')",
               'cs_quantile(CLOSE, 0.5, "higher")'):
        try:
            parse_expression(ok)
        except DSLError as e:
            raise AssertionError(f'合法 enum 实参被拒: {ok}（{e}）')
    for bad in ('cs_quantile(CLOSE, 0.5, "bogus")',      # 不在 choices
                'cs_quantile(CLOSE, 0.5, CLOSE)',        # enum 位不收子树
                "cs_quantile(CLOSE, 0.5, 'lower', 1)",   # 实参过多
                'cs_quantile(CLOSE, 0.5)',               # [严格口径] 少一个槽
                'cs_quantile(CLOSE)',                    # [严格口径] 少两个槽
                "'ab' + CLOSE"):                         # 自由字符串（安全红线）
        try:
            parse_expression(bad)
            raise AssertionError(f'enum/安全闸未拦: {bad}')
        except DSLError:
            pass
    # 语义确实不同（lower vs linear）
    #   注：N=5 时 q=0.5 的插值位置 (N-1)*q=2.0 恰好落在数据点上 ⇒ 各口径同值，
    #   必须取"落在两点之间"的 q（0.6 → 2.4）才可区分。
    a = eval_panel(parse_expression("cs_quantile(CLOSE, 0.6, 'lower')"), DATA,
                   ranked=False)
    b = eval_panel(parse_expression("cs_quantile(CLOSE, 0.6, 'linear')"), DATA,
                   ranked=False)
    assert a.tobytes() != b.tobytes(), "interpolation='lower' 未生效"


def test_enum_bool_and_int_normalization():
    """bool 枚举 + int 归一化：`cs_normalize(x, 0)` ≡ `cs_normalize(x, False)`。

    口径：canonical = 声明 `choices` 里的值（bool）；`0/1` 归一化为 `False/True`。
    [调整] 严格参数口径：`cs_normalize(x)`（1 参）**已不再合法**（参数一律必填）。
    """
    spec = CALLABLES['cs_normalize']
    slots = spec.slots
    assert len(slots) == 1, f'cs_normalize 应有 use_std 槽，实得 {slots}'
    assert getattr(slots[0], 'kind', None) == 'enum'
    assert getattr(slots[0], 'choices', None) == (False, True)
    for expr in ('cs_normalize(CLOSE, False)', 'cs_normalize(CLOSE, 0)'):
        try:
            t = parse_expression(expr)
        except DSLError as e:
            raise AssertionError(f'{expr} 被拒（{e}）')
        assert len(t.body.args) == 2, f'{expr} 未保持全参形态'
        v = t.body.args[-1].value
        assert isinstance(v, bool) and v is False, f'{expr} → {v!r} 未归一化为 bool'
    try:
        parse_expression('cs_normalize(CLOSE)')
        raise AssertionError('cs_normalize(CLOSE) 应被拒（严格口径：参数必填）')
    except DSLError:
        pass
    f = eval_panel(parse_expression('cs_normalize(CLOSE, False)'), DATA, ranked=False)
    g = eval_panel(parse_expression('cs_normalize(CLOSE, 0)'), DATA, ranked=False)
    h = eval_panel(parse_expression('cs_normalize(CLOSE, True)'), DATA, ranked=False)
    i = eval_panel(parse_expression('cs_normalize(CLOSE, 1)'), DATA, ranked=False)
    assert f.tobytes() == g.tobytes(), 'False 形态与 0 形态不等价'
    assert h.tobytes() == i.tobytes(), 'True 形态与 1 形态不等价'
    assert h.tobytes() != f.tobytes(), 'use_std 两种取值应产生不同结果'


def test_slot_schema_gates_and_default_rejected():
    """slot schema：enum 必带 choices / 不得同现 min·max·pool·hard / **禁 default**。"""
    ok = slots_from_declaration([{'name': 'e', 'kind': 'enum',
                                  'choices': ('a', 'b')}])
    assert ok[0].kind == 'enum' and ok[0].choices == ('a', 'b')
    bads = [
        {'name': 'e', 'kind': 'enum'},                                # 缺 choices
        {'name': 'e', 'kind': 'enum', 'choices': ()},                 # 空 choices
        {'name': 'e', 'kind': 'enum', 'choices': ('a',), 'min': 0},   # 同现 min
        {'name': 'e', 'kind': 'enum', 'choices': ('a',), 'pool': ('a',)},
        {'name': 'e', 'kind': 'enum', 'choices': ('a',), 'hard': True},
        {'name': 'e', 'kind': 'else'},                                # kind 枚举外
        {'name': 'd', 'kind': 'int', 'pool': (5,), 'default': 5},      # [严格口径] 禁 default
        {'name': 'e', 'kind': 'enum', 'choices': ('a',), 'default': 'a'},
    ]
    for bad in bads:
        try:
            slots_from_declaration([bad])
            raise AssertionError(f'slot schema 未拦: {bad}')
        except DSLError:
            pass
    # 旧 6 元组写法仍可用（兼容期）
    old = slots_from_declaration([('d', 'int', None, None, (5, 10), False)])
    assert old[0].kind == 'int' and old[0].pool == (5, 10)
    assert not hasattr(old[0], 'default'), 'Slot.default 应已删除（严格口径）'


def test_strict_audit_ledger_and_domain():
    """严格口径的三道对账：结构三查 + 内核便利默认值台账 + 域一致性。

    [重构] 2026-10-07：原"五项对账"里围绕 `decl.default` 的三项（必填数一致 /
    可省性 ↔ 签名默认 / default 值一致）随该字段删除而失去对象；替代物是：
      · `audit_declaration` —— 结构三查（同名 / 声明不得超出实现 / 槽数对应）
      · `IMPL_DEFAULT_LEDGER` + `check_impl_default_ledger()` —— 把"内核有默认值"
        这一事实**登记并锁死**（新增差异与台账过时都报；S1-2 删掉的
        `ARITY_MISMATCH` 清单的替代物）
      · `check_impl_default_in_domain()` —— 内核默认值必须落在声明域内
        （历史样本：tsf 默认 7 ∉ 池 (10,20,60)，已修为 20）
    """
    # ① 结构对账：全表（原语）无真错误
    bad = {n: audit_declaration(n) for n, s in CALLABLES.items()
           if not s.is_macro and audit_declaration(n)}
    assert not bad, f'声明↔签名结构对账不平: {bad}'
    # ② 台账锁死：实测集合 ≡ 台账集合
    issues = check_impl_default_ledger()
    assert issues == [], f'内核默认值台账不一致: {issues}'
    # [更新] 2026-10-14 33 → 36 → 38：第一批结构量 pacf/variance_ratio/hurst，
    #   第二批信息论依赖量 mutual_info/transfer_entropy（各带内核签名默认值，
    #   属"实现便利"）⇒ 台账同步 38 原语 / 46 槽。
    #   本哨兵按设计在此处变红并强制同步（改动动机见 core/declarations.py 同名段注释）。
    assert len(IMPL_DEFAULT_LEDGER) == 38, '台账规模变了（请同步文档与用例）'
    assert IMPL_DEFAULT_LEDGER['macd'] == ('fast', 'slow', 'signal')
    assert IMPL_DEFAULT_LEDGER['cs_quantile'] == ('q', 'interpolation')
    # ③ 域一致性：全表 0 违规，且 tsf 的声明池已确认
    viol = {n: check_impl_default_in_domain(n) for n, s in CALLABLES.items()
            if not s.is_macro and check_impl_default_in_domain(n)}
    assert not viol, f'内核默认值越域: {viol}'
    # [2026-10-07] 骨架补 40 档（用户拍板）：{5,10,20,60} → {5,10,20,40,60}。
    #   本条是**故意的哨兵**（钉住一个样本池，池被改动即红），故更新值而非动态化。
    assert CALLABLES['tsf'].slots[0].pool == (10, 20, 40, 60)
    # ④ 声明比实现多 → 仍要报（既有上界检查）
    bad2 = [{'name': 'q', 'kind': 'float', 'min': 0.0, 'max': 1.0, 'hard': True},
            {'name': 'nope', 'kind': 'int', 'pool': (1,)}]
    assert audit_declaration('cs_quantile', decl_slots=bad2), '多余声明未报'


def test_enum_slot_sampling_uses_choices():
    """采样侧：严格口径下 enum 槽**必填** ⇒ SearchSpace 必然从 choices 取值。"""
    spec = CALLABLES['cs_quantile']
    slot_idx = len(spec.slots) - 1              # interpolation
    rng = random.Random(2026)
    vals = {SearchSpace._sample_slot(spec, slot_idx, rng) for _ in range(200)}
    assert vals and vals <= set(spec.slots[slot_idx].choices), \
        f'enum 采样产出越界值: {vals}'


def test_arity_gate_is_declaration_only():
    """[重构] 2026-10-05 阶段 2（S1-2）：arity 闸**纯声明推导**（无签名口径）。

    旧实现 `n_min/n_max` 取 `inspect.signature`（32 条声明≠签名 ⇒ 少传槽位会
    落到实现默认值 = 静默算错），阶段 1 只用 `ARITY_MISMATCH` 清单暴露。
    S1-2 起闸统一走 `n_args`，双口径与清单**一并删除**。
    """
    for name, spec in CALLABLES.items():
        assert spec.n_min == spec.n_max == spec.n_args, name
        assert spec.n_args == spec.data_args + len(spec.slots), name
    # 少传槽位现在**明确报错**（不再静默用默认值）
    for expr in ('bb_width(CLOSE)', 'adx(HIGH, LOW, CLOSE)', 'ts_mean(CLOSE)'):
        try:
            parse_expression(expr)
            raise AssertionError(f'少传槽位应被拒: {expr}')
        except DSLSyntaxError:
            raise
        except DSLError:
            pass
    # 全传则合法（soft 域不拦）
    parse_expression('bb_width(CLOSE, 20)')
    parse_expression('adx(HIGH, LOW, CLOSE, 14)')
    # 宏的 arity 仍等于形参数
    assert CALLABLES['beta'].n_args == len(CALLABLES['beta'].params) == 3


def test_slot_types_explicit_and_strict():
    """[新增] 2026-10-05 阶段 2（S1-1）**显式槽类型** = 第 0 层过滤。

    ① 槽类型是**数据**（`Slot.kind`），不再从 pool 反推
    ② `int` 槽**只收 int**（拒 float / 拒 <1）—— 比 v2 严
    ③ `float` 槽接受 int（数值塔 `p=1` 合法）+ 硬域强制

    [变更] 2026-10-07：kind 枚举由 `('int','float')` 扩为含 **`'enum'`**
    （承载 bool/str 形参，用户拍板方案 A）。同步新增两条 enum 不变式：
    必带非空 `choices`、且不得与 min/max/pool/hard 同现（schema 层已强制，
    此处对**全表**复核）。
    """
    kinds = {}
    for name, spec in CALLABLES.items():
        for sl in spec.slots:
            kinds[sl.kind] = kinds.get(sl.kind, 0) + 1
            assert sl.kind in ('int', 'float', 'enum'), (name, sl)
            if sl.kind == 'enum':
                assert sl.choices, (name, sl)
                assert sl.min is None and sl.max is None and sl.pool is None \
                    and not sl.hard, (name, sl)
    assert kinds['int'] >= 60 and kinds['float'] >= 1, kinds
    assert kinds.get('enum', 0) >= 2, kinds      # cs_quantile.interpolation + cs_normalize.use_std
    # ② int 槽拒 float（旧口径 `fv == int(fv)` 会放过 20.0）
    for bad in ('ts_mean(CLOSE, 20.0)', 'ts_mean(CLOSE, 2e1)',
                'ts_mean(CLOSE, 0)', 'ts_mean(CLOSE, -3)'):
        try:
            parse_expression(bad)
            raise AssertionError(f'int 槽应拒: {bad}')
        except DSLSyntaxError:
            raise
        except DSLError:
            pass
    # ③ float 槽收 int（数值塔）+ 硬域强制
    parse_expression('ts_quantile(CLOSE, 20, 1)')
    parse_expression('ts_quantile(CLOSE, 20, 0.5)')
    for bad in ('ts_quantile(CLOSE, 20, 2)', 'ts_quantile(CLOSE, 20, -0.1)'):
        try:
            parse_expression(bad)
            raise AssertionError(f'硬域越界应拒: {bad}')
        except DSLError:
            pass
    parse_expression('cs_winsorize(CLOSE, 9.9)')      # soft 域不拦（镜像 v2）


def test_layer0_sampling_never_produces_invalid():
    """[新增] 2026-10-05 阶段 2（S1-1）第 0 层过滤的可验收判据。

    GP/MCTS 的收益点：采样器**不产生**非法参数（而非产生后丢弃）⇒ 零浪费。
    对全表 200 次/槽抽样，断言类型与值域 100% 合法。
    """
    space = SearchSpace()
    bad = 0
    for name in sorted(space.functions):
        for i, sl in enumerate(space.slots(name)):
            for seed in range(200):
                v = space.resample_slot(name, i, random.Random(seed))
                if sl.kind == 'int':
                    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                        bad += 1
                elif sl.kind == 'enum':
                    # [调整] 2026-10-07 严格口径：enum 槽**必填** ⇒ 采样必然
                    #   从 choices 抽（原"有 default 则恒取 default"分支已删除）
                    if v not in (sl.choices or ()):
                        bad += 1
                else:
                    if not isinstance(v, float):
                        bad += 1
                    if sl.hard and sl.min is not None and v < sl.min:
                        bad += 1
                    if sl.hard and sl.max is not None and v > sl.max:
                        bad += 1
    assert bad == 0, f'第 0 层过滤泄漏 {bad} 个非法参数'
    # 造树侧跟手：int 槽产 int 字面量（旧实现统一 float ⇒ 树会被自家闸拒）
    import ast as _ast
    node = space.build_call('ts_mean', random.Random(3),
                            subtree=lambda: make_var('CLOSE'))
    assert isinstance(node.args[1].value, int), _ast.unparse(node)
    # 顺带修掉的历史缺陷：expanding_percentile.p 曾被采成非法值 20
    # （旧 `('finite',)` 槽规则丢弃了 tuple pool 里的 0.1/0.5/0.9）
    vals = {space.sample_params('expanding_percentile', random.Random(s))[0]
            for s in range(50)}
    assert vals <= {0.1, 0.5, 0.9} and vals, vals


def test_domain_field_removed_and_fact_predicate():
    """D4：`domain` 字段已删，改 `is_cross_sectional(spec)` 单一事实判定。"""
    for spec in CALLABLES.values():
        assert not hasattr(spec, 'domain'), 'domain 字段应已删除（D4）'
    assert is_cross_sectional(CALLABLES['cs_rank'])
    assert not is_cross_sectional(CALLABLES['ts_mean'])
    assert not is_cross_sectional(CALLABLES['beta']), \
        '宏展开后是列域语义，不应被判为截面函数（原实现硬编码 panel）'


def test_contract_surface_has_no_dead_entries():
    """契约面精确性（增删皆红）。新增 D1/D4 事实出口必须在此登记。"""
    import utils.ast.v3 as v3
    for name in v3.__all__:
        assert getattr(v3, name, None) is not None, f'契约面死条目: {name}'
    assert 'MacroTemplate' not in v3.__all__, '宏的第二运行时类应已删除（D2）'
    for name in ('CALLABLES', 'by_category', 'list_macros',
                 'is_cross_sectional', 'Slot', 'validate_slot',
                 'slots_from_declaration'):
        assert name in v3.__all__, f'新出口未登记: {name}'
    # [S1-2] 已删除的出口不得复活（arity 双口径 / 槽类型反推）
    for dead in ('ARITY_MISMATCH', 'ParamRule', 'scalar_slots_of',
                 'validate_scalar'):
        assert dead not in v3.__all__, f'已删除的出口复活了: {dead}'


def test_macro_expansion_layers_are_consistent():
    """[新增] 2026-10-05 宏实现**三层展开同源**（求值 / 签名 / 手术绑在一起锁）。

    为什么需要这条：宏有**三处**"看得见展开结果"的地方，任何一处漂移都会
    静默破坏一致性，而现有用例是分别锁的（求值一条、签名一条、不透明一条），
    挡不住"只改一层"：

      ① 求值层 `compiler._build_call`   —— 展开后编译（运行期零宏节点）
      ② 签名层 `signature._expand_macro` —— 算键前展开（保「宏 ≡ 手写展开式」）
      ③ 手术层 `node_ops.walk_opaque_macros` —— 不透明（外部不见宏体内部）

    本用例对同一组宏调用同时断言三者口径一致，并锁住"禁宏套宏"这条决策
    （用户 2026-10-05 确认：宏是原语的二次开发，**不该多层嵌套**——
      宏是糖不是语言；可组合性由"树上并列两个宏节点"提供；
      禁套宏保证展开口径唯一、`_substitute` 只有一个调用形态）。
    """
    cases = [
        ('beta(CLOSE, VOLUME, 60)',
         'ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2)', 'beta'),
        ('ts_mean(beta(CLOSE, VOLUME, 60), 10)',
         'ts_mean(ts_cov(CLOSE, VOLUME, 60) / (ts_std(VOLUME, 60) ** 2), 10)',
         'beta'),
        ('ts_var(CLOSE, 20)', 'ts_std(CLOSE, 20) ** 2', 'ts_var'),
        # 宏的数据位上再挂 cs_*（面板语义 × 宏展开的交叉）
        ('beta(cs_rank(CLOSE), VOLUME, 20)',
         'ts_cov(cs_rank(CLOSE), VOLUME, 20) / (ts_std(VOLUME, 20) ** 2)',
         'beta'),
    ]
    for macro_expr, manual_expr, macro_name in cases:
        mt, xt = parse_expression(macro_expr), parse_expression(manual_expr)
        # ① 求值层：展开后与手写展开式**逐位一致**
        for ranked in (False, True):
            a = np.asarray(eval_panel(mt, DATA, ranked=ranked))
            b = np.asarray(eval_panel(xt, DATA, ranked=ranked))
            assert a.shape == b.shape and a.tobytes() == b.tobytes(), (
                f'展开后求值与手写不一致: {macro_expr} (ranked={ranked})')
        # ② 签名层：同结构键（去重语境下算同一表达式）
        assert canonical_key(mt) == canonical_key(xt), f'签名口径漂移: {macro_expr}'
        # ③ 手术层：宏体内部不暴露（外部只见到宏节点 + 外层原语节点）
        seen = {n.func.id for n in walk_opaque_macros(mt)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        assert macro_name in seen, f'宏节点应可见: {macro_expr}'
        assert not ({'ts_cov', 'ts_std'} & seen), (
            f'宏体内部不应暴露（否则变异会撕裂同窗语义）: {macro_expr} -> {seen}')
        # 层级灵活：树内层数严格少于展开后（宏减层）
        assert tree_depth(mt.body) < tree_depth(xt.body), (
            f'宏应减层: {macro_expr} vs {manual_expr}')
    # 禁宏套宏：注册期拒绝（决策固化）
    try:
        register_macro('tmp_should_reject', ['x', 'd'], 'beta(x, x, d)')
        raise AssertionError('宏套宏应被注册期拒绝')
    except DSLError as e:
        assert '宏' in str(e)
    finally:
        unregister_macro('tmp_should_reject')
    assert not any(n.startswith('tmp_') for n in CALLABLES)


# ============================================================
# I. 常量值域（2026-10-22 收口）
# ============================================================

def test_signature_enum_string_constants():
    """枚举 str 槽（cs_quantile.interpolation）必须可入键，各枚举值不同键。

    [修复] 2026-10-22 常量值域收口：v3 `canonical_key` 对 `ast.Constant`
    一律 `float(value)`，遇 `Constant('linear')` 直接 ValueError ——
    维护栈（gp/v52b）的个体签名被 try/except 兜底成「原始表达式串」，
    去重键口径因此漂移。规则与 v4 `values.const_semantic_token` 逐条对齐：
    bool/int/float → `repr(float(v))`（True == 1 == 1.0 同 token）；
    str → `repr(v)`（带引号，与数值 token 构造上不相交）。
    """
    keys = {}
    for choice in ('linear', 'lower', 'higher', 'nearest', 'midpoint'):
        expr = f"cs_quantile(CLOSE, 0.5, '{choice}')"
        keys[choice] = canonical_key(parse_expression(expr).body)
    assert all(choice in key for choice, key in keys.items()), keys
    assert len(set(keys.values())) == len(keys), '不同枚举值不得同键'
    assert keys['linear'] == "cs_quantile(CLOSE,#0.5,#'linear')", keys['linear']

    # bool 路由不变：parse 把 0/1 归一成 False/True，且 True ≡ 1 同 token
    k_int = canonical_key(parse_expression('cs_normalize(CLOSE, 1)').body)
    k_bool = canonical_key(parse_expression('cs_normalize(CLOSE, True)').body)
    assert k_int == k_bool == 'cs_normalize(CLOSE,#1.0)', (k_int, k_bool)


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
