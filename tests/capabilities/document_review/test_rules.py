"""The four rules of a verdict and the one of the review, applied outside a Run."""

from manyselves.capabilities.document_review.rules import (
    JUDGING,
    notes_on_given_items,
    quotes_are_verbatim,
    same_item,
    verdict_has_basis,
)
from manyselves.capabilities.document_review.types import (
    ChecklistItem,
    Document,
    Finding,
    ReviewFindings,
)
from manyselves.packkit import JournalEntry, RuleContext
from manyselves.packkit.rules import apply
from tests.capabilities.document_review.synthetic import make_case


def _ctx(case, item_id, receipts=(), *, as_item=False):
    doc = Document(path="docs/rules.md", text=case.document, lines=case.document.count("\n") + 1)
    inputs = {"item": ChecklistItem(id=item_id, question="?")} if as_item else {"id": item_id}
    return RuleContext.for_test(inputs=inputs, receipts=list(receipts), entries={"document": doc})


def test_a_true_quote_passes_and_a_paraphrase_is_sent_back():
    case = make_case(7)
    item = next(i for i, kind in case.answers.items() if kind == "met")
    ok = Finding(item_id=item, verdict="met", evidence=[case.quotes[item]])
    assert apply([quotes_are_verbatim], ok, _ctx(case, item)) == []
    bad = Finding(item_id=item, verdict="met", evidence=["大意是每个月看一次"])
    assert [p.rule for p in apply([quotes_are_verbatim], bad, _ctx(case, item))] == ["CR-QUOTE"]


def test_a_quote_may_differ_in_spaces_and_full_width_forms_only():
    case = make_case(7)
    item = next(i for i, kind in case.answers.items() if kind != "insufficient")
    quote = case.quotes[item]
    spaced = " ".join(quote).replace("，", ",")
    assert apply([quotes_are_verbatim], Finding(item_id=item, verdict="met", evidence=[spaced]), _ctx(case, item)) == []
    joined = quote + FILLER_TAIL
    assert [p.rule for p in apply([quotes_are_verbatim], Finding(item_id=item, verdict="met", evidence=[joined]),
                                  _ctx(case, item))] == ["CR-QUOTE"]


FILLER_TAIL = "并由厂长签字。"


def test_insufficient_without_a_note_is_hard_and_without_a_search_is_soft():
    case = make_case(7)
    found = apply(JUDGING, Finding(item_id="c-spares", verdict="insufficient"), _ctx(case, "c-spares"))
    assert {(p.rule, p.severity) for p in found} == {("CR-BASIS", "hard"), ("CR-SEARCHED", "soft")}


def test_a_search_before_insufficient_clears_the_soft_problem():
    case = make_case(7)
    searched = JournalEntry(receipt="R1", seq=1, tool="search-document", arguments={"query": "备件"}, state="ok",
                            result={"matches": [], "truncated": False})
    finding = Finding(item_id="c-spares", verdict="insufficient", note="文件没写备件库存")
    assert apply(JUDGING, finding, _ctx(case, "c-spares", [searched])) == []


def test_item_id_is_checked_against_the_item_or_the_id_it_was_given():
    case = make_case(7)
    wrong = Finding(item_id="c-records", verdict="insufficient", note="没写")
    assert [p.rule for p in apply([same_item], wrong, _ctx(case, "c-spares"))] == ["CR-ID"]
    assert [p.rule for p in apply([same_item], wrong, _ctx(case, "c-spares", as_item=True))] == ["CR-ID"]
    assert apply([same_item], wrong, _ctx(case, "c-records", as_item=True)) == []


def test_met_and_not_met_need_a_quote():
    case = make_case(7)
    for verdict in ("met", "not_met"):
        found = apply([verdict_has_basis], Finding(item_id="c-spares", verdict=verdict), _ctx(case, "c-spares"))
        assert [p.rule for p in found] == ["CR-BASIS"]


def test_a_review_note_must_name_an_item_it_was_given():
    given = RuleContext.for_test(inputs={"findings": {"c-1": {"item_id": "c-1", "verdict": "met"}}})
    on_item = ReviewFindings(findings={"c-1": {"problem": "依据不对", "severity": "blocking"}})
    assert apply([notes_on_given_items], on_item, given) == []
    stray = ReviewFindings(findings={"c-9": {"problem": "依据不对", "severity": "blocking"}})
    found = apply([notes_on_given_items], stray, given)
    assert [(p.rule, p.severity) for p in found] == [("RV-ITEMS", "hard")] and "c-9" in found[0].message
