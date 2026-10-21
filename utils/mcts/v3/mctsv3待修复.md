# MCTS v3 待修复清单

> 建立：2026-10-09 ｜ 来源：AI_tez2 `exp5`（GP v53 ↔ MCTS v3 单变量空间对照）**动手前的装配探针**
> **状态：2026-10-10 M3-01/02/03 全部修复**（修复方案 = 下述方案 1 + 树级类型闸，
> 验证见 §〇 状态表；§一~§三保留为问题档案）
> 复现脚本（只读，未改 ft2 任何代码）：
> - `d:\01-Doc\Quant\AI_tez2\tmp\probe_mcts_v3_depth_gate.py` —— 深度闸（M3-01）
> - `d:\01-Doc\Quant\AI_tez2\tmp\probe_mcts_v3_eval_failures.py` —— 失败样本异常源定位
> - `d:\01-Doc\Quant\AI_tez2\tmp\probe_mcts_v3_graft_failures.py` —— 失败率归因（M3-02/M3-03）

## 〇、状态总览

| # | 问题 | 严重度 | 状态 | 影响面 |
|:--|:---|:--|:--|:---|
| **M3-01** | **表达式深度无闸**：`EngineConfig.max_depth` 死参数，且换代后无替代闸 | 🔴 高 | ✅ **已修（2026-10-10）** | expand 接线表达式深度硬闸（v4 `depth()` 口径，`None`=不限，默认 6）；种子超深告警；回归 g04 |
| **M3-02** | **`Graft` 跨槽类嫁接**：常量会落进数据位 | 🟠 中高 | ✅ **已修（2026-10-10）** | v4 新增 `const_data_sites` 谓词，expand 类型闸渠道无关拦截；回归 g05 |
| **M3-03** | 残余"常量进数据位"通道（关闭 graft 后仍有） | 🟡 中 | ✅ **已修（2026-10-10）** | 真凶定位 = `change_function`（`siblings` 只按 n_min/n_max 匹配不区分 data_args + `_coerce_kept_slots` 只查参数位）；与 M3-02 同闸关闭，无需逐动作修 |

**修复后实测（2026-10-10，同探针复跑）**：
- 深度闸：`EngineConfig(max_depth=2)` 零注入下越界 **0/17**（原 934/1082=86.5%），耗时 54.3s→0.2s；实测 B 的鸭子面注入闸拦截 0 次（内建闸先行，注入件可退役）。
- 类型闸：graft 开关间失败率落差消除——CLOSE 25.2%→**0.0%** / AMOUNT 6.1%→**0.5%**（原落差 8.7×）；`persist(3,5)`/`ts_cov(x,0.5,20)`/`reg_resid(x,0.1,20)` 型样本全消失。残余失败全部是 `exp(...)` 溢出触发 fitness 侧 histogram 异常（§四，AI_tez2 另案）。
- 回归：v4 23+1 / mcts v3 42+2 / gp v53 35 全绿（gp 未接线，零影响确认）。
- 附带新增：`MCTSTree.expand_rejects`（dup/depth/scope/type/avoid 五桶拒绝计数，闸压可观测）。

**非 MCTS 侧（顺带发现，另案登记）**：AI_tez2 `shared/descriptive_v3.py:509` 对"溢出/近常数面板"**抛 `ValueError`**（`np.histogram: Too many bins…`）而不是判退化 —— 详见 §四。

---

## 一、M3-01 表达式深度无闸（`max_depth` 死参数）

### 1.1 事实

| 检查点 | 结论 |
|:---|:---|
| `tree.expand(max_depth=…)` | **形参在签名里，函数体内零消费**（`v3/tree.py:83-157`）；`v3/tree.py:18` 已自登记："`max_depth` 形参自 v2 原样保留但 v2 expand 体内未消费 …… 留作未来扩展位" |
| 有别的深度消费点吗？ | **没有**。全 v3 包内 `max_depth` 仅三处：`engine.py:350`（透传给 expand）、`config.py:43`（字段）、`ops.py:195`（`structural_subtree_keys` 的**子树哈希**深度区间，**与搜索空间无关**） |
| 验证闸查深度吗？ | **不查**。v4 `ScopeFacts.violations`（`utils/ast/v4/facts.py`，2026-10-21 由 registry.py 拆出）只查三件事：函数白名单 / 变量闭集 / arity |
| v2 是怎么有深度闸的？ | **外部注入**：v2 `expand(cm=…)` 消费 `ConstraintManager`，AI_tez 脚本注入了 `SemanticConstraint(max_depth=4, min_variables=1)`（如 `AI_tez/exp1/05-a-…py:216`）。v3 换代把 `cm` 位换成 `scope_facts`，**深度语义没有对应物 ⇒ 闸丢失** |
| 有没有软性约束？ | 有但**不约束表达力**：`BayesianUCB` 的 `(1-γ)^depth` 折扣作用在 **`MCTSNode.depth`（动作层数）**，不是表达式深度（`v3/selection.py:90`） |

