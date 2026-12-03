"""Tool calls of model turns: recorded with receipts, replayed when they still answer."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import DefinitionKind, DefinitionRegistry, ToolDefinition
from manyselves.kernel.ports import ToolInvocationOutcome
from manyselves.runtime.agent_execution import AgentExecutionService
from manyselves.runtime.definition_agent import DefinitionAgentInvoker
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.run_failure import BusinessError
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.tool_adapter import CapabilityToolAdapterFactory
from manyselves.runtime.tool_journal import (
    Budget,
    RejectedCall,
    ToolJournal,
    current_scope,
    current_tool_call,
    read_entries,
    scope,
)
from tests.runtime.scripted_loop import ScriptedLoop
from tests.runtime.test_definition_agent import RUN_ID, _conversation, _definitions, _task

RUN_DIR = Path("Work") / "runs" / RUN_ID


class JournalHarness:
    """A scripted model, a ``lookup`` Tool whose answers can be changed, and a journal."""

    def __init__(self, tmp_path: Path, script: list[Any], *, side_effect: str = "pure_read") -> None:
        self.tmp_path = tmp_path
        self.bus = MessageBus()
        self.script = script
        self.loops: list[ScriptedLoop] = []
        self.lookups: list[dict[str, Any]] = []
        self.suffix = ""
        registry, contracts = _definitions()
        lookup = registry.require(DefinitionKind.TOOL, "lookup")
        replaced = DefinitionRegistry()
        for definition in registry.all():
            if definition is lookup:
                definition = lookup.model_copy(
                    update={"side_effect": side_effect, "reuse_result": False}
                )
            replaced.register(definition)
        self.registry = replaced
        self.contracts = contracts

        def lookup_tool(arguments: dict[str, Any]) -> dict[str, Any]:
            self.lookups.append(arguments)
            call = current_tool_call()
            if call is not None:
                call.keep({"seen_receipt": call.receipt, "earlier": len(call.history())})
            return {"answer": arguments["text"].upper() + self.suffix}

        self.factory = CapabilityToolAdapterFactory("neutral", {"lookup": lookup_tool}, contracts)
        self.services = RuntimeServicesView(
            workspace=tmp_path,
            bus=self.bus,
            active_provider=object(),
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        )

    def invoker(self, *, journal: bool = True) -> DefinitionAgentInvoker:
        def build(**kwargs: Any) -> ScriptedLoop:
            loop = ScriptedLoop(self.bus, self.script, kwargs)
            self.loops.append(loop)
            return loop

        return DefinitionAgentInvoker(
            self.services,
            workflow_id="neutral",
            run_id=RUN_ID,
            definitions=self.registry,
            contracts=self.contracts,
            tool_factory=self.factory.build,
            execution=AgentExecutionService(self.bus, timeout=2),
            loop_builder=build,
            journal=ToolJournal(self.tmp_path / RUN_DIR, RUN_ID) if journal else None,
        )

    @property
    def agent(self):
        return self.registry.require("agent", "answerer")

    def archive(self, name: str) -> None:
        """Move the version's own files aside, as an in-place re-execution does."""

        run_dir = self.tmp_path / RUN_DIR
        target = run_dir / "versions" / name
        target.mkdir(parents=True)
        for part in ("agent-results", "conversations", "journal"):
            if (run_dir / part).exists():
                (run_dir / part).rename(target / part)


async def _with_bus(harness: JournalHarness, steps):
    bus_task = asyncio.create_task(harness.bus.process_queue())
    try:
        return await steps()
    finally:
        harness.bus.shutdown()
        await bus_task


def _two_lookups(answer: str = "A B") -> tuple:
    return (
        "tools_then_submit",
        [("lookup", {"text": "a"}), ("lookup", {"text": "b"})],
        [{"answer": answer}],
    )


async def _ask(harness: JournalHarness, conversation=None, *, journal: bool = True):
    invoker = harness.invoker(journal=journal)
    try:
        return await invoker.invoke(
            harness.agent, _task(tools=["lookup"]), {"text": "q"},
            conversation or _conversation("a"), task_id="ask",
        )
    finally:
        await invoker.close()


def _calls(harness: JournalHarness) -> list[dict[str, Any]]:
    return read_entries(harness.tmp_path / RUN_DIR)


@pytest.mark.asyncio
async def test_tool_calls_are_recorded_with_receipts_and_kept_details(tmp_path):
    harness = JournalHarness(tmp_path, [_two_lookups()])

    outcome = await _with_bus(harness, lambda: _ask(harness))

    assert outcome.status == "ok"
    calls = _calls(harness)
    assert [call["receipt"] for call in calls] == ["R1", "R2"]
    assert [call["state"] for call in calls] == ["ok", "ok"]
    assert calls[1]["result"] == {"answer": "B"}
    assert calls[1]["detail"] == {"seen_receipt": "R2", "earlier": 1}
    memo = list((tmp_path / RUN_DIR / "agent-memo").glob("*.json"))
    assert len(memo) == 1
    record = json.loads(memo[0].read_text(encoding="utf-8"))
    assert [call["receipt"] for call in record["tool_calls"]["calls"]] == ["R1", "R2"]


@pytest.mark.asyncio
async def test_a_tool_turn_is_replayed_after_re_execution_without_the_model(tmp_path):
    harness = JournalHarness(tmp_path, [_two_lookups()])

    async def steps():
        first = await _ask(harness)
        recorded = _calls(harness)
        harness.archive("v1")
        again = await _ask(harness)
        return first, recorded, again

    first, recorded, again = await _with_bus(harness, steps)

    assert again.status == "ok" and again.result == first.result
    assert len(harness.loops) == 1  # the model was not asked again
    assert len(harness.lookups) == 4  # each call executed once more, to compare
    replayed = _calls(harness)
    strip = lambda calls: [{k: v for k, v in c.items() if k != "seq"} for c in calls]  # noqa: E731
    assert strip(replayed) == strip(recorded)


