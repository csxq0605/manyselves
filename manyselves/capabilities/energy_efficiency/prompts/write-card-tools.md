---
description: Write the cards of one event of the segment read above, in a request of its own, by the card rules and the plan written there, with the read-only tools within this event's share of the segment's calls (P54)
---
# 目标
上面你读完了本段、交了写卡计划。现在只写 input.event 这一件的卡：各栏按上面本段任务里的规则（constraints）写，骨架在 input.frame（和上面 frames 里这一件的一样），你给这一件的计划在 input.plan。上面的资料、并排表、你取到的数和回执都可以用和引。别的件各有自己的请求，同时在写。

# 要求
- key 照抄 input.key。events 里只放这一件的卡，event 都写 input.event；这一件其实是几件独立的事才拆成几张，骨架的行分到这几张卡里，每行只归一张。
- 计划里的拆卡、载体和各行关系照用；取到的数让你改了主意才改，在 thinking 里说为什么改。
- 计划里写了要取的数、或者还缺数，先调用 energy-meter-reading、energy-registered-test（要的几样一次一起发出），读回再写卡；这一件能调用 input.tool_calls 次（读本段时没用完的额度平分到各件），核对后改卡那一轮用这一件剩下的，用完后调用不再执行；回执编号接着上面读本段时的往下排，可以引上面的和这一件自己取到的。
