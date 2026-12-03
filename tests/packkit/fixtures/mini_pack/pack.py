from manyselves.packkit import BusinessError, Pack, StartContext

from .flows import review_claims
from .roles import REVIEW, REVIEWER
from .types import ReviewRequest


def prepare(ctx: StartContext, request: ReviewRequest) -> None:
    """启动准备：文件里至少要有一句话"""

    if not request.document.strip("。 \n"):
        raise BusinessError("文件里没有一句完整的话")


PACK = Pack(
    id="mini-review",
    version="0.1.0",
    description="Check each claim of a short document against the document",
    entrypoints=[review_claims],
    agents=[REVIEWER],
    outputs=[REVIEW],
    start=prepare,
)
