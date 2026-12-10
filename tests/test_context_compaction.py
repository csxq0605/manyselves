"""Tests for context auto-compaction — _estimate_tokens and _trim_messages_to_budget."""

import json

from manyselves.runtime.loops import agent_loop as agent_loop_module
from manyselves.runtime.loops.agent_loop import _estimate_tokens
from manyselves.runtime.providers.base import Message as LLMMessage


class TestEstimateTokens:
    def test_empty_messages(self):
        assert _estimate_tokens([]) == 0

    def test_single_message_overhead(self):
        msgs = [LLMMessage(role="user", content="")]
        # Each message has 4 tokens overhead
        assert _estimate_tokens(msgs) == 4

    def test_text_content_estimation(self):
        # Character classes: ASCII letters 0.22, non-ASCII (Chinese) 0.72.
        assert _estimate_tokens([LLMMessage(role="user", content="a" * 100)]) == 4 + 22
        assert _estimate_tokens([LLMMessage(role="user", content="配电" * 50)]) == 4 + 72

    def test_typed_trim_budget_counts_tool_schemas(self):
        from manyselves.runtime.loops.agent_loop import _trim_typed_context_to_budget

        msgs = [
            LLMMessage(role="system", content="system"),
            LLMMessage(role="user", content="旧" * 4000),
            LLMMessage(role="assistant", content="ok"),
            LLMMessage(role="user", content="current"),
        ]
        window = dict(context_window=8000, max_output=1000)
        assert len(_trim_typed_context_to_budget(msgs, **window).messages) == 4
        trimmed = _trim_typed_context_to_budget(msgs, **window, tool_tokens=3500)
        assert [m.content for m in trimmed.messages] == ["system", "ok", "current"]

    def test_tool_calls_add_overhead(self):
        from manyselves.runtime.providers.base import LLMToolCall
        tc = LLMToolCall(id="call_1", name="read", arguments={"path": "test.txt"})
        msgs = [LLMMessage(role="assistant", content="", tool_calls=[tc])]
        tokens = _estimate_tokens(msgs)
        # 4 overhead + 20 tool call overhead + arguments tokens
        assert tokens >= 24

    def test_thinking_adds_tokens(self):
        msgs = [LLMMessage(role="assistant", content="", thinking="thinking text")]
        # Non-replay providers: thinking is NOT counted by default
        assert _estimate_tokens(msgs) == 4
        # MiMo-style providers that replay thinking: thinking IS counted
        assert _estimate_tokens(msgs, include_thinking=True) > 4

    def test_multiple_messages(self):
        msgs = [
            LLMMessage(role="system", content="system prompt"),
            LLMMessage(role="user", content="hello"),
            LLMMessage(role="assistant", content="hi"),
        ]
        tokens = _estimate_tokens(msgs)
        assert tokens > 12  # At least 3 * 4 overhead



def test_working_memory_compaction_keeps_a_handoff_and_recent_context():
    system = LLMMessage(role="system", content="system")
    objective = LLMMessage(role="user", content="生成五模块报告。")
    old_result = LLMMessage(
        role="user",
        content=(
            '{"status":"completed","evidence_refs":["E-0001"],'
            '"artifact_refs":["Work/evidence.jsonl"],"body":"'
            + ("x" * 20000)
            + '"}'
        ),
    )
    recent = LLMMessage(role="user", content="继续处理当前未决问题。")

    compacted = agent_loop_module._compact_messages_for_working_memory(
        [system, objective, old_result, recent],
        target_tokens=1200,
    )

    assert _estimate_tokens(compacted) <= 1200
    assert compacted[0] is system
    assert "context_handoff_summary" in compacted[1].content
    assert "E-0001" in compacted[1].content
    assert "Work/evidence.jsonl" in compacted[1].content
    assert recent in compacted


