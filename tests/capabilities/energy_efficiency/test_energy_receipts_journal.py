"""The judging tools' receipts kept with the model's journaled Tool calls.

Same numbering and quota as before, but they survive a restart, a re-executed
run starts its own, and a checked replay brings them back unchanged.  Since
E5 the diagnosis calls the stateless Tools instead; the desk's segments are
the judging's, given here a diagnosis run's data and two segments of 8 calls.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from manyselves.capabilities.energy_efficiency.adapters.runtime import _receipt_journal
from manyselves.capabilities.energy_efficiency.domain.desk import ProbeDesk
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import load_base
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, write_json
from manyselves.kernel.definitions import ToolDefinition
from manyselves.kernel.ports import ToolInvocationOutcome
from manyselves.runtime.tool_journal import ToolJournal, TurnJournal
from tests.capabilities.energy_efficiency.test_energy_diagnosis import _run

RECORDS = ToolDefinition(
    id="energy-read-records", version="0.1.0", description="records",
    implementation="capability:energy-efficiency:energy-read-records",
    input_contract="energy-records-request", output_contract="energy-tool-receipt",
    side_effect="pure_read",
)


async def _records(turn: TurnJournal, desk: ProbeDesk, values: dict[str, Any]) -> dict[str, Any]:
    async def invoke() -> ToolInvocationOutcome:
        return ToolInvocationOutcome(result=desk.records(values))

    outcome = await turn.call(RECORDS, values, invoke)
    return outcome.result


@pytest.mark.asyncio
async def test_receipts_follow_the_journal_of_the_run_version(tmp_path: Path) -> None:
    _script, _summary, run_dir = await _run(tmp_path, "questions", extra_column=True)
    run_id = run_dir.name
    table = next(entry for entry in load_base(SiteData(tmp_path, run_id))["unread_columns"] if entry["not_read"] == ["工单状态"])
    asked = {"run_id": run_id, "key": "ask-Q1", "table": table["id"], "columns": ["工单状态"]}
    shutil.rmtree(run_dir / "journal", ignore_errors=True)
    for key in ("ask-Q1", "ask-Q2"):  # the segments' briefs, as the judging writes them
        write_json(SiteData(tmp_path, run_id).path(f"analysis/briefs/{key}.json"), {"key": key, "run_id": run_id, "tool_quota": {"limit": 8}})

    desk = ProbeDesk(tmp_path, journal=_receipt_journal(tmp_path))
    journal = ToolJournal(run_dir, run_id)
    turn = journal.begin_turn("conversation-q1")
    first = await _records(turn, desk, asked)
    second = await _records(turn, desk, {**asked, "columns": ["没有这列"]})
    other = await _records(turn, desk, {**asked, "key": "ask-Q2"})

    # Numbered per segment, as the model has always seen them.
    assert (first["receipt"], second["receipt"], other["receipt"]) == ("R1", "R2", "R1")
    assert second["state"] == "failed" and first["quota"]["used"] == 1 and second["quota"]["used"] == 2
    # The program's checks read them from the run, so a restart loses nothing.
    restarted = ProbeDesk(tmp_path, journal=_receipt_journal(tmp_path))
    assert [entry["receipt"] for entry in restarted.receipts(run_id, "ask-Q1")] == ["R1", "R2"]
    assert restarted.receipts(run_id, "ask-Q1")[0]["request"]["columns"] == ["工单状态"]

    # A checked replay: the scratch call counts what is already there and writes nothing until it is kept.
    scratch = journal.begin_turn("conversation-q1-review", scratch=True)
    again = await _records(scratch, desk, asked)
    assert again["receipt"] == "R3"
    assert len(desk.receipts(run_id, "ask-Q1")) == 2
    scratch.commit()
    assert [entry["receipt"] for entry in desk.receipts(run_id, "ask-Q1")] == ["R1", "R2", "R3"]

    # A re-executed run archives the version's journal: the next version starts at R1 with a full quota.
    (run_dir / "versions" / "v1").mkdir(parents=True)
    (run_dir / "journal").rename(run_dir / "versions" / "v1" / "journal")
    assert desk.receipts(run_id, "ask-Q1") == []
    fresh = await _records(ToolJournal(run_dir, run_id).begin_turn("conversation-q1"), desk, asked)
    assert fresh["receipt"] == "R1" and fresh["quota"]["used"] == 1


def test_without_a_journaled_call_the_desk_keeps_receipts_in_memory(tmp_path: Path) -> None:
    desk = ProbeDesk(tmp_path, journal=_receipt_journal(tmp_path))
    answer = desk.records({"run_id": "missing-run", "key": "ask-Q1", "table": "COL-1", "columns": ["x"]})
    assert answer["state"] == "failed" and answer["receipt"] is None
