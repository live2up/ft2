# ft2 优化方案（v3.0）

> **初版**：2026-09-14 00:38  
> **v2**：2026-09-14 00:45（逐条回归源码 + 项目记忆核验，修正 8 处错误）  
> **v2.1**：2026-09-14 00:50（用户决策：因果检验三方法**只保留 Granger 单一实现**，见 §〇.5）  
> **v2.2**：2026-09-14 00:54（用户确认**保留跨周期因果检验** → 作为 P1·附 的"用法"而非新原语；<br>并订正"已证伪清单"适用范围：**只约束信号/特征层，诊断层不受约束** → P6 重定范围）  
> **v2.3**：2026-09-14 01:05（**P1 落地**：`granger_f` 已写入 ft2 并通过 18/18 验收；<br>新增 `stat_function` 独立分类挡在 GP 搜索池外 → §〇.6 实施记录，§九 问题 3 解决）  
> **v2.4**：2026-09-14 01:30（**P1 首个系统性应用**：9 标的量价因果检验 → 结论「价领先量」，<br>并产出 3 条方法论（RW 伪显著率 / 退化输入谱系 / 参数功效上界）→ §〇.7，完整报告 `量价因果检验报告.md`）  
> **v2.5**：2026-09-14 06:5x（**P1·GP 实测否定**：`granger_f` 不进 GP 循环任何位置 ——<br>作门禁与样本外 SR 稳健负相关（r=−0.140, p=0.005），且**旧成本论据"100x"修正为 5.1x**；<br>工具自证功效充足 → 完整报告 `因果检验在GP中的价值评估.md`，§九 问题 1 由此解决）  
> **v2.6**：2026-09-14 06:5x（**订正隔离作用范围**：`stat_function` 的"不进搜索池"**只在 GP 成立** ——<br>MCTS 函数池走 `allowed_functions`、v1 默认直扫 `FUNC_REGISTRY`（实测 93 条**含 `granger_f`**）<br>⇒ 分类体系对 MCTS 无感，登记为 §九 问题 5；并沉淀"适不适合进搜索器"的六条语义判据 → 技能）  
> **v3.0**：2026-09-14（**新增 §P★ GP v51 聚焦架构（基础核心）**，优先级高于 P0）——<br>实测出**四条泄露 + 两处静默 + 一个断点**（`func_allowlist` 只减不增 / 空集回退全池 / **math 池不受约束** / 裸默认扫全池**含 `granger_f`** / `var_allowlist` 空交集回退 / `data_vars` 绕过变量白名单 / **v51 主路径缺变量适配层**）；<br>定稿「三级逻辑树 + FocusSpec + 变量闭集自动适配」，用户拍板**不做软聚焦、取消 `var_affinity`**；<br>并清理 4 个旧名别名（`FUNC_REGISTRY` 94→90，commit `d5afdc9`，规范入 `AGENTS.md`）。<br>**§九 问题4（func_allowlist）+ 问题5（MCTS 隔离）由本架构根治**：<br>`utils/ast/constraints.py` 建立统一 `ScopeSpec` 层，GP/MCTS 从同一份声明消费，默认池自动排除 `stat_function`。  
> **v3.1**：2026-09-14（**分类体系换代落地**）：注册分类从"技术来源"（`ts_function` 等 6 类）<br>
> 改为 **8 个搜索场景分类 + `diagnostic` 隔离标记**（`trend/momentum/volatility/location/relation/stats/math/cross_section`）；<br>
> 同批：统一组语法 `weights=`（预置组/自定义组/单函数份额）、形状层两键合并为 `func`、默认池 89；<br>
> 并删除第二套分组表 `BUSINESS_GROUPS`（A 方案：单一权威 = category，方向预算走自定义组）。<br>
> 权威定义 `utils/ast/v2/registry.py`（含 `CATEGORY_TITLES`/`CATEGORY_NOTES`）；迁移见 `utils/gp/v51/升级不兼容.md` §12–13。
> **审核方式**：`utils/ast/v2/registry.py` / `dsl.py` / `functions.py` / `utils/gp/v51/{config,tree_gen,population,operators}.py` /
> `utils/ic/validator.py` / `utils/search/experiment.py` / `d2/tdx/tdx_local.py` / 各项目 memory 实测比对

---

## 〇、修订说明：初版被证伪的 8 处

| # | 初版断言 | 实测结论 | 影响 |
|:-:|:--|:--|:--|
| 1 | P0 `granger_approx` 示例代码"够用" | **统计上错误**：回归样本 n=lag=5，参数 2×lag+1=11 → n<参数、SSR_u→0、F→∞、自由度 `n-2q-1=-6` 为负 | P0 必须重写 |
| 2 | P0"无需外部库" | `scipy 1.18.1` **可用** → 可取精确 p 值；`numba 0.67.0` **可用** → 应写 `@njit` 核 | P0 可做得更好 |
| 3 | P3"状态空间模型"当作新方向 | **已证伪**：AI_zeshi `exp2/01-a-P1` 实测 Kalman(≈EWMA) 属"三族全负增量"；v41 自适应 Regime 窗口亦无突破 | P3 降级 + 加前置论证 |
| 4 | P2"多分辨率"当作新方向 | **已证伪邻近**：v41"多尺度残差"全部无突破；exp2 C 族 `ts_slope` 负增量 | P2 降级 + 加前置论证 |
| 5 | P4"在 `d2/` 层新增质量检查" | **范围写错**：`d2/tdx/tdx_local.py` 已有 `scan_minute_continuity()` / `has_gap_days`；真正的空白只在 **d2.top** | P4 收敛范围 |
| 6 | P5"新增 `ExplorationPipeline`" | **重复造轮子**：`utils/search/experiment.py` 已是**声明式实验配置层**（`build_experiment(config)`，含 CPCV fitness）；`orchestrator.py` 已是 GP↔MCTS 接力层 | P5 改为"接入" |
| 7 | 未提及能力缺口 | **遗漏最基础缺口**：`bucket` / `group_by` / `where` **完全不存在**（registry grep 空）→ 无法表达"在 regime=X 条件下关系如何" | 新增 P0' |
| 8 | 未提及 `stateful_signal` | `signals.v5` 顶层导出 `stateful_signal`，是 AI_zeshi 状态机一等公民；新原语必须在 stateful 模式下可验证 | 新增约束 |

**另修正**：原语计数 88 是"唯一函数数"，`FUNC_REGISTRY` 实际 **93 条** = 88 唯一 + 4 别名（`ts_resi`/`ts_regression_residual`/`ts_rsquare`/`ts_logret`）+ 1 宏（`beta`）。

### 〇.5 增补决策（2026-09-14 用户拍板）

**决策 1 · 因果检验只保留一个实现。**

三个候选方法（Granger / 传递熵 TE / 状态空间卡尔曼）**只实现 Granger**，另外两个明确不做：

| 方法 | 处置 | 理由 |
|:--|:--:|:--|
| **Granger** | ✅ **保留（P1 唯一实现）** | 判据只依赖"过去值能否改善对未来值的预测"，**无需假设函数形式、无需给连续量价离散化**；`scipy 1.18.1` 已装可取精确 p 值，`numba 0.67.0` 已装可做滚动核 → 零新增依赖 |
| 传递熵 TE / MIC | ❌ **不实现** | 必须先对连续量价**分箱离散化**，而分箱方案本身是超参 → 引入新自由度、污染"是否真有因果"的判据；且与 **P0 `bucket` 原语功能重叠**，P0 落地后可用 DSL 组合近似，不值得单列原语 |
| 状态空间 / 卡尔曼 | ❌ **不实现** | **已被本项目实测证伪**：AI_zeshi `memory/2026-09-12/exp2-01-a-P1零成本变体.md` 实测 Kalman(≈EWMA 常数增益) 属"三族全负增量"；v41 自适应 Regime 窗口亦无突破。重启它的唯一理由是"真时变 β ≠ EWMA 近似"，需先用合成数据证明二者可区分——成本高、期望低 |

