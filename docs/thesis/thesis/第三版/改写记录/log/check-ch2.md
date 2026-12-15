# 第二章核对日志（check-ch2）

对象：`thesis3/ch/ch2.md`。依据：`plan/蓝图.md` 第 0、1、2（第二章）、7、8 节；`plan/按改完后写的清单.md`；代码 main 8db32b4（只读，路径省略 `manyselves/` 前缀）。改前原稿存 `log/ch2.before-check.md`。诊断脚本复制到 `scratchpad/diag-ch2/`（把路径改为 thesis3、文件表只留 ch2）后运行。

## 1 发现与处理

| # | 类别 | 位置 | 发现 | 证据 | 处理 |
|---|---|---|---|---|---|
| 1 | 代码事实 | 2.1 事件（2） | “未受影响的部分直接复用”说过了：程序步骤的复用只到第一个须重新执行的步骤为止，此后的步骤全部重跑；模型回合按其所见内容的指纹复用，不受这一限制 | runtime/step_memo.py:1-24（“from the first step that has to run, every later step runs too”）；runtime/agent_memo.py:1-12 | 改为“所见内容未变的模型回合与未受影响的程序步骤按指纹复用” |
| 2 | 代码事实 | 表 2.2“续跑与重跑时”行 | 同上，“未变的程序步骤与模型回合按指纹复用”不准确 | 同上 | 改为“模型回合按其所见内容的指纹复用，程序步骤按指纹复用到第一个须重新执行的步骤为止” |
| 3 | 代码事实 | 2.1“第四类……两种方式都复用前三类的机制” | 以新输入发起新运行时有新的运行编号，步骤记忆与回合记忆都只在同一运行内，新运行从头执行，不复用 | agent_memo.py:1（“for one Run”）；generic_binding.py:160-161、163-201 | 改为：带新输入重跑沿用原位重执行的归档与复用机制，结果归入新版本；新运行与普通启动相同、从头执行 |
| 4 | 代码事实 | 图 2.1 绘图说明 | 只画配电、清单审阅两条虚线到共享定义库，但参数调整同样引用共享定义库（默认回合恢复策略） | capabilities/parameter_adjustment/capability.yaml:9-10；tasks/adjust-parameter.yaml:11；workflows/parameter-adjustment.yaml:7 | 改为“从三个能力框各画一条虚线” |
| 5 | 代码事实 | 2.2.1“结果不合格或没有提交时……纠正、续写或停止” | “续写”对应的是输出被截断（max_tokens、工具切片边界），不是“没有提交” | definitions/standard/recovery/typed-turn-recovery.yaml（natural_language_without_submission: correct；max_tokens: continue；no_progress: stop） | 改为“结果不合格、没有提交或输出被截断时” |
| 6 | 代码事实 | 2.4“并行度由工具的副作用声明推导” | 推导同时看副作用类别（只读）与并行安全标记 | kernel/workflow/compiler.py:322-364 | 改为“由工具声明中的副作用类别与并行安全标记推导” |
| 7 | 论证 | 2.4 判据第一条“无须逐节点配置”与“并行度、会话共享在能力写出声明后生效” | 读者会问工具的副作用声明是不是逐节点配置 | — | 补一句：这些声明是能力描述流程与工具时本就要写的内容，不是实现代码，也不是另加的逐节点配置 |
| 8 | 术语 | 2.4 末段与图 2.1 依赖方向 | “统一运行时（下称运行时）”包含内核，同段又用“运行时”指其中一层，含义冲突 | 蓝图 7.1“统一运行时”行 | 子层改称“执行层”：“运行时的代码自下而上分为内核、执行层、应用层与接口层”；图注同步。全文其他章没有用到这一子层名（已 grep），清单第 160 行同步注明 |
| 9 | 术语 | 2.2.1 九类定义 | 列作“能力入口”，与“入口工作流（简称入口）”混淆；表 2.1 与第三章都称“能力声明” | kernel/definitions/models.py:9-20（CAPABILITY）；ch3.md 第 21 行 | 改为“能力声明”；表 2.2“系统启动时”行相应改为“九类声明式定义（含能力声明）”，去掉重复 |
| 10 | 实验口径 | 2.5 评价分工 | “前两类（含接入）在第三、四章末尾报告”不对：接入代价（职责覆盖矩阵、同流程移植）在 7.4 节；第六章实验是输出纠正方式对比，不是“协同核验”全体 | 蓝图 1.4 表、第 2 节 3.6/4.9/6.6/7.4 | 改为：执行前检查与恢复、重执行的正确性在第三、四章末尾；执行开销与输出纠正方式在第五、六章末尾；接入代价、产出正确性与外部对比在第七章 |
| 11 | 写法 | 2.3 原则（2） | “运行时才暴露”与“统一运行时”撞词；“白白耗费”口语 | — | 改为“到执行时才暴露，此前的模型调用便没有产出可用的结果” |
| 12 | 写法 | 2.3 原则（3） | “结果还可按指纹复用”未交代时机，易被读成跨运行缓存 | step_memo.py 只在原位重执行时跳过 | 改为“原位重执行时结果还可按指纹复用” |
| 13 | 按改完后写 | 2.4 第二段“执行前检查、检查点、用量记账和对外入口无须任何声明即对所有能力生效” | 清单只登记了 A1、X1；配电渲染入口由配电自写的渲染运行时执行，不经通用绑定，与本句相关 | capabilities/distribution_reporting/adapters/runtime.py:62-70；runtime/render_existing.py:270-507 | 清单该行补登 N2（作者选 N2 乙时本句加“除一个一次性渲染入口外”） |
| 14 | 文献 | 2.4 “LangGraph 只需在编译图时传入一次检查点存储，此后在每个超步边界自动保存检查点 [@D8]” | 执笔日志称“编译时传入”在 T2 笔记中核不到 | 2026-10-31 取 D8 页面（docs.langchain.com/oss/python/langgraph/checkpointers，与 thesis.bib 中 D8 网址一致）原文：“A checkpointer saves a snapshot of graph state at each super-step … Compile a graph with a checkpointer to enable … fault-tolerant execution” | 核到，保留原句 |
| 15 | 篇幅 | 全章 | 改前 5 377 字（+12%），本次补充后 5 507 字（正文 4 600＋表 907，+15%），在 ±15% 之内，超过 ±8% | diag-ch2/style.py | 压缩两句（2.1 末段“可见……”、第 7 条新增句）；未删表 2.1 行。如需回到 ±8%，按执笔日志第 5 节第 1 条删表 2.1“能力”“带新输入重跑”两行 |

