# 内核与编译

## 概括
Manyselves 的工作流层是一条“文件定义 → 加载注册 → 编译 → 冻结执行计划 + 无状态内核 → 通用宿主执行”的链路。定义共 9 类（能力包入口、智能体、任务、工具、契约、恢复策略、工作流、交互、输出），都用 Pydantic 模型严格校验（extra=forbid），由 loader 从 YAML/JSON/Markdown 前置元数据读入，在注册表里按“类型 + ID”唯一登记，并做跨类型引用检查。工作流由 25 种业务无关的动作原语组成。编译器 WorkflowCompiler 做多项静态检查：动作类型与执行器、引用与作用域、契约可赋值、按声明顺序和按全部可达路径的变量定义检查、控制流目标与显式终止、回边须有迭代上限或自然循环出口、并行安全度。编译产出 ResolvedPlan：包含控制流后继表、子工作流计划，以及所依赖定义的 JSON 快照，并按运行编号持久化，续跑时复用。内核 StatelessWorkflowKernel.transition(plan, state, event) 不做任何 I/O，在深拷贝上返回新状态、至多一个“执行动作”效果和若干控制事件，就地求值的只有 if/condition_group/goto/for_each；parallel/join/map/subworkflow 和其余动作都交给运行时宿主或执行器去执行。

## 机制

### 声明式定义模型与类型化定义注册表
- 问题：把多智能体应用的组成要素（角色、任务、工具、数据契约、流程等）从 Python 代码里剥离成可审查、可校验的文件定义，并保证引用完整、ID 不冲突
- 机制：9 种定义类型（capability/agent/tool/contract/task/recovery/workflow/interaction/output）都继承 DefinitionBase(id, version, description)，extra=forbid。loader 按后缀解析 YAML/JSON/Markdown（Markdown 取 YAML 前置元数据，正文作为智能体的 instructions）。load_capability 读 capability.yaml，按目录批量加载各类定义，再并入 libraries 指定的共享定义库，注册时同一类型下的重复 ID 直接报错，最后 validate_references 检查跨类型引用（任务→智能体/契约/工具/恢复策略，工作流→任务/恢复策略/交互/输出/契约等）。CapabilityCatalog.discover 扫描多个能力包，要求能力包 ID 和工作流 ID 全局唯一
- 依据：manyselves/kernel/definitions/models.py:9-251; loader.py:66-155(load_definition, load_capability); registry.py:181-129行区段(register 34-40, validate_references 63-71, _references 78-129); catalog.py:31-78
- 建议位置：第2章 2.2 工作流的声明式表示

### 通用动作原语集（工作流中间表示）
- 问题：用有限、业务无关的原语表达顺序、分支、循环、并行汇合、子流程、批量映射、会话管理、记录表操作和人机交互，避免为某个领域新增专用动作
- 机制：ActionKind 共 25 种：变量类（set/append/merge_variable）、调用类（invoke_tool、invoke_agent、validate_contract）、会话类（create/resolve/reset/fork_conversation）、控制流（if、condition_group、goto、for_each、parallel、join、subworkflow、map）、记录表（upsert_records、select_records）、交互与输出（request_input、wait_input、publish_result）、终止（fail_workflow、end_workflow）。每种原语对应一个 Pydantic 模型，字段互斥规则由 model_validator 检查，例如 invoke_tool 的 input_variable 与 input_variables 只能二选一
- 依据：manyselves/kernel/workflow/models.py:10-35(ActionKind), 60-415(各动作模型与 ResolvedAction 联合类型)
- 建议位置：第2章 2.2/2.3 工作流形式化表示

### 工作流静态编译与校验
- 问题：在调用任何模型之前，把引用错误、契约不匹配、未定义变量、无出口循环、无终止分支等问题全部拦在编译期
- 机制：_compile 逐个动作依次做以下检查：动作类型合法，且非控制类动作必须已注册执行器；动作 ID 不重复；任务/交互/输出必须在工作流声明的作用域内；_resolve_action 按声明顺序检查读到的变量是否已定义、被引用的定义是否存在且类型正确，invoke_agent 还要求任务绑定的智能体一致、智能体 accepts/produces 覆盖任务的输入输出契约、任务工具属于智能体工具集且对模型可见、会话变量属于同一智能体；检查契约可赋值性。之后做整体检查：至少有一个 end_workflow，纯顺序流程则要求唯一的 end_workflow 位于末尾；_validate_control_flow 检查目标存在、join 与 parallel 分支一一对应、回边必须声明 max_iterations 或构成带显式出口的自然循环、每个可达的无后继动作必须是 end/fail；_validate_definite_assignment 做按路径的变量定义分析；_resolve_parallel_concurrency 推导并行度。子工作流（subworkflow/map 引用的）递归编译，并检测递归引用环
- 依据：manyselves/kernel/workflow/compiler.py:140-319(_compile), 367-390(_validate_action_scope), 458-867(_resolve_action), 632-756(invoke_agent 检查), 899-1004(_validate_control_flow)
- 建议位置：第2章 2.3 编译校验

### 变量确定赋值的数据流分析
- 问题：对含分支和循环的流程，保证每个读到的变量在所有可达路径上都已赋值，而不只是在声明顺序上排在前面
- 机制：先从入口算可达集，再求前驱集；所有可达动作定义过的变量并集作为初值（入口用初始变量）；按 IN(n)=∩_{p∈pred(n)}(IN(p) ∪ DEF(p,n)) 迭代到不动点，其中 for_each 只在走向 body 的边上定义 item_variable；最后检查每个可达动作的 USE(n)⊆IN(n)。join 读取的是分支隔离的结果表，不计入读集
- 依据：compiler.py:392-456(_validate_definite_assignment), 1035-1096(_read_variables), 1099-1135(_defined_variables)
- 建议位置：第2章 2.3 编译校验（可写成数据流方程）

### 基于支配关系的循环终止性检查
- 问题：允许流程里出现回边（返工、重试循环），同时防止写出没有出口的死循环
- 机制：把位置不前进的跳转（target 位置 ≤ owner 位置）视为回边。未声明 max_iterations 时，要求回边目标支配回边源（迭代求支配集），求出该回边的自然循环，并要求循环内至少有一个 if/condition_group/for_each 动作的显式目标落在循环之外；否则编译失败。声明了 max_iterations 时，运行期由内核在每步控制动作上累加 control_steps，超出上限就把工作流置为失败
- 依据：compiler.py:945-981, 1254-1279(_compute_dominators), 1282-1301(_natural_loop); transitions.py:192-207
- 建议位置：第2章 2.3 编译校验

### 契约可赋值性检查与编译内复用
- 问题：数据在步骤之间流动时，上游输出契约必须与下游输入契约相容；同一对契约反复比较，会生成大量重复 Schema
- 机制：编译器维护“变量→当前契约”映射，在工具输入、任务输入、输出发布、工作流最终输出处调用 _require_assignable。可赋值的判据是两份 JSON Schema 完全相等（PydanticContractAdapter/JsonSchemaContractAdapter.is_assignable_to），不是子类型关系。来源变量契约未知（例如经过 set_variable 或 map）时跳过检查。已经比较成功的（源, 目标）契约对记在本次 compile() 的局部集合 assignable_pairs 里，并传给子工作流复用；这个集合不跨编译保存
- 依据：compiler.py:869-897; contracts/adapters.py:93-94, 165-166; tests/kernel/workflow/test_sequential_runtime.py:test_compile_reuses_contract_comparisons_only_within_one_compilation
- 建议位置：第2章 2.3 编译校验 / 实验章编译开销

