# 台账中心的协同与核验

## 概括
当前 main 分支里，配电安全评估报告能力包的研究内容 3 落在一条以“判断台账”为中心的流程上。所有报告角色都由同一个智能体定义（report-consultant）承担，靠不同任务、不同对话键和不同输入包区分：模块作者、跨模块审查人、模块审查人、撰稿人、总编、核对员。程序负责证据整理、确定性计算、数值槽位、引用和覆盖核对、资料缺口分类、跨模块关联的结构过滤与分流、审查包组装、意见并稿与依据校验、修订影响分析、组稿与渲染；模型只负责判断、提关联、审查、成文。台账每行对应“一个对象 × 一个检查点”，处置有 4 种取值（关注/正常/不能判定/不适用），证据状态有 5 种；不能判定行的资料缺口由程序按所引记录归为 6 类。审查目前只有两个视角并行：模块审查（含同类情况）和跨模块关联审查。原来的“对象视角”已在 2026-10-24 并入模块审查。写作之后默认走“联合核对”：每个撰稿人一份核对包，里面同时有它的第二章小节和落在它判断行上的第一、三章条目。核对发现判断行本身有错时，先改判断行，再由程序把改动带到所有引用它的地方。修订报告时，程序按事实编号和文本差异决定重判哪些行；输入与上一版完全相同的小节和章节，直接沿用上一版终稿。

## 机制

### 结构化判断台账（判断行中间表示）
- 问题：长文本报告一边判断一边写作，容易出现事实偏差、前后矛盾和无从追溯的结论；需要一种在成文之前就把结论固定下来、可供程序核对的中间表示
- 机制：作者按“对象×检查点”提交判断行 JudgmentRow。字段包括：编号 id（J-模块-序号）、小节、对象、检查点、处置、证据状态、引用的事实编号 evidence_ids、计算编号 calculation_ids、照片编号 photo_ids、知识单元 rule_refs、依据 basis（只给审查看）、给读者看的问题陈述 finding（不超过 60 字）、风险等级、后果 hazard 及其出处、机理、成立条件和待核事项、措施 action（措施/优先级/时限/时限理由）、缺口 gap（缺什么/影响/补救动作/补救方式）、跨模块关联 relations。模型层校验强制：关注行必须带风险等级、后果和措施；不能判定行必须带缺口。行只通过编号引用证据记录，不复制原文。
- 依据：domain/judgment_ledger.py:40-44（Disposition、EvidenceStatus 等枚举），:91-110（JudgmentAction、JudgmentGap），:111-149（RowRelation），:151-222（JudgmentRow 及 disposition_carries_its_fields 校验）；tasks/judge-module.yaml 约束条目
- 建议位置：第4章 4.2 结构化中间表示设计

### 判断行的程序化一致性校验
- 问题：模型可能引用不存在的编号、漏判记录、把多个对象并成一行、编造数值、把内部流程用语或说明文字写进报告
- 机制：ledger_findings 逐行检查：编号重复；小节越界；事实、照片、计算编号不存在；非不能判定行没有引用事实；关注行或不能判定行涉及多个对象；后果出处不在本行引用里，或缺成立条件；关注行缺 finding 或 finding 过长；印刷字段含内部流程用语或编号（PROCESS_TERMS）；与写作说明连续 12 字以上相同（copied_text.MIN_CHARS=12）。另外检查本模块事实是否全部被某行覆盖，未覆盖的事实以事实编号为键给出阻断意见。数值核对：checkpoint、basis、hazard 里带单位的数值必须出现在本行所引资料的数值集合中，否则只作提示（minor）。“个”“倍”这类派生量不查。
- 依据：domain/judgment_ledger.py:444-566 ledger_findings、:593 _hazard_problems、:620 _uncited_values、:1536 PROCESS_TERMS；domain/copied_text.py:26；runtime/ledger_tools.py:1306 build_ledger 调用处
- 建议位置：第4章 4.3 确定性校验

### 证据状态与资料缺口的规则化判定
- 问题：模型对“缺资料”“未填写”“只有状态”等情形措辞不一，容易把“未提供”写成“缺失/不存在”，造成事实偏差
- 机制：第一，settle_evidence_status：一行只引汇总表条目时，程序把“现场确认”降为“来源作者意见”。第二，gap_kind 只看所引记录、不看措辞，按顺序判定：无引用→没有对应记录；收资表“具备情况”为 NG→收资表记为不具备；所引记录有空栏且缺口描述点名该栏→原表未填写；有读数→有读数缺判定参数；全部是汇总表条目→只有原评估结论；否则→只有状态记录。缺口类别决定证据状态（STATUS_OF_KIND）、默认补救方式（DEFAULT_FILL）和报告措辞（wording）。缺什么相同的行（类别加结构键相同）合并为一条缺口条目，按多数行所在的小节落位，其他小节只作指引。
- 依据：runtime/gap_entries.py:40-66（六类及映射），:103-127 gap_kind，:130 settle_gap_kinds，:140 _key，wording，:232 gap_entries；domain/judgment_ledger.py:572 settle_evidence_status
- 建议位置：第4章 4.3 确定性校验 / 4.2 中间表示

### 确定性工程计算与数值槽位
- 问题：大模型自己数数、做比值或抄数值都容易出错，计数和数值配对尤其容易错
- 机制：compute：只有前提齐全时才算剩余容量（容量×(1−负载率)），否则记一条 CalculationGap；温升缺环境温度时同样记缺口。statistics：按“同一表同一列”统计 OK/NG 计数和对象名单、各取值计数、对象个数，数值列算排序、中位数、最大/最小比、最大/次大比、对象相对中位数的倍数（区间量如温度改算差值），不施加任何阈值。值槽位 slot_table 给每个声明值（V-）、计算结果（K-）、对象名单（S-）分配编号；正文写〔V-0001〕之类的占位符，组稿时由程序填值。slot_check 和 mispaired_slots 检查不存在的槽位、对象与数值错配，结果作为阻断意见；疑似错值只作提示。
- 依据：domain/calculations.py:43 compute，:155 statistics；domain/value_slots.py:1-35 文档、:61 slot_table、:260 fill_slots、:337 slot_findings、:446 mispaired_slots；runtime/ledger_tools.py:840-843（prepare_context 中计算）
- 建议位置：第4章 4.4 确定性计算工具与智能体推理的协同

### 分组并行判断（模块责任专家）
- 问题：5 个评估维度（2.1–2.5）的记录量大，一个上下文放不下；不同维度需要不同的专业视角
- 机制：prepare_context 把每个模块按小节连续切组，每组约 60 条记录（JUDGE_GROUP_RECORDS），组内行号起点相隔 100。每组单开一个作者对话，输入依次是：委托与结构、项目图谱、程序统计、篇幅参考、判断条件、本模块知识、专家版方法、本组记录（另含别的模块对同一对象的记录和项目级记录）。别的对象只在图谱里列出位置和条数。角色画像取自 module-roles.yaml。用 map 并行，最大并发 8。
- 依据：runtime/ledger_tools.py:821-1040 prepare_context；runtime/context_packs.py:521-532 section_groups；workflows/report-ledger.yaml judge-modules（max_concurrency: 8）；workflows/ledger-module-judgment.yaml；domain/module-roles.yaml
- 建议位置：第4章 4.1 多智能体分工

