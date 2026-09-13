# -*- coding: utf-8 -*-
"""
notebook-report 参考模板 — 三套可跑骨架（改配置区即可用）
=========================================================
来源: skill notebook-report | 基于 ft2/notebook v2.3.0
用法: 复制需要的模板函数 → 改 OUTPUT_DIR / 数据 → 跑 → 拿 HTML

通用铁律:
  1. nb.base_dir = OUTPUT_DIR 必须设，否则输出落到 os.getcwd()
  2. 图表键名是 'xAxis' 不是 'x'
  3. 数据含 NaN 要转 None（否则图表空白 / JSON.parse 报错）
  4. perf 图传原始资产值（1.0→1.15），不是收益率
  5. A 股热力图配色: ['#4caf50', '#fff', '#f44336']（跌绿涨红）
"""
import sys, os
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from notebook import Notebook

# ── 配置区 ──
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output')
os.makedirs(OUTPUT_DIR, exist_ok=True)


def _clean(series):
    """NaN/Inf → None，图表数据必备清洗。"""
    import math
    return [None if (v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))) else v
            for v in series]


# ══════════════════════════════════════════════════════════════
# 模板 A — 因子 / 特征分析报告
# ══════════════════════════════════════════════════════════════
def template_factor_report(dates, ic_series, ic_stats, group_df, monthly_dict, detail_df):
    """因子/特征分析报告。

    dates:        List[str] 日期
    ic_series:   List[float] IC 序列
    ic_stats:    Dict  {'IC均值':..,'IC标准差':..,'IR':..,'IC>0占比':..}
    group_df:    DataFrame 分组收益（列: group, return, count）
    monthly_dict Dict  月度 {年: {月: v}}
    detail_df:   DataFrame 明细
    """
    nb = Notebook("因子分析报告")
    nb.base_dir = OUTPUT_DIR

    # 一、核心指标
    with nb.section("一、核心指标"):
        nb.metrics(ic_stats, title="IC 统计")

    # 二、IC 表现
    with nb.section("二、IC 表现"):
        nb.chart('bar', {
            'xAxis': dates,
            'series': [{'name': 'IC', 'data': _clean(ic_series)}]
        }, title='IC 序列', height='200px')
        nb.chart('heatmap', monthly_dict, title='月度 IC', height='300px')

    # 三、分组收益
    with nb.section("三、分组收益"):
        nb.table(group_df, columns=['group', 'return', 'count'],
                 freeze={'left': 1},
                 heatmap={'start': 2, 'axis': 'column'},
                 page=False)

    # 四、明细（默认折叠）
    with nb.section("四、明细", collapsed=True):
        nb.table(detail_df, page={'size': 20})

    return nb.export_html()


# ══════════════════════════════════════════════════════════════
# 模板 B — 回测报告
# ══════════════════════════════════════════════════════════════
def template_backtest_report(dates, nav, bench, drawdown, monthly_ret,
                             risk_stats, trade_stats, trades_df):
    """回测报告。

    nav / bench:  List[float] **原始资产值**（非收益率，perf 图要求）
    drawdown:     List[float] 回撤序列
    monthly_ret:  Dict 月度收益
    risk_stats:   Dict 风险指标
    trade_stats:  Dict 交易统计
    trades_df:    DataFrame 成交明细
    """
    nb = Notebook("策略回测报告")
    nb.base_dir = OUTPUT_DIR

    # 一、核心指标
    with nb.section("一、核心指标"):
        nb.metrics({
            '总收益率': '45.2%', '年化收益': '18.5%',
            '夏普比率': '1.85', '最大回撤': '-12.5%', '卡玛比率': '1.48',
        }, title="核心指标")

    # 二、收益分析
    with nb.section("二、收益分析"):
        nb.chart('perf', {
            'xAxis': dates,
            'series': [
                {'name': '策略', 'data': _clean(nav)},
                {'name': '基准', 'data': _clean(bench)},
            ]
        }, title='业绩全景', height='400px', series_opts={'is_smooth': True})
        nb.chart('bar', monthly_ret, title='月度收益', height='200px')

    # 三、风险分析（含二级 section）
    with nb.section("三、风险分析"):
        nb.metrics(risk_stats, title='风险指标')
        nb.chart('area', {
            'xAxis': dates,
            'series': [{'name': '回撤', 'data': _clean(drawdown)}]
        }, title='回撤序列', height='250px')

        with nb.section("VaR 分析"):        # 二级 section
            nb.metrics({'VaR(95%)': '-2.1%', 'CVaR(95%)': '-3.4%'})

    # 四、交易分析
    with nb.section("四、交易分析"):
        nb.metrics(trade_stats, title='交易统计')

    # 五、交易明细（默认折叠）
    with nb.section("五、交易明细", collapsed=True):
        nb.table(trades_df, page={'size': 20})

    return nb.export_html()


