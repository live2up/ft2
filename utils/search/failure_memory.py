# -*- coding: utf-8 -*-
"""
utils/search/failure_memory.py — 失败结构记忆（MemoryHub 步骤 1：最小闭环）
================================================================================
[新增] 2026-10-12 方案 B（各自自持 + relay 双通道，用户拍板）。

**为什么必须有这个件**：FailureCounter（failure_counter.py）把失败变成可测量，
但只计数不归簇、样本上限 50 条、跨轮清零——「同一个结构坑反复踩」在搜索侧
无感知。论文侧（FactorMiner 失败约束 / FactorEngine CoE / Chain-of-Alpha 差因子
归档）证明失败经验闭环是记忆机制的最大增量；本件用**确定性机制**兑现（零 LLM，
遵守 2026-10-12 纯本地红线）。

**三个类，依赖单向**：

  FailureMemory          纯存储：键→簇 + SQLite 持久化 + 影子/拦截查询。
                         零 ast / 零引擎依赖——键由调用方注入（key_fn），
                         呼应 v3「口径族消费侧组装」拍板（D8=①）。
  MemoryFailureCounter   在线分流胶水：子类化 FailureCounter，record() 照旧
                         走父类统计口径，同时把失败表达式 parse 回 IR 树 →
                         key_fn 归簇。**绝不抛异常**（观测失败不得改变失败本身，
                         沿用 FailureCounter 红线）。
  FailureStructureFilter 读端（QuickFilter 协议鸭子形）：个体树 → 键 → 查簇 →
                         shadow_mode=True（默认）只计数留样不拦截；False 且
                         计数 ≥ threshold 才真拒。GP v53 走 quick_filter 槽、
                         MCTS v3 走 expand 验证链——接入点由调用方注入，本件
                         不 import 任何引擎。

**跨引擎口径**：GP 与 MCTS 的 tree 都是 v4 IR Node ⇒ key_fn 统一签名
  `Node -> str`。默认键 = v4 `parse_expression(expr) -> canonical_key`
  （GP 精确键口径，粒度细 = 保守但正确）；MCTS 侧可注入
  `mcts.v3.ops.structural_key`（结构键，同参数族命中）。
  键形即库身份：持久化指纹含 key_name，**不同键形的库互不混读**
  （对齐 v52b/v53/v3 键形断代纪律）。

**与 relay 的关系（方案 B 交换通道）**：`as_relay_dict()` 产出结构簇摘要
  （键形无关的计数/原因分布），随 SearchReport 跨轮接力；下轮 load 后以
  `ingest_summary()` 并簇——成功+失败双通道中的失败半边。

持久化：SQLite（v5 FitnessCache 先例）。文件属运行时数据，调用方放
output/（gitignore 已覆盖 *.db）。
"""

import json
import os
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .failure_counter import FailureCounter

__all__ = [
    'FailureCluster', 'FailureMemory',
    'MemoryFailureCounter', 'FailureStructureFilter',
    'default_parse_key', 'default_subtree_keys',
]

#: 持久化 schema 版本（表结构/语义变更时 +1，旧库拒载）
SCHEMA_VERSION = 1


# ============================================================
# FailureCluster — 单个结构簇（同键失败聚合）
# ============================================================

@dataclass
class FailureCluster:
    """同一结构键的失败聚合（方案 B：簇粒度存储，体积天然受控）。

    [新增] 2026-10-12 `subtree_keys`：失败样本的**子树键并集**（消费侧
      注入口径）。用途 = 记忆的层级 2（算子内感知）的决策数据：候选的
      子树键与失败子树键交集命中 ⇒ 「新整树 + 旧子结构」型局部坑，
      整树键拦不住、子树级才能认出来。影子模式跑完看 summary() 的
      `仅子树命中` 计数即可决定层级 2（Action 包装器）值不值得实施。
    """
    key: str
    count: int = 0
    reasons: Counter = field(default_factory=Counter)
    samples: List[Dict[str, Any]] = field(default_factory=list)   # 代表样本（≤3 条）
    subtree_keys: set = field(default_factory=set)                # 子树键并集（层级 2 数据）
    first_seen: float = 0.0
    last_hit: float = 0.0

    def add(self, reason: str, expression: Optional[str],
            error: Optional[str], message: Optional[str],
            subtree_keys: Optional[set] = None) -> None:
        """归入一条失败（last_hit 用调用方时钟，保证可复现测试可注入）。"""
        self.count += 1
        self.reasons[reason] += 1
        if subtree_keys:
            self.subtree_keys |= set(subtree_keys)
        if len(self.samples) < 3 and expression:
            sample: Dict[str, Any] = {'reason': reason, 'expression': expression}
            if error:
                sample['error'] = error
            if message:
                sample['message'] = message
            self.samples.append(sample)

    def as_dict(self) -> Dict[str, Any]:
        return {
            'key': self.key, 'count': self.count,
            'reasons': dict(self.reasons),
            'samples': list(self.samples),
            # [注意] 子树键进本地持久化（同键形自洽）；**不进 relay 摘要**
            # ——子树键是键形产物，跨键形/跨引擎无语义（见 as_relay_dict）。
            'subtree_keys': sorted(self.subtree_keys),
        }


