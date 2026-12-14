"""Durable judgment ledger, joint review and report composition."""

from __future__ import annotations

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


@rule("JL-GROUND", text="每条判断行都要过程序核对：所引证据/照片/计算编号存在、测量值出自所引出处、关注行写明后果条件、仅凭汇总行不判现场确认、不照抄说明。阻断问题当场退回一次。")
def judgment_grounded(submitted, item, ctx):
    check = with_run_taxonomy(
        lambda args: _tools(ctx).check_judgment_group(args["run_id"], args["item"], args["submitted"]),
        ctx.workspace,
    )
    found = check({"run_id": ctx.run_id, "item": item, "submitted": plain(submitted)})
    return [Problem(rule="JL-GROUND", severity="hard", message=f["message"], where=f["where"]) for f in found]


async def module_judgment(item, ctx):
    author = ctx.conversation(REPORT_CONSULTANT, key="author", item_key=item["group_id"])
    checked = await ctx.ask("judge-module", item, agent=REPORT_CONSULTANT, conversation=author,
        prompt="prompts/judge-module.md", output_model=models.JudgmentSet, static_first=True, context_fields=["materials"], attention_budget_tokens=250000,
        rules=judgment_grounded, fix_rounds=1, fix_prompt="prompts/judge-module--fix.md", keep_draft=True,
    )
    return checked.value


async def module_relate(item, ctx):
    item_key = item["group_id"]
    linker = ctx.conversation(REPORT_CONSULTANT, key="relate", item_key=item_key)
    return await ctx.ask("relate-judgments", item, agent=REPORT_CONSULTANT, conversation=linker,
        prompt="prompts/relate-judgments.md", output_model=models.RelationSet, needs_history=False, static_first=True,
        shared_fields=["relation_method"], context_fields=["relation_method", "facts"], attention_budget_tokens=250000,
    )


async def module_review(item, ctx):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key="review", item_key=item["group_id"])
    return await ctx.ask("review-judgments", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-judgments.md", output_model=models.ReviewFindings, static_first=True, context_fields=["facts", "rules", "method"],
        image=TaskImageInput(list_field="photos", path_field="path", media_type_field="media_type"), attention_budget_tokens=200000,
    )


async def cross_review(item, ctx):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key="cross-review", item_key=item["batch_id"])
    return await ctx.ask("review-cross-module", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-cross-module.md", output_model=models.CrossReview, static_first=True, attention_budget_tokens=280000,
        shared_fields=["map", "relation_method", "rows", "other_rows", "facts"],
        context_fields=["map", "relation_method", "rows", "other_rows", "facts"],
    )


async def _revise(item, ctx, key, item_key):
    author = ctx.conversation(REPORT_CONSULTANT, key=key, item_key=item_key)
    return await ctx.ask("revise-judgments", item, agent=REPORT_CONSULTANT, conversation=author,
        prompt="prompts/revise-judgments.md", output_model=models.JudgmentRevision, static_first=True, shared_fields=["materials"],
        context_fields=["materials"], attention_budget_tokens=250000,
    )


async def module_settle(item, ctx):
    merged = await _step(ctx, "merge_findings", item=item, review=item["review"])
    revisions = {}
    if merged["revise"]:
        current = merged
        for key, field in (("revise", "revision"), ("revise-again", "second_revision")):
            turn = ctx.child(key)
            revisions[field] = await _revise(current["revision_input"], turn, key, item["group_id"])
            if field == "second_revision":
                break
            current = await _step(turn, "recheck_judgments", item=item, **revisions)
            if not current["blocking"]:
                break
    return await _step(ctx, "close_review", item=item, merged=merged, **revisions)


async def row_fix(item, ctx):
    return await _revise(item, ctx, "row-fix", item["group_id"])


async def module_writing(item, ctx):
    written = list(item["kept_sections"])
    sections = item["sections"]
    if not sections:
        return written

    async def write_one(section):
        writer = ctx.conversation(REPORT_CONSULTANT, key="writer", item_key=section["submodule_id"])
        return await ctx.ask("write-section", section, agent=REPORT_CONSULTANT, conversation=writer,
            prompt="prompts/write-section.md", output_model=models.SectionText, static_first=True, context_fields=["pack"],
            attention_budget_tokens=200000, step_key=ctx.step_key(f"write-section:{section['submodule_id']}"), reasoning_effort="low",
        )

    if len(sections) == 1:
        written.append(plain(await write_one(sections[0])))
        return written

    done = await ctx.parallel(**{f"s_{i}": write_one(section) for i, section in enumerate(sections)})
    for i in range(len(sections)):
        written.append(plain(getattr(done, f"s_{i}")))
    return written


