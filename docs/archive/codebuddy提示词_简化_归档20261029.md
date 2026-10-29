# CodeBuddy 任务提示词 — 删除 `fields_to_scope_spec`（AST v4 / search 适配层简化）

> **[归档] 2026-10-29**：已归档至 `ft2/docs/archive/`（原位于 `ft2/` 根目录），归档目的 = 根目录清理。
> 归档理由：任务书已执行完毕（删 `fields_to_scope_spec`，随后按方案 B 收尾，提交 `74ada96`）。
> 检索提示：无代码按名引用。

> **交给 CodeBuddy 的完整任务书。** 自包含，无需读其他对话。
> 项目根：`D:\01-Doc\Quant\ft2`（Windows，pwsh）。Python：`D:\Programs\mamba\envs\py314\python.exe`。
> 权威背景：`astv4简化思路.md`（v2 重写版）、`utils/search/规范架构.md` §8.3。

---

## 0. 背景与目标（先读）

本次是**纯重构简化**，目标只有一个：`utils/search/scope.py` 里的 `fields_to_scope_spec`
与 `weights_to_scope_spec` 表达**同一个语义**（范围声明 → `ScopeSpec`），属于「一语义两入口」。
删掉前者，保留后者（超集），让声明语法从 **3 套收敛到 2 套**。

**已有实测证据（不必重新论证，但要自己复核）**：

- 4 种典型用法（分层 / 只给类内权重 / 扁平混写 / 集合档）下，两个函数的解析产物
  `by_category` + `primitive_weights` + `category_weights` **全部 EQUAL=True**。
- `fields_to_scope_spec` 唯一真实消费方：`utils/mcts/v3/config.py:186,198`。
- 一处**报错语义差异**：`fields` 路径要求 `func_weights` 里出现的分类必须在
  `category_weights` 显式声明，否则报错；组语法自带组权重不会报。**迁移必须保留这条严格校验**
  （下沉到 MCTS 私有翻译函数），保证「缺分类权重」仍是明确失败而非静默接受。

**总原则（违反即返工）**：

1. **最小改动**：只改本文列出的文件/函数，**不许**顺手重构、改名、删别的东西。
2. **不改对外字段**：`ActionConfig.category_weights` / `func_weights` 必须继续可用。
3. **回归全绿门禁**：每步跑对应回归，红了立即回退该项并报告。
4. **注释规范**：删除处留 `[删除] 2026-10-29 <理由>（见 astv4简化思路.md §2）`。
5. **不许碰**：`custom_groups` / `grouped()` / `describe_scope` / `resolve_scope` / v4 包任何出口
   （这些是「标准扩展位」或核心解析链，本任务明确不动）。

**环境前缀**（每个 python 命令都要带）：

```
$env:OPENBLAS_NUM_THREADS=1; $env:OMP_NUM_THREADS=1; $env:NUMBA_CACHE_DIR="$env:TEMP\numba_cache"
```

pytest 一律加 `-p no:cacheprovider`（本机 `.pytest_cache` 有写权限问题）。
numba 0.67 在受限目录会报 "no locator available"，故 `NUMBA_CACHE_DIR` 必设。

**基线（动手前先跑确认）**：

```
cd D:\01-Doc\Quant\ft2
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider    # 预期 56 passed
python -m pytest utils/mcts/v3/regression_test.py -q -p no:cacheprovider   # 预期 44 passed
```

---

## 1. 改动清单（共 3 个文件）

### 1.1 `utils/mcts/v3/config.py` — 加私有翻译函数，改调用点

**现状（`__post_init__` 约 181–203 行）**：

