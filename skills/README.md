# ft2 技能库（维护源）

ft2 相关的 4 个 AI 技能，**在本仓库内维护**，供跨工具使用（WorkBuddy / CodeBuddy / Trae）。

> 目录内容与源码同步，是 ft2 的**维护源**；各工具的生效副本位置见下方「跨工具现状」。

## 命名规范（统一）

- **目录名 = SKILL.md 的 `name`**，一律小写 kebab-case；新增技能沿用同一规则。
- 当前技能名：`ft2`（导航根，固定短名）· `ft2-backtest` · `ft2-factor` · `ft-notebook`。
- 历史名 `notebook-report` → `ft2-notebook-report`（2026-12-10）→ **`ft-notebook`（2026-12-10 用户指定）**，仓库内引用与用户级副本同步更新。

## 双份结构（重要）

技能存在两份，职责不同：

| 位置 | 角色 | 是否入库 | 能否生效 |
|---|---|---|---|
| **`ft2/skills/`**（本目录） | **维护源**，唯一真相 | ✅ 随 ft2 仓库提交 | ❌ 不在加载路径 |
| `~/.workbuddy/skills/ft*` | **生效副本**（WorkBuddy） | ❌ 在用户目录 | ✅ WorkBuddy 从这里加载 |
| `~/.codebuddy/skills/ft*` | **生效副本**（CodeBuddy，可选） | ❌ 在用户目录 | ✅ CodeBuddy 从这里加载 |

**改技能 → 改本目录 → 同步到 `~/.workbuddy/skills/` 与 `~/.codebuddy/skills/`**。

WorkBuddy 只从 `~/.workbuddy/skills/`（用户级）或 `{工作区}/.workbuddy/skills/`（项目级）加载技能，
本目录不在加载路径上。删掉用户级副本会导致技能失效。

### 跨机同步（VerySync）