# ============================================================
# FailureMemory — 纯存储 + 持久化 + 查询（零 ast / 零引擎依赖）
# ============================================================

class FailureMemory:
    """失败结构记忆库：键 → 失败簇。

    Args:
        key_fn:   键函数 `Node -> str`（IR 树 → 结构键）。**由调用方注入**——
                  本类只存字符串键，不感知树表示（消费侧组装，D8=① 同源纪律）。
        key_name: 键形标识（进持久化指纹；不同键形的库互不混读）。
        threshold: 拦截阈值——同簇失败计数 ≥ 此值才算「坑」（1 次可能是偶然，
                   2 次同结构失败才立案）。默认 2。
        shadow:   影子模式（默认 **True**，影子先行已拍板）：Filter 只计数
                   留样不拦截；切 False 才真拒。
        capacity: 簇容量上限；save() 时按 last_hit 最老淘汰（老坑可因数据
                   变化复活，故 LRU 而非永绝）。
        db_path:  SQLite 路径；None = 纯内存（测试/单轮用）。
        clock:    时间源（默认 time.time）；测试注入假时钟保证确定性。
    """

    def __init__(self, key_fn: Optional[Callable[[Any], str]] = None,
                 key_name: str = 'unknown_key',
                 threshold: int = 2, shadow: bool = True,
                 capacity: int = 2000, db_path: Optional[str] = None,
                 engine_tag: str = '', clock: Callable[[], float] = time.time):
        self.key_fn = key_fn
        self.key_name = key_name
        self.threshold = max(1, int(threshold))
        self.shadow = bool(shadow)
        self.capacity = max(1, int(capacity))
        self.db_path = db_path
        self.engine_tag = engine_tag
        self._clock = clock
        self._clusters: Dict[str, FailureCluster] = {}
        # 子树键倒排索引：子树键 → 含它的簇键集合（probe 层级 2 查询 O(命中数)）
        self._subtree_index: Dict[str, set] = {}
        # 可观测计数（拒绝可观测红线：闸压、解析失败都必须可见）
        self.ingested = 0            # 成功归簇的失败条数
        self.unparsed = 0            # 表达式无法解析/无键的条数（可见，不静默）
        self.shadow_rejects = 0      # 影子模式下「本应拒绝」的查询次数
        self.hard_rejects = 0        # 硬拦截模式下实际拒绝的查询次数
        # [层级 2 决策数据] 两级命中率：整树键命中 / 仅子树键命中
        # （后者 = 层级 2「算子内感知」能拦而层级 1 拦不住的次数——
        #   影子轮跑完看这个数决定 Action 包装器值不值得实施）
        self.tree_key_hits = 0
        self.subtree_only_hits = 0

    # ── 写入 ─────────────────────────────────────────────────────

    def ingest(self, key: str, reason: str,
               expression: Optional[str] = None,
               error: Optional[str] = None,
               message: Optional[str] = None,
               subtree_keys: Optional[set] = None) -> None:
        """归入一条失败（key 已由调用方/胶水层算好）。

        subtree_keys: 失败样本的子树键集合（消费侧口径注入）——
        层级 2（算子内感知）的决策数据，倒排索引同步维护。
        """
        now = self._clock()
        cluster = self._clusters.get(key)
        if cluster is None:
            cluster = FailureCluster(key=key, first_seen=now, last_hit=now)
            self._clusters[key] = cluster
        cluster.add(reason, expression, error, message, subtree_keys)
        cluster.last_hit = now
        if subtree_keys:
            for sk in subtree_keys:
                self._subtree_index.setdefault(sk, set()).add(key)
        self.ingested += 1

    def probe(self, tree_key: Optional[str],
              subtree_keys: Optional[set] = None) -> Optional[str]:
        """两级探测（**只读不判定**，影子统计用）：返回命中层级。

        返回值：
          'tree'    — 整树键已成坑（count ≥ threshold）
          'subtree' — 整树键未成坑，但候选子树键与某失败簇的子树键相交
                      ⇒ 「新整树 + 旧子结构」型局部坑（层级 2 专属命中）
          None      — 无命中
        副作用：累计 tree_key_hits / subtree_only_hits（影子轮的决策数据）。
        """
        if tree_key is not None and self.would_reject(tree_key):
            self.tree_key_hits += 1
            return 'tree'
        if subtree_keys:
            cluster_keys: set = set()
            for sk in subtree_keys:
                cluster_keys |= self._subtree_index.get(sk, set())
            for ck in cluster_keys:
                if self._clusters[ck].count >= self.threshold:
                    self.subtree_only_hits += 1
                    return 'subtree'
        return None

    # ── 读取 ─────────────────────────────────────────────────────

    def query(self, key: str) -> Optional[FailureCluster]:
        """读原始簇（人工抽查/inspect 用）。"""
        return self._clusters.get(key)

    def would_reject(self, key: str) -> bool:
        """该键当前是否够格被拒（count ≥ threshold）——不区分影子/硬模式。"""
        cluster = self._clusters.get(key)
        return cluster is not None and cluster.count >= self.threshold

    def judge(self, key: Optional[str]) -> bool:
        """读端判定入口（Filter 调用）：返回 True = 放行。

        影子模式恒放行但累计 shadow_rejects（闸压可观测，不静默）；
        硬模式拒绝累计 hard_rejects。key=None（个体无树/无键）恒放行。
        """
        if key is None:
            return True
        if not self.would_reject(key):
            return True
        if self.shadow:
            self.shadow_rejects += 1
            return True
        self.hard_rejects += 1
        return False

    # ── 治理 ─────────────────────────────────────────────────────

    def _evict(self) -> int:
        """按 last_hit 最老淘汰超容簇（save() 前调用）。返回淘汰数。"""
        n = 0
        while len(self._clusters) > self.capacity:
            oldest = min(self._clusters.values(), key=lambda c: c.last_hit)
            del self._clusters[oldest.key]
            n += 1
        return n

    # ── 持久化（SQLite，带指纹防跨键形/跨代混读）──────────────────

    def _fingerprint(self) -> str:
        return json.dumps({'schema': SCHEMA_VERSION, 'key_name': self.key_name,
                           'engine_tag': self.engine_tag}, sort_keys=True)

    def save(self) -> None:
        """全量落盘（簇数 ≤ capacity，超容先 LRU 淘汰）。"""
        self._evict()
        if not self.db_path:
            return
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute('CREATE TABLE IF NOT EXISTS meta '
                         '(id INTEGER PRIMARY KEY CHECK (id=1), fingerprint TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS clusters '
                         '(key TEXT PRIMARY KEY, count INTEGER, payload TEXT)')
            row = conn.execute('SELECT fingerprint FROM meta WHERE id=1').fetchone()
            fp = self._fingerprint()
            if row is None:
                conn.execute('INSERT INTO meta (id, fingerprint) VALUES (1, ?)', (fp,))
            elif row[0] != fp:
                # 指纹不符 = 键形/引擎代次不同 ⇒ 拒写（不静默覆盖别人的库）
                raise ValueError(
                    '[FailureMemory] 指纹不匹配，拒绝写入：库=%s 现有=%s 本次=%s'
                    % (self.db_path, row[0], fp))
            conn.execute('DELETE FROM clusters')
            conn.executemany(
                'INSERT INTO clusters (key, count, payload) VALUES (?, ?, ?)',
                [(k, c.count, json.dumps(c.as_dict(), ensure_ascii=False))
                 for k, c in self._clusters.items()])
            conn.commit()
        finally:
            conn.close()

    def load(self) -> int:
        """加载库文件（指纹校验，不匹配抛错——静默混读会算错，撞红线 2）。

        返回载入簇数；库文件不存在 = 首轮，返回 0 不报错。
        """
        if not self.db_path or not os.path.exists(self.db_path):
            return 0
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute('SELECT fingerprint FROM meta WHERE id=1').fetchone()
            if row is not None and row[0] != self._fingerprint():
                raise ValueError(
                    '[FailureMemory] 指纹不匹配，拒绝加载：库=%s 库内=%s 本次=%s'
                    % (self.db_path, row[0], self._fingerprint()))
            if row is None:
                return 0
            self._clusters.clear()
            self._subtree_index.clear()
            for key, _count, payload in conn.execute(
                    'SELECT key, count, payload FROM clusters'):
                d = json.loads(payload)
                cluster = FailureCluster(
                    key=key, count=int(d['count']),
                    reasons=Counter(d.get('reasons', {})),
                    samples=list(d.get('samples', [])),
                    subtree_keys=set(d.get('subtree_keys', [])),
                    first_seen=0.0, last_hit=0.0)
                self._clusters[key] = cluster
                for sk in cluster.subtree_keys:
                    self._subtree_index.setdefault(sk, set()).add(key)
            return len(self._clusters)
        finally:
            conn.close()

    # ── relay 交换（方案 B 双通道：失败半边）──────────────────────

    def as_relay_dict(self, top_n: int = 50) -> Dict[str, Any]:
        """结构簇摘要（按次数降序 top_n）——键形无关的统计视图，
        供 SearchReport 扩字段跨轮接力。"""
        ranked = sorted(self._clusters.values(),
                        key=lambda c: c.count, reverse=True)[:top_n]
        return {
            'key_name': self.key_name, 'engine_tag': self.engine_tag,
            'clusters': [c.as_dict() for c in ranked],
            'ingested': self.ingested, 'unparsed': self.unparsed,
        }

    def ingest_summary(self, relay: Dict[str, Any]) -> int:
        """并簇 relay 摘要（跨轮/跨引擎交换的接收端）。返回并簇条数。

        仅当 key_name 一致才并（键形不同 = 语义不同，不混）；
        计数直接累加、样本合并去重由 add 的 ≤3 条上限自然控制。
        """
        if relay.get('key_name') != self.key_name:
            return 0
        now = self._clock()
        n = 0
        for d in relay.get('clusters', []):
            key = d['key']
            cluster = self._clusters.get(key)
            if cluster is None:
                cluster = FailureCluster(key=key, first_seen=now, last_hit=now)
                self._clusters[key] = cluster
            for reason, cnt in d.get('reasons', {}).items():
                for _ in range(int(cnt)):
                    cluster.add(reason, None, None, None)
                n += int(cnt)
            cluster.count = sum(cluster.reasons.values())
            cluster.last_hit = now
        return n

    # ── 导出 ─────────────────────────────────────────────────────

    def summary(self) -> str:
        head = ('[失败记忆] %d 簇 / 归簇 %d / 未解析 %d | 影子拒 %d 硬拒 %d'
                % (len(self._clusters), self.ingested, self.unparsed,
                   self.shadow_rejects, self.hard_rejects))
        mid = (' | 命中: 整树 %d / 仅子树 %d（层级2潜在增量）'
               % (self.tree_key_hits, self.subtree_only_hits))
        if not self._clusters:
            return head + mid
        top = sorted(self._clusters.values(),
                     key=lambda c: c.count, reverse=True)[:3]
        return head + mid + ' | Top: ' + '，'.join(
            '%s×%d(%s)' % (c.key[:40], c.count,
                           ','.join('%s=%d' % kv for kv in c.reasons.most_common(2)))
            for c in top)

    def __len__(self) -> int:
        return len(self._clusters)


