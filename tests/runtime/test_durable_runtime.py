import asyncio
import json
from collections import Counter
from uuid import UUID

import pytest
from pydantic import BaseModel

from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import CapabilityDefinition, DefinitionKind, DefinitionRegistry
from manyselves.kernel.durable import RunStatus
from manyselves.runtime.capability_binding import CapabilityRunInputError, CapabilityRunStateError
from manyselves.runtime.durable import (
    AgentSpec,
    CheckedOutcome,
    DurablePack,
    FlowSpec,
    MapOutcome,
    RejectedCall,
    ToolContext,
    ToolSpec,
)
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.run_store import ENTRIES_FILE, STORE_DIR
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop
from manyselves.runtime.usage_ledger import UsageLedger

CMD = UUID(int=1)
RUN = f"flow-{CMD.hex}"


class Answer(BaseModel):
    n: int


@pytest.fixture
async def bus():
    bus = MessageBus()
    worker = asyncio.create_task(bus.process_queue())
    try:
        yield bus
    finally:
        bus.shutdown()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


def bind(root, flow, *, script=None, loops=None, bus=None, **options):
    pack = DurablePack("demo", "1.0.0", "Offline", root, [FlowSpec("flow", flow)],
                       agents=[AgentSpec("writer", "Write answers")], **options)
    if script is None:
        return pack.bind(workspace=root, services=None)
    (root / "prompt.md").write_text("Answer", encoding="utf-8")
    services = RuntimeServicesView(workspace=root, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)

    def build(**kwargs):
        loop = ScriptedLoop(services.bus, script, kwargs)
        loops.append(loop)
        return loop

    return pack.bind(workspace=root, services=services, loop_builder=build)


def test_load(tmp_path):
    cap, registry = bind(tmp_path, dict, tools=[ToolSpec("lookup", dict, Answer, Answer)]).pack.load()
    assert isinstance(cap, CapabilityDefinition) and cap.entrypoints == ["flow"]
    assert isinstance(registry, DefinitionRegistry)
    assert registry.require(DefinitionKind.WORKFLOW, "flow").input_contract == "flow.input"
    registry.validate_references()


async def recover(binding):
    with pytest.raises(RuntimeError, match="crash"):
        await binding.start(CMD, "flow", {})
    assert binding.get_run(RUN)["run"]["status"] == "failed"
    await binding.resume(CMD, RUN)
    await binding.close()
    state = binding.state_store.load(RUN)
    assert state.status == RunStatus.COMPLETED, state.error
    return state.result


@pytest.mark.parametrize("changed", [False, True])
async def test_step_digest(tmp_path, changed):
    calls = []
    digests = iter(["v1", "v2" if changed else "v1"])

    async def flow(data, ctx):
        await ctx.step("one", calls.append, 1, code_digest=next(digests))
        if not ctx.store_get("attempted"):
            ctx.store_set("attempted", True)
            raise RuntimeError("crash")
        await ctx.step("two", calls.append, 2)
        return calls

    assert await recover(bind(tmp_path, flow)) == ([1, 1, 2] if changed else [1, 2])


async def test_map_concurrent_replay(tmp_path):
    calls = Counter()
    started, finished = asyncio.Event(), asyncio.Event()

    async def item(i, ctx):
        calls[i] += 1
        if i == 0:
            await started.wait()
            finished.set()
        elif calls[i] == 1:
            started.set()
            await finished.wait()
            raise RuntimeError("crash")
        return i

    async def flow(data, ctx):
        return (await ctx.map("batch", [0, 1], item, concurrency=2, on_error="fail")).results

    async with asyncio.timeout(2):
        assert await recover(bind(tmp_path, flow)) == {"0": 0, "1": 1}
    assert calls == {0: 1, 1: 2}


@pytest.mark.parametrize("mode", ["legacy", "fail"])
async def test_map_errors(tmp_path, mode):
    calls = []

    async def item(i, ctx):
        calls.append(i)
        if not i:
            raise ValueError("bad")
        return i

    async def flow(data, ctx):
        result = await ctx.map("batch", [0, 1], item, concurrency=1, on_error=mode)
        assert result == MapOutcome({"1": 1}, {"0": "bad"})

    binding = bind(tmp_path, flow)
    if mode == "legacy":
        await binding.start(CMD, "flow", {})
        assert binding.state_store.load(RUN).status == RunStatus.COMPLETED
    else:
        with pytest.raises(ValueError, match="bad"):
            await binding.start(CMD, "flow", {})
        assert calls == [0] and binding.state_store.load(RUN).status == RunStatus.FAILED


async def test_cancel_active_run(tmp_path):
    async def flow(data, ctx):
        await asyncio.Event().wait()

    binding = bind(tmp_path, flow)
    async with asyncio.timeout(2):
        await binding.start_detached(CMD, "flow", {})
        assert binding.get_run(RUN)["run"]["active"]
        await binding.cancel(RUN)
        await binding.close()
    assert binding.state_store.load(RUN).status == RunStatus.CANCELLED


