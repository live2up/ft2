# utils/ast v2 — 问题汇总与升级路线

> **文档性质**：评估记录 + 升级路线图。
> **已发生的代码改动**（2026-09-30，经你授权执行）：初版本行只记了 `functions.py` 5 个原语；当日实际规模扩大为 —— `functions.py` **8 个**慢原语改 numba（逐位一致，见 §6.1/§6.4）+ `_warn_degenerate` 告警补回（P1-11，§6.7）+ 6 处 docstring 核实更正（§6.3）；`descriptions.py` P2-25（§6.9）；`signature.py` P2-14（§6.11）。**全部已提交**（截至 `093cffd`，工作区干净 —— 本行初版「`AI.md`/`signature.py` 是你自己的未提交内容」的说法已过时）。
> **未改动**：TA-Lib 一侧（按你的决定不动）、`core/`、`signals/`、`factor/`、`utils/gp/`、`utils/mcts/`、`utils/ast/constraints.py`、`utils/ast/surgery.py`。
> **复核轮（同日第二轮，§6.12）**：独立对拍 7448 条（基线 `e8ea147` 源码直载，不复用既有探针）—— 真实数值差异 0 / 正常参数异常差 0 / 告警漏报 0，两轮优化再次站得住。**新发现**（均未动代码，待拍板）：P2-26（`expanding_percentile` 的 `p=NaN/±inf` 静默极值）、P3 死代码（`_rolling`/`_expanding`）、58 条位级口径注记（±0.0 符号位 / NaN payload，非缺陷）。
> **架构评估轮（同日第三轮，消费接口标准化专项）**：全库实测确认收口质量——22 个消费文件 100% 走顶层契约面、深路径导入目录外零残留、29 个移出名零 ImportError 残留、契约守卫测试双向防漂移；**结论：分层架构（门面→编排→语法→注册→numba）无更优替代范式，无需换方案**。新发现 3 项（均未动代码，待拍板）：**P2-27**（spec.py 反向 reach-in resolver 私有件 + `_has_cs/_is_outer_cs_rank` 死属性）、**P2-28**（signals/v5 `generate()` 绕过门面，inf→NaN 求值政策对信号 1D 路径不生效）、**P2-29**（`evaluate()` 无 2D 守卫）；另 P3 两条（路径 B deepcopy 性能注记、契约守卫测试第三条腿）。详见 §2 P2 详述。
> **宏求值方案C 轮（同日第四轮，§6.13）**：宏从「exec 编译进独立命名空间」重构为「复用 `dsl._eval_node` 内核」——根治 P1-4（宏体除零 ±inf 伪装有效值 vs 等价 DSL 表达式 NaN 的语义分叉，实测 754/1200 点），`_MACRO_NAMESPACE`/P2-N6 增量同步/线程阶段约定三件套整类消灭，宏体 arity 注册期拦截；单宏解释开销仅 +9%。回归 28/28。
> **验收复核轮（2026-10-02）**：抽查 19 条条目，18 条属实，**1 条过期**（P1-5）、**1 条定性需更正**（P2-28）、**1 条验收有盲区**（P1-4）、**1 组新发现未入册**（P1-13）。处置：P1-5 标记 obsolete（重测四项全过）、P1-4 改为「求值语义已修 / 参数契约未验收」、P2-28 改为「语义变更需过闸门」、**新增 P1-13 + P2-30 并入 Phase 1e**。详见 P1-13 / P1-5 / P2-28 / P2-30 条目与 §5 变更记录。
> **第三轮全面复评（2026-10-02，§6.15）**：3 个只读审计代理（契约面 / 搜索侧 / 原语池）+ 8 个自建探针。**架构层结论不变**（分层范式无更优替代、契约面 28 名与实际导出一致、目录外 `.py` 深路径违规 0、`skills/` 零违规、全池 90 个原语均可求值），**但搜索侧纪律大面积缺口**：MCTS 完全没有第二道闸（越界节点 57.6%）、频繁子树监控**从未工作过**、宏可夹带 `granger_f` 绕过诊断隔离、全池对拍护栏在 gitignore 内零跟踪（套件原语覆盖仅 16.7%）。**新增 P1-14/15、P2-31~36**，并**更正**此前 P2-30 注记中「恒取默认值」的错误机制描述。
> **生成日期**：2026-09-30（**最后修订 2026-10-02** · 验收复核轮）
> **评估对象**：`utils/ast`（v2 主线）+ 其对外契约面 `utils/ast/v2/__init__.py`
> **当前环境**：CPython 3.14.7 / numba 0.67.0 / numpy 2.5.2 / scipy 1.18.1 / pandas 3.0.5 / ta-lib 0.7.1

## 0. 怎么读这份文档

**本文档是 ast v2 升级方案的唯一权威版本**（2026-10-02）。原同名的 `utils/ast/v2/astv2升级.md` 专稿因重名造成修订歧义，**其内容已全部并入本文档 P1-13 条目并删除该文件**（2026-10-02）。

**怎么读**

1. **只想知道要做什么** → 直接看 **「待办：按优先级」**（本文档最前面），已完成的在文末 §7，不用往下翻
2. **要证据和复现命令** → 「问题汇总」§3 + 附录 B
3. **要追溯已完成的改动** → §7 执行记录

**证据等级**

| 标记 | 含义 |
|---|---|
| **实测** | 在本机 py3.14.7 上跑出来的，含输入输出，可直接复现（复现命令见附录 B） |
| **子代理** | 由只读审计子代理报告；凡是我标注「已复核」的，我都独立复现过；未标注的属其单方结论 |
| **推断** | 基于代码结构或官方文档的判断，未经本机实测 |

**结论措辞约定**：`P0` = 正常使用下静默失效/静默算错；`P1` = 现实边界条件下出错或契约缺环；`P2` = 一致性/可维护性/潜在坑；`P3` = 文档与卫生。

**一句话结论（2026-10-02 复核更新）**

> ⚠️ **先说本轮复核的结论（19 抽查 / 18 属实）**：四轮优化与方案 C 站得住，但**「已修」的判定有一条被放大** —— P1-4 实际只覆盖了**求值语义**（算符分叉），**参数契约层从未验收**，而那层有一项**静默算错**（宏吞掉多余实参，输出照常）；另有一条 P1-5 因方案 C 删除了其证据载体（`_MACRO_NAMESPACE`）而**过期**，重测四项全过、无需改码。新增 **P1-13**（宏参数契约 4 项）与 **P2-30**（`TypeConstraint` 漏算 `param_ranges`），连同 P1-2 一并进 **Phase 1e**。
>
> 🔴 **本轮唯一需要立即处置的静默算错是 P1-13 第 ① 项**：宏 `f(a, b, d, 5)` 静默吞掉第 4 个实参并**输出与正确调用逐位一致** —— 手写表达式与 LLM 生成路径下无任何信号，且「语法出口明写 `kw=val`」使 LLM 有理由写出当前必然抛错的调用。次重是第 ④ 项（声明形参未被宏体引用 → 死参数进 GP 池），**这是唯一在搜索主线上真实生效的缺陷**。
>
> ⚠️ **P2-28 的定性已从「统一」改为「语义变更，不是重构」**：改走 `eval_panel` 会让产出 inf 的历史信号由「假做多」变为「无信号」，**改变回测结果**，不得按纯重构合入。

**前四轮结论（2026-09-30 原版，保留）**

> **接口标准化是这轮评估里最健康的一块**：契约面 28 名全部有具名消费，GP v51 / MCTS v2 / factor v5·v6 / signals v5 **100% 走 `from utils.ast.v2 import` 顶层**，深路径 import 只有包内测试 5 处；契约7 的「双道闸」是真双闸 —— 同一范围声明在生成侧与验证侧实测完全一致，池外表达式全部被明确拒绝，原则V 变量收窄的剔除原因逐条可见，诊断类 `granger_f` 三条路径封死；参数契约按**参数性质**正确分工（离散窗口走 `param_pool` 65 个 / 连续参数走 `param_ranges` 4 个 / 无参 24 个，交叉扫描只剩 1 个真漏）。
>
> **版本边界已定（2026-09-30）**：`utils/ast/constraints.py`（范围声明）与 `utils/ast/surgery.py`（AST 拼接）属**外部功能层，不进 ast.v2 核心**；ast.v2 核心只管**自己的原语与算法** + **对外标准化消费接口**。实测 `surgery.py` 对 ast.v2 **零依赖**（可无条件跨版本），`constraints.py` 依赖契约面 **4 个名字**（`FUNC_REGISTRY`/`FUNC_CATEGORIES`/`VALID_FUNC_CATEGORIES`/`is_valid_variable`，全在 `__all__` 内）—— 故"跨版本稳定"是**有条件**的，成立前提是这 4 个名字跨版本保留。剩余动作：`_expr_str`/`_canonicalize_key` 等提为公共名（P2-20 —— **已核实实为 8 个私有名 × 14 个模块**，公共名零消费，本轮只记录不改代码）。**边界本身已写入 `utils/ast/AI.md` 的「核心边界」节**（2026-09-30）。
>
> 性能侧：**8 个慢原语已改 numba 且逐位一致**（Phase 1a 5 个 41–967x，Phase 1b 3 个 3.5–77x，见 §6.1/§6.4）。**全池期望成本已按修正口径重测**（见 §6.5）：优化前 `e8ea147` **229.17 ms** → 当前 **109.78 ms**（**2.09x**）。原先「因必须闭式累加而**无法逐位一致**、只能吃 1 ulp」的论断**已证伪** —— numpy 用的是 **pairwise 求和**，逐窗复刻其结合顺序即完全一致，因此**无需开「1 ulp 能否接受」的决策闸**。
> ⚠ 重测同时推翻了「剩余成本集中在哪」的旧结论：旧记「`ts_ar_resid` 占 47%」在优化前实测为 **39.86%**、优化后为 **82.28%**（其余 5 个被优化掉后遮蔽效应消失，它才显露为唯一数量级瓶颈）。❌ 但**该原语的 numba 化路线已实测否决**（法方程单向精度退化 + 退化输入静默全 NaN + 趋势数据算错，§6.5.1），故那 82.28% 先认下来。
> ✅ **两轮优化应当保留**：按 GP 真实采样分布的端到端测量为 **2.54x（均值）/ 2.05x（中位）**，中位数也翻倍说明不是长尾作祟（§6.8）。**唯一遗留的可观测性代价（numba 丢失 379 条浮点告警，其中 176 条结果仍含有限值）已于 §6.7 修复 —— 漏报 0、数值 0 差异、开销 0.1–0.3%。**
> ✅ **两轮优化已做严格复测**（§6.6，13328 条记录、五项比对）：**数值/NaN/inf/形状全部逐位一致**（剩余 8 条差异全属已知的 `natr` TA-Lib 缺陷 P2-23），**异常行为差异 0**，告警覆盖已由 P1-11 补齐。TA-Lib 一侧经核实**不动是对的** —— 9 个永久 NaN 特征是 TA-Lib 既定语义且 ft2 侧是纯直通，**无可改的代码**。
> ✅ **复核轮再证（§6.12，同日第二轮）**：换 `tobytes()` 最严位级口径 + 基线源码直载的**独立**对拍 7448 条 —— 真实数值差异 0、正常参数异常差 0、告警漏报 0；最严口径另暴露 58 条 IEEE `==` 不可区分差异（±0.0 符号位 / NaN payload，定性非缺陷）与 1 个真行为差异 **P2-26**（`expanding_percentile` 的 `p=NaN/±inf` 静默极值，待拍板）。
>
> ⚠ **本轮已犯七次同类判断错误，方法上记在此处**：① 只查 `param_ranges` 就断言"参数契约基本是空的"，实际 `param_pool` 覆盖 65/90；② 把「ALPHA191 公式名与 ast.v2 不同」当成 ast.v2 的缺陷，实际**素材库不是规范的对齐目标**；③ 断言 `expanding_mean`/`expanding_std` 因闭式累加"无法逐位一致"，实际只需复刻 numpy 的 **pairwise 求和顺序**；④ 全量对拍首轮报 96 条差异，实际 **91 条是比法自身假阳性**（只屏蔽 NaN 未屏蔽 inf，`inf-inf=nan`）；⑤ **`ts_ar_resid` 优化先报加速比后验正确性，两个实现都因漏了右端项前代而输出垃圾**（§6.5）；⑥ **用 `longdouble` 当高精度基准属循环论证**（本机尾数 52 位 = float64，且基准算法与被测相同），24 组全报假胜利（§6.5.1）；⑦ **验证工具本身未被验证** —— 探针调错函数名导致空集，却打印"✅ 全部正确"（§6.9）。
>
> **另有两次框架/度量级失误**：原全量对拍用 `warnings.simplefilter('ignore')`，**把整整一层行为从证据里删除了**，且基线选在 `c09b506`（已含 Phase 1a）导致 Phase 1a 的 5 个原语从未被覆盖（§6.6）；端到端基准**只跑一轮**就得出「3.5x」（真实值约 2.5x，§6.8）。
>
> **从这七次能提炼出的通用规则**：
> 1. 凡是**「缺失/不一致/做不到/更快」**类判断，都必须**先做交叉验证再定级**。
> 2. 凡是**数值实现替换**，都必须**先用已知解做单元校验**再报性能 —— **错误的实现往往更快、更看起来对**。
> 3. **基准必须独立于被测对象的算法，且精度需先核实** —— 否则循环论证（本机 `longdouble` 不是高精度）。
> 4. 对拍框架要比的不只是**返回值**，还有**异常类型与消息、告警序列、返回形状**。`ignore` 掉告警等于删掉「这里出过错」这个事实。
> 5. **基准必须同场次测** —— 跨场次比对会把机器状态差异误判成代码回归。
> 6. **端到端/长尾基准必须重复多次取最佳值** —— 同树三次可差 67%。
> 7. **验证工具本身必须先被验证** —— 任何"检查通过"的结论，必须先确认**检查确实执行过**（覆盖数 > 0、断言真实触发过），否则空集让所有检查恒真。**静默通过的空检查比没有检查更危险。**

---

## 待办：按优先级（未完成）

> **本节是唯一需要行动的清单**，按优先级从高到低排。每条给出：问题 → 位置 → 验收 → **是否需要你决策**。
> 已完成的工作全部移到文末 **§7 执行记录**。问题证据与复现命令见 §3、附录 B。

### P0 —— 静默失效（正常使用下不出错，但结果不可信）

| # | 问题 | 位置 | 验收 | 决策? |
|---|---|---|---|---|
| **P0-1** | 10 个 TA 类特征遇一次缺失后**永久失效**且**完全不可观测**（数值本身是 TA-Lib 既定语义，ft2 侧 9 个纯直通无代码可改） | `functions.py:1598-1806` | 覆盖率报告能区分 `rsi`（永久失效）与 `hv`（能恢复） | ❌ **不决策**：只补可观测性 + 文档，**不改数值** |
| **P1-14** ⭐新 | **MCTS 侧完全没有第二道闸** —— `MCTSEngine.cm` 默认 `None` 且**从不自动构建**，`ActionConfig.from_scope` 也不保留 `_resolved`，引擎无从取范围。GP 侧有 `_build_scope_constraint` 自动接线，**两引擎不对称**。叠加 `add_condition` 硬编码 `ts_mean`/`ts_std`/`ts_roc`，实测 **57.6% 节点是范围外原语且无闸拦截** | `mcts/v2/engine.py:57,83`；`mcts/v2/actions.py:277/285/296` | 声明式范围在 MCTS 生效：越界节点数 = 0 | ❌ **待拍板**（契约7 明文要求双道闸） |
| **P1-15** ⭐新 | **MCTS 侧 `param_ranges` 是纯装饰** —— `_get_func_arity`/`_get_param_candidates` 只读 `param_pool`；`change_param` 对浮点常量走**通用高斯噪声**、完全不经 `ParamRange`。实测越域 0~0.05%，但**声明域对 MCTS 无约束力** | `mcts/v2/actions.py:53-80, 114-153` | 连续参数变异后仍落在声明域内 | ❌ **待拍板**（与 GP 侧口径不一致） |
| **P0-2a** | ~~7 个纯 Python 慢原语~~ → **5 个已改 numba**（逐位一致，41–967x） | `functions.py` 5 处 | 与 git HEAD 逐位对拍 max\|diff\|=0 | ✅ 已完成，见 §6.1 |
| **P0-2b** | ~~`expanding_mean`/`expanding_std`/`hv`~~ → **已改 numba 且逐位一致**（3.5–6.0x / 66–77x）；原判「无法逐位一致、只能吃 1 ulp」**已证伪** | `functions.py` 3 处 | 416 条对拍 max\|diff\|=0 | ✅ 已完成，见 §6.4 |
| **P0-2b′** ✅ | ~~全池期望成本表需重测~~ → **已重测**（2026-09-30，与优化前 `e8ea147` 同口径对比）。修正了测量口径（`param_pool` 逐值 + `param_ranges` 连续采样）。**结论：全池 229.17 → 109.78 ms（2.09x）**；且 §4.0「占 47%」**在两个状态下都不成立**（实测优化前 39.86% / 优化后 82.28%） | 文档 §4.0 / §6.1 / §6.5 | ✅ 已完成，见 §6.5 |
| **P0-2c** ✅ | `ts_ar_resid`（占全池期望成本 **82.28%**）—— **numba 化路线经实测否决（2026-09-30）**。原提「接受 1e-11 差异」的选项**已证伪**：那不是对称舍入差异，而是**单向精度退化**。改用带列主元的 **QR** 是否可行**未评估** | `functions.py:1359-1395` | ~~批量 lstsq / numba 化 / 移出搜索池~~ → QR 版需通过同样的高精度基准与边界测试 | ✅ **已定：法方程路线否决，保持不动**；QR 记为 P2-24 |

> P0-2 拆分理由见 §5。Phase 1a 把期望成本从 **205.33 ms → 139.49 ms（-32%）**；Phase 1b（§6.4）再做掉 3 个原语。**这两个数字都基于未修正的测量口径，已由 §6.5 取代**：同口径重测为 **229.17 ms（优化前 `e8ea147`）→ 109.78 ms（当前）**，即 **2.09x**。若 P0-2c 采纳则再降到 **21.78 ms**，三轮合计 **10.5x**。

### P1 —— 结果可信度 / 契约完整性

| # | 问题 | 位置 | 验收 | 决策? |
|---|---|---|---|---|
| **P1-11** ✅ | **numba 化会丢失 numpy `RuntimeWarning`** —— `njit` 内部运算不走 numpy 浮点错误检查。严格复测实测 **379 条警告消失**，其中 **176 条（46%）返回值仍含有限值**（结果「看着正常」但基线明确警告了浮点异常）。**已于 2026-09-30 修复**：新增 `_warn_degenerate()`，按超集条件补发聚合告警，接入 `expanding_mean`/`expanding_std`/`ema`/`wilder_smooth`/`hv` 五个原语 | 8 个已 numba 化的原语 | 漏报 0 / 数值 0 差异 / 开销 0.1–0.3% | ✅ **已修 2026-09-30**，见 §6.7 |
| **P1-12** ✅ | **回归探针的 `param_pool` 元组传参错误** —— `call()` 把元组（如 `expanding_percentile` 的 `(0.1, 20)`）当**单个**位置参数传入。**影响 6 个原语**：`amt_ratio`/`expanding_percentile`/`granger_f`/`macd`/`ts_autocorr`/`vol_ratio`，它们的真实调用路径从未被全量对拍覆盖过 | `tmp/strict_probe.py` | 6 个原语走通真实路径，数值差 0，异常行为差异归零 | ✅ **已完成**（§6.9） |
| **P1-10** ✅ | **版本边界覆盖范围** —— **架构已定**：`constraints.py` / `surgery.py` 属**外部层**，不进 ast.v2 核心 | `utils/ast/` | 规则文本写明外部层归属 | ✅ **已定 2026-09-30**；**已写入 `utils/ast/AI.md`「核心边界」节**；剩余动作仅 P2-20（已核实，只记录） |
| P1-1 | 滚动原语 NaN 政策同族内自相矛盾（会改变「停牌股能否进组合」） | `dsl.py` + 各原语 | 统一政策或写进 `AI.md` | ⚠️ **需决策** |
| P1-2 | 参数只有生成侧一道闸 | `tree_gen.py:102-148` | 验证侧也拒越界参数 | ❌（含 2026-10-02 补充的 3 点细节） |
| P1-3 | `_node_depth` 不是深度（双重独立复现） | `spec.py` | 定向用例 | ❌ |
| P1-4 | 宏体走原生 Python 语义，DSL 算子语义全丢 | `registry.py` 宏引擎 | 固化用例 | ✅ **已修 2026-09-30**（方案 C，§6.13）；**但参数契约层未验收** → 见 **P1-13** |
| ~~P1-5~~ | ~~`register()` 失败**不原子**，污染活着的宏命名空间~~ | ~~`registry.py`~~ | — | 🗑️ **obsolete（2026-10-02 重测）**：证据机制已被方案 C 删除，详见 P1-5 详述 |
| P1-6 | MCTS v2 白名单可绕过诊断隔离，`non_searchable_functions()` 零调用者 | `mcts/v2/` | 同 seed 对照 | ❌ |
| P1-7 | 显式权重 0 在集合档仍被视为「允许」 | `constraints.py` | 定向用例 | ❌ |
| P1-8 | 唯一回归套件无法被 pytest 收集 | `utils/ast/v2/` | `pytest -q` 收集成功且 26/26 | ❌（Phase 0） |
| **P1-13** | ✅ **已修 2026-10-02**（§6.14）：装 `inspect.Signature` + 死参数注册期拦截，4 项全部与原语同构；回归 32/32 | `registry.py:686-692` | 4 项逐条固化用例 + 对称性断言 | ✅ 已完成，见 §6.14 |
| **P1-14** ⭐新 | **MCTS 侧完全没有第二道闸** —— `MCTSEngine.cm` 默认 `None` 且**从不自动构建**，`ActionConfig.from_scope` 不保留 `_resolved`，引擎无从取范围；GP 侧 `_build_scope_constraint` 自动接线，**两引擎不对称**。叠加 `add_condition`（`actions.py:277/285/296`）**硬编码** `ts_mean`/`ts_std`/`ts_roc`、不取自 `allowed_functions`，实测 `allowed_functions={'ts_roc','rsi','ts_rank'}` 跑 400 轮**越界节点 682/1185 = 57.6%**，且 UCB 正常评估无任何告警 | `mcts/v2/engine.py:57,83`；`mcts/v2/actions.py:262-311`；对照 `gp/v51/engine.py:25-35,145-148` | 声明式范围在 MCTS 生效：越界节点数 = 0 | ❌ **待拍板**（契约7 明文要求双道闸，MCTS 缺第二条） |
| **P1-15** ⭐新 | **MCTS 侧 `param_ranges` 是纯装饰** —— `_get_func_arity`(:53-69) 与 `_get_param_candidates`(:72-80) 只读 `param_pool`；`change_param`(:114-153) 对浮点常量走**通用高斯噪声**（`v + rng.gauss(0,\|v\|*0.1+0.01)`），**完全不经 `ParamRange`**。精确隔离实测（各 2000 次）：`signed_power.exponent` 越域 0.00% / `cs_scale.scale` 0.00% / `cs_winsorize.std` 0.05%（下探到 1.8564）。**更正**：此前记为「恒取默认值、从未探索」**不成立** —— 探索确实发生，只是无约束 | `mcts/v2/actions.py:53-80,114-153` | 连续参数变异后仍落在声明域内 | ❌ **待拍板**（与 GP 侧 `_mutate_param` 口径不一致） |
| **P1-16** ⭐新 | **`vol_ratio` 的 `close` 形参从未被使用，却强制 `data_vars=['CLOSE','VOLUME']`** —— 函数体 12 行内 `close` 出现 **0 次**（仅在签名里）。实测 **4 个结构签名互不相同的实参（`CLOSE`/`OPEN`/`ts_roc(CLOSE,20)`/`ts_mean(CLOSE,5)`）输出逐位相同** ⇒ GP 每次都花预算生成 CLOSE 子树、变异它、产出不同结构签名，而输出完全不变；结构签名去重无法折叠。**与宏侧 1b 已修的「声明即契约」是同一缺陷类** | `functions.py:2265-2275`；`registry.py:419` | `vol_ratio(CLOSE,…) == vol_ratio(OPEN,…)` 不再成立，或改声明 | ❌ **待拍板**（**直接挑战 §6.14「原语侧死参数检查不做」的决策**，见该节更正） |
| **P1-17** ⭐新 | **原语参数值域零运行时强制（静默算错）** —— `ParamRange` 声明了域但内核不校验。实测：`cs_winsorize(CLOSE,-3)`（声明 [2,5]）使 `lo=273.973 > hi=-5.329`，逐元素双条件先命中者决定结果，**整行压成未定义常数 287.302**（既非 `lo`、也非 `hi`、更非正确裁剪值 -5.329）；`ema(CLOSE,-3)` 发散到 `max\|值\|=1.015e+62` 且 200/200 全有限、无异常；`wilder_smooth(CLOSE,-3)` → `1.176e+26`；`cs_scale(CLOSE,0)` → 整行 0。**实际入口是手写表达式 / `grammar_spec_compact()` 的 LLM 出口 / signals 原始串**（GP/MCTS 采样实测越界 0） | `functions.py:1851-1858, 2027-2116` | 非法参数抛明确异常而非返回错值 | ❌ **待拍板**（与 P1-2 参数双闸同批做最省） |

### P2 —— 一致性 / 潜在坑（原 18 条 + 1；复核轮后至 P2-26；架构评估轮后至 P2-29；**验收复核轮后至 P2-30**）

| # | 问题 | 位置 |
|---|---|---|
| **P2-19** ⭐新 | `cs_quantile` 的 `q` 未声明（**全库唯一**「有参数但 `param_pool`/`param_ranges` 都空」的原语，1/90） | `registry.py` |
| **P2-20** ⭐新 | ⚠️ **原记录严重低估，已核实更正**（2026-09-30）：不是 2 个私有名 × 5 处，而是 **8 个私有名 × 14 个模块**。全库从 `utils.ast.surgery` import 的名字**100% 是私有名、公共名零被消费** —— 外部层事实上**没有公共 API** | `surgery.py`（`_expr_str`/`_canonicalize_key`/`_simplify_ast`/`_collect_replaceable`/`_replace_subtree`/`_parent_map`/`_extract_subtrees`/`_walk_nodes`） |
| P2-2 | `ts_ar_resid` 一个缺失吞掉连续 11 个输出；纯 Python 每窗 `lstsq` 慢 ~700× | `functions.py:1325-1361` |
| P2-1 | `ts_hump` 把缺失端点当极值 → 恒输出「确定非驼峰」 | `functions.py:852-863` |
| P2-3 | `FunctionSpec.__getattr__` 使 spec 无法拷贝/序列化（`RecursionError`） | `registry.py:105-109` |
| P2-4 | 门面维度分流顺序依赖 + 静默截断 | `resolver.py:137-145` |
| P2-5 | `persist(x, n<1)` 负索引回绕伪造值（**本次优化刻意未改**） | `functions.py` |
| P2-6 | 10 个包装层缺 `_validate_window` | `functions.py` |
| P2-7 | `_check_node_safety` 无界递归 → `RecursionError` | `dsl.py:188-229` |
| P2-8 | 解析期接受、求值期拒绝的常量 → 整片全 NaN | `dsl.py` |
| P2-9 | 比较算子把 NaN 变 0.0，`and/or/not` 却传播 NaN | `dsl.py:165-173` |
| P2-10 | `_is_int_arg_position` 只保护 int 参数位，float 位可被子树顶替 | `surgery.py:154-162` |
| P2-11 | `SubtreeHasher` 交换律不稳定 → 去重失效；与 `_canonicalize_key` 两套签名分歧 | `signature.py:62-106` |
| P2-12 | 契约文档「首推入口」示例必然报错 | `规范架构.md:580/607` |
| P2-13 | `ts_quantile(p=NaN)` 静默退化为窗口最小值 | `functions.py:710-715` |
| **P2-14** ✅ | `reset()` 不清 `_samples`；`top_candidates` 返回内部 list —— **已修（2026-09-30 审核轮）**：`reset` 补 `_samples.clear()`；`top_candidates` 返回 `list()` 拷贝。定位改用函数名（原行号 239-240 修复后已漂移） | `signature.py` `reset` / `top_candidates` |
| P2-15 | `_replace_subtree` 不 deepcopy 入参、不维护位置信息 | `surgery.py:165-198` |
| P2-16 | `resolve_scope` 不校验变量注册表（`weights` 入口却校验） | `constraints.py:953-961` |
| P2-17 | 验证侧不校验变量维度（`ts_mean(FOO,20)` 放行） | `constraints.py:749-755` |
| P2-18 | 宏体不参与范围解析 → 范围对「求值期真正用到的原语集合」不闭合 | `constraints.py:961-981` |
| P2-21 | `hv` 的 docstring 曾声称「std 口径与 `ts_std` 行为一致」——**不实**：`_feature_hv` 走**两遍**（先算 mean 再算偏差平方和），`_ts_std_core` 走**一遍** `var=(sq−cnt·mean²)/(cnt−1)`，后者有相消损失、精度更弱。数值不同（不止 1 ulp） | `functions.py` `_feature_hv` / `_ts_std_core:320` |
| P2-22 | `expanding_percentile` 的 docstring 曾称 mean/std「无法逐位一致，仍待决策」——**已证伪**（见 §6.4），本轮已更正 | `functions.py` `expanding_percentile` |
| **P2-23** ⭐新 | ⚠️ **`talib.NATR` 在退化输入下读未初始化内存 → 结果不确定**（非本次改动引入，两棵树皆然）。全量对拍中 `natr` 差异经定位全部属此因。**触发面已于 2026-09-30 用真实行情量级复测收窄**（§6.10）：`价格恒为 0`、`量级 1e-300` 确能复现，但**停牌股 / 低价股 / 仙股 / 低波动 / 数据不足等全部真实场景均确定性正常** ⇒ **判定为合成数据专属缺陷，不影响实盘** | `functions.py:2247-2250`（纯直通 `talib.NATR`） | ✅ **可降级**：无需改动。若日后要彻底消除，仅需在包装层对「价格恒为 0」前置过滤（成本极低） |

