"""Full paired request-by-admission design.

Every rank is frozen using only the primary stream. Evaluate all potential
adoption decisions separately, then join on the request mask. An audit checks
the join against the restricted executor. Results depend on explicit controls,
including a secondary-request maximum of one per problem.
"""

import argparse
import csv
from pathlib import Path

import numpy as np

from research.authority.modeling.decision import Initial, features, routes, submit, train
from research.authority.modeling.explore import training_pairs
from research.authority.modeling.panel import hit, panel
from research.authority.modeling.records import WEIGHT, verify
from research.authority.option import rank, tree

GATES = ("replace", "eligible", "numeric", "learned")
QUOTAS = (0, 10, 25, 50, 75, 100)
KEYS = (
    "failure",
    "rescue",
    "signed",
    "admitted",
    "random",
    "invalid",
    "structural",
    "eligible_value",
    "numeric_value",
)


def write(dest, rows):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def rank_indices(scores, tie):
    idx = np.lexsort((tie, -np.asarray(scores, dtype=float)))
    return np.argsort(idx)


def propose_costs(data, size):
    candidates = [c.proposals[size] for c, y in data]
    return np.array(
        [(p.solved, p.raw or 0, int(p.raw is None)) for p in candidates], dtype=np.int64
    )


def decisions(rule, initial, secondaries, tie):
    return {
        k: np.array(
            [
                d.adopted
                for d in submit(rule, initial, secondaries.__getitem__, tie, tie, len(initial), k)
            ],
            bool,
        )
        for k in GATES
    }


def rankers(training, rule, first, second, initial, tie):
    result = routes(rule, initial, tie)
    x = [Initial(c.length, c.proposals[first]) for c, y in training]
    y = [c.proposals[second] for c, t in training]
    old = np.array([hit(c.proposals[first], t.answer) for c, t in training])
    new = np.array([hit(c.proposals[second], t.answer) for c, t in training])
    for gate in ["eligible", "numeric"]:
        ids = np.arange(len(x))
        keep = np.asarray(
            [d.adopted for d in submit(rule, x, y.__getitem__, ids, ids, len(ids), gate)]
        )
        gain = np.column_stack((keep & ~old & new, keep & old & ~new)).astype(float)
        predictor = tree().fit(np.asarray([features(i) for i in x], float), gain)
        outcome = predictor.predict(np.asarray([features(i) for i in initial], float))
        result[gate + "_value"] = outcome[:, 0] - outcome[:, 1]
    if tuple(result) != KEYS or not all(np.isfinite(v).all() for v in result.values()):
        raise ValueError("ranker mismatch")
    return result


def tables(training, data, first, second):
    rule = train(training, first, second, separate=True)
    n = len(data)
    tie = np.random.default_rng(4310).permutation(n)
    x = [Initial(c.length, c.proposals[first]) for c, t in data]
    priors = rankers(training, rule, first, second, x, tie)
    positions = {k: rank_indices(v, tie) for k, v in priors.items()}
    y = [c.proposals[second] for c, t in data]
    choices = decisions(rule, x, y, tie)
    a = np.array([hit(c.proposals[first], t.answer) for c, t in data])
    b = np.array([hit(c.proposals[second], t.answer) for c, t in data])
    cp = propose_costs(data, first)
    cs = propose_costs(data, second)
    fixed = dict(first=first, second=second)
    details = []
    for i, (case, target) in enumerate(data):
        details.append(
            dict(
                **fixed,
                index=target.index,
                source=target.source,
                cluster=target.group,
                primary=int(a[i]),
                secondary=int(b[i]),
                primary_status=x[i].current.status,
                secondary_status=y[i].status,
                **{f"accept_{k}": int(v[i]) for k, v in choices.items()},
                **{f"rank_{k}": int(v[i]) for k, v in positions.items()},
                **{f"score_{k}": float(v[i]) for k, v in priors.items()},
            )
        )
    summary = []
    for route, priority in priors.items():
        for quota in QUOTAS:
            count = n * quota // 100
            mask = positions[route] < count
            if not np.array_equal(mask, rank(priority, tie, count)):
                raise ValueError("invalid ranking")
            sol, chars, unknown = (cp + cs * mask[:, None]).sum(axis=0)
            for gate, adopt in choices.items():
                use = mask & adopt
                chosen = np.where(use, b, a)
                if quota == 50:
                    fetched = []

                    def fetch(i):
                        fetched.append(i)
                        return y[i]

                    direct = submit(rule, x, fetch, priority, tie, count, gate)
                    if fetched != np.flatnonzero(mask).tolist() or not np.array_equal(
                        use, [d.adopted for d in direct]
                    ):
                        raise ValueError("replay and masked executor differ")
                summary.append(
                    dict(
                        **fixed,
                        quota=quota,
                        route=route,
                        adopt=gate,
                        n=n,
                        calls=n + count,
                        solves=sol,
                        scale=WEIGHT[first] * n + WEIGHT[second] * count,
                        characters=chars,
                        missing_lengths=unknown,
                        requested=count,
                        retained=int((mask & ~adopt).sum()),
                        primary=int(a.sum()),
                        hits=int(chosen.sum()),
                        rescued=int((chosen & ~a).sum()),
                        damaged=int((a & ~chosen).sum()),
                        offered_rescue=int((mask & ~a & b).sum()),
                        offered_harm=int((mask & a & ~b).sum()),
                    )
                )
    return details, summary


def run(root, path, dest, part):
    verify(root)
    training = list(panel(path, root, "train"))
    cases = list(panel(path, root, part))
    details, results = [], []
    for first, second in training_pairs():
        rows, stats = tables(training, cases, first, second)
        details.extend(rows)
        results.extend(stats)
        print(
            part,
            first,
            second,
            [
                (r["route"], r["adopt"], r["hits"])
                for r in stats
                if r["quota"] == 50
                and (r["route"], r["adopt"])
                in [
                    ("signed", "replace"),
                    ("signed", "eligible"),
                    ("admitted", "learned"),
                    ("failure", "numeric"),
                    ("numeric_value", "numeric"),
                ]
            ],
            flush=True,
        )
    write(dest / f"{part}_decisions.csv", details)
    write(dest / f"{part}_summary.csv", results)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--part", choices=["dev", "test"], default="dev")
    args = p.parse_args()
    run(args.root, args.data, args.dest, args.part)


if __name__ == "__main__":
    main()