**连带影响**：原 P7「状态空间模型」从实施方案中移除（条目保留为历史记录，并已在 §三"已证伪清单"登记）；`pykalman` **确定不装**（`pywt` 仅当 P6 的廉价重采样路径被证明不足时才需要）。

**决策 2 · 跨周期因果检验：保留（但降为"用法"而非原语）。**

- **保留理由**：它回答的是"量→价的因果是**日内噪声**里的、还是**周度结构**里的" —— 单周期检验答不了。属**诊断层**，不受 SR 类证伪结论约束。
- **实现方式**：**数据层非重叠重采样**（k=1/5/10）后复用 `granger_f` → **零新原语、零新依赖**。详见 §P1·附。
- **三条硬约束**：① 禁止用 DSL 内 `ts_mean(x,5)` 模拟周期（滚动重叠 → 自相关虚高、显著性被放大）；② 禁止用"显著点计数"做推断（滚动窗口重叠 → 伪重复），改看**中位数/显著比例 vs 白噪声基准**；③ 要求**多周期方向一致**，禁止挑单个显著周期报结论。
- **连带影响**：**P6 重定范围为"跨周期 / 多分辨率诊断"**，且原降级理由（v41 多尺度残差无突破）被判定为**误用**——那是信号层结论。详见 §P6。

### 〇.6 实施记录 · P1 已落地（2026-09-14 01:05，用户授权临时开放 ft2 修改）

**改动文件**

| 文件 | 改动 |
|------|------|
| `utils/ast/v2/functions.py` | 新增「模块九」：`_accum_row` / `_solve_normal_eq` / `_granger_f_core`（numba `@njit`）+ 包装 `granger_f(x, y, d=60, lag=5)`；同步修正文档计数（88→89 定义、92→94 条目） |
| `utils/ast/v2/registry.py` | `VALID_FUNC_CATEGORIES` 新增 `stat_function`；`register('granger_f', …, 'stat_function', data_args=2, param_pool=[(60,5),(120,5),(60,10),(120,10)])` |
| `utils/ast/v2/__init__.py` | 层说明计数 92 → 94 |
| `utils/ast/v2/tmp/01-a-granger_f验证.py` | 验收脚本（18 项断言） |
| `utils/ast/v2/tmp/02-a-量价因果首测.py` | 首次真实数据应用（399317） |

**关键设计决策（与初版方案的差异）**

1. **新增独立分类 `stat_function`** —— 对原提案的实质改进。
   原方案打算放进 `ts_function`，但那样会被 `gp/v51/config.get_full_default_weights()` 以权重 1.0
   收进 GP 默认搜索池（它遍历 ts/cs/ta/feature 四类）。诊断层工具**不该被随机嵌进信号树**（贵且语义错）。
   独立分类后：**DSL / ICValidator 可直接调用，GP 默认不采样**。
   ⚠️ **作用范围订正（2026-09-14）**：该隔离**只在 GP 成立**。MCTS 的函数池走
   `ActionConfig.allowed_functions`（v2 无默认值、必须显式传；v1 与 `factor.v5.MCTSEngine` 默认用
   `_get_default_functions()` —— **直扫 `FUNC_REGISTRY`**，实测 93 条**含 `granger_f`**）
   ⇒ **分类体系对 MCTS 完全无感**，需调用方手动 `get_functions_except('stat_function')`（实测 92 条）。
   更隐蔽的风险：MCTS v2 的 `change_function` 按 **arity 相同**互换函数，`granger_f` 的 arity 为 `(2,2)`
   与 `vol_ratio` 相同 ⇒ 进池后两者会被**互相替换**（检验量 ↔ 量比特征换位）。详见 §九 问题 5。
   ⚠️ **实测订正（2026-09-14）**：原写"需 `func_allowlist=['granger_f']` 显式引入"**不成立** ——
   `tree_gen._random_call` 的 `func_allowlist` 是**只减不增**的过滤器（仅在白名单与当期池有交集时收窄候选），
   池外函数拉不进来；且白名单与池**全无交集**时会 `if filtered:` 落空 → **静默回退全池搜索**。
   要在 GP 内使用 stat_function，目前唯一路径是 `TreeGenConfig(ts_weights={}, func_allowlist={'granger_f'})`
   （实测 194/400 命中），代价是放弃全部 ts_function。根治需改 `_random_call` 候选构造语义（见 §九 问题 4）。
   → **§九 问题 3 由此解决**：ft2 接受"统计检验类"原语，但用独立分类把它挡在搜索池外。
2.5. **⚠️ v3.0 架构升级（2026-09-14 commit `31f80b6`）—— 上述所有隔离问题由架构根治**：
   `utils/ast/constraints.py` 建立统一 `ScopeSpec` 层，GP/MCTS 从同一份声明消费：
   - **问题4**（func_allowlist 只减不增）：由 `FocusSpec` 取代（`func_focus` 显式集合 + 空集报错）
   - **问题5**（MCTS 默认池含诊断类）：`resolve_scope()` 的 `auto_narrow` 语义自动剔除 `stat_function`，
     MCTS v1/v2 的 `ActionConfig` 新增同源声明字段（`category_weights`/`func_weights`/`var_allowlist`）
   - **MCTS v1 `_get_default_functions()` 的局部修复** 被架构取代（仍然保留但不再关键）
   - 双引擎一致性验证：`_dual_engine_scope_test` 确认「GP 池 == v1 集合 == v2 集合」
   详见 §P★（GP v51 聚焦架构）。
2. **不需要 `_rolling_xy`** —— 初版预判要新写双变量滚动器。实际改为**滑动累加正规方程**：
   受限模型 = 非受限设计矩阵的左上 `(p+1)×(p+1)` 子块，一份累加同时服务两模型
   （复杂度 O(T·(2p+1)²) 而非 O(T·d·(2p+1)²)）。
3. **两模型共用样本**（common sample）：有效性按「y[t] 与两族滞后全非 NaN」一次判定，避免两模型样本不同导致 SSR 不可比。
4. **`scipy.stats.f.sf` 惰性导入**（statsmodels 未装）；scipy 首导 ~0.8s/进程，一次性。

**实测结果**

| 验证项 | 结果 |
|:--|:--|
| 注册 | `FUNC_REGISTRY` 93 → **94**；category = `stat_function`；**GP** 默认权重池**不含**它<br>**MCTS v1/v2** 默认池经 `ScopeSpec` 自动排除诊断类（v3.0 架构保证）|
| 预热 | 前 59 点 NaN（= d-1）✓ |
| 合成因果（y 由 x 的 3 日前值驱动） | x→y 中位 **-log10(p)=14.92**；y→x 中位 **0.21** → 方向完全可区分 |
| 白噪声负控（20 次独立试验） | P(p<0.05)=**0.046**、P(p<0.01)=**0.0088**、中位 F=**0.855** → 校准良好 |
| DSL 集成 | `granger_f(VOLUME,CLOSE,60,5) > 2` 及与 `ts_corr` 复合均可求值 |
| 性能（T=1750, d=60, p=5） | 稳态 **2.2 ms/次**（首次调用额外 ~0.85s 是 scipy.stats 导入，非 JIT） |
| 验收总表 | **18 / 18 PASS** |

**首次真实应用（399317.SZ 日线, 1750 bar）—— 结论与直觉相反**

| 方向 | 中位 -log10(p) | p<0.05 占比 |
|:--|--:|--:|
| VOLUME → CLOSE | 0.415 | 7.3% |
| **CLOSE → VOLUME** | **1.200** | **46.4%** |
| AMOUNT → CLOSE | 0.369 | 4.8% |
| **CLOSE → AMOUNT** | **1.228** | **47.6%** |
| 白噪声基准（同日频同长度） | 0.314 | 4.7% |

- **399317 日线上是「价在量先」（CLOSE → VOLUME 强因果），不是「量在价先」**；
  量→价方向与白噪声基准不可区分（7.3% vs 4.7%）。
