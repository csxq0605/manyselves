# front.md（中英文摘要与关键词）改稿记录

改稿时间 2026-11-04。原稿 orig/front/front.md，改后 work/front/front.md。

篇幅（初改时）：全文汉字 710 → 659；中文摘要正文（不含关键词行）汉字 681 → 627；英文摘要正文 425 → 357 词（含占位中的 6 个英文词），3046 → 2645 字符。中英文摘要都由一段分成四段（背景与问题／总体设计／两项机制／实验设计与结果），段段对应。复核后的数字见文末“复核后修正”。

## 逐条处置

| 编号 | 位置 | 改了什么（前→后） | 依据 |
|---|---|---|---|
| A10 B10 B18 J10 | 中文摘要第二段；ABSTRACT 第二段 | 前：运行时职责逐项枚举（“解释并推进……顺序、条件、循环、并行与逐项处理结构，管理各智能体的会话，校验……并在不合格时要求修正，持久化运行状态并支持中断后继续执行”）。后：压成一句“统一运行时解释并执行这些定义，承担上述共同执行职责”，回指首段已列的五项共同执行需要；英文同步为 “A unified runtime interprets and executes these definitions and assumes the common responsibilities above.”（复核后改为 “The unified runtime … takes on the common execution responsibilities listed above.”，见文末） | 规格第五节 front.md；《决定》第五节 A10 B10 B18 J10“缩短并同步中英文摘要，避免预支实验结论”；另一审阅第三节“摘要、关键词”一行 |
| A10 B10 J10 | 全部摘要 | 前：中英文各为一整段，英文约 425 词。后：中英文各分四段，最后一段为实验设计一句加【待补】，英文压到约 350 词，使 KEY WORDS 能与末段同页 | 规格第五节 front.md（英文约 300–350 词、适当分段）；《决定》第一节“预览公式空白与原件缺陷”一行（J10 属摘要篇幅与关键词排版） |
| A20 B19 J23 | 关键词行；KEY WORDS 行 | 前：“运行时”“Runtime”。后：“工作流运行时”“Workflow runtime”。分隔符保持中文“，”、英文“, ”不变 | 规格第二节“关键词”；《决定》第四节“无需反复拍板的小项”，第五节 A20 B19 B29 J23 |
| B29 J23 | 中文摘要第三段；ABSTRACT 第三段 | 前：“循环缺少出口”“loops without an exit”。后：“未声明步数上限的循环缺少出口”“loops without an exit where no step limit is declared”。代码核对：编译器只在流程未声明步数上限时检查回边是否构成自然循环、循环内是否有条件或逐项循环的出口（kernel/workflow/compiler.py 945–980 行），与第三章 3.4.2 一致 | 规格第二节“循环缺少出口”；《决定》第四节、第五节 A20 B19 B29 J23 |
| G1 | 中文摘要第三段；ABSTRACT 第三段 | 前：“依据已保存的运行状态、执行结果与变化判定规则”“the saved run state, execution results and change-detection rules”。后：“依据已保存的执行记录与变化判定规则”“the saved execution records and change-detection rules”。核对第四章表 4.1 与代码事实：修改后重新执行时旧运行状态归档，复用判定依据程序步骤记录与模型调用记录；“静态检查利用定义中显式表达的……”与之的对比保留，不加限定句 | 规格第二节“两类依据要分开”；《决定》第三节第 9 项，第五节 A3 B1 E8 G1 |
| A7 B2 J27（实验设计只一句）；完成语气 | 中文摘要第四段；ABSTRACT 第四段 | 前：“将每项任务分别以本系统、Codex 加技能和 LangGraph 重写三种方式实现，进行系统对照，比较……；执行前静态检查与增量重执行在任务修改场景中考察”，两句且读作已完成。后：一句设计语气“设计了本系统、Codex 加技能与 LangGraph 重写三种实现在每项任务上的系统对照，比较……，并在任务修改中考察上述两项机制”；英文 “the thesis designs a system comparison of three implementations of each task …; the two mechanisms are examined within task modification”（复核后中文改为“在每项任务上设计了……三种实现之间的系统对照”，见文末） | 规格第三节“实验设计的复述”；《决定》第二节第 7 条（摘要英文完成语气），第五节 A7 B2 J27 |
| A1 | 中文摘要第三段首句；ABSTRACT 第三段首句 | 前：“围绕任务修改，本文进一步研究两项机制”“With a focus on task modification”。后：“针对任务反复修改时的执行开销，本文进一步研究两项机制”“Addressing the execution cost of repeated task modification”（复核后英文改为 “Focusing on the execution cost incurred when a task is repeatedly modified”，见文末），点明题目中“优化”的对象，只写着眼点不写效果；口径与规格对 1.3 的要求一致（在模型调用之前发现定义缺陷、减少重新执行中重复的模型调用与程序计算） | 《决定》第五节 A1 A11 B6 E6 E15“优化已有具体对象”；规格第三节“1.3 开题对应段”；另一审阅第二节（“优化”的对象是修改后的重复执行） |
| B5 J19 | ABSTRACT 第一、二段 | 中文四类定义原已写“工具、流程、交付形式与智能体规则”，未改。英文前：“tools, workflows, deliverable forms and agent rules”“tools, workflows and deliverables”。后：两处“workflows”改为“processes”，与“流程”对应，不窄化为工作流定义 | 规格第二节“四类定义”；《决定》第五节 B5 J6 J19 |
| B18 J10（英文措辞） | ABSTRACT | “accompanied by task-specific tool implementations …”→“the packages … also contain task-specific tool implementations and the necessary integration code”（译出“另含”）；“serve as instances”→“case studies”；“with this system”→“the proposed system”；“with Codex and Skills”→“Codex with skills”；“interprets and advances the … structures”“so that an interrupted run can be continued”随职责枚举压缩一并删去 | 《决定》第五节 A10 B10 B18 J10；B18、J10 原条目的措辞建议 |
| J21 | 中文摘要末；ABSTRACT 末 | 前：段末占位后无句号。后：占位作独立句，句号在括号外（“【待补：系统对照的主要结果】。”“【待补：main results of the system comparison】.”），占位内容不变（复核后撤回，恢复为段末不带句号，见文末） | 规格第五节 front.md 所列 J21；《决定》第五节 J13 J14 J21 J26（常规校订） |
| A4 K4 | 中文摘要第一、二段 | 核对后未改：首段保留“编排调度、会话管理、输出校验、状态持久化与故障恢复”概括共同执行需要；第二段保留“另含任务专用的工具实现与必要的接入代码”，不使读者以为能力包只有声明式定义 | 规格第二节“共同执行职责的列举”；《决定》第五节 A4 D8 J8 A5 D23 K4 D9 |
| A10 B10 J10（压缩篇幅） | ABSTRACT 第一段 | 前→后：“are increasingly being applied”→“are increasingly applied”；原以分号连接的长句在 “deterministic engineering computation” 后断开，后三个分句另成一句，以分号分隔（“…consistency; their execution …; and their requirements …”）；“their execution takes a long time”→“their execution is lengthy”；“may change”→“change”；“tools, workflows and deliverables”→“tools, processes and delivery requirements”（workflows→processes 见 B5 J19 行，deliverables→delivery requirements 与中文“交付要求”对应）；“yet they share”→“yet share”。初改曾把第二句改为 “steps that combine model reasoning with …”，复核后已恢复原稿主谓结构（见文末） | 规格第五节 front.md 英文约 300–350 词 |

