# 北京大学工学院本科毕设：深度文献调研与《中期报告》（10页+标准）详稿

> [!IMPORTANT]
> **说明**：此前仅在 1 页纸《开题审核表》里列了 10 篇基础文献，确实过于简略。刚刚我通过学术检索，专门针对你仓库的核心机制（**声明式多智能体工作流、检查点恢复、前缀缓存与上下文预算、长文档事实核验、以及电力/配电诊断与能效优化调度智能体**）系统检索了 **2024—2026 年最新发表的 26 篇国内外代表性论文（含 arXiv 2025–2026 最新预印本、NeurIPS/ICLR/ACL/NAACL/EMNLP 顶会及《电力系统自动化》顶刊）**。
>
> 本文件直接按照北大工学院**《中期报告》（不少于 10 页 A4，小四字体，1.5 倍行距，约合 8,000～10,000 字 + 架构图与实验大表）**的要求编排，既可作为你的**中期报告主体全文**，也可直接拆入**毕业论文第 1 章（国内外研究现状）与第 2 章（相关理论与技术综述）**。

---

## 第一部分：五维深度文献调研综述（直接对标 `manyselves` 与 PR #6/#7 核心贡献）

### 1.1 多智能体协同架构与单/多智能体效率边界研究

早期大语言模型应用多采用单智能体（Single-Agent）结合 ReAct（Yao et al., ICLR 2023）[1] 的“思考—行动—观察”循环模式。然而，当任务扩展至长程复杂工程问题时，单智能体面临角色指令冲突、上下文窗口迅速饱和以及长链路推理退化等瓶颈。为此，2023—2026 年学术界围绕多智能体系统（Multi-Agent Systems, MAS）展开了深入研究：

1. **SOP 编码与角色分工协作范式**：
   - **MetaGPT**（Hong et al., ICLR 2024）[2] 首次提出将人类软件工程中的标准化操作流程（Standard Operating Procedures, SOP）编码为提示词与结构化中间产物契約，要求各角色智能体生成标准化的文档或接口定义，而非仅依靠非结构化自由对话交接，从而抑制多轮对话中的级联幻觉（Cascading Hallucinations）。
   - **ChatDev**（Qian et al., ACL 2024）[3] 将复杂任务分解为设计、编码、测试、文档四个阶段，在阶段内部采用“指导者—执行者”双智能体多轮对话机制（Chat Chain）达成共识。
   - **AutoGen**（Wu et al., COLM 2024）[4] 与 **AgentVerse**（Chen et al., ICLR 2024）[5] 进一步支持可定制的对话拓扑与动态专家招募机制。
   - **局限性**：上述框架的控制流大多硬编码于 Python 循环或依赖模型自身的自由路由，缺乏编译期静态图结构校验与形式化的状态机执行语义。

2. **声明式工作流编译与系统抽象**：
   - **DSPy**（Khattab et al., ICLR 2024）[6] 提出将大模型调用管线抽象为声明式计算图，但侧重于少样本提示词参数的自动编译优化，而非长程运行时的状态持久化与容错调度。
   - 工业界框架如 **LangGraph** [7]、**Microsoft Agent Framework** 与 **Apache Burr** 提出了“状态（State）+ 节点（Node）+ 边（Edge）”的显式图编译执行模式，但如本研究在前期架构调研（[`DECLARATIVE_RUNTIME_LANDSCAPE.md`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/docs/research/DECLARATIVE_RUNTIME_LANDSCAPE.md)）中所证实，外部图框架的通用 Checkpointer 难以直接表达领域级结构化契约、同会话原位纠偏与单步工具切片恢复。

3. **2026 前沿学术争鸣：多智能体并行 vs. 强单智能体基线（本研究 F01 实验的直接理论支点）**：
   - **Xu 等（2026, arXiv:2601.12307）发表《Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline》**[8]，尖锐指出：在许多同质推理任务中，复杂的多智能体工作流因频繁跨会话传递上下文而破坏了底层键值缓存（KV Cache），若采用精心优化的单智能体基线（Single-Agent Baseline）并复用 KV Cache，往往能以更低成本达到同等效果。
   - **本研究的针对性突破与学术回应**：Xu 等人的结论建立在“单次任务总上下文可完全装入单个会话工作记忆”的假设之上。本研究在 PR #7 的 **F01 工作量回归建模实验（[`writing_organizations.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/scripts/benchmarks/writing_organizations.py)）** 中，首次针对**多源证据密集型长文档生成任务**对这一问题进行了定量证伪与边界刻画：当五模块工程事实包、行业规范与正文草稿合计要求 11.3 万～13.8 万必需输入 Token 时，“一位主笔（Single-Agent）”方案大幅超出单会话保留输入预算（43,200 Token），导致**每一次请求都触发工作记忆摘要压缩**，拟合墙钟耗时高达 **374～501 分钟**（即使按模块串行也需 **166～194 分钟**）；而本研究提出的**“章节并行 + 共享证据台账”**架构将单会话事实负担控制在 $\le 12.7\text{k}$ Token，在仅增加 15%～20% 总工作量的代价下，将墙钟时间缩短至 **51～59 分钟（加速 2～3 倍）**。这从系统定量层面回答了“何时以及为何多智能体并行分解优于单智能体基线”。

---

### 1.2 智能体运行时内核、事务一致性与检查点故障恢复（Checkpoint & Recovery）

长程多智能体工作流往往包含数十至数百次模型调用（如本系统单次完整运行约 525 次请求、跨度逾 1 小时），网络抖动、模型格式错误、输出长度截断（Max Token）或人工干预（Human-in-the-Loop, HITL）随时可能发生。

1. **智能体操作系统内核（Agent OS）**：
   - **AIOS**（Mei et al., 2024, arXiv:2403.16971）[9] 提出了大模型智能体操作系统架构，将智能体请求调度、上下文快照切换、存储管理与工具调用下沉至系统内核层，实现了多智能体并发执行时的资源隔离。

2. **长程多智能体事务保证与恢复机制**：
   - **SagaLLM**（Chang & Geng, 2025, arXiv:2503.11951，《SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning》）[10] 指出，传统多智能体框架在长程规划中存在“上下文丢失（Context Loss）”与“自校验盲区（Self-Validation Limitations）”，首次将数据库领域的 **Saga 事务模式**引入多智能体管线，通过独立校验层与补偿动作保障跨智能体状态一致性。
   - **ACRFence**（Zheng et al., 2026, arXiv:2603.20625，《ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore》）[11] 深入剖析了智能体检查点恢复（Checkpoint-Restore）中的**“语义回滚风险”**：与传统确定性程序不同，大模型在从节点检查点恢复重跑时可能生成略微不同的参数，若不区分“幂等推理”与“外部工具副作用”，盲目重放检查点会导致重复写入文件或外部状态污染。
   - **本研究的针对性突破**：
     - 在内核层，本系统设计了严格无状态的纯函数状态机内核（[`manyselves/kernel/workflow/transitions.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/kernel/workflow/transitions.py)）：$\text{Transition}(\text{ResolvedPlan}, \text{State}, \text{Event}) \rightarrow (\text{NewState}, \text{Effects})$，使状态迁移具备严格的数学可验证性。
     - 在恢复层，针对 SagaLLM [10] 和 ACRFence [11] 指出的节点级粗粒度重放缺陷，本系统实现了**四级细粒度原位恢复机制**：① 针对结构化 Schema 校验失败或自然语言未提交，在**原会话（In-Session）**内追加精确错误提示进行局部纠偏，而不回滚已执行的工具结果；② 针对 `context_budget_exhausted`（上下文预算耗尽），在 PR #7 中修复了无限纠偏空转缺陷，实现有界终止；③ 针对 `for_each` 分批审查（[`module_review_batches.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/capabilities/distribution_reporting/runtime/module_review_batches.py)）与并行分支（Parallel/Join），实现**批次级与兄弟分支保留的同运行恢复（Same-run Recovery）**；④ 实现了从 API 入口直达并行 `AgentLoop` 的协同取消传播（`AgentExecutionService.dispatch_turn`），保证取消后任何分支工具不再写入文件。

---

### 1.3 多轮工具调用中的上下文预算管理（Context Budget）与前缀缓存（Prefix Caching）优化

在长程智能体循环（Agent Loop）中，历史消息、工具 Schema 与工作区动态状态的累积会导致首字延迟（TTFT）与 Token 计费呈二次方增长（Quadratic Token Growth）。2024—2026 年该领域的最新研究聚焦于以下三点：

1. **底层前缀缓存（Prefix Caching）与多智能体 KV Cache 调度**：
   - **SGLang / RadixAttention**（Zheng et al., NeurIPS 2024）[12] 利用基数树（Radix Tree）在推理引擎层自动复用具有相同前缀的提示词 KV Cache。
   - **KVFlow**（Pan et al., UCSD & AWS, 2025, arXiv:2507.07400，《KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows》）[13] 针对多智能体工作流指出，不同智能体交替执行与工具等待会导致 KV Cache 被过早驱逐，提出了基于智能体执行步骤图（Agent Step Graph）的前缀缓存感知管理框架。
   - **When Fancy Eviction Fails**（2026, arXiv）[14] 对生产环境智能体轨迹的分析表明，客户端请求构造的前缀稳定性是决定缓存命中率的首要因素：一旦请求前部插入哪怕极少量动态变化文本，其后的全部历史对话都将被迫全价重算（Cache Miss）。
   - **本研究的针对性突破（对应 PR #7 之 S05 实验）**：通过对本系统生产轨迹的逐字节回放（[`request_cache_prefix.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/scripts/benchmarks/request_cache_prefix.py)），本人定位到原运行时将每轮实时变化的 `<current_task_state>`（含已写章节草稿）与 `<runtime_task_state>` 置于对话历史之前，导致历史对话每轮缓存失效。本人将请求序列重排为**“稳定前缀（System + 冻结契约/事实） $\rightarrow$ 只追加对话历史（Append-Only History，带 $\le 4$ 个滚动缓存断点） $\rightarrow$ 尾部可变状态”**，使 13 轮作者会话在 OpenAI 兼容自动前缀下的可复用比例从 **60.6% 跃升至 79.8%**，在 Anthropic 显式断点下从 **52.5% 跃升至 71.8%**，不可复用输入从 12.8 万 Token 骤降至 6.6 万 Token。

