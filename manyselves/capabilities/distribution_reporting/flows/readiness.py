from __future__ import annotations

from typing import Any

from manyselves.packkit import Interaction, Output, again, ask, flow, publish, repeat, stop, when

from ..steps.readiness import (
    apply_evidence_decision,
    evaluate_evidence_readiness,
    prepare_evidence_supplement,
    route_evidence_readiness,
)
from ..types import Decision, Preparation, Readiness
from .preparation import reporting_preparation

READINESS = Output(
    id="evidence-readiness-result",
    label="Evidence readiness",
    type=Readiness,
    kind="json",
    description="Evidence readiness result exposed by the generic Run projection",
)
DECISION = Interaction(
    id="evidence-readiness-decision",
    title="Evidence readiness decision",
    type=Decision,
    kind="decision",
    submit_label="Continue workflow",
    description="Decide how to continue when prepared evidence is incomplete",
)
BLOCKED = "evidence readiness blocked the workflow"
@flow(id="distribution-evidence-readiness", input_variable="preparation-context", max_iterations=20)
def evidence_readiness(context: Preparation) -> Readiness:
    """Apply the request's evidence policy to the prepared coverage, asking a person when it says so."""
    ready = repeat(_check, start=context, call_id="readiness")
    publish(READINESS, ready, name="result", call_id="publish-readiness")
    return ready
def _check(context: Any) -> Any:
    state = evaluate_evidence_readiness(context, call_id="evaluate-readiness")
    route = route_evidence_readiness(state, call_id="route-readiness")
    return when(
        route == "ask",
        then=lambda: _decide(state),
        otherwise=lambda: when(route == "block", then=lambda: stop(BLOCKED), otherwise=lambda: state,
                               call_id="choose-initial-block"),
        call_id="choose-initial-route",
    )
def _decide(state: Any) -> Any:
    publish(READINESS, state, name="readiness", call_id="publish-readiness-before-decision")
    decision = ask(DECISION, call_id="request-evidence-decision")
    decided = apply_evidence_decision(state=state, input=decision)
    route = route_evidence_readiness(decided, call_id="route-decision")
    return when(
        route == "prepare",
        then=lambda: again(reporting_preparation(prepare_evidence_supplement(decided),
                                                 call_id="run-reporting-preparation")),
        otherwise=lambda: when(route == "stop", then=lambda: stop(BLOCKED), otherwise=lambda: decided,
                               call_id="choose-decision-stop"),
        call_id="choose-decision-route",
    )
