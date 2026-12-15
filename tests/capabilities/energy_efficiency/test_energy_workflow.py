"""energy-candidates runs on the generic Runtime with a scripted drafter; the diagnosis's tests start from it."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
import pytest
import yaml

from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.store import SiteData
from manyselves.capabilities.energy_efficiency.pack import PACK
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from tests.capabilities.energy_efficiency.synthetic import add_extra_light, write_site
from tests.runtime.scripted_loop import ScriptedLoop


async def test_diagnosis_reasoning_and_fix_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, Mock

    from manyselves.capabilities.energy_efficiency import workflows as flow

    monkeypatch.setattr(flow, "diagnosis_site", lambda *_: None)
    ctx = Mock(ask=AsyncMock(return_value=Mock(fix_error=None, value={})), step=AsyncMock(), journal=lambda: [])
    await flow.investigate(Mock(key="Q1"), ctx)
    await flow.review({"key": "ask-review-global"}, ctx)
    await flow.fix({"key": "FIX"}, ctx)
    assert [call.kwargs["reasoning_effort"] for call in ctx.ask.await_args_list] == ["low", "low", "none"]
    assert not {"tools", "tool_budget"}.intersection(ctx.ask.await_args.kwargs)


def _site(folder: Path) -> Path:
    """The made-up site, with the workshop lights at 12 kW instead of 6 kW on three working days from 09:00 to 17:00."""

    return add_extra_light(write_site(folder, prechecks=False))


def _input_of(content: str) -> dict[str, Any]:
    match = re.search(r"<input contract=\"[^\"]+\">\n(.*?)\n</input>", content, re.S)
    assert match is not None
    return json.loads(match.group(1))


def _task(content: str) -> str | None:
    match = re.search(r'<task id="([^"]+)">', content)
    return match.group(1) if match else None


BAD_OBJECT = {"meters": ["AC1"], "attribute": "机型", "value": "GA37", "ref": "Q9", "quote": "空压机为 GA37"}


def _draft(brief: dict[str, Any]) -> dict[str, Any]:
    assert brief["key"] == "CALIBER"
    return {
        "assumptions": [
            {
                "topic": "AC1 的计量范围",
                "inference": "AC1 可能只量空压机，不带别的设备",
                "reasoning": "停产时功率稳定，不随机台起落；也可能只是别的负载同样不停。",
                "basis_fact_ids": ["AC1-COVER"],
                "meter_ids": ["AC1"],
                "affects": "停产时空压机的电量",
                "how_to_confirm": "看配电柜回路标签",
            }
        ],
        # An attribute on a survey row the made-up site does not have: sent back once, handed back unchanged, refused.
        "objects": [BAD_OBJECT],
    }


class Analyst:
    """Answers the caliber drafter's briefs as a person might, and remembers what it was asked."""

    def __init__(self) -> None:
        self.seen: dict[str, list[dict[str, Any]]] = {}

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task is None:
            return ("say", "还在看")
        value = _input_of(message.content)
        self.seen.setdefault(task, []).append(value)
        if task == "draft-assumptions":
            return ("submit", [_draft(value)])
        if task == "draft-assumptions--fix":
            return ("submit", [{"objects": [{"place": int(problem["where"].split()[1]), "entry": BAD_OBJECT} for problem in value["problems"] if problem["where"].startswith("object ")]}])
        raise AssertionError(f"no answer for {task}")


def _binding(workspace: Path, bus: MessageBus, script: Any, *, knowledge_root: Path | None = None):
    return PACK(
        workspace=workspace,
        services=RuntimeServicesView(
            workspace=workspace,
            bus=bus,
            active_provider=object(),
            agent_defaults=AgentDefaults(),
            global_knowledge_root=knowledge_root,
        ),
        loop_builder=lambda **kwargs: ScriptedLoop(bus, script, kwargs),
    )


def _values(binding: Any, run_id: str) -> dict[str, Any]:
    outputs = binding.get_outputs(run_id)["outputs"]
    return {item["id"]: item["value"] for item in outputs if item["kind"] == "value"}


def test_definitions_are_neutral() -> None:
    capability, registry = PACK.load()
    assert capability.runtime == "manyselves.capabilities.energy_efficiency.pack:PACK"
    assert PACK.journal_tools
    serialized = "\n".join(item.model_dump_json() for item in registry.all()).casefold()
    # The energy pack has a ledger of its own (domain/ledger.py, the site's axes); distribution's are its judgment_ledger and ledger_* ids.
    for term in ("distribution", "chief", "module-2.", "judgment_ledger", "ledger_", "photo"):
        assert term not in serialized


