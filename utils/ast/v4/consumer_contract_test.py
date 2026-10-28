# -*- coding: utf-8 -*-
"""
utils/ast/v4/consumer_contract_test.py — 双向契约登记（consumer-driven contract）
=============================================================================
[新增] 2026-10-28 双向契约（用户拍板 1 项）。背景与判据：

现行 `regression_test.py::test_contract_face_frozen` 是**单向**承诺 —— v4 单方面
冻结 42→41 名出口，消费端被动信任。它守不住两件事：

  ① **形状层**：契约面冻结的是"名字集合"，不是"节点字段形状"。消费端对
     `Var.name / Const.value / Call.name / Call.args` 有 55 处裸访问
     （gp/v53 13+8+14、mcts/v3 9+8+13），v4 改一个字段名时三表守卫全绿、
     消费端静默崩。
  ② **消费端越界**：消费端可以悄悄多 import 一个名字（尤其从
     `utils.ast.v4.ir` 子模块直取），单向冻结看不见。

本文件把承诺升级为**双向**：每个消费端登记自己的 (名字集, 内部依赖白名单)，
v4 用测试保证"你已经在用的东西不会坏"。两个断言方向互补 ——

  · 登记 ⊆ 契约面    → v4 不得单方面删名（改名字 / 收窄即红）
  · 实际 ⊆ 登记      → 消费端不得擅自扩大依赖（新增 import 即红）

登记表比实际宽是允许的（等于"预留要求 v4 保证"）；实际比登记宽必红。

登记范围（用户拍板：含 search 适配层）：gp/v53、mcts/v3、factor/v61、utils/search。

[口径] 扫描排除 `*regression*` 与 `test_*`（测试本身不算消费端）；函数体内
的延迟 import 也会被计入（AST 全量走，不做作用域过滤）——延迟 import 同样是
对外部名字的依赖，不能因为写在函数里就漏掉。
"""
from __future__ import annotations

import ast
import dataclasses
import importlib
from pathlib import Path

import utils.ast.v4 as v4

#: ft2 仓库根（本文件位于 ft2/utils/ast/v4/ ⇒ parents[3]）
FT2_ROOT = Path(__file__).resolve().parents[3]

#: 各消费端的契约登记。`names` = 从 `utils.ast.v4` 顶层取的名字；
#: `internal_ir` = 显式允许从 `utils.ast.v4.ir` 子模块直取的名字（内部实现依赖，
#: 不享受契约稳定承诺）。新增任何一项都必须先改这里 —— 这就是"登记"的意义。
CONSUMERS = {
    'gp/v53': {
        'path': 'utils/gp/v53',
        'names': {
            'BINOP_NAMES', 'BOOL_NAMES', 'CMP_NAMES', 'Call', 'Const',
            'IF_NAME', 'Node', 'OPERATORS', 'ScopeFacts', 'UNARY_NAMES',
            'Var', 'const_data_sites', 'depth', 'expr_str', 'get',
            'is_valid_variable', 'make_const', 'make_var', 'node_count',
            'parse_expression', 'replace', 'simplify', 'sites', 'walk',
        },
        'internal_ir': set(),
    },
    'mcts/v3': {
        'path': 'utils/mcts/v3',
        'names': {
            'BOOL_NAMES', 'Call', 'Const', 'IF_NAME', 'Node', 'ScopeFacts',
            'Var', 'const_data_sites', 'depth', 'expr_str', 'get',
            'make_var', 'node_count', 'param_sites', 'parse_expression',
            'replace', 'simplify', 'sites', 'walk',
        },
        # [调整] 2026-10-28：Hole 出契约面（零真实消费，按 R-d 降内部类型），
        #   本端改为显式内部依赖。骨架启用时随 mask 一并回契约面。
        'internal_ir': {'Hole'},
    },
    'factor/v61': {
        'path': 'factor/v61',
        'names': {'Expression', 'eval_panel'},
        'internal_ir': set(),
    },
    'utils/search': {
        'path': 'utils/search',
        'names': {
            'COMMUTATIVE_OPS', 'Call', 'Const', 'Node', 'ScopeError',
            'ScopeFacts', 'Slot', 'Var', 'const_semantic_token', 'depth',
            'expand_macro', 'is_valid_variable', 'make_const', 'make_var',
            'parse_expression', 'py_scalar',
        },
        'internal_ir': {'Hole'},
    },
}

