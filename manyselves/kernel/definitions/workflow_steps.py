"""Expand named, capability-owned steps into ordinary workflow actions."""

from pathlib import Path
from typing import Any

import yaml

from .specialization import substitute_parameters


class _StepArguments(dict[str, Any]):
    """Track substitutions so misspelled author settings cannot be silently ignored."""

    def __init__(self, arguments: dict[str, Any]) -> None:
        super().__init__(arguments)
        self.used: set[str] = set()

    def __getitem__(self, key: str) -> Any:
        self.used.add(key)
        return super().__getitem__(key)


def expand_workflow_steps(source: Path, payload: dict[str, Any]) -> dict[str, Any]:
    if "actions" in payload:
        raise ValueError("choose either steps or actions in a workflow")
    steps = payload["steps"]
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps must be a nonempty list")
    path = source.parent / "steps" / f"{source.stem}.yaml"
    try:
        templates = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: cannot read step definitions: {exc}") from exc
    if not isinstance(templates, dict):
        raise ValueError(f"{path}: expected a mapping of step names to action lists")

    actions = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError(f"step {index}: expected one named step")
        name, arguments = next(iter(step.items()))
        template = templates.get(name)
        if not isinstance(template, list) or not template:
            raise ValueError(f"step {index}: unknown or empty step {name!r} in {path}")
        if not isinstance(arguments, dict):
            raise ValueError(f"step {index} ({name}): expected a mapping of arguments")
        parameters = _StepArguments(arguments)
        try:
            actions.extend(substitute_parameters(template, parameters))
        except KeyError as exc:
            raise ValueError(f"step {index} ({name}): missing argument {exc}") from exc
        except (ValueError, IndexError, AttributeError) as exc:
            raise ValueError(f"step {index} ({name}): {exc}") from exc
        extra = arguments.keys() - parameters.used
        if extra:
            raise ValueError(f"step {index} ({name}): unused arguments {list(extra)}")

    expanded = dict(payload)
    del expanded["steps"]
    expanded["actions"] = actions
    return expanded
