"""parameter-adjustment written as a pack, the model's turn bound to the existing YAML task (migration phase M)."""

from manyselves.capabilities.parameter_adjustment.adapters.runtime import TOOL_IMPLEMENTATIONS
from manyselves.packkit import (
    LegacySchema,
    LegacyTask,
    LegacyYaml,
    Pack,
    again,
    conversation,
    flow,
    model_step,
    repeat,
    step,
    when,
)

Parameters = LegacySchema("parameter-input")
Value = LegacySchema("parameter-value")


@step(id="normalize-parameter")
def normalize(parameters: Parameters) -> Value:
    """The integer value of a parameter object."""

    return TOOL_IMPLEMENTATIONS["normalize-parameter"](parameters)


@model_step(task=LegacyTask("adjust-parameter"))
def adjust(parameters: Parameters) -> Parameters:
    """Raise the parameter to the declared minimum."""


@flow(id="parameter-adjustment", max_iterations=20)
def parameter_adjustment(parameters: Parameters) -> Value:
    """Normalize and raise an integer parameter to at least 10."""

    return repeat(_round, start=parameters)


def _round(current):
    value = normalize(current)
    return when(value >= 10, then=lambda: value, otherwise=lambda: again(
        adjust(current, conversation=conversation("parameter-adjuster", key="parameter-adjustment"))))


PACK = Pack(
    id="parameter-adjustment",
    version="1.0.0",
    description="Normalize and raise an integer parameter to at least 10",
    entrypoints=[parameter_adjustment],
    legacy=LegacyYaml("legacy.yaml", tool_implementations=lambda _root, _services: {}),
)
