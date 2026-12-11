from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step
from manyselves.packkit.context import LegacyFiles

from ..runtime.ledger_tools import LedgerTools
from ..runtime.run_taxonomy import with_run_taxonomy
from ..types import (
    ChiefChapter1,
    ChiefChapter3,
    ChiefChapter3Plan,
    ChiefCheck,
    ChiefDraft,
    ChiefFix,
    ChiefFixInput,
    ChiefFixPlan,
    ChiefFollowup,
    ChiefRecheck,
    FactChecks,
    FactPlan,
    GroundedFindings,
    JointDraft,
    JointPlan,
)
from . import plain
from .ledger_items import _call
from .run_files import CHECKED, COUNTS, GAPS, GROUPS, JUDGED_FROM, LEDGER, SETTLED, TREE


def chapter_3_check(files: LegacyFiles, run_id: str, chief_input: dict[str, Any], chapter3: dict[str, Any]) -> dict[str, Any]:
    workspace = Path(files.workspace).resolve()
    rows = json.loads((Path(files.run_dir) / "ledger" / "judgments.json").read_text(encoding="utf-8"))
    final = {"run_id": run_id, "ledger": rows, "action_groups": chief_input.get("action_groups") or []}
    ledger = LedgerTools(workspace, global_knowledge_root=files.knowledge_root)
    return with_run_taxonomy(lambda argument: ledger.check_chief(plain(argument)), workspace)({"ledger": final, "chapter3": chapter3})


@step(id="plan-chief-chapter-3", legacy_files=True, files=())
def plan_chief_chapter_3(ctx: StepContext, ledger: dict[str, Any]) -> ChiefChapter3Plan:
    """Plan the chapter 3 overview and action shards."""
    return _call(ctx, LedgerTools.plan_chief_chapter_3, ledger.get("chief_input") or ledger)


@step(id="assemble-chief-chapter-3", legacy_files=True, files=())
def assemble_chief_chapter_3(ctx: StepContext, ledger: dict[str, Any], overview: Any, batches: Any) -> ChiefChapter3:
    """Assemble the overview and ordered action shards into chapter 3."""
    return _call(ctx, LedgerTools.assemble_chief_chapter_3, {"ledger": ledger, "overview": overview, "batches": batches})


@step(id="apply-chief-chapter-3-fix", legacy_files=True, files=())
def apply_chief_chapter_3_fix(ctx: StepContext, chapter3: ChiefChapter3, fixes: Any) -> ChiefChapter3:
    """Fold table-check fixes into an assembled sharded chapter 3."""
    return _call(ctx, LedgerTools.apply_chief_chapter_3_fix, {"chapter3": chapter3, "fixes": fixes})


@step(id="chief-chapter-1-followup", legacy_files=True, files=())
def chief_chapter_1_followup(ctx: StepContext, ledger: dict[str, Any], chapter3: ChiefChapter3, note: str) -> ChiefFollowup:
    """Build the chapter 1 follow-up prompt, carrying assembled 3.2 actions when chapter 3 was sharded."""
    return _call(ctx, LedgerTools.chief_chapter_1_followup, {"ledger": ledger, "chapter3": chapter3, "note": note})


@step(id="plan-chief-fix", legacy_files=True, files=TREE)
def plan_chief_fix(ctx: StepContext, fact_check: Any, chapter1: ChiefChapter1 | dict[str, Any], chapter3: ChiefChapter3, prefix: str = "") -> ChiefFixPlan:
    """Split chief fixes into independent chapter and action shards."""
    return _call(ctx, LedgerTools.plan_chief_fix, {"fact_check": fact_check, "chapter1": chapter1, "chapter3": chapter3, "prefix": prefix})


@step(id="check-chief-tables", legacy_files=True, files=CHECKED)
def check_chief_tables(ctx: StepContext, ledger: dict[str, Any], chapter3: ChiefChapter3, chapter1: ChiefChapter1 | None = None) -> ChiefCheck:
    """Check chapter 1's tables against chapter 3 (or chapter 3's alone) for what the program can decide."""
    value = {"ledger": ledger, "chapter3": chapter3}
    if chapter1 is not None:
        value["chapter1"] = chapter1
    return _call(ctx, LedgerTools.check_chief, value)


