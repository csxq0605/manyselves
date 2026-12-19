"""Ask about one visible difference or ask for a comparison of the same two designs."""

import argparse
import asyncio
import json
import random
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import groupby
from pathlib import Path

from research.authority.rtl.generate import DEV, HOLDOUT, PIN, prompt, verify
from research.authority.rtl.panel import MAX_AUTHOR_TOKENS, N, saved_proposal, value
from research.authority.rtl.probe import CLOCK, VERSION, digest, extract, interface, stimuli
from research.authority.rtl.repair import probe
from research.authority.runtime import DEFAULT_MODEL, run_flow

MODES = ("forecast", "compare", "hint", "compare_reverse", "hint_reverse")
MAX_BYTES = 7400
FORECAST = (
    "Read the hardware specification. Determine the requested bit from the specification "
    "alone. Answer 0 or 1. Answer ? if the output is unconstrained, undefined, ambiguous, "
    "or you cannot determine the answer. Return one character only."
)
COMPARE = (
    "You are reviewing two implementations against a digital hardware specification. "
    "Which implementation is more likely to satisfy the entire specification? "
    "Return A or B, or ? if they are tied or you cannot tell. Return one character only."
)


@dataclass(frozen=True)
class Witness:
    sample: int
    name: str
    bit: int
    left: str
    right: str
    question: str


def describe(ports, j, name, bit):
    sequential = any(p.kind == "input" and p.name in CLOCK for p in ports)
    vectors = list(stimuli(ports))

    def values(vector):
        return ", ".join(f"{k}={v if v < 10 else hex(v)}" for k, v in vector.items()) or "none"

    if sequential:
        prefix = vectors[: j // 2 + 1]
        runs = []
        for row, xs in groupby(prefix):
            size = sum(1 for _ in xs)
            runs.append(f"{size} cycle(s): {values(row)}")
        last = "after" if j % 2 else "before"
        schedule = (
            "Clock starts low. No prior clock edges. In each cycle, set the inputs while "
            "clock is low, then take one rising and one falling edge. All values settle "
            "between events. Following inputs are in order, repeated as indicated.\n"
            + "\n".join(runs)
            + f"\nSample in the last listed cycle, just {last} its rising edge."
        )
    else:
        schedule = f"Let the circuit settle with inputs: {values(vectors[j])}."
    return schedule + f" What is bit {bit} of output {name} (bit 0 is rightmost)?"


def witness(ports, left, right):
    if left.key is None or right.key is None:
        return None
    outputs = [p for p in ports if p.kind == "output"]
    for j, (a, b) in enumerate(zip(left.trace, right.trace, strict=True)):
        for offset, (x, y) in enumerate(zip(a, b, strict=True)):
            if {x, y} != {"0", "1"}:
                continue
            for port in outputs:
                if offset < port.bits:
                    bit = port.bits - 1 - offset
                    question = describe(ports, j, port.name, bit)
                    return Witness(j, port.name, bit, x, y, question)
                offset -= port.bits
            raise ValueError("output width mismatch")
    return None


def find_pair(ports, candidates):
    responses = Counter(c.trace for c in candidates if c is not None and c.key is not None)
    order = sorted(
        (i for i, c in enumerate(candidates) if c is not None and c.key is not None),
        key=lambda i: (-responses[candidates[i].trace], i),
    )
    if not order:
        return -1, None, None
    incumbent = order[0]
    for other in order[1:]:
        fact = witness(ports, candidates[incumbent], candidates[other])
        if fact is not None:
            return incumbent, other, fact
    return incumbent, None, None


def question(spec, sources, fact, task, mode):
    if mode not in MODES:
        raise ValueError(mode)
    reverse = bool(random.Random(476_000 + task).randrange(2)) ^ mode.endswith("_reverse")
    body = "Specification:\n" + spec + "\n\n"
    if mode == "forecast":
        header, answers = FORECAST, ("0", "1", "?")
        mapping = {fact.left: 0, fact.right: 1, "?": 0}
        body += fact.question
    else:
        header, answers = COMPARE, ("A", "B", "?")
        x, y = (1, 0) if reverse else (0, 1)
        mapping = {"A": x, "B": y, "?": 0}
        body += "Implementation A:\n" + sources[x] + "\nImplementation B:\n" + sources[y]
        if mode.startswith("hint"):
            bits = (fact.left, fact.right)
            body += (
                "\nA local simulation found the following distinction.\n"
                + fact.question
                + f"\nA produced {bits[x]}. B produced {bits[y]}. Neither has a known grade."
            )
    request = {
        "messages": [{"role": "system", "content": header}, {"role": "user", "content": body}],
        "grammar": "root ::= " + " | ".join(json.dumps(v) for v in answers),
        "seed": 434000 + 10 * task,
        "temperature": 0.0,
    }
    return request, mapping


async def arbitration(runtime, spec, task, authors):
    candidates = []
    for i, row in enumerate(authors):
        checked = await probe(runtime, f"probe{i}", spec, row["text"])
        permitted = row["input_tokens"] + row["output_tokens"] <= MAX_AUTHOR_TOKENS
        candidates.append(checked if permitted else None)
    a, b, fact = find_pair(interface(spec)[0], candidates)
    record = dict(
        task=task,
        spec_hash=digest(spec),
        original=a,
        rival=b,
        views={},
        status="no_pair",
        fact=asdict(fact) if fact else None,
    )
    if not fact:
        return record
    pair = (a, b)
    sources = [extract(authors[i]["text"]) for i in pair]
    requests = {m: question(spec, sources, fact, task, m) for m in MODES}
    if any(
        sum(len(x["content"].encode()) for x in req["messages"]) > MAX_BYTES
        for req, _ in requests.values()
    ):
        record["status"] = "window"
        return record
    record["status"] = "asked"
    for mode, (request, mapping) in requests.items():
        reply = await runtime.ask(mode, **request)
        answer = reply["text"].strip()
        record["views"][mode] = dict(
            cost=value(reply),
            answer=answer,
            selected=pair[mapping[answer]],
            first=pair[mapping["A"]] if "A" in mapping else None,
        )
    return record


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--split", choices=["dev", "holdout"], default="dev")
    p.add_argument("--tasks", nargs="+", type=int)
    p.add_argument("--port", type=int, default=8341)
    p.add_argument("--model", default=DEFAULT_MODEL)
    args = p.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    if args.tasks and not set(args.tasks) <= set(split):
        p.error("task outside split")
    for task in args.tasks or split:
        spec = prompt(args.root, task)
        authors = [
            saved_proposal(args.archive / f"{task:03d}", spec, task, i, args.model)
            for i in range(N)
        ]
        config = dict(
            pin=PIN,
            task=task,
            spec=spec,
            archive=[value(a) for a in authors],
            probe=VERSION,
            protocol="contrast-v1",
            forecast=FORECAST,
            comparison=COMPARE,
            limit=MAX_BYTES,
        )

        async def plan(runtime, spec=spec, task=task, authors=authors):
            return await arbitration(runtime, spec, task, authors)

        result = await run_flow(
            args.out / f"{task:03d}", config, plan, model=args.model, port=args.port
        )
        print(task, result["status"], result["used"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
