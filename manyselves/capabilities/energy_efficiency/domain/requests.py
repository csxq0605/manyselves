"""Public inputs of the two entrypoints and the values passed between steps."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import to_jsonable_python

from .inputs import Manifest
from .submissions import AttentionSubmission, ItemsSubmission, JudgmentSubmission, LookPlan, ResidualSubmission


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Plain(_Strict):
    """A request that carries an agent's answer as plain data: the runtime may hand the answer over as a model."""

    @model_validator(mode="before")
    @classmethod
    def plain(cls, data: Any) -> Any:
        return to_jsonable_python(data) if isinstance(data, dict) else data


class CandidatesRequest(_Strict):
    input_dir: str = Field(
        min_length=1,
        description="项目里放数据文件的文件夹；有 manifest.yaml 就按它读，没有时程序先探测文件、由模型起草一份",
    )
    meters: list[str] = Field(default_factory=list, description="只分析这些表（表编号）；不写时分析全部")
    start: datetime | None = Field(default=None, description="只分析这之后（站点本地时间）")
    end: datetime | None = Field(default=None, description="只分析这之前（站点本地时间）")
    focus: str | None = Field(default=None, max_length=500, description="关注点（某个系统、设备或问题）；只作为给模型的提示")

    @model_validator(mode="after")
    def ordered(self) -> "CandidatesRequest":
        for value in (self.start, self.end):
            if value is not None and value.tzinfo is not None:
                raise ValueError("start and end are site local time without a time zone")
        if self.start and self.end and self.end <= self.start:
            raise ValueError("end must be after start")
        if len(set(self.meters)) != len(self.meters):
            raise ValueError("meters repeat")
        return self

    def task_scope(self) -> dict[str, Any]:
        return self.model_dump(mode="json", include={"meters", "start", "end", "focus"})


class ReportRequest(_Strict):
    source_run_id: str = Field(min_length=1, description="出台账的那次运行")
    marks_file: str | None = Field(default=None, description="标好“取舍”列的台账（.xlsx 或 .csv）；标记优先于规则")
    rules_file: str | None = Field(default=None, description="人写的选择规则（.yaml）；没标的行按它选。有超出的行都要由标记或规则选过，才出报告")


class RunRef(_Strict):
    run_id: str


class CheckRequest(_Plain):
    """A model's answer to one brief, with the brief's key and its run."""

    run_id: str
    key: str
    submission: dict[str, Any]
    first: dict[str, Any] | None = Field(
        default=None,
        description="判断返修时：这一段第一次的答复；submission 只是退回那几件的新卡，程序把它们换进第一次的答复再核",
    )


class LookFixRequest(_Strict):
    """The program's check of a look's plan, sent back with the plan before any item is written."""

    run_id: str
    key: str
    check: dict[str, Any]
    submission: LookPlan


class ResidualFixRequest(_Strict):
    """The program's check of an answer, sent back with the answer."""

    run_id: str
    key: str
    check: dict[str, Any]
    submission: ResidualSubmission


class JudgmentFix(_Strict):
    """What the program sends back of one segment's cards: every problem it found, and the events they are on (2026-11-29)."""

    issues: list[dict[str, str]] = Field(description="程序核对出的问题，逐条要改")
    hints: list[dict[str, str]] = Field(default_factory=list, description="这几件的提示，不要求改")
    redo: list[str] = Field(description="问题所在的事件编号；只为这几件重交卡，别的件程序按上次的卡收")
    rows: dict[str, list[str]] = Field(default_factory=dict, description="redo 里属于本段的各件的全部行：每一行恰好写进一张卡")


class JudgmentFixRequest(_Strict):
    """The problems of a segment's cards, sent back once; the answer itself is in the conversation."""

    run_id: str
    key: str
    fix: JudgmentFix
    tools_on: bool = Field(default=False, description="true：这一段给了取数和检验工具，退回修改时额度没用完可以接着用")


class CardRequestsRequest(_Plain):
    """A segment's plan, from which the program makes one card request per event of the brief."""

    run_id: str
    key: str
    plan: dict[str, Any] = Field(default_factory=dict)
    tools_on: bool = False


class CardRequest(_Strict):
    """Write the cards of one event, in a conversation forked from the segment's reading (2026-11-29)."""

    run_id: str = Field(description="照抄")
    key: str = Field(description="本段的 key，照抄")
    event: str = Field(description="只写这一件的卡：events 里 event 都写这个编号")
    frame: dict[str, Any] = Field(default_factory=dict, description="这一件的卡骨架（和上面 frames 里这一件的一样）")
    plan: dict[str, Any] | None = Field(default=None, description="你在上面读完本段、取完数以后给这一件写的计划；没写就是 null")
    tools_on: bool = Field(default=False, description="true：本段的取数和检验额度没用完时还可以用")


