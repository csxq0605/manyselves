# 文献与设计依据

按各章首次引用顺序排列。点击题名查看原始文献或出版记录。表中注明摘要或出版记录的项目只用于对应范围。预印本使用版本号，年份按首次公开年份标注。文献中的分数保留原研究的分母，不与本文结果合并。

|序号|文献|原文位置|要点|本文使用范围|
|---:|---|---|---|---|
|1|[MetaGPT: Meta Programming for a Multi-Agent Collaborative Framework](https://arxiv.org/abs/2308.00352v7) · HONG S, ZHUGE M, CHEN J, et al. ICLR 2024|共享消息池与执行反馈示意图|按角色订阅结构化产物|区分收到约束与实现约束|
|2|[AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation](https://arxiv.org/abs/2308.08155v2) · WU Q, BANSAL G, ZHANG J, et al. arXiv 2023|Conversation programming 与 auto-reply|回复函数可调用模型、程序或人员|控制位置与职责范围分别表示|
|3|[OptiMUS-0.3: Using Large Language Models to Model and Solve Optimization Problems at Scale](https://arxiv.org/abs/2407.19633v4) · AHMADITESHNIZI A, GAO W, BRUNBORG H, et al. arXiv 2024|建模模块、错误修正及模块消融|分离参数、变量、约束和代码|说明哪些建模错误在求解前就已产生|
|4|[Signed Rescue Routing: Harm-Aware Cascades for Efficient LLM Inference](https://arxiv.org/abs/2609.07786v1) · WANG Z, LI S, SONG P, et al. arXiv 2026|算法 1、表 1、表 3|分别估计救回与退化，表 1 曲线面积 0.6811|净收益基线，原模型使用选项得分|
|5|[A Unified Approach to Routing and Cascading for LLMs](https://arxiv.org/abs/2410.10347v6) · DEKONINCK J, BAADER M, VECHEV M. arXiv 2024|定义 3 及其后的 Quality and Cost|以多个模型的组合表示选择价值|调用与选取可以分开|
|6|[LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks](https://arxiv.org/abs/2402.01817v3) · KAMBHAMPATI S, VALMEEKAM K, GUAN L, et al. arXiv 2024|LLM-Modulo 架构与可靠性论述|硬约束检查决定可保证的范围|给每项判定注明前提|
|7|[AFlow: Automating Agentic Workflow Generation](https://arxiv.org/abs/2410.10762v4) · ZHANG J, XIANG J, YU Z, et al. ICLR 2025|第 4、5 节，表 1、2|在验证集搜索，改变执行模型可改变结构排序|把离线搜索与运行开销分列|
|8|[Multi-agent Architecture Search via Agentic Supernet](https://arxiv.org/abs/2502.04180v2) · ZHANG G, NIU L, FANG J, et al. arXiv 2025|第 3 节、表 4、表 8|逐层采样及早停，取消早停增加成本|保留会按条件退出的工作流作对照|
|9|[Uno-Orchestra: Parsimonious Agent Routing via Selective Delegation](https://arxiv.org/abs/2605.05007v1) · CUI Z, XIE H, YUAN J, et al. arXiv 2026|第 6.3 节、附录 H|选择性委派与工作者身份消融|区分能力证据、身份与开销|
|10|[ProgRouter: Online Progress-Guided Orchestration for Multi-Agent LLM Workflows under Quality-Cost Tradeoffs](https://arxiv.org/abs/2608.25992v2) · LI S, ABDELMONIEM AM, WANG S. arXiv 2026|第 3.3 节|结构与语义两路估计进展|给状态依赖的工作者选择提供对照|
|11|[When Parallelism Pays Off: Cohesion-Aware Task Partitioning for Multi-Agent Coding](https://arxiv.org/abs/2606.00953v1) · YANG X, NIE L, CHANDRA E, et al. arXiv 2026|第 2 节、表 1|静态依赖图划分组，报告逐项目测试通过率与时延|区分计算关键路径、通信开销和验收范围|
|12|[Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline](https://arxiv.org/abs/2601.12307v1) · XU J, KOESDWIADY A, BEI S, et al. arXiv 2026|表 1、2|保留工具及角色步骤，改单会话执行|同模型的多个角色不能表示模型异质性|
|13|[CooperBench: Why Coding Agents Cannot be Your Teammates Yet](https://arxiv.org/abs/2601.13295v2) · KHATUA A, ZHU H, TRAN P, et al. arXiv 2026|图 4、附录表 6|同样的修改换合并方式会显著改变通过率|固定集成程序|
|14|[AsynCodeBench: Benchmarking Collaboration of Asynchronous Multi-Agent Systems in Software Engineering](https://arxiv.org/abs/2609.32662v1) · ZHANG K, XIONG Z, JIANG Z, et al. arXiv 2026|第 4 节、附录表 3、6|只读协调与限域修复分开，局部指标排序会变化|单列最终验收|
|15|[Passes Alone, Fails Together: Benchmarking Semantic Coordination in Parallel LLM-Agent Development](https://arxiv.org/abs/2609.25396v1) · XIA H, WU E, PARK Y. arXiv 2026|第 3 至 5 节、图 4、表 2|等范围验收才可识别合并新增错误|对上游记录独立复算|
|16|[MAS-ProVe: Understanding the Process Verification of Multi-Agent Systems](https://arxiv.org/abs/2602.03053v2) · VENKATARAMANI V, SHI H, KE Z, et al. arXiv 2026|表 1 与过程验证单元定义|同一辩论结构改变评分位置后收益方向可变|把评价者、评价时机与意见能否生效分开考察|
|17|[Algorithms for Solving Production-Scheduling Problems](https://doi.org/10.1287/opre.8.4.487) · GIFFLER B, THOMPSON G L. Operations Research, 1960, 8(4): 487–503|出版记录及经典方法，DOI 入口|活动排程生成|原理出处，本文初始顺序以代码为准|
|18|[Job Shop Scheduling by Simulated Annealing](https://doi.org/10.1287/opre.40.1.113) · VAN LAARHOVEN P J M, AARTS E H L, LENSTRA J K. Operations Research, 1992, 40(1): 113–125|出版记录及经典邻域，DOI 入口|关键路径相邻交换|原理出处，本文只遍历一条关键路径|
|19|[A Fast Taboo Search Algorithm for the Job Shop Problem](https://doi.org/10.1287/mnsc.42.6.797) · NOWICKI E, SMUTNICKI C. Management Science, 1996, 42(6): 797–813|出版记录及经典方法，DOI 入口|关键块与禁忌搜索|本文程序并非该专业算法的完整复现|
|20|[Guided Local Search with Shifting Bottleneck for Job Shop Scheduling](https://doi.org/10.1287/mnsc.44.2.262) · BALAS E, VAZACOPOULOS A. Management Science, 1998, 44(2): 262–275|出版记录及经典方法，DOI 入口|移动瓶颈与局部搜索|说明更强的专业算法路径|
|21|[Learning a Large Neighborhood Search Algorithm for Mixed Integer Programs](https://arxiv.org/abs/2107.10201v3) · SONNERAT N, WANG P, KTENA I, et al. arXiv 2021|第 5 节及邻域选择对照|显式包含随机邻域 RNS|不能把引入随机对照本身列为新方法|
|22|[Large Language Models as Optimizers](https://arxiv.org/abs/2309.03409v3) · YANG C, WANG X, LU Y, et al. ICLR 2024|表 3|每规模五个旅行商实例，五十节点最佳模型差距 11.0%|邻域规模与方法表现有关|
|23|[Mathematical discoveries from program search with large language models](https://doi.org/10.1038/s41586-023-06924-6) · ROMERA-PAREDES B, BAREKATAIN M, NOVIKOV A, et al. Nature, 2024, 625: 468–475|方法中程序数据库、岛及评价器|产生可重复运行的程序|区分算法开发与单步搜索|
|24|[Starjob: Dataset for LLM-Driven Job Shop Scheduling](https://arxiv.org/abs/2503.01877v2) · ABGARYAN H, CAZENAVE T, HARUTYUNYAN A. arXiv 2025|数据构造与训练实验|作业车间排程的监督数据|区分直接输出排程与提出动作|
|25|[NS4S: Neighborhood Search for Scheduling Problems via Large Language Models](https://www.ijcai.org/proceedings/2025/0966.pdf) · ZHANG J, LUO C, SU Z, et al. IJCAI 2025, 8687–8695|表 1|10.46% 与 1.35% 对应 RASCL 和 NS4S 的 GPT-4 版本|完整算法间差距不等于单因素作用|
|26|[Agent-written heuristics versus commercial solvers on unsolved job-shop benchmark instances](https://arxiv.org/abs/2611.17682v1) · ALBRECHT A, FRAZZON EM, COELHO LC, et al. arXiv 2026|实例与执行预算、独立检查器|智能体编写专用程序并在多实例上运行|不能把模型逐步选择等同于生成搜索器|
|27|[Generate and Select: Bayesian Optimization over LLM-Proposed Candidates](https://openreview.net/forum?id=ZrnjVnKpMe) · SHARMA S, FRAZIER P I, ASTUDILLO R. NeurIPS 2026 Workshop on MLxOR, abstract|OpenReview 所列 MLxOR 工作坊摘要|候选池质量和池内选择损失分开|限于摘要，不判断是否设置随机对照|
|28|[Beyond Objective Equivalence: Constraint Injection for LLM-Based Optimization Modeling on Vehicle Routing Problems](https://arxiv.org/abs/2606.04816v2) · LUO X, HE C, GENG D, et al. arXiv 2026|图 1、约束注入方法|用可行解检出多加的约束，用违反单项的解检出遗漏|说明目标值一致的局限|
|29|[ORSMT: Unleashing the Potential of Satisfiability Modulo Theories for Semantic Verification and Repair in LLM-Based Optimization](https://arxiv.org/abs/2610.29145v1) · ZHANG R, ZHOU C, LIN J, et al. arXiv 2026|主实验、表 7、附录表 23|18,204 个位置与 1,905 个已反驳子样本|与本文独立重算声明的口径分开|
|30|[Label-Free Certification of LLM-Generated Optimization Models: Agreement Across Model Families and Data Verification](https://arxiv.org/abs/2608.15565v8) · LIAN JJ, CHEN H, QIN H, et al. arXiv 2026|表 1、表 4|三模型族一致后再核验共同输入，覆盖率与精确率反向变化|拒答必须保留在分母中|
|31|[What Do CAE Simulation Agents Really Need Beyond a Generic Harness?](https://arxiv.org/abs/2609.03718v1) · SHI J, ZHANG T. arXiv 2026|表 1 及表注|通用配置对照原专用系统的已报告数字|避免把不同模型和工具造成的差距归于分工|
|32|[RouteLLM: Learning to Route LLMs with Preference Data](https://arxiv.org/abs/2406.18665v4) · ONG I, ALMAHAIRI A, WU V, et al. ICLR 2025|偏好数据、路由器方法|调用前按需求选择模型|只见题面时的路由范式|
|33|[FrugalGPT: How to Use Large Language Models While Reducing Cost and Improving Performance](https://arxiv.org/abs/2305.05176v1) · CHEN L, ZAHARIA M, ZOU J. arXiv 2023|LLM cascade 的定义与学习|已取得回答后决定是否继续|调用后可以增加可见状态|
|34|[When Is It Worth Asking the Large Model? Value-of-Information Routing for LLM Cascades](https://arxiv.org/abs/2612.21516v1) · SUBRAMANIAN K, KRISHNAN D, BANERJEE D, et al. arXiv 2026|探测动作与信息价值推导|以大模型评估小模型回答再作是否升级的判断|为额外检查的价值提供已有依据|
|35|[SWE-Router: Routing in Multi-turn Agentic Software Engineering Tasks](https://arxiv.org/abs/2607.00053v1) · SON S, YOON S, TANG J, et al. arXiv 2026|第 3 节、附录表 2|付费探索与重启，跨数据集方向相反|固定起点与交接内容|
|36|[CoordRoute: Coordinated Multi-Model Routing for Maximum Compute-Budget Utility](https://arxiv.org/abs/2611.34161v1) · HUANGFU B, DU B, CHEN C. arXiv 2026|总预算、相对需求预测与未来请求|用近期收益估计未来预算价值|本研究只处理已知批次|
|37|[CGES: Confidence-Guided Early Stopping for Efficient and Accurate Self-Consistency](https://arxiv.org/abs/2511.02603v2) · AGHAZADEH E, GHASEMI A, BEYHAGHI H, et al. arXiv 2025|表 1、备注 3.6|置信早停，缺少正确候选时有局限|概率表现与逐题身份一致分开|
|38|[MARS: Margin-Adversarial Risk-controlled Stopping for Parallel LLM Test-time Scaling](https://arxiv.org/abs/2606.12935v1) · CHEN W, LI P, LIU M, et al. arXiv 2026|停止规则与轨迹改变概率|检查点上估计可能的票数变动|几率风险与全补全判定分开|
|39|[ATEST: Adaptive Resource-Aware Test-Time Scaling for LLM Inference](https://arxiv.org/abs/2610.25519v1) · KASHANIYAN M, JANNESARI A. arXiv 2026|公式 3、4 和 9，算法 1|估计当前相对多数答案到采样上限时仍领先的概率，结合边际能耗停止|与保留具体实现及其复核义务的精确判定比较|
|40|[Determining Possible and Necessary Winners under Common Voting Rules Given Partial Orders](https://arxiv.org/abs/1401.3876v1) · XIA L, CONITZER V. Journal of Artificial Intelligence Research, 2011, 41: 25–67|部分序、可能赢家及必然赢家定义|考察相容偏好的不同补全|本研究还要考虑资格和未知签名|
|41|[Approximation Algorithms for Stochastic Boolean Function Evaluation and Stochastic Submodular Set Cover](https://arxiv.org/abs/1303.0726v2) · DESHPANDE A, HELLERSTEIN L, KLETENIK D. arXiv 2013|第 1 节问题定义|以揭示输入的代价求得函数值|执行开销建模的理论先例|
|42|[Adaptivity Gaps for the Stochastic Boolean Function Evaluation Problem](https://arxiv.org/abs/2208.03810v1) · HELLERSTEIN L, KLETENIK D, LIU N, et al. arXiv 2022|适应性与非适应性次序定义|次序可依赖此前观测|比较最优训练固定次序|
|43|[Learning-Augmented Query Policies](https://arxiv.org/abs/2011.07385v2) · ERLEBACH T, DE LIMA M S, MEGOW N, et al. arXiv 2020|第 2 节问题定义及必要查询|求各集合中最小的元素时可以不求其精确值|说明交付内容会改变必须执行的查询|
|44|[Set Selection under Explorable Stochastic Uncertainty via Covering Techniques](https://arxiv.org/abs/2211.01097v2) · MEGOW N, SCHLÖTER J. arXiv 2022|第 1.1 节及图 3|求最小集合总值，要求获选集合上下界相等且其余下界不低于该值|与共享同一后继的动作、禁忌及回退并列比较|
|45|[Cost-Optimal Decision Diagrams for Stochastic Boolean Function Evaluation](https://arxiv.org/abs/2606.24672v1) · ZONG X, LEHTONEN T, RINTANEN J. arXiv 2026|第 3、5 节及算法 1|对变量有不同成本和条件概率的布尔公式，搜索并缓存最优求值次序|区分可观测部分状态、终止条件和调度目标|
|46|[Complexity of Terminating Preference Elicitation](https://arxiv.org/abs/0903.1137v1) · WALSH T. arXiv 2009|定理 1 和 2|加权淘汰赛下询问完整偏好与局部偏好的终止判别复杂度不同|说明信息粒度和补全规则影响判定方法|
|47|[Quickly Determining Who Won an Election](https://arxiv.org/abs/2401.10476v1) · HELLERSTEIN L, LIU N, SCHEWIOR K. arXiv 2024|问题定义、算法 1 和 2、定理 1 和 3|独立选票按已知分布给出，绝对多数与相对多数分别给出 4 和 8 的期望代价近似因子|对照固定候选和由可见产物形成的组|
|48|[The Larger the Better? Improved LLM Code-Generation via Budget Reallocation](https://arxiv.org/abs/2404.00725v2) · HASSID M, REMEZ T, GEHRING J, et al. COLM 2024|式 1 至 3、表 1、选择实验|分开按算力和时间衡量多采样|候选可达上界与实际选择不同|
|49|[CodeT: Code Generation with Generated Tests](https://arxiv.org/abs/2207.10397v2) · CHEN B, ZHANG F, NGUYEN A, et al. ICLR 2023|程序测试对与一致性选择|执行生成测试，选择候选|检查生成测试本身的依据|
|50|[VerilogEval: Evaluating Large Language Models for Verilog Code Generation](https://arxiv.org/abs/2309.07544v2) · LIU M, PINCKNEY N, KHAILANY B, et al. arXiv 2023|数据集构造和仿真判定|156 项 HDLBits 问题|硬件输出的独立验收|
|51|[Revisiting VerilogEval: A Year of Improvements in Large-Language Models for Hardware Code Generation](https://arxiv.org/abs/2408.11053v2) · PINCKNEY N, BATTEN C, LIU M, et al. arXiv 2024|任务设置与提示设计|将补全扩展至从完整规格生成设计|本文使用固定仓库版本的规格任务|
|52|[VRank: Enhancing Verilog Code Generation from Large Language Models via Self-Consistency](https://arxiv.org/abs/2502.00028v1) · ZHAO Z, QIU R, LIN I, et al. arXiv 2025|表 III|57.4% 到 66.6% 相差 9.2 个百分点，67.8% 另属 CoT|不混用提示列|
|53|[Execution-Anchored Hallucination Calibration Reranking for Verilog Code Generation](https://arxiv.org/abs/2608.22938v1) · YANG G, HU X, CHEN X, et al. arXiv 2026|执行通道与推理通道|在执行行为组中融合推理判断|区分组获选与具体实现获选|
|54|[S*: Test Time Scaling for Code Generation](https://arxiv.org/abs/2502.14382v1) · LI D, CAO S, CAO C, et al. arXiv 2025|区别输入与成对比较|执行能区分两个程序的输入后再判断|定位分歧已有直接先例|
|55|[Code Generation by Differential Test Time Scaling](https://arxiv.org/abs/2605.20473v1) · HE Y, WANG E, WANG J, et al. arXiv 2026|覆盖引导的输入生成与行为聚类|不依赖现成测试生成区分信息|比较程序行为中心与语义判断|
|56|[Teaching Large Language Models to Self-Debug](https://arxiv.org/abs/2304.05128v2) · CHEN X, LIN M, SCHÄRLI N, et al. arXiv 2023|表 2b、表 3a|单测、解释与轨迹的增量不同|同一反馈下检验原作者修订|
|57|[HDLFORGE: A Two-Stage Multi-Agent Framework for Efficient Verilog Code Generation with Adaptive Model Escalation](https://arxiv.org/abs/2603.04646v1) · ABDOLLAHI A, SHOKOUFA S, ASHRAFI N, et al. arXiv 2026|第 2 节、控制器与微测试|用检查分数决定升级，保留反例|与复核和确定性选择拆开|
|58|[When to Test, Repair, or Regenerate: Decision-Guided Efficient RTL Generation](https://arxiv.org/abs/2611.28667v1) · PAN F, ZHENG S, XIAO P, et al. arXiv 2026|图 3、算法 1、表 III|评分控制测试、修订与重做，按类别诊断，官方测试只用于事后评价|与保持既定交付的调度区分，独立设置重生成与无提示修订|
|59|[ChipArc: Auditable Multi-Agent RTL Generation, Repair and Optimization with Verifier-Gated Memory](https://arxiv.org/abs/2611.37679v2) · WANG K, STOFFELEN B, LOPEZ DE ABERASTURI GOMEZ A, et al. arXiv 2026|第 III-A、IV 节、表 II|程序按官方验证器的分级指标严格改进时采纳|指出采用原生验收和只能看局部事实两种信息制度|
|60|[What Do RTL Repair Benchmarks Actually Measure?](https://arxiv.org/abs/2610.28595v1) · ZHU Y E, RANAWAT R. arXiv 2026|表 1、表 2|起始计分周期影响规格增益方向，274 个挖掘样例有仅规格对照|报告复位、采样周期和候选保留分母，区分修订与重做|
|61|[Decentralized Multi-Agent Systems with Shared Context](https://arxiv.org/abs/2606.10662v3) · MAO Y, GU J, CHAUHAN A, et al. arXiv 2026|表 2、第 3.5 节与第 6 节|共享可缩短时间同时增加每题费用|按共同交付单位记账|
|62|[Efficient Memory Management for Large Language Model Serving with PagedAttention](https://arxiv.org/abs/2309.06180v1) · KWON W, LI Z, ZHUANG S, et al. arXiv 2023|块管理与共享序列|按块共享键值缓存|区分逻辑令牌和引擎开销|
|63|[SGLang: Efficient Execution of Structured Language Model Programs](https://arxiv.org/abs/2312.07104v2) · ZHENG L, YIN L, XIE Z, et al. arXiv 2023|RadixAttention 及前缀调度|共享开头使前缀复用成为可能|记录实际命中|
|64|[CacheBlend: Fast Large Language Model Serving for RAG with Cached Knowledge Fusion](https://arxiv.org/abs/2405.16444v3) · YAO J, LI H, LIU Y, et al. arXiv 2024|图 1 及选择性重算|非前缀缓存会缺失上下文交互|相同文本不足以断言等价|
|65|[Build systems à la carte](https://doi.org/10.1145/3236774) · MOKHOV A, MITCHELL N, PEYTON JONES S. Proceedings of the ACM on Programming Languages, 2018, 2(ICFP): 1–29|图 2、3 及任务与重建策略的区分|输出不变可阻止后续重建|区分已有计算复用和独立重采样|
|66|[Serverless Workflows with Durable Functions and Netherite](https://arxiv.org/abs/2103.00033v1) · BURCKHARDT S, GILLUM C, JUSTO D, et al. arXiv 2021|第 2.1 节、图 5|以事件历史复原编排，非确定性操作封装在活动中|说明恢复已是运行时基本技术|
|67|[SagaLLM: Context Management, Validation, and Transaction Guarantees for Multi-Agent LLM Planning](https://arxiv.org/abs/2503.11951v3) · CHANG E Y, GENG L. arXiv 2025|第 3.1、3.2 节及表 1|依赖图、补偿与可见全局记录的独立验证|区分补偿外部操作与保留未采纳版本|
|68|[Call-Level Revision Contracts for LLM-Authored Workflows](https://arxiv.org/abs/2611.06967v1) · JIANG C, PAN B, WU P. arXiv 2026|第 III-D、IV 节及表 IX|调用位置、分支及出现序号标识调用，26 个脚本中 22 个通过重放检查|区分修改程序后的已提交调用复用与事前省去可选意见|
|69|[BEGIN AI TRANSACTION: Semantic Isolation for Durable AI Workflows](https://arxiv.org/abs/2608.05412v1) · MOZAFARI B. arXiv 2026|第 2、3 节|资源稳定性、跨资源兼容与后继继承|指出按提示和文件摘要识别同一计算的前提|
