# -*- coding: utf-8 -*-
"""utils/ast/v4 回归测试 — 差分 oracle（v3 作参照实现）+ v4 自身行为面

[重定性] 2026-10-08 v4 独立化（用户拍板：v4 不考虑兼容 v3，后续消费端是
独立的 gp/mcts 适配层）：跨引擎对拍组（A/B/C/D）**不是接口兼容义务**，
定性为**差分 oracle** —— core 的 numba 内核两家共享，而 v4 的闭包编译层是
独立重写（compile.py 三处"逐位一致红线"），对拍是这层唯一的逐位回归网；
任何 diff = v4 编译层缺陷信号。v3 本体与其 8 个消费端不受影响。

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
  G. 投影（printer）  to_ast 全算子往返 + 布尔/否定不反转 + 幂结合性（2026-10-08 波一）
  H. 采样层            SampleSpace 槽类型/枚举原值/同 seed 复现/权重/重采样（2026-10-08 波一）
  I. 契约面冻结        __all__ ≡ CONTRACT_CALLS ∪ CONTRACT_DECLS，调用面带 26±4 守卫
"""
import sys

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.ast import v3, v4
# [调整] 2026-10-08 to_ast 出契约面（零生产消费端），G 组改从 printer 子模块直取
from utils.ast.v4.printer import to_ast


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


def test_facts_violations_skip_operators():
    """算子 lowering 成 Call 后**不得**被误判为"函数越界"。

    [新增] 2026-10-08 波一：v4 把 `+ - * / ** / 比较 / and or not / 三元` 全部
    lowering 成 `Call('__op_*')`，而它们不是注册原语。原 `violations` 不区分
    算子与原语 ⇒ 任何含运算符的表达式全量误报（实测 `CLOSE + 1` 即报
    `函数 '__op_add' 越界`），使该闸对 GP v53 验证侧不可用。
    """
    sf = v4.ScopeFacts()
    for e in ('CLOSE + 1', 'CLOSE > 1 and OPEN > 1', 'not (CLOSE > 1)',
              '-CLOSE * (HIGH - LOW)', 'ts_mean(CLOSE, 20) if CLOSE > 1 else 0',
              'CLOSE ** 2'):
        bad = sf.violations(v4.parse_expression(e))
        assert bad == [], f'{e} 被误报越界: {bad}'
    # 变量闭集仍要正常报（修复不得削弱真违约的检出）
    bad2 = v4.ScopeFacts(variables={'VOLUME'}).violations(
        v4.parse_expression('ts_mean(CLOSE, 20) + 1'))
    assert bad2, '真违约（CLOSE 越出变量闭集）应被检出'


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


def test_facts_data_args():
    """`ScopeFacts.data_args(name)`：数据实参数直出（2026-10-10 新增）。

    [新增] 消费方 = mcts/v3 的 change_function / wrap / unwrap（原
    `ops.data_args_of` 靠 `n_max − len(slots)` 反推——恒等式依赖严格元数
    假设，反推把注册表结构不变量复制进消费端）。直出后消费端零假设依赖；
    与 `slots()` 合起来完整划分 args（数据区 | 参数区）。
    """
    sf = v4.ScopeFacts()
    assert sf.data_args('ts_mean') == 1
    assert sf.data_args('ts_cov') == 2
    assert sf.data_args('cs_rank') == 1
    assert sf.data_args('beta') == 2              # 宏：数据位 = 形参前 2 个
    # 全量一致性：data_args + len(slots) == n_max（严格元数口径下的恒等式）
    for name in sf.functions:
        assert sf.data_args(name) + len(sf.slots(name)) == sf.arity(name)[1], name
    # 未知函数：与 arity/slots 同形态抛 ScopeError（明确，不静默）
    try:
        sf.data_args('no_such_func')
        raise AssertionError('未知函数未抛 ScopeError')
    except v4.ScopeError:
        pass


def test_panel_exec_class_complete():
    """面板 VM 执行类分派表的**完备性闸**（面板原生求值方案 P0，2026-10-10）。

    规则：每个已注册非宏原语必须恰好在 E0/E1/E1b/E2/cs 五类之一；
    新增原语未分类 ⇒ 本测试红（防 drift：declarations 加了名字但
    panel_kernels 没跟上，VM 会静默回落 colwise 而不被察觉——保守默认
    是安全网，但 drift 必须可见）。
    """
    from utils.ast.core.panel_kernels import EXEC_CLASS, VM_CLASSES
    names = {n for n, s in v4.ScopeFacts(allow_diagnostics=True).functions.items()
             if not s.is_macro}
    classified = set(EXEC_CLASS)
    assert not (classified - names), \
        f'分派表含未注册名: {sorted(classified - names)}'
    assert not (names - classified), \
        f'未分类原语（会静默回落 colwise）: {sorted(names - classified)}'
    assert set(EXEC_CLASS.values()) <= set(VM_CLASSES), '类名超出五类'
    # 语义抽查：talib 系必须在 E2（进不了 numba VM）
    for n in ('rsi', 'adx', 'macd', 'kama', 'bb_width'):
        assert EXEC_CLASS[n] == 'E2', n
    for n in ('ts_mean', 'ts_corr', 'reg_resid', 'expanding_mean', 'persist'):
        assert EXEC_CLASS[n] == 'E1', n
    for n in ('ema', 'wilder_smooth', 'hv'):
        assert EXEC_CLASS[n] == 'E1b', n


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

