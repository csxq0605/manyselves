import pytest

from manyselves.runtime.cli_agents import Constraint, Part, plan_authority

PARTS = [Part(id=p) for p in ("input", "compound_a", "compound_b", "output")]


def gearbox(ratio_mode, mount_mode):
    return [
        Constraint(id="mesh1", parts=["input", "compound_a"], mode="joint"),
        Constraint(id="mesh2", parts=["compound_b", "output"], mode="joint"),
        Constraint(id="coaxial", parts=["compound_a", "compound_b"], mode=mount_mode, check="mount"),
        Constraint(id="ratio", parts=["input", "compound_a", "compound_b", "output"], mode=ratio_mode),
    ]


def test_without_fixture_everything_is_coupled_and_the_second_agent_idles():
    plan = plan_authority(PARTS, gearbox("joint", "joint"), ["a1", "a2"])
    assert plan.assignment == {"a1": ["input", "compound_a", "compound_b", "output"]}
    assert plan.idle_agents == ["a2"] and plan.integration_checks == []


def test_fixture_and_fixed_ratio_split_by_stage():
    plan = plan_authority(PARTS, gearbox("convention", "separable"), ["a1", "a2"])
    assert plan.assignment == {"a1": ["input", "compound_a"], "a2": ["compound_b", "output"]}
    assert plan.conventions == ["ratio"]
    assert plan.prechecks == {"compound_a": ["coaxial"], "compound_b": ["coaxial"]}
    assert plan.integration_checks == ["coaxial", "ratio"]
    assert plan.owner("output") == "a2"


def test_longest_first_packing_is_deterministic():
    parts = [Part(id="a", effort=3), Part(id="b", effort=2), Part(id="c", effort=2), Part(id="d", effort=1)]
    plan = plan_authority(parts, [], ["x", "y"])
    assert plan.assignment == {"x": ["a", "d"], "y": ["b", "c"]}


def test_rejects_unknown_parts_and_no_agents():
    with pytest.raises(ValueError):
        plan_authority(PARTS, [Constraint(id="c", parts=["nope"])], ["a"])
    with pytest.raises(ValueError):
        plan_authority(PARTS, [], [])
