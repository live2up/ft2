# CodeBuddy 任务提示词 — 方案 B：ActionConfig 删除平铺字段（收尾 + 修复半改状态）

> **[归档] 2026-10-29**：已归档至 `ft2/docs/archive/`（原位于 `ft2/` 根目录），归档目的 = 根目录清理。
> 归档理由：任务书已执行完毕（删 `_fields_to_weights` 与两个平铺字段，提交 `74ada96`），
> 执行结果见该提交信息与 `utils/mcts/v3/regression_test.py` H 组。
> 检索提示：无代码按名引用。

> **交给 CodeBuddy 的完整任务书。** 自包含。
> 项目根：`D:\01-Doc\Quant\ft2`（Windows，pwsh）。Python：`D:\Programs\mamba\envs\py314\python.exe`。
> 背景文档：`astv4简化思路.md`、`utils/search/规范架构.md` §8.3。

---

## ⚠️ 0. 先看：当前仓库处于「半改坏的中间态」，你要先修好它

上一轮有人（不是 CodeBuddy）已做了**方案 B 的第一步**，但**没做完**，现在 `utils/mcts/v3/config.py` **是坏的**：

- ✅ 已删：`ActionConfig` 的 `category_weights` / `func_weights` **两个 dataclass 字段定义**
  （原 `utils/mcts/v3/config.py:125-126`），并留了 `[删除] 2026-10-29` 注释。
- ❌ 未删：`_fields_to_weights` 静态方法（约 119 行）仍在；`__post_init__` 里仍引用
  `self.category_weights` / `self.func_weights` / `self._fields_to_weights(...)`。

**当前后果（已实测）**：任何 `ActionConfig(...)` 构造都会抛
`AttributeError: 'ActionConfig' object has no attribute 'category_weights'`
——**整个 MCTS 无法启动**。

**你的任务 = 完成方案 B 的剩余改动，让仓库恢复全绿。** 这不是新增需求，是收尾。

---

## 1. 目标（方案 B）

**MCTS 的 `ActionConfig` 只保留组语法 `weights=` 一个声明入口**，删除 `category_weights` / `func_weights`
两个平铺字段及其配套翻译/校验代码。

**为什么可以做（已核实的依据）**：

- `category_weights` / `func_weights` **是 MCTS `ActionConfig` 独有字段**；GP `TreeGenConfig` 没有
  （GP 只有内部属性 `_category_weights`，不同概念，**不要动 GP**）。
- 全库（含 `skills/`、用户级技能副本）**零真实使用**：只有 `mcts/v3/config.py` 自身、
  `mcts/v3/regression_test.py`、`规范架构.md` 文档。`utils/search/experiment.py` 只用
  `weights` / `var_allowlist`，不碰这两个字段。
- MCTS **只消费集合档**（`ResolvedScope.flatten_functions()`），**不消费权重** ⇒ 这两个字段
  对 MCTS 本来就是"给了也用不上"，删除无功能损失。

**迁移对照（写进 `[删除]` 注释）**：

| 旧写法 | 新写法（组语法） |
|---|---|
| `category_weights={'trend':10}, func_weights={'trend':{'ema':3,'dema':1}}` | `weights={'trend': ({'ema':3,'dema':1}, 10)}` |
| `func_weights={'ema':3,'dema':1}` | `weights={'ema':3,'dema':1}` |
| `func_weights={'ema','dema'}` | `weights={'ema':1,'dema':1}` |
| `category_weights={'trend'}` | `weights={'trend':1}` |

> 注意：组语法里 `{'trend': ({'ema':3}, 10)}` 的"10"是该组权重（旧 `category_weights` 的语义），
> 成员容器是类内原语——**语义一一对应**。

---

## 2. 改动清单（4 处）

### 2.1 `utils/mcts/v3/config.py` — 删 `_fields_to_weights` 方法（约 119 行）

**位置**：`class ActionConfig` 内，`from_scope` classmethod 之后、
`def __post_init__` 之前。当前约在 **175–292 行**：
- 起始：`    @staticmethod`（第 175 行）
- 结束：`        return weights`（第 292 行）+ 其后一个空行
- 之后紧接：`    def __post_init__(self):`（第 294 行）

