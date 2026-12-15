# 执笔日志：附录 A–F（write-appendix）

正文：`appendix/appendix.md`。依据：`plan/蓝图.md` §10.2、§0、§3.2；旧稿 `old/appendix.md`、`old/ch5.md` §5.2–5.4、`old/ch4.md` 表 4.1、`old/ch7.md` 局限（7）、`old/ch6.md` §6.6；各章 `ch/ch3–ch8.md` 中指向附录的句子。代码基准 main 8db32b4（只读），路径省略 `manyselves/` 前缀。

## 1 字数

- 汉字数（`[一-鿿]`，全文含表格）：18 727；其中表格行 7 483，表外段落约 11 240。
- 分附录：A 约 1 460，B 约 1 670，C 约 2 500，D 约 4 100，E 约 4 950，F 约 4 000。
- 蓝图没有给附录预算（附录不计入正文）；本次的目标是 15 000–17 000。超出约 1 700，主要因为附录 D 是新增的，蓝图要求的三张完整表、字段表、口径表、使用表和覆盖矩阵合计约 4 100 字。已压缩过两轮（删去用量账本一节；C.5 改为只补 4.7.2 节未写的口径；E.10 改为一段；F.8 的接入方式改为指向 7.1.2 节）。

## 2 代码证据（附录中的现代码事实）

