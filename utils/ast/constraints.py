"""
utils/ast/constraints.py — 分级约束系统（版本无关的树合法性检查）
=============================================================================

定位:
  对 Python ast.Expression 树做"合法性判断"，与 surgery.py（对树"改"）互补：
    - surgery.py      : 结构手术 —— 怎么改一棵树（子树替换/化简/签名）
    - constraints.py  : 分级约束 —— 一棵树是否合法（过滤强度可调）

设计（对齐 logging 级别语义）:
  约束级别 NONE < SYNTAX < SEMANTIC < TYPED < STRICT，运行时可切换，
  决定哪些约束器生效。低级别硬拒绝（数学确定非法），高级别软惩罚
  （特殊表达仍可进池，仅降权）——"探索自由、验证严格"哲学固化成一个旋钮。

级别定义:
  NONE     = 0    无约束：纯自由搜索（离线探索，最大化特殊表达空间）
  SYNTAX   = 10   语法层：函数白名单 / arity / 参数池（只剪数学确定非法）
  SEMANTIC = 20   语义层：恒等冗余 / 深度 / 嵌套 / 变量（剪真冗余）
  TYPED    = 30   类型层：vector/scalar 签名匹配（可选，谨慎——签名数据源注入）
  STRICT   = 40   金融语义层：领域规则（默认不启用——会剪掉特殊表达）

归属原则:
  约束器纯逻辑版本无关（只依赖 AST 结构），放本文件；
  依赖注册表的（TypeConstraint 的类型签名）通过 get_spec 注入，不内置 import v2。

范围语义（[新增] 2026-09-14，契约7 — 见 utils/search/规范架构.md §8）:
  本文件同时承载"搜索边界的声明与解析"（文件末尾「范围语义」段）：
    PrimitiveScope / CategoryScope / ScopeSpec / ResolvedScope
    + resolve_scope / describe_scope / flatten_functions / to_syntax_constraint
  与分级约束的分工：
    - 分级约束（ConstraintManager）：对**已生成的树**判合法性（事后过滤）
    - 范围语义（ScopeSpec）：定义**候选空间**本身（事前）+ 产白名单供验证侧兜底
  三条不变量：① 判定只依赖注册表（注册表可注入）② 冲突不静默（报错而非回退）
  ③ 范围可验证（describe_scope 报告生效范围与频率核验）。

与 surgery.py 的关系（改/判分离，零依赖）:
  - constraints.py  : 对树"判"——合法性检查（被动过滤）
  - surgery.py      : 对树"改"——子树替换/化简/签名（主动优化）
  同一模式（如 x-x→0）surgery 化简、constraints 拒绝，二者不冲突：
  约定"先简化后验证"——演化中先 _simplify_ast 去掉冗余，再交给本约束系统判断。

  **独立性约定（2026-08-09 用户确认）**:
  - 本文件与 surgery.py **零依赖、互不 import**，功能完全独立
  - 配合仅发生在应用编排层（GP/MCTS 引擎按"先改后判"顺序串联），模块内部不感知对方
  - 本文件的深度计算（_compute_depth）与 surgery._ast_depth 各自独立实现、不跨模块复用，
    保持"判"与"改"两套工具各自完备

参数命名约定（本文件与 surgery.py 统一遵循，2026-08-09）:
  tree          = 完整表达式树（ast.Expression）
  node          = 任意 AST 节点（子树）
  old_node / new_node = 替换操作的旧/新子树
  parent        = 定位用的父节点
  a / b         = 比较操作的两个操作数（Python 惯例）
  各函数参数名自描述语义，独立纯函数不依赖跨函数命名贯通。

[新增] 2026-08-08 从 utils/mcts/v1,v2/constraints.py 提升 + 分级调度封装。
  设计决策见 2026-08-08 讨论：放弃"生成时强类型硬约束"，改为可配置分级约束；
  高级别约束默认软惩罚，避免剪掉意外 alpha（如 ts_cov(SHARE, ts_max(HIGH,38),3)）。
"""

import ast as ast_module
from dataclasses import dataclass, field
from enum import IntEnum
from typing import (Any, Callable, Dict, FrozenSet, Iterable, Iterator, List,
                    Mapping, Optional, Sequence, Set, Tuple)


# ============================================================
# 约束级别
# ============================================================

class ConstraintLevel(IntEnum):
    """约束过滤级别（对齐 logging 级别语义：越高过滤越严）"""
    NONE = 0      # 无约束：纯自由搜索
    SYNTAX = 10   # 语法层：白名单 / arity / 参数池
    SEMANTIC = 20 # 语义层：恒等冗余 / 深度 / 嵌套
    TYPED = 30    # 类型层：vector/scalar 签名匹配
    STRICT = 40   # 金融语义层（默认不启用）


# [优化] 2026-08-09 缓存级别迭代顺序，避免 check/active_constraints 每次调用
# 重复 sorted(ConstraintLevel)。枚举定义即升序，sorted 保证与定义一致。
_ACTIVE_LEVELS: Tuple[ConstraintLevel, ...] = tuple(sorted(ConstraintLevel))


# ============================================================
# 公共工具
# ============================================================

def _get_func_name(call_node: ast_module.Call) -> Optional[str]:
    """从 Call 节点提取函数名（兼容 Name / Attribute 两种调用形式）

    [重构] 2026-08-09 从 SyntaxConstraint / SemanticConstraint 各自私有的
    _get_func_name 提取为模块级函数，消除两处重复实现。
    """
    if isinstance(call_node.func, ast_module.Name):
        return call_node.func.id
    if isinstance(call_node.func, ast_module.Attribute):
        return call_node.func.attr
    return None


# ============================================================
# 约束器基类
# ============================================================

class BaseConstraint:
    """约束器基类：检查一棵 AST 树是否满足某类约束

    子类需设置 level 并实现 check(tree) -> (bool, reason)。
    reason 为不通过时的简短原因（"" 表示通过）。
    """

    level: ConstraintLevel = ConstraintLevel.SYNTAX
    name: str = 'base'

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        raise NotImplementedError


# ============================================================
# 语法层约束（SYNTAX）—— 从 mcts CFGGrammar 提升，逻辑不变
# ============================================================

class SyntaxConstraint(BaseConstraint):
    """语法层约束：函数白名单（版本无关，函数集外部传入）

    [收敛] 2026-08-08 从 utils/mcts/v1,v2/constraints.py 的 CFGGrammar 提升，
    接口统一为 check(tree) -> (bool, reason)。
    """

    level = ConstraintLevel.SYNTAX
    name = 'syntax'

    def __init__(self, allowed_functions: Optional[Set[str]] = None):
        """
        Args:
          allowed_functions: 允许的函数名集合。
            None = 不限制（仅结构合法）；**空集合 = 禁止一切函数调用**（闭集语义）。
        """
        self.allowed_functions = allowed_functions

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        try:
            for node in ast_module.walk(tree):
                if isinstance(node, ast_module.Call):
                    func_name = _get_func_name(node)
                    # [修复] 2026-09-14 原判据 `if func_name and self.allowed_functions:`
                    #   把"空集合"当 falsy 跳过检查 ⇒ 空白名单被静默当成"不限制"（放行一切）。
                    #   这与契约7 §8.8 的"空范围 = 拒绝一切"语义冲突，且属"静默失效"家族。
                    #   改为显式区分 None（不限制）与空集合（禁止一切）。
                    if func_name and self.allowed_functions is not None:
                        if func_name not in self.allowed_functions:
                            return False, f"函数 '{func_name}' 不在允许列表中"
            return True, ""
        except Exception as e:
            return False, f"AST 遍历异常: {e}"

    def with_allowed_functions(self, func_set: Set[str]) -> 'SyntaxConstraint':
        """返回使用指定函数白名单的新实例"""
        return SyntaxConstraint(allowed_functions=func_set)


# ============================================================
# 语义层约束（SEMANTIC）—— 从 mcts SemanticValidator 提升，逻辑不变
# ============================================================

# 已知冗余嵌套模式（同函数套同函数无意义）
_REDUNDANT_NESTING: Set[str] = {
    'cs_rank',     # 排名套排名无意义
    'abs',         # abs(abs(x)) = abs(x)
    'sign',        # sign(sign(x)) = sign(x)
    'log',         # log(log(x)) 高度冗余
}


