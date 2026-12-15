# 第六章执笔日志

产出：`thesis3/ch/ch6.md`（第六章 多智能体协同与核验的通用机制）。依据：`plan/蓝图.md` 第 0、1、2（第六章各节）、5（第六章边界）、6（输出纠正、字段归位、协作关系三行）、7、8、11 节；复用 `old/ch5.md` §5.1 第 3 段文献对比句、§5.2.1 第 3 段（以单条为粒度的理由，改写为一般理由）、§5.2.3（键唯一、逐条契约校验）、§5.3 第 1 段（按需调用与前置计算）、§5.4 首段（MAST）、§5.4.2 第 1 段（隔离理由、CoVe、辩论质疑、评审偏差）、§5.5.1 第 2 段（轮数上限两种写法）；`old/ch3.md` §3.6.2 全部、§3.8.4。代码基准 main 8db32b4（只读），PR #15 行为取自 origin/claude/project-thread-55y3j8；路径省略 `manyselves/` 前缀。

## 1 篇幅

口径同 write-ch4：去掉引用键，计正文段落与表格汉字，不计标题。

| 项 | 汉字 |
|---|---|
| 正文段落 | 4 946 |
| 表格（表 6.1、表 6.2） | 86 |
| 合计（预算 4 600） | 5 032（+9.4%；正文段落单计 +7.5%） |

分节（含表）：导语 176（100）；6.1 约 590（600）；6.2 825（800）；6.3 约 725（700）；6.4 1 046（900）；6.5 842（800）；6.6 675（600＋表）；6.7 约 110（100）。6.4 超出主要因为按代码补写了合并规则中“完整重交不合并”“顶层非法字段丢弃”两条与字段归位的准确条件（见第 3 节）。

自查（style/diag 脚本改路径后跑 ch6）：粗体段首 0；分号 1（表注内）；>100 字句 0（已拆两句）；每段节号指向不超过一处；占位 4 处（3 个独立段【待补：实验结果】、小结 1 个【待补：实验结论】）；场景词：配电在导语、6.1、6.5、6.6、6.7 各 1 次，“报告”只作动词与小结中的场景名；无“判断记录、依据编号、槽位、缺口、两视角、成文、返修、审查、正文、资料、长文”；“缓存”0 次，“压缩”1 次（6.4 清理规则中“请求已被压缩进交接摘要”，约 30 字，计入全文缓存与压缩上限）；“这样做的不足是”全章 1 次（6.4）。

## 2 核对过的代码依据

