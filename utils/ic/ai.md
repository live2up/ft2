# utils/ic — 独立 IC 检验模块

## 定位

因子/择时探索的**后检验**阶段统一出口。

```
先 SR 探索 (搜索阶段 fitness = signed SR)
    ↓
后 IC 检验 (本模块: IC/ICIR/正占比/分年度/衰减)
```

## 为什么独立

| 痛点 | 解决 |
|------|------|
| 之前 IC 逻辑分散 5 处（validator / industry_fitness / llm eval / AI_yinzi_mc evaluator） | 统一到 `utils/ic`，口径一致 |
| 探索脚本各自手写 IC，容易漏训练/验证切分 | `ICValidator` 内置 0.7 切分 |
| 候选池手动逐条验证 | `validate_pool()` 批量排序 |
| 持续跟踪需要分年度/衰减 | `yearly_ic()` / `decay()` |

## 快速上手

```python
from utils.ic import ICValidator

# 1. 构造（future_returns: DataFrame 日期×标的, 或 ndarray T×N）
validator = ICValidator(
    future_returns=future_returns_df,   # 日收益 (T,N)
    forward_period=5,                    # 前瞻 5 日累积收益
    method='spearman',
    min_samples=10, min_days=30,         # 单日最少标的 / 最少有效天数
    train_ratio=0.7,                     # 前70%训练, 后30%验证
    ic_threshold=0.03, ir_threshold=1.0, # passes() 判定阈值
)

# 2. 单因子校验 → ICResult
res = validator.validate(factor_values, expression='cs_rank(ts_roc(CLOSE,20))')
print(res.ic_mean, res.icir, res.train_ic, res.valid_ic)
print(res.passes())          # 是否过 IC>0.03 且 IR>1

# 3. 候选池批量 → 排序 DataFrame
df = validator.validate_pool([f1, f2, f3], names=['A','B','C'], sort_by='icir')

# 4. 多期衰减曲线（跟踪信号持续性）
decay_df = validator.decay(f1, max_lookforward=20)

# 5. 分年度稳定性（跟踪年度稳健性）
yearly = validator.yearly_ic(f1)
```

## 与现有实现的关系

- 口径对齐 `factor/v5/validator.information_coefficient`（mean/std/ir/positive_ratio/t_stat）
- 多期前瞻对齐其 `[修复] 2026-05-20` 口径（N 期累积收益反向滚动）
- 手写 `_spearman_corr` 保证与 `AI_yinzi_mc/shared/evaluator` 的 ties 处理一致
- 现有 5 处实现**不删除**，新探索统一走本模块；后续可平滑迁移

## 纪律

- IC 是**检验**不是搜索目标：搜索阶段 fitness 用 signed SR（`MCTSFitnessCalculator`/`TimingFitness`），候选池产出后用本模块做 IC 过滤
- 通过线：`|IC| >= 0.03` 且 `|ICIR| >= 1.0`（对齐项目 2026-07-10 IC/IR 方法论）
- 择时侧检验样本口径：BUY 触发日的信号连续值 vs 后续 N 日收益（信号日收益法）
---

## 分组剖面与单调性（P1，2026-11-16）

### 为什么补这一块

IC 视角不能回答「各组是否单调、在哪一组断裂」。分组后检验补的就是这一行：

| 现有能力 | 能回答 | 不能回答 |
|---|---|---|
| Top-N 多头 Sharpe | 顶部组合能否赚钱 | 区分度是否贯穿整个截面 |
| IC / RankIC / ICIR | 排序与收益整体是否相关 | 各组是否单调、在哪一组断裂 |
| 顶底价差 | 首尾是否有差异 | **中间组是否有稳定梯度** |

### 快速上手

```python
from utils.ic import group_profile, group_returns, monotonicity

# 一站式：分组 + 单调性 + group_stats + yearly + 状态判定
prof = group_profile(factor_values, future_returns,
                     n_groups=5,            # None → 自适应（N<20 → UNDECIDABLE）
                     min_per_group=2,
                     min_periods=30)

prof.status                            # 'OK' / 'UNDECIDABLE'（不得当通过）
prof.n_periods                         # 实际有效期数
prof.drop_reasons                      # 丢弃原因计数（可枚举）
prof.group_returns                     # 各组逐期等权收益（G1=因子最高组）
prof.group_stats                       # 研报十分组绩效表（6 列）
prof.monotonicity.pooled_spearman      # 不取绝对值，不自动翻转
prof.monotonicity.adjacent_spreads     # 相邻组差（断裂定位）
prof.monotonicity.adjacent_nw_t        # Newey-West t（复用 utils.validate）
prof.yearly                            # 分年度（非 DatetimeIndex → None + warning）
```

### 关键口径（不可违反）

1. **G1 恒为因子最高值组**，Gn 恒为最低组 —— 不因结果自动翻转，不取绝对值美化反向因子
2. **输入收益口径**：调用方传入已对齐持有期收益；本模块**不自行 shift、不造日历、不接收 freq**
3. **自适应组数**：N≥100→10 / 50~99→8 / 30~49→5 / 20~29→4 / **N<20→UNDECIDABLE**
4. **年均期数推断**：就近归一到 12/52/252 三档；落档外记 warning。**日频不能用日历日**（500 交易日跨度 1.37 年会算成 366）
5. **信息比率**列 = 年化收益/年化波动（**不是 Grinold IR**），列名沿用研报口径
6. **月度胜率**列 = 逐期 (ret>0) 占比，列名沿用研报口径

### 八条非目标（严格不实现）

