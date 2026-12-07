"""A pack: one Capability written in Python and prompt files.

``PACK = Pack(...)`` in a capability's ``pack.py`` names its entry flows,
agents, outputs and interactions, and what starting an entry, executing a
Run again and executing a Run at all do besides the flow (``start``,
``rerun``, ``run_context``).  The compiler (``packkit.compiler``)
turns it into the same definitions a ``capability.yaml`` loads, and the
existing workflow compiler makes the plans; ``Pack(...)`` called with a
workspace builds its runtime binding (``packkit.bridge``).
"""

from __future__ import annotations

import inspect
import shutil
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from .errors import Site, caller_site
from .types import BusinessError

if TYPE_CHECKING:
    from .flow import Flow


@dataclass(frozen=True)
class Agent:
    """A model identity.  ``tools`` / ``accepts`` / ``produces`` are filled in by the compiler."""

    id: str
    instructions: str  # md path relative to the pack, e.g. "agents/document-reviewer.md"
    model: str = "inherit"
    profile: str | None = None
    conversation_mode: str = "task"
    limits: Mapping[str, Any] = field(default_factory=dict)
    site: Site = field(default_factory=caller_site, compare=False, repr=False)


@dataclass(frozen=True)
class Output:
    id: str
    label: str
    type: Any = None
    kind: Literal["value", "artifact", "json"] = "value"
    description: str = ""
    site: Site = field(default_factory=caller_site, compare=False, repr=False)


@dataclass(frozen=True)
class Interaction:
    id: str
    title: str
    type: Any
    kind: Literal["form", "decision", "confirmation"] = "form"
    submit_label: str = "提交"
    description: str = ""
    site: Site = field(default_factory=caller_site, compare=False, repr=False)


@dataclass(frozen=True)
class LegacyYaml:
    """Migration: the old YAML definitions and the new code in one pack.

    ``capability_file`` (relative to the pack) is the old ``capability.yaml``
    renamed; its definitions join the pack's registry, its Tools keep their
    implementations (``tool_implementations(workspace, services)``; None once
    no Tool is left in the YAML, only the agents, tasks and contracts the
    model reads and submits), and the entrypoints still written in YAML start
    and run again with its own hooks.

    A subtree is written in Python before the YAML above it: ``called`` names
    the flows kept under their YAML workflow ids, those the YAML workflows
    still call by id and those the run page and the recordings know by it
    (``Pack.named_flows`` keeps them once the YAML is gone).
    Each is compiled under its own id, and every call to it, from the YAML or
    from Python, reaches that one workflow: a Python call is a subworkflow of
    it, an ``each`` over it a map of it.  A flow of one parameter with an
    ``input_variable`` reads it there (the YAML caller's
    ``child_input_variable``); any other reads each parameter under its own
    name: a YAML map's item workflow ``item`` and ``item_key`` (its map's
    ``key_input_variable``; key the item's conversations by it), a
    subworkflow the variables its caller passes.
    """

    capability_file: str
    tool_implementations: Callable[[Path, Any], Mapping[str, Callable[[Any], Any]]] | None = None
    start_input: Callable[[Path], Callable[[str, str, Any], dict[str, Any]]] | None = None
    rerun_input: Callable[[Path], Callable[..., dict[str, Any]]] | None = None
    entrypoints: Sequence[str] = ()
    frozen_inputs: Sequence[str] = ()
    called: Sequence[Flow] = ()


# Which version of each other Run a Run took data from (``StartContext.use_run``).
SOURCES_FILE = "sources.json"