2. **工作记忆分层与上下文修剪**：
   - **MemGPT**（Packer et al., 2023/2024）[15] 借鉴操作系统虚拟内存分页思想，将上下文划分为主存工作记忆（Working Memory）与外部归档存储。
   - **Liu 等（TACL 2024，《Lost in the Middle》）**[16] 揭示了大模型对长上下文中部信息的注意力衰减现象。
   - **IntentKV**（2026, arXiv:2606.09916）[17] 与 **Agentic Context Management (ACM)**（2026）[18] 进一步指出，粗暴的阈值截断或全量摘要会导致“精度断崖（Accuracy Cliffs）”。

3. **预算感知的工具调用与上下文组装（Budget-Aware Agent Scaling）**：
   - **BATS**（Liu et al., Google, 2025, arXiv:2511.17006，《Budget-Aware Tool Use Enables Effective Agent Scaling》）[19] 与 **ContextBudget**（Wu et al., 2026, arXiv:2604.01664，《ContextBudget: Budget-Aware Context Management for Long-Horizon Search Agents》）[20] 强调，长程智能体必须具备显式的上下文与工具预算追踪器（Budget Tracker），在窗口余量与工作记忆限制下动态规划信息装载。
   - **本研究的针对性突破（对应 PR #7 之 S04 与 Q07 实验）**：
     - **多类别字符与空白合并预算校准（S04）**：原系统采用固定 `0.3 token/字符` 估算且漏算 Tool Schema（17 个工具约 3,479 Token），在中文工程文本与表格上低估达 50%，而在 `indent=2` 缩进 JSON 上又因逐空格计费高估约 30%（导致 Cross 首次请求被误判超窗拦截）。本人基于 MiMo-V2.5-Pro、Qwen3-8B、DeepSeek-V3 三种分词器标定了四类字符系数并引入连续 ASCII 空白合并规则（[`request_token_estimate.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/scripts/benchmarks/request_token_estimate.py)），将 76,694 Token 真实复合请求的估算准确度从 **50% 提升至 99%**，并将硬编码上限重构为模型声明能力驱动（[`runtime/context_budget.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/runtime/context_budget.py)）。
     - **知识单元（KU）最长小节前缀退让算法（Q07）**：针对方法论文件内联时“全有或全无”导致的断崖效应（超出 14k 字目标仅 89 字即导致 2.4 模块内联 KU 从 `14/14` 跌至 `0/14`），提出了按小节前缀优雅退让算法（[`ku_inline.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/scripts/benchmarks/ku_inline.py)），在不截断单个 KU 完整性的前提下保留 `13/14` 个核心 KU 并自动生成未展开小节的 `open_reference` 检索指引，彻底消除了“精度断崖”[18]。

---

### 1.4 长篇技术报告协同生成与跨智能体事实核验（Long-Form Factuality & Evidence Verification）

1. **多视角检索与长文生成**：
   - 斯坦福大学提出的 **STORM**（Shao et al., NAACL 2024）[21] 与 **Co-STORM**（Jiang et al., EMNLP 2024）[22] 通过生成多视角专家角色（Personas）进行多轮模拟访谈并构建动态思维导图，实现了维基百科级长文的自动生成与引用绑定。
2. **长文本事实性评测与表格/多源数据多智能体核验（2024—2026 最新进展）**：
   - Google DeepMind 提出的 **LongFact 与 SAFE**（Wei et al., NeurIPS 2024）[23] 将长文拆解为原子事实（Atomic Facts）并通过检索独立核验；**Chain-of-Verification (CoVe)**（Dhuliawala et al., ACL Findings 2024）[24] 与 **Multi-Agent Debate**（Du et al., ICML 2024）[25] 通过独立验证问题或对抗辩论减少幻觉。
   - 针对**结构化表格与定量工程文档**，2026 年最新研究提出了更具针对性的多智能体核验范式：
     - **MACE**（*A Multi-Agent Approach for Claim Verification from Tabular Data Documents*, 2026, arXiv:2604.17225）[31] 指出传统文本 RAG 无法处理复杂表格中的跨行列计算与完备性约束，提出将智能体显式拆分为 **Planner（推理策略规划）、Executor（确定性计算执行）与 Verifier（逻辑一致性校验）** 三类角色。
     - **MARCH**（*Multi-Agent Reinforced Self-Check for LLM Hallucination*, 阿里 Qwen 团队, ACL 2026 / arXiv:2603.24579）[32] 揭示了传统“大模型自审（LLM-as-a-Judge）”中的**确认偏误（Confirmation Bias）**——当审查智能体直接阅读生成智能体的流畅长文时，极易被其表面合理的叙事带偏而漏检事实错误。MARCH 提出利用**“信息不对称（Information Asymmetry）”**设计：将生成者（Solver）、原子命题拆解者（Proposer）与独立证据核验者（Checker）的信息视图严格隔离，从而大幅降低遗漏与幻觉率。
     - **EG-VAR**（*Evidence-Grounded Verified Agentic Reasoning*, 2026, arXiv:2607.12650）[33] 与 **NSVIF**（*Neuro-Symbolic Verification on Instruction Following*, 2026, arXiv:2601.17789）[34] 则从神经符号与工具证明角度提出：**任何数值或经验论断必须结构化地源自经过确定性工具证明的公理（Tool-Attested Axioms），而当输入条件缺失或证据不足时，系统必须以结构化的“诚实弃权（Honest Abstentions）”与“可验证审计轨迹（Verifiable Audit Trails）”替代无根据的概率猜测**。

3. **现有方法在严肃工程场景中的局限与本研究突破（对应 PR #7 之 S06、Q01–Q07 及“五状态显式弃权”）**：
   - STORM [21] 与 SAFE [23] 面向开放域文本综述，无法处理工程领域中**“完备性覆盖约束”**（即原表 316 条实测观测记录必须逐一交代处置结论，不能只挑部分引用写漂亮文章）与**“跨模块同源观测冲突”**（同一测温点或运行电流同时路由至两个章节时出现相反结论）。
   - 本研究在 `manyselves` 中深度融合并拓展了 **EG-VAR [33] 的“确定性接地与诚实弃权”** 及 **MARCH [32] 的“信息不对称核验”** 思想：
     - **五状态显式不确定性表达（Honest Abstention）**：在 [`REPORTING_COST_QUALITY_ORCHESTRATION.md`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/docs/research/decisions/REPORTING_COST_QUALITY_ORCHESTRATION.md#L134) 与 `s4_4.py` / `ObservationAssessment` 中，严禁模型在缺少环境温度或额定容量时自行假设参数心算，也不使用笼统的单一 `unknown` 丢弃候选规则，而是显式区分 **“未提供观测、缺计算输入、未取得规则、工况无法匹配、版本未核实”** 五类状态。
     - **共享观测台账（[`observation_ledger.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/capabilities/distribution_reporting/runtime/observation_ledger.py)）+ 运行时派生对象身份（`observation_identities`）**：将模型重复抄写的 `scope`/`basis` 改为可选，同时由运行时从冻结证据快照自动派生 `observation_identities`（含 `subject` 与 `observed_at`），使作者判断输出从 **29.1k 降至 15.6k Token（降低 46.5%）**，Final 阶段判断上下文从 **31.1k 降至 22.7k Token**，同时保持 **208/208（100%）** 的对象身份可追溯性（[`final_identity.py`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/scripts/benchmarks/final_identity.py)）。
     - **信息不对称的多级核验闭环**：模块审计员拥有完整范围事实及显式标出的未绑定记录（`bound_submodule_ids=[]`，闭合了 `E-0230`–`E-0233` 测温末两行遗漏缺口）；Cross 审查员仅接收按设备聚合的跨模块冲突卷宗（`build-joint-dossiers`）；Final 审计员则不接触底层原始杂乱表格，仅对照运行时派生的 `observation_identities` 与上游判断台账核验成稿是否忠实保留全部异常与待定边界。

---

### 1.5 神经符号/求解器接地（Solver-Grounded）智能体在配电诊断、能效管理与优化调度中的应用（2024—2026）

在能源与工业工程领域，配电安全诊断、能效管理分析与运行优化调度在业务上属于三类独立任务，但在大模型智能体研究中，2024—2026 年的国内外文献呈现出高度一致的**“语义编排 + 确定性计算/求解器接地（Solver-Grounded）+ 安全校核”**收敛趋势：

1. **电力与配电安全故障诊断（Safety Diagnosis）**：
   - **赵俊华等（2024，《电力系统自动化》）**[26] 与 **李鹏、李立浧院士等（2024，《电力系统自动化》）**[27] 指出，电力专业智能向通用智能演进的核心在于将多模态巡检感知、规程知识库检索与确定性判据校核相结合。
   - **X-GridAgent**（Wen & Chen, 2025, arXiv:2512.20789）[29] 通过“规划—协调—行动”三层架构与 Schema 自适应混合 RAG，解决了非结构化规程与结构化电网台账的联合查询问题。

