from __future__ import annotations

from manyselves.packkit import conversation, each, flow, publish

from ..model_steps.diagnosis_report import rewrite_diagnosis_section
from ..roles import DIAGNOSIS_REPORT, DIAGNOSTICIAN
from ..steps.diagnosis_report import diagnosis_choose, diagnosis_formal, diagnosis_rewritten
from ..types import DiagnosisReportRequest, RewriteRequest, Rewritten, Summary


@flow(id="energy-diagnosis-report")
def energy_diagnosis_report(request: DiagnosisReportRequest) -> Summary:
    """Assemble the formal diagnosis report from what a person chose."""

    choice = diagnosis_choose(request)
    rewrites = each(choice.requests, rewrite_one, key="key", concurrency=8)
    summary = diagnosis_formal(choice=choice, rewrites=rewrites.results, rewrite_errors=rewrites.errors)
    publish(DIAGNOSIS_REPORT, summary, name="report")
    return summary


@flow(id="rewrite-section")
def rewrite_one(item: RewriteRequest, key: str) -> Rewritten:
    """One section written again in a conversation of its own, checked, and corrected once there."""

    writing = conversation(DIAGNOSTICIAN, key="diagnosis-rewrite")
    checked = rewrite_diagnosis_section(item, conversation=writing)
    return diagnosis_rewritten(key=key, checked=checked)
