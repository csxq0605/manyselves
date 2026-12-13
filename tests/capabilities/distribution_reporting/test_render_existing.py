"""Focused characterization for the file-defined render-existing entrypoint."""

import io
import json
from pathlib import Path
from uuid import UUID

import pytest
from docx import Document

from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.capabilities.distribution_reporting.runtime.rendering.handoff_docx import (
    PackagedV2DocxCore,
)
from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import DefinitionKind
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView


def test_render_existing_is_declared_as_an_entrypoint_of_the_pack() -> None:
    capability, registry = PACK.load()

    assert "render-existing" in capability.entrypoints
    workflow = registry.require(DefinitionKind.WORKFLOW, "render-existing")
    assert workflow.id == "render-existing"


@pytest.mark.asyncio
async def test_render_existing_starts_through_the_durable_binding(
    tmp_path: Path,
) -> None:
    source = tmp_path / "Inputs" / "approved.md"
    source.parent.mkdir(parents=True)
    source.write_text("# Approved\n\nExisting approved prose.\n", encoding="utf-8")

    binding = PACK(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=MessageBus(),
            active_provider=None,
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
    )
    started = await binding.start(
        UUID("50000000-0000-4000-8000-000000000001"),
        "render-existing",
        {
            "operation": "render_existing",
            "instruction": "Render the approved Markdown as DOCX.",
            "source_markdown_ref": "Inputs/approved.md",
            "output_filename": "approved.docx",
        },
    )

    run_id = started["run_id"]
    run_root = tmp_path / "Work" / "runs" / run_id
    event_path = run_root / "workflow-events.jsonl"
    expected_files = (
        "input-snapshot.json",
        "start-input.json",
        "runtime-state.json",
        "render-request.json",
        "template-provenance.json",
        "render-log.json",
        "render-result.json",
        "templates/report_template.docx",
    )
    assert all((run_root / relative).is_file() for relative in expected_files)
    assert binding.get_run(run_id)["run"]["status"] == "completed"
    outputs = binding.get_outputs(run_id)["outputs"]
    assert outputs[0]["id"] == "result"
    assert outputs[0]["value"]["output_ref"] == "Outputs/Reports/approved.docx"
    assert outputs[1] == {
        "id": "Outputs/Reports/approved.docx",
        "kind": "artifact",
        "path": "Outputs/Reports/approved.docx",
        "exists": True,
        "size": (tmp_path / "Outputs/Reports/approved.docx").stat().st_size,
    }
    render_request = json.loads(
        (run_root / "render-request.json").read_text(encoding="utf-8")
    )
    assert render_request["source_snapshot_ref"] == (
        f"Work/runs/{run_id}/frozen-project/Inputs/approved.md"
    )
    provenance = json.loads(
        (run_root / "template-provenance.json").read_text(encoding="utf-8")
    )
    assert provenance["source"] == "packaged"
    assert provenance["selected_path"] == (
        "manyselves/templates/reporting/report_template.docx"
    )
    assert provenance["snapshot_path"] == "Work/runs/" + run_id + "/templates/report_template.docx"
    events = [
        json.loads(line)
        for line in event_path.read_text(encoding="utf-8").splitlines()
    ]
    assert events[0]["kind"] == "workflow.started"
    prepare_started = next(
        index
        for index, event in enumerate(events)
        if event["kind"] == "step.started"
        and event["action_id"] == "prepare-render-existing"
    )
    completed = next(
        index for index, event in enumerate(events) if event["kind"] == "workflow.completed"
    )
    assert prepare_started < completed


@pytest.mark.asyncio
async def test_render_existing_publishes_openable_docx_with_content_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "Inputs" / "approved.md"
    source.parent.mkdir(parents=True)
    source.write_text("# Approved\n\nThis approved paragraph must survive.\n", encoding="utf-8")

    def render_without_approved_prose(
        self,
        report_text: str,
        *,
        filename: str | None = None,
        report_model=None,
    ) -> tuple[str, bytes]:
        del self, report_text, report_model
        document = Document()
        buffer = io.BytesIO()
        document.save(buffer)
        return filename or "report.docx", buffer.getvalue()

    monkeypatch.setattr(
        PackagedV2DocxCore,
        "render_approved_prose",
        render_without_approved_prose,
    )
    binding = PACK(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=MessageBus(),
            active_provider=None,
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
    )

    started = await binding.start(
        UUID("50000000-0000-4000-8000-000000000012"),
        "render-existing",
        {
            "operation": "render_existing",
            "instruction": "Render even when content verification warns.",
            "source_markdown_ref": "Inputs/approved.md",
            "output_filename": "warning.docx",
        },
    )

    run_id = started["run_id"]
    result = json.loads(
        (tmp_path / f"Work/runs/{run_id}/render-result.json").read_text(encoding="utf-8")
    )
    assert binding.get_run(run_id)["run"]["status"] == "completed"
    assert (tmp_path / "Outputs/Reports/warning.docx").is_file()
    assert result["protected_prose_verified"] is False
    assert result["validation_warnings"]
    assert "omitted approved Markdown content" in result["validation_warnings"][0]


def _render_binding(tmp_path: Path):
    return PACK(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=MessageBus(),
            active_provider=None,
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
    )

@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "failed", "completed"])
async def test_render_resume_uses_persisted_input_and_skips_completed(tmp_path, status):
    from manyselves.kernel.durable import RunState, RunStatus

    binding = _render_binding(tmp_path)
    run_id = "render-existing-restart"
    source = tmp_path / "Inputs/approved.md"
    source.parent.mkdir()
    source.write_text("# Approved", encoding="utf-8")
    values = {"source_markdown_ref": "Inputs/approved.md", "output_filename": "approved.docx"}
    state = RunState.initial(run_id, "render-existing", values)
    binding.state_store.save(state.model_copy(update={"status": RunStatus(status)}))

    restarted = _render_binding(tmp_path)
    accepted = await restarted.resume(UUID(int=9), run_id)
    await restarted.close()
    assert accepted == {"run_id": run_id, "task_id": None}
    saved = restarted.state_store.load(run_id)
    assert saved.status is RunStatus.COMPLETED, saved.error
    assert saved.input_values == values
    assert (tmp_path / "Outputs/Reports/approved.docx").exists() == (status != "completed")
