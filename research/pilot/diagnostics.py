"""Post-hoc sensitivity analyses. Keep separate from the frozen comparison."""

import argparse
import json
import re
from pathlib import Path

from analysis import rows, summarize
from benches import gray
from evaluate import ENG, candidate, run, verify


def diagnose(folder, repo):
    verify(repo, ENG)
    table = rows(folder / "candidates.csv")
    before = rows(folder / "initial.csv")
    assert all(
        a == b or (a["task"] == b["task"] == "3" and a["probe"] == "fail" and b["probe"] == "pass")
        for a, b in zip(before, table, strict=True)
    )
    totals = summarize(table)["total"]
    # Mix short checks and first-only at random BEFORE seeing a task or its outputs.
    weight = (totals["compile_attempts"] - 108) / (totals["short_attempts"] - 108)
    comparable = weight * totals["short"] + (1 - weight) * totals["first"]
    bad = {
        (x["model"], x["a"])
        for x in rows(folder / "pairs.csv")
        if x["short"] == "1" and (x["chain4"] != "pass" or x["chain8"] != "pass")
    }
    rollover = []
    for model, i in sorted(bad):
        file = (
            repo / "EngDesign-Open" / "NS_PA_SS_02" / "logs" / f"NS_PA_SS_02_log_{model}_{i}.jsonl"
        )
        code, _ = candidate(file.read_text())
        c = re.sub(r"\bmodule\s+model\b", "module source", code)
        for w in (4, 8):
            full = gray(w, "source")
            no_wrap = full.replace("i<=(1<<W)", "i<(1<<W)")
            assert full != no_wrap
            rollover.append(
                dict(
                    model=model,
                    sample=i,
                    width=w,
                    before_wrap=run(c, no_wrap),
                    with_wrap=run(c, full),
                )
            )
    return dict(
        initial=summarize(before)["total"],
        corrected_entries=sum(a != b for a, b in zip(before, table)),
        expected_attempts=totals["compile_attempts"],
        short_weight=weight,
        expected_solved=comparable,
        wrap=rollover,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(json.dumps(diagnose(args.folder, args.repo), indent=2))
