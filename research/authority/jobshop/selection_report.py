"""Paired diagnostic counts. Only process CPU of the selection step is timed."""

import csv
from pathlib import Path
from statistics import median

from research.authority.jobshop.guard_report import group

DATA = Path(__file__).with_name("selection_data")


def paired(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    verbose = "prompt" in rows[0]
    index = ("task", "prompt") if verbose else ("task", "width", "seed")
    groups = group(rows, *index, "method")
    for tag in ["all", "dev", "heldout"] if verbose else ["1", "3", "10", "30", "all"]:
        summary = []
        for (*key, method), batch in groups.items():
            base = groups[(*key, "full")]
            first = batch[0]
            if verbose and tag != "all" and first["split"] != tag:
                continue
            if not verbose and first["width"] != tag:
                continue
            if len(batch) != len(base):
                raise ValueError("unpaired comparisons")
            expected = ["makespan", "slots", "batches"] + (
                ["score", "moves"] if verbose else ["position"]
            )
            if any(len({r[k] for r in batch + base}) != 1 for k in expected):
                raise ValueError("delivery mismatch")

            def time(runs):
                return median(int(r["cpu_ns"]) for r in runs) / 1e6

            times = [int(r["timings"]) for r in batch]
            if len(set(times)) != 1:
                raise ValueError("non-repeatable evaluation count")
            summary.append(
                dict(
                    method=method,
                    cost=time(batch),
                    original=time(base),
                    timings=times[0],
                    task=first["task"],
                    prompt=first.get("prompt", ""),
                )
            )
        for (method,), batch in group(summary, "method").items():
            total = sum(r["cost"] for r in batch)
            original = sum(r["original"] for r in batch)
            print(
                tag,
                method,
                len(batch),
                sum(r["timings"] for r in batch),
                f"{total:.3f} ms",
                f"{total / original:.4f}",
                sum(r["cost"] < r["original"] for r in batch),
                "faster",
            )


if __name__ == "__main__":
    for name in ("sequence.csv", "scans.csv", "recheck.csv", "compact_scans.csv"):
        paired(DATA / name)
