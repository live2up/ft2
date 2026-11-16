# kimi 修复提示词（core 正确性收口 · 可执行版）

> **给 IDE 的执行提示词**。按阶段 0→6 顺序实施，每阶段有独立验收。
> **建立日期**：2026-11-16
> **依据**：`kimi修复方案.md`（主方案）+ `问题修复.md`（问题清单）+ 本文 §1 的**实测订正**
> **前置提交**：`03e9529`
> **核心纪律**：**分阶段、可归因、失败响亮**。禁止把不同风险等级的改动捆在一个"零影响"批次里。

---

## 0 给 IDE 的第一句话

**先读 §1「已实测订正」**——这是我对两份原文档的复核结果，其中**推翻了几条断言**。
按错误的预期写测试，会把缺陷固化成"正确结果"。

---

## 1 已实测订正（施工前必读，6 条）

以下每条都由我只读最小复现验证过（2026-11-16 08:5x）。

### 1.1 ✅ kimi 订正成立（`问题修复.md` 原文有误）

| # | 原断言（`问题修复.md`） | 实测结论 | 影响 |
|---|---|---|---|
| **1** | 纯多头加仓旧逻辑零费 | **非空 `0.5→1.0` 已进入买入分支**（`buy_val=500,000`） | P3 是「**空仓**建仓/再建仓漏费」，不是所有加仓 |
| **2** | 空翻多应收 2600 | **应收 600**（买平空 300 + 买开多 300，全买入无印花） | 「6 情景 4 错」→ **3 个真错** |
| **3** | `freq_map` 三份 | **实为四份**，含 `pms/v1/style_composer.py:367` | P8 升为**行为修复**，非纯重构 |
| **4** | `group_profile` 含费受融券影响 | `utils/ic` **只产正等权权重**（`1.0/len(sel)`），无负权重生产调用 | 当前分组统计只受 **P3/P4** 影响 |
| **5** | 融券按持仓市值计提即可对齐 | `account.py:1083` 是 `ledger.principal × rate × days / 360`（**本金台账**） | 必须区分「研究代理 vs 本金台账」 |
| **6** | 极小正净值应被 `_is_zero` 拒绝 | `[1e-16, 1.2e-16, 0.9e-16]` **当前正确算出** −10% / MDD −25% | 净值首值**不能**套用 1e-12 残差阈值 |

### 1.2 ⚠️ 我的补充发现（kimi 方案未覆盖，但必须纳入）

#### 补充 A：PMS 的 `D` 频率错得比 kimi 描述更严重

**根因定位**（已取到源码）：

```python
# pms/v1/style_composer.py:367 的 _make_rebalance_set
freq_map = {'M': 'MS', 'ME': 'ME'}
freq = freq_map.get(rb, rb)
s = pd.Series(1, index=dates)
return {pd.Timestamp(d.date()) for d in s.resample(freq).last().index}
#                                      ^^^^^^^^^^^^^^^^^^^^^^^^^^
# 返回的是 resample 的**周期标签**，不是真实交易日！
```

**实测（500 个工作日输入）**：

| 频率 | core | PMS | 差异 |
|---|---:|---:|---|
| **`D`** | 500 | **700** | **多出 200 个周末日期** |
| `M` | 23 | 23 | **6 个是月初标签**（如 `2020-02-01`，非交易日） |
| `ME` | 23 | 23 | 7 个非交易日（月末是周六日） |
| `YE` / `QE` | 2 / 8 | 2 / 8 | 各 1 个非交易日 |
| `W` / `5D` | 101 / 100 | 101 / 100 | ✅ 一致（这两条走了独立分支） |
| `Y` / `Q` | 可用 | **ValueError** | 别名未修 |

**注意**：`D`/`W`/`5D` 走 `if rb.endswith('D')` 与 `if rb == 'W'` 的独立分支（正确）；
只有走 `resample` 的路径（`M/ME/YE/QE/...`）才返回周期标签。

**⇒ PMS 在 `M`/`ME` 频率下，约 26%~30% 的调仓日落在非交易日（周末），
意味着这些日子的调仓被静默跳过。**

#### 补充 B：`pms/` 目录**零测试文件**

实测 `pms/` 下无任何 `*test*.py`。

**后果**：kimi 方案会让 PMS 调仓日期「行为变更」，但**没有基线测试可对照**，
改完无法证明是改对了还是改错了。

**⇒ 阶段 2 必须先在改之前，补一个「当前行为基线」测试。**

---

## 2 阶段 0：订正基线与测试设计（不改生产代码）

### 2.1 任务

1. 在 `core/regression_test.py` **顶部注释**记录本文 §1 的 6 条订正（避免后人重犯）
2. 建立「缺陷基线」记录：把当前错误行为的最小复现输出存档到 `tmp/`
3. 为 P0 已修的 4 处零回撤测试**补微小非零回撤用例**

### 2.2 具体产出

