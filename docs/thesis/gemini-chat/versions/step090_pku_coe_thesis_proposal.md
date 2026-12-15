# 北京大学工学院本科生毕业论文开题审核表（宽口径通用版 · 不绑定具体业务场景）

> [!IMPORTANT]
> **核心原则（为什么开题不能绑死题目和具体数据情况）**：
> 1. **留足容错与调整空间**：开题一旦把“配电诊断”或“能效调度”写死在题目和考核指标里，后续哪怕某类数据没到位或想换场景，都会面临“文不对题”或重新走教务改题流程的麻烦。
> 2. **回归系统本质**：`manyselves` 的核心价值本来就是**业务无关的声明式多智能体运行时、上下文预算/缓存控制与跨阶段核验机制**。具体用配电安全、能效管理还是优化调度，都只是第 5/6 章用来跑数据的**典型验证案例（Case Study / Workload）**，在开题表中只需用**“如设备巡检诊断、能效分析或优化调度等复杂工程任务”**作为举例即可，进可攻、退可守。

---

## 一、宽口径推荐题目（不带任何具体行业/业务名词）

- **首选（最稳妥、口径最宽）**：**《面向复杂任务的声明式多智能体运行时设计与实现》**
- **备选 1（突出系统优化点）**：**《声明式多智能体工作流运行时及上下文优化机制研究》**
- **备选 2（突出可靠性与核验）**：**《可恢复的声明式多智能体协同运行时设计与实现》**

*(注：以上题目无论你最终只用现有报告样例、补充更多巡检样本，还是加入能效/调度工具，全都 100% 切题，无需改题。)*

---

## 二、《开题审核表》各栏通用填充文字（可直接复制）

### 【选题背景】（包括但不限于选题意义、国内外研究历史和现状、存在问题、参考文献等）

**1. 选题意义**
随着大语言模型（LLM）推理与工具调用能力的增强，智能体（Agent）应用正从单轮对话向面向长程复杂任务的多智能体协同系统（Multi-Agent Systems, MAS）演进。在实际工程与专业分析任务中，系统往往需要协调多个具备不同职责与工具权限的智能体，完成“多源信息解析—工具计算—多角色协同生成—交叉审查—成果交付”的长链路闭环。构建一套与具体业务逻辑解耦、支持声明式工作流编译、具备上下文预算与缓存优化能力且支持细粒度断点恢复的通用多智能体运行时（Runtime），对于降低复杂智能体应用的开发维护成本、提升长程执行的可靠性与计算效率具有重要的理论价值与工程意义。

**2. 国内外研究历史和现状**
近年来，国内外学者围绕多智能体协作架构、工作流运行时及长上下文管理展开了广泛研究：
（1）**多智能体角色分工与协同范式**：Hong 等提出 MetaGPT [1]，将标准化操作流程（SOP）编码至多智能体协作管线；Qian 等提出 ChatDev [2]，通过阶段化角色交互完成复杂任务；Wu 等提出的 AutoGen [3] 与 Shao 等提出的 STORM [4] 分别探索了多智能体工具调用与多视角长文协同生成。近期 Xu 等（2026）[5] 探讨了多智能体工作流相对于强单智能体基线（Single-Agent Baseline）的效率边界，指出当任务规模未超出单会话记忆容量时，单智能体可避免跨会话缓存失效，但在多源海量信息场景下仍需有效的并行分治与状态同步机制。
（2）**声明式工作流编译与故障恢复机制**：工业界推出了 LangGraph [6] 与 Microsoft Agent Framework 等基于图状态机的编排框架；学术界方面，Khattab 等提出声明式语言模型编译框架 DSPy [7]，Mei 等提出大模型智能体操作系统内核 AIOS [8]；Chang 等提出 SagaLLM（2025）[9]，引入事务补偿与独立验证层解决长程多智能体规划中的上下文丢失与自校验盲区；Zheng 等在 ACRFence（2026）[10] 中指出了智能体检查点恢复（Checkpoint-Restore）若缺乏副作用隔离易导致外部工具重复执行的风险。
（3）**多轮工具调用中的前缀缓存（Prefix Caching）与上下文预算管理**：针对长轨迹交互中的 Token 膨胀问题，Packer 等提出 MemGPT [11] 分层管理工作记忆；Zheng 等提出 SGLang/RadixAttention [12]，Pan 等提出 KVFlow（2025）[13]，利用键值缓存（KV Cache）前缀复用降低多智能体工作流推理延迟；Liu 等提出 BATS（2025）[14] 与 Wu 等提出 ContextBudget（2026）[15]，探索了显式预算约束下的工具调用与上下文动态组装策略。

