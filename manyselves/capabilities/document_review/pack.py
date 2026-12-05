"""document-review: one engineering document, checked against a checklist."""

from pathlib import PurePosixPath

from manyselves.packkit import BusinessError, Pack, StartContext

from .flows import document_review
from .roles import REPORT, REVIEWER, SIGNOFF
from .types import ReviewRequest


def start(ctx: StartContext, request: ReviewRequest) -> None:
    """把要审的文件冻结进运行：之后文件再改，这次运行看到的还是启动时那一份。"""
    if PurePosixPath(request.document_path).suffix not in (".md", ".txt"):
        raise BusinessError(f"只审 UTF-8 文本文件（.md、.txt）：{request.document_path}")
    ctx.freeze(request.document_path, as_name="document.txt")


PACK = Pack(
    id="document-review",
    version="1.0.0",
    description="对照检查表逐条审一份工程文件，每条给出原文依据；复核后修，必要时由人签署",
    entrypoints=[document_review],
    agents=[REVIEWER],
    outputs=[REPORT],
    interactions=[SIGNOFF],
    start=start,
)
