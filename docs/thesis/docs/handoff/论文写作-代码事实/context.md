# 上下文预算与前缀缓存

## 概括
本部分（研究内容 2 / 论文第 3 章）在代码中由四层组成：①通用运行时的请求规模估算与窗口预算（agent_loop.py 中按字符类别的 token 估算 + context_budget.py 的窗口/输出/工作记忆上限推导）；②超预算处理链：工作记忆压缩（以原子工具交互组为单位驱逐旧历史，生成结构化或模型撰写的“交接摘要”）、类型化上下文按原子单元裁剪、仍超限时在本地拒发并记账（不截断）；任务级“注意力预算”超限时改为开新会话或照发并记录；③面向前缀缓存的消息组织：系统提示带缓存标记、历史只追加、易变状态置尾、在最后一条历史上放滚动缓存断点（仅 Anthropic 原生端点生效），任务提示的 static_first 布局把批内共享字段放最前；并行 map 的“先导项”机制等先导请求首个响应返回（+3 s）再放开其余请求；④能力包侧按角色组织输入（模块作者长会话、审查/核对为单任务新会话、总编读精简行与项目图谱），知识来源按字符预算内联、超预算时按“引用该来源的报告小节前缀”退让到完整匹配章节；所有物理请求写入按 Run 的 JSONL 用量账本，含输入/缓存读/缓存写/未缓存/输出 token、多段时延与请求指纹，计费由独立的 MiMo 价格表换算。需要注意：完整的“类型化三段式重建器”（TaskContextRebuilder）在 2026-10-22 旧流水线退役后已无生产调用方，只剩测试使用。

## 机制

### 按字符类别的请求 token 估算（含空白串合并）
- 问题：不同模型分词器不公开或不统一，固定 0.3 token/字符会把中文正文低估约一半、使窗口检查失效；缩进 JSON 若逐空格计数又会高估、误拦请求
- 机制：对文本统计四类字符：非 ASCII 字符×0.72、ASCII 数字×1.0、ASCII 字母×0.22、其他 ASCII×0.5；正则 [ \t\r\n]{2,} 匹配的连续空白串每串计 1 token（串内字符不再按 0.5 计），单个空白仍按“其他 ASCII”0.5 计；结果 int() 取整。消息级再加每条 4、每个工具调用 20（context_budget.estimate_request_tokens 中为 8）、图像每张 1600；工具 schema 用紧凑、键排序 JSON 估算后再加每个工具 10；每次请求另留 _SAFETY_BUFFER=1024 的协议开销余量。
- 依据：manyselves/runtime/loops/agent_loop.py:74-90（系数与注释），:502-520 _estimate_text_tokens，:523 IMAGE_TOKEN_ESTIMATE，:526-541 _estimate_tokens，:544-556 _estimate_tool_definition_tokens；manyselves/runtime/context_budget.py:30-60 estimate_request_tokens；校准实验见 git show 9b55e2a:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md 与 6f7b4b2
- 建议位置：第 3 章 3.2 上下文规模建模与 token 估算

### 由模型能力声明推导的窗口预算与工作记忆阈值
- 问题：不同模型窗口/最大输出不同，预算不能写死；需要决定何时触发压缩
- 机制：context_window 取配置或 Provider 声明的第一个正值（context_window/max_context_tokens/context_length），否则 128000；单次输出上限取配置 max_tokens，否则 Provider max_output_tokens，否则 8192；工作记忆阈值 = 显式 working_memory_tokens（≥4096），否则 window − max_output − 1024；压缩目标 = 阈值 × working_memory_compaction_target_ratio（默认 0.6）；可保留输入预算 retained_input_budget = min(window − max_output − tool_tokens − 1024, 工作记忆阈值)。
- 依据：manyselves/runtime/context_budget.py:63-131；manyselves/config/schema.py:75-92 AgentDefaults；agent_loop.py:2940-2956
- 建议位置：第 3 章 3.2

### 以原子工具交互单元为粒度的工作记忆压缩（交接摘要）
- 问题：多轮工具调用使历史线性增长；直接截断会产生孤立的 tool_result 或不完整调用示例，破坏协议并丢失进度
- 机制：当估算 > 工作记忆阈值时：①把历史切分为原子单元（助手工具调用消息 + 全部对应结果；不完整/孤立单元不暴露给模型）；②保留系统提示、最新单元（无论多大）、最近一条用户任务边界，再从新到旧贪心纳入能放进 目标−(系统+摘要) 的单元；③被驱逐单元交给摘要：默认 model_summary 策略发起一次 phase=context_compaction 的模型请求，要求返回 progress/decisions/constraints/remaining_work/critical_refs 五键 JSON（可另配较小摘要模型），失败/超限/缺键则保持历史不变；structured_handoff 策略则用确定性抽取（只从结构化字段取 ref/path/evidence_id 等，最多 64 个引用、24 条工具状态、各列表 12 条）；④摘要以 <context_handoff_summary> 普通用户消息插在系统提示后，序号递增并持久化到会话交接文件以便重启恢复；本地完整历史不被修改。
- 依据：agent_loop.py:969-1043 _compact_messages_for_working_memory，:1045-1101 _atomic_history_units，:1191-1329 _build_handoff_summary，:3916-3967 _compact_working_memory，:3969-4112 _request_model_handoff_summary，:4114-4180 _compact_working_memory_async；context_rebase.py:37-193 AtomicToolUnit；tests/test_context_compaction.py、test_incremental_compaction.py、test_compaction_efficiency.py
- 建议位置：第 3 章 3.3 上下文增长控制：压缩与重建

### 类型化上下文的原子裁剪与发送前拒发
- 问题：任务必需输入（任务状态包、当前用户输入、最新交互组）不可丢；若连必需部分都放不下，再发送只会浪费调用或被服务端拒绝
- 机制：预算 = window − max_output − 工具 schema 估算 − 1024；若超出，标记必需单元（含 <typed_task_state>/<current_task_state>/<runtime_task_state>/<task_state_capsule>/<bounded_context>/<context_budget> 标记的单元、末尾用户消息、可变状态之前最新的交互组），必需部分超预算则返回 context_budget_exhausted，不调用 Provider，并写一条 provider_request_sent=false、attempt_kind=pre_send_block、token 全 0 的账本行；否则从新到旧补入可放下的其余单元。未类型化循环使用较简单的 _trim_messages_to_budget（保留系统提示与最新单元）。
- 依据：agent_loop.py:801-848 _trim_messages_to_budget，:880-966 _trim_typed_context_to_budget，:2996-3053 _record_context_budget_exhaustion，:3087-3110 _chat_with_retries 中调用顺序
- 建议位置：第 3 章 3.3

