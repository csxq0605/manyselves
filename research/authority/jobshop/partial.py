"""Two one-evaluation moves for checking a low-budget explanation.

All chosen schedules are timed by the same exact evaluator as the trial.
The path bound is a classical heads-and-tails idea, not a novelty claim.
"""

import argparse
import csv
import hashlib
import time
from graphlib import TopologicalSorter
from itertools import groupby
from pathlib import Path

from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    frontier_score,
    load_instances,
    summary,
    tabu_search,
)
from research.authority.jobshop.audit import SHA, pilot, write_rows


def reverse_order(inst, successor, timing):
    # orb07 includes a zero-duration operation. In the presence of ties along
    # arcs, use an explicit reverse topological order rather than time sorting.
    if all(t > 0 for row in inst.durations for t in row):
        return sorted(timing.start, key=timing.start.get, reverse=True)
    graph = TopologicalSorter()
    for j, k in timing.start:
        targets = []
        if (j, k + 1) in timing.start:
            targets.append((j, k + 1))
        if (j, k) in successor:
            targets.append(successor[j, k])
        graph.add((j, k), *targets)
    return graph.static_order()


def reverse_pass(inst, state, timing):
    """Length from each node to the sink, including that node."""
    successor = {a: b for seq in state for a, b in zip(seq, seq[1:], strict=False)}
    tail = {}
    for op in reverse_order(inst, successor, timing):
        j, k = op
        tail[op] = inst.durations[j][k] + max(
            tail.get((j, k + 1), 0), tail.get(successor.get(op), 0)
        )
    return tail


def path_bound(inst, seq, i, timing, tail):
    """Longest path through at least one swapped operation in the new DAG."""
    a, b = seq[i : i + 2]
    (ja, ka), (jb, kb) = a, b
    d = inst.durations

    def finish(op):
        return timing.start[op] + d[op[0]][op[1]]

    before = finish(seq[i - 1]) if i else 0
    after = tail[seq[i + 2]] if i + 2 < len(seq) else 0
    end_b = max(before, finish((jb, kb - 1)) if kb else 0) + d[jb][kb]
    end_a = max(end_b, finish((ja, ka - 1)) if ka else 0) + d[ja][ka]
    return max(end_b + tail.get((jb, kb + 1), 0), end_a + max(tail.get((ja, ka + 1), 0), after))


def boundaries(pairs):
    """In path order, rank endpoints of longer blocks first, last before first."""
    groups = []
    for _, group in groupby(enumerate(pairs), key=lambda x: (x[1][0], x[1][1] - x[0])):
        block = [p for _, p in group]
        groups.append(block)
    # A machine can appear in distinct separated blocks along a critical
    # path, but separated blocks need not be consecutive in machine order.
    return [
        p
        for block in sorted(groups, key=lambda g: -len(g))
        for p in dict.fromkeys([block[-1], block[0]])
    ]


def choose(env, state, tabu, step, strategy):
    pairs = env._pairs(state)
    if not pairs:
        return None, 0
    if strategy == "bound":
        timing = env.timing(state)
        tail = reverse_pass(env.instance, state, timing)
        offers = sorted(
            pairs, key=lambda p: (path_bound(env.instance, state[p[0]], p[1], timing, tail), p)
        )
    elif strategy == "boundary":
        offers = boundaries(pairs)
    else:
        raise ValueError(strategy)
    m, i = min(offers, key=lambda p: max(0, tabu.get(state[p[0]][p[1] : p[1] + 2], 0) - step + 1))
    a, b = state[m][i : i + 2]
    child = state[:m] + (state[m][:i] + (b, a) + state[m][i + 2 :],) + state[m + 1 :]
    tabu[b, a] = step + 8
    return child, len(pairs) if strategy == "bound" else 0


def run(inst, strategy, budget, unique=None):
    env = JobShopEnv(inst, max_steps=200)
    state = env.reset()
    best = state
    best_c = env.timing(state).makespan
    taboo = {}
    visits = passes = probes = 0
    if strategy == "tabu":
        trial = tabu_search(env, budget=budget)
        best = trial.best
        visits, steps = trial.evaluations, trial.iterations
    else:
        target = min(200, budget // 2 if strategy == "charged" else budget)
        for step in range(1, target + 1):
            if best_c <= env.threshold:
                break
            name = "bound" if strategy == "charged" else strategy
            child, count = choose(env, state, taboo, step, name)
            passes += int(count > 0)
            probes += count
            if child is None or (
                unique is not None and child not in env._cache and len(env._cache) > unique
            ):
                break
            state = child
            visits += 1
            t = env.timing(state)
            if t.makespan < best_c:
                best, best_c = state, t.makespan
        steps = visits
    final = summary(env, best)
    if not final["valid"]:
        raise ValueError("invalid schedule")
    return dict(
        score=frontier_score(inst.target, final["makespan"]),
        makespan=final["makespan"],
        moves=steps,
        evaluations=visits,
        unique=len(env._cache) - 1,
        backward_passes=passes,
        bounds=probes,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--audit", type=Path, required=True)
    args = parser.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong data")
    public = {r["instance"] for r, _ in pilot()}
    with args.audit.open() as f:
        caps = {
            r["task"]: int(r["unique"]) for r in csv.DictReader(f) if r["condition"] == "agent_only"
        }
    instances = load_instances(args.data)
    results = []
    start = time.monotonic()
    for inst in sorted(instances, key=lambda i: (i.name not in public, i.name)):
        same_size = inst.n_jobs == inst.n_machines == 10
        group = "pilot" if inst.name in public else "other10" if same_size else "other"
        for budget in [30, 100, 200] if same_size else [30]:
            for strategy in ("tabu", "boundary", "bound", "charged"):
                for cap in (
                    ["logical", "dual"]
                    if inst.name in public and strategy != "tabu" and budget == 30
                    else ["logical"]
                ):
                    result = run(inst, strategy, budget, caps[inst.name] if cap == "dual" else None)
                    results.append(
                        dict(
                            task=inst.name,
                            group=group,
                            jobs=inst.n_jobs,
                            machines=inst.n_machines,
                            strategy=strategy,
                            budget=budget,
                            cap=cap,
                            **result,
                        )
                    )
        print(inst.name, len(results), round(time.monotonic() - start, 1), flush=True)
    write_rows(args.out, results)


if __name__ == "__main__":
    main()
