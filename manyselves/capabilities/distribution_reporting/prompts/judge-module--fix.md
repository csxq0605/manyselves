---
description: Fix blocking program-checked issues on the submitted judgment rows
---

# 目标
修正你提交的判断行里程序检查出的阻断问题。

# 要求
- 只修正 input.problems 里列出的阻断问题：
  - 所引证据/照片/计算编号不存在
  - 测量值没有引出处或出处错误
  - 关注行（concern 行）的 hazard_conditions 为空
  - 仅凭汇总行判现场确认
  - 判断行里照抄说明（写作说明或知识单元说明）
- 对照问题点和原文修正 input.draft，保留所有其他行不改
- 交完整有效的 JudgmentSet，所有字段必须完整正确
