"""
utils/search/seed_spec.py — 契约1：SeedSpec 种子接力格式
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》契约1 实现。待审核，未接入任何引擎。

设计原则（演进友好，非约束）:
  - 只定义"边界格式 + 语义约定"，不定义消费策略（重估/warm start 由消费方自定）
  - 必填仅 expression 一个字段，其余全可选，缺省即有默认值
  - 读取器忽略未知字段，绝不因多余字段失败（向后兼容锚点）
  - metric 是不透明字符串，不做白名单校验（新评分体系零注册成本）
  - expression 类型为 object（演进锚点：当前 DSL 字符串，未来 DAG 编码）
  - schema_version 为格式版本，未知版本尽力解析已知字段

核心语义: 种子接力传的是"表达式"，不是"评分"。
  score 永远是元数据，跨 metric 禁止比较/排序/截断/设先验（见规范 §2.6）。
"""

from dataclasses import dataclass, field
import hashlib
import json
import os
import warnings
from typing import Any, Dict, List, Optional

#: 当前文件格式版本（加可选字段 = 小版本；改必填/语义 = 大版本）
SCHEMA_VERSION = 1

#: 缓存指纹公式版本（未来加维度时递增，旧缓存自然失效，无需迁移）
FINGERPRINT_VERSION = 1


# ============================================================
# SeedSpec — 单条种子（字段最小化：必填仅 1 个）
# ============================================================

@dataclass
class SeedSpec:
    """单条种子表达式及其元数据。

    Args:
        expression: 唯一必填——内核产出的可移植程序表示。
            当前约定为 DSL 表达式字符串；未来 DAG 时代通过
            meta['representation']='dag' 声明编码格式（演进锚点）。
        score: 旧内核评分，仅元数据。跨 metric 禁止用于决策。
            缺省 None = 无评分（区别于 0，0 是合法评分值）。
        metric: score 的语义标签，不透明字符串（如 'sharpe_top2_D'）。
            缺省 '' = 未标注评分体系（score 语义未知，消费方不应据其做决策）。
        source: 来源内核（如 'gp/v6' | 'mcts/v2' | 'llm' | 'human'）。
            缺省 '' = 来源内核未知。
        meta: 自由扩展字段，永不参与校验，消费方按需读取。
    """
    expression: object
    score: Optional[float] = None
    metric: str = ''
    source: str = ''
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """序列化为 dict（仅包含非默认字段，保持文件精简）。"""
        d: Dict[str, Any] = {'expression': self.expression}
        if self.score is not None:
            d['score'] = self.score
        if self.metric:
            d['metric'] = self.metric
        if self.source:
            d['source'] = self.source
        if self.meta:
            d['meta'] = self.meta
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'SeedSpec':
        """从 dict 构建。读取器规则：未知字段一律忽略，不因多余字段失败。"""
        if not isinstance(d, dict):
            raise ValueError(f'SeedSpec 必须是 dict，收到 {type(d).__name__}')
        expr = d.get('expression')
        if expr is None:
            raise ValueError('SeedSpec 缺少必填字段 expression')
        return cls(
            expression=expr,
            score=_coerce_score(d.get('score')),
            metric=d.get('metric') or '',
            source=d.get('source') or '',
            meta=dict(d.get('meta') or {}),
        )


