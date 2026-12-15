# 北京大学工学院本科生毕业论文开题审核表（AI 工程与应用迭代优化版）

> [!NOTE]
> **本版毕业论文定位（务实 AI 工程视角：通用运行时底座 + 多 Capability 插件扩展 + 重度 Capability 工程迭代优化）**：
> 1. **系统底座层（声明式工作流运行时与上下文/缓存工程）**：围绕长链路 Agent 应用的工程复用需求，实现解耦的 `kernel + runtime + capabilities` 架构。在内核中提供 `map`（并发映射与 `lead_seconds` 缓存预热）、`fork_conversation`（会话分叉复用前缀）、`upsert_records` / `select_records`（结构化记录表）等基础动作，并在运行时层落地 Token 预算校准（S04）、稳定前缀与滚动断点缓存重排（S05）及知识单元按小节退让组装（Q07）。
> 2. **核心 Capability 迭代优化层（以 `distribution_reporting` 从 `main`/`test` 到 `report-ledger`/`23b` 的两代工程重构为主线）**：如实展现一个复杂工业 AI 应用是如何通过真实运行数据逐步暴露问题并迭代优化的——从一代架构（`main`/`test`：14 角色、先写长文再全文通读审查，耗时长、成本高且容易漏检局部事实错配）重构为二代架构（`report-ledger`：结构化台账先行、确定性工具算子接地、双轨跨模块关联、模块/对象/关联三切面分包核查与按角色最小上下文裁剪）。
> 3. **多 Capability 扩展验证层**：在不改动底层运行时的前提下，通过不同复杂度的独立应用插件——通用文档清单核查（`checklist_review`）、配电安全多源证据诊断（`distribution_reporting`）以及独立的能效管理或运行优化调度场景——验证系统对不同业务工作流的支撑能力。

---

## 一、推荐论文中文题目（偏 AI 工程与系统应用优化，平实稳妥）

- **首选题目（最推荐，直接体现 AI 工程系统设计 + 能力插件迭代优化）**：
  **《面向复杂工程任务的声明式多智能体工作流系统设计与应用优化》**
- **备选题目 A（突出多智能体运行时与工程分析应用）**：
  **《基于大语言模型的多智能体工作流运行时设计与工程分析应用》**
- **备选题目 B（经典工科毕设题目，强调系统设计与实现）**：
  **《面向工程分析任务的声明式多智能体协同系统设计与实现》**

*(注：《开题审核表》与《院外做毕业论文协议书》中的论文题目须保持一字不差。)*

---

## 二、《开题审核表》各栏直接填充文字（严格适配双面打印一页纸）

### 【选题背景】（包括但不限于选题意义、国内外研究历史和现状、存在问题、参考文献等）

**1. 选题意义**
随着大语言模型（LLM）工具调用与长文本处理能力的发展，基于多智能体工作流（Multi-Agent Workflows）的 AI 工程系统开始应用于配电安全巡检诊断、工业能效评估、运行优化调度与技术文档核查等实际工业场景。与短对话任务不同，此类工程应用通常需要接入多源异构输入（结构化检测表、时序运行数据、现场图像及行业技术规程），经历多阶段处理与交叉复核才能生成可靠结论。在实际工程落地中，如果直接将业务流程硬编码为“多角色轮流写长文、再由审查角色通读修改”的流水线，往往会面临代码与特定业务紧耦合、多轮上下文超窗、KV 缓存频繁失效导致调用成本高企，以及自然语言长文掩盖数值与对象配对错误等工程瓶颈。因此，设计一套业务解耦的声明式多智能体工作流系统，并以真实工业场景中的能力插件（Capability）为对象开展上下文预算、缓存复用与工作流结构的迭代优化，具有明确的 AI 工程实践价值。

