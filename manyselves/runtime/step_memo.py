"""Skip program steps whose definition, code and input did not change.

Every Tool step a Run executes is recorded under ``step-memo/``: its result
and the files it wrote or removed, keyed by what determines that result:

- the Tool definition and the step id;
- the code: the source of the implementation's module and of every package
  module it imports, plus the package's data files (not its definition files,
  which a plan already pins);
- the input value the step was given;
- the sources outside the Run: the workspace's own files (everything but
  ``Work/``, ``Outputs/`` and logs), the global knowledge library, and the
  content of the Run's frozen inputs.

When a Run is executed again in place, a step with a recorded key is skipped:
its files are written back exactly as recorded and its result is returned.
This holds only while every earlier step was skipped.  A step may read files
that earlier steps wrote, and which files it reads is not known; so from the
first step that has to run, every later step runs too.  Model turns are not
affected by this rule: their whole input is in their own memo key.

Tool steps run one at a time while a Run is recorded, so the files each one
wrote are its own.

Each record names the Run version that executed the step; a replay is written
to the Run's event trace with that version (see ``retrievals``).

The same scan also gives the basis of a model call that read files through
its Tools (``read_basis``): which files those Tools read is not known either,
so the basis covers every file a step may write, the sources outside the Run,
the content of its frozen inputs and the names published in its store.

A pack's pure step (``@step`` without ``legacy_files``) reads only its
arguments, the names it declares (``reads``) and the frozen inputs, so its
key is made of those alone (``pure_key``) and its record (``pure/``) keeps
its result, the names it published and the files it delivered.  It replays
whenever its own key matches, whatever ran before it: from a changed step
on, only what reads that step's changed output runs again.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib.util
import inspect
import json
import os
import shutil
import time
from collections.abc import Iterable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from loguru import logger

from manyselves.kernel.ports import ToolInvocationOutcome

from .retrievals import PROGRAM_STEP_REPLAY
from .run_store import STORE_DIR, RunStore, StoredRef, is_ref, recording
from .tool_journal import current_scope, read_entries
from .tools.result_memory import canonical_tool_arguments

MEMO_DIR = "step-memo"
PURE_DIR = "pure"
# Run-directory entries the runtime itself writes; they are never a step's files.
RUNTIME_OWNED = frozenset(
    {
        MEMO_DIR,
        "agent-memo",
        "agent-results",
        "journal",
        "store",
        "agent-conversations",
        "conversations",
        "versions",
        "runtime-state.json",
        "workflow-events.jsonl",
        "resolved-plan.json",
        "start-input.json",
    }
)
# Run-directory files the runtime keeps for itself while steps and model turns
# run (step code, run options, budget notes, the Tool result index, the
# versions of other Runs this one took data from).  They may
# change while a step runs, so they are neither a step's files nor part of a
# model call's read basis.
_RUN_BOOKKEEPING = frozenset(
    {"step-code.json", "run-options.json", "budget-notes.jsonl", "tool-result-index.jsonl", "sources.json"}
)
# Workspace-level runtime files under ``Work/``.
_RUNTIME_WORK = frozenset({"leases", "conversations.json"})
# Workspace entries that are not a source of any step.
_NOT_SOURCES = frozenset({"Work", "Outputs", "logs"})
_PACKAGE = "manyselves"
_PACKAGE_DIR = Path(__file__).resolve().parents[1]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _holds(path: Path, digest: str) -> bool:
    """Whether ``path`` reads as these bytes already.

    A step's file put back with the same bytes is left as it is: replacing it
    gives it a new identity (inode, modification time), a content store blob
    is trusted by its identity (``ContentAddressedStore.issue_trusted_handle``),
    and a view of one (a link to it) would become a copy.
    """

    try:
        return path.is_file() and _file_sha(path) == digest
    except OSError:
        return False


def _listing(root: Path, *, skip: frozenset[str] = frozenset()) -> list[tuple[str, int, int]]:
    """(relative path, size, mtime) of every file under ``root``."""

    rows: list[tuple[str, int, int]] = []
    if not root.is_dir():
        return rows
    for dirpath, dirnames, filenames in os.walk(root):
        relative_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".")
            and name != "__pycache__"
            and (relative_dir != Path(".") or name not in skip)
        )
        for name in sorted(filenames):
            if name.startswith(".") or (relative_dir == Path(".") and name in skip):
                continue
            path = Path(dirpath) / name
            try:
                stat = path.stat()
            except OSError:
                continue
            rows.append(((relative_dir / name).as_posix(), stat.st_size, stat.st_mtime_ns))
    return rows


# -- code ---------------------------------------------------------------------

_module_imports: dict[tuple[str, int, int], frozenset[str]] = {}
_file_digests: dict[tuple[str, int, int], str] = {}


def _module_file(name: str) -> Path | None:
    if name == _PACKAGE or name.startswith(f"{_PACKAGE}."):
        parts = name.split(".")[1:]
        if not parts:
            init_file = _PACKAGE_DIR / "__init__.py"
            return init_file if init_file.is_file() else None
        if not all(part and part.isidentifier() for part in parts):
            return None
        base = _PACKAGE_DIR.joinpath(*parts)
        module_file = base.with_suffix(".py")
        if module_file.is_file():
            return module_file
        package_init = base / "__init__.py"
        if package_init.is_file():
            return package_init
        return None
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        return None
    return Path(spec.origin)


def _imports_of(name: str, path: Path) -> frozenset[str]:
    """Package modules ``name`` imports anywhere in its source."""

    stat = path.stat()
    cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
    cached = _module_imports.get(cache_key)
    if cached is not None:
        return cached
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                module = ".".join([*base, *([node.module] if node.module else [])])
            else:
                module = node.module or ""
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    result = frozenset(
        module
        for module in found
        if module.split(".")[0] == _PACKAGE and _module_file(module) is not None
    )
    _module_imports[cache_key] = result
    return result


def module_closure(name: str) -> list[Path]:
    """Source files of ``name`` and of every package module it reaches."""

    seen: set[str] = set()
    pending = [name]
    files: dict[str, Path] = {}
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        path = _module_file(current)
        if path is None:
            continue
        files[current] = path
        # A module's parent packages run first on import.
        parent = current.rpartition(".")[0]
        if parent:
            pending.append(parent)
        pending.extend(_imports_of(current, path) - seen)
    return [files[key] for key in sorted(files)]


def _definition_dirs() -> set[Path]:
    """Directories whose files a compiled plan already pins."""

    found = {_PACKAGE_DIR / "definitions", _PACKAGE_DIR / "packkit" / "prompts"}
    # A pack's agents and prompts are what its model turns read (``Agent(instructions=...)``,
    # ``model_step(prompt=...)``): the plan carries them, the program steps never read them.
    for pack_file in _PACKAGE_DIR.glob("capabilities/*/pack.py"):
        found.update({pack_file.parent / "agents", pack_file.parent / "prompts"})
    # A pack's YAML still in use is its ``legacy.yaml`` (``Pack.legacy``).
    manifests = [*_PACKAGE_DIR.glob("capabilities/*/capability.yaml"), *_PACKAGE_DIR.glob("capabilities/*/legacy.yaml")]
    for manifest in sorted(manifests):
        try:
            import yaml

            data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            continue
        for value in data.values():
            if isinstance(value, str) and value.startswith("./"):
                found.add((manifest.parent / value).resolve())
    return found


def _digest_files(paths: Iterable[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
        value = _file_digests.get(cache_key)
        if value is None:
            value = _file_sha(path)
            _file_digests[cache_key] = value
        try:
            relative = path.relative_to(_PACKAGE_DIR.parent).as_posix()
        except ValueError:
            relative = path.as_posix()  # code outside the repository (a pack installed elsewhere)
        digest.update(f"{relative}\0{value}\n".encode())
    return digest.hexdigest()


def package_data_digest() -> str:
    """The package's non-code files that are not definitions."""

    excluded = _definition_dirs()
    paths = [
        path
        for path in sorted(_PACKAGE_DIR.rglob("*"))
        if path.is_file()
        and path.suffix not in {".py", ".pyc"}
        and "__pycache__" not in path.parts
        and not path.name.startswith(".")
        and not any(parent in excluded for parent in path.resolve().parents)
    ]
    return _digest_files(paths)


