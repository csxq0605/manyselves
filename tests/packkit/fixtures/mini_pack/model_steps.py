from manyselves.packkit import model_step

from .roles import REVIEWER
from .rules import key_copied, quote_from_claim
from .types import Claim, Verdict


@model_step(agent=REVIEWER, prompt="prompts/judge-claim.md", rules=[quote_from_claim, key_copied], fix_rounds=1)
def judge_claim(claim: Claim) -> Verdict:
    """Judge one claim."""
