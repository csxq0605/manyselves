from pathlib import PurePath

import pytest

from manyselves.kernel.definitions import (
    CapabilityCatalog,
    CapabilityCatalogError,
    CapabilityDefinition,
    DefinitionRegistry,
    WorkflowDefinition,
)


def _add(catalog, name, flow):
    fields = dict(version="1", description="Test pack")
    definition = CapabilityDefinition(id=name, entrypoints=[flow], **fields)
    registry = DefinitionRegistry()
    registry.register(WorkflowDefinition(id=flow, **fields))
    return catalog.add(definition, registry, PurePath(name) / "pack.py")


def test_catalog_resolves_ownership_and_rejects_conflicts_atomically():
    catalog = CapabilityCatalog()
    beta = _add(catalog, "beta", "second")
    alpha = _add(catalog, "alpha", "first")
    assert catalog.all() == (alpha, beta)
    assert catalog.require("beta") is beta
    owner, workflow = catalog.require_workflow("first")
    assert owner is alpha and workflow.id == "first"
    with pytest.raises(CapabilityCatalogError, match="duplicate workflow id: first"):
        _add(catalog, "other", "first")
    with pytest.raises(CapabilityCatalogError, match="duplicate capability id: beta"):
        _add(catalog, "beta", "new")
    with pytest.raises(CapabilityCatalogError, match="unknown capability"):
        catalog.require("other")
    with pytest.raises(CapabilityCatalogError, match="unknown workflow"):
        catalog.require_workflow("new")
    assert catalog.require_workflow("first")[0] is alpha


def test_builtin_catalog_exposes_every_production_capability():
    from manyselves.capabilities import load_builtin_capability_catalog

    catalog = load_builtin_capability_catalog()
    assert [item.definition.id for item in catalog.all()] == [
        "distribution-reporting",
        "energy-efficiency",
    ]
    for item in catalog.all():
        for entry in item.definition.entrypoints:
            assert catalog.require_workflow(entry)[0] is item
