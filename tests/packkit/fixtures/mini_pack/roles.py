from manyselves.packkit import Agent, Output

from .types import Summary

REVIEWER = Agent("claim-reviewer", instructions="agents/claim-reviewer.md")
REVIEW = Output("claim-review", label="审查结果", type=Summary)
