import itertools

import pytest

from manyselves.runtime.cli_agents.decision_jssp import Instance, JobShopEnv, evaluate
from research.authority.jobshop.audit import HitLimitError, Meter, Replay, pilot, tabu_controls
from research.authority.jobshop.partial import boundaries, path_bound, reverse_pass, run

TINY = Instance(
    "tiny", ((1, 3, 4), (2, 5, 1), (6, 2, 2)), ((0, 2, 1), (1, 0, 2), (2, 0, 1)), optimum=10
)


def test_complete_historical_records():
    trials = list(pilot())
    assert len(trials) == 48 and len({(r["instance"], r["condition"]) for r, _ in trials}) == 48
    assert sum(len(records) for _, records in trials) == 1313
    for row, records in trials:
        assert len(records) == int(row["model_calls"])
        assert [r["call"] for r in records] == list(range(1, len(records) + 1))
    with pytest.raises(ValueError):
        Replay(trials[0][1])("wrong-length")


def test_distinct_evaluation_limits():
    env = Meter(TINY)
    env.limit = 1
    s = env.reset()
    assert env.timing(s) is env.timing(s)
    with pytest.raises(HitLimitError):
        env.simulate(s, env.legal_actions(s)[0])
    scores = tabu_controls(TINY, 30, 2)
    assert scores["tabu_dual_unique"] <= 2
    assert scores["tabu_evaluations"] <= 30
    assert scores["tabu_dual"] <= scores["tabu_seen"]
    for name in ("boundary", "bound", "charged"):
        result = run(TINY, name, 30, 2)
        assert result["unique"] <= 2
        assert result["evaluations"] <= 30
        if name == "charged":
            assert result["evaluations"] + result["backward_passes"] <= 30


def test_bound_is_valid_for_all_feasible_three_by_three_orders():
    env = JobShopEnv(TINY)
    checked = strict = 0
    for state in itertools.product(*(itertools.permutations(seq) for seq in env.reset())):
        timing = evaluate(TINY, state)
        if not timing:
            continue
        tail = reverse_pass(TINY, state, timing)
        assert max(tail.values()) == timing.makespan
        for (m, i), action in zip(env._pairs(state), env.legal_actions(state), strict=True):
            lb = path_bound(TINY, state[m], i, timing, tail)
            true = env.timing(env.apply(state, action)).makespan
            assert lb <= true <= max(lb, timing.makespan)
            checked += 1
            strict += lb < true
    assert checked > 50 and strict > 0


def test_boundary_order_groups_disjoint_blocks():
    assert boundaries([(1, 0), (1, 1), (1, 3), (2, 0), (2, 1), (2, 2)]) == [
        (2, 2),
        (2, 0),
        (1, 1),
        (1, 0),
        (1, 3),
    ]


def test_yoked_occupation_and_ledger():
    from research.authority.jobshop.factorial import runs

    batch = list(runs(TINY, 7))
    assert len(batch) == 6
    for a, b in ((batch[0], batch[2]), (batch[3], batch[5])):
        assert a["program"] == b["program"]
        assert a["proxy"] == b["proxy"]
    for r in batch:
        assert r["unique"] <= r["spent"] <= 120
        assert r["score"] <= r["seen"]


def test_published_result_units_and_pairing():
    from research.authority.jobshop.report import group, rows

    audits = rows("audit.csv")
    assert len(rows("forks.csv")) == sum(int(r["model_steps"]) for r in audits) == 1303
    assert len({r["task"] for r in rows("partial.csv")}) == 162
    records = rows("factorial.csv")
    assert len(records) == 18 * 10 * 6
    for trials in group(records, "task").values():
        for repetitions in group(trials, "seed").values():
            for batch in group(repetitions, "visibility").values():
                assert len(batch) == 3
                control = {r["schedule"]: r for r in batch}
                assert control["progress"]["program"] == control["yoked"]["program"]
                assert all(int(r["program"]) + int(r["proxy"]) == 30 for r in batch)