@step(id="plan-chief-facts", legacy_files=True, files=(*LEDGER, *COUNTS, *GAPS))
def plan_chief_facts(ctx: StepContext, ledger: dict[str, Any], chapter3: ChiefChapter3, chapter: str, chapter1: ChiefChapter1 | None = None) -> FactPlan:
    """Cut chapter 3, or chapter 1, into small packets for the fact check."""
    value = {"ledger": ledger, "chapter3": chapter3}
    if chapter1 is not None:
        value["chapter1"] = chapter1
    value["chapter"] = chapter
    return _call(ctx, LedgerTools.plan_chief_facts, value)


@step(id="apply-chief-facts", legacy_files=True, files=(*CHECKED, *GROUPS, *JUDGED_FROM))
def apply_chief_facts(ctx: StepContext, packets: Any, results: Any, chapter3_facts: Any, ledger: dict[str, Any], chapter1: ChiefChapter1, chapter3: ChiefChapter3, check1: ChiefCheck) -> FactChecks:
    """The fact check's findings and the program's certain problems, for one fix."""
    return _call(ctx, LedgerTools.apply_chief_facts, {"packets": packets, "results": results, "chapter3_facts": chapter3_facts, "ledger": ledger, "chapter1": chapter1, "chapter3": chapter3, "check1": check1})


@step(id="chief-fix-input", legacy_files=True, files=TREE)
def chief_fix_input(ctx: StepContext, fact_check: Any, chapter1: ChiefChapter1, chapter3: ChiefChapter3) -> ChiefFixInput:
    """The findings with the rows and records they cite, and only the parts of the chapters they point at."""
    return _call(ctx, LedgerTools.chief_fix_input, {"fact_check": fact_check, "chapter1": chapter1, "chapter3": chapter3})


@step(id="apply-chief-fix", legacy_files=True, files=(*CHECKED, *SETTLED, *GAPS))
def apply_chief_fix(ctx: StepContext, ledger: dict[str, Any], chapter1: ChiefChapter1, chapter3: ChiefChapter3, fix: ChiefFix | None = None, fixes: Any = None, fact_check: Any = None, earlier: ChiefDraft | None = None) -> ChiefDraft:
    """Fold the chief's fix into chapters 1 and 3; the first fix's changed units are checked once."""
    value = {"ledger": ledger, "chapter1": chapter1, "chapter3": chapter3, "fix": fix, "fixes": fixes}
    if earlier is None:
        value["fact_check"] = fact_check
    else:
        value["earlier"] = earlier
    return _call(ctx, LedgerTools.apply_chief_fix, value)


@step(id="settle-chief-recheck", legacy_files=True, files=CHECKED)
def settle_chief_recheck(ctx: StepContext, ledger: dict[str, Any], fact_check: Any, draft: ChiefDraft, check: GroundedFindings | None = None, checks: Any = None) -> ChiefRecheck:
    """The check of the chief's fix and the findings it left unanswered; either sends the chief back once."""
    return _call(ctx, LedgerTools.settle_chief_recheck, {"ledger": ledger, "fact_check": fact_check, "draft": draft, "check": check, "checks": checks})


@step(id="plan-joint-review", legacy_files=True, files=(*CHECKED, *GAPS))
def plan_joint_review(ctx: StepContext, ledger: dict[str, Any], written: Any, chapter1: ChiefChapter1, chapter3: ChiefChapter3) -> JointPlan:
    """One joint review per writer: its sections and the chapter 1 and 3 units on its rows."""
    return _call(ctx, LedgerTools.plan_joint_review, {"ledger": ledger, "written": written, "chapter1": chapter1, "chapter3": chapter3})


@step(id="apply-joint-review", legacy_files=True, files=(*CHECKED, *GROUPS, *JUDGED_FROM))
def apply_joint_review(ctx: StepContext, items: Any, results: Any, ledger: dict[str, Any], chapter1: ChiefChapter1, chapter3: ChiefChapter3, check1: ChiefCheck) -> JointDraft:
    """The joint reviews, split back into the editor's and the fact check's results."""
    return _call(ctx, LedgerTools.apply_joint_review, {"items": items, "results": results, "ledger": ledger, "chapter1": chapter1, "chapter3": chapter3, "check1": check1})
