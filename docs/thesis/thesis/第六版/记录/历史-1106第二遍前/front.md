# 摘要

以大语言模型为核心的多智能体系统正逐步应用于工程领域。复杂工程任务包含多个相互依赖的步骤，需要模型推理与确定性计算协同完成，输出须满足格式、依据与一致性等约束，执行周期长，需求随资料与规范变化。不同任务的工具、流程与交付要求各异，但在编排调度、会话管理、输出校验、状态持久化与故障恢复等方面有共同的执行需要；若由各项任务分别实现，接入与修改任务时便要重复编写执行管理逻辑。

本文研究随任务变化的内容与共同执行职责的组织方式，以一项工作是否依赖业务含义为依据划定二者的职责边界，据此设计并实现了统一工作流运行时。任务的工具、流程、交付形式与智能体规则以声明式定义描述，连同任务专用工具与必要的接入代码构成能力包；共同执行职责由统一运行时承担，其中包括会话管理与结构化输出校验。接入或修改任务时主要改动能力包，不必重建底层编排。流程由有限的通用动作写成，每一步的读写与去向显式可见，运行时在执行前即可掌握流程结构与数据关系。

针对任务反复修改时的执行开销，本文以这些显式关系为依据研究了两项机制。执行前静态检查把数据流分析等编译技术中的经典方法用于定义，在调用模型之前发现引用、变量赋值、循环出口等方面的定义缺陷。增量重执行再结合运行时保存的执行记录，在定义或工具实现修改后重新执行时，以单次模型调用和单个程序步骤为单位判定，复用满足条件的已有结果，任务作者无须另行维护供复用判定使用的步骤依赖关系或缓存键。

本文以配电安全评估与能效管理两项并列的工程任务为实例，每项任务以本系统、Codex 加技能与 LangGraph 重写三种方式实现，围绕三个问题进行系统对照：统一运行时承接了哪些执行职责，【待补：两项任务各自编写与沿用的内容】；三种实现完成同一任务时交付能否通过验收，【待补：验收结果】；任务要求变化后各实现需要改动什么，两项机制起什么作用，【待补：改动与复用结果】。

关键词：多智能体系统，声明式工作流，工作流运行时，静态检查，增量重执行

# ABSTRACT

Multi-agent systems built around large language models are increasingly applied in engineering. Complex engineering tasks comprise multiple interdependent steps in which model reasoning works together with deterministic computation; their outputs must satisfy constraints on format, supporting evidence and consistency, their execution is lengthy, and their requirements change with source materials and standards. Different tasks vary in tools, processes and delivery requirements, yet share execution needs in orchestration and scheduling, session management, output validation, state persistence and failure recovery. If each task implements them separately, the same execution-management logic is rewritten whenever a task is integrated or modified.

This thesis studies how task-specific content and common execution responsibilities should be organized, draws the boundary between them by whether a piece of work depends on business semantics, and on this basis designs and implements a unified workflow runtime. The tools, processes, deliverable forms and agent rules of a task are described with declarative definitions, which together with task-specific tools and the necessary integration code form a capability package. The common execution responsibilities, including session management and structured output validation, are taken on by the unified runtime. Integrating or modifying a task thus mainly means changing its capability package, not rebuilding the orchestration. Processes are written with a limited set of generic actions whose reads, writes and successors are explicit, so the runtime knows their structure and data relations before execution.

Addressing the execution cost of repeated task modifications, the thesis builds two mechanisms on these explicit relations. Pre-execution static checking applies classical compiler analyses such as data-flow analysis to the definitions, detecting defects in references, variable assignment, loop exits and the like before any model is called. Incremental re-execution additionally draws on the execution records saved by the runtime: when a run is re-executed after a definition or tool implementation changes, it judges each model call and program step individually and reuses the existing results that qualify, without the task author separately maintaining step dependencies or cache keys for the reuse decision.

Taking power distribution safety assessment and energy efficiency management as two parallel case studies, the thesis implements each task in three ways (the proposed system, Codex with skills and a LangGraph rewrite) and compares them around three questions: what execution responsibilities the unified runtime takes on, 【待补：what each task wrote and what it reused】; whether each implementation's deliverables pass acceptance on the same task, 【待补：acceptance results】; and what each implementation must change when requirements change and what role the two mechanisms play, 【待补：results on changes and reuse】.

KEY WORDS: Multi-agent system, Declarative workflow, Workflow runtime, Static checking, Incremental re-execution
