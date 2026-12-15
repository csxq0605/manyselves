# thesis.bib 核对报告（2026-10-30）

## 一、范围与产出

- 引用来源：`thesis2/ch/ch1.md`、`thesis2/ch/ch2.md`、`thesis2/mid/midterm.md` 中全部 `[@KEY]`（含分号分隔的多键），共 262 处引用、73 个不同的键。
- 别名：按 proposal-final.md 第五节“文献整理”的合并表，等号左侧第一项作规范键，共 20 个别名，写入 `bib/aliases.json`（含本次未引用的组，供后续章节使用）。三份稿件实际用到 5 个：H32→O19、H43→C57、V2→D24、V22→D25、V49→D21。
- 规范键 73 个，全部写入 `bib/thesis.bib`，没有多余条目。生成脚本是 `bib/work/gen_bib.py`；arXiv 元数据缓存在 `bib/work/arxiv_meta.json`。
- 运行检查：
  - 用 pybtex 0.26.1 执行学院 `PKU_COE_Thesis.bst`，生成 73 条 `\bibitem`，无报错、无警告（`bib/work/bsttest/thesis.bbl`）；
  - 用 `build_thesis.py` 以中期报告模式试构建：midterm.md 得到 40 键→40 条，ch1+ch2 得到 73 键→73 条，没有缺键（`bib/work/buildtest/`）。

**体例约定**
- 预印本按 format-spec 2.9 的建议，统一写成 `@article`，`journal = {arXiv preprint arXiv:编号}`。
- 网页和文档用 `@misc`：
  - author：无署名的文档写机构，有署名的文章写个人作者；
  - title：页面标题，去掉站点后缀；
  - howpublished：写“站点名, \url{…}”；
  - note：`访问日期: 2026-10-30`。
- 页面没有发布日期的文档，year 写访问年份 2026，沿用 format-demo 中 LangGraph 条目的做法。改成不写年份时 bst 也能处理（misc 不检查 year）。
- 题名中的专有名词和缩写都用 `{}` 保护；变音字母写成 `{\"u}`。

**核对渠道说明**
- DBLP（dblp.org 及其两个镜像）返回机器人校验页（HTTP 202）；OpenReview 按 ID 查询返回 403 ChallengeRequired。
- 因此改用以下渠道：arXiv API 和摘要页的 citation_author、Crossref API、ACL Anthology .bib、PMLR 卷目录、NeurIPS/ICLR/MLSys 官方论文集页的 citation 元数据、OpenReview 检索接口（api2 /notes/search，可用）、COLM 2024 录用列表、各文档原页面。

## 二、逐条核对

缩写：AX = arXiv 摘要页/API；CR = api.crossref.org/works/DOI；ACL = aclanthology.org/{id}.bib；OR = OpenReview 检索接口；PROC = 官方论文集页面的 citation 元数据。

### R 组（refs.md）

