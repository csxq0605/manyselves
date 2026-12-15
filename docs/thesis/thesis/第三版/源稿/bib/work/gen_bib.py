# -*- coding: utf-8 -*-
"""Generate thesis.bib and aliases.json from verified metadata (see bib-report.md)."""
import json, os, re, sys

W = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(W)
AX = json.load(open(os.path.join(W, "arxiv_meta.json"), encoding="utf-8"))
ACC = "访问日期: 2026-10-30"


def ax_authors(aid, fix=None):
    a = list(AX[aid]["authors"])
    if fix:
        a = fix(a)
    return a


def fix_magentic(a):
    # arXiv splits "Erkang (Eric) Zhu" into two bogus authors "Erkang" and "Zhu"
    i = a.index("Erkang")
    assert a[i + 1] == "Zhu"
    return a[:i] + ["Zhu, Erkang"] + a[i + 2:]


def tex(s):
    return (s.replace("ü", '{\\"u}').replace("Ü", '{\\"U}').replace("ö", '{\\"o}')
             .replace("é", "{\\'e}").replace("è", "{\\`e}")
             .replace("ä", '{\\"a}').replace("à", "{\\`a}"))


E = []  # (key, type, fields)


def add(key, typ, **f):
    E.append((key, typ, f))


def arxiv(key, aid, title, year, fix=None, note=None):
    f = dict(author=ax_authors(aid, fix), title=title, journal=f"arXiv preprint arXiv:{aid}", year=year)
    if note:
        f["note"] = note
    add(key, "article", **f)


def web(key, author, title, url, year, site=None, note=ACC):
    hp = (site + ", " if site else "") + "\\url{" + url + "}"
    add(key, "misc", author=author, title=title, howpublished=hp, year=year, note=note)


# ------------------------------------------------------------------ R (refs.md)
add("R3", "article",
    author=["Wang, Lei", "Ma, Chen", "Feng, Xueyang", "Zhang, Zeyu", "Yang, Hao", "Zhang, Jingsen", "Chen, Zhiyuan",
            "Tang, Jiakai", "Chen, Xu", "Lin, Yankai", "Zhao, Wayne Xin", "Wei, Zhewei", "Wen, Jirong"],
    title="A survey on large language model based autonomous agents",
    journal="Frontiers of Computer Science", volume="18", number="6", pages="186345", year="2024")
add("R6", "inproceedings",
    author=["Wu, Qingyun", "Bansal, Gagan", "Zhang, Jieyu", "Wu, Yiran", "Li, Beibin", "Zhu, Erkang", "Jiang, Li",
            "Zhang, Xiaoyun", "Zhang, Shaokun", "Liu, Jiale", "Awadallah, Ahmed Hassan", "White, Ryen W.",
            "Burger, Doug", "Wang, Chi"],
    title="{AutoGen}: Enabling next-gen {LLM} applications via multi-agent conversations",
    booktitle="First Conference on Language Modeling (COLM 2024)", year="2024")
add("R7", "inproceedings",
    author=["Hong, Sirui", "Zhuge, Mingchen", "Chen, Jonathan", "Zheng, Xiawu", "Cheng, Yuheng", "Wang, Jinlin",
            "Zhang, Ceyao", "Wang, Zili", "Yau, Steven Ka Shing", "Lin, Zijuan", "Zhou, Liyang", "Ran, Chenyu",
            "Xiao, Lingfeng", "Wu, Chenglin", "Schmidhuber, Jürgen"],
    title="{MetaGPT}: Meta programming for a multi-agent collaborative framework",
    booktitle="The Twelfth International Conference on Learning Representations (ICLR 2024)",
    pages="23247--23275", year="2024")
add("R11", "inproceedings",
    author=["Cemri, Mert", "Pan, Melissa Z.", "Yang, Shuyi", "Agrawal, Lakshya A.", "Chopra, Bhavya",
            "Tiwari, Rishabh", "Keutzer, Kurt", "Parameswaran, Aditya", "Klein, Dan", "Ramchandran, Kannan",
            "Zaharia, Matei", "Gonzalez, Joseph E.", "Stoica, Ion"],
    title="Why do multi-agent {LLM} systems fail?",
    booktitle="Advances in Neural Information Processing Systems 38 (NeurIPS 2025), Datasets and Benchmarks Track",
    year="2025")
arxiv("R12", "2601.12307", "Rethinking the value of multi-agent workflow: A strong single agent baseline", "2026")
arxiv("R21", "2608.03836",
      "Resume means resume: A machine-checked conformance contract for checkpoint, interrupt, and resume semantics "
      "in workflow persistence layers", "2026")
