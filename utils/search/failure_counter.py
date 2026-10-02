"""
utils/search/failure_counter.py — 评估失败可观测性（契约7，P2-35 / gp 方案提案 E′）
================================================================================
[新增] 2026-10-02

**问题**：GP 与 MCTS 两侧的评估失败一律静默转 -999.0，无计数器、无日志。
于是「这个原语天生难用」「参数落到了声明域外」「内核与 numba 签名不兼容」
与「搜索质量本来就差」**不可区分** —— 表现完全一样：best_fitness 上不去。

astv2 P2-35 实测：GP 生成的表达式中 **18.5% 抛 numba `TypingError`**
（如 `_build_call_args` 把标量常量当多参原语的数据实参，`ts_cov(2.0, VOLUME, 5)`），
全部被吞成 -999.0。在没有失败率的前提下，**任何搜索侧改进都无法验证效果** ——
改完分不清是变好了，还是失败率恰好也变了。

**本模块做什么**：把「失败了」变成一个**可测量、可导出、可比较**的量。

**本模块刻意不做什么**（零行为变更是硬约束，见 gp升级方案 §6 提案 E′）：
  · ❌ 不改变任何 fitness 数值
  · ❌ 不参与选择 / 淘汰 / 排序 —— 计数器不进搜索路径的任何决策分支
  · ❌ 不抛异常、不阻断评估（观测失败绝不能改变失败本身）
  · ❌ 不引入全局单例（多引擎并行时互相污染）——由调用方持有实例

用法::

    fc = FailureCounter()
    try:
        score = evaluate(...)
    except Exception as e:
        fc.record('eval_exception', expr_str, exc=e)
        score = -999.0
    ...
    print(fc.summary())          # 人类可读
    report['failure_rate'] = fc.failure_rate   # 机器可读，进 SearchReport
"""

from collections import Counter
from typing import Any, Dict, List, Optional

__all__ = ['FailureCounter', 'FAILURE_SENTINEL']

#: 评估失败的哨兵分数。**沿用各引擎既有的 -999.0 口径**，不改数值语义，
#: 只是把它变成一个**可被识别**的常量而非魔法数字。
FAILURE_SENTINEL = -999.0


class FailureCounter:
    """评估失败分类计数 + 失败样本留样。

    [新增] 2026-10-02：GP/MCTS 两侧共用。**纯观测，不参与任何决策。**

    记录三样东西：
      ① `attempts` / `failures` 总数 → 失败率（最关键的单一指标）
      ② `by_reason` 分类计数（如 `eval_exception` / `nan_ratio` / `constant`
         / `fitness_exception` / `non_finite_score`）→ 失败**为什么**发生
      ③ `samples` 前 N 条失败表达式 → 失败**在哪**发生（可人工复现）

    ⚠️ **样本是有偏的**：这里记的是失败样本，不是均匀抽样。要评估总体分布，
       应改用全池对拍探针（P2-33 的 `tmp/strict_probe.py` 一类），两者互补。
    """

    #: 失败样本留存上限（防止长跑把内存吃满）
    MAX_SAMPLES = 50

    def __init__(self, max_samples: int = MAX_SAMPLES):
        self.attempts = 0
        self.failures = 0
        self.by_reason: Counter = Counter()
        self.by_error: Counter = Counter()      # 异常类型名 → 次数
        self._samples: List[Dict[str, Any]] = []
        self._max_samples = int(max_samples)

    # ── 记录 ──────────────────────────────────────────────────────

    def record_attempt(self, n: int = 1) -> None:
        """记一次评估尝试（成功或失败都要记，否则失败率的分母是错的）。"""
        self.attempts += n

    def record(self, reason: str, expression: Optional[str] = None,
               exc: Optional[BaseException] = None, **extra: Any) -> None:
        """记一次失败。

        Args:
            reason: 失败**分类**（稳定的标识符，不要用会变的文案）。
                    建议用：`eval_exception` / `nan_ratio` / `constant_panel`
                    / `fitness_exception` / `non_finite_score` / `shape_mismatch`。
            expression: 失败表达式的**结构签名或字符串**（人工复现用）。
            exc: 捕获到的异常（只取类型名与短消息，**不保留 traceback**
                 —— 防止长跑累积对象）。
            **extra: 附加上下文（如 engine / gen / 动作名）。
        """
        self.failures += 1
        self.by_reason[reason] += 1
        if exc is not None:
            self.by_error[type(exc).__name__] += 1
        if len(self._samples) < self._max_samples:
            sample = {'reason': reason, 'expression': expression}
            if exc is not None:
                sample['error'] = type(exc).__name__
                sample['message'] = str(exc)[:160]
            if extra:
                sample.update(extra)
            self._samples.append(sample)

    # ── 读取 ──────────────────────────────────────────────────────

    @property
    def failure_rate(self) -> float:
        """失败率 ∈ [0, 1]；未记录任何尝试时返回 0.0（不是 NaN，避免下游判错）。

        ⚠️ **调用方须保证 `attempts >= failures`**：本类不自动补记尝试次数
        （一次尝试要么成功、要么失败，是两个事件）。若漏调 `record_attempt()`，
        失败率会 > 1 —— 那说明**计数口径错了**，不是本类的 bug。
        """
        return (self.failures / self.attempts) if self.attempts else 0.0

    def top_reasons(self, n: int = 5) -> List[tuple]:
        """按次数降序的前 n 个失败分类。"""
        return self.by_reason.most_common(n)

    def samples(self, n: int = 10) -> List[Dict[str, Any]]:
        """前 n 条失败样本（用于人工定位；不是均匀抽样）。"""
        return self._samples[:n]

    def reset(self) -> None:
        self.attempts = self.failures = 0
        self.by_reason.clear()
        self.by_error.clear()
        self._samples.clear()

    # ── 导出 ──────────────────────────────────────────────────────

    def summary(self, top_n: int = 5) -> str:
        """一行式摘要，供 `summary()` / `verbose` 打印。"""
        if not self.attempts:
            return '[失败计数] 尚无评估记录'
        head = '[失败计数] %d 次评估 / %d 次失败 (%.2f%%)' % (
            self.attempts, self.failures, self.failure_rate * 100)
        if not self.failures:
            return head + ' — 无失败'
        parts = ['%s=%d' % (r, c) for r, c in self.top_reasons(top_n)]
        tail = '，'.join(parts)
        if self.by_error:
            errs = '，'.join('%s=%d' % (e, c) for e, c in self.by_error.most_common(3))
            tail += ' | 异常: ' + errs
        return head + ' — ' + tail

    def as_dict(self) -> Dict[str, Any]:
        """机器可读快照，供并入 `SearchReport` / 实验记录。"""
        return {
            'attempts': self.attempts,
            'failures': self.failures,
            'failure_rate': round(self.failure_rate, 6),
            'by_reason': dict(self.by_reason),
            'by_error': dict(self.by_error),
            'samples': self._samples[:10],
        }

    def __repr__(self) -> str:
        return '<FailureCounter %d/%d failed=%.2f%%>' % (
            self.failures, self.attempts, self.failure_rate * 100)