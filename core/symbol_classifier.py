# symbol_classifier.py
# 品种分类器（代码 → 品种类型）—— 数据系统 L1 原子核心层
# Version: 2026-12-11
#
# 定位：
#   - 整个数据系统中唯一负责"代码 → 品种类型"映射的模块
#   - 纯规则驱动，零外部依赖，可嵌入任何项目
#   - 被数据维护层（kline_query/kline_repair）和数据接口层（d2_controller）共同引用
#
# 使用方式：
#   from symbol_classifier import classify_symbol, classify_symbols, SYMBOL_TYPE_MAP
#   from symbol_classifier import explain_symbol      # 排障：为什么识别成这个类型
#
# 识别优先级（[重构] 2026-12-11：两层识别，特殊表优先）：
#   1. SYMBOL_TYPE_MAP 精确覆盖（最高优先：单只代码的例外 / 强制指定）
#   2. SYMBOL_RULES 有序正则表（fullmatch 整串匹配，先命中先返回）
#   3. 无法识别 → None
#
# 新增品种 SOP（[新增] 2026-12-11）：
#   1. 段级差异 → 在 SYMBOL_RULES 加一条 SymbolRule（id 唯一、note 写依据来源）；
#      单只例外 / 强制覆盖 → 在 SYMBOL_TYPE_MAP 加一行（key 大写、带后缀）。
#   2. 具体段（88xxxx / 999999 / 899xxxx / 950xxxx / 深市指数段 等）
#      必须排在通用数字段（6 / 0 / 2 / 3、5 / 1）之前；
#   3. 在 core/regression_test.py 的 golden 表加 1 正例 + 1 反例；
#   4. 涉及交易单位 / 数据路由时，同步 core/account.py::_get_lot_size，
#      并参照 d2/mytdx（外部仓库，只读，不改）；
#   5. 特殊表保持精简（≤ ~20 条）：超了说明缺一条正则段，应补规则而不是堆列表。
#
# [重构] 2026-12-11 为什么改成正则表 + 特殊表：
#   原实现 = 后缀表 + 精确 map + 函数体内 if/elif，优先级靠书写顺序隐含，
#   每加一个代码段都要改函数体；880/881 通达信指数因此落到 None（现货 + lot 0.1、
#   futures 型不认合约）。改为"特殊表优先 + 有序正则表"后，段级差异只加一行规则，
#   单只例外只加一行 map，识别过程可用 explain_symbol() 解释。

import re
from dataclasses import dataclass
from typing import Dict, List, NamedTuple, Optional, Tuple


# =============================================================================
# 品种类型常量（消除魔法字符串）
# =============================================================================

SEC_TYPE_INDEX = 'index'
SEC_TYPE_STOCK = 'stock'
SEC_TYPE_ETF = 'etf'
SEC_TYPE_FUTURE = 'future'   # [新增] 2026-08-04 期货（含金融期货/商品期货）
SEC_TYPE_UNKNOWN = None


# =============================================================================
# 有序正则规则表（[重构] 2026-12-11：替代原"后缀表 + 函数内 if/elif"）
# =============================================================================

@dataclass(frozen=True)
class SymbolRule:
    """代码段识别规则（有序表；fullmatch 整串匹配，先命中先返回）

    Args:
        id: 稳定标识（explain/排障/去重用，勿随意改名）
        pattern: 模块导入时一次编译的正则
        sec_type: 命中的品种类型（必须属于 _VALID_TYPES）
        note: 规则含义 + 依据来源（官方代码段 / 实测 / mytdx 对齐）
    """
    id: str
    pattern: re.Pattern
    sec_type: str
    note: str


