from __future__ import annotations

from typing import Any

from manyselves.packkit import flow, publish

from ..roles import RESULT
from ..steps.entry import (
    attach_readiness_preparation,
    attach_reporting_preparation,
    initialize_run,
    preparation_of,
    reporting_state,
)
from ..types import FullReportRequest, ReportOutput
from .photos import photo_reading
from .preparation import reporting_preparation
from .readiness import evidence_readiness
from .report_ledger import report_ledger


@flow(id="full-report", description="Public full Distribution Reporting workflow from preparation through delivery")
def full_report(request: FullReportRequest, *, revision: dict[str, Any] | None = None) -> ReportOutput:
    """Prepare the project's material, check the evidence, read the photos, then judge, review, write and
    deliver the report."""
    context = initialize_run(request, call_id="initialize-full-report")
    prepared = reporting_preparation(preparation_of(context, call_id="project-preparation-for-full-report"),
                                     call_id="run-reporting-preparation")
    with_preparation = attach_reporting_preparation(context, prepared, call_id="attach-reporting-preparation")
    readiness = evidence_readiness(preparation_of(with_preparation, call_id="project-preparation-for-readiness"),
                                   call_id="run-evidence-readiness")
    checked = attach_readiness_preparation(readiness, call_id="attach-readiness-preparation")
    # Photos are read once and only add to the table records; nothing later reads their summary.
    photo_reading(checked, call_id="run-photo-reading")
    with_readiness = attach_reporting_preparation(with_preparation, checked, call_id="attach-readiness-to-context")
    state = reporting_state(with_readiness, call_id="build-reporting-state")
    delivered = report_ledger(state, revision, call_id="run-report-ledger")
    publish(RESULT, delivered, name="result", call_id="publish-full-report")
    return delivered
