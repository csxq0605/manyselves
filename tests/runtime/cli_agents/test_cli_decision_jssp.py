import json

import pytest

from manyselves.runtime.cli_agents.decision import bounded, cascade, program_only, progress_gated
from manyselves.runtime.cli_agents.decision_jssp import (
    Instance,
    JobShopEnv,
    check_schedule,
    evaluate,
    frontier_score,
    giffler_thompson,
    load_instances,
    summary,
)
from manyselves.runtime.cli_agents.decision_toy import ScriptedAgent

# Two jobs, two machines: job 0 = m0(3) then m1(2); job 1 = m1(2) then m0(4).
TINY = Instance("tiny", durations=((3, 2), (2, 4)), machines=((0, 1), (1, 0)), optimum=7, lower_bound=6)
# Three jobs, three machines, small enough to check by hand; optimum found by enumeration in the test.
SMALL = Instance(
    "small",
    durations=((3, 2, 2), (2, 1, 4), (4, 3, 1)),
    machines=((0, 1, 2), (0, 2, 1), (1, 2, 0)),
    optimum=None, upper_bound=None,
)


def _brute_force(instance: Instance) -> int:
    from itertools import permutations, product

    per_machine = [[op for op in instance.ops() if instance.machines[op[0]][op[1]] == m] for m in range(instance.n_machines)]
    best = None
    for orders in product(*(permutations(ops) for ops in per_machine)):
        timing = evaluate(instance, tuple(orders))
        if timing and (best is None or timing.makespan < best):
            best = timing.makespan
    return best


def test_evaluate_longest_path_and_cycle():
    good = (((0, 0), (1, 1)), ((1, 0), (0, 1)))
    timing = evaluate(TINY, good)
    assert timing.makespan == 7  # j0o0 0-3, j1o0 0-2, j0o1 3-5, j1o1 3-7
    assert timing.critical_path[-1] == (1, 1)
    cyclic = (((1, 1), (0, 0)), ((0, 1), (1, 0)))
    assert evaluate(TINY, cyclic) is None
    assert check_schedule(TINY, cyclic) == ["machine orders create a cycle"]


def test_check_schedule_catches_wrong_machine_and_missing():
    assert check_schedule(TINY, (((0, 0), (1, 1)), ((1, 0), (0, 1)))) == []
    assert any("machine" in p for p in check_schedule(TINY, (((0, 0), (1, 0)), ((1, 1), (0, 1)))))
    assert any("missing" in p for p in check_schedule(TINY, (((0, 0),), ((1, 0), (0, 1)))))


def test_giffler_thompson_is_valid_active_schedule():
    seqs = giffler_thompson(SMALL)
    assert check_schedule(SMALL, seqs) == []


def test_every_legal_swap_stays_acyclic_and_search_reaches_optimum():
    opt = _brute_force(SMALL)
    inst = Instance(SMALL.name, SMALL.durations, SMALL.machines, optimum=opt)
    env = JobShopEnv(inst, max_steps=20)
    frontier = [env.reset()]
    seen = set(frontier)
    while frontier:  # every reachable schedule under legal swaps is valid
        state = frontier.pop()
        for action in env.legal_actions(state):
            child, verdict = env.simulate(state, action)
            assert verdict.feasible and check_schedule(inst, child) == []
            if child not in seen:
                seen.add(child)
                frontier.append(child)
    result = program_only(env, budget=2000)
    assert result.solved and summary(env, result.final_state)["makespan"] == opt


def test_inapplicable_action_is_invalid_step():
    unreachable = Instance("tiny", TINY.durations, TINY.machines, optimum=1)  # target below any schedule
    env = JobShopEnv(unreachable, max_steps=3)
    agent = ScriptedAgent(["m9:j0o0<>j1o1", None])
    from manyselves.runtime.cli_agents.decision import agent_only

    result = agent_only(env, agent)
    assert result.invalid_actions == 1 and result.final_state == env.reset()


def test_score_follows_frontier_eng():
    assert frontier_score(930, 930) == 100.0
    assert frontier_score(930, 1860) == 50.0
    assert frontier_score(930, 900) == 100.0
    assert frontier_score(None, 10) is None


def test_tolerance_relaxes_success():
    seqs = giffler_thompson(TINY)
    c = evaluate(TINY, seqs).makespan
    loose = JobShopEnv(TINY, tolerance=(c / TINY.target) - 1)
    assert loose.judge(seqs).solved