class SemanticConstraint(BaseConstraint):
    """语义层约束：剪掉"数学上确定无意义"的表达

    检查项:
      1. AST 深度上限（max_depth）
      2. 至少包含 1 个数据变量（非纯常数）
      3. 无恒等变换冗余（x+0 / x*1 / x-x / x/x）
      4. 无冗余函数嵌套（cs_rank(cs_rank)、abs(abs)）

    [收敛] 2026-08-08 从 utils/mcts/v1,v2/constraints.py 的 SemanticValidator 提升，
    接口统一为 check(tree) -> (bool, reason)。
    """

    level = ConstraintLevel.SEMANTIC
    name = 'semantic'

    def __init__(self, max_depth: int = 6, min_variables: int = 1):
        self.max_depth = max_depth
        self.min_variables = min_variables

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        depth = self._compute_depth(tree)
        if depth > self.max_depth:
            return False, f"AST 深度 {depth} > {self.max_depth}"
        var_count = self._count_variables(tree)
        if var_count < self.min_variables:
            return False, f"数据变量数 {var_count} < {self.min_variables}"
        id_ok, id_reason = self._check_identity(tree)
        if not id_ok:
            return False, id_reason
        nest_ok, nest_reason = self._check_redundant_nesting(tree)
        if not nest_ok:
            return False, nest_reason
        return True, ""

    def _compute_depth(self, node: ast_module.AST, current_depth: int = 0) -> int:
        """计算 AST 最大深度（接受任意子节点；与 surgery._ast_depth 语义互补）

        [标注] 2026-08-09 补充类型标注；与 surgery.py 的 _ast_depth 是两处独立实现
        （本方法接受任意 node，_ast_depth 处理 tree.body），保持自包含不跨模块依赖。
        """
        max_d = current_depth
        for child in ast_module.iter_child_nodes(node):
            child_d = self._compute_depth(child, current_depth + 1)
            max_d = max(max_d, child_d)
        return max_d

    def _count_variables(self, node: ast_module.AST) -> int:
        """统计 AST 中引用的数据变量数（去重，排除 Python 内置名）"""
        variables: Set[str] = set()

        class VarCollector(ast_module.NodeVisitor):
            def visit_Name(self, n):
                if n.id not in ('True', 'False', 'None', 'math'):
                    variables.add(n.id)

        VarCollector().visit(node)
        return len(variables)

    def _check_identity(self, tree: ast_module.AST) -> Tuple[bool, str]:
        for node in ast_module.walk(tree):
            if isinstance(node, ast_module.BinOp):
                left_str = ast_module.dump(node.left, annotate_fields=False)
                right_str = ast_module.dump(node.right, annotate_fields=False)
                if left_str == right_str:
                    if isinstance(node.op, ast_module.Sub):
                        return False, "冗余: x - x (恒为 0)"
                    if isinstance(node.op, ast_module.Div):
                        return False, "冗余: x / x (恒为 1)"
            if isinstance(node, ast_module.BinOp):
                if isinstance(node.op, (ast_module.Add, ast_module.Sub)):
                    if self._is_constant(node.left, 0):
                        return False, "冗余: 0 ± x"
                    if isinstance(node.op, ast_module.Add) and self._is_constant(node.right, 0):
                        return False, "冗余: x + 0"
                    if isinstance(node.op, ast_module.Sub) and self._is_constant(node.right, 0):
                        return False, "冗余: x - 0"
                if isinstance(node.op, ast_module.Mult):
                    if self._is_constant(node.left, 1) or self._is_constant(node.right, 1):
                        return False, "冗余: x * 1"
                if isinstance(node.op, ast_module.Div):
                    if self._is_constant(node.right, 1):
                        return False, "冗余: x / 1"
        return True, ""

    def _check_redundant_nesting(self, tree: ast_module.AST) -> Tuple[bool, str]:
        for node in ast_module.walk(tree):
            if isinstance(node, ast_module.Call):
                func_name = _get_func_name(node)
                if func_name is None:
                    continue
                if func_name in _REDUNDANT_NESTING:
                    for arg in node.args:
                        if isinstance(arg, ast_module.Call):
                            inner_name = _get_func_name(arg)
                            if inner_name == func_name:
                                return False, f"冗余嵌套: {func_name}({func_name}(...))"
        return True, ""

    @staticmethod
    def _is_constant(node: ast_module.AST, value) -> bool:
        if isinstance(node, ast_module.Constant):
            return node.value == value
        if isinstance(node, ast_module.UnaryOp) and isinstance(node.op, ast_module.USub):
            if isinstance(node.operand, ast_module.Constant):
                return -node.operand.value == value
        return False


# ============================================================
# 类型层约束（TYPED）—— 签名数据源注入，版本无关
# ============================================================

class TypeConstraint(BaseConstraint):
    """类型层约束：参数个数（arity）+ 参数类型（vector/scalar/boolean）

    版本无关设计:
      - 判断逻辑只依赖 AST 结构
      - 签名数据源 get_spec(func_name) -> spec 由应用侧注入
        （通常传 utils.ast.v2.registry.FUNC_REGISTRY.get；None 表示未启用类型检查）

    检查逻辑（两级）:
      1. arity（确定性）: Call 参数个数 == data_args + 窗口参数数（param_pool 推导）
      2. 类型（签名就绪时）: 若 spec 提供 input_types，逐参数匹配

    [新增] 2026-08-08 类型层约束框架。默认 soft（应用侧决定硬/软）。
    """

    level = ConstraintLevel.TYPED
    name = 'typed'

    def __init__(self, get_spec: Optional[Callable] = None):
        """
        Args:
          get_spec: func_name(str) -> spec，提供函数规格（data_args/param_pool/input_types）。
                    None 时 arity 检查跳过（约束退化为空操作）。
        """
        self._get_spec = get_spec

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        if self._get_spec is None:
            return True, ""
        for node in ast_module.walk(tree):
            if not (isinstance(node, ast_module.Call) and isinstance(node.func, ast_module.Name)):
                continue
            spec = self._get_spec(node.func.id.lower())
            if spec is None:
                continue
            # 1. arity 检查：参数个数 == data_args + 窗口参数数
            n_data = getattr(spec, 'data_args', None)
            n_window = self._n_window(spec)
            if n_data is not None and len(node.args) != n_data + n_window:
                return False, (f"参数个数不符: {node.func.id}({len(node.args)} 个, "
                               f"期望 {n_data}+{n_window})")
            # 2. 类型检查：仅当 spec 提供 input_types 时启用
            input_types = getattr(spec, 'input_types', None)
            if input_types and len(input_types) == len(node.args):
                for i, (arg, want) in enumerate(zip(node.args, input_types)):
                    got = self._infer_type(arg)
                    if want is not None and got is not None and got != want:
                        return False, (f"参数类型不符: {node.func.id} 第{i+1}个参数 "
                                       f"{got} != {want}")
        return True, ""

    @staticmethod
    def _n_window(spec) -> int:
        """推导「数据之外的参数」个数 = n_pool + n_ranges

        [修复] 2026-10-02 P2-30: 原实现**只数 param_pool**，漏算 param_ranges
        （连续参数）。后果是**双向错**:
          - 合法调用被判违规 —— ts_quantile(CLOSE,20,0.5) 报「期望 1+1」
          - 少参调用反而放行 —— ts_quantile(CLOSE,20) 通过校验
        即「静默算错」家族, 且宏与原语对担。

        [重构] 2026-10-02 改调**契约面出口** `spec_param_layout` —— 本文件
        原先自己写了一份等价推导（鸭子取 param_pool + isinstance + 补
        param_ranges），是 astv2升级.md §0.5「9 个解读点」里的 #3。逐条修
        会复发第 6 处，故收敛到此唯一出口。

        **边界合法性**：本文件属**外部功能层**，按「核心边界」不得反向依赖
        ast.v2 **内部件**（`_infer_params` / `_count_pool_args` 是私有名）。
        `spec_param_layout` 是**契约面公共名**，外部层 import 契约面是允许的
        （本文件已消费契约面 5 个名字）。这正是出口必须上契约面的原因。

        覆盖现存 4 个带 param_ranges 的 spec: ts_quantile.p / cs_winsorize.std
        / cs_scale.scale / signed_power.exponent (P2-19 的 cs_quantile.q 补
        声明后自动纳入, 无需再改此处)。
        """
        _n_data, n_pool, n_ranges = _spec_param_layout(spec)
        return n_pool + n_ranges

    def _infer_type(self, node: ast_module.AST) -> Optional[str]:
        """推断节点输出类型（vector/scalar/boolean），None 表示未知（不判错）

        [标注] 2026-08-09 本方法为**启发式推断**，依赖项目命名约定，不可用于严格验证：
          - ast.Constant  → scalar（常数）
          - ast.Name 且全大写 → vector（项目约定全大写=数据列如 CLOSE/AMOUNT；
            注意 PI/EPSILON 这类全大写常量在本项目因子 DSL 中不出现）
          - ast.Call → 查 spec.output_type（有字段才用，宽松处理）
          未知一律返回 None（不判错）——"探索自由"哲学下宁可放行不可误杀。
        """
        if isinstance(node, ast_module.Constant):
            return 'scalar'
        if isinstance(node, ast_module.Name):
            # 启发式：全大写约定 → 数据列 → vector（见 docstring 说明）
            return 'vector' if node.id.isupper() else None
        if isinstance(node, ast_module.Call) and isinstance(node.func, ast_module.Name):
            spec = self._get_spec(node.func.id.lower()) if self._get_spec else None
            if spec is not None and hasattr(spec, 'output_type'):
                return getattr(spec, 'output_type')
            return None  # 无 output_type 字段时宽松处理
        return None


