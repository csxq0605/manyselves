from itertools import combinations, permutations, product

import pytest

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv
from research.authority.jobshop.selection import METHODS, Pick, Work, choose, complete, ordered
from research.authority.jobshop.test_jobshop import TINY


def subsets(items):
    for k in range(len(items) + 1):
        yield from combinations(items, k)


def test_minimum_query_count_by_independent_completion_enumeration():
    # Includes two actions for the same child, different release times and saturated distances.
    domain = (1, 2, 3, 4)
    groups = (0, 1, 0, 2)
    indices = {g: [j for j, key in enumerate(groups) if key == g] for g in set(groups)}
    checks = 0
    for lower in ((1, 1, 1), (3, 1, 4), (4, 3, 3)):
        assignments = list(product(*[[x for x in domain if x >= lb] for lb in lower]))
        for expiry in ((0, 0, 0, 0), (1, 0, 0, 2), (2, 1, 1, 1), (3, 3, 1, 3)):
            for incumbent in (0, 1, 2):
                outcomes = {
                    x: complete([x[g] for g in groups], expiry, 2, incumbent) for x in assignments
                }
                for known_ids in ((), (0,), (1, 2)):
                    for true, expected in outcomes.items():
                        known = {g: true[g] for g in known_ids}
                        queried = []

                        def read(g):
                            assert g not in queried and g not in known
                            queried.append(g)
                            return true[g]

                        pick = ordered(indices, lower, expiry, 2, incumbent, known, read)
                        assert pick == expected
                        for subset in subsets(set(indices) - set(known_ids)):
                            compatible = {
                                winner
                                for x, winner in outcomes.items()
                                if all(x[g] == true[g] for g in known_ids + subset)
                            }
                            if groups[pick.position] in known_ids + subset and len(compatible) == 1:
                                assert len(queried) == len(subset)
                                break
                        else:
                            pytest.fail("reference enumeration found no certificate")
                        checks += 1
    assert checks == (64 + 8 + 4) * 4 * 3 * 3


def test_boundaries_and_fallback():
    assert ordered({}, {}, (), 3, 1, {}, None) is None
    assert complete([None], (0,), 3, 1) is None
    assert complete([1, 2, 1], (2, 1, 1), 0, 1) == Pick(1, 2)
    assert complete([1, 3, 1], (2, 1, 1), 0, 2) == Pick(0, 1)
    with pytest.raises(ValueError):
        ordered({0: [0]}, {0: 10}, (0,), 0, 0, {}, lambda _: 9)


def test_full_program_agrees_with_both_reductions_on_tiny_orders():
    for state in product(*(permutations(x) for x in JobShopEnv(TINY).reset())):
        ref = JobShopEnv(TINY, initial=state, neighbourhood="insert")
        verdict = ref.judge(state)
        if not verdict.feasible:
            continue
        actions = ref.legal_actions(state)
        for width in (3, len(actions)):
            for block in (0, 1, 2):
                tabu = {a: j + 1 for j, a in enumerate(actions) if j % 2 < block}
                results = []
                for method in METHODS:
                    env = JobShopEnv(TINY, initial=state, neighbourhood="insert")
                    env.judge(state)
                    work = Work()
                    results.append(
                        choose(env, state, actions[:width], tabu, 1, verdict.distance, method, work)
                    )
                    assert work.timings == len(env._cache) - 1 and work.slots == width
                assert len(set(results)) == 1


@pytest.mark.parametrize("zero", [True, False])
def test_compact_paths_and_bounds(zero):
    from dataclasses import replace

    from manyselves.runtime.cli_agents.decision_jssp import evaluate
    from research.authority.jobshop.compact import Layout, Static
    from research.authority.jobshop.screen import Screen
    from research.authority.jobshop.verify_compact import audit

    inst = replace(TINY, durations=((0, 3, 4), *TINY.durations[1:])) if zero else TINY
    layout = Layout(inst)
    fixed = Static(layout)
    env = JobShopEnv(inst, neighbourhood="insert")
    for state in product(*(permutations(x) for x in env.reset())):
        one = evaluate(inst, state)
        two = layout.timing(state)
        assert one == two
        if one:
            left = Screen(inst, state, one)
            right = fixed.build(inst, state, two)
            assert left.tail == right.tail
            for a, b in product(layout.ops, repeat=2):
                assert left.reaches(a, b) == right.reaches(a, b)
            for act in env.legal_actions(state):
                coords = left.indices(act)
                if left.feasible(*coords):
                    assert left.lower(*coords) == right.lower(*coords)
    assert audit(inst, 0)["feasible"] > 0


def test_mixed_switch_preserves_decisions_for_all_four_orders():
    from research.authority.jobshop.mixed import experiment
    from research.authority.jobshop.mixed_report import paired

    rows = list(experiment(TINY, 61019))
    times, counts, totals = paired(rows)
    assert len(times) == 4 and len(set(totals.values())) == 1
    assert counts["bounded"] <= counts["direct"]
    with pytest.raises(ValueError):
        paired(rows[1:])
