import subprocess
import sys

import pytest

from manyselves.runtime.cli_agents import BudgetExhaustedError, BudgetLedger, summary


def test_enforced_limit_refuses_without_using(tmp_path):
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"rig": 2})
    grants = [ledger.charge("rig", 1, principal=p) for p in ("a", "b", "a")]
    assert [g.granted for g in grants] == [True, True, False]
    assert ledger.remaining("rig") == 0
    assert summary(ledger)["by_principal"] == {"a": {"rig": 1.0}, "b": {"rig": 1.0}}
    assert summary(ledger)["refused"] == {"rig": 1}


def test_unenforced_usage_can_overrun_and_blocks_admission(tmp_path):
    ledger = BudgetLedger.open(tmp_path / "ledger.json", {"tokens": 100})
    assert ledger.charge("tokens", 150, principal="a", enforce=False).granted
    with pytest.raises(BudgetExhaustedError):
        ledger.admit("tokens", 1, principal="b")
    assert ledger.events(principal="b")[0]["note"] == {"refused_admission": 1}


def test_reopen_keeps_use_and_rejects_other_limits(tmp_path):
    path = tmp_path / "ledger.json"
    BudgetLedger.open(path, {"rig": 5}).charge("rig", 1, principal="a")
    assert BudgetLedger.open(path, {"rig": 5}).remaining("rig") == 4
    with pytest.raises(ValueError):
        BudgetLedger.open(path, {"rig": 6})


def test_limit_holds_across_processes(tmp_path):
    path = tmp_path / "ledger.json"
    BudgetLedger.open(path, {"rig": 5})
    code = (
        "import sys; from pathlib import Path\n"
        "from manyselves.runtime.cli_agents import BudgetLedger\n"
        "g = BudgetLedger(Path(sys.argv[1])).charge('rig', 1, principal=sys.argv[2])\n"
        "print(int(g.granted))\n"
    )
    procs = [subprocess.Popen([sys.executable, "-c", code, str(path), f"p{i}"], stdout=subprocess.PIPE, text=True) for i in range(12)]
    granted = sum(int(p.communicate()[0]) for p in procs)
    assert granted == 5
    ledger = BudgetLedger(path)
    assert ledger.state().used["rig"] == 5 and len(ledger.events()) == 12
