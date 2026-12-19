"""Decision authority: who decides each step, a deterministic program or an agent.

An engineering task with a deterministic solver/judge can let either party make
every step decision. This module makes that allocation an explicit, measured
variable. All policies share one environment interface, one judge (the
environment's verdict, never the agent's own claim) and one meter, so their
results are comparable on success, wasted steps, agent tokens and solver calls.

Environment model: a state is advanced by committing actions (at most
``max_steps`` of them, like maneuvers in RestoreBench). ``simulate`` evaluates
an action without committing it; every simulate call is one solver call, and so
is every committed step. A program searches by simulating; an agent decides
from an ``Observation``.

Policies:

``program_only``      beam search under a solver-call budget, commits the best path.
``agent_only``        the agent picks every step from the legal actions.
``agent_with_ranking`` like ``agent_only`` plus ``k`` evenly spread candidates the
                      program simulated as advice (RestoreBench's single-agent form).
``cascade``           program search first; on failure hand over to the agent with
                      one of four hand-off contexts.
``bounded``           each step the program simulates the legal actions, keeps the
                      top ``k`` verified ones and the agent may only choose among them.
``progress_gated``    the program steps greedily while the progress signal improves and
                      hands the step to the agent after ``patience`` stalls; authority
                      returns to the program once the agent's step improves progress.
``fixed_handoff``     the program steps greedily for ``k`` steps, then the agent finishes.
``guarded``           splits authority into rights: the runtime keeps the commit right
                      (it verifies every proposal and commits the best one allowed by a
                      tabu memory) and the incumbent (the best verified state, which is
                      what the episode returns); the propose right sits with a lead party
                      and passes to the other one while the incumbent stagnates.
"""
from __future__ import annotations

import dataclasses
import json
import random
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

State = Hashable
Handoff = Literal["restart", "resume", "evidence", "full"]
HANDOFFS: tuple[Handoff, ...] = ("restart", "resume", "evidence", "full")


@dataclass(frozen=True)
class Verdict:
    """The environment's judgement of a state. ``distance`` is the progress signal (0 when solved)."""

    solved: bool
    distance: float
    feasible: bool = True
    detail: dict[str, Any] = field(default_factory=dict, compare=False)


class Environment(Protocol):
    name: str
    max_steps: int
    noise_floor: float

    def reset(self) -> State: ...

    def legal_actions(self, state: State) -> Sequence[str]: ...

    def simulate(self, state: State, action: str) -> tuple[State, Verdict]: ...

    def judge(self, state: State) -> Verdict: ...

    def describe(self, state: State) -> str: ...


@dataclass(frozen=True)
class Candidate:
    action: str
    verdict: Verdict


@dataclass(frozen=True)
class Evidence:
    path: tuple[str, ...]
    verdict: Verdict
    by: str


@dataclass(frozen=True)
class Observation:
    task: str
    state_text: str
    verdict: Verdict
    steps_left: int
    legal_actions: tuple[str, ...]
    candidates: tuple[Candidate, ...] = ()
    restricted: bool = False
    evidence: tuple[Evidence, ...] = ()
    transcript: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    propose: int = 0
    state: Any = field(default=None, compare=False, repr=False)  # for analysis stubs only; never rendered

    def render(self) -> str:
        lines = [
            f"Task: {self.task}",
            f"Current state: {self.state_text}",
            f"Judge: solved={self.verdict.solved} distance={self.verdict.distance:g}",
            f"Steps left: {self.steps_left}",
        ]
        if self.candidates:
            head = "Choose exactly one of these verified candidates" if self.restricted else "Program-simulated candidates (advice)"
            lines.append(head + ":")
            lines += [f"  {c.action}: distance={c.verdict.distance:g} solved={c.verdict.solved}" for c in self.candidates]
        if not self.restricted:
            lines.append("Legal actions: " + ", ".join(self.legal_actions))
        if self.evidence:
            lines.append("Evidence from earlier search:")
            lines += [f"  {' > '.join(e.path) or '(start)'}: distance={e.verdict.distance:g} ({e.by})" for e in self.evidence]
        if self.transcript:
            lines.append("Full earlier log:")
            lines += [f"  {t}" for t in self.transcript]
        lines += list(self.notes)
        if self.propose:
            lines.append(f'Reply with one JSON line: {{"actions": ["<action>", ...]}} naming up to {self.propose} '
                         'legal actions, best first. Each one is checked by the judge and the best checked one is applied.')
        else:
            lines.append('Reply with one JSON line: {"action": "<action>"} or {"action": null} to stop.')
        return "\n".join(lines)