def test_policies_run_on_jobshop(tmp_path):
    path = tmp_path / "inst.json"
    raw = {"small": {"name": "small", "duration_matrix": [list(r) for r in SMALL.durations],
                     "machines_matrix": [list(r) for r in SMALL.machines],
                     "metadata": {"optimum": _brute_force(SMALL), "upper_bound": None, "lower_bound": 1}}}
    path.write_text(json.dumps(raw))
    (inst,) = load_instances(path)
    env = JobShopEnv(inst, max_steps=6)
    first = env.legal_actions(env.reset())[0]
    for run in (lambda e: cascade(e, ScriptedAgent([first, None]), budget=1, handoff="evidence"),
                lambda e: bounded(e, ScriptedAgent([None] * 6), k=2),
                lambda e: progress_gated(e, ScriptedAgent([None] * 6))):
        result = run(JobShopEnv(inst, max_steps=6))
        assert summary(env, result.final_state)["valid"]


def test_missing_target_rejected():
    with pytest.raises(ValueError):
        JobShopEnv(SMALL)


def test_tabu_search_reaches_small_optimum_and_respects_budget():
    from manyselves.runtime.cli_agents.decision_jssp import tabu_search

    opt = _brute_force(SMALL)
    env = JobShopEnv(Instance(SMALL.name, SMALL.durations, SMALL.machines, optimum=opt))
    found = tabu_search(env, budget=500)
    assert found.makespan == opt and check_schedule(env.instance, found.best) == []
    capped = tabu_search(JobShopEnv(Instance(SMALL.name, SMALL.durations, SMALL.machines, optimum=1)), budget=7)
    assert capped.evaluations <= 7


def _small_env(**kw):
    opt = _brute_force(SMALL)
    return JobShopEnv(Instance(SMALL.name, SMALL.durations, SMALL.machines, optimum=opt), max_steps=10**6, **kw), opt


def test_insert_neighbourhood_contains_swaps_and_inverse_undoes():
    env, _ = _small_env(neighbourhood="insert")
    state = env.reset()
    moves = env.legal_actions(state)
    assert all("@" in a for a in moves)
    for action in moves:
        child = env.apply(state, action)
        assert child is not None and check_schedule(env.instance, child) in ([], ["machine orders create a cycle"])
        if env.timing(child) is not None:
            assert env.apply(child, env.inverse(action)) == state
    swap_env, _ = _small_env()
    for action in swap_env.legal_actions(state):
        back = swap_env.apply(swap_env.apply(state, action), swap_env.inverse(action))
        assert back == state


def test_guarded_returns_incumbent_respects_budget_and_never_commits_unverified():
    from manyselves.runtime.cli_agents.decision import guarded
    from manyselves.runtime.cli_agents.decision_cli import CappedAgent, RandomAgent

    for hood in ("swap", "insert"):
        env, opt = _small_env(neighbourhood=hood)
        res = guarded(env, CappedAgent(RandomAgent(1), 5), budget=60, lead="agent", k=2, seed=0)
        assert res.solver_calls <= 60 + 1  # the opening judgement is the one extra call
        final = env.timing(res.final_state).makespan
        seen = [env.timing(env.reset()).makespan] + [s.distance + env.threshold for s in res.steps if s.valid]
        assert final == min(seen) and final >= opt
        assert res.agent_calls <= 5
    env, opt = _small_env()
    assert env.timing(guarded(env, None, budget=500, seed=0).final_state).makespan == opt


def test_noisy_oracle_without_noise_proposes_the_best_moves_and_adapt_shrinks_width():
    from manyselves.runtime.cli_agents.decision import guarded
    from manyselves.runtime.cli_agents.decision_cli import NoisyOracleAgent

    env, _ = _small_env(neighbourhood="insert")
    state = env.reset()
    oracle = NoisyOracleAgent(env, noise=0.0)
    obs = type("O", (), {"legal_actions": tuple(env.legal_actions(state)), "state": state, "propose": 2})()
    picks = oracle.decide(obs).proposals
    best = min(env.simulate(state, a)[1].distance for a in obs.legal_actions if env.simulate(state, a)[1].feasible)
    assert env.simulate(state, picks[0])[1].distance == best
    res = guarded(env, NoisyOracleAgent(env, noise=0.0), budget=80, lead="agent", k=5, adapt=True, seed=0)
    assert res.settings["mean_width"] is not None and res.settings["mean_width"] < 5


def test_tails_and_heads_add_up_to_makespan_on_the_critical_path():
    env, _ = _small_env(evidence=True)
    state = env.reset()
    timing = env.timing(state)
    tails = env.tails(state)
    for op in timing.critical_path:
        assert timing.start[op] + env.instance.durations[op[0]][op[1]] + tails[op] == timing.makespan
    assert "head=" in env.describe(state)


def test_cover_rule_keeps_large_scans_from_the_program():
    from manyselves.runtime.cli_agents.decision import guarded
    from manyselves.runtime.cli_agents.decision_cli import RandomAgent

    env, _ = _small_env(neighbourhood="insert")
    width = len(env.legal_actions(env.reset()))
    res = guarded(env, RandomAgent(0), budget=2 * width, lead="agent", k=1, patience=1, turn=1, scan_share=0.25, seed=0)
    assert res.settings["scans_skipped"] > 0
    assert all(s.by == "agent" for s in res.steps)
