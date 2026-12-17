"""Adapters that run an off-the-shelf coding-agent CLI as one runtime step.

The runtime treats each CLI (Codex CLI, Claude Code, or a stub used in tests)
as an opaque worker: it is given a prompt and a working directory, and it
leaves files behind plus a stream of JSON events.  An adapter knows only how
to build the command line, which environment variables the CLI needs, and how
to read token usage out of the event stream.  Everything else (isolation,
journaling, budgets, checks) belongs to the runtime, not to the adapter.
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel


class CliUsage(BaseModel):
    """Token usage reported by one CLI run, normalised across vendors."""

    input_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_output_tokens: int = 0
    turns: int = 0
    cost_usd: float | None = None
    reported: bool = False

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: CliUsage) -> CliUsage:
        cost = None if self.cost_usd is None and other.cost_usd is None else (self.cost_usd or 0.0) + (other.cost_usd or 0.0)
        return CliUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            cached_input_tokens=self.cached_input_tokens + other.cached_input_tokens,
            cache_write_input_tokens=self.cache_write_input_tokens + other.cache_write_input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            reasoning_output_tokens=self.reasoning_output_tokens + other.reasoning_output_tokens,
            turns=self.turns + other.turns,
            cost_usd=cost,
            reported=self.reported or other.reported,
        )


def iter_events(path: Path) -> Iterable[dict[str, Any]]:
    """Yield JSON objects from a JSON-lines file, skipping lines that are not JSON."""
    if not path.exists():
        return
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                yield value


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def codex_usage(path: Path) -> CliUsage:
    """Sum ``turn.completed`` usage from ``codex exec --json`` output."""
    total = CliUsage()
    for event in iter_events(path):
        if event.get("type") != "turn.completed":
            continue
        usage = event.get("usage") or {}
        total = total.add(CliUsage(
            input_tokens=_int(usage.get("input_tokens")),
            cached_input_tokens=_int(usage.get("cached_input_tokens")),
            cache_write_input_tokens=_int(usage.get("cache_write_input_tokens")),
            output_tokens=_int(usage.get("output_tokens")),
            reasoning_output_tokens=_int(usage.get("reasoning_output_tokens")),
            turns=1,
            reported=True,
        ))
    return total


def claude_usage(path: Path) -> CliUsage:
    """Read the final ``result`` event of ``claude -p --output-format stream-json``.

    Claude Code reports uncached input, cache reads and cache writes as
    separate counters; ``input_tokens`` here is their sum so that it means the
    same thing as Codex's ``input_tokens`` (all input, cached included).
    """
    total = CliUsage()
    for event in iter_events(path):
        if event.get("type") != "result":
            continue
        usage = event.get("usage") or {}
        uncached = _int(usage.get("input_tokens"))
        read = _int(usage.get("cache_read_input_tokens"))
        write = _int(usage.get("cache_creation_input_tokens"))
        cost = event.get("total_cost_usd")
        total = total.add(CliUsage(
            input_tokens=uncached + read + write,
            cached_input_tokens=read,
            cache_write_input_tokens=write,
            output_tokens=_int(usage.get("output_tokens")),
            turns=_int(event.get("num_turns")),
            cost_usd=float(cost) if isinstance(cost, (int, float)) else None,
            reported=True,
        ))
    return total


USAGE_PARSERS = {"codex": codex_usage, "claude": claude_usage}


class CliAdapter(Protocol):
    name: str

    def command(self) -> list[str]: ...

    def stdin(self, prompt: str) -> bytes: ...

    def env_keys(self) -> Sequence[str]: ...

    def usage(self, events: Path) -> CliUsage: ...

    def fingerprint(self) -> dict[str, Any]: ...

    def with_subagents(self, enabled: bool) -> CliAdapter: ...


# Variables most CLIs need on Windows to start at all; harmless elsewhere.
WINDOWS_ENV_KEYS = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "PROGRAMFILES", "PROGRAMDATA")


@dataclass(slots=True)
class CodexExecAdapter:
    """``codex exec`` in non-interactive JSON mode.

    ``executable`` is the argument prefix that starts the CLI, for example
    ``["codex"]`` or, on Windows, ``["node", ".../@openai/codex/bin/codex.js"]``.
    ``writable_roots`` are passed with ``--add-dir`` so the sandboxed CLI can
    reach the runtime's tool gateway; check that the installed CLI version
    accepts this flag before relying on it.
    """

    model: str
    executable: Sequence[str] = ("codex",)
    reasoning_effort: str | None = "medium"
    sandbox: str = "workspace-write"
    writable_roots: Sequence[str] = ()
    extra_args: Sequence[str] = ()
    subagents: bool | None = None
    name: str = "codex"
    extra_env: Sequence[str] = ("OPENAI_API_KEY", "CODEX_HOME")

    def command(self) -> list[str]:
        cmd = [*self.executable, "exec", "--skip-git-repo-check", "--ephemeral", "-s", self.sandbox, "-m", self.model]
        if self.reasoning_effort:
            cmd += ["-c", f'model_reasoning_effort="{self.reasoning_effort}"']
        if self.subagents is not None:
            # Codex's own sub-agents are on by default in recent releases (config key ``agents.enabled``).
            cmd += ["-c", f"agents.enabled={'true' if self.subagents else 'false'}"]
        for root in self.writable_roots:
            cmd += ["--add-dir", str(root)]
        return [*cmd, *self.extra_args, "--json", "-"]

    def stdin(self, prompt: str) -> bytes:
        return prompt.encode("utf-8")

    def env_keys(self) -> Sequence[str]:
        return (*self.extra_env, *WINDOWS_ENV_KEYS)

    def usage(self, events: Path) -> CliUsage:
        return codex_usage(events)

    def fingerprint(self) -> dict[str, Any]:
        return {"cli": self.name, "model": self.model, "effort": self.reasoning_effort, "sandbox": self.sandbox,
                "subagents": self.subagents, "extra": list(self.extra_args)}

    def with_subagents(self, enabled: bool) -> CodexExecAdapter:
        return replace(self, subagents=enabled)


@dataclass(slots=True)
class ClaudeCodeAdapter:
    """``claude -p`` with streamed JSON output."""

    model: str
    executable: Sequence[str] = ("claude",)
    permission_mode: str = "acceptEdits"
    allowed_tools: Sequence[str] = ()
    writable_roots: Sequence[str] = ()
    extra_args: Sequence[str] = ()
    subagents: bool | None = None
    name: str = "claude"
    extra_env: Sequence[str] = ("ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR")

    def command(self) -> list[str]:
        cmd = [*self.executable, "-p", "--output-format", "stream-json", "--verbose", "--model", self.model, "--permission-mode", self.permission_mode]
        if self.allowed_tools:
            cmd += ["--allowedTools", ",".join(self.allowed_tools)]
        if self.subagents is False:
            # Claude Code delegates to sub-agents through its Agent tool.
            cmd += ["--disallowedTools", "Agent"]
        for root in self.writable_roots:
            cmd += ["--add-dir", str(root)]
        return [*cmd, *self.extra_args]

    def stdin(self, prompt: str) -> bytes:
        return prompt.encode("utf-8")

    def env_keys(self) -> Sequence[str]:
        return (*self.extra_env, *WINDOWS_ENV_KEYS)

    def usage(self, events: Path) -> CliUsage:
        return claude_usage(events)

    def fingerprint(self) -> dict[str, Any]:
        return {"cli": self.name, "model": self.model, "permission_mode": self.permission_mode, "tools": list(self.allowed_tools),
                "subagents": self.subagents, "extra": list(self.extra_args)}

    def with_subagents(self, enabled: bool) -> ClaudeCodeAdapter:
        return replace(self, subagents=enabled)


@dataclass(slots=True)
class CommandAdapter:
    """Any command that reads the prompt on stdin and prints JSON events.

    Used for stub CLIs in tests and for CLIs without a dedicated adapter.
    ``usage_format`` names which parser reads its events.
    """

    argv: Sequence[str]
    usage_format: str = "codex"
    name: str = "command"
    extra_env: Sequence[str] = field(default_factory=tuple)

    def command(self) -> list[str]:
        return list(self.argv)

    def stdin(self, prompt: str) -> bytes:
        return prompt.encode("utf-8")

    def env_keys(self) -> Sequence[str]:
        return (*self.extra_env, *WINDOWS_ENV_KEYS)

    def usage(self, events: Path) -> CliUsage:
        return USAGE_PARSERS[self.usage_format](events)

    def fingerprint(self) -> dict[str, Any]:
        return {"cli": self.name, "argv": [os.path.basename(a) if os.path.isabs(a) else a for a in self.argv], "usage": self.usage_format}

    def with_subagents(self, enabled: bool) -> CommandAdapter:
        return self
