---
name: ft2
description: ft2 —— 量化框架导航层：判断该用哪个 ft2 子技能与模块。当用户提到 ft2、做回测/因子/信号/报告/搜索任一环节、或需求模糊需要路由时先加载本技能。含模块索引、版本状态（主线/维护/冻结/归档）、通用铁律与环境坑。
agent_created: true
---

# ft2 — 量化框架导航层

**定位**：路由，不是百科。判断任务该派给哪个子技能 / 读哪份官方 AI.md，并承接跨模块通用约定。
拿到具体任务后**转对应子技能**，不要在这里塞 API 细节。

框架根目录：**`D:\01-Doc\Quant\ft2`**（固定路径，下文均相对它）

---

## 一、路由表（先查这里）

| 任务 | 用哪个 skill | 深入读 |
|---|---|---|
| 回测 / 账户分析 / 基准对比 / Walk-Forward | **`ft2-backtest`** | `core/AI.md` |
| 出 HTML 报告 / 图表 / 表格美化 | **`ft2-notebook-report`** | `notebook/AI.md` |
| 因子挖掘 / 特征探索 / 适应度 | **`ft2-factor`** | `factor/AI.md` |
| **GP v53 / MCTS v3 搜索（主力，均 ast v4 原生）** | **`ft2-factor`** | `utils/gp/v53/__init__.py` · `utils/mcts/v3/__init__.py`（头注释即手册）· `utils/mcts/mcts架构.md` |
| 择时信号 / 表达式 DSL / 市场宽度 | **`ft2-backtest`**（§三·路径 D 回测入口） | `signals/AI.md`（**v5 主线**，v4 已冻结） |
| 搜索契约（1-7）/ 接力 / 归档 / 搜索空间声明 | **`ft2-factor`** §五 | `utils/search/规范架构.md` |
| DSL 原语 / 变量注册 / IR | —（直接查源码） | **`utils/ast/v4/AI.md`**（v4 消费手册）· `utils/ast/core/declarations.py`（版本中立声明源） |
| 结论严谨性检验（样本量/多重比较/安慰剂） | —（直接调库） | `utils/validate/AI.md` |
| 多模块交叉（如 回测→报告） | 按依赖顺序加载多个 | 多篇 |

**依赖方向（单向，别逆着用）**：

```
utils/ast(IR + 原语) → core(引擎·账户) → factor·signals(评估硬件) → notebook(渲染)
                          ↑                    ↑
                    utils/gp·v53         utils/search(契约)
                    utils/mcts·v3
```

---

## 二、版本状态（重要，别用错版本）

| 模块 | 主线 | 维护 | 冻结 | 归档 |
|---|---|---|---|---|
| core | **v3.3** | — | — | — |
| factor | **v61** | v6 | v5（含 v5/llm，已删除） | v4、v3（均归档 2026-08-25） |
| signals | **v5** | — | v4（兼容重导出壳，仅供历史检验） | v3（2026-09-10 已删） |
| notebook | **v2.3** | — | — | — |
| **utils/ast** | **v4** | v3 | — | v2（2026-10-21 已删） |
| **utils/gp** | **v53** | v52b | — | v5·v51·v6（2026-10-21 已删）、v52（2026-10-29 退役） |
| utils/mcts | **v3** | — | — | v1·v2（2026-10-21 已删） |

> **新探索一律走 v61 评估硬件 + `utils/gp/v53` + `utils/mcts/v3`（主力，均 ast v4 原生）**。
> v52b 转维护（对照基线 / 回退路径）；v51 及以下与 mcts v2/v1 已删除或退役，仅供历史参考。

---

## 三、通用铁律（跨模块，必须遵守）

