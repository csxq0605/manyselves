"""``manyselves-pack``: check, print and start packs (07 §3).

- ``check [pack ...]``: compile, check types, rules and prompts, compile a
  second time and compare (PK029), list the steps that still read and write
  the Run directory (PK028).  Without names, every pack under
  ``manyselves/capabilities``.  Exit 1 when there is an error.
- ``plan <pack> [--entry E] [--format tree|yaml]``: the compiled plan.
- ``graph <pack> [--entry E]``: a Mermaid flowchart of the plan.
- ``new <name> [--root DIR] [--tests DIR]``: the skeleton of a new pack.

A pack is named by its directory under ``manyselves/capabilities``, by a
directory or ``pack.py`` path, or by ``module:attribute``.
"""

from __future__ import annotations

import argparse
import importlib
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from .compiler import build, check_determinism
from .compiler.plan_view import mermaid, tree, yaml_text
from .errors import Diagnostic, PackDefinitionError
from .pack import Pack

CAPABILITIES = Path(__file__).resolve().parent.parent / "capabilities"


# -- finding a pack ---------------------------------------------------------------------------


def _module_of(directory: Path) -> str:
    directory = directory.resolve()
    bases = sorted({Path(entry or ".").resolve() for entry in sys.path}, key=lambda path: len(path.parts), reverse=True)
    namespace: str | None = None
    for base in bases:
        try:
            relative = directory.relative_to(base)
        except ValueError:
            continue
        if not relative.parts or not all(part.isidentifier() for part in relative.parts):
            continue
        if all((base / Path(*relative.parts[: index + 1]) / "__init__.py").exists()
               for index in range(len(relative.parts))):
            return ".".join(relative.parts)
        if namespace is None and base == Path.cwd().resolve():
            namespace = ".".join(relative.parts)  # a namespace package under the working directory
    if namespace is not None:
        return namespace
    sys.path.insert(0, str(directory.parent))
    return directory.name


def load_pack(name: str) -> Pack:
    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))
    attribute = None
    if ":" in name and not Path(name).exists():
        module_name, attribute = name.split(":", 1)
    else:
        path = Path(name)
        if path.is_dir() and (path / "pack.py").exists():
            module_name = f"{_module_of(path)}.pack"
        elif path.is_file() and path.suffix == ".py":
            module_name = f"{_module_of(path.parent)}.{path.stem}"
        else:
            module_name = f"manyselves.capabilities.{name.replace('-', '_')}.pack"
    module = importlib.import_module(module_name)
    if attribute is not None:
        found = getattr(module, attribute)
    else:
        found = getattr(module, "PACK", None)
        if not isinstance(found, Pack):
            found = next((value for value in vars(module).values() if isinstance(value, Pack)), None)
    if not isinstance(found, Pack):
        raise SystemExit(f"{module_name} 里没有 Pack")
    return found


def all_packs() -> list[str]:
    return sorted(path.parent.name for path in CAPABILITIES.glob("*/pack.py"))


# -- commands ---------------------------------------------------------------------------------


def check(names: Sequence[str]) -> int:
    names = list(names) or all_packs()
    if not names:
        print("没有新式包（manyselves/capabilities/*/pack.py）")
        return 0
    failed = False
    for name in names:
        diagnostics: list[Diagnostic] = []
        try:
            pack = load_pack(name)
        except PackDefinitionError as exc:
            diagnostics.extend(exc.diagnostics)
            pack = None
        if pack is not None:
            try:
                compiled = build(pack)
                diagnostics.extend(compiled.diagnostics)
                drift = check_determinism(pack)
                if drift is not None:
                    diagnostics.append(drift)
            except PackDefinitionError as exc:
                diagnostics.extend(exc.diagnostics)
        order = {"error": 0, "warning": 1, "info": 2}
        diagnostics.sort(key=lambda item: (order[item.level], item.code))
        for diagnostic in diagnostics:
            print(diagnostic.render(), file=sys.stderr)
        errors = sum(item.level == "error" for item in diagnostics)
        warnings = sum(item.level == "warning" for item in diagnostics)
        label = pack.id if pack is not None else name
        print(f"{label}: {errors} 个错误，{warnings} 个警告")
        failed = failed or errors > 0
    return 1 if failed else 0


def plan(name: str, entry: str | None, format_: str) -> int:
    compiled = build(load_pack(name))
    sys.stdout.write(yaml_text(compiled, entry) if format_ == "yaml" else tree(compiled, entry))
    return 0


def graph(name: str, entry: str | None) -> int:
    sys.stdout.write(mermaid(build(load_pack(name)), entry))
    return 0


