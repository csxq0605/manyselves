import json

from manyselves.runtime.cli_agents import ClaudeCodeAdapter, CodexExecAdapter
from manyselves.runtime.cli_agents.adapters import claude_usage, codex_usage


def test_codex_command_matches_round_16_invocation():
    cmd = CodexExecAdapter(model="gpt-6.3-astra", executable=["node", "codex.js"], writable_roots=["/ledger"]).command()
    assert cmd[:3] == ["node", "codex.js", "exec"]
    assert ["-s", "workspace-write"] == cmd[cmd.index("-s"):cmd.index("-s") + 2]
    assert 'model_reasoning_effort="medium"' in cmd
    assert cmd[cmd.index("--add-dir") + 1] == "/ledger"
    assert cmd[-2:] == ["--json", "-"]


def test_claude_command():
    cmd = ClaudeCodeAdapter(model="opus", allowed_tools=["Bash", "Edit"]).command()
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[cmd.index("--allowedTools") + 1] == "Bash,Edit"


def test_codex_usage_sums_turns_and_skips_noise(tmp_path):
    events = tmp_path / "events.jsonl"
    rows = [
        {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 7, "reasoning_output_tokens": 3}},
        {"type": "item.completed", "item": {}},
        {"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 5}},
    ]
    events.write_text("not json\n" + "\n".join(json.dumps(r) for r in rows) + "\n{broken", encoding="utf-8")
    usage = codex_usage(events)
    assert (usage.input_tokens, usage.cached_input_tokens, usage.output_tokens, usage.turns) == (150, 60, 12, 2)
    assert usage.reasoning_output_tokens == 3 and usage.total_tokens == 162 and usage.reported


def test_claude_usage_counts_cache_as_input(tmp_path):
    events = tmp_path / "events.jsonl"
    events.write_text(json.dumps({"type": "result", "num_turns": 4, "total_cost_usd": 0.5, "usage": {
        "input_tokens": 10, "cache_read_input_tokens": 80, "cache_creation_input_tokens": 10, "output_tokens": 20}}), encoding="utf-8")
    usage = claude_usage(events)
    assert (usage.input_tokens, usage.cached_input_tokens, usage.cache_write_input_tokens) == (100, 80, 10)
    assert usage.cost_usd == 0.5 and usage.turns == 4


def test_missing_events_mean_unreported_usage(tmp_path):
    assert not codex_usage(tmp_path / "none.jsonl").reported


def test_subagent_switches():
    codex = CodexExecAdapter(model="m")
    assert "agents.enabled=false" in codex.with_subagents(False).command()
    assert "agents.enabled=true" in codex.with_subagents(True).command()
    assert not any("agents.enabled" in a for a in codex.command())
    claude = ClaudeCodeAdapter(model="m")
    off = claude.with_subagents(False).command()
    assert off[off.index("--disallowedTools") + 1] == "Agent"
    assert "--disallowedTools" not in claude.with_subagents(True).command()
    assert codex.with_subagents(False).fingerprint() != codex.with_subagents(True).fingerprint()
