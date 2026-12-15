# 第七章核对日志（check-ch7）

对象：`ch/ch7.md`。依据：`plan/蓝图.md` 第 0、1、2（第七章）、3、6、7、8 节；`plan/按改完后写的清单.md`。代码基准 main 8db32b4，PR #15 取 origin/claude/project-thread-55y3j8；路径省略 `manyselves/` 前缀。改前稿存 `log/ch7.before-check.md`，改前清单存 `log/清单.before-check-ch7.md`。诊断脚本由 `log/diag6/` 复制到 `log/diag7/` 并改指 ch7；本次替换脚本为 `log/diag7/fix7.py`。

## 1 发现与处理

| # | 类别 | 位置 | 发现 | 证据 | 处理 |
|---|---|---|---|---|---|
| 1 | 代码事实 | 表 7.1“照片识读”行 | 写“映射”不对：照片识读的 8 个通道是并行分支中的子流程，通道内用逐项循环，每张照片先重置会话再调用模型，没有映射 | capabilities/distribution_reporting/workflows/distribution-photo-reading.yaml:44-145（parallel、join）；distribution-photo-reading-lane-1.yaml:27-50（for_each、reset_conversation、invoke_agent）；配电含 map 的工作流只有 extract-template-skills、ledger-chief、ledger-joint-draft、ledger-rows-finish、report-ledger | 改为“逐项循环与会话重置（每张照片一个新会话）”，术语与第三章“逐项循环”一致 |
| 2 | 代码事实 | 表 7.1“成文后核对”行、7.2.2 第五段、图 7.1 绘图说明 | “按单元并行”不对：默认联合核对按核对批次映射，每批至多 8 个单元（小节计 2 个），各批并行 | runtime/ledger_tools.py:186-200（JOINT_MAX_UNITS=8、SECTION_UNITS=2，注释“several reviews side by side”）；workflows/ledger-joint-draft.yaml:88-97（map，key_field review_id，workflow ledger-joint-review）；ledger-joint-review.yaml:14（create_conversation） | 三处改为“分批并行”；正文改为“按核对批次映射、各批并行，每批在新会话中对照记录检查若干小节与综述条目” |
| 3 | 代码事实／跨章一致 | 表 7.2“带新输入重跑”行运行时列 | “按依赖重算”与第四章 4.7.2 节矛盾：重执行是程序步骤的前缀回放加回合记忆，4.7.2 节明写“比按依赖重算粗” | ch/ch4.md 4.7.2 节；runtime/step_memo.py 模块说明 1-24 | 改为“按步骤记忆与回合记忆复用未受影响的部分” |
| 4 | 代码事实 | 表 7.2“用量记账”行运行时列 | “成本投影”无依据，易读成费用预测：用量账本汇总不自行定价，费用由投影层按运行汇总 | runtime/usage_ledger.py:360-369（summarize：“without inventing provider prices”，分组 stage/task_id/agent_id 等）；application/workflow_projection.py:376-381（get_cost）；webapi/routes/workflows.py:305 | 改为“逐次请求的用量账本，按阶段、任务与智能体分组汇总，按运行汇总费用” |
| 5 | 代码事实 | 7.2.3 第一段末 | “判断记录子流程之前的步骤输入未变，按通用规则复用”只在只有修改要求时成立；资料更新时修订钩子重新冻结输入，按前缀回放规则程序步骤全部重跑，只有输入未变的模型回合可回放 | runtime/ledger_report.py:69-111（docstring：“with new_inputs … the steps that read them run again”；104-109 重新冻结）；ch4 4.7.2 节前缀回放规则 | 拆成两种情形分别写；结论句保留 |
| 6 | 代码事实 | 7.2.2 第三段 | “每组在一个按键找回的会话中逐条提交判断记录”不准：判断时以组键新建会话，关联与返修再按键找回；判断一次提交本组的判断集合 | workflows/ledger-module-judgment.yaml:13-26（create_conversation author，key_variable item_key；output ledger_judgment_set）；ledger-module-relate.yaml:14、ledger-module-settle.yaml:42（resolve_conversation author） | 改为“在一个以组键创建、此后按键找回的会话中提交本组的判断记录” |
| 7 | 代码事实 | 7.3 第一段 | “只把被判为阻断的条目送回”易误读为判定结论为阻断；实际筛选的是核验意见的严重度 | capabilities/checklist_review/workflows/checklist-review.yaml:75-91（record-review 写 review_items；rework 的 where severity eq blocking） | 改为“只把核验意见为阻断的条目送回” |
| 8 | 代码事实 | 7.3 第二段 | “两者用到了……契约校验原语和模型可调用的工具”读作两者各自都用；契约校验原语只有参数调整用，模型可见工具只有清单审阅用 | parameter-adjustment.yaml:19-23（validate_contract）；checklist_review/tools/search-document.yaml（model_visible: true，全仓库唯一，见 check-ch6 第 5 条） | 改为“两者合起来用到了” |
| 9 | 写法／一致性 | 7.4 末段末句 | 句子不通（“结论只对……机制下，……”），且“两个小型能力只经模型替身检验”与 7.1.1、6.6 节“清单审阅另以真实端点运行”冲突 | ch7 7.1.1 第二段；ch6 6.6 | 拆为三句：只对经真实运行检验的机制下结论；参数调整只经替身检验；清单审阅的真实端点运行只报执行、纠正与开销指标 |
| 10 | 登记遗漏 | 7.7（4） | “只用通用原位重执行”即配电以不带修订钩子的绑定带新输入重跑，依赖 A2，第七章登记未列（附录 F 已列） | runtime/generic_binding.py:297-298 | 清单“执笔登记：第七章”补一行（A2） |
| 11 | 登记遗漏 | 表 7.3 | 配电声明统计还受 D5（自带恢复策略文件）与 PR15-7（照片识读 9 个工作流的恢复策略列表）影响，原登记未列 | capabilities/distribution_reporting/recovery/current-reporting-recovery.yaml；workflows/distribution-photo-reading-lane-1.yaml:5-6（main 列名该策略，PR 分支改为 typed-turn-recovery）；无任务引用该策略 | 清单补一行（D5、PR15-7）；正文“引用的共享定义”一行只列共享定义，现代码下成立，不改 |

