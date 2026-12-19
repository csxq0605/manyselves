"""Run development comparisons; no path to select the evaluation partition here."""

import argparse
import csv
from pathlib import Path

import numpy as np

from research.authority.modeling.decision import Initial, routes, submit, train
from research.authority.modeling.panel import hit, panel
from research.authority.modeling.records import SIZES


def training_pairs():
    return [("7b", "32b"), ("14b", "32b"), ("14b", "72b"), ("32b", "72b")]


def explore(train_data, dev_data):
    for first, second in training_pairs():
        rule = train(train_data, first, second)
        tie = np.random.default_rng(4310).permutation(len(dev_data))
        states = [Initial(c.length, c.proposals[first]) for c, y in dev_data]
        budgets = [0, 0.1, 0.25, 0.5, 0.75, 1]
        scores = routes(rule, states, tie)

        def fetch(i):
            return dev_data[i][0].proposals[second]

        for name, priority in scores.items():
            for frac in budgets:
                n = int(len(dev_data) * frac)
                for accept in ["replace", "eligible", "numeric", "learned"]:
                    choice = submit(rule, states, fetch, priority, tie, n, accept)
                    old = np.array(
                        [
                            hit(a.primary, y.answer)
                            for a, (c, y) in zip(choice, dev_data, strict=True)
                        ]
                    )
                    new = np.array(
                        [hit(a.final, y.answer) for a, (c, y) in zip(choice, dev_data, strict=True)]
                    )
                    yield dict(
                        first=first,
                        second=second,
                        quota=frac,
                        called=n,
                        route=name,
                        adopt=accept,
                        retained=sum(not d.adopted for d in choice if d.secondary is not None),
                        hits=int(new.sum()),
                        saved=int((~old & new).sum()),
                        damaged=int((old & ~new).sum()),
                    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    train_data = list(panel(args.data, args.root, "train"))
    dev = list(panel(args.data, args.root, "dev"))
    for batch in (train_data, dev):
        print(
            len(batch),
            [
                (
                    name,
                    sum(hit(c.proposals[name], y.answer) for c, y in batch),
                    sum(c.proposals[name].usable for c, y in batch),
                )
                for name in SIZES
            ],
            "upper bound",
            sum(any(hit(p, y.answer) for p in c.proposals.values()) for c, y in batch),
            flush=True,
        )
    results = list(explore(train_data, dev))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    for a, b in training_pairs():
        print(a, b, "(replace, eligible, numeric, learned)")
        for route in ["invalid", "structural", "failure", "rescue", "signed", "admitted"]:
            row = [
                r["hits"]
                for r in results
                if r["first"] == a
                and r["second"] == b
                and r["quota"] == 0.5
                and r["route"] == route
            ]
            print(route, row)


if __name__ == "__main__":
    main()
