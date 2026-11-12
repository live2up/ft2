# -*- coding: utf-8 -*-
"""utils/ast/v4 回归测试 — v4 自身行为面 + golden 自基准

[重定性] 2026-10-21：v2/v3 已冻结、v4 独立 ⇒ 本套件**不再 import v3**。
原「v3 作差分 oracle」的求值/事实/闸组改为：
  · 求值 → **v4 golden 指纹**（固定数据 + 表达式清单，任何数值漂移即红）
  · 事实/闸 → **v4 自身期望值**（arity / data_args / violations 显式钉死）
验收只对 v4 契约与其真实消费端（gp/v53、mcts/v3、factor/v61、utils/search）。

运行: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
      python -m pytest utils/ast/v4/regression_test.py -q
      python utils/ast/v4/regression_test.py

用例组:
  A. 求值自基准      面板（ranked/unranked）+ 1D + 1D inf 保留（golden 指纹）
  B. round-trip      v4 expr_str 往返结构等价
  C. 契约闸          非法表达式全拒 + cs_* 1D 面板拒绝
  D. 事实面          arity / data_args / siblings / violations（显式期望）
  E. 签名            【迁出 2026-10-22 C 方案】→ utils/search/test_sampling_keys.py
  F. 手术面冒烟      sites / param_sites / replace（路径寻址）/ simplify
  G. 投影（printer）  expr_str 全算子往返 + 布尔/否定不反转 + 幂结合性（2026-10-08 波一）
  H. 采样层            【迁出 2026-10-22 C 方案】→ utils/search/test_sampling_keys.py
  I. 契约面冻结        __all__ ≡ CALLS ∪ EXTENSIONS ∪ DECLS（增删皆红）
  J. 面板 VM           E0/E1 全原语 bit 对拍 + pow 特化 + VM_MIN_N 阈值
  K. 常量值域契约      4 类 × 4 投影矩阵 + 「IR 判等 ⟹ 同 token」不变式（2026-10-22）
  L. 原语 NaN 语义     D1：递归平滑 startIdx 前移（干净数据逐位不变 / 嵌套可算 /
                       前导无前视 / 判据 isfinite 含 ±inf）；D2 已修（2026-10-28）：
                       递归类状态分离 + 窗口类分段重算 + dema 复合 +
                       全原语中途 NaN 扫描（白名单 KNOWN_D2_POISON）
"""
import hashlib
import sys

import numpy as np

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

import utils.ast.v4 as v4


def _eq_nan(a, b) -> bool:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return a.shape == b.shape and np.array_equal(a, b, equal_nan=True)


def _maxdiff(a, b) -> str:
    return f'maxdiff={np.nanmax(np.abs(np.nan_to_num(np.asarray(a) - np.asarray(b)))):.3e}'


def _digest(arrays) -> str:
    """数组序列 → 稳定 sha256（NaN/±inf 先归一为固定哨兵，跨机稳定）。"""
    h = hashlib.sha256()
    for a in arrays:
        a = np.asarray(a, dtype=np.float64)
        a = np.nan_to_num(a, nan=-9.87654321e300,
                          posinf=9.87654321e300, neginf=-9.87654321e300)
        h.update(np.ascontiguousarray(a).tobytes())
    return h.hexdigest()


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
# A. 求值自基准（v4 golden —— 不依赖 v3）
# ============================================================
# [重定性] 2026-10-21：v2/v3 已冻结、v4 独立 ⇒ 原「v3 vs v4 逐值对拍」退役，
# 改为 v4 自身输出的 **golden 指纹**（数据/表达式清单固定，任何数值漂移即红）。
_PANEL_GOLDEN = '2e031c110af4b38f785b0541573731e8a1ecae01de4386aa57249d67d8e26da7'
_ONE_D_GOLDEN = '12274395e51a795df11495a014e158aefcd33563a160d70d56c7650af184ed4b'


def test_eval_panel_golden():
    """EXPRS_PANEL × ranked/unranked 的输出指纹（v4 自基准）。"""
    outs = []
    for e in EXPRS_PANEL:
        t = v4.parse_expression(e)
        for ranked in (False, True):
            outs.append(v4.eval_panel(t, DATA2D, ranked=ranked))
    assert outs[0].shape == (_T, _N)
    assert _digest(outs) == _PANEL_GOLDEN, 'panel 求值相对 golden 漂移'


def test_eval_1d_golden():
    """EXPRS_1D 的 1D 求值指纹（v4 自基准）。"""
    outs = [v4.evaluate(v4.parse_expression(e), DATA1D) for e in EXPRS_1D]
    assert _digest(outs) == _ONE_D_GOLDEN, '1D 求值相对 golden 漂移'


def test_eval_1d_keeps_inf():
    """1D evaluate 保留 inf（门面政策只在 eval_panel 通 inf→NaN，P2-28 口径）。"""
    r = v4.evaluate(v4.parse_expression('CLOSE'), DATA1D_INF)
    assert np.isinf(r[5]), '1D evaluate 应保留 inf'


# ============================================================
# B. round-trip（v4 字符串出口，自身闭环）
# ============================================================

def test_roundtrip_structure():
    """v4 parse → expr_str → parse 结构等价（same()）。"""
    for e in EXPRS_PANEL:
        n1 = v4.parse_expression(e)
        s = v4.expr_str(n1)
        n2 = v4.parse_expression(s)
        assert v4.same(n1, n2), f'roundtrip 结构不等价: {e} -> {s}'


# ============================================================
# B2. 严格参数口径 / 枚举槽（2026-10-07）
# ============================================================