### 冻结执行计划与定义快照
- 问题：运行期间或续跑时，即使定义文件被修改，同一次运行仍按启动时的语义执行
- 机制：ResolvedPlan 包含已解析的动作列表、入口、各类依赖 ID、会话绑定、控制流后继表 control_flow_edges、并行度 parallel_concurrency、全部子工作流计划 subworkflow_plans，以及 definition_snapshots（从各计划出发，沿依赖闭包把每个定义 model_dump 成 JSON）。宿主首次执行时按运行编号保存计划，之后续跑先 load_plan 复用；restore_plan_definition_registry 从快照重建注册表和契约目录。注意：Pydantic 契约快照里只有模块引用字符串，冻结的是定义，不是 Python 实现代码
- 依据：workflow/models.py:418-444; compiler.py:111-138, 1138-1228; runtime/workflow_host.py:129-149
- 建议位置：第2章 2.3/2.4 编译产物与状态演进

### 无状态工作流内核（纯状态转换函数）
- 问题：把编排语义与持久化、模型调用、工具副作用隔开，使状态演进确定、可测试、可从任意持久化点续跑
- 机制：transition(plan,state,event) 先深拷贝状态，再按事件处理。StartWorkflow：若已完成则原样返回，否则置为 RUNNING，从 next_action_index 开始调度，并跳过已完成的动作（续跑语义）。ActionSucceeded：合并执行器返回的补丁（apply_action_result），把动作置为 COMPLETED；若执行器给出了 next_action_id，就跳转过去，否则取下一个动作；若工作流进入 WAITING 或 COMPLETED 则停止调度。ActionFailed：合并可选的部分结果，动作与工作流都置为 FAILED。CompleteNestedExecution：把并行分支在 join 处收束为完成。调度循环 _schedule 就地求值 if/condition_group/goto/for_each（for_each 在状态的 control_frames 里冻结列表和下标），遇到其他动作就返回唯一的 ExecuteAction 效果，同时输出 branch.selected 控制事件
- 依据：manyselves/kernel/workflow/transitions.py:22-76(事件/效果/转换类型), 79-100(apply_action_result), 103-227(StatelessWorkflowKernel), 230-267(_control_target)
- 建议位置：第2章 2.4 状态演进机制

### 效果执行宿主与嵌套执行（并行/子流程/映射）
- 问题：内核只给出“执行哪个动作”，需要有一层负责实际执行、并发调度、检查点保存和失败归并
- 机制：WorkflowRuntimeHost.execute 循环执行：kernel.transition → 保存状态 → 发事件 → 执行效果 → 把结果包成 ActionSucceeded 或 ActionFailed 再交给内核。普通动作交给 ExecutorRegistry 中对应的执行器；parallel/join/map/subworkflow 由宿主处理。parallel 为每个分支复制父状态，用信号量限制并发，分支跑到 join 前停止，保存各分支状态和结果；join 从 parallel_results 中取各分支声明的变量。subworkflow 为子计划新建状态并绑定输入，读取子流程的 child_output_name 输出。嵌套执行中的 WAITING 会把路径（parallel 分支或 subworkflow）前插到 waiting_input.path 中，便于恢复。用户取消时，已完成的子项保留在检查点里
- 依据：runtime/workflow_host.py:101-301, 303-449(_execute_parallel), 647-727(_execute_subworkflow), 729-821(_execute_nested)
- 建议位置：第2章 2.4/2.5 并发编排与异常恢复

### 带过滤谓词与首项先行调度的映射原语（map）
- 问题：对清单条目或记录表批量派生同构子任务，结果按键汇总，并让批内请求共享相同前缀，以便命中服务端前缀缓存
- 机制：map_items 把列表（按 key_field 取键，缺省用下标）或对象（用表键）转成有序的（键, 项）对，键重复报错，再按 where（ItemCondition 的合取，字段支持点号路径，缺失按 None 处理）过滤。每项新建子工作流状态，复制父会话表和 input_variables，注入 item/key 变量，受 max_concurrency 信号量限制。结果按键写入 output_variable；声明了 errors_variable 时，单项失败只记录、其余项继续，否则整体失败。子项不得等待人工输入，且必须产出 child_output_name。若设置 lead_seconds（0<x≤300）且待跑项多于 1：第一个待跑项单独先启动，其余项等它的模型首个响应到达（agent_loop 通过 ContextVar 回调通知），之后再等 LEAD_CACHE_SETTLE_SECONDS=3 秒；最多等 lead_seconds 秒。子项状态按键写入 map_states 检查点（运行中的项最多每秒保存一次，完成或失败的项立即保存），续跑时复用已完成的项，map 完成后清空 map_states
- 依据：workflow/models.py:294-319(MapAction); workflow/records.py:57-115; runtime/workflow_host.py:44-50, 451-645; runtime/prefix_lead.py; runtime/loops/agent_loop.py:2766,2849; tests/runtime/test_workflow_map_records.py:152-340
- 建议位置：第2章 2.2 原语；第3章前缀缓存复用（首项先行）

### 键控记录表原语（upsert_records / select_records）
- 问题：多轮核验—返修需要按条目维护“一条目一结论”的结构化中间表示，并能按条件筛出待处理条目
- 机制：记录表是以记录键为键的 JSON 对象。upsert：records 可以是列表（按 key_field 或下标取键）或对象；merge=replace 时整条替换，merge=update 且旧值为对象时做浅合并；可选 record_contract 先逐条校验；结果写回 output_variable，缺省写回 table_variable。select：按 where 合取过滤，输出 table（子表）、list（记录列表）或 keys（键列表）。全部是不改原值的纯函数（深拷贝）
- 依据：workflow/models.py:322-341; workflow/records.py:118-161; executors/base.py:451-507; tests/runtime/test_workflow_map_records.py:340-427
- 建议位置：第2章 2.2 原语；第4章结构化中间表示

### 会话身份管理与会话分叉
- 问题：多智能体协作时，要明确哪些调用共享同一段对话历史（同一角色多轮）、哪些需要隔离，并支持从一段公共前缀派生多个子会话
- 机制：会话键 = (agent_id, value, mode)，mode 有三种：ephemeral 每次新建，run 在同一运行内复用，persistent 跨运行复用并可持久化。存储键为“{mode}:{scope}:{agent}:{value}”。key_variable 把变量值拼成“conversation_key:值”，实现按条目区分会话。fork_conversation 以源会话的智能体新建会话，并记录 forked_from 谱系；同一键再次 fork 时返回已有会话。历史在运行时层复制：子会话没有自己的历史时，取源会话的完整历史作为开头。reset 生成带“:reset:n”后缀的新身份
- 依据：kernel/conversations/models.py; kernel/conversations/registry.py:252-392; executors/base.py:303-448, 756-773; runtime/definition_agent.py:597-611
- 建议位置：第2章 2.5 会话状态管理；第3章前缀复用

### 等待交互与嵌套恢复
- 问题：流程需要人工输入时能挂起并持久化，输入到达后从挂起点继续，而不重跑已完成的兄弟分支
- 机制：request_input/wait_input 执行时，若输出变量还不存在，就返回 waiting_input（含交互 ID、契约 ID 和 JSON Schema），并把工作流置为 WAITING。resume_waiting_input 用冻结计划中的契约校验输入，写入输出变量，把该动作重置为 PENDING；若 waiting_input.path 非空，就沿 subworkflow/parallel 路径逐层递归恢复子状态。retry_parallel_branches 只清除选中分支的结果，保留其他分支
- 依据：executors/base.py:610-663; workflow/input.py:24-226
- 建议位置：第2章 2.5 异常恢复与人机交互

