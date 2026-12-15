# 第6章调研：通用智能体框架对比与专业人员评价方案

调研日期：2026-10-30。下文所有框架状态、版本均为当日核对结果；所有 N 编号文献均已亲自打开核对（链接附后）。本报告不含任何实验数字，凡需实测处均为【待补】。

## 一、结论先行

6.2 节建议采用三方对比，与作者倾向一致：

| 组别 | 选型 | 一句话定位 |
|---|---|---|
| 基线 H：通用 harness + 技能 | Claude Agent SDK（Python），以 Agent Skills 规范写技能文件 | “单个通用智能体 + 自然语言技能说明 + 同样的工具”，由模型自主规划完成整份报告 |
| 基线 G：开源图式工作流框架 | LangGraph 1.x | 用主流开源框架、按相近角色分工搭一条“以正文为中心”的多智能体流程 |
| 本文系统 | Manyselves + 配电报告能力模块 | 声明式运行时 + 结构化判断台账 |

三组使用同一个模型端点（同一 Anthropic 兼容接口、同一模型名），同一份输入资料包，同一组确定性工具，同一份写作规范与领域知识文本，同一套渲染模板，同一张评价表盲评。

不选 AutoGen：微软官方文档已把 Microsoft Agent Framework 定为 AutoGen 与 Semantic Kernel 的直接后继 [N16,N17]，autogen-agentchat 在 PyPI 上的最新版本仍停在 2025-09-30 的 0.7.5。若用 AutoGen，评审可能质疑基线已过时；若改用 Agent Framework，则要承担新框架的学习成本。不选 CrewAI 作为主基线：它以“角色化 Crew + Flow”为核心 [N18]，与“按角色分工”的描述很贴合，但抽象层次更高，对每次请求的上下文内容控制较弱，作者难以说清基线到底给了模型什么。CrewAI 和 Agent Framework 可在 6.6 节写成“未覆盖的框架”。

## 二、选型理由

### 2.1 harness 基线：Claude Agent SDK + Agent Skills

成熟度与定位。Agent SDK 是把 Claude Code 的智能体循环、内置工具（读写文件、执行命令、检索）、上下文管理、子智能体、MCP 工具接入、权限、会话与技能加载封装成 Python/TypeScript 库 [N1]。Anthropic 工程文章直接把它称为“通用智能体 harness”[N8]。PyPI 上 claude-agent-sdk 当日最新版为 0.2.175（2026-10-30 发布），说明它仍处在快速迭代中，需要锁定版本。

技能机制有官方规范可引。Agent Skills 最早由 Anthropic 提出，之后作为开放格式发布，已有多个智能体产品支持 [N3,N5]。一个技能就是一个文件夹，核心是带 YAML 头（必填 name、description）的 SKILL.md，可附带脚本、参考资料与模板。加载方式是“渐进披露”：启动时只读名称和描述，任务匹配时再读正文，需要时再读附属文件 [N3,N4,N5]。规范建议 SKILL.md 正文不超过 500 行（约 5000 token 以内），详细资料拆到 references/ 下 [N4]。SDK 从 `.claude/skills/` 目录发现技能，用 `skills` 选项限定可用技能，不提供用代码注册技能的接口 [N2]。这正好对应作者说的“通用 harness + 用自然语言写的技能说明文件”。

能用同一个模型。Claude Code 和 Agent SDK 支持通过 `ANTHROPIC_BASE_URL` 与凭据环境变量把请求发到兼容 Anthropic Messages 格式的端点，SDK 会把 `env` 选项传给它启动的进程 [N6]。DeepSeek 官方提供 Anthropic 格式端点，文档列出了可用模型名、被忽略的字段（包括 `cache_control`）以及支持图片输入等事项 [N7]。代码事实笔记显示本系统也是通过 Anthropic 兼容接口调用模型（开发期用过 DeepSeek flash 与 MiMo），所以三组可以接同一个端点、用同一个模型名。

与本文论点的关系。R12 讨论了“强单智能体基线”能否替代多智能体工作流，这是 6.2 节最需要正面回应的质疑。Anthropic 的 harness 文章也承认，默认 harness 在单一上下文窗口中规划和执行，在长、并行、结构化程度高或需要对抗式核验的任务上可能失效，并列举了“做到一部分就停下”“偏向自己的产出”“多次摘要后偏离原始约束”等现象 [N9]。这些现象可以直接作为 6.2 节的观察假设，用实测去验证，而不是先下结论。