```python
# core/regression_test.py 顶部新增注释块
# ─────────────────────────────────────────────────────────────
# [订正] 2026-11-16 施工前基线核验（详见 kimi修复提示词.md §1）
#   ① 纯多头加仓（非空 0.5→1.0）旧逻辑**已计费**（buy 分支），
#      真正漏费 = 空仓建仓 + 空头平仓；
#   ② 空翻多应收 600（买平空 300 + 买开多 300），非 2600；
#   ③ 调仓调度实为四份（core/v61/v6/pms），pms 返回周期标签而非交易日；
#   ④ utils/ic 只产正权重，当前分组统计不受融券成本影响；
#   ⑤ account 融券利息按本金台账（principal×rate×days/360），
#      非持仓市值；
#   ⑥ 净值首值不可套 _is_zero（1e-16 是合法净值，[1e-16,1.2e-16,0.9e-16]
#      当前正确算出 -10% / MDD -25%）。
# ─────────────────────────────────────────────────────────────
```

**基线存档**：新建 `tmp/_baseline_before_fix.py` 并跑一次，输出保存为：

| 文件名 | 内容 |
|---|---|
| `tmp/output/_baseline_p2p3.csv` | 6 个换手场景 × (sell, buy, 实际扣减) |
| `tmp/output/_baseline_pms_dates.csv` | 4 端 × 9 频率 → 调仓日期集（含非交易日标记） |
| `tmp/output/_baseline_nav_vector.csv` | 纯多头含费 vector 的净值曲线（作为 P2 修复后的对照） |

**⚠️ 这三份基线是后续所有「数值变化」的举证依据，必须保留。**

### 2.3 阶段 0 验收

```bash
# 基线文件已生成
ls tmp/output/_baseline_*.csv

# 现有测试仍全绿（未动生产代码）
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest core/regression_test.py -q
# 期望：14 passed
```

---

## 3 阶段 1：P2/P3 费用正确性（**会改含费数值**）

### 3.1 现状代码

`core/backtest.py:658-677`：

```python
# 2. 调仓 (收盘后)
if date in rebalance_set:
    new_weights = weight_fn(date) or {}

    # 手续费（卖出/买入分量）
    if current_weights:                              # ← 缺陷①：空仓时整段跳过
        sell_val = sum((w - new_weights.get(c, 0.0)) * nav
                       for c, w in current_weights.items()
                       if w > new_weights.get(c, 0.0))   # ← 缺陷②：空头判据失效
        buy_val = sum((w - current_weights.get(c, 0.0)) * nav
                      for c, w in new_weights.items()
                      if w > current_weights.get(c, 0.0))
        if sell_val > 0:
            commission, stamp_tax = _stock_fee(sell_val, True, fee, round_digits=None)
            nav -= commission
            nav -= stamp_tax
        if buy_val > 0:
            commission, _ = _stock_fee(buy_val, False, fee, round_digits=None)
            nav -= commission

    current_weights = new_weights
```

### 3.2 推荐实现（照此写）

```python
# 2. 调仓 (收盘后)
if date in rebalance_set:
    new_weights = weight_fn(date) or {}

    # [修复] 2026-11-16 P2/P3：正负权重增量分解 + 固定 trade_nav + 汇总扣费。
    #   原实现两个缺陷：
    #     ① `if current_weights:` 使**空仓建仓 / 全平后再建仓**完全不计费；
    #     ② 买卖判据 `w > new_weights.get(c,0)` 假设权重为正，
    #        使**空头平仓（-1→0）** 两个分支都漏、**空翻多（-1→+1）** 只算单边。
    #   用 set 并集遍历 + max(a-b,0)/max(b-a,0) 统一覆盖多空/开平/翻向/建仓。
    #
    #   [为什么固定 trade_nav] 若逐品种立即扣费，下一个品种的成交额会基于
    #   已扣费的 nav，导致：费用依赖品种遍历顺序、set 哈希顺序进入数值语义。
    #   固定调仓前净值基准可消除该顺序噪声。
    trade_nav = nav
    sell_val = 0.0
    buy_val = 0.0
    for c in set(current_weights) | set(new_weights):
        a = current_weights.get(c, 0.0)      # 旧权重
        b = new_weights.get(c, 0.0)          # 新权重
        if b < a:                            # 净卖出（含卖空开仓）
            sell_val += (a - b) * trade_nav
        elif b > a:                          # 净买入（含平空）
            buy_val += (b - a) * trade_nav

    # 卖出一次、买入一次（本阶段**不改**最低佣金粒度，见阶段 5）
    if sell_val > 1e-9:
        commission, stamp_tax = _stock_fee(sell_val, True, fee, round_digits=None)
        nav -= commission
        nav -= stamp_tax
    if buy_val > 1e-9:
        commission, _ = _stock_fee(buy_val, False, fee, round_digits=None)
        nav -= commission

    current_weights = new_weights
```

### 3.3 本阶段**不改变**的内容（必须保证）

| 项 | 要求 |
|---|---|
| `fee_config=None` 免费基线 | **数值完全不变** |
| 非空组合纯多头**减仓/平仓** | 公式等价（`a-b` 与旧 `w-new` 相同） |
| 非空组合纯多头**加仓** | 公式等价（旧逻辑本来就 `buy_val` 计费）✅ |
| `round_digits=None` | 不变 |
| vector 连续权重模型 | 不变 |
| **最低佣金粒度** | **不变**（仍按汇总卖/买各收一次）→ 阶段 5 再改 |

### 3.4 六个基础场景的正确费用（100 万 / 佣金万三 / 印花千一 / 最低佣金不触发）

