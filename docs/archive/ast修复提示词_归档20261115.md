# AST 修复提示词 —— `**` 底数钳位导致大量级变量幂运算静默退化

> **文档性质**：缺陷报告 + 修复规格（供 codebuddy 执行）
> **提交日期**：2026-11-12
> **缺陷等级**：**高**（静默算错，非报错；命中本仓库 `AGENTS.md`「禁用静默算错」红线）
> **影响引擎**：`utils/ast/v3`（维护版）**与 `utils/ast/v4`（主力版）双双命中**
> **取证脚本**：`D:\01-Doc\Quant\AI_zeshi_null\tmp\proof_pow_clamp.py`
>
> ## ✅ END —— 全部完成（2026-11-12，提交 `433bd6d`）
>
> **逐项验收（2026-11-12 复核）**：
>
> | 本文档要求 | 落地情况 |
> |---|---|
> | §4.2 新增版本中立 `safe_pow` | ✅ `utils/ast/core/numeric.py`（69 行，零引擎依赖，v3/v4 共用） |
> | §4.3 ① `v3/compiler.py:88` | ✅ `ast.Pow: safe_pow`（现 `L92`） |
> | §4.3 ② `v4/compile.py:77` | ✅ `'__op_pow': safe_pow`（现 `L81`） |
> | §4.3 ③ `v4/panel_vm.py:475` `pow` 分支 | ✅ 去底数 clip；新增 `_pow_mask_overflow` 原地溢出掩码（`L361`） |
> | §4.3 ④ `v4/panel_vm.py:483` `pow_const` 分支 | ✅ 同上，指数保持 size-1 形态不动 |
> | §5 `test_pow_preserves_bucket_magnitude` | ✅ v4 `L902` / v3 `L166` 双处入库 |
> | §5 `test_pow_overflow_to_nan_not_clamp` | ✅ v4 `L942` / v3 `L203` 双处入库 |
> | §5 头注释更新（`v4/compile.py:16`、`v3/compiler.py:36`） | ✅ 已同步新口径 |
>
> **实测**：v4 回归 **58 passed**（2026-11-12 复核）；v3 / `search/test_sampling_keys` 全绿；
> gp/v53 48、mcts/v3 46、factor/v61 18 全过；真实数据 `AMOUNT**2` uniq=1682 且与 `AMOUNT*AMOUNT` 逐位一致。
>
> **遗留（非本文档待办，属影响面告知）**：凡经 `ts_var` / `beta` / `**` 的历史结果需重估 —— 见 §6 ②。

---

## 0. 一句话

`**` 运算符把**底数**硬截断到 `±1e6`。当变量量纲 > 1e6（如 `AMOUNT` ≈ 1e12、`VOLUME` ≈ 1e10）时，
幂运算结果**静默退化为常数**，整条表达式失真，且**不报任何错误**。

---

## 1. 现象（实测）

数据：`399317.SZ`，2019-07-01 ~ 2026-06-08，日线，n=1682。

| 表达式 | v4（主力） | v3（维护） |
|---|---|---|
| `AMOUNT` | uniq=1682　min=2.97e11　max=3.95e12 | 同 v4 |
| **`AMOUNT ** 2`** | **uniq=1　恒 1e12** ❌ | **uniq=1　恒 1e12** ❌ |
| `AMOUNT * AMOUNT` | uniq=1682　min=8.84e22　max=1.56e25 ✅ | 同 v4 |
| `ts_std(AMOUNT, 60)` | uniq=1623　min=6.65e10　max=8.42e11 | 同 v4 |
| **`ts_std(AMOUNT, 60) ** 2`** | **uniq=1　恒 1e12** ❌ | **uniq=1　恒 1e12** ❌ |
| `ts_std(AMOUNT, 60) * ts_std(AMOUNT, 60)` | uniq=1623　min=4.43e21　max=7.08e23 ✅ | 同 v4 |
| **`ts_var(AMOUNT, 60)`** | **uniq=1　恒 1e12** ❌ | **uniq=1　恒 1e12** ❌ |
| `ts_var(AMOUNT / 1e8, 60)` | uniq=1623 ✅ | 同 v4 |
| `ts_var(log(AMOUNT), 60)` | uniq=1623 ✅ | 同 v4 |

**关键**：`x ** 2` 与 `x * x` 数学等价，但求值结果一个退化为常数、一个正确。
这是语义不一致，不是精度问题。