### 2.2 开源框架基线：LangGraph

成熟度。LangGraph 与 LangChain 于 2025-10-22 同时发布 1.0，官方承诺在 2.0 之前不做破坏性改动，主打持久化状态、断点恢复和人在环 [N12]。PyPI 上 langgraph 当日最新版为 1.2.18（2026-10-26），许可证为 MIT。它的官方定位是“面向长时运行、有状态智能体的底层编排框架与运行时”，可以不依赖 LangChain 单独使用 [N13]。refs.md 中已有 R13（LangGraph 仓库），可直接引用。

与本任务契合。LangGraph 的图接口支持多节点并行（扇出后再汇合）、用 Send 对列表逐项分发的映射—归约、节点重试策略和递归步数上限 [N14]。检查点机制支持按线程恢复 [N12]。这些与本文运行时的“并行分支、批量映射、异常恢复”大体对应，因此对比的差别能集中在“上下文怎么组织、中间产物是正文还是判断台账、核验怎么做”上，而不是“有没有并发”这类基础能力。

复现成本。基线 G 与本系统同为 Python，模型接入可用 langchain-anthropic 的 ChatAnthropic，其基地址默认读取 `ANTHROPIC_API_URL`/`ANTHROPIC_BASE_URL` 环境变量 [N15]，支持图片输入和 `cache_control`（DeepSeek 端会忽略后者）[N15,N7]。工作量主要是写图结构与提示词，预计明显小于移植本系统。

参考：Anthropic 把“工作流”定义为“用预先写好的代码路径编排模型与工具”，把“智能体”定义为“由模型自己决定流程与工具使用”，并归纳了提示链、路由、并行、编排者—工作者、评估者—优化者五种模式 [N10]。6.2 节可以用这组概念说明：基线 H 是“智能体”一端，基线 G 是“通用工作流”一端，本文系统是“带领域中间表示的声明式工作流”。

## 三、各基线搭建要点

### 3.1 先定公共起点（需作者拍板）

配电报告的完整链路包括确定性预处理（表格映射、工程计算、对象对齐、照片绑定）、照片识读、判断、写作、核验、渲染。建议采用“共享起点”方案：三组拿到同一个资料包，包括原始收资文件和照片，以及用本系统确定性预处理代码（不调模型）生成的结构化表格；计算类函数以同名工具的形式提供给三组。这样 6.2 节比较的是“多智能体如何组织”，正好是论文主张的部分。另一种是端到端方案，让基线从原始文件做起，但基线要重写预处理，作者的工作量和可能引入的偏差都更大，可在 6.6 节说明未采用的原因。

本系统的“证据就绪性”环节可能触发人在环决策。实验中应把它固定为预设答复，并把同样的信息以文字形式告诉两个基线。

### 3.2 基线 H（Agent SDK + 技能）

运行方式：用 Python SDK 的 `query()` 无交互运行，工作目录设为资料包的一份副本。用 `allowed_tools`/`disallowed_tools` 只开放 Read、Write、Edit、Glob、Grep、Bash、Skill 和自定义计算工具，关闭网页检索与网页抓取（另两组都不能联网）。设置 `max_turns` 上限，记录完整会话日志。

技能文件放在 `.claude/skills/` 下，建议三个：
- 报告任务技能：任务目标、交付物格式、建议步骤（读资料 → 调计算工具 → 逐模块判断 → 成文 → 自查）。
- 写作规范技能：与另两组共用同一份文本。
- 领域知识技能：正文简短，详细的规范条文与模板放在 references/ 下，按需读取，符合渐进披露的建议 [N4]。

本系统的“模板技能提炼”工作流本身会生成写作技能。如果这些技能直接作为基线 H 的技能内容，“知识相同”就比较容易说清楚。

确定性工具：用 SDK 的进程内 MCP 服务暴露同一组计算函数，或者包成命令行脚本放进技能的 scripts/ 目录供 Bash 调用 [N1,N4]。两种做法任选一种，但要固定。

子智能体：主配置建议禁用子智能体，保持“单个通用智能体”的定义清晰。成本允许时再加一个“允许子智能体”的变体（H+），用来回应“harness 本身也能并行”的质疑 [N9]。

模型端点：通过 `env` 传 `ANTHROPIC_BASE_URL` 与凭据，并显式指定模型名 [N6]。若遇到端点不接受的字段，按网关文档关闭实验性 beta 字段 [N6]。Agent SDK 报告的费用按 Claude 定价计算，不能直接用（见第四节的统一计量）。

