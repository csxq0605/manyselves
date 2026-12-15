# front.md 改稿记录（11-05 外审，摘要中英文同步）

文件：/tmp/claude-0/-home-user-manyselves/f7b4feb2-8f7f-5c03-9609-94238882af0f/scratchpad/work/front/front.md
改前快照：/tmp/claude-0/-home-user-manyselves/f7b4feb2-8f7f-5c03-9609-94238882af0f/scratchpad/work-pre1105b/front/front.md
代码核对：仓库 /home/user/manyselves，分支 claude/project-thread-j9hpp9，HEAD 93595d4（只读）。

## 一、逐条修改

| 问题号 / 规格条目 | 位置 | 改前（摘要） | 改后（摘要） | 依据 |
|---|---|---|---|---|
| 规格三“摘要”第 1 条；审核问题 1；决定（11-05 18:18）；规格二“第六章实验一律按轻量对照写” | 中文第 4 段、英文第 4 段 | “在每项任务上设计了三种实现之间的系统对照，比较各项执行职责的归属、交付质量与开销、要求变化后的响应，并在任务修改中考察两项机制” | 改为三个问题，并逐一写明怎样取证：（一）统一运行时承接了什么：哪些执行管理职责只在共用部分实现一次，各实现仍需分别编写哪些执行管理内容，任务接入与修改中共用部分的改动；（二）完成同一任务：每种实现以同一份输入运行，按事先确定的验收清单判断交付是否合格，配电另做一次中断恢复测试；（三）要求变化后的响应：每项任务一项修改，比较三种实现各需改动的内容，观察各实现怎样发现或处理由该修改派生的错误变体，并只在本系统上做复用与匹配的从头执行的单因素对照，比较模型请求并核对被复用结果的适用性。结果改为【待补：三个问题的主要结果】 | 决定原文的三个问题与“结论口径”（讲职责分布、交付是否合格、修改涉及范围、复用对照省下的请求，不说效率更高）；问题 1 要求中心目标（减少重复编写执行管理逻辑）对应到观察项，第一问因此写成“只在共用部分实现一次／各实现仍需分别编写”；问题 17 中“基线自行补齐算其实际响应”，故写“怎样发现或处理”，不写成都被“发现”。未写重复运行、中位数、缓存控制、多人评分 |
| 规格三“摘要”第 3 条（与第一章一致）；规格三第一章“主要贡献·系统设计：职责边界及理由” | 中文第 2 段首句、英文第 2 段首句 | 只说“将随任务变化的内容与共同的执行职责相分离的一种组织方式” | 补“以一项工作是否依赖任务的业务含义为划分依据，据此设计并实现……” | 与第一章贡献（1）“以一项工作是否依赖任务的业务含义为依据”、第二章 2.2“无需知道业务含义就能完成的工作归入共同的执行职责”一致；属设计原则，不涉及新的代码事实 |
| 规格三第一章“主要贡献·机制分析：检查与复用所依据的信息与条件”；审核问题 3（复用的判定单位与依据信息） | 中文第 3 段末句、英文第 3 段末句 | “依据已保存的执行记录与变化判定规则……复用满足条件的已有结果” | 增“对模型调用与程序步骤分别判定”。复用条件仍只概括为一句，不写键的组成，也不写“所见的全部内容” | 代码：模型调用按 runtime/agent_memo.py:86–106 的 turn_key 判定（definition_agent.py:316 调用）；程序步骤按 runtime/step_memo.py 的 RunStepMemo 判定，二者是两套记录。符合规格二关于模型调用复用键的口径 |
| 规格三“摘要”第 3 条（有过强的说法就收窄） | 中文第 1 段末句、英文第 1 段末句 | 共同执行需要中的“输出校验” | 改为“结构化输出校验”（英文 structured output validation） | 第 2 段说统一运行时“承担上述共同执行职责”。原写法容易被读成运行时也保证上一句中“依据与一致性”一类的内容约束。实际上运行时按数据模式校验结构化提交，内容约束由任务定义安排的检查步骤落实（第一章 1.1 第三段、第五章）。收窄后与第一章 1.3（4）及第五章章名的“结构化输出校验”一致 |