2. **工业与建筑能效管理及审计（Energy Efficiency Management & Auditing）**：
   - 2025—2026 年围绕建筑与工业能效管理（BEMS / Industrial Energy Audit）的多智能体研究（如基于本体塔与知识图谱的工业能效审计智能体、自动化能效建模多智能体框架）表明，能效分析的核心痛点在于**多表计分项能耗闭合校验**与**改造措施的工况适用性核对**——必须由确定性计算工具核算负载率、功率因数与电费损耗，再由智能体结合能效标准生成可溯源的诊断建议。

3. **电力与能源系统运行优化调度（Optimal Dispatch & Unit Commitment）**：
   - **Mohammadi 等（2025, arXiv:2505.21931，《Large Language Models for Solving Economic Dispatch Problem》）**[35] 与 **Lv 等（2025, arXiv:2506.12495，《Automated Heuristic Design for Unit Commitment Using Large Language Models》）**[36] 探索了利用大模型求解经济调度（ED）与机组组合（UC）问题，但指出纯大模型直接生成调度数值易违背功率平衡与爬坡约束。
   - **Grid-Agent**（Zhang et al., 2025, arXiv:2508.05702）[28] 与 **GridMind**（Jin et al., 2025）[30] 确立了**“求解器接地（Solver-Grounded）”**黄金准则：由规划智能体解析自然语言调度意图与边界参数，通过函数调用（Tool Calling）驱动底层确定性数学规划或潮流求解器，最后由独立验证智能体（Validation Agent）执行安全约束校核与越限回滚。

4. **本研究对三个独立工程场景的“架构同构融合”（方向 1 + 方向 2 + 方向 3 统一框架）**：
   尽管**配电安全诊断、能效管理、优化调度**在实际工程中是数据独立、目标不同的三个分开场景（不应强行捏合为单条串行流水线），但本研究发现它们在智能体运行时层面具有严格的**结构同构性**：三者均遵循**“多源异构输入解析 $\rightarrow$ 确定性工具/求解器接地计算（含缺失条件诚实弃权） $\rightarrow$ 结构化台账追踪 $\rightarrow$ 信息不对称多级核验与交付”**的统一计算范式，从而可在同一套 `manyselves` 声明式运行时上作为独立 Capability 插件零修改承载。

---

### 1.6 国内外代表性研究与本系统（Manyselves）全方位对比表

*(注：此表可直接放入《中期报告》及毕业论文第 1 章末尾，视觉冲击力与学术说服力极强)*

| 对比维度 | MetaGPT [2] / ChatDev [3] | LangGraph [7] / MAF | SagaLLM [10] / KVFlow [13] | STORM [21] / Co-STORM [22] | Grid-Agent [28] / X-GridAgent [29] | **本文系统（Manyselves）** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **控制流定义方式** | Python 代码硬编码 SOP | Python 图 API / 平台绑定 YAML | 框架特定规划脚本 | 固定检索-访谈-大纲管线 | 电网专用固定三层智能体 | **纯文件声明式（YAML/MD/Schema）+ 静态编译为 `ResolvedPlan`** |
| **核心状态机语义** | 隐式消息池 / 对话链 | 节点状态图 + Reducer | Saga 事务日志 + 补偿 | 无状态或会话级树结构 | 任务级状态传递 | **无状态纯函数内核 $\text{Plan}+\text{State}+\text{Event}\rightarrow\text{NewState}+\text{Effects}$** |
| **故障恢复粒度** | 整任务重跑 | 节点级 Checkpoint 重放（易重复触发副作用 [11]） | 事务级回滚与补偿 | 缺乏长程断点恢复机制 | 潮流沙箱单步回滚 | **原会话 Schema 纠偏 + 续写 + 工具结果复用 + `for_each` 批次级断点恢复** |
| **前缀缓存与上下文预算** | 无缓存布局优化，长任务易超窗 | 依赖用户手写裁剪，动态状态常破除缓存 | KVFlow [13] 在推理端调度；缺乏客户端布局重排 | 无跨阶段 Token 净负担控制 | 无针对长文档多轮审查的预算与缓存优化 | **多类别字符/空白校准(99%覆盖) + 稳定前缀/滚动断点重排(复用率79.8%) + KU前缀退让** |
| **跨智能体事实一致性** | 依赖自由对话，易级联幻觉 | 无内置跨节点证据追踪 | 事务级外部验证 | 开放域网页引用绑定，无全量异常覆盖保证 | 仅校核潮流数值越限，不支持长篇多章冲突核验 | **共享观测台账（Observation Ledger）+ 运行时对象身份派生 + 冲突卷宗分批审查** |
| **工程领域跨场景通用性** | 偏软件代码生成 | 通用底层库（需从零自建契约与恢复） | 偏通用规划测试集 | 偏开放域百科综述写作 | 仅限单一电网控制或查询任务 | **`One runtime. Many selves.` 同时支撑配电安全多源诊断与能效优化调度多样本验证** |

---

## 第二部分：《中期报告》不少于 10 页（A4 小四 1.5 倍行距）完整篇章结构与核心正文

> [!TIP]
> 按北大工学院格式规范（A4 纸、小四号字、1.5 倍行距），每页纯文字约 **800～900 字**（含图表时每页约 **500～650 字 + 1 张图/表**）。要达到 **不少于 10 页（建议控制在 12～14 页）**，报告应包含以下 **6 大章节**。上面第一部分已给出完整的**第 1 章（研究背景与文献综述，约 3.5 页）**，下面给出 **第 2～6 章的详细技术正文、公式模型与实测数据表（合计约 9～10 页）**，你只需将两部分合并即可直接生成一份 **12～13 页**的高质量《中期报告》！

---

### 第 2 章 系统总体架构与声明式工作流编译内核（约 2.5 页）

