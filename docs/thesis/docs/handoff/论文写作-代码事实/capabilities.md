# 能力接入与评测设施

## 概括
能力包是一个目录：一份 capability.yaml 入口文件，加上按类别存放的智能体、工作流、任务、契约、工具、恢复策略、交互、产出等声明文件，以及一个 Python 适配模块。适配模块提供确定性工具的实现，并通过 runtime 字段登记一个“运行绑定”工厂函数。通用层的 CapabilityCatalog 扫描并加载各能力包，校验引用闭包；load_runtime_bindings 按“模块:函数”字符串导入工厂；GenericCapabilityRuntimeBinding 统一负责编译、执行、续跑、原位重跑、状态投影和成本投影；对外的 HTTP 接口（/api/v1/capabilities、/workflows、/runs/...）也与具体业务无关。仓库里有三个能力包。parameter_adjustment 是最小示例（约 100 行 YAML、68 行 Python）。checklist_review 是一个中性的通用审阅能力（22 个 YAML 共 468 行、151 行 Python）。distribution_reporting 是真正的工程应用，即配电安全评估报告（241 个 YAML 共 5423 行、约 3.7 万行 Python），规模相差两个数量级。仓库有基于 AST 的架构边界测试和中性化测试，但它们约束的是导入关系和特定字符串，并不能从语义上证明“内核不认识业务字段”。评测设施方面：run_metrics.py 从用量账本离线算出分阶段的请求数、token、缓存占比、并行活跃时间和关键链；fixed_structure_variants.py 对输入表格做预先声明的扰动，检验鲁棒性；还有篇幅对比、离线重放等维护脚本。仓库里没有能效管理或优化调度能力包，也没有与 AutoGen、LangGraph 或单智能体基线对比的现成设施。

## 机制

### 声明式能力包（领域能力模块）
- 问题：新增一个业务领域时不改动执行内核：领域知识、角色、流程和工具都以文件形式自包含，可以插拔
- 机制：能力包目录里有一份 capability.yaml，必填 id、version、description、agents、workflows、tasks、contracts、tools 共 8 项；recovery、interactions、outputs、libraries、entrypoints、runtime 可选。加载器按约定的 8 类子目录读取 .yaml、.yml、.json、.md 文件；其中智能体用 Markdown 写，前置元数据加正文，正文就是该角色的指令。libraries 引入共享定义库，所有定义合并进同一个注册表后，统一做一次引用完整性校验。entrypoints 声明哪些工作流可以对外启动，runtime 写成“模块:函数”形式的绑定工厂
- 依据：manyselves/kernel/definitions/models.py:33 CapabilityDefinition；loader.py:95-154 _CAPABILITY_LOCATIONS 与 load_capability，其中 libraries 在 142 行起合并，154 行 validate_references；registry.py:63-103 引用关系（智能体→工具/契约，工具→契约，能力包→入口工作流）；manyselves/definitions/README.md（共享库不得出现领域字段）
- 建议位置：第5章 5.1 能力包结构与接入机制

### 能力目录自动发现与唯一性约束
- 问题：多个能力包共存时，要能统一发现它们，并避免标识冲突
- 机制：CapabilityCatalog.discover 扫描根目录下所有 */capability.yaml，逐个加载。能力包 id 重复，或任意两个能力包中出现同名工作流 id，都会抛出 CapabilityCatalogError。所以工作流 id 在全系统范围内唯一，可以单独凭工作流 id 反查它属于哪个能力包（require_workflow）
- 依据：manyselves/capabilities/__init__.py:10-13 load_builtin_capability_catalog；manyselves/kernel/definitions/catalog.py:32-79 discover/load，95-104 require_workflow
- 建议位置：第5章 5.1

### 能力运行绑定端口（运行时适配器协议）
- 问题：把应用层/接口层与各能力包具体的执行方式隔开，同时允许复杂能力包自定义输入投影、版本修订等行为
- 机制：CapabilityRuntimeBinding 协议规定了以下操作：capability_id、active、start、start_detached、resume、provide_input、cancel、get_run、get_outputs、get_cost（可选 rerun、versions、add_settled_listener、close）。load_runtime_bindings 遍历目录中每个能力包，按 runtime 字符串 importlib 出工厂函数，传入 workspace 与 services 构造绑定，并核对绑定的 capability_id 与能力包 id 一致。RuntimeBindingCatalog.locate_run 依次询问各绑定，凭运行编号找到所属的能力包
- 依据：manyselves/runtime/capability_binding.py:29-72 协议，75-132 RuntimeBindingCatalog（locate_run 111-121），135-156 load_runtime_bindings，159-172 _resolve_factory
- 建议位置：第5章 5.1；第3章 架构分层

### 通用能力运行宿主（统一运行生命周期）
- 问题：每个能力包都需要编译、执行、持久化、续跑、原位重跑和成本统计，这些逻辑应当只写一次
- 机制：GenericCapabilityRuntimeBinding 的输入是能力包文件和工具实现映射（字典：工具 id → 可调用对象），另可选 start_input（公开输入→初始变量的投影）、rerun_input（修订输入）、frozen_inputs（冻结输入）、run_context 和 loop_builder（可注入脚本化模型）。start 的流程：编译入口工作流 → 预先解析计划会用到的全部工具，缺实现则在写任何状态之前就失败 → 按输入契约校验，或调用 start_input → 写入 start-input.json 和计划文件 → 执行。resume 比较当前编译出的计划、工具代码摘要与运行当时保存的版本，二者有变化就自动改为原位重跑。rerun 把旧文件归档到 versions/v<n>，从头执行，但借助步骤备忘与模型轮次备忘跳过未变化的步骤。运行编号为 <workflow_id>-<command_id.hex>
- 依据：manyselves/runtime/generic_binding.py:88-132 构造，163-201 start，244-276 resume，278-325 rerun，390-416 _archive_version，487-494 _compile，496-566 _execute，585-600 _tools，624-632 _code_changed
- 建议位置：第5章 5.1；也可在第3章（状态演进与异常恢复）引用