已核对、保留不改的代码事实：第 3 段“在建立运行状态和发起模型调用之前检测……”成立。依据：runtime/generic_binding.py:172–209，start 先编译（_compile，含 kernel/workflow/compiler.py 的检查），再绑定工具（第 185–186 行注释：“before any Run state exists”），最后才建立运行状态。四类缺陷在代码中都有对应检查：引用缺失（加载与编译中的引用核对、compiler.py:1074–1076 的缺失目标）；变量在部分执行路径上未赋值（compiler.py:449 _validate_definite_assignment）；未声明步数上限的循环缺少出口（compiler.py:1081–1114，用支配关系与自然循环）；上下游数据模式不一致（compiler.py:1002–1026 _require_assignable）。

## 二、未改的条目及原因

- 关键词位置：未动。按规格，模板把关键词放在页底文本框里，审核说的位置问题（审核第五节“摘要”行、第九节）是误报。
- 实验结果：保留【待补】，不写开发期运行数字（规格一）。
- 能效任务的输入与交付：摘要未写。规格的摘要条目不涉及；用户 11-05 19:27 的回答只要求写入 6.3.2 与中期任务概览表，摘要保持‘两项并列的工程任务’。
- 审核问题 4、5：摘要中没有“模型所见全部内容计入键”或自动续跑分类一类的概括，“故障恢复”只作为共同执行需要出现，所以无需改动。
- 审核问题 3（与微软声明式工作流的比较）、问题 10（研究意义）：摘要原本不含这两部分，按“摘要＝研究问题、总体设计、两项机制及主要结果”的分工，由第一章处理。第 3 段原有的“在建立运行状态和发起模型调用之前检测……”已与问题 10 的第一项意义（定义缺陷在模型调用之前得到诊断）一致。
- 审核问题 2（统一运行时自身工作）：没有在摘要中逐项列出运行时的四部分（图 2.1 下层四框），以免与第 1 段的共同执行需要清单重复；改为在第 2 段补上划分依据，使“系统设计”这一层有理由，不只是功能列表。
- “针对任务反复修改时的执行开销”：保留。它与第一章 1.3 对题目中“优化”对象的说明一致。
- 第 1 段其余背景描述：未改，没有过强之处，且与第一章 1.1 一致。

## 三、与图不一致之处

摘要不引用图。改动后的三个问题与图 1.1 第六章框内的三个小格（“统一运行时承接了什么”“完成同一任务的表现”“要求变化后的响应”）一致，没有不一致之处。

## 四、新发现的代码问题

无。本次只核对了上述几处代码事实，均与正文一致。

## 五、字数（scratchpad/tools/count.py，body 第 4 个数）

- 改前：1092（汉字 656，拉丁词 382）
- 改后：1444（汉字 873，拉丁词 504）

增加主要来自第 4 段：规格要求写出三个问题各自怎样取证。英文部分约 500 词，比改前约 379 词多。填入实验结果后，英文摘要可能超过一页，到时需要在 Word 中核对分页。

## 六、复核后修改

依据复核意见 6 条，逐条核对第一章（ch1.md 第 13、59、73、77、79 行）与第六章（6.1 及表 6.1“共用部分”一行、6.4 第 118 行）后，6 条全部采纳，其中第 1、3 条的英文按意见方向略作调整（见下）。

### （一）已改