- ❌ 不新增任何 `Fitness`（含 `MonotonicityFitness` / `LongShortFitness`）
- ❌ 不把任何分组指标加入 GP/MCTS
- ❌ 不新增 `factor/v62`、`mode='long_short'`、新报告引擎
- ❌ 不实现做空/融券/保证金/含费多空回测
- ❌ 不修改 `core` 空头计费
- ❌ 不自动翻转因子方向、不取绝对值美化
- ❌ 不默认输出年化多空 SR（重叠持有期致虚高）
- ❌ 不设任何「因子通过阈值」

### 实测依据（不要违反这些数字）

- **5 组 Spearman 离散**：随机 |ρ|≥0.8 概率 13.33% ⇒ 不可当阈值
- **R² 不能区分「强非线性单调」与「随机」**：随机 p95=0.771，强凸仅 0.740
- **R² 对缩放完全不变** ⇒ 不含幅度信息，必须与 spread_mean 同时报
- **24 条冠军因子逐期单调性中位仅 45%** ⇒ period_positive_ratio 不设 0.55 硬闸门
- **单调性 ≠ 有收益**：pooled_monotonicity vs ls_sr 跨因子 Spearman 仅 +0.469

---

## core 回测接入（v3，2026-11-16 强制）

### 为什么 `group_stats` 必须走 core（不降级 pandas）

pandas 自算在 5 日持有期口径下有两个结构性错误（实测 `提示词.md` §0 结论 1）：

| 指标 | pandas 自算 | core vector | 差 |
|---|---:|---:|---:|
| G1 年化波动率 | 23.38% | **20.87%** | **−2.50 pt** ❌ |
| G1 最大回撤 | −35.25% | **−37.62%** | **−2.37 pt** ❌ |
| G1 年化收益率 | +12.74% | +12.29% | −0.45 pt |

原因：① 用「5 日持有期收益」算波动 → 丢失日间路径；② 年化系数靠猜（48.7 期/年 → 判成 52）。
**⇒ v3 起 `group_stats` 强制走 `ft2.core`（vector 内核），不再降级 pandas。**

### 为什么用 vector 而非 fast/full

`801xxx.SI` 是**行业指数**，1 手金额 7万~154万。事件驱动的 100 股整手约束在 1e6 资金下使权重严重偏离：

| 内核 | 资金 | G1 年化 | SR | 备注 |
|---|---|---:|---:|---|
| **`vector`** | 1e6 | **+15.64%** | **+0.658** | 基准 |
| `full` | 1e6 | +2.67% | +0.157 | **失真 6 倍**（6 只只买 1~2 只）|
| `full` | 1e7 | +11.90% | +0.529 | 接近但偏低 |
| `full` | 1e8 | +11.16% | +0.463 | 出现拒单 |

指数池上，**时序严谨必须**（vector 与 fast/full 一致：当日收盘调仓），**整手约束是错误执念**。
vector 不是「便宜版」—— 在可整手标的上与日频 full 的日收益相关性 0.999936、SR 差 0.0056。

### `stats_source` 字段（报告必须显示）

| 取值 | 含义 | 触发条件 |
|---|---|---|
| `'core'` | ft2.core vector 回测产出（**唯一有效值**） | 提供 assets + n_periods≥2 + 日期索引 + core 跑通 |
| `'none'` | 未产出 | `no_assets` / `insufficient_periods` / `non_datetime_index` / `core_error:xxx` |

⚠️ **v3 已移除 `'pandas'` 取值** —— 不再降级自算。`stats_reason` 给出诊断。

### 用法

```python
prof = group_profile(factor_values, future_returns,
                     n_groups=5,
                     assets=assets,                  # {symbol: DataFrame(close)}
                     rebalance_dates=None,            # None → 取 group_returns.index（显式列表）
                     initial_capital=1_000_000,
                     fee_config=None)                 # None = 无费（因子探索默认）

prof.stats_source          # 'core' / 'none'
prof.stats_reason          # 诊断信息
prof.group_stats           # core 产出（无 assets 时为 None）
```

⚠️ **不要传 `'5D'` 字符串给 rebalance**：core 的 '5D' 是 `range(4, len, 5)`（从 dates[4] 起），
与调用方 `dates[::5]`（从 dates[0] 起）交集为 0 ⇒ weight_fn 永不命中。
用显式列表保证「分组日」与「调仓日」完全同源（`_ExplicitScheduler`）。

### 顶层零引擎依赖

`utils/ic/group.py` 顶部**只允许** numpy/pandas/scipy/dataclasses/typing/logging/utils.validate。
`core.backtest.VectorBacktester` 的 import **必须在 `_group_stats_core` 函数内**。
V5 测试用 subprocess 隔离验证 `import utils.ic` 时 `sys.modules` 不含 `core`。

### 与既有模块的边界

| 模块 | 关系 |
|---|---|
| `utils/ic/validator.py` | **并列不替代**：IC 是连续相关，分组是区间形状，两者实测相关仅 0.47，应同时报 |
| `utils/validate` | **复用不修改**：`tstat_with_nw` 用于 `adjacent_nw_t` |
| `core.backtest` | **复用不修改**：`VectorBacktester`（vector 内核）产出 `group_stats`；导入仅在函数内 |
| `notebook` | **只消费**：模板读 `GroupProfile`，不重复计算 |
| `factor/v61` | **完全不动** |
| `core/` 其他模块 | **完全不动** |

### 测试

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ic/regression_test.py -q
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python utils/ic/regression_test.py
```

27 个测试覆盖 §5.2 全部 13 个合成形态场景 + 自适应组数 + 年均期数推断 + G1/Gn 方向 + 独立 monotonicity + 非日期索引降级 + **V3-V8（core 接入）7 项**。

### 规范依据

《扩展实施规范.md》（项目根目录）§3 逐函数规格 + §5 验收闸门 + §6 实测依据；
《提示词.md》v3（项目根目录）§0 三条核心结论 + §3 实现规格 + §5 验证要求 V1-V8。
