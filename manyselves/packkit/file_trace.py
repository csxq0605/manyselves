"""G4: the Run files each step that names them (``@step(files=...)``) really reads.

A step that names the Run files it reads is replayed by their content; a
file it reads without naming it would let it replay on stale input.  Under
``trace_run_files`` every file a step opens and every folder it lists is
noted while the step runs (``io.open``, ``os.scandir``, ``os.listdir`` and
the globbing ``Path.glob`` does); ``FileTrace.undeclared`` lists what such
a step read beyond what it names.

Not counted: what the step wrote itself before reading it (temporary files
too), the Run's frozen inputs (the step's key holds them) and the runtime's
own files, but not the archived versions a revision reads nor the model's
results, files named by a content hash (``Work/content/verified/``,
the indexes named by the digest of what they index: the name fixes the
content), and anything outside the workspace (the platform's knowledge
base, the package's data, both in the key).  ``seeded``: workspace paths a
test's Run reads because it was started without a frozen input snapshot (a
production Run reads its own frozen copy).  For tests only: it patches the
process's file functions.
"""

from __future__ import annotations

import builtins
import contextvars
import glob
import inspect
import io
import os
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_CURRENT: contextvars.ContextVar[_Call | None] = contextvars.ContextVar("packkit_file_trace", default=None)


@dataclass
class _Call:
    task: str
    step: str
    files: tuple[str, ...]
    run_dir: Path
    reads: set[str] = field(default_factory=set)
    lists: set[str] = field(default_factory=set)
    writes: set[str] = field(default_factory=set)


@dataclass
class FileTrace:
    workspace: Path
    calls: list[_Call] = field(default_factory=list)
    # Run-relative names the step's key holds already (its frozen inputs), and other names never a step's input.
    kept: tuple[str, ...] = ()
    # Workspace-relative paths a Run started without an input snapshot reads in place of its frozen copy.
    seeded: tuple[str, ...] = ()

    def undeclared(self) -> dict[str, list[str]]:
        """For each step that names its files (by step id): what it read or listed that they do not cover (none: {})."""

        from manyselves.runtime.step_memo import RunStepMemo

        found: dict[str, set[str]] = {}
        for call in self.calls:
            run_id = call.run_dir.name
            memo = RunStepMemo(self.workspace, run_id, replay=False)
            declared = _declared(memo, call.files)
            for path in sorted(call.reads | call.lists):
                kind = "列出" if path in call.lists and path not in call.reads else "读"
                if self._exempt(call.run_dir, path):
                    continue
                if not _covered(path, declared, listing=kind == "列出"):
                    found.setdefault(call.step, set()).add(f"{kind} {self._name(call.run_dir, path)}")
        return {task: sorted(paths) for task, paths in sorted(found.items())}

    def _name(self, run_dir: Path, path: str) -> str:
        target = Path(path)
        if target.is_relative_to(run_dir):
            return target.relative_to(run_dir).as_posix() or "."
        return "工作区/" + target.relative_to(self.workspace).as_posix()

    def _exempt(self, run_dir: Path, path: str) -> bool:
        target = Path(path)
        if not target.is_relative_to(self.workspace):
            return True
        relative = target.relative_to(self.workspace).as_posix()
        if relative.startswith("Work/content/verified/") or relative == "Work/content/verified":
            return True
        if _HASH_NAME.fullmatch(target.name):
            return True
        if any(relative == prefix or relative.startswith(prefix + "/") for prefix in self.seeded):
            return True
        if target.is_relative_to(run_dir) and target != run_dir:
            parts = target.relative_to(run_dir).parts
            # The versions folder itself: the runtime counts the Run's versions for the step's context.
            return parts[0] in self.kept or parts == ("versions",)
        return False


_HASH_NAME = re.compile(r"[0-9a-f]{64}(\.[A-Za-z0-9]+)?")


def _declared(memo: Any, patterns: Iterable[str]) -> list[Path]:
    """The files and folders a step's patterns name now, and the patterns themselves (for files not there)."""

    found: list[Path] = []
    base = memo._base_dir()
    for pattern in patterns:
        resolved = pattern
        if pattern.startswith("{base}/"):
            if base is None:
                continue
            resolved = base + pattern[len("{base}"):]
        found.append(memo.run_dir / resolved)
    return found


def _covered(path: str, declared: list[Path], *, listing: bool) -> bool:
    target = Path(path)
    for pattern in declared:
        text = pattern.as_posix()
        if any(c in text for c in "*?["):
            regex = re.escape(text).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
            regex = regex.replace(r"\?", "[^/]")
            if re.fullmatch(regex, target.as_posix()):
                return True
            # Listing the folder a pattern's files are in.
            if listing and target.as_posix() == text.rsplit("/", 1)[0]:
                return True
            continue
        if target == pattern or target.is_relative_to(pattern):
            return True
    return False