## 核实

- 静态检查的时机与类别：加载时核对引用；编译时检查未定义变量读取（compiler.py 1027 行）、上下游数据模式可赋值性（compiler.py 876–896 行）、循环出口（compiler.py 945–980 行，仅在未声明步数上限时）；启动时先编译并绑定工具，再建立运行状态（代码事实 runtime.md 第 1.3 节，generic_binding.py 163–201 行）。摘要“在建立运行状态和发起模型调用之前检测……”成立。
- 修改后重新执行依据：续跑时若当前定义编译结果或步骤代码摘要与保存的不同则改为重新执行，复用依据程序步骤记录与模型调用记录（代码事实 runtime.md 第 1.2、8 节；第四章表 4.1）。摘要“依据已保存的执行记录与变化判定规则……复用满足条件的已有结果”成立。
- 摘要不含文献引用，本轮无需核对一手文献。
- 未发现新的代码层面问题。

## 未改及原因

- B26（基线名称的解释）：规格第二节要求在正文首次出现处（1.2.4 或 6.1.2）用半句解释“Codex 加技能”；摘要只列名称，不加解释，以控制篇幅。
- J21 的全稿统一：《决定》列为常规校订，占位替换后统校；复核后本文件恢复与 ch1 1.3 相同的段末无句号写法，不先行改动。
- 关键词分隔符：维持中文“，”、英文“, ”，与学院模板一致（J23）。
- 【待补：系统对照的主要结果】：属实验后处理（《决定》第五节 A19 J25 C28 D17），结果出来后中英文同步回填。
- 中文第一段未被点名，保持原样；英文第一段仅为压缩篇幅作句式调整，见上表（规则第 11 条最小改动）。