- **周频(k=5) / 双周频(k=10) 下两个方向都掉回基准附近** → 该因果是**日频尺度现象**。
- **⚠️ 跨周期实证副产品**：周频白噪声基准的 p<0.05 占比 = **7.5%**（名义 5%）→ 粗分辨率下检验偏松
  ⇒ **判读必须用当期白噪声基准，不能直接套 5% 名义值**。这正是 §P1·附 第 2 条"禁止数显著点、必须对照基准"的实证依据。

---

### 〇.7 首个系统性应用 · 量价因果检验（2026-09-14）

> 完整报告：**`ft2/量价因果检验报告.md`**；脚本 `tmp/03-{a,b,c,d}-*.py`（系统检验 / 量级反驳 / 功效曲线 / 窗口稳健性）。
> 样本：9 标的 × 2019-07~2026-09 日线。

**主结论：A 股日线是「价领先量」，不是「量领先价」。**

| 口径（d=250, p=5, 最高功效） | 量 → 价 | 价 → 量 |
|:--|--:|--:|
| 9 标的中位 -log10(p) | **0.366**（基准 0.327） | **2.744** |
| 达到 p<0.05 的标的数 | **0 / 9** | **7 / 9** |
| 方向不对称 Δ 为负的标的数 | **9 / 9** | — |

- **平稳化对照**：水平值与对数差分口径结论一致 → 首测（§〇.6）的"价在量先"**不是伪回归**。
- **跨周期**：价→量在周频大幅衰减（0.916→0.492），量→价在所有尺度贴基准 → 属**日频现象**。
- **分年度**：8 年 Δ 全部为负，无一年反转。
- **横截面旁证**：跟风强的品种（中证1000 价→量 4.708、创业板 1.935）远强于机构主导品种（沪深300 0.617、银行 0.670）→ 支持"价→量 = 反馈交易"的机制解释。

**三条方法论副产品（已回写源码与技能）**

1. **非平稳口径伪显著率可量化**：独立随机游走对做水平值 Granger → **9.35%**（名义 5%），差分后恢复 4.88%。
   → 已补入 `granger_f` docstring。
2. **`granger_f` 静默退化边界**：`x` 恰为 `y` 滞后 k 位且 `k<p` → 设计矩阵**精确重复列** → 全窗口 NaN
   （实测 p=5 时 k=1..4 全 NaN，k≥5 正常）。已作为 docstring 的 NaN 来源第 ④ 条；
   并升级技能 `ft2-add-primitive` 验收协议 —— 新增 **#6「退化输入谱系」**必查项。
3. **默认参数功效不足**：合成功效曲线给出 MDE —— `d=60 → β≈0.32`（10% 解释力）/ `d=120 → 0.20` / `d=250 → 0.13`。
   **"不显著"类结论必须配功效上界**，否则无法区分"真无因果"与"检不出"。
   已补入 docstring 参数选择段；技能新增"参数默认值必须做功效论证"。
   → 本次据此把主检验口径从 d=60 提到 d=250，才使"量→价无因果"（上界 β<0.13）立得住。

**下游跳板（指向 P0）**：既然「价→量」强烈成立，有价值的问题不是"量能否领先预测价"，
而是 **"价格动完之后，量的响应模式（价涨量增 vs 价涨量缩）说明什么"** —— 这是**条件关系**，
正是 **P0（`bucket` / `group_agg`）**要打开的表达空间。本检验为 P0 提供了明确机制依据。

**⚠️ 未决边界（勿越界解读）**：线性 Granger / 日线 / 指数-行业层面 / 单一时期；
「量对量级（|RET|）也无信息」一条**证据力不足**（阳性对照失效，见报告 §四），只能说"未检出"。

---

## 一、架构优势（校正版）

| 优势 | 实测依据 |
|------|----------|
| **DSL + AST 白名单** | `dsl.py:_check_node_safety` 三层校验；禁 `ast.Attribute`/`ast.Subscript`/`ast.Lambda`/循环/import |
| **原语热插拔** | `registry.register_function()` / `register_macro()`；宏走独立 `_MACRO_NAMESPACE`，不污染原语模块 |
| **三模式回测** | fast ~25ms / vector ~25ms / full ~3s（实测，单品种择时） |
| **状态机一等公民** | `from signals.v5 import stateful_signal` — BUY/SELL 解耦 + T_STOP |
| **搜索双引擎同契约** | GP v51 与 MCTS v2 共用 `evaluator(tree)->ndarray` + `fitness.compute(values)->float`（无效必返 `-999.0`）→ **同一 fitness 可双注入** |
| **声明式实验配置** | `utils/search/experiment.py::build_experiment(config)`，config 可序列化；已内置 `cpcv` fitness（n_splits/purge/std_weight） |
| **GP↔MCTS 接力** | `utils/search/orchestrator.py::Relay`，共享 `ExpressionArchive` + lineage 谱系 |
| **统一 IC 出口** | `utils/ic/ICValidator`：`validate` / `validate_pool` / `decay` / `yearly_ic`，零引擎依赖，已用 scipy |
| **回测三模式 + 期货** | `core/engine.py` full/fast/vector；`register_contract()` 支持期货多空 |

### 组件关系（校正版）

```
d2/ (数据)                core/ (引擎)             signals.v5 / factor.v61 (评估硬件)
d2.top  ─┐                Engine                  信号: Expression → SigEngine
tushare ─┼─→ DataFrame ──→  ├ full:  AccountMgr   │      + stateful_signal  ★
ifind   ─┤   add_data()    ├ fast:  FastAccount   │      + Expression.rank_panel
tdx     ─┘                └ vector: 矩阵          └因子: FactorExpression → FacEngine
   ↑ 缺口检查仅 tdx 有                        ↓
                                             utils/ic (ICValidator 后检验)
                                                    ↓
                          utils/search (编排，非算法)
                          experiment.build_experiment ← 声明式装配
                          orchestrator.Relay         ← GP↔MCTS 接力
                                    ↓
                          utils/gp/v51 · utils/mcts/v2 (算法)
                          【共享契约】evaluator + fitness
                                    ↓
                          notebook/ → HTML
```

---

## 二、摩擦点（校正版）

| # | 摩擦点 | 实测依据 |
|:-:|--------|----------|
| 1 | **条件关系无法表达**：无 `bucket`/`group_by`/`where`，仅能用比较符产 0/1 + 乘法模拟掩码 | registry.py grep 空；§4 硬约束 |
| 2 | **只能测相关不能测方向**：`ts_corr`/`ts_cov` 有，因果类无 | registry 93 条无因果原语 |
| 3 | **d2.top 无缺口体检**：1090 天缺口曾静默拼接；tdx 侧有检查但 top 侧无 | `tdx_local.py` vs `d2/top/kline.py` |
| 4 | **IC 与 SR 口径错配无诊断出口**：连续信号 IC 为负、持仓序列 IC=+0.1322，但框架无内置"持仓序列 IC"原语 | AI_zeshi exp2 P1 |
| 5 | **候选池无冗余去重**：`ICValidator.validate_pool` 只排序，无相关矩阵去重、无 LASSO | validator.py 无相关方法 |
| 6 | **数据源单一**：OHLCV 日线已到天花板（v34 WF=2.11），突破需换源 | 内部事实底座 §6 |
| 7 | **signals/factor 双范式** | v5/v6 各自 Evaluate 入口，底层同用 ast.v2 |

---

## 三、前置事实：已证伪 / 已存在清单（★ 防止重复投入）

**已证伪（不要从零重做）**：

| 方向 | 结论 | 出处 |
|------|------|------|
| 自适应 Regime 窗口 | 无突破 | v41 四方向 |
| 多尺度残差 | 无突破 | v41 |
| Kalman（EWMA 近似） | 三族全负增量 | AI_zeshi exp2/01-a-P1 |
| 趋势斜率 / 变点窗口差分 | 负增量（B/C 族） | 同上 |
| PySR 符号回归 | 2026-09-10 拍板退场 | 内部事实底座 §8 |
| 因子切割论 | 已排除 | request.md |
| **Granger 作 GP 门禁 / fitness 分量** | **与样本外 SR 稳健负相关**（r=−0.140, p=0.005; 偏相关 −0.13，三种子全负）→ 会反向筛选 | `因果检验在GP中的价值评估.md`（2026-09-14） |
| **Granger 进 GP 表达式池** | 语义错配；成本论据（旧称 100x）**已修正为 5.1x**，即成本不是理由 | 同上 |