# ============================================================
# 金融语义层约束（STRICT）—— 预留位，默认不启用
# ============================================================

class FinancialSemanticConstraint(BaseConstraint):
    """金融语义约束（STRICT 级别预留位）

    [新增] 2026-08-08 框架预留，默认不启用。
    设计决策（2026-08-08 讨论）: 金融语义规则（必须含特征/窗口一致性/算子领域合理）
    属于"危险约束"——会剪掉特殊表达（如 ts_cov(SHARE, ts_max(HIGH,38),3) 这类
    意外发现的强因子）。如需使用，请在外部定义规则并显式 add 到 STRICT 级别。
    """

    level = ConstraintLevel.STRICT
    name = 'financial_semantic'

    def __init__(self, rules: Optional[List[Callable]] = None):
        """
        Args:
          rules: 规则列表，每条为 callable(tree) -> (bool, reason)。
        """
        self.rules: List[Callable] = list(rules) if rules else []

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        # [优化] 2026-08-09 空规则快速返回（无规则=放行），避免无谓循环
        if not self.rules:
            return True, ""
        for rule in self.rules:
            ok, reason = rule(tree)
            if not ok:
                return False, reason
        return True, ""


# ============================================================
# 约束管理器 —— 按级别调度（对齐 logging logger）
# ============================================================

class ConstraintManager:
    """分级约束调度器

    核心能力（对齐 logging 语义）:
      - add(constraint, level=None): 注册约束器到某级别（默认用约束器自带 level）
      - set_level(level): 运行时切换过滤强度（像 logger.setLevel）
      - check(tree) -> (bool, reason): 只运行 level 及以下的约束器
      - penalty(tree, factor) -> float: 软惩罚系数（通过→1.0，不通过→factor）

    设计:
      - NONE 级别不运行任何约束器（纯自由搜索）
      - 低级别（SYNTAX/SEMANTIC）语义上应"硬拒绝"：check 不过 → 不评估
      - 高级别（TYPED/STRICT）语义上应"软惩罚"：penalty 折扣 → 特殊表达仍可进池
      - 硬/软由应用侧按 level 决定（见模块顶部文档示例）

    [新增] 2026-08-08 分级约束调度框架。
    """

    def __init__(self, level: ConstraintLevel = ConstraintLevel.SYNTAX):
        self.level = level
        self._registry: Dict[ConstraintLevel, List[BaseConstraint]] = {}

    def add(self, constraint: BaseConstraint,
            level: Optional[ConstraintLevel] = None) -> 'ConstraintManager':
        """注册约束器到指定级别（默认用约束器自带 level）"""
        lv = level if level is not None else constraint.level
        self._registry.setdefault(lv, []).append(constraint)
        return self

    def remove(self, name: str) -> bool:
        """按名字移除约束器（跨级别扫描）"""
        for lv in list(self._registry.keys()):
            before = len(self._registry[lv])
            self._registry[lv] = [c for c in self._registry[lv] if c.name != name]
            if len(self._registry[lv]) != before:
                if not self._registry[lv]:
                    del self._registry[lv]
                return True
        return False

    def clear(self) -> 'ConstraintManager':
        """清空全部约束器（恢复为无约束状态）"""
        self._registry.clear()
        return self

    def set_level(self, level: ConstraintLevel) -> 'ConstraintManager':
        """运行时切换过滤强度（像 logger.setLevel）"""
        self.level = ConstraintLevel(level)
        return self

    @property
    def level_name(self) -> str:
        return self.level.name

    def _iter_active_levels(self) -> Iterator[ConstraintLevel]:
        """迭代 level 及以下的所有约束级别（跳过 NONE）"""
        for lv in _ACTIVE_LEVELS:
            if lv == ConstraintLevel.NONE:
                continue
            if lv > self.level:
                break
            yield lv

    def check(self, tree: ast_module.AST) -> Tuple[bool, str]:
        """按当前级别运行约束器：level 及以下全部通过才算通过"""
        if self.level == ConstraintLevel.NONE:
            return True, ""
        for lv in self._iter_active_levels():
            for c in self._registry.get(lv, []):
                ok, reason = c.check(tree)
                if not ok:
                    return False, f"[{c.name}] {reason}"
        return True, ""

    def penalty(self, tree: ast_module.AST, factor: float = 0.8) -> float:
        """软惩罚系数：通过 → 1.0；不通过 → factor（供高级别约束降权用）"""
        ok, _ = self.check(tree)
        return 1.0 if ok else factor

    def active_constraints(self) -> List[str]:
        """当前级别生效的约束器名字列表（调试用）"""
        names = []
        for lv in self._iter_active_levels():
            names.extend(c.name for c in self._registry.get(lv, []))
        return names

    def __repr__(self):
        return (f"ConstraintManager(level={self.level.name}, "
                f"constraints={self.active_constraints()})")


# ============================================================
# 默认构建
# ============================================================

def default_manager(
    level: ConstraintLevel = ConstraintLevel.SYNTAX,
    allowed_functions: Optional[Set[str]] = None,
    max_depth: int = 6,
    min_variables: int = 1,
    get_spec: Optional[Callable] = None,
    strict_rules: Optional[List[Callable]] = None,
) -> ConstraintManager:
    """构建带默认约束器的管理器（应用侧可再 add 自定义约束器）

    Args:
      level: 初始级别（默认 SYNTAX）
      allowed_functions: 语法层白名单（None = 不限制）
      max_depth / min_variables: 语义层参数
      get_spec: 类型层签名数据源（None = 不启用类型约束）
      strict_rules: 金融语义层规则（None = 不启用 STRICT）

    示例:
      # 常规搜索：语法层（只剪数学非法）
      cm = default_manager(ConstraintLevel.SYNTAX, allowed_functions=func_set)

      # 收紧：语义层
      cm.set_level(ConstraintLevel.SEMANTIC)

      # 类型层（签名数据源注入后启用）
      from utils.ast.v2 import FUNC_REGISTRY
      cm2 = default_manager(ConstraintLevel.TYPED, get_spec=FUNC_REGISTRY.get)

      # 放风：纯自由搜索
      cm.set_level(ConstraintLevel.NONE)
    """
    cm = ConstraintManager(level)
    if allowed_functions is not None:
        cm.add(SyntaxConstraint(allowed_functions))
    cm.add(SemanticConstraint(max_depth=max_depth, min_variables=min_variables))
    if get_spec is not None:
        cm.add(TypeConstraint(get_spec))
    if strict_rules:
        cm.add(FinancialSemanticConstraint(strict_rules))
    return cm