| 正文位置 | 断言 | 依据（文件:行） |
|---|---|---|
| 6.2 第一段 | 契约为 JSON Schema 或类型化数据模型；JSON Schema 按声明方言校验；类型化数据模型经 TypeAdapter 校验，可带跨字段校验器 | kernel/contracts/adapters.py:39-74（Pydantic 适配器）、113-145（JSON Schema 适配器）；跨字段例：capabilities/distribution_reporting/domain/judgment_ledger.py:214-221（model_validator） |
| 6.2 第二段 | 映射按键字段识别列表条目，记录表沿用表键，键重复报错，结果按键汇总 | kernel/workflow/records.py:64-99（keyed_items：Mapping 用表键，列表用 key_field，重复键 RecordError）、102-115（map_items 带 where）；kernel/workflow/models.py:294-319（MapAction key_field、where、output_variable） |
| 6.2 第三段 | 写入：按键并入、同批键重复失败、可选记录契约逐条校验、replace/update 两种合并（update 浅合并字段） | records.py:118-138（upsert_records）；kernel/executors/base.py:451-481（UpsertRecordsExecutor，462-469 record_contract）、782-790（_validate_each 逐条）；models.py:322-331 |
| 6.2 第三段 | 筛选：字段条件（eq/ne/lt/lte/gt/gte/truthy/falsy/in/not_in，点路径字段），输出 table/list/keys | records.py:20-61、141-161；models.py:273-291（ItemCondition）、334-341（SelectRecordsAction）；executors/base.py:484-507 |
| 6.2 第三段 | 记录契约校验不通过时动作失败（不进入纠正） | executors/base.py:788-789（ContractValidationError→RuntimeExecutionError）；runtime/workflow_host.py:212（执行器异常→动作失败事件） |
| 6.2 第三段 | 记录表原语只有一个能力使用 | capabilities/checklist_review/workflows/checklist-review.yaml:53、76、93（upsert_records）、98（select_records）；另两个能力 workflows 中无 upsert_records/select_records（grep） |
| 6.2 第四段 | 弃权可作为枚举值；条件必填以类型化数据模型的跨字段校验表达，目前只有一个能力使用 | 枚举例：checklist_review/contracts/finding.yaml（verdict 含 insufficient，无条件必填）；条件必填：judgment_ledger.py:214-221（undetermined 须有 gap）；三个能力的 YAML 契约中无 if/then、dependentRequired（grep） |
| 6.2 第四段 | 能力可用程序步骤从记录派生产出 | checklist-review.yaml:106-121（summarize-findings 程序步骤从 findings 表汇总为 report，再 publish_result） |
| 6.3 第一段 | 程序步骤由执行宿主执行；向模型暴露的工具须对模型可见（编译检查只针对 task.tools、agent.tools） | kernel/workflow/compiler.py:676-705；496-547（InvokeTool 分支不读 model_visible） |
| 6.3 第三段 | 工具每次调用三契约校验 | runtime/tool_adapter.py:59-100（66 输入、80-83 输出／错误契约） |
| 6.3 第三段 | 单变量输入且契约已知时编译期比对；输出变量带工具输出契约 | compiler.py:512-519（input_variable 非空时 _require_assignable，variable_contracts.get 可能为 None）、537（variable_contracts[output]=tool.output_contract） |
| 6.3 第四段 | 回合内对模型可见的只读工具目前只有一个能力使用 | checklist_review/tools/search-document.yaml:9-11（pure_read、parallel_safe、model_visible: true）；全仓库能力工具中 model_visible: true 只此一处（grep） |
| 6.4 第二段 | 原会话以工具结果返回错误、契约编号、剩余次数，要求只交出错部分（列表条目带原 id 整条重写，或对象出错的键） | runtime/tools/submit_result.py:124-157 |
| 6.4 第二段 | 下一次提交先与被拒版本合并再校验；完整重交（全部必填且带 id 列表不变短）不合并；带 id 列表按 id 替换并追加；对象字段按键合并（一层）；其余替换；未涉及字段保留；additionalProperties:false 时被拒版本中的非法顶层字段丢弃 | submit_result.py:100-110、203-252（merge_correction）；tests/runtime/test_submit_result_merge.py:18、31 |
| 6.4 第三段 | 判停：同一错误第二次、累计失败达上限（8，附录 C）、恢复策略给出 stop/fail；失败时保存失败记录 | submit_result.py:40（max_validation_failures=8）、125-180 |
| 6.4 第三段 | 纠正提示可由恢复策略替换 | submit_result.py:154-156（decision.prompt 覆盖 instruction）；kernel/recovery/models.py:48-55（RecoveryDecision.prompt） |
| 6.4 第四段 | 回合被接受后按请求消息定位本回合起点，删去被接受提交之前只调提交工具或只回复文字的模型消息、其工具结果与其间纠正提示，其他工具调用保留；请求被压缩逐出时不清理 | 〔PR15-2〕PR 分支 runtime/conversation_history.py:51-70（turn_start）、73-110（drop_rejected_attempts；102 处 all() 对无调用的文字消息也为真）；PR 分支 runtime/definition_agent.py:626-641（_settle，634-638 start 为 None 不清理）；提交 015de8a |
| 6.4 第五段 | 字段归位：位置不合契约（未声明或作为映射项而值不合）；固定结构内唯一同名声明、该处未填、取值合法才移动；唯一但取值不合法只写提示并略去连带错误；不唯一不处理；对全部契约适用 | kernel/contracts/relocation.py:1-17、100-156；adapters.py:46-59、92-110（_compact_errors 略去错位字段下的错误）、125-139；tests/kernel/contracts/test_relocation.py |
| 6.5（1） | 契约校验原语：任意位置按契约校验一个变量，不通过动作失败 | models.py:344-348；executors/base.py:276-300；workflow_host.py:212；使用例 capabilities/parameter_adjustment/workflows/parameter-adjustment.yaml:19-23 |
| 6.5（3） | 共享定义库的分级意见契约（按记录键，blocking/minor） | definitions/standard/contracts/review-findings.yaml、review-finding.yaml；清单审阅 tasks/review-findings.yaml:7 与 checklist-review.yaml:79 使用，配电 tasks/review-judgments.yaml:8 使用 |
| 6.5（3） | 隔离核验在新会话或分叉会话；通用层无辩论或投票原语 | 清单审阅 checklist-review.yaml:57-62（fork 出核验会话）；配电 workflows/ledger-module-review.yaml:13、ledger-cross-review.yaml:14（create_conversation）；models.py 原语表（无投票类原语） |
| 6.5（4） | 带筛选映射只取不合格条目并找回原会话；只有一个能力使用 | checklist-review.yaml:80-92（where severity eq blocking）；workflows/rework-item.yaml（resolve_conversation key=item_key）；三个能力中 where 只出现在 checklist-review.yaml:83、100（grep） |
| 6.5（4）、末段 | 回边出口检查、步数上限；有界迭代整份重交、只靠步数上限 | compiler.py:945-980；kernel/workflow/transitions.py:192-207；parameter-adjustment.yaml:11（max_iterations: 20）、38-47（调整回合输出整份 parameters，goto normalize） |
| 6.6 | 协作关系断言的现有测试 | tests/capabilities/checklist_review/test_checklist_review.py:124（读入一次、逐项分叉、核验与原位重做）；tests/capabilities/parameter_adjustment/test_capability.py:110；tests/runtime/test_definition_agent.py:256（只回复文字得到一次纠正）；definitions/standard/recovery/typed-turn-recovery.yaml（natural_language_without_submission max_attempts 2） |

