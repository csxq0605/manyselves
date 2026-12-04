"""Gates for changing how a pack is written without changing what it does.

- ``plan_skeleton`` (G1): a compiled plan as one line per action that does
  something, in control-flow order, nested workflows expanded beneath the
  action that runs them.  Data plumbing (``set_variable`` and the like) and
  action ids are left out; where a value comes from is written as the step
  that produced it (``tool diagnosis-base.mode``).  Two plans that do the
  same thing give the same lines once renamed Tools are mapped.
- ``Recording``, ``record_run`` and ``same_behaviour`` (G2): what a finished
  Run did, read from its directory -- the model turns of each conversation
  and where each conversation was forked from, the Tool calls models made,
  the program steps executed, the published results and the deliverable
  files -- and the differences between two Runs.  Run ids, the workspace
  path and times are replaced by placeholders, so two Runs of the same
  scripted model compare equal.
- ``ModelGuard`` (G3): a model that answers no turn and remembers which it
  was asked.  A Run executed again in place with it must ask it only the
  turns that failed the first time, and deliver the same.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from manyselves.kernel.workflow.models import (
    AppendVariableAction,
    ConditionGroupAction,
    CreateConversationAction,
    EndWorkflowAction,
    FailWorkflowAction,
    ForEachAction,
    ForkConversationAction,
    GotoAction,
    IfAction,
    InvokeAgentAction,
    InvokeToolAction,
    ItemCondition,
    JoinAction,
    MapAction,
    MergeVariableAction,
    ParallelAction,
    PublishResultAction,
    RequestInputAction,
    ResetConversationAction,
    ResolveConversationAction,
    ResolvedAction,
    ResolvedPlan,
    SelectRecordsAction,
    SetVariableAction,
    SubworkflowAction,
    UpsertRecordsAction,
    ValidateContractAction,
    VariableCondition,
    WaitInputAction,
)
from manyselves.runtime.tool_journal import read_entries

# -- G1: the plan skeleton ------------------------------------------------------

_EXIT = "<exit>"
_INDENT = "  "


def plan_skeleton(
    plan: ResolvedPlan,
    *,
    tool_map: Mapping[str, str] | None = None,
    bundle: Mapping[str, ResolvedPlan] | None = None,
) -> list[str]:
    """One line per action that does something, in control-flow order.

    - ``invoke_agent`` -> ``agent <agent> <task> in <conversation>``, the
      conversation written as its key and what it was forked from;
    - ``invoke_tool`` -> ``tool <tool_map.get(tool, tool)>``;
    - ``create/fork/resolve/reset_conversation`` -> ``conv create|fork|resolve|reset <key>``
      (``from <source>`` for a fork);
    - ``map`` -> ``map over <items> key=<field> where=<...> x<concurrency>``
      (``errors`` when failed items are recorded, ``lead`` when the first
      item starts alone), the item's workflow indented beneath it;
    - ``subworkflow`` -> ``subflow``, the workflow indented beneath it;
    - ``if`` -> ``if <value> <op> <literal>`` with ``then:`` and ``else:``
      blocks, up to where the two branches meet again; ``condition_group``
      -> ``cases`` with a block per branch and ``otherwise:``;
    - ``for_each`` -> ``each <items>`` with the body indented;
    - ``parallel`` -> ``together x<n>`` with a block per branch;
    - a jump back to an action already on the way -> ``again from: <its line>``;
    - ``request_input``, ``wait_input``, ``validate_contract``,
      ``publish_result``, ``end_workflow``, ``fail_workflow`` as written,
      with where their value comes from.

    ``bundle`` holds the nested workflows' plans; the root plan's
    ``subworkflow_plans`` by default (a nested plan does not carry them).
    """

    walker = _Walker(
        plan,
        bundle=dict(plan.subworkflow_plans if bundle is None else bundle),
        tool_map=dict(tool_map or {}),
        env={},
        stack=(plan.workflow_id,),
    )
    if plan.input_variable:
        walker.env[plan.input_variable] = "input"
    return walker.run()


class _Walker:
    def __init__(
        self,
        plan: ResolvedPlan,
        *,
        bundle: dict[str, ResolvedPlan],
        tool_map: dict[str, str],
        env: dict[str, Any],
        stack: tuple[str, ...],
    ) -> None:
        self.plan = plan
        self.bundle = bundle
        self.tool_map = tool_map
        self.env = env
        self.stack = stack
        self.actions: dict[str, ResolvedAction] = {action.id: action for action in plan.actions}
        order = [action.id for action in plan.actions]
        self.following = {
            action_id: order[index + 1] if index + 1 < len(order) else _EXIT
            for index, action_id in enumerate(order)
        }
        self.successors = {action.id: self._successors(action) for action in plan.actions}
        self.meet = _immediate_post_dominators(self.successors)

    def run(self) -> list[str]:
        start = self.plan.entry_action_id or (self.plan.actions[0].id if self.plan.actions else _EXIT)
        return self.walk(start, _EXIT, frozenset())

    # -- control flow ----------------------------------------------------------------
    def _successors(self, action: ResolvedAction) -> list[str]:
        if isinstance(action, IfAction):
            return [action.then, action.otherwise]
        if isinstance(action, ConditionGroupAction):
            return [*(branch.target for branch in action.branches), action.default]
        if isinstance(action, GotoAction):
            return [action.target]
        if isinstance(action, ForEachAction):
            return [action.body, action.after]
        if isinstance(action, ParallelAction):
            return [*action.branches.values(), action.join]
        if isinstance(action, EndWorkflowAction | FailWorkflowAction):
            return [_EXIT]
        return [self.following[action.id]]

    def walk(self, node: str, stop: str, active: frozenset[str]) -> list[str]:
        lines: list[str] = []
        while node not in (stop, _EXIT):
            if node in active:
                lines.append(f"again from: {self.label(node)}")
                return lines
            active = active | {node}
            action = self.actions[node]
            if isinstance(action, IfAction):
                meet = self.meet.get(node, _EXIT)
                lines.append(f"if {self.condition(action.condition)}")
                lines.extend(self.branches([("then:", action.then), ("else:", action.otherwise)], meet, active))
                node = meet
                continue
            if isinstance(action, ConditionGroupAction):
                meet = self.meet.get(node, _EXIT)
                lines.append("cases")
                blocks = [(f"when {self.condition(branch.condition)}:", branch.target) for branch in action.branches]
                lines.extend(self.branches([*blocks, ("otherwise:", action.default)], meet, active))
                node = meet
                continue
            if isinstance(action, GotoAction):
                node = action.target
                continue
            if isinstance(action, ForEachAction):
                items = self.source(action.items_variable)
                self.env[action.item_variable] = f"each of {items}"
                lines.append(f"each {items}")
                lines.extend(self.indented(self.walk(action.body, node, active)))
                node = action.after
                continue
            if isinstance(action, ParallelAction):
                width = action.max_concurrency or len(action.branches)
                lines.append(f"together x{width}")
                blocks = [(f"branch {name}:", target) for name, target in sorted(action.branches.items())]
                lines.extend(self.branches(blocks, action.join, active))
                node = action.join
                continue
            lines.extend(self.step(action))
            if isinstance(action, EndWorkflowAction | FailWorkflowAction):
                return lines
            node = self.following[node]
        return lines

    def branches(self, blocks: list[tuple[str, str]], meet: str, active: frozenset[str]) -> list[str]:
        before = dict(self.env)
        after: list[dict[str, Any]] = []
        lines: list[str] = []
        for title, target in blocks:
            self.env = dict(before)
            body = self.walk(target, meet, active)
            after.append(self.env)
            lines.append(_INDENT + title)
            lines.extend(self.indented(body or ["(nothing)"], 2))
        self.env = _joined(after)
        return lines

    def label(self, node: str) -> str:
        seen: set[str] = set()
        while node != _EXIT and node not in seen:
            seen.add(node)
            action = self.actions[node]
            if isinstance(action, IfAction):
                return f"if {self.condition(action.condition)}"
            if isinstance(action, ForEachAction):
                return f"each {self.source(action.items_variable)}"
            if isinstance(action, ParallelAction | ConditionGroupAction):
                return "together" if isinstance(action, ParallelAction) else "cases"
            if isinstance(action, GotoAction):
                node = action.target
                continue
            lines = self.step(action, quiet=True)
            if lines:
                return lines[0]
            node = self.following[node]
        return "(end)"

    @staticmethod
    def indented(lines: list[str], depth: int = 1) -> list[str]:
        return [_INDENT * depth + line for line in lines]

    # -- one action ---------------------------------------------------------------------
    def step(self, action: ResolvedAction, *, quiet: bool = False) -> list[str]:
        """The action's lines; unless ``quiet``, what it writes is remembered."""

        env = dict(self.env) if quiet else self.env
        lines: list[str] = []
        if isinstance(action, InvokeToolAction):
            tool = self.tool_map.get(action.tool, action.tool)
            lines.append(f"tool {tool}")
            env[action.output_variable] = f"tool {tool}"
        elif isinstance(action, InvokeAgentAction):
            lines.append(f"agent {action.agent} {action.task} in {self.source(action.conversation_variable)}")
            env[action.output_variable] = f"agent {action.task}"
        elif isinstance(action, CreateConversationAction | ResetConversationAction | ResolveConversationAction):
            verb = {CreateConversationAction: "create", ResetConversationAction: "reset", ResolveConversationAction: "resolve"}[type(action)]
            key = self.conversation_key(action.conversation_key, action.key_variable)
            mode = "" if action.mode == "run" else f" ({action.mode})"
            lines.append(f"conv {verb} {key}{mode}")
            env[action.output_variable] = key if verb == "create" else f"{verb} {key}"
        elif isinstance(action, ForkConversationAction):
            key = self.conversation_key(action.conversation_key, action.key_variable)
            source = self.source(action.source_variable)
            mode = "" if action.mode == "run" else f" ({action.mode})"
            lines.append(f"conv fork {key} from {source}{mode}")
            env[action.output_variable] = f"{key} < {source}"
        elif isinstance(action, MapAction):
            items = self.source(action.items_variable)
            lines.append(self.map_line(action, items))
            lines.extend(self.indented(self.child(action, items)))
            env[action.output_variable] = f"results of map over {items}"
            if action.errors_variable:
                env[action.errors_variable] = f"errors of map over {items}"
        elif isinstance(action, SubworkflowAction):
            lines.append("subflow")
            lines.extend(self.indented(self.child(action, None)))
            env[action.output_variable] = f"subflow {action.child_output_name}"
        elif isinstance(action, RequestInputAction | WaitInputAction):
            lines.append(f"{action.kind.value} {action.interaction}")
            env[action.output_variable] = f"answer to {action.interaction}"
        elif isinstance(action, ValidateContractAction):
            lines.append(f"validate {action.contract}")
            env[action.output_variable] = self.source(action.input_variable)
        elif isinstance(action, PublishResultAction):
            lines.append(f"publish_result {action.output} {action.output_name} <- {self.source(action.input_variable)}")
        elif isinstance(action, EndWorkflowAction):
            contract = f" ({action.output_contract})" if action.output_contract else ""
            lines.append(f"end_workflow {action.output_name}{contract} <- {self.source(action.output_variable)}")
        elif isinstance(action, FailWorkflowAction):
            lines.append(f"fail_workflow {action.message or self.source(action.error_variable or '')}")
        elif isinstance(action, SetVariableAction):
            env[action.variable] = self.assigned(action)
        elif isinstance(action, AppendVariableAction):
            added = self.source(action.value_variable) if action.value_variable else _literal(action.value)
            env[action.variable] = f"[{added}, ...]"
        elif isinstance(action, MergeVariableAction):
            added = self.source(action.value_variable) if action.value_variable else _literal(action.value)
            env[action.variable] = f"{self.source(action.variable)} | {added}"
        elif isinstance(action, UpsertRecordsAction):
            target = action.output_variable or action.table_variable
            env[target] = f"{self.source(action.table_variable)} + {self.source(action.records_variable)}"
        elif isinstance(action, SelectRecordsAction):
            where = " and ".join(_item_condition(entry) for entry in action.where)
            env[action.output_variable] = f"select {self.source(action.table_variable)} where {where}"
        elif isinstance(action, JoinAction):
            env[action.output_variable] = "{" + ", ".join(f"{name}: {self.source(variable)}" for name, variable in sorted(action.inputs.items())) + "}"
        return lines

    def assigned(self, action: SetVariableAction) -> Any:
        if action.value_variables:
            return {name: self.value(variable) for name, variable in action.value_variables.items()}
        if action.value_variable is not None:
            origin = self.value(action.value_variable)
            return _member(origin, action.field) if action.field else origin
        return _literal(action.value)

    def map_line(self, action: MapAction, items: str) -> str:
        parts = [f"map over {items}", f"key={action.key_field or '(table key)'}"]
        if action.where:
            parts.append("where=" + " and ".join(_item_condition(entry) for entry in action.where))
        parts.append(f"x{action.max_concurrency}" if action.max_concurrency else "x(all)")
        if action.errors_variable:
            parts.append("errors")
        if action.lead_seconds:
            parts.append("lead")
        return " ".join(parts)

    def child(self, action: MapAction | SubworkflowAction, items: str | None) -> list[str]:
        if action.workflow in self.stack:
            return [f"(again: {action.workflow})"]
        plan = self.bundle.get(action.workflow)
        if plan is None:
            return [f"(missing: {action.workflow})"]
        env: dict[str, Any] = {name: f"${name}" for name in plan.initial_state}
        if isinstance(action, MapAction):
            table = self.value(action.items_variable)
            if isinstance(table, dict) and len(table) == 1:
                # A table built here with one entry: the item is that entry.
                (key, item), = table.items()
                env[action.item_input_variable] = item
                if action.key_input_variable:
                    env[action.key_input_variable] = _literal(key)
            else:
                env[action.item_input_variable] = f"item of {items}"
                if action.key_input_variable:
                    env[action.key_input_variable] = f"key of {items}"
        elif action.input_variable:
            env[action.child_input_variable] = self.value(action.input_variable)
        for child_variable, parent_variable in action.input_variables.items():
            env[child_variable] = self.value(parent_variable)
        walker = _Walker(plan, bundle=self.bundle, tool_map=self.tool_map, env=env, stack=(*self.stack, action.workflow))
        return walker.run()

    # -- where values come from ----------------------------------------------------------------
    def value(self, variable: str) -> Any:
        return self.env.get(variable, f"${variable}")

    def source(self, variable: str) -> str:
        return _render(self.value(variable))

    def conversation_key(self, key: str, key_variable: str | None) -> str:
        return f"{key}[{self.source(key_variable)}]" if key_variable else key

    def condition(self, condition: VariableCondition) -> str:
        value = "" if condition.operator in ("truthy", "falsy") else f" {_literal(condition.value)}"
        return f"{self.source(condition.variable)} {condition.operator}{value}"


