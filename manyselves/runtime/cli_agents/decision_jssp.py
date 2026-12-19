"""Job-shop scheduling as a decision-authority environment.

The second benchmark for the decision-authority study. Instances are the classic
JSSP families that Frontier-Eng packages under ``benchmarks/JobShop`` (FT, LA,
ABZ, ORB, SWV, YN, TA), read from a JSON file given by path; nothing of that
repository is imported or run here.

A state is a complete schedule written as one processing order per machine. The
judge is deterministic: it rebuilds the disjunctive graph, rejects cycles and
computes the makespan as the longest path. An action swaps two adjacent
operations of one critical block (the N1 neighbourhood of van Laarhoven, Aarts
and Lenstra, 1992), which never creates a cycle, so every legal action is
feasible and the step budget measures decisions, not mistakes. The progress
signal is the makespan above the success threshold.

Scoring follows Frontier-Eng's JobShop evaluator: ``score = min(100, 100 *
target / makespan)``, with ``target`` the optimum when known and otherwise the
best known upper bound.
"""
from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from manyselves.runtime.cli_agents.decision import Verdict

Op = tuple[int, int]  # (job, operation index within the job)
Sequences = tuple[tuple[Op, ...], ...]  # one processing order per machine


@dataclass(frozen=True)
class Instance:
    name: str
    durations: tuple[tuple[int, ...], ...]
    machines: tuple[tuple[int, ...], ...]
    optimum: int | None = None
    upper_bound: int | None = None
    lower_bound: int | None = None

    @property
    def n_jobs(self) -> int:
        return len(self.durations)

    @property
    def n_machines(self) -> int:
        return 1 + max(m for row in self.machines for m in row)

    @property
    def target(self) -> int | None:
        return self.optimum if self.optimum is not None else self.upper_bound

    def ops(self) -> Iterable[Op]:
        for j, row in enumerate(self.durations):
            for k in range(len(row)):
                yield (j, k)


def load_instances(path: str | Path, names: Iterable[str] | None = None) -> list[Instance]:
    """Read instances from a ``benchmark_instances.json``-style file (name -> matrices + metadata)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    wanted = list(data) if names is None else list(names)
    out = []
    for name in wanted:
        raw = data[name]
        meta = raw.get("metadata") or {}
        out.append(Instance(
            name=raw.get("name", name),
            durations=tuple(tuple(int(x) for x in row) for row in raw["duration_matrix"]),
            machines=tuple(tuple(int(x) for x in row) for row in raw["machines_matrix"]),
            optimum=meta.get("optimum"), upper_bound=meta.get("upper_bound"), lower_bound=meta.get("lower_bound"),
        ))
    return out


def frontier_score(target: int | None, makespan: int | None) -> float | None:
    """Frontier-Eng's per-instance JobShop score."""
    if target is None or makespan is None or makespan <= 0:
        return None
    return min(100.0, 100.0 * target / makespan)


@dataclass(frozen=True)
class Timing:
    makespan: int
    start: dict[Op, int]
    critical_path: tuple[Op, ...]


def evaluate(instance: Instance, seqs: Sequences) -> Timing | None:
    """Longest-path timing of a schedule; ``None`` if the machine orders create a cycle."""
    succ: dict[Op, list[Op]] = {op: [] for op in instance.ops()}
    indeg: dict[Op, int] = dict.fromkeys(succ, 0)
    job_pred: dict[Op, Op] = {}
    mach_pred: dict[Op, Op] = {}
    for j, row in enumerate(instance.durations):
        for k in range(1, len(row)):
            succ[(j, k - 1)].append((j, k))
            indeg[(j, k)] += 1
            job_pred[(j, k)] = (j, k - 1)
    for seq in seqs:
        for a, b in zip(seq, seq[1:]):
            succ[a].append(b)
            indeg[b] += 1
            mach_pred[b] = a
    start = dict.fromkeys(succ, 0)
    queue = deque(op for op, d in indeg.items() if d == 0)
    done = 0
    while queue:
        op = queue.popleft()
        done += 1
        end = start[op] + instance.durations[op[0]][op[1]]
        for nxt in succ[op]:
            if end > start[nxt]:
                start[nxt] = end
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if done != len(succ):
        return None

    def end_of(op: Op) -> int:
        return start[op] + instance.durations[op[0]][op[1]]

    last = max(succ, key=lambda op: (end_of(op), -op[0], -op[1]))
    path = [last]
    while start[path[-1]] > 0:
        op = path[-1]
        # Prefer the machine predecessor so critical blocks stay long; either one is a valid critical arc.
        for pred in (mach_pred.get(op), job_pred.get(op)):
            if pred is not None and end_of(pred) == start[op]:
                path.append(pred)
                break
        else:  # pragma: no cover - a positive start always has a tight predecessor
            break
    return Timing(makespan=end_of(last), start=start, critical_path=tuple(reversed(path)))