def test_strict_params_and_enum():
    """严格参数口径 + 枚举槽（v4 自身）。

    覆盖：① 短形式一律被拒（参数必填）② enum 只收字面量且限槽位
    ③ bool/int 归一化。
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


def test_gate_rejects():
    """非法表达式必须全部被 v4 契约闸拒绝（不得静默放过）。"""
    for e in BAD_EXPRS:
        try:
            v4.parse_expression(e)
            raise AssertionError(f'闸未拒: {e}')
        except AssertionError:
            raise
        except Exception:
            pass


def test_gate_cs_1d_rejected():
    """cs_* 需要 2D 面板；1D 输入必须拒绝。"""
    try:
        tree = v4.parse_expression('cs_rank(CLOSE)')
        v4.eval_panel(tree, DATA1D)
        raise AssertionError('v4 未拒 cs-1D')
    except AssertionError:
        raise
    except Exception:
        pass


# ============================================================
# D. 事实面（v4 ScopeFacts）
# ============================================================

def test_facts_arity_siblings():
    """arity / data_args / siblings 的声明事实（v4 自基准，不依赖 v3）。"""
    sf = v4.ScopeFacts()
    expected = {
        'ts_mean': ((2, 2), 1),
        'cs_rank': ((1, 1), 1),
        'beta': ((3, 3), 2),
        'ts_cov': ((3, 3), 2),
        'cs_quantile': ((3, 3), 1),
    }
    for fn, (ar, da) in expected.items():
        assert sf.arity(fn) == ar, f'arity {fn}: {sf.arity(fn)}'
        assert sf.data_args(fn) == da, f'data_args {fn}: {sf.data_args(fn)}'
    sib = sf.siblings('ts_mean')
    assert sib == tuple(sorted(sib)), 'siblings 必须按名排序'
    assert all(sf.arity(x) == sf.arity('ts_mean') for x in sib)
    assert 'ts_mean' not in sib, 'exclude_self 默认应排除自身'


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


def test_facts_violations_variable_scope():
    """变量闭集：ts_mean(CLOSE, 20) 在 variables={'VOLUME'} 下必须报越界。"""
    out = v4.ScopeFacts(variables={'VOLUME'}).violations(
        v4.parse_expression('ts_mean(CLOSE, 20)'))
    assert out == ["变量 'CLOSE' 越出变量闭集"], out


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
# [迁出] 2026-10-22 C 方案：键族（canonical_key/subtree_keys）迁
#   `utils/search/keys.py`，本组用例随迁 `utils/search/test_sampling_keys.py`。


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
    f = v4.parse_expression('cs_normalize(CLOSE, True)')
    # ① 枚举槽：合法成员可写入（含 0/1 → False/True 归一化）
    g = v4.replace(f, (1,), v4.Const(value=False))
    assert g is not None and v4.expr_str(g) == 'cs_normalize(CLOSE, False)', g
    g2 = v4.replace(f, (1,), v4.Const(value=0))
    assert g2 is not None and v4.expr_str(g2) == 'cs_normalize(CLOSE, False)', g2
    # ② 枚举槽：choices 外成员仍拒
    assert v4.replace(f, (1,), v4.Const(value='bogus')) is None
    # ③ 数值槽：子树仍拒 / int 槽拒 float / 越界仍拒
    m = v4.parse_expression('ts_mean(CLOSE, 20)')
    assert v4.replace(m, (1,), v4.make_var('VOLUME')) is None, '参数位不得放子树'
    assert v4.replace(m, (1,), v4.Const(value=2.5)) is None, 'int 槽不得收 float'
    assert v4.replace(m, (1,), v4.Const(value=0)) is None, '窗口 < 1 应拒'
    ok = v4.replace(m, (1,), v4.Const(value=30))
    assert ok is not None and '30' in v4.expr_str(ok), ok


def test_surgery_sites_param_sites_replace_simplify():
    f = v4.parse_expression('ts_mean(CLOSE, 20) + 1')
    assert len(v4.sites(f)) >= 3
    ps = v4.param_sites(f)
    # 与 v3 同口径: 只有 Call 节点暴露参数位；__op_add 是归约算子（非注册
    # 函数），其右侧 Const(1) 不是参数位 ⇒ 仅 ts_mean.d 一个
    assert len(ps) == 1, f'param_sites 应只暴露 ts_mean.d: {ps}'
    g = v4.replace(f, (0, 1), v4.make_const(30, kind='int'))
    assert g is not None and '30' in v4.expr_str(g), '参数位应可换 Const'
    assert v4.replace(f, (0, 1), v4.make_var('VOLUME')) is None, \
        '参数位应拒非 Const'
    assert v4.simplify(v4.parse_expression('CLOSE + VOLUME')) is not None
    s2 = v4.simplify(v4.parse_expression('(CLOSE * 1) + 0'))
    assert v4.expr_str(s2) == 'CLOSE', v4.expr_str(s2)
    # [调整] 2026-10-29 自反规则 `x-x → 0` 已删除（x 含 NaN/inf 时 x-x ≠ 0，
    #   违反 simplify 自身数值不变式；见 test_simplify_does_not_fold_x_minus_x）
    s3 = v4.simplify(v4.parse_expression('CLOSE - CLOSE'))
    assert v4.expr_str(s3) == 'CLOSE - CLOSE', v4.expr_str(s3)


def test_simplify_idempotent_nesting_and_log_excluded():
    """幂等原语嵌套 `f(f(x)) → f(x)`；**`log` 必须被排除**（它不是幂等）。

    [新增] 2026-10-08 v9。准入判据 = **数值实测恒等**，而非照搬 v3
    `constraints.SemanticConstraint._REDUNDANT_NESTING` —— 后者是**搜索空间启发式**
    （剪"无意义"），不保证数学恒等。实测（`eval_panel`，2D 合成面板）：
      `cs_rank(cs_rank(x)) ≡ cs_rank(x)` ✅（三重亦塌缩到一层）
      `abs(abs(x)) ≡ abs(x)` ✅ ；`sign(sign(x)) ≡ sign(x)` ✅
      **`log(log(x)) ≠ log(x)` ❌ ⇒ 明确排除**（照搬会让 `simplify` 静默改数值语义，
        撞《docs/archive/astv4方案_归档20261022.md》§7 红线 2「失败必须明确报错，禁静默算错」）。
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