### 声明式恢复策略解释器
- 问题：智能体单轮调用出现格式错误、截断、无进展等情况时，按能力包声明的规则处理，内核不内置任何默认行为
- 机制：RecoveryEventKind 共 8 种事件（无效结构化输出、只回文字未提交、输出达上限、工具切片边界、无进展、工具契约错误、已完成工具结果、服务端错误）；RecoveryActionKind 有 correct/continue/stop/reuse_result/fail。decide 查找策略中对应事件的规则，没有规则就报错，不提供隐式默认；同时累计尝试次数，超过 max_attempts 返回 stop。标准库 typed-turn-recovery 给出默认映射。该控制器由运行时 agent_recovery 调用，与工作流状态转换是两回事
- 依据：kernel/recovery/models.py; kernel/recovery/controller.py:145-196; definitions/standard/recovery/typed-turn-recovery.yaml; runtime/agent_recovery.py
- 建议位置：第2章 2.5 异常恢复（与第3章衔接）

### 并行安全度的编译期推导
- 问题：并行分支里如果有带副作用的工具，并发执行可能产生竞争
- 机制：沿后继表收集每个 parallel 的分支可达动作（到 join 为止，子工作流内部不展开），取其中直接调用的 invoke_tool；只有全部工具同时满足 parallel_safe=true 且 side_effect=pure_read 时，并行度才取 max_concurrency（缺省为分支数），否则降为 1（串行）。智能体调用不参与这项判定
- 依据：compiler.py:321-365; definitions/models.py:74-83; runtime/workflow_host.py:313-317
- 建议位置：第2章 2.4 并发编排

### 内核—业务解耦的端口与依赖边界
- 问题：让同一个内核、编译器和宿主支撑不同领域的能力包，领域概念不进入内核
- 机制：内核只通过端口协议与外界交互：AgentInvoker/RecoveryAwareAgentInvoker、ToolInvoker、WorkflowStateStore/ResolvedPlanStore、ConversationStore。执行器只依赖这些协议和 RuntimeContext。依赖方向为 kernel ← runtime ← 能力包运行时 ← application/webapi，并用 AST 扫描测试强制：内核不得导入 webapi/gui/capabilities/core.reporting；通用层不得包含报告角色 ID；旧的顺序/控制流执行器文件不得存在
- 依据：kernel/ports/*.py; executors/base.py:74-147; AGENTS.md:28-41; tests/kernel/test_import_boundary.py; tests/architecture/test_final_runtime_boundaries.py:229-280,400-440
- 建议位置：第2章 2.1 总体架构

## 可形式化
- 定义系统：D=⟨Cap, Ag, Tk, Tl, Ct, Wf, Rc, In, Out⟩，每类为 id→定义 的有限映射；引用关系 R⊆D×D 由 registry._references 给出，加载完成须满足“引用闭包完整”。依据 registry.py:78-129
- 工作流 W=(V0, x_in, A, scopes, maxIter)：V0 为 state 初始变量，A 为有序动作序列。编译后得到控制流图 G=(A, E, a0)，其中 E 由 _validate_control_flow 构造：控制动作的显式目标，加上非控制、非 end 动作的“落空”后继。依据 compiler.py:899-1004
- 确定赋值数据流方程：IN(a0)=V0∪{x_in}；IN(n)=⋂_{p∈pred(n)} (IN(p) ∪ DEF(p,n))，要求 ∀n 可达：USE(n)⊆IN(n)。DEF(for_each, body) 含 item_variable。依据 compiler.py:392-456, 1035-1135
- 循环合法性：对每条回边 (u→h)（pos(h)≤pos(u)），若 maxIter 未声明，须满足 h dom u，且自然循环 L(h,u) 中存在 if/condition_group/for_each 动作 c，其某个显式目标 ∉ L。可写成判定式并配支配集迭代算法伪代码。依据 compiler.py:945-981,1254-1301
- 并行度规则：conc(p)= max_concurrency(p) 或 |branches(p)|，前提是 ∀t∈Tools(branch*(p)): parallel_safe(t)∧side_effect(t)=pure_read；否则为 1。依据 compiler.py:321-365
- 契约可赋值：assignable(c1,c2) ⇔ Schema(c1)=Schema(c2)（结构相等），且在单次编译中按 (c1,c2) 记忆。依据 adapters.py:93-94,165-166; compiler.py:869-897
- 内核转换：δ(P,S,E)=(S', Σ, Γ)，E∈{Start, Succeeded(a,r), Failed(a,err,r?), CompleteNested}，Σ⊆{ExecuteAction(a)} 且 |Σ|≤1，Γ 为 branch.selected 控制事件序列。δ 不做 I/O，输入 S 不被修改（深拷贝）。依据 transitions.py:103-227
- 状态补丁合并：S' = S ⊕ r，⊕ 对 variables/outputs/conversations/parallel_*/subworkflow_states 做键级覆盖；map_states 为空时删除对应键；waiting_input 与 status 由补丁决定。依据 transitions.py:79-100
- 工作流状态机：PENDING→RUNNING（Start）；RUNNING→WAITING（交互动作返回 waiting）；WAITING→RUNNING（resume_waiting_input）；RUNNING→COMPLETED（end_workflow）；任意→FAILED（ActionFailed 或超 maxIter）。动作状态：PENDING→RUNNING→COMPLETED/WAITING/FAILED。依据 models.py:38-51, transitions.py, input.py
- 记录表代数：表 T: K→Rec。upsert(T,R)=T[k↦R_k]（replace）或 T[k↦T_k⊎R_k]（update）；select(T,φ)={k↦T_k | φ(T_k)}，φ 为 ItemCondition 合取；map(T 或列表,φ,W)=按键得到 {k↦out(W(item_k))}，以及错误表 {k↦err}。依据 records.py:57-161
- 会话标识函数：id(agent,value,mode,run)=“mode:scope:agent:value”，scope=run_id 或 persistent；ephemeral 追加序号；fork 记录 forked_from。依据 conversations/registry.py:252-392
- map 首项先行调度：设待跑键序列 k1..kn（n>1，lead_seconds=τ），k1 立即启动，ki(i>1) 的启动时刻 = min(t_first_response(k1)+3s, t0+τ)；k1 已结束时不再等 3 秒。依据 workflow_host.py:484-548
- 宿主主循环伪代码：loop{T=δ(P,S,E); save(S); if Σ=∅ return S; a=Σ[0]; try r=exec(a) ; E=Succeeded(a,r) except e: S=δ(P,S,Failed(a,e)).S; raise}。依据 workflow_host.py:150-243

## 建议图表
- 图2-1 系统分层架构图：文件定义（Markdown/YAML/JSON Schema/工具引用）→ 定义加载与注册 → 工作流编译器 → 冻结执行计划 + 无状态内核 → 效果执行宿主/动作执行器 → 端口（智能体、工具、交互、状态存储）→ 应用接口。依据 docs/PROJECT_POSITIONING.md:19-44, AGENTS.md:16-34
- 图2-2 定义类型及其引用关系图（ER 图）：能力包→工作流入口；工作流→任务/恢复/交互/输出/契约；任务→智能体/契约/工具/恢复；智能体→工具/契约；工具→契约；交互/输出→契约
- 表2-1 动作原语一览（25 种，按 变量/调用/会话/控制流/记录表/交互输出/终止 分组，列出关键字段与语义，并标明在内核就地求值、由宿主执行或由执行器执行）
- 表2-2 编译期静态校验项清单（检查项、触发条件、报错示例、代码位置），约 20 项
- 图2-3 内核与宿主的交互时序图：Start → ExecuteAction → 执行器 → ActionSucceeded → … → end_workflow；以及 ActionFailed 分支
- 图2-4 工作流状态机（WorkflowStatus 五个状态及迁移事件）和动作状态机
- 图2-5 回边合法性检查示意：支配树 + 自然循环 + 显式出口
- 图2-6 以清单审阅能力包为例的工作流结构图：load→读文件(create_conversation+invoke_agent)→map(check-item: fork_conversation+invoke_agent)→upsert→复核(fork)→upsert→map(where severity=blocking; rework-item: resolve_conversation)→upsert→select→汇总工具→发布
- 图2-7 map 首项先行调度时序图（首项请求、首个响应、3 秒缓冲、其余项并发启动、lead_seconds 上限）
- 表2-3 三个能力包的定义规模与原语使用频次（工作流/动作/智能体/任务/工具/契约数量，各原语出现次数）
- 表2-4 冻结执行计划（ResolvedPlan）字段说明，以及工作流状态（WorkflowState）字段说明