**已存在（不要重复造）**：

| 能力 | 位置 |
|------|------|
| 声明式实验配置 / CPCV 适应度 | `utils/search/experiment.py` |
| GP↔MCTS 接力编排 | `utils/search/orchestrator.py` |
| 缺口检查（分钟级） | `d2/tdx/tdx_local.py::scan_minute_continuity` |
| 状态机信号 | `signals.v5.stateful_signal` |
| IC 后检验 | `utils/ic/ICValidator` |
| **因果检验（有向）** | `utils/ast/v2/functions.py::granger_f`（`stat_function` 分类，2026-09-14 落地） |

> **推论**：初版把 P2/P3 当新方向、把 P5 当空白，都是没读记忆库导致的。**任何新方向提案必须先跑一遍"已证伪清单"**。

> **⚠️ 适用范围（2026-09-14 补，重要）**：本清单约束的是**信号 / 特征层**提案 —— 那类结论的判据是"能不能提高 SR"。
> **诊断 / 检验层工具不受其约束**：它们不产生信号、不要求改善 SR，只需**正确描述数据**。
> 例：v41"多尺度残差"证伪的是"多尺度**作特征**无效"，**不能**据此否定"跨周期**诊断**量价因果关系"。
> → 据此刻度复核 **P6**（原降级理由属误用，已重定范围）。
> 同理，P1 因果原语、P3 持仓序列 IC 均属诊断层 —— 它们**不受 SR 类证伪结论约束**。

---

## 四、优化方案（优先级重排）

### P★ — GP v51 聚焦架构（基础核心，优先级高于 P0）

> **定位**：**概率聚焦 = 搜索空间的定义**。它决定两件事：GP 能搜出什么（能力），以及实验结论能归因到什么（可解释性）。
> `func_allowlist` 的缺陷只是表象；根因是 **"集合（哪些可能）"与"分布（多频繁）"被拆成互相干扰的字段** + **变量适配层缺失**。
> **实测脚本**：`tmp/_gp_focus_audit.py`（8 变体）· `tmp/_gp_v51_scope.py`（范围审计）· `tmp/_gp_v51_var_adapt.py`（变量适配）· `tmp/_gp_v51_catalog.py`（分类清单）

#### P★.1 实测：四条泄露 + 两处静默 + 一个断点

| # | 场景 | 期望 | 实测 | 性质 |
|:-:|:--|:--|:--|:--|
| L1 | 裸 `TreeGenConfig(group_weights=默认)`（`ts_weights` 默认 None） | 仅可搜索函数 | **扫全 `FUNC_REGISTRY` 90 个，含 `granger_f`** | 隔离在 GP 默认路径即失效 |
| L2 | `func_allowlist={'granger_f'}` | 诊断类不可进 | 只出现 `granger_f` | 白名单可绕过隔离 |
| L3 | 全池 + `allowlist={'ts_mean','ts_std'}` | 2 个函数 | **22 个**（`abs/cos/exp/log/max/min/sigmoid/sqrt/tanh/gauss…` 仍在） | **math 池完全不受 allowlist 约束** |
| L4 | 全池 + `allowlist={'granger_f'}`（空交集） | 报错 | **87 个 = 全池** | 静默回退 |
| V1 | `var_weights={'CLOSE'}` + `var_allowlist={'AMOUNT'}` | 仅 AMOUNT | AMOUNT+CLOSE+HIGH+LOW+VOLUME | 静默回退 |
| V2 | `var_allowlist={'AMOUNT'}`（单独） | 仅 AMOUNT | AMOUNT+HIGH+LOW+CLOSE+VOLUME | `data_vars` 注入绕过白名单 |

**根因三条**：

1. **两池分离** —— `_grow_tree` 里函数类只有 `ts_function` / `math_function` 两个 group 键，而 `cs/ta/feature/signal` 四类**全部混装进 `ts_weights`** ⇒ 分类粒度实际只有 **2 类**（非 math 70 : math 19）⇒ **math 单函数中选概率 0.75% vs 非 math 0.41%（1.8 倍优待）**。
2. **集合与概率耦合** —— `weights` 同时是候选集与分布 ⇒ 无法表达"就这几个函数、按 3:1"。
3. **变量适配层缺失** —— `_filter_funcs_by_var_scope` 在 v51 只在"探索通道 / 变异替换子树"被调用，**主路径 `_random_tree` 没有**。（MCTS v1 有正确范式：`ActionConfig.__post_init__` + `auto_filter_funcs=True` 默认开启）

#### P★.2 三级逻辑树（定稿）

```
【L0 事实层】FUNC_REGISTRY 90 条目
       ├─ math 18 ├─ stats 14 ├─ trend 13 ├─ relation 12 ├─ volatility 9
       ├─ location 9 ├─ momentum 8 ├─ cross_section 6  ─→ 默认池 ..... 89（等权）
       └─ diagnostic 1 ─→ 硬黑名单（不进任何搜索池）
```
> **[修订 v3.1 · 2026-09-14]** L0 事实层已换代：分类 = **8 个搜索场景分类 + diagnostic**
> （旧技术来源六类作废）；两池（`ts_weights`/`math_weights`）已合并（v51 侧 `math_weights` 恒空，
> 统一池 = `func_weights`）；"五类混装"这一根因随之消失。下方 L1–L4 的设计结论不变。

【L1 变量声明层】var_focus
       ├─ default = 0    → 闭集（定义域）→ 触发 L2 适配     ★ 定稿路径
       └─ default > 0    → 开集（偏置）→ 不触发         ⚠️ 仅探索期粗筛

【L2 函数池适配层】自动 · 硬边界                      ★ 现状主路径缺失
       判据 f.data_vars ⊆ 声明变量
       剔除 7 个自带变量原语：atr atr_sma adx cci natr(需 HLC) · vol_ratio(C+V) · amt_ratio(AMOUNT)
       （单变量场景实测：保留 82 / 剔除 7；HLC 场景保留 87 / 剔除 2）

【L3 概率聚焦层】用户显式
       ② 分类概率  category_focus   ① 分类内原语概率 primitives
          ├ 未给 → 默认 2 类            ├ 未给该分类 → 该分类内全等权（自动适配）
          └ 给了 → 未列出分类 = 0        └ 给了 → 只列出的原语（strict）
                                          └ 与 L2 冲突 → 启动期报错

【L4 采样层】逐位置独立 · 无记忆
       P(f) = W_func × [W_cat/ΣW_cat] × [w_f/Σw_cat(f)]
       组合空间 ≈ m^(函数位置数)；m ≥ 5 近乎无损，m = 1 才真退化
```

#### P★.3 配置形态：FocusSpec（一个抽象同时覆盖"集合"与"分布"）

```
FocusSpec: items = {name: weight}  +  default: float
  default = 0  → 闭集：未列出 = 排除（= 原 allowlist 语义 + 权重能力）
  default > 0  → 开集：未列出按 default 参与
