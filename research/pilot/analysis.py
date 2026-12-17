"""Aggregate fixed-pool decisions. No new inference, no labels in selection."""

import argparse
import csv
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path

from evaluate import STALE, verify


def rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def choose(signals, functional):
    for i, value in enumerate(signals):
        if value == "pass" or (not functional and value not in {"empty", "compile"}):
            return i, i + 1, True
    return 0, len(signals), False


def count(records, order=(0, 1, 2), strict=False):
    groups = defaultdict(dict)
    for r in records:
        groups[int(r["task"]), r["model"]][int(r["sample"])] = r
    assert len(groups) == 108 and len(records) == 324
    by_task = defaultdict(Counter)
    for (task, _), samples in groups.items():
        stats = by_task[task]
        seq = [samples[i] for i in order]
        signals = [v["probe"] for v in seq]
        labels = [v["retest"] == "pass" if strict else v["label"] == "1" for v in seq]
        stats.update(first=int(labels[0]), oracle=int(any(labels)), pool=sum(labels))
        for name, func in [("compile", False), ("short", True)]:
            i, n, hit = choose(signals, func)
            stats[name] += int(labels[i])
            stats[name + "_attempts"] += n
            stats[name + "_rescued"] += int(not labels[0] and labels[i])
            stats[name + "_lost"] += int(labels[0] and not labels[i])
            stats[name + "_accept"] += int(hit)
            stats[name + "_false_accept"] += int(hit and not labels[i])
    total = Counter()
    for r in by_task.values():
        total.update(r)
    return total, by_task


def summarize(records, strict=False):
    total, tasks = count(records, strict=strict)
    delta = total["short"] - total["compile"]
    drops = [delta - (t["short"] - t["compile"]) for t in tasks.values()]
    orders = {}
    for order in itertools.permutations(range(3)):
        r, _ = count(records, order, strict)
        orders["".join(map(str, order))] = [r[k] for k in ("first", "compile", "short")]
    return dict(total=total, tasks=tasks, leave_one_out=[min(drops), max(drops)], orders=orders)


def pairing(records):
    stats = {}
    for key in ("short", "labels", "matched"):
        subset = [
            r
            for r in records
            if (
                all(r[k] == "pass" for k in ("source4", "source8", "decode4", "decode8"))
                if key == "matched"
                else r[key] == "1"
            )
        ]
        broken = [r for r in subset if r["chain4"] != "pass" or r["chain8"] != "pass"]
        stats[key] = dict(
            eligible=len(subset),
            broken=len(broken),
            models=len({r["model"] for r in subset}),
            unique_failed_sources=len({(r["model"], r["a"]) for r in broken}),
        )
    return stats


def stale(repo):
    verify(repo, STALE)

    def read(name):
        return [json.loads(s) for s in (repo / "results" / name).read_text().splitlines()]

    real = read("real_corrected.jsonl")
    generated = read("realstale_batch_runs.jsonl")
    both = [r for r in real if r["both_solved"]]
    stats = dict(
        real=dict(
            n=len(real),
            both=len(both),
            delta_positive=sum(r["delta_blind"] > 0 for r in real),
            both_positive=sum(r["delta_blind"] > 0 for r in both),
        )
    )
    for mechanism in sorted({s["mech"] for s in generated}):
        group = [r for r in generated if r["mech"] == mechanism]
        for arm in ("blind", "comm"):
            records = [r for r in group if r["cond"] == arm]
            stats[mechanism + "_" + arm] = dict(
                n=len(records),
                interference=sum(r["interference"] for r in records),
                recovered=sum(r["recovered"] for r in records),
                merged_pass=sum(r["merged_pass"] for r in records),
            )
    return stats


def report(folder, repo):
    records = rows(folder / "candidates.csv")
    return dict(
        primary=summarize(records),
        strict=summarize(records, True),
        retest=Counter(r["label"] + "_" + r["retest"] for r in records),
        pair=pairing(rows(folder / "pairs.csv")),
        external=stale(repo),
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("folder", type=Path)
    args.add_argument("stale", type=Path)
    conf = args.parse_args()
    print(json.dumps(report(conf.folder, conf.stale), sort_keys=True, indent=2))