### 跨模块关联的提出—审查—双端确认机制
- 问题：同一对象或同一系统的问题分散在不同模块里，需要显式记录“加重/解释/排除/改变”关系，同时要防止凑数和凭空推测
- 机制：(1) 作者判断完后，在原对话里接着做关联：候选范围是同对象的别模块行、同配电房被标记的行，以及全部被标记行的一行摘要；候选记录按 90k 字符预算加入。(2) 程序 checked_relations 删掉以下关联：所引行不存在、引到本模块、同一观测（同一单元格）、知识库未收录且没写机理和条件、标“待核实”却没写缺什么。(3) routed_relations 把三类结构上不算关联的行对分流出去：两端都不能判定、一端不能判定且属于项目级、同一配电房两条关注且都没有读数。前两类并入缺口条目的“还影响哪些判断”，第三类并入同室列表。(4) 跨模块审查同时核对已有关联、提议漏连；提议经程序过滤后送给两端作者。(5) 只有两端作者都采纳，提议才成立（_adopted_by_both）。(6) 审查判定关联不成立、且一端已撤回时，另一端随之删除（drop_mirrored_relations）。
- 依据：runtime/ledger_stage_tools.py:148-217 _checked_proposals，:219 plan_relate；runtime/cross_module.py:295 checked_relations；runtime/relation_routes.py:59 route，:79 routed_relations；runtime/ledger_tools.py:744 _adopted_by_both，:1415 apply_relations，:1788 finalize_ledger；domain/judgment_ledger.py:687 drop_mirrored_relations；tasks/relate-judgments.yaml、review-cross-module.yaml、revise-judgments.yaml
- 建议位置：第4章 4.5 跨模块关联

### 双视角并行审查（模块视角＋关联视角）
- 问题：单个审查人面对全量材料时注意力被稀释；同一类记录在不同房间、不同模块被判得宽严不一
- 机制：plan_review 生成两类输入。模块审查包每模块一份：本模块的行、所引事实、同类情况（同表同栏，即 sheet+栏名+读数标签相同）下的全部记录和别模块的行、所引知识单元正文、判断条件、专家版判断方法、计算、程序挑出的可疑行、读图有疑问的原图；不看跨模块关联。关联审查共享一个前缀（图谱、关联方法、被标记行和关联两端全文、所引记录）；超过 440k 字符时按站点切分，每片最多 8 条关联、40 个焦点行。两类审查 parallel 并行：模块审查并发 5，关联审查并发 12。gather_reviews 按行合并两类意见，严重度取较高者，并标注来自哪个视角。
- 依据：runtime/ledger_stage_tools.py:58 LENSES、:85 merged_finding、:292 plan_review、:347 gather_reviews；runtime/review_packets.py:39 program_checks、:111 packet；runtime/case_review.py:38-93；runtime/context_packs.py:377-378、:398 cross_batches；workflows/report-ledger.yaml review-lenses
- 建议位置：第4章 4.6 多维核验

### 阻断驱动的定向返修与轮间程序复查
- 问题：全量重写代价高，还可能引入新错误；需要只修被点名的行，并保证修订不丢记录
- 机制：merge-review-findings 合并程序意见与审查意见：同一目标只要一方阻断即为阻断，别模块的行另放 foreign。只有存在阻断意见或关联提议时才回到作者对话返修。作者用补丁（patches）只改被点名的字段，也可新增行、删除行，或用 responses 说明不改的理由。recheck_judgments 对改动行重跑 ledger_findings，并检查修订前被引用、修订后无人引用的记录。仍有阻断就再退回一次，同样复查后至多再退回一次，所以一组最多 3 次修订。close_review 汇总补丁；finalize_ledger 统计仍未回应的阻断意见，写入交付记录。
- 依据：workflows/ledger-module-settle.yaml；runtime/ledger_tools.py:1596 merge_findings、:1654 recheck_judgments、:1745 close_review、:1788-1850 finalize_ledger；domain/judgment_ledger.py:391 apply_row_patches
- 建议位置：第4章 4.6 / 4.7 返修闭环

### 意见依据校验（可核对性约束）
- 问题：审查人和核对员本身也会出错，作者照着错误意见改就会引入错误
- 机制：每条意见要在 grounds 里写出依据材料的编号（J-/E-/P-/V-/K-/S-/KU-）。grounded 只保留确实在所给材料中出现的编号，并附上原文摘录（200 字）。阻断意见引不出任何有效编号时，降为 minor，并加前缀“无法核对”。作者可以对照原文后拒绝意见。
- 依据：runtime/grounds.py:23-61；runtime/chief_fact_packets.py:437 apply_fact_findings；runtime/ledger_tools.py:3513 settle_recheck
- 建议位置：第4章 4.6 多维核验

### 按台账成文与程序化表格
- 问题：正文与结论不一致，表格结构随模型随意变化，数量和对象写错
- 机制：finalize 之后，程序为每个小节生成写作简报：本节判断行、关联行、缺口条目、标准名、槽位、section_state（全部正常/全部不能判定/有问题/无记录）。apply_story 用并查集把成立的关联连成跨模块主线（至少两个模块，待核实的关联不入链）。写作按约 60k 字符分组，每组一个撰稿人对话逐节写，并发 8。问题表 problem_table、3.2 行动组 action_groups（按优先级+检查列分组排序）、健康度表等由程序从结构化字段生成；正文只放 [[问题表]] 标记。总编先写第三章，check-chief-tables 程序检查（措施行是否全部入表、行号存在、时限一致、槽位等），有阻断时修订一次，再写第一章。
- 依据：runtime/ledger_stage_tools.py:511 apply_story、:730 relation_lines；runtime/context_packs.py:535 writing_groups；domain/judgment_ledger.py:743 problem_table、:1089 action_groups、:1435 chief_findings、:1247 deadline_findings；workflows/ledger-chief-draft.yaml；tasks/write-section.yaml
- 建议位置：第4章 4.7 按台账成文

### 联合核对与判断行改动传播
- 问题：成稿阶段的编辑和事实核对分开进行，会重复读同一批材料；某处错误如果源自判断行，只改正文会造成第二章与第一、三章不一致
- 机制：默认 review_mode=joint。plan_joint_review 为每个撰稿人生成核对项：它的小节、判断行、关联行、写手拿到的同一批记录、主线，以及落在这些行上的第一、三章条目（每条带所引行、记录、数值和计数）。每项最多 8 个单元（一个小节算 2 个），不超过 300k 字符，超出就续开一项；不再附写手资料包和项目图谱。并发 32。核对员在 rows_also 里点名“判断行本身也写错”的行；程序把这些行交原作者改（并发 5），apply_row_fixes 再把改后的行连同改前对照，送到所有引用它的小节撰稿人和第一、三章条目。随后总编修订与撰稿人修订并行，各自一次；改动部分在新对话里再核对一次，仍有阻断就再退回一次。
- 依据：runtime/ledger_tools.py:190-211 REVIEW_MODES/review_mode、:2955 plan_joint_review、:3078 apply_joint_review、:2596 apply_row_fixes；workflows/ledger-joint-draft.yaml、ledger-row-fix.yaml、ledger-rows-finish.yaml、ledger-section-revise.yaml、ledger-chief-finish.yaml；tasks/review-joint.yaml
- 建议位置：第4章 4.6 / 4.7

### 总编章节分包事实核对（分离模式）
- 问题：一个核对员通读第一、三章全部内容时容易漏看，结构化字段生成的表格也看不到
- 机制：chief_units 把第一、三章拆成段落、健康度行、重点风险、实施阶段、3.1 汇总与详述、跨对象结论、3.2 行动组等单元。每个单元配上所引行（段落没有引行时，按点名的对象取其关注/不能判定行）、源记录全文（不截断）、相关槽位值和列计数。按维度排序后贪心装包：每包至多 8 个单元、约 15000 字符，行的 basis 截到 300 字。在 separate 模式下，第三章写完即开始分包核对，与第一章写作并行；第一章写完再核对，两批包的并发都是 32。joint 模式复用同一拆分函数（max_units=1）把单元并入撰稿人的核对项。
- 依据：runtime/chief_fact_packets.py:25-34 参数、:44 chief_units、:277 chief_fact_packets、:420 packet_material、:437 apply_fact_findings；workflows/ledger-chief.yaml、ledger-chief-fact-check.yaml；tasks/check-chief-facts.yaml
- 建议位置：第4章 4.6 多维核验