# ============================================================
# 范围语义（Scope）—— 搜索边界的声明、解析与消费（契约7）
# ============================================================
# [新增] 2026-09-14 契约7（规范全文：utils/search/规范架构.md §8）
#
# 解决的问题：同一件事（"在什么范围内搜索"）各引擎各做一套 —— GP 用一堆分散的
#   权重/白名单字段、MCTS 用集合字段、LLM 用 prompt 清单 ⇒ 范围语义漂移、无法互相
#   校验、接力时边界不连续。（GP v51 实测"四条泄露 + 两处静默"的根因即
#   "范围没有单一事实来源"。）
#
# 结构（两层）：
#   ScopeSpec.categories     分类 → CategoryScope(weight, primitives)
#                              ├ 第一层 weight     : 分类是否进池 / 分类概率
#                              └ 第二层 primitives : 分类内细分原语与权重（None=全等权）
#   ScopeSpec.primitives_flat 扁平式：直接给原语列表（分类由注册表自动归属）
#   ScopeSpec.variables       变量维度（物理约束，触发原则 V）
#   ScopeSpec.blacklist       硬黑名单（诊断类永不进池，优先于任何显式集合）
#
# 契约要点：
#   §8.3 两种声明形态与混用：分层式 / 扁平式 / 按分类分区混用；同分类重复声明报错
#   §8.4 两档同构：概率档（带权重）/ 集合档（省略权重 → 等权），同一结构退化
#   §8.5 原则 V：变量显式声明 = 物理硬边界 → 自动剔除 data_vars 越界的原语；
#                被剔除项若属"用户显式聚焦"则报错（两个显式之间的冲突不静默）
#   §8.6 解析链：两形态归一 → 变量适配 → 黑名单 → 空集校验 → 两级权重归一化
#
# 消费出口（ResolvedScope）：flatten_functions()（集合档）/ primitive_weights（概率档）
#   / to_syntax_constraint()（验证侧白名单）/ describe_scope()（生效范围报告）


class ScopeError(ValueError):
    """范围声明或解析错误（契约7 不变量2：冲突不静默）。

    一次性汇总全部问题（而非遇首个就抛），便于一轮修完配置。
    """


# 不可搜索分类：诊断 / 评价类，永不进池（优先于任何显式集合；契约7 §8.6 ③）
#   依据：诊断层工具（如 granger_f 因果检验）把检验统计量嵌进信号树属语义错配
#   （详见 ft2优化方案.md §P1·GP 实测结论）。
# [重构] 2026-09-14 分类体系换代为 8 场景分类 + diagnostic 隔离。
#   （旧技术分类 ts/ta/math/cs/feature/stat 全部作废，迁移对照见 registry.py 顶部注释）。
_NON_SEARCHABLE_CATEGORIES: FrozenSet[str] = frozenset({'diagnostic'})


# ── 数据模型 ──

@dataclass(frozen=True)
class PrimitiveScope:
    """某维度内细分项的范围（集合档与概率档同构）。

    items   : 显式项 → 相对权重；空 = 该维度全部等权（即集合档）
    default : 未列出项权重；0 = 闭集（定义域，未列出即排除），>0 = 开集（偏置，仅探索期粗筛）
    """

    items: Mapping[str, float] = field(default_factory=dict)
    default: float = 0.0

    def __post_init__(self):
        for name, w in self.items.items():
            if not isinstance(w, (int, float)) or w < 0:
                raise ScopeError(f"权重必须为非负数: {name}={w!r}")
        if self.default < 0:
            raise ScopeError(f"default 必须为非负数: {self.default}")

    @property
    def is_closed(self) -> bool:
        """闭集（定义域语义）：未列出项一律排除。"""
        return self.default <= 0.0

    @property
    def is_empty(self) -> bool:
        return not self.items

    def names(self) -> Tuple[str, ...]:
        return tuple(sorted(self.items))

    def apply_to(self, candidates: Iterable[str]) -> Dict[str, float]:
        """把本 scope 施加到候选集合上 → {命中项: 权重}（闭集下未列出者自然剔除）。"""
        out: Dict[str, float] = {}
        for c in candidates:
            if c in self.items:
                out[c] = float(self.items[c])
            elif self.default > 0:
                out[c] = float(self.default)
        return out


@dataclass(frozen=True)
class CategoryScope:
    """两层结构的最小单元：分类权重 + 该分类内的细分原语范围。

    weight=0 表示该分类不进池；primitives=None 表示该分类**全部原语等权**
    （即"自动适配分类的函数"——分类内不挑原语）。
    """

    weight: float = 1.0
    primitives: Optional[PrimitiveScope] = None

    def __post_init__(self):
        if self.weight < 0:
            raise ScopeError(f"分类权重必须为非负数: {self.weight!r}")


@dataclass
class ScopeSpec:
    """一份跨引擎通用的范围声明（分层式 / 扁平式 / 自定义组 / 混用）。

    [删除] 2026-09-14 shape 字段：GP 形状层已由 `TreeGenConfig.group_weights`
      独立持有，该字段无任何消费者（死字段）。形状预算与函数范围正交，
      本就不该进公共结构（契约7 §8.1：公共层只放"统一"的东西）。

    [新增] 2026-09-14 custom_groups：**用户自定义组**（区别于注册表预置分类）。
      · 预置分类（categories）：键 ∈ VALID_FUNC_CATEGORIES，成员 = 该类全体（自动适配）；
      · 自定义组（custom_groups）：键任意（不得与分类名/函数名撞名），成员**显式列出**、
        可跨分类、**组间可重叠**（同一函数可属多个组，概率天然相加）。
      · 两者在解析链中**同构**（都进入 merged: {组名: {原语: 组内权重}}）——
        "组"就是预算单位，预置分类只是"成员自动填充"的组。
    """

    categories: Mapping[str, CategoryScope] = field(default_factory=dict)
    primitives_flat: Optional[PrimitiveScope] = None
    variables: Optional[PrimitiveScope] = None
    custom_groups: Mapping[str, CategoryScope] = field(default_factory=dict)
    blacklist: FrozenSet[str] = field(default_factory=frozenset)

    # ── 便捷构造 ──

    @classmethod
    def flat(cls, items: Any, *, default: float = 0.0,
             variables: Optional[PrimitiveScope] = None,
             blacklist: Iterable[str] = ()) -> 'ScopeSpec':
        """扁平式：直接给原语列表/字典，分类由注册表自动归属。

        items 可为 PrimitiveScope / {名称: 权重} / [名称, ...]（名字列表视为等权）。
        """
        if isinstance(items, PrimitiveScope):
            ps = items
        elif isinstance(items, Mapping):
            ps = PrimitiveScope(dict(items), default)
        elif isinstance(items, str):
            # [防呆] 误传字符串时按"单个名字"处理——否则会被逐字符展开成多个键
            ps = PrimitiveScope({items: 1.0}, default)
        else:
            ps = PrimitiveScope({str(n): 1.0 for n in items}, default)
        return cls(primitives_flat=ps, variables=variables,
                   blacklist=frozenset(blacklist))

    @classmethod
    def layered(cls, categories: Mapping[str, CategoryScope], *,
                variables: Optional[PrimitiveScope] = None,
                blacklist: Iterable[str] = ()) -> 'ScopeSpec':
        """分层式：分类 → CategoryScope。"""
        return cls(categories=dict(categories), variables=variables,
                   blacklist=frozenset(blacklist))

    @classmethod
    def grouped(cls, groups: Mapping[str, CategoryScope], *,
                variables: Optional[PrimitiveScope] = None,
                blacklist: Iterable[str] = ()) -> 'ScopeSpec':
        """自定义组式：任意命名 → CategoryScope（成员显式、可跨分类、可重叠）。"""
        return cls(custom_groups=dict(groups), variables=variables,
                   blacklist=frozenset(blacklist))


