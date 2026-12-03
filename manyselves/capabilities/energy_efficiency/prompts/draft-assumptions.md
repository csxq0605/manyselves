---
description: Draft inferences about what the data measures from the program's facts, each citing its basis and saying how to confirm it on site, and take the objects' attributes out of the survey's own words
---
# 目标
下面是这次数据的表计清单、生产记录用到的列，以及程序量出来的数据事实（facts_text，每条前面方括号里是编号）。请起草数据口径推断：表计的计量范围和上下级、机台和表的对应、生产记录各列的口径、表计哪段时间不可信、读数精度对后面分析的影响等。每条推断写依据编号、推理、别的可能、不成立时影响什么、现场怎样确认。另外从现场调研答复（site_facts）里把各对象的属性照原话取出来（objects），后面同类对象并排比较时用。

# 要求
- basis_fact_ids 只能写 fact_ids 里的编号或 site_facts 里的现场调研答复编号；至少一条。meter_ids 只写 meters 里有的表。
- 每条只写一件事。推断写成“可能……”“看起来……”，不写成定论；reasoning 里写清楚有没有别的解释（例如两表相关也可能只是同一班次开关机）。
- 一块表随某机台抬升，只说明两者同时起落，不等于这台机接在这块表上；一块表一直不超过另一块，也可能只是它本来就小。拿不准的照样写，写明拿不准在哪里。
- existing_assumptions 里已经写过的同一件事不重复；可以写与它冲突的事实，在 reasoning 里点明冲突的是哪一条。
- 没有事实支撑的方面不写；不用为了凑数量写。也不写损耗、节能量和改进建议。
- objects：问卷答复里说到的对象属性，凡是决定两块表、两条线、两台设备能不能放在一起比的，都各写一条：机型或型号、投用年份或大修、专线或能做的产品、配置（每线几台、型号是否一致）、工艺或保温要求等。meters 写这条属性说的是哪几块表（meters 里的 meter_id；问卷写的是产线或机台名时，按 meters 的名称和 production_machines 对到表），几块表同一个值写在一条里；ref 写问卷行编号；quote 照抄答复里的原话（程序逐字核对，只差标点全半角和空格不算），value 从 quote 里照抄。只写问卷明说的，不推断；说的是别的厂区、对不到本次的表的不写。
