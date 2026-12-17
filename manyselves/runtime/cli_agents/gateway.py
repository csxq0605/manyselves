"""Tool gateways: metered commands placed on a CLI agent's PATH.

A coding-agent CLI calls tools by running shell commands.  To make an expensive
tool (a whole-machine simulation, a paid API, a long solver) a budgeted runtime
resource, the runtime installs a small launcher with the tool's name in a
``bin`` directory that is put first on the CLI's PATH.  Each call first charges
the shared :class:`~manyselves.runtime.cli_agents.budget.BudgetLedger`; a refused
charge never reaches the tool.  Granted calls are logged with their exit code,
duration and output so that every tool observation of every agent can be
replayed and analysed after the run.

Threat model: the agents are assumed fallible but not adversarial.  The ledger
lives in a directory the sandboxed CLI must be allowed to write, so a CLI that
deliberately edits it could defeat the limit; the per-call logs and the
runtime's own trial records make such edits visible afterwards.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from manyselves.runtime.cli_agents.budget import BudgetLedger

_REPO_ROOT = Path(__file__).resolve().parents[3]


class GatewayTool(BaseModel):
    """A command an agent may call, metered against ``resource``."""

    name: str
    argv: list[str]
    resource: str
    cost: float = 1.0
    refused_exit: int = 3
    output_tail: int = 4000

    def install(self, bin_dir: Path, *, ledger: Path, principal: str, log_dir: Path) -> Path:
        return install_tool(bin_dir, self, ledger=ledger, principal=principal, log_dir=log_dir)


def install_tool(bin_dir: Path, tool: GatewayTool, *, ledger: Path, principal: str, log_dir: Path) -> Path:
    """Write the launcher for ``tool`` into ``bin_dir`` and return its path."""
    if not tool.name or any(ch in tool.name for ch in "/\\ ."):
        raise ValueError(f"gateway tool name must be a plain command name: {tool.name!r}")
    bin_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    config = bin_dir / f"{tool.name}.gateway.json"
    config.write_text(json.dumps({
        "tool": tool.model_dump(), "ledger": str(Path(ledger).resolve()),
        "principal": principal, "log_dir": str(log_dir.resolve()),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    body = (
        "import sys\n"
        f"sys.path.insert(0, {str(_REPO_ROOT)!r})\n"
        "from manyselves.runtime.cli_agents.gateway import shim_main\n"
        f"raise SystemExit(shim_main({str(config.resolve())!r}, sys.argv[1:]))\n"
    )
    script = bin_dir / f"{tool.name}.py"
    script.write_text(body, encoding="utf-8")
    if os.name == "nt":
        launcher = bin_dir / f"{tool.name}.cmd"
        launcher.write_text(f'@"{sys.executable}" -B "%~dp0{tool.name}.py" %*\r\n', encoding="utf-8")
    else:
        launcher = bin_dir / tool.name
        launcher.write_text(f"#!{sys.executable} -B\n{body}", encoding="utf-8")
        launcher.chmod(0o755)
    return launcher


def shim_main(config_path: str, args: Sequence[str]) -> int:
    """Entry point of an installed launcher (runs inside the agent's process tree)."""
    cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    tool = GatewayTool.model_validate(cfg["tool"])
    ledger = BudgetLedger(Path(cfg["ledger"]))
    grant = ledger.charge(tool.resource, tool.cost, principal=cfg["principal"],
                          note={"tool": tool.name, "args": list(args), "cwd": os.getcwd()})
    limit = "unlimited" if grant.limit is None else f"{grant.limit:g}"
    if not grant.granted:
        print(f"[{tool.name}] refused: the run's {tool.resource} budget is used up ({grant.used:g} of {limit}).", file=sys.stderr, flush=True)
        return tool.refused_exit
    start = time.time()
    proc = subprocess.run([*tool.argv, *args], capture_output=True)
    seconds = time.time() - start
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    sys.stdout.write(out)
    sys.stderr.write(err)
    log = Path(cfg["log_dir"]) / f"{tool.name}-{grant.seq:04d}.json"
    log.write_text(json.dumps({"seq": grant.seq, "principal": cfg["principal"], "args": list(args), "cwd": os.getcwd(),
                               "returncode": proc.returncode, "seconds": seconds, "stdout": out, "stderr": err},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    ledger.annotate(grant.seq, returncode=proc.returncode, seconds=round(seconds, 3), stdout_tail=out[-tool.output_tail:])
    print(f"[{tool.name}] {tool.resource} budget: {grant.used:g} of {limit} used.", file=sys.stderr, flush=True)
    return proc.returncode
