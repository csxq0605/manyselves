from types import SimpleNamespace

import pytest

from manyselves.runtime.cli_agents.decision import AgentDecision, guarded
from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv
from research.authority.jobshop.cover import Visible, parse_description, records
from research.authority.jobshop.test_jobshop import TINY


class RepeatedCycle:
    def decide(self, obs):
        return AgentDecision("m1:j1o0@0->2")


def rejected(**options):
    env = JobShopEnv(TINY, neighbourhood="insert")
    return guarded(env, RepeatedCycle(), budget=4, k=1, lead="agent", **options)


def test_default_does_not_scan_after_rejection():
    result = rejected()
    assert result.solver_calls == 4 and result.agent_calls == 3 and result.maneuvers == 0


@pytest.mark.parametrize("policy", ["unit", "estimate", "evidence"])
def test_prompt_only_program(policy):
    env = JobShopEnv(TINY, neighbourhood="insert", evidence=policy == "evidence")
    state = env.reset()
    text = env.describe(state)
    cost, path, order, facts = parse_description(text)
    timing = env.timing(state)
    assert cost == timing.makespan and path == timing.critical_path and order == state
    assert bool(facts) == (policy == "evidence")
    # No hidden state, target, environment, or true durations on this interface.
    masked = SimpleNamespace(
        state_text=text,
        notes=("Forbidden for now (tabu, undo recent moves): none",),
        legal_actions=env.legal_actions(state),
        propose=3,
    )
    proposed = Visible(policy, 0).decide(masked).proposals
    assert len(proposed) == 3 and all(env.simulate(state, a)[1].feasible for a in proposed)


def test_cover_log_boundary():
    rows = list(records())
    assert len(rows) == 24
    assert all(len(c) == 30 for r, c in rows)
    assert sum(r["split"] == "heldout" for r, c in rows) == 12


def test_legacy_scan_is_explicit():
    result = rejected(scan_empty=True)
    assert result.solver_calls == 4 and result.agent_calls == 1
    assert result.maneuvers == 1 and result.steps[0].by == "program"
    assert result.settings["scan_empty"]


def test_one_way_never_uses_replies_after_divergence():
    from research.authority.jobshop.handoff import OneWay

    env = JobShopEnv(TINY, neighbourhood="insert")
    agent = RepeatedCycle()
    state = env.reset()
    obs = SimpleNamespace(state=state, notes=("Incumbent: distance=4",), render=lambda: "same")
    bad = SimpleNamespace(state=state, notes=("Incumbent: distance=4",), render=lambda: "other")
    choice = AgentDecision("observed")
    switch = OneWay(agent, [(obs, choice)], horizon=30, stall=1)
    assert switch.decide(obs) == choice
    assert switch.decide(bad) == agent.decide(bad)
    obs.notes = ("Incumbent: distance=2",)
    assert switch.decide(obs) == agent.decide(obs)
    assert switch.calls == 1
    with pytest.raises(ValueError, match="outside"):
        OneWay(agent, [(obs, choice)], 30, 6).decide(bad)


def test_switch_endpoints_and_budget():
    import csv
    from pathlib import Path

    from research.authority.jobshop.handoff import FIXED, STALLS

    def data(filename):
        with (Path(__file__).with_name("coverage") / filename).open() as f:
            return list(csv.DictReader(f))

    controls = {(r["task"], r["policy"], r["seed"]): r for r in data("program.csv")}
    model = {
        r["task"]: r
        for r in data("history.csv")
        if r["prompt"] == "state" and r["control"] == "coverage"
    }
    rows = data("handoff.csv")
    assert (
        len({tuple(r[k] for k in ("task", "seed", "policy", "cap", "rule")) for r in rows})
        == len(rows)
        == len(model) * 2 * 2 * 5 * (len(FIXED) + len(STALLS))
    )
    for r in rows:
        assert 0 < int(r["unique"]) <= int(r["logical"]) <= 99
        assert 0 <= int(r["calls"]) <= 30
        assert int(r["calls"]) + int(r["program_batches"]) <= int(r["cap"])
        if r["rule"].startswith("h"):
            assert int(r["calls"]) == int(r["rule"][1:])
        if r["cap"] == "30" and r["rule"] in ("h0", "h30"):
            reference = (
                controls[r["task"], r["policy"], r["seed"]]
                if r["rule"] == "h0"
                else model[r["task"]]
            )
            for k in ("score", "steps", "logical", "unique"):
                assert r[k] == reference[k]
