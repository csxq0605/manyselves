"""full-report's evidence readiness steps: the existing readiness functions (migration phase M).

Each step reads its value as its YAML Tool's contract read it and calls the
readiness functions (``domain/evidence_readiness.py``): the request's
evidence policy applied to the prepared coverage, the route it selects, a
person's decision applied, and the same Run sent back to preparation with
the supplements.  Supplement preparation is only a typed projection here:
the flow runs the preparation again.
"""

from __future__ import annotations

from typing import cast

from manyselves.packkit import StepContext, step

from ..domain.evidence_readiness import apply_evidence_decision as apply_decision
from ..domain.evidence_readiness import evaluate_evidence_readiness as evaluate
from ..domain.evidence_readiness import reprepare_input
from ..runtime.models.evidence_readiness import (
    EvidenceDecisionApplication,
    EvidenceReadinessInput,
    EvidenceReadinessState,
)
from ..runtime.models.preparation import PreparationContext
from ..runtime.models.reporting import CoverageMatrix
from ..types import Decision, Preparation, Readiness, Route
from .front import call
from .run_files import TREE


def _evaluated(value: PreparationContext) -> EvidenceReadinessState:
    return evaluate(
        EvidenceReadinessInput(
            run_id=value.run_id,
            request=value.request,
            coverage_matrix=cast(CoverageMatrix, value.coverage_matrix),
            preparation_context=value,
        )
    )


def _route(value: EvidenceReadinessState) -> str:
    return value.route


def _decided(value: EvidenceDecisionApplication) -> EvidenceReadinessState:
    return apply_decision(value.state, value.input)


@step(id="evaluate-evidence-readiness", legacy_files=True, files=TREE)
def evaluate_evidence_readiness(ctx: StepContext, context: Preparation) -> Readiness:
    """Apply the request evidence policy to prepared coverage."""

    return call(ctx, _evaluated, context, PreparationContext)


@step(id="route-evidence-readiness", legacy_files=True, files=TREE)
def route_evidence_readiness(ctx: StepContext, state: Readiness) -> Route:
    """Select a generic workflow route from readiness state."""

    return call(ctx, _route, state, EvidenceReadinessState)


@step(id="apply-evidence-decision", legacy_files=True, files=TREE)
def apply_evidence_decision(ctx: StepContext, state: Readiness, input: Decision) -> Readiness:  # noqa: A002
    """Apply the submitted readiness decision to the current Run state."""

    return call(ctx, _decided, {"state": state, "input": input}, EvidenceDecisionApplication)


@step(id="prepare-evidence-supplement", legacy_files=True, files=TREE)
def prepare_evidence_supplement(ctx: StepContext, state: Readiness) -> Preparation:
    """Return the same Run to the Capability preparation boundary."""

    return call(ctx, reprepare_input, state, EvidenceReadinessState)
