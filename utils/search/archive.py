"""
utils/search/archive.py — 契约6：表达式归档（ExpressionRecord + ExpressionArchive）
=============================================================================
[新增] 2026-08-25 依据《本地搜索框架.md》融合点1（统一因子库 + 谱系 DAG）设计。

定位：
  表达式发现的数据层统一协议。GP/MCTS/未来引擎各自算法独立，但产出的
  表达式记录用同一格式存进同一接口的归档库，跨引擎共享谱系。
  归档库提供查询原语，引擎可自由组合参与算法（选父/查重/热启动/多样性惩罚）。

设计原则（部件灵活可拆解替换）：
  - ExpressionRecord 是 frozen dataclass，引擎无关的表达式数据载体
  - ExpressionArchive 是 Protocol，可替换实现（内存/SQLite/网络）
  - 引擎通过查询原语（get/outdegree/top_k/contains/...）自由组合参与算法
  - parent_sigs 支持多父（graft/crossover 天然多父），DAG 自然形成
  - 不绑定引擎：source 字段标来源，数据结构引擎无关
  - 不绑定探索类型：因子探索和择时探索通过 metric 字段区分

与 BestTracker 的边界：
  - BestTracker：引擎内搜索状态（visit_count/Q值/backprop），紧密耦合算法
  - ExpressionArchive：跨引擎共享记录（谱系/出度/查询），引擎无关
  两者不替代：BestTracker 管搜索过程，Archive 管记录+查询。

与现有契约的关系：
  - 契约1 SeedSpec：接力种子（轻量），ExpressionRecord 是完整记录（重量）。
    SeedSpec 可从 ExpressionRecord 派生（见 to_seed_spec()）。
  - 契约2 SearchReport：best_pool 可用 ExpressionRecord 列表。
  - 契约3 EvaluatorSpec/FitnessSpec：评估管道不变，ExpressionRecord 承载评估结果。
  - 契约5 DiversitySpec：Archive 可用 DiversitySpec 做去重/相似度查询。

用法：
  >>> from utils.search.archive import ExpressionRecord, InMemoryArchive
  >>> archive = InMemoryArchive()
  >>>
  >>> # 引擎评估完后注册
  >>> record = ExpressionRecord(
  ...     signature='abc123', expression='ts_rank(CLOSE, 20)',
  ...     parent_sigs=('seed0',), edge='change_param',
  ...     fitness=1.05, metric='sharpe_top3', source='mcts/v2')
  >>> archive.register(record)
  >>>
  >>> # 查询原语 — 引擎自由组合参与算法
  >>> parents = archive.get_parents('abc123')       # 谱系追溯
  >>> children = archive.get_children('seed0')       # 子代查询
  >>> top = archive.top_k(10, metric='sharpe_top3')  # 冠军池
  >>> od = archive.outdegree('seed0')                # 出度（AlphaPROBE 先验）
  >>> 'abc123' in archive                             # 查重（跳过已评估）
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Set, Tuple, runtime_checkable
from collections import defaultdict


# ============================================================
# ExpressionRecord — 引擎无关的表达式数据载体（frozen，不可变）
# ============================================================

@dataclass(frozen=True)
class ExpressionRecord:
    """统一表达式记录。

    一个 ExpressionRecord = 一个被评估过的表达式 + 谱系 + 评估结果。
    GP 和 MCTS 都产出这个格式，跨引擎共享。
    适用于因子探索和择时探索，通过 metric 字段区分。

    Attributes:
        signature: 结构签名（规范化哈希），全局唯一标识。
            同签名的表达式视为结构等价（变量规范化 + 常量舍入后相同）。
        expression: DSL 表达式字符串（人类可读）。
        parent_sigs: 父表达式签名元组。变异=1个，graft/crossover=2+个。
            空元组=种子节点。这是 DAG 边的显式记录。
        edge: 产生此表达式的操作标签（'change_param'/'graft'/'crossover'等）。
            引擎自定义，协议不约束取值。
        depth: DAG 全局深度（根=0，子=父max+1）。
        node_count: AST 节点数（复杂度度量）。
        fitness: 主分数（-999=未评估/无效）。
        metric: 评分体系标签（不透明字符串，跨 metric 禁止比较）。
            因子探索用 'sharpe_top_n3' 等，择时探索用 'sharpe_signal' 等。
        source: 来源引擎（'gp/v51' | 'mcts/v2' | ...）。
        meta: 自由扩展字段，永不参与校验。

    Notes:
        - frozen=True：注册后不可变，避免引擎意外修改。
          需要更新评估结果时，重新构造一个 record 覆盖注册。
        - parent_sigs 是元组不是列表：frozen dataclass 要求可哈希字段。
        - 同签名重复注册：InMemoryArchive 会覆盖（保留最新评估结果），
          但父边只记一次（防重复计数）。
    """
    signature: str
    expression: str
    parent_sigs: Tuple[str, ...] = ()
    edge: str = ''
    depth: int = 0
    node_count: int = 0
    fitness: float = -999.0
    metric: str = ''
    source: str = ''
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_seed_spec(self):
        """派生为契约1 SeedSpec（接力种子，轻量格式）。"""
        from .seed_spec import SeedSpec
        return SeedSpec(
            expression=self.expression,
            score=self.fitness if self.fitness > -999 else None,
            metric=self.metric,
            source=self.source,
            meta={
                'signature': self.signature,
                'depth': self.depth,
                'node_count': self.node_count,
                'edge': self.edge,
                'lineage': {
                    'parent_sigs': list(self.parent_sigs),
                    'depth': self.depth,
                },
                **self.meta,
            },
        )

    @classmethod
    def from_seed_spec(cls, spec) -> 'ExpressionRecord':
        """从 SeedSpec 构建（反向转换，meta 丢失时用默认值）。"""
        meta = spec.meta or {}
        lineage = meta.get('lineage', {})
        return cls(
            signature=meta.get('signature', spec.expression),
            expression=str(spec.expression),
            parent_sigs=tuple(lineage.get('parent_sigs', [])),
            edge=meta.get('edge', ''),
            depth=lineage.get('depth', 0),
            node_count=meta.get('node_count', 0),
            fitness=spec.score if spec.score is not None else -999.0,
            metric=spec.metric,
            source=spec.source,
            meta={k: v for k, v in meta.items()
                  if k not in ('signature', 'edge', 'node_count', 'lineage')},
        )


# ============================================================
# ExpressionArchive — 表达式归档协议（引擎无关查询原语）
# ============================================================

@runtime_checkable
class ExpressionArchive(Protocol):
    """表达式归档协议：统一记录 + 查询原语。

    引擎通过查询原语自由组合参与算法，Archive 不规定"怎么用"：
      - MCTS expand 选 graft donor → top_k + outdegree 组合
      - MCTS expand 查重 → __contains__
      - GP 热启动 → top_k + to_seed_spec
      - 评估多样性惩罚 → top_k + 契约5 DiversitySpec

    所有方法返回 ExpressionRecord（不可变），引擎拿到后只能读不能改。

    核心原语：
        register(record)  — 注册表达式（签名已存在则覆盖评估结果，父边只记一次）
        get(sig)          — 按签名查表达式
        get_parents(sig)  — 直接父表达式（DAG 一跳）
        get_children(sig) — 直接子表达式（DAG 一跳）
        get_ancestors(sig)— 所有祖先（DAG 多跳，BFS）
        outdegree(sig)    — 全局出度（被作为父的次数，AlphaPROBE 先验用）
        top_k(k, metric)  — 按 fitness 取前 k
        query(**filters)  — 按条件查询（source/edge/depth/...）
        __contains__(sig) — 查重（签名是否已存在）
        __len__()         — 总数
    """

    def register(self, record: ExpressionRecord) -> None:
        """注册一个表达式记录。

        签名已存在时：覆盖评估结果（fitness/metric/meta），父边不重复计数。
        签名不存在时：记录表达式 + 建立父边（parent_sigs → 本签名）。
        """
        ...

    def get(self, signature: str) -> Optional[ExpressionRecord]:
        """按签名查询表达式。不存在返回 None。"""
        ...

    def get_parents(self, signature: str) -> List[ExpressionRecord]:
        """获取直接父表达式（DAG 一跳）。不存在或无父返回 []。"""
        ...

    def get_children(self, signature: str) -> List[ExpressionRecord]:
        """获取直接子表达式（DAG 一跳）。不存在或无子返回 []。"""
        ...

    def get_ancestors(self, signature: str,
                     max_depth: int = 10) -> List[ExpressionRecord]:
        """获取所有祖先（DAG 多跳，BFS，去重）。

        Args:
            signature: 起始表达式签名。
            max_depth: 最大回溯层数（防 DAG 过深/环）。
        """
        ...

    def outdegree(self, signature: str) -> int:
        """全局出度：被作为父的次数（AlphaPROBE 贝叶斯先验用）。

        种子节点出度高=被多次变异/嫁接，低出度=未被探索。
        """
        ...

    def top_k(self, k: int = 20, metric: str = '') -> List[ExpressionRecord]:
        """按 fitness 降序取前 k。

        Args:
            k: 返回数量。
            metric: 评分体系过滤（空=不过滤，跨 metric 不比较）。
        """
        ...

    def query(self, **filters) -> List[ExpressionRecord]:
        """按条件查询。

        支持的过滤键：source / edge / depth_le / depth_ge / metric。
        未知键忽略。
        """
        ...

    def __len__(self) -> int:
        """表达式总数。"""
        ...

    def __contains__(self, signature: str) -> bool:
        """签名是否已存在（查重用）。"""
        ...


# ============================================================
# InMemoryArchive — 默认实现（单进程内存）
# ============================================================

class InMemoryArchive:
    """内存归档库 — 默认实现，单进程内使用。

    数据结构：
        _records: Dict[str, ExpressionRecord]   — 签名 → 记录
        _children: Dict[str, Set[str]]           — 父签名 → 子签名集合
        _outdegree: Dict[str, int]               — 签名 → 出度计数

    线程安全：单线程使用。多线程场景需加锁或换实现。
    持久化：无。跨会话需用 SQLite 实现（未来）。
    """

    def __init__(self):
        self._records: Dict[str, ExpressionRecord] = {}
        self._children: Dict[str, Set[str]] = defaultdict(set)
        self._outdegree: Dict[str, int] = defaultdict(int)

    def register(self, record: ExpressionRecord) -> None:
        sig = record.signature
        is_new = sig not in self._records

        # 新表达式：建立父边（防重复计数）
        if is_new:
            for psig in record.parent_sigs:
                self._children[psig].add(sig)
                self._outdegree[psig] += 1

        # 覆盖记录（保留最新评估结果）
        self._records[sig] = record

    def get(self, signature: str) -> Optional[ExpressionRecord]:
        return self._records.get(signature)

    def get_parents(self, signature: str) -> List[ExpressionRecord]:
        record = self._records.get(signature)
        if record is None:
            return []
        return [self._records[psig]
                for psig in record.parent_sigs
                if psig in self._records]

    def get_children(self, signature: str) -> List[ExpressionRecord]:
        child_sigs = self._children.get(signature, set())
        return [self._records[s]
                for s in child_sigs
                if s in self._records]

    def get_ancestors(self, signature: str,
                      max_depth: int = 10) -> List[ExpressionRecord]:
        """BFS 遍历 DAG 祖先（去重，限深防环）。"""
        if signature not in self._records:
            return []

        visited: Set[str] = set()
        result: List[ExpressionRecord] = []
        queue: List[Tuple[str, int]] = [(signature, 0)]

        while queue:
            sig, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            record = self._records.get(sig)
            if record is None:
                continue
            for psig in record.parent_sigs:
                if psig not in visited and psig in self._records:
                    visited.add(psig)
                    result.append(self._records[psig])
                    queue.append((psig, depth + 1))

        return result

    def outdegree(self, signature: str) -> int:
        return self._outdegree.get(signature, 0)

    def top_k(self, k: int = 20, metric: str = '') -> List[ExpressionRecord]:
        records = list(self._records.values())
        if metric:
            records = [r for r in records if r.metric == metric]
        records.sort(key=lambda r: r.fitness, reverse=True)
        return records[:k]

    def query(self, **filters) -> List[ExpressionRecord]:
        """按条件查询。

        支持的过滤键：
            source: 按来源引擎过滤
            edge: 按操作类型过滤
            depth_le: 深度 <= 值
            depth_ge: 深度 >= 值
            metric: 按评分体系过滤
        """
        records = list(self._records.values())

        source = filters.get('source')
        if source:
            records = [r for r in records if r.source == source]

        edge = filters.get('edge')
        if edge:
            records = [r for r in records if r.edge == edge]

        depth_le = filters.get('depth_le')
        if depth_le is not None:
            records = [r for r in records if r.depth <= depth_le]

        depth_ge = filters.get('depth_ge')
        if depth_ge is not None:
            records = [r for r in records if r.depth >= depth_ge]

        metric = filters.get('metric')
        if metric:
            records = [r for r in records if r.metric == metric]

        return records

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, signature: str) -> bool:
        return signature in self._records
