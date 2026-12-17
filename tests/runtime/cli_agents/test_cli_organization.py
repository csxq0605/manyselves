import pytest

from manyselves.runtime.cli_agents import (
    CheckResult,
    Constraint,
    Part,
    allocate,
    measure_contributions,
    revise_plan,
    score_of,
)


def table(values):
    async def evaluate(selection):
        calls.append(selection)
        return values[frozenset(selection)]
    calls = []
    return evaluate, calls


async def test_measurement_scores_each_selection_once():
    evaluate, calls = table({frozenset(): 0.5, frozenset({"a"}): 0.7, frozenset({"b"}): 0.8, frozenset({"a", "b"}): 0.6})
    m = await measure_contributions(evaluate, ["a", "b"])
    assert len(calls) == 4
    assert m.marginal("a") == pytest.approx(0.2) and m.in_context("a") == pytest.approx(-0.2)
    assert m.interaction == pytest.approx(-0.4)
    assert m.best() == (frozenset({"b"}), 0.8)


def test_harmful_change_is_reverted_and_split_kept():
    from manyselves.runtime.cli_agents.organization import Contribution
    m = Contribution(units=["a1", "a2"], base=0.5, joint=0.6, alone={"a1": 0.7, "a2": 0.8}, without={"a1": 0.8, "a2": 0.7},
                     scores={"-": 0.5, "a1": 0.7, "a2": 0.8, "a1+a2": 0.6})
    parts = [Part(id="s1"), Part(id="s2")]
    r = revise_plan(parts, [], ["a1", "a2"], {"a1": ["s1"], "a2": ["s2"]}, m, tolerance=0.05)
    assert r.keep == ["a2"] and r.reverted == ["a1"] and r.coupled == []
    assert r.plan.assignment == {"a1": ["s1"], "a2": ["s2"]}


def test_changes_that_only_pay_off_together_are_joined():
    from manyselves.runtime.cli_agents.organization import Contribution
    m = Contribution(units=["a1", "a2"], base=0.5, joint=0.8, alone={"a1": 0.4, "a2": 0.4}, without={"a1": 0.4, "a2": 0.4},
                     scores={"-": 0.5, "a1": 0.4, "a2": 0.4, "a1+a2": 0.8})
    parts = [Part(id="s1"), Part(id="s2")]
    r = revise_plan(parts, [Constraint(id="frame", parts=["s1", "s2"], mode="convention")], ["a1", "a2"],
                    {"a1": ["s1"], "a2": ["s2"]}, m, tolerance=0.05)
    assert r.keep == ["a1", "a2"] and r.coupled == ["a1", "a2"]
    assert r.plan.assignment == {"a1": ["s1", "s2"]} and r.plan.idle_agents == ["a2"]


def test_allocation_gives_one_each_then_follows_gain():
    assert allocate(6, ["a", "b"], {"a": 0.3, "b": 0.1}) == {"a": 4, "b": 2}
    assert allocate(4, ["a", "b"], {"a": -1.0}) == {"a": 2, "b": 2}
    assert allocate(1, ["a", "b"], {"b": 0.2}) == {"a": 0, "b": 1}
    assert allocate(0, ["a"], {}) == {"a": 0}


def test_score_prefers_verdict_number():
    ok = CheckResult(name="c", passed=True, returncode=0, verdict={"score": 0.25})
    assert score_of([ok]) == 0.25
    assert score_of([CheckResult(name="c", passed=True, returncode=0)]) == 1.0
    assert score_of([CheckResult(name="c", passed=False, returncode=1)]) == 0.0
    assert score_of([]) == 0.0
