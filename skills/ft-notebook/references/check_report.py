# -*- coding: utf-8 -*-
"""ft-notebook 报告质检 —— 把"版面优雅"变成可执行检查。

用法：
    python check_report.py <report.html> [--scenario auto|explore|backtest]
    python check_report.py <report.json> [--scenario auto]     # nb.to_dict() 产物

退出码：0 = 无 ERROR（WARN/INFO 不影响）；1 = 有 ERROR；2 = 输入/解析失败。

检查基于 HTML <head> 里的 JSON-LD（notebook-data），只看结构，不猜渲染：
  ERROR  顶层 children 为空 / 图表 series 含 NaN、Infinity
  WARN   （explore）首屏无 metrics 或 KPI < 3；全篇无 chart（≤3 张表的短报告豁免）；
         section 数不在 4~6；数值表 ≥3 列无 heatmap；表 ≥6 列无 freeze；
         有图的 section 图前没有解读
  INFO   heatmap.colors 偏离默认三色（用户未要求时不应覆盖）

--scenario auto（默认）按「指标分析 / 收益走势图 / 交易记录」自动识别回测报告；
backtest 跳过首屏 KPI / 图表 / 解读三项（框架自动生成的结构不适用），只保留 ERROR 与配色提示。

依赖：仅标准库。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys

DEFAULT_COLORS = ['#2196f3', '#fff', '#f44336']
TEXT_TYPES = {'markdown', 'text', 'title', 'code'}
CHART_TYPES = {'chart', 'chartg', 'pyecharts'}


class Finding:
    __slots__ = ('level', 'path', 'message')

    def __init__(self, level: str, path: str, message: str):
        self.level = level
        self.path = path
        self.message = message

    def __str__(self) -> str:
        loc = f' @ {self.path}' if self.path else ''
        return f'[{self.level}] {self.message}{loc}'


def load_json_ld(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        raw = f.read()
    if path.lower().endswith('.json'):
        data = json.loads(raw)
        return data if isinstance(data, dict) else {'children': data}
    m = re.search(
        r'<script[^>]*id=["\']notebook-data["\'][^>]*>(.*?)</script>',
        raw, re.S | re.I)
    if not m:
        raise ValueError('HTML 里找不到 <script id="notebook-data">')
    return json.loads(m.group(1))


def _cell_type(cell: dict) -> str:
    return str(cell.get('type') or '')


def _section_title(cell: dict) -> str:
    return cell.get('title') or '(隐式)'


def _last_title(path: str) -> str:
    return path.split(' / ')[-1] if path else ''


# 这些 section 多为纯文本记录，不做 heatmap/freeze 建议
SKIP_TABLE_SECTIONS = ('交易记录', '明细', '原始', '附录', '持仓', '成交', '日志')


def detect_scenario(data: dict) -> str:
    """自动判定报告场景：回测报告 vs 探索报告。

    判据：出现「指标分析 / 收益走势图 / 交易记录」这组框架自动生成的章节 → backtest。
    """
    titles = []

    def walk(node):
        if isinstance(node, dict):
            if _cell_type(node) == 'section' and node.get('title'):
                titles.append(str(node['title']))
            for ch in (node.get('children') or []):
                walk(ch)
        elif isinstance(node, list):
            for ch in node:
                walk(ch)

    walk(data.get('children') or [])
    joined = '|'.join(titles)
    if '收益走势图' in joined and ('指标分析' in joined or '交易记录' in joined):
        return 'backtest'
    title = str(data.get('title') or '')
    if '回测' in title and ('报告' in title or '策略' in title):
        return 'backtest'
    return 'explore'


def _iter_sections(children):
    for c in children:
        if _cell_type(c) == 'section':
            yield c


def _direct_cells(section: dict):
    return [c for c in section.get('children', []) if _cell_type(c) != 'section']


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _chart_options(cell: dict) -> dict:
    content = cell.get('content') or {}
    if isinstance(content, dict):
        return content.get('charts') or {}
    return {}


def _walk_charts(node, path=''):
    """递归找出所有图表 cell。"""
    if isinstance(node, dict):
        if _cell_type(node) in CHART_TYPES:
            yield node, path
        child_path = path
        if _cell_type(node) == 'section':
            title = _section_title(node)
            child_path = f'{path} / {title}' if path else title
        for ch in (node.get('children') or []):
            yield from _walk_charts(ch, child_path)
    elif isinstance(node, list):
        for ch in node:
            yield from _walk_charts(ch, path)


def _walk_tables(node, path=''):
    if isinstance(node, dict):
        if _cell_type(node) == 'table':
            yield node, path
        child_path = path
        if _cell_type(node) == 'section':
            title = _section_title(node)
            child_path = f'{path} / {title}' if path else title
        for ch in (node.get('children') or []):
            yield from _walk_tables(ch, child_path)
    elif isinstance(node, list):
        for ch in node:
            yield from _walk_tables(ch, path)


def _has_bad_number(v) -> bool:
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return True
    if isinstance(v, str) and v.strip().lower() in {'nan', 'infinity', '-infinity', '+infinity'}:
        return True
    return False


def check_chart_numbers(cell: dict, path: str):
    opts = _chart_options(cell)
    for series in (opts.get('series') or []):
        if not isinstance(series, dict):
            continue
        for v in (series.get('data') or []):
            if _has_bad_number(v):
                yield Finding('ERROR', path, '图表 series 含 NaN/Infinity（前端会静默失败）')
                return
            if isinstance(v, (list, tuple)):
                for item in v:
                    if _has_bad_number(item):
                        yield Finding('ERROR', path, '图表 series 含 NaN/Infinity（前端会静默失败）')
                        return


def _column_fields(cols) -> list:
    out = []
    for c in cols or []:
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, dict) and c.get('field'):
            out.append(c['field'])
    return out


def check_table(cell: dict, path: str, scenario: str = 'explore'):
    opts = cell.get('options') or {}
    cols = opts.get('columns') or []
    rows = cell.get('content') or []
    fields = _column_fields(cols)
    n_cols = len(fields) if fields else (len(rows[0]) if isinstance(rows, list) and rows and isinstance(rows[0], dict) else 0)
    # 数值列：只在"显示的列"里判断，避免把隐藏字段算进来
    allowed = set(fields) if fields else None
    numeric_cols = set()
    for row in (rows[:20] if isinstance(rows, list) else []):
        if not isinstance(row, dict):
            continue
        for k, v in row.items():
            if allowed is not None and k not in allowed:
                continue
            if _is_number(v):
                numeric_cols.add(k)
    if scenario == 'explore' and not any(k in _last_title(path) for k in SKIP_TABLE_SECTIONS):
        if n_cols >= 3 and len(numeric_cols) >= 3 and not opts.get('heatmap'):
            yield Finding('WARN', path, f'表 {n_cols} 列含 {len(numeric_cols)} 个数值列，但没有 heatmap')
        if n_cols >= 6 and not opts.get('freeze'):
            yield Finding('WARN', path, f'表 {n_cols} 列，但没有 freeze（左侧标识列会滚走）')
    hm = opts.get('heatmap') or {}
    colors = hm.get('colors')
    if colors:
        norm = [str(c).lower() for c in colors]
        if norm != [c.lower() for c in DEFAULT_COLORS]:
            yield Finding('INFO', path, f'heatmap 用了自定义配色 {colors}（默认应为蓝→白→红）')


def check_report(data: dict, scenario: str = 'auto'):
    findings = []
    if scenario == 'auto':
        scenario = detect_scenario(data)
    children = data.get('children') or []
    if not children:
        findings.append(Finding('ERROR', '', '顶层 children 为空'))
        return findings

    sections = list(_iter_sections(children))
    top_cells = [c for c in children if _cell_type(c) != 'section']
    if not sections and not top_cells:
        findings.append(Finding('ERROR', '', '没有任何 section 或 cell'))
        return findings

    # 图表坏值（两场景都查）
    for cell, path in _walk_charts(children, ''):
        findings.extend(check_chart_numbers(cell, path))

    # 配色（两场景都查）；heatmap/freeze 建议只在 explore 场景给
    for cell, path in _walk_tables(children, ''):
        findings.extend(list(check_table(cell, path, scenario)))

    if scenario == 'backtest':
        return findings

    # ---- explore 场景 ----
    n_sections = len(sections)
    if not (4 <= n_sections <= 6):
        findings.append(Finding('WARN', '', f'一级 section {n_sections} 个（建议 4~6 个）'))

    first = sections[0] if sections else None
    if first is not None:
        kpi = 0
        for c in _direct_cells(first):
            if _cell_type(c) == 'metrics':
                content = c.get('content') or []
                kpi += len(content) if isinstance(content, (list, dict)) else 0
        if kpi < 3:
            findings.append(Finding('WARN', _section_title(first), f'首屏 KPI 只有 {kpi} 个（建议 3~5 个 metrics）'))

    charts = list(_walk_charts(children, ''))
    tables = list(_walk_tables(children, ''))
    # 豁免：纯表格短报告（≤3 张表）允许无图
    if not charts and len(tables) > 3:
        findings.append(Finding('WARN', '', '全篇没有 chart（时序/分布/对比类报告至少应有 1 张图）'))

    for sec in sections:
        cells = _direct_cells(sec)
        first_chart = None
        for idx, c in enumerate(cells):
            if _cell_type(c) in CHART_TYPES:
                first_chart = idx
                break
        if first_chart is None:
            continue
        if not any(_cell_type(c) in {'markdown', 'text'} for c in cells[:first_chart]):
            findings.append(Finding('WARN', _section_title(sec), '图表前没有 markdown 解读（解读应先于图表）'))

    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description='ft-notebook 报告版面质检')
    ap.add_argument('path', help='报告 HTML 或 nb.to_dict() 的 JSON')
    ap.add_argument('--scenario', choices=['auto', 'explore', 'backtest'], default='auto',
                    help='auto=自动判定（默认）；explore=探索报告；backtest=回测报告')
    ap.add_argument('--strict', action='store_true', help='把 WARN 也当作失败（退出码 1）')
    args = ap.parse_args()

    try:
        data = load_json_ld(args.path)
    except Exception as e:  # noqa: BLE001
        print(f'[ERROR] 读取/解析失败：{e}')
        return 2

    findings = check_report(data, args.scenario)
    resolved = args.scenario if args.scenario != 'auto' else detect_scenario(data)
    errors = [f for f in findings if f.level == 'ERROR']
    warns = [f for f in findings if f.level == 'WARN']
    infos = [f for f in findings if f.level == 'INFO']

    print(f'报告：{data.get("title", "(无标题)")}  场景：{resolved}' + ('（自动判定）' if args.scenario == 'auto' else ''))
    if not findings:
        print('✅ 未发现问题')
    for f in errors + warns + infos:
        print(f)

    print(f'\n汇总：ERROR {len(errors)} · WARN {len(warns)} · INFO {len(infos)}')
    if errors:
        return 1
    if args.strict and warns:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