| # | 场景 | 正确费用 | 修复前 | 备注 |
|---:|---|---:|---|---|
| 1 | 空仓 → 多头 1.0 | **300** | 0 ❌ | 佣金 |
| 2 | 空仓 → 空头 1.0 | **1300** | 0 ❌ | 佣金+印花（卖开） |
| 3 | 多头 1.0 → 空仓 | **1300** | 1300 ✅ | |
| 4 | 空头 1.0 → 空仓 | **300** | 0 ❌ | 买平空，仅佣金 |
| 5 | 多头 1.0 → 空头 1.0 | **2600** | 2600 ✅ | 卖卖 |
| 6 | **空头 1.0 → 多头 1.0** | **600** | 600 ✅ | **买买**，全无印花 |

> ⚠️ **场景 6 是 600 不是 2600**（`问题修复.md` 原文错误，已在 §1.1 #2 订正）

**必测额外场景**：

| # | 场景 | 说明 |
|---:|---|---|
| 7 | 全平后再建仓（`+1→0→+1`） | 验证「每次全平后再建仓」都计费 |
| 8 | 多品种同时买卖 | 汇总扣费正确 |
| 9 | **打乱品种输入顺序** | NAV 必须完全一致（验证 trade_nav 无顺序依赖） |
| 10 | 空仓 → 空仓（无变化） | 零费 |

### 3.5 测试期望必须「独立理论推导」

**禁止**用「旧期末值 − 300」凑绿。每个新期望要由**费用时间线**推导：

```
场景 7 示例（1e6，万三 + 千一）：
  t0: nav=1e6, 建多 A 1.0 → 费 = 1e6×3e-4 = 300 → nav=999,700
  t1: A 价格恒定 → nav 仍 999,700；全平 → 卖 999,700 → 佣金 299.91 + 印花 999.70
      → nav = 999,700 - 299.91 - 999.70 = 998,400.39
  t2: 重建 A 1.0（基于 998,400.39）→ 费 = 998,400.39×3e-4 = 299.52
      → nav = 998,400.39 - 299.52 = 998,100.87
```

**⚠️ 注意**：建仓成交额用**扣费前** nav（`trade_nav`），所以序号要对齐。

### 3.6 阶段 1 验收

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest core/regression_test.py -q
# 期望：14 + 新增项 全部 passed

# 关键对照：免费基线必须完全不变
diff tmp/output/_baseline_nav_vector.csv tmp/output/_after_p2p3_nav_vector.csv
# 免费路径：期望无差异
```

**Done when**：
1. 6 基础场景 + 4 额外场景全对
2. 免费基线恒定
3. 打乱顺序 NAV 一致
4. 非空多头加/减仓公式等价（可逐位对比）

---

## 4 阶段 2：P8 统一完整调仓日解析（**PMS 会改行为**）

### 4.1 目标

在 `core/backtest.py` 提供**公开**的 `make_rebalance_set(dates, rebalance)`，
四端统一调用。

### 4.2 推荐实现

```python
def make_rebalance_set(dates: pd.DatetimeIndex,
                       rebalance) -> set:
    """生成调仓日集合（**公开契约**，四端共用唯一实现）。

    [新增] 2026-11-16 P8 收口。此前四份私有实现：
      core/backtest.py · factor/v61/engine.py · factor/v6/engine.py ·
      pms/v1/style_composer.py（后者用 resample().index 返回**周期标签**
      而非真实交易日，实测 D 频率多出 200 个周末日期）。

    契约（必须全部满足）：
      1. 返回 Set[pd.Timestamp]；
      2. **每个结果必须是 dates 中真实存在的交易日**
         —— 不返回 resample 周期标签、不返回输入外日期；
      3. 支持 D / W / M / ME / Y / A / YE / Q / QE / ND；
      4. 支持 Scheduler 对象（有 .generate 方法）；
      5. 最后一个不完整周期必须处理；
      6. 空 dates / 非法频率 / 非法间隔 → 明确 ValueError。

    Args:
        dates: 完整交易日序列（升序、DatetimeIndex）
        rebalance: 'D'/'W'/'M'/'ME'/'Y'/'A'/'YE'/'Q'/'QE'/'5D' 或 Scheduler

    Returns:
        set[pd.Timestamp]，每个元素都 ∈ set(dates)
    """
```

**实现要点**：

```python
# ① Scheduler 优先
if hasattr(rebalance, 'generate'):
    rb_dates = rebalance.generate(dates)
    # [契约] Scheduler 返回的日期也必须在 dates 内（或至少 normalize 后可查）
    return {pd.Timestamp(d).normalize() for d in rb_dates}

# ② 校验输入
if len(dates) == 0:
    raise ValueError('dates 为空，无法生成调仓日')

# ③ 数字 ND
rb = str(rebalance)
if rb.endswith('D') and rb[:-1].isdigit():
    interval = int(rb[:-1])
    if interval <= 0:
        raise ValueError(f'非法调仓间隔: {rb}（必须 >= 1D）')
    return {pd.Timestamp(dates[i].date())
            for i in range(interval - 1, len(dates), interval)}

# ④ W：已有 ISO 周逻辑（PMS 版本更稳，可搬过来）
if rb == 'W':
    iso = dates.isocalendar()
    last_pos = {}
    for i in range(len(dates)):
        key = (iso['year'].iloc[i], iso['week'].iloc[i])
        last_pos[key] = i
    return {pd.Timestamp(dates[i].date()) for i in last_pos.values()}

