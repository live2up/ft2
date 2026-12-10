---
name: ft2
description: ft2 —— 量化框架调度卡：把任务路由到 ft2-backtest / ft2-factor / ft-notebook，并给出跨模块通用铁律。当用户提到 ft2、做回测/因子/信号/报告/搜索任一环节、或需求模糊不知道该用哪个技能时先加载本技能。
agent_created: true
---

# ft2 — 调度卡（路由 + 跨模块铁律）

**定位**：只回答"这件事该用哪个技能、先读哪份文档、有哪些不可违反的约定"。
**不教 API**：具体参数看技能速查与模块 `AI.md`；拿到任务即转子技能。

框架根目录：**`D:\01-Doc\Quant\ft2`**（固定路径，下文均相对它）。

---

## 0. 触发词 → 技能 → 先读

| 任务 / 触发词 | 用哪个技能 | 动手前先读 |
|---|---|---|
| 回测、walk-forward、基准对比、账户分析、出回测报告 | **`ft2-backtest`** | `core/AI.md` + skill §6 |
| 择时信号、表达式 DSL、市场宽度 | **`ft2-backtest`**（§五 SigEngine） | `signals/AI.md` |
| 挖因子、特征探索、GP、MCTS、适应度、搜索空间 | **`ft2-factor`** | `factor/AI.md` + 对应 `utils/*/__init__.py` 头注释 |
| 结论严谨性（样本量/多重比较/安慰剂） | **`ft2-factor`** §七 | `utils/validate/AI.md` |
| 出 HTML 报告、图表、表格美化 | **`ft-notebook`** | `notebook/AI.md` |
| 多模块串联（如 回测→报告） | 按依赖顺序加载多个技能 | 各模块 `AI.md` |

> 需求模糊时：**先判"有没有 analyzer / 是不是搜索 / 要不要出报告"**，再按上表落位。

---

## 1. 五条跨模块铁律（跨项目也必须遵守）

| # | 铁律 | 说明 |
|:-:|---|---|
| 1 | **防前视** | 框架口径：T 日收盘信号 → T 日收盘调仓（当 bar 价成交），信号**不需要额外 `shift(1)`**。前视只发生在信号计算本身用了未来数据 |
| 2 | **默认零费率** | 不显式设费率 = 无摩擦。实测 15m 信号 SR 2.091 → 加费率后 **−0.936** |
| 3 | **WF 是唯一尺子** | 全样本 SR 不可信。实测某因子 1.047 → WF 后 **0.567** |
| 4 | **结论只引用 full** | fast / vector 无 TradeRecord，交易类指标返回 `None` |
| 5 | **负面结论也是产出** | 被证伪的方向如实记录，价值等同正面结论 |

---

## 2. 依赖方向与调用准则

```
utils/ast(IR + 原语) → core(引擎·账户) → factor·signals(评估硬件) → notebook(渲染)
                          ↑                    ↑
                    utils/gp·v53         utils/search(契约)
                    utils/mcts·v3
```

- **单向**：不要反向 import；不要跨版本混用（v53 收 AST v4 IR，v52b 收 v3 Expression）。
- **零封装**：直接调 ft2 API，不建中间层（`模板 → factor.v61` ✓，`模板 → 自封装 → v61` ✗）。
- **顶层导入**：`from factor.v61 import FacEngine`，不要深入子模块（`VectorBacktester` 例外，必须 `from core.backtest import VectorBacktester`）。
- **显式传参**：不依赖闭包变量，保证模板复制后可运行。

命名对齐 `AGENTS.md`「命名规范」：`data` / `panel` / `analyzer` / `signal` / `expr` / `symbols` / `extra_features`。

---

## 3. 环境坑（已实测）

| 坑 | 表现 | 解法 |
|---|---|---|
| OpenBLAS 内存分配失败 | `Memory allocation still failed`，脚本**静默退出 exit 0** | 前缀 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` |
| `from core import VectorBacktester` | ImportError（未导出顶层） | `from core.backtest import VectorBacktester` |
| 报告输出到 cwd | 子目录脚本找不到文件 | 显式 `base_dir`（2026-06-30 起不做调用者检测） |

---

## 4. 版本状态（不写死在技能里）

一句话：**新探索一律 `factor/v61` + `utils/gp/v53` + `utils/mcts/v3`（均 AST v4 原生）；`gp/v52b` 维护；更旧的 v5/v51/v6/v52、mcts v1/v2、ast v2 已删除。**

完整版本表以 `AGENTS.md`「引擎版本状态」为准；`utils/gp/AI.md` 正文仍是 v5 沿革，v53/v52b 用法看各自 `__init__.py` 头注释。

---

## 5. 文档指针

- 跨模块规范：`AGENTS.md`
- 模块手册：`core/AI.md`、`factor/AI.md`、`signals/AI.md`、`notebook/AI.md`、`utils/ast/v4/AI.md`、`utils/validate/AI.md`
- 技能维护源：`skills/README.md`（含安装、同步、技能骨架与分工）
