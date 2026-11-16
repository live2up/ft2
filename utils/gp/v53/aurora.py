# -*- coding: utf-8 -*-
"""
utils/gp/v53/aurora.py — AURORA 算法组件（gp v6 算法组件化融入 v53）
=============================================================================
[新增] 2026-10-11：把 `gp/v6`（AURORA-XCon 启发式 GP）的算法差异组件化进
  v53 的 DI 体系，落地"统一维护一个 GP 引擎、特色算法靠组件组合"的拍板。
  v6 保持原样（另一种算法的历史实现，不删除）。

算法映射（v6 → 本模块）：
  · 行为空间（extract_factor_stats 8 维 + FactorEncoder MLP）：原样搬运
    （纯 numpy、零树耦合），唯一改动=训练采样随机源收归实例 RandomState
    （v6 用全局 np.random，是不可复现泄漏点）。
  · QD Archive + DNS 局部竞争（AuroraArchive）：规则 1/2/3、sig_quota、
    混合距离 α 冷启动过渡，忠实移植；条目 = (Individual, phi, stats)，
    签名直读 Individual.signature（v4 canonical_key 口径）。
  · 稳态种群管理（AuroraPopulationManager）：实现 v53 PopulationStrategy
    协议。同 gen 重复调用 next_generation 幂等（v53 引擎按岛逐次调用，
    稳态 archive 是全局单态，不能按岛重复进化）。

三个设计决策（2026-10-11 方案讨论的摩擦点处置）：
  ① 行为面板无契约通道 ⇒ BehaviorRegistry.wrap(evaluator) 在调用方闭包内
    提取 stats 登记（键 = canonical_key），v53 内核零改动；缺 stats 的个体
    DNS 拒收（可见、可计数 registry.misses，不静默）。
  ② selection 协议无 exclude 通道 ⇒ 方向感知选择收进 PM 内部（AURORA 论文
    本就是"选择+种群管理一体替换"）。
  ③ dataclasses.replace 丢非字段属性 ⇒ stats/phi 不挂 Individual，由
    archive 条目持有；Individual 只带 signature 作键。

依赖纪律：只依赖 utils.ast.v4 顶层契约面 + 本包组件。本模块不进
v53/__init__.py 契约面（可选策略件，深层导入 from utils.gp.v53.aurora import ...）。

复现口径：断代组件，与 v6 不同 seed 不复现；自身同 seed 可复现（随机源 =
调用方注入的 numpy Generator + AuroraConfig.encoder_seed）。注入组件的 rng
不被引擎 run() 重种（v53 纪律）：复现 = 重新构造同 seed 组件。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

# [调整] 2026-10-22 C 方案：canonical_key 迁 search 适配层（键族统一收拢）。
from utils.search.keys import canonical_key

from .config import Individual, TreeGenConfig
from .population import PopulationManager

logger = logging.getLogger(__name__)

__all__ = [
    'AuroraConfig', 'FactorEncoder', 'extract_factor_stats',
    'BehaviorRegistry', 'AuroraArchive', 'AuroraPopulationManager',
]


@dataclass
class AuroraConfig:
    """AURORA 算法参数（v6 AURA_DEFAULT_CONFIG 的 dataclass 化，默认值逐位同）。"""
    archive_size: int = 300
    dns_k_neighbors: int = 10
    sig_quota: int = 5                  # 每签名最多槽位（0 = 不限制）
    stats_dim: int = 8
    encoder_latent_dim: int = 6
    encoder_hidden_dim: int = 16
    encoder_lr: float = 0.01
    encoder_steps_per_update: int = 50
    encoder_update_every: int = 5       # 编码器重训间隔（代）
    encoder_loss_type: str = 'mse'      # 'mse' 自编码器 / 'triplet' 三元组
    encoder_seed: int = 0               # 编码器随机源（初始化 + 训练采样）
    extinction_period: int = 30
    extinction_retention: float = 0.10
    children_per_gen: int = 200         # 稳态模型每代子代数
    sig_select_temperature: float = 0.3
    # 混合距离冷启动过渡：α×φ距离 + (1-α)×签名距离，按训练次数递进
    mix_alpha_schedule: tuple = (0.30, 0.50, 0.70, 0.85, 1.0)


def extract_factor_stats(factor_values: np.ndarray) -> np.ndarray:
    """因子输出矩阵 (T,N) → 8 维统计摘要（自 v6 原样搬运）。

    0 mean / 1 std / 2 skew / 3 kurt / 4 hit_rate(>0 比例)
    5 autocorr_lag1 / 6 top_ratio(>80%分位) / 7 turnover(日间排名变化率)
    """
    fv = np.nan_to_num(np.asarray(factor_values, dtype=float),
                       nan=0.0, posinf=0.0, neginf=0.0)
    flat = fv.ravel()
    flat = flat[np.isfinite(flat)]
    if len(flat) < 2:
        return np.zeros(8)

    stats = np.zeros(8)
    flat = np.clip(flat, -100.0, 100.0)     # 防异常值致编码器 matmul 溢出
    stats[0] = float(np.mean(flat))
    stats[1] = float(np.std(flat)) if len(flat) > 1 else 0.0

    if stats[1] > 1e-10:
        centered = flat - stats[0]
        stats[2] = float(np.mean(centered ** 3) / (stats[1] ** 3))
        stats[3] = float(np.mean(centered ** 4) / (stats[1] ** 4))
        stats[2] = max(-5.0, min(5.0, stats[2]))
        stats[3] = max(1.0, min(15.0, stats[3]))

    stats[4] = float(np.mean(flat > 0))

    if fv.ndim == 2 and fv.shape[0] > 1:
        row_mean = np.mean(fv, axis=1)
        row_mean = row_mean[np.isfinite(row_mean)]
        if len(row_mean) > 1:
            rm = row_mean - np.mean(row_mean)
            denom = np.sum(rm ** 2)
            if denom > 1e-10:
                stats[5] = float(np.sum(rm[:-1] * rm[1:]) / denom)
                stats[5] = max(-1.0, min(1.0, stats[5]))

    thresh = np.percentile(flat, 80) if len(flat) >= 5 else stats[0]
    top_vals = flat[flat >= thresh]
    stats[6] = float(np.mean(top_vals) / (abs(stats[0]) + 1e-10)) \
        if len(top_vals) > 0 else 1.0

    if fv.ndim == 2 and fv.shape[0] >= 2:
        rank_changes = []
        for t in range(1, min(fv.shape[0], 252)):
            r0 = np.argsort(np.argsort(fv[t - 1]))
            r1 = np.argsort(np.argsort(fv[t]))
            valid = np.isfinite(r0) & np.isfinite(r1)
            if valid.sum() > 1:
                rank_changes.append(
                    np.mean(np.abs(r0[valid] - r1[valid])) / len(valid))
        if rank_changes:
            stats[7] = float(np.mean(rank_changes[-20:]))

    return np.nan_to_num(stats, nan=0.0)


class FactorEncoder:
    """2层 MLP: 因子统计摘要 → 潜在向量 φ（'mse' 自编码器 / 'triplet' 三元组）。

    [调整] 2026-10-11：随机源收归实例 RandomState（见模块头"算法映射"）。
    """

    def __init__(self, input_dim: int = 8, latent_dim: int = 6,
                 hidden_dim: int = 16, loss_type: str = 'mse',
                 seed: int = 0):
        self.input_dim = input_dim
        self.latent_dim = latent_dim
        self.hidden_dim = hidden_dim
        self.loss_type = loss_type

        rng = np.random.RandomState(seed)
        self._rng = rng

        self.W1 = rng.randn(input_dim, hidden_dim) * np.sqrt(2.0 / input_dim)
        self.b1 = np.zeros(hidden_dim)
        self.W2 = rng.randn(hidden_dim, latent_dim) * np.sqrt(2.0 / hidden_dim)
        self.b2 = np.zeros(latent_dim)
        self.W3 = rng.randn(latent_dim, hidden_dim) * np.sqrt(2.0 / latent_dim)
        self.b3 = np.zeros(hidden_dim)
        self.W4 = rng.randn(hidden_dim, input_dim) * np.sqrt(2.0 / hidden_dim)
        self.b4 = np.zeros(input_dim)

    def encode(self, stats: np.ndarray) -> np.ndarray:
        """stats (N, input_dim) → phi (N, latent_dim)"""
        h = np.maximum(0, stats @ self.W1 + self.b1)
        return h @ self.W2 + self.b2

    def decode(self, phi: np.ndarray) -> np.ndarray:
        """phi (N, latent_dim) → reconstructed stats (N, input_dim)"""
        h = np.maximum(0, phi @ self.W3 + self.b3)
        return h @ self.W4 + self.b4

    def _train_mse(self, stats: np.ndarray, lr: float) -> float:
        """单步 MSE 自编码器训练（手动反向传播，零深度学习框架依赖）。"""
        N = stats.shape[0]
        h1 = np.maximum(0, stats @ self.W1 + self.b1)
        phi = h1 @ self.W2 + self.b2
        h2 = np.maximum(0, phi @ self.W3 + self.b3)
        recon = h2 @ self.W4 + self.b4
        loss = float(np.mean((recon - stats) ** 2))

        d_recon = 2 * (recon - stats) / N
        d_h2 = d_recon @ self.W4.T
        d_h2[h2 <= 0] = 0
        grad_W4 = h2.T @ d_recon
        grad_b4 = d_recon.sum(0)
        grad_W3 = phi.T @ d_h2
        grad_b3 = d_h2.sum(0)
        d_phi = d_h2 @ self.W3.T
        grad_W2 = h1.T @ d_phi
        grad_b2 = d_phi.sum(0)
        d_h1 = d_phi @ self.W2.T
        d_h1[h1 <= 0] = 0
        grad_W1 = stats.T @ d_h1
        grad_b1 = d_h1.sum(0)

        self.W1 -= lr * grad_W1; self.b1 -= lr * grad_b1
        self.W2 -= lr * grad_W2; self.b2 -= lr * grad_b2
        self.W3 -= lr * grad_W3; self.b3 -= lr * grad_b3
        self.W4 -= lr * grad_W4; self.b4 -= lr * grad_b4
        return loss

    def _train_triplet(self, anchors, positives, negatives,
                       margin: float, lr: float) -> float:
        """单步 Triplet Loss 训练（φ 空间：fitness 近者聚、远者散）。"""
        N = anchors.shape[0]

        def _fwd(x):
            h = np.maximum(0, x @ self.W1 + self.b1)
            return h, h @ self.W2 + self.b2

        h_a, phi_a = _fwd(anchors)
        h_p, phi_p = _fwd(positives)
        h_n, phi_n = _fwd(negatives)
        d_pos = np.sum((phi_a - phi_p) ** 2, axis=1)
        d_neg = np.sum((phi_a - phi_n) ** 2, axis=1)
        margin_loss = d_pos - d_neg + margin
        active = margin_loss > 0
        if not active.any():
            return 0.0

        active_mask = active[:, None].astype(float)
        g_phi_a = 2 * (phi_n - phi_p) * active_mask / N
        g_phi_p = -2 * (phi_a - phi_p) * active_mask / N
        g_phi_n = 2 * (phi_a - phi_n) * active_mask / N
        g_W2 = (h_a.T @ g_phi_a + h_p.T @ g_phi_p + h_n.T @ g_phi_n)
        g_b2 = g_phi_a.sum(0) + g_phi_p.sum(0) + g_phi_n.sum(0)

        def _back_h(g_phi, h):
            g_h = g_phi @ self.W2.T
            g_h[h <= 0] = 0
            return g_h

        g_h_a = _back_h(g_phi_a, h_a)
        g_h_p = _back_h(g_phi_p, h_p)
        g_h_n = _back_h(g_phi_n, h_n)
        g_W1 = (anchors.T @ g_h_a + positives.T @ g_h_p + negatives.T @ g_h_n)
        g_b1 = g_h_a.sum(0) + g_h_p.sum(0) + g_h_n.sum(0)

        self.W1 -= lr * g_W1; self.b1 -= lr * g_b1
        self.W2 -= lr * g_W2; self.b2 -= lr * g_b2
        return float(margin_loss[active].mean())

    def fit_stats(self, stats: np.ndarray, steps: int = 50, lr: float = 0.01,
                  fitnesses: Optional[np.ndarray] = None) -> List[float]:
        """训练编码器（v6 fit 的签名调整：直收 stats 矩阵，与个体解耦）。

        fitnesses 仅 triplet 模式需要（按 fitness 近/远构造正负例）。
        """
        stats_arr = np.asarray(stats, dtype=float)
        if len(stats_arr) < 10:
            return []
        losses = []
        for _ in range(steps):
            if self.loss_type == 'triplet' and len(stats_arr) >= 3 \
                    and fitnesses is not None:
                idx = self._rng.choice(len(stats_arr),
                                       size=min(len(stats_arr), 64),
                                       replace=False)
                batch = stats_arr[idx]
                fits = np.asarray(fitnesses, dtype=float)[idx]
                anchors, positives, negatives = [], [], []
                for i in range(len(batch)):
                    diff = np.abs(fits - fits[i])
                    diff[i] = np.inf
                    anchors.append(batch[i])
                    positives.append(batch[diff.argmin()])
                    negatives.append(batch[diff.argmax()])
                margin = self._dynamic_margin(stats_arr)
                loss = self._train_triplet(np.array(anchors), np.array(positives),
                                           np.array(negatives), margin, lr)
            else:
                idx = self._rng.choice(len(stats_arr),
                                       size=min(len(stats_arr), 64),
                                       replace=False)
                loss = self._train_mse(stats_arr[idx], lr)
            losses.append(loss)
        return losses

    def _dynamic_margin(self, stats_arr: np.ndarray) -> float:
        """动态边界：采样两解间最小 φ 距离的均值。"""
        if len(stats_arr) < 2:
            return 1.0
        idx = self._rng.choice(len(stats_arr),
                               size=min(len(stats_arr), 50), replace=False)
        phi = self.encode(stats_arr[idx])
        dists = []
        for i in range(len(phi)):
            d = np.sum((phi[i] - phi) ** 2, axis=1)
            d[i] = np.inf
            dists.append(d.min())
        return float(np.mean(dists)) if dists else 1.0


# ════════════════════════════════════════════════════════════════════════
# BehaviorRegistry — 行为统计注册表（摩擦点①的处置）
# ════════════════════════════════════════════════════════════════════════

class BehaviorRegistry:
    """`{signature: stats}` 注册表 + evaluator 包装器。

    用法（调用方闭包，v53 内核零改动）：
        registry = BehaviorRegistry()
        evaluator = registry.wrap(make_evaluator_ir(data))
        # 评估即登记；AuroraPopulationManager 按 Individual.signature 取 stats

    [设计] 统计提取失败/非有限面板只记 `misses` 不计表——缺 stats 的个体
      会被 DNS 拒收，失败因此**可见可计数**，而非静默漏登记（红线 2）。
    """

    def __init__(self):
        self._stats: Dict[str, np.ndarray] = {}
        self.misses: int = 0

    def wrap(self, evaluator):
        def wrapped(tree):
            panel = evaluator(tree)
            try:
                self._stats[canonical_key(tree)] = extract_factor_stats(panel)
            except Exception:
                self.misses += 1
            return panel
        return wrapped

    def get(self, signature: str) -> Optional[np.ndarray]:
        return self._stats.get(signature)

    def __len__(self) -> int:
        return len(self._stats)


# ════════════════════════════════════════════════════════════════════════
# AuroraArchive — 非结构化 archive + DNS 局部竞争（自 v6 忠实移植）
# ════════════════════════════════════════════════════════════════════════

class ArchiveEntry:
    """archive 条目：Individual（树/fitness/签名）+ 行为 φ + 统计 stats。

    [设计] phi/stats 挂条目而非 Individual（摩擦点③：v53 的精英/追踪池用
      dataclasses.replace 复制个体，非字段属性会静默丢失）。
    """

    __slots__ = ('individual', 'phi', 'stats')

    def __init__(self, individual: Individual, phi, stats):
        self.individual = individual
        self.phi = phi
        self.stats = stats

    @property
    def fitness(self) -> float:
        return self.individual.fitness

    @property
    def signature(self) -> str:
        return self.individual.signature or ''


class AuroraArchive:
    """非结构化解档案，DNS (Dominated Novelty Search) 局部竞争替换。

    与 MAP-Elites 网格不同：无预定义网格，个体在连续 φ 空间按距离竞争；
    容量满 → k 近邻 + 签名保护（sig_quota）的局部替换。
    混合距离 = α×φ距离 + (1-α)×签名距离（冷启动 α 小，编码器成熟后 →1）。
    """

    # [调整] 2026-10-11 参数命名对齐 v53 规范（参数名跟类型走）：
    #   `config` 在 v53 全引擎专指 EvolutionConfig，AuroraConfig 形参/属性
    #   改名 aurora_config / self._ac（与 AuroraPopulationManager 同写法）。
    def __init__(self, aurora_config: AuroraConfig, rng: np.random.Generator):
        self._ac = aurora_config
        self._rng = rng
        self._entries: List[ArchiveEntry] = []
        self._phi_cache: Optional[np.ndarray] = None
        self._sig_counts: Dict[str, int] = {}
        self.mix_alpha: float = aurora_config.mix_alpha_schedule[0]

    def __len__(self) -> int:
        return len(self._entries)

    def entries(self) -> List[ArchiveEntry]:
        return list(self._entries)

    def get_best(self) -> Optional[ArchiveEntry]:
        if not self._entries:
            return None
        return max(self._entries, key=lambda e: e.fitness)

    def _rebuild_cache(self):
        if self._entries:
            self._phi_cache = np.stack([e.phi for e in self._entries])
        else:
            self._phi_cache = None

    def reencode(self, encoder: FactorEncoder) -> None:
        """编码器重训后全量重编码（φ 空间漂移 ⇒ 缓存必须重建）。"""
        for e in self._entries:
            if e.stats is not None:
                e.phi = encoder.encode(e.stats.reshape(1, -1)).ravel()
        self._rebuild_cache()

    def try_add(self, individual: Individual, stats, phi) -> bool:
        """尝试入档。phi=None（缺行为统计）⇒ 拒收（DNS 无从计算距离）。"""
        if phi is None:
            return False
        entry = ArchiveEntry(individual, np.asarray(phi, dtype=float), stats)
        if len(self._entries) < self._ac.archive_size:
            self._entries.append(entry)
            sig = entry.signature
            self._sig_counts[sig] = self._sig_counts.get(sig, 0) + 1
            self._phi_cache = None
            return True
        return self._dns_replace(entry)

    def _dns_replace(self, cand: ArchiveEntry) -> bool:
        """DNS 局部竞争 + signature 多样性保护（规则 1/2/3 与 v6 逐条同）。"""
        if self._phi_cache is None:
            self._rebuild_cache()
        if self._phi_cache is None or len(self._phi_cache) < 1:
            self._entries.append(cand)
            self._sig_counts[cand.signature] = \
                self._sig_counts.get(cand.signature, 0) + 1
            return True

        quota = self._ac.sig_quota
        cand_sig = cand.signature
        cand_count = self._sig_counts.get(cand_sig, 0)

        # 混合距离：α<1 时用签名距离兜底（编码器未成熟，不同签名不因 φ 误判近邻）
        phi_dists = np.sum((self._phi_cache - cand.phi.reshape(1, -1)) ** 2,
                           axis=1)
        alpha = self.mix_alpha
        if alpha < 1.0:
            sig_dists = np.array([
                0.0 if e.signature == cand_sig else 1.0 for e in self._entries])
            phi_range = phi_dists.max() - phi_dists.min()
            phi_norm = ((phi_dists - phi_dists.min()) / phi_range
                        if phi_range > 1e-10 else phi_dists)
            dists = alpha * phi_norm + (1.0 - alpha) * sig_dists
        else:
            dists = phi_dists
        k = min(self._ac.dns_k_neighbors, len(dists))
        neighbor_idx = np.argpartition(dists, k - 1)[:k]

        neighbor_sigs: Dict[str, List[int]] = {}
        for ni in neighbor_idx:
            neighbor_sigs.setdefault(self._entries[ni].signature, []).append(ni)
        same_sig_neighbors = neighbor_sigs.get(cand_sig, [])

        # 规则 1：新签名且未过量 → 优先替换近邻中过量签名的最低 fitness 者
        if not same_sig_neighbors and (quota <= 0 or cand_count < quota):
            over_sig, over_indices = max(neighbor_sigs.items(),
                                         key=lambda x: len(x[1]))
            if self._sig_counts.get(over_sig, 0) > 1:
                over_indices.sort(key=lambda i: self._entries[i].fitness)
                replace_idx = over_indices[0]
            else:
                replace_idx = None
                for ni in sorted(neighbor_idx, key=lambda i: -dists[i]):
                    if self._sig_counts.get(self._entries[ni].signature, 0) > 1:
                        replace_idx = ni
                        break
                if replace_idx is None:
                    replace_idx = neighbor_idx[int(np.argmax(dists[neighbor_idx]))]
            self._do_replace(replace_idx, cand)
            return True

        # 规则 2：候选签名已过量 → 必须显著优于同签名最差者（5% 提升）
        if quota > 0 and cand_count >= quota:
            if same_sig_neighbors:
                worst_same = min(same_sig_neighbors,
                                 key=lambda i: self._entries[i].fitness)
                worst_fitness = self._entries[worst_same].fitness
                # [修复] 2026-11-16 负分按幅度改善 5%：-0.5 的门槛为 -0.475；
                #   原 w*1.05=-0.525 会放行更差的 -0.52。正分原式不变。
                threshold = (worst_fitness * 1.05 if worst_fitness >= 0
                             else worst_fitness + 0.05 * abs(worst_fitness))
                if cand.fitness > threshold:
                    self._do_replace(worst_same, cand)
                    return True
            return False

        # 规则 3：正常 DNS——被近邻支配（fitness 更高且距离比中位更近）⇒ 拒收
        median_d = float(np.median(dists))
        for ni in neighbor_idx:
            if self._entries[ni].fitness > cand.fitness and dists[ni] < median_d:
                return False

        targets = []
        for ni in neighbor_idx:
            e = self._entries[ni]
            if cand.fitness > e.fitness:
                over_bonus = 2.0 if self._sig_counts.get(e.signature, 0) > quota > 0 else 0.0
                targets.append((ni, e.fitness + over_bonus * 0.5))
        if targets:
            targets.sort(key=lambda x: x[1])
            for ni, _ in targets:
                ns = self._entries[ni].signature
                # 不删某签名最后一个代表（保护灭绝级多样性）
                if self._sig_counts.get(ns, 0) <= 1 and ns != cand_sig:
                    continue
                self._do_replace(ni, cand)
                return True

        for ni in sorted(neighbor_idx, key=lambda i: -dists[i]):
            if self._sig_counts.get(self._entries[ni].signature, 0) > 1:
                self._do_replace(ni, cand)
                return True
        farthest = neighbor_idx[int(np.argmax(dists[neighbor_idx]))]
        self._do_replace(farthest, cand)
        return True

    def _do_replace(self, idx: int, cand: ArchiveEntry):
        old_sig = self._entries[idx].signature
        self._sig_counts[old_sig] = max(0, self._sig_counts.get(old_sig, 1) - 1)
        self._sig_counts[cand.signature] = \
            self._sig_counts.get(cand.signature, 0) + 1
        self._entries[idx] = cand
        self._phi_cache = None

    def extinction(self) -> None:
        """周期性灭绝：保留 best + 随机 retention% 个体（v6 语义）。"""
        if len(self._entries) <= 1:
            return
        best = self.get_best()
        retain_n = max(2, int(len(self._entries)
                              * self._ac.extinction_retention))
        others = [e for e in self._entries if e is not best]
        survivors = [best]
        if others and retain_n > 1:
            pick = self._rng.choice(len(others),
                                    size=min(retain_n - 1, len(others)),
                                    replace=False)
            survivors.extend(others[i] for i in pick)
        self._entries = survivors
        self._phi_cache = None
        self._sig_counts = {}
        for e in self._entries:
            self._sig_counts[e.signature] = self._sig_counts.get(e.signature, 0) + 1
        logger.info('[AURORA] 灭绝: %d 个体存活, %d 个签名方向',
                    len(survivors), len(self._sig_counts))


# ════════════════════════════════════════════════════════════════════════
# AuroraPopulationManager — 稳态种群策略（PopulationStrategy 实现）
# ════════════════════════════════════════════════════════════════════════

class AuroraPopulationManager(PopulationManager):
    """AURORA 稳态种群管理：archive = 种群本身，DNS 竞争替代 fitness 排序淘汰。

    与默认 `PopulationManager`（代际模型）的语义差异：
      · 每代只生 `children_per_gen` 个子代（而非整代更替）；archive 跨代存续；
      · 亲本选择 = archive 方向感知采样（签名 softmax(fitness/T) → 签名内均匀，
        交叉排除 p1 签名鼓励跨方向重组）——**注入的 `selection` 槽位不被消费**
        （摩擦点②：AURORA 是"选择+种群一体替换"，exclude 通道放协议外）；
      · `elite_ratio` / `random_inject_ratio` / `explore_ratio` 是代际模型概念，
        本策略不消费（archive 存续 + DNS 已承担保留/多样性职责）；
      · 定时器：每 `encoder_update_every` 代重训编码器 + 重编码 + mix_alpha
        递进；每 `extinction_period` 代灭绝。
      · **同 gen 幂等**：引擎按岛逐次调用本方法，稳态 archive 是全局单态，
        同 `gen` 的重复调用直接返回当前 archive（不重复进化、不重复消耗 rng）。

    与引擎 `run()` 的衔接：返回值为**当前 archive 全体的 Individual 列表**
    （direction_tracker / best_tracker 因此看到整个行为多样的 archive，
    而非仅本代子代——这正是 QD 算法想要的报告口径）。
    """

    def __init__(self, tree_config: TreeGenConfig, rng: np.random.Generator,
                 evaluator, fitness, quick_filter,
                 behavior: BehaviorRegistry,
                 aurora_config: AuroraConfig = None,
                 encoder: FactorEncoder = None,
                 scope_facts=None, parsimony_penalty: float = 0.001,
                 max_depth: int = 6, failure_counter=None):
        super().__init__(tree_config=tree_config, rng=rng, evaluator=evaluator,
                         fitness=fitness, quick_filter=quick_filter,
                         scope_facts=scope_facts,
                         parsimony_penalty=parsimony_penalty,
                         max_depth=max_depth, failure_counter=failure_counter)
        self.behavior = behavior
        self._ac = aurora_config or AuroraConfig()
        self.encoder = encoder or FactorEncoder(
            input_dim=self._ac.stats_dim,
            latent_dim=self._ac.encoder_latent_dim,
            hidden_dim=self._ac.encoder_hidden_dim,
            loss_type=self._ac.encoder_loss_type,
            seed=self._ac.encoder_seed)
        self.archive = AuroraArchive(self._ac, rng=self.rng)
        self._last_gen: int = -1
        self._train_count: int = 0
        self._encoder_losses: List[float] = []

    # ── 初始化 ──

    def fill_population(self, target_size: int, seed_ratio: float = 0.1,
                        seeds: List = None,
                        motif_seeds: List[str] = None) -> List[Individual]:
        """种子 + 探索通道填充 → 评估 → 编码 → DNS 归档（对齐 v53 填充语义）。"""
        from .tree_gen import _random_tree_explore

        # [修复] 2026-10-11 复审发现①：填充数取 min(target_size, archive_size)。
        #   引擎传入的 target_size=population_size(默认500) 可能大于 archive 容量
        #   (默认300)——v6 原版初始化只生成 archive_size 个；超容候选会被 DNS
        #   直接丢弃，评估它们的预算纯属浪费（默认配置下浪费 40%）。
        target_size = min(target_size, self._ac.archive_size)
        # [修复] 2026-10-11 复审发现②：重置幂等守卫。_last_gen 跨 run() 存活，
        #   同一 PM 实例二次运行且首轮 generations=1 时，新的 gen=0 会被误判
        #   "已执行"而跳过整个稳态步。fill 是每次 run() 的必经入口，重置点放这里。
        self._last_gen = -1

        candidates: List[Individual] = []
        seed_specs = list(seeds) if seeds else []
        motif_exprs = list(motif_seeds) if motif_seeds else []
        seed_count = max(1, int(target_size * seed_ratio))

        for spec in seed_specs[:seed_count]:
            try:
                ind = Individual.from_expr(str(spec.expression))
            except Exception:
                continue
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = getattr(spec, 'source', '')   # 契约1 溯源保留
            self._record_scope_outside(ind)                  # 豁免但可见
            candidates.append(ind)
        for expr in motif_exprs[:max(0, seed_count - len(seed_specs))]:
            try:
                ind = Individual.from_expr(expr)
            except Exception:
                continue
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            ind._seed_source = 'motif'
            self._record_scope_outside(ind)
            candidates.append(ind)

        while len(candidates) < target_size:
            tree = _random_tree_explore(self.tree_config, self.max_depth)
            ind = Individual(tree=tree)
            if not self._constraint_check(ind):
                continue
            if self.quick_filter and not self.quick_filter.accept(ind):
                continue
            ind.fitness = self._evaluate(ind)
            candidates.append(ind)

        for ind in candidates:
            self._encode_and_add(ind)
        # 初始编码器训练（v6 同：archive ≥10 即启动）
        if len(self.archive) >= 10:
            self._train_encoder_step()
        return [e.individual for e in self.archive.entries()]

    # ── 稳态代际步 ──

    def next_generation(self, population: List[Individual],
                        config, selection, crossover, mutation,
                        explore_ratio: float = 0.15,
                        elite_ratio: float = 0.1,
                        random_inject_ratio: float = 0.03,
                        gen: int = 0,
                        op_probs: Optional[Dict[str, float]] = None,
                        target_size: Optional[int] = None) -> List[Individual]:
        """稳态步：生 children_per_gen 子代 → 评估 → DNS 归档 → 定时器。"""
        from .tree_gen import _random_tree, _random_tree_explore

        if gen == self._last_gen:           # 岛屿循环幂等（见类 docstring）
            return [e.individual for e in self.archive.entries()]
        self._last_gen = gen

        _cp = config.crossover_prob if op_probs is None else op_probs.get(
            'crossover_prob', config.crossover_prob)
        _mp = config.mutation_prob if op_probs is None else op_probs.get(
            'mutation_prob', config.mutation_prob)

        for _ in range(self._ac.children_per_gen):
            r = self.rng.random()
            child = None
            if r < _cp and len(self.archive) >= 2:
                p1 = self._select_parent()
                # 交叉排除 p1 签名 → 跨方向重组（同方向交叉只产同族变体）
                p2 = self._select_parent(
                    exclude_sig=p1.signature if p1 is not None else None)
                if p1 is not None and p2 is not None:
                    c1, _c2 = crossover.crossover(p1, p2, self.tree_config,
                                                  self.rng, gen)
                    # [口径] 只收 c1：v6 语义 = 每次交叉事件产一个子代；
                    #   v53 的 c2 是 donor 克隆（无遗传变化），收它会稀释子代预算。
                    child = c1
            elif r < _cp + _mp:
                parent = self._select_parent()
                if parent is not None:
                    child = mutation.mutate(parent, self.tree_config,
                                            self.rng, gen)
            else:
                parent = self._select_parent()
                if parent is not None:
                    # 克隆分支：IR 不可变 ⇒ 共享安全；须显式评估补分
                    child = Individual(tree=parent.tree,
                                       generation=parent.generation + 1)
            if child is None:
                child = Individual(
                    tree=_random_tree(self.tree_config, self.max_depth),
                    generation=gen + 1)

            if not self._constraint_check(child) or (
                    self.quick_filter is not None
                    and not self.quick_filter.accept(child)):
                continue                        # 不评估、不占 archive（同 v53 语义）
            child.fitness = self._evaluate(child)
            self._encode_and_add(child)

        # 定时器（均在 gen>0：第 0 代 archive 刚初始化完毕）
        if gen > 0 and gen % self._ac.encoder_update_every == 0:
            self._train_encoder_step()
        if gen > 0 and gen % self._ac.extinction_period == 0:
            self.archive.extinction()

        return [e.individual for e in self.archive.entries()]

    # ── 内部 ──

    def _encode_and_add(self, ind: Individual) -> bool:
        """行为统计 → φ → DNS 归档。缺 stats（包装器未登记）⇒ DNS 拒收。"""
        if ind.fitness is None or ind.fitness <= -900:
            return False
        stats = self.behavior.get(ind.signature)
        if stats is None:
            return False
        phi = self.encoder.encode(stats.reshape(1, -1)).ravel()
        return self.archive.try_add(ind, stats, phi)

    def _select_parent(self, exclude_sig: str = None) -> Optional[Individual]:
        """方向感知选择：签名按 softmax(max_fitness/T) 加权，签名内均匀。

        T 小 → 好方向强加权（v6 实测：纯等权稀释好方向，冠军 fit 1.174→0.676）。
        """
        groups: Dict[str, List[ArchiveEntry]] = {}
        for e in self.archive.entries():
            groups.setdefault(e.signature, []).append(e)
        if not groups:
            return None
        if exclude_sig and len(groups) > 1:
            filtered = {k: v for k, v in groups.items() if k != exclude_sig}
            if filtered:
                groups = filtered
        sigs = list(groups)
        max_fits = np.array([max(e.fitness for e in groups[s]) for s in sigs])
        max_fits = max_fits - max_fits.max()      # 数值稳定
        T = max(self._ac.sig_select_temperature, 1e-6)
        probs = np.exp(max_fits / T)
        probs = probs / probs.sum()
        sig = sigs[int(self.rng.choice(len(sigs), p=probs))]
        group = groups[sig]
        return group[int(self.rng.integers(len(group)))].individual

    def _train_encoder_step(self) -> None:
        """用当前 archive 训练编码器 + 全量重编码 + mix_alpha 递进。"""
        valid = [e for e in self.archive.entries()
                 if e.stats is not None and e.fitness > -900]
        if len(valid) < 10:
            return
        stats = np.stack([e.stats for e in valid])
        fits = np.array([e.fitness for e in valid], dtype=float)
        self._encoder_losses.extend(self.encoder.fit_stats(
            stats, steps=self._ac.encoder_steps_per_update,
            lr=self._ac.encoder_lr, fitnesses=fits))
        self._train_count += 1
        schedule = self._ac.mix_alpha_schedule
        self.archive.mix_alpha = schedule[min(self._train_count,
                                              len(schedule) - 1)]
        self.archive.reencode(self.encoder)
