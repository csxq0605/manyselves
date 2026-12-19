"""Check direct, bounded, switched, and reversed schedules under the same candidates."""

import argparse
import hashlib
import random
from dataclasses import asdict
from pathlib import Path
from time import process_time_ns

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, load_instances
from research.authority.jobshop.audit import SHA, write_rows
from research.authority.jobshop.compact import IndexedEnv, Static
from research.authority.jobshop.cover import records
from research.authority.jobshop.screen import Screen
from research.authority.jobshop.selection import Work, choose

POLICIES = ("direct", "bounded", "switch", "reverse")


def run(inst, seed, policy):
    rng = random.Random(seed)
    widths = [w for _ in range(3) for w in rng.sample([1, 3, 10, 30], 4)]
    state = JobShopEnv(inst).reset()
    start = process_time_ns()
    env = IndexedEnv(inst, initial=state, neighbourhood="insert")
    best = env.judge(state).distance
    retained = env.timing(state).makespan
    cpu = process_time_ns() - start
    work = Work()
    trace, tabu, shared = [], {}, None
    for it, width in enumerate(widths, 1):
        if best == 0:
            break
        actions = env.legal_actions(state)
        if not actions:
            break
        rng.shuffle(actions)
        actions = actions[:width]
        start = process_time_ns()
        use_bound = (
            policy == "bounded"
            or (policy == "switch" and len(actions) >= 10)
            or (policy == "reverse" and len(actions) < 10)
        )
        if use_bound and shared is None:
            shared = Static(env.layout)
        pick = choose(
            env,
            state,
            actions,
            tabu,
            it,
            best,
            "bounds" if use_bound else "lean",
            work,
            factory=shared.build if use_bound else Screen,
        )
        cpu += process_time_ns() - start
        if pick is None:
            trace.append((len(actions), -1, None, None))
            continue
        action = actions[pick.position]
        state = env.apply(state, action)
        if state not in env._cache or env.timing(state).makespan != pick.cost:
            raise ValueError("missing or changed exact makespan")
        trace.append((len(actions), pick.position, action, pick.cost))
        tabu[env.inverse(action)] = it + 8
        distance = env.judge(state).distance
        if distance < best:
            best, retained = distance, pick.cost
    result = dict(
        task=inst.name,
        seed=seed,
        policy=policy,
        size=len(env.layout.ops),
        makespan=retained,
        trace=hashlib.sha256(repr(trace).encode()).hexdigest(),
        **asdict(work),
        cpu_ns=cpu,
    )
    return trace, result


def experiment(inst, seed):
    reference = None
    for rep in range(len(POLICIES)):
        k = (rep + seed) % len(POLICIES)
        for policy in POLICIES[k:] + POLICIES[:k]:
            trace, result = run(inst, seed, policy)
            if reference is None:
                reference = trace, result["makespan"]
            elif (trace, result["makespan"]) != reference:
                raise ValueError("submission or retention changed")
            yield dict(rep=rep, **result)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("expected pinned input")
    excluded = {r["instance"] for r, _ in records()}
    rows = []
    for i, inst in enumerate(load_instances(args.data)):
        if inst.name in excluded:
            continue
        rows.extend(experiment(inst, i + 61019))
        print(inst.name, len(rows), flush=True)
    if len(rows) != 144 * 16:
        raise ValueError("unexpected number of histories")
    write_rows(args.out, rows)


if __name__ == "__main__":
    main()
