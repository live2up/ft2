# -*- coding: utf-8 -*-
"""跨机环境体检：确认本机的 ft2 技能环境是否与技能库假设一致。

只读，不改任何文件。用法：

    "D:/Programs/mamba/envs/py314/python.exe" check_env.py        # 建议用带 numpy 的解释器
    python check_env.py                                           # 纯标准库也能跑，numpy 项会报 MISSING

退出码：0 = 全部通过；1 = 有 ❌ 项。
"""
import os
import sys

# ---- 定位 ft2 仓库根：环境变量 > 脚本上溯 > 本机默认路径 -------------------
# 判据用 core/__init__.py 存在性，避免把同名 ft2 目录误认成仓库根
CANDIDATES = [
    os.environ.get('FT2_HOME'),
    os.path.join(os.environ['QUANT_HOME'], 'ft2') if os.environ.get('QUANT_HOME') else None,
    os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir)),
    r'D:\01-Doc\Quant\ft2',
]
FT2_ROOT = next((p for p in filter(None, CANDIDATES)
                 if os.path.isfile(os.path.join(p, 'core', '__init__.py'))), None)

QUANT_HOME_DIR = os.path.dirname(FT2_ROOT) if FT2_ROOT else None
SRC = os.path.join(FT2_ROOT or '', 'skills')
DST = os.path.join(os.path.expanduser('~'), '.workbuddy', 'skills')
# [调整] 2026-12-10 技能命名统一：notebook-report → ft2-notebook-report
SKILLS = ['ft2', 'ft2-backtest', 'ft2-factor', 'ft2-notebook-report']
MODULES = ['core', 'factor', 'signals', 'notebook', 'utils']

ok = []      # 通过项
bad = []     # 需要修的项
warn = []    # 提醒项


def check(label, path, what='目录', fail=True):
    """存在性检查：目录或文件，失败时计入 bad 或 warn。"""
    good = os.path.isdir(path) if what == '目录' else os.path.isfile(path)
    (ok if good else (bad if fail else warn)).append('%s %s' % (label, path if not good else 'OK'))
    return good


def blank():
    print('')


print('=' * 74)
print('ft2 技能环境体检')
print('=' * 74)

# ---- 1. 系统 -------------------------
print('\n[1] 系统')
print('  %-18s: %s' % ('OS', sys.platform))
print('  %-18s: %s' % ('Python', sys.version.split()[0]))
print('  %-18s: %s' % ('解释器', sys.executable))
warn.append('解释器路径每台机器不同 —— 不要用 WorkBuddy 受管 Python（无 numpy）')

# ---- 2. 路径布局（各机应固定为 D:\01-Doc\）--------
blank()
print('[2] 路径布局')
if not check('ft2 仓库', FT2_ROOT, '目录'):
    print('  ft2 仓库未找到 —— 设置环境变量 FT2_HOME=<ft2 所在目录> 后重试')
    print('  候选路径：')
    for c in filter(None, CANDIDATES):
        print('    - %s (%s)' % (c, '有 core/__init__.py' if os.path.isfile(
            os.path.join(c, 'core', '__init__.py')) else '无'))
    print('\n结论: ❌ ft2 仓库定位失败，后续检查跳过')
    sys.exit(1)

print('  %-18s: %s' % ('ft2 仓库', FT2_ROOT))
layout = 'D:\\01-Doc\\' in os.path.normpath(QUANT_HOME_DIR).replace('/', '\\')
print('  %-18s: %s' % ('是否在 D:\\01-Doc\\', '是' if layout else '否 ← 与技能库假设不符'))
if not layout:
    bad.append('Quant 不在 D:\\01-Doc\\ 下 —— SKILL.md 与模板脚本里的绝对路径会失效，'
               '需改 sys.path 为自动探测（见 SYNC_AUDIT.md 修复 A）')
else:
    ok.append('路径布局符合假设（D:\\01-Doc\\）')

for m in MODULES:
    check('  子模块 ' + m, os.path.join(FT2_ROOT, m), '目录')

# ---- 3. 技能双份结构 -----------------------
blank()
print('[3] 技能：维护源 → 生效副本')
if not check('维护源', SRC, '目录'):
    warn.append('维护源缺失：%s' % SRC)
print('  %-18s: %s' % ('生效副本', DST))
check('生效副本根', DST, '目录', fail=False)

