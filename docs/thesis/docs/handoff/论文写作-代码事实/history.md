# 架构演进与基线

## 概括
仓库共 357 个提交，最早一个在 2026-07-16，但它是一次“导入式”的根提交：项目原名 autoreport，7-16 时已经有约 6 千行报告代码，更早的历史不在仓库里。全仓共有五个根提交：231fbb8（07-16）、e15706f（08-04）、c253760（08-12）、0c03706（09-09）、9a639ca（10-11）。系统演进可以分成三步。第一步，2026-07-16 到 08-26，业务里有一个 Python 调度器 ReportWorkflowRunner，代码在 core/reporting/workflow.py，长度从 446 行涨到 8,470 行。它按固定顺序跑一条“以自然语言正文为中心”的流水线：五个模块作者并行写正文 → 每个模块由审查员读正文、提意见，作者修改后再复审 → 跨模块审查 → 总编整合 → 终审 → 渲染。第二步，大约 08-18 到 09-20，把这套逻辑抽取成“通用声明式内核/运行时 + 能力包”：用 YAML 文件定义工作流，再编译成冻结的执行计划，由无状态内核和通用宿主执行。这条线 09-09 以无父提交的方式导入，09-17 合并，09-20 以 PR #4（a2f5b31）进入主线，旧的 core/reporting 整体删除。但流水线本身仍以正文为中心，只是改写成了 YAML。第三步，10-20 的 8411956 把整份报告改成“先建结构化判断台账、再成文”的流程（report-ledger），10-22 的 83e24b9 删除了旧的模块/跨模块/总编/终审流水线（495 个文件，删掉 56,369 行），10-24 分批合入 main。远端没有 report-ledger 分支，但有几个归档标签可以当基线，其中 archive/pre-report-refactor 指向 ff1b19f，即旧流程在新运行时上的最后状态。

## 机制

