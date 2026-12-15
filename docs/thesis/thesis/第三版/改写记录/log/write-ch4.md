# 第四章执笔日志

产出：`thesis3/ch/ch4.md`（第四章 统一运行时的执行、会话与恢复）。依据：`plan/蓝图.md` 第 0、1（贡献（2）差别句）、2（第四章各节）、6（中断恢复、原位重执行两行）、7、8、11 节；复用 `old/ch3.md` §3.1、§3.4（含图 3.1、3.2）、§3.5 第 3 段、§3.6.1、§3.6.3、§3.3.4 末段、§3.7、§3.8.3、§3.8.5，`old/ch6.md` §6.1.2 第 3 段。代码基准 main 8db32b4（只读），PR #15 行为取自 origin/claude/project-thread-55y3j8；路径省略 `manyselves/` 前缀。

## 1 篇幅

口径同 write-ch2：去掉引用键与公式，计正文段落与表格汉字，不计标题与绘图说明。

| 项 | 汉字 |
|---|---|
| 正文段落 | 7 781 |
| 表格（表 4.1、表 4.2） | 352 |
| 合计（预算 7 600） | 8 133（+7.0%，在 ±8% 内） |
| 绘图说明（不计） | 588 |

分节（含表）：导语 133；4.1 611（600）；4.2 879（1 000）；4.3 628（700）；4.4 630（800）；4.5 803（700）；4.6 1 131（1 200）；4.7 1 361（1 200）；4.8 626（800）；4.9 1 155（500＋表）；4.10 176（100）。

## 2 核对过的代码依据

