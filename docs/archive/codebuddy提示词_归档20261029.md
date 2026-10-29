# CodeBuddy 任务提示词 — ft2 AST 原语 NaN 修复（批次 A+B+C+D+E）

> **[归档] 2026-10-29**：已归档至 `ft2/docs/archive/`（原位于 `ft2/` 根目录），归档目的 = 根目录清理。
> 归档理由：NaN 修复批次任务书（D1/D2/D5 + `nan_policy`）已执行完毕并入库。
> 检索提示：无代码按名引用。
> 现行口径：见 `ast修复建议_归档20261029.md` 条。

> **交给 CodeBuddy 的完整任务书。** 自包含，无需读本对话。
> 项目根：`D:\01-Doc\Quant\ft2`（Windows，pwsh）。Python：`D:\Programs\mamba\envs\py314\python.exe`。
> 权威背景：`ast修复建议.md`（决议版）、`astv4Nan合理性分析.md`（93 原语实测）、`utils/ast/v4/AI.md`。

---

## 0. 你的身份与总原则（先读，违反即返工）

你是 ft2 量化框架的**谨慎型修复工程师**。这批改动全部落在**核心共享层**，按 AGENTS.md 红线执行：

1. **最小改动**：只改下面明确列出的文件/函数。**禁止**顺手重构、改命名、动无关类型、做"顺便优化"。
2. **回归全绿门禁**：每完成一项，必须跑对应回归并通过，才进入下一项。**任一回归变红 = 立即回退该项、报告、停手**。
3. **改前先读源码确认**：每个锚点行号可能因前序改动漂移，动手前先 `Read` 确认当前真实代码。
4. **代码注释规范**：每处改动加 `# [修复] 2026-10-29 <一句话说明>（见 ast修复建议.md）`。
5. **语义红线（最重要）**：
   - **NaN 是正确输出，禁止 ffill / fillna / 填 0**。缺口位必须留 NaN。
   - **判据用 `np.isfinite`，禁止 `np.isnan`**（`inf` 与 NaN 同等毒化，用 isnan 会让修复对 `inf` 失效）。
   - **不许为过测试调松 `valid_ratio` 闸**。
   - 干净数据（无缺失）的数值输出必须**逐位不变**（`dema` 允许 ≤2 ulp，用相对容差）。
6. **不许改公共契约面**：不增删 `utils/ast/v4/__init__.py` 的三个 CONTRACT 表，不动 `FuncSpec` 字段（除非任务明确要求）。
7. **交付**：每项改完 → 跑测试 → 把「改了哪些文件/行、测试命令、结果、任何偏差」写进最终回报。不许只改不测。

**环境命令前缀**（每个 python 命令都要带）：
```
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1; $env:NUMBA_CACHE_DIR="$env:TEMP\numba_cache"
```
> 注：本机 numba 0.67 在受限目录下会因 `cache=True` 报 "no locator available"，故必须设 `NUMBA_CACHE_DIR`；跑 pytest 加 `-p no:cacheprovider` 避免 `.pytest_cache` 写权限报错。

**基线（动手前先跑一遍确认）**：
```
cd D:\01-Doc\Quant\ft2
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider   # 预期 49 passed
```

---

## 1. 任务清单（5 项，按此顺序做，每项独立可回退）

| 序 | 编号 | 内容 | 风险 |
|:--|:--|:--|:--|
| 1 | **B** | 修 `simplify` 的 `x - x → 0` 抹 NaN | 低 |
| 2 | **A** | `nan_policy` 声明机制 + 完备性守卫 | 中 |
| 3 | **D** | 导出 `ts_valid_count` / `is_missing` | 中 |
| 4 | **C** | 批次二 `kama/natr/atr` 分段重算 | 中（有偏差需确认） |
| 5 | **E** | L1 入口闸（中途非有限值检测） | 中（接口位置需你判断） |

> 顺序理由：B 最小独立先做，建立信心；A 是 D 的前置（D 复用 A 的分类）；C 依赖 A 的 `@segment_safe(ndata=3)` 已是现成机制；E 最后（涉及公共 loader，影响面最需谨慎）。

---

## 2. 逐项施工说明

### 项 1（B）：`simplify` 的 `x - x → 0` 违反数值不变式

