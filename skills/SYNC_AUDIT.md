# ft2 技能库跨机同步审计

> **本文为 2026-10-08 的历史审计记录，不是当前状态。**
> 现状以 `python skills/check_env.py` 的实时输出为准；安装/同步步骤见 `README.md`「安装技能（新机 / 新工具）」。
>
> 场景：`ft2/skills/` 由 VerySync 在多台电脑间同步，各机用户名、系统配置不同。
> 审计时间：2026-10-08 · 审计对象：维护源 `ft2/skills/`（7 个文件 + README）
> **2026-12-10 更新**：`notebook-report` 更名为 `ft-notebook`，本文所有路径/检查项已同步替换。
>
> **决策（2026-10-08）**：VerySync **只同步维护源** `ft2/skills/`；各机 Quant **固定 `D:\01-Doc\`**。
> ⇒ 修复 B、C 已落地到 `README.md`，并新增跨机体检脚本 `check_env.py`；
> **修复 A 不实施**（路径布局固定，硬编码成立，保留方案备用）。
> 落地后须 commit `ft2/skills/` → VerySync 推到各机 → 各机 robocopy /MIR → 跑 `check_env.py`。

---

## 〇、一句话结论

技能内容本身几乎完全可移植 —— 全库只有 **2 类** 机器绑定写法。
真正会出问题的是它们恰好写在 AI 会**直接抄进脚本**的位置：
`sys.path.insert(0, r'D:\01-Doc\Quant\ft2')` 出现在 2 个 SKILL.md + 3 个模板脚本里。
在任何一台 ft2 不在 `D:\01-Doc\Quant\ft2` 的电脑上，AI 照抄即 `ModuleNotFoundError`。

---

## 一、同步链路（必须分清两份）

```
维护源  ft2/skills/                     ← VerySync 同步这一份（进 git）
            │  ★ 本机手工/脚本一步：robocopy /MIR
生效副本  %USERPROFILE%\.workbuddy\skills\ft2*   ← WorkBuddy 只从这里加载
```

**铁律：VerySync 只同步维护源，不同步 `~/.workbuddy/skills/`。**
理由：WorkBuddy 加载只认本机 `~/.workbuddy/`，跨机镜像用户级副本对加载无效，
反而会互相覆盖**机器绑定文件**（已在本机实测到）：

| `~/.workbuddy/skills/` 下的机器绑定残留 | 同步后果 |
|---|---|
| `_bm_skillid_migration.json` | 各机 skillid 映射互相覆盖 |
| `.disable_to_model_invocation_migration.json` | 各机"是否允许模型调用"开关被覆盖 |
| `.user_invocable_only_to_off_migration.json` | 同上 |
| `.neodata_token` | **凭证跨机泄露** —— 最严重 |
| `buffett-distill/`、`attach-logged-browser/`、`population-account-estimate/`、`sn-*` | 各机自定义技能被别的机器覆盖或抹掉 |

⇒ 每机保留一步 **robocopy /MIR**（4 个目录），把维护源镜像进本机用户级。

---

## 二、机器绑定写法清单（全部命中点）

### 命中点 1 —— `sys.path.insert` 绝对路径（5 处，**最高优先**）

| 文件 | 行 | 内容 |
|---|---|---|
| `ft2-backtest/SKILL.md` | 33 | `sys.path.insert(0, r'D:\01-Doc\Quant\ft2')` |
| `ft-notebook/SKILL.md` | 19 | 同上 |
| `ft2-backtest/references/backtest_templates.py` | 27 | 同上 |
| `ft2-factor/references/factor_search.py` | 38 | 同上 |
| `ft-notebook/references/template_report.py` | 25 | 同上 |

**风险**：SKILL.md 的这块会被 AI 逐字抄进新脚本，路径错 → 全部脚本失败。
**决策（2026-10-08）**：各机 Quant 固定 `D:\01-Doc\`（含盘符与子目录名）⇒ **5 处保留不改**。
**前置依赖仍成立**：一旦任一机的 Quant 不在 `D:\01-Doc\`，必须改自动探测（见修复 A），
并同步改 SKILL.md 里的代码块（AI 抄的是文档版本）。`check_env.py` 的 §[2] 会直接检测这条假设。

### 命中点 2 —— README 里的解释器绝对路径（3 处）

| 文件 | 行 | 内容 |
|---|---|---|
| `README.md` | 79~81 | `"D:/Programs/mamba/envs/py314/python.exe" <模板>.py` |

另外 `README.md` 与 `ft2/SKILL.md`（§六 环境坑）的
`export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` 是 **bash 语法**，
Windows `cmd.exe` 下不生效（`cmd` 用 `set OPENBLAS_NUM_THREADS=1 && ...`），
PowerShell 用 `$env:OPENBLAS_NUM_THREADS='1'` —— 跨机要按实际 shell 换写法。

**已落地（2026-10-08）**：`README.md §模板脚本` 改为 bash / cmd.exe / PowerShell 三种写法，
并加一句「解释器随机器变，各机先 `where python` 确认，不要用 WorkBuddy 受管 Python」。
`ft2/SKILL.md` 的坑表未动（仅提一次 shell 前缀，够用）。

### 可移植性判断

| 写法 | 位置 | 可移植？ |
|---|---|---|
| `sys.path.insert(0, r'D:\01-Doc\Quant\ft2')` | 2 SKILL.md + 3 模板 | ❌ 依赖 `D:\01-Doc\` 布局 |
| `"D:/Programs/mamba/envs/py314/python.exe"` | README | ❌ 依赖本机 conda 布局 |
| `export OPENBLAS_NUM_THREADS=1 ...` | README、ft2/SKILL.md | ❌ bash-only 语法 |
| `robocopy "D:\01-Doc\..." "$env:USERPROFILE\..."` | README | ⚠️ 已用 `%USERPROFILE%`，仅源侧写死 |
| `~/.workbuddy/skills/`、`{工作区}/.workbuddy/skills/` | README | ✅ 已用变量 |
| `base_dir` > `analyzer.base_dir` > `os.getcwd()` | 两个 SKILL.md | ✅ 无硬编码 |
| `file://`、`local_static=True`、`CDN` | ft-notebook | ✅ 与机器无关 |
| `# -*- coding: utf-8 -*-`、合成数据、输出到系统临时目录 | 3 模板 | ✅ |
| 全库 **无** `046914` / 本机用户名 | — | ✅ 干净 |
| 全库 **无** 端口 / localhost / 服务地址 | — | ✅ 干净 |