@pytest.mark.asyncio
async def test_a_tool_answering_differently_sends_the_turn_to_the_model(tmp_path):
    harness = JournalHarness(tmp_path, [_two_lookups(), _two_lookups("new")])

    async def steps():
        await _ask(harness)
        harness.archive("v1")
        harness.suffix = "!"  # the data the Tool reads changed
        return await _ask(harness)

    again = await _with_bus(harness, steps)

    assert again.result == {"answer": "new"}
    assert len(harness.loops) == 2
    # One check call (it already disagreed), then the model's two calls.
    assert len(harness.lookups) == 2 + 1 + 2
    calls = _calls(harness)
    assert [call["receipt"] for call in calls] == ["R1", "R2"]  # the check wrote nothing
    assert calls[0]["result"] == {"answer": "A!"}


@pytest.mark.asyncio
async def test_without_a_journal_a_tool_turn_is_not_replayed(tmp_path):
    harness = JournalHarness(tmp_path, [_two_lookups(), _two_lookups()])

    async def steps():
        await _ask(harness, journal=False)
        harness.archive("v1")
        return await _ask(harness, journal=False)

    await _with_bus(harness, steps)

    assert len(harness.loops) == 2
    assert _calls(harness) == []


@pytest.mark.asyncio
async def test_a_turn_using_a_tool_that_is_not_a_pure_read_is_not_replayed(tmp_path):
    harness = JournalHarness(
        tmp_path, [_two_lookups(), _two_lookups()], side_effect="run_local_write"
    )

    async def steps():
        await _ask(harness)
        harness.archive("v1")
        return await _ask(harness)

    await _with_bus(harness, steps)

    assert len(harness.loops) == 2


@pytest.mark.asyncio
async def test_a_fork_goes_on_from_its_source_s_receipt_numbers(tmp_path):
    harness = JournalHarness(
        tmp_path,
        [_two_lookups(), ("tools_then_submit", [("lookup", {"text": "c"})], [{"answer": "C"}])],
    )
    source = _conversation("shared")
    fork = _conversation("shared:item-1", forked_from=source.conversation_id)

    async def steps():
        await _ask(harness, source)
        return await _ask(harness, fork)

    await _with_bus(harness, steps)

    calls = _calls(harness)
    assert [(call["conversation_id"], call["receipt"]) for call in calls] == [
        (source.conversation_id, "R1"),
        (source.conversation_id, "R2"),
        (fork.conversation_id, "R3"),
    ]
    assert calls[2]["detail"] == {"seen_receipt": "R3", "earlier": 2}


# -- the turn journal on its own ------------------------------------------------

_TOOL = ToolDefinition(
    id="probe", version="1", description="probe", implementation="x:probe",
    input_contract="value", output_contract="value", side_effect="pure_read",
)


def _ok(value: Any):
    async def invoke() -> ToolInvocationOutcome:
        return ToolInvocationOutcome(result=value)

    return invoke


def _raises(exc: BaseException):
    async def invoke() -> ToolInvocationOutcome:
        raise exc

    return invoke


@pytest.mark.asyncio
async def test_calls_over_the_budget_are_not_run(tmp_path):
    turn = ToolJournal(tmp_path, "r").begin_turn("c", budget=Budget(limit=1))
    ran: list[int] = []

    async def invoke() -> ToolInvocationOutcome:
        ran.append(1)
        return ToolInvocationOutcome(result={"n": 1})

    first = await turn.call(_TOOL, {"a": 1}, invoke)
    second = await turn.call(_TOOL, {"a": 2}, invoke)

    assert first.status == "ok" and second.status == "blocked"
    assert "额度已用完" in (second.error or "")
    assert ran == [1]
    assert [entry["state"] for entry in turn.entries] == ["ok", "not_run"]


@pytest.mark.asyncio
async def test_business_errors_and_rejections_go_back_to_the_model(tmp_path):
    turn = ToolJournal(tmp_path, "r").begin_turn("c", budget=Budget(limit=2, free_rejections=1))

    failed = await turn.call(_TOOL, {}, _raises(BusinessError("meter M-07 has no readings")))
    rejected = await turn.call(_TOOL, {}, _raises(RejectedCall({"step": 2, "why": "unit"}, free=True)))
    second_free = await turn.call(_TOOL, {}, _raises(RejectedCall("again", free=True)))
    blocked = await turn.call(_TOOL, {}, _ok(1))

    assert (failed.status, failed.error) == ("failed", "meter M-07 has no readings")
    assert rejected.status == "correction" and '"step": 2' in (rejected.error or "")
    assert [entry["state"] for entry in turn.entries] == ["failed", "rejected", "rejected", "not_run"]
    # Only the first free rejection is free; the failure and the second one count.
    assert [entry["free"] for entry in turn.entries] == [False, True, False, False]
    assert second_free.status == "correction" and blocked.status == "blocked"


@pytest.mark.asyncio
async def test_a_call_knows_its_scope_and_receipt(tmp_path):
    journal = ToolJournal(tmp_path, "r")
    seen: dict[str, Any] = {}

    async def invoke() -> ToolInvocationOutcome:
        call = current_tool_call()
        assert call is not None
        seen.update(receipt=call.receipt, scope=call.scope, left=call.budget.left)
        return ToolInvocationOutcome(result=None)

    with scope("investigate[Q3]"):
        turn = journal.begin_turn("c", scope=current_scope(), budget=Budget(limit=3))
        await turn.call(_TOOL, {}, invoke)

    assert seen == {"receipt": "R1", "scope": "investigate[Q3]", "left": 3}
    assert current_tool_call() is None