| **P2-24** ⭐新 | `ts_ar_resid` 的 **QR（带列主元）numba 化路线未评估** —— 法方程路线已否决（§6.5.1）。QR 不平方条件数（`cond(X)` 而非 `cond(X)²`），精度应接近 `gelsd`，首版实测约 **30x**（法方程版 44x）。**未验证正确性**，且首版存在算法缺陷。**若要做，验收须含 24 组 `Decimal` 高精度基准 + 边界用例（常数/双值/1e-300/1e300/完全线性），不得只看速度** | `functions.py:1359-1395` |
| **P2-25** ✅ | **`ts_ar_resid` 描述错误会直接影响 GP 生成质量** —— `descriptions.py:39` 写「**AR(1)**」，实际是 **AR(p)，默认 order=5** | `utils/ast/v2/descriptions.py:39` | ✅ **已改**（§6.9）：改为「AR(p) 自回归残差 (order 决定阶数 p, 默认 5; 窗口自动推导)」。**改描述优先于改实现** —— 原语零业务调用，改动零风险，而错误描述持续误导 GP 生成 |
| **P2-26** ⭐新 | **`expanding_percentile` 的 `p=NaN/±inf` 从报错变静默极值**（复核轮 §6.12）—— 基线 `int(np.ceil(p·cnt))` 对 NaN/inf 抛 `ValueError/OverflowError`；numba 化后 `int(NaN)`→INT64_MIN，`k` 回绕截到 `m-1`，**静默返回窗口最大值**。与 P2-13 同族（解析期不校验参数值）；仅病态输入可达（GP 参数池全有限） | `functions.py` `_exp_percentile_core` | ⚠️ **待拍板**：修 = wrapper 前置校验 `np.isfinite(p)`（符合「不钳位」原则）；或不修仅记录 |
| **P2-27** ⭐新 | **规格层反向 reach-in 编排层私有件 + 表达式对象背死属性**（架构评估轮）—— `spec.py:31` `from .resolver import _has_any_cs, _is_outer_cs_rank_call` 仅用于预计算 `AstExpression._has_cs/_is_outer_cs_rank`（:96-97）；**grep 全库（含冻结层 factor/v5）该两属性零消费**——旧记录「仅 factor/v5 消费」已随 09-30 收口失效，现仅 `regression_test.py:422-423` 自证断言 | `spec.py:31/96-97` | ⚠️ **待拍板**：删（属性 + 导入 + 回归断言同步改，已过 grep 消费点闸门）；次选把两个纯 AST 谓词搬进 dsl.py 断开 spec→resolver 私有依赖 |
| **P2-28** ⭐新 | **signals/v5 `generate()` 绕过 eval_panel 门面，inf→NaN 求值政策对信号 1D 路径不生效**（架构评估轮）—— `expression.py:37` 直调 `dsl.evaluate`；eval_panel 的 1D 路径（`resolver.py:102-106`）有 `inf→NaN`，直调保留 inf → 表达式产出 inf 时信号侧 `>0` 判真（假做多）。runtime 文档只豁免「NaN→0 属信号语义」未豁免 inf —— 5 路收口后唯一残留语义分叉 | `signals/v5/expression.py:37` | 🔴 **不是统一，是语义变更，必须过闸门**（2026-10-02 更正定性）：① grep 全库信号表达式是否有 **inf 暴露路径**（`1/0`、极小分母、`log(0)`、溢出 `**`/`signed_power`）；② 记**版本切点**，不按纯重构合入；③ 或退回保守方案 —— 仅在 `evaluate` docstring 标注差异，零行为变更 |
| **P2-29** ⭐新 | **`evaluate()` 对 2D 输入无守卫（静默算错）**（架构评估轮）—— 契约面公开 API，docstring 写「仅限单品种 1D」但传 2D 面板不报错，ts_* 窗口函数沿错误轴滑窗静默出错；违反 AGENTS.md「失败形态是静默算错必须先消除」。内部路径不受影响（eval_colwise 传 1D 列、resolver 1D 路径数据全 1D） | `dsl.py:310-324` | ⚠️ **待拍板**：入口一次性 ndim>1 → raise |
| **P2-30** ✅ | **`TypeConstraint` 的 arity 推导漏算 `param_ranges`** —— `_n_window` 只数 `param_pool`，**双向错**（合法调用误拒 / 少参调用放行）。**宏与原语对担**，带 `param_ranges` 的 spec **现存 4 个**（`ts_quantile.p`/`cs_winsorize.std`/`cs_scale.scale`/`signed_power.exponent`；P2-19 的 `cs_quantile.q` 补齐后为 5）。**是 P1-2 (a)「唯一真相必须复用」的反面教材** ★ | `constraints.py:341-348` | ✅ **已修 2026-10-02**（§6.14 批次 2） |
| **P2-31** ⭐新 | **频繁子树监控完全失效（静默）** —— **两个独立缺陷叠加**。(a) **键空间不匹配**：注册端 `extract_all_subtrees` 只登记深度 2~4 的子树，查询端 MCTS 传的是**整树 hash**，而整树是深度 0 ⇒ 按定义永不相交，`is_frequent()` 恒 `False`、`get_avoidance_weight()` 恒 `1.0`。(b) **P1-3 的 `_node_depth` 错**：登记进来的那批子树也选错（实测 `ts_var(CLOSE,10)` 真深度 3 被判 10 → 窗口外丢弃）。**两者都修才有效**：只修 (b) 整树仍被 `min_depth=2` 挡住；只修 (a) 登记的仍是错批子树 | `signature.py:122-148`；`mcts/v2/tree.py:113-119`；`gp/v51/engine.py:175` | 「注册 N 次后 `freq_table` 非空」+「查询真频繁子树能命中」两条断言 | ❌ **待拍板**（`AI.md` 向 LLM 承诺的能力，实测恒返回空） |
| **P2-32** ⭐新 | **宏可夹带 diagnostic 原语绕过三条封死路径** —— 范围声明以「函数名」为最小单位，而宏是**内含其他原语的复合节点**。实测：`register_macro('smuggled','granger_f(x,y,d,d2)','math')` 注册放行 → `ScopeSpec.flat({'smuggled'})` 解析通过 → `SyntaxConstraint.check('smuggled(...)')` 放行 → 求值期经宏输出与裸调 `granger_f` **逐位一致**（564 个有限值）。对照：直接声明 `granger_f` → `ScopeError`。即 P2-18 从「范围不闭合」升级为「**物理硬边界可被绕过**」 | `registry.py:465-467`（beta 依赖 ts_cov+ts_std）；`constraints.py:970-998` | 宏体内不得出现 diagnostic 类原语 | ⚠️ **待拍板**：A 注册期拒绝 / B 范围层展开依赖 / C 仅告警 |
| **P2-33** ⭐新 | **全池逐位对拍护栏未入库** —— 25+ 个探针脚本（`strict_probe`/`macro_dc_compare`/`audit_recheck`/`recheck_*`）全在 `tmp/`，而 `tmp/` 在 `.gitignore` 里，`git ls-files tmp/` **返回 0**。版本控制内的测试只有 `regression_test.py`，其**原语覆盖仅 15/90 = 16.7%**（`math`/`trend`/`diagnostic` 三类 **100% 未覆盖**）。即「验证资产与被验证对象同生共死于一个被忽略的目录」 | `tmp/` 全目录；`regression_test.py` | 关键原语的差分对拍进版本控制 | ❌ **待拍板**（与 P1-8 同理：无护栏则后续修复无保障） |
| **P2-34** ⭐新 | **契约面 2 个死条目** —— `register`（7 处消费全在 `tmp/`）与 `DSLSyntaxError`（唯一消费在 `tmp/`）零主线消费。`test_contract_surface_exact` 只锁 `__all__` 集合相等 + 禁入名单，**不检查「每名须有消费方」**，死条目进不来也出不去。文档口径自相矛盾：本文件 §0 写「28 名全部有具名消费」，§2/P3 写「26/28」 | `v2/__init__.py`；`regression_test.py::test_contract_surface_exact` | 死条目清零或补消费方 | ⚠️ 低成本纪律修补 |
| **P2-35** ⭐新 | **求值异常一律静默转 -999，无计数器无日志** —— GP/MCTS 两侧均如此。实测 18.5% 的生成表达式抛 numba `TypingError`（`_build_call_args` 会把标量常量当多参原语的数据实参，如 `ts_cov(2.0, VOLUME, 5)` → `TypingError: Failed in nopython mode pipeline`）。「系统性评估失败」与「搜索质量差」不可区分 | `gp/v51/evaluator.py:123-148`；`mcts/v2/engine.py:266-270`；`gp/v51/tree_gen.py:102-119` | 失败率可观测 | ⚠️ **待拍板**（不修则后续所有搜索侧改进都无法验证效果） |
| **P2-36** ⭐新 | **GP `_unbiased_cfg` 丢弃用户的 `var_weights`** —— 只透传 `var_allowlist` 硬闭集，导致 ε-greedy 探索通道与子树替换变异（权重最高的变异算子）重新打开默认 6 变量池；验证侧 `SyntaxConstraint` 只查函数**从不查变量** ⇒ 无人拦截。实测 `var_weights={'CLOSE':1.0}` 时主通道变量 `{CLOSE}`，探索/变异通道 `{AMOUNT,CLOSE,HIGH,LOW,OPEN,VOLUME}`（**越界 5/6**）；改用 `var_allowlist` 则闭合 | `gp/v51/tree_gen.py:238-306`；`constraints.py:143-161` | 变量闭集在所有生成通道闭合 | ⚠️ **待拍板** |
| **P2-37** ⭐新 | **`ts_std`/`stddev` 与 `ts_var`/`var` 同名不同 ddof（精确实测）** —— 比值恒为 `sqrt(20/19)=1.025978` 与 `20/19=1.052632`。二者同属 `volatility` 类、`param_pool` 都是 `[10,20,60]`，互换后数值静默偏 2.6% / 5.3%。`descriptions.py` 只写「talib 对齐版」未标 ddof；**`审核报告.md` 断言的「ddof 约定全部一致」结论不成立** | `functions.py:320-340, 2130-2133, 2253-2256`；`registry.py:327,402,417` | 两者口径统一或文档标注差异 | ⚠️ **待拍板**（先改描述，不动数值） |
| **P2-38** ⭐新 | **原语池 8 项代理报告缺陷（本轮仅部分复核，暂不逐条入 P1）** —— ① 11 个 `ts_*` 跳过 `_validate_window`（`ts_mean(-3)` 抛清晰 `ValueError` 但 `ts_zscore/ts_scale/ts_corr/ts_cov/ts_skew/ts_kurt/ts_argmax/ts_argmin/reg_*(-3)` **静默全 NaN**，`ts_rank(-3)` 抛 numba 内部消息）；② `ts_median/ts_rank/ts_quantile` 每 bar `np.sort` 重排，实测 25–29x 慢于同族；③ `cs_quantile` 是 6 个 `cs_*` 里唯一未 njit 的，实测 45x 慢于 `cs_zscore`；④ `cs_normalize` 的 `use_std` 搜索侧永不可达（`data_args=1` 且无 pool），恒等于 `cs_scale(x,1.0)`；⑤ `ts_quantile` 非法 `p` 静默钳到极值（与在案的 P2-26 同族）；⑥ `ts_delta/ts_delay` 的 NaN 传播与同族 `ts_mean` 等不一致（停牌日结论相反）；⑦ `ts_scale/ts_zscore` 的 `1e-10` **绝对**阈值破坏尺度不变性；⑧ `hv` 在前一日收盘为 0 时把除数静默换成 1 | `functions.py` 多处 | 逐条复核后再定级 | ⏳ **待独立复核**（代理报告，附可跑脚本 `tmp/audit_*.py`） |

### P3 —— 文档与卫生

**⭐ ALPHA191 素材库：9 条待语义映射 + 缺「全库可解析」守卫**

| 项 | 内容 |
|---|---|
| 定性 | **ALPHA191 是素材库，不是 ast.v2 的对齐目标。** 公式引用不存在的原语时，应按**语义**映射到 ft2 现有原语（**素材侧适配规范**），而不是扩注册表去迁就素材命名。**不构成 ast.v2 契约缺陷** |
| 实测 | 遍历 191 条调 `parse_expression` → 可解析 182、失败 9（4.7%）：`gtja_076, 142-149` |
| 语义已查明 | 素材写的 `ts_reg_slope`/`ts_reg_resid` 是**双变量回归**语义；ft2 的 `ts_slope(x, window)` 是 **x~t 单变量趋势回归**（`functions.py:1322-1326` 注释明确分成两组）→ 对应的是 **`reg_slope(y,x,d)` / `reg_resid(y,x,d)`**（`registry.py:341-345`）。**两组不是别名**，命名差异来自两套不同数学 |
| 附带发现 | `gtja_076` 把 `(CLOSE - ts_delay(CLOSE,1))` **传了两次**做自回归 —— 与命名无关，是公式转录问题 |
| 建议 | ① 逐条按语义映射改写 9 条（素材侧改动，风险≈0）；② **加一条守卫**：遍历 `ALPHA191` 全部调 `parse_expression` 断言全通过 —— 真正有价值的是它防"以后新增公式又写错名字"，且与 P1-8 同属回归基础设施 |
| 状态 | ⬜ 未做（**待你定**：做 ①+② / 只做 ② / 都不做） |

- **⭐（复核轮 §6.12）`_rolling`/`_expanding` 成死代码**：Phase 1a/1b 把 `expanding_*` 与 `hv` 全改 numba 后，两个通用 helper（`functions.py:187/205`）**全库零调用方**（仅剩定义、头注释 `:170`「作为 fallback 保留」旧说法、`_as_1d_expanding`/`hv` 报错文案的文字引用）。处置：删除，或标注保留理由
- **硬编码计数漂移**（违反 AGENTS.md「不写死数字常量」）：`registry.py:15`「5 宏」→ 实测 **1**；`signals/AI.md`「88 原语」→ **90**；`README.md`「85」→ **90**；`factor/v5/llm/prompts.py:70`「88 函数」→ **90**；`gp/v51/config.py:77`「89 个」→ 对但硬编码
- `signals/AI.md:14` 说 v4「🔒 冻结」、`:45` 说「已删除」——同文件两状态
- `descriptions.py:52/76` 把 `ts_scale`/`cs_scale` 描述为「缩放至 [0,1]」，实际值域 **[−scale, scale]**
- `descriptions.py:39` 把 `ts_ar_resid` 描述为「AR(1)」，实现是 AR(p)（默认 order=5）
- `functions.py` 头注释多段与实现不符（`L170` 称「ts_*/cs_* 全 numba」实际有 8 个纯 Python；`L58-59` 称 1D in/1D out 但 `cs_*`/`granger_f` 需 2D）
- `functions.py:1201-1218` `ts_argmax` docstring 称「0=当前日出现最大值」，实际并列时返回最早
- `grammar_spec_compact`（真正喂 LLM 的出口）把 `granger_f` 与普通原语并列无隔离标注
- `spec.py:100` `features_used` 是零消费的兼容别名（违反「一个语义一个名字」）
- `get_func_category('不存在')` 静默返回 `'math'`
- `utils/ast/v2/tmp/` 在**版本目录内**残留 12 个审核脚本；`审核报告.md`(59KB) 也在发布目录
- **契约面措辞宽松**：28 名全部有具名消费，但排除 `tmp/` 后仅 **26/28**（`DSLSyntaxError`/`register` 的消费方全在 `tmp/`）
- `_simplify_ast` 声称「不改变语义」，但 `x/x→1.0`、`x-x→0.0` 在 NaN/0 处改变语义
- `constraints.py:995` 把用户自定义黑名单命中的**普通**原语也标为「诊断类永不进池」，误导排障
- **✅（2026-10-02）两份同名 `astv2升级.md` 并存 —— 已处置**：根目录 `astv2升级.md`（本文档，主方案）与 `utils/ast/v2/astv2升级.md`（P1-13 专稿）曾同名并存，**导致一次评审指向歧义**（评审稿的 P0-1…P2-29 / Phase 0-4 全部来自主方案，与专稿无关）。处置：专稿内容并入本文档 P1-13 条目（根因 / 四项实测 / 可达面 / 修法 / 明确不做 / 影响面 / 批次 / 兼容性闸门 / 回归清单 / 文档同步 / 证据脚本），**专稿已删除**。教训：写文档前先确认目标文件是否已存在——glob 输出被截断时不能当作"不存在" ★
- **⭐（架构评估轮 2026-09-30）路径 B 每次求值 `copy.deepcopy(work_tree)`**：cs_* 表达式每次求值都深拷贝树（`resolver.py:126`），GP 热循环的潜在开销。**性能注记非缺陷**，当前规模可接受；若未来 profiling 显热点，可在 eval_panel 层利用表达式对象不可变性缓存已解析结果
- **⭐（架构评估轮）契约守卫测试可加第三条腿**：`test_contract_surface_exact` 已钉住白名单 + 禁入名单，再加「全库无 `utils.ast.v2.<子模块>` 深路径导入」的仓库扫描断言（秒级），把目前靠纪律维持的版本边界固化为测试

### 阻塞于外部（无法自行推进）

| 项 | 阻塞原因 |
|---|---|
| Python 3.15 升级（§4 的 6 道闸） | **G1** numba 0.68 正式版未发（仅 0.68.0rc1）；**G2** ta-lib 0.8.1 无 cp315 wheel → **今日 NO-GO** |

---

## 1. 当前环境快照（实测）

### 1.1 版本与构建能力

| 项目 | 实测值 |
|---|---|
| 解释器 | CPython **3.14.7**（conda-forge，`D:\Programs\mamba\envs\py314\python.exe`） |
| GIL | **启用**（`sys._is_gil_enabled()=True`，`Py_GIL_DISABLED=0`）→ **标准构建，非自由线程** |
| tail-call 解释器 | **无**（`WITH_TAIL_CALL_INTERP=None`） |
| 实验性 JIT | **已编入**（`sys._jit` 存在）→ `PYTHON_JIT=1` 今天可测 |
| `concurrent.interpreters` | **存在**（PEP 734 可用） |
| `annotationlib` | **存在**（PEP 649/749 已生效） |
| numba | 0.67.0（3.14 上可用，本仓库全部数值内核依赖它） |
| ta-lib | 0.7.1（C 扩展）。PyPI 最新 **0.8.1**（2026-09-21）**只到 `cp314`**，**全历史无 free-threaded 轮子** → 3.15 上必须源码构建 |

### 1.2 依赖声明缺口（**升级评估的第一个障碍**）

`requirements.txt` 只列了 `pandas / numpy / scipy`（+ 可选 `matplotlib / scikit-learn / PyYAML`），**不是真实依赖集**。对 302 个 `*.py` 做 AST 扫描得到的第三方 import：

| 真实 import | 出现文件数 | 在 `requirements.txt`？ | 引用位置（示例） |
|---|---|---|---|
| numpy / pandas / scipy | 121 / 72 / 15 | ✅ | — |
| **numba** | 3 | ❌ **缺失** | `utils/ast/v2/functions.py:178` |
| **ta-lib** | 1 | ❌ **缺失** | `utils/ast/v2/functions.py:176` |
| **openpyxl** | 6 | ❌ **缺失** | `core/analyzer.py:1379` |
| jinja2 / pyecharts / python-dateutil / openai | 1 / 2 / 1 / 2 | ❌ 缺失 | notebook 与 LLM 路径 |
| matplotlib / scikit-learn | **`*.py` 中 0 命中** | ⚠️ 列为可选 | 可能在 `.ipynb` / 技能脚本（**未核实**） |

后果：**任何解释器升级都无法从 `requirements.txt` 复现环境**，也就无法用「装一遍看能不能跑」来验收升级——而这恰好是 §3.3 门禁 G1/G2 所依赖的前提。
**建议**：把 `numba` / `ta-lib` / `openpyxl`（+ 视需要 jinja2 / pyecharts）及版本下限写进 `requirements.txt`，并加 `requirements-lock.txt` 锁定精确版本，再做升级。

### 1.3 导入成本（实测，numba 缓存已热）

| 模块 | 导入墙钟 | 说明 |
|---|---|---|
| `utils.ast.constraints` | **0.037 s** | 零引擎依赖设计的收益，**快 20 倍** |
| `core` | 0.545 s | |
| `utils.ast.v2` | **0.804 s** | 主要来自 numba 0.445 s + talib 0.572 s |
| `utils.mcts.v2` | 0.821 s | |
| `utils.gp.v51` | 0.841 s | |
| `signals.v5` | 0.893 s | |
| `factor.v6` | 0.892 s | |
| 裸 `numba` | 0.445 s | |
| 裸 `talib` | 0.572 s | |
| 裸 `pandas` | 0.559 s | |

一个同时用 GP + 因子回测的脚本，光导入就要 ~2.5–3 s。这是 §4.2 中 lazy import 那条的量化依据。

### 1.4 numba 使用面（实测）

```
utils/ast/v2/functions.py : 83 个 @njit   其中 cache=True 30 处
                            nogil=0  parallel=0  prange=0  fastmath=0
全库含 numba 的文件        : 7 个（库内仅 dsl.py + functions.py；其余 5 个在 tmp/）
```

**两个结论**：
1. **numba 面很窄**（2 个库文件）→ 依赖风险可控，未来若要换后端是可行的（但见 §3.1 的门槛）。
2. **完全没有任何并行/线程意识**（nogil / parallel / prange 全为 0）→ §4 的全部并行优化都是「新能力」，不是「调参」。
3. **53/83 个内核裸 `@njit`（无 `cache=True`）** → 每个新进程首次调用都要重新 JIT，冷缓存实测多花 ~2.6 s/进程（见 §4.1④）。

---

## 2. 问题汇总（逐条详述）

> **清单在文首「待办」节**；本节给出每条的证据、位置与复现方式。标 ⭐ 的为本轮（2026-09-30 接口审计）新增。

### P0 详述 —— 必须立即处理

#### P0-1 · TA 类特征遇一次缺失后**永久失效**，且**完全不可观测**

> ⚠ **2026-09-30 修订**：本条初版写作「13 个 TA-Lib 特征…修法：先 ffill 再调 talib」。**经复测，那一版有三处错**——数量多算（`atr`/`natr`/`adx` 不在内）、责任方判错（9 个的 ft2 包装层是纯直通，**无可改代码**）、修法方向错（**ffill 是造数据**）。下表为复测后的准确版本。

**复测方法**：T=120，`x[60]=NaN`，统计 `idx 61..119` 的有限值个数（共 59）；分别测「仅 CLOSE 缺」与「整根 OHLC 全缺」两种情形；**同一输入同时跑裸 `talib.*` 与 ft2 包装层**，以确定责任方。

| 特征 | 仅 CLOSE 缺 | OHLC 全缺 | ft2 包装层 | 责任方 |
|---|---|---|---|---|
| `rsi` `bb_width` `stddev` `var` `macd` `trima` `kama` `wma` `dema` | **0/59 永久 NaN** | 0/59 | **纯直通，零 ft2 逻辑** | **TA-Lib** |
| `ema` `wilder_smooth` | 0/59 永久 NaN | 0/59 | **ft2 自有递归**，显式 `if np.isnan(r[i-1]): r[i]=np.nan` | **ft2**（刻意抄 talib 语义，注释 `1643-1645` 自陈） |
| `atr` `natr` `adx` | **59/59 可恢复** | 0/59 | 纯直通 | TA-Lib（整根 bar 缺失时 TR 无定义，**该行为基本正确**） |
| `hv` | **59/59 可恢复** | 59/59 | **ft2 自实现**（`_hv_std` 取有效值算 `nanstd`） | 已于 2026-07-09 修复（注释 `1729-1730`） |
| `atr_sma` `cci` `tsf` `linearreg` | 可恢复 | — | — | — |

**裸 talib 对照**（证明责任方不在 ft2）：仅 CLOSE 缺时，`talib.RSI/STDDEV/VAR/BBANDS/MACD/TRIMA/KAMA/WMA/DEMA/SMA/EMA` = 0/59，而 `talib.ATR/NATR/ADX` = **59/59**。**ft2 包装层与裸 talib 结果完全一致 → 包装层没有引入任何问题。**

| 项 | 结论 |
|---|---|
| **数值本身** | **不是 bug**。永久 NaN 是 TA-Lib 对 running-accumulator 指标的**既定语义**；9 个的 ft2 侧是纯直通（如 `_feature_var:1753-1756` 全文只有一行 `return talib.VAR(c, timeperiod=period)`），**ft2 没有任何可改的代码** |
| **初版修法「ffill」是错的** | **造数据**。停牌价是**未知**，不是持平；ffill 之后因子值变成「我假设价格不变」的函数。且它会**改变历史因子值** |
| **ft2 真能改的只有 2 个** | `ema` / `wilder_smooth`（`functions.py:1624-1658`），NaN 传播是 ft2 自己的选择。但改了会**与 talib 不一致** → 需要明确的产品决策 |
| **唯一不改语义就改对的技术路线** | **segment-wise 求值**：按缺失切段 → 每段独立调 talib（**talib 原生支持 2D 按列计算，可一次批量**）→ 再按「回看窗口是否跨缺失」重新掩码。不造数据、不碰 TA-Lib。**但它会改变数值**（等于换了一套口径）→ 仍是**决策**而非修复 |
| **那为什么还是 P0** | 因为**完全不可观测**：停牌一次 → 该股该因子后面全 NaN → 下游只表现为「这个股没排名」，看起来像「因子没信号」而不是数据问题。`审核报告.md` **P1-A 只修了 `hv`**、**P3-N18 把它误述为「前导 NaN」**（实际是任意中段），这一类被识别过、被误判、至今仍在 |
| **正确的动作（降级为可观测性 + 文档）** | ① `AI.md`「关键语义」表补一条：明确列出哪些原语遇缺失会永久失效；② 加**因子覆盖率 / NaN 占比**报告，让这类失效**可被看见**；③ 若要换语义，走 §4.3 的「**NaN 政策单一事实来源**」统一做，并作为**产品决策**（会改历史因子值）单独过闸，**不要逐个原语改** |
| **验收** | 覆盖率报告能对 `rsi` 与 `hv` 给出显著不同的 NaN 占比（前者遇缺失后永久、后者不）；`AI.md` 语义表与实测逐条一致 |

#### P0-2 · 7 个原语是纯 Python 循环，慢 500–1000 倍 → GP 出现**静默的选择偏置**