### 3.3 基线 G（LangGraph）

图结构建议照“以正文为中心”的常见做法搭，不照抄本系统的台账流程，否则就不是独立基线：
1. 规划节点：按报告模板列出模块与章节。
2. 用 Send 按模块扇出写作节点，每个写作节点是一个能调用相同计算工具的工具调用智能体，直接产出该模块正文。
3. 每个模块的审查节点用条件边回到写作节点返修，返修轮数设上限，建议与本系统的返修上限一致，并在文中写明。
4. 汇合后由跨模块一致性审查节点通读全部正文，提出修改意见。
5. 总述节点写综述章节。
6. 用同一渲染器输出。

用 SQLite 检查点支持中断恢复，并设置递归步数上限 [N12,N14]。所有提示词用与另两组相同的写作规范和领域知识文本，角色说明用中性措辞。

这一结构在形式上接近本文归档的旧流程，需要在正文中说清两者分工：6.3 节在同一运行时上比较“新旧组织方式”；6.2 节比较“通用框架的常规搭法”和“本文完整系统”。两节回答的问题不同。

### 3.4 可选的低成本补充实验

代码事实笔记建议，可以在清单审阅这种小能力上用 LangGraph 重写一条同构流程（通读一次 → 每个条目分叉判定 → 复核 → 定向返工），单独比较运行时层面的请求数、token 和缓存命中情况。它成本低、可重复多次，能弥补配电报告只有一个大样本的不足，可放在 6.2 节末尾或 6.4 节。

## 四、公平性控制

需要固定并在 6.1 节报告的变量：
- 模型与版本：同一端点、同一模型名、同一组推理参数（思考模式开或关、最大输出长度、温度若可调）。DeepSeek 文档提到同一模型名背后的模型会更换 [N7]，所以三组应在同一时间窗口内交替运行，并记录当时服务的模型版本。
- 上下文窗口声明：本系统要显式声明窗口与最大输出，基线 H 有自动压缩阈值可设 [N6]，两边按同一个窗口值配置。
- 输入、工具、知识与规范：完全相同的资料包副本、计算工具、写作规范、知识文本，三组都不能联网。
- 运行上限：给每组相同的墙钟时间上限和 token 或费用上限。超限算作“未完成”，与失败一起计入完成率。
- 重复次数：每组至少 3 次（代码事实笔记也建议 ≥3），报告中位数和范围，不只报最好的一次。
- 运行顺序：建议按 G、H、本系统轮转交替运行。服务端自动前缀缓存可能跨运行留存，连续跑同一组会让后面几次占便宜，缓存命中 token 要单独列出。
- 统一计量口径：建议在三组与端点之间放一个只记录、不改写的转发代理，按请求记录时间戳、输入、缓存命中、输出 token 和停止原因，用同一份价目表算费用。这样不依赖各框架自带的统计，口径也和本系统的用量账本对齐。
- 统一产出形态：三组都输出约定结构的 Markdown，再用同一个渲染器转成 Word，去掉系统特有的标记和水印后再给评审。
- 开发投入对等：本系统的提示词经过长期迭代，这是基线最容易吃亏的地方。建议给每个基线一个固定的调试预算（如若干人日，只用一个开发样例调试），调好后冻结，再跑测试样本；基线代码随论文归档。若只有一个真实项目，测试和调试只能用同一项目，这一点要在 6.6 节如实写出。

可能的偏差（写进 6.6 节）：
1. 设计者偏差：基线由作者本人搭建。可以公开基线代码、冻结版本，并记录基线开发用时。
2. 模型适配偏差：Claude Code 的系统提示词和工具描述是为 Claude 模型优化的，换成其他模型后表现可能变差。若预算允许，可以三组都换成同一个 Claude 模型再跑一轮作敏感性分析。
3. 缓存差异：DeepSeek 端忽略 `cache_control` [N7]，三组只能依赖服务端自动前缀缓存，“缓存友好的消息组织”在这里的作用可能比在显式缓存的服务上小。
4. 样本量小：只有一个或少数项目，结论只能说明“在该任务上的表现”。
5. 评审识别风格：熟悉本系统输出的评审可能认出来源，需要盲评，并在评分后让评审猜来源、记录猜中率。

## 五、专业人员评价方案

### 5.1 组织方式

