from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from manyselves.runtime.cli_agents.adapters import CommandAdapter
from manyselves.runtime.cli_agents.decision import (
    Observation,
    PromptAgent,
    Verdict,
    agent_only,
    bounded,
)
from manyselves.runtime.cli_agents.decision_cli import (
    CappedAgent,
    CliCompleter,
    RandomAgent,
    SpendingCapReachedError,
    reply_text,
)
from manyselves.runtime.cli_agents.decision_jssp import Instance, JobShopEnv

# A stub CLI in Claude Code's stream-json format: picks the first legal action it is shown.
CLAUDE_STUB = r"""
import json, sys
prompt = sys.stdin.read()
legal = [l for l in prompt.splitlines() if l.startswith("Legal actions: ")]
first = legal[-1][len("Legal actions: "):].split(", ")[0] if legal else None
print(json.dumps({"type": "result", "num_turns": 1, "total_cost_usd": 0.01,
                  "usage": {"input_tokens": 100, "cache_read_input_tokens": 20, "output_tokens": 30},
                  "result": "thinking...\n" + json.dumps({"action": first})}))
"""

SMALL = Instance("small", durations=((3, 2, 2), (2, 1, 4), (4, 3, 1)), machines=((0, 1, 2), (1, 0, 2), (2, 1, 0)),
                 optimum=1, upper_bound=None, lower_bound=None)


def _completer(tmp_path: Path, cap: float | None = None) -> CliCompleter:
    adapter = CommandAdapter(argv=[sys.executable, "-c", CLAUDE_STUB], usage_format="claude")
    return CliCompleter(adapter, ledger=tmp_path / "calls.jsonl", max_cost_usd=cap, timeout=60)


def test_reply_text_reads_claude_and_codex(tmp_path: Path) -> None:
    claude = tmp_path / "c.jsonl"
    claude.write_text(json.dumps({"type": "result", "result": "a"}) + "\n", encoding="utf-8")
    codex = tmp_path / "x.jsonl"
    codex.write_text("\n".join(json.dumps(e) for e in [
        {"type": "item.completed", "item": {"type": "reasoning", "text": "no"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "b"}},
    ]) + "\n", encoding="utf-8")
    assert reply_text(claude) == "a"
    assert reply_text(codex) == "b"


def test_completer_records_usage_and_drives_an_episode(tmp_path: Path) -> None:
    completer = _completer(tmp_path)
    env = JobShopEnv(SMALL, max_steps=5)
    result = agent_only(env, CappedAgent(PromptAgent(complete=completer), max_calls=3))
    assert result.agent_calls == 3  # the cap's "stop" is not a call
    rows = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and completer.calls == 3
    assert rows[0]["input_tokens"] == 120 and rows[0]["output_tokens"] == 30
    assert completer.spent_usd == pytest.approx(0.03)
    assert all(step.valid for step in result.steps)


def test_spending_cap_stops_before_the_call(tmp_path: Path) -> None:
    completer = _completer(tmp_path, cap=0.015)
    completer("Legal actions: a, b")
    completer("Legal actions: a, b")
    with pytest.raises(SpendingCapReachedError):
        completer("Legal actions: a, b")
    # A new completer on the same ledger picks up the spending so far.
    assert _completer(tmp_path, cap=0.015).spent_usd == pytest.approx(0.02)


def test_random_agent_respects_restriction() -> None:
    from manyselves.runtime.cli_agents.decision import Candidate
    obs = Observation(task="t", state_text="s", verdict=Verdict(False, 1.0), steps_left=3, legal_actions=("x", "y"),
                      candidates=(Candidate("y", Verdict(False, 0.5)),), restricted=True)
    assert all(RandomAgent(seed).decide(obs).action == "y" for seed in range(5))


def test_capped_agent_ends_bounded_without_program_takeover() -> None:
    env = JobShopEnv(SMALL, max_steps=20)
    agent = CappedAgent(RandomAgent(0), max_calls=2)
    result = bounded(env, agent, k=3)
    assert agent.used == 2 and result.agent_calls == 2
    assert result.overridden == 0
    assert sum(s.by == "agent" for s in result.steps) == 2


def test_file_completer_round_trip(tmp_path: Path) -> None:
    import threading

    from manyselves.runtime.cli_agents.decision_cli import FileCompleter

    exchange = tmp_path / "x"
    completer = FileCompleter(exchange, ledger=tmp_path / "calls.jsonl", timeout=10, poll=0.01)

    def answer() -> None:
        for n in (1, 2):
            while not (exchange / f"prompt_{n}.txt").exists():
                time.sleep(0.01)
            tmp = exchange / f".reply_{n}.tmp"
            tmp.write_text(f'reply {n}\n{{"action": null}}', encoding="utf-8")
            tmp.replace(exchange / f"reply_{n}.txt")  # whole files only, as file_turn.py writes them

    worker = threading.Thread(target=answer, daemon=True)
    worker.start()
    assert completer("first")[0].startswith("reply 1")
    assert completer("second")[0].startswith("reply 2")
    worker.join()
    rows = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["call"] for r in rows] == [1, 2] and rows[1]["prompt_chars"] == len("second")
