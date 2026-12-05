"""What the program checks of each verdict and of the review the reviewer submits."""

from manyselves.packkit import RuleContext, rule

from .domain import text
from .types import Document, Finding, ReviewFindings


def _item_id(ctx: RuleContext) -> str:
    """The id the verdict is for: check-item reads the item, revise-finding its id."""
    given = ctx.inputs.get("id")
    if given is None:
        item = ctx.inputs["item"]
        given = item["id"] if isinstance(item, dict) else item.id
    return given


@rule("CR-ID", text="item_id 照抄输入里的条目 id。")
def same_item(finding: Finding, ctx: RuleContext):
    expected = _item_id(ctx)
    if finding.item_id != expected:
        yield f"item_id 写成了 {finding.item_id}，应为 {expected}"


@rule("CR-QUOTE", text="evidence 里每一条都是文件原文，逐字照抄（空白可以不同），不改写、不拼接。")
def quotes_are_verbatim(finding: Finding, ctx: RuleContext):
    document = ctx.read("document", Document)
    for n, quote in enumerate(finding.evidence, start=1):
        if not text.quoted(quote, document.text):
            yield f"第 {n} 条依据在文件里找不到原文：“{quote[:40]}”。用 search-document 找到原句后逐字照抄"


@rule("CR-BASIS", text="met 和 not_met 至少给一条原文依据；insufficient 在 note 里写清文件缺什么。")
def verdict_has_basis(finding: Finding, ctx: RuleContext):
    if finding.verdict in ("met", "not_met") and not finding.evidence:
        yield f"判为 {finding.verdict}，但没有原文依据"
    if finding.verdict == "insufficient" and not finding.note.strip():
        yield "判为资料不足，但 note 没写缺什么"


@rule("CR-SEARCHED", severity="soft", text="判资料不足之前，先用 search-document 找过相关的词。")
def searched_before_insufficient(finding: Finding, ctx: RuleContext):
    if finding.verdict == "insufficient" and not any(
            entry.tool == "search-document" and entry.state == "ok" for entry in ctx.receipts):
        yield "判为资料不足，但这一条没有检索过原文"


JUDGING = [same_item, quotes_are_verbatim, verdict_has_basis, searched_before_insufficient]


@rule("RV-ITEMS", text="findings 的键是输入里已有的条目 id；同一条目的意见合并写在一个键下。")
def notes_on_given_items(review: ReviewFindings, ctx: RuleContext):
    given = ctx.inputs["findings"]
    for key, note in review.findings.items():
        if key not in given:
            yield f"意见写给了输入里没有的条目 {key}（“{note.problem[:40]}”）；键要用输入里的条目 id"


REVIEWING = [notes_on_given_items]
