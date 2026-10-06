"""
signals/v5/expression.py — 择时信号表达式 (直连 utils.ast.v3)

[v5] 2026-07-10 从 v4 迁移，移除兼容重导出，直接导入 ast.v2。
[调整] 2026-10-06 波一迁移：求值引擎由 utils.ast.v2 切到 v3
  （用户拍板「分两步真替代」，v3 主线化）。同名直迁，零行为变化 ——
  parity 由 utils/ast/v3/regression_test.py（v2↔v3 逐位比对）锁定。
"""
import ast
import pandas as pd
import numpy as np
from typing import Dict, List

from utils.ast.v3 import AstExpression
from utils.ast.v3 import evaluate
# [收口] 2026-09-28 求值路径迁移至 eval_panel 门面；CsResolver 降级为门面内部策略
# [调整] 2026-10-06 波一迁移：v2 → v3 同名直迁。
from utils.ast.v3 import normalize_data_keys, eval_panel


class Expression(AstExpression):
    """择时信号表达式 — 继承 AstExpression + 单品种求值

    generate() 将 DataFrame 列映射为 ALL_CAPS 变量名，
    逐日求值后返回连续信号序列 (值 >0 做多)。
    """

    def generate(self, data: pd.DataFrame,
                 extra_features: Dict[str, np.ndarray] = None) -> pd.Series:
        """
        从 OHLCV DataFrame 生成信号序列（单品种择时）

        Args:
            data: OHLCV DataFrame (index=DatetimeIndex, 含 open/high/low/close/volume)
            extra_features: 额外预计算特征 {特征名: np.ndarray}

        Returns:
            pd.Series, index 对齐 data，值 >0 做多
        """
        data_dict = _build_data_dict(data, self.variables, extra_features)
        # [调整] 2026-10-06 波一迁移：v3 AstExpression 的树属性名
        #   `_tree` → `tree`（同为 ast.Expression 容器）。
        result = evaluate(self.tree, data_dict)
        if result.size == 1:
            result = np.full(len(data), result.item())
        result = result.flatten()
        # 对齐索引：若 result 短于 data，对齐到 data 尾部
        # [调整] 2026-10-06 波一迁移：v3 AstExpression 无 `.name` 属性（v2
        #   默认 = 表达式串前 60 字符），改由 `.expr` 派生同语义值。
        if len(result) < len(data):
            offset = len(data) - len(result)
            return pd.Series(result, index=data.index[offset:], name=self.expr[:60])
        return pd.Series(result[:len(data)],
                        index=data.index[:len(result)], name=self.expr[:60])

    def evaluate_panel(self, assets: Dict[str, pd.DataFrame],
                       ranked: bool = False) -> pd.DataFrame:
        """多品种批量求值 → 面板（因子轮动用）

        [合并] 2026-09-30 L2 消费契约收口：原 `evaluate_panel(assets, align)` 与
        `rank_panel(assets)` 是**同名概念的两套实现、两套政策**，本方法统一为
        一条路径（经 eval_panel 门面），差异仅 ranked 参数：
          · 旧 evaluate_panel: 逐品种 generate() + 逐列 dropna 交集
                              （任一品种冷启动期即裁掉整行；单品种失败 warn 后跳过）
          · 旧 rank_panel:    构 ndarray panel + eval_panel(ranked=True)
                              （保留 NaN；单品种失败直接抛出）
        `rank_panel` 硬删除，迁移表：rank_panel(assets) → evaluate_panel(assets, ranked=True)

        行为变化（版本切点 2026-09-30）:
          ① align 参数硬删除（全库 grep 确认零调用方传该参数）
          ② ranked=False 时输出行数 = 公共日期数（冷启动行不再被整行剔除），
             与历史 rank_panel 行为一致；旧 dropna 交集语义取消
          ③ 单品种求值失败由「warn + 跳过」改为直接抛出（部分结果会让面板
             缺列、排名错位；显式失败优于静默错值）

        Args:
            assets: {品种代码: OHLCV DataFrame}
            ranked: False → 排名前原值（cs_* 变换照常生效）
                    True  → 每日截面排名 (0,1]（min 竞争排名，唯一口径 _cs_rank_core）

        Returns:
            DataFrame(index=公共日期, columns=品种代码)
        """
        symbols = list(assets.keys())

        common_dates = assets[symbols[0]].index
        for sym in symbols[1:]:
            common_dates = common_dates.intersection(assets[sym].index)
        dates = sorted(common_dates)
        idx = {sym: assets[sym].index.get_indexer(dates) for sym in symbols}

        # 每品种构建数据字典（与 generate 同源，含 RETURNS/VWAP 等派生变量——
        # 旧 cs 分支只查原始列，引用派生变量时整列 NaN，2026-09-28 已一并修复）
        dicts = {sym: _build_data_dict(assets[sym], self.variables)
                 for sym in symbols}

        panel_data = {}
        for var in self.variables:
            var_upper = var.upper()
            mat = np.full((len(dates), len(symbols)), np.nan)
            for j, sym in enumerate(symbols):
                arr = dicts[sym].get(var_upper)
                if arr is not None:
                    mat[:, j] = np.asarray(arr, dtype=float)[idx[sym]]
            panel_data[var_upper] = mat

        out = eval_panel(self.tree, panel_data, ranked=ranked)
        return pd.DataFrame(out, index=dates, columns=symbols)