# ⑤ 其余频率：resample 后**必须回映到真实交易日**
FREQ_MAP = {'M': 'MS', 'ME': 'ME',
            'Y': 'YE', 'A': 'YE', 'YE': 'YE',
            'Q': 'QE', 'QE': 'QE'}
freq = FREQ_MAP.get(rb, rb)
valid = set(dates)
labels = dates.to_series().resample(freq).last().dropna().index
out = set()
for lbl in labels:
    if pd.Timestamp(lbl) in valid:
        out.add(pd.Timestamp(lbl))
    else:
        # [契约] 周期标签不是交易日 → 回映到该周期内最后一个真实交易日
        window = dates[dates <= lbl]
        if len(window):
            out.add(pd.Timestamp(window[-1].date()))
return out
```

> **⚠️ 关键**：第 ⑤ 步的「回映」是修复 PMS 的核心。
> core 现有实现之所以正确，是因为它用 `dates.to_series().resample(freq).last().dropna()`
> 后取的是 `.index`（周期标签）—— 但**实测 core 返回的全在输入内**，
> 说明 pandas 的 `.last()` 在 `DatetimeIndex` 上返回的是**真实最后一个值的位置**。
> **必须以实测为准**：写完后用 core 现有行为做 parity 基准（见 4.3）。

### 4.3 兼容性要求（关键）

| 端 | 要求 |
|---|---|
| `core` | **逐日期完全一致**（现有行为已是正确的，作为 parity 基准） |
| `factor/v61` | **逐日期完全一致** |
| `factor/v6` | **逐日期完全一致** |
| **`pms`** | ⚠️ **会变**（修复错误日期），必须单独记录前后对照 |

### 4.4 测试要求（不能只比较数量）

```python
def test_rebalance_dates_are_real_trading_days():
    """所有调仓日必须是输入 dates 中的真实交易日。"""
    dates = pd.bdate_range('2020-01-01', periods=500)   # 工作日
    for freq in ('D','W','M','ME','Y','A','YE','Q','QE','5D'):
        s = make_rebalance_set(dates, freq)
        assert s <= set(dates), f'{freq}: 含非交易日 {s - set(dates)}'

def test_rebalance_parity_core_v61_v6():
    """core/v61/v6 三端逐日期一致（改动前后都必须成立）。"""

def test_rebalance_pms_before_after():
    """pms 换用统一实现后，记录前后日期集差异（行为修复举证）。"""

def test_rebalance_truth_beats_count():
    """M/ME 必须是每月最后一个真实交易日（断言具体日期，不比数量）。"""
    dates = pd.bdate_range('2020-01-01', periods=500)
    me = sorted(make_rebalance_set(dates, 'ME'))
    assert me[0] == pd.Timestamp('2020-01-31')
    assert me[1] == pd.Timestamp('2020-02-28')   # 2020 是闰年，2/29 是周六
```

### 4.5 ⚠️ PMS 前置：先补基线测试（补充 B）

**改 PMS 之前必须先做**（否则无法证明改对）：

```python
# pms/v1/regression_test.py（新建）
def test_pms_rebalance_baseline_20261116():
    """[基线] 记录改造前的调仓日期（已知缺陷），供改造后对照。

    [背景] 2026-11-16 实测：pms 的 _make_rebalance_set 用 resample(...).index
    返回**周期标签**而非真实交易日：
      · D  频率：500 个工作日输入 → 700 个输出（多 200 个周末）
      · M  频率：23 个月初标签，其中 6 个非交易日
      · ME 频率：23 个，7 个非交易日
    本测试固化改造前的行为，改造后此测试应改为断言「全为真实交易日」。
    """
    dates = pd.bdate_range('2020-01-01', periods=500)
    # 改造前断言（会失败）：
    #   assert pms_make(dates, 'M') <= set(dates)
    # 改造后断言：
    #   assert pms_make(dates, 'M') <= set(dates)
```

### 4.6 阶段 2 验收

```bash
# 三端 parity
python -m pytest core/regression_test.py factor/v61/regression_test.py -q

# PMS 端到端月频调仓
python -m pytest pms/v1/regression_test.py -q
```

**Done when**：
1. 四端共用 `make_rebalance_set`
2. 所有调仓日 ∈ 输入 dates
3. core/v61/v6 逐日期不变
4. PMS 前后日期集对照已记录
5. PMS 有端到端测试

---

## 5 阶段 3：P1 融券成本（研究代理口径）

### 5.1 `credit_config` 三态语义（**必须照此实现**）

| 输入 | 语义 | 负权重行为 |
|---|---|---|
| `None`（默认） | **未声明** | 🔴 **响亮报错**（`ValueError`） |
| `{}` | 显式采用 `DEFAULT_CREDIT_CONFIG` | ✅ 按 `sec_rate=0.086` 计息 |
| `{'sec_rate': 0.0}` | 显式零融券成本（研究用免费口径） | ✅ 计息 0 |
| 其他稀疏 dict | 以 `DEFAULT_CREDIT_CONFIG` 为默认稀疏覆盖 | ✅ 按覆盖值计息 |

> **⚠️ 禁止 `if credit_config:`** —— `{}` 会被误判为"不启用"。
> 必须用 `if credit_config is not None:`。

### 5.2 负权重检查位置

**在 `weight_fn(date)` 返回时检查**（不能入口预取——`weight_fn` 是惰性回调）：

```python
new_weights = weight_fn(date) or {}

