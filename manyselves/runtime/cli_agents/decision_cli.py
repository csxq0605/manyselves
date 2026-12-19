"""Model-backed agents for the decision-authority experiments.

``CliCompleter`` turns a CLI adapter (``ClaudeCodeAdapter``, ``CodexExecAdapter``
or ``CommandAdapter``) into the ``prompt -> (reply_text, tokens)`` function that
``PromptAgent`` expects: one prompt, one CLI run, no tools, no session. Every call
is appended to a JSON-lines ledger with its usage and reported cost, so a run can
be costed afterwards and stopped once a spending cap is reached.

``FileCompleter`` hands each prompt to a decision maker outside the runner (for
example a model session that reads the prompt and answers with a tool call)
through a pair of files, and logs every exchange the same way.

``CappedAgent`` limits the number of model calls in one episode; when the cap is
reached it answers "stop", which every policy treats as the agent ending its turn.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from manyselves.runtime.cli_agents.adapters import CliAdapter, CliUsage, iter_events
from manyselves.runtime.cli_agents.decision import Agent, AgentDecision, Observation


class SpendingCapReachedError(RuntimeError):
    """Raised before a call once the ledger's reported cost reaches the cap."""


class ReplyTimeoutError(RuntimeError):
    """Raised when an outside decision maker leaves a prompt unanswered for too long."""


def reply_text(events: Path) -> str:
    """The final text answer in a Claude Code or Codex JSON event stream."""
    text = ""
    for event in iter_events(events):
        kind = event.get("type")
        if kind == "result" and isinstance(event.get("result"), str):
            text = event["result"]
        elif kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                text = item["text"]
    return text


@dataclass
class CliCompleter:
    adapter: CliAdapter
    ledger: Path
    max_cost_usd: float | None = None
    timeout: float = 300.0
    tag: dict[str, Any] = field(default_factory=dict)
    spent_usd: float = 0.0
    calls: int = 0

    def __post_init__(self) -> None:
        if self.ledger.exists():
            for row in iter_events(self.ledger):
                self.spent_usd += float(row.get("cost_usd") or 0.0)
                self.calls += 1

    def _env(self) -> dict[str, str]:
        keep = ("PATH", "HOME", "LANG", "LC_ALL", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", *self.adapter.env_keys())
        return {k: os.environ[k] for k in keep if k in os.environ}

    def __call__(self, prompt: str) -> tuple[str, int]:
        if self.max_cost_usd is not None and self.spent_usd >= self.max_cost_usd:
            raise SpendingCapReachedError(f"reported cost {self.spent_usd:.2f} USD reached the cap {self.max_cost_usd:.2f} USD")
        with tempfile.TemporaryDirectory() as tmp:
            events = Path(tmp) / "events.jsonl"
            started = time.monotonic()
            with events.open("wb") as out:
                proc = subprocess.run(self.adapter.command(), input=self.adapter.stdin(prompt), stdout=out,
                                      stderr=subprocess.PIPE, cwd=tmp, env=self._env(), timeout=self.timeout, check=False)
            usage: CliUsage = self.adapter.usage(events)
            text = reply_text(events)
            seconds = time.monotonic() - started
        cost = usage.cost_usd or 0.0
        self.spent_usd += cost
        self.calls += 1
        row = {**self.tag, "call": self.calls, "returncode": proc.returncode, "seconds": round(seconds, 2),
               "input_tokens": usage.input_tokens, "cached_input_tokens": usage.cached_input_tokens,
               "output_tokens": usage.output_tokens, "reasoning_output_tokens": usage.reasoning_output_tokens,
               "cost_usd": usage.cost_usd, "reply_tail": text[-300:],
               "stderr_tail": proc.stderr.decode("utf-8", "replace")[-300:] if proc.returncode else ""}
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return text, usage.total_tokens


@dataclass
class FileCompleter:
    """Exchanges prompts and replies through files in ``exchange``.

    Call ``n`` (from 1) writes ``prompt_<n>.txt`` and waits for ``reply_<n>.txt``; both
    files are written whole (temporary file, then rename). The ledger records the
    tag, call number, waiting time and the full reply. Token use is not visible here
    and is recorded as 0; the decision maker's own usage has to be read where it runs.
    """

    exchange: Path
    ledger: Path
    timeout: float = 1800.0
    poll: float = 0.5
    tag: dict[str, Any] = field(default_factory=dict)
    spent_usd: float = 0.0
    calls: int = 0

    def __post_init__(self) -> None:
        self.exchange.mkdir(parents=True, exist_ok=True)
        self.calls = len(list(self.exchange.glob("prompt_*.txt")))

    def __call__(self, prompt: str) -> tuple[str, int]:
        self.calls += 1
        n = self.calls
        write_whole(self.exchange / f"prompt_{n}.txt", prompt)
        reply = self.exchange / f"reply_{n}.txt"
        started = time.monotonic()
        while not reply.exists():
            if time.monotonic() - started > self.timeout:
                raise ReplyTimeoutError(f"no reply to prompt {n} within {self.timeout:.0f} s")
            time.sleep(self.poll)
        text = reply.read_text(encoding="utf-8")
        row = {**self.tag, "call": n, "seconds": round(time.monotonic() - started, 2),
               "prompt_chars": len(prompt), "reply": text}
        with self.ledger.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return text, 0


def write_whole(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


@dataclass
class CappedAgent:
    """Stops the agent after ``max_calls`` decisions in one episode."""

    inner: Agent
    max_calls: int
    used: int = 0

    def decide(self, observation: Observation) -> AgentDecision:
        if self.used >= self.max_calls:
            return AgentDecision(None, note="call cap reached", stop=True)
        self.used += 1
        return self.inner.decide(observation)


@dataclass
class RandomAgent:
    """Picks uniformly among offered candidates, else among legal actions. A no-cost floor and a test stub."""

    seed: int = 0
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def decide(self, observation: Observation) -> AgentDecision:
        pool = [c.action for c in observation.candidates] if observation.restricted else list(observation.legal_actions)
        if observation.propose:
            picks = tuple(self.rng.sample(pool, min(observation.propose, len(pool))))
            return AgentDecision(picks[0] if picks else None, proposals=picks)
        return AgentDecision(self.rng.choice(pool) if pool else None)


@dataclass
class FirstCandidateAgent:
    """Takes the program's top-ranked candidate when one is shown, else the first legal action."""

    def decide(self, observation: Observation) -> AgentDecision:
        if observation.propose:
            picks = tuple(observation.legal_actions[: observation.propose])
            return AgentDecision(picks[0] if picks else None, proposals=picks)
        if observation.candidates:
            return AgentDecision(observation.candidates[0].action)
        return AgentDecision(observation.legal_actions[0] if observation.legal_actions else None)


@dataclass
class NoisyOracleAgent:
    """An analysis stub with a prior of tunable quality: it proposes the ``k`` legal actions whose
    true outcome, plus Gaussian noise of scale ``noise``, is best. ``noise=0`` knows every outcome;
    a large ``noise`` is a random proposer. It peeks at the environment outside the meter, so it
    stands for a proposer's knowledge, not for a policy anyone could run."""

    env: Any
    noise: float
    seed: int = 0
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def decide(self, observation: Observation) -> AgentDecision:
        scored = []
        for action in observation.legal_actions:
            _child, verdict = self.env.simulate(observation.state, action)
            value = verdict.distance if verdict.feasible else float("inf")
            scored.append((value + self.rng.gauss(0.0, self.noise), action))
        scored.sort()
        picks = tuple(a for _, a in scored[: max(1, observation.propose)])
        return AgentDecision(picks[0] if picks else None, proposals=picks)
