"""replay, why and compare on runs of the mini pack (09 S5, 07 §3)."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from manyselves.packkit.cli import main as pack_cli
from manyselves.packkit.replay import compare_runs, copy_run, replay_run, why
from manyselves.packkit.testing import FlowRun, rerun_flow, run_flow
from manyselves.runtime.artifacts.content_store import ContentAddressedStore
from manyselves.runtime.context_budget import DEFAULT_CONTEXT_WINDOW, provider_context_window
from tests.packkit.fixtures.mini_pack.pack import PACK
from tests.packkit.test_flowtest import DOCUMENT, FIXTURE, _model

PACK_PATH = "tests.packkit.fixtures.mini_pack.pack:PACK"


def _run(workspace: Path, pack: Any = PACK, request: dict[str, Any] | None = None) -> FlowRun:
    return asyncio.run(run_flow(pack, "review-claims", request or {"document": DOCUMENT}, model=_model(),
                                workspace=workspace))


@pytest.fixture
def edited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, Any]]:
    """The mini pack copied as ``edited_mini``, and a loader that edits a rule's text and reloads it."""

    source = tmp_path / "src" / "edited_mini"
    shutil.copytree(FIXTURE, source, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.syspath_prepend(str(tmp_path / "src"))

    def forget() -> None:
        for name in [name for name in sys.modules if name.startswith("edited_mini")]:
            del sys.modules[name]

    def edit() -> Any:
        rules = source / "rules.py"
        rules.write_text(rules.read_text(encoding="utf-8").replace("一字不改地摘。", "一字不改地摘，不加引号。"),
                         encoding="utf-8")
        forget()
        return importlib.import_module("edited_mini.pack").PACK

    try:
        yield importlib.import_module("edited_mini.pack").PACK, edit
    finally:
        forget()


def test_a_copy_executed_again_unchanged_replays_every_step_and_turn(tmp_path: Path) -> None:
    run = _run(tmp_path / "ws")

    report = replay_run(tmp_path / "ws", run.run_id, into=tmp_path / "copy", factory=PACK)

    assert report.status == "completed" and report.version == 2
    assert report.differences == []
    # c3 got no answer the first time, so it is asked again; that is not a turn the replay needs a model for.
    assert report.asked == ["judge-claim"] and report.failed_before == ["judge-claim"]
    assert report.needs_model == []
    # A replayed turn leaves the conversation as a live one does, so the steps given it are replayed too.
    assert report.executed_steps == []
    assert sorted(report.replayed_steps) == sorted(
        ["split-claims", "judge-claim--check", "judge-claim--settle", "judge-claim--check", "check",
         "judge-claim--settle", "summarize"])
    assert sorted(report.replayed_turns) == ["fix", "judge-claim", "judge-claim"]
    # The workspace itself is untouched.
    assert not (tmp_path / "ws" / "Work" / "runs" / run.run_id / "versions").exists()


def test_the_stand_in_holds_any_request_so_a_large_recorded_turn_is_replayed(tmp_path: Path) -> None:
    # A Run's model may have held more than the default window; the stand-in sends nothing and
    # must not turn such a turn away before its record is looked up.
    run = _run(tmp_path / "ws")
    seen: dict[str, Any] = {}

    def factory(**options: Any) -> Any:
        seen["services"] = options["services"]
        return PACK(**options)

    report = replay_run(tmp_path / "ws", run.run_id, into=tmp_path / "copy", factory=factory)

    services = seen["services"]
    assert provider_context_window(services.agent_defaults, services.active_provider) > 10 * DEFAULT_CONTEXT_WINDOW
    assert report.needs_model == [] and report.differences == []


def test_the_copy_keeps_the_content_store_and_the_links_into_it_but_no_other_run(tmp_path: Path) -> None:
    # A Run whose frozen inputs are links into the workspace's content store, under a trusted handle
    # (as distribution's are).
    workspace = tmp_path / "ws"
    (workspace / "Inputs").mkdir(parents=True)
    (workspace / "Inputs/table.xlsx").write_text("表格", encoding="utf-8")
    (workspace / "Work").mkdir()
    (workspace / "Work/manifest.json").write_text("{}", encoding="utf-8")
    store = ContentAddressedStore(workspace)
    handle = store.issue_trusted_handle(store.ingest_file(workspace / "Inputs/table.xlsx"), lineage_id="run-input:r1")
    store.link_trusted_view(handle, workspace / "Work/runs/r1/frozen-project/Inputs/table.xlsx")
    (workspace / "Work/runs/r2").mkdir()

    copy = copy_run(workspace, "r1", into=tmp_path / "copy")

    link = copy / "Work/runs/r1/frozen-project/Inputs/table.xlsx"
    assert link.is_symlink() and link.read_text(encoding="utf-8") == "表格"
    assert link.resolve().is_relative_to(copy.resolve())
    assert (copy / "Work/manifest.json").is_file() and (copy / "Inputs/table.xlsx").is_file()
    assert sorted(path.name for path in (copy / "Work/runs").iterdir()) == ["r1"]
    # The copied blob is a new file: its handle is bound to it, and the workspace's is left as it was.
    copied = ContentAddressedStore(copy)
    assert copied.resolve_trusted_handle(copied.load_trusted_handle(handle.manifest_ref)) == link.resolve()
    assert store.resolve_trusted_handle(store.load_trusted_handle(handle.manifest_ref)) == (
        workspace / handle.relative_path
    ).resolve()


def test_the_copy_refuses_a_blob_whose_content_changed(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    (workspace / "Inputs").mkdir(parents=True)
    (workspace / "Inputs/table.xlsx").write_text("表格", encoding="utf-8")
    store = ContentAddressedStore(workspace)
    handle = store.issue_trusted_handle(store.ingest_file(workspace / "Inputs/table.xlsx"), lineage_id="run-input:r1")
    (workspace / "Work/runs/r1").mkdir(parents=True)
    blob = workspace / handle.relative_path
    blob.chmod(0o644)
    blob.write_text("改过", encoding="utf-8")

    with pytest.raises(ValueError, match="SHA-256"):
        copy_run(workspace, "r1", into=tmp_path / "copy")


def test_the_command_exits_0_when_no_turn_needs_the_model(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _run(tmp_path / "ws")

    assert pack_cli(["replay", run.run_id, "--workspace", str(tmp_path / "ws"), "--pack", PACK_PATH]) == 0
    out = capsys.readouterr().out
    assert "要调模型的回合：没有" in out and "交付和记录：与原来相同" in out


def test_after_a_rule_changes_the_command_exits_2_and_lists_the_turns(
        tmp_path: Path, edited: tuple[Any, Any], capsys: pytest.CaptureFixture[str]) -> None:
    first, edit = edited
    run = _run(tmp_path / "ws", first)
    edit()

    assert pack_cli(["replay", run.run_id, "--workspace", str(tmp_path / "ws"), "--pack", "edited_mini.pack:PACK"]) == 2
    out = capsys.readouterr().out
    assert "要调模型的回合：judge-claim、judge-claim" in out


def test_without_turn_records_the_saved_conversations_answer(tmp_path: Path) -> None:
    run = _run(tmp_path / "ws")
    shutil.rmtree(run.run_dir / "agent-memo")

    report = replay_run(tmp_path / "ws", run.run_id, into=tmp_path / "copy", factory=PACK)

    assert report.replayed_turns == []
    assert sorted(report.from_transcript) == ["judge-claim", "judge-claim", "judge-claim--fix"]
    assert report.needs_model == [] and report.differences == [] and report.executed_steps == []

    # Without them as well, every turn would need the model.
    bare = replay_run(tmp_path / "ws", run.run_id, into=tmp_path / "bare", factory=PACK, transcripts=False)
    assert bare.needs_model == ["judge-claim", "judge-claim"]


def test_why_names_what_changed(tmp_path: Path, edited: tuple[Any, Any]) -> None:
    first_pack, edit = edited
    first = _run(tmp_path / "ws", first_pack)
    again = asyncio.run(rerun_flow(dataclasses.replace(first, pack=edit()), model=_model()))
    workspace, run_id = tmp_path / "ws", again.run_id

    assert "split-claims：程序步骤，1 次从第 1 版的记录重放" in why(workspace, run_id, "split-claims")
    answer = why(workspace, run_id, "judge-claim")
    for key in ("c1", "c2", "c3"):
        assert f"judge-claim[{key}]：模型回合" in answer
    assert "judge-claim[c1]：模型回合，重新问了模型，因为它的任务消息（说明、要求、输入）变了。" in answer
    assert "这一版没有完成" in why(workspace, run_id, "judge-claim[c3]")
    # The check imports the rules, so its code changed; summarize is a pure step whose own input
    # did not change, so it replays although a step before it ran (runtime S2).
    assert "因为它的代码变了" in why(workspace, run_id, "judge-claim--check")
    assert "summarize：程序步骤，1 次从第 1 版的记录重放" in why(workspace, run_id, "summarize")
    assert "这一版没有执行到它" in why(workspace, run_id, "no-such-call")


def test_compare_finds_two_runs_alike_and_tells_a_different_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one = _run(tmp_path / "one")
    two = _run(tmp_path / "two")
    quick = _run(tmp_path / "quick", request={"document": DOCUMENT, "mode": "quick"})

    assert compare_runs(tmp_path / "one", one.run_id, two.run_id, other_workspace=tmp_path / "two") == []
    assert compare_runs(tmp_path / "one", one.run_id, quick.run_id, other_workspace=tmp_path / "quick") != []
    assert pack_cli(["compare", one.run_id, two.run_id, "--workspace", str(tmp_path / "one"),
                     "--other-workspace", str(tmp_path / "two")]) == 0
    assert "两次运行做的事相同" in capsys.readouterr().out
    assert pack_cli(["compare", one.run_id, quick.run_id, "--workspace", str(tmp_path / "one"),
                     "--other-workspace", str(tmp_path / "quick")]) == 1
