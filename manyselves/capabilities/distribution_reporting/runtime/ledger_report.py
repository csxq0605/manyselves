"""full-report's request and revisions, and the ledger's functions bound for the pack's steps.

Starting a Run of full-report projects its public form into the report
request and freezes the project's files; executing it again reads the
saved request and either keeps the revision the previous version was or
makes a revision of it (``start.py`` calls these from ``Pack.start`` and
``Pack.rerun``).  The judgment ledger's program steps call the functions
``ledger_report_tool_implementations`` binds.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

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
    return bind_run_taxonomy(
        LedgerTools(workspace, global_knowledge_root=global_knowledge_root).implementations(), workspace
    )


# The frozen inputs stay with the run; a revision with new files re-freezes them.
KEPT_ON_RERUN = ("input-snapshot.json", "frozen-project")


def report_request(workspace: Path, run_id: str, values: Any, *, again: bool = False) -> ReportRequest:
    """The report request a Run of full-report reads.

    Started, the public form is projected into it and the project's files
    are frozen for the Run; executed again in place, it is the request the
    Run saved, and the frozen inputs stay as they are.
    """

    if again:
        if not isinstance(values, dict):
            raise ValueError(f"run {run_id} has no saved report request")
        return ReportRequest.model_validate(values)
    request = project_public_entrypoint_input("full-report", run_id, values)
    RunInputSnapshotStore(workspace).freeze(run_id)
    return request


def report_revision(
    workspace: Path,
    run_id: str,
    values: Any,
    previous: Any,
    archive: Path,
) -> dict[str, Any] | None:
    """The revision a report is executed again as, or None.

    Without revision values the report runs again as the previous version
    was: when that version was a revision, the same revision on its original
    base version.  This is how a revision interrupted and executed again
    after its definitions or code changed stays a revision; its frozen
    inputs are kept in place.  With revision values it becomes a revision
    of the version just archived.  The request stays exactly as it was and
    the revision is a variable of its own, read only by the ledger, so
    every step before the ledger sees the same input and is skipped; with
    ``new_inputs`` the project's current files are frozen again for this
    version, and the steps that read them run again.
    """

    if values is None:
        if previous is None:
            return None
        # The same revision again, on the base version it was made from.
        return ReportRevision.model_validate(previous).model_dump(mode="json")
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
    return revision.model_dump(mode="json")


def _version_number(archive: Path) -> int:
    digits = archive.name.removeprefix("v")
    if not digits.isdigit():
        raise ValueError(f"not a version directory: {archive}")
    return int(digits)


__all__ = [
    "KEPT_ON_RERUN",
    "ledger_report_tool_implementations",
    "report_request",
    "report_revision",
]
