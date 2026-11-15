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

### 与既有模块的边界

| 模块 | 关系 |
|---|---|
| `utils/ic/validator.py` | **并列不替代**：IC 是连续相关，分组是区间形状，两者实测相关仅 0.47，应同时报 |
| `utils/validate` | **复用不修改**：`tstat_with_nw` 用于 `adjacent_nw_t` |
| `notebook` | **只消费**：模板读 `GroupProfile`，不重复计算 |
| `factor/v61` | **完全不动** |
| `core` | **完全不动** |

### 测试

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m pytest utils/ic/regression_test.py -q
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python utils/ic/regression_test.py
```

19 个测试覆盖 §5.2 全部 13 个合成形态场景 + 自适应组数 + 年均期数推断 + G1/Gn 方向 + 独立 monotonicity。

### 规范依据

《扩展实施规范.md》（项目根目录）§3 逐函数规格 + §5 验收闸门 + §6 实测依据。
