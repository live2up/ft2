# ft2 技能库（维护源）

ft2 相关的 4 个 AI 技能，**在本仓库内维护**，供跨工具使用（WorkBuddy / CodeBuddy / Trae）。

> 目录内容与源码同步，是 ft2 的**维护源**；各工具的生效副本位置见下方「跨工具现状」。

## 命名规范（统一）

- **目录名 = SKILL.md 的 `name`**，一律小写 kebab-case；新增技能沿用同一规则。
- 当前技能名：`ft2`（导航根，固定短名）· `ft2-backtest` · `ft2-factor` · `ft-notebook`。
- 历史名 `notebook-report` → `ft2-notebook-report`（2026-12-10）→ **`ft-notebook`（2026-12-10 用户指定）**，仓库内引用与用户级副本同步更新。

## 技能文档统一骨架（新增技能沿用）

```
1. frontmatter        name / description（description 必须含触发词）
2. §0 何时用 / 何时不用      路由边界 + 触发词
3. §1 动手前必读            必读的 AI.md 小节 + 本技能铁律（只放"不读会翻车"的）
4. §2 工作流                步骤化，含每步验收
5. §3 速查                  API / 参数表（标注"以源码 / AI.md 为准"）
6. §4 场景模板              按任务/报告类型分，文字为主
7. §5 坑                    按"现象 → 正确做法"，只留高价值
8. §6 自检清单              可勾选、可执行（能跑脚本的写明命令）
9. 参考                     权威源路径
```

- 技能只写**工作流与路由**；版本 / API 事实以 `AGENTS.md` + 各模块 `AI.md` + 源码为准。
- **计数一律不写死**（契约面、回归项、原语数、指标数）—— 写死的数字是过期重灾区。
- 技能里出现与源码冲突的内容：**先信源码，再回修本目录**。

## AI.md 与技能的分工（2026-12-10 确立）

| 维度 | 模块 `AI.md` | 技能 `SKILL.md` |
|---|---|---|
| 定位 | 模块手册 / **事实层** | 路由 + 工作流 + 验收层 |
| 内容 | API 签名、默认值、数据格式、渲染规则、JSON-LD、模块机制 | 何时用/不用、读哪节、步骤、版面标准、自检 |
| 位置 | 跟代码同仓库、同 PR 更新 | 独立维护源，需 robocopy 同步到用户目录 |
| 加载 | 按需读（深任务才读） | 触发即整篇进上下文 |

**裁决顺序：源码 > 模块 `AI.md` > 技能。**

- 技能**允许**保留索引式速查（方法名 + 关键参数 + 一句话用途），表头标注「以 `xxx/AI.md` 为准」。
- 技能**禁止**把 API 表当第二权威整段复制，或复制数据格式/渲染规则等细节；细节只写小节指针。
- AI.md 也会漂移（本轮已修 9 份）。AI.md 改动要与技能指针**同批检查**；历史内容标 `〔历史 · 已删除〕`，不删。
- `docs/archive/` 已于 2026-12-10 迁出 ft2 仓库（到工作区 `_archive/ft2_20261210_清理归档/`），文档引用统一写"已归档（不在本仓库）"。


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

## 安装技能（新机 / 新工具）

把下面整段直接粘贴给任意 AI 工具即可（它会执行体检 → 清旧名 → 镜像同步 → 复验）：

