# 北京大学工学院本科生毕业设计：文献综述与《中期报告》（标准学术论文体裁 · 10页+详稿）

> [!NOTE]
> **学术规范与体裁说明**：
> 1. **严格遵循学术论文体裁（告别“技术报告/开发周报”写法）**：全文彻底剥离了研发过程中的内部任务代号、Git 提交记录、代码脚本文件名以及按时间线罗列的历史调试记录；所有工程工作均提炼为标准的**学术概念、形式化模型、算法机制与受控对比/消融实验**。
> 2. **文献综述与方法设计的咬合逻辑**：第一部分（第 1 章）对 2023—2026 年国内外 36 篇代表性文献按技术路线进行分类评述，并在每个小节末尾提炼出**“现有研究局限与本文设计切入点（Research Gap $\rightarrow$ Design Motivation）”**，从而自然引出第二部分（第 2～5 章）的系统架构、方法设计与受控实验，直接满足北大工学院《中期报告》（含文献调研，不少于 10 页 A4，小四字体，1.5 倍行距）及毕业论文前四章的学术写作要求。

---

## 第一部分：第 1 章 绪论与国内外文献综述（约 4 页）

### 1.1 多智能体工作流编排架构与单/多智能体效率边界研究

早期大语言模型（LLM）智能体主要采用单智能体（Single-Agent）结合 ReAct（Yao et al., ICLR 2023）[1] 的“思考—行动—观察”循环模式。当任务扩展至需要处理海量异构输入、执行多阶段推理与核验的复杂工程问题时，单智能体易受限于指令冲突、上下文窗口饱和及长链路注意力退化。近年来，围绕多智能体系统（Multi-Agent Systems, MAS）的工作流编排展开了广泛研究：

1. **标准化操作流程（SOP）编码与角色协作范式**：
   - **MetaGPT**（Hong et al., ICLR 2024）[2] 提出将人类工程中的标准化操作流程（SOP）编码为提示词与结构化中间产物契约，要求各角色生成结构化文档或接口定义而非仅依赖非结构化对话，以抑制多轮传递中的级联幻觉。
   - **ChatDev**（Qian et al., ACL 2024）[3] 将复杂任务划分为多个顺序阶段，在阶段内通过双智能体对话链（Chat Chain）达成局部共识；**AutoGen**（Wu et al., COLM 2024）[4] 与 **AgentVerse**（Chen et al., ICLR 2024）[5] 则支持可配置的对话拓扑与动态专家招募。
2. **声明式计算图与状态机抽象**：
   - **DSPy**（Khattab et al., ICLR 2024）[6] 将大模型调用管线抽象为声明式程序以自动优化提示词参数；工业界与开源界框架如 **LangGraph** [7] 则采用“状态（State）+ 节点（Node）+ 边（Edge）”的有向图模型描述多智能体控制流。
3. **多智能体工作流与强单智能体基线的效率边界争鸣**：
   - **Xu 等（2026, arXiv:2601.12307）在《Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline》**[8] 中指出：在单会话上下文窗口足以容纳全部任务信息的同质推理任务中，复杂的多智能体工作流因跨会话传递上下文破坏了底层键值缓存（KV Cache），其效率可能低于充分复用 KV Cache 的强单智能体基线。

> **【现有研究局限与本文设计切入点 1】**：
> 现有工作流框架的控制流原语多局限于基础的顺序、条件分支与简单循环，缺乏面向集合数据并行映射（含并发前缀缓存预热）、会话谱系分叉（Conversation Forking）以及内核级结构化记录表（Record Table）的形式化原语，导致在实现复杂工程审查与台账聚合时仍需编写大量与特定业务绑定的宿主调度代码。同时，Xu 等 [8] 的单智能体基线结论未充分考虑**多源工程事实超出单会话保留输入预算（Retained Input Budget）**时的上下文反复压缩退化问题。因此，本文首先设计包含数据并行、会话分叉与记录表原语的声明式纯函数工作流内核（第 2 章），并通过工作量与关键路径回归模型定量刻画单智能体串行与多智能体分模块并行的效率边界（第 4.1 节）。

---

### 1.2 智能体运行时事务一致性与细粒度故障恢复机制

长程多智能体工作流通常包含百次以上的模型调用与工具交互，运行周期跨越数十分钟，模型格式违约、输出截断或局部步骤异常难以避免。围绕运行时管理与恢复机制，代表性工作包括：

1. **智能体操作系统内核（Agent OS）**：
   - **AIOS**（Mei et al., 2024）[9] 提出将智能体请求调度、上下文快照切换、存储管理与工具调用下沉至运行时内核层，实现多智能体并发执行时的资源隔离与统一调度。
2. **事务补偿与检查点恢复（Checkpoint-Restore）安全性**：
   - **SagaLLM**（Chang & Geng, 2025）[10] 指出长程多智能体规划普遍存在“上下文丢失”与“自校验盲区”，引入数据库领域的 **Saga 事务模型**，通过独立验证层与补偿动作维护跨阶段状态一致性。
   - **ACRFence**（Zheng et al., 2026）[11] 揭示了智能体检查点恢复中的**“语义回滚风险”**：由于大模型采样的非确定性，粗粒度的节点级检查点重放会导致已完成的推理分支或外部工具副作用被重复执行。

