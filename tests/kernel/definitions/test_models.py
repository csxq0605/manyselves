import pytest

from manyselves.kernel.definitions import (
    AgentDefinition,
    CapabilityDefinition,
    ContractDefinition,
    DefinitionKind,
    InteractionDefinition,
    OutputDefinition,
    RecoveryPolicyDefinition,
    TaskDefinition,
    ToolDefinition,
    WorkflowDefinition,
)


def test_definition_models_cover_the_wp01_vocabulary() -> None:
    definitions = [
        CapabilityDefinition(
            id="example",
            version="1.0.0",
            description="Example capability",
        ),
        AgentDefinition(
            id="adjuster",
            version="1.0.0",
            description="Adjusts a neutral value",
            instructions="Return the adjusted value.",
            tools=["increment"],
            accepts=["adjustment-input"],
            produces=["adjustment-output"],
        ),
        ToolDefinition(
            id="increment",
            version="1.0.0",
            description="Adds one",
            implementation="example.tools:increment",
            input_contract="adjustment-input",
            output_contract="adjustment-output",
            side_effect="pure_read",
            parallel_safe=True,
            reuse_result=True,
        ),
        ContractDefinition(
            id="adjustment-input",
            version="1.0.0",
            description="Neutral input",
            adapter="json_schema",
            schema={
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
        ),
        TaskDefinition(
            id="adjust-value",
            version="1.0.0",
            description="Adjust a value",
            agent="adjuster",
            objective="Adjust {value}.",
            input_contract="adjustment-input",
            output_contract="adjustment-output",
            recovery="default-recovery",
        ),
        RecoveryPolicyDefinition(
            id="default-recovery",
            version="1.0.0",
            description="Neutral recovery policy",
            rules={"max_tokens": {"action": "continue"}},
        ),
        WorkflowDefinition(
            id="adjustment",
            version="1.0.0",
            description="Neutral workflow",
            tasks=["adjust-value"],
            recovery=["default-recovery"],
        ),
        InteractionDefinition(
            id="request-adjustment",
            version="1.0.0",
            description="Collect an adjustment request",
            input_contract="adjustment-input",
            title="Adjustment",
        ),
        OutputDefinition(
            id="adjustment-result",
            version="1.0.0",
            description="Publish an adjusted value",
            contract="adjustment-output",
            label="Adjusted value",
        ),
    ]

    assert [definition.kind for definition in definitions] == list(DefinitionKind)


def test_tool_definition_rejects_non_runtime_side_effect_vocabulary() -> None:
    with pytest.raises(ValueError, match="side_effect"):
        ToolDefinition(
            id="invalid-effect",
            version="1.0.0",
            description="Invalid effect vocabulary",
            implementation="example.tools:invalid",
            input_contract="adjustment-input",
            output_contract="adjustment-output",
            side_effect="none",
        )