### 1.2 实测（600 iter / branch=3 / arm=AMOUNT / 声明的 `max_depth=2`）

```
深度分布(v4 depth)：{1: 8, 2: 140, 3: 335, 4: 303, 5: 179, 6: 86, 7: 26, 8: 5}
越界(>2) 节点 = 934 / 1082（86.5%）
最深节点 depth=8: p4(ema(ts_argmax(cos(hv(ts_rank(softsign(AMOUNT), 40), 60)), 10), 40))
冠军      depth=3: ts_rank(softsign(AMOUNT), 20)      ← 连"最终交付的解"都越界
```

⇒ **不只是深尾越界：被当作结果输出的冠军表达式本身就超过配置上限**，即配置对搜索空间与结果都在"说谎"。

### 1.3 修复方案（二选一 + 一条临时绕行）

**方案 1（推荐 · 最小改动 · 与 GP 同语义）**：让 `expand` 真正消费形参。
在 `tree.py` 的查重（`canonical_key`）之后、验证闸之前加一行：

```python
from utils.ast.v4 import depth as _expr_depth      # 模块顶部
if max_depth is not None and _expr_depth(new_tree) > max_depth:
    continue
```

- 语义口径：**表达式深度**（v4 `depth()`，叶=1），与 GP v53 完全对齐（GP 侧 `operators.py:212-213` 变异后置校验 + `:114` 交叉校验都用 v4 `depth`）；
- 顺手把 `config.py:43` 注释从"最大树深度"改为"**最大表达式深度**（v4 `depth()` 口径）"，与 `MCTSNode.depth`（动作层数）区分，避免再被误读。

**方案 2（不推荐）**：重造 v2 的 `ConstraintManager` 注入位。v3 已全面弃用 `utils/ast/constraints` 的约束器族（绑 Python ast，喂 IR 会静默判非法），重造成本高、且与 v3 的 `ScopeFacts` 事实面重复。

**临时绕行（不改 ft2，已验证有效）**：注入鸭子面 `scope_facts`（该槽不在构造期协议闸 `_PROTOCOL_SLOTS` 内，只被 `expand` 以 `violations()` 消费）：

```python
class DepthGatedFacts:
    def __init__(self, facts, max_depth):
        self._facts, self.max_depth, self.blocked = facts, max_depth, 0
    def violations(self, tree):
        v = self._facts.violations(tree)
        if v:
            return v
        d = v4_depth(tree)
        if d > self.max_depth:
            self.blocked += 1
            return [f'表达式深度 {d} > {self.max_depth}']
        return []
```

实测（`max_depth=2`）：越界 **0/17**，闸拦截 752 次。
⚠️ 注意：闸太紧会**掐死搜索**（AMOUNT 臂 depth≤2 的可达空间只有 17 个表达式，0.1s 收敛）—— 对齐 GP 应设 **4**。

**验收**：新增回归（如 `d07 深度闸`）：同 seed 下产物最大深度 ≤ `max_depth`；GP/MCTS 同空间同预算同 depth 的对照可复现；默认装配（不传 max_depth）行为**不变**（`EngineConfig.max_depth=6` 默认值要与 GP 默认口径对齐再定，或显式 `None` = 不限）。

---

## 二、M3-02 `Graft` 跨槽类嫁接：常量落进数据位

### 2.1 机制（代码位置）

1. `Graft.apply` 的两端位点都是**全位点**：`sites(tree,'any')` × `sites(donor.tree,'any')`（`v3/actions.py:365-374`）——供体可以是**窗口槽上的 `Const`**，目标可以是**数据位**；
2. `replace` 的护栏是**单向**的（`utils/ast/v4/surgery.py:212-233`）：只检查"**参数位**只收合法 `Const`"，**不检查"数据位不得收 `Const`"**；
3. v3 的验证闸 `ScopeFacts.violations` 只查白名单/闭集/arity ⇒ **放行**；
4. 落地后求值期炸：`persist(3, 5)` → `ValueError: _persist 只接受 1D 数组, 收到 0D shape=()`。

### 2.2 实测（300 iter / branch=3 / max_depth=4）