> **【现有研究局限与本文设计切入点 2】**：
> 现有框架的故障恢复多停留在“整图重跑”或“节点级粗粒度重放”，当流式工具调用产生损坏的 JSON 载荷或集合并行映射中的个别条目失败时，缺乏原会话局部纠偏与条目级增量跳过能力。针对这一问题，本文将工作流状态迁移形式化为无状态纯函数，将纯逻辑状态演进与外部副作用（Effects）严格分离，并在运行时层设计原会话契约纠偏、未变更确定性步骤跳过及集合映射（`map`）条目级断点续跑机制（第 2.3 节）。

---

### 1.3 多轮工具调用中的上下文预算管理与前缀缓存（Prefix Caching）优化

在长程智能体循环（Agent Loop）中，系统提示词、工具 Schema、历史交互轨迹与动态任务状态的持续累加会导致首字延迟（TTFT）与 Token 消耗随轮次呈二次方增长。2024—2026 年该方向的研究主要集中在三个层面：

1. **底层前缀缓存复用与客户端消息拓扑**：
   - **SGLang / RadixAttention**（Zheng et al., NeurIPS 2024）[12] 利用基数树在推理引擎端自动复用具有相同前缀的提示词 KV Cache；**KVFlow**（Pan et al., 2025）[13] 针对多智能体工作流提出了基于步骤图的缓存生命周期调度。
   - **When Fancy Eviction Fails**（2026）[14] 通过对真实智能体轨迹的实证分析指出，客户端构造请求时的**前缀单调稳定性**是决定缓存命中率的首要因素——一旦在请求前部插入随轮次变化的动态状态文本，其后紧跟的全部历史交互消息均会发生缓存失效（Cache Miss）。
2. **工作记忆分层与长窗口注意力分布**：
   - **MemGPT**（Packer et al., 2023）[15] 借鉴虚拟内存分页机制管理工作记忆；**Liu 等（TACL 2024，《Lost in the Middle》）**[16] 证明大模型对超长上下文中部信息的检索准确率显著下降；**IntentKV**（2026）[17] 与 **ACM**（2026）[18] 进一步指出，对领域知识或上下文采取“全量放入或整块丢弃”的粗粒度阈值策略极易引发“精度断崖（Accuracy Cliffs）”。
3. **预算感知的上下文动态组装**：
   - **BATS**（Liu et al., 2025）[19] 与 **ContextBudget**（Wu et al., 2026）[20] 提出在智能体运行时内建显式的 Token 预算追踪机制，根据模型窗口上限动态规划每轮可装载的信息量。

> **【现有研究局限与本文设计切入点 3】**：
> 在工程分析场景中，单次请求混合了中文专业叙述、密集数值表格、缩进 JSON 证据及十余个工具的 JSON Schema，传统按固定字符系数估算 Token 的方法误差较大；同时，在利用会话分叉（Conversation Forking）让多角色共享前缀缓存时，若盲目将全量项目材料放入公共根会话，会导致下游审校与统稿角色的单轮输入规模严重膨胀。为此，本文在第 3 章提出：（1）分字符类别与连续空白合并的混合载荷 Token 预算模型；（2）“稳定前缀 $\oplus$ 只追加历史（含滚动断点） $\oplus$ 尾部动态状态”的三段式消息拓扑重排方法；（3）知识单元按小节粒度最长前缀退让算法；（4）**按角色最小充分上下文分配策略**，以解决公共前缀共享与单轮上下文膨胀之间的矛盾。

---

### 1.4 长文档生成与多智能体事实一致性核验（Factuality & Verification）

1. **多视角长文档生成与原子事实核验**：
   - **STORM**（Shao et al., NAACL 2024）[21] 与 **Co-STORM**（Jiang et al., EMNLP 2024）[22] 通过多角色模拟访谈与大纲合成生成长篇综述；**LongFact 与 SAFE**（Wei et al., NeurIPS 2024）[23]、**CoVe**（Dhuliawala et al., ACL Findings 2024）[24] 及 **Multi-Agent Debate**（Du et al., ICML 2024）[25] 则通过原子事实拆解或辩论提升事实性。
2. **面向表格与定量文档的解耦核验机制（2025—2026）**：
   - **MACE**（2026, arXiv:2604.17225）[31] 指出传统文本 RAG 难以保证表格数据的跨行列计算准确性与全量覆盖性，提出将任务解耦为规划、确定性计算执行与一致性验证三类角色。
   - **MARCH**（ACL 2026 / arXiv:2603.24579）[32] 揭示了大模型直接审阅长篇流畅文本时的**确认偏误（Confirmation Bias）**——审稿智能体容易被生成者表面通顺的散文逻辑带偏，从而漏检其中的数值张冠李戴或条件缺失。MARCH 提出通过**“信息不对称（Information Asymmetry）”**构建精简、结构化的独立核验视图。
   - **EG-VAR**（2026, arXiv:2607.12650）[33] 与 **NSVIF**（2026, arXiv:2601.17789）[34] 进一步强调：**工程与经验推理中的定量结论必须源自确定性工具算子（Tool-Attested Proofs），对证据缺失或工况不明的情形须执行显式的“诚实弃权（Honest Abstention）”而非概率性猜测**。

> **【现有研究局限与本文设计切入点 4】**：
> 传统的**“散文中心（Prose-Centric）”**多智能体流水线让各模块先撰写长篇自然语言草稿、再由审查智能体通读全文查找错误，不仅审查轮次多、单次上下文庞大，而且容易因确认偏误漏检局部设备属性错配、公式误用与跨章节口径不一。同时，当各模块作者仅持有本模块局部证据时，难以主动发现跨物理对象的深层关联。受 MACE [31]、MARCH [32] 与 EG-VAR [33] 启发，本文在第 4 章提出**“台账中心与多视角正交核验（Ledger-Centric Multi-View Verification）”**协同范式：各模块先行生成结构化判断台账，通过**“全局跨模块关联器提议 + 模块作者确认”的双轨关联机制**建立跨模块证据链，并将审查过程解耦为**模块视角（Module View）、物理对象视角（Object View）与跨模块关系视角（Relation View）**三组正交短包及总编并列事实核对包。

