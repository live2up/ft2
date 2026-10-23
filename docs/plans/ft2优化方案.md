# ft2 优化方案（v4.1 · 2026-10-23）

> **本文件只保留"当前有效"内容**：现状实测 + 防重复投入清单 + 未决待办 + 排期。
>
> **历史已归档**
> - `docs/archive/ft2优化方案_v4.0_全文归档_20261023.md`
>   —— v1–v3.1 全部沿革、ast v2 / gp v51 / mcts v1-v2 时代的实施记录、
>   §P★ GP v51 聚焦架构、P1 因果检验全过程（§〇.6/〇.7/P1·GP）、§九 遗留问题。
> - `docs/archive/优化记录_202609-202610_归档.md`
>   —— 原根目录 `优化记录.md`（3 条：2 条 ast v2 时代已过期，1 条诊断原语基线仍有效，
>   其契约在 `utils/ast/v4/regression_test.py::test_diagnostic_baselines_stable`）。
> - `docs/archive/gp组件化演进方案.md` —— v52 组件化四阶段（S1 已落；S3 GenerationStep /
>   S4 多目标未做，对象已由 v53 接替）。
> - `docs/archive/量价因果检验报告.md` · `docs/archive/因果检验在GP中的价值评估.md`
>   —— 2026-09-14 因果研究，结论已固化到 §2.1。
>
> **同期在研**：`docs/plans/面板原生求值方案.md`（P2/P3 未完成，见 §三 P13）。
>
> **v4.1 变更（2026-10-23）**
> 1. 删除已过期章节：§〇 全节 / §P★ / §五 §六（旧排期）/ §九（全部已解决）/ P1 实施记录 / P7 P8。
> 2. **过期判定标准只有一条**：描述的对象在 git 中已不存在，或事项已交付。仍开放的事项一律保留。
> 3. 按 2026-10-23 源码复核修订投入结构数字（原 v4.0 §10.1 表与源码不一致，见 §一 1.2）。
> 4. 更正三处判断：P9 已有半个原型（signals GridSearch）、持久化有现成范式（failure_memory）、
>    批量适应度已有（IndustryFitness.batch_evaluate）。
> 5. 根目录 md 收口：本文件迁入 `docs/plans/`；`gp组件化演进方案` 与两份因果研究归档；
>    `面板原生求值方案` 留 `docs/plans/`（P2/P3 未完成，补为 §三 P13）。

---

## 一、现状（2026-10-23 实测）

### 1.1 引擎与消费端

| 家族 | 主力 | 维护 | 已删除 |
|---|---|---|---|
| AST | `utils/ast/v4`（契约面 42 名） | `utils/ast/v3`（仅既有消费端） | `utils/ast/v2`（2026-10-21） |
| GP | `utils/gp/v53`（AST v4 原生） | `utils/gp/v52b` · `v52` | `v5` · `v51` · `v6`(AURORA，已融入 v53) |
| MCTS | `utils/mcts/v3` | — | `v1` · `v2` |
| factor | `factor/v61`（AST v4 原生） | `factor/v6`（AST v3） | `v5` |

- AST v4 消费端 **3** 个：`gp/v53` · `mcts/v3` · `factor/v61`（同代原生）。
- AST v3 消费端 **5** 个：`factor/v6` · `signals/v5` · `utils/llm`（暂停开发）· `gp/v52` · `gp/v52b`。
- 一对多注入成立：同一个 `factor/v61.make_evaluator` 可同时喂 `gp/v53` 与 `mcts/v3`。

### 1.2 投入结构

| 层 | 模块 | 行数 | 占比 |
|:--|:--|-----:|-----:|
| **基础设施** | `utils/ast` | 14,179 | 26.0% |
| | `utils/gp` | 12,232 | 22.4% |
| | `utils/search` | 5,596 | 10.3% |
| | `utils/mcts` | 3,484 | 6.4% |
| | **小计** | **35,491** | **65.0%** |
| **产品面** | `core` | 6,359 | 11.7% |
| | `factor` | 4,645 | 8.5% |
| | `notebook` | 1,998 | 3.7% |
| | `signals` | 1,217 | 2.2% |
| | `pms` | 406 | 0.7% |
| | `demo` | 424 | 0.8% |
| | **小计** | **15,049** | **27.6%** |

