"""A compiled pack printed for people and coding agents (03 §8).

- ``tree``: one line per call, nested where the flow nests (each, when,
  cases, together, in_order, repeat, subflows), with the source line;
- ``yaml_text``: the generated definitions in the YAML shape of a
  hand-written capability, to compare one by one with an old pack;
- ``mermaid``: the same tree as a Mermaid flowchart, calls as nodes and
  arguments as edges.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import yaml

from manyselves.kernel.definitions import DefinitionKind

from .trace import Act, Block, Branches, CallRecord, InOrder, Repeat, Together, WorkflowTrace

if TYPE_CHECKING:
    from .build import CompiledPack

_CONVERSATIONS = {"create_conversation", "fork_conversation", "resolve_conversation", "reset_conversation"}
_ORDER = (
    DefinitionKind.WORKFLOW, DefinitionKind.TASK, DefinitionKind.TOOL, DefinitionKind.CONTRACT,
    DefinitionKind.AGENT, DefinitionKind.OUTPUT, DefinitionKind.INTERACTION,
)


@dataclass
class Node:
    text: str
    site: str = ""
    stage: str | None = None
    record: CallRecord | None = None
    children: list[Node] = field(default_factory=list)


def _entry(compiled: CompiledPack, entry: str | None) -> list[str]:
    entries = list(compiled.plans)
    if entry is None:
        return entries
    if entry not in compiled.plans:
        raise KeyError(f"{compiled.pack.id} 没有入口 {entry}（有：{'、'.join(entries)}）")
    return [entry]


def _reached(compiled: CompiledPack, entry: str) -> list[str]:
    plan = compiled.plans[entry]
    return [workflow for workflow in (entry, *plan.subworkflow_plans) if workflow in compiled.workflows]


# -- tree -------------------------------------------------------------------------------------


def nodes(compiled: CompiledPack, entry: str) -> Node:
    trace = compiled.workflows[entry]
    root = Node(entry, _site(compiled, trace.flow.site if trace.flow else None), stage=trace.stage)
    _Walker(compiled).block(trace, trace.root, root.children, {})
    return root


class _Walker:
    def __init__(self, compiled: CompiledPack) -> None:
        self.compiled = compiled

    def block(self, trace: WorkflowTrace, block: Block, out: list[Node], shown: dict[str, Node]) -> None:
        records = {record.stage: record for record in trace.records}
        for item in block.items:
            if isinstance(item, Act):
                self.act(trace, item, records, out, shown)
            elif isinstance(item, Branches):
                node = self.construct(item.stage, records, out, shown)
                names = ["then", "else"] if item.kind == "if" else [
                    *(f"case-{index + 1}" for index in range(len(item.blocks) - 1)), "default"]
                for name, branch, outs in zip(names, item.blocks, item.outs, strict=True):
                    child = Node(name)
                    self.block(trace, branch, child.children, shown)
                    if not child.children:
                        child.text = f"{name}  ({'stop / again' if outs is None else '只取值' if outs else '不做事'})"
                    node.children.append(child)
            elif isinstance(item, Together):
                node = self.construct(item.stage, records, out, shown)
                for name, branch in zip(item.names, item.blocks, strict=True):
                    child = Node(name)
                    self.block(trace, branch, child.children, shown)
                    node.children.append(child)
            elif isinstance(item, (InOrder, Repeat)):
                node = self.construct(item.stage, records, out, shown)
                self.block(trace, item.body, node.children, shown)

    def construct(self, stage: str | None, records: dict[str, CallRecord], out: list[Node],
                  shown: dict[str, Node]) -> Node:
        if stage in shown:
            return shown[stage]
        record = records.get(stage or "")
        node = Node(_line(self.compiled, record) if record else str(stage),
                    _site(self.compiled, record.site if record else None), stage=stage, record=record)
        out.append(node)
        if stage:
            shown[stage] = node
        return node

    def act(self, trace: WorkflowTrace, item: Act, records: dict[str, CallRecord], out: list[Node],
            shown: dict[str, Node]) -> None:
        stage = item.stage
        if not stage or stage in shown:
            return
        record = records.get(stage)
        if record is None:
            if item.action.get("kind") in _CONVERSATIONS:
                node = Node(_conversation_line(item.action), _site(self.compiled, item.site), stage=stage)
                out.append(node)
                shown[stage] = node
            return
        if record.kind in ("in_order", "repeat"):
            self.construct(stage, records, out, shown)
            return
        node = Node(_line(self.compiled, record), _site(self.compiled, record.site), stage=stage, record=record)
        out.append(node)
        shown[stage] = node
        workflow = record.detail.get("workflow") if record.kind in ("each", "flow") else None
        if workflow and workflow in self.compiled.workflows:
            child = self.compiled.workflows[workflow]
            self.block(child, child.root, node.children, {})


def _site(compiled: CompiledPack, site: Any) -> str:
    return site.relative(compiled.pack.root) if site is not None else ""


def _conversation_line(action: dict[str, Any]) -> str:
    kind = action["kind"]
    name = action.get("output_variable", action["id"])
    if kind == "fork_conversation":
        return f"fork {name} ← {action.get('source_variable')} / {action.get('conversation_key')}"
    verb = {"create_conversation": "conversation", "resolve_conversation": "resume",
            "reset_conversation": "fresh"}[kind]
    return f"{verb} {name} = {action.get('agent')} / {action.get('conversation_key')}"



def _line(compiled: CompiledPack, record: CallRecord) -> str:
    detail = record.detail
    if record.kind == "step":
        return f"{record.target}  step{' (legacy_files)' if detail.get('legacy_files') else ''}"
    if record.kind == "model":
        text = f"{record.target}  model [{detail.get('conversation')}]"
        rules = detail.get("rules") or []
        if rules:
            step = compiled.models.get(record.target)
            severity = {rule.id: rule.severity for rule in step.rules} if step else {}
            shown = [rule + ("(soft)" if severity.get(rule) == "soft" else "") for rule in rules]
            text += f"  rules {' '.join(shown)} fix×{detail.get('fix_rounds', 0)}"
        return text
    if record.kind == "flow":
        return f"{record.target}  flow → {detail.get('workflow')}"
    if record.kind == "each":
        items = str(detail.get("items", "?")).replace("--", ".")
        text = f"each {items} → {record.target}"
        if detail.get("key"):
            text += f"  key={detail['key']}"
        if detail.get("concurrency"):
            text += f" ×{detail['concurrency']}"
        return text
    if record.kind == "in_order":
        return f"in order {str(detail.get('items', '?')).replace('--', '.')} → {record.target}"
    if record.kind == "when":
        return f"when {record.label}"
    if record.kind == "cases":
        return f"cases {record.label}"
    if record.kind == "together":
        return "together"
    if record.kind == "repeat":
        return "repeat"
    if record.kind == "stop":
        return f"stop：{record.label}"
    if record.kind == "ask":
        return f"ask {record.target}"
    if record.kind == "publish":
        return f"publish {record.target}"
    return f"{record.kind} {record.target}"


def _render(node: Node, prefix: str, last: bool, lines: list[str], top: bool = False) -> None:
    if top:
        text = node.text
        child_prefix = ""
    else:
        text = f"{prefix}{'└─' if last else '├─'} {node.text}"
        child_prefix = prefix + ("   " if last else "│  ")
    lines.append(f"{text:<64} {node.site}".rstrip() if node.site else text)
    for index, child in enumerate(node.children):
        _render(child, child_prefix, index == len(node.children) - 1, lines)


def tree(compiled: CompiledPack, entry: str | None = None) -> str:
    lines: list[str] = []
    for name in _entry(compiled, entry):
        _render(nodes(compiled, name), "", True, lines, top=True)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# -- yaml -------------------------------------------------------------------------------------


def yaml_text(compiled: CompiledPack, entry: str | None = None) -> str:
    """The generated definitions, kind by kind, each as a YAML document."""

    wanted: set[str] | None = None
    if entry is not None:
        wanted = set()
        for name in _entry(compiled, entry):
            wanted.update(_reached(compiled, name))
    order = {kind: index for index, kind in enumerate(_ORDER)}
    definitions = [
        definition for definition in compiled.generated
        if not (definition.kind == DefinitionKind.WORKFLOW and wanted is not None and definition.id not in wanted)
    ]
    definitions.sort(key=lambda definition: (order.get(definition.kind, len(order)), definition.id))
    documents = []
    for definition in definitions:
        data = definition.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_defaults=True)
        data = {"id": data.pop("id"), **data}
        body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120)
        documents.append(f"# {definition.kind.value}: {definition.id}\n{body}")
    return "---\n".join(documents)


# -- mermaid ----------------------------------------------------------------------------------


def mermaid(compiled: CompiledPack, entry: str | None = None) -> str:
    lines = ["flowchart TD"]
    for name in _entry(compiled, entry):
        root = nodes(compiled, name)
        ids: dict[str, str] = {}
        edges: list[tuple[str, str, str]] = []
        counter = [0]

        def node_id(stage: str | None) -> str:
            counter[0] += 1
            key = stage or f"anon-{counter[0]}"
            if key not in ids:
                ids[key] = "n" + re.sub(r"[^A-Za-z0-9]", "_", key)[-48:] + f"_{len(ids)}"
            return ids[key]

        def emit(node: Node, depth: int) -> None:
            pad = "    " * depth
            label = node.text.replace('"', "'")
            if node.children:
                lines.append(f'{pad}subgraph {node_id(node.stage)}["{label}"]')
                for child in node.children:
                    emit(child, depth + 1)
                lines.append(f"{pad}end")
            else:
                lines.append(f'{pad}{node_id(node.stage)}["{label}"]')
            if node.record is not None:
                for param, source in node.record.inputs.items():
                    edges.append((source, node.stage or "", param))

        lines.append(f'    subgraph {node_id(root.stage)}["{root.text}"]')
        for child in root.children:
            emit(child, 2)
        lines.append("    end")
        for source, target, param in edges:
            if source in ids and target in ids and source != target:
                lines.append(f"    {ids[source]} -->|{param}| {ids[target]}")
    return "\n".join(lines) + "\n"


__all__ = ["Node", "mermaid", "nodes", "tree", "yaml_text"]
