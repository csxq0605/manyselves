"""full-report's preparation steps: the existing preparation functions (migration phase M).

Each step reads the preparation context as its YAML Tool's contract read
it and calls the function that Tool called (``runtime/preparation_tools.py``,
``runtime/preparation_snapshot.py``), so what is frozen, parsed, written
and returned stays as it was.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.models.preparation import PreparationContext
from ..types import Preparation
from .front import call, front


def _prepared(ctx: StepContext, function: Callable[[Any], Any], context: Preparation) -> Preparation:
    return call(ctx, function, context, PreparationContext)


@step(id="build-manifest", legacy_files=True)
def build_manifest(ctx: StepContext, context: Preparation) -> Preparation:
    """Build the frozen-input Reporting manifest."""

    return _prepared(ctx, front(ctx).preparation.build_manifest, context)


@step(id="prepare-report-taxonomy", legacy_files=True)
def prepare_report_taxonomy(ctx: StepContext, context: Preparation) -> Preparation:
    """Bind the run taxonomy from the frozen S4-6 workbook."""

    return _prepared(ctx, front(ctx).preparation.prepare_report_taxonomy, context)


@step(id="parse-artifacts", legacy_files=True)
async def parse_artifacts(ctx: StepContext, context: Preparation) -> Preparation:
    """Parse frozen Reporting inputs into deterministic worker results."""

    return await _prepared(ctx, front(ctx).preparation.parse_artifacts, context)


@step(id="normalize-evidence", legacy_files=True)
def normalize_evidence(ctx: StepContext, context: Preparation) -> Preparation:
    """Reduce parsed artifacts into normalized Reporting evidence."""

    return _prepared(ctx, front(ctx).preparation.normalize_evidence, context)


@step(id="evaluate-coverage", legacy_files=True)
def evaluate_coverage(ctx: StepContext, context: Preparation) -> Preparation:
    """Evaluate Reporting coverage without applying readiness policy."""

    return _prepared(ctx, front(ctx).preparation.evaluate_coverage, context)


@step(id="load-special-topic-plan", legacy_files=True)
def load_special_topic_plan(ctx: StepContext, context: Preparation) -> Preparation:
    """Load the optional full-report Chapter 4 plan from frozen Inputs."""

    return _prepared(ctx, front(ctx).preparation.load_special_topic_plan, context)


@step(id="persist-preparation-snapshot", legacy_files=True)
def persist_preparation_snapshot(ctx: StepContext, context: Preparation) -> Preparation:
    """Publish the canonical same-run preparation snapshot."""

    return _prepared(ctx, front(ctx).snapshots.persist, context)


@step(id="finalize-preparation", legacy_files=True)
def finalize_preparation(ctx: StepContext, context: Preparation) -> Preparation:
    """Materialize the normalized evidence index and source ledger."""

    return _prepared(ctx, front(ctx).preparation.finalize_preparation, context)
