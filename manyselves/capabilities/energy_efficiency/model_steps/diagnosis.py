"""The diagnosis's model turns.  Each signature is what the model reads and submits; its prompt is ``prompts/<id>.md``.

Every turn offers the same four read-only Tools (``tools.PROBES``), so the
conversations that fork from the reading of the base share one prefix.
Only a question and the reader's check may call them: the question
``input.tool_calls`` times (8), and 4 more when its finding goes back once;
the reader as many as its request says.  The other turns have none to make
(their budget is 0, as their quota was).
"""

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
    Finding,
    FindingPatch,
    QuestionBrief,
    RegisterDraft,
    ReviewRequest,
    WriteRequest,
)

RECOVERY = "typed-turn-recovery"
NO_CALLS = 0  # the base, the assumptions, the plan, the writer and its fix read what they were given


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/read-diagnosis-base.md", tools=PROBES, tool_budget=NO_CALLS,
            recovery=RECOVERY)
def read_diagnosis_base(base: BaseRequest) -> BaseNoted:
    """Read the base once; every later conversation forks from this reading."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/draft-diagnosis-assumptions.md", tools=PROBES, tool_budget=NO_CALLS,
            recovery=RECOVERY)
def draft_diagnosis_assumptions(request: BaseRequest) -> RegisterDraft:
    """Draft the assumptions the questions stand on."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/plan-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS,
            recovery=RECOVERY)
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


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/write-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS,
            recovery=RECOVERY)
def write_diagnosis(request: WriteRequest) -> DiagnosisReport:
    """Write the whole diagnosis."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/review-diagnosis.md", tools=PROBES, tool_budget="tool_calls",
            recovery=RECOVERY)
def review_diagnosis(request: ReviewRequest) -> DiagnosisReview:
    """Check the statements that change a decision, having seen the base and the questions only."""


@model_step(agent=DIAGNOSTICIAN, prompt="prompts/fix-diagnosis.md", tools=PROBES, tool_budget=NO_CALLS,
            needs_history=True, recovery=RECOVERY)
def fix_diagnosis(request: DiagnosisFixRequest) -> DiagnosisPatch:
    """Fix the diagnosis once, in the conversation that just read it."""
