import pytest

from research.authority.modeling.linear import parse, read_model, solve


def example():
    return dict(
        variables=[dict(name="a", type="int", lb=0), dict(name="b", type="bool")],
        constraints=[dict(lhs=[dict(coef=2, var="a"), dict(coef=3, var="b")], op="<=", rhs=5.5)],
        objective=dict(lhs=[dict(coef=3, var="a"), dict(coef=4, var="b")], sense="max"),
    )


def test_integral_and_relaxation():
    case = example()
    r = solve(read_model(case))
    assert r.state == "optimal" and r.answer == 7 and r.values == (1, 1)
    case["variables"][0]["type"] = "real"
    case["objective"]["constant"] = 1.0
    d = read_model(case)
    assert solve(d).answer == pytest.approx(9.25)
    assert not d.feasible([1, 0.5])
    assert not d.feasible([0, 2])
    assert not d.feasible([1.3, 1])
    assert not d.feasible([float("nan"), 0])


def test_statuses_and_unbounded_domains():
    case = example()
    case["constraints"] = []
    assert solve(read_model(case)).state in {"unbounded", "unboundedorinfeasible"}
    case["objective"]["sense"] = "min"
    assert solve(read_model(case)).answer == 0
    case["variables"][0].pop("lb")
    assert solve(read_model(case)).state in {"unbounded", "unboundedorinfeasible"}
    case = example()
    for var in case["variables"]:
        var["type"] = "real"
    case["constraints"] = []
    assert solve(read_model(case)).state == "unbounded"
    case = example()
    case["constraints"][0]["rhs"] = -3
    assert solve(read_model(case)).state == "infeasible"


def test_closed_data_and_no_eval():
    assert parse(None) is None
    for bad in ("x / 4", "import os", "1e400", "inf", "1/0", False, {"$plus": 2}):
        x = example()
        x["objective"]["lhs"][1]["coef"] = bad
        assert parse(x) is None
    x = example()
    x["constraints"][0]["lhs"][0]["var"] = "missing"
    assert parse(x) is None


def test_duplicate_terms_and_constants():
    case = example()
    c = case["constraints"][0]
    c.update(op="==", rhs=6, constant=1)
    case["objective"]["lhs"].append(dict(coef="-1/2", var="a"))
    assert solve(read_model(case)).answer == pytest.approx(6.5)