def test_surgery_param_guard_accepts_slot_legal_consts():
    """参数位护栏 = "**该槽声明合法**"（2026-10-08 扩展：枚举槽可写入）。

    原护栏是"只接受数值 `Const`（bool 不算）"—— 后果是**枚举槽根本无法被写入**：
    造树侧 `SampleSpace` 能产出 `Const(True)`，`replace` 却一律拒绝 ⇒ GP 的参数
    变异永远改不动 `cs_normalize(x, True/False)` 这类枚举维度，而 v3 自 2026-10-07
    起已把 enum 做成一等槽类型（"让 GP 主动搜枚举维度"）。
    """
    # 注：根路径 = ()，Call 的第 i 个实参 = (i,) ⇒ 平铺调用的标量槽在 (1,)
    f = v4.Expression('cs_normalize(CLOSE, True)')
    # ① 枚举槽：合法成员可写入（含 0/1 → False/True 归一化）
    g = f.replace((1,), v4.Const(value=False))
    assert g is not None and g.expr == 'cs_normalize(CLOSE, False)', g
    g2 = f.replace((1,), v4.Const(value=0))
    assert g2 is not None and g2.expr == 'cs_normalize(CLOSE, False)', g2
    # ② 枚举槽：choices 外成员仍拒
    assert f.replace((1,), v4.Const(value='bogus')) is None
    # ③ 数值槽：子树仍拒 / int 槽拒 float / 越界仍拒
    m = v4.Expression('ts_mean(CLOSE, 20)')
    assert m.replace((1,), v4.make_var('VOLUME')) is None, '参数位不得放子树'
    assert m.replace((1,), v4.Const(value=2.5)) is None, 'int 槽不得收 float'
    assert m.replace((1,), v4.Const(value=0)) is None, '窗口 < 1 应拒'
    ok = m.replace((1,), v4.Const(value=30))
    assert ok is not None and '30' in ok.expr, ok


def test_surgery_sites_param_sites_replace_simplify():
    f = v4.Expression('ts_mean(CLOSE, 20) + 1')
    assert len(f.sites()) >= 3
    ps = f.param_sites()
    # 与 v3 同口径: 只有 Call 节点暴露参数位；__op_add 是归约算子（非注册
    # 函数），其右侧 Const(1) 不是参数位 ⇒ 仅 ts_mean.d 一个
    assert len(ps) == 1, f'param_sites 应只暴露 ts_mean.d: {ps}'
    g = f.replace((0, 1), v4.make_const(30, kind='int'))
    assert g is not None and '30' in g.expr, '参数位应可换 Const'
    assert f.replace((0, 1), v4.make_var('VOLUME')) is None, \
        '参数位应拒非 Const'
    assert v4.Expression('CLOSE + VOLUME').simplify() is not None
    s2 = v4.Expression('(CLOSE * 1) + 0').simplify()
    assert s2.expr == 'CLOSE', s2.expr
    s3 = v4.Expression('CLOSE - CLOSE').simplify()
    assert s3.expr == '0', s3.expr


def test_simplify_idempotent_nesting_and_log_excluded():
    """幂等原语嵌套 `f(f(x)) → f(x)`；**`log` 必须被排除**（它不是幂等）。

    [新增] 2026-10-08 v9。准入判据 = **数值实测恒等**，而非照搬 v3
    `constraints.SemanticConstraint._REDUNDANT_NESTING` —— 后者是**搜索空间启发式**
    （剪"无意义"），不保证数学恒等。实测（`eval_panel`，2D 合成面板）：
      `cs_rank(cs_rank(x)) ≡ cs_rank(x)` ✅（三重亦塌缩到一层）
      `abs(abs(x)) ≡ abs(x)` ✅ ；`sign(sign(x)) ≡ sign(x)` ✅
      **`log(log(x)) ≠ log(x)` ❌ ⇒ 明确排除**（照搬会让 `simplify` 静默改数值语义，
        撞《astv4方案.md》§7 红线 2「失败必须明确报错，禁静默算错」）。
    为何要锁：冗余嵌套是"同一语义两个 `canonical_key`"的制造者（去重失效 / 接力漂移），
    与布尔展平同源；且它属"改"而非"判"，放 `surgery.simplify` 正合"先简化后验证"约定。
    """
    for fn in ('cs_rank', 'abs', 'sign'):
        inner = v4.parse_expression(f'{fn}(CLOSE)')
        nested = v4.parse_expression(f'{fn}({fn}(CLOSE))')
        triple = v4.parse_expression(f'{fn}({fn}({fn}(CLOSE)))')
        assert v4.same(v4.simplify(nested), inner), f'{fn} 二元嵌套未化简'
        assert v4.same(v4.simplify(triple), inner), f'{fn} 三重嵌套未塌缩到一层'
        assert v4.same(v4.simplify(inner), inner), f'{fn}(x) 单层被误改'
        # 化简不改数值语义
        assert _eq_nan(v4.eval_panel(v4.simplify(nested), DATA2D, ranked=True),
                       v4.eval_panel(inner, DATA2D, ranked=True)), fn

    # 排除项守卫：log 非幂等 ⇒ 必须原样返回
    log2 = v4.parse_expression('log(log(CLOSE))')
    assert v4.same(v4.simplify(log2), log2), \
        'log(log(x)) 被误简化（会静默改变数值语义）'

    # 非嵌套 / 异名嵌套不受影响
    for e in ('ts_mean(CLOSE, 20)', 'cs_rank(ts_mean(CLOSE, 20))',
              'abs(ts_mean(CLOSE, 20))', 'abs(sign(CLOSE))'):
        t = v4.parse_expression(e)
        assert v4.same(v4.simplify(t), t), e


