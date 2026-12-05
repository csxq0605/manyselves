"""What the steps of document-review pass to each other, and what the model reads and submits."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from manyselves.packkit import Keyed, Problem


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChecklistItem(_Strict):
    id: str = Field(min_length=1)
    question: str = Field(min_length=1)


class ReviewRequest(_Strict):
    document_path: str = Field(min_length=1, description="项目里的文本文件，相对项目根目录")
    checklist: list[ChecklistItem] = Field(min_length=1)
    signoff: bool = Field(default=False, description="true：报告先交给人签署再发布")


class Document(_Strict):
    path: str
    text: str
    lines: int


class Section(_Strict):
    title: str
    points: list[str]


class Reading(_Strict):
    summary: str
    sections: list[Section]


class Finding(_Strict):
    item_id: str = Field(min_length=1, description="照抄条目 id")
    verdict: Literal["met", "not_met", "insufficient"] = Field(
        description="met 明确满足；not_met 明确不满足；insufficient 没写或写得不清楚")
    evidence: list[str] = Field(default_factory=list, description="原文摘录，逐字照抄")
    note: str = Field(default="", description="insufficient 时写缺什么；不同意复核意见时写为什么")


class AdoptedFinding(Finding):
    """What the reviewer reads of an item: what it asks, and the verdict kept for it."""

    question: str = Field(description="这一条检查项问的是什么")


class ReviewNote(_Strict):
    problem: str = Field(min_length=1, description="错在哪，引原文")
    severity: Literal["blocking", "minor"] = Field(
        description="blocking 结论或依据错了，必须重判；minor 表述可以更好")
    suggestion: str = Field(default="", description="应当怎样改")


class ReviewFindings(_Strict):
    # The library has a review-findings contract of its own (the YAML checklist_review's).
    __contract__ = "document_review_findings"
    findings: Keyed[ReviewNote] = Field(default_factory=dict, description="键是条目 id；没有问题的条目不写")


class SearchQuery(_Strict):
    query: str = Field(min_length=1, description="要找的关键词")


class SearchMatch(_Strict):
    line: int
    text: str


class SearchMatches(_Strict):
    matches: list[SearchMatch]
    truncated: bool = False


class Signoff(_Strict):
    accepted: bool
    name: str = Field(min_length=1, description="签署人")
    note: str = ""


class ItemRow(_Strict):
    item_id: str
    question: str
    verdict: Literal["met", "not_met", "insufficient", "failed"]
    evidence: list[str] = Field(default_factory=list)
    note: str = ""
    problems: list[Problem] = Field(default_factory=list, description="程序核对后仍然存在的问题")
    review: ReviewNote | None = None
    reworked: bool = False
    rework_error: str | None = None


class ReviewReport(_Strict):
    counts: dict[str, int]
    open_items: list[str]
    items: list[ItemRow]
    review_problems: list[Problem] = Field(default_factory=list, description="复核意见核对后仍然存在的问题")
    signed: Signoff | None = None