add("R22", "article",
    author=["Liu, Nelson F.", "Lin, Kevin", "Hewitt, John", "Paranjape, Ashwin", "Bevilacqua, Michele",
            "Petroni, Fabio", "Liang, Percy"],
    title="Lost in the middle: How language models use long contexts",
    journal="Transactions of the Association for Computational Linguistics", volume="12", pages="157--173",
    year="2024")
arxiv("R26", "2604.01664", "{ContextBudget}: Budget-aware context management for long-horizon search agents", "2026")
add("R31", "inproceedings",
    author=["Pan, Zaifeng", "Patel, Ajjkumar Dahyalal", "Shen, Yipeng", "Hu, Zhengding", "Guan, Yue", "Li, Wan-Lu",
            "Qin, Lianhui", "Wang, Yida", "Ding, Yufei"],
    title="{KVFlow}: Efficient prefix caching for accelerating {LLM}-based multi-agent workflows",
    booktitle="Advances in Neural Information Processing Systems 38 (NeurIPS 2025)", pages="126246--126265",
    year="2025")
web("R32", ["{OpenAI}"], "Prompt caching", "https://developers.openai.com/api/docs/guides/prompt-caching", "2026",
    site="{OpenAI API}")
add("R33", "article",
    author=["Huang, Lei", "Yu, Weijiang", "Ma, Weitao", "Zhong, Weihong", "Feng, Zhangyin", "Wang, Haotian",
            "Chen, Qianglong", "Peng, Weihua", "Feng, Xiaocheng", "Qin, Bing", "Liu, Ting"],
    title="A survey on hallucination in large language models: Principles, taxonomy, challenges, and open questions",
    journal="{ACM} Transactions on Information Systems", volume="43", number="2", pages="1--55", year="2025")
add("R34", "inproceedings",
    author=["Madaan, Aman", "Tandon, Niket", "Gupta, Prakhar", "Hallinan, Skyler", "Gao, Luyu", "Wiegreffe, Sarah",
            "Alon, Uri", "Dziri, Nouha", "Prabhumoye, Shrimai", "Yang, Yiming", "Gupta, Shashank",
            "Majumder, Bodhisattwa Prasad", "Hermann, Katherine", "Welleck, Sean", "Yazdanbakhsh, Amir",
            "Clark, Peter"],
    title="{Self-Refine}: Iterative refinement with self-feedback",
    booktitle="Advances in Neural Information Processing Systems 36 (NeurIPS 2023)", pages="46534--46594",
    year="2023")
add("R37", "inproceedings",
    author=["Du, Yilun", "Li, Shuang", "Torralba, Antonio", "Tenenbaum, Joshua B.", "Mordatch, Igor"],
    title="Improving factuality and reasoning in language models through multiagent debate",
    booktitle="Proceedings of the 41st International Conference on Machine Learning (ICML 2024)",
    volume="235", series="Proceedings of Machine Learning Research", pages="11733--11763", publisher="PMLR",
    year="2024")
add("R39", "inproceedings",
    author=["Min, Sewon", "Krishna, Kalpesh", "Lyu, Xinxi", "Lewis, Mike", "Yih, Wen-tau", "Koh, Pang Wei",
            "Iyyer, Mohit", "Zettlemoyer, Luke", "Hajishirzi, Hannaneh"],
    title="{FActScore}: Fine-grained atomic evaluation of factual precision in long form text generation",
    booktitle="Proceedings of the 2023 Conference on Empirical Methods in Natural Language Processing (EMNLP 2023)",
    pages="12076--12100", publisher="Association for Computational Linguistics", address="Singapore", year="2023")
add("R41", "inproceedings",
    author=["Shao, Yijia", "Jiang, Yucheng", "Kanell, Theodore A.", "Xu, Peter", "Khattab, Omar", "Lam, Monica S."],
    title="Assisting in writing {Wikipedia}-like articles from scratch with large language models",
    booktitle="Proceedings of the 2024 Conference of the North American Chapter of the Association for "
              "Computational Linguistics: Human Language Technologies (Volume 1: Long Papers)",
    pages="6252--6278", publisher="Association for Computational Linguistics", address="Mexico City, Mexico",
    year="2024")
add("R42", "inproceedings",
    author=["Gao, Luyu", "Madaan, Aman", "Zhou, Shuyan", "Alon, Uri", "Liu, Pengfei", "Yang, Yiming",
            "Callan, Jamie", "Neubig, Graham"],
    title="{PAL}: Program-aided language models",
    booktitle="Proceedings of the 40th International Conference on Machine Learning (ICML 2023)",
    volume="202", series="Proceedings of Machine Learning Research", pages="10764--10799", publisher="PMLR",
    year="2023")