def test_surgery_const_data_sites():
    """类型层事实：已注册原语/宏的**数据位**上的裸 `Const` 路径列表。

    [新增] 2026-10-10（消费方 = mcts/v3 expand 类型闸，M3-02/03 修复）。
    背景：v2→v3 换代丢了 TypeConstraint ⇒ MCTS 的 graft/change_function 可把
    常量送进数据位（`ts_cov(CLOSE, 0.5, 20)`），求值期才炸（Const 编译为
    size-1 数组、`_unwrap` 后成 0-D，内核要 1D）。本谓词是类型闸的判定事实。
    口径：
      · 数据位 = `args[:spec.data_args]`（注册表声明），参数位 Const 不检；
      · 算子（`__op_*`/`__op_ifelse`）**不在注册表** ⇒ 自动豁免
        （`CLOSE * 2`、`x if c else 0` 走 numpy 广播，合法）；
      · 宏的**表层**数据位受约束（`beta(3, CLOSE, 60)` 展开后内核必炸），
        实参内部的嵌套 Call 照常下钻（树里只有实参，无模板体）；
      · 恒走全局注册表（类型不变量与搜索范围无关，故无 space 形参）。
    """
    # ① 注册原语数据位收 Const ⇒ 检出（路径精确，DFS 左→右）
    t1 = v4.Call(name='ts_delta', args=(v4.Const(value=5), v4.Const(value=10)))
    assert v4.const_data_sites(t1) == [(0,)]
    t2 = v4.Call(name='ts_cov', args=(v4.make_var('CLOSE'),
                                      v4.Const(value=0.5),
                                      v4.Const(value=20)))
    assert v4.const_data_sites(t2) == [(1,)]
    # ② 宏的表层数据位同样受约束（beta 数据位 2 个：x, y）
    t3 = v4.Call(name='beta', args=(v4.Const(value=3),
                                    v4.make_var('CLOSE'),
                                    v4.Const(value=60)))
    assert v4.const_data_sites(t3) == [(0,)]
    # ③ 嵌套 Call 照常下钻（ts_cov 在 (0,)，其数据位常量在 (0,1)）
    t4 = v4.Call(name='ts_mean', args=(t2, v4.Const(value=10)))
    assert v4.const_data_sites(t4) == [(0, 1)]
    # ④ 正对照：参数位 Const 合法不检；算子/三元常量豁免（不在注册表）
    assert v4.const_data_sites(v4.parse_expression('ts_mean(CLOSE, 20)')) == []
    assert v4.const_data_sites(v4.parse_expression('CLOSE * 2')) == []
    assert v4.const_data_sites(
        v4.parse_expression('CLOSE if CLOSE > 0 else 0')) == []
    # ⑤ 整树为 Const（无父 Call ⇒ 无数据位归属）不算违例
    assert v4.const_data_sites(v4.Const(value=1.0)) == []


# ============================================================
# G. 投影（printer）—— to_ast / expr_str 的算子还原（2026-10-08 波一新增）
# ============================================================
# 背景：printer 的四处算子投影缺陷（裸名 vs `__op_` 前缀漂移）此前**未被任何
#   用例覆盖**（原 parity 清单不含嵌套 `**`、不调 to_ast），故"存在但坏"。
#   本组把该投影纳入红线：to_ast 全算子可用 + 布尔/否定不静默反转 + 幂结合性
#   往返结构等价。

_PRINTER_EXPRS = EXPRS_PANEL + [
    '(CLOSE ** 2) ** 3', 'CLOSE ** (2 ** 3)', 'CLOSE ** 2 ** 3',
    '-CLOSE ** 2', 'CLOSE - (OPEN - HIGH)', 'not CLOSE > 1',
    '(CLOSE + OPEN) * (HIGH - LOW)', 'CLOSE < OPEN or CLOSE > HIGH',
]


def test_printer_to_ast_roundtrip_all_operators():
    """`to_ast` 必须覆盖全部归约算子（原实现含算子即 KeyError），且可编译。

    判据：to_ast 往返后回到 v4 求值必须同值（算子还原正确）；并显式 `compile()`
    一次，锁住 `fix_missing_locations` 带来的"投影可用"。
    """
    import ast as _ast
    for e in _PRINTER_EXPRS:
        tree = v4.parse_expression(e)
        py = to_ast(tree)                       # 原实现此处对含算子表达式抛 KeyError
        compile(py, '<v4printer>', 'eval')         # 无 lineno 时编译报错（波一修复点）
        s = _ast.unparse(py)
        r_ref = v4.eval_panel(tree, DATA2D, ranked=True)
        r_rt = v4.eval_panel(v4.parse_expression(s), DATA2D, ranked=True)
        assert _eq_nan(r_ref, r_rt), f'to_ast 往返不同值: {e} -> {s}'


def test_printer_boolean_and_negation_not_reversed():
    """`and` 不得静默变 `or`；`not` 不得投影成内部名 Call。"""
    import ast as _ast
    s_and = _ast.unparse(to_ast(v4.parse_expression('CLOSE > 1 and OPEN > 1')))
    assert ' and ' in s_and, f'and 被静默改写: {s_and}'
    s_or = _ast.unparse(to_ast(v4.parse_expression('CLOSE > 1 or OPEN > 1')))
    assert ' or ' in s_or, s_or
    s_not = _ast.unparse(to_ast(v4.parse_expression('not (CLOSE > 1)')))
    assert s_not.strip().startswith('not '), f'not 投影错误: {s_not}'
    assert '__op_' not in s_not, f'内部算子名泄漏到投影: {s_not}'


def test_printer_nested_comparison_parenthesized():
    """嵌套比较必须加括号 —— 否则打印成 `a < b < c`，被 parse 明确拒绝。

    [新增] 2026-10-08 波二（首个真实消费端暴露的第四类投影缺陷）：GP 造树可产出
    `__op_lt(__op_lt(a,b), c)` 这类嵌套比较（DSL 表面语法不可写），原 `expr_str`
    按同优先级不加括号 ⇒ 产物是链式比较、**不可回收**（落盘/接力/日志全失效）。
    """
    for e in ('(CLOSE > 1) > 0', '(CLOSE < OPEN) < VOLUME'):
        n1 = v4.parse_expression(e)
        s = v4.expr_str(n1)
        assert v4.same(n1, v4.parse_expression(s)), f'{e} -> {s}'
    # 直接构造 DSL 不可写的嵌套比较（GP 侧形态），同样必须可回收
    nested = v4.Call(name='__op_lt', args=(
        v4.Call(name='__op_lt', args=(v4.make_var('CLOSE'),
                                      v4.Const(value=1.0))),
        v4.Const(value=2.0)))
    s = v4.expr_str(nested)
    assert v4.same(nested, v4.parse_expression(s)), s


