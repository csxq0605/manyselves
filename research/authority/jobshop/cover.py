"""Ablate handover on matched historical prefixes and compare executable proposers."""

import argparse
import csv
import hashlib
import json
import math
import random
import re
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from statistics import mean

from manyselves.runtime.cli_agents.decision import AgentDecision, PromptAgent, guarded
from manyselves.runtime.cli_agents.decision_cli import CappedAgent, RandomAgent
from manyselves.runtime.cli_agents.decision_jssp import Instance, evaluate, load_instances, summary
from research.authority.jobshop.audit import ORIGINAL, SHA, Meter, Replay, tabu_controls, write_rows
from research.authority.jobshop.guard import CopyObservations
from research.authority.jobshop.guard_report import group
from research.authority.jobshop.screen import Proposer, Screen, Work, bans
from scripts.cli_runtime.jobshop_agents import GUARDED_PREAMBLE

SOURCE = ORIGINAL.parent / "19-cover"
CONDITIONS = {"coverage": (10, 0.25), "always": (10**6, None), "stall": (10, None)}


def records():
    def key(row):
        return row["split"], row["prompt"], row["instance"], row["condition"], int(row["rep"])

    calls = defaultdict(list)
    for s in (SOURCE / "calls.jsonl").read_text().splitlines():
        r = json.loads(s)
        calls[key(r)].append(r)
    with (SOURCE / "model.csv").open() as f:
        for row in csv.DictReader(f):
            yield row, calls.pop(key(row))
    if calls:
        raise ValueError("unpaired reply")


def parse_description(text):
    """Use only rendered information. No job lengths or weights from a dataset."""

    def ops(s):
        return tuple((int(a), int(b)) for a, b in re.findall(r"j(\d+)o(\d+)", s))

    cost = int(text.split(" ", 1)[0].removeprefix("makespan="))
    _, body = text.split("critical path by machine blocks: ")
    before, after = body.split(". Machine orders: ")
    critical = ops(before)
    machine_text, _, details = after.partition(". Computed")
    order = tuple(ops(m) for m in machine_text.split("; "))
    facts = {(int(a), int(b)): int(d) for a, b, d in re.findall(r"j(\d+)o(\d+) d=(\d+)", details)}
    return cost, critical, order, facts


class Visible:
    def __init__(self, policy, seed):
        self.rng = random.Random(seed)
        self.policy = policy
        self.work = Work()
        self.history = []
        self.durations = {}

    def estimate(self, cost, path, order, facts):
        if not self.history:
            self.durations = {
                op: 1 if self.policy == "unit" else cost / len(path) for row in order for op in row
            }
        self.history.append((cost, path))
        if self.policy == "estimate":
            for _ in range(2):
                for total, ops in self.history:
                    change = (total - sum(self.durations[o] for o in ops)) / len(ops)
                    for o in ops:
                        self.durations[o] = max(1.0, self.durations[o] + change)
        elif self.policy == "evidence":
            if set(facts) != set(path):
                raise ValueError("not all evidence printed")
            self.durations.update(facts)
        elif self.policy != "unit":
            raise ValueError(self.policy)
        machine = {o: m for m, seq in enumerate(order) for o in seq}
        jobs = sorted({j for j, _ in machine})
        by_job = [sorted(o for o in machine if o[0] == j) for j in jobs]
        return Instance(
            "visible",
            tuple(tuple(self.durations[o] for o in job) for job in by_job),
            tuple(tuple(machine[o] for o in job) for job in by_job),
        )

    def decide(self, obs):
        cost, path, order, facts = parse_description(obs.state_text)
        inst = self.estimate(cost, path, order, facts)
        screen = Screen(inst, order, evaluate(inst, order))
        actions = list(obs.legal_actions)
        self.rng.shuffle(actions)
        self.work.passes += 1
        self.work.inspected += len(actions)
        values = {}
        taboo = bans(obs)
        for a in actions:
            m, i, p = screen.indices(a)
            if screen.feasible(m, i, p):
                self.work.bounded += 1
                self.work.affected += abs(p - i) + 1
                values[a] = (a in taboo, screen.lower(m, i, p))
        selected = tuple(sorted(values, key=values.get)[: obs.propose])
        return AgentDecision(selected[0] if selected else None, proposals=selected)


def episode(env, agent, name, seed=None):
    patience, share = CONDITIONS[name]
    return guarded(
        env,
        CappedAgent(agent, 30),
        budget=100,
        k=3,
        lead="agent",
        patience=patience,
        turn=3,
        tenure=8,
        seed=seed,
        scan_share=share,
    )


