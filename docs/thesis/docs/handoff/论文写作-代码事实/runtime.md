# 运行时执行与恢复

## 概括
Manyselves 的通用执行运行时由三层组成。最内层是“无状态工作流内核”（StatelessWorkflowKernel），它是一个纯函数式的状态转移器：输入是计划、状态和事件，输出是新状态和待执行的效果，本身不做持久化，也不调用外部。中间层是“运行时宿主”（WorkflowRuntimeHost），负责执行这些效果：调用智能体或工具、并行分支、Map 条目、子工作流，并在每次状态转移后把整份 Run 状态原子写入 runtime-state.json 作为检查点，同时追加事件日志。最外层是“通用能力绑定”（GenericCapabilityRuntimeBinding）加“运行监督器”（RunSupervisor），负责后台启动、续跑、原位重跑和带标签的取消，并对临时故障和模型输出故障做有次数上限的自动续跑。

智能体一轮“类型化回合”有三重约束。第一，模型必须调用 submit_result 工具提交结果，结果按输出契约校验；不合格时在同一会话里返回纠正提示，且只需重交出错的部分。第二，同一错误出现两次、或累计 8 次失败就停止。第三，可声明的恢复策略决定接下来是纠正、继续、复用结果还是停止。

恢复分几个层次。动作层面，已完成的步骤不再执行。分支和条目层面，并行分支和 Map 条目的子状态嵌在父状态里，续跑时只重做失败或未完成的部分。智能体回合层面，结果文件按“会话、动作、输入”比对后复用。原位重跑时，按代码、输入和来源文件的指纹跳过未变更的程序步骤，按模型所见上下文的指纹回放未变更的模型回合。

## 机制

### 无状态工作流内核与效果分离的状态转移机制
- 问题：把控制流语义（顺序、条件、跳转、循环、等待、失败）和外部副作用（模型调用、工具调用、落盘）解耦。这样状态演进可以确定地重放，也可以单独测试。
- 机制：transition(plan, state, event) 先深拷贝状态，再按事件分四种情况处理。StartWorkflow：把状态置为 RUNNING，从 next_action_index 开始调度，并带 reuse_completed=True，即跳过开头一段已经 COMPLETED 的动作。ActionSucceeded：用 apply_action_result 合并变量、输出、会话、并行/子流程/Map 的子状态；推进 next_action_index（或跳到结果里给出的 next_action_id）；然后继续调度。ActionFailed：先合并失败时携带的子状态，再把该动作和整个工作流都标记为 FAILED，并记录 error 和 failure 结论。CompleteNestedExecution：结束一个并行分支。调度时，if、条件组、goto、for_each 这几类控制动作在内核里直接求值，并累计 control_steps；超过 plan.max_iterations 就判失败。遇到第一个需要外部执行的动作时，返回 ExecuteAction 效果。
- 依据：manyselves/kernel/workflow/transitions.py:103-227（StatelessWorkflowKernel.transition/_schedule），:79-100 apply_action_result；状态模型 manyselves/kernel/workflow/models.py:38-51（WorkflowStatus/ActionExecutionStatus）、:455-492（WorkflowState 字段）
- 建议位置：第2章 2.x 工作流状态模型与状态转移（第2章后半起始）

### 运行时宿主的效果执行循环与逐转移检查点
- 问题：内核不做持久化，需要由宿主执行效果，并保证进程在任意时刻中断后都能从最近状态续跑。
- 机制：execute() 先尝试读取该 Run 已冻结的计划（resolved-plan.json）；若是首次运行，则保存计划。之后循环执行：调用内核转移，然后 save(state)，然后执行第一个效果，再把结果作为 ActionSucceeded 送回内核。动作抛出异常时，宿主构造 ActionFailed 并携带子状态：并行用 _ParallelWorkflowExecutionError，子流程用 _NestedWorkflowExecutionError，Map 用 _MapWorkflowExecutionError；得到的失败状态立即保存，同时写 action.failed 和 workflow.failed 事件。保存由 _ThrottledSave 完成，规则如下：(1) 默认每次转移都保存；(2) 在“回放未变更步骤”阶段（save_sparingly 返回真）最多每 2 秒保存一次；(3) 状态一旦不是 RUNNING（完成、失败、等待），或转移没有产生效果，就立即保存。状态文件采用先写 .tmp 再 os.replace 的原子替换，中途断电时保留的是上一版完整状态。事件日志是 workflow-events.jsonl，逐行追加，每行带写入时间戳。
- 依据：manyselves/runtime/workflow_host.py:121-243（execute），:999-1044（_ThrottledSave，interval=2.0），:78-98（FileWorkflowEventSink）；manyselves/runtime/state_store.py:359-403（FileWorkflowStateStore、_write_atomically）
- 建议位置：第2章 运行时执行引擎与状态持久化

### 嵌套执行状态内嵌的并行分支调度与分支级恢复
- 问题：并行分支要并发执行；某一分支失败时，要准确定位并只重做这一分支，同时保留已完成的兄弟分支。
- 机制：_execute_parallel 用信号量控制并发度。并发度取编译期得到的 plan.parallel_concurrency；只要分支内直接调用的工具不全是“纯读且并行安全”（pure_read 且 parallel_safe），编译器就把并发度降为 1。每个分支从父状态复制变量和会话后独立推进，每次转移都通过 checkpoint_branch，把整个父状态视图（parallel_states/parallel_results 中替换本分支条目）交给顶层保存。所有分支用 gather(return_exceptions=True) 全部跑完，某一分支失败不会取消其他分支。若有分支失败，所有分支的状态和已完成结果随异常一起写入父状态。续跑时，结果和状态都已存在的分支直接复用；失败或未完成的分支从各自保存的子状态继续，而子状态内部又遵循“已完成动作跳过”的规则。若有分支处于等待输入，则按分支 id 排序，选第一个上报等待路径。
- 依据：manyselves/runtime/workflow_host.py:303-449（_execute_parallel），:984-996（_checkpoint_view），:897-911（_completed_nested_state_snapshot）；manyselves/kernel/workflow/compiler.py:322-366（_resolve_parallel_concurrency）；测试 tests/runtime/test_workflow_host.py:695（test_nested_parallel_persists_progress_and_retries_only_failed_branch）、:605（不安全工具串行化）、:834
- 建议位置：第2章 并发编排：并行分支

### Map 条目级并发执行、节流检查点与条目级断点续跑
- 问题：对成百上千个条目逐一运行子工作流（例如逐条核验）时，既要高并发，又不能让每一步都整份落盘把事件循环卡住；中断后也要只补做未完成的条目。
- 机制：_execute_map 用 map_items 按 key_field 和 where 条件选出 (key, item) 列表，用信号量控制并发度（max_concurrency，缺省为全部条目同时运行）。每个条目在 map_states[action][key] 下保存自己的子工作流状态。检查点有两种节奏：条目完成或失败时立即保存；运行中的条目最多每 MAP_CHECKPOINT_SECONDS=1.0 秒保存一次，由 call_later 定时器合并多次写入。另有可选的“先导条目”：设置 lead_seconds 后，其余条目要等先导条目收到第一个流式响应，再加 LEAD_CACHE_SETTLE_SECONDS=3 秒才启动，以便命中提供方的前缀缓存，等待上限为 lead_seconds。全部条目跑完后，若声明了 errors_variable，失败条目只记入错误表，Map 本身仍算成功（部分容错）；否则以第一个失败条目报错，并保存全部条目状态。Map 成功后清空 map_states，只保留结果表。续跑时，已 COMPLETED 的条目直接取回保存的状态，失败或运行中的条目从保存的子状态继续。
- 依据：manyselves/runtime/workflow_host.py:451-645（_execute_map），:49-50 常量，:42-48 LEAD_CACHE_SETTLE_SECONDS；测试 tests/runtime/test_workflow_map_records.py:244、:269（test_map_same_run_resume_reuses_completed_items）、:302、:710（test_map_saves_running_items_at_most_once_a_second）
- 建议位置：第2章 并发编排：数据并行（Map）

