"""The Run's store: values by content, names per version."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from manyselves.runtime.run_store import (
    RunStore,
    StoredRef,
    StoreMissingError,
    delivered,
    recording,
)


def test_the_same_content_is_kept_once_and_read_back_in_its_order(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    first = store.put({"b": 1, "a": [1, 2]}, type_name="m:T")
    again = store.put({"b": 1, "a": [1, 2]}, type_name="m:T")
    assert first == again and first.sha.startswith("sha256:")
    assert len(list((tmp_path / "store" / "objects").rglob("*.json"))) == 1
    # A step reads a value with its keys in the order it was handed over, as from the flow state.
    assert list(store.get(first)) == ["b", "a"]
    assert store.get(first.as_json()) == store.get(first)
    assert store.put({"a": [1, 2], "b": 1}, type_name="m:T") != first
    with pytest.raises(StoreMissingError):
        store.get(StoredRef("sha256:" + "0" * 64, "m:T", 1))


def test_a_write_leaves_no_half_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = RunStore(tmp_path)

    def broken(source: str, target: str) -> None:
        raise OSError("killed")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        store.put({"x": 1}, type_name="m:T")
    assert not list((tmp_path / "store").rglob("*.json"))


def test_names_are_one_publisher_each_and_their_digest_ignores_order(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    a, b = store.put(1, type_name="m:A"), store.put(2, type_name="m:B")
    store.publish("a", a, by="make-a", scope="", version=1)
    store.publish("b", b, by="make-b", scope="", version=1)
    assert store.entry("a") == a
    assert store.entries_digest(["a", "b"]) == store.entries_digest(["b", "a"]) == store.entries_digest()
    assert store.entries_digest(["a"]) != store.entries_digest(["b"])
    store.publish("a", a, by="make-a", scope="", version=1)  # the same step again (a resume, a replay)
    with pytest.raises(StoreMissingError):
        store.publish("a", b, by="other", scope="", version=1)
    with pytest.raises(StoreMissingError):
        store.entry("c")
    assert json.loads((tmp_path / "store" / "entries.json").read_text(encoding="utf-8"))["b"]["by"] == "make-b"


def test_a_recording_sees_what_a_step_published_and_delivered(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    with recording() as seen:
        store.publish("a", store.put(1, type_name="m:A"), by="make-a", scope="", version=1)
        delivered(store, "Outputs/x.txt", b"hello")
    assert list(seen.publishes) == ["a"]
    assert store.get_blob(seen.artifacts["Outputs/x.txt"]) == b"hello"


def test_kept_files_read_as_one_folder_per_content(tmp_path: Path) -> None:
    source = tmp_path / "run"
    (source / "energy" / "series").mkdir(parents=True)
    (source / "energy" / "series" / "M1.csv").write_text("t,kwh\n", encoding="utf-8")
    (source / "inputs.json").write_text("{}", encoding="utf-8")
    store = RunStore(tmp_path / "run")
    files = store.keep_files({"energy/series/M1.csv": source / "energy" / "series" / "M1.csv",
                              "inputs.json": source / "inputs.json"})
    folder = store.folder(files)
    assert (folder / "energy" / "series" / "M1.csv").read_text(encoding="utf-8") == "t,kwh\n"
    assert store.folder(dict(reversed(list(files.items())))) == folder  # the same content, the same folder
    # The run's files change after: what was kept does not.
    (source / "energy" / "series" / "M1.csv").write_text("t,kwh\n1,2\n", encoding="utf-8")
    assert (folder / "energy" / "series" / "M1.csv").read_text(encoding="utf-8") == "t,kwh\n"
    changed = store.keep_files({"energy/series/M1.csv": source / "energy" / "series" / "M1.csv"})
    assert store.folder(changed) != folder
    with pytest.raises(StoreMissingError):
        store.keep_files({"../outside.csv": source / "inputs.json"})
    with pytest.raises(StoreMissingError):
        store.folder({"lost.csv": "sha256:" + "0" * 64})