SYMBOL_RULES: Tuple[SymbolRule, ...] = (
    # 顺序纪律（改表前必读）：fullmatch 整串匹配，先命中先返回。
    #   1) 例外优先：SYMBOL_TYPE_MAP 精确表在规则表之前，用于强制覆盖；
    #   2) 具体段优先于通用段：88xxxx / 999999 / 899xxxx / 950xxxx / 深市指数段
    #      必须排在 .SH/.SZ 通用数字段（6 / 5 / 1 / 0 / 2 / 3）之前；
    #   3) 后缀族放最前（后缀互斥）；.CSI/.CNI 必须是“合法形态”正则，
    #      且先于任何 .* 宽匹配，避免 ABC.CSI 被误收；
    #   4) 通用数字段之间首字符互斥（[51] / 6 / [023] / 000 / 399），彼此顺序无关；
    #      将来新增段若与已有段首字符重叠，必须放在更具体的段之后。
    # ① 指数后缀族（后缀互斥，放最前；均按合法代码形态收紧，非法码 → None）
    SymbolRule('sw_ths_index_suffix', re.compile(r'\d{6}\.(?:SI|SL|SWI|TI)'), 'index',
               '申万 801xxx.SI / 同花顺 6 位 .TI 等行业指数（cnstk 同口径）'),
    SymbolRule('csi_cni_index_suffix',
               re.compile(r'(?:\d{6}|H\d{5}|CES\d{3}|CN\d{4})\.(?:CSI|CNI)'), 'index',
               '中证/国证指数：6位 / H+5 / CES+3 / CN+4；镜像 cnstk/symbol.py::_CSI_CNI_RE'),
    SymbolRule('future_exchange_suffix', re.compile(r'.*\.(?:SHF|DCE|ZCE|CFE|INE)$'),
               'future', '期货交易所后缀（上期/大商/郑商/中金/能源中心）'),
    # ② 北证指数：必须排在 .BJ 个股之前，否则 899050.BJ 被当个股按 100 股整手
    SymbolRule('bj_index_899', re.compile(r'899\d{3}(?:\.BJ)?'), 'index',
               '北证/三板指数（899050.BJ 北证50；CDM 另有 899xxx.CSI，由 CSI 规则覆盖）'),
    SymbolRule('bj_stock', re.compile(r'.*\.BJ$'), 'stock',
               '北交所个股（899 指数已在上一条拦截）'),
    # ③ 通达信指数段（[新增] 2026-12-11）
    #    880xxx 板块指数 / 881xxx 研究行业（一~三级），以 .SH 挂牌或裸码传入；
    #    mytdx 侧以 code.startswith("88") + mkt=1 判 index（api/symbols.py::is_index），
    #    ft2 此前无此段 → None（现货 + lot 0.1、futures 型不认合约）。
    #    顺序：必须排在通用数字段之前 —— 当前 88 与 6/5/1/0/2/3 不重叠，
    #    但将来若加宽口径的 .SH 段会被先吃掉，故按“具体→通用”防御性置前。
    SymbolRule('tdx_index_88', re.compile(r'88\d{4}(?:\.SH)?'), 'index',
               '通达信 880/881 指数；对齐 mytdx api/symbols.py::is_index 的 "88" 前缀'),
    SymbolRule('tdx_index_999999', re.compile(r'999999(?:\.SH)?'), 'index',
               '通达信自有上证指数码；mytdx is_index 已认（放在 000 段前，防未来 999 宽段合并）'),
    # ④ 沪市指数段（具体段前置；950 与通用段首字符不重叠，仍按“具体→通用”排）
    SymbolRule('sh_index_000', re.compile(r'000\d{3}\.SH'), 'index', '沪市 000xxx 指数'),
    SymbolRule('sh_index_950', re.compile(r'950\d{3}\.SH'), 'index',
               '沪市 950xxx 指数（CDM 368 条、etf_indexs 4 条）'),
    # ⑤ 深市指数段：必须在 sz_stock_023 之前 —— 395/398 首字符 3 会被 [023] 抢走；
    #    399 亦在此组，保持“深市指数段”集中，便于以后扩段。
    SymbolRule('sz_index_399', re.compile(r'399\d{3}\.(?:SH|SZ)'), 'index', '深市 399xxx 指数'),
    SymbolRule('sz_index_segments',
               re.compile(r'(?:395|398|470|471|480|483|487|489|970|971|980|983|987|988|989)'
                          r'\d{3}\.SZ'),
               'index',
               '深市/国证指数段：镜像 cnstk SZ_INDEX_SEGMENTS，+CDM 实测 398/970/980'),
    SymbolRule('cn_index_sz_sh', re.compile(r'CN\d{4}\.(?:SZ|SH)'), 'index',
               '国证 CN 系列后缀变体（CN5075.SZ/CN5082.SZ，见 etf_indexs）'),
    # ⑥ ETF / 个股通用数字段（首字符互斥：5/1、6、0/2/3；彼此顺序无关；
    #    数字位用定长 \d{5}（全码 6 位）：A 股/ETF/指数/转债规范均为 6 位，
    #    非规范长度（如 60000.SH、1234.SZ）返回 None，宁可判不出也不静默误判）。
    SymbolRule('fund_etf_51', re.compile(r'[51]\d{5}\.(?:SH|SZ)'), 'etf',
               'ETF/场内基金；1 段同时覆盖沪深可转债（历史口径，勿顺手改债类型）'),
    SymbolRule('sh_stock_6', re.compile(r'6\d{5}\.SH'), 'stock', '沪市 A 股'),
    SymbolRule('sz_stock_023', re.compile(r'[023]\d{5}\.SZ'), 'stock', '深市 A 股'),
)