# ============================================================
# 默认键函数（GP 精确键口径；惰性 import 保持包加载零 ast 触发）
# ============================================================

def default_parse_key(expression: str) -> Optional[str]:
    """失败表达式字符串 → v4 canonical_key（GP 侧默认键）。

    parse 失败返回 None（调用方计 unparsed，不抛——观测件不炸评估链）。
    """
    if not expression:
        return None
    try:
        # [延迟 import] 包纪律：utils/search 顶层 import 不触发 ast 装载
        # [调整] 2026-10-22 C 方案：canonical_key 迁同包 keys.py（键族收拢）。
        from utils.ast.v4 import parse_expression
        from .keys import canonical_key
        return canonical_key(parse_expression(expression))
    except Exception:
        return None


def default_subtree_keys(expression: str) -> Optional[set]:
    """失败表达式字符串 → v4 子树键集合（层级 2 决策数据的默认口径）。

    与 default_parse_key 同域（v4 契约面原料键）；MCTS 侧可注入
    `search.keys.structural_subtree_keys`（结构口径）。
    parse 失败返回 None。
    """
    if not expression:
        return None
    try:
        from utils.ast.v4 import parse_expression
        from .keys import subtree_keys
        return set(subtree_keys(parse_expression(expression)))
    except Exception:
        return None


