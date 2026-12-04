"""The look is read once and planned; its items are written a few per request; the program checks each and puts them together.

The plan carries every structure the coverage check needs (each item's
differences or spec, the set-asides, the triggers, the mechanisms, the
specs), so a missing answer is sent back before any item text is written.
Each group of items is checked against the plan: its own items, with the
plan's differences and spec.  The look is then put together in the plan's
order and checked once more as a whole; a group whose request failed leaves
its items out, with a note.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.capabilities.energy_efficiency.domain.analysis import check_look
from tests.capabilities.energy_efficiency.test_energy_lenses import RUN, _item, _look, _ready

KEY = "look-注塑车间"


def _planned(item: dict[str, Any]) -> dict[str, Any]:
    return {"id": item["id"], "title": item["title"], "differences": item["differences"], "about": "和本系统别的表比过"}


def test_the_plan_answers_every_difference_and_each_group_writes_its_own_items_as_planned(tmp_path: Path) -> None:
    tools, looks = _ready(tmp_path)
    brief = next(entry for entry in looks["briefs"] if entry["key"] == KEY)
    # The brief puts the differences one lens at a time, the meters of a lens side by side.
    lenses = [entry["lens"] for entry in brief["by_lens"]]
    assert len(lenses) == len(set(lenses)) and len(lenses) > 1
    assert [entry["id"] for entry in brief["differences"]] == [row["id"] for lens in brief["by_lens"] for row in lens["differences"]]
    unit = _item("I1", ["L2a-IM1"], title="长批次单耗高")
    lunch = _item("I2", ["L1-IM1-between"], title="午休保温")
    full = _look(KEY, [unit, lunch])
    plan = {**full, "items": [_planned(unit)]}

    # The plan leaves the lunch hour unanswered: small, but every difference is answered.
    issues = check_look(tmp_path, RUN, KEY, plan, plan=True)["issues"]
    assert {"key": "difference L1-IM1-between", "problem": "这条差额低于定位线 P36，也要交代：被某项采用（differences），或在 set_aside 写为什么暂不立项"} in issues
    plan["items"].append(_planned(lunch))
    check = check_look(tmp_path, RUN, KEY, plan, plan=True)
    assert check["ok"], check["issues"]
    settled = tools["settle-look"]({"key": KEY, "first_submission": plan, "first_check": check})

    # The unit item and the no-demand item are in families of their own: two requests.
    requests = tools["item-requests"]({"run_id": RUN, "key": KEY, "plan_result": settled})["requests"]
    assert [[item["id"] for item in request["items"]] for request in requests] == [["I1"], ["I2"]]
    first, second = (request["group"] for request in requests)
    # Each group writes in a conversation forked under its name, and the systems' looks run at once: the names carry
    # the look's key, so two systems' first groups are two conversations.
    assert first.startswith(f"{KEY}-") and second.startswith(f"{KEY}-") and first != second

    # A group writes another group's item and changes its own differences: both sent back in its own fork.
    stray = {**lunch, "id": "I2"}
    moved = {**unit, "differences": ["L2a-IM1", "L1-IM1-between"]}
    found = tools["check-items"]({"run_id": RUN, "key": KEY, "group": first, "submission": {"key": KEY, "items": [moved, stray]}, "plan_result": settled})
    keys = [issue["key"] for issue in found["issues"]]
    assert not found["ok"] and "item I2" in keys and any("照计划" in issue["problem"] for issue in found["issues"] if issue["key"] == "item I1")
    assert found["fix"]["issues"] == found["issues"]
    # Written as planned, a cause that is not a loss: passes; related may name an item of another group.
    good = tools["check-items"]({"run_id": RUN, "key": KEY, "group": first, "submission": {"key": KEY, "items": [{**unit, "related": ["I2"]}]}, "plan_result": settled})
    assert good["ok"], good["issues"]

    # Put together: the second group's request failed, so its item is left out with a note; the stray item the first
    # group wrote is not taken for it.
    one = tools["settle-look"]({"key": KEY, "first_submission": {"key": KEY, "items": [unit, stray]}, "first_check": {"ok": True, "issues": []}})
    whole = tools["assemble-look"]({"run_id": RUN, "key": KEY, "plan_result": settled, "results": {first: one}, "errors": {second: "超时"}})
    assert [item["id"] for item in whole["submission"]["items"]] == ["I1"]
    assert any("I2" in note and "失败" in note for note in whole["notes"])
    assert not whole["check"]["ok"]
    # Both written: the look is the plan with the items' text, checked as a whole.
    both = tools["settle-look"]({"key": KEY, "first_submission": {"key": KEY, "items": [lunch]}, "first_check": {"ok": True, "issues": []}})
    whole = tools["assemble-look"]({"run_id": RUN, "key": KEY, "plan_result": settled, "results": {first: one, second: both}, "errors": {}})
    assert [item["id"] for item in whole["submission"]["items"]] == ["I1", "I2"] and whole["check"]["ok"], whole["check"]["issues"]
    assert whole["submission"]["items"][1]["finding"] == lunch["finding"]
