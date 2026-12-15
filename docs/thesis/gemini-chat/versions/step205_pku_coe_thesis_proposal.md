# 北京大学工学院本科生毕业论文开题审核表（完整定稿版）

> [!NOTE]
> **本版毕业论文核心立意（“三层统合架构 + 两代架构同源 A/B 演进实证”）**：
> 1. **底层（方向 1 · 声明式内核与上下文/缓存引擎）**：提出包含数据并行映射（`map` 含缓存预热 `lead_seconds`）、会话谱系分叉（`fork_conversation`）、声明式键值记录表（`upsert_records` / `select_records`）的无状态纯函数内核 `Plan + State + Event → New State + Effects`，配合分字符类预算校准（S04）、稳定前缀与滚动断点缓存重排（S05）及知识单元最长前缀退让（Q07）。
> 2. **中层（方向 2 · 从“散文优先”到“判断台账中心 + 三切面正交核验”的协同范式演进）**：以早期 `main` 分支（`test/` 散文优先写审架构）与新分支（`report-ledger` v3.0 判断台账中心架构，`real-run-1023b`）在同源工程数据集上的受控对比为主线，提出**确定性算子接地**、**显式证据状态与诚实弃权**、**“跨模块专员 + 作者自连”双轨关联发现**、**“模块/对象/关联”三切面正交核验**与**总编分包事实核对**机制。
> 3. **顶层（方向 3 · 多独立场景同构验证）**：在不修改底层 `Kernel/Runtime` 的前提下，以**配电安全多源证据诊断**（`distribution_reporting`）为重度主实验场景，结合已实现的通用清单审查能力（`checklist_review`）及独立的**能效管理或运行优化调度**场景开展跨场景同构验证。

---

## 一、推荐论文中文题目（宽口径，兼顾运行时底座、协同核验演进与多工程场景）

- **首选题目（最推荐，涵盖系统底座 + 台账核验演进 + 工程定位）**：
  **《面向复杂工程任务的声明式多智能体运行时与协同核验机制研究》**
- **备选题目 A（更突出“判断台账”与“正交核验”核心方法创新）**：
  **《基于判断台账与正交切面核验的声明式多智能体运行时设计与实现》**
- **备选题目 B（最稳妥经典的工科系统题目）**：
  **《面向复杂工程任务的声明式多智能体运行时设计与实现》**

*(注：《开题审核表》与《院外做毕业论文协议书》中的论文题目须保持一字不差。)*

---

## 二、《开题审核表》各栏直接填充文字（严格适配双面打印一页纸）

### 【选题背景】（包括但不限于选题意义、国内外研究历史和现状、存在问题、参考文献等）

**1. 选题意义**
随着大语言模型（LLM）推理与工具调用能力的跃升，智能体（Agent）系统正从单轮对话向面向长程复杂工程任务的多智能体协同系统（Multi-Agent Systems, MAS）演进。在配电安全巡检诊断、工业能效管理、运行优化调度等严肃工程场景中，系统需协同处理多源异构数据（实测台账、时序负荷、现场图像及行业技术规程），完成“多源数据解析—定量核算/求解—跨模块关联推理—多维合规核验—专业报告交付”的完整闭环。然而，传统“先写长散文、再全文通读审查（Prose-First）”的多智能体流水线在长链路工程任务中极易陷入上下文爆炸、计算口径幻觉、缺失条件强行脑补与跨模块证据遗漏等困境。构建一套业务无关的声明式多智能体运行时（Runtime），并在其上探索从“散文直写直审”向“结构化判断台账（Judgment Ledger）中心 + 确定性算子接地 + 多切面正交核验”的协同机制演进，对推动大模型在严肃工程领域的可靠、低成本落地具有重要的理论价值与工程意义。

