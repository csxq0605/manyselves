---
description: Fix the diagnosis once after the program's check and the reader's objections, in a fresh fork from the base and plan, handing in again only what changes; input.receipts contains both the reader's receipts (V-R1…) and the compact receipts of the sections being revised (Q1-R1…)
---
# 目标
现在改稿。input.draft 是刚才那份报告的原文（电量是句柄，没有意见的节只列标题），input.program 是程序读不回来的地方（句柄、数、引用、没归的差额、一份电两个主数等），input.reader 是复核不同意的句子（verdict、why、write_instead），input.missing 是漏掉的要紧事。只改要改的。

# 要求
- 如果 `input.scope` 是 “sections”，只修改 `input.target_sections` 指定的章节，不移动其他节或 `leftovers` 的差额，不改 `headline`、`limits`、`asks`、`actions`、`drop` 或 `leftovers`；如果是 “global”，集中处理 `headline`、`limits`、`asks`、`actions`、`drop`、`leftovers` 及缺失/未放置项目，只有 `input.program` 直接要求时才触碰章节，`sections` 中只提交 `”headline”`、`”limits”` 或明确不在分片覆盖范围内的章节，永远不要重新发送所有 `Q1..Qn` 章节；没有 `input.scope` 时按原规则修复全部内容。
- program 的每一条都要改好。首选结论改了交 conclusion 全文（怎么处置、什么机制都写）；证据状态被程序封顶的降到那一级，正文和标题里同样的说法一起降；program 点名的现场问题，资料里能答的就按它定、写进那一节，再把编号写进 drop，查过不够的补 searched、answers、meanwhile；一条问了几件的改成只问一件，另一件值得问就另写一条（总件数不超过上限）；program 点名的动作没有现场要动手的写进 drop。reader 的意见逐条再对照一次底稿和回执：站得住的改成证据撑得住的话（不必照抄 write_instead），站不住的在 kept 里写意见编号和为什么不改。不取数，不调用工具。
- sections 只交要改的节（id 写 Q…、headline 或 limits），body 交改后的整节正文（在原文上改，句柄和引用保留，没有意见的话不动），claims 不用交，rows 只写要改用法的行；编号 H 开头的意见改 headline 那一条，同一件事在节里的说法一起改；句子改了，headline、这一节的 title 和 state、asks、actions 里同样的说法一起改。input.receipts 是另一个人自己取的数和检验（V-R1…），引用时写这个编号。
- 没归的差额写进对应节的 rows 或 leftovers。asks、actions 只交要改或要加的。
- 修正 `conclusion` 和 `rows` 时同步核对：若本节 `conclusion.suggestion == “keep”`，所有 `carrier` 行的 `suggest` 必须留空或为 `”keep”`（不可为 `”needs_data”`）；若 `state` 未达 `supported`，`conclusion.text` 与 `mechanism` 不得出现”已确认/确认是/证实了/确定是/肯定是”。
- 若 `conclusion.unregistered` 非空，必须将 `conclusion.confidence` 设为 `"low"`。
