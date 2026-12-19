"""Post hoc replay of realized batch sizes for the six 100-call guarded leads."""

import argparse
import hashlib
from dataclasses import replace
from pathlib import Path
from statistics import mean

from manyselves.runtime.cli_agents.decision import guarded
from manyselves.runtime.cli_agents.decision_cli import CappedAgent
from manyselves.runtime.cli_agents.decision_jssp import load_instances, summary
from research.authority.jobshop.audit import SHA, Meter, write_rows
from research.authority.jobshop.guard_report import group, read
from research.authority.jobshop.screen import Proposer


class Width:
    def __init__(self, agent, widths):
        self.agent = agent
        self.widths = widths
        self.actual = []

    def decide(self, obs):
        decision = self.agent.decide(replace(obs, propose=self.widths[len(self.actual)]))
        self.actual.append(min(obs.steps_left, len(decision.proposals)))
        return decision


def run(inst, seed, policy, widths):
    env = Meter(inst, max_steps=10**6)
    sized = Width(Proposer(env, policy, seed), widths)
    actor = CappedAgent(sized, len(widths))
    result = guarded(env, actor, budget=100, lead="agent", k=5, seed=None, scan_empty=True)
    final = summary(env, result.final_state)
    if not final["valid"] or env.best != final["makespan"]:
        raise ValueError("bad schedule")
    return dict(
        task=inst.name,
        seed=seed,
        policy=policy,
        limit=len(widths),
        calls=actor.used,
        proposals=sum(sized.actual),
        moves=result.maneuvers,
        scans=result.maneuvers - actor.used,
        logical=result.solver_calls - 1,
        unique=len(env._cache) - 1,
        score=final["score"],
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    if hashlib.sha256(a.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong input")
    prompts = [r for r in read("proposals.csv") if r["budget"] == "100" and r["k"] == "1"]
    instances = {i.name: i for i in load_instances(a.data)}
    rows = []
    for (task,), batch in group(prompts, "task").items():
        if [int(r["call"]) for r in batch] != list(range(1, len(batch) + 1)):
            raise ValueError("wrong call order")
        pattern = [int(r["usable"]) for r in batch]
        for seed in range(20):
            for policy in ["uniform", "bound", "aware"]:
                for name, widths in [("fixed", [5] * len(pattern)), ("record", pattern)]:
                    rows.append(dict(width=name, **run(instances[task], seed, policy, widths)))
    write_rows(a.out, rows)
    for key, batch in group(rows, "policy", "width").items():
        print(
            *key,
            *(
                round(mean(r[k] for r in batch), 3)
                for k in ("score", "calls", "proposals", "moves", "scans", "unique")
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
