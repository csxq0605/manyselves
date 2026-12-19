import itertools

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, evaluate
from research.authority.jobshop.screen import Screen
from research.authority.jobshop.test_jobshop import TINY


def test_all_intervals_all_feasible_schedules():
    env = JobShopEnv(TINY)
    accepted = rejected = strict = 0
    for state in itertools.product(*(itertools.permutations(s) for s in env.reset())):
        t = evaluate(TINY, state)
        if t is None:
            continue
        screen = Screen(TINY, state, t)
        for m, seq in enumerate(state):
            for i, p in itertools.permutations(range(len(seq)), 2):
                new = list(seq)
                new.insert(p, new.pop(i))
                child = state[:m] + (tuple(new),) + state[m + 1 :]
                exact = evaluate(TINY, child)
                assert screen.feasible(m, i, p) == (exact is not None)
                if exact is None:
                    rejected += 1
                    continue
                accepted += 1
                bound = screen.lower(m, i, p)
                assert bound <= exact.makespan
                strict += bound < exact.makespan
        for op in t.critical_path:
            assert screen.head[op] + screen.tail[op] == t.makespan
    assert accepted > 100 and rejected > 100 and strict > 0


def test_ties_and_prefixes():
    import math

    from research.authority.jobshop.guard import expected_hit, guarded_records

    assert expected_hit(5, 2, 4) == 1
    assert math.isclose(expected_hit(5, 2, 2), 0.7)
    for n in range(1, 8):
        for m in range(n + 1):
            for k in range(n + 1):
                pools = list(itertools.combinations(range(n), k))
                actual = sum(any(j < m for j in row) for row in pools) / len(pools)
                assert math.isclose(actual, expected_hit(n, m, k))
    rows = list(guarded_records())
    assert len(rows) == 24
    assert sum(len(calls) for r, calls in rows if "score" in r) == 367
    assert sum(len(calls) for r, calls in rows if "score" not in r) == 122


def test_guarded_proposer_never_looks_ahead():
    from manyselves.runtime.cli_agents.decision import Observation
    from research.authority.jobshop.screen import Proposer

    for hood in ("swap", "insert"):
        env = JobShopEnv(TINY, neighbourhood=hood)
        s = env.reset()
        obs = Observation(
            "tiny",
            env.describe(s),
            env.judge(s),
            20,
            tuple(env.legal_actions(s)),
            notes=("Forbidden for now (tabu, undo recent moves): none",),
            propose=3,
            state=s,
        )
        for method in ("uniform", "feasible", "bound", "aware"):
            agent = Proposer(env, method, 21)
            actions = agent.decide(obs).proposals
            assert 0 < len(actions) <= 3
            assert set(actions) <= set(obs.legal_actions)
            assert len(env._cache) == 1
            if method != "uniform":
                assert all(evaluate(TINY, env.apply(s, a)) for a in actions)


def test_zero_duration_with_precedence_ties():
    from dataclasses import replace

    from research.authority.jobshop.partial import reverse_pass

    inst = replace(TINY, durations=((0, 3, 4), (2, 0, 0), (0, 2, 2)))
    env = JobShopEnv(inst, neighbourhood="insert")
    checked = 0
    for state in itertools.product(*(itertools.permutations(s) for s in env.reset())):
        timing = evaluate(inst, state)
        if timing is None:
            continue
        s = Screen(inst, state, timing)
        assert reverse_pass(inst, state, timing) == s.tail
        assert max(s.tail.values()) == timing.makespan
        for action in env.legal_actions(state):
            child = evaluate(inst, env.apply(state, action))
            coords = s.indices(action)
            assert s.feasible(*coords) == (child is not None)
            if child:
                assert s.lower(*coords) <= child.makespan
            checked += 1
    assert checked > 100
