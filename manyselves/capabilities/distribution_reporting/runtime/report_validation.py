"""Capability-owned deterministic final-report structure validation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from .assets import validate_final_report_markdown
from .models.agentic import EditedReportSubmission, StrictModel
from .storage import ReportingStore


class ValidationFailure(StrictModel):
    check_id: str = Field(min_length=1, description="Stable structural check id.")
    finding_id: str | None = Field(
        default=None,
        description="Finding associated with this structural failure, when applicable.",
    )
    target_path: str = Field(
        min_length=1,
        description="Exact structured path inspected by the structural check.",
    )
    message: str = Field(
        min_length=1,
        description="Observed structural mismatch without semantic reviewer judgment.",
    )


class ValidationReport(StrictModel):
    kind: Literal["validation_report"] = "validation_report"
    validation_protocol_version: int = Field(
        default=1,
        ge=1,
        description="Validation binding protocol; missing legacy values are version 1.",
    )
    run_id: str = Field(min_length=1, description="Immutable current report run id.")
    subject_ref: str = Field(min_length=1, description="Exact validated subject artifact.")
    subject_revision: int | None = Field(
        default=None,
        ge=0,
        description="Workflow revision of the exact validated subject when revisioned.",
    )
    validator: str = Field(
        min_length=1,
        description="Deterministic validator implementation and version identifier.",
    )
    check_ids: list[str] = Field(
        description="All explicit structural checks executed for this subject."
    )
    failures: list[ValidationFailure] = Field(
        default_factory=list,
        description="Structural failures; empty means structural validation passed.",
    )
    passed: bool = Field(
        description="Derived by the validator from failures; never a semantic approval."
    )

    @model_validator(mode="after")
    def passed_matches_failures(self) -> "ValidationReport":
        if self.passed != (not self.failures):
            raise ValueError("validation report passed must equal not failures")
        return self


def validate_final_report_structure(
    *,
    store: ReportingStore,
    state: dict[str, Any],
    markdown: str,
    phase: str,
) -> None:
    """Persist the structural report and raise ``ValueError`` on failure."""

    run_id = state["run_id"]
    validation_ref = f"Work/runs/{run_id}/reviews/report-integrity-{phase}.json"
    subject_ref = f"Work/runs/{run_id}/validation/report-{phase}.md"
    store.write_text(subject_ref, markdown)
    revision_text = phase.removeprefix("chief-candidate-r")
    subject_revision = (
        int(revision_text)
        if phase.startswith("chief-candidate-r") and revision_text.isdigit()
        else None
    )
    check_ids = ["final_report.fixed_sections_and_markdown"]
    try:
        edited = state.get("edited_report")
        plan = (
            edited.special_topic_plan
            if isinstance(edited, EditedReportSubmission)
            else state.get("special_topic_plan")
        )
        validate_final_report_markdown(markdown, plan)
    except ValueError as exc:
        store.write_json(
            validation_ref,
            ValidationReport(
                validation_protocol_version=2,
                run_id=run_id,
                subject_ref=subject_ref,
                subject_revision=subject_revision,
                validator="final-report-structure/v2",
                check_ids=check_ids,
                failures=[
                    ValidationFailure(
                        check_id=check_ids[0],
                        target_path="markdown",
                        message=str(exc),
                    )
                ],
                passed=False,
            ).model_dump(mode="json"),
        )
        raise ValueError(f"总报告完整性校验未通过：{exc}") from exc
    store.write_json(
        validation_ref,
        ValidationReport(
            validation_protocol_version=2,
            run_id=run_id,
            subject_ref=subject_ref,
            subject_revision=subject_revision,
            validator="final-report-structure/v2",
            check_ids=check_ids,
            passed=True,
        ).model_dump(mode="json"),
    )


__all__ = [
    "ValidationFailure",
    "ValidationReport",
    "validate_final_report_structure",
]
