"""What the program does: read the frozen document, hand the reviewer the adopted verdicts, assemble and sign the report."""

from manyselves.packkit import BusinessError, Checked, Keyed, StepContext, step

from .domain import text
from .types import (
    AdoptedFinding,
    ChecklistItem,
    Document,
    Finding,
    ItemRow,
    ReviewFindings,
    ReviewNote,
    ReviewReport,
    ReviewRequest,
    Signoff,
)


@step(publishes="document")
def load_document(request: ReviewRequest, ctx: StepContext) -> Document:
    """读启动时冻结的那一份文件。"""
    try:
        body = text.read_text(ctx.inputs.path("document.txt"))
    except text.DocumentError as exc:
        raise BusinessError(str(exc)) from exc
    return Document(path=request.document_path, text=body, lines=body.count("\n") + 1)


@step
def adopted(judged: Keyed[Checked[Finding]], checklist: list[ChecklistItem]) -> Keyed[AdoptedFinding]:
    """每条采用的结论，连同这一条问的是什么，给复核人看。"""
    questions = {item.id: item.question for item in checklist}
    return {key: AdoptedFinding(question=questions[key], **entry.value.model_dump()) for key, entry in judged.items()}


@step
def notes_on_judged(review: Checked[ReviewFindings], judged: Keyed[Checked[Finding]]) -> Keyed[ReviewNote]:
    """复核意见里写给已判条目的那些；键写错的不拿去重判，留在复核的问题里进报告。"""
    return {key: note for key, note in review.value.findings.items() if key in judged}


@step
def build_report(
    checklist: list[ChecklistItem],
    judged: Keyed[Checked[Finding]],
    failed: Keyed[str],
    review: Checked[ReviewFindings],
    reworked: Keyed[Checked[Finding]],
    rework_failed: Keyed[str],
) -> ReviewReport:
    """按检查表顺序列出每一条：重判过的用重判结果，没判出来的记 failed；统计；列出没满足和资料不足的。"""
    rows: list[ItemRow] = []
    for item in checklist:
        note = review.value.findings.get(item.id)
        chosen = reworked.get(item.id) or judged.get(item.id)
        if chosen is None:
            rows.append(ItemRow(item_id=item.id, question=item.question, verdict="failed",
                                note=failed.get(item.id, "没有得到结论")))
            continue
        finding = chosen.value
        rows.append(ItemRow(
            item_id=item.id, question=item.question, verdict=finding.verdict, evidence=finding.evidence,
            note=finding.note, problems=chosen.problems, review=note,
            reworked=item.id in reworked, rework_error=rework_failed.get(item.id),
        ))
    counts = {kind: sum(1 for row in rows if row.verdict == kind) for kind in ("met", "not_met", "insufficient", "failed")}
    open_items = [row.item_id for row in rows if row.verdict in ("not_met", "insufficient")]
    return ReviewReport(counts=counts, open_items=open_items, items=rows, review_problems=review.problems)


@step
def signed(report: ReviewReport, signoff: Signoff | None) -> ReviewReport:
    """签署：人不接受时整份报告作为业务失败结束，原因给人看。"""
    if signoff is not None and not signoff.accepted:
        raise BusinessError(f"{signoff.name} 未签署：{signoff.note or '没有写原因'}")
    return report.model_copy(update={"signed": signoff})
