"""What the model hands in: loss items for a system or the residual, specs, site questions and judgments.

The analyst proposes the loss items: each adopts some of the program's
differences or brings a reference spec, and says how it was found, what the
thinking was and which causes are possible (at least one that is not a loss).
The program computes every item over the whole period and screens it.  The
model never writes an amount: numbers in its text are read back against the
program's and flagged when they match none.  Every field it fills is an
opinion; the screening never reads one, with one narrow exception: for a
step in a meter's own hours (L7), the model's view that the step is a
seasonal or planned change moves the row from valid to pending (S14) when
the program's own fact agrees (the rise keeps out of the hours the plant
stands still), and the valid rows on that meter mostly made of the same
change follow it (S15).  Never to invalid, never off the ledger.

The judging is per event (2026-11-28): the program groups the rows that
share their energy on one meter (P13) into candidate events, and the model
hands in one card per event (``EventJudgment``), writing each thing once:
how each row relates to the event and which row carries its amount (KB
4.7.1), one sentence (KB 6.5), the thinking, the causes with their evidence
level (KB 5.4), the grading (``Grade``: one of EveryMe 0.5's mechanism
states, the knowledge base's loss item with its necessary evidence one by one
and the competing explanations, KB steps 4 and 5), a suggested choice, the
one point the person has to decide, whom to ask first (KB 5.6.1), the
measures and a priority.  Several independent things in one candidate event
are split into several cards.  On a single window of the feature lens (L8)
the row also says what the window shows and what it lacks beyond it
(``SegmentScope``).  After every event, the model drafts what the person
should look at first (``AttentionSubmission``).  The program checks that
everything is complete and its citations exist; all of it is a suggestion:
the person decides validity, importance and what is kept.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .preparation import Role
from .probes import TestRequest
from .specs import Basis, Spec


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SiteQuestion(_Strict):
    question: str = Field(min_length=1, description="能直接去现场问的话")
    ask_role: Role = Field(description="问谁：roles 里的键")
    objects: list[str] = Field(default_factory=list, description="涉及的表、机台或设备")
    settles: list[str] = Field(default_factory=list, description="问清后能定的触发、规格、候选或原因编号")


class Cause(_Strict):
    id: str = Field(pattern=r"^C\d{1,2}$", description="C1、C2…，本项（或本候选）内编号")
    cause: str = Field(min_length=1, description="候选原因（含非损耗的解释）")
    kind: Literal["loss", "necessary", "data", "external"] = Field(description="loss 浪费；necessary 必要服务或工艺需要；data 数据问题；external 外部驱动")
    basis: list[Basis] = Field(default_factory=list, description="出处；问卷要照抄原话（quote），你的理解另写（reading）")
    test: TestRequest | None = Field(default=None, description="程序能跑的检验（从 test_types 里选），没有就不写")
    status: Literal["open", "kept", "dropped"] = Field(
        default="open",
        description="提项时写 open；判断时：kept 保留要有一条结果为“是”的检验（非损耗的解释也可以是已核实问卷行的原话），dropped 检验为“否”放弃，其余写 open 未定",
    )


ITEM_ID = r"^[A-Za-z][A-Za-z0-9_]{0,19}$"


class ItemProposal(_Strict):
    """One loss item the analyst proposes; the program computes it over the whole period."""

    id: str = Field(pattern=ITEM_ID, description="本次提交里的编号，如 I1；程序会加上系统或轮次的前缀")
    title: str = Field(min_length=1, max_length=120, description="一句话：哪块表、什么时候、比什么多用了电")
    differences: list[str] = Field(default_factory=list, description="采用的程序差额编号（differences 里的 id），可以几条；采用后这一行的数就是这条差额的全期数")
    spec: str | None = Field(default=None, description="或者（也可以同时）：本次 specs 里一条参照规格的编号，程序按它在全期回算")
    finding: str = Field(min_length=1, description="寻找方式：从哪条差额、哪种比较、哪条问卷或领域常识看出来的，参照是什么")
    reasoning: str = Field(min_length=1, description="思考过程：为什么像损耗；还查了什么，排除了什么")
    causes: list[Cause] = Field(min_length=1, description="候选原因，至少一条不是损耗（necessary、data 或 external）")
    missing_info: str = Field(default="", description="还缺什么资料才能定")
    related: list[str] = Field(default_factory=list, description="相关项的编号（本次提交里的，或已有项的完整编号）")


class SetAside(_Strict):
    """Why a difference is not part of any item: an opinion; a large one stays a row, a small one does not become one."""

    difference: str = Field(description="程序差额编号；没有项采用的够大差额（不低于定位线 P36），程序照样让它自成一行、最多待定，这条理由作为意见列在旁边；低于 P36 的不成行，连同理由列在选择表的小差额页给人看")
    reason: Literal["necessary", "external", "data", "not_comparable", "cannot_tell"] = Field(
        description="necessary 必要服务或工艺需要；external 外部驱动（天气、作息、别的系统）；data 数据或口径问题；not_comparable 参照不可比；cannot_tell 看不出"
    )
    note: str = Field(min_length=1, description="依据是什么")


class TriggerAnswer(_Strict):
    trigger: str = Field(description="触发编号（triggers 里的 id）")
    disposition: Literal["necessary_service", "possible_waste", "comparable_group", "driver", "needs_data", "not_a_problem"] = Field(
        description="necessary_service 必要服务；possible_waste 可能浪费（提一个项）；comparable_group 能比（交可比分组规格）；"
        "driver 别的东西在推动（交驱动假设或剩余解释）；needs_data 要补资料（写现场问题或 request）；not_a_problem 数据看不出问题（写理由）"
    )
    items: list[str] = Field(default_factory=list, description="possible_waste：对应的项编号（本次提交里的）")
    specs: list[str] = Field(default_factory=list, description="这条处置对应的规格编号（本次提交里的）")
    note: str = Field(min_length=1, description="为什么这样处置，依据是什么")


class Mechanism(_Strict):
    """One mechanism the domain or the survey suggests for this system, and what came of it."""

    mechanism: str = Field(min_length=1, description="机理：这部分电是怎么用掉的（设备在什么状态下、为什么在用电）")
    objects: list[str] = Field(default_factory=list, description="涉及的表")
    outcome: Literal["item", "no_evidence", "not_applicable", "site_question"] = Field(
        description="item 提了项（写 items）；no_evidence 数据里没看到；not_applicable 本系统不适用；site_question 数据看不了，转现场问题"
    )
    items: list[str] = Field(default_factory=list, description="item：项编号（本次提交里的）")
    basis: list[Basis] = Field(default_factory=list)
    note: str = Field(min_length=1)


class LookSubmission(_Strict):
    """S2: the loss items of one system, and why each difference left out is left out."""

    key: str = Field(description="说明包的 key，原样填")
    items: list[ItemProposal] = Field(default_factory=list, description="提出的损耗项")
    set_aside: list[SetAside] = Field(default_factory=list, description="differences 里没被任何项采用的差额，每条写为什么暂不立项（只是意见：够大的照样成行、最多待定）")
    triggers: list[TriggerAnswer] = Field(default_factory=list, description="triggers 里每个触发各一条")
    mechanisms: list[Mechanism] = Field(default_factory=list, description="领域先验和问卷检查：本系统该看的机理，每条写结果")
    specs: list[Spec] = Field(default_factory=list)
    site_questions: list[SiteQuestion] = Field(default_factory=list)
    note: str = ""


class ItemPlan(_Strict):
    """One item of a look's plan: what it adopts, written out in a request of its own (2026-11-29)."""

    id: str = Field(pattern=ITEM_ID, description="本次的项编号，如 I1")
    title: str = Field(min_length=1, max_length=120, description="一句话：哪块表、什么时候、比什么多用了电")
    differences: list[str] = Field(default_factory=list, description="采用的程序差额编号")
    spec: str | None = Field(default=None, description="或者：本次 specs 里一条参照规格的编号")
    about: str = Field(min_length=1, description="写这一项时要用的：同机制和哪几块表比过、主要现象、倾向的原因和不是损耗的解释、要跑的检验；一两句")