# ============================================================
# MemoryFailureCounter — 在线分流胶水（FailureCounter 子类）
# ============================================================

class MemoryFailureCounter(FailureCounter):
    """FailureCounter 的记忆分流版：统计口径逐位不变，失败同时归簇。

    [为什么子类而非独立件]：evaluate_individual 的 failure_counter 是注入
    参数——替换成子类即完成接线，GP/MCTS 引擎**零改动**（方案 B 的核心
    接线方式）。父类红线全部继承：不改变 fitness、不抛异常、不阻断评估。

    Args:
        memory:      FailureMemory 实例（键口径绑定在 memory 上）。
        parse_key:   表达式字符串 → 键（默认 default_parse_key，GP 口径）；
                     MCTS 侧可注入自己的 expr→键 实现。
    """

    def __init__(self, memory: FailureMemory,
                 parse_key: Callable[[str], Optional[str]] = default_parse_key,
                 subtree_keys_fn: Optional[Callable[[str], Optional[set]]] = default_subtree_keys,
                 **kwargs: Any):
        """subtree_keys_fn: 表达式 → 子树键集合（层级 2 决策数据收集；
        默认 v4 口径，传 None 关闭收集）。"""
        super().__init__(**kwargs)
        self.memory = memory
        self._parse_key = parse_key
        self._subtree_keys_fn = subtree_keys_fn

    def record(self, reason: str, expression: Optional[str] = None,
               exc: Optional[BaseException] = None, **extra: Any) -> None:
        # [红线] 观测失败不得改变失败本身：父类统计先照常走，
        # 记忆分流包在 try 里，任何异常只计 unparsed 不上抛。
        super().record(reason, expression, exc=exc, **extra)
        try:
            key = self._parse_key(expression) if expression else None
            if key is None:
                self.memory.unparsed += 1
                return
            subtree = self._subtree_keys_fn(expression) if (
                    expression and self._subtree_keys_fn is not None) else None
            self.memory.ingest(
                key, reason, expression=expression,
                error=type(exc).__name__ if exc is not None else None,
                message=str(exc)[:160] if exc is not None else None,
                subtree_keys=subtree)
        except Exception:
            self.memory.unparsed += 1