```text
你在 Windows 上工作。请把 ft2 技能库安装到本机 AI 工具的技能目录，只做安装与验证，不修改任何源码。

背景：
- 维护源：D:\01-Doc\Quant\ft2\skills\（ft2 / ft2-backtest / ft2-factor / ft-notebook）
- 生效目录（用户级）：WorkBuddy = %USERPROFILE%\.workbuddy\skills\；CodeBuddy = %USERPROFILE%\.codebuddy\skills\
- 技能只在生效目录被加载；维护源不在加载路径。

步骤：
1. 确认维护源存在：skills\README.md + 4 个 SKILL.md 齐全。
2. 体检：用带 numpy/scipy 的解释器跑 `python D:\01-Doc\Quant\ft2\skills\check_env.py`，记录 ❌ 项（先 `where python` 确认解释器）。
3. 清理旧名：若存在 `notebook-report` 或 `ft2-notebook-report`（两个工具目录都查），删除，避免新旧技能同时加载。
4. 镜像同步（必须 robocopy /MIR；禁止 cp -r / Copy-Item -Recurse）：
   foreach ($d in 'ft2','ft2-backtest','ft2-factor','ft-notebook') {
     robocopy "D:\01-Doc\Quant\ft2\skills\$d" "$env:USERPROFILE\.workbuddy\skills\$d" /MIR /NFL /NDL /NJH /NJS | Out-Null
     robocopy "D:\01-Doc\Quant\ft2\skills\$d" "$env:USERPROFILE\.codebuddy\skills\$d" /MIR /NFL /NDL /NJH /NJS | Out-Null
   }
5. 复验：再跑 check_env.py；确认 4 个 SKILL.md 与维护源逐字节一致，且没有嵌套目录（skills\ft2\ft2\）。
6. 报告：列出安装到的工具、4 个技能状态、check_env 的 PASS/FAIL；FAIL 项给出具体缺失文件。

约束：
- 不要同步整个 ~/.workbuddy/skills/（会覆盖 .neodata_token、*_migration.json 等机器绑定文件）。
- 不要 git commit；不要修改 ft2 / d2 的业务代码。
- 若目标目录不可写，停止并说明，不要改用其他路径绕过。
```

**装完自检**：

- 技能面板能看到 4 个技能；
- 分别说一句"用 ft2 回测…""挖个因子…""把结果做成 HTML 报告…"，确认对应技能被加载；
- 再跑一次 `python D:\01-Doc\Quant\ft2\skills\check_env.py`，退出码 0。

## 技能清单

| 目录 | 定位 | 内容 | 权威源 |
|---|---|---|---|
| `ft2/` | **L1 调度卡** — 先读这个 | 触发词路由、5 条跨模块铁律、依赖方向、环境坑 | `AGENTS.md` |
| `ft2-backtest/` | L2 — 回测与账户分析 | 四个入口选型（含 SigEngine）、19 指标表、`to_notebook`、Walk-Forward | `core/AI.md` · `signals/AI.md` |
| `ft2-factor/` | L2 — 因子/特征探索 | 契约3/契约7、v61 评估硬件、GP v53、MCTS v3、严谨性检验 | `factor/AI.md` · `utils/*/__init__.py` |
| `ft-notebook/` | L2 — HTML 报告生成 | 两场景、版面硬下限、Notebook API 索引、图表选型、自检 | `notebook/AI.md` |

## 版本状态（只留判断，不写死版本）

**新探索一律：`factor/v61` + `utils/gp/v53` + `utils/mcts/v3`（均 AST v4 原生）；`gp/v52b` 维护（对照基线）。**
更旧的引擎（v5 / v51 / v6 / v52、mcts v1/v2、ast v2）已删除。

完整版本表、回归项数与升级沿革以 **`ft2/AGENTS.md`「引擎版本状态」** 为准；技能里不再维护副本。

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

> **模板 = API 兼容冒烟探针，不是排版骨架。** 不要整段复制去生成新报告；
> 他们只验证"当前 API 还能跑、参数名没变"。报告怎么排版看各技能 §版面 + `check_report.py`。

### 报告质检脚本

```bash
python skills/ft-notebook/references/check_report.py output/报告.html                 # 默认 auto 识别场景
python skills/ft-notebook/references/check_report.py output/报告.html --scenario explore   # 强制探索
python skills/ft-notebook/references/check_report.py output/回测报告.html --scenario backtest
```

- 读 HTML 里的 JSON-LD，检查：首屏 KPI / 是否至少 1 图 / 数值表 heatmap+freeze / 图表前是否有解读 / section 数 / 配色是否被随意覆盖 / 图表数据是否含坏值。
- `--scenario auto`（默认）按「指标分析 / 收益走势图 / 交易记录」自动识别回测报告；纯表格短报告（≤3 张表）豁免无图。
- 退出码：`0` 无 ERROR；`1` 有 ERROR（WARN 不影响退出码）。

## 本仓维护纪律

- 技能内容是 `AGENTS.md` / `AI.md` 的**补充**：AI.md 讲单模块 API，技能讲**工作流路由**（接到任务该走哪条路）。
- **不写死数字常量**（版本号、原语数量、回归项数），一律指向权威文件 —— 这类硬编码是过期重灾区。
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