> 口径：git 索引内 `.py`，总数 **54,588 行**（排除 `tmp/`）。
> 其余 4,048 行为 `utils/ic` / `kb` / `llm` / `validate` / `tabulate`（3,245）
> + `skills` 自包含模板与根 `__init__.py`（803）。
>
> **测试**：基础设施 256 项（ast/v3 52 · ast/v4 34 · gp/v52b 25 · gp/v53 48 · mcts/v3 44 · utils/search 53）；
> 产品面 22 项（core 4 · factor/v61 18 · signals/v5 0）⇒ **256 : 22 ≈ 11.6 : 1**。
>
> **文档**：≥ 32,353 行（`docs/` 18,283 · `utils/*.md` 4,718 · `.codebuddy` 7,701 · `skills` 1,651），
> 另根目录方案/说明约 2,300 行。已超过代码总量的一半。

### 1.3 唯一一次受控对照的结论（决定后续投入）

`docs/archive/astv4方案_归档20261022.md` §9.5，同数据 / 同评估硬件 / 同 `weights` 声明，真实 31 行业面板：

| 统计量 | v52b（AST v3） | v53（AST v4） |
|---|---:|---:|
| 均值 | **0.7418** | 0.7219 |
| 标准差 | 0.1355 | **0.1084** |
| 最差 | 0.6598 | **0.6631** |
| 严格胜场 | — | 7/10 |
| 配对差检验 | 均差 **−0.0199（−2.7%）**，配对 t ≈ **−0.33** ⇒ **噪声内** | — |

**读法**：表示层换代（AST v3 → v4，GP v52b → v53，搜索空间逐键全等）**未伤性能，也未提升性能**。
它买到的是**可替换性 / 可解释性**，不是 alpha。
⇒ 这条是 F1（表示轴冻结）最硬的依据，也说明"再写第五代 AST"的期望收益接近 0。

---

## 二、已知证伪 / 已存在（防重复投入）

### 2.1 已证伪（不要从零重做）

| 方向 | 结论 | 出处 |
|---|---|---|
| 自适应 Regime 窗口 | 无突破 | v41 四方向 |
| 多尺度残差 | 无突破 | v41 |
| Kalman（EWMA 近似） | 三族全负增量 | AI_zeshi `exp2/01-a-P1` |
| 趋势斜率 / 变点窗口差分 | 负增量（B/C 族） | 同上 |
| PySR 符号回归 | 2026-09-10 拍板退场 | 内部事实底座 §8 |
| 因子切割论 | 已排除 | request.md |
| **Granger 作 GP 门禁 / fitness 分量** | **与样本外 SR 稳健负相关**（r=−0.140, p=0.005；偏相关 −0.13，三种子全负）→ 会反向筛选 | `docs/archive/因果检验在GP中的价值评估.md` |
| **Granger 进 GP/MCTS 表达式池** | 语义错配；成本仅 5.1x（**成本不是理由**） | 同上 |

> **适用范围**：本清单只约束**信号 / 特征层**提案（判据是"能否提高 SR"）。
> **诊断 / 检验层工具不受约束** —— 它们不产生信号，只需正确描述数据。

### 2.2 已存在（不要重复造）

| 能力 | 位置 | 备注 |
|---|---|---|
| 声明式实验配置 / CPCV 适应度 | `utils/search/experiment.py` | `build_experiment(config)` + `register_strategy` 注册表 |
| GP↔MCTS 接力编排 | `utils/search/orchestrator.py` | 共享 ExpressionArchive + lineage |
| 缺口检查（分钟级） | `d2/tdx/tdx_local.py::scan_minute_continuity` | d2.top 侧仍缺（见 P2） |
| 状态机信号 | `signals.v5.stateful_signal` | BUY/SELL 解耦 + T_STOP |
| IC 后检验 | `utils/ic/ICValidator` | validate / pool / decay / yearly_ic |
| 因果检验（有向） | `utils/ast/core/declarations.py::granger_f` | `diagnostic` 分类，双引擎默认排除 |
| **参数网格搜索** | `signals/v5/search/grid.py::GridSearch` | **已有 110 行原型**，模板 `?` × 参数笛卡尔积（缺陷见 P9） |
| **批量适应度** | `factor/v61/fitness.py:299 IndustryFitness.batch_evaluate` | 吃 `{因子名: (T,N) 面板}`，缺"表达式→面板"层 |
| **SQLite 落盘范式** | `utils/search/failure_memory.py`（505 行） | meta 指纹 + 表 + LRU + 影子读端，可直接照抄 |
| **一对多注入** | `factor/v61.make_evaluator` | 同一 evaluator 喂 gp/v53 与 mcts/v3 |

