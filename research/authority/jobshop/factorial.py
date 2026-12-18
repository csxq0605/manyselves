"""Compare control transfer and visibility using an explicit non-model proxy."""

import argparse
import hashlib
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, frontier_score, load_instances
from research.authority.jobshop.audit import SHA, write_rows
from scripts.cli_runtime.jobshop_agents import TEN_BY_TEN


def episode(inst, seed, visibility, prefix=None):
    if visibility not in {"actions", "scores"}:
        raise ValueError(visibility)
    env = JobShopEnv(inst, max_steps=30)
    state = env.reset()
    best = current = env.timing(state).makespan
    controller = True
    prog = actor = spent = 0
    tabu = {}
    draws = random.Random(seed)
    for step in range(env.max_steps):
        if current <= inst.target:
            break
        pairs = env._pairs(state)
        stride = len(pairs) / 4
        if len(pairs) > 4:
            pairs = [pairs[int(i * stride)] for i in range(4)]
        if not pairs:
            break
        q = draws.random()
        offers = []
        for m, i in pairs:
            a, b = state[m][i : i + 2]
            child = state[:m] + (state[m][:i] + (b, a) + state[m][i + 2 :],) + state[m + 1 :]
            score = env.timing(child).makespan
            offers.append((score, (a, b), child))
        spent += len(offers)
        smallest = min(offers, key=lambda opt: opt[0])
        if prefix is not None:
            controller = step < prefix
        elif controller and smallest[0] >= current:
            controller = False
        if controller:
            chosen = smallest
            prog += 1
        else:
            allowed = [o for o in offers if tabu.get(o[1], -1) < step] or offers
            if visibility == "scores":
                lowest = min(o[0] for o in allowed)
                allowed = [o for o in allowed if o[0] == lowest]
            chosen = allowed[int(q * len(allowed))]
            actor += 1
        score, (a, b), state = chosen
        tabu[b, a] = step + 8
        if not controller and score < current:
            controller = True
        current = score
        best = min(best, current)
    return dict(
        task=inst.name,
        seed=seed,
        visibility=visibility,
        program=prog,
        proxy=actor,
        spent=spent,
        unique=len(env._cache) - 1,
        score=frontier_score(inst.target, best),
        seen=frontier_score(inst.target, min(t.makespan for t in env._cache.values())),
    )


def runs(inst, seed):
    for visible in ("actions", "scores"):
        progress = episode(inst, seed, visible)
        yield dict(schedule="progress", **progress)
        yield dict(schedule="fixed", **episode(inst, seed, visible, 4))
        yield dict(schedule="yoked", **episode(inst, seed, visible, progress["program"]))


def summary(records):
    groups = defaultdict(list)
    for r in records:
        groups[r["schedule"], r["visibility"]].append(r)
    print("schedule,visibility,N,program,proxy,spent,unique,score,seen")
    for k, vals in groups.items():
        print(
            *k,
            len(vals),
            *(
                round(mean(r[key] for r in vals), 3)
                for key in ("program", "proxy", "spent", "unique", "score", "seen")
            ),
            sep=",",
        )
    print("early", sum(r["program"] + r["proxy"] < 30 for r in records))
    for vis in ("actions", "scores"):
        for ref in ("fixed", "yoked"):
            by_task = defaultdict(list)
            for a, b in zip(groups["progress", vis], groups[ref, vis], strict=True):
                if (a["task"], a["seed"]) != (b["task"], b["seed"]):
                    raise ValueError("unpaired comparisons")
                by_task[a["task"]].append(a["score"] - b["score"])
            d = [mean(ds) for ds in by_task.values()]
            print(
                f"{vis} progress - {ref}: {mean(d):.3f} ({sum(x > 0 for x in d)}/{sum(x == 0 for x in d)}/{sum(x < 0 for x in d)})"
            )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("unexpected benchmark data")
    rows = [
        r
        for inst in load_instances(args.data, TEN_BY_TEN)
        for seed in range(10)
        for r in runs(inst, seed)
    ]
    write_rows(args.out, rows)
    summary(rows)


if __name__ == "__main__":
    main()