```

| 现状字段（7 个） | 终态字段（3 个 + default） | 说明 |
|:--|:--|:--|
| `group_weights` + `mode` | `shape_focus`（+ `mode` 预设短路） | 形状层概率 |
| `ts_weights` / `math_weights` | `func_focus.categories` | 分类概率（不再隐式 2 类） |
| `func_allowlist` | `func_focus.primitives` + `default=0` | 无需独立字段 |
| `var_weights` / `var_allowlist` | `var_focus`（`default` 决定软/硬） | 二者本是同一维度的两种强度 |

```python
# 目标用法（单变量 / 少数变量 → 指定算法范围）
TreeGenConfig(
    var_focus   = {'HIGH': 1.0},                    # 闭集 ⇒ 自动剔除 7 个多变量原语
    func_focus  = {'categories':  {'ta': 30, 'ts': 20},        # 分类概率（未列出=0）
                   'primitives':  {'ta': {'natr': 3, 'atr': 1}}},  # 分类内 strict；'ts' 未给 ⇒ 自动等权
    shape_focus = {'func': 45, 'comparison': 15, 'logic': 13,
                   'binary_op': 13, 'unary_op': 9, 'ternary': 5},
)
```

**用户两条聚焦诉求的落地**：① "分类概率 + 自动适配分类的函数" ⇒ `categories` 给权重、该分类内自动等权；② "显式列出分类下的原语、按显式概率" ⇒ `primitives` 出现即 strict。

#### P★.4 四条铁律

| # | 铁律 | 说明 |
|:-:|:--|:--|
| 1 | **闭集才可控** | `default=0` 触发 L2 适配 ⇒ 表达式的变量分布 100% 由声明决定；想"压低但保留"就把低频变量**显式**列小权重，不用 `default` 隐式兜底。**不做软聚焦 / 不做 `var_affinity`**（用户 2026-09-14 拍板） |
| 2 | **显式 > 默认** | 任一层给出显式值后，未列出项 = `default`，**不回落引擎默认**；默认值必须打日志 |
| 3 | **冲突必报错** | 聚焦原语被 L2 剔除（如 `{HIGH}` + 聚焦 `natr`）、未注册名、空集 → 启动期 `ValueError`，附缺哪些变量 |
| 4 | **范围可验证** | `describe_scope(cfg)` 输出实际生效范围 + 采样变量频率核验（设定 vs 实测），杜绝静默失效 |

#### P★.5 改造清单（分三步，可独立验收）

**第一步 · 机制补全（不含新字段，风险最低）**
1. `TreeGenConfig.__post_init__` 加 L2 适配（照抄 MCTS v1 `auto_filter_funcs` 范式）：`var_allowlist` 非空 → 按 `data_vars ⊆ allowlist` 过滤 `ts_weights`/`math_weights`
2. 新增 `utils/gp/v51/scope.py`：`resolve_scope(cfg)`（单一路径解析候选池，含黑名单优先、空集报错）+ `describe_scope(cfg, n_samples)`
3. 三条注入路径统一走 `resolve_scope`（主路径 / 探索通道 / 变异替换子树）

**第二步 · 聚焦字段**
4. `config.py` 加 `FocusSpec` + `shape_focus` / `func_focus` / `var_focus`；旧字段在 `__post_init__` **归一化**为新字段（对外只读新字段，标 legacy）
5. `tree_gen.py`：`_grow_tree` 的 func 分支拆"分类 → 原语"两级；`_random_call` 从合并池采样（消除两池分离与 math 优待）
6. 启动校验：未注册分类/原语名、聚焦与 L2 冲突、全零权重

**第三步 · 收尾**
7. `describe_scope` 纳入 GP 实验标准动作（实验前打印范围摘要）
8. 旧字段硬删除（待外部脚本迁移完成；符合 `AGENTS.md`"不留别名"原则）

#### P★.6 验收标准（可量化）

| 项 | 方法 | 标准 |
|:--|:--|:--|
| 机制验证 | 复跑 8 变体（`_gp_focus_audit.py`） | L1–L4/V1/V2 **全部符合期望**（含"裸默认不含 `granger_f`"、"空集报错"、"`allowlist` 严格生效"） |
| 变量适配 | 单变量 / HLC / 量价额 三场景 | 剔除 7 / 2 / 5，且"保留中自带变量型 = 无"（该场景下） |
| 变量频率 | 采样 500 棵树 | 设定 vs 实测偏差 **≤ ±10%**（闭集场景）；开集场景**必须给出偏差警告** |
| 冲突报错 | 3 类冲突各 1 例 | 报错信息含缺失变量清单 |
| 全链路 | 窄聚焦跑完整 GP（1000 评估） | 无异常、无 NaN 污染、**全体个体函数集 ⊆ 声明集**（种子除外，需记录） |
| 兼容 | legacy 配置归一化后跑基线 | 与旧版结果一致（回归） |

#### P★.7 研究计划：聚焦宽度 vs 搜索能力（"重点研究"落地）

| 实验 | 内容 | 回答 |
|:--|:--|:--|
| **E1** | 窄聚焦 + 完整 GP，收集全体个体 → 断言函数集 ⊆ 声明集 | 机制是否真的闭合 |
| **E2** | 聚焦宽度 3 / 8 / 15 / 30 / 全池 × 3 种子 × 同预算，比 best fitness 分布 + 收敛代数 | **"多严才不伤效果"**（理论预期：m ≥ 5 近乎无损，m = 1 退化） |
| **E3** | 同预算下：`func_focus` 严格 vs 无聚焦，比样本外 SR | 聚焦是否**提升**泛化（不只是不伤） |

> **与 P0/P1 的关系**：P★ 是"搜索空间的定义"，P0（条件关系原语）是"空间里的新算子"，P1（因果检验）是"空间外的人工诊断工具"。**P★ 先行**——它决定后续所有实验的可解释性。

#### P★.8 实施记录（2026-09-14，契约7 + GP v51 + MCTS 集合档）

| 交付 | 内容 | 验收 |
|:--|:--|:--|
| **契约 7 规范** | `utils/search/规范架构.md` §8（8.1–8.9）：三不变量 / 两层数据模型 / 两形态与混用 / 两档同构 / **原则 V** / 解析链 / 引擎能力矩阵 / 双道闸 / 报告与版本演进 | 编号自洽（8.x / 9.x / 10.x） |
| **范围语义实现** | `utils/ast/constraints.py`「范围语义」段：`PrimitiveScope` / `CategoryScope` / `ScopeSpec` / `ResolvedScope` + `resolve_scope` / `describe_scope` / `flatten_functions` / `to_syntax_constraint` / `non_searchable_functions`（零引擎依赖，注册表惰性注入） | `tmp/_scope_selftest.py` **26/26** |
| **GP 默认值安全化** | 默认池 = 6 个可搜索分类并集（不含诊断类）；**删除全池兜底**；`__post_init__` 启动校验（未注册名 / 白名单无可用项 / 未注册变量名）；顺带修 `group_weights=None` 裸默认崩溃 | `tmp/_gp_default_safe_check.py` **15/15** |
| **GP 两级采样** | `chosen` **分类路由**（分类 → 细分原语），消除"两池合一"——math 单函数 1.8 倍优待 → **1.00**；legacy 归一化（显式池=扁平式 / 默认池=分层式）；`_random_variable` 尊重变量闭集 | `tmp/_gp_two_layer_check.py` **11/11** |
| **GP 验证侧双道闸** | 引擎自动注入 `SyntaxConstraint`；种子/motif 越界记录（`_scope_outside` → archive meta）；**修既有缺陷**：`_constraint_check` 原把字符串传给期望 AST 的检查器（启用约束即杀全种群） | 同上 T4.1–T4.5 |
| **MCTS 集合档** | `ActionConfig.from_scope(resolved)`：展平候选 + 变量集透传 + 排序可复现；权重未被消费时记日志（契约7 §8.7） | `tmp/_mcts_scope_check.py` **6/6**（119 节点子集断言） |
| **自检常驻** | `tmp/_gp_focus_audit.py` 升级为**断言版**；`tmp/_scope_freq_check.py` 频率核验（分类比值 设定 1.50 / 实测 **1.56**） | 全绿 |

**本次顺带修复的既有缺陷**：① `SyntaxConstraint.check` 把**空集合**当"不限制"（静默放行一切，与"空范围=禁止一切"冲突）；② `population._constraint_check` 传字符串给期望 AST 的检查器；③ `TreeGenConfig` 裸默认崩溃（`group_weights=None`）。

**未实施（留待后续）**：MCTS 概率聚焦（`structural_prior` 扩展点，见契约7 §8.7 注）；legacy 字段的最终删除（待外部脚本迁移完成）。

---

### P0 — 条件关系原语（新增，最高优先）

| 项 | 内容 |
|----|------|
| **问题** | 无 `bucket`/`group_by`/`where` → 无法表达"在 regime=X 时量价关系如何"这类**条件关系**，而这正是"判断数据之间关系"的核心句式 |
| **方案** | 注册 3 个原语，全部用纯 numpy + numba，无外部依赖 |
| **实现** | ① `bucket(x, q)` — 截面/时序分位分箱，返回 0..k-1 箱号<br>② `group_agg(x, g, k, mode)` — 按箱号聚合（mean/std/count），`mode` 用 param_pool 枚举<br>③ 可选 `where(cond, x, y)` — 目前靠三元式已可表达，优先级低 |
| **约束** | 必须满 `_check_param_arity`：`data_args` + `param_pool` 对齐签名；用 `_rolling` 风格写 `@njit` 核 |
| **收益** | 打开"条件关系"整类假设空间；成本 1~2 天 |

```python
# 目标用法（DSL 侧）：
"ts_corr(CLOSE, VOLUME, 20) if bucket(AMOUNT, 0.8) >= 2 else 0"
#   → 只在"成交额处于高分位"时保留量价相关，否则置 0
```

---

### P1 — 因果检验原语（只保留 Granger 单一实现）✅ **已实施 2026-09-14**

> 落地情况见 **§〇.6 实施记录**；API = `granger_f(x, y, d=60, lag=5) → -log10(p)`。
> 验收 18/18 PASS。以下为设计方案（保留作对照）。

| 项 | 内容 |
|----|------|
| **问题** | 有相关（`ts_corr`）无方向 → 无法区分"量驱动价"与"同期共振" |
| **实现唯一性** | 因果族**只写 `granger_f` 一个原语**；传递熵 / 卡尔曼**不实现**（见 §〇.5 决策）→ 代码量与维护面收敛到一个函数 |
| **方案** | 注册 `granger_f(x, y, w, lag)`：滚动窗口内做受限/非受限 OLS，返回 `-log10(p)` 序列 |
| **实现要点** | ① **滚动窗口 w=60，滞后 p=5**（初版用 n=lag 是错的：n<参数数）<br>② 受限模型 k_r=p+1，非受限 k_u=2p+1，`n = w - p`，`df2 = n - k_u = w-3p-1`（w=60,p=5 → df2=44 ✓）<br>③ `F = ((SSR_r-SSR_u)/p)/(SSR_u/df2)`，精确 p 值用 `scipy.stats.f.sf(F, p, df2)`（**scipy 已装**）<br>④ numba `@njit` 核（GP 会调用数千次，纯 Python 必爆）<br>⑤ **必须新写 `_rolling_xy`**：现有 `_rolling(x,w,func,*a)` 只切单数组，传不进对齐的第二个窗口<br>⑥ 前 w-1 返回 NaN，与 `ts_zscore` 预热约定一致 |
| **注册** | `register_function('granger_f', ..., data_args=2, param_pool=[(60, 5)])` — **必须显式给 param_pool**，否则 `_check_param_arity` 抛 ValueError |
| **线程纪律** | 脚本顶部注册（阶段1），**禁止 GP 运行中注册**（`registry.py` 阶段约定） |
| **前置** | 无；scipy/numba 均已就绪 |

```python
# 目标用法：
"granger_f(VOLUME, CLOSE, 60, 5) > 2"          # 等价 p < 0.01：量→价 有因果
"granger_f(VOLUME,CLOSE,60,5) > 2 and ts_corr(VOLUME,CLOSE,20) > 0.5"   # 因果+相关双确认
```

#### P1·附 — 跨周期因果检验（2026-09-14 用户确认保留）

**结论：保留，但它不是一个新原语** —— 它是 `granger_f` 的**调用约定**，实现路径在**数据层重采样**，不在 DSL 内。
即：零新增原语、零新增依赖。

| 项 | 内容 |
|----|------|
| **做法** | 先把 OHLCV 按 k 日做**非重叠重采样**成 bar（周频 k=5 / 半月 k=10 / 月频 k=20），再对 bar 序列跑 `granger_f(x_k, y_k, w', p')` |
| **❌ 不要这样做** | 在 DSL 内用 `ts_mean(x, 5)` 模拟"周频" —— 滚动均值让相邻 bar 互相重叠 → **自相关虚高，F 统计量显著性被系统性放大** |
| **参数换算** | 目标滞后 L 个交易日 → bar 上 `p' = max(1, round(L/k))`；窗口取满足 `df2 = w' - 3p' - 1 ≥ 20`，即 `w' ≥ 3p' + 21`。例：日频 (60,5) → df2=44；k=5 取 (30,1) → df2=26 |
| **可用性下限** | 分辨率越粗 bar 越少：本项目约 1500 交易日 → 周频 ≈300 根 / 月频 ≈75 根。**周频可用；月频扣掉 `w'` 预热后仅剩约 50 个统计点且强重叠 → 只能定性参考，不作结论依据** |
| **统计陷阱（关键）** | 即使 bar 非重叠，**滚动窗口之间仍然重叠** → 相邻 t 的检验统计量高度相关 → **禁止用"有多少个 p<0.01"做推断**（伪重复）。判据应改为：**统计量序列的中位数 / 显著比例 vs 白噪声基准**（对应 §八 负控） |
| **判据门槛** | 要求因果在 **k=1/5/10 多个周期上方向一致**（co-sign consistency），**不允许挑单个显著周期报结论** —— 多周期 = 多重检验，挑显著等于放大伪阳性 |

