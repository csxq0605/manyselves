import copy

from research.authority.rtl.study import (
    AUTHORS,
    EDITS,
    GATES,
    ROLES,
    VIEWS,
    alternatives,
    fit,
    study,
)


def fixture():
    v = {
        k: dict(
            status="observed",
            key="a" if i != 2 else "b",
            grade=i,
            hash=f"text{i}",
            official="pass" if i == 1 else "mismatch",
        )
        for i, k in enumerate(AUTHORS)
    }
    return dict(
        task=7,
        clock=True,
        versions=v,
        calls={
            k: dict(input_tokens=10, output_tokens=3, prompt_ms=3, predicted_ms=10) for k in ROLES
        },
        panel=1,
        post="unchanged",
        delivered_hash="text1",
        actions=list(range(6)),
        contrast=dict(original=0, rival=None, status="no_pair", views={}),
    )


def test_decisions_do_not_use_external_grades():
    row = fixture()
    changed = copy.deepcopy(row)
    for v in changed["versions"].values():
        v["official"] = "pass" if v["official"] == "mismatch" else "mismatch"
    assert list(alternatives(row, fit([row]))) == list(alternatives(changed, fit([changed])))
    out = {r["method"]: r for r in study([row], fit([row]))}
    assert out["panel/full"]["version"] == out["panel/uniform"]["version"] == "author1"
    assert out["support/full"]["version"] == "author0"
    assert out["panel/full"]["tokens"] == 78
    assert out["two_agree"]["version"] == "author0"
    assert out["two_agree"]["calls"] == 3 and out["two_agree"]["success"] == 0
    assert out["oracle"]["success"] == 1
    assert out["grade_only"]["version"] == "author2"
    assert out["view/hint"]["calls"] == 3 and out["edit/editor/direct"]["calls"] == 1


def test_identical_pairs_swaps_and_change_are_billed():
    row = fixture()
    for mode in VIEWS:
        row["calls"][mode] = row["calls"]["author0"]
        row["contrast"]["views"][mode] = dict(
            first=2 if mode.endswith("reverse") else 0,
            selected=0 if mode.endswith("reverse") else 2,
        )
    row["contrast"].update(status="asked", rival=2)
    for mode in (*EDITS, "amended"):
        row["versions"][mode] = dict(
            official="pass", gates=dict.fromkeys(GATES, True), grade=1, hash="new"
        )
        if mode not in ("local", "amended"):
            row["calls"]["revise_" + mode] = row["calls"]["author0"]
    row["calls"]["review_amendment"] = row["calls"]["review0"]
    row.update(post="revised", delivered_hash="new")
    out = {r["method"]: r for r in study([row], fit([row]))}
    assert out["view/compare"]["calls"] == 4 and out["view/compare"]["version"] == "author2"
    assert (
        out["view/compare_both"]["calls"] == 5 and out["view/compare_both"]["version"] == "author0"
    )
    assert out["edit/local/witness"]["calls"] == 1 and out["edit/local/witness"]["probes"] == 2
    assert out["edit/continue/direct"]["calls"] == 2
    assert out["integrated/full"]["calls"] == 7 and out["integrated/full"]["version"] == "amended"
