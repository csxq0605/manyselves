"""Distribution reporting as a pack (migration phase M).

render-existing, extract-template-skills, triage-writing-lessons,
full-report's front half (preparation, evidence readiness, photo reading),
the judgment ledger (report-ledger), its item flows (each author's,
reviewer's, writer's and editor's work on one item), the chief's flows
(chapters 1, 3 and 4, their fact check, and the joint draft) and the
writers' last revision (ledger-rows-finish) are written in Python
(``flows/``, ``steps/``, ``model_steps/``, ``types.py``, ``start.py``);
full-report is still the YAML of ``legacy.yaml``.  In this phase the model
sees what it saw: the tasks, the agents and the contracts it reads and
submits are the YAML ones.

full-report still calls what is written in Python by workflow id
(``LegacyYaml.called``, which also keeps the ids the run page and the
recordings name the flows and a map's items by),
starts and runs again with its own hooks (``runtime/ledger_report.py``) and
reads chapter 2's section tree from the Run (``run_context``).  The
capability's runtime is the router of ``adapters/runtime.py``, which runs
every entrypoint on this pack's binding.
"""

from pathlib import Path
from typing import Any

from manyselves.packkit import LegacyYaml, Pack

from .flows.chief import CHIEF_FLOWS
from .flows.ledger_items import LEDGER_ITEMS
from .flows.lessons import triage_writing_lessons
from .flows.photos import photo_reading
from .flows.preparation import reporting_preparation
from .flows.readiness import evidence_readiness
from .flows.render import render_existing
from .flows.report_ledger import report_ledger, rows_finish
from .flows.template_skills import extract_template_skills
from .runtime.ledger_report import (
    KEPT_ON_RERUN,
    ledger_report_rerun_input,
    ledger_report_start_input,
    ledger_report_tool_implementations,
)
from .runtime.run_taxonomy import run_taxonomy_scope
from .start import start

# render-existing's frozen source stays with the Run when it is executed again.
FROZEN_INPUTS = ("input-snapshot.json", "frozen-project")


def _ledger_tools(workspace: Path, services: Any) -> dict[str, Any]:
    """The Tools full-report's YAML still reaches: its entry projection."""

    return ledger_report_tool_implementations(
        workspace, global_knowledge_root=getattr(services, "global_knowledge_root", None)
    )


def _run_taxonomy(workspace: Path):
    """Each execution of a Run reads chapter 2's tree the Run persisted, wherever no tree is bound."""

    def scope(run_id: str):
        return run_taxonomy_scope(workspace, run_id)

    return scope


PACK = Pack(
    id="distribution-reporting",
    version="1.0.0",
    description="Declarative distribution reporting capability",
    entrypoints=[render_existing, extract_template_skills, triage_writing_lessons],
    start=start,
    frozen_inputs=FROZEN_INPUTS,
    legacy=LegacyYaml(
        capability_file="legacy.yaml",
        tool_implementations=_ledger_tools,
        start_input=ledger_report_start_input,
        rerun_input=ledger_report_rerun_input,
        entrypoints=("full-report",),
        frozen_inputs=KEPT_ON_RERUN,
        called=(reporting_preparation, evidence_readiness, photo_reading, *LEDGER_ITEMS, *CHIEF_FLOWS,
                report_ledger, rows_finish),
        run_context=_run_taxonomy,
    ),
    runtime="manyselves.capabilities.distribution_reporting.adapters.runtime:build_runtime_binding",
)