add("R43", "article",
    author=["赵俊华", "文福拴", "黄建伟", "刘嘉宁", "赵焕", "程裕恒", "董朝阳", "薛禹胜"],
    title="基于大语言模型的电力系统通用人工智能展望：理论与应用",
    journal="电力系统自动化", volume="48", number="6", pages="13--28", year="2024")
arxiv("R45", "2512.13004", "Large language models for power system applications: A comprehensive literature survey",
      "2025")
arxiv("R46", "2508.05702", "{Grid-Agent}: An {LLM}-powered multi-agent system for power grid control", "2025")
arxiv("R47", "2509.02494", "{GridMind}: {LLMs}-powered agents for power system analysis and operations", "2025")
add("R49", "inproceedings",
    author=["Mohammadi, Sina", "Hassan, Ali", "Haghighi, Rouzbeh", "Bui, Van-Hai", "Su, Wencong"],
    title="Large language models for solving economic dispatch problem",
    booktitle="2025 {IEEE} Energy Conversion Conference Congress and Exposition (ECCE)",
    pages="1--5", publisher="IEEE", address="Philadelphia, PA, USA", year="2025")

# ------------------------------------------------------------------ N (ch6 research, sec. 8)
CCD = "{Claude Code} Docs"
web("N1", ["{Anthropic}"], "Agent {SDK} overview", "https://code.claude.com/docs/en/agent-sdk/overview", "2026", CCD)
web("N2", ["{Anthropic}"], "Extend agents with skills", "https://code.claude.com/docs/en/agent-sdk/skills", "2026",
    CCD)
web("N4", ["{Agent Skills}"], "Specification", "https://agentskills.io/specification", "2026")
web("N6", ["{Anthropic}"], "Connect {Claude Code} to an {LLM} gateway",
    "https://code.claude.com/docs/en/llm-gateway-connect", "2026", CCD)
web("N7", ["{DeepSeek}"], "Using the {Anthropic API}", "https://api-docs.deepseek.com/guides/anthropic_api", "2026",
    "{DeepSeek API} Docs")
web("N8", ["Young, Justin"], "Effective harnesses for long-running agents",
    "https://www.anthropic.com/research/effective-harnesses-for-long-running-agents", "2025", "{Anthropic}")
web("N9", ["Shihipar, Thariq", "Bidasaria, Sid"], "A harness for every task: Dynamic workflows in {Claude Code}",
    "https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code", "2026", "{Anthropic}")
web("N10", ["Schluntz, Erik", "Zhang, Barry"], "Building effective agents",
    "https://www.anthropic.com/research/building-effective-agents", "2024", "{Anthropic}")
web("N11", ["Hadfield, Jeremy", "Zhang, Barry", "Lien, Kenneth", "Scholz, Florian", "Fox, Jeremy", "Ford, Daniel"],
    "How we built our multi-agent research system",
    "https://www.anthropic.com/research/multi-agent-research-system", "2025", "{Anthropic}")
web("N13", ["{LangChain}"], "{LangGraph} overview", "https://docs.langchain.com/oss/python/langgraph/overview", "2026",
    "Docs by {LangChain}")
web("N14", ["{LangChain}"], "Use the graph {API}", "https://docs.langchain.com/oss/python/langgraph/use-graph-api",
    "2026", "Docs by {LangChain}")

# ------------------------------------------------------------------ O (lit-orchestration)
web("O1", ["{LangChain}"], "Graph {API} overview", "https://docs.langchain.com/oss/python/langgraph/graph-api", "2026",
    "Docs by {LangChain}")
web("O6", ["{Microsoft}"], "{Microsoft Agent Framework} workflows: Workflow builder \\& execution",
    "https://learn.microsoft.com/en-us/agent-framework/concepts/workflows/builder-and-execution", "2026",
    "{Microsoft Learn}")
web("O8", ["{Microsoft}"], "Declarative workflows: Overview",
    "https://learn.microsoft.com/en-us/agent-framework/workflows/declarative", "2026", "{Microsoft Learn}")
web("O10", ["{CrewAI}"], "Tasks", "https://docs.crewai.com/en/concepts/tasks", "2026", "{CrewAI} Docs")
add("O17", "inproceedings",
    author=["Amini, Soufiane", "Benajiba, Yassine", "Bernardis, Cesare", "Cayet, Paul", "Chafi, Hassan",
            "Fathan, Abderrahim", "Faucon, Louis", "Hilloulin, Damien", "Hong, Sungpack", "Kossyk, Ingo",
            "Lahiri, Tirthankar", "Le, Tran Minh Son", "Patra, Rhicheek", "Ravi, Sujith", "Schweizer, Jonas",
            "Singh, Jyotika", "Singh, Shailender", "Sun, Weiyi", "Talamadupula, Kartik", "Xu, Jerry"],
    title="Open agent specification: Enabling cross-framework comparison of {AI} agents",
    booktitle="Proceedings of the {ACM} Conference on {AI} and Agentic Systems (CAIS '26)",
    pages="404--418", publisher="ACM", year="2026")
