# 交接：Gemini 开题对话整理（2026-10-30，已按学院要求更新）

## 结论

- 用户上传的 `.db` 是 Google Antigravity 的本地会话库，记录了 2026-10-20 至 10-23 用户与 Gemini 讨论毕设开题的完整对话（用户 18 条消息）。
- **开题表已提交，目标已定，不再修改。** 提交版 = Gemini 最终版（10-23 16:56）+ 用户自改两处：选题来源勾“自拟”；“要求和目标”第 2 条为“验证效果 + 与常见通用智能体框架对比 + 借助专业人员视角分析”。
- 题目：《面向复杂工程任务的多智能体工作流系统设计与优化研究》。系统 = csxq0605/manyselves，用户独立完成。
- 开题表 6 篇参考文献已核实为真实论文。后续在中期报告和正文里引用时，KVFlow 按 NeurIPS 2025 标，作者按 GB/T 7714 列前 3 位（见下方）。
- Gemini 的《文献综述与中期报告》草稿不能直接用：多条文献缺作者/编号，实验数字前后矛盾，且写于用户提出“精简”“不要照着靶子射箭”之前。
- 用户对写法的硬性偏好见项目记忆 `thesis-writing-preferences`：偏 AI 工程、不捧杀、学术论文体裁（不写研发代号/commit/调试流水账）、开题只定方向不写死细节和数字。

## 学院时间表与要求（来自用户 10-30 上传的学院通知截图）

| 节点 | 截止 | 要求 |
| --- | --- | --- |
| 中期材料 | 中期考核前 | 《中期审核表》+《中期报告》，导师审核签字后交专业考核小组秘书。中期报告至少含文献调研，≥10 页（A4，小四，行距 ≤1.5） |
| 中期考核内容 | — | 论文进展、主要工作、阶段性成果、问题与难点、解决方案、下一步计划；一般应至少完成论文 **40%** 的撰写量 |
| 中期答辩 | 3 月 5 日（周五）前，第 2 周 | PPT 汇报论文撰写进展与阶段性成果，**不少于 4 分钟**；评定小组提问并给修改意见 |
| 中期材料修改版 | 3 月 12 日（周五）中午 12:00 前，第 3 周 | 秘书提交修改后的《中期审核表》《中期报告》到教务办 |
| 定稿 | 4 月 12 日（周一）前，第 8 周 | 完成论文，教师评阅给意见，学生修改并定稿 |
| 查重 | 4 月 12 日至 4 月 25 日 17:00 前，第 8–9 周 | 毕业论文管理系统上传定稿，**重复率 10% 以内**，每人 2 次检测机会；建议 4 月 18 日前完成第一次。《导师评阅审核表》需两位导师手写签字，纸质版交工学院教务办 |
| 答辩 | 5 月 10 日至 16 日，第 12 周 | 跟外专业/外院系/外校导师做论文的同学参加本专业答辩 |
| 终稿上传 | 5 月 17 日（周一）上午（截图被截断，具体时刻未见） | 系统上传终稿；原创性声明页本人及导师签字后插到论文最后一页 |

- 年份按 2027 推算：3/5、3/12、4/12、5/17 的星期都和 2027 年对得上；但通知写“4 月 25 日（周四）”，2027-04-25 是周日，以学院正式通知为准。
- **“正文 ≥3 万字”仍无依据**：Gemini 说的，学院通知截图里没有字数要求。之前 Gemini 说的“查重 <15%”是错的，实际为 10%。

## 产出

| 路径 | 内容 |
| --- | --- |
| Claude Doc：https://claude.ai/artifact/3WzUsjKB1MhBFAJgX9rR7r | 面向用户的整理稿：对话脉络、已定结论、开题表差异、待核实点、学院时间表、待办 |
| `/mnt/project-files/gemini-chat/Gemini对话记录.md` | 完整对话导出（用户与 Gemini 原文全保留；思考与工具调用折叠，工具输出省略） |
| `/mnt/project-files/gemini-chat/开题审核表_Gemini终版.md` | Gemini 最终版开题审核表 + 院外协议书填写内容 |
| `/mnt/project-files/gemini-chat/文献综述与中期报告_Gemini终版.md` | Gemini 中期报告草稿（36 篇文献，最后更新 10-23 15:37） |
| `/mnt/project-files/gemini-chat/versions/` | 两份文档 19 个历史版本，文件名前缀为对话步骤号 |
| `/mnt/project-files/docs/handoff/gemini-开题对话-tools/` | 解析脚本：`python3 -I export.py <db> <outdir>`（`pb.py` 为无 schema 的 protobuf 解码） |
| `/mnt/project-files/uploads/hearth/f4930e4f-…` | 原始 .db（开题表截图为同目录另两个文件） |