### 类型化智能体回合：结构化提交与契约校验
- 问题：让大模型的输出成为可校验的结构化中间表示，而不是自由文本，并能和工作流变量对接。
- 机制：DefinitionAgentInvoker 为每个任务注册 SubmitResultTool，它的参数 schema 就是任务的输出契约。若一个智能体要产出多种契约，则改用“通用形式”：工具只声明一个 object，具体 schema 放在任务消息里，这样各任务的工具列表保持一致，有利于前缀缓存。工具收到提交后执行 output_contract.validate。校验通过时，结果连同输入原值原子写入 agent-results/<会话>/<任务键>.json，并发布 AgentResultMessage 作为本回合的类型化终止信号。AgentExecutionService.dispatch_turn 同时等待三类终止信号，取最先到达者：类型化结果、Error、非流式的自然语言回复。等待的匹配条件包括 run/task/attempt/session 等关联标识。InvokeAgentExecutor 在返回值上再用输出契约校验一次，然后写入工作流变量。
- 依据：manyselves/runtime/tools/submit_result.py:36-122；manyselves/runtime/definition_agent.py:545-595（_tools）、:165-404（_invoke）；manyselves/runtime/agent_execution.py:299-395（dispatch_turn）；manyselves/runtime/typed_agent_turn.py:58-174；manyselves/kernel/executors/base.py:510-607（InvokeAgentExecutor）
- 建议位置：第2章 智能体调用与类型化回合（亦可在第4章结构化中间表示处引用）

### 原会话契约纠偏与增量修正合并
- 问题：模型提交的结构不合契约时，重新开一个会话会丢掉已有推理，成本也高；整份重交又容易引入新的错误。
- 机制：校验失败时，SubmitResultTool._correction 以工具结果的形式，在同一会话里返回 {status: correction_required, error, remaining_attempts, instruction}。instruction 要求只重交出错的条目（带原 id）或出错的键。下一次提交到达时，先用 merge_correction 把修正合并进上次被拒的提交：若修正本身已包含全部必填字段，且没有让带 id 的列表变短，就视为整份重交；否则带 id 的列表按 id 替换或追加，对象字段逐键合并，其他字段直接替换，schema 不允许的顶层字段被丢弃。停止条件有三种：同一错误文本第二次出现；累计失败达到 max_validation_failures=8；声明的恢复策略返回 stop 或 fail。停止时写入 status=failed 的结果文件，并发布失败终止信号。若模型只回了自然语言、没有提交，则按恢复策略在同一会话追加一条内部纠正消息（<submission_correction>），默认最多 2 次。回合成功后，drop_rejected_attempts 从会话历史中删去被拒的提交及对应的纠正提示，后续回合只读到被采纳的答案。
- 依据：manyselves/runtime/tools/submit_result.py:100-180、:209-252（merge_correction）；manyselves/runtime/typed_recovery.py:272-356；manyselves/runtime/definition_agent.py（_recovery_prompt 约 :723-747，_settle :613-624）；manyselves/runtime/conversation_history.py:258-295（drop_rejected_attempts）；manyselves/definitions/standard/recovery/typed-turn-recovery.yaml
- 建议位置：第2章 智能体回合的异常恢复（或第4章 核验机制）

### 声明式回合恢复策略与无进展保护
- 问题：把“模型没提交”“输出被截断”“工具轮数用尽”“提交不合格”等情形的处理方式从代码中抽出，由定义文件声明，同时防止陷入无效的循环。
- 机制：恢复事件共 8 种：invalid_structured_output、natural_language_without_submission、max_tokens、tool_slice_boundary、no_progress、tool_contract_error、completed_tool_result、provider_error。恢复动作共 5 种：correct、continue、stop、reuse_result、fail。RecoveryController.decide 只执行策略中声明过的规则，未声明就抛 RecoveryPolicyError，没有隐式默认。它按事件种类累计尝试次数，超过 max_attempts 就返回 stop。默认策略 typed-turn-recovery 的规则是：自然语言未提交→纠正，最多 2 次；结构化输出不合格→纠正；达到输出上限→续写；工具片段到边界→续写；无进展→停止；已有完成结果→复用。execute_with_recovery 的循环是：派发回合，解释终止信号，若需要恢复则判定动作，再构造下一条内部消息。续写类事件会先由 _ProgressObserver 比较会话中的“模型/工具事件摘要集合”是否新增；没有新增就按 no_progress 处理（策略为 stop）。若必需上下文已经超过提供方窗口（context_budget_exhausted），直接停止，不再纠正。
- 依据：manyselves/kernel/recovery/models.py:7-23；manyselves/kernel/recovery/controller.py:15-55；manyselves/runtime/agent_recovery.py；manyselves/runtime/agent_execution.py:397-515（execute_with_recovery）、:190-199；manyselves/runtime/definition_agent.py（_ProgressObserver/_event_digests 约 :781-825）
- 建议位置：第2章 异常恢复机制（回合级）

### 工具参数 JSON 局部修复与提供方请求有界重试
- 问题：模型在很长的流式工具参数里偶尔会写错 JSON 语法；整条重采样耗时与原输出相当。网络或服务的临时故障也需要自动重试。
- 机制：Anthropic 提供方在流式解析失败时，先读完剩余流，再调用 repair_tool_json，最多修复 MAX_REPAIRS=4 处。可修的错误限于四类：} 或 ] 前多余的逗号、连续两个逗号、下一个对象开始前上一个对象未闭合、字符串内的原始换行（strict=False 直接接受）。修复只改分隔符，不改模型写下的任何值，修复后的值仍须通过工具契约。修不好时抛 MalformedModelOutputError。AgentLoop 对每次物理请求用 classify_runtime_error 分类：429 按 Retry-After 等待（上限 120 秒），否则第一次重试等 5 秒、之后等 15 秒；超时和连接错误等 1 秒/3 秒；5xx 等 2 秒/5 秒；格式损坏等 1 秒/3 秒；401/403、400 类请求错误、409 和校验错误不重试。_MAX_PROVIDER_RETRIES=2，即同一请求最多 3 次物理尝试。重试前会询问可选的 provider_recovery_decider（可返回 continue/stop/fail），并为每次尝试写一条用量记录（retry_decision 等字段）。
- 依据：manyselves/runtime/providers/tool_json_repair.py:16-73；manyselves/runtime/providers/anthropic_provider.py 约 :568-585（ValueError→_finish_broken_tool_input）、约 :873-881；manyselves/runtime/runtime_errors.py:22-146；manyselves/runtime/loops/agent_loop.py:91（_MAX_PROVIDER_RETRIES）、约 :3120-3257；测试 tests/runtime/test_anthropic_malformed_stream.py
- 建议位置：第2章 异常恢复机制（请求级）

### 运行失败定位与可重试性分类
- 问题：Run 失败后，需要知道失败发生在嵌套结构中的哪一处，以及能否靠重跑解决，以便决定自动续跑还是交给人处理。
- 机制：describe_failure 从顶层状态出发，沿 subworkflow_states、map_states[key]、parallel_states[branch] 递归查找最深的失败动作，得到形如 ["map动作[条目key]", "子动作"] 的路径。分类规则按顺序判断：错误文本含“run cancelled by user”判为 cancelled。若动作记录了运行时自己的结论 failure{category, retryable}，以该结论为准：不可重试判为 provider，malformed_output 判为 model，其余判为 temporary。之后依次按错误文本匹配：stopped before step 判为 stopped，attention budget exceeded 判为 program（不可重试），限流、超时、连接、5xx 等判为 temporary。若动作类型是 invoke_agent，判为 model（可重试）。其余一律判为 program（不可重试）。
- 依据：manyselves/runtime/run_failure.py:1-152（describe_failure/_classify/_deepest）；manyselves/runtime/typed_agent_turn.py:177-191（turn_failure）；测试 tests/runtime/test_run_failure_verdict.py
- 建议位置：第2章 失败判定与恢复策略

