"""extract-template-skills's program steps: the existing Skill extraction functions.

Each step builds the request its YAML Tool took and calls the same
implementation (``runtime/template_skills.py``), bound to the project's own
section tree as before, so what is frozen, checked and rendered stays as
it was.  The check of a role's entries is the extraction turn's rules
(``rules/methods.py``), which call it through ``role_check``.
"""

from __future__ import annotations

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
def _bound(workspace: Path) -> dict[str, Any]:
    # Skills align to the product's own sections: the project's table.
    return with_project_taxonomy(TemplateSkillTools(workspace).implementations(), workspace)


def _call(ctx: StepContext, tool: str, value: dict[str, Any]) -> Any:
    return _bound(Path(ctx.legacy.workspace).resolve())[tool](plain(value))


@step(id="prepare-template-extraction", legacy_files=True)
def prepare_template_extraction(ctx: StepContext, request: ExtractionRequest) -> ExtractionContext:
    """Freeze the report template, outline it and build one packet per declared role."""

    return _call(ctx, "prepare-template-extraction", {"run_id": ctx.run_id, "request": request})


def role_check(workspace: Path, run_id: str, item: dict[str, Any], submission: dict[str, Any]) -> dict[str, Any]:
    """The program's check of one role's entries against the template the run froze (the rules read it).

    What passed, and what to send back: the entries refused and why, the
    sections still uncovered and the required uses still missing.
    """

    return _bound(Path(workspace).resolve())["accept-template-entries"](
        plain({"item": item, "submission": submission, "template_ref": template_ref(run_id)})
    )


@step(id="close-template-role", legacy_files=True)
def close_template_role(ctx: StepContext, role_id: str, checked: Checked[RoleSubmission],
                        template_ref: str) -> RoleResult:
    """Settle one role's entries from the answer its check gave: the correction when there is one."""

    return _call(ctx, "close-template-role", {"role_id": role_id, "submission": checked.value,
                                              "revised": checked.fixed, "template_ref": template_ref})


@step(id="render-template-skills", legacy_files=True)
def render_template_skills(ctx: StepContext, context: ExtractionContext, extractions: dict[str, RoleResult],
                           errors: dict[str, str]) -> SkillCandidates:
    """Render candidate role Skills and their diff against the published Skills."""

    return _call(ctx, "render-template-skills", {"context": context, "extractions": extractions, "errors": errors})