---

### 1.5 确定性算子接地（Solver-Grounded）智能体在能源与工业工程中的应用

在能源与电力工程领域，配电安全诊断、能效管理评估与运行优化调度在业务上属于目标不同的独立任务，但近年文献在智能体架构层面呈现出高度一致的**“语义编排 + 确定性算子/求解器接地 + 边界核验”**设计模式：
1. **配电安全与电网分析**：赵俊华等（2024）[26]、李鹏与李立浧等（2024）[27] 及 **X-GridAgent**（Wen & Chen, 2025）[29] 提出将多模态巡检感知、技术规程检索与确定性判据核算相结合。
2. **工业能效评估与运行优化调度**：**Mohammadi 等（2025）**[35]、**Lv 等（2025）**[36]、**Grid-Agent**（Zhang et al., 2025）[28] 与 **GridMind**（Jin et al., 2025）[30] 证明，大模型不应直接心算潮流、损耗或调度排程数值，而应通过工具调用驱动底层确定性核算程序或优化求解器，再由独立核验角色校验物理与设备安全边界。

---

### 1.6 国内外代表性研究与本文方法对比总结

**表 1-1：国内外代表性多智能体系统与本文工作核心特性对比**

| 对比维度 | MetaGPT [2] / ChatDev [3] | LangGraph [7] | SagaLLM [10] / KVFlow [13] | STORM [21] / MARCH [32] | Grid-Agent [28] / X-GridAgent [29] | **本文系统与方法** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **工作流抽象与原语** | Python 硬编码 SOP / 对话链 | Python 状态图 API | 事务规划脚本 / 步骤图 | 固定检索-大纲合成管线 / 三角色核验 | 面向单一电网任务的固定流程 | **声明式编译内核 + `map` / `fork_conversation` / `upsert_records` 原语** |
| **状态迁移与恢复粒度** | 整任务重跑 | 节点级 Checkpoint 重放 | Saga 事务级补偿 | 无长程工作流断点恢复 | 单步工具回滚 | **纯函数状态转换 $\delta(\mathcal{P},\mathcal{S},\mathcal{E})$ + 原会话纠偏 + 条目级增量恢复** |
| **上下文预算与缓存管理** | 无缓存重排，长任务易超窗 | 依赖人工裁剪，动态状态常破除缓存 | 推理引擎端缓存调度，无角色级上下文优化 | 无跨阶段前缀缓存与预算协同 | 未针对多轮核验优化上下文结构 | **混合载荷多类别预算模型 + 三段式单调前缀重排 + 角色最小充分上下文分配** |
| **多智能体协同与核验范式** | 散文/代码直接交接 | 无内建核验范式 | 事务级外部验证 | 开放域问答核验 / 单一问答对拆解 | 仅校核单一数值越限 | **结构化判断台账先行 + 双轨跨模块关联 + 模块/对象/关系三视角正交核验** |
| **跨场景扩展能力** | 偏软件开发 | 通用底层图库 | 偏通用规划基准测试 | 偏百科综述或短问答 | 绑定特定电网任务 | **插件化 Capability 架构（支撑清单核查、配电安全诊断、能效/调度分析）** |

---

## 第二部分：《中期报告》核心方法设计、系统实现与实验评估（第 2～6 章，约 9 页）

### 第 2 章 声明式多智能体工作流形式化模型与运行时架构（约 2.5 页）

#### 2.1 分层解耦总体架构
为消除多智能体控制流编排与具体领域业务逻辑之间的耦合，本文设计了四层单向依赖的系统架构：

```mermaid
flowchart TD
    subgraph DefLayer["1. 声明式能力定义层 (Declarative Capability Layer)"]
        YAML["工作流拓扑与步骤定义 (Workflow YAML)"]
        MD["智能体身份与通用领域方法规范 (Skill Markdown)"]
        Schema["输入/输出与记录表契约 (JSON Schema Contracts)"]
    end

    subgraph KernelLayer["2. 编译与纯函数状态机内核层 (Workflow Kernel Layer)"]
        Loader["定义加载与命名空间解析器"]
        Compiler["静态工作流编译器 (控制流可达性与契约兼容性检验)"]
        Plan["冻结执行计划 (ResolvedPlan)"]
        Transitions["纯函数状态转换器 δ(Plan, State, Event) → (State', Effects)"]
    end

    subgraph RuntimeLayer["3. 上下文感知与容错运行时层 (Execution Runtime Layer)"]
        Host["工作流宿主调度器 (并发映射 / 会话谱系分叉 / 键值记录表管理)"]
        AgentExec["智能体执行循环 (多模态输入支持 / 工具调用 / 协同取消传播)"]
        BudgetCache["上下文生命周期管理引擎\n(混合载荷预算模型 / 三段式单调前缀重排 / 角色最小上下文分配)"]
        Recovery["细粒度恢复引擎\n(原会话契约纠偏 / 未变更确定性步骤跳过 / 条目级增量恢复)"]
    end

    subgraph CapLayer["4. 多领域独立能力插件层 (Pluggable Capabilities)"]
        Cap1["能力插件 A: 配电安全多源证据诊断\n(散文中心流水线基线 vs. 台账中心与多视角核验工作流)"]
        Cap2["能力插件 B: 通用文档清单合规核查\n(基于会话分叉与记录表原语的核查-复核-返工闭环)"]
        Cap3["能力插件 C: 工业能效评估 / 运行优化调度分析\n(确定性核算/求解算子接地 + 边界条件核验)"]
    end

    DefLayer --> Loader --> Compiler --> Plan --> Transitions
    Transitions <--> Host
    Host --> AgentExec & BudgetCache & Recovery
    AgentExec --> Cap1 & Cap2 & Cap3
```