**删除前先 `Read` 确认行号未漂移**；判据 = 从 `    @staticmethod` 到 `        return weights`
之间的整块（含方法 docstring）。

**删除后在该位置留 `[删除]` 注释**：

```python
    # [删除] 2026-10-29 方案 B：`_fields_to_weights`（原 119 行）随
    #   `category_weights` / `func_weights` 两个平铺字段一并删除。
    #   理由：这两个字段是 `weights` 组语法的第二种写法（一语义两入口），
    #   且 MCTS 只消费集合档、不消费权重 ⇒ 对 MCTS 无功能价值。
    #   迁移：category_weights={'trend':10} + func_weights={'trend':{'ema':3}}
    #        ⇔ weights={'trend': ({'ema':3}, 10)}；
    #        func_weights={'ema':3,'dema':1} ⇔ weights={'ema':3,'dema':1}。
    #   详见 astv4简化思路.md 与 utils/search/规范架构.md §8.3。
```

### 2.2 `utils/mcts/v3/config.py` — 修 `__post_init__`

**现状（约 294–330 行，坏状态）**：

```python
    def __post_init__(self):
        # ── 契约7：范围声明 → 集合（MCTS 只消费集合档）──
        #   显式之间冲突不静默：allowed_functions 与声明字段同时给 → 报错。
        has_weights = bool(self.weights)
        has_fields = bool(self.category_weights) or bool(self.func_weights)   # ← 引用已删字段（坏）
        if has_weights and has_fields:                                        # ← 整段删
            raise ValueError(
                "同时声明了 weights 与 category_weights/func_weights——同一份声明的"
                "两种写法互斥，请只用一个（推荐 weights，见契约7 §8.3）")
        has_decl = has_weights or has_fields
        if has_decl and self.allowed_functions:
            raise ValueError(
                "同时声明了 allowed_functions 与范围声明（weights / "
                "category_weights / func_weights）——两套显式声明冲突，请二选一"
                "（声明式写法会自动展平为集合）")
        if has_decl:
            from utils.search.sampling import SampleSpace
            from utils.search.scope_adapter import v4_sources
            sources = v4_sources()
            eff_vars = self.var_allowlist or set(self.allowed_variables)
            if not eff_vars:
                raise ValueError(
                    "allowed_variables 不能为空（请显式指定，或用范围声明/"
                    "var_allowlist）")
            if has_weights:
                self._space = SampleSpace.from_scope(
                    weights=self.weights, variables=eff_vars, sources=sources)
            else:
                # [调整] 2026-10-29 ...
                weights = self._fields_to_weights(                             # ← 删
                    self.category_weights, self.func_weights, sources=sources)  # ← 删
                self._space = SampleSpace.from_scope(                           # ← 删
                    weights=weights, variables=eff_vars, sources=sources)       # ← 删
```

**改为**：

```python
    def __post_init__(self):
        # ── 契约7：范围声明 → 集合（MCTS 只消费集合档）──
        #   [调整] 2026-10-29 方案 B：`category_weights` / `func_weights` 已删除，
        #   声明统一走 `weights=`（组语法，单入口）。
        has_weights = bool(self.weights)
        if has_weights and self.allowed_functions:
            raise ValueError(
                "同时声明了 allowed_functions 与范围声明（weights）——"
                "两套显式声明冲突，请二选一（声明式写法会自动展平为集合）")
        if has_weights:
            from utils.search.sampling import SampleSpace
            from utils.search.scope_adapter import v4_sources
            sources = v4_sources()
            eff_vars = self.var_allowlist or set(self.allowed_variables)
            if not eff_vars:
                raise ValueError(
                    "allowed_variables 不能为空（请显式指定，或用范围声明/"
                    "var_allowlist）")
            self._space = SampleSpace.from_scope(
                weights=self.weights, variables=eff_vars, sources=sources)
            self._facts = self._space.facts
            ...
```

