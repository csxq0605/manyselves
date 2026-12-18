"""Reconstruct the published scheduling trial and match actual solver allowances."""

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from manyselves.runtime.cli_agents.decision import PromptAgent
from manyselves.runtime.cli_agents.decision_cli import CappedAgent
from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    frontier_score,
    load_instances,
    summary,
    tabu_search,
)
from scripts.cli_runtime.jobshop_agents import CONDITIONS, PREAMBLE

ORIGINAL = Path(__file__).resolve().parents[3] / "docs/design-1217/data/15-jobshop-pilot"
SHA = "17d12fcb317057188a00deab413b2b321b0ab2d9b2526ae8c9676e33b6b4d0a4"


def pilot():
    with (ORIGINAL / "pilot.csv").open() as f:
        rows = list(csv.DictReader(f))
    events = defaultdict(list)
    for line in (ORIGINAL / "calls.jsonl").read_text().splitlines():
        entry = json.loads(line)
        events[entry["instance"], entry["condition"], entry["rep"]].append(entry)
    for row in rows:
        yield row, events.pop((row["instance"], row["condition"], int(row["rep"])))
    if events:
        raise ValueError("decisions with no corresponding episode")


@dataclass
class Replay:
    records: list
    used: int = 0

    def __call__(self, prompt):
        rec = self.records[self.used]
        self.used += 1
        if rec["call"] != self.used or len(prompt) != rec["prompt_chars"]:
            raise ValueError(
                f"prompt length or order mismatch {rec['instance']} {rec['condition']} {self.used}"
            )
        return rec["reply"], 0


class HitLimitError(Exception):
    pass


class Meter(JobShopEnv):
    """Count unique schedule evaluations, including the shared starting point."""

    limit = None

    def timing(self, state):
        if self.limit is not None and len(self._cache) >= self.limit and state not in self._cache:
            raise HitLimitError
        return super().timing(state)

    @property
    def best(self):
        return min(t.makespan for t in self._cache.values() if t is not None)

    def at_best(self):
        return next(i for i, t in enumerate(self._cache.values()) if t and t.makespan == self.best)


def tabu_controls(inst, logical, unique):
    """Original tabu incumbent vs. best evaluated, and evaluation-cache matched result."""
    env = Meter(inst, max_steps=200)
    run = tabu_search(env, budget=logical)
    capped = Meter(inst, max_steps=200)
    capped.limit = unique + 1
    try:
        # Each iteration makes at least one logical request; a repeated state
        # cycle can cost time without new evaluations. Bound both resources.
        tabu_search(capped, budget=logical)
    except HitLimitError:
        pass
    only = Meter(inst, max_steps=200)
    only.limit = unique + 1
    try:
        # This secondary comparison relaxes logical requests. Stop at the
        # original sweep's largest ceiling if the path cycles indefinitely.
        tabu_search(only, budget=10000)
    except HitLimitError:
        pass
    return {
        "tabu_cache": frontier_score(inst.target, only.best),
        "tabu_cache_unique": len(only._cache) - 1,
        "tabu_logical": frontier_score(inst.target, run.makespan),
        "tabu_seen": frontier_score(inst.target, env.best),
        "tabu_evaluations": run.evaluations,
        "tabu_unique": len(env._cache) - 1,
        "tabu_dual": frontier_score(inst.target, capped.best),
        "tabu_dual_unique": len(capped._cache) - 1,
    }


def path(env, result):
    current = env.reset()
    for index, step in enumerate(result.steps):
        if not step.valid:
            raise ValueError("pilot claimed every committed step was valid")
        child = env.apply(current, step.action)
        if child is None:
            raise ValueError("illegal historical move")
        yield index, current, step, child
        current = child
    if current != result.final_state:
        raise ValueError("path does not reproduce final state")


def reconstruct(inst, row, records):
    replay = Replay(records)
    env = Meter(inst, max_steps=200)
    agent = CappedAgent(PromptAgent(complete=replay, preamble=PREAMBLE), max_calls=30)
    result = CONDITIONS[row["condition"]](env, agent, 1000)
    final = summary(env, result.final_state)
    states = [env.reset()] + [child for _, _, _, child in path(env, result)]
    committed = min(env.timing(s).makespan for s in states)
    computed = dict(
        valid=final["valid"],
        makespan=final["makespan"],
        target=final["target"],
        score=final["score"],
        best_score=frontier_score(inst.target, committed),
        solved=result.solved,
        model_calls=agent.used,
        solver_calls=result.solver_calls,
        steps=result.maneuvers,
        invalid_actions=result.invalid_actions,
        overridden=result.overridden,
        agent_share=round(result.agent_share, 3),
    )
    if replay.used != len(records) or agent.used != replay.used:
        raise ValueError("unused or uncharged replies")
    for key, actual in computed.items():
        if isinstance(actual, float):
            match = math.isclose(actual, float(row[key]), abs_tol=1e-10, rel_tol=0)
        else:
            match = str(actual) == row[key]
        if not match:
            raise ValueError(f"{inst.name} {row['condition']} {key}: {actual} vs {row[key]}")
    unique = len(env._cache) - 1
    logical = result.solver_calls - 1
    report = dict(
        task=inst.name,
        condition=row["condition"],
        calls=agent.used,
        prompt_chars=sum(r["prompt_chars"] for r in records),
        actions=len(result.steps),
        model_steps=sum(s.by == "agent" for s in result.steps),
        revisits=len(states) - len(set(states)),
        reversals=sum(a == b for a, b in zip(states, states[2:], strict=False)),
        final=final["score"],
        committed=computed["best_score"],
        seen=frontier_score(inst.target, env.best),
        logical=logical,
        unique=unique,
        best_at_unique=env.at_best(),
        **tabu_controls(inst, logical, unique),
    )
    return env, result, report


def write_rows(dest, rows):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def episodes(data):
    if hashlib.sha256(data.read_bytes()).hexdigest() != SHA:
        raise ValueError("unexpected JobShop data revision")
    trials = list(pilot())
    instances = {
        i.name: i for i in load_instances(data, sorted({r["instance"] for r, _ in trials}))
    }
    for row, replies in trials:
        yield reconstruct(instances[row["instance"]], row, replies)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    write_rows(args.out, [report for _, _, report in episodes(args.data)])