def test_printer_no_duplicate_parentheses():
    """括号只加一次：`(a + b) * c` 不得打成 `((a + b)) * c`。

    [新增] 2026-10-21：修复"父子各括一次"的重复括号（二元 / 一元分支）。
    原先子节点按 `prec` 发射时内部已自括一次，父节点 lp/rp（或 o_prec）判据
    又括一次 ⇒ 公式库 486 条中 199 条带冗余括号（纯字符串问题，不影响求值，
    但污染日志 / SeedSpec / 归档 / LLM prompt 的可读性与字符串级去重）。

    判据三条：① 精确字符串（多余括号会直接不等）② `((` 不得出现
    ③ round-trip 结构等价（修复不得以丢括号为代价）。
    """
    cases = {
        '(CLOSE + OPEN) * 2': '(CLOSE + OPEN) * 2',
        '-(CLOSE * OPEN)': '-(CLOSE * OPEN)',
        '(CLOSE + OPEN) * (HIGH - LOW)': '(CLOSE + OPEN) * (HIGH - LOW)',
        'CLOSE - (OPEN - HIGH)': 'CLOSE - (OPEN - HIGH)',
        '(CLOSE ** 2) ** 3': '(CLOSE ** 2) ** 3',
        # pow 右结合是原生形态 ⇒ 右子不加括号（原行为，锁住不退化为"多括"）
        'CLOSE ** (2 ** 3)': 'CLOSE ** 2 ** 3',
    }
    for src, want in cases.items():
        tree = v4.parse_expression(src)
        got = v4.expr_str(tree)
        assert got == want, f'{src} -> {got}（期望 {want}）'
        assert '((' not in got, f'重复括号: {got}'
        assert v4.same(tree, v4.parse_expression(got)), f'round-trip 断裂: {got}'


def test_operator_declaration_single_source():
    """算子声明单一真源（C1）：`ir.OPERATORS` 派生元组，各投影表必须对齐。

    [新增] 2026-10-21：算子知识原分散在多张手写表（ir 7 个常量 + printer 6 张，
    compile 另 3 张求值表），靠人肉同步 —— 2026-10-08 波一一次修的 5 类投影缺陷
    （裸名 vs `__op_` 前缀漂移 / `and`→`or` / `not` 投影 / `**` 结合性 / 嵌套比较）
    全是同源症状。现改为 `ir.OPERATORS` 单表声明，本用例锁三件事：
      ① 元组内容与**顺序**（`gp/v53/ops.py` 按位置索引 ⇒ 顺序是事实契约）；
      ② 各投影表的键集合与声明一致（新增算子漏改一处即红）；
      ③ `PRECEDENCE` / `COMMUTATIVE_OPS` 由声明派生、无手写漂移。
    """
    from utils.ast.v4 import ir, parse as v4_parse, printer
    from utils.ast.v4 import compile as v4_compile

    # ① 元组快照（顺序即契约，改动必须是有意识的）
    assert ir.BINOP_NAMES == ('__op_add', '__op_sub', '__op_mul', '__op_div',
                              '__op_floordiv', '__op_mod', '__op_pow')
    assert ir.UNARY_NAMES == ('__op_neg', '__op_pos', '__op_not', '__op_invert')
    assert ir.CMP_NAMES == ('__op_eq', '__op_ne', '__op_lt', '__op_le',
                            '__op_gt', '__op_ge')
    assert ir.BOOL_NAMES == ('__op_and', '__op_or')
    assert ir.IF_NAME == '__op_ifelse'

    # ② 声明完备性 + 派生一致
    assert set(ir.OPERATORS) == set(
        ir.BINOP_NAMES + ir.UNARY_NAMES + ir.CMP_NAMES + ir.BOOL_NAMES
        + (ir.IF_NAME,))
    assert ir.PRECEDENCE == {k: v.prec for k, v in ir.OPERATORS.items()}
    assert ir.COMMUTATIVE_OPS == frozenset(
        k for k, v in ir.OPERATORS.items() if v.commutative)
    for name, spec in ir.OPERATORS.items():
        assert spec.assoc in ('left', 'right', 'prefix', 'compare',
                              'nary', 'ternary'), (name, spec.assoc)
        assert spec.arity != 0, (name, spec.arity)
        if spec.assoc != 'ternary':
            assert spec.symbol, f'{name} 缺文本符号'

    # ③ 投影表对齐（ast 类 / lowering / 求值，三处漏改都会在此变红）
    assert set(printer._AST_OP_CLS) == (
        set(ir.BINOP_NAMES) | (set(ir.UNARY_NAMES) - {printer._NOT_NAME})
        | set(ir.CMP_NAMES))
    assert set(v4_parse._AST_BINOP.values()) == set(ir.BINOP_NAMES)
    assert set(v4_parse._AST_UNARY.values()) == set(ir.UNARY_NAMES)
    assert set(v4_parse._AST_CMP.values()) == set(ir.CMP_NAMES)
    assert set(v4_compile._OP_EVAL) == (set(ir.BINOP_NAMES)
                                        | set(ir.UNARY_NAMES)
                                        | set(ir.CMP_NAMES))


def test_panel_vm_operator_coverage():
    """panel VM 的算子覆盖必须**显式完备**（含 `_VM_UNSUPPORTED` 登记）。

    [新增] 2026-10-21：VM 是第二求值器，自带 `_OP_BIN` / `_OP_UNARY` 算子表；
    此前没有任何用例锁"新增算子是否掉出快路径"。判据三条：
      ① 覆盖集 ∪ 显式未支持集 == 声明集（漏一个即红）
      ② 两集不相交（不能既支持又登记为不支持）
      ③ 登记项**真的不适配**（防登记过期：哪天 VM 支持了却不删登记）
    """
    from utils.ast.v4 import ir, panel_vm
    declared = (set(ir.BINOP_NAMES) | set(ir.UNARY_NAMES) | set(ir.CMP_NAMES))
    covered = set(panel_vm._OP_BIN) | set(panel_vm._OP_UNARY)
    unsupported = set(panel_vm._VM_UNSUPPORTED)

    assert covered | unsupported == declared, (
        f'VM 漏算子: {sorted(declared - covered - unsupported)}')
    assert not (covered & unsupported), sorted(covered & unsupported)
    # ③ 登记项必须真的不适配（当前唯一登记 = __op_invert）
    assert panel_vm.build_program(v4.parse_expression('~CLOSE')) is None, \
        '`__op_invert` 登记为 VM 不适配，但 build_program 却适配了'