# [兼容] 2026-12-11 旧名保留为别名：外部脚本仍可 import，避免 ImportError。
#   注意结构已从 list[dict]（suffix/type）变为 tuple[SymbolRule]，直接读键的老代码需同步。
SYMBOL_TYPE_RULES = SYMBOL_RULES


# =============================================================================
# 特殊代码表（精确覆盖，[调整] 2026-12-11：优先于正则规则，不再只是兜底）
# =============================================================================

SYMBOL_TYPE_MAP: Dict[str, str] = {
    # 命中即返回，可强制覆盖正则判定（单只例外 / 数据源口径特殊 / 临时指定）。
    # key 必须大写、带后缀；本表保持精简，段级规则请加到 SYMBOL_RULES。
    '000300.SH': 'index',   # 沪深300
    '000688.SH': 'index',   # 科创50
    '000905.SH': 'index',   # 中证500
    '000852.SH': 'index',   # 中证1000
    '399001.SZ': 'index',   # 深证成指
    '399006.SZ': 'index',   # 创业板指
}


class SymbolHit(NamedTuple):
    """explain_symbol() 的命中结果（可按下标或属性访问）"""
    sec_type: str
    source: str      # 'exact:<code>' 或 'rule:<id>'
    note: str


# =============================================================================
# 导入期自检（[新增] 2026-12-11：规则表是配置，写错必须立刻报错，不静默）
# =============================================================================

_VALID_TYPES = (SEC_TYPE_INDEX, SEC_TYPE_STOCK, SEC_TYPE_ETF, SEC_TYPE_FUTURE)


def _validate_tables() -> None:
    """校验规则 id 唯一、类型合法、note 非空、特殊表 key 大写"""
    ids = [rule.id for rule in SYMBOL_RULES]
    if len(ids) != len(set(ids)):
        raise ValueError(f'SYMBOL_RULES 存在重复 id: {ids}')
    for rule in SYMBOL_RULES:
        if rule.sec_type not in _VALID_TYPES:
            raise ValueError(f'规则 {rule.id} 类型非法: {rule.sec_type!r}')
        if not rule.note:
            raise ValueError(f'规则 {rule.id} 缺少 note（必须写依据来源）')
    for code, sec_type in SYMBOL_TYPE_MAP.items():
        if code != code.upper().strip():
            raise ValueError(f'SYMBOL_TYPE_MAP key 必须大写去空格: {code!r}')
        if sec_type not in _VALID_TYPES:
            raise ValueError(f'SYMBOL_TYPE_MAP[{code!r}] 类型非法: {sec_type!r}')


_validate_tables()


# =============================================================================
# 缓存
# =============================================================================

_classify_cache: Dict[str, Optional[str]] = {}


def _match_symbol(symbol_std: str) -> Optional[SymbolHit]:
    """按优先级匹配已规范化代码（不做缓存；classify/explain 共用同一判定源）"""
    # ① 特殊代码表：精确命中即返回（最高优先，可强制覆盖正则判定）
    if symbol_std in SYMBOL_TYPE_MAP:
        return SymbolHit(SYMBOL_TYPE_MAP[symbol_std], f'exact:{symbol_std}',
                         '特殊代码表精确覆盖')
    # ② 有序正则表：fullmatch 整串匹配，先命中先返回
    for rule in SYMBOL_RULES:
        if rule.pattern.fullmatch(symbol_std):
            return SymbolHit(rule.sec_type, f'rule:{rule.id}', rule.note)
    # ③ 无法识别
    return None


