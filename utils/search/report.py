"""
utils/search/report.py — 契约2：SearchReport 输出规范
=============================================================================
[新增] 2026-08-13 依据《规范架构.md》契约2 实现。待审核，未接入任何引擎。

设计原则:
  - 统一输出格式 = 统一报告对比 = 换内核后 A/B 对比公平
  - best_pool 复用契约1 SeedSpec 格式，可直接序列化为种子文件接力
  - 只定义格式 + 语义，不定义各内核如何产出
"""

from dataclasses import dataclass, field
import json
import os
from typing import Any, Dict, List, Optional

from .seed_spec import SCHEMA_VERSION, SeedSpec, SeedSpecFile


@dataclass
class SearchReport:
    """统一搜索报告。

    Args:
        best_pool: 最优池（SeedSpec 列表，与契约1同一格式）。
        evaluations: 总评估次数。
        elapsed_sec: 耗时（秒）。
        config: 完整参数快照（可复现搜索）。
        engine: 产出内核名（如 'gp/v51' | 'mcts/v2' | 'llm'）。
        metric: 评分体系标签（不透明字符串，与契约1一致）。
        schema_version: 格式版本。
    """
    best_pool: List[SeedSpec] = field(default_factory=list)
    evaluations: int = 0
    elapsed_sec: float = 0.0
    config: Dict[str, Any] = field(default_factory=dict)
    engine: str = ''
    metric: str = ''
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            'schema_version': self.schema_version,
            'engine': self.engine,
            'metric': self.metric,
            'evaluations': self.evaluations,
            'elapsed_sec': self.elapsed_sec,
            'config': self.config,
            'best_pool': [s.to_dict() for s in self.best_pool],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'SearchReport':
        """从 dict 构建。读取器规则：未知字段忽略。"""
        if not isinstance(d, dict):
            raise ValueError(f'SearchReport 必须是 dict，收到 {type(d).__name__}')
        return cls(
            schema_version=int(d.get('schema_version') or SCHEMA_VERSION),
            engine=d.get('engine') or '',
            metric=d.get('metric') or '',
            evaluations=int(d.get('evaluations') or 0),
            elapsed_sec=float(d.get('elapsed_sec') or 0.0),
            config=dict(d.get('config') or {}),
            best_pool=[SeedSpec.from_dict(s)
                       for s in d.get('best_pool', []) if isinstance(s, dict)],
        )

    # ── 与契约1的互操作 ──

    def to_seed_spec_file(self, path: str,
                          params: Optional[Dict[str, Any]] = None) -> str:
        """把 best_pool 直接序列化为种子文件，供下一内核接力。

        Args:
            path: 种子文件输出路径。
            params: 额外写入 generated_by.params 的参数（默认取 self.config）。

        Returns:
            实际写入路径。
        """
        from .seed_spec import save_seed_spec_file
        return save_seed_spec_file(
            path,
            seeds=self.best_pool,
            engine=self.engine,
            metric=self.metric,
            params=params if params is not None else self.config,
        )

    # ── 文件读写 ──

    def save(self, path: str) -> str:
        """落盘为 JSON。"""
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        return path

    @classmethod
    def load(cls, path: str) -> 'SearchReport':
        """从 JSON 加载。"""
        if not os.path.exists(path):
            raise ValueError(f'报告文件不存在: {path}')
        with open(path, 'r', encoding='utf-8') as f:
            raw = json.load(f)
        return cls.from_dict(raw)


def report_from_seed_file(path: str, engine: str = '',
                          metric: str = '') -> 'SearchReport':
    """从种子文件构建报告（兼容：只有 best_pool 来源）。

    用于把历史种子文件包装成 SearchReport 再喂给下游。
    """
    seed_file = SeedSpecFile.from_dict(_load_json(path))
    return SearchReport(
        best_pool=seed_file.seeds,
        engine=engine or seed_file.generated_by.get('engine', ''),
        metric=metric or seed_file.generated_by.get('metric', ''),
    )


def _load_json(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        raise ValueError(f'文件不存在: {path}')
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)
