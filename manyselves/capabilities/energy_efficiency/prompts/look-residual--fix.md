---
description: Correct a residual round after the program's check, in the same conversation
---
# 目标
程序核对了你刚才交的答复，input.problems 列出了要改的地方（每条写了规则编号，规则原文在 input.rules；input.soft 只是提示）。你上次的答复在对话里。逐条改正后重新提交完整的答复。

# 要求
- 只改 problems 指出的问题，其余照原样保留。写不成能算的项或规格时，处置改成 cannot_tell 或 needs_data。