**为什么留**：诊断层工具不需要提高 SR，只需**正确描述数据**。跨周期能回答"量→价的因果是日内噪声里的、还是周度结构里的" —— 这是单周期检验回答不了的。

---

#### P1·GP — 与 GP 工作流的集成路径（2026-09-14 实测否定）

**结论：`granger_f` 不进 GP 循环的任何位置。** 完整报告见 `因果检验在GP中的价值评估.md`。

| 位置 | 可行性 | 依据 |
|:--|:--:|:--|
| ① 表达式原语（进搜索池） | ❌ | 语义错配：输出是检验统计量而非连续算子 |
| ② fitness 分量 / 事后门禁 | ❌ **有害** | 实测与样本外 SR **稳健负相关**（见下） |
| ③ 人工诊断（GP 循环外） | ✅ | 价值在机制理解，供人决策 |

**② 的实测（3 个 GP 种子，n=403 候选，训练/测试 2024-01 切分）**：

| 相关对 | Pearson | p |
|:--|--:|--:|
| `sr_in → sr_out`（基线） | **+0.506** | <0.0001 |
| `granger_med → sr_out` | **−0.140** | 0.0050 |
| `granger_frac → sr_out` | **−0.141** | 0.0045 |

控制 `sr_in` 后偏相关 −0.129 / −0.155 / −0.105（三种子全负）。分组单调：Granger 最低组样本外 SR 中位 **+0.488**，最高组仅 **+0.214**。

**机制**：GP 是优化器，任何进入 fitness 的统计量都会被主动利用（Goodhart）；Granger 显著性可由"精细拟合训练段滞后结构"满足 → **门禁在引导 GP 走向过拟合**。且 Granger（要求线性、需指定 lag）是 SR 的**更弱特例**，不提供 SR 之外的额外预测力。

**⚠️ 同时修正一处旧论据**：早前称 `granger_f`"比 `ts_corr` 贵 100 倍故须隔离" —— **不成立**。实测倍率仅 **5.1x**（1.98ms vs `Expression.generate` 0.39ms），进池额外开销 ~2s（p=0.05 时），可忽略。**隔离理由只有语义与有效性，不是成本。**

**工具自证**（排除"原语坏掉"）：合成真因果 `yy[t]=β·xx[t−2]+噪声`，β=0.1 → Granger 中位 0.945（基准 0.287，**7.6σ**）；β=0.5 → 14.83（169σ）。反向对照 0.282 ≈ 基准。⇒ 功效充足、方向可区分，**问题在场景适配**。

---

### P2 — d2.top 数据质量体检（收敛范围）