---

## 三、未决待办

### F1 · 表示轴冻结（纪律项，零代码）★ 先落

> **允许**：① 加原语（只碰 `utils/ast/core/declarations.py` + `core/functions.py`）；
> ② 加新 proposer（GP / MCTS / 枚举，各自独立目录，**不改核**）。
>
> **禁止**：改 IR 类型 / 改键形（`canonical_key` / `structural_key`）/ 改 `ScopeSpec` 语义 / 增删契约面出口。
>
> **解禁条件**：**出现第二个真实消费端被阻塞**（不是"树更统一"、不是"文档口径更美"）。
>
> **哨兵指标**：每加 1 个原语，`utils/ast/v4` 核代码变动行数必须为 **0**。
> 哪次加原语必须动核 ⇒ 那才是"核该改"的真信号。

**v4.1 增补 · 禁止新增副本**：新能力只进主力版本；维护版（`ast/v3` · `gp/v52b` · `factor/v6`）
只修缺陷、**不接受同步新增**。冻结期最大的风险是"为了不动核，在消费端复制一份"。

**依据**：§1.3 的 10-seed 对照（−2.7%，t=−0.33）说明换代不产生 alpha；
近 90 天 4 次换代中 3 次的收益被下一次推翻。

---

### P0 · 条件关系原语（未落地，1–2 天）

**问题**：无 `bucket` / `group_agg` / `where` → 无法表达"在 regime=X 时量价关系如何"这类**条件关系**。

**实测现状（2026-10-23）**：`declarations.py` 中 `bucket` / `group_agg` / `group_by` / `where` **均不存在**。

| 原语 | 签名 | 说明 |
|---|---|---|
| `bucket(x, q)` | 分位分箱 | 返回 0..k-1 箱号 |
| `group_agg(x, g, k, mode)` | 按箱聚合 | `mode` 用 `param_pool` 枚举（mean/std/count） |
| `where(cond, x, y)` | 可选 | 三元式已可表达，优先级低 |

**约束**：`data_args + len(param_pool) + len(param_ranges)` 必须落在 `[n_required, n_total]`；
走 `@njit` 核；冷启动 NaN 保留、`inf→NaN`。
**验收**：合成双峰数据箱号分布符合预期；`group_agg` 结果与手算一致。
**目标用法**：`"ts_corr(CLOSE, VOLUME, 20) if bucket(AMOUNT, 0.8) >= 2 else 0"`

---

### P2 · d2.top 数据质量体检（未落地，0.5 天）

**问题**：`d2.top` 缺口静默拼接（曾缺 1090 天），年化按 `252/n` 被高估。

**实测现状**：`d2/top/quality.py` **不存在**；tdx 侧有 `scan_minute_continuity`，top 侧无。

**方案**：`d2/top/quality.py::check_gap(df, max_gap_days=30)`
→ 相邻间隔告警 + 单日收益 >30% 告警 + 量/额为 0 告警，返回报告。
**验收**：已知缺口区间能检出 1090 天缺口。

---

### P3 · 持仓序列 IC 诊断（未落地，0.5 天）

**问题**：冠军表达式连续值 IC 为负、但回测 SR 很高（v38 SR=2.03），框架无诊断出口。

**实测现状**：`utils/ic` 只有 `validator.py`（366 行）+ `__init__.py`，**无 `position_ic`**。

**方案**：`utils/ic/position_ic.py` → `corr(pos_t, ret_{t→t+1})` + `E[ret|pos=1] − E[ret|pos=0]`（择时溢价）。
**验收**：v38 基线复现 **+0.1322（±0.005）**。
**意义**：AI_zeshi exp2 P1 已手工验证过该口径，属固化而非探索。

---

### P4 / P11 · 外部数据接入规范（未落地，d2 + 项目层）

**问题**：OHLCV 日线已触天花板（v34 WF=2.11，项目自述"突破需换数据源"）。

**方案**：外部变量注入规范 —— 列名映射 → 时间轴对齐 → 缺口体检 → `extra_features` 注入。
**P11 并入**：复权口径 / 停牌与涨跌停 / ST 与退市 / 成分股变更时点 + **数据快照 id**。

**边界**：不改 ft2 核心；战略价值最高，独立立项。
**验收口径**：外部用户按规范接入一份新数据源，不必读引擎源码。

---

### P5 · 候选池冗余去重（未落地，1 天）

