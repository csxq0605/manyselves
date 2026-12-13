"""Shared fixtures for the report capability tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.capabilities.distribution_reporting.runtime.models.agentic import (
    TemplateSkillBoundaryManifest,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    EvidenceItem,
    ReportRequest,
)
from manyselves.capabilities.distribution_reporting.runtime.storage import ReportingStore
from manyselves.capabilities.distribution_reporting.runtime.template_skills import skill_order


def write_role_skill_fixture(workspace: Path) -> None:
    """Publish one fact-free Skill for every declared role, as a project would."""

    root = workspace / "Inputs/report-template-role-skills"
    boundary = TemplateSkillBoundaryManifest(
        transferred_categories=[
            "analysis_method",
            "synthesis_method",
            "visual_method",
            "quality_check",
        ],
        excluded_categories=[
            "domain_knowledge",
            "domain_standard_or_threshold",
            "project_fact_or_number",
            "customer_identity",
            "project_finding_or_risk",
            "project_conclusion_or_recommendation",
            "evidence_or_claim_identifier",
        ],
        boundary_statement=(
            "Only reusable reporting methods and fact-free structural examples may be "
            "transferred; every project fact, conclusion, threshold, and evidence identity "
            "must remain scoped to the current run inputs."
        ),
    )
    for skill_id in skill_order():
        path = root / skill_id / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{skill_id}: preserve typed evidence boundaries.\n", encoding="utf-8", newline="\n")
    (root / "boundary.json").write_text(boundary.model_dump_json(), encoding="utf-8")


def write_facts(workspace: Path, items: list[EvidenceItem], run_id: str = "facts") -> dict[str, Any]:
    """Write a prepared run whose evidence file holds ``items``."""

    write_role_skill_fixture(workspace)
    store = ReportingStore(workspace)
    refs = {
        "coverage": f"Work/runs/{run_id}/preparation/coverage.json",
        "evidence": f"Work/runs/{run_id}/preparation/evidence.jsonl",
        "manifest": f"Work/runs/{run_id}/preparation/manifest.json",
    }
    for name, ref in refs.items():
        store.write_text(ref, f"{name}-{run_id}\n")
    store.write_text(f"Work/runs/{run_id}/preparation/completion.json", "completion\n")
    (workspace / refs["evidence"]).write_text(
        "\n".join(item.model_dump_json() for item in items) + "\n", encoding="utf-8"
    )
    return {
        "run_id": run_id,
        "resume": False,
        "request": ReportRequest(instruction="完成报告"),
        "preparation_refs": refs,
        "preparation_completion_ref": f"Work/runs/{run_id}/preparation/completion.json",
        "evidence_index_ref": f"Work/runs/{run_id}/preparation/evidence-index.json",
    }


# -- a small project for full-report's preparation ----------------------------------------------

# Synthetic S4-6 workbook: five modules (2.1 配电室环境, 2.2 电气设备, 2.3 运行维护,
# 2.4 检测试验, 2.5 安全管理), two sections with only a placeholder ("/" in 2.1.2 and 2.4.1),
# and three conclusions each carrying an in-cell WPS DISPIMG photo (ID_A, ID_B, ID_C).
FRONT_PROJECT_TABLE = "Inputs/S4-6 评估信息.xlsx"


def write_front_project(workspace: Path) -> None:
    """Copy the pre-built synthetic S4-6 workbook to workspace/FRONT_PROJECT_TABLE.

    ZIP platform metadata (last-modified timestamps, creator strings) and Pillow's
    PNG deflate output both vary by OS and Python version, making any programmatically
    generated workbook's byte hash unreliable across machines.  The checked-in file at
    gates/front-project.xlsx was byte-verified against the original synthetic workbook's
    golden digest and its XML was verified against the original generator's output.
    """
    source = Path(__file__).with_name("gates") / "front-project.xlsx"
    target = workspace / FRONT_PROJECT_TABLE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())



def ledger_binding(workspace, services, *, loop_builder, kept_on_rerun=(), frozen_inputs=(), rerun_input=None):
    """Expose the production ledger as a durable flow for seeded evidence."""
    from dataclasses import replace

    from manyselves.capabilities.distribution_reporting.ledger_workflow import report_ledger
    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.runtime.durable import durable_flow

    @durable_flow("report-ledger")
    async def ledger(data, ctx):
        result = await report_ledger(data["state"], data.get("revision"), ctx)
        ctx.publish("result", result)
        return result

    pack = replace(PACK, entrypoints=[ledger], start=lambda ctx, values: {"state": values},
                   rerun=rerun_input or (lambda ctx, values: ctx.previous), kept_on_rerun=kept_on_rerun, frozen_inputs=frozen_inputs)
    return pack(workspace=workspace, services=services, loop_builder=loop_builder)