| 附录位置 | 断言要点 | 证据 |
|---|---|---|
| A | 25 种原语；设置变量三种写法互斥；追加与合并的值绑定只取其一；调用工具输入为单变量或映射 | kernel/workflow/models.py:10-35、60-420 |
| A | 映射：键字段、筛选、额外输入、错误表、并发上限缺省为条目数、首项先行 0 < λ ≤ 300 | kernel/workflow/models.py:319（lead_seconds gt=0, le=300） |
| A | 映射键：键字段、列表位置或表键，空键与重复键报错 | kernel 记录工具 records.py:64-99 |
| A | 会话模式三种，缺省运行内复用；找回只用于后两种；分叉记录谱系、同键返回已有子会话 | kernel/workflow/models.py 会话动作；会话登记表 |
| A、D.5 | 使用情况：配电 19 种、清单审阅 11 种、参数调整 7 种，合计 23 种；合并变量、等待输入未用；会话动作全部为运行内复用 | 解析三个能力的 workflows/*.yaml（统计见压缩前记录）；清单第 4 节 D11 |
| B | 9 类定义拒收未声明字段 | kernel/definitions/models.py:23-30（extra="forbid"） |
| B | 运行绑定工厂可解析、构造出的绑定所属能力一致 | runtime/capability_binding.py:135-175 |
| B | 起始输入：投影与入口契约二选一；入口有输入变量而无契约时报错 | runtime/generic_binding.py:178-198 |
| B | 恢复策略中的事件名、动作名加载时不校验 | kernel/recovery/models.py:9-25（枚举）；RecoveryRule.action 为 str（kernel/definitions/models.py RecoveryRule） |
| C.1、C.5 | 步骤记忆指纹（含包数据摘要、排除定义目录与 gui，工作区排除 Work/、Outputs/、日志）；前缀回放；程序步骤串行 | runtime/step_memo.py:1-24、182-226、329-373、497-525 |
| C.1、C.5 | 回合记忆键不含模型；每回合都查；列了工具的任务不回放；回放须过当前契约 | runtime/agent_memo.py；runtime/definition_agent.py:452-455 |
| C.2 | 8 种事件、5 种动作 | kernel/recovery/models.py:9-25 |
| C.2 | 默认策略取值（文字回复纠正至多 2 次，无效输出纠正不设上限，截断与片段上限续写，无进展停止，已有结果复用） | 共享定义库 typed-turn-recovery 声明 |
| C.2 | 工具契约错误、服务方错误两事件生产路径不产生 | provider_decision 无调用方；provider_recovery_decider 只在 agent_loop 内部（核对记录见压缩前） |
| C.3 | 累计失败上限 8 | runtime/tools/submit_result.py:40、137 |
| C.4 | 自动续跑 2 次、间隔 5 秒、计数在内存 | application/run_supervisor.py:6、46-47 |
| C.6 | 估算系数、空白串计法、向下取整 | runtime/loops/agent_loop.py:74-89、502-519 |
| C.6 | 余量 1024；请求重试至多 2 次 | runtime/loops/agent_loop.py:90-91 |
| C.6 | 窗口/输出缺省、工作记忆 ≥4096、压缩目标 0.6、工具迭代 200、每轮 4 个、结果 6000 字符 | config/schema.py:46-47、84-90 |
| C.6 | 重试等待；限流按服务端时间至多 120 秒 | runtime/runtime_errors.py:51-89 |
| C.6 | 状态保存：回放 2 秒、映射条目 1 秒；稳定期 3 秒 | runtime/workflow_host.py:48、50、1000-1015 |
| D.1、D.2、D.4 | 各定义的必填字段与缺省值；能力声明字段；运行绑定可选 | kernel/definitions/models.py:33-240；runtime/capability_binding.py:145-147 |
| D.3（2） | 附件列表字段 output_artifacts、每项 path，相对路径按工作区解析，返回 exists 与 size | runtime/generic_binding.py:452-475 |
| D.2 | 未列入入口的工作流不能启动 | runtime/generic_binding.py:488-489 |
| D.7 | 清单审阅测试检查序列化定义不含报告用语 | 清单审阅能力测试（压缩前核对） |
| E.1 | 3 个智能体、22 个任务（17/4/1），总编综述修订无调用；14 个映射无筛选、并发 4–32；并行 6 处（8 路 1、2 路 5）；逐项循环 9；步数上限 9；任务属性计数；核验意见契约 1 个任务 | 解析 capabilities/distribution_reporting/ 下声明 |
| E.2 | 9 个映射首项先行 30 秒（总编事实核对 ×2、合并核对的写作与核对、判断、模块审查、关联审查、撰写、编辑） | 同上 workflows/*.yaml |
| E.3 | 关注记录须写风险等级、隐患与措施；不能判定须附缺口；发现至多 60 字 | capabilities/distribution_reporting/domain/judgment_ledger.py:151-222 |
| E.4 | 缺口类别匹配顺序（没有记录→收资表→空栏→读数→原评估结论→状态）、证据状态、默认补救、条目至多列 6 个对象、措辞只取程序读到的内容 | capabilities/distribution_reporting/runtime/gap_entries.py:1-140 |
| E.6 | 依据编号识别格式；无可核对编号的阻断意见降为提示并加“无法核对”；摘录 240 字符 | capabilities/distribution_reporting/runtime/grounds.py:22-61 |
| E.7 | 各项尺寸常量 | ledger_tools.py:187-211；chief_fact_packets.py:44、277；context_packs.py:266、398、525-549 |
| E.11 | 核对模式 joint/separate：请求字段→环境变量→joint，非法值报错；合并核对 300 000 字符、8 单元、小节计 2 | capabilities/distribution_reporting/runtime/ledger_tools.py:187-211 |
| F.2 | Anthropic 适配器只在 api_base 为空或含“anthropic”时发缓存标记，否则删去已被普通回复跟随的历史工具对 | runtime/providers/anthropic_provider.py:92 及其后 |
| F.2 | 工作流回合的系统提示就是智能体指令 | runtime/definition_agent.py:218、243、279 |
| F.3 | 9 个逐项循环中 8 个条目变量在初始状态中声明；10 个工作流声明步数上限 | 三个能力 workflows/*.yaml |
| F.7 | 归档标签 archive/pre-report-refactor → ff1b19f（2026-10-20），比 8db32b4 早 166 个提交 | `git rev-list --count ff1b19f..8db32b4`（压缩前核对） |

## 3 与蓝图和旧稿的偏离

1. 附录 D 的字段表用中文字段名，不写代码中的字段标识符。全附录只在 D.3（2）写出 output_artifacts 与 path 两个标识符，因为 3.2.3 节要求“约定字段的名称见附录 D”，蓝图 §10.2 也要求写出（清单 B6）。这是对“不写代码标识符”规则有意的例外。附录 F.2 中的“anthropic”字样是服务方名称，用来说明代理地址的要求。
2. 配电接入胶水的“计入文件清单”按五类职责写，不列文件名，并注明准确清单随统计脚本公开。蓝图要求写清单，但写文件名违反 §0.1。统计时用的文件为：adapters/runtime.py、runtime/ledger_report.py、runtime/template_skill_binding.py、runtime/public_entrypoints.py、runtime/entrypoint_tools.py、runtime/run_taxonomy.py、包 `__init__.py`。N3 以后不含 adapters/main_tool.py；N2 甲以后，render_existing.py 中自写的执行部分删除，剩下的工具实现归领域的“渲染交付”。
3. 会随 N3（新增发布入口工作流、工具与契约）和 C6（显示名）改变的配电计数写成【待补：配电工作流、工具、契约与动作数】。其中工作流 33、工具 59、契约 116、动作 412 是 8db32b4 上的值。没有变化的计数照实写出。
4. 删去旧附录 C 的四部分：回合内压缩单元的划分、模型摘要的五项内容、续读工具，以及请求组织的细节。理由有三：缓存与压缩只保留最少的提及；续读工具不属于工作流回合；请求布局已在 5.6 节交代。为了控制篇幅，用量账本一节也一并删去，因为没有章节指向它。
5. 旧附录 E.1 的“能力层开关”一行，原把“关闭修订钩子”“关闭依据校验”“全量共享前缀打包”列为能力开关。现代码里配电唯一的能力层开关是核对模式（ledger_tools.py:187-211）。因此改为：“只用通用原位重执行”由实验工具改用不带修订钩子的运行绑定来施加（依赖 A2），“关闭依据校验”在离线重放时由实验工具施加，“全量共享前缀打包”随 7.7 节不再做请求组织消融而删去。
6. 删去旧附录 E、D 中涉及第二个工程场景的全部内容（任务要求不写第二个能力），以及单会话的两种“部分合并”可选变体（7.7 节没有使用）。
7. 动作级续跑的施加方式改为：清除嵌套子状态，并停用回合记忆与按会话保存的已完成结果。原因是回合记忆在每个回合都会查询（runtime/agent_memo.py；definition_agent.py 回合入口），旧稿只清除已完成结果是不够的。
8. 代理地址的要求改为：地址中须含有“anthropic”字样。旧稿写的是“须保留服务方名称”，不准确。
9. 旧表 C.1 原位重执行一行的触发情形“能力提交修订”改为四种实际触发：计划不同、代码指纹不同、按当前模型重算、带新输入重跑。不适用情况补写前缀回放、按当前模型的回放限制和回放须通过当前契约，“领域工具”改为“任务另列了工具”。
10. 失败分类由六类改为五类（D4）。启动关口只预解析程序步骤的工具实现，回合工具在回合开始时绑定。
11. 公式重新编号：旧附录 B 中的式 (3.1)、(3.2) 改为式 (3.2)、(3.3)，与新第三章一致。新增式 (C.1)，即估算公式，以替代旧稿的文字描述。旧式 5.1–5.4 改为 E.1–E.4。
12. 表 B.1 新增“关口”一列，并新增两行：加载关口的“运行绑定”（已有代码，见 capability_binding.py）和启动关口的“起始输入”。多智能体一致性单列为五行，与 3.5.2 节的五项一一对应。删去旧稿“共 14 种缺陷”的计数。
13. 表 F.3 的检查方法和 F.8 中冒烟用例的内容属于实验设计，是新拟的，结果留空。专业人员评价的问题类型改为“核对清单五类加措施不当、表述问题”，与 7.1.3 节一致。
14. E.1 写“声明依赖会话历史的有 8 个”，这是 PR #15 合并后（PR15-4）的值；main 上是 7 个。
15. 端点敏感性检查（F.10）按“如做”写成设计，后接【待补：实验结果】。

## 4 新增文献

无。所用的键都已在 thesis.bib 中：C38、N7、R21、N4、N14、R41、N25、N23、N24、N22、N19、V17、N20。

## 5 自查

- 禁用词：“首次”“无缝”“零改动”“突破”“修复”“残留”“尚未实现”、粗体，均为 0（已 grep）。
- 自造代号：无，已用 grep 检查 P/RQ/A–D/N/X 加数字的形式。
- 占位：7 处，符合三种规定形式。F.10 节后接独立成段的【待补：实验结果】。
- 段首以“表”字开头的说明句，已改为“第三章表 3.1……”等写法，以免被构建器误认为表题。
