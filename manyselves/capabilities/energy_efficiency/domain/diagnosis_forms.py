"""What the model hands in while a whole diagnosis is written: the assumptions, the questions, the findings, the text, the review and the fixes.

Every question gets a preferred conclusion (``Conclusion``), also where the
evidence does not settle it: then under registered assumptions, named, with
what would overturn it and the amount under the other explanation beside it
(2026-12-01, after EveryMe 0.5 ``must_conclude`` and 0.6 ``foundation_review``).
It has two halves: what to do (``text``, ``suggestion``), always decided, and
by which mechanism (``mechanism``), which may stay open with its candidates
listed (KB 6.1: 根因暂不唯一是有效结果, no single cause made up to fill a chapter).
The evidence wording (``State``) is a separate field: what is not settled is
not written as settled.  A person decides what is kept.

An unknown key is dropped, never refused: a stray key the model could not
see it had sent ended a card in the 2026-11-30 run (EV11).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import to_jsonable_python

# KB 6.3: what a document may say about a mechanism (document states, not program states).
STATES: dict[str, str] = {
    "observed": "观测事实成立，机制未决",
    "supported": "机制获范围内支持",
    "conditional": "条件性解释",
    "revised": "修正后保留",
    "closed": "假设被否定，或由必要任务解释",
    "data_check": "转计量或基础资料核查",
    "undecided": "证据不足，继续未决",
}
State = Literal["observed", "supported", "conditional", "revised", "closed", "data_check", "undecided"]
USES: dict[str, str] = {
    "carrier": "主数（这份电由它代表）",
    "other_view": "同一份电的另一种看法",
    "support": "旁证",
    "explained": "判断为必要、正常或外部驱动",
    "data_issue": "记录或计量问题",
    "cannot_tell": "分不出",
}
Use = Literal["carrier", "other_view", "support", "explained", "data_issue", "cannot_tell"]
# The statements that change what somebody decides: the only ones a second reader checks.
CLAIMS: dict[str, str] = {
    "same_condition": "说两段时间或两个对象是同等产量、同一工况、同等服务",
    "avoidable": "说某部分电可以避免、可以停、可以省",
    "cause": "说原因已确认，或某个原因被排除",
    "explained": "说某部分是必要的、正常的、外部驱动的，所以不用追",
    "boundary": "说一块表包含什么、服务谁、边界是否完整",
    "bigger": "说一件比另一件更值得先做",
}
ClaimKind = Literal["same_condition", "avoidable", "cause", "explained", "boundary", "bigger"]


# What the model suggests to the person who decides; the same three words the person fills in.
SUGGESTIONS: dict[str, str] = {"keep": "保留", "drop": "不保留", "needs_data": "需补资料"}
Suggest = Literal["keep", "drop", "needs_data"]
CONFIDENCE: dict[str, str] = {"high": "高", "medium": "中", "low": "低"}
Confidence = Literal["high", "medium", "low"]


def _blank(value: Any) -> Any:
    """An empty string where one of a few words is expected is nothing said."""

    return None if isinstance(value, str) and not value.strip() else value


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BaseNoted(_Loose):
    """The reading of the base: a few lines on what is in it, so the forks share one reading."""

    key: str
    rows: int = Field(description="differences 有多少条")
    notes: str = Field(default="", description="三五句：这份底稿里有什么、哪些资料没有")


class Source(_Loose):
    id: str = Field(min_length=1, description="依据的编号：已核实的问卷行、对象、KB-…、差额、表、PROD-机台、COL-n、口径推断、TARIFF、DAYS")
    quote: str = Field(default="", description="依据是问卷、对象或 KB 的，照抄原话（程序逐字核对）")


class Assumption(_Loose):
    """One registered assumption: what is taken as given until somebody brings the fact (EveryMe 0.6 foundation_config ``assumptions``)."""

    id: str = Field(pattern=r"^AS-\d{1,2}$", description="AS-1、AS-2…")
    topic: str = Field(min_length=1, description="是哪方面：服务边界、停产时的最低运行、换线清机等级、泄漏、可错峰范围、设备切换、产品可比……")
    about: list[str] = Field(default_factory=list, description="对哪些对象成立（表编号、机台）")
    rule: str = Field(min_length=1, description="这次按什么算：一句能照着用的话；写到的数要出自依据")
    other: str = Field(default="", description="另一种说得通的取法")
    basis: list[Source] = Field(default_factory=list, description="凭什么这样取，至少一条")
    sensitivity: str = Field(default="", description="换成另一种取法，哪些差额的判断会变、往哪边变")
    replaces_when: str = Field(min_length=1, description="拿到什么就换掉它：哪份记录、哪段期间、谁有")


class Unregistered(_Loose):
    topic: str = Field(min_length=1, description="哪方面想取假设，但没有依据")
    why: str = Field(default="", description="缺的是什么")


class RegisterDraft(_Loose):
    key: str
    assumptions: list[Assumption] = Field(default_factory=list)
    unregistered: list[Unregistered] = Field(default_factory=list, description="没有依据、所以不登记的")


class Question(_Loose):
    id: str = Field(pattern=r"^Q\d{1,2}$", description="Q1、Q2…")
    question: str = Field(min_length=1, description="一个业务问题，一句问话：谁要拿什么主意")
    why: str = Field(default="", description="为什么值得单独查、为什么排在这个位置")
    rows: list[str] = Field(default_factory=list, description="归到这个问题的差额编号")
    context: list[str] = Field(default_factory=list, description="查的时候还要看的别的差额、问卷、触发编号（不归这个问题）")
    checks: list[str] = Field(default_factory=list, description="要取什么数、跑什么检验、拿什么比，才能分清几种解释")


class Leftover(_Loose):
    rows: list[str] = Field(default_factory=list, description="差额编号")
    why: str = Field(default="", description="为什么不进任何问题")


class DiagnosisPlan(_Loose):
    key: str
    questions: list[Question] = Field(min_length=1)
    leftovers: list[Leftover] = Field(default_factory=list)
    note: str = ""


class WorkQuestion(Question):
    """A question of a work plan (2026-12-01 trial M): it may wait for others and says how many tool calls it needs."""

    depends_on: list[str] = Field(default_factory=list, description="要等哪几个问题查完、拿它们的发现和回执再查（Q 编号）；不依赖就不写")
    calls: int | None = Field(default=None, description="这个问题要几次取数或检验（2 到 16）；全部问题合起来不超过总额度")


class WorkPlan(_Loose):
    key: str
    questions: list[WorkQuestion] = Field(min_length=1)
    leftovers: list[Leftover] = Field(default_factory=list)
    note: str = ""


class WorkRevision(_Loose):
    """After the first wave: the questions not yet started, rewritten or added to, and what still stays out."""

    key: str
    pending: list[WorkQuestion] = Field(default_factory=list, description="还没开始的问题，改过或照旧，加上新问题；没有就空")
    leftovers: list[Leftover] = Field(default_factory=list)
    note: str = Field(default="", description="改了什么、为什么；没改写“不改”")


class RowUse(_Loose):
    row: str
    use: Use
    level: str = Field(default="", description="carrier 行写用哪一档参照（levels 里的 label），别的可不写")
    why: str = Field(default="", description="一句话：为什么这样用；explained、data_issue 写依据")
    suggest: Suggest | None = Field(default=None, description="这一条和这一题的建议不同时才写；cannot_tell 必写：按现有证据和假设更该保留、不保留还是需补资料")

    _none = field_validator("suggest", mode="before")(_blank)


class Alternative(_Loose):
    explanation: str = Field(min_length=1, description="另一种说得通的解释（候选机制）")
    amount: str = Field(default="", description="若是这样，量是多少：一个句柄（{{差额@参照}} 等）；量不变照写主数的句柄；不剩就写 0")
    suggestion: Suggest | None = Field(default=None, description="若是这样，建议怎么定")
    told_apart_by: str = Field(default="", description="什么事实能把它和首选结论分开")
    excluded_by: list[str] = Field(default_factory=list, description="已经排除的写凭什么：执行过的回执或已核实的问卷的编号；没有就不写，算没排除")

    _none = field_validator("suggestion", mode="before")(_blank)


class Conclusion(_Loose):
    """The preferred conclusion of one question: always given; what it stands on is said."""

    text: str = Field(min_length=1, description="怎么处置，一两句：建议怎么定、凭什么；机制没定也要定。没有证据分开的，写“按〔AS-n〕……”，不写成已确认")
    mechanism: str = Field(default="", description="什么机制，一两句：证据说到哪一步就写到哪一步；分不开写“机制未决”，候选写在 alternatives，不为凑齐写成唯一原因")
    suggestion: Suggest = Field(description="给人的建议：keep 当作一件要处理的事；drop 不是（必要、正常、记录问题）；needs_data 只用在假设下也定不了、缺的那一个事实写在 asks 里")
    assumes: list[str] = Field(default_factory=list, description="用了哪几条假设 AS-n")
    unregistered: list[str] = Field(default_factory=list, description="还靠了哪些没有登记的前提（写 topic）；写了它，信度只能是 low")
    cites: list[str] = Field(default_factory=list, description="支撑它的编号")
    against: str = Field(default="", description="最强的反证或最说得通的另一面")
    overturned_by: str = Field(default="", description="看到什么事实就推翻它：哪块表、哪份记录、什么样的数")
    confidence: Confidence = Field(default="low", description="high 有检验回执或已核实的问卷直接支持；medium 证据同向但要靠假设；low 主要靠假设")
    alternatives: list[Alternative] = Field(default_factory=list, description="另外说得通的解释和那时的量，至少一条；已经排除的也写（excluded_by）")


class Claim(_Loose):
    quote: str = Field(min_length=1, description="正文里的原句，逐字照抄（句柄和引用编号也照抄）")
    kind: ClaimKind
    cites: list[str] = Field(default_factory=list, description="支撑它的编号")


class Searched(_Loose):
    id: str = Field(min_length=1, description="查过的：问卷行、对象、口径推断、AS-n、COL-n、回执编号")
    columns: list[str] = Field(default_factory=list, description="查的是 COL-n 时写读过哪几列（要有读这几列的回执）")
    found: str = Field(default="", description="里面写了什么、为什么还不够")


class Answer(_Loose):
    answer: str = Field(min_length=1, description="现场可能的一种答复")
    then: str = Field(default="", description="这样答，哪句结论变成什么")
    suggestion: Suggest | None = Field(default=None, description="这样答，建议怎么定")
    amount: str = Field(default="", description="这样答，主数变成多少：一个句柄，或 0")

    _none = field_validator("suggestion", mode="before")(_blank)


class Ask(_Loose):
    id: str = Field(pattern=r"^A\d{1,2}$", description="A1、A2…")
    question: str = Field(min_length=1, description="能直接问现场的一句话，只问一件事（一个对象、一个事实）；两件写两条")
    role: str = Field(description="roles 里的键")
    record: str = Field(default="", description="要什么记录、哪一段期间")
    effect: str = Field(default="", description="可不写：answers 里逐种写了就够")
    questions: list[str] = Field(default_factory=list, description="关系到哪几个问题 Q…")
    searched: list[Searched] = Field(default_factory=list, description="问之前查过的资料，逐条写里面有什么、为什么还不够")
    answers: list[Answer] = Field(default_factory=list, description="可能的答复，至少两种；建议或量至少有一样随答复变")
    meanwhile: list[str] = Field(default_factory=list, description="答复之前按哪条假设 AS-n 定的；没有可用的就不写，并在那一题的 unregistered 里写明")


class Action(_Loose):
    id: str = Field(pattern=r"^M\d{1,2}$", description="M1、M2…")
    questions: list[str] = Field(default_factory=list, description="为哪几个问题 Q… 做的")
    do: str = Field(min_length=1, description="对哪个对象做什么、先做到什么程度；原因没确认的写最小的试验，不直接写检修改造")
    hands: str = Field(default="", description="现场要动手的是什么：哪台设备、哪个阀、哪块仪表、哪次试验。只要看已有的数就能做的不是动作，自己做完写进正文")
    role: str = Field(default="", description="roles 里的键")
    keep: str = Field(default="", description="不能动的：工艺、质量、安全、最低服务")
    verify: str = Field(default="", description="用哪块表、比哪两段、看到什么算成立；看到什么就停")

    @model_validator(mode="before")
    @classmethod
    def one_question(cls, data: Any) -> Any:
        """An answer that names its one question under the older key keeps it."""

        if isinstance(data, dict) and data.get("question") and not data.get("questions"):
            return {**data, "questions": [data["question"]]}
        return data


class Finding(_Loose):
    """One question investigated: what the data shows, what it does not, and what is left to ask."""

    key: str
    question: str = Field(description="照抄 Q 编号")
    state: State
    answer: str = Field(min_length=1, description="三五句：能回答到哪一步")
    conclusion: Conclusion | None = Field(default=None, description="首选结论，每题必交：怎么处置（text）和什么机制（mechanism）")
    evidence: str = Field(default="", description="现象和比较：几段话，数用句柄，句末用〔编号〕引出处")
    against: str = Field(default="", description="反证和别的解释：哪些排除了、凭什么；哪些排除不了、差什么")
    rows: list[RowUse] = Field(default_factory=list)
    asks: list[Ask] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    not_read: str = Field(default="", description="想查没查到的")


class FindingPatch(_Loose):
    """What changes in a finding after the program's check; what is left out stays as it was."""

    key: str
    state: State | None = None
    answer: str = Field(default="", description="改了才写，写全")
    evidence: str = Field(default="", description="改了才写，写全（包括原来没变的话）")
    against: str = Field(default="", description="改了才写，写全")
    conclusion: Conclusion | None = Field(default=None, description="改了才写，写全")
    rows: list[RowUse] = Field(default_factory=list, description="只写要改的行")
    asks: list[Ask] | None = Field(default=None, description="改了才写：留下的全部现场问题（一条不留写 []）")
    actions: list[Action] | None = Field(default=None, description="改了才写：留下的全部动作（一条不留写 []）")

    _none = field_validator("state", mode="before")(_blank)