arxiv("O19", "2411.04468", "{Magentic-One}: A generalist multi-agent system for solving complex tasks", "2024",
      fix=fix_magentic)
add("O40", "inproceedings",
    author=["Dong, Yixin", "Ruan, Charlie F.", "Cai, Yaxing", "Xu, Ziyi", "Zhao, Yilong", "Lai, Ruihang",
            "Chen, Tianqi"],
    title="{XGrammar}: Flexible and efficient structured generation engine for large language models",
    booktitle="Proceedings of Machine Learning and Systems 7 (MLSys 2025)", year="2025")
arxiv("O50", "2603.20356", "{Agentproof}: Static verification of agent workflow graphs", "2026")
arxiv("O52", "2607.01641", "When agents do not stop: Uncovering infinite agentic loops in {LLM} agents", "2026")
web("O62", ["{Temporal Technologies}"], "{Temporal} workflow definition", "https://docs.temporal.io/workflow-definition",
    "2026", "{Temporal} Documentation")
web("O65", ["{Amazon Web Services}"], "Map workflow state",
    "https://docs.aws.amazon.com/step-functions/latest/dg/state-map.html", "2026", "{AWS Step Functions}")
add("O71", "book",
    author=["Aho, Alfred V.", "Lam, Monica S.", "Sethi, Ravi", "Ullman, Jeffrey D."],
    title="Compilers: Principles, Techniques, and Tools", edition="Second", publisher="Pearson/Addison Wesley",
    year="2006")

# ------------------------------------------------------------------ C (lit-context)
add("C3", "inproceedings",
    author=["Du, Yufeng", "Tian, Minyang", "Ronanki, Srikanth", "Rongali, Subendhu", "Bodapati, Sravan Babu",
            "Galstyan, Aram", "Wells, Azton", "Schwartz, Roy", "Huerta, Eliu A.", "Peng, Hao"],
    title="Context length alone hurts {LLM} performance despite perfect retrieval",
    booktitle="Findings of the Association for Computational Linguistics: {EMNLP} 2025",
    pages="23281--23298", publisher="Association for Computational Linguistics", address="Suzhou, China",
    year="2025")
web("C6", ["Rajasekaran, Prithvi", "Dixon, Ethan", "Ryan, Carly", "Hadfield, Jeremy"],
    "Effective context engineering for {AI} agents",
    "https://www.anthropic.com/research/effective-context-engineering-for-ai-agents", "2025", "{Anthropic}")
add("C13", "inproceedings",
    author=ax_authors("2508.21433"),
    title="The complexity trap: Simple observation masking is as efficient as {LLM} summarization for agent "
          "context management",
    booktitle="NeurIPS 2025 Fourth Workshop on Deep Learning for Code (DL4C)", year="2025",
    note="arXiv:2508.21433")
web("C23", ["{Anthropic}"], "Manage costs effectively", "https://code.claude.com/docs/en/costs", "2026", CCD)
web("C25", ["{Google}"], "Context compression", "https://adk.dev/context/compaction/", "2026",
    "{Agent Development Kit (ADK)}")
web("C35", ["{Anthropic}"], "Prompt caching",
    "https://platform.claude.com/docs/en/build-with-claude/prompt-caching", "2026", "{Claude Platform} Docs")
web("C36", ["{DeepSeek}"], "Context caching", "https://api-docs.deepseek.com/guides/kv_cache", "2026",
    "{DeepSeek API} Docs")
web("C38", ["{Xiaomi MiMo}"], "{API} pricing", "https://mimo.mi.com/docs/en-US/price/pay-as-you-go", "2026")
web("C39", ["{Anthropic}"], "How {Claude Code} uses prompt caching", "https://code.claude.com/docs/en/prompt-caching",
    "2026", CCD)
web("C40", ["{Anthropic}"], "Orchestrate subagents at scale with dynamic workflows",
    "https://code.claude.com/docs/en/workflows", "2026", CCD)
arxiv("C42", "2601.06007", "Don't break the cache: An evaluation of prompt caching for long-horizon agentic tasks",
      "2026")
