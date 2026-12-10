# utils/gp — 遗传编程（GP）引擎

> ## ⚠️ 版本状态（2026-10-08 v9 重写；原块写于 2026-08-17，只认 v51 为唯一演进版，已过时）
> - **主力（2026-10-08 v9 转正）**：`v53`（组件化 GP，**ast v4 原生**）—— 见本目录
>   `v53/__init__.py` 头注释（模块分工 + 依赖纪律）。架构与 v52b 同构（薄编排器 +
>   12 槽位 DI + 协议闸 + 可选组件），表示层换 v4 frozen IR（路径寻址纯函数手术、
>   零深拷贝、不可变子树可共享）；**断代**：不与 v52b/v3 同 seed 逐位复现，验收 =
>   自身同 seed 可复现 + 语义正确。范围校验改用 `ScopeFacts`（不再用
>   `ConstraintManager`，后者绑 Python ast、喂 IR 会静默判非法）。
> - **维护（2026-10-08 v9 转入）**：`v52b`（组件化 GP，**ast v3 原生**）—— 保留作
>   **对照基线与回退路径**：既有调用继续可用、缺陷可修，**不再接收新功能/新消费端**；
>   新代码请用 `utils.gp.v53`。见 `v52b/__init__.py` 头注释（**v52b/v53 均无独立
>   `AI.md`**，以各自头注释 + `../AGENTS.md`「引擎版本状态」为准）。其绑 v3 维护版
>   ⇒ 与 v53 存在口径差异（裸默认池 / `canonical_key` 键形 / rng 断代）。
>   **2026-10-08 包袱清理（行为零变化）**：删 legacy 三字段（`ts_weights`/`math_weights`/
>   `func_allowlist`，零外部消费者）+ `legacy_to_scope_spec` + 坏的 `pool_of` +
>   `_sig` 死兜底；默认池改由 `default_scope_spec()` 等价声明，`flat_pool` 逐位不变
>   （验收：快照对拍 + 真实链路复跑逐位一致）。
> - **〔已退役 · 2026-10-29〕`v52`**：零生产引用、无 regression_test，代码已删。
> - **〔已删除 · 2026-10-21〕`v51` / `v5` / `v6`（AURORA）**：随 `utils/ast/v2` 一并删除
>   （提交 `0180260`，目录已空）。**AURORA 算法本身未消失**——已于 2026-10-11 组件化并入
>   `v53`（`v53/aurora.py`：`FactorEncoder` / `BehaviorRegistry` / `AuroraArchive` /
>   `AuroraPopulationManager`），经 `population` 注入槽位使用；`gp/v6` 本体作为历史实现已删除。
> - 冻结理由与演进方式见 `utils/search/规范架构.md` 与 `utils/本地搜索框架.md`。
> - **下文的 §1~§11 描述的是 `v5` 的用法**（原文档主体），v52b/v53 的 API 以各自
>   `__init__.py` 头注释为准；两代的关键差异见 `v53/__init__.py` 的「与 v52b 的关系」。

> ## v53 组件模式（2026-10-11 拍板：**统一维护一个 GP 引擎**，特色算法靠组件组合）
>
> **新算法机制一律写成 v53 的 Protocol 组件，不开新 GP 版本号**（表示层没换）。
> v53 = 薄编排器 + 12 注入槽位（评估管道 2 / 策略 5 / 可选组件 4 / 状态管理 2），
> 不同特色算法 = 不同组件组合，组合是乘积关系：
>
> | 算法 | 组件组合 |
> |---|---|
> | 经典代际 GP（默认装配） | TournamentSelection + PopulationManager + 可选 Motif/岛屿/停滞 |
> | **AURORA**（QD 稳态，原 gp v6 算法） | `aurora.AuroraPopulationManager`（DNS archive + 行为编码器 + 周期灭绝 + 方向感知选择内嵌），其余槽位默认 |
> | ε-Lexicase 变体 | 换 `selection=LexicaseSelection(...)` |
> | 岛屿模型 | `EvolutionConfig(num_islands>1)`（AURORA 稳态 PM **不支持多岛**——archive 是全局单态） |
> | 叠加示例 | AURORA × `weight_provider` 自适应聚焦 × 停滞检测动态算子概率 |
>
> AURORA 用法（深层导入——策略件**不进顶层 `__all__`**）：
>
> ```python
> from utils.gp.v53.aurora import AuroraConfig, AuroraPopulationManager, BehaviorRegistry
> registry = BehaviorRegistry()
> evaluator = registry.wrap(make_evaluator_ir(data))   # 评估即登记 8 维行为统计
> pm = AuroraPopulationManager(tree_config=tc, rng=np.random.default_rng(seed),
>                              evaluator=evaluator, fitness=fitness, quick_filter=None,
>                              behavior=registry, aurora_config=AuroraConfig(...))
> engine = GPEngineV53(evaluator=evaluator, fitness=fitness,
>                      tree_config=tc, population_manager=pm, ...)
> ```
>
> **组件沉淀规则**：策略件放 `v53/` 平铺单文件（不建子目录）；不进 `__all__`
> 契约面，但必须在 `v53/__init__.py` 头注释模块分工表登记；回归测试并入
> `v53/regression_test.py`（AURORA 批次后共 46 项）。设计细节（三个摩擦点
> 处置：行为面板闭包登记 / 方向选择内嵌 / stats·phi 挂 ArchiveEntry）见
> `v53/aurora.py` 模块头注释。