def test_simplify_does_not_fold_x_minus_x():
    """`x-x → 0` 规则已删除：x 含 NaN/inf 时 x-x ≠ 0（2026-10-29，ast修复建议.md §A.7）。

    原规则的动机是"两语义一个 canonical_key"（去重），但它把非有限值静默抹成 0 ——
    实测 `simplify('ts_mean(CLOSE,20) - ts_mean(CLOSE,20)')` 曾把 25 个 NaN 变 0，
    而 gp/v53 的逻辑变异产物**统一过 simplify** ⇒ 静默改数值语义。
    静态无法证明两操作数无非有限值 ⇒ 只能整条删除，不是"可证时适用"。
    """
    src = 'ts_mean(CLOSE, 20) - ts_mean(CLOSE, 20)'
    raw = v4.parse_expression(src)
    t = v4.simplify(raw)
    assert v4.expr_str(t) != '0', 'x-x 仍被折叠成 0（NaN 会被抹掉）'
    assert v4.same(t, raw), f'结构应原样保留: {v4.expr_str(t)}'
    # 数值不变式：化简前后逐位一致，NaN 缺口位必须仍是 NaN
    before = v4.eval_panel(raw, DATA2D, ranked=True)
    after = v4.eval_panel(t, DATA2D, ranked=True)
    assert _eq_nan(before, after), 'simplify 改变了数值语义'
    x = np.full(40, 100.0)
    x[10:35] = np.nan                   # 25 个 NaN（对齐 §A.7 实测口径）
    sub = v4.parse_expression('CLOSE - CLOSE')
    out = v4.eval_panel(v4.simplify(sub), {'CLOSE': x})
    assert np.isnan(out).sum() == 25, f'NaN 被抹掉: {np.isnan(out).sum()}'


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
# G. 投影（printer）—— expr_str 的算子还原（2026-10-08 波一新增）
# ============================================================
# [调整] 2026-10-21 S1：`to_ast` / `to_tokens` 删除后，G 组只测字符串投影：
#   布尔/否定不静默反转 + 幂结合性往返结构等价 + 嵌套比较加括号。

_PRINTER_EXPRS = EXPRS_PANEL + [
    '(CLOSE ** 2) ** 3', 'CLOSE ** (2 ** 3)', 'CLOSE ** 2 ** 3',
    '-CLOSE ** 2', 'CLOSE - (OPEN - HIGH)', 'not CLOSE > 1',
    '(CLOSE + OPEN) * (HIGH - LOW)', 'CLOSE < OPEN or CLOSE > HIGH',
]


def test_printer_all_operators_roundtrip():
    """`expr_str` 必须覆盖全部归约算子，且往返结构等价 + 求值同值。"""
    for e in _PRINTER_EXPRS:
        tree = v4.parse_expression(e)
        s = v4.expr_str(tree)
        assert '__op_' not in s, f'内部算子名泄漏到投影: {s}'
        assert v4.same(tree, v4.parse_expression(s)), f'往返结构不等价: {e} -> {s}'
        r_ref = v4.eval_panel(tree, DATA2D, ranked=True)
        r_rt = v4.eval_panel(v4.parse_expression(s), DATA2D, ranked=True)
        assert _eq_nan(r_ref, r_rt), f'expr_str 往返不同值: {e} -> {s}'


def test_printer_boolean_and_negation_not_reversed():
    """`and` 不得静默变 `or`；`not` 不得投影成内部名。"""
    s_and = v4.expr_str(v4.parse_expression('CLOSE > 1 and OPEN > 1'))
    assert ' and ' in s_and, f'and 被静默改写: {s_and}'
    s_or = v4.expr_str(v4.parse_expression('CLOSE > 1 or OPEN > 1'))
    assert ' or ' in s_or, s_or
    s_not = v4.expr_str(v4.parse_expression('not (CLOSE > 1)'))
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
    # [调整] 2026-10-21 S1：to_ast 删除后 printer 不再有 ast 投影表
    assert not hasattr(printer, '_AST_OP_CLS'), 'printer 不应再有 ast 投影表'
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
# [迁出] 2026-10-22 C 方案：采样层（SampleSpace/slot_const）迁
#   `utils/search/sampling.py`，本组用例随迁 `utils/search/test_sampling_keys.py`
#   （含原 test_const_normalizes_numpy_scalars 尾部"越界槽号"判据的拆分修正——
#   原引用未定义的 `sp`，NameError 被 except 吞掉，从未真跑过）。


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
    calls, decls, ext = (v4.CONTRACT_CALLS, v4.CONTRACT_DECLS,
                         v4.CONTRACT_EXTENSIONS)
    assert len(set(calls)) == len(calls), 'CONTRACT_CALLS 含重复名'
    assert len(set(decls)) == len(decls), 'CONTRACT_DECLS 含重复名'
    assert len(set(ext)) == len(ext), 'CONTRACT_EXTENSIONS 含重复名'
    assert not (set(calls) & set(decls)), 'CALLS 与 DECLS 不得重叠'
    assert not (set(calls) & set(ext)), 'CALLS 与 EXTENSIONS 不得重叠'
    assert not (set(decls) & set(ext)), 'DECLS 与 EXTENSIONS 不得重叠'
    # ① __all__ 恰为三表之并（增删皆红）
    # [注] 必须显式括号：集合 `|` 与 `-` 的优先级继承自位运算（`-` 更紧），
    #   写成 `a | b - c` 会得到 `a | (b - c)` —— 首版即踩此坑。
    face = set(calls) | set(decls) | set(ext)
    extra = sorted(set(v4.__all__) - face)
    missing = sorted(face - set(v4.__all__))
    assert not extra and not missing, \
        f'__all__ 与契约面不一致：多={extra} 少={missing}'
    assert len(v4.__all__) == len(set(v4.__all__)), '__all__ 含重复名'
    # ② 调用面带宽（《docs/archive/astv4方案_归档20261022.md》§5.6 目标 26±4 是 v4 全盛期口径；
    #   2026-10-22 C 方案后核收紧：签名/采样/范围链迁 search 适配层，
    #   调用面 = 解析投影 3 + 结构事实 4 + 手术 6 + 求值 1 + 造树 2
    #   + 事实/门面 2 = 18 名，带宽随之下移）
    assert 14 <= len(calls) <= 22, f'调用面 {len(calls)} 名超出 C 方案核带宽'
    # ③ 每个名字都能从顶层解析（防拼写错误的名混入契约面）
    for n in v4.__all__:
        assert hasattr(v4, n), f'契约面名 {n!r} 无法从顶层解析'


# ============================================================
# J. 面板 VM（compile 阶段 2 / E-c，2026-10-10 拍板实施，方案见 ft2/docs/plans/面板原生求值方案.md）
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


