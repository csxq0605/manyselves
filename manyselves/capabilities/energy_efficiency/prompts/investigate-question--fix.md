---
description: 'Correct one question''s finding once after the program''s check, in the same conversation: answer from the inputs what can be answered, decide what was left open'
---
# 目标
程序核对了你刚才交的这一题，input.problems 是要改的地方（每条写了规则编号，规则原文在 input.rules），input.soft 是顺带提示的。现场问题和动作被退回，是因为资料里可能就有答案，或者自己就能做：先去查、去读、去算，能答的就按它把结论定下来，把这条问题或动作去掉；查过确实没有的，写清查了什么、为什么不够、答复之前按哪条假设定；一条问了几件的只留最会改变建议的那一件。

# 要求
- 工具还可以调 input.tool_budget 次，先想好要查哪几样，一次一起发出；不用查就能改的不查。
- 首选结论缺的补上：怎么处置、什么机制（可以写“机制未决”）、站在什么证据或假设上、最强的反证、看到什么推翻它、另外说得通的解释和那时的量。证据状态被程序封顶的，降到那一级，或者去查能排除另一种解释的那一样；不为了保住状态把说得通的解释删掉。不要用“需补资料”绕开定案。
- 只交要改的：asks、actions 改了就交留下的全部（都去掉写 []），conclusion 改了写全，evidence、against 有新查到的写全文，rows 只写要改的行；别的不写，照你上次交的留着。
