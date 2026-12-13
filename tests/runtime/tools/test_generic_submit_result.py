"""An Agent that produces several contracts gets one small, stable submit_result."""

from __future__ import annotations

import json
from typing import Any

import pytest

from manyselves.kernel.definitions import ContractDefinition
from manyselves.runtime.contract_factory import build_contract_adapter
from manyselves.runtime.tools.submit_result import GENERIC_SCHEMA, SubmitResultTool


def _contract(contract_id: str, schema: dict[str, Any]):
    return build_contract_adapter(
        ContractDefinition(
            id=contract_id,
            version="1.0.0",
            description=contract_id,
            adapter="json_schema",
            schema=schema,
        )
    )


ITEM = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
CONTRACTS = {
    "beta": _contract(
        "beta",
        {
            "type": "object",
            "properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/Item"}}},
            "required": ["items"],
            "$defs": {"Item": ITEM},
        },
    ),
    "alpha": _contract(
        "alpha",
        {
            "type": "object",
            "properties": {"item": {"$ref": "#/$defs/Item"}},
            "required": ["item"],
            "$defs": {"Item": ITEM},
        },
    ),
}


class _Store:
    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []

    def save(self, **record: Any) -> str:
        self.saved.append(record)
        return f"results/{record['task_id']}.json"


class _Bus:
    async def publish(self, _message: Any) -> None:
        return None


def _tool(contract_id: str, store: _Store, **extra: Any) -> SubmitResultTool:
    return SubmitResultTool(
        sender="s",
        workflow_id="w",
        run_id="r",
        task_id="revise",
        task_attempt_id="a",
        session_id="sess",
        conversation_id="c",
        agent_id="agent",
        input_value={},
        output_contract_id=contract_id,
        output_contract=CONTRACTS[contract_id],
        store=store,  # type: ignore[arg-type]
        bus=_Bus(),
        generic=True,
        **extra,
    )


def test_every_task_of_the_agent_sees_the_same_small_schema() -> None:
    first = _tool("alpha", _Store())
    second = _tool("beta", _Store())
    assert first.input_schema == second.input_schema == GENERIC_SCHEMA
    assert first.description == second.description


@pytest.mark.asyncio
async def test_the_flat_result_is_validated_against_the_task_contract() -> None:
    store = _Store()
    tool = _tool("alpha", store, store_task_id="revise--revise-judgments")
    wrong = await tool(items=[])
    assert wrong["status"] == "correction_required"
    assert wrong["output_contract"] == "alpha"
    accepted = await tool(item={"x": "ok"})
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"item": {"x": "ok"}}
    assert store.saved[-1]["task_id"] == "revise--revise-judgments"


@pytest.mark.asyncio
async def test_an_empty_submission_gets_a_correction() -> None:
    tool = _tool("alpha", _Store())
    result = await tool()
    assert result["status"] == "correction_required"


def test_an_agent_with_one_contract_keeps_the_plain_schema() -> None:
    tool = SubmitResultTool(
        sender="s", workflow_id="w", run_id="r", task_id="t", task_attempt_id="a",
        session_id="sess", conversation_id="c", agent_id="agent", input_value={},
        output_contract_id="alpha", output_contract=CONTRACTS["alpha"],
        store=_Store(), bus=_Bus(),  # type: ignore[arg-type]
    )
    assert tool.generic is False
    assert tool.input_schema == CONTRACTS["alpha"].json_schema()


def test_the_task_message_carries_the_task_schema_when_the_tool_is_generic() -> None:
    import json

    from manyselves.kernel.definitions import TaskDefinition
    from manyselves.runtime.definition_agent import DefinitionAgentInvoker
    from manyselves.runtime.tools.registry import ToolRegistry

    task = TaskDefinition(
        id="t", version="1.0.0", description="t", agent="agent", objective="do it",
        input_contract="alpha", output_contract="beta",
    )
    tools = ToolRegistry()
    tools.register(_tool("beta", _Store()))
    prompt = DefinitionAgentInvoker._prompt(task, {}, tools)
    schema = json.dumps(CONTRACTS["beta"].json_schema(), ensure_ascii=False, separators=(",", ":"))
    assert f'<output_schema contract="beta">\n{schema}\n</output_schema>' in prompt
    assert "output_schema 填写" in prompt


ROWS = {
    "type": "object",
    "required": ["rows"],
    "additionalProperties": False,
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "v"],
                "additionalProperties": False,
                "properties": {"id": {"type": "string"}, "v": {"type": "number"}},
            },
        },
    },
}
CONTRACTS["rows"] = _contract("rows", ROWS)


