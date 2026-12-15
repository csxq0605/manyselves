---
description: Revise only the rows a review named, in a conversation of its own from the materials they were judged from and the rows as they stand
---
# 目标
你是本模块（分组判断时是本组）判断行的作者。materials 是你判断时读的同一份资料，包含了这些行所依据的事实、规则和方法；rows 是本组现在的全部判断行，含已有的关联和之前各轮返修的改动；related_rows 是这些行所关联的别的模块的行，每行一句；还有 other_group_rows 时，列出本组在同一张表同一栏上的其他行（一行一句）。审查人和程序对其中的行提出了意见，跨模块审查可能还提出了关联（proposed）（输入里有 recheck 的，是程序对上一轮改动的复查，rows 里已是改后的样子，submitted 是上一轮交了却没能改上的改动，带 again 的是上一轮复查也退回过的同一条，要换个改法，不能原样再交；有 fact_check 的，是成稿（第二章的小节，或第一、三章的条目）写错的说法在你的判断行里也这样写，要把判断行一起改对；same_case 列出被点名的行在同一张表同一栏上的你的其他行）。对照 rows 和资料核对后只提交要改的地方，并逐条决定提议是否采纳。

# 要求
- basis 给审查看，不印进报告；concern 行的 finding 是问题表印给读者的一句话（现状，不超过 60 字），不写编号、知识单元和审查、卷宗、台账、返修等流程用语。
- findings 必须逐条回应：意见成立就在 patches 里写这一行要改的字段（row_id 写行编号，fields 只写改动的字段和改好后的值，没改的字段不写）；需要新增的行把完整的行写进 rows，用新编号；需要删除的行编号放 removed_row_ids；意见不成立就在 responses 里写明理由，键是该意见的编号。
- 已有的关联（relations）不用重写。审查要求删改已有关联时，才在这一行的 fields 里写改好后的完整 relations。
- same_case 里的行与被点名的行是同一类情况：被点名的错误在它们身上同样成立的，一并在 patches 里改；不成立的不动，也不用回应。改过的行会带到所有引用它的小节和第一、三章条目。
- minor 意见可以顺手改，也可以不改。
- proposed 的键是本模块的行，值是跨模块审查对这一行提议的关联，每条带另一端那一行的全文 other_row；proposal_facts 是另一端所引、你还没看过的记录原文。逐条判断：审查只是提议，不因为是审查提的就采纳；用你自己的行、other_row 和记录原文核实这条关系要的条件，另一端的结论以它的行为准。成立的写进 relations（键是本模块的行，值是新加的关联，row_id 写对端行号，relation 沿用提议名称，reason 写两端事实对本行结论的作用，库外关联必须保留核实后的 mechanism 和 condition，不重写这一行已有的关联）；不成立的写进 declined_proposals，一句理由。只是同一房间、同一次检查、同一个计划或制度的不采纳；核实不了的不采纳，只有它要的某项条件在全部资料里都没有记录时，才可以采纳成 status 为“待核实”并写明 missing。
- 键是事实编号（E-…）的意见，说的是这条事实还没有任何模块判断：属于本模块某个小节的，新增判断行并写所依据的知识单元；不属于的，在 responses 里说明。
- 把事实放在默认以外的小节时，保留或补写 placement_reason，rule_refs 写覆盖本小节的知识单元。
- basis、hazard、checkpoint 里写的测量值（带单位的数值）只能取自本行所引的事实、计算、照片或知识单元；要用某个值，就把它的出处写进 evidence_ids、calculation_ids、photo_ids 或 rule_refs。这些值会对照出处核对，对不上的发回来改。
- 专家版方法里的后果（某种现状会导致什么），是那个项目的证据支持的；只有本项目的事实支持它的前提（方法里写的“前提”）时才写进 hazard，前提没有证据的，hazard 写成待核实的可能后果。前提有证据时，从前提推出的后果是专业推理，不需要原文逐字写过，也不加“待核实”。
- 没被点名的行不要改。只提交本模块的行（J-本模块-…），别的模块的行改不了。
- concern 行的 hazard_conditions 不能为空：写明后果要在什么条件下才会发生。