| 键 | 类型 | 核对来源 | 与调研文件不一致之处及处理 |
|---|---|---|---|
| R3 | article | CR 10.1007/s11704-024-40231-1；AX 2308.11432 | 补全 13 位作者。末位作者按 CR 写作 “Wen, Jirong”（AX 为 Ji-Rong Wen）。卷期页：18(6), 186345 |
| R6 | inproceedings | colmweb.org/2024/AcceptedPapers.html；OR BAakY1hNKS | **题名改为 COLM 版**：“…via Multi-Agent Conversation**s**”（refs.md 是 arXiv 版的单数形式）。14 位作者 |
| R7 | inproceedings | proceedings.iclr.cc/paper_files/paper/2024/hash/6507b115562bb0a305f1958ccc87355a-Abstract-Conference.html；OR VtmBAGCN7o | 按 ICLR 正式版：第 3 作者为 Jonathan Chen（AX 为 Jiaqi Chen），第 6、7 作者顺序为 Jinlin Wang、Ceyao Zhang（与 AX 相反）。页码 23247–23275 取自 ICLR 论文集页。“Yau, Steven Ka Shing” 按 OR 全名（论文集页为 Steven Yau） |
| R11 | inproceedings | proceedings.neurips.cc/paper_files/paper/2025/hash/b1041e52d3be19f0a9bc491657488e4a-Abstract-Datasets_and_Benchmarks_Track.html；OR fAjbYBmonr | refs.md 只写“NeurIPS 2025”，**实为 Datasets and Benchmarks Track（spotlight）**，已写入 booktitle。论文集页无页码。13 位作者 |
| R12 | article (arXiv) | AX 2601.12307 | 补全 11 位作者。只有 arXiv 版 |
| R21 | article (arXiv) | AX 2608.03836（v3） | 唯一作者 Sajjad Khan。只有 arXiv 版 |
| R22 | article | ACL 2024.tacl-1.9；CR 10.1162/tacl_a_00638 | 一致 |
| R26 | article (arXiv) | AX 2604.01664 | 补全 12 位作者 |
| R31 | inproceedings | proceedings.neurips.cc/paper_files/paper/2025/hash/b7971d31a7d5eb0f1eed2f8f6f368195-Abstract-Conference.html；OR 5Iw1nDtYmT | **按方案改用 NeurIPS 2025 正式版**（Advances in NeurIPS 38，页 126246–126265）。作者顺序按正式版：Shen Yipeng 第 3、Hu Zhengding 第 4（AX 与 refs.md 中 Hu 在第 3）。第 2 作者全名 Ajjkumar Dahyalal Patel |
| R32 | misc | developers.openai.com/api/docs/guides/prompt-caching（标题 “Prompt caching \| OpenAI API”） | 一致 |
| R33 | article | CR 10.1145/3703155 | 补全 11 位作者。按 CR 写作 43(2), 1–55（ACM 的文章号未在 CR 中给出，未写） |
| R34 | inproceedings | proceedings.neurips.cc/paper_files/paper/2023/hash/91edff07232fb1b55a505a9e9f6c0ff3-Abstract-Conference.html | 补全 16 位作者，页 46534–46594 |
| R37 | inproceedings | proceedings.mlr.press/v235/ 卷目录 | PMLR 235: 11733–11763 |
| R39 | inproceedings | ACL 2023.emnlp-main.741；CR | 页 12076–12100。ACL 记作 “Koh, Pang”，按 AX 全名写作 “Koh, Pang Wei” |
| R41 | inproceedings | ACL 2024.naacl-long.347；CR | 页 6252–6278。Kanell、Lam 的中间名缩写取自 AX |
| R42 | inproceedings | proceedings.mlr.press/v202/ 卷目录 | PMLR 202: 10764–10799 |
| R43 | article | scholars.cityu.edu.hk 该文条目（含 DOI 10.7500/AEPS20230804001）；epjournal.csee.org.cn/article/id/22b88687-f9e0-4c6a-a491-2b31dd308215 | **补全 8 位作者**：赵俊华、文福拴、黄建伟、刘嘉宁、赵焕、程裕恒、董朝阳、薛禹胜。两处来源一致。期刊官网 aeps-info.com 返回 412，未能直接打开 |
| R45 | article (arXiv) | AX 2512.13004 | 补全第 4 作者 Abdul Rehman Sudais |
| R46 | article (arXiv) | AX 2508.05702 | 补全第 4 作者 Deepa Kundur |
| R47 | article (arXiv) | AX 2509.02494 | 一致（3 位作者） |
| R49 | inproceedings | CR 10.1109/ECCE58356.2025.11259643；AX 2505.21931（备注 “Accepted, ECCE 2025”） | **refs.md 按 arXiv 引用，已有正式版**：2025 IEEE Energy Conversion Conference Congress and Exposition (ECCE)，页 1–5，IEEE。按“以正式版为准”的原则改用会议版。5 位作者 |

### N 组（ch6-baseline-eval-research.md 第八节）

