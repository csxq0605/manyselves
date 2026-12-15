# 摘要

不同工程任务在工具、流程、交付要求和智能体规则上各不相同，但调度、会话、结果检查与保存恢复等底层控制工作大同小异；两者写在一起时，每接入一个新任务都要重写底层控制代码。本文把随任务变化的部分写成文件定义，与专用工具代码组成能力包，把底层执行功能集中到各任务共用的通用运行时，并在其中针对三类额外开销做了优化：在调用模型之前检查流程定义，减少定义错误造成的无效调用；保存运行状态，中断后只执行未完成的部分，修改任务定义或工具代码后在原运行上重新执行并复用不受影响的结果；按流程定义组织会话，控制单次输入规模，输出不合格时只补交出错的部分，核验发现问题后按条目返修。系统接入了配电安全评估报告、清单审阅和参数调整三个任务，并以配电报告为主要案例进行实验。【待补：主要实验结论】

关键词：多智能体工作流；通用运行时；执行前检查；中断恢复；结果核验

# ABSTRACT

Different engineering tasks differ in their tools, procedures, deliverables and agent rules, yet the underlying control work, namely scheduling, conversation management, result checking, and saving and resuming runs, is largely the same. When the two are written together, every new task requires the low-level control code to be rewritten. This thesis writes the task-specific parts as definition files that, together with task-specific tool code, form a capability package, and concentrates the low-level execution functions in a general runtime shared by all tasks. Within the runtime, three kinds of overhead are reduced. Workflow definitions are checked before any model call, so that definition errors do not waste calls. Run state is saved, so that after an interruption only unfinished parts are executed, and after a task definition or tool code is modified the run is re-executed in place while unaffected results are reused. Conversations are organized as the workflow declares, the size of each input is controlled, a non-conforming output is corrected by resubmitting only its faulty parts, and items found faulty by verification are revised individually. Three tasks are integrated, namely distribution room safety assessment reports, checklist review and parameter tuning, and experiments are conducted mainly on the safety assessment reports. 【待补：主要实验结论】

KEY WORDS: multi-agent workflows; general runtime; pre-execution checking; interruption recovery; result verification
