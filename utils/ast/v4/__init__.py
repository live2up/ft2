# -*- coding: utf-8 -*-
"""
utils/ast/v4 — 编译式 DSL 引擎（自有 IR · ast 退化为前端实现细节）
=============================================================================
[新增] 2026-10-06 astv4 阶段 1，按《astv4方案.md》拍板项实施：
  D1=① 自有 frozen IR（表面语法保留 Python 表达式子集，ast.parse 只做前端）
  D2-b=① 算子 lowering 为 Call（printer 按优先级还原中缀）
  D3-a 阶段 1 = IR 闭包编译（**逐位镜像 v3**）；面板原生 E-c 为阶段 2
  D4=① Hole 仅预留；D5=① out_kind 事实标注；D6=① 构造即合法（parse 闸）
  D7=① 采样策略迁 utils/search（阶段 3），本包只出事实面 ScopeFacts
  D8=① 签名原料 + 默认键（canonical 字符串口径族在消费侧）
  D9=① 宏 T1/T2/T3 搬用，模板载体换 IR

架构位置:
  v4 包的唯一对外出口（版本契约面），消费端一律经本文件 import。
  内部依赖链（自底向上）:
    errors（异常族叶子）→ ir（frozen IR + 算子元数据）
    → registry（声明层，读 utils/ast/core 声明数据；模板为 IR）
    → parse（ast 前端 + 契约闸 + lowering）
    → printer（多视图投影）→ surgery（路径寻址纯函数手术）
    → signature（默认键）→ compile（IR 闭包 + cs 提升 + 门面）→ spec。

  与 core 是「消费引擎 ↔ 版本中立资产」；**零外依赖**（不 import gp/mcts/
  factor/signals/search 的任何模块，C4）。

引擎承诺（写进契约的三件事）:
  ① 同一表达式求值逐位一致（阶段 1 = v3 口径；阶段 2 记版本切点）
  ② 树形/变量/原语/槽域事实可查（ScopeFacts）
  ③ 宏展开确定且唯一（compile 与 signature 共用 parse._substitute）
不承诺: 签名等价口径族 / 去重口径 / 深度预算 / 采样分布（策略出引擎，C3）。

版本边界: 消费端一律经本文件 import；v4/<子模块> 属内部实现。
v2 冻结不动；v3 停更转维护（消费端零迁移 ⇒ 无三轨外部负担）。

────────────────────────────────────────────────────────────────────────────
[新增] 2026-10-08 gpv53 波一（用户拍板）三处改动，详见 `v4/AI.md`：

  1) **采样层落 v4 内**（`space.py` / `SampleSpace`）—— 改写原方案 **D7=①**
     （原定"采样策略迁 utils/search"）。偏离的代价与缓解（v4 的 C3 口径
     重新表述为"不做范围解析/形状权重/深度预算，只按给定名集与权重产合法实参"）
     完整登记在 `space.py` 头部 docstring 与 `AI.md`。
     `space.py` **不 import `utils/ast/constraints.py`**，守住 C4。
     采样 rng 消耗顺序在此**重新定义为 v4 基线**（断代，声明版本切点）；
     不与 v52b/v3 同 seed 逐位复现挂钩（原方案 Y4 作废）。

  2) **契约面收窄** 69 → `CONTRACT_CALLS` + `CONTRACT_DECLS`（下方两个常量）。
     收窄依据：本包当时**零消费端**（全库 `utils.ast.v4` grep 零命中），
     收窄零破坏；名单以原方案 §5.6 的 Y1 八件为完备性核对单。
     被移出 `__all__` 的名字**未删除**，仍在各子模块可直接 import
     （如 `from utils.ast.v4.ir import Hole`）——「子模块属内部实现」本就如此。

  3) **投影修复**：`printer.to_ast` 全算子 KeyError / and→or 静默反转 /
     not 投影成内部名 / `**` 结合性丢失 四处已修（同源根因：裸名 vs `__op_`
     前缀漂移），并补入 `regression_test.py` 的 G 组用例。
────────────────────────────────────────────────────────────────────────────
"""
from .errors import (
    DSLError, DSLSyntaxError, DSLSecurityError, DSLParamError, ScopeError,
)
from .ir import (
    Node, Var, Const, Call, Hole,
    # [新增] 2026-10-08 波二补回：**算子名词汇**是表示层的一部分事实，而"造树"
    #   必须知道每一类运算符的名字与元数（否则引擎要么重复定义一份等价常量表
    #   ⟶ 双源漂移，要么无法构造 `__op_*`）。首个真实消费端 gp/v53 的 ops.py 即
    #   消费方（判据 = 方案 §7 R-d"每个能力绑定一个真实消费方才启用"）。
    # [新增] 2026-10-21：`Hole` / `COMMUTATIVE_OPS` 上契约面 —— mcts/v3 原直取
    #   `utils.ast.v4.ir`（绕过顶层），是真实消费方；补进声明面后消费端零绕过。
    BINOP_NAMES, UNARY_NAMES, CMP_NAMES, BOOL_NAMES, IF_NAME,
    COMMUTATIVE_OPS,
    walk, depth, node_count, same,
)
# [调整] 2026-10-08 契约面收窄：原再导出的 `get_variables/get_functions`
#   （parse 层）**不再上契约面** —— 自省工具子模块直取。
#   [删除] 2026-10-08（同日后续）：`tree_depth`/`tree_node_count` 是
#   `ir.depth`/`ir.node_count` 的纯别名，按"v4 命名独立于 v3"（用户拍板）已从
#   parse.py 删除 —— 收窄即取正名，一个语义一个名字。
from .parse import parse_expression, register_macro, load_core_macros
from .surgery import (
    # [新增] 2026-10-08 波二补回 `get`：路径寻址是"取 + 换"一对（`get(tree, path)`
    #   取位点子树、`replace` 换），只有 replace 无法让消费端检视/筛选位点
    #   （v53 变异要按位点节点的类型/算子名分流）。
    get, sites, param_sites, replace, swap, prune, mask, simplify,
    # [新增] 2026-10-10 `const_data_sites`（R-d 消费方 = mcts/v3 expand 类型闸，
    #   M3-02/03）：类型层事实谓词"已注册原语/宏的数据位不得为裸 Const"，
    #   与 replace 的参数位护栏互为镜像。未来 GP v53 变异后置校验可复用同一
    #   谓词清偿同族欠债（reg_predict(0.0, CLOSE, 60) 类）。
    const_data_sites,
)
# parse 已就绪 → 内置宏数据转 IR 模板（beta / ts_var）
load_core_macros()
# [调整] 2026-10-08 v4 独立化（用户拍板：v4 不考虑兼容 v3，消费端为独立的
#   gp/mcts 适配层）：to_tokens / to_ast **出契约面**（28→26）——
#   · to_ast 定位是"过渡期适配/与 v2·v3 对拍互操作"，兼容使命随独立化结束；
#   · to_tokens 按 R-d 判据零消费方，不占契约面（未来 MCTS 缓存启用再加回，
#     守卫变红 = 强制登记消费方）。
#   两者本体保留 printer 子模块（v4 回归 G 组改从 printer 直取）；expr_str
#   仍是契约面（gp/v53 消费）。
from .printer import expr_str
from .signature import canonical_key, subtree_keys
from .compile import eval_panel, evaluate
from .facts import ScopeFacts
from .registry import (
    is_valid_variable,
    register_function, register_variable,
    unregister_function, unregister_macro, unregister_variable,
    make_var, make_const, make_call,
)
# [重命名] 2026-10-08 spec.py → expression.py（v4 抛历史包袱：模块名表意化，
#   原名系 v3 版图遗产；唯一 import 方即此行，子模块层零外部消费）
# [重命名] 2026-10-08 AstExpression → Expression / grammar_spec_compact →
#   compact_grammar（**v4 命名独立于 v3**：v4 树是自有 frozen IR，不是
#   Python `ast` ⇒ "Ast" 无所指；"spec" 对应的 v3 spec.py 已删）。
#   两个旧名在 v4 侧零外部消费端，独立化成本=0；契约面计数不变（26+21=47），
#   仅名单内两项换名 —— 守卫测试锁定的是名字，故断言同步改写。
from .expression import Expression, compact_grammar
# [新增] 2026-10-08 gpv53 波一：采样层（GP v53 与计划的 MCTS v3 共用的消费面）。
from .space import SampleSpace, slot_const

