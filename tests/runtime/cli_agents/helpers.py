import sys
from pathlib import Path

from manyselves.runtime.cli_agents import CommandAdapter
from manyselves.runtime.durable import DurablePack, FlowSpec

STUB = Path(__file__).with_name("stub_cli.py")


def stub(*extra: str, usage: str = "codex") -> CommandAdapter:
    return CommandAdapter(argv=[sys.executable, "-B", str(STUB), *extra], usage_format=usage, name="stub")


def bind(root: Path, flow):
    pack = DurablePack("cli-demo", "1.0.0", "Offline", root, [FlowSpec("flow", flow)], agents=[])
    return pack.bind(workspace=root, services=None)
