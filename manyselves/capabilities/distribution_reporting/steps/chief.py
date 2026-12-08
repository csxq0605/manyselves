"""The chief's program steps: the existing ledger functions (migration phase M).

Each step builds the value its YAML Tool took and calls the same
implementation (``runtime/ledger_tools.py``), bound as the ledger's item
steps are (``steps.ledger_items``): chapters 1 and 3 checked by the
program and cut into fact-check packets, the fact check's findings
applied, the chief's fix put in place and checked once, and the joint
review planned and split back into the editor's and the fact check's
results.
"""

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
    ChiefCheck,
    ChiefDraft,
    ChiefFix,
    ChiefFixInput,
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


def chapter_3_check(files: LegacyFiles, run_id: str, chief_input: dict[str, Any],
                    chapter3: dict[str, Any]) -> dict[str, Any]:
    """The program's check of a chapter 3 just written, as check-chief-tables made it (the chief's rule reads it).

    Against the ledger this version settled (``ledger/judgments.json``, the
    rows of finalize-judgment-ledger's result) and the action groups the
    chief was given; the findings by place, and whether one is blocking.
    The ledger's files are the Run's own: report-ledger runs inside
    full-report, on the state full-report built for the same Run (its rule
    names the files it reads, so they cannot be another Run's).
    """

    workspace = Path(files.workspace).resolve()
    rows = json.loads((Path(files.run_dir) / "ledger" / "judgments.json").read_text(encoding="utf-8"))
    final = {"run_id": run_id, "ledger": rows, "action_groups": chief_input.get("action_groups") or []}
    ledger = LedgerTools(workspace, global_knowledge_root=files.knowledge_root)
    return with_run_taxonomy(lambda argument: ledger.check_chief(plain(argument)), workspace)(
        {"ledger": final, "chapter3": chapter3}
    )


@step(id="check-chief-tables", legacy_files=True, files=CHECKED)
def check_chief_tables(ctx: StepContext, ledger: dict[str, Any], chapter3: ChiefChapter3,
                       chapter1: ChiefChapter1 | None = None) -> ChiefCheck:
    """Check chapter 1's tables against chapter 3 (or chapter 3's alone) for what the program can decide."""

    value = {"ledger": ledger, "chapter3": chapter3}
    if chapter1 is not None:
        value["chapter1"] = chapter1
    return _call(ctx, LedgerTools.check_chief, value)


@step(id="plan-chief-facts", legacy_files=True, files=(*LEDGER, *COUNTS, *GAPS))
def plan_chief_facts(ctx: StepContext, ledger: dict[str, Any], chapter3: ChiefChapter3, chapter: str,
                     chapter1: ChiefChapter1 | None = None) -> FactPlan:
    """Cut chapter 3, or chapter 1, into small packets for the fact check."""

    value = {"ledger": ledger, "chapter3": chapter3}
    if chapter1 is not None:
        value["chapter1"] = chapter1
    value["chapter"] = chapter
    return _call(ctx, LedgerTools.plan_chief_facts, value)


@step(id="apply-chief-facts", legacy_files=True, files=(*CHECKED, *GROUPS, *JUDGED_FROM))
def apply_chief_facts(ctx: StepContext, packets: Any, results: Any, chapter3_facts: Any, ledger: dict[str, Any],
                      chapter1: ChiefChapter1, chapter3: ChiefChapter3, check1: ChiefCheck) -> FactChecks:
    """The fact check's findings and the program's certain problems, for one fix."""

    return _call(ctx, LedgerTools.apply_chief_facts, {
        "packets": packets, "results": results, "chapter3_facts": chapter3_facts, "ledger": ledger,
        "chapter1": chapter1, "chapter3": chapter3, "check1": check1,
    })


@step(id="chief-fix-input", legacy_files=True, files=TREE)
def chief_fix_input(ctx: StepContext, fact_check: Any, chapter1: ChiefChapter1,
                    chapter3: ChiefChapter3) -> ChiefFixInput:
    """The findings with the rows and records they cite, and only the parts of the chapters they point at."""

    return _call(ctx, LedgerTools.chief_fix_input, {"fact_check": fact_check, "chapter1": chapter1, "chapter3": chapter3})


@step(id="apply-chief-fix", legacy_files=True, files=(*CHECKED, *SETTLED, *GAPS))
def apply_chief_fix(ctx: StepContext, ledger: dict[str, Any], chapter1: ChiefChapter1, chapter3: ChiefChapter3,
                    fix: ChiefFix | None, fact_check: Any = None, earlier: ChiefDraft | None = None) -> ChiefDraft:
    """Fold the chief's fix into chapters 1 and 3; the first fix's changed units are checked once."""

    value = {"ledger": ledger, "chapter1": chapter1, "chapter3": chapter3, "fix": fix}
    if earlier is None:
        value["fact_check"] = fact_check
    else:
        value["earlier"] = earlier
    return _call(ctx, LedgerTools.apply_chief_fix, value)


@step(id="settle-chief-recheck", legacy_files=True, files=CHECKED)
def settle_chief_recheck(ctx: StepContext, ledger: dict[str, Any], fact_check: Any, draft: ChiefDraft,
                         check: GroundedFindings) -> ChiefRecheck:
    """The check of the chief's fix and the findings it left unanswered; either sends the chief back once."""

    return _call(ctx, LedgerTools.settle_chief_recheck, {"ledger": ledger, "fact_check": fact_check, "draft": draft,
                                               "check": check})


@step(id="plan-joint-review", legacy_files=True, files=(*CHECKED, *GAPS))
def plan_joint_review(ctx: StepContext, ledger: dict[str, Any], written: Any, chapter1: ChiefChapter1,
                      chapter3: ChiefChapter3) -> JointPlan:
    """One joint review per writer: its sections and the chapter 1 and 3 units on its rows."""

    return _call(ctx, LedgerTools.plan_joint_review, {"ledger": ledger, "written": written, "chapter1": chapter1,
                                            "chapter3": chapter3})


@step(id="apply-joint-review", legacy_files=True, files=(*CHECKED, *GROUPS, *JUDGED_FROM))
def apply_joint_review(ctx: StepContext, items: Any, results: Any, ledger: dict[str, Any], chapter1: ChiefChapter1,
                       chapter3: ChiefChapter3, check1: ChiefCheck) -> JointDraft:
    """The joint reviews, split back into the editor's and the fact check's results."""

    return _call(ctx, LedgerTools.apply_joint_review, {"items": items, "results": results, "ledger": ledger,
                                             "chapter1": chapter1, "chapter3": chapter3, "check1": check1})