@dataclass(frozen=True)
class AgentDecision:
    action: str | None
    tokens: int = 0
    note: str = ""
    stop: bool = False  # the agent has no decisions left (e.g. a call cap); not an invalid choice
    proposals: tuple[str, ...] = ()  # ranked actions, when the observation asked for proposals


class Agent(Protocol):
    def decide(self, observation: Observation) -> AgentDecision: ...


@dataclass(frozen=True)
class StepRecord:
    action: str
    by: Literal["program", "agent"]
    valid: bool
    distance: float


@dataclass
class EpisodeResult:
    policy: str
    solved: bool
    final_distance: float
    steps: list[StepRecord]
    solver_calls: int
    agent_calls: int
    agent_tokens: int
    overridden: int = 0
    settings: dict[str, Any] = field(default_factory=dict)
    final_state: Any = None

    @property
    def invalid_actions(self) -> int:
        return sum(1 for s in self.steps if not s.valid)

    @property
    def maneuvers(self) -> int:
        return len(self.steps)

    @property
    def agent_share(self) -> float:
        return sum(1 for s in self.steps if s.by == "agent") / len(self.steps) if self.steps else 0.0

    def row(self) -> dict[str, Any]:
        return {
            "policy": self.policy, **self.settings, "solved": self.solved, "final_distance": self.final_distance,
            "maneuvers": self.maneuvers, "invalid_actions": self.invalid_actions, "overridden": self.overridden,
            "agent_share": round(self.agent_share, 3), "solver_calls": self.solver_calls,
            "agent_calls": self.agent_calls, "agent_tokens": self.agent_tokens,
        }


class _Episode:
    """Committed trajectory plus the meter shared by every policy."""

    def __init__(self, env: Environment) -> None:
        self.env = env
        self.solver_calls = 0
        self.agent_calls = 0
        self.agent_tokens = 0
        self.overridden = 0
        self.agent_stopped = False
        self.steps: list[StepRecord] = []
        self.state = env.reset()
        self.verdict = self._judge(self.state)

    def _judge(self, state: State) -> Verdict:
        self.solver_calls += 1
        return self.env.judge(state)

    def simulate(self, state: State, action: str) -> tuple[State, Verdict]:
        self.solver_calls += 1
        return self.env.simulate(state, action)

    @property
    def steps_left(self) -> int:
        return self.env.max_steps - len(self.steps)

    @property
    def done(self) -> bool:
        return self.verdict.solved or self.steps_left <= 0

    def commit(self, action: str, by: Literal["program", "agent"]) -> bool:
        """Commit one step. An illegal action still uses a step and leaves the state as it was."""
        if action not in self.env.legal_actions(self.state):
            self.steps.append(StepRecord(action, by, False, self.verdict.distance))
            return False
        state, verdict = self.simulate(self.state, action)
        if not verdict.feasible:
            self.steps.append(StepRecord(action, by, False, self.verdict.distance))
            return False
        self.state, self.verdict = state, verdict
        self.steps.append(StepRecord(action, by, True, verdict.distance))
        return True

    def adopt(self, action: str, by: Literal["program", "agent"], state: State, verdict: Verdict) -> None:
        """Commit a step whose result was already simulated (no further solver call)."""
        self.state, self.verdict = state, verdict
        self.steps.append(StepRecord(action, by, True, verdict.distance))

    def ask(self, agent: Agent, observation: Observation) -> str | None:
        decision = agent.decide(observation)
        if decision.stop:
            self.agent_stopped = True
            return None
        self.agent_calls += 1
        self.agent_tokens += decision.tokens
        return decision.action

    def observe(self, **extra: Any) -> Observation:
        return Observation(
            task=self.env.name, state_text=self.env.describe(self.state), verdict=self.verdict,
            steps_left=self.steps_left, legal_actions=tuple(self.env.legal_actions(self.state)), state=self.state, **extra,
        )

    def result(self, policy: str, **settings: Any) -> EpisodeResult:
        return EpisodeResult(
            policy=policy, solved=self.verdict.solved, final_distance=self.verdict.distance, steps=self.steps,
            solver_calls=self.solver_calls, agent_calls=self.agent_calls, agent_tokens=self.agent_tokens,
            overridden=self.overridden, settings=settings, final_state=self.state,
        )


# ---------------------------------------------------------------- program side


