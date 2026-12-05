"""A replayed step puts back only the files that no longer hold its bytes.

A file that still holds them stays the file it is: replacing it would give it
a new identity (inode, modification time), and a content store blob is
trusted by its identity, so a later step that issues the blob's handle again
would find the handle naming another file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.kernel.ports import ToolInvocationOutcome
from manyselves.runtime.step_memo import RunStepMemo

RUN_ID = "run-1"


class _Step:
    definition = None

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.calls = 0

    def invoke(self, arguments: Any, *, task_id: str) -> ToolInvocationOutcome:
        self.calls += 1
        (self.workspace / "Work/content/blob").write_bytes(b"photo bytes")
        (self.workspace / f"Work/runs/{RUN_ID}/report.txt").write_text("result", encoding="utf-8")
        return ToolInvocationOutcome(status="ok", result={"done": True})


async def test_replay_leaves_a_file_that_holds_the_steps_bytes_as_it_is(tmp_path: Path) -> None:
    (tmp_path / "Work/content").mkdir(parents=True)
    (tmp_path / f"Work/runs/{RUN_ID}").mkdir(parents=True)
    await RunStepMemo(tmp_path, RUN_ID, replay=False).invoke(_Step(tmp_path), {"x": 1}, task_id="ingest")
    blob = tmp_path / "Work/content/blob"
    report = tmp_path / f"Work/runs/{RUN_ID}/report.txt"
    identity = (blob.stat().st_ino, blob.stat().st_mtime_ns)
    report.write_text("edited", encoding="utf-8")

    again = _Step(tmp_path)
    memo = RunStepMemo(tmp_path, RUN_ID, replay=True)
    outcome = await memo.invoke(again, {"x": 1}, task_id="ingest")

    assert again.calls == 0 and outcome.reused is True
    assert (blob.stat().st_ino, blob.stat().st_mtime_ns) == identity
    assert report.read_text(encoding="utf-8") == "result"
