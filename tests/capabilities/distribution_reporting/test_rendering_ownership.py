"""Characterization for Capability-owned deterministic report rendering."""

import io
import json
import subprocess
import sys
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from docx import Document

RENDERING_ROOT = "manyselves.capabilities.distribution_reporting.runtime.rendering"
MODULES = {
    "contracts": f"{RENDERING_ROOT}.contracts",
    "handoff": f"{RENDERING_ROOT}.handoff_docx",
    "pds": f"{RENDERING_ROOT}.pds_docx_renderer",
    "source_index": f"{RENDERING_ROOT}.source_index_docx_renderer",
    "v2": f"{RENDERING_ROOT}.v2_docx_renderer",
}
OLD_MODULES = {
    "contracts": "manyselves.core.reporting.rendering.contracts",
    "handoff": "manyselves.core.reporting.rendering.handoff_docx",
    "pds": "manyselves.core.reporting.rendering.pds_docx_renderer",
    "source_index": "manyselves.core.reporting.rendering.source_index_docx_renderer",
    "v2": "manyselves.core.reporting.rendering.v2_docx_renderer",
}


def test_rendering_modules_import_without_core_reporting() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "\n".join(
                (
                    "import json",
                    "import sys",
                    *(
                        f"import {module_name} as {alias}"
                        for alias, module_name in MODULES.items()
                    ),
                    "print(json.dumps({",
                    "    'modules': sorted((",
                    *(f"        {alias}.__name__," for alias in MODULES),
                    "    )),",
                    "    'core_reporting': sorted(name for name in sys.modules if name.startswith('manyselves.core.reporting')),",
                    "}))",
                )
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert json.loads(completed.stdout) == {
        "modules": sorted(MODULES.values()),
        "core_reporting": [],
    }


def test_rendering_symbols_are_physically_capability_owned() -> None:
    expected_symbols = {
        "contracts": ("RenderRequest", "RenderResult"),
        "handoff": ("HandoffDocxCore", "PackagedV2DocxCore"),
        "pds": ("ApprovedReport", "PdsDocxRenderer"),
        "source_index": ("SourceIndexDocxRenderer",),
        "v2": ("render_report_docx",),
    }
    for alias, module_name in MODULES.items():
        module = import_module(module_name)
        for symbol_name in expected_symbols[alias]:
            assert getattr(module, symbol_name).__module__ == module_name

    for alias in MODULES:
        try:
            old_spec = find_spec(OLD_MODULES[alias])
        except ModuleNotFoundError:
            old_spec = None
        assert old_spec is None


def test_capability_render_report_docx_preserves_minimal_approved_markdown() -> None:
    renderer = import_module(MODULES["v2"])
    assert Path(renderer.TEMPLATE_PATH).is_file()

    filename, data = renderer.render_report_docx(
        report_text="# 配电安全专家咨询报告\n\n## 1. 配电评估概述\n\n关键正文保留。",
        filename="minimal-approved.docx",
    )

    document = Document(io.BytesIO(data))
    visible_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert filename == "minimal-approved.docx"
    assert "1. 配电评估概述" in visible_text
    assert "关键正文保留。" in visible_text


def test_v2_renderer_rejects_report_model_prose_synthesis() -> None:
    import pytest

    renderer = import_module(MODULES["v2"])
    with pytest.raises(ValueError, match="disabled"):
        renderer.render_report_docx(
            report_text="# 报告",
            report_model={"sections": {}},
        )


def test_set_paragraph_outline_level_idempotent() -> None:
    """Calling set_paragraph_outline_level twice must update the element, not duplicate it."""
    from docx.oxml.ns import qn as _qn

    renderer = import_module(MODULES["v2"])
    doc = Document()
    para = doc.add_paragraph()
    renderer.set_paragraph_outline_level(para, 1)
    renderer.set_paragraph_outline_level(para, 2)

    ppr = para._p.pPr
    found = ppr.findall(_qn("w:outlineLvl"))
    assert len(found) == 1
    assert found[0].get(_qn("w:val")) == "2"


def test_render_contracts_serialization_schema_is_typed() -> None:
    """model_json_schema(mode='serialization') keeps per-field types intact."""
    contracts_mod = import_module(MODULES["contracts"])

    req_schema = contracts_mod.RenderRequest.model_json_schema(mode="serialization")
    res_schema = contracts_mod.RenderResult.model_json_schema(mode="serialization")

    # Non-path fields keep their native types
    assert req_schema["properties"]["run_id"]["type"] == "string"
    assert res_schema["properties"]["run_id"]["type"] == "string"
    assert "enum" in res_schema["properties"]["status"]
    assert res_schema["properties"]["protected_prose_verified"]["type"] == "boolean"
    vw = res_schema["properties"]["validation_warnings"]
    assert vw["type"] == "array"
    assert vw.get("items", {}).get("type") == "string"

    # Every path property has anyOf exactly [{"type":"string"},{"type":"null"}].
    # The serializer return type str | None propagates into the serialization
    # schema for all path fields, including required ones.
    for schema, extra in ((req_schema, "template_ref"), (res_schema, "render_log_ref")):
        for name in ("source_markdown_ref", "source_snapshot_ref", "output_ref", extra):
            variants = schema["properties"][name]["anyOf"]
            assert sorted(variants, key=lambda item: item["type"]) == [{"type": "null"}, {"type": "string"}], name


def test_render_contracts_required_paths_reject_none() -> None:
    """Required path fields reject None at validation time despite the serializer accepting it."""
    import pytest
    from pydantic import ValidationError

    contracts_mod = import_module(MODULES["contracts"])

    _base = {
        "run_id": "r",
        "source_markdown_ref": Path("a.md"),
        "template_ref": Path("t.docx"),
        "output_ref": Path("o.docx"),
    }
    for field in ("source_markdown_ref", "template_ref", "output_ref"):
        with pytest.raises(ValidationError) as exc_info:
            contracts_mod.RenderRequest(**{**_base, field: None})
        assert any(e["loc"] == (field,) for e in exc_info.value.errors()), field

    with pytest.raises(ValidationError) as exc_info:
        contracts_mod.RenderResult(status="completed", run_id="r", source_markdown_ref=None)
    assert any(e["loc"] == ("source_markdown_ref",) for e in exc_info.value.errors())


def test_render_contracts_json_serialization() -> None:
    """Path fields normalise to forward slashes in JSON; Python mode preserves Path objects."""
    contracts_mod = import_module(MODULES["contracts"])

    req = contracts_mod.RenderRequest(
        run_id="run-01",
        source_markdown_ref=Path("Work/runs/run-01/report.md"),
        template_ref=Path("templates/report.docx"),
        output_ref=Path("Work/runs/run-01/output.docx"),
    )

    # Python mode preserves Path objects
    py_data = req.model_dump()
    assert isinstance(py_data["source_markdown_ref"], Path)
    assert isinstance(py_data["template_ref"], Path)
    assert isinstance(py_data["output_ref"], Path)

    # JSON mode normalises to forward slashes
    json_data = json.loads(req.model_dump_json())
    assert json_data["run_id"] == "run-01"
    assert "/" in json_data["source_markdown_ref"]
    assert "\\" not in json_data["source_markdown_ref"]

    # RenderResult: primitives stay typed; nullable paths round-trip as null
    res = contracts_mod.RenderResult(
        status="completed",
        run_id="run-01",
        source_markdown_ref=Path("Work/runs/run-01/report.md"),
        output_ref=None,
        render_log_ref=None,
    )
    res_json = json.loads(res.model_dump_json())
    assert res_json["run_id"] == "run-01"
    assert res_json["status"] == "completed"
    assert res_json["protected_prose_verified"] is False
    assert res_json["validation_warnings"] == []
    assert res_json["output_ref"] is None
    assert res_json["render_log_ref"] is None
