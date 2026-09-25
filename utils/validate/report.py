# -*- coding: utf-8 -*-
"""
ft2/utils/validate/report.py — 检验报告的统一结构与产出
================================================================================

**定位**：把若干检查项的结果汇总成一份**规范化报告**，强制包含
          "判定所必需的最小信息集"，避免出现"结论说了但无法复核"的情况。

**强制报告三件套（缺一项即视为报告不完整）**
    ① 样本量    —— 这条结论建立在多少观测上
    ② 检验次数  —— 在多少候选/组合上做的选择（决定多重比较校正强度）
    ③ 临界值依据 —— 判定用的阈值从哪来（教科书 / 自校准 / 领域约定）

**三态可分辨（项目铁律）**
    PASS        检查通过
    FAIL        检查不通过
    UNDECIDABLE 数据不足以判定 —— **不等于通过**
    禁止把 UNDECIDABLE 静默当成 PASS（这是"缺陷隐身器"的典型形态）

**用法**
    from utils.validate import report
    rep = report.Report('方案B 修正版', context={'panel': '31 SW L1', 'span': '2019-2026'})
    rep.add(check_sample_adequacy(...))
    rep.add(check_multiple_comparison(...))
    rep.finalize(t_crit_used=2.233, t_crit_source='placebo 95%分位')
    rep.print()
    rep.to_json('output/report.json')
"""
import json
import os
import datetime as _dt

__all__ = ['Report', 'CheckResult', 'to_check_result']

_PASS, _FAIL, _UNDEC = 'PASS', 'FAIL', 'UNDECIDABLE'


class CheckResult:
    """单项检查结果（把 statistics.py 的 dict 包装成对象，便于携带元信息）"""

    def __init__(self, name, passed, metrics=None, message='',
                 warnings=None, undecidable=False):
        self.name = str(name)
        self.passed = bool(passed) and not undecidable
        self.undecidable = bool(undecidable)
        self.metrics = dict(metrics or {})
        self.message = str(message)
        self.warnings = list(warnings or [])

    @property
    def status(self):
        if self.undecidable:
            return _UNDEC
        return _PASS if self.passed else _FAIL

    def to_dict(self):
        return {'name': self.name, 'status': self.status,
                'passed': self.passed, 'undecidable': self.undecidable,
                'message': self.message, 'warnings': self.warnings,
                'metrics': self.metrics}


def to_check_result(obj, name=None):
    """把 statistics.py 的返回 dict（或已有 CheckResult）转成 CheckResult"""
    if isinstance(obj, CheckResult):
        return obj
    if not isinstance(obj, dict):
        raise TypeError(f'无法转换为 CheckResult: {type(obj)}')
    return CheckResult(
        name=name or obj.get('name', 'unnamed'),
        passed=obj.get('passed', False),
        metrics=obj.get('metrics', {}),
        message=obj.get('message', ''),
        warnings=obj.get('warnings', []),
        undecidable=obj.get('undecidable', False),
    )


