"""A controllable environment and stand-in agents for checking decision-authority policies.

``CoupledValves`` has a known optimal solution length, a deterministic judge and a
progress signal, and coupling between actions so that greedy program steps can
stall. ``LookaheadAgent`` stands in for a model: it reasons by private lookahead
(not metered as solver calls) and errs with a set probability. Its token count
grows with the observation it is shown, so hand-off contexts differ in cost.
These exist to verify policy behaviour and accounting before real benchmarks and
real models are attached; results on them are not evidence about real agents.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

from manyselves.runtime.cli_agents.decision import AgentDecision, Observation, Verdict


@dataclass
class CoupledValves:
    start: tuple[int, ...]
    vectors: tuple[tuple[int, ...], ...]
    bound: int = 4
    max_steps: int = 10
    name: str = "coupled-valves"
    noise_floor: float = 0.0

    def reset(self) -> tuple[int, ...]:
        return self.start

    def _apply(self, state: tuple[int, ...], action: str) -> tuple[int, ...]:
        index, sign = int(action[1:-1]), (1 if action[-1] == "+" else -1)
        return tuple(x + sign * v for x, v in zip(state, self.vectors[index]))

    def legal_actions(self, state: tuple[int, ...]) -> list[str]:
        out = []
        for i in range(len(self.vectors)):
            for sign in "+-":
                action = f"v{i}{sign}"
                if all(abs(x) <= self.bound for x in self._apply(state, action)):
                    out.append(action)
        return out

    def judge(self, state: tuple[int, ...]) -> Verdict:
        distance = float(sum(abs(x) for x in state))
        return Verdict(solved=distance == 0, distance=distance)

    def simulate(self, state: tuple[int, ...], action: str) -> tuple[tuple[int, ...], Verdict]:
        child = self._apply(state, action)
        return child, self.judge(child)

    def describe(self, state: tuple[int, ...]) -> str:
        return "levels=" + ",".join(str(x) for x in state)

    def shortest(self, state: tuple[int, ...] | None = None, limit: int | None = None) -> list[str] | None:
        """Exact shortest solution by breadth-first search (for ground truth; unmetered)."""
        origin = self.start if state is None else state
        limit = self.max_steps if limit is None else limit
        if self.judge(origin).solved:
            return []
        queue = deque([(origin, [])])
        seen = {origin}
        while queue:
            node, path = queue.popleft()
            if len(path) >= limit:
                continue
            for action in self.legal_actions(node):
                child = self._apply(node, action)
                if child in seen:
                    continue
                if self.judge(child).solved:
                    return path + [action]
                seen.add(child)
                queue.append((child, path + [action]))
        return None


def make_instance(seed: int, *, dims: int = 6, valves: int = 8, depth: int = 4, bound: int = 4, max_steps: int = 10) -> CoupledValves:
    """A random instance solvable in at most ``depth`` steps (built by walking away from the goal)."""
    rng = random.Random(seed)
    vectors = []
    for _ in range(valves):
        vec = [0] * dims
        for j in rng.sample(range(dims), rng.choice((2, 3))):
            vec[j] = rng.choice((-1, 1))
        vectors.append(tuple(vec))
    env = CoupledValves(start=tuple([0] * dims), vectors=tuple(vectors), bound=bound, max_steps=max_steps, name=f"valves-{seed}")
    state = env.start
    for _ in range(depth):
        state = env._apply(state, rng.choice(env.legal_actions(state)))
    env.start = state
    return env


@dataclass
class LookaheadAgent:
    """Stand-in agent: picks the first move of a shortest path found by private lookahead."""

    env: CoupledValves
    horizon: int = 3
    error_rate: float = 0.0
    seed: int = 0
    base_tokens: int = 400
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def _state(self, observation: Observation) -> tuple[int, ...]:
        return tuple(int(x) for x in observation.state_text.split("=", 1)[1].split(","))

    def decide(self, observation: Observation) -> AgentDecision:
        tokens = self.base_tokens + len(observation.render()) // 4
        options = [c.action for c in observation.candidates] if observation.restricted else list(observation.legal_actions)
        if not options:
            return AgentDecision(None, tokens)
        if self.rng.random() < self.error_rate:
            return AgentDecision(self.rng.choice(options), tokens, note="error")
        state = self._state(observation)
        horizon = min(self.horizon, observation.steps_left)
        best, best_key = options[0], None
        for action in options:
            child = self.env._apply(state, action)
            rest = self.env.shortest(child, max(horizon - 1, 0))
            key = (0, len(rest)) if rest is not None else (1, self.env.judge(child).distance)
            if best_key is None or key < best_key:
                best, best_key = action, key
        return AgentDecision(best, tokens)


@dataclass
class ScriptedAgent:
    """Returns a fixed sequence of actions, then stops."""

    actions: list[str | None]
    tokens: int = 100
    seen: list[Observation] = field(default_factory=list)

    def decide(self, observation: Observation) -> AgentDecision:
        self.seen.append(observation)
        action = self.actions.pop(0) if self.actions else None
        return AgentDecision(action, self.tokens)
