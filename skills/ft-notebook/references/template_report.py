# -*- coding: utf-8 -*-
"""
ft-notebook 冒烟探针 — 验证当前 API 可跑、参数名未变
=========================================================
来源: skill ft-notebook | 基于 ft2/notebook（版本以 notebook/ 源码为准）

★ 这是"探针"，不是排版骨架：
  - 它只保证「这些 API 还能跑通、参数名没变」，不保证报告好看。
  - 不要整段复制去生成新报告。报告怎么组织看 SKILL.md §0/§3/§5；
    "够不够优雅"用 references/check_report.py 检查。

用法: 直接运行；产物落到系统临时目录 ft2_skill_output/（技能包内不留产物）

探针清单（2 个 —— 只覆盖结构固定的规范场景）:
  A  template_backtest_report   ★ 回测报告 —— 走 AccountAnalyzer，本函数只演示 header/footer 扩展
  B  template_factor_report     因子/特征分析报告（原生手搭）

> 为什么只有 2 个：可跑验证只值得用在"结构固定"的场景上。
>   探索实验报告（多轮 Δ 对比）· Grid 堆叠 · 图表选型 · 渲染规则属"技法"，
>   灵活多变 ⇒ 以 SKILL.md 的文字描述 + check_report.py 为准，不固化进代码。

通用铁律:
  1. nb.base_dir = OUTPUT_DIR 必须设，否则输出落到 os.getcwd()
  2. 图表键名是 'xAxis' 不是 'x'
  3. 数据含 NaN 要转 None（否则图表空白 / JSON.parse 报错）
  4. perf 图传原始资产值（1.0→1.15），不是收益率
  5. 热力默认配色不要覆盖；用户明确要求 A 股涨跌色时才用 ['#4caf50', '#fff', '#f44336']
"""
import sys, os, tempfile
sys.path.insert(0, r'D:\01-Doc\Quant\ft2')

from notebook import Notebook

# ── 配置区 ──
# [调整] 2026-09-21 产物移出技能包：技能目录按镜像同步，不能夹带运行残留
OUTPUT_DIR = os.path.join(tempfile.gettempdir(), 'ft2_skill_output')
os.makedirs(OUTPUT_DIR, exist_ok=True)


def _clean(series):
    """NaN/Inf → None，图表数据必备清洗。"""
    import math
    return [None if (v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))) else v
            for v in series]


# ══════════════════════════════════════════════════════════════
# 模板 A — 回测报告（★ 规范：走账户分析类，不要手搭章节）
# ══════════════════════════════════════════════════════════════
def template_backtest_report(analyzer, title="策略回测报告",
                             strategy_md=None, notes_md=None):
    """回测报告 —— 规范做法 = `AccountAnalyzer.to_notebook()` 自动出章节。

    ★ **不要手搭回测报告章节**：analyzer 自动产出的是规范结构
      （基础信息 → 策略 vs 基准对比表〔含 5 个超额指标〕 → 交易指标 /
       perf 净值图 / 交易记录 9 列），手搭必然缺项、口径也不一致。
      本函数只演示唯一该做的事 —— 在标准报告上加两段自述。

    ★ **也不要在 header 重复 KPI**（年化 / 夏普 / 回撤…）：
      「指标分析」段已自动生成全套指标，再放一遍是纯冗余。
      顶部该回答的是「**这是什么策略**」—— 表达式 / 闸门 / 费率 / 样本区间。

    analyzer:    AccountAnalyzer 实例，两种构造路径
        AccountAnalyzer(account=engine.account)          # full 回测，指标最全
        AccountAnalyzer(daily_assets={date: nav, ...})   # 净值模式，仅资产类指标
    strategy_md: str 可选，策略自述（markdown）→ 置于报告顶部
    notes_md:    str 可选，补充说明 / 归因 → 置于报告尾部

    返回: str 输出 HTML 路径

    结构规范详见 skill ft2-backtest §5.3 / §5.4。
    """
    def _header(nb):
        if strategy_md:
            nb.markdown(strategy_md)

    def _footer(nb):
        if notes_md:
            with nb.section("补充说明"):
                nb.markdown(notes_md)

    return analyzer.to_notebook(
        title,
        header=_header if strategy_md else None,
        footer=_footer if notes_md else None,
        base_dir=OUTPUT_DIR)


# ══════════════════════════════════════════════════════════════
# 模板 B — 因子 / 特征分析报告（原生手搭）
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


if __name__ == '__main__':
    # 冒烟 1：空报告 —— 验证 ft2/notebook 环境与输出路径
    nb = Notebook("冒烟测试")
    nb.base_dir = OUTPUT_DIR
    with nb.section("一、环境校验"):
        nb.markdown("如果你能看到这张卡片，说明 ft2/notebook 环境与输出路径均正常。")
        nb.metrics({'状态': 'OK', '输出目录': OUTPUT_DIR})
    print(nb.export_html())

    # 冒烟 2：模板 A —— 用「净值模式」构造 analyzer（免跑回测），验证账户分析类输出
    import datetime as _dt
    import random as _rnd
    from core.analyzer import AccountAnalyzer
    _rng = _rnd.Random(42)
    _nav, _d, _v = {}, _dt.date(2024, 1, 2), 1_000_000.0
    while len(_nav) < 250:
        if _d.weekday() < 5:
            _v *= 1 + _rng.gauss(0.0004, 0.012)
            _nav[_d] = _v
        _d += _dt.timedelta(days=1)
    print(template_backtest_report(
        AccountAnalyzer(daily_assets=_nav),
        "冒烟-回测报告（账户分析类）",
        strategy_md="## 策略自述\n- 标的：合成净值（净值模式，免跑回测）\n"
                    "- 样本：250 交易日\n"
                    "- 说明：指标由 `AccountAnalyzer` 自动生成，本段只回答「这是什么策略」",
        notes_md="本报告三段结构由 `AccountAnalyzer.to_notebook()` 自动生成，此处只追加了顶部自述与本节。"))
