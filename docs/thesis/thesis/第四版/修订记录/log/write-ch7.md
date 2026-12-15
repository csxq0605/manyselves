# 第七章交稿日志（场景应用与实验评估）

成稿：`ch/ch7.md`。底稿：`old/ch7.md`（第三版）＋本任务上一次中断执行留下的 `ch/ch7.md` 草稿（已另存为 `log/_ch7-prev-attempt.md`；它没有日志，本次逐条重新核对代码后，以它为基础继续改写和压缩）。压缩脚本：`log/_e1.py`–`_e11.py`，由 `log/_ch7_edit.py` 应用（每条替换都断言原文唯一）。

## 1 篇幅（第 0 节第 8 条口径：全部汉字，含表格、图题、绘图说明）

| 口径 | 第三版 old/ch7 | 新稿 | 蓝图预算 | 偏差 |
|---|---|---|---|---|
| 含绘图说明 | 10 188 | 8 888 | 7 800＋≤350 | — |
| 不含绘图说明 | 9 680 | 8 544 | 7 800 | ＋9.5% |
| 绘图说明（图 7.1） | 508 | 344 | ≤350 | 达标 |

超出 ±8%（未超出 ±10%）的原因：①表 7.3（覆盖表，约 520 字）、表 7.7（典型修改，约 250 字）、表 7.2（约 400 字）是蓝图指定的新增或保留表格，而表 7.4 的单元格按 M9、M10、M11 加了框架文档的出处和三值标注；②7.5 节按蓝图补写了“执行性质”与“质量—费用平面”两部分分析和开发框架基线不利结果的写法（约 120 字）。按蓝图规则，没有挤压第三、四章；超出部分落在表格中，正文段落已压到各节预算附近。

各二级节（不含绘图说明）与蓝图对照：导语 130/150；7.1 1 664/1 500；7.2 1 710/1 500；7.3 930/800（其中表 7.3 及注约 650）；7.4 1 573/1 000（其中表 7.4–7.7 约 1 150）；7.5 852/1 000；7.6 420/500；7.7 1 147/1 100；7.8 118/100。

删、增、净（不含绘图说明，相对 old/ch7 的 9 680）：删约 2 650（7.2.1 中的入口分派与命令工具细节移到附录 E.1；删去 old 表 7.4 职责矩阵（完整版在附录 D.6）；删去 7.1 与 7.5 重复的条件说明；删去 7.6、7.7 中与第六章重复的取舍论述；判断记录方法的论述移到第五章，第七章只保留流程）；增约 1 510（表 7.3 覆盖表、表 7.7、预期与判定、7.7（8）与两档规模、7.5 两部分分析）；净 −1 136。

## 2 代码依据（以 HEAD 8db32b4 为准；PR #15 条目单列）

