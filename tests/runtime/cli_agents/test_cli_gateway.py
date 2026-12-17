import json
import os
import subprocess
import sys

from manyselves.runtime.cli_agents import BudgetLedger, GatewayTool


def test_gateway_meters_and_logs_tool_calls(tmp_path):
    tool_src = tmp_path / "rig.py"
    tool_src.write_text("import sys, pathlib\npathlib.Path('ran.txt').open('a').write('x')\nprint('TRIAL', sys.argv[1:])\n", encoding="utf-8")
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"rig": 2})
    tool = GatewayTool(name="rig", argv=[sys.executable, "-B", str(tool_src)], resource="rig")
    launcher = tool.install(tmp_path / "bin", ledger=ledger.path, principal="author", log_dir=tmp_path / "logs")
    work = tmp_path / "work"
    work.mkdir()
    env = dict(os.environ, PATH=str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    runs = [subprocess.run(["rig", str(i)], cwd=work, env=env, capture_output=True, text=True) for i in range(3)]
    assert [r.returncode for r in runs] == [0, 0, 3]
    assert "TRIAL ['0']" in runs[0].stdout and "budget is used up" in runs[2].stderr
    assert (work / "ran.txt").read_text() == "xx"
    granted = [e for e in ledger.events(resource="rig") if e["granted"]]
    assert [e["note"]["returncode"] for e in granted] == [0, 0]
    logs = sorted((tmp_path / "logs").glob("rig-*.json"))
    assert len(logs) == 2 and json.loads(logs[1].read_text())["args"] == ["1"]
    assert launcher.exists()