add("C57", "article",
    author=["Kapoor, Sayash", "Stroebl, Benedikt", "Siegel, Zachary S.", "Nadgir, Nitya", "Narayanan, Arvind"],
    title="{AI} agents that matter", journal="Transactions on Machine Learning Research", year="2025")
arxiv("C61", "2604.22750",
      "How do {AI} agents spend your money? {Analyzing} and predicting token consumption in agentic coding tasks",
      "2026")

# ------------------------------------------------------------------ D (lit-durability)
web("D9", ["{Microsoft}"], "{Microsoft Agent Framework} workflows: Checkpoints",
    "https://learn.microsoft.com/agent-framework/workflows/checkpoints", "2026", "{Microsoft Learn}")
web("D10", ["{Anthropic}"], "Work with sessions", "https://code.claude.com/docs/en/agent-sdk/sessions", "2026", CCD)
add("D21", "inproceedings",
    author=["Zhang, Shaokun", "Yin, Ming", "Zhang, Jieyu", "Liu, Jiale", "Han, Zhiguang", "Zhang, Jingyang",
            "Li, Beibin", "Wang, Chi", "Wang, Huazheng", "Chen, Yiran", "Wu, Qingyun"],
    title="Which agent causes task failures and when? {On} automated failure attribution of {LLM} multi-agent systems",
    booktitle="Proceedings of the 42nd International Conference on Machine Learning (ICML 2025)",
    volume="267", series="Proceedings of Machine Learning Research", pages="76583--76599", publisher="PMLR",
    year="2025")
web("D22", ["{Instructor}"], "Validation and reasking", "https://python.useinstructor.com/concepts/reask_validation",
    "2026")
add("D24", "article",
    author=["Kamoi, Ryo", "Zhang, Yusen", "Zhang, Nan", "Han, Jiawei", "Zhang, Rui"],
    title="When can {LLMs} actually correct their own mistakes? {A} critical survey of self-correction of {LLMs}",
    journal="Transactions of the Association for Computational Linguistics", volume="12", pages="1417--1440",
    year="2024")
add("D25", "inproceedings",
    author=["Gou, Zhibin", "Shao, Zhihong", "Gong, Yeyun", "Shen, Yelong", "Yang, Yujiu", "Duan, Nan",
            "Chen, Weizhu"],
    title="{CRITIC}: Large language models can self-correct with tool-interactive critiquing",
    booktitle="The Twelfth International Conference on Learning Representations (ICLR 2024)",
    pages="57734--57811", year="2024")

# ------------------------------------------------------------------ H (lit-harness)
web("H1", ["Shihipar, Thariq"], "Building agents with the {Claude Agent SDK}",
    "https://claude.com/resources/articles/building-agents-with-the-claude-agent-sdk", "2025", "{Anthropic}")
web("H4", ["{Anthropic}"], "Create custom subagents", "https://code.claude.com/docs/en/sub-agents", "2026", CCD)
web("H5", ["{Anthropic}"], "Automate actions with hooks", "https://code.claude.com/docs/en/hooks-guide", "2026", CCD)
add("H21", "article",
    author=["Xia, Chunqiu Steven", "Deng, Yinlin", "Dunn, Soren", "Zhang, Lingming"],
    title="Demystifying {LLM}-based software engineering agents",
    journal="Proceedings of the {ACM} on Software Engineering", volume="2", number="FSE", pages="801--824",
    year="2025")
arxiv("H29", "2602.12670", "{SkillsBench}: Benchmarking how well agent skills work across diverse tasks", "2026")
arxiv("H34", "2512.08296", "Towards a science of scaling agent systems", "2025")
arxiv("H41", "2508.02721", "Blueprint first, model second: A framework for deterministic {LLM} workflow", "2025")

# ------------------------------------------------------------------ V (lit-verification)
add("V7", "inproceedings",
    author=["Mündler, Niels", "He, Jingxuan", "Jenko, Slobodan", "Vechev, Martin"],
    title="Self-contradictory hallucinations of large language models: Evaluation, detection and mitigation",
    booktitle="The Twelfth International Conference on Learning Representations (ICLR 2024)",
    pages="40364--40393", year="2024")
arxiv("V12", "2502.08788",
      "Stop overvaluing multi-agent debate -- we must rethink evaluation and embrace model heterogeneity", "2025")
add("V17", "inproceedings",
    author=["Wang, Peiyi", "Li, Lei", "Chen, Liang", "Cai, Zefan", "Zhu, Dawei", "Lin, Binghuai", "Cao, Yunbo",
            "Kong, Lingpeng", "Liu, Qi", "Liu, Tianyu", "Sui, Zhifang"],
    title="Large language models are not fair evaluators",
    booktitle="Proceedings of the 62nd Annual Meeting of the Association for Computational Linguistics "
              "(Volume 1: Long Papers)",
    pages="9440--9450", publisher="Association for Computational Linguistics", address="Bangkok, Thailand",
    year="2024")