@dataclass
class SearchResult:
    solved: bool
    path: tuple[str, ...]
    verdict: Verdict
    log: list[Evidence]


def beam_search(ep: _Episode, *, budget: int, width: int = 8, max_depth: int | None = None) -> SearchResult:
    """Breadth-by-depth beam search from the episode's current state, at most ``budget`` simulate calls."""
    depth_limit = ep.steps_left if max_depth is None else min(max_depth, ep.steps_left)
    start = ep.state
    best = (ep.verdict, ())
    frontier: list[tuple[State, tuple[str, ...], Verdict]] = [(start, (), ep.verdict)]
    seen = {start}
    log: list[Evidence] = []
    spent = 0
    for _ in range(depth_limit):
        children: list[tuple[State, tuple[str, ...], Verdict]] = []
        for state, path, _verdict in frontier:
            for action in ep.env.legal_actions(state):
                if spent >= budget:
                    break
                child, verdict = ep.simulate(state, action)
                spent += 1
                new_path = path + (action,)
                log.append(Evidence(new_path, verdict, "program"))
                if not verdict.feasible or child in seen:
                    continue
                seen.add(child)
                if verdict.solved:
                    return SearchResult(True, new_path, verdict, log)
                children.append((child, new_path, verdict))
                if verdict.distance < best[0].distance:
                    best = (verdict, new_path)
        if not children or spent >= budget:
            break
        children.sort(key=lambda item: (item[2].distance, item[1]))
        frontier = children[:width]
    return SearchResult(False, best[1], best[0], log)


def _scan(ep: _Episode, limit: int | None = None) -> list[Candidate]:
    """Simulate the legal actions of the current state (all, or ``limit`` evenly spread), best first."""
    actions = list(ep.env.legal_actions(ep.state))
    if limit is not None and limit < len(actions):
        stride = len(actions) / limit
        actions = [actions[int(i * stride)] for i in range(limit)]
    found = []
    for action in actions:
        _child, verdict = ep.simulate(ep.state, action)
        if verdict.feasible:
            found.append(Candidate(action, verdict))
    found.sort(key=lambda c: (not c.verdict.solved, c.verdict.distance, c.action))
    return found


def _improves(ep: _Episode, before: float, after: float) -> bool:
    """Whether progress improved beyond noise; an environment may define its own ``improves``."""
    custom = getattr(ep.env, "improves", None)
    if callable(custom):
        return bool(custom(before, after))
    return before - after > ep.env.noise_floor


# ---------------------------------------------------------------- policies


def program_only(env: Environment, *, budget: int, width: int = 8) -> EpisodeResult:
    ep = _Episode(env)
    if not ep.verdict.solved:
        found = beam_search(ep, budget=budget, width=width)
        for action in found.path:
            ep.commit(action, "program")
    return ep.result("program_only", budget=budget, width=width)


def _agent_loop(ep: _Episode, agent: Agent, *, ranking: int | None = None, first_extra: dict[str, Any] | None = None) -> None:
    extra = dict(first_extra or {})
    while not ep.done:
        if ranking:
            extra["candidates"] = tuple(_scan(ep, ranking))
        action = ep.ask(agent, ep.observe(**extra))
        extra = {}
        if action is None:
            break
        ep.commit(action, "agent")


def agent_only(env: Environment, agent: Agent) -> EpisodeResult:
    ep = _Episode(env)
    _agent_loop(ep, agent)
    return ep.result("agent_only")


def agent_with_ranking(env: Environment, agent: Agent, *, k: int = 12) -> EpisodeResult:
    ep = _Episode(env)
    _agent_loop(ep, agent, ranking=k)
    return ep.result("agent_with_ranking", k=k)


def _handoff_extra(found: SearchResult, handoff: Handoff, keep: int) -> dict[str, Any]:
    if handoff in ("restart", "resume"):
        return {}
    ranked = sorted(found.log, key=lambda e: (e.verdict.distance, len(e.path)))
    summary = (Evidence(found.path, found.verdict, "program-best"),) + tuple(ranked[:keep])
    extra: dict[str, Any] = {"evidence": summary}
    if handoff == "full":
        extra["transcript"] = tuple(f"{' > '.join(e.path)} -> distance={e.verdict.distance:g}" for e in found.log)
    return extra