### 以正文为中心的多阶段串行审改流程（旧流程，对照基线）
- 问题：把多源现场资料写成一份多章节的工程评估报告，并通过多级审查保证正确与一致
- 机制：阶段顺序是：准备 preparation → 任务分派 dispatch → 模块写作与审查 module-work → 跨模块审查 cross-module-review → 总编 chief-edit → 终审 chief-editor-audit → 交付 delivery。（1）五个模块作者 module-2.x-specialist 并行写正文，同时附带 claims 等结构化信息；（2）每个模块配一名证据审计员 evidence-auditor，读正文和证据后提出意见，作者在同一会话里修改，同一审查员复审，形成“意见—回应—裁决”的闭环；（3）全部模块完成并汇合后，由跨模块审查员 cross-module-reviewer 按模块（owner）分工审查一致性，再把修改派回作者，修改后还要做局部审查和复审；（4）总编 chief-editor 按第 1/3/4 章写综合正文；（5）终审员 chief-editor-auditor 审全文，必要时让总编修改并复审，默认最多 3 轮；（6）用确定性程序渲染 DOCX。当时的智能体还可以互相发自由文本消息（query_peer/reply_peer）。
- 依据：git show 488d1e2:manyselves/core/reporting/workflow.py 中的 ReportWorkflowRunner.run（第 1193–1384 行）、_module_pipeline（第 5602 行）、_cross_review（第 5895 行）、_chief_edit（第 6463 行）、_final_review_loop（第 7639 行）；review_lifecycle.py:1107 中的 run_module_review；角色定义在 488d1e2:manyselves/templates/reporting/agents/*.md；最早的版本见 231fbb8:autoreport/core/reporting/workflow.py（446 行，阶段提示语在第 67–99 行）
- 建议位置：第4章 问题分析（4.1 早期流程结构）；第6章 对照基线

### 业务内嵌的命令式调度器及其复杂度增长
- 问题：流程控制、恢复、预算、领域逻辑都写在同一个 Python 类里，越改越难，也无法复用到别的领域
- 机制：ReportWorkflowRunner 一个类里同时管：阶段顺序、断点恢复（RecoveryStateStore、StageRecoveryCoordinator）、成本边界（ReportingRunBudget）、模块并行（_run_module_lanes）、审查生命周期和渲染交付。代码规模（行数用 git show 加 wc 统计）：workflow.py 在 07-16 是 446 行，07-27 是 3,400 行，08-01 是 4,925 行，08-12 达到峰值 10,608 行，08-26 是 8,470 行；同期 core/reporting 下全部 .py 文件从 6,097 行增长到 51,779 行。
- 依据：在 231fbb8、c065cb5、3babc0c、c253760、962aab7、a948d1c、488d1e2 这些版本上执行 git show <rev>:<path> | wc -l；488d1e2:manyselves/core/reporting/workflow.py 第 163–473 行是检查点、恢复和预算相关的类
- 建议位置：第4章 4.2 命令式调度的可维护性问题

### 声明式工作流运行时的三层分离（无状态内核—通用运行时—能力包）
- 问题：让执行引擎与具体业务解耦：同一个内核可以承载多个能力包，控制流交给定义文件管理
- 机制：处理链为：能力包文件 → 定义加载与注册 → 工作流编译器（解析引用、校验变量的定义与使用、校验合同兼容、检查控制流和终点可达性、冻结计划与定义快照）→ ResolvedPlan → 无状态内核 transition(plan, state, event) -> (state, effects) → 通用宿主 WorkflowRuntimeHost 执行动作 → 状态、恢复与事件。内核不做 I/O，不认识任何领域词汇；Python 只实现确定性工具和智能体调用的具体步骤。设计阶段对 Microsoft Agent Framework、LangGraph、Burr、Temporal/Restate 做过评估，结论是只作参考，不引入为生产依赖。为了证明内核确实与业务无关，另外做了 parameter_adjustment、checklist_review 两个中立能力包。
- 依据：历史规范 feed7f1^:docs/architecture/AI_NATIVE_RUNTIME_EXTRACTION_PLAN.md（§2.1、§5 的编译十步、§15 完成定义）；feed7f1^:docs/research/DECLARATIVE_RUNTIME_LANDSCAPE.md；当前代码 manyselves/kernel/workflow/{compiler.py,transitions.py,models.py}、manyselves/runtime/workflow_host.py、manyselves/capabilities/{checklist_review,parameter_adjustment}
- 建议位置：第3章 运行时架构设计；第4章 4.2 抽取动机

### 兼容式抽取与语义轨迹对照（迁移方法）
- 问题：迁移过程中要保证旧行为不被改坏
- 机制：迁移先从“兼容式抽取”开始（WP-00 到 WP-12）：旧调度器仍是默认路径，同时定义一组与业务无关的语义事件词表，包括 workflow.started、action.started、conversation.created、agent.invoked、tool.invoked、contract.validated、branch.selected、action.completed/failed、workflow.completed、output.published。在两个独立的临时工作区里用脚本化的智能体回放同一段模块审查流程，要求事件序列完全一致；同时用导入边界测试禁止内核依赖业务包。后来目标改成“最终架构收敛”（FA-00 到 FA-07）：不再保留旧路径，删除旧调度器、Facade 和双路径选择器。
- 依据：feed7f1^:docs/implementation/WP_00_LEGACY_BASELINE.md；当前的 manyselves/runtime/semantic_trace.py；feed7f1^:docs/implementation/RUNTIME_EXTRACTION_STATUS.md 中 “Why the prior completion claim is reopened” 与 “FA work package progress” 两节
- 建议位置：第3章 3.x 迁移与一致性验证（可作为一小节）

### 以结构化判断台账为中心的“先判断、后成文”流程（新流程）
- 问题：旧流程有三个问题：一致性只能靠审查员通读全文，输入随正文增长而超出窗口；同一观测被多个模块重复判断；审改轮次没有上限
- 机制：report-ledger 工作流：程序准备上下文 → 按判断组并行“判断”（map，max_concurrency=8），每组提交结构化判断行（disposition、evidence_status、gap、risk_level 等字段）→ 程序建立台账并做程序核查 → 作者在自己的判断会话里做“关联” → 两路审查并行：模块审查（同模块的行及其依据的同类案例），以及跨模块审查（核对已有关联、提议遗漏的关联）→ 作者一次性修订（settle）→ 程序定稿台账，生成论述主线 → 成文：默认是写作和总编之后做联合编辑与事实核查（joint），也可以切回分开模式（separate）→ 先修改受影响的判断行，程序把修改传播到所有引用它的段落，再由总编和各作者各修改一次 → 程序组装并交付。
- 依据：manyselves/capabilities/distribution_reporting/workflows/report-ledger.yaml（全文）；tasks/judge-module.yaml、tasks/review-cross-module.yaml；runtime/ledger_tools.py、runtime/ledger_stage_tools.py；切换提交 8411956（2026-10-20），旧流程删除 83e24b9（2026-10-22）
- 建议位置：第5章 协同与核验机制；第6章 新旧流程对比

### 由内核原语支撑的批量映射与会话分叉
- 问题：台账流程需要“按条目并行、每条一个会话、可以断点续跑”，而 09-20 版本的内核没有这种原语
- 机制：10-20 给内核新增了 map（每个条目执行一个子工作流，结果按键收集，每个条目单独存检查点，同一运行恢复时复用已完成的条目）、fork_conversation（从源会话分叉出新会话）、upsert_records/select_records（键控记录表），同时新增由定义驱动的通用智能体调用器和统一的运行生命周期。09-20 版本的 ActionKind 只有 21 种，没有 MAP、FORK_CONVERSATION 和两个记录原语。
- 依据：git show a2f5b31:manyselves/kernel/workflow/models.py 与当前 models.py 的 ActionKind 对比；提交 682fe34、add73b2、a9a0635（均为 2026-10-20）
- 建议位置：第3章 状态演进与并发编排

### 面向前缀缓存的请求组织与首请求预热
- 问题：同一批次的请求共享大段材料，如果首批请求同时发出，服务端还没写好前缀缓存，就无法复用
- 机制：（1）任务定义的字段 static_first/shared_fields 决定消息顺序：先放共享材料，再放任务说明、约束和输出 Schema，然后是可变上下文，最后是本条输入（definition_agent.py:713–718）；（2）map 动作可以声明 lead_seconds：先单独发出一个领头请求（判断组按材料量从大到小排序，最大的一组领头），等它的首个 token 返回后再等 LEAD_CACHE_SETTLE_SECONDS=3 秒，其余条目才启动；等待时间不超过 lead_seconds（workflow_host.py:484–545；prefix_lead.py）；（3）在会话历史的最后一条消息上加滚动缓存断点，可变的任务状态放到末尾（agent_loop.py:861–878）。
- 依据：manyselves/runtime/definition_agent.py:713；manyselves/kernel/definitions/models.py:139–153；manyselves/runtime/workflow_host.py:48,484–545；manyselves/runtime/prefix_lead.py；manyselves/runtime/loops/agent_loop.py:861；report-ledger.yaml 中各 map 的 lead_seconds: 30
- 建议位置：第4章/第5章 上下文与缓存优化（对应研究内容2）

## 可形式化
- 内核状态转移：transition(plan, state, event) → (state′, effects)。依据是历史规范 AI_NATIVE_RUNTIME_EXTRACTION_PLAN.md §2.1，以及当前 kernel/workflow/transitions.py 中的 WorkflowTransition 和 StartWorkflow、ActionSucceeded、ActionFailed、ExecuteAction 等事件类，可以写成状态机定义。
- 编译校验算法：规范 §5 列出了十个步骤（解析引用 → 校验动作类型与 ID → 解析智能体/任务/工具/合同/恢复/子流程 → 检查变量的定义与使用 → 检查输入输出合同兼容 → 绑定会话键 → 检查控制流 → 检查所有可达路径的终点 → 检查输出合同 → 冻结计划与定义快照），对应 kernel/workflow/compiler.py 中的 WorkflowCompiler、_compute_dominators、_natural_loop，可以写成伪代码。
- 带首请求预热的批量映射：设待执行条目为 K、领头条目为 k0。k0 先单独执行；其余条目 k 等待 min(首 token 到达时刻 + 3 s, lead_seconds)，并受信号量 max_concurrency 限制；条目状态在运行中最多每秒保存一次，完成或失败时立即保存。依据 runtime/workflow_host.py:470–545，可以写成伪代码。
- 请求消息排序（static_first）：parts = shared_fields ⧺ [task, constraints, tools] ⧺ schema ⧺ 其余 context_fields ⧺ input ⧺ hint；否则为 context ⧺ static ⧺ input ⧺ schema ⧺ hint。依据 runtime/definition_agent.py:680–718，可以写成公式。
- 输入预算：保留输入预算 = min(窗口 − 输出上限 − 安全余量, 工作记忆)；未声明时窗口取 128k、输出取 8192。依据 runtime/context_budget.py，以及历史状态文档中“模型声明的上限”一节。
- 旧流程的关键路径深度：首读即通过时串行 LLM 深度为 5（写 1、审 1、跨模块审 1、总编 1、终审 1）；各审查边界都返工一轮时为 12–14。这是按 YAML 结构计数得到的结果，出处是 feed7f1^:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md 的 F03 一节，工具是 ff1b19f 中的 scripts/benchmarks/reporting_critical_path.py；可以写成 DAG 最长路径的定义。
- 新旧流程都可以画成数据流图：旧流程是 正文→意见→修改→复审；新流程是 判断行→台账→关联与审查→定稿台账→成文→程序核对。

## 建议图表
- 图：系统演进时间线（07-16 命令式调度器 → 08-18 至 09-20 声明式运行时抽取 → 10-20 判断台账流程 → 10-22 旧流程退役），只写日期和阶段名，不写提交号
- 图：旧流程（以正文为中心）的阶段图：五个模块写作和审改闭环并行 → 汇合 → 跨模块审查（owner 修改、局部审查、复审）→ 总编按章并行 → 终审最多 3 轮 → 渲染
- 图：新流程（以判断台账为中心）的阶段图，即 report-ledger.yaml 中的 prepare → 判断 → 建台账 → 关联 → 双路审查 → 修订 → 定稿 → 成文 → 编辑/事实核查 → 修行 → 收尾 → 组装
- 图：三层架构（无状态内核 / 通用运行时宿主 / 能力包，含报告能力包和两个中立能力包）以及依赖方向
- 表：新旧流程在角色、阶段、中间产物、一致性保证方式、返工上限上的对比（旧：20 个智能体定义、41 个工作流；新：3 个智能体定义、33 个工作流、22 个任务）
- 表：调度器代码规模的演进（workflow.py 和 core/reporting 的行数，7 个时间点）
- 表：旧流程一次历史完整运行的阶段统计（会话数、请求数、压缩请求数、时间窗口），标注为历史数据、仅供定位问题
- 表：消融变体及实现方式（现成开关 / 改定义文件 / 改代码），对应 metrics_and_data 中的各项

## 指标与数据
- [需要用户 Mac 上的运行数据] 旧流程（运行于声明式运行时上）的一次历史完整运行：525 次请求、28,343,230 token、MiMo v2.5、观测跨度 118 分钟、活跃时间并集 108 分钟、压缩请求 120/525（23%）：出处：feed7f1^:docs/implementation/RUNTIME_EXTRACTION_STATUS.md 中 M9.98 一节（28,343,230 token / 525 attempts，运行时间 2026-09-09），以及 feed7f1^:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md 的 F03 一节（阶段表）。阶段汇总在历史 JSON 文件 feed7f1^:docs/research/experiments/2026-10-19-f03-history-stages.json 中可以恢复，但原始 usage 账本不在仓库里。只能当线索，不能作为论文结论。
- [需要用户 Mac 上的运行数据] 旧流程最后一次跑通全链路：83.6 分钟、584 次请求、约 ¥35.4，写满输出上限 0 次、压缩 0 次：出处：RUNTIME_EXTRACTION_STATUS.md 中“2026-10-20 第 6 次真跑（Mac，@b12843c）”一节。复盘文件在项目文件区 handoff/run6-review-20261020.md，不在仓库。模型推测是 deepseek-flash（前后几次运行都用它），这一点不确定。
- [需要用户 Mac 上的运行数据] 10-19 一次旧流程运行：在跨模块审查阶段失败，首个请求约 20.4 万字符超出预算，约 ¥23.8（其中空转约 ¥9.1）：出处：RUNTIME_EXTRACTION_STATUS.md 中“2026-10-19 真实运行”一节。可以作为第 4 章“全文通读型审查的输入随正文增长而超窗”的案例，但只是单次观测。
- [git 历史中可恢复] 消息重排后，离线可复用前缀份额：60.6%→79.8%（OpenAI 兼容）、52.5%→71.8%（Anthropic 断点）：出处：PR6-EXPERIMENTS.md 的 S05 一节，以及 feed7f1^:docs/research/experiments/2026-10-19-s05-cache-prefix-{before,after}.json；脚本是 ff1b19f 中的 scripts/benchmarks/request_cache_prefix.py，回放了 13 次请求。这是旧流程作者会话上的离线结果，不是真实计费命中率。
- [git 历史中可恢复] token 估算覆盖率 50%→99%（改为按字符类别估算，并把工具 Schema 计入）：出处：PR6-EXPERIMENTS.md 的 S04 一节，以及 2026-10-19-s04-token-estimate.json；需要 MiMo/Qwen3/DeepSeek 的公开分词器。属于离线实验。
- [git 历史中可恢复] 联合跨模块审查替代五路 owner 审查后，最少智能体调用次数从 19/21 降到 15/17；编译耗时 55.0 s→0.81 s、80.0 s→0.74 s：出处：feed7f1^:docs/research/decisions/REPORTING_COST_QUALITY_ORCHESTRATION.md。调用次数是结构计数；编译耗时的原始记录在仓库外的 audit_manyselves/compile_pair_metrics.json（会话记录目录曾经入库，可以在 feed7f1^ 的 docs/research/session-records 下查找）。
- [需要用户 Mac 上的运行数据] 新流程（判断台账）的真实运行耗时、请求数、token 和缓存命中率：仓库里只在代码注释和提交信息中提到过几次运行的名字（例如“run 23g”“22c review”“23a half run”），没有任何数值。需要取用户本机的 <workspace>/.manyselves/usage/<run_id>.jsonl，用 scripts/benchmarks/run_metrics.py 分析。注意：该脚本的 DEFAULT_STAGES 正则是按旧流程的任务名写的，分析台账流程要用 --stage 自定义规则（例如 judge-module、relate-judgments、review-*、write-section、chief-*）。
- [需要新做实验或新开发] 新旧流程同条件对比（同一输入、同一模型，各 ≥3 次）：墙钟时间、请求数、输入/缓存/输出 token、费用、成稿质量：旧流程基线建议取 ff1b19f（2026-10-20，远端标签 archive/pre-report-refactor）；如果要沿用已有的跑通记录，就取 b12843c。新流程取当前 HEAD。需要真实项目输入，以及能声明 context_window/max_output_tokens 的 Provider 密钥。按历史量级估算，每次约 1–1.5 小时、约 ¥25–40（DeepSeek flash，10-19 价格）。质量要请专业人员评审，可以辅以 scripts/maintenance/compare_report_length.py 与专家版报告做篇幅对照。
- [当前代码可直接计算或离线复现] 消融：联合编辑/事实核查 vs 分开两遍：已有现成开关：设置环境变量 MANYSELVES_REVIEW_MODE=separate，或在运行状态中写入 review_mode。代码在 ledger_tools.py:190–211 和 report-ledger.yaml:200–218。离线脚本化测试见 tests/capabilities/distribution_reporting/test_ledger_report.py:449；真实效果需要真跑。
- [需要新做实验或新开发] 消融：关闭首请求预热（lead_seconds）或关闭静态前缀优先（static_first）：不需要改 Python，但要改定义文件：删掉 report-ledger.yaml 各 map 上的 lead_seconds，或把 tasks/*.yaml 的 static_first 改成 false。真实缓存命中只能靠 Provider usage 来测。注意：Anthropic 适配器只对官方端点发送 cache_control（anthropic_provider.py:88–93）；兼容端点的缓存由服务端自动完成，客户端关不掉，所以只能测“排序/预热”的效果，不能测“完全无缓存”的情况。
- [需要新做实验或新开发] 消融：关闭跨模块关联或跨模块审查、关闭程序核查、改为每个角色共享整份项目资料：当前没有开关。关联和跨模块审查固定在 report-ledger.yaml 的 relate-groups、review-cross 中；程序核查在 check-report、check-chief-facts 等工具里；判断材料的裁剪由程序构造（14b5051 的设计：只给本模块记录、其他模块对同一对象的记录和项目级记录）。这些都要改 YAML 或 Python，下游工具能否接受空输入还没有验证。
- [当前代码可直接计算或离线复现] 消融：上下文压缩策略、工作记忆阈值、并发度：现成配置有 AgentDefaults.context_compaction_strategy（取值 model_summary 或 structured_handoff）、working_memory_tokens、context_compaction_model，见 config/schema.py:76–94。并发度在各 map/parallel 的 max_concurrency（YAML）里设置。运行到某一步停下可以用 run-options.json 中的 stop_before（runtime/generic_binding.py:80,169–175,327–345），方便做分阶段测量。

## 对 Gemini 说法的核对
- 说法“历史上有 module_cohort_provider、cross_review_provider 之类的 Python 调度代码”：不成立（名字不对）。全部历史里没有这两个文件名，git log --all --name-only 也查不到。实际情况：命令式时期的调度代码是 core/reporting/workflow.py 中的 ReportWorkflowRunner 和 review_lifecycle.py（最后版本在 488d1e2，2026-08-26）；声明式时期旧流程的能力包代码是 runtime/module_cohort_tools.py、module_provider.py、module_runtime.py、cross_provider.py、cross_owner_runtime.py、chief_provider.py、final_provider.py 等，都在 83e24b9（2026-10-22）中被删除。
- 说法“早期是以自然语言散文为中心的报告流程（作者先写长篇正文、审查者通读正文提意见、多轮审改）”：部分成立。阶段和角色确实如此：五个模块专家写正文，evidence-auditor 逐模块审改并复审，再经过跨模块审查、总编、终审，见 231fbb8 和 488d1e2 的 workflow.py。但旧流程并不是纯散文：作者同时提交 claims 等结构化字段，审查意见和裁决是结构化 JSON，10 月中旬起作者还随正文提交紧凑的判断记录 assessments（PR6 实验的 S06 一节）。“多轮”在 10-19 之前确实没有轮次上限（终审默认 3 轮），10-19 起模块复审最多 2 轮（e8fbb3f）。
- 说法“大约在某个时间段被‘先建结构化判断台账、再成文’的流程取代”：成立。2026-10-20 的 8411956 让 full-report 改调 report-ledger 子工作流；2026-10-22 的 83e24b9 删除旧流水线；2026-10-24 通过 PR #8/#9 合入 main（58d526c、6cec658）。在此之前的 10-19 有一个过渡形态：观测台账加程序汇总（43924c6、2fe5613），以及按对象卷宗做联合审查（74f16c4）。
- 说法“运行时从业务中的 Python 调度器抽取为通用声明式内核 + 能力包”：成立。08-18 的 669e884 写了文件驱动架构文档；08-20 做了 POC，08-23 复核官方资料（见 DECLARATIVE_RUNTIME_LANDSCAPE.md）；09-09 实现分支以无父根提交 0c03706 导入（WP-00 到 WP-12 的细粒度历史不在仓库）；09-17 合并（8af7195），09-20 以 PR #4（a2f5b31）进入主线，core/reporting 被删除。不过，09-20 时报告流程本身仍是以正文为中心的流水线，只是写成了 YAML；台账流程是后来的第二次重构。
- 说法“远端还有 report-ledger 之类的历史分支”：不成立。git ls-remote 只列出 main、claude/project-thread-15f1fx 和 refs/pull/1–14。report-ledger 是一个工作流 ID（workflows/report-ledger.yaml），不是分支名。远端确实有几个归档标签：archive/pre-report-refactor 指向 ff1b19f（10-20，台账重构前的最后状态）；archive/pre-flow-refactor-20261019 指向 76c5637；archive/main-merged-20261024 指向 3c3a695；success/report-3111191850 指向 a2c9724（07-27）；success/reporting-baseline-20260729 指向 25b5350；success/reporting-framework-20260801 指向 3babc0c；还有 release/manyselves-1.2.0/1.2.1 两个发布标签。这些标签本地都没有取回（git tag 为空），但它们指向的提交本地都有。
- 说法“历史文档中的数字（例如 525 请求、83.6 分钟、¥35.4）可以直接作为结论”：不成立。这些数字都出自开发期状态文档，多数是单次运行或离线回放，原始账本不在仓库里，而且同一文档自己已经更正过一次：F01 的“264 对 110 分钟”被判定为比较不成立。只能当线索使用。

## 论文中应避免的词
- S01–S06、Q01–Q07、F01–F04（PR6 清单编号）→ 直接描述问题，例如“审查诱发返工”“上下文估算偏差”“缓存布局”“写作组织比较”
- PR #4/#6/#7/#8/#9、FA-00–FA-08、WP-00–WP-12、M9.xx → 改说“运行时抽取”“最终架构收敛”“验收阶段”
- 方案二 / option two、plan 甲、work-arch → 判断台账流程 / 按角色裁剪上下文的方案
- run 6、22c、23a、23g、第 N 次真跑 → 一次完整运行 / 一次实测运行
- Cross、Cross owner → 跨模块审查、按模块分工的跨模块审查
- Chief / chief editor → 总编（综合章节撰写）；Final / chief-editor-auditor → 终审
- Main / main-agent → 主控智能体（面向用户的入口智能体）
- lane、cohort → 并行通道、通道组
- dossier / 卷宗 → 按对象归集的审查材料
- judgment ledger / ledger → 结构化判断台账（判断表）
- story lines → 论述主线
- lead_seconds、prefix lead → 首请求预热
- static_first、shared_fields → 共享前缀优先的消息组织
- Legacy Reporting Runner、ReportingFacade、ReportWorkflowRunner → 早期业务内嵌调度器
- Characterization 测试 → 行为刻画测试 / 回归对照测试
- Same-run 复用 → 同一运行内的已完成结果复用
- E-ID、KU-、R-、P-、TR- 等内部编号 → 证据编号、知识单元编号
- report-consultant、photo-reader、method-curator → 通用分析智能体、照片读取智能体、方法整理智能体
- Gate、CAS、Hash（开发期约束用语）→ 不提或改说“一致性校验”
- autoreport（项目旧名）→ 不提
- MiMo 套餐换算 → 按服务商公开价格估算
- commit 哈希与按日期的调试流水账一律不进正文

## 待问作者
- 论文中“旧流程基线”指哪一个：命令式调度器时期（2026-08 以前），还是声明式运行时上的以正文为中心的流水线（2026-09-20 到 10-20）？两者分别对应研究内容(1)和(3)，建议分开表述。
- 10-20 那次完整运行（83.6 分钟、584 次请求）和 09-09 那次完整运行（525 次请求）的 usage 账本，以及判断台账流程几次真实运行（22c/23a/23g 等）的账本，是否还保存在本机 runs/ 或项目文件区？能否提供路径？
- 10-20 那次运行用的是哪个模型和端点（推测是 DeepSeek deepseek-flash 的 Anthropic 兼容端点）？
- 真实工程数据集（收资表、评估表、照片、知识库、专家版报告）能否在论文中描述规模（项目数、记录数、照片数）？对外披露的边界在哪里？
- 旧流程依赖“14 份审订版角色 Skill”，新流程用程序生成的 Skill。如果做同条件对比，Skill 差异算作流程差异的一部分，还是需要另行控制？
- 是否愿意为消融实验在实验分支上加少量开关（关闭关联/跨模块审查、关闭程序核查、整份资料共享），还是只用现有的 review_mode 和配置项？
- “与常见通用智能体框架对比”打算选哪一个（LangGraph、Microsoft Agent Framework 等）？历史上只做过隔离 POC，没有同场景的端到端对比数据。

## 详细事实笔记
## 一、仓库与历史的总体情况（写作前须知）

- 仓库共 357 个提交，最早一个在 2026-07-16（231fbb8）。这个提交已经带有约 6,097 行报告代码，项目当时叫 autoreport，07-17 改名 Manyselves。所以 07-16 之前的开发历史不在仓库里。
- 历史由多段“导入”拼接而成。共有五个无父的根提交：231fbb8（07-16）、e15706f（08-04）、c253760（08-12）、0c03706（09-09）、9a639ca（10-11）。其中声明式运行时的实现分支是在 09-09 以压缩后的单个提交导入的，原来 WP-00 到 WP-12 的逐步历史已经看不到，只能通过当年的文档了解。
- 本地分支只有 main（cabccc8）和 claude/project-thread-h1r0co（8db32b4，即任务所说的最新代码，10-29）。远端（git ls-remote）有 main、claude/project-thread-15f1fx 和 refs/pull/1–14，**没有 report-ledger 分支**。远端另有一组归档标签，本地没有取回，但它们指向的提交本地都有：
  - archive/pre-report-refactor → ff1b19f（2026-10-20，台账重构前的最后状态，也是 PR #7 的头）
  - archive/pre-flow-refactor-20261019 → 76c5637
  - archive/main-merged-20261024 → 3c3a695
  - success/report-3111191850 → a2c9724（07-27，命令式时期第一份成功交付）
  - success/reporting-baseline-20260729 → 25b5350；success/reporting-framework-20260801 → 3babc0c
- 10-24 的 feed7f1 一次性删除了开发期文档，包括 RUNTIME_EXTRACTION_STATUS.md（1,152 行）、WP_00_LEGACY_BASELINE.md、DECLARATIVE_RUNTIME_LANDSCAPE.md、AI_NATIVE_RUNTIME_EXTRACTION_PLAN.md、PR6 指导、实验记录和会话记录。全部可以用 `git show feed7f1^:<path>` 恢复。

## 二、演进分期（建议在论文中写成四个阶段，不写提交号）

**阶段一：业务内嵌的命令式调度（2026-07-16 至 08-26）。** 核心是 `core/reporting/workflow.py` 中的 `ReportWorkflowRunner`。它的 `run()`（488d1e2 版本第 1193–1384 行）按顺序依次推进七个活动：preparation（整理资料、建立可追溯的证据入口）→ dispatch（主控智能体按固定的五模块合同分派任务）→ module-work（五个模块并行，每个模块经历“写作 → 独立审查 → 修订 → 复审”）→ cross-module-review（五模块全部完成并通过屏障检查后，做跨模块一致性审查）→ chief-edit（总编按第 1/3/4 章写综合正文）→ chief-editor-audit（终审全文，最多 3 轮“审查 → 总编修订 → 复审”）→ delivery（确定性渲染 DOCX）。每个阶段之间都要写检查点（`_checkpoint`）并检查成本边界（`_checkpoint_then_cost_boundary`）；恢复依赖 RecoveryStateStore 中按通道和聚合记录的状态。

角色定义在 `templates/reporting/agents/*.md`：module-2.1 到 2.5-specialist（五个模块作者，工具多达 17 个，包括 query_peer/reply_peer 互发消息）、evidence-auditor（单模块证据审计）、cross-module-reviewer（按模块分工的跨模块审查）、chief-editor（总编）、chief-editor-auditor（终审）、main-agent（面向用户），另有 intake-parser、evidence-normalizer、citation-builder 等辅助角色。审查生命周期在 `review_lifecycle.py`：`run_module_review`（第 1107 行）在同一个审查员会话里完成“意见—作者回应—裁决”的闭环，跨模块部分由 `_cross_owner_*` 系列函数处理。

复杂度增长可以用行数说明（git show 加 wc -l 统计）：

| 时间 | workflow.py 行数 | core/reporting 全部 .py 行数 |
|---|---|---|
| 07-16 | 446 | 6,097 |
| 07-27 | 3,400 | 20,926 |
| 08-01 | 4,925 | 27,794 |
| 08-12 | 10,608 | 51,558 |
| 08-26 | 8,470 | 51,779 |

这组数据可以支撑第 4 章“流程控制、恢复、预算与领域逻辑耦合在同一个类里”的论点。

**阶段二：声明式运行时抽取（约 08-18 至 09-20）。** 动机写在历史规范 AI_NATIVE_RUNTIME_EXTRACTION_PLAN.md 中，目标架构是一条执行链：能力包文件 → 定义加载与注册 → 工作流编译 → 冻结计划 → 无状态内核 → 通用宿主 → 能力包提供的智能体/工具实现 → 状态、恢复与事件 → 通用应用接口。设计原则有四条：内核是纯状态转移 `transition(plan, state, event) -> state, effects`，不做 I/O，不认识领域；所有能力包共用同一套编译器和宿主；控制流归 YAML 管理，Python 只实现具体步骤；禁止用一个粗粒度的 Python 工具把整个流程藏起来。编译器在调用任何模型之前完成十项检查（规范 §5，见 formalizable）。

迁移分两段。先是“兼容式抽取”（WP-00 到 WP-12）：旧调度器仍是默认路径；WP-00 定义了一套语义轨迹词表（workflow.started、agent.invoked 等 11 种事件，不含时间戳、随机 ID 和 token），用脚本化的智能体在两个临时工作区回放同一段模块审查，要求事件序列一致；同时用导入边界测试禁止内核导入业务包。之后改为“最终架构收敛”（FA-00 到 FA-07）：废除“旧路径保留为默认”的目标，删除旧调度器、Facade 和双路径选择器，把 core/reporting 拆开，通用机制进入 runtime/，领域代码进入 capabilities/distribution_reporting/。框架选型调研（DECLARATIVE_RUNTIME_LANDSCAPE.md，08-20 做 POC，08-23 复核）的结论是：Microsoft Agent Framework、LangGraph、Burr 只作参考，Temporal/Restate 暂缓，原因是引入它们会带来第二套权威状态，与已有的会话和恢复机制冲突。这部分可以直接用于论文“相关工作与选型”一节。

时间点：09-09 导入实现（0c03706），09-17 合并 main（8af7195），09-20 合并 PR #4（a2f5b31），9b5193a 标记产品完成。此时报告流程已经写成 YAML（41 个工作流、20 个智能体定义、37 个任务），但**组织方式仍然以正文为中心**：模块通道组 → 跨模块 owner 组 → 总编章节组 → 终审章节组 → 交付（09-20 版本的 distribution-reporting-tail.yaml）。为了说明内核确实与业务无关，增加了中立能力包 parameter_adjustment，10-20 又加了 checklist_review。

**阶段三：以正文为中心流程的瓶颈暴露与局部修补（09-20 至 10-19）。** 依据是 RUNTIME_EXTRACTION_STATUS.md、REPORTING_COST_QUALITY_ORCHESTRATION.md 和 PR6 实验记录，可作为第 4 章“问题分析”的素材：
1. 同一原始观测被映射器按路由复制成多个证据编号，多个模块各自判断；一致性只能靠跨模块审查员通读五章全文。输入随正文增长，一次真实运行中首个请求约 20.4 万字符，超出窗口。
2. 跨模块修复和模块复审都没有轮次上限，终审超过轮次就报错失败。
3. 五路 owner 审查存在 20 个有向比较入口，每个 owner 只与旧版本的同伴对齐，合并后的一致性得不到保证。
4. 总编和终审的来源材料曾被按固定字符数截断，导致 JSON 不完整。
5. 估算器把中文 token 低估了约一半，工具 Schema 也没计入预算。
6. 可变的任务状态放在历史前面，导致历史部分无法命中缓存。

对应的修补依次是：联合跨模块审查（10-14）；观测台账加程序汇总（10-19）；模块复审最多 2 轮、终审默认 1 轮，未关闭的问题记为残余风险（10-19）；按对象卷宗做联合审查（10-19）；模型声明窗口和输出上限（10-20）。这些改动都是在既有拓扑上打补丁。PR6 实验记录中 F01 的结论曾经是“保留现有拓扑”，后来同一份文档自己判定这个比较不成立。

**阶段四：以判断台账为中心的流程（10-20 起）。** 状态文档记载，用户看过复盘后选择了“直接重构”。10-20 先给内核增加 map、fork_conversation、upsert/select_records 三类原语（09-20 版本的 ActionKind 只有 21 种），并加入由定义驱动的通用智能体调用器（682fe34、add73b2、a9a0635）；同日 8411956 让 full-report 改调 report-ledger 子工作流。10-22 的 83e24b9 删除旧的模块、跨模块、总编、终审流水线以及 module-report、aggregate-existing、revise-report 三个入口，共 495 个文件、56,369 行，其中包括 37 个只被旧流程使用的工作流。10-22 到 10-24 又做了几轮迭代：每个角色只拿小而完整的上下文（14b5051）、关联合并为一次审查并按前缀复用排序（6d597c4）、收尾分支并行（5b96792）、缩短关键路径（20f9f4b）、联合编辑与事实核查并保留切回开关（832a1f9）。10-24 分 5 批合入 main。当前共有 3 个智能体定义，其中 report-consultant 承担 17 个任务（判断、关联、审查、写作、编辑、总编），角色差异由任务定义和会话键体现，而不是由不同的智能体定义体现。

## 三、新旧流程的要点对比（第 6 章基线设计可用）

| 维度 | 旧流程（以正文为中心） | 新流程（以判断台账为中心） |
|---|---|---|
| 首要中间产物 | 各模块正文（附 claims、判断记录） | 结构化判断行（处置、证据状态、缺口、风险、措施） |
| 一致性保证 | 审查员读五章全文或卷宗，返工链修复 | 程序建台账并核查，作者关联，跨模块审查只看行与记录 |
| 审查对象 | 正文加证据 | 判断行加所引记录；成文后核对正文是否忠实于台账 |
| 返工 | 模块、跨模块、终审三处循环（10-19 前无上限） | 每组一次修订；修行后由程序传播到所有引用它的段落 |
| 关键路径（结构计数，历史 F03） | 首读即通过 5 层，常见情况 12–14 层 | 没有现成计数；可用 report-ledger.yaml 重新计算 |
| 并发 | 五模块并行，跨模块阶段要等全部汇合 | 判断、写作并发 8，跨模块审查分片并发 12 |

## 四、对照基线的选择（仅供作者内部使用，论文里不写提交号）

1. **研究“组织方式”的差异（推荐）：ff1b19f（2026-10-20，远端标签 archive/pre-report-refactor）。** 它与新流程运行在同一套通用运行时上，已经包含模型声明上限、前缀排序、专家版渲染、读图等改动，能最大程度只隔离“先写正文再审”与“先判断再成文”这一处差别。不足是：这个提交之后的几处专家版改造没有跑过完整真实运行。
2. **已有实测记录的替代方案：b12843c（2026-10-20）。** 这是第 6 次真跑的版本（83.6 分钟、584 次请求、约 ¥35.4），但它比 ff1b19f 少了七个渲染和缓存相关的改动，交付的 Word 有已知缺陷。
3. **研究运行时架构（不建议真跑）：488d1e2（2026-08-26，命令式调度器在 main 上的最后版本）**，或标签 success/reporting-framework-20260801（3babc0c）。环境、依赖和前后端都已大幅变化，复现成本高，建议只做代码规模和结构对比。
4. 产品验收版 a2f5b31/9b5193a（09-20）有 09-09 的完整运行记录（525 次请求、约 2,834 万 token、MiMo v2.5），但它同时缺少后来的预算、缓存和读图改进，混杂的变量太多。

**复现需要：** 用 uv 准备 Python 环境，在独立工作树中检出（由作者自行操作）；准备一个服务商配置，填好 API 密钥并声明 context_window 和 max_output_tokens（否则会退回 128k/8192，曾导致多次失败）；准备真实项目输入（评估表、收资表、照片、知识库）。旧流程还需要 14 份审订版角色 Skill（ff1b19f 中的 templates/reporting/reviewed-role-skills），可用 scripts/maintenance/prepare_reporting_references.py 生成项目副本；新流程使用程序生成的 Skill（extract-template-skills 工作流和 publish_template_skills.py）。量级：每次约 1–1.5 小时，几百次请求，DeepSeek flash 约 ¥25–40（10 月价格），MiMo 约 2,800 万 token。建议每种条件重复 3 次以上。指标用 usage 账本（`.manyselves/usage/<run_id>.jsonl`，含 input/cached/output、stop_reason 等字段），通过 run_metrics.py 计算；台账流程要自定义 `--stage` 规则。质量部分请专业人员评审，并用 compare_report_length.py 与专家版报告对照篇幅。

## 五、消融实验在当前代码中的可行性

- **现成开关：**
  - 编辑与事实核查联合或分开：环境变量 `MANYSELVES_REVIEW_MODE` 或运行状态中的 `review_mode`（ledger_tools.py:190–211）。
  - 压缩策略：`context_compaction_strategy`（model_summary 或 structured_handoff），另有 `working_memory_tokens`、`context_compaction_model`（config/schema.py）。
  - 分阶段停止：run-options.json 中的 `stop_before`（generic_binding.py）。
- **只改定义文件（YAML）：**
  - 关闭首请求预热：删除 map 上的 `lead_seconds`。
  - 关闭共享前缀优先：任务的 `static_first: false`。
  - 调整并发：`max_concurrency`。
  - 调整注意力预算：`attention_budget_tokens`。
- **需要改代码：**
  - 关闭关联或跨模块审查（relate-groups、review-cross 是固定步骤）。
  - 关闭程序核查（check-report、check-chief-facts、台账程序意见）。
  - 改为每个角色共享整份项目资料（判断材料由程序裁剪构造）。
  - 关闭滚动缓存断点（agent_loop.py:861，写死在代码里）。
  - 修改判断组大小（`JUDGE_GROUP_RECORDS=60`，在 context_packs.py:521）。
- **注意：** 兼容端点只做服务端自动前缀缓存，客户端无法关闭（anthropic_provider.py:88–93），因此“完全无缓存”的变体做不出来，只能比较不同的排序和预热方式。

## 六、历史数字的使用规则

本笔记引用的数字都来自开发期文档：单次运行，或离线回放与合成样本，模型和代码版本各不相同，原始账本大多在用户本机。论文中只能作为“问题线索”或“开发期观察”，正式结论需要用新实验得到。历史文档自己也更正过，例如 F01 的 264 对 110 分钟被判为比较不成立，S06 的 29.7k 被更正为 31.1k，这说明不能直接引用。