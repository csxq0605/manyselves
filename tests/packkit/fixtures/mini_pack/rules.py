from manyselves.packkit import RuleContext, rule

from .types import Verdict


@rule("MC-QUOTE", text="quote 要从这一条的原文里一字不改地摘。")
def quote_from_claim(verdict: Verdict, ctx: RuleContext):
    claim = ctx.inputs["claim"]
    if verdict.quote not in claim.text:
        yield f"quote“{verdict.quote}”不在原文里"


@rule("MC-KEY", severity="soft", text="key 照抄。")
def key_copied(verdict: Verdict, ctx: RuleContext):
    if verdict.key != ctx.inputs["claim"].key:
        yield "key 和这一条的不同"
