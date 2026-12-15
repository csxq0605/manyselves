# 第七章执笔日志

产出：`thesis3/ch/ch7.md`（第七章 场景应用与实验评估）。依据：`plan/蓝图.md` 第 0、1、2（第七章）、3（3.1–3.3）、6、7、8、10.2、11 节。复用：old/ch6.md §6.4.1–6.4.3（基线、公平性、式 6.1/6.2 原样改号为 7.1/7.2）、§6.5（端到端对比，删第二场景句）、§6.6（单会话变体的声明变换与注意力预算处理，压成一项）、§6.2（配电场景）；old/ch5.md §5.1 第 1、3 段（正文中心的问题与 STORM、FActScore 一句）、§5.2–5.5 各节主题句、§5.5.3 第 2 段（三点差异）、§5.6.2（新旧对比）、§5.6.3（核查注入，表 5.3 改为表 7.10）；old/ch2.md §2.5.1（平台）、§2.5.2 可核对性一段（五类问题）；old/ch4.md §4.4.2 第 2 段（会话方式，压成三句）。代码基准 main 8db32b4（只读），路径省略 `manyselves/` 前缀；PR #15 行为按“已具备”写。

## 1 篇幅

口径同前几章日志：去掉引用键与行内公式，计汉字，不计标题、行间公式与绘图说明；表格单列。

| 项 | 汉字 |
|---|---|
| 正文段落（预算 7 000） | 6 951（−0.7%） |
| 表格（表 7.1–7.10 及表注） | 2 393 |
| 合计（含表） | 9 344 |

蓝图对 7.4–7.7 节的预算写作“（字数＋表）”，表格不计入节预算；表 7.1（在 7.2.2 节）与表 7.2（在 7.4 节）内容较多，按蓝图 3.1、3.3 节的行列照录。若把表 7.1 计入 7.2.2 节，正文加表 7.1 约 7 380（+5%）。

分节正文（不含表）：导语 176（预算 100）；7.1.1 469（350）；7.1.2 692（450）；7.1.3 369（200，含两式的变量说明）；7.2.1 515（500）；7.2.2 1 169（1 100）；7.2.3 393（400）；7.3 466（400）；7.4 977（1 000）；7.5 476（900，表 7.6 承担了“三组对比各自回答的问题”的内容）；7.6 468（700）；7.7 605（800）；7.8 176（100）。

自查：代号检查（style/diag/codes2.py 改指本章）0；粗体段首 0；正文分号 0（绘图说明内有 5 个，与第二章绘图说明一致）；占位 14 处（5 个独立成段【待补：实验结果】，分别在 7.4、7.5、7.6、7.7 两表之后；8 个句中【待补：××】；小结 1 个【待补：实验结论】）；无“无缝”“零改动”“突破”“首次”“质的飞跃”“中心化”“缓存命中”“修复”“残留”“尚未实现”“改完后”“【待定】”；无代码标识符、文件名、提交号、标签名。“缓存”只出现两处：7.1.1 节“不同运行之间的前缀缓存以运行唯一的标记隔开”与 7.1.2 节“提示缓存等框架特性”，7.7 节“各项都不使用缓存方面的指标”，合计约 70 字。缩写：MAST 首次在 7.1.3 节给全称（第一至六章未定义）；SDK 已在第一章定义。

引用键（均在 thesis.bib，无新增）：C38 C58 D10 D21 D8 H29 H4 H44 H45 H5 H8 N1 N13 N14 N16 N18 N2 N24 N4 N6 N7 N8 N9 O1 O3 R11 R33 R36 R39 R41 R42 R43 R45 V4 V7。每处至多 3 个键（表 7.2 单元格至多 2 个）。

## 2 核对过的代码依据