def implementation_modules(implementation: Any) -> set[str]:
    """Modules of a Tool's implementation and of the callables it wraps.

    Implementations are often thin wrappers (a lambda, ``functools.partial``,
    a decorator) around the function that does the work; the walk follows
    ``__wrapped__``, partials, bound methods and closure cells.
    """

    modules: set[str] = set()
    seen: set[int] = set()
    pending = [implementation]
    while pending:
        target = pending.pop()
        if id(target) in seen or not callable(target):
            continue
        seen.add(id(target))
        if isinstance(target, partial):
            pending.append(target.func)
            continue
        wrapped = getattr(target, "__wrapped__", None)
        if wrapped is not None:
            pending.append(wrapped)
        function = getattr(target, "__func__", None)
        if function is not None:
            pending.append(function)
            owner = getattr(target, "__self__", None)
            if owner is not None:
                modules.add(type(owner).__module__)
            continue
        module = getattr(target, "__module__", None)
        if module is None:
            module = type(target).__module__
        modules.add(module)
        for cell in getattr(target, "__closure__", None) or ():
            try:
                pending.append(cell.cell_contents)
            except ValueError:
                continue
    return {module for module in modules if module}


def code_digest(implementation: Any) -> str:
    files: dict[Path, None] = {}
    for module in sorted(implementation_modules(implementation)):
        files.update(dict.fromkeys(module_closure(module)))
    return _digest_files(sorted(files)) if files else "unknown"