class LookPlan(_Strict):
    """S2 read once: every item's structure, the set-asides, the triggers, the mechanisms and the specs.

    The items' finding, reasoning and causes are then written a few items per request, each forked from this
    reading (the 946b4f3 run: one request of 5.4 minutes for 生产工艺, more than half of it the items' text; tokens
    come out at about 108 a second whatever the input, so a long answer is a long wait).
    """

    __contract__ = "look-plan"

    key: str = Field(description="说明包的 key，原样填")
    items: list[ItemPlan] = Field(default_factory=list, description="打算提的损耗项：编号、标题、采用的差额或规格、一两句写什么")
    set_aside: list[SetAside] = Field(default_factory=list, description="differences 里没被任何项采用的差额，每条写为什么暂不立项（只是意见：够大的照样成行、最多待定）")
    triggers: list[TriggerAnswer] = Field(default_factory=list, description="triggers 里每个触发各一条")
    mechanisms: list[Mechanism] = Field(default_factory=list, description="领域先验和问卷检查：本系统该看的机理，每条写结果")
    specs: list[Spec] = Field(default_factory=list)
    site_questions: list[SiteQuestion] = Field(default_factory=list)
    note: str = ""


class ItemsSubmission(_Strict):
    """A few items of a look's plan written out in full, in a conversation forked from the reading."""

    __contract__ = "look-items"

    key: str = Field(description="说明包的 key，原样填")
    items: list[ItemProposal] = Field(default_factory=list, description="只写这次请求列出的项，编号、标题、差额和规格照计划")