## 3 偏离蓝图之处与理由

1. 6.4 字段归位：蓝图写“不确定的写进纠正提示”。代码是三种情形：位置唯一、该处未填且取值合法时移动；位置唯一但取值在该处不合法时不移动、只写提示并略去错位处的连带错误；位置不唯一时不处理、按普通校验错误反馈（relocation.py:135-155）。正文按代码写。
2. 6.4 合并规则：蓝图只写“按键与被拒版本合并”。按代码补写“完整重交不合并”与“被拒版本中契约不允许的顶层字段丢弃”，否则“整份重交”实验条件的语义不清（完整重交在默认实现下本来就不合并）。次数上限 8 不进正文，指向附录 C。
3. 6.4 首句：蓝图要求“回指 4.1 节与贡献（2）”。为避免“贡献（2）”式代号，写成“是可恢复执行的组成部分”。
4. 6.5（3）使用面：蓝图第 5 节写“新会话核验两个能力使用”，与代码不符（清单审阅用分叉会话核验，配电用新会话）。正文第六章未重复使用面统计，只在 6.5（4）写“带筛选的映射目前只有一个已接入能力使用”；口径与 3.4.2 节已写的“分叉核验一个能力、新会话核验另一个能力”一致。
5. 6.5（1）补写契约校验原语（蓝图未列，但它是通用层在工作流中做契约层核验的唯一手段，参数调整能力使用）；6.5（3）补一句“通用层不内置多轮辩论或投票”，用以落 V12、V17 两条文献（蓝图文献栏列出、要点中未说用法）。
6. 文献分布：蓝图 6.2 文献栏列 R7、O19、R39，6.1 的已有做法段也列 R7、O19。为不重复，R7、O19 只放 6.1，6.2 只用 R39；R42 只在 6.3 出现。全章引用键：R11（6.1、6.5）、D24（6.1、6.4）、D22（6.1、6.4）、D25（6.1、6.3）、R7、O19、R39、R42、R47、V4、R36、V12、V17，均为 thesis.bib 现有键，未新增文献。PAL 在本章首次给出全称；CoVe 不用缩写（写“链式核查方法”）。
7. 6.3：蓝图写“程序步骤与模型回合一样有类型边界（输入、输出、错误三契约）”；按代码补限定：编译期输入契约比对只在单变量输入且契约已知时进行（compiler.py:512-519），运行期每次调用都校验三契约。删去“回合内只读且并行安全的工具并发执行”一句以控篇幅（4.3 节已写）。
8. 6.6：不写“对照条件以外部配置施加、不修改运行时”。理由：整份重交可经恢复策略的纠正提示声明施加（submit_result.py:154-156），但“新会话重做”与“原生结构化输出”在现系统中没有现成施加方式，须另建实验工具；正文只写“施加方式见附录 F”。这两项与字段归位的变体生成器都不在清单第 10 节，已在清单第六章登记末尾注明，建议汇总人补入第 10 节。表 6.1 增“纠正用尽失败比例”列，表 6.2 增“变体数”列（old/ch3.md §3.8.4 与蓝图第 6 节指标栏都有）；不写自助法置信区间（蓝图不做显著性检验）。
9. 6.6 字段归位离线检验、协作关系功能验证在蓝图第 6 节为“可选”。本稿保留表与段落；若不做，按蓝图删去表 6.2 与协作关系段，只留实验设计一句，并在 8.2（7）写明。
10. 6.5 末段引开题原文时去掉“长文本生成中的”几字（“长文”属通用章节禁用词），改述为“减少事实偏差与前后矛盾这一目标”。

## 4 依赖“改完后”或 PR #15 行为的句子（已登记到清单）

| 正文位置 | 句子开头 | 编号 |
|---|---|---|
| 6.4 第四段 | “回合被接受后，为免后续回合读到同一结论的新旧两个版本，运行时按本回合请求消息的位置找到本回合的起点……此时不做清理。” | PR15-2 |

本章其余代码断言均按 main 8db32b4 现代码事实写。
