"""Prompt files, the ``manyselves-pack`` commands and how packs sit beside YAML capabilities."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from manyselves.capabilities import add_packs
from manyselves.kernel.definitions import CapabilityCatalog
from manyselves.kernel.definitions.catalog import CapabilityCatalogError
from manyselves.packkit.cli import main as pack_cli
from manyselves.packkit.compiler.prompts import read_prompt
from manyselves.packkit.errors import Site
from manyselves.packkit.rules import rule

SITE = Site("prompt-test", 1)


@rule("PT-ONE", text="第一条规则。")
def _one(value: object, ctx: object):
    return []


@rule("PT-TWO", severity="soft", text="第二条规则。")
def _two(value: object, ctx: object):
    return []


def _prompt(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "p.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_rules_go_where_the_placeholder_is(tmp_path: Path) -> None:
    path = _prompt(tmp_path, "---\ndescription: 说明\n---\n# 目标\n第一段。\n\n第二段。\n\n# 要求\n"
                             "- 第一条，\n  接着写。〔PT-ONE〕\n{{rules}}\n- 最后一条。\n")
    prompt = read_prompt(path, (_one, _two), owner="x", site=SITE)

    assert prompt.description == "说明"
    assert prompt.objective == "第一段。\n\n第二段。"
    assert prompt.constraints == [
        "第一条，接着写。〔PT-ONE〕",
        "〔PT-ONE〕第一条规则。",
        "〔PT-TWO〕（只提示）第二条规则。",
        "最后一条。",
    ]


def test_without_a_placeholder_the_rules_come_last(tmp_path: Path) -> None:
    prompt = read_prompt(_prompt(tmp_path, "# 目标\n做。\n\n# 要求\n- 一条。\n"), (_one,), owner="x", site=SITE)

    assert prompt.description is None
    assert prompt.constraints == ["一条。", "〔PT-ONE〕第一条规则。"]


def test_a_program_check_is_named_by_its_rule(tmp_path: Path) -> None:
    path = _prompt(tmp_path, "# 目标\n做。\n\n# 要求\n- 程序会查长度。〔PT-ONE〕\n- 这一句只是要求。\n")

    assert read_prompt(path, (_one,), owner="x", site=SITE).constraints[0] == "程序会查长度。〔PT-ONE〕"


def test_a_placeholder_in_brackets_is_not_a_rule(tmp_path: Path) -> None:
    """One letter and a number in brackets shows a placeholder or a record, as a report prompt writes them."""

    path = _prompt(tmp_path, "# 目标\n做。\n\n# 要求\n- 数量写占位符，例如〔K-0031〕〔V-0012:对象〕。\n")

    assert read_prompt(path, (), owner="x", site=SITE).constraints == ["数量写占位符，例如〔K-0031〕〔V-0012:对象〕。"]


def test_new_writes_a_pack_that_checks_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "__init__.py").write_text("", encoding="utf-8")
    try:
        assert pack_cli(["new", "doc-check", "--root", "packs", "--tests", "packs_tests"]) == 0
        assert pack_cli(["new", "doc-check", "--root", "packs"]) == 1  # already there
        assert pack_cli(["check", "packs/doc_check"]) == 0
        assert "doc-check: 0 个错误，0 个警告" in capsys.readouterr().out
        assert pack_cli(["graph", "packs/doc_check"]) == 0
        graph = capsys.readouterr().out
        assert graph.startswith("flowchart TD") and "answer-item" in graph
        assert (tmp_path / "packs_tests" / "test_compile.py").read_text(encoding="utf-8").startswith(
            "from packs.doc_check.pack import PACK")
    finally:
        for name in [name for name in sys.modules if name.startswith("packs")]:
            del sys.modules[name]


def test_check_fails_on_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                 capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "__init__.py").write_text("", encoding="utf-8")
    try:
        assert pack_cli(["new", "worse", "--root", "broken", "--tests", "broken_tests"]) == 0
        prompt = tmp_path / "broken" / "worse" / "prompts" / "answer-item.md"
        prompt.write_text(prompt.read_text(encoding="utf-8").replace("# 目标", "# 背景"), encoding="utf-8")
        assert pack_cli(["check", "broken/worse"]) == 1
        captured = capsys.readouterr()
        assert "[PK019]" in captured.err and "worse: 1 个错误" in captured.out
    finally:
        for name in [name for name in sys.modules if name.startswith("broken")]:
            del sys.modules[name]


def test_a_directory_with_both_a_pack_and_a_capability_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "both").mkdir()
    (tmp_path / "both" / "pack.py").write_text("", encoding="utf-8")
    (tmp_path / "both" / "capability.yaml").write_text("", encoding="utf-8")

    with pytest.raises(CapabilityCatalogError, match="legacy.yaml"):
        add_packs(CapabilityCatalog(), tmp_path, "nowhere")


def test_test_checks_the_pack_then_wants_its_tests(capsys: pytest.CaptureFixture[str]) -> None:
    assert pack_cli(["test", "tests/packkit/fixtures/mini_pack"]) == 1
    out = capsys.readouterr().out
    assert "mini-review: 0 个错误" in out and "没有 tests/capabilities/mini_pack" in out
    with pytest.raises(SystemExit, match="找不到包 no_such_pack"):
        pack_cli(["test", "no_such_pack"])
