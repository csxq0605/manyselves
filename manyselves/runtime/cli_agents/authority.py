"""Assigning design authority from what can be checked independently.

Given the parts of a deliverable and the constraints between them, this module
decides which parts must stay with one agent and which can be developed in
parallel.  The rule is the one the gearbox experiments suggested:

* a constraint whose check can verify each part on its own (for example against
  a published fixture) does not couple the parts it mentions;
* a constraint that can be removed by fixing a shared value first (a
  *convention*, such as a coordinate frame or a tooth-count pair) does not couple
  them either, but someone has to publish that value before parallel work starts;
* any other constraint couples its parts, so they go to the same agent.

The coupled parts form the connected components of a graph, the components are
packed onto the available agents, and every constraint that crosses agents is
re-checked when the pieces are integrated.  This is a scheduling policy of the
runtime; it knows nothing about gears.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field


class Part(BaseModel):
    id: str
    effort: float = 1.0


class Constraint(BaseModel):
    id: str
    parts: list[str]
    mode: Literal["separable", "convention", "joint"] = "joint"
    check: str | None = None


class AuthorityPlan(BaseModel):
    groups: list[list[str]]
    assignment: dict[str, list[str]]
    idle_agents: list[str] = Field(default_factory=list)
    prechecks: dict[str, list[str]] = Field(default_factory=dict)
    conventions: list[str] = Field(default_factory=list)
    integration_checks: list[str] = Field(default_factory=list)

    def owner(self, part: str) -> str:
        for agent, parts in self.assignment.items():
            if part in parts:
                return agent
        raise KeyError(part)


class _Union:
    def __init__(self, items: Sequence[str]) -> None:
        self.parent = {i: i for i in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def plan_authority(parts: Sequence[Part], constraints: Sequence[Constraint], agents: Sequence[str]) -> AuthorityPlan:
    """Group coupled parts and pack the groups onto ``agents``.

    Groups are packed largest effort first onto the least-loaded agent, which is
    the classic longest-processing-time rule; ties go to the earlier agent so the
    plan is deterministic.  Agents left without a group are reported as idle:
    adding them would not create independent work.
    """
    if not agents:
        raise ValueError("at least one agent is needed")
    ids = [p.id for p in parts]
    if len(set(ids)) != len(ids):
        raise ValueError("part ids must be unique")
    effort = {p.id: p.effort for p in parts}
    union = _Union(ids)
    for c in constraints:
        unknown = set(c.parts) - set(ids)
        if unknown:
            raise ValueError(f"constraint {c.id} names unknown parts {sorted(unknown)}")
        if c.mode == "joint":
            for other in c.parts[1:]:
                union.join(c.parts[0], other)
    members: dict[str, list[str]] = {}
    for pid in ids:
        members.setdefault(union.find(pid), []).append(pid)
    groups = sorted(members.values(), key=lambda g: (-sum(effort[p] for p in g), ids.index(g[0])))

    load = {a: 0.0 for a in agents}
    assignment: dict[str, list[str]] = {a: [] for a in agents}
    for group in groups:
        target = min(agents, key=lambda a: (load[a], list(agents).index(a)))
        assignment[target].extend(group)
        load[target] += sum(effort[p] for p in group)
    for a in agents:
        assignment[a].sort(key=ids.index)

    owner = {p: a for a, ps in assignment.items() for p in ps}
    prechecks: dict[str, list[str]] = {}
    conventions: list[str] = []
    integration: list[str] = []
    for c in constraints:
        if c.mode == "separable":
            for p in c.parts:
                prechecks.setdefault(p, []).append(c.id)
        if c.mode == "convention":
            conventions.append(c.id)
        if len({owner[p] for p in c.parts}) > 1:
            integration.append(c.id)
    return AuthorityPlan(
        groups=groups,
        assignment={a: ps for a, ps in assignment.items() if ps},
        idle_agents=[a for a in agents if not assignment[a]],
        prechecks=prechecks,
        conventions=conventions,
        integration_checks=integration,
    )
