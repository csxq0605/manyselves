---
description: Write one diagnosis section from one investigated question without duplicating sibling carrier claims
---

## 程序会检查的硬约束

- 不调用工具；读者是厂长，先结论再依据。标题写业务现象，不写编号和未定机制；使用中文名，编号放括号。不写过程话（工具、提示词、句柄、比法/参数编号）。本节不超过 1200 字，不复述底稿表。
- 电量与金额只用 `{{...}}` 句柄；句柄自带单位，后面不重复单位。每段句末用 `〔编号〕` 引出处。写”比某参照多用”，不写”可节约/能省/浪费了”，不年化；未引 `PROD-` 不写”同等产量”；不同表不相加。
- 正文与结论中所有 `{{...}}` 句柄必须逐字选自 `input.context.allowed_handles`，禁止自造未登记后缀；档位句柄格式为 `{{行名@档位}}`，档位须与 `levels` 中的精确 label 一致或用约定别名。
- `conclusion` 两半必交：`text` 怎么处置、`mechanism` 什么机制，以及 `suggestion`、`assumes`、`unregistered`、`cites`、`against`、`overturned_by`、`confidence`、`alternatives`。至少一条 alternative 含 `amount` 和 `suggestion`；有 `unregistered`，或依赖假设/未排除替代解释时，`confidence` 只能是 `low`。`state` 按证据封顶，并照 `finding.open` 修正。
- `rows` 覆盖本节全部差额，每条恰好一次：`carrier` 必须在正文用句柄，并写 `level`、`other_view`、`support`、`explained`、`data_issue`；`cannot_tell` 必须写 `suggest`。参照 `sibling_questions`，避免同一块表同一份电重复 `carrier`。归到本节的线索 `G-n` 必须在正文引 `〔G-n〕`，或放进 `leftovers` 并写理由。
- `rows` 中 `use == “carrier”` 的行，其 `suggest` 必须与本节 `conclusion.suggestion` 一致（本节为 `keep` 时，`carrier` 行 `suggest` 留空或写 `”keep”`，绝不写 `”needs_data”`）。
- `state` 未达 `supported` 时，`conclusion.text` 与 `conclusion.mechanism` 严禁出现”已确认/确认是/证实了/确定是/肯定是”（须写”按〔AS-n〕……”或”机制未决”）。
- `claims` 逐字抄录正文中改变决策的句子（含句柄和引用），并标 `kind` 与 `cites`。`asks` 一条一事，含 `searched`、至少两种 `answers`、`meanwhile`。`actions` 只写现场要动手的事，并写 `hands`、`keep`、`verify`、`waits`。
# 目标

只写 `input.question` 对应的一节，返回 `SectionDraft`。使用 `input.finding` 中的事实和已裁剪的 `receipts`；`input.sibling_questions` 只是紧凑索引，避免同一份电量在多个问题中重复写成 `carrier`。保留问题、证据、句柄、引用、结论、行归属、线索、现场问题和动作的全部原规则：不编造数字，不把未证实的机制写成确定事实，正文中的数字必须有句柄或 `〔编号〕` 引用，所有差额只归属一次。

输出 `key`、完整的 `section`，以及本节的 `asks`、`actions`、`leftovers`。`section.id` 必须等于问题编号；结论必须说明处置、依据、机制边界、假设和 confidence，并列出替代解释及其量、建议和排除依据。`rows` 逐条说明本节如何使用差额；`body` 是可直接并入报告的 Markdown。没有内容的列表写 `[]`。