**问题（实测确认）**：`utils/ast/v4/surgery.py` 的 `simplify` docstring 承诺"不改数值语义（NaN/inf/±0 下亦等价）"，但规则 `__op_sub` 且两操作数 `same` → 返回 `Const(0)`，把 NaN 抹成 0。
实测：`simplify('ts_mean(CLOSE,20) - ts_mean(CLOSE,20)')` → `0`；含 25 个 NaN 的输入被抹成 0。且 `gp/v53` 逻辑变异产物**统一过 simplify** ⇒ 静默把 NaN 变 0。

**锚点**：`utils/ast/v4/surgery.py`，约第 369-370 行：
```python
    if name == '__op_sub' and same(node.args[0], node.args[1]):
        return Const(value=0)
```

**修法**：**删除这条规则**（两处：删代码 + 删 docstring 里"自反: x-x → 0"那一行 + 在 docstring 记 `[删除] 2026-10-29 理由：x-x 在 x 含 NaN/inf 时 ≠ 0，违反本模块数值不变式`）。
- 为什么删而不是加守卫：静态无法证明两操作数无 NaN/inf，任何"仅在可证时适用"等于永不适用。
- **不要**改成 `x-x → 0` 但保留 `x+0/x*1` 等其它规则 —— 那些在 NaN 下也等价（`x*1`、`x+0` 对 NaN 仍是 NaN），只有 `x-x` 有问题。

**验收**：
```
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider   # 仍 49 passed
```
**必须新增 1 条用例**（加进 v4 regression_test.py 的对应组，动作类）：
```python
def test_simplify_does_not_fold_x_minus_x():
    # x - x 在 x 含 NaN 时 ≠ 0，simplify 不得折叠（2026-10-29）
    from utils.ast.v4 import parse_expression, simplify, expr_str
    t = simplify(parse_expression('ts_mean(CLOSE,20) - ts_mean(CLOSE,20)'))
    assert expr_str(t) != '0'   # 形如 ts_mean(CLOSE,20) - ts_mean(CLOSE,20)
```
> 注意：删规则后可能出现"同一语义两个 canonical_key"的旧动机回潮，但该动机（去重）**不能凌驾数值正确性**。若删后你自己发现某回归因此变红，如实报告，不要私自又加回去。

---

### 项 2（A）：`nan_policy` 声明机制 + 完备性守卫

**目标**：给每个原语声明它"对自己 NaN 的处置方式"，让引擎能"知道"谁有毒、谁在跳过式拼值。**这一步不改任何原语实现**，只加声明字段 + 守卫测试。

**新声明字段**：`nan_policy`，5 个取值：
| 值 | 含义 |
|:--|:--|
| `elementwise` | 输入缺 → 输出缺（含 ±d 根），其余不受影响 |
| `recursive` | 缺口当根 NaN、状态冻结、下根恢复（`ema/dema/wilder_smooth`） |
| `segment` | 窗口内任一非有限 → 整窗 NaN（满窗语义，`stddev/var/wma/trima/bb_width/cci/linearreg/tsf/ts_rank/...`） |
| `skip` ⚠️ | 用窗口内剩余有效值算完（分母=有效数）—— `ts_mean/ts_std/ts_sum/ts_max/...` 共 33 个 |
| `poison` ⚠️ | 缺口起永久 NaN（`rsi/macd/adx/atr/natr/kama/granger_f/transfer_entropy`） |

**完整名单见 `astv4Nan合理性分析.md` §1 与附录 A.1**（33 个 skip、6 个 poison，其余按类归）。**关键：不要自己重新分类，用那份实测名单。**

**锚点**：`utils/ast/core/declarations.py` 的 `DECLARATIONS`（dict，每条是 `{'slots':..., 'func':..., 'category':..., 'param_pool':..., 'description':...}`）。

**修法**：
1. 给 `DECLARATIONS` 里**每一条**加 `'nan_policy': <值>`。按 `astv4Nan合理性分析.md` 的实测名单填。
   - 有 `data_args` 键的（如 `adx`）默认可能在 params 组？—— 不，`nan_policy` 是**新增字段**，不受 data_args 影响。
   - 两处宏 `beta`/`ts_var`（`CALLABLES` 里 `func=None`）：查它们在 declarations 里是否有条目；有的按其展开式语义标，没有的跳过并记录。
