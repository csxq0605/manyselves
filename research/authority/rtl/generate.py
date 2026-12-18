"""Generate independent source proposals using public specifications only."""

import argparse
import asyncio
import hashlib
import subprocess
from pathlib import Path

from research.authority.runtime import DEFAULT_MODEL, run_flow
from research.engineering.rtl import PIN

EXCLUDED = {82, 99, 141, 156}
TASKS = tuple(i for i in range(1, 157) if i not in EXCLUDED)
DEV = tuple(i for i in TASKS if i % 5 == 0 or i in (146, 154))
HOLDOUT = tuple(i for i in TASKS if i not in DEV)
INSTRUCTION = (
    "You are a digital hardware designer. Implement the user's complete specification "
    "in synthesizable SystemVerilog compatible with Icarus Verilog 12 (-g2012). "
    "Use the exact module and port names, widths, order and polarities. "
    "Output only the source code, from module through endmodule, with no markdown, "
    "examples, comments, testbench, explanations or compiler directives."
)


def prompt(root, task):
    folder = root / "dataset_spec-to-rtl"
    (path,) = folder.glob(f"Prob{task:03d}_*_prompt.txt")
    return path.read_text(encoding="utf-8").strip()


def proposal(spec, task, attempt):
    return {
        "messages": [
            {"role": "system", "content": INSTRUCTION},
            {"role": "user", "content": spec},
        ],
        "seed": 431000 + task * 10 + attempt,
        "temperature": 0.0 if attempt == 0 else 0.8,
    }


async def generate(root, out, task, attempt, model, port):
    spec = prompt(root, task)
    request = proposal(spec, task, attempt)
    name = f"author{attempt}"
    folder = out / f"{task:03d}" / name

    async def plan(runtime):
        return await runtime.ask(name, **request)

    config = dict(pin=PIN, task=task, author=attempt, request=request)
    result = await run_flow(folder, config, plan, model=model, port=port)
    digest = hashlib.sha256(result["text"].encode()).hexdigest()[:10]
    print(
        task,
        name,
        result["finish"],
        result["input_tokens"],
        result["output_tokens"],
        round(result["seconds"], 2),
        digest,
        flush=True,
    )


def verify(root):
    sha = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
    if sha != PIN:
        raise ValueError(f"expected verilog-eval {PIN}")


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--split", choices=["dev", "holdout"], default="dev")
    p.add_argument("--authors", nargs="+", type=int, default=[0, 1, 2], choices=range(10))
    p.add_argument("--tasks", nargs="+", type=int)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--port", default=8341, type=int)
    args = p.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    tasks = args.tasks or split
    if not set(tasks) <= set(split):
        p.error("task outside chosen split")
    for task in tasks:
        for attempt in args.authors:
            await generate(args.root, args.out, task, attempt, args.model, args.port)


if __name__ == "__main__":
    asyncio.run(main())