class EventCheckRequest(_Plain):
    """The cards of one event, checked as the segment's check would check them."""

    run_id: str
    key: str
    event: str
    submission: dict[str, Any]
    first: dict[str, Any] | None = Field(default=None, description="退回修改时：这一件第一次交的卡")


class AssembleRequest(_Plain):
    """What each event's request left, put together in the brief's order and checked once more as a whole."""

    run_id: str
    key: str
    results: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class ItemRequestsRequest(_Plain):
    """A look's settled plan (``settle``'s result: the plan under ``submission``), from which the program makes one request per few items."""

    run_id: str
    key: str
    plan_result: dict[str, Any]


class ItemsRequest(_Strict):
    """Write a few items of the look's plan in full, in a conversation forked from the reading (2026-11-29)."""

    __contract__ = "look-items-request"

    run_id: str = Field(description="照抄")
    key: str = Field(description="本系统说明包的 key，照抄")
    group: str = Field(description="这一组的编号")
    items: list[dict[str, Any]] = Field(default_factory=list, description="只写这几项：你在上面计划里写的编号、标题、差额或规格和要写什么")


class ItemsCheckRequest(_Plain):
    """A few items written out, checked against the settled plan (``settle``'s result)."""

    run_id: str
    key: str
    group: str
    submission: dict[str, Any]
    plan_result: dict[str, Any]


class ItemsFixRequest(_Strict):
    """The program's check of a few items, sent back in their own fork."""

    __contract__ = "look-items-fix-request"

    run_id: str = Field(description="照抄")
    key: str = Field(description="照抄")
    group: str = Field(description="照抄")
    check: dict[str, Any] = Field(description="issues 要改的地方；hints 只是提示")


class ItemsAttempt(_Strict):
    submission: ItemsSubmission
    check: dict[str, Any]


class LookAssembleRequest(_Plain):
    """A look's settled plan and what each item request left, put together and checked once more as a whole."""

    run_id: str
    key: str
    plan_result: dict[str, Any]
    results: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class LookAttempt(_Strict):
    submission: LookPlan
    check: dict[str, Any]


class ResidualAttempt(_Strict):
    submission: ResidualSubmission
    check: dict[str, Any]


class JudgmentAttempt(_Strict):
    submission: JudgmentSubmission
    check: dict[str, Any]


class SettleRequest(_Plain):
    """The first answer and check of one brief, and what the correction round returned."""

    key: str
    first_submission: dict[str, Any]
    first_check: dict[str, Any]
    corrected: dict[str, Any] = Field(default_factory=dict)
    correction_errors: dict[str, Any] = Field(default_factory=dict)


class SettledResult(_Strict):
    submission: dict[str, Any]
    check: dict[str, Any]
    corrected: bool = False
    notes: list[str] = Field(default_factory=list)


class ApplyLooksRequest(_Plain):
    run_id: str
    results: dict[str, SettledResult] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class ResidualRoundRequest(_Strict):
    run_id: str
    round: int = Field(ge=1)


class ApplyResidualRequest(_Plain):
    run_id: str
    round: int = Field(ge=1)
    results: dict[str, SettledResult] = Field(default_factory=dict)
    errors: dict[str, Any] = Field(default_factory=dict)


class RegisterRequest(_Plain):
    run_id: str
    judge_results: dict[str, SettledResult] = Field(default_factory=dict)
    judge_errors: dict[str, Any] = Field(default_factory=dict)
    assumption_errors: dict[str, Any] = Field(default_factory=dict)
    attention_results: dict[str, Any] = Field(default_factory=dict)
    attention_errors: dict[str, Any] = Field(default_factory=dict)


class AttentionBriefRequest(_Plain):
    """The settled judgments, from which the program writes the brief for the page of what to look at first."""

    run_id: str
    judge_results: dict[str, SettledResult] = Field(default_factory=dict)
    judge_errors: dict[str, Any] = Field(default_factory=dict)


class SettleAttentionRequest(_Plain):
    run_id: str
    submission: AttentionSubmission


class DraftedAssumption(_Strict):
    """One inference about what the data measures, drafted from the program's facts."""

    topic: str = Field(min_length=1, description="关于什么，例如某块表的计量范围、数量列的口径")
    inference: str = Field(min_length=1, description="推断：可能是什么，写成待确认的话")
    reasoning: str = Field(min_length=1, description="从依据怎样推到这条推断；有别的可能也写上")
    basis_fact_ids: list[str] = Field(min_length=1, description="依据的编号：程序算的事实（如 <表编号>-MACHINES）或现场调研答复的编号")
    meter_ids: list[str] = Field(default_factory=list, description="涉及的表")
    affects: str = Field(default="", description="推断不成立时，哪些数字或线索会变（例如单耗、批间功率）")
    how_to_confirm: str = Field(min_length=1, description="现场怎样确认：看什么、问谁、比什么")