### 增量修订与单元级复用
- 问题：资料或要求小改时如果整份重跑，耗时长、成本高，未变部分的措辞也会漂移
- 机制：plan_revision 按事实编号与文本，把当前事实和基线版本比较，得到变化和删除集合。拥有变化事实、基线行引用了变化或删除事实、或被点名要求重判的模块重新打开；其中不引用变化事实、也不在被点名小节里的行原样保留。scope=text 的修改只影响写作。kept_units：小节简报与基线完全相同且未被点名时，沿用基线终稿；总编输入相同且章未被点名时，第一、三章沿用；专项输入相同时，第四章沿用。此外运行时有两层记忆：模型轮次按模型所见内容整体哈希回放；程序步骤按定义、代码和输入回放，从第一个必须重跑的步骤开始，其后全部重跑。
- 依据：runtime/report_revision.py:1-24 文档、:82 plan_revision、:278 splice_kept_rows、:435 kept_units；runtime/ledger_stage_tools.py:650 _carry_over；manyselves/runtime/agent_memo.py:1-12；manyselves/runtime/step_memo.py:1-24；runtime/ledger_report.py rerun_input
- 建议位置：第4章 4.8 修订与复用（也可与第3章状态演进衔接）

### 证据就绪性检查（输入完备性门禁）
- 问题：在资料不全的情况下贸然出报告，结论缺乏依据
- 机制：evaluate_coverage 按小节判定 READY/PENDING/BLOCKED：有可追溯证据且没有抽取缺口的为 READY，否则按 missing_evidence_policy 判。evaluate_evidence_readiness 把策略映射为路由：ask→暂停，请人在“补充/草稿/跳过/停止”中选；block→失败；draft 或 skip→继续。选择补充时回到准备子流程重新评估，max_iterations 为 20。默认策略为 draft，即不阻断。
- 依据：domain/coverage.py:24 evaluate_coverage；domain/evidence_readiness.py:95 evaluate_evidence_readiness、apply_evidence_decision；workflows/distribution-evidence-readiness.yaml；interactions/evidence-readiness-decision.yaml；runtime/models/reporting.py:414
- 建议位置：第4章 4.3 或第5章应用流程

### 照片抄读与程序比对
- 问题：照片里的读数可能看错，或与表格记录冲突
- 机制：每张照片单开新对话，只抄写可见内容，看不到记录里的数值。8 条固定通道并行。程序把照片读数与记录比对，结果分三种：一致、不符（以表格为准，照片读数不用）、无可比数值。判断时表格单元格是事实，照片只作佐证；读图有疑问（不符）的原图附进模块审查包。代码中有“两次读图不一致”的字段 reread_agrees，但当前没有任何代码给它赋值。
- 依据：workflows/distribution-photo-reading.yaml（8 lanes，max_concurrency 8）；runtime/photo_reading.py:30-37；runtime/ledger_tools.py:250 photos_to_check；runtime/models/photo_reading.py:115
- 建议位置：第4章 4.1 分工 / 第5章

## 可形式化
- 判断行可形式化为元组 r=(id, s, o, c, d, σ, E, K, P, U, b, f, ρ, h, a, g, R)。其中 d∈{concern, no_concern, undetermined, not_applicable}，σ∈{现场确认, 来源作者意见, 资料未提供, 照片待核, 推断}。约束：d=concern ⇒ ρ≠∅ ∧ h≠∅ ∧ a≠∅；d=undetermined ⇒ g≠∅（judgment_ledger.py:212-222）
- 资料缺口类别判定写成有序规则函数 κ(r)：E=∅→NONE；∃e∈E 收资表NG→LISTED；∃空栏∈g.missing→BLANK；∃读数→READING；∀e 汇总条目→OPINION；否则 STATE。再给出 σ(r)=STATUS_OF_KIND[κ(r)]（gap_entries.py:103-127，40-58）
- 证据覆盖约束：∀e∈E_module ∃r: e∈r.E；修订复查：Lost = {e | e∈∪E_before ∧ e∉∪E_after ∧ e∉E_other}（ledger_findings 末段，recheck_judgments/_lost_records）
- 关联有效性谓词 valid(r→q) = exists(q) ∧ mod(q)≠mod(r) ∧ ¬sameObs(r,q) ∧ (name∈KB ∨ (mech≠∅ ∧ cond≠∅)) ∧ (status=待核实 ⇒ missing≠∅)（cross_module.py:295）；分流函数 route(a,b)∈{GAP_BOTH, GAP_AFFECTS, SAME_ROOM, ⊥}（relation_routes.py:59）
- 提议成立规则：proposal(r,q) 成立 ⇔ r 的作者与 q 的作者都采纳（_adopted_by_both，ledger_tools.py:744）
- 跨模块主线：以成立的（非待核实）关联为边，在判断行图上求连通分量（并查集），只保留跨至少两个模块的分量（relation_lines，ledger_stage_tools.py:730）
- 审查意见合并：severity(merged)=max(severity_i)，按 blocking>minor 排序；依据降级：blocking ∧ grounds∩Material=∅ ⇒ minor（ledger_stage_tools.py:85；grounds.py:41）
- 返修状态机：merge →（revise?）→ revise₁ → recheck₁ →（blocking?）→ revise₂ → recheck₂ →（blocking?）→ revise₃ → close，最多 3 次修订（ledger-module-settle.yaml）；成稿修订：revise → 程序复查 + 新对话核对 →（blocking?）→ revise again → close，最多 2 次（ledger-section-revise.yaml、ledger-chief-finish.yaml）
- 核对包装箱：按（维度，最小行号）排序后贪心装包，约束为 |units|≤8、size≤15000 字符（chief_fact_packets.py:277-417）；联合核对项约束为 2·|sections|+|units|≤8、size≤300000（ledger_tools.py:2955-3076）
- 修订影响分析的集合运算：Changed={e | text_base(e)≠text_now(e)}，Removed=E_base∖E_now，T=Changed∪Removed；重开模块 M 当且仅当 ∃e∈Changed 属于 M，或 ∃r∈M_base 满足 r.E∩T≠∅，或 M 被点名；保留行 = {r∈M_base | r.E∩T=∅ ∧ r.s∉Reopened}；沿用小节 ⇔ brief_now=brief_base ∧ 未被点名（report_revision.py:82-176，435-481）
- 3.2 行动组：分组键为（priority, checkpoint_declared），排序依据为优先级序→最高风险等级→首次出现（judgment_ledger.py:1089）；问题表分组键为（检查点, 证据状态, finding, 风险等级, 措施）（judgment_ledger.py:743）
- 整条流程可画成带并行块与 map 的工作流有向图，每个节点标注“程序/模型”和最大并发数（report-ledger.yaml 及子流程）

