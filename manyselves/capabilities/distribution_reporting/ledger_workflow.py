"""Durable judgment ledger, joint review and report composition."""

from __future__ import annotations

import json

from manyselves.kernel.definitions import TaskImageInput
from manyselves.runtime.durable import Problem, RunContext, rule
from manyselves.runtime.durable import _to_json as plain

from . import types as models
from .roles import REPORT_CONSULTANT
from .runtime.ledger_tools import LedgerTools
from .runtime.run_taxonomy import with_run_taxonomy
from .types import ReportOutput


def _tools(ctx):
    return LedgerTools(ctx.workspace, global_knowledge_root=ctx.knowledge_root)


async def _step(ctx, method, **values):
    operation = with_run_taxonomy(getattr(_tools(ctx), method), ctx.workspace)
    return await ctx.step(method, operation, plain(values))


@rule(
    "CH-TABLES",
    text="第三章交上来后先核对程序能定的部分：action_groups 每组在 actions 里写一条、组编号照抄，不写不存在的组；"
    "组内判断行的时限不止一种的要写 interim，措施只写本组判断行给的时限；有措施的判断行都进入 3.2；"
    "只引用台账里有的判断行；cross_findings 引用两个以上模块的现有判断行，conclusion 原样写进正文；"
    "action_lead 不画表格；占位符都能填值，一个对象的数值占位符不放在另一个对象旁边；不照抄写作说明。没过的退回。",
)
def chapter_3_tables(chapter3: models.ChiefChapter3, chief_input: dict, ctx: RunContext) -> list[Problem]:
    rows = json.loads((ctx.run_dir / "ledger" / "judgments.json").read_text(encoding="utf-8"))
    ledger = {"run_id": ctx.run_id, "ledger": rows, "action_groups": chief_input.get("action_groups") or []}
    found = _tools(ctx).check_chief({"ledger": ledger, "chapter3": plain(chapter3)})
    return [
        Problem(rule="CH-TABLES", severity="hard" if finding.get("severity") == "blocking" else "soft", message=finding["problem"] + (f"（建议：{suggestion}）" if (suggestion := finding.get("suggestion")) else ""), where=key)
        for key, finding in found["findings"].items()
    ]


CHIEF_TABLES = [chapter_3_tables]


async def module_judgment(item, ctx):
    author = ctx.conversation(REPORT_CONSULTANT, key="author", item_key=item["group_id"])
    return await ctx.ask("judge-module", item, agent=REPORT_CONSULTANT, conversation=author,
        prompt="prompts/judge-module.md", output_model=models.JudgmentSet, reasoning_effort="medium", static_first=True, context_fields=["materials"], attention_budget_tokens=250000,
    )


async def module_relate(item, ctx):
    item_key = item["group_id"]
    linker = ctx.conversation(REPORT_CONSULTANT, key="relate", item_key=item_key)
    return await ctx.ask("relate-judgments", item, agent=REPORT_CONSULTANT, conversation=linker,
        prompt="prompts/relate-judgments.md", output_model=models.RelationSet, reasoning_effort="medium", needs_history=False, static_first=True,
        shared_fields=["relation_method"], context_fields=["relation_method", "facts"], attention_budget_tokens=250000,
    )


async def module_review(item, ctx):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key="review", item_key=item["group_id"])
    return await ctx.ask("review-judgments", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-judgments.md", output_model=models.ReviewFindings, reasoning_effort="low", static_first=True, context_fields=["facts", "rules", "method"],
        image=TaskImageInput(list_field="photos", path_field="path", media_type_field="media_type"), attention_budget_tokens=200000,
    )


async def cross_review(item, ctx):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key="cross-review", item_key=item["batch_id"])
    return await ctx.ask("review-cross-module", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-cross-module.md", output_model=models.CrossReview, reasoning_effort="low", static_first=True, attention_budget_tokens=280000,
        shared_fields=["map", "relation_method", "rows", "other_rows", "facts"],
        context_fields=["map", "relation_method", "rows", "other_rows", "facts"],
    )