# [新增] 2026-11-16 P1：负权重必须显式声明融券口径，否则响亮报错。
#   依据：未声明时融券成本被静默忽略，多空 SR 会虚高 ~4.3%/年（实测）。
if credit_config is None and any(w < 0 for w in new_weights.values()):
    raise ValueError(
        f'vector 路径检测到负权重（{date}），但未声明 credit_config ⇒ '
        f'融券成本将被静默忽略。请二选一：\n'
        f'  ① 传 credit_config={{}}        → 使用默认融券利率 '
        f'{DEFAULT_CREDIT_CONFIG["sec_rate"]}\n'
        f'  ② 传 credit_config={{"sec_rate": 0.0}} → 显式选择零融券成本（研究用）\n'
        f'或改用 mode="full"（但指数池因整手约束会失真，见 core/AI.md）')
```

### 5.3 计息顺序（6 步，必须严格照此）

每个 `i > 0` 的交易日：

```python
for i in range(n):
    date = dates[i]

    # ① 用**旧权重**算上一区间收益
    if i > 0 and current_weights:
        ret = sum(w * returns_arr[i-1, j] for ...)
        nav *= (1.0 + ret)

    # ② 计算自然日间隔
    days = (dates[i].date() - dates[i-1].date()).days

    # ③ 对**调仓前旧空头**计提本间隔利息
    if credit_config is not None and days > 0 and current_weights:
        sec_rate = credit_config.get('sec_rate', DEFAULT_CREDIT_CONFIG['sec_rate'])
        short_val = sum(-w for w in current_weights.values() if w < 0) * nav
        if short_val > 0 and sec_rate > 0:
            nav -= short_val * sec_rate * days / 360

    # ④ 若调仓日：固定 trade_nav（= 已扣息的 nav）、算费、更新权重
    if date in rebalance_set:
        trade_nav = nav       # ← 注意：已扣除本区间利息
        new_weights = weight_fn(date) or {}
        # ...负权重检查 + P2/P3 计费...

    # ⑤ 记录当日 NAV
    daily_nav[date.date()] = round(nav, 2)
```

**该顺序保证**：

| 场景 | 期望 | 为什么 |
|---|---|---|
| 周五 → 周一 | 计 **3 天**利息 | `days = 3` |
| 开仓当日 | 利息 **0** | 当日无旧空头 |
| 当日平仓 | **先计息再平仓** | ③ 在 ④ 之前 |
| 新开仓 | 不承担上一期间利息 | ③ 用 `current_weights`（旧） |

### 5.4 短期口径声明（必须写进文档）

```
这是 vector 连续权重模型下的**融券市值研究代理**：
    interest = Σ(-w for w<0) × nav_after_return × sec_rate × days / 360

**不等于** AccountManager 的融券卖出净所得**本金台账**
（`account.py:1083` = ledger.principal × rate × days / 360）。

差异来源：
  · 市值随价格变动 → 代理口径的"本金"会漂移
  · 本金台账固定在卖出时点
  · 分红、部分还券等场景无对应
```

**必须写进** `core/AI.md` §1 与 `run_vectorized` docstring。

### 5.5 API 适用范围（**不要过度扩散**）

**第一阶段只扩展**：

```python
run_vectorized(..., credit_config=None)
VectorBacktester.set_credit_config(cfg)      # 链式 setter
```

**不扩展**：`factor/v61`、`factor/v6`、`pms`、`utils/ic` 的入口
（它们当前只产正权重，会自动继承 core 的修复）。

### 5.6 阶段 3 验收

```python
def test_negative_weights_without_credit_config_raises():
    """负权重 + credit_config=None → ValueError，消息含两种迁移方式。"""

def test_credit_config_empty_dict_uses_default():
    """credit_config={} → 使用 DEFAULT_CREDIT_CONFIG['sec_rate']。"""

def test_credit_config_zero_rate_no_interest():
    """credit_config={'sec_rate': 0.0} → 利息为 0。"""

def test_interest_accrual_natural_days():
    """周五→周一计 3 天；开仓日 0；当日平仓先计息。"""

def test_positive_weights_unaffected():
    """纯多头 + credit_config=None → 完全正常运行（不报错）。"""
```

**Done when**：
1. 三态语义正确
2. 负权重未声明 → 响亮报错
3. 自然日计息正确（含周末）
4. 纯多头零影响
5. 文档标注「研究代理 ≠ 本金台账」

---

## 6 阶段 4：P6/P7 净值有效性与报告安全

### 6.1 净值首值判据（**不用 `_is_zero`**）

```python
def _is_valid_nav_start(x) -> bool:
    """净值首值有效性（[新增] 2026-11-16 P6）。

    ⚠️ 不能用 _is_zero（1e-12 残差阈值）：净值是**绝对值**不是**残差**。
    实测 [1e-16, 1.2e-16, 0.9e-16] 是合法序列（-10% / MDD -25%），
    若用 _is_zero 会被误判为零 → 指标返回 None。
    """
    if x is None:
        return False
    if not np.isfinite(x):
        return False
    return x > 0        # 只需「有限且为正」
