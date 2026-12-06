"""The facts about what the data measures, and the drafted inferences that cite them."""

from __future__ import annotations

from pathlib import Path

import yaml

from manyselves.capabilities.energy_efficiency.domain.analysis import (
    _context,
    brief_assumptions,
    lens_step,
)
from manyselves.capabilities.energy_efficiency.domain.caliber import (
    _draft_problems,
    caliber_brief,
    settle_assumptions,
)
from manyselves.capabilities.energy_efficiency.domain.foundation import build_foundation
from manyselves.capabilities.energy_efficiency.domain.prepare import parse_inputs, profile_meters
from manyselves.capabilities.energy_efficiency.domain.requests import (
    AssumptionCorrection,
    AssumptionDraft,
)
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, read_json, write_json
from tests.capabilities.energy_efficiency.support import start_candidates
from tests.capabilities.energy_efficiency.synthetic import write_site

RUN = "caliber-run"


def _settle(workspace: Path, draft: dict, correction: dict | None = None) -> dict:
    """settle-assumptions on a draft and its correction, read as the drafter's forms."""

    fixed = AssumptionCorrection.model_validate(correction).model_dump(mode="json") if correction else None
    return settle_assumptions(workspace, RUN, AssumptionDraft.model_validate(draft).model_dump(mode="json"), fixed)


