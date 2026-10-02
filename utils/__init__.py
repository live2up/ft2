"""
utils/ — ft2 工具层命名空间包
=============================================================================
[新增] 2026-10-02 补本文件：消掉 astv2 P1-8「唯一回归套件无法被 pytest 收集」。

**根因**：`utils/` 是全库唯一缺 `__init__.py` 的一层（`utils/ast` / `utils/ast/v2` /
`utils/gp` / `utils/search` 都有）。pytest 默认 `prepend` 导入模式从测试文件往上找
**第一个没有 `__init__.py` 的目录**，此处即 `utils/`——它把 `utils/` 塞进 `sys.path`，
把测试模块解析成 `ast.v2.regression_test`，此时 `ast` 撞上 pytest 自己已导入的
**标准库 `ast`** → `ModuleNotFoundError: No module named 'ast.v2'; 'ast' is not a
package` → 零测试收集。

**为什么不能靠 `sys.path.insert` 规避**：消费端一律 `from utils.ast.v2 import ...`
（版本边界契约面，AGENTS.md），所以 `utils` 必须是一个有确定包语义的正规包。
此前靠 PEP 420 命名空间包工作，是**能跑但包名解析无确定语义**的状态。

**本文件刻意为空实现**（仅 docstring + `__all__`）：
- 不做 `__path__` hack、不重定向、不预先 import 任何子模块 —— 补包文件本身不应
  改变任何运行时行为，避免把 P1-8 的修复变成一次隐式重构。
- 不导出子模块名：`utils.ast.v2` 等仍须显式 import，不因本文件而"意外可见"。

**附带修掉的隐患**：`utils/ast` 这个包名与标准库 `ast` 同名。此前靠
`sys.path.insert(0, <repo_root>)` 走完整路径 `utils.ast` 才没出事；一旦有人
`cd utils && python ast/v2/...` 就会踩到。补齐本文件后包名解析才有确定语义。
"""

__all__ = []