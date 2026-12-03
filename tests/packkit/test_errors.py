"""Every PK code, triggered by a small pack written for it (03 §7.1).

Each case writes a pack into a temporary package: a working base, with one
file changed or a few lines added.  A ``# <PKxxx>`` mark on a line says
where the report must point (the line itself, or the decorator above it).
"""

from __future__ import annotations

import importlib
import itertools
import textwrap
from pathlib import Path

import pytest

from manyselves.packkit.compiler import build, check_determinism
from manyselves.packkit.errors import LEVELS, Diagnostic, PackDefinitionError

BODY = """\
    items = split(request)
    answered = each(items.items, answer, key="key")
    result = collect(answers=answered.results)
    publish(OUT, result)
    return result
"""

FLOWS = """\
from manyselves.packkit import *  # noqa: F403
from .model_steps import *  # noqa: F403
from .roles import *  # noqa: F403
from .steps import *  # noqa: F403
from .types import *  # noqa: F403
{extra}

@flow
def main(request: Request) -> Result:
    \"\"\"Answer every line.\"\"\"
{body}"""

PACK = """\
from manyselves.packkit import Pack
from .flows import *  # noqa: F403
from .roles import AGENT, OUT

PACK = Pack(id={id!r}, version="0.1.0", description="kit", entrypoints=[{entry}], agents=[AGENT], outputs=[OUT]{more})
"""

BASE = {
    "__init__.py": "",
    "types.py": """\
from __future__ import annotations

from pydantic import BaseModel

from manyselves.packkit import Stored


class Request(BaseModel):
    text: str
    mode: str = "full"


class Item(BaseModel):
    key: str
    text: str


class Items(BaseModel):
    items: list[Item]


class Answer(BaseModel):
    key: str
    answer: str


class Result(BaseModel):
    lines: list[str]


class Other(BaseModel):
    n: int


class Base(Stored):
    n: int
""",
    "roles.py": """\
from manyselves.packkit import Agent, Output

from .types import Result

AGENT = Agent("kit-agent", instructions="agents/kit-agent.md")
OUT = Output("kit-result", label="结果", type=Result)
""",
    "agents/kit-agent.md": "---\ndescription: 作答\n---\n你是作答人。\n",
    "prompts/answer.md": "---\ndescription: 回答一项\n---\n# 目标\n回答这一项。\n\n# 要求\n- key 照抄。〔KIT-KEY〕\n{{rules}}\n",
    "rules.py": """\
from manyselves.packkit import RuleContext, rule

from .types import Answer, Other


@rule("KIT-KEY", text="key 照抄。")
def key_copied(answer: Answer, ctx: RuleContext):
    if answer.key != ctx.inputs["item"].key:
        yield "key 不同"
""",
    "steps.py": """\
from manyselves.packkit import Checked, Keyed, step

from .types import Answer, Base, Item, Items, Other, Request, Result


@step
def split(request: Request) -> Items:
    \"\"\"One item per line.\"\"\"
    return Items(items=[Item(key=f"i{n}", text=line) for n, line in enumerate(request.text.splitlines())])


@step
def collect(answers: Keyed[Checked[Answer]]) -> Result:
    \"\"\"One line per answer.\"\"\"
    return Result(lines=[item.value.answer for item in answers.values()])
""",
    "model_steps.py": """\
from manyselves.packkit import model_step

from .roles import AGENT
from .rules import *  # noqa: F403
from .types import Answer, Base, Item, Other


@model_step(agent=AGENT, prompt="prompts/answer.md", rules=[key_copied], fix_rounds=1)
def answer(item: Item) -> Answer:
    \"\"\"Answer one item.\"\"\"
""",
}

_COUNTER = itertools.count()


def write(root: Path, *, body: str = BODY, extra: str = "", files: dict[str, str] | None = None,
          append: dict[str, str] | None = None, pack_id: str = "kit", entry: str = "main", more: str = "") -> str:
    name = f"kit_case_{next(_COUNTER)}"
    package = root / name
    sources = dict(BASE)
    sources["flows.py"] = FLOWS.format(extra=textwrap.dedent(extra), body=body)
    sources["pack.py"] = PACK.format(id=pack_id, entry=entry, more=more)
    for path, text in (append or {}).items():
        sources[path] = sources[path] + "\n\n" + textwrap.dedent(text)
    sources.update(files or {})
    for path, text in sources.items():
        if text is None:
            continue
        target = package / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return name