# ============================================================================
# 契约面名单（守卫测试 `regression_test.py::test_contract_face_frozen` 固化：
#   三表增删皆红）。三个常量本身**不属契约面**，故不进 __all__。
#
#   · CONTRACT_CALLS = **引擎消费面**（gp/v53 + mcts/v3 + factor/v61 +
#     utils/search 真正调用的能力），目标带 26±4；
#     [2026-10-21] 零生产消费的 evaluate / make_call / prune / swap /
#     compact_grammar 已出契约面（函数保留在子模块）。
#   · CONTRACT_EXTENSIONS = **公共扩展面**（register_* / unregister_*）：
#     给外部用户注册自定义原语/宏/变量，不是引擎依赖，故单列、不占调用带宽。
#   · CONTRACT_DECLS = **声明面**（IR 数据类型 + 算子名词汇 + 错误基类），
#     条目随声明/算子词汇演进，**不参与 26±4 的带宽统计**（不可压缩：
#     消费者要做 isinstance / 构造 `__op_*` / except，缺一即无法消费）。
#     算子名词汇（`BINOP_NAMES` 等）**必须随表示层一起发布** —— 否则造树侧
#     只能自己复制一份等价常量表（双源漂移，v4 新增算子时静默失配）。
# ============================================================================

CONTRACT_CALLS = (
    # ── 解析与多视图投影（R7）──
    #   [调整] 2026-10-08：to_tokens/to_ast 出契约面（28→26）——登记见 import 处
    'parse_expression', 'expr_str',
    # ── 结构事实 ──
    'walk', 'depth', 'node_count', 'same',
    # ── 手术（路径寻址 · 纯函数返回新树）──
    #   [调整] 2026-10-21：`swap` / `prune` 零生产消费（gp/v53、mcts/v3 只用
    #   get/sites/param_sites/replace/mask/simplify/const_data_sites）⇒ 出契约面，
    #   函数保留在 surgery 子模块。
    'get', 'sites', 'param_sites', 'const_data_sites', 'replace',
    'mask', 'simplify',
    # ── 签名（原料 + 默认键；口径族在消费侧）──
    'canonical_key', 'subtree_keys',
    # ── 求值（面板）──
    #   [调整] 2026-10-21：`evaluate`（1D）零生产消费 ⇒ 出契约面（函数保留在
    #   compile 子模块，供调试/1D 退路）。
    'eval_panel',
    # ── 造树与采样（D7 偏离后采样落 v4；MCTS v3 复用）──
    #   [调整] 2026-10-21：`make_call` 零生产消费（引擎走 SampleSpace.build_call）
    #   ⇒ 出契约面，函数保留在 registry 子模块。
    'make_var', 'make_const', 'SampleSpace', 'slot_const',
    # ── 范围事实（无采样：arity/slots/siblings/check/violations）──
    'ScopeFacts',
    # ── 门面 ──
    #   [调整] 2026-10-21：`compact_grammar`（LLM 语法出口）零生产消费 ⇒ 出契约面。
    'Expression',
)

# ── 公共扩展面（给人用，不是引擎依赖）────────────────────────────────────
# [新增] 2026-10-21：注册 API 与"引擎消费面"分开列。六个名字零生产消费，但
#   它们是**外部用户注册自定义原语/宏/变量**的入口，属对外能力而非引擎依赖。
CONTRACT_EXTENSIONS = (
    'register_function', 'register_macro', 'register_variable',
    'unregister_function', 'unregister_macro', 'unregister_variable',
)

CONTRACT_DECLS = (
    # ── 注册表事实查询 ──
    'is_valid_variable',
    # ── IR 数据类型（消费者 isinstance 分发）──
    'Node', 'Var', 'Const', 'Call', 'Hole',
    # ── 算子名词汇（归约算子的内部名；造树侧必须知道名字与元数）──
    'BINOP_NAMES', 'UNARY_NAMES', 'CMP_NAMES', 'BOOL_NAMES', 'IF_NAME',
    'COMMUTATIVE_OPS',
    # ── 错误族（单一基类 + 范围错误；三个子类降级为 errors 子模块）──
    'DSLError', 'ScopeError',
)

__all__ = list(CONTRACT_CALLS) + list(CONTRACT_EXTENSIONS) + list(CONTRACT_DECLS)