> 本目录是**遗传编程引擎的共享基础设施**，供 `factor` / `signals` 模块复用。
>
> ## ⚠ 现行实现不是 v5
> - **主力：`v53`**（组件化 GP，**AST v4 原生**）；**维护：`v52b`**（AST v3，对照基线）。
> - **`v5` 已于 2026-10-21 随 `utils/ast/v2` 删除** —— 本文 §1~§9 描述的是 **v5 的历史用法**，
>   其中 `utils.gp.v5` / `factor.v5` 路径**全部不存在**，照抄必 `ModuleNotFoundError`。
> - 现行 v53 用法：`v53/__init__.py` 头注释（模块分工 + 依赖纪律）+ skill `ft2-factor` §三。
> - 版本状态以 `../AGENTS.md`「引擎版本状态」为准。

## 0. 现行入口（v53 最小接线，2026-10 起）

```python
from factor.v61 import make_evaluator, IndustryFitness
from utils.gp.v53 import GPEngineV53, EvolutionConfig, TreeGenConfig

evaluator = make_evaluator(data_dict)          # 收 v4 IR Node → 面板(T,N)
fitness = IndustryFitness(future_returns=ret_df, returns=ret_df, top_n=3)

gp = GPEngineV53(
    evaluator=evaluator,                        # 契约3：evaluator(tree) → 面板
    fitness=fitness,                            #         fitness.compute(面板) → float
    tree_config=TreeGenConfig(weights={'trend': 30, 'volatility': 20}),
    evo_config=EvolutionConfig(population_size=500, generations=30),
    random_seed=42,
)
gp.summary(); gp.run(verbose=True); best = gp.best()
```

> 完整参数（12 注入槽位、`weight_provider`、`ScopeFacts`、`top(k=)`）见 `v53/__init__.py` 头注释与 skill `ft2-factor`。
> 下面 §1~§9 **仅作 v5 沿革**保留，不是可用 API。

---

## 1. 定位与能力

`GPEngine` 是一个 **因子组合优化 GP 引擎**：

- **Python AST 原生**：搜索空间 = 智能体能写出的任何合法表达式（变量 + 时序函数 + 数学函数 + 比较/逻辑/三元运算）。
- **种子驱动**：种群主要来自智能体（或人类）发现的因子表达式种子，在此基础上组合/变异。
- **组合优先**：重点搜索最优组合方式（and / or / if-else / 加权 / 条件门控），而非从零随机搜索。

> 注意：v5 引擎**只做搜索与评估调度**，不绑定任何具体的因子语义。
> 它接收一个 `evaluator`（把 AST 树 → 因子值面板）和一个 `fitness_calculator`（把因子值面板 → 标量适应度）。
> 因子语义由调用方（v5 时代是 `factor.v5.gp_engine`；**现行是 `factor.v61.make_evaluator` + v53**）通过 `evaluator` 注入。

### v5 的核心特征：权重聚焦探索

v5 最关键的升级，是**搜索空间可被参数「聚焦」**，而非全程等概率随机：