class Section(_Loose):
    id: str = Field(pattern=r"^Q\d{1,2}$")
    title: str = Field(min_length=1, description="说业务现象，不写编号和视角名")
    state: State
    conclusion: Conclusion | None = Field(default=None, description="首选结论，每节必交；程序把它印在这一节最前面")
    body: str = Field(min_length=1, description="这一节的正文（Markdown 段落）")
    rows: list[RowUse] = Field(default_factory=list, description="归到这一节的差额各怎么用")
    claims: list[Claim] = Field(default_factory=list, description="正文里会改变决策的句子")


class DiagnosisReport(_Loose):
    key: str
    headline: str = Field(min_length=1, description="写给厂长的一页：哪里不对、凭什么、先让谁做什么（Markdown）")
    sections: list[Section] = Field(min_length=1)
    limits: str = Field(default="", description="这次说不了的、没看到的（Markdown）")
    asks: list[Ask] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    leftovers: list[Leftover] = Field(default_factory=list, description="不进任何一节的差额和理由")


class Verdict(_Loose):
    id: str = Field(description="claims 里的编号 C1…；新发现的写 N1、N2…")
    section: str = Field(default="", description="在哪一节（Q…、headline、limits）")
    quote: str = Field(default="", description="新发现的写原句")
    verdict: Literal["holds", "too_strong", "wrong", "unsupported"]
    why: str = Field(default="", description="依据：哪个编号、哪个数、自己取的哪个回执")
    write_instead: str = Field(default="", description="不成立的写最强能说到哪一句")


