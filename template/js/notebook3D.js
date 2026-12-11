/**
 * Notebook Vue3 - Vue 3 组合式 API 版本的 Notebook 应用逻辑
 * 组件模式 + Composable 复用逻辑
 *
 * ═══════════════════════════════════════════════════════════════════════════
 * 图表附加功能总表（toolbar 按钮 + 交互增强）
 * ═══════════════════════════════════════════════════════════════════════════
 * | 组件         | 适用类型        | 按钮 | 功能                       | 备注                       |
 * |--------------|-----------------|------|----------------------------|----------------------------|
 * | GenericChart | line/area       | %    | 区间收益                   | 相对可见区间起点的累计收益% |
 * |              |                 | log  | 对数尺度                   | 只改 y 轴（原生 log 轴）    |
 * |              |                 |      |                            | 与 % 独立，可叠加(2026-09-18)|
 * |              | bar             | V    | 显示数值标签               |                            |
 * |              | scatter         | 名   | 显示名称标签               | 仅数据含 name 时显示按钮    |
 * |              | line/bar/area/  | ⇄    | 滚动轴 dataZoom            | slider+inside 双模式       |
 * |              | scatter/kline   |      |                            |                            |
 * | PieChart     | pie             | V/%  | 显示数值 / 显示百分比      | 可同时开启                 |
 * | HeatmapChart | heatmap         | V    | 显示数值                   | 另有缩放下拉框(slot)        |
 * | StackedChart | bar/area 堆叠   | 归   | 归一化                     | 转为占比%,轴固定0-100      |
 * |              |                 | V/%  | 显示数值 / 显示百分比      |                            |
 * | PerfChart    | perf 业绩全景   | log  | 对数刻度（第一面板）       | 仍为数据变换（待改造）      |
 * |              |                 |      |                            | 收益/回撤随可见区间自动定基 |
 * | GridChart    | grid 多子图     | %    | 区间收益（仅第一图）       | hasIntervalCompare 时显示； |
 * |              |                 | log  | 对数尺度（仅第一图）       | 只改第一子图 y 轴（原生）   |
 * |              |                 | ⇄    | 滚动轴                     | 联动全部子图               |
 * | 全部组件      | —               | ⛶    | 全屏切换                   | 全局ESC退出                |
 * ═══════════════════════════════════════════════════════════════════════════
 *
 * v2.1 — 2026-06-02
 *   新增: PerfChart 业绩全景组件(超额收益/回撤/图例联动/区间选择)
 *   重构: 全屏统一 chart-zoomed、按钮统一 tool-btn
 *   优化: 布局间距紧凑化
 * v2.2 — 2026-06-16
 *   重构: ChartToolbar 统一渲染组件，消除6处 toolbar 模板重复
 * v2.3 — 2026-07-22
 *   修复: PerfChart 日期输入框双向同步(@keydown.enter + dispatchAction)
 *   重构: 提取模块级函数 getColors/buildAreaStyle/lineSeries，消除多处重复
 *   清理: 删除 getColorsLocal 空转发、hasBenchmark 未使用 computed、scatter var 残留
 * v2.4 — 2026-09-11（A方案·收敛式重构，仅单文件内调整，CSS 类名/DOM id/按钮外观契约不变）
 *   收敛: useChart 支持 mode='raw' + onReady + getInstance，PerfChart/GridChart 接入
 *         → echarts.init 由 3 份变 1 份（生命周期/resize/主题监听统一）
 *   收敛: 数据层纯函数区（toNumeric/intervalReturns/toLog10Series/fmtOrigValue/
 *         readSliderZoom/calcCumulativeReturns/calcLogReturns/calcDrawdown/calcExcessReturns）
 *         → 原 %区间收益 / log 变换 / 1D 提取 / 滑块读取 的 2~4 份实现合并；序列长度守恒
 *   收敛: ChartFrame 统一卡片骨架（6 份模板 → 1 份）、按钮工厂 fsButton/toggleButton/
 *         pctLogButtons/zoomButton（5 份全屏按钮 → 1 份）
 *   修复: %模式 filter(NaN) 导致与 xAxis 索引错位；Grid 与 Generic 的 log 反解语义不一致
 *   修复: sanitizeHTML 的 DOMParser 缺失分支由 fail-open 改 fail-closed
 *   修复: GenericChart scatter "名"按钮 hasNames 判断恒真
 *   修复: PerfChart 统计面板改响应式 v-html（原 getElementById + innerHTML 手写 DOM）
 *   修正: PerfChart 的 log 由「切换收益口径 100·ln(v/base)」改为「只改第一面板 Y 轴尺度」
 *         （视觉坐标 log10(1+R/100)，轴标签与 tooltip 反解回收益率%，统计卡口径不再随之变化）
 *         至此 Generic / Grid / Perf 三处 log 语义统一：轴尺度变换，源数据口径不变
 *   修复: CellRenderer 折叠状态改组件本地状态（原 mutate prop cell.options.collapsed）
 *   清理: 删除 'collapsible' 死分支（后端 CellType 无此类型）
 *   调整: % 精度统一为 2 位小数（区间收益序列 4→2 位、stacked 占比标签 1→2 位、归一化数据 2 位）
 *         与 pie 的 {d}（ECharts 默认 2 位）对齐
 *   新增: % 转换的「基准诊断」提示（resolveBaseWarn / baseWarnText / showPctWarnToast）
 *         —— 用户拍板：不改行为、不阻断、不判断数据类型；仅当数学前提不成立
 *            （基准为 0 / null / 越界 / 负）时弹 Toast 提醒（复用现成 Toast，5s 自动关闭），
 *            是否采信、是否用滚动轴换区间由用户决定
 * v2.5 — 2026-09-18
 *   调整: 取消 % / log 互斥（GenericChart·GridChart）——用户拍板："各自独立的逻辑，应可同步触发"
 *         % = 数据口径（相对可见区间起点），log = 轴尺度，二者维度正交，可同时开启
 *         叠加口径 = 区间收益的对数尺度：视觉坐标 log10(1 + R/100)，轴/tooltip 反解回收益率%
 *         （数学上等于原数据 log10 尺度按可见起点垂直平移，但标签锚定"相对该区间的累计收益%"）
 *         新增 toLog10PctSeries（长度守恒，R ≤ -100% → null 断线）、fmtPctValue（% 格式化共用）；
 *         makeLogTooltipFormatter 增 isPct 参数（默认 false，原行为逐字不变）
 *   说明: log 的数据源由 rawSeries 改为 displaySeries —— 否则叠加时 log 会覆盖 % 的转换结果
 *
 * v2.6 — 2026-09-18（用户规范：**log 只改轴，不能改数据；影响数据的只有口径类按钮**）
 *   调整: log 归位为「只覆盖 yAxis」（GenericChart 与 GridChart 第一子图）——改用原生
 *         type:'log' + min:'dataMin'/max:'dataMax'。实测依据：不设 min/max 时原生 log 轴 auto 模式
 *         按 10 的幂取 extent（窄幅 1.00~1.20 仅占绘图区 7.0%、曲线贴底）；显式给则自适应到 88%。
 *         ⇒ **切换 log 不再改动任何一个数据点**（可断言），tooltip / 轴标签也不再需要"反解"
 *   删除: 「数据 log10 变换 + 反解」套件 6 个（硬删除，勿回退）：
 *         toLog10Value · toLog10Series · fmtOrigValue · logAxisFormatter
 *         · makeLogTooltipFormatter · toLog10PctSeries（同步移出 module.exports）
 *         迁移表：无等价替代——原先的调用/反解需求在新实现下消失（只需设置 yAxis.type）
 *   清理: GridChart 的 log 块原先还越界改 option.xAxis[0]（强制 category）→ 一并移除；
 *         删除只服务于 log 叠加口径的 firstGridPctApplied
 *   修复: GridChart 拖拽滚动轴时 % 的基准不更新 —— useIntervalCompare 漏传 onZoom，而
 *         intervalStart/intervalEnd 又不在 watch 列表里（实测拖到 40% 仍按全区间基准）；
 *         现传 updateChart 作 onZoom（与 GenericChart 一致），watch 去掉重复的 intervalCompare
 *   保留: pctToLogCoord / logCoordToPct / logCoordPctLabel / fmtPctValue —— PerfChart 的收益面板
 *         目前仍是数据变换（其「超额」为差值序列，同轴做 log 需另定规则），待按同一规范改造
 *   规范: 按钮四分类（本次核查确立）：**轴类**（𝒍𝒐𝒈：禁止改数据）· **口径类**（line/Grid 的 %、
 *         stacked 的 归、heatmap 的缩放乘数：改数据且须用户显式选择）· **视角类**（⇄ 滚动轴、
 *         PerfChart 区间选择：只改可见窗口）· **标签类**（V / 名 / pie 与 stacked 的 %：只改展示）
 *   基准: % 的基准按滚动位置取值（用户 2026-09-18 确认）—— 全部数据 ⇒ 第一个点；
 *         区间数据 ⇒ 起点前一根（baseIdx = startIdx-1），故左边缘≈0%（0 点在外半根 bar）
 *
 * v2.7 — 2026-11-19（类型识别：族判定取代 series[0]，彻底消除顺序依赖）
 *   修复: candlestick 分支把**所有** series 强转 type:'candlestick' —— 叠加的均线(1D)/
 *         散点([x,y]) 与 candlestick 解析器不匹配，被 ECharts **静默丢弃**（零抛错、
 *         零 console），表现为"K 线正常、叠加层无声消失"；现保留各 series 自身 type
 *         （{...s} 同时保住 symbol/symbolSize/stack 等 pyecharts 属性），并补齐该分支
 *         原先缺失的 legend / tooltip（实测补前 getOption().tooltip 为空 → 无悬浮提示）
 *   修复: line/bar/area 分支同样硬转 type —— Line.overlap(Bar) 柱子被画成折线、
 *         Line.overlap(Kline) 的 K 线被压成 1 个图元；类型混杂时改为逐系列保留类型
 *         + 逐系列样式分派（applySeriesStyleByType）
 *   重构: chart_type = series[0].type（首元素代表整图）→ chart_family（按类型集合定族，
 *         优先级 candlestick > bar > 纯 scatter > line/area）。顺序依赖由此消除：
 *         K 线不在首位也走 K 线分支；toolbar（% / log / V / 名 / ⇄）与 dataZoom 白名单
 *         同步按族判定（原先 K 线非首位会冒出 % 按钮，点了把 [开,收,低,高] 当数值算）
 *   新增: 类型识别三件套 —— resolveChartFamily（按集合定族）/ resolveSeriesType（type
 *         缺失时按形状兜底：≥4 元数组视为 K 线）/ checkSeriesShape（type↔形状矛盾的护栏，
 *         console + Toast，同一 code 只报一次）
 *   调整: ChartRenderer 入口分发改按类型集合（原先 series[0].type 决定 pie/heatmap）
 *   修复: **单类型路径也保留 payload 声明**（{...s} 取代 { name, type, data } 白名单）——
 *         原写法只搬 3 个字段，把 areaStyle / symbol / symbolSize / lineStyle / markLine
 *         全吞掉，而补偿语句 if (chartType === 'area') 依赖伪类型 'area'（pyecharts 侧
 *         area 只是 line + areastyle_opts，series.type 恒为 'line'）永不成立
 *         ⇒ nb.chart('area') 自 3C 起一直静默退化成折线。现面积填充恢复；
 *         同时删除 applySeriesStyleByType 与 line 分支里依赖 'area' 的不可达分支。
 *         仍由引擎覆盖（引擎独占）：smooth / showSymbol / bar 的 itemStyle 与 label。
 *            注：pyecharts 的 set_global_opts（轴 min/max/name、legend、tooltip）**仍未透传**，
 *            属 axle 层白名单重建问题，待 P1（composeOption）统一处理
 *   清理: 白名单重建的另两份副本 —— % 区间收益（displaySeries 重建，令面积图开 % 后填充
 *         消失）与 StackedChart（series map，令堆叠面积图一出生就没填充）同样改为 {...s}；
 *         并删除 CHART_AXIS_RULES.series.apply（零调用方的死方法，内含两条 'area' 不可达
 *         分支）与 StackedChart 里两处 'area' 死三元
 *   保持: 纯散点图的气泡/标签装饰抽为 decorateScatterSeries 后行为等价
 *
 * v2.8 — 2026-11-19（S1-a：轴/图例/tooltip 收敛到共享规则，**输出零变化**）
 *   收敛: 折线平滑默认值 —— 原先 5 处各自硬写 smooth:true，现收敛为 DEFAULT_LINE_SMOOTH
 *         + applyLineSmooth（payload 未声明时才补；以后调"要不要平滑"只改一处）
 *   收敛: StackedChart 的 xAxis / yAxis.scale / legend / tooltip 改用 CHART_AXIS_RULES
 *         （原为 4 处手写，改一次规则要改两遍）；legend.build 增加可选 {type} 参数以
 *         收编其 scroll/plain 分支，默认输出与原实现逐字段一致
 *   不动: grid（堆叠图 top 随图例条数 32/40 变，与通用 50 不同）；Pie / Heatmap / Perf /
 *         GenericChart 的 scatter 分支各自只有一份 option 组装、互不重复，抽出去只增间接
 *   验证: 9 类图（line/bar/area/scatter/堆叠柱/堆叠面积/K线叠加/Grid）导出取 getOption，
 *         改动前后**逐字段 diff 为空**；SSR 图元数与填充路径数完全一致
 *
 * v2.9 — 2026-11-19（S1-b：声明合并 composeOption，**行为按设计变化**）
 *   新增: composeOption / deepAssign / applyDefaults / buildOptionDefaults —— payload 声明做基线，
 *         引擎 patch 只覆盖必需项（type / data / grid / color / dataZoom），引擎默认
 *         （boundaryGap / yAxis.scale / legend 布局 / tooltip 形式）仅在**缺省**时补
 *   迁移: StackedChart 与 GenericChart（line-bar / scatter / candlestick 三分支）改走 composeOption
 *   效果: pyecharts 的 set_global_opts 终于生效 —— yAxis.min/max/name、xAxis.name、legend.top、
 *         tooltip.axisPointer.type（含 K 线想要的 cross）均可透传（验收断言 12/12 存活）
 *   修正: deepClone 不能用 JSON.parse(JSON.stringify(v)) —— 遇函数时 stringify 返回 undefined、
 *         parse 直接抛 "undefined is not valid JSON"（实测把散点图整张打挂），且对象内的回调
 *         （symbolSize / tooltip.formatter）会被静默丢弃；改为递归克隆：原始值与函数原样返回
 *   新增: composeOption 的 omitKeys —— 散点家族丢弃 payload 中 pyecharts 自动生成的 legend，
 *         保留"散点图无图例"的原设计（否则纯散点图会凭空多出图例）
 *   新增: useChart 的 buildOption 构建失败改为 console.error + window.__buildErrors 记录
 *         （原先异常从 nextTick 冒出，页面只表现为"容器空着、无有效报错"）
 *   验证: 9 类图 option 逐字段 diff 为空；SSR 图元/填充数一致；% 与 log 按钮回归通过；
 *         16 项合并语义单测 + 12 项声明存活断言全绿
 *   审核修正（2026-11-19，code review 后）：
 *     · % 区间收益只对 line 系列换算 —— 散点 [x,y] / K 线四元组被 toNumeric 取 v[1] 当数值算，
 *       坐标语义会被静默毁掉；基准与类目轴改取**首个 line 系列**（原取 rawSeries[0]，
 *       混合图首位是散点时会基准错位、类目轴变成 1/2/3）
 *     · checkSeriesShape 的 quad-shape 排除 scatter（四维散点在 ECharts 合法，原会误报
 *       "疑似漏写 type:'candlestick'"）；去重键由模块级单例改为 Set（原来同页 A 图报过
 *       之后，B 图的同类问题永不再报）
 *     · 散点图的 legend 丢弃加 isAutoLegend 判据：只有 pyecharts 自动生成（仅含 data）才丢，
 *       用户用 set_global_opts 显式配过 legend 则保留
 *     · 数据数组按引用共享（SHARED_KEYS）：避免 dataZoom 连续拖动时每帧全量深复制数据点
 *       （前提：本流程不改写数据数组；% 会另建新数组）
 *     · 导出 deepClone / isAutoLegend 供 node 侧单测；补注释说明 chart_type 仍被 StackedChart 消费
 *
 * v2.10 — 2026-12-07（Grid 多子图 tooltip 联动）
 *   新增: GridChart 在**所有 xAxis.data 完全一致**时默认注入 `axisPointer.link = [{xAxisIndex:'all'}]`，
 *         上下子图鼠标悬停同步显示十字线/tooltip；x 轴不一致或 gridIndex ≠ xAxisIndex 时不联动，
 *         避免按轴索引错配日期。
 *   合并: 已有 `axisPointer` 声明（如 nb.pyecharts(Grid) 的 `type:'cross'`/`show:false`）做浅合并保留，
 *         不再被整体替换；xAxis.data 对象型 `{value:...}` 与 Date 归一化后比较，NaN 按 Object.is 处理。
 *
 * v2.11 — 2026-12-11（图表交互状态保留）
 *   新增: captureChartUiState / applyChartUiState + useChart 内 uiState ref
 *         —— 在每次 notMerge 重建/重建实例前快照 legend.selected、legend.scrollDataIndex、
 *            dataZoom.start/end，重建后回填；点 %/log/⇄、拖滚动轴、切配色都不再清空品种选择。
 *   保持: updateChart 仍用 setOption(..., true)，避免 dataZoom 等组件残留；状态由显式回填保留。
 *   边界: 状态只活在组件生命周期内，页面刷新/组件卸载后重置；不写 localStorage。
 *
 * v2.12 — 2026-12-11（数值显示精度：log 轴标签 / tooltip）
 *   新增: fmtAxisNumber —— 原生 log 轴的刻度格式化，**最多 3 位小数且为上限而非固定位数**
 *         （整数原样、末尾 0 不补：0.8718263→'0.872'、0.5→'0.5'、2→'2'；大数值收缩整数位）
 *   新增: applyLogAxisLabel —— 只在轴 type==='log' 且未声明 formatter 时补默认格式；
 *         GenericChart 放在 composeOption **之后**调用，使 set_global_opts 的声明仍优先
 *         （% 模式已写入 '{value}%'，自动跳过，百分比标签不变）
 *   新增: CHART_AXIS_RULES.tooltip.build() 的默认 valueFormatter（最多 4 位小数，保留整数部分；
 *         数组逐项格式化，K 线 [开,收,低,高] 不会变空）—— 修复 tooltip 打印
 *         1.3460847100000001 一类浮点尾巴
 *   边界: 只改展示，不改任何 series 数据 / % 基准 / min-max / 刻度数量；PerfChart 仍用
 *         logCoordPctLabel（其 log 仍是数据变换，待改造），非 log 的线性轴标签不动。
 *
 * v2.0 — 2026-05-17
 *   新增: 滚动轴(line/area/bar/kline)、全屏(五个组件)
 *   重构: float → flex 统一布局
 *   优化: 全局ESC、updateChart不合并、滚动轴切换不重建
 *
 * ═══════════════════════════════════════════════════════════════════════════
 * 分区索引（行号按 v2.12 定稿；增删代码后请顺手更新本表，勿让其腐烂）
 * ═══════════════════════════════════════════════════════════════════════════
 * | 分区     | 行号      | 内容                                                          |
 * |----------|-----------|---------------------------------------------------------------|
 * | 第零部分 | 213-900   | 规则与纯函数层：共享件/配色/数据纯函数/CHART_AXIS_RULES/识别/合并 |
 * | 第一部分 | 901-1274  | Composable：useChart/useFullscreen/按钮工厂/ChartToolbar/ChartFrame |
 * | 第二部分 | 1275-2379 | 图表组件：Generic/Pie/Heatmap/Stacked/Perf/Grid/ChartRenderer  |
 * | 第三部分 | 2380-2514 | CellRenderer（单元格分发）                                     |
 * | 第四部分 | 2515-2576 | ColorPicker                                                    |
 * | 第五部分 | 2577-2710 | TocMenu（目录 + 全页截图）                                     |
 * | 第六部分 | 2711-2727 | Toast                                                          |
 * | 第七部分 | 2728-2808 | createNotebookApp（入口）+ module.exports                      |
 * ═══════════════════════════════════════════════════════════════════════════
 */

