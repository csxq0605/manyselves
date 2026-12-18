from research.authority.modeling.records import normalized, observation, partition
from research.authority.modeling.test_linear import example


def test_catalog_retains_positions_without_cross_split_duplicates():
    catalog = [
        dict(question="job 1?", source="text2opt_template"),
        dict(question="  JOB 1", source="nlp4lp"),
        dict(question="job 1", source="optibench"),
        dict(question="joB.1", source="nl4opt_test"),
        dict(question="job 2", source="nlp4lp"),
        dict(question="job 2", source="mamo_easy_test"),
        dict(question="Job 3", source="mamo_easy_test"),
    ]
    assert normalized("  JOB Ａ ") == normalized("job a!")
    assert partition(catalog) == dict(train=[6], dev=[4], test=[2, 3], quarantine=[0, 1, 5])


def test_observation_is_independent_of_reporting_or_code_fields():
    data = dict(formulation=example(), raw_len=127, truncated=False)
    r = observation(data)
    altered = dict(data, id="A", expected=77, source="other", code="not executable")
    assert r == observation(altered)
    assert r["value"] == 7 and r["solved"] == 1
    assert "expected" not in r and "source" not in r and "id" not in r
    assert observation({})["status"] == "missing"


def test_near_match_numbers_and_scope():
    from research.authority.modeling.overlap import nearest

    data = [
        dict(question="Make 10 units of type A and 30 units of B.", source="text2opt_template"),
        dict(question="Make 100 units of type A and 15 units of B.", source="optibench"),
        dict(question="Make 10 units of type A and 30 units of B.", source="nlp4lp"),
    ]
    rows = list(nearest(data))
    assert len(rows) == 2
    assert rows[1]["similarity"] == 1 and rows[1]["nearest"] == 2
    assert rows[0]["similarity"] == 0 and rows[0]["nearest"] is None


def test_infeasible_is_never_inferred_from_a_null_answer():
    from research.authority.modeling.panel import Proposal, hit, same

    a = Proposal("72b", "unboundedorinfeasible", None, 20, False, 1)
    b = Proposal("32b", "infeasible", None, 20, False, 1)
    c = Proposal("32b", "optimal", 1.0, 20, False, 1)
    assert not hit(a, None) and not same(a, b)
    assert hit(b, None) and not hit(c, None) and not hit(b, 0)
    assert hit(c, 1.0000008) and not hit(c, 1.00001)
