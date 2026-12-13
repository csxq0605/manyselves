"""Legacy steps that name the Run files they read (``@step(files=...)``): replayed by those files' content."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.packkit import step
from manyselves.packkit.errors import PackDefinitionError
from manyselves.runtime.step_memo import RunStepMemo
from tests.packkit.fixtures.files_pack import steps
from tests.packkit.fixtures.files_pack.pack import PACK

START = UUID("60000000-0000-4000-8000-000000000071")


@pytest.fixture(autouse=True)
def _clean():
    steps.CALLS.clear()
    yield
    steps.CALLS.clear()


async def _start(workspace: Path, a: str = "一 二", b: str = "三") -> tuple[Any, str]:
    binding = PACK(workspace=workspace, services=None)
    accepted = await binding.start(START, "count-words", {"a": a, "b": b})
    return binding, accepted["run_id"]


async def _again(workspace: Path, run_id: str, *, b: str | None = None, **options: Any) -> Any:
    run_dir = workspace / "Work/runs" / run_id
    if b is not None:  # the request a version starts with
        started = json.loads((run_dir / "start-input.json").read_text(encoding="utf-8"))
        started["request"]["b"] = b
        (run_dir / "start-input.json").write_text(json.dumps(started, ensure_ascii=False), encoding="utf-8")
    binding = PACK(workspace=workspace, services=None)
    steps.CALLS.clear()
    await binding.rerun(START, run_id, **options)
    return binding


def _line(binding: Any, run_id: str) -> str:
    return next(item["value"] for item in binding.get_outputs(run_id)["outputs"] if item["id"] == "report")["line"]


async def test_a_step_that_names_its_files_runs_again_only_when_they_changed(tmp_path: Path) -> None:
    binding, run_id = await _start(tmp_path)
    assert steps.CALLS == ["write-notes", "count-a", "count-b", "sum-up"]
    assert _line(binding, run_id) == "共 3 个词"

    binding = await _again(tmp_path, run_id)
    assert steps.CALLS == []

    # write-notes has no files: its argument changed, it runs.  Note a is the same: count-a replays although
    # a step before it ran; note b and the counts changed: count-b and sum-up run.
    binding = await _again(tmp_path, run_id, b="三 四 五")
    assert steps.CALLS == ["write-notes", "count-b", "sum-up"]
    assert _line(binding, run_id) == "共 5 个词"


async def test_a_replay_writes_the_step_files_back_and_removes_what_it_removed(tmp_path: Path) -> None:
    _binding, run_id = await _start(tmp_path)
    run_dir = tmp_path / "Work/runs" / run_id
    assert not (run_dir / "notes/old.txt").exists()
    (run_dir / "counts/a.json").unlink()
    (tmp_path / "Outputs/total.txt").unlink()
    # write-notes runs again (the stale note is back); the others replay their files, sum-up its removal.
    await _again(tmp_path, run_id, fresh=["write-notes"])
    assert steps.CALLS == ["write-notes"]
    assert json.loads((run_dir / "counts/a.json").read_text(encoding="utf-8")) == {"words": 2}
    assert (tmp_path / "Outputs/total.txt").read_text(encoding="utf-8") == "3"
    assert not (run_dir / "notes/old.txt").exists()


async def test_replay_key_and_file_diagnostics_use_one_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scans = []
    original = RunStepMemo.run_files

    def observe(self, patterns):
        patterns = tuple(patterns)
        scans.append(patterns)
        return original(self, patterns)

    monkeypatch.setattr(RunStepMemo, "run_files", observe)
    expected = [("notes/a.txt",), ("notes/b.txt",), ("counts/*.json",)]
    _, run_id = await _start(tmp_path)
    assert sorted(scans) == sorted(expected)
    scans.clear()
    await _again(tmp_path, run_id)
    assert steps.CALLS == []
    assert sorted(scans) == sorted(expected)


async def test_why_names_the_file_that_changed(tmp_path: Path) -> None:
    from manyselves.packkit.replay import why

    _binding, run_id = await _start(tmp_path)
    await _again(tmp_path, run_id, b="三 四")
    assert "读的文件 notes/b.txt" in why(tmp_path, run_id, "count-b")
    assert "重放" in why(tmp_path, run_id, "count-a")
    assert "读的文件 counts/b.json" in why(tmp_path, run_id, "sum-up")


def test_base_names_the_version_a_revision_is_based_on(tmp_path: Path) -> None:
    run_dir = tmp_path / "Work/runs/r1"
    (run_dir / "versions/v1/ledger").mkdir(parents=True)
    (run_dir / "versions/v1/ledger/rows.json").write_text("[1]", encoding="utf-8")
    (run_dir / "versions/v2/ledger").mkdir(parents=True)
    (run_dir / "versions/v2/ledger/rows.json").write_text("[2]", encoding="utf-8")
    memo = RunStepMemo(tmp_path, "r1", replay=True)
    assert memo.run_files(["{base}/ledger/rows.json"]) == [("{base}/ledger/rows.json", None)]  # not a revision
    (run_dir / "start-input.json").write_text(json.dumps({"revision": {"base_version": 1}}), encoding="utf-8")
    found = memo.run_files(["{base}/ledger/rows.json", "ledger/*.json"])
    assert [relative for relative, _ in found] == ["versions/v1/ledger/rows.json", "ledger/*.json"]
    assert found[0][1] is not None and found[1][1] is None


@pytest.mark.parametrize("files", [("/etc/passwd",), ("../other/x.json",), ("ledger/{base}/x.json",), ("{run}/x",)])
def test_files_are_inside_the_run(files: tuple[str, ...]) -> None:
    with pytest.raises(PackDefinitionError, match="PK034"):
        step(id="bad", legacy_files=True, files=files)(lambda: None)


def test_files_only_for_legacy_steps() -> None:
    with pytest.raises(PackDefinitionError, match="PK034"):
        step(id="bad", files=("a.json",))(lambda: None)


async def test_the_trace_finds_a_file_a_step_reads_without_naming_it(tmp_path: Path, monkeypatch) -> None:
    from manyselves.packkit.file_trace import trace_run_files

    with trace_run_files(tmp_path) as trace:
        await _start(tmp_path)
    assert trace.undeclared() == {}
    assert {call.step for call in trace.calls} == {"count-a", "count-b", "sum-up"}

    monkeypatch.setattr(steps.count_b, "files", ("notes/a.txt",))
    other = tmp_path / "other"
    with trace_run_files(other) as trace:
        await _start(other)
    assert trace.undeclared() == {"count-b": ["读 notes/b.txt"]}


def test_the_trace_counts_a_file_read_before_the_step_rewrites_it(tmp_path: Path) -> None:
    import tempfile

    from manyselves.packkit import file_trace

    run_dir = (tmp_path / "Work/runs/r1").resolve()
    run_dir.mkdir(parents=True)
    (run_dir / "hints.json").write_text("{}", encoding="utf-8")
    with file_trace.trace_run_files(tmp_path) as trace:
        call = file_trace._Call("t", "s", (), run_dir)
        trace.calls.append(call)
        token = file_trace._CURRENT.set(call)
        try:
            # Read and then rewritten (hints added up): what it held before is an input.
            (run_dir / "hints.json").read_text(encoding="utf-8")
            (run_dir / "hints.json").write_text('{"a": 1}', encoding="utf-8")
            # Written and then read, a temporary file too: the step's own.
            (run_dir / "own.json").write_text("{}", encoding="utf-8")
            (run_dir / "own.json").read_text(encoding="utf-8")
            with tempfile.NamedTemporaryFile(dir=run_dir, prefix=".part-", delete=False) as handle:
                handle.write(b"x")
            Path(handle.name).read_bytes()
        finally:
            file_trace._CURRENT.reset(token)
    assert trace.undeclared() == {"s": ["读 hints.json"]}