class SliceAnswer(_Strict):
    slice: str = Field(description="剩余片编号（slices 里的 id）")
    disposition: Literal["explained", "new_item", "cannot_tell", "needs_data"] = Field(
        description="explained 交剩余解释规格；new_item 提一个项（像浪费）；cannot_tell 看不出；needs_data 要补资料"
    )
    items: list[str] = Field(default_factory=list, description="new_item：项编号（本次提交里的）")
    specs: list[str] = Field(default_factory=list)
    note: str = Field(min_length=1)


class ResidualSubmission(_Strict):
    """S4: one round over the largest unexplained pieces."""

    __contract__ = "residual-submission"

    key: str
    slices: list[SliceAnswer] = Field(default_factory=list, description="slices 里每片各一条")
    items: list[ItemProposal] = Field(default_factory=list)
    specs: list[Spec] = Field(default_factory=list)
    site_questions: list[SiteQuestion] = Field(default_factory=list)
    note: str = ""


class Measure(_Strict):
    type: Literal["management", "operation", "control", "repair", "retrofit"] = Field(
        description="management 管理；operation 运行调整；control 控制改造；repair 检修；retrofit 改造。原因没确认时只给前两类，"
        "检修、改造要写 depends_on，且所依的原因检验是支持"
    )
    action: str = Field(min_length=1)
    owner_role: Role
    depends_on: list[str] = Field(default_factory=list, description="依赖的原因编号")


STEP_CAUSES = {
    "seasonal": "季节性开机或停机（采暖、制冷，或随气温变化的工艺负荷）",
    "planned": "计划性变化（排班、设备增减、新投用）",
    "waste_like": "像浪费（忘关、泄漏、设定变了）",
    "cannot_tell": "看不出",
}


class StepChange(_Strict):
    """Only for a row of the step lens (L7): what the step up most likely is."""

    cause: Literal["seasonal", "planned", "waste_like", "cannot_tell"] = Field(
        description="seasonal 季节性开机或停机（采暖、制冷，或随气温变化的工艺负荷）；planned 计划性变化（排班、设备增减、新投用）；waste_like 像浪费（忘关、泄漏、设定变了）；cannot_tell 看不出"
    )
    date: str = Field(description="这一行的台阶日期，照抄 details.date（YYYY-MM-DD）")
    meter_basis: str = Field(min_length=1, description="这块表的表名或分组，照抄 judge 里这一行的 meter_name 或 meter_group（也可以写表编号）")
    reason: str = Field(
        min_length=1,
        description="依据：季节性要说按哪个地区（时区、问卷里的地点）和台阶日期判断是采暖或制冷季、这块表为什么是这类负荷；计划性要说是什么变化、出处；可以引用 details 里的作息（schedule）、回落（revert）、同期（together）",
    )
    basis: list[Basis] = Field(default_factory=list, description="问卷等出处；问卷写行编号、照抄原话（quote），已确认的问卷答复优先")


# The mechanism states of EveryMe 0.5 (prompts/diagnostic_formal/investigator.md:20), the model's grading of a row.
# 未检查 is the program's: a row nobody judged (its segment failed, or it has no excess).
GRADE_STATES = {
    "no_anomaly": "未见异常",
    "suspected": "疑似",
    "supported": "支持",
    "not_applicable": "不适用",
    "missing_conditions": "缺条件",
    "not_checked": "未检查",
}
OUTSIDE_KB = "库外机制"
COMPETING_KINDS = {
    "weather": "天气",
    "service_demand": "实际服务需求",
    "control": "控制",
    "metering": "计量",
    "production": "生产或产品",
    "schedule": "作息或计划",
    "other": "其他",
}