def check_schedule(instance: Instance, seqs: Sequences) -> list[str]:
    """Problems with a schedule under Frontier-Eng's rules (empty list when valid)."""
    problems = []
    placed: dict[Op, int] = {}
    for m, seq in enumerate(seqs):
        for op in seq:
            if op in placed:
                problems.append(f"operation {op} appears twice")
            placed[op] = m
            j, k = op
            if instance.machines[j][k] != m:
                problems.append(f"operation {op} is on machine {m}, instance says {instance.machines[j][k]}")
    missing = set(instance.ops()) - set(placed)
    if missing:
        problems.append(f"{len(missing)} operations missing")
    if not problems and evaluate(instance, seqs) is None:
        problems.append("machine orders create a cycle")
    return problems


def giffler_thompson(instance: Instance) -> Sequences:
    """Active schedule by Giffler-Thompson with shortest-processing-time priority (ties: lower job)."""
    next_op = [0] * instance.n_jobs
    job_ready = [0] * instance.n_jobs
    mach_ready = [0] * instance.n_machines
    seqs: list[list[Op]] = [[] for _ in range(instance.n_machines)]
    remaining = sum(len(row) for row in instance.durations)
    while remaining:
        avail = []
        for j in range(instance.n_jobs):
            k = next_op[j]
            if k < len(instance.durations[j]):
                m, d = instance.machines[j][k], instance.durations[j][k]
                est = max(job_ready[j], mach_ready[m])
                avail.append((est + d, est, j, k, m, d))
        first = min(avail)
        ect, m_star = first[0], first[4]
        # Zero-duration operations can leave no strict conflict; the earliest-completing one then goes.
        conflict = [a for a in avail if a[4] == m_star and a[1] < ect] or [first]
        _ect, est, j, k, m, d = min(conflict, key=lambda a: (a[5], a[2]))
        seqs[m].append((j, k))
        job_ready[j] = mach_ready[m] = est + d
        next_op[j] += 1
        remaining -= 1
    return tuple(tuple(s) for s in seqs)


def _label(op: Op) -> str:
    return f"j{op[0]}o{op[1]}"


