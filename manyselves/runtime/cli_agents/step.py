"""Running a coding-agent CLI as a durable, metered, isolated step.

``cli_step`` is the bridge between a durable flow and an external CLI agent.
It gives the agent a fresh working directory seeded only with the declared
inputs, puts metered tool gateways on its PATH, admits it only while its token
budget lasts, records the event stream and every tool call, books the usage on
the run's ledger and returns a manifest of what the agent produced.

The step is journaled under a digest of everything that determines its work:
the CLI and model, the prompt, the content of every input and the tools it may
call.  When a run is resumed, a completed step whose digest is unchanged is not
run again, so an expensive agent session is never repeated by accident; if an
upstream hand-off changed, the digest changes and the step runs again.  An
attempt interrupted by a crash is not reused: the next attempt starts from a
fresh directory and the interrupted one is kept for audit.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from manyselves.runtime.cli_agents.adapters import CliAdapter, CliUsage
from manyselves.runtime.cli_agents.budget import BudgetLedger
from manyselves.runtime.cli_agents.gateway import GatewayTool
from manyselves.runtime.cli_agents.workspace import (
    changed,
    digest,
    inputs_manifest,
    manifest,
    next_attempt,
    seed,
)
from manyselves.runtime.subprocesses import POSIX, safe_child_env, terminate_process_tree

TOKENS = "tokens"
CLI_SECONDS = "cli_seconds"


class CliStepResult(BaseModel):
    step: str
    principal: str
    attempt: int
    returncode: int | None
    timed_out: bool = False
    seconds: float
    files: str
    manifest: dict[str, str]
    changes: dict[str, list[str]]
    usage: CliUsage
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    digest: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def path(self, relative: str) -> Path:
        return Path(self.files) / relative

    def handoff(self, *patterns: str) -> dict[str, Path]:
        """Named inputs for a later step: every produced file matching ``patterns``."""
        root = Path(self.files)
        picked: dict[str, Path] = {}
        for pattern in patterns:
            for rel in self.manifest:
                if Path(rel).match(pattern):
                    picked[rel] = root / rel
        if patterns and not picked:
            raise FileNotFoundError(f"{self.step}: no produced file matches {list(patterns)}")
        return picked


class CliStepFailedError(RuntimeError):
    def __init__(self, result: CliStepResult) -> None:
        why = "timed out" if result.timed_out else f"exited with {result.returncode}"
        super().__init__(f"CLI step {result.step} (attempt {result.attempt}) {why}")
        self.result = result


def _dir_name(key: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in key)


def step_digest(adapter: CliAdapter, prompt: str, inputs: Mapping[str, Path], tools: Sequence[GatewayTool]) -> str:
    return digest({
        "cli": adapter.fingerprint(),
        "prompt": prompt,
        "inputs": inputs_manifest(inputs),
        "tools": [t.model_dump(include={"name", "argv", "resource", "cost"}) for t in tools],
    })


async def _run_process(cmd: list[str], *, cwd: Path, env: Mapping[str, str], stdin: bytes, events: Path, stderr: Path, timeout: float) -> tuple[int | None, bool]:
    with events.open("wb") as out, stderr.open("wb") as err:
        process = await asyncio.create_subprocess_exec(
            *cmd, cwd=cwd, env=dict(env), stdin=asyncio.subprocess.PIPE, stdout=out, stderr=err,
            start_new_session=POSIX,
        )
        try:
            async with asyncio.timeout(timeout):
                await process.communicate(stdin)
        except TimeoutError:
            await terminate_process_tree(process)
            return process.returncode, True
        except BaseException:
            await terminate_process_tree(process)
            raise
        await terminate_process_tree(process)
        return process.returncode, False


async def run_cli_attempt(
    step_dir: Path,
    adapter: CliAdapter,
    prompt: str,
    *,
    step: str,
    principal: str,
    inputs: Mapping[str, Path],
    tools: Sequence[GatewayTool] = (),
    ledger: BudgetLedger | None = None,
    token_reserve: float = 0.0,
    timeout: float = 1800.0,
    env: Mapping[str, str] | None = None,
    code_digest: str = "",
) -> CliStepResult:
    """One attempt of a CLI step, outside any journal (``cli_step`` adds that)."""
    if tools and ledger is None:
        raise ValueError("metered tools need a budget ledger")
    if ledger is not None and token_reserve > 0:
        ledger.admit(TOKENS, token_reserve, principal=principal)
    attempt = next_attempt(step_dir)
    adir = step_dir / f"attempt-{attempt}"
    work = adir / "work"
    seed(work, inputs)
    before = manifest(work)
    (adir / "prompt.txt").write_text(prompt, encoding="utf-8")
    child_env = safe_child_env(adapter.env_keys())
    if tools:
        bin_dir = adir / "bin"
        for tool in tools:
            tool.install(bin_dir, ledger=ledger.path, principal=principal, log_dir=adir / "tool-calls")
        child_env["PATH"] = str(bin_dir.resolve()) + os.pathsep + child_env.get("PATH", "")
    child_env.update({"MANYSELVES_STEP": step, "MANYSELVES_PRINCIPAL": principal})
    child_env.update(env or {})
    (adir / "command.json").write_text(json.dumps({"argv": adapter.command(), "cli": adapter.fingerprint()}, ensure_ascii=False, indent=1), encoding="utf-8")

    start = time.time()
    returncode, timed_out = await _run_process(
        adapter.command(), cwd=work, env=child_env, stdin=adapter.stdin(prompt),
        events=adir / "events.jsonl", stderr=adir / "stderr.txt", timeout=timeout,
    )
    seconds = time.time() - start
    after = manifest(work)
    usage = adapter.usage(adir / "events.jsonl")
    if ledger is not None:
        ledger.charge(TOKENS, usage.total_tokens, principal=principal, enforce=False,
                      note={"step": step, "attempt": attempt, "reported": usage.reported})
        ledger.charge(CLI_SECONDS, round(seconds, 3), principal=principal, enforce=False, note={"step": step, "attempt": attempt})
    calls = []
    for log in sorted((adir / "tool-calls").glob("*.json")):
        row = json.loads(log.read_text(encoding="utf-8"))
        calls.append({k: row[k] for k in ("seq", "args", "returncode", "seconds") if k in row} | {"tool": log.stem.rsplit("-", 1)[0]})
    result = CliStepResult(
        step=step, principal=principal, attempt=attempt, returncode=returncode, timed_out=timed_out,
        seconds=round(seconds, 3), files=str(work.resolve()), manifest=after, changes=changed(before, after),
        usage=usage, tool_calls=calls, digest=code_digest,
    )
    (adir / "result.json").write_text(result.model_dump_json(indent=1), encoding="utf-8")
    return result


async def cli_step(
    ctx: Any,
    name: str,
    adapter: CliAdapter,
    prompt: str,
    *,
    principal: str | None = None,
    inputs: Mapping[str, Path | str] | None = None,
    tools: Sequence[GatewayTool] = (),
    ledger: BudgetLedger | None = None,
    token_reserve: float = 0.0,
    timeout: float = 1800.0,
    env: Mapping[str, str] | None = None,
    require_success: bool = True,
) -> CliStepResult:
    """Run ``adapter`` on ``prompt`` as the journaled step ``name`` of ``ctx``'s flow."""
    key = ctx.step_key(name)
    who = principal or key
    named = {k: Path(v) for k, v in (inputs or {}).items()}
    code_digest = step_digest(adapter, prompt, named, tools)
    step_dir = Path(ctx.run_dir) / "cli" / _dir_name(key)

    async def attempt() -> CliStepResult:
        result = await run_cli_attempt(step_dir, adapter, prompt, step=key, principal=who, inputs=named, tools=tools,
                                       ledger=ledger, token_reserve=token_reserve, timeout=timeout, env=env,
                                       code_digest=code_digest)
        if require_success and not result.ok:
            raise CliStepFailedError(result)
        return result

    return await ctx.step(name, attempt, code_digest=code_digest, output_model=CliStepResult)


async def check_step(ctx: Any, name: str, checks: Sequence[Any], subject: Path, *, salt: str = "") -> list[Any]:
    """Run ``checks`` on ``subject`` as one journaled step; returns the results.

    Journaled under a digest of the subject's content and the check commands, so
    a resumed run reuses verdicts for unchanged hand-offs.
    """
    from manyselves.runtime.cli_agents.checks import CheckResult, run_check

    code_digest = digest({"subject": manifest(subject), "checks": [c.model_dump() for c in checks], "salt": salt})

    async def run_all() -> list[dict[str, Any]]:
        return [(await run_check(c, subject)).model_dump() for c in checks]

    rows = await ctx.step(name, run_all, code_digest=code_digest)
    return [CheckResult.model_validate(r) for r in rows]
