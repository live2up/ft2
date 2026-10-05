"""utils/ast/v2 回归测试 — 固化历次审核修复, 防止再漂移

=============================================================================
ast v2 架构总览（★ = 本文件；[N] = 层号，与调用顺序无关）

  求值链（消费方只认链首）
    消费方 factor.v6 / signals.v5 / GP / MCTS
      │ 只经顶层契约面 utils.ast.v2 import
      ▼
    [0] runtime        门面：eval_panel — 政策收口与维度路由
      ▼
    [3] resolver      编排：cs_* 嵌套解算（双路径 A/B）
      ▼
    [1] dsl           语法：parse_expression · evaluate(1D) · eval_colwise(2D)
      ▼
    [2] registry      注册：FUNC_REGISTRY（90 原语 + 1 宏）· spec_param_layout
      ▼
    [2] functions     计算：numba 纯实现（128 函数，无上游依赖）

  旁挂（不在求值链上）
    [4] spec          规格：表达式基类 · 造树器 · LLM 语法出口 —— 消费 [2]/[1]
    [2] descriptions  描述表：register 时兜底合并

  ★ 本文件 = 质量守卫层，横切验证以上各层（不属任何一层）

【一】架构结构 —— ast.v2 的常驻回归套件（44 用例，版本控制内）
  结构位置    不属于五层中的任何一层，是**质量守卫层**：横切验证 [0]~[4] 各层
  守卫对象    dsl 求值语义 · registry 注册期断言 · 宏契约 · eval_panel 门面 ·
              契约面收口 · 全池原语可声明可求值（P2-33）· 参数契约双闸（P1-2/P1-17）
  运行方式    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
              python utils/ast/v2/regression_test.py
              pytest 收集为 44 项（2026-10-04：37 → 44，+P1-2/P1-17/P1-18 共 7 项；
              2026-10-02 P1-8 修复收集问题：补 utils/__init__.py）
  边界与注意
    · 本文件是**唯一有资格深路径 import 子模块**的文件（AGENTS.md 版本边界例外），
      也是内部实现件的唯一测试入口（CsResolver / eval_colwise 等）
    · 探针注册会污染 FUNC_REGISTRY ⇒ import 期对内置原语做快照
      （_BUILTIN_PRIMITIVES），守卫按快照遍历，**结果不依赖用例执行顺序**
    · [登记] 2026-10-06 **包外依赖（v2 独立性审计的已知缺口，刻意保留）**：
      v2 生产代码已零包外依赖（functions.py 2026-10-06 恢复为包内自带），但**本测试
      文件**仍留 2 处跨模块用例 —— 它们是"用 v2 注册表做注入"的集成测试，2026-10-06
      用户决策**不迁出**，仅登记依赖方向：
        ① `test_p2_30_type_constraint_arity_with_ranges` → `utils.ast.constraints`
           （共享件 TypeConstraint；借 FUNC_REGISTRY 注入 get_spec）
        ② `test_p118_random_seed_reproduces_tree_rng` → `utils.gp.v51`
           （GP 同 seed 复现；借 v2 的 eval_colwise 作 evaluator）
      后果（知情接受）：**v2 回归套件不是自包含的** —— 上列模块若改动，本文件可能
      失败，那属跨模块回归信号，不是 v2 行为变化；排查时先看这两处。

【二】函数结构关系 —— 7 组用例（详见下方覆盖清单）
  ① 门面契约     test_facade_*：维度分流 / NaN 政策 / 排名口径 / strict / from_tree
  ② 截面解算     P1-N1/N2/N3 · P3-N15 · 路径B strict：cs_* 参数透传、嵌套、零参
  ③ 宏契约       方案C 语义对拍 · P1-13 调用 arity / 死参数 / 签名内省
   ④ 注册与契约面 P2-N4 覆盖清分类 · spec_param_layout parity · TypeConstraint
                 arity(P2-30) · 契约面精确相等（含禁入名单）
  ⑤ 原语全池     P2-33：90/90 声明可求值 + 参数敏感性下限（含执行计数守卫）
  ⑥ 声明即契约   P1-16：死形参注册期拦截（宏侧对应 P1-13）
  ⑦ 参数契约双闸 P1-2：解析期 arity/字面量窗口闸（含 P2-38① 窗口族）·
                 P1-17：注册期声明规则 + 运行时包装器（动态路径/具名实参/
                 hard-vs-soft 双域/合法调用位级一致，同族 P2-13/P2-26）·
                 P1-18：GP v51 random_seed 对树生成侧 stdlib 随机流生效
=============================================================================

覆盖:
  P1-N1  CsResolver._resolve_node 丢弃 cs_* 额外参数 (std/scale/use_std/q)
  P1-N2  除法族 NaN/除零分母 → NaN (停牌日比率因子伪装 0 已修复)
  P1-N3  同名大写变量不再漏列 (函数名按调用位置排除, 原按名全局排除误伤 17 个)
  P2-N5  ts_autocorr lag=0 显式拒绝 (原恒返回 1 虚假自相关)
  P2-N4  register 覆盖清旧分类 / unregister 清全部分类
  P2-N6  宏热注册可见性 + 注销不借尸还魂 (2026-09-30 方案C 重写)
  方案C  宏语义对拍: 宏 = 手写等价 DSL 表达式 (正常+退化位级一致)
         + 宏体 arity 注册期拦截 (2026-09-30)
  P2-N8  persist NaN 语义对齐 ts_step (窗口 NaN 忽略/冷启动与全 NaN → NaN)
  P2-N20 eval_panel 1D 路径保留 NaN (factor nan_to_num 残留已收口)
  P2-N19 截面排名唯一口径 min 竞争排名 (signals rank_panel 双分裂已收口)
  P3-N15 cs_* 零参数明确 DSLSecurityError (原 fall-through 到 IndexError)
  路径B  嵌套 cs_* 的 strict 透传 (调试模式内层失败不再静默 NaN)
  收口   eval_panel 门面: 维度分流 / NaN 政策 / cs_ 派发 / 排名口径
  P1-13  宏调用契约与原语同构: 多余实参拒/缺参报明文名且不泄露 _mp_/关键字可用
         + 声明即契约 (形参必须全被宏体引用, 杜绝死参数) + 签名内省
  P2-30  TypeConstraint arity 含 param_ranges (改前双向错: 合法调用误拒、
         少参调用放行)
  P2-33  全池「声明可执行」闭环: 由 spec_param_layout 从声明构造调用并求值
         (原语级覆盖 15/90 → 90/90; 含执行计数守卫, 防空检查恒真)
  P1-16  原语侧声明即契约: data_vars 形参必须全被函数体源码引用 (AST 检查,
         非 2026-10-02 敏感性代理; vol_ratio 死形参 close 已删除+声明收窄)
  P1-2   解析期双闸 (2026-10-04, §6.17): arity 缺/多实参 DSLSecurityError;
         字面量窗口 d≤0/小数/NaN/inf 解析即拒; 12 个一参窗口族 + ts_corr/ts_cov
  P1-17  注册期声明校验器 (2026-10-04, §6.17): 运行时包装器覆盖直调/动态 NaN/
         具名实参/strict=False 上浮; ParamRange hard(ts_quantile.p) vs 软域;
         合法调用包装 vs 内核 tobytes 位级一致 (同族收口 P2-13/P2-26)
  P1-18  GP v51 seed 复现 (2026-10-04, §6.17): 同 seed 新实例/同实例二次 run
         best_fitness 一致; 显式 rng 不替换; 坏 rng 类型 TypeError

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
    evaluate, eval_panel, parse_expression, FUNC_REGISTRY,
)

# [新增] 2026-10-02 P2-33：**内置原语集合的导入期快照**。
#   本文件有用例会往 FUNC_REGISTRY 注册探针（如 P2-N4 的 `p2n4_probe`），
#   若 P2-33 守卫在用例之后遍历注册表，就会把探针当原语跑 ⇒ 结果依赖**测试
#   顺序**（实测：探针 spec 的 param_pool 非标值会让 parse_expression 抛
#   `int > dict`）。本模块只被 import 一次，故此处取值即为**内置原语**，
#   且守卫与执行顺序解耦。
_BUILTIN_PRIMITIVES = tuple(sorted(FUNC_REGISTRY))
# [收口] 2026-09-30 契约面收口: 内部件移出顶层, 内部测试按 AGENTS.md
#   版本边界例外走子模块路径 (本文件是唯一有资格深路径 import 的文件)
from utils.ast.v2.resolver import CsResolver
from utils.ast.v2.dsl import eval_colwise, cross_sectional_rank, get_variables
from utils.ast.v2.dsl import DSLSecurityError
from utils.ast.v2.functions import (   # [恢复] 2026-10-06 内核来源改回本包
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
    """P2-N5 固化: lag=0 显式报错 (原恒返回 1.0 虚假完美自相关)

    [调整] 2026-10-04 P1-2: lag=0 从「求值期 ValueError」提前到「解析期
    DSLSecurityError」（parse 是最早失败点）；另补运行时闸断言，守住
    绕过 parse 的动态实参路径（P1-17 包装器）。
    """
    x = np.sin(np.arange(40, dtype=float)) + 2.0
    # ① 字面量路径: parse 期拒绝
    try:
        parse_expression('ts_autocorr(CLOSE, 0, 10)')
        raise AssertionError('lag=0 应在 parse 期被 DSLSecurityError 拒绝')
    except DSLSecurityError as e:
        assert 'lag' in str(e), f'报错未指明参数名: {e}'
    # ② 动态路径: 注册函数包装器仍兜底（DSLParamError 是 ValueError 子类）
    from utils.ast.v2.registry import DSLParamError
    try:
        FUNC_REGISTRY['ts_autocorr'](x, 0, 10)
        raise AssertionError('lag=0 运行时闸未拦截（动态实参路径漏网）')
    except ValueError as e:
        assert isinstance(e, DSLParamError) and 'lag' in str(e), str(e)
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


def test_p2_n6_macro_hot_register_visibility():
    """P2-N6 固化 (2026-09-30 方案C 重写): 宏体经 dsl._eval_node 直查
    FUNC_REGISTRY——热注册原语对宏体立即可见; 注销后宏体调用该原语显式
    报错 (exec 时代 _MACRO_NAMESPACE 的"借尸还魂"缺陷类已随删除消灭)。

    旧断言对象 _MACRO_NAMESPACE 已硬删除 (迁移: 行为断言替代状态断言)。"""
    from utils.ast.v2 import register_function, unregister_function
    from utils.ast.v2.registry import register_macro, unregister_macro, list_macros
    try:
        register_function('p2n6_prim', lambda x: x * 10, category='math')
        register_macro('p2n6_macro', 'p2n6_prim(x) + 1', 'math')
        got = evaluate(parse_expression('p2n6_macro(CLOSE)'),
                       {'CLOSE': np.array([1.0, 2.0])})
        np.testing.assert_allclose(got, [11.0, 21.0])
        assert unregister_function('p2n6_prim')
        try:
            evaluate(parse_expression('p2n6_macro(CLOSE)'),
                     {'CLOSE': np.array([1.0, 2.0])})
            raise AssertionError('注销原语后宏体仍可求值 (借尸还魂)')
        except DSLSecurityError:
            pass  # 预期: 未注册的函数: p2n6_prim
    finally:
        unregister_macro('p2n6_macro')
        unregister_function('p2n6_prim')
    assert 'p2n6_macro' not in list_macros()


def test_macro_semantic_parity():
    """[新增] 2026-09-30 方案C: 宏与手写等价 DSL 表达式**位级一致**。

    正常用例锁"同一内核"; 退化用例 (分母 ts_std≈0) 锁 safe_div 语义——
    exec 时代宏体走 numpy 裸除法会输出 ±inf 伪装有效值 (实测 754/1200),
    本用例防该缺陷类复活 (方案C/D 迁移的安全网)。"""
    from utils.ast.v2.registry import register_macro, unregister_macro
    rng = np.random.default_rng(7)
    x = np.cumsum(rng.standard_normal(300)) + 100.0
    y = np.cumsum(rng.standard_normal(300)) + 50.0
    y_const = np.full(300, 50.0)   # 退化列: ts_std=0 → 分母≈0
    try:
        register_macro('msc_probe', 'ts_cov(x, y, d) / (ts_std(y, d) ** 2)',
                       'relation', data_args=2, param_pool=[20])
        truth_str = ('ts_cov(CLOSE, BENCH_CLOSE, 20) / '
                     '(ts_std(BENCH_CLOSE, 20) ** 2)')
        for arr_y in (y, y_const):
            got = evaluate(parse_expression('msc_probe(CLOSE, BENCH_CLOSE, 20)'),
                           {'CLOSE': x, 'BENCH_CLOSE': arr_y})
            ref = evaluate(parse_expression(truth_str),
                           {'CLOSE': x, 'BENCH_CLOSE': arr_y})
            assert np.asarray(got, float).tobytes() == \
                np.asarray(ref, float).tobytes(), '宏 ≠ 手写等价表达式'
        assert np.isnan(evaluate(
            parse_expression('msc_probe(CLOSE, BENCH_CLOSE, 20)'),
            {'CLOSE': x, 'BENCH_CLOSE': y_const})).all(), \
            '退化数据 (分母≈0) 必须全 NaN (safe_div 语义), 不允许 ±inf 伪装值'
    finally:
        unregister_macro('msc_probe')


def test_macro_body_arity_checked():
    """[新增] 2026-09-30 方案C: 宏体内原语调用缺参/多参在注册期拦截
    (exec 时代为运行期 TypeError, 失败形态前移)。"""
    from utils.ast.v2.registry import register_macro, unregister_macro
    for bad_body, why in (('ts_mean(x)', '缺窗口参'),
                          ('ts_corr(x, y)', '缺窗口参'),
                          ('ts_cov(x, y, d, d)', '多参')):
        try:
            register_macro('mba_probe', bad_body, 'math',
                           data_args=1, param_pool=[20])
            raise AssertionError(
                f'宏体 {bad_body!r} 未被注册期 arity 校验拦截 ({why})')
        except DSLSecurityError:
            pass  # 预期拦截
        finally:
            unregister_macro('mba_probe')


# ============================================================
# P1-13 / P2-30: 宏的调用参数契约与原语同构 (2026-10-02)
# ============================================================

def test_macro_call_contract_parity():
    """[新增] 2026-10-02 P1-13: 宏与同形态原语在**调用契约**上逐条同构。

    背景: 方案C 只锁了求值语义, 调用契约层从未验收。根因是 registry
    macro_func(*vals) 是无签名闭包 —— 实参绑定无人负责, 三宗罪:
      ① 多余实参被 dict(zip(keys, vals)) 静默截断 (静默算错!)
      ② 缺参报出内部绑定名 KeyError: '_mp_d'
      ③ 关键字实参 TypeError: unexpected keyword 'x'
    修法 = 装 inspect.Signature, 交回 Python 绑定。本用例按「宏 vs 同形态
    原语」成对断言, 不是单边快照 —— 用户红线是「宏对外就是一个原语」,
    单边断言锁不住"两者的差异"这个维度。

    ③ 缺参一条**同时**断言两件事: 消息含明文形参名 + 不含内部绑定前缀
    _mp_。两者互为条件, 缺一则将来有人为提速把 bind 换成手写 arity 比较
    时会悄悄退化回 KeyError。
    """
    from utils.ast.v2.registry import register_macro, unregister_macro
    rng = np.random.default_rng(11)
    x = np.cumsum(rng.standard_normal(200)) + 100.0
    y = np.cumsum(rng.standard_normal(200)) + 50.0
    D = {'CLOSE': x, 'VWAP': y}
    MAC, PRIM = 'mcp_cov', 'ts_cov'      # 同形态: (x, y, d)
    try:
        # 宏体 = 被测原语本体 —— 这样「宏 vs 原语」比的是**调用契约**,
        # 不是两个不同表达式碰巧求值相近 (beta vs ts_cov 就属于后者, 不能比)
        register_macro(MAC, 'ts_cov(x, y, d)', 'relation',
                       data_args=2, param_pool=[20])

        def run(fn_name, *a):
            src = f'{fn_name}({", ".join(a)})' if a else f'{fn_name}()'
            return evaluate(parse_expression(src), D)

        # ① 正常 3 参 → 宏与原语位级一致 (同内核, 不只是"都跑通")
        got_m, got_p = run(MAC, 'CLOSE', 'VWAP', '20'), run(PRIM, 'CLOSE', 'VWAP', '20')
        assert np.asarray(got_m, float).tobytes() == \
            np.asarray(got_p, float).tobytes(), '宏 ≠ 同形态原语'

        # ② 多 1 参 → 双方 DSLSecurityError（P1-2 后 arity 闸在 parse 期统一
        #    拦截，宏/原语同走 dsl._check_call_contract；宏改前是静默截断）
        for fn in (MAC, PRIM):
            try:
                run(fn, 'CLOSE', 'VWAP', '20', '5')
                raise AssertionError(f'{fn} 多余实参未被拒 (宏改前静默截断)')
            except DSLSecurityError as e:
                assert '实参过多' in str(e), str(e)
                assert '_mp_' not in str(e), f'{fn} 报错泄露内部绑定前缀: {e}'

        # ③ 缺 1 参 → 双方 DSLSecurityError（原延迟到求值期 bind 才 TypeError；
        #    现 parse 期即拒），消息不含 '_mp_' 内部绑定前缀
        for fn in (MAC, PRIM):
            try:
                run(fn, 'CLOSE', 'VWAP')
                raise AssertionError(f'{fn} 缺参未被拒')
            except DSLSecurityError as e:
                assert '_mp_' not in str(e), f'{fn} 报错泄露内部绑定前缀: {e}'
                assert '实参不足' in str(e), f'{fn} 缺参未给出明确原因: {e}'

        # ④ 关键字实参 → 双方均成功且位级一致
        #    前提成立: spec.py:451 语法出口原文 "func(arg1, arg2, kw=val)"
        kw_m = evaluate(parse_expression(f'{MAC}(x=CLOSE, y=VWAP, d=20)'), D)
        kw_p = evaluate(parse_expression(f'{PRIM}(CLOSE, VWAP, 20)'), D)
        assert np.asarray(kw_m, float).tobytes() == \
            np.asarray(kw_p, float).tobytes(), '宏关键字调用结果 ≠ 原语'
    finally:
        unregister_macro(MAC)


def test_macro_declared_params_all_used():
    """[新增] 2026-10-02 P1-13: 声明即契约 —— 形参必须全被宏体引用。

    改前 _validate_macro_body 只验「引用 ⊆ 声明」单向, 于是删掉宏体里的
    形参却忘删 param_pool 时注册照常放行, 该参数成为**死参数**: GP 花权重
    采出它而输出逐位不变 (实测 20 与 60 完全一致), 宏还会被选为自身子树
    目标, 形成与参数完全无关的死搜索路径。这是搜索主线上真实生效的缺陷,
    不是理论问题。
    """
    from utils.ast.v2.registry import register_macro, unregister_macro
    try:
        # 死参数: 宏体只用了 x, 却声明了 d → 注册期拦截
        # (宏体刻意不含任何原语调用, 避免先被既有的宏体 arity 校验拦下,
        #  那样测到的就不是本次新增的这条校验)
        try:
            register_macro('mdp_probe', 'x + 1', 'math',
                           data_args=1, param_pool=[20])
            raise AssertionError('死参数未被拦截 (GP 将白采一个不影响输出的值)')
        except DSLSecurityError as e:
            assert "'d'" in str(e), f'报错未指明未使用的形参: {e}'
        finally:
            unregister_macro('mdp_probe')

        # 反例确认: 宏体用全 d → 注册成功 (校验不是"一刀切禁形参")
        register_macro('mdp_probe', 'ts_zscore(x, d)', 'math',
                       data_args=1, param_pool=[20])
        out = evaluate(parse_expression('mdp_probe(CLOSE, 20)'),
                       {'CLOSE': np.arange(50.0) + 1})
        assert np.isfinite(np.asarray(out, float)).any(), '合法宏体求值异常'
    finally:
        unregister_macro('mdp_probe')


def test_macro_signature_introspection():
    """[新增] 2026-10-02 P1-13: 消费方内省 spec.func 时, 宏与原语同形。

    改前 macro_func(*vals) 无 __signature__, inspect.signature 只能看到
    (*vals) —— 约束层/文档生成/调试工具拿不到任何形参名。装 Signature 后
    宏暴露具名形参, 与同形态原语一致 (仅默认值形态不同: 宏无默认, 原语
    ts_cov 的 d 有默认值 —— 这正是 "声明即契约" 的应有之义, 不算分叉)。
    """
    import inspect
    from utils.ast.v2 import FUNC_REGISTRY
    from utils.ast.v2.registry import register_macro, unregister_macro
    try:
        register_macro('msi_probe', 'ts_cov(x, y, d) / (ts_std(y, d) ** 2)',
                       'relation', data_args=2, param_pool=[20])
        macro_params = tuple(inspect.signature(
            FUNC_REGISTRY['msi_probe'].func).parameters)
        assert macro_params == ('x', 'y', 'd'), macro_params
        # 与同形态原语的形参名逐一对应
        prim_params = tuple(inspect.signature(
            FUNC_REGISTRY['ts_cov'].func).parameters)
        assert macro_params == prim_params[:len(macro_params)], \
            f'宏/原语形参名不对应: {macro_params} vs {prim_params}'
    finally:
        unregister_macro('msi_probe')


def test_type_constraint_arity_with_ranges():
    """[新增] 2026-10-02 P2-30: TypeConstraint 的 arity 推导须含 param_ranges。

    改前 _n_window 只数 param_pool, 失败形态**双向错**: 合法的
    ts_quantile(CLOSE,20,0.5) 被判违规 (「期望 1+1」), 而少参的
    ts_quantile(CLOSE,20) 反而放行 —— 静默算错家族, 宏与原语对担。

    覆盖现存 4 个带 param_ranges 的 spec 之一; 类型层对宏走同一口径
    (宏 spec 的 param_ranges 同样是连续参数), 故宏侧一并受益。
    """
    import ast as _ast
    # [登记] 2026-10-06 包外依赖①（见本文件头「边界与注意」）：TypeConstraint 是
    #   utils/ast/ 顶层共享件，本用例借 v2 的 FUNC_REGISTRY 注入 get_spec 来测它。
    from utils.ast.constraints import TypeConstraint
    from utils.ast.v2 import FUNC_REGISTRY
    tm = TypeConstraint(lambda name: FUNC_REGISTRY.get(name))
    # check() 收 AST (不是字符串)。[调整] 2026-10-04 P1-2: 缺参/多参树现在
    #   连 parse_expression 都过不了（解析期 arity 闸），故这里改用**原生
    #   ast.parse** 构造——TypeConstraint 本就是给 GP 直造树（不经 parse 的
    #   验证侧第二道闸，契约7「双道闸」）准备的，用绕过解析的树喂它才对。
    chk = lambda src: tm.check(_ast.parse(src, mode='eval'))  # noqa: E731
    # 合法调用 → 通过
    assert chk('ts_quantile(CLOSE, 20, 0.5)') == (True, ''), \
        f'合法 3 参调用被误拒: {chk("ts_quantile(CLOSE, 20, 0.5)")}'
    # 少参调用 → 拒绝 (改前放行)
    ok, msg = chk('ts_quantile(CLOSE, 20)')
    assert ok is False, '少参调用未被拒 (改前静默放行)'
    assert msg, '拒绝时必须给出原因'
    # 仍只数 pool 的原语不受影响 (无回归)
    assert chk('ts_mean(CLOSE, 20)') == (True, ''), \
        f'param_pool 路径回归: {chk("ts_mean(CLOSE, 20)")}'
    assert chk('ts_mean(CLOSE)')[0] is False, 'param_pool 路径回归'


def test_spec_param_layout_parity():
    """[新增] 2026-10-02 契约面出口 `spec_param_layout` 的 parity 守卫。

    背景：同一份 FunctionSpec 曾被 9 个解读点各自翻译（astv2升级.md §0.5），
    P2-30 / P1-15 / P1-17 / P1-2 / P1-16 五条缺陷是**同一个根因的显形**。
    收敛动作把口径提为契约面公共函数 `spec_param_layout`。

    ⚠️ **本守卫的作用是防出口自己成为第 10 个漂移点**：若将来 `_infer_params`
    的推导变了而出口没跟上（或反之），这里立刻红，而不是等到某个解读点再次
    漏算 —— 那正是 P2-30 的成因。

    遍历全部注册 spec，断言出口与参照实现 #1（registry._infer_params 口径）
    逐项相等。
    """
    from utils.ast.v2 import FUNC_REGISTRY, spec_param_layout
    from utils.ast.v2.registry import _normalize_data_args, _count_pool_args

    assert len(FUNC_REGISTRY) > 0, '注册表为空，守卫形同虚设（空检查恒真）'
    mismatched = []
    for name, spec in FUNC_REGISTRY.items():
        n_data = _normalize_data_args(spec.data_args, spec.data_vars)
        n_pool = _count_pool_args(spec.param_pool)
        n_rng = len(spec.param_ranges) if spec.param_ranges else 0
        got = spec_param_layout(spec)
        if got != (n_data, n_pool, n_rng):
            mismatched.append((name, got, (n_data, n_pool, n_rng)))
    assert not mismatched, (
        'spec_param_layout 与 registry 参照口径漂移（出口本身成了第 10 个解读点）: '
        f'{mismatched[:5]}'
    )


def test_spec_param_layout_spotcheck():
    """[新增] 2026-10-02 出口返回值的基本形状（防全 0 或全 1 的退化实现）。

    parity 守卫防的是「与参照漂移」，本用例防的是「参照本身被改坏」——
    两者互补。取三类代表：纯 pool / 纯 ranges / pool+ranges 混合。
    """
    from utils.ast.v2 import FUNC_REGISTRY, spec_param_layout

    # ts_mean: 1 数据 + 1 离散窗口
    assert spec_param_layout(FUNC_REGISTRY['ts_mean']) == (1, 1, 0), \
        spec_param_layout(FUNC_REGISTRY['ts_mean'])
    # ts_quantile: 1 数据 + 1 窗口 + 1 连续 p
    assert spec_param_layout(FUNC_REGISTRY['ts_quantile']) == (1, 1, 1), \
        spec_param_layout(FUNC_REGISTRY['ts_quantile'])
    # 全库必须存在至少一个带 param_ranges 的 spec（否则 P2-30 的覆盖是空的）
    with_rng = [n for n, s in FUNC_REGISTRY.items() if s.param_ranges]
    assert with_rng, '全库无带 param_ranges 的 spec —— ranges 通路无法被验证'
    # 鸭子取：任何带四属性的对象都应可读（外部层可传自己的 spec）
    class _FakeSpec:
        data_args, data_vars, param_pool, param_ranges = 2, None, [(5, 10)], None
    assert spec_param_layout(_FakeSpec()) == (2, 2, 0), '鸭子取失效'
    # 字段缺失不崩（外部层可能传精简对象）
    class _Bare:
        pass
    assert spec_param_layout(_Bare()) == (1, 0, 0), '缺字段时未安全回落'


# ============================================================
# P2-33 全池「声明可执行」闭环（原语级覆盖 15/90 → 90/90）
# ============================================================

def _p233_panel(T=120, N=6):
    """构造确定性合成面板。6 条**互不相同**的序列是刻意的：
    给 granger_f / reg_* 喂同一序列会恒退化（全 NaN / 输出不变），
    使「参数敏感性」检验产生假阳性。"""
    r = np.random.default_rng(0)
    px = 100.0 + np.cumsum(r.normal(0, 1, (T, N)), axis=0)
    return {
        'CLOSE': px,
        'OPEN': px + r.normal(0, .3, (T, N)),
        'HIGH': px + np.abs(r.normal(0, .5, (T, N))),
        'LOW': px - np.abs(r.normal(0, .5, (T, N))),
        'VOLUME': np.abs(r.normal(1e6, 1e5, (T, N))),
        'AMOUNT': np.abs(r.normal(1e7, 1e6, (T, N))),
    }


def _p233_build_args(spec, distinct):
    """**由声明**构造实参列表 —— 用的就是契约面出口 spec_param_layout。

    这正是 P2-33 要闭环的那一环：ast v2 只交出声明，此前**没有任何测试
    验证过这份声明本身可不可执行**。
    """
    from utils.ast.v2 import spec_param_layout
    n_data, n_pool, n_rng = spec_param_layout(spec)
    args = (list(spec.data_vars) if spec.data_vars
            else [distinct[i % len(distinct)] for i in range(max(n_data, 1))])
    pool = spec.param_pool
    if pool and n_pool:
        first = pool[0]
        args.extend(first if isinstance(first, (tuple, list)) else [first])
    for pr in (spec.param_ranges or []):
        args.append(pr.pool[0] if getattr(pr, 'pool', None) else
                    (pr.min_val if pr.min_val is not None else 1))
    return args


def test_p233_all_primitives_declaration_executable():
    """[新增] 2026-10-02 P2-33：**每个**注册原语都必须能被求值。

    背景：本套件 32 条用例只用到 15/90 个原语（`math`/`trend`/`diagnostic`
    三类 100% 未覆盖），原语级覆盖仅 16.7%。P1-12 的历史教训正是「6 个原语的
    **真实调用路径**从未被全量对拍覆盖，而它们的元数据看起来是齐的」。

    守卫三件事：
      ① **执行计数**（防空检查恒真 —— astv2 七次误判之一「验证工具本身未被验证」）
      ② 逐个求值不抛异常 + 形状与输入等长
      ③ 二次求值逐位一致（防 numba/缓存/随机性导致的不确定）
    """
    from utils.ast.v2 import (FUNC_REGISTRY, spec_param_layout,
                              parse_expression, eval_panel)

    total = len(FUNC_REGISTRY)
    assert total > 0, '注册表为空 —— 本用例形同虚设'
    panel = _p233_panel()
    distinct = ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']
    done = 0
    for name in _BUILTIN_PRIMITIVES:
        spec = FUNC_REGISTRY[name]
        args = _p233_build_args(spec, distinct)
        expr = '%s(%s)' % (name, ', '.join(str(a) for a in args))
        out = eval_panel(parse_expression(expr), panel)
        arr = np.asarray(out, dtype=float)
        assert arr.ndim == 2, '%s 输出非二维: shape=%s' % (name, arr.shape)
        assert arr.shape[0] == panel['CLOSE'].shape[0], \
            '%s 输出长度 %s != 输入 %s' % (name, arr.shape[0], panel['CLOSE'].shape[0])
        assert np.isfinite(arr).any(), '%s 输出全非有限值: %s' % (name, expr)
        again = np.asarray(eval_panel(parse_expression(expr), panel), dtype=float)
        assert np.array_equal(arr, again, equal_nan=True), \
            '%s 同输入二次求值不逐位一致（不确定性）: %s' % (name, expr)
        done += 1
    assert done == total, \
        '只跑了 %d/%d 个原语 —— 守卫自身有静默跳过（空检查比没检查更危险）' % (done, total)


def test_p233_param_sensitivity_floor():
    """[新增] 2026-10-02 P2-33 参数敏感性下限（P1-16 类死参数检测的廉价代理）。

    声明里有参数、但内核根本不引用它 ⇒ GP 每次都花预算生成、变异、产出不同
    结构签名而**输出完全不变**（P1-16 `vol_ratio` 即此类）。

    ⚠️ **为什么是「下限」而不是「全中」**：敏感性天然**依赖数据**。例如
    `cs_winsorize(x, ±σ)` 在无离群点的正态序列上，放宽到 ±7σ 也不裁任何值 ⇒
    输出逐位不变，这是**正确行为**而非缺陷。故此处只断言一个下限并打印
    异常项供人复核，不把数据依赖的假阳性当成红线。

    P1-16 的**真**检测手段是「注册期断言形参名出现在函数体源码」，属 P1-16
    第 1 档，不在本用例范围。
    """
    from utils.ast.v2 import FUNC_REGISTRY, spec_param_layout, parse_expression, eval_panel

    panel = _p233_panel()
    distinct = ['CLOSE', 'OPEN', 'HIGH', 'LOW', 'VOLUME', 'AMOUNT']
    tested = insensitive = 0
    offenders = []
    for name in _BUILTIN_PRIMITIVES:
        spec = FUNC_REGISTRY[name]
        n_data, n_pool, n_rng = spec_param_layout(spec)
        if n_pool + n_rng == 0:
            continue
        args = _p233_build_args(spec, distinct)
        base_expr = '%s(%s)' % (name, ', '.join(str(a) for a in args))
        base = np.asarray(eval_panel(parse_expression(base_expr), panel), dtype=float)

        # 取一个**声明域内**的不同值，不用域外值（域外会产生假阳性）
        # 优先改「最后一个 pool 参数」；无 pool 则改「最后一个 range 参数」
        n_data = len(args) - n_pool - n_rng
        alt, changed, cand = list(args), False, []
        if n_pool:
            idx = n_data + n_pool - 1
            first = spec.param_pool[0]
            if isinstance(first, (tuple, list)):
                # [修复] 2026-10-04 P1-2 连带: 元组池改参必须按**同一槽位跨
                #   成员**取候选（slot=idx-n_data）。原实现取首元组的各槽值，
                #   会把别槽的值塞进本槽（expanding_percentile 把概率 0.1 塞进
                #   min_p 窗口槽）——旧实现无参数闸，错候选静默算出结果；解析期
                #   值域闸上线后该假候选被正确拒绝，本处测试造数 bug 随之现形。
                slot = idx - n_data
                cand = [t[slot] for t in spec.param_pool
                        if t[slot] != args[idx]]
            else:
                cand = [v for v in spec.param_pool if v != args[idx]]
        else:
            idx = n_data + n_rng - 1
            pr = spec.param_ranges[-1]
            hi = pr.max_val if pr.max_val is not None else args[idx] + 1
            cand = [hi] if hi != args[idx] else []
        if cand:
            alt[idx] = cand[-1]
            changed = True
        if not changed:
            continue
        tested += 1
        alt_expr = '%s(%s)' % (name, ', '.join(str(a) for a in alt))
        other = np.asarray(eval_panel(parse_expression(alt_expr), panel), dtype=float)
        if np.array_equal(base, other, equal_nan=True):
            insensitive += 1
            offenders.append(name)

    assert tested > 0, '带参数的原语为 0 —— 本用例形同虚设'
    ratio = insensitive / tested
    print('\n[P2-33] 参数敏感性: %d 个带参原语中 %d 个改参输出不变 (%.1f%%)%s'
          % (tested, insensitive, ratio * 100,
             ('，异常项: %s' % offenders) if offenders else ''))
    assert ratio <= 0.15, \
        '改参后输出不变的原语过多 (%.1f%%): %s —— 疑似新增死参数（P1-16 类）' % (ratio * 100, offenders)


# ============================================================
# P1-16 档1: 原语侧声明即契约 (data_vars 形参必须被函数体引用)
# ============================================================

def test_p116_data_vars_declared_used():
    """[新增] 2026-10-03 P1-16 档1: 原语侧「声明即契约」。

    宏侧同构校验 P1-13 已落地 (test_macro_declared_params_all_used);
    本用例补原语侧: ① 死形参注册被拦截 ② 全被引用可注册 ③ vol_ratio
    声明已收窄且新 3 实参形态可求值 ④ 旧 4 实参形态 TypeError 明确报错
    (不留「3 实参新形态静默错位」的后门)。本用例即
    test_p233_param_sensitivity_floor 注释中所说的「P1-16 真检测手段」。
    """
    from utils.ast.v2.registry import register, unregister_function
    from utils.ast.v2 import spec_param_layout

    def _p116_used(a, b):
        return a - b

    def _p116_dead(a, b):
        return a * 2  # b 零引用

    try:
        # ① 死形参: 声明 ['CLOSE','VOLUME'] 但 b 零引用 → 注册期拦截
        try:
            register('p116_probe', _p116_dead, 'math',
                     data_vars=['CLOSE', 'VOLUME'])
            raise AssertionError('死形参未被拦截 (GP 将白采一个不影响输出的槽位)')
        except ValueError as e:
            assert "'b'" in str(e), f'报错未指明死形参: {e}'

        # ② 反例: 全被引用 → 注册成功 (守卫不是一刀切)
        register('p116_probe', _p116_used, 'math',
                 data_vars=['CLOSE', 'VOLUME'])
        assert FUNC_REGISTRY['p116_probe'].data_vars == ['CLOSE', 'VOLUME']
    finally:
        unregister_function('p116_probe')

    # ③ vol_ratio 声明已收窄 (P1-16 本体): 1 数据 + 2 离散窗口 (pool 元组
    #    (5,20) 是 short/long 两参数的组合, _count_pool_args 展开为 2)
    spec = FUNC_REGISTRY['vol_ratio']
    assert spec.data_vars == ['VOLUME'], spec.data_vars
    assert spec_param_layout(spec) == (1, 2, 0), spec_param_layout(spec)
    panel = _p233_panel()
    out = np.asarray(eval_panel(
        parse_expression('vol_ratio(VOLUME, 5, 20)'), panel), dtype=float)
    assert np.isfinite(out).any(), '新 3 实参形态求值失败'

    # ④ 旧 4 实参形态: [调整] 2026-10-04 P1-2 解析闸落地后, 缺参/多参在
    #    parse_expression 即 DSLSecurityError（不再延迟到求值期 TypeError）。
    #    旧断言（strict RuntimeError 链 TypeError / 生产路径整列 NaN）描述的
    #    是 P1-2 之前的过渡形态，整段被更早、更明确的失败取代——close 死形参
    #    形态现在连 AST 都构造不出来，不存在静默错位的任何路径。
    try:
        parse_expression('vol_ratio(CLOSE, VOLUME, 5, 20)')
        raise AssertionError('旧 4 实参形态应在 parse 期被 arity 闸拒绝')
    except DSLSecurityError as e:
        assert '实参过多' in str(e), str(e)


# ============================================================
# P1-N3: 同名变量不再漏列 (函数名按调用位置排除)
# ============================================================

def test_p1_n3_same_name_variables_listed():
    # get_variables 已于文件头从 .dsl 子模块导入 (2026-09-30 契约面收口)
    got = get_variables(parse_expression('rsi(CLOSE, 14) + RSI + ATR'))
    assert got == ['ATR', 'CLOSE', 'RSI'], got
    # 函数名 (调用位置) 仍被排除
    assert get_variables(parse_expression('ts_roc(CLOSE, 20)')) == ['CLOSE']
    # 全量枚举: 所有与函数同名的大写变量逐一可见
    from utils.ast.v2 import VALID_VAR_PREFIXES, FUNC_REGISTRY
    same_names = [p for p in VALID_VAR_PREFIXES if p.lower() in FUNC_REGISTRY]
    assert len(same_names) >= 17, same_names
    for p in same_names:
        assert get_variables(parse_expression(p)) == [p], p


# ============================================================
# P2-N8: persist NaN 语义对齐 ts_step
# ============================================================

def test_p2_n8_persist_nan_aligned_ts_step():
    # [恢复] 2026-10-06: 内核来源改回本包（v2 自我封闭）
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
    from utils.ast.v2 import DSLSecurityError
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


# ============================================================
# 契约面守卫 (2026-09-30 收口): __all__ 精确等于白名单
# ============================================================

# [新增] 2026-10-02 契约面白名单 (= 文件头迁移表执行后的结果, 28 个承诺面名字;
#   VALID_FUNC_CATEGORIES 经 constraints.py 契约7 实证消费, 留面;
#   [新增] spec_param_layout —— 读声明的唯一口径, 经 constraints.py(外部层)
#   + gp/v51 + mcts/v2 三处实证消费, 故上契约面而非留内部件)
_CONTRACT_WHITELIST = {
    # 求值
    'eval_panel', 'evaluate', 'normalize_data_keys',
    # 表达式对象
    'AstExpression',
    # 解析与结构自省
    'parse_expression', 'ast_depth', 'ast_node_count', 'walk_nodes',
    # 造树
    'make_var', 'make_const', 'make_compare',
    'make_boolop', 'make_unaryop', 'make_ifexp',
    # 注册与搜索空间
    'register', 'register_function', 'register_variable',
    'unregister_function', 'unregister_variable',
    'FUNC_REGISTRY', 'FUNC_CATEGORIES', 'SAFE_CONSTANTS',
    'VALID_VAR_PREFIXES', 'VALID_FUNC_CATEGORIES', 'is_valid_variable',
    # [新增] 2026-10-02 读声明的唯一口径（28→29）
    'spec_param_layout',
    # LLM 语法出口
    'grammar_spec_compact',
    # 错误类型
    'DSLSecurityError', 'DSLSyntaxError',
}

# [新增] 禁入名单: 门面内部策略 + 私有名, 契约面出现即违规
_CONTRACT_FORBIDDEN = {
    'eval_colwise', 'cross_sectional_rank', 'CsResolver',
    '_get_cs_functions', '_has_any_cs', '_is_outer_cs_rank_call',
}


def test_contract_surface_exact():
    """契约面守卫: __all__ 精确等于白名单 (增删皆红)

    背景: 2026-09-30 收口把 28 个零消费件/内部件移出契约面, 并把
    "新增导出须有实证消费方" 固化为可执行断言:
      ① 内部件不会被加回 (runtime.py 的"外部不再直接 import"宣言要可强制)
      ② 承诺面不会被悄悄删掉 (消费方 ImportError 在发布前暴露)
    """
    import utils.ast.v2 as v2
    actual = set(v2.__all__)
    assert actual == _CONTRACT_WHITELIST, (
        f'契约面漂移 — 多出: {sorted(actual - _CONTRACT_WHITELIST)}; '
        f'缺失: {sorted(_CONTRACT_WHITELIST - actual)}'
    )
    leaked = _CONTRACT_FORBIDDEN & actual
    assert not leaked, f'内部件泄漏进契约面: {sorted(leaked)}'


def test_from_tree_matches_string_entry():
    """AstExpression.from_tree 与字符串入口同构 (2026-09-30 去重的基础)

    factor/v6._ExpressionFromAST 因与基类入口重复被硬删除, 评估硬件改走
    FactorExpression.from_tree(tree).evaluate(data) —— 本用例锁死两者等价,
    防止基类 tree 入口与字符串入口行为漂移。
    """
    from utils.ast.v2 import AstExpression
    expr_str = 'cs_rank(ts_roc(CLOSE, 20))'
    a = AstExpression(expr_str)
    b = AstExpression.from_tree(parse_expression(expr_str))
    assert b._tree is not None
    assert a.variables == b.variables, (a.variables, b.variables)
    assert a.functions == b.functions
    assert a.complexity == b.complexity
    assert a._has_cs == b._has_cs is True
    assert a._is_outer_cs_rank == b._is_outer_cs_rank
    assert b.expr_str == expr_str, b.expr_str      # tree 入口 unparse 还原
    assert b.name == a.name
    # 求值逐位一致（含 cs_ 路径）
    p = {'CLOSE': _PANEL.copy()}
    np.testing.assert_allclose(
        eval_panel(a._tree, p, ranked=True),
        eval_panel(b._tree, p, ranked=True),
        equal_nan=True,
    )


# ============================================================
# [新增] 2026-10-04 P1-2 / P1-17: 参数契约双闸（解析期 + 运行时）
# ============================================================

def test_p1_2_arity_gate_at_parse():
    """P1-2: 缺参/多参在 parse_expression 期统一拦截（原延迟到求值期 TypeError）。

    arity 口径 = registry._callee_arity（区间：声明的可选形参区间内放行）。
    """
    def rejected(src):
        try:
            parse_expression(src)
            return None
        except DSLSecurityError as e:
            return str(e)

    # 缺参 / 多参（必选形参）
    assert '实参不足' in rejected('ts_mean(CLOSE)')
    assert '实参过多' in rejected('ts_mean(CLOSE, 20, 5)')
    assert '实参不足' in rejected('ts_corr(CLOSE)')          # 双数据参缺一
    assert '实参过多' in rejected('ts_corr(CLOSE, OPEN, 20, 1)')
    # cs_rank 零参也不行（数据槽必选）
    assert '实参不足' in rejected('cs_rank()')
    # 可选形参区间内放行：cs_quantile(x) / cs_quantile(x,q) / 三参全给
    parse_expression('cs_quantile(CLOSE)')
    parse_expression('cs_quantile(CLOSE, 0.5)')
    parse_expression('cs_quantile(CLOSE, 0.5, "linear")')
    assert '实参过多' in rejected('cs_quantile(CLOSE, 0.5, "linear", 1)')
    # 宏同走一闸（mcp 形态：2 数据 + 1 窗口）
    from utils.ast.v2.registry import register_macro, unregister_macro
    try:
        register_macro('p12_arity_m', 'ts_cov(x, y, d)', 'relation',
                       data_args=2, param_pool=[20])
        assert '实参不足' in rejected('p12_arity_m(CLOSE)')
        assert '实参过多' in rejected('p12_arity_m(CLOSE, OPEN, 20, 5)')
    finally:
        unregister_macro('p12_arity_m')


def test_p1_2_literal_window_gate_at_parse():
    """P1-2 + P2-38①: 窗口字面量非法值在 parse 期拒绝；合法整数值放行。"""
    def rejected(src):
        try:
            parse_expression(src)
            return None
        except DSLSecurityError as e:
            return str(e)

    for bad in ('ts_mean(CLOSE, 0)', 'ts_mean(CLOSE, -3)',
                'ts_mean(CLOSE, 20.5)', 'ts_mean(CLOSE, True)'):
        msg = rejected(bad)
        assert msg is not None, f'{bad} 应被解析期闸拒绝'
    # 负数经 UnaryOp(-1) 也要被识别（不能只认裸 Constant）
    assert '窗口' in rejected('ts_mean(CLOSE, -1)')
    # 合法形态：int 与整数等价值 float 均放行
    parse_expression('ts_mean(CLOSE, 20)')
    parse_expression('ts_mean(CLOSE, 20.0)')
    # 元组池槽位：ts_autocorr(x, lag, d) 两槽都是窗口
    assert 'lag' in rejected('ts_autocorr(CLOSE, 0, 10)')
    assert rejected('ts_autocorr(CLOSE, 1, 0)') is not None
    parse_expression('ts_autocorr(CLOSE, 1, 10)')


def test_p238_window_family_parse_gate():
    """P2-38①: 历史上只 int(d) 不验 d≥1 的窗口族，现由声明规则统一收口。

    逐一手写 _validate_window 的旧路线漏了 20+ 个函数（ts_rank/ts_corr/
    ts_skew/ts_argmax/ts_zscore/ts_scale/ts_*回归*…）；注册期从 param_pool
    声明生成规则后它们零手写即被覆盖。
    """
    one_arg = ['ts_rank', 'ts_skew', 'ts_kurt', 'ts_argmax', 'ts_argmin',
               'ts_zscore', 'ts_scale', 'ts_resid', 'ts_slope', 'ts_rsq',
               'ts_intercept', 'ts_predict']
    for fn in one_arg:
        try:
            parse_expression(f'{fn}(CLOSE, 0)')
            raise AssertionError(f'{fn}(CLOSE,0) 未被解析期闸拦截 (P2-38①)')
        except DSLSecurityError as e:
            assert '窗口' in str(e) or '必须' in str(e), f'{fn}: {e}'
    # 双数据参窗口族
    for fn in ('ts_corr', 'ts_cov'):
        try:
            parse_expression(f'{fn}(CLOSE, OPEN, 0)')
            raise AssertionError(f'{fn} 窗口=0 未被拦截 (P2-38①)')
        except DSLSecurityError as e:
            assert '窗口' in str(e), f'{fn}: {e}'


def test_p1_17_runtime_wrapper_dynamic_paths():
    """P1-17: 运行时包装器兜底解析期看不见的路径（动态表达式/直调/NaN·inf）。

    P2-13/P2-26: NaN/inf 参数无论从哪条路径进来都 DSLParamError，
    绝不静默整列 NaN 再被 fitness 当差因子淘汰。
    """
    from utils.ast.v2.registry import DSLParamError
    x = np.sin(np.arange(60, dtype=float)) * 5.0 + 50.0

    # ① 直调注册函数：NaN / inf / 0 / 20.5
    ts_mean = FUNC_REGISTRY['ts_mean']
    for bad in (np.nan, np.inf, -np.inf, 0, 20.5, True):
        try:
            ts_mean(x, bad)
            raise AssertionError(f'ts_mean 直参 {bad!r} 未被运行时闸拒绝')
        except ValueError as e:
            assert isinstance(e, DSLParamError), f'{bad!r}: {type(e)}'

    # ② 动态表达式路径：0/0 在 DSL 里算出 NaN 标量 → 包装器拒绝
    #    （_static_numeric 解析期不可知，正是运行时闸的存在意义）
    try:
        evaluate(parse_expression('ts_mean(CLOSE, 0/0)'), {'CLOSE': x})
        raise AssertionError('表达式产出的 NaN 窗口未被运行时闸拒绝')
    except DSLParamError as e:
        assert '非有限' in str(e), str(e)

    # ③ eval_colwise 批量路径 strict=False 也必须上浮（不得整列 NaN 静默）
    panel = {'CLOSE': np.tile(x, (2, 1)).T}
    T, N = panel['CLOSE'].shape
    tree = parse_expression('ts_mean(CLOSE, 0/0)')
    try:
        eval_colwise(tree, panel, T, N, strict=False)
        raise AssertionError('strict=False 吞掉了参数契约违反（静默算错复现）')
    except DSLParamError:
        pass

    # ④ 具名实参同样受闸
    try:
        FUNC_REGISTRY['ts_mean'](x, d=np.nan)
        raise AssertionError('具名 NaN 窗口漏网')
    except DSLParamError:
        pass


def test_p1_17_paramrange_hard_vs_soft():
    """ParamRange 硬/软双域（方案A）：硬域双闸强制，软域仅有限性。

    硬域：ts_quantile.p ∈ [0,1]；软域：cs_winsorize.std / cs_scale.scale /
    signed_power.exponent —— 旧回归钉死的 winsorize 1.5σ 必须继续可用。
    """
    from utils.ast.v2.registry import DSLParamError
    x = np.random.default_rng(0).normal(100, 2, 80)
    # cs_* 截面函数只收 2D 面板（P2-5 起 1D 显式报错）
    panel2d = {'CLOSE': np.stack([x, x + 0.7, x - 0.7], axis=1)}

    # 声明层：hard 标记就位
    assert FUNC_REGISTRY['ts_quantile'].param_ranges[0].hard is True
    for fn in ('cs_winsorize', 'cs_scale', 'signed_power'):
        assert FUNC_REGISTRY[fn].param_ranges[0].hard is False

    # ① 硬域：越界 parse 期拒绝（含 UnaryOp 负数）
    for bad in ('ts_quantile(CLOSE, 20, 1.5)',
                'ts_quantile(CLOSE, 20, -0.1)',
                'ts_quantile(CLOSE, 20, p=2.0)'):
        try:
            parse_expression(bad)
            raise AssertionError(f'{bad} 硬域越界未被 parse 拒绝')
        except DSLSecurityError as e:
            assert '越界' in str(e) or '合法域' in str(e), str(e)
    # 硬域边界与合法值
    parse_expression('ts_quantile(CLOSE, 20, 0.0)')
    parse_expression('ts_quantile(CLOSE, 20, 1.0)')
    out = evaluate(parse_expression('ts_quantile(CLOSE, 20, 0.5)'),
                   {'CLOSE': x})
    assert np.isfinite(out).any()
    # 硬域运行时仍兜底（动态 p）
    try:
        FUNC_REGISTRY['ts_quantile'](x, 20, 1.5)
        raise AssertionError('硬域运行时闸漏网')
    except DSLParamError:
        pass

    # ② 软域：越界手写参数合法（1.5σ / scale 0.1 / exponent -1）
    w = eval_panel(parse_expression('cs_winsorize(CLOSE, 1.5)'), panel2d)
    assert np.isfinite(np.asarray(w, float)).any(), \
        'winsorize 1.5σ（旧回归钉死行为）被误杀'
    s = eval_panel(parse_expression('cs_scale(CLOSE, 0.1)'), panel2d)
    assert np.isfinite(np.asarray(s, float)).any()
    pw = evaluate(parse_expression('signed_power(CLOSE, -1)'), {'CLOSE': x})
    assert np.isfinite(pw).any(), 'signed_power 负指数（文档点名 -1）被误杀'
    # 软域的有限性仍然强制（NaN 无软硬之分）
    try:
        FUNC_REGISTRY['signed_power'](x, np.nan)
        raise AssertionError('软域 NaN 应被有限性闸拒绝')
    except DSLParamError:
        pass

    # ③ expanding_percentile 的 float 概率槽：无 ParamRange 元数据 → 只强制
    #    有限性（不编造 [0,1] 域）；同函 int 窗口槽规则仍在
    parse_expression('expanding_percentile(CLOSE, 0.1, 20)')
    try:
        FUNC_REGISTRY['expanding_percentile'](x, 0.5, 0)
        raise AssertionError('expanding_percentile 窗口槽=0 漏网')
    except DSLParamError:
        pass


def test_p1_17_legal_calls_numerically_identical():
    """合法调用数值零影响：注册包装函数 vs 原语内核逐位一致。"""
    # [恢复] 2026-10-06: 内核来源改回本包（v2 自我封闭）
    from utils.ast.v2 import functions as fns
    rng = np.random.default_rng(7)
    x = rng.normal(100, 3, 120)
    y = x + rng.normal(0, 1, 120)

    cases = [
        ('ts_mean', (x, 20), (x, 20)),
        ('ts_corr', (x, y, 30), (x, y, 30)),
        ('ts_autocorr', (x, 1, 10), (x, 1, 10)),
        ('expanding_percentile', (x, 0.1, 20), (x, 0.1, 20)),
    ]
    for name, reg_args, raw_args in cases:
        a = np.asarray(FUNC_REGISTRY[name](*reg_args), dtype=float)
        b = np.asarray(getattr(fns, name)(*raw_args), dtype=float)
        assert a.tobytes() == b.tobytes(), f'{name} 合法调用经包装后位级变化'
    # 软域越界值也要位级一致（包装器只校验，不改数值；cs_winsorize 收 2D）
    x2 = np.stack([x, x + 0.7, x - 0.7], axis=1)
    a = np.asarray(FUNC_REGISTRY['cs_winsorize'](x2, 1.5), dtype=float)
    b = np.asarray(fns.cs_winsorize(x2, 1.5), dtype=float)
    assert a.tobytes() == b.tobytes(), '软域合法越界值位级变化'


# ============================================================
# [新增] 2026-10-04 P1-18: GP v51 random_seed 贯通生成侧随机流
# ============================================================

def test_p118_random_seed_reproduces_tree_rng():
    """P1-18: random_seed 必须同时管住 numpy 主流与 tree_gen 的 stdlib Random。

    修复前：TreeGenConfig.rng 在构造时用系统熵 default_factory，random_seed
    只种了 numpy 侧 → 同 seed 两次 run 的 best 不同（实测 0.0459/0.0430）。
    本用例端到端固化：新实例同 seed、同实例二次 run 都要逐位一致；
    调用方显式 rng 不被引擎替换；rng 类型错误启动期拒绝。
    """
    import random as _random
    # [登记] 2026-10-06 包外依赖②（见本文件头「边界与注意」）：GP v51 的 rng 用例
    #   借 v2 的 eval_colwise 作 evaluator；属跨模块集成测试，依赖方向 = v2 测试 → gp。
    from utils.gp.v51 import GPEngineV51, EvolutionConfig
    from utils.gp.v51.config import TreeGenConfig

    # ① TreeGenConfig 来源标记
    assert TreeGenConfig()._rng_managed is True
    own = TreeGenConfig(rng=_random.Random(123))
    assert own._rng_managed is False
    try:
        TreeGenConfig(rng=np.random.default_rng(1))
        raise AssertionError('numpy Generator 误作 stdlib rng 未被拒绝')
    except TypeError:
        pass

    # ② 端到端：同 seed 两次 run 完全一致
    rng_d = np.random.default_rng(0)
    TT, NN = 100, 6
    close = np.exp(np.cumsum(rng_d.normal(0, 0.02, (TT, NN)), axis=0)) * 10
    data = {'CLOSE': close, 'VOLUME': rng_d.lognormal(10, .5, (TT, NN))}
    fret = np.full((TT, NN), np.nan)
    fret[:-1] = close[1:] / close[:-1] - 1

    def evaluator(tree):
        return eval_colwise(tree, data, TT, NN)

    class _IC:
        def compute(self, fv):
            m = np.isfinite(fv) & np.isfinite(fret)
            if m.sum() < 20 or np.nanstd(fv[m]) == 0:
                return -999.0
            return float(np.corrcoef(fv[m], fret[m])[0, 1])

    def make_engine():
        cfg = TreeGenConfig(weights={
            'ts_mean': 1, 'ts_std': 1, 'ts_roc': 1, 'ts_delay': 1,
            'ts_zscore': 1, 'ema': 1, 'ts_rank': 1, 'ts_scale': 1,
        })
        evo = EvolutionConfig(population_size=12, generations=2, max_depth=4,
                              motif_enabled=False, seed_ratio=0.0,
                              random_inject_ratio=0.2, elite_ratio=0.1)
        return GPEngineV51(evaluator=evaluator, fitness=_IC(),
                           tree_config=cfg, evo_config=evo, random_seed=7,
                           failure_counter=False)

    r1 = make_engine().run(verbose=False)
    r2 = make_engine().run(verbose=False)
    assert r1['best_expression'] == r2['best_expression'], \
        '新实例同 seed 结果不一致（tree_config.rng 未被播种）'
    assert r1['best_fitness'] == r2['best_fitness']
    eng = make_engine()
    r3 = eng.run(verbose=False)
    assert r3['best_expression'] == r1['best_expression'], \
        '同实例第二次 run 未从同一颗种子重放（复现性依赖 run 历史）'

    # ③ 显式 rng 的 config：引擎绝不替换（调用方控制面）
    cfg = TreeGenConfig(rng=_random.Random(123), weights={'ts_mean': 1})
    evo = EvolutionConfig(population_size=6, generations=1,
                          motif_enabled=False)
    e = GPEngineV51(evaluator=evaluator, fitness=_IC(), tree_config=cfg,
                    evo_config=evo, random_seed=7, failure_counter=False)
    saved = cfg.rng
    e.run(verbose=False)
    assert cfg.rng is saved, '引擎覆盖了调用方显式传入的 rng'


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