## 需重绘的图

无。

## 复核后修正（2026-11-04，据两位复核者意见）

| 复核意见 | 判断 | 位置 | 改了什么（前→后） | 依据 |
|---|---|---|---|---|
| 1 英文首段第二句语义偏差（fact） | 采纳 | ABSTRACT 第一段第二句 | “…processing steps that combine model reasoning with deterministic engineering computation.”→“…processing steps and require model reasoning to work together with deterministic engineering computation.”。初改的定语从句使每个步骤都兼含模型推理与确定性计算，与中文“（任务）需要模型推理与确定性工程计算协同完成”不对应，也与模型步骤、程序步骤分开声明与执行的结构不符；恢复原稿主谓结构，分号改句号的拆句保留 | 规格第一节第 11 条（最小改动）；规格第五节 front.md“中英文内容一一对应” |
| 2 英文第二段首句与末句（language） | 采纳 | ABSTRACT 第二段 | “studies an approach”→“studies an organizational approach”（对应“一种组织方式”）；“A unified runtime … assumes the common responsibilities above.”→“The unified runtime … takes on the common execution responsibilities listed above.”（运行时已在前句引入，用定冠词；补 execution，对应“上述共同执行职责”） | 规格第五节 front.md“中英文内容一一对应” |
| 3 英文第三段首句（language） | 采纳 | ABSTRACT 第三段首句 | “Addressing the execution cost of repeated task modification”→“Focusing on the execution cost incurred when a task is repeatedly modified”，避免读成编写修改本身的开销，对应“任务反复修改时的执行开销” | 规格第三节“1.3 开题对应段”（优化的对象是任务反复修改时的执行开销） |
| 4 占位标点（consistency） | 采纳 | 中文摘要第四段末；ABSTRACT 第四段末 | “【待补：系统对照的主要结果】。”→“【待补：系统对照的主要结果】”；“【待补：main results of the system comparison】.”→“【待补：main results of the system comparison】”。已核 work/ch/ch1.md 1.3 三处段末占位均不带句号，work/ch/ch6.md 有 6 处句号在括号内；只改本文件会形成第三种写法，恢复与 1.3 一致，全稿占位标点留待统校 | 《决定》第五节 J13 J14 J21 J26“占位替换后统校” |
| 5 中文第四段定语过长（language） | 采纳 | 中文摘要第四段 | “设计了本系统、Codex 加技能与 LangGraph 重写三种实现在每项任务上的系统对照”→“在每项任务上设计了本系统、Codex 加技能与 LangGraph 重写三种实现之间的系统对照”，与 ch1 1.3（5）“三种实现之间的系统对照”一致；英文对应句不变 | 规格第二节（全稿用语一致） |
| 6 改稿记录漏登英文首段改动（rule） | 采纳 | 本记录逐条处置表、“未改及原因” | 表末补“A10 B10 J10（压缩篇幅）｜ABSTRACT 第一段”一行，逐项列出前→后（并补列了复核者未列的 “takes a long time→is lengthy” 与分号重排）；“第一段……保持原样”一句改为“中文第一段未被点名，保持原样；英文第一段仅为压缩篇幅作句式调整，见上表”。初改表中被本节取代的行（A10 B10 B18 J10、A7 B2 J27、A1、J21）已加注“见文末” | 规格第六节第 2 条 |

复核后篇幅：全文汉字 710 → 661（初改 659）；中文摘要正文（不含关键词行）汉字 681 → 629（初改 627）；英文摘要正文 425 → 368 词（含占位中的 6 个英文词；不计占位 362 词），3046 → 2710 字符。英文四段分别约 91、89、113、75 词。不计占位比“约 300–350 词”的上限多十余词，原因是第 1–3 条为恢复语义对应增加了 12 个词；末段仍最短，KEY WORDS 与末段是否同页，按《决定》第一节在定稿 PDF 中与关键词一起核对。

复核后通读：中英文四段逐段对应；关键词与 KEY WORDS 与规格第二节一致；摘要无图表号、式号、节号回指，也无引用键；未出现规格第一节禁用的撇清句、代码标识符和禁用词；未涉及暂停中的三类句子。未发现新的代码层面问题。