```

**应用于**：
- `return_rate()` L513
- 多区间 `returns()`
- 基准超额计算

### 6.2 回撤族异常输入语义（必须一致）

| 输入 | MDD | duration | recovery | Ulcer |
|---|:-:|:-:|:-:|:-:|
| 正常有限、正首值 | 既有值 | 既有值 | 既有值 | 既有值 |
| 平坦序列 | `None` | `0` | `0` | `0` |
| 含 NaN/±inf | **`None`** | **`None`** | **`None`** | **`None`** |
| 零首值 | `None` | `None` | `None` | `None` |
| 后续零值 | **保留 -100%** | 正常 | 正常 | 正常 |
| 极小正首值 | 尺度不变 | 正常 | 正常 | 正常 |

> **⚠️ 关键**：「含 NaN」时 duration/recovery 不能返回虚假的 `0`。

### 6.3 基准报告（不能只改一个开关）

**原文 P7 的写法不可用**，原因：
1. 当前作用域没有 `warnings` 列表
2. `has_bench_data=False` 会**隐藏整个基准表和图**
3. 在超额计算前才加守卫，无法阻止前面的基准指标警告
4. 中间日期为零也会污染日主动指标

**正确做法：三段独立判断**：

```python
# ① 是否存在可对齐的原始基准数据
has_raw_bench = bool(self._bench_assets) and len(common_dates) >= 2

# ② 是否可计算基准及超额指标
bench_start_ok = _is_valid_nav_start(bench_vals[0]) if has_raw_bench else False
strat_start_ok = _is_valid_nav_start(strat_vals[0])
can_compute_excess = has_raw_bench and bench_start_ok and strat_start_ok

# ③ 是否可安全渲染收益图
can_render_chart = has_raw_bench and bench_start_ok
```

| 情况 | 基准表 | 超额指标 | 图 |
|---|:-:|:-:|:-:|
| 全部正常 | ✅ | ✅ | ✅ |
| 基准首值坏 | ✅（指标显示 N/A） | ❌ N/A + 诊断 | ❌ |
| 策略首值坏 | ✅ | ❌ N/A + 诊断 | ✅ |
| 中间日期坏 | ✅ | 用有效日期 | 用有效日期 |

**禁止**：
- 静默删除坏日期后继续算
- 把无效基准画成全 0% 曲线
- `_fmt()` 掩盖中间计算错误（它只能作最后一道展示防线）

### 6.4 阶段 4 验收

```python
def test_nav_start_zero_returns_none_with_diagnosis():
    """零首值 → 指标 None + 明确诊断，不产出 -inf%。"""

def test_nav_start_tiny_positive_still_works():
    """[1e-16, 1.2e-16, 0.9e-16] → -10% / MDD -25%（尺度不变）。"""

def test_drawdown_nan_returns_none_not_zero():
    """含 NaN → duration/recovery 返回 None，不返回虚假 0。"""

def test_bench_report_partial_degradation():
    """基准首值坏 → 保留策略指标，超额标 N/A + 一条诊断，不隐藏整表。"""

def test_no_warning_flood():
    """坏基准 → RuntimeWarning 条数 <= 1（不是 18 条）。"""
```

**Done when**：
1. 零首值 → `None` + 诊断，无 `-inf%`
2. 极小正首值正常工作
3. 回撤族非有限值一致返回 `None`
4. 基准部分降级不隐藏整表
5. 无警告刷屏（实测当前 18 条）

---

## 7 阶段 5：P4 最低佣金粒度（**独立决策后实施**）

### 7.1 前置：需要用户确认

**这项会进一步改变含费数值**，且改动面比 P2/P3 更大。
**未经确认不得实施。**

### 7.2 推荐口径

- 每品种每调仓净换手一笔费用
- 权重跨零拆两条腿：
  - 多翻空 `a>0>b`：先卖平多 `a`，再卖开空 `-b`（分别算最低佣金）
  - 空翻多 `a<0<b`：先买平空 `-a`，再买开多 `b`
- 卖出腿收印花，买入腿不收
- 所有成交额用共同 `trade_nav`
- 品种按**确定顺序**遍历（`sorted()`），费用最后统一扣

### 7.3 ⚠️ 口径声明（不能过度承诺）

即使跨零拆腿，也只能说：

> **费用粒度更接近事件驱动目标持仓委托。**

**不能承诺与 fast/full 逐值一致**，因为仍有：
- 分笔取整差异
- 整手/资金校验/拒单差异
- vector 固定权重 vs 事件驱动固定股数的**持仓演化模型差异**（见 `core/AI.md`）
- 上游策略拆单方式差异

### 7.4 必测场景

| # | 场景 |
|---:|---|
| 1 | 三个小额品种卖出（逐品种 vs 汇总最低佣金差异） |
| 2 | 同时多买多卖 |
| 3 | 多翻空、空翻多的最低佣金笔数 |
| 4 | 部分减仓、全部平仓 |
| 5 | **打乱品种顺序 → 结果一致** |
| 6 | P2/P3 已修场景不被改错（回归） |

---

## 8 阶段 6：P5/P9 工程质量

### 8.1 P5：回撤曲线单源化（**纯重构，零行为变更**）

**前置**：先补特征测试，再抽 helper。

**测试必须先覆盖**（8 项）：

| # | 场景 |
|---:|---|
| 1 | 正常 MDD + 峰谷日期 + 持续 + 恢复 |
| 2 | **Ulcer 的独立解析值**（不能由同一实现现算期望） |
| 3 | 平坦序列 |
| 4 | 并列峰谷时 `argmax` 取首个位置 |
| 5 | 已恢复 / 未恢复 |
| 6 | 空输入 / 单点 |
| 7 | 后续零值（真实 -100% 回撤） |
| 8 | 极小正比例净值的尺度不变性 |

**helper 形状**：

```python
def _drawdown_curve(self):
    """回撤曲线唯一实现（[重构] 2026-11-16 P5）。

    此前 4 个方法各算一遍 `np.maximum.accumulate`：
      max_drawdown(L446) / max_dd_duration(L474) /
      max_dd_recovery(L500) / ulcer_index(L565)
    口径漂移风险：改一处不会同步其余三处。

    Returns:
        (cumulative, drawdown, peak_idx, trough_idx) 或 None
        ⚠️ running_max 只用于生成 drawdown，留在 helper 内不外传
    """