// =============================================================================
// 第零部分：规则与纯函数层
//   无组件依赖（只用 Vue API 解构 + 浏览器全局）：共享件 / 配色与样式 / 数据纯函数 /
//   CHART_AXIS_RULES / 类型识别三件套。分层约定：本部分不得引用第一~第七部分的任何符号，
//   组件对本部分为单向依赖。
// =============================================================================

const { createApp, ref, computed, watch, onMounted, onUnmounted, nextTick } = Vue;

// [优化] 2026-05-18 全局ESC注册表(仅一个keydown监听器)
window.__fsEsc = new Set();

// [优化] 2026-05-27 全局 resize 防抖管理器（解决多图表卡顿问题）
// 原理：所有图表共用一个 resize 监听，通过 requestAnimationFrame 批量执行
// 延迟约 16ms（1帧），肉眼几乎无感知，不影响图表交互
window.__resizeManager = (() => {
    let instances = new Set();
    let rafId = null;
    let inited = false;

    const scheduleResize = () => {
        if (rafId) return;
        rafId = requestAnimationFrame(() => {
            instances.forEach(fn => fn());
            rafId = null;
        });
    };

    const init = () => {
        if (inited) return;
        inited = true;
        window.addEventListener('resize', scheduleResize);
        window.addEventListener('colorSchemeChanged', scheduleResize);
    };

    return {
        register(fn) {
            init();
            instances.add(fn);
            return () => instances.delete(fn);
        }
    };
})();

// [提取] 2026-05-18 默认色板常量，消除 useChart/GridChart 中的硬编码重复
const DEFAULT_COLORS = ['#e74c3c', '#f39c12', '#af7ac5', '#5499c7', '#f4d03f', '#82e0aa'];

// [优化] 2026-05-27 提取公共 ECharts 配置，提升性能且便于统一维护
const COMMON_CHART_OPTIONS = {
    animation: false
};

// [新增] 2026-11-19 折线平滑的**唯一默认值**（原先 5 处各自硬写 true）
//   line 一律平滑；bar/candlestick/scatter 无 smooth 概念。
//   语义：payload 未声明 smooth 时才补默认值（显式声明优先）。
//   ⚠ 注意 pyecharts 会把"等于默认值 False"的项 diff 掉，故 payload 实际几乎不会带
//     smooth:false —— 也就是说这个常量目前就是"全局开关"。
const DEFAULT_LINE_SMOOTH = true;

function applyLineSmooth(base) {
    if (base.smooth === undefined) base.smooth = DEFAULT_LINE_SMOOTH;
    return base;
}

// [重构] 2026-05-30 Grid legend 高度（px），与后端 notebook.py legend_h 同步
const GRID_LEGEND_HEIGHT = 28;

// [新增] 2026-07-21 统一配色获取函数，消除 useChart/GridChart 重复
function getColors(chartType) {
    const colorPalettes = window.colorPalettes;
    if (!colorPalettes) return DEFAULT_COLORS.map(c => c);
    const group = chartType ? (colorPalettes.typeToGroup?.[chartType] || 'chart') : 'chart';
    const paletteKey = colorPalettes.groups?.[group] || colorPalettes.global;
    const palette = colorPalettes.palettes?.[paletteKey];
    return palette ? palette.colors.map(c => c) : DEFAULT_COLORS.map(c => c);
}

// [新增] 2026-07-21 统一 areaStyle 渐变构建，消除多处重复
function buildAreaStyle(color) {
    return { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: color + '60' }, { offset: 1, color: color + '10' }] } };
}

// [新增] 2026-07-21 统一 line/area 系列样式，消除 PerfChart 中 5 处重复
function lineSeries(name, data, opts = {}) {
    return { name, type: 'line', smooth: DEFAULT_LINE_SMOOTH, symbol: 'none', data,
        ...(opts.xAxisIndex !== undefined ? { xAxisIndex: opts.xAxisIndex } : {}),
        ...(opts.yAxisIndex !== undefined ? { yAxisIndex: opts.yAxisIndex } : {}),
        ...(opts.lineStyle ? { lineStyle: opts.lineStyle } : {}),
        ...(opts.itemStyle ? { itemStyle: opts.itemStyle } : {}),
        ...(opts.areaStyle ? { areaStyle: opts.areaStyle } : {}) };
}

// =============================================================================
// [重构] 2026-09-11 A方案·数据层纯函数区
// 背景：%区间收益 / log 变换 / 1D 提取 / 滑块读取 原先各有 2~4 份实现，已出现行为分叉
//       （%模式 filter 掉 NaN 导致与 xAxis 索引错位；log 模式保留 null 断线）。
// 原则：无副作用、长度守恒（非法值 → null）、可 node 单测。所有序列函数与 xAxis 一一对应。
// =============================================================================

// 单值归一化：兼容 原始数值 / [x,y] 二维 / {value} 对象 三种形态；非法值 → null
function toNumeric(v) {
    if (v === null || v === undefined) return null;
    if (Array.isArray(v)) { const n = parseFloat(v[1]); return isNaN(n) ? null : n; }
    if (typeof v === 'object') { const n = parseFloat(v.value !== undefined ? v.value : v[1]); return isNaN(n) ? null : n; }
    const n = typeof v === 'number' ? v : parseFloat(v);
    return isNaN(n) ? null : n;
}

// 序列归一化（长度守恒：非法值占位为 null，不与 xAxis 错位）
function toNumeric1D(data) {
    return (Array.isArray(data) ? data : []).map(toNumeric);
}

// 区间收益：相对 baseIdx 的累计收益(%)；baseIdx 之前为 null
// [调整] 2026-09-11 精度统一为 2 位小数（与 pie 的 {d}、stacked 占比标签一致）
function intervalReturns(data, baseIdx) {
    return intervalReturnsWithMeta(data, baseIdx).data;
}

// =============================================================================
// [新增] 2026-09-11 % 转换的「基准诊断」（用户拍板的设计）
//   原则：前端不判断数据类型、不改变计算结果、不阻断操作；只在数学前提不成立时
//        把"潜在错误"提示给用户，由用户决定是否采信 / 是否用滚动轴换区间。
//   行为契约：数值结果与重构前完全一致（基准为 0/null → 全 0 直线；越界 → 不绘制；
//            基准为负 → 照算但方向相反），本模块只负责"报告"，不负责"修正"。
// =============================================================================

// 基准 / 数据形态诊断：返回 null（正常）或 { code, base?, bad? }
//   code: index-oob（无基准点）/ base-null / base-zero / base-negative / non-positive
//   说明：判据全部是「% 的数学前提」（基准>0 且序列恒正），不是猜测数据类型——
//        资产/净值必然恒正，故"含 ≤0 值"可逻辑推出"非资产序列、无需 % 转换"。
function resolveBaseWarn(nums, baseIdx) {
    if (!Array.isArray(nums) || nums.length === 0) return null;
    if (baseIdx >= nums.length) return { code: 'index-oob' };
    const base = nums[baseIdx];
    if (base === null || base === undefined) return { code: 'base-null' };
    if (base === 0) return { code: 'base-zero' };
    if (base < 0) return { code: 'base-negative', base };
    // [新增] 基准正常，但序列本身不满足前提（含 0 或负值 → 不是资产/净值序列）
    const bad = nums.find(v => v !== null && v !== undefined && v <= 0);
    if (bad !== undefined) return { code: 'non-positive', bad };
    return null;
}

// 诊断 → 提示文案：①报出错误 ②明确回答"这份原数据是否需要转换 %"
//   seriesName 仅在多系列时由调用方传入（单系列省略前缀）
function baseWarnText(warn, seriesName) {
    const who = seriesName ? seriesName + '：' : '';
    switch (warn && warn.code) {
        case 'index-oob':
            return `% 转换错误：${who}该系列无基准点（长度不足）→ 无法计算；请补全数据后重试`;
        case 'base-null':
            // 与其余情形区分：null 属"数据缺失"而非"数据形态不符"，补齐后仍可正常转换
            // → 只提示检查数据源，是否需转换由用户判断（不下"无需转换"的结论）
            return `% 转换错误：${who}基准点缺失（null）→ 请检查数据源，再判断是否需转换 %`;
        case 'base-zero':
            return `% 转换错误：${who}基准点为 0 → 原数据非资产/净值序列，无需转换 %（若 0 为缺失值请修数据源）`;
        case 'base-negative':
            return `% 转换错误：${who}基准点为负（${warn.base}）→ 原数据非资产/净值序列，无需转换 %（可能已是收益率/盈亏）`;
        case 'non-positive':
            return `% 转换错误：${who}数据含非正值（${warn.bad}）→ 非资产/净值序列，无需转换 %（资产/净值应恒正）`;
        default:
            return '';
    }
}

// 提示通道：复用现成 Toast（页面顶部居中、自动关闭）；同时写控制台便于排查
function showPctWarnToast(message, duration = 3000) {
    if (!message) return;
    console.warn('[notebook] ' + message);
    if (typeof window !== 'undefined' && typeof window.showToast === 'function') {
        window.showToast(message, 'error', duration);
    }
}

// 区间收益（含基准诊断）：返回 { data, warn }；intervalReturns 是其兼容封装
function intervalReturnsWithMeta(data, baseIdx) {
    const nums = toNumeric1D(data);
    const warn = resolveBaseWarn(nums, baseIdx);
    const base = nums[baseIdx];
    const out = nums.map((v, i) => {
        if (i < baseIdx || v === null) return null;
        if (!base) return 0;
        return parseFloat(((v - base) / base * 100).toFixed(2));
    });
    return { data: out, warn };
}

// =============================================================================
// [删除] 2026-09-18 「数据 log10 变换 + 反解」套件（硬删除，勿回退）
//   删除清单与迁移表（详见文件头 v2.6）：
//     toLog10Value · toLog10Series · fmtOrigValue · logAxisFormatter
//     · makeLogTooltipFormatter · toLog10PctSeries
//   删除原因：log 只允许改 y 轴（用户规范），这 6 个函数只服务于"用数据变换模拟轴尺度"，
//             以及由此派生的一系列反解（轴标签/ tooltip 各一套）。log 归位后它们全部失去用途。
//   保留（PerfChart 仍在用，待其按同一规范改造后再评估）：
//     pctToLogCoord · logCoordToPct · logCoordPctLabel · fmtPctValue
// =============================================================================

// 读取 ECharts 实例当前滑块位置（原先 3 处各写一份，其中 PerfChart 版缺 null 保护）
function readSliderZoom(instance) {
    if (!instance) return null;
    const opt = instance.getOption() || {};
    const list = opt.dataZoom || [];
    const zoom = list.find(z => z.type === 'slider') || list[0];
    if (!zoom) return null;
    return { start: (zoom.start === undefined ? 0 : zoom.start), end: (zoom.end === undefined ? 100 : zoom.end) };
}

// [新增] 2026-12-11 图表交互状态快照：legend 选中/翻页 + 滚动轴位置
//   背景：updateChart 使用 setOption(..., true) 全量重建，legend.selected /
//   scrollDataIndex 只存在 ECharts 实例里，不在 option 中；重建后会被重置成全部显示。
//   这里只负责"读实例状态 / 回填 option"，具体保存在 useChart 的 ref 中。
function captureChartUiState(instance) {
    if (!instance) return null;
    const opt = instance.getOption() || {};
    const legends = Array.isArray(opt.legend) ? opt.legend : (opt.legend ? [opt.legend] : []);
    return {
        legends: legends.map(leg => ({
            selected: { ...((leg && leg.selected) || {}) },
            scrollDataIndex: (leg && leg.scrollDataIndex !== undefined) ? leg.scrollDataIndex : 0
        })),
        // [复用] readSliderZoom：首图 / Grid / Perf 的 dataZoom 都使用同一组 start/end 语义
        zoom: readSliderZoom(instance)
    };
}

// [新增] 2026-12-11 把快照回填到重建后的 option；不创建 option 中不存在的 legend/dataZoom，
//   以免影响本来没有这些组件的图表（heatmap 等）。
function applyChartUiState(option, state) {
    if (!option || !state) return option;
    const legends = Array.isArray(option.legend) ? option.legend : (option.legend ? [option.legend] : []);
    if (legends.length && Array.isArray(state.legends)) {
        legends.forEach((leg, i) => {
            const saved = state.legends[i];
            if (!leg || !saved) return;
            // 用户交互状态优先于 buildOption 的默认 selected（如 PerfChart 的“超额”默认隐藏）
            leg.selected = { ...(leg.selected || {}), ...(saved.selected || {}) };
            leg.scrollDataIndex = saved.scrollDataIndex;
        });
    }
    if (Array.isArray(option.dataZoom) && option.dataZoom.length && state.zoom) {
        option.dataZoom.forEach(z => {
            if (!z || typeof z !== 'object') return;
            z.start = state.zoom.start;
            z.end = state.zoom.end;
        });
    }
    return option;
}

// ---- PerfChart 原子函数（自组件 setup 迁出，逻辑不变）----
function calcCumulativeReturns(values, baseIndex) {
    if (!values || values.length === 0) return [];
    if (baseIndex < 0) baseIndex = 0;
    if (baseIndex >= values.length) baseIndex = values.length - 1;
    const baseValue = values[baseIndex];
    return values.map(v => baseValue !== 0 ? ((v - baseValue) / baseValue) * 100 : 0);
}

// [新增] 2026-09-11 PerfChart Y 轴 log 尺度：收益率% ↔ log 坐标 互转（源数据口径不变）
//   log 作用在"净值比 (1 + R/100)"上（恒正），而不是收益率本身 → 负收益（>-100%）同样可映射；
//   仅当 R ≤ -100%（差值类系列如"超额"可能出现）时无定义 → 返回 null 断线
//   视觉坐标 = log10(1 + R/100)；轴标签/tooltip 用 logCoordToPct 反解回收益率%
function pctToLogCoord(pct) {
    if (pct === null || pct === undefined) return null;
    const n = typeof pct === 'number' ? pct : parseFloat(pct);
    if (isNaN(n)) return null;
    const ratio = 1 + n / 100;
    return ratio > 0 ? Math.log10(ratio) : null;
}

function logCoordToPct(v) {
    return (Math.pow(10, v) - 1) * 100;
}

// [新增] 2026-09-18 收益率% 格式化（按数量级控制小数位）：log 轴标签与 %+log 叠加的 tooltip 共用
function fmtPctValue(pct) {
    const abs = Math.abs(pct);
    return (abs >= 100 ? pct.toFixed(0) : (abs >= 10 ? pct.toFixed(1) : pct.toFixed(2))) + '%';
}

// log 坐标值的轴标签（反解为收益率%）
function logCoordPctLabel(v) {
    return fmtPctValue(logCoordToPct(v));
}

// =============================================================================
// [新增] 2026-12-11 数值显示格式化（只改展示，不参与任何计算）
//   背景：原生 log 轴未设 formatter 时按浮点全精度打印（2.2808801499999998），
//         tooltip 也直接打印净值序列的浮点尾巴（1.3460847100000001）。
//   规范：log 只改轴、不改数据 —— 以下函数只产生"标签字符串"，不回写任何数据点。
// =============================================================================

// 轴刻度：最多 maxDecimals 位小数；3 位是**上限**而非固定位数 —— 整数原样、末尾 0 不补
//   （0.5 → '0.5'、2 → '2'、0.8718263 → '0.872'、12.3456 → '12.35'）
//   大数值按有效位数继续收缩整数位（1234.5678 → '1235'），避免刻度文字过长
function fmtAxisNumber(v, maxDecimals = 3) {
    const n = typeof v === 'number' ? v : parseFloat(v);
    if (v === null || v === undefined || !isFinite(n)) return '';
    if (n === 0) return '0';
    const abs = Math.abs(n);
    // 极小值四舍五入会归零 → 用科学计数兜底，避免刻度显示成 0
    if (abs < Math.pow(10, -maxDecimals) / 2) return n.toExponential(2);
    const exp = Math.floor(Math.log10(abs));
    const decimals = Math.min(Math.max(maxDecimals - Math.max(exp, 0), 0), maxDecimals);
    return String(parseFloat(n.toFixed(decimals)));
}

// tooltip 数值：最多 maxDecimals 位小数，但**保留整数部分**（不能像轴那样压有效位数，
//   否则 123456789 会变成 123457）；数组逐项格式化（K 线 tooltip 传 [开,收,低,高]）
function fmtTooltipNumber(v, maxDecimals = 4) {
    if (Array.isArray(v)) return v.map(x => fmtTooltipNumber(x, maxDecimals)).join(' / ');
    const n = typeof v === 'number' ? v : parseFloat(v);
    if (v === null || v === undefined || !isFinite(n)) return '';
    const rounded = parseFloat(n.toFixed(maxDecimals));
    if (rounded === 0 && n !== 0) return n.toExponential(2);  // 四舍五入归零时保留有效信息
    return String(rounded);
}

// 给 log 轴补默认的刻度格式：仅当轴确实是 log 且**未声明** formatter 时才补 ——
//   用户 set_global_opts 的 formatter（以及 % 模式的 '{value}%'）优先级更高
//   [修复] 2026-12-11 不能直接挂 fmtAxisNumber：ECharts 的 axisLabel.formatter 签名是
//     (value, index)，index 会被当成第二个入参 maxDecimals（实测 index=0 时 0.87 变 '1'、
//     index=2 时 2.28 变 '2.28'）。故用只透传 value 的包装函数。
function applyLogAxisLabel(yAxis) {
    const axes = Array.isArray(yAxis) ? yAxis : (yAxis ? [yAxis] : []);
    axes.forEach(ax => {
        if (!ax || ax.type !== 'log') return;
        if (ax.axisLabel && ax.axisLabel.formatter !== undefined) return;
        ax.axisLabel = { ...(ax.axisLabel || {}), formatter: (value) => fmtAxisNumber(value) };
    });
}

function calcDrawdown(values, baseIndex) {
    if (!values || values.length === 0) return [];
    const drawdowns = [];
    let maxValue = values[baseIndex] || values[0];
    for (let i = 0; i < values.length; i++) {
        if (i < baseIndex) {
            drawdowns.push(null);
        } else {
            if (values[i] > maxValue) maxValue = values[i];
            drawdowns.push(maxValue !== 0 ? parseFloat(((values[i] - maxValue) / maxValue * 100).toFixed(2)) : 0);
        }
    }
    return drawdowns;
}

function calcExcessReturns(strategyReturns, benchmarkReturns) {
    if (!strategyReturns || !benchmarkReturns) return [];
    const len = Math.min(strategyReturns.length, benchmarkReturns.length);
    return strategyReturns.slice(0, len).map((v, i) => parseFloat((v - benchmarkReturns[i]).toFixed(2)));
}