## 建议图表
- 图：报告生成全流程图。按准备→就绪检查→照片抄读→台账判断→关联→双视角审查→定向返修→定稿/主线→并行写作（撰稿人‖总编）→联合核对→判断行修正与传播→总编修订‖撰稿人修订→组稿渲染排列，节点区分程序和模型，标出 map 最大并发（8/8/5/12/5/8/32/5/8）
- 图：判断行（JudgmentRow）结构图或类图，含 JudgmentAction、JudgmentGap、RowRelation 子结构，以及它与事实（E-）、计算（K-）、照片（P-）、知识单元（KU-）的引用关系
- 表：判断行字段一览（字段名、含义、是否印进报告、由谁填写或改写：模型/程序）
- 表：处置 4 值 × 必填字段约束；证据状态 5 值的定义
- 表：资料缺口 6 类（判定条件、对应证据状态、默认补救方式、报告措辞）
- 表：各角色输入包内容矩阵（判断作者/关联作者/模块审查/关联审查/撰稿人/总编/联合核对员/总编事实核对员 × 项目图谱、本模块记录、同对象他模块记录、同类情况记录、知识单元、专家版方法、关联、主线、第一三章条目），用以体现信息隔离
- 图：跨模块关联生命周期：作者提出→程序过滤（5 条删除规则）→结构分流（3 类）→关联审查核对与补漏提议→两端作者确认→镜像删除→主线连通分量
- 图：模块组定向返修状态机（最多 3 次修订、两次程序复查）
- 表：程序确定性检查清单（建台账时、关联后、返修后、总编表格、成稿正文、修订复查、组稿时各自检查什么、是否阻断）
- 图：判断行改动的传播路径（核对员 rows_also→作者改行→程序带到小节和第一、三章条目→撰稿人与总编各修订一次）
- 图：增量修订的影响分析与单元复用示意（事实差异→重开模块/保留行→小节/章节沿用）
- 表（实验用）：两种核对模式（joint/separate）与是否启用跨模块审查补漏等对照设置

## 指标与数据
- [需要用户 Mac 上的运行数据] 台账各阶段的行数与处置分布（初判、关联后、终版）：每次运行写出 Work/runs/<run_id>/ledger/judgments-r0.json、judgments-r1.json、judgments.json。从中可统计关注、正常、不能判定、不适用的行数，以及修订中被改、增、删的行。仓库里没有真实运行数据
- [需要用户 Mac 上的运行数据] 程序意见与审查意见的数量、阻断比例、视角来源：build_ledger 返回 program_findings；review-lens-findings.json（by_row 区分 module/relation 视角）；review-record.json（judgment_reviews、unanswered_findings、edit_reviews、declined）；delivery-hints.json
- [需要用户 Mac 上的运行数据] 跨模块关联统计（作者提出数、程序删除数及原因、分流数、审查提议保留/丢弃、补充成立数及类别、单端采纳数）：relations-r1.json（dropped_relations、routed_relations、considered_not_valid、unlisted_relations）；cross-proposals.json（kept/dropped 及 why）；cross-proposals-outcome.json（proposals_kept、relations_added、added_by_kind：同对象/同配电房/不同配电房/项目级，declined、one_side_only）；cross-module.json；story-lines.json
- [需要用户 Mac 上的运行数据] 资料缺口条目数及类别分布：finalize_ledger 中 _write_gaps 写出的缺口文件。也可以用当前代码的 gap_entries 对已保存的终版台账离线重算
- [当前代码可直接计算或离线复现] 新代码对旧运行的程序检查重放（意见数前后对比、交付文件内容）：scripts/maintenance/replay_ledger_checks.py 复制项目后，不调模型重跑照片比对、台账检查、总编表格检查、成稿检查、组稿与交付，并打印新旧意见数。需要一个已完成的运行目录作为输入（在用户 Mac 上）。有测试 tests/capabilities/distribution_reporting/test_replay_ledger_checks.py
- [需要用户 Mac 上的运行数据] 各阶段 token（输入/缓存/输出）、请求数、并行区间的有效时长和关键路径：scripts/benchmarks/run_metrics.py 读取 <workspace>/.manyselves/usage/<run_id>.jsonl。注意：其 DEFAULT_STAGES 正则是旧流水线的阶段名（cross/final/specialist），对当前台账流程要通过 --stage 自定义（例如按 :author、:review、:cross-review、:writer、:joint-review、:chief-fact-check 等对话键匹配）
- [需要新做实验或新开发] 消融：联合核对 vs 分离核对（编辑与事实核对分开、总编分包核对）：已有开关：请求中的 review_mode 或环境变量 MANYSELVES_REVIEW_MODE=joint|separate（ledger_tools.py:190-211）。无需改代码，但要在同一数据上重新运行两次
- [需要新做实验或新开发] 消融：去掉跨模块审查的补漏提议 / 去掉同类情况审查 / 三视角对两视角：当前代码没有这些开关，要开发配置项。三视角（含对象视角 review-objects 任务、ledger-object-review 流程）的实现可从提交 2bd32ab 的父版本取回（git show 2bd32ab^:...），属于 git 历史中可恢复的内容
- [git 历史中可恢复] 三视角审查的历史实现：2bd32ab（2026-10-24）之前，LENSES 为 {module, object, relation}，并有 tasks/review-objects.yaml 和 workflows/ledger-object-review.yaml。该提交把对象视角并入模块审查的“同类情况”
- [需要用户 Mac 上的运行数据] 修订复用率（沿用的小节/章节数、保留行数、回放的模型轮次与程序步骤数）：revision-keep.json（沿用的小节和章节）；plan_revision 产出 keep_rows；agent_memo 与 step_memo 的命中记录（在运行目录或 step-memo/ 下）。要在同一 run 上做一次 revise_report
- [当前代码可直接计算或离线复现] 单元测试覆盖（台账、关联分流、缺口、核对包、依据校验等）：tests/capabilities/distribution_reporting/ 下有 test_ledger_report.py、test_cross_module.py、test_relation_routes.py、test_gap_entries.py、test_chief_fact_packets.py、test_grounds.py、test_case_review.py、test_ledger_rerun.py、test_revision_and_text_checks.py 等，可用 uv run pytest 运行
- [不确定] 照片二次读图一致性：PhotoReadingRecord.reread_agrees 字段存在，读取端也在用，但当前代码里没有任何地方给它赋值，二次读图看来没有启用。是否需要写入论文请向作者确认

