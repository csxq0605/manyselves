"""Capability-owned preparation of the module Author task boundary.

This module is the single implementation of the deterministic inputs that a
module Author sees.  It deliberately stops at a typed lane context: invoking
an Agent, accepting a submission, and reviewing the result remain separate
file-defined actions.

The context marker and input-reference fingerprint in this module are the
existing draft-resume semantics moved out of the legacy runner.  No new
identity, retry, or validation policy is introduced here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from manyselves.capabilities.distribution_reporting.runtime.models.agentic import (
    TemplateSkillBoundaryManifest,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    ReportRequest,
)
from manyselves.capabilities.distribution_reporting.runtime.template_skill_context import (
    resolve_template_inputs,
)
from manyselves.capabilities.distribution_reporting.runtime.template_skill_paths import (
    TEMPLATE_SKILL_BOUNDARY,
    TEMPLATE_SKILL_ROOT,
    TEMPLATE_SKILL_SOURCE,
    template_skill_ref,
)


class ModuleAuthoringPreparationError(RuntimeError):
    """Error raised when the current run cannot form the Author contract."""


def _sha256(path: Path) -> str:
    """Preserve the existing draft-input fingerprint used for resume identity."""

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _request(state: dict[str, Any]) -> ReportRequest:
    request = state.get("request")
    if isinstance(request, ReportRequest):
        return request
    if isinstance(request, Mapping):
        request = ReportRequest.model_validate(request)
        state["request"] = request
    return request


def load_template_skill(workspace: Path, state: dict[str, Any]) -> bool:
    """Load the template Skill package from Inputs: the roles the capability declares."""

    from .template_skills import skill_order

    workspace = Path(workspace).resolve()
    refs = {
        skill_id: template_skill_ref(skill_id)
        for skill_id in skill_order()
    }
    boundary_ref = TEMPLATE_SKILL_BOUNDARY
    required = [*refs.values(), boundary_ref]
    resolved = resolve_template_inputs(workspace, state, required)
    missing = [
        path.as_posix()
        for path in required
        if not resolved[path].is_file()
    ]
    if missing:
        raise ModuleAuthoringPreparationError(
            "Inputs 中的模板写作 Skill 包不完整，缺少文件："
            f"{', '.join(missing)}；请补齐 Inputs/report-template-role-skills "
            "或运行 extract-template-skills 提炼后用 publish_template_skills 发布"
        )
    try:
        boundary = TemplateSkillBoundaryManifest.model_validate_json(
            resolved[boundary_ref].read_text(encoding="utf-8")
        )
    except (OSError, ValueError, AttributeError) as exc:
        raise ModuleAuthoringPreparationError(
            "Inputs 中模板写作 Skill 的 boundary.json 无法解析；"
            "请重新发布 Skill（publish_template_skills 会重写它）"
        ) from exc
    template_skill_text = {
        key: resolved[path].read_text(encoding="utf-8")
        for key, path in refs.items()
    }
    poisoned = [
        refs[key].as_posix()
        for key, text in template_skill_text.items()
        if "<persisted_result_part" in text.casefold()
    ]
    if poisoned:
        raise ModuleAuthoringPreparationError(
            "固定模板写作 Skill 含有退休的内部历史令牌："
            f"{', '.join(poisoned)}；必须恢复完整正文或重新蒸馏，禁止把该标记"
            "继续注入报告 Agent"
        )
    state["template_skill_refs"] = {
        key: path.as_posix() for key, path in refs.items()
    }
    state["template_skill_text"] = template_skill_text
    state["template_skill_boundary"] = boundary
    return True


__all__ = [
    "ModuleAuthoringPreparationError",
    "TEMPLATE_SKILL_ROOT",
    "TEMPLATE_SKILL_SOURCE",
    "load_template_skill",
]