## 指标与数据
- [当前代码可直接计算或离线复现] 各能力包定义规模与原语使用频次：已在只读脚本中统计：清单审阅 3 个工作流/22 个动作/1 个智能体/4 个任务/3 个工具/10 个契约（另含共享库 3 个），用到 map 2、fork 2、upsert 3、select 1。配电报告 33 个工作流/412 个动作/3 个智能体/22 个任务/59 个工具/116 个契约/4 个入口，其中 set_variable 98、invoke_tool 85、invoke_agent 39、goto 37、if 23、subworkflow 18、map 14、for_each 9、parallel/join 各 6，未用 upsert/select/fork。参数调整 1 个工作流/7 个动作。merge_variable、wait_input 在三个能力包中都没有用到
- [当前代码可直接计算或离线复现] 当前代码下各入口工作流的编译耗时：本环境缺 loguru 等依赖，只测到：清单审阅入口加载 0.035 秒、编译 0.024 秒（16 个动作、2 个子计划、25 个定义快照）；参数调整编译 0.002 秒；报告的 extract-template-skills 0.004 秒、triage-writing-lessons 0.002 秒。full-report 与 render-existing 需要在 uv sync 后的完整环境里测
- [git 历史中可恢复] “编译时间约 80 秒降到 0.74 秒”：来源是提交 ffbdb29 的文档 docs/research/decisions/REPORTING_COST_QUALITY_ORCHESTRATION.md（之后已从 main 删除）：两组历史工作流各做 3 次交替配对测量，旧的按负责人分组复核工作流 80.026→0.744 秒（修改前范围 77.607–82.848），联合复核工作流 55.037→0.813 秒；六对冻结计划逐字段相同；只计 compile，不含导入和执行。原始数据与脚本 audit_manyselves/compile_pair_metrics.json、compile_benchmark.py 不在仓库里，被测工作流在当前代码中可能已不存在
- [git 历史中可恢复] 编译热点剖析数据（cProfile：_require_assignable 调用 428 次、比较 399 次、生成 Schema 798 次）：同样出自 ffbdb29 的文档。插桩秒数（451.665/452.955）只用于定位热点，不能当作实际耗时
- [需要新做实验或新开发] 编译期校验覆盖度（故障注入：故意写错引用、契约、变量、循环、终止，看能否被拦截）：已有单元测试覆盖各类拒绝场景（tests/kernel/workflow/test_plan_completeness.py、test_control_flow.py、test_sequential_runtime.py、tests/runtime/test_workflow_map_records.py:497-517），可整理成表；系统化的注入统计需要另写脚本
- [当前代码可直接计算或离线复现] 内核相关测试规模：tests/kernel 下约 69 个测试函数（workflow 35、definitions 15、contracts 6、recovery 6、conversations 7），另有 tests/runtime/test_workflow_map_records.py 16 个、架构边界测试 tests/architecture/test_final_runtime_boundaries.py。本次为遵守只读规则没有运行
- [当前代码可直接计算或离线复现] 内核代码规模：manyselves/kernel 下共约 5000 行 Python，其中 compiler.py 1301 行、executors/base.py 825 行、workflow/models.py 492 行、transitions.py 271 行
- [需要用户 Mac 上的运行数据] map 首项先行对缓存命中率与时延的影响：代码只实现了调度机制，命中率和费用要看真实运行的用量账本（UsageLedger）；配电报告的工作流里设置了 lead_seconds: 30（report-ledger.yaml 等 9 处）

## 对 Gemini 说法的核对
- ①“四层解耦架构 + 两条不变式（内核业务无关、没有影子 runner）”：部分成立。分层确有依据：AGENTS.md:28-34 给出 kernel ← runtime ← capability runtime ← application/webapi，PROJECT_POSITIONING.md:48-91 写的是“一个 Kernel、一个通用 Compiler/Runtime、多个 Capability”加应用层，概括成四层可以，但文档里没有“四层”这个说法。“内核业务无关”成立：PROJECT_POSITIONING.md:59、235 有原文，tests/kernel/test_import_boundary.py 和 test_final_runtime_boundaries.py 用 AST 测试强制。“没有影子 runner”在代码和文档里都找不到这个词，对应的实际约束是“不为每个能力包复制 Runner”“Python 工具不得隐藏整段流程”“删除旧的整流程 ReportWorkflowRunner”（PROJECT_POSITIONING.md:46,118,160-163; AGENTS.md:41），测试为 test_generic_host_is_the_only_packaged_workflow_executor、test_legacy_core_reporting_python_package_is_absent；当前 manyselves/ 下没有任何 *Runner 类。另需注意：kernel 包内的 definitions/loader.py 会读文件，contracts 会动态 import，所以“不碰文件系统”只对状态转换内核成立，对整个 kernel 包不成立
- ②map（含过滤谓词与首项先行）、fork_conversation、upsert_records、select_records：成立。MapAction 有 where: list[ItemCondition] 和 lead_seconds（models.py:294-319），执行在 runtime/workflow_host.py:451-645。“lead 预热”需要更正：没有单独的预热请求，第一个待跑项本身就是正式任务，其余项等它的首个模型响应再加 3 秒缓冲，最长等 lead_seconds 秒；只有待跑项多于 1 时才启用。fork 在内核里只记录谱系 forked_from（registry.py:323-347），历史复制在运行时 definition_agent._restore 中按需进行。upsert 支持 replace/update 和逐条契约校验，select 输出 table/list/keys（records.py:118-161）。还要说明：这四个原语在报告能力包中只用了 map，fork/upsert/select 只在清单审阅能力包中使用
- ③状态转换可写成纯函数 δ:(P,S,E)→(S',Σ*)：部分成立。StatelessWorkflowKernel.transition 不做 I/O，深拷贝输入，确定性地返回 WorkflowTransition(state, effects, events)（transitions.py:70-168）。更准确的写法是 δ:(P,S,E)→(S',Σ,Γ)：Σ 至多含一个 ExecuteAction（不是任意序列），另有控制事件 Γ。在内核里求值的只有 if/condition_group/goto/for_each；parallel/join/map/subworkflow 的语义在宿主中实现，宿主会递归调用内核。异常情况下 δ 会抛错（例如 for_each 的对象不是列表时抛 ValueError），不是全函数
- ④“编译缓存把校验从约 80 秒降到 0.74 秒”：部分成立，说法需要修正。代码中没有跨次的“编译缓存”，只有单次 compile() 内对“已判定可赋值的契约对”的记忆集合 assignable_pairs（compiler.py:869-897，注释明确写了不做跨编译缓存），对应测试 test_compile_reuses_contract_comparisons_only_within_one_compilation。数字可在 git 历史 ffbdb29 的决策文档中找到：旧的分组复核工作流 80.026→0.744 秒、联合复核工作流 55.037→0.813 秒（各 3 次配对）。被测工作流是历史版本，原始脚本在仓库外，当前代码无法直接复现这组数字；改进的根源是消除重复的 JSON Schema 生成与比较