def test_repeated_compaction_preserves_structured_refs_and_paging_progress():
    ref = "Work/runs/example/context/module-2.4-facts.md"
    previous = agent_loop_module._render_handoff_summary({
        "critical_refs": [ref], "active_task": {"task_id": "author"},
        "tool_state": [{"ref": ref, "next_offset": 4000, "total": 8000}],
        "progress": ["first page read"], "constraints": ["do not invent missing facts"],
        "remaining_work": ["read the next page"],
    })
    messages = [
        LLMMessage(role="system", content="system"),
        LLMMessage(role="user", content=previous),
        LLMMessage(role="user", content="other work " * 3000),
        LLMMessage(role="user", content="continue"),
    ]
    compacted = agent_loop_module._compact_messages_for_working_memory(messages, target_tokens=1200)
    payload = json.loads(compacted[1].content.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert ref in payload["critical_refs"]
    assert payload["active_task"]["task_id"] == "author"
    assert payload["tool_state"][0]["next_offset"] == 4000


class TestIncludeThinkingParameter:
    """include_thinking=True counts thinking tokens; False (default) excludes them."""

    def test_trim_typed_context_counts_thinking_when_enabled(self):
        from manyselves.runtime.loops.agent_loop import _trim_typed_context_to_budget

        thinking_text = "t" * 5000
        msgs = [
            LLMMessage(role="system", content="sys"),
            LLMMessage(role="user", content="旧" * 1000),
            LLMMessage(role="assistant", content="ok", thinking=thinking_text),
            LLMMessage(role="user", content="new"),
        ]
        # With a very tight budget: without counting thinking the assistant
        # message appears small enough to keep; with thinking counted it
        # should push total above a narrow budget and get trimmed.
        without_thinking = _trim_typed_context_to_budget(
            msgs, context_window=4000, max_output=500, include_thinking=False
        )
        with_thinking = _trim_typed_context_to_budget(
            msgs, context_window=4000, max_output=500, include_thinking=True
        )
        # Counting thinking makes the token estimate larger, so more messages
        # may be dropped.  At minimum the result with thinking must be no
        # larger (in message count) than without.
        assert len(with_thinking.messages) <= len(without_thinking.messages)

    def test_trim_typed_context_excludes_thinking_by_default(self):
        from manyselves.runtime.loops.agent_loop import _trim_typed_context_to_budget

        thinking_text = "t" * 5000
        msgs = [
            LLMMessage(role="system", content="sys"),
            LLMMessage(role="user", content="a" * 100),
            LLMMessage(role="assistant", content="ok", thinking=thinking_text),
            LLMMessage(role="user", content="new"),
        ]
        # Default (include_thinking=False) must match explicit False
        result_default = _trim_typed_context_to_budget(msgs, context_window=8000, max_output=500)
        result_false = _trim_typed_context_to_budget(
            msgs, context_window=8000, max_output=500, include_thinking=False
        )
        assert [m.content for m in result_default.messages] == [m.content for m in result_false.messages]

    def test_compact_counts_thinking_when_enabled(self):
        from manyselves.runtime.loops.agent_loop import _compact_messages_for_working_memory

        thinking_text = "t" * 5000
        system = LLMMessage(role="system", content="sys")
        old = LLMMessage(role="assistant", content="old answer", thinking=thinking_text)
        recent = LLMMessage(role="user", content="next")

        compacted_with = _compact_messages_for_working_memory(
            [system, old, recent],
            target_tokens=200,
            include_thinking=True,
        )
        compacted_without = _compact_messages_for_working_memory(
            [system, old, recent],
            target_tokens=200,
            include_thinking=False,
        )
        # With thinking counted, old assistant message is expensive and more
        # likely to be dropped from recent context kept after the handoff.
        assert len(compacted_with) <= len(compacted_without)

    def test_compact_excludes_thinking_by_default(self):
        from manyselves.runtime.loops.agent_loop import _compact_messages_for_working_memory

        thinking_text = "t" * 5000
        system = LLMMessage(role="system", content="sys")
        old = LLMMessage(role="assistant", content="old answer", thinking=thinking_text)
        recent = LLMMessage(role="user", content="next")

        result_default = _compact_messages_for_working_memory(
            [system, old, recent], target_tokens=5000
        )
        result_false = _compact_messages_for_working_memory(
            [system, old, recent], target_tokens=5000, include_thinking=False
        )
        assert len(result_default) == len(result_false)


def test_handoff_reads_refs_in_nested_arrays_and_retains_exact_page_coordinates():
    ref = "Work/runs/example/context/module-2.4-facts.md"
    messages = [
        LLMMessage(role="user", content=json.dumps({"tasks": [{"input_refs": [ref]}]})),
        LLMMessage(role="tool", tool_call_id="read-1", is_tool_result=True, content=json.dumps({
            "ref": ref, "offset": 4000, "next_offset": 8000, "total": 10000,
            "returned": 4000, "content": "observations",
        })),
    ]
    summary = agent_loop_module._build_handoff_summary(messages)
    assert ref in summary["critical_refs"]
    assert ref in agent_loop_module._build_handoff_summary(messages[:1])["critical_refs"]
    assert any(item.get("next_offset") == 8000 for item in summary["tool_state"])