## 对 Gemini 说法的核对
- ①“五状态显式弃权：正常、异常关注、缺观测输入、缺计算参数、工况待核实”——当前代码中不成立（作为五状态表述）。实际处置是四值：concern/no_concern/undetermined/not_applicable（domain/judgment_ledger.py:40）。证据状态另有五值：现场确认/来源作者意见/资料未提供/照片待核/推断（:43）。“弃权”对应 undetermined，模型层校验强制它带 gap（:212-222）。缺口再由程序按所引记录分成六类：收资表记为不具备、原表未填写、有读数缺判定参数、只有原评估结论、只有状态记录、没有对应记录（runtime/gap_entries.py:40-46）。其中“有读数缺判定参数”与“缺计算参数”接近；“缺观测输入”“工况待核实”这两个状态在当前代码中找不到。历史上被删除的代码（git show 5c14152）里有一个实验性规则选择脚本，含 missing_observation、missing_condition、missing_measurement 等状态，但它不是当前流程的一部分。
- ②“双轨跨模块关联：全局关联器提议 + 模块作者确认”——部分成立。当前没有独立的“全局关联器”智能体或步骤。实际顺序是：(1) 各模块作者判断后立即在原对话中提出本组行的关联（relate-judgments，ledger-module-relate.yaml）；(2) 程序按 5 条规则删除无效关联（cross_module.checked_relations），并把 3 类结构上不是关联的行对分流到缺口条目和同室列表（relation_routes.route）；(3) 跨模块审查在核对已有关联的同时提议作者漏连的行对（review-cross-module.yaml）；(4) 程序过滤提议（_checked_proposals），送给两端作者在返修轮中逐条采纳或拒绝；(5) 只有两端都采纳才成立（ledger_tools._adopted_by_both）。所以“提议+作者确认”属实，但提议方是跨模块审查人，不是全局关联器，而且作者是先自己提出关联的。代码注释里仍残留 linker 字样（ledger_stage_tools.py 模块文档、ledger-module-relate.yaml 的 description、relations-r1.json 注释），这些描述已过时，不能作为现行机制的依据。
- ③“模块/对象/关系三视角正交核验”——当前不成立；git 历史中曾成立。现行 LENSES={module: 模块切面, relation: 关联切面}（ledger_stage_tools.py:58），report-ledger.yaml 的 review-lenses 只有 modules 和 cross 两个并行分支。提交 2bd32ab（2026-10-24）把对象审查并入模块审查，以“同类情况（同表同栏全部记录与行，跨房间跨模块）”的形式保留（case_review.py、review_packets.py）。ledger-module-settle.yaml 的 description 里“three lenses”是过时描述。另外，代码里没有“正交”这种提法；两视角在分工上互不重叠（模块审查明确“跨模块关联由关联审查负责，这里不看”），但不宜写成严格正交。
- ④“总编分包并列事实核对”——部分成立。chief_fact_packets.py 实现了把第一、三章拆成单元、每包不超过 8 个单元和约 15000 字符、附所引行/记录/数值/计数的分包，核对员在新对话中并行核对（ledger-chief-fact-check.yaml，并发 32）。但这条完整路径只在 review_mode=separate 时运行（ledger-chief.yaml：第三章核对与第一章写作并行）。默认的 joint 模式按撰稿人归并：落在某撰稿人判断行上的第一、三章条目，与该撰稿人的小节放进同一份联合核对项（plan_joint_review，复用 chief_fact_packets 并取 max_units=1）。因此默认情况是“联合核对中按单元分包”，不是“总编章节单独并列核对”。
- ⑤“确定性输入完备性门禁”——部分成立。确有程序化的证据覆盖矩阵：按小节判 READY/PENDING/BLOCKED，依据是有无可追溯证据以及有无抽取缺口（domain/coverage.py:24）。确有策略路由（domain/evidence_readiness.py:95）：ask 暂停等待人工补充/草稿/跳过/停止，block 失败，draft/skip 继续；选择补充会回到准备子流程重评（distribution-evidence-readiness.yaml，max_iterations=20）。但默认策略是 draft（runtime/models/reporting.py:414），即默认不阻断，只把缺口带入后续流程。台账内部还有另一层完备性检查：本模块每条事实必须进入某个判断行，修订中丢失的记录必须放回，两者都是阻断意见（ledger_findings、recheck_judgments）。计算层对前提缺失只记 CalculationGap，不硬算（calculations.compute）。建议论文写成“基于覆盖矩阵、策略可配置的证据就绪性检查”，不要写成强制门禁。

## 论文中应避免的词
- S04、Q07、F01、F03、20b、22c、23b、23g、PR6、plan 甲、方案甲（研发代号与运行编号）→ 删除
- commit 哈希（2bd32ab、83e24b9、5c14152 等）→ 不进正文，最多写“系统早期版本采用三视角，后合并为两视角”
- Cross / Cross 修复 / Cross owner（旧流水线代号）→“跨模块关联审查”
- linker / 关联器 → 现行实现里没有这一角色；写“跨模块审查人的补漏提议”
- lens / 切面 / 模块切面 / 关联切面 →“审查视角：模块视角、关联视角”
- joint review / 联合审查 →“成稿联合核对（编辑与事实核对合并）”
- joint dossiers / 联合卷宗 / 卷宗 →“对象级判断汇编”
- ledger / 台账 →“判断台账（结构化判断表）”可以保留，但正文写“判断记录表”或“结构化判断台账”时需先定义一次
- report-consultant、method-curator、photo-reader（智能体 id）→“报告顾问智能体（按任务承担作者、审查、撰稿、总编角色）”“照片抄读智能体”
- S2-1 / S4-4 / S4-6（输入表编码）→“收资清单表”“设备诊断记录表”“评估汇总表”（具体名称请与作者核对）
- J-、E-、K-、V-、S-、KU-、P- 编号前缀 → 正文可写“判断行编号、事实编号、计算编号、数值槽位、对象名单槽位、知识单元编号”
- program_findings / rows_also / grounds / patches →“程序意见”“判断行连带修正”“意见依据”“字段级补丁”
- static_first / shared_fields / lead_seconds（与前缀缓存相关）→ 第 3/4 章写“共享前缀先发、其余复用”的消息组织方式
- review_mode=joint/separate →“合并核对模式/分离核对模式”
- Main、full_report、revise_report、resume_run（操作名）→“新建报告”“修订报告”“断点续跑”
- 专家版方法 / Skill →“从专家范本报告提炼的判断与写作方法”
- story lines / 主线 →“跨模块证据链”

## 待问作者
- 论文实验用哪几次真实运行（项目、资料规模、记录条数、照片数）？对应的 Work/runs/<run_id> 目录和 .manyselves/usage/<run_id>.jsonl 是否保留在 Mac 上，可否导出？
- 实验采用的核对模式是默认的合并核对（joint），还是两种模式都跑过？是否愿意补做 joint/separate 对照，以及关闭跨模块补漏提议的消融（后者需要加开关）？
- 三视角改为两视角（对象视角并入同类情况审查）的动机，以及当时的对比数据（耗时、意见数、质量）是否还在？论文是否要把它写成一次设计取舍？
- 照片二次读图（reread_agrees）是否计划启用？当前代码没有给它赋值，论文是否不提？
- 跨模块关联方法（relation_method、relation_names）来自哪份知识库文件？知识库是作者自建，还是来自合作方/专家？论文怎样描述它的来源？
- 评估维度固定为 2.1–2.5 五个模块，这个划分是否来自委托方的报告模板？“专家版方法”的模板报告能否在论文中说明来源？
- “与通用智能体框架对比”和“专业人员视角分析”是否已有材料（例如专家评审意见、对比报告）？如果有，放在哪里？
- 是否有人工标注的事实错误或前后矛盾统计，可作为产出质量指标？还是只用程序意见数、未回应阻断数这类代理指标？
- 输入表 S2-1、S4-4、S4-6 等的正式中文名称是什么，论文中可以怎样称呼？

## 详细事实笔记
# 配电安全评估报告能力包：多智能体分工、结构化中间表示与多维核验（事实笔记）

本笔记依据 2026-10-29 main 分支代码整理。下文路径默认相对于 `manyselves/capabilities/distribution_reporting/`。所述均为**当前实现**；凡与早期版本或外部描述不同，都单独注明。

---

## 一、总体定位与角色设定

1. **角色由“同一智能体 + 不同任务 + 独立对话”构成。**
   - 能力包只定义 3 个智能体：`agents/report-consultant.md`（报告顾问）、`agents/photo-reader.md`（照片抄读）、`agents/method-curator.md`（方法整理，不参与出报告）。
   - 报告流程中的模块作者、关联作者、模块审查人、跨模块审查人、撰稿人、总编、核对员，全部由 report-consultant 担任。区分它们的是三样东西：
     - 任务定义 `tasks/*.yaml`：每个任务有自己的 objective 和 constraints；
     - 对话键 `conversation_key`：author / review / cross-review / writer / joint-review / chief-fact-check 等；
     - 输入契约 `contracts/ledger_*.yaml`。
   - 论文可称为“基于任务的角色实例化”：一个通用顾问智能体在不同任务、不同上下文中承担不同角色。
   - 模块作者的专业画像来自 `domain/module-roles.yaml`，共 5 个维度：
     - 2.1 配电系统架构与供电韧性；
     - 2.2 电能质量与环境工况；
     - 2.3 故障电流与保护配合；
     - 2.4 设备与元件风险；
     - 2.5 运维与安全管理。
     每个画像含视角、使命、默认姿态、负责的决定、完成标准。