| 正文位置 | 断言 | 依据（文件:行或命令） |
|---|---|---|
| 7.2.1 | 完整报告入口：预处理子流程→证据就绪性子流程→照片识读子流程→判断记录子流程，前段为程序步骤 | capabilities/distribution_reporting/workflows/full-report.yaml:27-110（initialize、project-preparation、subworkflow distribution-reporting-preparation、distribution-evidence-readiness、distribution-photo-reading、report-ledger） |
| 7.2.1 | 证据就绪性检查用人工输入原语，默认不暂停、带缺口继续 | workflows/distribution-evidence-readiness.yaml:39（request_input）；domain/evidence_readiness.py:95-110；runtime/models/reporting.py:414（missing_evidence_policy 默认 draft） |
| 7.2.1、表 7.1 | 8 路并行的照片识读，分支为子流程 | workflows/distribution-photo-reading.yaml:44-145（parallel 8 个分支、max_concurrency 8、各分支 subworkflow lane-1～8、join） |
| 7.2.1 | 用到 25 种原语中的 19 种 | 对 capabilities/distribution_reporting/workflows/*.yaml 的 kind 字段计数：19 种（set_variable 98、invoke_tool 85、invoke_agent 39……fail_workflow 1）；kernel/workflow/models.py:10 起 ActionKind 共 25 种。N3 新增发布入口后须重算（预计仍只用已有种类） |
| 7.2.1 | 完整报告入口的钩子：起始输入投影、修订钩子、冻结输入、运行上下文 | runtime/ledger_report.py:55-64（start_input 并冻结输入）、66-111（rerun_input）、67（KEPT_ON_RERUN）、125-145（GenericCapabilityRuntimeBinding 传 start_input、rerun_input、frozen_inputs、run_context） |
| 7.2.2 | 判断记录为中心的协作不使用记录表原语与会话分叉 | 配电 workflows 中 upsert_records、select_records、fork_conversation 计数为 0（同上 kind 计数） |
| 7.2.2、表 7.1 | 依据校验：阻断意见未引用可核对材料编号即降为提示并标明无法核对 | runtime/grounds.py:1-11、40-61（severity blocking→minor，UNCHECKABLE 前缀） |
| 7.2.2 第三点 | 可核对材料为本次运行定稿的判断记录、资料记录与数值槽位 | runtime/ledger_tools.py:2093-2113（_ledger_material：final rows、fact_texts、slots）；调用处 1608（编辑意见）、3314（核对）、3529（复核） |
| 7.2.2 | 模块视角审查使用共享核验意见契约 | tasks/review-judgments.yaml:8（output_contract: review-findings，取自 definitions/standard/contracts） |
| 7.2.2 第三点 | 返修展开为至多三次的顺序步骤、无回边 | workflows/ledger-module-settle.yaml:41-139（revise、revise-again、revise-last 三次 invoke_agent，之间为 recheck 与 if，无 goto） |
| 7.2.2 | 成文后核对默认合并编辑与事实核对，另一模式可切换 | runtime/ledger_tools.py:186-210（REVIEW_MODES=("joint","separate")，默认 joint，可由请求或环境变量切换） |
| 7.2.3 第一段 | 修订钩子保留原请求，修改要求作为单独变量只交给判断记录子流程；有新输入时重新冻结 | runtime/ledger_report.py:69-111（docstring 与 new_inputs 分支）；workflows/full-report.yaml:15-17（revision 变量注释）、95-101（只传给 report-ledger） |
| 7.2.3 第一段 | 比较事实差异，只重开含变化事实、引用被删资料或被点名的维度，未受影响的记录保留；写作简报不变且未被点名的小节沿用终稿；此前步骤交给回合记忆 | runtime/report_revision.py:1-23（模块说明）、82-110（plan_revision 比较 fact_texts）、278-300（splice_kept_rows）、435 起（kept_units） |
| 7.2.3 第二段 | 输入按场所、对象等固定字段选取；判断组长会话、审查与核对新建会话 | runtime/context_packs.py:1-30（模块说明：Sites from fixed columns place、subject）；会话方式见 old/ch4.md 表 4.1（已在旧稿核对） |
| 7.2.3 第二段 | 撰稿任务声明依赖历史 | PR 分支 tasks/write-section.yaml:41（needs_history: true）；main 上无此行〔PR15-4〕 |
| 7.3 | 清单审阅流程：通读→按条目映射、每条从通读会话分叉→记录表写入→分叉核验会话→带筛选映射只取阻断条目、找回原会话重做→记录表查询→程序汇总 | capabilities/checklist_review/workflows/checklist-review.yaml:17-131；check-item.yaml:13-30（fork_conversation）；rework-item.yaml:12-30（resolve_conversation，conversation_key check） |
| 7.3 | 判定、核验与重做的回合可调用检索工具 | checklist_review/tasks/check-item.yaml:13-14、review-findings.yaml:14-15、revise-finding.yaml:12-13（tools: search-document）；read-document.yaml:10（tools: []） |
| 7.3 | 判定取值满足、不满足、依据不足 | checklist_review/adapters/runtime.py:77（counts met、not_met、insufficient） |
| 7.3 | 参数调整：程序规整→契约校验→条件→模型调整→回到程序步骤，步数上限 | capabilities/parameter_adjustment/workflows/parameter-adjustment.yaml:11、13-50（max_iterations: 20；invoke_tool、validate_contract、if、create_conversation、invoke_agent、goto） |
| 7.3 | 两个能力用到配电未用的分叉、记录表原语、带筛选映射、契约校验原语、模型可调用工具；三者合计 23 种 | kind 计数：清单审阅 11 种（含 fork_conversation、upsert_records、select_records）、参数调整 7 种（含 validate_contract）；与配电 19 种合并为 23 种；带 where 的映射只在 checklist-review.yaml:81-87（第 100 行的 where 属记录表查询）；配电 59 个工具声明全部 model_visible: false（见第五章日志） |
| 7.3 | 两个能力直接使用通用运行绑定 | parameter_adjustment/adapters/runtime.py:22-36；checklist_review/adapters/runtime.py:116-129 |
| 7.3 | 开发阶段只用模型替身测试 | tests/capabilities/checklist_review/test_checklist_review.py:124；tests/capabilities/parameter_adjustment/test_capability.py:110-330；tests/runtime/scripted_loop.py；无真实模型运行记录（02-能力迁移证据.md §1.1） |
| 表 7.3 | 引用的共享定义：参数调整只引默认回合恢复策略；清单审阅与配电另引核验意见契约 | parameter-adjustment.yaml:6-7（recovery typed-turn-recovery）；checklist-review.yaml:79（record_contract: review-finding，标准库）；配电 tasks/review-judgments.yaml:8；definitions/standard/{contracts/review-finding(s).yaml, recovery/typed-turn-recovery.yaml} |
| 7.6 | 旧版取自系统归档的较早版本 | 标签 archive/pre-report-refactor → ff1b19f；`git rev-list --count ff1b19f..8db32b4` = 166（只在日志与附录 F 版本说明中出现） |
| 7.7 | 单会话变体、全部公共输入变体、并行度为 1 变体由声明变换生成 | 实验工具，不属于本系统；清单第 10 节“声明变换脚本”（尚不存在） |

表 7.2 的 LangGraph 与开发框架两列照录蓝图第 3 节 3.1（蓝图已注明来自 T1、T2 核实条目）；删去开发框架“用量记账”格中的括号“框架回报的总用量照用”，因为在 T1 中查不到 SDK 结果消息的用量字段（grep T1 “usage／用量”无相关条目），按蓝图要求删去。

## 3 依赖“改完后”或 PR #15 行为的句子（已追加到 plan/按改完后写的清单.md“执笔登记：第七章”）

| 节号 | 句子开头 | 编号 |
|---|---|---|
| 7.2.1 第二段 | “另有渲染已有结果、提炼写作方法、预览与发布写作方法、分拣写作经验等辅助入口，它们与完整报告一样经主控智能体的通用运行工具启动，领域默认值由入口契约给出” | A1、N3 |
| 7.2.1 第二段 | “写作方法的提炼组件放在配电能力包内，不由运行时提供” | C4 |
| 7.2.1 第二段 | “它的运行绑定只把各入口分派给通用运行绑定，并为完整报告入口提供……” | N2（甲） |
| 7.2.3 第二段 | “撰稿任务因此声明依赖会话历史，超出注意力预算时也不清空历史” | PR15-4 |
| 7.3 第二段 | “并各自在主控提示片段中说明入口的用途与输入的填写方式，因此可以从主控对话启动” | X1、A1 |
| 7.4 表 7.2 | “带新输入重跑”行（未提供钩子时按入口契约或起始输入投影校验并整份替换） | A2 |
| 7.4 表 7.2 | “对外入口与主控对话”行（主控的启动、查询、续跑、带新输入重跑工具） | A1、B1 |
| 7.4 表 7.3 | 两个小型能力的“主控提示片段”行；各统计行以冻结版本为准 | X1；统计受 C4、C5、C6、D1、N1、N2、N3、N5 影响 |
| 7.4 第三段 | 领域实现按六类职责分类（不设持久化原语一类，含写作方法提炼） | N1、C4 |
| 7.4 末段 | “从代码结构看，三个已接入能力都没有编写恢复、续跑、记账与对外入口的代码……配电能力的运行生命周期没有在能力包中重写” | N1、N2、N3、A1 |

## 4 偏离蓝图之处与理由

1. “以正文为中心的协作”在 7.1.2 节定义（蓝图术语表写 7.2.2、7.6 节定义）。它在 7.1.2 节描述 LangGraph 基线时首次出现，按“首次出现处当场定义”的总规则提前；7.6 节回指。
2. 7.2.2 末段“三点说明”：蓝图要点列为“记录不用记录表与分叉／依据校验只在成文阶段／返修展开为至多三次”，复用说明又要求 old/ch5.md §5.5.3 第 2 段原文保留（原文第三点是可核对材料的构成）。本稿把原文第二、三点合为第二点，第三点写返修展开，三点全部保留，并经代码核对（ledger_tools.py:2093-2113）。
3. 7.3 节在配电未用的机制中多列“契约校验原语”（代码事实：只有参数调整使用），蓝图只列四项。
4. 7.2.1 节运行绑定的钩子多列“运行上下文”（代码事实，术语表已收此词）。
5. 表 7.3 “引用的共享定义”一行直接填写（代码事实，不随冻结统计变化），其余单元格为“—”；蓝图 3.2 节“现值”未写入正文。
6. 7.6 节“过度弃权数”写作“结论数”而非旧稿的“记录数”，因为旧版以正文为中心、没有判断记录。
7. 7.1.1 节“脱敏方式一句”写成实验设计（实验前对标识信息脱敏），具体方式未知，未编造细节；附录 F 须补。
8. 7.5、7.6 节正文低于节预算（表 7.6 承担了部分内容），7.1.2、7.1.3 节与导语高于节预算；全章正文合计在预算内。
9. 未使用 7.2.2 节建议文献中的 V24、O19、R47、R49（篇幅原因；配电方法细节移附录 E 时可用）。

## 5 交附录的事项

- 附录 E：判断记录结构与不变式、依据校验的形式化、缺口类别、各角色输入构成、成文后核对的另一模式与切换方式（7.2.2、7.2.3 节指向）。
- 附录 F：费用价目、运行唯一标记、基线接口设置与框架特性检查、三档共享工具清单、专业人员评价方法与评价表、旧版适配清单、单会话变体的注意力预算处理、脱敏方式（7.1、7.6、7.7 节指向）。
- 附录 D：组成统计口径、计入文件清单、覆盖矩阵完整版（7.4 节指向）。
