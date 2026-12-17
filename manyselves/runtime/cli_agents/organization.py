"""Organization and scheduling policies for a multi-agent engineering workflow.

The orchestrator can run the same task under several organizations, so that
their effect on an engineering benchmark can be compared under one budget:

* ``solo``        one worker gets the whole task;
* ``native``      one worker gets the whole task and may start its own sub-agents;
* ``parallel``    workers own disjoint parts, a program assembles their files;
* ``sequential``  workers own disjoint parts and run in order, each one seeing
                  what the previous ones delivered;
* ``staged``      parallel authors, then one integrating worker adjusts the
                  assembled design (``orchestrated`` is an older name for it);
* ``adaptive``    rounds of parallel authors whose boundaries and attempt
                  budgets are revised between rounds from tool measurements.

The ``adaptive`` policy is built from three pieces kept here, each a plain
function so it can be tested and replayed without agents:

1. ``measure_contributions`` evaluates the shared design with each worker's
   change applied alone, all together, and all but one.  The evaluation is the
   task's own assembly and check programs (for a gearbox: build the parts, run
   the motion simulation, score it), so the measurement costs program runs, not
   agent turns.
2. ``revise_plan`` turns the measurement into the next round's organization:
   a change that makes the whole worse when it is kept is reverted to the
   previous accepted design, and workers whose changes only pay off (or only
   hurt) in combination are given one shared assignment, because the split they
   were given does not separate their decisions.
3. ``allocate`` splits the next round's attempts among the groups, at least one
   each and the rest in proportion to the gain each group's change measured.

None of this knows about the engineering domain; it sees part names, scores
and budgets only.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from manyselves.runtime.cli_agents.authority import AuthorityPlan, Constraint, Part, plan_authority
from manyselves.runtime.cli_agents.checks import CheckResult

Organization = Literal["solo", "native", "parallel", "sequential", "staged", "orchestrated", "adaptive"]
Selection = frozenset[str]


def score_of(results: Iterable[CheckResult], key: str = "score") -> float:
    """The numeric score a check printed in its verdict, else 1.0 for a pass and 0.0 for a fail."""
    results = list(results)
    for r in results:
        value = (r.verdict or {}).get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return 1.0 if results and all(r.passed for r in results) else 0.0


class Contribution(BaseModel):
    """Scores of the shared design under different selections of the workers' changes."""

    units: list[str]
    base: float
    joint: float
    alone: dict[str, float] = Field(default_factory=dict)
    without: dict[str, float] = Field(default_factory=dict)
    scores: dict[str, float] = Field(default_factory=dict)

    def marginal(self, unit: str) -> float:
        """What the unit's change adds when it is the only change."""
        return self.alone[unit] - self.base

    def in_context(self, unit: str) -> float:
        """What the unit's change adds when all the other changes are kept."""
        return self.joint - self.without[unit]

    def dependence(self, unit: str) -> float:
        """How much the unit's effect depends on the others' changes."""
        return self.in_context(unit) - self.marginal(unit)

    @property
    def interaction(self) -> float:
        return self.joint - self.base - sum(self.marginal(u) for u in self.units)

    def best(self) -> tuple[Selection, float]:
        """The best evaluated selection; smaller selections win ties."""
        ranked = sorted(self.scores.items(), key=lambda kv: (-kv[1], len(_decode(kv[0])), kv[0]))
        key, value = ranked[0]
        return _decode(key), value


def _encode(selection: Iterable[str]) -> str:
    return "+".join(sorted(selection)) or "-"


def _decode(key: str) -> Selection:
    return frozenset() if key == "-" else frozenset(key.split("+"))


