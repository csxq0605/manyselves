"""Disentangle the evaluator implementation from the exact-query selection order."""

import argparse
import hashlib
from pathlib import Path
from time import process_time_ns

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, load_instances
from research.authority.jobshop.audit import SHA, write_rows
from research.authority.jobshop.compact import IndexedEnv, Static
from research.authority.jobshop.cover import records, replay
from research.authority.jobshop.screen import Screen
from research.authority.jobshop.selection import choose
from research.authority.jobshop.selection_study import episode, trials

VARIANTS = ("full", "lean", "bounds", "flat", "flat_bounds", "reuse")


def variants(offset):
    i = offset % len(VARIANTS)
    return VARIANTS[i:] + VARIANTS[:i]


def run(fn, args, variant):
    setup = 0
    factory = Screen
    mode = {"flat": "lean", "flat_bounds": "bounds", "reuse": "bounds"}.get(variant, variant)

    def create(instance, **kwargs):
        nonlocal setup, factory
        # All arms start from the same initial schedule, outside the timer.
        initial = JobShopEnv(instance).reset()
        start = process_time_ns()
        cls = IndexedEnv if variant in ("flat", "flat_bounds", "reuse") else JobShopEnv
        env = cls(instance, initial=initial, **kwargs)
        if variant == "reuse":
            factory = Static(env.layout).build
        env.judge(initial)
        setup = process_time_ns() - start
        return env

    def measure(env, state, actions, tabu, it, best, method, work):
        start = process_time_ns()
        pick = choose(env, state, actions, tabu, it, best, mode, work, factory=factory)
        return pick, process_time_ns() - start

    record = fn(*args, variant, create=create, measure=measure)
    record["setup_ns"] = setup
    record["cpu_ns"] += setup
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong data")
    instances = {i.name: i for i in load_instances(args.data)}
    episodes, scans, names = [], [], {}
    for index, (row, calls) in enumerate(records()):
        inst = instances[row["instance"]]
        names[inst.name] = row["split"]
        (original, trace), _ = replay(inst, row, calls, "coverage")
        for rep in range(len(VARIANTS)):
            for variant in variants(index + rep):
                x = run(episode, (inst, row, trace, original), variant)
                episodes.append(dict(rep=rep, **x))
        print("episode", inst.name, len(episodes), flush=True)
    write_rows(args.dest / "recheck.csv", episodes)
    for index, (name, split) in enumerate(names.items()):
        for width in (1, 3, 10, 30, 0):
            for seed in range(5):
                choices = set()
                for variant in variants(index + seed):
                    x = run(trials, (instances[name], seed, width), variant)
                    choices.add((x["position"], x["makespan"]))
                    scans.append(dict(split=split, **x))
                if len(choices) != 1:
                    raise ValueError("changed decision")
        print("scan", name, len(scans), flush=True)
    write_rows(args.dest / "compact_scans.csv", scans)


if __name__ == "__main__":
    main()