### 任务级注意力预算：超限换新会话而非截断
- 问题：同一会话串行执行多个任务时历史不断累积，后续任务可能远超该任务真正需要的上下文
- 机制：任务定义可声明 attention_budget_tokens（报告能力中 50k–300k）与 needs_history。调用前用 estimate_request_tokens 估算（系统提示+历史+任务提示+工具 schema+图像）；超预算且有历史、任务不依赖历史时，若清空历史后更小则清空会话、从任务自带输入重新开始（记录 fresh_conversation）；仍超预算则整段照发并记录 sent_over_budget；只有超过模型窗口才失败。记录写入 Work/runs/<run>/budget-notes.jsonl。
- 依据：manyselves/runtime/definition_agent.py:108-128 _note_budget，:233-281；manyselves/kernel/definitions/models.py:156-171；tasks/*.yaml 中 attention_budget_tokens/needs_history；tests/runtime/test_definition_agent.py:775,796
- 建议位置：第 3 章 3.3 或 3.5（按角色分配上下文）

### 面向前缀缓存的消息分段排序与滚动缓存断点
- 问题：每轮变化的状态若排在历史之前，会使其后整段历史每轮都无法命中前缀缓存
- 机制：_build_messages：系统提示（cache_control=True）在首位，随后为只追加的会话历史（若有交接摘要则置于历史首位）；_with_live_task_state 在历史之后追加每轮刷新的 <runtime_task_state>（仅主控 Agent 有任务板时出现）；_with_rolling_cache_breakpoint 从末尾跳过以可变状态前缀开头的消息，在最后一条历史消息上加缓存标记，总断点数不超过 4。Anthropic 适配器只在原生端点把标记转为 {type: ephemeral}（可挂在文本、tool_use、tool_result 块上），兼容端点（DeepSeek/MiniMax）不发送；OpenAI 兼容适配器（默认 MiMo）不处理标记，依赖服务端自动前缀缓存。TaskContextRebuilder 提供更完整的三段式：带缓存标记的稳定任务前缀 → 压缩后的只追加历史 → <current_task_state> 尾部，并用“源历史前缀比较”复用上次压缩结果。
- 依据：agent_loop.py:857-878 _with_rolling_cache_breakpoint，:3110-3114 调用处，:4746-4800 _with_live_task_state/_build_messages；context_rebase.py:214-301 TaskContextRebuilder.rebuild（注释 265-268）；anthropic_provider.py:88-108,205-290；providers/base.py:233；离线对照见 git show 9b55e2a:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md（S05 段）
- 建议位置：第 3 章 3.4 面向前缀缓存复用的消息组织

### 批处理任务提示的“共享在前、变化在后”布局
- 问题：同一批并行请求（同一 map 的各项）若各自的可变输入排在前面，彼此无法共享前缀
- 机制：任务声明 static_first: true 与 shared_fields 时，提示按 共享上下文字段 → 任务目标/约束/可用工具 → 输出 schema → 其余上下文字段 → 本项输入 → 提交提示 的顺序拼接，并以无空白紧凑 JSON 序列化；未声明时按 上下文字段 → 任务 → 输入 → schema 排列。
- 依据：manyselves/runtime/definition_agent.py:675-719 _prompt，:757-760 _compact_json；kernel/definitions/models.py:139-153；tasks/review-cross-module.yaml、write-section.yaml、check-chief-facts.yaml、edit-sections.yaml 的 shared_fields
- 建议位置：第 3 章 3.4

### 并行映射的先导请求缓存预热
- 问题：并行发出的同前缀请求在服务端缓存条目写入前同时到达，均按未命中计费
- 机制：map 动作可设 lead_seconds（0<x≤300，报告工作流设为 30）。若待执行项>1，第一个未完成项为先导项，在 watching_first_response 上下文中运行；Agent 循环在流式首个分片（或非流式响应）到达时调用 notify_first_response。其余项在获取并发信号量之前等待：先导首响应到达后若先导未结束再等 LEAD_CACHE_SETTLE_SECONDS=3 s；最长等待 lead_seconds 超时即启动；先导结束或失败时 finally 中也会放行。嵌套 map 时外层监听者同样被通知。
- 依据：manyselves/runtime/prefix_lead.py 全文；workflow_host.py:48,484-547；kernel/workflow/models.py:315-319；agent_loop.py:2756-2766,2849；workflows/report-ledger.yaml:38,121,133,243,266 等；tests/runtime/test_workflow_map_records.py:178,204
- 建议位置：第 3 章 3.4（或 3.6 并发请求的缓存协同）

### 知识来源按字符预算内联与按小节前缀退让
- 问题：知识库来源文档整篇内联会超出预算；超出即整篇丢弃又会让模型失去已匹配的条款
- 机制：KnowledgeContextBuilder._assemble：目录与要求为必需部分；每个来源先放“未展开”占位（标题、locator、open_reference 提示）。按来源顺序贪心：整篇放得下（总长 ≤ MAX_MODULE_CHARS=14000 字符）则整篇内联；否则对该来源，按引用它的报告小节顺序累积检索词，从“全部小节”到“仅第一个小节”依次尝试，用 select_reference_sections 取出命中的完整 Markdown 标题子树、其上级导语、文档前言、‘适用/范围/定义…’类章节及显式条号引用；第一个放得下的版本被采用，并注明哪些小节未展开、可用 open_reference 读全文；都放不下则保留占位。
- 依据：capabilities/distribution_reporting/runtime/research/knowledge_context.py:30-35,229-335（注释 311-312）；research/reference_sections.py:23-107；git 提交 697b1ee 的标题
- 建议位置：第 3 章 3.5 按角色按需组装上下文（知识内联）

### 按角色的最小充分上下文包
- 问题：所有角色读同一份全量上下文会浪费 token 并稀释注意力；但比较判断时两侧材料必须完整
- 机制：context_packs.py 由表结构（地点/对象列）程序化组装：project_map 为所有角色共用的项目图谱；模块作者读本模块全部记录+他模块同对象记录+项目级记录（事实包 MAX_INLINE_FACT_CHARS=32000 以内内联）；同类情况审查读同一表同一栏的全部行与记录；跨模块审查共享前缀（全部关注/不能判定行与关系两端行全文+所引记录，超过 CROSS_PREFIX_CHARS=440000 字符按配电房拆分），每片最多 8 条关系、40 个焦点行；撰稿组 WRITING_GROUP_CHARS=60000；总编读 brief_row（basis 截至 120 字）与图谱；总编事实核对按单元打包（≤8 单元、≈15000 字符，基础文本截 300/120 字，原始记录不截断）。字符预算注释为约 2 字符/token，任务级 attention_budget_tokens 为硬限。
- 依据：runtime/context_packs.py:1-29,90-134,345-370,398-519,525-549；ledger_stage_tools.py:55-67,283,327-330,480-507,582；chief_fact_packets.py:1-35；review_packets.py:1-12；research/fact_context.py:19,144-160
- 建议位置：第 3 章 3.5；与第 4 章多智能体分工交叉引用

### 逐次物理请求用量账本
- 问题：需要可复现地度量每次模型调用的 token、缓存命中、时延与费用，并区分重试、压缩、本地拒发
- 机制：每次物理尝试（含本地拒发）以一行 JSON 追加到 <workspace>/.manyselves/usage/<run_id>.jsonl（线程锁+文件锁）。字段：输入/缓存读/缓存写/未缓存/输出/总 token、usage_source；请求字符数、消息与工具 schema 字符数及指纹；round_reason、attempt_kind、provider_request_sent、attempt/retry 处置；duration_ms、queue_wait_ms、context_build_ms、serialization_ms、ttft_ms、provider_active_ms、tool_time_ms；stop_reason、output_limit、思考字符数与估算思考 token；模型、阶段、任务、Agent。summarize() 可按阶段/任务/Agent/模型/阶段/原因分组聚合，并统计重复请求。Provider 适配器把 Anthropic 不相交的输入桶（input/cache_creation/cache_read）归一成包含式总输入，OpenAI 兼容从 prompt_tokens_details.cached_tokens 读缓存命中。mimo_pricing 用版本化价格表（MiMo-V2.5-Pro/V2.5 的 Token Plan 积分与按量人民币价，北京时间 0–8 点 0.8 倍）换算费用。
- 依据：runtime/usage_ledger.py:1-494（record_attempt、summarize）；agent_loop.py:4330-4531；anthropic_provider.py:35-53；openai_provider.py:40-82；core/mimo_pricing.py:1-215；application/workflow_projection.py:381-387；scripts/benchmarks/run_metrics.py
- 建议位置：第 3 章 3.6 度量方法；第 5 章实验评估的数据来源

## 可形式化
- token 估算公式：T̂(s)=⌊0.72·N_nonascii + 1.0·N_digit + 0.22·N_letter + 0.5·(N_otherascii − Σ|w_i|) + 1.0·|W|⌋，W 为长度≥2 的 ASCII 空白串集合（agent_loop.py:502-520）；请求级 T̂(req)=Σ_m(4+T̂(content_m)+Σ_call(20+T̂(args))+T̂(thinking_m)+1600·img_m)+T̂(schema_json)+10·|tools|
- 预算约束：B_in = W_ctx − O_max − T̂(tools) − 1024；工作记忆阈值 M = M_cfg 或 W_ctx − O_max − 1024；压缩目标 τ = 0.6·M（context_budget.py:97-121；agent_loop.py:895-903,4122）
- 压缩算法伪代码：输入消息序列 → 原子单元划分 → 必选最新单元与最近任务边界 → 逆序贪心背包（不可分割单元）→ 被驱逐集合交摘要器 → 摘要失败则回退为原序列（agent_loop.py:969-1043,4114-4180），可写为 Algorithm 1
- 类型化裁剪的决策：mandatory 集合超预算 → 本地拒发（状态 context_budget_exhausted）；否则贪心补充（agent_loop.py:880-966），可画成三分支流程图
- 任务级注意力预算状态机：估算 E → E≤B 发送；E>B 且有历史且不需历史且 E_fresh<E → 清空会话；仍 E>B → E>窗口则失败，否则照发并记录（definition_agent.py:233-281）
- 请求排列结构：[系统提示†] ⊕ [交接摘要] ⊕ 历史 h_1..h_k(† 在 h_k) ⊕ [可变状态]，† 为缓存断点，断点数≤4（agent_loop.py:857-878,4746-4800）；TaskContextRebuilder 为 [系统] ⊕ [任务前缀†] ⊕ 压缩历史 ⊕ [当前任务状态]
- 先导预热时序：t_follow = min(t_lead_first_token + 3s（若先导未结束）, t0 + lead_seconds, t_lead_end)（workflow_host.py:484-547），可画时序图
- 知识内联退让：对来源 d，令 S_d=(s_1..s_n) 为引用 d 的报告小节、P_k 为前 k 个小节累积检索词，选 max k 使 |full_or_select(d,P_k)| 满足总长≤14000，否则占位（knowledge_context.py:300-330）
- 可复用前缀份额指标：Σ(与上次请求共同前缀 token)/Σ(请求 token)；缓存命中率 = Σcached_input_tokens/Σinput_tokens（run_metrics.py:151 cached_share）

## 建议图表
- 图 3-1 单次模型请求的组装流水线：本地完整历史 → (可选)类型化重建 → 追加可变状态 → 原子裁剪/拒发 → 去除被拒工具调用 → 滚动断点 → 净化 → 适配器序列化 → 准入 → 发送 → 记账
- 图 3-2 请求消息分段布局与缓存断点位置示意（系统提示/交接摘要/只追加历史/可变尾部，对比改前‘状态在历史前’）
- 图 3-3 工作记忆压缩示意：原子单元划分、保留集合与被驱逐集合、交接摘要插入位置
- 图 3-4 并行映射先导预热时序图（先导请求首 token、3 s 稳定期、lead_seconds 上限）
- 图 3-5 知识来源内联的退让过程（整篇 → 前 n 个小节匹配章节 → … → 前 1 个小节 → 仅目录占位）
- 表 3-1 字符类别系数与离线校准结果（报告正文 1.01、事实包 0.99、证据 JSON 0.92、表格 0.97、提示词 1.11、工具 schema 1.26、源码 1.11、缩进 JSON 0.97；改前固定 0.3 为 0.43–0.77），来源为 git 历史中的实验记录
- 表 3-2 预算相关参数一览（默认窗口 128000、默认输出 8192、余量 1024、压缩目标比 0.6、图像 1600、断点上限 4、先导稳定期 3 s、lead_seconds 30、知识内联 14000 字符、事实包 32000 字符、跨模块共享前缀 440000 字符、撰稿组 60000 字符、核对包 8 单元/15000 字符）
- 表 3-3 各角色输入构成对比（模块作者/关联/同类审查/跨模块审查/撰稿/总编/核对员：会话方式、共享前缀字段、可变部分、注意力预算）
- 表 3-4 用量账本字段分组及可计算指标（token 类、缓存类、时延类、诊断类）
- 表 3-5 消息布局改前改后可复用前缀份额（离线 13 次请求：兼容端点 60.6%→79.8%，Anthropic 原生 52.5%→71.8%），注明为离线构造、非真实计费

## 指标与数据
- [git 历史中可恢复] token 估算误差（估算/真实分词器 token 比值）：git show 9b55e2a:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md 与 2026-10-19-s04-token-estimate.json；脚本 scripts/benchmarks/request_token_estimate.py 已在 83e24b9 删除，可用 git show 83e24b9^:scripts/benchmarks/request_token_estimate.py 恢复；需 HF 上 MiMo-V2.5-Pro/Qwen3-8B/DeepSeek-V3 的 tokenizer.json 才能重跑。注意：原脚本依赖已退役的模块作者工具集，复现需改写。空白串合并后的数据见 6f7b4b2 提交中的实验记录。
- [git 历史中可恢复] 可复用前缀份额（消息布局改前/改后）：9b55e2a 中 2026-10-19-s05-cache-prefix-before/after.json 与 scripts/benchmarks/request_cache_prefix.py；为离线构造的 13 次请求会话，不是真实缓存计费。该实验走的是已退役的 TaskContextRebuilder 生产路径。
- [需要用户 Mac 上的运行数据] 真实缓存命中率 cached_input_tokens/input_tokens、缓存写入量：来自 <workspace>/.manyselves/usage/<run_id>.jsonl；scripts/benchmarks/run_metrics.py 可按阶段给出 cached_share。MiMo（OpenAI 兼容）是否回报 cache 写入量不确定。
- [需要用户 Mac 上的运行数据] 首 token 时延、Provider 活跃时间、排队、上下文构建、序列化、工具时间：账本字段 ttft_ms/provider_active_ms/queue_wait_ms/context_build_ms/serialization_ms/tool_time_ms/duration_ms；run_metrics.py 计算活跃时间并集（并行不重复计）与关键链。
- [当前代码可直接计算或离线复现] 运行费用（Token Plan 积分 / 按量人民币）：给定账本，core/mimo_pricing.calculate_mimo_run_cost 可离线换算；价格表版本 xiaomi-mimo-2026-08-18-official-docs，仅支持 mimo-v2.5-pro 与 mimo-v2.5，其他模型行计为 unpriced。
- [需要用户 Mac 上的运行数据] 压缩次数与压缩请求占比：账本 phase=context_compaction 的行；run_metrics.py 的 compaction_requests。
- [需要用户 Mac 上的运行数据] 本地拒发次数、注意力预算触发（开新会话/超预算照发）：账本 attempt_kind=pre_send_block；Work/runs/<run>/budget-notes.jsonl 的 action 字段。
- [需要新做实验或新开发] 先导预热的消融（有/无 lead_seconds 的缓存命中与墙钟时间）：代码支持按工作流配置开关，但仓库中未见对照数据；需在同一数据集上分别运行。
- [当前代码可直接计算或离线复现] 知识内联退让的效果（内联字符、被展开小节比例）：KnowledgeContextBuilder 生成的 Work/runs/<run>/context/*.md 可离线统计；git 提交 697b1ee 标题提到在上传库上测量过，具体数据位置不确定。
- [不确定] 思考 token：适配器未解析 reasoning_tokens 等专门字段；账本只有 response_thinking_chars 与按估算公式得到的 response_thinking_tokens_estimate；思考 token 是否已含在 output_tokens 中取决于服务商。

## 对 Gemini 说法的核对
- ①“混合载荷分字符类别 + 连续空白合并的 token 估算，系数约 (0.72, 1.00, 0.22, 0.50)”——成立。依据 agent_loop.py:82-89 与 :502-520：非 ASCII 0.72、ASCII 数字 1.0、ASCII 字母 0.22、其他 ASCII 0.5；长度≥2 的 ASCII 空白串每串计 1.0。补充：单个空白仍按 0.5 计；全角空格属非 ASCII；另有每条消息 +4、每个工具调用 +20、图像 1600、工具 schema 紧凑 JSON +10/工具、1024 余量。
- ②“三段式单调前缀：稳定前缀 ⊕ 只追加历史（滚动缓存断点）⊕ 易变尾部”——部分成立。顺序与滚动断点在代码中存在：系统提示带缓存标记（agent_loop.py:4799）、历史只追加、<runtime_task_state> 置尾（:4746-4760）、最后一条历史加断点且总数≤4（:857-878）；完整的类型化三段式在 context_rebase.py:265-299 的 TaskContextRebuilder 中。但：(a) TaskContextRebuilder 在当前 main 没有生产调用方（只有 tests/runtime/test_task_context_projection.py 使用，旧流水线于 83e24b9 退役）；(b) 可变尾部只在主控 Agent 有任务板时才出现，报告能力的 Agent 回合一般只有“系统提示+只追加历史”两段，加上任务提示内的 static_first 布局；(c) 压缩会改写历史，因此前缀并非全程“单调”，“单调”一词代码里没有；(d) 显式断点只对 Anthropic 原生端点生效，默认 MiMo 走 OpenAI 兼容自动前缀缓存。
- ③“map 首项先行预热（lead_seconds）”——成立。kernel/workflow/models.py:315-319 定义 lead_seconds（0<x≤300），workflow_host.py:484-547 实现：首个未完成项先行，其余项等先导首个模型响应（prefix_lead.notify_first_response）+3 s（LEAD_CACHE_SETTLE_SECONDS），最长等 lead_seconds，先导结束也放行；报告工作流均设 30。补充：只在待执行项>1 时生效；等待发生在获取并发信号量之前。
- ④“知识单元按小节最长前缀退让，避免超预算即整体丢弃的断崖”——部分成立。机制存在（knowledge_context.py:300-330，注释“Whole matching sections for the longest section prefix that fits; one section over budget must not hide every earlier match”），但对象是“知识来源文档”而非“知识单元（KU）”；“小节前缀”指引用该来源的报告小节序列的前 k 个（累积检索词），被选取的是来源中命中的完整标题子树及上级导语、条号引用（reference_sections.py）；预算按字符（MAX_MODULE_CHARS=14000）而非 token；各来源按顺序贪心占用预算，都放不下时保留带 locator 的目录占位而非完全丢弃。
- ⑤“按角色最小充分上下文：模块作者独立根会话、审查为自包含短会话、总编精简概览”——部分成立。模块作者：每模块一个按 item_key 区分的 author 会话（ledger-module-judgment.yaml create_conversation），关联、修订阶段用 resolve_conversation 回到同一会话（ledger-module-settle.yaml:41-56，任务 needs_history: true）；代码中没有“根会话”概念。审查：review/cross-review/joint-review/chief-fact-check 均为每项新建会话、单任务，输入由程序打包所引事实（review_packets.py、chief_fact_packets.py），基本成立。总编：读 project_map + brief_row（basis 截至 120 字）+ 各模块计数 + 主线（ledger_stage_tools.py:480-507，chief-chapter-3.yaml），且在一个 writer 会话中连续完成第三章、行动、第一章，“精简概览”大体成立，但它不是一次性短会话。context_packs.py 文档自述的原则是“每个对话只拿其步骤所需，且比较的两侧完整给出”。

## 论文中应避免的词
- S04、S05、S06、Q07、F01、F03、PR6、23a、甲方案等研发代号 → 不写，或改为“估算改进”“布局改进”等描述
- commit 哈希（9b55e2a、6f7b4b2、83e24b9、bd65423、c415f4b、697b1ee）→ 不进正文
- nanobot SnipHistory、Codex-style（代码注释中的出处）→ 不写
- lead / lead item / followers → “先导请求/先导项”与“跟随请求”
- handoff summary → “交接摘要”或“上下文交接摘要”
- capsule / typed_task_state → “类型化任务状态包”
- rebase / rebuilder → “上下文重建”
- working memory → “工作记忆（模型可见历史）”
- attention budget → “注意力预算/单任务上下文预算”
- rolling cache breakpoint → “滚动缓存断点”
- pre_send_block / context_budget_exhausted → “发送前拒发/上下文预算耗尽”
- Cross、Chief、Final、ledger flow → “跨模块审查”“总编”“终审”“台账式流程”
- KU → 首次出现写“知识单元（KU）”，注意与“知识来源文档”区分
- map → “并行映射动作”
- Token Plan、credits → “套餐积分”
- Mac 真实运行、half run 等调试流水账 → 不写

## 待问作者
- 论文实验使用的模型与端点是什么（MiMo-V2.5-Pro 经 OpenAI 兼容接口，还是 Anthropic 原生/DeepSeek）？这决定显式缓存断点是否生效，以及缓存写入量能否被记账。
- 是否保留并描述 TaskContextRebuilder（类型化三段式重建）？它在当前流水线已无调用方，写成‘设计与早期实现，后被任务级注意力预算+按角色打包取代’是否符合作者本意？
- 真实运行的 usage 账本（.manyselves/usage/*.jsonl）与 budget-notes.jsonl 在 Mac 上是否保留？哪几次运行可作为第 3 章的实测数据？
- 离线校准实验用的三个 tokenizer.json 是否仍在本机，是否需要在当前代码上重跑一遍估算误差表（原脚本依赖已删除的模块）？
- 生产中 working_memory_tokens 是否显式配置（早期曾设 72000，现默认为空、按窗口推导）？各任务的 attention_budget_tokens（200k–300k）与模型窗口的实际关系是什么？
- context_compaction_strategy 在实测时用的是默认 model_summary 还是 structured_handoff？是否配置了单独的摘要模型？
- 先导预热有没有做过有/无对照（缓存命中率、墙钟时间）？若无，第 5 章是否计划补做该消融？
- 知识内联 14000 字符、事实包 32000 字符等阈值如何确定（经验值还是测量后选取）？
- MiMo 的 output_tokens 是否包含思考 token？论文中‘思考 token’是否要单列？

## 详细事实笔记
# 研究内容 2（第 3 章）代码事实笔记：长上下文预算控制与缓存复用

> 范围：Manyselves 当前 main（HEAD 8db32b4，2026-10-29）。只读核查。文件名/函数名作为证据，正文请用括号内的中文学术称呼。

## 0. 总体结构（写作主线）

一次模型请求从产生到计费，依次经过以下环节（均在 `manyselves/runtime/loops/agent_loop.py`）：

1. `_build_messages`（:4762-4800）：系统提示（带缓存标记）+ 本地完整会话历史（若有交接摘要则放在历史最前）。
2. 未类型化循环在此调用 `_compact_working_memory_async` 做工作记忆压缩（:2313-2318）。
3. `_chat_with_retries`（:3058 起）：可选的类型化上下文重建 → `_with_live_task_state` 追加可变状态 → 类型化原子裁剪（超限则本地拒发）→ `_provider_working_messages` 去掉被拒的工具调用 → `_with_rolling_cache_breakpoint` 加滚动缓存断点 → 净化 → 准入 → 发送。
4. 每次物理尝试写入用量账本（:4330-4531 → `usage_ledger.py`）。

在此之上，工作流层（`definition_agent.py`）有“任务级注意力预算”和“共享在前”的任务提示布局，并行层（`workflow_host.py` + `prefix_lead.py`）有先导请求预热，能力包层（`capabilities/distribution_reporting/runtime/`）有按角色的上下文打包与知识内联退让。

---

## 1. Token 估算（按字符类别，空白串合并）

**动机**：服务商分词器不统一（默认模型 mimo-v2.5-pro，见 `config/schema.py:78`），客户端无法精确计数，只能估算。代码注释（agent_loop.py:74-81）说明：固定 0.3 token/字符会把中文报告正文、事实表、证据 JSON 低估约一半；逐字符计算缩进空白又会让缩进 JSON 被高估约 1.23 倍。

**公式**（`_estimate_text_tokens`，:502-520）：
- 非 ASCII 字符（含汉字、全角标点、全角空格）× 0.72
- ASCII 数字 × 1.0
- ASCII 字母 × 0.22
- 其他 ASCII（标点、单个空白等）× 0.5
- 正则 `[ \t\r\n]{2,}` 匹配的每个连续空白串计 1.0，串内字符不再按“其他”计
- 结果取整 `int()`

**消息级**（`_estimate_tokens`，:526-541）：每条消息 +4；每个工具调用 +20 再加参数文本；思考文本计入；每张图像按 1600（`IMAGE_TOKEN_ESTIMATE`，:523，注释称“偏保守”）。
**工具 schema**（`_estimate_tool_definition_tokens`，:544-556）：键排序、无空白的紧凑 JSON 估算后，每个工具再加 10。
**余量**：`_SAFETY_BUFFER = 1024`（:90），用于协议帧等未估部分，所有预算公式都减去它。
**另一入口**：`context_budget.estimate_request_tokens`（:36-60）供工作流层使用，系统提示+任务提示+历史（每条 +4，每个工具调用 +8）+工具 schema（普通 `json.dumps`，无每工具附加项）+图像。两处常数略有差别（20 vs 8），写论文时可说“请求级估算在消息与调用上附加固定开销”，不必细究。
**输出估算**：`_estimate_response_tokens`（:771-792）把回答正文、思考与工具参数一并估算。

**校准证据（git 历史，可恢复）**：`git show 9b55e2a:docs/research/experiments/2026-10-19-PR6-EXPERIMENTS.md`。离线、0 次 Provider 调用，用 HuggingFace 上 MiMo-V2.5-Pro、Qwen3-8B、DeepSeek-V3 三个公开分词器作为真值，取三者最大值：
| 内容 | 字符 | 真实 token | 固定 0.3 | 分类估算 |
|---|---|---|---|---|
| 报告正文 | 60,000 | 42,123 | 0.43 | 1.01 |
| 事实包 | 22,410 | 12,821 | 0.52 | 0.99 |
| 证据 JSON | 60,000 | 32,841 | 0.55 | 0.92 |
| 表格文本 | 20,731 | 14,290 | 0.44 | 0.97 |
| Agent 提示词 | 32,254 | 12,643 | 0.77 | 1.12 |
| 工具 schema | 14,357 | 3,479 | 不计入 | 1.26 |
| Python 源码 | 15,665 | 3,583 | 1.31 | 1.42（空白合并后 1.11） |
合成的一次作者请求真实 76,694 token，旧估算覆盖 50%，新估算 99%。后续（提交 6f7b4b2）因一次真实运行中缩进 JSON 请求被误拦（估算 125,350 > 预算 119,808，真实 94,571–101,838），加入“空白串计一次”，缩进 JSON 比值 1.23→0.97，其余类别不变。**论文注意**：这是离线对公开分词器的校准，未与 Provider 回报的 usage 对照（实验记录自述“未覆盖”）。原脚本 `scripts/benchmarks/request_token_estimate.py` 已在 83e24b9 删除，依赖已退役模块，复现需改写。

---

## 2. 窗口预算的推导（context_budget.py）

- 窗口 `provider_context_window`（:63-69）：配置或 Provider 对象上第一个正值（context_window / max_context_tokens / context_length），都没有则 128,000。
- 单次输出上限 `request_output_limit`（:87-94）：配置 `max_tokens`（默认空）→ Provider `max_output_tokens` → 8192。
- 工作记忆阈值 `working_memory_limit`（:97-108）：显式 `working_memory_tokens`（≥4096，默认空）否则 `窗口 − 输出上限 − 1024`。即默认“历史放不下了才压缩”。
- 压缩目标：阈值 × `working_memory_compaction_target_ratio`（默认 0.6，schema.py:90）。
- `retained_input_budget`（:111-121）：`min(窗口 − 输出 − 工具 − 1024, 工作记忆阈值)`，供能拆分输入的调用方事先切块。
- 模块文档（:1-15）的设计约定：任务输入包在整轮中始终保留，压缩只缩其余历史；输入包大于工作记忆则压缩无可释放，大于窗口则直接失败。

---

## 3. 超预算时的处理：压缩、裁剪、重建、拒发、换会话

### 3.1 原子工具交互单元
`_atomic_history_units`（agent_loop.py:1045-1101）与 `context_rebase.AtomicToolUnit`（:37-193）：一条带工具调用的助手消息与其**全部**对应结果构成不可分割单元；id 缺失、重复、结果不全或孤立结果都不作为单元暴露给模型（仍保留在本地完整记录中）。动机：任何裁剪都不能制造“只有调用没有结果”或孤立结果，否则服务端报错或模型模仿错误协议。

### 3.2 工作记忆压缩（交接摘要）
`_compact_working_memory_async`（:4114-4180）在估算 > 阈值时：
1. 先用 `_compact_messages_for_working_memory`（:969-1043）确定保留集合：系统提示、最新单元（无论多大）、最近一个用户任务边界（放得下才保留），再从新到旧贪心加入能放进 `目标 − (系统提示 + 摘要)` 的单元。
2. 被驱逐集合若为空（只有必需当前输入超大），直接返回原消息，不白付一次摘要调用（测试 test_compaction_efficiency.py:86）。
3. 生成摘要：
   - 默认 `model_summary`：`_request_model_handoff_summary`（:3969-4112）发起一次 `phase=context_compaction` 的正常请求（同样经过准入、重试、记账），系统提示要求只返回 progress/decisions/constraints/remaining_work/critical_refs 五个键的 JSON、不得编造 id、保留未解决的异常与不确定性。摘要输入自身超窗口、返回 max_tokens/拒答、非 JSON、缺键时返回 None，**调用方保持历史不变**（“失败的摘要不授权驱逐”，test_incremental_compaction.py:66,176）。可通过 `context_compaction_model` 临时换用较小模型，调用结束恢复。
   - `structured_handoff`：确定性抽取 `_build_handoff_summary`（:1191-1329），只从结构化字段（ref/path/evidence_id/result_ref 等键）收集引用，不用正则扫散文；各列表最多 12 条，引用最多 64 个，工具状态最多 24 条；任务身份与约束以活动任务为准。
4. 摘要以 `<context_handoff_summary>` 包裹的紧凑 JSON 作为普通用户消息插在系统提示之后；序号递增；冻结第 1 步的划分，避免更长的摘要导致再次驱逐未被摘要的内容（:4171-4173）；持久化到会话交接文件以支持重启恢复（:4182 起）。
5. 本地 `_conversation_history` 不变（无损），只压缩“发给模型的工作副本”。

### 3.3 类型化原子裁剪与发送前拒发
`_trim_typed_context_to_budget`（:880-966），仅在设置了上下文重建器时使用：预算 = 窗口 − 输出 − 工具 schema 估算 − 1024。必需集合包括带类型化任务状态标记的单元、末尾用户输入、可变状态之前最新的交互组；必需集合超预算则返回 `context_budget_exhausted`，`_chat_with_retries` 不调用 Provider，`_record_context_budget_exhaustion`（:2996-3053）写一条 token 全为 0、`provider_request_sent=false`、`attempt_kind=pre_send_block` 的账本行。设计原则（:111-115 注释）：这是确定性的本地结果而不是 Provider 错误，调用方可据此进入续作或阻塞状态。**没有截断文本、没有静默丢弃任务状态。**
未类型化循环在窗口检查上使用较简单的 `_trim_messages_to_budget`（:795-848）：保留系统提示与最新单元，其余从新到旧整单元纳入。

### 3.4 任务级注意力预算（工作流层）
`definition_agent.py:233-281`：任务定义可声明 `attention_budget_tokens` 与 `needs_history`（`kernel/definitions/models.py:156-171`）。报告能力中各任务取值：照片读取 50k；撰稿、总编、核对、编辑、同类审查 200k；判断、关联、修订 250k；跨模块审查 280k；联合审查 300k。逻辑：估算 > 预算且会话有历史且任务不需要历史 → 若清空历史后更小则清空会话从本任务输入重新开始（记 `fresh_conversation`）；仍超预算 → 若超窗口则失败，否则整段照发并记 `sent_over_budget`。记录写入 `Work/runs/<run>/budget-notes.jsonl`。字段描述原文：“Nothing is truncated, and only a request over the model's window fails”。测试 test_definition_agent.py:775、796。

### 3.5 工具结果长度
`max_tool_result_chars`（默认 6000，schema.py:86），`_format_tool_result`（agent_loop.py:4562 起）对分页类工具用二分法把内容裁到线宽内并给出 next_offset，保持游标可续读。

---

## 4. 消息组织与前缀缓存

### 4.1 当前生产路径的分段
- 稳定前缀：系统提示，`cache_control=True`（:4799）。
- 只追加历史：会话历史按时间追加（压缩发生时会被改写一次，之后继续追加）。
- 易变尾部：`_with_live_task_state`（:4746-4760）在历史之后追加 `<runtime_task_state>`，注释：“Keeping mutable state last leaves the stable prefix and append-only history reusable by Provider prefix caches”。该状态来自任务板，只有主控 Agent 有任务板时出现。
- 滚动缓存断点 `_with_rolling_cache_breakpoint`（:857-878）：从末尾跳过以可变状态前缀开头的消息，给最后一条历史消息打缓存标记；已有标记或总标记数达到 4（Anthropic 单请求上限，`_MAX_CACHE_BREAKPOINTS`）则不加。压缩摘要请求本身不加（:3112）。
- 适配器：`anthropic_provider.py` 只在 `api_base` 为空或含 “anthropic” 时把标记序列化为 `{"type":"ephemeral"}`，可挂在系统文本、普通文本、tool_use、tool_result 块上（:88-92,205-290）；兼容端点（DeepSeek、MiniMax）会拒绝该字段，因此不发。`openai_provider.py` 不处理标记，默认 MiMo 依赖服务端自动前缀缓存，所以对它而言“顺序稳定”才是关键。

### 4.2 类型化三段式重建（已无生产调用方）
`context_rebase.TaskContextRebuilder`（:214-301）：输出 `[系统] ⊕ [带缓存标记的类型化任务前缀] ⊕ [压缩后的只追加历史] ⊕ [<current_task_state> 当前状态]`；通过比较“投影后的源历史”是否为上次的前缀来复用上次的压缩结果，否则从源头重建（:282-290）。该类在旧的模块报告流水线退役（git 83e24b9，2026-10-22）后，当前代码中只有 `tests/runtime/test_task_context_projection.py` 使用。离线对照（9b55e2a 实验记录 S05 段）：13 次请求的作者会话，可复用前缀份额兼容端点 60.6%→79.8%、Anthropic 原生 52.5%→71.8%；实验自述“缓存命中的真实计费未测”。**写作建议**：作为“分段排序原则”的一种实现与离线验证来写，同时说明当前流程改用 4.3 的任务提示布局和按角色打包。

### 4.3 任务提示的“共享在前”布局
`definition_agent._prompt`（:675-719）：`static_first: true` 时顺序为 shared_fields → 任务目标/约束/可用工具 → 输出 schema → 其余上下文字段 → 本项输入 → 提交提示；否则上下文字段在前、schema 在输入后。所有 JSON 用无空白紧凑格式（`_compact_json`，:757-760，同时节省 token）。使用者：judge-module、review-judgments、review-cross-module（共享 map/relation_method/rows/other_rows/facts）、write-section（共享 pack）、check-chief-facts（共享 map/story_lines）、edit-sections、review-joint。

### 4.4 并行请求的先导预热
- 定义：`MapAction.lead_seconds`（kernel/workflow/models.py:315-319，0<x≤300）；报告工作流在判断、审查、跨模块审查、撰稿、编辑、总编核对等 map 上设为 30。
- 实现（workflow_host.py:484-547）：待执行项>1 时，第一个未完成项为先导；先导在 `watching_first_response` 中运行，Agent 循环在流式首个非空分片或非流式响应返回时调用 `notify_first_response`（agent_loop.py:2756-2766, 2849）。其他项在**获取并发信号量之前**等待：先导首响应到达且先导未结束时再等 `LEAD_CACHE_SETTLE_SECONDS = 3.0` 秒；等待上限 lead_seconds，超时记日志后启动；先导结束或异常时 finally 中放行。嵌套 map 时外层监听者也会收到通知（prefix_lead.py:31-48）。
- 设计理由（prefix_lead.py:1-9）：服务商读完整个提示才会返回首 token，因此首 token 是“前缀已被读取”的最早可观察信号；服务商不报告缓存写入时刻，没有更强信号。
- 测试：test_workflow_map_records.py:178、204。仓库中未见有/无先导的对照数据。

---

## 5. 能力包中按角色组织输入与知识内联

### 5.1 按角色的上下文包（context_packs.py）
模块文档（:1-29）：每个对话只拿其步骤所需，比较的两侧完整给出；地点、对象、记录从固定列取得；“尺寸是字符预算，不是按某次运行调出的计数”。字符预算换算注释为约 2 字符/token，任务注意力预算是硬限（ledger_stage_tools.py:58-67）。
- 项目图谱 `project_map`：所有角色共用的一页，只给位置与条数，不给结论。
- 模块作者（judge-module）：本模块全部记录 + 其他模块对同一对象的记录 + 项目级与未归属记录 + 知识摘录 + 方法；事实包 ≤32,000 字符内联（research/fact_context.py:19,156），否则给定位符。作者会话按模块 key 创建（ledger-module-judgment.yaml），关联与修订阶段用 `resolve_conversation` 回到同一会话并设 `needs_history: true`。关联候选材料预算 90,000 字符。
- 同类审查（review-judgments）：每项新建会话；review_packets.py 只放这些判断行所引的事实、计算、知识单元、照片读数，以及“同一表同一栏”的全部行与记录（同类情况），外加程序挑出的可疑行（`program_checks`）。
- 跨模块审查：`cross_batches`（:398-519）共享前缀=全部关注/不能判定行与关系两端行全文+所引记录；超过 440,000 字符按配电房拆分，另设系统级范围；每片 ≤8 条关系、≤40 个焦点行，片内只有末尾的 relations/focus_rows 不同，以复用前缀。
- 撰稿：按小节分组，每组 ≤60,000 字符（`writing_groups`）。
- 总编：`brief_row`（:90-124，basis 截至 120 字，只保留成立的关系）+ 项目图谱 + 各模块计数 + 主线；在 writer 会话中依次写第三章、行动、第一章。
- 总编事实核对：chief_fact_packets.py 把第一、三章拆成段落/表行/风险/行动组单元，每包 ≤8 单元、约 15,000 字符；基础文本截 300 字、危害等截 120 字，原始记录不截断（注释：只看半条记录的核对员可能据此“纠正”数值）；每包新会话。

### 5.2 知识来源内联与退让
`KnowledgeContextBuilder._assemble`（research/knowledge_context.py:229-335）：
1. 必需部分：说明语、冻结来源目录（含未被选中的来源及 locator）、各报告小节的要求与候选来源编号。
2. 每个来源先放“原文未展开”占位（标题、来源、完整原文文件、open_reference 指引）。
3. 按来源顺序贪心：整篇放得下（总字符 ≤ `MAX_MODULE_CHARS = 14_000`）则整篇内联。
4. 否则，取引用该来源的报告小节序列，按顺序累积检索词；从“全部小节的词”到“仅第一个小节的词”逐级尝试 `select_reference_sections`（reference_sections.py:23-107）：返回命中的完整 Markdown 标题子树、其所有上级标题导语、文档前言、标题含“适用/范围/定义/术语/版本/废止/替代/例外/前言/总则”的章节，以及正文中“第 x.y 条/见 x.y”所指的唯一章节（递归），不做摘要、不截断条款；无法解析的条号会显式列出。第一个放得下的版本被采用，并注明“预算内未按以下小节检索词展开：…”。
5. 都放不下则保留占位，模型可调用 open_reference 读全文。
设计意图（:311-312 注释）：一个小节超预算不能让此前已匹配的内容全部消失。

---

## 6. 用量账本与可计算指标

**存储**：`<workspace>/.manyselves/usage/<run_id>.jsonl`，每次物理尝试一行，线程锁+进程文件锁追加（usage_ledger.py:192-317）。账本被定位为“遥测边界而非计价引擎”（:1-8）。
**token 字段**：input_tokens（包含式总输入）、cached_input_tokens、cache_write_input_tokens、uncached_input_tokens、output_tokens、total_tokens、usage_source。Anthropic 原始 usage 中 input/cache_creation/cache_read 互不重叠，适配器求和为总输入（anthropic_provider.py:35-53）；OpenAI 兼容从 prompt_tokens_details.cached_tokens 等读取缓存命中（openai_provider.py:40-82）。
**思考**：无服务商思考 token 字段；记录 response_thinking_chars 与估算 response_thinking_tokens_estimate，以及 stop_reason 与 output_limit（注释：用于判断触顶的回复是否把额度花在思考上）。
**时延**：duration_ms、queue_wait_ms、context_build_ms、serialization_ms、ttft_ms（首 token）、provider_active_ms、tool_time_ms。
**诊断**：round_reason（直接提交、证据查询、长输出续写、语义纠正、Provider 重试、冗余追问、工具契约错误）、attempt_kind（provider_request / pre_send_rebuild / pre_send_block）、provider_request_sent、请求/消息/工具 schema 的字符数与指纹、resolved_model、stage、task_id、agent_id。
**聚合**：`summarize(group_by=stage|task_id|agent_id|model|phase|round_reason|attempt_kind)`；token 只统计真正发出的请求；按指纹统计重复请求及其字符量。
**费用**：`core/mimo_pricing.py` 版本化价格表（PRICING_VERSION=xiaomi-mimo-2026-08-18-official-docs）：mimo-v2.5-pro 按量 缓存命中 0.025 / 未命中 3 / 输出 6 元每百万 token，mimo-v2.5 为 0.02/1/2；Token Plan 每 token 积分 2.5/300/600（Pro）；北京时间 0–8 点 0.8 倍；套餐口径缓存写入按未命中计，按量口径缓存写入免费（:123-126）。在工作流投影中展示时注明“按已配置版本估算，非实际账单”。
**可算指标**：缓存命中率 = Σcached/Σinput；未缓存输入量；每阶段请求数、压缩请求占比（phase=context_compaction）；本地拒发次数；首 token 时延分布；并行活跃时间并集与关键链（scripts/benchmarks/run_metrics.py）；按模型的费用；重复请求比例。

---

## 7. 边界与不应夸大之处
- 估算是启发式，校准只针对三个公开分词器；Claude 分词器未纳入。
- 显式缓存断点只在 Anthropic 原生端点生效；默认 MiMo 只能靠排序稳定。
- 压缩会改写历史，压缩后的首个请求无法命中此前的历史缓存。
- 类型化三段式重建器目前没有生产调用方。
- 仓库内只有离线的请求构造层面对照数据；真实缓存命中、费用、时延需要用户本机的运行账本。
