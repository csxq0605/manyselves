"""What the model hands in while a whole diagnosis is written: the questions, the findings, the text, the review and the fixes.

An unknown key is dropped, never refused: a stray key the model could not
see it had sent ended a card in the 2026-11-30 run (EV11).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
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


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BaseNoted(_Loose):
    """The reading of the base: a few lines on what is in it, so the forks share one reading."""

    key: str
    rows: int = Field(description="differences 有多少条")
    notes: str = Field(default="", description="三五句：这份底稿里有什么、哪些资料没有")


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


class RowUse(_Loose):
    row: str
    use: Use
    level: str = Field(default="", description="carrier 行写用哪一档参照（levels 里的 label），别的可不写")
    why: str = Field(default="", description="一句话：为什么这样用；explained、data_issue 写依据")


class Claim(_Loose):
    quote: str = Field(min_length=1, description="正文里的原句，逐字照抄（句柄和引用编号也照抄）")
    kind: ClaimKind
    cites: list[str] = Field(default_factory=list, description="支撑它的编号")


class Ask(_Loose):
    id: str = Field(pattern=r"^A\d{1,2}$", description="A1、A2…")
    question: str = Field(min_length=1, description="能直接问现场的一句话，只解除一个判断障碍")
    role: str = Field(description="roles 里的键")
    record: str = Field(default="", description="要什么记录、哪一段期间")
    effect: str = Field(default="", description="答了以后哪句话会怎么变（答“是”怎样、答“否”怎样）")
    questions: list[str] = Field(default_factory=list, description="关系到哪几个问题 Q…")


class Action(_Loose):
    id: str = Field(pattern=r"^M\d{1,2}$", description="M1、M2…")
    questions: list[str] = Field(default_factory=list, description="为哪几个问题 Q… 做的")
    do: str = Field(min_length=1, description="对哪个对象做什么、先做到什么程度；原因没确认的写最小的核实或试验，不直接写检修改造")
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
    evidence: str = Field(default="", description="现象和比较：几段话，数用句柄，句末用〔编号〕引出处")
    against: str = Field(default="", description="反证和别的解释：哪些排除了、凭什么；哪些排除不了、差什么")
    rows: list[RowUse] = Field(default_factory=list)
    asks: list[Ask] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    not_read: str = Field(default="", description="想查没查到的")


class Section(_Loose):
    id: str = Field(pattern=r"^Q\d{1,2}$")
    title: str = Field(min_length=1, description="说业务现象，不写编号和视角名")
    state: State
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
    body: str = Field(default="", description="改后的整节正文；不改就不写")
    rows: list[RowUse] = Field(default_factory=list, description="只写要改的行")
    claims: list[Claim] = Field(default_factory=list, description="改后这一节会改变决策的句子，全部重写")


class DiagnosisPatch(_Loose):
    key: str
    sections: list[SectionPatch] = Field(default_factory=list)
    asks: list[Ask] = Field(default_factory=list, description="只写要改或要加的")
    actions: list[Action] = Field(default_factory=list, description="只写要改或要加的")
    leftovers: list[Leftover] = Field(default_factory=list, description="要补的")
    kept: list[str] = Field(default_factory=list, description="没照改的意见编号和为什么")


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
    mode: Literal["direct", "questions"] = Field(default="questions", description="direct 单主笔直接读底稿写；questions 先分问题调查再写")


class BaseStep(_Request):
    request: dict[str, Any]


class PlanStep(_Request):
    plan: dict[str, Any]


class FindingStep(_Request):
    key: str
    finding: dict[str, Any]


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


class SettleStep(_Request):
    draft: dict[str, Any]
    check: dict[str, Any] = Field(default_factory=dict)
    fix: dict[str, Any] = Field(default_factory=dict)
    patches: dict[str, Any] = Field(default_factory=dict)
    patch_errors: dict[str, Any] = Field(default_factory=dict)
    written: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "Action",
    "Ask",
    "BaseNoted",
    "BaseStep",
    "CLAIMS",
    "Claim",
    "DiagnosisPatch",
    "DiagnosisPlan",
    "DiagnosisReport",
    "DiagnosisRequest",
    "DiagnosisReview",
    "DraftStep",
    "Finding",
    "FindingStep",
    "FixStep",
    "Leftover",
    "PlanStep",
    "Question",
    "RowUse",
    "STATES",
    "Section",
    "SectionPatch",
    "SettleStep",
    "USES",
    "Verdict",
    "WriteStep",
]