**2. 国内外研究历史和现状**
近年来，国内外围绕大模型智能体工程框架、长上下文管理及结构化核验开展了大量工作：
（1）**多智能体工作流编排与运行时架构**：Hong 等提出 MetaGPT [1] 将标准化操作流程（SOP）引入多智能体协作；Shao 等提出 STORM [2] 用于多视角长文档生成。在系统运行时层面，Mei 等提出 AIOS [3]，Chang 等提出 SagaLLM（2025）[4] 引入事务补偿与独立验证层管理长程规划状态；Zheng 等在 ACRFence（2026）[5] 中分析了智能体检查点恢复（Checkpoint-Restore）中的状态一致性问题。此外，Xu 等（2026）[6] 通过实验对比了多智能体工作流与强单智能体基线的成本与收益边界，指出工作流切分需兼顾上下文容量限制与通信开销。
（2）**多轮调用中的前缀缓存（Prefix Caching）与上下文预算控制**：针对长轨迹交互中的 Token 消耗，Packer 等提出 MemGPT [7] 分层管理工作记忆；Zheng 等提出 SGLang/RadixAttention [8]，Pan 等提出 KVFlow（2025）[9]，通过保持提示词前缀稳定来复用底层 KV Cache、降低推理延迟与费用；Liu 等提出 BATS（2025）[10] 与 Wu 等提出 ContextBudget（2026）[11]，研究了固定 Token 预算下的上下文组装与裁剪策略。
（3）**工具算子接地与分切面核验**：针对大模型在工程表格与数值计算中的幻觉问题，EG-VAR（2026）[12] 与 NSVIF（2026）[13] 提出由确定性程序或符号工具承担数值计算并对缺失条件显式标注；MACE（2026）[14] 与 MARCH（ACL 2026）[15] 提出将表格声明核验拆分为细粒度检查视图，避免审稿智能体在通读长文时产生确认偏误。在电力与工业工程应用方面，赵俊华等 [16]、李鹏等 [17] 以及 Grid-Agent（2025）[18]、X-GridAgent（2025）[19]、Mohammadi 等（2025）[20] 探索了将智能体工作流与领域计算工具相结合的工程辅助分析模式。

**3. 存在问题**
在实际开发和迭代面向工业任务的智能体系统时，仍存在三方面具体工程问题有待解决：
（1）**工作流编排与具体业务代码耦合较重**：常规智能体应用常将并发分发、会话复用与状态汇总逻辑直接写在业务 Python 脚本中，缺乏声明式的集合并行映射、会话分叉与记录表操作支持，导致新增或重构业务能力（Capability）时改动成本高 [5]。
（2）**长链路调用中的上下文膨胀与缓存失效率高**：在包含工具 Schema、中文表格与缩进 JSON 的混合请求中，粗略的字数估算易导致超窗漏拦或误拦；同时，将动态任务状态置于历史消息之前或让所有子任务盲目共享超大上下文前缀，会导致 KV Cache 失效或单轮输入 Token 过度膨胀 [9]。
（3）**“先写长文再审长文”的工作流效率低且细粒度错误难收敛**：早期基于长文草稿反复审查修订的流程请求轮次多、耗时长，且审稿角色面对数万字全文时容易遗漏局部设备属性错配、计算公式误用或跨章节统计口径不一致等具体工程缺陷 [14, 15]。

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
[19] Wen Y, Chen X. X-GridAgent: An LLM-Powered Agentic AI System for Assisting Power Grid Analysis[J]. arXiv:2508.05702, 2025.
[20] Mohammadi S, Hassan A, Haghighi R, et al. Large Language Models for Solving Economic Dispatch Problem[J]. arXiv:2505.21931, 2025.

---

### 【研究内容】（包括但不限于预期研究目标、研究内容要点等）

**1. 预期研究目标**
本毕业设计旨在设计并实现一套支持可插拔能力包（Capability）的声明式多智能体工作流系统（Manyselves），重点开展底层运行时优化（上下文预算控制、前缀缓存对齐与断点续跑）以及上层复杂工程 Capability 的多轮架构迭代优化；通过真实运行账本对比一代“散文优先”流程与二代“结构化台账 + 多切面分包核查”流程的工程表现，并在多个独立应用场景下完成系统验证。

