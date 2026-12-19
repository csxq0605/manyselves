"""One-step edits to a greedy initial proposal, without a test oracle."""

import argparse
import asyncio
from dataclasses import asdict
from pathlib import Path

from research.authority.rtl.contract import gates, identify, scope
from research.authority.rtl.generate import DEV, HOLDOUT, INSTRUCTION, PIN, prompt, proposal, verify
from research.authority.rtl.panel import MAX_AUTHOR_TOKENS, observe, saved_proposal, value
from research.authority.rtl.probe import VERSION, Check, digest, extract
from research.authority.runtime import DEFAULT_MODEL, run_flow

MODES = ("continue", "editor", "neutral", "fresh")
REVISE = (
    "Check the previous implementation against the specification and return your best complete "
    "implementation. Correct any errors. Return only source code, no prose or formatting."
)


def correction(spec, raw, note, task, mode):
    if mode not in MODES:
        raise ValueError(mode)
    request = proposal(spec, task, 0)
    if mode == "continue":
        request["messages"].extend(
            [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": note + "\n" + REVISE},
            ]
        )
    else:
        message = "Specification:\n" + spec
        if mode != "fresh":
            message += "\n\nPrevious implementation:\n" + raw
        if mode != "neutral":
            message += "\n\n" + note
        message += "\n" + (REVISE if mode != "fresh" else "Design a fresh implementation.")
        request["messages"] = [
            {"role": "system", "content": INSTRUCTION},
            {"role": "user", "content": message},
        ]
    request["seed"] = 433000 + 10 * task
    return request


async def probe(runtime, label, spec, text):
    x = await runtime.context.step(
        label, observe, spec, text, code_digest=digest(VERSION + "\0" + spec + "\0" + text)
    )
    return Check(x["status"], tuple(x["trace"]), x["detail"])


async def experiment(runtime, spec, task, author, modes):
    text = author["text"]
    conflict = identify(spec, text)
    initial = await probe(runtime, "original", spec, text)
    record = {
        "spec_hash": digest(spec),
        "task": task,
        "initial_status": initial.state,
        "original_hash": digest(extract(text)),
        "detected": int(conflict is not None),
        "variants": {},
    }
    if (
        not conflict
        or initial.key is None
        or author["input_tokens"] + author["output_tokens"] > MAX_AUTHOR_TOKENS
    ):
        return record
    for mode in ("local", *modes):
        response = {}
        if mode == "local":
            revision = conflict.proposed
        else:
            request = correction(spec, text, conflict.note(), task, mode)
            reply = await runtime.ask(f"revise_{mode}", **request)
            revision = reply["text"]
            response = value(reply)
        observation = await probe(runtime, f"check_{mode}", spec, revision)
        diff = scope(spec, conflict, initial, observation)
        record["variants"][mode] = dict(
            source=revision,
            source_hash=digest(extract(revision)),
            cost=response,
            status=observation.state,
            key=observation.key,
            delta=asdict(diff) if diff is not None else None,
            gates=gates(spec, conflict, initial, revision, observation),
        )
    return record


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--tasks", nargs="+", type=int)
    parser.add_argument("--modes", nargs="*", choices=MODES, default=list(MODES))
    parser.add_argument("--port", type=int, default=8341)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    if args.tasks and not set(args.tasks) <= set(split):
        parser.error("task outside split")
    for task in args.tasks or split:
        spec = prompt(args.root, task)
        initial = saved_proposal(args.archive / f"{task:03d}", spec, task, 0, args.model)
        config = dict(
            pin=PIN,
            task=task,
            spec=spec,
            author=value(initial),
            probe=VERSION,
            modes=args.modes,
            protocol="reset-v1",
            instruction=INSTRUCTION,
            revision=REVISE,
        )

        async def plan(runtime, spec=spec, task=task, initial=initial):
            return await experiment(runtime, spec, task, initial, args.modes)

        result = await run_flow(
            args.out / f"{task:03d}", config, plan, model=args.model, port=args.port
        )
        print(task, len(result["variants"]), result["used"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
