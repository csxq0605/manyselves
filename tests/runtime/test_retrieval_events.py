"""Retrieval event projection from a file-backed durable run."""

import json

import pytest

from manyselves.runtime.durable_binding import FileDurableStateStore
from manyselves.runtime.retrievals import (
    MODEL_CALL_REPLAY,
    RESULT_RETRIEVED,
    SAME_VERSION_RESULT,
    RetrievalLog,
)


@pytest.mark.parametrize("rule,source", [(MODEL_CALL_REPLAY, 1), (SAME_VERSION_RESULT, 2)])
def test_retrieval_records_workflow_step_and_versions(tmp_path, rule, source):
    store = FileDurableStateStore(tmp_path)
    log = RetrievalLog(store, run_id="run", workflow_id="flow", version=2)
    log.record(step="child/ask", rule=rule, source_version=source)
    event = json.loads(store.events_path("run").read_text(encoding="utf-8"))
    assert event["kind"] == RESULT_RETRIEVED
    assert event["workflow_id"] == "flow" and event["action_id"] == "child/ask"
    assert event["data"] == {"rule": rule, "version": 2, "source_version": source}


@pytest.mark.asyncio
async def test_agent_retrievals_identify_the_executing_and_source_versions(tmp_path, bus):
    from tests.runtime.durable_helpers import CMD, RUN, Answer, bind

    async def flow(data, ctx):
        for index, key in enumerate(("a", "b", "a")):
            answer = await ctx.ask(
                "answer", {}, agent="writer", conversation=ctx.conversation("writer", key=key),
                prompt="prompt.md", output_model=Answer, step_key=f"ask-{index}",
            )
            assert answer.n == 1

    loops = []
    binding = bind(tmp_path, flow, bus=bus, script=[("submit", [{"n": 1}])], loops=loops)
    await binding.start(CMD, "flow", {})
    await binding.rerun(CMD, RUN)
    await binding.close()
    assert len(loops) == 1
    root = binding.state_store.run_dir(RUN)

    def hits(directory):
        lines = (directory / "workflow-events.jsonl").read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines]
        return [
            (e["workflow_id"], e["action_id"], e["data"]["rule"], e["data"]["version"], e["data"]["source_version"])
            for e in events if e["kind"] == RESULT_RETRIEVED
        ]

    assert hits(root / "versions/v1") == [
        ("flow", "answer", MODEL_CALL_REPLAY, 1, 1),
        ("flow", "answer", SAME_VERSION_RESULT, 1, 1),
    ]
    assert hits(root) == [
        ("flow", "answer", MODEL_CALL_REPLAY, 2, 1),
        ("flow", "answer", MODEL_CALL_REPLAY, 2, 1),
        ("flow", "answer", SAME_VERSION_RESULT, 2, 2),
    ]
