"""Replay guarded trials. Diagnose frozen proposal sets and run the program controls."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from manyselves.runtime.cli_agents.decision import PromptAgent, guarded
from manyselves.runtime.cli_agents.decision_cli import CappedAgent
from manyselves.runtime.cli_agents.decision_jssp import frontier_score, load_instances, summary
from research.authority.jobshop.audit import (
    ORIGINAL,
    SHA,
    Meter,
    Replay,
    tabu_controls,
    write_rows,
)
from research.authority.jobshop.screen import Proposer, Screen
from scripts.cli_runtime.jobshop_agents import GUARDED_PREAMBLE

SOURCE = ORIGINAL.parent / "16-guarded"


def expected_hit(n, m, k):
    """Chance that a uniform k-subset includes at least one of m target labels."""
    if not 0 <= k <= n or not 0 <= m <= n:
        raise ValueError((n, m, k))
    return 1 - math.comb(n - m, k) / math.comb(n, k)


def guarded_records():
    def key(row):
        return int(row["round"]), row["instance"], row["condition"], int(row["rep"])

    records = defaultdict(list)
    for text in (SOURCE / "calls.jsonl").read_text().splitlines():
        call = json.loads(text)
        records[key(call)].append(call)
    with (SOURCE / "model.csv").open() as f:
        for row in csv.DictReader(f):
            yield row, records.pop(key(row))
    for (rnd, task, cond, rep), calls in sorted(records.items()):
        if (rnd, cond, rep) != (2, "guarded_agent", 0) or any(
            c["neighbourhood"] != "insert" for c in calls
        ):
            raise ValueError("unexpected unmatched decisions")
        yield dict(instance=task, neighbourhood="insert", condition=cond), calls


class EndOfPrefixError(Exception):
    pass


class CopyObservations:
    def __init__(self, agent, limit):
        self.limit = limit
        self.agent = agent
        self.states = []

    def decide(self, obs):
        if len(self.states) == self.limit:
            raise EndOfPrefixError
        decision = self.agent.decide(obs)
        self.states.append((obs, decision))
        return decision


def diagnose(inst, hood, obs, decision):
    """An independent, post hoc copy. Exhaustive queries cannot enter the actual run."""
    env = Meter(inst, neighbourhood=hood)
    state = obs.state
    t = env.timing(state)
    screen = Screen(inst, state, t)
    elapsed = 0
    for op in t.critical_path:
        if screen.head[op] != elapsed or screen.tail[op] + elapsed != t.makespan:
            raise ValueError("unexpected critical path")
        elapsed += screen.duration[op]
    feasible, bounds, successors = {}, {}, {}
    for action in obs.legal_actions:
        coords = screen.indices(action)
        child, verdict = env.simulate(state, action)
        successors[action] = child
        if screen.feasible(*coords) != verdict.feasible:
            raise ValueError("cycle classification failure")
        if verdict.feasible:
            feasible[action] = verdict.detail["makespan"]
            bounds[action] = screen.lower(*coords)
            if bounds[action] > feasible[action]:
                raise ValueError("path bound exceeds exact makespan")
    opt = min(feasible.values())
    targets = {a for a, v in feasible.items() if v == opt}
    n = len(successors)
    m, f = len(targets), len(feasible)
    supplied = decision.proposals or ((decision.action,) if decision.action else ())
    ordered = [a for a in dict.fromkeys(supplied) if a in successors]
    ordered = ordered[: min(obs.propose, obs.steps_left)]
    levels = sorted(Counter(bounds.values()).items())
    draws = min(len(ordered), f)
    base = dict(
        actions=n,
        feasible=f,
        distinct=len(set(successors.values())),
        distinct_feasible=len({successors[a] for a in feasible}),
        ties=m,
        supplied=len(supplied),
        usable=len(ordered),
        asked=obs.propose,
        left=obs.steps_left,
        probes=len(successors),
        strict=sum(v < feasible[a] for a, v in bounds.items()),
    )
    for k in range(1, len(ordered) + 1):
        rank = min(k, draws)
        selected = 0
        for value, count in levels:
            if selected + count >= rank:
                break
            selected += count
        # Random tie-breaking among equal lower bounds.
        if any(bounds[a] < value for a in targets):
            predicted = 1.0
        else:
            predicted = expected_hit(
                count, sum(bounds[a] == value for a in targets), rank - selected
            )
        yield dict(
            **base,
            k=k,
            model=int(bool(targets.intersection(ordered[:k]))),
            feasible_proposed=sum(a in feasible for a in ordered[:k]),
            uniform=expected_hit(n, m, k),
            cycle_free=expected_hit(f, m, rank),
            bound=predicted,
        )
    if not ordered:
        yield dict(
            **base, k=0, model=0, feasible_proposed=0, uniform=0.0, cycle_free=0.0, bound=0.0
        )


def replay(instances, out):
    results, sets, prefixes = [], [], []
    for row, records in guarded_records():
        inst = instances[row["instance"]]
        hood = row["neighbourhood"]
        env = Meter(inst, max_steps=10**6, neighbourhood=hood)
        play = Replay(records)
        trace = CopyObservations(
            PromptAgent(complete=play, preamble=GUARDED_PREAMBLE), len(records)
        )
        agent = CappedAgent(trace, max_calls=30)
        cond = row["condition"]
        cap = (
            150
            if hood == "insert"
            else {"guarded_agent": 100, "guarded_agent_k1": 30, "guarded_program": 1000}[cond]
        )
        key = dict(task=inst.name, hood=hood, condition=cond, budget=cap)
        try:
            result = guarded(
                env,
                agent,
                budget=cap,
                lead="program" if cond == "guarded_program" else "agent",
                k=1 if cond == "guarded_agent_k1" else 5,
                scan_empty=True,
            )
        except EndOfPrefixError:
            if "score" in row or play.used != len(records):
                raise ValueError("cannot reproduce a completed trial") from None
            for i, (obs, decision) in enumerate(trace.states, 1):
                for r in diagnose(inst, hood, obs, decision):
                    prefixes.append(dict(**key, call=i, **r))
            continue
        if "score" not in row:
            raise ValueError("unexpected completion of partial trial")
        final = summary(env, result.final_state)
        if play.used != len(records) or play.used != agent.used:
            raise ValueError("unused prompts")
        checks = dict(
            solver_calls=result.solver_calls,
            valid=final["valid"],
            makespan=final["makespan"],
            best_score=frontier_score(inst.target, env.best),
            score=final["score"],
            model_calls=agent.used,
            steps=result.maneuvers,
            invalid_actions=result.invalid_actions,
            overridden=result.overridden,
            solved=result.solved,
            agent_share=round(result.agent_share, 3),
        )
        for name, value in checks.items():
            if isinstance(value, float):
                equal = math.isclose(value, float(row[name]), abs_tol=1e-9, rel_tol=0)
            else:
                equal = str(value) == row[name]
            if not equal:
                raise ValueError((inst.name, cond, name, value, row[name]))
        logical, unique = result.solver_calls - 1, len(env._cache) - 1
        results.append(
            dict(
                **key,
                **checks,
                neighbours=logical,
                unique=unique,
                **tabu_controls(inst, logical, unique),
            )
        )
        for i, (obs, decision) in enumerate(trace.states, 1):
            for r in diagnose(inst, hood, obs, decision):
                sets.append(dict(**key, call=i, **r))
    write_rows(out / "partial_proposals.csv", prefixes)
    write_rows(out / "episodes.csv", results)
    write_rows(out / "proposals.csv", sets)
    print(
        "replay",
        len(results),
        sum(r["model_calls"] for r in results),
        "calls",
        len(sets),
        "prefixes",
        flush=True,
    )


def settings():
    for hood in ("swap", "insert"):
        variants = [(100, k, hand) for hand in [True, False] for k in (1, 3, 5)]
        variants.append((30, 1, True) if hood == "swap" else (150, 5, True))
        for budget, k, switch in variants:
            for policy in ("uniform", "feasible", "bound", "aware"):
                if policy == "feasible" and hood == "swap":
                    continue
                yield hood, budget, k, switch, policy


def run_one(inst, seed, hood, budget, k, switch, policy):
    env = Meter(inst, max_steps=10**6, neighbourhood=hood)
    proposer = Proposer(env, policy, seed)
    capped = CappedAgent(proposer, max_calls=30)
    start = time.process_time_ns()
    result = guarded(
        env,
        capped,
        budget=budget,
        scan_empty=True,
        lead="agent",
        patience=10 if switch else 10**6,
        turn=3,
        k=k,
        tenure=8,
        seed=seed,
    )
    cost = time.process_time_ns() - start
    final = summary(env, result.final_state)
    if not final["valid"] or final["makespan"] != env.best or result.solver_calls > budget:
        raise ValueError("retention or budget failure")
    return dict(
        task=inst.name,
        hood=hood,
        budget=budget,
        k=k,
        switch=int(switch),
        policy=policy,
        seed=seed,
        score=final["score"],
        makespan=final["makespan"],
        calls=capped.used,
        moves=result.maneuvers,
        scans=sum(s.by == "program" and s.valid for s in result.steps),
        logical=result.solver_calls - 1,
        unique=len(env._cache) - 1,
        **asdict(proposer.work),
        cpu_ns=cost,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--mode", choices=["all", "sweep", "replay"], default="all")
    a = p.parse_args()
    if hashlib.sha256(a.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("wrong input")
    instances = {i.name: i for i in load_instances(a.data) if i.n_jobs == i.n_machines == 10}
    if a.mode != "sweep":
        replay(instances, a.out)
    if a.mode != "replay":
        results, times = [], []
        for name in sorted(instances):
            for seed in range(5):
                for setting in settings():
                    r = run_one(instances[name], seed, *setting)
                    ns = r.pop("cpu_ns")
                    times.append(dict(id=len(results), cpu_ns=ns))
                    results.append(r)
            print("screen", name, len(results), flush=True)
        write_rows(a.out / "screen.csv", results)
        write_rows(a.out / "cpu.csv", times)


if __name__ == "__main__":
    main()
