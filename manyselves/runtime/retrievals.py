from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .workflow_host import WorkflowEventSink, WorkflowRuntimeEvent, executing_workflow_id

RESULT_RETRIEVED = "result.retrieved"
SAME_VERSION_RESULT = "same_version_result"
MODEL_CALL_REPLAY = "model_call_replay"
PROGRAM_STEP_REPLAY = "program_step_replay"


class RetrievalLog:
    def __init__(self, events: WorkflowEventSink, *, run_id: str, workflow_id: str, version: int | None) -> None:
        self._events = events
        self.run_id = run_id
        # The Root workflow; used only when no action is executing.
        self.workflow_id = workflow_id
        self.version = version

    def record(self, *, step: str, rule: str, source_version: int | None, detail: Mapping[str, Any] | None = None) -> None:
        self._events.append(
            WorkflowRuntimeEvent(
                kind=RESULT_RETRIEVED, run_id=self.run_id, workflow_id=executing_workflow_id() or self.workflow_id, action_id=step, data={"rule": rule, "version": self.version, "source_version": source_version, **dict(detail or {})}
            )
        )


__all__ = ["MODEL_CALL_REPLAY", "PROGRAM_STEP_REPLAY", "RESULT_RETRIEVED", "SAME_VERSION_RESULT", "RetrievalLog"]