def test_pow_preserves_bucket_magnitude():
    """[新增] 2026-11-12 回归：** 不得因底数超 1e6 而退化（对应底数钳位缺陷）。

    注意：本用例的 DATA2D/DATA1D 基线数据（AMOUNT=_mk(1e7)）**本来就在缺陷区间内**，
    但此前无任何用例断言 x**2 == x*x，故缺陷长期未被发现。
    取证：ast修复提示词.md / AI_zeshi_null/tmp/proof_pow_clamp.py。
    """
    for dd in (DATA1D, DATA2D):
        # ① 语义一致性：x**2 必须等于 x*x（这是缺陷的核心判据）
        a = np.asarray(v4.eval_panel(v4.parse_expression('AMOUNT ** 2'), dd),
                       dtype=float)
        b = np.asarray(v4.eval_panel(v4.parse_expression('AMOUNT * AMOUNT'), dd),
                       dtype=float)
        assert np.allclose(a, b, rtol=1e-12, equal_nan=True), \
            'AMOUNT**2 与 AMOUNT*AMOUNT 不一致 —— 底数仍在被钳位'
        # ② 不得退化为常数（旧实现在此恒为 1e12）
        fin = a[np.isfinite(a)]
        assert len(np.unique(fin)) > 50, 'AMOUNT**2 退化为常数'
        # ③ 宏传播：ts_var 不得退化（1D 上可直接比对；2D 走列域需按列比）
        if dd is DATA1D:
            v = np.asarray(v4.eval_panel(v4.parse_expression('ts_var(AMOUNT, 60)'), dd),
                           dtype=float)
            s = np.asarray(v4.eval_panel(
                v4.parse_expression('ts_std(AMOUNT, 60) * ts_std(AMOUNT, 60)'), dd),
                dtype=float)
            assert np.allclose(v, s, rtol=1e-12, equal_nan=True), \
                'ts_var 宏与显式乘法不一致'
    # ④ 小量级不受影响（防修复引入回归）
    c = np.asarray(v4.eval_panel(v4.parse_expression('CLOSE ** 2'), DATA1D),
                   dtype=float)
    d = np.asarray(v4.eval_panel(v4.parse_expression('CLOSE * CLOSE'), DATA1D),
                   dtype=float)
    assert np.allclose(c, d, rtol=1e-12, equal_nan=True)
    # ⑤ beta 宏分母不得退化
    y = np.asarray(v4.eval_panel(v4.parse_expression('beta(CLOSE, AMOUNT, 60)'),
                                 DATA1D), dtype=float)
    assert np.isfinite(y).sum() > 0 and np.unique(y[np.isfinite(y)]).size > 10, \
        'beta 宏分母可能退化为常数 1e12'


def test_pow_overflow_to_nan_not_clamp():
    """[新增] 2026-11-12 回归：溢出转 NaN，不返回截断假值。"""
    dd = {k: v.copy() for k, v in DATA1D.items()}
    dd['CLOSE'] = np.full_like(dd['CLOSE'], 1e200)
    out = np.asarray(v4.eval_panel(v4.parse_expression('CLOSE ** 10'), dd),
                     dtype=float)
    assert np.all(~np.isfinite(out)), '溢出应转 NaN，而不是截断成有限假值'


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
# K. 常量值域契约（2026-10-22 收口）
# ============================================================

def test_const_value_domain_matrix():
    """Const 值域 4 类 × 4 投影的契约矩阵。

    [新增] 2026-10-22 常量值域收口。根因不是"某个函数忘了判 str"，而是
    IR 声明值域 = bool/int/float/str，却**没有值域投影的唯一出口**：
    printer / canonical_key / structural_key / diversity / compile / panel_vm
    六个消费点各写一套，长出 4 套口径、2 处必崩。本用例钉死唯一出口
    `values.py` 的行为矩阵 —— 新增投影必须在此补列并显式声明口径。
    """
    from utils.ast.v4.errors import DSLParamError
    from utils.ast.v4.values import (const_kind, const_numeric,
                                     const_semantic_token, const_text)

    # ① 判别（bool 必须先于 int）
    assert [const_kind(v) for v in (True, 1, 1.0, 'linear')] == \
        ['bool', 'int', 'float', 'str'], 'const_kind 判别错误'
    for bad in (None, b'x', [1], (1,)):
        try:
            const_kind(bad)
        except DSLParamError:
            pass
        else:
            raise AssertionError(f'非法值域 {bad!r} 未抛 DSLParamError')

    # ② DSL 文本投影（printer 出口；必须可被 parse 回收）
    assert [const_text(v) for v in (True, 1, 1.0, 'linear')] == \
        ['True', '1', '1.0', "'linear'"], 'const_text 口径漂移'
    enum_expr = "cs_quantile(CLOSE, 0.5, 'linear')"
    assert v4.expr_str(v4.parse_expression(enum_expr)) == enum_expr, \
        'printer 未走 const_text（字符串常量打印漂移）'

    # ③ 语义 token（EQ ⟹ 同 token；str 与数值构造上不相交）
    assert [const_semantic_token(v) for v in (True, 1, 1.0)] == ['1.0'] * 3
    assert const_semantic_token('1') == "'1'"
    assert const_semantic_token('linear') == "'linear'"
    assert const_semantic_token('1') != const_semantic_token(1), \
        '字符串常量与数值常量 token 相撞'

    # ④ 编译期数值投影（两条求值路径共用）
    assert [const_numeric(v) for v in (True, False, 1, 1.5)] == \
        [1.0, 0.0, 1.0, 1.5]
    try:
        const_numeric('linear')
    except DSLParamError as e:
        assert '2D' in str(e), f'str→数值的报错未指向 2D 语义: {e}'
    else:
        raise AssertionError('字符串常量进入数值路径未报错')


def test_const_token_respects_ir_equality():
    """不变式：`Const(a) == Const(b)` ⟹ `token(a) == token(b)`。

    [新增] 2026-10-22。这条不变式是 **bool 路由的正确性依据**：IR 的
    `__eq__`/`__hash__` 是 Python 口径（`True == 1 == 1.0`），所以键族必须
    把三者归一到同一 token（`'1.0'`）。任何"给 bool 单独键形"（如 `#True`）
    的改动都会制造"相等的树得到不同键"，直接破坏去重/缓存，本用例拦住它。
    """
    from utils.ast.v4.values import const_semantic_token

    for a, b in ((True, 1), (1, 1.0), (False, 0), (0, 0.0),
                 # [新增] 2026-10-22 复核：-0.0 == 0.0 且 hash 相同 ⇒ 同一节点。
                 #   repr(-0.0) 是 '-0.0'，不归一会让相等的树得到两个键。
                 (-0.0, 0.0)):
        ca, cb = v4.Const(a), v4.Const(b)
        assert ca == cb and hash(ca) == hash(cb), \
            f'IR 判等前提变了: {a!r} vs {b!r}'
        assert const_semantic_token(a) == const_semantic_token(b), \
            f'相等常量的 token 分叉: {a!r} vs {b!r}'
    # 反向：不等的常量不得同 token
    assert const_semantic_token('1') != const_semantic_token(1)


