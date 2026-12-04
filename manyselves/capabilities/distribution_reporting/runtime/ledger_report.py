"""full-report's YAML part on the pack's binding: its Tools, start and rerun.

full-report and its judgment ledger are still file-defined (``legacy.yaml``);
the pack (``pack.py``) runs them with the Python implementations of the
Tools they reach and these start and rerun hooks.  Its front half
(preparation, evidence readiness, photo reading) is written in Python.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .entrypoint_tools import build_public_entrypoint_tool_implementations
from .input_snapshot import RunInputSnapshotStore
from .ledger_tools import LedgerTools
from .models.reporting import ReportRequest, ReportRevision
from .public_entrypoints import project_public_entrypoint_input
from .run_taxonomy import bind_run_taxonomy


def ledger_report_tool_implementations(
    workspace: Path,
    *,
    global_knowledge_root: Path | None = None,
) -> dict[str, Any]:
    # Every call reads chapter 2's tree from the run it serves.
    return bind_run_taxonomy({
        **build_public_entrypoint_tool_implementations(),
        **LedgerTools(workspace, global_knowledge_root=global_knowledge_root).implementations(),
    }, workspace)


def ledger_report_start_input(workspace: Path):
    def start_input(run_id: str, workflow_id: str, values: Any) -> dict[str, Any]:
        request = project_public_entrypoint_input(workflow_id, run_id, values)
        if not isinstance(request, ReportRequest):
            raise ValueError(f"{workflow_id} does not take a report request")
        RunInputSnapshotStore(workspace).freeze(run_id)
        return {"request": request, "run-id": run_id}

    return start_input


# The frozen inputs stay with the run; a revision with new files re-freezes them.
KEPT_ON_RERUN = ("input-snapshot.json", "frozen-project")


def ledger_report_rerun_input(workspace: Path):
    """Initial variables for running a report again under the same run id.

    Without revision values the report runs again from its saved start
    input: the request and, when the archived version was a revision, that
    same revision on its original base version.  This is how a revision
    interrupted and executed again after its definitions or code changed
    stays a revision; its frozen inputs are kept in place on rerun.
    With revision values it becomes a revision of the version just archived.  The
    request stays exactly as it was and the revision goes in its own
    variable, read only by the ledger, so every step before the ledger sees
    the same input and is skipped; with ``new_inputs`` the project's current
    files are frozen again for this version, and the steps that read them
    run again.
    """

    def rerun_input(
        run_id: str,
        workflow_id: str,
        values: Any,
        previous: dict[str, Any],
        archive: Path,
    ) -> dict[str, Any]:
        request = previous.get("request")
        if not isinstance(request, dict):
            raise ValueError(f"run {run_id} has no saved report request")
        request = ReportRequest.model_validate(request).model_dump(mode="json")
        if values is None:
            saved = previous.get("revision")
            if saved is None:
                return {"request": request, "run-id": run_id}
            # The same revision again, on the base version it was made from.
            revision = ReportRevision.model_validate(saved)
            return {"request": request, "run-id": run_id, "revision": revision.model_dump(mode="json")}
        if not (archive / "ledger" / "judgments.json").is_file():
            raise ValueError(
                f"run {run_id} has no finished ledger to revise; resume or run it again first"
            )
        revision = ReportRevision.model_validate(
            {**dict(values), "base_version": _version_number(archive)}
        )
        if revision.new_inputs:
            # The base version keeps the inputs it was made from.
            for name in KEPT_ON_RERUN:
                source = Path(workspace) / "Work/runs" / run_id / name
                if source.exists():
                    shutil.move(str(source), str(archive / name))
            RunInputSnapshotStore(workspace).freeze(run_id)
        del workflow_id
        return {"request": request, "run-id": run_id, "revision": revision.model_dump(mode="json")}

    return rerun_input


def _version_number(archive: Path) -> int:
    digits = archive.name.removeprefix("v")
    if not digits.isdigit():
        raise ValueError(f"not a version directory: {archive}")
    return int(digits)


__all__ = [
    "KEPT_ON_RERUN",
    "ledger_report_rerun_input",
    "ledger_report_start_input",
    "ledger_report_tool_implementations",
]