@pytest.mark.asyncio
async def test_a_list_sent_as_json_text_is_accepted_as_the_list() -> None:
    store = _Store()
    tool = _tool("rows", store)
    accepted = await tool(rows='[{"id": "R-1", "v": 1}, {"id": "R-2", "v": 2}]')
    assert accepted["accepted"] is True
    assert accepted["read_from_json_text"] == ["rows"]
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 1}, {"id": "R-2", "v": 2}]}


@pytest.mark.asyncio
async def test_a_correction_sent_as_text_still_replaces_only_its_own_item() -> None:
    store = _Store()
    tool = _tool("rows", store)
    wrong = await tool(rows='[{"id": "R-1", "v": 1}, {"id": "R-2", "v": "高"}]')
    assert wrong["status"] == "correction_required"
    # Only the wrong item, sent as text again: the other one is kept.
    accepted = await tool(rows='[{"id": "R-2", "v": 2}]')
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 1}, {"id": "R-2", "v": 2}]}


@pytest.mark.asyncio
async def test_text_that_does_not_parse_is_corrected_as_before() -> None:
    store = _Store()
    tool = _tool("rows", store)
    wrong = await tool(rows='[{"id": "R-1", "v": 1},')
    assert wrong["status"] == "correction_required"
    failed = await tool(rows='[{"id": "R-1", "v": 1},')
    assert failed["status"] == "failed"
    assert store.saved[-1]["status"] == "failed"


def _rows(*ids: str) -> list[dict[str, Any]]:
    return [{"id": i, "v": 1} for i in ids]


@pytest.mark.asyncio
async def test_text_cut_off_keeps_the_items_before_the_cut_and_asks_for_the_rest() -> None:
    store = _Store()
    tool = _tool("rows", store)
    whole = json.dumps(_rows("R-1", "R-2", "R-3", "R-4"))
    cut = whole[: whole.index('"R-3"') + 12]  # inside R-3, after its id
    wrong = await tool(rows=cut)
    assert wrong["status"] == "correction_required"
    assert "截断" in wrong["error"] and "R-1 至 R-2" in wrong["error"] and "R-3" in wrong["error"]
    # Only the rest is sent: the items before the cut are kept.
    accepted = await tool(rows=_rows("R-3", "R-4"))
    assert accepted["accepted"] is True
    assert [row["id"] for row in store.saved[-1]["result"]["rows"]] == ["R-1", "R-2", "R-3", "R-4"]
    # The conversation keeps the whole answer in place of the last part.
    assert tool.merged_submission == {"rows": _rows("R-1", "R-2", "R-3", "R-4")}


@pytest.mark.asyncio
async def test_text_that_breaks_in_the_middle_says_where_and_owes_every_item_after() -> None:
    store = _Store()
    tool = _tool("rows", store)
    text = json.dumps(_rows("R-1", "R-2", "R-3", "R-4")).replace('"v": 1}, {"id": "R-3"', '"v": 1}}, {"id": "R-3"')
    wrong = await tool(rows=text)
    assert wrong["status"] == "correction_required"
    assert "⟦此处⟧" in wrong["error"] and "R-3、R-4" in wrong["error"]
    # A fragment does not stand for the field: the item still owed is asked for again.
    partial = await tool(rows=_rows("R-3"))
    assert partial["status"] == "correction_required"
    assert "R-4" in partial["error"] and "R-3" not in partial["error"].split("：")[-1].split("。")[0]
    accepted = await tool(rows=_rows("R-4"))
    assert accepted["accepted"] is True
    assert [row["id"] for row in store.saved[-1]["result"]["rows"]] == ["R-1", "R-2", "R-3", "R-4"]


MAP = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "relations": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
        },
        "considered": {"type": "array", "items": {"type": "string"}},
    },
}
CONTRACTS["map"] = _contract("map", MAP)


@pytest.mark.asyncio
async def test_a_whole_valid_resubmission_drops_what_the_first_put_in_the_wrong_place() -> None:
    store = _Store()
    tool = _tool("map", store)
    wrapped = await tool(relations={"relations": {"J-1": ["J-9"]}, "considered": ["x"]})
    assert wrapped["status"] == "correction_required"
    accepted = await tool(relations={"J-1": ["J-9"], "J-2": ["J-8"]}, considered=["x"])
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"relations": {"J-1": ["J-9"], "J-2": ["J-8"]}, "considered": ["x"]}
    # It stands alone: the conversation keeps the call as it was made.
    assert tool.merged_submission is None