class EvidenceCheck(_Strict):
    """One necessary piece of evidence of the anchored loss item (KB step 4), and whether this row has it."""

    item: str = Field(min_length=1, description="必要证据的一条：机制锚是 kb 里的一项时，照抄那一项 evidence_items 里的原文，每条一条；库外机制写你认为这个机制必要的证据")
    status: Literal["present", "missing", "not_applicable"] = Field(description="present 有；missing 缺；not_applicable 这一行用不上")
    cites: list[str] = Field(
        default_factory=list,
        description="present 要引出处：行或差额编号、本行原因的检验（T:原因编号，如 T:C1）、取数或检验的回执编号（R1、R2…）、问卷行编号；没执行或失败的回执不算",
    )
    note: str = Field(min_length=1, description="present 写凭什么算有；missing 写缺什么、找谁补；not_applicable 写为什么用不上")


class Competing(_Strict):
    """One competing explanation (KB step 5, 5.5) and what became of it on this row."""

    explanation: str = Field(min_length=1, description="竞争解释：kb_competing 里对应现象“必须保留的竞争解释”、这一项 pitfalls 里的常见误判，或别的；不要为凑数写和现场无关的")
    kind: Literal["weather", "service_demand", "control", "metering", "production", "schedule", "other"] = Field(
        description="weather 天气；service_demand 实际服务需求；control 控制；metering 计量；production 生产或产品；schedule 作息或计划；other 其他"
    )
    status: Literal["excluded", "retained", "not_applicable"] = Field(description="excluded 已排除；retained 保留（排除不了）；not_applicable 这一行不可能适用")
    how: str = Field(min_length=1, description="excluded 凭什么排除；retained 为什么排除不了；not_applicable 为什么不可能适用")
    cites: list[str] = Field(default_factory=list, description="出处，写法同 necessary_evidence 的 cites")
    minimal_evidence: str = Field(default="", description="retained 必写：最小补证，一项只解除一个判断障碍（kb_competing 的“最小鉴别记录或试验”、知识库 5.6）")


class SegmentScope(_Strict):
    """Only for a single window of the feature lens (L8: a step or a plateau): what it shows and what it lacks beyond it."""

    supports: str = Field(min_length=1, description="这段观测支持什么：只到这块表、这段时间、这个幅度")
    extrapolation_missing: str = Field(min_length=1, description="外推到这段以外（别的季节、全年、别的产品或工况）缺什么")


class Grade(_Strict):
    """The model's grading of a row: a suggestion beside the program's facts; the person decides."""

    state: Literal["no_anomaly", "suspected", "supported", "not_applicable", "missing_conditions"] = Field(
        description="机制状态（EveryMe 0.5 六态，未检查由程序写）：no_anomaly 未见异常（偏差在正常波动内或参照没有鉴别力）；suspected 疑似（现象成立、机制只有部分支持）；"
        "supported 支持（必要证据齐、竞争解释逐条排除、有和随机对照比过的检验支持、有已核实问卷原话）；not_applicable 不适用（必要服务或外部驱动有依据，或损耗原因被检验否定）；"
        "missing_conditions 缺条件（关键记录缺失、判断不了，写最小补证）"
    )
    anchor: str = Field(min_length=1, description="机制锚：kb 里损耗项的 id（如 LOSS-IDLE、NECESSARY、MEASUREMENT_ISSUE），没有对应的写“库外机制”")
    necessary_evidence: list[EvidenceCheck] = Field(default_factory=list, description="机制锚那一项的必要证据，逐条：有、缺或用不上")
    competing: list[Competing] = Field(default_factory=list, description="竞争解释，逐条：已排除、保留或不适用")
    confidence: str = Field(min_length=1, description="置信（知识库 6.2.3）：理由、最弱的证据环节、主要遗漏；不写概率")
    cites: list[str] = Field(default_factory=list, description="分级本身引的出处（回执、检验、行），写法同上")