| 正文位置 | 断言 | 依据（文件:行） |
|---|---|---|
| 4.1 第三段 | 续跑依据保存的冻结计划；定义或代码变化自动转原位重执行 | runtime/generic_binding.py:232-276（262-265 两个 rerun 分支）；runtime/workflow_host.py:129-132（load_plan，首次 save_plan） |
| 4.2 式 (4.1) | 转移函数在深拷贝上工作；四种事件；至多一个效果；控制事件 | kernel/workflow/transitions.py:70-76（WorkflowTransition）、103-227（112 model_copy(deep=True)；StartWorkflow、CompleteNestedExecution、ActionFailed、成功事件四分支） |
| 4.2 第二段 | 开始事件跳过已完成动作；失败事件先合并部分结果；条件、多路条件、跳转、逐项循环就地求值并计控制步，超上限失败 | transitions.py:113-121（reuse_completed=True）、127-135、176-224（196 control_steps、197-206 max_iterations） |
| 4.2 第三段 | 宿主首次保存计划、按定义快照恢复定义与契约；先保存再执行效果；并行、汇合、子流程、映射由宿主实现；出错送失败事件并立即保存；事件日志不参与恢复 | runtime/workflow_host.py:121-243（129-148 计划与快照；156-158 transition 后 save；213-243 失败分支 save）、244-301（_execute_action 分派）；runtime/state_store.py:73-79（原子写）；恢复路径只读 state 与 plan（generic_binding.py:232-276），不读事件 |
| 4.2 第四段 | 回放阶段节流（2 秒）、映射条目至多每秒保存、非 RUNNING 立即保存 | workflow_host.py:999-1044（interval 2.0；366-380 等价逻辑在 1023-1038）；50（MAP_CHECKPOINT_SECONDS=1.0）、496-516；generic_binding.py:544（save_sparingly=memo.replaying） |
| 4.3 第一段 | 并行分支复制变量与会话、执行到汇合、信号量为推导并行度；映射按键取条目（可带筛选）、写入条目与键与输入变量、并发为声明上限；父状态视图保存 | workflow_host.py:303-449（313-317、331-341、343-354）、451-645（466-474 map_items where、479 信号量、554-569 子状态初值、516 _checkpoint_view） |
| 4.3 第二段 | 失败不取消同级，全部结束后上报；映射错误变量部分容错 | workflow_host.py:372-401（gather return_exceptions、_ParallelWorkflowExecutionError）、593-640（631-639 errors_variable） |
| 4.3 第三段 | 回合内只读且并行安全的一批工具调用才并发 | runtime/loops/agent_loop.py:3337-3375（side_effect=="pure_read" 且 parallel_safe） |
| 4.3 第三段 | 带标记的取消传到分支、条目与子进程，进程组终止后返回 | runtime/run_lifecycle.py:123-145（RUN_CANCEL_REQUESTED）；workflow_host.py:189-211；runtime/subprocesses.py:1-8 |
| 4.3 第四段 | 一个运行内程序步骤串行 | runtime/step_memo.py:22-23（文档）、493-523（async with self._lock） |
| 4.3 第四段 | 映射两个能力使用；并行与汇合、子流程只有配电使用 | 脚本统计：kind: map 出现于 checklist_review（1 个文件）与 distribution_reporting（5 个文件）；parallel/join/subworkflow 只出现于 distribution_reporting |
| 4.4 第二段 | 会话记录是状态变量；每次调用结束（成败）都保存历史；同键取回 | kernel/executors/base.py:303-315（create_or_resolve）、586-596（conversation 写回变量）；kernel/conversations/registry.py:81-87；runtime/definition_agent.py:383-385（finally _save_history）；runtime/conversation_history.py:1-6 |
| 4.4 第三段 | 分叉只记谱系；子会话首次调用取源会话活会话消息或保存的历史 | registry.py:89-111（fork 只设 forked_from）；definition_agent.py:597-611 |
| 4.4 第三段 | 分支、条目新建的会话以“动作[键].变量”合并回父状态；重置生成新身份 | workflow_host.py:441-444、642、871-894；registry.py:128-153 |
| 4.4 第四段 | 压缩后的工作集去掉系统提示即为历史，逐出内容只以交接摘要保留，同批只摘要一次 | 〔PR15-1〕PR #15 015de8a（definition_agent.py 文档与 _settle 改为按请求定位）、cf8a561 |
| 4.5 第一、二段 | 每任务注册提交工具，参数模式为输出契约，到达即校验、作为终止信号；执行器写入前再校验；多契约智能体用只声明对象的统一提交工具 | runtime/tools/submit_result.py:33-122（GENERIC_SCHEMA、generic 分支、__call__ 校验）；kernel/executors/base.py:585（output_contract.validate）；runtime/definition_agent.py:545-595（注册）、775-778（_generic：len(set(agent.produces))>1） |
| 4.5 第三段 | 8 种事件、5 种动作；未声明事件报错；默认策略 | kernel/recovery/models.py:9-25；kernel/recovery/controller.py:19-55（30-33 RecoveryPolicyError）；definitions/standard/recovery/typed-turn-recovery.yaml |
| 4.5 第三段 | 编译时检查任务引用的策略在工作流声明的范围内 | 〔PR15-7〕PR #15 ff64868（_validate_recovery_scope） |
| 4.5 第四段 | 无进展：无新增模型或工具事件；运行时写入的摘要与提示不计；片段内被移出的新事件计入 | definition_agent.py:781-825（_ProgressObserver、_INTERNAL_TAGS 跳过）；〔PR15-8〕PR #15 0efb260、c3cb429 |
| 4.5 第四段 | 必需上下文超窗时回合以错误结束 | runtime/agent_execution.py:397-515（沿用 old/ch3 §3.6.3 已核对口径）；definition_agent.py:262-274（注意力预算超窗本地失败） |
| 4.6.1 第一段 | 请求按错误类别有界重试，不可重试错误上报 | runtime/loops/agent_loop.py:3175-3190（classify_runtime_error、_MAX_PROVIDER_RETRIES、policy.retryable）；providers 中 max_retries=0（集中在循环） |
| 4.6.1 第二段 | 已完成分支、条目只留结果、会话、产出；映射完成后清子状态；续跑取回已完成、从子状态继续未完成 | workflow_host.py:326-330、518-521（已完成直接返回）、897-909（_completed_nested_state_snapshot）、643（map_state_updates={id:{}}）；transitions.py:89-93 |
| 4.6.1 第四段 | 按启动顺序回放；超步检查点；节点拆细 | 文献 C40、D8、O3、O1（O3 的口径取自文献调研 T2-工作流编排与声明式定义.md 第 73、78 行：interrupt 恢复时节点从函数开头重跑） |
| 4.6.2 第一段 | 最深失败定位、“映射动作[键]→子动作”路径；五类失败；temporary 与 model 可重试 | runtime/run_failure.py:62-152（_deepest 106-152；_classify 79-101）；〔D4〕现代码另有 stopped 类（:11-12、43、93-94），正文按删除后写五类 |
| 4.6.2 第一段 | 可重试类别有界自动续跑；用尽或不可重试时通知主控 | application/run_supervisor.py:1-12、38-56（max_auto_resumes=2）、106-129 |
| 4.6.2 第二段 | 用户取消以被取消结束、可续跑；进程退出不判失败 | workflow_host.py:189-211（只有带标记的取消为终态）；run_failure.py:80-81（cancelled）；application/main_run_tools.py:53-60（续跑工具） |
| 4.6.2 第三段 | 等待项字段；输入按冻结计划契约校验，沿嵌套路径恢复；映射条目不能请求输入；生产声明只有配电一处 | kernel/executors/base.py:610-657；kernel/workflow/input.py:24-226（105-136 叶子校验、138-226 嵌套路径）；generic_binding.py:212-230（restore_plan_definition_registry 取契约）；workflow_host.py:578-583；request_input 只出现在 capabilities/distribution_reporting/workflows/distribution-evidence-readiness.yaml |
| 4.7.1 | 三种触发；代码指纹含实现模块的包内导入闭包与除定义目录外的非代码数据文件；归档原因三种；冻结输入跨版本保留且只有配电登记 | generic_binding.py:244-276、278-325、390-415（version.json reason）、608-650（_step_code、_code_changed）；step_memo.py:159-226（module_closure、_definition_dirs、package_data_digest）、264-268（code_digest）；application/workflow_projection.py:248-287（recompute → rerun，reason 为默认 "rerun"）；capabilities/distribution_reporting/runtime/ledger_report.py:145（frozen_inputs=KEPT_ON_RERUN，唯一登记） |
| 4.7.2 第二段 | 步骤记忆五部分指纹；只记录成功执行；前缀回放、写回与删除文件 | step_memo.py:1-24、300-373（key 351-373）、84-104（_listing：路径、大小、修改时间）、436-458（_restore）、491-523（invoke：未命中即 replaying=False） |
| 4.7.2 第三段 | 回合记忆指纹为模型所见全部内容；与位置、编号无关；还原回合后历史；列工具的任务不回放；只回放当前模型；须通过当前契约 | runtime/agent_memo.py:1-12、90-136；definition_agent.py:278-297、437-470（452-454 task.tools、458-459 current_model_only、460-463 契约校验、465 history_after） |
| 4.7.3 | 修订钩子；投影与契约二选一；先归档、校验失败恢复 | generic_binding.py:181-198、286-308；〔A2〕无钩子时现为拒绝（297-298） |
| 4.8 | 四个主控工具、通知、提示片段拼接、对外接口、前端两类显示与显示名 | 〔A1、A2、B1〕application/main_run_tools.py:17-95（现只有查状态与续跑；查状态现返回状态、失败、自动续跑次数、版本）；application/run_supervisor.py:106-129、184-200（通知现无产出摘要）；runtime/prompts/loader.py:70-81（片段拼接，现行为）；application/workflow_projection.py:149-207（列表、输入模式、启动）、232-321（提交输入、续跑、重跑按运行编号定位）；webapi/routes/workflows.py:120-340（能力、工作流、输入模式、启动、运行列表、提交输入、续跑、取消、产出、费用、事件、进度）；〔B2〕frontend/src/features/runs/RunInteractionFeed.tsx:276-295；〔C6〕frontend/src/features/reporting/reporting-run-presentation.ts；〔N3〕capabilities/distribution_reporting/adapters/main_tool.py:64-192 |
| 4.9 | 参数调整无映射、有回边 | capabilities/parameter_adjustment/workflows/parameter-adjustment.yaml（normalize→validate→if→adjust→goto，max_iterations: 20） |