## 论文中应避免的词
- S04/Q07/F01/20b/22c/23b/PR6/WP01/FA 等研发代号 → 不写
- 提交哈希 ffbdb29、a635c3c 等 → 写成“优化前/优化后的编译器版本”
- “影子 runner / Legacy ReportWorkflowRunner” → “将完整流程隐藏在单个过程式函数中的执行器”
- “Same-run 续跑” → “同一运行的断点续跑”
- “lead 预热 / lead item” → “首项先行调度”
- “joint Cross / owner cohort / Cross / Chief / Auditor / Editor” → “联合复核工作流 / 按负责人分组的复核工作流 / 交叉复核 / 主编审定”等中文描述
- “Kernel / Runtime Host / Capability” → “内核 / 运行时宿主 / 领域能力包（能力模块）”
- “ResolvedPlan” → “冻结执行计划（已解析计划）”
- “Contract” → “数据契约（JSON Schema/Pydantic 模式）”
- “Characterization 测试” → “行为固定测试”
- “Harness” → “测试脚手架”
- “checklist-review / distribution-reporting / parameter-adjustment” → “清单审阅能力包 / 配电安全评估报告能力包 / 参数调整能力包”
- “map_states / control_frames” 等字段名只在说明数据结构时出现，正文用“映射子项检查点 / 循环帧”

## 待问作者
- 论文里“四层架构”打算怎么划：定义层/编译层/内核层/运行时层，还是内核/通用运行时/能力包/应用接口？两种划法在代码里都有依据，需要作者定
- “80 秒→0.74 秒”这组数字要不要用？被测的是已删除的历史工作流，原始脚本 audit_manyselves/compile_benchmark.py 在仓库外（可能在作者 Mac 上）。如果要用，最好在当前代码上用 full-report 入口重测一次
- 契约可赋值性目前要求两份 Schema 完全相等，不是子类型兼容。这是有意的严格设计吗？论文要如实写成“结构相等判定”
- 工作流参数特化（specialize_workflow，按 {参数} 占位符替换）有测试，但生产代码没有调用，论文里要不要写
- merge_variable、wait_input 两个原语在三个能力包中都没有用到，原语表里要不要标成“预留”
- 并行安全度只看分支里直接调用的工具，不看智能体调用里的工具。这一点论文里要不要说明成设计取舍
- 分层的依赖规则由 AST 扫描测试强制，但 import 边界测试没有禁止 kernel 导入 runtime（实际上也没有导入）。论文表述为“通过自动化测试保证依赖方向”时，范围要说准

## 详细事实笔记
# 工作流的声明式定义、编译校验与无状态内核：代码事实笔记

（对应研究内容 1、论文第 2 章前半部分。以下“路径:行号”都基于 main 分支 2026-10-29 的代码。）

## 0. 总体链路与分层

系统的总体流程见 `AGENTS.md:16-21` 和 `docs/PROJECT_POSITIONING.md:19-44`：

文件定义（Markdown / YAML / JSON Schema / Python 工具引用）→ 定义加载与注册 → 工作流编译 → 冻结执行计划 + 无状态内核 → 通用执行运行时（智能体 / 工具 / 交互）→ 状态 / 恢复 / 事件 → 应用接口与能力包前端。

依赖方向是 `kernel ← runtime ← capability runtime ← application/webapi`（`AGENTS.md:28-34`），能力包的定义从侧面接入运行时。文档还给出三条硬约束（`AGENTS.md:36-41`）：
- 内核不导入运行时、能力包和 Web 框架；
- 运行时不认识任何能力包 ID 或业务字段；
- 内核动作只能是通用动作，流程顺序写在 `workflows/*.yaml` 里，一个 Python 工具只做一个确定性操作。

`PROJECT_POSITIONING.md:59` 明确写着：内核不认识模型服务方、文件路径、数据库、Web 框架，也不认识任何具体的领域字段。“无状态”的含义是内核本身不保存可变的业务状态，只做纯转换 `Plan + State + Event → New State + Effects`（同文件 61-65 行）。

这些约束由自动化测试强制：
- `tests/kernel/test_import_boundary.py` 用 AST 扫描 kernel 下的所有源文件，禁止导入 webapi、gui、capabilities、core.reporting；
- `tests/architecture/test_final_runtime_boundaries.py` 要求通用层不含报告角色 ID（261-282 行），旧的顺序/控制流执行器文件已删除（229-238 行），旧的报告包目录不存在（418-421 行），报告的全部公开操作都是文件声明的工作流入口（424-440 行）。

这里有一个表述上的边界要说准。“不碰文件系统”指的是状态转换内核 `StatelessWorkflowKernel`。kernel 包里的定义加载器 `definitions/loader.py` 会读文件（用了 pathlib/yaml/json），契约适配器会用 `importlib` 动态导入 Pydantic 模型。所以论文应写成“状态转换内核无 I/O”，而不是“kernel 包整体无 I/O”。

## 1. 声明式定义：9 类定义及其字段

所有定义都继承 `DefinitionBase(id, version, description)`，并设置 `extra="forbid"`，即出现未知字段就报错（`kernel/definitions/models.py:23-30`）。定义类型的枚举在 `DefinitionKind`（9-20 行）。

1. **能力包入口 CapabilityDefinition**（33-47 行）
   - agents/workflows/tasks/contracts/tools：各类定义所在目录；
   - recovery/interactions/outputs：可选目录；
   - libraries：共享定义库的相对路径；
   - entrypoints：对外可运行的工作流 ID；
   - runtime：能力包运行时绑定函数的引用（“模块:函数”）。

2. **智能体 AgentDefinition**（50-63 行）
   - instructions：系统提示。Markdown 文件的正文自动作为 instructions（`loader.py:86-87`）；
   - model：默认 inherit；
   - tools：智能体可见的工具；
   - accepts / produces：可接收与可产出的契约 ID；
   - 另有 skills、knowledge、conversation_mode、limits。

3. **工具 ToolDefinition**（66-85 行）
   - implementation：实现引用，例如 `capability:checklist-review:load-document`；
   - input_contract / output_contract / error_contract：输入、输出、错误契约；
   - side_effect：六选一，pure_read / run_local_write / shared_write / external_network / terminal / ordered_state，默认 ordered_state；
   - parallel_safe：能否并发；
   - reuse_result：同一运行内能否复用已有结果；
   - model_visible：是否作为模型可调用的工具暴露；
   - instructions：工具使用说明。

4. **数据契约 ContractDefinition**（88-102 行）
   - adapter 为 pydantic 时用 `model`（写成“模块:类”）；
   - adapter 为 json_schema 时用 `schema`。
   - 模型校验器保证两种写法互斥且必填。

5. **任务 TaskDefinition**（120-172 行）
   - 基本字段：agent、objective、input_contract、output_contract、constraints、tools、recovery、completion。
   - 与上下文组织有关的字段（属于第 3 章内容，这里只列出）：
     - context_fields：哪些输入字段作为纯文本块放在任务前面；
     - static_first 与 shared_fields：批量请求时先放公共部分、后放可变部分，以便复用前缀；
     - image：随任务发送的图片；
     - needs_history：本任务依赖会话历史；
     - attention_budget_tokens：单次请求的预算上限，超出时改用只含本轮输入的新请求，仍超出则整体发送并记录，不做截断。

6. **恢复策略 RecoveryPolicyDefinition**（175-189 行）：rules 是“事件名 → RecoveryRule(action, prompt, max_attempts)”的映射。

7. **交互 InteractionDefinition**（192-199 行）：interaction_type 取 form/decision/confirmation，另有 input_contract、title、submit_label。

8. **输出 OutputDefinition**（202-208 行）：output_type 取 value/artifact/json，另有 contract、label。

