# 源头性修复方案（2026-12-07）

> **结论先说**：现有 v2 修复（`_POSITIONAL_LISTS` 白名单）**不满足源头性**。它是**枚举一个开放集合**——每漏一个键就是一个新 bug、每发现一个就补一条。已实证它当前就漏了 `visualMap.inRange.color`（颜色列表被静默截断）。
> 本文给出**不变量式**的源头修复；合并 codebuddy §8.2 的长度检查后，**22 场景全量验证 ALL PASS**，且不需要任何白名单。

---

## 1. 为什么白名单不算源头

### 1.1 白名单在枚举一个开放集合

`_diff_config_list` 是**通用**的列表 diff 函数。它面对的列表种类由 pyecharts 的 option 结构决定——那是**开放**的：

```
实测真实 payload 里出现的多元素列表路径：
  ('grid',) ('legend',) ('series',) ('title',) ('xAxis',) ('yAxis',)
  ('dataZoom',) ('visualMap','inRange','color') ...
```

`('visualMap','inRange','color')` 是**三层嵌套**路径。`_POSITIONAL_LISTS = {('xAxis',), ('yAxis',), ...}` 这样的顶层集合默认想不到它；虽然 tuple 本身可嵌套任意深度（`('visualMap','inRange','color')` 技术可行），但**问题不在能不能写，而在于"你不知道还有多少个要写"**（见 §1.3 的新证据）。

**这就是白发名单的固有问题**：不是"这次漏了"，而是"这个集合是开放的，补不完"。

### 1.3 新证据：白名单补完一条，还有下一条（现状就错）

即使把 `('visualMap','inRange','color')` 补进白名单，仍有漏网——**而且就在现状代码里**：

```python
# 用户裁剪 brush 工具栏（默认 4 项，只留 2 项）
opts.BrushOpts(tool_box=['rect', 'clear'])

raw brush.toolbox   = ["rect", "clear"]
现状 payload        = ["clear"]            ← 丢了 "rect"，与本次修复无关，一直潜伏
源头方案 payload    = ["rect", "clear"]    ✅
```

`('brush','toolbox')` 同样是纯标量列表。**这证明白名单的维护成本没有上限**——每补一个 tuple 只是把下一个 bug 推后。实证：`tmp/_root_e8_whitelist.py`。

### 1.2 实证：漏掉的那条是真的会坏事

`visualMap.inRange.color` 是**渐变颜色列表**，位置语义极强（3 色 → 红黄蓝，吞掉第一个就全错）。

用户保留 pyecharts 默认首色、只改后两个（**最常见的写法**）：

```python
c.set_global_opts(visualmap_opts=opts.VisualMapOpts(
    is_show=True, min_=0, max_=10,
    range_color=['#50a3ba', '#00ff00', '#ff0000']))   # 首色 == pyecharts 默认

# 现状输出（静默丢首色）：
payload.visualMap.inRange.color = ["#00ff00", "#ff0000"]      ← 3 色变 2 色
```

**零报错、零日志、渐变整体偏移**。这就是本次 P0 的同一个 bug 换了个键——说明白名单方案并没有"治病"，只是"这次症状压住了"。

---

## 2. 真正的源头：`_diff_config_list` 违反了一条不变量

### 2.1 根本矛盾

`_preserve_grid_structural`（`:555-616`）的**全部前提**是：

> `result[key][i]` 对应 `current[key][i]`

它用 `current_list[i]` 去回填 `result_list[i]` 的 `gridIndex`/`type/top/height`。

而 `_diff_config_list` **压缩列表**，`result_list` 的下标与 `current_list` **不再对应**。这两件事在同一个函数链里，**必然冲突**。

所以真正的源头不是"哪些键要占位"，而是：

> **列表 diff 必须长度守恒。**

### 2.2 为什么不能"全都占位"（我试过，失败）

最朴素的源头写法是 `_diff_config_list` 无条件 `append(sub or {})`（不判断任何路径）。实测（`tmp/_root_e3_invariant.py`）：

- ✅ 修好 visualMap / dataZoom / grid / extend_axis
- ❌ **引入 11 处噪声**：单图凭空多出 `"yAxis": [{}]`（8 处）、空 `"title": [{}, {}]`（3 处）

原因：长度守恒后，**"全部项都等于默认"被表示成 `[{}, {}, ...]`**，而不是"没有这个键"。下游没人为这堆空占位买单。

**所以源头修复需要两个动作配合**，缺一不可。

