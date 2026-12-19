"""Replay deployment code against sealed ManySelves records, before any grading.

Regenerate requests and simulator observations, check ledger events and content
digests, then write one private record per task. This program has no access to
the score module. The public export strips the responses and implementation text.
"""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from research.authority.certificate import Item, full
from research.authority.rtl import contrast, panel, repair, workflow
from research.authority.rtl.generate import DEV, HOLDOUT, prompt, proposal, verify
from research.authority.rtl.probe import CLOCK, digest, extract, interface
from research.authority.runtime import DEFAULT_MODEL


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def same(a, b, what):
    # Round trips in the durable backend turn tuples into arrays.
    require(json.loads(json.dumps(a)) == json.loads(json.dumps(b)), f"mismatch: {what}")


class Replay:
    """Read only the selected reply, on a byte-for-byte equivalent request."""

    def __init__(self, folder, calls, model=DEFAULT_MODEL):
        self.folder = folder
        (self.run,) = (folder / "Work/runs").iterdir()
        self.ledger = read(folder / "ledger.json")
        self.calls = calls
        self.model = model
        self.context = self
        self.asked = set()

    async def step(self, name, fn, spec, text, code_digest):
        require(code_digest and name not in self.asked, name)
        return fn(spec, text)

    async def ask(self, name, messages, *, seed, temperature, **options):
        require(name not in self.calls, f"duplicate request {name}")
        payload = dict(
            model=self.model,
            messages=messages,
            temperature=temperature,
            seed=seed,
            top_p=0.95,
            top_k=20,
            min_p=0.0,
            cache_prompt=False,
            **options,
        )
        cli = self.run / "cli" / name
        attempts = sorted(cli.glob("attempt-*"), key=lambda p: int(p.name.split("-")[-1]))
        require(attempts, f"missing request {name}")
        for attempt in attempts:
            same(read(attempt / "prompt.txt"), payload, f"{name} payload")
        completed = [
            a
            for a in attempts
            if (a / "result.json").exists() and read(a / "result.json")["returncode"] == 0
        ]
        require(completed == [attempts[-1]], f"expected just one completed reply for {name}")
        final = attempts[-1]
        reply = final / "work/reply.json"
        row = read(reply)
        result = read(final / "result.json")
        require(
            result["principal"] == result["step"] == name
            and result["attempt"] == int(final.name.split("-")[-1])
            and result["manifest"]["reply.json"] == hashlib.sha256(reply.read_bytes()).hexdigest()
            and row["model"] == self.model
            and result["usage"]["reported"],
            f"invalid result for {name}",
        )
        for key in ("input_tokens", "output_tokens", "cached_input_tokens"):
            same(result["usage"][key], row[key], f"{name} {key}")
        t = row["timings"]
        same(
            (t["cache_n"], t["prompt_n"], t["predicted_n"]),
            (0, row["input_tokens"], row["output_tokens"]),
            f"{name} inference work",
        )
        same(row["cached_input_tokens"], 0, f"{name} cache disabled")
        events = [
            e
            for e in self.ledger["events"]
            if e["principal"] == name and e["note"]["attempt"] == result["attempt"]
        ]
        require(len(events) == 2 and all(e["granted"] for e in events), f"ledger {name}")
        recorded = {e["resource"]: e["amount"] for e in events}
        same(
            recorded,
            dict(tokens=row["input_tokens"] + row["output_tokens"], cli_seconds=result["seconds"]),
            f"{name} bill",
        )
        self.asked.add(name)
        item = dict(row, step=name, seed=seed, attempt=result["attempt"], seconds=result["seconds"])
        self.calls[name] = dict(
            panel.value(item),
            request_hash=digest(json.dumps(payload, sort_keys=True, ensure_ascii=False)),
            prompt_ms=t["prompt_ms"],
            predicted_ms=t["predicted_ms"],
            interrupted=sum(not (a / "result.json").exists() for a in attempts[:-1]),
            failed=sum((a / "result.json").exists() for a in attempts[:-1]),
            earlier_seconds=sum(
                e["amount"]
                for e in self.ledger["events"]
                if e["principal"] == name
                and e["resource"] == "cli_seconds"
                and e["note"]["attempt"] != result["attempt"]
            ),
        )
        return item

    def finish(self, result):
        saved = read(self.folder / "result.json")
        same(saved, dict(result, used=self.ledger["used"]), self.folder)
        steps = {p.name for p in (self.run / "cli").glob("*") if p.is_dir()}
        require(steps == self.asked, f"unaccounted role in {self.folder}")
        same(
            self.ledger["used"].get("tokens", 0),
            sum(self.calls[k]["input_tokens"] + self.calls[k]["output_tokens"] for k in self.asked),
            f"unaccounted tokens in {self.folder}",
        )


