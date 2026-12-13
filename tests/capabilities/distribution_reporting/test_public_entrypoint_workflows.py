"""Durable entrypoint registration and persisted definitions."""
import inspect

import pytest

from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.kernel.definitions import DefinitionKind, WorkflowDefinition
from manyselves.runtime.durable import DurablePack
from tests.capabilities.distribution_reporting.test_public_entrypoint_contracts import (
    PUBLIC_ENTRYPOINTS,
)


@pytest.mark.parametrize("entry", PUBLIC_ENTRYPOINTS)
def test_public_workflows_are_durable(entry):
    capability, registry = PACK.load()
    assert isinstance(PACK, DurablePack)
    assert tuple(capability.entrypoints) == tuple(PACK.flow_map()) == PUBLIC_ENTRYPOINTS
    assert inspect.iscoroutinefunction(PACK.flow_map()[entry].fn)
    workflow = registry.require(DefinitionKind.WORKFLOW, entry)
    assert workflow.input_contract == f"{entry}.input"
    assert workflow.output_contract == f"{entry}.output"
    assert WorkflowDefinition.model_validate_json(workflow.model_dump_json()) == workflow
