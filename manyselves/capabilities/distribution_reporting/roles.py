"""Agent identities and public report output."""

from __future__ import annotations

from manyselves.runtime.durable import AgentSpec, OutputSpec

from .types import ReportOutput

# Distils the expert report into role Skills and triages a run's review findings into writing lessons.
METHOD_CURATOR = AgentSpec("method-curator", instructions="agents/method-curator.md", conversation_mode="run")
# Copies what one photo shows; each lane's photos are read in a conversation of its own, one turn each.
PHOTO_READER = AgentSpec("photo-reader", instructions="agents/photo-reader.md", profile="current-reporting")
# Every turn of the judgment ledger and the chief's chapters, in the role each turn gives it.
REPORT_CONSULTANT = AgentSpec("report-consultant", instructions="agents/report-consultant.md", conversation_mode="run")
AGENTS = [METHOD_CURATOR, PHOTO_READER, REPORT_CONSULTANT]

# The report full-report delivers: what the run page and the application show as its result.
RESULT = OutputSpec(id="distribution-reporting-result", label="Distribution reporting result", type=ReportOutput, description="Public value emitted by the full and selected-module Reporting workflows")
