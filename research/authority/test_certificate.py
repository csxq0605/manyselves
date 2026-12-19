from collections import defaultdict
from itertools import product

import pytest

from research.authority.certificate import (
    ABSTAIN,
    HIDDEN,
    INVALID,
    PENDING,
    Frequencies,
    Item,
    Planner,
    Session,
    actions,
    delivery,
    execute,
    fixed,
    full,
    masked,
    possible,
    possible_by_group,
    replay,
    schedules,
    shortest,
    start,
    successors,
)


def all_items(n, high):
    values = [Item(None, 0)] + [Item(i, g) for i in range(n) for g in range(high + 1)]
    return product(values, repeat=n)


@pytest.mark.parametrize("n,high", [(1, 2), (2, 2), (3, 0), (3, 2), (4, 1)])
def test_exact_against_concrete_completions(n, high):
    # Exhaustive, independent of the extremal construction. n symbols realize
    # every equality partition of up to n proposals.
    winners = defaultdict(set)
    for items in all_items(n, high):
        truth = full(items, high)
        for _, state in masked(items, high):
            winners[state].add(truth)
    assert winners[start(n)] == set(range(n)) | {ABSTAIN}
    for state, expected in winners.items():
        assert possible_by_group(state, high) == possible(state, high) == expected
        for action in actions(state):
            assert set().union(*(winners[s] for s in successors(state, action, high))) == expected
        actual = delivery(state, high)
        if actual is not None:
            assert expected == {actual}
            assert actual == ABSTAIN or state[actual][1] >= 0


def test_review_is_still_required_even_when_identity_is_forced():
    state = ((INVALID, PENDING), (0, PENDING), (INVALID, PENDING))
    assert possible(state, 2) == {1}
    assert delivery(state, 2) is None
    assert delivery(((0, 2), (0, PENDING), (HIDDEN, PENDING)), 2) == 0
    # A group has won; an unseen higher priority supporter could take its identity.
    state = ((HIDDEN, PENDING), (0, 2), (0, 2))
    assert possible(state, 2) == {0, 1}
    assert delivery(state, 2) is None


def test_relabelling_and_precedence():
    x = Session(3)
    with pytest.raises(ValueError):
        x.reveal(1, 0)
    x.reveal(4, "b")
    x.reveal(0, "a")
    x.reveal(2, "b")
    assert x.state == ((0, PENDING), (1, PENDING), (1, PENDING))
    with pytest.raises(ValueError):
        x.reveal(5, 4)
    with pytest.raises(ValueError):
        x.reveal(2, "other")


def test_ordering_does_not_change_delivery_when_transition_model_wrong():
    # The fitted data contain no eligible proposals. Every admissible
    # out-of-support completion remains protected.
    data = Frequencies.fit([(Item(None, 0),) * 3], 2)
    costs = (1.0, 0.1, 2.0, 1.0, 3.0, 0.5)
    opt = Planner(data, costs)
    assert len(list(schedules(3, 2))) == 90
    for items in all_items(3, 2):
        w, trace = replay(items, 2, opt)
        assert w == full(items, 2)
        assert len(set(trace)) == len(trace)
        if w != ABSTAIN:
            assert 2 * w + 1 in trace
        assert sum(costs[a] for a in trace) >= shortest(items, 2, costs) - 1e-9


def test_minimum_certificate_and_no_unasked_reads():
    seen = []

    def read(a):
        seen.append(a)
        return {0: 7, 2: 7, 1: 2}[a]

    ctl = fixed((0, 2, 1, 4, 3, 5), 2)
    assert execute(3, 2, ctl, read) == (0, (0, 2, 1))
    assert seen == [0, 2, 1]
    assert shortest([Item("a", 2), Item("a", 0), Item("b", 2)], 2, [1] * 6) == 3


def test_large_masks_against_groupwise_construction():
    import random

    from research.authority.certificate import normalize

    rng = random.Random(48020)
    for _ in range(1500):
        high = rng.randrange(6)
        n = rng.randint(5, 72)
        state = []
        classes = rng.randint(1, n)
        for _ in range(n):
            x = rng.randrange(5)
            if x < 2:
                state.append(((HIDDEN, INVALID)[x], PENDING))
            else:
                state.append((rng.randrange(classes), rng.randint(-1 if high else 0, high)))
        canonical = normalize(tuple(state))
        assert possible(canonical, high) == possible_by_group(canonical, high)


def test_unseen_last_can_join_only_a_lower_priority_eligible_group():
    # The first group has enough size for an unseen supporter, but an incumbent
    # with the highest grade prevents a lower-priority author from taking over.
    state = ((0, 2), (0, PENDING), (1, 0), (HIDDEN, PENDING))
    assert possible(state, 2) == {0}
    assert possible(((HIDDEN, PENDING), *state[:-1]), 2) == {0, 1}
    # With no reviews the last actor cannot win a tie with a previous actor.
    assert possible(((0, 0), (HIDDEN, PENDING)), 0) == {0}
