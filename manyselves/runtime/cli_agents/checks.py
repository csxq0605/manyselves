"""Checks: deterministic programs that judge an agent's hand-off.

A check runs a command against a read-only copy of a step's output and reports
pass or fail, optionally with a JSON verdict printed on its last stdout line.
Checks are cheap compared with an agent turn or a whole-machine test, so a flow
can gate every hand-off on them and feed failures back to the producing agent.
Running a check in the same interpreter and environment that will judge the
final submission catches failures that only appear there.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.runtime.subprocesses import run_captured, safe_child_env


class Check(BaseModel):
    name: str
    argv: list[str]
    timeout: float = 300.0
    env_keys: list[str] = []


class CheckResult(BaseModel):
    name: str
    passed: bool
    returncode: int | None
    timed_out: bool = False
    verdict: dict[str, Any] | None = None
    output_tail: str = ""


def _last_json(text: str) -> dict[str, Any] | None:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                return None
            return value if isinstance(value, dict) else None
    return None


async def run_check(check: Check, subject: Path, *, extra_env: Mapping[str, str] | None = None, tail: int = 3000) -> CheckResult:
    """Run ``check`` in a scratch copy of ``subject`` so it cannot alter the artifact.

    A JSON object on the last line of stdout is kept as the verdict; if it has a
    boolean ``passed`` field that decides the outcome, otherwise exit code 0 does.
    """
    with tempfile.TemporaryDirectory(prefix=f"check-{check.name}-") as tmp:
        scratch = Path(tmp) / "subject"
        if subject.is_dir():
            shutil.copytree(subject, scratch)
        else:
            scratch.mkdir()
            shutil.copy2(subject, scratch / subject.name)
        env = safe_child_env(check.env_keys)
        env.update(extra_env or {})
        run = await run_captured(check.argv, cwd=scratch, env=env, timeout=check.timeout)
    out = run.stdout.decode("utf-8", errors="replace")
    err = run.stderr.decode("utf-8", errors="replace")
    verdict = _last_json(out)
    if run.timed_out:
        passed = False
    elif verdict is not None and isinstance(verdict.get("passed"), bool):
        passed = verdict["passed"]
    else:
        passed = run.returncode == 0
    return CheckResult(name=check.name, passed=passed, returncode=run.returncode, timed_out=run.timed_out,
                       verdict=verdict, output_tail=(out + ("\n" + err if err else ""))[-tail:])


def failures(results: Sequence[CheckResult]) -> list[CheckResult]:
    return [r for r in results if not r.passed]


def feedback(results: Sequence[CheckResult]) -> str:
    """Plain-text summary of failed checks, to put in the next prompt."""
    lines = []
    for r in failures(results):
        why = "timed out" if r.timed_out else f"exit {r.returncode}"
        lines.append(f"- check {r.name} failed ({why}):\n{r.output_tail.strip()[-1500:]}")
    return "\n".join(lines)