| 复核条目 | 位置 | 改前 | 改后 | 依据 |
|---|---|---|---|---|
| 1（中） | 中文第 4 段第三问 | “三是要求变化后的响应，对每项任务提出一项修改，……” | “三是要求变化后的响应，上述两项机制在这一问题中考察：对每项任务提出一项修改，……”，其后不变 | 压缩时删掉了“在任务修改中考察两项机制”，第 3 段的两项机制在第 4 段失去落点。第一章 1.2.4 有“两项机制放在任务修改中考察”，贡献（2）有“在 6.6 节检验”；第六章 6.1 说明静态检查通过错误变体观察、增量重执行通过单因素对照观察 |
| 1（中） | 英文第 4 段第三问 | “For the response to changed requirements, it compares … a single-factor comparison sets re-execution with reuse against … in model requests …” | “The third question, the response to changed requirements, is where the two mechanisms are examined: for one modification per task, the thesis compares … ; on the proposed system alone, a single-factor comparison of re-execution with reuse against a matched execution from scratch measures the difference in model requests and checks whether the reused results still apply.” | 同上。复核建议写 “a single-factor comparison … compares the number of model requests”，同一主语下 comparison 与 compares 重复，改为 “measures the difference in model requests”。中文“比较模型请求”说的就是两组请求数之差，二者一致；单因素对照本就是唯一的定量比较 |
| 2（中） | 中文第 4 段第一问 | “考察哪些执行管理职责只在共用部分实现一次、各实现仍需分别编写哪些执行管理内容，以及任务接入与修改中共用部分的改动；” | “考察哪些执行管理职责只在两项任务共用的部分实现一次、各实现仍需逐任务编写哪些执行管理内容，以及任务接入与修改时共用部分有无改动；” | 原句预设共用部分会改动，而这正是实验要回答的问题（第一章 1.3（5）“共用部分有无改动”；第六章“保持了什么、改变了什么”）。“共用部分”在摘要中原无所指，现限定为两项任务共用的部分，与表 6.1 中各实现的“共用部分”一致 |
| 2（中） | 英文第 4 段第一问 | “For what the unified runtime takes on, it examines … implemented once in the shared part, what each implementation must still write itself, and how the shared part changes …” | “The first question, what the unified runtime takes on, is examined by identifying which execution-management responsibilities are implemented only once in the part shared by both tasks, what execution-management content each implementation must still write for each task, and whether the shared part changes when tasks are integrated or modified.” | 同上。补回“执行管理内容”这一限定，原英文比中文与第六章宽。复核建议用 “has to change”，改为 “changes”，以免 has to 带出“不得不改”的含义，与中文“有无改动”同样中性 |
| 3（低） | 英文第 4 段首句、第二问 | “… and compares them around three questions.”；“For performance on the same task, each implementation is run …” | “… and addresses three questions.”；“For the second, performance on the same task, each implementation is run …”，其余不变 | 按复核原文替换。三问依次以 The first question / For the second / The third question 引出，层次清楚 |
| 4（低） | 英文第 2 段首句 | 60 余词的一句，含 “drawing the line by whether …” 与 “business meaning” | 拆为两句：“This thesis studies an organizational approach that separates task-specific content from common execution responsibilities, taking as the dividing criterion whether a piece of work depends on the business semantics of the task. On this basis, it designs and implements a unified workflow runtime for complex engineering tasks, to reduce the need to repeatedly write execution-management logic when tasks are integrated or modified.” | 按复核原文替换。避免 “drawing the line” 的口语化，也避免把 designs and implements 误读成以 approach 为主语；“business semantics”对应中文“业务含义”。中文同一句未改，中文语序下不存在这一歧义 |
| 5（低） | 中文第 1 段“结构化输出校验” | — | 保留不改，只在本记录补一致性说明（见下文（二）） | 复核认可这处收窄 |
| 6（低） | 本记录第二节“能效任务的输入与交付”一条 | 理由写作“审核问题 11、20 的建议不采纳（规格一，用户 11-04 决定）” | 改为：“能效任务的输入与交付：摘要未写。规格的摘要条目不涉及；用户 11-05 19:27 的回答只要求写入 6.3.2 与中期任务概览表，摘要保持‘两项并列的工程任务’。” | 第六章决定文件末尾补充的用户 11-05 19:27 回答，已取代 11-04 关于 6.3.2 与中期概览表的决定。摘要正文仍然正确，只更正记录中的理由 |

### （二）与其他章的一致性

- 第一章 1.1 第四段（ch1.md 第 13 行）与贡献（1）（第 77 行）的同一列举仍为“输出校验”，提请协调者同步为“结构化输出校验”。中期报告第一部分（midterm.md 第 9 行）也有同一列举“编排调度、会话管理、输出校验、状态持久化与故障恢复”，一并提请协调者考虑。第一节表中第 4 行说收窄后“与第一章一致”，只对 1.2.4、1.3（4）和第五章章名成立，对上面两处不成立，以本条为准。
- 第四段与第一章对应如下。第一问与 1.3（5）的“接入第二项任务时共用部分有无改动”一致；摘要写作“任务接入与修改时”，同时覆盖第六章 6.4 中“接入第二项任务与完成 6.6 节的修改”两种情形。第三问与 1.2.4 的“两项机制放在任务修改中考察”以及贡献（2）一致。

### （三）未采纳

无。

### （四）与图不一致之处、新发现的代码问题

均无。本轮只改措辞，没有新的代码事实。第三问仍对应图 1.1 中“要求变化后的响应”回连第三、四章的两条虚线。

### （五）字数（scratchpad/tools/count.py，body 第 4 个数）

- 复核前：1444
- 复核后：1494（汉字 894，拉丁词 532）。中文第 4 段增加 21 字，英文第 2、4 段合计增加 28 词。