**各机布局统一**：`D:\01-Doc\` 固定 ⇒ 本目录内所有 `D:\01-Doc\Quant\ft2` 绝对路径
（含各 SKILL.md 与 references 模板的 `sys.path.insert`）在所有机器上都成立，**无需改**。

**VerySync 只同步本目录（维护源），不同步 `~/.workbuddy/skills/`。**
WorkBuddy 只从**本机** `%USERPROFILE%\.workbuddy\` 加载 —— 跨机镜像用户级副本对加载毫无用处，
反而会把机器绑定残留互相覆盖：

| `~/.workbuddy/skills/` 下**不可跨机**的内容 | 同步后果 |
|---|---|
| `.neodata_token` | 凭证跨机泄露（最严重） |
| `_bm_skillid_migration.json` | 各机 skillid 映射互相覆盖 |
| `.disable_to_model_invocation_migration.json` | "允许模型调用"开关被别的机器改写 |
| `.user_invocable_only_to_off_migration.json` | 同上 |
| 各机自定义技能（`sn-*`、`buffett-distill` 等） | 互相覆盖 / 被抹掉 |

⇒ 每台机器保留一步 `robocopy /MIR`（本目录 → 本机用户级），见下方同步命令。
新机落地清单见 `SYNC_AUDIT.md` §四；拿到新机先跑 `python check_env.py` 体检环境。

**跨工具现状（2026-12-10 核查）**：

| 工具 | 加载目录 | 本机状态 |
|---|---|---|
| WorkBuddy | `~/.workbuddy/skills/` | ✅ 4 个技能已就位 |
| CodeBuddy | `~/.codebuddy/skills/`（用户级；`.codebuddy/skills/` 项目级） | ✅ 4 个技能已就位（2026-12-10 起同步） |

同步命令（**镜像式**，两份都适用）：

```powershell
# 同步到 WorkBuddy 生效副本
foreach ($d in 'ft2','ft2-backtest','ft2-factor','ft-notebook') {
  robocopy "D:\01-Doc\Quant\ft2\skills\$d" "$env:USERPROFILE\.workbuddy\skills\$d" /MIR /NFL /NDL /NJH /NJS | Out-Null
}
# 若要 CodeBuddy 也能加载，再镜像一份
foreach ($d in 'ft2','ft2-backtest','ft2-factor','ft-notebook') {
  robocopy "D:\01-Doc\Quant\ft2\skills\$d" "$env:USERPROFILE\.codebuddy\skills\$d" /MIR /NFL /NDL /NJH /NJS | Out-Null
}
```

> ⚠️ **别用 `cp -r src dst` / `Copy-Item -Recurse src dst`**：目标目录已存在时它们会把整个源目录**套进去**
> （生成 `skills/ft2/ft2/SKILL.md` 这种嵌套副本，加载器认的是外层旧版，改了等于没改）。
> `robocopy /MIR` 是镜像语义，会同步差异并删掉多余文件。
>
> **旧名清理（一次性）**：2026-12-10 更名后，各机需删除旧的 `notebook-report` 与 `ft2-notebook-report`
> 两个目录（`~/.workbuddy/skills/` 与 `~/.codebuddy/skills/` 都检查），否则会同时加载新旧技能。
> ```powershell
> foreach ($old in 'notebook-report','ft2-notebook-report') {
>   Remove-Item "$env:USERPROFILE\.workbuddy\skills\$old" -Recurse -Force -ErrorAction SilentlyContinue
>   Remove-Item "$env:USERPROFILE\.codebuddy\skills\$old" -Recurse -Force -ErrorAction SilentlyContinue
> }
> ```

## 技能清单

| 目录 | 定位 | 内容 |
|---|---|---|
| `ft2/` | **L1 导航层** — 先读这个 | 模块路由表、版本状态矩阵、5 条通用铁律、环境坑 |
| `ft2-backtest/` | L2 — 回测与账户分析 | 四条回测路径选型（含 SigEngine 择时）、19 指标表、`to_notebook`、Walk-Forward |
| `ft2-factor/` | L2 — 因子/特征探索 | 契约3 两段式 + 契约7 范围声明、v61 评估硬件（AST v4 原生；v6 维护）、GP v53 全 DI（ast v4 原生；v52b 维护）、MCTS v3（ast v4 原生、组件可替换；v2 维护）、严谨性检验 |
| `ft-notebook/` | L2 — HTML 报告生成 | Notebook v2.3 API、三类章节模板、图表索引 |

## 版本状态（以源码为准）

| 模块 | 主线 | 维护 / 冻结 / 归档 |
|---|---|---|
| core | **v3.3** | — |
| factor | **v61** | v6 转维护；v5（含 v5/llm）已删除；v4、v3 已归档（2026-08-25） |
| signals | **v5** | v4 冻结；v3 已删（2026-09-10） |
| notebook | **v2.3** | — |
| **utils/ast** | **v4** | v3 维护（既有消费端可用、缺陷可修，不接新功能）；v2 已删除（2026-10-21） |
| **utils/gp** | **v53** | v52b 维护；v51/v5/v6 已删除（2026-10-21）；v52 退役（2026-10-29） |
| utils/mcts | **v3** | v2/v1 已删除（2026-10-21） |
| utils/validate | **v1** | —（2026-09-21 新建；铁律：禁进 GP/MCTS 适应度路径） |

> ⚠️ 上表可能过期。**冲突时以 `AGENTS.md` 与各模块 `AI.md` 为准**，并回修本技能库。

## 依赖方向（单向，勿反向 import）

```
utils/ast(原语) → core(引擎·账户) → factor·signals(评估硬件) → notebook(渲染)
```

## 模板脚本（合成数据，可自包含运行）

解释器**随机器变**（`D:\01-Doc\` 固定 ≠ Python 位置固定），各机先 `where python` 确认，
取有 `numpy`+`scipy` 的那个。**不要用 WorkBuddy 受管的 Python**（无 numpy）。

```bash
# bash / Git Bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
"$PY" ft2-backtest/references/backtest_templates.py     # $PY=<本机 py314 绝对路径>
"$PY" ft2-factor/references/factor_search.py
"$PY" ft-notebook/references/template_report.py
```

```bat
:: cmd.exe —— export 在这里不生效，改用 set
set PY=D:\Programs\mamba\envs\py314\python.exe
set OPENBLAS_NUM_THREADS=1 && set OMP_NUM_THREADS=1 && %PY% ft2-backtest\references\backtest_templates.py
```

```powershell
# PowerShell —— 语法又是另一套
$env:OPENBLAS_NUM_THREADS = '1'; $env:OMP_NUM_THREADS = '1'
& "D:\Programs\mamba\envs\py314\python.exe" "ft2-factor\references\factor_search.py"
```

运行会在**系统临时目录**的 `ft2_skill_output/` 生成 HTML —— **技能包内不落盘**
（技能目录按镜像同步到用户级，不能夹带运行残留）。
`OPENBLAS_NUM_THREADS=1` 前缀是必需的 —— 否则可能内存分配失败并**静默 exit 0**。

## 本仓维护纪律

- 技能内容是 `AGENTS.md` / `AI.md` 的**补充**：AI.md 讲单模块 API，技能讲**工作流路由**（接到任务该走哪条路）。
- **不写死数字常量**（版本号、原语数量），一律指向权威文件 —— 这类硬编码是过期重灾区。
- 技能里出现与源码冲突的内容，**先信源码**，并回修本目录。
- 改完本目录后同步用户级副本，再按你的节奏提交。
- **跨机**：VerySync 只同步本目录，不同步 `~/.workbuddy/skills/`（见上文「跨机同步」）。
  `D:\01-Doc\` 布局各机固定；**Python 解释器位置不固定**，不要写死进 SKILL.md / 模板脚本。

---

_2026-09-04 初建（WorkBuddy 会话，4 skill 冒烟通过）_
_2026-09-11 校对 3 处错误；迁入 ft2 仓库作为维护源_
_2026-09-21 逐技能评估：ft2-factor 契约7/weights 换代与 utils/validate 收录 · ft2-backtest 补 SigEngine 路径 · 导航表与版本同步_
_2026-10-08 引擎换代对齐：AST v4 / GP v53 转主线（v3 / v52b 转维护）—— 导航路由与版本表、ft2-factor §三 由 v51 换到 v53_
_2026-10-08 MCTS v3 建成转正（AST v4 原生、组件可替换；v2 转维护）—— ft2-factor §四换 v3、契约7 验证侧口径、版本表_
_2026-10-08 跨机同步规约：VerySync 只同步维护源、`~/.workbuddy/skills/` 不可跨机的残留清单 · 模板脚本调用改三 shell 写法并去掉解释器硬编码 · 新增 `SYNC_AUDIT.md` 与 `check_env.py`_
_2026-10-16 自 CodeBuddy 旧记忆层迁移回灌：ft2-backtest 补「期货手续费漏乘乘数」坑 #13 与「两档费率口径」§1.1_
_2026-10-21 factor v61 建成（AST v4 原生评估硬件层，配套 GP v53 / MCTS v3 主力栈；v6 转维护）—— ft2-factor §一/§二/§六 与参考模板改 v61 入口 `make_evaluator`，ft2 / ft2-backtest 与版本表同步_
_2026-12-10 技能命名：`notebook-report` → `ft2-notebook-report` → `ft-notebook`（用户指定）；补充命名规范、跨工具状态与版本表订正（factor v61）_
