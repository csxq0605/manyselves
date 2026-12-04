"""extract-template-skills's program steps: the existing Skill extraction functions (migration phase M).

Each step builds the request its YAML Tool took and calls the same
implementation (``runtime/template_skills.py``), bound to the project's own
section tree as before, so what is frozen, checked and rendered stays as
it was.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.run_taxonomy import with_project_taxonomy
from ..runtime.template_skills import TemplateSkillTools
from ..types import (
    EntryCheck,
    ExtractionContext,
    ExtractionRequest,
    RolePacket,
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


@step(id="accept-template-entries", legacy_files=True)
def accept_template_entries(ctx: StepContext, item: RolePacket, submission: RoleSubmission,
                            template_ref: str) -> EntryCheck:
    """Check one role's entries against the template (locator, quote, numbers, names, mandatory words)."""

    return _call(ctx, "accept-template-entries",
                 {"item": item, "submission": submission, "template_ref": template_ref})


@step(id="close-template-role", legacy_files=True)
def close_template_role(ctx: StepContext, accepted: EntryCheck, revision: RoleSubmission | None,
                        template_ref: str) -> RoleResult:
    """Settle one role's entries from its first answer or its revision."""

    return _call(ctx, "close-template-role",
                 {"accepted": accepted, "revision": revision, "template_ref": template_ref})


@step(id="render-template-skills", legacy_files=True)
def render_template_skills(ctx: StepContext, context: ExtractionContext, extractions: dict[str, RoleResult],
                           errors: dict[str, str]) -> SkillCandidates:
    """Render candidate role Skills and their diff against the published Skills."""

    return _call(ctx, "render-template-skills", {"context": context, "extractions": extractions, "errors": errors})
