"""Legacy steps that pass data through the Run's files, each naming the files it reads."""

import json

from manyselves.packkit import StepContext, step

from .types import Count, Line, Notes

# What each step was asked to do, in order (the tests read and clear it).
CALLS: list[str] = []


@step(id="write-notes", legacy_files=True)
def write_notes(ctx: StepContext, request: Notes) -> Count:
    """The request's notes into the Run (and a stale file a later step removes)."""

    CALLS.append("write-notes")
    notes = ctx.legacy.run_dir / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "a.txt").write_text(request.a, encoding="utf-8")
    (notes / "b.txt").write_text(request.b, encoding="utf-8")
    (notes / "old.txt").write_text("stale", encoding="utf-8")
    return Count(words=0)


def _count(ctx: StepContext, name: str) -> Count:
    CALLS.append(f"count-{name}")
    words = len((ctx.legacy.run_dir / "notes" / f"{name}.txt").read_text(encoding="utf-8").split())
    counts = ctx.legacy.run_dir / "counts"
    counts.mkdir(parents=True, exist_ok=True)
    (counts / f"{name}.json").write_text(json.dumps({"words": words}), encoding="utf-8")
    return Count(words=words)


@step(id="count-a", legacy_files=True, files=("notes/a.txt",))
def count_a(ctx: StepContext, started: Count) -> Count:
    """Count note a's words."""

    return _count(ctx, "a")


@step(id="count-b", legacy_files=True, files=("notes/b.txt",))
def count_b(ctx: StepContext, started: Count) -> Count:
    """Count note b's words."""

    return _count(ctx, "b")


@step(id="sum-up", legacy_files=True, files=("counts/*.json",))
def sum_up(ctx: StepContext, a: Count, b: Count) -> Line:
    """The counts' total, delivered; the stale note goes."""

    CALLS.append("sum-up")
    total = sum(json.loads(path.read_text(encoding="utf-8"))["words"]
                for path in sorted((ctx.legacy.run_dir / "counts").glob("*.json")))
    (ctx.legacy.run_dir / "notes" / "old.txt").unlink(missing_ok=True)
    out = ctx.legacy.workspace / "Outputs" / "total.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(str(total), encoding="utf-8")
    return Line(line=f"共 {total} 个词")