def cascade(env: Environment, agent: Agent, *, budget: int, width: int = 8, handoff: Handoff = "evidence", keep: int = 5) -> EpisodeResult:
    """Program first; if it fails, the agent takes over.

    ``restart``  agent starts from the initial state and sees nothing of the search (SWE-Router's choice).
    ``resume``   the program's best path is committed; the agent continues from there, told nothing more.
    ``evidence`` as ``resume`` plus the best path and the ``keep`` best simulated paths.
    ``full``     as ``evidence`` plus the whole search log.
    """
    if handoff not in HANDOFFS:
        raise ValueError(f"unknown handoff {handoff!r}")
    ep = _Episode(env)
    if not ep.verdict.solved:
        found = beam_search(ep, budget=budget, width=width)
        if found.solved or handoff != "restart":
            for action in found.path:
                ep.commit(action, "program")
        if not ep.done:
            _agent_loop(ep, agent, first_extra=_handoff_extra(found, handoff, keep))
    return ep.result("cascade", budget=budget, width=width, handoff=handoff)


def bounded(env: Environment, agent: Agent, *, k: int = 3, scan: int | None = None) -> EpisodeResult:
    """The program enumerates, simulates and filters; the agent judges among the top ``k``.

    A choice outside the offered set is overridden by the program's best candidate.
    The program also decides when to stop: it ends the episode once solved or when no
    feasible candidate remains.
    """
    ep = _Episode(env)
    while not ep.done:
        offered = _scan(ep, scan)[:k]
        if not offered:
            break
        if offered[0].verdict.solved or len(offered) == 1:
            ep.commit(offered[0].action, "program")
            continue
        action = ep.ask(agent, ep.observe(candidates=tuple(offered), restricted=True))
        if ep.agent_stopped:
            break
        if action not in {c.action for c in offered}:
            ep.overridden += 1
            ep.commit(offered[0].action, "program")
        else:
            ep.commit(action, "agent")
    return ep.result("bounded", k=k, scan=scan)


def progress_gated(env: Environment, agent: Agent, *, patience: int = 0, scan: int | None = None) -> EpisodeResult:
    """The program holds authority while its greedy step improves the progress signal.

    After more than ``patience`` consecutive program steps without improvement (or when no
    improving action exists and patience is 0) the step goes to the agent, which sees the
    candidates the program already simulated. Authority returns to the program once an
    agent step improves progress.
    """
    ep = _Episode(env)
    stalls = 0
    holder: Literal["program", "agent"] = "program"
    while not ep.done:
        before = ep.verdict.distance
        candidates = tuple(_scan(ep, scan))
        if holder == "program":
            best = candidates[0] if candidates else None
            improving = best is not None and (best.verdict.solved or _improves(ep, before, best.verdict.distance))
            if improving or (best is not None and stalls < patience):
                ep.commit(best.action, "program")
                stalls = 0 if improving else stalls + 1
                continue
            holder = "agent"
        action = ep.ask(agent, ep.observe(candidates=candidates))
        if action is None:
            break
        ep.commit(action, "agent")
        if _improves(ep, before, ep.verdict.distance):
            holder, stalls = "program", 0
    return ep.result("progress_gated", patience=patience, scan=scan)


def fixed_handoff(env: Environment, agent: Agent, *, k: int, scan: int | None = None) -> EpisodeResult:
    """Program steps greedily for ``k`` steps, then the agent decides every remaining step."""
    ep = _Episode(env)
    while not ep.done and len(ep.steps) < k:
        candidates = _scan(ep, scan)
        if not candidates:
            break
        ep.commit(candidates[0].action, "program")
    _agent_loop(ep, agent)
    return ep.result("fixed_handoff", k=k, scan=scan)


# ---------------------------------------------------------------- agents backed by a model


def parse_action(text: str) -> str | None:
    """Read ``{"action": ...}`` from the last JSON line of a model reply; ``None`` if absent."""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                return None
            action = value.get("action") if isinstance(value, dict) else None
            return action if isinstance(action, str) else None
    return None


def parse_actions(text: str) -> tuple[str, ...]:
    """Read ``{"actions": [...]}`` (or a single ``{"action": ...}``) from the last JSON line of a reply."""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                return ()
            if not isinstance(value, dict):
                return ()
            many = value.get("actions")
            if isinstance(many, list):
                return tuple(a for a in many if isinstance(a, str))
            one = value.get("action")
            return (one,) if isinstance(one, str) else ()
    return ()