**2. 国内外研究历史和现状**
近年来，国内外学者围绕多智能体工作流系统、长上下文管理及工程领域可信核验展开了深入研究：
（1）**多智能体工作流编译、恢复与拓扑效率边界**：Hong 等提出 MetaGPT [1] 将标准化操作流程（SOP）编码为结构化产出；Shao 等提出 STORM [2] 实现多视角长文生成。在运行时层面，Mei 等提出智能体操作系统内核 AIOS [3]；Chang 等提出 SagaLLM（2025）[4]，引入 Saga 事务与独立验证层解决长程规划中的上下文丢失与自校验盲区；Zheng 等在 ACRFence（2026）[5] 中揭示了检查点（Checkpoint）粗粒度重放导致外部工具副作用重复执行的风险。此外，Xu 等（2026）[6] 探讨了多智能体工作流相对于强单智能体基线的开销边界，但尚未刻画海量工程事实超出单会话工作记忆上限时的并行分治、会话分叉与台账聚合原语。
（2）**多轮工具调用中的前缀缓存（Prefix Caching）与上下文预算控制**：针对长轨迹交互中的 Token 膨胀，Packer 等提出 MemGPT [7] 分层管理工作记忆；Zheng 等提出 SGLang/RadixAttention [8]，Pan 等提出 KVFlow（2025）[9]，利用键值缓存（KV Cache）前缀复用降低多智能体推理延迟；Liu 等提出 BATS（2025）[10] 与 Wu 等提出 ContextBudget（2026）[11]，探索了预算约束下的上下文动态组装以消除粗暴截断引发的“精度断崖”。
（3）**确定性算子接地（Solver-Grounded）与信息不对称多智能体核验**：为克服大模型数值与规则幻觉，2025–2026 年研究呈现出显著的“工具接地与解耦核验”趋势。EG-VAR（2026）[12] 与 NSVIF（2026）[13] 提出任何数值或经验论断必须源自确定性工具证明，对缺失条件须执行结构化的“诚实弃权（Honest Abstention）”；MACE（2026）[14] 将表格文档核验拆分为规划、确定性计算与一致性验证角色；MARCH（ACL 2026）[15] 揭示了大模型直接阅读流畅长文时的自审确认偏误，提出利用“信息不对称（Information Asymmetry）”隔离生成与核验视图。在能源电力工程中，赵俊华等 [16]、李立浧院士团队 [17] 以及 Grid-Agent（2025）[18]、X-GridAgent（2025）[19]、Mohammadi 等（2025）[20] 均强调将多智能体语义编排与确定性工程算子/优化求解器紧耦合。

**3. 存在问题**
现有多智能体框架在面向上述复杂工程分析与决策任务时，仍面临三方面突出瓶颈：
（1）**内核缺乏数据流/会话谱系原语且业务耦合重**：现有声明式工作流多局限于基础控制流（顺序/分支），缺乏内核级的键值记录表操作、集合并发映射（含缓存预热）与会话树分叉（Conversation Forking）原语，导致跨模块台账聚合与断点续跑仍需编写大量领域专属宿主代码 [5]。
（2）**“散文优先”写审范式引发上下文爆炸与事实失真**：各智能体先生成长篇散文再由汇总审查员通读全文，不仅导致单次审查上下文急剧膨胀（易超窗死循环或单次消耗数十万 Token），而且流畅的自然语言会掩盖计算口径未核实、对象数值错配及模板结论过拟合等隐蔽缺陷 [14, 15]。
（3）**按角色裁剪上下文后的“全局跨对象关联丢失”与前缀缓存失效率高**：若为控制上下文规模而仅向各角色下发局部事实，单模块智能体将无法发现跨对象的系统级风险耦合；同时并发启动与动态状态前置极易破坏底层 KV Cache 前缀复用 [9]。