评审人：3–5 名有配电或电气安全评估经验的专业人员。编写过专家版报告的人不参与打分（可以帮忙制定核对清单）。【待补：评审人数、从业年限、单位类型】

盲评：每份报告编号 A、B、C……，统一排版，各评审拿到的顺序随机。可以把专家版报告也匿名混入，作为参照：一方面校准评审尺度，另一方面让“与人工报告的差距”有一个可比的位置。这一做法与 STORM（R41）请专业编辑评价生成文章、Med-PaLM 请临床医生按事实性、推理、可能危害等多个维度评价长答案 [N25] 的思路一致。

工作量控制：一份报告几十页，三组各 3 次就有 9 份，评审不可能全部通读。建议每组只送中位数那一次（或随机抽一次）的完整报告做整体评分，再从各报告中抽固定的若干章节（如 2–3 个代表性模块加总述章节）做细评。LongEval 的结果表明，长文本忠实性评价改用更细的判断粒度可以降低评审之间的分歧，只标注部分单元得到的结果也与全量标注高度相关 [N23]。

培训：正式评分前，先用一份不在测试集中的样例统一讲解评分锚点，但不讨论具体分数。

报告要求：按人工评价的最佳实践，写明评审人数与背景、量表与锚点、评审一致性、统计方法，并公开评价表 [N21,N22]。

### 5.2 评价表（建议作为附录，正文放精简版）

表A 报告整体评价（每项 1–5 分，给出 1、3、5 分锚点）

| 维度 | 1 分 | 3 分 | 5 分 |
|---|---|---|---|
| 事实与数据准确性 | 多处数值、对象、现场情况与资料不符 | 个别不符，不影响结论 | 与资料一致，未发现错误 |
| 缺失信息的处理 | 把缺失资料写成确定结论 | 部分缺口未说明 | 缺失资料均如实标明，未作推测 |
| 风险判断合理性 | 定级或判断明显不当 | 大体合理，个别依据不足 | 判断恰当，依据充分 |
| 覆盖完整性 | 遗漏较多对象或检查项 | 少量遗漏 | 应评对象与检查项全覆盖 |
| 前后一致性 | 章节之间、总述与分项矛盾明显 | 个别不一致 | 全文一致 |
| 整改措施针对性与可操作性 | 泛泛而谈 | 部分具体 | 针对具体问题，可执行 |
| 依据与术语规范性 | 依据引用错误，术语混乱 | 基本规范 | 规范、准确 |
| 表达与结构 | 冗长重复，结构混乱 | 可读，有冗余 | 简洁清楚，符合行业报告习惯 |

此外每份报告再填三项：
- 可交付程度（四选一）：可直接交付 / 小改后交付 / 大改后交付 / 需重写。
- 估计修改用时（分钟）。
- 三份匿名报告的总体排序。

表B 问题记录（细评章节逐条填写）

| 位置（章节/段） | 问题类型（事实错误/无据推断/遗漏/矛盾/措施不当/表达） | 严重程度（会误导安全决策 / 影响质量 / 轻微） | 说明 |
|---|---|---|---|

表B 可以算出“每千字严重问题数”等指标，比纯量表更客观，可与第4章“减少事实偏差与前后矛盾”的主张对应。

### 5.3 统计与一致性

每个维度报告中位数与四分位距（样本小，均值仅供参考）。

评审一致性用组内相关系数 ICC：多名评审对同一组报告打分时，选双向随机、绝对一致的形式，报告 95% 置信区间，并写明所用软件与 ICC 的模型、类型、定义。按置信区间判读：低于 0.5 为差，0.5–0.75 为中等，0.75–0.9 为良好，高于 0.9 为优秀 [N24]。

组间差异可用以评审为区组的 Friedman 检验加两两比较，但样本很小，应以描述为主，避免写“显著优于”。

### 5.4 自动评价只作补充

可以用一个与生成模型不同的模型，按同一张表对全部重复运行的报告打分，扩大覆盖面，但只作补充：
- 研究表明强模型作评审时与人类偏好的一致性可以接近人与人之间的一致性，但存在位置偏差、长度偏差、偏向自身输出等问题 [N19]。
- 也有工作报告大模型评分与专家评分方向一致 [N20]。
- DeepResearch Bench 用“参照报告 + 自适应评价标准”评价研究报告，并单独统计引用的有效数与准确率 [N26]；Anthropic 在多智能体研究系统中用单次大模型评分（事实准确、引用准确、完整性、来源质量、工具效率）配合人工测试，并指出人工测试仍不可少 [N11]。

