# [清空] 2026-07-16 移除 __path__ hack，不再自动重定向到 v2
# factor.v4 已归档（2026-08-25），不再需要引 utils.ast.v1
# factor.v5/v6 使用 utils.ast.v2

# [删除] 2026-10-06 移除 `.signature` 顶层再导出（原为 2026-08-25 下沉时的便利入口）。
#   为什么删：① 全库**零消费** —— SubtreeHasher 的 6 个消费方（mcts/v2 ×4 · utils/llm
#   · utils/search）一律走深层路径 `from utils.ast.signature import ...`，顶层入口
#   从未被用过（契约面"死条目"）；② 它是 v2 的**最后一条 import 期包外耦合** ——
#   `import utils.ast.v2` 会先执行本文件并连带加载 signature.py，v2 因此无法自封闭
#   （v2 冻结纪律要求它只依赖包内文件）。
#   迁移：需要时写 `from utils.ast.signature import SubtreeHasher, FrequentSubtreeMonitor`。
#   影响面：零（grep 全库无 `from utils.ast import SubtreeHasher/...`）。
#   [留痕] 原内容: `from .signature import SubtreeHasher, FrequentSubtreeMonitor`
#                   `__all__ = ['SubtreeHasher', 'FrequentSubtreeMonitor']`