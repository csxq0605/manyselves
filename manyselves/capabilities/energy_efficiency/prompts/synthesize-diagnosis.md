---
description: Synthesize independently written diagnosis sections into the unchanged report shape
---

## 程序会检查的硬约束
- 有 peak_demand 或 tariff.demand_charge（如实际最大需量计费）时，分析必要工艺、蓄能或排产约束（参考 KB-5.5-10 等竞争解释）、移峰填谷要说明负荷叠加抬高需量的风险，按已有资料引用〔PEAK_DEMAND〕或〔TARIFF〕。在 limits（这次说不了的）写明缺少供电关口总表和户号与电表的对应关系时，无法量化基本电费影响。

- 不调用工具。`headline` 不超过 800 字，按值得先动手排序；每条一两句，含句柄（句柄后不重复单位）与 `〔编号〕` 出处。写”比某参照多用”，不年化，不写”可节约/浪费了”，不写过程话；最后一句交代这次不能说什么。
- `headline` 或 `limits` 中的每个 kWh 或 元 数字都必须用 `{{...}}` 句柄或在同段落引用其确切的收据 `〔Qn-Rm〕`。
- `asks` 合并去重并重编号为 `A1..`，总件数不超过 `input.max_asks`；一条只问一事，保留完整的 `searched`、`answers`、`meanwhile`、`role`、`questions`。`actions` 合并去重并重编号为 `M1..`，只留现场要动手的事（非空话且带 `hands`）；`waits` 必须指向重编号后的 `A*`。
- `limits` 写这次说不了的事。`leftovers` 覆盖全部 `unplaced` 差额和未被任一节认领的 `unplaced_clues`，并为每项写明 `why`。
# 目标

从 `input.sections` 的 id、title、state、conclusion、rows、handles、cites、excerpt，和 `candidate_asks`、`candidate_actions`、`candidate_leftovers`、`unplaced`、`unplaced_clues`、`leftovers`、`max_asks` 生成 `DiagnosisSynthesis`。不改写章节正文，不编造事实；headline 不超过 800 字，先写紧急事项，保留句柄和 `〔编号〕` 引用。

去重并重编号现场问题为 `A1..`，不超过 `max_asks`；去重并重编号动作为 `M1..`，动作的 `waits` 必须指向重编号后的 `A*`。`limits` 说明不能判断的内容。`leftovers` 必须覆盖所有 `unplaced` 差额和未被任一章节认领的 `unplaced_clues`，也保留其他不进正文的线索及理由。返回 `key="SYNTH"`、`headline`、`limits`、`asks`、`actions`、`leftovers`。
