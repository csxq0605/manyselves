"""Build the descriptive tables, with problem as the unit of comparison."""

import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

LABELS = {
    "agent_only": "模型主导",
    "agent_with_ranking": "提供排序",
    "bounded": "限定三项",
    "cascade_restart": "重启",
    "cascade_evidence": "摘要交接",
    "cascade_full": "全记录交接",
    "progress_gated": "按进展交接",
    "fixed_handoff": "第 4 步交接",
}


def rows(filename):
    with Path(__file__).with_name("results").joinpath(filename).open() as f:
        return list(csv.DictReader(f))


def group(items, key):
    groups = defaultdict(list)
    for item in items:
        groups[item[key]].append(item)
    return groups


def avg(items, col):
    return mean(float(x[col]) for x in items)


def compare(d):
    return "/".join(
        map(str, [sum(v > 0 for v in d), sum(v == 0 for v in d), sum(v < 0 for v in d)])
    )


def main():
    trials = group(rows("audit.csv"), "condition")
    forks = group(rows("forks.csv"), "condition")
    controls = rows("partial.csv")
    print("# 逐题汇总表\n")
    print(
        "程序对照都是按各局实际配额运行的禁忌搜索。逻辑调用和新状态数已扣除初始排程。胜/平/负按两侧均能交付已评估的最佳结果、仅匹配逻辑配额统计。\n"
    )
    print(
        "|条件|已提交最好|所有评估最好|逻辑调用|不同新状态|程序同调用|程序同新状态|程序双限|胜/平/负|"
    )
    print("|---|" + "---:|" * 8)
    for key, label in LABELS.items():
        batch = trials[key]
        vals = [
            avg(batch, k)
            for k in (
                "committed",
                "seen",
                "logical",
                "unique",
                "tabu_seen",
                "tabu_cache",
                "tabu_dual",
            )
        ]
        d = [float(r["seen"]) - float(r["tabu_seen"]) for r in batch]
        print("|" + label + "|" + "|".join(f"{x:.2f}" for x in vals) + "|" + compare(d) + "|")
    print("\n## 单步替换\n")
    print(
        "只分析智能体实际选择的动作。每题先在有模型动作的步骤上取平均，随后跨题等权平均。正值代表采用记录中的动作后较好。胜/平/负按追加 100 次评估时的题均差计算。\n"
    )
    print("|条件|有效题|动作|与贪心相同|不同动作但即时同分|追加 0|追加 20|追加 100|胜/平/负|")
    print("|---|" + "---:|" * 8)
    for key, label in LABELS.items():
        batch = forks[key]
        probs = group(batch, "task")
        same = sum(r["model"] == r["program"] for r in batch)
        tied = sum(r["tied"] == "True" for r in batch)
        diffs = [[avg(v, f"diff_{h}") for v in probs.values()] for h in (0, 20, 100)]
        print(
            f"|{label}|{len(probs)}|{len(batch)}|{same}|{tied - same}|"
            + "|".join(f"{mean(x):+.3f}" for x in diffs)
            + "|"
            + compare(diffs[-1])
            + "|"
        )
    print("\n## 程序比较\n")
    print(
        "每个预算独立运行。未参与试点的 156 题没有模型结果。胜/平/负为下界排序相对原禁忌搜索逐题比较。\n"
    )
    print("|集合|题数|预算|原禁忌|只看关键块|工时下界|逆向遍历另收费|胜/平/负|")
    print("|---|" + "---:|" * 7)
    for name, label in [("pilot", "试点"), ("other10", "其余 10×10"), ("other", "其他规模")]:
        for budget in ("30", "100", "200"):
            batch = group(
                [
                    r
                    for r in controls
                    if r["group"] == name and r["budget"] == budget and r["cap"] == "logical"
                ],
                "strategy",
            )
            if not batch:
                continue
            inc = {r["task"]: float(r["score"]) for r in batch["tabu"]}
            d = [float(r["score"]) - inc[r["task"]] for r in batch["bound"]]
            vals = [avg(batch[k], "score") for k in ("tabu", "boundary", "bound", "charged")]
            print(
                f"|{label}|{len(inc)}|{budget}|"
                + "|".join(f"{x:.2f}" for x in vals)
                + "|"
                + compare(d)
                + "|"
            )
    print("\n## 低预算的六题\n")
    print(
        "模型主导的 30 次评估中，重复状态占用逻辑调用。双限列再将新状态数限制在该题的模型实际值。逆向另收费列在每次交换中收取两次评估，至多执行 15 次交换。\n"
    )
    print("|算例|模型|模型新状态|原禁忌|只看关键块|工时下界|下界双限|逆向另收费|")
    print("|---|" + "---:|" * 7)
    for r in trials["agent_only"]:
        candidates = {
            (x["strategy"], x["cap"]): float(x["score"])
            for x in controls
            if x["task"] == r["task"] and x["budget"] == "30"
        }
        vals = [
            candidates[k]
            for k in (
                ("tabu", "logical"),
                ("boundary", "logical"),
                ("bound", "logical"),
                ("bound", "dual"),
                ("charged", "logical"),
            )
        ]
        print(
            f"|{r['task']}|{float(r['seen']):.2f}|{r['unique']}|"
            + "|".join(f"{x:.2f}" for x in vals)
            + "|"
        )


if __name__ == "__main__":
    main()