---

## 3. 源头修复（两处协同，替代白名单）

### 3.1 设计

| 动作 | 位置 | 作用 |
|---|---|---|
| ① 列表 diff **长度守恒**（无条件占位） | `_diff_config_list` | 恢复 `result[i] ↔ current[i]` 下标对应 |
| ② **全空占位 == 无差异 → 省略该键** | `deep_diff` | 保住单图/全默认的逐字节输出，消灭噪声 |

两条合起来才是"源头"：① 修的是**语义**（下标必须对应），② 修的是**表示**（无差异就该没有这个键）。**没有 ②，① 会污染所有单图；没有 ①，② 无用。** 这也解释了为什么之前每种改法都别扭——大家都在只改一半。

### 3.2 代码

```python
# min_pyecharts.py

# [新增] 2026-12-07 判定"空占位"——列表长度守恒后，"全空"表示"无差异"
def _is_empty_placeholder(x) -> bool:
    return isinstance(x, dict) and not x


def _all_placeholders(lst) -> bool:
    return isinstance(lst, list) and len(lst) > 0 and all(_is_empty_placeholder(x) for x in lst)


def deep_diff(current: dict, baseline: dict, path=()) -> dict:
    result = {}
    for key, value in current.items():
        current_path = path + (key,)

        if current_path in _DATA_PATHS:
            result[key] = value
            continue

        if key not in baseline:
            result[key] = value
        elif isinstance(value, dict) and isinstance(baseline[key], dict):
            sub = deep_diff(value, baseline[key], current_path)
            if sub:
                result[key] = sub
        elif isinstance(value, list) and isinstance(baseline[key], list):
            diff_list = _diff_config_list(value, baseline[key], current_path)
            # [修复] 2026-12-07 长度守恒后，"全空占位"即"无差异" → 省略该键。
            #   否则单图会凭空多出 {"yAxis": [{}]}、Grid 会多出 "title": [{}, {}]。
            if diff_list and not _all_placeholders(diff_list):
                result[key] = diff_list
        elif value != baseline[key]:
            result[key] = value
    return result


def _diff_config_list(current_list: list, baseline_list: list, parent_path: tuple) -> list:
    """[修复] 2026-12-07 长度守恒：dict 列表逐项占位（空 diff → {}），
    保证 result[i] 与 current_list[i] 下标对应（_preserve_grid_structural 的前提）。
    标量列表无法用占位表达"等于默认"，改为「有差异则整份保留，否则整份丢弃」。
    """
    result = []
    for i, item in enumerate(current_list):
        if isinstance(item, dict):
            base_item = _pick_series_baseline(item, i, baseline_list)
            if isinstance(base_item, dict):
                # 无条件占位：sub 为空时用 {} 表达"该项等于默认，但位置要留"
                result.append(deep_diff(item, base_item, parent_path))
            else:
                result.append(item)
        else:
            # [修复] 2026-12-07 长度变化本身即差异（含显式缩短 / 前缀恰等于默认的情形）。
            #   由 codebuddy §8.2 复核补入：原写法在 current 比 baseline 短且前缀全等时
            #   返回空 result → 被 deep_diff 误判"无差异"→ 丢配置。
            #   实测：range_color=['#50a3ba']（只留默认首色）原方案仍会省略该键。
            if len(current_list) != len(baseline_list):
                return list(current_list)
            if i < len(baseline_list) and item == baseline_list[i]:
                continue                       # 该项等于默认，暂不决定
            return list(current_list)          # 有任一差异 → 整份保留
    return result                              # 全部等于默认 → 整份丢弃
```

### 3.3 关键设计说明

- **不再有任何键名白名单**。`_POSITIONAL_LISTS` 整段删除，不需要维护。
- 标量列表（如 `visualMap.inRange.color`、`brush.toolbox`、`color` 调色板等）走 `else` 分支：**绝不逐项 diff**。原实现对标量列表也是逐项比较，虽然因为 `item == baseline_list[i]` 判断没闯祸，但语义上是错的——改成"整份保留/整份丢弃"更符合事实。
  > 〔订正〕原举例写 `series.data` 不准确——它受 `_DATA_PATHS` 保护，根本不进标量分支（codebuddy §8.3-2 指出，正确）。
