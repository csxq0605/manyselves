from __future__ import annotations

from manyselves.packkit import model_step

from ..domain.diagnosis import patched_finding
from ..roles import DIAGNOSTICIAN
from ..rules.diagnosis import INVESTIGATION
from ..steps.diagnosis import PLAN, REGISTER
from ..steps.site import SITE
from ..tools import PROBES
from ..types import (
    BaseNoted,
    BaseRequest,
    DiagnosisFixRequest,
    DiagnosisPatch,
    DiagnosisPlan,
    DiagnosisReport,
    DiagnosisReview,
    DiagnosisSynthesis,
    Finding,
    FindingPatch,
    QuestionBrief,
    RegisterDraft,
    ReviewRequest,
    SectionDraft,
    SectionWriteRequest,
    SynthesisRequest,
    WriteRequest,
)

RECOVERY = "typed-turn-recovery"
NO_CALLS = 0  # the base, the assumptions, the plan, the writer and its fix read what they were given

@model_step(agent=DIAGNOSTICIAN, prompt="prompts/read-diagnosis-base.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY, reasoning_effort="low")
def read_diagnosis_base(base: BaseRequest) -> BaseNoted:
    """Read the base once; every later conversation forks from this reading."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/draft-diagnosis-assumptions.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY)
def draft_diagnosis_assumptions(request: BaseRequest) -> RegisterDraft:
    """Draft the assumptions the questions stand on."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/plan-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY)
def plan_diagnosis(request: BaseRequest) -> DiagnosisPlan:
    """Put the differences into business questions."""


@model_step(
    agent=DIAGNOSTICIAN,
    prompt="prompts/investigate-question.md",
    tools=PROBES,
    rules=INVESTIGATION,
    fix_rounds=1,
    fix_prompt="prompts/investigate-question--fix.md",
    fix_output=FindingPatch,
    apply_fix=patched_finding,
    keep_draft=False,  # the revision is kept, as it always was, even when the check still finds as much in it
    tool_budget="tool_calls",
    free_rejections=3,
    fix_tool_budget=4,
    recovery=RECOVERY,
    reads=(SITE, REGISTER, PLAN),
)
def investigate_question(question: QuestionBrief) -> Finding:
    """Investigate one question to a preferred conclusion, with the read-only Tools; corrected once in the same fork."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/write-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY)
def write_diagnosis(request: WriteRequest) -> DiagnosisReport:
    """Write the whole diagnosis."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/write-diagnosis-section.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY, reasoning_effort="low")
def write_diagnosis_section(request: SectionWriteRequest) -> SectionDraft:
    """Write one diagnosis section while preserving the program-owned structure."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/synthesize-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY, reasoning_effort="low")
def synthesize_diagnosis(request: SynthesisRequest) -> DiagnosisSynthesis:
    """Combine independently written sections into the report-level diagnosis."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/review-diagnosis.md", tools=PROBES, tool_budget="tool_calls", recovery=RECOVERY)
def review_diagnosis(request: ReviewRequest) -> DiagnosisReview:
    """Check the statements that change a decision, having seen the base and the questions only."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/fix-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS, recovery=RECOVERY, reasoning_effort="low")
def fix_diagnosis(request: DiagnosisFixRequest) -> DiagnosisPatch:
    """Fix the diagnosis once, in a fresh fork from the base and plan."""