系统满足两条架构不变式：（1）**内核业务无关性（Kernel Purity）**：编译与状态转换内核仅操作抽象的计划（`ResolvedPlan`）、状态（`State`）、事件（`Event`）与副作用指令（`Effects`），不包含任何领域特定数据结构或大模型接口实现；（2）**单一声明式控制流（Single Declarative Control Flow）**：所有跨智能体调度与循环均由声明式工作流图显式定义并经编译器静态校验，不在业务工具内部嵌套隐式状态机。

#### 2.2 声明式工作流原语模型（数据并行映射、会话分叉与结构化记录表）
针对第 1.1 节指出的声明式原语不足问题，本文在顺序执行、条件跳转（`if`）、循环迭代（`for_each`）与并行分支（`parallel/join`）基础上，形式化定义了四项面向多智能体协同的核心原语：
1. **集合数据并行映射原语（`map`）**：给定输入集合或记录表 $R$ 及过滤谓词集合 $\Phi$，对满足 $\phi(r)=\text{true}$ 的每个元素 $r \in R$ 并发实例化子工作流 $W_{\text{sub}}(r)$。为避免高并发同时启动导致共享前缀在推理端重复计算，引入**首项先行预热延迟参数 $\tau_{\text{lead}}$（`lead_seconds`）**：令首个子任务先行发起请求以完成公共前缀 KV Cache 的构建，其余并发分支延迟 $\tau_{\text{lead}}$ 秒后启动以直接命中缓存。
2. **会话谱系分叉原语（`fork_conversation`）**：设父会话已完成历史消息序列为 $H_{\text{parent}} = [m_1, m_2, \dots, m_k]$。分叉操作创建独立子会话 $C_{\text{child}}$ 并令其初始历史 $H_{\text{child}}^{(0)} \leftarrow \text{clone}(H_{\text{parent}})$。由此，多个下游子任务可无损继承父会话已装载的共享背景与前缀缓存，同时各子会话后续的局部工具交互与输出不会反向污染父会话上下文。
3. **带契约约束的键值记录表原语（`upsert_records` 与 `select_records`）**：在工作流状态空间中维护以主键 $k$ 索引的结构化记录表 $\mathcal{T} = \{k \mapsto v\}$，每次写入均依据静态绑定的 JSON Schema 契约 $\mathcal{C}_{\text{record}}$ 执行类型校验，支持按主键替换或增量合并更新（`replace | update`），并通过条件选择算子 $\sigma_{\Phi}(\mathcal{T})$ 投影生成下游任务所需的子表、列表或主键集合。