// [重构] 2026-05-30 共享图表配置规则：常规 chart 和 Grid chart 统一标准
// 输入即输出原则：不做 time 类型转换，category 直接显示原始字符串
const CHART_AXIS_RULES = {
    xAxis: {
        // 根据图表类型决定 boundaryGap（柱状图/K线图需要留白，折线/散点不需要）
        boundaryGap: (chartType) => chartType === 'bar' || chartType === 'candlestick'
    },
    yAxis: {
        // 柱状图从0起步（scale:false），其他类型自适应范围（scale:true）
        scale: (chartType) => chartType !== 'bar'
    },
    series: {
        // [清理] 2026-11-19 删除 apply()：全库零调用方（各组件自行构建 series），
        //   且内含两条依赖伪类型 'area' 的不可达分支。applyGrid 保留给 GridChart。
        // Grid 专用：轻量样式（不设 bar itemStyle/label，由 pyecharts 管理）
        applyGrid(series) {
            return series.map(s => {
                const base = { ...s };
                if (s.type === 'line') { applyLineSmooth(base); base.showSymbol = false; }
                return base;
            });
        }
    },
    legend: {
        // opts.type: 'scroll'（默认，超出宽度自动翻页）| 'plain'（条目少时用，不出现翻页箭头）
        // [扩展] 2026-11-19 加可选参数以收编 StackedChart 的分支，默认输出与原实现逐字段一致
        build(series, opts) {
            const legendType = (opts && opts.type) || 'scroll';
            return {
                data: series.map(s => ({ name: s.name, icon: 'rect' })),
                top: 5, type: legendType,
                width: '90%', pageIconSize: 10,
                pageTextStyle: { fontSize: 11 }
            };
        }
    },
    tooltip: {
        build() {
            // [新增] 2026-12-11 数值带浮点尾巴（1.3460847100000001）→ 默认最多 4 位小数。
            //   本对象只作为「引擎默认」（applyDefaults 仅在缺省时补），
            //   用户 set_global_opts 声明的 tooltip.formatter / valueFormatter 优先。
            //   [修复] 同样用只透传 value 的包装：ECharts 会额外传 dataIndex，
            //     直接挂 fmtTooltipNumber 会让 index 变成 maxDecimals（0 位小数）。
            return { trigger: 'axis', axisPointer: { type: 'shadow' },
                valueFormatter: (value) => fmtTooltipNumber(value) };
        }
    },
    grid: {
        build(showDataZoom) {
            return {
                left: 8, right: 40,
                bottom: showDataZoom ? 50 : 5,
                top: 50,  // 固定 50px，scroll legend 高度固定不受条目数影响
                containLabel: true
            };
        }
    }
};

// =============================================================================
// [新增] 2026-11-19 声明合并（S1-b）：payload 声明为基线，引擎只覆盖必需项
//   与"白名单重建"的区别：**未点名的字段保留而非丢弃**。
//   三类归属（对应 notebook3d架构补充方案.md §4.3）：
//     · 引擎必需/独占 → 写进 patch（直接覆盖：type / data / grid / color / dataZoom）
//     · 用户优先       → 既不进 patch 也不进 defaults（payload 有就活：min/max/name/symbol…）
//     · 引擎默认       → 写进 defaults（仅缺省时补：scale / boundaryGap / legend.top / tooltip…）
// =============================================================================
// [修正] 2026-11-19 不能用 JSON.parse(JSON.stringify(v))：
//   ① 遇到函数（symbolSize / tooltip.formatter）时 stringify 返回 undefined → parse 抛
//      "undefined is not valid JSON"（实测把散点图整张打挂）；
//   ② 即使不抛，对象里的函数属性也会被静默丢掉（tooltip 定制内容消失）。
//   故用递归克隆：原始值与函数原样返回，数组/对象逐项复制。
//   skipKeys：按引用共享的键（见 SHARED_KEYS）—— 大数据量下避免每次渲染都全量复制数据点
function deepClone(v, skipKeys) {
    if (v === null || typeof v !== 'object') return v;
    if (Array.isArray(v)) return v.map((x) => deepClone(x, skipKeys));
    const out = {};
    Object.keys(v).forEach((k) => {
        out[k] = (skipKeys && skipKeys.has(k)) ? v[k] : deepClone(v[k], skipKeys);
    });
    return out;
}

// [新增] 2026-11-19 数据数组按引用共享：本流程不改写数据（% 会另建新数组），
//   而 payload 含全部数据点，逐次深复制在 dataZoom 连续拖动时是 O(n) 的重复分配。
const SHARED_KEYS = new Set(['data']);

// payload 里的 legend 是 pyecharts 自动写的（只有 data），不代表用户要图例。
// 仅当它**不带任何其它键**时视为自动生成；用户用 set_global_opts 配过（top/orient/selected…）则保留
function isAutoLegend(legend) {
    const list = Array.isArray(legend) ? legend : (legend ? [legend] : []);
    if (!list.length) return true;
    return list.every((l) => !l || Object.keys(l).every((k) => k === 'data'));
}

// patch 覆盖式合并（数组按索引、对象递归；data/type 整体替换）
function deepAssign(target, patch) {
    const isPlain = (v) => v && typeof v === 'object' && !Array.isArray(v);
    for (const k of Object.keys(patch || {})) {
        const pv = patch[k], tv = target[k];

        // 引擎必需项：整体替换。按索引合并会让"新数据比旧数据短"时残留旧点（数据污染）
        //   data 按引用共享（SHARED_KEYS）：patch 里的数据数组要么是 % 新算的、要么原样来自 payload，
        //   两条路径都不会就地改写；复制一份纯属浪费（大数据量下每帧 O(n)）
        if (k === 'data') { target[k] = pv; continue; }
        if (k === 'type') { target[k] = deepClone(pv); continue; }

        // patch 是对象、payload 是数组（xAxis / yAxis / legend / series 的常态）
        if (isPlain(pv) && Array.isArray(tv)) {
            if (tv.length === 0) { tv.push(deepClone(pv)); continue; }
            // series 按索引一对一（同一份 patch 套到每条元素会互相污染）；轴类则逐条套用
            if (k === 'series') {
                pv.forEach((item, i) => { if (isPlain(item) && isPlain(tv[i])) deepAssign(tv[i], item); });
            } else {
                tv.forEach((item) => { if (isPlain(item)) deepAssign(item, pv); });
            }
            continue;
        }

        if (isPlain(pv) && isPlain(tv)) {
            deepAssign(tv, pv);
        } else if (Array.isArray(pv) && Array.isArray(tv)) {
            pv.forEach((item, i) => {
                if (isPlain(item) && isPlain(tv[i])) deepAssign(tv[i], item);
                else tv[i] = deepClone(item);
            });
            if (tv.length > pv.length) tv.length = pv.length;
        } else {
            target[k] = deepClone(pv);
        }
    }
    return target;
}

// 引擎默认：仅在目标**缺省**时写入（用户声明优先）
function applyDefaults(target, defaults) {
    const isPlain = (v) => v && typeof v === 'object' && !Array.isArray(v);
    for (const k of Object.keys(defaults || {})) {
        const dv = defaults[k], tv = target[k];
        if (isPlain(dv) && Array.isArray(tv)) { tv.forEach((item) => { if (isPlain(item)) applyDefaults(item, dv); }); continue; }
        if (isPlain(dv) && isPlain(tv)) { applyDefaults(tv, dv); continue; }
        if (tv === undefined) target[k] = deepClone(dv);
    }
    return target;
}

// 唯一入口：raw = payload 声明（基线），patch = 引擎必需/独占，defaults = 引擎默认
//   omitKeys：payload 里"由 pyecharts 自动生成、并非用户声明"的键，按族丢弃
//   （典型：legend —— pyecharts 总会写一份 data，若照单全收，本来无图例的散点图会凭空多出图例）
function composeOption(raw, patch, defaults, omitKeys) {
    const base = deepClone(raw || {}, SHARED_KEYS);
    (omitKeys || []).forEach((k) => { delete base[k]; });
    const option = deepAssign(base, patch || {});
    if (defaults) applyDefaults(option, defaults);
    return option;
}

// 按族给出"引擎默认"（缺省才补）：用户写在 set_global_opts 里的同名项优先
function buildOptionDefaults(family, series) {
    const legendDefaults = {
        data: series.map(s => ({ name: s.name, icon: 'rect' })),   // 名称/图标跟随系列，属引擎独占
        top: 5, type: 'scroll', width: '90%', pageIconSize: 10, pageTextStyle: { fontSize: 11 }
    };
    if (family === 'line' || family === 'bar') {
        return {
            xAxis: { boundaryGap: CHART_AXIS_RULES.xAxis.boundaryGap(family) },
            yAxis: { scale: CHART_AXIS_RULES.yAxis.scale(family) },
            legend: legendDefaults,
            tooltip: CHART_AXIS_RULES.tooltip.build()
        };
    }
    if (family === 'candlestick') {
        return { legend: legendDefaults, tooltip: CHART_AXIS_RULES.tooltip.build() };
    }
    // scatter：无图例；tooltip 由该分支自带 item 形式，不在此补
    return {};
}

// =============================================================================
// [新增] 2026-11-19 类型识别三件套（族判定 / 单系列类型兜底 / 形状护栏）
// 背景：原先 chart_type = series[0].type —— 用"首元素"代表整张图。
//   K 线不在首位时：① 走 line 分支，被压成折线；② toolbar 冒出 %/log 按钮（点了会把
//   [开,收,低,高] 当数值算）；③ dataZoom 白名单随之漂移。
// 判据：series.type 是 pyecharts 自己声明的元数据（min_pyecharts 的
//   _STRUCTURAL_PRESERVE_KEYS 保证它不会被精简掉），比"看数据形状猜类型"可靠；
//   形状只在 type 缺失时兜底，另作 type↔形状矛盾的护栏（ECharts 对不匹配数据是静默丢弃）。
// =============================================================================
// GenericChart 的四个 XY 家族；数组顺序即"最强制约"优先级
const XY_FAMILIES = ['candlestick', 'bar', 'scatter', 'line'];

// 按 series 类型集合定族（不看顺序）：K线上限 > 柱状(需从0起步) > 纯散点 > 折线/面积
function resolveChartFamily(series) {
    const types = new Set((series || []).map(s => s && s.type).filter(Boolean));
    if (types.has('candlestick')) return 'candlestick';
    if (types.has('bar')) return 'bar';
    if (types.size === 1 && types.has('scatter')) return 'scatter';
    return 'line';
}

// 单系列类型：显式 type 优先（'area' 是前端伪类型 → 'line'）；缺失时才按形状兜底。
// 形状兜底只认一种：≥4 元数组 = K 线四元组 [开,收,低,高]
// （3 元数组在 scatter 是气泡、在 heatmap 是 [x,y,value]，语义冲突，不猜）
function resolveSeriesType(s, fallback) {
    if (s && s.type) return s.type === 'area' ? 'line' : s.type;
    const first = s && Array.isArray(s.data) ? s.data[0] : null;
    const v = (first && first.value !== undefined) ? first.value : first;
    if (Array.isArray(v) && v.length >= 4) return 'candlestick';
    return (fallback === 'area' ? 'line' : fallback) || 'line';
}

// 逐系列样式（按各自 type 分派）—— 仅供"类型混杂 / K线叠加"路径使用；
// 类型一致的纯图仍走各分支原有内联逻辑（逐位不变，避免引入无关视觉变化）
function applySeriesStyleByType(base, type, opts) {
    // [调整] 2026-11-19 去掉伪类型 'area' 分支：resolveSeriesType 把 'area' 显式映射为
    //   'line'，该分支不可达；面积语义由 payload 的 areaStyle 透传（见 buildOption 单类型路径）
    if (type === 'line') {
        applyLineSmooth(base);
        if (base.showSymbol === undefined) base.showSymbol = false;
    } else if (type === 'bar') {
        base.itemStyle = {
            color: opts.singleBar
                ? function (params) { return params.value >= 0 ? opts.colors[0] : opts.colors[1]; }
                : opts.color,
            borderRadius: [4, 4, 0, 0]
        };
        base.label = { show: opts.showBarLabel, position: 'top' };
    }
    return base;
}

// scatter 装饰（气泡尺寸 / 名称标签）：原先内联在"纯散点图"分支。
// 抽成函数后，散点作为叠加层（K线/折线 + 散点）时装饰同样生效；纯散点图等价于原实现
function decorateScatterSeries(option, showLabel) {
    const list = (option.series || []).filter(s => s && s.type === 'scatter');
    if (!list.length) return;
    let isBubble = false, sizeMin = Infinity, sizeMax = -Infinity;
    list.forEach(function (s) {
        (s.data || []).forEach(function (d) {
            const v = (d && d.value) || d;
            if (Array.isArray(v) && v.length >= 3) {
                isBubble = true;
                if (v[2] < sizeMin) sizeMin = v[2];
                if (v[2] > sizeMax) sizeMax = v[2];
            }
        });
    });
    if (isBubble) {
        list.forEach(function (s) {
            s.symbolSize = function (val) {
                const size = (val && val[2]) || 0;
                return 8 + (size - sizeMin) / Math.max(sizeMax - sizeMin, 1) * 40;
            };
        });
    }
    list.forEach(function (s) {
        s.label = { show: !!showLabel, position: 'top', fontSize: 11, formatter: '{b}' };
    });
}

// 形状护栏：type 与数据形状矛盾时显式报警。ECharts 对不匹配数据是**静默丢弃**
// （实测 candlestick 喂 1D 数值 → 0 图元、零抛错），这正是"叠加层无声消失"难排查的根源。
// 只报告：不改数据、不改类型；每次渲染最多一条，同一 code 只报一次（防拖 dataZoom 反复弹）
const shapeWarned = new Set();   // 已报过的 code（跨图共享，但按 code 区分，不互相遮蔽）
function checkSeriesShape(series) {
    let hit = null;
    (series || []).some(function (s) {
        const data = s && s.data;
        if (!Array.isArray(data) || data.length === 0) return false;
        const first = data[0];
        const v = (first && first.value !== undefined) ? first.value : first;
        const isQuad = Array.isArray(v) && v.length >= 4;
        const name = (s.name || '(未命名)');
        if (s.type === 'candlestick' && !isQuad) {
            hit = {
                code: 'candle-shape:' + name,
                message: `K线「${name}」数据不是 [开,收,低,高] 四元组 → ECharts 会静默丢弃该系列`
            };
            return true;
        }
        // [修正] 2026-11-19 排除 scatter：四维散点（[x, y, size, extra]）在 ECharts 完全合法，
        //   把它当"漏写 type:'candlestick'"属误报（审核发现）
        if (s.type !== 'candlestick' && s.type !== 'scatter' && isQuad) {
            hit = {
                code: 'quad-shape:' + name + ':' + (s.type || ''),
                message: `「${name}」数据是四元组但 type 为 ${s.type || '空'} → 疑似漏写 type:'candlestick'，现按 ${s.type || '默认'} 解析`
            };
            return true;
        }
        return false;
    });
    // [修正] 2026-11-19 去重键改为集合（原模块级 lastShapeWarnKey 是单例：
    //   同页 A 图报过之后，B 图的同类问题永不再报）
    if (!hit || shapeWarned.has(hit.code)) return;
    shapeWarned.add(hit.code);
    showPctWarnToast(hit.message);   // 复用既有提示通道（console.warn + Toast）
}

// [重构] 2026-05-30 Grid 多子图适配：对 pyecharts 输出的 Grid option 应用共享规则
function applyGridAxisRules(option) {
    // xAxis: 补 type=category + axisLabel margin，根据对应 series 类型决定 boundaryGap
    if (option.xAxis && Array.isArray(option.xAxis)) {
        option.xAxis = option.xAxis.map((x, idx) => {
            if (!x.type && x.data) x.type = 'category';
            // [修复] 2026-05-30 折线/面积图从起点开始（boundaryGap:false），柱状图/K线留白（true）
            const xSeries = (option.series || []).filter(s => (s.xAxisIndex ?? 0) === idx);
            const isBarOrKline = xSeries.length > 0 && xSeries.every(s => s.type === 'bar' || s.type === 'candlestick');
            x.boundaryGap = isBarOrKline;  // bar/K线 true，line/area 等 false
            x.axisLabel = { margin: 8, ...(x.axisLabel || {}) };
            return x;
        });
    }
    // yAxis: 根据每个子图 series 类型决定 scale，统一宽度实现对齐
    if (option.yAxis && Array.isArray(option.yAxis)) {
        option.yAxis = option.yAxis.map((y, idx) => {
            const ySeries = (option.series || []).filter(s => (s.yAxisIndex ?? 0) === idx);
            const isBar = ySeries.length > 0 && ySeries.every(s => s.type === 'bar');
            return { type: 'value', scale: !isBar, ...y };
        });
    }
    // series: line → smooth + 隐藏点
    if (option.series && Array.isArray(option.series)) {
        option.series = CHART_AXIS_RULES.series.applyGrid(option.series);
    }
    // grid: [修复] 2026-05-30 统一 left=80px + containLabel=false，Y轴固定对齐
    // 后端已在 cum_top 中预留 legend 空间，前端不偏移
    if (option.grid && Array.isArray(option.grid)) {
        option.grid = option.grid.map(g => ({
            ...g, left: 80, right: 40, containLabel: false, top: g.top, height: g.height
        }));
    }
}

// =============================================================================
// 第一部分：Chart Composable - 图表组件共用逻辑
// =============================================================================

function useChart(props, chartOptions = {}) {
    const chartRef = ref(null);
    let chartInstance = null;

    // [重构] 2026-09-11 A方案：生命周期统一收口（原先 PerfChart/GridChart 各自手写一份 init/dispose/resize/主题监听）
    //   mode='raw'    → buildOption(charts, colors, getInstance) 直接拿原始 charts（Grid/Perf 用）
    //   默认          → buildOption(extracted, colors, getInstance) 走 extractData（Generic/Pie/Heatmap/Stacked）
    //   onReady(inst) → 实例创建并完成首次 setOption 后回调（注册 dataZoom / legendselectchanged 等事件，
    //                   保持"先渲染再挂监听"的原顺序，避免首次 setOption 误触发 datazoom）
    const isRawMode = chartOptions.mode === 'raw';
    const onReady = chartOptions.onReady || null;

    // [新增] 2026-12-11 交互状态保留（方案 B）：状态归 useChart 所有，
    //   在每次重建/重建实例前从当前 ECharts 实例快照，再回填到新 option。
    //   这样点 %/log/⇄、拖滚动轴、切配色都不会把 legend 选择/翻页/缩放位置清掉。
    //   状态只活到组件卸载/页面刷新，不写 localStorage。
    const uiState = ref({ legends: [], zoom: null });
    const syncUiState = (instance) => {
        const captured = captureChartUiState(instance);
        if (!captured) return;
        uiState.value = {
            // legend 数量意外为 0 时保留旧值，避免 ⇄ 关闭等暂时无 legend 的路径丢失状态
            legends: captured.legends.length ? captured.legends : uiState.value.legends,
            // dataZoom 暂时不存在时保留旧值，用于 ⇄ 关闭再打开时恢复上次位置
            zoom: captured.zoom || uiState.value.zoom
        };
    };

    // [重构] 2026-07-22 删除 getColorsLocal 空转发，直接调用模块级 getColors

    const extractData = (charts) => {
        if (!charts?.series?.[0]) return null;

        // [修复] 2026-05-19 pyecharts Line/Bar add_yaxis 合并 xAxis+y 为 2D 格式
        // 检测: data[0] 是 [x, y] 两元素数组 → 转回 1D (x 已在 xAxis.data 中)
        // [修复] 2026-05-27 scatter 散点图数据保持 [[x,y]] 格式，不做转换
        const series = (charts.series || []).map(s => {
            const d = s.data;
            if (!Array.isArray(d) || d.length === 0) return s;
            const first = d[0];
            if (Array.isArray(first) && first.length === 2 && s.type !== 'candlestick' && s.type !== 'scatter') {
                return { ...s, data: d.map(item => item[1]) };
            }
            return s;
        });

        return {
            chart_type: series[0]?.type || charts.series[0].type,
            // [新增] 2026-11-19 按类型集合定族（不看顺序）：buildOption 分支 / toolbar / dataZoom 白名单
            //   一律用它；chart_type 保留是为了不动 getColors(type) 等既有消费点
            chart_family: resolveChartFamily(series),
            series: series,
            xAxis: charts.xAxis?.[0]?.data || [],
            yAxis: charts.yAxis?.[0]?.data || [],
            raw: { ...charts, series }
        };
    };

    const buildOption = chartOptions.buildOption || ((extracted, colors) => ({ color: colors, series: extracted.series }));

    // [新增] 2026-09-11 实例取值器：供 buildOption 内部读 dataZoom 位置、供区间跳转使用
    const getInstance = () => chartInstance;

    const getChartOption = () => {
        const charts = props.cell.content?.charts;
        if (!charts) return {};
        try {
            if (isRawMode) return buildOption(charts, getColors(), getInstance);
            const extracted = extractData(charts);
            if (!extracted) return charts;
            const colors = getColors(extracted.chart_type);
            return buildOption(extracted, colors, getInstance);
        } catch (e) {
            // [新增] 2026-11-19 诊断：选项构建失败必须可见（原先异常会从 nextTick 里冒出，
            //   页面表现为"容器空着、图表空白、控制台无有效定位"）
            console.error('[notebook] buildOption 构建失败:', (e && e.stack) || e);
            if (typeof window !== 'undefined' && Array.isArray(window.__buildErrors)) {
                window.__buildErrors.push(String((e && e.message) || e));
            }
            throw e;
        }
    };

    const initChart = () => {
        if (!chartRef.value || !props.cell.content?.charts) return;
        // [修复] 2026-12-11 先快照旧实例状态，再构建 option、最后 dispose：
        //   PerfChart 的 buildOption 会用 getInst() 读取旧实例的 legend/dataZoom，
        //   提前 dispose 会让它在切配色重建时读到空值。
        if (chartInstance) syncUiState(chartInstance);
        const option = getChartOption();
        applyChartUiState(option, uiState.value);
        if (chartInstance) chartInstance.dispose();
        chartInstance = echarts.init(chartRef.value);
        chartInstance.setOption(option);
        if (onReady) onReady(chartInstance);
    };

    // [优化] 2026-05-17 不合并,避免dataZoom等组件残留
    // [修复] 2026-12-11 全量重建前先快照交互状态，重建后回填；保留 notMerge 避免组件残留
    const updateChart = () => {
        if (!chartInstance) return;
        syncUiState(chartInstance);
        const option = getChartOption();
        applyChartUiState(option, uiState.value);
        chartInstance.setOption(option, true);
    };

    watch(() => props.cell.content?.charts, () => {
        if (chartInstance) updateChart();
    });

    const handleResize = () => chartInstance?.resize();

    // [优化] 2026-05-27 使用全局 resize 管理器防抖，避免多图表同时 resize 卡顿
    let unregisterResize = null;

    onMounted(() => {
        nextTick(() => initChart());
        unregisterResize = window.__resizeManager.register(handleResize);
        window.addEventListener('colorSchemeChanged', initChart);
    });

    onUnmounted(() => {
        if (unregisterResize) unregisterResize();
        window.removeEventListener('colorSchemeChanged', initChart);
        chartInstance?.dispose();
    });

    return { chartRef, initChart, updateChart, getChartOption, extractData, getInstance, refreshChart: initChart };
}