- 通过 `TreeGenConfig` 的 `var_weights` / `ts_weights` / `math_weights` 给变量和函数分配选择权重，把搜索流量导向你认定的有效方向（详见 §5）。
- 配合 `var_allowlist` / `func_allowlist` 可**硬白名单锁定**搜索范围。

**这种「权重聚焦」是 v5 的招牌能力**：它让 GP 从「盲搜」变成「在你指定的方向上精搜」，
大幅减少无效表达式、提高找到有效因子的效率。使用 v5 时应**有意识地设计权重与白名单**，而非放任默认等概率。

---

## 2. 模块结构

```
utils/gp/
├── __init__.py            # 仅含一句 docstring，无导出
├── AI.md                  # 本文（版本路由 + v5 沿革）
├── v53/                   # 主力：组件化 GP（AST v4 原生）
│   ├── __init__.py        # ★ 头注释即手册：模块分工 + 12 注入槽位 + 依赖纪律
│   ├── engine.py          # GPEngineV53 编排器
│   ├── config.py          # EvolutionConfig / TreeGenConfig / Individual
│   ├── tree_gen.py        # 随机树 + 变异算子
│   ├── ops.py             # IR 手术/判据（v4 原生）
│   ├── population.py      # 种群管理
│   └── aurora.py          # AURORA 组件（扩展）
├── v52b/                  # 维护：组件化 GP（AST v3，对照基线）
└── 〔已删除〕v5/ v51/ v6/  # 2026-10-21 随 ast v2 删除
```

统一导入（现行）：

```python
from utils.gp.v53 import GPEngineV53, EvolutionConfig, Individual, TreeGenConfig
# v52b 未导出顶层 TreeGenConfig：from utils.gp.v52b.config import TreeGenConfig
```

---

## 3. 快速上手（v5 沿革）

> ⚠ 本节示例基于已删除的 v5：`factor.v5.gp_engine` / `utils.gp.v5` 均不存在。现行 v53 接线看 §0 与 `v53/__init__.py` 头注释。

### 3.1 经 factor 包装层（推荐，已自动注入 evaluator）

`factor.v5.gp_engine.GPEngine` 是 `utils.gp.v5.GPEngine` 的子类，自动注入因子端 evaluator
（`_ExpressionFromAST(tree).evaluate(data)`）。**用因子搜索时一律走这个，不用自己传 evaluator。**

```python
import numpy as np
# [v5 已删除] from factor.v5.gp_engine import GPEngine, TreeGenConfig
# [v5 已删除] from factor.v5 import FacEngine                       # 用于适应度计算

# data: {列名(str): ndarray(T, N)}，裸 OHLCV + REL_* 终端变量面板
data = {...}

# 适应度：用 FacEngine 算 SR
class SRFitness:
    def __init__(self, returns, top_n=2, rebalance='D', start_date=None):
        self.kw = dict(returns=returns, top_n=top_n, rebalance=rebalance,
                       mode='vector', start_date=start_date)
    def compute(self, fv):
        fv = np.nan_to_num(fv, 0.0)
        r = FacEngine.backtest(fv, **self.kw)
        return getattr(r, 'sharpe', -999.0)

engine = GPEngine(
    data=data,
    fitness_calculator=SRFitness(returns, top_n=2),
    seed_expressions=[
        "cs_rank(ts_roc(CLOSE, 20))",           # 种子：智能体发现的好因子
        "gauss(ts_roc(AMOUNT, 40))",
    ],
    random_seed=42,                             # 可复现
).run(verbose=True)

best = engine.best()
print(best.expression_str, best.fitness)
```

### 3.2 直接用核心（必须传 evaluator）

直接用 `utils.gp.v5.GPEngine` 时**必须传 `evaluator`**，否则所有个体 fitness 会被判为 `-999`：

```python
# [v5 已删除] from utils.gp.v5 import GPEngine, TreeGenConfig

def my_evaluator(data: dict, tree) -> np.ndarray:
    """把 AST 树 → 因子值面板 ndarray(T, N)。返回非有限值会被判 -999。"""
    return _ExpressionFromAST(tree).evaluate(data)   # 用你自己的 AST 求值器

engine = GPEngine(
    data=data,
    fitness_calculator=my_fitness,
    evaluator=my_evaluator,        # ← 必须
    random_seed=42,
)
```

