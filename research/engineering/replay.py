"""Replay recorded EngDesign prefixes. The scorer here is a privileged observer."""

import argparse
import ast
import csv
import re
import subprocess
import sys
from pathlib import Path

PIN = "c8ec338cc5f846d792d93728b00c9448111139e5"


def read_round(text):
    # These upstream .jsonl files contain Python repr, including NumPy scalars.
    text = re.sub(r"np\.float64\(([-+.0-9eE]+)\)", r"\1", text)
    return ast.literal_eval(text.replace("np.True_", "True").replace("np.False_", "False"))


def load(repo):
    sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
    if sha != PIN:
        raise ValueError(f"expected EngDesign at {PIN}")
    folders = sorted((repo / "iterative_result").glob("iterative_*"))
    tasks = {f.parent.name for f in (repo / "EngDesign-Open").glob("*/evaluate.py")}
    for folder in folders:
        tasks &= {f.parent.name for f in folder.glob("*/*.jsonl")}
    if (len(folders), len(tasks)) != (4, 41):
        raise ValueError("unexpected task coverage")
    for folder in folders:
        runs = {}
        for name in sorted(tasks):
            rows = [read_round(p.read_text()) for p in (folder / name).glob("*.jsonl")]
            rows.sort(key=lambda r: r["iteration"])
            if [r["iteration"] for r in rows] != list(range(1, len(rows) + 1)):
                raise ValueError(f"iteration gap in {folder}/{name}")
            if any(r["passed"] is not False for r in rows[:-1]):
                raise ValueError(f"unexpected continuation in {folder}/{name}")
            if len(rows) < 10 and rows[-1]["passed"] is False:
                raise ValueError(f"missing terminal record in {folder}/{name}")
            runs[name] = rows
        yield folder.name.removeprefix("iterative_"), runs


def allocation(pairs, budget):
    """Expected extra successes, breaking ties uniformly at the selection boundary."""
    if not budget:
        return 0.0
    scores = [float("-inf") if score is None else score for score, _ in pairs]
    cutoff = sorted(scores, reverse=True)[budget - 1]
    above = [win for score, (_, win) in zip(scores, pairs) if score > cutoff]
    tied = [win for score, (_, win) in zip(scores, pairs) if score == cutoff]
    return sum(above) + (budget - len(above)) * sum(tied) / len(tied)


def summarize(model, runs):
    for k in range(1, 11):
        prefix = [row for run in runs.values() for row in run[:k]]
        pairs = [
            (run[k - 1]["score"], run[k]["passed"] is True) for run in runs.values() if len(run) > k
        ]
        n = len(pairs)
        budget = n // 2
        wins = sum(win for _, win in pairs)
        yield [
            model,
            k,
            len(prefix),
            sum(r["completion_tokens"] for r in prefix),
            sum(r["passed"] is True for r in prefix),
            n,
            wins,
            budget,
            round(allocation(pairs, budget), 4),
            round(wins * budget / n, 4) if n else 0,
            min(budget, wins),
        ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--exclude", nargs="+", default=[], help="sensitivity analysis by task ID")
    parser.add_argument("--tasks", action="store_true", help="show first recorded success by task")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    models = dict(load(args.repo))
    tasks = sorted(set(next(iter(models.values()))) - set(args.exclude))
    if args.tasks:
        writer.writerow(["task", *models])
        for name in tasks:
            writer.writerow(
                [
                    name,
                    *(
                        next((r["iteration"] for r in runs[name] if r["passed"] is True), "NA")
                        for runs in models.values()
                    ),
                ]
            )
    else:
        writer.writerow(
            [
                "model",
                "k",
                "records",
                "completion_tokens",
                "solved",
                "observed_next",
                "next_wins",
                "budget",
                "high_score_ev",
                "random_ev",
                "oracle",
            ]
        )
        for model, runs in models.items():
            writer.writerows(summarize(model, {t: runs[t] for t in tasks}))