### 同一运行续跑与有界自动续跑
- 问题：中断或失败后要在同一 Run 标识下继续，不重复已完成的工作；临时故障应自动续跑，但次数必须有限，避免无限重试。
- 机制：GenericCapabilityRuntimeBinding.resume 的流程：已完成或正在执行的 Run 直接返回。若失败类别是 stopped（部分运行），先清除 stop_before 设置。接着重新编译当前定义：若与冻结计划不同，或 step-code.json 中记录的步骤代码指纹与当前不同，就改为原位重跑（rerun）；处于 WAITING 的 Run 必须走输入接口；其他情况沿用冻结计划和已保存的状态，交给宿主继续执行。动作级跳过由内核的 reuse_completed 完成；智能体回合级复用由 FileAgentResultStore.completed_for 完成，要求会话、任务键、输入值三者全部一致。RunSupervisor 在每次执行结束时被回调：若失败可重试且已自动续跑次数小于 max_auto_resumes=2，则等待 resume_delay_seconds=5 秒后以 automatic=True 续跑；否则向主智能体发送 <run_notice> 通知。用户手动续跑会把计数清零；用户停止会撤回已排程的自动续跑。
- 依据：manyselves/runtime/generic_binding.py:244-276（resume）、:624-632（_code_changed）；manyselves/application/run_supervisor.py:38-163；manyselves/application/workflow_projection.py:251-294；manyselves/runtime/agent_results.py:93-113
- 建议位置：第2章 中断恢复与续跑

### 原位重跑与基于内容指纹的未变更步骤跳过
- 问题：定义、代码或输入修改后要重新执行，但不应重复付出所有未受影响步骤的模型调用和计算代价。
- 机制：rerun 把运行目录中除保留项以外的内容移入 versions/v<n>；保留项包括 agent-memo、step-memo、versions、start-input.json 和冻结输入。然后用当前计划和保存的起始输入新建状态，并把该 Run 标记为回放模式。程序步骤由 RunStepMemo 处理：键是对以下内容做的 SHA-256，包括步骤 id、工具定义、实现代码的模块闭包（经 AST 解析出包内 import 的源文件）、包内非定义数据文件、输入参数、工作区源文件列表（路径、大小、mtime）、全局知识库，以及冻结输入的内容。命中时，按记录把文件写回（内容寻址的 blob），删除记录中应删除的文件，并返回结果（reused=True）。规则是“前缀回放”：只要某一步未命中，从这一步起此后所有程序步骤都真实执行，因为后续步骤可能读取前面步骤写出的文件。模型回合由 FileAgentTurnMemo 处理：键是模型所见全部内容的指纹，包括系统提示、任务消息、工具 schema、输出 schema、图片字节摘要和此前的规范化会话历史；命中则直接回放结果和会话增量。调用了领域工具的回合不回放，因为回放会跳过其副作用。
- 依据：manyselves/runtime/generic_binding.py:1-18（模块说明）、:278-325（rerun）、:390-430（版本归档/还原）、:85（_KEPT_ON_RERUN）；manyselves/runtime/step_memo.py:1-24、:300-523；manyselves/runtime/agent_memo.py:81-194；manyselves/runtime/definition_agent.py:278-298、:437-489（_replay）、:386-399（_remember）
- 建议位置：第2章 状态演进与增量重执行（亦可在第5章消融实验中引用）

### 带标签的协同取消与已完成进度保留
- 问题：用户取消时，要停下所有并发中的模型请求、工具和子进程，并留下准确的终态。同时要把“用户取消”和“进程退出”区分开：后者应保持可续跑。
- 机制：DetachedRunTaskOwner.cancel 调用 task.cancel("run cancelled by user")；若任务未结束，每 1 秒重复一次，防止某段代码吞掉取消信号。在宿主内部，异步 gather 会把取消传到各并行分支和 Map 条目。dispatch_turn 捕获 CancelledError 后，调用 loop.cancel_current()：设置取消标志并取消正在执行的工具任务，然后最多等待 TURN_STOP_GRACE_SECONDS=30 秒让该回合收尾。子进程运行在独立进程组中，取消时整组先收 SIGTERM，0.5 秒后收 SIGKILL，确保不再有进程写文件。顶层宿主区分两种取消：带标签的取消，用 _ThrottledSave.latest（包含嵌套子步骤最新进度的父状态视图）构造 FAILED 状态并保存，因此已完成的条目和分支得以保留；无标签的取消（进程关闭），只 flush 未写入的状态并让 Run 保持 RUNNING，以便日后续跑。账户关闭时 close() 等待任务自然结束而不主动取消，以免留下状态不一致的 RUNNING。
- 依据：manyselves/runtime/run_lifecycle.py:123-165；manyselves/runtime/workflow_host.py:189-211；manyselves/runtime/agent_execution.py:70-89、:383-387；manyselves/runtime/loops/agent_loop.py:1833-1839（cancel_current）；manyselves/runtime/subprocesses.py（terminate_process_tree）；测试 tests/runtime/test_workflow_host.py:1787/1804/1814、tests/runtime/test_workflow_map_records.py:302、tests/runtime/test_agent_turn_cancellation.py:82
- 建议位置：第2章 运行生命周期管理：取消与中断

### 模型切换后的继续与重算策略
- 问题：Run 执行到一半更换了模型或参数：是保留旧模型的成果继续执行，还是用新模型全部重算。
- 机制：每个回合开始时固定“作答模型身份”：提供方类名、模型名，以及对 config_id、provider_type、api_base、model、temperature、max_tokens、max_output_tokens 的 16 位 SHA-256 摘要。这个身份随回合记录写入回合记忆。普通续跑（resume）保留已完成的步骤和回合，不管是哪个模型给出的，剩余部分由当前模型执行。选择重算（recompute=True）时，先写入 model-reuse.json 置 current_model_only，再做原位重跑；回合记忆只回放模型身份与当前一致的回合，其余回合重做。下一次用户手动普通续跑会清除这个标志；自动续跑不改变用户上一次的选择。
- 依据：manyselves/runtime/definition_agent.py:328-334、:406-435（_model_identity）、:459；manyselves/runtime/agent_memo.py:119-136；manyselves/application/workflow_projection.py:251-294；manyselves/application/main_run_tools.py（ResumeRunTool 描述）
- 建议位置：第2章 中断恢复与续跑（小节：模型变更）

### 工具结果持久化与副作用防重
- 问题：恢复或重跑时，不应重复执行有副作用的工具，也不应把已完成的工具结果白白丢掉。
- 机制：每个工具定义声明 side_effect（pure_read、run_local_write、shared_write、external_network、terminal、ordered_state，默认 ordered_state）、parallel_safe 和 reuse_result。(1) 工作流中直接调用的工具：CapabilityToolAdapter 先用输入契约校验参数。若声明了 reuse_result，则以 run、task、tool 和规范化参数的 SHA-256 为键查询 RunToolResultIndex（tool-result-index.jsonl，整文件原子替换），命中即返回 reused=True；未命中则执行，结果经输出契约（或错误契约）校验后写入索引。(2) 原位重跑：由步骤记忆按前缀规则回放，并精确复现文件写入和删除。(3) 带领域工具的模型回合：不进入回合记忆回放。(4) 运行期间所有程序步骤在步骤记忆的 asyncio.Lock 下串行执行，保证每一步记录到的文件改动只属于它自己。(5) 智能体循环中，只有同一轮内全部为“纯读且并行安全”的工具调用才并发执行；每轮最多执行 max_tool_calls_per_round=4 个，超出的有副作用调用推迟到下一轮。(6) 工具片段边界的续写提示会明确要求“不要重跑已完成的工具”。
- 依据：manyselves/kernel/definitions/models.py:66-85（ToolDefinition）；manyselves/runtime/tool_adapter.py:133-213；manyselves/runtime/tools/result_memory.py:22-150；manyselves/runtime/step_memo.py:491-523；manyselves/runtime/definition_agent.py:452-455；manyselves/runtime/loops/agent_loop.py 约 :3337-3400；manyselves/config/schema.py:84-85
- 建议位置：第2章 工具调用与副作用管理

