import pytest

from research.authority.rtl.contract import gates, identify, scope
from research.authority.rtl.probe import Check, check
from research.authority.rtl.test_probe import SEQ, SIM

DUT = """module TopModule(input clk, aresetn, input [7:0] d, output reg [7:0] q);
always_ff @(negedge aresetn, posedge clk) begin
if (!aresetn) q<=0; else q<=d;
end
endmodule"""
SPEC = SEQ + "\nUse synchronous active-low reset."


def test_exact_event_in_scope():
    conflict = identify(SPEC, DUT)
    assert conflict.count == 1
    assert "always_ff @(posedge clk)" in conflict.proposed
    assert identify(SPEC, conflict.proposed) is None
    assert identify(SPEC, DUT.replace("aresetn, posedge", "other, posedge")) is None
    assert identify(SPEC, DUT + "\nmodule child; endmodule") is None
    assert identify(SPEC.replace("synchronous", "asynchronous"), DUT) is None
    assert identify(SPEC + " Other asynchronous inputs.", DUT) is None
    assert identify(SEQ, DUT) is None


@SIM
def test_scope_separates_edit_reach_and_witness():
    conflict = identify(SPEC, DUT)
    original = check(SPEC, DUT)
    new = conflict.proposed
    revision = check(SPEC, new)
    assert all(gates(SPEC, conflict, original, new, revision).values())
    changed = new.replace("q<=d;", "q<=~d;")
    result = gates(SPEC, conflict, original, changed, check(SPEC, changed))
    assert result["clears"] and not result["confined"] and not result["witness"]
    same = gates(SPEC, conflict, original, DUT, original)
    assert same["compiles"] and not same["clears"]
    invalid = gates(SPEC, conflict, original, "", Check("incomplete"))
    assert [k for k, v in invalid.items() if v] == ["direct"]
    with pytest.raises(ValueError):
        scope(SPEC, conflict, original, Check("observed", ("0",)))


def test_unknown_alone_is_not_a_positive_witness():
    conflict = identify(SPEC, DUT)
    before = Check("observed", ("x",) + ("0",) * 451)
    after = Check("observed", ("0",) * 452)
    result = gates(SPEC, conflict, before, conflict.proposed, after)
    assert result["confined"] and not result["witness"]


def test_paired_feedback_and_conversation_views():
    from research.authority.rtl.repair import MODES, correction

    note = identify(SPEC, DUT).note()
    requests = {m: correction(SPEC, DUT, note, 35, m) for m in MODES}
    assert len({r["seed"] for r in requests.values()}) == 1
    for m, r in requests.items():
        content = "\n".join(x["content"] for x in r["messages"])
        assert content.count(SPEC) == 1
        assert (DUT in content) == (m != "fresh")
        assert (note in content) == (m != "neutral")
        assert any(x["role"] == "assistant" for x in r["messages"]) == (m == "continue")
        assert r["temperature"] == 0