```

**消费者**：`max_drawdown` / `max_dd_duration` / `max_dd_recovery` / `ulcer_index`
（`calmar_ratio` 通过 `max_drawdown` 间接受益）

**要求**：不新增缓存、不改 NaN/±inf 语义。

### 8.2 P9：修 `_collect_metrics` 异常吞噬

**现状**（`analyzer.py`）：

```python
except Exception:
    pass  # [规范] 2026-08-04 指标异常静默跳过
```

**修复**：

```python
# [修复] 2026-11-16 P9：保留"单指标异常不拖垮报告"的健壮性，
#   但不再静默吞噬——记录异常类型与消息，供诊断。
#   原实现使异常指标无声消失（指标既不在结果里，也没有任何痕迹）。
except Exception as exc:
    logger.warning('指标 %s 计算失败: %s: %s',
                   name, type(exc).__name__, exc, exc_info=True)
    metrics[attr._metric_name] = {
        'name': attr._metric_name,
        'value': None,
        'group': getattr(attr, '_metric_group', ''),
        'desc': attr._metric_desc,
        'fmt': getattr(attr, '_metric_fmt', '.1%'),
        'order': getattr(attr, '_metric_order', 99),
        'method': name,
        'error': f'{type(exc).__name__}: {exc}',   # 新增：留痕
    }
```

**⚠️ 需要 `logger`**：`core/analyzer.py` 顶部若无 `logger`，需新增
`import logging; logger = logging.getLogger(__name__)`。

### 8.3 P10：**不做**

`_ensure_sliced_data()` 已有缓存（`if self.sliced_data is None`），
11 次是函数调用不是 11 次重算。**不引入新缓存装饰器。**

---

## 9 ⚠️ 关联约束：`utils/ic` 的比率口径（阶段 4 之后处理）

### 9.1 问题

`utils/ic/group.py:608`：

```python
'信息比率': np.nan if (ann is None or not vol) else float(ann / vol),
```

- 列名叫「信息比率」，但算的是 `年化 / 波动`（**这是 Sharpe 的定义**）
- 即使 core 的 `sharpe_ratio()` 已返回 `None`（P0 修复），
  这里仍可能产出天文「信息比率」

### 9.2 必须先确定语义（两种选择）

| 选项 | 做法 |
|---|---|
| **A** | 若想表达 Sharpe → 改调 `an.sharpe_ratio()`，**列名改为「夏普比率」** |
| **B** | 若想要真正的信息比率 → 需基准主动收益 + 跟踪误差，**不能**用 `ann/vol` 代替 |

### 9.3 ❌ 禁止

**不要只在 `utils/ic` 再复制一个 epsilon 判零补丁** —— 会形成**第三套比率口径**。

### 9.4 建议

**先明确语义再改**。默认建议：
- 列名改「夏普比率」，值取 `an.sharpe_ratio()`（复用 core 的 P0 修复）
- 若需真 IR，另起 `long_short_profile(..., benchmark=...)`

> ⚠️ 本条**不阻塞阶段 1~4**，但必须在报告对外发布前处理。

---

## 10 分阶段实施总表

| 阶段 | 内容 | 会改数值？ | 依赖 | 工作量 |
|---|---|:-:|---|---:|
| **0** | 订正基线 + 缺陷复现存档 | ❌ | — | ~1h |
| **1** | P2/P3 费用正确性 | ⚠️ 含费变 | 阶段 0 | ~1.5h |
| **2** | P8 四端调度统一（**PMS 行为修复**） | ⚠️ PMS 变 | 阶段 0 | ~2h |
| **3** | P1 融券研究代理 | ❌（默认 None） | 阶段 1 | ~1.5h |
| **4** | P6/P7 净值有效性 | ❌（仅异常输入） | — | ~2h |
| **5** | P4 最低佣金粒度 | ⚠️ 含费再变 | 阶段 1 + 用户确认 | ~1.5h |
| **6** | P5 回撤单源化（纯重构）+ P9 | ❌ | 特征测试先行 | ~1.5h |
| 后续 | `utils/ic` 比率口径 | ⚠️ 报告列名变 | 语义决策 | ~0.5h |

**关键顺序**：0 → 1 → 2 → 3 → 4 → 5（待确认）→ 6

---

## 11 数值影响清单（必须写进 commit message）

| 改动 | `fee_config=None` | 非空多头加/减仓 | 含费 vector NAV | PMS 调仓日 | 正常有限输入 |
|---|:-:|:-:|:-:|:-:|:-:|
| P2/P3 | 不变 | **不变** | ⚠️ **变**（建仓/平空开始收费） | — | — |
| P8 | — | — | — | ⚠️ **PMS 变** | core/v61/v6 不变 |
| P1 | 不变 | 不变 | 负权重未声明 → **报错**；声明后计息 | — | — |
| P4 | 不变 | 不变 | ⚠️ **变**（逐品种最低佣金） | — | — |
| P5 | 不变 | 不变 | 不变 | — | **不变**（纯重构） |
| P6/P7 | 不变 | 不变 | 不变 | — | 异常输入改 `None`/`N/A` |
| P9 | 不变 | 不变 | 不变 | — | **不变**（仅异常留痕） |

### 外部调用自查清单（写进 commit message）

- 直接调 `run_vectorized` / `VectorBacktester.run` **且用负权重**的脚本
  → 现在需显式传 `credit_config`
- 依赖**含费 vector 旧 NAV** 的对照基线 → 需重跑
- 依赖 **PMS 旧调仓日期** 的脚本 → 需重跑
- 依赖 `sortino_ratio() == inf` 的旧逻辑 → 已在 `03e9529` 改为 `None`
- 直接 import 私有 `_make_rebalance_set` 的外部代码 → 迁移到公开 `make_rebalance_set`

---

## 12 验收命令

```bash
cd d:\01-Doc\Quant\ft2
set OPENBLAS_NUM_THREADS=1
set OMP_NUM_THREADS=1