@dataclass
class JobShopEnv:
    """Improve a schedule by critical-block swaps until the makespan reaches the threshold.

    ``tolerance`` relaxes success to ``makespan <= target * (1 + tolerance)``; the
    Frontier-Eng score is reported in every verdict's detail either way.
    """

    instance: Instance
    max_steps: int = 100
    tolerance: float = 0.0
    initial: Sequences | None = None
    noise_floor: float = 0.0
    neighbourhood: str = "swap"  # "swap": N1 critical-block swaps; "insert": move a critical op anywhere on its machine
    evidence: bool = False  # describe() adds each critical operation's head and tail, computed by the program
    _cache: dict[Sequences, Timing | None] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if self.instance.target is None:
            raise ValueError(f"{self.instance.name} has neither optimum nor upper bound")
        if self.initial is None:
            self.initial = giffler_thompson(self.instance)

    @property
    def name(self) -> str:
        return f"jobshop/{self.instance.name}"

    @property
    def threshold(self) -> float:
        return self.instance.target * (1 + self.tolerance)

    def timing(self, seqs: Sequences) -> Timing | None:
        if seqs not in self._cache:
            self._cache[seqs] = evaluate(self.instance, seqs)
        return self._cache[seqs]

    def reset(self) -> Sequences:
        return self.initial

    def _pairs(self, seqs: Sequences) -> list[tuple[int, int]]:
        """(machine, position) of each adjacent pair inside a critical block, in path order."""
        timing = self.timing(seqs)
        if timing is None:
            return []
        position = {op: (m, i) for m, seq in enumerate(seqs) for i, op in enumerate(seq)}
        out = []
        for a, b in zip(timing.critical_path, timing.critical_path[1:]):
            ma, ia = position[a]
            mb, ib = position[b]
            if ma == mb and ib == ia + 1:
                out.append((ma, ia))
        return out

    def legal_actions(self, seqs: Sequences) -> list[str]:
        if self.neighbourhood == "insert":
            return self._insertions(seqs)
        return [f"m{m}:{_label(seqs[m][i])}<>{_label(seqs[m][i + 1])}" for m, i in self._pairs(seqs)]

    def _insertions(self, seqs: Sequences) -> list[str]:
        """Every move of a critical-path operation to another position on its machine.

        Written ``m3:j2o4@1->6`` (from index 1 to index 6 of machine 3's order). Unlike swaps
        inside critical blocks, many of these create a cycle, which the judge rejects.
        """
        timing = self.timing(seqs)
        if timing is None:
            return []
        position = {op: (m, i) for m, seq in enumerate(seqs) for i, op in enumerate(seq)}
        out = []
        for op in timing.critical_path:
            m, i = position[op]
            out += [f"m{m}:{_label(op)}@{i}->{p}" for p in range(len(seqs[m])) if p != i]
        return out

    def _apply_insert(self, seqs: Sequences, action: str) -> Sequences | None:
        try:
            mach, rest = action.split(":", 1)
            m = int(mach[1:])
            label, move = rest.split("@")
            i, p = (int(x) for x in move.split("->"))
        except ValueError:
            return None
        if not 0 <= m < len(seqs) or not (0 <= i < len(seqs[m]) and 0 <= p < len(seqs[m])):
            return None
        if _label(seqs[m][i]) != label:
            return None
        seq = list(seqs[m])
        seq.insert(p, seq.pop(i))
        return seqs[:m] + (tuple(seq),) + seqs[m + 1:]

    def apply(self, seqs: Sequences, action: str) -> Sequences | None:
        if "@" in action:
            return self._apply_insert(seqs, action)
        try:
            mach, pair = action.split(":", 1)
            m = int(mach[1:])
            left, right = pair.split("<>")
        except ValueError:
            return None
        if not 0 <= m < len(seqs):
            return None
        labels = [_label(op) for op in seqs[m]]
        for i in range(len(labels) - 1):
            if labels[i] == left and labels[i + 1] == right:
                seq = list(seqs[m])
                seq[i], seq[i + 1] = seq[i + 1], seq[i]
                return seqs[:m] + (tuple(seq),) + seqs[m + 1:]
        return None

    def inverse(self, action: str) -> str | None:
        """The move that undoes ``action`` (a swap in the other order, or the insertion back)."""
        if "@" in action:
            try:
                head, move = action.split("@")
                i, p = move.split("->")
            except ValueError:
                return None
            return f"{head}@{p}->{i}"
        try:
            mach, pair = action.split(":", 1)
            left, right = pair.split("<>")
        except ValueError:
            return None
        return f"{mach}:{right}<>{left}"

    def judge(self, seqs: Sequences) -> Verdict:
        timing = self.timing(seqs)
        if timing is None:
            return Verdict(False, float("inf"), feasible=False, detail={"error": "cycle"})
        c = timing.makespan
        return Verdict(
            solved=c <= self.threshold, distance=max(0.0, c - self.threshold),
            detail={"makespan": c, "score": frontier_score(self.instance.target, c)},
        )

    def simulate(self, seqs: Sequences, action: str) -> tuple[Sequences, Verdict]:
        child = self.apply(seqs, action)
        if child is None:
            return seqs, Verdict(False, float("inf"), feasible=False, detail={"error": "not applicable"})
        return child, self.judge(child)

    def describe(self, seqs: Sequences) -> str:
        timing = self.timing(seqs)
        if timing is None:
            return "invalid schedule (cycle)"
        blocks: list[list[Op]] = []
        machine_of = {op: m for m, seq in enumerate(seqs) for op in seq}
        for op in timing.critical_path:
            if blocks and machine_of[blocks[-1][-1]] == machine_of[op]:
                blocks[-1].append(op)
            else:
                blocks.append([op])
        path = " | ".join(f"m{machine_of[b[0]]}[" + " ".join(_label(op) for op in b) + "]" for b in blocks)
        orders = "; ".join(f"m{m}: " + " ".join(_label(op) for op in seq) for m, seq in enumerate(seqs))
        text = (f"makespan={timing.makespan} target={self.instance.target} "
                f"critical path by machine blocks: {path}. Machine orders: {orders}")
        if self.evidence:
            tails = self.tails(seqs)
            facts = ", ".join(
                f"{_label(op)} d={self.instance.durations[op[0]][op[1]]} head={timing.start[op]} tail={tails[op]}"
                for op in timing.critical_path
            )
            text += (". Computed for each critical operation (d = duration, head = earliest start, tail = longest "
                     f"time from its end to the end of the schedule): {facts}")
        return text

    def tails(self, seqs: Sequences) -> dict[Op, int]:
        """Longest path from each operation's end to the end of the schedule (0 for a last operation)."""
        succ: dict[Op, list[Op]] = {op: [] for op in self.instance.ops()}
        for j, row in enumerate(self.instance.durations):
            for k in range(len(row) - 1):
                succ[(j, k)].append((j, k + 1))
        for seq in seqs:
            for a, b in zip(seq, seq[1:]):
                succ[a].append(b)
        timing = self.timing(seqs)
        assert timing is not None
        tail: dict[Op, int] = {}
        for op in sorted(succ, key=lambda o: -timing.start[o]):
            tail[op] = max((self.instance.durations[n[0]][n[1]] + tail[n] for n in succ[op]), default=0)
        return tail