| 臂 | `enable_graft` | 失败率 | 失败数 | 唯一评估 | 失败样本 |
|:---|:---:|:---:|:---:|:---:|:---|
| AMOUNT | True | **6.1%** | 45 | 732 | `tanh(stddev(20, 60))`、`p4(ts_sum(linearreg(40, 20), 40))` |
| AMOUNT | False | **0.7%** | 6 | 810 | （残余见 M3-03） |
| CLOSE | True | **25.2%** | 67 | 266 | `persist(3, 5)`、`persist(10, 5)` |
| CLOSE | False | 8.6% | 69 | 806 | `exp(CLOSE)`（fitness 侧，见 §四）、`reg_resid(relu(CLOSE), 0.1, 20)` |

⇒ graft 是主要通道（AMOUNT 关闭后失败率降 **8.7×**）；副作用观察：CLOSE 臂开 graft 时唯一评估数掉到 **266**（关掉是 806），即 graft 还显著压低单位预算的探索量。

### 2.3 修复方案

- **方案 A（推荐 · 护栏面一次收口）**：`surgery.replace` 增加**反向**护栏 —— "目标位是**数据（序列）槽** 且 `new` 是 `Const` ⇒ 返回 None"。等价于 v2 由 expand 期 `TypeConstraint` 承担的语义，且**同时拦掉 GP 侧同族欠债**（`reg_predict(0.0, CLOSE, 60)`、`beta(-LOW, 2, 20)`）。
  落地前需先在声明层核对：① 数据槽位判定口径（`data_args_of` / `param_sites` 的槽元数据）；② 是否存在**合法**的"标量常量进数据位"原语（若有，需按原语白名单豁免）。
- **方案 B（动作面收口，局部）**：`Graft` 的供体子树限定为非 `Const`（或在 graft 前对目标槽做槽类校验），保留"换点重试"。
- **不建议**把该检查塞进 `ScopeFacts.violations`：该闸的定位是"范围"（白名单/闭集/arity），槽值类型属类型层。

**验收**：新增回归（如 `d08 跨槽类嫁接`）：`graft` 于 `{任意树 × 任意供体}` 下不产生"数据位 = Const"的树；AMOUNT/CLOSE 臂失败率在 graft 开关间不再有 8× 落差。

---

## 三、M3-03 残余通道（待定位）

关闭 graft 后仍有"常量进数据位"型失败，样本：

- `ts_cov(softsign(ema(ts_argmin(AMOUNT, 60), 20)), 0.5, 20)`
- `reg_resid(relu(CLOSE), 0.1, 20)`

两种候选根因（未定）：
1. **声明层**：该槽被声明为数据位但允许标量（与 GP 侧 `reg_predict(0.0, CLOSE, 60)` 同族，两代共有欠债）；
2. **另一条动作通道**：`change_function` / `wrap_function` / `change_param` 之一绕过槽类约束（`_coerce_kept_slots` 只校验"保留实参里的 `Const` 合法"，不校验"该实参在新函数里是否仍处于参数位"）。

**定位方法**：在 `expand` 产出处打点，按 `edge`（动作名）分桶统计失败表达式 → 归因到具体动作。

---

## 四、附件：非 MCTS 侧（AI_tez2 目标函数，另案登记）

`shared/descriptive_v3.py:509` 对**溢出/近常数面板**抛异常而非判退化：

```
exp(stddev(AMOUNT, 20))  → 求值 OK（1682 点，有限值 98.9%，唯一值 = 1）
                         → fitness: ValueError: Too many bins for data range.
                           Cannot create 20 finite-sized bins.
```

`exp` 溢出成 `inf` 后，`np.histogram(bins=20)` 因有效范围退化为 0 而抛异常 ⇒ 在 GP/MCTS 两侧都会被记成 `eval_exception`，**虚高失败率且污染失败统计**。设计稿的"退化闸（质量点闸 + 切分边界闸）"本应拦住这一形态 —— 修正方向：分位数/退化判定前先做有限值与唯一值检查，退化 ⇒ 返回低分 + `degenerate=True`，不抛异常。
（此条属 AI_tez2，登记到 `AI_tez2/memory/`，不进 ft2 修复清单。）

---

## 五、复现命令

```powershell
cd d:\01-Doc\Quant\AI_tez2
python tmp\probe_mcts_v3_depth_gate.py       # M3-01：深度分布 + 注入式闸对照
python tmp\probe_mcts_v3_eval_failures.py    # 异常源定位（求值段 vs fitness 段）
python tmp\probe_mcts_v3_graft_failures.py   # M3-02/M3-03：graft 开关 × 失败率
```

**结论摘要（一句话）**：MCTS v3 的 **`max_depth` 确实不生效**（且换代后没有替代闸，实测 86.5% 节点越界、冠军本身越界）；`Graft` 另有一条把常量嫁接进数据位的通道，使失败率上升 8.7×。
