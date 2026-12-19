"""Select a version, then optionally make and review one local revision.

The deployed path obtains every required proposal from ManySelves. A separate
collector can start from a completed panel. It never reads the unselected
sources and cannot request a replacement with reference-test information.
"""

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from research.authority.rtl.contract import gates, identify, scope
from research.authority.rtl.generate import DEV, HOLDOUT, INSTRUCTION, PIN, prompt, verify
from research.authority.rtl.panel import (
    MAX_AUTHOR_TOKENS,
    REVIEW,
    REVISION,
    VERDICTS,
    panel,
    rubric,
    value,
)
from research.authority.rtl.probe import VERSION, digest, extract
from research.authority.rtl.repair import probe
from research.authority.runtime import DEFAULT_MODEL, run_flow

WORKFLOW = "checked-change-v1"


def identity(spec, task, result):
    if result["spec_hash"] != digest(spec) or result["task"] != task:
        raise ValueError("panel belongs to another specification")
    index = result["winner"]
    source = result["source"]
    if index < 0:
        if source or index != -1:
            raise ValueError("invalid abstention")
        return None
    k = str(index)
    evidence = result["evidence"][k]
    if not (
        source
        and source == extract(source)
        and digest(source) == evidence["source_hash"]
        and evidence["key"] is not None
        and evidence["status"] == "observed"
        and 0 <= result["reviewers"][k]["grade"] < len(VERDICTS)
    ):
        raise ValueError("no valid personal evidence for this version")
    return {
        "index": index,
        "source": source,
        "key": evidence["key"],
        "grade": result["reviewers"][k]["grade"],
    }


async def submit(runtime, spec, task, selected):
    """An amended source never inherits a review written for an earlier version."""
    index = selected["index"] if selected else -1
    source = selected["source"] if selected else ""
    out = {
        "task": task,
        "spec_hash": digest(spec),
        "winner": index,
        "initial": digest(source),
        "status": "abstain" if index < 0 else "unchanged",
        "patch": None,
        "review": None,
        "adopt": False,
        "delivered": source,
    }
    if index < 0:
        return out
    conflict = identify(spec, source)
    if not conflict:
        return out
    old = await probe(runtime, "remeasure", spec, source)
    if old.key != selected["key"]:
        raise ValueError("re-evaluation of selected source disagrees")
    amended = conflict.proposed
    new = await probe(runtime, "proposed", spec, amended)
    decision = gates(spec, conflict, old, amended, new)
    diff = scope(spec, conflict, old, new)
    out["patch"] = {
        "hash": digest(amended),
        "source": amended,
        "status": new.state,
        "key": new.key,
        "gates": decision,
        "delta": asdict(diff) if diff else None,
    }
    if not decision["witness"]:
        out["status"] = "unconfirmed"
        return out
    # The same reviewer rubric but a separate request and a new step identity.
    request = rubric(spec, amended, task, index)
    request["seed"] = 435000 + 10 * task + index
    review = await runtime.ask("review_amendment", **request)
    grade = VERDICTS.index(review["text"].strip())
    out["review"] = dict(value(review), grade=grade, source_hash=digest(amended))
    if grade < selected["grade"]:
        out["status"] = "downgraded"
    else:
        out.update(status="revised", adopt=True, delivered=amended)
    return out


def protocol(task, spec):
    return dict(
        pin=PIN,
        task=task,
        spec=spec,
        probe=VERSION,
        review=REVIEW,
        revision=REVISION,
        window=MAX_AUTHOR_TOKENS,
        workflow=WORKFLOW,
        instruction=INSTRUCTION,
    )


async def live(root, out, task, method, model, port):
    """A single durable workflow. No folder of pre-existing proposals is an input."""
    spec = prompt(root, task)

    async def plan(runtime):
        batch = await panel(runtime, spec, task, method)
        proposal = identity(spec, task, batch)
        decision = await submit(runtime, spec, task, proposal)
        return dict(panel=batch, decision=decision)

    config = dict(protocol(task, spec), method=method)
    return await run_flow(out / f"{task:03d}" / method, config, plan, model=model, port=port)


async def post(root, out, task, archive, model, port):
    """Collect only the post-selection intervention for isolated comparisons."""
    spec = prompt(root, task)
    folder = archive / f"{task:03d}" / "full"
    meta = json.loads((folder / "config.json").read_text())
    base = protocol(task, spec)
    if meta["model"] != model or any(
        meta["config"][k] != base[k]
        for k in ("pin", "task", "spec", "probe", "review", "revision", "window")
    ):
        raise ValueError("different panel configuration")
    result = json.loads((folder / "result.json").read_text())
    if result["method"] != "full":
        raise ValueError("complete panel required")
    selected = identity(spec, task, result)

    async def plan(runtime):
        return await submit(runtime, spec, task, selected)

    config = dict(base, selected=selected)
    return await run_flow(out / f"{task:03d}", config, plan, model=model, port=port)


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--panel", type=Path, help="post-selection only, completed full panels")
    p.add_argument("--split", choices=["dev", "holdout"], default="dev")
    p.add_argument("--tasks", nargs="+", type=int)
    p.add_argument("--port", type=int, default=8341)
    p.add_argument("--model", default=DEFAULT_MODEL)
    args = p.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    if args.tasks and not set(args.tasks) <= set(split):
        p.error("task outside split")
    for k, task in enumerate(args.tasks or split):
        if args.panel is not None:
            record = await post(args.root, args.out, task, args.panel, args.model, args.port)
            print(task, "post", record["status"], record["used"], flush=True)
        else:
            methods = ("full", "uniform")
            for method in methods[:: 1 if k % 2 == 0 else -1]:
                record = await live(args.root, args.out, task, method, args.model, args.port)
                print(task, method, record["decision"]["status"], record["used"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