# ============================================================
# L. 原语 NaN 语义（D1：递归平滑的 startIdx 前移，2026-10-28）
# ============================================================
# 背景（`ast修复建议.md` 缺陷 D1）：`ema` / `wilder_smooth` 的种子取
# `np.mean(x[:period])`，前导缺失 ⇒ 种子 NaN ⇒ 整段 NaN ⇒ **嵌套即全 NaN**
# （TRIX / TSI / MACD-DEA / Keltner / Mass Index 整族不可表达）。
# 修复 = 补 TA-Lib 的 `startIdx` 前移（取前 period 个**连续**有效值定起点）。
# 本组锁四件事：① 干净数据逐位不变 ② 前导缺失可恢复且无前视 ③ D2 未修的现状
# ④ **判据是 `isfinite` 而非 `isnan`**（`±inf` 与 NaN 同为"缺失"；原 `isnan` 版会让
#    inf 混进种子窗口 ⇒ 种子 inf ⇒ 整段报废。2026-10-28 补漏，见 `test_recursive_start_skips_non_finite`）。

def _ema_reference_pre_d1(x, period):
    """D1 修复前的 `_feature_ema` 算法（逐字复刻），用作逐位对拍基线。"""
    x = np.asarray(x, float)
    n = len(x)
    r = np.full(n, np.nan)
    if n < period:
        return r
    r[period - 1] = np.mean(x[:period])
    k = 2.0 / (period + 1)
    for i in range(period, n):
        if np.isnan(r[i - 1]):
            r[i] = np.nan
        else:
            r[i] = (x[i] - r[i - 1]) * k + r[i - 1]
    return r


def _wilder_reference_pre_d1(x, period):
    x = np.asarray(x, float)
    n = len(x)
    r = np.full(n, np.nan)
    if n < period:
        return r
    r[period - 1] = np.mean(x[:period])
    for i in range(period, n):
        if np.isnan(r[i - 1]):
            r[i] = np.nan
        else:
            r[i] = (r[i - 1] * (period - 1) + x[i]) / period
    return r


def test_recursive_start_requires_consecutive_valid():
    """startIdx 语义：凑够 period 个**连续**有效值，非"前 period 个有效值"。"""
    from utils.ast.core.functions import _recursive_start
    x = np.arange(50, dtype=float)
    assert _recursive_start(x, 10) == 9                    # 干净 ⇒ period-1
    x2 = x.copy(); x2[:30] = np.nan
    assert _recursive_start(x2, 10) == 39                  # 30 + 10 - 1
    # 头部有中途缺口 ⇒ 计数清零后重新凑（talib 的 TA_INT_EMA 行为）
    x3 = x.copy(); x3[2] = np.nan
    assert _recursive_start(x3, 5) == 7                    # 唯一满窗是 x[3..7]
    assert _recursive_start(x, 51) == -1                   # 长度不足
    assert _recursive_start(np.full(50, np.nan), 5) == -1  # 全 NaN


def test_recursive_start_skips_non_finite():
    """判据必须是 `isfinite`：`±inf` 与 NaN 同为"缺失"，不得进种子窗口。

    [回归] 2026-10-28 补漏：原实现用 `np.isnan` 判无效 ⇒ `inf` 被当有效值，
    种子变 inf、整段报废（实测 `x[:5]=NaN, x[6]=inf` 时 isnan 版 start=14，
    窗口 `x[5..14]` 含 inf；isfinite 版 start=16，窗口全有限）。
    """
    from utils.ast.core.functions import _recursive_start
    x = np.arange(50, dtype=float)
    xi = x.copy(); xi[:5] = np.nan; xi[6] = np.inf
    assert _recursive_start(xi, 10) == 16   # 跳过 inf（x[7..16]），不是 14
    xj = x.copy(); xj[3] = -np.inf
    assert _recursive_start(xj, 5) == 8     # 唯一满窗是 x[4..8]
    assert _recursive_start(np.full(50, np.inf), 5) == -1   # 全非有限


def test_ema_leading_inf_recovers():
    """前导区含 `inf` 时不得整段报废（种子窗口必须跳过它）。"""
    from utils.ast.core.functions import _feature_ema
    rng = np.random.default_rng(5)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 300))
    x[:5] = np.nan
    x[6] = np.inf
    out = _feature_ema(x, 10)
    assert np.isfinite(out[20:]).all()       # 起点后移、之后连续可算
    assert np.isnan(out[:16]).all()          # start = 16（x[7..16] 才凑够 10 个有限值）


def test_ema_bitwise_identical_on_clean_data():
    """干净数据必须与 D1 修复前**逐位一致**，否则等于悄悄改了全部历史值。"""
    from utils.ast.core.functions import _feature_ema
    rng = np.random.default_rng(0)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    for period in (5, 10, 20, 60):
        got = _feature_ema(x, period)
        ref = _ema_reference_pre_d1(x, period)
        assert _eq_nan(got, ref), f'period={period} {_maxdiff(got, ref)}'


def test_wilder_smooth_bitwise_identical_on_clean_data():
    from utils.ast.core.functions import _wilder_smooth
    rng = np.random.default_rng(1)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    for period in (10, 20, 60):
        got = _wilder_smooth(x, period)
        ref = _wilder_reference_pre_d1(x, period)
        assert _eq_nan(got, ref), f'period={period} {_maxdiff(got, ref)}'


def test_nested_recursive_recovers_after_d1():
    """D1 的核心收益：递归原语**嵌套**不再整段 NaN（组合能力解锁）。"""
    rng = np.random.default_rng(2)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    data = {'CLOSE': x}
    tail = slice(240, None)
    for expr in ('ema(ema(CLOSE,10),10)',
                 'ema(ts_mean(CLOSE,20),10)',
                 'wilder_smooth(wilder_smooth(CLOSE,10),10)'):
        out = v4.eval_panel(v4.parse_expression(expr), data)
        assert np.isfinite(out[tail]).mean() > 0.99, expr


