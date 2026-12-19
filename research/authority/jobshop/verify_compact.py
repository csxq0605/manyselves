"""Check timings and selected graph deductions independent of agent logs."""

import argparse
import hashlib
import random
from pathlib import Path

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, evaluate, load_instances
from research.authority.jobshop.audit import SHA, write_rows
from research.authority.jobshop.compact import Layout, Static
from research.authority.jobshop.screen import Screen


def audit(inst, index):
    env = JobShopEnv(inst, neighbourhood="insert")
    state = env.reset()
    layout = Layout(inst)
    shared = Static(layout)
    checked = feasible = 0
    for turn in range(3):
        a, b = evaluate(inst, state), layout.timing(state)
        if not b or a != b:
            raise ValueError("inconsistent initial timing")
        first = Screen(inst, state, a)
        second = shared.build(inst, state, b)
        if first.tail != second.tail:
            raise ValueError("different remaining lengths")
        # Operation IDs use state order in one and fixed job order in the other.
        for origin in sorted(layout.ops)[:3]:
            if not all(first.reaches(origin, t) == second.reaches(origin, t) for t in layout.ops):
                raise ValueError("reachability changed")
        proposals = env.legal_actions(state)
        random.Random(index * 10 + turn).shuffle(proposals)
        nxt = None
        for action in proposals[:12]:
            coords = first.indices(action)
            child = env.apply(state, action)
            c = layout.timing(child)
            if c != evaluate(inst, child):
                raise ValueError("different successor timing")
            if not first.feasible(*coords) == second.feasible(*coords) == bool(c):
                raise ValueError("feasibility mismatch")
            checked += 1
            if c:
                feasible += 1
                if not first.lower(*coords) == second.lower(*coords) <= c.makespan:
                    raise ValueError("invalid or changed bound")
                if not nxt:
                    nxt = child
        if not nxt:
            break
        state = nxt
    return dict(task=inst.name, states=turn + 1, children=checked, feasible=feasible)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("dest", type=Path)
    args = p.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong input")
    rows = [audit(x, i) for i, x in enumerate(load_instances(args.data))]
    write_rows(args.dest, rows)
    print(len(rows), *(sum(r[k] for r in rows) for k in ("states", "children", "feasible")))


if __name__ == "__main__":
    main()
