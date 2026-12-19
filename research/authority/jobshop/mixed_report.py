"""Paired summaries of the 144-instance stress test."""

import argparse
import csv
import math
import random
from pathlib import Path
from statistics import mean, median

from research.authority.jobshop.guard_report import group
from research.authority.jobshop.mixed import POLICIES


def interval(values, repeats=4096):
    rng = random.Random(61020)
    n = len(values)
    means = sorted(math.exp(sum(rng.choices(values, k=n)) / n) for _ in range(repeats))
    return means[int(repeats * 0.025)], means[int(repeats * 0.975)]


def paired(rows):
    times = {k: [] for k in POLICIES}
    counts = {k: 0 for k in POLICIES}
    totals = {k: 0 for k in POLICIES}
    subsets = group(rows, "task")
    for (task,), data in subsets.items():
        for col in ("trace", "makespan", "slots", "batches", "size", "seed"):
            if len({r[col] for r in data}) != 1:
                raise ValueError((task, col))
        for policy in POLICIES:
            trials = [r for r in data if r["policy"] == policy]
            if len(trials) != 4 or {int(t["rep"]) for t in trials} != set(range(4)):
                raise ValueError("missing timing observation")
            if len({t["timings"] for t in trials}) != 1:
                raise ValueError("different actual evaluations in repeats")
            times[policy].append(median(int(r["cpu_ns"]) for r in trials))
            counts[policy] += int(trials[0]["timings"])
            totals[policy] += int(trials[0]["slots"])
    return times, counts, totals


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=Path(__file__).with_name("selection_data") / "mixed.csv",
    )
    args = parser.parse_args()
    with args.path.open() as f:
        data = list(csv.DictReader(f))
    times, counts, totals = paired(data)
    for policy in POLICIES:
        print(policy, len(times[policy]), totals[policy], counts[policy], sum(times[policy]) / 1e6)
        if policy != "switch":
            logs = [math.log(a / b) for a, b in zip(times["switch"], times[policy], strict=True)]
            print(
                "switch vs",
                policy,
                "geomean",
                math.exp(mean(logs)),
                "interval",
                interval(logs),
                "aggregate",
                sum(times["switch"]) / sum(times[policy]),
                "wins",
                sum(x < 0 for x in logs),
            )
    for size in ("small", "medium", "large"):
        batch = [
            r
            for r in data
            if (
                "small" if int(r["size"]) <= 200 else "medium" if int(r["size"]) <= 500 else "large"
            )
            == size
        ]
        if batch:
            sub = paired(batch)[0]
            print(size, len(sub["direct"]), [round(sum(sub[p]) / 1e6, 3) for p in POLICIES])


if __name__ == "__main__":
    main()