async def test_input(tmp_path):
    async def flow(data, ctx):
        return await ctx.wait_input("choice", prompt="Choose")

    binding = bind(tmp_path, flow)
    await binding.start(CMD, "flow", {})
    view = binding.get_run(RUN)
    assert view["run"] == dict(run_id=RUN, capability_id="demo", workflow_id="flow",
                               status=RunStatus.WAITING_INPUT.value, active=False, task_id=None)
    assert view["waiting_input"] == [view["state"]["waiting_input"]]
    assert view["waiting_input"][0]["input_id"] == "choice"
    with pytest.raises(CapabilityRunStateError):
        await binding.resume(CMD, RUN)
    await binding.provide_input(CMD, RUN, input_id="choice", values="yes")
    await binding.close()
    state = binding.state_store.load(RUN)
    assert state.status == RunStatus.COMPLETED and state.result == "yes"


@pytest.mark.parametrize("effort,keep", [("medium", True), ("low", False), ("low", None)])
async def test_ask_replay(tmp_path, bus, effort, keep):
    loops, answers = [], []
    script = [("submit", [{"n": 1}]), ("submit", [{"n": 2}])]
    options = {} if keep is None else dict(rules=lambda v: ["too small"], fix_rounds=1,
                                           fix_prompt="prompt.md", keep_draft=keep)

    async def flow(data, ctx):
        answer = await ctx.ask("answer", {}, agent="writer", conversation=ctx.conversation("writer", key="k"),
                               prompt="prompt.md", output_model=Answer, reasoning_effort=effort, **options)
        answers.append(answer)
        if len(answers) == 1:
            task = ctx._driver.registry.require(DefinitionKind.TASK, "answer")
            assert task.completion["reasoning_effort"] == effort
            raise RuntimeError("crash")

    await recover(bind(tmp_path, flow, bus=bus, loops=loops, script=script))
    expected = Answer(n=1) if keep is None else CheckedOutcome(Answer(n=1 if keep else 2), Answer(n=1), "too small")
    assert answers == [expected, expected]
    assert len(loops) == 1 and loops[0].kwargs["reasoning_effort"] == effort
    if keep is not None:
        payload = json.loads(loops[0].received[1].content.split("<input ")[1].split(">", 1)[1].split("</input>")[0])
        assert payload["draft"] == {"n": 1} and payload["problems"][0]["message"] == "too small"


async def test_tools(tmp_path, bus):
    loops, seen = [], []

    def lookup(arg, ctx: ToolContext):
        seen.append((arg.n, ctx.read("current", Answer), ctx))
        if arg.n == 1:
            raise RejectedCall("retry", free=True)
        return arg

    async def flow(data, ctx):
        ctx.store_set("current", Answer(n=3))
        child = ctx.child("part")
        await child.ask("answer", {}, agent="writer", conversation=child.conversation("writer", key="k"),
                        prompt="prompt.md", output_model=Answer, tools=["lookup"], tool_budget=1, free_rejections=1)

    script = [("tools_then_submit", [("lookup", {"n": 1}), ("lookup", {"n": 2})], [{"n": 2}])]
    binding = bind(tmp_path, flow, script=script, bus=bus, loops=loops, journal_tools=True,
                   tools=[ToolSpec("lookup", lookup, Answer, Answer)])
    await binding.start(CMD, "flow", {})
    assert [n for n, _, _ in seen] == [1, 2]
    for _, value, ctx in seen:
        assert value == Answer(n=3) and ctx.run_dir == binding.state_store.run_dir(RUN)
        assert ctx.scope == "part" and ctx.receipt and ctx.conversation_id and ctx.budget.limit == 1


async def test_outputs_and_versions(tmp_path):
    output = {"file": "out", "output_artifacts": [{"path": "missing"}]}

    async def flow(data, ctx):
        pair = await ctx.parallel(a=ctx.step("a", int, "1"), b=ctx.step("b", int, "2"))
        ctx.store_set("sum", Answer(n=pair.a + pair.b))
        assert ctx.store_get("sum") == {"n": 3} and ctx.read("sum", Answer) == Answer(n=3)
        assert ctx.find("missing", Answer) is None
        ctx.publish("result", output)
        return data

    def rerun(ctx, values):
        assert ctx.previous == {"n": 1} and ctx.entry == "flow" and ctx.archive == archive
        if not values:
            raise ValueError("invalid")
        return values

    binding = bind(tmp_path, flow, rerun=rerun, output_files={"flow": "file"})
    (tmp_path / "out").write_bytes(b"ok")
    await binding.start(CMD, "flow", {"n": 1})
    assert binding.cancel(RUN) is None
    assert binding.get_outputs(RUN) == {"run_id": RUN, "outputs": [
        dict(id="result", kind="value", value=output),
        dict(id="out", kind="artifact", path="out", exists=True, size=2),
        dict(id="missing", kind="artifact", path="missing", exists=False, size=0),
    ]}
    assert binding.get_cost(RUN) == dict(run_id=RUN, usage=UsageLedger(tmp_path, RUN).summarize(group_by="stage"))
    root = binding.state_store.run_dir(RUN)
    archive = root / "versions/v1"
    entries = root / STORE_DIR / ENTRIES_FILE
    entries.parent.mkdir(exist_ok=True)
    entries.write_bytes(b"{}")
    with pytest.raises(CapabilityRunInputError):
        await binding.rerun(CMD, RUN, {})
    assert not archive.exists() and entries.read_bytes() == b"{}" and binding.current_version(RUN) == 1
    await binding.rerun(CMD, RUN, {"n": 2})
    await binding.close()
    assert (archive / STORE_DIR / ENTRIES_FILE).is_file() and not entries.exists()
    assert (archive / "runtime-state.json").is_file() and binding.current_version(RUN) == 2
    assert binding.get_run(RUN)["state"]["result"] == {"n": 2}