def _item_condition(condition: ItemCondition) -> str:
    value = "" if condition.operator in ("truthy", "falsy") else f" {_literal(condition.value)}"
    return f"{condition.field} {condition.operator}{value}"


def _literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _render(value: Any) -> str:
    """A value built here as an object is written with its members' sources."""

    if isinstance(value, dict):
        return "{" + ", ".join(f"{name}: {_render(item)}" for name, item in value.items()) + "}"
    return str(value)


def _member(value: Any, name: str) -> Any:
    if isinstance(value, dict):
        return value[name] if name in value else f"{_render(value)}.{name}"
    return f"{value}.{name}"


def _joined(envs: list[dict[str, Any]]) -> dict[str, Any]:
    """Where two branches meet, a value is what either of them left."""

    joined: dict[str, Any] = {}
    for name in dict.fromkeys(name for env in envs for name in env):
        values = [env[name] for env in envs if name in env]
        texts = list(dict.fromkeys(_render(value) for value in values))
        joined[name] = values[0] if len(texts) == 1 else " | ".join(sorted(texts))
    return joined


def _immediate_post_dominators(successors: Mapping[str, list[str]]) -> dict[str, str]:
    """For each action, the nearest action every path from it to the end goes through."""

    nodes = [*successors, _EXIT]
    every = frozenset(nodes)
    post: dict[str, frozenset[str]] = {node: every for node in successors}
    post[_EXIT] = frozenset({_EXIT})
    changed = True
    while changed:
        changed = False
        for node, targets in successors.items():
            common = frozenset.intersection(*(post[target] for target in targets)) if targets else frozenset()
            value = common | {node}
            if value != post[node]:
                post[node] = value
                changed = True
    nearest: dict[str, str] = {}
    for node in successors:
        strict = post[node] - {node}
        if strict:
            # The nearest is the one the others post-dominate: it has the most post-dominators.
            nearest[node] = max(strict, key=lambda candidate: (len(post[candidate]), candidate))
    return nearest