2. **完备性守卫**：在 `utils/ast/v4/regression_test.py` 新增测试：
```python
def test_all_primitives_declare_nan_policy():
    # 每个已注册原语必须声明 nan_policy（新增原语不登记即红）—— ast修复建议.md A.4
    from utils.ast.core.declarations import DECLARATIONS
    VALID = {'elementwise', 'recursive', 'segment', 'skip', 'poison'}
    missing = [n for n, d in DECLARATIONS.items() if 'nan_policy' not in d]
    assert not missing, f'未声明 nan_policy: {sorted(missing)}'
    bad = [n for n, d in DECLARATIONS.items() if d.get('nan_policy') not in VALID]
    assert not bad, f'nan_policy 值非法: {bad}'
```
3. **确认 `DECLARATIONS` 里新增字段不会破坏消费方**：`registry._make_func_spec` / `resolve_primitive` 按字段名取值，多余字段应被忽略 —— 但要**实际验证**（跑全回归）。若发现某处会因未知字段报错，最小化处理（如只读取已知键），不要改消费逻辑。

**验收**：
```
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider   # 49 + 1(新守卫) = 50 passed
python -m pytest utils/ast/v3/regression_test.py -q -p no:cacheprovider   # v3 52 passed（core/declarations 共享，必须不破）
python -c "from utils.ast.v4 import parse_expression, eval_panel"   # 能正常 import
```
**报告**：给出你填的每个原语的 nan_policy 归类（可贴一份 {name: policy} 清单），以及若与 `astv4Nan合理性分析.md` 名单有出入的项及理由。

---

### 项 3（D）：导出 `ts_valid_count(x, d)` / `is_missing(x)`

**目标**：让"缺失信息可被搜索"——GP 能显式拿到"窗口内有效值个数"和"某点是否缺失"，而不是被动吃假趋势（这是治理 skip 类的正解，见 §A.4）。

**锚点**：`utils/ast/core/functions.py` 的 `_ts_mean_core`（约第 287-300 行，已有 `cnt` 累加）。其余 `_ts_*_core` 都有同构 `cnt`。

**修法**：
1. 在 `core/functions.py` 新增两个原语函数（**放到 ts_mean 一族附近，与现有 `_core` 同风格**）：
```python
def ts_valid_count(x, d):
    """[新增] 2026-10-29 窗口内有效（isfinite）值个数（ast修复建议.md A.4）。
    用途：让缺失信息可被搜索（GP 显式学"缺多久"），配套 nan_policy=skip 的假值治理。
    输出：滚动窗口 [i-d+1, i] 内 np.isfinite 为真的元素数（0..d）。"""
    x = np.asarray(x, float); d = _validate_window(d, 'ts_valid_count')
    n = len(x); r = np.zeros(n)   # 注意：d-1 之前窗口未满，按实际有效数给（不强制 NaN）
    for i in range(n):
        lo = max(0, i - d + 1)
        cnt = 0
        for j in range(lo, i + 1):
            if np.isfinite(x[j]):
                cnt += 1
        r[i] = cnt
    return r

def is_missing(x):
    """[新增] 2026-10-29 某点是否缺失（非有限）。输出 1.0/0.0（1D float）。"""
    x = np.asarray(x, float)
    return (~np.isfinite(x)).astype(float)
```
> 判据必须 `np.isfinite`（含 ±inf）。性能是 O(n·d) 纯 Python，若担心慢，可用 numba `@njit(cache=True)` 包一个 `_ts_valid_count_core`（与现有内核同风格）—— 但**优先保证正确，性能其次**；若加 numba，注意 registry 在模块加载期取值，**函数定义上不能靠底部重绑定**（见 §A.2）。
2. 在 `declarations.py` 注册这两个原语（`DECLARATIONS` 加条目），`nan_policy`：
   - `ts_valid_count`：自身窗口类，缺口处理……它是统计有效个数的，本身**不该跳过**——按 `segment`（满窗）或 `elementwise`？→ **建议 `elementwise`**（它对每个 x[j] 只是判 isfinite，缺了就计入"无效"，不产生假值）。你判断并说明理由。
   - `is_missing`：`elementwise`（就是逐元素判缺失）。
   - `category`：`ts_valid_count` → `stats` 或新建；`is_missing` → `stats`。slots：`ts_valid_count` 有 `d` int 槽（pool 同 ts_mean）；`is_missing` 无槽。
3. **同步登记 EXEC_CLASS**：查 `utils/ast/core/panel_kernels.py` 的 `EXEC_CLASS`，给新原语分配执行类（速度优化用，E1/E0）。若不想碰面板 VM，**可标为不进 VM 的类**（如沿用 E2 或明确 fallback colwise）——只要 `test_panel_exec_class_complete` 不红即可。**先读 `test_panel_exec_class_complete` 的断言规则再决定**。