def stateful_signal(data: pd.DataFrame, buy_expr: str, sell_expr: str,
                    max_hold: int = None,
                    extra_features: Dict[str, np.ndarray] = None) -> pd.Series:
    """状态机信号: 空仓等BUY→持仓→SELL/超时→空仓

    [v5] 2026-07-10 从 v4 原样迁移，逻辑不变。
    """
    buy_sig = Expression(buy_expr).generate(data, extra_features=extra_features)
    sell_sig = None
    if sell_expr is not None:
        sell_sig = Expression(sell_expr).generate(data, extra_features=extra_features)

    pos, hold = 0, 0
    sig = np.zeros(len(data), dtype=int)
    for i in range(len(data)):
        if pos == 0 and buy_sig.iloc[i] > 0:
            sig[i] = 1; pos = 1; hold = 1
        elif pos == 1:
            hold += 1
            sell_trigger = (sell_sig.iloc[i] > 0) if sell_sig is not None else False
            timeout = (max_hold is not None and hold >= max_hold)
            if sell_trigger or timeout:
                sig[i] = 0; pos = 0; hold = 0
            else:
                sig[i] = 1

    return pd.Series(sig, index=data.index, name=f"STF(B={buy_expr[:30]}, S={sell_expr[:20] if sell_expr else 'None'})")


def _build_data_dict(data: pd.DataFrame,
                     required_vars: List[str] = None,
                     extra_features: Dict[str, np.ndarray] = None) -> Dict[str, np.ndarray]:
    """从 OHLCV DataFrame 构建求值数据字典

    [v5] 2026-07-10 从 v4 原样迁移。
    
    Args:
        data: OHLCV DataFrame
        required_vars: 需要的变量列表。None 表示包含所有标准变量和派生变量
        extra_features: 额外预计算特征
    """
    data_dict = {}
    n = len(data)

    col_map = {c.upper().strip(): c for c in data.columns}

    for std, alt in [('CLOSE','close'), ('OPEN','open'), ('HIGH','high'),
                      ('LOW','low'), ('VOLUME','volume'), ('AMOUNT','amount')]:
        key = std if std in col_map else (alt if alt in col_map else None)
        if key:
            data_dict[std] = data[col_map[key]].values.astype(float)

    # 派生变量：required_vars=None 时生成所有，否则按需生成
    if required_vars is None:
        if 'CLOSE' in data_dict:
            c = data_dict['CLOSE']
            r = np.full(n, np.nan); r[1:] = c[1:] / c[:-1] - 1
            data_dict['RETURNS'] = r; data_dict['RET'] = r
        if 'AMOUNT' in data_dict and 'VOLUME' in data_dict:
            v = data_dict['VOLUME']
            data_dict['VWAP'] = np.where(v > 0, data_dict['AMOUNT'] / v, data_dict['CLOSE'])
    else:
        for var in required_vars:
            u = var.upper()
            if u in ('RETURNS', 'RET') and 'CLOSE' in data_dict:
                c = data_dict['CLOSE']
                r = np.full(n, np.nan); r[1:] = c[1:] / c[:-1] - 1
                data_dict['RETURNS'] = r; data_dict['RET'] = r
            elif u == 'VWAP' and 'AMOUNT' in data_dict and 'VOLUME' in data_dict:
                v = data_dict['VOLUME']
                data_dict['VWAP'] = np.where(v > 0, data_dict['AMOUNT'] / v, data_dict['CLOSE'])

    if extra_features:
        for name, arr in extra_features.items():
            data_dict[name.upper()] = np.asarray(arr, dtype=float)

    return data_dict


# ============================================================
# GP 桥接层 (utils/gp/v5 专用)
# ============================================================

class _SignalFromAST:
    """轻量 AST 包装器: 接收已有 AST 树直接求值为 1D 信号序列

    使用场景: GP 引擎在内部生成/变异 ast.Expression 对象，
    直接传入此包装器求值，避免反复 parse 字符串。

    与 _ExpressionFromAST (factor/v5) 的区别:
      - factor 端: 输出 2D 面板，保留 NaN 用于截面排名
      - signal 端: 输出 1D 序列，NaN → 0 表示无信号
    """

    def __init__(self, tree: ast.Expression, name: str = ''):
        self._tree = tree
        self.name = name

    def evaluate(self, data: Dict[str, np.ndarray]) -> np.ndarray:
        """直接求值 AST 树 → 1D 信号序列

        Args:
            data: {变量名: np.ndarray}，由 _build_gp_data_dict 构建

        Returns:
            np.ndarray, 1D 信号序列，NaN → 0
        """
        data_norm = normalize_data_keys(data)
        result = evaluate(self._tree, data_norm)
        result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
        return result.flatten()


def _build_gp_data_dict(data: pd.DataFrame,
                        extra_features: Dict[str, np.ndarray] = None) -> Dict[str, np.ndarray]:
    """从 OHLCV DataFrame 构建 GP 求值数据字典

    提取所有标准变量 + 常用派生变量 (RETURNS, RET, VWAP)。

    Args:
        data: OHLCV DataFrame (index=DatetimeIndex)
        extra_features: 额外预计算特征 {特征名: np.ndarray}

    Returns:
        Dict[str, np.ndarray]，可直接传入 gp/v5 evaluator
    """
    return _build_data_dict(data, required_vars=None, extra_features=extra_features)