def summary(env: JobShopEnv, seqs: Sequences) -> dict[str, Any]:
    """Makespan and score of a final schedule, checked again from scratch."""
    problems = check_schedule(env.instance, seqs)
    timing = evaluate(env.instance, seqs) if not problems else None
    makespan = timing.makespan if timing else None
    return {
        "instance": env.instance.name, "valid": not problems, "makespan": makespan,
        "target": env.instance.target, "score": frontier_score(env.instance.target, makespan),
        "score_lb": frontier_score(env.instance.lower_bound, makespan),
    }


@dataclass
class TabuResult:
    best: Sequences
    makespan: int
    evaluations: int
    iterations: int


def tabu_search(env: JobShopEnv, *, budget: int, tenure: int = 8) -> TabuResult:
    """A plain tabu search over the same swaps, as the classical program reference.

    Each iteration evaluates every legal swap (one solver call each), moves to the best
    one whose reverse is not tabu (a tabu move is allowed if it beats the best so far;
    if all are tabu, the one whose ban ends first), and forbids undoing it for ``tenure`` iterations. It keeps the best schedule seen,
    unlike the step policies, which are judged on their final state.
    """
    state = env.reset()
    timing = env.timing(state)
    best, best_c = state, timing.makespan
    tabu: dict[tuple[Op, Op], int] = {}
    evaluations = iterations = 0
    while evaluations < budget and best_c > env.threshold:
        iterations += 1
        choice = fallback = None
        for m, i in env._pairs(state):
            if evaluations >= budget:
                break
            a, b = state[m][i], state[m][i + 1]
            seq = list(state[m])
            seq[i], seq[i + 1] = b, a
            child = state[:m] + (tuple(seq),) + state[m + 1:]
            evaluations += 1
            t = env.timing(child)
            if t is None:
                continue
            allowed = tabu.get((a, b), 0) < iterations or t.makespan < best_c
            key = (t.makespan, m, i)
            if allowed and (choice is None or key < choice[0]):
                choice = (key, child, (b, a))
            # When every swap is tabu, take the one whose ban ends first (the usual rule).
            old = (tabu.get((a, b), 0), key)
            if fallback is None or old < fallback[0]:
                fallback = (old, (key, child, (b, a)))
        if choice is None:
            if fallback is None:
                break
            choice = fallback[1]
        (c, _m, _i), state, undo = choice
        tabu[undo] = iterations + tenure
        if c < best_c:
            best, best_c = state, c
    return TabuResult(best, best_c, evaluations, iterations)
