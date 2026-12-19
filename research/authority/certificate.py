"""Evaluate a fixed proposal + optional review rule without changing the delivered identity.

At a decision node the controller can only inspect eligibility, equality of
observable signatures, and already obtained individual reviews. It may not use
task IDs, inputs of unasked roles, final tests, future calls, or grade truth.
An accepted item's own review must be present even if it cannot change the winner.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable
from dataclasses import dataclass
from functools import cache, lru_cache
from itertools import permutations, product

HIDDEN = -2
INVALID = -1
PENDING = -1
ABSTAIN = -1
State = tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Item:
    key: Hashable | None  # None is ineligible. Equality must be transitive.
    grade: int  # higher is better, ignored for ineligible candidates


def start(n: int) -> State:
    if n <= 0:
        raise ValueError("a workflow needs at least one author")
    return ((HIDDEN, PENDING),) * n


def normalize(state: State) -> State:
    """Canonical group labels in actor order, independent of query order."""
    ids = {}
    return tuple((ids.setdefault(x, len(ids)) if x >= 0 else x, r) for x, r in state)


def actions(state: State):
    """2i requests author i, 2i+1 requests review of i. Only legal actions."""
    for i, (x, r) in enumerate(state):
        if x == HIDDEN:
            yield 2 * i
        elif x >= 0 and r == PENDING:
            yield 2 * i + 1


def full(items, high=2):
    """Standalone reference rule with all admissible reviews. Lower actor index wins ties."""
    keys = Counter(item.key for item in items if item.key is not None)
    return max(
        (i for i, t in enumerate(items) if t.key is not None),
        key=lambda i: (keys[items[i].key], items[i].grade if high else 0, -i),
        default=ABSTAIN,
    )


def replace(state, i, entry):
    return state[:i] + (entry,) + state[i + 1 :]


@lru_cache(maxsize=60000)
def successors(state: State, action: int, high: int) -> tuple[State, ...]:
    """All possible replies, including unseen keys and replies absent from training."""
    if high < 0 or action not in actions(state):
        raise ValueError("illegal transition")
    i, review = divmod(action, 2)
    if review:
        return tuple(replace(state, i, (state[i][0], g)) for g in range(high + 1))
    groups = len({x for x, _ in state if x >= 0})
    grade = PENDING if high else 0
    return (replace(state, i, (INVALID, PENDING)),) + tuple(
        normalize(replace(state, i, (x, grade))) for x in range(groups + 1)
    )


def possible_by_group(state: State, high: int) -> frozenset[int]:
    """Exact possible identities. A separate cubic construction, with no future enumeration.

    For a target i maximize its missing grade, minimize every rival grade. For
    each group i may join, give it all unseen supporters who cannot outrank i
    within that group. Make remaining unseen actors invalid. This maximizes
    support without appointing a different winner from within the group.
    """
    if high < 0:
        raise ValueError("negative highest grade")
    seen = Counter(x for x, _ in state if x >= 0)
    hidden = [i for i, (x, _) in enumerate(state) if x == HIDDEN]
    scores = [(max(0, g), -i) for i, (_, g) in enumerate(state)]
    result = set() if seen else {ABSTAIN}
    # Best unavoidable rival of each group at the lowest allowed pending grades.
    strongest = {}
    for j, (x, _) in enumerate(state):
        if x >= 0:
            strongest[x] = max(strongest.get(x, (-1, 0)), scores[j])
    for i, (x, r) in enumerate(state):
        if x == INVALID:
            continue
        best = (high if r == PENDING else r, -i)
        helpers = sum(scores[j] < best for j in hidden if j != i)
        for key in (*seen, len(seen)) if x == HIDDEN else (x,):
            if strongest.get(key, (-1, 0)) > best:
                continue
            support = seen[key] + int(x == HIDDEN) + helpers
            if all(
                (support, best) > (count, strongest[other])
                for other, count in seen.items()
                if other != key
            ):
                result.add(i)
                break
    return frozenset(result)


@lru_cache(maxsize=60000)
def possible(state: State, high: int) -> frozenset[int]:
    """Exact reachable identities in two passes over a canonical partition.

    The global floor includes the target's group. Equality against that floor
    can only be a tie with the target itself, since priority is unique. For an
    unseen target, maximize group size subject to its winning within that group.
    Eligible groups expand monotonically when scanning actors in reverse priority.
    """
    if high < 0:
        raise ValueError("negative highest grade")
    counts = Counter()
    strongest = {}
    hidden = 0
    for i, (x, r) in enumerate(state):
        if x == HIDDEN:
            hidden += 1
        elif x >= 0:
            counts[x] += 1
            strongest[x] = max(strongest.get(x, (-1, 0)), (max(0, r), -i))
    if not counts:
        return frozenset({ABSTAIN} | {i for i, (x, _) in enumerate(state) if x == HIDDEN})
    floor = max((counts[x], strongest[x]) for x in counts)
    # A new signature always provides an eligible empty group of size zero.
    largest = 0
    activate = {}
    for x, (grade, priority) in strongest.items():
        if grade < high:
            largest = max(largest, counts[x])
        else:
            activate[-priority] = counts[x]
    later_hidden = 0
    winners = set()
    for i in reversed(range(len(state))):
        largest = max(largest, activate.get(i, 0))
        x, r = state[i]
        if x == INVALID:
            continue
        score = (high if r == PENDING else r, -i)
        if x == HIDDEN:
            later_hidden += 1
            size = largest
        elif strongest[x] > score:
            continue
        else:
            size = counts[x]
        # A candidate graded zero can get only lower-priority unseen support.
        size += hidden if score[0] else later_hidden
        if (size, score) >= floor:
            winners.add(i)
    return frozenset(winners)


def delivery(state: State, high: int):
    """None means unresolved, -1 means abstain, other integers are exact identities."""
    winners = possible(state, high)
    if len(winners) == 1:
        i = next(iter(winners))
        if i == ABSTAIN or (state[i][0] >= 0 and state[i][1] != PENDING):
            return i
    return None


@lru_cache(maxsize=60000)
def useful(state: State, high: int):
    # A review only changes its own rank, so an impossible winner's grade is immaterial.
    winners = possible(state, high)
    return tuple(a for a in actions(state) if a % 2 == 0 or a // 2 in winners)


class Session:
    """Incremental interface to a real role runner or masked replay. No access to a pool."""

    def __init__(self, n, high=2):
        self.state = start(n)
        self.high = high
        self.keys = {}
        self.trace = []

    def reveal(self, action, value):
        i, review = divmod(action, 2)
        allowed = successors(self.state, action, self.high)
        if review:
            if not isinstance(value, int) or not 0 <= value <= self.high:
                raise ValueError("invalid individual grade")
            child = allowed[value]
        elif value is None:
            child = allowed[0]
        else:
            if value in self.keys:
                g = self.state[self.keys[value]][0]
                child = allowed[g + 1]
            else:
                child = allowed[-1]
                self.keys[value] = i
        self.trace.append(action)
        self.state = child


def masked(items, high):
    """All parent observations of a fully observed TRAINING row with dependencies respected."""
    choices = [(0, 1, 2) if high and p.key is not None else (0, 1) for p in items]
    for mask in product(*choices):
        groups = {}
        row = []
        for item, mode in zip(items, mask, strict=True):
            if not mode:
                row.append((HIDDEN, PENDING))
            elif item.key is None:
                row.append((INVALID, PENDING))
            else:
                group = groups.setdefault(item.key, len(groups))
                grade = item.grade if mode == 2 else PENDING if high else 0
                row.append((group, grade))
        yield mask, tuple(row)


class Frequencies:
    """Conditional counts from fully observed training rows. No outcome label is used."""

    def __init__(self, high):
        self.high = high
        self.outcomes = defaultdict(Counter)
        self.rows = 0

    def observe(self, items):
        states = dict(masked(items, self.high))
        for mask, state in states.items():
            for action in useful(state, self.high):
                i = action // 2
                nxt = states[replace(mask, i, mask[i] + 1)]
                if nxt not in successors(state, action, self.high):
                    raise ValueError("unexpected reply")
                self.outcomes[state, action][nxt] += 1
        self.rows += 1

    @classmethod
    def fit(cls, training, high):
        model = cls(high)
        for items in training:
            model.observe(items)
        return model


class Planner:
    """Bellman recursion on observable partitions. Probabilities affect order only."""

    def __init__(self, frequencies, costs, pseudocount=1.0):
        self.data = frequencies
        self.high = frequencies.high
        self.costs = tuple(costs)
        if any(c < 0 for c in self.costs) or pseudocount <= 0:
            raise ValueError("invalid costs or smoothing")
        self.alpha = float(pseudocount)
        # Keep the memoized policy scoped to one fitted model.
        self.optimum = cache(self._optimum)

    def _optimum(self, state):
        if delivery(state, self.high) is not None:
            return (0.0, None)
        values = []
        for action in useful(state, self.high):
            counts = self.data.outcomes.get((state, action), {})
            future = mass = 0.0
            for child in successors(state, action, self.high):
                weight = counts.get(child, 0) + self.alpha
                future += weight * self.optimum(child)[0]
                mass += weight
            values.append((self.costs[action] + future / mass, action))
        return min(values)

    def __call__(self, state):
        return self.optimum(state)[1]


def schedules(n, high):
    ids = range(n)
    if not high:
        yield from permutations(2 * i for i in ids)
    else:
        for order in permutations(range(2 * n)):
            if all(order.index(2 * i) < order.index(2 * i + 1) for i in ids):
                yield order


def fixed(order, high, prune=True):
    rank = {a: i for i, a in enumerate(order)}

    def choose(state):
        options = useful(state, high) if prune else actions(state)
        return min(options, key=rank.__getitem__)

    return choose


def execute(n, high, controller, read):
    """The caller receives only the chosen action. The policy cannot see its future."""
    session = Session(n, high)
    while (winner := delivery(session.state, high)) is None:
        action = controller(session.state)
        if action not in actions(session.state):
            raise ValueError("illegal request")
        session.reveal(action, read(action))
    return winner, tuple(session.trace)


def replay(items, high, controller):
    def read(a):
        i, r = divmod(a, 2)
        return items[i].grade if r else items[i].key

    return execute(len(items), high, controller, read)


def shortest(items, high, costs):
    """Hindsight cost of a minimum certificate, not a deployable controller."""
    return min(
        sum(costs[2 * i] + (costs[2 * i + 1] if m == 2 else 0.0) for i, m in enumerate(mask) if m)
        for mask, state in masked(items, high)
        if delivery(state, high) is not None
    )
