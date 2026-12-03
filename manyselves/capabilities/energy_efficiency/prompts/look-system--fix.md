---
description: Correct a system's look plan after the program's check, in the same conversation, before any item is written
---
# 目标
程序核对了你刚才交的计划，input.problems 列出了要改的地方（每条写了规则编号，规则原文在 input.rules；input.soft 只是提示）：差额编号不对、不是本系统的、被两项采用；项没有差额也没有规格；差额没交代；触发没处置或处置了两次；规格编译不过或选出的时段是空的；问卷编号不存在或不是已核实的等。你上次的计划在对话里。逐条改正后重新提交完整的计划（look-plan）；各项的正文下一步才写。

# 要求
- 只改 problems 指出的问题，其余照原样保留。
- 规格写不对、又找不到能算的写法时，把它和挂着它的项去掉，对应的处置改成 needs_data 并写现场问题；不要编时段或编号。
- 其余要求与上一步相同。
