"""Where a pack's source says something wrong, and how that is reported.

Every problem the compiler finds has a code (``PK001`` ...), the file and
line it is about, the line itself and a hint how to change it, printed as::

    <path>:<line>: [PK010] <what is wrong>
        <the line of source>
      提示：<how to change it>
"""

from __future__ import annotations

import inspect
import linecache
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Any, Literal

PACKKIT_DIR = Path(__file__).resolve().parent

Level = Literal["error", "warning", "info"]

# The level of each code; the meaning is in docs (03 §7.1).
LEVELS: dict[str, Level] = {
    **{f"PK{number:03d}": "error" for number in range(1, 34)},
    "PK006": "warning",
    "PK022": "warning",
    "PK027": "warning",
    "PK028": "info",
}


@dataclass(frozen=True)
class Site:
    """A place in a pack's source."""

    file: str
    line: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}"

    @property
    def text(self) -> str:
        return linecache.getline(self.file, self.line).rstrip("\n")

    def relative(self, root: Path | None = None) -> str:
        path = Path(self.file)
        for base in (root, Path.cwd()):
            if base is None:
                continue
            try:
                return f"{path.resolve().relative_to(Path(base).resolve())}:{self.line}"
            except ValueError:
                continue
        return f"{self.file}:{self.line}"


UNKNOWN = Site("<unknown>", 0)


def site_of(obj: Any) -> Site:
    """Where a function or class is defined."""

    target = inspect.unwrap(obj) if callable(obj) else obj
    try:
        file = inspect.getsourcefile(target) or "<unknown>"
        _lines, line = inspect.getsourcelines(target)
    except (OSError, TypeError):
        return UNKNOWN
    return Site(str(Path(file).resolve()), line)


def caller_site(skip_packkit: bool = True) -> Site:
    """The first frame outside packkit (and outside the standard library)."""

    frame: FrameType | None = inspect.currentframe()
    while frame is not None:
        file = Path(frame.f_code.co_filename)
        try:
            inside = file.resolve().is_relative_to(PACKKIT_DIR)
        except OSError:
            inside = False
        if not (skip_packkit and inside) and not file.name.startswith("<") and "importlib" not in str(file):
            return Site(str(file.resolve()), frame.f_lineno)
        frame = frame.f_back
    return UNKNOWN


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    site: Site = UNKNOWN
    hint: str = ""

    @property
    def level(self) -> Level:
        return LEVELS.get(self.code, "error")

    def render(self, root: Path | None = None) -> str:
        lines = [f"{self.site.relative(root)}: [{self.code}] {self.message}"]
        if self.site.line and self.site.text.strip():
            lines.append(f"    {self.site.text.strip()}")
        if self.hint:
            lines.append(f"  提示：{self.hint}")
        return "\n".join(lines)


class PackDefinitionError(Exception):
    """The pack cannot be compiled; ``diagnostics`` says where and why."""

    def __init__(self, code: str, message: str, site: Site | None = None, hint: str = "") -> None:
        self.diagnostics = [Diagnostic(code, message, site or caller_site(), hint)]
        super().__init__(self.diagnostics[0].render())

    @property
    def code(self) -> str:
        return self.diagnostics[0].code

    @classmethod
    def many(cls, diagnostics: list[Diagnostic]) -> PackDefinitionError:
        error = cls.__new__(cls)
        error.diagnostics = list(diagnostics)
        Exception.__init__(error, "\n".join(item.render() for item in diagnostics))
        return error


class TraceError(PackDefinitionError):
    """A flow did something with a value that only exists when the Run executes."""


class PackRuntimeError(RuntimeError):
    """A pack's code broke a rule packkit enforces while the Run executes (a program error)."""


__all__ = [
    "Diagnostic",
    "PackDefinitionError",
    "PackRuntimeError",
    "Site",
    "TraceError",
    "caller_site",
    "site_of",
]
