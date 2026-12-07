from pathlib import Path

import pytest

from manyselves.runtime.file_lock import lock_file
from manyselves.runtime.files import (
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    exclusive_lock,
)


def test_a_file_is_replaced_whole_and_leaves_no_temporary(tmp_path: Path) -> None:
    path = tmp_path / "run" / "data.json"
    atomic_write_bytes(path, b"old")
    atomic_write_json(path, {"b": 1, "a": "电"}, sort_keys=True)

    assert path.read_text(encoding="utf-8") == '{\n  "a": "电",\n  "b": 1\n}\n'
    assert atomic_write_text(tmp_path / "note.txt", "一行\n").read_text(encoding="utf-8") == "一行\n"
    assert sorted(p.name for p in path.parent.iterdir()) == ["data.json"]


def test_a_write_that_fails_keeps_the_old_content(tmp_path: Path) -> None:
    path = tmp_path / "data.txt"
    atomic_write_text(path, "old")

    with pytest.raises(TypeError):
        atomic_write_text(path, b"not text")  # type: ignore[arg-type]

    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["data.txt"]


def test_the_lock_is_held_against_another_holder(tmp_path: Path) -> None:
    lock = tmp_path / "locks" / "one.lock"
    with exclusive_lock(lock):
        with lock.open("a+", encoding="utf-8") as other, pytest.raises(BlockingIOError):
            lock_file(other, blocking=False)
    with lock.open("a+", encoding="utf-8") as other:
        lock_file(other, blocking=False)
