"""A Run's frozen inputs (``manyselves.runtime.input_snapshot``)."""

from __future__ import annotations

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path


def test_run_input_snapshot_serializes_project_paths_as_canonical_refs() -> None:
    from manyselves.runtime.input_snapshot import FrozenProjectFile

    project_path = Path("Inputs") / "S2-1重点用能单位.xlsx"
    frozen = FrozenProjectFile(
        logical_ref=project_path,
        snapshot_ref=Path("Work/runs/reporting-1/frozen-project") / project_path,
        sha256="a" * 64,
        size=1,
        blob_ref=Path("Work/content/sha256/aa") / ("a" * 64),
        trusted_handle_ref=Path("Work/trusted-handles/handle.json"),
    )

    assert frozen.model_dump(mode="json") == {
        "logical_ref": "Inputs/S2-1重点用能单位.xlsx",
        "snapshot_ref": (
            "Work/runs/reporting-1/frozen-project/Inputs/"
            "S2-1重点用能单位.xlsx"
        ),
        "sha256": "a" * 64,
        "size": 1,
        "blob_ref": f"Work/content/sha256/aa/{'a' * 64}",
        "trusted_handle_ref": "Work/trusted-handles/handle.json",
    }
    assert isinstance(frozen.model_dump(mode="python")["logical_ref"], Path)

    restored = FrozenProjectFile.model_validate(
        {
            **frozen.model_dump(mode="json"),
            "logical_ref": r"Inputs\S2-1重点用能单位.xlsx",
            "snapshot_ref": (
                r"Work\runs\reporting-1\frozen-project\Inputs"
                r"\S2-1重点用能单位.xlsx"
            ),
        }
    )
    assert restored.model_dump(mode="json")["logical_ref"] == (
        "Inputs/S2-1重点用能单位.xlsx"
    )


def test_a_frozen_run_reads_the_files_as_they_were_at_the_start(tmp_path: Path) -> None:
    from manyselves.runtime.input_snapshot import RunInputSnapshotStore

    (tmp_path / "Inputs" / "sub").mkdir(parents=True)
    (tmp_path / "Inputs" / "sub" / "表.xlsx").write_bytes(b"first")
    (tmp_path / "Knowledge").mkdir()
    (tmp_path / "Knowledge" / "kb.md").write_text("知识", encoding="utf-8")
    (tmp_path / "Other.txt").write_text("not frozen", encoding="utf-8")
    store = RunInputSnapshotStore(tmp_path)

    snapshot = store.freeze("run-1", ("Inputs", "Knowledge"))
    (tmp_path / "Inputs" / "sub" / "表.xlsx").write_bytes(b"changed after the start")

    assert [item.logical_ref.as_posix() for item in snapshot.files] == ["Inputs/sub/表.xlsx", "Knowledge/kb.md"]
    assert store.freeze("run-1", ("Inputs", "Knowledge")) == snapshot == store.load("run-1")
    frozen = tmp_path / snapshot.resolve(Path("Inputs/sub/表.xlsx"))
    assert frozen.read_bytes() == b"first"
    assert snapshot.scope_root(tmp_path, "Inputs") / "sub" / "表.xlsx" == frozen
