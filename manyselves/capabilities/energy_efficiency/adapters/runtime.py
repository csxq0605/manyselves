"""The start's freezing of the person's files, and the folders the run keeps frozen.

The start (``start.py``) refuses a source run that did not complete and
copies the register a person changed into the run; ``FROZEN`` names the
folders the pack declares frozen (``pack.py``) and the site keeps by
content (``steps/site.py``).
"""

from __future__ import annotations

import shutil
from pathlib import Path

from manyselves.kernel.workflow.models import WorkflowStatus
from manyselves.runtime.state_store import FileWorkflowStateStore

from ..domain.diagnosis_assume import PERSON_REGISTER, register_from_book
from ..domain.store import run_dir

FROZEN = ("energy-inputs", PERSON_REGISTER)


def _project_file(workspace: Path, name: str) -> Path:
    root = Path(workspace).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"not a project file: {name}")
    return path


def _source_completed(workspace: Path, source_run_id: str) -> None:
    """Refuse a candidates run the runtime recorded as not completed."""

    try:
        state = FileWorkflowStateStore(workspace).load(source_run_id)
    except FileNotFoundError:
        return  # steps run outside the runtime (tests, tools) keep no state
    if state.status != WorkflowStatus.COMPLETED:
        raise ValueError(f"run {source_run_id} did not complete ({state.status}); its register is not final")


def _freeze_register(workspace: Path, run_id: str, name: str) -> None:
    """Copy the register a person changed into the run; a book without one, or one that does not read, refuses the start."""

    source = _project_file(workspace, name)
    if not register_from_book(source)["assumptions"]:
        raise ValueError(f"{name} 的假设表没有一条假设")
    folder = run_dir(workspace, run_id) / PERSON_REGISTER
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / source.name).is_file():
        shutil.copy2(source, folder / source.name)


__all__ = ["FROZEN"]