**4. 参考文献**
[1] Hong S, Zhuge M, Chen J, et al. MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework[C]//ICLR, 2024.
[2] Shao Y, Jiang Y, Kanell T A, et al. Assisting in Writing Wikipedia-like Articles From Scratch with Large Language Models (STORM)[C]//NAACL, 2024: 6257-6278.
[3] Mei K, Li Z, Xu S, et al. AIOS: LLM Agent Operating System[J]. arXiv:2403.16971, 2024.
[4] Chang E Y, Geng L. SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning[J]. arXiv:2503.11951, 2025.
[5] Zheng Y, Yang Y, Zhang W, et al. ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore[J]. arXiv:2603.20625, 2026.
[6] Xu J, Koesdwiady A, Bei S, et al. Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline[J]. arXiv:2601.12307, 2026.
[7] Packer C, Wooders S, Lin K, et al. MemGPT: Towards LLMs as Operating Systems[J]. arXiv:2310.08560, 2023.
[8] Zheng L, Yin L, Xie Z, et al. SGLang: Efficient Execution of Structured Language Model Programs[C]//NeurIPS, 2024.
[9] Pan Z, Patel A, Hu Z, et al. KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows[J]. arXiv:2507.07400, 2025.
[10] Liu T, Wang Z, Miao J, et al. Budget-Aware Tool Use Enables Effective Agent Scaling (BATS)[J]. arXiv:2511.17006, 2025.
[11] Wu Y, Zheng Y, Xu T, et al. ContextBudget: Budget-Aware Context Management for Long-Horizon Search Agents[J]. arXiv:2604.01664, 2026.
[12] Evidence-Grounded Verified Agentic Reasoning: A Path Toward Eliminating LLM Hallucination in Empirical Inference via Tool-Attested Kernel Proofs (EG-VAR)[J]. arXiv:2607.12650, 2026.
[13] Neuro-Symbolic Verification on Instruction Following of LLMs (NSVIF)[J]. arXiv:2601.17789, 2026.
[14] A Multi-Agent Approach for Claim Verification from Tabular Data Documents (MACE)[J]. arXiv:2604.17225, 2026.
[15] Qwen Large Model Application Team. MARCH: Multi-Agent Reinforced Self-Check for LLM Hallucination[C]//ACL (arXiv:2603.24579), 2026.
[16] 赵俊华, 文福拴, 黄俊华, 等. 基于大语言模型的电力系统通用人工智能展望：理论与应用[J]. 电力系统自动化, 2024, 48(6): 1-13.
[17] 李鹏, 余涛, 李立浧, 等. 电力人工智能的演变与展望：从专业智能走向通用智能[J]. 电力系统自动化, 2024, 48(16): 1-15.
[18] Zhang Y, Saber A M, Youssef A M, et al. Grid-Agent: An LLM-Powered Multi-Agent System for Power Grid Control[J]. arXiv:2508.05702, 2025.
[19] Wen Y, Chen X. X-GridAgent: An LLM-Powered Agentic AI System for Assisting Power Grid Analysis[J]. arXiv:2512.20789, 2025.
[20] Mohammadi S, Hassan A, Haghighi R, et al. Large Language Models for Solving Economic Dispatch Problem[J]. arXiv:2505.21931, 2025.

---

### 【研究内容】（包括但不限于预期研究目标、研究内容要点等）

**1. 预期研究目标**
本研究旨在设计并独立实现一套声明式、可恢复、业务无关的多智能体运行时系统（Manyselves），完成从一代“散文优先（Prose-First）”架构向二代“判断台账中心（Ledger-First）+ 三切面正交核验”架构的演进与同源数据 A/B 实证对比，在将单次最大上下文与运行成本大幅压降的同时，实现复杂工程计算、跨模块风险关联与长文档成稿的 100% 证据可追溯性。