// [提取] 2026-05-18 全屏 composable，消除 GenericChart/HeatmapChart/StackedChart/GridChart 中的重复
function useFullscreen() {
    const isFullscreen = ref(false);
    const toggleFullscreen = () => {
        isFullscreen.value = !isFullscreen.value;
        document.body.style.overflow = isFullscreen.value ? 'hidden' : '';
        setTimeout(() => window.dispatchEvent(new Event('resize')), 100);
    };
    const handleKeydown = () => { if (isFullscreen.value) toggleFullscreen(); };
    onMounted(() => { window.__fsEsc.add(handleKeydown); });
    onUnmounted(() => {
        window.__fsEsc.delete(handleKeydown);
        document.body.style.overflow = '';
    });
    return { isFullscreen, toggleFullscreen };
}

// =============================================================================
// [新增] 2026-08-12 HTML 清洗工具（P1 安全加固）
// 背景：marked v4+ 无内置 sanitize，cell.content 若含不可信 HTML 会经 v-html 注入。
// 方案：白名单标签/属性 + 协议过滤，兼容 DOMParser；不引入外部依赖(DOMPurify)以保持 local_static 离线可用。
// =============================================================================

const SANITIZE_TAGS = new Set([
    'p','br','hr','strong','b','em','i','u','s','del','sup','sub','kbd','mark','small',
    'a','ul','ol','li',
    'table','thead','tbody','tfoot','tr','th','td','caption',
    'h1','h2','h3','h4','h5','h6',
    'blockquote','code','pre','span','div','img'
]);
const SANITIZE_ATTRS = {
    a: new Set(['href','title','target','rel']),
    img: new Set(['src','alt','title','width','height']),
    _global: new Set(['class'])
};
// 危险 URL 协议黑名单（href 全拒；src 额外放行 http/https/相对路径/data:image）
const BAD_URL_PROTO = /^\s*(javascript|vbscript|data|file):/i;

