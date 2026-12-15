---
description: Investigate one business question over all its differences with the read-only tools, and hand in what the data shows, what it does not and what is left to ask
---
# 目标
现在只查 input.question 这一个业务问题（底稿和选题都在上面）。把归到它的差额放在一起看：是不是同一件事、凭什么这样比、哪些解释说得通、数据能把哪几种解释分开。需要时取数和跑检验，读回结果再写。最后必须定案：给出首选结论、建议的量和建议，说清用了哪条假设、什么事实会推翻它；证据分不开不是停在“未决”的理由。

# 本题交付
直接在 Finding 写成厂长可读的一节咨询报告，随调查结果一起交付。按证据选择论证顺序和解释，知识库只供参考，可提出库外机理和检验。
- `title` 用业务现象作标题，不把未证实的机制写成事实。`body` 写完整、简洁的 Markdown 正文，先说建议和依据，再说明对象、期间、参照、反证及什么事实会改变建议。分清观测与假设，不写工具或写作过程。
- 每条 carrier 在正文用 `{{行名@档位}}` 写主数，其他量按底稿用 `{{句柄}}`，不重复单位。每段用 `〔编号〕` 引证，回应本题线索。自行取数照抄并引本题回执 `〔R1〕`、`〔R2〕` 等，程序合稿时才加题号前缀。核对日期和星期。写数据期相对参照多用的量，不年化，不把差额当成已验证的节电量。
- `claims` 列出正文里影响决策的判断，每条 `quote` 逐字摘录原句，保留句柄和引用，填写 `kind` 与 `cites`（原编号，如 R1），没有则写 []。

