"""Offline research flows use ManySelves' durable steps, workspaces and ledger."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from manyselves.kernel.durable import RunStatus
from manyselves.runtime.cli_agents import BudgetLedger, CommandAdapter
from manyselves.runtime.cli_agents.step import cli_step
from manyselves.runtime.durable import DurablePack, FlowSpec

DEFAULT_MODEL = "Qwen3-4B-Instruct-2507-Q4_K_M"
CLIENT = Path(__file__).resolve().with_name("local_inference.py")


@dataclass
class Inference:
    context: object
    ledger: BudgetLedger
    model: str
    port: int

    async def ask(self, name, messages, *, seed, temperature, **options):
        payload = dict(
            model=self.model,
            messages=messages,
            temperature=temperature,
            seed=seed,
            top_p=0.95,
            top_k=20,
            min_p=0.0,
            cache_prompt=False,
            **options,
        )
        adapter = CommandAdapter(
            argv=[sys.executable, "-B", str(CLIENT), str(self.port)], name="local-llama.cpp"
        )
        step = await cli_step(
            self.context,
            name,
            adapter,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            principal=name,
            ledger=self.ledger,
            timeout=5000,
        )
        reply = json.loads(step.path("reply.json").read_text(encoding="utf-8"))
        if not step.usage.reported or (
            reply["input_tokens"] + reply["output_tokens"] != step.usage.total_tokens
        ):
            raise ValueError("inference usage does not agree with ManySelves")
        return dict(reply, step=name, seed=seed, seconds=step.seconds, attempt=step.attempt)


async def run_flow(root, config, plan, *, model=DEFAULT_MODEL, port=8341):
    """Resume an identical run only. Changing an experiment requires a new directory."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    identity = json.dumps(dict(config=config, model=model), ensure_ascii=False, sort_keys=True)
    command = uuid5(NAMESPACE_URL, identity)
    run_id = f"flow-{command.hex}"
    setup = root / "config.json"
    if setup.exists() and setup.read_text(encoding="utf-8") != identity:
        raise ValueError(f"use a new output directory for a different configuration: {root}")
    setup.write_text(identity, encoding="utf-8")
    ledger = BudgetLedger.open(root / "ledger.json")

    async def flow(data, ctx):
        return await plan(Inference(ctx, ledger, model, port))

    pack = DurablePack(
        "engineering-trials", "1", "Engineering", root, [FlowSpec("flow", flow)], agents=[]
    )
    binding = pack.bind(workspace=root, services=None)
    try:
        if not binding.state_store.exists(run_id):
            await binding.start(command, "flow", {})
        elif binding.state_store.load(run_id).status != RunStatus.COMPLETED:
            await binding.resume(command, run_id)
        state = binding.state_store.load(run_id)
        if state.status != RunStatus.COMPLETED:
            raise RuntimeError(f"{run_id} {state.status}: {state.error}")
        result = dict(state.result, used=ledger.state().used)
    finally:
        await binding.close()
    (root / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result