---

## 4. GPEngine 构造参数（v5 沿革）

> ⚠ 下列参数属 v5 `GPEngine`；v53 用 `GPEngineV53(evaluator=, fitness=, tree_config=, evo_config=, ...)`，12 槽位见 `v53/__init__.py`。

| 参数 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `data` | `Dict[str, np.ndarray]` | — | 终端变量面板，值形状需为 2D `(T, N)`（引擎据此推断数据形状） |
| `fitness_calculator` | 对象 | `None` | 必须有 `.compute(factor_values) -> float` 方法 |
| `evaluator` | `Callable` | `None` | `(data, tree) -> ndarray`；直用核心时**必传** |
| `config` | `Dict` | `None` | 覆盖 `DEFAULT_GP_CONFIG` 的引擎级参数（见 §6） |
| `seed_expressions` | `List[str]` | `None` | 种子表达式字符串列表，按比例注入初始种群 |
| `random_seed` | `int` | `None` | 传入后种群可复现（内置独立 `random.Random`） |
| `tree_gen_config` | `TreeGenConfig` | `None` | 树生成偏置（见 §5） |
| `cache_db` | `str` | `''` | 缓存 DB 路径；优先级：`cache_db` 参数 > `config['cache_db']` > `./output/.gp_cache.db` |
| `future_returns` / `returns` | — | `None` | 透传字段，引擎本身不消费，供 `fitness_calculator` 使用 |

---

## 5. TreeGenConfig — 权重聚焦的核心配置（v5 沿革）

> ⚠ v5 的 `ts_weights`/`math_weights`/`func_allowlist` 已不搬；v53 用统一的 `weights={...}` 入口（集合/概率/自定义组/单函数份额）。

`TreeGenConfig` 是 v5「权重聚焦探索」的**唯一控制入口**。它决定随机生树时
**变量 / 函数 / 运算**各自被选择的概率，从而把搜索流量导向你指定的方向。
默认值 `None` = 等概率（但会浪费大量搜索在无效组合上）。

```python
cfg = TreeGenConfig(
    var_weights={'AMOUNT': 3, 'VOLUME': 2},   # 变量权重聚焦：AMOUNT 出现概率是 VOLUME 的 1.5 倍
    var_allowlist={'CLOSE', 'AMOUNT'},         # 硬白名单：只允许这两个变量出现
    func_allowlist={'ts_rank', 'cos'},         # 硬白名单：只允许这两个函数
    ts_weights={'ts_rank': 2, 'ts_cov': 1},    # 函数级聚焦（未列即禁用）
    mode='continuous',                          # None / 'continuous' / 'predicate' / 'hybrid'
    adaptive=True,                              # 开启 EMA 方向权重闭环（默认 False）
    adaptive_lr=0.3, adaptive_every=3,
    rng=random.Random(42),                      # 可复现
)
```

### 5.1 权重参数速查（权重聚焦的关键旋钮）

| 字段 | 类型 | 聚焦对象 | 行为要点 |
|------|------|----------|----------|
| `var_weights` | `Dict[str, float]` | 变量 | **部分传入 = 未列出的变量被填 0 即禁用**；权重越高该变量被选中概率越大 |
| `ts_weights` | `Dict[str, float]` | 全部可搜索函数（v5/v6 口径） | 控制 `ts_*` / `cs_*` / `linearreg` / `natr` / `amt_ratio` 等；**未列即禁**（键来自 `FUNC_REGISTRY` 动态填充，不再有独立 `feature_weights`）。<br>**[迁移] 2026-09-14 v51**：两池合一 —— `ts_weights` 承载全部可搜索函数、`math_weights` 恒空；新代码请用 `func_weights` / `weights`（见 `规范架构.md` 契约7 §8.3） |
| `math_weights` | `Dict[str, float]` | 数学函数（v5/v6 口径） | 控制 `sin/cos/exp/...` 等，键来自 `FUNC_REGISTRY` 的 `math` 分类（见下注） |
| `group_weights` | `Dict[str, float]` | 运算大类 | 控制 ts/math/comparison/logic/binary_op/unary_op/ternary **七大类**的相对概率（一般不改） |

