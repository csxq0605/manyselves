"""Shared fixtures for the report capability tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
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


# -- full-report's front half, as the pack's binding runs it ------------------------------------------


def front_half_workflow(workflow_id: str) -> tuple[Any, Any, Any]:
    """One of the front half's workflows (preparation, readiness, photo reading) as the pack compiles it:
    the registry, its plan and the contracts."""

    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.kernel.contracts import build_contract_catalog
    from manyselves.kernel.definitions import DefinitionKind
    from manyselves.kernel.executors import build_builtin_executor_registry
    from manyselves.kernel.workflow import WorkflowCompiler

    _capability, registry = PACK.load()
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(
        registry.require(DefinitionKind.WORKFLOW, workflow_id), registry
    )
    return registry, plan, build_contract_catalog(registry)


def front_half_tools(
    registry: Any,
    plan: Any,
    contracts: Any,
    workspace: Path,
    *,
    replace: Mapping[str, Callable[[Any], Any]] | None = None,
) -> dict[str, Any]:
    """The Tool adapters of every program step the plan and its children reach, with the pack's
    implementations (``replace`` stands in for some of them)."""

    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.kernel.definitions import DefinitionKind
    from manyselves.packkit.bridge import PackCapabilitySource, implementations
    from manyselves.runtime.tool_adapter import CapabilityToolAdapterFactory

    found = {**implementations(PackCapabilitySource(PACK), workspace), **dict(replace or {})}
    factory = CapabilityToolAdapterFactory("distribution-reporting", found, contracts)
    tool_ids = set(plan.tool_ids)
    for child in plan.subworkflow_plans.values():
        tool_ids |= set(child.tool_ids)
    return {tool_id: factory.build(registry.require(DefinitionKind.TOOL, tool_id)) for tool_id in tool_ids}


@contextmanager
def front_half_frame(run_id: str, workspace: Path) -> Iterator[None]:
    """The Run a program step serves, as the pack's binding sets it around an execution."""

    from manyselves.packkit.context import RunFrame, run_frame

    with run_frame(RunFrame(run_id, Path(workspace), version=lambda: 1)):
        yield


# -- report-ledger run directly, on the pack's binding ------------------------------------------------


def ledger_binding(workspace: Path, services: Any, **options: Any) -> Any:
    """report-ledger as the ledger tests start it: its state given (``{"state": values}``), not prepared.

    The binding is the pack's (the ledger's item flows are written in Python since D3), with its Tools
    and the run context the pack's own binding sets around every execution; ``options`` go to the
    generic binding (``loop_builder``, ``kept_on_rerun``, ``rerun_input``, ...).
    """

    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.packkit.bridge import PackCapabilitySource, implementations
    from manyselves.packkit.context import RunFrame, run_frame
    from manyselves.runtime.generic_binding import GenericCapabilityRuntimeBinding

    workspace = Path(workspace).resolve()
    source = PackCapabilitySource(PACK)
    assert PACK.run_context is not None
    legacy_context = PACK.run_context(workspace)
    holder: dict[str, Any] = {}

    @contextmanager
    def frame(run_id: str) -> Iterator[None]:
        binding = holder["binding"]
        with run_frame(RunFrame(run_id, workspace, version=lambda: binding.current_version(run_id))):
            with legacy_context(run_id):
                yield

    options.setdefault("start_input", lambda run_id, workflow_id, values: {"state": values})
    binding = GenericCapabilityRuntimeBinding(
        capability_source=source,
        workspace=workspace,
        services=services,
        tool_implementations=implementations(source, workspace, services),
        run_context=frame,
        **options,
    )
    holder["binding"] = binding
    # report-ledger is reached from full-report; the tests run it directly.
    binding.entrypoints = (*binding.entrypoints, "report-ledger")
    return binding


def change_task_objective(monkeypatch: Any, task_id: str, addition: str) -> None:
    """Change one task as an edited definition would, where the pack's binding reads its definitions.

    The pack keeps its compiled registry between loads, so the change is made once.
    """

    from manyselves.kernel.definitions import DefinitionKind
    from manyselves.packkit.bridge import PackCapabilitySource

    load = PackCapabilitySource.load

    def changed(self: Any) -> Any:
        capability, registry = load(self)
        tasks = registry._definitions[DefinitionKind.TASK]
        task = tasks[task_id]
        if not task.objective.endswith(addition):
            tasks[task_id] = task.model_copy(update={"objective": task.objective + addition})
        return capability, registry

    monkeypatch.setattr(PackCapabilitySource, "load", changed)


def ran_earlier_code(workspace: Path, run_id: str, step_id: str) -> None:
    """Record that the Run executed an earlier version of one program step's code.

    A pack's step is known by the code of its module and what that imports; patching a function in a test
    does not change it, so the change is made where the Run recorded the code it executed.
    """

    import json

    step_code = Path(workspace) / "Work/runs" / run_id / "step-code.json"
    saved = json.loads(step_code.read_text(encoding="utf-8"))
    assert step_id in saved["tools"], sorted(saved["tools"])
    saved["tools"][step_id] = "earlier"
    step_code.write_text(json.dumps(saved), encoding="utf-8")