# ============================================================
# FailureStructureFilter — 读端（QuickFilter 协议鸭子形）
# ============================================================

class FailureStructureFilter:
    """QuickFilter 协议读端：个体树 → 键 → 查簇 → 影子计数 / 硬拦截。

    GP v53 走 quick_filter 槽注入；MCTS v3 走 expand 验证链（调用方
    以 accept(tree-bearing individual) 同形消费）。**默认 shadow=True**
    （影子先行已拍板：只计数留样不拦截，人工抽查后再切 False）。

    个体鸭子面：只要求 `.tree`（IR Node）——GP Individual / MCTSNode 均满足。
    """

    name = 'failure_memory'

    def __init__(self, memory: FailureMemory,
                 tree_key_fn: Optional[Callable[[Any], str]] = None,
                 subtree_keys_fn: Optional[Callable[[Any], set]] = None):
        # tree_key_fn 缺省用 memory.key_fn（键口径与写入端同源，不会错位）
        # subtree_keys_fn: 树 → 子树键集合（层级 2 探测；None = 只做整树级）
        self.memory = memory
        self._tree_key_fn = tree_key_fn or memory.key_fn
        self._subtree_keys_fn = subtree_keys_fn

    def accept(self, individual: Any) -> bool:
        """协议入口：True=放行。键算不出（无树/异常）恒放行不静默——计 skip。

        [层级 2 现状] 子树命中（probe='subtree'）**只计数不拦截**——算子内
        感知（Action 包装器）尚未实施（构想登记于 mcts/v3/actions.py 与
        gp/v53/operators.py 头注释），此处计数即其决策数据。
        """
        tree = getattr(individual, 'tree', None)
        if tree is None or self._tree_key_fn is None:
            return True
        try:
            key = self._tree_key_fn(tree)
            subtree = self._subtree_keys_fn(tree) if self._subtree_keys_fn else None
            self.memory.probe(key, subtree)            # 两级命中统计（影子决策数据）
        except Exception:
            self.memory.unparsed += 1
            return True
        return self.memory.judge(key)
