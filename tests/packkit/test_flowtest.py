"""ScriptedModel, run_flow, rerun_flow and resume_flow on the mini pack (09 S5)."""

from __future__ import annotations

import dataclasses
import importlib
import shutil
import sys
from pathlib import Path

import pytest

from manyselves.packkit.testing import (
    Fail,
    ModelCall,
    Say,
    ScriptedModel,
    Submit,
    rerun_flow,
    resume_flow,
    run_flow,
)
from tests.packkit.fixtures.mini_pack.pack import PACK
from tests.packkit.fixtures.mini_pack.types import Verdict

FIXTURE = Path(__file__).parent / "fixtures" / "mini_pack"
DOCUMENT = "水泵每天运行八小时。夜里也开。第三句。"


def _judge(call: ModelCall):
    key = call.input["key"]
    if key == "c3":
        return Say("看不出来")
    quote = "瞎编的" if key == "c2" else call.input["text"]
    return Submit(Verdict(key=key, holds=key == "c1", quote=quote))


def _model(**extra) -> ScriptedModel:
    return ScriptedModel({
        "judge-claim": _judge,
        "judge-claim--fix": lambda call: Submit({"key": call.origin_input["key"], "holds": False,
                                                 "quote": call.origin_input["text"]}),
        **extra,
    })


async def test_a_run_fixes_what_a_rule_sends_back_and_records_what_got_no_answer(tmp_path: Path) -> None:
    model = _model()
    run = await run_flow(PACK, "review-claims", {"document": DOCUMENT}, model=model, workspace=tmp_path)

    assert run.status == "completed"
    assert run.result == run.outputs["claim-review"] == {
        "lines": ["c1: 成立（水泵每天运行八小时）", "c2: 不成立（夜里也开）（修过）"], "failed": ["c3"]}
    assert sorted(call.input["key"] for call in model.asked("judge-claim")) == ["c1", "c2", "c3"]
    # The fix round saw what was wrong, and the turn it fixes.
    (fix,) = model.asked("judge-claim--fix")
    assert fix.origin_input == {"key": "c2", "text": "夜里也开"}
    assert [problem["rule"] for problem in fix.input["problems"]] == ["MC-QUOTE"]
    assert list(run.errors("judge-claim")) == ["c3"]
    assert run.replayed() == []


async def test_executed_again_without_a_change_asks_only_the_turn_that_failed(tmp_path: Path) -> None:
    first = await run_flow(PACK, "review-claims", {"document": DOCUMENT}, model=_model(), workspace=tmp_path)

    # c3 gave no result the first time, so it has no record and is asked again: without a model the test says so.
    with pytest.raises(AssertionError, match=r"\['judge-claim'\]"):
        await rerun_flow(first)
    again = await rerun_flow(first, model=_model())
    assert again.version == first.version + 2
    assert again.result == first.result
    assert [call.input["key"] for call in again.model.calls] == ["c3"]
    replayed = again.replayed()
    assert "review-claims#split-claims" in replayed and "review-claims#summarize" in replayed


async def test_a_quick_run_asks_nothing(tmp_path: Path) -> None:
    model = _model()
    run = await run_flow(PACK, "review-claims", {"document": DOCUMENT, "mode": "quick"}, model=model, workspace=tmp_path)

    assert run.status == "completed" and model.calls == []
    assert run.result == {"lines": [], "failed": []}


async def test_an_outage_stops_the_run_and_resuming_asks_only_what_was_not_answered(tmp_path: Path) -> None:
    outage = ScriptedModel({"judge-claim": lambda call: Fail("rate_limit") if call.input["key"] == "c2" else _judge(call),
                            "judge-claim--fix": Say()})
    stopped = await run_flow(PACK, "review-claims", {"document": DOCUMENT}, model=outage, workspace=tmp_path)

    assert stopped.status == "failed"
    assert stopped.failure.category == "temporary" and stopped.failure.retryable
    model = _model()
    resumed = await resume_flow(stopped, model=model)
    assert resumed.status == "completed"
    # c1 was answered before the outage and is not asked again; c2 and c3 (not started when the map stopped) are.
    assert sorted(call.input["key"] for call in model.asked("judge-claim")) == ["c2", "c3"]
    assert resumed.result["lines"] == ["c1: 成立（水泵每天运行八小时）", "c2: 不成立（夜里也开）（修过）"]


async def test_a_changed_rule_is_seen_by_the_model_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "src" / "edited_mini"
    shutil.copytree(FIXTURE, source, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    pack = importlib.import_module("edited_mini.pack").PACK
    try:
        first = await run_flow(pack, "review-claims", {"document": DOCUMENT}, model=_model(),
                               workspace=tmp_path / "ws")
        rules = source / "rules.py"
        rules.write_text(rules.read_text(encoding="utf-8").replace("一字不改地摘。", "一字不改地摘，不加引号。"),
                         encoding="utf-8")
        for name in [name for name in sys.modules if name.startswith("edited_mini")]:
            del sys.modules[name]
        edited = importlib.import_module("edited_mini.pack").PACK
        model = _model()
        again = await rerun_flow(dataclasses.replace(first, pack=edited), model=model)
    finally:
        for name in [name for name in sys.modules if name.startswith("edited_mini")]:
            del sys.modules[name]

    # The rule's text is in the task, so every judgement is asked again; the steps before them are not.
    assert sorted(call.input["key"] for call in model.asked("judge-claim")) == ["c1", "c2", "c3"]
    assert "review-claims#split-claims" in again.replayed()
    assert again.result == first.result


async def test_executed_again_after_every_turn_answered_asks_the_model_nothing(tmp_path: Path) -> None:
    holds = ScriptedModel({"judge-claim": lambda call: Submit(Verdict(key=call.input["key"], holds=True,
                                                                      quote=call.input["text"]))})
    first = await run_flow(PACK, "review-claims", {"document": "水泵每天运行八小时。夜里也开。"}, model=holds,
                           workspace=tmp_path)

    again = await rerun_flow(first)

    assert again.status == "completed" and again.result == first.result
    # Every step and turn is taken from the records, the checks given a replayed turn's conversation too.
    assert sorted(again.replayed()) == sorted([
        "review-claims#split-claims", "review-claims#summarize",
        *["mini-review/review-claims--judge-claim#judge-claim",
          "mini-review/review-claims--judge-claim#judge-claim--check",
          "mini-review/review-claims--judge-claim#judge-claim--settle"] * 2])


async def test_a_request_the_preparation_turns_away_asks_the_model_nothing(tmp_path: Path) -> None:
    model = _model()
    with pytest.raises(ValueError, match="没有一句完整的话"):
        await run_flow(PACK, "review-claims", {"document": "。。"}, model=model, workspace=tmp_path)
    assert model.calls == []
