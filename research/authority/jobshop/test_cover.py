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