@contextmanager
def trace_run_files(workspace: Path, *, kept: Iterable[str] = (), seeded: Iterable[str] = ()) -> Iterator[FileTrace]:
    """Note the Run files each step that names its files reads, while the block runs."""

    from manyselves.runtime import step_memo

    workspace = Path(workspace).resolve()
    # The runtime's own files, except the archived versions a revision reads and the model's results.
    runtime = step_memo.RUNTIME_OWNED - {"versions", "agent-results"}
    trace = FileTrace(workspace, kept=(*kept, *runtime, *step_memo._RUN_BOOKKEEPING), seeded=tuple(seeded))
    root = str(workspace)

    def note(kind: str, path: Any) -> None:
        call = _CURRENT.get()
        if call is None:
            return
        try:
            absolute = os.path.abspath(os.fspath(path))
        except TypeError:
            return
        if not (absolute == root or absolute.startswith(root + os.sep)):
            return
        # A file read after the step wrote it is its own output; read first (and then rewritten), it is an input.
        if kind == "reads" and absolute in call.writes:
            return
        getattr(call, kind).add(absolute)

    real_open, real_scandir, real_listdir, real_replace = io.open, os.scandir, os.listdir, os.replace
    real_os_open = os.open
    real_glob_scandir = getattr(glob, "_StringGlobber", None)
    real_glob_scandir = getattr(real_glob_scandir, "scandir", None) if real_glob_scandir is not None else None

    def traced_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, (str, os.PathLike)):
            note("writes" if any(c in mode for c in "wax+") else "reads", file)
        return real_open(file, mode, *args, **kwargs)

    def os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> Any:
        # Temporary files (``tempfile``) are created here, then read back by name.
        note("writes" if flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR) else "reads", path)
        return real_os_open(path, flags, *args, **kwargs)

    def scandir(path: Any = ".") -> Any:
        note("lists", path)
        return real_scandir(path)

    def listdir(path: Any = ".") -> Any:
        note("lists", path)
        return real_listdir(path)

    def replace(source: Any, target: Any, *args: Any, **kwargs: Any) -> Any:
        note("writes", target)
        return real_replace(source, target, *args, **kwargs)

    original = step_memo.RunStepMemo._invoke_pure

    async def invoke_pure(self: Any, adapter: Any, arguments: Any, *, task_id: str, step: Any,
                          implementation: Any) -> Any:
        if not step.get("files"):
            return await original(self, adapter, arguments, task_id=task_id, step=step, implementation=implementation)
        return await original(self, _Traced(adapter, trace, task_id, str(step.get("id") or task_id),
                                            tuple(step["files"]), self.run_dir), arguments,
                              task_id=task_id, step=step, implementation=implementation)

    patched = [(io, "open", traced_open), (builtins, "open", traced_open), (os, "scandir", scandir),
               (os, "listdir", listdir), (os, "replace", replace), (os, "open", os_open),
               (step_memo.RunStepMemo, "_invoke_pure", invoke_pure)]
    if real_glob_scandir is not None:
        patched.append((glob._StringGlobber, "scandir", staticmethod(scandir)))  # type: ignore[attr-defined]
    saved = [(owner, name, owner.__dict__.get(name, getattr(owner, name))) for owner, name, _ in patched]
    for owner, name, value in patched:
        setattr(owner, name, value)
    try:
        yield trace
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)


class _Traced:
    """A step's adapter whose invocation notes the files the step touches."""

    def __init__(self, adapter: Any, trace: FileTrace, task: str, step: str, files: tuple[str, ...],
                 run_dir: Path) -> None:
        self._adapter = adapter
        self._trace = trace
        self._task = task
        self._step = step
        self._files = files
        self._run_dir = Path(run_dir).resolve()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)

    def invoke(self, arguments: Any, *, task_id: str) -> Any:
        call = _Call(self._task, self._step, self._files, self._run_dir)
        self._trace.calls.append(call)
        token = _CURRENT.set(call)
        try:
            result = self._adapter.invoke(arguments, task_id=task_id)
        finally:
            _CURRENT.reset(token)
        if inspect.isawaitable(result):
            async def finish() -> Any:
                inner = _CURRENT.set(call)
                try:
                    return await result
                finally:
                    _CURRENT.reset(inner)

            return finish()
        return result


__all__ = ["FileTrace", "trace_run_files"]