```python
        if has_decl:
            from utils.search.sampling import SampleSpace
            from utils.search.scope import fields_to_scope_spec     # ← 待删
            from utils.search.scope_adapter import v4_sources
            sources = v4_sources()
            eff_vars = self.var_allowlist or set(self.allowed_variables)
            if not eff_vars:
                raise ValueError(...)
            if has_weights:
                self._space = SampleSpace.from_scope(
                    weights=self.weights, variables=eff_vars, sources=sources)
            else:
                spec = fields_to_scope_spec(                        # ← 待改
                    category_weights=self.category_weights,
                    func_weights=self.func_weights,
                    variables=eff_vars, sources=sources)
                self._space = SampleSpace.from_scope(
                    scope=spec, variables=eff_vars, sources=sources)
```

**改法**：

1. 在 `ActionConfig` 类里（`from_scope` classmethod 之后、`__post_init__` 之前）新增
   **私有静态方法**：

```python
    @staticmethod
    def _fields_to_weights(category_weights, func_weights):
        """[新增] 2026-10-29 平铺字段 → 组语法 dict（替代已删除的 fields_to_scope_spec）。

        语义与旧 fields_to_scope_spec 等价（4 种用法实测 by_category/primitive_weights/
        category_weights 三元全等）；**保留其严格校验**：func_weights 里出现的分类必须在
        category_weights 显式声明，否则报错（组语法自带组权重不会报，故此检查必须留在本层，
        保证迁移后"缺分类权重"仍是明确失败而不是静默接受）。

        输入形态（与 ActionConfig 公开字段同）：
          category_weights : {'volatility': 20} / {'volatility'} / None
          func_weights     : {'volatility': {'natr': 3, 'atr': 1}}  分层
                             {'natr': 3, 'atr': 1}                 扁平（自动归属）
                             {'natr', 'atr'}                        扁平集合档
        输出：weights_to_scope_spec 的组语法 dict
        """
        # 归一工具：优先内联（见下方说明），避免依赖 scope.py 私有名
        def _as_map(obj, where, errors):
            if obj is None:
                return {}
            if isinstance(obj, Mapping):
                out = {}
                for k, v in obj.items():
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        errors.append(f"{where}: 权重必须为数字（集合档请整项用 set/list）: {k}={v!r}")
                        continue
                    out[str(k)] = float(v)
                return out
            if isinstance(obj, str):
                return {obj: 1.0}
            if isinstance(obj, (set, frozenset, list, tuple)):
                return {str(k): 1.0 for k in obj}
            errors.append(f"{where}: 不支持的形态 {type(obj).__name__}（要求 dict / set / list）")
            return {}

        from utils.search.scope import ScopeError

        errors = []
        cat_w = _as_map(category_weights, 'category_weights', errors)

        prim = {}      # {分类: {原语: 权重}}（分层写法）
        flat = {}      # {原语: 权重}（扁平写法）
        if func_weights is not None:
            items = (list(func_weights.items()) if isinstance(func_weights, Mapping)
                     else [(k, 1.0) for k in func_weights])
            for key, val in items:
                k = str(key)
                if k in cat_w:
                    inner = _as_map(val, f"func_weights['{k}']", errors)
                    prim.setdefault(k, {}).update(inner)
                elif isinstance(val, (int, float)) and not isinstance(val, bool):
                    flat[k] = float(val)
                else:
                    inner = _as_map(val, f"func_weights['{k}']", errors)
                    prim.setdefault(k, {}).update(inner)

        # ★ 严格校验（旧 fields_to_scope_spec 的核心行为，必须保留）
        if cat_w:
            for c in prim:
                if c not in cat_w:
                    errors.append(
                        f"func_weights 含分类 {c}，但 category_weights 未声明它"
                        f"——请补上该分类权重，或把它从 func_weights 移除")

        if errors:
            raise ScopeError("范围声明失败（共 %d 项）：\n  - %s"
                             % (len(errors), "\n  - ".join(errors)))

        weights = {}
        if cat_w:
            for c, w in cat_w.items():
                weights[c] = (prim[c], w) if c in prim else w
            weights.update(flat)
        else:
            for c, fmap in prim.items():
                weights[c] = fmap
            weights.update(flat)
        return weights
```

