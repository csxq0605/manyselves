"""Evaluate a fixed delivery rule on the ORSMT panel, with and without historical MC evidence."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

from research.authority.certificate import Item, full
from research.authority.modeling.panel import hit, panel
from research.authority.modeling.records import CATALOG, CORE, WEIGHT, load_lines, verify
from research.authority.order import OrderStudy, total

AUTHORS = ("72b", "32b", "14b")
COSTS = {"unit": (1, 1, 1, 1, 1, 1), "cheap": (10, 1, 10, 1, 10, 1), "heavy": (1, 5, 1, 5, 1, 5)}


def grades(root, needed):
    """Read only the published relation state after an exact input-record join."""
    catalog = list(load_lines(root / CATALOG))
    ids = {catalog[y.index]["id"]: y.index for _, y in needed}
    lookup = {}
    for size in AUTHORS:
        for r in load_lines(root / CORE / "verification" / f"mc_{size}.jsonl"):
            if r["id"] not in ids:
                continue
            key = ids[r["id"]], size
            if key in lookup:
                raise ValueError("non-unique MC grade")
            lookup[key] = {"REFUTED": 0, "EQUIVALENT": 2}.get(r["state"], 1)
    if len(lookup) != len(ids) * len(AUTHORS):
        raise ValueError("missing MC records")
    return lookup


def key(p):
    """Exact strings give transitive groups. This is not the answer-match test."""
    if not p.usable:
        return None
    if p.status == "infeasible":
        return "infeasible"
    return format(p.value or 0.0, ".8g")


def items(c, y, side):
    return tuple(Item(key(c.proposals[size]), side[y.index, size]) for size in AUTHORS)


def rows(train, test, root):
    lookup = grades(root, train + test)
    training = [items(c, y, lookup) for c, y in train]
    for high in (0, 2):
        for cost, costs in COSTS.items():
            if not high and cost != "unit":
                continue
            study = OrderStudy.fit(training, high, costs)
            print("train-selected order", high, cost, study.fixed_order, flush=True)
            for c, y in test:
                offers = items(c, y, lookup)
                proposals = [c.proposals[s] for s in AUTHORS]
                outcomes = [int(hit(p, y.answer)) for p in proposals]
                # A naive rule can lock the winning group after two votes, even
                # if it has not established which exact implementation is selected.
                early = (
                    full(offers[:2], high)
                    if offers[0].key is not None and offers[0].key == offers[1].key
                    else full(offers, high)
                )
                for name, winner, path, lower in study.compare(offers):
                    requested = [i // 2 for i in path if i % 2 == 0]
                    checked = [i // 2 for i in path if i % 2 == 1]
                    yield dict(
                        index=y.index,
                        source=y.source,
                        cluster=y.group,
                        high=high,
                        cost=cost,
                        method=name,
                        choice=winner,
                        early=early,
                        hit=outcomes[winner] if winner >= 0 else 0,
                        early_hit=outcomes[early] if early >= 0 else 0,
                        first=outcomes[0],
                        second=outcomes[1],
                        third=outcomes[2],
                        any_hit=max(outcomes),
                        actions=".".join(map(str, path)),
                        authors=len(requested),
                        reviews=len(checked),
                        solves=sum(proposals[i].solved for i in requested),
                        scale=sum(WEIGHT[AUTHORS[i]] for i in requested),
                        characters=sum(proposals[i].raw or 0 for i in requested),
                        missing_lengths=sum(proposals[i].raw is None for i in requested),
                        resource=total(costs, path),
                        floor=lower,
                    )


def run(root, data, part, out):
    verify(root)
    training = list(panel(data, root, "train"))
    target = list(panel(data, root, part))
    results = defaultdict(list)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        writer = None
        for row in rows(training, target, root):
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            results[row["high"], row["cost"], row["method"]].append(row)
    for kind, rs in results.items():
        print(
            *kind,
            "hits",
            sum(r["hit"] for r in rs),
            "identity flips",
            sum(r["choice"] != r["early"] for r in rs),
            *[
                round(mean(r[k] for r in rs), 4)
                for k in ["authors", "reviews", "resource", "floor"]
            ],
            flush=True,
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--part", choices=["dev", "test"], default="dev")
    a = p.parse_args()
    run(a.root, a.data, a.part, a.out)


if __name__ == "__main__":
    main()