论文中应报告自动评分与人工评分的一致程度，不能单独用自动评分下结论。

## 六、6.2 节建议指标（全部为占位）

效率与成本（统一转发代理口径）：
- 完成率【待补：每组成功次数/总次数】
- 端到端用时【待补】
- 请求数【待补】
- 输入、缓存命中、输出 token【待补】
- 按同一价目表估算的费用【待补】

程序化质量（用一份独立核对清单，不用本系统自带的核查器，以免偏向自身格式）：
- 数值与资料一致率【待补】
- 缺口如实标注率【待补】
- 应评对象覆盖率【待补】
- 跨章节矛盾数【待补】

人工评价：
- 表A 各维度得分、可交付程度分布、排序【待补】
- 表B 每千字严重问题数【待补】
- ICC【待补】

工程成本：基线开发人日与代码行数【待补】。

## 七、写作时可用的版本锁定信息（PyPI，2026-10-30 查询）

| 包 | 最新版本 | 发布日期 | 查询地址 |
|---|---|---|---|
| claude-agent-sdk | 0.2.175 | 2026-10-30 | https://pypi.org/pypi/claude-agent-sdk/json |
| langgraph | 1.2.18 | 2026-10-26 | https://pypi.org/pypi/langgraph/json |
| langchain-anthropic | 1.7.7 | 2026-10-27 | https://pypi.org/pypi/langchain-anthropic/json |
| agent-framework | 1.23.0 | 2026-10-22 | https://pypi.org/pypi/agent-framework/json |
| autogen-agentchat | 0.7.5 | 2025-09-30 | https://pypi.org/pypi/autogen-agentchat/json |
| crewai | 1.15.33 | 2026-10-28 | https://pypi.org/pypi/crewai/json |

实验时以实际安装版本为准，写进 6.1 节的实验环境表。

## 八、N 编号文献（GB/T 7714）

已在 refs.md 中、本章可直接使用的有：R12（单智能体强基线）、R13（LangGraph 仓库）、R41（STORM，含专业编辑评价）、R11（多智能体失败分析）、R6（AutoGen）。

N1 Anthropic. Agent SDK overview[EB/OL]. [2026-10-30]. https://code.claude.com/docs/en/agent-sdk/overview.

N2 Anthropic. Extend agents with skills[EB/OL]. [2026-10-30]. https://code.claude.com/docs/en/agent-sdk/skills.md.

N3 Agent Skills. Agent Skills overview[EB/OL]. [2026-10-30]. https://agentskills.io/home.

N4 Agent Skills. Specification[EB/OL]. [2026-10-30]. https://agentskills.io/specification.

N5 Zhang B, Lazuka K, Murag M. Equipping agents for the real world with Agent Skills[EB/OL]. Anthropic, (2025-10-16)[2026-10-30]. https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills.

N6 Anthropic. Connect Claude Code to an LLM gateway[EB/OL]. [2026-10-30]. https://code.claude.com/docs/en/llm-gateway-connect.md.

N7 DeepSeek. Anthropic API[EB/OL]. [2026-10-30]. https://api-docs.deepseek.com/guides/anthropic_api.

N8 Young J. Effective harnesses for long-running agents[EB/OL]. Anthropic, (2025-11-26)[2026-10-30]. https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents.

N9 Shihipar T. A harness for every task: dynamic workflows in Claude Code[EB/OL]. Anthropic, (2026-06-02)[2026-10-30]. https://claude.com/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code.

N10 Schluntz E, Zhang B. Building effective agents[EB/OL]. Anthropic, (2024-12-19)[2026-10-30]. https://www.anthropic.com/research/building-effective-agents.（页面署名显示为“Erik S.”与 Barry Zhang，姓氏按 Erik Schluntz 写，作者如需严格可再核对）

N11 Hadfield J, Zhang B, Lien K, et al. How we built our multi-agent research system[EB/OL]. Anthropic, (2025-06-13)[2026-10-30]. https://www.anthropic.com/engineering/multi-agent-research-system.

N12 LangChain. LangChain and LangGraph agent frameworks reach v1.0 milestones[EB/OL]. (2025-10-22)[2026-10-30]. https://www.langchain.com/blog/langchain-langgraph-1dot0.