function escapeHtml(str) {
    return String(str ?? '').replace(/[&<>"']/g, c => (
        { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
}

function sanitizeHTML(html) {
    if (!html) return '';
    // [修复] 2026-09-11 A方案：DOMParser 不可用时改为 fail-closed（转义输出）
    //   原实现直接 return html 属于 fail-open——清洗失效时反而放行原始 HTML，与安全目标相反
    if (typeof DOMParser === 'undefined') return escapeHtml(html).replace(/\n/g, '<br>');
    try {
        const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html');
        const FORBIDDEN = new Set(['script','style','iframe','object','embed','link','meta','base','form','input','button','textarea','select','svg','math','template','noscript']);
        const cleanNode = (node) => {
            const children = [...node.children];
            for (const el of children) {
                const tag = el.tagName.toLowerCase();
                // 禁止标签直接移除
                if (FORBIDDEN.has(tag)) { el.remove(); continue; }
                // 先递归清理子节点（白名单外标签替换时子节点必须已安全）
                cleanNode(el);
                // 白名单外标签：剥离标签本身，保留已清理的子节点
                if (!SANITIZE_TAGS.has(tag)) { el.replaceWith(...el.childNodes); continue; }
                // 属性白名单 + 事件属性全剥离 + 危险协议剥离
                [...el.attributes].forEach(attr => {
                    const name = attr.name.toLowerCase();
                    const allowed = SANITIZE_ATTRS[tag] || SANITIZE_ATTRS._global;
                    if (name.startsWith('on')) { el.removeAttribute(attr.name); return; }
                    if (!allowed.has(name)) { el.removeAttribute(attr.name); return; }
                    if ((name === 'href' || name === 'src') && BAD_URL_PROTO.test(attr.value.trim())) {
                        el.removeAttribute(attr.name); return;
                    }
                    // src 额外校验：仅 http(s)/相对路径/data:image 合法
                    if (name === 'src' && !/^(https?:)?\/\//i.test(attr.value.trim()) &&
                        !/^data:image\//i.test(attr.value.trim()) && /^[a-z][a-z0-9+.-]*:/i.test(attr.value.trim())) {
                        el.removeAttribute(attr.name);
                    }
                });
            }
        };
        cleanNode(doc.body);
        return doc.body.innerHTML;
    } catch (e) {
        console.warn('sanitizeHTML error:', e);
        return html;
    }
}

// =============================================================================
// [重构] 2026-08-12 抽离区间收益 composable（P2 可维护性）
// 消除 GenericChart/GridChart 两份重复的 intervalCompare 逻辑(~200行)。
// 用法: const { intervalCompare, intervalStart, intervalEnd } = useIntervalCompare(getInstance, onZoom)
//   getInstance: () => ECharts 实例 | null（延迟获取，避免 setup 期未挂载）
//   onZoom: dataZoom 回调后附加操作（GenericChart 传 updateChart；GridChart 不传）
// =============================================================================
function useIntervalCompare(getInstance, onZoom = null) {
    const intervalCompare = ref(false);
    const intervalStart = ref(0);
    const intervalEnd = ref(100);
    let intervalListener = null;

    // 读取当前 dataZoom 滑块位置（开启区间收益前 / ECharts 未传 params 时兜底）
    const readZoom = () => {
        const instance = getInstance();
        if (!instance) return;
        const opt = instance.getOption();
        const zoom = (opt.dataZoom || []).find(z => z.type === 'slider') || (opt.dataZoom || [])[0];
        intervalStart.value = zoom?.start ?? 0;
        intervalEnd.value = zoom?.end ?? 100;
    };

    // dataZoom 事件：兼容 Grid 批量参数与单图参数；无参(程序调用)走 readZoom 兜底
    const handleDataZoom = (params) => {
        if (params && params.batch) {
            const dz = params.batch.find(d => d.dataZoomIndex === 0);
            if (dz) { intervalStart.value = dz.start; intervalEnd.value = dz.end; }
        } else if (params && params.dataZoomIndex !== undefined) {
            intervalStart.value = params.start;
            intervalEnd.value = params.end;
        } else {
            readZoom();
        }
        if (onZoom) onZoom();
    };

    watch(intervalCompare, (val) => {
        if (val) {
            readZoom();
            if (!intervalListener) {
                intervalListener = handleDataZoom;
                const instance = getInstance();
                if (instance) instance.on('dataZoom', intervalListener);
            }
        } else {
            if (intervalListener) {
                const instance = getInstance();
                if (instance) instance.off('dataZoom', intervalListener);
                intervalListener = null;
            }
        }
        // 开启→立即重绘(转换数据)；关闭→重绘恢复原始数据
        if (onZoom) onZoom();
    });

    onUnmounted(() => {
        if (intervalListener) {
            const instance = getInstance();
            if (instance) instance.off('dataZoom', intervalListener);
            intervalListener = null;
        }
    });

    return { intervalCompare, intervalStart, intervalEnd };
}

// [重构] 2026-06-16 统一工具栏渲染组件，消除 6 处模板重复
// Dumb 渲染模式：父组件声明 buttons 配置（含 onClick 回调），子组件纯渲染
// 通过 <slot> 支持 chart-specific 元素（如 Heatmap 的缩放下拉框）
const ChartToolbar = {
    name: 'ChartToolbar',
    props: {
        buttons: { type: Array, required: true }
    },
    template: `
        <div class="chart-toolbar">
            <template v-for="btn in buttons" :key="btn.id">
                <button class="tool-btn"
                    :class="{ active: btn.active }"
                    :title="btn.title"
                    @click="btn.onClick">{{ btn.label }}</button>
            </template>
            <slot></slot>
        </div>`
};

// =============================================================================
// [重构] 2026-09-11 A方案·工具栏按钮工厂（消除 5 份全屏按钮与各组件重复的切换声明）
// 注意：按钮对象由各组件 computed 重建，故此处读取 stateRef.value 即构成响应式依赖
// =============================================================================
function fsButton(isFullscreen, toggleFullscreen) {
    return {
        id: 'fs', label: '⛶', title: isFullscreen.value ? '退出全屏' : '全屏',
        active: isFullscreen.value, onClick: toggleFullscreen
    };
}

// 通用受控切换按钮：active 跟随 stateRef，点击取反并回调 onChange(新值)
function toggleButton(id, label, title, stateRef, onChange = null) {
    return {
        id, label, title, active: stateRef.value,
        onClick: () => { stateRef.value = !stateRef.value; if (onChange) onChange(stateRef.value); }
    };
}

// 区间收益 / 对数尺度 按钮对（各自独立，可同时开启）：GenericChart 与 GridChart 共用
// [调整] 2026-09-18 取消互斥（撤销 2026-09-10 的"开一个自动关另一个"）：
//   用户拍板"两者本就是各自独立的逻辑，应可同步触发"——% 是数据口径（相对可见区间起点的累计收益）、
//   log 是轴尺度，二者维度正交。叠加口径 = 区间收益的对数尺度 log10(1 + R/100)（见 toLog10PctSeries），
//   轴/tooltip 反解回收益率%（见 logCoordPctLabel / makeLogTooltipFormatter 的 isPct）。
//   实现复用 toggleButton（与原内联 onClick 等价，只是不再互相写对方的 ref）
function pctLogButtons(intervalCompare, logScale, titleSuffix = '') {
    return [
        toggleButton('pct', '%', '区间收益' + titleSuffix, intervalCompare),
        toggleButton('log', '𝒍𝒐𝒈', '对数尺度' + titleSuffix, logScale)
    ];
}

function zoomButton(showDataZoom) {
    return toggleButton('zoom', '⇄', '滚动轴', showDataZoom);
}

// =============================================================================
// [重构] 2026-09-11 A方案·ChartFrame：统一图表卡片骨架（消除 6 份重复模板）
// 结构：.cell-chart > h3 + .cell-chart-body > .chart-wrapper > [above] chart [below] toolbar
// 说明：图表容器 DOM 由父组件经默认插槽提供，其 ref 仍绑定在父组件作用域，
//       故 useChart 的 chartRef 语义与改造前完全一致。
// =============================================================================
const ChartFrame = {
    name: 'ChartFrame',
    props: {
        cell: { type: Object, required: true },
        isFullscreen: { type: Boolean, default: false },
        buttons: { type: Array, default: () => [] },
        extraClass: { type: String, default: '' },
        wrapperClass: { type: String, default: '' }
    },
    template: `
        <div class="cell-chart" :class="[extraClass, { 'chart-zoomed': isFullscreen }]">
            <h3 v-if="cell.title">{{ cell.title }}</h3>
            <div class="cell-chart-body">
                <div class="chart-wrapper" :class="wrapperClass">
                    <slot name="above"></slot>
                    <slot></slot>
                    <slot name="below"></slot>
                    <chart-toolbar :buttons="buttons"><slot name="toolbar"></slot></chart-toolbar>
                </div>
            </div>
        </div>`
};

// =============================================================================
// 第二部分：图表组件
// =============================================================================

// ---------- GenericChart - 通用图表 ----------
const GenericChart = {
    name: 'GenericChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const showDataZoom = ref(false);
        const showBarLabel = ref(true);         // Bar/柱状图：显示数值标签
        const showScatterLabel = ref(false);    // Scatter/散点图：显示名称标签
        const logScale = ref(false);            // Y轴对数尺度
        let lastPctWarnKey = null;              // [新增] 2026-09-11 % 基准诊断提示去重（% 关闭时重置）
        const { isFullscreen, toggleFullscreen } = useFullscreen();

        const { chartRef, updateChart, getInstance } = useChart(props, {
            buildOption: (extracted, colors) => {
                // [调整] 2026-11-19 分支 / 轴规则 / 样式判据一律按族（chart_family）；
                //   chart_type（= series[0].type）在本函数内已无消费点，故不再读取
                //   （注意：StackedChart 仍在用它判断 isBarChart —— 待其也切族判定后即可全线退役）
                const chartFamily = extracted.chart_family || resolveChartFamily(extracted.series);
                const rawSeries = extracted.series || [];  // 原始数据（不被修改）
                const option = { color: colors, series: rawSeries };
                // [调整] 2026-11-19 分支判据由 chart_type（=series[0].type）改为 chart_family：
                //   原先 K 线不在首位会掉进 line 分支（K 线被当折线画），族判定与顺序无关
                if (chartFamily === 'line' || chartFamily === 'bar') {
                    const isBarChart = chartFamily === 'bar';
                    // [S1-b] 2026-11-19 这里只写"引擎必需/独占"（type / data / grid / legend.data）；
                    //   boundaryGap、yAxis.scale、legend 布局、tooltip 形式改由 buildOptionDefaults
                    //   在**缺省时**补 —— 用户写在 set_global_opts 里的同名项优先
                    option.xAxis = { type: 'category', data: extracted.xAxis };
                    // [调整] 2026-09-18 取消 %/log 互斥：两者可同时开启
                    //   （bar 仍不支持 log —— 从 0 起步的语义要求，与 % 无关）
                    const useLog = logScale.value && chartFamily !== 'bar';
                    // [新增] 2026-09-18 记录 % 是否实际生效，供下方 log 块决定叠加口径（仅 line/area 有 %）
                    const pctApplied = intervalCompare.value && chartFamily === 'line';
                    option.yAxis = { type: 'value' };
                    option.grid = CHART_AXIS_RULES.grid.build(showDataZoom.value);
                    option.legend = { data: rawSeries.map(s => ({ name: s.name, icon: 'rect' })) };

                    // === 区间收益：基于滚动区间将原始数据转为累计收益百分比（仅 line/area） ===
                    // [重构] 2026-09-11 A方案：数据变换迁移到模块级 intervalReturns
                    //   修复原实现的 .filter(!isNaN) 会缩短数组 → 与 xAxis 索引错位的问题（现为长度守恒，非法值→null）
                    let displaySeries = rawSeries;  // 默认不转换
                    if (pctApplied) {
                        // [修复] 2026-11-19 基准与目录只取 **line 系列**：混合图（line+scatter）中若首系列是
                        //   散点，dataLen / xData 会取到散点的 [x,y] → 基准错位、类目轴变成 1/2/3
                        const pctRef = rawSeries.find(s => resolveSeriesType(s, chartFamily) === 'line') || rawSeries[0];
                        const dataLen = pctRef?.data?.length || 0;
                        // [修复] 如果没有启用滚动轴，默认用 0-100%（从第一个数据点开始）
                        const startPercent = showDataZoom.value ? intervalStart.value : 0;
                        const startIdx = Math.floor(dataLen * startPercent / 100);
                        const baseIdx = startIdx > 0 ? startIdx - 1 : 0;  // 基准点：可见起点前一个数据点

                        // [修复] 区间收益模式：保留原始xAxis日期，仅在pyecharts 2D格式且原始xAxis为空时才从data提取
                        const firstDataPoint = pctRef?.data?.[0];
                        const is2DFormat = Array.isArray(firstDataPoint) && firstDataPoint.length >= 2;
                        const xData = is2DFormat ? (pctRef?.data || []).map(v => v[0]) : extracted.xAxis;
                        option.xAxis = {
                            type: 'category', boundaryGap: false, data: xData
                        };

                        // [核心修复] 使用 Array.from() 创建新数组，避免 Proxy 对象引用问题
                        // [新增] 2026-09-11 同步收集基准诊断（不改变数值行为）
                        const pctWarns = [];
                        displaySeries = Array.from(rawSeries).map(s => {
                            // [修复] 2026-11-19 只对 line 系列做 % 换算：散点([x,y])/K线([开,收,低,高])
                            //   被 toNumeric 取 v[1] 当数值算，坐标语义会被静默毁掉
                            //   （与"把 K 线四元组当数值"同一类问题）
                            if (resolveSeriesType(s, chartFamily) !== 'line') return { ...s };
                            const r = intervalReturnsWithMeta(s.data, baseIdx);
                            if (r.warn) pctWarns.push({ warn: r.warn, name: s.name });
                            // [修复] 2026-11-19 保留 payload 声明（{...s}）：原先只搬 name/type/stack/data，
                            //   面积图一旦点开 % 就丢 areaStyle → 填充消失（与单类型路径同构的白名单）
                            return { ...s, data: r.data };
                        });
                        // [新增] 2026-09-11 潜在错误提示：同一异常在本次 % 开启期间只弹一次
                        if (pctWarns.length) {
                            const warnKey = pctWarns[0].warn.code;
                            if (warnKey !== lastPctWarnKey) {
                                lastPctWarnKey = warnKey;
                                const extra = pctWarns.length > 1 ? `（另有 ${pctWarns.length - 1} 条同类）` : '';
                                // 单系列不带前缀，多系列才标明是哪条（控制文案长度，3 秒内可读）
                                showPctWarnToast(baseWarnText(pctWarns[0].warn, rawSeries.length > 1 ? pctWarns[0].name : null) + extra);
                            }
                        }

                        // Y轴百分比标注，区间收益模式固定从0%起步
                        option.yAxis = {
                            type: 'value', scale: false,
                            axisLabel: { formatter: '{value}%' }
                        };
                    }

                    // [调整] 2026-09-18 log 只改 y 轴（用户规范：**log 不能改数据，影响数据的只有口径类按钮**）
                    //   原「数据取 log10 + 轴标签/tooltip 反解」整套已硬删除（迁移表见文件头 v2.6）——
                    //   那是"用数据变换模拟轴尺度"，违反分层；且与 % 叠加时还要再做一次 log10(1+R/100)。
                    //   现在只覆盖 yAxis：数据保持原样（原值 / 区间收益%），故 tooltip / 轴标签都无需反解。
                    //   min/max 必须显式给：实测原生 log 轴 auto 模式按 10 的幂取 extent（窄幅 1.00~1.20
                    //   仅占绘图区 7.0% 高度、曲线贴底）；给 dataMin/dataMax 后自适应到数据范围（88%）。
                    //   非正值不做任何处理（既有边界：前端不判断数据类型、不降级、不阻断、不改数值结果）。
                    if (useLog) {
                        option.yAxis = { ...option.yAxis, type: 'log', min: 'dataMin', max: 'dataMax' };
                    }

                    // [新增] 2026-11-19 类型一致性探测：size<=1 走单类型构造，size>1 启用
                    //   "逐系列保留类型 + 逐系列样式"（Line.overlap(Bar) 等）
                    const seriesTypes = new Set(displaySeries.map(s => resolveSeriesType(s, chartFamily)));
                    const isMixed = seriesTypes.size > 1;

                    // 统一构建 series（displaySeries 可能是原始数据或转换后的数据）
                    option.series = displaySeries.map((s, i) => {
                        
                        const st = resolveSeriesType(s, chartFamily);
                        if (!isMixed) {
                            // [修复] 2026-11-19 单类型路径同样保留 payload 声明（{...s}）：
                            //   原写法 { name, type, data } 只搬 3 个字段 → areaStyle / symbol /
                            //   symbolSize / lineStyle / markLine 全被吞掉；而补偿语句
                            //   `if (chartType === 'area')` 依赖伪类型 'area'（series.type 恒为
                            //   'line'）永不成立，导致 nb.chart('area') 静默退化成折线。
                            //   仍由引擎覆盖（"引擎独占"）：smooth / showSymbol / bar 的 itemStyle 与 label
                            const baseOption = { ...s, name: s.name, type: st, data: s.data };
                            if (s.stack) baseOption.stack = s.stack;
                            if (st === 'line') {
                                applyLineSmooth(baseOption);
                                baseOption.showSymbol = false;
                            }
                            if (isBarChart) baseOption.itemStyle = { color: rawSeries.length === 1 && !s.stack ? function(params) { return params.value >= 0 ? colors[0] : colors[1]; } : colors[i % colors.length], borderRadius: [4, 4, 0, 0] };
                            if (st === 'bar') baseOption.label = { show: showBarLabel.value, position: 'top' };
                            return baseOption;
                        }
                        // === 类型混杂：保留 pyecharts 属性（symbol/symbolSize/stack…）+ 按各自 type 给样式 ===
                        const mixedOption = applySeriesStyleByType({ ...s, type: st }, st, {
                            color: colors[i % colors.length],
                            colors: colors,
                            showBarLabel: showBarLabel.value,
                            singleBar: rawSeries.length === 1 && !s.stack
                        });
                        if (s.stack) mixedOption.stack = s.stack;
                        return mixedOption;
                    });

                    // [新增] 2026-11-19 叠加的散点也要有气泡尺寸/名称标签（原先只在纯散点分支生效）
                    decorateScatterSeries(option, showScatterLabel.value);
                    
                } else if (chartFamily === 'scatter') {
                    // [修复] 2026-06-16 保留 pyecharts 输出的轴名/轴属性，前端只补 type 和 data
                    const hasXData = extracted.xAxis && extracted.xAxis.length > 0;
                    const pyXAxis = (extracted.raw && extracted.raw.xAxis && extracted.raw.xAxis[0]) || {};
                    const pyYAxis = (extracted.raw && extracted.raw.yAxis && extracted.raw.yAxis[0]) || {};
                    option.xAxis = { ...pyXAxis, type: hasXData ? 'category' : 'value', data: hasXData ? extracted.xAxis : [] };
                    option.yAxis = { ...pyYAxis, type: 'value' };
                    option.grid = CHART_AXIS_RULES.grid.build(showDataZoom.value);

                    // [重构] 2026-11-19 气泡尺寸(检测 value.length===3 自动启用) + 名称标签(按钮控制)
                    //   抽到 decorateScatterSeries —— 纯散点图行为与原内联实现等价，
                    //   叠加场景（K线/折线 + 散点）也能复用
                    decorateScatterSeries(option, showScatterLabel.value);

                    option.tooltip = {
                        trigger: 'item',
                        formatter: function(p) {
                            const v = p.data;
                            // [新增] 2026-08-04 自动识别坐标维度名（来自 series.dimensions 配置）
                            // ECharts 5.3+ 回调参数提供 dimensionNames；过滤内置维度名后即自定义维度名
                            const builtin = ['x', 'y', 'name', 'value', 'seriesName', 'seriesId',
                                             'dataIndex', 'dataType', 'dimension', 'encode'];
                            const dims = (p.dimensionNames || []).filter(function(d) {
                                return typeof d === 'string' && d && builtin.indexOf(d) === -1;
                            });
                            if (v && v.name !== undefined && Array.isArray(v.value)) {
                                if (dims.length >= 2) {
                                    return v.name + '<br/>' + dims[0] + ': ' + v.value[0]
                                         + '<br/>' + dims[1] + ': ' + v.value[1];
                                }
                                return v.name + ' (' + v.value[0] + ', ' + v.value[1] + ')';
                            }
                            if (Array.isArray(v) && v.length >= 2) {
                                return '(' + v[0] + ', ' + v[1] + ')';
                            }
                            return (p.name || '') + ': ' + p.value;
                        }
                    };
                } else if (chartFamily === 'candlestick') {
                    // [重构] 2026-05-30 K线图：使用共享规则配置坐标
                    option.xAxis = { type: 'category', boundaryGap: CHART_AXIS_RULES.xAxis.boundaryGap('candlestick'), data: extracted.xAxis };
                    option.yAxis = { type: 'value', scale: CHART_AXIS_RULES.yAxis.scale('candlestick') };
                    option.grid = CHART_AXIS_RULES.grid.build(showDataZoom.value);
                    // [修复] 2026-11-19 不再强转 type：K线图允许叠加 line/scatter/bar。
                    //   原先 `type:'candlestick'` 硬覆盖所有 series —— 均线(1D 数值)/散点([x,y]) 与
                    //   candlestick 解析器不匹配，被 ECharts **静默丢弃**（零抛错、零 console），
                    //   表现为"K 线正常、叠加层无声消失"。
                    //   用 {...s} 而非 {name,type,data}：保住 pyecharts 的 symbol/symbolSize/stack 等
                    //   （实测散点 symbol:'pin' 就靠这条）
                    option.series = rawSeries.map((s, i) => {
                        const st = resolveSeriesType(s, 'candlestick');
                        return applySeriesStyleByType({ ...s, type: st }, st, {
                            color: colors[i % colors.length],
                            colors: colors,
                            showBarLabel: showBarLabel.value,
                            singleBar: false
                        });
                    });
                    // [新增] 2026-11-19 该分支原先缺 legend / tooltip：
                    //   纯 K 线既无图例也无悬浮提示（实测 getOption().tooltip 为空 → 组件未创建）
                    // [S1-b] legend 只给 data（引擎独占，须与系列同名）；布局与 tooltip 形式交给
                    //   buildOptionDefaults（缺省时补 → 用户声明的 cross / top 优先）
                    option.legend = { data: rawSeries.map(s => ({ name: s.name, icon: 'rect' })) };
                    decorateScatterSeries(option, showScatterLabel.value);
                }

                // [修复] 2026-05-27 dataZoom 对所有支持图表类型生效
                // [调整] 2026-11-19 白名单改按族判定（原按 series[0].type，K 线非首位会漏/多判）
                if (showDataZoom.value && XY_FAMILIES.includes(chartFamily)) {
                    // [区间收益] 开启时保留当前滑块位置，不重置为 0-100
                    const dzStart = intervalCompare.value ? intervalStart.value : 0;
                    const dzEnd = intervalCompare.value ? intervalEnd.value : 100;
                    option.dataZoom = [
                        { type: 'inside', xAxisIndex: [0], start: dzStart, end: dzEnd },
                        { type: 'slider', show: true, xAxisIndex: [0], start: dzStart, end: dzEnd, bottom: 10, height: 20 }
                    ];
                } else {
                    option.dataZoom = [];  // 显式清空,避免setOption合并残留
                }
                // [S1-b] 2026-11-19 声明合并：payload 声明做基线，上面算出的 option 作为 patch
                //   （引擎必需/独占），buildOptionDefaults 在**缺省**时补（用户声明优先）。
                //   至此 set_global_opts 的成果才开始生效：yAxis.min/max/name、xAxis.name、
                //   legend 位置、tooltip 形式（含 K 线的 cross）。
                //   散点图设计上无图例（数据点自带名称标签），而 pyecharts 总会写一份 legend.data。
                //   [修正] 2026-11-19 只在 legend 确属"自动生成"时才丢弃（isAutoLegend）；
                //   用户用 set_global_opts 显式配过 legend（top/orient/…）则保留其声明
                const omit = (chartFamily === 'scatter' && isAutoLegend(extracted.raw && extracted.raw.legend))
                    ? ['legend'] : null;
                const merged = composeOption(extracted.raw, option, buildOptionDefaults(chartFamily, rawSeries), omit);
                // [优化] 2026-12-11 log 轴标签精度：放在 composeOption **之后**补默认值 ——
                //   此时 payload 的 axisLabel 已合入，helper 只在缺省时补（用户声明优先）；
                //   若写在 log 块里（patch），会覆盖用户在 set_global_opts 里声明的 formatter。
                //   % + log 叠加时 % 已写入 '{value}%'，helper 自动跳过，保持百分比标签。
                //   判据与上方 log 块等价：log 按钮只对 line 族开放（bar 从 0 起步、K线/散点无此按钮），
                //   故此处用 chartFamily==='line' 判定，避免读取 if 块内的局部 useLog。
                if (logScale.value && chartFamily === 'line') applyLogAxisLabel(merged.yAxis);
                // [新增] 2026-11-19 形状护栏：type↔数据形状矛盾时报警（只报告，不改数据/类型）
                checkSeriesShape(merged.series);
                return { ...COMMON_CHART_OPTIONS, ...merged };
            }
        });

        watch([showDataZoom, showBarLabel, showScatterLabel, logScale], updateChart);

        // [重构] 2026-08-12 区间收益逻辑移入 useIntervalCompare composable
        // 原 handleDataZoom/watch(intervalCompare)/onUnmounted 清理三块被统一收纳
        // [重构] 2026-09-11 A方案：改用 useChart 暴露的实例取值器，去掉 getInstanceByDom 依赖
        const { intervalCompare, intervalStart, intervalEnd } = useIntervalCompare(getInstance, updateChart);

        // [新增] 2026-09-11 % 关闭时重置基准诊断去重，便于下次开启再次提醒
        watch(intervalCompare, (val) => { if (!val) lastPctWarnKey = null; });

        // [重构] 2026-06-16 声明式 toolbar 按钮配置
        // [重构] 2026-09-11 A方案：改用按钮工厂（fsButton/toggleButton/pctLogButtons/zoomButton）
        const toolbarButtons = computed(() => {
            const charts = props.cell.content?.charts;
            // [调整] 2026-11-19 按钮按"族"给出（原先按 series[0].type）：
            //   K 线非首位时会冒出 %/log 按钮 —— 点了会把 [开,收,低,高] 当数值算，K 线直接消失
            const family = resolveChartFamily(charts?.series);
            const btns = [fsButton(isFullscreen, toggleFullscreen)];
            if (family === 'scatter') {
                // [修复] 2026-09-11 原 hasNames 判断的 xAxis 分支恒真导致"名"按钮几乎总显示，改为只看数据点是否带 name
                const firstData = charts?.series?.[0]?.data;
                const hasNames = Array.isArray(firstData) && firstData.some(d => d && d.name !== undefined);
                if (hasNames) btns.push(toggleButton('name', '名', '显示名称', showScatterLabel));
            }
            if (family === 'bar') {
                btns.push(toggleButton('val', 'V', '显示数值', showBarLabel));
            }
            if (family === 'line') {
                // [调整] 2026-09-18 取消 %/log 互斥：两个按钮各自独立，可同时开启（叠加口径见 buildOption）
                btns.push(...pctLogButtons(intervalCompare, logScale));
            }
            btns.push(zoomButton(showDataZoom));
            return btns;
        });

        // [调整] 2026-11-19 对外暴露的类型也改按族判定（键名保留 chartType 以免影响潜在消费方）
        return { chartRef, showDataZoom, showBarLabel, logScale, isFullscreen, toggleFullscreen, intervalCompare, toolbarButtons, chartType: computed(() => resolveChartFamily(props.cell.content?.charts?.series)) };
    },
    template: `
        <chart-frame :cell="cell" :is-fullscreen="isFullscreen" :buttons="toolbarButtons">
            <div ref="chartRef" class="chart-container chart-container-main"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '400px' }"></div>
        </chart-frame>
    `
};

// ---------- PieChart ----------
const PieChart = {
    name: 'PieChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const pieShowValue = ref(true);
        const pieShowPercent = ref(true);

        const { chartRef, refreshChart } = useChart(props, {
            buildOption: (extracted, colors) => {
                const data = extracted.series[0]?.data || [];
                let labelFormatter = '{b}';
                if (pieShowValue.value && pieShowPercent.value) labelFormatter = '{b}\n{c} ({d}%)';
                else if (pieShowValue.value) labelFormatter = '{b}\n{c}';
                else if (pieShowPercent.value) labelFormatter = '{b}\n({d}%)';
                return {
                    ...COMMON_CHART_OPTIONS,
                    color: colors,
                    legend: { data: data.map((item, i) => ({ name: item.name, itemStyle: { color: colors[i % colors.length] } })), top: 10, left: 'center', orient: 'horizontal' },
                    series: [{ type: 'pie', data: data, radius: ['40%', '70%'], center: ['45%', '55%'], label: { show: true, formatter: labelFormatter }, labelLine: { show: true, length: 15, length2: 10 }, emphasis: { label: { show: true, fontSize: 14, fontWeight: 'bold' } } }]
                };
            }
        });

        watch([pieShowValue, pieShowPercent], refreshChart);

        // [重构] 2026-09-11 A方案：切换按钮改用工厂
        const toolbarButtons = computed(() => [
            toggleButton('val', 'V', '显示数值', pieShowValue),
            toggleButton('pct', '%', '显示百分比', pieShowPercent),
        ]);

        return { chartRef, pieShowValue, pieShowPercent, toolbarButtons };
    },
    template: `
        <chart-frame :cell="cell" :buttons="toolbarButtons">
            <div ref="chartRef" class="chart-container chart-container-main"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '400px' }"></div>
        </chart-frame>
    `
};

// ---------- HeatmapChart ----------
const HeatmapChart = {
    name: 'HeatmapChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const heatmapShowData = ref(true);
        const heatmapMultiplier = ref(1);
        const { isFullscreen, toggleFullscreen } = useFullscreen();

        const { chartRef, updateChart } = useChart(props, {
            buildOption: (extracted, colors) => {
                const rawData = extracted.series[0]?.data || [];
                const multiplier = heatmapMultiplier.value;
                const HEATMAP_COLORS = ['#313695', '#4575b4', '#74add1', '#abd9e9', '#e0f3f8', '#ffffbf', '#fee090', '#fdae61', '#f46d43', '#d73027', '#a50026'];
                let minValue = Infinity, maxValue = -Infinity;
                const displayData = rawData.map(d => { const scaled = d[2] * multiplier; if (scaled < minValue) minValue = scaled; if (scaled > maxValue) maxValue = scaled; return [d[0], d[1], scaled]; });
                const valueRange = maxValue - minValue;
                let step = 0.01, decimalPlaces = 2;
                if (valueRange >= 10) { step = 5; decimalPlaces = 0; }
                else if (valueRange >= 1) { step = 0.5; decimalPlaces = 1; }
                const visualMin = Math.floor(minValue / step) * step;
                const visualMax = Math.ceil(maxValue / step) * step;
                return {
                    ...COMMON_CHART_OPTIONS,
                    grid: { left: '10%', right: '18%', top: '10%', bottom: '12%' },
                    xAxis: { type: 'category', data: extracted.xAxis, splitArea: { show: true } },
                    yAxis: { type: 'category', data: extracted.yAxis, splitArea: { show: true } },
                    visualMap: { min: visualMin, max: visualMax, range: [visualMin, visualMax], calculable: true, orient: 'vertical', right: '2%', top: 'center', text: [visualMax.toFixed(decimalPlaces) + ' (×' + multiplier + ')', visualMin.toFixed(decimalPlaces) + ' (×' + multiplier + ')'], inRange: { color: HEATMAP_COLORS } },
                    // [优化] 2026-07-29 添加 tooltip，悬停显示 月份 + 行业 + 超额收益
                    tooltip: {
                        trigger: 'item',
                        formatter: function(params) {
                            var xLabel = extracted.xAxis[params.data[0]];
                            var yLabel = extracted.yAxis[params.data[1]];
                            var val = params.data[2];
                            return xLabel + '<br/>' + yLabel + ': ' + val.toFixed(4);
                        }
                    },
                    series: [{ type: 'heatmap', data: displayData, label: { show: heatmapShowData.value, formatter: params => params.value[2].toFixed(2) }, emphasis: { itemStyle: { shadowBlur: 10 } } }]
                };
            }
        });

        watch([heatmapShowData, heatmapMultiplier], () => { updateChart(); });

        // [重构] 2026-09-11 A方案：按钮改用工厂
        const toolbarButtons = computed(() => [
            fsButton(isFullscreen, toggleFullscreen),
            toggleButton('val', 'V', '显示数值', heatmapShowData),
        ]);

        return { chartRef, heatmapShowData, heatmapMultiplier, isFullscreen, toggleFullscreen, toolbarButtons };
    },
    template: `
        <chart-frame :cell="cell" :is-fullscreen="isFullscreen" :buttons="toolbarButtons" extra-class="heatmap">
            <div ref="chartRef" class="chart-container chart-container-main"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '400px' }"></div>
            <template #toolbar>
                <select class="tool-select" v-model.number="heatmapMultiplier" title="数据缩放">
                    <option value="1000">x1000</option>
                    <option value="100">x100</option>
                    <option value="10">x10</option>
                    <option value="1">原始</option>
                    <option value="0.1">1/10</option>
                    <option value="0.01">1/100</option>
                </select>
            </template>
        </chart-frame>
    `
};

