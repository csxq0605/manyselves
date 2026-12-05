"""document-review end to end with a scripted model that answers from the answer key.

The scripted model tests the flow and the rules, not a model: it judges as
the answer key says, except where a test makes it go wrong on purpose.
"""

import pytest

from manyselves.capabilities.document_review.pack import PACK
from manyselves.packkit.flowtest import (
    ModelCall,
    Say,
    ScriptedModel,
    Submit,
    UseTools,
    rerun_flow,
    run_flow,
)
from tests.capabilities.document_review.synthetic import make_case

CASE = make_case(11)
# 第一次故意改写原文：应被 CR-QUOTE 退回一次，修好
WRONG = next(item for item, kind in CASE.answers.items() if kind != "insufficient")
# 不交：这一条应记为 failed，其余照常
SILENT = next(item for item in CASE.answers if item != WRONG)


def right(case, item: str) -> dict:
    kind = case.answers[item]
    if kind == "insufficient":
        return {"item_id": item, "verdict": kind, "evidence": [], "note": "文件没写"}
    return {"item_id": item, "verdict": kind, "evidence": [case.quotes[item]], "note": ""}


def answering(case, *, wrong: str | None = None, silent: str | None = None):
    def judge(call: ModelCall):
        item = call.input["id"]
        if item == wrong:
            return Submit({**right(case, item), "evidence": ["大意如此"]})
        if item == silent:
            return Say("我觉得应该是值班人员。")
        if case.answers[item] == "insufficient":
            return UseTools([("search-document", {"query": "规程"})], then=lambda _results: Submit(right(case, item)))
        return Submit(right(case, item))

    return judge


def model(case=CASE, *, wrong=WRONG, silent=SILENT, review=None, revise=None) -> ScriptedModel:
    answers = {
        "read-document": Submit({"summary": "设备维护规程", "sections": []}),
        "check-item": answering(case, wrong=wrong, silent=silent),
        "check-item--fix": lambda call: Submit(right(case, call.origin_input["id"])),
        "review-findings": review or Submit({"findings": {}}),
    }
    if revise is not None:
        answers["revise-finding"] = revise
    return ScriptedModel(answers)


def request(case=CASE, **extra):
    return {"document_path": "docs/rules.md", "checklist": case.checklist, **extra}


def files(case=CASE):
    return {"docs/rules.md": case.document}


def rows_of(run) -> dict:
    return {row["item_id"]: row for row in run.result["items"]}


async def test_review_matches_the_answer_key_and_sends_one_quote_back(tmp_path):
    scripted = model()
    run = await run_flow(PACK, "document-review", request(), model=scripted, workspace=tmp_path, files=files())
    assert run.status == "completed"
    rows = rows_of(run)
    assert rows[SILENT]["verdict"] == "failed"
    assert set(run.errors("check-item")) == {SILENT}
    for item, kind in CASE.answers.items():
        if item != SILENT:
            assert rows[item]["verdict"] == kind
            assert not [p for p in rows[item]["problems"] if p["severity"] == "hard"]
    assert [call.origin_input["id"] for call in scripted.asked("check-item--fix")] == [WRONG]
    assert run.outputs["review-report"] == run.result
    # The reviewer read the document once; every item was judged in a fork of that reading.
    assert len(scripted.asked("read-document")) == 1
    assert run.result["counts"]["failed"] == 1


@pytest.mark.parametrize("seed", range(20))
async def test_every_seed_is_judged_as_the_answer_key_says(tmp_path, seed):
    case = make_case(seed)
    run = await run_flow(PACK, "document-review", request(case), model=model(case, wrong=None, silent=None),
                         workspace=tmp_path, files=files(case))
    assert run.status == "completed"
    assert {item: row["verdict"] for item, row in rows_of(run).items()} == case.answers
    assert run.result["open_items"] == [item for item, kind in case.answers.items() if kind != "met"]
    for item, row in rows_of(run).items():
        assert row["problems"] == []
        assert row["evidence"] == ([case.quotes[item]] if item in case.quotes else [])


async def test_a_blocking_note_sends_its_item_back_to_the_conversation_that_judged_it(tmp_path):
    blocked, minor = list(CASE.answers)[:2]

    def revise(call: ModelCall):
        # Its own judging conversation: the item it judged is in the history it resumes.
        assert any(f'"id": "{blocked}"' in str(turn["content"]) or blocked in str(turn["content"])
                   for turn in call.history)
        assert call.input["id"] == blocked
        return Submit({**right(CASE, blocked), "note": "复核意见不成立，原文如此"})

    review = Submit({"findings": {
        blocked: {"problem": "依据引错了", "severity": "blocking", "suggestion": "重引"},
        minor: {"problem": "措辞可以更好", "severity": "minor"},
    }})
    scripted = model(wrong=None, silent=None, review=review, revise=revise)
    run = await run_flow(PACK, "document-review", request(), model=scripted, workspace=tmp_path, files=files())
    assert run.status == "completed"
    rows = rows_of(run)
    assert [call.input["id"] for call in scripted.asked("revise-finding")] == [blocked]
    assert rows[blocked]["reworked"] and rows[blocked]["note"] == "复核意见不成立，原文如此"
    assert rows[blocked]["review"]["severity"] == "blocking"
    assert not rows[minor]["reworked"] and rows[minor]["review"]["severity"] == "minor"