| 键 | 类型 | 核对来源（页面标题） | 不一致与处理 |
|---|---|---|---|
| N1 | misc | code.claude.com/docs/en/agent-sdk/overview（“Agent SDK overview - Claude Code Docs”） | 一致 |
| N2 | misc | code.claude.com/docs/en/agent-sdk/skills（“Extend agents with skills”） | 网址去掉 .md 后缀（两者内容相同） |
| N4 | misc | agentskills.io/specification（“Specification - Agent Skills”） | 一致 |
| N6 | misc | code.claude.com/docs/en/llm-gateway-connect（“Connect Claude Code to an LLM gateway”） | 网址去掉 .md 后缀 |
| N7 | misc | api-docs.deepseek.com/guides/anthropic_api（“Using the Anthropic API \| DeepSeek API Docs”） | **题名按页面改为 “Using the Anthropic API”**（N7 写的是 “Anthropic API”） |
| N8 | misc | www.anthropic.com/research/effective-harnesses-for-long-running-agents（署名 “Written by Justin Young”，2025-11-26） | 原 /engineering/ 网址现在 301 跳转到 /research/，改用跳转后的网址 |
| N9 | misc | claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code（页面 meta 和正文：“written by Thariq Shihipar and Sid Bidasaria”，2026-06-02） | **补第 2 作者 Sid Bidasaria**（N9 只写了 Shihipar T）。原 claude.com/blog 网址跳转到 claude.dev/blog，改用跳转后的网址 |
| N10 | misc | www.anthropic.com/research/building-effective-agents（署名 “Written by Erik S. and Barry Zhang”，2024-12-19） | **存疑**：官网只显示 “Erik S.”，姓 Schluntz 来自二手来源（panqiwei.github.io 与 learning-gpt-blog.pages.dev 的转载记录）；Wayback 存档未能打开。暂写 “Schluntz, Erik” |
| N11 | misc | www.anthropic.com/research/multi-agent-research-system（2025-06-13） | **补全 6 位作者**：Jeremy Hadfield、Barry Zhang、Kenneth Lien、Florian Scholz、Jeremy Fox、Daniel Ford。网址改为 /research/ |
| N13 | misc | docs.langchain.com/oss/python/langgraph/overview（“LangGraph overview”） | 一致 |
| N14 | misc | docs.langchain.com/oss/python/langgraph/use-graph-api（“Use the graph API”） | 一致 |

### O 组（lit-orchestration.md）

| 键 | 类型 | 核对来源 | 不一致与处理 |
|---|---|---|---|
| O1 | misc | docs.langchain.com/oss/python/langgraph/graph-api（“Graph API overview”） | 一致 |
| O6 | misc | learn.microsoft.com/en-us/agent-framework/concepts/workflows/builder-and-execution（“Microsoft Agent Framework Workflows - Workflow Builder & Execution”） | 题名按页面标题写全 |
| O8 | misc | learn.microsoft.com/en-us/agent-framework/workflows/declarative（“Declarative Workflows - Overview”） | 一致 |
| O10 | misc | docs.crewai.com/en/concepts/tasks（“Tasks - CrewAI”；现跳转到带版本号的 v1.15.33 路径） | 保留不带版本号的网址 |
| O17 | inproceedings | CR 10.1145/3786335.3813130；AX 2510.04173 | **CR 的会议版有 20 位作者**，比 AX v4 多出 Tirthankar Lahiri；按 CR 写。页 404–418，ACM |
| O19（=H32、V43） | article (arXiv) | AX 2411.04468（v1） | 列全 19 位作者。AX 元数据把 “Erkang (Eric) Zhu” 拆成 “Erkang”“Zhu” 两项，已合并为 “Zhu, Erkang”。只有 arXiv 版 |
| O40（=D29） | inproceedings | proceedings.mlsys.org/paper_files/paper/2025/hash/5c20ca4b0b20b0bd2f1d839dc605e70f-Abstract-Conference.html | 作者顺序按 MLSys 正式版：Dong、Ruan、Cai、Xu、Zhao、Lai、Chen（AX 中 Lai 在第 4）。论文集页无页码 |
| O50 | article (arXiv) | AX 2603.20356 | **存疑**：第 2 作者在 AX 元数据中记作 “A, Vaisakh M”，O50 写作 “M A V”。按 AX 写，bst 输出为 “A, V. M.” |
| O52 | article (arXiv) | AX 2607.01641 | 一致（4 位作者） |
| O62 | misc | docs.temporal.io/workflow-definition（“Temporal Workflow Definition \| Temporal Documentation”） | 题名按页面改为 “Temporal workflow definition” |
| O65 | misc | docs.aws.amazon.com/step-functions/latest/dg/state-map.html（“Map workflow state - AWS Step Functions”） | 一致 |
| O71 | book | openlibrary.org/isbn/0321486811（及 4 位作者记录） | 一致：Aho、Lam、Sethi、Ullman，第 2 版，Pearson/Addison Wesley，2006。出版地未核，未写 |

### C 组（lit-context.md）