修改数：正文 9 条发现对应 11 处替换（第 2 条三处），清单补登 2 行。

## 2 核对无误、未改的断言（抽查记录）

- 完整报告入口顺序与“不调用模型的预处理”：workflows/full-report.yaml:27-110；distribution-reporting-preparation.yaml、distribution-evidence-readiness.yaml 中 invoke_agent 计数为 0。
- 证据就绪性：request_input 一处（distribution-evidence-readiness.yaml:39）；默认策略 draft 时 route continue（domain/evidence_readiness.py:95-110）。
- 辅助入口：capability.yaml:14-18 有 full-report、render-existing、extract-template-skills、triage-writing-lessons；“预览与发布写作方法”入口、通用启动工具按 A1、N3 登记（原登记行仍对应）。
- 原语种类：对各能力 workflows/*.yaml 的 kind 计数，配电 19 种、清单审阅 11 种、参数调整 7 种，合并 23 种；kernel/workflow/models.py:10-35 共 25 种。
- 运行绑定四项：runtime/ledger_report.py:125-145（start_input、rerun_input、frozen_inputs、run_context）。
- 依据校验与可核对材料：runtime/grounds.py:22-61；ledger_tools.py:1608、2093-2113、3314、3529；chief_fact_packets.py:467 另并入本批材料，而 packet_material 只含判断行与槽位（420-433），不含照片与知识条文，句意成立。
- 两视角并行与新会话：report-ledger.yaml:107-143（parallel modules/cross，max_concurrency 2）；ledger-module-review.yaml:13、ledger-cross-review.yaml:14（create_conversation）。
- 返修至多三次、无回边：ledger-module-settle.yaml:41-139。
- 修正记录回原判断会话：ledger-row-fix.yaml:14（resolve_conversation author）。
- 缺口类别由程序依所引记录归类：runtime/gap_entries.py:1-28。
- 修订影响分析与沿用终稿：runtime/report_revision.py:1-23。
- 撰稿依赖历史：PR 分支 tasks/write-section.yaml:41（needs_history: true）；main 上成文阶段另有 chief-chapter-1、chief-chapter-4、revise-sections 等 7 个任务声明依赖历史，表 7.1“依据记录成文”与“按角色选取输入”两行的“历史需求”在现代码下也成立。
- 注意力预算与窗口：runtime/definition_agent.py:234-275（超预算且不依赖历史时改开新会话，仍超窗口则本地失败），7.7（1）的说法成立。
- 共享字段前置与首项先行：judge-module.yaml:8（static_first）；report-ledger.yaml:38 等（lead_seconds）；归档版本 ff1b19f 中 git grep 无 static_first、lead_seconds，7.6 节“旧版没有这两项机制”成立。
- 并发失败不取消同级：runtime/workflow_host.py:373-379、595-597（gather return_exceptions=True）；信号量 317、479。
- 工具按能力命名空间绑定：runtime/tool_adapter.py:131-183。
- 清单审阅流程与参数调整回路：checklist-review.yaml:17-131；parameter-adjustment.yaml:11-50（max_iterations 20）；两者运行绑定直接构造 GenericCapabilityRuntimeBinding（parameter_adjustment/adapters/runtime.py:22-33；checklist_review/adapters/runtime.py:116-129）。
- 引用键 35 个全部在 thesis.bib，未新增文献。

## 3 主线与写法自查（改后）

- 主线：7.4 节以表 7.2–7.5 论证“运行时集中承担、能力包只写声明与领域工具”；配电的判断记录为中心的协作在 7.2.2 节明确为能力层方法，依据校验写明“没有通用对应”，“同一结论只存一份”写明不是运行时保证。
- 无第二个能力、计算型例子与【待定】占位；“缓存”只在 7.1.1、7.1.2 节作实验控制、7.7 节写“不使用缓存方面的指标”，没有写成创新，也没有以命中为中心。
- 无“无缝”“零改动”“突破”“首次”“质的飞跃”“中心化”“残留”“修复”“尚未实现”“改完后”。
- style/diag 脚本（log/diag7）：自造代号 0；粗体段首 0；正文分号 0；超 100 字句 0；占位 14 处均规范（5 个独立段【待补：实验结果】、8 个句中【待补：××】、小结 1 个【待补：实验结论】）；拉丁词只有框架名、模型名、MAST 与公式符号，无代码标识符、文件名与提交号。
- 篇幅：正文段落 7 068 汉字（预算 7 000，+1%），表格 2 437。

## 4 遗留

1. 7.2.3 节“只有修改要求时，这些步骤的输入与上一版相同，直接复用”依据修订钩子的模块说明；按设计假设，工作区文件清单一有变化程序步骤就全部重跑，冻结前宜在替身上确认只带修改要求的重跑确实跳过判断记录之前的程序步骤（4.9 节原位重执行实验可顺带检验）。
2. 7.2.1 节“19 种原语”、7.3 节“23 种”须在 N3 新增发布入口后重算（预计不变）。
3. 7.7 节单会话变体写“由同一智能体定义承担、顺序相邻的调用共用一个会话”；配电全部任务都由同一个智能体定义承担，声明变换脚本须另以“顺序相邻”与所在子流程界定合并范围，附录 F 宜写明。
4. 7.1.2 节“本文没有选用 AutoGen，因为它的直接后继就是微软智能体框架”理由不完整（后者同样未作基线），建议作者决定是否补半句“其声明式工作流已在 1.3 节比较”。