async def measure_contributions(evaluate: Callable[[Selection], Awaitable[float]], units: Sequence[str]) -> Contribution:
    """Score the base, each change alone, all changes, and all but each one.

    ``evaluate`` receives the set of units whose changes to apply on top of the
    current accepted design.  Each distinct selection is evaluated once, so two
    units cost four evaluations and ``n`` units at most ``2n + 2``.
    """
    units = list(dict.fromkeys(units))
    seen: dict[str, float] = {}

    async def score(selection: Iterable[str]) -> float:
        key = _encode(selection)
        if key not in seen:
            seen[key] = float(await evaluate(_decode(key)))
        return seen[key]

    everyone = frozenset(units)
    base = await score(())
    joint = await score(everyone)
    alone = {u: await score({u}) for u in units}
    without = {u: await score(everyone - {u}) for u in units}
    return Contribution(units=units, base=base, joint=joint, alone=alone, without=without, scores=dict(seen))


class Revision(BaseModel):
    """The next round's organization and why it was chosen."""

    plan: AuthorityPlan
    keep: list[str]
    reverted: list[str]
    coupled: list[str]
    reasons: list[str]


def revise_plan(
    parts: Sequence[Part],
    constraints: Sequence[Constraint],
    agents: Sequence[str],
    owners: Mapping[str, Sequence[str]],
    measured: Contribution,
    *,
    tolerance: float = 0.0,
) -> Revision:
    """Revert harmful changes and join workers whose decisions did not separate.

    ``owners`` maps each measured unit to the parts it was responsible for.
    The kept selection is the best one evaluated, so a unit outside it is
    reverted.  Among kept units, those whose effect changes by more than
    ``tolerance`` depending on the others are coupled: a measured joint
    constraint over their parts is added, and ``plan_authority`` packs them
    onto one agent.
    """
    keep_set, _ = measured.best()
    keep = [u for u in measured.units if u in keep_set]
    reverted = [u for u in measured.units if u not in keep_set]
    reasons = []
    for u in reverted:
        reasons.append(f"{u}: reverted, the design scored {measured.joint:.4g} with it and "
                       f"{measured.without[u]:.4g} without it")
    coupled = [u for u in keep if len(measured.units) > 1 and abs(measured.dependence(u)) > tolerance]
    extra = list(constraints)
    if len(coupled) > 1:
        joined = [p for u in coupled for p in owners.get(u, [])]
        extra.append(Constraint(id="measured:" + "+".join(coupled), parts=joined, mode="joint"))
        reasons.append(f"{', '.join(coupled)}: joined, each change's effect moved by more than {tolerance:g} "
                       f"with the others ({', '.join(f'{u} {measured.dependence(u):+.4g}' for u in coupled)})")
    plan = plan_authority(parts, extra, agents)
    return Revision(plan=plan, keep=keep, reverted=reverted, coupled=coupled if len(coupled) > 1 else [], reasons=reasons)


def allocate(total: int, groups: Sequence[str], gains: Mapping[str, float]) -> dict[str, int]:
    """Split ``total`` attempts among ``groups``: one each, the rest by positive gain.

    Uses the largest-remainder rule with ties broken by group order, so the
    split is deterministic.  With no positive gain the rest is split evenly.
    Fewer attempts than groups go to the groups with the largest gain.
    """
    groups = list(groups)
    if total <= 0 or not groups:
        return dict.fromkeys(groups, 0)
    order = sorted(groups, key=lambda g: (-gains.get(g, 0.0), groups.index(g)))
    if total < len(groups):
        return {g: int(g in order[:total]) for g in groups}
    share = dict.fromkeys(groups, 1)
    rest = total - len(groups)
    weights = {g: max(gains.get(g, 0.0), 0.0) for g in groups}
    if sum(weights.values()) <= 0:
        weights = dict.fromkeys(groups, 1.0)
    whole = sum(weights.values())
    exact = {g: rest * weights[g] / whole for g in groups}
    for g in groups:
        share[g] += int(exact[g])
    left = rest - sum(int(exact[g]) for g in groups)
    for g in sorted(groups, key=lambda g: (-(exact[g] - int(exact[g])), groups.index(g)))[:left]:
        share[g] += 1
    return share