2. **程序与模型的分工原则。**
   - `runtime/ledger_stage_tools.py` 模块文档原话：“The model decides what relates, what is wrong and what the story is; the program checks ids and structure.”
   - `domain/judgment_ledger.py` 文档：所有台账函数都是确定性的，“Nothing here tunes a threshold or a count to one run's data.”

## 二、整体流程、执行者与并行度

顶层工作流是 `workflows/full-report.yaml`。依次经过：初始化 → 资料准备子流程 → 证据就绪检查子流程 → 照片抄读子流程 → 构建报告状态 → 报告台账子流程 `report-ledger.yaml` → 发布结果。

README_zh.md“一次完整报告怎么走”列了 9 步，与代码一致。下面按代码细化，并注明谁执行、并发多少（并发数取自工作流里 map 的 `max_concurrency`）。

| 阶段 | 内容 | 执行者 | 并行方式 |
|---|---|---|---|
| 1 资料准备 | build-manifest → 报告结构 → parse-artifacts → normalize-evidence（各表格映射器 `runtime/mappers/*.py` 把单元格变成带编号的事实记录）→ evaluate-coverage → 专项计划 → 快照 | 程序 | 串行 |
| 2 证据就绪检查 | 覆盖矩阵 + 缺资料策略（见第七节） | 程序（可暂停等人） | — |
| 3 照片抄读 | 每张照片在新对话里只抄可见内容，程序与表格数值比对 | 模型 + 程序 | 8 条通道并行 |
| 4 台账准备 | `prepare-ledger-context`：分组、计算、统计、槽位、各组资料 | 程序 | — |
| 5 模块判断 | `ledger-module-judgment`：每组一个作者对话 | 模型 | map 并发 8 |
| 6 建台账 | `build-judgment-ledger`：校验、证据状态、缺口类别、程序意见、对象汇编 | 程序 | — |
| 7 关联 | `plan-judgment-relate` → `ledger-module-relate`（在原作者对话内）→ `apply-judgment-relations` | 程序→模型→程序 | 模型部分并发 8 |
| 8 双视角审查 | 模块审查 ‖ 跨模块关联审查 | 模型 | parallel 两分支；模块审查并发 5，关联审查并发 12 |
| 9 定向返修 | `gather-judgment-reviews` → `ledger-module-settle`（每组：并稿、必要时返修、程序复查，最多 3 次修订） | 程序 + 模型 | 并发 5 |
| 10 台账定稿 | `finalize-judgment-ledger` + `apply-story-lines`：采纳提议、镜像删除、复核关联、缺口条目、行动组、计数槽位、写作简报、跨模块证据链 | 程序 | — |
| 11 写作 | 撰稿人（每组一个对话，逐节写）‖ 总编（第三章→程序检查表格→必要时修订一次→第一章→程序检查） | 模型 + 程序 | parallel；撰稿并发 8 |
| 12 联合核对 | `plan-joint-review` → `ledger-joint-review` → `apply-joint-review` | 程序→模型→程序 | 并发 32 |
| 13 判断行修正 | `ledger-row-fix`（回原作者对话）→ `apply-row-fixes`（程序把改动带到各引用处） | 模型 + 程序 | 并发 5 |
| 14 收尾修订 | 总编修订第一、三章并写第四章 ‖ 各撰稿人修订一次（`ledger-section-revise`）；改动处新对话复核，再退回至多一次 | 模型 + 程序 | parallel；撰稿修订并发 8 |
| 15 组稿交付 | `compose-report`：填槽位、生成问题表/缺口表/行动表、结构校验、渲染 DOCX 和证据与来源索引 | 程序 | — |

**分组规则**（`runtime/context_packs.py:521-532`）：
- 判断按小节连续切组，每组约 60 条记录（`JUDGE_GROUP_RECORDS=60`），组间行号起点相隔 100（`GROUP_ROW_SPAN`）；
- 写作按约 60000 字符分组（`WRITING_GROUP_CHARS`，`ledger_stage_tools.py`）。

**两种核对模式**：`review_mode` 默认为 `joint`（合并核对），另有 `separate`（分离核对），见 `runtime/ledger_tools.py:190-211`；也可用环境变量 `MANYSELVES_REVIEW_MODE` 设置。

## 三、结构化中间表示：判断台账

### 3.1 判断行字段

`domain/judgment_ledger.py:151-222` 定义 `JudgmentRow`，每行对应“一个对象 × 一个检查点”。

- **定位字段**：`id`（形如 J-2.4-01）、`submodule_id`、`object`、`checkpoint`。
- **处置 `disposition`**：四值，见 3.2。
- **证据状态 `evidence_status`**：五值，见 3.2。
- **引用字段**（只存编号，不复制原文）：`evidence_ids`（事实 E-）、`calculation_ids`（计算 K-）、`photo_ids`（照片）、`rule_refs`（知识单元 KU-，一项一个）。
- **推理字段**：
  - `basis`：判断依据，只给审查看，不印进报告；
  - `finding`：问题表里给读者看的一句话，关注行必填，不超过 60 字（`FINDING_MAX=60`）；
  - `placement_reason`：把事实放在默认小节以外时写的理由。
- **风险字段**：`risk_level`（高/中/低）、`hazard`、`hazard_sources`（后果前提的出处，须在本行引用之内）、`hazard_mechanism`、`hazard_conditions`（后果成立的条件）、`hazard_checks`。
- **措施 `action`**：`measure`、`priority`（重要紧急/重要不紧急/一般）、`timeframe`、`deadline_reason`。
- **缺口 `gap`**：`missing`、`impact`、`requested_input`、`fill`（补资料/现场测量/问委托方）。
- **关联 `relations`**：`RowRelation` 列表，每条含 `row_id`（另一模块的行）、`relation`（关系名）、`reason`、`mechanism`、`condition`、`status`（成立/待核实）、`missing`。

**校验与容错**：
- `model_validator` 强制：关注行必须有 risk_level、hazard、action；不能判定行必须有 gap（:212-222）。
- 契约外字段被丢弃并记日志（`_RowPart`），不因为一个多余字段整份退回（:71-88）。

### 3.2 取值集合

- **处置（4 值）**：concern 关注 / no_concern 正常 / undetermined 不能判定 / not_applicable 不适用（:40，标签见 :55-60）。
- **证据状态（5 值）**：现场确认 / 来源作者意见 / 资料未提供 / 照片待核 / 推断（:43，定义见 :48-54）。
- **关联状态（2 值）**：成立 / 待核实（:45）。

### 3.3 程序对状态的规则化改写

1. `settle_evidence_status`（:572）：一行只引用汇总表条目（他人的既有结论）时，“现场确认”被降为“来源作者意见”。
2. `settle_gap_kinds`（`runtime/gap_entries.py:130`）：不能判定行的证据状态由缺口类别决定，作者自填的值不算数。

### 3.4 资料缺口的六类划分

`runtime/gap_entries.py:40-66` 和 `gap_kind`（:103）只依据所引记录判定，不看作者措辞。规则按顺序匹配，命中即止：

1. 无引用 → 没有对应记录；
2. 收资表“具备情况”为 NG → 收资表记为不具备；
3. 所引记录有空栏，且缺口描述点名了该栏 → 原表未填写；
4. 记录里有读数 → 有读数缺判定参数；
5. 所引记录全是汇总表条目 → 只有原评估结论；
6. 其余 → 只有状态记录。

