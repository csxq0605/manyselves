"""Distribution reporting as a pack (migration phase M).

The four entrypoints are written in Python (``flows/``, ``steps/``,
``model_steps/``, ``types.py``, ``roles.py``, ``start.py``): full-report
(preparation, evidence readiness, photo reading, then the judgment ledger,
report-ledger, with its item flows and the chief's), render-existing,
extract-template-skills and triage-writing-lessons.  In this phase the
model sees what it saw: the agents, the tasks and the contracts it reads
and submits are still the YAML of ``legacy.yaml``.

The flows the YAML ran by workflow id keep those ids (``LegacyYaml.called``):
the run page and the recordings name the flows and a map's items by them.
Starting full-report makes its request and freezes the project, a rerun
can be a revision of the previous version (``start.py``), and every
execution of a Run reads chapter 2's section tree the Run persisted
(``run_context``).  The capability's runtime is the router of
``adapters/runtime.py``, which keeps the application's view of the pack's
binding.
"""

from pathlib import Path

from manyselves.packkit import LegacyYaml, Pack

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
from .roles import RESULT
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
    outputs=[RESULT],
    start=start,
    rerun=rerun,
    run_context=_run_taxonomy,
    # full-report's and render-existing's frozen project stay with the Run when it is executed again.
    frozen_inputs=KEPT_ON_RERUN,
    legacy=LegacyYaml(
        capability_file="legacy.yaml",
        called=(reporting_preparation, evidence_readiness, photo_reading, *LEDGER_ITEMS, *CHIEF_FLOWS,
                report_ledger, rows_finish),
    ),
    runtime="manyselves.capabilities.distribution_reporting.adapters.runtime:build_runtime_binding",
)