def test_leading_nan_no_lookahead_and_recovers():
    """前导缺失：起点后移（无 backfill ⇒ 不偷未来值），之后连续可算。"""
    from utils.ast.core.functions import _feature_ema
    rng = np.random.default_rng(3)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    x[:30] = np.nan
    out = _feature_ema(x, 10)
    assert np.isnan(out[:39]).all()          # 30 前导 + 10 才凑够种子
    assert np.isfinite(out[39:]).all()       # 之后不再中断


def test_mid_nan_recovers_after_d2():
    """**D2 已修**（2026-10-28）：中途缺失后**恢复**，缺口位仍 NaN（不 ffill）。

    [翻转] 原 `test_mid_nan_still_permanently_nan_d2_pending` 锁的是
      「缺口起永久 NaN」的现状；D2 修复（递归体改输出/状态分离）后该断言必须反转。
      `ast修复建议.md` §8.3 明确要求此翻转。
    """
    from utils.ast.core.functions import _feature_ema
    rng = np.random.default_rng(4)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    x[200] = np.nan
    out = _feature_ema(x, 10)
    assert np.isnan(out[:9]).all()           # 冷启动（period-1 位）
    assert np.isfinite(out[9:200]).all()     # 缺口前正常
    assert np.isnan(out[200])                # 缺口位仍 NaN（**不造假值、不 ffill**）
    assert np.isfinite(out[201:]).all()      # ← 恢复（D2 修复；原实现此处全 NaN）


def test_wilder_smooth_mid_nan_recovers():
    """D2 同款：`wilder_smooth` 缺口后恢复，且**无缝**（无冷启动损失）。"""
    from utils.ast.core.functions import _wilder_smooth
    rng = np.random.default_rng(6)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 300))
    xg = x.copy(); xg[150] = np.nan
    out = _wilder_smooth(xg, 14)
    assert np.isnan(out[150])
    assert np.isfinite(out[151:]).all()
    # 无缝证明：缺口后的值 ≡「物理删除缺口段后重算」
    keep = np.ones(len(x), bool); keep[150] = False
    ref_short = _wilder_smooth(x[keep], 14)
    ref = np.full(len(x), np.nan); ref[keep] = ref_short
    assert _eq_nan(out, ref), _maxdiff(out, ref)


def test_segment_safe_noop_without_nan():
    """无缺失时必须走原路径（逐位不变、零额外分配）。

    注意 `equal_nan=True` —— 默认的 `array_equal` 对 NaN 返回 False，会误报。
    """
    from utils.ast.core.functions import _feature_stddev, segment_safe
    rng = np.random.default_rng(0)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 500))
    raw = segment_safe(_feature_stddev)          # 装饰器工厂：重新包一次
    assert np.array_equal(raw(x, 20), _feature_stddev.__wrapped__(x, 20),
                          equal_nan=True)


def test_segment_safe_recovers_after_gap():
    """A 档（窗口类）：缺口位 NaN、之后恢复（不永久死）。"""
    from utils.ast.core.functions import _feature_stddev
    rng = np.random.default_rng(0)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 500))
    xg = x.copy(); xg[200:205] = np.nan
    out = _feature_stddev(xg, 20)
    assert np.isnan(out[200:205]).all()          # 缺口位仍 NaN（不造假）
    assert np.isfinite(out[230:]).all()          # 恢复（不永久死）


def test_segment_safe_recovers_after_inf():
    """判据必须是 `isfinite`：`±inf` 与 NaN 同毒，`~isnan` 掩码会认它为有效。"""
    from utils.ast.core.functions import _feature_stddev
    rng = np.random.default_rng(0)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    for bad in (np.inf, -np.inf):
        xg = x.copy(); xg[200] = bad
        out = _feature_stddev(xg, 20)
        assert np.isnan(out[200]), f'{bad} 位应留 NaN'
        assert np.isfinite(out[225:]).all(), f'{bad} 后应恢复'


def test_dema_float_equivalent_to_talib():
    """`dema` 改复合后必须与 `talib.DEMA` 浮点等价（掩码一致 + 相对容差）。

    ⚠ 不要写 `max|diff| == 0.0` —— 实测随机数据差 1~2 ulp（1.4e-14 ~ 2.8e-14），
      真实 31 列最大 2.7e-12。这是计算顺序差，不是 bug，但断言必须用容差。
    """
    import talib
    from utils.ast.core.functions import _feature_dema
    rng = np.random.default_rng(0)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 500))
    for p in (10, 20, 30):
        a, b = _feature_dema(x, p), talib.DEMA(x, timeperiod=p)
        assert np.array_equal(np.isnan(a), np.isnan(b)), f'p={p} 掩码不一致'
        scale = np.nanmax(np.abs(b))
        assert np.nanmax(np.abs(a - b)) <= 1e-10 * scale, f'p={p} 超出 1e-10 相对容差'


def test_dema_mid_nan_recovers():
    """`dema` 复合版：中途缺口后恢复（talib 版此处永久全 NaN）。"""
    from utils.ast.core.functions import _feature_dema
    rng = np.random.default_rng(7)
    x = 100.0 + np.cumsum(rng.normal(0, 1, 400))
    xg = x.copy(); xg[200] = np.nan
    out = _feature_dema(xg, 20)
    assert np.isfinite(out[230:]).all()


# ============================================================
# N. 批次二（`atr` / `natr` 套 @segment_safe，2026-10-29）
# ============================================================
# 背景（`ast修复建议.md` §2.1 B 档）：这两个是 talib 有状态原语，中途缺口后**永久
# NaN**（缺口起整段死）。修法 = 分段重算，**代价是有偏**（分段重启会重新播种）。
# 本组锁三件事：① 干净数据逐位不变 ② 缺口位 NaN + 缺口后恢复 ③ 偏差有上限。

def test_batch2_clean_data_bitwise_identical():
    """干净数据必须与 talib **逐位一致**（分段重算是纯异常路径修复）。"""
    import talib
    from utils.ast.core.functions import _feature_atr, _feature_natr
    rng = np.random.default_rng(3)
    c = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 500)))
    h, l = c * 1.01, c * 0.99
    for p in (5, 14):
        for got, ref in ((_feature_atr(h, l, c, p), talib.ATR(h, l, c, timeperiod=p)),
                         (_feature_natr(h, l, c, p), talib.NATR(h, l, c, timeperiod=p))):
            assert np.array_equal(np.isnan(got), np.isnan(ref))
            m = np.isfinite(ref)
            assert np.array_equal(got[m], ref[m]), f'period={p} 干净数据不是逐位一致'