@pytest.mark.asyncio
async def test_a_correction_with_fewer_keys_is_still_merged() -> None:
    store = _Store()
    tool = _tool("map", store)
    wrong = await tool(relations={"J-1": ["J-9"], "J-2": [3]})
    assert wrong["status"] == "correction_required"
    accepted = await tool(relations={"J-2": ["J-8"]})
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"relations": {"J-1": ["J-9"], "J-2": ["J-8"]}}


# ── Item 3: safe extra-key stripping and single-key wrapper unwrap ──────────


@pytest.mark.asyncio
async def test_extra_harmless_key_alongside_valid_required_fields_is_accepted() -> None:
    """Extra key stripped when all required fields are present; recorded in ignored_extra_fields."""
    store = _Store()
    tool = _tool("rows", store)
    accepted = await tool(rows=[{"id": "R-1", "v": 1}], module_id="M-01")
    assert accepted["accepted"] is True
    assert accepted.get("ignored_extra_fields") == ["module_id"]
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 1}]}


@pytest.mark.asyncio
async def test_nested_extra_key_stripped_when_all_required_fields_present() -> None:
    """Extra key inside an array item stripped when all required keys of the item schema present."""
    store = _Store()
    tool = _tool("rows", store)
    accepted = await tool(rows=[{"id": "R-1", "v": 2, "extra_col": "ignore"}])
    assert accepted["accepted"] is True
    assert any("extra_col" in f for f in (accepted.get("ignored_extra_fields") or []))
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 2}]}


@pytest.mark.asyncio
async def test_single_key_wrapper_is_unwrapped_and_accepted() -> None:
    """Single-key wrapper whose key is not a declared property is transparently unwrapped."""
    store = _Store()
    tool = _tool("rows", store)
    accepted = await tool(result={"rows": [{"id": "R-1", "v": 1}]})
    assert accepted["accepted"] is True
    assert accepted.get("unwrapped_wrapper") == "result"
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 1}]}


@pytest.mark.asyncio
async def test_misspelled_required_key_is_still_rejected() -> None:
    """When a required key is missing (typo), do NOT strip — report the missing required field."""
    tool = _tool("rows", _Store())
    result = await tool(row=[{"id": "R-1", "v": 1}])  # 'row' instead of 'rows'
    assert result["status"] == "correction_required"


@pytest.mark.asyncio
async def test_unrelated_key_only_when_no_declared_property_present_is_rejected() -> None:
    """When no declared property is present, do NOT strip — report the validation error."""
    tool = _tool("rows", _Store())
    result = await tool(foo=1)
    assert result["status"] == "correction_required"


# ── Item 5: anyOf / Optional nested object extra-key stripping ───────────────

OPTIONAL_DETAIL_SCHEMA = {
    "type": "object",
    "required": ["id"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string"},
        "details": {
            "anyOf": [
                {"$ref": "#/$defs/Detail"},
                {"type": "null"},
            ]
        },
    },
    "$defs": {
        "Detail": {
            "type": "object",
            "required": ["note"],
            "additionalProperties": False,
            "properties": {"note": {"type": "string"}},
        }
    },
}
CONTRACTS["optional_detail"] = _contract("optional_detail", OPTIONAL_DETAIL_SCHEMA)


@pytest.mark.asyncio
async def test_anyof_optional_nested_object_extra_key_is_stripped() -> None:
    """Extra key inside an anyOf / Optional[SubModel] nested object is stripped via _follow."""
    store = _Store()
    tool = _tool("optional_detail", store)
    accepted = await tool(id="X-1", details={"note": "ok", "extra_field": "drop me"})
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"id": "X-1", "details": {"note": "ok"}}
    assert any("extra_field" in f for f in (accepted.get("ignored_extra_fields") or []))


@pytest.mark.asyncio
async def test_partial_correction_with_extra_key_accepted_via_merge_and_strip() -> None:
    """A partial correction carrying an extra key is accepted: merge_correction then re-strips."""
    store = _Store()
    tool = _tool("rows", store)
    # First submission: one item has a wrong type for 'v'.
    wrong = await tool(rows=[{"id": "R-1", "v": "not-a-number"}, {"id": "R-2", "v": 2}])
    assert wrong["status"] == "correction_required"
    # Correction: only the fixed item, plus an extra harmless key.
    accepted = await tool(rows=[{"id": "R-1", "v": 1}], debug_note="ignored")
    assert accepted["accepted"] is True
    assert store.saved[-1]["result"] == {"rows": [{"id": "R-1", "v": 1}, {"id": "R-2", "v": 2}]}
    assert any("debug_note" in f for f in (accepted.get("ignored_extra_fields") or []))
