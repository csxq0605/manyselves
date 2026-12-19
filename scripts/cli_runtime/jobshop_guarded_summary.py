"""Tables of document 16 (the ``guarded`` policy) from the files in data/16-guarded/.

Also compares each pilot episode of document 15 with ``tabu_search`` given the
same number of solver calls as that episode used.

    python scripts/cli_runtime/jobshop_guarded_summary.py --data benchmark_instances.json
"""
from __future__ import annotations

import argparse
import csv
import statistics as st
from collections import defaultdict
from pathlib import Path

from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    frontier_score,
    load_instances,
    tabu_search,
)

DOCS = Path(__file__).resolve().parents[2] / "docs" / "design-1217" / "data"
DEV = ["ft10", "la16", "la18", "orb01", "orb05", "abz5"]


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def equal_budget(data: str) -> None:
    pilot = rows(DOCS / "15-jobshop-pilot" / "pilot.csv")
    insts = {i.name: i for i in load_instances(data, DEV)}
    cache: dict[tuple[str, int], float] = {}
    by: dict[str, list[tuple[float, float, int]]] = defaultdict(list)
    for r in pilot:
        calls = int(r["solver_calls"])
        key = (r["instance"], calls)
        if key not in cache:
            inst = insts[r["instance"]]
            cache[key] = frontier_score(inst.target, tabu_search(JobShopEnv(inst), budget=calls).makespan)
        by[r["condition"]].append((float(r["best_score"]), cache[key], calls))
    print("| 条件 | 平均求解器调用 | 模型条件（见过最好） | 同调用数禁忌 | 差 | 胜/负 |")
    print("|---|---:|---:|---:|---:|---:|")
    for cond, xs in by.items():
        diff = [a - b for a, b, _ in xs]
        print(f"| {cond} | {st.mean(c for *_, c in xs):.0f} | {st.mean(a for a, *_ in xs):.2f} | "
              f"{st.mean(b for _, b, _ in xs):.2f} | {st.mean(diff):+.2f} | {sum(d > 0 for d in diff)}/{sum(d < 0 for d in diff)} |")


def label(r: dict[str, str]) -> str:
    """Condition label: neighbourhood, condition and, for agent-led stubs, the number of proposals."""
    hood = r.get("neighbourhood") or "swap"
    return f"{hood}:{r['condition']}" + (f"/k{r['k']}" if r["condition"].startswith("agent") else "")


def sweep(path: Path, title: str) -> dict[tuple[str, str, str], float]:
    per: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for r in rows(path):
        per[(r["instance"], label(r), r["budget"])].append(float(r["score"]))
    means = {key: st.mean(v) for key, v in per.items()}
    conds = sorted({c for _, c, _ in means})
    budgets = sorted({b for *_, b in means}, key=int)
    print(f"\n{title}")
    print("| 预算 | 划分 | " + " | ".join(conds) + " |")
    print("|---|---|" + "---:|" * len(conds))
    for b in budgets:
        for split, names in (("开发 6", DEV), ("留出 12", None), ("全部 18", "all")):
            cells = []
            for c in conds:
                vals = [v for (i, cc, bb), v in means.items() if cc == c and bb == b and
                        (names == "all" or (i in DEV) == (names is not None))]
                cells.append(f"{st.mean(vals):.2f}" if vals else "")
            print(f"| {b} | {split} | " + " | ".join(cells) + " |")
    return means


def model_table(model: list[dict[str, str]], cond: str, hood: str, budget: str, k: str, means: dict, rand: str,
                prog_label: str, tabu_label: str = "swap:tabu_search") -> None:
    sel = [r for r in model if r["condition"] == cond and r["neighbourhood"] == hood]
    if not sel:
        return
    print(f"\n模型 {cond} {hood} 预算 {budget} k={k}")
    print("| 算例 | 模型 | 模型调用 | 程序（5 种子均值） | 随机提议（5 种子均值） | 禁忌（原实现） |")
    print("|---|---:|---:|---:|---:|---:|")
    d_prog, d_rand, d_tabu = [], [], []
    for r in sorted(sel, key=lambda r: DEV.index(r["instance"])):
        i, s = r["instance"], float(r["score"])
        prog, rnd = means[(i, prog_label, budget)], means[(i, rand, budget)]
        tabu = means.get((i, tabu_label, budget))
        d_prog.append(s - prog)
        d_rand.append(s - rnd)
        if tabu is not None:
            d_tabu.append(s - tabu)
        print(f"| {i} | {s:.2f} | {r['model_calls']} | {prog:.2f} | {rnd:.2f} | {'' if tabu is None else f'{tabu:.2f}'} |")
    line = f"差：对程序 {st.mean(d_prog):+.2f}（胜 {sum(d > 0 for d in d_prog)}/{len(d_prog)}），对随机 {st.mean(d_rand):+.2f}（胜 {sum(d > 0 for d in d_rand)}/{len(d_rand)}）"
    if d_tabu:
        line += f"，对禁忌 {st.mean(d_tabu):+.2f}（胜 {sum(d > 0 for d in d_tabu)}/{len(d_tabu)}）"
    print(line)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    args = parser.parse_args()
    here = DOCS / "16-guarded"
    print("文档 15 试点各局 vs 同求解器调用数的禁忌搜索")
    equal_budget(args.data)
    means = sweep(here / "sweep_swap.csv", "交换邻域，k=5（无费用）")
    means.update(sweep(here / "sweep_swap_k.csv", "交换邻域，随机提议的 k"))
    means.update(sweep(here / "sweep_extra.csv", "插入邻域，及交换邻域 150 预算（无费用）"))
    model = rows(here / "model.csv")
    model_table(model, "guarded_agent", "swap", "100", "5", means, "swap:agent-random/k5", "swap:program")
    model_table(model, "guarded_program", "swap", "1000", "5", means, "swap:program-random", "swap:program")
    model_table(model, "guarded_agent_k1", "swap", "30", "1", means, "swap:agent-random/k1", "swap:program")
    model_table(model, "guarded_agent", "insert", "150", "5", means, "insert:agent-random/k5", "insert:program")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