# KB 4.7.1: every row of an event declares its relation to the event; one row carries the event's amount.
RELATIONS = {
    "carrier": "金额载体（本件的电量按这一行算）",
    "alternative": "同一事实的替代解释或口径（换一种参照看同一批电）",
    "evidence": "同一事件的不同证据",
    "part": "父子分解（本行是载体的一部分，或包含载体）",
    "parallel": "并行但互斥样本",
    "joint": "联合情景",
}
# KB 5.4: the evidence level of each claim.
EVIDENCE_LEVELS = {
    "direct": "数据直接证明",
    "field_supported": "数据推断且现场证据支持",
    "hypothesis": "假设待验证",
}
# The three choices a person makes (2026-11-09); the model suggests one (2026-11-28 12:40), the person decides.
SUGGESTIONS = {"keep": "保留", "needs_data": "需补资料", "drop": "不保留"}
PRIORITIES = {"high": "高", "medium": "中", "low": "低"}


class RowRole(_Strict):
    """One row of the event: how it relates to the event (KB 4.7.1), and the row's own views."""

    row: str = Field(description="行编号（judge 里的 id）；本件的每一行各写一条")
    relation: Literal["carrier", "alternative", "evidence", "part", "parallel", "joint"] = Field(
        description="和本件的关系（知识库 4.7.1）：carrier 金额载体（每张卡恰好一行）；alternative 同一事实的替代解释或口径；evidence 同一事件的不同证据；"
        "part 父子分解；parallel 并行但互斥样本；joint 联合情景。和本件是两件独立的事，就拆成另一张卡（event 写同一个编号）"
    )
    reference_choice: str = Field(description="这一行 levels 里你认为合适的那一档的 label；都不合适写 other")
    reference_reason: str = Field(min_length=1, description="理由只谈可比性：是不是同一场景、同一产品，有没有特殊情况")
    step_change: StepChange | None = Field(
        default=None,
        description="只给本表前后台阶（L7）的行写，别的行不写：这个台阶像什么。开机本身不算损耗，开机后用量是否偏多要另找参照；季节性或计划性、而且程序的作息事实是避开全厂停的时段时，这一行筛为待定（S14），同一块表上和它大半重叠的有效行跟着待定（S15），都不扣电量",
    )
    scope: SegmentScope | None = Field(
        default=None,
        description="只给特征视角（L8）的单段台阶和平台期写：这段观测支持什么、外推缺什么（这类行不因只在一半数据期出现而待定）",
    )
    note: str = ""


class EventCause(Cause):
    """A cause of the event, checked on one of its rows (the carrier when ``row`` is empty)."""

    row: str | None = Field(default=None, description="这条原因在哪一行上检验（沿用那一行所属项的原因编号）；不写就是载体行")
    level: Literal["direct", "field_supported", "hypothesis"] = Field(
        default="hypothesis",
        description="证据等级（知识库 5.4）：direct 数据直接证明（已核边界内的记录、窗口电量、同口径数值差异）；field_supported 数据推断且现场证据支持（要有已核实问卷行的原话）；hypothesis 假设待验证（关联、形态、残差、访谈线索）",
    )
    against: str = Field(default="", description="反对或限制这条原因的证据（没有就不写）")


class EventJudgment(_Strict):
    """One event card: every thing written once; the person decides on the event (2026-11-28)."""

    event: str = Field(description="程序给的事件编号（events 里的 id）；一件里其实是几件独立的事时拆成几张卡，event 写同一个编号，程序加后缀")
    title: str = Field(min_length=1, max_length=60, description="事件名：哪块表、什么时候、什么现象，一句短语")
    rows: list[RowRole] = Field(min_length=1, description="本卡的行，每行一条；同一编号的几张卡合起来，events 里这一件的每一行恰好出现一次")
    sentence: str = Field(
        min_length=1,
        description="一句话结论（知识库 6.5 句式，不夹电量、金额和行动承诺）：在【对象、窗口】内，【哪些事实】成立；【机制】获得【等级与支持程度】；【主要反证及未决项】仍限制【外推或可消除性】",
    )
    thinking: str = Field(min_length=1, description="思考过程：看了程序的哪些数、取了什么数、为什么这样判断，还有什么没想通")
    causes: list[EventCause] = Field(default_factory=list)
    grade: Grade = Field(description="分级建议（按载体行和本件的证据写；程序核对写全了没有，人决定）")
    suggestion: Literal["keep", "needs_data", "drop"] = Field(description="建议的取舍（人定，不预填）：keep 保留；needs_data 需补资料；drop 不保留")
    suggestion_reason: str = Field(min_length=1, description="为什么这样建议：最强和最弱的证据各是什么")
    attention: str = Field(min_length=1, description="要人定的一点：人看这件时最该拿主意的那一个问题（参照、载体、是不是同一件事、问谁）")
    site_questions: list[SiteQuestion] = Field(default_factory=list, description="先问谁什么（知识库 5.6.1：一题只解除一个判断障碍）")
    measures: list[Measure] = Field(default_factory=list, description="措施建议（待人定）")
    priority: Literal["high", "medium", "low"] = Field(description="优先级建议（业务优先级由人填）：high 高；medium 中；low 低")
    priority_reason: str = Field(min_length=1, description="为什么是这个优先级")
    related: list[str] = Field(default_factory=list, description="相关的编号（同因、互斥、同一个问题能一起问清的）：事件、行、项，也可以是问卷行、口径推断、触发，写法同 grade 的 cites")
    note: str = ""


