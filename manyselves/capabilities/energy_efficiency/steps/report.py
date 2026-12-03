"""energy-report's program steps: the existing domain functions, through the existing adapters (migration phase M).

As for the diagnosis (``steps/diagnosis.py``): each step builds the request
its YAML Tool took and calls the same implementation, so the files it
writes and the results it returns stay as they were.
"""

from __future__ import annotations

from manyselves.packkit import StepContext, step

from ..types import ReportRequest, ReportSummary, SelectionResult
from .diagnosis import _call


@step(id="select-energy-items", legacy_files=True)
def select_energy_items(ctx: StepContext, request: ReportRequest) -> SelectionResult:
    """Apply the person's marks, then the person's rules, then the screening to the workbook."""

    return _call(ctx, "select-energy-items", request=request.model_dump(mode="json"))


@step(id="render-energy-report", legacy_files=True)
def render_energy_report(ctx: StepContext, request: ReportRequest, selection: SelectionResult) -> ReportSummary:
    """Render the report of the selected items with their references, decomposition and the model's opinions."""

    return _call(ctx, "render-energy-report", request=request.model_dump(mode="json"), selection=selection)