@dataclass(frozen=True)
class ResolvedScope:
    """解析产物（只读）：供各引擎按能力消费。

    by_category       : 分类 → 生效原语（有序，可复现）
    primitive_weights : 分类 → {原语: 归一化权重}
    category_weights  : 分类 → 归一化权重
    variables         : 生效变量集（空 = 未声明，不做变量约束）
    dropped           : 被剔除项 → 原因
    warnings          : 非致命提示
    """

    by_category: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    primitive_weights: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    category_weights: Mapping[str, float] = field(default_factory=dict)
    variables: Tuple[str, ...] = ()
    dropped: Mapping[str, str] = field(default_factory=dict)
    warnings: Tuple[str, ...] = ()

    def __len__(self) -> int:
        """生效原语数（**去重**——组间重叠时同一函数计一次，见 flatten_functions）。"""
        return len(self.flatten_functions())

    def flatten_functions(self) -> Tuple[str, ...]:
        """集合档出口：全部生效原语（有序**去重**）——MCTS / LLM 等只需"能/不能"的引擎消费。

        [说明] 2026-09-14 自定义组引入"组间重叠"（同一函数可属多组，概率相加）：
          · by_category 保留各组的重叠成员（概率相加的载体，供 GP 两级采样）；
          · 集合档只关心"能/不能" ⇒ 去重（避免下游 set/白名单/LLM 清单被重复项干扰），
            顺序 = 组名字典序 + 组内原语字典序（可复现）。
        """
        seen: Dict[str, None] = {}
        for cat in sorted(self.by_category):
            for f in self.by_category[cat]:
                seen.setdefault(f, None)
        return tuple(seen)

    def to_syntax_constraint(self) -> 'SyntaxConstraint':
        """验证侧出口（契约7 §8.8 双道闸）：白名单约束，可直接注入 constraint_manager。

        [语义] 非空范围 → 只允许这些原语；空范围 → 拒绝一切函数（配合 SyntaxConstraint
        的 None/空集区分，见其 check 实现）。正常路径下 resolve_scope 已对空集报错。
        """
        return SyntaxConstraint(set(self.flatten_functions()))

    def expected_frequency(self, name: str) -> Optional[float]:
        """某原语的边际概率 = **Σ_组** [组权重 × 组内归一化权重]（每位置抽样的期望）。

        [修复] 2026-09-14：原实现"返回首个匹配组"——在**组间重叠**（自定义组特性）
          下会漏算：同一函数属多组时，各组的贡献应**相加**。改为全组累加。
        """
        total = 0.0
        found = False
        for cat, funcs in self.by_category.items():
            if name in funcs:
                total += (self.category_weights.get(cat, 0.0)
                          * self.primitive_weights.get(cat, {}).get(name, 0.0))
                found = True
        return total if found else None

    def summary(self) -> str:
        """一行摘要（供实验日志/报告头）。"""
        var_txt = ','.join(self.variables) if self.variables else '未声明'
        return (f"范围: 变量[{len(self.variables)}]{var_txt} | "
                f"分类[{len(self.category_weights)}]{','.join(sorted(self.category_weights))} | "
                f"原语[{len(self)}] | 剔除[{len(self.dropped)}]")


# ── 解析 ──

def _load_registry_sources():
    """惰性导入注册表事实来源（同层相邻模块，非引擎依赖）。

    [设计] 保持本模块"模块级零引擎依赖"：默认惰性取 v2 注册表，
    也可由调用方通过 resolve_scope 的参数注入其它注册表（测试/多版本并存）。

    [登记] 2026-10-07 用户拍板：**本文件属跨版本共用件，不为某一代引擎改锚**。
      新一代引擎（v3/后续）要按自己的事实源解析范围时，走
      `resolve_scope(..., func_registry=…, func_categories=…, valid_categories=…)`
      的注入缝（该三参数自 2026-09-14 起即为此设计），不得改本函数默认值。
      v2 退役后本默认值再随 U3 一并处置。
    """
    # [收口] 2026-09-29 消费端 import 统一经 utils.ast.v2 顶层（版本边界契约面；
    #   子模块路径属内部实现，未来切下一代只改顶层路径）
    #   [订正 2026-10-06] 原文写"未来切 v3"：现定 v4 为主线（v3 为 parity 锚），
    #   届时切 v4。本行仍取 v2 —— 消费端尚未迁移，v2 冻结口径不变。
    from utils.ast.v2 import (FUNC_REGISTRY, FUNC_CATEGORIES,
                              VALID_FUNC_CATEGORIES)
    return FUNC_REGISTRY, FUNC_CATEGORIES, VALID_FUNC_CATEGORIES


# [新增] 2026-10-02 契约面第 5 个依赖名：读声明的唯一口径
#   （TypeConstraint._n_window 收敛到它，见「核心边界」—— 外部层可 import
#    契约面公共名，不得 import ast.v2 私有名，故出口必须是公共名）
#   惰性导入与 _load_registry_sources 同理由：保持模块级零引擎依赖。
def _spec_param_layout(spec):
    """薄转发：把契约面出口包一层，便于本文件内统一调用点与换版。"""
    from utils.ast.v2 import spec_param_layout
    return spec_param_layout(spec)


def non_searchable_functions() -> FrozenSet[str]:
    """不可搜索（诊断/评价类）原语集合 —— 供引擎侧做兜底过滤。

    [新增] 2026-09-14 契约7 §8.6 ③：隔离不能只靠"默认池不含它"——
    任何**显式白名单路径**也必须排除，否则白名单可绕过隔离
    （GP v51 实测泄露 L2：`func_allowlist={'granger_f'}` 可把诊断类拉进搜索池）。
    """
    _, func_categories, _ = _load_registry_sources()
    out: Set[str] = set()
    for cat in _NON_SEARCHABLE_CATEGORIES:
        out.update(str(f).lower() for f in func_categories.get(cat, ()))
    return frozenset(out)