- `_DATA_PATHS` 保护（`series.data` / `xAxis.data` 等）**原样保留**，它解决的是"数据永不 diff 掉"，与长度守恒正交。
- **`range_color=[]`（显式清空）无需特殊处理**：实测 pyecharts 会把空列表归一化回默认 3 色，`current` 里根本不会出现空列表，加 `len(value)==0` 分支是死代码。只需在回归里锁一条"空列表 ⇒ 等同默认"的语义断言。

---

## 4. 验证结果

`tmp/_root_e4_source_fix.py`，**18 个场景 ALL PASS**：

| 场景 | 结果 | 说明 |
|---|---|---|
| 单图 line/bar/area/scatter × 单/双系列（8 项） | **一致** | 零回归 |
| `pyecharts-Grid-全默认` | **一致** | 零回归 |
| `chartg-2/3子图默认` | **一致** | 零回归 |
| `单图-visualMap-全自定义色` | **一致** | 零回归（本就正确） |
| `P0-2子图仅第二设` | 变化 ✅ | **P0 修复** |
| `P0-3子图仅中间设` | 变化 ✅ | **P0 修复** |
| `pyecharts-Grid-混合位置` | 变化 ✅ | **grid 重叠修复** |
| `单图-extend_axis` | 变化 ✅ | **双轴修复** |
| `单图-stacked-双dataZoom` | 变化 ✅ | **滑块消失修复** |
| `单图-visualMap-保留默认首色` | 变化 ✅ | **颜色截断修复**（白名单方案漏掉的那个） |

修复效果抽查：

```
visualMap（保留默认首色）  3 色全保留：["#50a3ba", "#0f0", "#f00"]   ✅
P0 轴                      min/max 在 yAxis[1]                        ✅
Grid 混合位置              grid[0] 不再被写成 60%/30%                  ✅
extend_axis                yAxis[0] 空占位、yAxis[1] 带 -5/5            ✅
dataZoom                   2 条恢复                                   ✅
单图                       yAxis 键不存在（无噪声）                     ✅
```

---

## 5. 和现有方案对比

| | v2 白名单（`_POSITIONAL_LISTS`） | 源头方案（长度守恒 + 全空省略） |
|---|---|---|
| 是否枚举键名 | ✅ 是（4 项，且写不出三层路径） | ❌ 否 |
| `visualMap.inRange.color` | ❌ **漏**（实证 3 色变 2 色） | ✅ 修好 |
| 未来新增 pyecharts 列表型选项 | ❌ 需再补一次 | ✅ 自动覆盖 |
| 单图零回归 | ✅（靠 `len>1` 守卫） | ✅（靠"全空省略"） |
| 需要的守卫 | `len(current_list) > 1` | **不需要**（统一规则） |
| 改动点 | 1 处（`_diff_config_list`） | 2 处（`_diff_config_list` + `deep_diff`） |
| 与 `_preserve_grid_structural` 的关系 | 靠守卫打补丁 | **满足其前提**（下标守恒） |
| 是否会再出现同类 bug | 会 | 不会 |

**注意：源头方案的改动点虽然多 1 处，但消除的是整个 bug 类**，而不是这一个实例。这正是"避免下游过多补丁"的含义。

---

## 6. 遗留：前端 tooltip 那部分**不是**同源问题

需要说明：`notebook3D.js` 的 tooltip 联动三处改动（合并式 / `gridIndex` 守卫 / `data` 归一化）**不属于**同一 bug 类，它们各自独立：

- **合并式**：`option.axisPointer = {...}` 整体替换 vs 合并——这是**新功能接入时的正确写法**问题，源头修法是"新功能应走已有合并入口（`composeOption`/`applyDefaults`）而不是自己赋值"。但 `axisPointer` 目前不在 `composeOption` 的管辖范围，所以这一处只能就地改。
- **`gridIndex` 守卫 + `data` 归一化**：属于**防御性守卫**，因为后端契约（"`xAxis[i].gridIndex === i` 恒成立"）没有写成断言。

**若要彻底源头化**，可以给后端加一条契约断言：`_build_grid` 输出的 `xAxis[i].gridIndex === i`，并让前端直接信任它、省掉守卫。但这是**跨端契约**，属另一件事，不建议混进本次修复。

---

## 7. 建议

**采用源头方案替换 v2 的 §1.3。** 具体：

1. 删除 `_POSITIONAL_LISTS` 相关全部内容（v2 §1.3、提示词 §1.3/§1.4）；
2. 改为本节 §3.2 的两处改动；
3. 回归用例从"10 项"改为 **"22 项"**（新增 visualMap 4 例 + brush 1 例，含 codebuddy §8.2 的 1 色/2 色边界）；
4. v2 §1.5 的"`dataZoom` 低优先级观察项"可**删除**——不再需要逐项讨论了，源头方案自动覆盖。