| 项 | 内容 |
|----|------|
| **问题** | `d2.top` 缺口静默拼接（曾缺 1090 天），年化按 `252/n` 被高估 |
| **方案** | 把 `d2/tdx/tdx_local.py` 的检查思路移植到 `d2/top/`（**不是全 d2 层**） |
| **实现** | `d2/top/quality.py::check_gap(df, max_gap_days=30)`：相邻间隔告警 + 单日收益 >30% 告警 + 量/额为 0 告警 → 返回报告 |
| **收益** | 纯 pandas，半天工作量；杜绝已知坑 |

---

### P3 — 持仓序列 IC 诊断原语（新增，直击未解矛盾）

| 项 | 内容 |
|----|------|
| **问题** | 内部事实底座 §7 的**未解矛盾**：冠军表达式核心 `RES\|NTR` 连续值 IC 为负，但 v38 SR=2.03。框架无内置诊断出口 |
| **方案** | 在 `utils/ic/` 增加 `position_ic(pos, ret)`：`corr(pos_t, ret_{t→t+1})` + `E[ret\|pos=1]−E[ret\|pos=0]`（择时溢价） |
| **依据** | AI_zeshi exp2 P1 已手工算出 **持仓序列 IC=+0.1322 / 溢价 +39.2bps**，证明这是正确口径 → 应固化为标准工具 |
| **收益** | 让"SR 高但 IC 负"的因子有正规诊断通道，而非每次都手算 |

---

### P4 — 外部数据源接入规范（战略最高，但属 d2 层）

| 项 | 内容 |
|----|------|
| **问题** | OHLCV 日线已触天花板（v34 WF=2.11，项目自述"突破需换数据源"） |
| **方案** | 定义**外部变量注入规范**：列名映射 → 时间轴对齐 → 缺口体检 → `extra_features` 注入 |
| **理由** | 现有通道（`register_variable` + `extra_features`）可用，但每次手工作业、无标准；这是**唯一被证据支持的"突破天花板"路径** |
| **边界** | 属 d2 + 项目层，不改 ft2 核心 |

---

### P5 — 候选池冗余去重（扩展 ICValidator）

| 项 | 内容 |
|----|------|
| **问题** | `validate_pool` 只排序不查冗余 → 30 个候选可能 25 个是同一因子重投影 |
| **方案** | 加 `correlation_dedup(candidates, thr=0.7)`：相关矩阵 + 贪心剔重；再加 IC 分层的**纯 numpy LASSO 近似**（坐标下降） |
| **注意** | `sklearn` **未安装** → 不能 `sklearn.linear_model.Lasso`；`statsmodels` 也未装 |
| **前置** | 无 |

---

### P6 — 跨周期 / 多分辨率诊断（2026-09-14 复核后重定范围）

| 项 | 内容 |
|----|------|
| **✅ 复核订正** | 原降级理由**用错了**：v41"多尺度残差"证伪的是"多尺度**作特征**无效"，而 P6 的用途是"分离不同尺度上的量价**关系**" = **诊断层** → **不受已证伪清单约束**（见 §三 适用范围） |
| **实施顺序** | ① **先走廉价路径**：数据层非重叠重采样 k=1/5/10 + 复用 `granger_f`（= P1·附），**零新依赖、零新原语**；<br>② 只有当廉价路径被证明"需要连续尺度谱 / 频带分离"时，才考虑引入 `pywt` 做真正的小波分解 |
| **预期** | 廉价路径大概率够用 → **`pywt` 多半不需要装** |
| **判据** | 同 P1·附：多周期方向一致，禁止挑单个显著周期 |

---

### ~~P7 — 状态空间模型~~ ❌ 已移出方案（2026-09-14 用户决策）

**不实现。** 这是因果检验三方法中的第 3 个，按 §〇.5 决策整体移出。

保留此条目仅为**防止将来重复提案**，不构成实施项：

| 项 | 内容 |
|----|------|
| **证伪依据** | AI_zeshi `exp2/01-a-P1` 实测 Kalman(EWMA 常数增益) **负增量**；v41 自适应 Regime 窗口无突破 |
| **若将来要重启** | 唯一立足点是"**真时变 β ≠ EWMA 常数增益**"，必须先写**合成数据可区分性**脚本证明二者可区分；证明不通过则永不投入 |
| **依赖** | `pykalman` 不装（已从依赖清单移除） |

---

### P8 — signals / factor 统一求值入口

| 项 | 内容 |
|----|------|
| **问题** | 单标的发现 → 截面推广要换范式 |
| **现状** | 两者底层**已共用 `utils.ast.v2`**，差异只在包装层（`Expression.generate` vs `FactorExpression.evaluate_ranked`） |
| **方案** | **✅ 已存在，无需新增**：`signals.v5.Expression.evaluate_panel(assets, align='inner')` 实测已实现（`signals/v5/expression.py:47`，多品种批量求值）→ 原"缺失"判断**订正为误判** |
| **残留差异** | 仅命名/返回类型：`evaluate_panel` 返回 DataFrame（原始信号值），factor 侧的 `evaluate_ranked` 返回截面排名面板 —— 属接口约定差异，非能力缺口 |
| **建议** | 等有真实需求时再做（现在无人抱怨） |

---

## 五、优先级矩阵（修订版）

| 优先级 | 项目 | 证据支持 | 依赖 | 层 |
|:------:|------|:--------:|------|:--:|
| **P★** | **GP v51 聚焦架构（基础核心）** | **8 变体实测 + 变量适配实测** | 无 | ft2 core |
| **P0** | 条件关系原语（bucket/group_agg） | 缺口已核验 | 无 | ft2 core |
| **P1** | 因果检验原语（granger_f）✅**已实施** | scipy/numba 就绪 + 18/18 验收 | 无 | ft2 core |
| **P2** | d2.top 缺口体检 | 已知坑 + tdx 先例 | 无 | d2 |
| **P3** | 持仓序列 IC 诊断 | exp2 P1 已验证口径 | 无 | ft2 utils |
| **P4** | 外部数据接入规范 | **天花板证据** | 无 | d2+项目 |
| **P5** | 候选池冗余去重 | validate_pool 只排序 | 无 | ft2 utils |
| **P6** | 跨周期 / 多分辨率诊断 | **复核：诊断层不受证伪约束** | 无（重采样路径） | d2+ft2 |
| **P7** | ~~状态空间~~ ❌ | **已证伪 + 用户决策移出** | — | — |
| **P8** | signals/factor 统一 | 无迫切需求 | — | ft2 重构 |

```
影响力 ↑
  P★ 聚焦架构 ●●●（基础核心：决定搜索空间的定义与实验可解释性）
  P0 条件关系 ●
  P1 因果检验 ●●
  P2 数据质量 ●●
  P4 数据源   ●●●（战略最高，但非 ft2 核心）
  P3 持仓IC   ●●
  P5 去重     ●
  P6 跨周期诊断 ●（廉价路径：重采样 + granger_f）
  ~~P7 状态空间~~ ✗（已移出方案）
              ────────────→ 实施难度
```

---

## 六、实施建议

### 6.1 第一批（纯 numpy，1 周内）

```
P0 条件关系原语  →  P1 因果检验  →  P2 d2.top 体检  →  P3 持仓序列 IC
```

四项全部零外部依赖（scipy/numba 已装），且互不阻塞。
其中 **P1·附 跨周期检验随 P1 一起交付**（只是重采样 + 同一原语的调用约定），不额外占工期。

### 6.2 第二批

```
P5 冗余去重  →  P4 外部数据接入规范（需 d2/tushare/ifind 侧配合）
```

### 6.3 第三批

```
P6 跨周期诊断
→ 走廉价路径：数据层非重叠重采样(k=1/5/10) + 复用 granger_f —— 零新依赖、零新原语
→ 仅当证明"需要连续尺度谱 / 频带分离"时，才考虑引入 pywt
（P7 状态空间已按用户决策移出，见 §〇.5）
```

### 6.4 明确不做

