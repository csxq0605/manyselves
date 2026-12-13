"""Resolve Python model references outside the kernel."""

from importlib import import_module
from typing import Any

from manyselves.kernel.contracts.adapters import (
    ContractAdapter,
    ContractDefinitionError,
    JsonSchemaContractAdapter,
    PydanticContractAdapter,
    PydanticJsonContractAdapter,
)
from manyselves.kernel.definitions import ContractDefinition, DefinitionKind


def _import_reference(reference: str) -> Any:
    module_name, separator, attribute_path = reference.partition(":")
    if not separator or not module_name or not attribute_path:
        raise ContractDefinitionError(
            "Pydantic model reference must use 'module:attribute'"
        )
    try:
        value: Any = import_module(module_name)
        for part in attribute_path.split("."):
            value = getattr(value, part)
    except (ImportError, AttributeError) as exc:
        raise ContractDefinitionError(
            f"cannot import Pydantic model: {reference}"
        ) from exc
    return value


def build_contract_adapter(definition: ContractDefinition) -> ContractAdapter:
    """Build the adapter selected by one validated contract definition."""

    if definition.adapter in ("pydantic", "pydantic_json"):
        assert definition.model is not None
        model = _import_reference(definition.model)
        if definition.adapter == "pydantic_json":
            return PydanticJsonContractAdapter(model)
        return PydanticContractAdapter(model)
    assert definition.schema_ is not None
    return JsonSchemaContractAdapter(definition.schema_)


def build_contract_catalog(definitions: Any) -> dict[str, ContractAdapter]:
    items = definitions.all(DefinitionKind.CONTRACT) if hasattr(definitions, "all") else definitions
    return {d.id: build_contract_adapter(d) for d in items if isinstance(d, ContractDefinition)}
