"""Both entrypoints run on the generic Runtime with a scripted analyst."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
import pytest
import yaml

from manyselves.capabilities.energy_efficiency.domain.choices import CHOICE_BOOK, SMALL_SHEET
from manyselves.capabilities.energy_efficiency.domain.events import FAMILIES
from manyselves.capabilities.energy_efficiency.domain.submissions import OUTSIDE_KB
from manyselves.capabilities.energy_efficiency.pack import PACK
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from tests.capabilities.energy_efficiency.synthetic import add_extra_light, write_site
from tests.runtime.scripted_loop import ScriptedLoop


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


NIGHT = {
    "kind": "reference",
    "id": "night",
    "objects": ["AC1"],
    "when": {"plant": "STOP", "clock": "22:00-06:00"},
    "reference": {"type": "zero"},
    "alternatives": [{"type": "fixed_kw", "value": 3, "label": "保压"}],
    "basis": [{"source": "领域常识"}],
    "why": "全厂停的夜里不用压缩空气",
}
QUESTION = {"question": "三月十到十二日白天车间为什么开了加装的灯？", "ask_role": "production", "objects": ["LT1"]}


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


NOT_A_LOSS = {"id": "C2", "cause": "有设备要保压或值班用电", "kind": "necessary"}


def _proposal(local: str, title: str, differences: list[str] | None = None, spec: str | None = None, test: str | None = None) -> dict[str, Any]:
    loss: dict[str, Any] = {"id": "C1", "cause": "该关的时候没人关", "kind": "loss"}
    if test:
        loss["test"] = {"type": test}
    return {
        "id": local,
        "title": title,
        "differences": differences or [],
        **({"spec": spec} if spec else {}),
        "finding": "从程序差额和问卷的作息看出来的",
        "reasoning": "这段时间没有生产，用电却没有降下来",
        "causes": [loss, NOT_A_LOSS],
        "missing_info": "开关记录",
    }


def _look(brief: dict[str, Any]) -> dict[str, Any]:
    if brief["system"] == "动力站":
        assert brief["item_prefix"] == "S1" and brief["must_answer"] == ["L1-AC1-stop"]
        # Forgets the mechanisms: the check sends it back once.
        return {
            "key": brief["key"],
            "items": [
                _proposal("I1", "停产时空压机高于底功率", differences=["L1-AC1-stop"], test="base_load_when_stopped"),
                _proposal("I2", "停产的夜里空压机还在加载", spec="night"),
            ],
            "triggers": [],
            "mechanisms": [],
            "specs": [NIGHT],
        }
    assert [trigger["id"] for trigger in brief["triggers"]] == ["T-RES-LT1"]
    assert sorted(brief["must_answer"]) == ["L2c-LT1", "L4-LT1"]
    return {
        "key": brief["key"],
        "items": [_proposal("I1", "三个工作日白天车间灯比平常亮一倍", differences=["L2c-LT1", "L4-LT1"])],
        "triggers": [{"trigger": "T-RES-LT1", "disposition": "needs_data", "note": "数据里没有照明的开关记录"}],
        "mechanisms": [
            {"mechanism": "午休批次间隙", "objects": ["IM1"], "outcome": "no_evidence", "note": "L1-IM1-between 不到定位线"},
            {"mechanism": "照明随作息", "objects": ["LT1"], "outcome": "item", "items": ["I1"], "note": "三天白天加灯"},
        ],
        "site_questions": [{**QUESTION, "settles": ["T-RES-LT1"]}],
    }


def _plan(brief: dict[str, Any], look: dict[str, Any]) -> dict[str, Any]:
    """The look as a plan: each item's structure and a line on what to write; every difference the items leave is set aside."""

    adopted = {difference for item in look["items"] for difference in item.get("differences", [])}
    rest = [{"difference": entry["id"], "reason": "cannot_tell", "note": "看不出"} for entry in brief["differences"] if entry["id"] not in adopted]
    items = [
        {"id": item["id"], "title": item["title"], "differences": item.get("differences", []), **({"spec": item["spec"]} if item.get("spec") else {}), "about": item["reasoning"]}
        for item in look["items"]
    ]
    return {**{key: value for key, value in look.items() if key != "items"}, "items": items, "set_aside": [*look.get("set_aside", []), *rest]}