**3. 存在问题**
现有多智能体框架在面对长程、多阶段、多源数据的复杂任务时，仍存在三方面共性问题：
（1）**控制流与业务代码耦合及恢复粒度粗**：现有系统多将协作拓扑与重试逻辑硬编码于宿主语言中，缺乏编译期静态契约校验；且传统节点级 Checkpoint 重放在任务中断或等待外部输入恢复时，易导致已完成的并行分支或工具副作用重复执行。
（2）**动态状态注入破坏前缀缓存且混合上下文预算失准**：多轮工具调用中，现有框架常将实时变化的任务草稿/状态置于提示词前部，直接截断底层模型的前缀缓存复用链；同时针对中英混合文本、结构化数据与工具 Schema 的粗略 Token 估算易引发超窗失败或过早触发摘要压缩。
（3）**跨智能体全量审查导致上下文膨胀与信息遗漏**：在“生成—审查—修订—汇总”长链路中，各角色重复推导或通读全量中间产物易超出上下文窗口限制，缺乏轻量化的跨阶段证据追踪与有界分批审查机制。

**4. 参考文献**
[1] Hong S, Zhuge M, Chen J, et al. MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework[C]//ICLR, 2024.
[2] Qian C, Liu W, Liu H, et al. ChatDev: Communicative Agents for Software Development[C]//ACL, 2024: 15174-15186.
[3] Wu Q, Bansal G, Zhang J, et al. AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation[C]//COLM, 2024.
[4] Shao Y, Jiang Y, Kanell T A, et al. Assisting in Writing Wikipedia-like Articles From Scratch with Large Language Models (STORM)[C]//NAACL, 2024: 6257-6278.
[5] Xu J, Koesdwiady A, Bei S, et al. Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline[J]. arXiv:2601.12307, 2026.
[6] LangChain AI. LangGraph: Building Stateful, Multi-Actor Applications with LLMs[EB/OL]. https://github.com/langchain-ai/langgraph, 2024.
[7] Khattab O, Singhvi A, Maheshwari P, et al. DSPy: Compiling Declarative Language Model Calls into Self-Improving Pipelines[C]//ICLR, 2024.
[8] Mei K, Li Z, Xu S, et al. AIOS: LLM Agent Operating System[J]. arXiv:2403.16971, 2024.
[9] Chang E Y, Geng L. SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning[J]. arXiv:2503.11951, 2025.
[10] Zheng Y, Yang Y, Zhang W, et al. ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore[J]. arXiv:2603.20625, 2026.
[11] Packer C, Wooders S, Lin K, et al. MemGPT: Towards LLMs as Operating Systems[J]. arXiv:2310.08560, 2023.
[12] Zheng L, Yin L, Xie Z, et al. SGLang: Efficient Execution of Structured Language Model Programs[C]//NeurIPS, 2024.
[13] Pan Z, Patel A, Hu Z, et al. KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows[J]. arXiv:2507.07400, 2025.
[14] Liu T, Wang Z, Miao J, et al. Budget-Aware Tool Use Enables Effective Agent Scaling (BATS)[J]. arXiv:2511.17006, 2025.
[15] Wu Y, Zheng Y, Xu T, et al. ContextBudget: Budget-Aware Context Management for Long-Horizon Search Agents[J]. arXiv:2604.01664, 2026.

---

### 【研究内容】（包括但不限于预期研究目标、研究内容要点等）

**1. 预期研究目标**
本研究旨在设计并实现一套文件定义驱动、可恢复、与特定业务领域解耦的多智能体应用运行时系统，提出面向上下文预算与前缀缓存感知的请求构造机制以及基于共享台账的有界协同审查方法，并在典型复杂工程分析与报告生成等实际场景数据上验证系统的通用性、执行效率与可靠性。

**2. 研究内容要点**
（1）**声明式工作流编译器与无状态内核设计**：将智能体身份、任务契约、工具定义及控制流（顺序、条件、`for_each` 迭代、Parallel/Join 并行屏障、子工作流）抽象为声明式文件定义；构建编译期静态校验器生成冻结执行计划（`ResolvedPlan`），并设计纯函数状态转换内核 `Plan + State + Event → New State + Effects`。
（2）**细粒度故障恢复与插件化能力（Capability）解耦机制**：设计通用执行宿主与会话管理服务，支持原会话内结构化 Schema 校验纠偏、超长输出续写、已完成工具结果复用、并行分支协同取消传播及同一次运行的断点续跑（Same-run Recovery）；通过标准端口协议实现运行时内核与上层领域插件的解耦。
（3）**面向上下文预算与前缀缓存感知的请求优化机制**：建立适应中英混合文本、结构化数据及工具 Schema 的多类别字符与空白合并 Token 预算估算模型；将智能体多轮请求序列重排为“稳定系统前缀 → 只追加对话历史（含滚动缓存断点） → 尾部可变任务状态”，并设计参考知识单元按小节最长前缀优雅退让的内联组装策略。
（4）**跨智能体协同核验机制与实际工程场景验证**：设计紧凑判断交接协议、共享证据台账与按卷宗/批次的有界分批审查机制；结合典型复杂工程应用案例（如设备安全巡检诊断、能效分析或优化调度等实际业务场景）开展不同协同拓扑（并行分治 vs. 单主笔串行）的关键路径建模与系统性能评估。

