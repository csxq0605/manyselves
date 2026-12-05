"""Who reads and judges, what the pack delivers, and what it may ask a person."""

from manyselves.packkit import Agent, Interaction, Output

from .types import ReviewReport, Signoff

REVIEWER = Agent(id="document-reviewer", instructions="agents/document-reviewer.md", conversation_mode="run")
REPORT = Output(id="review-report", label="检查表审查结果", type=ReviewReport)
SIGNOFF = Interaction(id="review-signoff", title="确认审查结果", type=Signoff, kind="confirmation", submit_label="签署")
