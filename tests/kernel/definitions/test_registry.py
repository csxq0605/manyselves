import pytest

from manyselves.kernel.definitions import (
    AgentDefinition,
    DefinitionReferenceError,
    DefinitionRegistry,
    DuplicateDefinitionError,
)


def test_registry_rejects_duplicate_kind_and_id() -> None:
    registry = DefinitionRegistry()
    definition = AgentDefinition(
        id="adjuster",
        version="1.0.0",
        description="Adjusts a neutral value",
        instructions="Adjust the value.",
    )
    registry.register(definition)

    with pytest.raises(DuplicateDefinitionError, match="agent:adjuster"):
        registry.register(definition)


def test_registry_reports_missing_typed_reference() -> None:
    registry = DefinitionRegistry()
    registry.register(
        AgentDefinition(
            id="adjuster",
            version="1.0.0",
            description="Adjusts a neutral value",
            instructions="Adjust the value.",
            tools=["missing-tool"],
        )
    )

    with pytest.raises(
        DefinitionReferenceError,
        match="agent:adjuster references missing tool:missing-tool",
    ):
        registry.validate_references()