class StartContext:
    """What ``Pack.start`` may do before a Run of an entry starts: read the project, freeze inputs."""

    def __init__(self, *, run_id: str, entry: str, workspace: Path, run_dir: Path, again: bool = False) -> None:
        self.run_id = run_id
        self.entry = entry
        self.workspace = Path(workspace)
        self.run_dir = Path(run_dir)
        # True when the Run is executed again in place: frozen inputs are kept as they were.
        self.again = again

    def use_run(self, run_id: str, *, frozen: bool = False) -> int | None:
        """Note that this Run takes data from another Run, and return the version it takes.

        Kept in this Run's ``sources.json`` (``{run id: version}``), which is
        archived with each version: every version of this Run says which
        version of each source it copied.  Executed again in place, a Run
        copies its source as it is then and notes that version; a Run whose
        copy is a frozen input (``frozen=True``) keeps the copy, and notes
        again the version its previous version noted (nothing, when that
        version noted none).
        """

        import json

        from manyselves.runtime.generic_binding import run_version

        if frozen and self.again:
            version = self._noted_before(run_id)
            if version is None:
                return None
        else:
            version = run_version(self.workspace / "Work" / "runs" / run_id)
        path = self.run_dir / SOURCES_FILE
        try:
            noted = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            noted = {}
        noted[run_id] = version
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(noted, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        return version

    def _noted_before(self, run_id: str) -> int | None:
        import json

        from manyselves.runtime.generic_binding import run_version

        previous = self.run_dir / "versions" / f"v{run_version(self.run_dir) - 1}" / SOURCES_FILE
        try:
            version = json.loads(previous.read_text(encoding="utf-8")).get(run_id)
        except (OSError, ValueError, AttributeError):
            return None
        return version if isinstance(version, int) else None

    def run_status(self, run_id: str) -> str | None:
        import json

        path = self.workspace / "Work" / "runs" / run_id / "runtime-state.json"
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("status")
        except (OSError, ValueError):
            return None

    def project_file(self, relative: str) -> Path:
        root = self.workspace.resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.exists():
            raise BusinessError(f"项目里没有这个文件：{relative}")
        return path

    def freeze(self, relative: str, *, as_name: str | None = None, into: str = "inputs") -> str:
        """Copy a project file into the Run's folder ``into``; executed again, a copy already there stays."""

        source = self.project_file(relative)
        name = as_name or source.name
        target = self.run_dir / into / name
        if not (self.again and target.exists()):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return name

    def freeze_dir(self, relative: str, *, as_name: str) -> str:
        source = self.project_file(relative)
        target = self.run_dir / "inputs" / as_name
        if not (self.again and target.exists()):
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
        return as_name

    def frozen(self, name: str) -> Path:
        return self.run_dir / "inputs" / name

    def freeze_project(self, *scopes: str):
        """Freeze every file under the project's folders ``scopes`` for this Run, once, by content.

        The Run reads the views under ``frozen-project/`` (``manyselves.runtime.input_snapshot``),
        so a project file changed after the start does not reach it.
        """

        from manyselves.runtime.input_snapshot import RunInputSnapshotStore

        return RunInputSnapshotStore(self.workspace).freeze(self.run_id, scopes)


class RerunContext(StartContext):
    """What ``Pack.rerun`` may do before a Run is executed again in place as its next version.

    ``archive`` is the version just archived (``versions/v<n>``), which kept
    the Run's files but the frozen inputs (``Pack.frozen_inputs``, still in
    ``run_dir``); ``previous`` holds the run variables that version started
    with (the entry's keyword-only parameters), ``request`` the request as
    ``Pack.start`` gave it again.
    """

    def __init__(self, *, run_id: str, entry: str, workspace: Path, run_dir: Path, archive: Path,
                 previous: Mapping[str, Any], request: Any) -> None:
        super().__init__(run_id=run_id, entry=entry, workspace=workspace, run_dir=run_dir, again=True)
        self.archive = Path(archive)
        self.previous = dict(previous)
        self.request = request

    @property
    def base_version(self) -> int:
        """The number of the version just archived, the one this version is executed after."""

        digits = self.archive.name.removeprefix("v")
        if not digits.isdigit():
            raise BusinessError(f"不是版本目录：{self.archive.name}")
        return int(digits)


@dataclass(frozen=True)
class Choice:
    """An organisation choice point: interchangeable flows with the same signature.

    A flow calls the choice like a flow; the compiler puts in the option the
    pack (or the project) selected, so the plan holds only that one.
    """

    id: str
    options: Mapping[str, Flow]
    default: str
    description: str = ""
    site: Site = field(default_factory=caller_site, compare=False, repr=False)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .compiler.trace import current_trace

        trace = current_trace()
        if trace is None:
            return self.options[self.default](*args, **kwargs)
        return trace.choose(self, args, kwargs)


@dataclass(frozen=True)
class Pack:
    id: str
    version: str
    description: str
    entrypoints: Sequence[Flow]
    agents: Sequence[Agent] = ()
    outputs: Sequence[Output] = ()
    interactions: Sequence[Interaction] = ()
    libraries: Sequence[str] = ("standard",)
    recovery: str = "typed-turn-recovery"
    # Before a Run of an entry starts (and, with ``ctx.again``, before it is executed again): check the
    # request and freeze inputs; ``BusinessError`` turns it away.  What it returns, when not None, is the
    # request the flow reads (a public form's value made the entry's request, say).
    start: Callable[[StartContext, Any], Any] | None = None
    # Before a Run of an entry with run variables (its keyword-only parameters) is executed again in place:
    # the run variables of the new version, None unless given here, from ``values`` (what the person asks this
    # version to change; None for a plain rerun) and the previous version's (``ctx.previous``).
    # ``BusinessError`` turns it away and the archived version is restored.  None, or an entry without run
    # variables: a rerun keeps the previous run variables and takes no values.
    rerun: Callable[[RerunContext, Any], Mapping[str, Any] | None] | None = None
    # Around each execution of a Run (a start, a resume, a rerun): a context every step and turn of the Run
    # executes in (the section tree the Run persisted, say).
    run_context: Callable[[Path], Callable[[str], AbstractContextManager[Any]]] | None = None
    frozen_inputs: Sequence[str] = ("inputs",)
    # Flows compiled once under their own id, which every call to them and every ``each`` over them reaches
    # (``LegacyYaml.called`` without the YAML): a pack written from YAML keeps the workflow ids the run page,
    # the recordings and the Runs executed again know its flows and a map's items by.  Any other flow a
    # flow calls is a workflow of the caller's (``<pack id>/<flow id>``, an ``each`` a copy per call).
    named_flows: Sequence[Flow] = ()
    legacy: LegacyYaml | None = None
    # What an item's program error does to an ``each`` (runtime S4): "strict" stops it (a bug is not an
    # item's outcome; the Run fails and can resume), "legacy" keeps it among the items' errors as YAML
    # packs did.  None: "legacy" while the pack has ``legacy`` YAML, "strict" after.
    map_failures: Literal["legacy", "strict"] | None = None
    choices: Sequence[Choice] = ()
    # Selected option of each choice point; missing ones take the choice's default.
    strategies: Mapping[str, str] = field(default_factory=dict)
    # Entries whose Runs the application is not told about when they stop (no notice, no automatic resume).
    unreported: Sequence[str] = ()
    # Per entry, the field of its result that names a file of the project: listed among the Run's outputs.
    output_files: Mapping[str, str] = field(default_factory=dict)
    # Record the Tool calls of model turns, so a turn executed again replays them (``tool_journal``).
    journal_tools: bool = True
    # ``module:factory`` of the capability's runtime binding when it is not this pack's own: in a
    # migration whose YAML entrypoints keep a binding of their own, a factory that routes each
    # entrypoint to its binding (calling the pack for the pack's).  None: the pack.
    runtime: str | None = None
    module: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        if not self.module:
            frame = inspect.currentframe()
            caller = frame.f_back.f_back if frame and frame.f_back else None
            object.__setattr__(self, "module", caller.f_globals.get("__name__", "") if caller else "")

    @property
    def root(self) -> Path:
        import importlib

        module = importlib.import_module(self.module)
        return Path(module.__file__ or ".").resolve().parent

    # Implemented by packkit ------------------------------------------------------
    def load(self, **options: Any):
        """The capability definition and registry, as ``load_capability`` gives them."""

        from .bridge import PackCapabilitySource

        return PackCapabilitySource(self, **options).load()

    def build(self, **options: Any):
        from .compiler import build

        return build(self, **options)

    def __call__(self, *, workspace: Path, services: Any, **options: Any):
        from .bridge import build_runtime_binding

        return build_runtime_binding(self, workspace=workspace, services=services, **options)

    build_runtime_binding = __call__


__all__ = ["Agent", "Choice", "Interaction", "LegacyYaml", "Output", "Pack", "RerunContext", "StartContext"]