**问题**：`validate_pool` 只排序不查冗余 → 30 个候选可能 25 个是同一因子重投影。

**实测现状**：`validator.py` 无相关方法。

**方案**：`correlation_dedup(candidates, thr=0.7)`（相关矩阵 + 贪心剔重）
+ IC 分层的**纯 numpy LASSO 近似**（坐标下降）。
**注意**：`sklearn` / `statsmodels` **未安装**，不得依赖。
**验收**：构造 5 份同因子副本 → 合并为 1。

---

### P9 · 表达式工作台（★ 最高优先，1–2 天）

**问题**："表达式试一批"目前不可复现、不可积累：结果留内存、跑完即散、无去重、无落盘。

**实测现状（更正 v4.0 §10.6 的判断）**：
- `utils/search` 确实**无** grid / enumerate / sweep / batch 入口；
- **但 `signals/v5/search/grid.py`（110 行）已有 `GridSearch`**：模板 `?` × 参数笛卡尔积
  → `SigEngine.backtest(fast|full)` → 按 Sharpe 排序 DataFrame。
- 缺口是**去重、落盘、失败标记**，不是"从零建枚举器"。

**已知缺陷（必须一起修）**：异常重试 3 次后写 `'Sharpe': 0`（`grid.py:102-106`），
末尾按 Sharpe 降序（`:109`）⇒ **失败组合会排在真实亏损（负 Sharpe）策略之前**，
违反项目红线"禁止静默算错"。

| 子项 | 内容 | 成本 |
|---|---|---|
| **P9.1** | `evaluate_many(exprs, data, ...)`：**signals / factor 双侧同签名**；吃 `{变量: ndarray}`，1D/2D 由 `eval_panel` 自动分流 | 1 人日 |
| **P9.2** | `GridSearch` 升级：失败记 `NaN` + `structural_key` 去重 + `ScopeFacts.violations` 过滤 + 输出 `ExpressionRecord` | 0.5 人日 |
| **P9.3** | 归档落盘：照抄 `failure_memory.py` 的 SQLite 范式（meta 指纹 + 表 + LRU），加 `runs` / `records` 两张表 | 0.5 人日 |

**纪律**：**不新开 `utils/search/grid.py`** —— `experiment.py` 已是声明式装配层，
本方案 v2 修订 #6 对 P5 用过的"接入而非新建"原则（见归档），对 P9.2 同样适用；
要接就接成 `experiment.py` 的 `engine='grid'` 策略（`register_strategy` 已就位，只差 `engine` 类目 + 一个 dispatch 分支）。

**落点先后**：先 **signals** 侧（v31–v37 全部工作都在 signals，且 GridSearch 原型在此），再 factor。

---

### P12 · 引擎注册表 + CI 守卫（0.5 天）

**症状**：`AGENTS.md` 的"引擎版本状态表"在 10-08 → 10-23 间订正 4 次（v8 → v9 → v12 → v13），
文件内仍保留"下表是旧快照、已失效"的标注；且同一事实在 `AGENTS.md` / `utils/ast/AI.md` /
`utils/ast/v4/AI.md` 三处各写一遍，换代时要回写 14 份文档。

**这不是文档写得不好，是文档在替架构做治理。**

**方案**：`engines.toml`（或 `utils/engines.py` 常量表）描述
`现存引擎 / 状态(主力·维护·冻结) / 消费端 / 契约面计数`；CI 用目录扫描比对常量表，增删未登记即红。

**效果**：`AGENTS.md` 的版本表退化为引用；换代税从"改 14 份文档"降到"改 1 个文件 + 跑 CI"。

---

### P13 · 面板 VM P2/P3（承接《面板原生求值方案》，2–3 天）

> **性质**：性能实现，不是表示层改动 —— F1 冻结的是 IR / 键形 / `ScopeSpec`，执行体不在其内。

**实测现状**：`utils/ast/v4/panel_vm.py` 模块头与 `_can_vm` 均明确 **E1b / E2 原语仍回落 colwise**；
P2（E1b 驱动 + hoist 推广 + 回落路径）未开工，P3（真实股票面板验收）待股票项目启动。

| 期 | 内容 | 估时 |
|---|---|---|
| P2 | E1b 驱动（ema / wilder / hv / 组合型）+ E2 子树提升推广 + 回落路径 | 1–2 天 |
| P3 | 真实股票面板验收（停牌 NaN / N=5000 内存 / GP 端到端） | 1 天 |