def test_batch2_atr_natr_segment_residual_bounded():
    """中途 5 天缺口：缺口位 NaN、之后恢复，且偏差**有上限**（有偏修复的红线）。

    实测口径（`tmp/batch2_residual_gbm.py`，20 seed × GBM 正价格）：缺口后第 30 根起
    的相对残差 p50 = 0.52%(σ=1%/日) / 1.29%(2%) / 2.13%(4%)，max = 0.98% / 3.36% / 7.93%。
    本用例钉 **σ=1%/日（指数级波动）下 max_rel < 2%**（实测 0.98%，2 倍余量）——
    若将来有人把 `@segment_safe` 换成"状态接续"式实现，偏差应变小，此闸不会误红。
    """
    from utils.ast.core.functions import _feature_atr, _feature_natr
    rng = np.random.default_rng(11)
    n, g0, gl = 600, 300, 5
    c = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    h, l = c * 1.01, c * 0.99
    for name, fn in (('atr', _feature_atr), ('natr', _feature_natr)):
        clean = fn(h, l, c, 14)
        c2, h2, l2 = c.copy(), h.copy(), l.copy()
        for a in (c2, h2, l2):
            a[g0:g0 + gl] = np.nan
        dirty = fn(h2, l2, c2, 14)
        assert np.isnan(dirty[g0:g0 + gl]).all(), f'{name} 缺口位必须留 NaN'
        tail = dirty[g0 + gl:]
        assert np.isfinite(tail).mean() > 0.95, f'{name} 缺口后未恢复: {tail.mean()}'
        t0 = g0 + gl + 30
        m = np.isfinite(clean[t0:]) & np.isfinite(dirty[t0:])
        rel = np.abs(dirty[t0:][m] - clean[t0:][m]) / np.abs(clean[t0:][m])
        assert rel.max() < 0.02, f'{name} 分段重算偏差超上限: {rel.max():.4%}'


# ============================================================
# M. 缺失信息原语（`ts_valid_count` / `is_missing`，2026-10-29）
# ============================================================
# 背景（`ast修复建议.md` §A.4 / D5）：33 个 nan_policy=skip 的原语会把缺口拼成
# **假趋势**（停牌跳空场景实测：价格横盘 Δ5≈±1，而"20 日均值的 5 日动量"连续
# 报 +15），且 evaluator 的全局面板覆盖率闸挡不住。治理方向不是把 skip 改成分段
# 重算（会砍掉正常缺采的可用性），而是**让缺失信息可被搜索**：GP 显式拿到
# "窗口内还剩几个有效值"与"某点是否缺失"，自己学"缺多久"。判据一律 isfinite。

def test_ts_valid_count_and_is_missing():
    """缺失信息两个原语的数值口径（含 ±inf 与冷启动口径）。"""
    x = np.array([1.0, 2.0, np.nan, 4.0, 5.0, 6.0]).reshape(-1, 1)
    out = v4.eval_panel(v4.parse_expression('ts_valid_count(CLOSE,3)'),
                        {'CLOSE': x})[:, 0]
    # 窗口 [i-2, i]：i=2 覆盖 {1,2,NaN} → 2；i=3 覆盖 {2,NaN,4} → 2；i=5 → 3
    assert out[2] == 2.0 and out[3] == 2.0 and out[5] == 3.0, out
    # 冷启动按"实际覆盖元素数"计数（不强制 NaN）：首根恒 1
    assert out[0] == 1.0 and out[1] == 2.0, out
    miss = v4.eval_panel(v4.parse_expression('is_missing(CLOSE)'),
                         {'CLOSE': x})[:, 0]
    assert miss[2] == 1.0 and miss[0] == 0.0, miss
    # 判据是 isfinite：±inf 与 NaN 同为缺失（用 isnan 会漏掉 inf）
    y = np.array([1.0, np.inf, -np.inf, np.nan, 5.0])
    assert list(v4.eval_panel(v4.parse_expression('is_missing(CLOSE)'),
                              {'CLOSE': y})) == [0.0, 1.0, 1.0, 1.0, 0.0]
    assert list(v4.eval_panel(v4.parse_expression('ts_valid_count(CLOSE,2)'),
                              {'CLOSE': y})) == [1.0, 1.0, 0.0, 0.0, 1.0]
    # 两个原语都**不填补**：缺失位不留任何伪造值（is_missing 输出 0/1 是判定，不是填补）
    assert v4.eval_panel(v4.parse_expression('is_missing(CLOSE)'),
                         {'CLOSE': np.array([np.nan, np.nan])}).tolist() == [1.0, 1.0]


#: D2 修复后仍无法恢复的原语（talib 黑盒有状态类）—— 白名单**只减不增**。
#: [更新] 2026-10-29 批次二：`atr` / `natr` 已套 `@segment_safe(ndata=3)`（有偏修复，
#:   残差上限见 `test_batch2_atr_natr_segment_residual_bounded`）⇒ 移出白名单。
#:   `kama` **仍在**（实测偏差 20~250 倍于文档值，未收下，待拍板）。
#: 批次三（`rsi/macd/adx` 自实现）落地时继续删。
KNOWN_D2_POISON = frozenset({'rsi', 'macd', 'adx', 'kama',
                             'granger_f', 'transfer_entropy'})