**结论**：技能库没有藏用户名、没有藏凭证、没有藏服务地址 —— 只有"路径布局"这一件事要处理。

---

## 三、建议修复（供 IDE 内实施）

### 修复 A（❌ 不实施 —— 已决策保留硬编码）

> 各机 Quant 固定 `D:\01-Doc\`，5 处硬编码成立。以下方案**保留备用**：
> 将来若某机 Quant 不在 `D:\01-Doc\`（换盘符 / 换目录名），再启用。

---

#### 备用方案：`sys.path.insert` 改自动探测（5 处统一）

```python
# 定位 ft2 仓库根：环境变量 > 逐级向上自动探测 > 本机默认路径
import os
for _p in filter(None, [
    os.environ.get('FT2_HOME'),
    os.environ.get('QUANT_HOME') and os.path.join(os.environ['QUANT_HOME'], 'ft2'),
    os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, os.pardir)),
    r'D:\01-Doc\Quant\ft2',          # 本机默认，保留兜底
]):
    if os.path.isfile(os.path.join(_p, 'core', '__init__.py')):
        sys.path.insert(0, _p)
        break
else:
    raise RuntimeError(
        '找不到 ft2 仓库：设置环境变量 FT2_HOME=<ft2 所在目录>，'
        '或确认 Quant 在 D:\\01-Doc\\ 下'
    )
```

要点：
- 判据用 `core/__init__.py` 存在性，比找 `sys.path` 更稳（不误认同名的 `ft2` 目录）。
- `for...else` 显式报错，**不要静默 fallback** —— 静默落到错误路径比报错更坏。
- 模板脚本在 `skills/ft2-backtest/references/` 下，向上 3 级 = ft2 仓库根，算一次对。
- SKILL.md 里的代码块也要同步改（AI 抄的是文档里的版本）。

### 修复 B —— README 解释器路径参数化

```powershell
# cmd.exe
set PY=D:\Programs\mamba\envs\py314\python.exe && set OPENBLAS_NUM_THREADS=1 && set OMP_NUM_THREADS=1 && %PY% ft2-backtest\references\backtest_templates.py
# PowerShell
$env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'; & "D:\Programs\mamba\envs\py314\python.exe" "ft2-backtest\references\backtest_templates.py"
# bash / Git Bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 && "D:/Programs/mamba/envs/py314/python.exe" ft2-backtest/references/backtest_templates.py
```

并加一句：**该路径随机器变，各机先 `where python` / 查 conda 环境确认。**

### 修复 C —— README 补一段「跨机同步规约」

内容取本文档 §一（VerySync 只同步维护源 + 每机 robocopy）与 §四（新机落地清单）。

---

## 四、每台新电脑落地清单

| # | 检查项 | 不通过会怎样 |
|---|---|---|
| 1 | Quant 是否同步到 `D:\01-Doc\Quant\`（与 `sys.path` 假设一致） | 5 处绝对路径全失效 |
| 2 | ft2 子仓库版本 = HEAD `b6381c4`（git log 核对） | 技能内容与源码脱节 |
| 3 | 科学计算解释器存在（`numpy` + `scipy`），记下真实绝对路径 | 模板脚本跑不起来 |
| 4 | **`d2/` 凭证是否已配置**：`d2/ifind/tkn_*.json`、`d2/tushare/tkn_*.txt` | 拉数据失败（git ignore，**不进同步**） |
| 5 | `d2/` 本地数据 / parquet 缓存是否存在 | 需重拉（体积大，同样不进同步） |
| 6 | 执行一次 robocopy /MIR（维护源 → 本机 `%USERPROFILE%\.workbuddy\skills\`） | WorkBuddy 加载不到技能 |
| 7 | 确认本机 `~/.workbuddy/skills/` **没被 VerySync 纳入同步范围** | skillid 映射、`_off` 开关、`.neodata_token` 被跨机覆盖 |
| 8 | 冒烟验证（见下方脚本） | 提前发现环境不匹配 |

---

## 五、跨机验证脚本（无副作用，只打印）

把这段保存成 `check_env.py`，在任一台机器上跑，输出即该机的差异清单：

```python
# -*- coding: utf-8 -*-
"""检查本机的 ft2 技能环境是否与技能库假设一致。只读，不改任何文件。"""
import os, sys

