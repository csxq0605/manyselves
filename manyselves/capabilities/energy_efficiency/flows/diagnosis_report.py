"""energy-diagnosis-report: the flow, as the YAML wrote it (migration phase M).

The program reads what a person chose on a diagnosis's choice book and
refuses while a difference has no choice.  Only a section the choices make
wrong is written again, each in a conversation of its own, checked by the
program and corrected once in the same conversation; the program then
assembles and prints the formal report.  With nothing to write again no
model is asked.
"""

from __future__ import annotations

from manyselves.packkit import conversation, each, flow, publish

from ..model_steps.diagnosis_report import fix_section, rewrite_section
from ..roles import DIAGNOSIS_REPORT, DIAGNOSTICIAN
from ..steps.diagnosis_report import (
    diagnosis_choose,
    diagnosis_formal,
    diagnosis_rewrite_check,
    diagnosis_rewritten,
)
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
    rewrite = rewrite_section(item, conversation=writing)
    check = diagnosis_rewrite_check(key=key, rewrite=rewrite)
    fixed = each(check.requests, fix_section, key="key", concurrency=1, conversation=writing)
    return diagnosis_rewritten(key=key, rewrite=rewrite, patches=fixed.results)
