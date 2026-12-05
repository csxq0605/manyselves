"""What the pack's flows publish (migration phase M): the YAML output, word for word."""

from __future__ import annotations

from manyselves.packkit import Output

from .types import ReportOutput

# The report full-report delivers: what the run page and the application show as its result.
RESULT = Output(
    id="distribution-reporting-result",
    label="Distribution reporting result",
    type=ReportOutput,
    kind="json",
    description="Public value emitted by the full and selected-module Reporting workflows",
)