def _coerce_score(v: Any) -> Optional[float]:
    """宽松归一 score 为 float，不可转换的脏数据归 None。

    [修复] 2026-08-13 score 原样透传时，字符串 "0.5" 会让下游
    f'{score:+.4f}' 抛 ValueError（P1）。此处把 int/float/数字字符串归为
    float，其余（含不可解析字符串）归 None，符合"演进友好"哲学——不因脏数据崩溃。
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


# ============================================================
# SeedSpecFile — 文件容器（自带版本，向后兼容锚点）
# ============================================================

@dataclass
class SeedSpecFile:
    """种子接力文件容器。

    JSON 结构:
        {
          "schema_version": 1,
          "generated_by": {"engine": "...", "metric": "...", "params": {...}},
          "seeds": [SeedSpec.to_dict(), ...]
        }
    """
    schema_version: int = SCHEMA_VERSION
    generated_by: Dict[str, Any] = field(default_factory=dict)
    seeds: List[SeedSpec] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'schema_version': self.schema_version,
            'generated_by': self.generated_by,
            'seeds': [s.to_dict() for s in self.seeds],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'SeedSpecFile':
        if not isinstance(d, dict):
            raise ValueError(f'SeedSpecFile 必须是 dict，收到 {type(d).__name__}')
        version = d.get('schema_version')
        if version is None:
            raise ValueError('SeedSpecFile 缺少 schema_version')
        seeds = [SeedSpec.from_dict(s) for s in d.get('seeds', []) if isinstance(s, dict)]
        return cls(
            schema_version=int(version),
            generated_by=dict(d.get('generated_by') or {}),
            seeds=seeds,
        )


# ============================================================
# 读写（版本分派 + 未知版本尽力解析）
# ============================================================

def load_seed_spec_file(path: str) -> SeedSpecFile:
    """从 JSON 文件加载 SeedSpecFile。

    版本规则:
      - schema_version == 当前版本 → 正常解析
      - schema_version > 当前版本 → 尽力解析已知字段（加可选字段=小版本，
        读取器本就会忽略未知字段），同时给出 warning
      - schema_version 非法（<1 或非数字）→ 明确报错，不静默错读

    Args:
        path: JSON 文件路径。

    Returns:
        SeedSpecFile。

    Raises:
        ValueError: 文件不存在 / JSON 非法 / 版本非法 / 字段结构错误。
    """
    if not os.path.exists(path):
        raise ValueError(f'种子文件不存在: {path}')
    with open(path, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f'种子文件根节点必须是对象，收到 {type(raw).__name__}: {path}')

    version = raw.get('schema_version')
    if not isinstance(version, int) or version < 1:
        raise ValueError(f'种子文件 schema_version 非法: {version} ({path})')
    if version > SCHEMA_VERSION:
        warnings.warn(
            f'种子文件 schema_version={version} > 当前支持 {SCHEMA_VERSION}，'
            f'按已知字段尽力解析: {path}',
            stacklevel=2,
        )
    return SeedSpecFile.from_dict(raw)


def save_seed_spec_file(path: str,
                        seeds: List[SeedSpec],
                        engine: str = '',
                        metric: str = '',
                        params: Optional[Dict[str, Any]] = None) -> str:
    """把种子列表落盘为 SeedSpecFile JSON。

    Args:
        path: 输出路径（目录不存在会自动创建）。
        seeds: 种子列表。
        engine: 产出内核名（如 'gp/v6'），写入 generated_by.engine。
        metric: 评分体系标签（不透明字符串），写入 generated_by.metric。
        params: 评分/数据参数快照（可复现用），写入 generated_by.params。

    Returns:
        实际写入的路径。

    Raises:
        ValueError: expression 含不可 JSON 序列化对象（当前版本仅支持
            JSON 可序列化的程序表示，如 DSL 字符串）。
    """
    generated_by: Dict[str, Any] = {}
    if engine:
        generated_by['engine'] = engine
    if metric:
        generated_by['metric'] = metric
    if params:
        generated_by['params'] = params

    f = SeedSpecFile(schema_version=SCHEMA_VERSION,
                     generated_by=generated_by,
                     seeds=list(seeds))
    try:
        payload = json.dumps(f.to_dict(), ensure_ascii=False, indent=2)
    except TypeError as e:
        raise ValueError(
            f'种子 expression 必须 JSON 可序列化（当前版本支持 DSL 字符串，'
            f'未来 DAG 编码需在 meta["representation"] 声明）: {e}'
        ) from e

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(payload)
    return path


# ============================================================
# 缓存指纹（演进公式化，规范 §2.7）
# ============================================================

def make_cache_fingerprint(data_shape: Any, penalty: float, metric: str) -> str:
    """生成 SQLite 持久缓存指纹，metric 必须进指纹。

    metric 进指纹的目的: 换评分体系（metric 变）→ 指纹变 → 查不到旧缓存
    → 自然重估，防读到旧评分（v5 前车之鉴）。

    Args:
        data_shape: 数据形状（如 (T, N)），用于隔离不同数据集。
        penalty: parsimony_penalty 等影响 fitness 语义的参数。
        metric: 评分体系标签（不透明字符串）。

    Returns:
        12 位十六进制指纹字符串。
    """
    payload = f'{FINGERPRINT_VERSION}|{data_shape}|{penalty}|{metric}'
    return hashlib.md5(payload.encode('utf-8')).hexdigest()[:12]


# ============================================================
# 便捷构造（供消费方按需使用，非强制）
# ============================================================

def make_metric_tag(name: str, **params) -> str:
    """生成人类可读的 metric 标签（约定，非枚举、非校验）。

    规则: 参数名（保留下划线）与值直接拼接，参数间用下划线连接。
    例: make_metric_tag('sharpe', top_n=2, rebalance='D') → 'sharpe_top_n2_rebalanceD'
         make_metric_tag('ic', forward=5)                → 'ic_forward5'
    """
    if not params:
        return name
    parts = [name]
    for k, v in params.items():
        parts.append(f'{k}{v}')
    return '_'.join(parts)
