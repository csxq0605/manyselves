# 摘要

以大语言模型为核心的多智能体系统正逐步应用于工程领域。复杂工程任务包含多个相互依赖的步骤，需要模型推理与确定性计算协同完成，输出须满足格式、依据与一致性等约束，执行周期长，需求随资料与规范变化。不同任务的工具、流程与交付要求各异，但在编排调度、会话管理、输出校验、状态持久化与故障恢复等方面有共同的执行需要；若由各项任务分别实现，接入与修改任务时便要重复编写执行管理逻辑。

本文研究随任务变化的内容与共同执行职责的组织方式，以一项工作是否依赖业务含义为依据划定二者的职责边界，据此设计并实现了统一工作流运行时。任务的工具、流程、交付形式与智能体规则以声明式定义描述，连同任务专用工具与必要的接入代码构成能力包；共同执行职责由统一运行时承担，其中包括会话管理与结构化输出校验。接入或修改任务时主要改动能力包，不必重建底层编排。流程由有限的通用动作写成，每一步的读写与去向显式可见，运行时在执行前即可掌握流程结构与数据关系。

针对任务反复修改时的执行开销，本文以这些显式关系为依据研究了两项机制。执行前静态检查把数据流分析等编译技术中的经典方法用于定义，在调用模型之前发现引用、变量赋值、循环出口等方面的定义缺陷。增量重执行再结合运行时保存的执行记录，在定义或工具实现修改后重新执行时，以单次模型调用和单个程序步骤为单位判定，复用满足条件的已有结果，任务作者无须另行维护供复用判定使用的步骤依赖关系或缓存键。

本文在配电安全评估与能效管理两项工程任务上考察统一运行时。两项任务的领域、输入、流程与交付各不相同，每项任务另以 Codex 加技能与 LangGraph 重写两种方式实现作对照。实验围绕三个问题展开：两项任务能否只编写能力包就在同一个运行时上完成，【待补：两个能力包的内容与共同部分的改动】；任务一侧不编写校验与状态保存的代码时，运行能否完成并在中断后接续，【待补：验收与接续结果】；任务修改之后，定义缺陷在哪一阶段被发现，重新执行沿用了哪些已有结果，【待补：检查与复用结果】。

关键词：多智能体系统，声明式工作流，工作流运行时，静态检查，增量重执行

# ABSTRACT

Multi-agent systems built around large language models are increasingly applied in engineering. Complex engineering tasks comprise multiple interdependent steps in which model reasoning works together with deterministic computation; their outputs must satisfy constraints on format, supporting evidence and consistency, their execution is lengthy, and their requirements change with source materials and standards. Different tasks vary in tools, processes and delivery requirements, yet share execution needs in orchestration and scheduling, session management, output validation, state persistence and failure recovery. If each task implements them separately, the same execution-management logic is rewritten whenever a task is integrated or modified.

This thesis studies how task-specific content and common execution responsibilities should be organized, draws the boundary between them by whether a piece of work depends on business semantics, and on this basis designs and implements a unified workflow runtime. The tools, processes, deliverable forms and agent rules of a task are described with declarative definitions, which together with task-specific tools and the necessary integration code form a capability package. The common execution responsibilities, including session management and structured output validation, are taken on by the unified runtime. Integrating or modifying a task thus mainly means changing its capability package, not rebuilding the orchestration. Processes are written with a limited set of generic actions whose reads, writes and successors are explicit, so the runtime knows their structure and data relations before execution.

Addressing the execution cost of repeated task modifications, the thesis builds two mechanisms on these explicit relations. Pre-execution static checking applies classical compiler analyses such as data-flow analysis to the definitions, detecting defects in references, variable assignment, loop exits and the like before any model is called. Incremental re-execution additionally draws on the execution records saved by the runtime: when a run is re-executed after a definition or tool implementation changes, it judges each model call and program step individually and reuses the existing results that qualify, without the task author separately maintaining step dependencies or cache keys for reuse decisions.

The thesis examines the unified runtime on two engineering tasks, power distribution safety assessment and energy efficiency management, which differ in domain, input, process and deliverable; each task is also implemented with Codex plus skills and as a LangGraph rewrite for comparison. The experiments address three questions: whether both tasks can be completed on the same runtime by writing only their capability packages, 【待补：what the two packages contain and how the shared part changed】; whether runs complete and continue after an interruption when the task side writes no code for validation and state saving, 【待补：acceptance and continuation results】; and, after a task modification, at which stage definition defects are found and which existing results the re-execution reuses, 【待补：checking and reuse results】.

KEY WORDS: Multi-agent system, Declarative workflow, Workflow runtime, Static checking, Incremental re-execution