class DiagnosisReview(_Loose):
    key: str
    verdicts: list[Verdict] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list, description="全文漏掉的要紧事（有编号可引的）")


class SectionPatch(_Loose):
    id: str = Field(description="Q…、headline 或 limits")
    title: str = ""
    state: State | None = None
    conclusion: Conclusion | None = Field(default=None, description="首选结论改了才写，写全")
    body: str = Field(default="", description="改后的整节正文；不改就不写")
    rows: list[RowUse] = Field(default_factory=list, description="只写要改的行")
    claims: list[Claim] = Field(default_factory=list, description="改后这一节会改变决策的句子，全部重写")


class DiagnosisPatch(_Loose):
    key: str
    sections: list[SectionPatch] = Field(default_factory=list)
    asks: list[Ask] = Field(default_factory=list, description="只写要改或要加的")
    actions: list[Action] = Field(default_factory=list, description="只写要改或要加的")
    drop: list[str] = Field(default_factory=list, description="要去掉的现场问题和动作的编号（A…、M…）：已有资料能答、自己做完了、不改结论的")
    leftovers: list[Leftover] = Field(default_factory=list, description="要补的")
    kept: list[str] = Field(default_factory=list, description="没照改的意见编号和为什么")


class SectionRewrite(_Loose):
    """One section written again under what the person chose; the rows, references and decisions are not the model's to hand in."""

    key: str
    title: str = Field(min_length=1)
    state: State
    conclusion_text: str = Field(min_length=1, description="这一节怎么处置，一两句，照人定的写")
    mechanism: str = Field(default="", description="什么机制：人改的假设或结论动到它才写，写全；没动到不写")
    body: str = Field(min_length=1, description="这一节的正文（Markdown 段落）")