### 会话身份与对话历史的持久化恢复
- 问题：智能体会话要能跨动作、跨进程重启和分叉延续，同时让运行时本身不感知具体业务。
- 机制：ConversationRecord 由 conversation_id、key（agent_id、value、mode，其中 mode 取 ephemeral、run 或 persistent）、run_id、external_session_id 和 forked_from 组成，由内核执行器负责创建、解析、重置和分叉，并作为工作流变量保存在状态中。跨 Run 的会话登记在 Work/conversations.json。每次调用结束时（无论成败，写在 finally 中），完整会话历史原子写入 conversations/<id>.json。进程内的会话按 (workflow_id, conversation_id) 缓存为活动 AgentLoop。新建会话时，先恢复自身历史；若没有，则恢复分叉源的活动会话或其持久化历史。子流程、并行和 Map 中新开的会话，以“前缀.变量”为键写回父状态，便于后续动作在重启后按键找到。每次执行结束时 close_workflow 释放所有活动会话，续跑时再从磁盘恢复。
- 依据：manyselves/kernel/conversations/models.py；manyselves/kernel/executors/base.py:303-450；manyselves/runtime/conversation_history.py:298-339；manyselves/runtime/conversation_store.py；manyselves/runtime/agent_execution.py:202-297、:564-577；manyselves/runtime/definition_agent.py:597-611、:626-629；manyselves/runtime/workflow_host.py:871-894（_new_conversations）
- 建议位置：第2章 会话状态管理

### 后台运行的接纳与生命周期所有权
- 问题：启动 Run 时，要让调用方同步得到参数和编译类错误；一旦开始执行，又要立即返回，让 Run 在后台运行；此外同一个 Run 不能被重复启动。
- 机制：accept_after_persisted_state 用 create_task 在后台运行，同时等待“首次状态落盘”信号（StartAwareFileWorkflowStateStore.save 触发回调）。若任务在落盘前就结束，说明是校验或编译错误，同步抛给调用方；落盘后再失败，以持久化的 FAILED 状态为准。is_active(run_id) 防止同一 Run 被重复执行。所有启动、续跑和自动续跑都经过 run_admission 互斥锁，维护或切换项目期间不会插入新工作。
- 依据：manyselves/runtime/run_lifecycle.py:39-121；manyselves/application/runtime_facade.py:193-219；manyselves/application/run_supervisor.py:147-167
- 建议位置：第2章 运行生命周期管理

### 部分运行（停在指定步骤前）
- 问题：调试或分阶段交付时，需要让运行在某个步骤前停下，之后再从这里继续。
- 机制：run-options.json 中记录 stop_before 列表。宿主在每个动作开始前读取它，遇到列表中的动作就抛出“run stopped before step X as requested”，Run 被记为 FAILED，类别为 stopped，不可自动重试。之后用户续跑时会清除该设置，从这一步继续执行。
- 依据：manyselves/runtime/workflow_host.py:255-256；manyselves/runtime/generic_binding.py:327-346、:258-261；manyselves/kernel/executors/base.py RuntimeContext.stop_before；测试 tests/runtime/test_workflow_host.py:1866
- 建议位置：第2章 运行生命周期（可作小节末补充）

