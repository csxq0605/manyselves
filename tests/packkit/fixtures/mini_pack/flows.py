from manyselves.packkit import each, flow, publish, value, when

from .model_steps import judge_claim
from .roles import REVIEW
from .steps import split_claims, summarize
from .types import ReviewRequest, Summary


@flow
def review_claims(request: ReviewRequest) -> Summary:
    """Judge every claim of the document, unless only a quick split was asked."""

    claims = split_claims(request)
    verdicts, failed = when(
        request.mode == "quick",
        then=lambda: (value({}), value({})),
        otherwise=lambda: _judged(claims),
    )
    summary = summarize(verdicts=verdicts, failed=failed)
    publish(REVIEW, summary)
    return summary


def _judged(claims):
    judged = each(claims.claims, judge_claim, key="key", concurrency=2)
    return judged.results, judged.errors