async def section_revise(item, ctx):
    owner = item["owner"]
    writer = ctx.conversation(REPORT_CONSULTANT, key="revise-section", item_key=owner)
    revision = await ctx.ask("revise-sections", item["revision_input"], agent=REPORT_CONSULTANT, conversation=writer,
        prompt="prompts/revise-sections.md", output_model=models.SectionSet, attention_budget_tokens=200000, reasoning_effort="low",
    )
    recheck = await _step(ctx, "recheck_edit", item=item, revision=revision)
    redo = None
    if recheck["blocking"]:
        redo = await ctx.child("refix").ask(
            "revise-sections", {**item["revision_input"], **recheck["revision_input"]}, agent=REPORT_CONSULTANT, conversation=writer,
            prompt="prompts/revise-sections.md", output_model=models.SectionSet, needs_history=True, attention_budget_tokens=200000, reasoning_effort="low",
        )
    return await _step(
        ctx, "close_edit", item=item, merged=item, revision=revision, recheck=recheck, recheck_revision=redo,
    )


async def chief_actions_batch(item, ctx):
    writer = ctx.conversation(REPORT_CONSULTANT, key="chief-actions", item_key=item["batch_id"])
    return await ctx.ask("chief-chapter-3-actions", item, agent=REPORT_CONSULTANT, conversation=writer,
        prompt="prompts/chief-chapter-3-actions.md", output_model=models.ChiefActionBatch, static_first=True, attention_budget_tokens=200000,
        shared_fields=["assignment", "skill"], context_fields=["assignment", "skill"], reasoning_effort="low",
    )


async def chief_fix_one(item, ctx, item_key=None):
    fixer = ctx.conversation(REPORT_CONSULTANT, key="chief-fix", item_key=item_key or item["fix_id"])
    return await ctx.ask("revise-chief-facts", item, agent=REPORT_CONSULTANT, conversation=fixer,
        prompt="prompts/revise-chief-facts.md", output_model=models.ChiefFix, attention_budget_tokens=200000, reasoning_effort="low",
    )


async def _fix(ctx, check, chapter1, chapter3, prefix="", *, reuse=False):
    plan = await _step(ctx, "plan_chief_fix", fact_check=check, chapter1=chapter1, chapter3=chapter3, prefix=prefix)
    if plan["sharded"]:
        shards = await ctx.map("chief-fix-shards", plan["fix_items"], chief_fix_one, key="fix_id", concurrency=4, on_error="fail")
        return shards.results, True
    key = "chief" if reuse else f"{prefix}chief"
    return await chief_fix_one(plan["single"], ctx, key), False


async def _chapter_3(final, ctx):
    chief = ctx.conversation(REPORT_CONSULTANT, key="chief-ch3-overview")
    inputs = final["chief_input"]
    plan = _tools(ctx).plan_chief_chapter_3(inputs)
    batches = plan.get("action_batches") or []
    parts = await ctx.parallel(
        overview=ctx.ask("chief-chapter-3-overview", plan["overview_input"], agent=REPORT_CONSULTANT, conversation=chief,
            prompt="prompts/chief-chapter-3-overview.md", output_model=models.ChiefChapter3Overview,
            context_fields=["assignment", "skill", "map"], attention_budget_tokens=200000, reasoning_effort="low",
        ),
        actions=ctx.map("chapter-3-actions", batches, chief_actions_batch, key="batch_id", concurrency=8, lead_seconds=5, on_error="fail") if batches else {},
    )
    chapter = await _step(ctx, "assemble_chief_chapter_3", ledger=final, overview=parts.overview, batches=parts.actions.results if batches else [])
    check = await _step(ctx, "check_chief", ledger=final, chapter3=chapter)
    if check["blocking"]:
        fixes, _ = await _fix(ctx, check, {}, chapter, "T3-")
        chapter = await _step(ctx, "apply_chief_chapter_3_fix", chapter3=chapter, fixes=fixes)
    return chapter


async def chief_draft(final, ctx):
    kept = final["kept"]

    async def _chapter_1(final, ctx):
        ch1_input = await _step(ctx, "chief_chapter_1_input", ledger=final, chapter3={})
        ch1_writer = ctx.conversation(REPORT_CONSULTANT, key="chief-ch1")
        return await ctx.ask("chief-chapter-1", ch1_input, agent=REPORT_CONSULTANT, conversation=ch1_writer,
            prompt="prompts/chief-chapter-1.md", output_model=models.ChiefChapter1,
            context_fields=["assignment", "skill", "map"], attention_budget_tokens=200000, reasoning_effort="low",
        )

    chapter3 = kept["chapter3"]
    chapter1 = kept["chapter1"]

    if not kept["chapter3"] and not kept["chapter1"]:
        done = await ctx.parallel(chapter3=_chapter_3(final, ctx.child("chapter-3")), chapter1=_chapter_1(final, ctx))
        chapter3 = done.chapter3
        chapter1 = plain(done.chapter1)
    elif not kept["chapter3"]:
        chapter3 = await _chapter_3(final, ctx.child("chapter-3"))
    elif not kept["chapter1"]:
        chapter1 = plain(await _chapter_1(final, ctx))

    return {"chapter1": chapter1, "chapter3": chapter3}


