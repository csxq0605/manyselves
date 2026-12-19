from types import SimpleNamespace

import pytest

from research.authority.rtl.panel import panel
from research.authority.rtl.probe import digest, extract
from research.authority.rtl.test_contract import DUT, SPEC
from research.authority.rtl.test_probe import SIM
from research.authority.rtl.workflow import identity, submit


class Runtime:
    def __init__(self, grade):
        self.context = SimpleNamespace(step=self.step)
        self.calls = []
        self.grade = grade

    async def step(self, name, function, spec, text, code_digest):
        assert code_digest
        return function(spec, text)

    async def ask(self, name, messages, **kwargs):
        self.calls.append(name)
        if name.startswith("author"):
            text = DUT
        elif name == "review_amendment":
            assert "posedge clk)" in messages[-1]["content"]
            assert "negedge aresetn" not in messages[-1]["content"]
            text = self.grade
        else:
            assert "negedge aresetn" in messages[-1]["content"]
            text = "PASS"
        return dict(
            text=text,
            input_tokens=100,
            output_tokens=5,
            cached_input_tokens=0,
            finish="stop",
            seconds=1,
            seed=kwargs["seed"],
            attempt=1,
        )


@SIM
@pytest.mark.parametrize("grade,adopt", [("PASS", True), ("UNSURE", False)])
async def test_selection_and_change_have_distinct_reviews(grade, adopt):
    records = []
    for method in ("full", "uniform"):
        runtime = Runtime(grade)
        result = await panel(runtime, SPEC, 7, method)
        chosen = identity(SPEC, 7, result)
        decision = await submit(runtime, SPEC, 7, chosen)
        assert chosen["index"] == 0
        assert decision["adopt"] == adopt
        assert decision["review"]["source_hash"] == decision["patch"]["hash"]
        assert decision["initial"] != decision["patch"]["hash"]
        assert (decision["delivered"] != extract(DUT)) == adopt
        assert runtime.calls[-1] == "review_amendment"
        assert len(runtime.calls) == (7 if method == "full" else 4)
        with pytest.raises(ValueError):
            identity(SPEC, 7, dict(result, source=decision["patch"]["source"]))
        with pytest.raises(ValueError):
            await submit(runtime, SPEC, 7, dict(chosen, key=digest("other")))
        records.append(decision)
    assert records[0] == records[1]


async def test_abstention_or_no_conflict_cannot_trigger_edits():
    runtime = Runtime("PASS")
    assert (await submit(runtime, SPEC, 7, None))["status"] == "abstain"
    assert not runtime.calls
    record = {"index": 0, "source": extract(DUT)}
    out = await submit(runtime, SPEC.replace("synchronous", "asynchronous"), 7, record)
    assert not runtime.calls and not out["adopt"] and not out["patch"]
    assert out["delivered"] == record["source"]