# 全量回归（每阶段结束后必跑）
python -m pytest core/regression_test.py -q
python -m pytest factor/v61/regression_test.py utils/search/regression_test.py ^
    utils/ast/v4/regression_test.py utils/gp/v53/regression_test.py ^
    utils/mcts/v3/regression_test.py utils/ic/regression_test.py -q

# 阶段 2 额外：PMS
python -m pytest pms/v1/regression_test.py -q

# 每阶段的专项最小复现（不能只依赖测试总数）
python tmp/_baseline_before_fix.py       # 阶段 0 生成
python tmp/_verify_p2p3.py               # 阶段 1
python tmp/_verify_pms_dates.py          # 阶段 2
python tmp/_verify_credit.py             # 阶段 3
python tmp/_verify_nav_guards.py         # 阶段 4
```

**当前基线**（施工前）：
```
core/regression_test.py              14 passed
全仓 6 模块                          211 passed
```

---

## 13 禁止事项

1. ❌ **不要**把 P2/P3 与 P4 绑在一个批次（回归无法归因）
2. ❌ **不要**逐品种立即扣费（会引入 `set` 哈希顺序依赖）→ 必须固定 `trade_nav`
3. ❌ **不要**用 `if credit_config:`（`{}` 会被误判）→ 用 `is not None`
4. ❌ **不要**把 `_is_zero` 套到净值首值（会误杀 1e-16 合法净值）
5. ❌ **不要**用「旧期末值 − 300」凑出新期望 → 必须独立理论推导
6. ❌ **不要**在改 PMS 之前跳过基线测试（否则无法证明改对）
7. ❌ **不要**宣称 vector 与 fast/full 逐值等价
8. ❌ **不要**给 `utils/ic` 加第三套 epsilon 比率补丁
9. ❌ **不要**为「想象中的负权重需求」扩散所有上游 API（只扩 core + VectorBacktester）
10. ❌ **不要**改 `account.py`（2756 行，另行立项）
11. ❌ **不要**在 `_fmt()` 里掩盖中间计算错误（它只是最后展示防线）

---

## 14 Done 判据（全部满足才算收口完成）

1. ✅ 空仓建仓、空头平仓、空翻多费用正确（6 基础 + 4 额外场景）
2. ✅ 四端调仓调度共用 `make_rebalance_set`，**所有日期 ∈ 输入交易日**
3. ✅ PMS 行为变更已用前后日期集对照举证，且有端到端测试
4. ✅ 负权重 + `credit_config=None` **响亮报错**（含两种迁移方式）
5. ✅ 自然日计息正确（周五→周一 3 天、开仓日 0、当日平仓先计息）
6. ✅ 零首值/NaN/±inf → `None`/`N/A` + 诊断，**无 `-inf%`、无虚假 0 天数、无警告刷屏**
7. ✅ 极小正净值（1e-16）尺度不变
8. ✅ 回撤单源化为**纯重构**（特征值不变）
9. ✅ `_collect_metrics` 异常不再无声消失
10. ✅ `fee_config=None` 基线完全不变
11. ✅ 全仓回归全绿 + 各阶段专项复现全过

---

## 15 附：施工前当前状态快照

```
仓库：D:\01-Doc\Quant\ft2
最新提交：03e9529 [core] 修复浮点除零判据 + 频率别名兼容 + vector/full 模型差异文档
工作区：干净（除未跟踪的 问题修复.md / kimi修复方案.md / 本文）

测试基线：
  core/regression_test.py              14 passed
  全仓 6 模块                          211 passed

已知四份 _make_rebalance_set：
  core\backtest.py:L572
  factor\v6\engine.py:L370
  factor\v61\engine.py:L371
  pms\v1\style_composer.py:L367        ← 返回周期标签（缺陷）

pms 测试覆盖：零（无 *_test*.py / *test*.py）
```
