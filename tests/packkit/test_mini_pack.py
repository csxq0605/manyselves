"""The smallest pack, compiled and run: two steps, a model step with rules, each, when (09 S1)."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities import add_packs
from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import CapabilityCatalog, DefinitionKind
from manyselves.packkit.cli import main as pack_cli
from manyselves.packkit.compiler import METHOD_MAP_FILE, build, check_determinism
from manyselves.packkit.compiler.plan_view import tree, yaml_text
from manyselves.runtime.capability_binding import load_runtime_bindings
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop
from tests.packkit.fixtures.mini_pack.pack import PACK

FIXTURE = Path(__file__).parent / "fixtures" / "mini_pack"
DOCUMENT = "水泵每天运行八小时。夜里也开。第三句。"


def test_the_plan_is_the_one_written_down(capsys: pytest.CaptureFixture[str]) -> None:
    compiled = build(PACK)

    assert compiled.diagnostics == []
    assert list(compiled.plans) == ["review-claims"]
    assert pack_cli(["plan", "tests.packkit.fixtures.mini_pack.pack:PACK", "--format", "yaml"]) == 0
    assert capsys.readouterr().out == (FIXTURE / "expected.yaml").read_text(encoding="utf-8")
    assert check_determinism(PACK) is None
    assert yaml_text(compiled) == yaml_text(build(PACK))


def test_the_tree_shows_each_call_where_it_is_written() -> None:
    lines = [line.rstrip() for line in tree(build(PACK)).splitlines()]

    assert [re.sub(r"(?<=[^\s│]) {2,}", "  ", line) for line in lines] == [
        "review-claims  flows.py:9",
        "├─ split-claims  step  flows.py:13",
        "├─ when request.mode == 'quick'  flows.py:14",
        "│  ├─ then  (只取值)",
        "│  └─ else",
        "│     └─ each split-claims.claims → judge-claim  key=key ×2  flows.py:25",
        "│        └─ judge-claim  model [judge-claim--conversation]  rules MC-QUOTE MC-KEY(soft) fix×1 flows.py:25",
        "├─ summarize  step  flows.py:19",
        "└─ publish claim-review  flows.py:20",
    ]


def test_the_method_map_names_each_stage_and_its_actions() -> None:
    method = build(PACK).method_maps["review-claims"]

    assert list(method["stages"]) == [
        "review-claims/prepare",
        "review-claims/split-claims",
        "review-claims/when-1",
        "review-claims/judge-claim",
        "review-claims/summarize",
        "review-claims/publish-claim-review",
        "review-claims/judge-claim[*]/judge-claim",
    ]
    stages = method["stages"]
    assert stages["review-claims/prepare"]["label"] == "启动准备：文件里至少要有一句话"
    assert stages["review-claims/when-1"]["kind"] == "when"
    assert stages["review-claims/when-1"]["source"] == "flows.py:14"
    assert stages["review-claims/summarize"]["inputs"] == {"verdicts": "when-1--out-0", "failed": "when-1--out-1"}
    model = stages["review-claims/judge-claim[*]/judge-claim"]
    assert model["kind"] == "model"
    assert "mini-review/review-claims--judge-claim#judge-claim--settle" in model["actionIds"]
    # Every action of the entry and its each child belongs to a stage.
    assert method["actions"]["review-claims#judge-claim"] == "review-claims/judge-claim"
    owned = {action for stage in stages.values() for action in stage["actionIds"]}
    assert set(method["actions"]) == owned


class Reviewer:
    """c1 holds; c2 quotes words the claim does not have, then fixes them; c3 never submits."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str | None]] = []

    def __call__(self, message: Any) -> tuple[Any, ...]:
        found = re.search(r'<task id="([^"]+)">', message.content)
        if found is None:
            return ("say", "")
        task = found.group(1)
        key = re.search(r'"key":\s*"(c\d)"', message.content)
        self.asked.append((task, key.group(1) if key else None))
        if task == "judge-claim":
            if key and key.group(1) == "c1":
                return ("submit", [{"key": "c1", "holds": True, "quote": "水泵每天运行八小时"}])
            if key and key.group(1) == "c2":
                return ("submit", [{"key": "c2", "holds": False, "quote": "瞎编的"}])
            return ("say", "")
        if task == "judge-claim--fix":
            return ("submit", [{"key": "c2", "holds": False, "quote": "夜里也开"}])
        raise AssertionError(task)