#: IR 节点字段形状冻结（[新增] 2026-10-28 形状层守卫）。
#: 为什么在这里而不是 `ir.py`：形状是"消费端可观察的事实"，守卫属于契约层；
#: 且 Hole 虽已出契约面，仍被 mcts/v3 骨架内部依赖 ⇒ 一并冻结，防止改字段时
#: 内部消费端静默崩。
IR_NODE_FIELDS = {
    'Var': ('name',),
    'Const': ('value',),
    'Call': ('name', 'args'),
    'Hole': ('hint',),
}


def _scan_imports(rel_path: str) -> tuple:
    """扫一个消费端目录，返回 (顶层 v4 名字集, 内部 ir 名字集)。"""
    top, internal = set(), set()
    for p in (FT2_ROOT / rel_path).rglob('*.py'):
        name = p.name
        if 'regression' in name or name.startswith('test_'):
            continue
        try:
            tree = ast.parse(p.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if not isinstance(n, ast.ImportFrom):
                continue
            if n.module == 'utils.ast.v4':
                top |= {a.name for a in n.names}
            elif n.module == 'utils.ast.v4.ir':
                internal |= {a.name for a in n.names}
    return top, internal


def test_registered_names_on_contract_face():
    """方向一：登记 ⊆ 契约面 —— v4 删名/改名/收窄即红。

    这是双向契约里"v4 对你的承诺"。任一登记名不在契约面 ⇒ 要么 v4 单方面
    破坏了承诺，要么登记表已腐烂（消费端早就不需要它）。
    """
    face = set(v4.__all__)
    for label, spec in CONSUMERS.items():
        missing = sorted(set(spec['names']) - face)
        assert not missing, (
            f'{label} 登记的 {missing} 已不在契约面 —— '
            f'v4 单方面删名（违诺）或登记表腐烂（应删除该条）')


def test_actual_imports_within_registration():
    """方向二：实际 ⊆ 登记 —— 消费端擅自扩大依赖即红。

    两条防线：
      · 顶层多 import 的名字未登记 ⇒ 消费端正在把 v4 拖向"缺什么加什么"
        （历史膨胀史 69→48→42 的成因）。
      · 从 `utils.ast.v4.ir` 直取的名字不在 `internal_ir` ⇒ 内部实现泄漏。
        `internal_ir` 是白名单，不是推荐做法。
    """
    for label, spec in CONSUMERS.items():
        top, internal = _scan_imports(spec['path'])
        extra = sorted(top - set(spec['names']))
        leak = sorted(internal - set(spec['internal_ir']))
        assert not extra, (
            f'{label} 新增顶层 import {extra} 未登记 —— '
            f'先确认是否真要消费，再更新 CONSUMERS 登记表')
        assert not leak, (
            f'{label} 从 utils.ast.v4.ir 直取 {leak} 未登记 —— '
            f'内部实现不是契约，应改走顶层或显式加入 internal_ir')


def test_registered_names_resolvable():
    """登记名必须能从顶层解析（防拼写错误混入登记表）。"""
    for label, spec in CONSUMERS.items():
        for n in sorted(spec['names']):
            assert hasattr(v4, n), f'{label} 登记名 {n!r} 无法从顶层解析'


def test_ir_node_shape_frozen():
    """形状层守卫：四个 IR 节点的 dataclass 字段集必须与登记一致。

    为什么需要：消费端对 `.name / .args / .value / .hint` 有 55 处裸访问，
    而 `test_contract_face_frozen` 只冻结名字、看不见字段。此处把形状也纳入
    "增删皆红"—— 改字段名 / 加字段 / 删字段都必须先改本表，从而强制作者
    检查全部消费端。
    """
    ir = importlib.import_module('utils.ast.v4.ir')
    for cls_name, expected in IR_NODE_FIELDS.items():
        cls = getattr(ir, cls_name)
        actual = tuple(f.name for f in dataclasses.fields(cls))
        assert actual == expected, (
            f'IR 节点 {cls_name} 字段形状变了：{actual} != {expected} —— '
            f'消费端有直接字段访问，改形状须同步全部消费端')