> **⚠ 实现注意**：上面的 `_as_map` 是**内联副本**（15 行），目的是不依赖 `scope.py` 的私有名
> `_as_weight_map`（项目纪律：消费端不许直取私有名）。**优先内联**；若你判断重复过多、
> 宁可复用，则须先给 `scope.py` 的 `_as_weight_map` 加公开别名并进 `__all__` —— 但**那会新增
> 公共符号，本任务不推荐**。默认走内联。
> 需要 `from collections.abc import Mapping`（若文件顶部没有就加，或用 `isinstance(obj, dict)` 替代）。

2. 把 `if has_weights: ... else: ...` 的 `else` 分支改为：

```python
            else:
                weights = self._fields_to_weights(
                    self.category_weights, self.func_weights)
                self._space = SampleSpace.from_scope(
                    weights=weights, variables=eff_vars, sources=sources)
```

3. 删除 `from utils.search.scope import fields_to_scope_spec` 这一行。

**验收**：

```
python -m pytest utils/mcts/v3/regression_test.py -q -p no:cacheprovider   # 仍 44 passed
```

**必须新增 2 条用例**（加进 `utils/mcts/v3/regression_test.py`）：

```python
def test_fields_path_equivalent_to_weights_path():
    """category_weights/func_weights 旧写法与等价组语法解析结果一致（2026-10-29）。"""
    from utils.mcts.v3 import ActionConfig
    a = ActionConfig(category_weights={'trend': 10},
                     func_weights={'trend': {'ema': 3, 'dema': 1}},
                     allowed_variables=['CLOSE'])
    b = ActionConfig(weights={'trend': ({'ema': 3, 'dema': 1}, 10)},
                     allowed_variables=['CLOSE'])
    assert set(a.allowed_functions) == set(b.allowed_functions)


def test_fields_path_still_rejects_undeclared_category():
    """严格校验保留：func_weights 的分类不在 category_weights → 报错（不静默接受）。"""
    import pytest
    from utils.mcts.v3 import ActionConfig
    with pytest.raises(Exception):
        ActionConfig(category_weights={'trend': 10},
                     func_weights={'stats': {'ts_mean': 1}},
                     allowed_variables=['CLOSE'])
```

> 若 `ActionConfig` 构造签名不同（如需 `allowed_actions` 等），按实际签名调整；
> 先读 `utils/mcts/v3/__init__.py` 确认 `ActionConfig` 是否从顶层导出。

---

### 1.2 `utils/search/scope.py` — 删除 `fields_to_scope_spec`

1. 删除函数体：第 **603–715** 行（`def fields_to_scope_spec(...)` 至其 `return ScopeSpec(...)`）。
   **删除前先 `Read` 确认行号未漂移**；以「从 `def fields_to_scope_spec` 到下一个顶层
   `def weights_to_scope_spec` 之前」为准。
2. 原位置留：

```python
# [删除] 2026-10-29 `fields_to_scope_spec`：与 `weights_to_scope_spec` 是同一语义的
#   两个声明入口（一语义一入口原则）。4 种用法实测解析产物三元全等（by_category /
#   primitive_weights / category_weights），唯一消费方 utils/mcts/v3/config.py 已改经
#   私有 _fields_to_weights 翻译为组语法。**迁移**：原
#     fields_to_scope_spec(category_weights=C, func_weights=F)
#   ⇔ 组语法 weights_to_scope_spec({分类: (成员容器, 组权重)})
#   例：fields(category_weights={'trend':10}, func_weights={'trend':{'ema':3}})
#     ⇔ weights({'trend': ({'ema':3}, 10)})
#   注意：旧函数"func_weights 分类必须 ⊆ category_weights"的严格校验，已随迁移下沉到
#   utils/mcts/v3/config.py::_fields_to_weights（行为不变）。
```

3. 从 `__all__` 删除 `'fields_to_scope_spec'`（第 27 行）。
4. **不要动** `custom_groups` / `grouped()` / `describe_scope` / `resolve_scope`。

**验收**：

