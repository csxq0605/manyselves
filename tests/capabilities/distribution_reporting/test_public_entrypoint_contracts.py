"""Characterization for the public Distribution Reporting input boundary."""

from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.capabilities.distribution_reporting.runtime.public_entrypoints import (
    project_public_entrypoint_input,
)
from manyselves.kernel.definitions import DefinitionKind, WorkflowDefinition
from manyselves.runtime.contract_factory import build_contract_catalog

PUBLIC_ENTRYPOINTS = (
    "full-report",
    "render-existing",
    "extract-template-skills",
    "triage-writing-lessons",
)


def test_public_entrypoints_are_declared_and_typed() -> None:
    capability, registry = PACK.load()

    assert sorted(capability.entrypoints) == sorted(PUBLIC_ENTRYPOINTS)
    contracts = build_contract_catalog(registry)
    for workflow_id in PUBLIC_ENTRYPOINTS:
        workflow = registry.require(DefinitionKind.WORKFLOW, workflow_id)
        assert isinstance(workflow, WorkflowDefinition)
        assert workflow.id == workflow_id
        assert workflow.input_contract is not None
        schema = contracts[workflow.input_contract].json_schema()
        properties = schema.get("properties", {})
        assert "run_id" not in properties
        assert "request" not in properties
        assert "required_part_ids" not in properties

        flow = PACK.flow_map()[workflow_id]
        assert schema == flow.input_model.model_json_schema()
        assert contracts[workflow.output_contract].json_schema() == flow.output_model.model_json_schema()
def test_public_input_projection_injects_host_run_identity_and_fixed_defaults() -> None:
    full = project_public_entrypoint_input(
        "full-report",
        "run-full",
        {"instruction": "形成完整报告"},
    )
    assert full.operation == "full_report"
    assert full.target_modules == ["2.1", "2.2", "2.3", "2.4", "2.5"]
