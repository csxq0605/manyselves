"""Who does the work, and what the pack's flows publish.

The agents are the YAML's, word for word: each one's standing instructions
are its md file (``agents/``), its model and conversation mode what the
YAML gave it; what each reads, submits and calls is filled in from the
model steps that use it.
"""

from __future__ import annotations

from manyselves.packkit import Agent, Output

from .types import ReportOutput

# Distils the expert report into role Skills and triages a run's review findings into writing lessons.
METHOD_CURATOR = Agent("method-curator", instructions="agents/method-curator.md", conversation_mode="run")
# Copies what one photo shows; each lane's photos are read in a conversation of its own, one turn each.
PHOTO_READER = Agent("photo-reader", instructions="agents/photo-reader.md", profile="current-reporting")
# Every turn of the judgment ledger and the chief's chapters, in the role each turn gives it.
REPORT_CONSULTANT = Agent("report-consultant", instructions="agents/report-consultant.md", conversation_mode="run")
AGENTS = [METHOD_CURATOR, PHOTO_READER, REPORT_CONSULTANT]

# The report full-report delivers: what the run page and the application show as its result.
RESULT = Output(
    id="distribution-reporting-result",
    label="Distribution reporting result",
    type=ReportOutput,
    kind="json",
    description="Public value emitted by the full and selected-module Reporting workflows",
)
