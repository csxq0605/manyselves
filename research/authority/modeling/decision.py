"""The optimization adapter: map observable state to rank and adoption decisions."""

from dataclasses import dataclass
from math import log1p

import numpy as np

from research.authority.modeling.panel import Proposal, hit, same
from research.authority.option import DecisionRule, Evidence, rank


@dataclass(frozen=True)
class Initial:
    length: int
    current: Proposal


def features(x):
    p = x.current
    return [
        log1p(x.length),
        p.usable,
        p.status == "optimal",
        p.status == "infeasible",
        p.status == "invalid",
        p.status == "missing",
        p.truncated,
        p.raw is None,
        log1p(p.raw or 0),
        (p.raw or 0) / max(1, x.length),
        log1p(p.n),
        log1p(p.m),
        log1p(p.nnz),
        p.m / max(1, p.n),
        p.nnz / max(1, p.n * p.m),
        p.integer / max(1, p.n),
        p.maximize,
        p.cost_terms / max(1, p.n),
        p.unlinked / max(1, p.cost_terms),
        p.repeated,
        p.zero_rows,
        p.value == 0,
        (p.value or 0) < 0,
        log1p(abs(p.value or 0)),
    ]


def compare(x, p):
    a = x.current
    first = features(x)
    second = features(Initial(x.length, p))
    delta = [float(s) - float(f) for s, f in zip(second, first, strict=True)]
    common = [
        a.n == p.n,
        a.m == p.m,
        a.maximize == p.maximize,
        abs((a.value or 0) - (p.value or 0)) / max(1, abs(a.value or 0), abs(p.value or 0)),
    ]
    if not p.usable or same(a, p):
        gate = -1
    elif not a.usable:
        gate = 1
    else:
        gate = 0
    return first + second + delta + common, gate


def paired(initial, proposals):
    pairs = [compare(x, p) for x, p in zip(initial, proposals, strict=True)]
    return Evidence(
        np.asarray([v for v, _ in pairs], dtype=float), np.asarray([k for _, k in pairs])
    )


def train(data, first, second, *, separate=False):
    early = [Initial(c.length, c.proposals[first]) for c, y in data]
    secondaries = [c.proposals[second] for c, y in data]
    return DecisionRule.fit(
        np.asarray([features(x) for x in early], dtype=float),
        paired(early, secondaries),
        [hit(c.proposals[first], y.answer) for c, y in data],
        [hit(c.proposals[second], y.answer) for c, y in data],
        [y.source for c, y in data],
        separate=separate,
    )


def routes(rule, initial, tie):
    available = rule.scores(np.asarray([features(x) for x in initial], dtype=float))
    available.update(
        random=-np.asarray(tie),
        invalid=np.array([not x.current.usable for x in initial], float),
        structural=np.array(
            [
                2
                if not x.current.usable
                else int(
                    x.current.status == "infeasible"
                    or x.current.unlinked > 0
                    or not x.current.cost_terms
                    or x.current.repeated > 0
                    or x.current.zero_rows > 0
                )
                for x in initial
            ],
            float,
        ),
    )
    return available


@dataclass(frozen=True)
class Decision:
    primary: Proposal
    secondary: Proposal | None
    adopted: bool

    @property
    def final(self):
        return self.secondary if self.adopted else self.primary


def submit(rule, initial, fetch, priorities, tie, count, admission):
    """Access further observations via fetch only after irrevocable allocation."""
    request = rank(priorities, tie, count)
    ids = np.flatnonzero(request)
    new = [fetch(i) for i in ids]
    x = [initial[i] for i in ids]
    if admission == "replace":
        choices = np.ones(len(ids), bool)
    elif admission == "eligible":
        choices = [b.usable and not same(a.current, b) for a, b in zip(x, new, strict=True)]
    elif admission == "numeric":
        choices = [
            b.usable and not same(a.current, b) and (b.status == "optimal" or not a.current.usable)
            for a, b in zip(x, new, strict=True)
        ]
    elif admission == "learned":
        choices = rule.adopter.decide(paired(x, new))
    else:
        raise ValueError(admission)
    out = [Decision(s.current, None, False) for s in initial]
    for idx, p, adopt in zip(ids, new, choices, strict=True):
        out[idx] = Decision(initial[idx].current, p, bool(adopt))
    return out
