"""Pure runtime-parameter substitution for reusable file workflows."""

from copy import deepcopy
from typing import Any

from .models import WorkflowDefinition


def expand_workflow_instances(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Bind one named series of values into concrete workflows at load time."""
    template = dict(payload)
    series = template.pop("instances")
    if not isinstance(series, dict) or len(series) != 1:
        raise ValueError("instances must declare one parameter and its list of values")
    name, values = next(iter(series.items()))
    if not isinstance(name, str) or not name.isidentifier():
        raise ValueError("instances requires a parameter name")
    if not isinstance(values, list) or not values:
        raise ValueError(f"instances.{name} must be a nonempty list")
    result = []
    for index, value in enumerate(values, start=1):
        try:
            result.append(substitute_parameters(template, {name: value}))
        except (KeyError, ValueError, IndexError, AttributeError) as exc:
            raise ValueError(f"instances.{name} at entry {index}: {exc}") from exc
    return result


def specialize_workflow(
    workflow: WorkflowDefinition,
    values: dict[str, Any],
    *,
    workflow_id: str | None = None,
) -> WorkflowDefinition:
    """Bind declared workflow parameters without changing the loaded template."""

    missing = set(workflow.parameters) - values.keys()
    if missing:
        names = ", ".join(sorted(missing))
        raise ValueError(f"missing workflow parameters: {names}")
    payload = workflow.model_dump(mode="python")
    payload["id"] = workflow_id or workflow.id
    payload["state"] = substitute_parameters(payload["state"], values)
    payload["actions"] = substitute_parameters(payload["actions"], values)
    payload["parameters"] = []
    return WorkflowDefinition.model_validate(payload)


def substitute_parameters(value: Any, parameters: dict[str, Any]) -> Any:
    """Replace workflow placeholders, preserving types for whole-value references."""
    if isinstance(value, dict):
        return {key: substitute_parameters(item, parameters) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute_parameters(item, parameters) for item in value]
    if not isinstance(value, str):
        return deepcopy(value)
    if value.startswith("{") and value.endswith("}"):
        parameter = value[1:-1]
        if parameter in parameters:
            return deepcopy(parameters[parameter])
    return value.format_map(parameters)