class Report:
    """一份规范化检验报告"""

    def __init__(self, title, context=None):
        self.title = str(title)
        self.context = dict(context or {})
        self.checks = []
        self.t_crit_used = None
        self.t_crit_source = None
        self.created = _dt.datetime.now().isoformat(timespec='seconds')
        self._finalized = False

    # ── 组装 ──

    def add(self, result, name=None):
        """加入一项检查结果（接受 dict 或 CheckResult）"""
        self.checks.append(to_check_result(result, name=name))
        return self

    def extend(self, results):
        for r in (results or []):
            self.add(r)
        return self

    def finalize(self, t_crit_used=None, t_crit_source=None):
        """定稿：确认临界值依据已声明"""
        self.t_crit_used = t_crit_used
        self.t_crit_source = t_crit_source or (
            '未声明' if t_crit_used is not None else None)
        self._finalized = True
        return self

    # ── 状态 ──

    @property
    def n_total(self):
        return len(self.checks)

    @property
    def n_pass(self):
        return sum(1 for c in self.checks if c.status == _PASS)

    @property
    def n_fail(self):
        return sum(1 for c in self.checks if c.status == _FAIL)

    @property
    def n_undecidable(self):
        return sum(1 for c in self.checks if c.status == _UNDEC)

    @property
    def verdict(self):
        """整份报告的判定。

        [纪律] UNDECIDABLE 视为**未通过**，而非通过。
              只有全部 PASS 才给 PASS；任一 FAIL 给 FAIL；
              无 FAIL 但有 UNDECIDABLE 给 INCOMPLETE。
        """
        if not self.checks:
            return 'EMPTY'
        if self.n_fail:
            return 'FAIL'
        if self.n_undecidable:
            return 'INCOMPLETE'
        return 'PASS'

    @property
    def warnings_all(self):
        return [w for c in self.checks for w in c.warnings]

    def missing_required(self):
        """检查"强制报告三件套"是否齐备 —— 缺一项即报告不完整。

        判定依据（自动推断，若推不出则要求显式声明）：
          ① 样本量    —— 任一检查的 metrics 含 usable_days / n / n_periods
          ② 检验次数  —— 任一检查的 metrics 含 n_tests
          ③ 临界值依据 —— t_crit_used 与 t_crit_source 均已声明
        """
        miss = []
        has_n = any(any(k in c.metrics for k in
                        ('usable_days', 'n', 'n_periods', 'n_sim', 'n_tests'))
                    for c in self.checks)
        if not has_n:
            miss.append('样本量（无任何检查报告观测数量）')
        has_tests = any('n_tests' in c.metrics for c in self.checks)
        if not has_tests:
            miss.append('检验次数（未做多重比较统计，无法判断族错误率）')
        if self.t_crit_used is None:
            miss.append('临界值依据（未声明判定阈值及其来源）')
        elif not self.t_crit_source or self.t_crit_source == '未声明':
            miss.append('临界值来源（有阈值但未说明从何而来）')
        return miss

    # ── 输出 ──

    def to_dict(self):
        return {
            'title': self.title, 'created': self.created,
            'context': self.context,
            'verdict': self.verdict,
            'summary': {'n_total': self.n_total, 'n_pass': self.n_pass,
                        'n_fail': self.n_fail, 'n_undecidable': self.n_undecidable},
            'critical_value': {'used': self.t_crit_used,
                               'source': self.t_crit_source},
            'missing_required': self.missing_required(),
            'checks': [c.to_dict() for c in self.checks],
            'warnings': self.warnings_all,
        }

    def to_json(self, path):
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2,
                      default=str)
        return path

    def print(self, verbose=True):
        W = 88
        print('=' * W)
        print(f'检验报告 — {self.title}')
        print('=' * W)
        if self.context:
            for k, v in self.context.items():
                print(f'  {k}: {v}')
            print('-' * W)
        for c in self.checks:
            mark = {_PASS: '[PASS]', _FAIL: '[FAIL]', _UNDEC: '[UNDEC]'}[c.status]
            print(f'  {mark} {c.message}')
            if verbose and c.warnings:
                for w in c.warnings:
                    print(f'         ⚠ {w}')
        print('-' * W)
        print(f'  汇总: {self.n_total} 项 —— '
              f'PASS {self.n_pass} / FAIL {self.n_fail} / '
              f'UNDECIDABLE {self.n_undecidable}')
        if self.t_crit_used is not None:
            print(f'  判定临界值: {self.t_crit_used}  (来源: {self.t_crit_source})')
        else:
            print('  判定临界值: 未声明')
        miss = self.missing_required()
        if miss:
            print('  ⚠ 强制报告项缺失:')
            for m in miss:
                print(f'      - {m}')
        print('-' * W)
        v = self.verdict
        tag = {'PASS': '✅ 通过', 'FAIL': '❌ 未通过',
               'INCOMPLETE': '⚠️ 不完整（存在无法判定项，不得视为通过）',
               'EMPTY': '⚠️ 无检查项'}.get(v, v)
        print(f'  报告结论: {tag}')
        print('=' * W)
        return self

    def assert_passed(self, allow_undecidable=False):
        """供自动化脚本使用的断言式接口。

        [纪律] 默认**不允许** UNDECIDABLE 通过。
        """
        v = self.verdict
        if v == 'PASS':
            return True
        if v == 'INCOMPLETE' and allow_undecidable:
            return True
        raise AssertionError(
            f'检验未通过（{v}）：{self.n_fail} 项 FAIL，'
            f'{self.n_undecidable} 项 UNDECIDABLE')
