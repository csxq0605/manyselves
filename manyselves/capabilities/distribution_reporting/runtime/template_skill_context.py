"""One authority boundary and frozen-input reader for all template Skill users."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from manyselves.runtime.input_snapshot import RunInputSnapshotStore


def resolve_template_inputs(workspace: Path, state: Mapping[str, Any], logical_refs: list[Path]) -> dict[Path, Path]:
    """Resolve a whole package using one read of the existing frozen manifest."""
    workspace = Path(workspace)
    run_id = state.get("run_id")
    if run_id and (workspace / f"Work/runs/{run_id}/input-snapshot.json").is_file():
        snapshot = RunInputSnapshotStore(workspace).load(run_id)
        return {ref: workspace / snapshot.resolve(ref) for ref in logical_refs}
    return {ref: workspace / ref for ref in logical_refs}