N13 LangChain. LangGraph overview[EB/OL]. [2026-10-30]. https://docs.langchain.com/oss/python/langgraph/overview.

N14 LangChain. Use the graph API[EB/OL]. [2026-10-30]. https://docs.langchain.com/oss/python/langgraph/use-graph-api.

N15 LangChain. ChatAnthropic: API reference[EB/OL]. [2026-10-30]. https://reference.langchain.com/python/langchain-anthropic/chat_models/ChatAnthropic.（图片与缓存支持见 https://docs.langchain.com/oss/python/integrations/chat/anthropic）

N16 Microsoft. Microsoft Agent Framework overview[EB/OL]. (2026-10-28)[2026-10-30]. https://learn.microsoft.com/agent-framework/overview/agent-framework-overview.

N17 Microsoft. AutoGen to Microsoft Agent Framework migration guide[EB/OL]. (2026-10-23)[2026-10-30]. https://learn.microsoft.com/agent-framework/migration-guide/from-autogen.

N18 CrewAI. Introduction[EB/OL]. [2026-10-30]. https://docs.crewai.com/en/introduction.md.

N19 Zheng L, Chiang W L, Sheng Y, et al. Judging LLM-as-a-judge with MT-Bench and Chatbot Arena[C]//Advances in Neural Information Processing Systems 36 (Datasets and Benchmarks Track). 2023: 46595-46623. https://proceedings.neurips.cc/paper_files/paper/2023/hash/91f18a1287b398d378ef22505bf41832-Abstract.html.

N20 Chiang C H, Lee H Y. Can large language models be an alternative to human evaluations?[C]//Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers). Toronto: ACL, 2023: 15607-15631. DOI: 10.18653/v1/2023.acl-long.870. https://aclanthology.org/2023.acl-long.870.

N21 van der Lee C, Gatt A, van Miltenburg E, et al. Best practices for the human evaluation of automatically generated text[C]//Proceedings of the 12th International Conference on Natural Language Generation. Tokyo: ACL, 2019: 355-368. DOI: 10.18653/v1/W19-8643. https://preview.aclanthology.org/setup/W19-8643.

N22 van der Lee C, Gatt A, van Miltenburg E, et al. Human evaluation of automatically generated text: current trends and best practice guidelines[J]. Computer Speech & Language, 2021, 67: 101151. DOI: 10.1016/j.csl.2020.101151. https://research.tilburguniversity.edu/en/publications/human-evaluation-of-automatically-generated-text-current-trends-a/.（卷期页经 Crossref 核对）

N23 Krishna K, Bransom E, Kuehl B, et al. LongEval: guidelines for human evaluation of faithfulness in long-form summarization[C]//Proceedings of the 17th Conference of the European Chapter of the Association for Computational Linguistics. Dubrovnik: ACL, 2023: 1650-1669. DOI: 10.18653/v1/2023.eacl-main.121. https://aclanthology.org/2023.eacl-main.121.

N24 Koo T K, Li M Y. A guideline of selecting and reporting intraclass correlation coefficients for reliability research[J]. Journal of Chiropractic Medicine, 2016, 15(2): 155-163. DOI: 10.1016/j.jcm.2016.02.012.（经 Crossref 与 Europe PMC 摘要核对：https://api.crossref.org/works/10.1016/j.jcm.2016.02.012 ）

N25 Singhal K, Azizi S, Tu T, et al. Large language models encode clinical knowledge[J]. Nature, 2023, 620(7972): 172-180. DOI: 10.1038/s41586-023-06291-2.（经 Crossref 与 Europe PMC 摘要核对；nature.com 页面当日未能打开）

N26 Du M, Xu B, Zhu C, et al. DeepResearch Bench: a comprehensive benchmark for deep research agents[J]. arXiv:2506.11763, 2025. https://arxiv.org/abs/2506.11763.

## 九、需作者确认的事项

1. 公共起点采用“共享预处理”还是“端到端”（本报告推荐前者）。
2. 可用的真实项目有几个，能否分出一个调试项目和一个测试项目。
3. 实验用哪个模型（DeepSeek flash 或 MiMo）。该端点的 Anthropic 兼容接口是否支持本任务需要的图片输入：DeepSeek 文档写明支持 [N7]，MiMo 未核对。
4. 能找到几位评审，是否有人参与过专家版报告的编写。
5. 预算能否覆盖“允许子智能体”的 H+ 变体，以及换用 Claude 模型的敏感性分析。
