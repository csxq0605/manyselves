import pytest

from research.authority.rtl.contrast import MODES, describe, find_pair, question, witness
from research.authority.rtl.probe import Check, interface
from research.authority.rtl.test_probe import COMB, SEQ


def test_sample_bit_and_scope():
    spec = " - input a\n - output first\n - output second (3 bits)"
    ports = interface(spec)[0]
    fact = witness(ports, Check("observed", ("x000", "0011")), Check("observed", ("1000", "0101")))
    assert (fact.sample, fact.name, fact.bit) == (1, "second", 2)
    assert (fact.left, fact.right) == ("0", "1")
    assert "a=1" in fact.question
    assert not witness(ports, Check("observed", ("z",)), Check("observed", ("0",)))
    seq = interface(SEQ)[0]
    assert "just before" in describe(seq, 6, "q", 0)
    assert "just after" in describe(seq, 7, "q", 0)
    assert "3 cycle(s): aresetn=0" in describe(seq, 7, "q", 0)


def test_representative_and_known_rival():
    ports = interface(COMB)[0]
    a = Check("observed", ("0", "0", "1", "1"))
    b = Check("observed", ("z", "0", "1", "1"))
    c = Check("observed", ("0", "1", "1", "1"))
    assert find_pair(ports, [a, b, c])[:2] == (0, 2)
    assert find_pair(ports, [a, c, c])[:2] == (1, 0)
    assert find_pair(ports, [a, b, b]) == (1, None, None)
    assert find_pair(ports, [None, None, Check("trace")]) == (-1, None, None)


@pytest.mark.parametrize("task", [5, 35, 50])
def test_same_pair_blind_forecast_and_label_permutations(task):
    ports = interface(COMB)[0]
    fact = witness(ports, Check("observed", ("1",)), Check("observed", ("0",)))
    sources = ("module candidate_one", "module candidate_two")
    requests = {mode: question(COMB, sources, fact, task, mode) for mode in MODES}
    assert requests["forecast"][1] == {"1": 0, "0": 1, "?": 0}
    for mode, (request, mapping) in requests.items():
        content = request["messages"][-1]["content"]
        assert COMB in content and mapping["?"] == 0
        assert (fact.question in content) == (not mode.startswith("compare"))
        if mode == "forecast":
            assert not any(s in content for s in sources)
        else:
            assert content.index(sources[mapping["A"]]) < content.index(sources[mapping["B"]])
    for base in ("compare", "hint"):
        assert requests[base][1]["A"] == requests[base + "_reverse"][1]["B"]