| 键 | 类型 | 核对来源 | 不一致与处理 |
|---|---|---|---|
| C3 | inproceedings | ACL 2025.findings-emnlp.1264；CR | 补全 10 位作者，页 23281–23298 |
| C6 | misc | www.anthropic.com/research/effective-context-engineering-for-ai-agents（署名 4 人，2025-09-29） | 网址改为 /research/ |
| C13 | inproceedings | OR OHVzruJl5k（DL4C @ NeurIPS 2025 Poster）；AX 2508.21433 v3 备注 | **按方案写作研讨会论文**：booktitle 为 “NeurIPS 2025 Fourth Workshop on Deep Learning for Code (DL4C)”，note 写 arXiv 编号 |
| C23 | misc | code.claude.com/docs/en/costs（“Manage costs effectively”） | 题名去掉调研文件自加的 “(Claude Code)”，站点名写进 howpublished |
| C25 | misc | adk.dev/context/compaction/（HTML 标题 “Context compression - Agent Development Kit (ADK)”；正文 H1 为 “Compress agent context for performance”） | 题名用 HTML 标题 |
| C35 | misc | platform.claude.com/docs/en/build-with-claude/prompt-caching（“Prompt caching - Claude Platform Docs”） | 一致 |
| C36 | misc | api-docs.deepseek.com/guides/kv_cache（“Context Caching \| DeepSeek API Docs”） | 一致 |
| C38 | misc | mimo.mi.com/docs/en-US/price/pay-as-you-go（H1 “API Pricing”；导航项 “Pay-As-You-Go API”） | **题名改为页面 H1 “API pricing”**（C38 写的 “Pay-as-you-go pricing” 不是页面标题） |
| C39 | misc | code.claude.com/docs/en/prompt-caching（“How Claude Code uses prompt caching”） | 一致 |
| C40 | misc | code.claude.com/docs/en/workflows（“Orchestrate subagents at scale with dynamic workflows”） | 同 C23 |
| C42 | article (arXiv) | AX 2601.06007（v2） | 补全 7 位作者 |
| C57（=H43） | article | OR Zy4uFzMviZ（Accepted by TMLR）；AX 2407.01502 | 5 位作者。TMLR 无卷期页 |
| C61 | article (arXiv) | AX 2604.22750（v3） | 补全 8 位作者 |

### D 组（lit-durability.md）

| 键 | 类型 | 核对来源 | 不一致与处理 |
|---|---|---|---|
| D9 | misc | learn.microsoft.com/agent-framework/workflows/checkpoints（跳转到 en-us 路径；标题 “Microsoft Agent Framework Workflows - Checkpoints”） | 保留不带语言区的网址 |
| D10 | misc | code.claude.com/docs/en/agent-sdk/sessions（“Work with sessions”） | 一致 |
| D21（=V49） | inproceedings | proceedings.mlr.press/v267/ 卷目录 | 11 位作者，PMLR 267: 76583–76599 |
| D22 | misc | python.useinstructor.com/concepts/reask_validation（H1 “Validation and Reasking”；HTML 标题为 “Enhancing AI Validations with Pydantic's Framework - Instructor”） | 题名用 H1 |
| D24（=V2） | article | ACL 2024.tacl-1.78；CR 10.1162/tacl_a_00713 | 一致 |
| D25（=V22） | inproceedings | proceedings.iclr.cc/paper_files/paper/2024/hash/fef126561bbf9d4467dbb8d27334b8fe-Abstract-Conference.html；OR Sx038qxjek | 7 位作者，页 57734–57811 |

### H 组（lit-harness.md）

| 键 | 类型 | 核对来源 | 不一致与处理 |
|---|---|---|---|
| H1 | misc | claude.com/resources/articles/building-agents-with-the-claude-agent-sdk（“Written by Thariq Shihipar”，2025-09-29） | 一致 |
| H4 | misc | code.claude.com/docs/en/sub-agents（“Create custom subagents”） | 一致 |
| H5 | misc | code.claude.com/docs/en/hooks-guide（“Automate actions with hooks”） | 一致 |
| H21 | article | CR 10.1145/3715754 | 一致：PACMSE 2(FSE): 801–824，4 位作者 |
| H29 | article (arXiv) | AX 2602.12670（v4） | **列全 78 位作者**（按学院 bst 要求），条目很长，见第三节 |
| H34 | article (arXiv) | AX 2512.08296（v3） | 列全 20 位作者 |
| H41 | article (arXiv) | AX 2508.02721（v2） | 补全 10 位作者 |

### V 组（lit-verification.md）

