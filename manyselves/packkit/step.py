"""``@step``: one deterministic thing the program does."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .context import StepContext
from .declared import Declared
from .errors import PackDefinitionError


class Step(Declared):
    kind = "step"

    def __init__(
        self,
        fn: Callable[..., Any],
        *,
        id: str | None,  # noqa: A002
        publishes: str | None,
        reads: Sequence[str],
        version: str | None,
        legacy_files: bool,
        files: Sequence[str] = (),
    ) -> None:
        super().__init__(fn, id=id)
        self.publishes = publishes
        self.reads = tuple(reads)
        self.version = version
        self.legacy_files = legacy_files
        # Migration: the Run's files a legacy step reads (``run_files``); with them it is replayed by their content.
        self.files = run_files(self, files)
        if self.files and not legacy_files:
            raise PackDefinitionError("PK034", f"步骤 {self.id} 写了 files，却不是旧文件步骤", self.site,
                                      "files 只给 legacy_files=True 的步骤：纯步骤从仓库读（reads）。")

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .compiler.trace import current_trace

        trace = current_trace()
        if trace is None:
            return self.fn(*args, **kwargs)
        return trace.call(self, args, kwargs)


def step(
    fn: Callable[..., Any] | None = None,
    *,
    id: str | None = None,  # noqa: A002
    publishes: str | None = None,
    reads: Sequence[str] = (),
    version: str | None = None,
    legacy_files: bool = False,
    files: Sequence[str] = (),
) -> Any:
    """A program step.

    ``files`` (migration, with ``legacy_files=True``): every file of the Run
    the step reads, relative to the Run's directory; ``*`` matches within a
    name, ``**`` any number of folders, and ``{base}/`` is the version a
    revision is based on (``versions/v<n>``, the ``base_version`` of the
    Run's ``revision``).  A step that names them is replayed by its own key,
    like a pure step: its code, arguments and the content of these files
    (a missing one counts too), whatever ran before it; the files it writes
    are kept in the Run's store and written back when it is replayed.  A
    legacy step without them is replayed only while no step before it ran.
    """

    def wrap(target: Callable[..., Any]) -> Step:
        return Step(target, id=id, publishes=publishes, reads=reads, version=version, legacy_files=legacy_files,
                    files=files)

    return wrap(fn) if fn is not None else wrap


def run_files(declared: Declared, files: Sequence[str]) -> tuple[str, ...]:
    """The Run files a declaration names, checked: relative, inside the Run, ``{base}/`` only first."""

    found: list[str] = []
    for pattern in files:
        text = str(pattern).strip()
        parts = text.split("/")
        if (not text or text.startswith("/") or "\\" in text or ".." in parts
                or any("{" in part for part in parts[1:]) or ("{" in parts[0] and parts[0] != "{base}")):
            raise PackDefinitionError("PK034", f"{declared.id} 的 files 写法不对：{pattern}", declared.site,
                                      "相对运行目录写，不用 .. 和绝对路径；上一版归档写成 {base}/...")
        found.append(text)
    return tuple(dict.fromkeys(found))


__all__ = ["Step", "StepContext", "run_files", "step"]
