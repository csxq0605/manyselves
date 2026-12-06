"""The program steps' handlers the packs' steps still call by name, and the start's freezing of the person's files.

Each handler is one deterministic step of energy-candidates or the
diagnosis's base and formal report: it validates its request and calls
the domain function on the run's directory.  The pack's program steps
(``steps/``) call them through ``steps.diagnosis.tools``; the start
(``start.py``) uses the freezing below.  What the model reads and calls is
in ``prompts/``, ``model_steps/``, ``rules/`` and ``tools.py``.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic_core import to_jsonable_python

from manyselves.kernel.workflow.models import WorkflowStatus
from manyselves.runtime.state_store import FileWorkflowStateStore

from ..domain.analysis import lens_step
from ..domain.caliber import caliber_brief, settle_assumptions
from ..domain.diagnosis import OPTIONS_FILE, copy_source
from ..domain.diagnosis_assume import PERSON_REGISTER, register_from_book
from ..domain.diagnosis_base import base_step
from ..domain.diagnosis_formal import choose_step, formal_step
from ..domain.diagnosis_forms import BaseStep, ChooseStep, DiagnosisRequest, FormalStep
from ..domain.foundation import build_foundation
from ..domain.manifest_draft import settle_manifest, survey_brief
from ..domain.prepare import parse_inputs, profile_meters
from ..domain.requests import RunRef, SettleAssumptionsRequest, SettleManifestRequest
from ..domain.store import SiteData, run_dir, write_json

FROZEN = ("energy-inputs", PERSON_REGISTER)


def _project_file(workspace: Path, name: str) -> Path:
    root = Path(workspace).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"not a project file: {name}")
    return path


def _value(value: Any) -> dict[str, Any]:
    """A tool's input as plain data: the runtime may hand over models, also nested ones (an agent's answer)."""

    return dict(to_jsonable_python(value))


def _dumped(values: dict[str, Any]) -> dict[str, Any]:
    return {key: _value(value) for key, value in values.items()}


def tool_implementations(workspace: Path) -> dict[str, Callable[[Any], Any]]:
    """Bind the Capability Tools to one project workspace."""

    workspace = Path(workspace)

    def run_ref(handler: Callable[[Path, str], dict[str, Any]]) -> Callable[[Any], Any]:
        return lambda values: handler(workspace, RunRef.model_validate(_value(values)).run_id)

    def settle_draft(values: Any) -> dict[str, Any]:
        request = SettleManifestRequest.model_validate(_value(values))
        corrected = next(iter(request.corrected.values()), None)
        return settle_manifest(
            workspace,
            request.run_id,
            request.first.model_dump(mode="json"),
            corrected.model_dump(mode="json") if corrected else None,
        )

    def settle_drafted(values: Any) -> dict[str, Any]:
        request = SettleAssumptionsRequest.model_validate(_value(values))
        corrected = next(iter(request.corrected.values()), None)
        return settle_assumptions(
            workspace, request.run_id, request.draft.model_dump(mode="json"), corrected.model_dump(mode="json") if corrected else None
        )

    def diagnosis_base(values: Any) -> dict[str, Any]:
        request = BaseStep.model_validate(_value(values))
        asked = DiagnosisRequest.model_validate(request.request)
        copy_source(workspace, asked.source_run_id, request.run_id)
        write_json(SiteData(workspace, request.run_id).path(OPTIONS_FILE), {"max_asks": asked.max_asks})
        return base_step(workspace, request.run_id, asked.mode, "person" if asked.assumptions_file else "model")

    def diagnosis_choose(values: Any) -> dict[str, Any]:
        request = ChooseStep.model_validate(_value(values))
        return choose_step(workspace, request.run_id, request.request)

    def diagnosis_formal(values: Any) -> dict[str, Any]:
        request = FormalStep.model_validate(_value(values))
        return formal_step(workspace, request.run_id, request.choice, _dumped(request.rewrites), request.rewrite_errors)

    return {
        "survey-energy-inputs": run_ref(survey_brief),
        "settle-manifest": settle_draft,
        "parse-energy-inputs": run_ref(parse_inputs),
        "profile-energy-data": run_ref(profile_meters),
        "caliber-facts": run_ref(caliber_brief),
        "settle-assumptions": settle_drafted,
        "build-foundation": run_ref(build_foundation),
        "run-lenses": run_ref(lens_step),
        "diagnosis-base": diagnosis_base,
        "diagnosis-choose": diagnosis_choose,
        "diagnosis-formal": diagnosis_formal,
    }


def _source_completed(workspace: Path, source_run_id: str) -> None:
    """Refuse a candidates run the runtime recorded as not completed."""

    try:
        state = FileWorkflowStateStore(workspace).load(source_run_id)
    except FileNotFoundError:
        return  # steps run outside the runtime (tests, tools) keep no state
    if state.status != WorkflowStatus.COMPLETED:
        raise ValueError(f"run {source_run_id} did not complete ({state.status}); its register is not final")


def _freeze_register(workspace: Path, run_id: str, name: str) -> None:
    """Copy the register a person changed into the run; a book without one, or one that does not read, refuses the start."""

    source = _project_file(workspace, name)
    if not register_from_book(source)["assumptions"]:
        raise ValueError(f"{name} 的假设表没有一条假设")
    folder = run_dir(workspace, run_id) / PERSON_REGISTER
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / source.name).is_file():
        shutil.copy2(source, folder / source.name)


__all__ = ["tool_implementations"]