**2. 研究内容要点**
（1）**声明式工作流运行时与通用编排原语设计**：采用 `kernel`（编译与状态转换）、`runtime`（会话循环、工具调度与恢复）、`capabilities`（业务插件）分层设计。在基础控制流之上实现四类高频 AI 工程原语：① `map`（集合并发映射，支持条件过滤、`lead_seconds` 首包缓存预热与条目级续跑）；② `fork_conversation`（基于已完成会话分叉子会话以复用上下文前缀）；③ `upsert_records` 与 `select_records`（结构化记录表维护與筛选）；配套实现坏工具 JSON 重试、未变更确定性步骤跳过与并行取消传播。
（2）**面向长链路调用的上下文预算与前缀缓存工程优化**：针对混合载荷建立分字符类别与空白合并的 Token 估算方法（S04），支持按模型窗口计算保留输入预算；调整 AgentLoop 消息拼接顺序为“稳定前缀 → 只追加历史（滚动缓存断点） → 尾部动态状态”（S05）；改进知识单元（KU）按小节前缀退让组装逻辑（Q07），并结合按角色最小充分上下文裁剪（方案甲），解决共享大前缀引发的单轮输入膨胀问题。
（3）**复杂工程 Capability（`distribution_reporting`）的两代工作流重构与迭代优化**：以配电安全多源证据诊断能力为核心案例，分析早期 `main` 分支（`test/`，14 角色散文直写直审管线）在耗时、成本与局部事实错配上的问题，设计并迭代优化二代 `report-ledger` 工作流：① 由确定性脚本完成公式/统计预处理与客观槽位填充；② 模块先行产出结构化判断记录（Finding Ledger），通过“跨模块关联器 + 模块作者确认”补充跨对象关联；③ 将笼统的长文审查拆分为**模块、对象、关联三个正交审查包**及 **25 个总编事实核对包**，在缩小单次审查上下文的同时提升细粒度错误检出率。
（4）**多 Capability 接入与真实运行评估**：在同一工程数据集上对两代工作流的多轮真实运行（从 `test/`、`Run 6` 到 `20b`、`21k`、`22c`、`23b`）进行耗时、Token 构成（含推理模型 Thinking 占比）、费用及成稿缺陷的定量对比；同时通过轻量级通用清单核查能力（`checklist_review`）及独立的配电多样本或能效管理/优化调度能力插件验证系统的复用性。

---

### 【研究方法】（包括但不限于拟采取的研究方法、技术路线图、可行性分析等）

**1. 拟采取的研究方法**
（1）**模块化分层与声明式配置方法**：将通用 Agent 执行循环、预算缓存控制与具体业务提示词/工具解耦，使不同应用场景均通过 YAML 工作流、JSON Schema 契约和确定性工具接入系统。
（2）**日志与指标驱动的工程迭代方法**：通过构建请求级用量账本分析工具（`run_metrics.py`、`request_token_estimate.py`、`request_cache_prefix.py` 与关键路径分析器），在每次真实运行后定位耗时瓶颈、缓存失效点与上下文膨胀根源，针对性地迭代工作流结构。
（3）**同源数据集基线对比与缺陷归因分析法**：固定输入台账、现场图片与知识库，对比不同工作流版本（`main`/`test` vs. `report-ledger`/`23b`）的资源消耗指标，并对输出报告进行逐节比对与错误根因分类（区分上游数据提取缺失、上下文不可见与提示词约束不足）。