def _binding(workspace: Path, bus: MessageBus, script: Any):
    services = RuntimeServicesView(workspace=workspace, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    return PACK(workspace=workspace, services=services, loop_builder=lambda **kwargs: ScriptedLoop(bus, script, kwargs))


async def _run(workspace: Path, script: Any, request: dict[str, Any]) -> tuple[Any, str]:
    bus = MessageBus()
    binding = _binding(workspace, bus, script)
    task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(UUID("60000000-0000-4000-8000-000000000001"), "review-claims", request)
        return binding, accepted["run_id"]
    finally:
        await binding.close()
        bus.shutdown()
        await task


def _published(binding: Any, run_id: str) -> dict[str, Any]:
    return {item["id"]: item["value"] for item in binding.get_outputs(run_id)["outputs"]}


async def test_a_run_fixes_what_the_rules_send_back_and_lists_what_got_no_answer(tmp_path: Path) -> None:
    reviewer = Reviewer()
    binding, run_id = await _run(tmp_path, reviewer, {"document": DOCUMENT})

    assert binding.get_run(run_id)["run"]["status"] == "completed"
    assert _published(binding, run_id)["claim-review"] == {
        "lines": ["c1: 成立（水泵每天运行八小时）", "c2: 不成立（夜里也开）（修过）"],
        "failed": ["c3"],
    }
    # Only c2 was sent back, once, in its own conversation.
    assert sorted(item for item in reviewer.asked if item[0] == "judge-claim") == [
        ("judge-claim", "c1"), ("judge-claim", "c2"), ("judge-claim", "c3")]
    assert [item for item in reviewer.asked if item[0] == "judge-claim--fix"] == [("judge-claim--fix", None)]
    run_dir = tmp_path / "Work" / "runs" / run_id
    method = json.loads((run_dir / METHOD_MAP_FILE).read_text(encoding="utf-8"))
    assert method["entry"] == "review-claims" and method["pack"] == "mini-review"


async def test_a_quick_run_asks_no_model(tmp_path: Path) -> None:
    reviewer = Reviewer()
    binding, run_id = await _run(tmp_path, reviewer, {"document": DOCUMENT, "mode": "quick"})

    assert binding.get_run(run_id)["run"]["status"] == "completed"
    assert _published(binding, run_id)["claim-review"] == {"lines": [], "failed": []}
    assert reviewer.asked == []


async def test_the_start_preparation_turns_a_bad_request_away(tmp_path: Path) -> None:
    bus = MessageBus()
    binding = _binding(tmp_path, bus, Reviewer())
    with pytest.raises(ValueError, match="没有一句完整的话"):
        await binding.start(UUID("60000000-0000-4000-8000-000000000002"), "review-claims", {"document": "。。"})
    await binding.close()


def test_a_pack_is_found_next_to_yaml_capabilities_and_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "found_packs"
    shutil.copytree(FIXTURE, root / "mini", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    catalog = CapabilityCatalog()
    try:
        add_packs(catalog, root, "found_packs")
        loaded = catalog.require("mini-review")
        assert loaded.registry.get(DefinitionKind.TASK, "judge-claim") is not None
        assert loaded.definition.runtime == "found_packs.mini.pack:PACK"
        services = RuntimeServicesView(workspace=tmp_path, bus=MessageBus(), active_provider=object(),
                                       agent_defaults=AgentDefaults(), global_knowledge_root=None)
        bindings = load_runtime_bindings(catalog, workspace=tmp_path, services=services)
        assert bindings.require("mini-review").capability_id == "mini-review"
    finally:
        for name in [name for name in sys.modules if name.startswith("found_packs")]:
            del sys.modules[name]


def test_a_start_notes_which_version_of_a_source_run_it_used(tmp_path: Path) -> None:
    from manyselves.packkit import StartContext
    from manyselves.packkit.pack import SOURCES_FILE

    runs = tmp_path / "Work" / "runs"
    (runs / "source" / "versions" / "v1").mkdir(parents=True)
    (runs / "other").mkdir(parents=True)
    ctx = StartContext(run_id="this", entry="review", workspace=tmp_path, run_dir=runs / "this")

    assert ctx.use_run("source") == 2
    assert ctx.use_run("other") == 1
    assert json.loads((runs / "this" / SOURCES_FILE).read_text(encoding="utf-8")) == {"other": 1, "source": 2}

    (runs / "source" / "versions" / "v2").mkdir()
    assert ctx.use_run("source") == 3
    assert json.loads((runs / "this" / SOURCES_FILE).read_text(encoding="utf-8")) == {"other": 1, "source": 3}


def test_a_frozen_copy_keeps_the_version_noted_before(tmp_path: Path) -> None:
    from manyselves.packkit import StartContext
    from manyselves.packkit.pack import SOURCES_FILE

    runs = tmp_path / "Work" / "runs"
    (runs / "source").mkdir(parents=True)
    this = runs / "this"
    first = StartContext(run_id="this", entry="report", workspace=tmp_path, run_dir=this)
    assert first.use_run("source", frozen=True) == 1

    # The source runs again, then this Run is executed again in place: its copy was kept.
    (runs / "source" / "versions" / "v1").mkdir(parents=True)
    (this / "versions" / "v1").mkdir(parents=True)
    (this / SOURCES_FILE).rename(this / "versions" / "v1" / SOURCES_FILE)
    again = StartContext(run_id="this", entry="report", workspace=tmp_path, run_dir=this, again=True)
    assert again.use_run("source", frozen=True) == 1
    assert again.use_run("source") == 2
    assert json.loads((this / SOURCES_FILE).read_text(encoding="utf-8")) == {"source": 2}

    # A version that noted nothing (started before sources were noted): nothing is guessed.
    (this / "versions" / "v2").mkdir()
    (this / SOURCES_FILE).unlink()
    assert again.use_run("source", frozen=True) is None
    assert not (this / SOURCES_FILE).exists()
