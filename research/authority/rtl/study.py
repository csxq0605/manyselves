"""Reproduce per-task decisions and work from public records, without a model.

Only read the external grade after determining a delivery. The explicitly
named oracle is a retrospective ceiling and is never an execution policy.
"""

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from research.authority.certificate import Item, full, shortest
from research.authority.order import OrderStudy, exhaustive

AUTHORS = ("author0", "author1", "author2")
REVIEWS = ("review0", "review1", "review2")
ROLES = tuple(x for pair in zip(AUTHORS, REVIEWS, strict=True) for x in pair)
EDITS = ("local", "continue", "editor", "neutral", "fresh")
GATES = ("direct", "compiles", "clears", "confined", "witness")
VIEWS = ("forecast", "compare", "hint", "compare_reverse", "hint_reverse")


def ensure(ok, what):
    if not ok:
        raise ValueError(what)


def read_records(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    ensure(records and len({x["task"] for x in records}) == len(records), "empty or duplicate")
    return records


def items_of(record):
    out = []
    for role in AUTHORS:
        v = record["versions"][role]
        key, grade = v["key"], v["grade"]
        ensure((grade is None) == (key is None), f"missing/excess opinion for {role}")
        ensure((v["status"] == "observed") == (key is not None), "invalid gate")
        ensure(grade is None or grade in (0, 1, 2), "unknown grade")
        out.append(Item(key, grade or 0))
    return tuple(out)


def tokens(call):
    return call["input_tokens"] + call["output_tokens"]


def version(i):
    return "abstain" if i < 0 else AUTHORS[i]


@dataclass(frozen=True)
class Choice:
    method: str
    output: str
    calls: tuple
    probes: int
    # Retrospective lower bound on actual tokens for certificate policies only.
    floor: int | None = None


def cost_model(records):
    per_role = [[tokens(r["calls"][k]) for r in records if k in r["calls"]] for k in ROLES]
    pooled = [v for a in per_role[1::2] for v in a]
    return tuple(mean(x or pooled or [1]) for x in per_role)


def fit(records):
    data = [items_of(r) for r in records]
    prices = cost_model(records)
    return {
        "support": OrderStudy.fit(data, 0, (1,) * 6),
        "panel": OrderStudy.fit(data, 2, (1,) * 6),
        "price": OrderStudy.fit(data, 2, prices),
    }


def committee(records, studies):
    items = items_of(records)
    calls = records["calls"]
    observed_costs = [tokens(calls[r]) if r in calls else 0 for r in ROLES]
    ensure(full(items, 0) == records["contrast"]["original"], "different support")
    ensure(full(items, 2) == records["panel"], "different complete decision")
    ensure(tuple(records["actions"]) == exhaustive(items, 2), "incomplete panel")
    for label, study in studies.items():
        floor = shortest(items, study.high, observed_costs)
        for method, i, actions, _ in study.compare(items):
            n = sum(a % 2 == 0 for a in actions)
            names = tuple(ROLES[a] for a in actions)
            ensure(sum(observed_costs[a] for a in actions) >= floor, "below token floor")
            yield Choice(f"{label}/{method}", version(i), names, n, floor)


def alternates(record):
    items = items_of(record)
    # Raw, unrestricted outputs. Ineligible records are still counted externally.
    for name in AUTHORS:
        yield Choice(name, name, (name,), 0)
    first = next((i for i, v in enumerate(items) if v.key is not None), -1)
    n = first + 1 if first >= 0 else len(items)
    yield Choice("first_eligible", version(first), AUTHORS[:n], n)
    actions = tuple(ROLES[a] for a in exhaustive(items, 2))
    ranked = max(
        (i for i, v in enumerate(items) if v.key is not None),
        key=lambda i: (items[i].grade, -i),
        default=-1,
    )
    yield Choice("grade_only", version(ranked), actions, 3)
    # A cheaper heuristic: the first two agree, so take the first with its own grade.
    # If they do not, fall back to all remaining authors and eligible reviews.
    if items[0].key is not None and items[0].key == items[1].key:
        yield Choice("two_agree", AUTHORS[0], (AUTHORS[0], AUTHORS[1], REVIEWS[0]), 2)
    else:
        yield Choice("two_agree", version(full(items, 2)), actions, 3)


def pairwise(record):
    obs = record["contrast"]
    original = obs["original"]
    views = obs["views"]
    ensure(
        (obs["status"] == "asked" and set(views) == set(VIEWS))
        or (not views and obs["status"] in ("window", "no_pair")),
        "bad view collection",
    )
    if views:
        for key in ("compare", "hint"):
            pair = (views[key]["first"], views[key + "_reverse"]["first"])
            ensure(set(pair) == {original, obs["rival"]}, "label swap")
    for mode in (*VIEWS, "compare_both", "hint_both"):
        chosen = original
        extra = ()
        if views:
            if mode.endswith("_both"):
                a = mode.removesuffix("_both")
                b = a + "_reverse"
                extra = (a, b)
                if views[a]["selected"] == views[b]["selected"]:
                    chosen = views[a]["selected"]
            else:
                chosen = views[mode]["selected"]
                extra = (mode,)
            ensure(chosen in (original, obs["rival"]), "invalid rival")
        yield Choice("view/" + mode, version(chosen), AUTHORS + extra, 3)


def revisions(record):
    versions = record["versions"]
    triggered = "local" in versions
    ensure(all((name in versions) == triggered for name in EDITS), "missing edit")
    for name in EDITS:
        extra = ("revise_" + name,) if name != "local" and triggered else ()
        for gate in GATES:
            adopt = triggered and versions[name]["gates"][gate]
            yield Choice(
                "edit/" + name + "/" + gate,
                name if adopt else AUTHORS[0],
                (AUTHORS[0],) + extra,
                1 + int(triggered),
            )


def amend(record, base):
    initial = base.output
    proposal = record["versions"].get("amended")
    reviewed = "review_amendment" in record["calls"]
    ensure(reviewed == bool(proposal and proposal["gates"]["witness"]), "amendment review")
    accept = reviewed and proposal["grade"] >= record["versions"][initial]["grade"]
    ensure(accept == (record["post"] == "revised"), "wrong post decision")
    delivered = "amended" if accept else initial
    if delivered != "abstain":
        ensure(record["versions"][delivered]["hash"] == record["delivered_hash"], "delivery hash")
    extra = ("review_amendment",) if reviewed else ()
    return Choice(
        "integrated/" + base.method.split("/")[-1],
        delivered,
        base.calls + extra,
        base.probes + 2 * int(proposal is not None),
    )


def alternatives(record, studies):
    yield from alternates(record)
    for base in committee(record, studies):
        yield base
        if base.method in ("panel/full", "panel/uniform"):
            yield amend(record, base)
    yield from pairwise(record)
    yield from revisions(record)


def measure(record, choice):
    calls = [record["calls"][k] for k in choice.calls]
    ensure(len(set(choice.calls)) == len(calls), "duplicate step")
    result = record["versions"].get(choice.output)
    ensure(result is not None or choice.output == "abstain", "unknown version")
    outcome = result["official"] if result else "abstain"
    return {
        "task": record["task"],
        "clock": int(record["clock"]),
        "method": choice.method,
        "version": choice.output,
        "outcome": outcome,
        "success": int(outcome == "pass"),
        "roles": " ".join(choice.calls),
        "calls": len(calls),
        "authors": sum(k in AUTHORS for k in choice.calls),
        "reviews": sum(k in REVIEWS or k == "review_amendment" for k in choice.calls),
        "probes": choice.probes,
        "input": sum(c["input_tokens"] for c in calls),
        "output": sum(c["output_tokens"] for c in calls),
        "tokens": sum(tokens(c) for c in calls),
        "service_ms": round(sum(c["prompt_ms"] + c["predicted_ms"] for c in calls), 3),
        "floor": choice.floor,
    }


def study(records, studies):
    for record in records:
        choices = list(alternatives(record, studies))
        ensure(len({x.method for x in choices}) == len(choices), "duplicate policy")
        for choice in choices:
            yield measure(record, choice)
        # This is the only diagnostic allowed to look at outcomes when choosing an item.
        best = next((k for k in AUTHORS if record["versions"][k]["official"] == "pass"), AUTHORS[0])
        yield measure(record, Choice("oracle", best, AUTHORS, 0))


def write_csv(path, rows):
    rows = list(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("train", type=Path, help="development records only")
    p.add_argument("test", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    training, testing = map(read_records, (args.train, args.test))
    if args.test.resolve() != args.train.resolve():
        ensure(not ({x["task"] for x in training} & {x["task"] for x in testing}), "split overlap")
    studies = fit(training)
    for name, plan in studies.items():
        print(name, plan.costs, plan.fixed_order)
    write_csv(args.out, study(testing, studies))


if __name__ == "__main__":
    main()