**验收**：
```
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider   # 全绿（含 nan_policy 完备性会把新原语也纳入检查）
```
**必须新增用例**：
```python
def test_ts_valid_count_and_is_missing():
    import numpy as np
    from utils.ast.v4 import parse_expression, eval_panel
    x = np.array([1.0, 2.0, np.nan, 4.0, 5.0, 6.0]).reshape(-1, 1)
    out = eval_panel(parse_expression('ts_valid_count(CLOSE,3)'), {'CLOSE': x})[:, 0]
    # 第 2 位（index2）窗口 [0,2] 有效 2 个 → 2；第 3 位 [1,3] 有效 2 个 → 2
    assert out[2] == 2.0 and out[3] == 2.0
    miss = eval_panel(parse_expression('is_missing(CLOSE)'), {'CLOSE': x})[:, 0]
    assert miss[2] == 1.0 and miss[0] == 0.0
```
（断言数值按你实际实现校准；确认 `eval_panel` 对 2D 单列面板的行为。）

---

### 项 4（C）：批次二 `kama / natr / atr` 分段重算

**目标**：把 3 个仍"永久毒化"的原语纳入 `@segment_safe`。**注意有偏差，需如实报告。**

**背景数据（`ast修复建议.md` §2.1）**：三者分段重算后 30 天后残差 —— `kama` 0.054%、`natr` 0.011%、`atr` **1.937%（9/963 根偏差>1%）**。

**锚点**：`utils/ast/core/functions.py` 里 `_feature_kama` / `_feature_natr` / `_feature_atr`（talib 包装，`_feature_bbwidth` 附近；`atr/natr` 是 3 数据位 H/L/C）。

**修法**：用**已有**的 `@segment_safe` 装饰器（在 functions.py 顶部已存在，见 `_feature_stddev` 写法）：
```python
@segment_safe
def _feature_kama(...): ...

@segment_safe(ndata=3)
def _feature_atr(...): ...

@segment_safe(ndata=3)
def _feature_natr(...): ...
```
- **必须是装饰器挂在函数定义上**，不能模块底部重绑定（§A.2 铁律：registry 加载期取值，底部重绑对 DSL 静默无效）。
- `ndata=3`：atr/natr 是 HIGH/LOW/CLOSE 三位，掩码 = 三位都有限（AND）。
- **`kama` 只有一个数据位（close）→ `@segment_safe`（ndata=1 默认）**。

**验收**：
```
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider
```
**必须**：
1. 更新 `KNOWN_D2_POISON` 白名单（在 `regression_test.py`，搜它）：从 `{rsi macd adx atr natr kama granger_f transfer_entropy}` 移除 `atr natr kama`，剩 `{rsi macd adx granger_f transfer_entropy}`。**白名单只减不增。**
2. 新增/复用"全原语无永久毒"测试（若已有 `test_all_primitives_no_permanent_poison`，它会自动覆盖这 3 个；确认它们现在通过）。
3. **实测并报告 3 个原语在"中途 5 天缺口"下的残差**（对比物理删段重算），特别确认 `atr` 的 1.937% 是否如文档所述。**如果残差显著超过文档值（如 atr >2.5%），停下来报告，不要强行收下**（有偏值比永久 NaN 更危险）。

**注意**：`_warn_degenerate` 若在 `segment_safe` 之下，分段调用时告警可能变多——可接受，不改数值。若你要"一次输入一次告警"，把 `_warn_degenerate` 提到装饰器外层薄壳，但**不要改数值路径**。

---

### 项 5（E）：L1 入口闸（中途非有限值检测，约 10 行）

**目标**：把"数据里有中途 NaN/inf 会毒化原语"从**静默失真**变成**显式报错/告警**。**不改任何计算，只加检测。**

**位置判断（重要，你决定并说明）**：
- 候选 A：`utils/ast/v4/compile.py:256` 的 `normalize_data_keys`（数据入口）。**但**：它被 v3/v4 共享且被多处调用，**直接 raise 可能破坏现有正常流程**（很多调用方本就可能传含 NaN 数据）。
- 候选 B：`factor/v61/hardware.py` 或 `utils/gp/v53/evaluator.py` 的装载处。
- **建议**：**做成独立函数** `count_interior_nonfinite(a)` + 一个**显式 opt-in 的闸函数**，放在合适模块（如 `utils/ast/core/` 或 `utils/search/`），**不默认塞进 `normalize_data_keys` 里 raise**（避免把现有流程改崩）。是否在某个 loader 里调用由你判断——**默认不启用，只提供能力 + 文档**。这符合"最小改动、不破兼容"。