### 工具实现的命名空间绑定
- 问题：声明文件中的工具要映射到能力包自己的 Python 实现，而且不能借用其他能力包的实现
- 机制：工具声明写 implementation: capability:<能力包id>:<实现名>。CapabilityToolAdapterFactory 先解析出实现名，核对它的 owner 是当前能力包，再从 tool_implementations 映射中取出可调用对象；找不到就报错“capability Tool implementation is not registered”。工具声明还要写 side_effect（pure_read、run_local_write、shared_write、external_network、terminal、ordered_state 六类之一）、parallel_safe、reuse_result、model_visible（这个工具是否给模型调用；为 false 时只由工作流调用）
- 依据：manyselves/runtime/tool_adapter.py:126-196；manyselves/kernel/definitions/models.py:66-86 ToolDefinition；checklist_review/tools/*.yaml
- 建议位置：第5章 5.1；第4章 确定性工具与智能体协同

### 通用运行投影与对外接口
- 问题：前端和主控智能体要用统一方式列出能力、查看输入模式、启动、续跑运行实例，以及查看产出、成本和进度
- 机制：WorkflowProjectionFacade 提供 list_capabilities、list_workflows（runnable = 是入口工作流且已注册绑定）、input_schema（由输入契约生成 JSON Schema）、start、provide_input、resume（可带 recompute）、rerun、versions、describe_failure、get_run（只投影少量状态字段，防止前端加载过大）、get_outputs、get_cost（叠加按模型计价表估算的费用，不代表实际账单）、get_events（workflow-events.jsonl）和 get_progress。HTTP 层统一挂在 /api/v1 下：GET /capabilities、GET /workflows、GET /workflows/{id}/input-schema、POST /runs（必须带 Idempotency-Key 和控制租约）、GET /runs、GET /runs/{id}，POST /runs/{id}/input、/resume、/cancel，GET /runs/{id}/outputs、/cost、/events、/progress。主控智能体通过 get_run_status 和 resume_run 两个通用工具操作任意能力包的运行实例
- 依据：manyselves/application/workflow_projection.py:127-460；manyselves/webapi/routes/workflows.py:120-329；manyselves/webapi/main.py:45 API_PREFIX；manyselves/application/main_run_tools.py:17-95
- 建议位置：第5章 5.1/5.4 系统实现

### 主控智能体的能力入口扩展（提示词片段与专用命令工具）
- 问题：让对话式主控智能体能用自然语言触发某个领域的流程，同时不改动通用提示词
- 机制：提示词加载器会把各能力包目录下与主控智能体提示词同名的 main_agent.md 片段拼接到通用提示词后面。配电报告能力包另外提供 run_reporting_workflow 工具，支持 full_report、revise_report、extract_skills、publish_skills、render_existing 五种操作，并在 web 组合根（lifespan、tenant_runtime）中挂到主控智能体上。注意：这个挂接是组合根直接 import 配电能力包实现的，不是通用的自动发现机制；其余两个能力包没有这类命令工具，只能通过通用 HTTP 运行接口启动
- 依据：manyselves/runtime/prompts/loader.py:54,78-81；manyselves/capabilities/distribution_reporting/main_agent.md；adapters/main_tool.py（RunReportingWorkflowTool, attach_main_reporting_tool）；manyselves/webapi/lifespan.py:24-25,292,313；tenant_runtime.py:24,85,234
- 建议位置：第5章 5.1（接入方式），或作为局限写入第7章

### 基于共享阅读会话分叉的逐项核查与定向返工（清单审阅流程）
- 问题：用同一份文档回答多条清单问题时，避免每一条都重新读全文；复核发现阻塞问题时，只返工出问题的条目
- 机制：1) invoke_tool load-document 读入工作区文本，限 20 万字符并做路径越界检查；2) create_conversation 建立阅读会话，invoke_agent 通读文档；3) map 按清单项 id 并发（max_concurrency=5）调用子工作流 check-item，子工作流对每一项先 fork_conversation，从阅读会话分叉出一个会话，再调智能体判定 verdict（met、not_met、insufficient）和原文证据；4) upsert_records 写入以条目 id 为键的结论表；5) 再从阅读会话 fork 出复核会话，对整张结论表复核，按共享契约 review-findings 输出 blocking/minor 意见；6) map 只筛出 severity==blocking 的条目，执行 rework-item 子工作流，该子工作流用 resolve_conversation 回到这一条目当初判定时的会话里修订；7) upsert_records 用修订结果覆盖，select_records 选出 not_met/insufficient 作为未关闭项；8) 确定性工具 summarize-findings 统计数量，并把未产出结论的条目记为 failed；9) publish_result、end_workflow
- 依据：manyselves/capabilities/checklist_review/workflows/checklist-review.yaml:17-125，check-item.yaml:13-31，rework-item.yaml:12-30；adapters/runtime.py:55-113；tests/capabilities/checklist_review/test_checklist_review.py:124-212（验证共 5 个会话、分叉自同一阅读会话、只有 c1 被返工）
- 建议位置：第5章 5.3 通用审阅能力的实现；第4章多维核验可引作简单示例

### 带合法性判定的迭代修正循环（参数调整示例）
- 问题：用最小规模演示条件分支、契约校验、智能体调用和回跳构成的闭环
- 机制：normalize（确定性工具：取出 value）→ validate_contract（必须是整数）→ if value≥10 则结束，否则 create_conversation + invoke_agent（智能体按指令把 value 改成 ≥10 的最小合法值）→ goto normalize。工作流的 max_iterations=20 是循环上限
- 依据：manyselves/capabilities/parameter_adjustment/workflows/parameter-adjustment.yaml:1-51；adapters/runtime.py:15-19；tests/capabilities/parameter_adjustment/test_capability.py:110-150（value=12 时智能体调用 0 次，value=4 时调用 1 次）
- 建议位置：第5章 5.2 最小示例；或第3章作为形式化语义示例

### 架构边界约束测试
- 问题：防止通用内核、运行时和应用层反向依赖具体领域，保持“引擎与业务解耦”
- 机制：用 AST 解析 import 语句和源码字符串：内核不得导入 capabilities、webapi、gui、core.reporting；runtime、application、webapi 不得导入旧报告领域；能力包不得导入 application 层；runtime 和能力包不得导入 core；能力包之外的通用源码不得出现报告角色 id（如 chief-editor、module-auditor- 等）；runtime/loops 等通用执行代码中不得出现 reporting 字样；入口工作流必须是文件声明的，等等。另外，两个中性能力包的测试会把全部定义序列化，断言其中不含 reporting、chief、auditor 等词
- 依据：tests/architecture/test_final_runtime_boundaries.py（20 个测试，92-438 行）；tests/kernel/test_import_boundary.py:8-40；tests/capabilities/checklist_review/test_checklist_review.py:116-121；tests/capabilities/parameter_adjustment/test_capability.py:81-107
- 建议位置：第5章 5.1 末尾或第6章 6.x 架构可扩展性验证

### 运行用量账本离线分析（分阶段成本与关键路径）
- 问题：不再调用模型，只从运行留下的数据中量化多智能体运行的开销、缓存命中率和并行效率
- 机制：run_metrics.py 读取 <工作区>/.manyselves/usage/<run_id>.jsonl，只保留 provider_request_sent 为真的行。每行的结束时间取 timestamp，开始时间取 timestamp 减 provider_active_ms（没有该值时用 duration_ms）。按 --stage 名称=正则，对“task_id agent_id”做首个匹配，归入阶段。各阶段累计 requests、compaction_requests（phase==context_compaction）、errors、input/cached/output tokens，并计算 active_union_minutes（区间并集，并行时间不重复计）、window_minutes、cached_share = cached/input；总计中有 span_minutes 与 active_union_minutes；critical_chain 从最晚结束的请求向前回溯，每一步取“在本请求开始前最晚结束”的请求，再合并同一会话的连续段。--sessions 模式改读归档的会话窗口文件，此时只有窗口并集，没有 token 和请求级关键链
- 依据：scripts/benchmarks/run_metrics.py:42-51 union_seconds，54-82 critical_chain，92-114 from_ledger，117-135 from_sessions，138-168 finish；账本路径 manyselves/runtime/usage_ledger.py:194
- 建议位置：第6章 6.2 评价指标与测量方法

### 固定结构输入的扰动鲁棒性检验
- 问题：工程现场的表格结构固定，但单元格可能缺失或前后不一致，需要检验确定性预处理（映射、计算、对象对齐、照片绑定）在这些情况下不会静默出错
- 机制：复制一份现场检测工作簿，不修改原件，生成 8 个事先声明的变体：baseline、清空容量列、清空环境温度、清空测温读数、注入负荷率矛盾、改写配电房名称写法（“#”改为“号”、全角数字、插入空格）、清空照片旁的状态格、删除照片媒体文件。对每个变体运行生产代码中的映射器和联合档案构建器，检查预先声明的断言：缺前提时不出数值而是记录缺口、矛盾能进入 same_quantity_differs、改写后的名称仍能对齐、每张照片都有归属或被报告为缺失、不抛异常，等等。不调用模型。可用 --synthetic 自动生成小型合成工作簿
- 依据：scripts/benchmarks/fixed_structure_variants.py:1-44（声明），94-216（变体），322-455 run，458-488 synthetic_workbook，523-541 main
- 建议位置：第6章 6.x 鲁棒性实验 / 消融

## 可形式化
- 能力包可形式化为元组 C=(id, 𝒜, 𝒲, 𝒯, 𝒦, 𝒰, ℛ, ℐ, 𝒪, L, E, ρ)：分别是智能体、工作流、任务、契约、工具、恢复策略、交互、产出这 8 类定义集合，加上共享库 L、入口集合 E⊆𝒲 与运行绑定工厂 ρ。依据：kernel/definitions/models.py:33-47、loader.py:95-154
- 引用闭包约束：合法能力包须满足 ∀d∈Reg, ∀(k,x)∈refs(d): x∈Reg_k，其中 refs 由 registry.py:78-103 _references 定义（能力包→入口工作流，智能体→工具与契约，工具→输入/输出/错误契约，……），失败时抛 DefinitionReferenceError。可写成定义加命题
- 能力目录唯一性：能力包 id 两两不同，且工作流 id 在所有能力包的并集中唯一，因此存在函数 owner: WorkflowId→Capability（catalog.py:52-79, 95-104）
- 运行绑定解析算法（伪代码）：for C in catalog: if C.runtime≠None: f←import(C.runtime); b←f(workspace, services); assert b.id=C.id; register(b)（capability_binding.py:135-156）。运行定位：locate(run)=按 id 排序依次询问各绑定，返回第一个不抛 NotFound 的（111-121）
- 通用生命周期状态机：不存在 →start→ 运行中 →{完成 | 等待输入 | 失败 | 停止}；等待输入 →provide_input→ 运行中；失败/停止 →resume→ 若计划摘要或工具代码摘要变化则 rerun（归档为 v_n 后带备忘重放），否则从下一动作继续；完成 →rerun(values)→ 新版本。依据：generic_binding.py:163-325，WorkflowStatus 在 kernel/workflow/models.py:38-43
- 清单审阅流程可写成算法：read←Agent(conv₀, doc)；对每个 i∈Checklist 并发（并发度≤5）：conv_i←fork(conv₀)，f_i←Agent(conv_i, i)；F←upsert(F, {f_i})；R←Agent(fork(conv₀), F)；对每个 j∈{j | R_j.severity=blocking}：f_j'←Agent(conv_j, R_j)；F←upsert(F, f_j')；Open={i | F_i.verdict∈{not_met, insufficient}}；Report←Summarize(F, errors, R)（checklist-review.yaml）
- 会话分叉带来的前缀共享：每个条目会话的前缀都等于阅读会话的消息序列（测试断言 loop.restored[0][0].content == reading_loop.received[0].content），可以写成‘n 项核查共享同一个长前缀 P，单项增量为 Δ_i’，作为前缀缓存复用的一个直接实例（test_checklist_review.py:189-192）
- 参数调整示例写成不动点迭代：x_{k+1} = x_k（若 x_k≥10）；否则 x_{k+1} = Agent(x_k)，上限 20 次（parameter-adjustment.yaml）
- 并行活跃时间：T_active = |⋃_r [t_r^end − a_r, t_r^end]|，其中 a_r = provider_active_ms（缺省时为 duration_ms）；span = max t^end − min t^start；缓存占比 = Σcached/Σinput。依据：run_metrics.py:42-51, 100-114, 150-161
- 观测关键链：c₀ = argmax_r t_r^end；c_{k+1} = argmax_{r: t_r^end ≤ t_{c_k}^start} t_r^end，直到为空；再合并同一阶段、同一会话的连续段。代码注释写明这是观测到的等待链，不证明逻辑依赖（run_metrics.py:54-82）
- 篇幅对比指标：对第 s 节，ratio_s = (生成稿正文汉字 + 表格汉字)/(专家稿正文汉字 + 表格汉字)；另统计数字掩码后出现 ≥3 次的重复子句及其占用的汉字数（compare_report_length.py）
- 重复请求度量：同一 request_fingerprint 出现 n 次时，duplicate_request_attempts 计 n−1，repeated_request_chars 累加重复请求的 message_chars + tool_schema_chars（usage_ledger.py:360-494 summarize）

## 建议图表
- 表 5-1 能力包声明文件构成：capability.yaml 字段（必填/可选）与 8 类定义目录、各类定义的关键字段（依据 models.py）
- 图 5-1 能力包接入结构图：能力包目录 → CapabilityCatalog 发现与引用校验 → runtime 工厂 → 运行绑定目录 → 通用运行宿主 → 运行投影 → HTTP 接口/主控智能体工具；标出“能力包只提供声明文件与工具实现映射”
- 表 5-2 三个能力包规模对比：工作流/任务/工具/契约/智能体/产出/交互/恢复文件数、YAML 文件数与行数、Python 文件数与行数、入口数、动作总数、最大并发度、是否有人在环交互、是否自定义输入投影/修订
- 图 5-2 清单审阅工作流示意：阅读会话 → 按条目分叉并发核查 → 结论表 → 分叉复核 → 阻塞项回到原会话返工 → 汇总（可画成会话树加流程图）
- 图 5-3 配电报告主流程概览（只画子工作流层级）：预处理 → 证据就绪性 → 现场照片识读（8 路并行）→ 构建报告状态 → 判断台账（模块判断、关联、模块审查与跨模块审查并行、定稿、写作、编辑、总述章节、事实核查、逐行修订）→ 交付
- 表 5-3 对外接口一览：/api/v1 下的能力、工作流、运行实例相关路由与语义
- 表 6-1 可用评测设施与指标清单：脚本、输入、输出指标、是否需要模型/真实数据
- 表 6-2 run_metrics 分阶段指标表模板：阶段 × {请求数, 压缩请求数, 输入token, 缓存token, 缓存占比, 输出token, 活跃并集时长, 时间窗}
- 表 6-3 固定结构扰动实验：8 个变体 × 预声明检查项的通过情况（可离线生成）
- 表 6-4 生成报告与专家报告分节篇幅对比（compare_report_length 的输出）
- 表 6-x 架构约束测试一览：约束名称与检查方式（AST 导入检查/字符串检查/定义序列化检查）

## 指标与数据
- [当前代码可直接计算或离线复现] 三个能力包的静态规模（文件数、行数、动作数、并发度）：已用 find/wc/grep 统计。checklist_review：工作流 3、任务 4、工具 3、契约 10、智能体 1、产出 1，YAML 22 个共 468 行，Python 3 个共 151 行，动作 22 个。parameter_adjustment：工作流 1、任务 1、工具 1、契约 2、智能体 1，YAML 6 个共 103 行，Python 3 个共 68 行，动作 7 个。distribution_reporting：工作流 33（其中照片识读通道 8 个结构相同）、任务 22、工具 59、契约 116（30 个为 pydantic 适配器）、智能体 3、产出 3、交互 1、恢复策略 1、入口 4，YAML 241 个共 5423 行，Python 108 个共 37063 行（runtime/ 下 91 个文件 32376 行，domain/ 4241 行，adapters/ 420 行），动作 412 个，最大并发度 32。另有共享库 manyselves/definitions/standard（2 个契约、1 个恢复策略）。注意：行数含注释和空行
- [当前代码可直接计算或离线复现] 通用层代码规模（用于说明内核与业务的比例）：kernel 28 个文件 5000 行；runtime 72 个文件 23438 行；application 24 个文件 6535 行；webapi 48 个文件 7588 行；capabilities 合计 37298 行（wc -l 统计）
- [当前代码可直接计算或离线复现] 测试规模：静态统计（grep def test_，未展开 parametrize；全仓库有 89 处 parametrize）：tests 下共 220 个 test_*.py 文件、约 2101 个测试函数。分布：capabilities 66 个文件 319 个测试（其中 distribution_reporting 64 个文件 309 个、parameter_adjustment 8 个、checklist_review 2 个）、gui 360、webapi 301、runtime 196、application 159、kernel 70、architecture 20、根目录 43 个文件 617 个，等等。只有 2 处标记了 integration（需要网络和模型），其余测试用 ScriptedLoop 脚本化模型代替真实模型，可以离线运行。本次没有实际执行 pytest（只读约束，执行会生成缓存文件），通过率需在作者本机确认
- [需要用户 Mac 上的运行数据] 分阶段请求数、token、缓存命中占比、上下文压缩请求数、错误数：run_metrics.py --ledger <工作区>/.manyselves/usage/<run_id>.jsonl。每行需要的字段：timestamp、provider_active_ms 或 duration_ms、task_id、agent_id、phase、status、input_tokens、cached_input_tokens、output_tokens、provider_request_sent。默认的阶段正则（cross、final、chief、module-author、module-review-loop）按较早的角色命名写成，可能只部分匹配当前会话键（如 chief-fix、cross-review）；module-author 与 module-review-loop 的模式可能不再命中。论文实验建议显式传入 --stage 规则，否则大量请求会落入 other
- [需要用户 Mac 上的运行数据] 并行活跃时长（区间并集）、总跨度、观测关键链：同样由 run_metrics.py 从用量账本计算。可以直接得到“并行度收益”的度量：span 与 Σ单请求时长或 active_union 之比
- [需要用户 Mac 上的运行数据] 单个运行实例的成本汇总（按 stage/task_id/agent_id/model/phase 分组）及重复请求字符数：UsageLedger.summarize（usage_ledger.py:360-494）或 HTTP GET /api/v1/runs/{id}/cost。成本估算依赖 core/mimo_pricing 的计价表，代码注明“非实际账单”
- [需要用户 Mac 上的运行数据] 步骤级耗时与原位重跑跳过的步骤数：Work/runs/<run_id>/step-memo/last-execution.json 记录 skipped、executed 和每个程序步骤的耗时；模型轮次复用命中记在 agent-memo 下的 hits.jsonl；事件流在 workflow-events.jsonl（每行带 ts）。可用于“修订只重做受影响部分”的效率实验
- [当前代码可直接计算或离线复现] 固定结构扰动鲁棒性（8 个变体 × 预声明检查）：fixed_structure_variants.py --synthetic 可以离线运行（会在系统临时目录建文件，本次因只读约束没有运行）；--s4-4 <真实现场检测工作簿> 需要作者的真实输入文件
- [需要用户 Mac 上的运行数据] 生成报告与专家报告的分节篇幅比、重复句统计：compare_report_length.py --report 生成稿.docx --expert 专家稿.docx --depth 2。需要一份真实运行产出的 DOCX 和专家版 DOCX，不调用模型
- [需要用户 Mac 上的运行数据] 离线重放程序核查（旧/新阻断条数对比、交付内容）：replay_ledger_checks.py --project <项目> --run-id <full-report 运行> --output <新目录>。先复制项目，再用当前代码重跑照片比对、台账程序核查、总述表格检查、报告核查与交付，模型输出原样复用。适合作为“程序化核验能力”的消融证据。需要一个已完成的真实运行目录
- [需要用户 Mac 上的运行数据] 写作技能提炼的预检、写作教训准入检查：precheck_template_skills.py 需要一次提炼运行和知识库目录；check_writing_lessons.py 的 --synthetic 模式可离线运行，真实模式需要分流运行的 candidates.yaml
- [当前代码可直接计算或离线复现] 清单审阅、参数调整、配电报告的端到端流程正确性（脚本化模型）：tests/capabilities/*（例如 test_checklist_review.py、test_ledger_report.py）以 ScriptedLoop 代替模型，运行真实工具、会话分叉、map、parallel 和交付，可以证明流程语义正确。但这类测试不能代表产出质量，也不能代表真实耗时
- [git 历史中可恢复] 历史归档的真实运行用量数据与旧版实验脚本：提交 feed7f1 删除前，docs/research/session-records/... 下有 19 个 .manyselves/usage/*.jsonl 以及 latency_compaction_metrics.json（其中一次完整运行有 525 个请求，provider 活跃并集约 6480 秒，日期为 2026-09-09，属于较早的架构）。提交 5c14152 删除前，scripts/benchmarks 下有 writing_organizations.py（三种写作组织方式的负载模型估算，不调用模型）、report_writing_architectures.py（合成微基准，需要调用模型）、cross_request_size.py、ku_inline.py 等。这些数据和脚本对应旧版代码，直接用于当前系统的结论需谨慎；可以用 git show <rev>:<path> 读取
- [需要新做实验或新开发] 与通用智能体框架（AutoGen、LangGraph 等）或单智能体基线的对比：仓库里没有 autogen、langgraph、crewai、langchain 等依赖或适配代码（grep 无结果），也没有单智能体基线脚本。可以考虑的做法：(a) 单智能体基线：用同一模型、同一输入，让主控智能体或一次长提示直接生成报告或完成清单审阅，用同一用量账本和 compare_report_length 评测；(b) 框架对比：在 LangGraph 或 AutoGen 中复现 checklist_review 这个小流程（逐项核查 + 复核 + 返工），比较请求数、token、缓存占比、耗时和结论一致性。这需要新写代码并使用 API 密钥
- [需要新做实验或新开发] 产出质量（事实偏差、前后矛盾）的人工/专家评价：代码中有程序化核查（报告核查、总述表格检查、事实核查子流程），但没有面向论文的质量评分脚本或标注数据集。需要专业人员按设计好的量表评分

## 对 Gemini 说法的核对
- ① checklist_review“只用约 100 行 YAML，create_conversation → map 逐项核查 → upsert_records → fork_conversation 复核 → map 阻塞项返工”：部分成立。流程主干基本正确，但有三处不准确。(a) 行数：主工作流 checklist-review.yaml 有 125 行，整个能力包有 22 个 YAML 共 468 行，另有 151 行 Python，也就是说“约 100 行”只接近主工作流一个文件。(b) 省略了关键细节：逐项核查的 map 调用子工作流 check-item，后者对每一条都从阅读会话 fork_conversation 分叉出独立会话（check-item.yaml:14-20）；前面还有 invoke_tool load-document 和 invoke_agent 通读（read-document）。(c) 返工不是新开会话，而是子工作流 rework-item 用 resolve_conversation 回到该条目当初判定时的会话里修订（rework-item.yaml:13-19）；返工之后还有 upsert_records 覆盖、select_records 选出未关闭项、确定性工具 summarize-findings 汇总、publish_result。依据：manyselves/capabilities/checklist_review/workflows/*.yaml
- ② parameter_adjustment“是约 450 行硬编码返回固定值的示例能力”：不成立（只有“示例能力”这一点成立）。实际规模是 YAML 6 个共 103 行、Python 3 个共 68 行、智能体 Markdown 16 行，合计约 190 行，远不到 450 行；若把 350 行的测试文件也算上才接近这个量级。它也不是“硬编码返回固定值”：确定性工具 normalize-parameter 只是取出输入的 value（adapters/runtime.py:15-16），合法性判断由工作流的 if 条件（value≥10）完成，调整由智能体按指令完成，再 goto 回到校验，构成一个循环。只有测试里的脚本化模型固定返回 {value: 10}（test_capability.py:52-55, 67-69）。它的定位是“第二个中性能力包”，用来验证通用运行时可以跑非报告类流程
- ③“已有能效管理/优化调度能力包”：代码中找不到（不成立）。manyselves/capabilities 下只有 checklist_review、distribution_reporting、parameter_adjustment 三个；git 全部历史中新增过的 capability.yaml 也只有这三个。全仓库 YAML 中搜不到“能效”“energy”。历史上曾有 manyselves/core/reporting/scheduling.py（提交 c253760），但它是旧版报告内部的“任务派发顺序调度”（按预期关键路径优先派发），不是独立能力包，现已删除。ProductCapabilities/ 目录下只有一个反馈 JSON 文件，与能力包无关

## 论文中应避免的词
- S4-4（现场检测工作簿文件名）→ 写作“现场检测记录工作簿”
- F01、F03、Q07、S06（脚本注释里的研发编号）→ 删除，改为描述实验目的
- Capability → “能力包/领域能力模块”；Capability binding → “能力运行绑定/运行时适配器”
- Generic Host / GenericCapabilityRuntimeBinding → “通用运行宿主/通用运行生命周期组件”
- Run → “运行实例”；run_id → “运行编号”
- Main / Main Agent → “主控智能体/对话入口智能体”
- Chief、Final、Cross、chief-editor、module-auditor（报告内部角色代号）→ “总述撰写、终审、跨模块审查、模块审查”等功能性称呼
- Ledger / 台账 v2 → “判断台账/结构化判断表”（不要写版本号）
- Demo command → 删除
- MiMo 计价（mimo_pricing）→ “按所用模型的公开计价表估算费用”
- real-run-option2-20261020b 等运行目录名 → 不写，改为“一次真实运行”
- photo-reading-lane-1..8 → “8 路并行的照片识读通道”
- ScriptedLoop → “脚本化模型替身（测试桩）”
- step memo / turn memo → “步骤结果备忘/模型轮次备忘（用于重放复用）”
- Provider → “模型服务提供方/模型接口”
- feed7f1、5c14152、c253760 等提交哈希 → 不出现在正文
- report-consultant、photo-reader、method-curator → “报告咨询角色、照片识读角色、方法整理角色”

## 待问作者
- Mac 上是否保留了最近（采用当前声明式架构之后）的完整配电报告真实运行目录？包括 Work/runs/<run_id>/ 和 .manyselves/usage/<run_id>.jsonl。第 6 章的效率与成本数据都要依赖它们
- 实验用的是哪个模型、哪个服务商？是否开启了前缀缓存计费？cached_input_tokens 的口径由服务商返回，需要说明
- 是否有专家版报告 DOCX 和对应项目的原始输入，可用于 compare_report_length 与人工质量评价？能否公开到论文附录的程度（脱敏要求）？
- checklist_review 是否计划作为第二个“典型工程场景”做实验？如果是，需要准备真实的工程文档与清单数据集，目前仓库里只有测试中的三条示例
- 研究内容 4 要求“与常见通用智能体框架对比”，计划选哪个框架（LangGraph/AutoGen/单智能体长提示）？在哪个任务上对比（建议用规模小、易复现的清单审阅任务）？是否有 API 预算？
- git 历史中删除的 writing_organizations.py（写作组织方式的负载模型估算）和归档用量数据，是否打算恢复后作为消融分析的一部分？这些数据对应旧版架构，作者需要确认是否还有代表性
- 论文里是否要说明“配电能力包的主控命令工具是在 web 组合根中显式挂接的、并非自动发现”这一点？可以作为现有局限
- 测试通过率与运行环境：作者本机能否跑一次完整的 pytest 并记录通过数、耗时，作为工程质量的佐证？

## 详细事实笔记
# 能力包接入机制、三个能力包对比与评测设施：事实笔记

（对应研究内容 4，以及论文第 5 章“应用实现”、第 6 章“实验设计”。路径相对于仓库根目录 /home/user/manyselves，代码为 main 最新提交。）

## 一、能力包是什么：声明文件 + 工具实现

### 1.1 目录约定
能力包是 `manyselves/capabilities/` 下的一个子目录。通用层只认两样东西：

1. **入口文件 capability.yaml**。模型定义在 `manyselves/kernel/definitions/models.py:33` 的 `CapabilityDefinition`。
   - 必填字段：`id`、`version`、`description`，以及 `agents`、`workflows`、`tasks`、`contracts`、`tools` 五个目录位置。
   - 可选字段：`recovery`、`interactions`、`outputs`、`libraries`（共享定义库）、`entrypoints`（可对外启动的工作流）、`runtime`（形如 `包.模块:函数` 的运行绑定工厂）。
   - 所有定义模型都设置了 `extra="forbid"`，写错字段名会在加载时直接报错。
2. **Python 适配模块**（惯例放在 `adapters/runtime.py`）。它提供 `build_runtime_binding(*, workspace, services, **options)`，返回一个满足运行绑定协议的对象。

### 1.2 八类声明定义
加载器 `load_capability`（`kernel/definitions/loader.py:120`）按 `_CAPABILITY_LOCATIONS`（同文件 95 行起）依次读取以下八类定义。支持 .yaml、.yml、.json、.md 四种格式；智能体用 Markdown 写，前置元数据加正文，正文自动成为该角色的指令（`loader.py:86-87`）。

- **智能体**（AgentDefinition）：
  - 指令、模型（默认 inherit）、可用工具；
  - accepts/produces：接收和产出的契约；
  - conversation_mode、limits、skills、knowledge。
- **任务**（TaskDefinition，`models.py:120`）：
  - 指定由哪个智能体执行，写明目标、输入/输出契约、约束条款、可用工具、恢复策略；
  - 另有一组上下文组织字段：context_fields、static_first、shared_fields、needs_history、attention_budget_tokens（139-170 行）。这些字段属于研究内容 2，本节只提及。
- **契约**（ContractDefinition）：有 json_schema 和 pydantic 两种适配器。
- **工具**（ToolDefinition，`models.py:66`）：
  - implementation 写成 `capability:<能力包id>:<实现名>`；
  - 另声明输入/输出契约、side_effect、parallel_safe、reuse_result、model_visible。
  - side_effect 取六类之一：纯读、运行内写、共享写、外部网络、终止、有序状态。
  - model_visible=false 表示这个工具只由工作流调用，不出现在模型的工具列表里。
- **恢复策略**：把通用恢复事件映射到通用动作，如自然语言未提交时纠正、超长时续写、无进展时停止。
- **交互**：表单、决策或确认，用于人在环节点。
- **产出**：value、artifact、json 三种类型。
- **工作流**：由动作列表、状态初值、输入/输出契约等组成。

### 1.3 共享定义库与引用校验
`libraries` 指向共享定义库（`manyselves/definitions/standard`）。库中的定义并入能力包注册表，与能力包自己的定义同等对待（loader.py:142-153）。

- README 规定：共享库只放至少两个能力包共用、且与任务无关的定义，不得出现领域字段。
- 目前库中有：契约 review-finding、review-findings（复核意见，严重度为 blocking 或 minor），恢复策略 typed-turn-recovery。
- 清单审阅能力包和配电报告能力包都在用这个库。

全部加载后执行 `registry.validate_references()`（loader.py:154；registry.py:63-103），检查以下引用都存在，否则抛 `DefinitionReferenceError`：
- 能力包 → 入口工作流；
- 智能体 → 工具与契约；
- 工具 → 契约；
- 任务、工作流 → 相应定义。

这相当于在编译之前先保证定义图的引用闭包。

### 1.4 能力发现
- `manyselves/capabilities/__init__.py:10-13` 中的 `load_builtin_capability_catalog()` 调用 `CapabilityCatalog.discover([CAPABILITY_ROOT])`，扫描所有 `*/capability.yaml`（`catalog.py:32-50`）。
- `load()` 有两条唯一性检查：能力包 id 重复时报错；任何两个能力包出现同名工作流 id 时也报错（52-79 行）。
- 因此工作流 id 全局唯一，`require_workflow(workflow_id)` 只凭工作流 id 就能定位所属能力包。

## 二、通用层提供什么：运行绑定端口与通用运行宿主

### 2.1 运行绑定端口
`manyselves/runtime/capability_binding.py:29-72` 定义了 `CapabilityRuntimeBinding` 协议：
- 属性：`capability_id`、`active`；
- 方法：`start`、`start_detached`、`resume`、`provide_input`、`cancel`、`get_run`、`get_outputs`、`get_cost`。

`load_runtime_bindings`（135-156 行）的流程如下：
1. 遍历目录中的每个能力包；
2. 对 runtime 字段非空的，用 `_resolve_factory` 按“模块:属性”导入工厂函数（159-172 行）；
3. 以 `workspace`、`services` 构造绑定对象；
4. 校验 `binding.capability_id == 能力包 id`；
5. 注册进 `RuntimeBindingCatalog`（同一 id 重复注册会报错）。

`locate_run(run_id)` 按 id 排序，依次询问各绑定的 `get_run`，跳过抛出 `CapabilityRunNotFoundError` 的绑定。这样，上层持有一个运行编号时，不需要知道它属于哪个能力包。

### 2.2 通用运行宿主 GenericCapabilityRuntimeBinding
文件：`manyselves/runtime/generic_binding.py`，共 704 行。文件头注释说明了设计意图：能力包只提供定义文件和工具的 Python 实现，其余全部通用。

**构造参数**（91-132 行）：
- 必需：`capability_file`、`workspace`、`services`、`tool_implementations`（字典：工具 id → 可调用对象）。
- 可选扩展点：
  - `start_input`：把公开输入投影成初始变量；
  - `rerun_input`：把修订请求转成新版本的初始变量；
  - `frozen_inputs`：运行开始时冻结、重跑时保留的输入文件；
  - `run_context`：每次执行时进入的上下文；
  - `loop_builder`：可注入脚本化模型，测试用；
  - `execution`：共享的智能体执行服务。

**start**（163-201 行）：
1. 检查 workflow_id 属于 entrypoints，用 `WorkflowCompiler` 编译成 `ResolvedPlan`；
2. 运行编号取 `<workflow_id>-<command_id.hex>`；
3. 在写任何状态之前，先解析计划及其子计划引用的全部工具，缺实现立即失败；
4. 若已有该编号的状态（幂等重入），直接继续；否则用输入契约校验输入（或调用 start_input），建立 `WorkflowState`，保存计划和 start-input.json；
5. 执行。

**执行**（`_execute`，496-566 行）：
- 用 `MemoizedTool` 包装每个工具，接入步骤备忘；
- 计划里有智能体时，构造 `DefinitionAgentInvoker`。没有模型服务却需要智能体，会抛出“needs model services”；
- 交给 `WorkflowRuntimeHost` 执行，事件写入 `Work/runs/<id>/workflow-events.jsonl`；
- 结束时通知“已停止”监听者。监听者由运行监督器使用，负责失败后自动续跑和通知主控智能体。

**resume**（244-276 行）：
- 已完成或正在执行的运行直接返回。
- 否则比较两样东西，任一有变化就改为原位重跑：
  - 当前定义编译出的计划与保存的计划；
  - 当前工具代码摘要与运行当时保存的 step-code.json（`_code_changed`，624-632 行）。
- 两者都没变时，从下一个动作继续。等待人工输入的运行只能经 provide_input 继续。

**rerun**（278-325 行）：
1. 把运行目录中除备忘、版本目录、start-input 和冻结输入以外的文件，移动到 `versions/v<n>/`，并写 version.json；
2. 从保存的初始输入（或 rerun_input 生成的新输入）重新执行。未变化的程序步骤从步骤备忘取回结果，模型轮次从轮次备忘取回；
3. 失败时把归档还原。

**其他能力**：
- `set_stop_before`：部分执行，在指定步骤之前停下；
- `versions`：列出历史版本；
- `get_outputs`：把产出及其中的文件制品一并投影；
- `get_cost`：按 stage 分组，汇总 UsageLedger。

### 2.3 工具实现的绑定
`CapabilityToolAdapterFactory`（`runtime/tool_adapter.py:126-196`）的处理过程：
1. 解析 `capability:<id>:<名>`，要求 owner 等于当前能力包；
2. 从 `tool_implementations` 查找可调用对象，找不到就报“not registered”；
3. 包装成带输入/输出契约校验的工具适配器。

由此可以看出能力包作者的最小工作量：写声明文件，写一个 `{工具名: 函数}` 字典，写 5 行左右的 `build_runtime_binding`。清单审阅和参数调整两个能力包就是这么做的。

### 2.4 运行投影与对外接口
`manyselves/application/workflow_projection.py` 中的 `WorkflowProjectionFacade` 构造时：
- 加载能力目录与全部运行绑定；
- 挂上运行监督器（RunSupervisor）；
- 每次启动、续跑都经过统一的“运行准入”（admission，与维护模式和项目切换互斥）。

对外方法：
- `list_capabilities`（127 行）；
- `list_workflows`（149 行）：runnable 的条件是“工作流是入口”且“能力包注册了绑定”；
- `input_schema`（172 行）：由输入契约生成 JSON Schema，前端据此渲染表单；
- `start`、`provide_input`、`resume`（可带 recompute，表示用当前模型重做全部模型轮次）、`rerun`、`versions`、`describe_failure`；
- `get_run`：只投影少量状态字段，防止大状态拖慢浏览器；
- `get_outputs`、`get_cost`（叠加按计价表估算的费用，代码注明“非实际账单”）、`get_events`、`get_progress`。

HTTP 层（`webapi/routes/workflows.py`，前缀 `/api/v1`，见 `webapi/main.py:45`）：
- 读接口：GET `/capabilities`、`/workflows`、`/workflows/{id}/input-schema`、`/runs`、`/runs/{id}`；
- 写接口：POST `/runs`（202 Accepted，必须带 `Idempotency-Key` 和控制租约头）、POST `/runs/{id}/input`、`/resume`、`/cancel`；
- 投影接口：GET `/runs/{id}/outputs`、`/cost`、`/events`、`/progress`。
- `operations.py` 是另一组接口，只有管理员可用，用于在服务端执行 Python 脚本（POST `/operations/python`、GET `/operations/{id}`、POST `/{id}/interrupt`），与能力包无关。

主控智能体侧：
- 通用工具 `get_run_status`、`resume_run`（`application/main_run_tools.py`）可以操作任意能力包的运行实例。
- 提示词加载器会把每个能力包目录下的 `main_agent.md` 片段拼接到主控提示词后面（`runtime/prompts/loader.py:54, 78-81`）。目前只有配电报告能力包有这个片段。
- 配电报告另有命令工具 `run_reporting_workflow`（`distribution_reporting/adapters/main_tool.py`），由 web 组合根（`webapi/lifespan.py:24, 292, 313`；`tenant_runtime.py:24, 85, 234`）显式 import 并挂接。这是一个**非通用**的接入点，论文如实写成“组合根处的显式装配”即可。

前端与桌面端各用一句话概括：
- `frontend/` 是 React 19 + Vite 的 Web 客户端，API 类型由 `frontend-contract/openapi.json` 生成；
- `desktop/` 是 Electron 外壳。

## 三、三个能力包对比

| 指标 | parameter_adjustment | checklist_review | distribution_reporting |
|---|---|---|---|
| 定位 | 最小中性示例 | 中性通用审阅能力 | 工程应用：配电安全评估报告 |
| 工作流/任务/工具/契约 | 1/1/1/2 | 3/4/3/10 | 33/22/59/116 |
| 智能体/产出/交互/恢复 | 1/0/0/0 | 1/1/0/0（恢复用共享库） | 3/3/1/1 |
| 入口工作流 | 1 | 1 | 4（full-report、render-existing、extract-template-skills、triage-writing-lessons） |
| YAML 文件/行 | 6/103 | 22/468 | 241/5423 |
| Python 文件/行 | 3/68 | 3/151 | 108/37063 |
| 工作流动作总数 | 7 | 22 | 412 |
| 最大并发度 | 无 | 5 | 32 |
| 绑定方式 | 直接用通用宿主 | 直接用通用宿主 | 自定义绑定类，内部组合 2 个通用宿主实例和 1 个渲染运行时 |

说明：distribution_reporting 的 Python 行数中，runtime/ 子目录 91 个文件 32376 行，domain/ 4241 行，adapters/ 420 行。30 个契约使用 pydantic 适配器。工作流中有 8 个照片识读通道文件，结构相同。

**参数调整**（`parameter_adjustment/workflows/parameter-adjustment.yaml`）流程：
1. 确定性工具取出 value；
2. 契约校验 value 为整数；
3. if value≥10 则结束，否则建会话、调用智能体（指令要求把 value 改成 ≥10 的最小合法值），再 goto 回第 1 步；
4. 上限 20 次迭代。

它不是“硬编码返回固定值”。测试分别以 value=12（智能体 0 次调用）和 value=4（1 次调用）验证条件分支和回跳；此外还验证了等待输入后的恢复、未声明工具在建状态前即被拒绝等通用行为。

**清单审阅**（详见“机制”一节）。要点有三：
- 文档只通读一次，每个条目在阅读会话的**分叉**上判定，各条目共享同一个长前缀；
- 复核按共享契约给出 blocking/minor 意见；
- 只有 blocking 条目回到它**原来的**判定会话中返工。

程序与模型的分工写在 `adapters/runtime.py` 文件头：
- 确定性工具负责读文件、关键词检索、计数汇总；
- 阅读、判定、复核、返工由智能体完成；
- 次序、扇出、结论表和定向返工由工作流文件声明。

`summarize_findings` 会把没有产出结论的条目记为 failed，并带上错误信息，不会静默丢失（80-93 行）。测试 `test_checklist_review.py` 中，c3 故意只“说话不提交”，最终计入 failed；测试同时断言共建立 5 个会话、条目会话和复核会话都从阅读会话恢复。

**配电报告**的复杂度体现在以下几方面：
- 主流程 full-report 依次调用子工作流：预处理 → 证据就绪性（可在资料不足时发起人在环决策交互 evidence-readiness-decision）→ 照片识读（8 路通道）→ 构建报告状态 → 判断台账 report-ledger（59 个动作）。
- 判断台账内部包括：按模块 map 判断（并发 8）、关联、模块审查与跨模块审查（parallel 并行两条线，并发分别为 5 和 12）、定稿、写作、程序化报告核查、逐节编辑、总述章节（含并发 32 的事实核查）、逐行修订、收尾。
- 它是唯一自定义输入投影（start_input）、修订输入（rerun_input，支持“只重做受影响部分”的报告修订）和冻结输入快照的能力包。
- 它大量使用任务的上下文组织字段（static_first、attention_budget_tokens 等）。
- domain/calculations.py 实现确定性工程计算：前提齐全才计算，缺前提时记录缺口，不施加阈值判断。

## 四、架构约束测试
`tests/architecture/test_final_runtime_boundaries.py` 有 20 个测试，`tests/kernel/test_import_boundary.py` 有 1 个，均以 AST 解析 import 语句或检查源码字符串。主要不变式：

1. 内核（kernel）不得导入 capabilities、webapi、gui、core.reporting；
2. runtime、application、webapi 不得导入旧报告领域包；
3. 能力包不得导入 application 层（能力包只依赖运行时端口）；
4. runtime 与能力包不得导入旧 core 基座；
5. 能力包目录之外的通用源码不得出现报告角色 id 字符串；
6. 通用执行代码（runtime/loops、usage_ledger、application/runtime_host）中不得出现 “reporting” 字样；
7. 主控提示词的通用部分不得出现报告命令和“配电”字样，这部分由能力包的片段追加；
8. 报告的全部公开操作必须是文件声明的入口工作流；
9. 不存在未使用的 Gate 定义 API。

此外，两个中性能力包的测试把全部定义序列化后，断言其中不含 reporting、chief、auditor 等词。

**需要如实说明的局限**：这些测试约束的是依赖方向和若干特定字符串，并非语义层面的“内核不认识任何业务字段”。不过从设计上看，内核动作（map 的 key_field、where 条件、upsert_records 等）都以参数形式接收字段名，执行器本身不含业务字段，`test_plan_completeness.py:651` 用中性定义跑通了完整动作词表。

测试整体规模（静态统计）：220 个测试文件，约 2100 个测试函数；只有 2 处标为 integration（需要真实模型），其余用 `tests/runtime/scripted_loop.py` 中的脚本化模型替身离线执行。

## 五、评测设施

### 5.1 run_metrics.py（离线，不调模型）
**输入**：用量账本 `<工作区>/.manyselves/usage/<run_id>.jsonl`（`usage_ledger.py:194`）。每次模型请求一行 JSON，字段包括 timestamp、provider_active_ms、duration_ms、task_id、agent_id、phase、status、input_tokens、cached_input_tokens、output_tokens、provider_request_sent 等。

**处理**：
- 只统计真正发出的请求；
- 区间取 [timestamp − provider_active_ms, timestamp]；
- 用 `--stage 名=正则` 按“task_id agent_id”分阶段，首个匹配生效。

**输出**：
- 各阶段：requests、compaction_requests、errors、input/cached/output_tokens、cached_share、active_union_minutes（区间并集，并行不重复计时）、window_minutes；
- 总计：span_minutes 与 active_union_minutes；
- 观测关键链：从最后结束的请求向前回溯，代码注释强调这是观测到的等待链，不等于逻辑依赖。

**另一种输入**：`--sessions` 读取归档的会话窗口文件，只有窗口并集，没有 token 和关键链。

**注意**：默认阶段正则（cross、final、chief、module-author、module-review-loop）按较早的角色命名编写，论文实验应显式给出阶段规则。

### 5.2 fixed_structure_variants.py（离线）
对现场检测工作簿做 8 种预先声明的扰动（见“机制”一节），复用生产代码中的映射器与联合档案构建器，检查预声明的断言。

- 原则：先固定变体和检查项再运行，不根据结果调参。
- `--synthetic` 可生成合成工作簿，完全离线运行；真实输入需要作者的工作簿。

### 5.3 维护脚本（scripts/maintenance/）
| 脚本 | 作用 | 需要的数据 |
|---|---|---|
| compare_report_length.py | 生成稿与专家稿逐节统计汉字（正文和表格分开）、表行数、图片数，算篇幅倍数；把数字替换为 # 后，列出出现 ≥3 次的重复子句；不调用模型 | 两份 DOCX |
| replay_ledger_checks.py | 复制项目后，用当前代码重跑一次已完成运行的全部程序步骤（照片比对、共享上下文、台账程序核查、总述表格检查、报告核查、组装交付），模型输出原样复用；打印新旧阻断条数对比，可作为“程序化核验”消融的依据 | 已完成的真实运行目录 |
| check_writing_lessons.py | 写作教训准入检查；`--synthetic` 可离线 | 真实模式需分流运行结果 |
| precheck_template_skills.py | 技能提炼结果的验收预检 | 提炼运行与知识库 |
| prepare_reporting_references.py | 制作带审定知识修订的项目副本 | 项目目录 |
| publish_template_skills.py | 发布提炼出的写作技能 | 提炼运行 |

### 5.4 运行目录里可直接读取的数据
`Work/runs/<id>/` 下：
- runtime-state.json、resolved-plan.json、start-input.json、step-code.json；
- workflow-events.jsonl（每行带 ts）；
- step-memo/last-execution.json（本次执行跳过和执行的步骤数，以及每个程序步骤的耗时）；
- versions/v<n>/version.json；
- 智能体轮次备忘目录下的 hits.jsonl。

这些数据可用于“修订只重做受影响部分”的效率实验，例如比较首版与修订版的模型请求数和耗时。

### 5.5 离线可做与必须有真实数据的实验
- **离线可做**：
  - 三个能力包的规模统计；
  - 定义加载、编译和引用校验；
  - 架构约束测试与全部脚本化端到端测试；
  - 固定结构扰动（合成模式）；
  - 写作教训检查（合成模式）。
- **需要真实运行目录**：run_metrics 的全部效率和成本指标、篇幅对比、离线重放核查。
- **需要 API 密钥、需要新开发**：新的端到端运行、与 AutoGen、LangGraph 或单智能体基线的对比。仓库里没有任何外部框架的依赖或适配代码。git 历史中曾有写作组织方式的负载估算脚本与归档用量账本，可以恢复，但对应旧架构。

### 5.6 对比实验的建议
在规模小、易复现的清单审阅任务上，用同一模型、同一文档与清单做四组对照：
1. 本系统的声明式流程；
2. 去掉会话分叉（每条重新读全文）；
3. 去掉复核与返工；
4. 单次长提示的单智能体基线。

可选再加一组用 LangGraph 重写的同构流程。各组统一用用量账本口径统计请求数、token、缓存占比、耗时，以及结论与人工标注的一致率。配电报告任务则以“完整流程 vs 去掉程序化核查（借助离线重放）”的消融为主，再加专业人员评分。