**收益**：VM 目前只覆盖 E0/E1；含 ema / wilder / hv 的表达式仍走 colwise，
拿不到主力工作面 N=31/124 上已实测的 1.6~9.7×。

---

### 明确不做 / 暂缓

| 想法 | 处置 | 原因 |
|---|---|---|
| v5 代 AST | **不做** | 除非触发 F1 唯一解禁条件；10-seed 对照无 alpha 收益 |
| 传递熵 TE / MIC 原语 | 不做 | 需分箱离散化（引入新超参）；与 P0 `bucket` 功能重叠 |
| 状态空间 / 卡尔曼 | 不做 | 已实测证伪；重启须先证"真时变 β ≠ EWMA" |
| 新建 `ExplorationPipeline` | 不做 | `utils/search/experiment.py` 已是声明式装配层 |
| 引入 statsmodels | 不做 | scipy 已够（`f.sf` 取 p 值） |
| 大改 GP/MCTS 算法 | 不做 | 瓶颈在**搜索动力学**（10-seed 结论：6/10 seed 停在平凡解平台），不在引擎 |
| 继续堆原语数量 | 不做 | 93 条已覆盖 WQ 时序 96%；缺的是**条件/因果**两类结构 |
| P10 可复现实验三元组 | 暂缓 | 等 P9.3 真有 run 积累再建，避免空转 |
| P6 跨周期诊断 | 并入 P4 | 已降为 `granger_f` 的调用约定（数据层非重叠重采样），不单列 |

---

## 四、排期建议

```
F1 冻结（0，当日）
  → P9.2 GridSearch 升级（0.5d）→ P9.1 evaluate_many（1d）→ P9.3 归档落盘（0.5d）
  → P0 条件关系原语（1–2d）
  → P2 d2.top 体检（0.5d）→ P3 持仓序列 IC（0.5d）→ P5 候选池去重（1d）
  → P13 面板 VM P2/P3（2–3d，可与 P0/P2/P3 并行）
  → P12 引擎注册表（0.5d）
  → P4/P11 外部数据（独立立项）
```

**顺序理由**：P9 先做——它是唯一能让后续每一项（含 P0 新原语）**被批量验证**的件；
且成本最低、不依赖任何未决事项。P0 排在其后，因为新原语需要工作台来做对照实验。

---

## 五、修订记录

| 版本 | 日期 | 内容 | 位置 |
|---|---|---|---|
| v1–v2.6 | 2026-09-14 | 初版 + 逐条回归 + 因果检验决策收敛 | 归档 |
| v3.0–v3.1 | 2026-09-14 | P★ GP v51 聚焦架构 + 分类体系换代（8 场景 + diagnostic） | 归档 |
| v4.0 | 2026-10-23 | §十 投入结构评审（两条变更轴 / F1 / P9–P12） | 归档（本文 §1.3、§三 承继） |
| **v4.1** | **2026-10-23** | **删除过期章节 + 复核实测数字 + P9 追加"已有原型"更正** | **本文** |

---

## 附录 A · 新增原语技术契约（现行版）

| 契约 | 要求 |
|---|---|
| 签名一致性 | `data_args + len(param_pool) + len(param_ranges)` 落在 `[n_required, n_total]`，否则注册即抛错 |
| 数据参数 | 原语收到**完整 1D 数组**（不是窗口），窗口化由函数内部自己做 |
| 标量参数 | size-1 数组会经 `_unwrap_scalar` 解包为 int/float |
| 2D 面板 | 时序函数只接受 1D；面板逐列调用，误传 2D 要抛错 |
| NaN 约定 | 冷启动 NaN 保留（不转 0），`inf→NaN`；截面算子跳过 NaN |
| 前视防护 | 引擎**无**自动防护（实测把 T+1 涨跌当 T 日信号 → SR=15.67）→ 原语必须只读 ≤t |
| 线程纪律 | 启动期（单线程）注册；运行中只读，禁注册 |
| 性能 | 走 `@njit` 核（GP 会调用数千次） |
| 报告值域 | 交给 fitness 前归一到有界/可比区间，无效返 NaN |

**可复用的现成件**：`_rolling(x, window, func, *a)` · `register_macro(name, body, ...)`（能宏覆盖就不要写原语）· `ScopeFacts`（范围事实）· `ICValidator.validate_pool`。

**注册位置**：`utils/ast/core/declarations.py`（声明）+ `utils/ast/core/functions.py`（实现）——
加原语不应触碰 `utils/ast/v4` 核（F1 哨兵）。