# Requests between the steps -------------------------------------------------------


class _Request(BaseModel):
    """A step's input as plain data: the runtime may hand an agent's answer over as a model."""

    model_config = ConfigDict(extra="forbid")
    run_id: str

    @model_validator(mode="before")
    @classmethod
    def plain(cls, data: Any) -> Any:
        return to_jsonable_python(data) if isinstance(data, dict) else data


class DiagnosisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_run_id: str = Field(min_length=1, description="已经算完底稿的那次 energy-candidates 运行")
    mode: Literal["direct", "questions", "work"] = Field(default="questions", description="direct 单主笔直接读底稿写；questions 先分问题调查再写；work 问题带依赖和额度，分批查，第一批后可改一次（试验）")
    max_asks: int = Field(default=6, ge=0, description="整篇最多问现场几件事，一条一件（EveryMe 0.6 foundation_report：最多 6 条，一条一个事实）；多出来的列在核实清单后面，照假设定")
    assumptions_file: str | None = Field(default=None, description="人改过的假设表（上一次的 诊断选择表.xlsx）；给了就按它，不再由模型起草")


class DiagnosisReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_run_id: str = Field(min_length=1, description="出待选稿的那次 energy-diagnosis 运行")
    marks_file: str | None = Field(default=None, description="填好的 诊断选择表.xlsx；填的优先于规则")
    rules_file: str | None = Field(default=None, description="人写的选择规则（.yaml）。每一条差额都要由人填或由规则定过，才出正式报告")