// ---------- StackedChart ----------
// 【识别逻辑】父组件 ChartContainer 检测到 series 中有 stack 属性时，使用此组件
// 【关键问题】堆叠柱状图必须使用 scale: false 强制从0开始，否则小数值系列会被压缩看不见
const StackedChart = {
    name: 'StackedChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const stackNormalize = ref(false);
        const stackShowRaw = ref(true);
        const stackShowPercent = ref(false);
        const { isFullscreen, toggleFullscreen } = useFullscreen();

        const { chartRef, updateChart } = useChart(props, {
            buildOption: (extracted, colors) => {
                const chartType = extracted.chart_type;
                const series = extracted.series || [];
                const { normalize, showRaw, showPercentStack } = { normalize: stackNormalize.value, showRaw: stackShowRaw.value, showPercentStack: stackShowPercent.value };
                
                // 【数据处理】提取原始数据并计算每列总和（用于百分比计算）
                const rawData = series.map(s => [...(s.data || [])]);
                const dataLength = rawData[0]?.length || 0;
                const totals = new Array(dataLength).fill(0);
                rawData.forEach(sData => { sData.forEach((v, i) => { totals[i] = (totals[i] || 0) + (v || 0); }); });
                
                // 【标签格式化】支持显示原始值、百分比或两者
                const buildLabelFormatter = (rawData, totals, showRaw, showPercent) => (seriesIndex) => (params) => {
                    const rawValue = rawData[seriesIndex][params.dataIndex];
                    const total = totals[params.dataIndex];
                    const percent = total > 0 ? (rawValue / total * 100).toFixed(2) : 0;
                    if (showRaw && showPercent) return `${rawValue}\n(${percent}%)`;
                    else if (showRaw) return String(rawValue);
                    else if (showPercent) return `${percent}%`;
                    return '';
                };
                
                // 【提示框格式化】显示总计和各系列详情
                const buildTooltipFormatter = (rawData, totals, showRaw, showPercent) => (params) => {
                    const xValue = params[0].axisValue;
                    const total = totals[params[0].dataIndex];
                    let result = `<strong>${xValue}</strong><br/><div style="color:#666;margin-bottom:4px;">总计: ${total}</div>`;
                    params.forEach(p => {
                        const rawValue = rawData[p.seriesIndex][p.dataIndex];
                        const percent = total > 0 ? (rawValue / total * 100).toFixed(2) : 0;
                        let label = `${p.seriesName}: `;
                        if (showRaw && showPercent) label += `${rawValue} (${percent}%)`;
                        else if (showRaw) label += rawValue;
                        else if (showPercent) label += `${percent}%`;
                        else label += rawValue;
                        result += `${p.marker} ${label}<br/>`;
                    });
                    return result;
                };
                
                const labelFormatter = buildLabelFormatter(rawData, totals, showRaw, showPercentStack);
                const tooltipFormatter = buildTooltipFormatter(rawData, totals, showRaw, showPercentStack);
                
                let displaySeries, yAxisConfig;
                const isBarChart = chartType === 'bar';
                
                if (normalize) {
                    // 【归一化模式】数据转为百分比，Y轴固定0-100
                    // [调整] 2026-09-11 精度统一为 2 位小数（原为原始浮点，轴标签/tooltip 显示过长）
                    displaySeries = series.map((s, i) => ({ ...s, data: rawData[i].map((v, j) => totals[j] > 0 ? parseFloat((v / totals[j] * 100).toFixed(2)) : 0), type: chartType }));
                    yAxisConfig = { type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%' } };
                } else {
                    // 【原始数据模式】关键：柱状图必须从0开始
                    displaySeries = series.map((s, i) => ({ ...s, data: [...rawData[i]], type: chartType }));
                    
                    // 【关键修复】堆叠柱状图必须强制从0开始，否则小数值系列（如72 vs 172）会被压缩看不见
                    // scale: true 会让Y轴自适应最小值，导致小数值几乎不可见
                    yAxisConfig = {
                        type: 'value',
                        scale: CHART_AXIS_RULES.yAxis.scale(chartType),  // 柱状图禁用自适应，强制从0开始
                        boundaryGap: isBarChart ? [0, '10%'] : ['10%', '10%']  // 柱状图底部无间隙
                    };
                }
                const legendCount = series.length;
                const legendType = legendCount > 10 ? 'scroll' : 'plain';

                // [S1-b] 2026-11-19 payload 声明为基线（composeOption）：用户写在 set_global_opts
                //   里的 yAxis.min/max/name、legend 位置、tooltip 形式得以保留；引擎只覆盖必需项。
                //   patch   = 引擎必需/独占（type/data/color/grid/legend.data/series/归一化的 yAxis）
                //   defaults= 引擎默认（boundaryGap / legend.top|type|width / tooltip.trigger…）
                const patch = {
                    color: colors,
                    xAxis: { type: 'category', data: extracted.xAxis },
                    yAxis: yAxisConfig,
                    grid: { left: 8, right: 40, bottom: 5, top: legendCount > 10 ? 32 : 40, containLabel: true },
                    legend: { data: series.map(s => ({ name: s.name, icon: 'rect' })) },
                    tooltip: { formatter: tooltipFormatter },
                    series: displaySeries.map((s, i) => {
                        // [修复] 2026-11-19 保留 payload 声明（{...s}）：原白名单只搬 name/type/data/stack，
                        //   堆叠面积图的 areaStyle 被吞 → 填充消失；同时删除依赖伪类型 'area' 的死分支
                        const baseOption = {
                            ...s,
                            name: s.name,
                            type: resolveSeriesType(s, chartType),
                            data: s.data, stack: s.stack,
                            label: { show: showRaw || showPercentStack, position: 'inside', formatter: labelFormatter(i) }
                        };
                        if (baseOption.type === 'line') {
                            applyLineSmooth(baseOption);
                            baseOption.showSymbol = false;
                        }
                        if (isBarChart) baseOption.itemStyle = { color: colors[i % colors.length], borderRadius: [4, 4, 0, 0] };
                        return baseOption;
                    })
                };
                const defaults = {
                    xAxis: { boundaryGap: CHART_AXIS_RULES.xAxis.boundaryGap(chartType) },
                    legend: { top: 5, type: legendType, width: '90%', pageIconSize: 10, pageTextStyle: { fontSize: 11 } },
                    tooltip: CHART_AXIS_RULES.tooltip.build()
                };
                const option = composeOption(extracted.raw, patch, defaults);
                return { ...COMMON_CHART_OPTIONS, ...option };
            }
        });

        watch([stackNormalize, stackShowRaw, stackShowPercent], updateChart);

        // [重构] 2026-09-11 A方案：按钮改用工厂
        const toolbarButtons = computed(() => [
            fsButton(isFullscreen, toggleFullscreen),
            toggleButton('norm', '归', '归一化', stackNormalize),
            toggleButton('val', 'V', '显示数值', stackShowRaw),
            toggleButton('pct', '%', '显示百分比', stackShowPercent),
        ]);

        return { chartRef, stackNormalize, stackShowRaw, stackShowPercent, isFullscreen, toggleFullscreen, toolbarButtons };
    },
    template: `
        <chart-frame :cell="cell" :is-fullscreen="isFullscreen" :buttons="toolbarButtons">
            <div ref="chartRef" class="chart-container chart-container-main"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '400px' }"></div>
        </chart-frame>
    `
};

// ---------- PerfChart - 业绩全景（原始资产值 → 前端自动计算收益+回撤+超额）----------
const PerfChart = {
    name: 'PerfChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const { isFullscreen, toggleFullscreen } = useFullscreen();
        const datesRef = ref([]);            // [新增] 日期数组，供区间跳转使用
        const selectedRange = ref('all');    // [新增] 当前选中区间
        const logScale = ref(false);         // 对数刻度（第一面板）——语义=轴尺度；实现仍为数据变换，待改造
        // [重构] 2026-09-11 A方案：统计面板改为响应式渲染
        //   原实现用 document.getElementById('perf-stats-…').innerHTML = … 手写 DOM，与 Vue 形成两套真相源
        const statsHtml = ref('<span class="perf-stat"><em>拖拽选择区间查看统计</em></span>');

        // [新增] 2026-06-02 区间切换按钮 + 日期输入框
        const dateStart = ref('');
        const dateEnd = ref('');

        // 生成唯一 ID（必须用 ref 才能在模板中访问）
        const chartId = ref('perf-' + Math.random().toString(36).slice(2, 8));

        // ---- 主渲染：生命周期统一交给 useChart（init / dispose / resize / 主题监听 / 数据变更）----
        // [重构] 2026-09-11 A方案：原手写的 chartInstance / _updateFn / 4 个原子函数 / onMounted / onUnmounted 全部移除
        //   mode='raw'    → buildOption 直接接收原始 charts
        //   buildOption   → 内部用 readSliderZoom(getInst()) 读当前可见区间，故 setOption 后滑块位置不丢
        //   onReady(inst) → 注册 legendselectchanged / datazoom（保持"先渲染再挂监听"的原顺序，
        //                   避免首次 setOption 写 dataZoom 时误触发 datazoom 事件）
        const { chartRef, updateChart, getInstance } = useChart(props, {
            mode: 'raw',
            buildOption: (charts, colors, getInst) => {
                const series = charts.series || [];
                const dates = charts.xAxis?.[0]?.data || [];
                datesRef.value = dates;  // [新增] 存储日期供区间跳转
                if (!series.length || !dates.length) return {};

                // 提取原始资产值（长度守恒归一化，兼容 pyecharts 的 [[date, val], ...] 二维格式）
                const stratData = toNumeric1D(series[0]?.data || []);
                const benchData = series.length > 1 ? toNumeric1D(series[1]?.data || []) : null;
                const benchName = series.length > 1 ? (series[1]?.name || '基准') : '基准';
                // [修复] 2026-08-12 系列名注入 statsHTML 前转义，防 XSS
                const benchNameSafe = escapeHtml(benchName);
                const stratName = series[0]?.name || '策略';

                // [对齐] 2026-06-02 参考 return2.html：X轴始终全日期，dataZoom 控制可见区间，选区间重定基准
                const fullDates = dates;
                const n = dates.length;
                const zoom = readSliderZoom(getInst()) || { start: 0, end: 100 };
                const startIdx = Math.floor(n * zoom.start / 100);
                const endIdx = Math.min(Math.ceil(n * zoom.end / 100) - 1, n - 1);
                const baseIdx = startIdx > 0 ? startIdx - 1 : 0;

                // 策略收益：以 baseIdx 为基准，baseIdx 之前 null，之后显示累计收益
                // [修复] 2026-09-11 log 只改 Y 轴尺度，不再切换收益口径
                //   （原实现用 100*ln(v/base) 换掉数据本身，导致统计卡 +650% → +198.62%、tooltip 数值同步漂移）
                const stratRets = calcCumulativeReturns(stratData, baseIdx);
                const fullStratRets = new Array(baseIdx).fill(null).concat(stratRets.slice(baseIdx));
                const visibleStratRets = stratRets.slice(startIdx, endIdx + 1);

                // [新增] 2026-09-11 第一面板 Y 轴 log 尺度：仅变换视觉坐标 log10(1+R/100)=log10(v/v₀)，
                //   轴标签与 tooltip 反解回收益率%，源数据口径（统计卡）保持不变；
                //   第二面板（回撤，yAxisIndex=1）保持线性——回撤恒 ≤0，log 无定义
                const yAxisLog = logScale.value;
                const firstPanel = (arr) => yAxisLog ? arr.map(pctToLogCoord) : arr;

                // 策略回撤：仅可见区间净值计算，startIdx 之前 null
                const stratDD = calcDrawdown(stratData.slice(startIdx, endIdx + 1), 0);
                const fullStratDD = new Array(startIdx).fill(null).concat(stratDD);

                const seriesData = [
                    lineSeries(stratName, firstPanel(fullStratRets), { xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 2 }, areaStyle: { opacity: 0.05 } }),
                    lineSeries('回撤', fullStratDD, { xAxisIndex: 1, yAxisIndex: 1, lineStyle: { width: 2, color: '#e74c3c' }, itemStyle: { color: '#e74c3c' } })
                ];

                let visibleBenchRets = null;
                let benchDD = null;
                let fullBenchDD = null;
                if (benchData) {
                    const benchRets = calcCumulativeReturns(benchData, baseIdx);
                    const fullBenchRets = new Array(baseIdx).fill(null).concat(benchRets.slice(baseIdx));
                    visibleBenchRets = benchRets.slice(startIdx, endIdx + 1);
                    benchDD = calcDrawdown(benchData.slice(startIdx, endIdx + 1), 0);
                    fullBenchDD = new Array(startIdx).fill(null).concat(benchDD);

                    // 超额收益：可见区间策略-基准差，startIdx 之前 null
                    const excessRets = calcExcessReturns(visibleStratRets, visibleBenchRets);
                    const fullExcessRets = new Array(startIdx).fill(null).concat(excessRets);

                    seriesData.push(
                        lineSeries(benchName, firstPanel(fullBenchRets), { xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 2 } }),
                        lineSeries('超额', firstPanel(fullExcessRets), { xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 2, type: 'dashed' } }),
                        lineSeries(benchName + '回撤', fullBenchDD, { xAxisIndex: 1, yAxisIndex: 1, lineStyle: { width: 2, color: '#1890ff' }, itemStyle: { color: '#1890ff' } })
                    );
                }

                // [新增] 2026-09-11 记录做过坐标变换的 seriesIndex（tooltip 只反解第一面板；
                //   注：超额 < -100% 时 pctToLogCoord 返回 null → 该点断线，属数学必然）
                const logPanelIdx = new Set();
                if (yAxisLog) seriesData.forEach((s, si) => { if (s.yAxisIndex === 0) logPanelIdx.add(si); });

                // [重构] 2026-06-02 统计面板改用 metric-card 样式，新增超额指标
                const periodRet = visibleStratRets.length > 0 ? visibleStratRets[visibleStratRets.length - 1] : null;
                const benchPeriodRet = benchData && visibleBenchRets && visibleBenchRets.length > 0
                    ? visibleBenchRets[visibleBenchRets.length - 1] : null;
                const excessRet = (periodRet !== null && benchPeriodRet !== null)
                    ? periodRet - benchPeriodRet : null;
                const maxDD = stratDD.length > 0 ? Math.min(...stratDD.filter(d => d !== null)) : null;
                const benchMaxDD = benchDD ? Math.min(...benchDD.filter(d => d !== null)) : null;

                const fmtPct = (v) => v !== null && !isNaN(v) ? (v >= 0 ? '+' : '') + v.toFixed(2) + '%' : '—';
                const fmtDD = (v) => v !== null && !isNaN(v) ? v.toFixed(2) + '%' : '—';
                const colorCls = (v) => v !== null && !isNaN(v) ? (v >= 0 ? 'positive' : 'negative') : '';

                let statsHTML = `
                    <div class="metric-card ${colorCls(periodRet)}">
                        <div class="metric-value">${fmtPct(periodRet)}</div>
                        <div class="metric-label">组合收益</div>
                    </div>`;
                if (benchData) {
                    statsHTML += `
                    <div class="metric-card ${colorCls(excessRet)}">
                        <div class="metric-value">${fmtPct(excessRet)}</div>
                        <div class="metric-label">超额</div>
                    </div>`;
                }
                statsHTML += `
                    <div class="metric-card down">
                        <div class="metric-value">${fmtDD(maxDD)}</div>
                        <div class="metric-label">最大回撤</div>
                    </div>`;
                if (benchData) {
                    statsHTML += `
                    <div class="metric-card ${colorCls(benchPeriodRet)}">
                        <div class="metric-value">${fmtPct(benchPeriodRet)}</div>
                        <div class="metric-label">${benchNameSafe}</div>
                    </div>
                    <div class="metric-card down">
                        <div class="metric-value">${fmtDD(benchMaxDD)}</div>
                        <div class="metric-label">${benchNameSafe}回撤</div>
                    </div>`;
                }

                // [重构] 2026-09-11 A方案：改为写响应式 ref，由模板 v-html 渲染（不再手写 DOM）
                statsHtml.value = statsHTML;
                // [修复] 2026-07-21 拖动图表时同步更新日期输入框
                dateStart.value = dates[startIdx];
                dateEnd.value = dates[endIdx];

                // [对齐] 2026-06-02 参考 return2.html 布局：百分比 grid、axisPointer 联动、DataZoom 边距对齐
                const ECHART_PAD = { left: 60, right: 30 };
                return {
                    grid: [
                        { left: ECHART_PAD.left, right: ECHART_PAD.right, top: '14%', bottom: '33%' },
                        { left: ECHART_PAD.left, right: ECHART_PAD.right, top: '75%', bottom: '8%' }
                    ],
                    xAxis: [
                        { type: 'category', gridIndex: 0, data: fullDates, axisLabel: { show: false } },
                        { type: 'category', gridIndex: 1, data: fullDates, axisLabel: { show: false } }
                    ],
                    yAxis: [
                        { gridIndex: 0, type: 'value', name: yAxisLog ? '收益率(%) · 对数刻度' : '收益率(%)', nameLocation: 'end', nameGap: 10,
                          axisLabel: { formatter: yAxisLog ? logCoordPctLabel : '{value}%' } },
                        { gridIndex: 1, type: 'value', name: '回撤(%)', nameLocation: 'end', nameGap: 10,
                          axisLabel: { formatter: '{value}%' } }
                    ],
                    series: seriesData,
                    tooltip: {
                        trigger: 'axis',
                        formatter: params => {
                            let res = params[0].name + '<br/>';
                            params.forEach(p => {
                                if (p.data === null || p.data === undefined) return;
                                // [新增] 2026-09-11 log 模式：第一面板反解回收益率%（第二面板回撤本就线性）
                                const val = logPanelIdx.has(p.seriesIndex) ? logCoordToPct(p.data) : p.data;
                                res += p.marker + p.seriesName + ': ' + val.toFixed(2) + '%<br/>';
                            });
                            return res;
                        }
                    },
                    axisPointer: { link: [{ xAxisIndex: 'all' }] },
                    legend: (() => {
                        // [修复] 2026-06-02 保留用户图例选中状态，仅首载默认隐藏超额
                        const inst = getInst();
                        const currentOpt = (inst && inst.getOption()) || {};
                        const prev0 = currentOpt.legend && currentOpt.legend[0] && currentOpt.legend[0].selected || {};
                        const prev1 = currentOpt.legend && currentOpt.legend[1] && currentOpt.legend[1].selected || {};
                        return [
                            { data: seriesData.filter(s => s.yAxisIndex === 0).map(s => s.name), top: 35,
                              selected: Object.assign(benchData ? { '超额': false } : {}, prev0) },
                            { data: seriesData.filter(s => s.yAxisIndex === 1).map(s => s.name), top: '68%',
                              selected: prev1 }
                        ];
                    })(),
                    dataZoom: [
                        { type: 'inside', xAxisIndex: [0, 1], start: zoom.start, end: zoom.end },
                        { type: 'slider', xAxisIndex: [0, 1], start: zoom.start, end: zoom.end,
                          height: 40, bottom: 0, left: ECHART_PAD.left, right: ECHART_PAD.right }
                    ],
                    color: ['#e74c3c', '#1890ff', '#ffa500', '#52c41a', '#722ed1', '#13c2c2'],
                    animation: false
                };
            },
            // [重构] 2026-09-11 A方案：事件注册集中到此回调（实例创建 + 首次 setOption 之后）
            onReady: (instance) => {
                // [新增] 2026-06-02 图例联动：策略↔回撤 同色联动，基准↔基准回撤 同色联动
                // 注：名称从 cell 数据重新推导（buildOption 内的局部变量不可见）
                instance.on('legendselectchanged', function(params) {
                    const linked = legendLinkageMap();
                    const name = params.name;
                    const target = linked[name];
                    if (target && params.selected[name] !== undefined) {
                        instance.dispatchAction({ type: params.selected[name] ? 'legendSelect' : 'legendUnSelect', name: target });
                    }
                });

                // dataZoom 事件
                // [修复] 2026-08-12 重入保护：updateChart → setOption 若再触发 datazoom 可能递归，显式拦截
                let _updatingDataZoom = false;
                instance.on('datazoom', () => {
                    if (_updatingDataZoom) return;
                    selectedRange.value = null;  // 手动拖拽 → 取消按钮高亮
                    _updatingDataZoom = true;
                    try { updateChart(); } finally { _updatingDataZoom = false; }
                });
            }
        });

        // [重构] 2026-09-11 图例 ↔ 对应回撤系列的联动映射（原为 renderChart 内联对象）
        const legendLinkageMap = () => {
            const series = props.cell.content?.charts?.series || [];
            const stratName = series[0]?.name || '策略';
            const map = { [stratName]: '回撤', '回撤': stratName };
            if (series.length > 1) {
                const benchName = series[1]?.name || '基准';
                map[benchName] = benchName + '回撤';
                map[benchName + '回撤'] = benchName;
            }
            return map;
        };

        // [新增] 2026-06-02 区间切换按钮 + 日期输入框
        const jumpToRange = (range) => {
            const instance = getInstance();
            if (!instance || !datesRef.value.length) return;
            selectedRange.value = range;
            const n = datesRef.value.length;
            if (range === 'all') {
                instance.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
                return;
            }
            const lastDate = new Date(datesRef.value[n - 1]);
            let target = new Date(lastDate);
            switch (range) {
                case '1y': target.setFullYear(target.getFullYear() - 1); break;
                case '6m': target.setMonth(target.getMonth() - 6); break;
                case '3m': target.setMonth(target.getMonth() - 3); break;
                default: return;
            }
            const ts = target.toISOString().slice(0, 10);
            let startIdx = 0;
            for (let i = 0; i < n; i++) {
                if (datesRef.value[i] >= ts) { startIdx = i; break; }
            }
            const pct = Math.max(0, (startIdx / n) * 100);
            instance.dispatchAction({ type: 'dataZoom', start: pct, end: 100 });
        };
        const jumpToDateRange = () => {
            const instance = getInstance();
            if (!instance || !datesRef.value.length) return;
            const n = datesRef.value.length;
            const sd = dateStart.value, ed = dateEnd.value;
            let startIdx = 0, endIdx = n - 1;
            for (let i = 0; i < n; i++) {
                if (datesRef.value[i] >= sd) { startIdx = i; break; }
            }
            for (let i = n - 1; i >= 0; i--) {
                if (datesRef.value[i] <= ed) { endIdx = i; break; }
            }
            if (startIdx >= endIdx) return;
            selectedRange.value = null;
            // [修复] 2026-07-21 使用 dispatchAction 触发 dataZoom 事件
            const sp = (startIdx / n) * 100;
            const ep = ((endIdx + 1) / n) * 100;
            instance.dispatchAction({ type: 'dataZoom', start: sp, end: ep });
        };

        // [新增] 2026-09-10 log 切换：保持当前可见区间重算（%↔对数收益）
        // [重构] 2026-09-11 A方案：不再维护 _updateFn 闭包引用，直接重绘（buildOption 内部读当前可见区间）
        watch(logScale, () => { if (getInstance()) updateChart(); });

        return { chartRef, chartId, isFullscreen, toggleFullscreen, selectedRange, jumpToRange, jumpToDateRange, dateStart, dateEnd, statsHtml, toolbarButtons: computed(() => [
            fsButton(isFullscreen, toggleFullscreen),
            // [修复] 2026-09-11 对数刻度：只改第一面板 Y 轴尺度（源数据口径不变，统计卡不受影响）
            toggleButton('log', '𝒍𝒐𝒈', '对数刻度', logScale),
        ]) };
    },
    template: `
        <chart-frame :cell="cell" :is-fullscreen="isFullscreen" :buttons="toolbarButtons" wrapper-class="chart-wrapper-perf">
            <template #above>
                <div class="perf-range-btns">
                    <button @click="jumpToRange('all')" :class="{ active: selectedRange === 'all' }">成立以来</button>
                    <button @click="jumpToRange('3m')" :class="{ active: selectedRange === '3m' }">近3个月</button>
                    <button @click="jumpToRange('6m')" :class="{ active: selectedRange === '6m' }">半年</button>
                    <button @click="jumpToRange('1y')" :class="{ active: selectedRange === '1y' }">1年</button>
                    <input type="date" class="perf-date-input" v-model="dateStart" @keydown.enter="jumpToDateRange" min="1990-01-01" max="2099-12-31" title="起始日期">
                    <span class="perf-date-sep">至</span>
                    <input type="date" class="perf-date-input" v-model="dateEnd" @keydown.enter="jumpToDateRange" min="1990-01-01" max="2099-12-31" title="结束日期">
                </div>
            </template>
            <div class="chart-container chart-container-main"
                 ref="chartRef" :id="'perf-chart-' + chartId"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '500px' }"></div>
            <template #below>
                <div class="perf-stats-panel" :id="'perf-stats-' + chartId" v-html="statsHtml"></div>
            </template>
        </chart-frame>
    `
};

