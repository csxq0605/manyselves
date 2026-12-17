from replay import allocation, read_round, summarize
from rtl import timer_variant, verdict


def test_timeout_beats_zero_mismatch():
    assert verdict("TIMEOUT\nMismatches: 0 in 200000 samples") == ("timeout", 0, 200000)
    assert verdict("Mismatches: 1 in 16 samples") == ("mismatch", 1, 16)
    assert verdict("Mismatches: 0 in 0 samples")[0] == "invalid"
    assert verdict("Mismatches: 0 in 16 samples")[0] == "pass"


def test_repairs_change_different_modules():
    original, only_control, only_path, both = (
        timer_variant(c, p).split("module TopModule") for c, p in [(0, 0), (1, 0), (0, 1), (1, 1)]
    )
    assert only_control[0] == original[0] != only_path[0] == both[0]
    assert only_path[1] == original[1] != only_control[1] == both[1]


def test_numpy_reprs_and_no_truthy_error():
    assert read_round("{'passed': np.True_, 'score': np.float64(-1.0)}") == {
        "passed": True,
        "score": -1.0,
    }
    failed = {"iteration": 1, "passed": "Evaluation failed", "score": None, "completion_tokens": 0}
    assert next(summarize("m", {"task": [failed]}))[4] == 0


def test_ties_are_fractional_and_missing_scores_rank_last():
    assert allocation([(2, True), (0, False), (0, True), (None, True)], 2) == 1.5
    assert allocation([], 0) == 0


def test_only_next_observed_round_counts():
    def row(passed, score):
        return dict(passed=passed, score=score, completion_tokens=1)

    runs = {
        "a": [row(False, 20), row(False, 90), row(True, 100)],
        "b": [row(False, 10), row(True, 100)],
        "c": [row(True, 100)],
    }
    assert next(summarize("m", runs)) == ["m", 1, 3, 3, 1, 2, 1, 1, 0, 0.5, 1]