9. **工作流 WorkflowDefinition**（211-225 行）
   - 作用域声明：tasks、recovery、interactions、outputs，列出本工作流允许使用的任务、恢复策略、交互和输出；
   - input_variable / input_contract / output_contract：输入变量名及输入、输出契约；
   - parameters：模板参数；
   - max_iterations：控制步数上限；
   - state：初始变量；
   - actions：动作列表，此时还是未编译的字典，到编译阶段才校验。

**模板参数特化。** `specialization.py` 中的 `specialize_workflow` 支持把 `{参数}` 占位符替换成具体值，不修改原模板。它有单元测试，但生产代码中没有调用方。

## 2. 加载与注册

**单文件加载。** `load_definition`（`loader.py:66-92`）按后缀解析：.yaml/.yml、.json，或 .md（取 YAML 前置元数据）。若调用方给了期望类型，就自动补上 kind 字段；然后交给对应的 Pydantic 模型校验，失败时抛出带文件路径的 `DefinitionLoadError`。

**能力包加载。** `load_capability`（120-155 行）分三步：
1. 读取 capability.yaml，并作为第一条定义注册；
2. 按 `_CAPABILITY_LOCATIONS` 指定的 8 类目录，把每个目录下的文件按文件名排序后加载；
3. 遍历 libraries 中的共享库，每个库保留同样的分类子目录，库中定义视同能力包自有定义注册进来。

最后统一调用 `registry.validate_references()`。

**注册表。** `DefinitionRegistry`（`registry.py`）按“类型 → ID → 定义”两级存放：
- `register` 遇到同类型重复 ID 时抛 `DuplicateDefinitionError`（34-40 行）；
- `_references`（78-129 行）列出每类定义引用了哪些其他定义：能力包→入口工作流；智能体→工具、契约；工具→契约；任务→智能体、契约、工具、恢复策略；交互/输出→契约；工作流→任务、恢复策略、交互、输出、契约；
- 任何悬空引用都报 `DefinitionReferenceError`。

**多能力包目录。** `CapabilityCatalog.discover`（`catalog.py:31-49`）扫描若干根目录下的 `*/capability.yaml`。它要求能力包 ID 全局唯一，且工作流 ID 跨能力包也全局唯一（51-78 行），这样上层可以只凭工作流 ID 定位到所属能力包。

**共享定义库示例。** `manyselves/definitions/standard/` 只放业务中立、被两个以上能力包共用的定义（见同目录 README）：
- `review-finding`：对一条记录的一条复核意见，字段为 problem、severity（blocking/minor）、suggestion；
- `review-findings`：复核意见表，以记录键为键，保证一条记录最多一条意见；
- `typed-turn-recovery`：默认恢复策略，包括“只回文字未提交 → 纠正，最多 2 次”“结构化输出无效 → 纠正”“输出达到上限 / 工具切片边界 → 续写”“无进展 → 停止”“已完成工具结果 → 复用”。

## 3. 动作原语（工作流中间表示）

`ActionKind` 共 25 种（`workflow/models.py:10-35`），每种对应一个 Pydantic 模型（60-386 行），合起来是联合类型 `ResolvedAction`（389-415 行）。按功能分组如下。

- **变量类**
  - set_variable：取值方式三选一，分别是字面量 value、复制变量 value_variable（可用 field 取点号路径子字段）、由多个变量组装对象 value_variables；
  - append_variable：向列表追加；
  - merge_variable：对象浅合并。
- **调用类**
  - invoke_tool：输入用单变量 input_variable 或命名输入 input_variables，二者择一；
  - invoke_agent：指定 agent、task、conversation_variable、input_variable、output_variable；
  - validate_contract：用指定契约校验一个变量。
- **会话类**
  - create_conversation / resolve_conversation / reset_conversation：指定 agent、conversation_key、可选 key_variable，mode 取 ephemeral/run/persistent；
  - fork_conversation：指定 source_variable，其余同上。
- **控制流**
  - if：单个 VariableCondition，then/otherwise 两个目标；
  - condition_group：多个分支，取第一个满足的分支，否则走 default；
  - goto；
  - for_each：指定 items_variable、item_variable、body、after；
  - parallel：branches 是“分支名 → 起始动作”的映射，至少 2 个分支，另有 join 和 max_concurrency；
  - join：指定 parallel，inputs 是“分支名 → 该分支要取的变量”；
  - subworkflow：输入绑定二选一，另有 child_input_variable、child_output_name；
  - map：见 §6。
- **记录表类**：upsert_records、select_records，见 §6。
- **交互与输出**：request_input、wait_input（两者语义相同，只是写法不同），publish_result。
- **终止**：fail_workflow（message 与 error_variable 二选一）、end_workflow（指定 output_variable、output_name，以及由编译器写入的 output_contract）。

**条件表达式。** VariableCondition 和 ItemCondition 支持 10 种比较运算：eq/ne/lt/lte/gt/gte/truthy/falsy/in/not_in，由 `records.compare` 统一实现（`records.py:20-43`）。ItemCondition 的字段可以写成点号路径，字段不存在时按 None 处理（46-54 行）。

## 4. 编译器：静态校验项与产物

入口是 `WorkflowCompiler(executors).compile(workflow, registry)`（`compiler.py:111-138`）。构造编译器时传入执行器注册表，因此编译期就能确认运行时是否支持每一种动作。

### 4.1 逐动作检查（`_compile` 195-232 行，`_resolve_action` 458-867 行）

1. kind 必须属于 ActionKind；非控制类动作（不属于 `_CONTROL_ACTION_KINDS`，93-102 行）必须已注册执行器，否则报“unregistered action kind”。
2. 按对应模型校验字段；动作 ID 在本工作流内不得重复。
3. **作用域检查**（367-390 行）：invoke_agent 用到的任务、交互动作用到的交互、publish_result 用到的输出，都必须列在工作流自己的 tasks/interactions/outputs 中。工具没有这项作用域检查。
4. **按声明顺序的定义先于使用**：读到的每个变量，必须是工作流初始变量、输入变量，或排在它前面的动作已定义的变量（`_require_variable`，1020-1027 行）。
5. **引用解析**：被引用的定义必须存在，且类型正确。
6. **invoke_agent 的协同约束**（632-756 行）
   - 任务声明的 agent 必须等于动作中的 agent；
   - 智能体 accepts 必须包含任务输入契约，produces 必须包含任务输出契约；
   - 任务的工具必须属于智能体工具集，且 model_visible 为真；智能体其余工具也必须对模型可见；
   - 会话变量若已知属于某个智能体，必须与本动作的智能体一致；
   - 输入变量的契约必须可赋值给任务输入契约；
   - 任务引用的恢复策略也一并收集。
7. **契约追踪**：编译器维护“变量 → 契约”映射。invoke_tool、invoke_agent、validate_contract、交互动作、带输出契约的 subworkflow 会登记输出变量的契约；set/append/merge、会话动作、map、记录表等会清除登记。
8. **map 的特殊检查**（602-631 行）：input_variables 不得覆盖 item 变量或 key 变量；errors_variable 不得与 output_variable 同名；被映射的子工作流必须存在。

### 4.2 契约可赋值性（869-897 行）

只有当来源变量的契约已知时才检查。判据是 `build_contract_adapter(source).is_assignable_to(target)`，实现上就是比较两份 JSON Schema 是否完全相等（`contracts/adapters.py:93-94, 165-166`），不是子类型关系。

**单次编译内的复用。** 已通过的（源, 目标）契约对记入本次 `compile()` 的局部集合 `assignable_pairs`，并传给子工作流的编译。注释明确说明不做跨编译缓存：调用方可能用同一个编译器去编译新的定义（895-897 行）。测试 `test_compile_reuses_contract_comparisons_only_within_one_compilation` 验证了三点：同一次编译中重复的契约对只构建一次适配器；第二次编译重新构建；契约被改成非法 Schema 后仍会报错。