# ================================================================== 第二阶段：第三至六章新增（核对见 bib-report.md 第二阶段）
ACL = "Association for Computational Linguistics"
ICLR23 = "The Eleventh International Conference on Learning Representations (ICLR 2023)"
ICLR25 = "The Thirteenth International Conference on Learning Representations (ICLR 2025)"
ICLR26 = "The Fourteenth International Conference on Learning Representations (ICLR 2026)"
FACL24 = "Findings of the Association for Computational Linguistics: {ACL} 2024"

# ------------------------------------------------------------------ R (refs.md)
arxiv("R18", "2603.20625", "{ACRFence}: Preventing semantic rollback attacks in agent checkpoint-restore", "2026")
arxiv("R20", "2609.00643", "{REVISE}: Validity-guided recovery for online revisions in agent workflows", "2026")
add("R36", "inproceedings",
    author=["Dhuliawala, Shehzaad", "Komeili, Mojtaba", "Xu, Jing", "Raileanu, Roberta", "Li, Xian",
            "Celikyilmaz, Asli", "Weston, Jason"],
    title="Chain-of-verification reduces hallucination in large language models",
    booktitle=FACL24, pages="3563--3578", publisher=ACL, address="Bangkok, Thailand", year="2024")

# ------------------------------------------------------------------ N (ch6 research, sec. 8)
web("N16", ["{Microsoft}"], "{Microsoft Agent Framework} overview",
    "https://learn.microsoft.com/en-us/agent-framework/overview/", "2026", "{Microsoft Learn}")
web("N18", ["{CrewAI}"], "Introduction", "https://docs.crewai.com/en/introduction", "2026", "{CrewAI} Docs")
add("N19", "inproceedings",
    author=["Zheng, Lianmin", "Chiang, Wei-Lin", "Sheng, Ying", "Zhuang, Siyuan", "Wu, Zhanghao", "Zhuang, Yonghao",
            "Lin, Zi", "Li, Zhuohan", "Li, Dacheng", "Xing, Eric P.", "Zhang, Hao", "Gonzalez, Joseph E.",
            "Stoica, Ion"],
    title="Judging {LLM}-as-a-judge with {MT-Bench} and {Chatbot Arena}",
    booktitle="Advances in Neural Information Processing Systems 36 (NeurIPS 2023), Datasets and Benchmarks Track",
    pages="46595--46623", year="2023")
add("N20", "inproceedings",
    author=["Chiang, Cheng-Han", "Lee, Hung-yi"],
    title="Can large language models be an alternative to human evaluations?",
    booktitle="Proceedings of the 61st Annual Meeting of the Association for Computational Linguistics "
              "(Volume 1: Long Papers)",
    pages="15607--15631", publisher=ACL, address="Toronto, Canada", year="2023")
add("N22", "article",
    author=["van der Lee, Chris", "Gatt, Albert", "van Miltenburg, Emiel", "Krahmer, Emiel"],
    title="Human evaluation of automatically generated text: Current trends and best practice guidelines",
    journal="Computer Speech \\& Language", volume="67", pages="101151", year="2021")
add("N23", "inproceedings",
    author=["Krishna, Kalpesh", "Bransom, Erin", "Kuehl, Bailey", "Iyyer, Mohit", "Dasigi, Pradeep", "Cohan, Arman",
            "Lo, Kyle"],
    title="{LongEval}: Guidelines for human evaluation of faithfulness in long-form summarization",
    booktitle="Proceedings of the 17th Conference of the European Chapter of the Association for "
              "Computational Linguistics",
    pages="1650--1669", publisher=ACL, address="Dubrovnik, Croatia", year="2023")
add("N24", "article",
    author=["Koo, Terry K.", "Li, Mae Y."],
    title="A guideline of selecting and reporting intraclass correlation coefficients for reliability research",
    journal="Journal of Chiropractic Medicine", volume="15", number="2", pages="155--163", year="2016")
