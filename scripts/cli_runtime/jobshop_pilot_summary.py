"""Summarize the 6-instance model pilot against the stubs and the program baselines.

Reads docs/design-1217/data/15-jobshop-pilot/pilot.csv (one model episode per instance and
condition), the stub episodes in data/14-jobshop-stub/ and the beam / tabu rows at budget 1000
in data/13-jobshop/, and prints the tables used in doc 15:

    python scripts/cli_runtime/jobshop_pilot_summary.py
"""

from __future__ import annotations

import csv
import statistics as st
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "docs" / "design-1217" / "data"
INSTANCES = ["ft10", "la16", "la18", "orb01", "orb05", "abz5"]
CONDITIONS = [
    "agent_only",
    "agent_with_ranking",
    "bounded",
    "cascade_restart",
    "cascade_evidence",
    "cascade_full",
    "progress_gated",
    "fixed_handoff",
]
PAIRS = [
    ("bounded", "agent_only"),
    ("agent_with_ranking", "agent_only"),
    ("cascade_evidence", "cascade_restart"),
    ("cascade_full", "cascade_restart"),
    ("cascade_evidence", "cascade_full"),
    ("progress_gated", "fixed_handoff"),
    ("progress_gated", "bounded"),
]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _stub_means(name: str, field: str) -> dict[tuple[str, str], float]:
    groups: dict[tuple[str, str], list[float]] = {}
    for row in _read(DATA / "14-jobshop-stub" / f"{name}.csv"):
        if row["instance"] in INSTANCES:
            groups.setdefault((row["instance"], row["condition"]), []).append(float(row[field]))
    return {key: st.mean(values) for key, values in groups.items()}


def _program(name: str, budget: str) -> dict[str, float]:
    return {
        row["instance"]: float(row["score"])
        for row in _read(DATA / "13-jobshop" / f"{name}.csv")
        if row["instance"] in INSTANCES and row["budget"] == budget
    }


def _paired(diffs: list[float]) -> str:
    wins = sum(d > 1e-9 for d in diffs)
    losses = sum(d < -1e-9 for d in diffs)
    return f"{st.mean(diffs):+6.2f}  {wins}/{losses}/{len(diffs) - wins - losses}"


def main() -> None:
    model = {
        (r["instance"], r["condition"]): r for r in _read(DATA / "15-jobshop-pilot" / "pilot.csv")
    }
    rand, first = _stub_means("stub_random", "best_score"), _stub_means("stub_first", "best_score")
    beam, tabu, greedy = _program("beam", "1000"), _program("tabu", "1000"), _program("beam", "0")

    def col(cond: str, field: str) -> list[float]:
        return [float(model[(i, cond)][field]) for i in INSTANCES]

    print("条件                 最好   终态  随机替身 贪心替身 求解器调用 模型调用")
    for cond in CONDITIONS:
        print(
            f"{cond:20s} {st.mean(col(cond, 'best_score')):6.2f} {st.mean(col(cond, 'score')):6.2f}"
            f" {st.mean(rand[(i, cond)] for i in INSTANCES):8.2f} {st.mean(first[(i, cond)] for i in INSTANCES):8.2f}"
            f" {st.mean(col(cond, 'solver_calls')):9.0f} {st.mean(col(cond, 'model_calls')):8.1f}"
        )
    print(
        f"贪心起点 {st.mean(greedy.values()):.2f}  束搜索(1000) {st.mean(beam.values()):.2f}"
        f"  禁忌搜索(1000) {st.mean(tabu.values()):.2f}"
    )

    print("\n逐题见过最好的得分")
    print("算例   " + " ".join(f"{c[:9]:>9s}" for c in CONDITIONS) + "    束搜索 禁忌搜索")
    for i in INSTANCES:
        cells = " ".join(f"{float(model[(i, c)]['best_score']):9.2f}" for c in CONDITIONS)
        print(f"{i:6s} {cells} {beam[i]:8.2f} {tabu[i]:8.2f}")

    print("\n配对差（见过最好；均值  胜/负/平）")
    for a, b in PAIRS:
        print(
            f"{a} − {b}: {_paired([x - y for x, y in zip(col(a, 'best_score'), col(b, 'best_score'))])}"
        )

    print("\n模型减替身、减程序（见过最好）")
    for cond in CONDITIONS:
        best = col(cond, "best_score")
        print(
            f"{cond:20s} −随机 {_paired([b - rand[(i, cond)] for b, i in zip(best, INSTANCES)])}"
            f"   −贪心 {_paired([b - first[(i, cond)] for b, i in zip(best, INSTANCES)])}"
            f"   −束搜索 {_paired([b - beam[i] for b, i in zip(best, INSTANCES)])}"
            f"   −禁忌 {_paired([b - tabu[i] for b, i in zip(best, INSTANCES)])}"
        )


if __name__ == "__main__":
    main()