**类别决定三件事**：
- 证据状态：前两类为“资料未提供”，原表未填写、有读数缺参数、只有状态为“现场确认”，只有原评估结论为“来源作者意见”；
- 默认补救方式（`DEFAULT_FILL`）；
- 报告措辞（`wording`）。只有“收资表记为不具备”这一类才写“未提供”，从而避免把“未填写”写成“未提供/缺失”。

**合并**：`gap_entries`（:232）把“类别 + 结构键”相同的行合并为一条缺口条目。条目落在多数行所在的小节，其他小节只写“详见”。条目文字只由程序从记录里读出的文档名、表名、栏名、量名拼成；作者写的缺口描述只作为缺口表的备注。

## 四、确定性计算与程序核对

### 4.1 工程计算（`domain/calculations.py`）

- **`compute`（:43）**：只有前提齐全才算。例如剩余容量 = 变压器容量 ×（1 − 负载率）；缺负载率或缺环境温度时记一条 `CalculationGap`。模块文档写明“No threshold or rating is applied here”。
- **`statistics`（:155）**：以“同一张表的同一列”为一个检查项，统计：
  - 状态列：OK/NG 计数，以及各状态的对象名单；
  - 文字列：各取值的计数；
  - 数值列：对象排序、中位数、最大/最小比、最大/次大比、各对象相对中位数的倍数；区间量（温度）改为与中位数的差值。
  同一源单元格被分到多个小节时只计一次。

### 4.2 数值槽位（`domain/value_slots.py`）

- 每个声明值（V-）、计算或计数（K-）、对象名单（S-）都有一个槽位编号。撰稿人和总编在文中写 `〔V-0012〕`、`〔V-0012:对象〕`、`〔S-0001:NG〕`、`〔#:V-…〕` 等占位符，组稿时由程序填值（`fill_slots`）。
- 槽位是推荐而非强制。只有结构上能确定的错误才阻断：槽位不存在，或某对象的值槽位紧挨着另一个对象写。疑似错值只作为提示，进交付报告（文档 :20-27）。

### 4.3 程序检查清单

| 时机 | 检查内容 | 位置 |
|---|---|---|
| 建台账 | 编号存在性；小节归属；本模块事实是否全部被覆盖；一行是否多对象；后果出处与成立条件；数值出处；内部流程用语（`PROCESS_TERMS` :1536）；与写作说明连续 12 字以上雷同（`copied_text.py:26`） | `ledger_findings` :444 |
| 建台账 | 事实放置是否合理；缺口说缺的栏是否其实在别的表有记录 | `placement_findings`、`recorded_field_findings` |
| 关联之后 | 同一观测在不同小节的定级须服从负责小节（负责关系见 `domain/observation-ownership.yaml`） | `same_observation_findings`（cross_module.py:242） |
| 返修之后 | 改动行重跑全部校验；修订中丢失的记录（修订前被引用、修订后无人引用） | `recheck_judgments` :1654 |
| 总编表格 | 每条措施行是否进入 3.2；引用行是否存在；时限是否取自组内判断行；实施阶段；跨对象结论至少引两个模块；槽位 | `check_chief` :2363，`chief_findings` :1435 等 |
| 成稿正文 | 槽位；「」引文须是源记录原话；说明文字雷同；流程用语；问题表位置等版式 | `report_check_findings` :1588，`layout_findings` |
| 组稿 | 仍不对的槽位按原值或“（数值待核）”填写并列入交付提示，不再阻断；终稿结构校验 | `compose_report` :3575，`report_validation.py` |

## 五、跨模块关联：提出、分流、核对、确认

1. **作者提出**（`tasks/relate-judgments.yaml`）。所有模块判断完后，每组作者在**原判断对话**里接着做关联（`resolve_conversation` + `needs_history: true`）。候选范围由 `plan_relate`（ledger_stage_tools.py:219）给出：
   - 别模块对同一对象的行；
   - 同一配电房内被标记的别模块行；
   - 全部被标记行的一行摘要；
   - 候选行所引记录：同对象的总是给，同室的按 90000 字符预算（`RELATE_FACT_CHARS`）尽量给。
   知识库关联方法里的候选关系名照抄；知识库没有的关联必须写机理和成立条件；只有在全部资料里都没有记录某项条件时，才可标“待核实”并写明缺什么。

2. **程序过滤**（`cross_module.checked_relations` :295）。以下关联被删除，并记录原因：
   - 所引行不存在；
   - 引到本模块的行；
   - 两行引用同一单元格（同一观测的两个视角）；
   - 知识库未收录且没写机理和条件；
   - 标“待核实”但没写缺什么。

3. **结构分流**（`runtime/relation_routes.py:59 route`）。只看两行的处置、场所和记录，三类行对不算关联：
   - 两端都不能判定 → 写进缺口条目；
   - 一端不能判定且两端属于项目级 → 写进缺口条目的“还影响哪些判断”；
   - 同一配电房两条关注、都没有读数 → 按配电房合列一次。

4. **跨模块审查**（`tasks/review-cross-module.yaml`）做两件事：
   - 核对已有关联：条件能否从两边事实看出、作用是否说过头；
   - 为焦点行提议作者漏连的关联。
   程序过滤提议（`_checked_proposals` :148）：两行存在、分属不同模块、不是同一观测、尚无关联、不重复、知识库收录或写明机理与条件。过滤后的提议附上另一端行的全文，送给**两端**的作者。

5. **双端确认**：作者在返修轮中逐条决定采纳（写入 relations）或拒绝（`declined_proposals`，附一句理由）。`_adopted_by_both`（ledger_tools.py:744）规定两端都采纳才成立，单端采纳记为 `one_side_only`。

6. **镜像删除**：审查判定两端的关联都不成立、且一端在修订中撤回时，另一端同步删除（`drop_mirrored_relations` :687）。

7. **定稿后再查一遍**：finalize_ledger 再执行一次过滤与分流。成立的关联（不含待核实）由 `relation_lines`（ledger_stage_tools.py:730）用并查集连成跨模块证据链，只保留跨至少两个模块的链，供写作和总编使用。

8. **统计留痕**：`cross-proposals-outcome.json` 按“同对象/同配电房/不同配电房/项目级”统计补漏提议新增了多少关联，代码注释说明这是为了判断补漏是否值得继续保留。

## 六、审查视角与信息隔离

当前只有**两个审查视角**（`LENSES` ledger_stage_tools.py:58），由 report-ledger.yaml 的 `review-lenses` 并行执行。

### 6.1 模块视角

每模块一份审查包，新开对话（`review_packets.ReviewPackets.packet` :111）。

**包含**：
- 本模块全部判断行；
- 所引事实，以及这些行所在“同类情况”的全部记录；
- 知识单元正文与判断条件；
- 专家版判断方法；
- 所引计算；
- 程序挑出的可疑行（`program_checks` :39）：与负责小节判法不同、原表 NG 却判正常、原表全 OK 却判关注、资料未提供却判正常；
- 读图有疑问的原图（作为图片附件）；
- 已有的程序意见（`program_findings`，要求不重复提）。

**同类情况**（`case_review.py`）指同一张表的同一栏，记录形状为（表名，检查栏，读数标签）。包里列出该栏所有行（跨房间、跨模块）和该栏全部记录，让审查人检查同类记录的判断边界是否一致。汇总表条目只与本模块的行比较。

**不包含**：跨模块关联（任务原文：“跨模块关联由关联审查负责，这里不看”）。

### 6.2 关联视角

所有切片共享同一前缀：项目图谱、关联方法、被标记行和关联两端行的全文、所引记录。切片之间只有末尾不同：要核对的关联（每片最多 8 条，`CROSS_SLICE_RELATIONS`）和找漏连的焦点行（每片最多 40 行）。前缀超过 440000 字符（`CROSS_PREFIX_CHARS`）时按站点切分（`cross_batches` context_packs.py:398）。

