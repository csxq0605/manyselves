"""Query only the exact makespans needed to reproduce one guarded submission.

Grouping is over successor *states*. The admissibility and tie break of each
action remain separate, even if inverse descriptions lead to the same child.
"""

from collections import defaultdict
from dataclasses import dataclass
from math import inf

from research.authority.jobshop.screen import Screen

METHODS = ("full", "cycles", "bounds", "wide")


@dataclass(frozen=True)
class Pick:
    position: int
    cost: int


def ordered(indices, lower, expiry, threshold, incumbent, known, read):
    """Each group is feasible. Expiry is relative: <= 0 is open for this decision."""
    winner = (inf, inf)
    chosen = None
    remaining = []

    def key(g, x):
        distance = max(0, x - threshold)
        first = min((j for j in indices[g] if expiry[j] <= 0 or distance < incumbent), default=inf)
        return (distance, first) if first < inf else (inf, inf)

    def submit(g, x):
        nonlocal chosen, winner
        current = key(g, x)
        if current < winner:
            winner, chosen = current, Pick(current[1], x)

    exact = {}
    for g in indices:
        if g in known:
            exact[g] = known[g]
            submit(g, known[g])
        else:
            optimistic = key(g, lower[g])
            if optimistic < winner:
                remaining.append((optimistic, g))
    for optimistic, g in sorted(remaining, key=lambda item: item[0]):
        if optimistic >= winner:
            break
        exact[g] = read(g)
        if exact[g] < lower[g]:
            raise ValueError("invalid makespan lower bound")
        submit(g, exact[g])
    if chosen is None and indices:
        _, j, g = min((expiry[j], j, g) for g in indices for j in indices[g])
        if g not in exact:
            exact[g] = read(g)
            if exact[g] < lower[g]:
                raise ValueError("invalid fallback bound")
        chosen = Pick(j, exact[g])
    return chosen


def complete(values, expiry, threshold, incumbent):
    """Independent reference, in unpermuted order. None represents a cycle."""
    allowed = []
    feasible = []
    for j, x in enumerate(values):
        if x is None:
            continue
        feasible.append((expiry[j], j))
        distance = max(0, x - threshold)
        if expiry[j] <= 0 or distance < incumbent:
            allowed.append((distance, j))
    if not feasible:
        return None
    j = min(allowed or feasible)[1]
    return Pick(j, values[j])


@dataclass
class Work:
    batches: int = 0
    slots: int = 0
    timings: int = 0
    index: int = 0
    cycles: int = 0
    bounded: int = 0
    repeated: int = 0
    suppressed: int = 0


def choose(env, state, actions, tabu, iteration, incumbent, method, work, *, factory=Screen):
    """Same logical slots as the full program. Count actual cache misses separately."""
    if method not in (*METHODS, "lean"):
        raise ValueError(method)
    before = len(env._cache)
    work.batches += 1
    work.slots += len(actions)
    expiry = tuple(tabu.get(a, 0) - iteration + 1 for a in actions)
    timing = env.timing(state)
    if timing is None or len(env._cache) != before:
        raise ValueError("current state must already have a valid timing")
    if not actions:
        return None
    use_index = method not in ("full", "lean", "wide") or (method == "wide" and len(actions) > 3)
    screen = factory(env.instance, state, timing) if use_index else None
    work.index += int(use_index)
    if method in ("full", "cycles") or not use_index:
        values = []
        for a in actions:
            if screen and not screen.feasible(*screen.indices(a)):
                work.cycles += 1
                values.append(None)
            elif method == "lean":
                cost = env.timing(env.apply(state, a))
                values.append(cost.makespan if cost else None)
            else:
                _, verdict = env.simulate(state, a)
                values.append(verdict.detail["makespan"] if verdict.feasible else None)
        result = complete(values, expiry, env.threshold, incumbent)
    else:
        indices = defaultdict(list)
        lower, known = {}, {}
        for j, a in enumerate(actions):
            coords = screen.indices(a)
            if not screen.feasible(*coords):
                work.cycles += 1
                continue
            child = env.apply(state, a)
            if child is None:
                raise ValueError("expected a legal action")
            indices[child].append(j)
            work.repeated += int(len(indices[child]) > 1)
            if child in env._cache:
                known[child] = env.timing(child).makespan
            else:
                lower[child] = max(lower.get(child, 0), screen.lower(*coords))
                work.bounded += 1

        def read(s):
            return env.timing(s).makespan

        result = ordered(indices, lower, expiry, env.threshold, incumbent, known, read)
        work.suppressed += len(lower) - (len(env._cache) - before)
    work.timings += len(env._cache) - before
    return result
