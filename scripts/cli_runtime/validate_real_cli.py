"""Run a small two-part task through the CLI-agent runtime with a real CLI.

This is the first check to run on a machine where Codex CLI or Claude Code is
installed and signed in.  It is deliberately cheap: a tiny Python task, a
metered test command limited to 3 calls per condition, and a token budget.

Examples (PowerShell):
  python -B scripts/cli_runtime/validate_real_cli.py --cli codex --model gpt-6.3-astra `
      --codex-js "$env:APPDATA/npm/node_modules/@openai/codex/bin/codex.js"
  python -B scripts/cli_runtime/validate_real_cli.py --cli claude --model sonnet

Each condition writes report-<condition>.json, ledger-<condition>.json and the
full run record (prompts, events, tool-call logs) under --out.
Use --stub to rehearse the whole script offline with the test stub CLI.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from manyselves.runtime.cli_agents import (  # noqa: E402
    BudgetLedger,
    Check,
    ClaudeCodeAdapter,
    CodexExecAdapter,
    CommandAdapter,
    Constraint,
    GatewayTool,
    Part,
)
from manyselves.runtime.cli_agents.orchestrator import TaskSpec, run_condition  # noqa: E402
from manyselves.runtime.durable import DurablePack, FlowSpec  # noqa: E402

BRIEF = """Write a small Python package in the current directory.
final.py must define report(rows) that takes a list of strings like "name,score"
and returns {"count": n, "mean": m, "best": name_of_highest_score}; malformed rows are skipped.
Use only the standard library. Keep the code short."""

TEST = r'''
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("final", "final.py")
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
got = mod.report(["a,1", "b,3", "bad", "c,2"])
ok = got == {"count": 3, "mean": 2.0, "best": "b"}
print(json.dumps({"passed": ok, "got": got}, default=str))
'''

PART_TEST = r'''
import json, pathlib, sys
need = sys.argv[1:]
print(json.dumps({"passed": all(pathlib.Path(n).exists() for n in need), "need": need}))
'''


def task(out: Path) -> TaskSpec:
    tests = out / "runtests.py"
    tests.write_text(TEST, encoding="utf-8")
    part_check = out / "part_check.py"
    part_check.write_text(PART_TEST, encoding="utf-8")
    py = [sys.executable, "-B"]
    return TaskSpec(
        brief=BRIEF,
        deliverable="final.py",
        parts=[Part(id="parse"), Part(id="stats")],
        constraints=[
            Constraint(id="row_format", parts=["parse", "stats"], mode="convention"),
            Constraint(id="files", parts=["parse", "stats"], mode="separable", check="files"),
        ],
        part_briefs={"parse": "parse.py with parse(rows) -> list of (name, float), skipping malformed rows.",
                     "stats": "stats.py with summarize(pairs) -> dict with count, mean, best."},
        part_files={"parse": ["parse.py"], "stats": ["stats.py"]},
        checks={"files": Check(name="files", argv=[*py, str(part_check), "conventions.json"])},
        final_checks=[Check(name="report", argv=[*py, str(tests)])],
        tools=[GatewayTool(name="runtests", argv=[*py, str(tests)], resource="tests")],
        convention_brief="Fix the type that parse returns and summarize accepts.",
        budgets={"tests": 3, "tokens": 2_000_000},
        token_reserve=20_000,
        timeout=900,
    )


def adapter(args: argparse.Namespace, ledger_dir: Path):
    if args.stub:
        stub = ROOT / "tests/runtime/cli_agents/stub_cli.py"
        return CommandAdapter(argv=[sys.executable, "-B", str(stub)], name="stub")
    if args.cli == "codex":
        exe = ["node", args.codex_js] if args.codex_js else ["codex"]
        return CodexExecAdapter(model=args.model, executable=exe, writable_roots=[str(ledger_dir)])
    return ClaudeCodeAdapter(model=args.model, allowed_tools=["Bash", "Read", "Edit", "Write", "Glob", "Grep"] + (["Task"] if args.native_task else []),
                             writable_roots=[str(ledger_dir)])


async def run_one(condition: str, args: argparse.Namespace, out: Path) -> dict:
    spec = task(out)
    ledger_dir = out / "ledgers"
    ledger = BudgetLedger.open(ledger_dir / f"ledger-{condition}.json", spec.budgets)
    cli = adapter(args, ledger_dir)
    root = out / f"run-{condition}"
    root.mkdir(parents=True, exist_ok=True)

    async def flow(data, ctx):
        return (await run_condition(ctx, condition, spec, cli, ledger)).model_dump()

    binding = DurablePack("cli-validate", "1", "Real CLI validation", root, [FlowSpec("flow", flow)], agents=[]).bind(workspace=root, services=None)
    command = UUID(int=1)
    run_id = f"flow-{command.hex}"
    try:
        if binding.state_store.exists(run_id):
            await binding.resume(command, run_id)
        else:
            await binding.start(command, "flow", {})
    finally:
        await binding.close()
    state = binding.state_store.load(run_id)
    report = state.result or {"error": state.error, "status": str(state.status)}
    (out / f"report-{condition}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return report


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--cli", choices=["codex", "claude"], default="codex")
    p.add_argument("--model", default="gpt-6.3-astra")
    p.add_argument("--codex-js", default=None)
    p.add_argument("--native-task", action="store_true", help="Claude Code: allow its Task sub-agent tool in all conditions")
    p.add_argument("--conditions", default="solo,native,orchestrated")
    p.add_argument("--out", default="cli-validation")
    p.add_argument("--stub", action="store_true")
    args = p.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for condition in args.conditions.split(","):
        report = asyncio.run(run_one(condition, args, out))
        steps = report.get("steps", [])
        print(condition, "passed" if report.get("passed") else "NOT passed", f"steps={len(steps)}",
              f"tokens={sum(s.get('tokens', 0) for s in steps)}", f"ledger={report.get('ledger', {}).get('used')}", flush=True)


if __name__ == "__main__":
    main()