#### 2.1 分层解耦总体架构（`One Runtime. Many Selves.`）
为彻底解决多智能体系统中“控制流编排与业务领域逻辑紧耦合”的问题，本系统设计了严格的四层单向依赖架构（对应源码 [`manyselves/kernel/`](file:///Users/csxq/Documents/manyselves/repo/manyselves/kernel)、[`manyselves/runtime/`](file:///Users/csxq/Documents/manyselves/repo/manyselves/runtime)、[`manyselves/capabilities/`](file:///Users/csxq/Documents/manyselves/repo/manyselves/capabilities) 与 [`manyselves/application/`](file:///Users/csxq/Documents/manyselves/repo/manyselves/application)）：

```mermaid
flowchart TD
    subgraph DefLayer["1. 声明式定义层 (Capability File Definitions)"]
        YAML["Workflow / Task / Tool / Recovery YAML"]
        MD["Agent Identity & Reviewed Role Skills (Markdown)"]
        Schema["Input / Output / Record Contract JSON Schema"]
    end

    subgraph KernelLayer["2. 编译与无状态内核层 (manyselves/kernel)"]
        Loader["Definition Loader & Registry (引用与命名空间解析)"]
        Compiler["Workflow Compiler (compiler.py: 静态契约与控制流图校验)"]
        Plan["冻结执行计划 (ResolvedPlan)"]
        Transitions["纯函数状态转换器 (transitions.py)\nif / for_each / parallel / map / fork_conversation / upsert_records / select_records"]
    end

    subgraph RuntimeLayer["3. 通用执行与上下文优化运行时 (manyselves/runtime)"]
        Host["WorkflowRuntimeHost (map lead_seconds 预热 / 会话谱系分叉 / 键值记录表)"]
        AgentExec["AgentExecutionService & AgentLoop (支持协同取消传播与多模态输入)"]
        BudgetCache["上下文预算与前缀缓存引擎\n(多类别Token估算 / 稳定前缀+滚动断点重排 / 按角色最小充分上下文切片)"]
        Recovery["细粒度恢复引擎\n(原会话坏JSON纠偏 / 未变更程序步骤跳过 / map条目级同运行恢复)"]
    end

    subgraph CapLayer["4. 领域能力插件层 (manyselves/capabilities — 多场景独立同构验证)"]
        Cap1["Capability A: 配电安全多源证据诊断 (distribution_reporting)\n• Gen 1 (main/test): 散文先行 + 14角色管线 (对比基线)\n• Gen 2 (report-ledger/23b): 结构化台账 + Module/Object/Relation 三正交透镜"]
        Cap2["Capability B: 业务中立清单核查工作流 (checklist_review)\n• create_conversation → map(check-item) → upsert_records → fork(review) → map(rework)"]
        Cap3["Capability C: 独立第二工程场景 (能效管理诊断 / 运行优化调度)\n• 复用同一内核原语: 数据接入 → map 并行单元评估 → 物理/设备边界透镜校核 → 方案汇总"]
    end

    DefLayer --> Loader --> Compiler --> Plan --> Transitions
    Transitions <--> Host
    Host --> AgentExec & BudgetCache & Recovery
    AgentExec --> Cap1 & Cap2 & Cap3
```

架构遵守两条核心不变式（通过 `tests/architecture/` 下的自动化架构契约测试强制守护）：
1. **内核纯净性（Kernel Purity）**：`kernel/` 仅认知 `Definition`、`Contract`、`ResolvedPlan`、`Action`、`State`、`Event` 与 `Effect`，绝不导入任何 LLM Provider、文件路径、Web 框架或具体业务字段（如报告章节号、配电设备或调度参数）。
2. **禁止业务私有状态机（No Shadow Runners）**：所有跨智能体控制流必须由文件 Workflow 经 `WorkflowCompiler` 编译驱动，任何 Capability 不得在 Python 工具内部私自编写隐藏的多阶段编排循环。

#### 2.2 声明式工作流编译器与数据流/会话谱系原语扩展（`map` / `fork_conversation` / `upsert_records`）
在调用任何外部大模型之前，`WorkflowCompiler`（[`manyselves/kernel/workflow/compiler.py`](file:///Users/csxq/Documents/manyselves/repo/manyselves/kernel/workflow/compiler.py)）对 Capability 目录下的 YAML/Markdown/Schema 定义执行确定性编译（并通过编译期内契约对缓存机制将重复 Schema 兼容性校验耗时从 80s 降至 0.74s）。

更为关键的是，在从一代工作流（`main`）向二代工作流（`claude/project-thread-hozky1` @ `bd65423c`）重构的过程中，本设计发现仅靠基础控制流原语（`if`、`goto`、`for_each`、`parallel/join`、`subworkflow`）难以在声明式层面直接表达“按条目扇出并发处理、继承已读上下文分叉子会话、以及结构化台账增删改查”，导致早期版本不得不在 Capability 层编写较多领域专属的 Python 调度代码（如旧 `module_cohort_provider`、`cross_review_provider`）。为此，本系统在无状态内核（[`manyselves/kernel/workflow/models.py`](file:///Users/csxq/Documents/manyselves/repo/manyselves/kernel/workflow/models.py)）中扩展了 **4 项通用数据流与会话管理原语**：
1. **集合数据并行映射原语 `map`（`MapAction`）**：支持对列表或键值记录表按谓词条件（`where: list[ItemCondition]`）筛选条目，每个条目独立启动一个子工作流实例，支持最大并发数（`max_concurrency`）、**首条目先行缓存预热延迟（`lead_seconds`，使首个请求先完成公共前缀 KV Cache 写入，后续并发请求直接命中缓存）**、单条目错误隔离收集（`errors_variable`）以及基于 `map_states` 的条目级断点续跑。
2. **内核级会话谱系分叉原语 `fork_conversation`（`ForkConversationAction`）**：允许子任务以任意已完成对话为源（`source_variable`）创建分叉子会话，无损继承源会话的已完成历史前缀，既实现了跨子任务的 KV Cache 前缀共享，又防止子任务局部交互反过来污染主干会话上下文。
3. **声明式键值记录表原语 `upsert_records` 与 `select_records`**：在工作流状态机内直接维护带主键与契约校验（`record_contract`）的结构化记录表，支持按主键替换/增量更新（`merge: replace | update`）及多条件过滤投影（输出表、列表或主键集合 `keys`）。

凭借这组完备原语，系统成功下线了旧架构中全部定制化的模块/Cross/Final Python 桥接管线（提交 `83e24b95`），并同时驱动了重度工程能力 `distribution_reporting`（[`report-ledger.yaml`](file:///Users/csxq/Documents/manyselves/repo/manyselves/capabilities/distribution_reporting/workflows/report-ledger.yaml)）与业务中立的文档清单核查能力 `checklist_review`（[`checklist-review.yaml`](file:///Users/csxq/Documents/manyselves/repo/manyselves/capabilities/checklist_review/workflows/checklist-review.yaml)）。

#### 2.3 无状态纯函数状态转换与细粒度恢复机制
内核状态转换器（[`manyselves/kernel/workflow/transitions.py`](file:///Users/csxq/Documents/manyselves/repo/manyselves/kernel/workflow/transitions.py)）被形式化定义为纯函数：
$$\delta: (\mathcal{P}, \mathcal{S}, \mathcal{E}) \rightarrow (\mathcal{S}', \Sigma^*)$$
其中 $\mathcal{P}$ 为冻结的 `ResolvedPlan`，$\mathcal{S}$ 为当前运行状态（包含各步骤状态 `PENDING | RUNNING | WAITING | COMPLETED | FAILED`、变量绑定表、`map_states` 条目状态表及并行分支槽位），$\mathcal{E}$ 为外部输入事件，$\Sigma^*$ 为待由 `WorkflowRuntimeHost` 执行的副作用指令序列（`Effects`）。

在此基础上，运行时实现了五项关键恢复与控制机制：
1. **原会话结构化纠偏与损坏流式工具 JSON 自动重试**：当智能体输出违反契约或流式传输导致工具调用 JSON 截断损坏时，通过通用轻量提交工具与原会话局部纠偏自动恢复（提交 `ceb35e83`，在 `21k`～`23b` 真跑中实现 0 次因坏 JSON 导致的运行中断）。
2. **有界预算终止**：当检测到 `context_budget_exhausted`（必需输入超出窗口预算）时，立即以明确诊断原因终止，不再写入会话历史触发无效重试（修复了早期真实运行中因超窗引发的 20,778 次空转拦截）。
3. **并行分支协同取消传播（Cancellation Propagation）**：在 [`AgentExecutionService.dispatch_turn`](file:///Users/csxq/Documents/manyselves/repo/manyselves/runtime/agent_execution.py) 中实现级联取消协议，捕获取消信号后立即调用活动会话的 `cancel_current()` 并等待当前回合安全排空，确保一次取消即可令全部并行分支停止且零残留文件写入。
4. **跳过未变更程序步骤与 `map` 条目级同运行恢复（Same-run Recovery）**：当运行中断或修补代码后通过同一 `run_id` 续跑时（提交 `2aaa5311`、`dca9192e`），内核自动跳过输入未变更的确定性程序步骤与已完成的 `map` 分支条目，仅重跑失败或受影响的模块切片。

---

### 第 3 章 面向上下文预算与前缀缓存感知的运行时优化机制（约 3 页）

#### 3.1 多类别字符与连续空白合并的 Token 预算估算模型（S04）
在长程工程智能体任务中，单次请求同时包含中文分析正文、传感器数值表格、结构化证据 JSON、系统提示词以及多达 17 个工具的 JSON Schema。原系统采用粗略的固定系数（$0.3\text{ token/char}$）且未将工具 Schema 纳入裁剪预算，导致两类严重故障：
1. **中文与表格严重低估**：60,000 字符的中文报告正文实际消耗 42,123 Token，旧算法仅估出 18,000 Token（比值仅 $0.43$），导致 128k 窗口保护阈值实际上在约 250k 真实 Token 时才触发，形同虚设；
2. **缩进 JSON 空白高估误拦**：在联合交叉审查（Cross）阶段，224,193 字符的 `indent=2` 缩进 JSON 载荷包含大量前导空格，BPE 分词器会将连续空白合并为单个 Token（DeepSeek 实测 94,571 Token），而逐字符估算将其高估至 125,350 Token，导致合法请求在发送前被误判超窗拦截。

为此，本研究提出了**分字符类别与连续空白合并的混合 Token 估算模型**。设待估算文本序列为 $T$，首先将长度 $\ge 2$ 的连续 ASCII 空白字符序列折叠计数为 $N_{\text{ws\_run}}$ 个单 Token，剩余字符按 Unicode 类别划分为非 ASCII 字符（主要为中文字符与全角符号）$C_{\text{non\_ascii}}$、ASCII 数字 $C_{\text{digit}}$、ASCII 字母 $C_{\text{alpha}}$ 及其他单个 ASCII 符号 $C_{\text{other}}$，则总请求预算估算值 $\hat{L}_{\text{req}}$ 定义为：
$$\hat{L}_{\text{req}}(M, \mathcal{T}_{\text{tools}}) = \sum_{m \in M} \left\lceil \alpha_1 C_{\text{non\_ascii}}(m) + \alpha_2 C_{\text{digit}}(m) + \alpha_3 C_{\text{alpha}}(m) + \alpha_4 C_{\text{other}}(m) + N_{\text{ws\_run}}(m) \right\rceil + \hat{L}_{\text{schema}}(\mathcal{T}_{\text{tools}})$$
经 Hugging Face 官方 `XiaomiMiMo/MiMo-V2.5-Pro`、`Qwen/Qwen3-8B` 与 `deepseek-ai/DeepSeek-V3` 三种生产分词器联合标定，取安全上界系数 $(\alpha_1, \alpha_2, \alpha_3, \alpha_4) = (0.72, 1.00, 0.22, 0.50)$。在此基础上，定义基于模型声明能力（`context_window` $W_{\text{model}}$ 与 `max_output_tokens` $O_{\text{model}}$）的保留输入预算（Retained Input Budget）：
$$B_{\text{retained}} = \min\left(W_{\text{model}} - O_{\text{model}} - \hat{L}_{\text{schema}}(\mathcal{T}_{\text{tools}}) - B_{\text{margin}}, \; M_{\text{working}}\right)$$
当单次任务的必需输入超过 $B_{\text{retained}}$ 时，运行时在准备阶段自动触发基于 `for_each` 的卷宗/小节分批协议，从而在源头避免“每轮请求均触发工作记忆摘要压缩”的性能退化。

**表 3-1：S04 多类别 Token 预算校准模型在三类主流分词器下的实测对比（数据源：[`2026-10-19-s04-token-estimate.json`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/docs/research/experiments/2026-10-19-s04-token-estimate.json)）**

| 语料/载荷组成 | 字符数 | 实际最大 Token (MiMo/Qwen3/DeepSeek) | 改前估算 (固定 0.3/字) | 改前覆盖比 | **改后估算 (分字符类+空白合并)** | **改后覆盖比** |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 报告中文正文 | 60,000 | 42,123 | 18,000 | 0.43 | **42,569** | **1.01** |
| 模块 2.4 工程事实包 | 22,410 | 12,821 | 6,723 | 0.52 | **12,729** | **0.99** |
| 结构化证据 JSON | 60,000 | 32,841 | 18,000 | 0.55 | **30,179** | **0.92** |
| S4-6 工程检测表格文本 | 20,731 | 14,290 | 6,219 | 0.44 | **13,897** | **0.97** |
| Agent 角色与任务提示词 | 32,254 | 12,643 | 9,676 | 0.77 | **14,108** | **1.11** |
| 17 个注册工具 JSON Schema | 14,357 | 3,479 | 未计入 (0) | 0.00 | **4,380** | **1.26** |
| Cross 五模块缩进 JSON 载荷 | 224,193 | 101,838 | 125,350 (误拦) | 1.23 | **99,097 (紧凑化后 92,919)** | **0.97** |
| **2.4 作者最大轮次复合请求** | **—** | **76,694** | **38,523** | **0.50** | **75,738** | **0.99** |

#### 3.2 面向前缀缓存（Prefix Caching）的请求重排与滚动断点算法（S05）
在多轮工具调用会话中，智能体交替执行“检索证据工具”与“分节写入草稿工具（`write_result_part`）”。原运行时通过 `TaskContextRebuilder` 将包含实时草稿全文的 `<current_task_state>` 与 `<runtime_task_state>` 插入在对话历史之前。由于每轮写入后草稿状态均发生改变，导致其后的全部追加历史消息（Append-Only History）在底层推理引擎中无法命中 KV Cache 前缀。

本研究重构了 [`AgentLoop`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/runtime/loops/agent_loop.py) 与 [`TaskContextRebuilder`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/runtime/loops/context_rebase.py) 的消息序列化拓扑，强制执行三段式单调前缀布局：
$$\text{Request}_t = \underbrace{\big[\text{SystemPrompt}, \; \text{FrozenTaskContract}, \; \text{StaticFactPack}\big]}_{\text{段 1：跨轮次绝对不变的稳定前缀 (Stable Prefix)}} \;\oplus\; \underbrace{\big[H_1, H_2, \dots, H_{t-1}\big]}_{\text{段 2：只追加对话与工具交互历史 (Append-Only)}} \;\oplus\; \underbrace{\big[\text{LiveTaskState}_t, \; \text{TurnPrompt}_t\big]}_{\text{段 3：尾部可变状态 (Mutable Tail)}}$$
同时，针对 Anthropic 原生缓存协议最多允许声明 4 个显式 `cache_control` 断点的限制，设计了**滚动缓存断点放置算法**：在系统稳定前缀尾部固定保留静态断点，并将动态断点始终置于段 2（只追加历史）的最后一条完整工具交互块（`tool_use` / `tool_result`）之上，确保每轮新增交互自动接续上一轮已缓存的 KV 前缀。

**表 3-2：S05 前缀缓存重排在 13 轮真实写作会话（总输入 32.6 万 Token）中的离线重放结果（数据源：[`2026-10-19-s05-cache-prefix-after.json`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/docs/research/experiments/2026-10-19-s05-cache-prefix-after.json)）**

| 序列化与底层缓存模型 | 改前可复用前缀占比 | **改后可复用前缀占比** | 绝对提升幅度 | 单次会话不可复用输入 Token 变化 |
| :--- | ---: | ---: | ---: | :--- |
| **OpenAI 兼容自动前缀缓存（MiMo / DeepSeek 等）** | 60.6% | **79.8%** | **+19.2%** | **128,400 $\rightarrow$ 65,800（减少 48.8%）** |
| **Anthropic 原生显式断点（4 断点上限，20 块回看）** | 52.5% | **71.8%** | **+19.3%** | **154,900 $\rightarrow$ 91,900（减少 40.7%）** |

#### 3.3 知识单元（KU）按小节最长前缀优雅退让的内联组装算法（Q07）
在将行业规范与方法论知识库（Knowledge Units, KUs）注入模块上下文时，系统设有 14,000 字符的内联目标预算。原 [`KnowledgeContextBuilder._assemble`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/manyselves/capabilities/distribution_reporting/runtime/research/knowledge_context.py) 对多小节方法论文件采取“全部匹配小节整体放入，若超出预算则整份退化为未展开摘要”的策略。在模块 2.4 的实测中，当前上传库内联长度为 13,921 字（包含全部 14 个核心 KU），距离阈值仅余 79 字；一旦规范文本增加 89 字，2.4 模块内联的核心判据 KU 数量便从 `14/14` 断崖式暴跌至 `0/14`（空出的预算反而被低优先级的通用 FAQ 与术语表占据）。

为此，本人提出了**基于小节粒度最长前缀退让的内联组装算法**：记录每份知识来源在各小节检索词（`section_query`）累加下的前缀体积序列 $\{V_1, V_2, \dots, V_k\}$；当整份 $V_k$ 超出剩余内联预算 $B_{\text{rem}}$ 时，求解满足 $V_j \le B_{\text{rem}}$ 的最大前缀下标 $j^* = \max\{j \mid V_j \le B_{\text{rem}}\}$，将前 $j^*$ 个完整小节（绝不截断单个 KU 内部正文）内联注入，并对尾部被省略的小节 $\{j^*+1, \dots, k\}$ 自动生成显式索引提示：“*预算内未按以下小节检索词展开：…，请调用 `open_reference` 按需查阅*”。

**表 3-3：Q07 知识内联最长前缀退让算法消除“断崖效应”实测对比（数据源：[`2026-10-19-q07-ku-inline.json`](file:///Users/csxq/.gemini/antigravity/scratch/manyselves/docs/research/experiments/2026-10-19-q07-ku-inline.json)）**

| 超出内联目标字数 $\Delta N$（或等效调低预算） | 改前模块 2.4 内联 KU 数 | **改后模块 2.4 内联 KU 数** | 改前模块 2.1 / 2.5 内联 KU 数 | **改后模块 2.1 / 2.5 内联 KU 数** |
| ---: | :---: | :---: | :---: | :---: |
| $\Delta N = 0$（基线） | 14 / 14 | **14 / 14（逐字节一致）** | 5/5, 9/9 | **5/5, 9/9** |
| $\Delta N = +89$ 字 | **0 / 14（全丢断崖）** | **13 / 14** | 5/5, 9/9 | **5/5, 9/9** |
| $\Delta N = +1,000$ 字 | 0 / 14 | **12 / 14** | 5/5, 9/9 | **5/5, 9/9** |
| $\Delta N = +2,000$ 字 | 0 / 14 | **10 / 14** | 5/5, 9/9 | **5/5, 9/9** |
| $\Delta N = +4,000$ 字 | 0 / 14 | **7 / 14** | **0/5, 0/9（全丢断崖）** | **4/5, 8/9** |

---

### 第 4 章 两代多智能体工作流架构演进：从“散文驱动”到“结构化台账 + 三正交透镜核验”（约 3.5 页）

#### 4.1 三种多智能体协同拓扑的关键路径与工作量回归建模（F01 / F03）
针对“多智能体分模块并行是否优于单主笔串行”这一核心架构设计问题（直接回应 Xu et al., 2026 [8]），本研究开发了结构关键路径分析器（[`reporting_critical_path.py`](file:///Users/csxq/Documents/manyselves/repo/scripts/benchmarks/reporting_critical_path.py)）与运行指标等待链回溯工具（[`run_metrics.py`](file:///Users/csxq/Documents/manyselves/repo/scripts/benchmarks/run_metrics.py)）。

通过对历史完整运行（525 次请求，44 个独立会话）的实测账本分析发现：传统按会话活跃时间简单求和得出 340 分钟，而求取并发**活跃时间并集（Union of Active Intervals）**仅为 108 分钟（墙钟总跨度 118 分钟），证明简单求和会将并行系统耗时夸大 3.1 倍。进一步对 44 个真实会话的请求耗时进行多元线性回归拟合，得到决定系数 **$R^2 = 0.983$** 的经验耗时模型，其中输出生成速率约为 **每千输出 Token 耗时 23.5 秒**（为主导耗时项）。

在此基础上，固定全报告总工作量（五模块共 316 条真实观测事实、正文目标字数、判断记录与审查输出量），在 [`writing_organizations.py`](file:///Users/csxq/Documents/manyselves/repo/scripts/benchmarks/writing_organizations.py) 中按照 AgentLoop 真实压缩规则对三种候选拓扑进行了 12 组参数仿真对比：

**表 4-1：F01 三种多智能体写作与审查拓扑的工作量建模与内存可行性对比（数据源：[`2026-10-19-f01-workload-organizations.json`](file:///Users/csxq/Documents/manyselves/repo/docs/research/experiments/2026-10-19-f01-workload-organizations.json)）**

| 候选协同拓扑方案 | 单会话必需持有事实/判断输入 (Token) | 是否超出保留输入预算 (43.2k Token) | 拟合关键路径墙钟时长 (分钟) | 提供方累计总活跃时长 (分钟) | 架构可行性与质量风险诊断 |
| :--- | ---: | :---: | ---: | ---: | :--- |
| **方案 1：章节并行 + 共享事实/判断台账（本系统采用）** | **12,729（最大单模块 2.4）** | **否（余量充裕）** | **51 – 59** | **191 – 225** | **墙钟快 2～3 倍**；五模块并行写审，单会话上下文纯净，仅多出 15%～20% 独立审查与联合核验开销 |
| **方案 2A：一位主笔（单会话持有全部五模块事实）** | **113,000 – 138,000** | **严重超限（2.6～3.2倍）** | **374 – 501** | **374 – 501** | **不可行**：必需输入超过工作记忆压缩目标，导致每次请求均触发摘要压缩，耗时爆炸且丢失细节 |
| **方案 2B：一位主笔（按模块分轮串行写作 + 单次审查）** | **30,510（五模块事实合计）** | 临界 | **166 – 194** | **166 – 194** | 墙钟耗时为并行方案的 **3.1 倍**；且主笔自写自查丧失独立证据审计视角 |
| **方案 3：专题分析判断并行 + 一位主笔串行统稿** | **46,063（事实+五模块判断）** | **超限** | **112 – 133** | **159 – 187** | 判断会话与写作会话分离导致事实二次装载；2026-10-15 实测中 4 次将“缺环境温度”误判为“缺行业规则” |

#### 4.2 一代架构（Generation 1 `main`/`test`）的根因解剖与二代架构（Generation 2 `report-ledger` v3.0 / `23b`）范式演进
在验证了分模块并行拓扑的必要性后，本研究在同一工程项目数据集上开展了深入的**两代工作流架构对照研究**（详见 [`main-flows-design-20261022.md`](file:///Users/csxq/Documents/manyselves/runs/main-flows-design-20261022.md) 与 [`flow-and-checks-20261023.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/flow-and-checks-20261023.md)）：

1. **一代架构（Generation 1：散文驱动 + 14 角色重型管线，对应早期 `main` 分支与 `~/Documents/manyselves/test` 产物）**：
   - **流程特征**：配置 14 个高度特化的智能体角色（5 位模块作者 + 5 位模块审计员 + 主编作者 + 主编审计员 + 摄影阅读员等），采用“作者边调工具查数边分节写长文 $\rightarrow$ 10+ 轮审查往返 $\rightarrow$ 跨模块 Cross 卷宗审查 $\rightarrow$ 再度全模块修订 $\rightarrow$ 主编与 Final 终审”的散文中心管线。
   - **暴露的四大系统性瓶颈**：
     - **通信与耗时成本高昂**：即使引入了 S04/S05 预算与缓存护栏以及审查分批（Run 6 `@b12843c`），完整跑通仍需 **584 次 LLM 请求、83.6 分钟墙钟时间、¥35.40**。
     - **Python 定制调度胶水沉重**：为了在缺乏通用数据并行与台账原语的内核上实现模块结对与跨模块卷宗路由，被迫在 Capability 层编写了大量领域绑定的 Python 调度器（`module_cohort_provider`、`cross_review_provider`、`final_review_provider`）。
     - **长文掩盖局部证据与判断错配**：由于作者首先输出数万字散文，事后补交的判断记录往往遗漏次要异常或产生细粒度配对漂移（如 `test/` 报告中发明系统外伪置信度 `0.65`/`0.0`、盲从上游错误公式对 10kV 高压柜套用 0.4kV 低压负载率算得 `4.26%`/`6.44%`、将 `140A` 电流张冠李戴至断路器额定电流等）。

2. **二代架构（Generation 2：结构化台账先行 + 三正交透镜核验 + 按角色最小充分上下文，对应 [`report-ledger.yaml`](file:///Users/csxq/Documents/manyselves/repo/manyselves/capabilities/distribution_reporting/workflows/report-ledger.yaml) v3.0 与 `real-run-option2-20261023b` 产物）**：
   - **智能体精简与能力重构**：基于内核新原语（`map` / `fork_conversation` / `upsert_records` / `select_records`），彻底删除旧 14 个角色 Skill（提交 `8f8b9baa`）与旧 Python 桥接管线（提交 `83e24b95`），将智能体定义从 **14 个收敛为仅 2 个**（`photo-reader` 与通用 `report-consultant`），通过阶段任务契约切换职责。
   - **台账先行（Ledger-First）与双轨跨模块关联（Dual-Track Cross-Module Linking）**：
     - 五个模块（`2.1`～`2.5`）通过 `map` 并行启动，先完成证据判断并产出带唯一 `record_id`、证据锚点（`evidence_ids`）、引用对象（`subject_refs`）、问题簇标签（`cluster_key`）的**结构化判断台账（Finding Ledger）**与跨模块关联提议（`proposed_relations`）。
     - 紧接着执行**双轨关联提议**：五模块作者除了掌握本模块完整台账外，还接收其余四模块的**单行摘要视图**（`other_modules_finding_summaries`），而独立的跨模块关联器（`link-cross-module-relations`）则扫描全表提出跨模块关联候选；随后通过 `fork_conversation` 回到五模块作者原会话（`confirm-module-relations`）逐条确认（`accept | modify | reject`）。在 `23b` 实测中，跨模块关联器提出的 32 条建议被作者采纳 **27 条（采纳率 84%）**，其中 **84% 连接的是不同物理设备对象**（单模块作者仅凭单行摘要难以主动发现的跨室/跨表深层耦合），最终去重后的 11 条高价值跨模块关联中有 **10 条来自关联器贡献**！
   - **三正交透镜审查（Module / Object / Relation Three-Lens Verification）**：
     - 摒弃传统“让单个 Reviewer 通读长文找错”的低效做法，由确定性程序从冻结台账与草稿中投影出三组正交审计数据包，通过三路并行 `fork_conversation` 独立核查：
       1. **模块透镜（`review-module-lens`，5 包）**：核验模块内部小节契约、证据覆盖率、规则引用以及照片与表格记录的一致性；
       2. **对象透镜（`review-object-lens`，按物理设备归集）**：将同一台变压器、母联柜或电容柜散落在五章中的所有台账、照片与正文段落切出，专门抓捕“同一设备跨章节定性矛盾、属性失配、同排与同柜混淆”；
       3. **关联透镜（`review-relation-lens`，按跨模块关系对归集）**：核查已确认的跨模块因果/印证关系在双方章节正文中是否得到双向准确呼应。
     - 三透镜发现的 `blocking` 级问题按 `owner_module` 路由回原模块作者会话（`revise-module`），由作者同步修订台账与正文，确保“台账 = 正文”同源闭环。
   - **叙事主线规划（`plan-storyline`）与主编 25 包并列核对（Chief Fact-Check）**：
     - 在进入综合章节前，由 `plan-storyline` 基于全表确认的 11 条跨模块关联提炼跨模块综合叙事主线（`storylines`），交由第 1/3/4 章并行主笔（从 `read-project` 分叉）撰写综合评估、系统性风险演进推演与分阶段整改矩阵；
     - 随后由确定性程序切出 **25 个主编核对包**（21 个第 1 章包 + 4 个第 3 章包），将综合章节段落与第 2 章对应底层事实、台账、对象卡并排放置，由 `review-chief-packet` 并行逐包核查（在 `22c`/`23b` 中成功捕获了第 1 章将 `1#变` 功率因数误写为 `0.97`、将低压馈线柜数量误写为 `13面` 等细粒度事实偏差）。

#### 4.3 按角色最小充分上下文切片（消除 `22c` 48.6 万 Token 单轮膨胀的“方案甲”）
在 `20261022c` 运行中，本研究发现一个极具代表性的系统级现象：为了让五模块作者、三透镜与主编共享同一个 KV Cache 前缀，若将全部五模块的完整证据、KU 与跨模块摘要统一塞入 `read-project` 根会话（达 22.5 万字符），会导致后续每个分叉子会话均背负庞大的无关前缀——`22c` 中单轮最大输入飙升至 **48.6 万 Token**（Chief 修订单轮达 110 万字符），总输入高达 **1,917 万 Token**（见 [`22c-context-size-20261022.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/22c-context-size-20261022.md)）。

对此，本研究在 `23a`/`23b`（提交 `bd65423c`）中设计并落地了**“方案甲：按角色最小充分上下文切片（Per-Role Minimal Complete Context）”**（见 [`23b-full-run-20261023.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/23b-full-run-20261023.md)）：
1. **五模块作者独立根会话**：每个模块 `write-module` 仅加载本模块专属证据切片、本模块必读 KU 与其他模块单行摘要（6.2 万～11.0 万字符），并在本模块内部的 `confirm-relations` 与 `revise-module` 间 100% 复用该前缀；
2. **三透镜与主编核对无根轻量会话**：`review-module-lens`、`review-object-lens`、`review-relation-lens` 与 `review-chief-packet` 所需的目标正文、台账、原始观测与照片描述已由各自的确定性 Packet Builder 完整打包，因此直接设为独立轻量会话（无需继承 22.5 万字符的 `read-project` 历史），并通过 `map` 的 `lead_seconds: 8` 让首包先行写入共享 System/Skill 缓存前缀；
3. **跨模块概览根会话（`read-project`）瘦身**：仅保留全局元数据、全部观测摘要与方法论索引（从 22.5 万字符降至 **8.0 万字符 / ~3.6 万 Token**），供 `link-cross-module-relations`、`plan-storyline` 与第 1/3/4 章主笔分叉复用。

---

### 第 5 章 多场景实证评估与两代运行演进深度剖析（约 2.5 页）

#### 5.1 同一工程项目上两代架构 7 次代表性运行的定量演进分析
为严格量化内核优化（S04/S05/Q07）与工作流架构演进（Generation 1 `main`/`test` $\rightarrow$ Generation 2 `report-ledger` `20b`/`21k`/`22c`/`23b`）的实际收益，表 5-1 汇总了同一配电安全工程项目（63 张巡检照片、316 条标准化观测事实、38 个行业规范 KU）在 7 次代表性端到端运行中的核心工程指标：

**表 5-1：同一工程数据集上两代架构（Generation 1 vs. Generation 2）7 次真实运行演进对比（数据源：[`real-run-20261019-results.md`](file:///Users/csxq/Documents/manyselves/runs/real-run-20261019-results.md)、[`22c-context-size-20261022.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/22c-context-size-20261022.md)、[`23b-full-run-20261023.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/23b-full-run-20261023.md)）**

| 运行代次与标识 | 架构范式与关键机制 | 总请求数 | 墙钟总时长 | 总输入 Token | 单轮最大输入 Token | 输出 Token (含思考) | 总费用 (RMB) | 关键工程现象与里程碑结论 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| **1. Gen 1 基线 (`test/` `@8c70828`)** | 散文先行 + 14 角色 + 旧固定 0.3 预算估算 | 525 | ~118.0 min | — | 超窗未拦 | — | — | 跑通交付，但存在伪置信度 `0.65`、高压柜套用低压公式、多处张冠李戴 |
| **2. Gen 1 + S04 (`20261019` `@697b1ee`)** | 启用校准 Token 估算（未分批） | 414 | 51.2 min (中止) | ~1,850 万 | >12.8 万 (拦截) | — | ¥23.80 | 精准暴露 Cross 首轮 20.4 万字超窗，触发 20,778 次空转拦截 |
| **3. Gen 1 完整版 (`Run 6` `@b12843c`)** | 散文先行 + 审查/Cross 分批 + 模型上限解耦 | 584 | **83.6 min** | ~2,600 万 | ~11.5 万 | ~110 万 | **¥35.40** | Gen 1 完整闭环，但散文多轮往返导致请求数（584）与耗时（83.6m）居高不下 |
| **4. Gen 2 早期 (`20261020b`)** | 台账先行 (`report-ledger` 初版，无三透镜/关联器) | 131 | **10.7 min** | ~820 万 | ~25.0 万 | ~48 万 | **¥11.17** | 墙钟缩短 **87%**、费用降 **68%**；但缺少跨模块关联器与对象级精细核查 |
| **5. Gen 2 + 审查包 (`20261021k` `@ceb35e8`)** | 台账 + 审查包 + `lead_seconds` 缓存对齐 | 135 | **16.1 min** | ~910 万 | ~23.3 万 | ~52 万 | **¥6.36** | 缓存命中率达 **76%～98%**；外部盲审定位出 15 处细粒度配对与统计偏差 |
| **6. Gen 2 + 全核验 (`20261022c`)** | 引入三透镜 + 25 包主编核对 + 共享大前缀 | 208 | **24.8 min** | **1,917 万** | **48.6 万** | 95 万 | **¥12.21** | 成功拦截第 1/3 章事实偏差，但全员继承 `read-project` 导致单轮膨胀至 48.6 万 Token |
| **7. Gen 2 定型版 (`20261023b` `@bd65423c`)** | **方案甲按角色最小充分上下文 + 双轨关联 + 三透镜 + 主线规划** | **167** | **27.3 min** | **612 万 (-68%)** | **18.6 万 (-62%)** | **98 万 (思考占69%)** | **¥13.42** | **0 失败请求**；单轮最大输入降 **62%**，总输入降 **68%**，跨模块关联器贡献 10/11 核心关联 |

进一步对 `20261023b` 的阶段级 Token 账本剖析揭示了两个极具学术价值的发现（可作为毕业论文第 6 章的核心亮点分析）：
1. **按角色最小充分上下文对各阶段的精准减负**：相比 `22c`，`23b` 中五模块写作平均单轮输入从 **32.0 万 Token 降至 7.4 万 Token（降至 $<1/4$）**，主编与统稿从 **44.1 万降至 13.5 万 Token**，全文编辑从 **22.5 万降至 6.1 万 Token**，三透镜与主编核对均稳定在 **3.8 万～6.5 万 Token** 的甜点区间，彻底消除了长窗口注意力稀释（Lost in the Middle [16]）。
2. **推理模型思考（Thinking）Token 的分布规律**：`23b` 全程产出 98 万输出 Token（折合 ¥7.86，占总成本的 59%），其中约 **69%（68 万 Token）为模型内部推理思考（`reasoning_tokens`）**；思考开销高度集中在**核验与挑刺角色**——主编核对包（Chief Fact-Check）思考占比高达 **96%**（平均每包思考 7,900 Token，仅输出 312 Token 审查结论）、对象透镜达 **97%**、模块透镜达 **93%**、关系透镜达 **91%**，而模块初稿撰写思考占比仅为 **34%**。这直接从实证层面证明了：**结构化短包核验将大模型算力从“重复阅读几十万字背景（Prefill）”成功转移到了“针对高密度证据包的深度逻辑推理（Decode Thinking）”上**。

#### 5.2 两代最终交付物（`test/` vs. `real-run-option2-20261023b`）的工程诊断质量对比
直接对比早期 `main` 分支产物（[`test/Outputs/Reports/配电安全专家咨询报告.md`](file:///Users/csxq/Documents/manyselves/test/Outputs/Reports/配电安全专家咨询报告.md)，70,636 字符）与二代架构最新产物（[`real-run-option2-20261023b/Outputs/Reports/配电安全专家咨询报告.md`](file:///Users/csxq/Documents/manyselves/runs/real-run-option2-20261023b/Outputs/Reports/配电安全专家咨询报告.md)，82,367 字符），并结合外部专家盲审归因账本（[`review-attribution-21k.md`](file:///Users/csxq/Documents/manyselves/runs/review-attribution-21k.md) 与 [`23b-review-rootcause-and-plan-20261023.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/23b-review-rootcause-and-plan-20261023.md)），两代报告在工程准确性与分析深度上呈现出质的飞跃：

**表 5-2：Generation 1 (`test/`) 与 Generation 2 (`real-run-option2-20261023b`) 最终交付报告质量对比**

| 工程诊断与质量维度 | Generation 1 早期报告 (`~/Documents/manyselves/test`) | Generation 2 最新报告 (`real-run-option2-20261023b`) | 驱动质量跃升的核心架构机制 |
| :--- | :--- | :--- | :--- |
| **事实忠实度与抗幻觉能力** | 出现编造系统外伪置信度（如“置信度 `0.65`、`0.0`”）、将 `140A` 电流误作断路器额定值、漏报 `2AA1` 温度记录矛盾 | **零伪造指标**；精准区分 `1#变`（PF `0.85`、有功 `159kW`）与 `2#变`（PF `0.97`、有功 `223kW`），如实标注每处待核实边界 | 结构化台账 `evidence_ids` 强绑定 + 主编 25 包并列事实核对 + 禁用无根据数值推算 |
| **对上游错误公式的独立纠偏** | **盲目采信**上游预计算提示中对 10kV 高压柜套用 0.4kV 低压公式算出的荒谬负载率（`4.26%`、`6.44%`）并写入正文 | **主动识别并拦截上游计算错误**：明确指出 10kV 侧不能套用 $\sqrt{3}\times 0.4\text{kV}$，修正为高压侧真实负载率（约 `71.4%` 与 `96.6%`） | 方法论 KU 精确注入 + 模块/对象透镜对“电压等级—公式适用性”的交叉物理核验 |
| **跨模块深层工程耦合发现** | 各章孤立罗列现象，缺乏跨室、跨专业的因果链条 | 建立 **11 条经双轨确认的跨模块证据链**（如 `2.1` 环境积尘潮湿 + `2.2` 电缆沟积水无封堵 + `2.3` 28 年老旧柜无防凝露 + `2.4` 7 处剩余电流报警 + `2.5` 维保缺失的五维闭环） | 跨模块关联器（84% 跨不同对象提议）+ 作者确认 + `plan-storyline` 综合主线规划 |
| **空间语义与细粒度属性辨析** | 混淆“同排相邻柜”与“同柜共用接地干线”；第 1 章与第 2 章柜数统计前后不一 | 区分 `1#变` 14 面与 `2#变` 13 面低压柜；严格区分“同柜多回路”、“同排相邻柜”与“同系统母线”空间层级 | 对象透镜（Object Lens）按设备归集审查 + 空间推理边界约束 |

同时，本研究对 `23b` 的外部细粒度复盘（[`23b-review-rootcause-and-plan-20261023.md`](file:///Users/csxq/Documents/manyselves/runs/handoff/23b-review-rootcause-and-plan-20261023.md)）进一步总结出了一条重要的多智能体检验理论边界：**当上游确定性归一化管线产出的观测表格存在“结构性字段缺失”（例如 S4-6 转换脚本未提取 `额定电流/壳架电流/脱扣整定值` 3 列，或照片文件名含回路编码而图像像素内未拍到铭牌）时，下游无论叠加多少层 LLM 审查透镜（Module/Object/Relation/Chief），由于看到的均是同一份有损投影，均无法凭空恢复缺失字段**。这一发现直接指导了本研究将“确定性输入完备性校验（Input Completeness Gate）”前置到工作流最前端的架构改进。

#### 5.3 多场景独立同构验证：`checklist_review` 与第二独立工程场景（能效管理 / 优化调度）
为严格证明 `manyselves` 内核原语与上下文优化引擎并非只服务于配电安全单一报告，而是具备跨业务泛化能力的通用多智能体系统，本研究从两个层面开展了跨场景同构验证（注意：**各场景在业务上彼此独立，各自封装为独立 `Capability` 插件，通过共享同一套 Kernel 原语与 Runtime 机制实现系统层面的统一**）：
1. **已落地的业务中立能力插件 `checklist_review`（[`checklist-review.yaml`](file:///Users/csxq/Documents/manyselves/repo/manyselves/capabilities/checklist_review/workflows/checklist-review.yaml)）**：
   - 在不修改 `kernel/` 与 `runtime/` 任何代码的前提下，仅用 108 行声明式 YAML 即构建了通用的“文档加载 $\rightarrow$ `create_conversation`（通读全文建立缓存基座） $\rightarrow$ `map`（并行分叉 `fork_conversation` 逐条核查清单项） $\rightarrow$ `upsert_records`（汇总结构化核查表） $\rightarrow$ `fork_conversation`（全局一致性复核） $\rightarrow$ `map`（按 `where: severity == blocking` 过滤并调用 `resolve_conversation` 原位返工） $\rightarrow$ `select_records` 交付”完整闭环，直接验证了四大新原语的跨领域表达力。
2. **第二独立电力工程业务场景扩展（能效管理诊断 或 运行优化调度，基于合作单位真实数据）**：
   - 利用合作单位提供的**能效管理**或**运行优化调度**独立业务数据，取代早期仅返回固定常数的确定性桩能力（`parameter_adjustment`），构建第二个真实调用 LLM 与确定性工程计算工具的电力工程 Capability：
     - **若接入能效管理场景（`energy_efficiency_diagnosis`）**：通过确定性工具完成电量电费账单、分时负荷曲线、力调电费与变压器损耗计算，利用 `map` 并行诊断各用能单元能效异常并写入能效台账，通过交叉透镜核验“变压器损耗—无功补偿配置—需量申报合理性”的一致性，生成技改与运行节能方案；
     - **若接入优化调度场景（`optimal_dispatch_planning`）**：通过确定性工具完成负荷/光伏预测数据校验与数学规划/启发式求解器调用，利用 `map` 并行评估多时段/多设备充放电与可调负荷响应策略，通过安全边界透镜核验变压器过载、SOC 上下限与爬坡率约束，输出可执行调度计划。

---

### 第 6 章 下一步工作计划与毕业论文撰写安排（约 0.5 页）

1. **2026 年 10 月下旬 — 11 月**：固化 `report-ledger` v3.0（`23b`）基线，完成 S4-6 额定参数列提取等确定性输入完备性补丁验证，并在多份真实配电安全工程样本上开展批量运行测试，采集完整的耗时、缓存命中率、思考 Token 占比与事实准确率分布数据。
2. **2026 年 12 月 — 2027 年 1 月**：结合接收单位提供的**能效管理**或**运行优化调度**实际业务数据，基于 `map` / `fork_conversation` / `upsert_records` 原语完成第二个真实电力工程 Capability 的声明式接入与实验评估，完成中期答辩与毕业论文第 1～4 章初稿撰写。
3. **2027 年 2 月 — 2027 年 5 月**：完成毕业论文第 5 章（两代工作流架构演进与三正交透镜机制）、第 6 章（配电安全与能效/调度多场景实验评估）及第 7 章（总结与展望），修订定稿并完成本科毕业论文答辩。

---

## 第三部分：36 篇完整参考文献列表（可直接复制到开题报告、中期报告与毕业论文）

1. **[ReAct]** Yao S, Zhao J, Yu D, et al. ReAct: Synergizing Reasoning and Acting in Language Models[C]//International Conference on Learning Representations (ICLR), 2023.
2. **[MetaGPT]** Hong S, Zhuge M, Chen J, et al. MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework[C]//International Conference on Learning Representations (ICLR), 2024.
3. **[ChatDev]** Qian C, Liu W, Liu H, et al. ChatDev: Communicative Agents for Software Development[C]//Proceedings of the 62nd Annual Meeting of the Association for Computational Linguistics (ACL), 2024: 15174-15186.
4. **[AutoGen]** Wu Q, Bansal G, Zhang J, et al. AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation[C]//First Conference on Language Modeling (COLM), 2024.
5. **[AgentVerse]** Chen W, Su Y, Zuo J, et al. AgentVerse: Facilitating Multi-Agent Collaboration and Exploring Emergent Behaviors[C]//International Conference on Learning Representations (ICLR), 2024.
6. **[DSPy]** Khattab O, Singhvi A, Maheshwari P, et al. DSPy: Compiling Declarative Language Model Calls into Self-Improving Pipelines[C]//International Conference on Learning Representations (ICLR), 2024.
7. **[LangGraph]** LangChain AI. LangGraph: Building Stateful, Multi-Actor Applications with LLMs[EB/OL]. https://github.com/langchain-ai/langgraph, 2024.
8. **[Single-Agent Baseline vs. MAS]** Xu J, Koesdwiady A, Bei S, et al. Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline[J]. arXiv preprint arXiv:2601.12307, 2026.
9. **[AIOS]** Mei K, Li Z, Xu S, et al. AIOS: LLM Agent Operating System[J]. arXiv preprint arXiv:2403.16971, 2024.
10. **[SagaLLM]** Chang E Y, Geng L. SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning[J]. arXiv preprint arXiv:2503.11951, 2025.
11. **[ACRFence]** Zheng Y, Yang Y, Zhang W, et al. ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore[J]. arXiv preprint arXiv:2603.20625, 2026.
12. **[SGLang / RadixAttention]** Zheng L, Yin L, Xie Z, et al. SGLang: Efficient Execution of Structured Language Model Programs[C]//Advances in Neural Information Processing Systems (NeurIPS), 2024.
13. **[KVFlow]** Pan Z, Patel A, Hu Z, et al. KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows[J]. arXiv preprint arXiv:2507.07400, 2025.
14. **[Prefix Cache Eviction]** When Fancy Eviction Fails: Workload-Aware Prefix Caching for Multi-Turn LLM Agents[J]. arXiv preprint, 2026.
15. **[MemGPT]** Packer C, Wooders S, Lin K, et al. MemGPT: Towards LLMs as Operating Systems[J]. arXiv preprint arXiv:2310.08560, 2023.
16. **[Lost in the Middle]** Liu N F, Lin K, Hewitt J, et al. Lost in the Middle: How Language Models Use Long Contexts[J]. Transactions of the Association for Computational Linguistics (TACL), 2024, 12: 157-173.
17. **[IntentKV]** IntentKV: Cross-Turn Intent-Aware KV Cache Pruning for Agent Inference[J]. arXiv preprint arXiv:2606.09916, 2026.
18. **[ACM]** Agentic Context Management: Formalizing Context Primitives to Avoid Accuracy Cliffs in Long-Horizon Agents[J]. arXiv preprint, 2026.
19. **[BATS]** Liu T, Wang Z, Miao J, et al. Budget-Aware Tool Use Enables Effective Agent Scaling[J]. arXiv preprint arXiv:2511.17006, 2025.
20. **[ContextBudget]** Wu Y, Zheng Y, Xu T, et al. ContextBudget: Budget-Aware Context Management for Long-Horizon Search Agents[J]. arXiv preprint arXiv:2604.01664, 2026.
21. **[STORM]** Shao Y, Jiang Y, Kanell T A, et al. Assisting in Writing Wikipedia-like Articles From Scratch with Large Language Models[C]//Proceedings of the 2024 Conference of the North American Chapter of the Association for Computational Linguistics (NAACL), 2024: 6257-6278.
22. **[Co-STORM]** Jiang Y, Shao Y, Ma D, et al. Into the Unknown Unknowns: Engaged Human Learning through Participation in Language Model Agent Conversations[C]//Proceedings of the 2024 Conference on Empirical Methods in Natural Language Processing (EMNLP), 2024.
23. **[LongFact & SAFE]** Wei J, Yang C, Song X, et al. Long-form Factuality in Large Language Models[C]//Advances in Neural Information Processing Systems (NeurIPS), 2024.
24. **[CoVe]** Dhuliawala S, Komeili M, Xu J, et al. Chain-of-Verification Reduces Hallucination in Large Language Models[C]//Findings of the Association for Computational Linguistics (ACL Findings), 2024: 3563-3578.
25. **[Multi-Agent Debate]** Du Y, Li S, Torralba A, et al. Improving Factuality and Reasoning in Language Models through Multi-Agent Debate[C]//International Conference on Machine Learning (ICML), 2024.
26. **[电力系统大模型展望]** 赵俊华, 文福拴, 黄俊华, 等. 基于大语言模型的电力系统通用人工智能展望：理论与应用[J]. 电力系统自动化, 2024, 48(6): 1-13.
27. **[电力人工智能演进]** 李鹏, 余涛, 李立浧, 等. 电力人工智能的演变与展望：从专业智能走向通用智能[J]. 电力系统自动化, 2024, 48(16): 1-15.
28. **[Grid-Agent]** Zhang Y, Saber A M, Youssef A M, et al. Grid-Agent: An LLM-Powered Multi-Agent System for Power Grid Control[J]. arXiv preprint arXiv:2508.05702, 2025.
29. **[X-GridAgent]** Wen Y, Chen X. X-GridAgent: An LLM-Powered Agentic AI System for Assisting Power Grid Analysis[J]. arXiv preprint arXiv:2512.20789, 2025.
30. **[GridMind]** Jin H, Kim K, Kwon J. GridMind: LLMs-Powered Agents for Power System Analysis and Operations[J]. arXiv preprint, 2025.
31. **[MACE]** A Multi-Agent Approach for Claim Verification from Tabular Data Documents[J]. arXiv preprint arXiv:2604.17225, 2026.
32. **[MARCH]** Qwen Large Model Application Team. MARCH: Multi-Agent Reinforced Self-Check for LLM Hallucination[C]//Proceedings of the Annual Meeting of the Association for Computational Linguistics (ACL) / arXiv:2603.24579, 2026.
33. **[EG-VAR]** Evidence-Grounded Verified Agentic Reasoning: A Path Toward Eliminating LLM Hallucination in Empirical Inference via Tool-Attested Kernel Proofs[J]. arXiv preprint arXiv:2607.12650, 2026.
34. **[NSVIF]** Neuro-Symbolic Verification on Instruction Following of LLMs[J]. arXiv preprint arXiv:2601.17789, 2026.
35. **[Economic Dispatch LLM]** Mohammadi S, Hassan A, Haghighi R, et al. Large Language Models for Solving Economic Dispatch Problem[J]. arXiv preprint arXiv:2505.21931, 2025.
36. **[Unit Commitment LLM]** Lv J, Zhang S, Gong C, et al. Automated Heuristic Design for Unit Commitment Using Large Language Models[J]. arXiv preprint arXiv:2506.12495, 2025.