def resolve_scope(spec: ScopeSpec, *,
                  func_registry: Optional[Mapping[str, Any]] = None,
                  func_categories: Optional[Mapping[str, Sequence[str]]] = None,
                  valid_categories: Optional[Iterable[str]] = None,
                  auto_narrow: bool = False) -> ResolvedScope:
    """解析范围声明 → ResolvedScope（契约7 §8.6 解析链，任一步失败即报错不回退）。

    ① 两形态归一     分层式 + 扁平式 → {分类: {原语: 权重}}（扁平分类权重 = 组内权重和）
    ② 变量闭集适配   剔除 data_vars ⊄ 变量集的原语（原则 V）；显式聚焦项冲突则报错
    ③ 诊断类硬黑名单 不可搜索分类成员 + 用户 blacklist（优先于显式集合）
    ④ 空集校验       任一权重>0 的分类候选为空、或全局为空 → 报错
    ⑤ 分类内归一化   权重 → 归一化分布
    ⑥ 分类间归一化   分类权重 → 归一化分布

    Args:
        spec: 范围声明
        func_registry / func_categories / valid_categories: 事实来源覆盖；
            缺省惰性取 utils.ast.v2.registry（判定只依赖注册表，契约7 不变量1）
        auto_narrow: [新增] 2026-09-14 **自动收窄语义**——声明中的原语项是
            "宽范围候选"而非"用户点名"（合集来自既有函数池的自动过滤）：
              · False（默认）：点名语义 → 与变量声明冲突时报错（两个显式不静默）
              · True：收窄语义 → 与变量声明冲突时静默剔除（记 dropped），
                分类全被剔除则该分类整体退出（不报"候选为空"）
            使用方：`narrow_by_variables()`（MCTS v1/v2 的变量自动适配）。

    Raises:
        ScopeError: 汇总全部问题后一次性抛出
    """
    if func_registry is None or func_categories is None or valid_categories is None:
        _reg, _cats, _valid = _load_registry_sources()
        func_registry = func_registry if func_registry is not None else _reg
        func_categories = func_categories if func_categories is not None else _cats
        valid_categories = valid_categories if valid_categories is not None else _valid
    valid_cats = frozenset(valid_categories)

    errors: List[str] = []
    dropped: Dict[str, str] = {}
    warnings: List[str] = []

    merged: Dict[str, Dict[str, float]] = {}
    explicit: Set[str] = set()        # 用户显式点名的原语（冲突时报错，不静默剔除）
    flat_cats: Set[str] = set()       # 扁平式引入的分类（分类权重取组内权重和）
    cat_weight: Dict[str, float] = {}

    # ── ①a 扁平式归一：原语 → 所属分类（注册表归属唯一）──
    flat = spec.primitives_flat
    if flat is not None and not flat.is_empty:
        for name, w in flat.items.items():
            key = str(name).lower()
            fspec = func_registry.get(key)
            if fspec is None:
                errors.append(f"未注册原语: {name}")
                continue
            # 注册表每个条目都带合法 category（VALID_FUNC_CATEGORIES 校验），此兜底不可达。
            cat = getattr(fspec, 'category', None) or 'math'
            if cat not in valid_cats:
                errors.append(f"原语 {name} 的分类 {cat} 非法（合法: {sorted(valid_cats)}）")
                continue
            merged.setdefault(cat, {})[key] = float(w)
            if not auto_narrow:
                explicit.add(key)
            flat_cats.add(cat)

        # [新增] 2026-09-14 扁平式的**开集**语义：未列出项按 default 参与
        #   （候选 = 可搜索分类的其余成员；诊断类由下方 ③ 黑名单统一剔除）。
        #   闭集（default=0）下不进入此分支——未列出项即"排除"。
        if flat.default > 0:
            listed = {str(k).lower() for k in flat.items}
            for cat in sorted(valid_cats):
                if cat in _NON_SEARCHABLE_CATEGORIES:
                    continue     # 诊断/评价类不参与"未列出项"（否则会被清空成空分类）
                for m in func_categories.get(cat, ()):
                    key = str(m).lower()
                    if key in listed:
                        continue
                    merged.setdefault(cat, {}).setdefault(key, float(flat.default))
                    flat_cats.add(cat)

    # ── ①b 分层式归一 ──
    for cat, cscope in spec.categories.items():
        if cat not in valid_cats:
            errors.append(f"未注册分类: {cat}（合法分类: {sorted(valid_cats)}）")
            continue
        if cat in merged:
            errors.append(f"分类 {cat} 被两种形态同时声明（分层式 + 扁平式），请二选一")
            continue
        if cscope.weight <= 0:
            dropped[f"<分类 {cat}>"] = "分类权重为 0（显式排除）"
            continue
        members = sorted(func_categories.get(cat, ()))
        ps = cscope.primitives
        if ps is None:
            merged[cat] = {m: 1.0 for m in members}   # 全等权（自动适配分类的函数）
        else:
            for name in ps.items:
                key = str(name).lower()
                if func_registry.get(key) is None:
                    errors.append(f"未注册原语: {name}（分类 {cat}）")
                elif key not in members:
                    actual = getattr(func_registry[key], 'category', '?')
                    errors.append(f"原语 {name} 不属于分类 {cat}（实际属于 {actual}）")
                elif not auto_narrow:
                    explicit.add(key)
            merged[cat] = ps.apply_to(members)
        cat_weight[cat] = float(cscope.weight)

    # ── ①c [新增] 2026-09-14 自定义组归一（用户命名，成员显式，可跨分类）──
    #   与预置分类在合并后的解析链中**同构**（都进 merged / cat_weight）：
    #     · 组名任意，但不得与分类名或函数名撞名（显式报错，不静默裁决）；
    #     · 成员显式列出的即全部（点名语义 → 变量冲突报错，同 ①b 的 primitives 档）；
    #     · **组间可重叠**：同一函数属多个组时，各组的 merged 键独立 ⇒ 概率天然相加
    #       （"方向可重叠"是自定义组相对预置分类的核心增量，见最优方案讨论）。
    for gname_raw, gscope in spec.custom_groups.items():
        gname = str(gname_raw)
        if gname in valid_cats:
            errors.append(f"自定义组名 {gname} 与预置分类同名，请改名")
            continue
        if gname in func_registry:
            errors.append(f"自定义组名 {gname} 与函数名冲突，请改名")
            continue
        if gname in merged:
            errors.append(f"组 {gname} 被两种形态同时声明，请二选一")
            continue
        if gscope.weight <= 0:
            dropped[f"<组 {gname}>"] = "组权重为 0（显式排除）"
            continue
        ps = gscope.primitives
        if ps is None or ps.is_empty:
            errors.append(f"自定义组 {gname} 必须显式列出成员"
                          f"（形态: (['rsi', 'cci'], 15)）")
            continue
        bucket: Dict[str, float] = {}
        for name, w in ps.items.items():
            key = str(name).lower()
            if func_registry.get(key) is None:
                errors.append(f"未注册原语: {name}（组 {gname}）")
                continue
            bucket[key] = float(w)
            if not auto_narrow:
                explicit.add(key)
        if bucket:
            merged[gname] = bucket
            cat_weight[gname] = float(gscope.weight)

    # ── ② 原则 V：变量闭集适配（物理约束优先）──
    allowed_vars: Optional[Set[str]] = None
    if spec.variables is not None:
        if spec.variables.is_closed and not spec.variables.is_empty:
            allowed_vars = {str(v).upper() for v in spec.variables.items}
        elif not spec.variables.is_closed:
            warnings.append("变量声明为开集（default>0）：不做变量适配，物理边界不闭合"
                            "（建议闭集声明，见契约7 §8.5）")
    if allowed_vars is not None:
        for cat in list(merged):
            had_explicit = any(f in explicit for f in merged[cat])
            for f in list(merged[cat]):
                need = {str(v).upper()
                        for v in (getattr(func_registry[f], 'data_vars', None) or ())}
                missing = sorted(v for v in need if v not in allowed_vars)
                if not missing:
                    continue
                reason = f"需 {','.join(sorted(need))}（缺 {','.join(missing)}）"
                if f in explicit:
                    errors.append(f"显式聚焦的原语 {f} 与变量声明冲突：{reason}")
                    continue
                del merged[cat][f]
                dropped[f] = f"变量适配剔除：{reason}"
            # [新增] 2026-09-14 分类被变量适配整体剔空 → 分类退出（不上报"候选为空"：
            #   该口径留给配置错误；变量适配是物理约束，其净空是合法的"该类不可用"）。
            #   若分类内有显式聚焦项，上面已逐项报错（errors 非空 → 最终 raise）。
            if not merged[cat] and not had_explicit:
                dropped[f"<分类 {cat}>"] = "变量适配后无可用原语（全部与变量声明冲突）"
                del merged[cat]

    # ── ③ 诊断类硬黑名单（优先于任何显式集合）──
    banned: Set[str] = {str(b).lower() for b in spec.blacklist}
    for cat in _NON_SEARCHABLE_CATEGORIES:
        banned.update(str(f).lower() for f in func_categories.get(cat, ()))
    for cat in list(merged):
        for f in list(merged[cat]):
            if f not in banned:
                continue
            if f in explicit:
                errors.append(f"显式聚焦的原语 {f} 属于不可搜索类别（诊断/评价类永不进池）")
                continue
            del merged[cat][f]
            dropped[f] = "黑名单（诊断/评价类永不进池）"

    # ── ④ 空集校验 ──
    for cat in list(merged):
        if not merged[cat]:
            src = '扁平式' if cat in flat_cats else f"weight={cat_weight.get(cat, '?')}"
            errors.append(f"分类 {cat} 的候选为空（来源: {src}）")
    if not any(merged.values()):
        errors.append("范围为空：没有任何可用原语")

    if errors:
        raise ScopeError("范围解析失败（共 %d 项）：\n  - %s"
                         % (len(errors), "\n  - ".join(errors)))

    # ── ⑤ 分类内归一化 ──
    by_category: Dict[str, Tuple[str, ...]] = {}
    prim_weights: Dict[str, Dict[str, float]] = {}
    for cat in sorted(merged):
        funcs = merged[cat]
        if not funcs:
            continue
        total = sum(funcs.values())
        if total <= 0:
            errors.append(f"分类 {cat} 的权重全为 0")
            continue
        names = tuple(sorted(funcs))
        by_category[cat] = names
        prim_weights[cat] = {f: funcs[f] / total for f in names}
    if errors:
        raise ScopeError("范围归一化失败：\n  - " + "\n  - ".join(errors))

    # ── ⑥ 分类间归一化（扁平来源的分类权重 = 组内权重之和，契约7 §8.3 规则2）──
    raw_cat: Dict[str, float] = {}
    for cat in by_category:
        raw_cat[cat] = (sum(merged[cat].values()) if cat in flat_cats
                        else cat_weight.get(cat, 1.0))
    total_cat = sum(raw_cat.values())
    cat_weights = ({c: w / total_cat for c, w in raw_cat.items()}
                   if total_cat > 0 else {c: 0.0 for c in raw_cat})

    return ResolvedScope(
        by_category=by_category,
        primitive_weights=prim_weights,
        category_weights=cat_weights,
        variables=tuple(sorted(allowed_vars)) if allowed_vars is not None else (),
        dropped=dropped,
        warnings=tuple(warnings),
    )


