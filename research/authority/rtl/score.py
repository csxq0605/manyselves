"""Apply the external testbench only to final, audited trial records.

Private files contain generated text. Public task records retain the facts
needed to replay selectors, the delivered identity, hash and external score.
"""

import argparse
import json
import subprocess
from pathlib import Path

from research.authority.rtl.generate import DEV, HOLDOUT, prompt, verify
from research.authority.rtl.official import evaluate
from research.authority.rtl.probe import digest


def grade(root, task, record):
    if record["task"] != task or record["spec_hash"] != digest(prompt(root, task)):
        raise ValueError("wrong task or input digest")
    observed = {}
    result = {**record, "versions": {}}
    for name, version in sorted(record["versions"].items()):
        info = version.copy()
        text = info.pop("source")
        if digest(text) != info["hash"]:
            raise ValueError("implementation mismatch")
        state, mismatch, samples = evaluate(root, task, text)
        verdict = dict(official=state, mismatches=mismatch, samples=samples)
        if observed.setdefault(text, verdict) != verdict:
            raise ValueError("identical submitted code graded differently")
        result["versions"][name] = dict(info, **verdict)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--split", choices=["dev", "holdout"], required=True)
    p.add_argument("--subset", nargs="+", type=int, help="development checks only")
    args = p.parse_args()
    verify(args.root)
    changed = subprocess.check_output(
        ["git", "-C", args.root, "status", "--porcelain", "--", "dataset_spec-to-rtl"]
    )
    if changed:
        p.error("benchmark files changed")
    split = DEV if args.split == "dev" else HOLDOUT
    if args.subset and (args.split != "dev" or not set(args.subset) <= set(DEV)):
        p.error("partial scores allowed only in development")
    records = {
        t: json.loads((args.archive / f"{t:03d}.json").read_text()) for t in args.subset or split
    }
    if not all(
        t == r["task"] and digest(prompt(args.root, t)) == r["spec_hash"]
        for t, r in records.items()
    ):
        p.error("archive input mismatch")
    lines = []
    for t, record in records.items():
        scored = grade(args.root, t, record)
        lines.append(json.dumps(scored, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "tasks scored, outputs stripped")


if __name__ == "__main__":
    main()