async def joint_review(item, ctx, key="joint-review"):
    reviewer = ctx.conversation(REPORT_CONSULTANT, key=key, item_key=item["review_id"])
    return await ctx.ask("review-joint", item, agent=REPORT_CONSULTANT, conversation=reviewer,
        prompt="prompts/review-joint.md", output_model=models.GroundedFindings, static_first=True, context_fields=["facts"], attention_budget_tokens=300000,
    )


async def joint_draft(final, ctx):
    drafts = await ctx.parallel(
        writing=ctx.map("write-modules", final["writing_items"], module_writing, key="group_id", concurrency=16, on_error="fail"),
        chief=chief_draft(final, ctx),
    )
    check = await _step(ctx, "check_chief", ledger=final, **drafts.chief)
    plan = await _step(ctx, "plan_joint_review", ledger=final, written=drafts.writing.results, **drafts.chief)
    reviews = await ctx.map("review", plan["review_items"], joint_review, key="review_id", concurrency=20, on_error="fail")
    return await _step(ctx, "apply_joint_review", items=plan["review_items"], results=reviews.results, ledger=final, check1=check, **drafts.chief)


async def chief_finish(final, context, checked, ctx):
    one, three, check = checked["chapter1"], checked["chapter3"], checked["fact_check"]
    fixes = None
    if checked["fact_blocking"]:
        fixes, _ = await _fix(ctx, check, one, three)
    draft = await _step(ctx, "apply_chief_fix", ledger=final, chapter1=one, chapter3=three, fixes=fixes, fact_check=check)
    if draft.get("deterministic_blocking"):
        redo = ctx.child("refix")
        fixes, _ = await _fix(redo, {"findings": draft["deterministic_findings"], "blocking": True}, draft["chapter1"], draft["chapter3"], "R-")
        draft = await _step(redo, "apply_chief_fix", ledger=final, chapter1=draft["chapter1"], chapter3=draft["chapter3"], fixes=fixes, earlier=draft)
    chapter4 = None
    if context["has_special_topic"]:
        chapter4_writer = ctx.conversation(REPORT_CONSULTANT, key="chief-ch4")
        chapter4 = final["kept"]["chapter4"] or await ctx.ask("chief-chapter-4", {**context["special_topic_input"], "map": final["chief_input"].get("map", ""), "rows": final["chief_input"].get("rows", [])}, agent=REPORT_CONSULTANT, conversation=chapter4_writer,
            prompt="prompts/chief-chapter-4.md", output_model=models.TopicAnalysis, reasoning_effort="low",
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
    judgments = await ctx.map("judge-modules", context["judge_items"], module_judgment, key="group_id", concurrency=16, on_error="fail")
    built = await _step(ctx, "build_ledger", context=context, judgments=judgments.results)
    relate_plan = await _step(ctx, "plan_relate", context=context, ledger=built, own_items=built["relate_items"])
    mod_review_plan = await _step(ctx, "plan_module_review", context=context, ledger=built)
    rel_and_mod = await ctx.parallel(
        relations=ctx.map("relate-groups", relate_plan["relate_items"], module_relate, key="group_id", concurrency=16, on_error="fail"),
        modules=ctx.map("review-modules", mod_review_plan["review_items"], module_review, key="group_id", concurrency=16, on_error="fail"),
    )
    ledger = await _step(ctx, "apply_relations", context=context, ledger=built, own=rel_and_mod.relations.results)
    cross_plan = await _step(ctx, "plan_cross_review", context=context, ledger=ledger, review_items=mod_review_plan["review_items"])
    cross = await ctx.map("review-cross", cross_plan["cross_items"], cross_review, key="batch_id", concurrency=16, lead_seconds=2, on_error="fail")
    review_plan = {"review_items": mod_review_plan["review_items"], "cross_items": cross_plan["cross_items"]}
    gathered = await _step(ctx, "gather_reviews", plan=review_plan, ledger=ledger, module_reviews=rel_and_mod.modules.results, cross_reviews=cross.results)
    reviews = await ctx.map("settle-modules", gathered["settle_items"], module_settle, key="group_id", concurrency=16, on_error="fail")
    settled = await _step(ctx, "finalize_ledger", context=context, ledger=ledger, reviews=reviews.results)
    final = await _step(ctx, "apply_story", ledger=settled)
    drafts = await joint_draft(final, ctx)
    edits, chief = drafts["writing"], drafts["chief"]
    fixes = await ctx.map("fix-rows", chief["row_fix_items"], row_fix, key="group_id", concurrency=16, on_error="fail")
    fixed = await _step(ctx, "apply_row_fixes", ledger=final, fixes=fixes.results, edits=edits, checked=chief)
    finished = await ctx.parallel(chief=chief_finish(final, context, fixed["chief"], ctx), rows=rows_finish(edits, fixed, ctx))
    result = await _step(ctx, "compose_report", state=state, ledger=fixed["ledger"], chief=finished.chief, edits=finished.rows["edits"], reviews=reviews.results)
    return ReportOutput.model_validate(result)
