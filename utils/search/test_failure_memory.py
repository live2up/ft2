# -*- coding: utf-8 -*-
"""utils/search/test_failure_memory.py — 失败结构记忆回归（MemoryHub 步骤 1）

[新增] 2026-10-12 方案 B（各自自持 + relay 双通道）步骤 1 入库红线。
覆盖：归簇 / 影子与硬拦截 / 在线分流（MemoryFailureCounter 零行为变更红线）
/ SQLite 指纹 roundtrip / 容量 LRU / relay 双通道 / 读端 Filter。

运行:
    python -m pytest utils/search/test_failure_memory.py -q
    python utils/search/test_failure_memory.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from types import SimpleNamespace

sys.path.insert(0, r'd:\01-Doc\Quant\ft2')

from utils.search.failure_memory import (  # noqa: E402
    FailureMemory, MemoryFailureCounter, FailureStructureFilter,
    default_parse_key, default_subtree_keys,
)
from utils.search.failure_counter import FailureCounter  # noqa: E402


def _mk_memory(**kw):
    """自包含记忆库：键函数直接把「树」当键用（测试不依赖 ast）。"""
    kw.setdefault('key_fn', lambda t: t)
    kw.setdefault('key_name', 'test_key')
    kw.setdefault('clock', _Tick())
    return FailureMemory(**kw)


class _Tick:
    """假时钟：每读一次 +1，保证 last_hit 单调可判定。"""
    def __init__(self):
        self._t = 0.0

    def __call__(self) -> float:
        self._t += 1.0
        return self._t


# ============================================================
# A. 归簇与查询
# ============================================================

def test_cluster_count_and_threshold():
    m = _mk_memory(threshold=2)
    m.ingest('kA', 'eval_exception', expression='e1')
    assert not m.would_reject('kA'), '计数 1 < 阈值 2，不得判拒'
    m.ingest('kA', 'nan_ratio', expression='e2')
    assert m.would_reject('kA'), '计数 2 ≥ 阈值 2，应判拒'
    c = m.query('kA')
    assert c.count == 2 and c.reasons['eval_exception'] == 1
    assert len(c.samples) == 2 and c.samples[0]['expression'] == 'e1'


def test_judge_shadow_vs_hard():
    m = _mk_memory(threshold=2)                      # shadow 默认 True
    m.ingest('kA', 'nan_ratio'); m.ingest('kA', 'nan_ratio')
    assert m.judge('kA') is True and m.shadow_rejects == 1, '影子模式恒放行但计数'
    assert m.judge(None) is True, '无键恒放行'
    m.shadow = False
    assert m.judge('kA') is False and m.hard_rejects == 1, '硬模式真拒'
    m.ingest('kB', 'nan_ratio')                      # 计数 1 < 2
    assert m.judge('kB') is True, '未达阈值放行'


# ============================================================
# B. MemoryFailureCounter — 在线分流（父类口径零变更）
# ============================================================

def test_memory_counter_ingests_parsed_expr():
    m = _mk_memory(key_name='v4_canonical')
    fc = MemoryFailureCounter(m, parse_key=lambda s: ('P:' + s) if s else None)
    fc.record_attempt()
    fc.record('eval_exception', 'ts_mean(CLOSE, 5)',
              exc=ValueError('bad'), engine='gp')
    assert fc.failures == 1 and fc.attempts == 1, '父类统计口径不变'
    assert m.ingested == 1 and m.unparsed == 0
    fc.record('nan_ratio', None)                     # 无表达式 → unparsed
    assert m.unparsed == 1 and m.ingested == 1
    fc.record('nan_ratio', '残缺表达式(((')          # 注入键恒成功 → 照常归簇
    assert m.ingested == 2 and m.unparsed == 1
    fc.summary(); fc.as_dict()                       # 父类导出口径照常可用


def test_memory_counter_default_key_unparsed():
    """默认键函数（v4 parse）对残缺表达式返回 None → unparsed 计数，不炸。"""
    m = _mk_memory(key_name='v4_canonical')
    fc = MemoryFailureCounter(m)                     # 默认 default_parse_key
    fc.record('nan_ratio', 'ts_mean(CLOSE,')         # parse 失败
    assert fc.failures == 1, '父类统计照常'
    assert m.unparsed == 1 and m.ingested == 0, '解析失败只计 unparsed 不归簇'
    fc.record('nan_ratio', 'ts_mean(CLOSE, 5)')
    assert m.ingested == 1 and m.unparsed == 1


def test_memory_counter_never_raises():
    m = _mk_memory(key_name='v4_canonical')

    def _boom(_s):
        raise RuntimeError('键函数炸了')
    fc = MemoryFailureCounter(m, parse_key=_boom)
    fc.record('nan_ratio', 'anything')               # 键函数异常不得上抛
    assert m.unparsed == 1 and fc.failures == 1


# ============================================================
# C. 持久化（SQLite 指纹 roundtrip / 拒混读 / LRU）
# ============================================================

def test_sqlite_roundtrip_and_fingerprint():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, 'mem.db')
        m1 = _mk_memory(db_path=db, key_name='test_key', engine_tag='gp/v53')
        m1.ingest('kA', 'nan_ratio'); m1.ingest('kA', 'eval_exception')
        m1.ingest('kB', 'constant_panel')
        m1.save()

        m2 = _mk_memory(db_path=db, key_name='test_key', engine_tag='gp/v53')
        assert m2.load() == 2, '同指纹载入 2 簇'
        assert m2.query('kA').count == 2 and m2.query('kA').reasons['eval_exception'] == 1

        m3 = _mk_memory(db_path=db, key_name='other_key')   # 不同键形
        try:
            m3.load()
            assert False, '指纹不匹配必须拒载（静默混读=算错，红线 2）'
        except ValueError:
            pass
        m4 = _mk_memory(db_path=db, key_name='test_key', engine_tag='mcts/v3')
        try:
            m4.save()
            assert False, '引擎标签不同 = 指纹不同，拒写'
        except ValueError:
            pass


def test_capacity_lru_eviction():
    m = _mk_memory(capacity=2)
    m.ingest('k_old', 'nan_ratio')                   # 最早 → 应被淘汰
    m.ingest('k_mid', 'nan_ratio')
    m.ingest('k_new', 'nan_ratio')
    m.save()                                         # 纯内存也走 _evict
    assert 'k_old' not in m._clusters and 'k_mid' in m._clusters
    assert len(m) == 2


# ============================================================
# D. relay 双通道（方案 B 交换接口）
# ============================================================

def test_relay_roundtrip_and_key_guards():
    src = _mk_memory(key_name='v4_canonical')
    src.ingest('kA', 'nan_ratio'); src.ingest('kA', 'nan_ratio')
    src.ingest('kB', 'eval_exception')
    payload = src.as_relay_dict(top_n=10)
    assert payload['key_name'] == 'v4_canonical' and len(payload['clusters']) == 2

    dst = _mk_memory(key_name='v4_canonical')
    n = dst.ingest_summary(payload)
    assert n == 3 and dst.query('kA').count == 2, '同键形并簇'
    assert dst.would_reject('kA'), 'relay 来的失败历史直接生效'

    other = _mk_memory(key_name='different')
    assert other.ingest_summary(payload) == 0, '键形不同不混'


# ============================================================
# E. 读端 Filter（QuickFilter 协议鸭子形）
# ============================================================

def test_filter_shadow_and_hard():
    m = _mk_memory(threshold=2)
    m.ingest('TREE_A', 'nan_ratio'); m.ingest('TREE_A', 'nan_ratio')
    f = FailureStructureFilter(m)                    # shadow 默认 True
    ind_a = SimpleNamespace(tree='TREE_A')
    ind_b = SimpleNamespace(tree='TREE_B')
    ind_none = SimpleNamespace(tree=None)
    assert f.accept(ind_a) is True and m.shadow_rejects == 1, '影子只计数'
    assert f.accept(ind_b) is True
    assert f.accept(ind_none) is True, '无树个体恒放行'

    m.shadow = False
    assert f.accept(ind_a) is False and m.hard_rejects == 1, '硬拦截真拒'
    assert f.accept(ind_none) is True

    def _boom(_t):
        raise RuntimeError('键炸')
    f2 = FailureStructureFilter(m, tree_key_fn=_boom)
    assert f2.accept(ind_a) is True and m.unparsed == 1, '键函数异常不静默不炸'


# ============================================================
# F. 默认键函数（GP 口径，ast v4）
# ============================================================

def test_default_parse_key():
    k1 = default_parse_key('ts_mean(CLOSE, 5)')
    k2 = default_parse_key('ts_mean(CLOSE, 10)')
    assert k1 and k2 and k1 != k2, 'canonical_key 区分不同窗口'
    assert default_parse_key('ts_mean(CLOSE,') is None, 'parse 失败返回 None'
    assert default_parse_key('') is None and default_parse_key(None) is None


def test_default_subtree_keys():
    sk = default_subtree_keys('ts_mean(CLOSE, 5)')
    assert sk and any('ts_mean' in s for s in sk), '子树键含原语标识'
    assert default_subtree_keys('ts_mean(CLOSE,') is None
    assert default_subtree_keys(None) is None


# ============================================================
# G. 层级 2 决策数据：子树键存储 + probe 两级命中
# ============================================================

def test_subtree_probe_two_levels():
    m = _mk_memory(threshold=2)
    m.ingest('kA', 'nan_ratio', subtree_keys={'s1', 's2'})
    m.ingest('kA', 'nan_ratio', subtree_keys={'s2', 's3'})   # 并集 {s1,s2,s3}
    assert m.query('kA').subtree_keys == {'s1', 's2', 's3'}, '子树键并集聚合'

    # 整树未成坑（count=2 ≥ 阈值 2，kA 已成坑 → tree 级）
    assert m.probe('kA', None) == 'tree'
    # 新整树 + 旧子结构 → 子树级命中（层级 2 专属：整树键拦不住）
    assert m.probe('kNEW', {'s3', 's9'}) == 'subtree'
    # 全新子树 → 无命中
    assert m.probe('kNEW2', {'s99'}) is None
    assert m.tree_key_hits == 1 and m.subtree_only_hits == 1, '影子决策数据计数'


def test_subtree_probe_not_triggered_below_threshold():
    m = _mk_memory(threshold=2)
    m.ingest('kA', 'nan_ratio', subtree_keys={'s1'})         # count=1 < 阈值
    assert m.probe('kOTHER', {'s1'}) is None, '未成坑的簇不触发子树命中'


def test_subtree_keys_persist_and_relay_excluded():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, 'mem.db')
        m1 = _mk_memory(db_path=db, key_name='test_key', engine_tag='gp/v53')
        m1.ingest('kA', 'nan_ratio', subtree_keys={'s1', 's2'})
        m1.ingest('kA', 'eval_exception', subtree_keys={'s1'})   # count=2 达阈值
        m1.save()
        m2 = _mk_memory(db_path=db, key_name='test_key', engine_tag='gp/v53')
        m2.load()
        assert m2.query('kA').subtree_keys == {'s1', 's2'}, '子树键随库持久化'
        assert m2.probe('kNEW', {'s1'}) == 'subtree', '载入后倒排索引可用'

    relay = _mk_memory(key_name='test_key').as_relay_dict()
    assert all('subtree_keys' not in c for c in relay['clusters']), \
        '子树键是键形产物，relay 摘要不携带（跨键形无语义）'


def test_counter_collects_subtree_keys():
    m = _mk_memory(key_name='v4_canonical')
    fc = MemoryFailureCounter(m)                             # 默认 v4 子树键口径
    fc.record('nan_ratio', 'ts_mean(CLOSE, 5)')
    cluster = m.query(default_parse_key('ts_mean(CLOSE, 5)'))
    assert cluster is not None and cluster.subtree_keys, '分流时收集子树键'
    fc2 = MemoryFailureCounter(m, subtree_keys_fn=None)      # 可关闭收集
    fc2.record('nan_ratio', 'ts_mean(CLOSE, 10)')
    assert m.ingested == 2, '关闭收集仍归簇'


def test_filter_counts_subtree_hits():
    m = _mk_memory(threshold=2)
    m.ingest('kA', 'nan_ratio', subtree_keys={'s1'}); m.ingest('kA', 'nan_ratio', subtree_keys={'s1'})
    f = FailureStructureFilter(m, subtree_keys_fn=lambda t: {'s1'} if t == 'T_NEW' else set())
    f.accept(SimpleNamespace(tree='T_NEW'))                  # 整树键新、子树键旧
    assert m.subtree_only_hits == 1 and m.shadow_rejects == 0, '层级2只计数不拦截'
    assert f.accept(SimpleNamespace(tree='T_NEW')) is True, '子树命中不影响放行'


# ============================================================
# main 入口（pytest 双兼容）
# ============================================================

def main() -> int:
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith('test_') and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f'  PASS {name}')
        except Exception:
            failed += 1
            print(f'  FAIL {name}')
            traceback.print_exc()
    print(f'\n{len(tests) - failed}/{len(tests)} passed')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
