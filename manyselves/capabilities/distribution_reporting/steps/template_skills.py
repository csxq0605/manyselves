"""extract-template-skills's program steps: the existing Skill extraction functions.

Each step calls the extraction's function (``runtime/template_skills.py``)
with the request its YAML Tool took, in the project's own section tree, so
what is frozen, checked and rendered stays as it was.  The check of a role's entries is the extraction turn's rules
(``rules/methods.py``), which call it through ``role_check``.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import Checked, StepContext, step

from ..runtime.run_taxonomy import with_project_taxonomy
from ..runtime.template_skills import TemplateSkillTools, template_ref
from ..types import (
    ExtractionContext,
    ExtractionRequest,
    RoleResult,
    RoleSubmission,
    SkillCandidates,
)
from . import plain


@lru_cache(maxsize=16)
def _extraction(workspace: Path) -> TemplateSkillTools:
    return TemplateSkillTools(workspace)


def _run(workspace: Path, method: Callable[[TemplateSkillTools, dict[str, Any]], Any], value: dict[str, Any]) -> Any:
    """``method`` on ``value`` as plain JSON; Skills align to the product's own sections: the project's table."""

    extraction = _extraction(workspace)
    return with_project_taxonomy(lambda argument: method(extraction, plain(argument)), workspace)(plain(value))


def _call(ctx: StepContext, method: Callable[[TemplateSkillTools, dict[str, Any]], Any], value: dict[str, Any]) -> Any:
    return _run(Path(ctx.legacy.workspace).resolve(), method, value)


@step(id="prepare-template-extraction", legacy_files=True)
def prepare_template_extraction(ctx: StepContext, request: ExtractionRequest) -> ExtractionContext:
    """Freeze the report template, outline it and build one packet per declared role."""

    return _call(ctx, TemplateSkillTools.prepare, {"run_id": ctx.run_id, "request": request})


def role_check(workspace: Path, run_id: str, item: dict[str, Any], submission: dict[str, Any]) -> dict[str, Any]:
    """The program's check of one role's entries against the template the run froze (the rules read it).

    What passed, and what to send back: the entries refused and why, the
    sections still uncovered and the required uses still missing.
    """

    return _run(Path(workspace).resolve(), TemplateSkillTools.accept,
                {"item": item, "submission": submission, "template_ref": template_ref(run_id)})


@step(id="close-template-role", legacy_files=True)
def close_template_role(ctx: StepContext, role_id: str, checked: Checked[RoleSubmission],
                        template_ref: str) -> RoleResult:
    """Settle one role's entries from the answer its check gave: the correction when there is one."""

    return _call(ctx, TemplateSkillTools.close, {"role_id": role_id, "submission": checked.value,
                                              "revised": checked.fixed, "template_ref": template_ref})


@step(id="render-template-skills", legacy_files=True)
def render_template_skills(ctx: StepContext, context: ExtractionContext, extractions: dict[str, RoleResult],
                           errors: dict[str, str]) -> SkillCandidates:
    """Render candidate role Skills and their diff against the published Skills."""

    return _call(ctx, TemplateSkillTools.render, {"context": context, "extractions": extractions, "errors": errors})