| 键 | 类型 | 核对来源 | 不一致与处理 |
|---|---|---|---|
| V7 | inproceedings | proceedings.iclr.cc/paper_files/paper/2024/hash/b0d4b9d3dc41b36cad1d36ddd27858ab-Abstract-Conference.html；OR EmQSOi1X2f | 4 位作者，页 40364–40393 |
| V12 | article (arXiv) | AX 2502.08788（v3） | 补全 8 位作者 |
| V17 | inproceedings | ACL 2024.acl-long.511；CR | **ACL 正式版有 11 位作者**，比 AX 多出 Lingpeng Kong；按 ACL 写。页 9440–9450 |

## 三、未能补全或存疑的条目（需作者留意）

1. **N10**（Building effective agents）：官网署名只写 “Erik S.”，姓 Schluntz 只有二手来源支持。如需严格，可改为 `author = {{Erik S.} and Zhang, Barry}`，或者改用机构署名 `{Anthropic}`。
2. **O50**（Agentproof）第 2 作者：AX 元数据记为姓 “A”、名 “Vaisakh M”，与调研文件 “M A V” 的拆分不同。bst 输出为 “A, V. M.”。
3. **R43**：作者与卷期页来自 CityU Scholars 和中国电机工程学会期刊页，两处一致；期刊官网未能打开。
4. **R49**：已从 arXiv 改为 IEEE ECCE 2025 正式版，需作者确认是否接受这一改动。
5. **R6**：COLM 版题名是复数 “Conversations”，与已提交的开题（arXiv 单数题名）不同，论文以 COLM 版为准。
6. **页码缺失**（发表处本身不给出页码，不是没有找到）：R11（NeurIPS 2025 D&B）、O40（MLSys 2025）、C57（TMLR）、R6（COLM 2024）、C13（研讨会论文）。
7. **ICLR 2024 页码**（R7、D25、V7）取自官方 proceedings.iclr.cc 页面的 citation 元数据。常见引法不写 ICLR 页码，如不需要可以删去 pages 字段。
8. **无日期网页的 year 写的是访问年份 2026**（N1、N2、N4、N6、N7、N13、N14、O1、O6、O8、O10、O62、O65、C23、C25、C35、C36、C38、C39、C40、D10、D22、H4、H5）。D9 页面更新日期为 2026-09-16，同样写 2026。
9. **H29 共 78 位作者**，按 bst 规则全部列出，在参考文献中约占 9 行。如导师同意，可以截断为 “and others”，bst 会输出 “et al.”。

## 四、给构建器和后续章节的提示

- bst 对中文条目的最后一位作者也输出 “and”，例如 “董朝阳 and 薛禹胜”。构建器目前只把 “et al.” 改为“等”，建议对中文条目再把 “ and ” 换成 “, ”。这一处未改构建器，只在此记录。
- 方案中的另几处更正——R14（DSPy ICLR 版题名）、R17（SagaLLM PVLDB 版）、R27（COLM 2026）、D1/O63（PACMPL 页码写法）——对应文献在 ch1、ch2 和中期报告中都没有引用，所以没有写入本 bib。后续章节引用这些文献时再补，aliases.json 已含 D1→O63。
- 生成步骤：在 `bib/work/gen_bib.py` 中增改条目，然后运行 `python3 bib/work/gen_bib.py`，会同时重写 thesis.bib 和 aliases.json。

## 第二阶段（第三至六章，2026-10-30）

### 1. 范围与产出

- 引用来源：`thesis2/ch/ch3.md`–`ch6.md` 中全部 `[@KEY]`（含分号分隔的多键）。四章共 206 处引用、92 个不同的键（ch7 无引用）；按 aliases.json 归并后，**有 32 个规范键不在第一阶段的 bib 中**，已全部补入。
- 结果：`thesis.bib` 由 73 条增至 **105 条**，与 ch1–ch6 及中期报告实际引用的规范键一一对应，没有缺键，也没有多余条目。
- 已有条目：73 条逐字未改，只把文件首行注释由“第一、二章”改为“第一至六章”。
- 别名：**本阶段没有新增别名**。新键之间、新键与已有键之间，未发现合并表以外的重复。
  - 合并表中的 D1=O63、D31=V51 早已写入 aliases.json；
  - R18、R20、R36、N16 在 lit-*.md 中以“复用”形式出现，键名相同，不构成别名；
  - H46（Efficient Agents）只是使用 cost-of-pass 指标，与 C58 是两篇不同的文献。