---

## 2. 根因

```python
np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))
```

底数 `a` 被 `np.clip` 截断到 `±1e6`。代入实测值：

```
ts_std(AMOUNT, 60) 真实值 ≈ 1.097e11
  → np.clip(1.097e11, -1e6, 1e6) = 1e6        （量纲被破坏）
  → np.power(1e6, 2)             = 1e12        （恒定常数）
```

而 `VOLUME`（≈1e10）、`ts_std(AMOUNT,60)`（≈1e11）等**任何绝对值超 1e6 的中间量**都会命中。

### 三处缺陷点（必须同改）

| # | 文件 | 行 | 内容 |
|---|---|---|---|
| 1 | `utils/ast/v3/compiler.py` | **88** | `ast.Pow: lambda a, b: np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))` |
| 2 | `utils/ast/v4/compile.py` | **77-78** | `'__op_pow': lambda a, b: np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))` |
| 3 | `utils/ast/v4/panel_vm.py` | **475-476** | `op == 'pow'` 分支：`np.power(np.clip(xa, -1e6, 1e6), np.clip(bufs[b][:B], -10, 10), out=ob)` |
| 4 | `utils/ast/v4/panel_vm.py` | **483-484** | `op == 'pow_const'` 分支：`np.power(np.clip(xa, -1e6, 1e6), np.clip(np.array([p1]), -10, 10), out=ob)` |

> ⚠️ **只修 v3 等于没修** —— v4 是主力版（2026-10-08 起），且有 **colwise + 面板 VM 两条执行路径**，
> 两条都改不到位会出现"同一表达式走不同 executor 结果不同"的新缺陷。

### 传播到宏

| 宏 | 定义位置 | 展开式 | 是否命中 |
|---|---|---|---|
| `ts_var` | `utils/ast/core/declarations.py` `TS_VAR_MACRO` | `ts_std(x, d) ** 2` | **命中** |
| `beta` | `utils/ast/core/declarations.py` `BETA_MACRO`（L361） | `ts_cov(y, x, d) / (ts_std(x, d) ** 2)` | **命中**（分母退化为常数 1e12 → beta 全为 0） |

---

## 3. 影响面

### 3.1 触发条件

**任何绝对值中位数 > 1e6 的变量或中间量，一旦参与 `**`（含 `ts_var` / `beta` 宏）即触发。**

| 输入 | 中位绝对值 | 是否触发 |
|---|---|---|
| `CLOSE` | ~4e3 | 安全 |
| `ts_std(CLOSE, 10)` | ~1e2 | 安全 |
| `VOLUME` | ~1e10 | **触发** |
| `AMOUNT` | ~1e12 | **触发** |
| `ts_std(AMOUNT, 60)` | ~1e11 | **触发** |

即：**量纲用「元」「股」而非归一化值的原始字段，做幂运算必崩**。

### 3.2 ⚠️ 现有回归测试自身就在缺陷区间内、却全绿

`utils/ast/v4/regression_test.py:77` 的造数：

```python
_rng = np.random.RandomState(7)
def _mk(base):
    x = base + np.cumsum(_rng.randn(_T, _N), axis=0)
    ...
DATA2D = {
    'OPEN': _mk(10), 'HIGH': _mk(11), 'LOW': _mk(9), 'CLOSE': _mk(10),
    'VOLUME': _mk(1e6), 'AMOUNT': _mk(1e7),      # ← 已 > 1e6，在缺陷区间内
}
```

实测（用同一 rng 种子 7 复刻该 fixture）：

| 表达式 | v4 | v3 |
|---|---|---|
| `AMOUNT` | uniq=1052　min=1e7 | 同 |
| **`AMOUNT ** 2`** | **uniq=1　恒 1e12** ❌ | **uniq=1　恒 1e12** ❌ |
| `AMOUNT * AMOUNT` | uniq=1052　min=1e14 ✅ | 同 |

**这说明两件事**：
1. 测试基线数据**本来就能暴露该缺陷**，但**没有任何用例断言 `x**2 == x*x`**，
   所以缺陷一直没被发现 —— 修复时必须补这条断言（§5）。
2. 既有 `pow` 相关回归（`test_printer_pow_associativity_roundtrip`、
   `test_vm_pow_specialization_bit_exact`）只验证**打印/位一致性**，不验证**数值语义**，
   因此不能作为正确性依据。

