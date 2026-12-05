"""The reviewer's turns: read the document once, judge an item, review all verdicts, judge an item again."""

from manyselves.packkit import Keyed, model_step

from .roles import REVIEWER
from .rules import JUDGING, REVIEWING
from .tools import search_document
from .types import (
    AdoptedFinding,
    ChecklistItem,
    Document,
    Finding,
    Reading,
    ReviewFindings,
    ReviewNote,
)


@model_step(agent=REVIEWER, prompt="prompts/read-document.md")
def read_document(document: Document) -> Reading: ...


@model_step(agent=REVIEWER, prompt="prompts/check-item.md", tools=[search_document], rules=JUDGING, fix_rounds=1,
            tool_budget=6, fix_tool_budget=3, reads=("document",))
def check_item(item: ChecklistItem) -> Finding: ...


@model_step(agent=REVIEWER, prompt="prompts/review-findings.md", tools=[search_document], rules=REVIEWING, fix_rounds=1,
            tool_budget=12, fix_tool_budget=3)
def review_findings(findings: Keyed[AdoptedFinding]) -> ReviewFindings: ...


@model_step(agent=REVIEWER, prompt="prompts/revise-finding.md", tools=[search_document], rules=JUDGING, fix_rounds=0,
            tool_budget=4, needs_history=True, reads=("document",))
def revise_finding(note: ReviewNote, id: str) -> Finding: ...  # noqa: A002 - the model reads the item's id as input.id
