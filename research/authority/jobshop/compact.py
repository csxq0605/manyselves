"""Matched efficient DAG evaluation. No assumptions about positive processing times."""

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, Timing
from research.authority.jobshop.screen import Screen


class Layout:
    """Map operation IDs into contiguous parallel arrays once per episode."""

    def __init__(self, inst):
        self.ops = list(inst.ops())
        self.ids = {op: i for i, op in enumerate(self.ops)}
        self.duration = [inst.durations[j][k] for j, k in self.ops]
        if min(self.duration) < 0:
            raise ValueError("negative duration")
        self.job_before = [i - 1 if k else -1 for i, (_, k) in enumerate(self.ops)]
        self.job_after = [
            i + 1 if k + 1 < len(inst.durations[j]) else -1 for i, (j, k) in enumerate(self.ops)
        ]
        self.indegree = [int(j >= 0) for j in self.job_before]

    def timing(self, state):
        n = len(self.ops)
        degree = self.indegree.copy()
        previous, after = [-1] * n, [-1] * n
        for row in state:
            predecessor = -1
            for op in row:
                i = self.ids[op]
                if predecessor != -1:
                    after[predecessor] = i
                    previous[i] = predecessor
                    degree[i] += 1
                predecessor = i
        queue = [i for i, d in enumerate(degree) if not d]
        start = [0] * n
        cost, last = -1, -1
        for i in queue:
            end = start[i] + self.duration[i]
            if end > cost or (end == cost and i < last):
                cost, last = end, i
            for nxt in (self.job_after[i], after[i]):
                if nxt == -1:
                    continue
                if start[nxt] < end:
                    start[nxt] = end
                degree[nxt] -= 1
                if not degree[nxt]:
                    queue.append(nxt)
        if len(queue) != n:
            return None
        path = [self.ops[last]]
        while start[last] > 0:
            p = previous[last]
            if p == -1 or start[p] + self.duration[p] != start[last]:
                p = self.job_before[last]
            if p == -1 or start[p] + self.duration[p] != start[last]:
                raise ValueError("no tight predecessor")
            path.append(self.ops[p])
            last = p
        # Dict insertion order stores a valid topological order even with zero durations.
        return Timing(cost, {self.ops[j]: start[j] for j in queue}, tuple(reversed(path)))


class IndexedEnv(JobShopEnv):
    def __post_init__(self):
        super().__post_init__()
        self.layout = Layout(self.instance)

    def timing(self, seqs):
        if seqs not in self._cache:
            self._cache[seqs] = self.layout.timing(seqs)
        return self._cache[seqs]


class Static:
    """Data for graph bounds that do not depend on the schedule."""

    def __init__(self, layout):
        ops = layout.ops
        self.bit = {op: 1 << i for i, op in enumerate(ops)}
        self.duration = dict(zip(ops, layout.duration, strict=True))
        self.previous = {
            o: ops[i] if i >= 0 else None for o, i in zip(ops, layout.job_before, strict=True)
        }
        self.after = {
            o: ops[i] if i >= 0 else None for o, i in zip(ops, layout.job_after, strict=True)
        }
        self.prefix, self.suffix = {}, {}
        for op in ops:
            p = self.previous[op]
            self.prefix[op] = self.prefix[p] + self.duration[p] if p else 0
        for op in reversed(ops):
            q = self.after[op]
            self.suffix[op] = self.suffix[q] + self.duration[q] if q else 0

    def build(self, inst, state, timing):
        return Reused(self, state, timing)


class Reused(Screen):
    """Only for insertion actions and Layout-generated timings of the same instance."""

    def __init__(self, static, state, timing):
        self.state = state
        self.head = timing.start
        self.bit = static.bit
        self.duration = static.duration
        self.previous = static.previous
        self.after = static.after
        self.prefix = static.prefix
        self.suffix = static.suffix
        self.reachable = {}
        self.tail = {}
        machine_next = {a: b for seq in state for a, b in zip(seq, seq[1:], strict=False)}
        for op in reversed(timing.start):
            a, b = self.after[op], machine_next.get(op)
            self.reachable[op] = self.bit[op] | self.reachable.get(a, 0) | self.reachable.get(b, 0)
            self.tail[op] = self.duration[op] + max(self.tail.get(a, 0), self.tail.get(b, 0))

    def indices(self, action):
        if "@" not in action:
            raise ValueError("expected an insertion")
        return super().indices(action)