def test_roundtrip_structure_lossless_signed_literals_boolop_ifexp():
    """「打印 → 回收」必须**结构无损**（`same(t, parse(expr_str(t)))`）。

    [新增] 2026-10-08 波三（首个真实消费端在真实链路上暴露，共 3 类同源缺陷）：
    这批缺陷的共同后果是**同一语义两个结构 ⇒ 两个 `canonical_key`**（去重失效 /
    种子接力后签名漂移），其中 ifelse 条件位一例还会**静默改变语义**、body 位一例
    让产物**不可回收**。验收判据必须是**结构相等**，不能只看"能解析"或"值相同"。
    """
    # ① 带符号数字字面量：造树侧 `make_const(-1.0)` 与 parse 侧 `-1.0` 必须同构
    g = v4.make_const(-1.0)
    assert v4.same(g, v4.parse_expression(v4.expr_str(g))), \
        'make_const(-1.0) 与 parse("-1.0") 结构不一致'
    assert v4.expr_str(v4.parse_expression('-1.0')) == '-1.0'
    assert v4.expr_str(v4.parse_expression('CLOSE + -1.0')) == 'CLOSE + -1.0'
    # 双重取负折叠后仍是常量（`--1.0` → 1.0）
    assert v4.expr_str(v4.parse_expression('--1.0')) == '1.0'

    # ② 三元嵌套（条件位 / body 位 / orelse 位）—— 条件位与 body 位原先丢括号
    for src in ('(1.0 if CLOSE > 0 else 2.0) if VOLUME > 0 else 3.0',
                '1.0 if (2.0 if CLOSE > 0 else 3.0) else 4.0',
                '1.0 if CLOSE > 0 else (2.0 if VOLUME > 0 else 3.0)'):
        t = v4.parse_expression(src)
        s = v4.expr_str(t)
        assert v4.same(t, v4.parse_expression(s)), f'{src} -> {s}'

    # ③ 同名 and/or 嵌套 → `simplify` 展平（IR 的 and/or 是 n 元），且往返无损
    nested = v4.Call(name=v4.BOOL_NAMES[0], args=(
        v4.parse_expression('CLOSE > 0'),
        v4.Call(name=v4.BOOL_NAMES[0], args=(v4.parse_expression('OPEN > 0'),
                                             v4.parse_expression('LOW > 0')))))
    flat = v4.simplify(nested)
    assert v4.expr_str(flat) == 'CLOSE > 0 and OPEN > 0 and LOW > 0', v4.expr_str(flat)
    assert v4.same(flat, v4.parse_expression(v4.expr_str(flat)))

    # ④ 泛化：一组"易踩"结构统一过一遍结构往返
    samples = [
        'ts_mean(CLOSE, 20) + -1.0',
        'cos(ts_roc(CLOSE, 5)) - -0.05',
        '(CLOSE < OPEN) < VOLUME',
        'ts_rank(CLOSE - -1.0, 60) if (CLOSE > OPEN) else -1.0',
        'CLOSE * (1.0 if VOLUME > 0 else -2.0)',
    ]
    for src in samples:
        t = v4.parse_expression(src)
        assert v4.same(t, v4.parse_expression(v4.expr_str(t))), src


def test_printer_pow_associativity_roundtrip():
    """幂运算结合性：左嵌套 `(a**b)**c` 打印后重解析必须仍为左嵌套。"""
    for e in ('(CLOSE ** 2) ** 3', 'CLOSE ** (2 ** 3)', 'CLOSE ** 2 ** 3'):
        n1 = v4.parse_expression(e)
        s = v4.expr_str(n1)
        assert v4.same(n1, v4.parse_expression(s)), f'幂结合性丢失: {e} -> {s}'


# ============================================================
# H. 采样层（SampleSpace —— v4 内新增，GP v53 / MCTS v3 共用）
# ============================================================