## 3 依赖“改完后”或 PR #15 行为的句子（已追加到 `plan/按改完后写的清单.md` 末尾“执笔登记：第四章”）

| 节 | 句子开头 | 编号 |
|---|---|---|
| 4.4 第四段 | “无论这一替换发生在回合中的哪个位置，替换后的工作集去掉系统提示就成为该会话保存的历史……” | PR15-1 |
| 4.5 第三段 | “……编译时检查任务引用的策略不超出这一范围” | PR15-7 |
| 4.5 第四段 | “运行时自己写入的摘要和提示不算进展，而本片段内产生、随后又被移出工作集的新事件仍算进展” | PR15-8 |
| 4.6.2 第一段 | “把失败分为五类……” | D4 |
| 4.7.3 第一段 | “能力未提供时，运行时以新输入整份替换起始输入，与启动运行走同一路径……新输入不合格时，归档的旧版本原样恢复” | A2 |
| 4.8 第一段至（4） | 四个通用运行工具（启动运行、查询运行状态含已发布的产出、续跑、带新输入重跑），新运行绑定到当前对话 | A1、A2、B1 |
| 4.8 第二段 | “完成通知附带结构化产出的摘要” | B1 |
| 4.8 第三段 | “能力为主控提供的只有一段主控提示片段……领域默认值则由入口契约中的默认值给出……能力包本身不提供主控工具……接入新能力时不需要为主控增加工具” | A1、N3、X1 |
| 4.8 第四段 | “产出按值与文件两类返回和显示，值以键值或表格的形式呈现” | B2、B6 |
| 4.8 第四段 | “工作流与步骤的显示名由能力声明提供，运行页据此显示进度” | C6 |
| 4.8 第四段 | “新能力无须编写接口与前端代码，即可被启动、查询和交互” | A1、B2、C6 |
| 4.9 原位重执行实验 | “带新输入重跑时，清单审阅与参数调整走默认的修订路径” | A2 |