add("N25", "article",
    author=["Singhal, Karan", "Azizi, Shekoofeh", "Tu, Tao", "Mahdavi, S. Sara", "Wei, Jason", "Chung, Hyung Won",
            "Scales, Nathan", "Tanwani, Ajay", "Cole-Lewis, Heather", "Pfohl, Stephen", "Payne, Perry",
            "Seneviratne, Martin", "Gamble, Paul", "Kelly, Chris", "Babiker, Abubakr", "Schärli, Nathanael",
            "Chowdhery, Aakanksha", "Mansfield, Philip", "Demner-Fushman, Dina", "Agüera y Arcas, Blaise",
            "Webster, Dale", "Corrado, Greg S.", "Matias, Yossi", "Chou, Katherine", "Gottweis, Juraj",
            "Tomasev, Nenad", "Liu, Yun", "Rajkomar, Alvin", "Barral, Joelle", "Semturs, Christopher",
            "Karthikesalingam, Alan", "Natarajan, Vivek"],
    title="Large language models encode clinical knowledge",
    journal="Nature", volume="620", number="7972", pages="172--180", year="2023")

# ------------------------------------------------------------------ O (lit-orchestration)
add("O47", "inproceedings",
    author=["Habib, Andrew", "Shinnar, Avraham", "Hirzel, Martin", "Pradel, Michael"],
    title="Finding data compatibility bugs with {JSON} subschema checking",
    booktitle="Proceedings of the 30th {ACM SIGSOFT} International Symposium on Software Testing and Analysis "
              "(ISSTA '21)",
    pages="620--632", publisher="ACM", year="2021")
add("O63", "article",
    author=["Burckhardt, Sebastian", "Gillum, Chris", "Justo, David", "Kallas, Konstantinos", "McMahon, Connor",
            "Meiklejohn, Christopher S."],
    title="Durable functions: Semantics for stateful serverless",
    journal="Proceedings of the {ACM} on Programming Languages", volume="5", number="OOPSLA",
    pages="133:1--133:27", year="2021")

# ------------------------------------------------------------------ C (lit-context)
web("C8", ["Ji, Yichao"], "Context engineering for {AI} agents: Lessons from building {Manus}",
    "https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus", "2025", "{Manus}")
web("C22", ["{Anthropic}"], "Context editing",
    "https://platform.claude.com/docs/en/build-with-claude/context-editing", "2026", "{Claude Platform} Docs")
web("C26", ["{LangChain}"], "Short-term memory",
    "https://docs.langchain.com/oss/javascript/langchain/short-term-memory", "2026", "Docs by {LangChain}")
add("C58", "inproceedings",
    author=["Erol, Mehmet Hamza", "El, Batu", "Suzgun, Mirac", "Yuksekgonul, Mert", "Zou, James"],
    title="Cost-of-pass: An economic framework for evaluating language models",
    booktitle=ICLR26, pages="34103--34127", year="2026")
add("C62", "inproceedings",
    author=["Petrov, Aleksandar", "La Malfa, Emanuele", "Torr, Philip H. S.", "Bibi, Adel"],
    title="Language model tokenizers introduce unfairness between languages",
    booktitle="Advances in Neural Information Processing Systems 36 (NeurIPS 2023)", pages="36963--36990",
    year="2023")

# ------------------------------------------------------------------ D (lit-durability)
web("D8", ["{LangChain}"], "Checkpointers", "https://docs.langchain.com/oss/python/langgraph/checkpointers", "2026",
    "Docs by {LangChain}")
web("D16", ["{Redux}"], "Style guide", "https://redux.js.org/style-guide", "2026")
arxiv("D20", "2508.07935", "{SHIELDA}: Structured handling of exceptions in {LLM}-driven agentic workflows", "2025")
add("D31", "article",
    author=["Mokhov, Andrey", "Mitchell, Neil", "Peyton Jones, Simon"],
    title="Build systems à la carte",
    journal="Proceedings of the {ACM} on Programming Languages", volume="2", number="ICFP",
    pages="79:1--79:29", year="2018")

# ------------------------------------------------------------------ H (lit-harness)
web("H9", ["Lopopolo, Ryan"], "Harness engineering: Leveraging {Codex} in an agent-first world",
    "https://openai.com/index/harness-engineering/", "2026", "{OpenAI}")
web("H13", ["{Model Context Protocol}"], "Specification (version 2025-11-25)",
    "https://modelcontextprotocol.io/specification/2025-11-25", "2025")
web("H38", ["Phillips, Cara"], "Building multi-agent systems: When and how to use them",
    "https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them", "2026",
    "{Anthropic}")
