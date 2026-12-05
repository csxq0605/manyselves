"""What the pack tells the model in its turns: each turn's objective and requirements, each agent's instructions.

The checks that hold printed text and Skills against the instructions
(copied text, the comparison of Skills) read them here, as the compiled
pack gives them to the model: a turn's prompt file with its rules' lines,
or its task still written as YAML.  Compiled once for the files as they
are on disk.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_FOLDERS = ("prompts", "tasks", "agents")


def turn_texts(task_id: str) -> list[str] | None:
    """A turn's objective and requirements, or None when the pack has no such turn."""

    tasks, _agents = _compiled(_stamp())
    found = tasks.get(task_id)
    return list(found) if found is not None else None


def agent_instructions(agent_id: str) -> str:
    _tasks, agents = _compiled(_stamp())
    return agents[agent_id]


def _stamp() -> tuple[tuple[str, int], ...]:
    return tuple(sorted(
        (path.relative_to(_ROOT).as_posix(), path.stat().st_mtime_ns)
        for folder in _FOLDERS if (_ROOT / folder).is_dir()
        for path in (_ROOT / folder).iterdir() if path.is_file()
    ))


@lru_cache(maxsize=2)
def _compiled(stamp: tuple[tuple[str, int], ...]) -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    from manyselves.kernel.definitions import DefinitionKind

    from ..pack import PACK  # the pack's steps import the modules that read this

    _capability, registry = PACK.load()
    tasks = {task.id: (task.objective, *task.constraints) for task in registry.all(DefinitionKind.TASK)}
    agents = {agent.id: agent.instructions for agent in registry.all(DefinitionKind.AGENT)}
    return tasks, agents


__all__ = ["agent_instructions", "turn_texts"]