# -- memo ---------------------------------------------------------------------


def _plain(value: Any) -> Any:
    """JSON data of a value, the same whether it is a model or its dump.

    A step's input is a live model when the step before it ran, and plain
    JSON when that step was skipped; both must give the same key.
    """

    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return json.loads(canonical_tool_arguments(value))



class RunStepMemo:
    """Record each Tool step of one Run; replay them while nothing ran yet."""

    def __init__(
        self,
        workspace: Path,
        run_id: str,
        *,
        replay: bool,
        kept: Iterable[str] = (),
        frozen_inputs: Iterable[str] = (),
        source_roots: Iterable[Path] = (),
        version: int | None = None,
        retrievals: Any = None,
        fresh: Iterable[str] | str = (),
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.run_id = run_id
        self.run_dir = self.workspace / "Work" / "runs" / run_id
        self.root = self.run_dir / MEMO_DIR
        self.replaying = replay
        self._skip_in_run = RUNTIME_OWNED | _RUN_BOOKKEEPING | frozenset(kept)
        self._lock = asyncio.Lock()
        self._source_roots = tuple(Path(root) for root in source_roots)
        self._frozen = frozenset(frozen_inputs)
        self._sources = self._source_digest(self._source_roots, self._frozen)
        # The version executing now, and where replays are reported.
        self.version = version
        self._retrievals = retrievals
        self._data = package_data_digest()
        self.store = RunStore(self.run_dir)
        # Steps whose records this execution does not use ("all": none is used).
        self._fresh: frozenset[str] | str = fresh if fresh == "all" else frozenset(fresh)
        self.skipped = 0
        self.executed = 0
        # (step, seconds) of the steps this execution ran.
        self.timings: list[tuple[str, float]] = []

    # A key -------------------------------------------------------------------

    def _source_digest(self, roots: Iterable[Path], kept: frozenset[str]) -> str:
        digest = hashlib.sha256()
        for row in _listing(self.workspace, skip=_NOT_SOURCES):
            digest.update(repr(row).encode())
        self._outside_sources(digest, roots, kept)
        return digest.hexdigest()

    def _outside_sources(self, digest: Any, roots: Iterable[Path], kept: frozenset[str]) -> None:
        """Add the sources outside the workspace and the frozen inputs to ``digest``."""

        for root in roots:
            for row in _listing(Path(root)):
                digest.update(repr((str(root), *row)).encode())
        # The Run's frozen inputs are sources too.  They may be frozen again
        # with the same content, so their content counts, not their times.
        for name in sorted(kept):
            entry = self.run_dir / name
            files = (
                [(name, entry)]
                if entry.is_file()
                else [
                    (f"{name}/{relative}", entry / relative)
                    for relative, _, _ in _listing(entry)
                ]
            )
            for relative, path in files:
                digest.update(relative.encode())
                digest.update(_sha(path.read_bytes()).encode())

    def read_basis(self) -> str:
        """What a model call's Tools could read now, as one digest.

        Every file a step may write (size and modification time), the sources
        outside the workspace and the content of the Run's frozen inputs.  A
        result whose call read files through Tools holds while this is the
        same as when the call first used a Tool.
        """

        digest = hashlib.sha256()
        # The scan already leaves out the Run's bookkeeping files.
        for relative, signature in sorted(self._scan().items()):
            digest.update(repr((relative, *signature)).encode())
        self._outside_sources(digest, self._source_roots, self._frozen)
        # What a pack's Tools read through ``reads`` (the store itself is kept out of the scan).
        digest.update(self.store.entries_digest().encode())
        return digest.hexdigest()

    def _frozen_digest(self) -> str:
        """The sources outside the workspace and the content of the Run's frozen inputs."""

        digest = hashlib.sha256()
        self._outside_sources(digest, self._source_roots, self._frozen)
        return digest.hexdigest()

    def pure_parts(self, *, step: Mapping[str, Any], definition: Any, implementation: Any,
                   arguments: Any) -> dict[str, Any]:
        """What a pure step's result depends on, each part as a digest."""

        definition_data = (
            definition.model_dump(mode="json") if hasattr(definition, "model_dump") else definition
        )
        plain = _plain(arguments)

        def digest(value: Any) -> str:
            return _sha(canonical_tool_arguments(value).encode("utf-8"))

        return {
            "definition": digest(definition_data),
            "code": f"version:{step['version']}" if step.get("version") else code_digest(implementation),
            "data": str(self._data),
            "arguments": (
                {str(name): digest(value) for name, value in plain.items()}
                if isinstance(plain, Mapping)
                else digest(plain)
            ),
            "reads": self.store.entries_digest(step.get("reads") or ()),
            "frozen": self._frozen_digest(),
            "journal": self._journal_digest(current_scope()),
            **({"files": self.files_digest(step["files"])} if step.get("files") else {}),
            **({"options": digest(step["options"])} if step.get("options") else {}),
        }

    def _base_dir(self) -> str | None:
        """``versions/v<n>`` of the version a revision is based on (the Run's ``revision.base_version``)."""

        try:
            started = json.loads((self.run_dir / "start-input.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        revision = started.get("revision") if isinstance(started, Mapping) else None
        base = revision.get("base_version") if isinstance(revision, Mapping) else None
        return f"versions/v{base}" if isinstance(base, int) and not isinstance(base, bool) else None

    def run_files(self, patterns: Iterable[str]) -> list[tuple[str, str | None]]:
        """The Run files a step names, each with the digest of its content (None: there is none).

        A pattern names a file or a folder (all the files in it), relative to
        the Run's directory; ``*`` and ``**`` match as ``Path.glob`` does;
        ``{base}/`` is the archived version a revision is based on.
        """

        base = self._base_dir()
        found: list[tuple[str, str | None]] = []
        for pattern in patterns:
            if pattern.startswith("{base}/"):
                if base is None:
                    found.append((pattern, None))
                    continue
                pattern = base + pattern[len("{base}"):]
            paths = sorted(self.run_dir.glob(pattern)) if any(c in pattern for c in "*?[") else [self.run_dir / pattern]
            files: list[Path] = []
            for path in paths:
                if path.is_dir():
                    files.extend(sorted(item for item in path.rglob("*") if item.is_file()))
                elif path.is_file():
                    files.append(path)
            if not files:
                found.append((pattern, None))
            for path in files:
                found.append((path.relative_to(self.run_dir).as_posix(), _file_sha(path)))
        return found

    def files_digest(self, patterns: Iterable[str]) -> str:
        return _sha(canonical_tool_arguments(self.run_files(patterns)).encode("utf-8"))

    def _journal_digest(self, scope: str) -> str:
        """The model's Tool calls so far in ``scope`` and the scopes inside it (what ``ctx.journal()`` reads there)."""

        rows = sorted(
            (
                [str(entry.get("conversation_id") or ""), int(entry.get("number") or 0), entry.get("tool"),
                 entry.get("arguments"), entry.get("state"), entry.get("result")]
                for entry in read_entries(self.run_dir)
                if not scope or str(entry.get("scope") or "") == scope or str(entry.get("scope") or "").startswith(f"{scope}/")
            ),
            key=lambda row: (row[0], row[1]),
        )
        return _sha(canonical_tool_arguments(rows).encode("utf-8"))

    @staticmethod
    def pure_key(task_id: str, parts: Mapping[str, Any]) -> str:
        return _sha(canonical_tool_arguments({"kind": "pure-step/v2", "task": task_id, **parts}).encode("utf-8"))

    def key(
        self,
        *,
        task_id: str,
        definition: Any,
        implementation: Any,
        arguments: Any,
    ) -> str:
        definition_data = (
            definition.model_dump(mode="json") if hasattr(definition, "model_dump") else definition
        )
        payload = {
            "task": task_id,
            "definition": definition_data,
            "code": code_digest(implementation),
            "data": self._data,
            "sources": self._sources,
            "arguments": _plain(arguments),
        }
        reads = getattr(implementation, "store_reads", ())
        if reads:
            # The names the step declares it reads from the Run's store.
            payload["reads"] = self.store.entries_digest(reads)
        return _sha(canonical_tool_arguments(payload).encode("utf-8"))

    def parts(self, *, definition: Any, implementation: Any, arguments: Any) -> dict[str, Any]:
        """A digest of each part of a step's key, kept with its record (``manyselves-pack why``)."""

        definition_data = (
            definition.model_dump(mode="json") if hasattr(definition, "model_dump") else definition
        )
        plain = _plain(arguments)

        def digest(value: Any) -> str:
            return _sha(canonical_tool_arguments(value).encode("utf-8"))[:16]

        parts = {
            "definition": digest(definition_data),
            "code": code_digest(implementation)[:16],
            "data": str(self._data)[:16],
            "sources": digest(self._sources),
            "arguments": (
                {str(name): digest(value) for name, value in plain.items()}
                if isinstance(plain, Mapping)
                else digest(plain)
            ),
        }
        reads = getattr(implementation, "store_reads", ())
        if reads:
            parts["reads"] = self.store.entries_digest(reads)[:16]
        return parts

    # Files -------------------------------------------------------------------

    def _scan(self) -> dict[str, tuple[int, int]]:
        """Every file a step may write, with size and mtime."""

        files: dict[str, tuple[int, int]] = {}
        for dirpath, dirnames, filenames in os.walk(self.workspace):
            parts = Path(dirpath).relative_to(self.workspace).parts
            dirnames[:] = [
                name for name in sorted(dirnames) if self._may_hold_step_files((*parts, name))
            ]
            for name in sorted(filenames):
                if name.startswith(".") or not self._may_hold_step_files((*parts, name)):
                    continue
                path = Path(dirpath) / name
                try:
                    stat = path.stat()
                except OSError:
                    continue
                files["/".join((*parts, name))] = (stat.st_size, stat.st_mtime_ns)
        return files

    def _may_hold_step_files(self, parts: tuple[str, ...]) -> bool:
        name = parts[-1]
        if name.startswith(".") or name == "__pycache__" or name.endswith((".tmp", ".memo-tmp")):
            # Half-written files: the runtime's own atomic saves, and ours.
            return False
        if parts[0] == "logs":
            return False
        if parts[0] != "Work" or len(parts) < 2:
            return True
        if parts[1] in _RUNTIME_WORK:
            return False
        if parts[1] != "runs" or len(parts) < 3:
            return True
        if parts[2] != self.run_id:
            return False
        return len(parts) < 4 or parts[3] not in self._skip_in_run

    def _blob(self, digest: str) -> Path:
        return self.root / "blobs" / digest[:2] / digest

    def _record_path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def _save(
        self,
        key: str,
        outcome: ToolInvocationOutcome,
        before: Mapping,
        after: Mapping,
        *,
        task_id: str | None = None,
        parts: Mapping[str, Any] | None = None,
        publishes: Mapping[str, Any] | None = None,
        step_id: str | None = None,
    ) -> None:
        writes: dict[str, str] = {}
        for relative, signature in after.items():
            if before.get(relative) == signature:
                continue
            path = self.workspace / relative
            digest = _file_sha(path)
            blob = self._blob(digest)
            if not blob.is_file():
                blob.parent.mkdir(parents=True, exist_ok=True)
                temporary = blob.with_suffix(".tmp")
                shutil.copyfile(path, temporary)
                os.replace(temporary, blob)
            writes[relative] = digest
        path = self._record_path(key)
        record = {
            "outcome": outcome.model_dump(mode="json"),
            "writes": writes,
            "removes": sorted(set(before) - set(after)),
            "version": self.version,
            **({"task": task_id} if task_id is not None else {}),
            **({"parts": dict(parts)} if parts is not None else {}),
            **({"publishes": dict(publishes), "step": step_id} if publishes else {}),
        }
        # The same key ran before: the step ran again only because an earlier
        # step did (``manyselves-pack why`` says so).
        first = self._first_version(path)
        if first is not None and first != self.version:
            record["first_version"] = first
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)

    @staticmethod
    def _first_version(path: Path) -> int | None:
        try:
            earlier = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(earlier, Mapping):
            return None
        first = earlier.get("first_version", earlier.get("version"))
        return first if isinstance(first, int) else None

    def _restore(self, key: str) -> tuple[ToolInvocationOutcome, int | None] | None:
        """Write a recorded step's files back; its outcome and the version that ran it."""

        try:
            record = json.loads(self._record_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        writes: Mapping[str, str] = record.get("writes") or {}
        publishes: Mapping[str, Any] = record.get("publishes") or {}
        if not all(self._blob(digest).is_file() for digest in writes.values()):
            return None
        if not all(self.store.has(ref) for ref in publishes.values()):
            return None
        for relative, digest in writes.items():
            target = self.workspace / relative
            if _holds(target, digest):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".memo-tmp")
            shutil.copyfile(self._blob(digest), temporary)
            os.replace(temporary, target)
        for relative in record.get("removes") or ():
            (self.workspace / relative).unlink(missing_ok=True)
        for name, ref in publishes.items():
            self.store.publish(name, StoredRef.of(ref), by=str(record.get("step") or ""), scope="", version=self.version)
        outcome = ToolInvocationOutcome.model_validate(record["outcome"]).model_copy(
            update={"reused": True}
        )
        version = record.get("version")
        return outcome, version if isinstance(version, int) else None

    def report(self) -> None:
        """Say how many steps this execution skipped and executed."""

        logger.info(
            "run {}: {} program steps skipped, {} executed",
            self.run_id,
            self.skipped,
            self.executed,
        )
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / "last-execution.json").write_text(
                json.dumps(
                    {
                        "skipped": self.skipped,
                        "executed": self.executed,
                        "steps": [[task, round(seconds, 2)] for task, seconds in self.timings],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    # A step ------------------------------------------------------------------

    @staticmethod
    def _definition(adapter: Any) -> Any:
        return getattr(adapter, "definition", None)

    def _uses_record(self, task_id: str) -> bool:
        return self._fresh != "all" and task_id not in self._fresh

    def _pure_path(self, key: str) -> Path:
        return self.root / PURE_DIR / key[:2] / f"{key}.json"

    def _restore_pure(self, key: str) -> tuple[ToolInvocationOutcome, int | None] | None:
        try:
            record = json.loads(self._pure_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        artifacts: Mapping[str, str] = record.get("artifacts") or {}
        publishes: Mapping[str, Any] = record.get("publishes") or {}
        output = (record.get("outcome") or {}).get("output")
        refs = [*publishes.values(), *([output] if is_ref(output) else [])]
        if not all(self.store.has_blob(sha) for sha in artifacts.values()) or not all(self.store.has(ref) for ref in refs):
            return None
        for relative, sha in artifacts.items():
            target = self.workspace / relative
            data = self.store.get_blob(sha)
            if _holds(target, _sha(data)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".memo-tmp")
            temporary.write_bytes(data)
            os.replace(temporary, target)
        for relative in record.get("removes") or ():
            (self.workspace / relative).unlink(missing_ok=True)
        for name, ref in publishes.items():
            self.store.publish(name, StoredRef.of(ref), by=str(record.get("step") or ""), scope=str(record.get("scope") or ""),
                               version=self.version)
        outcome = ToolInvocationOutcome.model_validate(record["outcome"]).model_copy(update={"reused": True})
        version = record.get("version")
        return outcome, version if isinstance(version, int) else None

    def _save_pure(self, key: str, *, task_id: str, step: Mapping[str, Any], outcome: ToolInvocationOutcome,
                   recorded: Any, parts: Mapping[str, Any], seconds: float, removes: Iterable[str] = ()) -> None:
        path = self._pure_path(key)
        record = {
            "kind": "pure",
            "task": task_id,
            "step": step.get("id"),
            "version": self.version,
            "outcome": outcome.model_dump(mode="json"),
            "publishes": dict(recorded.publishes),
            "artifacts": dict(recorded.artifacts),
            **({"removes": list(removes)} if removes else {}),
            "seconds": round(seconds, 3),
            "parts": {name: (value[:16] if isinstance(value, str) else value) for name, value in parts.items()},
        }
        first = self._first_version(path)
        if first is not None and first != self.version:
            record["first_version"] = first
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)

    async def _invoke_pure(self, adapter: Any, arguments: Any, *, task_id: str, step: Mapping[str, Any],
                           implementation: Any) -> ToolInvocationOutcome:
        """A pure step: replayed by its own key, whatever ran before it; it never stops the others replaying."""

        async with self._lock:
            parts = self.pure_parts(step=step, definition=self._definition(adapter), implementation=implementation,
                                    arguments=arguments)
            key = self.pure_key(task_id, parts)
            # What it read, file by file, as it was before it ran (``manyselves-pack why`` names the one that changed).
            read_files = (
                {relative: (sha[:16] if sha else "absent") for relative, sha in self.run_files(step["files"])}
                if step.get("files") else None
            )
            if self._uses_record(task_id):
                restored = self._restore_pure(key)
                if restored is not None:
                    outcome, source_version = restored
                    self.skipped += 1
                    if self._retrievals is not None:
                        self._retrievals.record(
                            step=task_id,
                            rule=PROGRAM_STEP_REPLAY,
                            source_version=source_version,
                            detail={"tool_id": getattr(self._definition(adapter), "id", None), "pure": True},
                        )
                    return outcome
            started = time.monotonic()
            # A step that reads the Run's files writes there too: what it changed is kept as its deliverables.
            before = self._scan() if step.get("files") else None
            with recording() as recorded:
                outcome = adapter.invoke(arguments, task_id=task_id)
                if inspect.isawaitable(outcome):
                    outcome = await outcome
            self.executed += 1
            seconds = time.monotonic() - started
            if isinstance(outcome, ToolInvocationOutcome) and outcome.status == "ok":
                try:
                    removes: list[str] = []
                    if before is not None:
                        after = self._scan()
                        for relative, signature in after.items():
                            if before.get(relative) != signature:
                                recorded.artifacts[relative] = self.store.put_blob((self.workspace / relative).read_bytes())
                        removes = sorted(set(before) - set(after))
                    self._save_pure(key, task_id=task_id, step=step, outcome=outcome, recorded=recorded,
                                    parts={**parts, "files": read_files} if read_files is not None else parts,
                                    seconds=seconds, removes=removes)
                except OSError:
                    logger.exception("run {}: step {} was not recorded", self.run_id, task_id)
            self.timings.append((task_id, seconds))
            return outcome

    async def invoke(self, adapter: Any, arguments: Any, *, task_id: str) -> ToolInvocationOutcome:
        implementation = getattr(getattr(adapter, "tool", None), "_implementation", adapter)
        step = getattr(implementation, "pure_step", None)
        if isinstance(step, Mapping):
            return await self._invoke_pure(adapter, arguments, task_id=task_id, step=step,
                                           implementation=implementation)
        key = self.key(
            task_id=task_id,
            definition=self._definition(adapter),
            implementation=implementation,
            arguments=arguments,
        )
        async with self._lock:
            if self.replaying and not self._uses_record(task_id):
                logger.info("run {}: step {} runs fresh; it and every later step run again", self.run_id, task_id)
                self.replaying = False
            if self.replaying:
                restored = self._restore(key)
                if restored is not None:
                    outcome, source_version = restored
                    self.skipped += 1
                    if self._retrievals is not None:
                        self._retrievals.record(
                            step=task_id,
                            rule=PROGRAM_STEP_REPLAY,
                            source_version=source_version,
                            detail={"tool_id": getattr(self._definition(adapter), "id", None)},
                        )
                    return outcome
                logger.info(
                    "run {}: step {} changed; it and every later step run again",
                    self.run_id,
                    task_id,
                )
                self.replaying = False
            started = time.monotonic()
            before = self._scan()
            with recording() as recorded:
                outcome = adapter.invoke(arguments, task_id=task_id)
                if inspect.isawaitable(outcome):
                    outcome = await outcome
            self.executed += 1
            if isinstance(outcome, ToolInvocationOutcome) and outcome.status == "ok":
                try:
                    parts = self.parts(
                        definition=self._definition(adapter),
                        implementation=implementation,
                        arguments=arguments,
                    )
                    self._save(key, outcome, before, self._scan(), task_id=task_id, parts=parts,
                               publishes=recorded.publishes, step_id=getattr(implementation, "store_step", None))
                except OSError:
                    logger.exception("run {}: step {} was not recorded", self.run_id, task_id)
            self.timings.append((task_id, time.monotonic() - started))
            return outcome


class MemoizedTool:
    """A Tool adapter whose steps go through a Run's step memo."""

    def __init__(self, adapter: Any, memo: RunStepMemo) -> None:
        self._adapter = adapter
        self._memo = memo
        self.definition = getattr(adapter, "definition", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)

    async def invoke(self, arguments: Any, *, task_id: str) -> ToolInvocationOutcome:
        return await self._memo.invoke(self._adapter, arguments, task_id=task_id)


__all__ = [
    "MEMO_DIR",
    "PURE_DIR",
    "STORE_DIR",
    "RUNTIME_OWNED",
    "MemoizedTool",
    "RunStepMemo",
    "code_digest",
    "implementation_modules",
    "module_closure",
    "package_data_digest",
]