- 未补的键：N21（van der Lee 等 2019，INLG）只在调研文件中与 N22 并列出现，ch6 实际只引了 N22，所以不写入。
- 生成方式：
  - 新条目追加在 `bib/work/gen_bib.py` 末尾的“第二阶段”段；
  - `tex()` 新增 ä、à 两个转义，已有条目都不含这两个字符，输出不受影响；
  - 18 篇 arXiv 元数据追加到 `bib/work/arxiv_meta.json`；
  - 原文件的备份和下载的核对材料在 `bib/work/p2/`。
- 运行检查：
  - 用 pybtex（`scratchpad/pylib`）命令行执行学院 `PKU_COE_Thesis.bst`，对全部 105 键生成 105 条 `\bibitem`，退出码 0，无报错、无警告（`bib/work/p2/bsttest/thesis.bbl`）；
  - 再用 `build_thesis.py` 的 `run_bst` 和 `parse_bbl` 处理同一份 bib，得到 105 条，无警告。
  - latexcodec 能正确还原 “à la carte”“Schärli”“Agüera y Arcas”；“τ-bench”直接写成 Unicode 字符。

### 2. 逐条核对

缩写同第二节；另有 PDF = 作者或机构发布的论文 PDF 首页 “ACM Reference Format”。

| 键 | 类型 | 核对来源 | 不一致之处与处理 |
|---|---|---|---|
| R18 | article (arXiv) | AX 2603.20625（v1） | 4 位作者。**存疑**：AX 的 journal-ref 记为 “CoDAIM workshop 2026”，Crossref 中查不到论文集记录，所以按预印本引用 |
| R20 | article (arXiv) | AX 2609.00643（v1） | 5 位作者。只有 arXiv 版，是 2026 年预印本 |
| R36 | inproceedings | ACL 2024.findings-acl.212；CR | 补全 7 位作者，页 3563–3578，Bangkok |
| N16 | misc | learn.microsoft.com/en-us/agent-framework/overview/（标题 “Microsoft Agent Framework Overview \| Microsoft Learn”；更新于 2026-10-28） | **N16 原网址 …/overview/agent-framework-overview 现在跳转到 …/en-us/agent-framework/overview/**，路径已变，改用跳转后的网址 |
| N18 | misc | docs.crewai.com/en/introduction（“Introduction - CrewAI”，跳转到 v1.15.33 路径） | 去掉 .md 后缀；保留不带版本号的网址（同 O10） |
| N19 | inproceedings | proceedings.neurips.cc/paper_files/paper/2023/hash/91f18a1287b398d378ef22505bf41832-Abstract-Datasets_and_Benchmarks.html；AX 2306.05685 | 13 位作者，页 46595–46623，Datasets and Benchmarks Track。中间名缩写（Eric P.、Joseph E.）取自 AX |
| N20 | inproceedings | ACL 2023.acl-long.870；CR | 一致，页 15607–15631，Toronto |
| N22 | article | CR 10.1016/j.csl.2020.101151 | 4 位作者；卷 67，文章号 101151 |
| N23 | inproceedings | ACL 2023.eacl-main.121；CR | 补全 7 位作者，页 1650–1669，Dubrovnik |
| N24 | article | CR 10.1016/j.jcm.2016.02.012 | 一致：15(2): 155–163 |
| N25 | article | CR 10.1038/s41586-023-06291-2 | **Nature 正式版有 32 位作者**，比 AX 2212.13138 多出 Abubakr Babiker、Dina Demner-Fushman，按 CR 写。620(7972): 172–180 |
| O47 | inproceedings | CR 10.1145/3460319.3464796；AX 1911.12651 | 补全第 4 作者 Michael Pradel。页 620–632，ACM。会议为线上举办（CR 记为 Virtual Denmark），未写地址 |
| O63（=D1） | article | CR 10.1145/3485510；PDF microsoft.com/en-us/research/uploads/prod/2021/10/DF-Semantics-Final.pdf | 列全 6 位作者。按方案统一页码写法：CR 只给 “1–27”，PDF 写 “Article 133 (October 2021), 27 pages”，所以写成 `pages = {133:1--133:27}` |
| C8 | misc | manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus（正文署名 “2025/7/18 — Yichao 'Peak' Ji”） | 作者写 “Ji, Yichao”（不写昵称 Peak） |
| C22 | misc | platform.claude.com/docs/en/build-with-claude/context-editing（“Context editing - Claude Platform Docs”） | 一致 |
| C26 | misc | docs.langchain.com/oss/javascript/langchain/short-term-memory（“Short-term memory - Docs by LangChain”） | 一致（JavaScript 版页面，与调研文件相同） |
| C58 | inproceedings | proceedings.iclr.cc/paper_files/paper/2026/hash/399d54cce01e782192b3d7ecbe607a96-Abstract-Conference.html；OR 检索 vC9S20zsgN（ICLR 2026 Poster）；AX 2504.13359 | 5 位作者，页 34103–34127。末位作者在论文集页为 “Zou, James Y”，在 AX/OR 为 “James Zou”，按 AX/OR 写 |
| C62 | inproceedings | proceedings.neurips.cc/paper_files/paper/2023/hash/74bb24dca8334adce292883b4b651eda-Abstract-Conference.html；AX 2305.15425 | 补全第 4 作者 Adel Bibi，页 36963–36990。“Torr, Philip H. S.” 的中间名取自 AX |
| D8 | misc | docs.langchain.com/oss/python/langgraph/checkpointers（“Checkpointers - Docs by LangChain”） | **调研文件中的网址 /oss/langgraph/checkpointers 现在跳转到 /oss/python/langgraph/checkpointers**，改用跳转后的网址，与 N13、N14、O1 的路径一致 |
| D16 | misc | redux.js.org/style-guide（HTML 标题 “Style Guide \| Redux”；H1 “Redux Style Guide”） | 题名用 HTML 标题去掉站点名，写作 “Style guide” |
| D20 | article (arXiv) | AX 2508.07935（v1） | 5 位作者。只有 arXiv 版 |
| D31（=V51） | article | CR 10.1145/3236774；PDF microsoft.com/en-us/research/uploads/prod/2018/03/build-systems-a-la-carte.pdf | 3 位作者；CR 只给 “1–29”，PDF 写 “Article 79 (September 2018), 29 pages”，写成 `pages = {79:1--79:29}`（与 O63 同一写法） |
| H9 | misc | 官方页 openai.com/index/harness-engineering/ 返回 403（机器人校验），没有绕过；改用二手来源 zby.github.io/commonplace/sources/harness-engineering-leveraging-codex-agent-first-world 核对 | **存疑**：题名、作者 Ryan Lopopolo、日期 2026-02-11 与调研文件一致，但这次未能直接打开官方页面 |
| H13 | misc | modelcontextprotocol.io/specification/2025-11-25（“Specification - Model Context Protocol”；页面版本标注 “Version 2025-11-25”） | 题名写作 “Specification (version 2025-11-25)”。**year 写规范版本日期所在的 2025**，不写访问年份 |
| H38 | misc | claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them（article:published_time 2026-01-23；署名 “Written by Cara Phillips, with contributions from …”） | **存疑**：调研文件中的 www.claude.com/blog/… 现在跳转到上述网址，改用跳转后的网址。同一页面的 HTML 标题为 “When to use multi-agent systems (and when not to)”，H1 为 “Building multi-agent systems: When and how to use them”；沿用 lit-harness 的处理，用 H1 作题名 |
| H44 | inproceedings | proceedings.iclr.cc/paper_files/paper/2026/hash/a0928f924a344aaebbb7f6cd8d56e34c-Abstract-Conference.html；OR 检索 vUaY1t64ZZ（ICLR 2026 Poster） | 列全 31 位作者，页 98778–98849 |
| H45 | inproceedings | proceedings.iclr.cc/paper_files/paper/2025/hash/1b126cc38b8638e07bef37e7b2bb72bf-Abstract-Conference.html；AX 2406.12045 | 补全第 4 作者 Karthik Narasimhan，页 9965–10017。论文集页题名带下划线排版（\underline{T}ool…），这里写作纯文本，“τ-bench” 用 Unicode 字符 |
| V4 | inproceedings | ACL 2024.findings-acl.826；CR | 5 位作者，页 13894–13908。第 3 作者在 ACL/CR 中写作 “Carbune”，在 AX 和调研文件中写作 “Cărbune”，按 ACL 正式版写 |
| V15 | inproceedings | OpenReview 检索接口 api.openreview.net/notes/search（1PL1NIMMrw，venue “ICLR 2023 poster”）；AX 2203.11171 | 补全 8 位作者。ICLR 2023 在 proceedings.iclr.cc 上没有论文集页（该站只有 2024 年及以后），所以不写页码 |
| V24 | inproceedings | ACL 2024.findings-emnlp.552；CR | 一致，页 9447–9474，Miami |
| V25 | inproceedings | ACL 2024.starsem-1.13；CR | 补全 5 位作者，页 153–175，Mexico City |
| V39 | inproceedings | CR 10.1609/aaai.v33i01.33016908；AX 1809.00582 | 3 位作者。CR 把它记为期刊型的 “Proceedings of the AAAI Conference on Artificial Intelligence” 33(01): 6908–6915。按“会议用 inproceedings”的约定写作会议论文：booktitle 用该丛书名，写 volume 33（bst 不允许 volume 与 number 同时出现，所以不写 number），publisher 写 AAAI Press |

### 3. 存疑与需作者留意

1. **H9**：OpenAI 官方页面拒绝自动访问。元数据由调研文件和二手转载页互相印证，建议作者在浏览器中打开原页再确认一次。
2. **H38**：同一页面上的 HTML 标题与 H1 不一致（见上表），目前用 H1。
3. **R18**：arXiv 标注 “CoDAIM workshop 2026”，但没有找到论文集信息，按预印本引用。R18、R20 都是 2026 年预印本，按方案不宜单独支撑关键论断（ch3 中仅作对照与恢复语义的背景）。
4. **O63、D31 的页码写法**（“文章号:起页--文章号:止页”）是按方案的要求统一的。第一阶段的 R33（ACM TOIS）仍写作 “1--55”，CR 中查不到它的文章号，所以没有改。如需全文统一，可查 ACM 页面补上 R33 的文章号。
5. **N16、D8、H38 的网址都已跳转**，三条均改用跳转后的网址，与调研文件不同。
6. **H13 的年份**写作 2025（规范版本日期），与“无日期网页写访问年份 2026”的约定不同，因为该页有明确的版本日期。
7. **N25 共 32 位作者，H44 共 31 位作者**，按 bst 规则全部列出，各占约 4 行。如导师同意，可以截断为 “and others”。
8. **V39** 的类型取舍见上表。若学院更偏好期刊写法，可以改为 `@article`，`journal` 写丛书名，并写 33(01)。

## 四、第四版新增条目（2026-11-01，第一章执笔人）

| 键 | 类型 | 核对来源 | 所依据的原文句子 |
|---|---|---|---|
| D39 | misc | WebFetch https://docs.langchain.com/oss/python/langgraph/functional-api（页面标题 “Functional API overview”），2026-11-01 | “Task results are saved to a checkpoint, enabling resumption of the workflow from the last saved state.”“the task result will be loaded from the checkpoint instead of being recomputed.”“For the Functional API, replay starts at the beginning of the entrypoint”“A task that started but did not finish may run again on that resume, so design side effects to be idempotent.” 编号按文献调研库 T2-执行状态持久化 D 组（D1–D38）续编 |
| O72 | misc | WebFetch https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/graph-flow.html（页面标题 “GraphFlow (Workflows)”），2026-11-01 | 支持结构列表中有 “Loops with safe exit conditions”；示例代码注释 “# Build and validate the graph”（无正文句）；“Edges can optionally have conditions based on agent messages.”；页面标注 “GraphFlow is an experimental feature.” 编号按 T2-工作流编排 O 组（O1–O71）续编 |

同日再核对（不新增条目）：
- D8（Python 版 checkpointers 页）：“LangGraph stores pending checkpoint writes from any other nodes that completed successfully at that super-step.”“When you resume graph execution from that super-step you don't re-run the successful nodes.”“you can only resume execution from a checkpoint (i.e., a super-step boundary).”
- O62（Temporal Workflow Definition）：“A Workflow Definition must be deterministic to support replay.”；重放时 “the Commands that are emitted are compared with the existing Event History”；“Activities execute outside the replay path and are automatically retried”；“Temporal offers two Versioning strategies.”“Versioning with patching: make sure your code changes are compatible across versions of your Workflow.” 页面未明说“活动结果取自历史不再执行”。
- O63（Durable Functions 语义论文 PDF）：“can recover the result of already completed tasks after faults without reexecuting them.”（3.2 节）；“the runtime can then replay the history, rehydrating the state of the orchestration in memory.”（第 6 节）。论文未涉及代码变更与版本。因此“已完成的结果不再执行”引 O63，“代码变更以版本或补丁处理”只引 O62。