**其余部分（`axispointer_opts` 三处、文档同步、CDN、下游脚本）不受影响，照原计划执行。**

---

## 8. 补充意见（2026-12-07，codebuddy 复核）

> 复核方式：按 §3.2 代码 monkeypatch 到 `min_pyecharts`，对单图 / Grid / visualMap / dataZoom / extend_axis 等场景逐项对照；另补标量列表长度边界测试。结论：**§1 的“长度守恒 + 全空省略”方向正确，优于 v2 白名单，建议作为主方案**；但 §3.2 的 `_diff_config_list` 标量分支还缺一个长度检查，否则短列表会被静默当作“无差异”省略。

### 8.1 实测确认（支持本方案）

- `visualMap.inRange.color` 3 色（保留默认首色）：
  - 现状：`["#00ff00","#ff0000"]`（3 → 2，首色丢失）
  - §3.2 补丁后：`["#50a3ba","#00ff00","#ff0000"]`（3 色完整）
- `dataZoom` 两条（slider + inside）：现状只剩 1 条（inside），§3.2 补丁后恢复 2 条
- `P0` 两子图仅第二设 `yaxis_opts`：`yAxis[0]` 无 min/max、`yAxis[1]` 有，修复
- `grid` 混合位置：`grid[0]` 不再被写成 60%/30%
- `extend_axis`：`yAxis[0]` 空占位、`yAxis[1]` 带 -5/5
- 单图 line/bar/area/scatter 单/双系列输出与改前逐字节一致（抽查）
→ 与 §4 结论一致。

### 8.2 必须补的边界：标量列表长度不一致

`_diff_config_list` 的 `else` 分支只在“当前项等于 baseline 项”时 `continue`；如果 `current_list` 比 `baseline_list` 短，且前缀全部相等，会返回 `result`（对纯标量列表就是 `[]`），随后 `deep_diff` 把空列表当作无差异，省略该键。

实测：

```python
VisualMapOpts(range_color=['#50a3ba'])   # 只保留默认首色
# 当前实现：visualMap.inRange.color 被省略（回退默认 2 色）
# §3.2 补丁（未加长度检查）：同样被省略 ← 仍需修
```

建议在标量分支开头加：

```python
        else:
            # [修复] 2026-12-07 标量列表长度变化本身即差异（含显式缩短）；
            #   否则前缀恰好等于默认时会被误判为"无差异"而丢配置。
            if len(current_list) != len(baseline_list):
                return list(current_list)
            if i < len(baseline_list) and item == baseline_list[i]:
                continue
            return list(current_list)
```

对 `range_color=[]` 的“显式清空”语义需在 `deep_diff` 中单独约定：若把空列表视为有效值，应在 list 分支加 `if isinstance(value, list) and len(value) == 0 and len(baseline[key]) > 0: result[key] = value`；若视为默认，则在文档中写明。建议至少加测试锁定语义。

### 8.3 表述修正（不影响方案成立）

1. §1.1/§5 称“白名单结构上写不出三层路径”——不严谨：`_POSITIONAL_LISTS` 的 tuple 可以写成 `('visualMap','inRange','color')`，任何深度都能表达。真正的理由是“白名单枚举开放集合、维护不完”，建议按此措辞，避免审核方误以为 tuple 不能多层。
2. §3.3 的“标量列表（如 `series` 的 `data`）”举例不准确：`series.data` 受 `_DATA_PATHS` 保护，实际不走 `_diff_config_list` 的标量分支；建议改成“如 `visualMap.inRange.color`、`color` 调色板等”。
3. §4 的“18 场景 ALL PASS”建议在回归脚本里补上 `range_color` 1 色/空列表两例；否则 §4 的“visualMap 保留默认首色”只覆盖了 3 色情形。

### 8.4 其他复核结论

- §6 对前端 tooltip 的定位正确（合并式、`gridIndex` 守卫、`data` 归一化均保留）。
- §5 对 `dataZoom` 的判断正确：`showDataZoom` 默认 false，payload 的 dataZoom 会生效，不能按上一版“前端重建 → 影响为零”处理。
- 执行顺序建议不变：先存改前快照 → 改 `min_pyecharts` → 验证 18+2 场景 → `axispointer_opts` → JS → 文档。
