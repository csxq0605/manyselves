"""full-report's evidence readiness steps: the existing readiness functions (migration phase M).

Each step reads its value as its YAML Tool's contract read it and calls the
same implementation (``runtime/evidence_readiness.py``): the request's
evidence policy applied to the prepared coverage, the route it selects, a
person's decision applied, and the same Run sent back to preparation with
the supplements.
"""

from __future__ import annotations

from manyselves.packkit import StepContext, step

from ..runtime.models.evidence_readiness import EvidenceDecisionApplication, EvidenceReadinessState
from ..runtime.models.preparation import PreparationContext
from ..types import Decision, Preparation, Readiness, Route
from .front import call


@step(id="evaluate-evidence-readiness", legacy_files=True)
def evaluate_evidence_readiness(ctx: StepContext, context: Preparation) -> Readiness:
    """Apply the request evidence policy to prepared coverage."""

    return call(ctx, "evaluate-evidence-readiness", PreparationContext.model_validate(context))


@step(id="route-evidence-readiness", legacy_files=True)
def route_evidence_readiness(ctx: StepContext, state: Readiness) -> Route:
    """Select a generic workflow route from readiness state."""

    return call(ctx, "route-evidence-readiness", EvidenceReadinessState.model_validate(state))


@step(id="apply-evidence-decision", legacy_files=True)
def apply_evidence_decision(ctx: StepContext, state: Readiness, input: Decision) -> Readiness:  # noqa: A002
    """Apply the submitted readiness decision to the current Run state."""

    return call(ctx, "apply-evidence-decision",
                EvidenceDecisionApplication.model_validate({"state": state, "input": input}))


@step(id="prepare-evidence-supplement", legacy_files=True)
def prepare_evidence_supplement(ctx: StepContext, state: Readiness) -> Preparation:
    """Return the same Run to the Capability preparation boundary."""

    return call(ctx, "prepare-evidence-supplement", EvidenceReadinessState.model_validate(state))