# -- G2: recordings of finished runs -----------------------------------------------------

_RUN_ID = re.compile(r"\b([a-z][a-z0-9]*(?:-[a-z0-9]+)*)-([0-9a-f]{32})\b")
_TIME = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_TEXT_FILES = {".json", ".jsonl", ".md", ".html", ".htm", ".csv", ".txt", ".yaml", ".yml", ".xml"}


@dataclass
class Recording:
    """What one finished Run did, with its ids, workspace and times replaced.

    - ``turns``: ``(task, conversation, forked from)`` in the order the turns
      finished; conversations are written ``<agent>:<key>`` and a conversation
      that was created, not forked, has ``""``;
    - ``failed_turns``: ``(workflow, task)`` of model steps that failed;
    - ``tool_calls``: ``(conversation, tool, state)`` of the calls models
      made, in receipt order per conversation;
    - ``steps``: ``<workflow>:<tool>`` of the program steps executed;
    - ``status``, ``outputs``: how the Run ended and what it published;
    - ``files``: deliverable path -> sha256 of its normalized content (text
      with ids replaced; JSON with its object members in name order; a
      workbook's cell values; a DOCX's text).

    A conversation reset more than once is written ``<conversation>:reset:<n>``
    with ``n`` counted per conversation from 1: the Run numbers resets with
    one sequence, so conversations reset side by side interleave their
    numbers in whatever order they finished.
    """

    status: str
    turns: list[tuple[str, str, str]] = field(default_factory=list)
    failed_turns: list[tuple[str, str]] = field(default_factory=list)
    tool_calls: list[tuple[str, str, str]] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    outputs: dict[str, Any] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=1, sort_keys=True) + "\n"

    @classmethod
    def from_json(cls, text: str) -> Recording:
        data = json.loads(text)
        return cls(
            status=data["status"],
            turns=[tuple(entry) for entry in data.get("turns", [])],
            failed_turns=[tuple(entry) for entry in data.get("failed_turns", [])],
            tool_calls=[tuple(entry) for entry in data.get("tool_calls", [])],
            steps=list(data.get("steps", [])),
            outputs=data.get("outputs", {}),
            files=data.get("files", {}),
        )