def _site(workspace: Path, assumptions: list[dict[str, str]] | None = None) -> None:
    folder = write_site(workspace / "data/site")
    if assumptions:
        manifest = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
        manifest["assumptions"] = assumptions
        (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8")
    start_candidates(workspace, RUN, {"input_dir": "data/site"})
    parse_inputs(workspace, RUN)
    profile_meters(workspace, RUN)


def test_facts_measure_how_each_meter_behaves(tmp_path: Path) -> None:
    _site(tmp_path)
    brief = caliber_brief(tmp_path, RUN)["briefs"][0]
    facts = {fact["id"]: fact for fact in read_json(SiteData(tmp_path, RUN).path("caliber.json"))["facts"]}

    assert brief["key"] == "CALIBER" and brief["fact_ids"] == list(facts)
    assert "[AC1-COVER]" in brief["facts_text"]
    # The moulding machine's meter rises while its own machine runs: 30 kW against 1-8 kW.
    machines = facts["IM1-MACHINES"]["values"]["machines"]
    assert machines[0]["machine"] == "IM-01" and machines[0]["mapped"] and machines[0]["lift"] > 3
    assert facts["IM1-BATCH"]["values"]["batches"] == 20
    # The compressor runs at 40 kW whenever a batch runs; a stopped plant mixes 40 kW evenings and 12 kW nights.
    assert facts["AC1-STATE"]["values"]["plant_running"]["avg_kw"] == 40.0
    assert 12.0 < facts["AC1-STATE"]["values"]["plant_stopped"]["avg_kw"] < 40.0
    # Lighting is 0 kW at night: zero readings are measured, not judged.
    assert facts["LT1-LOW"]["values"]["share_zero"] > 0.3
    assert "PLANT-MACHINES" in facts and "PLANT-PROD" in facts


def test_drafted_inferences_are_numbered_and_their_citations_checked(tmp_path: Path) -> None:
    manual = [{"id": "D1", "topic": "IM1 范围", "inference": "只量注塑机", "basis": "准备资料时看过"}]
    _site(tmp_path, manual)
    caliber_brief(tmp_path, RUN)
    summary = _settle(
        tmp_path,
        {
            "assumptions": [
                {
                    "topic": "AC1 的计量范围",
                    "inference": "AC1 可能还带着别的常开负载",
                    "reasoning": "停产时仍有 12 kW；也可能是空压机自己保压。",
                    "basis_fact_ids": ["AC1-STATE", "AC1-NOTHING"],
                    "meter_ids": ["AC1", "XX"],
                    "affects": "停产时段的电量",
                    "how_to_confirm": "停产时看空压机是否加载",
                },
                {
                    "topic": "照明",
                    "inference": "照明可能按时钟开关",
                    "reasoning": "每天同一时刻起落。",
                    "basis_fact_ids": ["NONE"],
                    "how_to_confirm": "看照明控制柜",
                },
            ]
        },
    )
    assert summary == {"run_id": RUN, "drafted": 2, "with_notes": 2, "objects": 0, "objects_refused": 0}
    listed = SiteData(tmp_path, RUN).assumptions()
    assert [entry["id"] for entry in listed] == ["D1", "D2", "D3"]
    first = listed[1]
    assert first["origin"] == "drafted" and first["basis_fact_ids"] == ["AC1-STATE"] and first["meter_ids"] == ["AC1"]
    assert "[AC1-STATE]" in first["basis"] and len(first["check_notes"]) == 2
    assert "没有一条能对上的依据" in listed[2]["check_notes"]
    # The finders get the reasoning and the fact ids, not the facts' text.
    rows = {row["id"]: row for row in brief_assumptions(SiteData(tmp_path, RUN))}
    assert rows["D2"]["basis_fact_ids"] == ["AC1-STATE"] and "basis" not in rows["D2"]
    assert rows["D1"]["basis"] == "准备资料时看过"


def test_left_out_spans_are_listed_and_the_focus_reaches_the_diagnosis(tmp_path: Path) -> None:
    write_site(tmp_path / "data/site")
    start_candidates(tmp_path, RUN, {"input_dir": "data/site", "focus": "空压系统"})
    parse_inputs(tmp_path, RUN)
    profile_meters(tmp_path, RUN)
    # The moulding meter is reset once: the intervals around the drop are listed with their reason.
    spans = SiteData(tmp_path, RUN).quality("IM1").excluded_spans
    assert spans and all(span["reason"] for span in spans)
    assert any(span["start"] <= "2026-03-09 03:00" <= span["end"] for span in spans)
    build_foundation(tmp_path, RUN)
    lens_step(tmp_path, RUN)
    # What every brief of the diagnosis carries about the site holds the focus.
    assert _context(SiteData(tmp_path, RUN))["focus"] == "空压系统"


MODELS = {"id": "Q3", "row": 4, "topic": "机型", "question": "各机台型号？", "answer": "注塑机 IM-01 为 HT-250；空压机为螺杆机 GA37，2019 年投用", "status": "已答复", "confirmed": True}


def test_object_attributes_are_taken_in_the_survey_words_and_sent_back_once_when_they_are_not(tmp_path: Path) -> None:
    _site(tmp_path)
    write_json(SiteData(tmp_path, RUN).path("facts.json"), {"facts": [MODELS]})
    caliber_brief(tmp_path, RUN)
    good = {"meters": ["IM1"], "attribute": "机型", "value": "HT-250", "ref": "Q3", "quote": "注塑机 IM-01 为 HT-250"}
    paraphrase = {"meters": ["AC1"], "attribute": "机型", "value": "GA37", "ref": "Q3", "quote": "空压机型号 GA37"}
    stranger = {"meters": ["XX"], "attribute": "投用年份", "value": "2019", "ref": "Q3", "quote": "2019 年投用"}
    draft = {"assumptions": [], "objects": [good, paraphrase, stranger]}
    issues = _draft_problems(SiteData(tmp_path, RUN), draft)  # the rule CA-SOURCE's check
    # Every problem goes back, keyed by the entry's place: words not in the answer, a meter the run does not have.
    assert [issue["key"] for issue in issues] == ["object 2", "object 3"]
    assert "不是问卷 Q3 答复里的原话" in issues[0]["problem"] and "XX" in issues[1]["problem"]
    # The correction hands in the two entries by place: one quoted right, one still on a meter the run does not have.
    fixed = {**paraphrase, "quote": "空压机为螺杆机 GA37"}
    correction = {"objects": [{"place": 2, "entry": fixed}, {"place": 3, "entry": {**stranger, "value": "2020"}}]}
    summary = _settle(tmp_path, draft, correction)
    assert summary["objects"] == 2 and summary["objects_refused"] == 1
    stored = read_json(SiteData(tmp_path, RUN).path("assumptions.json"))
    assert [(entry["id"], entry["meters"], entry["value"]) for entry in stored["objects"]] == [("O1", ["IM1"], "HT-250"), ("O2", ["AC1"], "GA37")]
    assert "XX" in stored["objects_refused"][0]["why"]
    # A withdrawn entry is gone.
    withdrawn = _settle(tmp_path, draft, {"objects": [{"place": 2}, {"place": 3}]})
    assert withdrawn["objects"] == 1 and withdrawn["objects_refused"] == 0
