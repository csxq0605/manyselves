# 摘要

以大语言模型为核心的多智能体系统正逐步应用于工程领域。复杂工程任务通常由多个相互依赖的处理步骤构成，需要模型推理与确定性工程计算协同完成，其输出须满足数据格式、依据与一致性等约束；任务执行周期较长且可能中断，需求也会随资料与规范的变化而调整。不同任务在工具、流程与交付要求上各不相同，但在编排调度、会话管理、输出校验、状态持久化与故障恢复等方面存在共同的执行需要。

本文研究将随任务变化的内容与共同的执行职责相分离的一种组织方式，设计并实现了面向复杂工程任务的统一工作流运行时，以减少任务接入与修改过程中重复编写执行管理逻辑的需要。任务相关内容以能力包组织，其中工具、流程、交付形式与智能体规则采用声明式定义描述，另含任务专用的工具实现与必要的接入代码；统一运行时解释并执行这些定义，承担上述共同执行职责。

针对任务反复修改时的执行开销，本文进一步研究两项机制：一是执行前静态检查，利用定义中显式表达的控制流、数据关系与约束，在建立运行状态和发起模型调用之前检测引用缺失、变量在部分执行路径上未赋值、未声明步数上限的循环缺少出口、上下游数据模式不一致等定义缺陷；二是修改后的增量重执行，依据已保存的执行记录与变化判定规则，在任务定义或工具实现修改后重新执行时，复用满足条件的已有结果。

本文以配电安全评估与能效管理两项工程任务为实例，在每项任务上设计了本系统、Codex 加技能与 LangGraph 重写三种实现之间的系统对照，比较各项执行职责的归属、完成同一任务的交付质量与开销，以及任务要求变化后各实现的响应，并在任务修改中考察上述两项机制。【待补：系统对照的主要结果】

关键词：多智能体系统，声明式工作流，工作流运行时，静态检查，增量重执行

# ABSTRACT

Multi-agent systems built around large language models are increasingly applied in engineering. Complex engineering tasks typically consist of multiple interdependent processing steps and require model reasoning to work together with deterministic engineering computation. Their outputs must satisfy constraints on data format, supporting evidence and consistency; their execution is lengthy and may be interrupted; and their requirements change as source materials and standards are revised. Different tasks vary in tools, processes and delivery requirements, yet share common execution needs in orchestration and scheduling, session management, output validation, state persistence and failure recovery.

This thesis studies an organizational approach that separates task-specific content from common execution responsibilities, and designs and implements a unified workflow runtime for complex engineering tasks, to reduce the need to repeatedly write execution-management logic when tasks are integrated or modified. Task-related content is organized into capability packages, which describe tools, processes, deliverable forms and agent rules with declarative definitions and also contain task-specific tool implementations and the necessary integration code. The unified runtime interprets and executes these definitions and takes on the common execution responsibilities listed above.

Focusing on the execution cost incurred when a task is repeatedly modified, the thesis further studies two mechanisms. Pre-execution static checking uses the control flow, data relations and constraints made explicit in the definitions to detect, before any run state is created or any model is called, definition defects such as missing references, variables unassigned on some execution paths, loops without an exit where no step limit is declared, and schema mismatches between upstream and downstream steps. Incremental re-execution after modification relies on the saved execution records and change-detection rules to reuse existing results that meet the reuse conditions when a run is re-executed after a task definition or tool implementation has changed.

Taking power distribution safety assessment and energy efficiency management as engineering case studies, the thesis designs a system comparison of three implementations of each task: the proposed system, Codex with skills and a LangGraph rewrite. The comparison covers where each execution responsibility resides, the delivery quality and cost of completing the same task, and how each implementation responds to changed requirements; the two mechanisms are examined within task modification. 【待补：main results of the system comparison】

KEY WORDS: Multi-agent system, Declarative workflow, Workflow runtime, Static checking, Incremental re-execution