| 正文断言（节） | 依据 |
|---|---|
| 配电有四个入口：完整报告、渲染已有结果、写作方法提炼、整理写作教训（7.2.1、表 7.3） | capabilities/distribution_reporting/capability.yaml:14-18 |
| 完整报告入口依次为预处理（程序步骤）、证据就绪性检查、照片识读、判断记录子流程（7.2.1） | workflows/full-report.yaml:28-97（准备子流程、证据就绪子流程、照片识读子流程、建状态、report-ledger 子流程） |
| 证据就绪性检查默认不暂停、带缺口继续（7.2.1、表 7.2） | runtime/models/reporting.py:414 `missing_evidence_policy` 默认 `draft`；adapters/main_tool.py 同默认值；workflows/distribution-evidence-readiness.yaml:26-39（只有 `ask` 时才 request_input） |
| 照片识读 8 路并行、逐项循环与会话重置、带图像的类型化回合（7.2.1、表 7.2） | workflows/distribution-photo-reading.yaml:44-55（parallel，max_concurrency 8）；distribution-photo-reading-lane-1.yaml:29-41（for_each、reset_conversation、invoke_agent）；tasks/photo-reading.yaml:8（image） |
| 完整报告入口用四个扩展点：起始输入投影、修订钩子、冻结输入、运行上下文（7.2.1、表 7.3） | runtime/ledger_report.py:131-147（start_input、rerun_input、frozen_inputs、run_context） |
| 写作方法入口只用起始输入投影（表 7.3） | runtime/template_skill_binding.py:34-58 |
| 渲染已有结果入口由配电自写执行器执行：编译同一份声明、驱动通用执行宿主、可续跑；无重跑、无版本；不发运行通知、不自动续跑（7.2.1、表 7.3 注） | runtime/render_existing.py:270-507（:285-293 start 编译；:338 resume；:411-425 编译；类中无 rerun/versions/add_settled_listener）；adapters/runtime.py:61、171-173（运行通知监听只挂在 ledger_report 与 template_skills 两个通用绑定上）、152-169（rerun/versions 对没有该方法的运行时拒绝或返回空） |
| 命令工具：四种产生运行的操作与一项不产生运行的写作方法发布（7.2.1、表 7.3） | adapters/main_tool.py:37-43（五种操作）、:108-114（publish_skills 只预览或改写技能文件）、:115-128（revise_report 经 rerun）、:129-132（extract_skills 经 start）、:142-157（full_report、render_existing 经 start） |
| 写作方法提炼组件只被配电调用（7.2.1、表 7.3 注） | runtime/exemplar/ 的调用方只有 capabilities/distribution_reporting/runtime/{lesson_triage,knowledge_index,template_lengths,template_skills}.py（grep） |
| 判断组按组键新建会话；关联在原会话；模块与关联审查各新建会话（7.2.2） | workflows/ledger-module-judgment.yaml:14-23；ledger-module-relate.yaml:14-23（resolve_conversation author）；ledger-module-review.yaml:13-22；ledger-cross-review.yaml:14-23 |
| 意见按记录标识合并，阻断意见或补漏提议时找回原会话返修，至多三轮、顺序展开（7.2.2、表 7.2、图 7.1） | workflows/ledger-module-settle.yaml:3、21-23（merge-review-findings）、41-57（resolve author、revise）、86-90（revise-again）、121-125（revise-last）；report-ledger.yaml:3（“settle findings and proposals per group”） |
| 模块视角审查用共享核验意见契约（表 7.2、表 7.3） | tasks/review-judgments.yaml:8（output_contract review-findings）；definitions/standard/contracts/review-findings.yaml |
| 成文后核对默认合并编辑与事实核对、按撰写者分批、新会话（7.2.2） | workflows/report-ledger.yaml:200-224（review_mode 默认 joint）；ledger-joint-draft.yaml:3、89-92（按撰写者 map）；ledger-joint-review.yaml:14-23（create_conversation） |
| 错误源于记录时：原判断会话修正记录→程序应用修正→撰写者在原写作会话重写→程序复核与新会话复查（7.2.2、图 7.1） | workflows/ledger-row-fix.yaml:14-23（resolve author、revise-judgments）；report-ledger.yaml:317-319（apply-row-fixes）；ledger-rows-finish.yaml:3；ledger-section-revise.yaml:19-33（resolve writer）、48-49（recheck-edit）、76-85（新建 revision-check 会话复查） |
| 最后程序组稿（7.2.2） | workflows/report-ledger.yaml compose 动作（tool compose-report） |
| 修订钩子保留原请求，修改要求作为单独变量，只由判断记录子流程读取；有新资料时重新冻结输入（7.2.3） | runtime/ledger_report.py:66-110（注释 :71-80） |
| 只重开含变化事实、引用被删资料或被要求重判的评估维度；未受影响的记录保留；输入不变且未被点名的小节沿用终稿；此前步骤交给回合记忆（7.2.3） | runtime/report_revision.py:1-23（模块说明） |
| 各节依次撰写，资料包随组内第一节发出（7.2.3） | workflows/ledger-module-writing.yaml:3、14-40（一个 writer 会话中 for_each write-section）；runtime/report_revision.py:61-62 注释 |
| 声明依赖会话历史时超出注意力预算不清空历史；同时超出预算与模型窗口时本地失败（7.2.3、7.7（1）） | runtime/definition_agent.py:234-276（:251 `not task.needs_history` 才清空；:264-276 超窗口失败） |
| 清单审阅：从通读会话分叉逐条判定、写入记录表、分叉出的核验会话整体核验、带筛选映射把阻断条目送回原会话（7.3） | capabilities/checklist_review/workflows/checklist-review.yaml:29-93（:81-87 where severity=blocking）；check-item.yaml:15-25；rework-item.yaml:14-24 |
| 参数调整：程序步骤规整、契约校验、模型调整后回到程序步骤、步数上限（7.3） | capabilities/parameter_adjustment/workflows/parameter-adjustment.yaml（goto 1、validate_contract 1、max_iterations 20，:11） |
| 两个小型能力的运行绑定只把工具实现映射交给通用运行绑定（7.3） | capabilities/parameter_adjustment/adapters/runtime.py:22-33；清单审阅同构 |
| 没有界面启动入口（7.3） | frontend/src/features/runs/workflow-api.ts 中只有 spans 的 start 字段（:114、:138），没有启动或取输入模式的接口 |
| 表 7.3 计数 | 2026-11-02 本次复核：各能力 workflows/*.yaml 的 kind 去重——配电 19、清单审阅 11、参数调整 7；映射 where 只在清单审阅 checklist-review.yaml:83（另一处 where 在 select_records，不是映射）；配电 create_conversation 14、resolve 6、reset 8，无 fork；清单审阅 fork 2；lead_seconds 9、static_first 7、context_fields 10、needs_history 7（HEAD）、attention_budget_tokens 17；配电 max_iterations 9 个文件、parameter_adjustment 1 处；清单审阅 check-item、revise-finding 等任务列 search-document 工具 |
| 动作数相差一至两个数量级（表 7.3 注） | 配电各工作流动作约 410 个；清单审阅约 22 个；参数调整 7 个（同上统计） |
| 旧版：系统归档的重构前版本（7.6） | 标签 archive/pre-report-refactor 指向 ff1b19f（附注标签，`git rev-parse 'archive/pre-report-refactor^{commit}'`），比 8db32b4 早 166 个提交；版本号只写附录 F |

PR #15 行为（登记于 `plan/按改完后写的清单.md`）：
- PR15-4：撰稿任务声明依赖会话历史（7.2.3 “撰稿任务因此声明依赖会话历史”）。HEAD 的 tasks/write-section.yaml 没有 `needs_history`；PR 分支 origin/claude/project-thread-55y3j8 的同文件 :41 `needs_history: true`。清单第 1 节 PR15-4 与第 3 节第 197 行已有登记；“正文位置”一栏为 7.2.3，与新稿一致，无须改动。
- 7.1.2 只写“同一个冻结版本”，没有提修正或修复；冻结条件（PR #15 合并后）写在附录 F 与中期报告中。

本章没有其他“按改完后写”的句子。第三版第七章中依赖改完后行为的说法已按现代码改写或删除：“五个入口都经主控通用运行工具启动”“运行绑定只把各入口分派给通用运行组件”“无钩子时整份替换起始输入”“三个已接入能力都没有编写恢复、续跑、记账与对外入口的代码”都已删去；清单审阅与参数调整写为“由直接调用通用运行接口启动，没有界面启动入口、主控提示片段与命令工具”。

执行规则对应的仓库测试：本章没有新增执行规则或命题，不适用。

## 3 外部意见与蓝图条目的落实

| 条目 | 落实 |
|---|---|
| A 论证顺序（第七章：有效条件与代价） | 导语写成“检验这些设计的有效条件与代价”；7.7 节分析的第三步把不利结果写为适用边界 |
| B 不说 LangGraph 只能粗粒度恢复 | 表 7.4 “运行状态与检查点”格引用 [@D8]：超步边界保存，已成功节点的写入保留；条目内步骤包成任务或子图引用 [@D39]；“异常恢复”格没有“节点从头重跑”；7.5 节按最强的恢复方式搭建基线，预先写明它的恢复代价很可能与本文接近，重心放在编写量与重执行上，不把恢复结果写成本文的优势 |
| B 复用口径 | 本章只在表 7.7 中写“其余按指纹回放”（推得），前提见 4.7.2 节与 8.2（2），本章没有“不重做”“宁可少复用”一类的保证句 |
| D 两种对比 | 7.1.1 节与表 7.1；新旧两版标“（附）”，写明只说明迭代收益 |
| D 指标从任务要求出发 | 7.1.3 节四项指标（覆盖、依据一致、修改后一致、预算内完成），核对清单五类问题映射到这四项；明写原语多少、是否采用能力包都不是效果指标 |
| D 开发集与评价集 | 7.1.2 节；评价集数量为【待补】，在看到结果之前登记，不足时单列报告 |
| D 接受不利结果 | 7.1.1 节的预期（单会话小规模不更贵、直接成文可能更便宜）；7.5 节写开发框架基线以更少编写量达到相近质量时照实报告；7.7 节分析第三步 |
| 导 3 预期与判定 | 7.1.1 节，“证据不足以判断”的判定规则；登记于附录 F.0 |
| 导 4 两档规模、式 (6.4) | 7.7 节（1）（4）两档；分析第二步与式 (6.4) 对照；表 7.11 展开为两行 |
| 导 6 覆盖表 | 表 7.3 按蓝图第 8 节 8.1 照录（本次复核计数一致），表后一句“以本表为准” |
| 导 15 拆表 | 表 7.8 与 7.9、7.11 与 7.12 分开；各表列数不超过 7（脚本检查） |
| M9 典型修改表 | 新增表 7.7，重跑范围写“推得” |
| M10、M11 | 表 7.4 的“结构化输出与纠正”“执行前检查”格按框架文档已有的能力填；7.5 节写结构化输出优先用框架自带机制 |
| S2 甲案 | 7.7（8）判断记录与直接成文的对照，以及表 7.13 中直接成文产物一列；因此 7.1.1 节写“检验” |
| ⑥ 成文三者分清 | 7.2.2 节：程序生成简报与问题表、填槽位、组稿；撰写者依简报写正文；槽位写成“推荐”；修正传播按代码 29 写 |
| ⑧ 不回顾开题、少自我限定 | 本章没有“开题”；“只在配电场景检验”在 7.1.1 节只出现一次；实验限定（基线由笔者搭建、评价集规模、不做显著性检验）只在 7.1.2 节写一次（表 7.1 的“混杂因素”列除外）；使用面只在表 7.3 |
| ⑨ 压缩 | 见第 1 节 |
| ⑫ 图 | 图 7.1 的题名与绘图说明（344 字），按蓝图第 9 节工作稿压缩，节点按三层标注，并包括修正传播的完整路径与“至多三轮、顺序展开” |
| 第 5 节第 2、4、5、10、14 项 | 命令工具（7.2.1）、两个小型能力（7.3）、渲染入口的三处例外（7.2.1、表 7.3 注）、统计排除未被引用的代码（7.4）、提炼组件只被配电调用（7.2.1） |
| 第 5.3 节 | 表 7.5 中配电增加“入口分派与扩展点”“命令工具与主控提示片段”“渲染执行器”三行；7.7（6）不设“无钩子整份替换”条件，带新输入经命令工具的修订操作触发；7.1.2 写明真实端点上的运行经通用运行接口启动 |

自查检索（第 8 节 8.2）：“目前只有”“目前没有已接入”“只有一个已接入”“两个小型能力没有”“本文不主张”“不是形式证明”“局限见”“尚未”都命中 0 次；“只在配电”命中 1 次（7.1.1 “判断记录方法只在配电场景中检验”，属规则 5 允许的那一处）。禁用词（无缝、零改动、首个、彻底、破解、纯函数、安全复用、保证缓存、图灵、零开销、修复、由测试检验、RQ、开题、粗体）都是 0 次。正文没有文件名、代码标识和提交号。引用键 C38、C58、D8、D10、D21、D39、H4、H5、H29、H44、H45、N1、N2、N4、N6、N7、N9、N13、N14、N24、O1、O3、R11 都能在 bib/thesis.bib 中找到；D39 是蓝图里的“新键·LangGraph 函数式接口”，已经入库。公式 7.1、7.2 中的 `\left`、`\right` 配对，没有使用 `\Bigl`。

## 4 偏离蓝图之处

1. 篇幅超出 +9.5%（不含绘图说明），原因见第 1 节。
2. 表 7.1 删去了“回答的问题”一列，两种对比各自回答的问题改写进表前一段（蓝图 7.1.1 要点本来就要求在正文说明）。这样表格少一列，正文也不重复。
3. 表 7.4 删去了“领域逻辑”一行（三列都是应用编写，没有区分度）。“会话”行的 LangGraph 格从第三版的“应用编写 [@D8]”改为“框架提供：按线程保存状态 [@D8]；应用编写：多会话的新建、找回与分叉”，基线写得更公平（B）。
4. 7.7 节第三版的八项条目改写为一段连续叙述，用“（1）……（8）……”串起来，不再分成 8 个小段（写作规范：不堆条目）；并加一句说明前七项对应表 6.1，第八项对应 5.3 节。
5. 7.7（1）去掉注意力预算声明的理由按代码写成：声明了注意力预算的任务同时超出预算与模型窗口时在本地失败，因此主条件改走回合内压缩（definition_agent.py:251-276）。上一稿写的“超出注意力预算与模型窗口的任务会失败”不准确，已改。
6. 7.2.2 节的“实现说明三点”压成一句，回指 5.3 节；各环节属于第五章哪一层，集中写在一句里，并在图 7.1 中标注，不再逐句标注（蓝图要求“每一步一句指明层次”，这里改为集中说明，以节省篇幅）。
7. 表 7.3 注中渲染执行器的特性改为“见 7.2.1 节”，不再重复写。