.db 结构备忘：表 `steps`，`step_payload` 为 protobuf。step_type 14 = 用户消息（字段 19.2 正文，19.9 附件）；15 = 模型回合（20.1 回复正文，20.3 思考摘要，20.7 工具调用：.2 名称、.3 JSON 参数）；132 = 工具结果（140.2.1 输出）；23 = 上下文压缩摘要（30.5）；101 = 后台任务通知（114）。时间戳在 5.1.1（Unix 秒，UTC）。Gemini 写的文档内容在 write_file/edit_file 的参数里，按步骤重放即可还原。

## 开题表 6 篇文献的规范写法（供中期报告和正文引用）

[1] Hong S, Zhuge M, Chen J, et al. MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework[C]//ICLR, 2024. [2] Wu Q, Bansal G, Zhang J, et al. AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation[C]//COLM, 2024. [3] Chang E Y, Geng L. SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning[J]. arXiv:2503.11951, 2025. [4] Pan Z, Patel A, Hu Z, et al. KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows[C]//NeurIPS, 2025. [5] Wu Y, Zheng Y, Xu T, et al. ContextBudget: Budget-Aware Context Management for Long-Horizon Search Agents[J]. arXiv:2604.01664, 2026. [6] Zhang Y, Saber A M, Youssef A, et al. Grid-Agent: An LLM-Powered Multi-Agent System for Power Grid Control[J]. arXiv:2508.05702, 2025.

核实方式：[3]–[6] 打开 arXiv/HF 论文页核对题目、编号与作者顺序；[1][2] 为已知会议论文，作者未再打开页面核对。

## 未解决问题与风险

- **进度偏紧**：开题表计划 2027.02–03 才做完整实验和初稿，但学院要求 3 月 5 日前中期答辩时已完成约 40% 撰写量，4 月 12 日前已经过导师评阅并改完定稿。实际上初稿最好在 3 月中旬交导师，中期报告和 40% 正文要在 2 月底前写好。
- **中期草稿文献**：第 14、17、18、31、33、34 条无作者；第 14、18、30 条无 arXiv 编号；第 32 条（MARCH）作者写成“Qwen Large Model Application Team”、出处含糊；第 26、27 条中文期刊卷期页码未核实。Gemini 的检索结果是搜索引擎 AI 摘要，不是论文原页。
- **实验数字**：来自 Gemini 读用户本地运行账本（`~/Documents/manyselves/test`、`runs/real-run-option2-20261023b`、`runs/handoff/`），已发现矛盾（旧 main 基线请求数 525 vs 584）。这些目录只在用户 Mac 上，本环境无法访问；很多中间运行目录已删除。
- **查重 10%**：文献综述若大段沿用论文原文表述，重复率风险高，需要自己的话重写。
- **Word 文件**：Gemini 生成的两个已填 .docx 只在用户 Mac 的 `~/Documents/manyselves/` 下（开题已提交，不再需要）。
- **未定方向**：论文主线是否以新旧两代架构（散文中心 vs 台账中心）对比作为核心实验，已在 Claude Doc 上留评论问用户。

## 建议下一步

1. 中期报告的文献调研（推荐先做）：逐篇核实 36 篇，删掉核实不了的，按学术体裁用自己的话重写 ≥10 页。
2. 列论文目录，并划定中期前要完成的 40%（通常是绪论/文献综述 + 系统设计两章）。
3. 对照 manyselves 代码设计实验：外部基线（如 AutoGen/LangGraph）、旧 main 基线、消融项；数字从原始 usage_ledger.jsonl 重算（需要用户提供数据或开 Remote Control）。