> **权重聚焦的本质**：权重不是「附加偏好」，而是**选择概率分布**。引擎用
> `random.choices(keys, weights=...)` 按权重抽样，所以 `var_weights={'AMOUNT':3}`
> 等价于「整个种群只会出现 AMOUNT」。想「偏置但不禁止」，必须把全部 6 个变量都写上、按相对比例赋权。

### 5.2 白名单与模式

| 字段 | 作用 |
|------|------|
| `var_allowlist` / `func_allowlist` | **硬白名单**，优先级高于权重；与权重联合使用时取交集 |
| `mode='continuous'` | 生成连续数值表达式，禁用比较/逻辑/三元（适合纯因子值搜索） |
| `mode='predicate'` | 只生成布尔谓词（适合择时信号的条件分支） |
| `mode=None` / `'hybrid'` | 全开，混合数值与布尔 |

### 5.3 自适应权重闭环（adaptive）

开启 `adaptive=True` 后，引擎每 `adaptive_every` 代统计各「方向签名」（`m:数学|t:时序|v:变量`）
的历史最佳 fitness，用 EMA 把表现好的变量/函数权重调高、差的压低（`lr=adaptive_lr`，默认 0.3），
并 `max(weight, 0.05)` 归一化。这是**权重聚焦的自动版**——你给初值，引擎帮你迭代收敛。
需累计 ≥10 条方向记录才首次更新（**默认关**，需显式开启）。

### 5.4 内置原语（权重键的来源）

权重字段的合法键**不再是手写常量表**，而是运行时从 `utils.ast.functions.FUNC_REGISTRY` 动态读取（见 `config.get_full_default_weights()`）：
- 变量 `var_weights` 的键：`GP_VARIABLES = ['CLOSE','OPEN','HIGH','LOW','VOLUME','AMOUNT']`（仅 fallback 池；自定义变量经 `ast.register_variable()` 注册后由 `var_weights` 指定偏置，不在此列）
- `ts_weights` 的键：**所有非数学函数**（如 `ts_rank/ts_roc/ts_cov/linearreg/natr/amt_ratio/...`）
- `math_weights` 的键：`math` 分类（如 `sin/cos/exp/log/sqrt/abs/tanh/gauss/p4/neg`）

> **[分类口径更新] 2026-09-14**：注册分类已从"技术来源"（`ts_function` / `ta_function` /
> `math_function` / `cs_function` / `feature_function` / `stat_function`）换代成
> **8 个搜索场景分类 + `diagnostic` 隔离标记**：`trend` / `momentum` / `volatility` /
> `location` / `relation` / `stats` / `math` / `cross_section`。
> 权威定义（含中文标题/说明）见 `utils/ast/v3/registry.py::VALID_FUNC_CATEGORIES`（v2 已删除）
> 与 `CATEGORY_TITLES` / `CATEGORY_NOTES`；手册见 `docs/原语手册.md`。
> 旧名传参会**直接报错**（不静默），迁移对照见 registry.py 顶部注释。

> **坑**：权重键拼错（如 `'Ts_Rank'`）会被忽略、该键退化为禁用（变量黑名单语义见 §5.1 表）。

---

## 6. 引擎级参数（config）（v5 沿革）

`DEFAULT_GP_CONFIG` 默认值如下，可通过构造 `config=` 字典覆盖（**当前默认已为强探索配置**，kb03 等实战脚本即直接复用此默认）：