_TEMPLATES = {
    "__init__.py": "",
    "pack.py": '''from manyselves.packkit import Pack

from .flows import {flow}
from .roles import RESULT, WORKER

PACK = Pack(
    id="{id}",
    version="0.1.0",
    description="{description}",
    entrypoints=[{flow}],
    agents=[WORKER],
    outputs=[RESULT],
)
''',
    "types.py": '''"""What the steps of {id} pass to each other."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Request(BaseModel):
    """What a person gives to start a Run."""

    text: str = Field(min_length=1)


class Item(BaseModel):
    key: str
    text: str


class Items(BaseModel):
    items: list[Item]


class Answer(BaseModel):
    """The model's answer for one item."""

    key: str = Field(description="照抄")
    answer: str


class Result(BaseModel):
    lines: list[str]
    failed: list[str]
''',
    "roles.py": '''from manyselves.packkit import Agent, Output

from .types import Result

WORKER = Agent("{agent}", instructions="agents/{agent}.md")
RESULT = Output("{id}-result", label="结果", type=Result)
''',
    "tools.py": '''"""Tools the model may call while it answers (``@tool``); none yet."""
''',
    "steps.py": '''from manyselves.packkit import Checked, Keyed, step

from .domain import items as domain_items
from .types import Answer, Items, Request, Result


@step
def split_items(request: Request) -> Items:
    """One item per line of the request."""

    return Items.model_validate({{"items": domain_items.split(request.text)}})


@step
def collect(answers: Keyed[Checked[Answer]], failed: Keyed[str]) -> Result:
    """One line per answered item; the items that got no answer."""

    lines = [f"{{key}}: {{item.value.answer}}" for key, item in sorted(answers.items())]
    return Result(lines=lines, failed=sorted(failed))
''',
    "rules.py": '''from manyselves.packkit import RuleContext, rule

from .types import Answer


@rule("{prefix}-KEY", text="key 照抄这一项的 key。")
def key_copied(answer: Answer, ctx: RuleContext):
    if answer.key != ctx.inputs["item"].key:
        yield "key 和这一项的不同"
''',
    "model_steps.py": '''from manyselves.packkit import model_step

from .roles import WORKER
from .rules import key_copied
from .types import Answer, Item


@model_step(agent=WORKER, prompt="prompts/answer-item.md", rules=[key_copied], fix_rounds=1)
def answer_item(item: Item) -> Answer:
    """Answer one item."""
''',
    "flows.py": '''from manyselves.packkit import each, flow, publish

from .model_steps import answer_item
from .roles import RESULT
from .steps import collect, split_items
from .types import Request, Result


@flow
def {flow}(request: Request) -> Result:
    """Answer every item of the request."""

    items = split_items(request)
    answered = each(items.items, answer_item, key="key", concurrency=4)
    result = collect(answers=answered.results, failed=answered.errors)
    publish(RESULT, result)
    return result
''',
    "domain/__init__.py": '''"""Plain domain code: no packkit here, so it can be tested and reused alone."""
''',
    "domain/items.py": '''def split(text: str) -> list[dict[str, str]]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return [{{"key": f"i{{index}}", "text": line}} for index, line in enumerate(lines, start=1)]
''',
    "agents/{agent}.md": '''---
description: 逐项作答
---
你是作答人。只凭给你的材料作答，不补材料没有的事实。
''',
    "prompts/answer-item.md": '''---
description: 回答一项
---
# 目标
回答 input 这一项，交 key 和答案。

# 要求
- key 照抄这一项的 key。〔{prefix}-KEY〕
{{{{rules}}}}
''',
}

_TEST_TEMPLATE = '''from {module}.pack import PACK
from manyselves.packkit.compiler import build


def test_compiles() -> None:
    compiled = build(PACK)
    assert not [item for item in compiled.diagnostics if item.level == "error"]
'''


def new(name: str, root: Path, tests: Path | None, source: str | None) -> int:
    package = name.replace("-", "_")
    pack_id = package.replace("_", "-")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", package):
        print(f"包名 {name} 不合格式（小写字母、数字、下划线或连字符）", file=sys.stderr)
        return 1
    target = root / package
    if target.exists():
        print(f"{target} 已存在", file=sys.stderr)
        return 1
    if source is not None:
        origin = load_pack(source)
        import shutil

        shutil.copytree(origin.root, target, ignore=shutil.ignore_patterns("__pycache__"))
        pack_file = target / "pack.py"
        pack_file.write_text(pack_file.read_text(encoding="utf-8").replace(f'"{origin.id}"', f'"{pack_id}"'),
                             encoding="utf-8")
    else:
        values = {
            "id": pack_id,
            "flow": package if package != "flows" else "run",
            "agent": f"{pack_id}-worker",
            "prefix": "".join(part[0] for part in pack_id.split("-")).upper().ljust(2, "X"),
            "description": f"{pack_id}（新包，请改写这句说明）",
        }
        for relative, text in _TEMPLATES.items():
            path = target / relative.format(**values)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.format(**values), encoding="utf-8")
    test_dir = tests if tests is not None else Path("tests/capabilities") / package
    if not test_dir.exists():
        test_dir.mkdir(parents=True)
        module = _module_of(target)
        (test_dir / "test_compile.py").write_text(_TEST_TEMPLATE.format(module=module), encoding="utf-8")
    print(f"已生成 {target}，测试在 {test_dir}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="manyselves-pack", description="检查、打印、新建能力包")
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="编译并检查包")
    check_parser.add_argument("packs", nargs="*")
    plan_parser = commands.add_parser("plan", help="打印编译出的计划")
    plan_parser.add_argument("pack")
    plan_parser.add_argument("--entry")
    plan_parser.add_argument("--format", choices=("tree", "yaml"), default="tree")
    graph_parser = commands.add_parser("graph", help="输出 Mermaid 流程图")
    graph_parser.add_argument("pack")
    graph_parser.add_argument("--entry")
    new_parser = commands.add_parser("new", help="生成新包的骨架")
    new_parser.add_argument("name")
    new_parser.add_argument("--root", type=Path, default=CAPABILITIES)
    new_parser.add_argument("--tests", type=Path)
    new_parser.add_argument("--from", dest="source")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return check(args.packs)
        if args.command == "plan":
            return plan(args.pack, args.entry, args.format)
        if args.command == "graph":
            return graph(args.pack, args.entry)
        return new(args.name, args.root, args.tests, args.source)
    except PackDefinitionError as exc:
        for diagnostic in exc.diagnostics:
            print(diagnostic.render(), file=sys.stderr)
        return 1
    except KeyError as exc:
        print(exc.args[0] if exc.args else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
