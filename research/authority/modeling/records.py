"""Split complete public task records and solve anonymous mathematical proposals.

No generated code is imported. Outcome keys and questions stay outside the
observation objects passed to the controller.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

from research.authority.modeling.linear import Solution, parse, solve

PIN = "bf2d2768b18acb2b45fc44432ac0028ef04efa8b"
SIZES = ("15b", "3b", "7b", "14b", "32b", "72b")
WEIGHT = dict(zip(SIZES, (1.5, 3, 7, 14, 32, 72), strict=True))
SOURCES = {
    "train": ("mamo_easy_test", "mamo_complex_test", "text2opt_template", "text2opt_unstructured"),
    "dev": ("nlp4lp", "optmath_bench"),
    "test": ("optibench", "nl4opt_test", "industryor", "logior", "bwor", "complexor"),
}
PARTITION = {name: part for part, names in SOURCES.items() for name in names}
CATALOG = "data/milp_benchmark_v3/eligible.jsonl"
CORE = "data/paper_core"


def load_lines(file):
    with file.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def verify(root):
    manifest = json.loads((root / CORE / "manifest.json").read_text())
    if (
        manifest["sha256"][CATALOG]
        != "03ee74835cf7d2f0b47408d8f5deb8868747249d43ff437ce2252728e9e8baec"
    ):
        raise ValueError("wrong input catalog")
    for key, digest in manifest["sha256"].items():
        if hashlib.sha256((root / key).read_bytes()).hexdigest() != digest:
            raise ValueError(f"mismatched input {key}")


def normalized(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def partition(records):
    """Keep the entire test set and first distinct inputs in progressively lower priority sets."""
    groups = {k: [] for k in SOURCES}
    seen = set()
    for part in ("test", "dev", "train"):
        for idx, entry in enumerate(records):
            if PARTITION[entry["source"]] != part:
                continue
            key = normalized(entry["question"])
            if part == "test" or key not in seen:
                groups[part].append(idx)
            seen.add(key)
    kept = set().union(*groups.values())
    groups["quarantine"] = sorted(set(range(len(records))) - kept)
    return groups


def observation(record):
    """The input interface deliberately excludes 'expected', 'id', 'source' and generated code."""
    form = record.get("formulation")
    linear = parse(form)
    outcome = solve(linear) if linear else Solution("invalid" if form is not None else "missing")
    row = dict(
        status=outcome.state,
        value=outcome.answer,
        raw=record.get("raw_len"),
        truncated=bool(record.get("truncated")),
        solved=int(linear is not None),
    )
    if linear is not None:
        constrained = {t.index for r in linear.rows for t in r.terms}
        nonzero = {i for i, c in enumerate(linear.objective) if c != 0}
        row.update(
            n=len(linear.variables),
            m=len(linear.rows),
            nnz=sum(len(r.terms) for r in linear.rows),
            integer=sum(v.integral for v in linear.variables),
            maximize=linear.maximize,
            cost_terms=len(nonzero),
            unlinked=len(nonzero - constrained),
            repeated=len(linear.rows) - len(set(linear.rows)),
            zero_rows=sum(not r.terms for r in linear.rows),
        )
    return row


def fetch(root, output, parts):
    verify(root)
    catalog = list(load_lines(root / CATALOG))
    if len(catalog) != 3034 or len({r["id"] for r in catalog}) != len(catalog):
        raise ValueError("incomplete or repeated problem identifiers")
    grouped = partition(catalog)
    print("retained", {k: len(v) for k, v in grouped.items()}, flush=True)
    for part in parts:
        dest = output / part
        dest.mkdir(parents=True, exist_ok=True)
        ids = {catalog[i]["id"]: i for i in grouped[part]}
        entries = [
            {"index": i, "question_length": len(catalog[i]["question"])} for i in grouped[part]
        ]
        (dest / "tasks.json").write_text(json.dumps(entries))
        for size in SIZES:
            file = dest / f"observations-{size}.jsonl"
            pending = file.with_suffix(".working")
            checked = set()
            counts = Counter()
            with pending.open("w") as f:
                for candidate in load_lines(root / CORE / "candidates" / f"dual_{size}.jsonl"):
                    identity = candidate["id"]
                    if identity not in ids:
                        continue
                    if identity in checked:
                        raise ValueError(f"duplicate proposal {identity}")
                    checked.add(identity)
                    # Only these three fields are allowed through the solver boundary.
                    data = {k: candidate.get(k) for k in ("formulation", "raw_len", "truncated")}
                    obs = observation(data)
                    counts[obs["status"]] += 1
                    f.write(json.dumps(dict(index=ids[identity], **obs), allow_nan=False) + "\n")
            if checked != set(ids):
                raise ValueError(f"incomplete stream {part} {size}")
            pending.replace(file)
            print(
                part,
                size,
                len(checked),
                dict(counts) if part in ("train", "dev") else "sealed",
                flush=True,
            )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--parts", nargs="+", choices=[*SOURCES, "quarantine"], default=[*SOURCES, "quarantine"]
    )
    args = p.parse_args()
    fetch(args.root, args.output, args.parts)


if __name__ == "__main__":
    main()