@dataclass
class PromptAgent:
    """An agent backed by any completion function ``prompt -> (reply_text, tokens)``.

    The function can wrap a CLI step (``cli_step``), an API call or a stub; this
    class only renders the observation and parses the reply.
    """

    complete: Callable[[str], tuple[str, int]]
    preamble: str = ""

    def decide(self, observation: Observation) -> AgentDecision:
        prompt = (self.preamble + "\n\n" if self.preamble else "") + observation.render()
        text, tokens = self.complete(prompt)
        if observation.propose:
            proposals = parse_actions(text)
            return AgentDecision(proposals[0] if proposals else None, tokens, note=text[-200:], proposals=proposals)
        return AgentDecision(parse_action(text), tokens, note=text[-200:])


GUARD_NOTE_MOVES = 8


def guarded(
    env: Environment, agent: Agent | None, *, budget: int, lead: Literal["program", "agent"] = "program",
    patience: int = 10, turn: int = 3, k: int = 3, tenure: int = 8, seed: int | None = None,
    adapt: bool = False, probe_every: int = 4, scan_share: float | None = None,
    scan_empty: bool = False,
) -> EpisodeResult:
    """Separate the rights to propose, commit and keep; give the propose right by measured stagnation.

    Each iteration one party proposes moves and the runtime commits:

    * the program proposes every legal action (one solver call each, as a neighbourhood scan);
    * the agent proposes up to ``k`` legal actions in one call; the runtime simulates them (one
      solver call each). It sees the incumbent, the tabu list and the recent moves.

    The runtime commits the best simulated proposal that the tabu memory allows (the reverse of a
    committed move is forbidden for ``tenure`` iterations unless it would beat the incumbent;
    if every proposal is forbidden, the one whose ban ends first). It keeps the incumbent, the best
    state verified so far, and returns it, so no party can make the reported result worse than a
    state it has already seen. The ``lead`` party proposes by default; after ``patience``
    iterations without a new incumbent the other party proposes for up to ``turn`` iterations
    (fewer if it finds a new incumbent). With ``agent=None``, or once the agent stops, the program
    proposes throughout, which is a plain tabu search. The episode ends when ``budget`` solver calls
    are spent or the task is solved. A turn in which none of the agent's proposals is legal and
    feasible moves nothing and counts as a turn without improvement. Environments supply ``inverse(action)`` for the tabu memory;
    without it no move is forbidden. ``seed`` shuffles the program's scan order, which breaks ties
    at random (``None`` keeps the environment's order).

    With ``adapt`` the runtime sets the number of proposals it asks for (between 1 and ``k``) from
    how often the agent's first proposal turns out to be the best of its verified proposals: a
    proposer whose ranking the judge keeps confirming gets fewer checks per turn and so more turns;
    one whose ranking is no better than chance gets the full ``k``. At one proposal it asks for two
    every ``probe_every``-th agent turn so that agreement stays measurable.

    The historical ``scan_empty=True`` control falls back to a program scan when
    no proposal is feasible, even if that spends all of the remaining budget.
    Leave this off for the coverage policy.

    With ``scan_share`` the program proposes only when a scan of its neighbourhood costs at most
    that share of the solver calls left; otherwise the agent keeps (or takes) the propose right.
    This is the coverage rule: where one program turn would verify a large neighbourhood at a
    large share of the budget, the turn goes to the party whose proposals cost no solver calls.
    """
    rng = random.Random(seed) if seed is not None else None
    ep = _Episode(env)
    inverse = getattr(env, "inverse", None)
    tabu: dict[str, int] = {}
    incumbent = (ep.state, ep.verdict)
    other: Literal["program", "agent"] = "agent" if lead == "program" else "program"
    holder, held, since_best, iteration = lead, 0, 0, 0
    agent_live = agent is not None
    agent_iters = 0
    recent: list[str] = []
    width, agreement, widths = k, 0.5, []
    scans_skipped = 0

    def choose(scored: list[tuple[str, State, Verdict]]) -> tuple[str, State, Verdict] | None:
        allowed = [s for s in scored if tabu.get(s[0], 0) < iteration or s[2].distance < incumbent[1].distance]
        pool = allowed or sorted(scored, key=lambda s: tabu.get(s[0], 0))[:1]
        return min(pool, key=lambda s: s[2].distance) if pool else None

    while not ep.verdict.solved and ep.solver_calls < budget and ep.steps_left > 0:
        iteration += 1
        by: Literal["program", "agent"] = holder if (holder == "program" or agent_live) else "program"
        if (by == "program" and agent_live and scan_share is not None
                and len(ep.env.legal_actions(ep.state)) > scan_share * (budget - ep.solver_calls)):
            by = "agent"
            scans_skipped += 1
        scored: list[tuple[str, State, Verdict]] = []
        if by == "agent":
            assert agent is not None
            notes = (f"Incumbent (best verified so far, kept by the runtime): distance={incumbent[1].distance:g}",
                     "Forbidden for now (tabu, undo recent moves): " + (", ".join(a for a, t in tabu.items() if t >= iteration) or "none"),
                     "Recent moves: " + (" > ".join(recent[-GUARD_NOTE_MOVES:]) or "none"))
            ask = k
            if adapt:
                ask = 2 if width == 1 and k > 1 and agent_iters % probe_every == probe_every - 1 else width
                widths.append(ask)
            notes += (f"Solver checks left: {budget - ep.solver_calls} (each proposal you make uses one).",)
            observation = dataclasses.replace(ep.observe(notes=notes, propose=ask), steps_left=budget - ep.solver_calls)
            decision = agent.decide(observation)
            if decision.stop:
                agent_live = False
            else:
                ep.agent_calls += 1
                ep.agent_tokens += decision.tokens
                agent_iters += 1
                legal = set(ep.env.legal_actions(ep.state))
                wanted = [a for a in dict.fromkeys(decision.proposals or ((decision.action,) if decision.action else ())) if a in legal][:ask]
                if not wanted:
                    ep.steps.append(StepRecord(str(decision.action), "agent", False, ep.verdict.distance))
                for action in wanted:
                    if ep.solver_calls >= budget:
                        break
                    child, verdict = ep.simulate(ep.state, action)
                    if verdict.feasible:
                        scored.append((action, child, verdict))
                if adapt and len(scored) >= 2:
                    agree = min(scored, key=lambda s: s[2].distance)[0] == scored[0][0]
                    agreement = 0.7 * agreement + 0.3 * float(agree)
                    if agreement >= 0.6:
                        width = max(1, width - 1)
                    elif agreement <= 0.35:
                        width = min(k, width + 1)
            if not scored and agent_live and not scan_empty:
                # The agent's proposals were all illegal or infeasible: the turn is spent and nothing
                # moves. Falling back to a program scan here would spend a whole neighbourhood of
                # solver calls on the agent's mistake, which in a large neighbourhood is the budget.
                since_best += 1
                if holder != lead:
                    held += 1
                    if held >= turn:
                        holder, since_best = lead, 0
                elif since_best >= patience:
                    holder, held = other, 0
                continue
            if not scored:
                by = "program"
        if by == "program":
            order = list(ep.env.legal_actions(ep.state))
            if rng is not None:
                rng.shuffle(order)
            for action in order:
                if ep.solver_calls >= budget:
                    break
                child, verdict = ep.simulate(ep.state, action)
                if verdict.feasible:
                    scored.append((action, child, verdict))
        pick = choose(scored)
        if pick is None:
            break
        action, child, verdict = pick
        ep.adopt(action, by, child, verdict)
        recent.append(action)
        if callable(inverse):
            undo = inverse(action)
            if undo:
                tabu[undo] = iteration + tenure
        improved = verdict.distance < incumbent[1].distance
        if improved:
            incumbent = (child, verdict)
            since_best = 0
        else:
            since_best += 1
        if holder == lead:
            if since_best >= patience and (other == "program" or agent_live):
                holder, held = other, 0
        else:
            held += 1
            if improved or held >= turn:
                holder, since_best = lead, 0
    ep.state, ep.verdict = incumbent
    return ep.result("guarded", budget=budget, lead=lead, patience=patience, turn=turn, k=k, tenure=tenure,
                     seed=seed, agent_iterations=agent_iters, adapt=adapt,
                     mean_width=round(sum(widths) / len(widths), 2) if widths else None,
                     scan_share=scan_share, scans_skipped=scans_skipped,
                     **({"scan_empty": True} if scan_empty else {}))


POLICIES: dict[str, Callable[..., EpisodeResult]] = {
    "program_only": program_only,
    "agent_only": agent_only,
    "agent_with_ranking": agent_with_ranking,
    "cascade": cascade,
    "bounded": bounded,
    "progress_gated": progress_gated,
    "fixed_handoff": fixed_handoff,
    "guarded": guarded,
}


def gap_recovered(policy_rate: float, agent_rate: float, oracle_rate: float) -> float | None:
    """Share of the agent-to-oracle success gap that a policy recovers; ``None`` if there is no gap."""
    gap = oracle_rate - agent_rate
    return None if gap <= 0 else (policy_rate - agent_rate) / gap
