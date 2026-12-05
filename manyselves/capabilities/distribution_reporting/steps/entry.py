"""full-report's own program steps: the projections between its parts (migration phase M).

Each calls the function its YAML Tool called (``runtime/entrypoint_tools.py``)
with the value that Tool took: the Run's identity joined with the request,
each part's preparation attached to the request as the next part reads it,
and the state the judgment ledger starts from.  None reads or writes a file.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.entrypoint_tools import (
    attach_preparation,
    build_reporting_state,
    initialize_reporting_run,
    project_preparation_context,
)
from ..runtime.entrypoint_tools import attach_readiness_preparation as readiness_preparation
from ..runtime.models.entrypoint import ReportingRunContext
from ..types import Preparation, Readiness, ReportingState, RunContext


@step(id="initialize-reporting-run")
def initialize_run(ctx: StepContext, request: Any) -> RunContext:
    """The Run's identity joined with the request."""

    return initialize_reporting_run({"run_id": ctx.run_id, "request": request})


@step(id="project-preparation-context")
def preparation_of(context: Any) -> Preparation:
    """The preparation the request carries, as the next part of the front half reads it."""

    return project_preparation_context(context)


@step(id="attach-reporting-preparation")
def attach_reporting_preparation(context: Any, preparation: Preparation) -> RunContext:
    """The request with the preparation a part of the front half returned."""

    return attach_preparation({"context": context, "preparation": preparation})


@step(id="attach-readiness-preparation")
def attach_readiness_preparation(readiness: Readiness) -> Preparation:
    """The preparation the evidence readiness check carries on."""

    return readiness_preparation(readiness)


@step(id="build-reporting-state")
def reporting_state(context: Any) -> ReportingState:
    """What the judgment ledger starts from: the request and the prepared facts, tables and photos."""

    return build_reporting_state(ReportingRunContext.model_validate(context))