**2. 技术路线图**
```
【上层：多独立应用插件 (Capabilities) 验证与扩展】
  ├─ Capability 1 (重度应用与迭代主线)：配电安全多源证据诊断 (distribution_reporting：main/test 一代流程 → report-ledger/23b 二代流程迭代)
  ├─ Capability 2 (轻量通用能力验证)：文档清单核查 (checklist_review：复用 map + fork_conversation + upsert/select_records)
  └─ Capability 3 (独立工程业务扩展)：配电多项目样本 / 能效管理分析 / 运行优化调度辅助分析
                                     ▲
【中层：复杂 Capability 工作流工程优化机制 (以 report-ledger 演进为例)】
  ├─ 1. 预处理与台账化：确定性脚本计算与槽位填充 → 五模块并行生成结构化判断台账 (替代直接写长文)
  ├─ 2. 跨模块关联与分包审查：[跨模块关联器 + 作者确认] → [模块透镜 ∥ 对象透镜 ∥ 关联透镜] 短包并行核查 → 台账与草稿同步修订
  └─ 3. 按角色裁剪与统稿核对：按角色最小充分上下文切片 (消除 22c 共享大前缀膨胀) → 主线规划与统稿 → 25包并列事实核对
                                     ▲
【底层：声明式多智能体工作流运行时 (Kernel & Runtime 基础设施)】
  ├─ 编排内核与恢复：YAML/Schema 编译器 → 状态转换器 (if / for_each / parallel / map / fork / records) + 坏 JSON 重试与断点续跑
  └─ 上下文与缓存工程：分字符类 Token 预算估算 (S04) + 稳定前缀与滚动断点重排 (S05) + 知识单元按小节退让组装 (Q07)
```

**3. 可行性分析**
（1）**核心系统代码与多轮迭代运行数据已齐备**：本人已独立完成运行时内核、上下文与缓存优化模块、`distribution_reporting` 两代工作流及 `checklist_review` 插件的开发测试；已完整保存早期 `main` 分支（`test/` 及 Run 6 的 584 次请求/83.6 分钟/¥35.4）与二代 `report-ledger` 各迭代版本（`20b`、`21k`、`22c`、`23b`，其中 `23b` 为 167 次请求/27.3 分钟/¥13.42，单轮最大输入从 `22c` 的 48.6 万降至 18.6 万 Token）的全套运行日志与交付文档。
（2）**问题归因与工程改进记录完整**：已整理各阶段的耗时拆解、上下文体积分析与成稿问题复盘文档，后续仅需补充更多测试样本与独立场景实验整理，即可支撑毕业论文写作。

---

### 【工作计划】（含论文具体写作安排，例如：中期前预计完成1,2,3....）

- **2026 年 10 月 — 2026 年 11 月**：完成文献调研与开题审核；完成 `report-ledger` 上游数据字段补齐与审查细节收敛，整理 `main`（`test/`）与 `report-ledger`（`20b`～`23b`）各版本运行日志与对比图表。
- **2026 年 12 月 — 2027 年 1 月（中期前预计完成 1、2、3）**：
  1. 整理并固化运行时内核原语（`map`、`fork_conversation`、`upsert_records`、`select_records`）、上下文预算/缓存优化与断点续跑模块；
  2. 完成 `distribution_reporting` 两代工作流演进的定量对比分析，并结合合作单位提供的更多配电安全样例或能效管理/优化调度数据完成扩展 Capability 测试；
  3. 完成中期报告（不少于 10 页）及毕业论文第 1～4 章初稿撰写。
- **2027 年 2 月 — 2027 年 3 月**：补充多样本测试数据，完成论文第 5～7 章（多 Capability 实现与应用迭代优化、实验评估与问题归因分析、总结与展望）初稿撰写。
- **2027 年 4 月 — 2027 年 5 月**：根据指导教师意见修改完善论文，完成格式校对、查重检测与本科毕业答辩准备。

---

### 【要求和目标】

1. **系统实现目标**：独立完成支持声明式工作流编译、集合并发映射、会话分叉、结构化记录表、上下文预算控制与前缀缓存优化的多智能体运行时系统，支持不同业务 Capability 的模块化接入。
2. **应用优化实证目标**：在配电安全诊断复杂 Capability 上完成从一代散文流水线到二代台账与分包核查架构的迭代验证，将端到端请求次数从 584 次降至 167 次左右，墙钟耗时从 83.6 分钟降至 27 分钟左右，单轮最大输入从 48.6 万 Token 降至 18.6 万 Token，并显著减少成稿中的计算口径与对象配对错误。
3. **论文成果目标**：完成一篇不少于 3 万字、结构清晰、工程数据翔实的北京大学工学院本科生毕业论文。
