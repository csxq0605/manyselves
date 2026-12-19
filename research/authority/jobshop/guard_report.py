"""Summaries of proposal tests with equal instance weights."""

import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).with_name("guarded")


def read(name):
    with (ROOT / name).open() as f:
        return list(csv.DictReader(f))


def group(rows, *keys):
    result = defaultdict(list)
    for r in rows:
        result[tuple(r[k] for k in keys)].append(r)
    return result


def average(rows, keys, decimals=3):
    return [
        round(mean(mean(float(r[k]) for r in b) for b in group(rows, "task").values()), decimals)
        for k in keys
    ]


def summary():
    trials = read("episodes.csv")
    dev = {r["task"] for r in trials}
    for key, batch in group(trials, "budget").items():
        print(
            "completed",
            key,
            len(batch),
            average(batch, ["model_calls", "score", "tabu_logical", "tabu_dual", "unique"]),
        )
    for name in ("proposals.csv", "partial_proposals.csv"):
        all_rows = read(name)
        for key, batch in group(all_rows, "budget").items():
            states = [r for r in batch if int(r["k"]) <= 1]
            print(
                name,
                key,
                len(states),
                "checks",
                sum(int(r["actions"]) for r in states),
                "ties",
                sum(int(r["ties"]) > 1 for r in states),
                "strict lb",
                sum(int(r["strict"]) for r in states),
                "n n_distinct n_feasible n_distinct_feasible",
                average(states, ["actions", "distinct", "feasible", "distinct_feasible"]),
            )
            actual = [r for r in batch if r["k"] == r["usable"]]
            print(
                "  all",
                len(actual),
                average(
                    actual,
                    ["usable", "uniform", "cycle_free", "bound", "model", "feasible_proposed"],
                    4,
                ),
            )
            for prefix in range(1, int(states[0]["asked"]) + 1):
                rows = [r for r in batch if r["usable"] == r["asked"] and int(r["k"]) == prefix]
                print(
                    "  common",
                    prefix,
                    len(rows),
                    average(
                        rows, ["uniform", "cycle_free", "bound", "model", "feasible_proposed"], 4
                    ),
                )
    if not (ROOT / "screen.csv").exists():
        return
    sweep = read("screen.csv")
    for i, t in enumerate(read("cpu.csv")):
        assert i == int(t["id"])
        sweep[i]["cpu_ms"] = float(t["cpu_ns"]) / 1e6
    print("full, dev, other, calls, moves, scans, unique, passes, bounded, cpu_ms")
    for key, batch in group(sweep, "hood", "budget", "k", "switch", "policy").items():
        print(
            *key,
            *average(batch, ["score"]),
            *average([r for r in batch if r["task"] in dev], ["score"]),
            *average([r for r in batch if r["task"] not in dev], ["score"]),
            *average(batch, ["calls", "moves", "scans", "unique", "passes", "bounded", "cpu_ms"]),
        )


if __name__ == "__main__":
    summary()
