"""Current-state deductions for a strong, executable proposal baseline.

No call to evaluate/simulate a *child* is permitted in a proposer. A reachability
pass can determine the feasibility of a one-machine insertion. Conservative path
bounds then order candidates. Neither pass is counted as free in the diagnostics.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

from manyselves.runtime.cli_agents.decision import AgentDecision
from research.authority.jobshop.partial import reverse_order


def operations(seq, i, p):
    """Changed interval in the new machine order."""
    if p < i:
        return (seq[i],) + seq[p:i]
    return seq[i + 1 : p + 1] + (seq[i],)


class Screen:
    """An index on the incumbent DAG. All processing times must be nonnegative."""

    def __init__(self, inst, state, timing):
        self.state = state
        self.positions = {op: (m, i) for m, seq in enumerate(state) for i, op in enumerate(seq)}
        self.bit = {op: 1 << i for i, op in enumerate(self.positions)}
        self.reachable = {}
        self.duration = {}
        self.previous = {}
        self.after = {}
        self.prefix = {}
        self.suffix = {}
        self.head = timing.start
        self.tail = {}
        for j, row in enumerate(inst.durations):
            elapsed, total = 0, sum(row)
            for k, duration in enumerate(row):
                if duration < 0:
                    raise ValueError("expected nonnegative durations")
                op = (j, k)
                self.duration[op] = duration
                self.previous[op] = (j, k - 1) if k else None
                self.after[op] = (j, k + 1) if k + 1 < len(row) else None
                self.prefix[op] = elapsed
                elapsed += duration
                self.suffix[op] = total - elapsed
        machine_next = {a: b for seq in state for a, b in zip(seq, seq[1:], strict=False)}
        for op in reverse_order(inst, machine_next, timing):
            u, v = self.after[op], machine_next.get(op)
            self.reachable[op] = self.bit[op] | self.reachable.get(u, 0) | self.reachable.get(v, 0)
            self.tail[op] = self.duration[op] + max(self.tail.get(u, 0), self.tail.get(v, 0))

    def reaches(self, a, b):
        """Reflexive transitive closure. None is outside the graph."""
        return bool(self.reachable.get(a, 0) & self.bit.get(b, 0))

    def feasible(self, m, i, p):
        seq = self.state[m]
        if i == p:
            raise ValueError("no-op")
        if p < i:
            return not self.reaches(seq[p], self.previous[seq[i]])
        return not self.reaches(self.after[seq[i]], seq[p])

    def finish(self, op):
        return self.head[op] + self.duration[op]

    def lower(self, m, i, p):
        """A valid path lower bound for a feasible insertion, including an adjacent swap."""
        seq = self.state[m]
        lo, hi = sorted((i, p))
        first, last = seq[lo], seq[hi]
        end = self.finish(seq[lo - 1]) if lo else 0
        lb = 0
        for op in operations(seq, i, p):
            before, after = self.previous[op], self.after[op]
            # A job-only path remains valid even when the old longest path may break.
            head = (
                self.finish(before)
                if before and not self.reaches(first, before)
                else self.prefix[op]
            )
            tail = self.tail[after] if after and not self.reaches(after, last) else self.suffix[op]
            end = max(end, head) + self.duration[op]
            lb = max(lb, end + tail)
        if hi + 1 < len(seq):
            lb = max(lb, end + self.tail[seq[hi + 1]])
        return lb

    def indices(self, action):
        """Only the environment's already-enumerated action strings are accepted."""
        if "@" in action:
            m, _, _, i, p = map(int, re.findall(r"\d+", action))
        else:
            m, j, k, _, _ = map(int, re.findall(r"\d+", action))
            i = self.positions[j, k][1]
            p = i + 1
        return m, i, p


def bans(observation):
    (line,) = (s for s in observation.notes if s.startswith("Forbidden for now"))
    return set(line.split(": ", 1)[1].split(", "))


@dataclass
class Work:
    passes: int = 0
    inspected: int = 0
    bounded: int = 0
    affected: int = 0


class Proposer:
    def __init__(self, env, policy, seed):
        self.env = env
        self.policy = policy
        self.rng = random.Random(seed)
        self.work = Work()

    def order(self, observation):
        actions = list(observation.legal_actions)
        self.rng.shuffle(actions)
        if self.policy == "uniform":
            return actions
        state = observation.state
        screen = Screen(self.env.instance, state, self.env.timing(state))
        self.work.passes += 1
        self.work.inspected += len(actions)
        candidates = {}
        for action in actions:
            m, i, p = screen.indices(action)
            if screen.feasible(m, i, p):
                candidates[action] = (m, i, p)
        if self.policy == "feasible":
            return list(candidates)
        if self.policy not in ("bound", "aware"):
            raise ValueError(self.policy)
        avoid = bans(observation) if self.policy == "aware" else set()
        self.work.bounded += len(candidates)
        self.work.affected += sum(abs(p - i) + 1 for m, i, p in candidates.values())
        return sorted(candidates, key=lambda a: (a in avoid, screen.lower(*candidates[a])))

    def decide(self, observation):
        actions = tuple(self.order(observation)[: observation.propose])
        return AgentDecision(actions[0] if actions else None, proposals=actions)
