import asyncio
import json
import sys
from pathlib import Path

import pytest

from manyselves.kernel.durable import RunStatus
from manyselves.runtime.cli_agents import (
    BudgetLedger,
    CliStepResult,
    GatewayTool,
    cli_step,
)
from tests.runtime.cli_agents.helpers import bind, stub
from tests.runtime.durable_helpers import CMD, RUN


async def run(binding, values=None):
    try:
        await binding.start(CMD, "flow", values or {})
    except Exception:
        pass
    return binding.state_store.load(RUN)


async def test_step_isolates_records_and_books_usage(tmp_path):
    seed = tmp_path / "given.txt"
    seed.write_text("spec", encoding="utf-8")
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"tokens": 10_000})

    async def flow(data, ctx):
        prompt = "Write a part.\n@write part.py x = 1\n@append given.txt !\n@usage 2000 300\n"
        result = await cli_step(ctx, "author", stub(), prompt, inputs={"given.txt": seed}, ledger=ledger)
        return result.model_dump()

    binding = bind(tmp_path / "ws", flow)
    state = await run(binding)
    assert state.status == RunStatus.COMPLETED, state.error
    result = CliStepResult.model_validate(state.result)
    assert result.changes == {"added": ["part.py"], "modified": ["given.txt"], "removed": []}
    assert result.path("part.py").read_text() == "x = 1"
    assert seed.read_text() == "spec"  # the source of a hand-off is never touched
    assert result.usage.total_tokens == 2300 and ledger.remaining("tokens") == 7700
    attempt = Path(result.files).parent
    assert {"prompt.txt", "events.jsonl", "stderr.txt", "command.json", "result.json"} <= {p.name for p in attempt.iterdir()}


async def test_resume_does_not_rerun_finished_agent(tmp_path):
    counter = tmp_path / "count.txt"
    env = {"STUB_COUNTER": str(counter)}

    async def flow(data, ctx):
        first = await cli_step(ctx, "first", stub(), "@write a.txt A", env=env)
        if not ctx.store_get("crashed"):
            ctx.store_set("crashed", True)
            raise RuntimeError("crash")
        second = await cli_step(ctx, "second", stub(), "@write b.txt B", inputs=first.handoff("a.txt"), env=env)
        return sorted(second.manifest)

    binding = bind(tmp_path / "ws", flow)
    assert (await run(binding)).status == RunStatus.FAILED
    await binding.resume(CMD, RUN)
    await binding.close()
    state = binding.state_store.load(RUN)
    assert state.status == RunStatus.COMPLETED and state.result == ["a.txt", "b.txt"]
    assert counter.read_text().split() == ["first", "second"]


async def test_changed_handoff_reruns_downstream(tmp_path):
    counter = tmp_path / "count.txt"
    spec = tmp_path / "spec.txt"
    spec.write_text("v1", encoding="utf-8")

    async def flow(data, ctx):
        await cli_step(ctx, "author", stub(), "@write out.txt done", inputs={"spec.txt": spec}, env={"STUB_COUNTER": str(counter)})
        if not ctx.store_get("crashed"):
            ctx.store_set("crashed", True)
            raise RuntimeError("crash")
        return "ok"

    binding = bind(tmp_path / "ws", flow)
    await run(binding)
    spec.write_text("v2", encoding="utf-8")  # an upstream hand-off changed before the resume
    await binding.resume(CMD, RUN)
    await binding.close()
    assert counter.read_text().split() == ["author", "author"]


async def test_failed_attempt_is_kept_and_retried_fresh(tmp_path):
    flag = tmp_path / "fail-once"
    flag.write_text("1", encoding="utf-8")
    fail_once = tmp_path / "fail_once.py"
    fail_once.write_text(
        "import sys, os, pathlib\n"
        f"flag = pathlib.Path({str(flag)!r})\n"
        "sys.stdin.read(); pathlib.Path('half.txt').write_text('partial')\n"
        "if flag.exists():\n    flag.unlink(); sys.exit(2)\n"
        "pathlib.Path('done.txt').write_text('ok')\n", encoding="utf-8")
    from manyselves.runtime.cli_agents import CommandAdapter
    adapter = CommandAdapter(argv=[sys.executable, "-B", str(fail_once)])

    async def flow(data, ctx):
        return (await cli_step(ctx, "author", adapter, "go")).model_dump()

    binding = bind(tmp_path / "ws", flow)
    assert (await run(binding)).status == RunStatus.FAILED
    await binding.resume(CMD, RUN)
    await binding.close()
    result = CliStepResult.model_validate(binding.state_store.load(RUN).result)
    assert result.attempt == 2 and sorted(result.manifest) == ["done.txt", "half.txt"]
    first = Path(result.files).parent.parent / "attempt-1"
    assert json.loads((first / "result.json").read_text())["returncode"] == 2


async def test_token_budget_admission(tmp_path):
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"tokens": 1000})

    async def flow(data, ctx):
        await cli_step(ctx, "big", stub(), "@usage 1500 0", ledger=ledger, token_reserve=10)
        await cli_step(ctx, "next", stub(), "@write x.txt x", ledger=ledger, token_reserve=10)

    state = await run(bind(tmp_path / "ws", flow))
    assert state.status == RunStatus.FAILED and "tokens has -500 left" in (state.error or "")
    assert ledger.state().used["tokens"] == 1500


async def test_shared_tool_budget_across_parallel_agents(tmp_path):
    rig = tmp_path / "rig.py"
    rig.write_text("print('measured')\n", encoding="utf-8")
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"rig": 3})
    tool = GatewayTool(name="rig", argv=[sys.executable, "-B", str(rig)], resource="rig")

    async def flow(data, ctx):
        async def member(item, sub):
            prompt = "@run rig\n@run rig\n@write mine.txt " + item["key"]
            return (await cli_step(sub, "author", stub(), prompt, tools=[tool], ledger=ledger, principal=item["key"])).model_dump()
        out = await ctx.map("authors", [{"key": "a"}, {"key": "b"}], member, concurrency=2, on_error="fail")
        return out.results

    state = await run(bind(tmp_path / "ws", flow))
    assert state.status == RunStatus.COMPLETED, state.error
    results = {k: CliStepResult.model_validate(v) for k, v in state.result.items()}
    assert sum(len(r.tool_calls) for r in results.values()) == 3
    assert ledger.state().used["rig"] == 3
    assert [e["granted"] for e in ledger.events(resource="rig")].count(False) == 1


async def test_timeout_kills_cli(tmp_path):
    async def flow(data, ctx):
        r = await cli_step(ctx, "slow", stub(), "@sleep 30", timeout=0.5, require_success=False)
        return r.model_dump()

    state = await asyncio.wait_for(run(bind(tmp_path / "ws", flow)), 15)
    assert CliStepResult.model_validate(state.result).timed_out


async def test_claude_format_usage(tmp_path):
    async def flow(data, ctx):
        return (await cli_step(ctx, "c", stub("--claude", usage="claude"), "@usage 1000 50")).model_dump()

    state = await run(bind(tmp_path / "ws", flow))
    usage = CliStepResult.model_validate(state.result).usage
    assert usage.input_tokens == 1000 and usage.cached_input_tokens == 900 and usage.cost_usd == 0.01


def test_tools_need_a_ledger(tmp_path):
    from manyselves.runtime.cli_agents import run_cli_attempt
    tool = GatewayTool(name="rig", argv=["true"], resource="rig")
    with pytest.raises(ValueError):
        asyncio.run(run_cli_attempt(tmp_path, stub(), "x", step="s", principal="p", inputs={}, tools=[tool]))