class BaseStep(_Request):
    request: dict[str, Any]


class RegisterStep(_Request):
    draft: dict[str, Any] | None = None


class PlanStep(_Request):
    plan: dict[str, Any]


class WorkStep(_Request):
    plan: dict[str, Any]
    final: bool = Field(default=False, description="第二次交（改过一次）就不再退回，程序照规则落定")


class WaveStep(_Request):
    findings: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class ReviseStep(_Request):
    revision: dict[str, Any] | None = None
    findings: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class FindingStep(_Request):
    key: str
    finding: dict[str, Any]
    patches: dict[str, Any] = Field(default_factory=dict)
    patch_errors: dict[str, Any] = Field(default_factory=dict)


class WriteStep(_Request):
    plan: dict[str, Any] | None = None
    findings: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class DraftStep(_Request):
    draft: dict[str, Any]
    written: dict[str, Any] = Field(default_factory=dict)


class FixStep(_Request):
    check: dict[str, Any]
    reviews: dict[str, Any] = Field(default_factory=dict)
    review_errors: dict[str, Any] = Field(default_factory=dict)


class ChooseStep(_Request):
    request: dict[str, Any]


class RewriteStep(_Request):
    key: str
    rewrite: dict[str, Any]
    patches: dict[str, Any] = Field(default_factory=dict)


class FormalStep(_Request):
    choice: dict[str, Any]
    rewrites: dict[str, Any] = Field(default_factory=dict)
    rewrite_errors: dict[str, Any] = Field(default_factory=dict)


class SettleStep(_Request):
    draft: dict[str, Any]
    check: dict[str, Any] = Field(default_factory=dict)
    fix: dict[str, Any] = Field(default_factory=dict)
    patches: dict[str, Any] = Field(default_factory=dict)
    patch_errors: dict[str, Any] = Field(default_factory=dict)
    written: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "Action",
    "Alternative",
    "Answer",
    "Ask",
    "Assumption",
    "BaseNoted",
    "BaseStep",
    "CLAIMS",
    "CONFIDENCE",
    "ChooseStep",
    "Claim",
    "Conclusion",
    "DiagnosisPatch",
    "DiagnosisPlan",
    "DiagnosisReport",
    "DiagnosisReportRequest",
    "DiagnosisRequest",
    "DiagnosisReview",
    "DraftStep",
    "Finding",
    "FindingPatch",
    "FindingStep",
    "FixStep",
    "FormalStep",
    "Leftover",
    "PlanStep",
    "Question",
    "RegisterDraft",
    "RegisterStep",
    "RewriteStep",
    "RowUse",
    "STATES",
    "SUGGESTIONS",
    "Searched",
    "Section",
    "SectionPatch",
    "SectionRewrite",
    "SettleStep",
    "Source",
    "USES",
    "Unregistered",
    "ReviseStep",
    "Verdict",
    "WaveStep",
    "WorkPlan",
    "WorkQuestion",
    "WorkRevision",
    "WorkStep",
    "WriteStep",
]