## 2 核对后未改的断言（逐条有依据）

- 九类定义、拒收未声明字段：kernel/definitions/models.py:9-20、26；动作模型也都 extra=forbid（kernel/workflow/models.py:55 等）。
- 25 种动作原语：kernel/workflow/models.py:10-35。
- 运行状态含变量、会话表、动作状态、产出，并行分支、映射条目、子流程各有嵌套子状态：kernel/workflow/models.py:455-473。
- 冻结计划含定义快照：kernel/workflow/models.py:444；首次执行保存：generic_binding.py:198。
- 提交时校验、只纠正出错部分并按 id 合并、同一错误两次/8 次上限/策略 stop 或 fail 即失败：runtime/tools/submit_result.py:37-38、96-184、209-240。
- 会话身份为智能体、键值、模式：kernel/conversations/models.py:14-19。
- 同一智能体定义先读入、再在分叉会话中逐项处理：capabilities/checklist_review/workflows/checklist-review.yaml（create_conversation→read-document→map）与 check-item.yaml（fork_conversation→check-item）；四个任务都用 document-reviewer。
- 所有实例共用全局模型：runtime/definition_agent.py:216；智能体定义不含模型选择按 D1 登记。
- 运行编号由入口与命令标识生成、重复启动幂等：generic_binding.py:160-161、178-180。
- 启动时预解析程序步骤所用工具：generic_binding.py:176-177、585-600、677-683；kernel/workflow/compiler.py:157-158（tool_ids 与 agent_tool_ids 分开）。
- 续跑重新编译并比对计划与代码指纹、有变化自动转重执行：generic_binding.py:244-276、608-632。
- 标识唯一、引用闭包：kernel/definitions/catalog.py:30-81；registry.py:34-72。
- 共享定义库只收两个以上能力共用、无领域字段的定义（默认回合恢复策略、按记录键组织的核验意见契约）：definitions/README.md；三个能力的 capability.yaml 都列出 standard 库；review-finding(s) 被清单审阅与配电引用。
- 工具按能力命名空间绑定：tool 定义 implementation 写作 capability:<id>:<名>（runtime/tool_adapter.py:127-146）。
- 能力包不导入应用层与接口层：capabilities 下无 application、webapi 导入（grep 无结果）；内核只导入自身（grep）。
- 已登记、不重复登记：A1、A2、B1、B6、C6、C9、D1、N1、N3、X1 等行（清单“执笔登记：第二章”）。

## 3 主线与作者意见检查

- 本章服务“统一运行时集中承担”主线：2.1 论证执行职责与业务无关，2.3 原则（1）为主线，2.4 给判据、分工表与架构。无问题。
- 通用部分未预设报告、资料、审查—成文：场景词只有 2.4 末句与 2.5 的“配电”（各一次）和能力名中的“报告”；“报告”另三处为动词（只报告、实验报告）。
- 无第二个能力、计算型例子；上下文与缓存未写成创新（只在职责（6）“上下文控制与用量记账”与图注“子框内不写缓存细节”出现）。
- 无配电自写做法冒充通用机制；无“无缝”“零改动”“残留”“修复”“尚未实现”“突破”“首个”。
- “中心化”只在 2.2.2 作文献概念出现一次并随即区分。

## 4 写法检查（diag-ch2 结果）

- 粗体段首 0、行内粗体 0；超过 100 字的句子 1 句（导语，102 字，含四个节号括号，可接受）；分号 3 处，无一句 ≥2 个。
- 拉丁字符只有 JSON、JSON Schema、JavaScript Object Notation、LangGraph；无代码标识符、文件名、自造代号。
- 引用键 21 个全部在 thesis.bib；无别名键。
- 本章无实验、无占位。

## 5 遗留问题

1. JSON 在第一章第 31 行已首次出现但未给全称；缩写全称应放在第一章首次出现处，届时删去本章括号（跨章，未改第一章）。
2. 2.2.2 末段“由第七章以单会话执行同一任务序列的消融实验检验”：蓝图 1.4 表把 7.7 节消融列为可选；若不做，本句须改为“该实验在本文中未做，见 8.2 节”。
3. 子层改称“执行层”是本次术语决定，第三、四、八章与附录如写到分层，须用同一说法。
4. 篇幅 +15%，处在上限。