class ObjectFact(_Strict):
    """One attribute of an object the survey states in its own words (2026-11-29): what makes two objects comparable.

    The 946b4f3 run had the machine models of the lines only in a survey answer (产线18: E01/E02/E04/E07 = STS65 …);
    the lines were compared by product group alone.  The drafter takes each such attribute out once, with the words it
    stands on; the program checks the words against the answer and lays the attributes beside the objects.
    """

    meters: list[str] = Field(min_length=1, description="这条属性说的是哪几块表（meters 里的 meter_id）：表本身，或它挂的产线、机台")
    attribute: str = Field(min_length=1, max_length=20, description="属性名，短词：机型、投用年份、专线或可做的产品、配置、工艺或保温要求等")
    value: str = Field(min_length=1, max_length=80, description="属性值，从原话里照抄（原话里的一段）")
    ref: str = Field(min_length=1, description="问卷行编号（site_facts 里的 id）")
    quote: str = Field(min_length=1, description="答复里的原话，照抄，要含 value")


class AssumptionDraft(_Strict):
    __contract__ = "assumption-draft"
    assumptions: list[DraftedAssumption] = Field(default_factory=list)
    objects: list[ObjectFact] = Field(default_factory=list, description="问卷原话里说到的对象属性：一个属性一条，几块表同一个值可以写在一条里")


class AssumptionFix(_Strict):
    place: int = Field(ge=1, description="上次答复里 assumptions 的第几条（从 1 数）")
    entry: DraftedAssumption | None = Field(default=None, description="改好的这一条；不写就是撤回这一条")


class ObjectFix(_Strict):
    place: int = Field(ge=1, description="上次答复里 objects 的第几条（从 1 数）")
    entry: ObjectFact | None = Field(default=None, description="改好的这一条；原话里找不到就不写，撤回这一条")


class AssumptionCorrection(_Strict):
    """The correction round: only the entries sent back, by their place in the first answer."""

    __contract__ = "assumption-correction"

    assumptions: list[AssumptionFix] = Field(default_factory=list)
    objects: list[ObjectFix] = Field(default_factory=list)


class AssumptionCheckRequest(_Strict):
    run_id: str
    draft: AssumptionDraft


class AssumptionFixRequest(_Strict):
    run_id: str
    issues: list[dict[str, str]]


class SettleAssumptionsRequest(_Strict):
    run_id: str
    draft: AssumptionDraft
    corrected: dict[str, AssumptionCorrection] = Field(default_factory=dict)


class TryManifestRequest(_Strict):
    run_id: str
    manifest: Manifest


class ManifestFixRequest(_Strict):
    check: dict[str, Any]
    manifest: Manifest


class SettleManifestRequest(_Strict):
    run_id: str
    first: Manifest
    corrected: dict[str, Manifest] = Field(default_factory=dict)


class SelectRequest(_Strict):
    run_id: str
    request: dict[str, Any]


class RenderRequest(_Strict):
    run_id: str
    request: dict[str, Any]
    selection: dict[str, Any]


__all__ = [
    "ApplyLooksRequest",
    "AttentionBriefRequest",
    "SettleAttentionRequest",
    "ApplyResidualRequest",
    "AssumptionCheckRequest",
    "AssumptionCorrection",
    "AssumptionDraft",
    "AssumptionFix",
    "AssumptionFixRequest",
    "ObjectFact",
    "ObjectFix",
    "AssembleRequest",
    "CandidatesRequest",
    "CardRequest",
    "CardRequestsRequest",
    "EventCheckRequest",
    "CheckRequest",
    "DraftedAssumption",
    "JudgmentAttempt",
    "JudgmentFix",
    "JudgmentFixRequest",
    "ItemRequestsRequest",
    "ItemsAttempt",
    "ItemsCheckRequest",
    "ItemsFixRequest",
    "ItemsRequest",
    "LookAssembleRequest",
    "LookAttempt",
    "LookFixRequest",
    "ManifestFixRequest",
    "RegisterRequest",
    "RenderRequest",
    "ReportRequest",
    "ResidualAttempt",
    "ResidualFixRequest",
    "ResidualRoundRequest",
    "RunRef",
    "SelectRequest",
    "SettleAssumptionsRequest",
    "SettleManifestRequest",
    "SettleRequest",
    "SettledResult",
    "TryManifestRequest",
]
