import sys

import pytest

from manyselves.kernel.durable import RunStatus
from manyselves.runtime.cli_agents import BudgetLedger, Check, Constraint, GatewayTool, Part
from manyselves.runtime.cli_agents.orchestrator import Report, TaskSpec, run_condition
from tests.runtime.cli_agents.helpers import bind, stub
from tests.runtime.durable_helpers import CMD, RUN


def exists(*names):
    code = "import pathlib, sys; sys.exit(0 if all(pathlib.Path(n).exists() for n in sys.argv[1:]) else 1)"
    return [sys.executable, "-c", code, *names]


def spec(tmp_path, *, second_brief="@write second.py stage2"):
    rig = tmp_path / "rig.py"
    rig.write_text("print('rpm -14.7')\n", encoding="utf-8")
    return TaskSpec(
        brief="Build a two-stage gearbox in final.py.",
        deliverable="final.py",
        parts=[Part(id="stage1"), Part(id="stage2")],
        constraints=[
            Constraint(id="ratio", parts=["stage1", "stage2"], mode="convention"),
            Constraint(id="fixture", parts=["stage1", "stage2"], mode="separable", check="fixture"),
        ],
        part_briefs={"stage1": "@write first.py stage1", "stage2": second_brief},
        part_files={"stage1": ["first.py"], "stage2": ["second.py"]},
        checks={"fixture": Check(name="fixture", argv=exists("conventions.json"))},
        final_checks=[Check(name="final", argv=exists("final.py"))],
        tools=[GatewayTool(name="rig", argv=[sys.executable, "-B", str(rig)], resource="rig")],
        convention_brief='@write conventions.json {"teeth": [16, 23, 12, 17]}',
        integration_brief="@run rig\n@write final.py combined",
        budgets={"rig": 5, "tokens": 100_000},
        token_reserve=10,
    )


async def run(tmp_path, condition, task, **kw):
    ledger = BudgetLedger.open(tmp_path / f"{condition}.ledger.json", task.budgets)

    async def flow(data, ctx):
        return (await run_condition(ctx, condition, task, stub(), ledger, **kw)).model_dump()

    binding = bind(tmp_path / condition, flow)
    await binding.start(CMD, "flow", {})
    state = binding.state_store.load(RUN)
    assert state.status == RunStatus.COMPLETED, state.error
    return Report.model_validate(state.result), ledger


async def test_orchestrated_publishes_conventions_splits_gates_and_integrates(tmp_path):
    report, ledger = await run(tmp_path, "orchestrated", spec(tmp_path))
    assert report.passed and report.deliverable.endswith("final.py")
    assert report.plan.assignment == {"a1": ["stage1"], "a2": ["stage2"]}
    steps = [s.step for s in report.steps]
    assert steps[0] == "conventions" and steps[-1] == "integrate"
    assert all(g.passed for gates in report.gates.values() for g in gates)
    assert report.ledger["by_principal"]["integrator"]["rig"] == 1
    assert set(report.ledger["by_principal"]) >= {"conventions", "a1", "a2", "integrator"}


async def test_failed_gate_gets_one_repair_with_feedback(tmp_path):
    task = spec(tmp_path, second_brief="@first wrong.py oops\n@later second.py stage2")
    report, _ = await run(tmp_path, "orchestrated", task)
    a2 = [s for s in report.steps if s.principal == "a2"]
    assert [s.step.rsplit("/", 1)[-1] for s in a2] == ["author", "repair1"]
    assert "second.py" in a2[-1].produced and report.passed


async def test_solo_and_native_share_the_budget_rules(tmp_path):
    task = spec(tmp_path)
    task.brief = "Build it.\n@run rig\n@run rig\n@write final.py whole"
    task.budgets = {"rig": 1, "tokens": 100_000}
    for condition in ("solo", "native"):
        report, ledger = await run(tmp_path, condition, task)
        assert report.passed and len(report.steps) == 1
        assert ledger.state().used["rig"] == 1 and report.ledger["refused"] == {"rig": 1}
    prompt = (tmp_path / "native").rglob("prompt.txt")
    assert "sub-agents" in next(prompt).read_text()


ASSEMBLE = ("import json, pathlib\n"
            "v = {n: int(pathlib.Path(n + '.txt').read_text()) for n in ('s1', 's2')}\n"
            "pathlib.Path('final.json').write_text(json.dumps(v))\n")


def score_check(formula):
    code = ("import json, pathlib\n"
            "v = json.loads(pathlib.Path('final.json').read_text()); s1, s2 = v['s1'], v['s2']\n"
            f"print(json.dumps({{'score': round({formula}, 6), 'passed': True}}))\n")
    return [sys.executable, "-c", code]


def coupled_spec(tmp_path, formula):
    for name in ("s1", "s2"):
        (tmp_path / f"{name}.txt").write_text("0", encoding="utf-8")
    return TaskSpec(
        brief="Improve the two-stage design.",
        deliverable="final.json",
        parts=[Part(id="stage1"), Part(id="stage2")],
        part_briefs={"stage1": "\n@write s1.txt 1", "stage2": "\n@write s2.txt 1"},
        part_files={"stage1": ["s1.txt"], "stage2": ["s2.txt"]},
        final_checks=[Check(name="score", argv=score_check(formula))],
        base_files={"s1.txt": str(tmp_path / "s1.txt"), "s2.txt": str(tmp_path / "s2.txt")},
        assembler=Check(name="assemble", argv=[sys.executable, "-c", ASSEMBLE]),
        budgets={"tokens": 100_000},
        rounds=2,
        tolerance=0.05,
    )


async def test_parallel_and_sequential_are_assembled_by_program(tmp_path):
    for condition in ("parallel", "sequential"):
        report, _ = await run(tmp_path, condition, coupled_spec(tmp_path, "0.5 + 0.1 * s1 + 0.1 * s2"))
        assert report.passed and report.score == pytest.approx(0.7)
        assert not any(s.step.endswith("integrate") for s in report.steps)
    prompts = sorted((tmp_path / "sequential").rglob("prompt.txt"))
    assert any("before you" in p.read_text() for p in prompts)


async def test_adaptive_joins_workers_whose_changes_only_pay_off_together(tmp_path):
    report, _ = await run(tmp_path, "adaptive", coupled_spec(tmp_path, "0.5 - 0.1 * s1 - 0.1 * s2 + 0.5 * s1 * s2"))
    first, second = report.rounds
    assert first.assignment == {"a1": ["stage1"], "a2": ["stage2"]}
    assert first.keep == ["a1", "a2"] and first.coupled == ["a1", "a2"]
    assert second.assignment == {"a1": ["stage1", "stage2"]} and second.attempts == {"a1": 4}
    assert report.score == pytest.approx(0.8) and report.passed


async def test_adaptive_reverts_a_change_that_hurts_the_whole(tmp_path):
    report, _ = await run(tmp_path, "adaptive", coupled_spec(tmp_path, "0.5 + 0.2 * s1 + 0.3 * s2 - 0.4 * s1 * s2"))
    first = report.rounds[0]
    assert first.reverted == ["a1"] and first.accepted_score == pytest.approx(0.8)
    assert any("reverted" in r for r in first.reasons)
    assert report.score >= 0.8
    later = sorted((tmp_path / "adaptive").rglob("prompt.txt"))[-1].read_text()
    assert "Measured on the assembled design" in later