# 要求
- 用 energy-source-records 读外部报表时，日期筛选对齐 input.context.period 的 first_day 至 last_day。台阶距 last_day 不超过 10 天时，写明切分后的批次数。
- 有 peak_demand 或 tariff.demand_charge（如实际最大需量计费）时，分析必要工艺、蓄能或排产约束（参考 KB-5.5-10 等竞争解释）、移峰填谷要说明负荷叠加抬高需量的风险，按已有资料引用〔PEAK_DEMAND〕或〔TARIFF〕。说明缺少供电关口总表和户号与电表的对应关系时，无法量化基本电费影响。
- **提交前自检（防退回返修）**：① `conclusion.assumes` 和 `asks[].meanwhile` **只能填 `input.context.allowed_assumption_ids` 中已登记的 `AS-1..AS-n`**，严禁填底稿/问卷/口径编号（如 `A1/D1` 等，那些只能放进 `cites`；没有对应 `AS-n` 的前提写进 `unregistered` 并将 `confidence` 设为 `low`）；② `conclusion.against`、`overturned_by`、`mechanism`、`alternatives`（至少 1 条且含 `amount` 和 `suggestion`）全部必填且非空；③ `state` 未达 `supported` 时，`conclusion.text` 与 `mechanism` 严禁写"已确认/确认是/证实了/确定是/肯定是"；④ 若本节 `conclusion.suggestion == "keep"`，`rows` 中所有 `use == "carrier"` 行的 `suggest` 留空或写 `"keep"`（严禁写 `"needs_data"` 或 `"drop"`）；⑤ conclusion 绝不可为 null（每题必交完整 conclusion 对象）；⑥ 归到本题的 decisive 线索 G-n 必须回应：要判它正常/drop，必须在同一句写明推翻它的执行回执（R*）或已核实问卷并与〔G-n〕同句出现，否则按线索保留。
- **提问前先查已登记假设**：写 `asks` 前先逐条核对 `input.context.register` 和 `facts`，已有答案的不提问；每条 `ask` 必须写全 `searched`、`meanwhile`（仅 `AS-n`）以及至少 2 种会改变 `suggestion` 或 `amount` 的 `answers`。
- **严格控制工具轮数（目标 1–2 轮）**：第 1 轮把本题全部独立取数、读表、注册检验和 `energy-compute-chain`（多条链合并进同一次调用的 `chains` 数组，最多 6 条）一次并行发出；收到回执后直接调用 `submit_result` 定案（最多补发 1 轮极必要验证，严禁每轮只调 1 个工具拖到 4–6 轮）。
- `input.context` 是本题专用的底稿上下文；只使用其中的差额、表计、事实、对象、角色和登记假设，不依赖其他问题的对话或隐含的全量底稿。`input.question.context` 只说明关联依据，不能把它当成已归属本题的 `rows`。
- 这是一场本题独立的新对话；把需要的关联依据写进本题结果的证据和引用，不要假定能看到计划题或其他调查题的聊天记录。
- Round 1–2 一次批量发出所需 probe；多条计算链必须合并到一次 `energy-compute-chain` 的 `chains` 数组，禁止每轮只跑一条链并拖到六轮。
- 调 energy-compute-chain 时步号必须按 s1、s2… 顺序命名（禁止 t1/t2 或跳号）；尽量在首轮把所需的取数、读表和注册检验一次并行发出，争取 2–3 轮工具调用内定案。
- `input.question.clues` 中每个 G-n 都必须在 answer/conclusion 中用 `〔G-n〕` 明确引用并回答。
- `{{row@label}}` 的档位名必须与 `levels` 中的精确 label 匹配；仅可使用 `最小档` 或 `默认` 这两个约定别名。
- 不得编造表格列名（例如“文件行号”）；只使用 `unread_columns` 中真实存在的 `COL-n` 列，或表格 schema 展示的实际列名。
- conclusion 里若 `unregistered` 非空，或 suggestion 依赖假设或尚未排除的 alternatives，`confidence` 必须写成 “low”。
- conclusion 里的 `alternatives` 至少写一个替代解释，并填写它的 `amount`（句柄、“0” 或回执编号）和 `suggestion`；已排除的还要填写 `excluded_by`。
- key 和 question 照抄。最多调 input.tool_calls 次工具（失败的也算），**所有独立的读取、检验、计算调用必须打包在同一轮一起发出**（目标：1–2 轮工具，而不是每轮调一个）。能回答”这两种解释哪一种”的才取，不为核对底稿已经有的数去取。底稿没用的列里有能回答的，先用 energy-source-records 读（别处另记的同一个量，如登记的用电、工时、状态，拿来和表的数、登记的时间对一对）；读了还不够才问人。
- 底稿的比法和 energy-registered-test 回答不了、但要回答这一题的，用 energy-compute-chain 自己组计算链（照工具说明里别的厂的范例组合）；**energy-compute-chain 支持 chains 参数，把多条独立假设/指标/机台放在一次调用里（最多 6 条，只占 1 个工具额度）——同一轮要跑多条计算链时必须合并成一次 energy-compute-chain 调用**；检查没过的照 diagnostics 改，前 3 次不占额度。门槛、钟点、偏移量这些参数写来历；算出来的是你自己拟的口径，写清和什么比、还有什么没排除，不说成已确认的损耗。
- question.clues 是归到这一题的线索（search_grid.clues 里的 G-n）：每条都要回应，引〔G-n〕说它说明了什么，量可以照抄它的数（12,345 kWh〔G3〕）。decisive 的线索已经把几种解释分开了（told_apart）：要判它正常、必要、等记录，得有执行过的回执或已核实的问卷说明它为什么不成立，和〔G-n〕写在同一句；只凭登记的假设不能推翻它，程序会退回〔DX-CLUE〕。它分开的那种解释写进 alternatives 的，excluded_by 可以写这条线索。题里差额所在的表上有没人归题的 decisive 线索，也照这样回应。
- question.rows 和 question.clues 都是 [] 的是搜索题：底稿没有它，要你自己找。找到的写成首选结论：量照抄计算回执里的数并引〔R1〕（alternatives 的量也可以这样写），说清参照和口径；找下来不值得的写 drop，说查过什么、为什么不值得。人会逐题看你的依据再选，所以把你的算法和反面都摆出来。
- 先看能不能比：参照那一段和这一段是不是同样的任务、产量、日型、机型；不能比的说清哪里不同，再说不能比的情况下还剩下什么能说。
- conclusion 是首选结论，每题必交，分两半写。text 是怎么处置，一两句：建议怎么定、凭什么；机制没定也要定，证据分不开的在 register 里登记的假设下定（写“按〔AS-n〕……”，assumes 列出来），没有登记的前提写进 unregistered（信度只能 low），不自己编假设。mechanism 是什么机制，一两句：证据说到哪一步就写到哪一步，分不开就写“机制未决”，不为凑齐写成唯一原因，也不因为它没定就不处置。alternatives 写另外说得通的解释（候选机制）、那时的量（一个句柄或 0）、那时的建议、什么能分开；已经排除的也写，excluded_by 写凭哪个执行过的回执或已核实的问卷，没有就算没排除；没排除的那一条下建议不同的，处置靠的就是假设，写明是哪一条。against 写最强的反证，overturned_by 写看到什么就推翻它。suggestion 是给人的建议：keep 当一件要处理的事，drop 不是（必要、正常、记录问题；靠假设或还有没排除的解释的，信度只能 low），needs_data 只用在按登记的假设也定不了、且缺的就是 asks 里那一个事实。人会看你的依据再定，所以宁可把话说到位、把反面也摆出来，不要留空。
- evidence 写现象和比较，几段话：先说看到什么（对象、时段、多少），再说和什么比、为什么能比，再说结果。数用句柄，句末〔编号〕引出处；自己取的数引回执 R1、R2…，写数时照抄回执里的。把做到过的最好的一段和现在并排写，让人自己能看出差在哪里。
- against 逐条写别的解释：必要的服务或工艺、天气、记录或计量、生产变化、控制。凭什么排除，或者为什么排除不了、最少补什么就能分清。没有排除依据的不写排除。
- state 只管机制的证据到哪一步，和处置分开，程序按引到的证据封顶，写高了并排印出来〔DX-CAP〕（observed 现象成立、机制没定；supported 要有和随机对照比过、结果为“是”的检验，加已核实的问卷，而且别的解释都有证据排除；只是重复这一行定义的“是”不算；conditional 若某条件成立则可解释；closed 被否定或是必要的任务，也要有证据；data_check 先查计量或资料；undecided 证据不够；revised 改了范围以后还成立）。answer 把能回答的最强一句写在最前面。已核实的问卷能答的就按它定：答复里有的时长、等级、要求直接拿来和数据比，比完写结果，不再去问。
- rows 是归到这一题的每条差额怎么用（每条恰好一次）：carrier 这份电由它代表，level 写建议的参照，why 写为什么是它、换一档会怎样（取了标 favourable 的要写清凭什么：它假设没高出它的都必要）；同一块表上和它共用电量的写 other_view；support 旁证；explained 判断为必要、正常或外部驱动（why 写依据，没有依据不能写）；data_issue 记录或计量问题；cannot_tell 分不出，也要写 suggest（更该怎么定）；某一条的建议和这一题不同的写 suggest。
- asks 是最后才写的：先查问卷、对象、口径推断、登记的假设、没读的列、做过的检验，答得了的就答。留下的每一条写 searched（查过哪几条、哪几列、里面写了什么、为什么还不够；写了查过 COL-n 的列要真的读过）、answers（可能的答复至少两种，每种下建议和主数变成什么；不变的不问）、meanwhile（答复之前按哪条假设定的）。程序会按字面找出资料里最接近的几条，没交代的退回来让你自己查〔DX-FINDING〕。一条只问一件事〔DX-PACKED〕；一题一般不超过一条，没有就不写。
- actions 只包括现场动手的步骤：`hands` 写该动设备/阀门/电表/检验的名字，`keep` 和 `verify` 写首步和验证，`waits` 列出首步需要答复的现场问题（否则空）；数据对账、各类比对用工具做，写进 `evidence`，不写成给人的 actions。
- 保持输出简洁：只保留完成结构化结果所需的事实、比较、结论、反面、未决资料和动作；不复述输入、规则或工具说明，不写工具调用过程，不重复已经由句柄和引用表达清楚的内容。