### 3.2 已确认的实际损失

- **AI_tez / exp12 TotalReturn 冠军** `ts_std(ts_var(AMOUNT,60),10) * linearreg(ts_rank(AMOUNT,10),10)`
  在该数据上**信号恒为 0**（持仓率 0.0%），策略从未真正生效。
  改用等价改写 `ts_std(ts_std(AMOUNT,60)*ts_std(AMOUNT,60),10)` 后 SR=1.1989（0 费，ft2.core full）。
  取证：`AI_zeshi_null/exp4/01-a-ft2core复跑三冠军.py`【3】
- 任何历史实验里凡经过 `ts_var` / `beta` 的表达式的 SR **都需重估**。

### 3.3 建议先行扫描的调用点

```bash
# 全库 grep（在 ft2 根目录执行）
grep -rn "ts_var\|beta(\|\*\*" --include=*.py ../AI_tez ../AI_zeshi ../AI_yinzi ../ai_fengge 2>/dev/null
```

---

## 4. 修复规格

### 4.1 设计原则

现有写法意图显然是**防溢出/防极端指数导致数值爆炸**，这个意图合理，但**方向错了**：

> **该钳的是「结果」，不是「底数」。**
> 底数携带量纲语义，钳它就是破坏语义。

### 4.2 推荐实现

统一到一个**版本中立**的辅助函数（放 `utils/ast/core/`，v3/v4 共用，避免两处漂移）：

```python
# utils/ast/core/numeric.py（新增）
import numpy as np

#: 幂运算结果软上限。1e12 对金融数据过小（A股日成交额即 1e12 量级），
#: 取 float64 可表示范围的保守子集，既防溢出又保证"真值可表达即不截断"。
_POW_RESULT_CAP = 1e300


def safe_pow(a, b, exponent_cap: float = 10.0):
    """幂运算：底数**保持量纲**，只对指数与最终结果做保护。

    与旧实现的区别（这是本次修复的核心）：
      · 旧：np.power(np.clip(a, -1e6, 1e6), np.clip(b, -10, 10))
            └─ 底数被截断 ⇒ |a| > 1e6 时结果退化为常数（缺陷）
      · 新：np.power(a, np.clip(b, -10, 10)) 后再对结果做溢出守卫
            └─ 底数语义不变 ⇒  x**2 == x*x  恒成立

    溢出处理口径（对齐 data_checks.py 既有约定：缺失 = 非有限值）：
      ±inf 由 np.errstate 抑制告警后，超出 _POW_RESULT_CAP 或非有限的值 → NaN，
      不做"截断成有限假值"——假值会静默污染下游统计。
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.clip(np.asarray(b, dtype=np.float64), -exponent_cap, exponent_cap)
    with np.errstate(over='ignore', invalid='ignore'):
        out = np.power(a, b)
    bad = ~np.isfinite(out) | (np.abs(out) > _POW_RESULT_CAP)
    if np.any(bad):
        out = np.where(bad, np.nan, out)
    return out
```

### 4.3 三/四处调用点的替换

```python
# ── v3/compiler.py:88 ──
# [修复] 2026-11-12 底数不再 clip ±1e6（原写法使 |a|>1e6 时结果退化为常数），
#   改走 shared safe_pow：底数保量纲、指数仍钳 ±10、结果溢出转 NaN。
ast.Pow: safe_pow,

# ── v4/compile.py:77 ──
'__op_pow': safe_pow,

# ── v4/panel_vm.py:475（op == 'pow'）──
#   ⚠️ 面板 VM 是原地写 out= 的热路径，不能用 safe_pow 的 where 副本写法。
#   需保持 out= 语义，等价实现：
np.power(xa, np.clip(bufs[b][:B], -10, 10), out=ob)
bad = ~np.isfinite(ob) | (np.abs(ob) > _POW_RESULT_CAP)
np.putmask(ob, bad, np.nan)          # 或 ob[bad] = np.nan（B 通常较小，二者皆可）

# ── v4/panel_vm.py:483（op == 'pow_const'）──
#   [重要] 指数必须保持 size-1 数组形态（见原注释 2026-10-10 pow 特化），
#   **只去掉底数 clip**，其余一字不动：
np.power(xa, np.clip(np.array([p1]), -10, 10), out=ob)
bad = ~np.isfinite(ob) | (np.abs(ob) > _POW_RESULT_CAP)
np.putmask(ob, bad, np.nan)
```