**2. 研究内容要点**
（1）**具备数据流与会话谱系原语的声明式编译内核与细粒度恢复机制**：在顺序、条件、`for_each`、`parallel/join`、子工作流基础上，向无状态纯函数内核（`Plan + State + Event → New State + Effects`）引入四项核心原语：① `map`（支持谓词过滤、并发上限、`lead_seconds` 前缀缓存预热、单条目容错与 `map_states` 条目级断点续跑）；② `fork_conversation`（内核级会话分叉，子任务无损继承父会话已读上下文前缀）；③ `upsert_records` 与 `select_records`（声明式键值表增删改查与契约校验）；实现原会话 Schema 纠偏、流式损坏工具 JSON 自动重试、未变更程序步骤跳过与协同取消传播。
（2）**面向上下文生命周期与前缀缓存感知的请求优化机制**：建立多类别字符（中文字/数字/字母/符号）与连续空白合并的 Token 预算估算模型（S04），支持模型声明窗口与输出上限；将请求布局重构为“稳定系统与共享前缀 → 只追加对话历史（含滚动断点） → 尾部可变状态”（S05）；提出知识单元（KU）按小节最长前缀优雅退让算法（Q07）与角色最小完备上下文裁剪方案（方案甲），将单次最大输入从 48.6 万 Token 压降至 18.6 万 Token 以下。
（3）**从“散文优先”到“判断台账中心 + 三切面正交核验”的协同机制设计**：剖析早期 `main` 分支散文优先流水线的失效机理，设计二代 `report-ledger` 协同架构：① **确定性算子接地与反过拟合蒸馏**：由程序完成公式/倍率统计（K-编号）、槽位填充（V-编号）及照片目标量复读规划，并通过程序守门从专家样本提炼去实例化的通用角色方法（Skill）；② **“跨模块专员 + 作者自连”双轨关联发现**：在作者僅持局部上下文时，由跨模块专员扫描全局问题行补齐跨对象机理关联（占终版关联 84%）；③ **正交三切面审查与分包事实核对**：通过**模块切面**（核证据与标准支撑）、**对象切面**（核同设备跨模块一致性）、**关联切面**（核跨模块机理与条件）三路并行核验定稿台账，随后规划全局主线、单次成文，并由 **24 包分包事实核对（Fact-Check Packets）** 与确定性成稿检查守门交付。
（4）**两代架构同源 A/B 实证对比与多独立场景同构验证**：基于相同工程数据集对比一代架构（`test/` 与 `real-run-20261019`/Run 6）与二代台账架构（`20b`～`23b`）在耗时、费用、上下文水位、关联质量及 15 类外部盲审缺陷上的表现；并在零内核修改下，通过通用清单核查能力（`checklist_review`）及配电安全、能效管理/优化调度等独立工程场景验证跨领域同构通用性。

---

### 【研究方法】（包括但不限于拟采取的研究方法、技术路线图、可行性分析等）

**1. 拟采取的研究方法**
（1）**分层解耦与纯函数状态机设计法**：严格隔离 `Kernel`（纯状态转换与记录表原语）$\leftarrow$ `Runtime`（AgentLoop、预算缓存、会话分叉与恢复）$\leftarrow$ `Capability`（领域算子、台账契约与声明式工作流），通过架构契约测试保障内核业务无关性。
（2）**信息非对称双轨发现与正交切面验证法**：利用局部作者与全局跨模块专员的视角互补解决“小上下文与全局关联”的矛盾，并将长文耦合审查解耦为模块、对象、关联三个正交台账切面及百字级分包事实核对。
（3）**同源数据集受控 A/B 架构演进与消融实验法**：在完全相同的工程台账、63 张现场照片与知识库上，对一代散文优先架构与二代判断台账架构的多轮迭代（`20b`、`21f/21k`、`22c`、`23a/23b`）进行全量请求账本追踪、输出/思考 Token 拆解与成稿逐节盲审归因。

**2. 技术路线图**
```
【顶层：多独立场景 Capability 同构验证 (方向 3)】
  ├─ 场景 1 (重度主验证)：配电安全多源证据诊断 (distribution_reporting：一代 main/test vs 二代 report-ledger/23b 同源 A/B 对比)
  ├─ 场景 2 (已实现中立验证)：通用文档清单审查 (checklist_review：基于 map + fork_conversation + upsert/select_records)
  └─ 场景 3 (独立工程扩展)：能效管理分析 或 运行优化调度 (确定性核算/求解算子 + 显式弃权台账 + 边界校核)
                                     ▲
【中层：判断台账中心与三切面正交核验层 (方向 2 · report-ledger 核心演进)】
  ├─ 1. 算子接地与结构化判断：表头/照片解析 → 确定性统计与槽位算子 → 模块结构化判断入台账 (judgments.json)
  ├─ 2. 双轨关联与正交核验：[跨模块专员 ∥ 作者自连 ∥ 照片复读 ∥ 对象切面] → [模块切面 ∥ 关联切面] → 台账定稿
  └─ 3. 主线统领与分包核对：全局主线规划 (plan-storyline) → 按小节组一次成文 ∥ 总编撰稿 + 24包分包事实核对 + 程序守门
                                     ▲
【底层：声明式编译内核与上下文/缓存优化运行时 (方向 1 底座)】
  ├─ 内核原语与恢复：WorkflowCompiler → 纯函数 Kernel (含 map / fork_conversation / upsert_records) + 增量跳过续跑
  └─ 上下文生命周期：分字符类预算校准 (S04) + 稳定前缀/滚动断点缓存重排 (S05) + KU 最长前缀退让 (Q07) + 角色最小上下文
```