# ── 平铺字段声明（跨引擎公共语法，契约7 §8.3）──

def _as_weight_map(obj: Any, *, where: str, errors: List[str]) -> Dict[str, float]:
    """dict / set / list → {名字: 权重}（两档同构：dict 给权重，set/list 等权 1.0）。"""
    if obj is None:
        return {}
    if isinstance(obj, Mapping):
        out: Dict[str, float] = {}
        for k, v in obj.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(
                    f"{where}: 权重必须为数字（集合档请整项用 set/list）: {k}={v!r}")
                continue
            out[str(k)] = float(v)
        return out
    if isinstance(obj, str):
        return {obj: 1.0}
    if isinstance(obj, (set, frozenset, list, tuple)):
        return {str(k): 1.0 for k in obj}
    errors.append(f"{where}: 不支持的形态 {type(obj).__name__}（要求 dict / set / list）")
    return {}


def variables_scope(obj: Any) -> Optional[PrimitiveScope]:
    """变量声明归一化（set/list/dict/PrimitiveScope → 闭集 PrimitiveScope）。

    [语义] 变量声明 = 物理硬边界（契约7 §8.5 原则 V）：未列出 = 不可用；
    变量名统一大写并校验注册表（未注册变量 → 报错，不静默）。
    """
    if obj is None:
        return None
    if isinstance(obj, PrimitiveScope):
        return obj
    errors: List[str] = []
    m = _as_weight_map(obj, where='variables', errors=errors)
    if not m:
        if errors:
            raise ScopeError("；".join(errors))
        return None
    out = PrimitiveScope({k.upper(): w for k, w in m.items()})
    from utils.ast.v2 import is_valid_variable
    bad = sorted(v for v in out.items if not is_valid_variable(str(v)))
    if bad:
        errors.append(f"未注册变量: {bad}（variables 声明）")
    if errors:
        raise ScopeError("；".join(errors))
    return out


def fields_to_scope_spec(*, category_weights: Any = None, func_weights: Any = None,
                         variables: Any = None,
                         blacklist: Iterable[str] = ()) -> ScopeSpec:
    """平铺字段 → ScopeSpec（契约7 §8.3 公共声明语法，GP/MCTS 同构消费）。

    两个字段的分工（"按分类给权重、按细分给权重"）：
      category_weights : 分类间比例      {'volatility': 20} / {'volatility'}（集合档）
      func_weights     : 分类内细分比例  {'volatility': {'natr': 3, 'atr': 1}}  分层
                                        {'natr': 3, 'atr': 1}                  扁平（自动归属）
                                        {'natr', 'atr'}                        扁平集合档
      variables        : 变量闭集        {'HIGH', 'LOW'} / ['HIGH'] / {'HIGH': 1.0}

    [分类名表] 8 个场景分类（2026-09-14 起，旧技术分类名已作废）：
      trend / momentum / volatility / location / relation / stats / math
      / cross_section（详见 utils/ast/v2/registry.py 顶部注释与迁移对照）

    [与 weights_to_scope_spec 的关系] 本函数是"分字段"写法（历史主入口，
      继续支持）；`weights_to_scope_spec` 是统一超集（支持自定义组与混写）。

    规则（与 resolve_scope 配套，任一步失败即报错不回退）：
      · **显式声明才使用**：未列出的分类 = 0；某分类给了细分 → 该类只用列出的原语
      · 分类层与细分层同时给：分类间比例以 category_weights 为准（func_weights
        的分类必须 ⊆ category_weights，否则报错——两个显式之间不静默裁决）
      · 只给 func_weights：分类权重 = 组内权重和（扁平式语义）
      · 全空 → 返回空 ScopeSpec（调用方决定是否回退默认池）
    """
    registry, _func_categories, valid_categories = _load_registry_sources()
    valid_cats = frozenset(valid_categories)
    errors: List[str] = []

    # ── ① 分类层 ──
    cat_w = _as_weight_map(category_weights, where='category_weights', errors=errors)
    for c in list(cat_w):
        if c not in valid_cats:
            errors.append(f"未注册分类: {c}（category_weights；合法: {sorted(valid_cats)}）")
            del cat_w[c]
        elif cat_w[c] < 0:
            errors.append(f"分类权重必须为非负数: {c}={cat_w[c]}")

    # ── ② 细分层（分层 + 扁平自动合并到 {分类: {原语: 权重}}）──
    prim: Dict[str, Dict[str, float]] = {}
    if func_weights is not None:
        if isinstance(func_weights, Mapping):
            items = list(func_weights.items())
        else:                       # set/list = 扁平集合档
            items = [(k, 1.0) for k in func_weights]
        for key, val in items:
            k = str(key)
            if k in valid_cats:
                # 分层：内层必须是 dict/set/list（类内原语）
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    errors.append(
                        f"func_weights['{k}'] 是数字 {val!r}：分类权重请写进 "
                        f"category_weights，类内原语请用 dict/set 声明")
                    continue
                inner = _as_weight_map(val, where=f"func_weights['{k}']", errors=errors)
                bucket = prim.setdefault(k, {})
                for fname, w in inner.items():
                    fl = fname.lower()
                    if fl in bucket:
                        errors.append(f"原语 {fname} 在 func_weights 中重复声明（分类 {k}）")
                    bucket[fl] = w
            else:
                # 扁平：值必须是数字（或集合档 1.0）
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    errors.append(f"未注册分类: {k}（func_weights；合法: {sorted(valid_cats)}）")
                    continue
                fspec = registry.get(k.lower())
                if fspec is None:
                    errors.append(f"未注册原语: {k}（func_weights；请检查拼写）")
                    continue
                cat = getattr(fspec, 'category', None) or 'math'  # 兜底同 ①a 注释
                if cat not in valid_cats:
                    errors.append(f"原语 {k} 的分类 {cat} 非法")
                    continue
                bucket = prim.setdefault(cat, {})
                if k.lower() in bucket:
                    errors.append(f"原语 {k} 在 func_weights 中重复声明")
                bucket[k.lower()] = float(val)

    # ── ③ 合并：分类权重来源（显式分类层优先；否则组内权重和）──
    categories: Dict[str, CategoryScope] = {}
    if cat_w:
        for c in prim:
            if c not in cat_w:
                errors.append(
                    f"func_weights 含分类 {c}，但 category_weights 未声明它"
                    f"——请补上该分类权重，或把它从 func_weights 移除")
        for c, w in cat_w.items():
            ps = PrimitiveScope(prim[c]) if prim.get(c) else None
            categories[c] = CategoryScope(weight=w, primitives=ps)
    else:
        for c, fmap in prim.items():
            categories[c] = CategoryScope(weight=sum(fmap.values()),
                                          primitives=PrimitiveScope(fmap))

    # ── ④ 变量归一 + 注册校验（与前三步共用一轮错误汇总；唯一实现在 variables_scope）──
    var_scope: Optional[PrimitiveScope] = None
    if isinstance(variables, PrimitiveScope):
        var_scope = variables
    elif variables is not None:
        try:
            var_scope = variables_scope(variables)
        except ScopeError as e:
            errors.append(str(e))

    if errors:
        raise ScopeError("范围声明失败（共 %d 项）：\n  - %s"
                         % (len(errors), "\n  - ".join(errors)))
    return ScopeSpec(categories=categories, variables=var_scope,
                     blacklist=frozenset(blacklist))


