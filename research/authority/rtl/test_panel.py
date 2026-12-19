from types import SimpleNamespace

import pytest

from research.authority.rtl import panel
from research.authority.rtl.probe import Check

SPEC = " - input a\n - output z\nOutput equals the input."
DUT = "module TopModule(input a,output z); assign z=a; endmodule"


class Model:
    def __init__(self, texts, grades):
        self.texts = texts
        self.grades = grades
        self.context = SimpleNamespace(step=self.step)
        self.requests = []
        self.probes = {}

    async def step(self, name, fn, spec, text, code_digest):
        assert spec == SPEC
        self.probes[name] = code_digest
        return fn(spec, text)

    async def ask(self, name, messages, **options):
        self.requests.append(name)
        i = int(name[-1])
        if name.startswith("author"):
            assert messages == panel.proposal(SPEC, 5, i)["messages"]
            text = self.texts[i]
        else:
            own = panel.extract(self.texts[i])
            assert messages == panel.rubric(SPEC, own, 5, i)["messages"]
            assert name == "review" + str(i)
            assert f"probe{i}" in self.probes
            text = self.grades[i]
        return dict(
            text=text,
            input_tokens=2,
            output_tokens=3,
            cached_input_tokens=0,
            finish="stop",
            seconds=1.4,
            seed=options["seed"],
            attempt=1,
        )


@pytest.fixture
def checked(monkeypatch):
    def probe(spec, text):
        if text == "bad":
            return Check("incomplete")
        return Check("observed", ("0", "1") if "z=a;" in text else ("1", "0"))

    monkeypatch.setattr(panel, "check", probe)


@pytest.mark.parametrize("method", ["interleaved", "writers", "uniform"])
async def test_panel_does_not_execute_omitted_roles(checked, method):
    model = Model((DUT, DUT, DUT.replace("a;", "~a;")), ("PASS", "FAIL", "FAIL"))
    result = await panel.panel(model, SPEC, 5, method)
    assert result["winner"] == 0
    assert result["source"] == panel.extract(DUT)
    assert "review0" in model.requests and "review2" not in model.requests
    assert len(model.requests) == len(result["actions"])
    if method != "writers":
        assert "author2" not in model.requests
    else:
        assert "author2" in model.requests
    with pytest.raises(ValueError, match="archive"):
        await panel.panel(model, SPEC, 5, method, archive=[])


async def test_agreement_is_not_enough_if_review_can_change_identity(checked):
    model = Model((DUT, DUT, DUT), ("UNSURE", "FAIL", "PASS"))
    result = await panel.panel(model, SPEC, 5)
    assert result["winner"] == 2 and "author2" in model.requests
    assert "review2" in model.requests


async def test_invalid_implementation_cannot_be_delivered(checked):
    model = Model(("bad", "bad", "bad"), ())
    result = await panel.panel(model, SPEC, 5)
    assert result["winner"] == -1 and not result["source"]
    assert len(model.requests) == 3 and not result["reviewers"]


async def test_acquisition_path_consumes_just_the_reviews(checked):
    model = Model((DUT, "bad", DUT), ("UNSURE", "PASS", "PASS"))
    prior = [await model.ask(f"author{i}", **panel.proposal(SPEC, 5, i)) for i in range(3)]
    model.requests.clear()
    result = await panel.panel(model, SPEC, 5, "full", archive=prior)
    assert result["winner"] == 2 and model.requests == ["review0", "review2"]
    assert result["actions"] == [0, 1, 2, 4, 5]
    assert len(model.probes) == 3
