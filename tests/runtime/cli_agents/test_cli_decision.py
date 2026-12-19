import pytest

from manyselves.runtime.cli_agents.decision import (
    HANDOFFS,
    PromptAgent,
    agent_only,
    agent_with_ranking,
    bounded,
    cascade,
    fixed_handoff,
    gap_recovered,
    parse_action,
    program_only,
    progress_gated,
)
from manyselves.runtime.cli_agents.decision_toy import (
    CoupledValves,
    LookaheadAgent,
    ScriptedAgent,
    make_instance,
)

VECTORS = ((1, 1, 0), (1, -1, 0), (0, 0, 1))


def stalling():
    """One improving step (v2-), then greedy stalls at (2,0,0); v0- v1- solves it."""
    return CoupledValves(start=(2, 0, 1), vectors=VECTORS, bound=3, max_steps=6)


def easy():
    return CoupledValves(start=(0, 0, 2), vectors=VECTORS, bound=3, max_steps=6)


def test_program_search_respects_budget_and_judge():
    small = program_only(stalling(), budget=6)
    assert not small.solved and small.solver_calls <= 1 + 6 + len(small.steps)
    assert [s.action for s in small.steps] == ["v2-"] and small.final_distance == 2
    big = program_only(stalling(), budget=200)
    assert big.solved and big.maneuvers == stalling().shortest().__len__() == 3
    assert big.agent_calls == 0 and big.agent_share == 0


def test_illegal_agent_action_uses_a_step_and_changes_nothing():
    env = CoupledValves(start=(3, 0, 0), vectors=VECTORS, bound=3, max_steps=3)
    result = agent_only(env, ScriptedAgent(["v0+", "nonsense", "v0-"]))
    assert [s.valid for s in result.steps] == [False, False, True]
    assert result.invalid_actions == 2 and result.final_distance == 3 and result.maneuvers == 3


def test_agent_stopping_ends_the_episode():
    result = agent_only(stalling(), ScriptedAgent([None]))
    assert result.maneuvers == 0 and result.agent_calls == 1 and not result.solved


def test_cascade_skips_the_agent_when_the_program_solves():
    agent = ScriptedAgent(["v0-"])
    result = cascade(easy(), agent, budget=50)
    assert result.solved and result.agent_calls == 0 and agent.seen == []


@pytest.mark.parametrize("handoff", HANDOFFS)
def test_cascade_handoff_contexts(handoff):
    agent = ScriptedAgent(["v0-", "v1-"])
    result = cascade(stalling(), agent, budget=6, handoff=handoff)
    first = agent.seen[0]
    if handoff == "restart":
        assert first.state_text == "levels=2,0,1" and first.steps_left == 6
        assert not result.solved  # v0- v1- from the start leaves level 1 in the third valve
    else:
        assert first.state_text == "levels=2,0,0" and first.steps_left == 5
        assert result.solved and [s.by for s in result.steps] == ["program", "agent", "agent"]
    assert bool(first.evidence) == (handoff in ("evidence", "full"))
    assert bool(first.transcript) == (handoff == "full")


def test_fuller_handoff_costs_more_tokens_for_the_same_agent():
    costs = {}
    for handoff in ("resume", "evidence", "full"):
        env = stalling()
        costs[handoff] = cascade(env, LookaheadAgent(env, horizon=3), budget=6, handoff=handoff).agent_tokens
    assert costs["resume"] < costs["evidence"] < costs["full"]


def test_cascade_rejects_unknown_handoff():
    with pytest.raises(ValueError):
        cascade(stalling(), ScriptedAgent([]), budget=6, handoff="telepathy")


def test_bounded_offers_only_verified_candidates_and_overrides_escapes():
    agent = ScriptedAgent(["v0+", "v1-"])
    result = bounded(stalling(), agent, k=2)
    first = agent.seen[0]
    assert first.restricted and len(first.candidates) == 2
    assert [c.action for c in first.candidates] == ["v2-", "v0-"]
    assert result.overridden == 1 and result.steps[0].by == "program" and result.steps[0].action == "v2-"
    assert result.invalid_actions == 0


def test_progress_gated_keeps_authority_while_progress_improves():
    agent = ScriptedAgent(["v0-"])
    result = progress_gated(easy(), agent)
    assert result.solved and agent.seen == [] and result.agent_share == 0


def test_progress_gated_hands_over_on_stall_and_keeps_the_agent_until_it_improves():
    agent = ScriptedAgent(["v0-", "v1-"])
    result = progress_gated(stalling(), agent)
    assert result.solved
    assert [(s.action, s.by) for s in result.steps] == [("v2-", "program"), ("v0-", "agent"), ("v1-", "agent")]
    assert agent.seen[0].candidates and not agent.seen[0].restricted


def test_progress_gated_returns_authority_after_the_agent_improves():
    env = make_instance(1, depth=6)
    result = progress_gated(env, LookaheadAgent(env, horizon=4))
    assert result.solved and "".join(s.by[0] for s in result.steps) == "pppaap"


def test_fixed_handoff_switches_after_k_steps():
    agent = ScriptedAgent(["v0-", "v1-"])
    result = fixed_handoff(stalling(), agent, k=1)
    assert [s.by for s in result.steps] == ["program", "agent", "agent"] and result.solved


def test_ranking_advice_is_evenly_spread_and_not_binding():
    agent = ScriptedAgent(["v1+", None])
    result = agent_with_ranking(stalling(), agent, k=2)
    obs = agent.seen[0]
    assert len(obs.candidates) == 2 and not obs.restricted
    assert result.steps[0].action == "v1+" and result.steps[0].valid


def test_generated_instances_are_solvable_within_depth():
    for seed in range(10):
        env = make_instance(seed, depth=4)
        path = env.shortest()
        assert path is not None and len(path) <= 4


def test_prompt_agent_renders_and_parses():
    prompts = []

    def complete(prompt):
        prompts.append(prompt)
        return 'thinking...\n{"action": "v2-"}', 321

    result = fixed_handoff(easy(), PromptAgent(complete, preamble="You restore levels to zero."), k=0)
    assert result.solved and result.agent_tokens == 642
    assert prompts[0].startswith("You restore levels to zero.") and "Legal actions:" in prompts[0]
    assert parse_action("no json") is None and parse_action('{"action": null}') is None


def test_gap_recovered():
    assert gap_recovered(0.8, 0.6, 1.0) == pytest.approx(0.5)
    assert gap_recovered(0.6, 0.6, 0.6) is None


def test_parse_actions_reads_lists_and_single_actions():
    from manyselves.runtime.cli_agents.decision import parse_actions

    assert parse_actions('ok\n{"actions": ["a", 3, "b"]}') == ("a", "b")
    assert parse_actions('{"action": "a"}') == ("a",)
    assert parse_actions("no json") == ()
