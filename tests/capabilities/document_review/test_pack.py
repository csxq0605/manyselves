"""The pack as the compiler and the catalog see it: no errors, the flow of the spec (06 §8), found by the app."""

import re

from manyselves.capabilities import load_builtin_capability_catalog
from manyselves.capabilities.document_review.pack import PACK
from manyselves.kernel.definitions import DefinitionKind
from manyselves.packkit.cli import main as pack_cli
from manyselves.packkit.compiler import build
from manyselves.packkit.compiler.plan_view import tree


def test_the_pack_checks_without_errors():
    assert pack_cli(["check", "document_review"]) == 0


def test_the_plan_is_the_flow_of_the_spec():
    lines = [re.sub(r"(?<=[^\s│]) {2,}", "  ", line.rstrip()) for line in tree(build(PACK)).splitlines()]
    assert lines == [
        "document-review  flows.py:29",
        "├─ load-document  step  flows.py:32",
        "├─ conversation reading = document-reviewer / reading  flows.py:35",
        "├─ read-document  model [reading]  flows.py:36",
        "├─ each request.checklist → check-item  key=id ×5  flows.py:37",
        "│  ├─ fork conversation ← fork_from / check  flows.py:37",
        "│  └─ check-item  model [conversation]  rules CR-ID CR-QUOTE CR-BASIS CR-SEARCHED(soft) fix×1 flows.py:37",
        "├─ adopted  step  flows.py:40",
        "├─ fork review ← reading / review  flows.py:40",
        "├─ review-findings  model [review]  rules RV-ITEMS fix×1  flows.py:40",
        "├─ notes-on-judged  step  flows.py:41",
        "├─ each notes-on-judged → rework ×5  flows.py:42",
        "│  ├─ resume judged-in = document-reviewer / check  flows.py:25",
        "│  └─ revise-finding  model [judged-in]  rules CR-ID CR-QUOTE CR-BASIS CR-SEARCHED(soft) fix×0 flows.py:26",
        "├─ build-report  step  flows.py:44",
        "├─ when request.signoff.truthy()  flows.py:48",
        "│  ├─ then",
        "│  │  ├─ publish review-report  flows.py:55",
        "│  │  ├─ ask review-signoff  flows.py:56",
        "│  │  └─ signed  step  flows.py:56",
        "│  └─ else  (只取值)",
        "└─ publish review-report  flows.py:49",
    ]
    rework = next(action for action in build(PACK).actions["document-review"] if action["id"] == "rework")
    assert rework["where"] == [{"field": "severity", "operator": "eq", "value": "blocking"}]


def test_rules_without_fix_rounds_only_check():
    compiled = build(PACK)
    tasks = {definition.id for definition in compiled.registry.all(DefinitionKind.TASK)}
    assert {"check-item", "check-item--fix", "revise-finding"} <= tasks
    assert "revise-finding--fix" not in tasks
    assert not [name for name in compiled.workflows if name.endswith("revise-finding--round")]


def test_the_app_finds_it_beside_the_yaml_checklist_review():
    catalog = load_builtin_capability_catalog()
    ids = {loaded.definition.id for loaded in catalog.all()}
    assert {"document-review", "checklist-review"} <= ids