### 4.3 整体检查

- **终止要求**（234-242 行）：至少有一个 end_workflow。若流程里没有任何控制类动作，则必须恰好一个 end_workflow，且位于最后。
- **控制流检查** `_validate_control_flow`（899-1004 行）
  - 对每个控制动作收集显式目标；非控制、非 end 动作隐含“落空”到下一个动作；
  - join 引用的 parallel 必须存在，且 inputs 的键集合必须等于该 parallel 的分支名集合；
  - 所有目标必须存在；
  - 回边（目标位置 ≤ 源位置）的处理：未声明 max_iterations 时，回边目标必须支配回边源（迭代求支配集，`_compute_dominators`，1254-1279 行），也就是构成自然循环（`_natural_loop`，1282-1301 行）；并且循环内必须至少有一个 if/condition_group/for_each 动作，它有一个显式目标落在循环之外。注释说明 for_each 迭代的是启动时冻结的列表，所以一定会经 after 出口退出。
  - 从入口可达、但没有任何后继的动作，必须是 end_workflow 或 fail_workflow，即“显式终止”。
  - 产出 `control_flow_edges`：每个动作的后继按声明位置排序。
- **并行度推导** `_resolve_parallel_concurrency`（321-365 行）：从各分支入口沿后继走到 join（进入子工作流的边不展开），收集其中直接调用的工具。只有全部工具 `parallel_safe` 且 `side_effect == pure_read` 时，并行度才是 max_concurrency（缺省为分支数），否则为 1。
- **确定赋值分析** `_validate_definite_assignment`（392-456 行）：标准的“必定定义”前向数据流分析，在汇合点取交集（公式见 formalizable）。与第 4 步的按声明顺序检查相比，它还能发现“某个分支没有给变量赋值，汇合后却读取”这类错误。
- **最终输出契约**（261-277 行）：若工作流声明了 output_contract，每个 end_workflow 的输出变量都必须可赋值给它，编译器把该契约写入 end 动作，运行时会再校验一次（`EndWorkflowExecutor`，`executors/base.py:718-744`）。
- **子工作流递归编译**（303-318 行）：subworkflow 和 map 引用的工作流逐个编译，用 workflow_stack 检测递归引用（149-151 行），已编译的工作流在本次编译中直接复用。

### 4.4 产物：冻结执行计划 ResolvedPlan（`models.py:418-444`）

字段包括：
- workflow_id/version、actions、initial_state、input_variable/contract、entry_action_id、max_iterations；
- 各类依赖 ID 列表：tool_ids、agent_tool_ids、agent_ids、task_ids、workflow_ids、contract_ids、interaction_ids、output_ids、recovery_ids，以及 tool_implementations；
- conversation_bindings（每个会话动作的智能体、键、模式；fork 记录来源变量）；
- control_flow_edges、parallel_concurrency、final_output_contract；
- subworkflow_plans：所有子计划，扁平存放；
- definition_snapshots：`_snapshot_plan_definitions`（1147-1181 行）从所有计划出发，沿 `_definition_dependencies` 求依赖闭包，把每个定义序列化成 JSON，键为“类型:ID”。

运行时宿主首次执行时调用 `save_plan(run_id, plan)`，之后续跑先尝试 `load_plan`（`runtime/workflow_host.py:129-132`）。只要计划带有快照，宿主就用 `restore_plan_definition_registry` 重建注册表和契约目录，再据此构造工具（133-149 行）。因此同一运行内，定义文件被修改不会影响正在执行或续跑的语义。局限是：Pydantic 契约的快照里只有“模块:类”引用，冻结的是定义，不是 Python 实现代码。

生产入口 `runtime/generic_binding.py:487-494` 在每次启动新运行时重新调用 `load_capability` 并编译。

## 5. 无状态内核：状态、事件、效果与转换

### 5.1 状态 WorkflowState（`models.py:455-492`）

- 运行信息：run_id、workflow_id、status（PENDING/RUNNING/WAITING/COMPLETED/FAILED）；
- 数据：variables、conversations、outputs；
- 每个动作的执行状态 actions：ActionExecutionState 包含 status、output、error，以及失败归类 failure（{category, retryable}）；
- 调度位置：waiting_input、next_action_index/next_action_id；
- 循环相关：control_steps（控制步计数）、control_frames（for_each 的冻结列表与下标）；
- 嵌套执行检查点：parallel_results/parallel_states（并行分支的结果与状态）、subworkflow_states、map_states。

`for_plan` 用计划的初始变量加上调用方注入的变量来初始化，所有动作置为 PENDING（475-492 行）。

### 5.2 事件、效果与转换结果（`transitions.py:22-76`）

- 输入事件 WorkflowEvent 有四种：
  - StartWorkflow：开始或续跑；
  - ActionSucceeded(action_id, result)：result 是执行器返回的 ActionResult 补丁；
  - ActionFailed(action_id, error, result?, failure?)；
  - CompleteNestedExecution：把并行分支在 join 前收束。
- 效果只有一种：ExecuteAction(action_id)。
- 内核还会产出控制事件 WorkflowControlEvent(kind, action_id, data)，目前只有 `branch.selected`。
- 转换结果为 WorkflowTransition(state, effects, events)。

### 5.3 转换步骤（103-168 行）

转换开始时先深拷贝状态，调用方传入的状态不会被修改；测试 `test_apply_action_result_returns_updated_copy_without_mutating_source` 验证了这一点。

- **StartWorkflow**：已完成则原样返回；否则置为 RUNNING，从 next_action_index 开始调度，并跳过已完成的动作。这正是断点续跑的语义。
- **ActionFailed**：先合并部分结果补丁（例如并行或映射中已完成的子项状态），再把该动作和工作流都置为 FAILED。
- **ActionSucceeded**：先用 `apply_action_result`（79-100 行）把补丁的各字段按键覆盖合并到状态中；map_states 为空表示删除该键；补丁也可以设置 waiting_input 或 status。之后：
  - 若工作流进入 WAITING，就把动作也置为 WAITING 并停止；
  - 否则动作置为 COMPLETED，取补丁给出的 next_action_id（并行动作用它跳到 join），没有就取下一个动作；
  - 若工作流已 COMPLETED 就停止，否则继续调度。
- **调度循环 `_schedule`**（170-227 行）：对 if/condition_group/goto/for_each，在内核内就地求值。每求值一次 control_steps 加 1，超过 max_iterations 就失败；记录所选目标，追加 `branch.selected` 事件，然后跳转。for_each 第一次进入时冻结列表，以后每次下标加 1，取完就清除循环帧并走 after（`_control_target`，230-267 行）。遇到其他动作时，置为 RUNNING，返回唯一的 ExecuteAction。
- **边界情况**：for_each 的对象不是列表时抛 ValueError；条件变量缺失时抛 KeyError，正常情况下已被编译期的确定赋值分析排除。

### 5.4 宿主循环（`runtime/workflow_host.py:150-243`）

每轮先调用 transition，再保存状态（有效果时节流保存，没有效果时立即保存），然后发出事件。没有效果就结束；否则执行这一个效果，把结果包装成 ActionSucceeded，失败时由内核归约成 FAILED 并保存。只有用户取消才写成失败；进程被关停时状态保留为 RUNNING，留待下次续跑。

动作执行有两条路径：
- parallel、join、map、subworkflow 由宿主自己处理（245-301 行），嵌套执行时递归调用 `_execute_nested`，其中仍用同一个内核做状态转换；
- 其余动作交给 `ExecutorRegistry`（`executors/base.py:806-825` 注册了 17 个内置执行器）。

