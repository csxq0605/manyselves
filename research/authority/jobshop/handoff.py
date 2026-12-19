"""One-way switches. Never recycle a model reply after the first divergent state."""

import argparse
import hashlib
from pathlib import Path
from statistics import mean

from manyselves.runtime.cli_agents.decision import guarded
from manyselves.runtime.cli_agents.decision_cli import CappedAgent
from manyselves.runtime.cli_agents.decision_jssp import load_instances, summary
from research.authority.jobshop.audit import SHA, Meter, write_rows
from research.authority.jobshop.cover import Visible, records, replay
from research.authority.jobshop.guard_report import group
from research.authority.jobshop.screen import Proposer

FIXED = (0, 3, 6, 10, 15, 20, 25, 30)
STALLS = (3, 6)


class OneWay:
    def __init__(self, agent, trace, horizon, stall):
        self.trace = trace
        self.horizon = horizon
        self.stall = stall
        self.calls = self.trips = self.unchanged = 0
        self.delegate = agent
        self.best = float("inf")
        self.closed = False

    def decide(self, obs):
        self.trips += 1
        if not self.closed:
            current = float(obs.notes[0].split("distance=")[1])
            if current < self.best:
                self.best = current
                self.unchanged = 0
            else:
                self.unchanged += 1
            if self.calls == self.horizon or self.unchanged >= self.stall:
                self.closed = True
        if self.closed:
            return self.delegate.decide(obs)
        expected, choice = self.trace[self.calls]
        if expected.render() != obs.render() or expected.state != obs.state:
            raise ValueError("model reply outside its observed prefix")
        self.calls += 1
        return choice


def switches(inst, split, trace, original):
    for policy in ("unit", "aware"):
        for cap in (30, 100):
            for seed in range(5):
                seen = {}
                for h, s in [(k, 1000) for k in FIXED] + [(30, k) for k in STALLS]:
                    env = Meter(inst, max_steps=10**6, neighbourhood="insert")
                    proposer = (
                        Visible(policy, seed) if policy == "unit" else Proposer(env, policy, seed)
                    )
                    combined = OneWay(proposer, trace, h, s)
                    result = guarded(
                        env,
                        CappedAgent(combined, cap),
                        budget=100,
                        lead="agent",
                        k=3,
                        scan_share=0.25,
                        patience=10,
                        turn=3,
                        tenure=8,
                    )
                    final = summary(env, result.final_state)
                    if (
                        env.best != final["makespan"]
                        or not final["valid"]
                        or result.solver_calls > 100
                    ):
                        raise ValueError("retention, validity or budget failure")
                    if cap == 30 and combined.calls == 30 and result.steps != original.steps:
                        raise ValueError("model endpoint changed")
                    if combined.calls in seen and result.steps != seen[combined.calls]:
                        raise ValueError("fixed switch and adaptive switch at same time differ")
                    seen[combined.calls] = result.steps
                    yield dict(
                        task=inst.name,
                        split=split,
                        policy=policy,
                        cap=cap,
                        seed=seed,
                        rule=f"stall{s}" if s < 1000 else f"h{h}",
                        calls=combined.calls,
                        program_batches=combined.trips - combined.calls,
                        steps=result.maneuvers,
                        score=final["score"],
                        makespan=env.best,
                        logical=result.solver_calls - 1,
                        unique=len(env._cache) - 1,
                        bounds=proposer.work.bounded,
                    )


def summarize(rows):
    for (split, policy, cap), rs in group(rows, "split", "policy", "cap").items():
        controls = group(rs, "rule")
        points = {i: mean(r["score"] for r in controls[(f"h{i}",)]) for i in FIXED}
        print(split, policy, cap, "fixed", *[round(v, 3) for v in points.values()])
        for s in STALLS:
            sub = controls[(f"stall{s}",)]
            x = mean(r["calls"] for r in sub)
            lo = max(i for i in FIXED if i <= x)
            hi = min(i for i in FIXED if i >= x)
            matched = points[lo] + (points[hi] - points[lo]) * (x - lo) / max(1, hi - lo)
            y = mean(r["score"] for r in sub)
            print("stall", s, *[round(v, 3) for v in [x, y, matched, y - matched]])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    if hashlib.sha256(a.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong input")
    instances = {i.name: i for i in load_instances(a.data)}
    rows = []
    for row, calls in records():
        if row["prompt"] != "state":
            continue
        inst = instances[row["instance"]]
        (original, trace), _ = replay(inst, row, calls, "coverage")
        rows.extend(switches(inst, row["split"], trace, original))
        print(inst.name, len(rows), flush=True)
    write_rows(a.out, rows)
    summarize(rows)


if __name__ == "__main__":
    main()
