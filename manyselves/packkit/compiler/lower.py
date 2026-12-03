"""Traced blocks -> the kernel action list of one workflow.

Constructs become the kernel's own control actions, nothing new:

- ``when`` -> ``if``; each branch writes the join variables and goes to the
  join (``goto``); after it, ``<id>`` copies the first join variable;
- ``cases`` -> ``condition_group``, the same way;
- ``together`` -> ``parallel``; each branch goes to ``<id>--join`` (``join``);
- ``in_order`` -> ``for_each`` whose body appends each result and goes back;
- ``repeat`` -> its body, and ``again`` -> a ``goto`` back to its first action;
- ``stop`` -> ``fail_workflow``.

Targets are written as labels while flattening and resolved to the first
action that follows each label.
"""

from __future__ import annotations

from typing import Any

from ..errors import Site
from .trace import Act, Block, Branches, Goto, InOrder, Label, Repeat, Together, WorkflowTrace


def flatten(trace: WorkflowTrace) -> tuple[list[dict[str, Any]], dict[str, Site], dict[str, str]]:
    """The actions of a traced workflow, where each came from, and its stage."""

    items: list[Act | Goto | Label] = []

    def block(source: Block) -> None:
        for item in source.items:
            if isinstance(item, (Act, Goto, Label)):
                items.append(item)
            elif isinstance(item, Branches):
                branches(item)
            elif isinstance(item, Together):
                together(item)
            elif isinstance(item, InOrder):
                in_order(item)
            elif isinstance(item, Repeat):
                items.append(Label(f"{item.id}::top"))
                block(item.body)
            else:  # pragma: no cover - every node kind is handled above
                raise TypeError(item)

    def branches(node: Branches) -> None:
        names = ["then", "else"] if node.kind == "if" else [
            *(f"case-{index + 1}" for index in range(len(node.conds))), "default"]
        labels = [f"{node.id}::{name}" for name in names]
        join = f"{node.id}::join"
        if node.kind == "if":
            control = {"id": node.id, "kind": "if", "condition": node.conds[0],
                       "then": labels[0], "otherwise": labels[1]}
        else:
            control = {"id": node.id, "kind": "condition_group",
                       "branches": [{"condition": cond, "target": label}
                                    for cond, label in zip(node.conds, labels, strict=False)],
                       "default": labels[-1]}
        items.append(Act(control, node.site, node.stage))
        last = len(node.blocks) - 1
        for index, (name, label, branch, outs) in enumerate(
            zip(names, labels, node.blocks, node.outs, strict=True)
        ):
            items.append(Label(label))
            block(branch)
            if outs is None:
                continue
            for position, var in enumerate(outs):
                items.append(Act({"id": f"{node.id}--{name}-out-{position}", "kind": "set_variable",
                                  "variable": node.joins[position], "value_variable": var}, node.site, node.stage))
            if index < last:
                items.append(Goto(f"{node.id}--{name}-end", join, node.site, node.stage))
        items.append(Label(join))
        if node.result is not None:
            items.append(Act({"id": f"{node.id}--join", "kind": "set_variable", "variable": node.result,
                              "value_variable": node.joins[0]}, node.site, node.stage))

    def together(node: Together) -> None:
        join = f"{node.id}--join"
        control: dict[str, Any] = {"id": node.id, "kind": "parallel",
                                   "branches": {name: f"{node.id}::{name}" for name in node.names},
                                   "join": join}
        if node.concurrency is not None:
            control["max_concurrency"] = node.concurrency
        items.append(Act(control, node.site, node.stage))
        for name, branch in zip(node.names, node.blocks, strict=True):
            items.append(Label(f"{node.id}::{name}"))
            block(branch)
            items.append(Goto(f"{node.id}--{name}-end", join, node.site, node.stage))
        items.append(Act({"id": join, "kind": "join", "parallel": node.id,
                          "inputs": dict(zip(node.names, node.outs, strict=True)),
                          "output_variable": node.id}, node.site, node.stage))

    def in_order(node: InOrder) -> None:
        loop = f"{node.id}--each"
        items.append(Act({"id": loop, "kind": "for_each", "items_variable": node.items,
                          "item_variable": node.item, "body": f"{node.id}::body",
                          "after": f"{node.id}::after"}, node.site, node.stage))
        items.append(Label(f"{node.id}::body"))
        block(node.body)
        items.append(Goto(f"{node.id}--next", loop, node.site, node.stage))
        items.append(Label(f"{node.id}::after"))

    block(trace.root)

    resolved: dict[str, str] = {}
    pending: list[str] = []
    for item in items:
        if isinstance(item, Label):
            pending.append(item.name)
            continue
        action_id = item.action["id"] if isinstance(item, Act) else item.id
        for name in pending:
            resolved[name] = action_id
        pending.clear()

    def target(name: str) -> str:
        if "::" not in name:
            return name
        if name not in resolved:
            raise ValueError(f"{trace.id}: nothing follows {name}")
        return resolved[name]

    actions: list[dict[str, Any]] = []
    sites: dict[str, Site] = {}
    stages: dict[str, str] = {}
    for item in items:
        if isinstance(item, Label):
            continue
        if isinstance(item, Goto):
            action = {"id": item.id, "kind": "goto", "target": target(item.label)}
        else:
            action = dict(item.action)
            for key in ("then", "otherwise", "default", "body", "after", "target"):
                if isinstance(action.get(key), str):
                    action[key] = target(action[key])
            if action["kind"] == "condition_group":
                action["branches"] = [{**branch, "target": target(branch["target"])} for branch in action["branches"]]
            if action["kind"] == "parallel":
                action["branches"] = {name: target(label) for name, label in action["branches"].items()}
        actions.append(action)
        sites[action["id"]] = item.site
        if item.stage:
            stages[action["id"]] = item.stage
    return actions, sites, stages


def read_variables(action: dict[str, Any]) -> set[str]:
    """Variables an action reads (for unused-result warnings)."""

    found: set[str] = set()
    for key in ("value_variable", "input_variable", "items_variable", "conversation_variable",
                "source_variable", "key_variable", "error_variable", "output_variable_read"):
        if isinstance(action.get(key), str):
            found.add(action[key])
    for key in ("value_variables", "input_variables", "inputs"):
        if isinstance(action.get(key), dict):
            found.update(value for value in action[key].values() if isinstance(value, str))
    if action.get("kind") == "end_workflow":
        found.add(action["output_variable"])
    if action.get("kind") == "append_variable":
        found.add(action["variable"])
    condition = action.get("condition")
    if isinstance(condition, dict):
        found.add(condition["variable"])
    for branch in action.get("branches") or ():
        if isinstance(branch, dict):
            found.add(branch["condition"]["variable"])
    return found


__all__ = ["flatten", "read_variables"]