| 想法 | 不做原因 |
|------|----------|
| **传递熵 TE / MIC 原语** | 需分箱离散化（引入新超参）；与 P0 `bucket` 功能重叠 → 因果族只留 Granger（§〇.5） |
| **用 `ts_mean(x,k)` 模拟周期聚合** | 滚动均值让相邻 bar 重叠 → 自相关虚高、Granger 显著性被系统性放大；跨周期必须走**数据层非重叠重采样**（§P1·附） |
| **状态空间 / 卡尔曼原语** | 已实测证伪（AI_zeshi exp2/01-a-P1 负增量）；重启须先证"真时变 β ≠ EWMA"（§〇.5） |
| 新建 `ExplorationPipeline` | `utils/search/experiment.py` 已是声明式装配层 |
| 引入 statsmodels | scipy 已够（`f.sf` 取 p 值）；轻量哲学 |
| 重做 PySR | 2026-09-10 已拍板退场 |
| 大改 GP/MCTS 算法 | 瓶颈在"表达力与诊断"，不在搜索算法 |
| 继续堆原语数量 | 93 条已覆盖 WQ 时序 96%；缺的是**条件/因果**两类结构，不是数量 |

---

## 七、新增原语的技术契约（必读）

注册任何新原语前，必须满足：

| 契约 | 具体要求 | 出处 |
|------|----------|------|
| **签名一致性** | `_check_param_arity`：`data_args + len(param_pool) + len(param_ranges)` 必须落在 `[n_required, n_total]` 之间，否则注册即抛 ValueError | registry.py:124 |
| **数据参数** | 原语收到**完整 1D 数组**（不是窗口）；窗口化由函数内部自己做 | dsl.py:_eval_node |
| **标量参数** | size-1 数组会经 `_unwrap_scalar` 解包为 int/float | dsl.py:268 |
| **2D 面板** | 时序函数只接受 1D，面板经 `eval_colwise` 逐列调用；误传 2D 要抛错 | functions.py:_rolling |
| **NaN 约定** | 冷启动 NaN 保留为 NaN（不转 0），`inf→NaN`；截面算子跳过 NaN | dsl.py:493 |
| **前视防护** | 引擎**无**自动防护（实测把 T+1 涨跌当 T 日信号 → SR=15.67）→ 原语必须只读 ≤t 的数据 | 内部事实底座 §2 |
| **线程纪律** | 阶段1（启动期单线程）注册；阶段2（GP 运行中）只读，禁注册 | registry.py:352 |
| **性能** | 走 `@njit` 核（GP 调用数千次）；参考 `_ts_corr_core` 模式 | functions.py |
| **报告值域** | 交给 fitness 前建议归一到有界/可比区间，无效返 NaN | gp/v51/evaluator.py:97 |

### 可复用的现成件

| 件 | 用途 |
|----|------|
| `_rolling(x, window, func, *a, **kw)` | 单数组滚动（因果） |
| `_expanding(x, func, min_p, ...)` | 扩张窗口 |
| `register_macro(name, body, ...)` | 只需表达式组合时**优先用宏**（如 `beta` = `ts_cov/ts_std**2`），零 numpy 代码 |
| `scipy.stats.f.sf(F, df1, df2)` | 精确 p 值 |
| `ICValidator.validate_pool` | 候选池排序基础 |

> **重要提示**：`register_macro` 能覆盖的需求就**不要写原语**。宏是 DSL 短语，注册即用且天然满足所有契约。

---

## 八、验收标准

| 项 | 方法 | 标准 |
|----|------|------|
| 条件原语 | 合成双峰数据 | `bucket` 箱号分布符合预期；`group_agg` 结果手算一致 |
| 因果原语 | 合成 `x→y` 带滞后数据 | `granger_f(x,y)` 显著、`granger_f(y,x)` 不显著 |
| 因果原语（负控） | 独立白噪声 | F 统计接近 1，p 值均匀分布（伪阳性率 ≈ 5%） |
| **跨周期因果** | 合成 `x→y` 数据重采样到 k=1/5/10 | 三周期**方向一致**（co-sign）；白噪声在任何周期都无显著点 |
| d2.top 体检 | 已知缺口区间 | 检出 1090 天缺口 |
| 持仓序列 IC | v38 基线 | 复现 +0.1322（±0.005） |
| 冗余去重 | 构造 5 份同因子副本 | 5 份合并为 1 |
| 全链路 | 新原语接入 GP | GP 运行 1000 次评估无异常、无 NaN 污染 |

> **执行结果（2026-09-14）**：因果原语 3 项 + DSL 集成 + 性能 **全部通过，18/18 PASS**；
> 明细与实测数值见 **§〇.6 实施记录**。剩余项（P0/P2/P3/P5）尚未开工。

---

## 九、遗留问题（待用户决策）

> **本节反映 v3.0 架构落地后（commit `31f80b6` + `7601074`）的最终状态。**
> 核心变化：`utils/ast/constraints.py` 建立统一 `ScopeSpec` 层，
> GP 取概率档（category_weights/func_weights）/ MCTS 取集合档（var_allowlist），
> **两边从同一份声明消费，默认池自动排除 stat 诊断类。**

1. **~~因果检验的检验对象~~**：✅ **已解决（2026-09-14）** —— 本文 §P1·GP 实测确认 `granger_f` **不进 GP 循环任何位置**，
   故"原始量价序 vs 持仓序"不再是开工前置门。它降级为**人工诊断时的口径选择题**：
   问"数据之间的机制关系"→ 用原始量价序；问"策略层面的因果"→ 用持仓序列（与 AI_zeshi「持仓序列 IC = +0.1322」同源）。
2. **P4 与 P0/P1 的排期**：P4 战略价值最高但属 d2 层，是否插到第一批？
3. ~~**是否接受在 ft2 内注册"统计检验类"原语**~~ → **✅ 已解决（2026-09-14）**：
   接受，但**不复用 `ts_function` 分类**，而是新增独立分类 `stat_function`
   —— 该分类不在 GP 默认权重池的遍历范围内，故**可被 DSL/ICValidator 直接调用，但不会被 GP 随机采样**。
   **v3.0 升级**：默认池安全化由 `ScopeSpec` 架构内建保证（两边都排除 stat），
   不再依赖"分类不在权重池遍历范围"这一间接机制。
4. ~~**是否修 `tree_gen._random_call` 的 `func_allowlist` 语义**~~ → **✅ 已由 §P★ 架构取代（2026-09-14）**：
   原缺陷（只减不增 + 无交集静默回退全池）由 `FocusSpec` 取代：
   - `func_focus`（FocusSpec）= 显式集合 + 空集报错 + 黑名单优先
   - `var_focus`（合并 `var_weights`/`var_allowlist`）= `default` 决定闭集/开集
   - 实施见 §P★.5，验收见 §P★.6
   - 回归验证：6 项常驻自检 + 双引擎一致性 6 项（GP 池 == v1 集合 == v2 集合）
5. ~~**MCTS 侧不受分类隔离保护**~~ → **✅ 已由 §P★ 架构根治（2026-09-14）**：
   **旧状态**（v2.6）：MCTS v1 `_get_default_functions()` 直扫 `FUNC_REGISTRY`（含 `granger_f`）。
   **v3.0 架构**：`ActionConfig`（v1/v2）新增与 GP 同源的声明字段（`category_weights`/`func_weights`/`var_allowlist`），
   统一经 `utils/ast/constraints.py` 的 `resolve_scope()` 解析 →
   **默认池安全化是架构内建的**（`auto_narrow` 语义自动剔除 `stat_function`），
   不再依赖 `_get_default_functions()` 的局部修复。
   - MCTS v1/v2 现在有 `from_scope()` 方法，与 GP 共享同一份 `ScopeSpec` 声明
   - `_filter_funcs_by_vars` 移入公共层（`narrow_by_variables`），消除引擎私有实现
   影响面：MCTS 消费端 → **架构级根治**。

---

*本方案由源码逐条核验产出（当前 v3.0）。§九 遗留问题已由 §P★ 聚焦架构（`utils/ast/constraints.py` + `ScopeSpec`）根治。后续提案请先对照 §三"已证伪/已存在清单"，并确认未与 §〇.5 决策冲突。*