> **`pow_const` 分支改动的风险提示**：该分支的存在意义是「与 colwise 逐位一致」
> （回归 `test_vm_pow_specialization_bit_exact` 用 `tobytes()` 锁定）。
> 改后必须重跑该用例，确认 VM 与 colwise **仍位级一致**。

### 4.4 参数口径决断（需你拍板）

| 项 | 建议值 | 理由 |
|---|---|---|
| 指数钳位 | **保留 ±10** | 无量纲问题，防爆合理 |
| 底数钳位 | **彻底移除** | 携带量纲，移除是本修复核心 |
| 结果上限 | `1e300` 或直接"仅 inf→NaN" | 1e12 远小于金融数据真实量纲 |
| 超限处置 | **转 NaN**，不截断 | 对齐 `data_checks.py`：缺失 = 非有限值；假值会污染下游 |

---

## 5. 回归用例（必须新增）

放在 `utils/ast/v4/regression_test.py`（并同步 v3 的 `regression_test.py`）：

```python
def test_pow_preserves_bucket_magnitude():
    """[新增] 2026-11-12 回归：** 不得因底数超 1e6 而退化（对应钳位缺陷）

    注意：本用例的 DATA2D/DATA1D 基线数据（AMOUNT=_mk(1e7)）**本来就在缺陷区间内**，
    但此前无任何用例断言 x**2 == x*x，故缺陷长期未被发现。
    """
    from utils.ast.v4 import parse_expression, eval_panel
    for dd in (DATA1D, DATA2D):
        # ① 语义一致性：x**2 必须等于 x*x（这是缺陷的核心判据）
        a = np.asarray(eval_panel(parse_expression('AMOUNT ** 2'), dd), dtype=float)
        b = np.asarray(eval_panel(parse_expression('AMOUNT * AMOUNT'), dd), dtype=float)
        assert np.allclose(a, b, rtol=1e-12, equal_nan=True), \
            f'AMOUNT**2 与 AMOUNT*AMOUNT 不一致 —— 底数仍在被钳位'
        # ② 不得退化为常数（旧实现在此恒为 1e12）
        fin = a[np.isfinite(a)]
        assert len(np.unique(fin)) > 50, 'AMOUNT**2 退化为常数'
        # ③ 宏传播：ts_var 不得退化（1D 上可直接比对；2D 走列域需按列比）
        if dd is DATA1D:
            v = np.asarray(eval_panel(parse_expression('ts_var(AMOUNT, 60)'), dd), dtype=float)
            s = np.asarray(eval_panel(
                parse_expression('ts_std(AMOUNT, 60) * ts_std(AMOUNT, 60)'), dd), dtype=float)
            assert np.allclose(v, s, rtol=1e-12, equal_nan=True), 'ts_var 宏与显式乘法不一致'
    # ④ 小量级不受影响（防修复引入回归）
    c = np.asarray(eval_panel(parse_expression('CLOSE ** 2'), DATA1D), dtype=float)
    d = np.asarray(eval_panel(parse_expression('CLOSE * CLOSE'), DATA1D), dtype=float)
    assert np.allclose(c, d, rtol=1e-12, equal_nan=True)
    # ⑤ beta 宏分母不得退化
    y = np.asarray(eval_panel(parse_expression('beta(CLOSE, AMOUNT, 60)'), DATA1D), dtype=float)
    assert np.isfinite(y).sum() > 0 and np.unique(y[np.isfinite(y)]).size > 10, \
        'beta 宏分母可能退化为常数 1e12'


def test_pow_overflow_to_nan_not_clamp():
    """[新增] 2026-11-12 回归：溢出转 NaN，不返回截断假值"""
    dd = {k: v.copy() for k, v in DATA1D.items()}
    dd['CLOSE'] = np.full_like(dd['CLOSE'], 1e200)
    out = np.asarray(eval_panel(parse_expression('CLOSE ** 10'), dd), dtype=float)
    assert np.all(~np.isfinite(out)), '溢出应转 NaN，而不是截断成有限假值'
```

**同时必须更新**：
- `v4/compile.py` 头注释 L16：`pow → clip(a,±1e6) ** clip(b,±10)` → 改成新口径
- `v3/compiler.py` 头注释 L36：同上
- 现有 `test_printer_pow_associativity_roundtrip` / `test_vm_pow_specialization_bit_exact` 的期望值（若受数值影响）