**3. 可行性分析**
（1）**两代架构代码与真实运行账本已完备**：本人已独立完成全部内核升级、两代报告架构切换（`bd65423c`）及 `checklist_review` 能力包开发；已完整采集早期 `main`（`test/`、Run 6 的 83.6 分钟/584 次请求/¥35.4）与二代台账架构（`20b`～`23b`，其中 `21k` 仅 16.1 分钟/¥6.36，`23b` 将单次最大输入压降 62% 至 18.6 万 Token、总输入压降 68% 至 612 万 Token、27.3 分钟/167 次请求零失败跑通）的全部真实账本与 DOCX 产物。
（2）**逐节对比与盲审归因数据详实**：已完成成稿与专家版 37 个小节的篇幅与论述深度逐节对读（`depth-compare-20261021.md`）、离线预检（`precheck-20261021.md`）及外部盲审 15 类缺陷根因定位，实验数据密度远超本科毕业论文常规要求。

---

### 【工作计划】（含论文具体写作安排，例如：中期前预计完成1,2,3....）

- **2026 年 10 月 — 2026 年 11 月**：完成文献调研与开题审核；完成 `report-ledger` 审查收窄、缓存预热与程序守门微调，整理一代 `main`（`test/`）与二代架构（`20b`～`23b`）的全套对比账本与质量评估表。
- **2026 年 12 月 — 2027 年 1 月（中期前预计完成 1、2、3）**：
  1. 冻结声明式内核原语（`map`、`fork_conversation`、`upsert_records`、`select_records`）、上下文预算/前缀缓存引擎与细粒度增量续跑机制；
  2. 完成“一代散文优先架构 vs. 二代判断台账与三切面正交核验架构”的同源数据 A/B 消融实验分析，并接入更多配电安全样本或能效管理/优化调度独立场景数据进行扩展验证；
  3. 完成中期报告（不少于 10 页）及毕业论文第 1～4 章初稿撰写。
- **2027 年 2 月 — 2027 年 3 月**：完成多样本与跨场景通用性实验评测、绘制全套架构图与关键路径甘特图，撰写论文第 5～7 章（两代架构实现与跨场景验证、实证评估与消融分析、总结与展望），完成全文初稿。
- **2027 年 4 月 — 2027 年 5 月**：根据院内外指导教师意见修改润色，完成查重检测、格式审查、定稿装订与本科毕业答辩准备。

---

### 【要求和目标】

1. **系统与方法目标**：独立实现支持数据并行映射、会话分叉与键值记录表的声明式多智能体运行时系统，建立“判断台账中心 + 确定性算子接地 + 三切面正交核验”方法论，并在零内核修改下支撑配电安全诊断、通用清单核查及能效/调度等独立能力。
2. **性能与质量实证指标**：相比一代散文优先架构，端到端全链路请求次数减少 65% 以上（584 次 $\rightarrow$ 167 次），耗时与运行费用降低 60% 以上（83.6 分钟/¥35.4 $\rightarrow$ 16～27 分钟/¥6.4～¥13.4）；相比全量共享前缀方案，单次最大输入上下文降低 60% 以上（48.6 万 $\rightarrow$ 18.6 万 Token），总输入 Token 降低 65% 以上；全部工程数值、证据状态与跨模块风险链实现 100% 台账可追溯。
3. **论文成果目标**：完成一篇不少于 3 万字、具备扎实系统架构深度与多轮真实运行实证数据的北京大学工学院本科生毕业论文。
