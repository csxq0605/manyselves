"""energy-report: the flow, as the YAML wrote it (migration phase M).

The start copied the candidates run's register and the person's marks and
rules into this run and refused while an item had no choice; the program
keeps the items a person marked or a person-written rule selected and
renders them with how each was found.  No model is asked.
"""

from __future__ import annotations

from manyselves.packkit import flow, publish

from ..roles import REPORT
from ..steps.report import render_energy_report, select_energy_items
from ..types import ReportRequest, ReportSummary


@flow(id="energy-report")
def energy_report(request: ReportRequest) -> ReportSummary:
    """Keep the candidate items a person marked or a person-written rule selected, and render them with how each was found."""

    selection = select_energy_items(request)
    report = render_energy_report(request=request, selection=selection)
    publish(REPORT, report, name="report")
    return report