其余代码断言均按现代码事实写（第 2 节）。

## 4 偏离蓝图之处与理由

1. 4.3 节“映射有两个能力使用”是补充的使用面说明（蓝图只要求注明并行与汇合、子流程只有一个能力使用），据脚本统计写入，避免读者以为映射也只有一个能力使用。
2. 4.3 节把并行与映射的并发上限分开写：并行取编译推导的并行度，映射取声明的上限（未声明时不限）。蓝图写“推导的并行度或声明上限”，代码中映射不读推导值（workflow_host.py:479），按代码写。
3. 4.5 节默认策略的映射写了一句（未提交与输出无效→纠正、截断与片段上限→续写、无进展→停止），取自共享定义库；蓝图未要求，但它说明“未声明事件直接报错”在实际能力中不构成负担。
4. 4.6.1 节命题编号为“命题 4.1”；内容在蓝图“续跑后已完成条目的结果与中断前相同”的基础上加了前提（冻结计划与步骤代码未变）和条目内部已完成动作一句，前者是为了与 4.7 节的自动转重执行一致。
5. 4.6.2 节没有写“映射条目中不能请求输入”的理由（代码只报错不说明原因），只写行为；设计假设第 9 项（映射条目中不能请求人工输入）照写为行为，局限归 8.2（4）。
6. 4.7.1 节把蓝图“应用包内全部非代码数据文件”写成“应用包内除定义文件以外的全部非代码数据文件”，依据 step_memo.py:182-209（_definition_dirs 排除定义目录与 gui）。
7. 4.9 节：参数调整没有映射，中断注入点改为“第二轮迭代的模型回合中”；表 4.1 中参数调整不单列两种离线模拟（与动作级续跑相同），表注写明；表 4.2 参数调整的变更写作“任务定义”“工具实现”（它只有一个任务与一个工具，无上下游之分）。表 4.2 增加“全量重跑的执行步骤”一列，以便与原位重执行对照（蓝图条件含全量重跑）。
8. 第四章是通用章节，“配电”只在 4.9 节作实验载体出现：正文一次、两张表各一次（表中同一能力只在首行写名称）。蓝图“每个二级节至多一次”按正文计；表中出现两次，因表需逐行标注实验载体。如须严格执行，可把两张表的能力列改为表注说明行序。
9. 4.2 节保存间隔写“每隔数秒”“至多每秒”，具体值放附录 C（附录执笔时补：回放 2 秒、映射 1 秒）。4.6.2 节自动续跑次数（2 次）与间隔（5 秒）同样放附录 C。
10. 缓存与压缩：本章正文未出现“缓存”“压缩”二词。4.4 节第四段与 4.5 节第四段用“替换为交接摘要”“移出工作集”表述（约 160 字计入全文 5.6 节以外 300 字的额度）。

## 5 文献

本章所用键：O62 O63 D8 D9 D10 D16 O40 D20 C40 O3 O1 D31 R20 R21，均已在 thesis.bib 中（O3 为第一章执笔时新增）。本章没有新增文献。

## 6 自查（蓝图第 11 节）

- 代号、粗体段首、代码标识符、文件名：无（拉丁词只有 JSON、REVISE、SHIELDA 与公式符号）。
- 每句分号不超过 1 个、超过 100 字的长句：脚本检查无。
- 每段“x.y 节”指向至多一处：脚本检查无超出。
- 场景词：配电、报告只在 4.9 节作实验载体；无“资料、审查、返修、成文、正文”等。
- 只有一个已接入能力使用的机制都已注明：并行与汇合、子流程（4.3）、人工输入的生产声明（4.6.2）、冻结输入（4.7.1）、修订钩子（4.7.3）。
- 实验小节：两张空表、表前引导语、两个独立成段的【待补：实验结果】；小结有【待补：实验结论】。
- 篇幅 +7.0%，在 ±8% 内。
- 无“无缝、零改动、突破、中心化的系统、缓存命中保证、一期、跨期、按期”。“首次”只作“首次执行时”的时间义。
- LangGraph 恢复句写了“同一超步中已成功节点的写入”被保留，差别只落在未完成条目内部与无须拆分节点（4.6.1）。
