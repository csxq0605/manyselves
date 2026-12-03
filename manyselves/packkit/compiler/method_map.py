"""The method map: each stage of an entry, where it is written and what it ran.

``stagePath -> {source, label, kind, actionIds, inputs, outputs}``, with the
reverse index ``workflow#action -> stagePath``.  It is frozen beside the
plan when a Run version starts (``method-map.json``), so a run view can
show the business steps and open the actions under each.

The start preparation (``Pack.start``) is the first stage, ``prepare``: it
runs before the Run is accepted, freezes the inputs and checks them.
"""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any

from ..errors import site_of

if TYPE_CHECKING:
    from .build import CompiledPack

METHOD_MAP_FILE = "method-map.json"


def method_maps(compiled: CompiledPack, stage_of: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    root = compiled.pack.root
    found: dict[str, dict[str, Any]] = {}
    for entry in compiled.plans:
        stages: dict[str, dict[str, Any]] = {}
        index: dict[str, str] = {}
        start = compiled.pack.start
        if start is not None:
            doc = (inspect.getdoc(start) or "").strip().splitlines()
            stages[f"{entry}/prepare"] = {
                "kind": "prepare",
                "label": doc[0] if doc else "启动准备：校验请求、冻结输入",
                "source": site_of(start).relative(root),
                "actionIds": [],
                "inputs": {"request": "request"},
                "outputs": list(compiled.pack.frozen_inputs),
            }
        workflows = _reached(compiled, entry)
        for workflow_id in workflows:
            trace = compiled.workflows[workflow_id]
            for record in trace.records:
                stages[record.stage] = {
                    "kind": record.kind,
                    "label": record.label,
                    "target": record.target,
                    "source": record.site.relative(root),
                    "workflow": record.workflow,
                    "actionIds": [],
                    "inputs": dict(record.inputs),
                    "outputs": [record.output] if record.output else [],
                    **({"detail": record.detail} if record.detail else {}),
                }
            for action_id, stage in stage_of.get(workflow_id, {}).items():
                key = f"{workflow_id}#{action_id}"
                index[key] = stage
                if stage in stages:
                    stages[stage]["actionIds"].append(key)
        found[entry] = {
            "entry": entry,
            "pack": compiled.pack.id,
            "version": compiled.pack.version,
            "choices": dict(compiled.choices),
            "stages": stages,
            "actions": index,
        }
    return found


def _reached(compiled: CompiledPack, entry: str) -> list[str]:
    plan = compiled.plans[entry]
    return [workflow for workflow in (entry, *plan.subworkflow_plans) if workflow in compiled.workflows]


__all__ = ["METHOD_MAP_FILE", "method_maps"]
