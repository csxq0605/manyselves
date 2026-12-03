"""A rate-limited review stops the report; resuming does not ask the other reviews again.

The joint review is a Map that records failed items (``errors_variable``).
Before failure kinds, a rate limit on one review was recorded as a failed
item and the report was delivered without that review.  Now an outage stops
the Run, resumable; the resume asks only the review that did not finish.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting import CAPABILITY_FILE
from manyselves.capabilities.distribution_reporting.runtime.ledger_report import (
    ledger_report_tool_implementations,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import ReportRequest
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.generic_binding import GenericCapabilityRuntimeBinding
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.run_failure import describe_failure
from manyselves.runtime.services import RuntimeServicesView
from tests.capabilities.distribution_reporting.support import (
    write_role_skill_fixture,
)
from tests.capabilities.distribution_reporting.test_ledger_report import (
    _answer,
    _evidence,
    _input_of,
    _task,
)
from tests.runtime.scripted_loop import ScriptedLoop

RUN_ID = "report-ledger-outage"
RATE_LIMITED = ("error", "请求频率受限（429）：Error code: 429", {"category": "rate_limit", "retryable": True})


@pytest.mark.asyncio
async def test_a_rate_limited_review_stops_the_run_and_resume_asks_only_it(tmp_path: Path) -> None:
    write_role_skill_fixture(tmp_path)
    evidence = _evidence()
    evidence_path = tmp_path / f"Work/runs/{RUN_ID}/preparation/evidence.jsonl"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text("".join(item.model_dump_json() + "\n" for item in evidence), encoding="utf-8")
    state = {
        "run_id": RUN_ID,
        "request": ReportRequest(instruction="写一份完整报告。").model_dump(mode="json"),
        "evidence_items": [item.model_dump(mode="json") for item in evidence],
        "photo_assets": [],
    }
    reviews: Counter[str] = Counter()
    turns: Counter[str] = Counter()
    seen: list[str] = []

    def answer(message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        turns[task] += 1
        if task == "review-joint":
            review_id = str(_input_of(message.content).get("review_id"))
            reviews[review_id] += 1
            if review_id not in seen:
                seen.append(review_id)
            # Not the Map's lead: the others are under way when it fails.
            if len(seen) > 1 and review_id == seen[1] and reviews[review_id] == 1:
                return RATE_LIMITED
        return _answer(message)

    bus = MessageBus()

    def build(**kwargs: Any) -> ScriptedLoop:
        return ScriptedLoop(bus, answer, kwargs)

    binding = GenericCapabilityRuntimeBinding(
        capability_file=CAPABILITY_FILE,
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path, bus=bus, active_provider=object(),
            agent_defaults=AgentDefaults(), global_knowledge_root=None,
        ),
        tool_implementations=ledger_report_tool_implementations(
            tmp_path, input_snapshot=None, snapshot_content=None
        ),
        loop_builder=build,
        start_input=lambda run_id, workflow_id, values: {"state": values},
    )
    binding.entrypoints = (*binding.entrypoints, "report-ledger")
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        command = UUID("60000000-0000-4000-8000-000000000011")
        with pytest.raises(Exception, match="map review stopped at item"):
            await binding.start(command, "report-ledger", state)
        run_id = f"report-ledger-{command.hex}"
        stopped = binding.get_run(run_id)
        assert stopped["run"]["status"] == "failed"
        plan = binding._load_plan(run_id)  # noqa: SLF001 - the stored plan, as the supervisor reads it
        failure = describe_failure(plan, stopped["state"])
        assert failure is not None
        assert (failure.category, failure.retryable) == ("temporary", True)
        failing = seen[1]
        assert any(f"review[{failing}]" in part for part in failure.path), failure.path
        before = Counter(turns)
        asked = Counter(reviews)
        finished = {key for key in asked if key != failing}
        assert finished  # other reviews had been answered when it stopped

        await binding.resume(UUID("60000000-0000-4000-8000-000000000012"), run_id)
        await binding.close()
    finally:
        bus.shutdown()
        await bus_task

    run = binding.get_run(run_id)
    assert run["run"]["status"] == "completed", run["state"].get("error")
    # The stopped review is asked once more; no review answered before is asked again.
    assert reviews[failing] == 2
    assert {key: reviews[key] for key in finished} == {key: asked[key] for key in finished}
    # Nothing that finished before the stop reached the model again.
    for task, count in before.items():
        if task != "review-joint":
            assert turns[task] >= count
    assert turns["judge-module"] == before["judge-module"]
    result = json.loads(json.dumps(binding.get_outputs(run_id)["outputs"], default=str))
    assert any(item["id"] == "result" for item in result)
    errors = run["state"]["variables"].get("review_errors")
    assert not errors
