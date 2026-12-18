"""Input-only overlap check. Never load candidate outcomes for this calculation."""

import argparse
import csv
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from research.authority.modeling.records import CATALOG, load_lines, normalized, partition


def shingles(text):
    words = re.findall(
        r"[a-z]+|\d+(?:\.\d+)?|[^\s\w]", unicodedata.normalize("NFKC", text).casefold()
    )
    words = [("#" if w[:1].isdigit() else w) for w in words]
    if len(words) < 3:
        return {tuple(words)}
    return {tuple(words[i : i + 3]) for i in range(len(words) - 2)}


def nearest(catalog):
    groups = partition(catalog)
    keys = {i: shingles(r["question"]) for i, r in enumerate(catalog)}
    for name, against in (("dev", groups["train"]), ("test", groups["train"] + groups["dev"])):
        inverted = defaultdict(list)
        for j in against:
            for w in keys[j]:
                inverted[w].append(j)
        for i in groups[name]:
            intersect = Counter(x for word in keys[i] for x in inverted[word])
            score, index = max(
                ((n / (len(keys[i]) + len(keys[j]) - n), -j) for j, n in intersect.items()),
                default=(0, 0),
            )
            yield dict(
                part=name,
                index=i,
                source=catalog[i]["source"],
                nearest=-index if score > 0 else None,
                similarity=score,
            )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    catalog = list(load_lines(args.root / CATALOG))
    print(
        "scope",
        len(catalog),
        "literal",
        len({r["question"] for r in catalog}),
        "normalized",
        len({normalized(r["question"]) for r in catalog}),
    )
    groups = partition(catalog)
    for part, indices in groups.items():
        print(part, len(indices), len({normalized(catalog[i]["question"]) for i in indices}))
    rows = list(nearest(catalog))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    for cutoff in (0.5, 0.8, 0.95, 1):
        print(cutoff, Counter(x["source"] for x in rows if x["similarity"] >= cutoff))


if __name__ == "__main__":
    main()
