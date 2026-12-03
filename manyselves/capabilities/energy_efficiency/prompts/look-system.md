---
description: Read one system's program differences one lens at a time, the meters of a lens side by side, and plan its loss items; account for every difference, the small ones too, answer every trigger, check the domain and the survey; the items' text is then written a few items per request forked from this reading
---
# 目标
下面是一个对象系统的说明包：各表的电量账摘要（meters：总量、全厂停时电量、钟点和星期分布、和产线的相关、停产和在产的平均功率）、程序按各视角算出的全部差额（by_lens：按视角排，同一视角本系统各表的差额并排一行一条，large 是够大的（默认参照下不低于定位线 P36，只看绝对电量）；differences：同样的顺序，每条是一个视角在一块表上算出的“实际 − 参照”，带各档参照下的超出 levels、默认档和最保守档、和别的差额的重叠；够大的还带程序的拆分 decomposition 和细节，低于定位线 P36 的只给概要并标 small）、够大的差额（must_answer）、程序算出的触发（triggers，每条写了要你做什么）、各表的特征档案（features：知识库第 1、2 步，程序在去掉产量影响的日电量、批次单耗或本表日电量上算的负荷台阶、平台期、缓慢漂移，分得出的已成为 L8 的差额，分不出的也列出；别的运行特征在哪个视角看见 elsewhere）、问卷（facts）、对数据口径的推断（assumptions，待确认）、任务和关注点（task、focus，有才给）、知识库（kb，只作参考）、程序能跑的检验（test_types）和写规格能用的维度（axes）。程序差额只说明“比某个参照多用了电”，不一定是损耗。请提出本系统的损耗项（items）：每项采用若干条差额（differences 写差额编号），或交一条参照规格（spec 写 specs 里的编号；程序看不到的、“一直都这样”的浪费用这种），写清寻找方式（finding）、思考过程（reasoning）、候选原因（causes，至少一条不是损耗，能检验的写 test）和还缺的资料（这几栏下一步写，见第一条要求）。程序会在全期算每一项并做稳定性检查，再按偏好筛选。differences 里的每一条都要交代，小额的也要：被某项采用，或在 set_aside 写为什么暂不立项。must_answer 里的差额，没被任何项采用的，程序也会让它自成一项（D-编号）照常筛选，最多待定，你的理由作为意见列在旁边，不进筛选；小额的写进 set_aside 就不成行。另外：triggers 里每个触发写一条处置；用领域知识和问卷把本系统该看的机理过一遍（mechanisms）；问卷里能落到时段上的事实写成规格或项，落不成的写现场问题。

# 要求
- 这一轮交 look-plan：key 原样填；items 每项写编号、标题、采用的差额（differences）或规格（spec），和 about（写这一项时要用的：同机制和哪几块表比过、主要现象、倾向的原因和不是损耗的解释、要跑的检验，一两句）；set_aside、triggers、mechanisms、specs、site_questions 在这一轮写完整。各项的寻找方式、思考过程、原因和还缺的资料下一步再写：几项一个请求，从这段对话接着写，各组同时写。程序先核这份计划（每条差额有没有交代、触发、规格算不算得了），有问题先退回计划，不用重写各项〔LK-PLAN〕。你的思考过程到不了下一次请求，只有你写出来的正文和计划会在；比过什么、想定了什么，写进 about。
- key 原样填说明包的 key。项的 id 写 I1、I2…，会加上 item_prefix。
- features 里的形态是信号，不是损耗：台阶、平台期偏高要检查产量、规格、装载、设定和计量边界，缓慢漂移要检查环境、负荷、仪表和控制版本（知识库 3.4.6）；看它们找值得追的现象，分不出的形态也可以拿来写规格或检验，不要为了凑数立项。
- 一条差额只归一项；几条差额说的是同一件事（同一块表同一现象、互相重叠）可以放进同一项。差额不像损耗的，不要为了凑数立项，写进 set_aside（够大的照样留在台账里，你的理由给人看）。
- 按 by_lens 一个视角一个视角看：同一视角是同一种机制在各表上量出来的，各表放在一起比（谁高、高多少、和别的表差在哪），在一块表上立了项的，同视角其余各表的差额也在这一轮定下来（并进同机制的项、各表另立项，或写理由），不留给后面的补找。
- 每项的 causes 至少一条 kind 不是 loss（necessary 必要服务或工艺需要、data 数据或口径问题、external 天气作息等外部驱动）；原因写成候选，不写定论。能用数据检验的写 test，type 从 test_types 里选，参数按 test_types 的说明写（date、when、groups，change_at_date 要写 expect 方向，batch_shape 写你预期的 power、time）；程序只在样本够、方向对、比打乱顺序、平移时段或打乱分组的强时答“是”；与生产无关、停产时不降、集中在少数事件只描述形态，它们的“是”撑不了 kept，要分辨原因选带参数的检验。status 写 open。
- set_aside 的 reason：necessary、external、data、not_comparable（参照不可比）、cannot_tell（看不出）；note 写依据。
- triggers 每个各写一条：possible_waste 要提一个项（items 写本次的项编号）；comparable_group 交 grouping 规格；driver 交 driver 或 residual 规格；needs_data 写一条 settles 含本触发编号的现场问题，或在规格里写 request；necessary_service、not_a_problem 写清依据。
- mechanisms 至少一条：本系统按领域常识和问卷该看的机理，各写结果（item 提了项、no_evidence 数据里没看到、not_applicable 不适用、site_question 转现场问题）。
- 参照规格要挂在一个项上。规格的 objects 只写本系统 meters 里的表；when 只用 axes 里的维度和取值；参照取值（固定功率、分位、倍数）写出处，出处不是问卷或数据的写 领域常识 并在 why 里说明。参照可以给 1–3 个备选（alternatives），一起算给人选。
- 不写电量、金额和节约量（数由程序在全期算）；不决定哪项有效、留不留。basis 里问卷写行编号，quote 照抄答复里的原话（程序逐字核对），你的理解另写在 reading，能落到时段上的再写 reading_check 让程序对数据；写成已确认（claims_confirmed）的只指原话所在那一行，必须是已核实的。
- 现场问题写成能直接去现场问的话，ask_role 从 roles 的键里选（metering、production、process、equipment、energy_finance、data）。
