"""Separate decision-time observations from outcome labels and task identities."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from research.authority.modeling.records import CATALOG, SIZES, load_lines, normalized, partition


@dataclass(frozen=True)
class Proposal:
    size: str
    status: str
    value: float | None
    raw: int | None
    truncated: bool
    solved: int
    n: int = 0
    m: int = 0
    nnz: int = 0
    integer: int = 0
    maximize: bool = False
    cost_terms: int = 0
    unlinked: int = 0
    repeated: int = 0
    zero_rows: int = 0

    @property
    def usable(self):
        return self.status in ("optimal", "infeasible")


class Target(NamedTuple):
    index: int
    source: str
    group: int
    answer: float | None


@dataclass(frozen=True)
class Case:
    length: int
    proposals: dict[str, Proposal]


def hit(p, answer):
    if p is None:
        return False
    if answer is None:
        return p.status == "infeasible"
    return p.status == "optimal" and abs(p.value - answer) <= 1e-6 * max(1, abs(answer))


def same(a, b):
    if not a.usable or not b.usable or a.status != b.status:
        return False
    if a.status == "infeasible":
        return True
    return abs(a.value - b.value) <= 1e-6 * max(1, abs(a.value), abs(b.value))


def panel(path, root, part):
    """Indices only join ledgers; never pass them to the policy."""
    if part not in ("train", "dev", "test"):
        raise ValueError(part)
    data = Path(path) / part
    catalog = list(load_lines(Path(root) / CATALOG))
    entries = json.loads((data / "tasks.json").read_text())
    if [r["index"] for r in entries] != partition(catalog)[part]:
        raise ValueError("unexpected split")
    lookup = {x["index"]: {} for x in entries}
    for size in SIZES:
        for row in load_lines(data / f"observations-{size}.jsonl"):
            idx = row.pop("index")
            if size in lookup[idx]:
                raise ValueError("duplicate proposal")
            proposal = Proposal(size=size, **row)
            if (proposal.status == "optimal") != (proposal.value is not None):
                raise ValueError("unexpected result")
            lookup[idx][size] = proposal
    groups = {}
    for entry in entries:
        i = entry["index"]
        r = catalog[i]
        if set(lookup[i]) != set(SIZES):
            raise ValueError("incomplete record")
        key = normalized(r["question"])
        label = Target(
            i,
            r["source"],
            groups.setdefault(key, len(groups)),
            float(r["answer"]) if r["answer"] is not None else None,
        )
        yield Case(entry["question_length"], lookup[i]), label