```
python -c "from utils.search.scope import weights_to_scope_spec, resolve_scope, ScopeSpec; print('ok')"
python -c "from utils.search.scope import fields_to_scope_spec"   # 应 ImportError
```

---

### 1.3 文档同步（3 处，纯文字）

1. `utils/search/规范架构.md:563`：把

   > 引擎 config 直接接受平铺字段，由 `fields_to_scope_spec()` 归一到同一 `ScopeSpec`

   改为

   > 引擎 config 直接接受平铺字段（MCTS `ActionConfig.category_weights/func_weights`），
   > 内部翻译为组语法后交 `weights_to_scope_spec` 统一解析（2026-10-29：原
   > `fields_to_scope_spec` 已删除，一语义一入口）。

2. `AGENTS.md:195`：从 `from utils.search.scope import (...)` 的导入清单里删除
   `fields_to_scope_spec,`（保留 `narrow_by_variables` 等其余名字）。

3. `utils/search/scope.py` 内 `weights_to_scope_spec` docstring 第 745 行附近
   「[与 fields_to_scope_spec 的关系] 本函数是它的超集」改为
   「[历史] 原 `fields_to_scope_spec`（分字段写法）已于 2026-10-29 删除，本函数为唯一声明入口」。

---

## 2. 回归门禁（全部必须绿）

```
cd D:\01-Doc\Quant\ft2
python -m pytest utils/ast/v4/regression_test.py -q -p no:cacheprovider        # 56
python -m pytest utils/ast/v3/regression_test.py -q -p no:cacheprovider        # 52
python -m pytest utils/mcts/v3/regression_test.py -q -p no:cacheprovider       # 44 + 你新增的 2 条
python -m pytest utils/gp/v53/regression_test.py -q -p no:cacheprovider        # 48
python -m pytest utils/search/test_sampling_keys.py -q -p no:cacheprovider      # 23
python -m pytest utils/search/regression_test.py -q -p no:cacheprovider        # 架构守卫（14 左右）
python -m pytest factor/v61/regression_test.py -q -p no:cacheprovider          # 18
```

**端到端冒烟**（若仓库有 build_experiment 或等价工厂）：

```
python -c "from utils.search.experiment import build_experiment; print('ok')"
```

---

## 3. 明确禁止（再强调）

- ❌ 不删 / 不改 `custom_groups`、`grouped()`、`describe_scope`、`resolve_scope`、`narrow_by_variables`。
- ❌ 不改 `ActionConfig` 的公开字段名与语义（`category_weights` / `func_weights` 仍在）。
- ❌ 不改任何数值 / 评估 / 采样行为。
- ❌ 不新增公共导出（默认内联 `_as_map`，不给 `scope.py` 加公开别名）。
- ❌ 不为过测试删断言或改预期（新增用例除外）。
- ❌ 不做与本任务无关的「顺手优化」。

---

## 4. 交付报告模板（必须填全）

```
## fields_to_scope_spec 删除报告（2026-10-29）

### 改动
| 文件 | 行 | 改动 |
|---|---|---|
| utils/mcts/v3/config.py | +__ 行 | 新增 _fields_to_weights（含严格校验） |
| utils/mcts/v3/config.py | ~198 | else 分支改走组语法 |
| utils/search/scope.py | 603-715 | 删除 fields_to_scope_spec + [删除]留痕 |
| utils/search/scope.py | 27 | __all__ 移除 |
| utils/search/规范架构.md / AGENTS.md / scope.py docstring | — | 文档同步 |

### 回归
v4 __ / v3 __ / mcts/v3 __ / gp/v53 __ / search-keys __ / search-guard __ / factor/v61 __

### 等价性复核（自己跑一遍，别只信文档）
- fields 旧写法 vs 组语法，allowed_functions 是否完全一致：____
- "func_weights 分类未在 category_weights" 是否仍报错：____

### 偏差 / 坑 / 需拍板
<如实写；不确定就停下问，不要猜着改>
```