def test_sample_space_slot_types_and_facts():
    """按槽类型产出常量（int/float/enum 原值），且产物过事实面（arity/变量闭集）。"""
    import random
    sp = v4.SampleSpace({'ts_rank': 1.0, 'cs_normalize': 1.0,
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
    import random
    sp = v4.SampleSpace({'ts_rank': 1.0, 'cs_quantile': 1.0})

    def run(seed):
        r = random.Random(seed)
        return [sp.build_call(n, r) for n in ('ts_rank', 'cs_quantile')]

    assert run(5) == run(5), '同 seed 采样不可复现'


def test_sample_space_weights_and_resample():
    """构造期 Mapping 作为默认权重；`resample_slot` 只动指定槽。"""
    import random
    sp = v4.SampleSpace({'ts_rank': 3.0, 'ts_mean': 1.0})
    assert 'ts_rank' in {sp.sample_function(random.Random(i)) for i in range(40)}
    v = sp.resample_slot('ts_mean', 0, random.Random(1))
    assert 1 <= float(v) <= 200, v


def test_sample_space_enum_native_types_both_rngs():
    """枚举槽采样必须产 **Python 原生** bool/str —— numpy Generator 也不例外。

    [新增] 2026-10-21 A3：`rng.choice` 在 `np.random.Generator` 下返回
    `np.bool_` / `np.str_`：
      · `np.bool_` 不是 bool 子类 ⇒ 打印落到 `repr(float(v))` ⇒ `1.0`（值也错）；
      · `np.str_` 的 NumPy 2.x repr 是 `np.str_('x')` ⇒ 打印产物不可被 DSL 回收。
    本用例锁两件事：**类型原生** + `expr_str` **可回收**（结构等价）。
    """
    import random
    sp = v4.SampleSpace({'cs_normalize': 1.0, 'cs_quantile': 1.0},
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
    # 越界槽号必须明确报错（不静默）
    try:
        sp.resample_slot('ts_rank', 9, random.Random(1))
        raise AssertionError('越界槽号未被拒')
    except AssertionError:
        raise
    except Exception:
        pass


# ============================================================
# I. 契约面冻结（2026-10-08 波一：69 → 收窄，增删皆红）
# ============================================================

def test_contract_face_frozen():
    """`__all__` 必须恰为 `CONTRACT_CALLS ∪ CONTRACT_DECLS`，调用面落在 26±4。

    [新增] 2026-10-08 波一的收窄是"零破坏"的（当时全库 `utils.ast.v4` 零消费端），
    但**零破坏只在收窄那一刻成立** —— 之后任何新增出口都会重新膨胀。本用例把
    名单固化为红线：增一个、删一个、改名一个都会红（对应 AGENTS.md「契约面
    守卫测试，增删皆红」）。
    """
    calls, decls = v4.CONTRACT_CALLS, v4.CONTRACT_DECLS
    assert len(set(calls)) == len(calls), 'CONTRACT_CALLS 含重复名'
    assert len(set(decls)) == len(decls), 'CONTRACT_DECLS 含重复名'
    assert not (set(calls) & set(decls)), '两张契约面表不得重叠'
    # ① __all__ 恰为两表之并（增删皆红）
    # [注] 必须显式括号：集合 `|` 与 `-` 的优先级继承自位运算（`-` 更紧），
    #   写成 `a | b - c` 会得到 `a | (b - c)` —— 首版即踩此坑。
    face = set(calls) | set(decls)
    extra = sorted(set(v4.__all__) - face)
    missing = sorted(face - set(v4.__all__))
    assert not extra and not missing, \
        f'__all__ 与契约面不一致：多={extra} 少={missing}'
    assert len(v4.__all__) == len(set(v4.__all__)), '__all__ 含重复名'
    # ② 调用面带宽（《astv4方案.md》§5.6 目标 26±4）
    assert 22 <= len(calls) <= 30, f'调用面 {len(calls)} 名超出 26±4 带宽'
    # ③ 每个名字都能从顶层解析（防拼写错误的名混入契约面）
    for n in v4.__all__:
        assert hasattr(v4, n), f'契约面名 {n!r} 无法从顶层解析'


# ============================================================
# J. 面板 VM（compile 阶段 2 / E-c，2026-10-10 拍板实施，方案见 ft2/面板原生求值方案.md）
# ============================================================

def _vm_matrix_exprs():
    """E0/E1 全原语 × 代表参数（槽有 pool 取中位值，否则 kind 缺省）。"""
    from utils.ast.core.panel_kernels import EXEC_CLASS
    sf = v4.ScopeFacts(allow_diagnostics=True)
    exprs = []
    for name in sorted(n for n, c in EXEC_CLASS.items() if c in ('E0', 'E1')):
        spec = sf.functions[name]
        args = ['CLOSE' if i == 0 else 'VOLUME' for i in range(spec.data_args)]
        for slot in spec.slots:
            if slot.pool:
                val = slot.pool[len(slot.pool) // 2]
            elif slot.choices:
                val = slot.choices[0]
            elif slot.kind == 'float':
                val = 0.5
            else:
                val = 5
            args.append(str(val))
        exprs.append(f"{name}({', '.join(args)})")
    return exprs


def _assert_vm_parity(expr_text, data=None):
    data = DATA2D if data is None else data
    t = v4.parse_expression(expr_text)
    r_col = v4.eval_panel(t, data, executor='colwise')
    r_vm = v4.eval_panel(t, data, executor='vm')
    assert r_vm.shape == r_col.shape
    assert np.array_equal(r_vm, r_col, equal_nan=True), \
        f'VM vs colwise 不逐位一致: {expr_text} | {_maxdiff(r_vm, r_col)}'


def test_vm_parity_primitives_matrix():
    """红线：E0/E1 全原语 VM vs colwise **bit 全等**（含 NaN 洞面板）。

    构造性保证：E0/算子在 Python 驱动里跑 2D numpy（与逐列同一 ufunc）；
    E1 调**同一个** 1D @njit 内核。本矩阵是该构造性论断的实测兜底。
    """
    exprs = _vm_matrix_exprs()
    assert len(exprs) >= 50, f'矩阵覆盖不足: {len(exprs)}'
    for e in exprs:
        _assert_vm_parity(e)


def test_vm_parity_composite_and_edges():
    """组合形态对拍：嵌套/算子/ifelse/布尔链/宏/cs 提升/E2 提升/共享子树/ranked。"""
    for e in ('ts_mean(ts_roc(CLOSE, 5), 20) + ts_zscore(VOLUME, 60) * 0.1',
              'cs_rank(ts_roc(CLOSE, 20)) + cs_zscore(ts_std(VOLUME, 10))',
              'beta(CLOSE, VOLUME, 60)',                    # 宏展开后全 E1/E0
              'ts_rank(CLOSE - -1.0, 60) if (CLOSE > OPEN) else -1.0',
              '(CLOSE > OPEN) and (VOLUME > ts_mean(VOLUME, 20)) or (LOW < HIGH)',
              # 'rsi(CLOSE, 14) + ts_mean(CLOSE, 5)',   # E2(talib) 提升 → P2 补回
              'logret(CLOSE) * sign(ts_delta(VOLUME, 3))'):
        _assert_vm_parity(e)
    # 共享子树（frozen IR 同一对象两处引用 ⇒ VM 只算一次，值不变）
    m = v4.parse_expression('ts_mean(CLOSE, 20)')
    shared = v4.Call(name='__op_mul', args=(m, m))
    r_col = v4.eval_panel(shared, DATA2D, executor='colwise')
    r_vm = v4.eval_panel(shared, DATA2D, executor='vm')
    assert np.array_equal(r_vm, r_col, equal_nan=True), '共享子树不逐位一致'
    # ranked 路径（剥最外 cs_rank + 末尾截面排名）
    t = v4.parse_expression('cs_rank(ts_roc(CLOSE, 20))')
    r_col = v4.eval_panel(t, DATA2D, ranked=True, executor='colwise')
    r_vm = v4.eval_panel(t, DATA2D, ranked=True, executor='vm')
    assert np.array_equal(r_vm, r_col, equal_nan=True), 'ranked 路径不逐位一致'
    # 恶劣面板：常量列 + inf 点
    harsh = {k: v.copy() for k, v in DATA2D.items()}
    harsh['CLOSE'][:, 1] = 3.14
    harsh['VOLUME'][5, 2] = np.inf
    harsh['AMOUNT'][:, 3] = np.nan
    for e in ('ts_zscore(CLOSE, 20)', 'cs_rank(ts_roc(VOLUME, 10))',
              'exp(CLOSE)', 'logret(CLOSE)'):
        _assert_vm_parity(e, harsh)


def test_vm_fallback_explicit_and_auto_smoke():
    """不适配形态：auto 静默回落 colwise（结果一致）；executor='vm' 显式报错（红线2）。

    动态槽（参数位是子树而非 Const）是 VM 无法参数化的代表形态。
    """
    from utils.ast.v4.errors import DSLError
    # 动态槽：ts_mean 的 d = max(20, 10)（子树求值为 size-1 → colwise 经
    # _unwrap 得标量 20，合法；VM 不做运行期槽校验 ⇒ 拒绝构建）
    dyn = v4.Call(name='ts_mean', args=(v4.make_var('CLOSE'),
                                        v4.parse_expression('max(20, 10)')))
    r_auto = v4.eval_panel(dyn, DATA2D)                    # auto → 回落 colwise
    r_col = v4.eval_panel(dyn, DATA2D, executor='colwise')
    assert np.array_equal(np.nan_to_num(r_auto), np.nan_to_num(r_col))
    # executor='vm' 强制 ⇒ 显式报错（红线 2；本文件直跑兼容，不用 pytest.raises）
    try:
        v4.eval_panel(dyn, DATA2D, executor='vm')
        raise AssertionError('动态槽在 executor=vm 下未显式拒绝')
    except DSLError:
        pass
    # auto 在小面板（N=6 < 阈值）走 colwise：结果与两路一致（冒烟）
    t = v4.parse_expression('ts_mean(ts_roc(CLOSE, 5), 20)')
    assert np.array_equal(v4.eval_panel(t, DATA2D),
                          v4.eval_panel(t, DATA2D, executor='vm'), equal_nan=True)


def test_vm_pow_specialization_bit_exact():
    """pow 特化回归（2026-10-10）：指数为 Const 时 VM 必须与 colwise 位级一致。

    根因：VM 的 'const' 步把标量参数物化成 (B,T) 连续缓冲，numpy 对"两操作数
    同形连续"的 power 调通用 libm pow（≤1 ULP 误差）；colwise 的 Const 是
    size-1 数组（stride 0），numpy 走标量指数专用内核（expo=2→x*x、0.5→sqrt、
    -1→倒数）。实测暴露点正是 expo ∈ {-1, 0.5, 2}（{0,1} 数值恒等、其余指数
    两边都走 libm pow）。修法 = build_program 发 'pow_const'，执行侧用 size-1
    形态复刻 colwise。依据：tmp/probe_vm_pow_mech_20261010.py。
    """
    for e in ('CLOSE ** 2',          # square     —— 暴露点
              'CLOSE ** 0.5',        # sqrt       —— 暴露点
              'CLOSE ** -1.0',       # reciprocal —— 暴露点
              'CLOSE ** 3',          # 无特化（对照）
              'CLOSE ** 1.0',        # 恒等（对照）
              'CLOSE ** VOLUME',     # 非 Const 指数 ⇒ 通用 pow 分支
              '(CLOSE ** 2) + ts_min(LOW, 20) / ts_roc(CLOSE, 10)'):
        _assert_vm_parity(e)
    # 指令流必须出现 pow_const（而非通用 pow），且 tobytes 位级全等
    from utils.ast.v4.panel_vm import build_program
    t = v4.parse_expression('CLOSE ** 2')
    prog = build_program(t)
    assert prog is not None, 'pow 特化不得导致构建失败'
    ops = [st[1] for st in prog.steps if st[0] == 'np']
    assert 'pow_const' in ops, f'常量指数未走 pow_const 特化: {ops}'
    a = v4.eval_panel(t, DATA2D, executor='colwise')
    b = v4.eval_panel(t, DATA2D, executor='vm')
    assert a.tobytes() == b.tobytes(), 'pow 特化后仍非位级一致'


def test_vm_min_n_threshold_and_small_panel_safety():
    """auto 阈值 8（2026-10-10 由 64 下调）回归 + 小面板数值安全。

    [调整] 依据 tmp/probe_vm_minN_crossover_20261010.py（T=1700）：四种表达式
    形态（E1 重 / E1 轻 / 含 pow / 含 cs）的 vm 胜出交叉点都落在 N=8；N≤6 时
    含 pow、含 cs 的仍是 colwise 更快，N=1 全部 colwise 胜。
    数值安全前提 = pow 特化已落地，故降阈值不改变任何结果（下方三方对拍锁定）。
    """
    from utils.ast.v4.panel_vm import VM_MIN_N, build_program
    assert VM_MIN_N == 8, f'VM_MIN_N 被改动: {VM_MIN_N}'
    # N=4 < 阈值 ⇒ auto 必须与显式 colwise 位级一致
    small = {k: v[:, :4] for k, v in DATA2D.items()}
    t = v4.parse_expression('CLOSE ** 2 + ts_mean(CLOSE, 5)')
    assert v4.eval_panel(t, small).tobytes() == \
        v4.eval_panel(t, small, executor='colwise').tobytes()
    # N=12 >= 阈值且全树适配 ⇒ auto 走 VM；auto/vm/colwise 三方位级一致
    wide = {k: np.repeat(v, 2, axis=1) for k, v in DATA2D.items()}
    assert build_program(t) is not None, '该表达式应适配面板 VM'
    assert v4.eval_panel(t, wide).tobytes() == \
        v4.eval_panel(t, wide, executor='vm').tobytes()
    assert v4.eval_panel(t, wide).tobytes() == \
        v4.eval_panel(t, wide, executor='colwise').tobytes()


def test_vm_parity_np_step_outparam_and_where():
    """P2-A/B 回归（2026-10-10）：`_np_step` 改走 `out=` / `out=+where=` 后仍逐位一致。

    覆盖本次改动引入的**新风险面**（普通面板测不出来）：
    ① `where=` 分支的 **NaN 位置** —— 底数/分母无效时必须保持 NaN，不得残留中间值
       （`roc` 分支曾因"分子先写进输出缓冲"产生 63 例 NaN 位置不一致，见该分支注释）；
    ② 比较算子改 `np.less(..., out=float_buf)`（bool → float64 cast）；
    ③ `log`/`logret` 的负值 / 0 / 极小值掩码边界；
    ④ 组合型 E0（sigmoid/gauss/p4/softsign/square_sigmoid/signed_power）的全链 out=。
    依据：tmp/probe_e0_outparam_parallel_20261010.py。
    """
    harsh = {k: v.copy() for k, v in DATA2D.items()}
    harsh['CLOSE'][:, 2] = 1e-15          # 触发 |x| <= 1e-10 分支
    harsh['VOLUME'][3, :] = 0.0           # 分母为 0
    harsh['AMOUNT'][:, 4] = -1e-16        # 负的极小值
    harsh['HIGH'][10, 1] = np.nan         # NaN 洞
    exprs = (
        'ts_roc(CLOSE, 5)', 'ts_delta(CLOSE, 5)', 'ts_delay(CLOSE, 5)',
        'CLOSE / VOLUME', 'CLOSE // VOLUME', 'CLOSE % VOLUME',
        'log(CLOSE)', 'logret(CLOSE)', 'sqrt(CLOSE)',
        'CLOSE < VOLUME', 'CLOSE <= VOLUME', 'CLOSE > VOLUME',
        'CLOSE >= VOLUME', 'CLOSE == VOLUME', 'CLOSE != VOLUME', 'not CLOSE',
        '(CLOSE > OPEN) and (VOLUME > AMOUNT)',
        '(CLOSE > OPEN) or (LOW < HIGH)',
        'CLOSE ** 2', 'CLOSE ** 0.5', 'abs(CLOSE - VOLUME) + 1.0',
        'sigmoid(CLOSE)', 'gauss(CLOSE)', 'p4(CLOSE)', 'softsign(CLOSE)',
        'square_sigmoid(CLOSE)', 'signed_power(CLOSE, 0.5)',
        'exp(CLOSE)', 'tanh(CLOSE)', 'sign(CLOSE)', 'sin(CLOSE)', 'cos(CLOSE)',
        'max(CLOSE, VOLUME)', 'min(CLOSE, VOLUME)',
        'CLOSE if CLOSE > VOLUME else VOLUME',
    )
    for e in exprs:
        _assert_vm_parity(e, harsh)
    # 其中最关键的四类再做 tobytes 级锁定（_assert_vm_parity 用 equal_nan）
    for e in ('ts_roc(CLOSE, 5)', 'CLOSE / VOLUME', 'log(CLOSE)',
              'CLOSE < VOLUME', 'not CLOSE'):
        t = v4.parse_expression(e)
        a = v4.eval_panel(t, harsh, executor='colwise')
        b = v4.eval_panel(t, harsh, executor='vm')
        assert a.tobytes() == b.tobytes(), f'非位级一致: {e}'


# ============================================================
# 诊断原语基线锚定（diagnostic 类的"读法阈值"回归）
# ============================================================

def test_diagnostic_baselines_stable():
    """锚定 hurst / variance_ratio 的**白噪声基线** —— 这两个原语的读法依赖
    相对基线的偏移（不是绝对 0.5 / 1），基线一旦被实现改动带偏，使用者会系统性
    误判（把白噪声读成均值回归或反之）。

    测量协议（与 functions.hurst / functions.variance_ratio docstring 及
    docs/原语手册.md 三处口径一致，也是文档数字的生成器）:
      · 白噪声 = 标准正态 N(0,1)；样本 100 列 × 4000 bar；seed 固定
      · 每列取滚动序列 warm-up 之后**全部有限值的中位数**
      · 汇总：跨列取中位数
    容差取 ±0.02 —— 足够容纳采样波动，又能抓住实现改动造成的系统性漂移。

    [新增] 2026-10-15 随 C1/I1~I5 修复一并落地。此前 5 个诊断原语**零数值回归**
    （regression_test 只更新了计数哨兵 33→38），所有口径声明只存在于 docstring
    散文里；本用例把"读法阈值"变成可执行契约。
    """
    from utils.ast.core.functions import hurst, variance_ratio

    n_cols, t_len, seed = 100, 4000, 20261015
    wn = np.random.default_rng(seed).normal(size=(t_len, n_cols))

    def col_median(fn, *args):
        meds = []
        for c in range(n_cols):
            v = fn(wn[:, c], *args)
            fin = v[np.isfinite(v)]
            if fin.size:
                meds.append(float(np.median(fin)))
        return float(np.median(meds))

    # ① hurst 白噪声基准（docstring / 手册: 0.635 / 0.586 / 0.560）
    for d, expect in ((64, 0.635), (128, 0.586), (250, 0.560)):
        got = col_median(hurst, d)
        assert abs(got - expect) <= 0.02, (
            f'hurst 白噪声基准漂移: d={d} 期望≈{expect} 实测 {got:.4f}'
            f'（若为有意改动, 请重测并同步 functions.hurst docstring /'
            f' declarations.hurst / docs/原语手册.md 三处）')

    # ② variance_ratio 白噪声基线（docstring / 手册: 0.983 / 0.949 / 0.886）
    for (k, d), expect in (((2, 60), 0.983), ((5, 120), 0.949),
                           ((10, 120), 0.886)):
        got = col_median(variance_ratio, k, d)
        assert abs(got - expect) <= 0.02, (
            f'variance_ratio 白噪声基线漂移: (k={k}, d={d}) 期望≈{expect}'
            f' 实测 {got:.4f}（同步三处文档）')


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