// ---------- GridChart ----------
const GridChart = {
    name: 'GridChart',
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const showDataZoom = ref(false);
        let lastPctWarnKey = null;              // [新增] 2026-09-11 % 基准诊断提示去重（% 关闭时重置）
        // [重构] 2026-08-12 intervalCompare/intervalStart/intervalEnd 移入 useIntervalCompare
        // 判断第一个子图类型，仅 line/area 支持区间收益
        const firstGridType = computed(() => {
            const series = props.cell.content?.charts?.series || [];
            const first = series.find(s => (s.xAxisIndex ?? s.gridIndex ?? 0) === 0);
            return first?.type || 'line';
        });
        const hasIntervalCompare = computed(() =>
            ['line', 'area'].includes(firstGridType.value)
        );
        const logScale = ref(false);            // 第一子图对数尺度（只改轴；与 % 无互斥，2026-09-18 取消）
        const { isFullscreen, toggleFullscreen } = useFullscreen();

        // ---- 主渲染：生命周期统一交给 useChart ----
        // [重构] 2026-09-11 A方案：原手写的 chartInstance / initChart / handleResize /
        //   onMounted / onUnmounted / 主题监听 全部移除，改由 useChart 统一管理
        const { chartRef, updateChart, getInstance } = useChart(props, {
            mode: 'raw',
            buildOption: (charts, colors, getInst) => {
                if (!charts) return {};
                // [重构] 2026-07-21 改用模块级 getColors，由 useChart 以 colors 传入
                const option = JSON.parse(JSON.stringify(charts));
            option.color = colors;
            option.tooltip = CHART_AXIS_RULES.tooltip.build();

            // [新增] 2026-12-07 上下子图 tooltip 默认同步：link 按轴索引配对而非按日期值，
            // 故仅当各 x 轴 data 完全一致时才联动，避免 x 轴错位时把不同日期当成同一横坐标
            const axisDataOf = (ax) => {
                if (!ax || !Array.isArray(ax.data)) return null;
                return ax.data.map(v => {
                    if (v instanceof Date) return v.getTime();
                    return (v !== null && typeof v === 'object' && 'value' in v) ? v.value : v;
                });
            };
            const xAxes = option.xAxis || [];
            const refData = axisDataOf(xAxes[0]);
            if (xAxes.length > 1 && Array.isArray(refData) &&
                xAxes.every((ax, i) => {
                    if (!ax || (ax.gridIndex !== undefined && ax.gridIndex !== i)) return false;
                    const axisData = axisDataOf(ax);
                    return Array.isArray(axisData) && axisData.length === refData.length &&
                        axisData.every((v, j) => Object.is(v, refData[j]));
                })) {
                option.axisPointer = {
                    ...(option.axisPointer || {}),
                    link: (option.axisPointer && option.axisPointer.link) || [{ xAxisIndex: 'all' }],
                };
            }

            // [重构] 2026-05-30 legend 适配：pyecharts Grid 的 legend 数组 → 每个对应其 grid 位置
            if (option.legend && Array.isArray(option.legend)) {
                const grids = option.grid || [];
                option.legend = option.legend.map((leg, i) => {
                    const g = grids[i] || {};
                    // [重构] 2026-05-30 legend 在 grid 上方，高度由前端 GRID_LEGEND_HEIGHT 统一管理
                    const topPx = Math.max(0, (g.top ? parseFloat(g.top) : GRID_LEGEND_HEIGHT) - GRID_LEGEND_HEIGHT);
                    return {
                        data: (leg.data || []).map(d => ({
                            name: typeof d === 'string' ? d : (d.name || d),
                            icon: 'rect'
                        })),
                        top: topPx + 'px',
                        left: 'center',
                        textStyle: { fontSize: 11 }
                    };
                });
            } else if (option.legend) {
                const legendData = option.legend.data || [];
                option.legend.icon = 'rect';
                option.legend.width = '90%';
                if (legendData.length > 10) {
                    option.legend.type = 'scroll';
                    option.legend.pageIconSize = 10;
                    option.legend.pageTextStyle = { fontSize: 11 };
                }
            }

            // [重构] 2026-05-30 使用共享规则适配 xAxis/yAxis/series/grid
            applyGridAxisRules(option);

            // [新增] Grid 区间收益：仅转换第一个子图的 line/area series（口径类：改数据，用户显式选择）
            // [重构] 2026-09-11 A方案：数据变换迁移到模块级 intervalReturns（长度守恒，修复原 filter(NaN) 索引错位）
            // [清理] 2026-09-18 删除 firstGridPctApplied —— 它只为 log 的叠加口径服务，
            //   而 log 已改为"只覆盖 yAxis"（不再需要判断 % 是否落到第一子图）
            if (intervalCompare.value && hasIntervalCompare.value) {
                const firstGridSeries = (option.series || []).filter(s =>
                    (s.xAxisIndex ?? s.gridIndex ?? 0) === 0
                );
                if (firstGridSeries.length > 0) {
                    const dataLen = firstGridSeries[0]?.data?.length || 0;
                    const startPercent = showDataZoom.value ? intervalStart.value : 0;
                    const startIdx = Math.floor(dataLen * startPercent / 100);
                    const baseIdx = startIdx > 0 ? startIdx - 1 : 0;

                    // [修复] 强制第一个 xAxis 为 category，避免 time 类型导致时间戳错乱
                    if (option.xAxis && Array.isArray(option.xAxis) && option.xAxis[0]) {
                        option.xAxis[0] = { ...option.xAxis[0], type: 'category', boundaryGap: false };
                    }

                    if (option.yAxis && Array.isArray(option.yAxis) && option.yAxis[0]) {
                        option.yAxis[0] = { ...option.yAxis[0], axisLabel: { formatter: '{value}%' } };
                    }

                    // [新增] 2026-09-11 同步收集基准诊断（不改变数值行为）
                    const pctWarns = [];
                    option.series = (option.series || []).map(s => {
                        const idx = s.xAxisIndex ?? s.gridIndex ?? 0;
                        if (idx !== 0) return s;
                        const r = intervalReturnsWithMeta(s.data, baseIdx);
                        if (r.warn) pctWarns.push({ warn: r.warn, name: s.name });
                        return { ...s, data: r.data };
                    });
                    // [新增] 2026-09-11 潜在错误提示：同一异常在本次 % 开启期间只弹一次
                    if (pctWarns.length) {
                        const warnKey = pctWarns[0].warn.code;
                        if (warnKey !== lastPctWarnKey) {
                            lastPctWarnKey = warnKey;
                            const extra = pctWarns.length > 1 ? `（另有 ${pctWarns.length - 1} 条同类）` : '';
                            // 多子图多系列时才标明是哪条（控制文案长度，3 秒内可读）
                            showPctWarnToast(baseWarnText(pctWarns[0].warn, (option.series || []).length > 1 ? pctWarns[0].name : null) + extra);
                        }
                    }
                }
            }

            // [调整] 2026-09-18 Grid 的 log 同样**只改轴**（第一子图的 yAxis），数据与 xAxis 一概不动
            //   原实现有两处越界：① 改 option.series（log10 变换）② 改 option.xAxis[0]（强制 category）
            //   —— 二者随本次改造一并移除（xAxis 的 category 强制是 % 的既有连带适配，log 不需要）。
            //   非正值照样不做处理（前端不判断数据类型、不降级、不阻断、不改数值结果）。
            if (logScale.value && hasIntervalCompare.value) {
                if (option.yAxis && Array.isArray(option.yAxis) && option.yAxis[0]) {
                    option.yAxis[0] = { ...option.yAxis[0], type: 'log', min: 'dataMin', max: 'dataMax' };
                    // [优化] 2026-12-11 log 轴标签精度：option 来自 pyecharts payload 的克隆，
                    //   故 helper 能直接看到用户声明的 axisLabel.formatter（有则跳过；
                    //   % 模式的 '{value}%' 也被保留），只在缺省时补最多 3 位小数的默认格式。
                    applyLogAxisLabel(option.yAxis[0]);
                }
            }

            if (showDataZoom.value) {
                const gridLen = (option.grid || []).length;
                const allIdx = Array.from({length: gridLen}, (_, i) => i);
                const dzStart = intervalCompare.value ? intervalStart.value : 0;
                const dzEnd = intervalCompare.value ? intervalEnd.value : 100;
                const dc = [];
                // 一个 inside 联动所有 grid
                if (allIdx.length) dc.push({ type: 'inside', xAxisIndex: allIdx, start: dzStart, end: dzEnd });
                // 只在最后 grid 底部显示滑块，联动所有 grid
                if (allIdx.length) {
                    dc.push({ type: 'slider', show: true, xAxisIndex: allIdx,
                              start: dzStart, end: dzEnd, bottom: 6, height: 16 });
                    const lastGrid = option.grid[gridLen - 1];
                    lastGrid.bottom = 22;
                    delete lastGrid.height;
                }
                option.dataZoom = dc;
            } else {
                option.dataZoom = [];
            }
                return { ...COMMON_CHART_OPTIONS, ...option };
            }
        });

        // [重构] 2026-08-12 区间收益逻辑移入 useIntervalCompare composable
        // [重构] 2026-09-11 A方案：改用 useChart 暴露的实例取值器（去掉 getInstanceByDom），重绘统一走 updateChart
        // [修复] 2026-09-18 必须传 updateChart 作 onZoom（与 GenericChart 一致）：
        //   原实现不传、注释误以为"重绘由下方 watch 触发"——但拖拽 dataZoom 只改 intervalStart/intervalEnd，
        //   二者不在 watch 列表里 ⇒ **拖拽后 % 的基准不更新、区间收益不重算**（实测：拖到 40% 时首点仍 index 0、
        //   尾部仍是全区间值 42.79，而正确值应为 index 103、22.99）。GenericChart 一直是对的。
        //   随之从 watch 去掉 intervalCompare（它的重绘已由 composable 的 onZoom 覆盖，避免重复渲染）
        const { intervalCompare, intervalStart, intervalEnd } = useIntervalCompare(getInstance, updateChart);
        watch([showDataZoom, logScale], updateChart);

        // [新增] 2026-09-11 % 关闭时重置基准诊断去重，便于下次开启再次提醒
        watch(intervalCompare, (val) => { if (!val) lastPctWarnKey = null; });

        // [重构] 2026-09-11 A方案：按钮改用工厂（fs/独立 %log/滚动轴）
        const toolbarButtons = computed(() => {
            const btns = [fsButton(isFullscreen, toggleFullscreen)];
            if (hasIntervalCompare.value) {
                // [调整] 2026-09-18 取消 %/log 互斥：两个按钮各自独立，可同时开启（叠加口径见 buildOption）
                btns.push(...pctLogButtons(intervalCompare, logScale, '（仅第一图）'));
            }
            btns.push(zoomButton(showDataZoom));
            return btns;
        });

        return { chartRef, showDataZoom, intervalCompare, hasIntervalCompare, logScale, isFullscreen, toggleFullscreen, toolbarButtons };
    },
    template: `
        <chart-frame :cell="cell" :is-fullscreen="isFullscreen" :buttons="toolbarButtons">
            <div ref="chartRef" class="chart-container chart-container-main"
                 :style="{ width: cell.content?.width || '100%', height: cell.content?.height || '400px' }"></div>
        </chart-frame>
    `
};

// ---------- ChartRenderer - 入口组件 ----------
const ChartRenderer = {
    name: 'ChartRenderer',
    components: {
        GridChart,
        GenericChart,
        PieChart,
        HeatmapChart,
        StackedChart,
        PerfChart
    },
    props: { cell: { type: Object, required: true } },
    setup(props) {
        const chartType = computed(() => {
            const charts = props.cell.content?.charts;
            if (!charts) return 'generic';
            // [新增] 2026-06-02 perf 类型优先识别
            if (props.cell.content?.chartType === 'perf') return 'perf';
            if (Array.isArray(charts.grid) && charts.grid.length > 1) return 'grid';
            if (charts.series?.some(s => s && s.stack)) return 'stacked';
            // [调整] 2026-11-19 入口分发也按类型集合（原先只看 series[0].type）：
            //   多种类型同图时，pie/heatmap 仍优先——它们由专属组件渲染，与坐标类图表不可混排
            const types = new Set((charts.series || []).map(s => s && s.type).filter(Boolean));
            if (types.has('pie')) return 'pie';
            if (types.has('heatmap')) return 'heatmap';
            return 'generic';
        });
        return { chartType };
    },
    template: `
        <perf-chart v-if="chartType === 'perf'" :cell="cell" />
        <grid-chart v-else-if="chartType === 'grid'" :cell="cell" />
        <pie-chart v-else-if="chartType === 'pie'" :cell="cell" />
        <heatmap-chart v-else-if="chartType === 'heatmap'" :cell="cell" />
        <stacked-chart v-else-if="chartType === 'stacked'" :cell="cell" />
        <generic-chart v-else :cell="cell" />
    `
};

// =============================================================================
// 第三部分：CellRenderer 组件
// =============================================================================

const CellRenderer = {
    name: 'CellRenderer',
    components: {
        FtTable: typeof window !== 'undefined' && window.FtTable ? window.FtTable : null,
        ChartRenderer
    },
    props: {
        cell: { type: Object, required: true },
        cellId: { type: [String, Number], required: true },
        level: { type: Number, default: 0 }
    },
    setup(props) {
        // [升级] 2026-06-08 使用 marked.js 替代简单 regex，支持 GFM 表格/代码块/列表/标题等
        // [修复] 2026-06-08 trim() 去掉前导缩进，避免被 Markdown 误判为代码块
        const renderMarkdown = (content) => {
            if (!content) return '';
            try {
                // [修复] 2026-08-12 marked 无内置 sanitize，输出经白名单清洗防 XSS
                return sanitizeHTML(marked.parse(content.trim()));
            } catch (e) {
                console.warn('Markdown parse error:', e);
                return sanitizeHTML(content.replace(/\n/g, '<br>'));
            }
        };

        // [新增] 2026-08-12 html cell 输出经 sanitizeHTML 清洗，防 XSS
        const renderHTML = (content) => sanitizeHTML(content || '');

        const getMetricClass = (value) => {
            if (typeof value !== 'string') return '';
            if (value.includes('%')) { const num = parseFloat(value); if (!isNaN(num)) return num >= 0 ? 'positive' : 'negative'; }
            return '';
        };

        const getTableCols = (cell) => {
            if (cell.options?.columns) return cell.options.columns.map(col => typeof col === 'string' ? { field: col, title: col } : { field: col.field, title: col.title || col.field });
            if (cell.content && cell.content.length > 0) return Object.keys(cell.content[0]).map(key => ({ field: key, title: key }));
            return [];
        };

        const getTableOptions = (cell) => {
            const opts = {};
            if (cell.options?.freeze) opts.freeze = cell.options.freeze;
            if (cell.options?.heatmap) opts.heatmap = cell.options.heatmap;
            if (cell.options?.page !== undefined) opts.page = cell.options.page;
            return opts;
        };

        // [重构] 2026-09-11 A方案：折叠状态改为组件本地状态，不再 mutate prop（原 cell.options.collapsed = !…）
        //   数据源保持只读；"是否可折叠"仍由 cell.options.collapsed !== undefined 判定
        const collapsed = ref(props.cell.options?.collapsed === true);
        const toggleSection = () => {
            if (props.cell.options?.collapsed === undefined) return;
            collapsed.value = !collapsed.value;
            // 折叠会改变容器高度与图表宽度，补发一次全局 resize（原行为保留）
            nextTick(() => {
                window.dispatchEvent(new Event('resize'));
            });
        };

        return { renderMarkdown, renderHTML, getMetricClass, getTableCols, getTableOptions, collapsed, toggleSection };
    },

    template: `
        <!-- Section -->
        <div v-if="cell.type === 'section'" class="section" :class="{ 'nested-section': level > 0, 'collapsible-section': cell.options?.collapsed !== undefined }" :id="'section-' + cellId">
            <div v-if="cell.title" class="section-title" :class="{ 'collapsible-header': cell.options?.collapsed !== undefined }" @click="toggleSection">
                <span>{{ cell.title }}</span>
                <span v-if="cell.options?.collapsed !== undefined" class="collapse-icon">{{ collapsed ? '▶' : '▼' }}</span>
            </div>
            <div class="section-content" v-show="!collapsed">
                <cell-renderer v-for="(subCell, idx) in cell.children" :key="idx" :cell="subCell" :cell-id="cellId + '-' + idx" :level="level + 1"></cell-renderer>
            </div>
        </div>

        <!-- 其他类型 -->
        <div v-else class="cell">
            <!-- 标题 -->
            <div v-if="cell.type === 'title'" class="cell-title">
                <h1 v-if="cell.options?.level === 1">{{ cell.content }}</h1>
                <h2 v-else-if="cell.options?.level === 2">{{ cell.content }}</h2>
                <h3 v-else>{{ cell.content }}</h3>
            </div>

            <!-- 文本 -->
            <div v-else-if="cell.type === 'text'" class="cell-text" :style="cell.options?.color ? { color: cell.options.color } : {}">{{ cell.content }}</div>

            <!-- Markdown -->
            <div v-else-if="cell.type === 'markdown'" class="markdown-content" v-html="renderMarkdown(cell.content)"></div>

            <!-- 代码 -->
            <div v-else-if="cell.type === 'code'" class="code-block">
                <div class="code-header">{{ cell.content?.lang || 'Python' }}</div>
                <div class="code-input"><pre>{{ cell.content?.code }}</pre></div>
                <div v-if="cell.content?.output" class="code-output">{{ cell.content.output }}</div>
            </div>

            <!-- 表格 -->
            <div v-else-if="cell.type === 'table'" class="cell-table">
                <h3 v-if="cell.title">{{ cell.title }}</h3>
                <div v-if="!cell.content || cell.content.length === 0" class="table-empty">暂无数据</div>
                <ft-table v-else :id="'table-' + cellId" :data="cell.content" :cols="getTableCols(cell)" v-bind="getTableOptions(cell)"></ft-table>
            </div>

            <!-- 指标 -->
            <div v-else-if="cell.type === 'metrics'" class="cell-metrics">
                <h3 v-if="cell.title">{{ cell.title }}</h3>
                <div class="metrics-grid" :style="{'--columns': cell.options?.columns || 4}">
                    <div v-for="metric in cell.content" :key="metric.name" class="metric-card" :class="getMetricClass(metric.value)">
                        <div class="metric-value">{{ metric.value }}</div>
                        <div class="metric-label">{{ metric.name }}</div>
                        <div v-if="metric.desc" class="metric-desc">{{ metric.desc }}</div>
                    </div>
                </div>
            </div>

            <!-- 图表（使用 ChartRenderer 入口） -->
            <chart-renderer v-else-if="(cell.type === 'chart' || cell.type === 'pyecharts') && cell.content?.charts" :cell="cell"></chart-renderer>

            <!-- HTML -->
            <div v-else-if="cell.type === 'html'" class="html-block">
                <div class="html-block-inner" v-html="renderHTML(cell.content)"></div>
            </div>

            <!-- 分隔线 -->
            <div v-else-if="cell.type === 'divider'" class="cell-divider"></div>
            <!-- [清理] 2026-09-11 删除 'collapsible' 死分支：后端 CellType 无此类型（title/text/markdown/code/table/metrics/chart/pyecharts/divider/html/section） -->
        </div>
    `
};

