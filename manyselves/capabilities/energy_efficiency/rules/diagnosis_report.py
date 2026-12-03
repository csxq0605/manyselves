"""The program's check of a section written again under what a person chose, as a rule."""

from __future__ import annotations

from manyselves.packkit import RuleContext, rule

from ..domain.diagnosis_formal import rewrite_problems
from ..types import SectionRewrite


@rule("DR-REWRITE", text="只按人定的改写：主数用人定的参照写，人定不保留的数不再用，不添原来没有的证据，证据状态照原来的；句柄和引用都要读得出来。")
def as_chosen(rewrite: SectionRewrite, ctx: RuleContext) -> list[str]:
    return rewrite_problems(ctx.legacy.workspace, ctx.run_id, ctx.inputs["request"].key, rewrite.model_dump(mode="json"))


REWRITE = [as_chosen]