async def test_a_rework_that_breaks_a_rule_keeps_its_problems_without_another_round(tmp_path):
    blocked = next(item for item, kind in CASE.answers.items() if kind != "insufficient")
    review = Submit({"findings": {blocked: {"problem": "错了", "severity": "blocking"}}})
    revise = Submit({**right(CASE, blocked), "evidence": ["文件里没有这句话"]})
    scripted = model(wrong=None, silent=None, review=review, revise=revise)
    run = await run_flow(PACK, "document-review", request(), model=scripted, workspace=tmp_path, files=files())
    assert run.status == "completed"
    row = rows_of(run)[blocked]
    assert row["reworked"] and [p["rule"] for p in row["problems"]] == ["CR-QUOTE"]
    assert len(scripted.asked("revise-finding")) == 1



async def test_a_note_on_an_item_that_is_not_there_is_sent_back_once(tmp_path):
    blocked = next(item for item, kind in CASE.answers.items() if kind != "insufficient")
    stray = {"findings": {"c-x": {"problem": "依据引错了", "severity": "blocking"}}}
    fixed = {"findings": {blocked: {"problem": "依据引错了", "severity": "blocking"}}}
    revise = Submit(right(CASE, blocked))
    scripted = model(wrong=None, silent=None, review=Submit(stray), revise=revise)
    scripted.answers["review-findings--fix"] = Submit(fixed)
    run = await run_flow(PACK, "document-review", request(), model=scripted, workspace=tmp_path, files=files())
    assert run.status == "completed"
    assert [call.input["id"] for call in scripted.asked("revise-finding")] == [blocked]
    assert rows_of(run)[blocked]["reworked"] and run.result["review_problems"] == []


async def test_a_note_still_on_a_missing_item_is_reported_and_not_judged_again(tmp_path):
    # 修过一轮仍写错键：不拿去重判（那里没有这个条目的对话），问题进报告，其余照常
    stray = Submit({"findings": {"c-x": {"problem": "依据引错了", "severity": "blocking"}}})
    scripted = model(wrong=None, silent=None, review=stray)
    scripted.answers["review-findings--fix"] = stray
    run = await run_flow(PACK, "document-review", request(), model=scripted, workspace=tmp_path, files=files())
    assert run.status == "completed"
    assert scripted.asked("revise-finding") == []
    assert [p["rule"] for p in run.result["review_problems"]] == ["RV-ITEMS"]
    assert all(row["verdict"] == CASE.answers[row["item_id"]] for row in run.result["items"])

async def test_rerun_without_changes_calls_no_model(tmp_path):
    # A quote sent back and fixed, a search before an insufficient verdict: all replayed from their records.
    first = await run_flow(PACK, "document-review", request(), model=model(silent=None), workspace=tmp_path,
                           files=files())
    again = await rerun_flow(first, model=None)  # 任何没命中记录的模型回合都会让测试失败
    assert again.status == "completed"
    assert again.result == first.result
    assert any(entry.endswith("#check-item") for entry in again.replayed())
    assert any(entry.endswith("#fix") for entry in again.replayed())


async def test_rerun_asks_again_only_the_item_that_failed(tmp_path):
    # A turn that gave no result is not recorded: executed again, only that item is asked again, and the
    # review, whose input now has that item's verdict too.
    first = await run_flow(PACK, "document-review", request(), model=model(), workspace=tmp_path, files=files())
    assert rows_of(first)[SILENT]["verdict"] == "failed"
    second = ScriptedModel({"check-item": lambda call: Submit(right(CASE, call.input["id"])),
                            "review-findings": Submit({"findings": {}})})
    again = await rerun_flow(first, model=second)
    assert again.status == "completed"
    assert [call.input["id"] for call in second.asked("check-item")] == [SILENT]
    assert len(second.asked()) == 2
    assert rows_of(again)[SILENT]["verdict"] == CASE.answers[SILENT]


async def test_signoff_waits_for_a_person_and_a_refusal_fails_the_run(tmp_path):
    waiting = await run_flow(PACK, "document-review", request(signoff=True), model=model(), workspace=tmp_path,
                             files=files())
    assert waiting.status == "waiting"
    assert "review-report" not in waiting.outputs
    unsigned = await run_flow(PACK, "document-review", request(), model=model(), workspace=tmp_path / "plain",
                              files=files())
    assert waiting.outputs["draft"] == unsigned.result  # 签署人看的就是不签署时会发布的那份


async def test_a_signed_report_carries_the_signature(tmp_path):
    run = await run_flow(PACK, "document-review", request(signoff=True), model=model(), workspace=tmp_path,
                         files=files(), answers_for_ask={"review-signoff": {"accepted": True, "name": "张工"}})
    assert run.status == "completed"
    assert run.result["signed"] == {"accepted": True, "name": "张工", "note": ""}


async def test_a_refused_signature_fails_the_run_with_the_reason(tmp_path):
    run = await run_flow(PACK, "document-review", request(signoff=True), model=model(), workspace=tmp_path,
                         files=files(),
                         answers_for_ask={"review-signoff": {"accepted": False, "name": "张工", "note": "依据不全"}})
    assert run.status == "failed"
    assert "张工 未签署：依据不全" in str(run.failure)
    assert "review-report" not in run.outputs and "draft" in run.outputs