### 6.3 意见合并

`gather_reviews`（:347）按行合并两个视角的意见：严重度取较高者，每段注明“（模块切面）”“（关联切面）”。然后按判断组分发，与该组的程序意见、补漏提议一起进入返修。

### 6.4 成稿后的联合核对（默认 joint 模式，`plan_joint_review` :2955）

- **每份核对项包含**：一个撰稿人的小节、这些小节的判断行、关联到的别处行、撰稿人拿到的同一批原始记录、本节所在的证据链，以及落在这些行上的第一、三章条目（每条附所引行、记录、数值、计数）。
- **不包含**：撰稿人的写作资料包和项目图谱。提交 2bd32ab 的说明写明删去了这两项。
- **容量**：每项最多 8 个单元（一个小节按 2 个算），不超过 300000 字符，超出则续开一项；并发 32。
- **核对标准**：台账是标准，不重新判断行本身，只看正文和条目是否忠于台账（`tasks/review-joint.yaml`）。

### 6.5 分离模式下的总编事实核对（`chief_fact_packets.py`）

- 第一、三章被拆成单元：段落、表格行、风险、行动组等。每单元配上所引行（段落按点名对象取行）、源记录全文（不截断，以免核对员拿半条记录“纠正”数值）、槽位值和列计数。
- 每包最多 8 个单元、约 15000 字符；行的 basis 截到 300 字。
- 所有核对员共享“项目图谱 + 证据链”前缀。第三章的核对与第一章的写作并行。

### 6.6 意见依据校验（`grounds.py`）

每条意见须在 grounds 里写出所依据材料的编号。阻断意见引不出所给材料中的任何编号时，降为 minor，并标“无法核对”。成立的意见附上原文摘录，作者可以对照后拒绝。代码注释给出的动机：实际运行中编辑曾误判房间归属，作者照改后引入了错误。

## 七、证据就绪检查（输入完备性）

- **覆盖矩阵**：`domain/coverage.py:24` 对每个被请求的小节判状态：有可追溯证据且没有抽取缺口为 READY；否则按策略判为 PENDING 或 BLOCKED。
- **策略路由**：`domain/evidence_readiness.py:95` 依 `missing_evidence_policy`（ask/block/skip/draft）决定：
  - ask：发布当前就绪状态并请求人工决定（补充/草稿/跳过/停止），选择补充则回到准备子流程重评，最多 20 轮；
  - block：工作流失败；
  - draft / skip：继续。
- **默认值**为 draft（`runtime/models/reporting.py:414`），即默认不阻断。
- 台账层面另有完备性约束：每条事实都要被判断、修订不得丢记录（见 4.3）。

## 八、返修与轮间复查

**判断阶段**（`workflows/ledger-module-settle.yaml`）：
1. `merge-review-findings` 合并程序与审查意见，同一目标只要一方阻断即为阻断；别模块的行单独放在 foreign。
2. 只有存在阻断意见或补漏提议时才回到作者对话。
3. 作者只提交字段级补丁（`apply_row_patches` :391），也可新增行、删除行，或在 responses 中说明不改的理由。被点名行的同类行可一并修改。
4. `recheck_judgments` 复查；仍有阻断再修订，最多 3 次。
5. `close_review` 汇总；`finalize_ledger` 统计仍未回应的阻断意见，写入交付记录 `review-record.json`。

**成稿阶段**：
- 撰稿人与总编各修订一次；
- 程序复查（`recheck_edit`）加新对话核对改动部分（`review-joint`，review_id 以 -recheck 结尾）；
- 由 `settle_recheck` 合并结果，仍有阻断就再退回一次；minor 意见只进交付报告。

**判断行连带修正**：核对员在 `rows_also` 中点名“判断行自己也这样写错”的行。这些行交回原作者，在原判断对话里修正（`ledger-row-fix`）。`apply_row_fixes`（:2596）再把改后的行连同改前对照，送到所有引用它的小节撰稿人和第一、三章条目，所以第二章、问题表和摘要会一起改对。

## 九、按台账成文

- **撰稿人输入**（`tasks/write-section.yaml`）：本节判断行、关联行（for_rows / related_rows）、缺口条目、标准名（rule_standards）、槽位、section_state、证据链。
- **组织方式**：按“现状 → 风险 → 建议 → 依据”写。只写台账里已定的判断，措辞不得强于证据状态（例如“资料未提供”不能写成“缺失”）。
- **表格由程序生成**：
  - 问题表（`problem_table` :743）：检查点、证据状态、finding、风险等级、措施都相同的对象合为一行；不能判定的对象只进缺口表；
  - 3.2 行动表（`action_groups` :1089）：按（优先级，声明的检查列）分组，再按优先级、最高风险、首次出现排序；
  - 正文只在需要放表处写 `[[问题表]]`。
- **section_state 由程序数出**：全部正常、全部不能判定、无记录的小节只写一段。
- **总编**先写第三章（3.1 两层汇总、跨对象结论、3.2 每组文字），程序检查后再写第一章（背景、总体评估、健康度表、重点风险、实施阶段）。

## 十、增量修订与复用

- **修订对象**：`revise_report` 在同一运行编号下产生下一版本。
- **重判范围**（`plan_revision`，report_revision.py:82）：比较事实文本，得到“变化”和“删除”集合，据此决定重开哪些模块。重开模块中，不引用变化事实、也不在被点名小节里的行原样保留（`splice_kept_rows`）。文字类修改（scope=text）只影响写作。
- **章节沿用**（`kept_units` :435）：
  - 小节的写作简报与上一版完全相同且未被点名 → 沿用上一版终稿；
  - 第一、三章的总编输入相同且未被点名 → 沿用；
  - 第四章的专项输入相同 → 沿用。
  被沿用的单元只有在其所依据的行在本版被修正时，才回到撰稿人手里。
- **通用运行时的两层记忆**：
  - `runtime/agent_memo.py`：按模型所见的全部内容哈希，回放模型轮次；
  - `runtime/step_memo.py`：按工具定义、代码和输入回放程序步骤；从第一个必须重跑的步骤开始，其后的步骤全部重跑。

## 十一、组稿、对账与渲染

`compose_report`（:3575）依次完成以下工作：
- 写出第一、三章输出和小节终稿，供后续修订沿用；
- 填全部槽位，仍不对的记入交付提示；
- 拼回分组写作的模块；
- 按判断行为原本未归属的事实确定小节；
- 生成交付审查记录 `review-record.json`（判断审查、未回应阻断、编辑意见、被拒意见）；
- 经 `DeliveryTools` 完成终稿结构校验（`report_validation.py`）、渲染报告 DOCX 和证据与来源索引 DOCX（`source_index_sections.judgment_and_gap_index_markdown`），并发布。

## 十二、与外部说法不符或需注意之处

- 审查是**两视角**，不是三视角；对象视角已于 2026-10-24 并入模块审查的“同类情况”。
- 没有独立的“全局关联器”；补漏提议来自跨模块审查人。
- 处置是四值，加上五值证据状态和六类缺口；没有“工况待核实”这一状态。
- 证据就绪检查默认不阻断。
- 部分注释和工作流 description 中残留旧说法（linker、three lenses），不能作为现行机制的依据。
- `reread_agrees`（照片二次读图）字段当前未被赋值，二次读图未启用。
- `scripts/benchmarks/run_metrics.py` 的默认阶段正则对应旧流水线，用于当前流程需自定义 `--stage`。
- 真实运行数据（Work/runs/*、usage 日志）不在仓库中。