async def _revise(item, ctx, key, item_key):
    author = ctx.conversation(REPORT_CONSULTANT, key=key, item_key=item_key)
    return await ctx.ask("revise-judgments", item, agent=REPORT_CONSULTANT, conversation=author,
        prompt="prompts/revise-judgments.md", output_model=models.JudgmentRevision, reasoning_effort="low", static_first=True, shared_fields=["materials"],
        context_fields=["materials"], attention_budget_tokens=250000,
    )


async def module_settle(item, ctx):
    merged = await _step(ctx, "merge_findings", item=item, review=item["review"])
    revisions = {}
    if merged["revise"]:
        current = merged
        for key, field in (("revise", "revision"), ("revise-again", "second_revision"), ("revise-last", "third_revision")):
            turn = ctx.child(key)
            revisions[field] = await _revise(current["revision_input"], turn, key, item["group_id"])
            if field == "third_revision":
                break
            current = await _step(turn, "recheck_judgments", item=item, **revisions)
            if not current["blocking"]:
                break
    return await _step(ctx, "close_review", item=item, merged=merged, **revisions)


async def row_fix(item, ctx):
    return await _revise(item, ctx, "row-fix", item["group_id"])


async def module_writing(item, ctx):
    item_key = item["group_id"]
    writer = ctx.conversation(REPORT_CONSULTANT, key="writer", item_key=item_key)
    written = list(item["kept_sections"])
    for section in item["sections"]:
        text = await ctx.ask("write-section", section, agent=REPORT_CONSULTANT, conversation=writer,
            prompt="prompts/write-section.md", output_model=models.SectionText, reasoning_effort="low", static_first=True, shared_fields=["pack"], context_fields=["pack"],
            needs_history=True, attention_budget_tokens=200000, step_key=ctx.step_key(f"write-section:{section['submodule_id']}"),
        )
        written.append(plain(text))
    return written


async def section_revise(item, ctx):
    owner = item["owner"]
    writer = ctx.conversation(REPORT_CONSULTANT, key="writer", item_key=owner)
    revision = await ctx.ask("revise-sections", item["revision_input"], agent=REPORT_CONSULTANT, conversation=writer,
        prompt="prompts/revise-sections.md", output_model=models.SectionSet, reasoning_effort="low", needs_history=True, attention_budget_tokens=200000,
    )
    recheck = await _step(ctx, "recheck_edit", item=item, revision=revision)
    check = None
    if recheck["has_check"]:
        check = await joint_review(recheck["check_item"], ctx, "section-revision-check")
    settled = await _step(ctx, "settle_recheck", recheck=recheck, check=check)
    redo = None
    if settled["blocking"]:
        redo = await ctx.child("refix").ask(
            "revise-sections", settled["revision_input"], agent=REPORT_CONSULTANT, conversation=writer,
            prompt="prompts/revise-sections.md", output_model=models.SectionSet, reasoning_effort="low",
            needs_history=True, attention_budget_tokens=200000,
        )
    return await _step(
        ctx, "close_edit", item=item, merged=item, revision=revision, recheck=settled, recheck_revision=redo,
    )


async def chief_actions_batch(item, ctx):
    writer = ctx.conversation(REPORT_CONSULTANT, key="chief-actions", item_key=item["batch_id"])
    return await ctx.ask("chief-chapter-3-actions", item, agent=REPORT_CONSULTANT, conversation=writer,
        prompt="prompts/chief-chapter-3-actions.md", output_model=models.ChiefActionBatch, reasoning_effort="low", static_first=True, attention_budget_tokens=200000,
        shared_fields=["assignment", "skill", "map", "rows"], context_fields=["assignment", "skill", "map", "rows"],
    )


async def chief_fix_one(item, ctx, item_key=None):
    fixer = ctx.conversation(REPORT_CONSULTANT, key="chief-fix", item_key=item_key or item["fix_id"])
    return await ctx.ask("revise-chief-facts", item, agent=REPORT_CONSULTANT, conversation=fixer,
        prompt="prompts/revise-chief-facts.md", output_model=models.ChiefFix, reasoning_effort="low", attention_budget_tokens=200000,
    )


async def _fix(ctx, check, chapter1, chapter3, prefix="", *, reuse=False):
    plan = await _step(ctx, "plan_chief_fix", fact_check=check, chapter1=chapter1, chapter3=chapter3, prefix=prefix)
    if plan["sharded"]:
        shards = await ctx.map("chief-fix-shards", plan["fix_items"], chief_fix_one, key="fix_id", concurrency=4, on_error="fail")
        return shards.results, True
    key = "chief" if reuse else f"{prefix}chief"
    return await chief_fix_one(plan["single"], ctx, key), False


