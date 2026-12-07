"""Distribution reporting as a pack.

Everything is Python and prompt files: the four entrypoints
(``flows/``), full-report (preparation, evidence readiness, photo reading,
then the judgment ledger, report-ledger, with its item flows and the
chief's), render-existing, extract-template-skills and
triage-writing-lessons; the program steps (``steps/``), the model turns
(``model_steps/`` with ``prompts/``), the rules the program checks them by
(``rules/``), what flows between them (``types.py``) and the agents
(``roles.py`` with ``agents/``).

The flows the YAML ran by workflow id keep those ids (``named_flows``):
the run page and the recordings name the flows and a map's items by them,
and a Run the YAML started is executed again under them.  Starting
full-report makes its request and freezes the project, a rerun can be a
revision of the previous version (``start.py``), and every execution of a
Run reads chapter 2's section tree the Run persisted (``run_context``).
A render's Runs are not reported to the application when they stop, and
its result's Word file is listed among the Run's outputs.
"""

from pathlib import Path

from manyselves.packkit import Pack

from .flows.chief import CHIEF_FLOWS
from .flows.full_report import full_report
from .flows.ledger_items import LEDGER_ITEMS
from .flows.lessons import triage_writing_lessons
from .flows.photos import photo_reading
from .flows.preparation import reporting_preparation
from .flows.readiness import evidence_readiness
from .flows.render import render_existing
from .flows.report_ledger import report_ledger, rows_finish
from .flows.template_skills import extract_template_skills
from .roles import AGENTS, RESULT
from .runtime.ledger_report import KEPT_ON_RERUN
from .runtime.run_taxonomy import run_taxonomy_scope
from .start import rerun, start


def _run_taxonomy(workspace: Path):
    """Each execution of a Run reads chapter 2's tree the Run persisted, wherever no tree is bound."""

    def scope(run_id: str):
        return run_taxonomy_scope(workspace, run_id)

    return scope


PACK = Pack(
    id="distribution-reporting",
    version="1.0.0",
    description="Declarative distribution reporting capability",
    entrypoints=[full_report, render_existing, extract_template_skills, triage_writing_lessons],
    agents=AGENTS,
    outputs=[RESULT],
    start=start,
    rerun=rerun,
    run_context=_run_taxonomy,
    # full-report's and render-existing's frozen project stay with the Run when it is executed again.
    frozen_inputs=KEPT_ON_RERUN,
    named_flows=(reporting_preparation, evidence_readiness, photo_reading, *LEDGER_ITEMS, *CHIEF_FLOWS,
                 report_ledger, rows_finish),
    # An item's program error stays among the items' errors, as it did while the pack had YAML: the domain
    # functions the steps wrap still raise plain exceptions for what an item's data lacks.
    map_failures="legacy",
    unreported=("render-existing",),
    output_files={"render-existing": "output_ref"},
    # A model turn's Tool calls are in the turn's own record, not journaled.
    journal_tools=False,
)