CAND = [
    os.environ.get('FT2_HOME'),
    os.environ.get('QUANT_HOME') and os.path.join(os.environ['QUANT_HOME'], 'ft2'),
    os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, os.pardir)),
    r'D:\01-Doc\Quant\ft2',
]
ft2 = next((p for p in filter(None, CAND)
            if os.path.isfile(os.path.join(p, 'core', '__init__.py'))), None)

print('OS            :', sys.platform, sys.version.split()[0])
print('ft2 仓库      :', ft2 or '❌ 未找到')
print('d2 仓库       :',
      os.path.join(os.path.dirname(ft2 or '.'), 'd2') if ft2 and
      os.path.isdir(os.path.join(os.path.dirname(ft2), 'd2')) else '❌ 未找到')
for sub in ['core', 'factor', 'signals', 'notebook', 'utils']:
    print('  %-10s   :' % sub, 'OK' if ft2 and os.path.isdir(os.path.join(ft2, sub)) else '❌')

skills_src = os.path.join(ft2 or '', 'skills')
print('维护源        :', skills_src or '❌')

dst = os.path.join(os.path.expanduser('~'), '.workbuddy', 'skills')
print('生效副本      :', dst, 'OK' if os.path.isdir(dst) else '❌')
for d in ['ft2', 'ft2-backtest', 'ft2-factor', 'ft-notebook']:
    p = os.path.join(dst, d, 'SKILL.md')
    print('  %-14s:' % d, 'OK' if os.path.isfile(p) else '❌ 缺 SKILL.md')

quant = os.path.dirname(ft2 or '')
print('d2 凭证       :',
      [f for f in os.listdir(os.path.join(quant, 'd2', 'ifind')) if f.startswith('tkn_')] if
      os.path.isdir(os.path.join(quant, 'd2', 'ifind')) else '❌')

try:
    import numpy, scipy
    print('numpy/scipy   :', numpy.__version__, scipy.__version__)
except ImportError as e:
    print('numpy/scipy   : ❌', e)
```

---

## 六、本机现状（2026-10-08 实测；仅作历史基准）

| 项 | 值 |
|---|---|
| 维护源 | `D:/01-Doc/Quant/ft2/skills`，当时 HEAD `b6381c4`（**非当前 HEAD**） |
| 生效副本 | `C:/Users/046914/.workbuddy/skills`，4 技能与源逐字节一致 |
| 嵌套残留 | 无（不存在 `ft2/ft2/` 旧版被加载的隐患） |
| 项目级技能 | 无（`D:/01-Doc/Quant/.workbuddy/skills/` 不存在）⇒ 只有用户级一份 |
| 科学计算解释器 | `D:/Programs/mamba/envs/py314/python.exe`（3.14.7，numpy 2.5.2，scipy 1.18.1） |
| 受管 Python | `C:/Users/046914/.workbuddy/binaries/python/versions/3.13.12/`（**无 numpy**） |

---

## 七、落地状态与后续

| 项 | 状态 |
|---|---|
| 修复 B（README 解释器路径 + 三 shell 写法） | ✅ 已落地 `README.md §模板脚本` |
| 修复 C（跨机同步规约 + 机器绑定残留清单） | ✅ 已落地 `README.md §双份结构·跨机同步` |
| 修复 A（sys.path 自动探测） | ❌ 不实施 —— 各机固定 `D:\01-Doc\`，硬编码成立；方案留 §三 备用 |
| `check_env.py` 跨机体检脚本 | ✅ 已新增，本机冒烟通过 |
| `sys.path.insert` 5 处 | 保留不动 |
| `ft2/skills/` commit | ⏳ **待你在 IDE 内提交**（`[ft2] 技能补跨机同步规约 + check_env.py`） |
| VerySync 推送到各机 | ⏳ 待你操作 |
| 各机 robocopy /MIR + `check_env.py` | ⏳ 每台新机走一遍 |
| 模板脚本端到端验证 | ⏳ 至少 2 台机器各跑一次 `ft2-factor/references/factor_search.py` |

**本机基准（2026-10-08 实测，作为其他机器的对照）**：20 项通过 / 0 待修 / 2 提醒。
两条提醒都是预期行为 —— 解释器路径逐机不同；`~/.workbuddy/skills/` 下存在 4 个机器绑定文件，
只要 VerySync 不纳入该目录即安全。

---

_2026-10-08 初建。修复实施后请更新 §六 并删除本文档（或移入 `_archive/`）。_
