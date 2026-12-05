"""The program steps, the start and the text functions, outside a Run."""

import pytest

from manyselves.capabilities.document_review.domain import text
from manyselves.capabilities.document_review.pack import start
from manyselves.capabilities.document_review.steps import (
    adopted,
    build_report,
    load_document,
    notes_on_judged,
    signed,
)
from manyselves.capabilities.document_review.types import (
    ChecklistItem,
    Finding,
    ReviewFindings,
    ReviewNote,
    ReviewRequest,
    Signoff,
)
from manyselves.packkit import BusinessError, Checked, Problem, StartContext, StepContext
from tests.capabilities.document_review.synthetic import make_case

CASE = make_case(3)
CHECKLIST = [ChecklistItem.model_validate(item) for item in CASE.checklist]


def _request(**extra):
    return ReviewRequest(document_path="docs/rules.md", checklist=CHECKLIST, **extra)


def _checked(item_id, verdict="met", *, evidence=("原文",), problems=()):
    return Checked[Finding](value=Finding(item_id=item_id, verdict=verdict, evidence=list(evidence)),
                            problems=list(problems))


def test_load_document_reads_the_frozen_copy(tmp_path):
    ctx = StepContext.for_test(tmp_path, inputs={"inputs/document.txt": CASE.document})
    document = load_document(_request(), ctx=ctx)
    assert document.text == CASE.document
    assert document.lines == CASE.document.count("\n") + 1
    assert document.path == "docs/rules.md"


def test_a_document_that_is_not_utf8_is_a_business_failure(tmp_path):
    ctx = StepContext.for_test(tmp_path, inputs={"inputs/document.txt": "规程".encode("gbk")})
    with pytest.raises(BusinessError, match="UTF-8"):
        load_document(_request(), ctx=ctx)


def test_start_freezes_the_document_and_refuses_other_files(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/rules.md").write_text(CASE.document, encoding="utf-8")
    run_dir = tmp_path / "Work/runs/r1"
    ctx = StartContext(run_id="r1", entry="document-review", workspace=tmp_path, run_dir=run_dir)
    start(ctx, _request())
    assert (run_dir / "inputs/document.txt").read_text(encoding="utf-8") == CASE.document
    # Executed again, the Run keeps the copy it started with.
    (tmp_path / "docs/rules.md").write_text("改过了", encoding="utf-8")
    again = StartContext(run_id="r1", entry="document-review", workspace=tmp_path, run_dir=run_dir, again=True)
    start(again, _request())
    assert (run_dir / "inputs/document.txt").read_text(encoding="utf-8") == CASE.document
    with pytest.raises(BusinessError, match="只审"):
        start(ctx, ReviewRequest(document_path="docs/rules.docx", checklist=CHECKLIST))
    with pytest.raises(BusinessError, match="没有这个文件"):
        start(ctx, ReviewRequest(document_path="docs/missing.md", checklist=CHECKLIST))


def test_adopted_gives_the_reviewer_each_kept_verdict_and_what_the_item_asks():
    first, second = CHECKLIST[:2]
    judged = {first.id: _checked(first.id), second.id: _checked(second.id, "insufficient", evidence=())}
    given = adopted(judged, CHECKLIST)
    assert {key: entry.question for key, entry in given.items()} == {first.id: first.question, second.id: second.question}
    assert {key: Finding(**entry.model_dump(exclude={"question"})) for key, entry in given.items()} == \
        {key: entry.value for key, entry in judged.items()}


def _reviewed(findings=None, problems=()) -> Checked[ReviewFindings]:
    return Checked[ReviewFindings](value=ReviewFindings(findings=findings or {}), problems=list(problems))


def test_only_notes_on_judged_items_go_back_and_a_stray_one_stays_in_the_report():
    first, second = (item.id for item in CHECKLIST[:2])
    stray = Problem(rule="RV-ITEMS", severity="hard", message="意见写给了输入里没有的条目 c-x")
    review = _reviewed({first: ReviewNote(problem="错", severity="blocking"),
                        "c-x": ReviewNote(problem="错", severity="blocking")}, problems=[stray])
    assert list(notes_on_judged(review, {first: _checked(first)})) == [first]
    report = build_report(checklist=CHECKLIST[:2], judged={first: _checked(first)}, failed={second: "没有交结果"},
                          review=review, reworked={}, rework_failed={})
    assert report.review_problems == [stray]


def test_the_report_follows_the_checklist_and_takes_the_reworked_verdict():
    first, second, third = (item.id for item in CHECKLIST[:3])
    soft = Problem(rule="CR-SEARCHED", severity="soft", message="没有检索过原文")
    judged = {first: _checked(first, "met"), second: _checked(second, "insufficient", evidence=(), problems=[soft])}
    review = _reviewed({first: ReviewNote(problem="引错了", severity="blocking"),
                        second: ReviewNote(problem="说得含糊", severity="minor")})
    reworked = {first: _checked(first, "not_met")}
    report = build_report(checklist=CHECKLIST, judged=judged, failed={third: "没有交结果"}, review=review,
                          reworked=reworked, rework_failed={})
    rows = {row.item_id: row for row in report.items}
    assert [row.item_id for row in report.items] == [item.id for item in CHECKLIST]
    assert rows[first].verdict == "not_met" and rows[first].reworked and rows[first].review.severity == "blocking"
    assert rows[second].verdict == "insufficient" and not rows[second].reworked and rows[second].problems == [soft]
    assert rows[third].verdict == "failed" and rows[third].note == "没有交结果"
    later = [item.id for item in CHECKLIST[3:]]
    assert all(rows[item].verdict == "failed" and rows[item].note == "没有得到结论" for item in later)
    assert report.counts == {"met": 0, "not_met": 1, "insufficient": 1, "failed": len(CHECKLIST) - 2}
    assert report.open_items == [first, second]


def test_a_failed_rework_keeps_the_first_verdict_and_says_why():
    first = CHECKLIST[0].id
    report = build_report(checklist=CHECKLIST[:1], judged={first: _checked(first)}, failed={},
                          review=_reviewed({first: ReviewNote(problem="错", severity="blocking")}),
                          reworked={}, rework_failed={first: "没有交结果"})
    row = report.items[0]
    assert (row.verdict, row.reworked, row.rework_error) == ("met", False, "没有交结果")


def test_signing_keeps_the_signature_and_a_refusal_fails_the_report():
    report = build_report(checklist=CHECKLIST[:1], judged={CHECKLIST[0].id: _checked(CHECKLIST[0].id)}, failed={},
                          review=_reviewed(), reworked={}, rework_failed={})
    assert signed(report, Signoff(accepted=True, name="张工")).signed.name == "张工"
    assert signed(report, None).signed is None
    with pytest.raises(BusinessError, match="张工 未签署：依据不全"):
        signed(report, Signoff(accepted=False, name="张工", note="依据不全"))


def test_search_and_quote_checks():
    found, truncated = text.search(CASE.document, "规程")
    assert found and not truncated and all("规程" in line for _n, line in found)
    many, cut = text.search("\n".join(["巡检"] * 50), "巡检")
    assert len(many) == text.MAX_MATCHES and cut
    assert text.quoted("每月 巡检一次，", "每月巡检一次,记录温度")
    assert not text.quoted("  ", "任何文字")