# ══════════════════════════════════════════════════════════════
# 模板 C — 探索实验报告（多轮 Δ 对比，AI_tez 场景）
# ══════════════════════════════════════════════════════════════
def template_explore_report(round_no, overview, delta_rows, directions,
                            attribution_md, next_hyp_md, raw_df=None):
    """探索实验报告 —— 灵魂是第二章 Δ 对比表。

    round_no:       int/str 轮次
    overview:       Dict  {'冠军':..,'最佳IC':..,'SR':..,'MDD':..}
    delta_rows:     List[Dict] [{'指标':..,'本轮':..,'上一轮':..,'Δ':..,'证据':..}] ★ 强制
    directions:     List[Dict] [{'title':..,'chart_type':..,'data':..,'note_md':..}]
    attribution_md: str  归因 markdown（贡献/过拟合/证伪）
    next_hyp_md:    str  下一步假设 H_{n+1}（P0/P1/P2）
    raw_df:         DataFrame 原始输出（可选，折叠）
    """
    nb = Notebook(f"exp{round_no} 探索报告")
    nb.base_dir = OUTPUT_DIR

    # 一、本轮总览
    with nb.section("一、本轮总览"):
        nb.metrics(overview, title="核心结果")

    # 二、与上一轮对比 ★ 强制章节，不许省略
    with nb.section("二、与上一轮对比"):
        nb.markdown(
            "**Δ 对照**：必须引用上一轮的具体数字，不许写「感觉变好了」。\n\n"
            "若关键指标（IC/SR）由正翻负或 MDD 恶化 >20%，需在报告中显式标红并说明。"
        )
        nb.table(delta_rows, columns=['指标', '本轮', '上一轮', 'Δ', '证据'],
                 freeze={'left': 1},
                 heatmap={'start': 2, 'end': -1, 'axis': 'column'},
                 page=False)

    # 三、分方向结果（每个方向一个二级 section）
    with nb.section("三、分方向结果"):
        for d in directions:
            with nb.section(d['title']):
                if d.get('note_md'):
                    nb.markdown(d['note_md'])
                nb.chart(d['chart_type'], d['data'],
                         title=d.get('chart_title', d['title']),
                         height=d.get('height', '300px'))

    # 四、归因与负面结论
    with nb.section("四、归因与负面结论"):
        nb.markdown(attribution_md)

    # 五、下一步假设
    with nb.section("五、下一步假设"):
        nb.markdown(next_hyp_md)

    # 六、原始输出（默认折叠）
    if raw_df is not None:
        with nb.section("六、原始输出", collapsed=True):
            nb.table(raw_df, page={'size': 20})

    return nb.export_html()


# ══════════════════════════════════════════════════════════════
# 模板 D — Grid 堆叠（同时间轴多指标）
# ══════════════════════════════════════════════════════════════
def template_grid(dates, nav_data, pos_data, sig_data):
    """净值 + 仓位 + 信号 纵向堆叠，共享 xAxis + datazoom 联动。"""
    nb = Notebook("策略综合分析")
    nb.base_dir = OUTPUT_DIR

    nb.chartg('line', {'xAxis': dates, 'series': [{'name': '净值', 'data': _clean(nav_data)}]}, height=300)
    nb.chartg('bar',  {'xAxis': dates, 'series': [{'name': '仓位', 'data': _clean(pos_data)}]}, height=150)
    nb.chartg('line', {'xAxis': dates, 'series': [{'name': '信号', 'data': _clean(sig_data)}]}, height=100)
    nb.divider()   # ★ 触发合并；总高 = 550 + 30×2 + 28×3 = 694px

    return nb.export_html()


if __name__ == '__main__':
    # 冒烟测试：跑一个空报告验证环境可用
    nb = Notebook("冒烟测试")
    nb.base_dir = OUTPUT_DIR
    with nb.section("一、环境校验"):
        nb.markdown("如果你能看到这张卡片，说明 ft2/notebook 环境与输出路径均正常。")
        nb.metrics({'状态': 'OK', '输出目录': OUTPUT_DIR})
    print(nb.export_html())
