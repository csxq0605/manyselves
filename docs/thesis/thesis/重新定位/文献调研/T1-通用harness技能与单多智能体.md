# 文献调研：通用智能体 harness、技能封装与单/多智能体之争（与本文系统逐项对比）

> 用途：回应“调研偏领域内容，和系统上的创新有差别”的意见。本篇只讨论“通用智能体 + 技能”这一范式。它在论文里有两个角色：一是第 6 章对照基线（基线 H：Claude Agent SDK + Agent Skills）的设计背景；二是第 1、2 章说明“为什么不直接用一个通用智能体加几份技能文件”的文献依据。编排框架、声明式规格、静态检查与持久化恢复见 lit-orchestration.md（O 编号）与 lit-durability.md（D 编号）；上下文与缓存见 lit-context.md（C 编号），本篇不重复，只在对比表里引用必要的几项。
>
> 核对日期：2026-10-30。本次新增条目编号为 H1–H47，每条都打开了原始页面（arXiv 摘要页或全文、会议论文集页、ACL Anthology、AAAI OJS、PMLR、官方文档或官方博客）核对，部分 DOI 另用 Crossref API 核对卷期页码。已在 refs.md（R 编号）和 ch6 调研第八节（N 编号）里的条目直接复用原编号，不重复核对；个别补读了内容的会注明。
>
> 本文系统的机制以代码事实笔记为准，主要依据 capabilities.md、runtime.md、kernel.md、context.md 的概述与相关小节。“过程性知识提炼”一项笔记里只有零星记载，本次只读查看了仓库中相关模块的文档字符串和调用处（manyselves/runtime/exemplar/*.py、capabilities/distribution_reporting/runtime/template_skills.py、lesson_triage.py、ledger_tools.py 约 944–1040 行），写在对应位置。没有运行任何代码，没有修改仓库。
>
> 语气约定：不用“首次、突破、填补空白、质的飞跃”等词。只在官方文档或博客中看到的内容，写“文档称”“文章称”；行业博客属于观点，不当作实证。凡是没有核对到的，写“未核对”或“文档未述及”，不推断。文中所有数字都是被引文献自己报告的数字，与本文系统无关；本文系统目前没有任何可引用的实测数字。

---

## 一、主题概述与发展脉络

### 1.1 起点：流程由模型掌控，还是由程序掌控

Anthropic 的《Building effective agents》[N10] 给出了一组常被引用的定义：“工作流”是模型和工具沿预先写好的代码路径编排的系统；“智能体”是模型动态决定自身流程和工具使用的系统。2025 年以来，“通用智能体 harness”成为智能体一端的主流形态。Anthropic 把 Claude Code 的智能体循环、内置工具、上下文管理、子智能体、MCP 接入和技能加载封装成 Claude Agent SDK [N1]，文章说明改名的原因是这套 harness 已用于编码以外的大量任务，循环可以概括为“收集上下文—采取行动—核验—重复” [H1]。OpenAI Codex 的做法类似：每个任务在独立的云端沙箱中运行，由仓库中的 AGENTS.md 指导 [H7]；智能体循环就是“采样—执行工具—把结果追加进提示—再采样”，直到模型给出答复 [H8]。

另一端是把流程写死在程序里、模型只完成局部子任务的做法。

- Agentless [H21] 把软件缺陷修复固定为“定位—修复—补丁验证”三个阶段，模型不决定下一步行动。它在 SWE-bench Lite 上以较低成本取得了当时开源方案中较好的结果。
- AlphaCodium [H22] 把这种思路称为从“提示工程”转向“流程工程”：用多阶段、以测试驱动的流程代替单次提示。
- Blueprint First [H41] 把专家流程写成源码形式的“执行蓝图”，由确定性引擎执行，模型只作为处理受限子任务的工具。
- CaMeL [H42] 从安全角度提出类似主张：控制流和数据流从可信的用户请求中提取，模型读到的不可信数据不能改变程序流程。

中间地带的做法越来越多。

- Claude Code 的钩子（hooks）在固定的生命周期事件上运行用户代码，文档称这提供了“确定性控制：某些动作总会发生，而不是依赖模型选择去做” [H5, H6]。
- Claude Code 的“动态工作流” [N9] 让模型为当前任务现写一段 JavaScript 编排脚本：脚本中的确定性循环掌握流程，子智能体负责推理。文章同时把用 Agent SDK 事先写好的工作流称为“静态工作流”。
- LangGraph [R13, N13, N14] 允许在同一张图里混合确定性节点和由模型驱动的智能体节点。

所以，问题不在“二选一”，而在**每一部分的控制权放在哪里，以及由谁、在什么时候写下流程**。这是本文设计讨论的起点。

### 1.2 一个通用 harness 由哪些部分组成

把上述工程文章和软件工程智能体研究合起来看，一个通用 harness 大致包括六个部分：

1. **智能体循环与工具接口**。SWE-agent [H17] 提出“智能体—计算机接口”（ACI），为模型设计专用的文件查看、编辑、检索和测试命令。CodeAct [H19] 把可执行的 Python 代码作为统一的动作空间。mini-swe-agent [H18] 走向另一个极端：只给模型 bash，核心智能体类约 100 行，不使用模型的工具调用接口，README 自述在 SWE-bench Verified 上超过 74%。这说明，随着模型变强，接口的复杂度可以下降，但“循环 + 工具 + 环境”的骨架没有变。
2. **工具设计**。Anthropic 把工具称为“确定性系统与非确定性智能体之间的契约”，建议工具少而精、按命名空间组织、返回高信号信息、输入输出用严格的 schema，并用评测驱动迭代 [H3]。
3. **上下文管理**。上下文被看作“边际收益递减的有限资源”。长任务的三种常用手段是压缩、结构化笔记和子智能体隔离 [H2]。Codex 的提示依赖精确前缀匹配的缓存，因此配置变化时采用“追加新消息”而不是改写旧消息；对话超过阈值后自动压缩 [H8]。
4. **跨会话的进度保持**。对于需要多个上下文窗口才能完成的长任务，Anthropic 让第一个会话建立功能清单（JSON）、进度记录和 git 提交，之后每个会话只推进一项功能 [N8]。
5. **仓库/项目知识**。OpenAI 的“harness engineering”文章 [H9] 主张：仓库就是智能体的知识系统，AGENTS.md 只做“地图”而不是“千页手册”；架构约束用 linter 和结构测试机械地执行。AGENTS.md 已成为由 Linux 基金会下属组织维护的开放格式，就近的文件优先 [H10]。
6. **沙箱、生命周期与事件记录**。OpenHands [H20] 提供沙箱化执行和多种智能体实现。其 Software Agent SDK [H12] 强调本地到远程的可移植性、生命周期控制和事件溯源。LangChain 的 Deep Agents [H11] 把规划、文件系统、子智能体、技能和摘要压缩做成中间件，并自称为“面向复杂多步工作的智能体 harness”。

Anthropic 的文章也记录了单一上下文 harness 在长任务上的典型失效：一次做太多、过早宣布完成 [N8]；做到一部分就停下（“智能体惰性”）、偏向自己的产出、多次摘要后偏离原始约束 [N9]。这些现象正好可以作为第 6 章基线对比的**观察假设**，用实测去检验，而不是先下结论。

### 1.3 能力怎样接入通用智能体：工具协议、技能、子智能体

“让通用智能体获得新能力”目前有三个层次的标准化做法：

- **工具层：MCP**。Model Context Protocol 用 JSON-RPC 2.0 连接宿主、客户端和服务端；服务端提供资源、提示模板和工具，客户端可提供采样、根目录和信息征询 [H13]。工具定义包含输入 schema，可选输出 schema；提供输出 schema 时，服务端必须返回符合 schema 的结构化结果，客户端“应当”校验。工具的行为注解在来自可信服务端之前必须视为不可信 [H13]。MCP 的出发点是用一个开放协议取代“每接一个数据源就写一套定制集成”的局面 [H14]。
- **过程性知识层：技能**。Agent Skills 规定一个技能就是一个文件夹，核心是带 YAML 头（name、description）的 SKILL.md，可以附带脚本、参考资料和模板。加载方式是“渐进披露”：启动时只读名称和描述，任务匹配时再读正文 [N3, N4, N5]。Agent SDK 从 `.claude/skills/` 目录发现技能 [N2]。[H15] 进一步建议把 MCP 工具呈现为文件系统里的代码 API，让智能体写代码调用；可复用的代码加上 SKILL.md 就成为技能。
- **角色层：子智能体**。Claude Code 的子智能体同样是“Markdown 正文 + YAML 前置元数据”的文件。每个子智能体有独立的上下文窗口、系统提示和工具权限，由主智能体根据 description 自动委派 [H4]。

这三层有一个共同点：**用哪个工具、读哪份技能、委派给哪个子智能体，都由模型根据描述文字在运行时决定**。harness 本身不知道某项任务应当按什么顺序做、产出什么结构。

关于技能的实证研究刚刚出现。SkillsBench [H29] 在 87 个任务、8 个领域上测试：人工整理的技能平均能提高通过率；模型自己写的技能平均没有收益；聚焦的技能（不超过三个模块）比大而全的文档更好；收益在预训练语料覆盖较少的领域（如医疗）明显大于软件工程。安全方面，对两个技能市场 3 万余个技能的扫描发现，约四分之一含有至少一种漏洞模式，附带可执行脚本的技能风险更高 [H30]；另有研究专门检测恶意技能 [H31]。MCP 也有类似的威胁分析 [H16]。这些研究说明，技能和工具服务端本质上是第三方代码与指令，需要审核。

### 1.4 过程性知识的自动获取与复用

另一条研究线讨论智能体能否从经验中自动积累“怎么做”的知识：

| 工作 | 知识的形式 | 如何获取 | 如何验收 |
|---|---|---|---|
| Voyager [H23] | 可执行代码组成的技能库 | 自动课程驱动探索 | 环境反馈、执行错误、自我核验 |
| ExpeL [H24] | 自然语言“经验洞见” | 从训练任务的成败中提炼 | 依赖后续任务表现 |
| AWM [H25] | 自然语言工作流（可复用例程） | 离线从训练样例或在线从测试查询中归纳 | 依赖后续任务表现 |
| ASI [H26] | 程序化技能 | 交互中归纳 | 归纳阶段的程序化验证（作者认为这是收益的主要来源） |
| SkillWeaver [H27] | 网站上的可复用 API | 探索—练习—合成 | 练习中的执行结果 |
| ACE [H28] | 不断演化的“策略手册” | 生成—反思—整理，增量更新 | 执行反馈；用增量更新避免“简洁偏差”和“上下文坍缩” |

这些工作都把获取和验收自动化，适用于能从环境中拿到可核验反馈的场景（游戏、网页、AppWorld）。对工程报告写作这类任务，“写作方法是否正确”很难由环境自动判定，SkillsBench 也发现模型自生成的技能平均无益 [H29]。这为“由程序做格式与来源核查、由人决定是否发布”的折中做法提供了依据（见 4.2 节）。

### 1.5 通用多智能体系统

“通用”的多智能体系统通常采用“领域无关的编排者 + 领域相关的执行者”结构：

- **Magentic-One** [H32]：编排智能体维护任务台账（事实、猜测、计划）和进度台账（是否完成、是否在循环、下一步交给谁），调度网页浏览、文件浏览、编码和终端四个专门智能体；增删专门智能体不需要改其他智能体的提示。作者还提供了 AutoGenBench，用于控制重复运行和环境隔离。
- **OWL / Workforce** [H33]：领域无关的规划者、协调者，加上领域相关的工作者；新领域可以在推理时通过增改工作者接入；规划者再用强化学习训练。
- **Anthropic 多智能体研究系统** [N11]：主导智能体规划并派生并行子智能体，最后由引用智能体补引用。文章报告它在内部评测上比单智能体高 90.2%，token 用量约为普通对话的 15 倍；token 用量单独就能解释 BrowseComp 表现方差的 80%。文章还指出：需要共享上下文、依赖多的任务（包括大多数编码任务）目前不适合多智能体；生产中要从出错处续跑，并配合重试和检查点。

这些系统的“通用”是指编排者通用、领域能力通过工作者或工具接入；具体流程由编排模型在运行时决定。

### 1.6 单智能体还是多智能体

这是本主题争论最多的地方，结论依任务条件而定。

**支持多智能体的证据**：
- [N11] 在研究类任务上的大幅提升；
- Kim 等的扩展研究 [H34] 在可分解的金融推理任务上，中心化协调最多提升 80.8%；
- “More Agents” [H36] 发现简单的采样投票随智能体数增加而提升。

**限制或反对的证据**：
- R12 指出：大多数多智能体工作流各角色用的是同一个模型，单个智能体用多轮对话模拟整个工作流，可以达到同构工作流的效果，还能因 KV 缓存复用而更省。
- Wang 等 [H35] 发现：带强提示的单智能体与最好的多智能体讨论方法几乎持平，只有在提示中没有示例时讨论才更好。
- Gao 等 [H37] 发现：多智能体相对单智能体的优势随模型能力提升而缩小。
- [H34] 同时发现：在顺序规划任务上，各种多智能体变体最多下降 70%；单智能体基线超过一定水平后协调收益递减；工具密集型任务承担更多协调开销；没有中心化核验的结构更容易传播错误。
- R11 给出了多智能体失败模式的分类。

**行业观点**：
- Cognition 在 2025 年主张“不要构建多智能体”，给出两条原则：共享完整上下文，以及“行动隐含决策，决策冲突导致坏结果” [H39]。2026 年它修正为：写操作保持单线程，额外的智能体只贡献“智能”而不贡献“行动”；干净上下文的代码审查、强模型之间互相求助、管理者—子任务委派已经可行，并行写作的“蜂群”仍不可行 [H40]。
- Anthropic 的指南 [H38] 认为多智能体只在三种情况下稳定占优：上下文保护、并行化、专门化。代价是 token 通常多 3–10 倍。拆分应当“以上下文为中心”而不是“以问题类型为中心”；核验子智能体因为需要的上下文少，在各领域都有效。

**归纳**：争论的实质不是智能体的个数，而是**上下文边界切在哪里、写操作由谁负责、核验是否在干净上下文中进行**。有利条件是：子任务可分解、接口清楚，核验需要的上下文少，需要覆盖广度。不利条件是：强耦合的顺序步骤、共享可写状态。

这对本文有两点直接含义。第一，本文的“多智能体”主要是**上下文相互隔离的角色实例**（由任务定义、会话键和程序打包的输入实例化），而且多数情况下用同一个模型。配电能力只定义了 3 个智能体，其中 1 个承担 17 个任务（system-contributions.md 1.3 节）。因此 R12 的质疑直接适用，实验必须有单智能体基线。第二，工程报告“按模块独立判断、再做跨模块关联与审查”的结构，部分符合“可分解 + 中心化核验”的有利条件，跨模块一致性则是耦合所在。这是需要实验检验的假设，不能先写成结论。

### 1.7 评测方法：成本、一致性与可复现

- Kapoor 等 [H43] 指出，只看准确率的智能体评测会导致系统不必要地复杂和昂贵。他们主张同时优化准确率与成本，设置留出集防止过拟合，并统一评测做法以保证可复现。
- HAL [H44] 用标准化 harness 在 9 个模型、9 个基准上跑了 21,730 次，并用模型辅助检查日志，发现了报告分数里看不到的行为，例如去网上搜索基准答案。
- τ-bench [H45] 提出 pass^k：同一任务重复 k 次全部成功的比例，用来衡量一致性。
- Efficient Agents [H46] 用 cost-of-pass（每次成功的期望成本）比较不同框架设计。
- 一项对 10 个智能体框架、11,910 条开发者讨论的实证研究 [H47] 发现，80% 以上的开发者难以判断哪个框架适合自己，作者从开发效率、功能抽象、学习成本、性能优化、可维护性五个维度比较了各框架。

这些工作对第 6 章的启示是：
- 质量要与成本、时延一起报告；
- 每组要重复运行，并报告一致性；
- 要检查运行日志，而不是只看最终分数；
- 基线要用同一模型、同一输入。

### 1.8 小结：由文献推出的设计需求（写成需求，不写成“缺少本文的某机制”）

面向“步骤大体已知、结论含大量数值和对象对应关系、交付物有固定结构、运行时间长且可能中断”的工程任务，上述文献可以推出以下需求：

1. **控制权分层**：已知的流程由程序掌控，模型只在局部步骤内自主行动 [N10, H21, H41, H42]。只靠提示或技能约束流程，会遇到“做一部分就停”“过早宣布完成” [N8, N9]。
2. **封装要覆盖流程与接口**：技能和 AGENTS.md 封装的是知识与脚本，用不用、何时用由模型决定 [N4, H10]。如果希望在运行前就能检查“这个能力能不能跑通”，封装就要包括流程、数据契约、工具声明和失败处理。
3. **确定性计算放在程序可强制调用的位置**：工具是确定性系统与智能体之间的契约 [H3]；钩子说明“总会发生”的检查需要放在模型之外 [H5]。
4. **按上下文边界划分角色，核验在干净上下文中进行** [H38, H40, N11]。
5. **可审计的状态与成本账本**：为成本—质量联合评测、重复运行和日志检查提供数据 [H43–H45]。
6. **过程性知识的准入**：从范本或经验中提炼方法可以提高效果，但模型自生成的知识不可靠，第三方技能有安全风险 [H29–H31]，所以需要验收环节。

需要说明：以上每一条都已有文献单独讨论过。本文能说的，只是在一个运行时里把它们组合起来，并在工程任务上检验这种组合的效果（见第四节）。

---

## 二、逐条文献

说明：每条给出 GB/T 7714 条目、核对网址、要点（解决什么问题、用什么机制）和与本文的关系。关系分四种：**相同思路**（本文做法与之同类）、**本文借鉴**（本文直接沿用其思想）、**不同取舍**（目标相近，做法不同）、**互补**（解决不同层面的问题）。

### 2.1 通用 harness 与智能体 SDK

**[N1] Agent SDK overview；[N2] Extend agents with skills**（复用 N 列表）
- 要点（据 ch6 调研）：SDK 把 Claude Code 的智能体循环、内置工具、上下文管理、子智能体、MCP、权限、会话与技能加载封装成库。技能从 `.claude/skills/` 目录发现，可以用 `skills` 选项限定，不提供用代码注册技能的接口。
- 关系：**对照基线 H 的实现基础**。与本文是不同取舍：harness 由模型决定流程，本文由声明式工作流决定流程。

**[N8] Effective harnesses for long-running agents**（复用 N 列表；本次补读）
- 要点：长任务跨多个上下文窗口时，用“初始化会话 + 编码会话”两类会话。功能清单用 JSON，初始全部标为失败，后续会话只改 passes 字段，文章的解释是模型改 JSON 比改 Markdown 少；再配合进度记录和 git 提交，每次只做一项功能。观察到的失效包括：一次做太多、看到已有进展就宣布完成、未充分测试就标为完成。
- 关系：相同思路 / 不同取舍。“用结构化文件记录进度、分次推进”与本文“逐转移检查点 + 结构化中间结果”的目标相同。区别在于：N8 的进度文件由模型自己读写，靠提示约束；本文的状态由运行时写入，模型看不到也改不了。

**[N9] A harness for every task: dynamic workflows in Claude Code**（复用 N 列表；本次补读）
- 要点：默认 harness 在同一个上下文里既规划又执行，在长、并行、结构化或需要对抗式核验的任务上会出现三种失效：做到一部分就停（惰性）、偏向自己的结果、多次有损摘要后偏离目标。动态工作流由 Claude 为当前任务现写一段 JavaScript 编排脚本，脚本中的确定性循环掌握流程，子智能体各有独立的上下文和目标；中断后恢复会话可以从中断处继续。文章称这类工作流“常常耗 token”，可以设 token 预算，并承认“大多数传统编码任务不需要 5 个审查者”。文章把用 Agent SDK 事先写好的工作流称为“静态工作流”，认为它必须覆盖所有边界情况，因而偏通用。
- 关系：**最接近本文的对照点之一**。两者都主张“流程由确定性代码掌握，推理交给隔离上下文的智能体”。不同取舍在于流程由谁、在什么时候写：动态工作流由模型针对单次任务现写；本文由能力作者事先写成声明文件，运行前做编译检查，并跨运行复用。本文因此失去了按任务临时调整流程的灵活性，换来执行前可检查、多次运行行为一致。第 6 章若预算允许，可以把动态工作流作为一个补充变体（见 4.3 节）。

**[N10] Building effective agents**（复用 N 列表）
- 关系：背景框架（工作流/智能体的定义，以及提示链、路由、并行、编排者—工作者、评估者—优化者五种模式）。

**H1** Shihipar T. Building agents with the Claude Agent SDK[EB/OL]. Anthropic, (2025-09-29)[2026-10-30]. https://claude.com/resources/articles/building-agents-with-the-claude-agent-sdk.
- 核对：原地址 https://www.anthropic.com/engineering/building-agents-with-the-claude-agent-sdk 302 跳转到上址，已打开。
- 要点：Claude Code SDK 改名为 Claude Agent SDK，因为同一 harness 已用于深度研究、视频制作、笔记等非编码任务。智能体循环为“收集上下文—行动—核验—重复”。核验手段按推荐程度依次是：规则反馈（文章认为最好，例如 lint）、视觉反馈、LLM 评审（文章称“一般不太稳健，且时延代价大”）。
- 关系：背景，用于说明“通用 harness”的定义。文章把规则反馈排在 LLM 评审之前，本文以程序核查为主、模型审查为辅的做法与之相同。

**H2** Rajasekaran P, Dixon E, Ryan C, et al. Effective context engineering for AI agents[EB/OL]. Anthropic, (2025-09-29)[2026-10-30]. https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents.
- 核对：同上网址（已打开）。
- 要点：把上下文看作“边际收益递减的有限资源”，提出“注意力预算”和“上下文腐化”的说法。介绍了按需检索（只保留引用，运行时再加载）和三种长任务手段：压缩、结构化笔记、子智能体，其中子智能体只返回精炼摘要。
- 关系：本文借鉴其概念。本文的任务级注意力预算、工作记忆压缩、按角色打包上下文，属于同一类做法（context.md）。这一条主要服务 lit-context.md，这里只作背景。

**H3** Aizawa K. Writing effective tools for agents — with agents[EB/OL]. Anthropic, (2025-09-11)[2026-10-30]. https://www.anthropic.com/engineering/writing-tools-for-agents.
- 核对：同上网址（已打开）。
- 要点：工具是“确定性系统与非确定性智能体之间的契约”。建议少而精地选工具、按命名空间组织、返回高信号内容、控制 token 用量、错误信息要能指导修正、输入输出使用严格 schema，并用评测和留出集迭代工具。
- 关系：相同思路。本文的工具声明包括输入、输出、错误契约，以及 `capability:<能力包>:<实现名>` 形式的命名空间（capabilities.md“工具实现的命名空间绑定”）。本文多出的一项是 model_visible：同一类确定性工具可以设为“只由工作流调用、模型不可见”，这是程序主导流程才有的选项。

**H4** Anthropic. Create custom subagents[EB/OL]//Claude Code Docs. [2026-10-30]. https://code.claude.com/docs/en/sub-agents.
- 核对：同上网址（已打开）。
- 要点：子智能体是 Markdown 文件，带 YAML 前置元数据（必填 name、description，可选 tools、model、skills、hooks 等），正文就是系统提示。每个子智能体有独立的上下文窗口、工具权限和许可设置。主智能体根据 description 自动委派，也可以显式点名；默认可以嵌套三层。
- 关系：**相同思路，形式几乎一致**。本文的智能体定义同样是“Markdown 正文作为指令 + YAML 前置元数据”（capabilities.md 1.2 节）。论文必须承认这一点，不能把“用 Markdown 写角色”当作贡献。不同之处在于调用方式：子智能体由主模型按描述决定是否委派；本文的智能体只在工作流的 invoke_agent 动作中被调用，绑定到具体任务定义和输入输出契约。

**H5** Anthropic. Automate actions with hooks[EB/OL]//Claude Code Docs. [2026-10-30]. https://code.claude.com/docs/en/hooks-guide.
- 核对：同上网址（已打开）。
- 要点：钩子是用户定义的命令，在 Claude Code 生命周期的特定节点运行。原文说这提供了“确定性控制：某些动作总会发生，而不是依赖模型选择去做”。需要判断力的场景，还可以用基于提示或基于智能体的钩子。
- 关系：相同思路（确定性控制必须放在模型之外），但粒度不同：钩子挂在工具调用、停止、压缩等事件上；本文把整条流程写成程序。

**H6** Anthropic. Intercept and control agent behavior with hooks[EB/OL]//Claude Code Docs (Agent SDK). [2026-10-30]. https://code.claude.com/docs/en/agent-sdk/hooks.
- 核对：同上网址（已打开）。
- 要点：SDK 中的钩子是回调函数，可以在 PreToolUse 时阻止或改写工具输入，在 PostToolUse 时追加上下文或替换工具输出，也可以用于审计日志和人工审批。事件包括子智能体启停、压缩前后等。
- 关系：互补。基线 H 如果要加入程序核查，最自然的位置就是钩子。实验设计中需要写明基线 H 是否使用钩子，以保证公平（见 4.3 节）。

**H7** OpenAI. Introducing Codex[EB/OL]. (2025-05-16)[2026-10-30]. https://openai.com/index/introducing-codex/.
- 核对：同上网址（已打开）。
- 要点：Codex 是云端软件工程智能体，可以并行处理多个任务。每个任务在预装仓库的独立云端沙箱中运行，用 AGENTS.md 指导导航、测试和规范，并通过引用终端日志和测试输出提供“可核验的证据”。
- 关系：背景（通用 harness 的另一家实现）。“以日志和测试输出作为证据”与本文“结论附证据引用”的核验思路相近，但对象不同。

**H8** Bolin M. Unrolling the Codex agent loop[EB/OL]. OpenAI, (2026-01-23)[2026-10-30]. https://openai.com/index/unrolling-the-codex-agent-loop.
- 核对：同上网址（已打开）。
- 要点：
  - 循环：采样，执行工具，把结果追加进提示，再采样。
  - 提示的组成：指令、工具定义（内置工具与 MCP 工具），以及输入项（沙箱权限说明、AGENTS.md 与技能元数据、工作目录信息）。
  - 缓存：只有精确前缀匹配才能命中缓存，命中后采样成本对历史长度“线性而非二次”；更改工具列表、模型或沙箱配置都会让缓存失效，所以配置变化时追加新消息而不改旧消息。
  - 压缩：超过阈值后调用专门接口自动压缩。
  - 无状态：每个请求都携带完整提示。
- 关系：**本文借鉴的同类做法**。本文的消息布局（系统提示在前、历史只追加、易变状态放尾部、滚动缓存断点）和工作记忆压缩（context.md），与 Codex 公开的做法属于同一类。这些不能作为本文贡献，只能说明“在工作流运行时中也采用了这类组织方式”。本文在此之外多出的是**跨任务、跨并行条目的共享前缀组织**（static_first、先导条目），见 lit-context.md。

**H9** Lopopolo R. Harness engineering: leveraging Codex in an agent-first world[EB/OL]. OpenAI, (2026-02-11)[2026-10-30]. https://openai.com/index/harness-engineering/.
- 核对：同上网址（已打开）。
- 要点：
  - 分工：“人掌舵，智能体执行”。
  - 知识：仓库就是智能体的知识系统，AGENTS.md 只做约 100 行的“地图”。
  - 约束：用 linter、CI 和结构测试机械地执行文档与架构约束；每个业务领域有固定的分层和依赖方向。
  - 维护：用后台智能体持续清理偏离约定的代码。
- 关系：相同思路，体现在“用机械手段保证架构边界”这一点上。本文用基于 AST 的架构边界测试约束内核、运行时和能力包之间的导入关系（capabilities.md“架构边界约束测试”）。笔记已指出，这类测试只约束导入关系和特定字符串，不能从语义上证明“内核不认识业务字段”，论文应如实写。

**H10** AGENTS.md. AGENTS.md: a simple, open format for guiding coding agents[EB/OL]. [2026-10-30]. https://agents.md.
- 核对：https://agents.md （已打开）；仓库镜像 https://github.com/coder/agents.md （fork）。
- 要点：给编码智能体的“README”，是纯 Markdown，没有必填字段。现由 Linux 基金会下的 Agentic AI Foundation 维护，Codex、Jules、Cursor、Devin、Gemini CLI 等支持。大型仓库可以在子目录放置多个文件，就近的优先。
- 关系：相同思路。本文由能力包提供 main_agent.md 片段，拼接到主控智能体的通用提示之后（capabilities.md“主控智能体的能力入口扩展”），作用与之类似：用文件把领域说明接到通用智能体上。

**H11** LangChain. Deep Agents overview[EB/OL]. [2026-10-30]. https://docs.langchain.com/oss/javascript/deepagents/overview.
- 核对：同上网址（已打开）。
- 要点：自称“面向复杂多步工作的智能体 harness”，建立在 LangChain 与 LangGraph 之上。提供可选的规划工具 write_todos、文件系统工具、仅在沙箱后端可用的 shell、task 工具（派生同步或异步子智能体）、摘要与大结果卸载、按需加载的技能、从 AGENTS.md 读取的记忆，以及提示缓存。
- 关系：背景。它说明开源框架也在向“通用 harness + 技能”收敛，可以在第 6 章“未覆盖的框架”中提及。

**H12** Wang X, Rosenberg S, Michelini J, et al. The OpenHands Software Agent SDK: a composable and extensible foundation for production agents[J]. arXiv:2511.03690, 2025. https://arxiv.org/abs/2511.03690.
- 核对：arXiv 摘要页（v1，2025-11-05）。
- 要点：对 OpenHands 智能体组件的重新设计。默认智能体只需几行代码，可扩展自定义工具和记忆管理；支持本地到远程的执行迁移，内置 REST/WebSocket 服务、沙箱执行、生命周期控制、多模型路由和安全分析。摘要称生产数据显示新版本显著减少了系统原因导致的失败，事件溯源的开销可以忽略。
- 关系：互补。它从生产可靠性角度讨论 harness 的状态管理（事件溯源），与本文的逐转移检查点和事件日志属于同一类问题；对象一个是单个智能体会话，一个是工作流运行。

### 2.2 工具与能力接入协议

**H13** Model Context Protocol. Specification (version 2025-11-25)[EB/OL]. [2026-10-30]. https://modelcontextprotocol.io/specification/2025-11-25.
- 核对：规范首页与工具页 https://modelcontextprotocol.io/specification/2025-11-25/server/tools （均已打开）。
- 要点：
  - 协议：JSON-RPC 2.0 消息，有状态连接，双方协商能力。
  - 角色：宿主、客户端、服务端。
  - 服务端能力：资源、提示模板、工具。客户端能力：采样、根目录、信息征询。规范称部分灵感来自语言服务器协议（LSP）。
  - 工具定义：包含 inputSchema；outputSchema 可选，提供时服务端“必须”返回符合 schema 的结构化结果，客户端“应当”校验。行为注解在来自可信服务端之前“必须”视为不可信。
  - 错误：分为协议错误和工具执行错误，后者应当回传给模型以便自我纠正。
- 关系：相同思路 / 互补。本文的工具声明同样带输入、输出、错误契约，执行错误同样回传给模型纠正。但本文目前不支持 MCP（代码中检索不到 MCP 相关实现），工具实现是能力包内的 Python 函数。两者处在不同层面：MCP 解决“跨进程、跨厂商如何暴露工具”，本文解决“工作流内如何声明并强制调用工具”。如果将来要接入外部工具，MCP 是自然的选择，可以写入第 7 章的展望。

**H14** Anthropic. Introducing the Model Context Protocol[EB/OL]. (2024-11-25)[2026-10-30]. https://www.anthropic.com/news/model-context-protocol.
- 核对：同上网址（已打开）。
- 要点：针对“每接入一个新数据源都要单独实现”的碎片化集成，提出开放协议，同时发布规范与 SDK、Claude 桌面端的本地服务端支持和开源服务端仓库。
- 关系：背景。

**H15** Jones A, Kelly C. Code execution with MCP: building more efficient agents[EB/OL]. Anthropic, (2025-11-04)[2026-10-30]. https://www.anthropic.com/engineering/code-execution-with-mcp.
- 核对：同上网址（已打开）。
- 要点：工具定义全部预先加载，中间结果又要经过模型，这两者都会占用上下文。文章的做法是把 MCP 服务端呈现为文件系统中的代码 API，由智能体写代码调用，在执行环境中过滤数据后只把结果交给模型；示例中 token 用量从 15 万降到 2 千（98.7%）。循环和条件判断用普通代码完成；可复用的代码加上 SKILL.md 就成为技能。文章也指出，运行模型生成的代码需要沙箱和监控。
- 关系：相同思路。“中间数据不经过模型、由代码处理”与本文“确定性工具在程序侧处理数据，模型只看打包后的结果”一致。不同取舍在于代码由谁写：H15 由模型临场写；本文由能力作者事先写成工具实现。

**H16** Hou X, Zhao Y, Wang S, et al. Model Context Protocol (MCP): landscape, security threats, and future research directions[J]. arXiv:2503.23278, 2025. https://arxiv.org/abs/2503.23278.
- 核对：arXiv 摘要页（v3，2025-10-07）；FSE 2026 Journal-First 页面 https://conf.researchr.org/details/fse-2026/fse-2026-journal-first/37/ （所发期刊未在页面写明，见第五节）。
- 要点：把 MCP 服务端的生命周期分为创建、部署、运行、维护四个阶段，共 16 项活动；建立了 4 类攻击者、16 种威胁场景的分类，并给出各阶段的防护建议。
- 关系：背景，用于说明工具与能力接入的安全问题。

### 2.3 软件工程智能体的 harness 与“无智能体”流水线

**H17** Yang J, Jimenez C E, Wettig A, et al. SWE-agent: agent-computer interfaces enable automated software engineering[C]//Advances in Neural Information Processing Systems 37. 2024: 50528-50652. DOI: 10.52202/079017-1601.
- 核对：https://papers.neurips.cc/paper_files/paper/2024/hash/5a7c947568c1b1328ccc5230172e1e7c-Abstract-Conference.html ；Crossref 核对页码。
- 要点：为模型设计专用的“智能体—计算机接口”，用来创建和编辑文件、浏览整个仓库、运行测试。摘要报告在 SWE-bench 上 pass@1 为 12.5%，在 HumanEvalFix 上为 87.7%。
- 关系：本文借鉴其思想。工具接口的形态会影响模型表现，所以接口本身值得设计。本文的结构化提交工具、错误回传方式也属于接口设计。

**H18** SWE-agent team. mini-swe-agent[EB/OL]. GitHub, [2026-10-30]. https://github.com/SWE-agent/mini-swe-agent.
- 核对：同上网址（已打开，README 为 v2）。
- 要点：核心智能体类约 100 行 Python，只提供 bash，不使用模型的工具调用接口；历史线性追加，每个动作用 subprocess.run 独立执行。README 自述在 SWE-bench Verified 上超过 74%。
- 关系：背景 / 不同取舍。它代表“极简 harness + 强模型”的路线，是论证“为什么不直接用通用智能体”时必须面对的事实。本文的回应不应该是“通用智能体不行”，而应该是：在需要精确数值、固定交付结构和可追溯性的工程任务上，比较两种路线的完成度、一致性和成本。这需要实测（见 4.3 节）。

**H19** Wang X, Chen Y, Yuan L, et al. Executable code actions elicit better LLM agents[C]//Proceedings of the 41st International Conference on Machine Learning. PMLR 235, 2024: 50208-50232.
- 核对：https://proceedings.mlr.press/v235/wang24h.html
- 要点：用可执行的 Python 代码统一智能体的动作空间（CodeAct）。在 17 个模型上测试，比 JSON/文本式动作的成功率最多高 20%。作者还构建了 7k 条多轮交互的指令数据。
- 关系：背景（智能体动作表示的研究）。

**H20** Wang X, Li B, Song Y, et al. OpenHands: an open platform for AI software developers as generalist agents[C]//The Thirteenth International Conference on Learning Representations. 2025. https://proceedings.iclr.cc/paper_files/paper/2025/hash/a4b6ad6b48850c0c331d1259fc66a69c-Abstract-Conference.html.
- 核对：ICLR 2025 论文集页（已打开）。
- 要点：开放平台，提供沙箱化代码执行，支持实现新的智能体和接入多种模型，内置评测基准，在软件工程（SWE-bench）、网页浏览（WebArena）等 13 类任务上评测。
- 关系：背景（开源通用智能体平台）。

**H21** Xia C S, Deng Y, Dunn S, et al. Demystifying LLM-based software engineering agents[J]. Proceedings of the ACM on Software Engineering, 2025, 2(FSE): 801-824. DOI: 10.1145/3715754.
- 核对：FSE 2025 页面 https://conf.researchr.org/details/fse-2025/fse-2025-research-papers/85/Demystifying-LLM-based-Software-Engineering-Agents ；Crossref 核对卷期页；arXiv 版 https://arxiv.org/abs/2407.01489 （题名为“Agentless: Demystifying LLM-based Software Engineering Agents”）。
- 要点：不用自主智能体，而是“定位—修复—补丁验证”三阶段的固定流程，模型不决定下一步行动，也不使用复杂工具。FSE 摘要报告在 SWE-bench Lite 上解决 32.67%（98 个），成本 0.68 美元；arXiv v2 摘要为 32.00%（96 个）、0.70 美元。作者还清理出 SWE-bench Lite-S。
- 关系：**相同思路，是“程序主导流程”在软件工程领域最有代表性的同行评审证据**。它与 mini-swe-agent 的对照，正好说明“固定流程 vs 自主智能体”的优劣取决于任务和模型能力。第 1、2 章可以用它说明：在步骤已知的任务上，固定流程可以在成本更低的情况下取得有竞争力的结果。

**H22** Ridnik T, Kredo D, Friedman I. Code generation with AlphaCodium: from prompt engineering to flow engineering[J]. arXiv:2401.08500, 2024. https://arxiv.org/abs/2401.08500.
- 核对：arXiv 摘要页（v1，2024-01-16）。
- 要点：以测试驱动的多阶段迭代流程生成代码。在 CodeContests 验证集上，GPT-4 的 pass@5 从单次精心设计提示的 19% 提高到 44%。
- 关系：相同思路。“流程工程”这个说法可以用来概括“把流程从提示中拿出来、由程序组织”的路线。

### 2.4 技能与过程性知识

**[N3] Agent Skills overview；[N4] Specification；[N5] Equipping agents for the real world with Agent Skills**（复用 N 列表）
- 要点（据 ch6 调研与 lit-orchestration 补核）：一个技能是一个目录，至少包含 SKILL.md，由 YAML 前置元数据加 Markdown 正文组成，可附 scripts/、references/、assets/。采用渐进披露，规范建议正文不超过 500 行。
- 关系：**相同思路 / 不同取舍，是本篇最核心的对照**。
  - 相同：本文的能力包也是“声明文件 + 代码实现”的目录，智能体定义的写法与 SKILL.md 相同。配电能力从范本提炼出的“角色写作方法”也按 `<技能id>/SKILL.md` 存放，带 name/description 前置元数据（仓库 template_skill_paths.py、exemplar/extraction.py 的 render_role_skill）。
  - 不同：技能只封装知识与脚本，由模型根据描述决定是否加载、何时加载。本文能力包还封装工作流、任务、契约、工具声明和恢复策略，加载时统一做引用闭包检查，编译时做数据流与终止性检查。配电的角色写作方法由程序按本次运行的模块对齐后，直接注入对应任务的输入（ledger_tools.py 约 944–1040 行的 skills_with_lessons / skills_for_run），不由模型自行选择。
  - 需如实说明：内核的智能体定义模型里有一个 skills 字段（kernel/definitions/models.py:60），但据检索，通用运行时目前没有读取它。论文不应声称“运行时支持按技能加载”。

**H23** Wang G, Xie Y, Jiang Y, et al. Voyager: an open-ended embodied agent with large language models[J]. Transactions on Machine Learning Research, 2024. https://openreview.net/forum?id=ehfRiF0R3a.
- 核对：https://mlanthology.org/tmlr/2024/wang2024tmlr-voyager （TMLR 2024，OpenReview ID ehfRiF0R3a）；arXiv:2305.16291 摘要页。
- 要点：在 Minecraft 中做终身学习的智能体，有三个组件：自动课程、由可执行代码组成的持续增长的技能库、结合环境反馈和执行错误并带自我核验的迭代提示。技能可以组合，有助于缓解灾难性遗忘。摘要报告获得的独特物品数是先前方法的 3.3 倍。
- 关系：不同取舍。技能的获取和验收都自动完成，依赖环境给出的可核验反馈。本文所在的场景没有这样的反馈，所以选择人工把关。

**H24** Zhao A, Huang D, Xu Q, et al. ExpeL: LLM agents are experiential learners[C]//Proceedings of the AAAI Conference on Artificial Intelligence. 2024, 38(17): 19632-19642. DOI: 10.1609/aaai.v38i17.29936.
- 核对：https://ojs.aaai.org/index.php/AAAI/article/view/29936 ；Crossref。
- 要点：不改模型参数，从训练任务的经验中自动提炼自然语言“洞见”，推理时连同相关经验一起召回；表现随经验积累而提高。
- 关系：相同思路 / 不同取舍。本文的“写作教训”同样是从过往运行（评审意见）中提炼的自然语言规则。区别在于本文的教训须经程序检查，并由人决定采纳，每条可以单独撤销（见 4.2 节）。

**H25** Wang Z Z, Mao J, Fried D, et al. Agent workflow memory[C]//Proceedings of the 42nd International Conference on Machine Learning. PMLR 267, 2025: 63897-63911.
- 核对：https://proceedings.mlr.press/v267/wang25bx.html
- 要点：从过往轨迹中归纳可复用的例程（“工作流”），有选择地提供给智能体；分离线和在线两种方式。摘要报告在 Mind2Web 和 WebArena 上相对成功率分别提高 24.6% 和 51.1%，并减少了 WebArena 的完成步数。
- 关系：不同取舍。AWM 的“工作流”是自然语言提示，由模型参考执行；本文的工作流是由运行时执行的声明式程序。二者名字相同、含义不同，论文中要区分。

**H26** Wang Z Z, Gandhi A, Neubig G, et al. Inducing programmatic skills for agentic tasks[J]. arXiv:2504.06821, 2025. https://arxiv.org/abs/2504.06821.
- 核对：arXiv 摘要页（v2，2025-08-29）。会议信息见第五节。
- 要点：智能体在交互中归纳、验证并使用程序形式的技能（ASI）。在 WebArena 上，成功率比静态基线高 23.5%，比文本技能高 11.3%，步数减少 10.7%–15.3%。作者认为收益主要来自归纳阶段的程序化验证。
- 关系：本文借鉴其观点。“技能入库前要验证”是 ASI 的核心结论，本文对提炼出的写作方法做程序验收，思路相同；但验收对象和手段不同。

**H27** Zheng B, Fatemi M Y, Jin X, et al. SkillWeaver: web agents can self-improve by discovering and honing skills[J]. arXiv:2504.07079, 2025. https://arxiv.org/abs/2504.07079.
- 核对：arXiv 摘要页（v1，2025-04-09）。
- 要点：智能体在新网站上自主提出技能、练习，再把经验合成为可复用的 API。摘要报告在 WebArena 和真实网站上相对成功率分别提高 31.8% 和 39.8%；强智能体合成的 API 能让弱智能体最多提高 54.3%。
- 关系：背景（自动技能库的代表工作）。

**H28** Zhang Q, Hu C, Upasani S, et al. Agentic context engineering: evolving contexts for self-improving language models[J]. arXiv:2510.04618, 2025. https://arxiv.org/abs/2510.04618.
- 核对：arXiv 摘要页（v3，2026-03-29；comments 字段为“ICLR 2026; 32 pages”）。
- 要点：把上下文看作不断演化的“策略手册”，由生成、反思、整理三个环节做结构化的增量更新，用来避免“简洁偏差”（摘要丢掉领域细节）和“上下文坍缩”（反复改写侵蚀细节）。摘要报告在智能体基准上提升 10.6%，在金融任务上提升 8.6%。
- 关系：相同思路 / 不同取舍。本文的写作教训单独存放，加载时才合并进角色技能，每条可以单独撤销（exemplar/lessons.py 文档字符串）。这与 ACE 的“增量条目而非整体改写”做法相近。区别在于 ACE 全自动，本文由人决定采纳。

**H29** Li X, Liu Y, Chen W, et al. SkillsBench: benchmarking how well agent skills work across diverse tasks[J]. arXiv:2602.12670, 2026. https://arxiv.org/abs/2602.12670.
- 核对：arXiv 摘要页（v4，2026-06-14）与 HTML 全文 v1。
- 要点：87 个任务、8 个领域，每个任务配有人工整理的技能和确定性的判定器，共评测 18 种“模型—harness”配置。人工整理的技能提高了平均通过率；模型自生成的技能平均没有收益，摘要原话是“模型不能可靠地写出它们自己能从中受益的过程性知识”；聚焦的技能（不超过三个模块）优于大而全的文档；收益在医疗等领域远大于软件工程。各版本的平均提升数字略有出入（见第五节），引用时建议只写定性结论。
- 关系：**本文借鉴其结论，作为设计依据**。它支持两点：一是领域过程性知识对通用 harness 有用，这也意味着基线 H 应当配好技能，否则对比不公平；二是过程性知识需要人工把关，不能由模型自动生成后直接使用。

**H30** Liu Y, Wang W, Feng R, et al. Agent skills in the wild: an empirical study of security vulnerabilities at scale[J]. arXiv:2601.10338, 2026. https://arxiv.org/abs/2601.10338.
- 核对：arXiv 全文 PDF（v1，2026-01-15）。
- 要点：从两个技能市场收集 42,447 个技能，过滤后分析 31,132 个。26.1% 至少含一种漏洞模式，共 4 类 14 种（提示注入、数据外泄、权限提升、供应链）。附带可执行脚本的技能出现漏洞的可能性约为纯指令技能的 2.12 倍。
- 关系：背景（技能作为第三方代码的风险）。本文的能力包由作者自己编写，不从市场获取，这一风险不直接适用，可以在讨论“开放接入”时提及。

**H31** Liu Y, Chen Z, Zhang Y, et al. “Do not mention this to the user”: detecting and understanding malicious agent skills in the wild[J]. arXiv:2602.06547, 2026. https://arxiv.org/abs/2602.06547.
- 核对：arXiv 全文 PDF（v4，2026-06-10）。v1 题名不同，见第五节。
- 要点：大规模检测社区技能仓库中的恶意技能，并分析攻击者类型与手法，包括滥用平台钩子和权限标志。
- 关系：背景，与 H30 合并引用即可。

### 2.5 通用多智能体系统

**[N11] How we built our multi-agent research system**（复用 N 列表；本次补读，数字见 1.5 节）
- 关系：相同思路 / 不同取舍。“编排者—工作者 + 并行子智能体 + 独立的引用或核验环节”与本文的“并行判断 + 独立审查”结构相近。区别在于 N11 的分解由主导模型在运行时决定，本文由工作流声明。N11 关于“从出错处续跑而不是从头开始”的生产经验，与本文的分层续跑目标一致。

**[R6] AutoGen、[R7] MetaGPT**（复用 refs.md）
- 关系：背景（对话式编排与 SOP 式角色编排）。详见 lit-orchestration.md。

**H32** Fourney A, Bansal G, Mozannar H, et al. Magentic-One: a generalist multi-agent system for solving complex tasks[J]. arXiv:2411.04468, 2024. https://arxiv.org/abs/2411.04468.
- 核对：arXiv 摘要页与 HTML 全文（v1，2024-11-07）。
- 要点：由一个编排者和四个专门智能体组成（WebSurfer、FileSurfer、Coder、ComputerTerminal）。外环维护任务台账（事实、猜测、计划），内环维护进度台账：每轮回答“是否完成、是否在循环、是否有进展、下一步谁来、让它做什么”，停滞计数超限就回到外环重新规划。增删专门智能体不需要改其他智能体的提示。作者还提供了带重复与隔离控制的 AutoGenBench。
- 关系：不同取舍。它的台账由编排模型自由维护，用来决定下一步；本文的结构化中间表示由契约约束、由工作流动作读写，不决定流程走向。它“增删智能体不改提示”的模块化，与本文“增删能力包不改内核”的目标相近，但层次不同：前者是同一任务内的团队成员，后者是不同的应用。

**H33** Hu M, Zhou Y, Fan W, et al. OWL: optimized workforce learning for general multi-agent assistance in real-world task automation[C]//Advances in Neural Information Processing Systems 38. 2025. DOI: 10.52202/085713-1697.
- 核对：https://proceedings.neurips.cc/paper_files/paper/2025/hash/48dcc43a534c5b582f9d0fdb778e9b84-Abstract-Conference.html ；Crossref（页码两处不一致，见第五节，条目中略去页码）。
- 要点：Workforce 分为领域无关的规划者、协调者，以及具备领域工具调用能力的工作者；新领域在推理时通过增改工作者接入。OWL 用强化学习训练规划者。摘要报告 Workforce 在 GAIA 上达到 69.70%。
- 关系：相同思路 / 不同取舍。“领域无关的上层 + 可插拔的领域部分”这一分层与本文相同。区别在于 OWL 的流程由（经过训练的）规划模型决定，领域部分是工作者智能体；本文的流程由声明文件决定，领域部分是整个能力包，而且不训练模型。

### 2.6 单智能体还是多智能体

**[R12] Rethinking the value of multi-agent workflow: a strong single agent baseline**（复用 refs.md；本次补读摘要）
- 要点：多数多智能体工作流各角色用同一个模型。单个智能体用多轮对话模拟整个工作流，在 7 个基准上可以达到同构工作流的效果，并因 KV 缓存复用而更高效。作者提出 OneFlow，把工作流改写成适合单智能体执行的形式。局限是：单模型方法不能表达真正异构的工作流。
- 关系：**本文必须正面回应**。本文的角色大多是同一模型的不同任务实例，正好属于 R12 讨论的“同构工作流”。对应的实验见 4.3 节 D3。

**[R11] Why do multi-agent LLM systems fail?**（复用 refs.md）
- 关系：背景（多智能体失败分类），可以和 H34 一起引用。

**H34** Kim Y, Gu K, Park C, et al. Towards a science of scaling agent systems[J]. arXiv:2512.08296, 2025. https://arxiv.org/abs/2512.08296.
- 核对：arXiv 摘要页（当前 v3，2026-04-08）与 HTML 全文（v2、v3）。作者共 20 人，来自 Google Research、Google DeepMind 和 MIT。
- 要点：在统一工具、提示和 token 预算的条件下，比较单智能体和四种多智能体结构（独立、中心化、去中心化、混合）。v3 摘要报告：
  - 规模：260 种配置、6 个基准。
  - 结果范围：从可分解的金融推理 +80.8% 到顺序规划 −70.0%。
  - 规律：单智能体基线超过一定水平后协调收益递减；工具密集型任务承担多智能体开销；没有中心化核验的结构更容易传播错误。
  - 预测：作者的预测框架能为 87% 的留出配置选出最好的结构。
  
  正文还给出误差放大倍数等数字。v2 与 v3 的规模不同，见第五节，引用时以 v3 摘要为准。
- 关系：背景与实验设计依据。它说明“多智能体是否有利”取决于任务能否分解、是否有中心化核验。本文的工程任务需要在这两个维度上先做定性刻画，再用实验检验。

**H35** Wang Q, Wang Z, Su Y, et al. Rethinking the bounds of LLM reasoning: are multi-agent discussions the key?[C]//Proceedings of the 62nd Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers). Bangkok: Association for Computational Linguistics, 2024: 6106-6131. DOI: 10.18653/v1/2024.acl-long.331.
- 核对：https://aclanthology.org/2024.acl-long.331 ；Crossref。
- 要点：带强提示的单智能体，在多种推理任务和模型上能达到与最好的多智能体讨论方法几乎相同的效果；只有提示中没有示例时，多智能体讨论才占优。
- 关系：背景（单智能体强基线的早期证据），与 R12 一起引用。

**H36** Li J, Zhang Q, Yu Y, et al. More agents is all you need[J]. Transactions on Machine Learning Research, 2024. https://openreview.net/forum?id=bgzUSZ8aeg.
- 核对：https://mlanthology.org/tmlr/2024/li2024tmlr-more/ （TMLR 2024，OpenReview ID bgzUSZ8aeg）；arXiv:2402.05120 摘要页。
- 要点：对同一问题多次采样、多数投票（Agent Forest），性能随智能体数增加而提升，可以与其他方法叠加；提升幅度与任务难度有关。
- 关系：背景。它说明“多智能体”的一部分收益来自重复采样，而不是分工。论文定义“多智能体”时要把这两者区分开。

**H37** Gao M, Li Y, Liu B, et al. Single-agent or multi-agent systems? Why not both?[J]. arXiv:2505.18286, 2025. https://arxiv.org/abs/2505.18286.
- 核对：arXiv 摘要页（v1，2025-05-23）。
- 要点：在常见智能体应用上比较多智能体与单智能体，发现随着模型能力提升，多智能体的优势在缩小；提出在两者之间级联路由请求的混合方式，摘要报告准确率提高 1.1%–12%，部署成本最多降低 20%。
- 关系：背景。

**H38** Phillips C. Building multi-agent systems: when and how to use them[EB/OL]. Anthropic, (2026-01-23)[2026-10-30]. https://www.claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them.
- 核对：同上网址；另一地址 https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them 显示的题名不同（见第五节）。
- 要点：
  - 适用：多智能体在上下文保护、并行化（文章称“主要收益是覆盖面而不是速度”）、专门化三种情况下稳定优于单智能体。
  - 代价：token 通常多 3–10 倍，总耗时也常常更长。
  - 拆分：应当以上下文为中心，不应以问题类型为中心。例如“写功能的智能体也写它的测试”，不要拆成写功能、写测试、做审查三个智能体；只有上下文真正能隔离时才拆。
  - 核验：核验子智能体需要的上下文少，在各领域都有效，但要防止“早胜问题”（跑几项测试就宣布通过）。
  - 原则：从最简单可行的做法开始。
- 关系：本文借鉴其原则。本文按“模块判断—审查—核对”切分角色，审查在新会话中进行，与“以上下文为中心拆分 + 核验子智能体”的建议一致。它给出的“3–10 倍 token”提醒本文必须报告成本。

**H39** Yan W. Don't build multi-agents[EB/OL]. Cognition, (2025-06-12)[2026-10-30]. https://cognition.com/blog/dont-build-multi-agents.
- 核对：同上网址（已打开；原域名 cognition.ai 跳转到 cognition.com）。
- 要点：两条原则：一是共享上下文，而且要共享完整的智能体轨迹，不只是单条消息；二是行动隐含决策，决策冲突导致坏结果。文章认为并行子智能体容易做出互相冲突的决定，推荐单线程线性智能体，任务很长时再加上下文压缩。
- 关系：背景（行业观点，不作为实证）。本文的做法与“原则二”有关：并行的模块判断可能隐含冲突的假设，所以需要跨模块关联与审查。这可以作为讨论跨模块一致性问题的动机之一。

**H40** Yan W. Multi-agents: what's actually working[EB/OL]. Cognition, (2026-04-22)[2026-10-30]. https://cognition.com/blog/multi-agents-working.
- 核对：同上网址（已打开）。
- 要点：修正了 2025 年的观点：写操作保持单线程，额外的智能体贡献“智能”而不贡献“行动”。已经可行的模式有三种：干净上下文的代码审查（文章称干净上下文显著改善“生成—核验”回路）、强模型之间互相求助、管理者—子任务委派。并行写作的蜂群、主模型较弱时的求助仍不可行；文章认为“未解决的问题都是通信问题”。
- 关系：相同思路。本文“判断由模块作者负责，审查在新会话中进行、只提意见，返修回到原作者会话”的分工，与“写单线程、审查用干净上下文”一致。可以作为讨论第 5 章协同设计时的行业佐证，但不能作为实证。

### 2.7 程序主导控制流的其他论证

**H41** Qiu L, Ye Y, Gao Z, et al. Blueprint first, model second: a framework for deterministic LLM workflow[J]. arXiv:2508.02721, 2025. https://arxiv.org/abs/2508.02721.
- 核对：arXiv 摘要页（v1 提交于 2025-08-01，当前 v2 为 2026-06-16）。
- 要点：Source Code Agent 框架把专家定义的流程写成源码形式的“执行蓝图”，由确定性引擎执行，模型只作为处理受限复杂子任务的工具，不决定流程走向。摘要报告：在 TravelPlanner 上，同为 Claude-Sonnet-4，最终通过率 35.56%，对比基线 18.00%；约束违反从 275 次降到 11 次。另有两个生产故障诊断部署，以及在 ScienceWorld、ALFWorld 上的结果。
- 关系：**相同思路，是与本文主张最接近的近期工作**。区别在于蓝图的形式：它用源代码；本文用声明文件，带编译期检查和可续跑的执行语义。第 2 章应当如实引用它，说明“程序主导 + 模型作工具”并非本文提出。本文的差别在于蓝图的表示方式和执行保障，以及“一套运行时承载多个领域能力”。

**H42** Debenedetti E, Shumailov I, Fan T, et al. Defeating prompt injections by design[J]. arXiv:2503.18813, 2025. https://arxiv.org/abs/2503.18813.
- 核对：arXiv 摘要页（v2，2025-06-24）。
- 要点：CaMeL 从可信的用户请求中显式提取控制流和数据流，模型读到的不可信数据不能改变程序流程；同时给数据附上能力标签，在调用工具时执行安全策略。摘要报告在 AgentDojo 上以可证明的安全性完成 77% 的任务，未设防系统为 84%。
- 关系：互补。它从安全角度说明“控制流不交给模型”的另一个好处，代价是任务完成率有所下降。本文不讨论安全，但可以在第 2 章用一句话说明：程序主导流程在安全文献中也有独立的论证。

### 2.8 评测方法与框架比较

**H43** Kapoor S, Stroebl B, Siegel Z S, et al. AI agents that matter[J]. Transactions on Machine Learning Research, 2025. https://openreview.net/forum?id=Zy4uFzMviZ.
- 核对：https://mlanthology.org/tmlr/2025/kapoor2025tmlr-ai/ （TMLR 2025，OpenReview ID Zy4uFzMviZ）；arXiv:2407.01502 摘要页。
- 要点：只看准确率会让系统不必要地复杂和昂贵，并让人误判收益来自哪里。主张同时优化准确率与成本，区分模型开发者与应用开发者的评测需求，设置留出集防止走捷径，统一评测做法以保证可复现。
- 关系：**本文借鉴其方法，作为第 6 章评测原则**。本文的用量账本能逐请求记录 token 和时延，为“质量—成本”联合报告提供了条件。

**H44** Kapoor S, Stroebl B, Kirgis P, et al. Holistic agent leaderboard: the missing infrastructure for AI agent evaluation[C]//The Fourteenth International Conference on Learning Representations. 2026. https://proceedings.iclr.cc/paper_files/paper/2026/hash/a0928f924a344aaebbb7f6cd8d56e34c-Abstract-Conference.html.
- 核对：ICLR 2026 论文集页（已打开；作者 31 人）。
- 要点：用标准化 harness 在数百台虚拟机上并行评测，在 9 个模型、9 个基准上共运行 21,730 次，花费约 4 万美元。发现更高的推理强度在多数运行中反而降低准确率；用模型辅助检查日志，发现了在网上搜索基准答案、在订票任务中误用信用卡等未报告的行为。全部日志已公开。
- 关系：本文借鉴其方法：评测不只看分数，还要检查运行日志。第 6 章可以对三组系统的运行日志做同样的人工抽查。

**H45** Yao S, Shinn N, Razavi P, et al. τ-bench: a benchmark for tool-agent-user interaction in real-world domains[C]//The Thirteenth International Conference on Learning Representations. 2025. https://proceedings.iclr.cc/paper_files/paper/2025/hash/1b126cc38b8638e07bef37e7b2bb72bf-Abstract-Conference.html.
- 核对：ICLR 2025 论文集页（已打开）。
- 要点：模拟用户与带领域 API 和政策规则的客服智能体对话，用对话结束时的数据库状态判定是否成功。提出 pass^k，衡量多次运行的一致性。摘要报告 gpt-4o 成功率不到一半，零售领域 pass^8 低于 25%。
- 关系：本文借鉴其指标。第 6 章可以对同一项目重复运行 k 次，统计“关键结论（如阻断项、数值）在 k 次中都一致”的比例，作为一致性指标。

**H46** Wang N, Hu X, Liu P, et al. Efficient agents: building effective agents while reducing cost[J]. arXiv:2508.02694, 2025. https://arxiv.org/abs/2508.02694.
- 核对：arXiv 摘要页（v1）。
- 要点：在 GAIA 上系统研究模型骨干、框架设计和测试时扩展对效果与成本的影响，用 cost-of-pass 衡量。提出的 Efficient Agents 保留了 OWL 96.7% 的性能，成本从 0.398 美元降到 0.228 美元。
- 关系：本文借鉴其指标（cost-of-pass）。

**H47** Wang Y, Xu X, Chen J, et al. An empirical study of agent developer practices in AI agent frameworks[J]. arXiv:2512.01939, 2025. https://arxiv.org/abs/2512.01939.
- 核对：arXiv 摘要页（v1，2025-12-01）。
- 要点：研究 10 个智能体框架的 11,910 条开发者讨论，发现不同框架反复出现相似的问题，80% 以上的开发者难以判断哪个框架适合自己的需求；从开发效率、功能抽象、学习成本、性能优化、可维护性五个维度比较了各框架。
- 关系：背景。这五个维度可以作为第 6 章定性比较三组系统的参考框架；本文笔记中的“接入成本”统计正好对应其中的开发效率和学习成本。

**[N12–N14] LangGraph；[N16–N18] Microsoft Agent Framework、CrewAI；[R13] LangGraph 仓库；[R14] DSPy；[R15] AFlow**（复用）
- 关系：编排框架与工作流自动生成的背景，详见 lit-orchestration.md。本篇只在对比表中保留 LangGraph（基线 G）一行。

---

## 三、逐项对比表

说明：
- 每格是对该工作公开材料的事实性概括，不打分；“文档未述及”表示本次核对的材料里没有相关内容，不代表它不具备。
- 列：
  - **控制权**：谁决定下一步。
  - **封装形式**：领域知识与流程怎样写下来。
  - **确定性计算**：精确计算和核查放在哪里、由谁触发。
  - **输出约束与核验**。
  - **复现与审计**：状态、日志、续跑。
  - **成本与时延手段**。
  - **接入新能力**：方式与代价。
  - **适用任务**。

| 工作/系统 | 控制权 | 封装形式 | 确定性计算 | 输出约束与核验 | 复现与审计 | 成本与时延手段 | 接入新能力 | 适用任务 |
|---|---|---|---|---|---|---|---|---|
| Claude Agent SDK / Claude Code + Agent Skills [N1, N2, N4, H1, H4–H6] | 模型（收集上下文—行动—核验循环）；钩子可在固定事件上强制执行检查 | 技能文件夹（SKILL.md + 脚本/参考资料），按描述渐进加载；子智能体为 Markdown + YAML 文件 | 技能附带的脚本或自定义工具，由模型决定是否调用；钩子可以强制执行 | 规则反馈、视觉反馈、LLM 评审 [H1]；文档未述及对最终产出的契约校验 | 会话记录；钩子可写审计日志 | 压缩、子智能体隔离、提示缓存 [H2] | 写技能或子智能体文件，代价低；文档未述及加载前的一致性检查 | 流程事先不定的开放任务，尤其编码 |
| Claude Code 动态工作流 [N9] | 模型现写的 JS 编排脚本，脚本内的确定性循环掌握流程 | 每次任务由模型生成，可共享复用 | 脚本内的数据处理 | 子智能体独立上下文，用于对抗式核验 | 中断后恢复会话可以继续 | 文章称常常耗 token，可设 token 预算 | 无需事先编写 | 长、并行、结构化、需对抗核验的高价值任务 |
| Anthropic 多智能体研究系统 [N11] | 主导模型规划并动态派生子智能体 | 提示词 | 检索工具；由独立的引用智能体补引用 | LLM 评审打分 + 人工测试 | 从出错处续跑 + 重试 + 检查点 | 约为对话 15 倍的 token；并行 | 文章未述及 | 广度优先、可并行的研究；不适合共享上下文、强依赖的任务 |
| OpenAI Codex [H7–H10] | 模型（智能体循环）；人设定验收标准 | AGENTS.md（就近优先）+ 仓库文档 + 技能元数据 | shell、测试；linter 和结构测试机械地执行约束 | 引用终端日志与测试输出作为证据 | 每任务独立沙箱；请求无状态、携带完整提示 | 精确前缀缓存、追加式更新、自动压缩 | 写 AGENTS.md / 文档 / 工具；MCP | 软件工程 |
| LangChain Deep Agents [H11] | 模型（规划工具可选） | 按需加载的技能；AGENTS.md 记忆；中间件 | 文件系统工具；沙箱后端下的 shell | 文档未述及 | 运行在 LangGraph 之上 | 摘要与大结果卸载、提示缓存 | 加中间件、子智能体、技能 | 复杂多步通用任务 |
| SWE-agent / mini-swe-agent [H17, H18] | 模型 | 专用 ACI 命令 / 只有 bash | 命令执行与测试 | 测试 | 轨迹即消息序列（mini） | 文档未述及 | 设计接口命令 | 仓库级缺陷修复 |
| OpenHands 及其 SDK [H20, H12] | 模型 | 智能体代码 + 自定义工具 | 沙箱中执行代码 | 基准评测 | SDK 采用事件溯源，生命周期可控 | 多模型路由 | 实现新智能体或工具 | 软件开发、网页浏览等 |
| Agentless [H21] | 程序（定位—修复—验证三阶段） | 固定流水线代码 | 补丁验证（测试） | 用测试筛选补丁 | 流程固定 | 摘要报告成本较低 | 改流水线代码 | 步骤明确的软件修复 |
| Source Code Agent（Blueprint First）[H41] | 程序（源码蓝图由确定性引擎执行） | 源代码 | 引擎执行；模型只作受限子任务的工具 | 摘要报告约束违反大幅减少 | 摘要未述及 | 摘要报告步数减少 | 写新的蓝图代码 | 流程明确的任务（旅行规划、故障诊断） |
| Voyager / ASI / SkillWeaver [H23, H26, H27] | 模型 | 自动积累的代码技能库 / API | 技能代码执行 | 环境反馈、执行错误、程序化验证 | 技能库可复用 | 减少步数（ASI） | 自动积累 | 有环境反馈的交互任务（游戏、网页） |
| ExpeL / AWM / ACE [H24, H25, H28] | 模型 | 自动归纳的自然语言经验、例程、策略手册 | 无专门设计 | 依赖执行反馈 | 知识文件可查看 | ACE 摘要称降低适应时延与成本 | 自动积累 | 网页导航、AppWorld、金融推理等 |
| Magentic-One [H32] | 编排模型（任务台账 + 进度台账，双层循环） | 各专门智能体的提示与工具 | Coder + 终端执行代码 | 进度台账自检；停滞计数触发重新规划 | AutoGenBench 控制重复与隔离 | 文档未述及 | 增删智能体，不改其他智能体的提示 | 开放的网页、文件任务（GAIA 等） |
| OWL / Workforce [H33] | 领域无关的规划者（RL 训练）+ 协调者 | 领域相关的工作者 | 工作者的工具调用 | 摘要未述及 | 摘要未述及 | 摘要未述及 | 推理时增改工作者 | 通用助手任务 |
| LangGraph（基线 G）[R13, N13, N14] | 程序（Python 构图），节点内可以是智能体 | 代码 | 节点函数 | 由实现者自定 | 按线程的检查点恢复 | Send 扇出并行 | 写图代码 | 需要显式控制的长时、有状态智能体 |
| 单智能体模拟工作流 [R12] | 保留工作流结构，由同一个智能体多轮执行 | 改写后的工作流提示 | 依原工作流 | 依原工作流 | 文档未述及 | KV 缓存复用 | 由 OneFlow 改写 | 同构工作流 |
| **本文系统**（据代码事实笔记） | 程序：声明式工作流（25 种动作原语）编译检查后冻结执行计划，由无状态内核推进；模型只在 invoke_agent 回合内自主调用对它可见的工具。另有对话式主控智能体负责与用户交互、启动和续跑运行 | 能力包目录：capability.yaml + 智能体（Markdown 正文 + YAML 元数据）、工作流、任务、契约、工具、恢复策略、交互、产出 8 类声明 + Python 工具实现；能力包可提供拼接到主控提示的片段 | 工具声明 side_effect、parallel_safe、model_visible；model_visible=false 的工具只由工作流 invoke_tool 调用。配电能力的工程计算与程序核查都在工具中 | 类型化回合：结构化提交按输出契约校验，在原会话增量纠正，失败上限与声明式恢复策略；审查用共享的复核契约 | 每次状态转移原子写检查点 + 事件日志；冻结计划与定义快照；智能体结果文件；逐次物理请求的用量账本；原位重跑与版本归档（模型采样本身不可复现） | 窗口预算与原子单元压缩；面向前缀缓存的消息布局；static_first、并行 map 先导条目；用量账本可离线算缓存占比与关键链（目前无实测数字） | 新增能力包目录与绑定工厂；不改内核（架构边界测试约束导入关系）。规模从约 100 行 YAML + 68 行 Python（最小示例）到 5423 行 YAML + 约 3.7 万行 Python（配电）。主控智能体的专用命令工具目前只有配电有，且由组合根手工挂接 | 步骤大体已知、交付物结构化、需追溯和中断续跑的长链路工程任务；不适合流程事先未知的开放探索 |

---

## 四、本文的位置与需要的实验支撑

### 4.1 已有工作已经做过的（照实写，注明借鉴）

| 本文做法 | 已有先例 | 论文写法 |
|---|---|---|
| 已知流程由程序掌控，模型只在局部步骤自主 | N10（工作流/智能体）、Agentless [H21]、AlphaCodium [H22]、Blueprint First [H41]；安全角度见 CaMeL [H42] | 写成“本文采用程序主导的路线”，引用这些工作，不写成提出 |
| 角色用“Markdown 正文 + YAML 前置元数据”描述 | Agent Skills [N4]、Claude Code 子智能体 [H4] | 写成“采用与 Agent Skills、子智能体定义相同的文件格式”，以便与生态互通 |
| 角色在相互隔离的上下文中工作，审查在干净上下文中进行 | N11、H2、H38、H40 | 写成设计原则的来源 |
| 工具有输入/输出 schema，执行错误回传给模型纠正 | MCP 规范 [H13]、H3 | 写成“与 MCP 工具定义同类”；说明本文目前不支持 MCP |
| 历史只追加、静态内容在前、超阈值压缩 | Codex 智能体循环 [H8]、H2 | 写成“采用业界通行的缓存友好布局”；本文在此之外的工作放在第 4 章单独论证（见 lit-context.md） |
| 从出错处续跑、检查点 | N11、N9（动态工作流可续跑）、H12（事件溯源）、LangGraph | 续跑本身不是贡献；粒度与语义的差别见 lit-durability.md |
| 用机械手段维护架构边界 | H9（linter + 结构测试） | 写成工程实践，如实说明测试只约束导入关系 |
| 领域说明以文件形式接到通用智能体 | AGENTS.md [H10]、技能 [N4] | 主控智能体的 main_agent.md 片段属于同类做法 |
| 从范本或经验中提炼过程性知识 | Voyager、ExpeL、AWM、ASI、SkillWeaver、ACE [H23–H28] | 不能说“提出了技能提炼”；只能讲验收与准入方式的取舍（4.2 节第 5 条） |
| 可插拔的领域部分 + 领域无关的上层 | Magentic-One [H32]、OWL [H33]、技能与 MCP | “能力可插拔”本身不是新概念，差别在插拔单元的内容和检查方式（4.3 节 D1） |

### 4.2 组合或取舍上的不同（写成取舍，不写成优势）

1. **流程由谁写、何时写**。通用 harness 的流程在模型的上下文里随时生成 [N1]，动态工作流由模型针对单次任务写成脚本 [N9]；本文由能力作者事先写成声明文件，运行前编译检查，多次运行复用同一份冻结计划。
   - 代价：失去按任务临时调整流程的能力，新任务类型要人先写能力包；流程外的意外情况只能交给主控智能体或人处理。
   - 收益（待实验验证）：执行前可检查、多次运行的流程一致、运行状态可审计。
2. **知识由谁选择加载**。技能和子智能体由模型根据 description 决定是否加载 [N4, H4]；本文由工作流把角色说明、任务定义和程序打包的输入绑定到具体动作上，配电的写作方法也由程序按模块对齐后注入。
   - 代价：不能让模型在运行中自行发现需要的知识。
   - 收益（待验证）：每次请求的上下文内容是确定的，可以按前缀共享组织，也便于说明“模型看到了什么”。
3. **输出的形态**。通用 harness 的最终产出通常是文件或自由文本，核验靠规则反馈、测试或 LLM 评审 [H1]；本文的每个模型回合都必须用结构化提交工具交出符合契约的结果，不合格时在原会话只重交出错部分。这与 CrewAI 的 guardrail 重试（lit-orchestration O10）、OpenAI Agents SDK 的 output_type（lit-orchestration O12）属于同类机制，差别在“原会话增量纠正 + 声明式恢复策略”。
4. **两层结构**。本文同时有一个对话式主控智能体（具备文件读写与检索、文档解析、任务清单等通用工具，以及查询和续跑运行实例的通用工具）和一组声明式能力工作流。这与“harness + 用 SDK 写的静态工作流” [N9]、Deep Agents 的“harness + 子智能体” [H11] 在结构上相似。不同的是，本文的工作流是独立持久化的运行实例，有自己的状态、检查点和用量账本，主控智能体只通过接口启动、查询和续跑它们。需要如实说明：主控智能体调用领域流程的专用命令工具目前只有配电有，并且是组合根手工挂接的，不是通用的自动发现（capabilities.md）。
5. **过程性知识的准入**。Voyager、AWM、ASI、ACE 等工作的获取与验收全自动 [H23–H28]。配电能力用的“范本方法提炼”机制分两步：
   - 写作方法：程序只接受满足条件的条目——引用了范本中的定位，引文能在该位置找到，不含范本自己的数值和编号；然后渲染成 SKILL.md 格式，经人阅读差异后发布。
   - 写作教训：从评审意见中提炼，经程序检查（不含本次运行的对象、数值和强制性词语，角色和触发条件合法，不与已采纳的教训重复）后成为候选，由人决定采纳；采纳后单独存放，可以逐条撤销。
   
   依据是 exemplar/extraction.py、exemplar/lessons.py、lesson_triage.py 的文档字符串，未在代码事实笔记中核对行号。SkillsBench 关于“自生成技能平均无益”的发现 [H29] 为这一取舍提供了外部依据。需要如实说明：这套机制位于名义上通用的 runtime/exemplar 下，但目前只有配电能力使用（system-contributions.md 1.1 节）。
6. **“多智能体”的含义**。本文的角色是同一模型在不同任务、会话和输入下的实例，属于 R12 所说的同构工作流。这一点要在第 1 章定义清楚，并由实验回答它与单智能体相比是否必要（4.3 节 D3）。

### 4.3 可以作为论文贡献点表述的差异，以及每项需要的实验

以下候选按与本篇主题的相关程度排列。每项都只能在实验之后写成结论，现在没有任何可引用的数字。

**D1 以“能力包”为单位的封装与接入：把技能式的知识封装扩展为“流程 + 契约 + 工具声明 + 恢复策略 + 角色说明”的整体，并在执行前检查**
- 与已有工作的差别：Agent Skills [N4] 和 AGENTS.md [H10] 封装知识与脚本，不封装流程，也没有执行前检查；Magentic-One、OWL [H32, H33] 的插拔单元是智能体；Blueprint First [H41] 的蓝图是源代码。本文的插拔单元是一组声明文件加工具实现，加载时检查引用闭包，编译时检查数据流、契约和终止性（kernel.md）。
- 措辞建议：“本文以能力包为单位组织领域流程、数据契约与确定性工具，使不同工程能力共享同一运行时”。不写“首次”，不写“通用框架”。
- 需要的实验：
  - **E1 接入代价**：对第二个工程能力和配电能力分别统计声明文件数、动作数、原语使用分布、工具代码行数；统计接入过程中对内核和运行时的改动，理想为零，否则逐项列出并说明是否属于通用扩展。这项统计目前只能对已有的三个能力包做，第二能力完成后补齐。
  - **E1′ 执行前检查的作用**（故障注入）：在两个能力的声明文件中人为注入若干类错误（引用不存在的工具或契约、契约不可赋值、变量在某条路径上未赋值、无出口的回边、并行写冲突等），统计编译期拦截的比例，与“只在运行时发现”的对照（例如基线 G 的构图检查 [lit-orchestration O1]）比较发现时间和浪费的模型请求数。
  - **E1″ 同一知识在两种封装下的工作量**：基线 H 需要把同样的领域知识和写作规范写成技能（ch6 调研 3.2 节），记录编写量；这只是参考，不作为优劣结论。

**D2 程序主导流程 + 类型化回合，在工程交付任务上与通用 harness 的比较**
- 与已有工作的差别：Agentless [H21] 和 Blueprint First [H41] 在软件修复、旅行规划上做过“固定流程 vs 自主智能体”的比较；在“长篇工程报告、数值与证据密集”的任务上，尚未见到同条件下与通用 harness 的对比。只能这样平实地陈述，不写“填补空白”。
- 需要的实验（E5，详见 ch6 调研）：
  - 三组：本文系统；基线 H（Claude Agent SDK + Agent Skills，同一模型端点）；基线 G（LangGraph）。成本允许时增加 H+（允许子智能体），回应“harness 本身也能并行” [N9, N11]。有余力时可以再加一个“动态工作流”变体 [N9]，作为“由模型写流程”的代表；如果做不了，就在 6.6 节说明未覆盖。
  - 指标：
    - 质量：专业人员盲评（N19–N25）。
    - 完成度：漏项率，即应覆盖而未覆盖的检查项比例，用来检验 N8、N9 所说的“做一部分就停”。
    - 一致性：同一项目重复 k 次，统计关键结论与数值在 k 次中都一致的比例，仿 pass^k [H45]。
    - 数值与对象一致性错误数。
    - 成本：token、缓存读取占比、请求数，并报告 cost-of-pass [H46]。
    - 时延：墙钟时间与关键链。
    - 日志检查：人工抽查三组的运行日志，记录走捷径、编造数值等行为 [H44]。
  - 公平性：同一模型、同一输入包、同一组确定性工具、同一份领域知识与写作规范；基线 H 是否使用钩子要写明。H29 显示技能质量影响很大，所以基线 H 的技能应由同一份人审材料生成。
  - 至少在配电能力上做；第二能力视成本决定，最好至少做一个缩小版。

**D3 “多智能体”的必要性：上下文隔离的角色实例 vs 单会话执行同一流程**
- 背景：R12、H35、H37 都显示，单智能体在同构工作流上可以追平多智能体；H34 显示结果依任务结构而定；H38、H40 认为干净上下文的审查是有效模式。
- 需要的实验（消融，回应 R12）：在本文运行时上保持工作流不变，把各角色任务改为在同一个持续会话中依次执行（相当于 R12 的单智能体模拟；需要作者确认能否只通过会话键配置实现，否则需加开关），再与默认的“按任务隔离会话”比较质量、一致性、token 与缓存占比。可以细分两个子消融：只把审查改回作者会话（检验“干净上下文审查”的作用），以及只把并行模块判断改为串行同会话。这项实验直接回答“为什么需要多智能体”，建议列为第 6 章的核心消融之一。

**D4 过程性知识的程序验收 + 人工准入（只在应用章节作为次要点，或者不写成贡献）**
- 背景：H23–H29。
- 需要的实验（可选）：同一项目上比较三种情况：不给写作方法；给经过程序验收并经人发布的写作方法；给未经验收的模型直接提炼结果。比较写作质量评分和“范本事实泄漏”次数（输出中出现范本自己的数值、编号、对象名）。
- 限制：目前只有配电能力使用这套机制。如果第二能力不用，就只能放在配电的应用章节里，不能写成通用贡献。

**D5 与 harness 的可恢复性对比（与 lit-durability.md 的实验合并）**
- 背景：N8 依靠模型读写进度文件跨会话推进；N9 说明动态工作流中断后可以恢复；N11 强调从出错处续跑。
- 需要的实验（E6）：在若干预设阶段人为中断三组系统，统计续跑后重复执行的模型请求数与 token、续跑后产出与不中断产出的差异。基线 H 只能依赖会话恢复或从头重跑，这一点要按其文档如实设置，不能故意设成最差情况。

**不宜写成贡献的**（已有先例，见 4.1 节）：用 Markdown 写角色、工具 schema、子智能体隔离、提示缓存友好布局本身、上下文压缩本身、检查点续跑本身、领域说明文件、可插拔这一概念本身。

### 4.4 写作上的提醒

- 第 1 章的问题应当从任务特点出发：步骤大体已知、结论含大量数值和对象对应关系、交付物结构固定、运行长且可能中断、需要追溯。然后介绍两条路线（通用 harness + 技能 / 程序主导的工作流），各自的文献依据见 1.1–1.6 节，最后引出本文选择及其代价。不要先描述 Manyselves 再说它是贡献。
- “通用智能体 + 技能”是第 6 章的主要对照之一。第 2 章介绍它时要写清它的长处：接入快、适应开放任务、生态好 [N1, N4, H18]，以及文献中记录的失效 [N8, N9]；不要贬低。
- 引用行业博客（H39、H40、N9、H38、H9）时写成“工程实践报告”或“观点”，不要当作实验结论。
- 1.6 节的单/多智能体讨论只给出“取决于任务结构”的归纳，本文工程任务属于哪种结构，由第 6 章的实验回答。

---

## 五、未能核实或存疑的条目

1. **H26（ASI）的会议信息**：只有二手论文列表（osu-nlp-group 的 GUI-Agents-Paper-List）标注为“COLM 2025”。arXiv 页没有 comments，HTML 全文也没有会议页眉，本次未找到 OpenReview 或 COLM 官方页面。条目暂按 arXiv 引用；如需写 COLM 2025，请先在 COLM 官方论文列表中核对。
2. **H34（Scaling Agent Systems）的版本差异**：v2（2025-12）HTML 写“180 种配置、4 个基准”，给出 β 系数、误差放大 17.2× / 4.4×、饱和阈值约 45% 等数字；v3（2026-04-08）摘要写“260 种配置、6 个基准”，摘要中保留了 +80.8% / −70.0% 和 87%，正文的系数与 v2 不同（例如工具—协调权衡 β = −0.096）。没有找到会议录用信息。引用时只用 v3 摘要中的数字，并注明版本。
3. **H33（OWL）页码不一致**：NeurIPS 论文集页面元数据为 50859–50906，Crossref 为 56605–56652。条目中略去页码，只给 DOI。
4. **H16（MCP 综述）的发表处**：FSE 2026 Journal-First 页面列出了该文，但没有写明原发期刊；arXiv 页没有 journal-ref。暂按 arXiv 引用。
5. **H28（ACE）的录用信息**：只看到 arXiv comments 写“ICLR 2026”，没有打开 ICLR 论文集或 OpenReview 页核对。条目暂按 arXiv 引用。
6. **H29（SkillsBench）数字不一致**：arXiv 摘要页（v4）为平均通过率 33.9% → 50.5%（+16.6 个百分点）；HTML v1 摘要和正文为 +16.2 个百分点，图 2 标题为 +12.66 个百分点。建议只引用定性结论（人工整理的技能有益、自生成技能平均无益、聚焦技能更好、领域差异大）。
7. **H31 题名变更**：v1 题名为“Malicious Agent Skills in the Wild: A Large-Scale Security Empirical Study”，v4 为“‘Do Not Mention This to the User’: Detecting and Understanding Malicious Agent Skills in the Wild”。条目按 v4 题名，正文没有引用 v1 的数字。
8. **H38 题名在两个地址上不同**：www.claude.com/blog/... 显示“Building multi-agent systems: When and how to use them”；claude.com/resources/articles/... 的抓取结果显示“When to use multi-agent systems (and when not to)”。作者、日期一致。条目按 blog 地址的 H1 题名。
9. **H21（Agentless）两版数字不同**：FSE 摘要为 32.67% / 98 个 / 0.68 美元，arXiv v2 摘要为 32.00% / 96 个 / 0.70 美元。引用时注明出处版本。
10. **H18（mini-swe-agent）的“>74%”** 是 README 自述，不是同行评审结果；写作时注明“项目自述”。
11. **MCP 工具注解的具体字段**（如只读、破坏性等提示）：2025-11-25 版工具页只写“annotations 为描述工具行为的可选属性，必须视为不可信”，没有列出字段名。本篇没有引用具体字段，正文中也不要写。
12. **H32（Magentic-One）** 只核对到 arXiv 版，没有找到同行评审发表信息，按预印本引用。
13. **N10 作者姓名**：沿用 N 列表的说明（页面署名“Erik S.”），本次没有再核对。
14. **检索过但未列入的**：OpenAI Agents SDK、Google ADK（已在 lit-orchestration.md 的 O11–O16 核对，本篇不重复）；Memp（arXiv:2508.06433，只看到检索结果，没有打开摘要页）；GAIA、SWE-bench 基准论文（本篇不需要，没有打开）；MCP-Universe 等 MCP 基准（没有打开）。以上都没有列入正文。
15. **本文系统的两处事实依据不在代码事实笔记中**，是本次只读查看代码得到的，写入论文前建议作者确认：(a) AgentDefinition.skills 字段在通用运行时中未被读取（据检索，只出现在 kernel/definitions/models.py:60）；(b) 主控智能体的工具注册（runtime/loops/manager.py 约 306–354 行）包括读取、检索、补丁编辑、删除、文档与 PDF 解析、任务管理，本次没有看到命令执行工具的注册，所以正文没有写主控智能体能执行命令。