> **保留 `if has_weights:` 之后原本的收尾逻辑**（`self._facts = ...` / `self._resolved = ...` /
> `self.allowed_functions = list(...)` / `effective vars` 回填）——只把 `has_decl` 改 `has_weights`、
> 删掉 `else: _fields_to_weights` 分支、删掉 `has_fields` 相关报错。

**另外**：`__post_init__` 末尾（约 355 行）有一句报错文案提到该字段：

```python
        if not self.allowed_functions:
            raise ValueError("allowed_functions 不能为空（请显式指定，或用 "
                             "category_weights/func_weights 声明）")
```

改为：

```python
        if not self.allowed_functions:
            raise ValueError("allowed_functions 不能为空（请显式指定，或用 "
                             "weights 声明）")
```

### 2.3 `utils/mcts/v3/regression_test.py` — 改 H 组测试

现有两个用例引用已删字段，**必须改**：

**`test_h01_fields_path_equivalent_to_weights_path`（约 799–827 行）**：
这个测试原本是"验证平铺字段与组语法等价"。字段删除后它失去意义。

**改为**（保留"组语法本身可用"的最小验证）：

```python
def test_h01_weights_path_only_entry():
    """方案 B（2026-10-29）：声明入口只有 weights 组语法；平铺字段已删除。

    原 `test_h01_fields_path_equivalent_to_weights_path` 随 `category_weights` /
    `func_weights` 删除而退役——不再存在两套写法，也就无需等价性对照。
    本用例改为验证组语法本身在 MCTS ActionConfig 上可用（含分层与扁平两种形态）。
    """
    cases = [
        {'trend': ({'ema': 3, 'dema': 1}, 10)},   # 分层（原 category+func 组合）
        {'ema': 3, 'dema': 1},                    # 扁平（自动归属）
        {'ema', 'dema'},                          # 集合档
    ]
    for weights in cases:
        ac = ActionConfig(weights=weights,
                          allowed_variables=['CLOSE', 'HIGH', 'LOW'])
        assert ac.allowed_functions, weights
        assert 'ema' in ac.allowed_functions, weights
```

**`test_h02_fields_path_still_rejects_undeclared_category`（约 830–843 行）**：
字段已删，这个"严格校验"不复存在（组语法里分类权重由 `(成员, 权重)` 自带，没有"未声明分类"
这种错误形态）。**删除该用例**，或替换为验证字段已不存在的守卫：

```python
def test_h02_flat_fields_removed():
    """方案 B（2026-10-29）：`category_weights` / `func_weights` 已删除，
    传任一旧字段应 TypeError（字段不存在），而不是被静默接受。"""
    import pytest
    with pytest.raises(TypeError):
        ActionConfig(allowed_variables=['CLOSE'], category_weights={'trend': 10})
    with pytest.raises(TypeError):
        ActionConfig(allowed_variables=['CLOSE'], func_weights={'ema': 3})
```

> 先 `Read` 该文件的 H 组（约 795–843 行）确认现状与 `ActionConfig` 导入方式，再改。

### 2.4 文档同步

1. **`utils/search/规范架构.md`**（约 563–605 行，§8.3）：该节整段在讲"平铺字段"写法，
   包括 `ActionConfig(category_weights=..., func_weights=..., var_allowlist=...)` 的示例、
   字段语义表、迁移对照表。**改写要点**：
   - 说明 MCTS `ActionConfig` **只接受 `weights=` 组语法**（2026-10-29 方案 B，平铺字段已删除）；
   - 保留 GP `TreeGenConfig` 的 `weights` 说明（GP 不受影响）；
   - 把原"平铺字段"示例标注为**已删除**并给出迁移对照（`⇔ weights={'trend': ({'ema':3}, 10)}`）。

2. **`astv4简化思路.md` §2.4**：原来写"≈15 行，可顺带保留严格检查"是**错的**（实际需 ~119 行
   忠实复刻）。**改为**：

   > **实际体量修正（2026-10-29）**：忠实复刻旧 `fields_to_scope_spec` 的 ①②③ 校验链约需
   > **119 行**（不是计划的 15 行）——旧实现的校验分支远比预期细（分类层 / 细分层 / 严格校验
   > / 扁平项按注册表归属折叠 / 原语名小写归一）。这一事实直接推翻了「删 113 行、加 15 行、
   > 净减 98 行」的估算：若走复刻路线，`scope.py` 减 113、MCTS 加 119 ⇒ **净增 6 行，等于白干**。
   > ⇒ 因此改走 **方案 B**：MCTS 直接删除 `category_weights`/`func_weights` 两个平铺字段，
   > 只保留 `weights=` 组语法，真正的"一语义一入口"。（用户 2026-10-29 拍板）

