"""The public input of energy-candidates and the values passed between its steps."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .inputs import Manifest


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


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


class RunRef(_Strict):
    run_id: str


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


class SettleAssumptionsRequest(_Strict):
    run_id: str
    draft: AssumptionDraft
    corrected: dict[str, AssumptionCorrection] = Field(default_factory=dict)


class SettleManifestRequest(_Strict):
    run_id: str
    first: Manifest
    corrected: dict[str, Manifest] = Field(default_factory=dict)


__all__ = [
    "AssumptionCorrection",
    "AssumptionDraft",
    "AssumptionFix",
    "ObjectFact",
    "ObjectFix",
    "CandidatesRequest",
    "DraftedAssumption",
    "RunRef",
    "SettleAssumptionsRequest",
    "SettleManifestRequest",
]