class JudgmentSubmission(_Strict):
    __contract__ = "judgment-submission"
    key: str
    events: list[EventJudgment] = Field(default_factory=list, description="events 里每件至少一张卡")


class CardPlan(_Strict):
    carrier: str = Field(description="这张卡的金额载体行")
    rows: dict[str, str] = Field(default_factory=dict, description="这张卡的其余各行和它们的关系（card.relations 的键），如 {\"L6-E01\": \"alternative\"}")
    about: str = Field(min_length=1, description="这张卡写什么，一句话")


class EventPlan(_Strict):
    """What the analyst means to write on one event, after reading the segment and fetching data (2026-11-29).

    The cards are written next, each event in a request of its own forked from this reading; the plan is the
    analyst's own note to those requests, so the cards of one segment agree (Skeleton-of-Thought, Ning et al.,
    ICLR 2024: a skeleton first, then the points expanded in parallel).  It is written out because the model's
    thinking does not reach its next request: in the 946b4f3 run the turn that wrote the cards began "I planned the
    cards earlier", weighed the split and the carrier of EV14 again, and settled them differently.
    """

    event: str = Field(description="程序给的事件编号（events 里的 id）")
    cards: list[CardPlan] = Field(min_length=1, description="这一件打算写几张卡：每张的载体、其余各行的关系、写什么（一件里其实是几件独立的事才拆成几张）")
    reading: str = Field(min_length=1, description="看完数、取完数以后对这一件的看法：主要事实、倾向的机制和分级、用哪几条回执、还缺什么")
    related: list[str] = Field(default_factory=list, description="打算写进 related 的编号（同因、互斥、一个问题能一起问清的）")


class JudgePlan(_Strict):
    __contract__ = "judge-plan"
    key: str
    plan: list[EventPlan] = Field(default_factory=list, description="events 里每件一条，按 events 的顺序")
    note: str = ""


class AttentionEntry(_Strict):
    """One thing the person should look at first, drafted by the model after every event was judged."""

    events: list[str] = Field(min_length=1, description="涉及的事件编号（卡的编号，如 EV03 或 EV03a）")
    why: str = Field(min_length=1, description="为什么先看：大、你最没把握、程序和你的意见不一致，或一个问题能解开好几件")
    decide: str = Field(min_length=1, description="要人定的那一点")


class AttentionSubmission(_Strict):
    __contract__ = "attention-submission"
    key: str
    entries: list[AttentionEntry] = Field(default_factory=list, description="人最该先看的几件，最重要的在前；不为凑数写")
    note: str = ""


__all__ = [
    "COMPETING_KINDS",
    "GRADE_STATES",
    "ITEM_ID",
    "OUTSIDE_KB",
    "Cause",
    "Competing",
    "EvidenceCheck",
    "Grade",
    "SegmentScope",
    "ItemPlan",
    "ItemProposal",
    "ItemsSubmission",
    "LookPlan",
    "AttentionEntry",
    "AttentionSubmission",
    "EVIDENCE_LEVELS",
    "EventCause",
    "EventJudgment",
    "CardPlan",
    "EventPlan",
    "JudgePlan",
    "JudgmentSubmission",
    "PRIORITIES",
    "RELATIONS",
    "RowRole",
    "SUGGESTIONS",
    "LookSubmission",
    "Measure",
    "Mechanism",
    "ResidualSubmission",
    "STEP_CAUSES",
    "SetAside",
    "SiteQuestion",
    "SliceAnswer",
    "StepChange",
    "TriggerAnswer",
]