def weights_to_scope_spec(groups: Any, *,
                          variables: Any = None,
                          blacklist: Iterable[str] = ()) -> ScopeSpec:
    """统一组语法 → ScopeSpec（2026-09-14 最优方案：单一入口、单位自由）。

    一份声明同时覆盖四种粒度——**组 = 预算单位**，预置分类只是"成员自动填充"的组：

      weights={
          'trend': 30,                                      # 预置组：整体 30%，组内等权
          'volatility': ({'natr': 3, 'atr': 1}, 20),         # 预置组 + 组内精调（3:1）
          'reversal_pack': (['rsi', 'cci', 'ts_rank'], 15),  # 自定义组：整体 15%，可跨分类
          'natr': 5,                                         # 单函数：直接份额（自动归属分类）
      }

    编译规则（键/值形态判别，全部确定性、无静默歧义）：

      键的形态                     值的形态              编译为
      ──────────────────────────  ────────────────────  ──────────────────────────────
      ∈ 预置分类名（8 场景词）      数字                  组权重；成员 = 该类全体等权
      ∈ 预置分类名                  (成员容器, 数字)      组权重 + 组内权重（成员须属该类）
      ∈ 预置分类名                  成员容器              组权重 = 组内权重和（同扁平语义）
      ∈ 注册函数名                  数字                  单函数份额（自动归属其分类）
      其他名（自定义组）            (成员容器, 数字)      组权重 + 成员（可跨分类）
      diagnostic                   任意                  **报错**（隔离标记不可搜索）
      其他形态                                            **报错**（一次列全）

    [与 fields_to_scope_spec 的关系] 本函数是它的超集——额外支持"自定义组"
      （跨分类、**组间可重叠**：同一函数属多组时概率天然相加）与"单函数份额
      并入组"混写。两者同时使用由调用方报错（TreeGenConfig），不静默裁决。
    """
    registry, _func_categories, valid_categories = _load_registry_sources()
    valid_cats = frozenset(valid_categories) - _NON_SEARCHABLE_CATEGORIES
    errors: List[str] = []

    if not isinstance(groups, Mapping):
        raise ScopeError(
            f"weights 必须为 dict（'名字: 数字' / '名字: (成员, 数字)'），"
            f"实际 {type(groups).__name__}")

    def _is_num(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def _members(obj: Any, where: str) -> PrimitiveScope:
        return PrimitiveScope(_as_weight_map(obj, where=where, errors=errors))

    categories: Dict[str, CategoryScope] = {}
    custom: Dict[str, CategoryScope] = {}
    flat_items: Dict[str, float] = {}

    for key_raw, val in groups.items():
        key = str(key_raw)
        # ── 诊断隔离标记：显式报错（不可搜索）──
        if key in _NON_SEARCHABLE_CATEGORIES:
            errors.append(f"weights['{key}']: 诊断隔离标记不可搜索"
                          f"（诊断工具永不进池，见契约7 §8.6 ③）")
            continue
        # ── ① 预置分类名 ──
        if key in valid_cats:
            if _is_num(val):
                categories[key] = CategoryScope(weight=float(val))
                continue
            if (isinstance(val, tuple) and len(val) == 2 and _is_num(val[1])):
                ps = _members(val[0], where=f"weights['{key}']")
                if ps.is_empty:
                    errors.append(f"weights['{key}'] 成员为空")
                    continue
                categories[key] = CategoryScope(weight=float(val[1]), primitives=ps)
                continue
            if isinstance(val, (Mapping, set, frozenset, list, tuple)):
                ps = _members(val, where=f"weights['{key}']")
                if ps.is_empty:
                    errors.append(f"weights['{key}'] 成员为空")
                    continue
                categories[key] = CategoryScope(weight=sum(ps.items.values()),
                                                primitives=ps)
                continue
            errors.append(f"weights['{key}'] 值形态非法: {val!r}"
                          f"（分类名可给 数字 / 成员容器 / (容器, 数字)）")
            continue
        # ── ② 注册函数名（单函数份额）──
        if registry.get(key.lower()) is not None:
            if _is_num(val):
                flat_items[key.lower()] = float(val)
                continue
            errors.append(f"weights['{key}'] 单函数值必须为数字（份额），"
                          f"实际 {val!r}")
            continue
        # ── ③ 自定义组 ──
        if isinstance(val, tuple) and len(val) == 2 and _is_num(val[1]):
            ps = _members(val[0], where=f"weights['{key}']")
            if ps.is_empty:
                errors.append(f"weights['{key}']（自定义组）成员为空")
                continue
            custom[key] = CategoryScope(weight=float(val[1]), primitives=ps)
            continue
        errors.append(
            f"未注册组/分类/函数: {key}（合法分类: {sorted(valid_cats)}；"
            f"自定义组请用 (成员, 权重) 形态，如 'my_pack': (['rsi', 'cci'], 15)）")

    # 变量归一（与上面共用一轮错误汇总）
    var_scope: Optional[PrimitiveScope] = None
    if variables is not None:
        try:
            var_scope = variables_scope(variables)
        except ScopeError as e:
            errors.append(str(e))

    if errors:
        raise ScopeError("weights 声明失败（共 %d 项）：\n  - %s"
                         % (len(errors), "\n  - ".join(errors)))

    flat = PrimitiveScope(flat_items) if flat_items else None
    return ScopeSpec(categories=categories, custom_groups=custom,
                     primitives_flat=flat, variables=var_scope,
                     blacklist=frozenset(blacklist))


def narrow_by_variables(functions: Iterable[str],
                        variables: Any) -> Tuple[Tuple[str, ...], Dict[str, str]]:
    """按变量闭集收窄既有函数集（集合档引擎用：MCTS v1/v2 的自动适配）。

    [背景] 原实现散落在各引擎（MCTS v1 `_filter_funcs_by_vars`、GP v51
      `_filter_funcs_by_var_scope`）——同一纪律多处实现，全部有过同构缺陷。
      本函数是唯一实现：候选集 = 既有函数集，变量声明 = 闭集边界。

    Returns:
        (保留原语（有序）, 剔除项 → 原因)；变量声明为空 → 原样返回。
    Raises:
        ScopeError: 变量名未注册 / 收窄后为空（不静默）
    """
    funcs = [str(f).lower() for f in functions]
    var_scope = variables_scope(variables)     # 含变量注册校验（唯一实现）
    if var_scope is None or not funcs:
        return tuple(funcs), {}

    spec = ScopeSpec(primitives_flat=PrimitiveScope({f: 1.0 for f in funcs}),
                     variables=var_scope)
    # auto_narrow=True：候选来自"宽范围自动过滤"而非用户点名 → 变量冲突静默剔除
    # （用户点名语义请用 fields_to_scope_spec + resolve_scope 默认档：冲突报错）
    resolved = resolve_scope(spec, auto_narrow=True)
    return resolved.flatten_functions(), dict(resolved.dropped)


def describe_scope(scope: ResolvedScope, *,
                   sampled: Optional[Mapping[str, float]] = None,
                   max_items: int = 8, freq_tol: float = 0.25) -> str:
    """生效范围报告（契约7 §8.9）：分层候选 + 权重 + 剔除项 + 频率核验。

    Args:
        scope   : resolve_scope 的产物
        sampled : 可选 {原语: 实测频率}（由调用方采样统计后传入；本函数保持零引擎依赖）
        max_items: 每处最多展示的条目数（其余折叠为 "+N"）
        freq_tol: 频率核验的相对偏差阈值（超出标 ⚠️）
    """
    lines = [scope.summary()]
    for cat in sorted(scope.by_category):
        funcs = scope.by_category[cat]
        head = funcs[:max_items]
        more = f" ...+{len(funcs) - len(head)}" if len(funcs) > len(head) else ""
        lines.append(f"  {cat:18s} w={scope.category_weights.get(cat, 0.0):.3f} "
                     f"({len(funcs):3d}) {', '.join(head)}{more}")
    if scope.dropped:
        items = list(scope.dropped.items())
        head = '; '.join(f"{k} {v}" for k, v in items[:max_items])
        more = f" ...+{len(items) - max_items}" if len(items) > max_items else ""
        lines.append(f"  剔除[{len(items)}]: {head}{more}")
    for w in scope.warnings:
        lines.append(f"  [警告] {w}")
    if sampled:
        lines.append("  频率核验（设定 vs 实测）:")
        for name in sorted(sampled):
            actual = float(sampled[name])
            expect = scope.expected_frequency(name)
            if expect is None:
                lines.append(f"    {name:16s} 未在范围内  实测 {actual:.2%}  ← 越界项")
                continue
            dev = abs(actual - expect) / max(expect, 1e-9)
            flag = '⚠️ 超出' if dev > freq_tol else '✅'
            lines.append(f"    {name:16s} 设定 {expect:.2%}  实测 {actual:.2%}  {flag}")
    return "\n".join(lines)
