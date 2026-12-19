"""Paired comparisons of exact submission under matched logical budgets."""

import argparse
import hashlib
import random
from dataclasses import asdict
from pathlib import Path
from time import process_time_ns

from manyselves.runtime.cli_agents.decision import GUARD_NOTE_MOVES, Observation, StepRecord
from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, load_instances
from research.authority.jobshop.audit import SHA, write_rows
from research.authority.jobshop.cover import records, replay
from research.authority.jobshop.selection import METHODS, Work, choose


def batch(env, state, actions, tabu, it, best, method, work):
    start = process_time_ns()
    selected = choose(env, state, actions, tabu, it, best, method, work)
    cpu = process_time_ns() - start
    return selected, cpu


def episode(inst, row, trace, original, method, *, create=JobShopEnv, measure=batch):
    """Specialize to the 19-cover paths where coverage always suppresses handover."""
    env = create(inst, neighbourhood="insert", evidence=row["prompt"] == "evidence")
    work = Work()
    state = retained = env.reset()
    incumbent = env.judge(state).distance
    tabu, moves, steps = {}, [], []
    remaining, cpu_ns = 99, 0
    if len(trace) != 30:
        raise ValueError("expected the recorded model prefixes")
    for it in range(1, len(trace) + 2):
        legal = tuple(env.legal_actions(state))
        if it <= len(trace):
            obs, decision = trace[it - 1]
            if decision.stop or len(legal) <= remaining * 0.25:
                raise ValueError("unsupported history")
            forbidden = ", ".join(a for a, t in tabu.items() if t >= it) or "none"
            recent = " > ".join(moves[-GUARD_NOTE_MOVES:]) or "none"
            current = Observation(
                task=env.name,
                state_text=env.describe(state),
                verdict=env.judge(state),
                steps_left=remaining,
                legal_actions=legal,
                propose=3,
                state=state,
                notes=(
                    f"Incumbent (best verified so far, kept by the runtime): distance={incumbent:g}",
                    f"Forbidden for now (tabu, undo recent moves): {forbidden}",
                    f"Recent moves: {recent}",
                    f"Solver checks left: {remaining} (each proposal you make uses one).",
                ),
            )
            if current != obs or current.state != obs.state or current.render() != obs.render():
                raise ValueError("changed model input")
            raw = decision.proposals or ((decision.action,) if decision.action else ())
            actions = [a for a in dict.fromkeys(raw) if a in legal][: min(3, remaining)]
            by = "agent"
            if not actions:
                steps.append(StepRecord(str(decision.action), by, False, current.verdict.distance))
        else:
            if not remaining:
                break
            if len(legal) < remaining:
                raise ValueError("expected a single final program scan")
            actions = legal[:remaining]
            by = "program"
        selected, cpu = measure(env, state, actions, tabu, it, incumbent, method, work)
        cpu_ns += cpu
        remaining -= len(actions)
        if selected is not None:
            choice = actions[selected.position]
            state = env.apply(state, choice)
            if state not in env._cache or env.timing(state).makespan != selected.cost:
                raise ValueError("missing exact result")
            verdict = env.judge(state)
            steps.append(StepRecord(choice, by, True, verdict.distance))
            moves.append(choice)
            tabu[env.inverse(choice)] = it + 8
            if verdict.distance < incumbent:
                incumbent, retained = verdict.distance, state
    if (
        steps != original.steps
        or retained != original.final_state
        or original.solver_calls != 1 + work.slots
        or len(env._cache) != work.timings + 1
        or remaining != 0
    ):
        raise ValueError("sequence, cache, delivery or ledger changed")
    return dict(
        task=inst.name,
        split=row["split"],
        prompt=row["prompt"],
        method=method,
        score=row["score"],
        makespan=env.timing(retained).makespan,
        moves=len(moves),
        **asdict(work),
        cpu_ns=cpu_ns,
    )


def trials(inst, seed, width, method, *, create=JobShopEnv, measure=batch):
    env = create(inst, neighbourhood="insert")
    start = env.reset()
    best = env.judge(start).distance
    actions = env.legal_actions(start)
    random.Random(seed).shuffle(actions)
    if width:
        actions = actions[:width]
    work = Work()
    selected, cpu = measure(env, start, actions, {}, 1, best, method, work)
    return dict(
        task=inst.name,
        width=width or "all",
        seed=seed,
        method=method,
        position=selected.position if selected else -1,
        makespan=selected.cost if selected else -1,
        **asdict(work),
        cpu_ns=cpu,
    )


def rotate(i):
    k = i % len(METHODS)
    return METHODS[k:] + METHODS[:k]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--repeats", type=int, default=3)
    args = p.parse_args()
    if hashlib.sha256(args.data.read_bytes()).hexdigest() != SHA:
        raise ValueError("expected pinned input")
    instances = {i.name: i for i in load_instances(args.data)}
    episodes, scans, names = [], [], {}
    for index, (row, calls) in enumerate(records()):
        inst = instances[row["instance"]]
        names[inst.name] = row["split"]
        (original, trace), _ = replay(inst, row, calls, "coverage")
        for rep in range(args.repeats):
            for method in rotate(rep + index):
                episodes.append(dict(rep=rep, **episode(inst, row, trace, original, method)))
        print("episode", inst.name, len(episodes), flush=True)
    write_rows(args.dest / "sequence.csv", episodes)
    for index, (name, split) in enumerate(names.items()):
        for width in (1, 3, 10, 30, 0):
            for seed in range(5):
                values = []
                for method in rotate(seed + index):
                    row = trials(instances[name], seed, width, method)
                    values.append((row["position"], row["makespan"]))
                    scans.append(dict(split=split, **row))
                if len(set(values)) != 1:
                    raise ValueError("changed selected action or cost")
        print("width", name, len(scans), flush=True)
    write_rows(args.dest / "scans.csv", scans)


if __name__ == "__main__":
    main()