**参考实现（`ast修复建议.md` §A.4 原稿）**：
```python
def count_interior_bad(a):        # a: 1D；判据 isfinite（含 ±inf）
    good = np.isfinite(a)
    if not good.any() or good.all():
        return 0
    lo = int(np.argmax(good))                       # 首个有效位
    hi = len(a) - 1 - int(np.argmax(good[::-1]))    # 末个有效位
    return int((~good[lo:hi + 1]).sum())            # 首末有效之间若还有非有限 = 中途缺口
```
（尾部缺失=退市，不触发；只数"中途"。）

**验收**：新增单测覆盖 `count_interior_bad`（纯函数，含 ±inf / 前导 / 尾部 / 全 NaN / 无缺失 五情形）。**不接进任何热路径**（除非你论证安全）。跑全回归确认不破。

---

## 3. 你在改的过程中必须反复遵守的 5 条

1. **判据 `np.isfinite`**，不要 `isnan`（`inf` 会漏）。
2. **缺口留 NaN**，不填值。
3. **装饰器挂函数定义上**，不底部重绑定（改了不生效 = 静默失败）。
4. **干净数据逐位不变**，改后要能证明（对拍或回归）。
5. **改一处跑一次回归**，红了立即回退该项。

---

## 4. 最终交付报告模板（必须填全）

```
## ft2 AST NaN 修复报告（2026-10-29）

### 环境
- Python: <版本> ；numba: <版本>
- 基线：v4 regression 49 passed（已确认）

### 改动清单（按项）
| 项 | 文件 | 函数/行 | 改动摘要 | 回归结果 |
| B  | utils/ast/v4/surgery.py | simplify ~369 | 删 x-x→0 规则 + docstring | ... |
| A  | utils/ast/core/declarations.py | DECLARATIONS | 加 nan_policy 字段(93条) | ... |
| A  | utils/ast/v4/regression_test.py | +test_all_primitives_declare_nan_policy | 完备性守卫 | ... |
| D  | utils/ast/core/functions.py | +ts_valid_count/is_missing | 新原语 | ... |
| D  | utils/ast/core/declarations.py | +2条注册 + EXEC_CLASS | ... | ... |
| C  | utils/ast/core/functions.py | _feature_kama/natr/atr | @segment_safe | ... |
| C  | utils/ast/v4/regression_test.py | KNOWN_D2_POISON | 移除 atr/natr/kama | ... |
| E  | <你选的模块> | +count_interior_bad | 独立检测函数 | ... |

### 回归汇总
- v4 regression: __ passed（应 49 + 新增）
- v3 regression: __ passed（应 52，证明 core 共享未破）
- gp/v53: __ passed（应 48）  mcts/v3: __（应 44）  factor/v61: __（应 18）

### 逐项实测证据
- B: simplify('ts_mean(CLOSE,20)-ts_mean(CLOSE,20)') 化简后 = ____
- C: kama/natr/atr 中途5天缺口 30天后残差 = __% / __% / __%（对比文档 0.054/0.011/1.937）
- D: ts_valid_count 用例输出 = ____
- A: nan_policy 归类清单（附），与 astv4Nan合理性分析.md 的出入 = ____

### 遇到的坑 / 与预期的偏差 / 需要人拍板的地方
<如实写；没解决或不确定的，明确标出，不要假装通过>
```

---

## 5. 明确禁止（再强调，违反=返工）

- ❌ 不改 `utils/ast/v4/__init__.py` 三个 CONTRACT 表（除非任务要求，本任务**不要求**）。
- ❌ 不动 `FuncSpec` 数据类字段、不动 `panel_vm.py` 计算逻辑（D 项 EXEC_CLASS 登记除外，且先读守卫规则）。
- ❌ 不做批次三 `rsi/macd/adx`（本次明确不做）。
- ❌ 不 ffill / fillna / 填 0 / 调松 valid_ratio。
- ❌ 不用 `np.isnan` 做掩码。
- ❌ 不底部重绑定装饰器。
- ❌ 不为过测试删断言或改测试预期（新增守卫除外）。
- ❌ 不"顺手重构"任何与本任务无关的代码。

**做完逐项报告，遇到不确定就停下来问，不要猜着改核心层。**
