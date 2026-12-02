from pathlib import Path

import pytest
import yaml

from manyselves.kernel.definitions import (
    AgentDefinition,
    CapabilityDefinition,
    ContractDefinition,
    DefinitionKind,
    DefinitionLoadError,
    InteractionDefinition,
    OutputDefinition,
    RecoveryPolicyDefinition,
    TaskDefinition,
    ToolDefinition,
    WorkflowDefinition,
    load_definition,
    specialize_workflow,
)


@pytest.mark.parametrize(
    ("step", "error"),
    [
        ({"publish": {}}, "missing argument"),
        ({"publish": {"name": "report", "naem": "typo"}}, "unused arguments"),
        ({"publsh": {"name": "report"}}, "unknown or empty step"),
    ],
)
def test_workflow_step_errors_point_to_the_author_definition(tmp_path, step, error):
    workflow = tmp_path / "example.yaml"
    workflow.write_text(yaml.safe_dump({"steps": [step]}), encoding="utf-8")
    templates = tmp_path / "steps"
    templates.mkdir()
    (templates / workflow.name).write_text(
        'publish: [{id: finish, kind: end_workflow, output_variable: "{name}"}]',
        encoding="utf-8",
    )
    with pytest.raises(DefinitionLoadError, match=error) as raised:
        load_definition(workflow, expected_kind="workflow")
    assert str(workflow) in str(raised.value)
    assert "step 1" in str(raised.value)


def test_definition_models_cover_the_wp01_vocabulary() -> None:
    definitions = [
        CapabilityDefinition(
            id="example",
            version="1.0.0",
            description="Example capability",
            agents="./agents",
            workflows="./workflows",
            tasks="./tasks",
            contracts="./contracts",
            tools="./tools",
            recovery="./recovery",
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
            actions=[{"id": "finish", "kind": "end_workflow"}],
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


def test_file_workflow_parameters_specialize_without_mutating_the_template() -> None:
    template = WorkflowDefinition(
        id="reusable",
        version="1.0.0",
        description="Reusable neutral workflow",
        parameters=["value", "suffix"],
        state={"input": "{value}"},
        actions=[
            {
                "id": "finish-{suffix}",
                "kind": "end_workflow",
                "output_variable": "input",
            }
        ],
    )

    specialized = specialize_workflow(
        template,
        {"value": 4, "suffix": "four"},
        workflow_id="reusable-four",
    )

    assert specialized.id == "reusable-four"
    assert specialized.parameters == []
    assert specialized.state == {"input": 4}
    assert specialized.actions[0]["id"] == "finish-four"
    assert template.id == "reusable"
    assert template.state == {"input": "{value}"}


@pytest.mark.parametrize(
    ("suffix", "content", "expected_type", "expected_id"),
    [
        (
            ".yaml",
            """\
kind: tool
id: increment
version: 1.0.0
description: Adds one
implementation: example.tools:increment
input_contract: adjustment-input
output_contract: adjustment-output
""",
            ToolDefinition,
            "increment",
        ),
        (
            ".json",
            """{
  "kind": "task",
  "id": "adjust-value",
  "version": "1.0.0",
  "description": "Adjust a value",
  "agent": "adjuster",
  "objective": "Adjust {value}.",
  "input_contract": "adjustment-input",
  "output_contract": "adjustment-output"
}
""",
            TaskDefinition,
            "adjust-value",
        ),
        (
            ".md",
            """\
---
kind: agent
id: adjuster
version: 1.0.0
description: Adjusts a neutral value
tools:
  - increment
accepts:
  - adjustment-input
produces:
  - adjustment-output
---
Return the adjusted value.
""",
            AgentDefinition,
            "adjuster",
        ),
    ],
)
def test_load_definition_supports_yaml_json_and_markdown_frontmatter(
    tmp_path: Path,
    suffix: str,
    content: str,
    expected_type: type,
    expected_id: str,
) -> None:
    path = tmp_path / f"definition{suffix}"
    path.write_text(content, encoding="utf-8")

    definition = load_definition(path)

    assert isinstance(definition, expected_type)
    assert definition.id == expected_id
    if isinstance(definition, AgentDefinition):
        assert definition.instructions == "Return the adjusted value."


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("broken.yaml", "kind: [", "invalid YAML"),
        ("list.yaml", "- one\n- two\n", "top level must be an object"),
        ("missing.md", "No frontmatter", "missing YAML frontmatter"),
        ("unterminated.md", "---\nkind: agent\n", "unterminated YAML frontmatter"),
    ],
)
def test_load_definition_reports_parse_boundaries(
    tmp_path: Path,
    name: str,
    content: str,
    message: str,
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")

    with pytest.raises(DefinitionLoadError, match=message):
        load_definition(path)
