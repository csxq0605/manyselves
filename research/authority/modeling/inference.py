"""Cluster-paired uncertainty and deployment sensitivities on frozen evidence.

All primary comparisons average over the same pairs and quotas within a task
before resampling. Resampling is conditional on the observed ranking of this
batch. It does not simulate unseen sources or retrain a policy.
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

from research.authority.modeling.compare import GATES, KEYS, QUOTAS, rank_indices, write

BUDGETS = (10, 25, 50, 75)
CONTRASTS = {
    "adoption": (("signed", "eligible"), ("signed", "replace")),
    "admitted_rank": (("admitted", "learned"), ("signed", "learned")),
    "numeric_rank": (("numeric_value", "numeric"), ("failure", "numeric")),
    "gate_learned": (("signed", "learned"), ("signed", "numeric")),
    "failure_vs_random": (("failure", "numeric"), ("random", "numeric")),
    "end_to_end": (("admitted", "learned"), ("signed", "replace")),
    "same_gate": (("eligible_value", "eligible"), ("signed", "eligible")),
}


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def group(rows, *keys):
    index = defaultdict(list)
    for row in rows:
        index[tuple(row[k] for k in keys)].append(row)
    return index


def vec(rows, k, kind=int):
    return np.asarray([kind(r[k]) for r in rows])


def intervals(matrix, clusters, reps=4096):
    groups, ids = np.unique(clusters, return_inverse=True)
    totals = np.zeros((len(groups), matrix.shape[1]))
    np.add.at(totals, ids, matrix)
    counts = np.bincount(ids)
    rng = np.random.default_rng(20261219)
    draws = []
    for i in range(0, reps, 128):
        indices = rng.integers(0, len(groups), size=(min(128, reps - i), len(groups)))
        draws.append(totals[indices].sum(axis=1) / counts[indices].sum(axis=1)[:, None])
    q = np.quantile(np.concatenate(draws), [0.025, 0.975, 0.025 / 3, 1 - 0.025 / 3], axis=0)
    return q, (totals / counts[:, None]).mean(axis=0)


def matrix(rows, seed=4310):
    n = len(rows)
    old, new = vec(rows, "primary"), vec(rows, "secondary")
    tie = np.random.default_rng(seed).permutation(n)
    out = {}
    for route in KEYS:
        score = -tie if route == "random" else vec(rows, "score_" + route, float)
        position = rank_indices(score, tie)
        if seed == 4310 and not np.array_equal(position, vec(rows, "rank_" + route)):
            raise ValueError("tie order mismatch")
        for gate in GATES:
            flags = vec(rows, "accept_" + gate)
            out[route, gate] = np.column_stack(
                [np.where((position < n * q // 100) & (flags == 1), new, old) for q in QUOTAS]
            )
    return out


def contrast(mat):
    keep = [QUOTAS.index(q) for q in BUDGETS]
    return np.column_stack(
        [
            (mat[left][:, keep] - mat[right][:, keep]).mean(axis=1)
            for left, right in CONTRASTS.values()
        ]
    )


def describe(labels, data, names, excluded):
    q, dedup = intervals(data, vec(labels, "cluster"))
    sources = vec(labels, "source", str)
    parts = {s: data[sources == s].mean(axis=0) for s in sorted(set(sources))}
    macro = np.mean(list(parts.values()), axis=0)
    clean = data[[int(r["index"]) not in excluded for r in labels]].mean(axis=0)
    for j, name in enumerate(names):
        yield dict(
            contrast=name,
            delta=data[:, j].mean(),
            lo=q[0, j],
            hi=q[1, j],
            adjusted_lo=q[2, j],
            adjusted_hi=q[3, j],
            deduplicated=dedup[j],
            equal_source=macro[j],
            exclude_near=clean[j],
            **{s: p[j] for s, p in parts.items()},
        )


def analyze(path, part):
    by_pair = group(read(path / f"{part}_decisions.csv"), "first", "second")
    summary = group(read(path / f"{part}_summary.csv"), "first", "second")
    near = {
        int(r["index"])
        for r in read(path / "overlap.csv")
        if r["part"] == part and float(r["similarity"]) >= 0.5
    }
    labels = next(iter(by_pair.values()))
    ids = vec(labels, "index")
    all_pairs = []
    sensitivity = []
    for key, rows in by_pair.items():
        if not np.array_equal(ids, vec(rows, "index")):
            raise ValueError("unaligned cases")
        mat = matrix(rows)
        for r in summary[key]:
            col = mat[r["route"], r["adopt"]][:, QUOTAS.index(int(r["quota"]))]
            old = vec(rows, "primary")
            if (int(col.sum()), int((col > old).sum()), int((col < old).sum())) != (
                int(r["hits"]),
                int(r["rescued"]),
                int(r["damaged"]),
            ):
                raise ValueError("summary does not agree with decisions")
        all_pairs.append(contrast(mat))
        sensitivity.append(
            np.array([contrast(matrix(rows, seed)).mean(axis=0) for seed in range(4310, 4330)])
        )
    pooled = np.mean(all_pairs, axis=0)
    estimates = list(describe(labels, pooled, CONTRASTS, near))
    other = np.mean(sensitivity, axis=0)
    for i, r in enumerate(estimates):
        r.update(tie_min=other[:, i].min(), tie_max=other[:, i].max())
    write(path / f"{part}_contrasts.csv", estimates)
    for r in estimates:
        print(
            r["contrast"],
            *[round(r[k] * 100, 3) for k in ["delta", "lo", "hi", "deduplicated", "equal_source"]],
        )
    order = group(read(path / f"{part}_order.csv"), "high", "cost", "method")
    effects = {}
    for (h, c, m), rows in order.items():
        if not np.array_equal(ids, vec(rows, "index")):
            raise ValueError("unaligned order results")
        if not np.array_equal(vec(rows, "choice"), vec(order[h, c, "full"], "choice")):
            raise ValueError("identity mismatch")
        if m != "adaptive":
            continue
        for base in ("full", "fixed", "uniform", "grouped"):
            effects[f"saved_{h}_{c}_vs_{base}"] = vec(order[h, c, base], "resource") - vec(
                rows, "resource"
            )
        if c == "unit":
            effects[f"hits_{h}_vs_first"] = vec(rows, "hit") - vec(rows, "first")
            effects[f"hits_{h}_vs_second"] = vec(rows, "hit") - vec(rows, "second")
    effects["hits_review_vs_plain"] = vec(order["2", "unit", "full"], "hit") - vec(
        order["0", "unit", "full"], "hit"
    )
    records = list(describe(labels, np.column_stack(list(effects.values())), effects, near))
    write(path / f"{part}_order_contrasts.csv", records)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--part", choices=["dev", "test"], default="dev")
    a = p.parse_args()
    analyze(a.folder, a.part)