| 项 | 内容 |
|---|---|
| 位置 | `utils/ast/v2/functions.py`：`ts_ar_resid:1325-1361`、`_feature_hv`（`hv`）、`expanding_mean/std/median/percentile`、`_persist:243-244`、`_feature_ema:1652-1657`、`_wilder_smooth:1631-1637` |
| 证据 | **实测**（T=1200、N=200；对 GP v51 默认池 89 个原语按 `TreeGenConfig._flat_pool` 采样权重联表，88/89 测到成本）：**单次函数调用的期望成本 205.3 ms，其中前 5 名占 85.7%**。明细见 [§4.0](#40-瓶颈定位实测优先于一切优化方案) |
| 根因 | 实现是 **O(n·d) 的 Python 层逐 bar 循环**（`ts_ar_resid` 是逐窗 `lstsq`），而非 O(1) 递推或闭式。`functions.py:170` 的头注释声称「`ts_*`/`cs_*` 全 numba」——**这句话对这 7 个是错的**（与 P3 的注释漂移同源） |
| 失败形态 | **不产生错值**，但产生**分布偏置**：一个 6 节点树若含 `ts_ar_resid`，该节点单独耗时 **6.2 秒**（其他个体的 100–500 倍）。GP 的选择压力会**系统性地淘汰所有使用 `expanding_*` / `hv` / `ts_ar_resid` 的表达式**——不是因为它们差，而是因为慢。**与 P0-1 同属「机制正常、结果被静默扭曲」类** |
| 为什么一直没发现 | 这 7 个原语**没有一个被标 `non_searchable`**——排除机制存在（diagnostic 类在用），但「慢」从未被当作排除理由；且它们仍能正常求值，**不报错、不告警、结果正确**，只是慢 |
| 修法 | 分三层，见 §4.0：① 有闭式的（`expanding_mean/std`、`hv`、`persist`）改 numpy 闭式 O(n)；② 无闭式的（`expanding_median/percentile`）改 `pandas.expanding()` 的 C 实现或 numba 化；③ `ts_ar_resid` 单独决策（批量 `lstsq` / numba 化 / 移出搜索池） |
| 验收 | ① **逐位一致**：闭式改写会改变浮点累加顺序，不能用 `atol=0`，需按原语记录容差并说明来源；② 复测全池期望成本 **< 20 ms**；③ 固定 seed 的 GP 对照，确认搜索分布偏置消失 |

> ⚠ 严格说它不产生**错值**，属「分布被静默扭曲」。若关注点只是数值正确性，可降为 P1；但在「GP 搜不出东西 / 搜出来的因子高度同质」这一语境下，它是首要嫌疑。

---

### P1 详述 —— 结果可信度 / 契约完整性

**⭐ P1-10 · 版本边界的覆盖范围未定义** → **✅ 架构已定（2026-09-30）**

**决策（你的定法）**：`utils/ast/constraints.py`（范围声明 / 搜索空间契约）与 `utils/ast/surgery.py`（AST 拼接）是**外部功能层，不属于 ast.v2 核心**。ast.v2 核心只负责**自己的原语与算法**，并对外提供**标准化消费接口**。

→ 因此**原 P1-10 不是缺口，而是该写进规则的边界**。已撤销，剩余动作全部降为 P3 文档/P2 卫生（见下）。

**决策带来的两个必须写清的前提**（否则"跨版本稳定"会变成空话）：

| 模块 | 对 ast.v2 的依赖 | 稳定性成立的条件 |
|---|---|---|
| `utils/ast/surgery.py` | **零依赖**（实测：不 import 任何 `utils.ast.v2` / `.registry` / `.dsl`；只用 stdlib `ast`/`copy`/`typing`） | ✅ **真正独立**，可无条件跨版本 |
| `utils/ast/constraints.py` | **4 个契约面名字**：`FUNC_REGISTRY`、`FUNC_CATEGORIES`、`VALID_FUNC_CATEGORIES`、`is_valid_variable`（`constraints.py:531/790-791/1085`），**全部已在 `__all__` 内** | ⚠️ **有条件** —— 跨版本稳定**只在这 4 个名字被保留的前提下成立**，不是无条件 |

**剩余动作（降级）**：

| 级别 | 动作 | 说明 |
|---|---|---|
| **P3** | 在 `utils/ast/v2/__init__.py` 的「版本边界」段落**明确写出**：拼接与范围声明属外部层，跨版本稳定 | 纯文档。**目的是让下一个人（包括以后的 AI）不再把它当缺口反复上报** |
| **P2-20** | **已核实（2026-09-30，AST 精确解析 import 语句）**：从 `utils.ast.surgery` 被 import 的**全部是私有名、公共名零消费** —— `_canonicalize_key`(9) `_simplify_ast`(8) `_collect_replaceable`(7) `_expr_str`(7) `_replace_subtree`(7) `_parent_map`(3) `_extract_subtrees`(2) `_walk_nodes`(1)，横跨 **14 个模块**（`gp/v5`冻结·`gp/v6`·`gp/v51`×6·`mcts/v2`×3·`search/orchestrator`）。对照组 `constraints.py`：**15 个公共名、零私有名**，8 个模块 → 契约健康 | ① 提为公共名（改 12 处 import，**会触及冻结层 gp v5/v6，需明确授权**）；② 明确记为「surgery 内部件，上层引擎直取」并接受变动风险 | 与 2026-09-30 的 v2 收口纪律**对称**：零消费的移出契约面，**多方消费的应进公共面**。`surgery.py` 是外部层，外部层之间不该互取私有名。**本轮处置：只在 `utils/ast/AI.md` 如实记录，零代码改动**（你 2026-09-30 决定） |
| **P3** | 在文档里标注「跨版本稳定」的前置条件是那 4 个契约面名字 | 防将来有人为改名/删名时误伤外部层 |

> **方法论备注**：本条最初被我写成「版本边界只划了一半 / 缺口」，是**定性过头** —— 准确说法是「规则未定义覆盖范围」，且经你明确后确认现状**本就是设计意图**。与本轮另一次误判（把 ALPHA191 素材名与规范不同当成 ast.v2 缺陷）同类：**先确认"是否违规/是否设计意图"，再定级**。
| 修法 | 改公式名为 `reg_*`（**不加别名**，符合「一个语义一个名字」），纯数据修正 |

**⭐ P1-10 · 版本边界只划了一半**

#### P1-1 · 滚动原语 NaN 政策在同一算子族内自相矛盾

**实测**（全原语扫描，当前 bar = NaN）：**32 个返回值，约 40 个返回 NaN**，无任何文档规则。

决定性对照 —— 同一日、同一停牌状态（B 列最后 3 日 `CLOSE=NaN`）：

| 表达式 | 停牌日原值 | `cs_rank` 后 | 后果 |
|---|---|---|---|
| `ts_mean(CLOSE,5)` | 51.55 | **0.5000** | **可被选入组合** |
| `ts_std(CLOSE,5)` | 0.4341 | **0.5000** | **可被选入组合** |
| `ts_rank(CLOSE,5)` | NaN | NaN | 被跳过 |
| `ts_delta(CLOSE,5)` | NaN | NaN | 被跳过 |
| `ts_zscore(CLOSE,20)` | NaN | NaN | 被跳过 |
| `stddev(CLOSE,20)` | NaN | NaN | 被跳过 |

**同族内不一致清单（实测）**

| 情形 | A 处理 | B 处理 |
|---|---|---|
| 当前 bar NaN | `ts_mean/ts_std/ts_sum/ts_min/ts_max/ts_median/ts_quantile/ts_skew/ts_kurt/ts_corr/ts_cov/ts_decay_linear/expanding_*/hv/vol_ratio/amt_ratio/...` → **返回值** | `ts_rank/ts_delta/ts_zscore/ts_scale/ts_resid/ts_roc/stddev/var/reg_resid/...` → **NaN** |
| std≈0 | `cs_zscore` → **0.0** | `ts_zscore/ts_corr/ts_skew/ts_kurt` → **NaN** |
| 当前 bar NaN 且窗口 `sum|x|≈0` | `ts_scale([1,0,nan,0],2)` → **`[nan,0,0,0]`** | 同输入 `ts_zscore` → `[nan,-0.707,nan,nan]` |
| 窗口最小有效值 | `ts_corr/ts_cov` 要 `cnt>=3` | `ts_std` 只要 `cnt>=2` |

**判断**：「跳过 NaN」是**有意设计**（WQ 式口径；你们 P1-A 修 `hv` 时刻意选了跳过）。但它**没有被文档化**——`AI.md` 的「关键语义」只列了「守」的那一半，读者会以为「守」是通则。

**修法（必须显式二选一）**
- ① 统一为「跳过 NaN」→ 需改 `ts_rank/ts_delta/ts_zscore/stddev/var/...` 守方，**破坏 AI.md 已承诺语义**；
- ② **保留现状 + 写进 `AI.md`「关键语义」表**，各自说明适用场景，并明确「停牌 bar 仍会产出因子值、可被选入组合」这一后果（推荐）。
- 无论选哪条，建议在组合构建侧显式排除不可交易 bar。

#### P1-2 · 参数（实参个数 / 值域）只有生成侧一道闸

**实测**

```
ts_resid(CLOSE, VOLUME, 60)   validate_expression → valid=True    eval_panel → 全 NaN（静默）
ts_mean(CLOSE)                validate_expression → valid=True    eval_panel → 全 NaN（静默）
ts_mean()                     valid=True                          全 NaN（静默）
cs_rank(CLOSE, 5, 7)          valid=True                          TypeError（响亮）
```

- `parse_expression` 只查**函数名与变量名**，**不查实参个数**；
- `ts_*` 族的错误被 `eval_colwise` 的 `except Exception` 吞成**整列 NaN**（批量/搜索默认路径），`cs_*` 族却在变换期抛裸 `TypeError` → **同一类错误两种失败形态**；
- `validate_expression` 是 `AI.md` 指定的「LLM 前置校验」，却对**不可求值**的表达式回 `valid=True`。

**值域同样缺闸**（与子代理 B 独立互证，**已复核**）：

```
cs_winsorize.std 声明域 [2.0, 5.0]  →  -3.0 静默接受(整行变最大值)   0.0 静默接受(整行变均值)
cs_scale.scale   声明域 [0.5, 2.0]  →  -2.0 静默接受(输出整体反号)   5.0 静默接受
signed_power(CLOSE, 100.0)          →  1.27e130（声明 exponent∈[0.5,4]）
```

`ParamRange` 全库**只在** `utils/gp/*/tree_gen.py`（采样侧）被读，`utils/ast/constraints.py` 里 **0 处引用**。
这是契约 7「一份声明、两道闸」在**参数维度**缺第二道闸 —— 与已修过的 P0-1「缺失伪装极值」同类。

**修法**：`dsl.py:205-214`（`_check_node_safety`）对 `ast.Call` 增加 arity 与值域校验，越界抛 `DSLSecurityError`（**不钳位**）；`eval_colwise` 的 `except Exception` 收窄到数据类异常，`TypeError/AttributeError` 视为契约错误上抛。

**2026-10-02 补充的 3 点细节**（原修法方向正确，落地前必须补齐，否则会造出第二套口径）：

| # | 补充 | 理由 |
|---|---|---|
| (a) | **arity 计数器的唯一真相 = `registry._callee_arity(spec)`**（内部走 `_infer_params`，口径 `data + pool + ranges`）。**不得在 `dsl.py` 里另写 `data_args + _count_pool_args(...)`** | 宏的 callee **没有 Python 签名**（`macro_func(*vals)`），只能从 spec 推导；`TypeConstraint._n_window` 已经栽过一次同样的坑（只数 `param_pool`、漏 `param_ranges`，详见 P2-30）——同一纪律不能散落三处。注意 `dsl.py ← registry` 是单向依赖，**查 spec 不违反**，但反向 import 不行 |
| (b) | **值域校验只对「字面常量实参」可行**，须在方案文本写明这一边界 | 实参是子树（`cs_winsorize(ts_mean(CLOSE,5), 0.5)`）时静态不可知。处置：**常量越界 → 报错；非常量实参 → 不校验**（不静默通过、不钳位、不猜测），并在错误文案里说明为何放行。`ParamRange.pool` 存在时按集合判定，非 pool 才用 `min_val/max_val` |
| (c) | **只修 parse 侧不够，宏闭包自身的参数契约是 Python 调用层问题** | 宏调宏是 `_eval_node` → `func(*args)` **直呼 callable**，宏体在注册期已过 `_check_node_safety` 一次，但**调用期的实参绑定不再经过它**。所以 parse 侧 arity 闸只能拦住「宏出现在表达式里」的那一层；`macro_func(*vals)` 闭包仍会静默吞参。**两处必须一起修**，且第 (c) 项即 P1-13 的修法 A |

> 补充说明 (c) 的边界：只要 P1-13 修法 A 落地（`macro_func` 装 `inspect.Signature`），闭包侧就与原语同源，`_check_node_safety` 侧只需补「表达式顶层」这一层；反之若只做 P1-2 不做 P1-13，**宏路径仍是单道闸**，P1-2 的验收必须显式声明这一残余缺口。

#### P1-3 · `_node_depth` 不是深度（我 + 子代理 C 双重独立复现）

| 项 | 内容 |
|---|---|
| 位置 | `utils/ast/signature.py:140-148`（被 `:134` 与 `:197` 消费） |
| 证据 | **实测**：`ts_mean(CLOSE,20) + ts_std(OPEN,5) * ts_max(HIGH,3)` → `ts_std(OPEN,5)` 真 depth=3 而 `_node_depth`=**5**；同层 `ts_max(HIGH,3)` 同样错，**错判 2/5** |
| 子代理强化证据 | 同一棵树登记 12 次后，`ts_corr(CLOSE,VOLUME,20)`（12/12 出现）**count=0 / `is_frequent=False`**，而更浅的 `ts_rank(...)` count=12 |
| 根因 | 遍历 `ast.walk(tree)` 并对每个节点 `depth += 1`，命中父节点时 `return depth + 1` → 返回的是**父节点在 BFS 序列中的位置**，不是深度 |
| 影响 | `FrequentSubtreeMonitor` 的频率表、MCTS 频繁子树回避（`mcts/v2/tree.py:113-119`）、以及**你正在做的「频繁子树 → 宏候选」工作流**全部建立在错误统计上——系统性漏掉「多原语深层组合」这类最有宏化价值的候选，而浅层成品被高估 |
| 修法 | 一次 O(n) 建 `id(node)→depth` 表替换逐节点 O(n²) 实现；`_note_samples` 同步改用同一张表（它现在把 `2 <= d <= 4` 硬编码了一遍，与 `extract_all_subtrees` 的默认参数重复 → 改默认值即静默分叉） |
| 验收 | 对已知结构的表达式断言每个节点的真实 depth；修复后跑一次同 seed MCTS 对照，确认回避集合变化符合预期 |

#### P1-4 · 宏体走**原生 Python 语义**，DSL 算子语义全丢（**求值语义已修，参数契约未验收**）

| 项 | 内容 |
|---|---|
| 位置 | ~~`registry.py:621-642`（`exec(compile(...))`）~~ → **已随方案 C 移除**，现行实现见 §6.13 |
| 证据 | **实测**：`m_and(x,y)` → `ValueError: 数组真值歧义`，而**同一表达式内联走 DSL** → `[1., -1., -3.]`；`x ** 15` 宏给 32768 而 DSL 给 **1024**（`dsl.py:155` 底数钳 ±1e6、指数钳 ±10）；`x / y`（y=0）宏给 `inf` 而 DSL 给 `nan`（`_safe_div`） |
| 影响 | `AI.md:147` 承诺宏「自动继承原语 NaN/冷启动政策」——**原语调用层成立，算符层不成立**。「`**` 静默钳位」本是我的独立发现（GP 不生成 `**`、compact 语法出口也不 advertise，故当时只判 P3 潜在坑），**但宏是它的活暴露路径** |
| 修法 | ✅ **已修 2026-09-30（方案 C，§6.13）**：宏体改为经 `dsl._eval_node` 求值，宏体与 DSL 求值层共用同一份算子实现；`test_macro_semantic_parity` 锁定「宏 vs 手写展开**位级一致**」（含退化数据） |

##### ⚠️ 验收盲区（2026-10-02 复核发现）

**方案 C 锁住的是「求值语义」，不是「参数契约」。** 两者是不同层面，方案 C 未触及后者，而回归套件**没有一条覆盖参数层**（现有 3 条宏用例分别是：`test_macro_semantic_parity` 求值位级一致 / `test_macro_body_arity_checked` 宏**体内部**调用的 arity / `test_p2_n6_macro_hot_register_visibility` 热注册可见性 —— **全是宏注册期与求值期，没有一条测「调用方怎么传实参」**）。

因此「P1-4 已修」是**不完整的**。缺口的 4 项已入册为 **P1-13**，根因与修法见 P1-13 详述。**验收脚本**：`tmp/probe_macro_contract_20261002.py`（4 项逐条实测）+ `tmp/eval_macro_param_consistency.py`。

> 这类盲区的通用教训：一个修复项的「已修」判定必须区分**它声称修的层**与**同一对象上相邻的层**。方案 C 的 docstring 与测试名（`test_macro_semantic_parity`）其实已经诚实地限定在求值语义，是汇总表在引用时把范围放大了。

#### ~~P1-5~~ · ~~`register()` 失败**不原子**，会污染活着的宏命名空间~~ → 🗑️ **obsolete（2026-10-02 重测）**

**原记录**：位置 `registry.py:255-275`（**先 compile，后校验 category/arity**，异常路径无回滚）；证据 `一次抛 ValueError 的 register('ts_mean','x*0+123','ts_function',...) 之后，先前正常的 m_uses_mean 立刻变成 TypeError: ts_mean() takes 1 positional argument but 2 were given`。

**为什么过期**：原缺陷的**载体就是 `_MACRO_NAMESPACE`** —— 那时宏体被 `exec` 编译进一个独立命名空间并持有 `FUNC_REGISTRY` 快照，失败注册写坏的是那份快照。**2026-09-30 方案 C 已把 `_MACRO_NAMESPACE` 硬删除**（`registry.py:118` 留痕），宏体改经 `dsl._eval_node` 直查 `FUNC_REGISTRY` —— **没有第二个可失同步的命名空间，也就没有可污染的对象**。原证据的机制整类消失。

**2026-10-02 重测**（`tmp/recheck_p1_5_20261002.py`，四项全过）：

| 核查项 | 结果 |
|---|---|
| ① 污染载体是否还在 | `hasattr(registry, '_MACRO_NAMESPACE')` → **False**（方案 C 已删） |
| ② **原复现脚本原样重跑** | 失败注册照常抛 `ValueError: 无效函数分类 'ts_function'`；但 `m_uses_mean` 失败前后求值**逐位一致** → **不再复现污染** |
| ③ 全局状态残留 | 四类失败注册（宏体 arity 不符 / 引用未注册函数 / 引用数据变量 / 语法错误）逐一触发后，`FUNC_REGISTRY` **新增=无 丢失=无**，`FUNC_CATEGORIES` **变化=无** |
| ④ 覆写既有宏的原子性 | 失败覆盖后 `m_atomic` 仍可求值且逐位一致 |

**代码路径复核**（与重测互证）：`registry.register()` 的 `data_args` 规范化（:259）→ 宏体校验/编译（:261-266）→ category 校验（:272-279）→ arity 校验（:281）→ **`FUNC_REGISTRY[...] = FunctionSpec(...)`（:285）**，**全部抛错点都在赋值之前**；`_compile_macro`（:646-692）只构造闭包 + 设 `__name__/__doc__`，**无任何全局写**。

**结论**：🗑️ **标记 obsolete，不进 Phase 2**。原修法（校验前移 / 临时 dict）**已被方案 C 的架构变更顺带解决**，无需再做任何代码改动。
**留档理由**（防同类误判复犯）：本次是我自己的记录过期 —— 它写于 exec 时代，方案 C 落地时**没有回头核对它**。**架构级变更（删除共享状态载体）会让一批「非架构性」缺陷记录集体失效，必须逐条重测而不是默认继承。**

#### P1-13 ⭐新 · 宏的 DSL 调用参数契约与原语不同构（2026-10-02 实测）

**背景**：P1-4 的方案 C 修的是**求值语义**（算符分叉），本项是**参数契约**（调用方怎么传实参）—— 两个层面，方案 C 未触及。根因与 P1-4 同源于 `registry.py`，但表现与修法完全独立。

**唯一根因**：`registry.py:686` 的 `macro_func(*vals)` 是**无签名闭包**。原语走 `func(*args, **kwargs)` 由 Python 解释器承担实参绑定，宏走这个 varargs 闭包 —— **没有任何一层做绑定校验**，且 `_check_param_arity`（:217）见 VAR_POSITIONAL 即 `return`，注册期也不拦。

```python
# utils/ast/v2/registry.py:686-687
    def macro_func(*vals):
        return _eval_node(body_node, dict(zip(keys, vals)))
```

**四项实测**（对照同形态原语 `ts_cov(x,y,d)` 与内置宏 `beta(x,y,d)`，`tmp/probe_macro_contract_20261002.py`）：

| # | 调用形态 | 原语 `ts_cov` | 宏 `beta` | 判定 |
|:--|:--|:--|:--|:--|
| 1 | `f(CLOSE, VWAP, 20, 5)` | `TypeError: takes 3 positional arguments but 4 were given` | **OK，输出与正确 3 参调用逐位一致** | ❌ **静默算错** |
| 2 | 形参声明了但宏体不用 | `lambda x,d: x+1` + `param_pool=[20,60]` 注册放行，20/60 逐位一致 | 同样放行，`(HIGH,20)`==`(HIGH,60)` | ❌ **主线生效**（对 2 原语对称） |
| 3 | `f(CLOSE, VWAP)` | `TypeError: missing 1 required positional argument: 'd'` | `KeyError: "变量 '_mp_d' 不在数据字典中…"` | ❌ **内部名泄漏** |
| 4 | `f(x=CLOSE, y=VWAP, d=20)` | OK | `TypeError: got an unexpected keyword argument 'x'` | ❌ **契约缺口** |

**可达面已核**（避免高估）：① GP / MCTS **不会**触发 1/3/4 —— 两者都按 spec 布局 `[data][pool][ranges]` 精确造参，实测 GP 生成 `beta(...)` 的实参个数集合恒为 `{3}`；② **第 2 项是唯一在搜索主线上真实生效的缺陷**，且触发门槛极低（作者改宏体远比改函数体频繁，删掉宏体里的 `d` 却忘删 `param_pool` 即中招；宏还会被选为自身子树目标，形成与参数完全无关的死搜索路径）；③ 第 4 项的前提成立 —— `spec.py:451` 语法出口原文就是 `Functions: func(arg1, arg2, kw=val)`，LLM 看得见宏名 + 看得见 `kw=val`。

**修法（一次改动消 1/3/4）**：

```python
    # [修复] 2026-10-02 P1-13: 无签名闭包是调用契约的唯一根因。
    #   原 macro_func(*vals) 三宗罪: 多余实参被 zip 静默截断 / 缺参报出内部
    #   `_mp_` 绑定名 / 关键字无处安放。改由 inspect.Signature 承担绑定 ——
    #   报错形态与原语 (Python 自己的绑定规则) 同源, __signature__ 顺带修好
    #   「消费方内省 spec.func 签名退化」的缺口。
    #   热路径 (GP 生成的精确 arity 位置调用) 不进 bind 分支, 开销与改前逐字相同。
    n_params = len(params)
    sig = inspect.Signature([
        inspect.Parameter(p, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        for p in (p_.lower() for p_ in params)   # 与 keys 的 lower() 口径一致
    ])

    def macro_func(*vals, **kwargs):
        if kwargs or len(vals) != n_params:
            bound = sig.bind(*vals, **kwargs)   # 违规 → TypeError, 与原语同形态
            vals = bound.args
        return _eval_node(body_node, dict(zip(keys, vals)))

    macro_func.__name__ = name
    macro_func.__signature__ = sig             # 消费方内省拿到具名形参
```

**修法（第 2 项，需独立改动）**：`_validate_macro_body` 的校验是**单向**的 —— 只验「引用的名字 ⊆ 声明的形参」（:633），不验反向。补一条「声明的形参必须全部被宏体引用」，否则 `param_pool` / `param_ranges` 变成**死参数**（GP 花权重采出不影响输出的值）。**对称性说明**：原语侧有同款缺口，但原语函数体是 Python 代码，判定「形参未使用」需字节码分析（`co_varnames` 只给形参名、`co_names` 只给全局名），成本远超收益 → **只对宏设卡**，原语侧记为已知限制。

**明确不做**（防范围蔓延）：不给宏加 `**kwargs` 自由转发（会打破 `AI.md:182`「参数封闭」纪律，且让宏体可引用未声明名字 —— 正是第 2 项的病根）；不删 `FunctionSpec.macro_body` 字段（`is_macro`/`list_macros`/`macro_to_str` 与 `mcts/v1/config.py:47` 的判据）；不借机统一 `mcts/actions._get_func_arity` 的 `(n_data, n_window)` 二元组口径（语义不同，合并会引入新偏差）。

**验收**：① 4 项逐条固化用例（含一条断言**报错消息中不出现 `_mp_`**）；② 与同形态原语的**对称性断言**（4 种调用形态双方行为一致）；③ `beta` 宏 vs 手写展开 `ts_cov/(ts_std**2)` 须 `max|diff| = 0`（1D 与 2D 面板两路）；④ GP 参数域 4000 次生成 + 3000 次变异**越界数须仍为 0**（`tmp/probe_gp_macro_filter_20261002.py`）；⑤ 兼容性闸门结论：全库 `macro_body` 仅 `registry.py` + `mcts/v1/config.py`（只读判断），宏名 `beta(` 零业务调用 → **不破兼容，历史 SR 不受影响**。

**影响面与优先级**（定 Phase 1e 内的排序依据）：

| 编号 | 级别 | 失败形态 | 可达路径 | 影响 |
|:--|:--|:--|:--|:--|
| ① 多余实参 | **P1** | 🔴 **静默算错** | 手写表达式 / LLM 生成 | 写错 arity 却不报错，错误表达式正常进入回测与搜索，无任何信号 |
| ② 死参数 | **P1** | 🟠 无声降质 | **GP / MCTS 主线** | 死参数消耗 GP 权重预算；宏成为自身子树目标，形成与参数完全无关的死搜索路径 |
| ③ 缺参 `_mp_` | P2 | 🟡 明确报错但不可读 | 手写 / LLM | 报错泄露内部绑定前缀 `_mp_`，消费端无法据此定位问题 |
| ④ 关键字不支持 | P2 | 🟡 明确报错 | 手写 / LLM | 语法出口 `spec.py:451` 明写 `func(arg1, arg2, kw=val)`，LLM 看得见宏名 + 看得见 `kw=val`，写了必炸 |

**实施批次**（「装签名」一处改动同时消掉多余实参 / 缺参 / 关键字三项；「死参数」需独立改动）：

| 批次 | 内容 | 文件 | 消除 | 可独立回退 |
|:--|:--|:--|:--|:--:|
| **1a** | 装 `inspect.Signature`（含快路径守卫） | `utils/ast/v2/registry.py::_compile_macro` | 多余实参 / 缺参 / 关键字 三项 | ✅ |
| **1b** | 形参必须全被引用的注册期校验 | `utils/ast/v2/registry.py::_validate_macro_body` | 死参数 | ✅ 与 1a 互不依赖 |
| **2** | `TypeConstraint` 补 `param_ranges` | `utils/ast/constraints.py::_n_window` | P2-30 | ✅ |

批次 1（1a+1b）单独交付即消除全部静默算错与主线降质项；批次 2 为潜伏项，可择期。三者无数据迁移、无持久化状态、无注册表文件变更，回退无残留。

**兼容性闸门（AGENTS.md 2026-09-17）**：

| 项 | 结论 |
|:--|:--|
| ① grep 全库调用点 | `macro_body` 仅 `registry.py` + `mcts/v1/config.py:47`（只读判断）；宏名 `beta(` 仅 `AI.md:165` 的 `macro_to_str` 示例（非调用）；`register_macro` 调用点仅 `regression_test.py`（3 个临时宏均合规）；`TypeConstraint` 构造点仅 `constraints.py:542`。**无「主线业务代码 / 冻结层 / `skills/` / 文档示例 / 用户脚本」命中破坏面** |
| ② 回测结果可比性 | 合法 arity 位置调用**不进 `bind` 分支**，代码路径与改前逐字相同 → **历史 SR 与既有结论不作废**；死参数检查只作用于注册期，现存唯一内置宏 `beta` 三参数全引用，合规 → 零影响；`TypeConstraint` 潜伏未启用 → 对 GP/MCTS 零影响。**✅ 不破** |
| ③ 失败形态 | ① 静默吞参 → `TypeError`（**静默算错已消除**，闸门第 ③ 条硬要求）；② 注册放行 → 注册期报错；P2-30 拒绝合法 + 放行非法 → 两端都正确。**三处均改善** |
| ④ 回退成本 | `registry.py` 两个单函数 + `constraints.py` 单静态方法；**无数据结构变更、无注册表格式变更、无跨模块签名变更**，逐条 revert 即可，回退无残留 |

**回归验证清单**（新增用例写入 `utils/ast/v2/regression_test.py`）：

| 用例名 | 断言 |
|:--|:--|
| `test_macro_call_contract_parity` | 同形态 (宏, 原语) 对照 4 种调用形态：① 正常 3 参**逐位一致**；② 多 1 参 → 双方均 `TypeError`；③ 缺 1 参 → 双方均 `TypeError` 且消息含缺失形参名；④ `d=20` 关键字 → 双方均成功且逐位一致。**且断言报错消息中不出现 `_mp_`** |
| `test_macro_declared_params_all_used` | `register_macro(..., data_args=1, param_pool=[20])` 配宏体 `'x + 1'` → 注册期 `DSLSecurityError`；改宏体为 `'ts_zscore(x, d)'` → 注册成功 |
| `test_macro_signature_introspection` | `inspect.signature(spec.func)` 对宏返回具名形参 `(x, y, d)`，与同形态原语一致 |
| `test_type_constraint_arity_with_ranges` | TYPED 层：`ts_quantile(CLOSE,20,0.5)` **通过**；`ts_quantile(CLOSE,20)` **拒绝** |

> **落实提醒（两条断言互为条件，缺一不可）**：
> ③ 缺参这条要**同时**断言两件事 —— 消息**含**明文形参名（`'d'`）、消息**不含**内部绑定前缀（`_mp_`）。`sig.bind` 天然满足前者（产出 `missing a required argument: 'd'`，与原语 `missing 1 required positional argument: 'd'` 同一信息量），**天然满足后者**（不再经 `dict(zip(keys, vals))` 缺项 → 无 `_mp_d` 查表失败路径）。两条都写死，防止将来有人为"提速"把 `bind` 换成手写 arity 比较而悄悄退化回 `KeyError: '_mp_d'`。

**不得破坏的既有回归**：`test_macro_semantic_parity`（宏 vs 手写位级一致，含退化数据）/ `test_macro_body_arity_checked`（宏体 arity 注册期拦截）/ `test_p2_n6_macro_hot_register_visibility`（热注册可见性）/ 契约面守卫 `test_contract_surface_exact`。

**文档同步项**（随实施一并完成）：

| 文件 | 动作 |
|:--|:--|
| `utils/ast/AI.md` 宏准入纪律（§L178-195） | ✅ **已改**：插入新第 3 条 **「声明即契约」**，原 3–8 条顺延为 4–9；第 7 条（拼写纪律）的大小写限制改写为「已被纪律 3 夹逼」；新增「宏的调用契约（与原语完全同构）」小节含 4 种调用形态示例 + 原语侧不对称说明 |
| `utils/ast/AI.md` 宏系统（§L154-168） | ✅ **已改**：调用契约已并入上方新增小节「宏的调用契约（与原语完全同构）」 |
| `utils/ast/v2/审核报告.md` | ✅ **已改**：追加「宏调用契约轮」小节，登记 N21–N25 的修复留痕（该文档是问题台账，本文档只负责修法） |

**证据脚本**（全部可复跑）：

| 脚本 | 覆盖 |
|:--|:--|
| `tmp/probe_macro_contract_20261002.py` | **本条 4 项差异逐条实测** |
| `tmp/probe_dead_param_sym_20261002.py` | ② 的原语侧对称性核查 + GP 可达面核查 |
| `tmp/probe_macro_equiv_20261002.py` / `probe_macro_equiv2_20261002.py` / `probe_macro_panel_20261002.py` | 宏/原语 FunctionSpec 同构、位级一致性、`cs_*` 边界、多值参数池、面板路径 |
| `tmp/probe_gp_macro_filter_20261002.py` | GP 参数域（生成 + 变异）越界数、变量闭集两层过滤 |
| `tmp/recheck_p1_5_20261002.py` | P1-5 obsolete 的重测证据 |

> 运行环境备注：本机沙箱下子进程无工作区写权限，numba `cache=True` 的 `__pycache__` 落盘会失败。跑这些脚本需设 `NUMBA_CACHE_DIR` 指向可写目录（如系统 temp），否则 import `functions.py` 即报 `cannot cache function ... no locator available`。

#### P1-6 · MCTS v2 明文白名单可绕过诊断类隔离，`non_searchable_functions()` **零调用者**（**已复核**）

```
EngineConfig(allowed_functions={'granger_f'}, allowed_variables={'CLOSE'})
  → 接受, allowed_functions=['granger_f']          ← 诊断原语进搜索池
EngineConfig(weights={'diagnostic':1.0}, ...)
  → ScopeError: 诊断隔离标记不可搜索                ← 声明式路径是对的
```

- 位置：`utils/mcts/v2/config.py:161-208`。纯 `allowed_functions` 路径**完全不过** `resolve_scope`，也就不过 ③ 黑名单。
- `constraints.non_searchable_functions()`（`constraints.py:795-806`）的 docstring 自称「GP v51 实测泄露 L2」——**该函数全库零调用者**。
- 这与 GP 已修的历史漏洞是**同一个洞**；`registry.py:145-150` 明列「③ 任何显式白名单含它 → 启动期报错」但未实现。
- 附带：`mcts/v2/engine.py:83` 的 `constraint_manager` 默认 `None`（GP 侧 `gp/v51/engine.py:144-148` 是**自动接线**）→ 只声明 weights 的 MCTS 实际**只有单道闸**。

#### P1-7 · 显式权重 0 在**集合档**仍被视为「允许」（**已复核**）

```
resolve_scope(flat({'ts_mean':0.0, 'ts_sum':1.0}))
  flatten_functions()            = ('ts_mean','ts_sum')   ← 被"排除"的项还在
  expected_frequency('ts_mean')  = 0.0                    ← 概率档正确排除
  to_syntax_constraint().check('ts_mean(CLOSE,5)') = (True,'')  ← 验证闸放行
```

- 位置：`constraints.py:1010-1022`（归一化保留 0 权重项）→ `:735-747`（`flatten_functions`）→ `:749-755`（`to_syntax_constraint`）
- `weights={'natr': 0}` 是最自然的「关掉一个原语」写法。GP 不采样它，但 **MCTS 的 `allowed_functions`、LLM 候选清单、验证侧白名单全部放行** → 静默放宽搜索范围
- 修法：归一化前删除 `w <= 0` 的项并写入 `dropped`，同步空分类判定

#### P1-8 · 唯一的回归套件**无法被 pytest 收集**

```
utils/__init__.py 不存在（utils 是 PEP 420 命名空间包）
pytest utils/ast/v2/regression_test.py -q
→ ModuleNotFoundError: No module named 'ast.v2'; 'ast' is not a package
→ Interrupted: 1 error during collection            ← 中断整个 pytest 会话
```

仓库无 `pytest.ini` / `pyproject.toml` / `setup.cfg` / `conftest.py`。手工 `python utils/ast/v2/regression_test.py` → **26/26 通过**。
**「增删皆红」只在手工跑脚本时成立，标准测试路径上等于不存在。** 修法：加空 `utils/__init__.py`（子代理在等价目录树验证：加上即 `2 passed`），需过「命名空间包 → 常规包」兼容闸门。
**这是所有其它修复的前置条件**——没有可跑的套件，后面的修复都没有护栏。

---

### P2 详述 —— 应修

**⭐ P2-19 · `cs_quantile` 的 `q` 未声明**（全库唯一「有参数但两个字段都空」的原语，1/90）

| 项 | 内容 |
|---|---|
| 证据 | **实测**：`param_pool` 非空 65/90、`param_ranges` 非空 4/90；对全部 90 个原语做「函数签名含窗口参数」× 「`param_pool` 与 `param_ranges` 都为空」交叉扫描 → **命中仅 1 个**：`cs_quantile(参数 q)` |
| 说明 | 另 24 个两字段皆空的是 `abs`/`log`/`sqrt`/`cs_rank` 等**本就无参**的原语，属正确而非缺口 |
| 分工是设计而非不一致 | `param_pool` 管**离散整数窗口**（65 个，如 `[5,10,20,60]`）；`param_ranges` 管**连续参数**（4 个：`ts_quantile.p` 0–1、`cs_scale.scale` 0.5–2、`cs_winsorize.std` 2–5、`signed_power.exponent` 0.5–4），GP 用 `rng.uniform(lo,hi)` 采样（`tree_gen.py:138-148`） |
| 附带作用 | 这两个字段同时供 `registry.py:239-281` 的 `_check_param_arity` 做**注册期签名对账**，少声明会在 register 阶段就报错 |
| 修法 | 补 `param_ranges=[ParamRange('q','float',0.0,1.0)]`，纯元数据 |

**⭐ P2-26 · `expanding_percentile` 的 `p=NaN/±inf` 从报错变静默极值**（2026-09-30 复核轮，详见 §6.12）

| 项 | 内容 |
|---|---|
| 位置 | `functions.py` `_exp_percentile_core`（numba 化时引入；原 `_nearest_rank` 闭包无此问题） |
| 基线 | `int(np.ceil(p * cnt))`：`p=NaN` → **ValueError**（cannot convert float NaN to integer）；`p=±inf` → **OverflowError** |
| 当前 | numba `int(NaN)` → `INT64_MIN`；`k = INT64_MIN − 1` **回绕**为 `INT64_MAX`；被截到 `m−1` → **静默返回窗口最大值**（实测 301 个有限值输出） |
| 同族 | P2-13（`ts_quantile(p=NaN)` 静默退化）完全同族 —— 解析期不校验参数值，属 P1-2「参数缺第二道闸」的表现之一 |
| 可达性 | 仅病态输入：GP 参数池全有限、`param_ranges` 采样不产生非有限值；LLM/手写表达式传常量 NaN/inf 才触达 |
| 处置 | **待拍板**：修 = wrapper 前置校验 `np.isfinite(p)` 报错（符合 P1-2 的「不钳位」原则）；或不修仅记录 |

| # | 问题 | 位置 / 证据（★=已复核） |
|---|---|---|
| P2-1 | **`ts_hump` 把缺失端点当极值** → 恒输出「确定非驼峰」 | `functions.py:852-863`；**实测** `[1,1,10,1,1]`→`1.0` 而 `[1,1,10,1,NaN]`→`0.0`，当前 bar 缺失**永远拿不到 NaN** ★ |
| P2-2 | **`ts_ar_resid` 一个缺失吞掉连续 11 个输出**；且纯 Python 每窗 `lstsq`，慢 ~700× | `functions.py:1325-1361`；**实测** 干净 `idx16..26`=11/11 有限，`y[10]=NaN`→**0/11**；`n=1500` 41.7ms vs `ts_std` 0.06ms ★ |
| P2-3 | **`FunctionSpec.__getattr__` 使 spec 无法拷贝/序列化** | `registry.py:105-109`；**实测** `copy.copy`/`deepcopy`/pickle 往返全部 `RecursionError`。当前无活跃调用点（81 处 deepcopy 都在 AST 树上）→ 潜在坑，多进程分发/快照即炸 ★ |
| P2-4 | **门面维度分流顺序依赖 + 静默截断** | `resolver.py:137-145` 取首个 2D 数组形状；**实测** `{'MKT':(20,1),'CLOSE':(20,5)}` → 输出 (20,**1**) 静默丢 4 列；反过来则 `IndexError: index 1 is out of bounds` ★ |
| P2-5 | **`persist(x, n<1)` 负索引回绕伪造值** | `functions.py:243-244`；**实测** `persist([1,1,0,1],-1)` → `[nan,nan,0.,nan]`（0.0 由 `x[0:3]` 算出却写进 `r[-2]`） ★ |
| P2-6 | **10 个包装层缺 `_validate_window`** | `functions.py:1173-1176/1179-1188/1190-1198/1201-1218/1234-1238/1260-1263/1365-1376`；**实测** `ts_rank(CLOSE,0)` 静默全 NaN、`ts_rank(CLOSE,-2)` 抛 numpy `negative dimensions not allowed`，而同族 `ts_mean/ts_std` 抛干净的 `ValueError: 窗口参数 d=0 无效` ★ |
| P2-7 | **`_check_node_safety` 无界递归 → `RecursionError`** | `dsl.py:188-229`；**实测** depth 300 → 干净 `DSLSecurityError`，depth 1500/5000 → **`RecursionError`**（深度守卫在递归之后才跑）。`validate_expression` 只 catch `(DSLSyntaxError, DSLSecurityError)` → LLM 输入可让调用方崩在非预期异常上 ★ |
| P2-8 | **解析期接受、求值期拒绝的常量** | **实测** `'ab' + CLOSE` 通过 `parse_expression`，`evaluate` 抛错，`eval_panel(strict=False)` → **整片全 NaN**；`_check_node_safety` 未校验常量类型 ★ |
| P2-9 | **比较算子把 NaN 变 0.0（假），`and/or/not` 却传播 NaN** | `dsl.py:165-173` + `:391-402`；**实测** `CLOSE>OPEN`(NaN 位)=0.0 而 `CLOSE and OPEN`(NaN 位)=NaN。政策同样未文档化 ★ |
| P2-10 | **`_is_int_arg_position` 只保护 int 参数位** | `surgery.py:154-162`；float 参数位可被子树顶替 → `ts_quantile(CLOSE, ts_std(CLOSE,20))` 求值抛 TypeError；GP `_mutate_subtree` 用 `mode='any'`（含 Constant）→ **真实可达**，被 GP 吞成 `-999.0` → 静默浪费评估预算 |
| P2-11 | **`SubtreeHasher` 交换律不稳定（去重失效）** | `signature.py:62-106`；**实测** `A+B` / `A*B` / `A and B` 反向 → **不同 hash**；根因是先按遍历序分配 `V0/V1` 再排序。`surgery._canonicalize_key` 却是稳定的 → **两套签名分歧** |
| P2-12 | **契约文档「首推入口」示例必然报错** | `规范架构.md:580/607`、`gp/v51/config.py:143-148` 的 `weights={'volatility':({...},20),'natr':5}` → `ScopeError: 分类 volatility 被两种形态同时声明` |
| P2-13 | **`ts_quantile(p=NaN)` 静默退化为窗口最小值** | `functions.py:710-715`；**实测** `p=nan` 与 `p=0.0` **输出完全相同** ★ |
| **P2-14** ✅ | **`reset()` 不清 `_samples`**（keep_samples 引入时的状态漏项，2026-09-30 审核轮确认）；`top_candidates` 返回内部 list —— **已修（2026-09-30 审核轮）**：`reset` 补 `_samples.clear()`；`top_candidates` 改 `list(self._samples.get(h, []))` 拷贝。独立复核双 PASS（reset residual=0 / 拷贝后原地修改不再污染，`tmp/audit_recheck.py`）。危害场景（跨轮复用混入上轮样本）随修复消除 | `signature.py` `reset:243` / `top_candidates:222`（原记录行号 239-240 修复后漂移，改用函数名定位） |
| P2-15 | **`_replace_subtree` 不 deepcopy 入参、不维护位置信息** | `surgery.py:165-198`；跨树共享导致 A 被 B 的改动污染（当前靠调用侧 deepcopy 纪律兜住）；缺 `fix_missing_locations` → `compile()` 直接失败 |
| P2-16 | **`resolve_scope` 不校验变量注册表**（只有 `fields/weights` 入口校验） | `constraints.py:953-961`；`ScopeSpec(variables={'NOPE'})` 无报错，同语义 `weights_to_scope_spec` 入口却报错 |
| P2-17 | **验证侧不校验变量维度** | `constraints.py:749-755`；`ts_mean(HIGH,20)` 甚至 `ts_mean(FOO,20)` 都被 `to_syntax_constraint().check` 放行 |
| P2-18 | **宏体不参与范围解析** | `constraints.py:961-981`；`beta` 在生效集合内而它调用的 `ts_std` 不在 → 范围对「求值期真正用到的原语集合」不闭合 |
| **P2-26** ⭐ | **`expanding_percentile` 的 `p=NaN/±inf` 静默极值**（复核轮） | `functions.py` `_exp_percentile_core`；基线 ValueError/OverflowError → 现静默窗口最大值，详见 §6.12 ★（复核轮实测） |
| **P2-27** ⭐ | **规格层 reach-in 编排层私有件 + 死属性**（架构评估轮） | `spec.py:31` 导入 resolver 私有名 `_has_any_cs/_is_outer_cs_rank_call` 预计算 `AstExpression._has_cs/_is_outer_cs_rank`（:96-97）；**grep 全库**（含冻结层）两属性零消费，仅 `regression_test.py:422-423` 自证断言——旧记录「仅 factor/v5 消费」已随 09-30 收口失效 ★ |
| **P2-28** 🔴 | **signals 1D 路径在 inf→NaN 求值政策之外**（架构评估轮；**2026-10-02 更正定性**） | `signals/v5/expression.py:36-37` `generate()` 直调 `dsl.evaluate`；对比 `resolver.py:102-106`（eval_panel 1D 路径 `np.where(isinf→nan)`）→ 同一表达式单品种路径保留 inf、多品种路径转 NaN；inf 在信号侧 `>0`=真 → 假做多。<br>**⚠️ 改走 eval_panel 是语义变更不是重构**：改后 `inf → NaN → 无信号`（方向正确，消灭假做多），但**会改变任何产出 inf 的历史信号的回测结果**。按 AGENTS.md 闸门须：① grep 现有信号表达式的 inf 暴露路径（`1/0`、极小分母、`log(0)`、溢出 `**`/`signed_power`）；② 记**版本切点**；③ 保守替代方案 = 仅在 `evaluate` docstring 标注差异，零行为变更 ★ |
| **P2-30** ⭐新 | **`TypeConstraint` 的 arity 推导漏算 `param_ranges`**（2026-10-02 实测）—— `constraints.py:341-348` 的 `_n_window` 只数 `param_pool`。失败形态**双向错**：合法调用被判违规（`ts_quantile(CLOSE,20,0.5)` 报「期望 1+1」），**少参调用反而放行** —— 静默算错家族。**宏与原语对担**，带 `param_ranges` 的 spec **现存 4 个**（`ts_quantile.p` / `cs_winsorize.std` / `cs_scale.scale` / `signed_power.exponent`）<br>**修法** = 口径对齐 `registry._infer_params`（`data + pool + ranges`），保持零引擎依赖（仍用 `getattr` 鸭子取，不 import registry）<br>**现状** = ⬜ 验证侧潜伏未爆（`gp/v51/engine.py:33` 只开 `ConstraintLevel.SYNTAX`，`TypeConstraint` 需显式传 `get_spec`）；**但生成侧已在生效**（见下注记）<br>**教训** = 这是 P1-2 (a)「唯一真相必须复用」的反面教材：同一纪律第二处散落 ★ | `constraints.py:341-348` |

> **注记（2026-10-02 复核补入 · 生成侧同病，非纯验证侧潜伏项）**：`utils/mcts/v2/actions.py:61-68` 的 `_get_func_arity` 与 `:72-80` 的 `_get_param_candidates` **同样只读 `param_pool`**，不读 `param_ranges`。前者使 `(n_data, n_window)` 对这 4 个原语返回 `(1, 0)`，`_funcs_with_same_arity` 因此把它们判成「无窗口参数」而与别的单参函数互换。
> **本批次不动它**（与 P1-13「明确不做」同理由：`_get_func_arity` 返回 `(n_data, n_window)` 二元组服务于「同 arity 函数互换」，与 P2-30 的 arity 推导**语义不同**，合并会引入新偏差）。但**不能因此把 P2-30 记成"纯验证侧潜伏"** —— 修完 P2-30 后，MCTS 侧仍有一个独立的口径缺口，须单独立项。
> **依赖顺序提示**：本项若与 **P2-19**（`cs_quantile.q` 补声明）合并处理，收益更完整 —— 补声明与修计数是同一件事的两端，只修一端会留下「声明了但不计数」或「计数了但没声明」的新分叉。
>
> ⚠️ **【第三轮复核更正】本条原写的机制描述有误，已改**：原文称 4 个连续参数原语在 MCTS 下「**恒取默认值**，搜索侧从未探索其值域」。**实测不成立** —— `change_param`（`actions.py:114-153`）对浮点常量走**通用高斯噪声**分支（`v + rng.gauss(0, |v|*0.1+0.01)`），探索**确实发生**，只是**完全不经 `ParamRange`**。
> 精确隔离实测（每表达式仅含 1 个浮点常量，各 2000 次变异）：`signed_power.exponent` 域 [0.5,4] 越域 **0.00%**；`cs_scale.scale` 域 [0.5,2] 越域 **0.00%**；`cs_winsorize.std` 域 [2,5] 越域 **0.05%**（实测下探到 1.8564）。对照 GP 侧 `_mutate_param` 走 `ParamRange` 采样，越域 0。
> **准确表述应为「无约束改写」而非「恒取默认值」** —— 机制不同则修法不同：不是「把 `_get_param_candidates` 接上就完事」，而是 `change_param` 须按 `ParamRange` 采样。严重度也远低于原表述的暗示（越域 0~0.05% 而非「从未探索」），但「**声明域在 MCTS 侧是纯装饰**」这一事实成立，且与 GP 侧口径不一致。详见 **P1-15**。
| **P2-29** ⭐ | **`evaluate()` 无 2D 守卫**（架构评估轮） | `dsl.py:310-324` 直接 `_eval_node(tree.body, data)`；「仅限 1D」只是 docstring 约定，传 2D 面板不报错、ts_* 静默沿错误轴滑窗算错（违反 AGENTS.md「静默算错必须先消除」）★ |

---

### P3 详述 —— 文档与卫生（汇总）

**硬编码计数漂移**（违反 AGENTS.md 第 38 条「不写死数字常量」）

| 位置 | 写的 | 实测 |
|---|---|---|
| `utils/ast/v2/registry.py:15` | 「~90 原语 + **5 宏**」 | 89 原语 + **1** 宏 |
| `signals/AI.md:13,20,25,56,63,421` | 「88 原语」 | **90** |
| `README.md:19,34` | 「85 原语」 | **90** |
| `gp/v51/config.py:77` | 「89 个」 | 89 原语（对，但硬编码） |
| `factor/v5/llm/prompts.py:70` | 「63 变量 / 88 函数」 | 63 / **90** |

**其它**

- `signals/AI.md:14` 说 v4「🔒 冻结」、`:45` 说「已删除」——同文件两种状态，实际目录不存在
- `descriptions.py:52/76` 把 `ts_scale`/`cs_scale` 描述为「缩放至 **[0,1]**」，实际值域是 **[−scale, scale]**（**实测** `cs_scale(scale=-1.0)` → 负值）。该表是 `AI.md` 指路的权威描述源（`grammar_spec_compact` 目前**不注入** description，`grammar_spec_for_llm` 零消费 → 属数据正确性问题，非「当前在误导 LLM」）
- `descriptions.py:39` 把 `ts_ar_resid` 描述为「AR(1)」，实现是 AR(p)（默认 order=5）
- `functions.py` 头注释多段与实现不符：`L266`「ts_resid 返回 0.0」（已改 `fill_value=np.nan`）、`L155-165` 防除零 0.0（现为 NaN）、`L120-150` 把已实现的 `ts_step/ts_hump` 列为待做、`L170` 称「ts_*/cs_* 全 numba」（`expanding_*/cs_quantile/ts_ar_resid/_persist/_wilder_smooth/_feature_ema/_feature_hv` 为纯 Python）、`L58-59` 称 1D in/1D out（`cs_*`/`granger_f` 需 2D）
- `functions.py:1201-1218` `ts_argmax` docstring 称「0=当前日出现最大值」，实际并列时返回**最早（最远）**（`ts_argmax([5,5,5],3)=2`，即 `np.argmax` 语义）
- `grammar_spec_compact`（真正喂 LLM 的出口）把 `granger_f` 与普通原语**并列且无隔离标注**；`grammar_spec_for_llm` 有标注但**零消费**；两者对 `**`/`//`/`%` 的 advertise 也不一致
- `spec.py:100` `features_used` 是零消费的兼容别名（违反「一个语义一个名字」）
- `get_func_category('不存在')` 静默返回 `'math'`
- 契约面 28 名**全部**至少有一处 `from utils.ast.v2 import <名>` 具名消费（**实测**，AST 扫描全库）。但若把 `tmp/` 排除在外，则 **2 名**（`DSLSyntaxError`、`register`）的具名消费方**全在 `tmp/`** → 主线 + 包内测试的具名消费为 **26/28**，「28 个实证消费名字」的措辞宽松。
  > 注：早先审计报告称「3 名零具名消费（含 `DSLSecurityError`）」经我实测**不成立**——`DSLSecurityError` 由包内守卫测试 `utils/ast/v2/regression_test.py:320` 具名导入。
- `_simplify_ast` 声称「不改变语义」，但 `x/x→1.0`、`x-x→0.0` 在 NaN/0 处改变语义
- `constraints.py` 用户自定义黑名单命中的**普通**原语也被标为「诊断/评价类永不进池」（`:995`），误导排障
- `utils/ast/v2/tmp/` 在**版本目录内**残留 12 个审核脚本；`审核报告.md`(59KB) 与 `regression_test.py` 也在发布目录里 → `v2/` 约一半文件不是契约面
- **⭐（架构评估轮 2026-09-30）路径 B 每次求值 `copy.deepcopy(work_tree)`**（`resolver.py:126`）：cs_* 表达式每次求值都深拷贝树，GP 热循环的潜在开销。**性能注记非缺陷**，当前规模可接受；若未来 profiling 显热点，可在 eval_panel 层利用表达式对象不可变性缓存已解析结果
- **⭐（架构评估轮）契约守卫测试可加第三条腿**：`test_contract_surface_exact` 已钉住白名单 + 禁入名单，再加「全库无 `utils.ast.v2.<子模块>` 深路径导入」的仓库扫描断言（秒级），把目前靠纪律维持的版本边界固化为测试

---

## 3. Python 3.14 → 3.15 升级评估

### 3.1 版本状态与硬门槛

| 项 | 事实 |
|---|---|
| 当前 | CPython 3.14.7（2025-10-07 发布的 3.14 系列） |
| 目标 | 3.15 **已到 rc2**，**2026-05 特性冻结**，正式版临近 |
| 硬门槛（**已查实**） | **支持 3.15 的是 numba 0.68.0**（支持范围 `3.10.x ≤ v < 3.16`）。截至 **2026-09-30**，PyPI 上只有 **`0.68.0rc1`**（2026-09-12 上传），**正式版未发布**（0.68.0 release notes 仍标 `TBD`，开发线已到 `0.69.0dev0`）。numba 维护者 2026-09-10 在 tracking issue [#10581](https://github.com/numba/numba/issues/10581) 原话：「3.15 support is now largely implemented across Numba and llvmlite … Upcoming releases Numba 0.68 and llvmlite 0.50 are bound to support 3.15. Release candidates are imminent.」；0.68.0 release notes 首句即「**Numba now supports Python 3.15.**」 |
| 依赖侧**已就绪** | **llvmlite 0.50.0 正式版已发布**，含 `cp315` 与 `cp315t` 轮子 |
| 第二道门（**未满足**） | **ta-lib 没有 cp315 轮子**：最新 **0.8.1**（2026-09-21）只覆盖 `cp39–cp314` + sdist → 3.15 上必须**源码构建**（需系统 C TA-Lib + MSVC）。且 ta-lib **全历史零 free-threaded 轮子** |
| 基础数值栈（**已满足**） | numpy ≥2.5.2 ✅ / scipy 1.18.1 ✅ / pandas ≥**3.0.6** ✅ / scikit-learn / matplotlib / openpyxl（纯 Python）✅ |
| 第三道门（**风险比我原先判断的低**） | **本仓库特有**：升级 numba 会换 llvmlite（**0.49 → 0.50**），但 **LLVM 主版本不变——0.67 与 0.68 都是 LLVM 22.x**（跨度更大的是 0.65 → LLVM 20.x）。所以「浮点结果最后几位变化」的概率**低于跨 LLVM 大版本的升级**。但 llvmlite 小版本仍可能影响代码生成，**§3.3 [7] 的逐位比对不能省**——对一个「历史 SR 与既有结论要可比」的量化库，这一步是验收的实质内容 |
| 历史滞后（参考） | CPython final → 首个支持该版本的 numba **正式版**：3.12 约 **4.0 个月**、3.13 约 **3.3 个月**、3.14 约 **2.0 个月**、**3.15 预计 ≈0 个月**（rc 阶段就已支持，为历史首次；滞后在单调收窄） |

**3.15 时间线（[PEP 790](https://peps.python.org/pep-0790/)）**：feature freeze 2026-05-07（beta1）→ rc1 2026-08-04 → **rc2 2026-09-01** → **final 计划 2026-10-01**。

> ✅ **结论：现在不能升 3.15**，卡在两处**生态侧**：
> ① **numba 0.68.0 正式版未发布**（按 rc1 节奏预计 2026-10 落地）；
> ② **ta-lib 无 cp315 轮子**（最新 0.8.1 只到 cp314，且无公开承诺）。
>
> **仓库自身代码侧则是干净的**——302 个 `*.py` 的 AST 扫描：`ast` 未知 kwarg **0**、遗留别名（`ast.Num/Str/...`，本机 3.14 已不存在）**0**、文本 I/O 缺 `encoding=` **0**（扫描报出的 9 个候选全是 `Position.open(volume, price)` 方法名误报）、`glob0/glob1`/`platform.java_ver`/`ctypes.SetPointerType`/`sysconfig.is_python_build`/`http.server.CGIHTTPRequestHandler`/`Loader.load_module`/`zipimport.load_module`/`importlib.resources.files(package=)`/`pathlib.PurePath.is_reserved`/`sre_*`/`wave.*mark`/`types.CodeType.co_lnotab`/`threading.RLock` 传参/`typing.ByteString`/`typing.no_type_check_decorator`/`NamedTuple` 关键字式/`TypedDict("TD")` 零字段式/标准库模块级 `__version__`/`hashlib(string=)` ——**全部 0 命中**。`sqlite3.connect` 收紧为 keyword-only 也命不中（`utils/gp/v6/cache.py:39,71,96` 只传 1 个位置参，且未用 `create_function`/`set_authorizer`/`set_trace_callback`）。唯一提醒：`re.match` 被**软弃用**（推荐 `re.prefixmatch`），**明确不会删除**，新代码可选跟进。

### 3.2 逐特性映射（**严格区分 3.14 与 3.15**）

**3.14 = 今天就在你机器上，可直接用**

| 特性 | 对本仓库的价值 | 结论 |
|---|---|---|
| PEP 779 自由线程**正式支持** | 见 §4.1 实测：现状 `eval_panel` 4 线程 **0.86x** → 不是瓶颈所在 | **暂不采用**（且需要换 `cp314t` 构建 + numba 自由线程支持） |
| PEP 734 `concurrent.interpreters` + `InterpreterPoolExecutor` | **本机已存在**；理论上是 GP 岛模型/多配置实验的真并行 | **暂不采用**：官方明确「许多第三方扩展模块尚不兼容多解释器」——numba 几乎必然在内（本机实测存在但未验证 numba 可用性） |
| PEP 768 `sys.remote_exec()` | 零开销 attach 到跑着的搜索进程看它在哪卡住 | **推荐备用**：长跑 GP/MCTS 卡死时的诊断手段 |
| 增量 GC | — | ❌ **不是 3.14 可用特性**：只在 3.14.0–3.14.4 存在，因生产内存压力报告**已回退**（[gh-148726](https://github.com/python/cpython/issues/148726)）→ 你的 **3.14.7 与 3.15 都是分代 GC**。不要围绕它规划 |
| 新解释器（tail-call） | 3.14 官方数据：pyperformance 几何平均 3–5%（Clang 19 / x86-64 Linux） | **本机构建没有**（`WITH_TAIL_CALL_INTERP=None`）；3.14 里是 opt-in build 开关且**只支持 Clang 19+（x86-64/AArch64）→ Windows 拿不到**，Windows 要等 3.15（见下行） |
| 实验性 JIT（Windows 二进制已有） | 见 §4.1：**实测零收益** | **不要指望** |
| PEP 649/749 延迟注解 + `annotationlib` | 降低类创建成本；`dataclass` 行为有细微变化 | 低影响；升级时注意 `FunctionSpec.__getattr__`（P2-3）与注解交互 |

**3.15 = 还没有，别提前规划**

| 特性 | 对本仓库的价值 | 备注 |
|---|---|---|
| **PEP 810 `lazy import`** | 直接命中 §1.3 的 0.8 s/模块导入成本 | `lazy` 是软关键字、**只能用在模块顶层**；`__lazy_modules__ = [...]` 列表可在旧版本上安全存在（3.15 生效、旧版本忽略）→ **可以今天就把声明写好**；另有 `-X lazy_imports=all` / `PYTHON_LAZY_IMPORTS` / `sys.set_lazy_imports_filter()` 可按前缀只让自己模块懒加载 |
| **PEP 814 `frozendict`** | **直接命中** §2 里三处「声称只读、实际可变」：`ResolvedScope`、`PrimitiveScope`（`frozen=True` 却持有调用方的同一个 dict）、`top_candidates` 返回内部 list。且**可哈希** → 范围对象可作缓存 key | 3.15 才可用。**3.14 上的过渡做法**：`types.MappingProxyType` + `tuple` + `__post_init__` 里 `object.__setattr__(self,'items',dict(...))` |
| **PEP 799 `profiling` + Tachyon** | 高采样率（至 1e6 Hz）采样分析器；**`--mode gil` 正是回答「自由线程到底有没有用」的正确工具**；`--flamegraph`/`--heatmap` 定位 `eval_colwise` 逐列循环；`--opcodes` 看自适应特化 | **3.15 才有**（不要在 3.14 上找） |
| PEP 831 帧指针默认开启 | 混合 Python/numba 的原生栈回溯更可靠（现在 numba 帧会打断 Python profiler） | 3.15 |
| **Windows 官方二进制使用 tail-call 解释器** | **官方数据（Windows x86-64 + MSVC 18 / Ryzen 7 5800X）**：pyperformance 几何平均 **15–20%**，实测区间「**大纯 Python 库 14% ~ 长跑小脚本 40%**」。只惠及**纯 Python 热路径**（GP/MCTS 编排、AST 解析/遍历/构造、逐元素循环）——**对 numba 编译内核 / TA-Lib C 调用 / numpy 向量化无直接收益**，所以这个百分比**不能套到回测总时长**上 | 3.15 |
| PEP 686 UTF-8 默认编码 | **已验证非风险**：全库 **411/411** 文本文件均为合法 UTF-8，且所有 `open()`/`write_text()` 都显式带 `encoding=` | 无需动作 |
| PEP 803/820/793 `abi3t` | 生态含义：自由线程 wheel 变得可共享 → 决定 numba/numpy/talib 的自由线程 wheel 何时可得 | 3.15 |
| PEP 798 推导式解包 | 注册表/范围扁平化代码可略简化 | 3.15，低优先级 |

### 3.3 升级闸门（按依赖顺序）

```
[0] 前置：加 utils/__init__.py（P1-8），确认 pytest 能收集并跑绿 26 个用例
      └─ 没有这一步，后面所有"逐位一致"验收都无从执行
[1] 把真实依赖写进 requirements.txt 并锁定精确版本（§1.2）：
      numba / ta-lib / openpyxl（当前三者全缺）+ jinja2 / pyecharts
[2] 【G1】numba ≥ 0.68.0 **正式版**（非 rc）发布          ❌ 未满足（只有 0.68.0rc1）
[3] 【G2】ta-lib 发布含 cp315-win_amd64 的版本（或决定自建） ❌ 未满足（0.8.1 只到 cp314）
[4] 【G3】基础栈 cp315 轮子：numpy ≥2.5.2 / scipy 1.18.1 / pandas ≥3.0.6 / llvmlite 0.50.0   ✅ 已满足
[5] 【G4】PyYAML ≥cp315（6.0.3 只到 cp314）→ 源码构建，或暂停 YAML 因子库导入导出   ⚠ 可绕过
[6] 【G6】升之前先在 **3.14** 上跑 `python -W error::DeprecationWarning` 全量冒烟
      └─ 3.15 把 `ast` 构造器"缺必填字段/未知 kwarg"从 DeprecationWarning 升级为 TypeError。
         静态扫描只能覆盖"未知 kwarg"（已 0 命中），"缺字段"那一半必须运行期判定。
[7] 在独立 conda 环境（不要动 py314）装 3.15 + 上述版本，跑：
      · python utils/ast/v2/regression_test.py        → 26/26
      · 差分测试（附录 B 的 cs_rank×scipy 300 组 + 核心窗口原语×pandas）
      · 因子值逐位比对：固定数据 + 一组代表性表达式，与 3.14 基线 allclose(atol=0)
[8] 预期副作用（numba 0.68，见 §3.1 注）：
      · `.nbi` 缓存索引由 mtime 改为**源码内容哈希**（PR #10659）→ 缓存整体重建一次，首次运行变慢
      · 0.66 起的**花式索引性能回归未修**（`arr[inds]` >5000 元素比 0.65 慢 1.5–2×，
        issue #10851 挂在 0.68.1）→ 需实测本仓库是否踩到
[9] 若 [7] 出现任何**逐位差异**：先判断是 numba/LLVM 代码生成差异（可复现、可接受但要记版本切点、
      并评估历史 SR 是否作废）还是真实缺陷（不可接受）
[10] 切换 py314 → py315 只在 [7][9] 全绿后执行；保留 py314 环境至少一个季度
```

### 3.4 明确不要指望的东西（实测反证）

| 期望 | 实测 / 权威事实 | 结论 |
|---|---|---|
| 「升级 3.15 能显著提速」 | 你的热路径在 **numba 内核**（已编译到原生）与**解释器内建**（`ast.parse`/`ast.walk`）里 | 3.15 的 Windows tail-call 提升（14–40%）**只作用于纯 Python 部分**，套不到回测总时长 |
| 「开 JIT 能提速」 | **实测** `PYTHON_JIT=0` TOTAL **0.7133 s** vs `=1` TOTAL **0.7121 s**（噪声内）；官方 3.14 自述区间为 **−10% ~ +20%** | **零收益**，不要规划。另：JIT **不加速 numba/TA-Lib/numpy 的本地代码**，且与 free-threading **互斥** |
| 「上自由线程能让评估并行」 | **实测** `eval_panel` 4 路线程 **0.86x**（比串行还慢）。生态侧：numba 的自由线程支持是 **Tier 1.5「experimental，may have significant bugs」**，**无 `cp315t` 轮子**，且有两个未决缺陷（首次编译期竞态 [#10564](https://github.com/numba/numba/issues/10564)、`parallel=True` 在 free-threaded 下直接 abort [#10565](https://github.com/numba/numba/issues/10565)）；**ta-lib 全历史零 free-threaded 轮子** | **NO-GO（三重阻塞）**。真正的瓶颈是**持有 GIL 的 Python 逐列驱动循环**——见 §4.1，那条今天就能做 |
| 「用 subinterpreters 做并行搜索」 | 官方明示「许多第三方扩展模块尚不兼容多解释器」；numba 未验证 | 先验证 numba 能否在子解释器里 import，再谈 |
| 「等 3.15 的 Tachyon 来定位性能」 | PEP 799 确为 3.15 | 3.14 上暂用 `cProfile`；但**用 `@njit(nogil=True)` 直接做 A/B 线程实验更省事**（§4.1① 已经这么做） |

---

## 4. 性能与架构优化

### 4.0 瓶颈定位（实测，优先于一切优化方案）

**先做这一节的结论，再看 §4.1。** 原 §4.1 把「加 `nogil` + 线程」列为最大一条 —— **实测证明那是错的**。

**测量方法**：T=1200、N=200 面板；对 GP v51 默认池 89 个原语逐个计时（1D 原语按 N=200 列折算成面板成本），再按 `TreeGenConfig._flat_pool` 的采样概率联表，算「期望成本贡献」。

| 原语 | 采样概率 | 面板成本 | 期望贡献 | 实现 | 占比 |
|---|---:|---:|---:|---|---:|
| `ts_ar_resid` | 1.10% | **6180 ms** ⚠ | 67.7 ms ⚠ | 纯 Python 逐窗 `lstsq` | 33.0% ⚠ |
| `hv` | 0.82% | **4132 ms** | 34.0 ms | 纯 Python | 16.5% |
| `expanding_median` | 1.28% | **2499 ms** | 32.0 ms | 纯 Python | 15.6% |
| `expanding_std` | 1.28% | **1957 ms** | 25.0 ms | 纯 Python | 12.2% |
| `expanding_percentile` | 1.28% | **1346 ms** | 17.2 ms | 纯 Python | 8.4% |
| `expanding_mean` | 1.28% | 844 ms | 10.8 ms | 纯 Python | 5.3% |
| `persist` | 1.10% | 638 ms | 7.0 ms | 纯 Python | 3.4% |
| `ts_rank` | 0.82% | 306 ms | 2.5 ms | numba（O(n·d·log d) 逐窗排序） | 1.2% |
| `ema` / `wilder_smooth` | ~1.2% | ~175 ms | ~2.1 ms | 纯 Python | 1.0% |
| `ts_median` / `ts_quantile` | ~1.3% | ~119 ms | ~2.5 ms | numba | 1.2% |
| `ts_kurt` / `ts_skew` / `reg_rsq` / `beta` | ~1.1–1.3% | 8–12 ms | ~0.12 ms | numba | 0.1% |
| `cs_rank` / `cs_zscore` / `cs_winsorize` / `cs_scale` / `cs_normalize` | — | **≈0.0 ms** | ≈0 | numba 2D | ~0% |

**一次函数调用的期望成本 = 205.3 ms，前 5 名占 85.7%，而这 5 个全部是纯 Python。**
交叉验证：numba 路径其实**已经是多数派**（82 个原语已 numba 化，它们跑在 8–12 ms，比慢尾快 500–1000 倍）。`cs_*` 族（factor v6 的主力）≈ 0 ms。

> ⚠⚠ **本节整表已被 §6.5 取代，勿直接引用。** 2026-09-30 按修正口径重测（`param_pool` 逐值 + `param_ranges` 连续采样；1D 按 N=200 折算）后：
> - 上表的 `ts_ar_resid` 6180 ms 对应的是 **`order=5` 单值**（实测 29.7 ms × 200）；按 `order∈{3,5,10}` 取均值应为 **8243 ms**。
> - 上表「占 33.0%」是**单值口径**下的数字；同口径全池重测中，`ts_ar_resid` 在**优化前为 39.86%、优化后为 82.28%**（其余 5 个慢原语被优化掉后遮蔽效应消失）。
> - 唯一仍然成立的核心判断：**慢尾全部是纯 Python，numba 路径已是多数派**。这一条不受口径影响。

**结论：瓶颈不在「有没有 numba」，在于少数几个原语的算法是 O(n·d) 的 Python 循环。** 优化顺序因此重排为：

| 顺位 | 措施 | 需要 numba？ | 预期收益 | 风险 |
|---|---|---|---|---|
| **①** | **慢原语闭式/矢量化改写**（`expanding_*`、`hv`、`persist`） | **否** | 期望成本 205 ms → **< 20 ms**（10x+） | 低：语义等价，可逐点验证 |
| **②** | **列批量化**：`eval_colwise`（`dsl.py:525-543`）对 200 列调 200 次 `evaluate()`，有闭式的原语一次对 `(T,N)` 面板算完 | **否** | 再 **~200x**（与 ① 正交） | 中：需确认哪些内核会原地写输入 |
| **③** | **进程级并行**：GP v51 主线**无任何线程池/进程池**（只有冻结层 `gp/v5:325`、`gp/v6:299` 用 `ThreadPoolExecutor`，被 GIL 卡死）→ 改 `multiprocessing` 并行评估 | **否** | 接近线性（按核数） | 中：对象需可 pickle |
| **④** | `nogil=True` + 线程 | **是** | 2.11x，**但只在 ①② 之后才有意义** | 低 |
| **⑤** | JIT / 自由线程 / tail-call 解释器 | — | **实测零收益**（见 §3.4） | — |

**为什么 ④ 掉到最后**：我实测的 2.11x 前提是「列循环已搬进 nopython」。**现在 205 ms 里约 99% 是纯 Python 逐 bar 循环，并行它没有意义**——而且 ①② 做完之后，剩下的 numba 内核已经只占个位数毫秒，再谈释放 GIL 的收益也就无从谈起。

**单表达式成本估算**：6 节点树 × 205 ms ≈ **1.2 s/个体**；含 `ts_ar_resid` 的树该节点单独 **6.2 s**。这就是 P0-2 那个静默偏置的来源。

**方法学提醒**：这轮测量的探针用 `inspect.signature` 推断参数，`data_args≥3` 的原语（`adx`/`atr`/`atr_sma`/`cci`/`natr`/`vol_ratio`/`ts_autocorr`）第一轮因只提供了 `x`/`y` 而未测到，补齐 `high/low/close/open/volume` 后覆盖 88/89。**这个探测过程本身印证了 P1-2**：注册表没有可靠的 arity/参数声明，外部工具无法仅凭注册信息驱动调用。

### 4.1 今天就能做（3.14 现有能力，不破兼容）

**① 把「逐列 Python 驱动」收进 nopython**（**优先级：第 4 位，见 §4.0 —— 它的收益要等 ①②③ 做完才兑现**）

现状（**实测**，T=1200 N=300，4 线程）：

```
串行 4 个面板 : 0.110 s   → 线程池 4 路 : 0.128 s   = 0.86x   ← eval_panel 现状（GIL 被持有）
对照 A: @njit(nogil) 1D + Python 逐列驱动 : 串行 0.0146s 并行 0.0099s = 1.48x
对照 B: @njit(nogil) 2D 列循环在 nopython : 串行 0.0171s 并行 0.0081s = 2.11x
```

**结论**：`utils/ast/v2/functions.py` 的 `nogil/parallel/prange` **全为 0**，所以 `eval_colwise` 的每一列都要重新获取 GIL；**只加 `nogil=True` 不够**（1.48x），必须把列循环也搬进 nopython（2.11x，且真实内核计算量更大时更接近线性）。
**动作**：按热度给 5–10 个最常用内核（`ts_mean/ts_std/ts_rank/_cs_rank_core/...`）加 `nogil=True`，并提供 2D 入口让 `eval_colwise` 一次调用而非 N 次。
**验收**：4 路线程加速比 > 2x；单线程无回退；`regression_test.py` 26/26。
> ⚠ 这条在 §4.0 的排序里已降到第 4 位。**先做 §4.0 的 ①②③，否则你是在给 205 ms 的纯 Python 循环做并行化。**

**①-bis 慢原语改写（§4.0 顺位 ①，优先级最高）**

逐个给出改写方向（**全部不需要 numba**）：

| 原语 | 现状 | 改写方向 | 预期 |
|---|---|---|---|
| `expanding_mean` | 纯 Python 逐 bar | `cumsum` 闭式：`cs[i] - cs[i-d]` | 844 ms → **~0.1 ms** |
| `expanding_std` | 纯 Python | `cumsum(x)` + `cumsum(x²)` 闭式（Welford 或两遍） | 1957 ms → **~0.2 ms** |
| `expanding_median` | 纯 Python | `pandas.Series.expanding().quantile(0.5)`（C 实现） | 2499 ms → **~1 ms** |
| `expanding_percentile` | 纯 Python | 同上，`.quantile(q)` | 1346 ms → **~1 ms** |
| `hv` | 纯 Python | 历史波动率闭式（`ts_std` 的 expanding 变体） | 4132 ms → **~0.2 ms** |
| `persist` | 纯 Python O(n) | 向量化 / numba 化（`persist` 的延迟语义需保留） | 638 ms → **~0.1 ms** |
| `ts_ar_resid` | 纯 Python 逐窗 `lstsq` | **需单独立项** —— **已完成可行性实测，见 §6.5**（numba 法方程 44.4x，但非逐位一致，需过可比性闸门） | 6180 ms → 待定 ⚠ |
| `ema` / `wilder_smooth` | 纯 Python 递推 | 闭式或 numba 化 | 175 ms → **~0.05 ms** |

**验收的诚实前提**：闭式改写**会改变浮点累加顺序**，因此**不能要求 `atol=0` 逐位一致**。正确做法是逐原语记录容差（如 `np.allclose` 默认 rtol=1e-5）并说明差异来源，同时对**无 NaN 的干净输入**额外做一次 `atol=0` 检查，能过则过。

**①-ter 列批量化（§4.0 顺位 ②，与 ① 正交）**

`eval_colwise`（`dsl.py:525-543`）现在对 N 列调 N 次 `evaluate()`，且每列重建一次 `col_data` 字典。改写后的原语若支持 2D，应提供 2D 入口，让 `eval_colwise` 一次调用完成。
**前置**：必须先确认哪些内核会**原地写输入数组**（否则去掉 `.copy()` 会静默污染后续列）。**这是行为敏感改动。**

**② `eval_colwise` 的逐列 dict 重建与 `.copy()`（`dsl.py:350`）**

每列都重建 `col_data` 字典、并对每个变量做一次 `np.asarray(...).copy()`。N=500、3 变量、T=1200 → **每次求值 ~180 万次浮点拷贝**。
**动作**：改为预构造列视图（numpy 切片是零拷贝视图），只在必要时 copy；`_eval_node` 的 `Name` 分支去掉无条件 `.copy()`（调用方若需独占再拷）。
**注意**：这是**行为敏感**改动（内核若原地写输入会被破坏），必须先确认哪些内核会写输入数组。

**③ 逐位一致性测试固化为 CI 门**

子代理已把 20+ 内核与 numpy/scipy/手写参考对齐（`maxdiff=0`），我独立做了 `cs_rank` × scipy 300 组（`maxdiff=0.000e+00`）。但这些是**一次性脚本**。
**动作**：把它们固化成 `utils/ast/v2/` 下的常驻差分测试（配合 P1-8 的 pytest 修复），作为 §3.3 [4] 的验收工具。

**④ 补齐内核缓存：53/83 个 `@njit` 没有 `cache=True`，每个新进程都要重新 JIT**

**实测**（800×200 面板，7 个代表性表达式，全新 `NUMBA_CACHE_DIR` vs 同目录第二次）：

| | import | 首次调用 7 个表达式 | 二次调用（同进程） |
|---|---|---|---|
| **冷缓存** | 0.684 s | **3.377 s**（含 JIT 编译） | 0.181 s |
| **热缓存** | 0.785 s | **0.743 s** | 0.475 s |

即冷缓存下**每个进程光编译就要多花 ~2.6 s**。§1.4 实测 `functions.py: 83 个 @njit，其中 cache=True 仅 30 处 → 53 个裸 `@njit``。
对**多进程**的 GP/MCTS（进程池 worker 各自首次调用）与频繁起停的验收脚本，这是重复支付的固定成本。
**动作**：评估把 `cache=True` 补齐到其余 53 个最常用内核。
⚠ **必须与下一条一起权衡**：`cache=True` 正是缓存混用硬崩的来源（30 处已开），所以不是「一律补上」，而是「补齐 + 缓存路径治理」配套做。

**⑤ 清理 numba 缓存混用导致的硬崩**

子代理实测：在旧缓存目录里加载 `_cs_rank_core.nbc`，若同进程已编译十余个内核，会稳定 `access violation`（退出码 `-1073741819`）；换全新 `NUMBA_CACHE_DIR` 或删该 `.nbc` 即 100% 通过。`cache=True`（30 处）无完整性校验。
**动作**：a) 文档化「`cs_rank` 硬崩 → 清 `__pycache__`」；b) 评估把 `cache=True` 收敛到少数最贵内核（缓存收益 vs 该风险）；c) 给 `NUMBA_CACHE_DIR` 一个固定、版本化的路径（注意仓库根现在有个 `.numba_cache/`，说明历史上用过仓库内路径）。

**⑥ 去掉 `utils/ast/v2/` 里的测试与审核产物**

`regression_test.py`、`审核报告.md`(59KB)、`tmp/`(12 个脚本) 都在版本目录里。移出可减少 `v2/` 的认知负担，也让「契约面」边界清晰。

### 4.2 需要版本能力

| 优化 | 需要 | 动作 |
|---|---|---|
| **模块导入懒加载** | 3.15（PEP 810） | 在 `core/__init__.py`、`utils/ast/v2/__init__.py`、`signals/v5`、`factor/v6` 把重依赖（`numba`/`talib`/`scipy`/`pandas`）标 `lazy`。**今天就可先写 `__lazy_modules__` 列表**（旧版本忽略）。⚠ 注意：`utils/ast/v2` 自身在 import 时会**装饰 83 个 `@njit`**，所以懒加载只能推迟 `numba` 模块本身的加载，`functions.py` 一旦被 import 就必然触发 numba —— **先测收益再改**（预期能省 ~0.45 s 的 numba import，但省不掉装饰开销） |
| **范围对象真只读 + 可哈希** | 3.15 `frozendict` | 过渡：`MappingProxyType` + `tuple`；终态：`frozendict` → 可作缓存 key（按 scope 记忆化求值） |
| **profile 定位逐列循环** | 3.15 Tachyon（`--mode gil` 尤其关键） | 用它量化「Python 持有 GIL 的时间」占比，为 §4.1① 排优先级 |
| **纯 Python 层的 3–5%** | 3.15 Windows 官方二进制（tail-call 默认） | 免费，升级即有。**注意这是相对你当前 3.14 的增量，不是相对 4.0 优化后的增量** —— §4.0 做完，纯 Python 层的绝对占比会大降，这里的相对收益也随之缩水 |
| 混合栈回溯 | 3.15 PEP 831 帧指针 | numba 帧不再打断 profiler |

### 4.3 架构级（值得单独立项）

1. **「一份声明、两道闸」补全参数维度**（P1-2）——不只是修 bug，是让 GP/MCTS 的**搜索空间与评估空间真正一致**。历史上 P1-N1 就是这一类（`cs_winsorize` 的参数被静默丢弃，搜索空间失真）。
2. **NaN 政策单一事实来源**——把「当前 bar 缺失怎么办」「回看窗口跨缺失怎么办」做成 `FunctionSpec` 的声明字段 + `AI.md` 自动生成的表，而不是散在 90 个内核里。**P0-1 与 P1-1 的根因是同一个：政策没有载体。** 因此这两条**不应该被当成 10 来个独立 bug 逐个修**——逐个改只会把「TA-Lib 语义」和「ft2 语义」进一步搅在一起。
   > 关键约束（2026-09-30 复测确立）：**TA-Lib 那一侧无法统一**。9 个特征是 `talib.*` 的纯直通，改 ft2 就等于改指标定义；只有 `ema` / `wilder_smooth` 两个自有递归可选 nan-aware。**任何「统一」动作都必须显式声明是产品决策（会改历史因子值），不能以 bug 修复的名义做。**
3. **`utils/ast/v2/` 契约面瘦身**——测试/审核/研究脚本移出；`descriptions.py` 加覆盖率守卫（现在 100% 但无守卫，新增原语漏写会静默为空）。
4. **numba 依赖的可替换性评估**——numba 面只有 2 个文件（§1.4），这使「把最热的内核改写成 numpy 向量化 / 其他后端」在结构上可行，可作为 numba 长期支持不及预期时的退路。

---

## 5. 路线图与验收清单

| **阶段** | **内容** | **验收** | **状态** |
|---|---|---|---|
| **Phase 0** | P1-8 加 `utils/__init__.py`；`requirements.txt` 补 `numba`/`ta-lib`/`openpyxl` | pytest 收集成功且 26/26 | ⬜ 未做 |
| **Phase 1a** | **P0-2 逐位一致批**：`persist` / `expanding_median` / `expanding_percentile` / `ema` / `wilder_smooth` 改 numba | 与 git HEAD 逐位对拍 + 26/26 | ✅ **已执行 2026-09-30**（见 §6） |
| **Phase 1b** | **P0-2 1-ulp 批**：`expanding_mean` / `expanding_std` / `hv` 闭式改写 | 需先过「排序/排名是否改变」闸 | ⬜ **待决策**（1 ulp，非逐位一致） |
| **Phase 1c** | ~~**P0-2 决策项**：`ts_ar_resid`~~ | — | ❌ **已否决**（法方程路线，见 §6.5.1）；QR 路线转 P2-24 |
| **Phase 1b′** ✅ | **P1-11 补回 numba 丢失的浮点告警** —— 379 条 `RuntimeWarning` 消失，其中 176 条结果仍含有限值 | 8 个 `*_core` + wrapper | ✅ **已完成**（§6.7）：漏报 0、数值 0 差异、开销 0.1–0.3% |
| **Phase 0b** ✅ | **P1-12 修回归探针的元组传参** —— 多参数原语真实路径从未被全量覆盖 | `tmp/strict_probe.py` | ✅ **已完成**（§6.9）：6 个原语数值差 0，异常差异 84→0 |
| **Phase 1d** | P0-1 的**可观测性与文档**部分（覆盖率报告 + `AI.md` 语义表，**不改数值**） | 覆盖率报告能区分 `rsi` 与 `hv` | ⬜ 未做 |
| **Phase 1e** | P1-2 参数双闸（含 (a)(b)(c) 三细节）；P1-7 权重 0；**P1-13 宏参数契约**；**P2-30** `TypeConstraint` 补 `param_ranges` | 定向用例 + 全量回归 | 🔶 **部分完成 2026-10-02**：P1-13（批次 1a+1b）与 P2-30（批次 2）✅ 已落地并 32/32 回归通过；P1-2 与 P1-7 ⬜ 未做 |
| **Phase 2** | P1-3 `_node_depth`；P1-6 MCTS 诊断隔离；P1-1 文档化 | 每个 bug 一条固化用例；MCTS 同 seed 对照 | ⬜ 未做（P1-4 已随方案 C 完成；**P1-5 已 obsolete 不进本阶段**，见下变更记录） |
| **Phase 2b** ⭐新 | **搜索侧纪律缺口**（第三轮复核新增）：**P1-14** MCTS 补第二道闸 + `add_condition` 去硬编码；**P1-15** MCTS 接 `ParamRange`；**P2-31** 监控器 (a)+(b) 同时修；**P2-32** 宏禁夹带 diagnostic；**P2-36** GP `_unbiased_cfg` 变量闭集 | 越界节点数 = 0；`freq_table` 非空断言；宏体依赖闭合 | ⬜ 未做（**建议先做 P1-14 与 P2-31**——前者是契约7 在 MCTS 侧的根本缺口，后者是已承诺能力从未工作） |
| **Phase 1f** ⭐new | **原语参数契约**（第三轮复核新增）：**P1-17** `ParamRange` 值域运行时强制（`cs_winsorize`/`ema`/`wilder_smooth`/`cs_scale`）；**P1-16** 源码零引用形参注册期断言（`vol_ratio`）；**P2-37** ddof 口径统一或标注 | 非法参数抛明确异常；`vol_ratio(CLOSE,…) != vol_ratio(OPEN,…)` | ⬜ 未做（**P1-17 与 P1-2 参数双闸同批最省**——同一处加校验，两类入口一起覆盖） |
| **Phase 0c** ⭐新 | **P2-33 对拍护栏入库** —— 把关键原语的差分对拍从 `tmp/`（被 gitignore，0 跟踪）移进版本控制；顺带补 P2-35 失败计数（否则搜索侧改进无法验证效果） | `regression_test.py` 覆盖率从 15/90 提升 | ⬜ 未做（**建议提前**——P1-8 的论证「没有可跑的套件，后面的修复都没有护栏」在此同样成立） |
| **Phase 3** | ① 列批量化 → ② 进程级并行 → ③ 差分测试固化 → ④ `nogil`+线程 | 列批量化后单表达式 < 50 ms | ⬜ 未做 |
| **Phase 4** | §3.3 的 6 道闸（**G1 numba 0.68 正式版 / G2 ta-lib cp315**） | 3.15 环境上 26/26 + 逐位一致 | ⬜ 阻塞于 G1/G2 |

**Phase 内容变更记录（2026-10-02 验收复核轮）**：

| 项 | 变更 | 依据 |
|---|---|---|
| **P1-4** | ✅ **移出 Phase 2** —— 求值语义已随方案 C 落地（§6.13），`test_macro_semantic_parity` 锁定位级一致 | 2026-09-30 执行记录 |
| **P1-5** | 🗑️ **移出 Phase 2** —— 标记 obsolete。证据载体 `_MACRO_NAMESPACE` 已随方案 C 硬删除，2026-10-02 重测四项全过（`tmp/recheck_p1_5_20261002.py`）：载体不在 / 原复现脚本不再复现 / 全局状态零残留 / 覆写仍原子。**无需任何代码改动** | 2026-10-02 重测 |
| **P1-13** | ⭐ **新增进 Phase 1e** —— 4 项宏参数差异（其中「多余实参静默截断」是**静默算错**、P1-2 (c) 指出宏闭包侧不在 `_check_node_safety` 管辖内），优先级高于 P1-2 本身 | 2026-10-02 实测 |
| **P2-30** | ⭐ **新增进 Phase 1e** —— 与 P1-13 同属「同一纪律的第二处散落」，一并修可避免再留第三个口径 | 2026-10-02 实测 |
| **P2-28** | 🔴 **定性升级：从「统一」改为「语义变更」** —— 改走 `eval_panel` 会让产出 inf 的历史信号由「假做多」变为「无信号」，**改变回测结果**。不得按纯重构合入，须 grep inf 暴露路径 + 记版本切点；保守替代 = 仅补 docstring 标注 | 2026-10-02 更正 |

**关于 1a/1b/1c 的拆分理由**：P0-2 的 7 个慢原语**不是同一类**——
- `persist`/`expanding_median`/`expanding_percentile`/`ema`/`wilder_smooth` 的输出是**布尔值、排序数组里的实际值、或纯递推**，**可以做到逐位一致** → 直接做，无兼容成本（1a 已完成）
- `expanding_mean`/`expanding_std`/`hv` 必须做闭式累加，**必然改变浮点累加顺序**（实测 1 ulp）→ 需要决策（1b）
- `ts_ar_resid` 的三种路线（批量 lstqp / numba 化 / 移出池）**都会改数值** → 需要决策（1c）

**关于 Phase 1 里 P0-2 的排序说明**：它虽然名义上是「性能」，但**同时是搜索正确性问题**（静默偏置），所以与 P0-1 并列而不是丢进 Phase 3。且它的收益（10x+）远大于 Phase 3 的任何一项——**先做它，Phase 3 的部分项目可能会变得不值得做**。

**每阶段的通用验收命令**

```powershell
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1
$env:NUMBA_CACHE_DIR="$env:TEMP\nbcache"; $env:NUMBA_CACHE_LOCATOR_CLASSES='numba.core.caching.UserProvidedCacheLocator'
python utils/ast/v2/regression_test.py            # 期望 26/26
pytest utils/ast/v2/regression_test.py -q         # Phase 0 之后应可用
# P0-2 专用：全池成本复测（§4.0 的脚本）→ 期望「一次函数调用的期望成本」从 205 ms 降到 < 20 ms
```

---

## 6. 执行记录（已完成 · 2026-09-30）

> 本节内容**已全部完成并验收**，供追溯与复用，不是待办。**当前待办见文首「待办」节。**

### 6.1 Phase 1a：5 个慢原语改 numba（逐位一致批）

**做了什么**：把 5 个慢原语从纯 Python 循环改成 numba，**输出逐位不变**。

| 原语 | 原实现 | 新实现 | 加速 (T=1200) |
|---|---|---|---|
| `persist` | Python 逐窗循环（每窗一次掩码 + 压缩分配） | `_persist_core`：numba 滑窗最小值 | 71–967x |
| `expanding_median` | `_expanding` + `np.median`（O(n²log n)） | `_exp_median_core`：numba 有序插入 | 62–70x |
| `expanding_percentile` | `_expanding` + `np.sort` 取值 | `_exp_percentile_core`：同上 | 41–42x |
| `ema` | Python 逐 bar 递归 | `_ema_core`（**种子留在 numpy 侧**） | 148–164x |
| `wilder_smooth` | Python 逐 bar 递归 | `_wilder_core`（同上） | 87–98x |

**关键设计决策（可复用的经验）**

1. **递归类原语：种子必须留在 numpy 侧。** 最初把 `r[period-1] = np.mean(x[:period])` 也写进 numba，结果 `ema` 差 1.8e-15。原因是 **numba 的 `np.mean` 是顺序求和，numpy 用 pairwise 求和**，两者可能差 1 ulp。种子只算一次、留在 numpy，递归部分（纯 IEEE 双精度串行运算）进 numba → **逐位一致**。
2. **顺序统计量可以用有序插入表做到逐位一致。** `expanding_median`/`expanding_percentile` 的输出**永远是排序数组里的某个实际值**（median 偶数时是两个中位数的 `(a+b)/2`），所以只要排序正确，取值就与 `np.sort` 后取值完全相同 → 允许重写算法而不改结果。
3. **`persist` 的冷启动期不能丢。** 候选实现用 pandas `rolling` 时，`[0, n-1)` 位置被算出了值，而原实现是 NaN —— `array_equal` 报 False 但 `max|diff|` 仍是 0（因为 NaN 参与了掩码）。**这类「NaN 位差异」必须单独统计**，不能只看 max diff。
4. **负索引回绕（P2-5）刻意未修。** `n < 1` 的 `persist` 仍走原 Python 循环，保证本次优化**零行为变更**；P2-5 留待单独修复。

**验收结果**

```
与 git HEAD 逐位对拍：14 个对拍项 × 12 组用例（含边界/全NaN/含0/短序列/len=1）
  → max|diff| 全部 0.000e+00，bit 全等 YES，NaN 位差异 0
回归套件：26/26 全部通过
契约面：FUNC_REGISTRY = 90（不变）
```

**效果（同一测量口径，T=1200 N=200）**

| 指标 | 优化前 | 优化后 | 变化 |
|---|---:|---:|---|
| 一次函数调用的期望成本 | 205.33 ms | **139.49 ms** | **-32%** |
| 前 5 名占期望成本 | 85.7% | 95.9% | 集中度上升（慢的原语没动） |

**剩余成本分布（优化后）**

| 原语 | 面板ms | 期望贡献 | 占比 | 归属 |
|---|---:|---:|---:|---|
| `ts_ar_resid` | 5976 | 65.5 ms | **46.9%** | Phase 1c（待决策） |
| `hv` | 3930 | 32.3 ms | 23.2% | Phase 1b（待决策，1 ulp） |
| `expanding_std` | 1876 | 24.0 ms | 17.2% | Phase 1b（待决策，1 ulp） |
| `expanding_mean` | 819 | 10.5 ms | 7.5% | Phase 1b（待决策，1 ulp） |
| 其余 85 个 | — | 7.2 ms | 5.2% | — |

**结论：-32% 只是把「能逐位做的部分」做完了。剩下的 95.9% 集中在 4 个原语上，且它们全都无法逐位一致** —— 要继续往下走，必须先过「1 ulp 改动是否可接受」这一决策闸（Gate ②：是否影响回测结果可比性）。

> ⚠⚠ **本节两处结论均已被推翻或取代，勿直接引用**：
> ① 「4 个原语全都无法逐位一致」**已证伪** —— 其中 3 个（`hv` / `expanding_std` / `expanding_mean`）复刻 numpy pairwise 求和顺序后**逐位一致**完成（416/416，max|diff|=0）。剩下 1 个 `ts_ar_resid` 确实无法逐位一致，但原因**不是**「闭式累加」，而是**基线是 LAPACK `gelsd`**，逐位复刻等于重写一个 LAPACK 驱动（详见 §6.5）。
> ② 本节成本表与「95.9% 集中」**已由 §6.5 完整取代**。同口径重测：优化前 **229.17 ms**（前 5 占 85.5%）、优化后 **109.78 ms**（`ts_ar_resid` 单独占 **82.28%**）。**「集中度上升」这个方向判断是对的，但机理被误读了** —— 不是「慢的原语没动」，而是**其余慢原语被优化掉后遮蔽效应消失**。

---

**与本模块无关，但影响本会话操作**

1. **`utils/ast/v2/__pycache__` 在本会话不可写** → numba `cache=True` 抛
   `RuntimeError: cannot cache function '_ts_mean_core': no locator available for file ...`
   → **`import utils.ast.v2` 直接失败**（连带 `signals.v5`/`factor.v6`/`utils.gp.v51`/`utils.mcts.v2` 全断）。
   这是 DSH 沙箱/Windows 文件权限产物，**非代码缺陷**（你正常运行时的 `.nbi/.nbc` 时间戳说明环境本身正常）。
   绕过方式：`$env:NUMBA_CACHE_DIR = "$env:TEMP\nbcache"; $env:NUMBA_CACHE_LOCATOR_CLASSES='numba.core.caching.UserProvidedCacheLocator'`。
   工作区**根目录**权限已修复（撤销命令见 `D:\01-Doc\Quant\dsh-acl-reports\`），但**子目录仍不可写**。

2. **待你清理的残留**（本会话内我无权删除）：
   - `tmp\_audit_imports_check.py`、`tmp\_audit_numba_cache_probe.py`、`tmp\_audit_tmpfile_probe.py`（子代理探针）
   - 根目录 4 个 `pytest-cache-files-*`（我跑 pytest 时产生的，沙箱内不可读写）
   若不介意，我可以对 `D:\01-Doc\Quant\ft2\tmp` 与仓库根再跑一次权限修复命令（会再要一次批准），之后即可清理。

### 6.2 TA-Lib 复用边界核实

起因：本次优化后有人问「`ema` TA-Lib 不是有吗，用现成的不更快？」——顺手把「**哪些原语本来就能用 TA-Lib**」全查了一遍，避免以后反复试错。

**现状：TA-Lib 已经被用得很充分。** `functions.py` 中**直接引用 `talib` 的原语共 15 个**，全部是纯直通（`rsi`/`atr`/`cci`/`macd`/`trima`/`kama`/`wma`/`dema`/`var`/`stddev`/`bb_width`/`tsf`/`linearreg`/`adx`/`natr`）。所以"该用库而没用"这个批评**不成立**。

**慢的原语慢，不是"忘了调 talib"，是 talib 没有。** TA-Lib 全部是固定窗口 `timeperiod` 指标，而 ft2 的慢原语是**扩张窗口**（从序列起点算）或**带 NaN 跳过的滚动**语义：

| ft2 慢原语 | TA-Lib 有吗 | 说明 |
|---|---|---|
| `expanding_mean/std/median/percentile` | **无** | 无扩张窗口版本；talib 也无 MEDIAN/PERCENTILE/QUANTILE 导出 |
| `persist`（连续 n 期 > 0） | **无** | 无 PERSIST 类导出 |
| `hv`（收盘收益年化波动） | **无** | ⚠ `talib.VOLATILITY` 名字相近但**口径不同**（真实波幅 TR 口径） |
| `wilder_smooth` | **无** | ⚠ `talib.WMA` 是线性加权，与 Wilder 的 `S_prev×(p-1)/p` 递归**权重结构不同** |
| `ts_ar_resid`（AR(1) 残差） | **无** | `LINEARREG`/`TSF` 是**价格**上的普通线性回归，非**收益率**上的 AR(1) |

**唯一"重复实现"的是 `ema` —— 但不能换。**

| 对拍（`talib.EMA` vs `_feature_ema`） | 结果 |
|---|---|
| 干净数据 | **逐位一致，max\|diff\| = 0.0** |
| 中段 NaN | 逐位一致 |
| **前导 NaN（3/5/25 个）** | **NaN 位完全不同** |

**根因**：TA-Lib 走原生 `startIdx` 语义，会**前移 lookback** 直到凑够 `period` 个有效值再起算，故前导缺失可恢复；ft2 直接 `np.mean(x[:period])`，含 NaN 则种子为 NaN 并沿递归永久传播。

> ⚠ **`_feature_ema` 的 docstring 旧版写「talib 同语义」，在前导 NaN 上不成立**，已于 2026-09-30 更正。
> 这也**修正了本会话早先的说法**——先前称"ft2 刻意选择了与 talib 不同的污染方式"是**机理说错了**：不是抄的时候选错，而是 **TA-Lib 在前导 NaN 上压根不污染**，ft2 没有实现 `startIdx` 前移。差别在**前导** NaN，不在"中段 vs 前导"。

**决策：不换 `talib.EMA`**，两点理由：① 收益微乎其微（5.0 vs 2.0 µs/列，而 `ema` 在 139.49 ms 池成本中占比 < 0.1 ms）；② 前导 NaN 语义会变（停牌开盘股从"整段 NaN"变为"可算因子"），属**数值 + 持仓口径**变更，须过闸门。**若将来决定统一，正确做法是补上 `startIdx` 前移，而非直接换库。**

**`ts_std` 与 `talib.STDDEV` 差 2.6%，是定义差异不是精度问题：**

```
ft2 ts_std     = 0.596001   ← ddof=1 (样本)
np.std ddof=0  = 0.58091
talib.STDDEV   = 0.58091    ← ddof=0 (总体)
比值 1.025978  =  sqrt(20/19) = 1.025978   ← 精确吻合
```

**`talib.STDDEV` 的 `nbdev` 是倍数（1/2/3），不是 ddof**。两者差 `sqrt(n/(n-1))` 倍。**仓库没写错**：`functions.py:49` 有 `ddof=1 (样本)` 分区，:583/:623 明写"与 talib 的差异是统计量定义不同，非不一致"，且 `_feature_stddev` 是**另一个原语**（走 `talib.STDDEV` 直通）。两个都存在、口径分明 —— 这块是健康的。（`ts_mean` vs `talib.SMA` 相对差 9.7e-16，那个才是真的累加顺序差异。）

### 6.3 结论已落到 6 处函数 docstring

按"记在函数注释里更直接"的判断，以下 6 处已在 `functions.py` 的 docstring 就地记录（`[核实] 2026-09-30` 标注）：

| 位置 | 记录内容 |
|---|---|
| `_feature_ema` | `talib.EMA` 对拍结果 + `startIdx` 根因 + **不换的决策与理由** + 旧 docstring 更正 |
| `_wilder_smooth` | talib 无对应函数；`WMA` 为何不可替代 |
| `_persist` | talib 无对应函数 |
| `expanding_median` | talib 无 MEDIAN 导出、无扩张窗口版本 |
| `expanding_percentile` | 同上 + 口径不变声明 |
| `_feature_hv` | ⚠ `talib.VOLATILITY` 名字相近但口径不同，勿替换 |

**变更性质**：全部为注释/docstring 修正，**零数值改动**，回归 26/26 通过。

### 6.4 Phase 1b：3 个慢原语改 numba（**推翻了 6.1 的「无法逐位一致」论断**）

**做了什么**：把 `expanding_mean` / `expanding_std` / `_feature_hv` 从逐 bar numpy 调用改成扁平 numba 循环，**输出逐位不变**。

> **前提更正**：6.1 与 §4.0 都断定这 3 个原语「因必须闭式累加而**无法逐位一致**，只能接受 1 ulp 漂移」。**该论断已证伪。** 实测发现 numpy 的求和是 **pairwise**（`pairwise_sum_DOUBLE`）而非顺序累加，只要在 numba 里**逐窗复刻同一套结合顺序**，即可逐位一致 —— 无需改用 O(1) 闭式运行和，因而**无需开「1 ulp 能否接受」的决策闸**。

#### 复刻 numpy 求和顺序的实测结论

```
np.mean(x)          == pairwise_sum(x) / n                            → 19/19 逐位一致
np.std(ddof=1)      == sqrt(pairwise_sum((x-mean)^2) / (n-1))          → 18/18 逐位一致
（对照组：顺序累加仅 7/19 巧合命中；n<8 时两者本就同序）
```

`pairwise_sum_DOUBLE` 的规则：`n<8` 顺序累加；`8≤n≤128` 八累加器 + 合并式 `((r0+r1)+(r2+r3))+((r4+r5)+(r6+r7))`；`n>128` 在「≤n/2 的最大 8 的倍数」处切分后**递归**求两个子块再相加。

#### 三个实现陷阱（均实测踩过，记录以免重蹈）

| 陷阱 | 症状 | 结论 |
|---|---|---|
| **numba 递归 njit + `cache=True`** | 编译器级段错误 `0xC0000005`，无 Python 异常，import 后首次调用即崩 | 不可用；改用非递归展开 |
| **把递归二分改成迭代单累加器** | 结合顺序从 `(A+B)+(C+D)` 变成 `((A+B)+C)+D` | 浮点加法可交换、**结合序不可换** |
| **「栈 + COMBINE 标记」模拟递归** | 标记的子节点需压在其上方，而该槽位可能已被左子树的**已完成值**占用 → 覆盖丢值（实测 `n=249` 起得 42×194 而非 42×249） | 改用**节点数组 + 按 id 递减自底向上归约**；另需跟踪 `max(左,右)` 估容量、叶子用 `nlr=-1` 标记跳过、每节点**写回自己**（写给父节点会让内部节点自身的值从未落盘） |

#### 验收结果

```
与 git HEAD 原实现逐位对拍：2 组用例集 × 12 组数据 × 参数组合 = 416 条输出
  → 失败 0；expanding_mean / expanding_std / hv 的全局 max|diff| 全部 0.000e+00
  → NaN 位置不匹配数 0
  → RuntimeWarning 文案与条数一致（numpy 单次 np.std 即发 2 条，已照抄）
  → 1D 守卫文案逐字一致
回归套件：26/26 全部通过
契约面：FUNC_REGISTRY = 90（不变）
```

**效果（同口径头对头，T=1200；跨步 = `eval_colwise` 实际传入的 `v[:, j]`）**

| 原语 | 原 | 新 | 加速 |
|---|---:|---:|---:|
| `expanding_mean` p=20 / p=60 | 4.32 / 4.20 ms | 1.03 / 1.18 ms | **4.2x / 3.5x** |
| `expanding_std` p=20 / p=60 | 10.21 / 9.36 ms | 1.71 / 1.66 ms | **6.0x / 5.6x** |
| `hv` p=20 / p=60 | 20.85 / 19.71 ms | 0.27 / 0.30 ms | **76.9x / 66.0x** |

连续数组下加速相近（4.8x / 6.0x / 77.5x），说明跨步访问不是主要开销。

#### 全量对拍（不止改动的 3 个：90 个原语整棵树对比 git HEAD）

除 416 条定点对拍外，另做**整棵树对比**：`git archive c09b506` 解出改动前的完整仓库，两棵树各跑同一探针（`tmp/full_regress_probe.py` / `e2e_probe.py`）。

| 覆盖面 | 规模 | 结果 |
|---|---:|---|
| 90 个原语 × 16 组数据 × 各参数组合 | **4884** 条记录 | 逐位一致 **3823**；行为差异 **0** |
| 端到端 `eval_panel`（嵌套 / `cs_` / 宏 / 2D 面板） | 20 表达式 × 3 数据 × {1D,2D} = **120** 条 | 逐位一致 **120/120** |

探针把**异常也当行为记录**（异常类型 + 文案），故「报错变返回值」「文案变化」也会被捕获；实测行为差异 0。数据组含：随机游走、8% NaN 孔洞、前导/尾部 NaN、NaN 块、常数、1e-300 非规格化、1e300 溢出、混合量级、含 ±inf、正负零重灾区、全 NaN、仅 1 个有效值、len=1/3。三个改动原语额外补了 pairwise 切分边界长度 `1,2,7,8,9,…,127,128,129,…,255,256,257,…,512,513`。

**唯一 5 条差异全部落在 `natr`，且与本次改动无关** —— 定位结论：纯直通 `talib.NATR` 在**退化输入**下读未初始化内存，**同进程、同一数组连调两次结果就不同**（输出为 `1.07e+087` 一类垃圾值）。触发条件为价格恒 0（分母 ATR=0）或价格到 1e-300 非规格化区间。**两棵树（改动前/后）皆复现**，故非回归。已记为 P2-23。

> 附带一条方法论：首轮比对曾报 96 条差异，其中 91 条是**比法自身的假阳性** —— 只屏蔽了 NaN 没屏蔽 inf，`inf - inf = nan` 被当成了数值差异。**浮点对拍必须把 NaN / ±inf 按「位置 + 正负号」比，不能拿去减。** 这已是本次会话第四个「先下结论再验证」的例子（§0 方法论记录）。

#### 在 §4.0 口径下的全池成本外推

§4.0 的口径是「面板成本 = 单列 1D 成本 × N(200)」，再乘采样概率得期望贡献。**本次实测的单列成本与 §4.0 对应行逐行吻合**，故可直接在 §4.0 口径下外推本次改动：

| 原语 | 单列原 | 单列新 | 期望贡献原 | 期望贡献新 |
|---|---:|---:|---:|---:|
| `expanding_mean` | 4.32 ms | 1.03 ms | 11.05 ms | **2.63 ms** |
| `expanding_std` | 10.21 ms | 1.71 ms | 26.10 ms | **4.38 ms** |
| `hv` | 20.85 ms | 0.27 ms | 34.30 ms | **0.45 ms** |
| 合计 | | | 71.45 ms | **7.46 ms** |

**全池期望成本 139.49 → 约 75.5 ms**（Phase 1a 后再降约 46%，累计 205 → 75.5 ms 约 **-63%**）。

> ⚠ **这是外推值，不是完整复测。** 只对本次改动的 3 个原语做了同口径实测；「其余 85 个」的汇总本次未能复现（脚本测得 14.38 → 14.06 ms，与 §4.0 的量级对不上，疑为本次脚本的汇总口径有误），因此**「剩余成本集中在 `ts_ar_resid`」这一结论尚未复现**。已记为待办 P0-2b′：先修测量口径，再完整重测全池成本表，勿直接引用上表的合计数。
>
> ✅ **P0-2b′ 已于 2026-09-30 完成，见 §6.5。** 本段外推值（75.5 ms）与实测（**109.78 ms**）不符，**以 §6.5 为准**。差异根源即上述「汇总口径有误」：本次重测发现 `param_pool` 类原语须**逐值跑**再取均值（`ts_ar_resid` 的 order=3/5/10 成本差 3.6 倍），而 `param_ranges` 类须按连续采样而非只跑一个代表值。

---

## 6.5 P0-2b′：全池期望成本重测（已完成 · 2026-09-30）

### 为什么重测

§4.0 与 §6.1/§6.4 的成本表基于未修正的测量口径：① 1D 原语只按单一代表参数计时，未按 `param_pool` 逐值取均值；② `param_ranges` 类原语未按连续采样计。P0-2b′ 要求先统一口径再重测。

### 方法

```
基线      git archive e8ea147（Phase 1a 的父提交，即两轮优化开始前的树）
          校验：functions.py 2070 行，无 _pairwise_sum / _persist_core ✓
当前      HEAD（876de4c）
同一脚本  tmp/probe_pool_cost.py [树根]   两棵树跑完全相同的流程
数据      T=1200，1D 原语按 N=200 折算面板成本
参数      param_pool 逐值计时后取均值；param_ranges 按 min/中位/max 三点
权重      TreeGenConfig._flat_pool() 采样概率，89 个原语，权重合计 12.3034
```

### 结果

| 指标 | 优化前 `e8ea147` | 当前 `HEAD` | 变化 |
|---|---:|---:|---|
| **全池期望成本** | **229.17 ms** | **109.78 ms** | **2.09x** |
| 前 5 名占期望成本 | 85.5% | 90.8% | 集中度上升 |
| `ts_ar_resid` 单项占比 | **39.86%** | **82.28%** | 遮蔽效应消失 |

逐原语（面板成本 ms）：

| 原语 | 优化前 | 当前 | 加速 | 说明 |
|---|---:|---:|---:|---|
| `hv` | 4002.39 | 61.22 | 65.4x | Phase 1b |
| `expanding_median` | 2407.71 | 56.81 | 42.4x | Phase 1a |
| `expanding_percentile` | 1341.84 | 40.37 | 33.2x | Phase 1a |
| `expanding_std` | 1856.46 | 297.56 | 6.2x | Phase 1b |
| `expanding_mean` | 794.05 | 175.83 | 4.5x | Phase 1b |
| `ts_ar_resid` | 8335.47 | 8242.82 | **1.01x** | **未动** |

**两轮优化共省下约 107 ms，占优化前总量的 47%。**

### 推翻的旧结论

| 旧记录（§4.0 / §6.1） | 实测 |
|---|---|
| `ts_ar_resid` 占期望成本 **47%** | 优化前 **39.86%**、优化后 **82.28%**。**两个状态下都不是 47%** |
| `ts_ar_resid` 6180 ms | 对应 `order=5` 单值（29.7×200=5934ms）。按 `order∈{3,5,10}` 均值应为 **8243 ms** |
| 「-32% 只是把能逐位做的部分做完了，剩下 95.9% 集中在 4 个原语上，且**全都无法逐位一致**」 | ① 4 个里 3 个**已逐位一致完成**；② 唯一剩下的 `ts_ar_resid` 无法逐位一致的原因**不是闭式累加**，而是基线是 LAPACK `gelsd` |
| 「集中度上升（慢的原语没动）」 | 方向对，**机理误读** —— 不是「没动」，而是**别人被优化掉后遮蔽效应消失** |

### P0-2c 的实测结论（`ts_ar_resid` 优化可行性）

**做法**：滚动窗口 OLS → 法方程 `X'X β = X'y` + 手写 Doolittle LU（含右端项前代），全 numba，无 LAPACK 调用。`functions.py:1359-1395` 现为纯 Python 逐窗 `np.linalg.lstsq`（附近所有 `ts_*` 回归都已 numba 化，唯独它没有）。

| order | 现状 | 新实现 | 加速 | max\|Δ\|/残差std | 中位 |
|---:|---:|---:|---:|---:|---:|
| 3 | 19.59 ms | 0.293 ms | **66.8x** | 2.30e-11 | 1.27e-12 |
| 5 | 29.69 ms | 0.669 ms | **44.4x** | 5.19e-11 | 2.11e-12 |
| 10 | 71.28 ms | 2.809 ms | **25.4x** | 1.77e-10 | 4.29e-12 |

若采纳，全池 **109.78 → 21.78 ms**（再 5.04x），`ts_ar_resid` 占比 82.28% → 12.25%，新的第一名变成 `expanding_std`（3.80 ms）。三轮合计 **229.17 → 21.78 ms = 10.5x**。

**⚠️ 不是逐位一致，且不是对称的舍入差异 —— 已被高精度基准证伪为「单向精度退化」**（见下方 §6.5.1）。法方程把条件数**平方**了（`cond(X)≈4.7e4 → cond(X'X)≈2.2e9`），**逐位复刻 LAPACK `gelsd` 等于重写一个 LAPACK 驱动，不可行**。带列主元的 QR 精度更高，**但未评估**，记为 P2-24。

**❌ 结论（2026-09-30 终审）：法方程路线否决，`ts_ar_resid` 保持不动。** 全池那 82.28% 的成本先认下来 —— 剩余成本已分散到 80 多个原语（第一名 `expanding_std` 只占 3.5%），继续挖的边际收益很低。

**其他实测记录**：
- 原语全库零业务调用，只在 `registry.py:351` 注册、`descriptions.py:39` 描述，**没有任何策略/脚本/模板在用**。故「移出搜索池」对存量零影响。
- `descriptions.py:39` 给 GP 看的描述写「**AR(1)**」，实际是 AR(p) 默认 order=5 —— P3 已记录，**该描述错误会直接影响 GP 生成质量，建议优先修**。
- `registry.py:351` 分类 `relation`，`param_pool=[3, 5, 10]`。

> ⚠ **方法论（本轮第五次误判，且性质最严重）**：本次先报了「法方程 47.5x / Householder QR 31.8x」，**未先验证正确性**。两个实现都因**漏了右端项前代**（消元时只更新 `A` 未更新 `b` 却直接回代）而输出垃圾值，残差偏差达数个标准差。后用 3×3 已知解系统（`x=[3,1,-2]`）做单元校验才定位。**高速数值优化必须先做已知解单元校验** —— 错误的实现往往更快、更"看起来对"。定位过程：装配逐位一致（`max|Δ|=0.0`）而求解不一致 ⇒ bug 在 LU；纯 Python 与 numba 输出相同 ⇒ 是算法错不是 numba 错。

---

### 6.5.1 `ts_ar_resid` 高精度基准复测 → 法方程路线否决

#### 基准的选择（以及第一次选错）

用 `Decimal` 50 位十进制做法方程 + 部分主元消元作基准。基准算法虽与被测同为法方程，但精度差 **35 个数量级**，基准自身误差约 `1e-50 × cond(1e18) ≈ 1e-32`，可视为精确解。

> ⚠ **第一次基准选错，已作废**：`np.longdouble` 在本机尾数是 **52 位 = float64**（Windows 无 80 位扩展精度），且基准函数用的正是法方程 —— **等于拿 numba 版和它自己比，24 组全报「numba 完胜」**。**循环论证的教训：基准必须独立于被测对象的算法，且精度需经核实（本机 longdouble 不是高精度）。**

#### 结果：24 组无一例外，现有的 LAPACK `gelsd` 更准

| 数据类型 | order | `cond(X'X)` | 原实现误差 | numba 法方程误差 | 更准者 |
|---|---:|---:|---:|---:|---|
| 随机游走 | 5 | 1.10e+08 | 5.67e-14 | 2.97e-12 | **原实现**（53x） |
| 强趋势+噪声 | 5 | 1.67e+08 | 6.40e-14 | 3.15e-12 | **原实现** |
| 均值回复(OU) | 5 | 1.62e+10 | 5.69e-13 | 4.71e-10 | **原实现**（830x） |
| 波动率状态切换 | 5 | 6.79e+08 | 1.19e-13 | 9.97e-12 | **原实现** |
| 厚尾(t分布) | 5 | 4.31e+08 | 3.76e-14 | 1.83e-12 | **原实现** |
| 低波动 | 5 | 2.19e+12 | 4.05e-12 | 4.17e-08 | **原实现**（10000x） |
| 阶跃+游走 | 5 | 1.44e+08 | 8.36e-14 | 4.38e-12 | **原实现** |
| 几乎常数 | 5 | 3.44e+18 | 3.66e-05 | **2.05** | **原实现**（残差全是噪声） |

（误差为中位数，已按残差标准差归一；`order` 取 3/5/10 三档，8×3=24 组结论一致）

#### 三类问题

**① 精度单向退化** —— 不是对称舍入波动，差距随条件数线性放大。

**② 静默失效（最严重）**

| 输入 | 原实现有限值 | numba 有限值 | |
|---|---:|---:|---|
| 常数序列 | 176 | **0** | 全部 NaN |
| 仅 2 个不同值 | 176 | **0** | 全部 NaN |
| 量级 1e-300 / 1e300 | 176 | **0** | 全部 NaN |

根因：LU 在主元**恰为 0** 时返回失败 → `continue` → 留 NaN；而 `gelsd` 走 SVD **按 `rcond=None` 截断秩并返回最小范数解**，退化时仍给答案。**因子静默变全 NaN，不报错不留痕** —— 即 P0-1 那类缺陷。

**③ 趋势型数据上直接算错**

```
完全线性序列    原 176 个有限值 / 新 170 个,  max|Δ| = 1.16e+03
线性+极小噪声   原 176 / 新 169,              max|Δ| = 6.92e+03
```

序列值域仅 50–200，残差却差 1160。而**带趋势的价格序列是真实行情最常见的形态** —— 首轮只在纯随机游走上测，那是最乐观的情形。

#### 决策

**法方程路线否决，`ts_ar_resid` 保持不动。** 原提的三个选项作废：「接受 1e-11 差异」建立在"对称舍入差异"的错误前提上；「追求逐位一致」等于放弃优化；「QR 版」未评估，转 P2-24。

**若将来要做，只能走 QR（带列主元）** —— 它不平方条件数，且能正确处理秩亏退化。验收必须包含：24 组高精度基准 + 上述全部边界用例（常数/双值/极端量级/线性趋势）。

---

## 6.6 8 个已优化原语的严格复测（2026-09-30）

### 为什么重测：原验证框架有三个结构性缺口

上一轮 §6.4 的全量对拍（4884 条）用 `c09b506` 当基线 —— **而 `c09b506` 已包含 Phase 1a**：

```
e8ea147 ──→ c09b506 ──→ f73eb8d
   ↑            │            ↑
Phase 1a    Phase 1a      Phase 1b
(5 个原语)  已含于基线   (3 个原语) ← 原对拍只覆盖到这里
```

即 **Phase 1a 的 5 个原语在两棵树里完全相同，那 4884 条记录对它们等于什么都没验**。加上另外两个缺口：

| 缺口 | 原状 | 后果 |
|---|---|---|
| ① 基线选错 | 用 `c09b506` | Phase 1a 的 5 个原语从未被全量覆盖 |
| ② **警告未捕获** | `warnings.simplefilter('ignore')` | **整整一层行为被系统性屏蔽** —— 而"静默失效"恰恰就在这一层 |
| ③ 边界覆盖不足 | 只对 3 个原语补边界长度 | 其余 5 个的窗口切分边界未测 |

**根因不是"测得不够多"，是探针 `simplefilter('ignore')` 那一行使验证框架只能覆盖行为的单一维度。** 这与 §6.5.1 的"先报速度后验正确"、§6.4 的"先跑出 96 条差异再判定"是同一类错误。

### 改进后的探针（`tmp/strict_probe.py`）

- 基线改为 **`e8ea147`**（两轮优化之前），一轮对拍覆盖**两轮全部改动**
- **逐次 `warnings.catch_warnings(record=True)`**，记录 `(类别, 消息)` 全序列
- 8 个改动原语**全部**补 pairwise 切分边界长度 `[1,2,3,7,8,9,15,16,20,21,31,32,63,64,65,127,128,129,191,192,255,256,257,320,511,512,513]`
- 数据集由 16 组扩到 **26 组**，新增：`inf_and_nan`（inf 与 NaN 混合）、`inf_run`（inf 连续段）、`nan_then_inf`、`signed_zero`（正负零交替）、`subnormal`、`over`（1e308 溢出）、`allinf`、`two_valid`、`len0`、`trend`、`linear`（完全线性 = AR 不可识别）、`near_flat`
- 比对**五项**：数值（逐位） / NaN 位 / ±inf 位 / 形状 / 异常类型+消息 / 警告序列

### 结果：数值层面完全站得住

> ⚠ 本节记录数 **14084** 是 **P1-12 修复前**的口径（元组 `param_pool` 未展开 + 多槽位原语误套标量边界长度）。**P1-12 修复后为 13328 条**，结论不变且更干净（异常行为差异 84→0），见 §6.9。下表数字按本节口径保留，供追溯。

```
记录数 14084（基线与当前键集合一致）
  全部一致       13991
  数值不一致          0    ← 8 个原语全部逐位一致
  NaN 位不一致        0
  ±inf 位不一致       0
  形状不一致          0
```

那 9 条数值差 + 1 条 NaN 位差**全部来自 `natr`**，是已记录的 TA-Lib 未初始化内存缺陷（P2-23），与本次优化无关。

| 原语 | 记录数 | 数值差 | NaN差 | inf差 | **警告差** |
|---|---:|---:|---:|---:|---:|
| `persist` | 840 | 0 | 0 | 0 | **0** ✅ |
| `expanding_median` | 812 | 0 | 0 | 0 | **0** ✅ |
| `expanding_percentile` | 868 | 0 | 0 | 0 | 0（另有 84 条异常差，见下） |
| `ema` | 868 | 0 | 0 | 0 | **103** ⚠️ |
| `wilder_smooth` | 840 | 0 | 0 | 0 | **24** ⚠️ |
| `expanding_mean` | 812 | 0 | 0 | 0 | **52** ⚠️ |
| `expanding_std` | 812 | 0 | 0 | 0 | **175** ⚠️ |
| `hv` | 812 | 0 | 0 | 0 | **25** ⚠️ |

**⇒ 2.09x 加速是真的，逐位一致也是真的，两轮优化应当保留。**

### 但发现一个优化引入的新缺陷（P1-11）

**379 条 numpy `RuntimeWarning` 在 numba 化后消失**（数值仍逐位一致，丢的是可观测性）。根因：`njit` 内部运算**不走 numpy 的浮点错误检查**。

丢失的警告类型：`invalid value encountered in subtract`（22969 次）、`in reduce`（16901 次）、`overflow encountered in square`（5734 次）、`invalid value encountered in scalar subtract/add/multiply`（127 次）。

**其中 176 条（46%）的返回值仍含有限值** —— 这是最要紧的一类：

> 返回值里**有有限值**，结果「看着完全正常」，但基线明确警告了浮点异常。信号现在彻底消失，排障时无从追溯。

严重性评级：**中等**。理由：值没变，因子计算结果完全正确；丢的是排障线索。但这恰好落在项目已认定的风险区 —— P0-1 整条都是关于退化数据的不可观测性。

**修法可行**：`expanding_std` 的 ddof 告警（`Degrees of freedom <= 0`）已经是「在 wrapper 里显式检测并 `warnings.warn`」的模式，照此扩展即可。

### 同时暴露探针的第二个缺陷（P1-12）

`expanding_percentile` 的 84 条异常差异，追下来是**探针自身的传参错误**：`call()` 把 `param_pool` 里的元组 `(0.1, 20)` 当**单个**位置参数传入，而该原语签名是 `(x, p, min_p)`。

**这意味着全量对拍里 `expanding_percentile` 从未用真实参数跑过** —— 一直在我探针的畸形调用路径上"验证"着。畸形调用下的行为差异是真实的（基线部分返回 ok，当前一律 `TypeError`），但对正确调用无意义。

**已用正确签名补测：两棵树 15/15 完全一致**（长度、有限值数、警告数全同）✅。但**其他多参数原语仍未补** —— 这是 P1-12 的待办。

### 本节结论

| 项 | 判定 |
|---|---|
| 两轮优化（2.09x + 逐位一致） | ✅ **保留** —— 经更严的复测站得住 |
| `ts_ar_resid` numba 化 | ❌ **否决** —— 见 §6.5.1 |
| numba 丢失浮点告警（P1-11） | ⚠️ **建议补回** —— 优化引入的新缺陷 |
| 探针多参数覆盖（P1-12） | ⚠️ **最紧急** —— 只改探针，无业务风险 |

### 本轮第六次误判（补记）

`warnings.simplefilter('ignore')` 让验证框架**系统性看不见整整一层行为**，而我在这个框架下跑了 4884 条对拍、写了"全部逐位一致"（数值层面确实成立）、并据此判定优化安全。**结论没错，但支撑它的证据比想象的窄得多。**

> **补进通用规则**：对拍框架不仅要比**返回值**，还要比**副作用与信号** —— 异常类型与消息、告警序列、返回形状。`ignore` 掉告警等于把"这里出过错"这个事实从证据里删除。

---

## 6.7 P1-11：补回 numba 丢失的浮点告警（已完成 · 2026-09-30）

### 问题

`njit` 内部运算不走 numpy 的浮点错误检查。`expanding_mean`/`expanding_std`/`ema`/`wilder_smooth`/`hv` 在 Phase 1a/1b 改 numba 后，原实现会发的 `RuntimeWarning` 全部静默消失 —— 严格复测实测 **379 条**，其中 **176 条（46%）返回值仍含有限值**，即结果「看着正常」却再无任何提示。

### 先测清触发条件，再动手

原实现的告警行为**逐原语、逐输入而异**，实测：

| 输入 | 告警 |
|---|---|
| `walk` / `nan_holes` / `allnan` / `flat` / `tiny` / `subnormal` / `mixed_mag` | **全部无告警** |
| 含 **±inf** 的 6 种 | 大多触发 |
| `huge`（\|x\|>1.34e154） | 仅 `expanding_std` 触发 `overflow in square` |

**NaN 不触发，inf 才触发**；且 `expanding_mean` 在 `allinf` 下不告警、在 `with_inf` 下告警 —— 因为触发的是 **invalid 运算**（`inf+nan`），而 `inf+inf=inf` 不算 invalid。

### 方案：超集检测 + 自己的文案

**逐条复刻不可行** —— 精确还原需重跑原 numpy 算式，那恰是要避开的 O(n·d) 开销。故：

- 新增 `functions._warn_degenerate(name, arr, square_risk=False)`，检测 **±inf**（+ 二阶矩原语额外检测 **|x| > 1.34e154** 平方溢出）
- **按超集条件告警：宁可多报，不可漏报**
- 文案描述「检测到什么」，**明确不冒充实为 numpy 原文**，并指向本节
- 接入 5 个原语：`expanding_mean` / `expanding_std`(带 `square_risk`) / `ema` / `wilder_smooth` / `hv`(带 `square_risk`，检测对象是送进内核的 **`rets`** 而非 `close` —— `inf` 进 close 后经 `np.diff` 可能变成 `nan`)
- **只增告警，不改任何数值**

### 验收

| 项 | 结果 |
|---|---|
| **漏报**（基线报警而现在静默） | **0** ✅ |
| 5 个原语的数值不一致 | **0** ✅（逐位一致未受影响） |
| 性能开销 | **0.1–0.3%** ✅（`_warn_degenerate` 实测 1.00 µs，无 `square_risk` / 4.60 µs，有；核心本身 872–1460 µs） |
| 回归套件 | 26/26 ✅ |

告警账目（5 个原语 4116 条 ok 记录）：

| | |
|---|---:|
| 两边都无告警 | 3160 |
| 两边都告警、文案完全相同 | 168（`expanding_std` 的 ddof 告警原样保留） |
| 两边都告警、文案不同 | 466（用本文案） |
| 只有现在告警（**超集多报**） | 322 |
| **只有基线告警（漏报）** | **0 ✅** |

**代价**：多报 322 条。相对收益（找回 176 条「看着正常却无提示」的可观测性）可接受，且 `warnings` 模块默认按位置去重，不会刷屏。

### 顺带的方法论修正

测量 `_warn_degenerate` 开销时，一度把 `expanding_mean` 的 1.205 ms 与 **§6.4 另一场次**记录的 1.03 ms 对比，得出「慢了 17%」的错误结论。归因后发现：同场次下 wrapper 只比裸核心慢 1.8%，真实开销 1–4.6 µs。

> **补进通用规则**：**基准必须同场次测**。跨场次/跨机器的比对会把机器状态差异误判成代码回归 —— 与 §6.5.1「基准必须独立于被测算法」是同一条原则的两面：基准既要**独立**，也要**同期**。

---

## 6.8 两轮优化的真实收益：按 GP 采样分布的端到端测量

§6.5/§6.6 回答的是「优化对不对」，本节回答「优化值不值」。

### 方法

池期望成本（109.78 ms/调用）是**被 1.1% 概率的昂贵原语主导的期望值**，不等于典型表达式的代价 —— 两者差约 30 倍。故须按真实分布测：

- 表达式按 `TreeGenConfig._flat_pool` 的**真实权重**随机生成原语调用（深度 3–6，二元运算）
- 走真实求值路径 `parse_expression` → `eval_colwise(tree, data, T=1200, N=200)`
- 80 个表达式，基线 `e8ea147` vs 当前 HEAD

**8 个改动原语占调用点 9.6%（68/712）**，但因每个比典型原语慢 40–65 倍，时间份额约 83% —— 与池成本表的集中度吻合。

### 结果（各跑 3 次，取最佳值）

| | 基线 `e8ea147` | 当前 HEAD | 加速 |
|---|---:|---:|---|
| **均值** | 2199.70 ms | **866.03 ms** | **2.54x** |
| **中位** | 90.89 ms | **44.39 ms** | **2.05x** |
| p90 | 6615.01 ms | 1426.83 ms | 4.64x |
| 80 个合计 | 176.0 s | 69.3 s | 省 106.7 s |

**中位数也快 2.05x**，说明不是长尾作祟，是典型表达式本身在变快。折算到 10,000 个体的 GP 评估，省约 **3 小时**。

### ⚠️ 本次测量本身方差很大（单次采样不可用）

同一棵树连跑三次，均值落在 **866 / 937 / 1449 ms**（极差 67%），基线同样落在 2200–3361 ms。**早期只跑一轮就得出「3.5x」是偏乐观的**，正确值约 **2.5x（均值）/ 2.0x（中位）**。

方差来源：长尾由 `ts_ar_resid` 主导（p90/max 差两个数量级），单条表达式的耗时受调度与 GC 影响明显。

> **补进通用规则**：**端到端/长尾类基准必须重复多次取最佳值**。P1-11 的验收中，「单次 822 → 单次 1490 = 回归 81%」也是同一噪声造成的假警报；归因后确认真实开销仅 0.1–0.3%。

### 结论

**两轮优化应当保留。** 端到端 2.5x（均值）/ 2.0x（中位），且 P1-11 已把其唯一遗留的可观测性代价补回，代价为 0.1–0.3% 性能开销、0 漏报、0 数值变化。

**回退不划算**：等于为一件已用 0.3% 成本修好的事，付出约 3 小时/次的运行代价。

**剩余瓶颈已收敛到一个点**：中位 44 ms（健康），但 p90/max 仍差两个数量级，几乎全部来自 `ts_ar_resid` —— 而该原语的 numba 化路线已否决（§6.5.1），QR 路线转 P2-24。**尾部是独立的技术挑战，不构成回退理由。**

---

## 6.9 P1-12 + P2-25：探针多参数覆盖 + 描述更正（已完成 · 2026-09-30）

### P1-12：影响面比预估大 —— 6 个原语，不是 1 个

枚举 `param_pool` 含元组的原语，实际有 **6 个**（此前只确认了 `expanding_percentile`）：

| 原语 | 位置参数 | `param_pool` |
|---|---:|---|
| `amt_ratio` | 2 | `[(5, 20)]` |
| `expanding_percentile` | 2 | `[(0.1,20), (0.5,20), (0.9,20)]` |
| `granger_f` | 2 | `[(60,5), (120,5), (60,10), (120,10)]` |
| `macd` | 3 | `[(12, 26, 9)]` |
| `ts_autocorr` | 2 | `[(1,10), (5,20), (10,60)]` |
| `vol_ratio` | 2 | `[(5, 20)]` |

探针一律把元组当**单个**位置参数传入 ⇒ 这 6 个原语**全程在畸形调用路径上被「验证」**，真实路径从未覆盖。

### 修法：按签名构造，不再猜

- 用 `inspect.signature(spec.func)` 计算**位置参数槽位数** = 签名参数数 − `data_args`
- `param_pool` 里的元组按槽位数**展开成多个实参**；标量从左填、其余留 `None`
- `call()` 传递前**去掉尾部 `None`**，避免覆盖默认值
- 边界长度测试**只对单槽位原语**保留 —— 它测的是 pairwise 求和切分边界，对 `expanding_percentile(x, p, min_p)` 塞标量只会得到无意义调用

### 结果

```
记录数 13328   （修复前 14084；差 756 = 多槽位原语不再套用标量边界长度）
异常行为不一致:  84  →  0     ✅
全部一致: 13320 / 13328
```

6 个多参数原语的真实路径核验：

| 原语 | 记录数 | 能算 | 出有限值 | **数值差** | 状态差 |
|---|---:|---:|---:|---:|---:|
| `amt_ratio` | 56 | 56 | 40 | **0** | 0 |
| `expanding_percentile` | 112 | 84 | 66 | **0** | 0 |
| `granger_f` | 140 | 140 | 0 | **0** | 0 |
| `macd` | 56 | 56 | 38 | **0** | 0 |
| `ts_autocorr` | 112 | 84 | 45 | **0** | 0 |
| `vol_ratio` | 56 | 56 | 46 | **0** | 0 |

**修完后剩余的 8 条数值差异仍全部是 `natr`**（P2-23 的未初始化内存不确定性，两次跑的 Δ 值不同可自证）。

**`granger_f` 全 NaN 是探针构造使然，非缺陷**：探针的第二个数据参数取第一个的 `roll(1)`，对 Granger 因果而言是完全共线 → 回归奇异 → NaN。换成真正独立的两列后正常输出 261/320 个有限值。

> 顺带记录两处探针自身的既存缺陷（本轮未修，不影响对拍结论）：① `wilder_smooth` / `ts_quantile` / `beta` 的第 2 参数**无默认值**，探针的首个用例 `params=[None]` 必然 TypeError（784/84/28 条），两树一致故不产生假差异，但这些用例无信息量；② `cs_*` 族需 2D 面板，探针只喂 1D，全部走 ValueError 分支（应有 2D 用例覆盖，见下）。

### P2-25：`ts_ar_resid` 描述更正

```
改前: AR(1) 自回归残差。用途：剔除自相关后的"新信息"。
改后: AR(p) 自回归残差 (order 决定阶数 p, 默认 5; 窗口自动推导)。用途：剔除自身惯用模式后的"新信息"。
```

与实际签名 `(x, order=5)` / `param_pool=[3,5,10]` 一致；全库已无 `AR(1)` 残留。

**这类改动应优先于优化**：原语零业务调用，改描述零数值风险，而错误描述会**持续误导 GP 生成**（GP 读的是描述文本）。

### 关键澄清：P1-12 的 bug **不影响用户功能**

「6 个原语此前未被验证」听起来像是产品有 bug，**不是**。探针的错误在 `tmp/` 测试代码里，**产品路径从未经过**。

`utils/gp/v51/tree_gen.py:124-128` 原本就正确处理元组：

```python
if isinstance(chosen, tuple):
    for p in chosen:
        args.append(make_const(p))
```

实测（`_build_call_args` 各 400 次）**6/6 全部合格** —— 尾部实参无 Tuple/List 节点残留，实参个数与签名槽位数全部匹配：

| 原语 | 生成侧合格 | 真实表达式实例 |
|---|---:|---|
| `amt_ratio` | 400/400 | `amt_ratio(AMOUNT, 5, 20)` |
| `expanding_percentile` | 400/400 | `expanding_percentile(CLOSE, 0.1, 20)` |
| `granger_f` | 400/400 | `granger_f(LOW, HIGH, 60, 5)` |
| `macd` | 400/400 | `macd(AMOUNT, 12, 26, 9)` |
| `ts_autocorr` | 400/400 | `ts_autocorr(LOW, 10, 60)` |
| `vol_ratio` | 400/400 | `vol_ratio(CLOSE, VOLUME, 5, 20)` |

**⇒ 用户因子挖掘一直在正确传参，未受该 bug 影响。**

P1-12 的真正价值是：这 6 个原语的**实参个数 / 类型 / 语义此前从未被任何自动化验证覆盖**，现已补上，且确认基线 vs 当前数值差 0、元组长度与签名槽位全部对得上。

### ⚠ 本轮又两次误判（第二次同类，见下）

**① 空集通过 —— 假阳性。** 验证产品路径的第一版探针调错函数名（`make_args` 实为 `_build_call_args`），6 个原语全部 `AttributeError`、一个都没生成到，但判定逻辑因「没收集到任何畸形」而打印 `✅` 并退出 0。**静默通过的空检查比没有检查更危险** —— 它提供虚假的安全感。已加硬断言：未覆盖即 `exit 1`。

**② 检测器本身不可靠。** 第二版用字符串按逗号切分判断参数形态，把合法的布尔子表达式 `ts_autocorr((log(CLOSE) and (CLOSE or AMOUNT)) <= 0, 5, 20)` 误判为「未展开的元组」，又报了一次 ❌。改为直接检查 AST 节点类型（`_build_call_args` 返回的本就是 `ast.Constant`/`ast.Name`，无需字符串往返）才正确。

> **并入第七条通用规则**：**验证工具本身必须先被验证**。任何"检查通过"的结论，必须先确认**检查确实执行过**（覆盖数 > 0、断言真实触发过），否则空集会让所有检查恒真。这与第 2 条（数值实现先做单元校验）同源。

---

## 6.10 P2-23：`natr` 触发面收窄 —— 合成数据专属，不影响实盘

### 问题

`natr` 是纯直通 `talib.NATR(high, low, close)`（`functions.py:2247-2250`）。严格复测发现它在退化输入下**读未初始化内存** —— 同进程、同一数组连调两次结果不同。文档原记录两个触发条件：`价格恒为 0`、`量级到 1e-300`。

**但这两个条件在真实行情里都不出现。** 原文档的风险提示因此高估了。

### 用真实行情量级复测

| 场景 | 结果 |
|---|---|
| 随机游走 **50 元 / 5 元 / 1.5 元 / 0.9 元（仙股）** | ✅ 确定性一致，无垃圾值 |
| **停牌股（high==low==close 持续 60 天，> period）@ 50/5/1.5 元** | ✅ 确定性一致，无垃圾值 |
| 长期横盘（σ=1e-4，波动率趋零但非恒定） | ✅ 确定性一致 |
| 数据段不足 period（n = 5/13/14/15） | ✅ 确定性一致（n≤14 全 NaN，符合 TA-Lib 语义） |
| **价格恒为 0** | ❌ 确定性失败（复现 P2-23） |
| **量级 1e-300** | ❌ 确定性失败（复现 P2-23） |

判定标准：**同进程对同一数组连调两次输出逐位相同**（未初始化内存必然不满足）；另对输入做 `copy()` 后再调一次作为二次确认；再以独立参照实现 `NATR = 100 × ATR(Wilder) / Close` 交叉验证。

### 关键：最现实的触发场景**也不成立**

原先担心的是**停牌股** —— 停牌期间 `high==low==close` ⇒ `TR≡0` ⇒ `ATR=0` ⇒ `NATR` 除零。实测**不触发**：TA-Lib 的 ATR 是 Wilder 递归平滑，停牌前的历史波动率会被平滑带入，ATR 不会归零。故 60 天连续停牌（远超 `period=14`）在 1.5 元价位也稳定。

### 结论

**P2-23 判定为合成/退化数据专属缺陷，不影响实盘因子。** 无需改动。若日后要彻底消除，仅需在包装层对「价格恒为 0」做前置过滤（成本极低），**不必现在做**。

> 附注：本次另发现本脚本的参照实现与 TA-Lib 在**预热区**有约 3.7% 的 max 相对差（Wilder ATR 种子处理差异）。这属于参照实现的细节，**不影响确定性判断**，未单独立项。若日后要用参照实现做数值校验，需先对齐预热区口径。

---

## 6.11 P2-14 修复：monitor 样本簿记的状态漏项（2026-09-30 审核轮）

### 修复内容

| 问题（P2-14 记录原文） | 修复 | 位置 |
|---|---|---|
| `reset()` 不清 `_samples`（keep_samples 引入时的状态漏项） | 补 `self._samples.clear()` | `signature.py` `reset:243` |
| `top_candidates` 返回内部 list（调用方原地修改会污染样本簿记） | 改 `list(self._samples.get(h, []))` 拷贝 | `signature.py` `top_candidates:222` |

危害场景（跨轮复用把上轮样本混进本轮）随修复消除。

### 定位口径变更

原记录行号 `signature.py:239-240` 在修复后已漂移（`reset` 现于 241-243、`top_candidates` 现于 208-222），P2 两处表格已改用**函数名定位** —— 本条同时是 P3「行号硬编码漂移」的自反示例：**执行记录里的位置信息应随修复同步更新，或一开始就用函数名**。

### 验证

`tmp/audit_recheck.py` 独立复核 **18 项全 PASS**，其中与本条直接相关：

- P2-14 reset：修复后 `residual=0`
- P2-14 拷贝：调用方原地修改 `top_candidates` 返回值后，再取不再出现污染

同脚本顺带独立复核了本轮 numba 化的核心声明（详见该脚本）：8 个 numba 化原语 vs 逐前缀 numpy 参考 **max|diff|=0**（含 T=2000 pairwise 递归区）、P1-11 溢出告警实测触发、P1-4 宏体除零（inf+原生警告）vs DSL 除零（NaN）分歧复现成立、P1-3 `_node_depth` 返回 BFS 序号（真深度 6 → 返回 20）复现成立。

### 背景

P2-14 的**记录**（本轮自审）与**修复**（审核轮）由不同轮次完成，本节补齐状态。修复由 AI 在独立复核轮执行；修复只覆盖记录的两点，审核未发现记录之外的同类问题。

---

## 6.12 复核轮：升级当日独立对拍（2026-09-30）

### 为什么再做一轮

§6.6/§6.9 的严格探针（13328 条）已验收过两轮优化，但它有一个**结构盲区**：比对口径是「有限值 max\|Δ\|=0 + NaN 位 + ±inf 位」，**NaN payload 与 ±0.0 的符号位天然不可见**（`0.0 − (−0.0) = 0` 被 max 吃掉，NaN 被掩码剔除）。复核轮换用**最严格的 `tobytes()` 位级口径**独立重验 —— 不复用既有探针的任何代码：基线 `e8ea147` 的 `functions.py` 直接 `git show` 导出、以独立模块名加载（`tmp/_baseline_functions_e8ea147.py`，2070 行与 §6.5 口径一致），当前侧取 `utils.ast.v2.functions` 同名内核函数直比。

### 方法

```
数据集    strict_probe 同款 26 组（walk/nan_holes/…/trend/linear/near_flat）
参数      param_pool 全值（persist 额外含 n=0/−1 的 P2-5 保留路径）+ 27 个 pairwise 边界长度作窗口参数
          expanding_percentile 刻意另加 (p=NaN, 20) / (p=+inf, 20) / (p=−inf, 20) 边界组
记录数    7448（8 原语 × 26 数据集 × 参数组）
比对      tobytes() 位级全等 —— 比 strict_probe 更严（NaN payload、±0.0 符号都要求一致）
告警      逐次 catch_warnings；「漏报」= 基线有警而当前静默（不比文案 —— P1-11 超集设计文案本就不同）
异常      ok/err 状态 + 类型 + 消息前 120 字符
```

### 结果：升级再次站得住

```
记录总数 7448
  位级完全一致                 7318
  A) IEEE == 相等但字节不同     58   ← 全部是 ±0.0 符号位 / NaN payload（见下），非缺陷
  B) 真实数值/形状差异           0   ✅
  异常差异（正常参数）           0   ✅（异常差异 72 条全部来自刻意注入的 p=NaN/±inf 边界组）
  告警：文案全同 912 / 超集多报 22 / 漏报 0 ✅（P1-11「漏报 0」声明独立证实）
回归套件 26/26 ✅；tmp/audit_recheck.py 18 项全 PASS ✅；FUNC_REGISTRY=90 ✅
```

### A 类 58 条的定性（口径注记，非缺陷）

| 记录 | 条数 | 差异内容 | 定性 |
|---|---:|---|---|
| `expanding_percentile` × `zero_heavy`/`signed_zero` | 54 | 有序插入表与 `np.sort` 对**相等值**（±0.0 互比相等）的相对顺序不同 → 选出的 0 符号位可不同 | `0.0 == −0.0` 为真，数值不可区分；仅 `copysign`、`x/±0.0 → ±inf` 类下游可感知 |
| `expanding_median` × `signed_zero` | 1 | 同上 | 同上 |
| `expanding_std` × `lead_nan`/`one_valid`/`two_valid` | 3 | 各含 1 个 cnt==1 的 bar：基线 `np.std(ddof=1)` 走 `0/0` 得硬件 **−nan**（0xFFF8…），当前 `cnt<2` 守卫留在 `np.full` 的 **+nan** 常量（0x7FF8…） | `np.isnan` 不可区分，纯 payload |

**结论**：「逐位一致」在文档口径（有限值 max\|Δ\|=0 + NaN 位一致）下成立，且经 strict_probe（13328 条）与本轮（7448 条）**两套独立实现**证实。最严格字节口径下的 58 条均为 IEEE `==` 不可区分项，无需任何代码动作。

### 新发现 1：P2-26 —— `expanding_percentile` 的 `p=NaN/±inf` 静默极值

| 项 | 内容 |
|---|---|
| 基线 | `_nearest_rank` 的 `int(np.ceil(p * cnt))`：`p=NaN` → **ValueError**（cannot convert float NaN to integer）；`p=±inf` → **OverflowError** |
| 当前 | numba 的 `int(NaN)` → `INT64_MIN`；`k = INT64_MIN − 1` **回绕**为 `INT64_MAX`；被截到 `m−1` → **静默返回窗口最大值**（实测 301 个有限值输出） |
| 同族 | 与 P2-13（`ts_quantile(p=NaN)` 静默退化为窗口最小值）完全同族：解析期不校验参数值，是 P1-2「参数缺第二道闸」的又一表现 |
| 可达性 | 仅病态输入：GP 参数池全有限、`param_ranges` 均匀采样不会产生非有限值；LLM/手写表达式传常量 NaN/inf 才会触达 |
| 处置 | **待拍板**：修 = wrapper 前置校验 `np.isfinite(p)` 后报错（符合 P1-2 的「不钳位」原则）；或不修仅记录 |

### 新发现 2：P3 —— `_rolling`/`_expanding` 成死代码

Phase 1a/1b 把 `expanding_*` 与 `hv` 全部改 numba 后，两个通用 helper（`functions.py:187/205`）**全库零调用方**（AST/文本双口径 grep：仅剩定义、头注释 `:170`「作为 fallback 保留」的旧说法、以及 `_as_1d_expanding`/`hv` 报错文案里的文字引用）。处置与 P3 其它项一并排期：删除，或标注保留理由。

### 复核轮产物（可复跑）

- `tmp/recheck_20260930_indep.py` —— 7448 条独立对拍
- `tmp/recheck_20260930_classify.py` —— 差异定性（A/B 分类 + 异常差异溯源到参数组）
- `tmp/_baseline_functions_e8ea147.py` —— `git show e8ea147:utils/ast/v2/functions.py` 导出件

---

## 6.13 宏求值方案C：exec 编译 → 复用 `dsl._eval_node` 内核（2026-09-30，已提交 `1163701`）

### 问题（与 P1-4 同源，实测实锤）

`registry._compile_macro` 旧方案把宏体 f-string 成 `def name(params): return <体>` 后
`exec` 进 `_MACRO_NAMESPACE`，宏体运算符（`/` `**` `and` `or`）走 **numpy 裸语义**，
而 DSL 求值层（`dsl._eval_node` 的 `BINOP_MAP`）是 `_safe_div`（P1-N2：分母≈0 或
NaN → NaN）/ Pow-clip / 逐元素 min-max —— **同一语义两个行为分叉**。

实测（`tmp/macro_dc_compare_20260930.py`）：`beta = ts_cov(x,y,d)/(ts_std(y,d)**2)`
在分母 `ts_std≈0` 的退化数据（y=常数列）上，宏求值输出 **754/1200 个 ±inf 伪装
有效值**参与下游排名，而手写等价 DSL 表达式为 **1200/1200 NaN** —— 属 AGENTS.md
红线的「静默算错」家族，即 §6.11 复现的 P1-4。

### 方案对比（A 现状 / D 编译+算子对齐 / C 复用 eval 内核，均经完整生产链路实测）

| 维度 | A 现状 exec | D NodeTransformer 对齐 | **C 复用 `_eval_node`（采纳）** |
|---|---|---|---|
| 退化数据 vs 手写等价表达式 | ❌ ±inf 伪装值 | ✅ 位级一致 | ✅ 位级一致 |
| dsl 未来新算子语义 | ❌ 不继承 | ⚠️ 手动同步（需测试锁死；**transformer 不认识的新节点会静默走裸语义**） | ✅ **结构性自动继承** |
| exec 依赖 | 有 | 有 | **无** |
| 单宏开销（µs/次，T=1200） | 52.95（语义错） | 65.38 | 71.03（**仅 +9%**，numba 原语占大头，宏稀用无感） |
| 宏调宏两层（同体公平对比） | — | 21.61 | 29.29（1.36x） |

> 决策前曾预判「C 慢一个量级」，**实测推翻**（1.09x）—— 宏体大头是 numba 原语，
> ~10 节点的解释开销只占 ~8%。D 数值等价、快 9%，保留为未来备选（本节对拍测试
> 即切换安全网）。

### 改动（`registry.py`）

- `_compile_macro` 重写：注册期 parse 宏体 + 形参改名（**`_mp_` 前缀**，纵深防御——
  绑定字典与外部数据变量/SAFE_CONSTANTS 完全隔离，不经 `_eval_node` 的大小写
  容错路径）+ 求值期闭包复用 `dsl._eval_node`
- **`_MACRO_NAMESPACE`/`_get_macro_namespace` 硬删除**：宏体经 `_eval_node` 直查
  `FUNC_REGISTRY`（注册表即唯一真相），P2-N6 增量同步、线程安全阶段约定、
  `np` 死注入（与宏体校验禁止 `ast.Attribute` 自相矛盾，本就不可达）三件套整类消灭
- `_validate_macro_body` 新增**宏体调用 arity 注册期拦截**（`_callee_arity`/
  `_check_macro_call_arity`）：缺参/多参从运行期 TypeError 前移到注册期
  `DSLSecurityError`；宏 callee 参数个数由 `_infer_params` 推导，原语读签名，
  变参跳过

### 验证

- `regression_test.py` **28/28**（新增 `test_macro_semantic_parity` —— 宏 vs 手写
  等价表达式 `tobytes` 位级一致（正常 + 退化）+ 退化全 NaN 断言；
  `test_macro_body_arity_checked` —— 3 种缺参/多参拦截；`test_p2_n6` 重写为
  行为断言：热注册可见 / 注销后显式报错，不再引用已删除命名空间）
- signals/v5 smoke [1]–[7] 全绿；GP51/MCTS2/factor.v6/signal.v5 导入冒烟 OK
- `is_macro`/`macro_to_str`/`list_macros` API 不变；`__init__` 契约面无改动；
  GP/MCTS/求值器零适配（宏仍是 Callable 积木）

### 产物（可复跑）

- `tmp/macro_dc_compare_20260930.py` —— A/D/C 三方案对拍 + 性能基准（T1–T5）

---

## 6.14 P1-13 + P2-30：宏调用契约与类型层 arity（2026-10-02，已实施）

### 问题

§6.13 把宏从 exec 迁到 `_eval_node`，锁住了**求值语义**；但**参数契约层**无人负责 ——
`macro_func(*vals)` 是无签名闭包，实参绑定完全缺失。叠加 `TypeConstraint._n_window`
只数 `param_pool` 漏算 `param_ranges`，四处失败形态（详见 P1-13 / P2-30 条目）。

其中「多余实参静默截断」是本轮**唯一新增的静默算错**：宏 `f(a,b,d,5)` 不报错且
**输出与正确调用逐位一致**，表达式照常进回测与搜索。

### 改动（三处，各自可独立 revert）

| 处 | 文件 | 内容 |
|:--|:--|:--|
| 批次 1a | `registry.py::_compile_macro` | 装 `inspect.Signature`（`__signature__` 一并暴露），闭包改 `macro_func(*vals, **kwargs)` + 快路径守卫：精确 arity 位置调用不进 `bind`，违规路径交回 Python 绑定 |
| 批次 1b | `registry.py::_validate_macro_body` | 新增校验 6「声明即契约」：`ast.walk` 收集 Load 态 `Name`，与 `param_set` 求差集，非空则 `DSLSecurityError` 并列出未使用形参 |
| 批次 2 | `constraints.py::TypeConstraint._n_window` | `n = pool 计数 + len(param_ranges)`，仍用 `getattr` 鸭子取，**不 import registry**（外部功能层不得反向依赖 ast.v2 内部件） |

### 验证

- **`regression_test.py` 28/28 → 32/32**（新增 4 条，见下表）
- **四项缺陷逐条消除**（`tmp/verify_p1_13_20261002.py`）：

  | 项 | 改后 | 与原语是否同构 |
  |:--|:--|:--|
  | 多余实参 | `TypeError: too many positional arguments` | ✅ 原语 `TypeError: takes 3 positional arguments but 4 were given` |
  | 死参数 | 注册期 `DSLSecurityError: 宏体声明了未被引用的形参: ['d']` | —（原语侧不做，见下） |
  | 缺参 | `TypeError: missing a required argument: 'd'`，**不含 `_mp_`** | ✅ 信息量与原语相同 |
  | 关键字 | 成功且与位置调用 `tobytes` 一致 | ✅ |
  | 签名内省 | `(x, y, d)` | ✅ 与 `ts_cov` 形参名逐一对应 |

- **数值不变性**（`tmp/diagnose_panel_nan_20261002.py`）：`beta` vs 手写展开
  `ts_cov/(ts_std**2)` —— 1D `max|diff| = 0.0`、2D 面板 `max|diff| = 0.0`
  且 **NaN 位置逐格一致**。合法调用未进 `bind` 分支，代码路径与改前逐字相同。
- **GP 侧零影响**（`tmp/probe_gp_macro_filter_20261002.py`）：生成 4000 次 +
  变异 3000 次**越界数仍为 0**，窗口取值集合仍恰为 `[5,10,20,60]`，
  范围参 `[0.252, 3.998]` 与改前基线一致；变量闭集剔除文案逐字不变；
  3000 次采样越界变量 0；点名式冲突仍抛 `ScopeError`。
- **性能无回退**（`tmp/bench_guard_20261002.py`，9 轮交替 T=3000）：
  全流程中位 39.37 → 41.08 µs，但**逐轮配对差中位仅 +0.30 µs**（9 轮中 6 轮为正，
  半正态 ⇒ 噪声主导）；隔离测量守卫判定 **0.113 µs**，反而**低于**它替代的
  `dict(zip(keys, vals))` 0.291 µs ⇒ 绑定部分净开销为**负**。
  守卫把 `bind` 挡在热路径外的设计目标达成。

### 新增回归用例

| 用例 | 锁什么 |
|:--|:--|
| `test_macro_call_contract_parity` | **成对**断言（宏, 同形态原语）4 种调用形态；缺参一条同时断言消息含形参名 + 不含 `_mp_` |
| `test_macro_declared_params_all_used` | 死参数注册期拦截 + 反例（形参用全则放行） |
| `test_macro_signature_introspection` | `inspect.signature(spec.func)` 宏返回具名形参，与原语逐一对应 |
| `test_type_constraint_arity_with_ranges` | TYPED 层 `ts_quantile(CLOSE,20,0.5)` 通过 / `ts_quantile(CLOSE,20)` 拒绝 + `param_pool` 路径无回归 |

> 成对断言而非单边快照的理由：用户红线是「宏对外就是一个原语」。单边断言锁不住
> **两者之间的差异**这个维度 —— 改前若只断言「宏多传参数会报错」，改后若有人
> 把原语改坏同样能过。首版用例曾误把 `beta` 与裸 `ts_cov` 对拍（两个不同表达式），
> 已被位级断言当场抓住并修正为「宏体 = 被测原语本体」。

### 文档同步

- `utils/ast/AI.md`：宏准入纪律插入新第 3 条「声明即契约」（原 3–8 顺延为 4–9）；
  第 7 条拼写纪律的大小写限制改写为「已被纪律 3 夹逼」；新增「宏的调用契约」
  小节（4 种调用形态示例 + 原语侧不对称说明）
- `utils/ast/v2/审核报告.md`：追加「宏调用契约轮」留痕

### 遗留（明确不做，已记入文档）

1. **原语侧死参数检查不做** —— 判定 Python 函数体形参是否被使用需字节码分析，
   成本远超收益。`AI.md` 已记为已知不对称。
   > **⚠️ 【第三轮复评更正】此决策的前提被实测推翻，已提为 P1-16**：代理审计发现
   > `vol_ratio` 的 `close` 形参在函数体中**出现 0 次**，而注册却强制
   > `data_vars=['CLOSE','VOLUME']`。实测 4 个结构不同的 CLOSE 实参输出**逐位相同**。
   > **我当时的论证混淆了两类情况**：
   > ① 「形参用了但影响可忽略」—— 需要字节码分析才能判，**这部分结论仍成立**；
   > ② 「形参在源码里根本没被引用」—— **读源码即可判定，无需字节码分析**，
   >    而 `vol_ratio` 属此类，且它不是理论问题而是**每次 GP 生成都在真实浪费预算**。
   > **修正后的立场**：不做通用的原语死参数检测；但**源码级零引用**（一个连
   > 形参名都不出现在函数体里的情况）应当作为注册期断言加进去 ——
   > 这是元数据一致性检查，与 1b 同性质。
2. **`mcts/v2/actions.py` 对 `param_ranges` 完全不感知** —— `_get_func_arity` /
   `_get_param_candidates` 只读 `param_pool`（arity 互换判错），且 `change_param`
   对浮点常量走通用高斯噪声而**不经 `ParamRange`**。语义不同，合并会引入新偏差，
   须单独立项（已提为 **P1-15**）。
   **⚠️ 此处原写「4 个连续参数原语在 MCTS 下恒取默认值，搜索侧从未探索其值域」，
   第三轮复核实测**不成立**并已更正** —— 探索确实发生（高斯噪声改写），只是
   无约束。实测越域率 0~0.05%，严重度低于原表述的暗示。**故 P2-30 不是纯验证侧
   潜伏项，但也不是原写的那条问题。**

### 产物（可复跑）

`tmp/verify_p1_13_20261002.py` · `tmp/verify_panel_perf_20261002.py` ·
`tmp/diagnose_panel_nan_20261002.py` · `tmp/bench_guard_20261002.py` ·
`tmp/probe_gp_macro_filter_20261002.py`

---

## 6.15 第三轮全面复评（2026-10-02）

> 方法：3 个只读审计代理（原语池 / 契约面与文档漂移 / 搜索侧消费链）+ 8 个自建探针。
> **凡代理报告的高危结论，本轮全部独立复现后才入册**——见下方「复核」列。

### 结论一句话

**架构层依然健康，搜索侧纪律大面积失守。** 前四轮的关注点全在 `utils/ast/v2` 内部
（数值、算子、宏语义、参数契约），而**引擎侧「双道闸」的实际落地情况从未被端到端验证过**。
本轮把视角切到消费侧，缺口集中爆发。

| 维度 | 结论 | 证据 |
|---|---|---|
| 分层架构 | ✅ 无更优替代，维持 | 门面→编排→语法→注册→numba |
| **前视偏差** | ✅ **0 违例** | 83 个原语因果性扫描（全长 vs 截断到前 k 点）；grep 无 `bfill`/`center=True`/`shift(-`。**§6.1/§6.4 的 numba 化与闭式改写未引入未来信息** |
| 参数声明 vs 签名 | ✅ 90 个**零错位** | 逐个比对 `data_args`+pool+ranges 与 `inspect.signature` |
| 契约面 | 🔶 28 名齐全，但 **2 死条目** | `__all__` 与实际导出零差异；`register`/`DSLSyntaxError` 零主线消费（P2-34） |
| 版本边界 | ✅ `.py` 目录外深路径违规 **0**；`skills/` 零违规 | 全库扫描 164 条深路径全在 `tmp/` 与包内测试 |
| 原语池健康 | ✅ **90/90 可求值**，但有 **16 项已证缺陷** | 全池体检；3 项高危见 P1-16/P1-17/P2-37 |
| 回归套件 | 🔶 32/32 通过，但**原语覆盖仅 15/90 (16.7%)** | `math`/`trend`/`diagnostic` 三类 **100% 未覆盖**（P2-33） |
| **双道闸** | ❌ **MCTS 侧完全没有第二道闸** | P1-14，实测越界节点 **57.6%** |
| 频繁子树监控 | ❌ **从未工作过** | P2-31，`freq_table` 恒空 |
| 诊断隔离 | ❌ 宏是第四条旁路 | P2-32，`granger_f` 逐位实锤 |
| 异常可观测性 | ❌ 静默 -999，实测 18.5% 生成表达式抛错 | P2-35 |

### 九项新发现

| 编号 | 发现 | 严重度 | 独立复核 |
|---|---|:--:|:--:|
| **P1-14** | MCTS 零验证闸：`cm` 默认 `None` 且从不自动构建；`add_condition` 硬编码 `ts_mean`/`ts_std`/`ts_roc` | 高 | ✅ 源码读到 `:277/285/296` 三处硬编码 |
| **P1-15** | MCTS `param_ranges` 纯装饰：`change_param` 走通用高斯噪声 | 中 | ✅ 精确隔离实测 3 原语 × 2000 次 |
| **P2-31** | 频繁子树监控**两个独立缺陷叠加** → 功能从未生效 | 中高 | ✅ 拆成 (a) 键空间不匹配 /(b) `_node_depth` 错，分别实测 |
| **P2-32** | 宏可夹带 `granger_f` 绕过诊断隔离 | 中高 | ✅ 四步实锤：注册放行→范围放行→验证放行→**输出与裸调逐位一致** |
| **P2-33** | 全池对拍护栏在 `.gitignore` 内，`git ls-files tmp/` 返回 **0** | 中高 | ✅ `git ls-files` 实测 |
| **P2-34** | 契约面 2 死条目；守卫测试不查消费方 | 低 | ✅ 代理报告，已核 |
| **P2-35** | 异常静默 -999，18.5% 生成表达式抛 numba `TypingError` | 中 | ✅ `ts_cov(2.0, VOLUME, 5)` 现场复现 |
| **P2-36** | GP `_unbiased_cfg` 丢 `var_weights`，探索通道重开 6 变量池 | 中 | 代理报告，未单独复现 |
| **P1-16** | `vol_ratio` 的 `close` 形参**源码零引用**却强制 `data_vars` | 高 | ✅ 4 个不同结构实参输出**逐位相同** |
| **P1-17** | 原语参数值域零运行时强制：`cs_winsorize(-3)` 返回未定义常数、`ema(-3)` 发散到 1e62 | 高 | ✅ 逐项实测（含手算对照） |
| **P2-37** | `ts_std/stddev`、`ts_var/var` 同名不同 ddof | 中 | ✅ 比值**精确**等于 `sqrt(20/19)` 与 `20/19` |
| **P2-38** | 原语池另 8 项（负窗口静默 NaN、三处性能塌陷等） | 待定 | ⏳ 代理报告，附脚本待复核 |

### 全池体检（第三轮新增）

| 项 | 结果 |
|---|---|
| 可求值性 | ✅ **90/90** 全部返回有限值或合法 NaN，无抛异常 |
| 参数声明 vs 签名 | ✅ 90 个逐个比对，**0 处漏声明/多声明** |
| **前视偏差** | ✅ 83 个可 1D 求值原语做因果性扫描（全长 vs 截断到前 k 点比较共同前缀）**0 违例**；全库 grep `bfill`/`center=True`/`shift(-`/`np.flip` 无命中 |
| 回归套件覆盖 | 🔶 32/32 通过，但原语覆盖仅 **15/90 = 16.7%**；`math`/`trend`/`diagnostic` 三类 **100% 未覆盖**（P2-33） |

> **前视偏差 0 违例是本轮最有分量的正面结论** —— 量化回测里它是致命问题，
> 而 90 个原语全部通过因果性检验，说明前四轮的 numba 化与闭式改写
> （§6.1/§6.4）**没有引入未来信息泄漏**。
| **P2-19 关联** | `cs_quantile.q` 未声明 | 已知 | 沿用 |

### 三处**我自己写错并已更正**的记录

本轮最有价值的产出不是新发现，而是**推翻自己的四处结论**：

1. **P2-30 注记「恒取默认值」不成立**（机制误判）。我读 `_get_param_candidates` 回落
   `param_windows` 就推断"恒取默认值、从未探索"，但 `change_param` 实际对浮点走
   **高斯噪声**——探索确实发生，只是**无约束**。精确隔离实测越域 0~0.05%
   （而非代理报的 50%，我复核时也一度被自己的分桶 bug 带偏到 50%）。
   **机制不同 ⇒ 修法不同** ⇒ 已提为独立条目 P1-15。
2. **P2-18 从"范围不闭合"升级为"物理硬边界可绕过"**。此前记为 P2 一致性问题，
   实测它让 `granger_f` 进了搜索池，而诊断隔离在设计上被 AGENTS.md 列为物理硬边界。
3. **`_node_depth` 的错误方向被我先判反一次**。第一版结论写"更复杂的树全部 >4 ⇒
   表全空"，实测显示浅树 `_node_depth` 恰好等于真深度、P1-3 原证据里
   `ts_std(OPEN,5)` 是 4（真值 2）—— 真正的机制是**键空间不匹配**（查询用整树、
   注册只收深度 2~4 的子树），与深度计算错误是**两个独立缺陷**。
4. **「原语侧死参数检查不做」的决策前提被推翻**。我当时的论证是"需字节码分析、
   成本不抵收益"——但 `vol_ratio` 的 `close` 形参**在源码里出现 0 次**，
   这读源码即可判定，**根本不需要字节码分析**，而且它每次 GP 生成都在真实浪费预算。
   已提为 P1-16 并在 §6.14 就地更正立场：**不做通用检测，但「源码零引用」应作为
   注册期断言**（与宏侧 1b 同性质）。

### 探针过程中的自身失误（留痕，防复犯）

| # | 失误 | 澄清方式 |
|:--|:--|:--|
| 1 | 拿 `beta` 比裸 `ts_cov` | 位级断言当场抓住 |
| 2 | 2D 面板方向传反（资产×时间） | 逐层拆解发现 `ts_std` 也全 NaN |
| 3 | 性能对照拿"违规调用"当基线 | 改与改前写法同口径交替测量 |
| 4 | 探针误报 `amt_ratio` 失败 | 查 `VALID_VAR_PREFIXES` 确认 `AMOUNT` 存在，是探针没提供该列 |
| 5 | 复核 MCTS 参数越域时分桶逻辑写错，一度报 50% | 改为「每表达式仅 1 个浮点常量」隔离后得 0~0.05% |
| 6 | 新增死参数校验**拦住了自己的探针**（`granger_f` 二元组池推出 4 形参，探针只写 3 个） | 修正探针 —— **这是 1b 校验真实生效的证明** |
| 7 | 复核 `cs_winsorize` 时用了**退化的截面数据**（3 个资产完全相同），导致合法 `std=2` 也返回常数，险些误判发现不成立 | 改用 6 个互不相同的资产 + 打印手算对照，缺陷才暴露 |

### 建议的处置顺序

1. **Phase 0c（提前）**：P2-33 对拍护栏入库 —— P1-8 的论证「没有可跑的套件，后面的修复
   都没有护栏」在此同样成立，且 P2-35（静默 -999）不修则**后续所有搜索侧改进都无法
   验证效果**。
2. **Phase 2b 优先做 P1-14**：契约7 明文要求双道闸，MCTS 缺第二条且实测 57.6% 越界。
3. **Phase 2b 其次做 P2-31**：`AI.md` 向 LLM 承诺的能力从未生效，且 (a)(b) 必须同修，
   修完需补「`freq_table` 非空」断言。
4. P2-32 视是否引入第三方宏决定：现状唯一内置宏 `beta` 不涉及 diagnostic，
   **无实际泄露**，但守卫缺口是实的。

### 产物（可复跑）

`tmp/reeval_p2_18_20261002.py` · `tmp/reeval_macro_diagnostic_smuggle_20261002.py` ·
`tmp/reeval_mcts_avoidance_20261002.py` · `tmp/reeval_node_depth_root_20261002.py` ·
`tmp/reeval_monitor_two_defects_20261002.py` · `tmp/reeval_coverage_20261002.py` ·
`tmp/reeval_pool_health_20261002.py` · `tmp/reeval_mcts_gp_verify_20261002.py` ·
`tmp/reeval_mcts_paramrange3_20261002.py` · `tmp/reeval_primitives_verify_20261002.py` ·
`tmp/reeval_winsorize_20261002.py` · `tmp/reeval_amt_ratio_20261002.py`

代理侧脚本（原语池审计）：`tmp/audit_arity.py` · `tmp/audit_behavior.py` ·
`tmp/audit_behavior2.py` · `tmp/audit_behavior3.py` · `tmp/audit_numba.py` ·
`tmp/audit_deadparam.py` · `tmp/audit_argdrop.py` · `tmp/audit_argbind.py` ·
`tmp/audit_hv.py` · `tmp/audit_final.py`

> ⚠️ **这些脚本本身也在被 gitignore 的 `tmp/` 里** —— 这正是 P2-33 的自指讽刺。

---

## 本轮收尾状态（2026-09-30）

> 本节是**速查索引**，汇总本轮结论与悬留项。详细论证见 §6.5–§6.11。

### 已完成并经复测确认

| 项 | 结论 | 证据 |
|---|---|---|
| 两轮 numba 优化（8 个原语） | ✅ **保留** | 端到端 2.54x/2.05x（§6.8）；13328 条记录数值逐位一致（§6.9）；**审核轮独立对拍再证**：8 原语 vs 逐前缀 numpy 参考 max\|diff\|=0（§6.11） |
| 池期望成本口径 | ✅ 已修正 | 229.17 → 109.78 ms（§6.5） |
| `ts_ar_resid` 法方程 numba 化 | ❌ **否决** | 24/24 组高精度基准下现实现更准；退化输入静默全 NaN；趋势数据算错（§6.5.1） |
| P1-11 丢失的浮点告警 | ✅ 已补回 | 漏报 0、数值 0 差异、开销 0.1–0.3%（§6.7）；审核轮实测 1e300 溢出告警触发（§6.11） |
| P1-12 探针元组传参 | ✅ 已修 | 6 个原语真实路径覆盖，异常差异 84→0；**产品路径本无此 bug**（§6.9） |
| P2-25 `ts_ar_resid` 描述 | ✅ 已改 | 由「AR(1)」更正为「AR(p)，默认 5」 |
| P2-23 `natr` 未初始化内存 | ✅ **已收窄** | 真实行情量级（含停牌 60 天、仙股、低波动）全部确定性正常；仅合成退化数据触发。**判定不影响实盘，无需改动**（§6.10） |
| P2-14 monitor 样本簿记状态漏项 | ✅ 已修（2026-09-30 审核轮） | `reset` 补 `_samples.clear()`、`top_candidates` 返回拷贝；独立复核 18 项全 PASS（§6.11） |
| P1-4 / P1-3 独立复现 | ⚠️ **P1-4 已完整完成**（§6.13 方案C + §6.14 参数契约）；P1-3 复现成立（未修） | P1-4：求值语义随 `_compile_macro` 改复用 `_eval_node` 根治（§6.13）；**参数契约层 4 项宏/原语差异随 §6.14 根治**（装 `inspect.Signature` + 死参数注册期拦截），`test_macro_call_contract_parity` 等 4 条新用例成对锁定，回归 32/32。P1-3 `_node_depth` 返回 BFS 序号——审核轮 `tmp/audit_recheck.py` 实测复现，修复待排期 |
| **宏调用契约（§6.14）** | ✅ **已落地**（2026-10-02） | P1-13 四项：多余实参/缺参/关键字/签名内省全部与原语同构（`_mp_` 不再泄露）；死参数注册期拦截。P2-30：`TypeConstraint` arity 含 `param_ranges`（双向错已修）。GP 侧 4000 生成 + 3000 变异越界仍为 0；数值 1D/2D `max\|diff\|=0`；性能无回退（绑定部分净开销为负）。回归 **32/32** |
| **验收复核轮（2026-10-02）** | ⚠️ **18/19 属实，1 条过期已处置** | P1-5 **obsolete**（载体 `_MACRO_NAMESPACE` 随方案 C 删除，重测四项全过）；P1-4 定性收窄；P2-28 定性升级为语义变更；新增 P1-13（4 项宏参数差异，含 1 项静默算错）/ P2-30（`TypeConstraint` 漏算 `param_ranges`），均并入 Phase 1e |
| **第三轮全面复评（2026-10-02）** | ⚠️ **架构仍健康，搜索侧纪律大面积缺口** | 3 个只读审计代理 + 8 个自建探针。**新发现 9 项**：P1-14（MCTS 零验证闸 + `add_condition` 硬编码，57.6% 节点越界）、P1-15（MCTS `param_ranges` 纯装饰，**并更正此前「恒取默认值」的错误表述**）、P2-31（频繁子树监控**从未工作过**）、P2-32（宏可夹带 `granger_f` 绕过诊断隔离）、P2-33（全池对拍护栏在 gitignore 内，0 跟踪；套件覆盖仅 16.7%）、P2-34（契约面 2 死条目）、P2-35（异常静默 -999，实测 18.5% 生成表达式抛错）、P2-36（GP `_unbiased_cfg` 丢 `var_weights`）。**全池体检 90/90 可求值**，`skills/` 零深路径违规 |
| **复核轮独立对拍（§6.12）** | ✅ 升级再次站得住 | 7448 条 `tobytes` 位级口径：真实数值差 0 / 正常参数异常差 0 / **告警漏报 0**；58 条位级差全部定性 ±0.0 符号位 / NaN payload（IEEE `==` 不可区分） |
| **宏求值方案C（§6.13）** | ✅ 已落地（`1163701`） | 宏体复用 `_eval_node`，与手写等价表达式位级一致（正常+退化+两层宏）；`_MACRO_NAMESPACE` 三件套删除；arity 注册期拦截；回归 28/28；单宏开销 +9% |

### 悬而未决

| 项 | 性质 | 阻塞点 |
|---|---|---|
| P2-24 `ts_ar_resid` QR 路线 | 🟡 只影响尾部性能 | 验收须含 24 组 `Decimal` 高精度基准 + 边界用例，**不得只看速度** |
| P2-26 `expanding_percentile` p=NaN/±inf 静默极值 | 🟡 病态输入专属 | 与 P2-13/P1-2 同族；修 = wrapper 前置校验 p 有限性，或仅记录（§6.12） |
| **P2-28 signals 1D 路径 inf 政策** | 🔴 **语义变更，非重构** | 改走 `eval_panel` 会让产出 inf 的历史信号由「假做多」变为「无信号」→ **改变回测结果**。须先 grep 信号表达式的 inf 暴露路径 + 记版本切点；保守替代 = 仅补 docstring 标注（零行为变更） |
| **P1-13 宏参数契约** | ✅ **已修**（2026-10-02 §6.14） | 装 `inspect.Signature`（快路径守卫）+ 死参数注册期拦截；4 项差异全部与原语同构；数值 1D/2D 逐位一致；GP 侧越界 0；回归 32/32 |
| P1-1 滚动原语 NaN 政策 | 🟠 业务决策 | 会改变「停牌股能否进组合」 |
| P1-8 回归套件无法被 pytest 收集 | 🟠 工程 | Phase 0 |
| P2-20 `surgery.py` 私有件转公开 | 🟡 需授权 | 6 处调用点在冻结层 `gp/v5`；`gp/v6` 侧零调用者，零风险 |

> **原先记为「唯一仍产出不确定数值的缺陷」的 P2-23 已于 §6.10 收窄** —— 触发条件全为合成数据，实盘场景（尤其最担心的停牌股）均确定性正常。**当前无已知的、影响实盘数值的 ast.v2 缺陷。**

### 本轮推翻的历史论断（留档以免重犯）

| 旧论断 | 实测 |
|---|---|
| `expanding_mean/std/hv`「因闭式累加无法逐位一致」 | **假** —— 只需复刻 numpy 的 pairwise 求和顺序 |
| 「`ts_ar_resid` 占期望成本 47%」 | 优化前 **39.86%** / 优化后 **82.28%**，两个状态都不是 47% |
| 「集中度上升因为慢的原语没动」 | 机理误读 —— 是**别人被优化掉后遮蔽效应消失** |
| 「6180 ms 是 `ts_ar_resid` 面板成本」 | 那是 `order=5` 单值口径；按 `param_pool` 逐值均值应为 **8243 ms** |
| 「两轮优化带来 3.5x」 | 端到端真实值 **2.54x（均值）/ 2.05x（中位）** |

---

## 附录 B：证据与复现命令

以下均在本机 py3.14.7 实测。

```powershell
# 统一前置
cd D:\01-Doc\Quant\ft2
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1
$env:NUMBA_CACHE_DIR="$env:TEMP\nbcache"; $env:NUMBA_CACHE_LOCATOR_CLASSES='numba.core.caching.UserProvidedCacheLocator'

# 1) 回归套件
python utils/ast/v2/regression_test.py                       # 26/26

# 2) cs_rank vs scipy 差分（300 组随机面板，含并列/NaN/全 NaN 行/inf）→ maxdiff 0.000e+00
# 3) 核心窗口原语 vs pandas.rolling(min_periods=d) → ts_mean/std/sum/min/max/median 逐位一致
# 4) TA 类特征遇缺失：T=120，x[60]=NaN，统计 idx61..119 的有限值个数（共 59）
#    「仅 CLOSE 缺」场景下：
#      永久 NaN (0/59)  : rsi bb_width stddev var macd trima kama wma dema ema wilder_smooth
#      可恢复  (59/59)  : atr natr adx  hv  atr_sma
#    ⚠ 旧版文档写「atr/natr 也在永久 NaN 之列」是错的，已修正；见 P0-1 修订说明
# 5) 停牌股组合资格：2 列面板，B 列最后 3 日 NaN；
#    cs_rank(ts_mean(CLOSE,5)) → B=0.5000（可选中）；cs_rank(ts_rank(CLOSE,5)) → B=NaN（跳过）
# 6) 宏体语义：register('m_and','x and y',...) → ValueError；内联 CLOSE and OPEN → [1.,-1.,-3.]
# 7) register 非原子：失败的 register 之后，先前正常的宏调用变 TypeError
# 8) 参数越界：cs_winsorize(CLOSE,-3.0) → 整行变最大值（声明域 [2,5]，静默接受）
# 9) 权重 0：resolve_scope(flat({'ts_mean':0.0,'ts_sum':1.0})).to_syntax_constraint()
#    .check('ts_mean(CLOSE,5)') → (True, '')
# 10) MCTS 诊断隔离：EngineConfig(allowed_functions={'granger_f'}, allowed_variables={'CLOSE'}) → 接受
# 11) _node_depth：'ts_mean(CLOSE,20) + ts_std(OPEN,5) * ts_max(HIGH,3)' → 错判 2/5
# 12) GIL：eval_panel 4 线程 0.86x；nogil 1D + Python 逐列 1.48x；nogil 2D 2.11x
# 13) JIT：PYTHON_JIT=0 TOTAL 0.7133s vs =1 TOTAL 0.7121s（零收益）
# 14) 导入成本：utils.ast.v2 0.804s / core 0.545s / utils.ast.constraints 0.037s
# 15) 编码：411 个文本文件全部合法 UTF-8；所有 open() 显式 encoding=
# 16) numba 缓存冷热对比：全新 NUMBA_CACHE_DIR 下"import + 首次调用 7 个表达式" = 3.377s，
#     同目录第二次 = 0.743s → 每进程可省 ~2.6s
# 17) numba 装饰器计数：@njit 83 / cache=True 30 / 裸 @njit 53 / nogil 0 / parallel 0 / prange 0
# 18) 慢原语全池扫描（P0-2 / §4.0）：对 GP v51 默认池 89 个原语逐个计时，1D 按 N=200 折算面板成本，
#     再按 TreeGenConfig._flat_pool 采样概率联表 → 期望成本 205.3 ms，前 5 名占 85.7%
#     前 5：ts_ar_resid 6180ms / hv 4132ms / expanding_median 2499ms / expanding_std 1957ms /
#           expanding_percentile 1346ms   （全部纯 Python）
# 19) eval_colwise 剖析（cProfile，37 节点表达式，T=1200 N=200）：
#     单次 139 ms，其中 ts_rank 独占 3.688/4.469 = 82.5%（567 us/列，O(n*d*log d) 逐窗排序）
# 20) 7 个 data_args>=3 的原语（adx/atr/atr_sma/cci/natr/vol_ratio/ts_autocorr）需 high/low/close，
#     仅提供 x/y 时调用失败 —— 这本身印证 P1-2（注册表无可靠 arity 声明）
# 21) P0-1 复测：T=120, x[60]=NaN, 统计 idx61..119 有限值（共 59），分「仅CLOSE缺 / OHLC全缺」
#     仅CLOSE缺 → 永久NaN: rsi bb_width stddev var macd trima kama wma dema ema wilder_smooth (0/59)
#                   可恢复  : atr natr adx (59/59)  ← 初版误把这三个算进「永久NaN」，已修正
#     裸 talib 对照 → RSI/STDDEV/VAR/BBANDS/MACD/TRIMA/KAMA/WMA/DEMA = 0/59；
#                      ATR/NATR/ADX = 59/59  ⇒ 包装层与裸 talib 一致，责任方在 TA-Lib
# 22) ffill 方案已否决：停牌价是未知而非持平，ffill 会把因子变成「假设价格不变」的函数（造数据）
# 23) 复核轮独立对拍（§6.12）：git show e8ea147:utils/ast/v2/functions.py > tmp/_baseline_functions_e8ea147.py
#     python tmp/recheck_20260930_indep.py     → 7448 条：真实数值差 0 / 异常差(正常参数) 0 / 告警漏报 0
#     python tmp/recheck_20260930_classify.py  → 58 条位级差定性(±0.0/NaN payload)；72 条异常差全部来自 p=NaN/±inf
```

## 附录 C：已验证正确 / 未验证

**已验证正确（无需动作，作为回归基线）**

- **GP v51 主线无任何线程池/进程池**：`nogil`/`prange` 全库 0 命中；`ThreadPoolExecutor` 仅出现在冻结层 `utils/gp/v5/engine.py:325`、`utils/gp/v6/engine.py:299`（且被 GIL 卡死，见 §3.4）→ 主线评估为**纯串行**
- **`cs_*` 族不是瓶颈**（factor v6 主力）：面板成本 ≈ 0.0 ms（numba 2D），与 `ts_*` 主流族的 8–12 ms 同级
- **`ts_rank` 单次 567 µs/列**，在 37 节点表达式剖析中独占 82.5% 时间；根因是 `_ts_rank_core`（`functions.py:385-414`，**已是 `@njit(cache=True)`**）算法为每 bar 重收集窗口 + `np.sort` + `searchsorted` → O(n·d·log d)，且每次 `np.sort` 都新分配
- `AI.md`「关键语义」6 条**全部成立**（`cs_rank` 值域 (0,1] 且全 NaN 行→NaN、`ts_rank` 当前 NaN→NaN、`ts_roc` 分母≈0→NaN、`ts_corr/skew/kurt` std≈0→NaN、`ts_resid/slope/rsq` window<3 或当前 NaN→NaN、`eval_panel` inf→NaN 且保留 NaN）
- 文档数字全部对得上：`FUNC_REGISTRY=90`、`VALID_VAR_PREFIXES=63`、`__all__=28`、分类 9（8+diagnostic）
- 注册表双向一致：90 条**恰好**各归一类，无重复、无幽灵、无漏登；`DESCRIPTIONS=90` 双向无缺无余
- 数值内核：`cs_rank` vs `scipy.rankdata(method='min')/k` 300 组 **maxdiff=0**；子代理另对齐 20+ 内核（含 `ts_decay_linear` 绝对时间权重、`ts_slope` 绝对时间轴这两个历史 P2 的真修复）
- 契约 7 主干：变量闭集自动剔除 + `dropped` 可见、显式聚焦冲突**必报错**、诊断类**声明式**路径三条封死、跨进程确定性（4 组 `PYTHONHASHSEED` 下 repr md5 一致）
- 三轮 `审核报告.md` 的全部修复项**逐条实测为真、未发现任何回归**（含 P1-N1 位置参数与关键字透传 `maxdiff=0.000e+00`，旧行为 diff=559.31）
- 搜索链路收口：GP v51 / MCTS v2 经注入式 `evaluator(tree)`，消费方全部走 `FactorExpression` → `eval_panel`，无手写求值残留
- 契约面精确：`__all__` 28 名 = 守卫白名单逐字相等；29 个「移出」名字 29/29 不在顶层、29/29 可在子模块取到（无幻影名）
- **实测**（AST 扫描，排除 `__pycache__`/`.git`/`.numba_cache`/`.codebuddy`/`pytest-cache-files-*`）：`from utils.ast.v2 import ...` **81 处**、`from utils.ast.v2.<子模块> import ...` **109 处**、`from utils.ast[.signature/.constraints/.surgery] import ...` **56 处**。深路径来源集中在 `tmp/`（10 个文件）+ `utils/ast/v2/regression_test.py`(5) + `utils/ast/v2/tmp/` + `utils/search/tmp/` → **主线生产代码 0 处深路径**
  > 注：早先审计报告给的是 84/115/61（排除集不同），结论一致；此处采用我自己的扫描口径。
- 3.15 的 `ast` 旧别名移除**无影响**（全库 0 命中）；`pkg_resources`/`importlib.resources`/`sre_`/`getargspec`/`datetime.utcnow`/`platform.dist`/`sysconfig`/`gc`/`multiprocessing` 全部 0 命中
- `utils/ast/constraints.py` 零引擎依赖设计有效：导入 0.037 s（比 `utils.ast.v2` 快 20 倍）

**未验证 / 待确认**

- ~~numba 首个支持 3.15 的版本~~ → **已查实：numba 0.68.0**（截至 2026-09-30 只有 `0.68.0rc1`）；llvmlite 0.50.0 已发布
- ~~ta-lib / numpy / scipy / pandas 的 3.15 wheel~~ → **已查实**：numpy/scipy/pandas/llvmlite 均有 cp315（pandas 需 ≥3.0.6）；**ta-lib 无 cp315**；PyYAML 只到 cp314（可绕过）
- **numba 0.68.0 正式版的确切发布日期**（0.68.0-notes 仍为 `TBD`；维护者 2026-09-10 称 "release candidates are imminent"）
- **ta-lib 何时发 cp315 轮子**：无公开承诺；ta-lib 在 free-threaded 下的线程安全性亦未确认
- numba 在**多解释器**（PEP 734）下的可用性（本机存在 `concurrent.interpreters`，但未验证 numba 能否在其下 import）
- free-threaded 构建下 `nogil=True` 的官方语义（无 GIL 可释放时应退化为无操作）——**官方文档未明确表述**
- `matplotlib` / `scikit-learn` 是否被 `.ipynb` / 技能脚本使用（只扫了 `*.py`）
- **`ast` 构造器「缺失必填字段」是否真被触发**：静态扫描只能覆盖「未知 kwarg」（0 命中），需在 3.14 上用 `-W error::DeprecationWarning` 跑一遍（见 §3.3 第 [6] 步）
- `signals/v5` 的 `P2-N19`、`factor/v6` 的 `P2-N20` 未复核
- P2-10（`surgery` float 参数位）在真实 GP 多代实验中的触发频率未量化
- P1-3 修复后对 MCTS 频繁子树回避集合的影响未做同 seed 回归
- `ts_corr/ts_cov` 要求 `cnt>=3` 而 `ts_std` 只要 `cnt>=2`：是否统一需产品决策
- `granger_f` 的窗口约定（每窗固定保留 `d−p` 个回归行）与 statsmodels 式「取最后 d 行」不同（`maxdiff=0.72`），文档已声明 `n=d-p`，属**定义选择而非 bug**，但跨平台比对时会暴露