@pytest.mark.asyncio
async def test_candidates_writes_the_run_record_on_a_made_up_site(tmp_path: Path) -> None:
    _site(tmp_path / "data/site")
    bus = MessageBus()
    analyst = Analyst()
    binding = _binding(tmp_path, bus, analyst)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(UUID("60000000-0000-4000-8000-000000000001"), "energy-candidates", {"input_dir": "data/site"})
        run_id = accepted["run_id"]
        run = binding.get_run(run_id)
        record = _values(binding, run_id)["record"]
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    assert run["run"]["status"] == "completed", run["run"]
    # Only the drafter is asked: the run ends at the lenses.
    assert sorted(analyst.seen) == ["draft-assumptions", "draft-assumptions--fix"]
    assert record["counts"] == {"meters": 3, "differences": record["counts"]["differences"], "differences_large": record["counts"]["differences_large"],
                                "assumptions_drafted": 1, "drafting_failed": False}
    assert record["counts"]["differences"] > record["counts"]["differences_large"] > 0
    data = tmp_path / "Work/runs" / run_id / "energy"
    assert record["output_artifacts"] == [{"path": f"Work/runs/{run_id}/energy/{name}"} for name in ("运行记录.xlsx", "分析偏好.xlsx")]
    assert not any((data / name).exists() for name in ("register.json", "选择表.xlsx", "证据卡.html"))
    book = openpyxl.load_workbook(data / "运行记录.xlsx", read_only=True)
    assert book.sheetnames[:6] == ["程序差额", "覆盖", "特征档案", "饱和", "对象属性", "待标定门槛"] and "对象" in book.sheetnames
    rows = list(book["程序差额"].iter_rows(values_only=True))
    differences = {row[0]: dict(zip(rows[1], row, strict=True)) for row in rows[2:]}
    # The compressor's stop is over the locating line P36; the moulding machine's lunch hour is not, and is listed all the same.
    assert differences["L1-AC1-stop"]["够大"] == "是"
    assert not differences["L1-IM1-between"]["够大"] and differences["L1-IM1-between"]["默认参照下超出 kWh"] == 70
    # The drafter's attribute on a survey row that does not exist was sent back once, came back unchanged and was
    # refused: kept out of the facts, listed with its reason in the run record.
    assert [problem["where"] for request in analyst.seen["draft-assumptions--fix"] for problem in request["problems"]] == ["object 1"]
    assert {problem["rule"] for request in analyst.seen["draft-assumptions--fix"] for problem in request["problems"]} == {"CA-SOURCE"}
    assert json.loads((data / "assumptions.json").read_text(encoding="utf-8"))["objects"] == []
    assert any(row[0] == "不收" and row[5] == "Q9" and row[7] for row in book["对象属性"].iter_rows(min_row=2, values_only=True))
    # The preferences only the card track read are gone from the book a person fills in.
    preferences = openpyxl.load_workbook(data / "分析偏好.xlsx", read_only=True).worksheets[0]
    assert not {row[0] for row in preferences.iter_rows(min_row=2, values_only=True)} & {"P33", "P34", "P50", "P54"}


@pytest.mark.asyncio
async def test_a_folder_without_manifest_is_read_with_a_drafted_one(tmp_path: Path) -> None:
    folder = _site(tmp_path / "data/site")
    written = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
    (folder / "manifest.yaml").unlink()
    wrong = json.loads(json.dumps(written))
    # The first draft takes the moulding machine's readings for interval energy.
    moulding = next(meter for meter in wrong["meters"] if meter["id"] == "IM1")
    moulding.update({"semantics": "interval_energy", "timestamp_marks": "end"})
    wrong["assumptions"] = [{"id": "M1", "topic": "IM1 读数", "inference": "可能是每段电量", "basis": "列名"}]
    written["assumptions"] = [{"id": "M1", "topic": "IM1 读数", "inference": "可能是累计读数", "basis": "读数从不下降"}]
    seen: dict[str, Any] = {}
    analyst = Analyst()

    def answer(message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task == "draft-manifest":
            survey = _input_of(message.content)
            seen["files"] = sorted({table["file"] for table in survey["tables"]})
            return ("submit", [wrong])
        if task == "draft-manifest--fix":
            seen["issues"] = [problem["message"] for problem in _input_of(message.content)["problems"] if problem["rule"] == "MF-ODD"]
            return ("submit", [written])
        return analyst(message)

    bus = MessageBus()
    binding = _binding(tmp_path, bus, answer)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(
            UUID("60000000-0000-4000-8000-000000000011"), "energy-candidates", {"input_dir": "data/site"}
        )
        run_id = accepted["run_id"]
        run = binding.get_run(run_id)
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    assert run["run"]["status"] == "completed", run["run"]
    assert "compressor.csv" in seen["files"] and "production.csv" in seen["files"]
    assert any("IM1" in issue and "累计" in issue for issue in seen["issues"])
    site = SiteData(tmp_path, run_id)
    assert site.manifest_origin()["kept"] == "corrected"
    assert "L1-AC1-stop" in {difference.id for difference in compose(site).differences}
    drafted = next(entry for entry in site.assumptions() if entry["id"] == "M1")
    assert drafted["origin"] == "manifest-drafted" and drafted["inference"] == "可能是累计读数"
