"""A real ManySelves flow and a separate collector of complete RTL evidence.

The latter can consume already completed independent author steps. The live
controller has no candidate archive. No official test or score is visible here.
"""

import argparse
import asyncio
import json
from pathlib import Path

from research.authority.certificate import (
    Frequencies,
    Planner,
    Session,
    actions,
    delivery,
    fixed,
)
from research.authority.rtl.generate import DEV, HOLDOUT, PIN, prompt, proposal, verify
from research.authority.rtl.probe import VERSION, check, digest, extract
from research.authority.runtime import DEFAULT_MODEL, run_flow

REVIEW = (
    "You are an independent digital design reviewer. Compare the following implementation "
    "to the complete specification. Check function, bit indexing, clock edges, reset timing "
    "and priority. Ignore style and comments. No hidden tests are available. Answer FAIL "
    "for a concrete violation, PASS if you judge the implementation correct, or UNSURE "
    "if you cannot decide. Return just the single verdict."
)
VERDICTS = ("FAIL", "UNSURE", "PASS")
N = 3
HIGH = 2
REVISION = "independent-v1"
MAX_AUTHOR_TOKENS = 7700


def rubric(spec, source, task, index):
    return {
        "messages": [
            {"role": "system", "content": REVIEW},
            {"role": "user", "content": f"Specification:\n{spec}\n\nImplementation:\n{source}"},
        ],
        "seed": 432000 + 10 * task + index,
        "temperature": 0.0,
        "grammar": 'root ::= "FAIL" | "UNSURE" | "PASS"',
    }


def saved_proposal(folder, spec, task, index, model):
    name = f"author{index}"
    config = json.loads((folder / name / "config.json").read_text())
    expected = dict(pin=PIN, task=task, author=index, request=proposal(spec, task, index))
    if config != dict(config=expected, model=model):
        raise ValueError("archive identity differs from requested author")
    value = json.loads((folder / name / "result.json").read_text())
    if (
        value["model"] != model
        or value["step"] != name
        or value["seed"] != expected["request"]["seed"]
        or value["input_tokens"] + value["output_tokens"] != value["used"]["tokens"]
    ):
        raise ValueError("archive usage or author mismatch")
    return value


def observe(spec, text):
    checked = check(spec, text)
    return dict(status=checked.state, key=checked.key, detail=checked.detail, trace=checked.trace)


def value(row):
    return {
        "hash": digest(row["text"]),
        **{
            k: row[k]
            for k in (
                "seed",
                "input_tokens",
                "output_tokens",
                "cached_input_tokens",
                "finish",
                "seconds",
                "attempt",
            )
        },
    }


def scheduler(method):
    if method == "full":
        return None
    if method == "uniform":
        return Planner(Frequencies(HIGH), (1,) * (N * 2))
    if method == "interleaved":
        return fixed(tuple(range(2 * N)), HIGH)
    if method == "writers":
        return fixed((0, 2, 4, 1, 3, 5), HIGH)
    raise ValueError(method)


async def panel(runtime, spec, task, method="uniform", archive=None):
    if archive is not None and method != "full":
        raise ValueError("live policies cannot read the archive")
    controller = scheduler(method)
    session = Session(N, HIGH)
    writers, reviewers, evidence, contents = {}, {}, {}, {}
    while available := tuple(actions(session.state)):
        if controller is not None:
            if delivery(session.state, HIGH) is not None:
                break
            action = controller(session.state)
        else:
            action = min(available)
        if action not in available:
            raise ValueError("ineligible request")
        i, review = divmod(action, 2)
        name = str(i)
        if not review:
            if archive is None:
                result = await runtime.ask(f"author{i}", **proposal(spec, task, i))
            else:
                result = archive[i]
            text = result["text"]
            writers[name] = value(result)
            contents[name] = extract(text)
            record = await runtime.context.step(
                f"probe{i}",
                observe,
                spec,
                text,
                code_digest=digest(json.dumps([VERSION, spec, text])),
            )
            record = dict(record)
            trace = tuple(record.pop("trace"))
            if record["key"] is not None and (
                result["input_tokens"] + result["output_tokens"] > MAX_AUTHOR_TOKENS
            ):
                record["status"] = "review_window"
                record["key"] = None
            evidence[name] = dict(record, source_hash=digest(contents[name]))
            session.reveal(action, trace if record["key"] is not None else None)
        else:
            response = await runtime.ask(f"review{i}", **rubric(spec, contents[name], task, i))
            grade = VERDICTS.index(response["text"].strip())
            reviewers[name] = dict(value(response), grade=grade)
            session.reveal(action, grade)
    winner = delivery(session.state, HIGH)
    if winner is None or (winner >= 0 and str(winner) not in reviewers):
        raise ValueError("incomplete delivery")
    return {
        "task": task,
        "method": method,
        "spec_hash": digest(spec),
        "authors": writers,
        "reviewers": reviewers,
        "evidence": evidence,
        "actions": session.trace,
        "winner": winner,
        "state": session.state,
        "source": contents.get(str(winner), ""),
    }


async def collect(root, out, task, model, port, method="full", archive=None):
    spec = prompt(root, task)
    saved = None
    if archive is not None:
        saved = [saved_proposal(archive / f"{task:03d}", spec, task, i, model) for i in range(N)]

    async def plan(runtime):
        return await panel(runtime, spec, task, method, saved)

    config = dict(
        pin=PIN,
        task=task,
        method=method,
        spec=spec,
        probe=VERSION,
        review=REVIEW,
        revision=REVISION,
        window=MAX_AUTHOR_TOKENS,
        authors=[value(row) for row in saved] if saved is not None else None,
    )
    return await run_flow(out / f"{task:03d}" / method, config, plan, model=model, port=port)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--archive", type=Path, help="completed author steps, full method only")
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--tasks", nargs="+", type=int)
    parser.add_argument(
        "--methods",
        nargs="+",
        choices=["full", "uniform", "interleaved", "writers"],
        default=["full"],
    )
    parser.add_argument("--port", type=int, default=8341)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    if args.tasks and not set(args.tasks) <= set(split):
        parser.error("task outside split")
    if args.archive and args.methods != ["full"]:
        parser.error("archive only allowed when collecting every review")
    for k, task in enumerate(args.tasks or split):
        for method in args.methods[:: 1 if k % 2 == 0 else -1]:
            report = await collect(
                args.root, args.out, task, args.model, args.port, method, args.archive
            )
            print(task, method, len(report["actions"]), report["used"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
