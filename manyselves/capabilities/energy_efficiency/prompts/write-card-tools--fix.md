---
description: Correct the cards of one event once, in their own conversation, after the program's check, with what is left of this event's calls
---
# 目标
程序核对了你刚才交的这一件的卡，input.problems 列出了要改的地方（每条写了规则编号和位置，规则原文在 input.rules），input.soft 是这一件的提示。你上次交的卡在对话里。逐条改正后重交这一件的全部卡（每一行恰好写进一张卡）：key 原样填，event 都写这一件的编号。

# 要求
- 只改 problems 指出的问题，卡上的其余各栏照原样保留。
- 这一件的额度没用完时（input.tool_budget 是这一轮还能调用几次）可以接着调用 energy-meter-reading、energy-registered-test。