mirrored = 0
for s in SKILLS:
    sp, dp = os.path.join(SRC, s, 'SKILL.md'), os.path.join(DST, s, 'SKILL.md')
    if not check('  %s/SKILL.md' % s, dp, '文件'):
        continue
    if os.path.exists(sp) and open(sp, 'rb').read() == open(dp, 'rb').read():
        mirrored += 1
        ok.append('  %s 内容与维护源一致' % s)
    else:
        bad.append('  %s 内容与维护源不一致 —— 需 robocopy /MIR 同步' % s)

blank()
print('  4 个技能中 %d 个内容与维护源逐字节一致' % mirrored)

# 生效副本里多出的、维护源没有的文件（镜像漂移，仅报告不删）
extra = []
for s in SKILLS:
    root = os.path.join(DST, s)
    if not os.path.isdir(root):
        continue
    for dp, _dns, fns in os.walk(root):
        for f in fns:
            rel = os.path.relpath(os.path.join(dp, f), DST)
            if not os.path.exists(os.path.join(SRC, rel)):
                extra.append(rel)
if extra:
    print('  ⚠ 生效副本有 %d 个维护源之外的文件：' % len(extra))
    for e in extra[:10]:
        print('    - %s' % e)
    warn.append('生效副本存在镜像漂移（%d 个文件）' % len(extra))

proj = os.path.join(QUANT_HOME_DIR, '.workbuddy', 'skills') if QUANT_HOME_DIR else None
print('  %-18s: %s' % ('项目级技能', '有 %s' % proj if os.path.isdir(proj) else '无（仅用户级，正常）'))

# ---- 4. 生效副本不可跨机残留（VerySync 不能覆盖）----------
blank()
print('[4] 生效副本的机器绑定残留（VerySync 绝不能同步整个 ~/.workbuddy/skills/）')
BOUND = ['.neodata_token', '_bm_skillid_migration.json',
         '.disable_to_model_invocation_migration.json',
         '.user_invocable_only_to_off_migration.json']
found = [f for f in BOUND if os.path.exists(os.path.join(DST, f))]
if found:
    for f in found:
        print('  ⚠ 发现 %s' % f)
    warn.append('~/.workbuddy/skills/ 下有 %d 个机器绑定文件，确认未被 VerySync 纳入同步' % len(found))
else:
    print('  未发现已知机器绑定文件')
print('  （.neodata_token 属凭证，跨机同步 = 泄露）')

# ---- 5. d2 数据凭证与本地数据（git ignore，不进同步）-----
blank()
print('[5] d2 数据：凭证与本地数据（均 git ignore，VerySync 不带走）')
d2 = os.path.join(QUANT_HOME_DIR, 'd2') if QUANT_HOME_DIR else None
if not os.path.isdir(d2):
    bad.append('d2 仓库不存在：%s' % d2)
    print('  ❌ %s 不存在' % d2)
else:
    for label, folder, prefix in [('ifind token', 'ifind', 'tkn_'), ('tushare token', 'tushare', 'tkn_')]:
        fd = os.path.join(d2, folder)
        toks = [f for f in os.listdir(fd) if f.startswith(prefix)] if os.path.isdir(fd) else []
        if toks:
            ok.append('%s 已配置（%d 个）' % (label, len(toks)))
        else:
            bad.append('%s 未配置 —— 拉数据会失败，须在本机单独配置' % label)
        print('  %-18s: %s' % (label, '已配置 %d 个' % len(toks) if toks else '❌ 未配置'))

# ---- 6. 科学计算依赖 ---------------------
blank()
print('[6] 科学计算依赖')
try:
    import numpy   # noqa: E402
    import scipy   # noqa: E402
    ok.append('numpy %s / scipy %s' % (numpy.__version__, scipy.__version__))
    print('  %-18s: numpy %s / scipy %s' % ('numpy + scipy', numpy.__version__, scipy.__version__))
except ImportError as e:
    bad.append('当前解释器缺依赖（%s）—— 换一个装有 numpy/scipy 的解释器' % e)
    print('  %-18s: ❌ %s' % ('numpy + scipy', e))

# ---- 结论 ------------------------------
blank()
print('=' * 74)
print('结论')
print('=' * 74)
if bad:
    print('❌ %d 项需要修：' % len(bad))
    for i, b in enumerate(bad, 1):
        print('  %d. %s' % (i, b))
else:
    print('✅ 全部通过')
if warn:
    print()
    print('⚠ %d 项提醒：' % len(warn))
    for w in warn:
        print('  - %s' % w)
print('\n通过 %d 项 · 待修 %d 项 · 提醒 %d 项' % (len(ok), len(bad), len(warn)))
sys.exit(1 if bad else 0)
