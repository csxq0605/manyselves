from collections import Counter
from pathlib import Path

import numpy as np

from research.authority.certificate import Item
from research.authority.modeling.compare import GATES, KEYS, QUOTAS, rank_indices
from research.authority.modeling.consensus import key
from research.authority.modeling.inference import group, intervals, matrix, read, vec
from research.authority.modeling.panel import Proposal, same
from research.authority.option import rank
from research.authority.order import OrderStudy

DATA = Path(__file__).with_name("results")


def test_nontransitive_threshold_not_used_as_group_key():
    a, b, c = [Proposal("14b", "optimal", x, 0, False, 1) for x in (0, 9e-7, 18e-7)]
    assert same(a, b) and same(b, c) and not same(a, c)
    assert len({key(a), key(b), key(c)}) == 3


def test_rank_reconstruction_and_cluster_resampling():
    order = rank_indices(np.array([2.0, 1.0, 2.0]), np.array([1, 0, 2]))
    assert np.array_equal(order < 2, rank([2, 1, 2], [1, 0, 2], 2))
    matrix_input = np.array([[0, 1], [0, 1], [1, 1]])
    q, unique = intervals(matrix_input, np.array([1, 1, 2]), 128)
    assert np.allclose(unique, [0.5, 1.0])
    assert np.allclose(q[:, 1], 1.0)
    assert np.array_equal(q, intervals(matrix_input, np.array([1, 1, 2]), 128)[0])


def test_three_roles_best_fixed_and_adaptive_are_both_safe():
    training = [(Item("x", 2), Item("x", 1), Item("y", 2)), (Item(None, 0),) * 3]
    study = OrderStudy.fit(training, 2, [1] * 6)
    unseen = (Item("z", 0), Item("z", 0), Item("z", 1))
    results = list(study.compare(unseen))
    assert len(results) == 6 and all(w == 2 and 5 in path for _, w, path, _ in results)


def test_published_rank_matrix():
    for part, n, k in [("dev", 144, 144), ("test", 919, 735)]:
        pairs = group(read(DATA / f"{part}_decisions.csv"), "first", "second")
        table = group(read(DATA / f"{part}_summary.csv"), "first", "second")
        assert len(pairs) == 4
        for pair, rows in pairs.items():
            assert len(rows) == n and len(set(vec(rows, "cluster"))) == k
            estimates = matrix(rows)
            assert len(table[pair]) == len(KEYS) * len(GATES) * len(QUOTAS)
            for r in table[pair]:
                q = int(r["quota"])
                a = estimates[r["route"], r["adopt"]][:, QUOTAS.index(q)]
                assert int(a.sum()) == int(r["hits"])
                assert int(r["hits"]) - int(r["primary"]) == int(r["rescued"]) - int(r["damaged"])
                assert int(r["calls"]) == n + n * q // 100
                if q == 100 and r["adopt"] == "replace":
                    assert np.array_equal(a, vec(rows, "secondary"))


def test_published_mandatory_reviews_and_equivalence():
    cases = group(read(DATA / "test_order.csv"), "high", "cost", "index")
    assert len(cases) == 4 * 919
    for (h, _, _), rows in cases.items():
        assert len(rows) == 6
        assert len(Counter((r["choice"], r["hit"]) for r in rows)) == 1
        for r in rows:
            trace = [int(a) for a in r["actions"].split(".")]
            assert len(set(trace)) == len(trace)
            for j, a in enumerate(trace):
                if a % 2:
                    assert a - 1 in trace[:j]
            i = int(r["choice"])
            if i >= 0:
                assert 2 * i in trace
                if h == "2":
                    assert 2 * i + 1 in trace
