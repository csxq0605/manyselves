from manyselves.packkit import Checked, Keyed, step

from .domain import claims
from .types import ClaimSet, ReviewRequest, Summary, Verdict


@step
def split_claims(request: ReviewRequest) -> ClaimSet:
    """Split the document into claims, one per sentence."""

    return ClaimSet.model_validate({"claims": claims.split(request.document)})


@step
def summarize(verdicts: Keyed[Checked[Verdict]], failed: Keyed[str]) -> Summary:
    """One line per judged claim; the claims that could not be judged."""

    lines = [
        f"{key}: {'成立' if item.value.holds else '不成立'}（{item.value.quote}）"
        + ("（修过）" if item.fixed else "")
        for key, item in sorted(verdicts.items())
    ]
    return Summary(lines=lines, failed=sorted(failed))
