from pathlib import Path

import pytest
import yaml

from manyselves.kernel.definitions import (
    CapabilityCatalog,
    CapabilityCatalogError,
    DefinitionKind,
    DefinitionLoadError,
    DefinitionReferenceError,
    DuplicateDefinitionError,
)


def _write_capability(root: Path, capability_id: str, workflow_id: str) -> Path:
    capability = root / capability_id
    for location in (
        "agents",
        "contracts",
        "recovery",
        "tasks",
        "tools",
        "workflows",
    ):
        (capability / location).mkdir(parents=True, exist_ok=True)
    (capability / "capability.yaml").write_text(
        "\n".join(
            [
                f"id: {capability_id}",
                "version: 1.0.0",
                f"description: {capability_id} fixture",
                "agents: ./agents",
                "workflows: ./workflows",
                "tasks: ./tasks",
                "contracts: ./contracts",
                "tools: ./tools",
                "recovery: ./recovery",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (capability / "workflows" / "entry.yaml").write_text(
        "\n".join(
            [
                f"id: {workflow_id}",
                "version: 1.0.0",
                "description: fixture workflow",
                "actions: []",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return capability / "capability.yaml"


def test_catalog_discovers_capabilities_and_resolves_workflow_ownership(
    tmp_path: Path,
) -> None:
    _write_capability(tmp_path, "alpha", "alpha-entry")
    _write_capability(tmp_path, "beta", "beta-entry")

    catalog = CapabilityCatalog.discover([tmp_path])

    assert [item.definition.id for item in catalog.all()] == ["alpha", "beta"]
    loaded, workflow = catalog.require_workflow("beta-entry")
    assert loaded.definition.id == "beta"
    assert workflow.id == "beta-entry"
    assert loaded.registry.require(DefinitionKind.WORKFLOW, workflow.id) is workflow


def test_catalog_rejects_duplicate_public_workflow_ids(tmp_path: Path) -> None:
    _write_capability(tmp_path, "alpha", "shared-entry")
    _write_capability(tmp_path, "beta", "shared-entry")

    with pytest.raises(CapabilityCatalogError, match="duplicate workflow id"):
        CapabilityCatalog.discover([tmp_path])


@pytest.mark.parametrize(
    ("instances", "failure", "message"),
    [
        ({"channel": []}, DefinitionLoadError, "nonempty list"),
        ({"channel": [1, 1]}, DuplicateDefinitionError, "reader-1"),
        ({"typo": [1]}, DefinitionLoadError, "entry 1.*channel"),
    ],
)
def test_bad_instance_series_identifies_the_author_error(tmp_path, instances, failure, message):
    source = _write_capability(tmp_path, "trial", "reader")
    (source.parent / "workflows" / "entry.yaml").write_text(yaml.safe_dump({
        "id": "reader-{channel}", "description": "Reader {channel}",
        "version": "1", "instances": instances,
    }), encoding="utf-8")

    with pytest.raises(failure, match=message):
        CapabilityCatalog.discover([tmp_path])


def test_instances_bind_typed_values_and_register_only_concrete_workflows(tmp_path: Path):
    source = _write_capability(tmp_path, "trial", "reader")
    (source.parent / "workflows" / "entry.yaml").write_text(yaml.safe_dump({
        "id": "reader-{channel}", "description": "Reader {channel}",
        "version": "1", "instances": {"channel": [1, 2]},
        "state": {"channel": "{channel}"},
        "actions": [{"id": "finish-{channel}", "kind": "end_workflow", "output_variable": "channel"}],
    }), encoding="utf-8")
    registry = CapabilityCatalog.discover([tmp_path]).require("trial").registry
    workflows = registry.all(DefinitionKind.WORKFLOW)
    assert [(w.id, w.description, w.state["channel"], w.actions[0]["id"]) for w in workflows] == [
        ("reader-1", "Reader 1", 1, "finish-1"), ("reader-2", "Reader 2", 2, "finish-2"),
    ]


def test_capability_entrypoints_must_reference_loaded_workflows(tmp_path: Path) -> None:
    source = _write_capability(tmp_path, "alpha", "alpha-entry")
    source.write_text(
        source.read_text(encoding="utf-8")
        + "entrypoints:\n- missing-entry\n",
        encoding="utf-8",
    )

    with pytest.raises(DefinitionReferenceError, match="missing-entry"):
        CapabilityCatalog.discover([tmp_path])


def test_builtin_catalog_exposes_every_production_capability() -> None:
    from manyselves.capabilities import load_builtin_capability_catalog

    catalog = load_builtin_capability_catalog()

    assert [item.definition.id for item in catalog.all()] == [
        "checklist-review",
        "distribution-reporting",
        "document-review",
        "energy-efficiency",
        "parameter-adjustment",
    ]