def _fix_look(request: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """The plan corrected: the fix request names the problems; the plan itself is the analyst's last answer."""

    assert any("机理" in problem["message"] for problem in request["problems"]) and {problem["rule"] for problem in request["problems"]} == {"LK-PLAN"}
    fixed = json.loads(json.dumps(plan))
    fixed["mechanisms"] = [{"mechanism": "停产夜间空压机加载", "objects": ["AC1"], "outcome": "item", "items": ["I2"], "note": "停产时管网没人用气"}]
    return fixed


def _residual(brief: dict[str, Any]) -> dict[str, Any]:
    assert brief["round"] == 1 and brief["item_prefix"] == "R1"
    slices = [entry["id"] for entry in brief["slices"]]
    assert slices and all(entry.startswith("S-IM1-") for entry in slices)
    assert [entry["id"] for entry in brief["differences"]] == ["L1-IM1-between"]
    first, *rest = slices
    return {
        "key": brief["key"],
        "slices": [
            {"slice": first, "disposition": "explained", "specs": ["lunch-heat"], "note": "午休时机台保温"},
            *({"slice": entry, "disposition": "new_item", "items": ["I1"], "note": "午休时机台没停"} for entry in rest),
        ],
        "items": [_proposal("I1", "午休时注塑机没停", differences=["L1-IM1-between"])] if rest else [],
        "specs": [
            {
                "kind": "residual",
                "id": "lunch-heat",
                "objects": ["IM1"],
                "when": {"weekdays": [1, 2, 3, 4, 5], "clock": "11:30-12:30"},
                "type": "necessary_service",
                "request": "问生产科午休时机台是否要保温",
                "why": "注塑机午休保温",
            }
        ],
        "site_questions": [{**QUESTION, "settles": ["lunch-heat"]}],
    }


def _causes() -> list[dict[str, Any]]:
    # Keeps the proposal's causes, whatever the tests said: the check sends back the contradicted ones and the ones no test supports.
    return [{"id": "C1", "cause": "停产后没人关", "kind": "loss", "status": "kept"}, {**NOT_A_LOSS, "status": "open"}]


def _plain_grade() -> dict[str, Any]:
    return {
        "state": "missing_conditions",
        "anchor": OUTSIDE_KB,
        "necessary_evidence": [{"item": "开关记录", "status": "missing", "note": "问设备科要开关记录"}],
        "competing": [{"explanation": "作息变化", "kind": "schedule", "status": "retained", "how": "数据里没有作息记录", "minimal_evidence": "这几天的排班表"}],
        "confidence": "只有电表数据，最弱的是没有开关记录",
    }


def _card(event: dict[str, Any], judge: list[dict[str, Any]], grade: dict[str, Any] | None = None, suggestion: str = "needs_data") -> dict[str, Any]:
    """One card per event: the first row carries it, the others are evidence of the same thing."""

    by_id = {entry["id"]: entry for entry in judge}
    carrier = event["rows"][0]
    return {
        "event": event["id"],
        "title": f"{by_id[carrier]['meter']} {by_id[carrier]['title']}"[:60],
        "rows": [
            {"row": row, "relation": "carrier" if row == carrier else "evidence", "reference_choice": by_id[row]["default"], "reference_reason": "本表自己在可比时段的功率"}
            for row in event["rows"]
        ],
        "sentence": "在这块表的这段时间内，用电比参照多成立；没人关的机制只是假设；没有开关记录仍限制可消除性",
        "thinking": "看了程序的各档参照、拆分和检验",
        "causes": _causes(),
        "grade": grade or _plain_grade(),
        "suggestion": suggestion,
        "suggestion_reason": "最强的是全期都多，最弱的是没有开关记录",
        "attention": "这段时间是不是本该停",
        "site_questions": [{"question": f"{by_id[carrier]['meter']} 这段时间为什么没停？", "ask_role": "equipment", "objects": [by_id[carrier]["meter"]]}],
        "measures": [{"type": "management", "action": "交班时检查并关闭", "owner_role": "equipment"}],
        "priority": "medium",
        "priority_reason": "量中等，问一次就能定",
    }


def _cards(value: dict[str, Any]) -> dict[str, Any]:
    return {"key": value["key"], "events": [_card(event, value["judge"]) for event in value["events"]]}


def _sent_back(request: dict[str, Any]) -> set[str]:
    """The events a card's correction round names: each problem says where it is (``event EV01 L1-AC1-stop:C1``)."""

    return {found.group(1) for problem in request["problems"] if (found := re.match(r"event ([^ （]+)", problem["where"]))}


def _fix_cards(request: dict[str, Any], answers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The correction round of one event: its cards from the first answer, with the causes the check named changed.

    The request does not say which segment: the one whose first answer holds the event the problems name.
    """

    events = _sent_back(request)
    key = next(key for key, answer in answers.items() if any(card["event"] in events for card in answer["events"]))
    fixed = json.loads(json.dumps([card for card in answers[key]["events"] if card["event"] in events]))
    for card in fixed:
        carrier = next(role["row"] for role in card["rows"] if role["relation"] == "carrier")
        for cause in card["causes"]:
            mark = f"{cause.get('row') or carrier}:{cause['id']}"
            problems = [problem["message"] for problem in request["problems"] if f"event {card['event']}" in problem["where"] and mark in problem["where"]]
            if problems:
                # Contradicted by the data: dropped; only not supported: left open.
                cause["status"] = "dropped" if any("“否”" in problem for problem in problems) else "open"
    return {"key": key, "events": fixed}


def _attention(brief: dict[str, Any]) -> dict[str, Any]:
    """What to look at first: the largest card, and one entry naming a card that does not exist (listed as not taken)."""

    largest = max(brief["cards"], key=lambda card: card["default_kwh"])
    return {
        "key": brief["key"],
        "entries": [
            {"events": [largest["id"]], "why": "最大的一件，参照还没定", "decide": "参照选哪一档"},
            {"events": ["EV99"], "why": "写错的编号", "decide": "无"},
        ],
    }


class Analyst:
    """Answers each brief as a person might, and remembers what it was asked."""

    def __init__(self) -> None:
        self.seen: dict[str, list[dict[str, Any]]] = {}
        self.answers: dict[str, dict[str, Any]] = {}  # the first judging answer of each segment
        self.looks: dict[str, dict[str, Any]] = {}  # each system's items in full, written a few per request after the plan
        self.plans: dict[str, dict[str, Any]] = {}  # each system's plan as handed in
        self.fixed_looks: list[str] = []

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
        if task == "look-system":
            self.looks[value["key"]] = _look(value)
            self.plans[value["key"]] = _plan(value, self.looks[value["key"]])
            return ("submit", [self.plans[value["key"]]])
        if task == "write-items":
            written = {item["id"]: item for item in self.looks[value["key"]]["items"]}
            return ("submit", [{"key": value["key"], "items": [written[item["id"]] for item in value["items"]]}])
        if task == "look-system--fix":
            # The fix request does not say which system: the one whose plan left out the mechanisms (no history read here).
            key = next(key for key, plan in self.plans.items() if not plan.get("mechanisms"))
            self.fixed_looks.append(key)
            return ("submit", [_fix_look(value, self.plans[key])])
        if task == "look-residual":
            return ("submit", [_residual(value)])
        if task in ("judge-system", "judge-system-tools"):
            # The segment is read and planned once; each event's cards are written in a request of their own.
            self.answers[value["key"]] = _cards(value)
            plan = [{"event": event["id"], "cards": [{"carrier": event["rows"][0], "about": "一张卡"}], "reading": "按程序的数判断"} for event in value["events"]]
            return ("submit", [{"key": value["key"], "plan": plan}])
        if task in ("write-card", "write-card-tools"):
            cards = [card for card in self.answers[value["key"]]["events"] if card["event"] == value["event"]]
            return ("submit", [{"key": value["key"], "events": cards}])
        if task in ("write-card--fix", "write-card-tools--fix"):
            return ("submit", [_fix_cards(value, self.answers)])
        if task == "draft-attention":
            return ("submit", [_attention(value)])
        raise AssertionError(f"no answer for {task}")


def _binding(workspace: Path, bus: MessageBus, script: Any):
    return PACK(
        workspace=workspace,
        services=RuntimeServicesView(
            workspace=workspace,
            bus=bus,
            active_provider=object(),
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
        loop_builder=lambda **kwargs: ScriptedLoop(bus, script, kwargs),
    )


def _values(binding: Any, run_id: str) -> dict[str, Any]:
    outputs = binding.get_outputs(run_id)["outputs"]
    return {item["id"]: item["value"] for item in outputs if item["kind"] == "value"}


def test_definitions_are_neutral() -> None:
    _capability, registry = PACK.load()
    serialized = "\n".join(item.model_dump_json() for item in registry.all()).casefold()
    # The energy pack has a ledger of its own (domain/ledger.py, the site's axes); distribution's are its judgment_ledger and ledger_* ids.
    for term in ("distribution", "chief", "module-2.", "judgment_ledger", "ledger_", "photo"):
        assert term not in serialized


@pytest.mark.asyncio
async def test_candidates_then_report_on_a_made_up_site(tmp_path: Path) -> None:
    _site(tmp_path / "data/site")
    bus = MessageBus()
    analyst = Analyst()
    binding = _binding(tmp_path, bus, analyst)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(
            UUID("60000000-0000-4000-8000-000000000001"),
            "energy-candidates",
            {"input_dir": "data/site"},
        )
        run_id = accepted["run_id"]
        run = binding.get_run(run_id)
        register = _values(binding, run_id)["register"]
        data = json.loads((tmp_path / "Work/runs" / run_id / "energy/register.json").read_text(encoding="utf-8"))
        items = {item["id"]: item for item in data["items"]}

        assert run["run"]["status"] == "completed", run["run"]
        # One look per system; only the power station's was sent back, once.
        assert sorted(brief["key"] for brief in analyst.seen["look-system"]) == ["look-动力站", "look-注塑车间"]
        assert analyst.fixed_looks == ["look-动力站"] and len(analyst.seen["look-system--fix"]) == 1
        # The plan was checked (and the power station's sent back) before any item was written; the items were then
        # written a few per request, the same family together: the compressor's no-demand item and the night spec apart.
        groups = sorted((request["key"], tuple(item["id"] for item in request["items"])) for request in analyst.seen["write-items"])
        assert groups == [("look-动力站", ("I1",)), ("look-动力站", ("I2",)), ("look-注塑车间", ("I1",))]
        # Each request wrote in a conversation of its own, forked from its own system's reading: the systems' looks run
        # at once, and two systems' first groups once shared one conversation (the scripted analyst reads no history,
        # so only the count shows it).
        run_dir = tmp_path / "Work/runs" / run_id
        item_files = sorted(path.name for path in (run_dir / "conversations").glob("*_loss-analyst_items_*.json"))
        assert len(item_files) == len(analyst.seen["write-items"]), item_files
        forked = [json.loads(line) for line in (run_dir / "workflow-events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        forked = {event["data"]["conversation_id"]: event["data"]["forked_from"] for event in forked if event["kind"] == "conversation.forked" and ":items:" in event["data"]["conversation_id"]}
        assert len(forked) == len(analyst.seen["write-items"])
        assert sorted(source.rsplit(":", 1)[-1] for source in forked.values()) == ["look-动力站", "look-动力站", "look-注塑车间"]
        # Every difference was answered in the look. The moulding machine's lunch hour, set aside there as too small to
        # tell, is answered (2026-11-30): under the locating line P36 it is no row and no card, and no residual round
        # brings it back; it is listed on the choice book's small-difference sheet for the person.
        looks = json.loads((tmp_path / "Work/runs" / run_id / "energy/analysis/looks.json").read_text(encoding="utf-8"))["looks"]
        assert {entry["difference"] for entry in looks["look-注塑车间"]["submission"]["set_aside"]} >= {"L1-IM1-between"}
        # The items' rows: the adopted differences carry their whole-period numbers, the night spec is computed over the whole period.
        assert {row: item["item"] for row, item in items.items()} == {
            "L1-AC1-stop": "S1-I1",
            "M-night-AC1": "S1-I2",
            "L2c-LT1": "S2-I1",
            "L4-LT1": "S2-I1",
        }
        sheet = list(openpyxl.load_workbook(tmp_path / "Work/runs" / run_id / "energy" / CHOICE_BOOK, read_only=True)[SMALL_SHEET].iter_rows(values_only=True))
        header = sheet[1]
        small = [dict(zip(header, row, strict=False)) for row in sheet[2:]]
        assert [(row["差额编号"], row["默认参照下超出 kWh"]) for row in small] == [("L1-IM1-between", 70)]
        assert "P67" in str(sheet[0][0])
        night = items["M-night-AC1"]
        assert night["excess_kwh"] == 1329.0 and night["screen"]["rule"] == "S8"
        # Lighting does not follow production: picking its reference days by production is no better than at random (S6).
        assert items["L2c-LT1"]["screen"]["rule"] == "S6"
        assert items["L2c-LT1"]["details"]["null"]["share_as_small"] > 0.05
        # The extra light is the anomaly-day lens's too, all in the second half of the period: since 2026-11-30 that is a
        # fact on the row (P44, 只作提示), not a reason to hold it as 待定.
        lit = items["L4-LT1"]["screen"]
        assert lit["rule"] == "S0" and next(fact for fact in lit["facts"] if fact["id"] == "P44")["crossed"], lit
        # Every difference was answered, so nothing is left for a residual round.
        assert "look-residual" not in analyst.seen and data["rounds"] == []
        assert data["summary"]["residual_open_kwh"] == 0.0
        assert {entry["id"] for entry in data["loss_items"]} == {"S1-I1", "S1-I2", "S2-I1"}
        # One round of judging per mechanism family, by event, with the tools on by default (P54 = 3 calls per event): the
        # no-demand rows of the power station and the moulding shop together, the lights' day rows, the model's night spec;
        # the proposal's test was already run; the contradicted cause was sent back and dropped.
        assert "judge-system" not in analyst.seen
        families = sorted(f"judge-{FAMILIES[family][0]}" for family in ("idle", "day", "spec"))
        assert sorted(brief["key"] for brief in analyst.seen["judge-system-tools"]) == families
        power = next(value for value in analyst.seen["judge-system-tools"] if value["key"] == f"judge-{FAMILIES['idle'][0]}")
        assert [event["rows"] for event in power["events"]] == [["L1-AC1-stop"]]
        assert power["tool_quota"] == {"per_event": 3, "events": 1, "tools": ["energy-meter-reading", "energy-registered-test"]}
        assert power["tool_calls"] == 3 and power["tools_on"]
        stop_brief = next(entry for entry in power["judge"] if entry["id"] == "L1-AC1-stop")
        assert {entry["result"] for entry in stop_brief["tests"]} == {"contradicts"}
        # Two lenses that see the same cells are one event (KB 4.7.1): the lights' two rows are one card.
        by_row = {row: entry for entry in data["events"] for row in entry["row_ids"]}
        assert by_row["L2c-LT1"]["id"] == by_row["L4-LT1"]["id"] and by_row["L2c-LT1"]["row_ids"] == ["L2c-LT1", "L4-LT1"]
        assert register["counts"]["events"] == 3 and register["counts"]["cards"] == 3 and register["counts"]["rows_judged"] == 4
        assert register["counts"]["residual_rounds"] == 0 and register["counts"]["differences_set_aside"] == 1
        # Each segment was read and planned once; each event's cards were written in a request of their own, with its frame,
        # the plan's entry for it and its share of the calls the reading left (one event a segment, no call while reading).
        writes = analyst.seen["write-card-tools"]
        assert sorted(request["event"] for request in writes) == sorted(entry["id"] for entry in data["events"])
        assert all(request["frame"]["event"] == request["event"] and request["plan"]["event"] == request["event"] for request in writes)
        assert all(request["tool_calls"] == 3 and "run_id" not in request for request in writes)
        # Each event was sent back once, in its own fork: the power station's cause is contradicted by its test, the others
        # have no test to support them.  The correction is sent that event's problems by the card rule, not the whole
        # check or the last answer, and what is left of the event's calls.
        fixes = analyst.seen["write-card-tools--fix"]
        assert sorted(event for request in fixes for event in _sent_back(request)) == sorted(entry["id"] for entry in data["events"])
        assert all(set(request) == {"key", "problems", "soft", "rules", "tool_budget"} and request["tool_budget"] == 3 for request in fixes)
        assert {problem["rule"] for request in fixes for problem in request["problems"]} == {"JG-CARD"}
        assert by_row["L1-AC1-stop"]["card"]["causes"][0]["status"] == "dropped"
        assert by_row["L2c-LT1"]["card"]["causes"][0]["status"] == "open"
        assert items["L4-LT1"]["judgment"]["relation"] == "evidence" and items["L4-LT1"]["card_id"] == by_row["L4-LT1"]["id"]
        # The model's page of what to look at first: the entry naming a card of this run is kept, the other listed as not taken.
        attention = data["attention"]
        assert [entry["events"] for entry in attention["entries"]] == [[by_row["M-night-AC1"]["id"]]]
        assert attention["refused"][0]["events"] == ["EV99"] and "不是这次的卡的编号" in attention["refused"][0]["why"]
        # The trigger's answer and the site questions reach the workbook.
        assert data["triggers"][0]["answer"]["disposition"] == "needs_data"
        assert any(question["question"] == QUESTION["question"] for question in data["site_questions"])
        assert register["counts"]["systems_looked"] == 2 and register["counts"]["assumptions_drafted"] == 1
        # The drafter's attribute on a survey row that does not exist was sent back once, came back unchanged and was
        # refused: kept out of the facts, listed with its reason in the register and the run record.
        assert [problem["where"] for request in analyst.seen["draft-assumptions--fix"] for problem in request["problems"]] == ["object 1"]
        assert {problem["rule"] for request in analyst.seen["draft-assumptions--fix"] for problem in request["problems"]} == {"CA-SOURCE"}
        assert json.loads((tmp_path / "Work/runs" / run_id / "energy/assumptions.json").read_text(encoding="utf-8"))["objects"] == []
        assert data["objects"] == [] and [entry["ref"] for entry in data["objects_refused"]] == ["Q9"] and data["objects_refused"][0]["why"]
        record = openpyxl.load_workbook(tmp_path / "Work/runs" / run_id / "energy/运行记录.xlsx", read_only=True)["对象属性"]
        assert any(row[0] == "不收" and row[5] == "Q9" and row[7] for row in record.iter_rows(min_row=2, values_only=True))
        for name in ("register.json", "选择表.xlsx", "证据卡.html", "运行记录.xlsx", "分析偏好.xlsx"):
            assert {"path": f"Work/runs/{run_id}/energy/{name}"} in register["output_artifacts"]

        night, stop, lights = (by_row[row] for row in ("M-night-AC1", "L1-AC1-stop", "L2c-LT1"))
        with (tmp_path / "marks.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["编号", "核对码", "取舍", "理由", "选定参照或载体"])
            writer.writerow([night["id"], night["check_code"], "保留", "夜里不用气", "保压"])
        # The person's rule takes the model's suggestion for the lights' card.
        (tmp_path / "rules.yaml").write_text(
            "rules:\n- when:\n  - {field: meter_ids, op: contains, value: LT1}\n  decision: follow_suggestion\n  note: 照明的件先按模型的建议\n",
            encoding="utf-8",
        )
        with pytest.raises(CapabilityRunInputError):
            await binding.start(
                UUID("60000000-0000-4000-8000-000000000002"),
                "energy-report",
                {"source_run_id": "energy-candidates-missing"},
            )
        # One card is neither marked nor covered by the rule: no report until a person chose it.
        with pytest.raises(CapabilityRunInputError, match="还有 1 件没有人选"):
            await binding.start(
                UUID("60000000-0000-4000-8000-000000000005"),
                "energy-report",
                {"source_run_id": run_id, "marks_file": "marks.csv", "rules_file": "rules.yaml"},
            )
        with (tmp_path / "marks.csv").open("a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow([stop["id"], stop["check_code"], "保留", "停产时空压机没降", ""])
        report_run = await binding.start(
            UUID("60000000-0000-4000-8000-000000000003"),
            "energy-report",
            {"source_run_id": run_id, "marks_file": "marks.csv", "rules_file": "rules.yaml"},
        )
        # Without marks or rules nothing is chosen: the screening does not decide, so there is no report.
        with pytest.raises(CapabilityRunInputError, match="没有人选"):
            await binding.start(
                UUID("60000000-0000-4000-8000-000000000004"),
                "energy-report",
                {"source_run_id": run_id},
            )
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    report_id = report_run["run_id"]
    assert binding.get_run(report_id)["run"]["status"] == "completed"
    assert (tmp_path / "Work/runs" / report_id / "energy-selection/marks.csv").is_file()
    text = (tmp_path / "Work/runs" / report_id / "energy-report/report.md").read_text(encoding="utf-8")
    kept = text.split("## 3 保留的损耗项")[1].split("## 4 需补资料的")[0]
    assert "夜里不用气" in kept and "“保压”下 997 kWh" in kept and "停产时空压机没降" in kept
    assert f"证据卡.html#{night['id']}" in kept
    waiting = text.split("## 4 需补资料的")[1].split("## 5 不保留的")[0]
    assert f"（{lights['id']}）" in waiting and "人写的规则 1（采纳模型建议）" in waiting
    # No annualization: amounts are the data period's candidate deviations.
    assert "年化" in text and "不年化" in text and "每年" not in text
    # Assembled from the register the person chose on.
    source = tmp_path / "Work/runs" / report_id / "energy-selection/source-register/register.json"
    assert hashlib.sha256(source.read_bytes()).hexdigest()[:16] in text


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
    data = json.loads((tmp_path / "Work/runs" / run_id / "energy/register.json").read_text(encoding="utf-8"))
    assert data["manifest_origin"]["kept"] == "corrected"
    assert "M-night-AC1" in {item["id"] for item in data["items"]}
    drafted = next(entry for entry in data["assumptions"] if entry["id"] == "M1")
    assert drafted["origin"] == "manifest-drafted" and drafted["inference"] == "可能是累计读数"