#### 2.3 纯函数状态转换与细粒度恢复机制
本文将工作流内核状态转换器定义为纯函数：
$$\delta: (\mathcal{P}, \mathcal{S}, \mathcal{E}) \rightarrow (\mathcal{S}', \Sigma^*)$$
其中 $\mathcal{P}$ 为编译期生成的不可变执行计划（通过契约对哈希缓存消除重复 Schema 兼容性验证开销），$\mathcal{S}$ 为当前运行状态（含步骤状态表、变量环境、会话谱系映射表及 `map` 条目状态表），$\mathcal{E}$ 为外部完成或异常事件，$\Sigma^*$ 为待由运行时宿主执行的副作用指令序列。基于该纯函数模型，系统实现了三层恢复机制：（1）当模型输出违反 Schema 契约或流式工具调用 JSON 截断损坏时，在原会话内追加结构化纠偏提示自动重试；（2）在并行分支发生不可恢复异常或收到取消指令时，通过协同取消协议（Cancellation Propagation）排空在途请求并阻断后续文件写入；（3）在断点续跑时，自动比对步骤输入指纹，跳过未变更的确定性程序步骤与已完成的 `map` 分支条目。

---

### 第 3 章 预算与前缀缓存感知的上下文生命周期管理方法（约 3 页）

#### 3.1 面向混合工程载荷的多类别字符与空白合并 Token 预算模型
在工程分析任务中，单次请求同时包含中文技术叙述、数值检测表格、结构化 JSON 台账以及多个工具的 JSON Schema。若采用单一固定字符系数（如 $0.3\text{ token/char}$）且忽略工具 Schema 开销，会导致中文与密集数值表格被严重低估（低估约 50%，使窗口保护失效），而带缩进（`indent=2`）的 JSON 载荷又因连续空格被逐字计费而产生高估误拦。

为此，本文建立**分字符类别与连续空白合并的混合 Token 预算估算模型**。给定消息文本 $m$，首先将长度 $\ge 2$ 的连续 ASCII 空白字符序列折叠计数为 $N_{\text{ws\_run}}(m)$ 个单 Token，其余字符按 Unicode 类别划分为非 ASCII 字符（主要为中文与全角符号）$C_{\text{non\_ascii}}$、ASCII 数字 $C_{\text{digit}}$、ASCII 字母 $C_{\text{alpha}}$ 及其他单个 ASCII 符号 $C_{\text{other}}$，则包含工具定义集合 $\mathcal{T}_{\text{tools}}$ 的总请求 Token 估算值 $\hat{L}_{\text{req}}$ 为：
$$\hat{L}_{\text{req}}(M, \mathcal{T}_{\text{tools}}) = \sum_{m \in M} \left\lceil \alpha_1 C_{\text{non\_ascii}}(m) + \alpha_2 C_{\text{digit}}(m) + \alpha_3 C_{\text{alpha}}(m) + \alpha_4 C_{\text{other}}(m) + N_{\text{ws\_run}}(m) \right\rceil + \hat{L}_{\text{schema}}(\mathcal{T}_{\text{tools}})$$
利用主流开源与商用分词器（MiMo-V2.5-Pro、Qwen3、DeepSeek-V3）对工程语料进行联合标定，确定安全上界参数 $(\alpha_1, \alpha_2, \alpha_3, \alpha_4) = (0.72, 1.00, 0.22, 0.50)$。设模型声明的上下文窗口为 $W_{\text{model}}$、最大输出上限为 $O_{\text{model}}$、工作记忆目标上限为 $M_{\text{working}}$，则单轮请求的保留输入预算（Retained Input Budget）定义为：
$$B_{\text{retained}} = \min\left(W_{\text{model}} - O_{\text{model}} - \hat{L}_{\text{schema}}(\mathcal{T}_{\text{tools}}) - B_{\text{margin}}, \; M_{\text{working}}\right)$$

**表 3-1：混合工程载荷下多类别 Token 预算模型与固定系数基线的估算准确度对比**

| 载荷类型 | 字符数 | 分词器实测最大 Token | 固定系数基线估算 ($0.3/\text{字}$) | 基线覆盖比 | **本文多类别模型估算** | **本文模型覆盖比** |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 工程报告中文正文 | 60,000 | 42,123 | 18,000 | 0.43 | **42,569** | **1.01** |
| 供电系统工程事实包 | 22,410 | 12,821 | 6,723 | 0.52 | **12,729** | **0.99** |
| 结构化证据 JSON | 60,000 | 32,841 | 18,000 | 0.55 | **30,179** | **0.92** |
| 现场检测表格文本 | 20,731 | 14,290 | 6,219 | 0.44 | **13,897** | **0.97** |
| 角色提示词与方法规范 | 32,254 | 12,643 | 9,676 | 0.77 | **14,108** | **1.11** |
| 17 个注册工具 JSON Schema | 14,357 | 3,479 | 0（未计入） | 0.00 | **4,380** | **1.26** |
| 五模块缩进 JSON 汇总载荷 | 224,193 | 101,838 | 125,350（误判超窗） | 1.23 | **99,097** | **0.97** |
| **多轮交互最大复合请求** | **—** | **76,694** | **38,523** | **0.50** | **75,738** | **0.99** |

#### 3.2 三段式单调前缀布局与滚动缓存断点放置算法
在多轮工具调用会话中，若将每轮实时更新的任务状态（如当前已生成的章节草稿或待办状态）置于对话历史之前，会导致每轮请求在动态状态处发生分叉，使后续只追加的交互历史完全丧失 KV Cache 复用能力。为此，本文重构了智能体循环的消息序列化拓扑，强制执行**三段式单调前缀布局**：
$$\text{Request}_t = \underbrace{\big[\text{SystemPrompt}, \; \text{FrozenContract}, \; \text{RoleStaticContext}\big]}_{\text{段 1：跨轮次不变的稳定前缀 (Stable Prefix)}} \;\oplus\; \underbrace{\big[H_1, H_2, \dots, H_{t-1}\big]}_{\text{段 2：只追加交互历史 (Append-Only)}} \;\oplus\; \underbrace{\big[\text{LiveTaskState}_t, \; \text{TurnPrompt}_t\big]}_{\text{段 3：尾部动态状态 (Mutable Tail)}}$$
同时，针对显式缓存协议（如 Anthropic 最多允许设置 4 个 `cache_control` 断点）设计了**滚动断点放置算法**：在段 1 尾部固定放置静态断点，并将动态断点随轮次推进始终置于段 2 最后一条完整工具交互块（`tool_use / tool_result`）末尾，使每轮新增交互自动接续上一轮已缓存前缀。

**表 3-2：三段式单调前缀重排在 13 轮连续工具调用会话（总输入 32.6 万 Token）中的缓存复用对比**

| 推理端前缀缓存机制 | 动态状态前置基线复用率 | **三段式单调前缀重排复用率** | 复用率绝对提升 | 会话累计未命中（需重算）输入 Token |
| :--- | ---: | ---: | ---: | :--- |
| **自动最长前缀匹配（OpenAI / DeepSeek / MiMo 兼容）** | 60.6% | **79.8%** | **+19.2%** | **128,400 $\rightarrow$ 65,800（减少 48.8%）** |
| **显式断点协议（4 断点上限，20 块回看窗口）** | 52.5% | **71.8%** | **+19.3%** | **154,900 $\rightarrow$ 91,900（减少 40.7%）** |

#### 3.3 知识单元按小节粒度最长前缀退让与角色最小充分上下文分配
1. **知识单元（KU）按小节粒度最长前缀退让算法**：针对领域规程知识库内联组装时“整份放入或整份丢弃”导致的断崖现象（当内联目标预算为 14,000 字符时，仅超出 89 字符即导致核心模块内联判据数从 $14/14$ 骤降至 $0/14$），记录知识源按小节检索词累加的体积序列 $\{V_1, \dots, V_k\}$，求解满足 $V_j \le B_{\text{rem}}$ 的最大下标 $j^*$，将前 $j^*$ 个完整小节内联注入，并对剩余小节 $\{j^*+1, \dots, k\}$ 自动生成按需检索索引提示，从而消除“精度断崖”（在超出预算 89～2,000 字符时仍稳定保留 $10/14 \sim 13/14$ 个核心判据）。
2. **角色最小充分上下文分配策略（Per-Role Minimal Sufficient Context）**：在多角色工作流中，若为追求全局共享单一缓存前缀而将全项目所有模块的详细证据与规程全部塞入公共根会话（约 22.5 万字符），再由此分叉所有子任务，会导致下游每个审查与统稿子任务均背负沉重的无关上下文。本文提出**按角色职责边界划分前缀基座**：（1）各专业模块作者建立独立的模块根会话，仅装载本模块专属证据、必读规程与其他模块单行摘要，并在本模块的“初稿生成—关联确认—审查修订”生命周期内 100% 复用该前缀；（2）各正交核验视角与总编事实核对任务采用由确定性程序打包的**无根自包含轻量会话**，仅包含待核查段落及其关联证据切片；（3）全局概览根会话仅保留项目级元数据与全表摘要（缩减至约 8.0 万字符），供跨模块关联器与综合章节统稿分叉复用。

---

### 第 4 章 基于结构化台账与多视角正交核验的多智能体协同机制（约 2.5 页）

#### 4.1 单/多智能体协同拓扑的工作量与关键路径建模
为定量回答第 1.1 节提出的“何时应采用多智能体分模块并行而非单智能体串行”这一问题，本文对包含 44 个并发会话、525 次模型调用的完整运行轨迹进行了时间区间并集（Union of Active Intervals）与多元线性回归分析，得到请求级耗时回归模型（决定系数 $R^2 = 0.983$，其中输出解码速率约为 $23.5\text{ s}/10^3\text{ output tokens}$）。固定全报告总工作量（五模块共 316 条实测工程观测、同等正文篇幅与核验工作量），对四种候选协同拓扑进行了工作记忆可行性与关键路径仿真：

**表 4-1：四种多智能体协同拓扑的工作记忆负载与拟合关键路径耗时对比**

| 协同拓扑结构 | 单会话必需持有事实/判断 Token | 是否超出保留输入预算 (43.2k Token) | 拟合关键路径墙钟耗时 (分钟) | 累计总活跃工作时长 (分钟) | 可行性与质量特征分析 |
| :--- | ---: | :---: | ---: | ---: | :--- |
| **拓扑 1：分模块并行 + 共享结构化台账（本文采用）** | **12,729（最大单模块）** | **否（余量充裕）** | **51 – 59** | **191 – 225** | **墙钟速度提升 2～3 倍**；单会话上下文聚焦，具备独立交叉核验视角 |
| **拓扑 2A：单智能体全量持有（Single-Agent All-in-One）** | **113,000 – 138,000** | **严重超限（2.6～3.2倍）** | **374 – 501** | **374 – 501** | **不可行**：必需输入超过工作记忆阈值，每轮调用均触发摘要压缩，耗时激增且丢失细节 |
| **拓扑 2B：单智能体按模块分轮串行** | **30,510（五模块事实合计）** | 临界 | **166 – 194** | **166 – 194** | 墙钟耗时为并行拓扑的 **3.1 倍**；自写自查存在确认偏误 |
| **拓扑 3：判断并行 + 单智能体串行统稿** | **46,063（事实+五模块判断）** | **超限** | **112 – 133** | **159 – 187** | 判断与成文会话分离导致事实二次装载，易发生跨阶段条件归因错误 |

#### 4.2 两种多智能体协作范式对比设计：散文中心流水线 vs. 台账中心多视角核验
在确定分模块并行拓扑的基础上，本文重点对比研究了两种多智能体协作与核验范式：

1. **基线范式：散文中心流水线（Prose-Centric Pipeline）**：
   - 各模块配置专门的作者与审稿角色（共 14 个角色定义），模块作者直接检索证据并分节生成数万字的自然语言草稿，随后由模块审稿员、跨模块审查员与终审员对长篇草稿进行多轮审阅与返工。
   - **局限性**：由于结构化判断依附于长篇散文之后，多轮文本修改导致调用轮次居高不下；且审稿智能体在通读长文时易受表面流畅叙述影响，难以全面排查局部数值配对错误与公式适用性偏差。

2. **本文提出范式：台账中心与多视角正交核验工作流（Ledger-Centric Multi-View Workflow）**：
   通过声明式原语将智能体收敛为通用角色，按四个结构化阶段组织协同：
   - **阶段一：确定性算子接地与结构化判断台账生成**：由确定性程序先行完成电气工程公式核算（如负载率、温升限值、电压偏差）与客观数据表槽位填充；五个专业模块通过 `map` 并行启动，对本模块每条观测记录作出显式处置（区分“正常、异常关注、缺观测输入、缺计算参数、工况待核实”），产出绑定唯一证据编号（`evidence_ids`）、物理对象（`subject_refs`）与问题簇（`cluster_key`）的**结构化判断台账（Finding Ledger）**。
   - **阶段二：“全局关联器 + 模块作者”双轨跨模块关联发现**：为解决按角色裁剪上下文后“单模块作者看不全其他模块设备细节”的问题，设计双轨关联机制——一方面模块作者基于其他模块的单行摘要提出初步关联；另一方面由独立的**跨模块关联器（Cross-Module Linker）**扫描全表台账，专门挖掘跨物理对象、跨表计的系统级耦合关系，再通过 `fork_conversation` 分叉回各模块作者原会话逐条确认（`accept | modify | reject`）。
   - **阶段三：模块/对象/关系三视角正交分包核验（Three-View Orthogonal Verification）**：由确定性程序从判断台账与模块草稿中投影出三组正交的短上下文核验包，并行执行独立审查：
     1. **模块视角（Module View）**：核查模块内部小节完整性、证据覆盖率、规程引用及现场照片与表格记录的一致性；
     2. **物理对象视角（Object View）**：按物理设备（如特定变压器、进线柜、母联柜、电容柜）归集其散落在五个章节中的所有判断记录、照片描述与正文片段，专门检验同一设备跨章节定性矛盾、属性失配及空间关系（同柜 vs. 同排）混淆；
     3. **跨模块关系视角（Relation View）**：按已确认的跨模块关系对切出双方段落，核查因果或印证关系是否在双方章节中得到双向准确呼应。
     三路视角检出的阻塞性问题按归属模块路由回原模块作者会话，同步修正判断台账与章节正文，保证“台账与正文同源一致”。
   - **阶段四：综合叙事主线规划与总编分包并列事实核对**：基于定稿台账与跨模块关联规划全局综合主线（`Storylines`），并行生成综合评估与整改建议章节；随后由确定性程序切出 **25 个并列事实核对包（Fact-Check Packets）**，将综合章节每个小节与底层对应的判断台账、对象卡并排放置，逐包核查汇总统计与设备指标的忠实度。

---

### 第 5 章 阶段性实验评估与多场景能力建模（约 2.5 页）

#### 5.1 散文中心范式与台账中心范式的受控对比实验与上下文消融分析
在同一真实配电安全工程数据集（包含 63 张现场巡检与红外测温图像、316 条标准化检测记录、38 个行业规程知识单元）上，本文对**基线散文中心流水线（Prose-Centric）**与**台账中心多视角核验工作流（Ledger-Centric）**，以及台账工作流内部的**全局共享大前缀策略 vs. 角色最小充分上下文策略**进行了受控对比实验：

**表 5-1：不同工作流协同范式与上下文分配策略在同源工程数据集上的定量性能对比**

| 实验对比组别 | 协同与核验机制特征 | 端到端请求次数 | 关键路径墙钟耗时 | 累计总输入 Token | 单轮最大输入 Token | 累计输出 Token (含思考) | 运行费用 (RMB) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **基线组：散文中心流水线 (Prose-Centric)** | 14 角色散文直写 + 多轮分批审查与跨模块卷宗修订 | 584 | 83.6 min | ~2,600 万 | ~11.5 万 | ~110 万 | ¥35.40 |
| **对照消融组 1：台账中心（无正交透镜与关联器）** | 台账先行 + 基础模块写审（未启用三视角与总编分包核对） | 135 | 16.1 min | ~910 万 | ~23.3 万 | ~52 万 | ¥6.36 |
| **对照消融组 2：台账 + 多视角核验（全局共享大前缀）** | 启用双轨关联 + 三视角正交核验 + 25包总编核对；全员继承 22.5 万字公共根会话 | 208 | 24.8 min | 1,917 万 | 48.6 万 | 95 万 | ¥12.21 |
| **本文完整方法：台账 + 多视角核验（角色最小充分上下文）** | **启用双轨关联 + 三视角正交核验 + 25包总编核对 + 按角色最小充分上下文分配** | **167** | **27.3 min** | **612 万 (-68%)** | **18.6 万 (-62%)** | **98 万 (思考占69%)** | **¥13.42** |

通过对上述实验数据的定量拆解，可以得出三项关键实验结论：
1. **台账中心范式显著提升端到端执行效率**：相较于基线散文中心流水线（584 次请求、83.6 分钟、¥35.40），本文台账中心与多视角核验方法将请求次数减少 **71.4%**（降至 167 次），关键路径墙钟耗时缩短 **67.3%**（降至 27.3 分钟），总运行成本降低 **62.1%**（降至 ¥13.42），且全程零失败请求。
2. **角色最小充分上下文策略有效消除分叉子会话膨胀**：对比消融组 2（全局共享大前缀）与本文完整方法可见，让所有子任务盲目继承包含全量材料的公共根会话会导致单轮最大输入膨胀至 **48.6 万 Token**、累计输入达 **1,917 万 Token**；采用角色最小充分上下文分配后，单轮最大输入下降 **61.7%**（降至 18.6 万 Token），累计总输入下降 **68.1%**（降至 612 万 Token）。其中，模块写作平均单轮输入从 32.0 万降至 **7.4 万 Token**，综合统稿从 44.1 万降至 **13.5 万 Token**，三视角核验与总编核对均稳定在 **3.8 万～6.5 万 Token** 的高注意力区间。
3. **双轨跨模块关联与推理思考（Thinking）算力分布特征**：
   - 在跨模块关联消融分析中，跨模块关联器提出的 32 条候选关联被模块作者确认采纳 **27 条（采纳率 84.4%）**，其中 **84%** 连接的是不同物理设备对象（单模块作者仅凭其他模块单行摘要难以主动发现的跨室/跨表耦合），最终去重后的 11 条核心跨模块证据链中有 **10 条由全局关联器贡献**。
   - 在输出 Token 构成分析中，98 万输出 Token 中有 **69%（约 68 万 Token）为模型内部推理思考（Reasoning Tokens）**；思考算力高度集中在正交核验角色——对象视角（97%）、总编事实核对包（96%）、模块视角（93%）与关系视角（91%），而模块初稿生成的思考占比仅为 34%。这表明正交短包核验机制有效将模型算力从“重复预填充长背景（Prefill）”引导至“针对高密度证据包的深度逻辑校验（Decode Thinking）”。

#### 5.2 产出报告的工程事实准确性与质量对比
对散文中心流水线基线产出报告与本文台账中心多视角核验工作流产出报告进行盲审比对，结果如表 5-2 所示：

**表 5-2：散文中心基线范式与本文台账中心多视角核验范式的产出质量对比**

| 评估维度 | 散文中心流水线基线产出 | 本文台账中心与多视角正交核验产出 | 发挥作用的核心设计机制 |
| :--- | :--- | :--- | :--- |
| **事实忠实度与抗幻觉表现** | 出现编造系统外置信度数值（如 `0.65`、`0.0`）、将 `140A` 实测电流误作断路器额定值、漏报柜体测温记录矛盾 | **零伪造指标**；准确区分 `1#变`（PF `0.85`、有功 `159kW`）与 `2#变`（PF `0.97`、有功 `223kW`），显式标注待核实边界 | 结构化台账 `evidence_ids` 强制绑定 + 25 包总编并列事实核对 + 显式弃权状态 |
| **对错误工程公式的识别与纠偏** | **盲目采信**提示中对 10kV 高压柜误套 0.4kV 低压公式算出的错误负载率（`4.26%`、`6.44%`）并写入正文 | **主动识别并纠正公式适用性错误**：指出 10kV 侧不可套用 $\sqrt{3}\times 0.4\text{kV}$，修正为高压侧真实负载率（`71.4%` 与 `96.6%`） | 领域方法规程精确内联 + 模块/对象视角对“电压等级—公式适用性”的交叉物理核验 |
| **跨模块系统级耦合发现能力** | 各章节孤立罗列单一缺陷，缺乏跨专业因果链条 | 构建 **11 条跨模块证据链**（如环境潮湿积尘 + 电缆沟积水无封堵 + 老旧柜无防凝露 + 多回路剩余电流报警 + 维保缺失的五维闭环） | 全局跨模块关联器 + 模块作者确认的双轨关联机制 + 全局叙事主线规划 |
| **物理对象属性与空间层级一致性** | 混淆“同排相邻柜”与“同柜共用接地干线”；综合章节与专业章节柜数统计不一致 | 准确区分 `1#变` 14 面与 `2#变` 13 面低压柜；严格区分“同柜多回路”、“同排相邻柜”与“同系统母线”空间层级 | 物理对象视角（Object View）按设备归集审查 + 总编并列核对包 |

#### 5.3 多场景能力插件（Capabilities）通用性建模
在不修改底层声明式工作流内核与运行时代码的前提下，系统通过插件化定义支撑三类独立的工程与文档分析场景：
1. **通用文档清单合规核查能力（`checklist_review`）**：基于 `create_conversation`（建立文档缓存前缀）$\rightarrow$ `map`（分叉 `fork_conversation` 并行核查各清单项）$\rightarrow$ `upsert_records`（汇总结构化核查表）$\rightarrow$ `fork_conversation`（全局一致性复核）$\rightarrow$ `map`（按阻塞级别过滤并原位返工）$\rightarrow$ `select_records` 的声明式流程，验证原语在通用合规审查中的表达能力。
2. **智慧配电安全多源证据诊断能力（`distribution_reporting`）**：作为重度多源异构工程分析主场景，并在更多配电房工程数据集上开展多样本泛化评估。
3. **独立工业能效评估 / 运行优化调度分析能力**：利用合作单位提供的独立能效管理或运行优化调度数据，接入确定性损耗/电费核算算子或调度优化求解器，通过 `map` 并行单元评估与安全边界核验视角生成分析方案，验证工作流架构在不同电力工程任务上的可迁移性。

---

### 第 6 章 存在的问题与下一步工作计划（约 0.5 页）

1. **当前阶段识别出的边界问题**：在细粒度缺陷归因分析中发现，当上游确定性数据解析脚本在转换原始 Excel 表格时遗漏特定属性列（如部分回路的额定电流/脱扣整定值列未提取），下游多视角 LLM 核验角色由于接收到的均是同一份缺失后的中间表，无法凭空恢复缺失字段。后续需在工作流前端补充确定性输入完备性校验（Input Completeness Gate）。
2. **下一步工作计划**：
   - **2026 年 11 月 — 12 月**：完善前端输入完备性校验，利用更多配电安全工程项目样本开展多样本横向测试，统计关键路径耗时、缓存命中率与核验检出率的分布指标；
   - **2027 年 1 月 — 2 月**：完成独立扩展工程场景（能效管理或运行优化调度）的完整实验评测，完成毕业论文第 1～5 章初稿撰写；
   - **2027 年 3 月 — 5 月**：完成毕业论文第 6～7 章（综合实验评估与消融分析、总结与展望），修订定稿并准备本科毕业论文答辩。

---

## 第三部分：36 篇完整参考文献列表（符合 GB/T 7714 国家标准，可直接用于开题、中期与毕业论文）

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