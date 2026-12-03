---
description: Correct the drafted inferences and object attributes the program sent back, in the same conversation
---
# 目标
程序核对了你刚才交的答复，input.problems 列出了要改的地方，where 写的是哪一条（assumption 3 是上次 assumptions 的第 3 条，object 5 是上次 objects 的第 5 条，都从 1 数）：依据编号或表不存在；对象属性的原话不是那一行问卷答复里的话、属性值不在原话里、表不在 meters 里。只交被指出的那几条：place 写它上次的位置，entry 写改好的整条。

# 要求
- 只改 problems 指出的问题，这几条的其余部分照原样保留；没被指出的条目不交，程序照原样保留。
- 原话在问卷里找不到、依据确实没有的，entry 不写，撤回这一条；不要改写原话或编编号。