## 可形式化
- 状态转移函数：δ(P, S, e) → (S', E)。其中 e ∈ {Start, Succeeded(a,r), Failed(a,err,r?), CompleteNested}，E 至多包含一个 Execute(a)。可写成伪代码，依据 transitions.py:106-227。
- 运行级状态机：PENDING →Start→ RUNNING。RUNNING →(无效果且最后一个动作完成)→ COMPLETED；→(请求输入)→ WAITING；→(动作失败/用户取消/停在指定步骤)→ FAILED。WAITING →(提供输入)→ RUNNING。FAILED →(续跑)→ RUNNING。“中断”不是持久化状态：它是 status=RUNNING 且 is_active=false 的派生状态（generic_binding.get_run 中的 active 字段）。依据 models.py:38-44、workflow_host.py:189-242、run_lifecycle.py。
- 动作级状态机：PENDING→RUNNING→{COMPLETED, WAITING, FAILED}。续跑时 Start 从 next_action_index 起跳过连续的 COMPLETED 动作（reuse_completed）。依据 transitions.py:178-187。
- 续跑决策算法：若 status=COMPLETED 或任务正在执行，直接返回；若失败类别为 stopped，清除 stop_before；若 compile(当前定义) ≠ 冻结计划 或 代码指纹 ≠ step-code.json，执行 rerun；若 status=WAITING，报错；否则 execute(冻结计划, 已存状态)。依据 generic_binding.py:244-276。
- 自动续跑规则：若 failed ∧ retryable(c) ∧ n_auto < N_max(=2)，则 n_auto += 1，等待 Δ=5 秒后续跑；否则通知主智能体。用户手动续跑时 n_auto := 0。依据 run_supervisor.py:107-121。
- 失败分类函数 classify(kind, error, verdict)：先看取消标记；再看运行时结论（verdict）；再按 stopped、超预算、临时故障的正则匹配错误文本；kind=invoke_agent 判为 model；其余判为 program。可写成判定表或决策树。依据 run_failure.py:251-273。
- 最深失败定位：递归函数 deepest(P, S, path)，依次进入 subworkflow_states、map_states[k]、parallel_states[b]。依据 run_failure.py:276-321。
- 类型化回合恢复循环：派发→解释→{Completed: 返回 | Stopped: 停止 | Required/Progress: decide → {correct/continue: 构造新回合并继续循环 | reuse: 复用 | stop/fail}}。依据 agent_execution.py:397-515。
- 恢复控制器计数规则：attempt_k = attempt_k + 1；若 max_k 存在且 attempt_k > max_k，返回 STOP，否则返回所声明的动作。依据 controller.py:15-44。
- 提交纠正的停止条件：stop ⇔ repeat(err) ≥ 2 ∨ failures ≥ 8 ∨ decision ∈ {stop, fail}。依据 submit_result.py:124-139。
- 修正合并 merge_correction(R, C, schema)：若 required ⊆ keys(C) 且没有带 id 的列表变短，返回 C；否则对每个字段 f：带 id 的列表按 id 合并，对象逐键合并，其余字段替换；最后过滤 schema 不允许的字段。依据 submit_result.py:209-252。
- 步骤记忆键：k = SHA256(task_id, def, code_closure, data_digest, source_digest, args)。前缀回放规则：replaying ∧ hit(k) ⇒ 跳过；否则 replaying := false，从此全部步骤真实执行。依据 step_memo.py:353-372、:491-523。
- 回合记忆键：k = SHA256(system, prompt, tools, output_schema, image_digests, canonical(history))。依据 agent_memo.py:81-101。
- 节流保存策略：save(s) ⇔ now ∨ s.status≠RUNNING ∨ ¬sparing ∨ t − t_last ≥ 2s。Map 中运行中条目的节流间隔为 1 秒。依据 workflow_host.py:1025-1039、:510-516。
- 工具 JSON 修复：最多迭代 4 次，每次 json.loads 失败就按错误位置匹配 4 类局部改写；改写不了返回 None，触发重采样。依据 tool_json_repair.py:35-73。
- 并行度编译规则：conc(p) = max_concurrency 或 |branches|，前提是分支内直接调用的工具全部满足 pure_read ∧ parallel_safe；否则 conc(p) = 1。依据 compiler.py:322-366。
- 结构图：三层架构，即“领域能力绑定 → 运行时宿主 → 无状态内核”，旁边并列执行器注册表、状态存储端口和事件汇。依据 workflow_host.py:101-120、kernel/ports、generic_binding.py:496-566。

## 建议图表
- 图：运行时分层架构图。从上到下依次为领域能力模块（定义文件 + 工具实现）、通用能力绑定（启动、续跑、重跑、取消）、运行时宿主（效果执行、检查点、事件日志）、无状态工作流内核（状态转移）、执行器注册表。旁边标出持久化工件：resolved-plan.json、runtime-state.json、workflow-events.jsonl、agent-results/、conversations/、agent-memo/、step-memo/、tool-result-index.jsonl、versions/。
- 图：Run 生命周期状态机，包含 PENDING、RUNNING、WAITING、COMPLETED、FAILED，以及派生的“中断”状态；边上标出触发事件和续跑、自动续跑、取消路径。
- 图：内核与宿主的交互时序图，即 Start → ExecuteAction → 执行器 → ActionSucceeded/Failed → 保存 的循环。
- 图：嵌套状态树示意。父 WorkflowState 中的 parallel_states[b]、map_states[k]、subworkflow_states[a] 各自内嵌一个完整的子状态，并标出失败路径定位的示例。
- 图：类型化回合的恢复流程图，包括提交、契约校验、原会话纠正（增量合并）、停止条件，以及自然语言未提交时的纠正、输出截断后续写、无进展时停止。
- 表：恢复事件、默认动作、次数上限对照表（依据 typed-turn-recovery.yaml）。
- 表：提供方错误分类与重试延迟表（依据 runtime_errors.py:71-146），列出 rate_limit、timeout、connection、server、malformed_output、authentication、invalid_request、conflict、validation、unknown。
- 表：运行失败类别（temporary、model、cancelled、stopped、program、provider），说明各自的判定依据、是否自动续跑和处理建议。
- 表：四个层级的复用机制对比，即动作级跳过、分支/条目级续跑、智能体结果复用、原位重跑时的步骤记忆与回合记忆；列出各自的键、存储位置、适用场景和不适用条件（如带工具的回合不回放）。
- 表：工具副作用分级（side_effect 六类）与并发、复用策略的对应关系。
- 图（可选）：Map 先导条目与前缀缓存预热时序。此图更适合放在研究内容 2 一章。

## 指标与数据
- [当前代码可直接计算或离线复现] 运行时恢复类单元测试的通过情况（可作为功能正确性证据）：测试位于 tests/runtime/test_workflow_host.py（含并行只重试失败分支、取消保留进度、部分运行等）、test_workflow_map_records.py（条目续跑、取消保留已完成条目、1 秒节流）、test_agent_turn_cancellation.py、test_run_failure_verdict.py、test_anthropic_malformed_stream.py、test_submit_result_merge.py、test_typed_recovery.py。当前容器未安装 pytest 和依赖，未实际运行，需要先安装环境（uv.lock）。全仓库约 2100 个 test 函数（grep 计数）。
- [需要用户 Mac 上的运行数据] 原位重跑时跳过和执行的程序步骤数及各步耗时：每次执行结束由 RunStepMemo.report() 写入 Work/runs/<run>/step-memo/last-execution.json，内容为 {skipped, executed, steps:[[task, seconds]]}。可用于“未变更步骤跳过”的消融实验（关闭回放与开启回放对比）。
- [需要用户 Mac 上的运行数据] 模型回合记忆的命中次数：Work/runs/<run>/agent-memo/hits.jsonl，每次命中写一行。可统计重跑时节省的模型调用次数。
- [需要用户 Mac 上的运行数据] 提供方请求重试次数、重试原因、每次尝试的 token 与耗时：由 UsageLedger 记录（usage_ledger.py），字段包括 attempt、retry_decision、attempt_disposition、error_class、round_reason（如 provider_retry、semantic_correction、long_output_continuation）。可据此统计纠正回合占比、重试占比等。
- [需要用户 Mac 上的运行数据] 条目级失败与完成事件、动作耗时：Work/runs/<run>/workflow-events.jsonl 中有 action.started、action.completed、action.failed、map.item.completed、map.item.failed、tool.invoked（带 reused 标记）、agent.invoked 等事件，每行带 ts，可还原执行时间线和并发度。
- [需要用户 Mac 上的运行数据] 超出注意力预算的回合及处理方式：Work/runs/<run>/budget-notes.jsonl，action 取 fresh_conversation 或 sent_over_budget。此项属于研究内容 2，但由本模块写出。
- [需要用户 Mac 上的运行数据] 自动续跑次数及最终成败：RunSupervisor 的计数只在内存中，不落盘；只能从 <run_notice> 通知文本（发给主智能体的会话）或应用日志中“auto-resuming run”一行恢复。若要做实验，可能需要补充记录。
- [需要新做实验或新开发] 中断后续跑与从头重跑的时间、费用对比（恢复收益）：可设计故障注入实验：在 Map 条目执行到 x% 时取消或杀进程，再续跑，统计重复调用数和额外耗时；对照组为不保存 map_states 或从头运行。代码已支持，但需要实验脚本。
- [需要用户 Mac 上的运行数据] 工具 JSON 修复成功率与重采样率：修复成功时，日志中有“Repaired a broken tool input”；失败时有“Broken tool input could not be repaired”，并在用量记录中留下 raw_output。只适用于 Anthropic 提供方路径。
- [需要用户 Mac 上的运行数据] 契约纠正轮次分布（一次通过率、纠正后通过率、失败率）：可从 agent-results/*.json 的 status 和 reason，以及 conversations/*.json 中 correction_required 工具结果的数量统计。注意：成功回合的历史已被 drop_rejected_attempts 清理，被拒的提交不再出现在会话历史里，需改从用量记录中 round_reason=semantic_correction 的条目统计。
- [git 历史中可恢复] git 历史中的恢复机制演进（若需对比旧方案）：可用 git log -- manyselves/runtime/workflow_host.py 等命令查看。本笔记未逐条整理历史版本；论文不宜写按日期的调试流水账。

## 对 Gemini 说法的核对
- ① “坏工具 JSON 自愈/重试”：部分成立。成立的部分：Anthropic 提供方在流式工具参数解析失败时，先读完流，再由 repair_tool_json 做最多 4 处局部修复，只修多余逗号、重复逗号、未闭合对象和字符串内原始换行，不改模型写下的值；修不好就抛 MalformedModelOutputError，被分类为 malformed_output（可重试），由 AgentLoop 自动重采样，每个请求最多重试 2 次（共 3 次尝试），间隔 1 秒/3 秒。依据：providers/tool_json_repair.py、anthropic_provider.py 约 :568-585 与 :873、runtime_errors.py:22-35/:135-141、agent_loop.py:91 和约 :3183。不成立的部分：OpenAI 兼容提供方（openai_provider.py:513-520、:550-560）在 JSON 解析失败时只记一条警告，并把参数置为空字典 {}，没有修复也没有重采样；空参数随后会被工具契约拒绝，再走契约纠正或工具报错。默认配置的 provider 是 "openai"（config/schema.py:78-79），所以“自愈”只覆盖 Anthropic 路径。另需注意：“坏 JSON”指语法错误；语法正确但结构不合契约的情况，走的是 ③ 的契约纠偏，不是这里的重试。
- ② “未变更步骤跳过与条目级断点续跑”：成立，但有三点要说清。(a) 存在两种不同的跳过：普通续跑靠内核 reuse_completed 跳过已完成动作，并靠智能体结果文件按输入匹配后复用；原位重跑（定义或代码变更时 resume 会自动转为重跑）才使用基于内容指纹的步骤记忆和回合记忆。依据：transitions.py:113-122/:184-186、generic_binding.py:244-325、step_memo.py、agent_memo.py。(b) 步骤记忆是“前缀回放”：一旦某一步变了，此后所有程序步骤都重新执行，并不是逐步独立判断（step_memo.py:15-20、:500-510）。模型回合不受这个前缀规则约束；但带领域工具的回合不进入回合记忆，不会被回放（definition_agent.py:452-455）。(c) 条目级断点续跑成立：Map 的 map_states 保存每个条目的子状态，续跑时已完成条目直接取回，失败或运行中条目从子状态继续（workflow_host.py:477-483、:518-521、:550-553；测试 test_map_same_run_resume_reuses_completed_items）。并行分支同理，属于分支级续跑（workflow_host.py:326-344）。
- ③ “原会话契约纠偏”：成立。submit_result 校验失败时，不开新会话，而是以工具结果的形式在同一会话返回 correction_required、错误信息、剩余次数和“只交出错部分”的指令；下一次提交由 merge_correction 合并进被拒版本后再校验（submit_result.py:100-157、:209-252）。同一错误第二次出现、累计失败 8 次、或恢复策略判停时，会失败结束。模型只回自然语言不提交时，同样在原会话追加一条内部纠正消息，默认最多 2 次（typed-turn-recovery.yaml、typed_recovery.py:305-356）。成功后会从历史中剔除被拒的尝试（conversation_history.py:258-295）。
- ④ “协同取消”：成立（指自上而下传播、各层协作的取消）。用户取消时，以带标签的 CancelledError（"run cancelled by user"）下发，未结束则每 1 秒重复一次（run_lifecycle.py:123-144）。gather 把取消传给并行分支和 Map 条目；智能体回合捕获后调用 cancel_current()，停掉模型请求和工具任务，最多等待 30 秒收尾（agent_execution.py:70-89、:383-387）；子进程整组终止（subprocesses.py）。宿主用最新的嵌套检查点视图记录 FAILED，保留已完成的条目和分支（workflow_host.py:189-211；测试 test_map_user_cancel_keeps_completed_items_for_resume、test_one_run_cancel_stops_parallel_agent_turns_through_the_host）。无标签的取消（进程关闭）不判失败，而是保持 RUNNING，可以续跑。需要说明：如果“协同取消”是指“一个分支失败就取消其他兄弟分支”，那么不成立。并行分支和 Map 条目都用 gather(return_exceptions=True) 全部跑完，失败只被收集，不触发对兄弟分支或条目的取消（workflow_host.py:373-379、:594-598）。

## 论文中应避免的词
- Runtime Host → 运行时宿主 / 执行引擎宿主层
- Kernel / StatelessWorkflowKernel → 无状态工作流内核 / 状态转移内核
- Capability → 领域能力模块 / 可插拔能力模块
- Same-run resume → 同一运行续跑 / 原地续跑
- rerun in place → 原位重跑 / 版本化重执行
- step memo → 程序步骤结果记忆 / 基于内容指纹的步骤缓存
- turn memo / agent-memo → 模型回合记忆 / 回合级结果缓存
- typed turn → 类型化回合 / 结构化输出回合
- submit_result → 结构化结果提交工具（正文可写“结果提交工具”）
- tool slice boundary → 工具调用轮次上限 / 工具执行片段边界
- attention budget → 上下文预算 / 注意力预算
- lead item / lead_seconds → 先导条目 / 缓存预热条目
- Main（主会话智能体）→ 主控智能体 / 交互主智能体
- settled listener → 执行结束回调
- admission → 运行准入控制
- stop_before / partial run → 部分运行 / 断点停止
- codex-style（checkpoints.py 文档字符串中的说法）→ 不要出现，可改称“基于操作日志的可逆检查点”
- “5 agents”（checkpoints.py:3 的旧注释）→ 已过时，不要引用
- mimo / mimo-v2.5-pro（默认模型名）→ 正文改称“所用国产大模型”或在实验设置中如实写明型号，不要作为机制名
- Gemini 印象描述中的口语说法“自愈”→ 改为“局部语法修复与有界重采样”

## 待问作者
- 论文中的“检查点”指什么？代码里有两套机制：一是工作流 Run 的状态检查点（runtime-state.json，按转移保存）；二是 checkpoints.py 的 CheckpointManager，它只用于交互式主会话（LoopManager 创建的 AgentLoop），记录可逆的文件操作日志和会话快照，用于回滚。工作流中的智能体由 DefinitionAgentInvoker 创建，没有 loop_manager，不会产生后者。请作者确认论文是否两者都写，以及如何命名。
- 失败的智能体回合（例如纠正用尽）在续跑时，会从持久化的会话历史恢复，而这份历史含有失败尝试（_settle 只在成功时裁剪）。这是有意设计（让模型看到之前的错误），还是希望续跑时干净重来？
- OpenAI 兼容提供方路径下，坏 JSON 被静默置为空参数、不做修复。实验所用的模型（默认 provider=openai）是否实际遇到过这种情况？论文是否需要把“局部修复”限定为某一类提供方？
- 自动续跑计数（max_auto_resumes=2）只在内存中保存，进程重启后清零。实验或论文是否需要把它当作持久化的上限来描述？
- 进程重启后处于 RUNNING 的 Run 不会自动续跑（代码中没有启动时扫描续跑的逻辑），需要用户或主智能体调用 resume_run。论文描述“异常恢复”时，是否把这一点写成人在回路的设计？
- 运行期间所有程序（工具）步骤在步骤记忆锁下全局串行，只有模型回合真正并发。论文的并发性能分析是否要明确这一点？是否有 Map 中大量确定性工具计算受此限制的实测？
- SemanticTraceRecorder（semantic_trace.py）目前只在测试中使用，生产代码未接入。论文是否需要提及“语义轨迹比对”？
- 论文实验中“中断—续跑”的收益数据，是否有真实运行目录（Work/runs/*）可用？它们在作者 Mac 上，本环境中没有。

## 详细事实笔记
"# 研究内容一（后半）代码事实笔记：通用执行运行时、智能体调用、持久化与恢复\n\n> 范围：manyselves/runtime/* 与 kernel/workflow、kernel/recovery、kernel/executors，以及 application 层的运行监督部分。代码版本为 main 分支 2026-10-29（HEAD 8db32b4）。下文的“路径:行号”均指该版本。\n\n## 0. 总体分层（建议作为 2.x 节开头的结构图）\n\n系统的执行部分分三层：\n\n1. **无状态工作流内核**（`kernel/workflow/transitions.py` 中的 `StatelessWorkflowKernel`）：纯函数 `transition(plan, state, event) -> WorkflowTransition(state, effects, events)`。它不读写磁盘，也不调用模型或工具。\n2. **运行时宿主**（`runtime/workflow_host.py` 中的 `WorkflowRuntimeHost`）：执行内核给出的效果，包括调用执行器、并行分支、Map 条目、子工作流；负责状态检查点和事件日志。\n3. **通用能力绑定与应用层**（`runtime/generic_binding.py` 中的 `GenericCapabilityRuntimeBinding`；`application/run_supervisor.py`；`application/workflow_projection.py`）：编译领域定义、后台启动、续跑、原位重跑、取消、自动续跑和结果投影。这一层“不认识任何具体能力”，领域能力只提供定义文件和工具的 Python 实现（generic_binding.py:1-18）。\n\n执行器注册表（`kernel/executors/base.py:806 build_builtin_executor_registry`）为每种动作提供一个与业务无关的执行器：设置/追加/合并变量、调用工具、校验契约、创建/解析/重置/分叉会话、记录写入与选择、调用智能体、请求输入、失败、发布结果、结束。底层引擎因此与具体业务解耦：业务只出现在定义文件和工具实现中。\n\n## 1. Run 的状态模型与生命周期\n\n### 1.1 持久化状态\n`WorkflowState`（kernel/workflow/models.py:455-492）是一份完整的 Run 状态，字段如下：\n- `status`：PENDING / RUNNING / WAITING / COMPLETED / FAILED（:38-44）\n- `variables`（工作流变量）、`conversations`（会话记录）、`outputs`（已发布的结果）\n- `actions`：每个动作的执行状态（同为 5 种取值），包括 output、error，以及 `failure`（运行时对失败来源的结论）\n- `next_action_index` / `next_action_id`：下一步执行的位置\n- `control_steps` / `control_frames`：控制流计数和 for_each 循环帧\n- `waiting_input`：等待输入时的描述；嵌套时带 `path`\n- 嵌套子状态：`parallel_states[并行动作][分支]`、`parallel_results`、`subworkflow_states[动作]`、`map_states[Map动作][条目key]`\n\n要点：并行分支、子工作流和 Map 条目的完整子状态，都嵌在同一份父状态里。所以一个 runtime-state.json 就能描述整个 Run 的嵌套进度，这是分支级和条目级续跑的基础。\n\n### 1.2 Run 目录中的持久化工件（均位于 `Work/runs/<run_id>/`）\n- `resolved-plan.json`：冻结的编译计划，含定义快照（state_store.py:393）。续跑时使用冻结计划，而不是当前定义（workflow_host.py:129-149）。\n- `runtime-state.json`：权威状态，原子替换写入（state_store.py:397-403）。\n- `workflow-events.jsonl`：事件追踪，逐行追加，带时间戳。\n- `start-input.json`：起始输入，供重跑使用。`step-code.json`：步骤代码的指纹。`run-options.json`：stop_before 设置。\n- `agent-results/<会话>/<任务键>.json`：类型化回合的结果，包括 input、status、result、reason。\n- `conversations/<会话>.json`：完整会话历史。\n- `agent-memo/`、`step-memo/`：回合记忆和步骤记忆。`tool-result-index.jsonl`：工具结果索引。`versions/v<n>/`：重跑前归档的旧版本。\n- 工作区级的 `Work/conversations.json`：跨 Run 的会话登记。\n\n### 1.3 生命周期\n- **启动**：`start()` 编译入口工作流，并预先绑定计划用到的所有工具，确保缺少实现时在建立状态前就报错（generic_binding.py:163-201）。之后由能力自身把公开输入投影为初始变量（或用输入契约校验），生成 `WorkflowState.for_plan`，保存计划和起始输入，再交给宿主执行。\n- **后台接纳**：`DetachedRunTaskOwner.accept_after_persisted_state`（run_lifecycle.py:81-121）在后台建立任务，等待“首次状态落盘”信号。落盘前失败的（校验或编译错误）同步抛给调用方；落盘后再失败的，以持久化的 FAILED 为准。`is_active` 防止同一 Run 被并发执行两次。所有启动和续跑都经过 `run_admission` 互斥（runtime_facade.py:193-219）。\n- **运行**：宿主循环执行“内核转移 → 保存 → 执行一个效果 → 结果回送”（workflow_host.py:154-243）。\n- **等待**：请求输入的执行器返回 `workflow_status=WAITING` 和 `waiting_input`。嵌套等待用 `_prepend_waiting_path` 加上路径段（parallel/subworkflow）。`resume_waiting_input` 沿路径找到叶子，校验输入后把状态恢复为可运行（kernel/workflow/input.py:67-104）。Map 条目不允许等待输入（workflow_host.py:579-583）。\n- **完成**：调度到计划末尾或结束动作。\n- **失败**：动作抛异常，宿主构造 `ActionFailed` 并立即保存。\n- **中断**：没有单独的持久化状态。进程被关闭时，宿主收到的是无标签取消，只 flush 未保存的状态，Run 保持 RUNNING（workflow_host.py:190-194）。投影层用 `status=running` 且 `active=false` 来表示“中断”（generic_binding.py:436-450）。代码中没有启动时自动续跑的逻辑，需要用户或主智能体调用 `resume_run`（application/main_run_tools.py）。\n- **用户取消**：见第 7 节。\n- **部分运行**：`stop_before` 让 Run 停在指定动作前，记为 FAILED，类别为 stopped；续跑时清除该设置并从这一步继续（workflow_host.py:255-256；generic_binding.py:258-261）。\n- **结束回调**：每次执行结束（无论完成、等待还是失败），`_settled` 都通知监听者，运行监督器据此决定是否自动续跑（generic_binding.py:562-566）。\n\n## 2. 内核的状态转移算法\n\n`transition`（transitions.py:106-168）：\n1. **StartWorkflow**：已完成则不动；否则置为 RUNNING，从 `next_action_index` 开始 `_schedule(reuse_completed=True)`。\n2. **CompleteNestedExecution**：并行分支走到 join 时，把分支状态置为 COMPLETED。\n3. **ActionFailed**：先 `apply_action_result` 合并失败时携带的子状态（保留已完成的子进度），再把动作和工作流都置为 FAILED，记录 error 和 failure。\n4. **ActionSucceeded**：合并结果补丁；若工作流变为 WAITING，则动作也为 WAITING；否则动作 COMPLETED，推进到下一位置（或结果指定的 `next_action_id`），继续 `_schedule(reuse_completed=False)`。\n\n`_schedule`（:170-227）：从起点开始扫描。在 reuse_completed 为真时跳过连续的 COMPLETED 动作；if、条件组、goto、for_each 在内核里直接求值并跳转，同时累计 `control_steps`，超过 `plan.max_iterations` 判失败；遇到需要外部执行的动作就返回 `ExecuteAction` 效果。由此可见，“已完成步骤不重做”这一续跑语义是内核本身的性质。\n\n## 3. 宿主的检查点机制\n\n- 每次转移后调用 `save(state, now=not transition.effects)`。`_ThrottledSave`（workflow_host.py:999-1044）的规则：默认每次都保存；只有在“重跑回放未变更步骤”阶段（`save_sparingly=lambda: memo.replaying`，见 generic_binding.py:544）才节流到最多每 2 秒一次；状态一旦不是 RUNNING 就立即保存。注释说明：保存间隙若进程退出，续跑时最多重复几个本该跳过的步骤。\n- 嵌套执行时，子流程的每次转移都通过 `_checkpoint_view` 生成“替换了某个嵌套条目的父状态视图”，再交给顶层保存。视图共享父状态的变量，不做深拷贝，以降低开销（:984-996）。\n- Map 条目：完成或失败的条目立即保存；运行中的条目最多每秒保存一次（MAP_CHECKPOINT_SECONDS=1.0，:49-50、:496-516）。注释说明这样做是为了避免大量条目同时启动时，频繁整份序列化把事件循环卡住数秒。Map 结束时取消残留的定时保存，防止晚到的保存覆盖已经完成的结果（:599-604）。\n- 写盘方式：先写 `.tmp` 再 `os.replace`，保证中途断电时保留旧的完整版本（state_store.py:397-403）。\n\n## 4. 并发编排\n\n### 4.1 并行分支（workflow_host.py:303-449）\n- 并发度 = 编译期的 `parallel_concurrency`。编译器检查分支内直接调用的所有工具，只要有一个不是“pure_read 且 parallel_safe”，就把并发度降为 1；分析不跨越子工作流（compiler.py:322-366）。测试 `test_runtime_host_serializes_direct_parallel_tools_not_declared_safe` 验证了最大同时活动数为 1。\n- 每个分支从父状态复制变量和会话，由 `_execute_nested` 推进到 join 前停止（stop_at=join）。\n- 所有分支用 `gather(return_exceptions=True)` 全部跑完，失败不会取消兄弟分支；失败时打包全部分支状态和已完成结果抛给父动作。\n- 续跑时：结果和状态都已存在的分支直接复用；否则从保存的分支状态继续。\n- 等待：取分支 id 排序后的第一个等待分支，向上传递等待路径。\n\n### 4.2 Map（数据并行，:451-645）\n- `map_items` 按 key_field 取键，按 where 过滤；信号量并发度为 `max_concurrency`，缺省为条目数。\n- 每个条目新建子状态时，带入父会话、指定的输入变量、条目值和键。\n- 先导条目（lead_seconds）：其余条目等待先导条目收到第一个响应，再加 3 秒（为让提供方写好前缀缓存）后启动，等待上限为 lead_seconds。这属于研究内容 2 的缓存复用，本章可只提一句。\n- 结果汇总：若声明了 `errors_variable`，部分失败也不阻断，失败写入错误表；否则以第一个失败条目报错，并把全部条目状态写回。成功后 `map_states` 被清空（`map_state_updates={id:{}}`）。\n- 续跑时，`pending` 只含非 COMPLETED 的条目；已完成条目直接返回保存的状态。\n\n### 4.3 子工作流\n保存的子状态未完成时继续执行；已完成或不存在时新建子状态。后者对应循环再次进入同一子流程的情况，见测试 `test_runtime_host_reexecutes_completed_subworkflow_on_loop_reentry`。\n\n### 4.4 两个需要如实说明的并发限制\n- 运行期间，所有程序工具步骤都经过 `RunStepMemo.invoke`，并在一个 `asyncio.Lock` 下执行（step_memo.py:499-523；模块说明 :22-23“Tool steps run one at a time”）。因此确定性工具步骤在整个 Run 内全局串行，真正并发的是模型回合。\n- 智能体循环内部，同一轮的工具调用只有在全部为“纯读且并行安全”、且不超过每轮上限（默认 4，config/schema.py:85）时才并发执行；超出上限的有副作用调用推迟到下一轮（agent_loop.py 约 :3337-3400）。\n\n## 5. 智能体调用与类型化回合\n\n### 5.1 会话管理\n- `AgentExecutionService`（agent_execution.py:202-577）按 `(workflow_id, conversation_key)` 缓存活动的 AgentLoop。`start_or_restore` 先恢复历史再启动；`dispatch_turn` 发布 UserMessage，并同时等待三类终止信号（类型化结果 / Error / 非流式自然语言回复），按 run、task、attempt、session 等标识精确关联；`close_workflow` 在每次执行结束时释放会话。\n- `DefinitionAgentInvoker._restore`（definition_agent.py:597-611）：优先恢复本会话的持久化历史；否则恢复分叉源的活动会话或其历史。\n- `ProviderAgentSessionFactory`（provider_agent_session.py）负责构造或重配 AgentLoop：复用会话时更换工具、提供方、系统提示等。\n\n### 5.2 一个回合的完整步骤（definition_agent.py:165-404）\n1. 用 `completed_for(会话, 任务键, 输入)` 查结果文件。若已有对同一输入的完成结果，就交给恢复策略的 completed_tool_result 规则，默认 reuse_result，直接返回，不调用模型。\n2. 构建工具表：结果提交工具，加上任务声明的领域工具。\n3. 上下文预算检查：超过任务预算时，若任务不需要历史，就改为空历史开新会话；仍然超出则照常发送并记录；只有超过模型窗口时才判失败。细节属于研究内容 2。\n4. 计算回合记忆键并尝试回放（仅限不带领域工具的任务）。\n5. 启动或恢复会话，固定“作答模型身份”。\n6. 派发首轮消息。若任务声明了恢复策略，进入 `execute_typed_recovery` 循环；否则直接映射终止信号。\n7. 成功时用 `_settle` 剔除被拒的尝试；`finally` 中保存会话历史；成功且不带工具的回合写入回合记忆；失败时从结果文件读取失败原因。\n8. `InvokeAgentExecutor` 对返回值再用输出契约校验一次，然后写入变量（kernel/executors/base.py:510-607）。状态非 ok 时抛出 `RuntimeExecutionError`，并携带 failure 结论。\n\n### 5.3 结构化提交与原会话纠偏\n见 mechanisms 中“原会话契约纠偏”一条。关键参数：同一错误重复 2 次即停止；`max_validation_failures=8`；修正支持增量合并（submit_result.py）。\n\n### 5.4 声明式恢复策略\n恢复事件共 8 种，恢复动作共 5 种。控制器只执行策略中声明过的规则，不提供隐式默认。默认策略文件 `definitions/standard/recovery/typed-turn-recovery.yaml`：自然语言未提交→纠正（最多 2 次）；结构化输出不合格→纠正；达到输出上限→续写；工具片段到边界→续写；无进展→停止；已有完成结果→复用。无进展判定方法：比较会话中“非内部提示消息的模型和工具事件摘要集合”是否新增（definition_agent.py 中的 `_ProgressObserver`）。上下文预算耗尽时直接停止（agent_execution.py:439-452）。工具片段边界：单个回合的工具迭代达到 `max_tool_iterations`（默认 200）时，发出续写信号（agent_loop.py 约 :3877-3891）。\n\n## 6. 请求级容错\n\n- 错误分类与延迟见 runtime_errors.py:71-146。认证、请求无效、冲突、校验和未知错误一律不自动重试。\n- 每个请求最多重试 2 次（agent_loop.py:91）。每次尝试都写用量记录，记录处置方式（retry_decision）。取消标志置位后不再重试。\n- 工具参数 JSON 的局部修复仅限 Anthropic 路径（tool_json_repair.py）。OpenAI 兼容路径在解析失败时置为空参数（openai_provider.py:513-520、:550-560），没有修复。\n- 运行时自己的结论（category、retryable）通过 `turn_failure` 记录在动作上，Run 层据此分类，不再从错误文本猜测（typed_agent_turn.py:177-191）。\n\n## 7. 取消\n\n- 发起：`DetachedRunTaskOwner.cancel` 调用 `task.cancel(\"run cancelled by user\")`，此后每秒重复一次，直到任务结束（run_lifecycle.py:123-144）；同时撤回已排程的自动续跑（run_supervisor.py:89-105；workflow_projection.py:344-351）。\n- 传播：取消沿 gather 传到所有分支和条目；智能体回合调用 `cancel_current()`，停止模型请求和正在执行的工具任务，最多等待 30 秒（agent_execution.py:70-89）；子进程按进程组先发 SIGTERM，0.5 秒后发 SIGKILL（subprocesses.py）。\n- 记录：顶层宿主用 `save.latest`（包含子步骤最新进度的父状态视图）构造 FAILED 状态，因此已完成的条目和分支保留下来，可以续跑（workflow_host.py:195-211）。\n- 区分：无标签的取消（进程关闭）只 flush 状态、保持 RUNNING；账户关闭时等待任务自然结束，不主动取消（run_lifecycle.py:157-165）。\n\n## 8. 失败判定与自动续跑\n\n- 最深失败定位与六类分类见 run_failure.py。\n- 运行监督器（run_supervisor.py:38-163）：temporary 和 model 类可重试，失败后最多连续自动续跑 2 次，每次间隔 5 秒；其他情况通知主智能体，由其向用户解释并商定处理。用户手动续跑或修订时，计数清零。注意：这个计数只存在内存中。\n- 续跑 `resume`（generic_binding.py:244-276）：定义或代码指纹变化时自动改为原位重跑，确保没有步骤保留当前代码不会给出的结果。\n\n## 9. 重复副作用的避免（汇总）\n1. 已完成动作不重执行（内核 reuse_completed）。\n2. 智能体结果按（会话、任务键、输入）三者完全一致才复用（agent_results.py:93-113）。\n3. 带领域工具的回合不进入回合记忆回放（definition_agent.py:452-455）。\n4. 工具层：声明 `reuse_result` 的工具按参数指纹复用已完成结果（tool_adapter.py:155-213；result_memory.py）。\n5. 原位重跑采用前缀回放，并按记录精确还原文件写入和删除（step_memo.py:419-462）。\n6. 工具副作用分级：并发只放开给纯读且并行安全的工具（compiler.py、agent_loop.py）。\n7. 取消后，子进程和工具任务被确定终止，不会在下一个任务运行时继续写文件（subprocesses.py 模块说明）。\n8. 工具片段续写的提示要求“不要重跑已完成的工具”（definition_agent.py 中的 `_recovery_prompt`）。这是提示层面的约束，没有程序保证。\n\n## 10. 模型切换\n见 mechanisms 中“模型切换后的继续与重算”一条。核心是普通续跑保留一切已有成果，重算模式只回放由当前模型身份产生的回合。\n\n## 11. 易误写之处（写作提示）\n- 检查点有两套：Run 状态检查点和交互会话的操作日志检查点（checkpoints.py，只用于 LoopManager 管理的交互主会话）。不要混为一谈。checkpoints.py 文档字符串里的“5 agents”“codex-style”是旧说法。\n- “中断”不是持久化状态。\n- 失败不会触发取消兄弟分支。\n- 步骤记忆只在原位重跑时启用，普通续跑不用它。\n- 自动续跑计数不落盘。\n- 语义轨迹（semantic_trace.py）目前只在测试中使用。\n"