async def audit(root, paths, task):
    spec = prompt(root, task)
    calls, authors = {}, []
    for i in range(panel.N):
        name = f"author{i}"
        runtime = Replay(paths["authors"] / name, calls)
        answer = await runtime.ask(name, **proposal(spec, task, i))
        runtime.finish(answer)
        same(
            dict(answer, used=runtime.ledger["used"]),
            panel.saved_proposal(paths["authors"], spec, task, i, DEFAULT_MODEL),
            "archive",
        )
        authors.append(answer)

    runtime = Replay(paths["panel"] / "full", calls)
    batch = await panel.panel(runtime, spec, task, "full", authors)
    runtime.finish(batch)
    runtime = Replay(paths["contrast"], calls)
    pair = await contrast.arbitration(runtime, spec, task, authors)
    runtime.finish(pair)
    runtime = Replay(paths["repair"], calls)
    repairs = await repair.experiment(runtime, spec, task, authors[0], repair.MODES)
    runtime.finish(repairs)
    runtime = Replay(paths["post"], calls)
    selected = workflow.identity(spec, task, batch)
    final = await workflow.submit(runtime, spec, task, selected)
    runtime.finish(final)

    versions = {}
    for i, author in enumerate(authors):
        k = str(i)
        evidence = batch["evidence"][k]
        versions[f"author{i}"] = dict(
            source=extract(author["text"]),
            hash=evidence["source_hash"],
            status=evidence["status"],
            key=evidence["key"],
            grade=batch["reviewers"].get(k, {}).get("grade"),
        )
    items = [Item(r["key"], r["grade"] or 0) for r in versions.values()]
    same(full(items, 0), pair["original"], "support representative")
    same(full(items, panel.HIGH), batch["winner"], "reviewed version")
    for name, r in repairs["variants"].items():
        versions[name] = dict(
            source=extract(r["source"]),
            hash=r["source_hash"],
            status=r["status"],
            key=r["key"],
            delta=r["delta"],
            gates=r["gates"],
        )
    if final["patch"]:
        versions["amended"] = dict(final["patch"], grade=(final["review"] or {}).get("grade"))
    final_name = "amended" if final["adopt"] else f"author{batch['winner']}"
    same(versions.get(final_name, {}).get("source", ""), final["delivered"], "delivery")
    for v in versions.values():
        same(digest(v["source"]), v["hash"], "published hash")
    if pair["fact"]:
        pair["fact"]["question_hash"] = digest(pair["fact"].pop("question"))
    for view in pair["views"].values():
        view.pop("cost")
    ports, repairs_used = interface(spec)
    return dict(
        task=task,
        spec_hash=digest(spec),
        clock=any(p.kind == "input" and p.name in CLOCK for p in ports),
        port_notes=repairs_used,
        calls=calls,
        versions=versions,
        panel=batch["winner"],
        actions=batch["actions"],
        contrast=pair,
        detected=repairs["detected"],
        post=final["status"],
        delivered_hash=digest(final["delivered"]),
    )


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path, help="private scratch output (includes source)")
    for k in ("authors", "panel", "contrast", "repair", "post"):
        parser.add_argument(f"--{k}", type=Path, required=True)
    parser.add_argument("--split", choices=["dev", "holdout"], required=True)
    parser.add_argument("--tasks", nargs="+", type=int)
    args = parser.parse_args()
    verify(args.root)
    split = DEV if args.split == "dev" else HOLDOUT
    if args.tasks and not set(args.tasks) <= set(split):
        parser.error("task outside split")
    args.out.mkdir(exist_ok=True, parents=True)
    for task in args.tasks or split:
        paths = {
            k: getattr(args, k) / f"{task:03d}"
            for k in ("authors", "panel", "contrast", "repair", "post")
        }
        data = await audit(args.root, paths, task)
        (args.out / f"{task:03d}.json").write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n"
        )
        print(task, "verified", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