| 参数 | 默认 | 说明 |
|------|------|------|
| `population_size` | 500 | 种群规模（kb03 用 500 提升探索广度） |
| `generations` | 40 | 进化代数（kb03 用 40 确保收敛） |
| `max_depth` | 5 | 树最大深度（浅树防过拟合、保可解释；变异子树深度上限取 `min(max_depth, 4)`） |
| `tournament_size` | 6 | 锦标赛选择规模 |
| `crossover_prob` | 0.6 | 交叉概率（与 `mutation_prob` 共用一个 r 区间） |
| `mutation_prob` | 0.25 | 变异概率 |
| `elite_ratio` | 0.05 | 精英保留比例（至少 1 个） |
| `seed_ratio` | 0.15 | 初始种群中种子表达式占比 |
| `random_inject_ratio` | 0.15 | 每代随机注入个体占比（探索多样性） |
| `parsimony_penalty` | 0.001 | 简洁度惩罚（v53 编码后**符号感知**）：正分 `fitness *= (1 - penalty*node_count)`；负分 `fitness *= (1 + penalty*node_count)`（见 §7.1） |
| `lexicase` | True | **ε-Lexicase 选择默认开**（见 §7） |
| `epsilon` | 0.05 | ε-Lexicase 容差：fitness 差距 ≤5% 的个体同为代表，保留方向多样性 |
| `age_enabled` | True | **年龄机制默认开**：fitness 随个体年龄衰减，防种群老龄化（见 §7） |
| `age_penalty_lr` | 0.05 | 年龄惩罚系数：`fitness *= 1/(1 + lr*age)` |
| `motif_enabled` | True | **Motif 种子库默认开**（见 §7） |
| `motif_update_every` | 3 | 每 N 代从 Top 30% 个体提取高频子树更新 Motif 库 |
| `motif_min_fitness` | 0.0 | 仅提取 fitness ≥ 此阈值的个体子树 |
| `motif_max_depth_ratio` | 0.5 | Motif 子树最大深度（= `max_depth * ratio`） |
| `motif_inject_count` | 5 | 每次初始化/注入最多掺入的 Motif 种子数 |
| `num_islands` | 1 | 岛屿数量（>1 启用岛屿模型，见 §7） |
| `migrate_every` | 5 | 岛屿模式：每 N 代迁移一次 |
| `migrate_count` | 2 | 岛屿模式：每岛每次迁出/替换个体数 |
| `elite_max_per_sig` | 1 | 方向配额精英：每「方向签名」最多保留 N 个代表（`None`=不限制）；岛屿/lexicase 模式下生效 |
| `mutate_*_weight` | 见下 | 4 种变异算子权重 |

变异算子权重默认：`subtree=0.30, param=0.40, logic=0.15, insert_cond=0.15`。
> `param` 算子统一负责常数与窗口的重新采样：spec 从 `param_pool`/`param_ranges` 感知式选取（排除 bool 节点）。

---

## 7. 内置算法与默认开关（§7.1 为 v53 现行口径，其余为 v5 沿革）

| 算法 | 默认 | 行为 / 开启方式 |
|------|------|------|
| **AW-MEP 停滞检测** | **开** | 连续 3 代无提升 → 变异率 ×1.3（上限 0.5）、交叉率 ×0.85（下限 0.2）；连续 5 代 → 随机注入数翻倍（上限 30%） |
| **ε-greedy 探索** | **开（explore_ratio=0.15）** | 约 15% 个体无视用户权重、用全默认空间生成（`_random_tree_explore`，仍遵守 `var_allowlist`/`func_allowlist`），保持探索广度。由 `config={'explore_ratio': 0.15}` 控制 |
| **ε-Lexicase 选择** | **开（epsilon=0.05）** | 按「方向签名」分组，每组取 fitness 最高代表 + 均匀随机选，使小众方向也能被选中。fitness 差距 ≤`epsilon`(5%) 的个体同为代表。由 `config={'lexicase': True, 'epsilon': 0.05}` 控制；**岛屿模式会强制开启** |
| **年龄机制（age）** | **开（age_enabled=True）** | 个体 fitness 随存活代数衰减 `fitness *= 1/(1 + lr*age)`，淘汰长期占席的老个体，维持多样性。由 `config={'age_enabled': True, 'age_penalty_lr': 0.05}` 控制 |
| **Motif 种子库** | **开（motif_enabled=True）** | 每 `motif_update_every` 代从当前种群 Top 30% 提取高频子树，作为高质量种子掺入初始化与每代注入，加速收敛。由 `config={'motif_enabled': ..., 'motif_inject_count': 5}` 控制 |
| **岛屿模型（islands）** | **关（num_islands=1）** | 分 N 个独立子种群隔离演化 + 环形拓扑多样性迁移（迁出接收岛缺失方向、替换冗余个体）。开：`config={'num_islands': 4, 'migrate_every': 5, 'migrate_count': 2}`，会自动开启 Lexicase |
| **EMA 方向权重** | **关** | 闭环自适应权重。开：`TreeGenConfig(adaptive=True)`。需累计 ≥10 条方向记录才更新 |
| **AST 简化 `_simplify_ast`** | **开** | 每次生成/变异/交叉后调用，消除 `neg(neg(x))`、`cos(neg(x))→cos(x)`、`x*1→x`、`x+0→x`、`x-x→0` 等恒等/冗余 |
| **预筛 `_quick_filter`** | **开** | 拒绝无效表达式：窗口=1 的时序函数、`ts_func(负数, ...)`、无变量、仅常量+≤2 变量 |
| **FitnessCache（SQLite）** | **开** | 默认缓存到 `output/.gp_cache.db`，按数据形状+惩罚生成指纹，跨运行复用（懒加载） |