def replay(inst, row, calls, control, reference=None):
    env = Meter(inst, max_steps=10**6, neighbourhood="insert", evidence=row["prompt"] == "evidence")
    play = Replay(calls)
    captured = CopyObservations(PromptAgent(complete=play, preamble=GUARDED_PREAMBLE), len(calls))
    result = episode(env, captured, control)
    final = summary(env, result.final_state)
    if not final["valid"] or env.best != final["makespan"]:
        raise ValueError("invalid result or loss of incumbent")
    if reference is None:
        expected = dict(
            model_calls=play.used,
            solver_calls=result.solver_calls,
            steps=result.maneuvers,
            invalid_actions=result.invalid_actions,
            overridden=result.overridden,
            makespan=env.best,
            target=inst.target,
            score=final["score"],
            best_score=final["score"],
            agent_share=round(result.agent_share, 3),
        )
        for k, x in expected.items():
            if not math.isclose(float(row[k]), x, rel_tol=0, abs_tol=1e-9):
                raise ValueError((k, row[k], x))
        if play.used != len(calls):
            raise ValueError("unused historical records")
    else:
        prior, trace = reference
        if captured.states != trace[: play.used]:
            raise ValueError("counterfactual requires an unobserved decision")
        if control == "always" and (
            result.steps != prior.steps
            or len(trace) != play.used
            or result.final_state != prior.final_state
        ):
            raise ValueError("fixed allocation differs")
    stats = dict(
        task=inst.name,
        split=row["split"],
        prompt=row["prompt"],
        control=control,
        score=final["score"],
        calls=play.used,
        logical=result.solver_calls - 1,
        unique=len(env._cache) - 1,
        steps=result.maneuvers,
        program_moves=sum(s.by == "program" and s.valid for s in result.steps),
        min_actions=min(len(s.legal_actions) for s, d in captured.states),
        prompt_chars=sum(r["prompt_chars"] for r in calls[: play.used]),
        skipped=result.settings["scans_skipped"],
        **tabu_controls(inst, result.solver_calls - 1, len(env._cache) - 1),
    )
    return (result, captured.states), stats


def programs(inst, split, policy, seed, random_scores):
    env = Meter(inst, max_steps=10**6, neighbourhood="insert", evidence=policy == "evidence")
    if policy == "sample":
        agent = RandomAgent(seed)
    elif policy in ("unit", "estimate", "evidence"):
        agent = Visible(policy, seed)
    else:
        agent = Proposer(env, policy, seed)
    result = episode(env, agent, "coverage")
    final = summary(env, result.final_state)
    if not final["valid"] or env.best != final["makespan"]:
        raise ValueError("incumbent not preserved")
    if policy == "sample":
        check = Meter(inst, max_steps=10**6, neighbourhood="insert")
        run = episode(check, RandomAgent(seed), "coverage", seed=seed)
        if (
            check.best != random_scores[inst.name, seed]
            or check.timing(run.final_state).makespan != check.best
        ):
            raise ValueError("upstream random score cannot be reproduced")
    return dict(
        task=inst.name,
        split=split,
        policy=policy,
        seed=seed,
        score=final["score"],
        steps=result.maneuvers,
        calls=result.agent_calls,
        logical=result.solver_calls - 1,
        unique=len(env._cache) - 1,
        skipped=result.settings["scans_skipped"],
        **asdict(getattr(agent, "work", Work())),
    )


def run(data, dest):
    if hashlib.sha256(data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong input")
    instances = {i.name: i for i in load_instances(data)}
    results = []
    splits = {}
    for row, calls in records():
        inst = instances[row["instance"]]
        splits[inst.name] = row["split"]
        actual, entry = replay(inst, row, calls, "coverage")
        results.append(entry)
        for control in ("always", "stall"):
            ref, entry = replay(inst, row, calls, control, actual)
            results.append(entry)
    write_rows(dest / "history.csv", results)
    for key, rs in group(results, "split", "prompt", "control").items():
        print(
            "history",
            *key,
            min(r["min_actions"] for r in rs),
            *[
                round(mean(r[k] for r in rs), 3)
                for k in ("score", "calls", "program_moves", "skipped", "tabu_logical")
            ],
            sum(r["calls"] < 30 for r in rs),
            flush=True,
        )
    random_scores = {}
    for file in ("stub_dev.csv", "stub_heldout.csv"):
        with (SOURCE / file).open() as f:
            for stub in csv.DictReader(f):
                if stub["condition"] == "agent-random+cover":
                    random_scores[stub["instance"], int(stub["seed"])] = int(stub["makespan"])
    controls = []
    for task, split in splits.items():
        for policy in ("sample", "feasible", "unit", "estimate", "evidence", "bound", "aware"):
            if policy == "evidence" and split != "dev":
                continue
            for seed in range(5):
                controls.append(programs(instances[task], split, policy, seed, random_scores))
        print("processed", task, len(controls), flush=True)
    write_rows(dest / "program.csv", controls)
    for key, rs in group(controls, "split", "policy").items():
        print(
            *key,
            *(
                round(mean(r[k] for r in rs), 3)
                for k in ("score", "calls", "steps", "skipped", "bounded", "unique")
            ),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    run(args.data, args.dest)
