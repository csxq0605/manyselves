import numpy as np
import pytest

from research.authority.modeling.decision import Initial, compare, paired, submit
from research.authority.modeling.panel import Proposal
from research.authority.option import DecisionRule, outcome_targets, priorities, rank


def fake(status, value=None):
    return Proposal("32b", status, value, 60, False, int(status != "missing"))


def test_target_separates_replacement_and_adoption():
    y = outcome_targets([1, 0, 0, 1], [0, 1, 0, 1], [0, 1, 0, 1])
    assert priorities(y)["signed"].tolist() == [-1, 1, 0, 0]
    assert priorities(y)["admitted"].tolist() == [0, 1, 0, 0]
    assert priorities(y)["failure"].tolist() == [0, 1, 1, 0]
    assert rank([0.1, 0.2, 0.2], [0, 2, 1], 1).tolist() == [False, False, True]
    with pytest.raises(ValueError):
        rank([1, 2], [0, 1], 3)


def test_forced_adoption_cannot_replace_eligible_with_missing():
    a = fake("optimal", 3)
    b = fake("missing")
    assert compare(Initial(5, a), b)[1] == -1
    assert compare(Initial(5, b), a)[1] == 1
    assert compare(Initial(5, a), a)[1] == -1
    assert compare(Initial(5, a), fake("optimal", 4))[1] == 0


def test_only_reveal_requested_proposals():
    primary = [Initial(6, fake("optimal", 1)), Initial(7, fake("missing"))]
    visits = []

    def fetch(i):
        visits.append(i)
        assert i == 1
        return fake("optimal", 12)

    out = submit(None, primary, fetch, [0.1, 1], [0, 1], 1, "eligible")
    assert visits == [1] and out[0].secondary is None
    assert not out[0].adopted and out[1].adopted and out[1].final.value == 12
    decisions = submit(None, primary, fetch, [0.4, 0.3], [0, 1], 0, "eligible")
    assert visits == [1] and all(d.secondary is None for d in decisions)


def test_rule_scores_only_early_features_and_honors_forced_gates():
    old = [Initial(10, fake("optimal", 1)), Initial(10, fake("missing"))] * 2
    rest = [fake("missing"), fake("optimal", 2)] * 2
    evidence = paired(old, rest)
    features = np.array([[0], [1]] * 2)
    rule = DecisionRule.fit(features, evidence, [1, 0] * 2, [0, 1] * 2, ["a", "a", "b", "b"])
    assert rule.adopter.decide(evidence).tolist() == [False, True] * 2
    assert np.allclose(rule.scores(features)["admitted"], 0.5)
    assert np.allclose(rule.scores(features)["signed"], 0)
    assert all(
        not d.adopted
        for d in submit(rule, old, rest.__getitem__, [0.5] * 4, list(range(4)), 0, "learned")
    )