3. **`astv4简化思路.md` §4 汇总表**：把"`scope.py` 901 → ~803，−98 行"改为实际结果
   （`scope.py` 删 113 行；`mcts/v3/config.py` 删 ~119 行 + 2 个字段）——**双删，真正净减**。

---

## 3. 回归门禁（全部必须绿）

```
cd D:\01-Doc\Quant\ft2
python -m pytest utils/mcts/v3/regression_test.py -q -p no:cacheprovider   # 44（或按你改后的用例数）
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider    # 56
python -m pytest utils/ast/v3/regression_test.py -q -p no:cacheprovider    # 52
python -m pytest utils/gp/v53/regression_test.py -q -p no:cacheprovider    # 48
python -m pytest utils/search/test_sampling_keys.py -q -p no:cacheprovider # 23
python -m pytest utils/search/regression_test.py -q -p no:cacheprovider    # 架构守卫
python -m pytest factor/v61/regression_test.py -q -p no:cacheprovider      # 18
```

**额外必须验证**（关键，因为要证明半改状态已修好）：

```
python -c "from utils.mcts.v3 import ActionConfig; a=ActionConfig(allowed_variables=['CLOSE'], weights={'trend':10}); print('weights OK', len(a.allowed_functions))"
python -c "from utils.mcts.v3 import ActionConfig; a=ActionConfig(allowed_variables=['CLOSE'], allowed_functions={'ema'}); print('explicit OK')"
python -c "from utils.mcts.v3 import ActionConfig; ActionConfig(allowed_variables=['CLOSE'], category_weights={'trend':10})"   # 应 TypeError
python -c "from utils.search.experiment import build_experiment; print('experiment import OK')"
```

---

## 4. 明确禁止

- ❌ **不要**动 GP `TreeGenConfig`（`utils/gp/v53/config.py`）——它的 `_category_weights` 是内部属性，不同概念。
- ❌ **不要**改 `utils/search/scope.py`（`fields_to_scope_spec` 上一轮已删，保持现状）。
- ❌ **不要**恢复 `category_weights` / `func_weights` 字段（哪怕做成"兼容别名"也不行——方案 B 是全删）。
- ❌ 不要动 `custom_groups` / `grouped()` / `describe_scope` / `resolve_scope`。
- ❌ 不为过测试弱化断言（改 H 组是**事实变更**，不是放宽）。
- ❌ 不做无关重构。

---

## 5. 交付报告模板

```
## 方案 B 收尾报告（2026-10-29）

### 完成前状态确认
- 半改状态：ActionConfig 构造抛 AttributeError ✓（我已复现）

### 改动
| 文件 | 行 | 改动 |
|---|---|---|
| utils/mcts/v3/config.py | -119 | 删 _fields_to_weights |
| utils/mcts/v3/config.py | ~294-330 | __post_init__ 只留 has_weights 分支 |
| utils/mcts/v3/config.py | ~355 | 报错文案去字段名 |
| utils/mcts/v3/regression_test.py | H 组 | 2 个用例改造/替换 |
| utils/search/规范架构.md | §8.3 | 平铺字段段落改写为"已删除+迁移" |
| astv4简化思路.md | §2.4/§4 | 体量修正 + 净减结果 |

### 回归
mcts/v3 __ / v4 __ / v3 __ / gp/v53 __ / search-keys __ / search-guard __ / factor/v61 __

### 关键验证
- weights 路径构造：OK / 失败
- 显式 allowed_functions 路径：OK / 失败
- category_weights 旧写法：TypeError（符合预期）
- build_experiment import：OK / 失败

### 偏差 / 坑 / 需拍板
<如实写>
```