async def _chapter_3(final, chief, ctx):
    inputs = final["chief_input"]
    plan = _tools(ctx).plan_chief_chapter_3(inputs)
    if not plan["sharded"]:
        checked = await ctx.ask("chief-chapter-3", inputs, agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-3.md", output_model=models.ChiefChapter3, reasoning_effort="low", context_fields=["assignment", "skill", "map"], attention_budget_tokens=200000,
            rules=CHIEF_TABLES, fix_rounds=1, fix_prompt="prompts/chief-chapter-3--fix.md", keep_draft=False,
        )
        return plain(checked.value)
    parts = await ctx.parallel(
        overview=ctx.ask("chief-chapter-3-overview", plan["overview_input"], agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-3-overview.md", output_model=models.ChiefChapter3Overview, reasoning_effort="low",
            context_fields=["assignment", "skill", "map"], attention_budget_tokens=200000,
        ),
        actions=ctx.map("chapter-3-actions", plan["action_batches"], chief_actions_batch, key="batch_id", concurrency=4, lead_seconds=15, on_error="fail"),
    )
    chapter = await _step(ctx, "assemble_chief_chapter_3", ledger=final, overview=parts.overview, batches=parts.actions.results)
    check = await _step(ctx, "check_chief", ledger=final, chapter3=chapter)
    if check["blocking"]:
        fixes, _ = await _fix(ctx, check, {}, chapter, "T3-")
        chapter = await _step(ctx, "apply_chief_chapter_3_fix", chapter3=chapter, fixes=fixes)
    return chapter


async def chief_draft(final, ctx):
    chief = ctx.conversation(REPORT_CONSULTANT, key="writer", item_key="chief")
    kept = final["kept"]
    chapter3 = kept["chapter3"] or await _chapter_3(final, chief, ctx.child("chapter-3"))
    if kept["chapter1"]:
        chapter1 = kept["chapter1"]
    elif kept["chapter3"]:
        chapter1 = await ctx.ask("chief-chapter-1-alone", final["chief_input"], agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-1-alone.md", output_model=models.ChiefChapter1, reasoning_effort="low",
            context_fields=["assignment", "skill", "map"], attention_budget_tokens=200000,
        )
    else:
        followup = await _step(ctx, "chief_chapter_1_followup", ledger=final, chapter3=chapter3, note="依据同上：上文的总编资料、输入和你提交的第三章")
        chapter1 = await ctx.ask("chief-chapter-1", followup, agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-1.md", output_model=models.ChiefChapter1, reasoning_effort="low", needs_history=True, attention_budget_tokens=200000,
        )
    return {"chapter1": plain(chapter1), "chapter3": chapter3}


async def joint_review(item, ctx, key="joint-review"):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key=key, item_key=item["review_id"])
    return await ctx.ask("review-joint", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-joint.md", output_model=models.GroundedFindings, reasoning_effort="low", static_first=True, context_fields=["facts"], attention_budget_tokens=300000,
    )


async def chief_recheck_one(item, ctx):
    return await joint_review(item, ctx, "chief-revision-check")


async def joint_draft(final, ctx):
    drafts = await ctx.parallel(
        writing=ctx.map("write-modules", final["writing_items"], module_writing, key="group_id", concurrency=16, on_error="fail"),
        chief=chief_draft(final, ctx),
    )
    check = await _step(ctx, "check_chief", ledger=final, **drafts.chief)
    plan = await _step(ctx, "plan_joint_review", ledger=final, written=drafts.writing.results, **drafts.chief)
    reviews = await ctx.map("review", plan["review_items"], joint_review, key="review_id", concurrency=16, on_error="fail")
    return await _step(ctx, "apply_joint_review", items=plan["review_items"], results=reviews.results, ledger=final, check1=check, **drafts.chief)


