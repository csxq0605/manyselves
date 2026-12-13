"""Durable entrypoints for distribution reporting."""

from pathlib import Path

from manyselves.runtime.durable import DurablePack

from .roles import AGENTS, RESULT
from .runtime.ledger_report import KEPT_ON_RERUN
from .runtime.run_taxonomy import run_taxonomy_scope
from .start import rerun, start
from .workflows import extract_template_skills, full_report, render_existing, triage_writing_lessons


def _run_taxonomy(workspace: Path):
    def scope(run_id: str):
        return run_taxonomy_scope(workspace, run_id)

    return scope


PACK = DurablePack(
    id="distribution-reporting",
    version="1.0.0",
    description="Distribution reporting capability",
    root_dir=Path(__file__).resolve().parent,
    entrypoints=[full_report, render_existing, extract_template_skills, triage_writing_lessons],
    agents=AGENTS,
    outputs=[RESULT],
    start=start,
    rerun=rerun,
    run_context=_run_taxonomy,
    frozen_inputs=KEPT_ON_RERUN,
    map_failures="legacy",
    unreported=("render-existing",),
    output_files={"render-existing": "output_ref"},
    journal_tools=False,
    runtime_ref="manyselves.capabilities.distribution_reporting.pack:PACK",
)