// =============================================================================
// 第四部分：ColorPicker 组件
// =============================================================================

const ColorPicker = {
    name: 'ColorPicker',
    setup() {
        const showColorPicker = ref(false);
        const colorPalettes = window.colorPalettes;
        const STORAGE_KEY = 'nb_palette_global';

        const savePaletteToStorage = (scope, paletteKey) => {
            try {
                const existingStr = localStorage.getItem(STORAGE_KEY);
                const existing = existingStr ? JSON.parse(existingStr) : {};
                existing[scope] = paletteKey;
                localStorage.setItem(STORAGE_KEY, JSON.stringify(existing));
            } catch (e) { console.warn('保存配色失败:', e); }
        };

        const setColorPalette = (scope, paletteKey) => {
            if (scope === 'global') {
                colorPalettes.global = paletteKey;
                Object.keys(colorPalettes.groups).forEach(group => { colorPalettes.groups[group] = paletteKey; });
            } else if (colorPalettes.groups[scope] !== undefined) {
                colorPalettes.groups[scope] = paletteKey;
            }
            savePaletteToStorage(scope, paletteKey);
            window.dispatchEvent(new CustomEvent('colorSchemeChanged'));
        };

        return { showColorPicker, colorPalettes, toggleColorPicker: () => { showColorPicker.value = !showColorPicker.value; }, setColorPalette };
    },
    template: `
        <div>
            <div class="color-float-btn" @click="toggleColorPicker" :class="{ active: showColorPicker }" title="配色"><span>🎨</span></div>
            <div class="drawer-overlay" v-if="showColorPicker" @click="showColorPicker = false"></div>
            <aside class="color-drawer" :class="{ open: showColorPicker }">
                <div class="drawer-header"><span>🎨 配色方案</span><button class="close-btn" @click="showColorPicker = false">✕</button></div>
                <div class="drawer-body">
                    <div class="palette-group">
                        <h5>全局配色</h5>
                        <div class="palette-options">
                            <button v-for="(palette, key) in colorPalettes.palettes" :key="key" class="palette-btn" :class="{ active: colorPalettes.global === key }" @click="setColorPalette('global', key)">
                                <div class="palette-preview"><span v-for="(color, idx) in palette.colors.slice(0, 5)" :key="idx" class="palette-color-dot" :style="{ backgroundColor: color }"></span></div>
                                <span class="palette-name">{{ palette.name }}</span>
                            </button>
                        </div>
                    </div>
                    <div class="palette-group">
                        <h5>按图表类型</h5>
                        <div class="palette-options">
                            <div class="chart-type-picker"><label>通用类:</label><select :value="colorPalettes.groups.chart" @change="setColorPalette('chart', $event.target.value)"><option v-for="(palette, key) in colorPalettes.palettes" :key="key" :value="key">{{ palette.name }}</option></select></div>
                            <div class="chart-type-picker"><label>占比类:</label><select :value="colorPalettes.groups.pie" @change="setColorPalette('pie', $event.target.value)"><option v-for="(palette, key) in colorPalettes.palettes" :key="key" :value="key">{{ palette.name }}</option></select></div>
                        </div>
                    </div>
                </div>
            </aside>
        </div>
    `
};

// =============================================================================
// 第五部分：TocMenu 组件
// =============================================================================

const TocMenu = {
    name: 'TocMenu',
    props: { title: { type: String, default: '' }, createdAt: { type: String, default: '' }, cells: { type: Array, default: () => [] } },
    setup(props) {
        const selectedIndices = ref(new Set());
        const menuExpanded = ref(true);
        const isNarrow = ref(false);

        const tocItems = computed(() => {
            const items = [];
            if (props.title) items.push({ title: props.title, type: 'header', index: -1 });
            props.cells.forEach((cell, index) => { if (cell.type === 'section' && cell.title) items.push({ title: cell.title, type: 'section', index }); });
            return items;
        });

        const selectedCount = computed(() => selectedIndices.value.size);
        const isSelected = (index) => selectedIndices.value.has(index);
        const toggleSelection = (index) => { const newSet = new Set(selectedIndices.value); if (newSet.has(index)) newSet.delete(index); else newSet.add(index); selectedIndices.value = newSet; };
        const selectAll = () => { selectedIndices.value = new Set(tocItems.value.map(item => item.index)); };
        const clearSelection = () => { selectedIndices.value = new Set(); };
        const scrollToSection = (index) => { if (index === -1) window.scrollTo({ top: 0, behavior: 'smooth' }); else { const el = document.getElementById('section-' + index); if (el) el.scrollIntoView({ behavior: 'smooth' }); } };
        const toggleMenu = () => { menuExpanded.value = !menuExpanded.value; setTimeout(() => { window.dispatchEvent(new Event('resize')); }, 350); };
        // [调整] 2026-05-29 窄屏自动收起，宽屏自动展开（覆盖用户手动收起状态）
        // [修复] 2026-08-12 自动收展后补发全局 resize：
        //   TOC 宽度有 300ms transition，图表 init 时读到过渡前的窄宽度导致占不满；
        //   与 toggleMenu 一致，等过渡结束后(350ms)触发一次 resize 让所有图表重算宽度。
        const checkScreenWidth = () => { 
            const nowNarrow = window.innerWidth <= 1200; 
            if (nowNarrow && !isNarrow.value) { 
                // 从宽变窄 → 自动收起
                menuExpanded.value = false; 
                setTimeout(() => { window.dispatchEvent(new Event('resize')); }, 350);
            } else if (!nowNarrow && isNarrow.value) { 
                // 从窄变宽 → 自动展开
                menuExpanded.value = true; 
                setTimeout(() => { window.dispatchEvent(new Event('resize')); }, 350);
            }
            isNarrow.value = nowNarrow; 
        };
        const showToast = (message, type = 'info', duration = 3000) => { if (typeof window !== 'undefined' && window.showToast) window.showToast(message, type, duration); };

        const stitchImages = async (imageBlobs) => {
            const images = await Promise.all(imageBlobs.map(blob => new Promise((resolve, reject) => { const img = new Image(); img.onload = () => resolve(img); img.onerror = reject; img.src = URL.createObjectURL(blob); })));
            const MARGIN_TOP = 12, MARGIN_BOTTOM = 12, CONTAINER_PADDING = 20;
            const maxContentWidth = Math.max(...images.map(img => img.width));
            const maxWidth = maxContentWidth + CONTAINER_PADDING * 2;
            const contentHeight = images.reduce((sum, img) => sum + img.height, 0);
            const spacingHeight = (images.length - 1) * (MARGIN_TOP + MARGIN_BOTTOM);
            const totalHeight = contentHeight + spacingHeight + CONTAINER_PADDING * 2;
            const canvas = document.createElement('canvas'); canvas.width = maxWidth; canvas.height = totalHeight;
            const ctx = canvas.getContext('2d'); ctx.fillStyle = '#f5f5f5'; ctx.fillRect(0, 0, maxWidth, totalHeight);
            let currentY = CONTAINER_PADDING;
            images.forEach((img, index) => {
                const x = Math.floor((maxWidth - img.width) / 2);
                if (index > 0) { ctx.fillStyle = '#f5f5f5'; ctx.fillRect(0, currentY, maxWidth, MARGIN_TOP); currentY += MARGIN_TOP; }
                ctx.drawImage(img, x, currentY); currentY += img.height;
                if (index < images.length - 1) { ctx.fillStyle = '#f5f5f5'; ctx.fillRect(0, currentY, maxWidth, MARGIN_BOTTOM); currentY += MARGIN_BOTTOM; }
                URL.revokeObjectURL(img.src);
            });
            return new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        };

        const captureScreenshot = async () => {
            if (selectedIndices.value.size === 0) return;
            const mainContainer = document.querySelector('.notebook-container');
            const elementsToCapture = [];
            if (selectedIndices.value.has(-1)) { const header = mainContainer.querySelector('.notebook-header'); if (header) elementsToCapture.push(header); }
            const sortedIndices = [...selectedIndices.value].filter(index => index !== -1).sort((a, b) => a - b);
            sortedIndices.forEach(index => { const section = document.getElementById('section-' + index); if (section) elementsToCapture.push(section); });
            try {
                await new Promise(resolve => setTimeout(resolve, 300));
                const imageBlobs = [];
                for (const el of elementsToCapture) {
                    const hasTable = el.querySelector('ft-table, .ft-table, table');
                    if (hasTable) await new Promise(resolve => setTimeout(resolve, 200));
                    const result = await snapdom(el, { scale: 2, backgroundColor: '#f5f5f5', cache: 'auto' });
                    const blob = await result.toBlob({ type: 'png' });
                    imageBlobs.push(blob);
                }
                const finalBlob = await stitchImages(imageBlobs);
                try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': finalBlob })]); showToast(`已复制 ${selectedIndices.value.size} 个选中区域到剪贴板`, 'success'); }
                catch (clipboardErr) { console.error('复制到剪贴板失败:', clipboardErr); showToast('复制到剪贴板失败，正在下载图片...', 'info'); const reader = new FileReader(); reader.onload = function(e) { const link = document.createElement('a'); link.download = `${props.title || 'notebook'}-选中部分.png`; link.href = e.target.result; link.click(); }; reader.readAsDataURL(finalBlob); }
            } catch (err) { console.error('截图失败:', err); showToast('截图失败: ' + err.message, 'error'); }
        };

        const captureAll = async () => {
            const element = document.querySelector('.notebook-container');
            if (!element) { showToast('未找到截图区域', 'error'); return; }
            try {
                document.body.focus();
                const result = await snapdom(element, { backgroundColor: '#f5f5f5', scale: 1, cache: 'auto' });
                const blob = await result.toBlob({ type: 'png' });
                try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]); showToast('全页截图已复制到剪贴板', 'success'); }
                catch (err) { console.error('复制到剪贴板失败:', err); showToast('复制到剪贴板失败，正在下载图片...', 'info'); const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.download = `截图_${new Date().toLocaleString().replace(/[/:]/g, '-')}.png`; link.href = url; link.click(); URL.revokeObjectURL(url); }
            } catch (err) { console.error('截图失败:', err); showToast('截图失败: ' + err.message, 'error'); }
        };

        onMounted(() => { checkScreenWidth(); window.addEventListener('resize', checkScreenWidth); });
        onUnmounted(() => { window.removeEventListener('resize', checkScreenWidth); });

        return { tocItems, selectedCount, isSelected, toggleSelection, selectAll, clearSelection, scrollToSection, captureScreenshot, captureAll, menuExpanded, toggleMenu, isNarrow };
    },
    template: `
        <nav class="toc-float-menu" :class="{ expanded: menuExpanded }" v-if="tocItems.length > 0">
            <div class="menu-wide">
                <!-- [调整] 2026-05-29 宽屏也显示收起按钮，用户可手动收起/展开 -->
                <div class="menu-header"><span>📑 目录</span><button class="collapse-btn" @click="toggleMenu" title="收起">✕</button></div>
                <ul class="menu-list">
                    <li v-for="(item, index) in tocItems" :key="index" class="menu-item" :class="{ selected: isSelected(item.index) }" @click="scrollToSection(item.index)">
                        <input type="checkbox" :checked="isSelected(item.index)" @click.stop="toggleSelection(item.index)">
                        <span class="menu-title">{{ item.title }}</span>
                    </li>
                </ul>
                <div class="menu-footer">
                    <button @click="selectAll">全选</button>
                    <button @click="clearSelection">清空</button>
                    <button @click="captureScreenshot" :disabled="selectedCount === 0">截图选中</button>
                    <button @click="captureAll" class="full-btn">📋 全页</button>
                </div>
            </div>
            <div class="menu-narrow">
                <div class="collapsed-header" @click="toggleMenu" title="展开目录">📑</div>
                <ul class="collapsed-list">
                    <li v-for="(item, index) in tocItems" :key="index" class="collapsed-item" :class="{ selected: isSelected(item.index) }" @click="scrollToSection(item.index)" :title="item.title">{{ item.title.charAt(0) }}</li>
                </ul>
            </div>
        </nav>
    `
};

// =============================================================================
// 第六部分：Toast 组件
// =============================================================================

const Toast = {
    name: 'Toast',
    setup() {
        const toastMessage = ref('');
        const toastType = ref('info');
        let toastTimer = null;
        const showToast = (message, type = 'info', duration = 3000) => { toastMessage.value = message; toastType.value = type; if (toastTimer) clearTimeout(toastTimer); toastTimer = setTimeout(() => { toastMessage.value = ''; }, duration); };
        if (typeof window !== 'undefined') window.showToast = showToast;
        return { toastMessage, toastType };
    },
    template: `<div class="toast-container" v-if="toastMessage"><div class="toast" :class="toastType">{{ toastMessage }}</div></div>`
};

// =============================================================================
// 第七部分：createNotebookApp
// =============================================================================

// [优化] 2026-05-17 全局ESC监听(仅一个,替代每个图表的独立keydown)
if (typeof document !== 'undefined' && !window.__fsEscInited) {
    window.__fsEscInited = true;
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            window.__fsEsc.forEach(fn => fn());
        }
    });
}

function createNotebookApp() {
    const FtTableComponent = typeof window !== 'undefined' ? window.FtTable : null;

    const app = createApp({
        components: { CellRenderer, ColorPicker, TocMenu, Toast, FtTable: FtTableComponent },
        setup() {
            const config = window.notebookConfig || { title: '未命名 Notebook', createdAt: new Date().toLocaleString(), children: [] };
            const title = ref(config.title);
            const createdAt = ref(config.createdAt);
            const cells = ref(config.children || config.cells || []);
            const isScreenshotMode = ref(false);

            const defaultPalettes = {
                global: 'warmToCool',
                typeToGroup: { line: 'chart', bar: 'chart', area: 'chart', scatter: 'chart', radar: 'chart', pie: 'pie', doughnut: 'pie', funnel: 'pie', gauge: 'pie' },
                groups: { chart: 'warmToCool', pie: 'warmToCool' },
                palettes: {
                    warmToCool: { name: '暖冷渐变系', desc: '珊瑚橙粉紫青金绿', colors: ['#e74c3c', '#f39c12', '#af7ac5', '#5499c7', '#f4d03f', '#82e0aa', '#d35400', '#9b59b6', '#76d7c4'] },
                    contrast: { name: '高对比度系', desc: '清晰易辨识', colors: ['#e74c3c', '#27ae60', '#f39c12', '#9b59b6', '#3498db', '#e74c3c', '#2ecc71', '#e67e22', '#95a5a6'] },
                    dahongdazi: { name: '大红大紫系', desc: '红紫粉金，柔和现代', colors: ['#e74c3c', '#9b59b6', '#f39c12', '#e91e63', '#f1c40f', '#8e44ad', '#ff6b6b', '#af7ac5', '#daa520'] },
                    echartsDefault: { name: 'ECharts默认', desc: '官方默认配色', colors: ['#5470c6', '#91cc75', '#fac858', '#ee6666', '#73c0de', '#3ba272', '#fc8452', '#9a60b4', '#ea7ccc'] }
                }
            };

            if (!window.colorPalettes || !window.colorPalettes.groups) window.colorPalettes = Vue.reactive(defaultPalettes);
            const colorPalettes = window.colorPalettes;

            const STORAGE_KEY = 'nb_palette_global';
            const loadPaletteFromStorage = () => { try { const saved = localStorage.getItem(STORAGE_KEY); if (saved) return JSON.parse(saved); } catch (e) { console.warn('读取配色失败:', e); } return null; };
            const savedPalette = loadPaletteFromStorage();
            if (savedPalette) {
                if (savedPalette.global && colorPalettes.palettes[savedPalette.global]) { colorPalettes.global = savedPalette.global; Object.keys(colorPalettes.groups).forEach(group => { colorPalettes.groups[group] = savedPalette.global; }); }
                Object.keys(savedPalette).forEach(scope => { if (scope !== 'global' && colorPalettes.groups[scope] !== undefined && colorPalettes.palettes[savedPalette[scope]]) colorPalettes.groups[scope] = savedPalette[scope]; });
            }

            return { title, createdAt, cells, isScreenshotMode };
        }
    });
    app.component('ChartToolbar', ChartToolbar);
    // [重构] 2026-09-11 A方案：ChartFrame 统一卡片骨架，需全局注册（供 6 个图表组件使用）
    app.component('ChartFrame', ChartFrame);
    return app;
}

// =============================================================================
// 导出
// =============================================================================

if (typeof module !== 'undefined' && module.exports) {
    module.exports = { CellRenderer, ColorPicker, TocMenu, Toast, createNotebookApp, useChart, ChartFrame,
        // [重构] 2026-09-11 数据层纯函数（便于 node 侧单测对拍）
        // [调整] 2026-09-18 log 归位（只改轴）后，toLog10Value / toLog10Series / fmtOrigValue /
        //   logAxisFormatter / makeLogTooltipFormatter / toLog10PctSeries 已硬删除，不再导出
        toNumeric, toNumeric1D, intervalReturns, readSliderZoom,
        calcCumulativeReturns, calcDrawdown, calcExcessReturns,
        // [新增] 2026-09-11 PerfChart Y 轴 log 尺度：收益率% ↔ log 坐标 互转（PerfChart 仍为数据变换，待改造）
        pctToLogCoord, logCoordToPct, logCoordPctLabel, fmtPctValue,
        // [新增] 2026-09-11 % 基准诊断（仅提示，不改变计算结果）
        resolveBaseWarn, baseWarnText, intervalReturnsWithMeta,
        // [新增] 2026-11-19 类型识别（族判定 / 单系列类型兜底 / 形状护栏），供 node 侧单测对拍
        resolveChartFamily, resolveSeriesType, checkSeriesShape,
        // [新增] 2026-11-19 声明合并（S1-b），供 node 侧单测对拍
        composeOption, deepAssign, applyDefaults, deepClone, isAutoLegend, buildOptionDefaults,
        // [新增] 2026-12-11 交互状态快照/回填（供 node 侧对拍）
        captureChartUiState, applyChartUiState,
        // [新增] 2026-12-11 数值显示格式化（log 轴标签 / tooltip 数值，仅展示层），供 node 侧对拍
        fmtAxisNumber, fmtTooltipNumber, applyLogAxisLabel };
}