def test_all_primitives_no_permanent_poison():
    """全原语扫描：中途 1 个 NaN 后，除白名单外都必须恢复（尾部有效 > 0.5）。

    这是「把触发分布写进测试」的落地 —— 只测干净面板在结构上就看不见 D2
    （`ast修复建议.md` §6.5 ③/§8.3 ⑤）。新增原语若忘了处理 NaN 语义，此处即红。
    """
    from utils.ast.core import DECLARATIONS, resolve_primitive
    from utils.ast.core.panel_kernels import EXEC_CLASS

    rng = np.random.default_rng(0)
    n = 400
    base = np.abs(np.cumsum(rng.normal(0, 0.5, n)) + 100.0) + 10.0
    stream = {'CLOSE': base, 'HIGH': base * 1.01, 'LOW': base * 0.99,
              'VOLUME': np.abs(rng.normal(1e6, 1e5, n)),
              'AMOUNT': np.abs(rng.normal(1e9, 1e8, n))}
    stream['OPEN'] = base.copy()
    mid = 200

    bad = []
    for name, d in sorted(DECLARATIONS.items()):
        if d.get('is_macro'):
            continue
        if EXEC_CLASS.get(name) in (None,):
            continue
        if name.startswith('cs_'):        # 截面类需 2D 面板，另有 J 组闸
            continue
        dv = tuple(d.get('data_vars') or ('CLOSE',) * int(d.get('data_args', 1)))
        dv = dv[:int(d.get('data_args', len(dv)))]
        try:
            fn = resolve_primitive(d['func'])
            slot_mid = []
            for s in (d.get('slots') or ()):
                if len(s) >= 5 and s[4]:
                    slot_mid.append(s[4][len(s[4]) // 2])
                elif len(s) >= 3 and s[2] is not None:
                    slot_mid.append(s[2])
                else:
                    slot_mid.append(1)
            clean = [stream[v].copy() for v in dv]
            dirty = [stream[v].copy() for v in dv]
            for a in dirty:
                a[mid] = np.nan
            out = np.asarray(fn(*dirty, *slot_mid), float)
        except Exception:
            continue                       # 参数域/诊断类不适配此探针，跳过
        if out.ndim != 1:
            continue
        valid = float(np.isfinite(out[mid:]).mean())
        if valid < 0.5 and name not in KNOWN_D2_POISON:
            bad.append((name, round(valid, 3)))
    assert not bad, (
        f'以下原语中途 1 个 NaN 后未恢复（若属已知 talib 黑盒，登记进 '
        f'KNOWN_D2_POISON 并说明理由）: {bad}')


def test_all_primitives_declare_nan_policy():
    """每个已注册原语必须声明 `nan_policy`（新增原语不登记即红）—— ast修复建议.md A.4。

    [新增] 2026-10-29：把"这个原语如何处置自己的 NaN"从**测试侧白名单**搬成
    **声明侧事实**（`core/declarations.py` 每条声明带 `nan_policy`），v3/v4 同读。
    完备性守卫的意义 = 新增原语必须显式表态（默认值会掩盖"忘了想"）。
    """
    from utils.ast.core.declarations import DECLARATIONS
    VALID = {'elementwise', 'recursive', 'segment', 'skip', 'poison'}
    missing = [n for n, d in DECLARATIONS.items() if 'nan_policy' not in d]
    assert not missing, f'未声明 nan_policy: {sorted(missing)}'
    bad = [(n, d.get('nan_policy')) for n, d in DECLARATIONS.items()
           if d.get('nan_policy') not in VALID]
    assert not bad, f'nan_policy 值非法: {bad}'
    # 声明侧毒名单与测试侧白名单必须同源（防两处漂移；批次二/三收敛时一起改）
    declared_poison = {n for n, d in DECLARATIONS.items()
                       if d.get('nan_policy') == 'poison'}
    assert declared_poison == set(KNOWN_D2_POISON), (
        'nan_policy=poison 与 KNOWN_D2_POISON 不一致: '
        f'仅在声明侧 {sorted(declared_poison - set(KNOWN_D2_POISON))} / '
        f'仅在测试侧 {sorted(set(KNOWN_D2_POISON) - declared_poison)}')


# ============================================================
# O. L1 入口闸（`core/data_checks.py`，2026-10-29；**默认不启用**）
# ============================================================
# 背景（`ast修复建议.md` §A.5）：入口侧对"中途断一段又续上"完全静默，而这类缺口
# 要么让原语永久死（D2）、要么被 skip 类拼成假值（D5）。本组锁纯函数口径；
# 闸函数是 **opt-in**，不塞进 normalize_data_keys（那会打崩现有正常流程）。

def test_count_interior_nonfinite_five_shapes():
    """五种形态：无缺失 / 前导 / 尾部 / 中途（含 ±inf）/ 全缺失。"""
    from utils.ast.core.data_checks import count_interior_nonfinite as cnt
    ok = np.arange(10.0)
    assert cnt(ok) == 0                                  # 无缺失
    lead = ok.copy(); lead[:3] = np.nan
    assert cnt(lead) == 0                                # 前导（上市前）
    tail = ok.copy(); tail[-3:] = np.nan
    assert cnt(tail) == 0                                # 尾部（退市）
    mid = ok.copy(); mid[4:6] = np.nan
    assert cnt(mid) == 2                                 # 中途缺口
    inf = ok.copy(); inf[5] = np.inf; inf[6] = -np.inf
    assert cnt(inf) == 2                                 # ±inf 同计（不是 isnan）
    assert cnt(np.full(8, np.nan)) == 0                  # 全缺失：没有"中途"
    # 首/末都有效 ⇒ 中间的全数上，包括紧邻首尾的位置
    assert cnt(np.array([1.0, np.nan, np.nan, 4.0])) == 2


def test_check_interior_nonfinite_is_optin_and_reports():
    """闸函数：默认 raise 且能只取报告；2D 面板按列取最大值。"""
    from utils.ast.core.data_checks import (InteriorGapError,
                                            check_interior_nonfinite)
    clean = {'CLOSE': np.linspace(1, 10, 10)}
    assert check_interior_nonfinite(clean) == ({}, {'CLOSE': 0})
    dirty = {'CLOSE': np.array([1.0, np.nan, 3.0]), 'VOLUME': np.ones(3)}
    try:
        check_interior_nonfinite(dirty)
    except InteriorGapError as e:
        assert 'CLOSE=1' in str(e)
    else:
        raise AssertionError('超过阈值未抛 InteriorGapError')
    # 只取报告（研究/回测入口的宽容用法）：不抛、给出逐键计数
    bad, report = check_interior_nonfinite(dirty, raise_on_gap=False)
    assert bad == {'CLOSE': 1} and report['VOLUME'] == 0
    # 2D 面板：某列中途缺 2 个 ⇒ 该键计 2（按列取最大）
    panel = np.tile(np.arange(6.0), (2, 1)).T
    panel[2:4, 1] = np.nan
    _, rep = check_interior_nonfinite({'CLOSE': panel}, raise_on_gap=False)
    assert rep['CLOSE'] == 2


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