> **默认开关**：v5 当前默认 **Lexicase / 年龄机制 / Motif 库 均为开启**，EMA 自适应权重仍为关闭（需 `adaptive=True` 显式开启）。放任全部默认即可获得较稳健的多样性保护，但仍建议按任务主动设计 `TreeGenConfig` 权重。

### 7.1 【契约】v53 的「分数符号」假设（2026-11-16 修订）

> **背景**：`fitness` 不必恒为正。多头绝对 SR 有 17% 个体为负（零费率 + rf=0.02），
> **接上交易费用后升到 50%**（详见 `factor/AI.md` 口径表）。故 v53 中所有「乘性缩减 /
> 阈值比较」的算子都必须**显式处理符号**，否则负分域行为反转。

**已修（2026-11-16，回归 52 项锁定）**：

| 位置 | 原实现的问题 | 现实现 |
|---|---|---|
| `evaluator.py:236` parsimony | `score*(1-penalty)` 在负分时**奖励复杂度**（n 越大分越高） | 分支：正分走原式（**逐位不变**），负分走 `score*(1+penalty)` |
| `aurora.py:474` 归档门槛 | `worst*1.05` 在 worst<0 时**更负** ⇒ 放行更差候选 | 分支：正分 `w*1.05` 不变；负分 `w + 0.05*|w|` |

**正分域逐位不变的验证方式**：分支版**返回与原实现完全相同的表达式**（同浮点运算顺序），
实测 2000 组随机正分 **0 次**不等。**不要**改写成 `score - abs(score)*penalty`
—— 数学等价但浮点顺序不同，会产生 ~4.4e-16 差异并破坏"历史结论可比"。

**零分是合法分数**（2026-11-16 同批修）：`Individual.fitness = 0.0` 曾被
`x.fitness or -999.0` 当失败（`0.0` 是假值）。现已全部改为
`x.fitness if x.fitness is not None else -999.0`（v53 共 9 处生产 + 3 处回归）。
**只有 `None` 表示未评估**。

> ⚠️ `utils/gp/v52b/` 仍有 12 处 `or -999.0` 未修 —— 维护版不接收非缺陷修复，
> 且无生产消费。**回退到 v52b 时该缺陷会复现**，属已知口径差异。

**未修（挂账）**：`utils/mcts/v3/selection.py` 的 `BayesianUCB`
（`score = Q*prior*discounts + explore`）在默认耦合 `prior=sigmoid(2Q)` 下，
`Q*σ(2Q)` 在 **Q≈−0.639 取最小值** ⇒ `Q<−0.64` 区间选择方向反转。
**正确修法是「Q 保持加法价值项，prior 只缩放探索项」，不得用 `tanh` 映射绕过**
（tanh 只改幅度不改反转，已实测否定，见 `mcts/v3/__init__.py` 挂账清单）。


**v5 的设计主线是「权重聚焦 + 多样性保障」**：`TreeGenConfig` 的权重/白名单把先验有效方向「点亮」，
上述多样性机制（ε-greedy / AW-MEP / 年龄机制 / Motif 库 / ε-Lexicase）协同防止过早收敛与过拟合，
`adaptive=True` 进一步把「点亮」变成自动迭代收敛。**用 v5 时务必主动设计这些参数**，
放任默认等概率会退化成低效率的盲搜。

---

## 8. 运行与结果读取（v5 沿革；v53 用 `run(verbose, callback)` / `best()` / `top(k=)` / `summary()`）

```python
engine.run(verbose=True)            # verbose: 每 5 代打印日志
# 可选回调：每代结束 callback(gen, best_individual, stats)
engine.run(callback=lambda gen, best, stats: print(gen, best.fitness))
```

结果 API：

