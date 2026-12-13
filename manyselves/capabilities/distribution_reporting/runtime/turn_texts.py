"""Read the same Markdown bodies as durable model turns and agent definitions."""

from pathlib import Path

from manyselves.runtime.durable import _read_md

_ROOT = Path(__file__).resolve().parents[1]


def turn_texts(task_id: str) -> list[str] | None:
    path = _ROOT / "prompts" / f"{task_id}.md"
    return [_read_md(path)] if path.is_file() else None


def agent_instructions(agent_id: str) -> str:
    return _read_md(_ROOT / "agents" / f"{agent_id}.md")


__all__ = ["agent_instructions", "turn_texts"]
