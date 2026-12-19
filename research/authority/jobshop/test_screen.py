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
