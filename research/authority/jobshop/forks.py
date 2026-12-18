"""Counterfactual one-action replacements with a common program continuation."""

import argparse
from functools import lru_cache
from pathlib import Path

from manyselves.runtime.cli_agents.decision_jssp import JobShopEnv, frontier_score, tabu_search
from research.authority.jobshop.audit import episodes, path, write_rows


def fork_rows(env, result, report):
    inst = env.instance

    @lru_cache(maxsize=256)
    def continuations(child):
        best = {}
        for horizon in (0, 20, 100):
            follow = JobShopEnv(inst, max_steps=200, initial=child)
            best[horizon] = tabu_search(follow, budget=horizon).makespan
        return best

    # Keep the retrospective scan out of the historical episode's ledger.
    judge = JobShopEnv(inst)
    for i, state, step, actual in path(env, result):
        if step.by != "agent":
            continue
        current = judge.timing(state).makespan
        scores = {}
        for action in judge.legal_actions(state):
            child, verdict = judge.simulate(state, action)
            if verdict.feasible:
                scores[action] = verdict.detail["makespan"]
        best = min(scores, key=lambda a: (scores[a], a))
        greedy = judge.apply(state, best)
        a = continuations(actual)
        b = continuations(greedy)
        record = dict(
            task=inst.name,
            condition=report["condition"],
            step=i + 1,
            model=step.action,
            program=best,
            choices=len(scores),
            tied=scores[step.action] == scores[best],
            current=current,
            model_next=scores[step.action],
            program_next=scores[best],
        )
        for h in (0, 20, 100):
            m = frontier_score(inst.target, min(current, a[h]))
            p = frontier_score(inst.target, min(current, b[h]))
            record[f"model_{h}"] = m
            record[f"program_{h}"] = p
            record[f"diff_{h}"] = m - p
        yield record


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    audits = []
    interventions = []
    for env, result, report in episodes(args.data):
        audits.append(report)
        interventions.extend(fork_rows(env, result, report))
        print(report["task"], report["condition"], len(interventions), flush=True)
    write_rows(args.out / "audit.csv", audits)
    write_rows(args.out / "forks.csv", interventions)


if __name__ == "__main__":
    main()