add("H44", "inproceedings",
    author=["Kapoor, Sayash", "Stroebl, Benedikt", "Kirgis, Peter", "Nadgir, Nitya", "Siegel, Zachary S.",
            "Wei, Boyi", "Xue, Tianci", "Chen, Ziru", "Chen, Felix", "Utpala, Saiteja", "Ndzomga, Franck",
            "Oruganty, Dheeraj", "Luskin, Sophie", "Liu, Kangheng", "Yu, Botao", "Arora, Amit", "Hahm, Dongyoon",
            "Trivedi, Harsh", "Sun, Huan", "Lee, Juyong", "Jin, Tengjun", "Mai, Yifan", "Zhou, Yifei",
            "Zhu, Yuxuan", "Bommasani, Rishi", "Kang, Daniel", "Song, Dawn", "Henderson, Peter", "Su, Yu",
            "Liang, Percy", "Narayanan, Arvind"],
    title="Holistic agent leaderboard: The missing infrastructure for {AI} agent evaluation",
    booktitle=ICLR26, pages="98778--98849", year="2026")
add("H45", "inproceedings",
    author=["Yao, Shunyu", "Shinn, Noah", "Razavi, Pedram", "Narasimhan, Karthik"],
    title="{τ-bench}: A benchmark for tool-agent-user interaction in real-world domains",
    booktitle=ICLR25, pages="9965--10017", year="2025")

# ------------------------------------------------------------------ V (lit-verification)
add("V4", "inproceedings",
    author=["Tyen, Gladys", "Mansoor, Hassan", "Carbune, Victor", "Chen, Peter", "Mak, Tony"],
    title="{LLMs} cannot find reasoning errors, but can correct them given the error location",
    booktitle=FACL24, pages="13894--13908", publisher=ACL, address="Bangkok, Thailand", year="2024")
add("V15", "inproceedings",
    author=["Wang, Xuezhi", "Wei, Jason", "Schuurmans, Dale", "Le, Quoc V.", "Chi, Ed H.", "Narang, Sharan",
            "Chowdhery, Aakanksha", "Zhou, Denny"],
    title="Self-consistency improves chain of thought reasoning in language models",
    booktitle=ICLR23, year="2023")
add("V24", "inproceedings",
    author=["Song, Yixiao", "Kim, Yekyung", "Iyyer, Mohit"],
    title="{VeriScore}: Evaluating the factuality of verifiable claims in long-form text generation",
    booktitle="Findings of the Association for Computational Linguistics: {EMNLP} 2024", pages="9447--9474",
    publisher=ACL, address="Miami, Florida, USA", year="2024")
add("V25", "inproceedings",
    author=["Wanner, Miriam", "Ebner, Seth", "Jiang, Zhengping", "Dredze, Mark", "Van Durme, Benjamin"],
    title="A closer look at claim decomposition",
    booktitle="Proceedings of the 13th Joint Conference on Lexical and Computational Semantics (*{SEM} 2024)",
    pages="153--175", publisher=ACL, address="Mexico City, Mexico", year="2024")
add("V39", "inproceedings",
    author=["Puduppully, Ratish", "Dong, Li", "Lapata, Mirella"],
    title="Data-to-text generation with content selection and planning",
    booktitle="Proceedings of the {AAAI} Conference on Artificial Intelligence", volume="33",
    pages="6908--6915", publisher="{AAAI} Press", year="2019")

# ------------------------------------------------------------------ write
ORDER = ["author", "title", "journal", "booktitle", "edition", "volume", "number", "series", "pages",
         "publisher", "address", "howpublished", "year", "note"]
keys = [k for k, _, _ in E]
assert len(keys) == len(set(keys)), "duplicate keys"
lines = ["% thesis.bib — 论文第一至六章与中期报告实际引用的文献（键名为规范键；别名见 aliases.json）",
         "% 由 work/gen_bib.py 生成；核对来源与处理见 bib-report.md。供学院 PKU_COE_Thesis.bst 使用。", ""]
for k, t, f in E:
    lines.append(f"@{t}{{{k},")
    for fld in ORDER:
        if fld not in f:
            continue
        v = f[fld]
        if fld == "author":
            v = " and ".join(tex(x) for x in v)
        else:
            v = tex(v)
        lines.append(f"  {fld:<12} = {{{v}}},")
    lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    lines.append("")
open(os.path.join(OUT, "thesis.bib"), "w", encoding="utf-8").write("\n".join(lines))

# aliases: proposal-final.md 第五节“文献整理”合并表，等号左侧第一项为规范键
groups = "O19=V43=H32、D11=H12、C10=H28、O63=D1、D23=V1、D24=V2、D25=V22、D26=V21、O42=D27、O40=D29、O41=D28、" \
         "D31=V51、C57=H43、C59=H46、D21=V49、V11=H35、C52=O54、C53=O56、O67=D34"
alias = {}
for g in groups.split("、"):
    ks = g.split("=")
    for a in ks[1:]:
        alias[a] = ks[0]
json.dump(alias, open(os.path.join(OUT, "aliases.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(E), "entries;", len(alias), "aliases")