---

## 6. 兼容性闸门（按仓库 `AGENTS.md` 要求逐条自查）

> 原文要求：核心模块改动**先过兼容性闸门**，破兼容前必查 4 项。

| # | 自查项 | 结论 / 待办 |
|---|---|---|
| ① | grep 全库调用点，分清业务代码 / 冻结层 / skills / 用户脚本 | **待执行**（见 §3.3 命令） |
| ② | 是否影响**回测结果可比性**（会让历史 SR 与既有结论作废吗） | **会**。凡经 `ts_var` / `beta` / `**` 的历史结果均需重估。已确认受影响：AI_tez exp12 TotalRet 冠军 |
| ③ | 失败形态是**明确报错**还是**静默算错** | 现状 = **静默算错**（正是本次要消除的） |
| ④ | 回退成本 | 低（三/四处单行替换 + 一个新增文件）；可保留旧函数名做开关便于 A/B |

**必须显式列出需用户自查的外部调用**（`AGENTS.md` 要求）：
- `AI_tez/exp12/02-b-收益导向TotalReturn搜索.py` 及该冠军相关验证脚本
- 任何使用 `beta(...)` 宏的表达式（`AI_tez`、`AI_zeshi` 历史搜索空间可能采样到）
- `utils/gp/v53`、`utils/mcts/v3`、`factor/v61` 的搜索空间若允许 `__op_pow`，重跑 GP 结果可能变化

---

## 7. 验证步骤（修完后执行）

```bash
cd D:\01-Doc\Quant\ft2

# 1. AST 三引擎回归全绿
python -m pytest utils/ast/v4/regression_test.py -q
python -m pytest utils/ast/v3/regression_test.py -q
python -m pytest utils/search/test_sampling_keys.py -q

# 2. 消费端回归（v53 / mcts v3 / factor v61）
python -m pytest utils/gp/v53 -q
python -m pytest utils/mcts/v3 -q
python -m pytest factor/v61 -q

# 3. 缺陷取证脚本（修复后应全部 uniq>1，且 x**2 == x*x）
python D:\01-Doc\Quant\AI_zeshi_null\tmp\proof_pow_clamp.py

# 4. 端到端复核：AI_tez TotalReturn 冠军应可直接跑原式（不再需要等价改写）
python D:\01-Doc\Quant\AI_zeshi_null\exp4\01-a-ft2core复跑三冠军.py
```

**验收判据**：

| 判据 | 期望 |
|---|---|
| `AMOUNT ** 2`（真实数据） | uniq ≈ 1682（不再恒 1e12） |
| `AMOUNT ** 2`（回归 fixture） | uniq > 50（当前为 1） |
| `AMOUNT ** 2` vs `AMOUNT * AMOUNT` | `np.allclose` 通过 |
| `ts_var(AMOUNT,60)` vs `ts_std*ts_std` | `np.allclose` 通过 |
| `ts_var(log(AMOUNT),60)` | 与修复前**一致**（原本就正常，不得回归） |
| `beta` 宏 | 分母不再恒 1e12 |
| 全部回归测试 | 全绿 |
| v4 colwise 与面板 VM | `CLOSE ** 2` 等仍 `tobytes()` 位级一致 |

---

## 7.1 附：修复前后对照速查

| 表达式（真实数据 399317.SZ） | 修复前 | 修复后（期望） |
|---|---|---|
| `AMOUNT ** 2` | 恒 **1e12**（uniq=1） | 8.84e22 ~ 1.56e25（uniq=1682） |
| `ts_var(AMOUNT, 60)` | 恒 **1e12**（uniq=1） | 4.43e21 ~ 7.08e23（uniq=1623） |
| `AMOUNT * AMOUNT` | 正常（对照基准） | **不变** |
| `CLOSE ** 2` | 正常 | **不变**（防回归） |
| `ts_var(log(AMOUNT), 60)` | 正常 | **不变**（防回归） |

---

## 8. 一句话提醒

这条钳位是随 `ast.v3` 建库一起进来的（提交 `a8c1925`，2026-10-04），**没有留下理由注释**。
如果它的原意是「GP 搜索时防止 `**` 数值爆炸」，
那么正确位置是**搜索侧的适应度过滤**（`utils/gp/c*` 或 `factor/v61` 的 fitness），
**而不是求值语义层** —— 求值层一旦不可信，上层所有结论都失去地基。