async def chief_finish(final, context, checked, ctx):
    chief = ctx.conversation(REPORT_CONSULTANT, key="writer", item_key="chief")
    one, three, check = checked["chapter1"], checked["chapter3"], checked["fact_check"]
    fixes, sharded = None, False
    if checked["fact_blocking"]:
        fixes, sharded = await _fix(ctx, check, one, three)
    draft = await _step(ctx, "apply_chief_fix", ledger=final, chapter1=one, chapter3=three, fixes=fixes, fact_check=check)
    if draft["has_check"]:
        if draft["sharded_check"]:
            checks = (await ctx.map("chief-recheck-shards", draft["check_items"], chief_recheck_one, key="review_id", concurrency=6, on_error="fail")).results
        else:
            checks = await chief_recheck_one(draft["check_item"], ctx)
        recheck = await _step(ctx, "settle_chief_recheck", ledger=final, fact_check=check, draft=draft, checks=checks)
        if recheck["blocking"]:
            redo = ctx.child("refix")
            one, three = draft["chapter1"], draft["chapter3"]
            fixes, _ = await _fix(redo, recheck["fact_check"], one, three, "R-", reuse=not sharded)
            draft = await _step(redo, "apply_chief_fix", ledger=final, chapter1=one, chapter3=three, fixes=fixes, earlier=draft)
    chapter4 = None
    if context["has_special_topic"]:
        chapter4 = final["kept"]["chapter4"] or await ctx.ask("chief-chapter-4", context["special_topic_input"], agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-4.md", output_model=models.TopicAnalysis, reasoning_effort="low", needs_history=True,
        )
    chapters = {key: draft[key] for key in ("chapter1", "chapter3", "texts", "declined")}
    return {**chapters, "chapter4": plain(chapter4), "fact_check": check}


async def rows_finish(edits, fixed, ctx):
    revisions = await ctx.map("revise-sections", fixed["section_revise_items"], section_revise, key="owner", concurrency=16, on_error="fail")
    return await _step(ctx, "merge_section_fixes", edits=edits, fixes=revisions.results)


async def report_ledger(state, revision, ctx: RunContext) -> ReportOutput:
    if state["run_id"] != ctx.run_id:
        raise ValueError("The ledger state must belong to the current run")
    context = await _step(ctx, "prepare_context", state=state, revision=revision)
    judgments = await ctx.map("judge-modules", context["judge_items"], module_judgment, key="group_id", concurrency=14, on_error="fail")
    built = await _step(ctx, "build_ledger", context=context, judgments=judgments.results)
    plan = await _step(ctx, "plan_relate", context=context, ledger=built, own_items=built["relate_items"])
    relations = await ctx.map("relate-groups", plan["relate_items"], module_relate, key="group_id", concurrency=14, on_error="fail")
    ledger = await _step(ctx, "apply_relations", context=context, ledger=built, own=relations.results)
    plan = await _step(ctx, "plan_review", context=context, ledger=ledger)
    lenses = await ctx.parallel(
        modules=ctx.map("review-modules", plan["review_items"], module_review, key="group_id", concurrency=14, on_error="fail"),
        cross=ctx.map("review-cross", plan["cross_items"], cross_review, key="batch_id", concurrency=16, lead_seconds=15, on_error="fail"),
    )
    gathered = await _step(ctx, "gather_reviews", plan=plan, ledger=ledger, module_reviews=lenses.modules.results, cross_reviews=lenses.cross.results)
    reviews = await ctx.map("settle-modules", gathered["settle_items"], module_settle, key="group_id", concurrency=14, on_error="fail")
    settled = await _step(ctx, "finalize_ledger", context=context, ledger=ledger, reviews=reviews.results)
    final = await _step(ctx, "apply_story", ledger=settled)
    drafts = await joint_draft(final, ctx)
    edits, chief = drafts["writing"], drafts["chief"]
    fixes = await ctx.map("fix-rows", chief["row_fix_items"], row_fix, key="group_id", concurrency=12, on_error="fail")
    fixed = await _step(ctx, "apply_row_fixes", ledger=final, fixes=fixes.results, edits=edits, checked=chief)
    finished = await ctx.parallel(chief=chief_finish(final, context, fixed["chief"], ctx), rows=rows_finish(edits, fixed, ctx))
    result = await _step(ctx, "compose_report", state=state, ledger=fixed["ledger"], chief=finished.chief, edits=finished.rows["edits"], reviews=reviews.results)
    return ReportOutput.model_validate(result)