| 方法 / 属性 | 返回 | 说明 |
|-------------|------|------|
| `engine.best()` | `Individual` | 全局最优个体 |
| `engine.top(n=10)` | `List[Individual]` | 当前种群 fitness 前 n（岛屿模式自动合并所有岛） |
| `engine.report()` | `str` | 文本版搜索报告（每 5 代 best_fitness / depth / valid） |
| `engine.direction_report()` | `str` | 方向探索报告（按语义签名聚合各方向最佳 fitness，★=≥0.8） |
| `engine.summary(title='')` | `str` | 启动配置摘要（变量/原语/参数/高级特性开关一览），建议 `run()` 前打印 |
| `engine.get_motif_seeds(n=10)` | `List[str]` | 当前 Motif 库 Top-N 种子表达式（跨轮次复用高质量子树） |
| `engine.history` | `List[Dict]` | 每代统计：`generation/best_fitness/best_depth/best_expression/avg_fitness/valid_count` |

`Individual` 字段：`tree`(ast.Expression) / `fitness` / `expression_str` / `depth` / `node_count` / `generation` / `is_seed` / `age`（存活代数，年龄惩罚用） / `signature`（方向签名缓存）。

---

## 9. 缓存机制（v5 沿革）

> ⚠ v5 有 SQLite 适应度缓存；v53 无 fitness 缓存（同表达式会重复评估）。

`FitnessCache` 为内存 + SQLite 双级（**懒加载**）：

- 构造时按 `数据形状 + parsimony_penalty` 生成 12 位 `fitness_hash`，隔离不同实验。
- `get()` 先查内存，未命中再按 `expr_hash` 从 SQLite **单条懒加载**（避免一次性把 10 万+ 历史缓存载入内存）；`save()` 结尾批量写回。
- 同一表达式（经 `_canonicalize_key` 规范化，含加乘交换律排序、常数折叠）只评估一次。
- 换缓存路径即可隔离不同项目：`cache_db='my_run/.gp_cache.db'`（构造参数，优先级高于 `config['cache_db']`）或 `config={'cache_db': ...}`。

---

## 10. 与 factor / signals 的关系（现行口径）

- v53 是**纯算法核心**（薄编排器 + 12 注入槽位），不依赖因子语义。
- 因子端：`factor/v61.make_evaluator(data)` 闭包 data → `evaluator(v4 IR Node)` → 面板；再把 `evaluator` + `fitness` 注入 `GPEngineV53`。
- 信号端同理：复用同一核心，注入自己的 `evaluator` / `fitness`。
- **新探索统一用 `factor.v61` + `utils.gp.v53`**；`v52b` 只作对照基线。
- 〔v5 沿革〕旧路径 `factor.v5.gp_engine` / `utils.gp.v5` 已删除，勿再引用。

> 上面 §1~§9 的 v5 细节仅作历史对照；现行用法以 §0、`v53/__init__.py` 头注释、skill `ft2-factor` 为准。

---

## 11. 常见坑（现行 v53 口径）

1. **v53 忘传 `evaluator` / `fitness`** → 构造报错或全员 −999。正确姿势见 §0；`evaluator(tree)` 是唯一签名，data 由 `make_evaluator` 闭包。
2. **`var_weights` 是黑名单式** → 只写想要的变量，其余自动禁用；想要"附加偏置"得把全部 6 个变量都写上。
3. **适应度函数必须返回有限标量** → 返回 NaN / 常数面板 / `< -998` 会被判 -999 并计入缓存（浪费搜索）。
4. **变异子树深度上限 = min(max_depth, 4)** → 深树主要靠交叉和初始随机树，变异是小步调整。
5. **`adaptive` 已硬删除**（2026-09-14）→ 方向闭环用 `EvolutionConfig(weight_provider=...)`（v53 独有）；`lexicase` / `age_enabled` 在 v53 默认**关闭**（与 v5 教程相反）。
6. **v53 无 fitness 缓存** → 同表达式会重复评估，改 fitness 逻辑即时生效；v5 的 `cache_db` 机制已随 v5 删除。

> 〔v5 沿革坑〕直用 `utils.gp.v5.GPEngine` 忘传 evaluator、`cache_db` 读到旧适应度、`adaptive=True` —— 均属 v5，已不适用。
