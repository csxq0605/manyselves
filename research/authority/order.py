"""Competition between full execution, fixed orders, and adaptive orders.

Labels are never needed to fit an execution order. The finite role panel is
only accessed after the controller chooses a legal query.
"""

from collections import Counter
from dataclasses import dataclass

from research.authority.certificate import (
    Frequencies,
    Item,
    Planner,
    fixed,
    full,
    replay,
    schedules,
    shortest,
)


def canonical(items, high):
    groups = {}
    return tuple(
        Item(groups.setdefault(p.key, len(groups)), p.grade if high else 0)
        if p.key is not None
        else Item(None, 0)
        for p in items
    )


def total(costs, path):
    return sum(costs[a] for a in path)


def exhaustive(items, high):
    return tuple(
        a
        for i, p in enumerate(items)
        for a in ([2 * i, 2 * i + 1] if high and p.key is not None else [2 * i])
    )


@dataclass
class OrderStudy:
    high: int
    costs: tuple
    fixed_order: tuple
    policies: dict

    @classmethod
    def fit(cls, training, high, costs):
        """Train the best static order and adaptive order under identical cost models."""
        n = len(costs) // 2
        counts = Counter(canonical(items, high) for items in training)
        if any(len(k) != n for k in counts) or not counts:
            raise ValueError("missing or mis-sized panels")
        freq = Frequencies.fit(training, high)
        candidates = []
        for order in schedules(n, high):
            ctl = fixed(order, high)
            cost = sum(
                total(costs, replay(row, high, ctl)[1]) * weight for row, weight in counts.items()
            )
            candidates.append((cost, order))
        _, chosen = min(candidates)
        interleaved = tuple(range(2 * n))
        grouped = interleaved[::2] + interleaved[1::2]
        policies = {
            "eager": fixed(interleaved, high, prune=False),
            "grouped": fixed(grouped, high),
            "fixed": fixed(chosen, high),
            "uniform": Planner(Frequencies(high), costs),
            "adaptive": Planner(freq, costs),
        }
        return cls(high, costs, chosen, policies)

    def compare(self, items):
        winner = full(items, self.high)
        baseline = exhaustive(items, self.high)
        floor = shortest(items, self.high, self.costs)
        yield "full", winner, baseline, floor
        for name, policy in self.policies.items():
            selected, trace = replay(items, self.high, policy)
            if (
                selected != winner
                or len(trace) != len(set(trace))
                or not set(trace) <= set(baseline)
            ):
                raise ValueError("delivery or resource invariant violated")
            if total(self.costs, trace) + 1e-9 < floor:
                raise ValueError("below certificate floor")
            yield name, selected, trace, floor
