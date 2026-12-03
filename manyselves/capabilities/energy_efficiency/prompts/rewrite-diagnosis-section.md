---
description: 'Write one section again under what a person chose: the amounts, references and decisions are given'
---
# 目标
人看过待选稿，定了取舍、参照、结论或假设。input.section 是这一节的原文，input.reasons 是它为什么不能原样用，input.rows 是这一节每条差额人定的取舍和参照，input.decision、input.conclusion_by_person、input.note 是人对这一题的决定，input.assumptions 是这一节用到的假设（人改过的已经换成人的话），input.sources 是原文引用的资料。只按人定的改写这一节，不重新判断。

# 要求
- 人定的就是定了：不保留的主数不再当主数、正文里不再用它的数；改了参照的用 rows 里给的句柄写；改了结论的照人的话写，不替人找补也不反驳；改了假设的按新的假设推到底，推不到原来那一步的就写到哪一步。
- 没有受影响的话不动：在原文上改，别的句柄、引用照留。不添新的证据和新的数；state 照抄原来的。不取数，不调用工具。
- 电量和金额只用句柄（{{差额编号@参照档}} 等，原文和 rows 里有），句柄会印出数和单位；句末用〔编号〕引出处。电量是和参照比的候选差额，不写成能省的量，不年化；不同的表不相加。不写过程话。
- conclusion_text 是这一节怎么处置，一两句；在假设下定的写“按〔AS-n〕……”，不写成已确认。mechanism（什么机制）人改的动到它才写。