def diagnose(root: Path, name: str) -> list[Diagnostic]:
    try:
        module = importlib.import_module(f"{name}.pack")
        compiled = build(module.PACK)
        found = list(compiled.diagnostics)
        drift = check_determinism(module.PACK)
        if drift is not None:
            found.append(drift)
        return found
    except PackDefinitionError as exc:
        return list(exc.diagnostics)


def _marked(root: Path, name: str, code: str) -> tuple[str, int] | None:
    for path in sorted((root / name).rglob("*")):
        if path.is_file() and path.suffix in (".py", ".md"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if f"<{code}>" in line:
                    return path.name, number
    return None


CASES: dict[str, dict] = {
    "PK001": {"append": {"steps.py": """\
        @step
        def shout(request: Request):  # <PK001>
            return None
        """}, "body": "    shout(request)\n" + BODY},
    "PK002": {"append": {"steps.py": """\
        @step
        def loose(request) -> Items:  # <PK002>
            return Items(items=[])
        """}, "body": "    loose(request)\n" + BODY},
    "PK003": {"body": "    split(request, call_id=\"twice\")\n    split(request, call_id=\"twice\")  # <PK003>\n" + BODY},
    "PK004": {"files": {"other_types.py": """\
from pydantic import BaseModel


class Answer(BaseModel):
    n: int
""", "types.py": BASE["types.py"].replace("class Answer(BaseModel):", "class Answer(BaseModel):  # <PK004>")}, "append": {"steps.py": """\
        from .other_types import Answer as Counted


        @step
        def count(request: Request) -> Counted:
            return Counted(n=1)
        """}, "body": "    count(request)\n" + BODY},
    "PK005": {"append": {"rules.py": """\
        @rule("bad-id", text="x")  # <PK005>
        def bad_rule(answer: Answer, ctx: RuleContext):
            return []
        """}},
    "PK006": {"append": {"rules.py": """\
        @rule("KIT-UNUSED", text="x")  # <PK006>
        def unused_rule(answer: Answer, ctx: RuleContext):
            return []
        """}},
    "PK007": {"append": {"rules.py": """\
        @rule("KIT-OTHER", text="x")
        def other_rule(other: Other, ctx: RuleContext):
            return []
        """}, "files": {"model_steps.py": BASE["model_steps.py"].replace(
        "rules=[key_copied]", "rules=[key_copied, other_rule]")}},
    "PK008": {"files": {"prompts/answer.md": BASE["prompts/answer.md"].replace(
        "- key 照抄。〔KIT-KEY〕", "- key 照抄。〔KIT-KEY〕\n- 答案要短。〔KIT-NOPE〕")}},
    "PK009": {"files": {"prompts/answer.md": BASE["prompts/answer.md"].replace(
        "- key 照抄。〔KIT-KEY〕", "- key 照抄。〔KIT-KEY〕\n- 程序会核对答案长度。")}},
    "PK010": {"body": "    if request.mode:  # <PK010>\n        pass\n" + BODY},
    "PK011": {"body": "    split()  # <PK011>\n" + BODY},
    "PK012": {"body": "    items = split(request)\n    split(items)  # <PK012>\n" + BODY},
    "PK013": {"body": "    request.nope  # <PK013>\n" + BODY},
    "PK014": {"body": """\
    items = split(request)
    when(request.mode == "quick", then=lambda: (items, items), otherwise=lambda: items)  # <PK014>
""" + BODY},
    "PK015": {"body": """\
    items = split(request)
    answered = each(items.items, answer)  # <PK015>
    return collect(answers=answered.results)
"""},
    "PK016": {"files": {"model_steps.py": BASE["model_steps.py"].replace("fix_rounds=1", "fix_rounds=1, fix_output=Other")}},
    "PK017": {"files": {"model_steps.py": BASE["model_steps.py"].replace("fix_rounds=1", "fix_rounds=4")}},
    "PK018": {"extra": """\
        ASK = Interaction("kit-ask", title="问", type=Other)


        @flow
        def per_item(item: Item) -> Other:
            return ask(ASK)  # <PK018>
        """, "body": """\
    items = split(request)
    each(items.items, per_item, key="key")
""" + BODY},
    "PK019": {"files": {"prompts/answer.md": "---\ndescription: 回答一项\n---\n回答这一项。\n"}},
    "PK020": {"append": {"steps.py": """\
        @step(reads=("nowhere",))
        def reader(request: Request) -> Items:  # <PK020>
            return Items(items=[])
        """}, "body": "    items = reader(request)\n    answered = each(items.items, answer, key=\"key\")\n"
                       "    return collect(answers=answered.results)\n"},
    "PK021": {"files": {"tools.py": """\
from manyselves.packkit import tool


@tool
def look(name: str) -> str:  # <PK021>
    return name
""", "model_steps.py": BASE["model_steps.py"].replace(
        "from .roles import AGENT", "from .roles import AGENT\nfrom .tools import look").replace(
        "fix_rounds=1)", "fix_rounds=1, tools=[look])")}},
    "PK022": {"append": {"steps.py": """\
        @step
        def unused_step(request: Request) -> Items:  # <PK022>
            return Items(items=[])
        """}},
    "PK023": {"extra": """\
        @flow
        def plain(text: str) -> Result:  # <PK023>
            return collect(answers=value({}))
        """, "entry": "plain"},
    "PK024": {"extra": """\
        @flow
        def looping(request: Request) -> Result:
            return looping(request)  # <PK024>
        """, "body": "    return looping(request)\n"},
    "PK025": {"files": {"model_steps.py": """\
from manyselves.packkit import model_step

from .roles import AGENT
from .types import Item


@model_step(agent=AGENT, prompt="prompts/answer.md")
def answer(item: Item) -> str:  # <PK025>
    \"\"\"Answer one item.\"\"\"
"""}},
    "PK026": {"files": {"roles.py": BASE["roles.py"].replace("agents/kit-agent.md", "agents/missing.md")}},
    "PK027": {"files": {"domain/__init__.py": "", "domain/helpers.py": "from manyselves.packkit import step  # <PK027>\n"}},
    "PK028": {"files": {"steps.py": BASE["steps.py"].replace("@step\ndef split", "@step(legacy_files=True)\ndef split")}},
    "PK029": {"extra": "import itertools\n_N = itertools.count()\n",
              "body": "    split(request, call_id=f\"split-{next(_N)}\")\n" + BODY},
    "PK030": {"body": BODY.replace('key="key")', 'key="key", concurrency=0)')},
    "PK031": {"append": {"steps.py": """\
        @step
        def base_of(request: Request) -> Base:
            return Base(n=1)
        """}, "files": {"model_steps.py": BASE["model_steps.py"].replace(
        "def answer(item: Item) -> Answer:", "def answer(item: Item, base: Base) -> Answer:  # <PK031>")},
        "body": """\
    items = split(request)
    base = base_of(request)
    answered = each(items.items, answer, key="key", base=base)
    return collect(answers=answered.results)
"""},
    "PK032": {"body": """\
    items = split(request)
    kept = {}

    def quick():
        kept["result"] = collect(answers=value({}))

    when(request.mode == "quick", then=quick, otherwise=lambda: None)
    publish(OUT, kept["result"])  # <PK032>
    return kept["result"]
"""},
    "PK033": {"extra": """\
        @flow
        def way_a(request: Request) -> Result:
            return collect(answers=value({}))


        WAY = Choice("kit-way", options={"a": way_a}, default="a")
        """, "body": "    return WAY(request)\n", "more": ", choices=[WAY], strategies={\"kit-way\": \"b\"}"},
}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.syspath_prepend(str(tmp_path))
    return tmp_path


def _write_case(root: Path, case: dict) -> str:
    return write(root, **case)


def test_the_base_compiles_without_a_word(root: Path) -> None:
    assert diagnose(root, write(root)) == []


def test_every_code_has_a_case() -> None:
    assert sorted(CASES) == sorted(LEVELS)


@pytest.mark.parametrize("code", sorted(CASES))
def test_each_code_is_reported_where_it_is_written(root: Path, code: str) -> None:
    name = _write_case(root, CASES[code])
    found = diagnose(root, name)

    codes = [item.code for item in found]
    assert code in codes, "\n".join(item.render() for item in found)
    if LEVELS[code] == "error":
        # An error stops the build: it is the only thing reported (or the first of the warnings' kind).
        assert [item.code for item in found if item.level == "error"] == [code]
    mark = _marked(root, name, code)
    if mark is not None:
        diagnostic = next(item for item in found if item.code == code)
        file, line = mark
        assert Path(diagnostic.site.file).name == file, diagnostic.render()
        assert diagnostic.site.line in (line, line - 1), diagnostic.render()
        assert diagnostic.render().count("\n") >= 1  # the line of source is shown