class _Names:
    """Run ids, the workspace path and times as placeholders."""

    def __init__(self, workspace: Path, run_id: str) -> None:
        self.run_id = run_id
        self.workspace = [str(workspace), str(workspace.resolve()), workspace.as_posix(), workspace.resolve().as_posix()]

    def text(self, value: str) -> str:
        for root in sorted(set(self.workspace), key=len, reverse=True):
            value = value.replace(root, "<workspace>")
        value = value.replace(self.run_id, "<run>")
        value = _RUN_ID.sub(lambda match: f"<{match.group(1)}>", value)
        return _TIME.sub("<time>", value)

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            return {self.text(str(key)): self.value(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.value(item) for item in value]
        return value

    def conversation(self, conversation_id: str | None) -> str:
        if not conversation_id:
            return ""
        prefix = f"run:{self.run_id}:"
        return conversation_id.removeprefix(prefix) if conversation_id.startswith(prefix) else self.text(conversation_id)


def record_run(workspace: Path, run_id: str, *, files: Iterable[str] = ()) -> Recording:
    """Read what a finished Run did from ``Work/runs/<run_id>``.

    The deliverables are the files the Run's published results name under
    its own directory, and ``files`` (paths relative to the Run directory).
    """

    workspace = Path(workspace)
    run_dir = workspace / "Work" / "runs" / run_id
    names = _Names(workspace, run_id)
    state = json.loads((run_dir / "runtime-state.json").read_text(encoding="utf-8"))
    plan = ResolvedPlan.model_validate_json((run_dir / "resolved-plan.json").read_text(encoding="utf-8"))
    tasks = {
        (candidate.workflow_id, action.id): action.task
        for candidate in (plan, *plan.subworkflow_plans.values())
        for action in candidate.actions
        if isinstance(action, InvokeAgentAction)
    }
    recording = Recording(status=str(state.get("status")))
    forked: dict[str, str] = {}
    events = _events(run_dir)
    for event in events:
        if event.get("kind") == "conversation.forked":
            data = event.get("data") or {}
            forked[names.conversation(data.get("conversation_id"))] = names.conversation(data.get("forked_from"))
    steps: list[str] = []
    for event in events:
        kind, data = event.get("kind"), event.get("data") or {}
        if kind == "agent.invoked":
            conversation = names.conversation(data.get("conversation_id"))
            recording.turns.append((str(data.get("task_id")), conversation, forked.get(conversation, "")))
        elif kind == "action.failed":
            task = tasks.get((str(event.get("workflow_id")), str(event.get("action_id"))))
            if task is not None:
                recording.failed_turns.append((str(event.get("workflow_id")), task))
        elif kind == "tool.invoked":
            steps.append(f"{event.get('workflow_id')}:{data.get('tool_id')}")
    recording.steps = sorted(steps)
    calls = sorted(read_entries(run_dir), key=lambda entry: (str(entry.get("conversation_id")), int(entry.get("number") or 0)))
    recording.tool_calls = [
        (names.conversation(entry.get("conversation_id")), str(entry.get("tool")), str(entry.get("state")))
        for entry in calls
    ]
    _number_resets_per_conversation(recording)
    outputs = state.get("outputs") or {}
    recording.outputs = names.value(outputs)
    named = [*_files_named(outputs, run_id), *files]
    for relative in dict.fromkeys(named):
        path = run_dir / relative
        if path.is_file():
            recording.files[names.text(relative)] = _digest(path, names)
    return recording


_RESET = re.compile(r"^(?P<conversation>.*):reset:(?P<number>\d+)$")


def _number_resets_per_conversation(recording: Recording) -> None:
    found: dict[str, set[int]] = {}
    named = [*(name for _task, conv, source in recording.turns for name in (conv, source)),
             *(conv for conv, _tool, _state in recording.tool_calls)]
    for conv in named:
        match = _RESET.match(conv)
        if match:
            found.setdefault(match["conversation"], set()).add(int(match["number"]))
    numbered = {
        f"{conv}:reset:{number}": f"{conv}:reset:{position}"
        for conv, numbers in found.items()
        for position, number in enumerate(sorted(numbers), start=1)
    }
    if numbered:
        recording.turns = [(task, numbered.get(conv, conv), numbered.get(source, source)) for task, conv, source in recording.turns]
        recording.tool_calls = sorted(
            ((numbered.get(conv, conv), tool, state) for conv, tool, state in recording.tool_calls),
            key=lambda call: call[0],
        )


def _events(run_dir: Path) -> list[dict[str, Any]]:
    path = run_dir / "workflow-events.jsonl"
    if not path.is_file():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _files_named(value: Any, run_id: str) -> Iterable[str]:
    prefix = f"Work/runs/{run_id}/"
    if isinstance(value, str):
        text = value.replace("\\", "/")
        if text.startswith(prefix):
            yield text.removeprefix(prefix)
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _files_named(item, run_id)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _files_named(item, run_id)


def _digest(path: Path, names: _Names) -> str:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        content = _workbook_text(path)
    elif suffix == ".docx":
        content = _docx_text(path)
    elif suffix in _TEXT_FILES:
        content = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        if suffix in {".json", ".jsonl"}:
            content = _json_text(content, names, lines=suffix == ".jsonl")
    else:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    return "sha256:" + hashlib.sha256(names.text(content).encode("utf-8")).hexdigest()


def _json_text(content: str, names: _Names, *, lines: bool) -> str:
    """JSON with ids replaced in its strings and object members in name order.

    Object members are unordered (RFC 8259 §4), and a program that fills a
    mapping from items run side by side writes them in the order they
    finished; arrays and JSON Lines keep their order.  Text that does not
    parse is kept as text.
    """

    def canonical(text: str) -> str:
        try:
            value = json.loads(text)
        except ValueError:
            return text
        return json.dumps(names.value(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    if lines:
        return "\n".join(canonical(line) if line.strip() else line for line in content.split("\n"))
    return canonical(content)


def _workbook_text(path: Path) -> str:
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheets = {
            sheet.title: [[_cell(value) for value in row] for row in sheet.iter_rows(values_only=True)]
            for sheet in workbook.worksheets
        }
    finally:
        workbook.close()
    return json.dumps(sheets, ensure_ascii=False, sort_keys=True)


def _cell(value: Any) -> Any:
    return value if isinstance(value, str | int | float | bool) or value is None else str(value)


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", xml))


def same_behaviour(old: Recording, new: Recording, *, renamed: Mapping[str, str] | None = None,
                   workflows: Mapping[str, str] | None = None) -> list[str]:
    """The differences between two recordings; empty when they did the same.

    ``renamed`` maps old ids (tasks, Tools, conversations, workflows) to new
    ones; ``workflows`` maps old workflow ids only, for a workflow that has
    the id of a task (a YAML item workflow named after its one turn, which a
    pack names after where it is called).  Turns are compared per
    conversation, in order -- turns of different conversations may finish in
    any order when items run side by side -- and Tool calls, failed turns and
    program steps as counts.
    """

    rename = dict(renamed or {})
    workflow_rename = dict(workflows or {})

    def name(value: str) -> str:
        return rename.get(value, value)

    def workflow(value: str) -> str:
        return workflow_rename.get(value, name(value))

    def conversation(value: str) -> str:
        if value in rename:
            return rename[value]
        return ":".join(name(part) for part in value.split(":"))

    differences: list[str] = []
    if old.status != new.status:
        differences.append(f"status: {old.status} -> {new.status}")

    def per_conversation(recording: Recording, mapped: bool) -> dict[str, list[str]]:
        turns: dict[str, list[str]] = {}
        for task, conv, _source in recording.turns:
            key = conversation(conv) if mapped else conv
            turns.setdefault(key, []).append(name(task) if mapped else task)
        return turns

    before, after = per_conversation(old, True), per_conversation(new, False)
    for conv in sorted(set(before) | set(after)):
        if before.get(conv, []) != after.get(conv, []):
            differences.append(f"turns in {conv}: {before.get(conv, [])} -> {after.get(conv, [])}")
    sources_before = {conversation(conv): conversation(source) if source else "" for _task, conv, source in old.turns}
    sources_after = {conv: source for _task, conv, source in new.turns}
    for conv in sorted(set(sources_before) & set(sources_after)):
        if sources_before[conv] != sources_after[conv]:
            differences.append(f"{conv} forked from: {sources_before[conv] or '(new)'} -> {sources_after[conv] or '(new)'}")
    _counted(differences, "failed turn", Counter((workflow(flow), name(task)) for flow, task in old.failed_turns), Counter(new.failed_turns))
    _counted(differences, "tool call", Counter((conversation(conv), name(tool), state) for conv, tool, state in old.tool_calls), Counter(new.tool_calls))
    _counted(differences, "step", Counter(_step_name(step, workflow, name) for step in old.steps), Counter(new.steps))
    for path in _changed_paths(old.outputs, new.outputs, "outputs"):
        differences.append(f"{path} changed")
    for path in sorted(set(old.files) | set(new.files)):
        if old.files.get(path) != new.files.get(path):
            state = "missing" if path not in new.files else "new" if path not in old.files else "content differs"
            differences.append(f"file {path}: {state}")
    return differences


def _step_name(step: str, workflow: Callable[[str], str], name: Callable[[str], str]) -> str:
    flow, _, tool = step.partition(":")
    return f"{workflow(flow)}:{name(tool)}"


def _counted(differences: list[str], what: str, before: Counter[Any], after: Counter[Any]) -> None:
    for entry in sorted(set(before) | set(after), key=str):
        if before[entry] != after[entry]:
            differences.append(f"{what} {entry}: {before[entry]} -> {after[entry]}")


def _changed_paths(old: Any, new: Any, path: str) -> list[str]:
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        changed: list[str] = []
        for key in sorted(set(old) | set(new), key=str):
            changed.extend(_changed_paths(old.get(key), new.get(key), f"{path}.{key}"))
        return changed
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        changed = []
        for index, (left, right) in enumerate(zip(old, new, strict=True)):
            changed.extend(_changed_paths(left, right, f"{path}[{index}]"))
        return changed
    return [] if old == new else [path]


# -- G3: a model that must not be asked ----------------------------------------------------------


class ModelGuard:
    """A model that answers no turn, and remembers the tasks it was asked.

    A Run executed again in place replays every turn that finished before;
    a turn that failed then (the model gave no result) left no record and is
    asked again.  The guard answers it the way such a turn failed -- it
    never submits -- so the Run goes on as it did, and the turns it was
    asked can be compared with the ones that failed (``Recording.failed_turns``).

    ``asked`` lists the task of each turn; the correction prompts within a
    turn carry no task and are counted in ``prompts`` only.
    ``loop_builder(bus)`` gives the binding's loop builder.
    """

    ANSWER = ("say", "")

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.prompts = 0

    def __call__(self, message: Any) -> tuple[Any, ...]:
        self.prompts += 1
        found = re.search(r'<task id="([^"]+)">', str(getattr(message, "content", "")))
        if found:
            self.asked.append(found.group(1))
        return self.ANSWER

    def loop_builder(self, bus: Any) -> Callable[..., Any]:
        from manyselves.runtime.testing.scripted_loop import ScriptedLoop

        return lambda **kwargs: ScriptedLoop(bus, self, kwargs)


__all__ = ["ModelGuard", "Recording", "plan_skeleton", "record_run", "same_behaviour"]


# -- running a pack in a test (04 §6) ---------------------------------------------------------------

from .flowtest import (  # noqa: E402 - the gates above do not need them
    Fail,
    FlowRun,
    ModelCall,
    Say,
    ScriptedModel,
    Submit,
    UseTools,
    rerun_flow,
    resume_flow,
    run_flow,
)

__all__ += ["Fail", "FlowRun", "ModelCall", "Say", "ScriptedModel", "Submit", "UseTools", "rerun_flow", "resume_flow",
            "run_flow"]