| # | 铁律 | 说明 |
|:-:|---|---|
| 1 | **防前视** | 框架口径：T 日收盘信号 → T 日收盘调仓（当 bar 价成交，事件驱动与 vector 调仓同时序）——信号**无需额外 `shift(1)`**，多 shift 白延迟一天。前视风险只在信号计算本身含未来数据（rolling 错位 / 用了 T 日之后的信息），预计算后做挂载日期对齐检查 |
| 2 | **默认零费率** | 不显式设费率 = 无摩擦。高频结论会严重虚高（实测：15m 信号 SR 2.091 → 加费率后 **−0.936**） |
| 3 | **WF 是唯一尺子** | 全样本 SR 不可信。实测：某因子全样本 1.047 → WF 后 **0.567 塌方** |
| 4 | **结论只引用 full** | fast / vector 无 TradeRecord，交易类指标（胜率/盈亏比）返回 `None` |
| 5 | **负面结论也是产出** | 被证伪的方向如实记录，价值等同正面结论 |

### 命名规范（ft2 强制，外部调用须对齐）

| 场景 | 规范名 | 禁止 |
|---|---|---|
| OHLCV 数据 | `data` | `df` / `klines` / `raw_data` |
| 因子排名面板 | `panel` | `ranked` / `factor_df` / `fv` |
| 回测结果 | `analyzer` | `result` / `bt` / `r` |
| 信号序列 | `signal` | `sig` / `pred` |
| 表达式字符串 | `expr` | `formula` |
| 品种列表 | `symbols`（多） / `symbol`（单） | `codes` / `tickers` |
| 品种名称 | 嵌 DataFrame `name` 列 | 单独传参 |
| 图表数据 | `{'xAxis': [...], 'series': [...]}` | `{'x': ...}` |

---

## 四、调用准则（ft2/AGENTS.md）

- **零封装**：直接调 ft2 API，不建中间层（`模板 → factor.v61` ✓，`模板 → 自封装 → v61` ✗）
- **显式传参**：不依赖闭包变量，否则模板复制后跑不通
- **调用链 ≤ 2 层**
- **顶层导入**：`from factor.v61 import FacEngine`（不是 `from factor.v61.engine import ...`）
- **能主线就用主线**：不手写 ft2 已有的功能

### 用户红线

- **未明确要求时不得直接改 ft2 / d2 源码**（只读使用）
- 改引擎核心或公契约前，必须与用户讨论方案
- 代码注释格式：`# [修复] 2026-09-04 描述` 或 `# [新增]`
- 改前先读源码确认

---

## 五、环境坑（已实测）

| 坑 | 表现 | 解法 |
|---|---|---|
| OpenBLAS 内存分配失败 | `Memory allocation still failed`，脚本**静默退出、exit 0** | 加前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` |
| `from core import VectorBacktester` | ImportError（未导出顶层） | `from core.backtest import VectorBacktester` |
| `from utils.gp.v52b import TreeGenConfig` | ImportError（v52b / v51 未导出顶层） | v52b / v51 → 从 `utils/gp/v5X/config` 深层导入；**v53 已导出顶层**：`from utils.gp.v53 import TreeGenConfig` |
| 报告输出到 cwd | 子目录脚本找不到文件 | 显式传 `base_dir`（2026-06-30 起不做调用者检测） |

> **文档滞后提示（2026-10-08 更新）**：`utils/gp/AI.md` **正文主体仍讲 v5**（2026-07-09），
> 但版本块已重写为「v53 主力 / v52b 维护」；**v53 与 v52b 均无独立 AI.md** ——
> 一律以各自 `__init__.py` 头注释 + `ft2/AGENTS.md`「引擎版本状态」为准。
> **以源码为准，文档与源码冲突时信源码。**

---

## 六、子技能清单

| Skill | 状态 | 覆盖 |
|---|:-:|---|
| `ft2` | ✅ | 本文件（导航 + 通用约定） |
| `ft2-backtest` | ✅ | 四条回测路径（含 SigEngine）+ AccountAnalyzer + to_notebook |
| `ft2-notebook-report` | ✅ | Notebook v2.3 API + 章节模板 + 图表索引 |
| `ft2-factor` | ✅ | v61 评估硬件 + GP v53 / MCTS v3（均 ast v4 原生）+ 契约3/7 + 严谨性检验 |
| `ft2-signals` | 待建 | 择时信号 DSL（**signals.v5 已是实际主力**；当前回测入口挂在 `ft2-backtest` §三·路径 D） |
| `ft2-pms` | 待建 | 组合管理（暂不在主线） |
