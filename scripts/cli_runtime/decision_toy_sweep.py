"""Run every decision-authority policy on the coupled-valves toy environment.

This checks the policies' behaviour and accounting before real benchmarks and
models are attached. The stand-in agent is a scripted lookahead with an error
rate, so the numbers say nothing about real agents.

    python scripts/cli_runtime/decision_toy_sweep.py --seeds 60 --out toy.csv
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import defaultdict

from manyselves.runtime.cli_agents.decision import (
    agent_only,
    agent_with_ranking,
    bounded,
    cascade,
    fixed_handoff,
    program_only,
    progress_gated,
)
from manyselves.runtime.cli_agents.decision_toy import LookaheadAgent, make_instance


def conditions(budget: int):
    return {
        f"P(budget={budget})": lambda env, agent: program_only(env, budget=budget),
        "P(budget=400)": lambda env, agent: program_only(env, budget=400),
        "A1 agent_only": lambda env, agent: agent_only(env, agent),
        "A2 agent_with_ranking(k=4)": lambda env, agent: agent_with_ranking(env, agent, k=4),
        **{f"C cascade({h})": (lambda h: lambda env, agent: cascade(env, agent, budget=budget, handoff=h))(h)
           for h in ("restart", "resume", "evidence", "full")},
        "B bounded(k=3)": lambda env, agent: bounded(env, agent, k=3),
        "G progress_gated(patience=0)": lambda env, agent: progress_gated(env, agent, patience=0),
        "F fixed_handoff(k=2)": lambda env, agent: fixed_handoff(env, agent, k=2),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=60)
    parser.add_argument("--depth", type=int, default=5)
    parser.add_argument("--budget", type=int, default=50)
    parser.add_argument("--horizon", type=int, default=2)
    parser.add_argument("--error", type=float, nargs="+", default=[0.1, 0.3])
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    rows = []
    for error in args.error:
        for seed in range(args.seeds):
            for name, run in conditions(args.budget).items():
                env = make_instance(seed, depth=args.depth)
                agent = LookaheadAgent(env, horizon=args.horizon, error_rate=error, seed=seed)
                result = run(env, agent)
                rows.append({"error": error, "seed": seed, "condition": name, **result.row()})

    groups: dict[tuple[float, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["error"], row["condition"])].append(row)
    print("| 智能体错误率 | 方式 | 成功率 | 无效动作/题 | 操作步/题 | 求解调用/题 | 智能体调用/题 | 令牌/题 | 智能体决定占比 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for (error, name), group in groups.items():
        mean = lambda key: statistics.mean(r[key] for r in group)  # noqa: E731
        print(f"| {error} | {name} | {mean('solved'):.2f} | {mean('invalid_actions'):.2f} | {mean('maneuvers'):.1f} | "
              f"{mean('solver_calls'):.0f} | {mean('agent_calls'):.1f} | {mean('agent_tokens'):.0f} | {mean('agent_share'):.2f} |")

    if args.out:
        keys = sorted({k for r in rows for k in r}, key=lambda k: (k not in rows[0], k))
        with open(args.out, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