执行器一律返回 ActionResult 补丁（96-116 行），不直接修改状态。

## 6. map、记录表与会话原语的语义

### 6.1 map（`models.py:294-319`；执行见 `workflow_host.py:451-645`）

1. **确定待处理项**：`map_items` 把列表（按 key_field 取键，否则用下标）或对象（用表键）转成有序的（键, 项）对；键为空或重复都报错（`records.py:64-115`）。然后用 where 中所有条件的合取过滤。
2. **派生子工作流**：每项新建子工作流状态，复制父会话表和 input_variables 指定的变量，把项写入 item_input_variable（默认 `item`），把键写入 key_input_variable。
3. **并发控制**：用信号量限制，上限为 max_concurrency，缺省为项数。
4. **首项先行**：设置了 lead_seconds 且待跑项多于 1 个时，第一个待跑项先单独启动。智能体循环在收到首个模型响应时调用 `notify_first_response`（`agent_loop.py:2766, 2849`），通过 ContextVar 回调（`prefix_lead.py`）通知宿主；其余项再等 `LEAD_CACHE_SETTLE_SECONDS=3.0` 秒后启动，最长等待 lead_seconds 秒。设计动机见 prefix_lead.py 的说明：服务端只能复用它已经读过的前缀，首个 token 返回是“前缀已被读取”的最早可观测信号。
5. **结果与错误**：结果以键为键写入 output_variable。声明了 errors_variable 时，失败项只记入错误表，其余项照常完成；否则任何一项失败都使 map 失败，已完成项的状态保留。子项若进入等待输入，或没有产出 child_output_name，都视为错误。
6. **检查点与续跑**：子项状态写入 map_states，运行中的项最多每秒保存一次（`MAP_CHECKPOINT_SECONDS`），完成或失败的项立即保存。同一运行续跑时，已完成的项直接复用；map 完成后清空 map_states。
7. **会话合并**：子项中新建的会话合并回父状态，后续的 map 可以用 resolve_conversation 找回这些会话。对应测试为 `test_map_keeps_child_conversations_so_a_later_map_resolves_them`。

### 6.2 upsert_records / select_records（`records.py:118-161`；`executors/base.py:451-507`）

- 记录表是“记录键 → 记录”的 JSON 对象。
- upsert：可先用 record_contract 逐条校验；merge=replace 时整条替换，merge=update 且旧值为对象时做浅合并；结果写回 output_variable，缺省写回原表变量。
- select：按条件合取过滤，输出子表（table）、记录列表（list）或键列表（keys）。
- 另有 `gather_by_key`（164-179 行），把多个同键表按键汇集，供能力包内部使用，不是动作原语。

### 6.3 会话（`conversations/registry.py`）

- 存储键为 `mode:scope:agent:value`，scope 取 run_id，持久模式取字面量 persistent（389-392 行）。
- create 时：ephemeral 每次加序号新建；run/persistent 先查找已有会话。
- fork（323-347 行）：先查同一键的已有会话，有就直接返回；否则新建并记录 forked_from。智能体取源会话的智能体（`executors/base.py:413-448`）。
- 历史复制在运行时的 `definition_agent._restore` 中进行（597-611 行）：子会话自己没有历史时，读源会话的完整历史作为开头。
- key_variable 把变量值拼成 `key:值`（`executors/base.py:756-773`），实现“每个条目一个会话”。

### 6.4 交互等待与恢复（`workflow/input.py`）

- request_input 执行时若输出变量不存在，就返回 waiting_input（含 JSON Schema），并把工作流置为 WAITING。
- `resume_waiting_input` 用冻结计划中的契约校验输入，写入输出变量，把该动作重置为 PENDING，再由宿主执行 StartWorkflow 继续。
- 若等待发生在子工作流或并行分支中，按 waiting_input.path 逐层递归恢复。
- `retry_parallel_branches` 只重跑选中的分支，其余分支的结果保留。

## 7. 示例能力包：清单审阅

这是一个业务中立的示例能力包，用一个文件对照一份清单逐条审阅。

**能力包入口。** capability.yaml 声明了 6 类目录、共享库 `../../definitions/standard`、入口 `checklist-review` 和运行时绑定函数。

**定义。**
- 1 个智能体 document-reviewer：Markdown 文件，前置元数据声明工具 search-document、可接收 4 种契约、可产出 3 种契约，正文是中文角色说明；
- 4 个任务：read-document、check-item、review-findings、revise-finding，各有 objective、constraints、输入输出契约、工具和恢复策略；
- 3 个工具：load-document（对模型不可见，只供流程调用）、search-document（对模型可见，可复用结果）、summarize-findings（确定性汇总），side_effect 都是 pure_read；
- 10 个 JSON Schema 契约，例如 finding 要求 verdict ∈ {met, not_met, insufficient}。

**主工作流 checklist-review 的步骤：**
1. invoke_tool 加载文档；
2. set_variable 取出清单；
3. create_conversation 新建“阅读会话”，invoke_agent 通读全文；
4. map 对清单按 id 逐条派生 check-item 子流程，最多 5 个并发：子流程先 fork 阅读会话（键为 `check:<条目ID>`），再判定该条目；
5. upsert_records 把结论写入结论表，逐条做契约校验；
6. 再 fork 一个复核会话，复核全部结论，得到意见表并 upsert；
7. map 加 where 条件（severity = blocking），对必须返修的条目派生 rework-item 子流程，子流程用 resolve_conversation 回到当初判定该条目的会话中修订；
8. upsert 修订结果；
9. select_records 选出 verdict 为 not_met 或 insufficient 的条目键；
10. 汇总工具生成报告，publish_result 发布，end_workflow 结束。

这一个例子覆盖了会话分叉、带条件的映射、记录表增改查，以及“结构归程序、判断归模型”的分工。

## 8. 恢复策略解释器（`kernel/recovery/`）

- 事件 8 种：invalid_structured_output、natural_language_without_submission、max_tokens、tool_slice_boundary、no_progress、tool_contract_error、completed_tool_result、provider_error。
- 动作 5 种：correct、continue、stop、reuse_result、fail。
- `RecoveryController.decide`（`controller.py:148-179`）的规则：
  - 策略里没有该事件的规则时直接报错，不提供隐式默认；
  - 每类事件单独累计尝试次数，超过 max_attempts 时返回 stop；
  - 纠正用的提示词由能力包提供。
- 该控制器作用在智能体单轮调用的层面，由 `runtime/agent_recovery.py` 调用，与工作流的状态转换相互独立。

## 9. 规模与覆盖（用于写实验或附录）

- kernel 约 5000 行；tests/kernel 约 69 个测试；map 与记录表另有 16 个测试。
- 三个能力包的定义规模和原语频次见 metrics。配电报告能力包大量使用 goto/if（循环与返修）、subworkflow、map（14 处，其中 9 处设置了 lead_seconds: 30），但没有用到记录表原语和 fork。

## 10. 关于编译开销数字的说明

这组数字出自提交历史中的决策文档（已从 main 删除）。用 cProfile 剖析发现，热点在契约可赋值检查中重复生成 JSON Schema：两份历史工作流共调用该检查 428 次、实际比较 399 次、生成完整 Schema 798 次。

改为单次编译内复用后，做了未插桩的同进程配对测量（3 次重复，交替先后顺序，只计 compile）：
- 按负责人分组的复核工作流：80.026 秒 → 0.744 秒；
- 联合复核工作流：55.037 秒 → 0.813 秒；
- 六对冻结计划完全相同。

写论文时应注意：这是“消除重复 Schema 比较”带来的编译期收益，不是一个跨运行的编译缓存，也不代表模型调用变快或 token 减少；被测工作流是历史版本。建议在当前代码上用完整环境对 full-report 入口重测一次。