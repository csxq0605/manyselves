"""document-review: read once, judge each item in a fork of the reading, review, judge the blocking items again."""

from manyselves.packkit import (
    Checked,
    ask,
    conversation,
    each,
    field,
    flow,
    fork,
    publish,
    resume_conversation,
    when,
)

from .model_steps import check_item, read_document, review_findings, revise_finding
from .roles import REPORT, REVIEWER, SIGNOFF
from .steps import adopted, build_report, load_document, notes_on_judged, signed
from .types import Finding, ReviewNote, ReviewReport, ReviewRequest


@flow
def rework(note: ReviewNote, key: str) -> Checked[Finding]:
    """复核认为错了的条目：回到当初判它的那段对话里重判。"""
    judged_in = resume_conversation(REVIEWER, key="check", item_key=key)
    return revise_finding(note=note, id=key, conversation=judged_in)


@flow(id="document-review")
def document_review(request: ReviewRequest) -> ReviewReport:
    """对照检查表逐条审一份文件：读一次，按条分叉判断，复核，按 blocking 意见重判，必要时由人签署。"""
    document = load_document(request)

    # 文件读一次；每一条从这段对话分叉出去判，文件作为共同前缀复用
    reading = conversation(REVIEWER, key="reading")
    read_document(document, conversation=reading)
    judged = each(request.checklist, check_item, key="id", fork_from=reading, fork_key="check", concurrency=5)

    # 复核人只看过文件和结论，没看过逐条判断的过程
    review = review_findings(adopted(judged.results, request.checklist), conversation=fork(reading, key="review"))
    notes = notes_on_judged(review, judged.results)
    reworked = each(notes, rework, where=[field("severity") == "blocking"], concurrency=5)

    report = build_report(
        checklist=request.checklist, judged=judged.results, failed=judged.errors,
        review=review, reworked=reworked.results, rework_failed=reworked.errors,
    )
    final = when(request.signoff.truthy(), then=lambda: _signed(report), otherwise=lambda: report)
    publish(REPORT, final)
    return final


def _signed(report):
    # 签署人要先看得到报告：以 draft 发布后再等人签（同配电先发布就绪情况再问补不补资料）
    publish(REPORT, report, name="draft", call_id="publish-draft")
    return signed(report, ask(SIGNOFF))