def classify_symbol(symbol: str) -> Optional[str]:
    """
    识别单个代码的品种类型

    规则（按优先级）：
      1. SYMBOL_TYPE_MAP 精确覆盖（最高优先）
      2. SYMBOL_RULES 有序正则表（fullmatch，先命中先返回）：
         - 后缀族：6 位 .SI/.SL/.SWI/.TI → index；.CSI/.CNI 合法形态（6位/H+5/CES+3/CN+4）
           → index；期货交易所后缀 → future；899xxx.BJ → index，其余 .BJ → stock
         - 通达信指数：88xxxx（880 板块 / 881 研究行业）、999999 → index
         - 沪深数字段（均锚定后缀、6 位定长）：
             000xxx.SH / 950xxx.SH → index；399xxx.SH/SZ → index
             395/398/470/471/480/483/487/489/970/971/980/983/987/988/989 + xxx.SZ → index
             CNxxxx.SZ/SH → index
             [51]xxxxx.SH/SZ → etf；6xxxxx.SH → stock；[023]xxxxx.SZ → stock
      3. 无法识别 → None

    Args:
        symbol: 代码，如 '000001.SH', '399317.SZ', '881001.SH', '000300.SI'

    Returns:
        品种类型：'index' / 'stock' / 'etf' / 'future' / None（无法识别）
    """
    if not symbol or not isinstance(symbol, str):
        return None

    symbol_std = symbol.upper().strip()

    if symbol_std in _classify_cache:
        return _classify_cache[symbol_std]

    hit = _match_symbol(symbol_std)
    sec_type = hit.sec_type if hit else None
    _classify_cache[symbol_std] = sec_type
    return sec_type


def explain_symbol(symbol: str) -> Optional[SymbolHit]:
    """返回识别命中详情（排障用）：sec_type / source / note；未识别返回 None

    source 形如 'exact:000300.SH'（特殊表）或 'rule:tdx_index_88'（正则规则），
    用于回答“这个代码为什么识别成 X / 为什么是 None”。
    """
    if not symbol or not isinstance(symbol, str):
        return None
    return _match_symbol(symbol.upper().strip())


def classify_symbols(symbols: List[str]) -> Dict[str, List[str]]:
    """
    批量识别代码并分组

    Args:
        symbols: 代码列表

    Returns:
        {'index': [...], 'stock': [...], 'etf': [...], 'future': [...], 'unknown': [...]}
    """
    result: Dict[str, List[str]] = {
        'index': [],
        'stock': [],
        'etf': [],
        # [修复] 2026-12-11 补 'future' 键：classify_symbol() 自 2026-08-04 起会返回
        #   'future'，旧分组表无此键 → result[dtype] 直接 KeyError（潜伏崩溃）。
        'future': [],
        'unknown': [],
    }

    for symbol in symbols:
        dtype = classify_symbol(symbol)
        if dtype:
            result[dtype].append(symbol)
        else:
            result['unknown'].append(symbol)

    return result


def clear_classify_cache(symbol: Optional[str] = None) -> None:
    """清除品种识别缓存"""
    global _classify_cache
    if symbol:
        _classify_cache.pop(symbol.upper().strip(), None)
    else:
        _classify_cache = {}


# =============================================================================
# 导出
# =============================================================================

__all__ = [
    'SEC_TYPE_INDEX',
    'SEC_TYPE_STOCK',
    'SEC_TYPE_ETF',
    'SEC_TYPE_FUTURE',
    'SEC_TYPE_UNKNOWN',
    'SymbolRule',
    'SymbolHit',
    'SYMBOL_RULES',
    'SYMBOL_TYPE_RULES',   # 兼容别名
    'SYMBOL_TYPE_MAP',
    'classify_symbol',
    'classify_symbols',
    'explain_symbol',
    'clear_classify_cache',
]