---

### 【研究方法】（包括但不限于拟采取的研究方法、技术路线图、可行性分析等）

**1. 拟采取的研究方法**
（1）**分层解耦与契约驱动设计法**：采用 `Kernel`（纯状态机与抽象端口）$\leftarrow$ `Runtime`（通用智能体循环、上下文预算缓存与恢复）$\leftarrow$ `Capability`（领域工作流定义与确定性工具实现）$\leftarrow$ `Application/WebAPI` 四层单向依赖架构，通过自动化架构契约测试保障通用层与业务层隔离。
（2）**关键路径图分析与工作量回归建模法**：基于声明式工作流图构建关键路径分析器，结合运行用量账本（Usage Ledger）对请求耗时与 Token 消耗进行回归建模，定量对比不同多智能体组织拓扑的墙钟耗时下限与单会话工作记忆负载。
（3）**离线基准重放与真实案例实测结合法**：利用归档运行轨迹与多种主流模型分词器构建零外部调用开销的离线评测集开展消融实验，并结合实际工程业务样例进行端到端运行测试。

**2. 技术路线图**
`声明式文件定义 (YAML/Markdown/Schema)` $\rightarrow$ `Workflow Compiler 静态校验与冻结 ResolvedPlan` $\rightarrow$ `无状态 Kernel 纯函数状态转换` $\rightarrow$ `通用 Runtime 调度执行（多类别预算校准 + 稳定前缀/滚动断点缓存重排 + 知识前缀退让内联 + 原位纠偏与断点恢复）` $\rightarrow$ `领域 Capability 插件接入与有界分批协同核验` $\rightarrow$ `离线消融实验与实际工程样例端到端评估`。

**3. 可行性分析**
（1）**前期系统与实验基础完备**：目前已独立完成无状态内核、声明式工作流编译器、通用运行时、Web 交互界面及离线基准评测脚本的开发（核心与架构回归测试逾 800 项通过），前期离线实验已验证了预算估算校准、前缀缓存重排及紧凑交接协议的有效性。
（2）**测试场景与数据支撑充足**：系统已具备完整的复杂工程报告生成与核验应用链路，且后续可获得更多实际工程场景（如配电安全巡检、能效分析或优化调度等）的真实样本数据支持，能够充分保障系统功能验证与多维度性能评估的顺利开展。

---

### 【工作计划】（含论文具体写作安排，例如：中期前预计完成1,2,3....）

- **2026 年 10 月 — 2026 年 11 月**：完成国内外文献调研与开题报告撰写；完善基于模型声明能力的上下文预算控制与有界分批审查机制。
- **2026 年 12 月 — 2027 年 1 月（中期前预计完成 1、2、3）**：
  1. 冻结声明式工作流编译器、无状态内核与细粒度故障恢复机制的实现，完成多 Capability 通用性验证；
  2. 完成上下文预算校准、前缀缓存复用、知识内联退让及多智能体协同拓扑建模等核心基准实验与数据采集；
  3. 完成中期报告及毕业论文第 1～4 章（绪论、相关技术综述、系统总体架构、核心运行时与上下文优化机制）初稿撰写。
- **2027 年 2 月 — 2027 年 3 月**：结合实际工程场景样本数据整理应用案例与端到端评估图表，完成论文第 5～7 章（典型工程场景应用实现、系统测试与性能评估、总结与展望）撰写，形成完整论文初稿。
- **2027 年 4 月 — 2027 年 5 月**：根据指导教师意见修订论文，完成格式校对、查重检测、定稿装订及毕业答辩准备。

---

### 【要求和目标】

1. **系统实现目标**：完成一套架构清晰、业务解耦的声明式多智能体运行时系统，支持复杂控制流编译、跨阶段证据追踪与运行中断后的精确断点恢复，无需修改底层内核即可通过声明式配置适配不同领域任务。
2. **性能与质量指标**：相比优化前基线，混合内容请求的 Token 预算估算误差控制在 5% 以内；多轮工具调用会话的前缀缓存可复用比例提升 15% 以上；跨智能体判断交接的上下文净负担降低 30% 以上，同时保障关键证据与约束的可追溯性。
3. **论文成果目标**：撰写一篇结构完整、实验数据翔实、论证严密的北京大学工学院本科生毕业论文（正文约 3～4 万字），并形成可复现的基准测试集与系统演示实例。
